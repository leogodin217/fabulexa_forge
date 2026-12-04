"""The streaming engine's batched, merged, selected and bounded live phase.

Each declared stream is one query — its fold unordered, its render elections,
its `where` as a `record_id IN (spine)` semi-join, its order key once at the
outermost SELECT (the after-image tail only where a records table repeats a
record_id) — read through `Emit.query_batches` and merged lazily; the eager
pass reads the sidecar only; a bounded ask stops reading at `end` (design doc
§ Bounded memory in the streaming engine; Claims 5-10, 12, 51 and 52, live
halves, and the Python-heap bound). The goldens at `_BATCH_ROWS` 1, 2 and
the default are `test_golden_output`'s.

Claim 7's emit is the recipe world with `staff` row s001 repeated, the copy's
`prop__name` upper-cased (the shape `duplicate_rows` with
`mutation: {kind: case, form: upper}` writes; the corrupter is not run).
Claim 8's membership emit repeats `team` row t001 verbatim.
"""

from __future__ import annotations

import dataclasses
import gc
import re
import tracemalloc
from functools import partial
from itertools import zip_longest
from typing import TYPE_CHECKING, Literal, cast

import pytest
import yaml
from _support.conformant import assert_conformant
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.errors import (
    StreamWhereColumnUnresolved,
    StreamWhereNotConstant,
    StreamWhereValueUncastable,
)
from fabulexa_forge.exporters.streaming import engine
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

from ._golden_scenarios import (
    SCENARIOS,
    build_golden_emit,
    capture_stdout,
    scenario_config,
)

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from pathlib import Path

    import duckdb
    import pyarrow

    from fabulexa_forge.errors import ExportError
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.playback.stream import StreamPlayback
    from fabulexa_forge.reader.emit import Emit

_Row = tuple[object, ...]
_Batches = list[list[_Row]]

_SECOND = 1_000_000_000

_SIM_TIME = 1
"""Index of event_sim_time in a fold row (kind and membership folds alike)."""

_START = 10 * _SECOND
_END = 40 * _SECOND
"""A mid-tape [start, end) window over the plant world (sim time 0-60 s)."""

_REPEAT_CHECK = 'SELECT count(*) - count(DISTINCT "record_id")'
"""The leading text of `_kind_records_repeat`'s one-row read."""

_AFTER_IMAGE_TAIL = "NULLS FIRST"
"""Present in a stream query's ORDER BY only when it carries the after-image tail."""

_PLAN_OPERATOR = re.compile(r"│\s*([A-Z][A-Z_]+)\s*│")
"""An operator name in DuckDB's boxed EXPLAIN rendering."""

_BUILD_IDENTITY_INDEX = engine.build_elected_identity_index

_REPEATED_STAFF = "s001"
_REPEATED_TEAM = "t001"

_STAFF_AND_PATIENTS = """
content: state-changes
streams:
  - name: staff
    kind: staff
    properties: [name]
  - name: patients
    kind: patient
    properties: [name]
"""
"""Claim 7's config: the repeating `staff` beside the non-repeating `patient`."""

_RECIPE_KINDS = """
content: state-changes
streams:
  - {name: beds, kind: bed, properties: [ward]}
  - {name: patients, kind: patient, properties: [status, name, dob]}
  - {name: doctors, kind: doctor, properties: [name]}
  - {name: staff, kind: staff, properties: [name, staff_type]}
  - {name: admissions, kind: admission, properties: [ward]}
  - {name: teams, kind: team, properties: [name, team_type, status, shift]}
  - {name: queues, kind: engine__queue, properties: [serves]}
"""
"""One stream over every records kind of the recipe world."""

_STAFF = """
content: state-changes
streams:
  - name: staff
    kind: staff
    properties: [name]
"""

_NURSES = """
content: state-changes
streams:
  - name: staff
    kind: staff
    properties: [name]
    where: {staff_type: nurse}
"""

