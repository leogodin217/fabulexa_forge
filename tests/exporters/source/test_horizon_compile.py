"""The source horizon compile (`build_source_horizon_specs`): the one compile
at an inclusive truncated-tape position that shaped `state(T)` and the
windowed compile both run.

Over the spanning fixture (`_support/spanning.py`) under the spanning source
shape — every table and an event log over every kind — plus, where a plan
notice must be in play, the conflicting copy marked as a corrupted bundle and
one customer table whose `where` also names an absent column, which notices
once per plan build; and over the recipe
emit (`build_recipe_emit`), whose day-scale instants let the log's
`occurred_at` place an event against a sim time and whose first event lies
at 50. Oracles: the full-export compile (`build_source_query_specs`) of the
emit sliced at T (`slice_emit`, which shares no code with the tape) and of
the whole emit; the plan built over the tape's sidecar view for the plan's
own notices.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from _support.corrupted_marker import ABSENT_WHERE, mark_bundle
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.slice_emit import slice_emit
from _support.spanning import CONFLICTING_K01_ROW, write_spanning
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.config.models import (
    MembershipRef,
    SourceEventsDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
)
from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.exporters.election import (
    ELECTED_KEY_DUPLICATE_CODE,
    resolve_election,
)
from fabulexa_forge.exporters.query_spec import register_spec_staging
from fabulexa_forge.exporters.source import engine as source_engine
from fabulexa_forge.exporters.source.engine import (
    build_source_horizon_specs,
    build_source_query_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.exporters.source.events import EVENT_LOG_COLUMNS
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.reader.emit import open_emit

from ._spanning_helpers import resolved_anchor, source_config

if TYPE_CHECKING:
    from collections.abc import Collection, Iterator
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.notices import Notice, NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

# ---------------------------------------------------------------------------
# Configs and fixtures
# ---------------------------------------------------------------------------

_LOG = "log"
_HOLDERS = MembershipRef(kind="courier", property="capacity__holders")
_SPANNING_TABLES = (
    SourceTableDecl(name="customers", kind="customer"),
    SourceTableDecl(name="couriers", kind="courier"),
    SourceTableDecl(name="depots", kind="depot"),
    SourceTableDecl(name="orders", kind="order"),
    SourceTableDecl(name="parcels", kind="parcel"),
    SourceTableDecl(name="holders", membership=_HOLDERS),
)
_SPANNING_LOG = SourceEventsDecl(
    name=_LOG,
    sources=(
        *(
            SourceEventSourceDecl(kind=kind)
            for kind in ("customer", "courier", "depot", "order", "parcel")
        ),
        SourceEventSourceDecl(membership=_HOLDERS),
    ),
)
_SPANNING = source_config(*_SPANNING_TABLES, events=_SPANNING_LOG)
"""The spanning source shape: every table and an event log over every kind."""

_NOTICING_KEYED = source_config(
    *_SPANNING_TABLES,
    SourceTableDecl(
        name="segment_customers",
        kind="customer",
        where={"prop__segment": ["retail"], **ABSENT_WHERE},
    ),
    keys={"customer": "record_index"},
    events=_SPANNING_LOG,
)
"""The spanning shape with `customer` elected by `record_index`, plus a table
whose `where` also names an absent column: on the marked conflicting copy, a
'column-absent-from-corrupted-bundle' plan notice on every plan build."""

_NO_CUSTOMER_SURFACE = frozenset({"couriers", "depots"})
"""Two units of `_NOTICING_KEYED` that render no `customer` surface."""

_RECIPE = source_config(
    SourceTableDecl(
        name="queues",
        kind="engine__queue",
        where={"prop__serves": ["team"]},
    ),
    events=SourceEventsDecl(
        name=_LOG,
        sources=(
            SourceEventSourceDecl(kind="patient"),
            SourceEventSourceDecl(
                membership=MembershipRef(kind="team", property="capacity__holders")
            ),
        ),
    ),
)
"""The recipe emit's queues (narrowed by a declared value) and a log over a
records source and a membership source, every event at a day-scale instant."""

#: The recipe emit's first records are created at 50, its first log event at
#: one day; past its `slice_at` (three days) the tape is the whole emit.
_RECIPE_FIRST_EVENT = 50
_RECIPE_PAST_SLICE_AT = 10 * DAY

LogRow = tuple[object, ...]


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformant spanning fixture's emit directory."""
    emit_dir = tmp_path_factory.mktemp("spanning")
    write_spanning(emit_dir, None)
    return emit_dir


