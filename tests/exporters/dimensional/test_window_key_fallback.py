"""The drip's marked-bundle fallback for WindowKeyDuplicate (doc Decision 20).

The marked bundle is a real `corrupt` run over the spanning fixture
(`_support.spanning`) that copies order o02's records row exactly, so
`records__order` holds o02 twice from its creation at 25. `_CONFIG`'s
`fact_order` reads the tracked `prop__state__fulfilment`, so its static class
is 'upsert', keyed on `order_id` (`from: record_id`). The drips run the
sim-time regime at `_PERIOD_NS` with no anchor: windows [0, 20), [20, 40), …,
[100, 120) over the tape's `slice_at` 100 — the first window's state holds
o01 only, every later one o02's two rows.

The tied bundles (`_support.corrupt_runs.SPANNING_TIE_BUNDLES`) are
`collide_k01` (customer k01 `member@0, gold@0`) and `collide_o01` (order o01
`dispatched@30, delivered@30`): a collision's zero-length version shares its
`valid_from` with the version after it, so from the tie instant on every
window's state repeats a `[id, valid_from]` key of the table versioned by the
collided property (`_TIE_CONFIG`).

The closing bundle (`derivations._tape_end_bundles`, `k01_at_slice_mutated`)
moves k01's `gold@40` onto the tape's end 100 and sets its loyalty cell to
`lost`: the closing version starts where `gold` starts (design doc Decision
23), so the window past 100 repeats `dim_customer`'s `[k01, 100]`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.corrupt_runs import SPANNING_TIE_BUNDLES, run_corrupt
from _support.duckdb_introspect import canonical_tables
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import write_spanning, write_spanning_rejoin
from _support.table_shapes import bare_shape
from derivations._tape_end_bundles import SLICE_AT, TAPE_END_BUNDLES

from exporters._corrupted_bundles import unmarked_copy
from fabulexa_forge.config.models import (
    CorruptConfig,
    ExportConfig,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
)
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.dimensional.windowing import (
    resolve_upsert_delivery,
    window_delivery_class,
)
from fabulexa_forge.exporters.query_spec import QuerySpec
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
title: Test export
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

_TIE_CONFIG = ExportConfig.model_validate(
    yaml.safe_load(
        f"""
title: Test export
mode: dimensional
incremental: {{sim_period_ns: {_PERIOD_NS}}}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {{grain: records, kind: customer}}
      key: [customer_id, valid_from]
      columns:
        - {{name: customer_id, from: record_id}}
        - {{name: loyalty, from: prop__state__loyalty}}
        - {{name: valid_from, derived: {{scd_window: valid_from}}}}
        - {{name: valid_to, derived: {{scd_window: valid_to}}}}
    - name: fact_fulfilment
      role: fact
      source: {{grain: history_interval, kind: order, property: state__fulfilment}}
      key: [order_id, valid_from]
      columns:
        - {{name: order_id, from: record_id}}
        - {{name: fulfilment, from: value}}
        - {{name: valid_from, from: sim_time}}
        - {{name: valid_to, from: lead_sim_time}}
"""
    )
)
"""An SCD-2 customer dimension versioned by `state__loyalty` and a
`history_interval` fact over order `state__fulfilment`."""

_CLOSING = "k01_at_slice_mutated"
"""The closing bundle (see the module docstring)."""

_TIES = {
    "collide_k01": ("dim_customer", "['customer_id', 'valid_from']", 0),
    "collide_o01": ("fact_fulfilment", "['order_id', 'valid_from']", 30),
}
"""Tied bundle -> the table whose key it repeats, that key as the refusal
names it, and the tie instant."""


def _unmarked_message(table: str, key: str) -> str:
    """Today's WindowKeyDuplicate refusal for `table` keyed `key`, verbatim."""
    return (
        f"table '{table}': key {key} is not unique at the window horizon"
        " (1 duplicated key values); an upsert-delivered table reconciles by key,"
        " so declare a key that identifies one row"
    )


def _window_key_notices(notices: list[Notice]) -> list[Notice]:
    """The `window-key-duplicate` notices among `notices`, in order."""
    return [notice for notice in notices if notice.code == WINDOW_KEY_DUPLICATE]


