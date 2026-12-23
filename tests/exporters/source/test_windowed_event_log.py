"""The windowed event log's delta is the one-shot log's difference at its cutoffs.

A day-cadence drip of the recipe emit under a source config whose event log
audits a records source (`patient`) and a membership source
(`team.capacity__holders`), beside a `where`-narrowed state table whose
`where` also names a column absent from the emit, marked as a corrupted
bundle, so it notices once per plan build. Each window's delivered event-log
rows are checked against an independent oracle: the one-shot log of the emit
sliced (`slice_emit`) at the window's end cutoff minus the one-shot log sliced
at its start cutoff, `id` included, in order. The windowed compile opens the
end horizon only, so the plan notice arrives once per window; an
out-of-domain `where` value is refused at the first window; each unit's
compile is checked to bind the end horizon's staged relations it reads, and
only those, with no `MATERIALIZED`.

The one-horizon log (`build_event_log_window_sql`, the end horizon narrowed to
the window): its rows equal the two-horizon composition `end EXCEPT ALL start`
it replaced at every window, it narrows exactly at `start_ns`, and its peak
buffer memory stays near the one-shot log's.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupted_marker import ABSENT_WHERE, mark_bundle
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.query_peak import measure_query_peak
from _support.slice_emit import slice_emit
from derivations._fold_emits import write_wide_fold_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.compare.engine import compare_datasets
from fabulexa_forge.compare.render import render_comparison_text
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.errors import PredicateValueOutsideDomain
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.horizon import compose_window_delta_sql
from fabulexa_forge.exporters.source import engine as source_engine
from fabulexa_forge.exporters.source.engine import (
    build_source_query_specs,
    build_windowed_source_query_specs,
    export_source,
)
from fabulexa_forge.exporters.source.events import (
    EVENT_LOG_COLUMNS,
    build_event_log_sql,
    build_event_log_window_sql,
)
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.incremental.windows import Window, derive_window
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

#: The recipe emit's data spans days 1..3; sliced at the end of day 4 the
#: drip drains after four day-windows, the first and last of them empty.
_TAPE_END = 4 * DAY - 1
_WINDOWS = 4
_LOG = "audit_log"


def _config(serves: list[str]) -> ExportConfig:
    """The drip's source config, its state table narrowed to `serves`."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "source",
            "source": {
                "tables": [
                    {
                        "name": "queues",
                        "kind": "engine__queue",
                        "where": {"prop__serves": serves, **ABSENT_WHERE},
                    }
                ],
                "events": {
                    "name": _LOG,
                    "sources": [
                        {"kind": "patient"},
                        {
                            "membership": {
                                "kind": "team",
                                "property": "capacity__holders",
                            }
                        },
                    ],
                },
            },
            "incremental": {"period": "day"},
        }
    )


_CONFIG = _config(["team"])

#: The plan builds at the end horizon only, so the plan notice arrives once per
#: window, and the drained call compiles nothing.
_DRIP_NOTICE_CODES = [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE] * _WINDOWS

LogRow = tuple[object, ...]


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe emit with `slice_at` bounding its data (the drip's drain
    point), marked as a corrupted bundle."""
    recipe_emit = tmp_path_factory.mktemp("recipe_emit")
    build_recipe_emit(recipe_emit)
    return mark_bundle(
        slice_emit(recipe_emit, tmp_path_factory.mktemp("bounded") / "emit", _TAPE_END)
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


def _drip_window(
    emit_dir: Path,
    warehouse: Path,
    sink: "NoticeSink",
    config: ExportConfig = _CONFIG,
) -> str:
    with open_emit(emit_dir) as emit:
        outcome = export_incremental_next(
            emit,
            config,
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


def test_drip_notices_once_per_window(
    drip: tuple[Path, list[tuple[int, int, list[LogRow]]], RecordingNoticeSink],
) -> None:
    """Each window's one plan build emits its plan notice once."""
    _, _, sink = drip
    assert [n.code for n in sink.notices] == _DRIP_NOTICE_CODES


