"""Tier 1's copy order on a kind that repeats a record_id (claims 6, 7).

Spanning variants built through the builder's Defect hook, each repeating
customer `k01`: a copy whose `segment` sorts before the original's, inserted
after it (physical order and stated order disagree); three copies, two
identical; `CONFLICTING_K01_ROW` (record_index 7); and a copy differing only in
the records cell of the tracked `prop__state__loyalty` (the fold reads that
property's history, so its events equal the exact copy's, and then that copy
alone closes with its own `r` at `slice_at`: each copy reconciles against
`history` with its own tracked cells, design doc
`docs/architecture/defect-visibility.md` § The four rules,
rule 4).

Every assertion holds in each of RUNS runs, a fresh head per run. The deciding
assertion is the stated order, not the run count: at every (event_sim_time,
event_class) k01's events come in ascending after-image order (each value as
VARCHAR, NULLS FIRST), and `record_state("customer")` rows tied on
(created_sim_time, record_id) continue in the order of every other published
column (the `_ts` siblings excluded). Its repeat check runs once, when the
table is first materialized — not at `snapshot()`, not on a cached call.

Every emit here is a negative fixture by design: each test writes its own and
carries `nonconformant_emit` naming the checks its defect breaks (C2, C17 and
C23 for the repeat; C6 too where the copy's tracked records cell is the subject).
"""

from __future__ import annotations

from functools import partial
from itertools import groupby
from typing import TYPE_CHECKING, cast

import duckdb
import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import Defect
from _support.spanning import CONFLICTING_K01_ROW, DUPLICATED_K01_ROW
from derivations._copy_variants import (
    REPEATED,
    SEGMENT_COPY_AFTER,
    THREE_K01_COPIES,
    write_variants,
)

from exporters.streaming._engine_spies import CountingEmit
from fabulexa_forge.derivations.row_state_events import build_record_id_repeat_sql
from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.playback import Emit, Playback, PlaybackEvent

KIND = "customer"
FORK_PATH = "trunk"

RUNS = 30
"""Fresh heads per assertion."""

STATE_AT = (0, 40, 100)
"""The record_state positions: k01's creation, its update, past the tape."""

TRACKED_COLUMNS = frozenset({"prop__state__loyalty", "prop__run__loyalty"})
"""customer's tracked after-image columns: equal across copies at one instant."""

K01_UPDATES = 1
K01_DELETES = 0
"""k01's U (`gold` at 40) and D (never deactivated)."""

SLICE_AT = 100
"""The spanning trunk's `slice_at`: where a disagreeing copy's `r` lands."""

_STATE_KEY = ("created_sim_time", "record_id")


def _tracked_cell_copy(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert a copy of k01's row differing only in its prop__state__loyalty cell."""
    conn.execute(
        'INSERT INTO "records__customer"'
        " SELECT * REPLACE ('lapsed' AS \"prop__state__loyalty\")"
        ' FROM "records__customer" WHERE "record_id" = \'k01\''
    )


TRACKED_CELL_K01_COPY = Defect(
    name="tracked_cell_k01_copy", database=_tracked_cell_copy
)
"""A copy of k01 whose tracked prop__state__loyalty records cell differs."""

REPEATED_K01 = pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C17", "C23"}),
    reason="customer k01's records row repeats its record_id: the copies' order "
    "is the subject",
)
"""A repeated k01: two records rows over one record id (C2, C23), so a reference
to k01 resolves to more than one row (C17)."""

DIVERGING_TRACKED_CELL = pytest.mark.nonconformant_emit(
    checks=frozenset({"C2", "C6", "C17", "C23"}),
    reason="customer k01 repeats and its copy's tracked prop__state__loyalty "
    "records cell diverges from history: that the fold reads history is the "
    "subject",
)
"""A repeated k01 (C2, C17, C23) whose copy's tracked records cell is not its
latest history value (C6)."""

COPIES: dict[str, tuple[Defect, int, int, pytest.MarkDecorator]] = {
    "segment_after": (SEGMENT_COPY_AFTER, 2, 0, REPEATED_K01),
    "three_copies": (THREE_K01_COPIES, 3, 0, REPEATED_K01),
    "conflicting": (CONFLICTING_K01_ROW, 2, 0, REPEATED_K01),
    "tracked_cell": (TRACKED_CELL_K01_COPY, 2, 1, DIVERGING_TRACKED_CELL),
}
"""Variant name -> (its Defect, k01's row count n, R: how many of its copies
disagree with `history` and so close with an `r`, the checks it breaks)."""

