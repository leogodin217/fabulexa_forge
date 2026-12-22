"""The predicate fixture emit: one declaration of every column
selection-spine.md § The value check gives a declared domain, plus a
corrupted copy holding a value outside one.

Shared by the predicate value-check, every-mode and events-gate tests
(`tests/exporters/test_predicate_checks.py`, `test_predicate_modes.py`,
`source/test_events_gate_forms.py`); written through `write_emit`.

- `patient` (dimension, origins `listed` / `referred`): p1..p5.
  - `prop__ward` (constant VARCHAR, `enum_domains` north / south / east):
    `WARDS`; p3's is NULL and no row holds `east`.
  - `prop__score` (constant BIGINT, `min` 0 / `max` 10).
  - `prop__band` (tracked VARCHAR, `enum_domains` low / high): every row's
    one history row at creation.
  - `prop__code` (constant VARCHAR, `enum_domains` `CODES`: 45 values, more
    than a refusal lists).
- `bed` (dimension, lifecycle `stay`; no row): its roles collections'
  `elem__lifecycle` is bound to `stay`; `stay` declares the role `carer` (a
  patient, `roles__bound`) and `porter` (a patient, `roles__output`).
- `engine__occurrence` (fact engine kind; no row): the any-kind reference
  `subject` over bed / patient, and the collection `attendees` whose field
  `who` references patient.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.corrupt_runs import mutate_cell, run_corrupt
from _support.emit_rows import (
    history_row,
    member_columns,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    enum_options,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

PATIENT = "patient"
BED = "bed"
OCCURRENCE = "engine__occurrence"
PATIENTS_TABLE = "records__patient"
OCCURRENCES_TABLE = "records__engine__occurrence"
ATTENDEES_TABLE = "membership__engine__occurrence__attendees"
ROLES_BOUND_TABLE = "membership__bed__roles__bound"
ROLES_OUTPUT_TABLE = "membership__bed__roles__output"

WARDS: dict[str, str | None] = {
    "p1": "north",
    "p2": "south",
    "p3": None,
    "p4": "north",
    "p5": "south",
}
"""Each patient's ward; the corrupted copy rewrites p2's to `DEFECT_WARD`."""

WARD_VALUES = ("north", "south", "east")
"""`prop__ward`'s declared values, declared order; no row holds `east`."""

DEFECT_WARD = "zzz"
"""The out-of-domain ward the corrupted copy writes into p2."""

CODES = tuple(f"code_{n:02d}" for n in range(45))
"""`prop__code`'s declared values, declared order."""

_BANDS = {"p1": "low", "p2": "high", "p3": "low", "p4": "high", "p5": "low"}


def _constant(
    name: str, sql_type: str, bounds: tuple[float, float] | None = None
) -> dict[str, object]:
    """One constant, untracked `prop__` column; `bounds` its `min` / `max`."""
    minimum, maximum = (None, None) if bounds is None else bounds
    return prop_column(
        name,
        sql_type,
        history_tracked=False,
        temporal_class="constant",
        min=minimum,
        max=maximum,
    )


_PATIENT_DECL = TypeDecl(
    name=PATIENT,
    role="dimension",
    origins=(OriginDecl("listed", "listed"), OriginDecl("referred", "listed")),
    properties=(
        _constant("prop__ward", "VARCHAR"),
        _constant("prop__score", "BIGINT", (0, 10)),
        prop_column(
            "prop__band", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        _constant("prop__code", "VARCHAR"),
    ),
)

_BED_DECL = TypeDecl(
    name=BED,
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    lifecycles=("stay",),
    element_columns={
        "roles__bound": role_elements(),
        "roles__output": role_elements(),
    },
)

_STAY = LifecycleDecl(
    name="stay",
    initial_state="waiting",
    states=(
        StateDecl("waiting"),
        StateDecl("discharged", terminal=True, deactivates_record=True),
    ),
    roles=(
        RoleDecl("carer", PATIENT, "roles__bound"),
        RoleDecl("porter", PATIENT, "roles__output"),
    ),
)

_OCCURRENCE_DECL = EngineKindDecl(
    name=OCCURRENCE,
    role="fact",
    description="An occurrence naming a patient or a bed",
    columns=any_kind_reference_columns(
        "subject", (BED, PATIENT), history_tracked=False, temporal_class="constant"
    ),
    element_columns={"attendees": member_columns("who", (PATIENT,))},
)


def _patient_row(record_id: str, record_index: int) -> dict[str, object]:
    """One patient, created and last mutated at 0."""
    return {
        **structural_row(record_id, record_index, 0, 0, "listed", None),
        "prop__ward": WARDS[record_id],
        "prop__score": record_index,
        "prop__band": _BANDS[record_id],
        "prop__code": CODES[record_index],
    }


def write_predicate_emit(dest: Path) -> Path:
    """Write the clean fixture emit into `dest` (an existing directory).

    Returns:
        `dest`.
    """
    write_emit(
        dest,
        types=(_PATIENT_DECL, _BED_DECL),
        lifecycles=(_STAY,),
        engine_kinds=(_OCCURRENCE_DECL,),
        rows={
            PATIENTS_TABLE: [
                _patient_row(record_id, index) for index, record_id in enumerate(WARDS)
            ],
            "history": [
                history_row(PATIENT, record_id, "band", 0, band)
                for record_id, band in _BANDS.items()
            ],
        },
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "enum_domains": {
                PATIENT: {
                    "ward": enum_options(*WARD_VALUES),
                    "band": enum_options("low", "high"),
                    "code": enum_options(*CODES),
                }
            },
        },
    )
    return dest


def write_corrupted_copy(clean: Path, out: Path) -> Path:
    """Corrupt the clean emit into `out` (must not exist): p2's ward becomes
    `DEFECT_WARD`, a value outside the declared domain.

    Returns:
        `out`.
    """
    return run_corrupt(
        clean,
        [
            mutate_cell(
                PATIENTS_TABLE,
                "p2",
                "prop__ward",
                {"kind": "sentinel", "value": DEFECT_WARD},
            )
        ],
        out,
        1,
    )