def test_drip_refuses_an_out_of_domain_value_at_its_first_window(
    emit_dir: Path, tmp_path: Path
) -> None:
    """A `where` value outside the declared domain is refused at the first
    window's plan build, naming the element and the unit."""
    with pytest.raises(
        PredicateValueOutsideDomain,
        match=r"(?s)source\.tables\[queues\]\.where\.prop__serves:.*'ward'",
    ):
        _drip_window(
            emit_dir,
            tmp_path / "warehouse.duckdb",
            discard_notice_sink,
            _config(["team", "ward"]),
        )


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


def _binding(staged: Mapping[str, str], name: str) -> str:
    """The horizon wrap's CTE binding of base relation `name` to its staged
    read."""
    return f'"{name}" AS ({staged[name]})'


def test_each_unit_binds_the_staged_relations_it_reads(emit_dir: Path) -> None:
    """Each unit's horizon wrap binds the end horizon's staged relations — the
    log's records arm `history` once, its membership arm none — and only the
    base tables the unit reads; none is
    declared MATERIALIZED (a relation is derived once per horizon by staging,
    source.md § Incremental composition)."""
    window = Window(index=None, start_ns=DAY, end_ns=2 * DAY, label="")
    with open_emit(emit_dir) as emit:
        staged = open_truncated_tape(
            emit.sidecar, require_single_branch(emit.sidecar), window.end_ns - 1
        ).base_relations
        specs = build_windowed_source_query_specs(
            emit,
            _CONFIG,
            _anchor(emit),
            resolve_election(emit.sidecar, _CONFIG.keys),
            window,
            discard_notice_sink,
            tables=None,
        )
    by_name = {spec.table_name: spec for spec in specs}
    (log_arms,) = [r for r in by_name[_LOG].staged if r.single_read]
    log_text = "\n".join(log_arms.statements)
    queues = by_name["queues"].sql

    assert [s.count(_binding(staged, "history")) for s in log_arms.statements] == [
        1,
        0,
    ]
    assert _binding(staged, "records__patient") in log_text
    assert _binding(staged, "records__engine__queue") not in log_text
    assert _binding(staged, "records__engine__queue") in queues
    assert _binding(staged, "records__patient") not in queues
    assert all(
        "MATERIALIZED" not in sql
        for sql in (by_name[_LOG].sql, queues, *log_arms.statements)
    )


# ---------------------------------------------------------------------------
# The one-horizon event log: identity with the two-horizon composition, the
# narrowing boundary, the one tape it opens, and the peak it buys.
# ---------------------------------------------------------------------------


@pytest.fixture
def emit(emit_dir: Path) -> Iterator[Emit]:
    """The bounded emit, open for one test: a connection held across tests
    would share the database with this module's other `open_emit(emit_dir)`
    calls and collide on the reader's function registration."""
    with open_emit(emit_dir) as opened:
        yield opened


def _windows(emit: Emit) -> list[Window]:
    """The day drip's windows, in cursor order."""
    assert _CONFIG.incremental is not None
    incremental = _CONFIG.incremental
    return [derive_window(k, incremental, _anchor(emit)) for k in range(_WINDOWS)]


def _windowed_log_spec(
    emit: Emit,
    config: ExportConfig,
    anchor: EffectiveAnchor,
    window: Window,
    notice_sink: NoticeSink,
) -> QuerySpec:
    """The windowed compile's event-log spec, the log alone selected."""
    assert config.source is not None and config.source.events is not None
    (spec,) = build_windowed_source_query_specs(
        emit,
        config,
        anchor,
        resolve_election(emit.sidecar, config.keys),
        window,
        notice_sink,
        tables=[config.source.events.name],
    )
    return spec


def _window_log_rows(emit: Emit, start_ns: int, end_ns: int) -> list[LogRow]:
    """The recipe drip config's windowed log rows over [start_ns, end_ns)."""
    window = Window(index=None, start_ns=start_ns, end_ns=end_ns, label="")
    spec = _windowed_log_spec(emit, _CONFIG, _anchor(emit), window, discard_notice_sink)
    return emit.query(spec.sql, ())


