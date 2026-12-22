"""Decision cases for the `history`-series oracles, C6, C11, C13 and C22, and
for the slice bound, C21.

Each case simulates one operation on the spanning fixture (`Working`) and
asserts the exact set of declaring drafts against a verdict written out by
hand: a failing subject an act reaches declares; a draft outside the subject's
read set, or a failing subject no act reaches, does not; an operation that
leaves the subject passing declares nothing. C6's anchor-participant
refinement is decided on a frozen tail of `a03`'s `state__care` series
(rows at 8, 15, 22 and 30; records value `waiting`). A column act reaches
every series of its `(kind, property)` only when the column is
`history_tracked` (patient's `run__care` is; `entered__care` and `ward` are
not), a dropped column's flag read from the source sidecar. The branch's
`slice_at` is 100.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa
from _support.emit_rows import history_row

from fabulexa_forge.corrupters.impact.oracles_history import (
    C6Oracle,
    C11Oracle,
    C13Oracle,
    C21Oracle,
    C22Oracle,
)

from ._working import draft, probe

if TYPE_CHECKING:
    from ._working import Working

_PATIENTS = "records__patient"
_HISTORY = "history"


def _patient(record_id: str) -> dict[str, object]:
    return {"record_id": record_id}


def _event(kind: str, record_id: str, prop: str, sim_time: int) -> dict[str, object]:
    return {
        "kind": kind,
        "record_id": record_id,
        "property": prop,
        "sim_time": sim_time,
    }


# ---------------------------------------------------------------------------
# C6
# ---------------------------------------------------------------------------


def test_c6_records_cell_off_its_anchor_declares(working: Working) -> None:
    """Writing a tracked cell off its anchor declares; another cell of the
    same row and a passing series' cell do not."""
    breaking = draft(
        working.write(_PATIENTS, _patient("a02"), "prop__state__care", "discharged")
    )
    other_cell = draft(working.write(_PATIENTS, _patient("a02"), "prop__ward", "b02"))
    passing = probe(
        _PATIENTS, working.row(_PATIENTS, _patient("a03")), "prop__state__care"
    )

    assert working.declared(C6Oracle(), breaking, other_cell, passing) == {0}


def test_c6_cell_and_anchor_rewritten_together_does_not_declare(
    working: Working,
) -> None:
    """A draft moving the records cell and its anchor together leaves the
    series passing."""
    cell = working.write(_PATIENTS, _patient("a02"), "prop__state__care", "discharged")
    anchor = working.write(
        _HISTORY, _event("patient", "a02", "state__care", 15), "value", "discharged"
    )

    assert working.declared(C6Oracle(), draft(cell, anchor)) == frozenset()


def test_c6_frozen_tail_declares_only_anchor_participants(working: Working) -> None:
    """Removing a03's tail: the start anchor's removal and a write to the
    new (end) anchor declare; the removed non-anchor row and a rewritten
    genesis row do not."""
    start_anchor = draft(
        working.remove(_HISTORY, _event("patient", "a03", "state__care", 30))
    )
    tail_row = draft(
        working.remove(_HISTORY, _event("patient", "a03", "state__care", 22))
    )
    genesis = draft(
        working.write(
            _HISTORY, _event("patient", "a03", "state__care", 8), "value", "admitted"
        )
    )
    end_anchor = draft(
        working.write(
            _HISTORY, _event("patient", "a03", "state__care", 15), "value", "discharged"
        )
    )

    declared = working.declared(C6Oracle(), start_anchor, tail_row, genesis, end_anchor)

    assert declared == {0, 3}


def test_c6_failing_series_no_act_reaches_does_not_declare(working: Working) -> None:
    """a02's series was broken by an earlier operation; this operation's
    probe of a03's cell declares nothing."""
    working.write(_PATIENTS, _patient("a02"), "prop__state__care", "discharged")
    working.begin()
    passing = probe(
        _PATIENTS, working.row(_PATIENTS, _patient("a03")), "prop__state__care"
    )

    assert working.declared(C6Oracle(), passing) == frozenset()