_TEAM_HOLDERS = """
content: membership-events
streams:
  - name: team.holders
    membership: {kind: team, property: capacity__holders}
    fields: [subject, claim]
"""

_ALPHA_HOLDERS = """
content: membership-events
streams:
  - name: team.holders
    membership: {kind: team, property: capacity__holders}
    fields: [subject, claim]
    where: {name: Alpha}
"""

_ITEMS = """
content: state-changes
streams:
  - name: items
    kind: item
    properties: [label]
"""
"""The ratio test's single-stream config."""

_RATIO_EVENTS = 20_000
"""N, the short synthetic tape's event count; the long tape carries 4N."""

_RATIO_BOUND = 1.5

_OPEN_GATES: dict[str, tuple[str, type[ExportError]]] = {
    "unresolved": (
        """
content: state-changes
streams:
  - {name: sensors, kind: sensor, properties: [status], where: {nope: x}}
""",
        StreamWhereColumnUnresolved,
    ),
    "not_constant": (
        """
content: state-changes
streams:
  - {name: sensors, kind: sensor, properties: [status], where: {status: idle}}
""",
        StreamWhereNotConstant,
    ),
    "uncastable": (
        """
content: state-changes
streams:
  - {name: sensors, kind: sensor, properties: [status], where: {installed_at: soon}}
""",
        StreamWhereValueUncastable,
    ),
}
"""Eager-pass `where` gates over the plant world: (config, the error raised)."""

_OUT_OF_DOMAIN = """
content: membership-events
streams:
  - name: queue.waiters
    membership: {kind: engine__queue, property: waiters}
    fields: [priority]
    where: {serves: dock}
"""
"""A `where` value outside `engine__queue.serves`' declared domain (bay)."""


class CountingEmit:
    """Delegates to an open emit, recording every statement run through its
    three query surfaces and, per batched answer, every batch it read."""

    def __init__(self, emit: Emit) -> None:
        self.inner = emit
        self.statements: list[tuple[str, str]] = []
        self.answers: list[_Batches] = []

    def __getattr__(self, name: str) -> object:
        return getattr(self.inner, name)

    def query(self, sql: str, parameters: tuple[object, ...]) -> list[_Row]:
        self.statements.append(("query", sql))
        return self.inner.query(sql, parameters)

    def query_arrow(self, sql: str, parameters: tuple[object, ...]) -> pyarrow.Table:
        self.statements.append(("query_arrow", sql))
        return self.inner.query_arrow(sql, parameters)

    def query_batches(
        self, sql: str, parameters: tuple[object, ...], batch_rows: int
    ) -> Iterator[list[_Row]]:
        self.statements.append(("query_batches", sql))
        answer: _Batches = []
        self.answers.append(answer)
        batches = self.inner.query_batches(sql, parameters, batch_rows)
        return _recorded(cast("Generator[list[_Row], None, None]", batches), answer)

    def sql_of(self, surface: str) -> list[str]:
        """Every statement run through `surface`, in run order."""
        return [sql for name, sql in self.statements if name == surface]


def _recorded(
    batches: Generator[list[_Row], None, None], into: _Batches
) -> Generator[list[_Row], None, None]:
    """Yield `batches`, appending each to `into`; closing closes `batches`."""
    try:
        for batch in batches:
            into.append(batch)
            yield batch
    finally:
        batches.close()


def _rows_after_end_batch(answer: _Batches, end: int) -> int | None:
    """Rows an answer read after the first batch holding a row at or past
    `end`; None when no batch holds one."""
    for index, batch in enumerate(answer):
        if any(cast(int, row[_SIM_TIME]) >= end for row in batch):
            return sum(len(later) for later in answer[index + 1 :])
    return None


