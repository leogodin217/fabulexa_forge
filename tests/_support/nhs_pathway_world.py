"""The nhs pathway world (`write_nhs_pathway_world`, written through
`write_emit`): one dimension type, `patient`, declaring nhs's nine lifecycles
in registry order (`NHS_LIFECYCLES`) and running three of them; the six it
never runs declare `waiting` and a terminal `closed`. Time is in hours of
`HOUR_NS`; the trunk is sliced at hour 200 and the runtime starts
2024-01-01T00:00:00+00:00.

- p1 (created 0): patient_intake routed 0, complete 1; ed_attendance arrived
  1, triaged 2, admitted 6, then a run restart at 100 (run 2: arrived 100,
  triaged 101, discharged_home 103); inpatient_spell admitted_to_ward 6,
  medically_fit 30, inpatient_discharged 50.
- p2 (created 10): patient_intake routed 10, complete 11; ed_attendance
  arrived 11, discharged_home 13.

Every lifecycle starts at run 0 (state NULL) at the patient's creation.
`EXPECTED_PATHWAY_ROWS` is `fact_pathway_state`'s row set over it. The nhs
`fact_pathway_state` test and the lifecycle-selection phase 6 demo read it.
`widen_nhs_pathway_world` adds an equal journey load to every lifecycle, for
the journey grain's peak-memory test.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.edited_emit import execute_recounted
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

#: nhs's nine lifecycles, in the registry order the config lists them.
NHS_LIFECYCLES: tuple[str, ...] = (
    "patient_intake",
    "ed_attendance",
    "inpatient_spell",
    "outpatient_pathway",
    "diagnostic_request",
    "cancer_pathway",
    "surgical_pathway",
    "post_discharge_followup",
    "fft_survey",
)

#: (initial, other non-terminal..., terminal...) per lifecycle the world runs;
#: the six it never runs declare `waiting` and a terminal `closed`.
RUN_STATES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "patient_intake": (("routed",), ("complete",)),
    "ed_attendance": (("arrived", "triaged"), ("admitted", "discharged_home")),
    "inpatient_spell": (
        ("admitted_to_ward", "medically_fit"),
        ("inpatient_discharged",),
    ),
}

#: One hour of simulated time, in nanoseconds.
HOUR_NS = 3_600_000_000_000

#: (patient, lifecycle, hour, state, run) per lifecycle change; a run's start
#: writes its state and its run. Every lifecycle starts at run 0 (state NULL)
#: at the patient's creation, written separately (`_history`).
_CHANGES: tuple[tuple[str, str, int, str, int | None], ...] = (
    ("p1", "patient_intake", 0, "routed", 1),
    ("p1", "patient_intake", 1, "complete", None),
    ("p1", "ed_attendance", 1, "arrived", 1),
    ("p1", "ed_attendance", 2, "triaged", None),
    ("p1", "ed_attendance", 6, "admitted", None),
    ("p1", "inpatient_spell", 6, "admitted_to_ward", 1),
    ("p1", "inpatient_spell", 30, "medically_fit", None),
    ("p1", "inpatient_spell", 50, "inpatient_discharged", None),
    ("p1", "ed_attendance", 100, "arrived", 2),
    ("p1", "ed_attendance", 101, "triaged", None),
    ("p1", "ed_attendance", 103, "discharged_home", None),
    ("p2", "patient_intake", 10, "routed", 1),
    ("p2", "patient_intake", 11, "complete", None),
    ("p2", "ed_attendance", 11, "arrived", 1),
    ("p2", "ed_attendance", 13, "discharged_home", None),
)

#: Each patient's (record_index, created hour).
_PATIENTS: dict[str, tuple[int, int]] = {"p1": (0, 0), "p2": (1, 10)}

#: (patient_id, pathway_type, episode_number, state, entered hour, exited
#: hour) of every `fact_pathway_state` row, in the grain's order: the
#: lifecycle's registry position, then patient, run, entered.
EXPECTED_PATHWAY_ROWS: list[tuple[object, ...]] = [
    ("p1", "patient_intake", 1, "routed", 0, 1),
    ("p1", "patient_intake", 1, "complete", 1, None),
    ("p2", "patient_intake", 1, "routed", 10, 11),
    ("p2", "patient_intake", 1, "complete", 11, None),
    ("p1", "ed_attendance", 1, "arrived", 1, 2),
    ("p1", "ed_attendance", 1, "triaged", 2, 6),
    ("p1", "ed_attendance", 1, "admitted", 6, 100),
    ("p1", "ed_attendance", 2, "arrived", 100, 101),
    ("p1", "ed_attendance", 2, "triaged", 101, 103),
    ("p1", "ed_attendance", 2, "discharged_home", 103, None),
    ("p2", "ed_attendance", 1, "arrived", 11, 13),
    ("p2", "ed_attendance", 1, "discharged_home", 13, None),
    ("p1", "inpatient_spell", 1, "admitted_to_ward", 6, 30),
    ("p1", "inpatient_spell", 1, "medically_fit", 30, 50),
    ("p1", "inpatient_spell", 1, "inpatient_discharged", 50, None),
]


def _lifecycle_decl(name: str) -> LifecycleDecl:
    """One lifecycle: its world states, the last group terminal."""
    running, terminal = RUN_STATES.get(name, (("waiting",), ("closed",)))
    return LifecycleDecl(
        name=name,
        initial_state=running[0],
        description=f"The {name} pathway.",
        states=(
            *(StateDecl(state) for state in running),
            *(
                StateDecl(state, terminal=True, deactivates_record=False)
                for state in terminal
            ),
        ),
        roles=(),
    )


def _final(patient: str, lifecycle: str) -> tuple[str | None, int, int | None]:
    """A lifecycle's (state, run, entered) on the patient's records row; `entered`
    is when its current state was entered, not when its run started."""
    changes = [c for c in _CHANGES if c[0] == patient and c[1] == lifecycle]
    if not changes:
        return None, 0, None
    _, _, entered, state, _ = changes[-1]
    run = max(c[4] for c in changes if c[4] is not None)
    return state, run, entered * HOUR_NS


def _patient_row(patient: str) -> dict[str, object]:
    """A patient's records row at the horizon."""
    index, created = _PATIENTS[patient]
    last = max(c[2] for c in _CHANGES if c[0] == patient)
    row = structural_row(
        patient, index, created * HOUR_NS, last * HOUR_NS, "listed", None
    )
    for lifecycle in NHS_LIFECYCLES:
        state, run, entered = _final(patient, lifecycle)
        row[f"prop__state__{lifecycle}"] = state
        row[f"prop__run__{lifecycle}"] = run
        row[f"prop__entered__{lifecycle}"] = entered
    return row


