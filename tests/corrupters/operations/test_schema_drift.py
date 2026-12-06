"""Tests for the `schema_drift` corrupter handler."""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column
from pydantic import ValidationError

from fabulexa_forge.config.models import SchemaDrift, Target
from fabulexa_forge.corrupters.impact.drafts import (
    AppliedOperation,
    ColumnAct,
    ResolutionScope,
)
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.operations.schema_drift import (
    SchemaDriftCorrupter,
    _cast_column,
)
from fabulexa_forge.corrupters.state import CorruptState
from fabulexa_forge.errors import CorruptValidationError

from .._helpers import column_spec, declared_sidecar, table_spec, working_table

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

_FORK_PATH = "trunk"
_SLICE_AT = 100
_HANDLER = SchemaDriftCorrupter()

_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__age", "BIGINT", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__visits",
            "BIGINT",
            history_tracked=False,
            temporal_class="slice_only",
        ),
        prop_column(
            "prop__notes",
            "VARCHAR",
            history_tracked=False,
            temporal_class="slice_only",
        ),
    ),
)


@pytest.fixture(scope="module")
def sidecar(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The declared sidecar of the one `patient` type."""
    return declared_sidecar(
        tmp_path_factory.mktemp("emit"),
        types=(_PATIENT,),
        lifecycles=(),
        engine_kinds=(),
        extra=None,
        slice_at=_SLICE_AT,
    )


def _spec(sidecar: Sidecar, name: str) -> TableSpec:
    return next(spec for spec in sidecar.tables() if spec.name == name)


def _patient_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "fork_path": _FORK_PATH,
        "record_id": "p1",
        "created_sim_time": 10,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": 10,
        "record_index": 1,
        "origin": "listed",
        "origin_number": 1,
        "prop__name": "Alice",
        "prop__age": 42,
        "prop__visits": 3,
        "prop__notes": "hello",
    }
    row.update(overrides)
    return row


def _genesis_row(property_name: str, value: str) -> dict[str, object]:
    return {
        "fork_path": _FORK_PATH,
        "kind": "patient",
        "record_id": "p1",
        "property": property_name,
        "sim_time": 10,
        "value": value,
    }


def _state(
    sidecar: Sidecar, history_rows: list[dict[str, object]] | None = None
) -> CorruptState:
    """The patient p1 working set; `history` holds `history_rows`, else the
    genesis rows of both tracked properties."""
    if history_rows is None:
        history_rows = [_genesis_row("name", "Alice"), _genesis_row("age", "42")]
    history = working_table(_spec(sidecar, "history"), history_rows)
    patients = working_table(_spec(sidecar, "records__patient"), [_patient_row()])
    return CorruptState(tables={"history": history, "records__patient": patients})


def _apply(
    state: CorruptState, operation: SchemaDrift, sidecar: Sidecar, seed: int = 1
) -> AppliedOperation:
    return _HANDLER.apply(
        state,
        operation,
        "rule#0",
        random.Random(seed),
        _FORK_PATH,
        sidecar,
    )


def _resolve(
    state: CorruptState, applied: AppliedOperation, sidecar: Sidecar
) -> tuple[DefectRecord, ...]:
    """The operation's resolved defect records."""
    return resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=sidecar,
            fork_path=_FORK_PATH,
            slice_at=_SLICE_AT,
        )
    )


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------


def test_rename_relabels_spec_and_arrow_preserving_type_and_tracked(
    sidecar: Sidecar,
) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__notes": "prop__comments"},
    )
    outcome = _apply(state, op, sidecar)
    assert outcome.units_selected == 1
    assert outcome.units_affected == 1
    defect = outcome.drafts[0]
    assert defect.defect_class == "column_rename"
    assert defect.location.kind == "column"
    assert defect.location.column == "prop__comments"
    assert defect.acts == (
        ColumnAct("records__patient", "rename", "prop__notes", "prop__comments"),
    )

    new_spec = state.tables["records__patient"].spec
    names = [c.name for c in new_spec.columns]
    assert "prop__comments" in names and "prop__notes" not in names
    renamed = next(c for c in new_spec.columns if c.name == "prop__comments")
    assert renamed.type == "VARCHAR"
    assert renamed.history_tracked is False
    assert "prop__comments" in state.tables["records__patient"].data.schema.names