def _identity_index_off_counter(
    reads: list[tuple[str, str]],
    emit: Emit,
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
) -> dict[str, str]:
    """`build_elected_identity_index`, recorded and run on the wrapped emit."""
    reads.append((kind, surface))
    inner = cast("CountingEmit", emit).inner
    return _BUILD_IDENTITY_INDEX(inner, fork_path, kind, surface)


def _always_repeats(emit: Emit, fork_path: str, kind: str) -> bool:
    """`_kind_records_repeat` replaced: every kind stream carries the tail."""
    return True


def _repeat_row(
    conn: duckdb.DuckDBPyConnection, table: str, record_id: str, replace: str
) -> None:
    """Append a copy of `record_id`'s row to `table`, `replace` applied."""
    conn.execute(
        f'INSERT INTO "{table}" SELECT * {replace} FROM "{table}"'
        ' WHERE "record_id" = ?',
        [record_id],
    )


def _add_row_count(
    sidecar: dict[str, object], table: str, added: int
) -> dict[str, object]:
    """The sidecar with `table`'s row count raised by the `added` rows a
    database step writes."""
    for entry in cast("list[dict[str, object]]", sidecar["tables"]):
        if entry["name"] == table:
            entry["rows"] = cast(int, entry["rows"]) + added
    return sidecar


def _repeat_defect(table: str, record_id: str, replace: str) -> Defect:
    """The recipe world with `record_id`'s row of `table` repeated."""
    return Defect(
        name=f"repeated {record_id}",
        sidecar=partial(_add_row_count, table=table, added=1),
        database=partial(
            _repeat_row, table=table, record_id=record_id, replace=replace
        ),
    )


def _config(text: str) -> StreamConfig:
    """A StreamConfig from its YAML."""
    return StreamConfig.model_validate(yaml.safe_load(text))


def _head(
    emit: Emit, config: StreamConfig, notice_sink: NoticeSink = discard_notice_sink
) -> StreamPlayback:
    """A stream head over `emit` under the sidecar's runtime anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    return open_stream_playback(emit, config, anchor, notice_sink)


def _whole_tape(emit_dir: Path, config: StreamConfig) -> list[StreamEvent]:
    """Every event of `config` over the emit."""
    with open_emit(emit_dir) as emit:
        return list(_head(emit, config).events(None, None))


def _stream_queries(emit_dir: Path, config: StreamConfig) -> list[str]:
    """Every per-stream query a whole-tape answer runs, in run order."""
    with open_emit(emit_dir) as emit:
        counting = CountingEmit(emit)
        list(_head(cast("Emit", counting), config).events(None, None))
    return counting.sql_of("query_batches")


def _order_by(sql: str) -> str:
    """A stream query's outermost ORDER BY list."""
    return sql.rsplit(" ORDER BY ", 1)[1]


def _without_seq(events: list[StreamEvent]) -> list[StreamEvent]:
    """`events` with seq cleared, for comparing selections across configs."""
    return [dataclasses.replace(event, seq=0) for event in events]


def _pull_alternately(
    first: Iterator[StreamEvent], second: Iterator[StreamEvent]
) -> tuple[list[StreamEvent], list[StreamEvent]]:
    """Drain two answers one event from each in turn."""
    pulled: tuple[list[StreamEvent], list[StreamEvent]] = ([], [])
    for pair in zip_longest(first, second):
        for events, event in zip(pulled, pair, strict=True):
            if event is not None:
                events.append(event)
    return pulled


def _insert_items(conn: duckdb.DuckDBPyConnection, events: int) -> None:
    """Fill `records__item` with `events` listed records, record n created at
    sim time n (one `c` event each), in one statement."""
    conn.execute(
        'INSERT INTO "records__item" BY NAME SELECT'
        " 'trunk' AS fork_path,"
        " 'i' || lpad(CAST(n AS VARCHAR), 7, '0') AS record_id,"
        " n AS created_sim_time, true AS active, NULL AS deactivated_at,"
        " n AS last_mutation_sim_time, n AS record_index,"
        " 'listed' AS origin, NULL AS origin_number,"
        " 'item number ' || n AS prop__label"
        " FROM range(?) AS r(n)",
        [events],
    )


