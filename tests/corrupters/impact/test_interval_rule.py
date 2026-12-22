"""Decision cases for the C26 oracle: no hold or wait outlives its record or
the lifecycle run that took it, and no wait outlives its record's stay in the
state its claim names.

Every interval case runs on `build_run_intervals`, once per collection: the
other collections' tables leave the working set, so a verdict is the named
collection's own; a hold is held to its run, a wait to its run and its state.
The `engine__waiter` cases keep only the requests. A case states the row it
starts from, what an earlier operation had already done to the bundle, and the
one act under test; the draft is declared exactly when the row it leaves
outlives an end.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest
from _support.emit_rows import history_row

from fabulexa_forge.corrupters.impact.interval_rule import c26_declaring_drafts
from fabulexa_forge.reader.emit import open_emit

from .._intervals import (
    REQUESTS_TABLE,
    RUN_HOLDERS,
    RUN_PATIENTS,
    RUN_WAITERS,
    RunCollection,
    build_run_intervals,
)
from ._working import StatementCounter, Working, draft, probe

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import duckdb

    from fabulexa_forge.corrupters.impact.drafts import DefectDraft

_HISTORY = "history"
_PATIENTS = "records__patient"
_RUN = "run__care"
_STATE = "state__care"

_JOINED = "joined_sim_time"
_LEFT = "left_sim_time"
_MEMBER = "member"
_CLAIM = "claim"
"""An interval's cells, as a case names them: the member's id and the claim
stand for the collection's own columns."""


@dataclass(frozen=True)
class _Event:
    """One `history` row of a patient's lifecycle."""

    patient: str
    series: str
    sim_time: int

    @property
    def match(self) -> dict[str, object]:
        return {
            "kind": "patient",
            "record_id": self.patient,
            "property": self.series,
            "sim_time": self.sim_time,
        }


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The run-interval emit (`build_run_intervals`), built once."""
    dest = tmp_path_factory.mktemp("run_intervals")
    build_run_intervals(dest)
    return dest


@pytest.fixture(
    params=[pytest.param(RUN_HOLDERS, id="hold"), pytest.param(RUN_WAITERS, id="wait")]
)
def collection(request: pytest.FixtureRequest) -> RunCollection:
    """The collection under test."""
    return cast("RunCollection", request.param)


_HOLD_TABLES = (RUN_HOLDERS.table, RUN_WAITERS.table, REQUESTS_TABLE)
"""The emit's tables C26 reads."""


def _working(run_dir: Path, kept: str) -> Iterator[Working]:
    """The emit as a fresh working set, every table C26 reads but `kept`
    gone."""
    with open_emit(run_dir) as emit:
        opened = Working(emit)
        for other in set(_HOLD_TABLES) - {kept}:
            del opened.state.tables[other]
        opened.begin()
        try:
            yield opened
        finally:
            opened.close()


@pytest.fixture
def intervals(run_dir: Path, collection: RunCollection) -> Iterator[Working]:
    """The emit as a fresh working set of the collection under test."""
    yield from _working(run_dir, collection.table)


def _expected(collection: RunCollection, holds: bool, waits: bool) -> set[int]:
    """The one draft declared, or none, for the collection under test."""
    return {0} if (waits if collection is RUN_WAITERS else holds) else set()


def _interval(owner: str, join_index: int = 0) -> dict[str, object]:
    """One interval's match."""
    return {"record_id": owner, "join_index": join_index}


def _rewrite(
    working: Working,
    collection: RunCollection,
    owner: str,
    cells: dict[str, object],
) -> DefectDraft:
    """One draft writing `cells` into the owner's first interval."""
    columns = {_MEMBER: collection.member_id, _CLAIM: collection.claim}
    return draft(
        *(
            working.write(
                collection.table, _interval(owner), columns.get(cell, cell), value
            )
            for cell, value in cells.items()
        )
    )


def _declared(working: Working, *drafts: DefectDraft) -> frozenset[int]:
    """The drafts declaring C26."""
    return c26_declaring_drafts(working.scope(*drafts))


