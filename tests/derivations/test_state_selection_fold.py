"""Tests for the selection-aware fold (doc § 6, § 11): the selection intervals
(`build_state_selection_intervals_sql`) and the fold's `selection` keyword
(`build_row_state_events_sql`), Claims 16, 21, 29 and 30.

The Evidence world (`write_evidence_emit`, written through `write_emit`) is
the design doc's spike fixture: one fact type, `patient`, running one
lifecycle `ed` (`waiting` initial, `treating`, `discharged` terminal and
deactivating, `left` terminal) beside a tracked author property `bed`. The
trunk is sliced at 100:

- e1 (deactivating terminal): waiting 0, treating 20, discharged 50
  (deactivated at 50); bed b1 0, b2 30.
- e2 (late start): created at 0 with no state; waiting 30, treating 60;
  bed b3 0, b4 70.
- e3 (re-entry): waiting 0, treating 10, waiting 40, treating 80; bed b5 0.
- e4 (run restart): waiting 0, left 20, waiting 50 on run 2; bed b6 0.
- e5 (never started): created at 10, no state ever; bed b7 10.

Three corrupted bundles derive from it: `tie` (a `tick_collision` moving e2's
treating@60 onto 30: a same-instant tie {waiting, treating} whose tie-order
winner is treating), `tape_end` (records cells hand-edited to disagree with
`history` at the tape's end) and `outside` (a state a defect put outside
ed's states, in e4's cell and in e3's history and cell).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from _support.corrupt_runs import (
    collide_history,
    hand_edited,
    mutate_cell,
    run_corrupt,
)
from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.config.models import NotIn
from fabulexa_forge.derivations.row_state_events import (
    TapeEndReconciliation,
    build_row_state_events_sql,
    fold_row_column_names,
)
from fabulexa_forge.derivations.state_selection import (
    build_state_selected_at_sql,
    build_state_selection_intervals_sql,
)
from fabulexa_forge.reader.emit import open_emit

from ._fold_emits import tracked

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue

pytestmark = pytest.mark.conformant_emits

KIND = "patient"
"""The Evidence world's one type."""

SLICE_AT = 100
"""The trunk's `slice_at`: the tape's end."""

STATE = "state__ed"
"""The lifecycle's state property."""

STATE_COLUMN = f"prop__{STATE}"
"""Its records column."""

BED = "bed"
"""The tracked author property."""

ALL_TRACKED = frozenset({BED, STATE, "run__ed"})
"""Every history-tracked property of `patient`: the default change scope."""

_FORK = "trunk"
_SEED = 3
_ORIGIN = "arrives:walk_in"
_IDS = ("e1", "e2", "e3", "e4", "e5")

_ED = LifecycleDecl(
    name="ed",
    initial_state="waiting",
    states=(
        StateDecl("waiting"),
        StateDecl("treating"),
        StateDecl("discharged", terminal=True, deactivates_record=True),
        StateDecl("left", terminal=True, deactivates_record=False),
    ),
)

_PATIENT = TypeDecl(
    name=KIND,
    role="fact",
    origins=(OriginDecl(_ORIGIN, "arrives", name="walk_in"),),
    properties=(tracked(BED),),
    lifecycles=("ed",),
    element_columns={"roles__bound": role_elements(), "roles__output": role_elements()},
)


def _patient_row(
    record_id: str,
    created: int,
    last_mutation: int,
    ed: tuple[str | None, int, int | None],
    bed: str,
    deactivated_at: int | None,
) -> dict[str, object]:
    """One patient's records row at the tape's end; `ed` is the lifecycle's
    (state, run, entered) cells; record_index follows `_IDS`."""
    row = structural_row(
        record_id,
        _IDS.index(record_id),
        created,
        last_mutation,
        _ORIGIN,
        _IDS.index(record_id),
    )
    state, run, entered = ed
    row["active"] = deactivated_at is None
    row["deactivated_at"] = deactivated_at
    row[f"prop__{BED}"] = bed
    row[STATE_COLUMN] = state
    row["prop__run__ed"] = run
    row["prop__entered__ed"] = entered
    return row