def _write_item_tape(dest: Path, events: int) -> Path:
    """A conformant emit of one listed kind `item` with `events` records, one
    created per nanosecond: `events` `c` events on the stream over it.

    The builder declares the kind and writes it empty; its database step
    generates the rows in SQL (the builder's per-value inserts would take a
    minute at this size) and its sidecar step records their count.
    """
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="item",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__label",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
        ),
        rows={},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": events,
                "replication": "",
            }
        ],
        defect=Defect(
            name=f"{events} item records",
            sidecar=partial(_add_row_count, table="records__item", added=events),
            database=partial(_insert_items, events=events),
        ),
    )
    return dest


def _drain_heap_peak(emit_dir: Path) -> int:
    """The Python heap peak (tracemalloc) while draining `_ITEMS` over the emit."""
    with open_emit(emit_dir) as emit:
        events = iter_stream_events(emit, _config(_ITEMS), None, discard_notice_sink)
        gc.collect()
        tracemalloc.start()
        try:
            for _event in events:
                pass
            return tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()


@pytest.fixture(scope="module")
def plant_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The golden scenarios' plant world."""
    return build_golden_emit(tmp_path_factory.mktemp("plant"))


@pytest.fixture(scope="module")
def recipe_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe world, as declared."""
    dest = tmp_path_factory.mktemp("recipe")
    build_recipe_emit(dest)
    return dest


@pytest.fixture(scope="module")
def staff_repeat_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Claim 7's emit: s001 repeated, the copy's name upper-cased."""
    dest = tmp_path_factory.mktemp("staff_repeat")
    defect = _repeat_defect(
        "records__staff",
        _REPEATED_STAFF,
        'REPLACE (upper("prop__name") AS "prop__name")',
    )
    build_recipe_emit(dest, defect)
    return dest


@pytest.fixture(scope="module")
def team_repeat_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe world with team t001 repeated verbatim."""
    dest = tmp_path_factory.mktemp("team_repeat")
    build_recipe_emit(dest, _repeat_defect("records__team", _REPEATED_TEAM, ""))
    return dest


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_stream_reads_go_through_query_batches(
    plant_emit: Path, scenario: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every per-stream read is one `query_batches` answer; the only `query`
    reads at pull time are the identity indexes and one repeat-check row per
    kind stream (Claim 5, live half)."""
    identity_reads: list[tuple[str, str]] = []
    monkeypatch.setattr(
        engine,
        "build_elected_identity_index",
        partial(_identity_index_off_counter, identity_reads),
    )
    config = scenario_config(scenario)
    with open_emit(plant_emit) as emit:
        counting = CountingEmit(emit)
        list(_head(cast("Emit", counting), config).events(None, None))

    kind_streams = len(config.streams) if config.content == "state-changes" else 0
    queries = counting.sql_of("query")
    assert len(counting.sql_of("query_batches")) == len(config.streams)
    assert counting.sql_of("query_arrow") == []
    assert len(queries) == kind_streams
    assert all(sql.startswith(_REPEAT_CHECK) for sql in queries)
    assert bool(identity_reads) == (config.keys is not None)