def _horizon_log_sql(emit: Emit, at_sim_time: int) -> str:
    """The full log over the truncated tape at one horizon (the windowed render
    from instant 0), its tape relations and its staged arms registered on
    `emit` — one operand of the two-horizon composition."""
    tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), at_sim_time
    )
    emit.register_staged(tape.staged)
    plan = build_source_plan(
        emit.with_sidecar(tape.sidecar),
        _CONFIG,
        _anchor(emit),
        resolve_election(emit.sidecar, _CONFIG.keys),
        discard_notice_sink,
    )
    assert plan.events is not None
    log = build_event_log_window_sql(
        plan.sidecar, plan.fork_path, plan.events, plan.anchor, 0, tape.base_relations
    )
    emit.register_staged((log.staged,))
    return log.sql


def _two_horizon_delta_sql(emit: Emit, window: Window) -> str:
    """`end EXCEPT ALL start`: the windowed log as composed before one horizon."""
    return compose_window_delta_sql(
        _horizon_log_sql(emit, window.end_ns - 1),
        _horizon_log_sql(emit, window.start_ns - 1),
        EVENT_LOG_COLUMNS,
    )


def _leaves_a_join_delivered_earlier(deliveries: list[list[LogRow]]) -> bool:
    """Whether some window delivers a `destroy` (a membership leave) of an
    item whose `create` an earlier window delivered."""
    created: set[tuple[object, object]] = set()
    for rows in deliveries:
        if any(row[3] == "destroy" and (row[1], row[2]) in created for row in rows):
            return True
        created.update((row[1], row[2]) for row in rows if row[3] == "create")
    return False


def test_windowed_log_equals_the_two_horizon_composition(emit: Emit) -> None:
    """Every window's log rows, `id` included and in order, equal `end EXCEPT
    ALL start` — the empty first window, and a window delivering a membership
    leave whose join an earlier window delivered, among them."""
    deliveries = [
        _window_log_rows(emit, window.start_ns, window.end_ns)
        for window in _windows(emit)
    ]
    expected = [
        emit.query(_two_horizon_delta_sql(emit, window), ())
        for window in _windows(emit)
    ]
    assert deliveries == expected
    assert deliveries[0] == []
    assert _leaves_a_join_delivered_earlier(deliveries)


def test_an_event_at_start_ns_belongs_to_the_window_starting_there(
    emit: Emit,
) -> None:
    """A patient's creation instant: the window starting there delivers its
    events, the window ending there does not, and with the rest of the tape
    the three are the whole log, densely numbered."""
    ((instant,),) = emit.query(
        'SELECT max("created_sim_time") FROM "records__patient"', ()
    )
    assert isinstance(instant, int) and instant > 0
    before = [row[0] for row in _window_log_rows(emit, 0, instant)]
    at = [row[0] for row in _window_log_rows(emit, instant, instant + 1)]
    after = [row[0] for row in _window_log_rows(emit, instant + 1, _TAPE_END + 1)]
    assert at
    assert before + at + after == list(range(1, len(before + at + after) + 1))


def test_from_sim_time_zero_is_the_whole_log(emit: Emit) -> None:
    """`build_event_log_window_sql` from instant 0 returns `build_event_log_sql`'s
    rows, in order."""
    plan = build_source_plan(
        emit,
        _CONFIG,
        _anchor(emit),
        resolve_election(emit.sidecar, _CONFIG.keys),
        discard_notice_sink,
    )
    assert plan.events is not None
    whole = build_event_log_sql(plan.sidecar, plan.fork_path, plan.events, plan.anchor)
    windowed = build_event_log_window_sql(
        plan.sidecar, plan.fork_path, plan.events, plan.anchor, 0, None
    )
    emit.register_staged((whole.staged,))
    rows = emit.query(whole.sql, ())
    assert rows
    emit.register_staged((windowed.staged,))
    assert emit.query(windowed.sql, ()) == rows


class _CountingTapeOpener:
    """Stands in for the engine's `open_truncated_tape`, recording each cutoff."""

    def __init__(self) -> None:
        self.cutoffs: list[int] = []

    def __call__(self, sidecar: Sidecar, fork_path: str, at_sim_time: int) -> object:
        self.cutoffs.append(at_sim_time)
        return open_truncated_tape(sidecar, fork_path, at_sim_time)