_ROWS = [
    _patient_row("e1", 0, 50, ("discharged", 1, 50), "b2", 50),
    _patient_row("e2", 0, 70, ("treating", 1, 60), "b4", None),
    _patient_row("e3", 0, 80, ("treating", 1, 80), "b5", None),
    _patient_row("e4", 0, 50, ("waiting", 2, 50), "b6", None),
    _patient_row("e5", 10, 10, (None, 0, None), "b7", None),
]

_HISTORY: list[tuple[str, str, int, str | None]] = [
    ("e1", STATE, 0, "waiting"),
    ("e1", "run__ed", 0, "1"),
    ("e1", BED, 0, "b1"),
    ("e1", STATE, 20, "treating"),
    ("e1", BED, 30, "b2"),
    ("e1", STATE, 50, "discharged"),
    ("e2", STATE, 0, None),
    ("e2", "run__ed", 0, "0"),
    ("e2", BED, 0, "b3"),
    ("e2", STATE, 30, "waiting"),
    ("e2", "run__ed", 30, "1"),
    ("e2", STATE, 60, "treating"),
    ("e2", BED, 70, "b4"),
    ("e3", STATE, 0, "waiting"),
    ("e3", "run__ed", 0, "1"),
    ("e3", BED, 0, "b5"),
    ("e3", STATE, 10, "treating"),
    ("e3", STATE, 40, "waiting"),
    ("e3", STATE, 80, "treating"),
    ("e4", STATE, 0, "waiting"),
    ("e4", "run__ed", 0, "1"),
    ("e4", BED, 0, "b6"),
    ("e4", STATE, 20, "left"),
    ("e4", STATE, 50, "waiting"),
    ("e4", "run__ed", 50, "2"),
    ("e5", STATE, 10, None),
    ("e5", "run__ed", 10, "0"),
    ("e5", BED, 10, "b7"),
]
"""(record_id, property, sim_time, value): every tracked series, creation
seeds included."""


