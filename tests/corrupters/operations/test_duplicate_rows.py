"""Tests for the `duplicate_rows` corrupter handler."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    identity_column,
    prop_column,
)

from fabulexa_forge.config.models import (
    Amount,
    Distribution,
    DuplicateRows,
    EntityScoped,
    MutationCase,
    MutationOutOfDomain,
    MutationResample,
    MutationSentinel,
    MutationTypo,
    NullCells,
    Target,
)
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ResolutionScope,
    RowAddedAct,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.manifest import RowLocator
from fabulexa_forge.corrupters.operations._mutations import (
    apply_typo_int,
    apply_typo_str,
)
from fabulexa_forge.corrupters.operations.duplicate_rows import DuplicateRowsCorrupter
from fabulexa_forge.corrupters.operations.null_cells import NullCellsCorrupter
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.errors import CorruptValidationError

from .._helpers import FixedSampleRandom, declared_sidecar, working_table

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.config.models import MutationSpec
    from fabulexa_forge.corrupters.manifest import ImpactCode
    from fabulexa_forge.reader.sidecar import Sidecar

_FORK_PATH = "trunk"
_SLICE_AT = 100
_CREATED = 10
_DUP = DuplicateRowsCorrupter()
_NULL = NullCellsCorrupter()
_LISTED = (OriginDecl("listed", "listed"),)


def _tracked(name: str, duckdb_type: str) -> dict[str, object]:
    return prop_column(
        name, duckdb_type, history_tracked=True, temporal_class="tracked"
    )


def _untracked(name: str, duckdb_type: str) -> dict[str, object]:
    return prop_column(
        name, duckdb_type, history_tracked=False, temporal_class="constant"
    )


_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=_LISTED,
    properties=(_tracked("prop__age", "BIGINT"), _tracked("prop__score", "DOUBLE")),
)
_DOCTOR = TypeDecl(
    name="doctor",
    role="dimension",
    origins=_LISTED,
    properties=(_untracked("prop__name", "VARCHAR"),),
)
_PINNED = {"patient": {"alice": "p1"}}


def _declared(
    dest: Path,
    *types: TypeDecl,
    pinned_ids: Mapping[str, Mapping[str, str]] | None = None,
    enum_domains: Mapping[str, Mapping[str, object]] | None = None,
) -> Sidecar:
    extra: dict[str, object] = {}
    if pinned_ids is not None:
        extra["pinned_ids"] = pinned_ids
    if enum_domains is not None:
        extra["enum_domains"] = enum_domains
    return declared_sidecar(
        dest,
        types=types,
        lifecycles=(),
        engine_kinds=(),
        extra=extra or None,
        slice_at=_SLICE_AT,
    )


def _records(
    sc: Sidecar, table: str, rows: Sequence[Mapping[str, object]]
) -> WorkingTable:
    """A records working table: each row's structural cells filled in (a
    listed, active record created at `_CREATED`, `record_index` its
    position)."""
    return working_table(
        sc.table(table),
        [
            {
                "created_sim_time": _CREATED,
                "active": True,
                "last_mutation_sim_time": _CREATED,
                "record_index": index,
                "origin": "listed",
                **row,
            }
            for index, row in enumerate(rows)
        ],
    )


def _history_row(
    record_id: str, property_: str, value: object, *, kind: str = "patient"
) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "kind": kind,
        "record_id": record_id,
        "property": property_,
        "sim_time": _CREATED,
        "value": value,
    }


def _genesis(
    sc: Sidecar, table: str, rows: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    """Each row's creation-seed `history` row per tracked property: its
    whole series, the record unchanged since creation."""
    spec = sc.table(table)
    assert spec.record_kind is not None
    return [
        _history_row(
            str(row["record_id"]),
            column.name.removeprefix("prop__"),
            None if row[column.name] is None else str(row[column.name]),
            kind=spec.record_kind,
        )
        for row in rows
        for column in spec.columns
        if column.history_tracked
    ]


def _working_set(
    sc: Sidecar,
    records: Mapping[str, Sequence[Mapping[str, object]]],
    history: Sequence[Mapping[str, object]] | None = None,
) -> CorruptState:
    """A conformant working set of `records` (table -> rows) and `history`,
    which defaults to every record's creation-seed rows."""
    if history is None:
        history = [
            row for table, rows in records.items() for row in _genesis(sc, table, rows)
        ]
    tables = {table: _records(sc, table, rows) for table, rows in records.items()}
    tables["history"] = working_table(sc.table("history"), history)
    return CorruptState(tables=tables)


