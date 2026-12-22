"""Shared fixture builder for recipe integration tests: the pathway world.

Builds a tiny deterministic emit (run.duckdb + base.json) into a caller-supplied
directory, through `_support.sidecar_builder.write_emit` only. All values are
fixed; no randomness, no clock calls. Every type is a listed-origin dimension:
no unit capacity, no engine kind, no pins.

The world is patients moving through an emergency department and onto wards,
told by two lifecycles, a tracked reference and a tracked JSON property: what the
bed world, whose story is told by collections, does not carry.

  - records__ward      : w001 "Cardiology", w002 "Surgery", both created at 0.
  - records__patient   : constant ``prop__name`` + ``prop__ward``, a tracked
                         reference to ward (NULL while on no ward, emptied when
                         a stay ends: ``may_be_emptied``) + the
                         lifecycles ``ed_visit`` and ``inpatient_stay``, in that
                         order. ``roles__bound`` and ``roles__output`` are empty.
  - records__triage    : t001, the assessment of p001: constant ``prop__patient``, a
                         reference to patient + a tracked ``prop__assessment``,
                         JSON text with the keys acuity, temperature, staff_note
  - ed_visit           : waiting (initial), in_treatment, admitted (terminal),
                         sent_home (terminal)
  - inpatient_stay     : on_ward (initial), went_home (terminal)
                         No terminal state deactivates the record.
  - history            : 35 rows, the two series tables below. A lifecycle not
                         yet started is state NULL, run 0; every series opens at
                         its record's creation.
  - runtime            : timezone=UTC, start_datetime=2024-01-01T00:00:00+00:00

  instant       p001 Alice             p002 Bob           p003 Cara
  day 1, 00:00  arrives, waiting                          arrives, waiting
  day 1, 06:00  in_treatment
  day 1, 12:00  admitted;              arrives, waiting   in_treatment
                on_ward, ward w001
  day 1, 18:00                         in_treatment       admitted;
                                                          on_ward, ward w001
  day 2, 00:00                         sent_home
  day 2, 12:00  ward w002
  day 2, 18:00                                            went_home, ward NULL
  day 3, 00:00                         waiting, run 2

  instant       t001, the triage of p001
  day 1, 00:00  acuity 3, temperature 38.2468, staff_note "anxious"
  day 1, 02:00  staff_note "calmer", nothing else
  day 1, 04:00  acuity 2, temperature 39.0512

The calendar is the bed world's: day 1 is 2024-01-02 and the trunk is sliced at
3*DAY, so the same day-windows cover both worlds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)

from ._recipe_fixture import DAY, HOUR

if TYPE_CHECKING:
    from pathlib import Path

_LISTED = OriginDecl("listed", "listed")

_ED_VISIT = LifecycleDecl(
    "ed_visit",
    "waiting",
    (
        StateDecl("waiting", description="Booked in, not yet seen"),
        StateDecl("in_treatment", description="With a clinician"),
        StateDecl(
            "admitted",
            terminal=True,
            deactivates_record=False,
            description="Sent to a ward",
        ),
        StateDecl(
            "sent_home",
            terminal=True,
            deactivates_record=False,
            description="Left without a bed",
        ),
    ),
    roles=(),
    description="One emergency department attendance",
)

_INPATIENT_STAY = LifecycleDecl(
    "inpatient_stay",
    "on_ward",
    (
        StateDecl("on_ward", description="In a ward bed"),
        StateDecl(
            "went_home",
            terminal=True,
            deactivates_record=False,
            description="Discharged from the ward",
        ),
    ),
    roles=(),
    description="One stay on the wards",
)

_LIFECYCLES = (_ED_VISIT, _INPATIENT_STAY)

_WARDS = {"w001": "Cardiology", "w002": "Surgery"}
_WARD_INDEX = {ward_id: index for index, ward_id in enumerate(_WARDS)}

_TRIAGE_ID = "t001"
_TRIAGE_PATIENT = "p001"
_ASSESSMENTS = (
    (DAY, '{"acuity":3,"temperature":38.2468,"staff_note":"anxious"}'),
    (DAY + 2 * HOUR, '{"acuity":3,"temperature":38.2468,"staff_note":"calmer"}'),
    (DAY + 4 * HOUR, '{"acuity":2,"temperature":39.0512,"staff_note":"calmer"}'),
)
"""The triage's assessment series. The second write changes only `staff_note`."""


class _Patient(NamedTuple):
    """One patient: its name and every tracked property's (instant, value) series.

    Each series opens at the patient's creation.
    """

    name: str
    states: dict[str, tuple[tuple[int, str | None], ...]]
    runs: dict[str, tuple[tuple[int, int], ...]]
    wards: tuple[tuple[int, str | None], ...]