def test_repeated_rows_stream_deterministically_in_image_order(
    staff_repeat_emit: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two runs are byte-identical; s001's repeated `c` events are adjacent,
    the upper-cased image first (Claim 7, live half); batch size 1 gives the
    same bytes on the corrupted emit (Claim 6)."""
    config = _config(_STAFF_AND_PATIENTS)
    first = capture_stdout(staff_repeat_emit, config, "jsonl")
    assert capture_stdout(staff_repeat_emit, config, "jsonl") == first

    events = _whole_tape(staff_repeat_emit, config)
    positions = [i for i, e in enumerate(events) if e.record_id == _REPEATED_STAFF]
    assert {events[i].op for i in positions} == {"c"}
    assert positions == list(range(positions[0], positions[0] + len(positions)))
    names = [str(cast("dict[str, object]", events[i].after)["name"]) for i in positions]
    assert set(names) == {"NORA VEGA", "Nora Vega"}
    assert names == sorted(names)

    monkeypatch.setattr(engine, "_BATCH_ROWS", 1)
    assert capture_stdout(staff_repeat_emit, config, "jsonl") == first


def test_kind_where_is_a_semi_join_over_a_repeating_spine(
    staff_repeat_emit: Path,
) -> None:
    """`where: {staff_type: nurse}`, whose spine repeats s001, gives exactly
    the unselected stream's s001 events, each once (Claim 8)."""
    selected = _whole_tape(staff_repeat_emit, _config(_NURSES))
    unselected = _whole_tape(staff_repeat_emit, _config(_STAFF))
    expected = [e for e in unselected if e.record_id == _REPEATED_STAFF]
    assert _without_seq(selected) == _without_seq(expected)
    (sql,) = _stream_queries(staff_repeat_emit, _config(_NURSES))
    assert '"record_id" IN (SELECT' in sql


def test_membership_where_counts_membership_rows_not_owner_rows(
    team_repeat_emit: Path,
) -> None:
    """With team t001 repeated, an owner `where: {name: Alpha}` gives t001's
    one holder interval once (Claim 8)."""
    selected = _whole_tape(team_repeat_emit, _config(_ALPHA_HOLDERS))
    unselected = _whole_tape(team_repeat_emit, _config(_TEAM_HOLDERS))
    expected = [e for e in unselected if e.record_id == _REPEATED_TEAM]
    assert [e.op for e in expected] == ["join"]
    assert _without_seq(selected) == _without_seq(expected)


def test_open_with_where_runs_no_statement(plant_emit: Path) -> None:
    """Opening a head over a config with `where` runs nothing against
    run.duckdb (Claim 9)."""
    with open_emit(plant_emit) as emit:
        counting = CountingEmit(emit)
        _head(cast("Emit", counting), scenario_config("kind_where"))
    assert counting.statements == []


@pytest.mark.parametrize("gate", sorted(_OPEN_GATES))
def test_open_still_raises_where_gates_without_a_statement(
    plant_emit: Path, gate: str
) -> None:
    """Every eager-pass `where` gate still raises at open, with no statement
    run (Claim 9)."""
    text, error = _OPEN_GATES[gate]
    with open_emit(plant_emit) as emit:
        counting = CountingEmit(emit)
        with pytest.raises(error):
            _head(cast("Emit", counting), _config(text))
    assert counting.statements == []


def test_open_still_fires_out_of_domain_notice_without_a_statement(
    plant_emit: Path,
) -> None:
    """The out-of-domain `where` notice fires at open, with no statement run
    (Claim 9)."""
    sink = RecordingNoticeSink()
    with open_emit(plant_emit) as emit:
        counting = CountingEmit(emit)
        _head(cast("Emit", counting), _config(_OUT_OF_DOMAIN), sink)
    assert [n.code for n in sink.notices] == ["predicate-value-outside-domain"]
    assert counting.statements == []


@pytest.mark.parametrize("batch_rows", [1, 2])
@pytest.mark.parametrize("scenario", ["state_changes", "membership"])
def test_bounded_ask_stops_reading_at_end(
    plant_emit: Path,
    scenario: str,
    batch_rows: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`events(start, end)` reads no fold row past the batch holding the
    first row at or past `end`, and equals the whole-tape slice (Claim 10)."""
    monkeypatch.setattr(engine, "_BATCH_ROWS", batch_rows)
    config = scenario_config(scenario)
    whole = _whole_tape(plant_emit, config)
    with open_emit(plant_emit) as emit:
        counting = CountingEmit(emit)
        bounded = list(_head(cast("Emit", counting), config).events(_START, _END))

    assert bounded == [e for e in whole if _START <= e.event_sim_time < _END]
    after_end = [_rows_after_end_batch(answer, _END) for answer in counting.answers]
    assert any(rows is not None for rows in after_end)
    assert all(rows in (None, 0) for rows in after_end)


@pytest.mark.parametrize("scenario", ["state_changes", "membership"])
def test_two_outstanding_answers_pulled_alternately(
    plant_emit: Path, scenario: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two outstanding answers of one head, pulled alternately, each equal
    their independently pulled selves (Claim 12)."""
    monkeypatch.setattr(engine, "_BATCH_ROWS", 1)
    with open_emit(plant_emit) as emit:
        head = _head(emit, scenario_config(scenario))
        alone = (list(head.events(None, None)), list(head.events(_START, _END)))
        alternated = _pull_alternately(
            head.events(None, None), head.events(_START, _END)
        )
    assert alternated == alone


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_stream_query_sorts_once(plant_emit: Path, scenario: str) -> None:
    """Each per-stream query's EXPLAIN has exactly one ORDER_BY operator
    (Claim 51, live half)."""
    queries = _stream_queries(plant_emit, scenario_config(scenario))
    with open_emit(plant_emit) as emit:
        for sql in queries:
            plan = "\n".join(str(row[1]) for row in emit.query(f"EXPLAIN {sql}", ()))
            assert _PLAN_OPERATOR.findall(plan).count("ORDER_BY") == 1, sql


def test_recipe_world_order_keys_carry_no_tail(recipe_emit: Path) -> None:
    """No recipe-world records table repeats a record_id, so no kind stream's
    order key carries an after-image column (Claim 52)."""
    queries = _stream_queries(recipe_emit, _config(_RECIPE_KINDS))
    assert len(queries) == len(_config(_RECIPE_KINDS).streams)
    assert not any(_AFTER_IMAGE_TAIL in _order_by(sql) for sql in queries)


def test_only_the_repeating_kind_carries_the_tail(staff_repeat_emit: Path) -> None:
    """On Claim 7's emit the `staff` key carries the tail and the `patient`
    key does not (Claim 52)."""
    config = _config(_STAFF_AND_PATIENTS)
    queries = _stream_queries(staff_repeat_emit, config)
    tails = {
        stream.name: _AFTER_IMAGE_TAIL in _order_by(sql)
        for stream, sql in zip(config.streams, queries, strict=True)
    }
    assert tails == {"staff": True, "patients": False}


@pytest.mark.parametrize(
    ("emit_fixture", "config_text"),
    [("recipe_emit", _RECIPE_KINDS), ("staff_repeat_emit", _STAFF_AND_PATIENTS)],
    ids=["recipe", "staff_repeat"],
)
def test_conditional_tail_equals_unconditional_tail(
    emit_fixture: str,
    config_text: str,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Output under the conditional tail equals output with the tail on every
    kind stream (Claim 52)."""
    emit_dir = cast("Path", request.getfixturevalue(emit_fixture))
    config = _config(config_text)
    conditional = _whole_tape(emit_dir, config)
    monkeypatch.setattr(engine, "_kind_records_repeat", _always_repeats)
    assert _whole_tape(emit_dir, config) == conditional


def test_heap_peak_is_independent_of_tape_length(tmp_path: Path) -> None:
    """Draining one stream over N and 4N events peaks the Python heap within
    a factor of 1.5 of each other: no stream is held whole."""
    short_tape = _write_item_tape(tmp_path / "short", _RATIO_EVENTS)
    long_tape = _write_item_tape(tmp_path / "long", 4 * _RATIO_EVENTS)
    assert_conformant(short_tape)
    assert_conformant(long_tape)
    short = _drain_heap_peak(short_tape)
    long = _drain_heap_peak(long_tape)
    assert long / short < _RATIO_BOUND, (short, long)
