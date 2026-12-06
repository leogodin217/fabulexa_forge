"""Tests for the `null_cells` corrupter handler."""

from __future__ import annotations

import random
from dataclasses import replace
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
    Correlated,
    EntityScoped,
    NullCells,
    Target,
)
from fabulexa_forge.corrupters.impact.drafts import CellAct, ResolutionScope
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.operations.null_cells import NullCellsCorrupter
from fabulexa_forge.corrupters.state import CorruptState

from .._helpers import CallOrderRandom, declared_sidecar, working_table

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.corrupters.impact.drafts import AppliedOperation
    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_FORK_PATH = "trunk"
_HANDLER = NullCellsCorrupter()
_HOLDERS = "membership__clinic__capacity__holders"

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__nickname", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__birthdate", "DATE", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__notes", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
        *reference_columns(
            "doctor_id", "doctor", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_CLINIC = TypeDecl(
    name="clinic",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={"capacity__holders": member_columns("doctor", ("doctor",))},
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

_QUEUE = EngineKindDecl(
    name="engine__queue", role="dimension", description="A wait line.", columns=()
)

_DECISION = EngineKindDecl(
    name="engine__decision",
    role="fact",
    description="A decision on a patient or a doctor.",
    columns=any_kind_reference_columns(
        "subject",
        ("patient", "doctor"),
        history_tracked=False,
        temporal_class="constant",
    ),
)


@pytest.fixture(scope="module")
def sc(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The declaration-backed sidecar: patient (with a doctor reference),
    doctor, clinic (a capacity__holders collection naming doctors), the
    clinic's queue, and decision (an any-kind `subject` naming a patient or a
    doctor)."""
    return declared_sidecar(
        tmp_path_factory.mktemp("null_cells_emit"),
        types=(_PATIENT, _DOCTOR, _CLINIC),
        lifecycles=(),
        engine_kinds=(_QUEUE, _DECISION),
        extra=None,
        slice_at=0,
    )


def _spec(sc: Sidecar, name: str) -> TableSpec:
    return next(spec for spec in sc.tables() if spec.name == name)


def _record_row(record_id: str, **overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "fork_path": _FORK_PATH,
        "record_id": record_id,
        "created_sim_time": 0,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": 0,
        "record_index": 0,
        "origin": "listed",
        "origin_number": 0,
    }
    row.update(overrides)
    return row


def _patient_row(**overrides: object) -> dict[str, object]:
    row = _record_row(
        "p1",
        prop__name="Alice",
        prop__nickname="Al",
        prop__birthdate="1990-01-01",
        prop__notes="hello",
        prop__doctor_id="d1",
        ref_index__doctor_id=0,
    )
    row.update(overrides)
    return row


def _genesis_history(**omit: bool) -> list[dict[str, object]]:
    """p1's genesis history rows, one per tracked property of `_patient_row`
    except those named in `omit`."""
    values = {"name": "Alice", "nickname": "Al", "birthdate": "1990-01-01"}
    return [
        {
            "fork_path": _FORK_PATH,
            "kind": "patient",
            "record_id": "p1",
            "property": prop,
            "sim_time": 0,
            "value": value,
        }
        for prop, value in values.items()
        if not omit.get(prop)
    ]


def _state(
    sc: Sidecar,
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    specs: Mapping[str, TableSpec] | None = None,
) -> CorruptState:
    """A working set over every declared table: `rows` where given (each table
    typed by `specs` where given, else by its sidecar spec), the doctor d1
    every patient references, and every other table empty."""
    contents = {"records__doctor": [_record_row("d1", prop__name="Bob")], **rows}
    specs = specs or {}
    return CorruptState(
        tables={
            spec.name: working_table(
                specs.get(spec.name, spec), contents.get(spec.name, [])
            )
            for spec in sc.tables()
        }
    )


def _state_with_series(sc: Sidecar) -> CorruptState:
    return _state(
        sc, {"history": _genesis_history(), "records__patient": [_patient_row()]}
    )


def _resolve(
    sc: Sidecar, state: CorruptState, applied: AppliedOperation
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
            slice_at=sc.branches()[0].slice_at,
        )
    )


def _apply(
    sc: Sidecar,
    state: CorruptState,
    table: str,
    columns: list[str],
    count: int,
    seed: int = 1,
) -> AppliedOperation:
    op = NullCells(
        kind="null_cells",
        target=Target(table=table, columns=columns),
        amount=Amount(count=count),
    )
    return _HANDLER.apply(state, op, "rule#0", random.Random(seed), _FORK_PATH, sc)


def _apply_target(
    state: CorruptState, target: Target, amount: Amount, sc: Sidecar, seed: int = 1
) -> AppliedOperation:
    op = NullCells(kind="null_cells", target=target, amount=amount)
    return _HANDLER.apply(state, op, "rule#0", random.Random(seed), _FORK_PATH, sc)


def _impacts(
    sc: Sidecar, state: CorruptState, applied: AppliedOperation
) -> list[tuple[str, ...]]:
    return [tuple(record.impact) for record in _resolve(sc, state, applied)]


def _only_cell_act(applied: AppliedOperation) -> CellAct:
    (draft,) = applied.drafts
    (act,) = draft.acts
    assert isinstance(act, CellAct)
    return act


# ---------------------------------------------------------------------------
# C6: tracked, round-trippable, has a series
# ---------------------------------------------------------------------------


def test_tracked_round_trippable_with_series_nulls_and_declares_c6(
    sc: Sidecar,
) -> None:
    state = _state_with_series(sc)
    outcome = _apply(sc, state, "records__patient", ["prop__name"], count=1)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 1
    draft = outcome.drafts[0]
    assert draft.defect_class == "missing_value"
    act = _only_cell_act(outcome)
    assert (act.table, act.column, act.before, act.after) == (
        "records__patient",
        "prop__name",
        "Alice",
        None,
    )
    assert _impacts(sc, state, outcome) == [("C6",)]
    assert draft.location.kind == "cell"
    assert draft.location.column == "prop__name"
    assert draft.location.row.category == "records"
    assert draft.location.row.keys == (("fork_path", "trunk"), ("record_id", "p1"))
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__name").to_pylist() == [None]


def test_tracked_type_with_incidental_whitespace_still_declares_c6(
    sc: Sidecar,
) -> None:
    """The round-trippable gate strips the type literal — an earlier
    `schema_drift` retype stores the author's raw string (e.g. 'VARCHAR ')
    verbatim on the working spec — matching the real `_check_c6`."""
    declared = _spec(sc, "records__patient")
    padded_spec = replace(
        declared,
        columns=tuple(
            replace(col, type="VARCHAR ") if col.name == "prop__name" else col
            for col in declared.columns
        ),
    )
    state = _state(
        sc,
        {"history": _genesis_history(), "records__patient": [_patient_row()]},
        {"records__patient": padded_spec},
    )
    outcome = _apply(sc, state, "records__patient", ["prop__name"], count=1)
    assert _only_cell_act(outcome).column == "prop__name"
    assert _impacts(sc, state, outcome) == [("C6",)]


def test_tracked_column_with_no_series_declares_c11(sc: Sidecar) -> None:
    """With no series to round-trip, the nulled cell declares no C6; the act
    reaches instead the tracked pair with no history (C11). The record's
    missing genesis row fails C13 before and after alike, and C13 reads no
    `prop__` cell, so the null declares no C13."""
    state = _state(
        sc,
        {
            "history": _genesis_history(nickname=True),
            "records__patient": [_patient_row()],
        },
    )
    outcome = _apply(sc, state, "records__patient", ["prop__nickname"], count=1)
    assert _only_cell_act(outcome).column == "prop__nickname"
    assert _impacts(sc, state, outcome) == [("C11",)]


def test_tracked_non_round_trippable_type_declares_none(
    sc: Sidecar,
) -> None:
    state = _state_with_series(sc)
    outcome = _apply(sc, state, "records__patient", ["prop__birthdate"], count=1)
    assert _only_cell_act(outcome).column == "prop__birthdate"
    assert _impacts(sc, state, outcome) == [("none",)]


def test_untracked_prop_column_declares_none(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    outcome = _apply(sc, state, "records__patient", ["prop__notes"], count=1)
    assert _only_cell_act(outcome).column == "prop__notes"
    assert _impacts(sc, state, outcome) == [("none",)]


# ---------------------------------------------------------------------------
# C7: membership ref pair and deactivated_at
# ---------------------------------------------------------------------------


def _holder_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "joined_sim_time": 0,
        "left_sim_time": None,
        "join_index": 0,
        "member__doctor__kind": "doctor",
        "member__doctor__id": "d1",
    }
    row.update(overrides)
    return row


def _state_with_membership(sc: Sidecar) -> CorruptState:
    return _state(sc, {"records__patient": [_patient_row()], _HOLDERS: [_holder_row()]})


def test_member_kind_null_with_populated_partner_declares_c7(sc: Sidecar) -> None:
    state = _state_with_membership(sc)
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__kind"], count=1)
    assert _only_cell_act(outcome).column == "member__doctor__kind"
    assert _impacts(sc, state, outcome) == [("C7",)]
    mutated = state.tables[_HOLDERS].data
    assert mutated.column("member__doctor__kind").to_pylist() == [None]
    assert mutated.column("member__doctor__id").to_pylist() == ["d1"]


def test_member_pair_both_nulled_same_operation_heals_to_none(
    sc: Sidecar,
) -> None:
    state = _state_with_membership(sc)
    outcome = _apply(
        sc,
        state,
        _HOLDERS,
        ["member__doctor__kind", "member__doctor__id"],
        count=2,
    )
    assert [[act.column for act in d.acts] for d in outcome.drafts] == [  # type: ignore[union-attr]
        ["member__doctor__kind"],
        ["member__doctor__id"],
    ]
    # Impact resolves on the post-operation state: the pair is all-NULL
    # together once both halves are written, so neither half declares C7.
    assert _impacts(sc, state, outcome) == [("none",), ("none",)]


def test_member_pair_second_half_nulled_later_operation_heals_to_none(
    sc: Sidecar,
) -> None:
    state = _state_with_membership(sc)
    first = _apply(sc, state, _HOLDERS, ["member__doctor__kind"], count=1)
    assert _impacts(sc, state, first) == [("C7",)]
    second = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert _only_cell_act(second).column == "member__doctor__id"
    assert _impacts(sc, state, second) == [("none",)]


def test_non_prop_non_membership_non_deactivated_column_declares_none(
    sc: Sidecar,
) -> None:
    state = _state(
        sc,
        {
            "records__patient": [_patient_row()],
            _HOLDERS: [_holder_row(left_sim_time=0)],
        },
    )
    outcome = _apply(sc, state, _HOLDERS, ["left_sim_time"], count=1)
    assert _only_cell_act(outcome).column == "left_sim_time"
    assert _impacts(sc, state, outcome) == [("none",)]


def test_deactivated_at_non_null_declares_c7(sc: Sidecar) -> None:
    state = _state(
        sc,
        {
            "history": _genesis_history(),
            "records__patient": [_patient_row(active=False, deactivated_at=0)],
        },
    )
    outcome = _apply(sc, state, "records__patient", ["deactivated_at"], count=1)
    act = _only_cell_act(outcome)
    assert (act.column, act.before, act.after) == ("deactivated_at", 0, None)
    assert _impacts(sc, state, outcome) == [("C7",)]


# ---------------------------------------------------------------------------
# Pair-scoped reference writes: a records reference prop__ cell's write
# co-nulls its ref_index__ sibling in the same act
# ---------------------------------------------------------------------------


def test_records_reference_prop_cell_conulls_ref_index_sibling(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    outcome = _apply(sc, state, "records__patient", ["prop__doctor_id"], count=1)
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 1
    location = outcome.drafts[0].location
    assert location.kind == "cell"
    assert location.column == "prop__doctor_id"
    assert [
        (act.column, act.after)  # type: ignore[union-attr]
        for act in outcome.drafts[0].acts
    ] == [("prop__doctor_id", None), ("ref_index__doctor_id", None)]
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__doctor_id").to_pylist() == [None]
    assert mutated.column("ref_index__doctor_id").to_pylist() == [None]


def test_non_reference_prop_cell_leaves_unrelated_ref_index_column_untouched(
    sc: Sidecar,
) -> None:
    state = _state_with_series(sc)
    outcome = _apply(sc, state, "records__patient", ["prop__name"], count=1)
    assert outcome.units_affected == 1
    assert _only_cell_act(outcome).column == "prop__name"
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__name").to_pylist() == [None]
    assert mutated.column("ref_index__doctor_id").to_pylist() == [0]


def test_any_kind_reference_cell_conulls_its_kind_and_index_one_act_each(
    sc: Sidecar,
) -> None:
    """An any-kind reference's defect writes the edge: `prop__subject`,
    `ref_index__subject` and `ref_kind__subject` all NULL, one draft carrying
    a `CellAct` per written cell, each recording the value it replaced."""
    decision = _record_row(
        "e1",
        origin="engine",
        origin_number=None,
        prop__subject="d1",
        ref_kind__subject="doctor",
        ref_index__subject=0,
    )
    state = _state(sc, {"records__engine__decision": [decision]})
    outcome = _apply(sc, state, "records__engine__decision", ["prop__subject"], 1)
    (draft,) = outcome.drafts
    assert draft.location.column == "prop__subject"
    acts = [act for act in draft.acts if isinstance(act, CellAct)]
    assert len(acts) == len(draft.acts)
    assert [(act.column, act.before, act.after) for act in acts] == [
        ("prop__subject", "d1", None),
        ("ref_index__subject", 0, None),
        ("ref_kind__subject", "doctor", None),
    ]
    mutated = state.tables["records__engine__decision"].data
    for column in ("prop__subject", "ref_kind__subject", "ref_index__subject"):
        assert mutated.column(column).to_pylist() == [None]


def test_membership_member_id_cell_null_has_no_sibling_write(sc: Sidecar) -> None:
    state = _state_with_membership(sc)
    outcome = _apply(sc, state, _HOLDERS, ["member__doctor__id"], count=1)
    assert outcome.units_affected == 1
    assert _only_cell_act(outcome).column == "member__doctor__id"
    mutated = state.tables[_HOLDERS].data
    assert mutated.column("member__doctor__id").to_pylist() == [None]


# ---------------------------------------------------------------------------
# Already-NULL cell
# ---------------------------------------------------------------------------


def test_already_null_cell_counted_selected_not_affected(sc: Sidecar) -> None:
    state = _state(
        sc, {"history": [], "records__patient": [_patient_row(prop__notes=None)]}
    )
    outcome = _apply(sc, state, "records__patient", ["prop__notes"], count=1)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


# ---------------------------------------------------------------------------
# Break locality, determinism, and reading the working state
# ---------------------------------------------------------------------------


def test_only_target_table_entry_replaced(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    other = state.tables["history"]
    _apply(sc, state, "records__patient", ["prop__name"], count=1)
    assert state.tables["history"] is other


def test_rerun_with_same_seed_is_identical(sc: Sidecar) -> None:
    state_a = _state_with_series(sc)
    state_b = _state_with_series(sc)
    outcome_a = _apply(sc, state_a, "records__patient", ["prop__name"], count=1, seed=7)
    outcome_b = _apply(sc, state_b, "records__patient", ["prop__name"], count=1, seed=7)
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables["records__patient"].data.equals(
        state_b.tables["records__patient"].data
    )


# ---------------------------------------------------------------------------
# Pooled multi-table apply
# ---------------------------------------------------------------------------


def test_pooled_cell_units_ordered_table_row_column_per_table_impact(
    sc: Sidecar,
) -> None:
    state = _state_with_series(sc)
    outcome = _apply_target(
        state,
        Target(tables=["records__patient", "records__doctor"], columns=["prop__name"]),
        Amount(count=2),
        sc,
    )
    assert outcome.tables == ("records__doctor", "records__patient")
    assert outcome.units_selected == 2
    assert len(outcome.drafts) == 2
    assert [act.table for d in outcome.drafts for act in d.acts] == [
        "records__doctor",
        "records__patient",
    ]
    records = _resolve(sc, state, outcome)
    by_table = {r.location.table: r for r in records}
    assert by_table["records__doctor"].impact == ("none",)
    assert by_table["records__patient"].impact == ("C6",)
    assert {d.rule for d in outcome.drafts} == {"rule#0"}


def test_amount_rate_floors_over_pooled_population(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    outcome = _apply_target(
        state,
        Target(tables=["records__patient", "records__doctor"], columns=["prop__name"]),
        Amount(rate=0.5),
        sc,
    )
    assert outcome.units_selected == 1  # floor(0.5 * 2) == 1


def test_amount_count_clips_to_pooled_population(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    outcome = _apply_target(
        state,
        Target(tables=["records__patient", "records__doctor"], columns=["prop__name"]),
        Amount(count=100),
        sc,
    )
    assert outcome.units_selected == 2  # min(100, 2) == 2


def test_where_absent_from_one_table_contributes_zero_units_from_it(
    sc: Sidecar,
) -> None:
    state = _state_with_series(sc)
    outcome = _apply_target(
        state,
        Target(
            tables=["records__patient", "records__doctor"],
            columns=["prop__name"],
            where={"record_id": "p1"},
        ),
        Amount(rate=1.0),
        sc,
    )
    # records__doctor has no row with record_id p1: it contributes zero
    # units; only records__patient's row is drawn.
    assert outcome.units_selected == 1
    assert outcome.drafts[0].location.table == "records__patient"


def test_zero_rows_in_every_resolved_table_is_noop(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    outcome = _apply_target(
        state,
        Target(
            tables=["records__patient", "records__doctor"],
            columns=["prop__name"],
            where={"record_id": "no-such-record"},
        ),
        Amount(rate=1.0),
        sc,
    )
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_single_table_selector_degenerates_to_concrete_table(sc: Sidecar) -> None:
    state_a = _state_with_series(sc)
    state_b = _state_with_series(sc)
    outcome_a = _apply_target(
        state_a,
        Target(table="records__patient", columns=["prop__name"]),
        Amount(count=1),
        sc,
        seed=3,
    )
    outcome_b = _apply_target(
        state_b,
        Target(tables=["records__patient"], columns=["prop__name"]),
        Amount(count=1),
        sc,
        seed=3,
    )
    assert outcome_a.drafts == outcome_b.drafts
    assert state_a.tables["records__patient"].data.equals(
        state_b.tables["records__patient"].data
    )


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def test_correlated_high_weight_lands_on_matching_row_deterministically(
    sc: Sidecar,
) -> None:
    state = _state(
        sc,
        {
            "history": [],
            "records__patient": [
                _patient_row(record_id="p1", prop__notes="a"),
                _patient_row(record_id="p2", record_index=1, prop__notes="b"),
            ],
        },
    )
    op = NullCells(
        kind="null_cells",
        target=Target(table="records__patient", columns=["prop__notes"]),
        amount=Amount(count=1),
        placement=Correlated(
            kind="correlated", column="record_id", value="p1", weight=1e9
        ),
    )
    outcome = _HANDLER.apply(state, op, "rule#0", random.Random(1), _FORK_PATH, sc)
    # weight=1e9 vs the non-matching row's weight 1 makes the matching row's
    # Efraimidis-Spirakis key (u ** (1/1e9), ~= 1) beat the other row's key
    # (u ** 1 = u, < 1) for any realizable pair of random.random() draws.
    assert outcome.units_selected == 1
    location = outcome.drafts[0].location
    assert location.kind == "cell"
    assert location.row.keys == (
        ("fork_path", _FORK_PATH),
        ("record_id", "p1"),
    )


def test_clustered_temporal_all_null_column_is_noop(sc: Sidecar) -> None:
    state = _state(
        sc,
        {
            "history": [],
            "records__patient": [
                _patient_row(record_id="p1", deactivated_at=None),
                _patient_row(record_id="p2", record_index=1, deactivated_at=None),
            ],
        },
    )
    op = NullCells(
        kind="null_cells",
        target=Target(table="records__patient", columns=["prop__notes"]),
        amount=Amount(rate=1.0),
        placement=ClusteredTemporal(
            kind="clustered_temporal", column="deactivated_at", clusters=1, width=10
        ),
    )
    outcome = _HANDLER.apply(state, op, "rule#0", random.Random(1), _FORK_PATH, sc)
    assert outcome.units_selected == 0
    assert outcome.units_affected == 0
    assert outcome.drafts == ()


def test_placement_setup_draw_precedes_unit_draws_in_rng_order(sc: Sidecar) -> None:
    state = _state_with_series(sc)
    rng = CallOrderRandom(seed=1)
    op = NullCells(
        kind="null_cells",
        target=Target(table="records__patient", columns=["prop__name"]),
        amount=Amount(count=1),
        placement=EntityScoped(kind="entity_scoped", entities=Amount(count=1)),
    )
    _HANDLER.apply(state, op, "rule#0", rng, _FORK_PATH, sc)
    assert rng.calls[0] == "sample"
    assert rng.calls[1:] == ["random"] * (len(rng.calls) - 1)
