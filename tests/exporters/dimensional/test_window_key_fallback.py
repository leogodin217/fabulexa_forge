"""The drip's marked-bundle fallback for WindowKeyDuplicate (doc Decision 20).

The marked bundle is a real `corrupt` run over the spanning fixture
(`_support.spanning`) that copies order o02's records row exactly, so
`records__order` holds o02 twice from its creation at 25. `_CONFIG`'s
`fact_order` reads the tracked `prop__state__fulfilment`, so its static class
is 'upsert', keyed on `order_id` (`from: record_id`). The drips run the
sim-time regime at `_PERIOD_NS` with no anchor: windows [0, 20), [20, 40), …,
[100, 120) over the tape's `slice_at` 100 — the first window's state holds
o01 only, every later one o02's two rows.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.duckdb_introspect import canonical_tables
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import write_spanning, write_spanning_rejoin

from exporters._corrupted_bundles import unmarked_copy
from fabulexa_forge.config.models import (
    CorruptConfig,
    ExportConfig,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
    export_dimensional,
)
from fabulexa_forge.exporters.dimensional.windowing import (
    resolve_upsert_delivery,
    window_delivery_class,
)
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import WINDOW_KEY_DUPLICATE
from fabulexa_forge.playback.shaped import ShapedTable, open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.notices import Notice, NoticeSink

_PERIOD_NS = 20
"""The drips' sim-time period (see the module docstring)."""

_O02_CREATED = 25
"""Order o02's `created_sim_time`: a window whose end exceeds it repeats the key."""

_MAX_WINDOWS = 30
"""A bound on any drip here; reaching it fails the test."""

_CONFIG = ExportConfig.model_validate(
    yaml.safe_load(
        f"""
mode: dimensional
incremental: {{sim_period_ns: {_PERIOD_NS}}}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {{grain: records, kind: customer}}
      key: [customer_id]
      columns:
        - {{name: customer_id, from: record_id}}
        - {{name: segment, from: prop__segment}}
    - name: fact_order
      role: fact
      source: {{grain: records, kind: order}}
      key: [order_id]
      columns:
        - {{name: order_id, from: record_id}}
        - {{name: state, from: prop__state__fulfilment}}
        - name: customer_id
          fk: {{to: dim_customer, via: reference, path: [prop__customer]}}
"""
    )
)
"""A snapshot dim and an upsert-keyed records fact over `order`."""

_DUPLICATE_ORDER = CorruptConfig.model_validate(
    yaml.safe_load(
        """
seed: 5
operations:
  - kind: duplicate_rows
    name: dup_order
    target: {table: records__order, where: {record_id: o02}}
    amount: {count: 1}
"""
    )
)
"""One exact extra copy of order o02's records row."""

_UNMARKED_MESSAGE = (
    "table 'fact_order': key ['order_id'] is not unique at the window horizon"
    " (1 duplicated key values); an upsert-delivered table reconciles by key,"
    " so declare a key that identifies one row"
)
"""Today's WindowKeyDuplicate refusal, verbatim."""


def _window_key_notices(notices: list[Notice]) -> list[Notice]:
    """The `window-key-duplicate` notices among `notices`, in order."""
    return [notice for notice in notices if notice.code == WINDOW_KEY_DUPLICATE]


def _expected_notice_message(start_ns: int, end_ns: int) -> str:
    """The `window-key-duplicate` text for `fact_order` over [start, end)."""
    return (
        f"window [{start_ns}, {end_ns}): table 'fact_order': 1 key value(s)"
        " repeat in the window's state; the window delivers the table as a"
        " snapshot (replace) instead of an upsert"
    )


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`clean` (the spanning fixture), `rejoin` (its rejoin variant),
    `marked` (o02 duplicated) and `unmarked` (the marked copy, marker
    stripped)."""
    root = tmp_path_factory.mktemp("window_key_fallback")
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    rejoin = root / "rejoin"
    rejoin.mkdir()
    write_spanning_rejoin(rejoin)
    marked = root / "marked"
    with open_emit(clean) as emit:
        corrupt_emit(emit, _DUPLICATE_ORDER, marked)
    return {
        "clean": clean,
        "rejoin": rejoin,
        "marked": marked,
        "unmarked": unmarked_copy(marked),
    }


def _drip(bundle: Path, warehouse: Path) -> list[tuple[Window, list[Notice]]]:
    """`--next` over `bundle` into the DuckDB `warehouse` until drained; per
    emitting invocation, its window and every notice it delivered."""
    windows: list[tuple[Window, list[Notice]]] = []
    with open_emit(bundle) as emit:
        for _ in range(_MAX_WINDOWS):
            sink = RecordingNoticeSink()
            outcome = export_incremental_next(
                emit, _CONFIG, warehouse, "duckdb", None, sink, None, supplements=()
            )
            if outcome.status == "drained":
                return windows
            assert outcome.window is not None
            windows.append((outcome.window, sink.notices))
    pytest.fail(f"the drip did not drain within {_MAX_WINDOWS} windows")


def _one_shot(bundle: Path, out: Path) -> None:
    """Export `_CONFIG` over `bundle` into the DuckDB file `out`."""
    with open_emit(bundle) as emit:
        export_dimensional(
            emit, _CONFIG, out, "duckdb", None, discard_notice_sink, None, ()
        )


def _fact_order_write_mode(bundle: Path, window: Window, sink: NoticeSink) -> str:
    """`fact_order`'s write mode in `window`'s compile over `bundle`."""
    dimensional = _CONFIG.dimensional
    assert dimensional is not None
    with open_emit(bundle) as emit:
        specs = build_query_specs(
            emit, dimensional, None, window, sink, base_relations=None, tables=None
        )
    return next(spec.write_mode for spec in specs if spec.table_name == "fact_order")


# ---------------------------------------------------------------------------
# Claim 24: a drip of a marked bundle with a duplicated record
# ---------------------------------------------------------------------------


def test_fact_order_is_upsert_class(bundles: dict[str, Path]) -> None:
    """The precondition: `fact_order`'s static class is 'upsert', so the
    key guard runs on it."""
    dimensional = _CONFIG.dimensional
    assert dimensional is not None
    fact = next(t for t in dimensional.tables if t.name == "fact_order")
    with open_emit(bundles["marked"]) as emit:
        assert window_delivery_class(fact, dimensional, emit.sidecar) == "upsert"


def test_marked_drip_snapshots_each_repeating_window(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Each window whose end state repeats o02 delivers `fact_order` as
    'replace' with exactly one `window-key-duplicate` notice naming the
    table, the window's bounds and the count; the window before o02 exists
    stays 'upsert' with none."""
    windows = _drip(bundles["marked"], tmp_path / "drip.duckdb")

    assert len(windows) > 2
    for window, notices in windows:
        sink = RecordingNoticeSink()
        write_mode = _fact_order_write_mode(bundles["marked"], window, sink)
        if window.end_ns > _O02_CREATED:
            expected = [_expected_notice_message(window.start_ns, window.end_ns)]
            assert write_mode == "replace"
        else:
            expected = []
            assert write_mode == "upsert"
        assert [n.message for n in _window_key_notices(notices)] == expected
        assert [n.message for n in _window_key_notices(sink.notices)] == expected