def write_evidence_emit(dest: Path) -> Path:
    """Write the Evidence world (module docstring) into `dest`, an existing
    directory.

    Returns:
        `dest`.
    """
    write_emit(
        dest,
        types=(_PATIENT,),
        lifecycles=(_ED,),
        rows={
            f"records__{KIND}": _ROWS,
            "history": [
                history_row(KIND, record_id, prop, sim_time, value)
                for record_id, prop, sim_time, value in _HISTORY
            ],
        },
        branches=[
            {
                "fork_path": _FORK,
                "parent": None,
                "slice_at": SLICE_AT,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def _where_record(record_id: str) -> str:
    """A SQL WHERE clause naming one patient."""
    return f" WHERE \"record_id\" = '{record_id}'"


_TAPE_END_EDITS = (
    f'UPDATE "records__{KIND}" SET "prop__{BED}" = \'b9\'{_where_record("e2")}',
    f'UPDATE "records__{KIND}" SET "{STATE_COLUMN}" = \'waiting\'{_where_record("e3")}',
    f'UPDATE "records__{KIND}" SET "{STATE_COLUMN}" = \'treating\''
    f"{_where_record('e4')}",
    f'UPDATE "records__{KIND}" SET "{STATE_COLUMN}" = \'left\'{_where_record("e5")}',
)
"""The tape's-end disagreements: e2's bed cell (b4 in history), e3's state
cell waiting (treating), e4's treating (waiting), e5's left (never started)."""

OUTSIDE = "lost"
"""The state a defect put outside ed's states."""

_OUTSIDE_HISTORY_EDITS = (
    f'UPDATE "history" SET "value" = \'{OUTSIDE}\''
    f'{_where_record("e3")} AND "property" = \'{STATE}\' AND "sim_time" = 80',
    f'UPDATE "records__{KIND}" SET "{STATE_COLUMN}" = \'{OUTSIDE}\''
    f"{_where_record('e3')}",
)
"""e3's treating@80 history row and its state cell, both set outside."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean Evidence world and its three corrupted bundles."""
    root = tmp_path_factory.mktemp("state_selection_fold")
    clean = root / "clean"
    clean.mkdir()
    write_evidence_emit(clean)
    mutated = run_corrupt(
        clean,
        [
            mutate_cell(
                f"records__{KIND}",
                "e4",
                STATE_COLUMN,
                {"kind": "sentinel", "value": OUTSIDE},
            )
        ],
        root / "mutated",
        _SEED,
    )
    return {
        "clean": clean,
        "tie": run_corrupt(
            clean,
            [collide_history(KIND, "e2", STATE, "treating")],
            root / "tie",
            _SEED,
        ),
        "tape_end": hand_edited(clean, root / "tape_end", _TAPE_END_EDITS),
        "outside": hand_edited(mutated, root / "outside", _OUTSIDE_HISTORY_EDITS),
    }


# --- Helpers ---------------------------------------------------------------


def fold_events(
    emit_dir: Path,
    selection: Mapping[str, PredicateValue] | None,
    *,
    properties: frozenset[str],
    change_scope: frozenset[str],
    reconcile: bool,
) -> list[dict[str, Any]]:
    """The ordered fold of `patient`, each row keyed by column; `reconcile`
    closes it with the streaming reconciliation (live rows, at `SLICE_AT`)."""
    with open_emit(emit_dir) as emit:
        names = fold_row_column_names(emit.sidecar, KIND, properties, ())
        sql = build_row_state_events_sql(
            emit.sidecar,
            _FORK,
            KIND,
            properties,
            change_scope,
            ordered=True,
            with_row_ordinal=False,
            record_identity=(),
            reconcile=(
                TapeEndReconciliation(SLICE_AT, live_rows_only=True)
                if reconcile
                else None
            ),
            selection=selection,
        )
        return [dict(zip(names, row, strict=True)) for row in emit.query(sql, ())]


def by_record(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """`events` grouped by record in `_IDS` order, fold order within one."""
    return [
        event
        for record_id in _IDS
        for event in events
        if event["record_id"] == record_id
    ]


def ops(events: list[dict[str, Any]]) -> list[tuple[str, int, str]]:
    """Each event's (record_id, event_sim_time, op), `by_record` order."""
    return [
        (str(event["record_id"]), int(event["event_sim_time"]), str(event["op"]))
        for event in by_record(events)
    ]


def moves(events: list[dict[str, Any]]) -> list[tuple[str, int, str]]:
    """`ops` without the `u` events: the record entering and leaving."""
    return [event for event in ops(events) if event[2] != "u"]


def materialize(events: list[dict[str, Any]], at: int) -> list[str]:
    """The record ids live after applying every event at or before `at` in
    fold order (upsert on 'c' / 'u' / 'r', delete on 'd'), sorted."""
    live: set[str] = set()
    for event in events:
        if int(event["event_sim_time"]) > at:
            continue
        if event["op"] == "d":
            live.discard(str(event["record_id"]))
        else:
            live.add(str(event["record_id"]))
    return sorted(live)


def selected_at(
    emit_dir: Path, selection: Mapping[str, PredicateValue], horizon: int | None
) -> list[str]:
    """The record ids `selection` selects at `horizon` (None: the records
    cells), sorted: the as-of selection."""
    with open_emit(emit_dir) as emit:
        sql = build_state_selected_at_sql(
            emit.sidecar, _FORK, KIND, selection, horizon=horizon
        )
        return sorted(str(row[0]) for row in emit.query(sql, ()))


def selection_spans(
    emit_dir: Path, selection: Mapping[str, PredicateValue], reconcile_at: int | None
) -> list[tuple[str, int, int | None]]:
    """Each (record_id, selected_from, selected_to) span, sorted."""
    with open_emit(emit_dir) as emit:
        sql = build_state_selection_intervals_sql(
            emit.sidecar, _FORK, KIND, selection, reconcile_at=reconcile_at
        )
        return sorted(
            (str(row[0]), int(row[2]), None if row[3] is None else int(row[3]))
            for row in emit.query(sql, ())
        )


def spanned_at(spans: list[tuple[str, int, int | None]], at: int) -> list[str]:
    """The record ids with a span holding instant `at`, sorted."""
    return sorted(
        record_id
        for record_id, start, end in spans
        if start <= at and (end is None or at < end)
    )


def live_at(at: int) -> set[str]:
    """The Evidence world's records created by `at` and not deactivated by
    it."""
    return {
        str(row["record_id"])
        for row in _ROWS
        if int(str(row["created_sim_time"])) <= at
        and (row["deactivated_at"] is None or int(str(row["deactivated_at"])) > at)
    }


# --- The six forms: intervals and moves against the as-of selection ---------

SIX_FORMS: dict[str, dict[str, PredicateValue]] = {
    "waiting_or_treating": {"ed": ["waiting", "treating"]},
    "treating": {"ed": "treating"},
    "not_waiting": {"ed": NotIn(not_in=["waiting"])},
    "not_waiting_nor_null": {"ed": NotIn(not_in=["waiting", None])},
    "never_started": {"ed": [None]},
    "terminal": {"ed": ["discharged", "left"]},
}
"""The spike's six selection forms (doc § Evidence)."""

INSTANTS = range(0, SLICE_AT + 1, 5)
"""Every event instant of the Evidence world and the instants between them."""


@pytest.mark.parametrize("form", list(SIX_FORMS))
def test_intervals_equal_as_of_selection(form: str, bundles: dict[str, Path]) -> None:
    """At every instant the records the selection intervals hold are exactly
    those the as-of selection selects (a deactivation ends no span); at the
    tape's end the reconciled intervals hold the records cells' selection."""
    selection = SIX_FORMS[form]
    spans = selection_spans(bundles["clean"], selection, None)
    for at in INSTANTS:
        assert spanned_at(spans, at) == selected_at(bundles["clean"], selection, at), at
    reconciled = selection_spans(bundles["clean"], selection, SLICE_AT)
    assert spanned_at(reconciled, SLICE_AT) == selected_at(
        bundles["clean"], selection, None
    )


@pytest.mark.parametrize("form", list(SIX_FORMS))
def test_moves_materialize_to_live_selection(
    form: str, bundles: dict[str, Path]
) -> None:
    """Materializing the selected fold to each instant yields exactly the
    records selected and live there (doc § 6: an exit at a deactivation
    while selected, an enter only where the selection turns on)."""
    selection = SIX_FORMS[form]
    events = fold_events(
        bundles["clean"],
        selection,
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=False,
    )
    for at in INSTANTS:
        expected = sorted(
            set(selected_at(bundles["clean"], selection, at)) & live_at(at)
        )
        assert materialize(events, at) == expected, at


# --- Claim 16: doc § 6's table row by row -------------------------------------

_TABLE_ROWS: dict[str, list[tuple[str, int, str]]] = {
    # e1 created unselected: nothing; enters at 20; leaves at its deactivation
    # instant: one 'd'. e2 enters after a late start; e3 re-enters with a new
    # 'c'; e4 and e5 never selected: nothing.
    "treating": [
        ("e1", 20, "c"),
        ("e1", 30, "u"),
        ("e1", 50, "d"),
        ("e2", 60, "c"),
        ("e2", 70, "u"),
        ("e3", 10, "c"),
        ("e3", 40, "d"),
        ("e3", 80, "c"),
    ],
    # e1 created selected: 'c'; a change between admitted states: 'u'.
    "waiting_or_treating": [
        ("e1", 0, "c"),
        ("e1", 20, "u"),
        ("e1", 30, "u"),
        ("e1", 50, "d"),
        ("e2", 30, "c"),
        ("e2", 60, "u"),
        ("e2", 70, "u"),
        ("e3", 0, "c"),
        ("e3", 10, "u"),
        ("e3", 40, "u"),
        ("e3", 80, "u"),
        ("e4", 0, "c"),
        ("e4", 20, "d"),
        ("e4", 50, "c"),
    ],
    # e1 deactivated while selected: its state change's 'u', then the 'd'.
    "not_waiting": [
        ("e1", 20, "c"),
        ("e1", 30, "u"),
        ("e1", 50, "u"),
        ("e1", 50, "d"),
        ("e2", 0, "c"),
        ("e2", 30, "d"),
        ("e2", 60, "c"),
        ("e2", 70, "u"),
        ("e3", 10, "c"),
        ("e3", 40, "d"),
        ("e3", 80, "c"),
        ("e4", 20, "c"),
        ("e4", 50, "d"),
        ("e5", 10, "c"),
    ],
    # e1 enters at its deactivation instant: 'c' then 'd'.
    "terminal": [
        ("e1", 50, "c"),
        ("e1", 50, "d"),
        ("e4", 20, "c"),
        ("e4", 50, "d"),
    ],
}
"""Form -> the selected fold's (record_id, sim_time, op) under every tracked
property's change scope (doc § 6's table)."""


@pytest.mark.parametrize("form", list(_TABLE_ROWS))
def test_doc_table_rows(form: str, bundles: dict[str, Path]) -> None:
    """Each record's events follow doc § 6's table: created selected 'c',
    enter 'c', exit 'd', a 'u' between admitted states, a deactivation while
    selected 'd', an enter at a deactivation 'c' then 'd', nothing outside."""
    events = fold_events(
        bundles["clean"],
        SIX_FORMS[form],
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=False,
    )
    assert ops(events) == _TABLE_ROWS[form]


def test_enter_then_deactivate_is_c_then_d(bundles: dict[str, Path]) -> None:
    """An enter at a deactivation instant renders 'c' carrying the
    after-image at that instant, then the deactivation's 'd' with a NULL
    image, consecutive in fold order (Claim 16, doc § 6)."""
    events = fold_events(
        bundles["clean"],
        SIX_FORMS["terminal"],
        properties=frozenset({BED, STATE}),
        change_scope=ALL_TRACKED,
        reconcile=False,
    )
    e1 = [event for event in events if event["record_id"] == "e1"]
    images = [(event["op"], event[f"prop__{BED}"], event[STATE_COLUMN]) for event in e1]
    assert images == [("c", "b2", "discharged"), ("d", None, None)]


def test_enter_carries_after_image(bundles: dict[str, Path]) -> None:
    """A re-entry 'c' carries the as-of values at its instant."""
    events = fold_events(
        bundles["clean"],
        SIX_FORMS["treating"],
        properties=frozenset({BED, STATE}),
        change_scope=ALL_TRACKED,
        reconcile=False,
    )
    entries = [
        (event["event_sim_time"], event[f"prop__{BED}"], event[STATE_COLUMN])
        for event in events
        if event["record_id"] == "e3"
    ]
    assert entries == [(10, "b5", "treating"), (40, None, None), (80, "b5", "treating")]


_SCOPES = {
    "every_tracked": ALL_TRACKED,
    "only_bed": frozenset({BED}),
    "only_run": frozenset({"run__ed"}),
    "nothing": frozenset(),
}
"""Change scopes, three of which exclude `state__ed`."""

_PROJECTIONS = {
    "bed": frozenset({BED}),
    "bed_and_state": frozenset({BED, STATE}),
}
"""After-image projections with and without the state column."""


@pytest.mark.parametrize("projection", list(_PROJECTIONS))
@pytest.mark.parametrize("scope", list(_SCOPES))
@pytest.mark.parametrize("form", list(_TABLE_ROWS))
def test_enter_exit_whatever_scope_and_projection(
    form: str, scope: str, projection: str, bundles: dict[str, Path]
) -> None:
    """Enter and exit fire under every change scope and projection: the
    moves equal those under the full scope (Claim 16, doc § 6)."""
    events = fold_events(
        bundles["clean"],
        SIX_FORMS[form],
        properties=_PROJECTIONS[projection],
        change_scope=_SCOPES[scope],
        reconcile=False,
    )
    expected = [event for event in _TABLE_ROWS[form] if event[2] != "u"]
    assert moves(events) == expected


def test_u_follows_change_scope(bundles: dict[str, Path]) -> None:
    """Inside the selection a 'u' fires only where the change scope changes:
    under `only bed`, e1's state change 20 (between admitted states) gives
    none and its bed change 30 one."""
    events = fold_events(
        bundles["clean"],
        SIX_FORMS["waiting_or_treating"],
        properties=frozenset({BED}),
        change_scope=frozenset({BED}),
        reconcile=False,
    )
    updates = [event for event in ops(events) if event[2] == "u"]
    assert updates == [("e1", 30, "u"), ("e2", 70, "u")]


def test_no_selection_is_todays_fold(bundles: dict[str, Path]) -> None:
    """With `selection=None` the fold's rows are the unselected fold's: a
    'c' at creation, a 'u' per change instant, a 'd' at deactivation."""
    events = fold_events(
        bundles["clean"],
        None,
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=False,
    )
    rows = [
        (*op, event[f"prop__{BED}"])
        for op, event in zip(ops(events), by_record(events), strict=True)
    ]
    assert rows == [
        ("e1", 0, "c", "b1"),
        ("e1", 20, "u", "b1"),
        ("e1", 30, "u", "b2"),
        ("e1", 50, "u", "b2"),
        ("e1", 50, "d", None),
        ("e2", 0, "c", "b3"),
        ("e2", 30, "u", "b3"),
        ("e2", 60, "u", "b3"),
        ("e2", 70, "u", "b4"),
        ("e3", 0, "c", "b5"),
        ("e3", 10, "u", "b5"),
        ("e3", 40, "u", "b5"),
        ("e3", 80, "u", "b5"),
        ("e4", 0, "c", "b6"),
        ("e4", 20, "u", "b6"),
        ("e4", 50, "u", "b6"),
        ("e5", 10, "c", "b7"),
    ]


# --- Claim 29: a same-instant tie --------------------------------------------

_TIE_MOVES: dict[str, list[tuple[str, int, str]]] = {
    # selected before 30 (never started), sub-event 1 waiting leaves,
    # sub-event 2 treating re-enters
    "null_or_treating": [("e2", 0, "c"), ("e2", 30, "d"), ("e2", 30, "c")],
    # unselected before, sub-event 1 enters, sub-event 2 leaves
    "waiting": [("e2", 30, "c"), ("e2", 30, "d")],
    # sub-event 1 stays out, sub-event 2 enters
    "treating": [("e2", 30, "c")],
}
"""Form -> e2's moves on the `tie` bundle, where e2's state ties {waiting,
treating} at 30 (tie order waiting, then the winner treating)."""

_TIE_FORMS: dict[str, dict[str, PredicateValue]] = {
    "null_or_treating": {"ed": [None, "treating"]},
    "waiting": {"ed": "waiting"},
    "treating": {"ed": "treating"},
}


@pytest.mark.parametrize("form", list(_TIE_MOVES))
def test_tie_renders_in_sub_event_order(form: str, bundles: dict[str, Path]) -> None:
    """A tie leaving and re-entering renders 'd' then 'c', one entering and
    leaving 'c' then 'd'; the last event at the instant agrees with the
    as-of selection there (Claim 29, doc § 6, § 11)."""
    selection = _TIE_FORMS[form]
    events = fold_events(
        bundles["tie"],
        selection,
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=False,
    )
    e2 = [event for event in moves(events) if event[0] == "e2"]
    assert e2 == _TIE_MOVES[form]
    assert ("e2" in materialize(events, 30)) == (
        "e2" in selected_at(bundles["tie"], selection, 30)
    )


# --- Claim 21: the tape's-end 'r' --------------------------------------------


def test_reconciliation_classified_by_its_after_image(
    bundles: dict[str, Path],
) -> None:
    """At the tape's end, an 'r' renders 'r' selected before and after (e2's
    bed cell), 'c' entering (e4's cell treating), 'd' leaving (e3's cell
    waiting) and nothing outside both (e5's cell left), where the
    unselected fold reconciles all four (Claim 21, doc § 11)."""
    selected = fold_events(
        bundles["tape_end"],
        SIX_FORMS["treating"],
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=True,
    )
    unselected = fold_events(
        bundles["tape_end"],
        None,
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=True,
    )
    at_end = [
        (event["record_id"], event["op"], event[f"prop__{BED}"])
        for event in by_record(selected)
        if event["event_sim_time"] == SLICE_AT
    ]
    assert at_end == [("e2", "r", "b9"), ("e3", "d", None), ("e4", "c", "b6")]
    assert [
        (event["record_id"], event["op"])
        for event in by_record(unselected)
        if event["event_sim_time"] == SLICE_AT
    ] == [("e2", "r"), ("e3", "r"), ("e4", "r"), ("e5", "r")]
    assert materialize(selected, SLICE_AT) == selected_at(
        bundles["tape_end"], SIX_FORMS["treating"], None
    )


# --- Claim 30: a state outside the lifecycle's states ------------------------

_EVERY_STATE: dict[str, PredicateValue] = {
    "ed": ["waiting", "treating", "discharged", "left", None]
}
"""The positive value admitting every declared state and NULL."""

_POSITIVE_SPLITS: list[dict[str, PredicateValue]] = [
    *({"ed": state} for state in ("waiting", "treating", "discharged", "left")),
    {"ed": [None]},
    _EVERY_STATE,
]
"""Every positive split of ed: each state, never started, all of them."""


def test_outside_state_held_by_not_in_only(bundles: dict[str, Path]) -> None:
    """e3 (history and cell `lost` from 80) and e4 (cell `lost` at the tape's
    end) are held by `{not_in: [waiting]}` and by no positive split: in the
    reconciled intervals, at the tape's end, and in the fold's moves
    (Claim 30, doc § 1, § 11)."""
    outside = bundles["outside"]
    not_in = SIX_FORMS["not_waiting"]
    held = selection_spans(outside, not_in, SLICE_AT)
    assert [span for span in held if span[0] in {"e3", "e4"}] == [
        ("e3", 10, 40),
        ("e3", 80, None),
        ("e4", 20, 50),
        ("e4", SLICE_AT, None),
    ]
    assert {"e3", "e4"} <= set(selected_at(outside, not_in, None))
    for positive in _POSITIVE_SPLITS:
        spans = selection_spans(outside, positive, SLICE_AT)
        assert not {"e3", "e4"} & set(spanned_at(spans, SLICE_AT)), positive
        assert not {"e3", "e4"} & set(selected_at(outside, positive, None)), positive
    every = fold_events(
        outside,
        _EVERY_STATE,
        properties=frozenset({BED}),
        change_scope=ALL_TRACKED,
        reconcile=True,
    )
    assert [move for move in moves(every) if move[0] in {"e3", "e4"}] == [
        ("e3", 0, "c"),
        ("e3", 80, "d"),
        ("e4", 0, "c"),
        ("e4", SLICE_AT, "d"),
    ]
