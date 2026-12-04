"""The windowed event log's delta is the one-shot log's difference at its cutoffs.

A day-cadence drip of the recipe emit under a source config whose event log
audits a records source (`patient`) and a membership source
(`team.capacity__holders`), beside a `where`-narrowed state table that notices
once per horizon opened. Each window's delivered event-log rows are checked
against an independent oracle: the one-shot log of the emit sliced
(`slice_emit`) at the window's end cutoff minus the one-shot log sliced at its
start cutoff, `id` included, in order. The notice sequence is pinned as the
literal the code emitted before the windowed compile materialized its
truncated-tape relations (source.md § Incremental composition), so that change
is shown not to move a notice; the compile itself is checked to materialize the
event log's tape relations and no other unit's.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.slice_emit import slice_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.compare.engine import compare_datasets
from fabulexa_forge.compare.render import render_comparison_text
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.source.engine import (
    build_windowed_source_query_specs,
    export_source,
)
from fabulexa_forge.exporters.source.events import EVENT_LOG_COLUMNS
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.emit import Emit

#: The recipe emit's data spans days 1..3; sliced at the end of day 4 the
#: drip drains after four day-windows, the first and last of them empty.
_TAPE_END = 4 * DAY - 1
_WINDOWS = 4
_LOG = "audit_log"

_CONFIG = ExportConfig.model_validate(
    {
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "queues",
                    "kind": "engine__queue",
                    "where": {"prop__serves": ["team", "ward"]},
                }
            ],
            "events": {
                "name": _LOG,
                "sources": [
                    {"kind": "patient"},
                    {"membership": {"kind": "team", "property": "capacity__holders"}},
                ],
            },
        },
        "incremental": {"period": "day"},
    }
)

_OUTSIDE_DOMAIN = Notice(
    code="predicate-value-outside-domain",
    message=(
        "table 'queues': where value 'ward' for 'prop__serves' is outside the"
        " declared domain; it contributes no rows"
    ),
)
#: Captured from the unfixed code: the plan builds at both horizons of every
#: window (the event log is selected), so the plan notice arrives twice per
#: window, and the drained call compiles nothing.
_DRIP_NOTICES = (_OUTSIDE_DOMAIN,) * (2 * _WINDOWS)

LogRow = tuple[object, ...]


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe emit with `slice_at` bounding its data (the drip's drain point)."""
    recipe_emit = tmp_path_factory.mktemp("recipe_emit")
    build_recipe_emit(recipe_emit)
    return slice_emit(
        recipe_emit, tmp_path_factory.mktemp("bounded") / "emit", _TAPE_END
    )


def _anchor(emit: "Emit") -> "EffectiveAnchor":
    """The emit's own `runtime` anchor, resolved the way the CLI does."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the recipe emit declares a runtime block"
    return anchor


def _log_rows(db: Path) -> list[LogRow]:
    """The event log's rows in stored order (the warehouse's append order)."""
    cols = ", ".join(f'"{c}"' for c in EVENT_LOG_COLUMNS)
    with duckdb.connect(str(db), read_only=True) as conn:
        return conn.execute(f'SELECT {cols} FROM "{_LOG}" ORDER BY rowid').fetchall()


def _one_shot_log_at(emit_dir: Path, cutoff: int, work: Path) -> list[LogRow]:
    """The one-shot event log of the emit sliced at `cutoff` (inclusive)."""
    sliced = slice_emit(emit_dir, work / f"sliced_{cutoff}", cutoff)
    out = work / f"one_shot_{cutoff}.duckdb"
    with open_emit(sliced) as emit:
        export_source(
            emit, _CONFIG, out, "duckdb", _anchor(emit), discard_notice_sink, None
        )
    return _log_rows(out)


def _drip_window(emit_dir: Path, warehouse: Path, sink: RecordingNoticeSink) -> str:
    with open_emit(emit_dir) as emit:
        outcome = export_incremental_next(
            emit,
            _CONFIG,
            warehouse,
            "duckdb",
            _anchor(emit),
            sink,
            None,
            supplements=(),
        )
    return outcome.status


def _drip_deliveries(
    emit_dir: Path, warehouse: Path, sink: RecordingNoticeSink
) -> list[tuple[int, int, list[LogRow]]]:
    """Drip to drained; per window, (start_ns, end_ns, its delivered log rows)."""
    deliveries: list[tuple[int, int, list[LogRow]]] = []
    delivered = 0
    for _ in range(_WINDOWS):
        assert _drip_window(emit_dir, warehouse, sink) == "emitted"
        rows = _log_rows(warehouse)
        with duckdb.connect(str(warehouse), read_only=True) as conn:
            bounds = conn.execute(
                "SELECT start_ns, end_ns FROM _export_windows"
                " ORDER BY window_index DESC LIMIT 1"
            ).fetchone()
        assert bounds is not None
        deliveries.append((int(bounds[0]), int(bounds[1]), rows[delivered:]))
        delivered = len(rows)
    assert _drip_window(emit_dir, warehouse, sink) == "drained"
    return deliveries


@pytest.fixture(scope="module")
def drip(
    emit_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, list[tuple[int, int, list[LogRow]]], RecordingNoticeSink]:
    """One drip to drained: the warehouse, each window's delivery, the notices."""
    warehouse = tmp_path_factory.mktemp("drip") / "warehouse.duckdb"
    sink = RecordingNoticeSink()
    return warehouse, _drip_deliveries(emit_dir, warehouse, sink), sink


