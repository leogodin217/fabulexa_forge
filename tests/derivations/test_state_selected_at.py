"""Tests for derivations.state_selection.build_state_selected_at_sql (Claim 13,
the derivation): the records a `state` selector selects at the tape's end
(the records cells) and at a horizon (the `history` as-of winner).

The ward world (`write_ward_emit`, written through `write_emit`) is one fact
type, `patient`, running two lifecycles: `visit` (`arrived` initial,
`treated`, `discharged` terminal and deactivating) and `billing` (`open`
initial, `paid` terminal). The trunk is sliced at 100:

- p1 (terminal): arrived 0, treated 30, discharged 60 (deactivated at 60);
  billing open from 0.
- p2 (re-entry): arrived 0, treated 20, re-enters arrived at 50 on run 2;
  billing open 0, paid 50.
- p3 (never started): created at 0, no visit or billing state ever.
- p4 (late start): created at 10 with no state; arrived and open at 40.
- p5: created at 70, arrived and open at 70 — after every horizon below.

The source state-table tests (`exporters/source/test_state_tables.py`) read
the same world.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.config.models import NotIn
from fabulexa_forge.derivations.state_selection import build_state_selected_at_sql
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import ColumnNotFoundError

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue

pytestmark = pytest.mark.conformant_emits

WARD_KIND = "patient"
"""The ward world's one type, running `visit` and `billing`."""

WARD_IDS = ("p1", "p2", "p3", "p4", "p5")
"""Every patient, creation order."""

_ORIGIN = "arrives:walk_in"

_VISIT = LifecycleDecl(
    name="visit",
    initial_state="arrived",
    states=(
        StateDecl("arrived"),
        StateDecl("treated"),
        StateDecl("discharged", terminal=True, deactivates_record=True),
    ),
)

_BILLING = LifecycleDecl(
    name="billing",
    initial_state="open",
    states=(
        StateDecl("open"),
        StateDecl("paid", terminal=True, deactivates_record=False),
    ),
)

_PATIENT = TypeDecl(
    name=WARD_KIND,
    role="fact",
    origins=(OriginDecl(_ORIGIN, "arrives", name="walk_in"),),
    lifecycles=("visit", "billing"),
    element_columns={"roles__bound": role_elements(), "roles__output": role_elements()},
)

_Lifecycle = tuple[str | None, int, int | None]
"""One lifecycle's records cells: (state, run, entered)."""


def _patient_row(
    record_id: str,
    created: int,
    last_mutation: int,
    visit: _Lifecycle,
    billing: _Lifecycle,
    deactivated_at: int | None,
) -> dict[str, object]:
    """One patient's records row at the tape's end; record_index follows
    `WARD_IDS`."""
    row = structural_row(
        record_id,
        WARD_IDS.index(record_id),
        created,
        last_mutation,
        _ORIGIN,
        WARD_IDS.index(record_id),
    )
    row["active"] = deactivated_at is None
    row["deactivated_at"] = deactivated_at
    for lifecycle, (state, run, entered) in (("visit", visit), ("billing", billing)):
        row[f"prop__state__{lifecycle}"] = state
        row[f"prop__run__{lifecycle}"] = run
        row[f"prop__entered__{lifecycle}"] = entered
    return row


_WARD_ROWS = [
    _patient_row("p1", 0, 60, ("discharged", 1, 60), ("open", 1, 0), 60),
    _patient_row("p2", 0, 50, ("arrived", 2, 50), ("paid", 1, 50), None),
    _patient_row("p3", 0, 0, (None, 0, None), (None, 0, None), None),
    _patient_row("p4", 10, 40, ("arrived", 1, 40), ("open", 1, 40), None),
    _patient_row("p5", 70, 70, ("arrived", 1, 70), ("open", 1, 70), None),
]

_WARD_HISTORY: list[tuple[str, str, int, str | None]] = [
    ("p1", "state__visit", 0, "arrived"),
    ("p1", "run__visit", 0, "1"),
    ("p1", "state__billing", 0, "open"),
    ("p1", "run__billing", 0, "1"),
    ("p1", "state__visit", 30, "treated"),
    ("p1", "state__visit", 60, "discharged"),
    ("p2", "state__visit", 0, "arrived"),
    ("p2", "run__visit", 0, "1"),
    ("p2", "state__billing", 0, "open"),
    ("p2", "run__billing", 0, "1"),
    ("p2", "state__visit", 20, "treated"),
    ("p2", "state__visit", 50, "arrived"),
    ("p2", "run__visit", 50, "2"),
    ("p2", "state__billing", 50, "paid"),
    ("p3", "state__visit", 0, None),
    ("p3", "run__visit", 0, "0"),
    ("p3", "state__billing", 0, None),
    ("p3", "run__billing", 0, "0"),
    ("p4", "state__visit", 10, None),
    ("p4", "run__visit", 10, "0"),
    ("p4", "state__billing", 10, None),
    ("p4", "run__billing", 10, "0"),
    ("p4", "state__visit", 40, "arrived"),
    ("p4", "run__visit", 40, "1"),
    ("p4", "state__billing", 40, "open"),
    ("p4", "run__billing", 40, "1"),
    ("p5", "state__visit", 70, "arrived"),
    ("p5", "run__visit", 70, "1"),
    ("p5", "state__billing", 70, "open"),
    ("p5", "run__billing", 70, "1"),
]
"""(record_id, property, sim_time, value): every tracked series, creation
seeds included."""


