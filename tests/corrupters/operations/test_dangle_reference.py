"""Tests for the `dangle_reference` corrupter handler."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    reference_columns,
)

from fabulexa_forge.config.models import (
    Amount,
    ClusteredTemporal,
    DangleReference,
    Target,
)
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    CellAct,
    ResolutionScope,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.operations.dangle_reference import (
    DANGLING_ID_PREFIX,
    DangleReferenceCorrupter,
)
from fabulexa_forge.corrupters.state import CorruptState

from .._helpers import FixedSampleRandom, declared_sidecar, working_table

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.state import WorkingTable
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_FORK_PATH = "trunk"
_SLICE_AT = 1_000
_HANDLER = DangleReferenceCorrupter()
_HOLDERS = "membership__clinic__capacity__holders"

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        *reference_columns(
            "doctor_id", "doctor", history_tracked=True, temporal_class="tracked"
        ),
        *reference_columns(
            "untracked_doctor_id",
            "doctor",
            history_tracked=False,
            temporal_class="constant",
        ),
    ),
)

_DOCTOR = TypeDecl(
    name="doctor", role="dimension", origins=(OriginDecl("listed", "listed"),)
)

_NURSE = TypeDecl(
    name="nurse", role="dimension", origins=(OriginDecl("listed", "listed"),)
)

_CLINIC = TypeDecl(
    name="clinic",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "capacity__holders": member_columns("doctor", ("doctor", "nurse"))
    },
)

_QUEUE = EngineKindDecl(
    name="engine__queue", role="dimension", description="A wait line.", columns=()
)

_DECISIONS = "records__engine__decision"
_DECISION = EngineKindDecl(
    name="engine__decision",
    role="fact",
    description="A decision on a doctor or a nurse.",
    columns=any_kind_reference_columns(
        "subject",
        ("doctor", "nurse"),
        history_tracked=False,
        temporal_class="constant",
    ),
)


@pytest.fixture(scope="module")
def sc(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The declaration-backed sidecar: patient (a tracked and an untracked
    doctor reference), doctor, nurse, clinic (a capacity__holders collection
    naming doctors or nurses) with its queue, and decision (an any-kind
    `subject` naming a doctor or a nurse)."""
    return declared_sidecar(
        tmp_path_factory.mktemp("dangle_reference_emit"),
        types=(_PATIENT, _DOCTOR, _NURSE, _CLINIC),
        lifecycles=(),
        engine_kinds=(_QUEUE, _DECISION),
        extra=None,
        slice_at=_SLICE_AT,
    )


def _spec(sc: Sidecar, name: str) -> TableSpec:
    return next(spec for spec in sc.tables() if spec.name == name)


def _apply(
    sc: Sidecar,
    state: CorruptState,
    table: str,
    columns: list[str],
    count: int,
    seed: int = 1,
) -> AppliedOperation:
    op = DangleReference(
        kind="dangle_reference",
        target=Target(table=table, columns=columns),
        amount=Amount(count=count),
    )
    return _HANDLER.apply(state, op, "rule#0", random.Random(seed), _FORK_PATH, sc)


def _impacts(
    sc: Sidecar, state: CorruptState, applied: AppliedOperation
) -> list[tuple[str, ...]]:
    """Each draft's resolved impact, in draft order."""
    scope = ResolutionScope(
        before=applied.before,
        state=state,
        drafts=applied.drafts,
        sidecar=sc,
        fork_path=_FORK_PATH,
        slice_at=_SLICE_AT,
    )
    return [tuple(record.impact) for record in resolve_impacts(scope)]


# ---------------------------------------------------------------------------
# Membership reference: sentinel + C10
# ---------------------------------------------------------------------------


