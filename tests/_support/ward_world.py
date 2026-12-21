"""The ward world (`write_ward_emit`, written through `write_emit`): one fact
type, `patient`, running two lifecycles: `visit` (`arrived` initial,
`treated`, `discharged` terminal and deactivating) and `billing` (`open`
initial, `paid` terminal). The trunk is sliced at 100:

- p1 (terminal): arrived 0, treated 30, discharged 60 (deactivated at 60);
  billing open from 0.
- p2 (re-entry): arrived 0, treated 20, re-enters arrived at 50 on run 2;
  billing open 0, paid 50.
- p3 (never started): created at 0, no visit or billing state ever.
- p4 (late start): created at 10 with no state; arrived and open at 40.
- p5: created at 70, arrived and open at 70 — after every horizon the tests
  read.

The state-selected-at derivation tests and the source state-table and
events-source tests read it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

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
    roles=(),
)

_BILLING = LifecycleDecl(
    name="billing",
    initial_state="open",
    states=(
        StateDecl("open"),
        StateDecl("paid", terminal=True, deactivates_record=False),
    ),
    roles=(),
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


WARD_ROWS = [
    _patient_row("p1", 0, 60, ("discharged", 1, 60), ("open", 1, 0), 60),
    _patient_row("p2", 0, 50, ("arrived", 2, 50), ("paid", 1, 50), None),
    _patient_row("p3", 0, 0, (None, 0, None), (None, 0, None), None),
    _patient_row("p4", 10, 40, ("arrived", 1, 40), ("open", 1, 40), None),
    _patient_row("p5", 70, 70, ("arrived", 1, 70), ("open", 1, 70), None),
]
"""Every patient's records row at the tape's end."""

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
            f"records__{WARD_KIND}": WARD_ROWS,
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
