"""Tests for the `delete_rows` corrupter handler -- the wake.

The handler reports each removed row as one draft of one `RowRemovedAct`;
a wake's impact is asserted on the drafts resolved through
`resolve_impacts`, as the engine resolves them.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    reference_columns,
)

from fabulexa_forge.config.models import Amount, DeleteRows, EntityScoped, Target
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ResolutionScope,
    RowRemovedAct,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.operations.delete_rows import DeleteRowsCorrupter
from fabulexa_forge.corrupters.state import CorruptState

from .._helpers import (
    CallOrderRandom,
    FixedSampleRandom,
    declared_sidecar,
    working_table,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.sidecar import Sidecar

_FORK_PATH = "trunk"
_SLICE_AT = 100
_HANDLER = DeleteRowsCorrupter()

_PATIENTS = "records__patient"
_DOCTORS = "records__doctor"
_WARDS = "records__engine__service"
_CONSULTANTS = "membership__engine__service__consultants"

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__age", "BIGINT", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__birthdate", "DATE", history_tracked=True, temporal_class="tracked"
        ),
        *reference_columns(
            "doctor_id", "doctor", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_DOCTOR = TypeDecl(
    name="doctor",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_WARD = EngineKindDecl(
    name="engine__service",
    role="dimension",
    description="A ward's consultant rota",
    columns=(),
    element_columns={
        "consultants": (
            *member_columns("consultant", ("doctor", "patient")),
            {"name": "elem__slot", "type": "VARCHAR"},
        ),
    },
)

_DOCTOR_INDEX = {"d1": 0, "d2": 1}
"""Each referenced doctor's record_index."""


def _patient_row(
    record_id: str,
    index: int,
    *,
    age: object = None,
    birthdate: object = None,
    doctor_id: str | None = None,
) -> dict[str, object]:
    return {
        **structural_row(record_id, index, 0, 0, "listed", None),
        "prop__age": age,
        "prop__birthdate": birthdate,
        "prop__doctor_id": doctor_id,
        "ref_index__doctor_id": (
            None if doctor_id is None else _DOCTOR_INDEX[doctor_id]
        ),
    }


def _genesis(*patients: dict[str, object]) -> list[dict[str, object]]:
    """Each patient's genesis `history` rows: one per tracked property, at
    its created_sim_time, carrying the records cell."""
    return [
        history_row(
            "patient",
            str(row["record_id"]),
            prop,
            0,
            None if row[f"prop__{prop}"] is None else str(row[f"prop__{prop}"]),
        )
        for row in patients
        for prop in ("age", "birthdate")
    ]


def _doctor_row(record_id: str, name: str = "Dr. Smith") -> dict[str, object]:
    return {
        **structural_row(record_id, _DOCTOR_INDEX[record_id], 0, 0, "listed", None),
        "prop__name": name,
    }


def _ward_row(record_id: str, index: int) -> dict[str, object]:
    return structural_row(record_id, index, 0, 0, "engine", None)


def _consultant_row(
    record_id: str,
    joined_sim_time: int,
    consultant_kind: str,
    consultant_id: str,
) -> dict[str, object]:
    return membership_row(
        record_id,
        joined_sim_time,
        None,
        0,
        {
            "elem__slot": "morning",
            "member__consultant__kind": consultant_kind,
            "member__consultant__id": consultant_id,
        },
    )


def _state(
    sc: Sidecar,
    *,
    patients: list[dict[str, object]] | None = None,
    doctors: list[dict[str, object]] | None = None,
    history_rows: list[dict[str, object]] | None = None,
    consultant_rows: list[dict[str, object]] | None = None,
) -> CorruptState:
    """The working set; a consultant row's ward w1 is the one ward row."""
    consultant_rows = consultant_rows or []
    contents: dict[str, list[dict[str, object]]] = {
        "history": history_rows or [],
        _PATIENTS: patients or [],
        _DOCTORS: doctors or [],
        _WARDS: [_ward_row("w1", 0)] if consultant_rows else [],
        _CONSULTANTS: consultant_rows,
    }
    return CorruptState(
        tables={
            name: working_table(sc.table(name), rows) for name, rows in contents.items()
        }
    )


def _sidecar(
    dest: Path, *, pinned_ids: dict[str, dict[str, str]] | None = None
) -> Sidecar:
    return declared_sidecar(
        dest,
        types=(_DOCTOR, _PATIENT),
        lifecycles=(),
        engine_kinds=(_WARD,),
        extra=None if pinned_ids is None else {"pinned_ids": pinned_ids},
        slice_at=_SLICE_AT,
    )