# ---------------------------------------------------------------------------
# The run an interval belongs to, and where it ends
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("owner", "cells", "holds", "waits"),
    [
        pytest.param(
            "restart_first", {_LEFT: 50}, False, False, id="released_when_run_1_ended"
        ),
        pytest.param(
            "restart_first",
            {_LEFT: 60},
            True,
            True,
            id="outlives_a_run_restarted_in_one_instant",
        ),
        pytest.param(
            "restart_second",
            {_JOINED: 50},
            False,
            False,
            id="taken_by_run_2_at_the_restart",
        ),
        pytest.param(
            "steady_after", {_MEMBER: "over"}, True, True, id="run_over_before_the_join"
        ),
        pytest.param(
            "steady_at", {_MEMBER: "over"}, True, True, id="run_over_at_the_join"
        ),
        pytest.param(
            "over_held", {_LEFT: None}, True, True, id="open_past_the_runs_end"
        ),
        pytest.param(
            "steady_long",
            {_MEMBER: "never"},
            False,
            True,
            id="in_no_run_at_the_join_and_leaving_waiting_at_70",
        ),
        pytest.param(
            "ten_ninth", {_LEFT: 20}, False, False, id="released_when_run_9_ended"
        ),
        pytest.param(
            "ten_ninth", {_LEFT: 45}, True, True, id="outlives_run_9_into_run_10"
        ),
        pytest.param(
            "ten_tenth", {_LEFT: 60}, False, False, id="run_9_is_not_after_run_10"
        ),
        pytest.param(
            "over_held",
            {_JOINED: 30, _LEFT: 10},
            False,
            False,
            id="left_before_join_at_the_runs_end",
        ),
        pytest.param(
            "steady_open", {_JOINED: 20}, False, False, id="open_in_a_run_going_on"
        ),
    ],
)
def test_interval_against_its_run(
    intervals: Working,
    collection: RunCollection,
    owner: str,
    cells: dict[str, object],
    holds: bool,
    waits: bool,
) -> None:
    """One act on an interval declares C26 exactly when the interval then
    ends after the run it began in (the latest run number at or before the
    join, over at its first terminal state or at a greater number), or, a
    wait, after its patient leaves `waiting`: `never` starts a run at 70."""
    rewritten = _rewrite(intervals, collection, owner, cells)

    assert _declared(intervals, rewritten) == _expected(collection, holds, waits)


def test_dropped_restart_row_leaves_run_2_its_own_end(
    intervals: Working, collection: RunCollection
) -> None:
    """Dropping the state row of `dropped`'s restart at 40 leaves the
    terminal row at 20 as the latest before the join at 45; run 2 began at
    40, so the interval to 70 does not outlive it."""
    dropped = draft(
        intervals.remove(_HISTORY, _Event("dropped", _STATE, 40).match),
    )

    assert _declared(intervals, dropped) == frozenset()


def test_interval_outliving_run_2_whose_restart_row_is_dropped(
    intervals: Working, collection: RunCollection
) -> None:
    """With that row already gone, stretching the interval to 90 passes run
    2's end at 80."""
    intervals.remove(_HISTORY, _Event("dropped", _STATE, 40).match)
    intervals.begin()
    stretched = _rewrite(intervals, collection, "dropped_second", {_LEFT: 90})

    assert _declared(intervals, stretched) == {0}


@pytest.mark.parametrize(
    ("number", "breaks"),
    [
        pytest.param("1", True, id="run_1"),
        pytest.param("x1", False, id="text"),
        pytest.param("1.5", False, id="decimal"),
        pytest.param(None, False, id="null"),
    ],
)
def test_run_number_that_is_no_integer_is_no_run(
    intervals: Working, collection: RunCollection, number: str | None, breaks: bool
) -> None:
    """`unread`'s run number rewritten by an earlier operation: the hold
    stretched to 90 outlives a run only when the number is an integer; the
    wait outlives `unread`'s discharge at 60 whatever the number."""
    intervals.write(_HISTORY, _Event("unread", _RUN, 0).match, "value", number)
    intervals.begin()
    stretched = _rewrite(intervals, collection, "unread_held", {_LEFT: 90})

    assert _declared(intervals, stretched) == _expected(collection, breaks, True)