VARIANTS = [
    pytest.param(name, marks=mark)
    for name, (_defect, _n, _r, mark) in sorted(COPIES.items())
]
"""Each COPIES variant under its `nonconformant_emit` marker."""


def write_variant(root: Path, name: str, defect: Defect) -> Path:
    """Write the spanning emit with `defect` applied, for this test alone."""
    return write_variants(root, {name: defect})[name]


def fresh_head(emit: Emit, properties: tuple[str, ...] | None) -> Playback:
    """A fresh head over the open emit selecting customer with `properties`."""
    selection = PlaybackSelection(
        records=(
            RecordAtomSelection(kind=KIND, properties=properties, record_ids=None),
        ),
        memberships=(),
    )
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    return open_playback(emit, selection, anchor, discard_notice_sink)


def play(emit: Emit, properties: tuple[str, ...] | None) -> list[PlaybackEvent]:
    """Every customer event from a fresh head over the open emit."""
    return list(fresh_head(emit, properties).events(None, None))


def varchar_key(values: list[str | None]) -> tuple[tuple[bool, str], ...]:
    """The VARCHAR NULLS FIRST sort key of rendered values."""
    return tuple((value is not None, value or "") for value in values)


def after_key(event: PlaybackEvent) -> tuple[tuple[bool, str], ...]:
    """An event's after-image, in its column order, as a sort key."""
    assert event.after is not None
    return varchar_key(list(event.after.values()))


def copy_signature(event: PlaybackEvent) -> tuple[tuple[str, str | None], ...]:
    """What tells a copy's events apart: its after-image less the tracked columns."""
    assert event.after is not None
    return tuple(
        (name, value)
        for name, value in event.after.items()
        if name not in TRACKED_COLUMNS
    )


def k01_instants(events: list[PlaybackEvent]) -> list[list[PlaybackEvent]]:
    """k01's events grouped by (event_sim_time, op), in stream order."""
    mine = [event for event in events if event.record_id == REPEATED]
    return [
        list(group)
        for _key, group in groupby(mine, key=lambda e: (e.event_sim_time, e.op))
    ]


def assert_stated_event_order(
    events: list[PlaybackEvent], copies: int, reconciled: int
) -> None:
    """k01's events: n(1 + U + D) + R of them, the R an `r` each at
    `slice_at`; at every instant ascending after-image order with
    consecutive seq; one copy order at every instant of every copy's events."""
    instants = k01_instants(events)
    assert (
        sum(len(group) for group in instants)
        == copies * (1 + K01_UPDATES + K01_DELETES) + reconciled
    )
    assert [
        (group[0].event_sim_time, len(group))
        for group in instants
        if group[0].op == "r"
    ] == ([(SLICE_AT, reconciled)] if reconciled else [])
    leaders = []
    for group in instants:
        keys = [after_key(event) for event in group]
        assert keys == sorted(keys), [event.after for event in group]
        seqs = [event.seq for event in group]
        assert seqs == list(range(seqs[0], seqs[0] + len(seqs)))
        if len(group) == copies:
            leaders.append([copy_signature(event) for event in group])
    assert all(order == leaders[0] for order in leaders), leaders


def event_line(events: list[PlaybackEvent]) -> list[tuple[str, str, int, int]]:
    """Each event's (op, record_id, event_sim_time, seq)."""
    return [
        (event.op, event.record_id, event.event_sim_time, event.seq) for event in events
    ]