@pytest.fixture(scope="module")
def conflicting_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture under `CONFLICTING_K01_ROW` (k01 carries 0 and 7),
    marked as a corrupted bundle."""
    emit_dir = tmp_path_factory.mktemp("conflicting")
    write_spanning(emit_dir, CONFLICTING_K01_ROW)
    return mark_bundle(emit_dir)


@pytest.fixture(scope="module")
def recipe_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe emit's directory."""
    emit_dir = tmp_path_factory.mktemp("recipe")
    build_recipe_emit(emit_dir)
    return emit_dir


@pytest.fixture
def spanning(spanning_dir: Path) -> Iterator[Emit]:
    """The conformant spanning emit, open for one test."""
    with open_emit(spanning_dir) as opened:
        yield opened


@pytest.fixture
def conflicting(conflicting_dir: Path) -> Iterator[Emit]:
    """The conflicting-copy spanning emit, open for one test."""
    with open_emit(conflicting_dir) as opened:
        yield opened


@pytest.fixture
def recipe(recipe_dir: Path) -> Iterator[Emit]:
    """The recipe emit, open for one test."""
    with open_emit(recipe_dir) as opened:
        yield opened


# ---------------------------------------------------------------------------
# Compile helpers and oracles
# ---------------------------------------------------------------------------


def _horizon(
    emit: Emit,
    config: ExportConfig,
    at_sim_time: int,
    log_from_sim_time: int,
    notice_sink: NoticeSink,
    tables: Collection[str] | None = None,
) -> list[QuerySpec]:
    """The horizon compile of `config` at one position."""
    return build_source_horizon_specs(
        emit,
        config,
        resolved_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        at_sim_time,
        log_from_sim_time,
        notice_sink,
        tables=tables,
    )


def _windowed(
    emit: Emit,
    config: ExportConfig,
    window: Window,
    notice_sink: NoticeSink,
    tables: Collection[str] | None,
) -> list[QuerySpec]:
    """The windowed compile of `config` over one window."""
    return build_windowed_source_query_specs(
        emit,
        config,
        resolved_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        window,
        notice_sink,
        tables=tables,
    )


def _full_specs(emit: Emit, config: ExportConfig) -> tuple[QuerySpec, ...]:
    """The full-export compile of `config` over the open emit, its staged
    relations registered on it."""
    plan = build_source_plan(
        emit,
        config,
        resolved_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        discard_notice_sink,
    )
    specs = build_source_query_specs(plan)
    register_spec_staging(emit, specs)
    return specs


def _log_of(emit: Emit, specs: Collection[QuerySpec]) -> list[LogRow]:
    """The rows of the one event-log spec, in its order."""
    (log_spec,) = [spec for spec in specs if spec.shape.form == "change_log"]
    return emit.query(log_spec.sql, ())


def _plan_notices(emit: Emit, config: ExportConfig, at_sim_time: int) -> list[Notice]:
    """The notices of the plan built over the tape's sidecar view at one position."""
    tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), at_sim_time
    )
    sink = RecordingNoticeSink()
    build_source_plan(
        emit.with_sidecar(tape.sidecar),
        config,
        resolved_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        sink,
    )
    return sink.notices


def _elected_key_notices(notices: list[Notice]) -> list[Notice]:
    """The `elected-key-duplicate` notices among `notices`, in order."""
    return [n for n in notices if n.code == ELECTED_KEY_DUPLICATE_CODE]


def _occurred_at(row: LogRow) -> datetime:
    """One log row's `occurred_at` (the recipe anchor renders a naive UTC one)."""
    occurred_at = row[EVENT_LOG_COLUMNS.index("occurred_at")]
    assert isinstance(occurred_at, datetime)
    return occurred_at


def _described(emit: Emit, sql: str) -> list[tuple[object, ...]]:
    """The output columns of one compiled SELECT, as DuckDB `DESCRIBE`s them."""
    return emit.query(f"DESCRIBE {sql}", ())