def _patient_row(record_id: str, age: object, score: object) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "record_id": record_id,
        "prop__age": age,
        "prop__score": score,
    }


def _state(
    sc: Sidecar,
    rows: list[dict[str, object]],
    history: list[dict[str, object]] | None = None,
) -> CorruptState:
    return _working_set(sc, {"records__patient": rows}, history)


def _op(
    table: str,
    amount: Amount,
    *,
    where: dict[str, str] | None = None,
    columns: list[str] | None = None,
    jitter: Distribution | None = None,
    placement: EntityScoped | None = None,
) -> DuplicateRows:
    return DuplicateRows(
        kind="duplicate_rows",
        target=Target(table=table, where=where, columns=columns),
        amount=amount,
        jitter=jitter,
        placement=placement,
    )


def _apply(
    state: CorruptState, op: DuplicateRows, sc: Sidecar, seed: int = 1
) -> AppliedOperation:
    return _DUP.apply(state, op, "rule#0", random.Random(seed), _FORK_PATH, sc)


def _apply_with_rng(
    state: CorruptState, op: DuplicateRows, sc: Sidecar, rng: random.Random
) -> AppliedOperation:
    return _DUP.apply(state, op, "rule#0", rng, _FORK_PATH, sc)


def _impacts(
    state: CorruptState, applied: AppliedOperation, sc: Sidecar
) -> list[tuple[ImpactCode, ...]]:
    """Each draft's resolved impact, in draft order."""
    records = resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=sc,
            fork_path=_FORK_PATH,
            slice_at=_SLICE_AT,
        )
    )
    return [record.impact for record in records]


def _act(applied: AppliedOperation, index: int = 0) -> RowAddedAct:
    """The one act of draft `index`: the copy it added."""
    (act,) = applied.drafts[index].acts
    assert isinstance(act, RowAddedAct)
    return act


# ---------------------------------------------------------------------------
# Exact duplicates: C9, non-pinned, history, and multiplicity
# ---------------------------------------------------------------------------


def test_exact_duplicate_of_pinned_records_row_declares_c9(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT, pinned_ids=_PINNED)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    op = _op("records__patient", Amount(count=1))
    outcome = _apply(state, op, sc)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 1
    assert outcome.drafts[0].defect_class == "duplicate_row"
    assert _act(outcome).transformed == ()
    assert _impacts(state, outcome, sc) == [("C9",)]
    assert state.tables["records__patient"].data.num_rows == 2


def test_exact_duplicate_of_non_pinned_row_declares_contract_only(
    tmp_path: Path,
) -> None:
    sc = _declared(tmp_path, _PATIENT, pinned_ids=_PINNED)
    state = _state(sc, [_patient_row("p2", 40, 2.5)])
    op = _op("records__patient", Amount(count=1))
    outcome = _apply(state, op, sc)
    assert _impacts(state, outcome, sc) == [("contract-only",)]


def test_exact_duplicate_of_history_row_declares_contract_only(
    tmp_path: Path,
) -> None:
    sc = _declared(tmp_path, _PATIENT, pinned_ids=_PINNED)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    op = _op("history", Amount(count=1), where={"property": "age"})
    outcome = _apply(state, op, sc)
    assert outcome.drafts[0].defect_class == "duplicate_row"
    assert _impacts(state, outcome, sc) == [("contract-only",)]


def test_count_exceeding_identical_rows_produces_multiplicity_at_one_row_locator(
    tmp_path: Path,
) -> None:
    sc = _declared(tmp_path, _PATIENT)
    tick = _history_row("p1", "age", "30")
    state = _state(sc, [], [tick, dict(tick), dict(tick)])
    op = _op("history", Amount(count=3))
    outcome = _apply(state, op, sc)
    assert outcome.units_selected == 3
    assert len(outcome.drafts) == 3
    locators = [d.location for d in outcome.drafts]
    assert all(isinstance(locator, RowLocator) for locator in locators)
    locations = {
        locator.row.keys for locator in locators if isinstance(locator, RowLocator)
    }
    assert locations == {
        (
            ("fork_path", "trunk"),
            ("kind", "patient"),
            ("record_id", "p1"),
            ("property", "age"),
            ("sim_time", "10"),
        )
    }
    assert state.tables["history"].data.num_rows == 6