def _membership_state(sc: Sidecar, pre_existing_sentinel: bool = False) -> CorruptState:
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 5,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            }
        ],
    )
    doctor_rows: list[dict[str, object]] = [
        {"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}
    ]
    if pre_existing_sentinel:
        doctor_rows.append(
            {
                "fork_path": _FORK_PATH,
                "record_id": f"{DANGLING_ID_PREFIX}0",
                "record_index": 1,
            }
        )
    doctors = working_table(_spec(sc, "records__doctor"), doctor_rows)
    return CorruptState(
        tables={
            _HOLDERS: membership,
            "records__doctor": doctors,
            "history": working_table(_spec(sc, "history"), []),
        }
    )


def test_membership_id_dangled_declares_c10_with_sentinel(sc: Sidecar) -> None:
    state = _membership_state(sc)
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 1
    draft = outcome.drafts[0]
    assert draft.defect_class == "dangling_reference"
    assert _impacts(sc, state, outcome) == [("C10",)]
    mutated = state.tables[_HOLDERS].data
    assert mutated.column("member__doctor__id").to_pylist() == [
        f"{DANGLING_ID_PREFIX}0"
    ]
    assert mutated.column("member__doctor__kind").to_pylist() == ["doctor"]


def test_sentinel_uses_smallest_absent_suffix(sc: Sidecar) -> None:
    state = _membership_state(sc, pre_existing_sentinel=True)
    _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    mutated = state.tables[_HOLDERS].data
    assert mutated.column("member__doctor__id").to_pylist() == [
        f"{DANGLING_ID_PREFIX}1"
    ]


# ---------------------------------------------------------------------------
# Population filters
# ---------------------------------------------------------------------------


def test_null_id_row_excluded_from_population(sc: Sidecar) -> None:
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 5,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": None,
            }
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    state = CorruptState(
        tables={
            _HOLDERS: membership,
            "records__doctor": doctors,
        }
    )
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_null_partner_kind_excludes_row_from_population(sc: Sidecar) -> None:
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 5,
                "join_index": 0,
                "member__doctor__kind": None,
                "member__doctor__id": "d1",
            }
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    state = CorruptState(
        tables={
            _HOLDERS: membership,
            "records__doctor": doctors,
        }
    )
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.drafts == ()


def test_absent_target_records_table_excludes_row_all_excluded_is_noop(
    sc: Sidecar,
) -> None:
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 5,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            }
        ],
    )
    state = CorruptState(tables={_HOLDERS: membership})
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_units_selected_equals_units_affected(sc: Sidecar) -> None:
    state = _membership_state(sc)
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_selected == outcome.units_affected


# ---------------------------------------------------------------------------
# Records prop__ reference: C6 + C17 vs C17
# ---------------------------------------------------------------------------


def _patient_state_with_history(
    sc: Sidecar, history_rows: list[dict[str, object]]
) -> CorruptState:
    patients = working_table(
        _spec(sc, "records__patient"),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "record_index": 0,
                "prop__name": "Alice",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            }
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    history = working_table(_spec(sc, "history"), history_rows)
    return CorruptState(
        tables={
            "records__patient": patients,
            "records__doctor": doctors,
            "history": history,
        }
    )


def test_tracked_prop_reference_with_series_declares_c6_and_c17(sc: Sidecar) -> None:
    state = _patient_state_with_history(
        sc,
        [
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "doctor_id",
                "sim_time": 10,
                "value": "d1",
            }
        ],
    )
    outcome = _apply(sc, state, "records__patient", ["prop__doctor_id"], count=1)
    assert _impacts(sc, state, outcome) == [("C6", "C17")]


def test_untracked_prop_reference_declares_c17(sc: Sidecar) -> None:
    state = _patient_state_with_history(sc, [])
    outcome = _apply(
        sc, state, "records__patient", ["prop__untracked_doctor_id"], count=1
    )
    assert _impacts(sc, state, outcome) == [("C17",)]


# ---------------------------------------------------------------------------
# Pair-scoped reference writes: a records reference prop__ cell's
# dangle co-dangles its ref_index__ sibling to -(n + 1)
# ---------------------------------------------------------------------------