def test_c6_retype_of_tracked_column_declares(working: Working) -> None:
    """Retyping tracked `prop__run__care` to DOUBLE breaks every series'
    round-trip (`1.0` against anchor `1`): it declares. An earlier
    operation's history row for untracked `entered__care` (`16` against a02's
    cell `15`) fails C6; the same retype of `prop__entered__care` reaches no
    series, so it does not declare."""
    working.add(_HISTORY, history_row("patient", "a02", "entered__care", 15, "16"))
    working.begin()
    tracked = draft(
        working.retype(_PATIENTS, "prop__run__care", "DOUBLE", pa.float64())
    )
    untracked = draft(
        working.retype(_PATIENTS, "prop__entered__care", "DOUBLE", pa.float64())
    )

    assert working.declared(C6Oracle(), tracked, untracked) == {0}


# ---------------------------------------------------------------------------
# C11
# ---------------------------------------------------------------------------


def test_c11_emptied_tracked_pair_declares_every_remover(working: Working) -> None:
    """Removing every history row of ward's tracked `capacity__units` breaks
    the converse clause: both removers declare; a removal leaving its own
    pair present does not."""
    b01 = draft(working.remove(_HISTORY, _event("ward", "b01", "capacity__units", 0)))
    b02 = draft(working.remove(_HISTORY, _event("ward", "b02", "capacity__units", 0)))
    head = draft(working.remove(_HISTORY, _event("engine__queue", "c02", "head", 0)))

    assert working.declared(C11Oracle(), b01, b02, head) == {0, 1}


def test_c11_pair_left_present_does_not_declare(working: Working) -> None:
    """Removing one of the pair's two rows leaves C11 passing."""
    b01 = draft(working.remove(_HISTORY, _event("ward", "b01", "capacity__units", 0)))

    assert working.declared(C11Oracle(), b01) == frozenset()


def test_c11_history_row_for_untracked_property_declares(working: Working) -> None:
    """A history row for patient's untracked `ward` breaks the forward
    clause; one for the tracked `run__care` does not."""
    untracked = draft(
        working.add(_HISTORY, history_row("patient", "a01", "ward", 50, "b01"))
    )
    tracked = draft(
        working.add(_HISTORY, history_row("patient", "a01", "run__care", 50, "0"))
    )

    assert working.declared(C11Oracle(), untracked, tracked) == {0}


def test_c11_drop_of_tracked_column_declares(working: Working) -> None:
    """Dropping tracked `prop__run__care` leaves its history rows without a
    tracked column: it declares, its flag read from the source sidecar (the
    working set no longer carries it). An earlier operation's history row
    for untracked patient `ward` fails C11's forward clause; dropping
    `prop__ward` reaches no series, so it does not declare."""
    working.add(_HISTORY, history_row("patient", "a01", "ward", 50, "b01"))
    working.begin()
    tracked = draft(working.drop(_PATIENTS, "prop__run__care"))
    untracked = draft(working.drop(_PATIENTS, "prop__ward"))

    assert working.declared(C11Oracle(), tracked, untracked) == {0}


def test_c11_column_act_on_untracked_column_does_not_declare(
    working: Working,
) -> None:
    """An earlier operation's history row for untracked patient `ward`
    fails C11's forward clause; renaming `prop__ward` reaches no series, so
    it declares nothing."""
    working.add(_HISTORY, history_row("patient", "a01", "ward", 50, "b01"))
    working.begin()
    renamed = draft(working.rename(_PATIENTS, "prop__ward", "prop__wards"))

    assert working.declared(C11Oracle(), renamed) == frozenset()


# ---------------------------------------------------------------------------
# C13
# ---------------------------------------------------------------------------


def test_c13_removed_genesis_row_declares(working: Working) -> None:
    """Removing a02's genesis row (at its created_sim_time, 5) declares; the
    removal of the same series' later row does not."""
    genesis = draft(
        working.remove(_HISTORY, _event("patient", "a02", "state__care", 5))
    )
    later = draft(working.remove(_HISTORY, _event("patient", "a02", "state__care", 15)))

    assert working.declared(C13Oracle(), genesis, later) == {0}