def test_rename_of_ticked_column_declares_c11_and_c13(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__name": "prop__full_name"},
    )
    outcome = _apply(state, op, sidecar)
    assert _resolve(state, outcome, sidecar)[0].impact == ("C11", "C13")


def test_rename_of_untracked_column_declares_none(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__notes": "prop__comments"},
    )
    outcome = _apply(state, op, sidecar)
    assert _resolve(state, outcome, sidecar)[0].impact == ("none",)


# ---------------------------------------------------------------------------
# Drop
# ---------------------------------------------------------------------------


def test_drop_removes_column_from_spec_and_arrow(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__notes"],
    )
    outcome = _apply(state, op, sidecar)
    new_spec = state.tables["records__patient"].spec
    assert "prop__notes" not in [c.name for c in new_spec.columns]
    assert "prop__notes" not in state.tables["records__patient"].data.schema.names
    location = outcome.drafts[0].location
    assert location.kind == "column"
    assert location.column == "prop__notes"
    assert outcome.drafts[0].acts == (
        ColumnAct("records__patient", "drop", "prop__notes", None),
    )


def test_drop_of_ticked_column_declares_c11(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__name"],
    )
    outcome = _apply(state, op, sidecar)
    assert _resolve(state, outcome, sidecar)[0].impact == ("C11",)


def test_drop_of_untracked_column_declares_none(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__visits"],
    )
    outcome = _apply(state, op, sidecar)
    assert _resolve(state, outcome, sidecar)[0].impact == ("none",)


# ---------------------------------------------------------------------------
# Retype
# ---------------------------------------------------------------------------


def test_retype_applies_cast_and_updates_spec_type(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        retype_to={"prop__visits": "VARCHAR"},
    )
    _apply(state, op, sidecar)
    new_spec = state.tables["records__patient"].spec
    retyped = next(c for c in new_spec.columns if c.name == "prop__visits")
    assert retyped.type == "VARCHAR"
    assert state.tables["records__patient"].data.column("prop__visits").to_pylist() == [
        "3"
    ]


def test_retype_tracked_bigint_to_double_breaks_round_trip_declares_c6(
    sidecar: Sidecar,
) -> None:
    state = _state(
        sidecar,
        history_rows=[
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "age",
                "sim_time": 10,
                "value": "42",
            }
        ],
    )
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        retype_to={"prop__age": "DOUBLE"},
    )
    outcome = _apply(state, op, sidecar)
    assert _resolve(state, outcome, sidecar)[0].impact == ("C6",)


def test_retype_tracked_bigint_to_varchar_round_trips_declares_none(
    sidecar: Sidecar,
) -> None:
    state = _state(
        sidecar,
        history_rows=[
            {
                "fork_path": _FORK_PATH,
                "kind": "patient",
                "record_id": "p1",
                "property": "age",
                "sim_time": 10,
                "value": "42",
            }
        ],
    )
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        retype_to={"prop__age": "VARCHAR"},
    )
    outcome = _apply(state, op, sidecar)
    assert _resolve(state, outcome, sidecar)[0].impact == ("none",)
    assert state.tables["records__patient"].data.column("prop__age").to_pylist() == [
        "42"
    ]


def test_retype_impossible_cast_raises_corrupt_validation_error(
    sidecar: Sidecar,
) -> None:
    state = working_table(
        table_spec(
            "records__patient",
            "records",
            (
                column_spec("fork_path", "VARCHAR"),
                column_spec("record_id", "VARCHAR"),
                column_spec("prop__name", "VARCHAR"),
            ),
            record_kind="patient",
        ),
        [{"fork_path": _FORK_PATH, "record_id": "p1", "prop__name": "not-a-number"}],
    )
    corrupt_state = CorruptState(tables={"records__patient": state})
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        retype_to={"prop__name": "BIGINT"},
    )
    with pytest.raises(CorruptValidationError):
        _apply(corrupt_state, op, sidecar)