def test_records_reference_prop_cell_codangles_ref_index_sibling(sc: Sidecar) -> None:
    state = _patient_state_with_history(sc, [])
    outcome = _apply(sc, state, "records__patient", ["prop__doctor_id"], count=1)
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 1
    assert outcome.drafts[0].location.column == "prop__doctor_id"
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__doctor_id").to_pylist() == [f"{DANGLING_ID_PREFIX}0"]
    assert mutated.column("ref_index__doctor_id").to_pylist() == [-1]


def test_codangle_pair_shares_the_same_suffix_across_rows_of_the_same_kind(
    sc: Sidecar,
) -> None:
    patients = working_table(
        _spec(sc, "records__patient"),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "record_index": 0,
                "prop__name": "Alice",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "p2",
                "record_index": 1,
                "prop__name": "Bob",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": "d1",
            },
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    history = working_table(_spec(sc, "history"), [])
    state = CorruptState(
        tables={
            "records__patient": patients,
            "records__doctor": doctors,
            "history": history,
        }
    )
    outcome = _apply(sc, state, "records__patient", ["prop__doctor_id"], count=2)
    assert outcome.units_affected == 2
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__doctor_id").to_pylist() == [
        f"{DANGLING_ID_PREFIX}0",
        f"{DANGLING_ID_PREFIX}0",
    ]
    assert mutated.column("ref_index__doctor_id").to_pylist() == [-1, -1]


def test_membership_member_id_dangle_has_no_sibling_write(sc: Sidecar) -> None:
    """No `ref_index__` analog on membership reference pairs -- the write
    stays scoped to the id column, exactly as today."""
    state = _membership_state(sc)
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_affected == 1
    mutated = state.tables[_HOLDERS].data
    assert mutated.column("member__doctor__id").to_pylist() == [
        f"{DANGLING_ID_PREFIX}0"
    ]


# ---------------------------------------------------------------------------
# Mixed-kind rows dangle against different records tables
# ---------------------------------------------------------------------------


def test_mixed_kind_rows_dangle_against_different_records_tables(sc: Sidecar) -> None:
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 5,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "p2",
                "joined_sim_time": 6,
                "join_index": 0,
                "member__doctor__kind": "nurse",
                "member__doctor__id": "n1",
            },
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    nurses = working_table(
        _spec(sc, "records__nurse"),
        [{"fork_path": _FORK_PATH, "record_id": "n1", "record_index": 0}],
    )
    state = CorruptState(
        tables={
            _HOLDERS: membership,
            "records__doctor": doctors,
            "records__nurse": nurses,
        }
    )
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=2)
    assert outcome.units_selected == 2
    mutated = state.tables[_HOLDERS].data
    ids = mutated.column("member__doctor__id").to_pylist()
    assert set(ids) == {f"{DANGLING_ID_PREFIX}0"}
    kinds = mutated.column("member__doctor__kind").to_pylist()
    assert kinds == ["doctor", "nurse"]


# ---------------------------------------------------------------------------
# Any-kind records reference: one edge, its kind read per row
# ---------------------------------------------------------------------------


def _decision_row(
    record_id: str, record_index: int, subject: tuple[str | None, str, int]
) -> dict[str, object]:
    """One decision row; `subject` is its (kind, id, index) edge."""
    kind, subject_id, subject_index = subject
    return {
        "fork_path": _FORK_PATH,
        "record_id": record_id,
        "record_index": record_index,
        "prop__subject": subject_id,
        "ref_kind__subject": kind,
        "ref_index__subject": subject_index,
    }


def _records(sc: Sidecar, table: str, ids: list[str]) -> WorkingTable:
    """`table`'s working content: one row per id, record_index in list order."""
    return working_table(
        _spec(sc, table),
        [
            {"fork_path": _FORK_PATH, "record_id": record_id, "record_index": index}
            for index, record_id in enumerate(ids)
        ],
    )