def _op(
    table: str,
    amount: Amount,
    *,
    where: dict[str, str] | None = None,
    placement: EntityScoped | None = None,
) -> DeleteRows:
    return DeleteRows(
        kind="delete_rows",
        target=Target(table=table, where=where),
        amount=amount,
        placement=placement,
    )


def _apply(
    state: CorruptState, op: DeleteRows, sc: Sidecar, rng: random.Random
) -> AppliedOperation:
    return _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, sc)


def _resolved(
    state: CorruptState, applied: AppliedOperation, sc: Sidecar
) -> tuple[DefectRecord, ...]:
    """The applied operation's drafts resolved into defect records, as the
    engine resolves them."""
    return resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=sc,
            fork_path=_FORK_PATH,
            slice_at=_SLICE_AT,
        )
    )


# ---------------------------------------------------------------------------
# Multiset removal and tombstones
# ---------------------------------------------------------------------------


def test_multiset_removes_two_byte_identical_copies_as_one_set(
    tmp_path: Path,
) -> None:
    sc = _sidecar(tmp_path)
    state = _state(
        sc, patients=[_patient_row("p1", 0, age=30), _patient_row("p1", 0, age=30)]
    )
    op = _op(_PATIENTS, Amount(count=2))
    applied = _apply(state, op, sc, random.Random(1))
    assert applied.units_selected == 2
    assert applied.units_affected == 2
    assert len(applied.drafts) == 2
    assert state.tables[_PATIENTS].data.num_rows == 0


def test_tombstone_records_record_id_membership_removal_records_nothing(
    tmp_path: Path,
) -> None:
    sc = _sidecar(tmp_path)
    state = _state(sc, patients=[_patient_row("p1", 0, age=30)])
    applied = _apply(state, _op(_PATIENTS, Amount(count=1)), sc, random.Random(1))
    assert applied.units_affected == 1
    assert set(state.deleted_records) == {"patient"}
    assert set(state.deleted_records["patient"]) == {"p1"}

    state2 = _state(sc, consultant_rows=[_consultant_row("w1", 10, "doctor", "d1")])
    _apply(state2, _op(_CONSULTANTS, Amount(count=1)), sc, random.Random(1))
    assert state2.deleted_records == {}


# ---------------------------------------------------------------------------
# Wake C9
# ---------------------------------------------------------------------------


def test_wake_c9_pinned_zero_survivors_table_non_empty(tmp_path: Path) -> None:
    """Removing the only row of pinned p1 from a non-empty table leaves the
    pin unresolved, yet a removal never declares C9 (Decision 14); the gap
    it leaves at record_index 0 breaks `record-index-dense`, so the impact is
    `contract-only`."""
    sc = _sidecar(tmp_path, pinned_ids={"patient": {"alice": "p1"}})
    p2 = _patient_row("p2", 1, age=40)
    state = _state(
        sc, patients=[_patient_row("p1", 0, age=30), p2], history_rows=_genesis(p2)
    )
    op = _op(_PATIENTS, Amount(count=1), where={"record_id": "p1"})
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("contract-only",)