_PATIENTS = {
    "p001": _Patient(
        name="Alice",
        states={
            "ed_visit": (
                (DAY, "waiting"),
                (DAY + 6 * HOUR, "in_treatment"),
                (DAY + 12 * HOUR, "admitted"),
            ),
            "inpatient_stay": ((DAY, None), (DAY + 12 * HOUR, "on_ward")),
        },
        runs={
            "ed_visit": ((DAY, 1),),
            "inpatient_stay": ((DAY, 0), (DAY + 12 * HOUR, 1)),
        },
        wards=(
            (DAY, None),
            (DAY + 12 * HOUR, "w001"),
            (2 * DAY + 12 * HOUR, "w002"),
        ),
    ),
    "p002": _Patient(
        name="Bob",
        states={
            "ed_visit": (
                (DAY + 12 * HOUR, "waiting"),
                (DAY + 18 * HOUR, "in_treatment"),
                (2 * DAY, "sent_home"),
                (3 * DAY, "waiting"),
            ),
            "inpatient_stay": ((DAY + 12 * HOUR, None),),
        },
        runs={
            "ed_visit": ((DAY + 12 * HOUR, 1), (3 * DAY, 2)),
            "inpatient_stay": ((DAY + 12 * HOUR, 0),),
        },
        wards=((DAY + 12 * HOUR, None),),
    ),
    "p003": _Patient(
        name="Cara",
        states={
            "ed_visit": (
                (DAY, "waiting"),
                (DAY + 12 * HOUR, "in_treatment"),
                (DAY + 18 * HOUR, "admitted"),
            ),
            "inpatient_stay": (
                (DAY, None),
                (DAY + 18 * HOUR, "on_ward"),
                (2 * DAY + 18 * HOUR, "went_home"),
            ),
        },
        runs={
            "ed_visit": ((DAY, 1),),
            "inpatient_stay": ((DAY, 0), (DAY + 18 * HOUR, 1)),
        },
        wards=(
            (DAY, None),
            (DAY + 18 * HOUR, "w001"),
            (2 * DAY + 18 * HOUR, None),
        ),
    ),
}

_PATIENT_INDEX = {
    patient_id: index
    for index, patient_id in enumerate(
        sorted(_PATIENTS, key=lambda patient_id: _PATIENTS[patient_id].wards[0][0])
    )
}
"""Each patient's `record_index`: its place in creation order."""


def _types() -> tuple[TypeDecl, ...]:
    """The declared types: patient, triage, ward."""
    name = prop_column(
        "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
    )
    return (
        TypeDecl(
            name="patient",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                name,
                *reference_columns(
                    "ward",
                    "ward",
                    history_tracked=True,
                    temporal_class="tracked",
                    may_be_emptied=True,
                ),
            ),
            lifecycles=tuple(lifecycle.name for lifecycle in _LIFECYCLES),
            element_columns={
                "roles__bound": role_elements(),
                "roles__output": role_elements(),
            },
        ),
        TypeDecl(
            name="triage",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                *reference_columns(
                    "patient",
                    "patient",
                    history_tracked=False,
                    temporal_class="constant",
                ),
                prop_column(
                    "prop__assessment",
                    "VARCHAR",
                    history_tracked=True,
                    temporal_class="tracked",
                    extra_data=True,
                ),
            ),
        ),
        TypeDecl(name="ward", role="dimension", origins=(_LISTED,), properties=(name,)),
    )


def _patient_history(record_id: str, patient: _Patient) -> list[dict[str, object]]:
    """One patient's history rows, its series rendered as the tape's text."""
    return [
        *(
            history_row("patient", record_id, f"state__{lifecycle}", instant, state)
            for lifecycle, series in patient.states.items()
            for instant, state in series
        ),
        *(
            history_row("patient", record_id, f"run__{lifecycle}", instant, str(run))
            for lifecycle, series in patient.runs.items()
            for instant, run in series
        ),
        *(
            history_row("patient", record_id, "ward", instant, ward)
            for instant, ward in patient.wards
        ),
    ]


def _patient_record(
    record_id: str, record_index: int, patient: _Patient
) -> dict[str, object]:
    """One patient's records row: every tracked column at its series' last value."""
    created = patient.wards[0][0]
    last_mutation = max(
        series[-1][0] for series in (*patient.states.values(), patient.wards)
    )
    row = structural_row(
        record_id, record_index, created, last_mutation, "listed", None
    )
    for lifecycle, series in patient.states.items():
        entered, state = series[-1]
        row[f"prop__state__{lifecycle}"] = state
        row[f"prop__run__{lifecycle}"] = patient.runs[lifecycle][-1][1]
        row[f"prop__entered__{lifecycle}"] = None if state is None else entered
    ward = patient.wards[-1][1]
    row["prop__name"] = patient.name
    row["prop__ward"] = ward
    row["ref_index__ward"] = None if ward is None else _WARD_INDEX[ward]
    return row


def _triage_record() -> dict[str, object]:
    """The one triage's records row: its assessment at the series' last value."""
    created = _ASSESSMENTS[0][0]
    last_mutation, assessment = _ASSESSMENTS[-1]
    return {
        **structural_row(_TRIAGE_ID, 0, created, last_mutation, "listed", None),
        "prop__patient": _TRIAGE_PATIENT,
        "ref_index__patient": _PATIENT_INDEX[_TRIAGE_PATIENT],
        "prop__assessment": assessment,
    }


def build_pathway_emit(dest: Path) -> None:
    """Build the pathway world into dest: patients moving through an emergency
    department and onto wards.

    Deterministic: every value is fixed, no randomness, no clock. Passes every
    conformance check with nothing skipped.

    Args:
        dest: Directory to write run.duckdb and base.json into (created if absent).
    """
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(
        dest,
        types=_types(),
        lifecycles=_LIFECYCLES,
        rows={
            "records__patient": [
                _patient_record(record_id, _PATIENT_INDEX[record_id], patient)
                for record_id, patient in _PATIENTS.items()
            ],
            "records__triage": [_triage_record()],
            "records__ward": [
                {
                    **structural_row(ward_id, index, 0, 0, "listed", None),
                    "prop__name": _WARDS[ward_id],
                }
                for ward_id, index in _WARD_INDEX.items()
            ],
            "history": [
                *(
                    row
                    for record_id, patient in _PATIENTS.items()
                    for row in _patient_history(record_id, patient)
                ),
                *(
                    history_row("triage", _TRIAGE_ID, "assessment", instant, value)
                    for instant, value in _ASSESSMENTS
                ),
            ],
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 3 * DAY,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
        },
    )