def test_any_kind_and_fixed_columns_mint_n_per_target_kind(sc: Sidecar) -> None:
    """A fixed (`prop__untracked_doctor_id`) and an any-kind
    (`prop__subject`) column pointing into doctor share doctor's `n` (1, past
    its existing sentinel 0); the any-kind row naming a nurse mints nurse's
    own `n` (0). `ref_index__` carries `-(n+1)`; `ref_kind__` is unwritten."""
    patients = working_table(
        _spec(sc, "records__patient"),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "record_index": 0,
                "prop__untracked_doctor_id": "d1",
                "ref_index__untracked_doctor_id": 0,
            }
        ],
    )
    decisions = working_table(
        _spec(sc, _DECISIONS),
        [
            _decision_row("e1", 0, ("doctor", "d1", 0)),
            _decision_row("e2", 1, ("nurse", "n1", 0)),
        ],
    )
    state = CorruptState(
        tables={
            "records__patient": patients,
            _DECISIONS: decisions,
            "records__doctor": _records(
                sc, "records__doctor", ["d1", f"{DANGLING_ID_PREFIX}0"]
            ),
            "records__nurse": _records(sc, "records__nurse", ["n1"]),
        }
    )
    op = DangleReference(
        kind="dangle_reference",
        target=Target(
            tables=["records__patient", _DECISIONS],
            columns=["prop__untracked_doctor_id", "prop__subject"],
        ),
        amount=Amount(rate=1.0),
    )
    outcome = _HANDLER.apply(state, op, "rule#0", random.Random(1), _FORK_PATH, sc)
    assert outcome.units_affected == 3
    patient = state.tables["records__patient"].data
    assert patient.column("prop__untracked_doctor_id").to_pylist() == [
        f"{DANGLING_ID_PREFIX}1"
    ]
    assert patient.column("ref_index__untracked_doctor_id").to_pylist() == [-2]
    decision = state.tables[_DECISIONS].data
    assert decision.column("prop__subject").to_pylist() == [
        f"{DANGLING_ID_PREFIX}1",
        f"{DANGLING_ID_PREFIX}0",
    ]
    assert decision.column("ref_index__subject").to_pylist() == [-2, -1]
    assert decision.column("ref_kind__subject").to_pylist() == ["doctor", "nurse"]
    written = {
        act.column
        for draft in outcome.drafts
        for act in draft.acts
        if isinstance(act, CellAct)
    }
    assert written == {
        "prop__untracked_doctor_id",
        "ref_index__untracked_doctor_id",
        "prop__subject",
        "ref_index__subject",
    }


@pytest.mark.parametrize(
    "subject",
    [
        pytest.param((None, "d1", 0), id="null_kind"),
        pytest.param(("nurse", "n1", 0), id="kind_table_absent"),
    ],
)
def test_any_kind_row_with_unresolvable_kind_excluded_from_population(
    sc: Sidecar, subject: tuple[str | None, str, int]
) -> None:
    """An any-kind row whose `ref_kind__` is NULL, or names a kind whose
    records table is absent from the working state (no `records__nurse`), is
    population-filtered: nothing is dangled."""
    state = CorruptState(
        tables={
            _DECISIONS: working_table(
                _spec(sc, _DECISIONS), [_decision_row("e1", 0, subject)]
            ),
            "records__doctor": _records(sc, "records__doctor", ["d1"]),
        }
    )
    outcome = _apply(sc, state, _DECISIONS, ["prop__subject"], count=1)
    assert outcome.units_selected == 0
    assert outcome.drafts == ()
    assert state.tables[_DECISIONS].data.column("prop__subject").to_pylist() == [
        subject[1]
    ]


# ---------------------------------------------------------------------------
# Break locality, determinism
# ---------------------------------------------------------------------------