@pytest.mark.parametrize(
    ("number", "breaks"),
    [
        pytest.param("2", True, id="greater"),
        pytest.param("1", False, id="equal"),
        pytest.param("1.5", False, id="decimal"),
    ],
)
def test_only_a_greater_integer_ends_a_run(
    intervals: Working, collection: RunCollection, number: str, breaks: bool
) -> None:
    """A later `run` row added at 50 ends `steady`'s run 1, under holds
    reaching past 50, only when its number is a greater integer; any `run`
    row ends the waits' stay in `waiting`."""
    added = draft(
        intervals.add(_HISTORY, history_row("patient", "steady", _RUN, 50, number))
    )

    assert _declared(intervals, added) == _expected(collection, breaks, True)


@pytest.mark.parametrize(
    ("tied", "later", "breaks"),
    [
        pytest.param(("2",), "2", False, id="greater_beside_1"),
        pytest.param(("0",), "2", True, id="zero_beside_1"),
        pytest.param(("9", "10"), "10", False, id="greatest_as_integers"),
    ],
)
def test_tied_run_rows_read_as_the_greatest_number(
    intervals: Working,
    collection: RunCollection,
    tied: tuple[str, ...],
    later: str,
    breaks: bool,
) -> None:
    """Earlier operations tied `steady`'s run 1 at 0 with other numbers and
    added a run row at 50: the run is the greatest tied number, so it ends at
    50, under the hold stretched to 85, only when the later is greater. The
    least number would give the opposite verdict in each case. The row at 50
    ends the wait's stay in `waiting` in each."""
    for sim_time, number in (*((0, number) for number in tied), (50, later)):
        intervals.add(
            _HISTORY, history_row("patient", "steady", _RUN, sim_time, number)
        )
    intervals.begin()
    stretched = _rewrite(intervals, collection, "steady_long", {_LEFT: 85})

    assert _declared(intervals, stretched) == _expected(collection, breaks, True)


# ---------------------------------------------------------------------------
# History acts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("series", "value"),
    [
        pytest.param(_STATE, "discharged", id="terminal_state"),
        pytest.param(_RUN, "2", id="greater_run"),
    ],
)
@pytest.mark.parametrize(
    "sim_time",
    [pytest.param(100, id="at_slice"), pytest.param(101, id="past_slice")],
)
def test_history_at_or_past_slice_at_ends_a_run(
    intervals: Working,
    collection: RunCollection,
    series: str,
    value: str,
    sim_time: int,
) -> None:
    """`steady`'s run ending at `slice_at` breaks its open interval, and so
    does a row past `slice_at`: C26 reads every row, and C21 holds the slice."""
    added = draft(
        intervals.add(
            _HISTORY, history_row("patient", "steady", series, sim_time, value)
        )
    )

    assert _declared(intervals, added) == {0}


@pytest.mark.parametrize(
    ("sim_time", "breaks"),
    [pytest.param(29, True, id="earlier"), pytest.param(31, False, id="later")],
)
def test_shifted_run_end(
    intervals: Working, collection: RunCollection, sim_time: int, breaks: bool
) -> None:
    """`over`'s discharge moved before its interval's end at 30 breaks the
    rule; moved after it, not."""
    shifted = draft(
        intervals.write(
            _HISTORY, _Event("over", _STATE, 30).match, "sim_time", sim_time
        )
    )

    assert _declared(intervals, shifted) == ({0} if breaks else set())


def test_dropped_terminal_row_ends_no_run_sooner(
    intervals: Working, collection: RunCollection
) -> None:
    """Dropping `over`'s discharge leaves a run with no end."""
    dropped = draft(intervals.remove(_HISTORY, _Event("over", _STATE, 30).match))

    assert _declared(intervals, dropped) == frozenset()


def test_rewritten_state_value_ends_a_run(
    intervals: Working, collection: RunCollection
) -> None:
    """`dropped`'s restart state at 40 rewritten to the terminal state ends
    run 2 at its own first instant, under the interval from 45."""
    rewritten = draft(
        intervals.write(
            _HISTORY, _Event("dropped", _STATE, 40).match, "value", "discharged"
        )
    )

    assert _declared(intervals, rewritten) == {0}