# ---------------------------------------------------------------------------
# The log prefix at log_from 0
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("at_sim_time", [0, 25, 30, 60])
def test_log_from_zero_is_the_one_shot_log_through_t(
    spanning: Emit, spanning_dir: Path, tmp_path: Path, at_sim_time: int
) -> None:
    """At T inside the tape with `log_from_sim_time = 0`, the log's rows are
    the one-shot log of the emit sliced at T, row for row, `id` included and
    dense 1..n — the whole emit's one-shot log's leading prefix; every spec is
    `create`, in plan order, the log last."""
    specs = _horizon(spanning, _SPANNING, at_sim_time, 0, discard_notice_sink)
    rows = _log_of(spanning, specs)
    with open_emit(slice_emit(spanning_dir, tmp_path / "sliced", at_sim_time)) as cut:
        sliced = _log_of(cut, _full_specs(cut, _SPANNING))
    full_specs = _full_specs(spanning, _SPANNING)
    assert rows
    assert rows == sliced
    assert [row[0] for row in rows] == list(range(1, len(rows) + 1))
    assert rows == _log_of(spanning, full_specs)[: len(rows)]
    assert [spec.table_name for spec in specs] == [
        spec.table_name for spec in full_specs
    ]
    assert specs[-1].shape.form == "change_log"
    assert {spec.write_mode for spec in specs} == {"create"}