def write_ward_emit(dest: Path) -> Path:
    """Write the ward world (module docstring) into `dest`, an existing
    directory.

    Returns:
        `dest`.
    """
    write_emit(
        dest,
        types=(_PATIENT,),
        lifecycles=(_VISIT, _BILLING),
        rows={
            f"records__{WARD_KIND}": _WARD_ROWS,
            "history": [
                history_row(WARD_KIND, record_id, prop, sim_time, value)
                for record_id, prop, sim_time, value in _WARD_HISTORY
            ],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


@pytest.fixture
def ward_emit(tmp_path: Path) -> Path:
    """The ward world, written for the test (the sweep validates it)."""
    return write_ward_emit(tmp_path)


def _selected(
    emit_dir: Path, selection: dict[str, PredicateValue], horizon: int | None
) -> list[str]:
    """The record ids `selection` selects at `horizon`, sorted, duplicates
    kept."""
    with open_emit(emit_dir) as emit:
        sql = build_state_selected_at_sql(
            emit.sidecar, "trunk", WARD_KIND, selection, horizon=horizon
        )
        return sorted(str(row[0]) for row in emit.query(sql, ()))


_ARRIVED_OR_TREATED: dict[str, PredicateValue] = {"visit": ["arrived", "treated"]}
_NOT_ARRIVED: dict[str, PredicateValue] = {"visit": NotIn(not_in=["arrived"])}
_NOT_ARRIVED_NOR_NULL: dict[str, PredicateValue] = {
    "visit": NotIn(not_in=["arrived", None])
}
_NEVER_STARTED: dict[str, PredicateValue] = {"visit": [None]}
_ARRIVED_AND_OPEN: dict[str, PredicateValue] = {
    "visit": ["arrived"],
    "billing": ["open"],
}

_SELECTIONS = {
    "arrived_or_treated": _ARRIVED_OR_TREATED,
    "not_arrived": _NOT_ARRIVED,
    "not_arrived_nor_null": _NOT_ARRIVED_NOR_NULL,
    "never_started": _NEVER_STARTED,
    "arrived_and_open": _ARRIVED_AND_OPEN,
}

_EXPECTED: dict[str, dict[int | None, list[str]]] = {
    "arrived_or_treated": {
        25: ["p1", "p2"],
        40: ["p1", "p2", "p4"],
        65: ["p2", "p4"],
        None: ["p2", "p4", "p5"],
    },
    "not_arrived": {
        25: ["p2", "p3", "p4"],
        40: ["p1", "p2", "p3"],
        65: ["p1", "p3"],
        None: ["p1", "p3"],
    },
    "not_arrived_nor_null": {
        25: ["p2"],
        40: ["p1", "p2"],
        65: ["p1"],
        None: ["p1"],
    },
    "never_started": {
        25: ["p3", "p4"],
        40: ["p3"],
        65: ["p3"],
        None: ["p3"],
    },
    "arrived_and_open": {
        25: ["p1"],
        40: ["p4"],
        65: ["p4"],
        None: ["p4", "p5"],
    },
}
"""Selection -> horizon (None: the tape's end) -> the ids selected. At 25 p1
is arrived, p2 treated, p3 and p4 never started; at 40 (p4's start,
inclusive) p1 and p2 are treated; at 65 p1 is discharged and p2 re-entered
arrived with billing paid; p5 exists only at the tape's end."""


@pytest.mark.parametrize("horizon", [25, 40, 65, None], ids=str)
@pytest.mark.parametrize("name", list(_SELECTIONS))
def test_selected_at_horizon(name: str, horizon: int | None, ward_emit: Path) -> None:
    """Each selector selects exactly the records whose state admits it: the
    records cells at the tape's end, the `history` as-of winner at a
    horizon (NULL before a late start), each record once."""
    assert _selected(ward_emit, _SELECTIONS[name], horizon) == _EXPECTED[name][horizon]


@pytest.mark.parametrize("horizon", [25, 40, 65, None], ids=str)
def test_not_in_is_the_complement(horizon: int | None, ward_emit: Path) -> None:
    """`[arrived]` and `{not_in: [arrived]}` split the records existing at the
    horizon: disjoint, their union every record created by then."""
    positive = _selected(ward_emit, {"visit": ["arrived"]}, horizon)
    complement = _selected(ward_emit, _NOT_ARRIVED, horizon)
    existing = [
        str(row["record_id"])
        for row in _WARD_ROWS
        if horizon is None or int(str(row["created_sim_time"])) <= horizon
    ]

    assert set(positive).isdisjoint(complement)
    assert sorted(positive + complement) == existing


def test_absent_state_column_raises(ward_emit: Path) -> None:
    """A `prop__state__<L>` the records table lacks raises
    ColumnNotFoundError naming the column."""
    with pytest.raises(ColumnNotFoundError, match="prop__state__shift"):
        _selected(ward_emit, {"shift": ["on"]}, None)