# ---------------------------------------------------------------------------
# The holder's record
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("owner", "cells", "breaks"),
    [
        pytest.param("ended_held", {_LEFT: 55}, False, id="to_the_end"),
        pytest.param("ended_held", {_LEFT: 56}, True, id="past_the_end"),
        pytest.param("ended_held", {_LEFT: None}, True, id="open"),
        pytest.param("steady_after", {_MEMBER: "ended"}, True, id="mispointed"),
        pytest.param(
            "ended_held", {_LEFT: 60, _CLAIM: "stay:waiting:admit"}, True, id="claimed"
        ),
        pytest.param("ended_held", {_LEFT: 60, _CLAIM: None}, True, id="unclaimed"),
    ],
)
def test_interval_against_its_holders_record(
    intervals: Working,
    collection: RunCollection,
    owner: str,
    cells: dict[str, object],
    breaks: bool,
) -> None:
    """`ended` is deactivated at 55, mid-run: an interval ending later breaks
    the rule whatever its claim names."""
    rewritten = _rewrite(intervals, collection, owner, cells)

    assert _declared(intervals, rewritten) == ({0} if breaks else set())


def test_written_deactivation(intervals: Working, collection: RunCollection) -> None:
    """`unread` deactivated at 59 ends before its interval does at 60;
    `restart` deactivated at 80 ends with its last one."""
    early = draft(
        intervals.write(_PATIENTS, {"record_id": "unread"}, "deactivated_at", 59)
    )
    at_end = draft(
        intervals.write(_PATIENTS, {"record_id": "restart"}, "deactivated_at", 80)
    )

    assert _declared(intervals, early, at_end) == {0}


def test_holder_with_no_records_row_is_not_judged(
    intervals: Working, collection: RunCollection
) -> None:
    """An interval whose member names no record has no holder to outlive."""
    intervals.remove(_PATIENTS, {"record_id": "over"})
    intervals.begin()
    opened = _rewrite(intervals, collection, "over_held", {_LEFT: None})

    assert _declared(intervals, opened) == frozenset()


# ---------------------------------------------------------------------------
# The claim
# ---------------------------------------------------------------------------


def test_claim_naming_no_lifecycle_of_the_holder_has_no_run(
    intervals: Working, collection: RunCollection
) -> None:
    """The interval that outlives its run no longer does once its claim
    names a lifecycle the patient does not run."""
    unclaimed = _rewrite(
        intervals,
        collection,
        "restart_first",
        {_LEFT: 60, _CLAIM: "stay:waiting:admit"},
    )

    assert _declared(intervals, unclaimed) == frozenset()


def test_dropped_claim_column_fails_the_entry(
    intervals: Working, collection: RunCollection
) -> None:
    """Dropping the claim column of a table with rows declares C26: the
    entry lacks a column C26 reads. A write to the table after that adds no
    break of its own."""
    dropped = draft(intervals.drop(collection.table, collection.claim))

    assert _declared(intervals, dropped) == {0}

    intervals.begin()
    past_record = _rewrite(intervals, collection, "ended_held", {_LEFT: 60})

    assert _declared(intervals, past_record) == frozenset()


# ---------------------------------------------------------------------------
# The state a wait was queued in
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sim_time", "waits"),
    [pytest.param(10, False, id="at_the_join"), pytest.param(11, True, id="after")],
)
def test_run_row_at_the_join_is_not_counted(
    intervals: Working, collection: RunCollection, sim_time: int, waits: bool
) -> None:
    """A `run` row of the same number added to `unread` at the join of its
    one interval, at 10, may have come before the join, so it ends no stay;
    one an instant later ends the wait's, and no hold's."""
    added = draft(
        intervals.add(_HISTORY, history_row("patient", "unread", _RUN, sim_time, "1"))
    )

    assert _declared(intervals, added) == _expected(collection, False, waits)


# ---------------------------------------------------------------------------
# engine__waiter requests
# ---------------------------------------------------------------------------


@pytest.fixture
def requests(run_dir: Path) -> Iterator[Working]:
    """The emit as a fresh working set of the requests alone."""
    yield from _working(run_dir, REQUESTS_TABLE)


def _status(request: str, sim_time: int) -> dict[str, object]:
    """One request's status row's match."""
    return {
        "kind": "engine__waiter",
        "record_id": request,
        "property": "status",
        "sim_time": sim_time,
    }


def _request(request: str) -> dict[str, object]:
    """One request's match."""
    return {"record_id": request}