def test_retype_unrecognized_type_rejected_at_config_load() -> None:
    """An unrecognized retype_to type is a config error at model construction
    (the allow-list gate), never reaching the apply-time SQL splice."""
    with pytest.raises(ValidationError):
        SchemaDrift(
            kind="schema_drift",
            target=Target(table="records__patient"),
            retype_to={"prop__notes": "NOTATYPE"},
        )


def test_cast_column_guards_unrecognized_type_before_sql_splice(
    sidecar: Sidecar,
) -> None:
    """_cast_column itself refuses a free-form type string (defense in depth
    behind the config-load allow-list) — an injection payload never reaches
    the SQL text."""
    state = _state(sidecar)
    data = state.tables["records__patient"].data
    with pytest.raises(CorruptValidationError):
        _cast_column(
            state,
            data,
            "prop__notes",
            "INTEGER); ATTACH '/tmp/x.db' AS x; --",
            "records__patient",
        )


def test_cast_column_guards_parameterized_prefix_payload(sidecar: Sidecar) -> None:
    """A single-statement payload riding the VARCHAR( prefix (closes the CAST
    paren, appends a table function, comments out the rest) is refused by the
    anchored type grammar — it must never reach the SQL text."""
    state = _state(sidecar)
    data = state.tables["records__patient"].data
    with pytest.raises(CorruptValidationError):
        _cast_column(
            state,
            data,
            "prop__notes",
            "VARCHAR(10)) AS x FROM read_csv('/etc/hostname') --",
            "records__patient",
        )


# ---------------------------------------------------------------------------
# Set semantics and collisions
# ---------------------------------------------------------------------------


def test_declaration_order_of_maps_is_irrelevant_to_result(sidecar: Sidecar) -> None:
    state_a = _state(sidecar)
    state_b = _state(sidecar)
    op_a = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__notes": "prop__comments"},
        drop=["prop__visits"],
    )
    op_b = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__visits"],
        rename_to={"prop__notes": "prop__comments"},
    )
    _apply(state_a, op_a, sidecar)
    _apply(state_b, op_b, sidecar)
    names_a = [c.name for c in state_a.tables["records__patient"].spec.columns]
    names_b = [c.name for c in state_b.tables["records__patient"].spec.columns]
    assert names_a == names_b


def test_colliding_rename_targets_raise_at_apply_time(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__notes": "prop__x", "prop__visits": "prop__x"},
    )
    with pytest.raises(CorruptValidationError):
        _apply(state, op, sidecar)


def test_rename_target_equal_to_surviving_column_raises_at_apply_time(
    sidecar: Sidecar,
) -> None:
    state = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__notes": "prop__visits"},
    )
    with pytest.raises(CorruptValidationError):
        _apply(state, op, sidecar)


# ---------------------------------------------------------------------------
# Break locality, determinism
# ---------------------------------------------------------------------------


def test_only_target_table_entry_replaced(sidecar: Sidecar) -> None:
    state = _state(sidecar)
    other = state.tables["history"]
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        drop=["prop__notes"],
    )
    _apply(state, op, sidecar)
    assert state.tables["history"] is other


def test_rerun_with_same_seed_is_identical(sidecar: Sidecar) -> None:
    state_a = _state(sidecar)
    state_b = _state(sidecar)
    op = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__patient"),
        rename_to={"prop__notes": "prop__comments"},
    )
    outcome_a = _apply(state_a, op, sidecar, seed=7)
    outcome_b = _apply(state_b, op, sidecar, seed=7)
    assert outcome_a.drafts == outcome_b.drafts