def test_only_target_table_entry_replaced(sc: Sidecar) -> None:
    state = _membership_state(sc)
    other = state.tables["records__doctor"]
    _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert state.tables["records__doctor"] is other


def test_rerun_with_same_seed_is_identical(sc: Sidecar) -> None:
    state_a = _membership_state(sc)
    state_b = _membership_state(sc)
    outcome_a = _apply(sc, state_a, _HOLDERS, ["member__doctor__id"], count=1, seed=9)
    outcome_b = _apply(sc, state_b, _HOLDERS, ["member__doctor__id"], count=1, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables[_HOLDERS].data.equals(state_b.tables[_HOLDERS].data)


# ---------------------------------------------------------------------------
# Pooled multi-table apply
# ---------------------------------------------------------------------------


def test_pooled_dangle_over_two_tables_per_table_exclusions_still_apply(
    sc: Sidecar,
) -> None:
    """Records prop-ref pool: one row eligible, one excluded (already-NULL id)."""
    patients = working_table(
        _spec(sc, "records__patient"),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "record_index": 0,
                "prop__name": "Alice",
                "prop__doctor_id": "d1",
                "prop__untracked_doctor_id": None,
            }
        ],
    )
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 5,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            }
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    state = CorruptState(
        tables={
            "records__patient": patients,
            _HOLDERS: membership,
            "records__doctor": doctors,
        }
    )
    op = DangleReference(
        kind="dangle_reference",
        target=Target(
            tables=[_HOLDERS, "records__patient"],
            columns=[
                "member__doctor__id",
                "prop__doctor_id",
                "prop__untracked_doctor_id",
            ],
        ),
        amount=Amount(rate=1.0),
    )
    outcome = _HANDLER.apply(state, op, "rule#0", random.Random(1), _FORK_PATH, sc)
    assert outcome.tables == (_HOLDERS, "records__patient")
    # prop__untracked_doctor_id is already NULL on p1 -- excluded from the
    # population; the other two eligible cells (one per table) are dangled.
    assert outcome.units_selected == 2
    assert outcome.units_affected == 2
    by_table = {d.location.table for d in outcome.drafts}
    assert by_table == {_HOLDERS, "records__patient"}


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def test_clustered_temporal_dangled_rows_within_width_of_drawn_center(
    sc: Sidecar,
) -> None:
    membership = working_table(
        _spec(sc, _HOLDERS),
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "joined_sim_time": 10,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "p2",
                "joined_sim_time": 12,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "p3",
                "joined_sim_time": 50,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            },
            {
                "fork_path": _FORK_PATH,
                "record_id": "p4",
                "joined_sim_time": 100,
                "join_index": 0,
                "member__doctor__kind": "doctor",
                "member__doctor__id": "d1",
            },
        ],
    )
    doctors = working_table(
        _spec(sc, "records__doctor"),
        [{"fork_path": _FORK_PATH, "record_id": "d1", "record_index": 0}],
    )
    state = CorruptState(
        tables={
            _HOLDERS: membership,
            "records__doctor": doctors,
        }
    )
    op = DangleReference(
        kind="dangle_reference",
        target=Target(table=_HOLDERS, columns=["member__doctor__id"]),
        amount=Amount(count=2),
        placement=ClusteredTemporal(
            kind="clustered_temporal", column="joined_sim_time", clusters=1, width=5
        ),
    )
    # Fixed center 10; amount.count == the positive-weight (within-window) unit
    # count (10, 12), so both are drawn regardless of the unit draw's own
    # random() values.
    rng = FixedSampleRandom([10], seed=4)
    outcome = _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, sc)
    assert outcome.units_selected == 2
    located = {d.location.row.keys for d in outcome.drafts}
    assert located == {
        (("fork_path", _FORK_PATH), ("record_id", "p1"), ("join_index", "0")),
        (("fork_path", _FORK_PATH), ("record_id", "p2"), ("join_index", "0")),
    }