def _expected_notice_message(start_ns: int, end_ns: int, table: str) -> str:
    """The `window-key-duplicate` text for `table` over [start, end), one
    repeated key value."""
    return (
        f"window [{start_ns}, {end_ns}): table '{table}': 1 key value(s)"
        " repeat in the window's state; the window delivers the table as a"
        " snapshot (replace) instead of an upsert"
    )


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`clean` (the spanning fixture), `rejoin` (its rejoin variant),
    `marked` (o02 duplicated) and `unmarked` (the marked copy, marker
    stripped); each `_TIES` bundle and the `_CLOSING` bundle, each with its
    unmarked copy (`<name>_unmarked`)."""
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
    written = {
        "clean": clean,
        "rejoin": rejoin,
        "marked": marked,
        "unmarked": unmarked_copy(marked),
    }
    operations = {name: SPANNING_TIE_BUNDLES[name] for name in _TIES}
    operations[_CLOSING] = TAPE_END_BUNDLES[_CLOSING]
    for name, ops in operations.items():
        written[name] = run_corrupt(clean, ops, root / name, 1)
        written[f"{name}_unmarked"] = unmarked_copy(written[name])
    return written


def _drip(
    bundle: Path, warehouse: Path, config: ExportConfig = _CONFIG
) -> list[tuple[Window, list[Notice]]]:
    """`--next` over `bundle` under `config` into the DuckDB `warehouse`
    until drained; per emitting invocation, its window and every notice it
    delivered."""
    windows: list[tuple[Window, list[Notice]]] = []
    with open_emit(bundle) as emit:
        for _ in range(_MAX_WINDOWS):
            sink = RecordingNoticeSink()
            outcome = export_incremental_next(
                emit, config, warehouse, "duckdb", None, sink, None, supplements=()
            )
            if outcome.status == "drained":
                return windows
            assert outcome.window is not None
            windows.append((outcome.window, sink.notices))
    pytest.fail(f"the drip did not drain within {_MAX_WINDOWS} windows")


def _one_shot(bundle: Path, out: Path, config: ExportConfig = _CONFIG) -> None:
    """Export `config` over `bundle` into the DuckDB file `out`."""
    with open_emit(bundle) as emit:
        export_dimensional(
            emit, config, out, "duckdb", None, discard_notice_sink, None, ()
        )


def _write_mode(
    bundle: Path,
    window: Window,
    sink: NoticeSink,
    config: ExportConfig = _CONFIG,
    table: str = "fact_order",
) -> str:
    """`table`'s write mode in `window`'s compile of `config` over `bundle`."""
    dimensional = config.dimensional
    assert dimensional is not None
    with open_emit(bundle) as emit:
        specs = build_query_specs(
            emit, dimensional, None, window, sink, base_relations=None, tables=None
        )
    return next(spec.write_mode for spec in specs if spec.table_name == table)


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
        write_mode = _write_mode(bundles["marked"], window, sink)
        if window.end_ns > _O02_CREATED:
            expected = [
                _expected_notice_message(window.start_ns, window.end_ns, "fact_order")
            ]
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


def _end_spec(sql: str) -> QuerySpec:
    """A one-part end-horizon `fact_order` spec over `sql`, reading no staged
    relation."""
    return QuerySpec(
        table_name="fact_order",
        parts=(sql,),
        write_mode="upsert",
        shape=bare_shape("fact"),
    )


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
            emit,
            fact,
            _end_spec("SELECT 'a' AS order_id UNION ALL SELECT 'a'"),
            window,
            sink,
        )
        then = resolve_upsert_delivery(
            emit,
            fact,
            _end_spec("SELECT 'a' AS order_id UNION ALL SELECT 'b'"),
            window,
            sink,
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
    assert str(excinfo.value) == _unmarked_message("fact_order", "['order_id']")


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
        assert _write_mode(bundles[name], window, discard_notice_sink) == "upsert"


# ---------------------------------------------------------------------------
# Tier 2: a dimensional shape inherits the fallback through window()
# ---------------------------------------------------------------------------


def test_shaped_window_delivers_the_notice(bundles: dict[str, Path]) -> None:
    """`window()` over the marked bundle delivers `fact_order` as 'snapshot'
    (o02's two rows) with one `window-key-duplicate` notice."""
    sink = RecordingNoticeSink()
    with open_emit(bundles["marked"]) as emit:
        head = open_shaped_playback(emit, _CONFIG, None, sink)
        sink.notices.clear()
        answer = head.window(_PERIOD_NS, 2 * _PERIOD_NS, tables=["fact_order"])

    (table,) = answer
    assert isinstance(table, ShapedTable)
    assert table.delivery == "snapshot"
    assert table.table.column("order_id").to_pylist().count("o02") == 2
    assert [n.message for n in _window_key_notices(sink.notices)] == [
        _expected_notice_message(_PERIOD_NS, 2 * _PERIOD_NS, "fact_order")
    ]


# ---------------------------------------------------------------------------
# Claim 24, S4: a drip of a marked tied bundle (zero-length versions)
# ---------------------------------------------------------------------------


def _assert_drip_snapshots_from(
    bundle: Path, table: str, from_ns: int, tmp_path: Path
) -> None:
    """A drip of `bundle` under `_TIE_CONFIG` delivers `table` as 'replace'
    with exactly one `window-key-duplicate` notice in every window ending
    past `from_ns` (none for the other table), 'upsert' with none before;
    the drained warehouse equals the one-shot export."""
    windows = _drip(bundle, tmp_path / "drip.duckdb", _TIE_CONFIG)

    assert any(window.end_ns > from_ns for window, _ in windows)
    for window, notices in windows:
        if window.end_ns > from_ns:
            expected = [_expected_notice_message(window.start_ns, window.end_ns, table)]
            write_mode = "replace"
        else:
            expected = []
            write_mode = "upsert"
        assert [n.message for n in _window_key_notices(notices)] == expected
        assert (
            _write_mode(bundle, window, discard_notice_sink, _TIE_CONFIG, table)
            == write_mode
        )

    _one_shot(bundle, tmp_path / "one_shot.duckdb", _TIE_CONFIG)
    assert canonical_tables(tmp_path / "drip.duckdb") == canonical_tables(
        tmp_path / "one_shot.duckdb"
    )


def _assert_unmarked_drip_refuses(
    bundle: Path, table: str, key: str, tmp_path: Path
) -> None:
    """A drip of the unmarked `bundle` under `_TIE_CONFIG` refuses with
    today's WindowKeyDuplicate message for `table` keyed `key`."""
    with pytest.raises(ExportError) as excinfo:
        _drip(bundle, tmp_path / "drip.duckdb", _TIE_CONFIG)

    assert type(excinfo.value) is ExportError
    assert str(excinfo.value) == _unmarked_message(table, key)


@pytest.mark.parametrize("name", list(_TIES))
def test_marked_tie_drip_snapshots_every_window_from_the_tie(
    name: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Once the zero-length version exists, every window's state repeats its
    (id, valid_from), so every window from the tie instant on delivers the
    table as 'replace' with exactly one `window-key-duplicate` notice for it
    (and none for the other table); each window before the tie stays
    'upsert' with none. The drained warehouse equals the one-shot export.

    Guards against: the fallback to 'replace' never taken (the marked drip
    raises instead)."""
    table, _, tie_ns = _TIES[name]
    _assert_drip_snapshots_from(bundles[name], table, tie_ns, tmp_path)


@pytest.mark.parametrize("name", list(_TIES))
def test_unmarked_tie_drip_refuses_as_today(
    name: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The tied bundle with its marker stripped refuses with today's
    WindowKeyDuplicate message at the first window from the tie."""
    table, key, _ = _TIES[name]
    _assert_unmarked_drip_refuses(bundles[f"{name}_unmarked"], table, key, tmp_path)


# ---------------------------------------------------------------------------
# Claim 24, S5: a closing version where a version starts
# ---------------------------------------------------------------------------


def test_marked_closing_version_drip_snapshots_past_slice_at(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """k01's closing version starts at 100 where `gold` starts, so the
    window past `slice_at` repeats `[k01, 100]`: it delivers `dim_customer`
    as 'replace' with exactly one `window-key-duplicate` notice; every
    earlier window stays 'upsert' with none. The drained warehouse equals
    the one-shot export.

    Guards against: the fallback to 'replace' never taken (the marked drip
    raises instead)."""
    _assert_drip_snapshots_from(bundles[_CLOSING], "dim_customer", SLICE_AT, tmp_path)


def test_unmarked_closing_version_drip_refuses(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The closing bundle with its marker stripped refuses with today's
    WindowKeyDuplicate message at the window past `slice_at`."""
    _assert_unmarked_drip_refuses(
        bundles[f"{_CLOSING}_unmarked"],
        "dim_customer",
        "['customer_id', 'valid_from']",
        tmp_path,
    )