def test_wake_c9_vacuous_pass_when_table_emptied(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path, pinned_ids={"patient": {"alice": "p1"}})
    state = _state(sc, patients=[_patient_row("p1", 0, age=30)])
    op = _op(_PATIENTS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert state.tables[_PATIENTS].data.num_rows == 0
    assert _resolved(state, applied, sc)[0].impact == ("none",)


# ---------------------------------------------------------------------------
# Wake C6
# ---------------------------------------------------------------------------


def test_wake_c6_orphaned_series_with_round_trippable_type_declares_c6(
    tmp_path: Path,
) -> None:
    sc = _sidecar(tmp_path)
    patients = [_patient_row("p3", 0, age=30)]
    state = _state(sc, patients=patients, history_rows=_genesis(*patients))
    op = _op(_PATIENTS, Amount(count=1), where={"record_id": "p3"})
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("C6",)


def test_wake_c6_not_declared_for_post_slice_only_series(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path)
    state = _state(
        sc,
        patients=[_patient_row("p4", 0, age=40)],
        history_rows=[history_row("patient", "p4", "age", 150, "40")],
    )
    op = _op(_PATIENTS, Amount(count=1), where={"record_id": "p4"})
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("none",)


def test_wake_c6_history_absent_from_working_set_cannot_declare(
    tmp_path: Path,
) -> None:
    """An engine-invariant edge: a working set carrying no `history` table at
    all (never true for a contract-conformant emit, whose sidecar always
    declares one). The handler reads no series, so the removal reports its
    one draft rather than erroring; resolving it reads no series, so neither
    C6 nor a series contract rule declares and it resolves to `none`."""
    sc = _sidecar(tmp_path)
    p9 = _patient_row("p9", 0)
    state = CorruptState(tables={_PATIENTS: working_table(sc.table(_PATIENTS), [p9])})
    op = _op(_PATIENTS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert applied.drafts[0].acts == (RowRemovedAct(table=_PATIENTS, row=p9),)
    assert [r.impact for r in _resolved(state, applied, sc)] == [("none",)]


def test_wake_c6_not_declared_for_non_round_trippable_type(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path)
    patients = [_patient_row("p5", 0, birthdate="1990-01-01")]
    state = _state(
        sc,
        patients=patients,
        history_rows=[
            history_row("patient", "p5", "birthdate", 0, "1990-01-01"),
        ],
    )
    op = _op(_PATIENTS, Amount(count=1), where={"record_id": "p5"})
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("none",)


# ---------------------------------------------------------------------------
# Wake C10
# ---------------------------------------------------------------------------


def test_wake_c10_surviving_membership_reference_declares_c10(
    tmp_path: Path,
) -> None:
    sc = _sidecar(tmp_path)
    state = _state(
        sc,
        doctors=[_doctor_row("d1")],
        consultant_rows=[_consultant_row("w1", 10, "doctor", "d1")],
    )
    op = _op(_DOCTORS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("C10",)


# ---------------------------------------------------------------------------
# Wake union: one deletion tripping several codes at once
# ---------------------------------------------------------------------------


def test_wake_union_pinned_and_orphaned_series_declares_c6_and_c9(
    tmp_path: Path,
) -> None:
    """One deletion that is both pinned and orphans a round-trip-failing
    series declares C6 only: a removal never declares C9 (Decision 14)."""
    sc = _sidecar(tmp_path, pinned_ids={"patient": {"alice": "p1"}})
    patients = [_patient_row("p1", 0, age=30), _patient_row("p2", 1, age=40)]
    state = _state(sc, patients=patients, history_rows=_genesis(*patients))
    op = _op(_PATIENTS, Amount(count=1), where={"record_id": "p1"})
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("C6",)


def test_wake_union_all_three_codes_sorted_tuple(tmp_path: Path) -> None:
    """A deletion that is pinned, orphans a series, AND leaves a surviving
    membership reference declares C6 and C10 as one tuple sorted by check
    number ('C6' < 'C10'); the pin declares nothing on a removal
    (Decision 14)."""
    sc = _sidecar(tmp_path, pinned_ids={"patient": {"alice": "p1"}})
    patients = [_patient_row("p1", 0, age=30), _patient_row("p2", 1, age=40)]
    state = _state(
        sc,
        patients=patients,
        history_rows=_genesis(*patients),
        consultant_rows=[_consultant_row("w1", 10, "patient", "p1")],
    )
    op = _op(_PATIENTS, Amount(count=1), where={"record_id": "p1"})
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("C6", "C10")


# ---------------------------------------------------------------------------
# Records-prop dangles and membership-row deletion
# ---------------------------------------------------------------------------


def test_dangling_records_prop_reference_contributes_nothing(tmp_path: Path) -> None:
    """The handler leaves the referencing cell as it is; the dangle it
    leaves is C17's (a records reference naming no records row)."""
    sc = _sidecar(tmp_path)
    patients = [_patient_row("p6", 0, doctor_id="d1")]
    state = _state(
        sc,
        patients=patients,
        doctors=[_doctor_row("d1")],
        history_rows=_genesis(*patients),
    )
    op = _op(_DOCTORS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("C17",)
    # the dangle is silent: the patient's referencing cell is untouched
    assert state.tables[_PATIENTS].data.column("prop__doctor_id").to_pylist() == ["d1"]


def test_membership_row_deletion_always_declares_none(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path)
    state = _state(sc, consultant_rows=[_consultant_row("w1", 10, "doctor", "d1")])
    op = _op(_CONSULTANTS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert applied.drafts[0].defect_class == "deleted_row"
    assert _resolved(state, applied, sc)[0].impact == ("none",)


# ---------------------------------------------------------------------------
# Healing: deleting one of two copies of a pinned row
# ---------------------------------------------------------------------------


def test_deleting_one_of_two_copies_of_pinned_row_declares_no_code(
    tmp_path: Path,
) -> None:
    sc = _sidecar(tmp_path, pinned_ids={"patient": {"alice": "p7"}})
    patients = [_patient_row("p7", 0, age=1), _patient_row("p7", 0, age=1)]
    state = _state(sc, patients=patients, history_rows=_genesis(patients[0]))
    op = _op(_PATIENTS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert _resolved(state, applied, sc)[0].impact == ("none",)
    assert state.tables[_PATIENTS].data.num_rows == 1


# ---------------------------------------------------------------------------
# Defect class, source-coordinate locator, strict 1:1
# ---------------------------------------------------------------------------


def test_defect_class_and_source_coordinate_locator(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path)
    state = _state(sc, patients=[_patient_row("p1", 0, age=30)])
    op = _op(_PATIENTS, Amount(count=1))
    applied = _apply(state, op, sc, random.Random(1))
    assert applied.units_selected == applied.units_affected == len(applied.drafts)
    draft = applied.drafts[0]
    assert draft.defect_class == "deleted_row"
    assert draft.acts == (
        RowRemovedAct(table=_PATIENTS, row=_patient_row("p1", 0, age=30)),
    )
    assert draft.location.table == _PATIENTS
    assert draft.location.row.keys == (
        ("fork_path", "trunk"),
        ("record_id", "p1"),
    )


# ---------------------------------------------------------------------------
# RNG order and determinism
# ---------------------------------------------------------------------------


def test_rng_order_uniform_draw_only_no_mode_draws(tmp_path: Path) -> None:
    """The unit draw is the sole RNG consumer: one `.sample()` call, whose
    own internal population walk (`.random()`, via `CallOrderRandom`
    overriding `random()` but not `getrandbits()`) is the only further
    consumption -- no mode-draw call follows it."""
    sc = _sidecar(tmp_path)
    state = _state(sc, patients=[_patient_row("p1", 0, age=30)])
    rng = CallOrderRandom(seed=1)
    _apply(state, _op(_PATIENTS, Amount(count=1)), sc, rng)
    assert rng.calls[0] == "sample"
    assert rng.calls[1:] == ["random"] * (len(rng.calls) - 1)


def test_rng_order_weighted_draw_placement_setup_then_unit_draw(
    tmp_path: Path,
) -> None:
    sc = _sidecar(tmp_path)
    state = _state(
        sc,
        patients=[
            _patient_row("p1", 0, age=10),
            _patient_row("p2", 1, age=20),
        ],
    )
    rng = CallOrderRandom(seed=1)
    op = _op(
        _PATIENTS,
        Amount(count=1),
        placement=EntityScoped(kind="entity_scoped", entities=Amount(count=1)),
    )
    _apply(state, op, sc, rng)
    assert rng.calls[0] == "sample"
    assert "sample" not in rng.calls[1:]


def test_rerun_with_same_seed_is_identical(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path, pinned_ids={"patient": {"alice": "p1"}})
    patients = [_patient_row("p1", 0, age=30)]
    state_a = _state(sc, patients=patients, history_rows=_genesis(*patients))
    state_b = _state(sc, patients=patients, history_rows=_genesis(*patients))
    op = _op(_PATIENTS, Amount(count=1))
    applied_a = _apply(state_a, op, sc, random.Random(9))
    applied_b = _apply(state_b, op, sc, random.Random(9))
    assert applied_a.drafts == applied_b.drafts
    assert _resolved(state_a, applied_a, sc) == _resolved(state_b, applied_b, sc)
    assert state_a.tables[_PATIENTS].data.equals(state_b.tables[_PATIENTS].data)


# ---------------------------------------------------------------------------
# where narrowing and placement weighting compose
# ---------------------------------------------------------------------------


def test_where_narrowing_and_placement_weighting_compose(tmp_path: Path) -> None:
    sc = _sidecar(tmp_path)
    state = _state(
        sc,
        patients=[
            _patient_row("p1", 0, doctor_id="d1"),
            _patient_row("p2", 1, doctor_id="d1"),
            _patient_row("p3", 2, doctor_id="d2"),
            _patient_row("p4", 3, doctor_id="d1"),
        ],
    )
    op = _op(
        _PATIENTS,
        Amount(count=2),
        where={"prop__doctor_id": "d1"},
        placement=EntityScoped(kind="entity_scoped", entities=Amount(count=2)),
    )
    rng = FixedSampleRandom(["p2", "p4"], seed=1)
    applied = _apply(state, op, sc, rng)
    assert applied.units_selected == 2
    remaining = set(state.tables[_PATIENTS].data.column("record_id").to_pylist())
    assert remaining == {"p1", "p3"}