def test_c13_moved_created_sim_time_declares_through_the_records_row(
    working: Working,
) -> None:
    """Moving a04's created_sim_time off its genesis rows declares; a write
    to a passing record's row does not."""
    moved = draft(working.write(_PATIENTS, _patient("a04"), "created_sim_time", 21))
    passing = probe(_PATIENTS, working.row(_PATIENTS, _patient("a02")), "prop__ward")

    assert working.declared(C13Oracle(), moved, passing) == {0}


def test_c13_reads_only_record_id_and_created_sim_time_of_the_row(
    working: Working,
) -> None:
    """An earlier operation moved a04's created_sim_time off its genesis
    rows, so C13 already fails a04. Writing an unread cell of that row --
    untracked `prop__ward`, or tracked `prop__state__care`'s own cell --
    leaves C13's verdict unchanged and declares nothing; moving its
    created_sim_time again declares."""
    working.write(_PATIENTS, _patient("a04"), "created_sim_time", 21)
    working.begin()
    other_cell = draft(working.write(_PATIENTS, _patient("a04"), "prop__ward", "b02"))
    tracked_cell = draft(
        working.write(_PATIENTS, _patient("a04"), "prop__state__care", "bogus")
    )
    moved = draft(working.write(_PATIENTS, _patient("a04"), "created_sim_time", 22))

    assert working.declared(C13Oracle(), other_cell, tracked_cell, moved) == {2}


def test_c13_created_sim_time_kept_on_genesis_does_not_declare(
    working: Working,
) -> None:
    """Rewriting a records row's created_sim_time to its own value leaves
    every genesis row in place."""
    kept = draft(working.write(_PATIENTS, _patient("a04"), "created_sim_time", 20))

    assert working.declared(C13Oracle(), kept) == frozenset()


def test_rename_of_tracked_column_declares_c11_and_c13(working: Working) -> None:
    """Renaming tracked `prop__run__care` strands its history under the old
    property: C11 fails both pairs and C13 every record's genesis row for
    the new one, each declared by the rename; renaming untracked
    `prop__entered__care` declares neither."""
    tracked = draft(working.rename(_PATIENTS, "prop__run__care", "prop__runs__care"))
    untracked = draft(
        working.rename(_PATIENTS, "prop__entered__care", "prop__entry__care")
    )

    assert working.declared(C11Oracle(), tracked, untracked) == {0}
    assert working.declared(C13Oracle(), tracked, untracked) == {0}


# ---------------------------------------------------------------------------
# C21
# ---------------------------------------------------------------------------


def test_c21_sim_time_past_slice_at_declares(working: Working) -> None:
    """a03's state at 30 moved to 150 lies past slice_at; a04's at 25
    moved onto slice_at itself does not."""
    past = draft(
        working.write(
            _HISTORY, _event("patient", "a03", "state__care", 30), "sim_time", 150
        )
    )
    at = draft(
        working.write(
            _HISTORY, _event("patient", "a04", "state__care", 25), "sim_time", 100
        )
    )

    assert working.declared(C21Oracle(), past, at) == {0}


def test_c21_entered_past_slice_at_declares(working: Working) -> None:
    """a02's `entered__care` at 150 lies past slice_at; a03's at slice_at
    itself and a04's run number 150 (a value, no instant) do not."""
    entered = "prop__entered__care"
    past = draft(working.write(_PATIENTS, _patient("a02"), entered, 150))
    at = draft(working.write(_PATIENTS, _patient("a03"), entered, 100))
    value = draft(working.write(_PATIENTS, _patient("a04"), "prop__run__care", 150))

    assert working.declared(C21Oracle(), past, at, value) == {0}