def test_marked_drip_equals_the_one_shot(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The drained warehouse's author tables equal the one-shot export's:
    o02's two rows included."""
    _drip(bundles["marked"], tmp_path / "drip.duckdb")
    _one_shot(bundles["marked"], tmp_path / "one_shot.duckdb")

    drip = canonical_tables(tmp_path / "drip.duckdb")
    assert drip == canonical_tables(tmp_path / "one_shot.duckdb")
    order_ids = [row[0] for row in drip["fact_order"][1]]
    assert order_ids.count("o02") == 2


def test_next_window_classifies_afresh(bundles: dict[str, Path]) -> None:
    """The fallback carries no state: after a repeating window answers
    'snapshot', a window whose state is unique answers 'upsert' again."""
    dimensional = _CONFIG.dimensional
    assert dimensional is not None
    fact = next(t for t in dimensional.tables if t.name == "fact_order")
    window = Window(index=None, start_ns=0, end_ns=_PERIOD_NS, label="")
    sink = RecordingNoticeSink()
    with open_emit(bundles["marked"]) as emit:
        first = resolve_upsert_delivery(
            emit, fact, "SELECT 'a' AS order_id UNION ALL SELECT 'a'", window, sink
        )
        then = resolve_upsert_delivery(
            emit, fact, "SELECT 'a' AS order_id UNION ALL SELECT 'b'", window, sink
        )

    assert (first, then) == ("snapshot", "upsert")
    assert len(_window_key_notices(sink.notices)) == 1


def test_unmarked_drip_refuses_as_today(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The same bundle with its marker stripped refuses with today's
    WindowKeyDuplicate message at the first repeating window."""
    with pytest.raises(ExportError) as excinfo:
        _drip(bundles["unmarked"], tmp_path / "drip.duckdb")

    assert type(excinfo.value) is ExportError
    assert str(excinfo.value) == _UNMARKED_MESSAGE


# ---------------------------------------------------------------------------
# Claim 2's part: a clean drip draws no window-key-duplicate notice
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["clean", "rejoin"])
def test_clean_drip_draws_no_window_key_notice(
    name: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A drip of Claim 1's inputs delivers no `window-key-duplicate` notice
    and every window keeps `fact_order` 'upsert'."""
    windows = _drip(bundles[name], tmp_path / "drip.duckdb")

    assert len(windows) > 2
    for window, notices in windows:
        assert _window_key_notices(notices) == []
        assert (
            _fact_order_write_mode(bundles[name], window, discard_notice_sink)
            == "upsert"
        )


# ---------------------------------------------------------------------------
# Tier 2: a dimensional shape inherits the fallback through window()
# ---------------------------------------------------------------------------


def test_shaped_window_delivers_the_notice(bundles: dict[str, Path]) -> None:
    """`window()` over the marked bundle delivers `fact_order` as 'snapshot'
    (o02's two rows) with one `window-key-duplicate` notice."""
    sink = RecordingNoticeSink()
    with open_emit(bundles["marked"]) as emit:
        head = open_shaped_playback(emit, _CONFIG, None, sink, supplements=())
        sink.notices.clear()
        answer = head.window(_PERIOD_NS, 2 * _PERIOD_NS, tables=["fact_order"])

    (table,) = answer
    assert isinstance(table, ShapedTable)
    assert table.delivery == "snapshot"
    assert table.table.column("order_id").to_pylist().count("o02") == 2
    assert [n.message for n in _window_key_notices(sink.notices)] == [
        _expected_notice_message(_PERIOD_NS, 2 * _PERIOD_NS)
    ]