def test_each_window_delivers_the_one_shot_difference_at_its_cutoffs(
    emit_dir: Path,
    drip: tuple[Path, list[tuple[int, int, list[LogRow]]], RecordingNoticeSink],
    tmp_path: Path,
) -> None:
    """Window k's rows = one-shot log at end cutoff minus at start cutoff, in order."""
    _, deliveries, _ = drip
    cutoffs = sorted({end_ns - 1 for _, end_ns, _ in deliveries})
    log_at = {c: _one_shot_log_at(emit_dir, c, tmp_path) for c in cutoffs}
    for start_ns, end_ns, delivered in deliveries:
        at_end = log_at[end_ns - 1]
        at_start = log_at[start_ns - 1] if start_ns else []
        assert at_end[: len(at_start)] == at_start
        assert delivered == at_end[len(at_start) :]


def test_drip_notice_sequence_is_unchanged(
    drip: tuple[Path, list[tuple[int, int, list[LogRow]]], RecordingNoticeSink],
) -> None:
    """The drip emits exactly the notice sequence the unfixed code emitted."""
    _, _, sink = drip
    assert tuple(sink.notices) == _DRIP_NOTICES


def test_empty_window_delivers_nothing_and_consumes_no_id(
    drip: tuple[Path, list[tuple[int, int, list[LogRow]]], RecordingNoticeSink],
) -> None:
    """The empty first window delivers no row; the next window's ids start at 1."""
    _, deliveries, _ = drip
    first, second = deliveries[0][2], deliveries[1][2]
    assert first == []
    assert second
    assert [row[0] for row in second] == list(range(1, len(second) + 1))


def test_drained_warehouse_equals_the_one_shot_export(
    emit_dir: Path,
    drip: tuple[Path, list[tuple[int, int, list[LogRow]]], RecordingNoticeSink],
    tmp_path: Path,
) -> None:
    """The drained warehouse's author tables equal the one-shot export."""
    warehouse, _, _ = drip
    expected = tmp_path / "one_shot.duckdb"
    with open_emit(emit_dir) as emit:
        export_source(
            emit, _CONFIG, expected, "duckdb", _anchor(emit), discard_notice_sink, None
        )
    result = compare_datasets(expected, warehouse, tables=["queues", _LOG])
    assert result.equal, render_comparison_text(result)


def test_only_the_event_log_materializes_its_tape_relations(emit_dir: Path) -> None:
    """The log's two horizon wraps declare the tape relations AS MATERIALIZED
    (one derivation per query, source.md § Incremental composition); the state
    table's wrap inlines."""
    window = Window(index=None, start_ns=DAY, end_ns=2 * DAY, label="")
    with open_emit(emit_dir) as emit:
        specs = build_windowed_source_query_specs(
            emit,
            _CONFIG,
            _anchor(emit),
            resolve_election(emit.sidecar, _CONFIG.keys),
            window,
            discard_notice_sink,
            tables=None,
        )
    by_name = {spec.table_name: spec.sql for spec in specs}
    assert by_name[_LOG].count('"history" AS MATERIALIZED (') == 2
    assert "AS MATERIALIZED" not in by_name["queues"]