# ---------------------------------------------------------------------------
# Near-duplicates (jitter)
# ---------------------------------------------------------------------------


def test_jitter_double_stores_value_plus_delta(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    jitter = Distribution(shape="uniform", low=1.0, high=1.0)
    op = _op(
        "records__patient", Amount(count=1), columns=["prop__score"], jitter=jitter
    )
    outcome = _apply(state, op, sc, seed=3)
    assert state.tables["records__patient"].data.column("prop__score").to_pylist() == [
        1.5,
        2.5,
    ]
    assert outcome.drafts[0].defect_class == "near_duplicate_row"
    assert _act(outcome).transformed == ("prop__score",)
    assert _impacts(state, outcome, sc) == [("C6",)]


def test_jitter_bigint_rounds_half_to_even_and_keeps_type(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    jitter = Distribution(shape="uniform", low=4.5, high=4.5)
    op = _op("records__patient", Amount(count=1), columns=["prop__age"], jitter=jitter)
    outcome = _apply(state, op, sc, seed=3)
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__age").to_pylist() == [30, 34]  # round(34.5) -> 34
    assert mutated.schema.field("prop__age").type.equals(pa.int64())
    assert _act(outcome).transformed == ("prop__age",)
    assert _impacts(state, outcome, sc) == [("C6",)]


def test_jitter_null_cell_stays_null_and_consumes_no_delta(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(sc, [_patient_row("p1", None, 1.5)])
    jitter = Distribution(shape="uniform", low=0.0, high=10.0)
    op = _op(
        "records__patient",
        Amount(count=1),
        columns=["prop__age", "prop__score"],
        jitter=jitter,
    )
    outcome = _apply(state, op, sc, seed=3)
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__age").to_pylist() == [None, None]
    # draw_sample's own rng.sample() consumption precedes the delta stream;
    # only ONE delta is then drawn (for prop__score) -- the NULL prop__age
    # cell consumes none, so this is the very next uniform() call.
    expected_rng = random.Random(3)
    expected_rng.sample(range(1), 1)
    expected_delta = expected_rng.uniform(0.0, 10.0)
    assert mutated.column("prop__score").to_pylist() == [1.5, 1.5 + expected_delta]
    assert _act(outcome).transformed == ("prop__score",)
    assert _impacts(state, outcome, sc) == [("C6",)]


def test_jitter_vanishing_delta_still_injects_copy_without_c6(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    jitter = Distribution(shape="uniform", low=0.2, high=0.2)
    op = _op("records__patient", Amount(count=1), columns=["prop__age"], jitter=jitter)
    outcome = _apply(state, op, sc, seed=3)
    mutated = state.tables["records__patient"].data
    assert mutated.column("prop__age").to_pylist() == [30, 30]
    assert outcome.units_affected == 1
    assert len(outcome.drafts) == 1
    assert _act(outcome).transformed == ()
    assert _impacts(state, outcome, sc) == [("contract-only",)]


def test_jitter_deltas_drawn_canonical_row_then_column_order(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(
        sc,
        [_patient_row("p1", 10, 1.0), _patient_row("p2", 20, 2.0)],
    )
    jitter = Distribution(shape="uniform", low=0.0, high=10.0)
    op = _op(
        "records__patient",
        Amount(count=2),
        columns=["prop__age", "prop__score"],
        jitter=jitter,
    )
    outcome = _apply(state, op, sc, seed=11)
    expected_rng = random.Random(11)
    expected_rng.sample(range(2), 2)  # draw_sample's own rng consumption, first
    d_p1_age = round(10 + expected_rng.uniform(0.0, 10.0))
    d_p1_score = 1.0 + expected_rng.uniform(0.0, 10.0)
    d_p2_age = round(20 + expected_rng.uniform(0.0, 10.0))
    d_p2_score = 2.0 + expected_rng.uniform(0.0, 10.0)
    mutated = state.tables["records__patient"].data
    ages = mutated.column("prop__age").to_pylist()[2:]
    scores = mutated.column("prop__score").to_pylist()[2:]
    assert sorted(ages) == sorted([d_p1_age, d_p2_age])
    assert sorted(scores) == sorted([d_p1_score, d_p2_score])
    assert outcome.units_selected == 2


def test_jitter_c9_recomputed_not_inherited_from_exact(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT, pinned_ids=_PINNED)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    jitter = Distribution(shape="uniform", low=0.0, high=0.0)
    op = _op("records__patient", Amount(count=1), columns=["prop__age"], jitter=jitter)
    outcome = _apply(state, op, sc, seed=3)
    assert _impacts(state, outcome, sc) == [("C9",)]


def test_jitter_excludes_reference_prop_column_regardless_of_duckdb_type(
    tmp_path: Path,
) -> None:
    """A records reference `prop__` column is jitter-ineligible by declared
    rule, not by numeric-type coincidence -- deliberately typed BIGINT (never
    a real contract shape; a real reference `prop__` is VARCHAR) to isolate
    the exclusion from the type gate. `prop__age` still jitters; the
    reference pair travels into the near-duplicate untouched."""
    patient = TypeDecl(
        name="patient",
        role="dimension",
        origins=_LISTED,
        properties=(
            _tracked("prop__age", "BIGINT"),
            prop_column(
                "prop__doctor_ref",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                references="doctor",
            ),
            identity_column("ref_index__doctor_ref", "BIGINT"),
        ),
    )
    sc = _declared(tmp_path, patient, _DOCTOR)
    state = _state(
        sc,
        [
            {
                "fork_path": _FORK_PATH,
                "record_id": "p1",
                "prop__age": 30,
                "prop__doctor_ref": 7,
            }
        ],
    )
    jitter = Distribution(shape="uniform", low=1.0, high=1.0)
    op = _op(
        "records__patient",
        Amount(count=1),
        columns=["prop__*"],
        jitter=jitter,
    )
    outcome = _apply(state, op, sc, seed=3)
    assert outcome.units_affected == 1
    rows = state.tables["records__patient"].data.to_pylist()
    ages = sorted(r["prop__age"] for r in rows)
    refs = [r["prop__doctor_ref"] for r in rows]
    assert ages == [30, 31]  # jittered by the deterministic +1.0 delta
    assert refs == [7, 7]  # the reference pair travels untouched


# ---------------------------------------------------------------------------
# Break locality, determinism, and cross-handler working-state reads
# ---------------------------------------------------------------------------


def test_only_target_table_entry_replaced(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    other = state.tables["history"]
    _apply(state, _op("records__patient", Amount(count=1)), sc)
    assert state.tables["history"] is other


def test_rerun_with_same_seed_is_identical(tmp_path: Path) -> None:
    sc = _declared(tmp_path, _PATIENT, pinned_ids=_PINNED)
    state_a = _state(sc, [_patient_row("p1", 30, 1.5)])
    state_b = _state(sc, [_patient_row("p1", 30, 1.5)])
    op = _op("records__patient", Amount(count=1))
    outcome_a = _apply(state_a, op, sc, seed=9)
    outcome_b = _apply(state_b, op, sc, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert _impacts(state_a, outcome_a, sc) == _impacts(state_b, outcome_b, sc)
    assert state_a.tables["records__patient"].data.equals(
        state_b.tables["records__patient"].data
    )


def test_duplicate_injected_by_prior_op_is_selectable_by_later_null_cells(
    tmp_path: Path,
) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _state(sc, [_patient_row("p1", 30, 1.5)])
    _apply(state, _op("records__patient", Amount(count=1)), sc)
    assert state.tables["records__patient"].data.num_rows == 2

    null_op = NullCells(
        kind="null_cells",
        target=Target(table="records__patient", columns=["prop__age"]),
        amount=Amount(count=2),
    )
    outcome = _NULL.apply(state, null_op, "rule#1", random.Random(5), _FORK_PATH, sc)
    assert outcome.units_selected == 2
    assert state.tables["records__patient"].data.column("prop__age").to_pylist() == [
        None,
        None,
    ]


# ---------------------------------------------------------------------------
# Pooled multi-table apply
# ---------------------------------------------------------------------------


def _pooled(dest: Path) -> tuple[CorruptState, Sidecar]:
    sc = _declared(dest, _PATIENT, _DOCTOR)
    state = _working_set(
        sc,
        {
            "records__patient": [_patient_row("p1", 30, 1.5)],
            "records__doctor": [
                {"fork_path": _FORK_PATH, "record_id": "d1", "prop__name": "Bob"}
            ],
        },
    )
    return state, sc


def test_exact_mode_every_resolved_table_contributes_all_rows(tmp_path: Path) -> None:
    state, sc = _pooled(tmp_path)
    op = DuplicateRows(
        kind="duplicate_rows",
        target=Target(tables=["records__doctor", "records__patient"]),
        amount=Amount(count=2),
    )
    outcome = _apply(state, op, sc)
    assert outcome.tables == ("records__doctor", "records__patient")
    assert outcome.units_selected == 2
    assert state.tables["records__doctor"].data.num_rows == 2
    assert state.tables["records__patient"].data.num_rows == 2


def test_near_mode_table_with_no_jitter_eligible_match_contributes_zero_rows(
    tmp_path: Path,
) -> None:
    state, sc = _pooled(tmp_path)
    jitter = Distribution(shape="uniform", low=0.0, high=0.0)
    op = DuplicateRows(
        kind="duplicate_rows",
        target=Target(
            tables=["records__doctor", "records__patient"], columns=["prop__age"]
        ),
        amount=Amount(count=5),
        jitter=jitter,
    )
    outcome = _apply(state, op, sc)
    # records__doctor has no BIGINT/DOUBLE prop__ column matching "prop__age":
    # it contributes zero row units; only records__patient's one row is in N_pooled.
    assert outcome.units_selected == 1
    assert state.tables["records__doctor"].data.num_rows == 1
    assert state.tables["records__patient"].data.num_rows == 2


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def _four_patient_state(sc: Sidecar) -> CorruptState:
    return _state(
        sc,
        [
            _patient_row("p1", 10, 1.0),
            _patient_row("p2", 20, 2.0),
            _patient_row("p3", 30, 3.0),
            _patient_row("p4", 40, 4.0),
        ],
    )


def test_entity_scoped_duplicated_rows_within_drawn_subset_and_subset_size(
    tmp_path: Path,
) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _four_patient_state(sc)
    op = _op(
        "records__patient",
        Amount(count=2),
        placement=EntityScoped(kind="entity_scoped", entities=Amount(count=2)),
    )
    # Fixed subset {"p2", "p4"}; amount.count == the subset size, so every
    # positive-weight unit (exactly the subset's 2 rows) is drawn regardless
    # of the unit draw's own random() values.
    rng = FixedSampleRandom(["p2", "p4"], seed=1)
    outcome = _apply_with_rng(state, op, sc, rng)
    assert outcome.units_selected == 2
    duplicated_ids = (
        state.tables["records__patient"].data.column("record_id").to_pylist()[4:]
    )
    assert set(duplicated_ids) == {"p2", "p4"}


def test_entity_scoped_drawable_ceiling_selects_exactly_positive_weight_units(
    tmp_path: Path,
) -> None:
    sc = _declared(tmp_path, _PATIENT)
    state = _four_patient_state(sc)
    op = _op(
        "records__patient",
        Amount(count=100),
        placement=EntityScoped(kind="entity_scoped", entities=Amount(count=2)),
    )
    rng = FixedSampleRandom(["p1", "p3"], seed=2)
    outcome = _apply_with_rng(state, op, sc, rng)
    # count=100 > N_pooled=4 and > the positive-weight (subset) count of 2:
    # the drawable population is the ceiling -- exactly the 2 subset rows.
    assert outcome.units_selected == 2
    duplicated_ids = (
        state.tables["records__patient"].data.column("record_id").to_pylist()[4:]
    )
    assert set(duplicated_ids) == {"p1", "p3"}


# ---------------------------------------------------------------------------
# Conflicting duplicates (mutation mode)
# ---------------------------------------------------------------------------

_CONFLICT_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=_LISTED,
    properties=(
        _tracked("prop__name", "VARCHAR"),
        _tracked("prop__age", "BIGINT"),
        _tracked("prop__dob", "DATE"),
        _untracked("prop__code", "VARCHAR"),
    ),
)


def _conflict_patient_row(
    record_id: str, *, name: object, age: object, dob: object, code: object = "x1"
) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "record_id": record_id,
        "prop__name": name,
        "prop__age": age,
        "prop__dob": dob,
        "prop__code": code,
    }


def _actor_row(record_id: str, title: object) -> dict[str, object]:
    return {"fork_path": _FORK_PATH, "record_id": record_id, "prop__title": title}


def _conflict(
    dest: Path,
    patient_rows: list[dict[str, object]],
    *,
    pinned_ids: Mapping[str, Mapping[str, str]] | None = None,
) -> tuple[CorruptState, Sidecar]:
    sc = _declared(dest, _CONFLICT_PATIENT, pinned_ids=pinned_ids)
    return _state(sc, patient_rows), sc


def _mutation_op(
    table: str,
    columns: list[str],
    mutation: MutationSpec,
    *,
    amount: Amount = Amount(count=1),
    where: dict[str, str] | None = None,
) -> DuplicateRows:
    return DuplicateRows(
        kind="duplicate_rows",
        target=Target(table=table, columns=columns, where=where),
        amount=amount,
        mutation=mutation,
    )


def test_mutation_transforms_only_the_copys_matched_cells(tmp_path: Path) -> None:
    state, sc = _conflict(
        tmp_path,
        [_conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01")],
    )
    op = _mutation_op("records__patient", ["prop__name"], MutationTypo(kind="typo"))
    outcome = _apply(state, op, sc, seed=3)
    assert outcome.drafts[0].defect_class == "conflicting_duplicate_row"
    names = state.tables["records__patient"].data.column("prop__name").to_pylist()
    assert names[0] == "Alice"  # original row untouched
    assert names[1] != "Alice"  # copy's matched cell transformed
    assert sorted(names[1]) == sorted("Alice")  # typo: adjacent swap only
    assert _act(outcome).transformed == ("prop__name",)


def test_mutation_resample_donor_pool_excludes_source_value(tmp_path: Path) -> None:
    state, sc = _conflict(
        tmp_path,
        [
            _conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01"),
            _conflict_patient_row("p2", name="Bob", age=20, dob="1990-01-01"),
        ],
    )
    op = _mutation_op(
        "records__patient",
        ["prop__name"],
        MutationResample(kind="resample"),
        where={"record_id": "p1"},
    )
    outcome = _apply(state, op, sc, seed=7)
    names = state.tables["records__patient"].data.column("prop__name").to_pylist()
    assert names[0] == "Alice"
    assert names[1] == "Bob"
    assert names[2] == "Bob"  # the only donor once "Alice" is excluded
    # the copy's resampled name disagrees with p1's tracked series
    assert _act(outcome).transformed == ("prop__name",)
    assert _impacts(state, outcome, sc) == [("C6",)]


def test_mutation_null_cell_stays_null(tmp_path: Path) -> None:
    state, sc = _conflict(
        tmp_path,
        [_conflict_patient_row("p1", name=None, age=10, dob="1980-01-01")],
    )
    op = _mutation_op(
        "records__patient", ["prop__name"], MutationSentinel(kind="sentinel", value="Z")
    )
    outcome = _apply(state, op, sc, seed=1)
    names = state.tables["records__patient"].data.column("prop__name").to_pylist()
    assert names == [None, None]
    assert _act(outcome).transformed == ()
    assert _impacts(state, outcome, sc) == [("contract-only",)]


def test_mutation_all_no_mutation_degenerates_to_exact_copy_still_injected(
    tmp_path: Path,
) -> None:
    state, sc = _conflict(
        tmp_path,
        [_conflict_patient_row("p1", name="ALICE", age=10, dob="1980-01-01")],
    )
    op = _mutation_op(
        "records__patient",
        ["prop__name"],
        MutationCase(kind="case", form="upper"),
    )
    outcome = _apply(state, op, sc, seed=1)
    assert state.tables["records__patient"].data.num_rows == 2
    assert outcome.units_affected == 1
    names = state.tables["records__patient"].data.column("prop__name").to_pylist()
    assert names == ["ALICE", "ALICE"]
    assert _act(outcome).transformed == ()
    assert _impacts(state, outcome, sc) == [("contract-only",)]


def test_mutation_sentinel_unrepresentable_literal_names_duplicate_rows(
    tmp_path: Path,
) -> None:
    state, sc = _conflict(
        tmp_path,
        [_conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01")],
    )
    op = _mutation_op(
        "records__patient",
        ["prop__age"],
        MutationSentinel(kind="sentinel", value="not-an-int"),
    )
    with pytest.raises(CorruptValidationError, match=r"duplicate_rows"):
        _apply(state, op, sc, seed=1)


def test_mutation_c9_fires_when_pinned_untracked_column_mutated(
    tmp_path: Path,
) -> None:
    state, sc = _conflict(
        tmp_path,
        [
            _conflict_patient_row(
                "p1", name="Alice", age=10, dob="1980-01-01", code="x1"
            )
        ],
        pinned_ids=_PINNED,
    )
    op = _mutation_op(
        "records__patient", ["prop__code"], MutationCase(kind="case", form="upper")
    )
    outcome = _apply(state, op, sc, seed=1)
    assert _act(outcome).transformed == ("prop__code",)
    assert _impacts(state, outcome, sc) == [("C9",)]


def test_mutation_c6_fires_for_round_trippable_tracked_column_with_divergence(
    tmp_path: Path,
) -> None:
    state, sc = _conflict(
        tmp_path,
        [_conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01")],
    )
    op = _mutation_op("records__patient", ["prop__name"], MutationTypo(kind="typo"))
    outcome = _apply(state, op, sc, seed=3)
    assert _impacts(state, outcome, sc) == [("C6",)]


def test_mutation_c6_skipped_for_non_round_trippable_tracked_column(
    tmp_path: Path,
) -> None:
    """prop__dob is DATE (not round-trippable). `resample`'s any-type gate
    admits it (unlike `typo`'s VARCHAR/BIGINT gate) and diverges the stored
    value with no DuckDB cast involved, but the C6 gate still skips it."""
    state, sc = _conflict(
        tmp_path,
        [
            _conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01"),
            _conflict_patient_row("p2", name="Bob", age=20, dob="1990-01-01"),
        ],
    )
    op = _mutation_op(
        "records__patient",
        ["prop__dob"],
        MutationResample(kind="resample"),
        where={"record_id": "p1"},
    )
    outcome = _apply(state, op, sc, seed=1)
    dobs = state.tables["records__patient"].data.column("prop__dob").to_pylist()
    assert dobs[2] == "1990-01-01"  # the only donor once p1's own value excluded
    assert dobs[2] != dobs[0]
    assert _act(outcome).transformed == ("prop__dob",)
    assert _impacts(state, outcome, sc) == [("contract-only",)]


_TITLE_DOMAIN = {"actor": {"title": enum_options("doctor", "nurse")}}


def _actor(
    dest: Path,
    rows: list[dict[str, object]],
    enum_domains: Mapping[str, Mapping[str, object]] | None,
    *,
    tracked: bool,
) -> tuple[CorruptState, Sidecar]:
    """An actor working set whose `prop__title` is history-tracked (each
    record carrying its series) or not (no series)."""
    title = (
        _tracked("prop__title", "VARCHAR")
        if tracked
        else _untracked("prop__title", "VARCHAR")
    )
    actor = TypeDecl(
        name="actor", role="dimension", origins=_LISTED, properties=(title,)
    )
    sc = _declared(dest, actor, enum_domains=enum_domains)
    return _working_set(sc, {"records__actor": rows}), sc


def _actor_mutation_impact(
    dest: Path,
    mutation: MutationSpec,
    *,
    enum_domains: Mapping[str, Mapping[str, object]] | None,
    tracked: bool = False,
) -> tuple[ImpactCode, ...]:
    """Apply a conflicting-duplicate mutation to a title cell and return the
    resolved impact."""
    state, sc = _actor(
        dest, [_actor_row("a1", "doctor")], enum_domains, tracked=tracked
    )
    op = _mutation_op("records__actor", ["prop__title"], mutation)
    (impact,) = _impacts(state, _apply(state, op, sc, seed=1), sc)
    return impact


def test_mutation_c16_enum_domained_cell_out_of_domain(tmp_path: Path) -> None:
    impact = _actor_mutation_impact(
        tmp_path,
        MutationSentinel(kind="sentinel", value="ghost"),
        enum_domains=_TITLE_DOMAIN,
    )
    assert impact == ("C16",)


def test_mutation_c16_joins_c6_union(tmp_path: Path) -> None:
    impact = _actor_mutation_impact(
        tmp_path,
        MutationSentinel(kind="sentinel", value="ghost"),
        enum_domains=_TITLE_DOMAIN,
        tracked=True,
    )
    assert set(impact) == {"C6", "C16"}


def test_mutation_declared_value_on_enum_domained_cell_declares_no_c16(
    tmp_path: Path,
) -> None:
    impact = _actor_mutation_impact(
        tmp_path,
        MutationSentinel(kind="sentinel", value="nurse"),
        enum_domains=_TITLE_DOMAIN,
    )
    assert impact == ("contract-only",)


def test_mutation_without_registry_declares_no_c16(tmp_path: Path) -> None:
    impact = _actor_mutation_impact(
        tmp_path, MutationSentinel(kind="sentinel", value="ghost"), enum_domains=None
    )
    assert impact == ("contract-only",)


def test_mutation_out_of_domain_rewrites_each_copy_outside_the_declared_domain(
    tmp_path: Path,
) -> None:
    """`out_of_domain` on an enum-domained `prop__` (the per-(table, column)
    domain cache): each copy's non-null cell leaves the declared domain, a null
    stays null; C16 for every out-of-domain copy, joined by C6 against the
    record's tracked series. Values pinned to the pre-sprint implementation's
    output for this seed."""
    state, sc = _actor(
        tmp_path,
        [_actor_row("a1", "doctor"), _actor_row("a2", "nurse"), _actor_row("a3", None)],
        _TITLE_DOMAIN,
        tracked=True,
    )
    op = _mutation_op(
        "records__actor",
        ["prop__title"],
        MutationOutOfDomain(kind="out_of_domain"),
        amount=Amount(count=3),
    )
    outcome = _apply(state, op, sc, seed=5)
    data = state.tables["records__actor"].data
    assert data.column("record_id").to_pylist() == ["a1", "a2", "a3", "a1", "a2", "a3"]
    assert data.column("prop__title").to_pylist() == [
        "doctor",
        "nurse",
        None,
        "docotr",
        "nures",
        None,
    ]
    assert _impacts(state, outcome, sc) == [
        ("C6", "C16"),
        ("C6", "C16"),
        ("contract-only",),
    ]
    assert (outcome.units_selected, outcome.units_affected) == (3, 3)


def test_mutation_seeded_kind_draws_once_per_row_per_resolved_column_in_order(
    tmp_path: Path,
) -> None:
    state, sc = _conflict(
        tmp_path,
        [
            _conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01"),
            _conflict_patient_row("p2", name="Bob", age=20, dob="1990-01-01"),
        ],
    )
    op = _mutation_op(
        "records__patient",
        ["prop__age", "prop__name"],
        MutationTypo(kind="typo"),
        amount=Amount(count=2),
    )
    seed = 7
    outcome = _apply(state, op, sc, seed=seed)
    assert outcome.units_selected == 2

    expected_rng = random.Random(seed)
    expected_rng.sample(range(2), 2)  # draw_sample's own consumption, first
    # per selected row in pooled order (p1, p2), per resolved column in
    # resolved order (prop__age, prop__name): one seed draw each.
    age_p1 = apply_typo_int(10, expected_rng.random())
    name_p1 = apply_typo_str("Alice", expected_rng.random())
    age_p2 = apply_typo_int(20, expected_rng.random())
    name_p2 = apply_typo_str("Bob", expected_rng.random())

    data = state.tables["records__patient"].data
    assert data.column("prop__age").to_pylist()[2:] == [age_p1, age_p2]
    assert data.column("prop__name").to_pylist()[2:] == [name_p1, name_p2]


def test_mutation_non_seeded_kind_result_independent_of_rng_stream(
    tmp_path: Path,
) -> None:
    """A non-seeded kind (`case`) draws nothing beyond `draw_sample`'s own
    consumption: the transformed value is identical regardless of the RNG
    stream that follows (the eight non-seeded kinds draw nothing -- the
    `mutate_cells` discipline)."""
    op = _mutation_op(
        "records__patient", ["prop__name"], MutationCase(kind="case", form="upper")
    )
    results = []
    for seed in (1, 2, 3):
        dest = tmp_path / str(seed)
        dest.mkdir()
        state, sc = _conflict(
            dest,
            [_conflict_patient_row("p1", name="alice", age=10, dob="1980-01-01")],
        )
        _apply(state, op, sc, seed=seed)
        results.append(
            state.tables["records__patient"].data.column("prop__name").to_pylist()[1]
        )
    assert results == ["ALICE", "ALICE", "ALICE"]


def test_mutation_rerun_with_same_seed_is_identical(tmp_path: Path) -> None:
    op = _mutation_op("records__patient", ["prop__name"], MutationTypo(kind="typo"))
    row = _conflict_patient_row("p1", name="Alice", age=10, dob="1980-01-01")
    state_a, sc = _conflict(tmp_path, [row])
    state_b = _state(sc, [row])
    outcome_a = _apply(state_a, op, sc, seed=9)
    outcome_b = _apply(state_b, op, sc, seed=9)
    assert outcome_a.drafts == outcome_b.drafts
    assert _impacts(state_a, outcome_a, sc) == _impacts(state_b, outcome_b, sc)
    assert state_a.tables["records__patient"].data.equals(
        state_b.tables["records__patient"].data
    )