def _history() -> list[dict[str, object]]:
    """Every patient's run-0 creation rows, then each lifecycle change."""
    rows = []
    for patient, (_, created) in _PATIENTS.items():
        for lifecycle in NHS_LIFECYCLES:
            at = created * HOUR_NS
            rows.append(
                history_row("patient", patient, f"state__{lifecycle}", at, None)
            )
            rows.append(history_row("patient", patient, f"run__{lifecycle}", at, "0"))
    for patient, lifecycle, hour, state, run in _CHANGES:
        at = hour * HOUR_NS
        rows.append(history_row("patient", patient, f"state__{lifecycle}", at, state))
        if run is not None:
            rows.append(
                history_row("patient", patient, f"run__{lifecycle}", at, str(run))
            )
    # One net value per (record, property, instant): a run-1 start at creation
    # replaces the run-0 row written at the same instant.
    net: dict[tuple[object, ...], dict[str, object]] = {}
    for row in rows:
        net[(row["record_id"], row["property"], row["sim_time"])] = row
    return list(net.values())


def write_nhs_pathway_world(dest: Path) -> None:
    """The nhs pathway world (see the module docstring) into `dest`."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                lifecycles=NHS_LIFECYCLES,
                element_columns={
                    name: ({"name": "elem__value", "type": "VARCHAR"},)
                    for name in ("roles__bound", "roles__output")
                },
            ),
        ),
        lifecycles=tuple(_lifecycle_decl(name) for name in NHS_LIFECYCLES),
        rows={
            "records__patient": [_patient_row(p) for p in _PATIENTS],
            "history": _history(),
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 200 * HOUR_NS,
                "replication": "",
            },
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )


def widen_nhs_pathway_world(emit_dir: Path, records: int) -> None:
    """Add `records` patients running all nine lifecycles to the nhs pathway
    world at `emit_dir`, created after its own: per lifecycle, three runs from
    the patient's creation, each its initial state then a terminal one, the six
    changes 7 ns apart — the same load per lifecycle, so a journey's cost grows
    with its lifecycle count alone.

    Args:
        emit_dir: A written nhs pathway world.
        records: The patients to add (`w0`..).
    """
    created = f"({11 * HOUR_NS} + r * 100)"
    ends = {
        lifecycle: (running[0], terminal[0])
        for lifecycle in NHS_LIFECYCLES
        for running, terminal in [
            RUN_STATES.get(lifecycle, (("waiting",), ("closed",)))
        ]
    }
    cells = ", ".join(
        f"'{last}' AS prop__state__{lifecycle}, 3 AS prop__run__{lifecycle},"
        f" {created} + 35 AS prop__entered__{lifecycle}"
        for lifecycle, (_, last) in ends.items()
    )
    execute_recounted(
        emit_dir,
        "INSERT INTO records__patient BY NAME SELECT p.* REPLACE ("
        f"'w' || r AS record_id, {created} AS created_sim_time,"
        f" {created} + 35 AS last_mutation_sim_time, 2 + r AS record_index, {cells})"
        f" FROM records__patient AS p, range({records}) AS t(r)"
        " WHERE p.record_id = 'p1'",
        *(
            "INSERT INTO history (fork_path, kind, record_id, property, sim_time,"
            f" value) SELECT 'trunk', 'patient', 'w' || r, p, {created} + k * 7,"
            f" CASE WHEN p = 'run__{lifecycle}' THEN CAST(1 + k // 2 AS VARCHAR)"
            f" WHEN k % 2 = 0 THEN '{first}' ELSE '{last}' END"
            f" FROM range({records}) AS t(r), range(6) AS u(k),"
            f" (VALUES ('state__{lifecycle}'), ('run__{lifecycle}')) AS v(p)"
            f" WHERE p = 'state__{lifecycle}' OR k % 2 = 0"
            for lifecycle, (first, last) in ends.items()
        ),
    )