def test_windowed_compile_opens_the_end_horizon_only(
    emit: Emit, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the event log selected, the compile opens the tape once, at the
    window's end cutoff, and the plan notice arrives once."""
    opener = _CountingTapeOpener()
    monkeypatch.setattr(source_engine, "open_truncated_tape", opener)
    sink = RecordingNoticeSink()
    window = _windows(emit)[2]
    build_windowed_source_query_specs(
        emit,
        _CONFIG,
        _anchor(emit),
        resolve_election(emit.sidecar, _CONFIG.keys),
        window,
        sink,
        tables=None,
    )
    assert opener.cutoffs == [window.end_ns - 1]
    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]


#: The memory fixture: one wide kind (`write_wide_fold_emit`), every property
#: tracked and audited, so the log's records arm lags twelve after-images over
#: every change; the measured window is the tape's last.
_WIDE_KIND = "host"
_WIDE_LOG = "host_log"
_WIDE_CONFIG = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "source",
        "source": {"events": {"name": _WIDE_LOG, "sources": [{"kind": _WIDE_KIND}]}},
    }
)
_WIDE_WINDOW = Window(index=None, start_ns=180, end_ns=400, label="")
_WIDE_ANCHOR = resolve_effective_anchor(None, None, datetime(2026, 1, 1), "UTC")
#: 2.17x above the shipped ratio (test docstring).
_PEAK_RATIO_LIMIT = 7.5


@pytest.fixture(scope="module")
def wide_emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """40 records of one kind, 12 tracked properties, 20 changes each in (0, 200)."""
    dest = tmp_path_factory.mktemp("wide_emit")
    write_wide_fold_emit(
        dest,
        kind=_WIDE_KIND,
        records=40,
        tracked_count=12,
        changes_per_property=20,
        seed=7,
    )
    return dest


def _wide_log_spec(emit_dir: Path, window: Window | None) -> QuerySpec:
    """The wide log's compiled spec: windowed, or the one-shot when None."""
    assert _WIDE_ANCHOR is not None
    with open_emit(emit_dir) as emit:
        if window is not None:
            return _windowed_log_spec(
                emit, _WIDE_CONFIG, _WIDE_ANCHOR, window, discard_notice_sink
            )
        plan = build_source_plan(
            emit,
            _WIDE_CONFIG,
            _WIDE_ANCHOR,
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
        )
    (log_spec,) = [
        spec
        for spec in build_source_query_specs(plan)
        if spec.shape.form == "change_log"
    ]
    return log_spec


def test_windowed_log_peak_stays_near_its_one_shot(
    wide_emit_dir: Path, tmp_path: Path
) -> None:
    """The last window's log spec's DuckDB peak buffer memory, on one thread,
    is at most `_PEAK_RATIO_LIMIT` times the one-shot log spec's.

    The log reads the end horizon's staged relations, each built once before
    the log runs, the build statements counted in the peak. Shipped:
    112,197,632 / 32,509,952 bytes = 3.45; the limit sits 2.17x above it.
    That the compile opens one horizon only is guarded by
    `test_windowed_compile_opens_the_end_horizon_only`, not by peak.

    Guards against: the windowed log peaking past the limit of its one-shot.
    """
    with open_emit(wide_emit_dir) as emit:
        sidecar = emit.sidecar
    end_tape = open_truncated_tape(
        sidecar, require_single_branch(sidecar), _WIDE_WINDOW.end_ns - 1
    )
    windowed_spec = _wide_log_spec(wide_emit_dir, _WIDE_WINDOW)
    windowed, delivered = measure_query_peak(
        wide_emit_dir,
        windowed_spec.parts,
        (*end_tape.staged, *windowed_spec.staged),
        tmp_path / "w.json",
    )
    one_shot_spec = _wide_log_spec(wide_emit_dir, None)
    one_shot, _ = measure_query_peak(
        wide_emit_dir, one_shot_spec.parts, one_shot_spec.staged, tmp_path / "o.json"
    )
    assert delivered
    assert windowed / one_shot <= _PEAK_RATIO_LIMIT, (windowed, one_shot)