@pytest.mark.parametrize(
    ("sim_time", "breaks"),
    [
        pytest.param(30, False, id="as_the_state_is_left"),
        pytest.param(31, True, id="after"),
    ],
)
def test_shifted_booking(requests: Working, sim_time: int, breaks: bool) -> None:
    """`r_met`'s booking moved past `over`'s discharge at 30 outlives its
    stay in `waiting`."""
    shifted = draft(
        requests.write(_HISTORY, _status("r_met", 30), "sim_time", sim_time)
    )

    assert _declared(requests, shifted) == ({0} if breaks else set())


def test_rewritten_status_keeps_the_request_waiting(requests: Working) -> None:
    """`r_met`'s booking rewritten to `waiting` waits past the discharge;
    dropping it does too; rewriting `r_open`'s first status does not end a
    wait whose patient stays."""
    rewritten = draft(
        requests.write(_HISTORY, _status("r_met", 30), "value", "waiting")
    )
    unended = draft(requests.write(_HISTORY, _status("r_open", 10), "value", "booked"))

    assert _declared(requests, rewritten, unended) == {0}


def test_dropped_booking(requests: Working) -> None:
    """`r_met` with its booking dropped still waits."""
    dropped = draft(requests.remove(_HISTORY, _status("r_met", 30)))

    assert _declared(requests, dropped) == {0}


@pytest.mark.parametrize(
    ("subject", "breaks"),
    [
        pytest.param("over", True, id="discharged"),
        pytest.param("ended", True, id="deactivated"),
        pytest.param("never", True, id="run_started"),
        pytest.param("restart", True, id="restarted"),
    ],
)
def test_mispointed_subject(requests: Working, subject: str, breaks: bool) -> None:
    """`r_open`, still waiting since 10 on `steady`, pointed at another
    patient outlives a discharge (`over`), a deactivation (`ended`), a run
    starting (`never` at 70) or a restart (`restart` at 50)."""
    mispointed = draft(
        requests.write(REQUESTS_TABLE, _request("r_open"), "prop__subject", subject)
    )

    assert _declared(requests, mispointed) == ({0} if breaks else set())


@pytest.mark.parametrize(
    ("requested", "breaks"),
    [
        pytest.param(55, True, id="at_the_end"),
        pytest.param(56, False, id="after_the_end"),
    ],
)
def test_subject_ended_before_the_request_binds_nothing(
    requests: Working, requested: int, breaks: bool
) -> None:
    """`r_ended`'s cancellation dropped: requested at `ended`'s deactivation
    at 55 it waits past it; requested after, the record binds nothing."""
    requests.remove(_HISTORY, _status("r_ended", 55))
    requests.begin()
    moved = draft(
        requests.write(
            REQUESTS_TABLE, _request("r_ended"), "prop__requested_at", requested
        )
    )

    assert _declared(requests, moved) == ({0} if breaks else set())


def test_written_deactivation_ends_a_request(requests: Working) -> None:
    """`ended` deactivated at 50 ends before `r_ended` is cancelled at 55."""
    early = draft(
        requests.write(_PATIENTS, {"record_id": "ended"}, "deactivated_at", 50)
    )

    assert _declared(requests, early) == {0}


@pytest.mark.parametrize(
    ("rule", "breaks"),
    [
        pytest.param(None, False, id="no_book_rule"),
        pytest.param("care:waiting:book", True, id="book_rule"),
    ],
)
def test_request_with_no_book_rule_is_held_to_its_subject(
    requests: Working, rule: str | None, breaks: bool
) -> None:
    """`r_cut` waits across `restart`'s discharge at 90: with no `book_rule`
    it is held to its record alone; given one, it outlives the stay."""
    written = draft(
        requests.write(REQUESTS_TABLE, _request("r_cut"), "prop__book_rule", rule)
    )

    assert _declared(requests, written) == ({0} if breaks else set())


# ---------------------------------------------------------------------------
# Which drafts take part
# ---------------------------------------------------------------------------


@pytest.fixture
def outlived(intervals: Working, collection: RunCollection) -> Working:
    """The working set after an earlier operation stretched `over`'s interval
    past its run."""
    _rewrite(intervals, collection, "over_held", {_LEFT: 60})
    intervals.begin()
    return intervals