def test_c21_unread_cell_of_a_failing_row_does_not_declare(working: Working) -> None:
    """An earlier operation put a02's `entered__care` past slice_at; writing
    its ward declares nothing."""
    working.write(_PATIENTS, _patient("a02"), "prop__entered__care", 150)
    working.begin()
    unread = draft(working.write(_PATIENTS, _patient("a02"), "prop__ward", "b02"))

    assert working.declared(C21Oracle(), unread) == frozenset()


# ---------------------------------------------------------------------------
# C22
# ---------------------------------------------------------------------------


def test_c22_tied_sim_time_declares(working: Working) -> None:
    """a03's discharge at 22 moved onto 15 ties; a04's at 25 moved to 26
    does not."""
    tied = draft(
        working.write(
            _HISTORY, _event("patient", "a03", "state__care", 22), "sim_time", 15
        )
    )
    moved = draft(
        working.write(
            _HISTORY, _event("patient", "a04", "state__care", 25), "sim_time", 26
        )
    )

    assert working.declared(C22Oracle(), tied, moved) == {0}


def test_c22_repeated_value_declares(working: Working) -> None:
    """a03's state at 15 written to `waiting` repeats its predecessor's;
    a04's at 25 written to `admitted` does not."""
    repeated = draft(
        working.write(
            _HISTORY, _event("patient", "a03", "state__care", 15), "value", "waiting"
        )
    )
    changed = draft(
        working.write(
            _HISTORY, _event("patient", "a04", "state__care", 25), "value", "admitted"
        )
    )

    assert working.declared(C22Oracle(), repeated, changed) == {0}


def test_c22_creation_null_moved_behind_another_row_declares(
    working: Working,
) -> None:
    """Queue c01's NULL creation head moved from 0 to 40 follows its head at
    30, in an unmarked column; c02's, its series' one row, stays the first."""
    behind = draft(
        working.write(
            _HISTORY, _event("engine__queue", "c01", "head", 0), "sim_time", 40
        )
    )
    alone = draft(
        working.write(
            _HISTORY, _event("engine__queue", "c02", "head", 0), "sim_time", 40
        )
    )

    assert working.declared(C22Oracle(), behind, alone) == {0}


def test_c22_column_act_declares_only_through_a_late_null(working: Working) -> None:
    """Earlier operations moved c01's NULL head behind its other row and tied
    a02's state series. Renaming the head's column, whose mark the NULL clause
    reads, declares; renaming the state's, which the tie does not read, does
    not."""
    working.write(_HISTORY, _event("engine__queue", "c01", "head", 0), "sim_time", 40)
    working.write(_HISTORY, _event("patient", "a02", "state__care", 15), "sim_time", 5)
    working.begin()
    emptied = draft(
        working.rename("records__engine__queue", "prop__head", "prop__front")
    )
    tied = draft(working.rename(_PATIENTS, "prop__state__care", "prop__stage__care"))

    assert working.declared(C22Oracle(), emptied, tied) == {0}


def test_c22_touch_off_the_broken_series_does_not_declare(working: Working) -> None:
    """An earlier operation tied a02's state series; a probe of a03's run
    series and a write to a02's records state cell (a records act, which C22
    does not read) do not declare."""
    working.write(_HISTORY, _event("patient", "a02", "state__care", 15), "sim_time", 5)
    working.begin()
    other = probe(
        _HISTORY,
        working.row(_HISTORY, _event("patient", "a03", "run__care", 30)),
        "value",
    )
    records = draft(
        working.write(_PATIENTS, _patient("a02"), "prop__state__care", "waiting")
    )

    assert working.declared(C22Oracle(), other, records) == frozenset()


def test_c22_no_history_table_declares_nothing(working: Working) -> None:
    """A working set carrying no `history` table (an engine-invariant edge)
    has no series: a tracked column renamed declares nothing."""
    del working.state.tables[_HISTORY]
    working.begin()
    renamed = draft(working.rename(_PATIENTS, "prop__run__care", "prop__runs__care"))

    assert working.declared(C22Oracle(), renamed) == frozenset()