def render_varchar(value: object) -> str | None:
    """A state cell as DuckDB's CAST(... AS VARCHAR) renders it."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def state_rows(emit: Emit, at_sim_time: int) -> list[dict[str, object]]:
    """record_state("customer") at at_sim_time from a fresh head."""
    rows: list[dict[str, object]] = (
        fresh_head(emit, None).snapshot(at_sim_time).record_state(KIND).to_pylist()
    )
    return rows


def state_sort_key(
    tail: list[str], row: dict[str, object]
) -> tuple[object, object, tuple[tuple[bool, str], ...]]:
    """A state row's stated-order key: (created_sim_time, record_id), then
    the tail columns as VARCHAR NULLS FIRST."""
    rendered = [render_varchar(row[name]) for name in tail]
    return (row["created_sim_time"], row["record_id"], varchar_key(rendered))


def assert_stated_state_order(rows: list[dict[str, object]]) -> None:
    """Rows sorted by (created_sim_time, record_id), then every other
    published column (the _ts siblings excluded) as VARCHAR NULLS FIRST."""
    assert rows
    tail = [
        name for name in rows[0] if name not in _STATE_KEY and not name.endswith("_ts")
    ]
    assert "prop__segment" in tail
    assert rows == sorted(rows, key=partial(state_sort_key, tail))


@pytest.mark.parametrize("variant", VARIANTS)
def test_k01_events_come_in_the_stated_order(variant: str, tmp_path: Path) -> None:
    """Claim 6: in each run, k01's copies at every instant come in ascending
    after-image order with consecutive seq, one copy leads at every instant,
    and n(1 + U + D) + R events are k01's (the tracked-cell copy's own `r`,
    § Mechanism 4, What copies share); every run gives the first run's
    events."""
    defect, copies, reconciled, _mark = COPIES[variant]
    with open_emit(write_variant(tmp_path, variant, defect)) as emit:
        first = play(emit, None)
        for _run in range(RUNS):
            events = play(emit, None)
            assert_stated_event_order(events, copies, reconciled)
            assert events == first


@pytest.mark.parametrize("variant", VARIANTS)
def test_empty_projection_keeps_the_event_line(variant: str, tmp_path: Path) -> None:
    """properties=() keeps every event's op, record_id, event_sim_time and seq."""
    with open_emit(write_variant(tmp_path, variant, COPIES[variant][0])) as emit:
        for _run in range(RUNS):
            assert event_line(play(emit, ())) == event_line(play(emit, None))


@DIVERGING_TRACKED_CELL
def test_tracked_cell_copy_gives_the_exact_copys_events(tmp_path: Path) -> None:
    """A copy differing only in a tracked column's records cell gives events
    byte-identical to the exact copy's, then its own `r` at `slice_at`
    carrying that cell, in every run: the fold reads `history` for both
    copies' trails, and each copy reconciles with its own tracked cells
    (design doc § Mechanism 4, What copies share).

    One emit, played as the exact copy and then with that copy's
    prop__state__loyalty cell rewritten in place, so the emit the test leaves
    is the tracked-cell variant it is about."""
    dest = write_variant(tmp_path, "duplicated", DUPLICATED_K01_ROW)
    with open_emit(dest) as emit:
        exact = play(emit, None)
    with duckdb.connect(str(dest / "run.duckdb")) as conn:
        conn.execute(
            'UPDATE "records__customer" SET "prop__state__loyalty" = \'lapsed\''
            ' WHERE rowid = (SELECT max(rowid) FROM "records__customer"'
            " WHERE \"record_id\" = 'k01')"
        )
    with open_emit(dest) as emit:
        for _run in range(RUNS):
            events = play(emit, None)
            assert repr(events[:-1]) == repr(exact)
            closing = events[-1]
            assert closing.after is not None
            assert (
                closing.seq,
                closing.op,
                closing.record_id,
                closing.event_sim_time,
                closing.after["prop__state__loyalty"],
            ) == (len(exact) + 1, "r", REPEATED, SLICE_AT, "lapsed")


@pytest.mark.parametrize("variant", VARIANTS)
def test_record_state_is_in_the_stated_order(variant: str, tmp_path: Path) -> None:
    """Claim 7: record_state("customer") at each STATE_AT position is in the
    stated order, the same in every run."""
    with open_emit(write_variant(tmp_path, variant, COPIES[variant][0])) as emit:
        first = {at: state_rows(emit, at) for at in STATE_AT}
        for _run in range(RUNS):
            for at in STATE_AT:
                rows = state_rows(emit, at)
                assert_stated_state_order(rows)
                assert rows == first[at]


@REPEATED_K01
def test_record_state_checks_repeats_at_first_materialization(tmp_path: Path) -> None:
    """The repeat check runs once, when record_state first materializes the
    table: snapshot() runs no statement, and a second record_state none."""
    repeat_sql = ("query", build_record_id_repeat_sql(FORK_PATH, KIND))
    with open_emit(
        write_variant(tmp_path, "segment_after", SEGMENT_COPY_AFTER)
    ) as emit:
        counting = CountingEmit(emit)
        head = fresh_head(cast("Emit", counting), None)
        opened = len(counting.statements)
        snapshot = head.snapshot(STATE_AT[-1])
        assert counting.statements[opened:] == []
        first = snapshot.record_state(KIND)
        materialized = len(counting.statements)
        assert counting.statements[opened:materialized].count(repeat_sql) == 1
        assert snapshot.record_state(KIND) is first
        assert counting.statements[materialized:] == []