@pytest.mark.parametrize(
    ("transformed", "breaks"),
    [
        pytest.param((), False, id="exact"),
        pytest.param((_LEFT,), True, id="timing_cell_transformed"),
    ],
)
def test_copy_of_a_broken_interval(
    outlived: Working,
    collection: RunCollection,
    transformed: tuple[str, ...],
    breaks: bool,
) -> None:
    """A copy of a broken interval takes part only through the cells its
    operation transformed."""
    row = outlived.row(collection.table, _interval("over_held"))
    copied = draft(outlived.add(collection.table, row, transformed))

    assert _declared(outlived, copied) == ({0} if breaks else set())


def test_copied_holder_takes_part(outlived: Working) -> None:
    """A copy of the holder's records row takes part in its broken interval;
    a copy of another patient's does not."""
    over = outlived.row(_PATIENTS, {"record_id": "over"})
    steady = outlived.row(_PATIENTS, {"record_id": "steady"})

    assert _declared(
        outlived,
        draft(outlived.add(_PATIENTS, over)),
        draft(outlived.add(_PATIENTS, steady)),
    ) == {0}


def test_acts_off_the_broken_interval_take_no_part(
    outlived: Working, collection: RunCollection
) -> None:
    """Writes to another interval, to the holder's acuity and to another
    patient's series declare nothing of the earlier operation's break."""
    elsewhere = _rewrite(outlived, collection, "steady_long", {_LEFT: 70})
    acuity = draft(outlived.write(_PATIENTS, {"record_id": "over"}, "prop__acuity", 2))
    series = probe(
        _HISTORY, outlived.row(_HISTORY, _Event("never", _RUN, 70).match), "value"
    )

    assert _declared(outlived, elsewhere, acuity, series) == frozenset()


# ---------------------------------------------------------------------------
# Statements
# ---------------------------------------------------------------------------


def _statements(working: Working, drafts: tuple[DefectDraft, ...]) -> int:
    """The statements the oracle issues resolving `drafts`."""
    counter = StatementCounter(working.state.connection)
    working.state.connection = cast("duckdb.DuckDBPyConnection", counter)
    c26_declaring_drafts(working.scope(*drafts))
    return counter.count


def _reaching_drafts(working: Working, table: str) -> tuple[DefectDraft, ...]:
    """One draft per interval, patient and lifecycle event, each writing a
    cell the rule reads back to itself."""
    rows = working.state.tables
    return (
        *(probe(table, row, _LEFT) for row in rows[table].data.to_pylist()),
        *(
            probe(_PATIENTS, row, "deactivated_at")
            for row in rows[_PATIENTS].data.to_pylist()
        ),
        *(
            probe(_HISTORY, row, "value")
            for row in rows[_HISTORY].data.to_pylist()
            if row["kind"] == "patient"
        ),
    )


def test_statements_do_not_grow_with_the_drafts(
    intervals: Working, collection: RunCollection
) -> None:
    """One draft of any reaching kind and all of them issue the same number
    of statements."""
    drafts = _reaching_drafts(intervals, collection.table)
    event = probe(
        _HISTORY, intervals.row(_HISTORY, _Event("over", _RUN, 0).match), "value"
    )

    at_many = _statements(intervals, drafts)

    assert len(drafts) > 2 * len(RUN_PATIENTS)
    assert at_many > 0
    assert _statements(intervals, drafts[:1]) == at_many
    assert _statements(intervals, (event,)) == at_many


def test_no_statement_when_no_act_reaches_an_interval(intervals: Working) -> None:
    """A patient's acuity, a ward's history series and a ward's records cell
    are in no interval's reach."""
    acuity = probe(
        _PATIENTS, intervals.row(_PATIENTS, {"record_id": "over"}), "prop__acuity"
    )
    units = probe(
        _HISTORY,
        intervals.row(
            _HISTORY, {"record_id": "over_held", "property": "capacity__units"}
        ),
        "value",
    )
    retiring = probe(
        "records__ward",
        intervals.row("records__ward", {"record_id": "over_held"}),
        "prop__capacity__retiring",
    )

    assert _statements(intervals, (acuity, units, retiring)) == 0