# ---------------------------------------------------------------------------
# log_from narrowing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("log_from_sim_time", [2 * DAY, 2 * DAY + DAY // 2])
@pytest.mark.parametrize("at_sim_time", [2 * DAY + DAY // 2, _RECIPE_PAST_SLICE_AT])
def test_log_from_keeps_the_whole_tape_rows_at_or_after_it(
    recipe: Emit, at_sim_time: int, log_from_sim_time: int
) -> None:
    """With `log_from_sim_time = S`, the log is exactly the `S = 0` log's rows
    whose event instant is at or after S, each with the same `id`; an event
    at S is kept and an earlier one dropped."""
    whole = _log_of(
        recipe, _horizon(recipe, _RECIPE, at_sim_time, 0, discard_notice_sink)
    )
    kept = _log_of(
        recipe,
        _horizon(recipe, _RECIPE, at_sim_time, log_from_sim_time, discard_notice_sink),
    )
    anchor = resolved_anchor(recipe)
    instant = (
        anchor.start_instant + timedelta(microseconds=log_from_sim_time // 1000)
    ).replace(tzinfo=None)
    assert kept == [row for row in whole if _occurred_at(row) >= instant]
    assert any(_occurred_at(row) == instant for row in kept)
    assert len(kept) < len(whole)


# ---------------------------------------------------------------------------
# Before the first event: empty and typed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("emit_fixture", "config", "at_sim_time"),
    [
        ("recipe", _RECIPE, -1),
        ("recipe", _RECIPE, _RECIPE_FIRST_EVENT - 1),
        ("conflicting", _NOTICING_KEYED, -1),
    ],
    ids=["recipe-negative", "recipe-before-first-event", "conflicting-negative"],
)
def test_before_the_first_event_every_table_is_empty_and_typed(
    request: pytest.FixtureRequest,
    emit_fixture: str,
    config: ExportConfig,
    at_sim_time: int,
) -> None:
    """A negative T and one below the first event instant: every table and the
    log have zero rows, each typed as the full export's; the only notices are
    the plan's (an empty tape duplicates no elected key)."""
    emit: Emit = request.getfixturevalue(emit_fixture)
    sink = RecordingNoticeSink()
    specs = _horizon(emit, config, at_sim_time, 0, sink)
    full_specs = _full_specs(emit, config)
    assert [spec.table_name for spec in specs] == [
        spec.table_name for spec in full_specs
    ]
    for spec, full in zip(specs, full_specs, strict=True):
        assert _described(emit, spec.sql) == _described(emit, full.sql)
        assert emit.query(spec.sql, ()) == [], spec.table_name
    assert sink.notices == _plan_notices(emit, config, at_sim_time)
    later = _horizon(emit, config, _RECIPE_FIRST_EVENT, 0, discard_notice_sink)
    assert any(emit.query(spec.sql, ()) for spec in later)


# ---------------------------------------------------------------------------
# One truncated tape per call
# ---------------------------------------------------------------------------


class _CountingTapeOpener:
    """Stands in for the engine's `open_truncated_tape`, recording each cutoff."""

    def __init__(self) -> None:
        self.cutoffs: list[int] = []

    def __call__(self, sidecar: Sidecar, fork_path: str, at_sim_time: int) -> object:
        self.cutoffs.append(at_sim_time)
        return open_truncated_tape(sidecar, fork_path, at_sim_time)


@pytest.mark.parametrize(("at_sim_time", "log_from_sim_time"), [(30, 0), (60, 20)])
def test_one_call_opens_one_tape_at_its_position(
    spanning: Emit,
    monkeypatch: pytest.MonkeyPatch,
    at_sim_time: int,
    log_from_sim_time: int,
) -> None:
    """One call opens exactly one truncated tape, at `at_sim_time`."""
    opener = _CountingTapeOpener()
    monkeypatch.setattr(source_engine, "open_truncated_tape", opener)
    _horizon(spanning, _SPANNING, at_sim_time, log_from_sim_time, discard_notice_sink)
    assert opener.cutoffs == [at_sim_time]


# ---------------------------------------------------------------------------
# The elected-key notice
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("at_sim_time", [0, 50, 150])
def test_elected_key_notice_follows_the_plan_notices_once_per_call(
    conflicting: Emit, at_sim_time: int
) -> None:
    """On the conflicting copy with `customer` elected by `record_index`, each
    call delivers its plan notices, then exactly one `elected-key-duplicate`."""
    plan_notices = _plan_notices(conflicting, _NOTICING_KEYED, at_sim_time)
    first, second = RecordingNoticeSink(), RecordingNoticeSink()
    for sink in (first, second):
        _horizon(conflicting, _NOTICING_KEYED, at_sim_time, 0, sink)
    assert [n.code for n in plan_notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]
    assert not _elected_key_notices(plan_notices)
    assert second.notices == first.notices
    assert first.notices[: len(plan_notices)] == plan_notices
    assert [n.code for n in first.notices[len(plan_notices) :]] == [
        ELECTED_KEY_DUPLICATE_CODE
    ]


def test_a_selection_without_a_customer_surface_gets_no_elected_key_notice(
    conflicting: Emit,
) -> None:
    """With `tables` naming only units that render no `customer` surface, the
    plan notices arrive and no `elected-key-duplicate` does."""
    sink = RecordingNoticeSink()
    specs = _horizon(conflicting, _NOTICING_KEYED, 50, 0, sink, _NO_CUSTOMER_SURFACE)
    assert {spec.table_name for spec in specs} == _NO_CUSTOMER_SURFACE
    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]
    assert sink.notices == _plan_notices(conflicting, _NOTICING_KEYED, 50)


# ---------------------------------------------------------------------------
# The windowed compile is the horizon compile at (end - 1, start)
# ---------------------------------------------------------------------------

_WINDOWS = ((0, 0), (0, 20), (20, 50), (50, 100), (100, 10_000))
"""Windows over the spanning tape (`slice_at` 100), the empty [0, 0) and one
ending past `slice_at` among them."""


@pytest.mark.parametrize(
    "tables", [None, frozenset({"orders", _LOG})], ids=["every-unit", "selection"]
)
@pytest.mark.parametrize("bounds", _WINDOWS, ids=lambda b: f"{b[0]}-{b[1]}")
def test_windowed_is_the_horizon_compile_at_the_window_end(
    conflicting: Emit,
    bounds: tuple[int, int],
    tables: frozenset[str] | None,
) -> None:
    """The windowed compile equals the horizon compile at `(end_ns - 1,
    start_ns)` field for field — notices too — except `write_mode`: 'append'
    on the log, 'replace' on every other spec."""
    start_ns, end_ns = bounds
    window = Window(index=None, start_ns=start_ns, end_ns=end_ns, label="")
    windowed_sink, horizon_sink = RecordingNoticeSink(), RecordingNoticeSink()
    windowed = _windowed(conflicting, _NOTICING_KEYED, window, windowed_sink, tables)
    horizon = _horizon(
        conflicting, _NOTICING_KEYED, end_ns - 1, start_ns, horizon_sink, tables
    )
    assert [
        replace(spec, write_mode=w.write_mode)
        for spec, w in zip(horizon, windowed, strict=True)
    ] == windowed
    assert [spec.write_mode for spec in windowed] == [
        "append" if spec.table_name == _LOG else "replace" for spec in horizon
    ]
    assert windowed_sink.notices == horizon_sink.notices
