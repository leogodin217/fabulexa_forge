"""Tests for validate_corrupt_config: the emit-dependent business-rule table
and the evolved-schema simulation across operations."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    enum_options,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)
from reader._fixtures_build import build_spanning
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

from ._helpers import declared_sidecar

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# ---------------------------------------------------------------------------
# Sidecar fixture
# ---------------------------------------------------------------------------

_WARD = "membership__patient__capacity__holders"
"""The patient's engine-written membership collection."""


def _tracked(name: str, duckdb_type: str) -> dict[str, object]:
    return prop_column(
        name, duckdb_type, history_tracked=True, temporal_class="tracked"
    )


_PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    presentation_id_type="VARCHAR",
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    properties=(
        _tracked("prop__name", "VARCHAR"),
        _tracked("prop__age", "BIGINT"),
        *reference_columns(
            "doctor_id", "doctor", history_tracked=True, temporal_class="tracked"
        ),
        _tracked("prop__patient_type", "VARCHAR"),
        _tracked("prop__weight_kg", "DOUBLE"),
        _tracked("prop__legacy_score", "INTEGER"),
    ),
    element_columns={
        "capacity__holders": (
            {"name": "elem__slot", "type": "VARCHAR"},
            {"name": "elem__weight", "type": "BIGINT"},
            *member_columns("consultant", ("doctor",)),
        )
    },
)

_DOCTOR = TypeDecl(
    name="doctor",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(_tracked("prop__specialty", "VARCHAR"),),
)

_QUEUE = EngineKindDecl(
    name="engine__queue", role="dimension", description="A wait line.", columns=()
)


def _declared(dest: Path) -> Sidecar:
    """The declared sidecar written into `dest`: patient (a doctor reference,
    the enum-domained `prop__patient_type`, and a capacity__holders collection
    naming doctors), doctor, and the patient's queue."""
    return declared_sidecar(
        dest,
        types=(_PATIENT, _DOCTOR),
        lifecycles=(),
        engine_kinds=(_QUEUE,),
        extra={
            "enum_domains": {
                "patient": {"patient_type": enum_options("adult", "minor")}
            },
            "presentation_keys": {"patient": {"key": partition_key(key_space("uuid"))}},
        },
        slice_at=0,
    )


@pytest.fixture(scope="module")
def sc(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The module's declared sidecar."""
    return _declared(tmp_path_factory.mktemp("validate_config_emit"))


def _widget_without_record_id(dest: Path) -> Sidecar:
    """A declared `widget` type (one `prop__val`) whose sidecar entry has had
    `record_id` removed -- the one defect the entity_scoped rule refuses."""

    def drop_record_id(raw: dict[str, object]) -> dict[str, object]:
        tables = raw["tables"]
        assert isinstance(tables, list)
        for table in tables:
            if table["name"] == "records__widget":
                table["columns"] = [
                    c for c in table["columns"] if c["name"] != "record_id"
                ]
        return raw

    write_emit(
        dest,
        types=(
            TypeDecl(
                name="widget",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(_tracked("prop__val", "VARCHAR"),),
            ),
        ),
        rows={},
        defect=Defect("records__widget lacks record_id", sidecar=drop_record_id),
    )
    return Sidecar.from_raw(json.loads((dest / "base.json").read_text()))


# ---------------------------------------------------------------------------
# Operation-dict builders
# ---------------------------------------------------------------------------


def _null_cells(
    table: str, columns: list[str], where: dict[str, str] | None = None
) -> dict[str, object]:
    target: dict[str, object] = {"table": table, "columns": columns}
    if where is not None:
        target["where"] = where
    return {"kind": "null_cells", "target": target, "amount": {"rate": 0.5}}


def _null_cells_target(
    target: dict[str, object], columns: list[str], where: dict[str, str] | None = None
) -> dict[str, object]:
    t = dict(target)
    t["columns"] = columns
    if where is not None:
        t["where"] = where
    return {"kind": "null_cells", "target": t, "amount": {"rate": 0.5}}


def _dangle_reference(table: str, columns: list[str]) -> dict[str, object]:
    return {
        "kind": "dangle_reference",
        "target": {"table": table, "columns": columns},
        "amount": {"rate": 0.5},
    }


def _dangle_reference_target(
    target: dict[str, object], columns: list[str]
) -> dict[str, object]:
    t = dict(target)
    t["columns"] = columns
    return {"kind": "dangle_reference", "target": t, "amount": {"rate": 0.5}}


def _mistype_reference(table: str, columns: list[str]) -> dict[str, object]:
    return {
        "kind": "mistype_reference",
        "target": {"table": table, "columns": columns},
        "amount": {"rate": 0.5},
        "mutation": {"kind": "typo"},
    }


def _mispoint_reference(table: str, columns: list[str]) -> dict[str, object]:
    return {
        "kind": "mispoint_reference",
        "target": {"table": table, "columns": columns},
        "amount": {"rate": 0.5},
    }


def _mispoint_reference_target(
    target: dict[str, object], columns: list[str]
) -> dict[str, object]:
    t = dict(target)
    t["columns"] = columns
    return {"kind": "mispoint_reference", "target": t, "amount": {"rate": 0.5}}


def _mispoint_reference_placement(
    target: dict[str, object], columns: list[str], placement: dict[str, object]
) -> dict[str, object]:
    t = dict(target)
    t["columns"] = columns
    return {
        "kind": "mispoint_reference",
        "target": t,
        "amount": {"rate": 0.5},
        "placement": placement,
    }


def _duplicate_rows_jitter(table: str, columns: list[str]) -> dict[str, object]:
    return {
        "kind": "duplicate_rows",
        "target": {"table": table, "columns": columns},
        "amount": {"count": 1},
        "jitter": {"shape": "uniform", "low": -1.0, "high": 1.0},
    }


def _duplicate_rows_exact(table: str) -> dict[str, object]:
    return {
        "kind": "duplicate_rows",
        "target": {"table": table},
        "amount": {"count": 1},
    }


def _delete_rows(target: dict[str, object]) -> dict[str, object]:
    return {"kind": "delete_rows", "target": target, "amount": {"rate": 0.5}}


def _delete_rows_placement(
    target: dict[str, object], placement: dict[str, object]
) -> dict[str, object]:
    return {
        "kind": "delete_rows",
        "target": target,
        "amount": {"rate": 0.5},
        "placement": placement,
    }


def _insert_rows(table: str, columns: list[str] | None = None) -> dict[str, object]:
    target: dict[str, object] = {"table": table}
    if columns is not None:
        target["columns"] = columns
    return {"kind": "insert_rows", "target": target, "amount": {"rate": 0.5}}


def _insert_rows_target(
    target: dict[str, object], columns: list[str] | None = None
) -> dict[str, object]:
    t = dict(target)
    if columns is not None:
        t["columns"] = columns
    return {"kind": "insert_rows", "target": t, "amount": {"rate": 0.5}}


def _insert_rows_placement(
    target: dict[str, object], placement: dict[str, object]
) -> dict[str, object]:
    return {
        "kind": "insert_rows",
        "target": target,
        "amount": {"rate": 0.5},
        "placement": placement,
    }


def _drop_events(target: dict[str, object]) -> dict[str, object]:
    return {"kind": "drop_events", "target": target, "amount": {"rate": 0.5}}


def _drop_events_placement(
    target: dict[str, object], placement: dict[str, object]
) -> dict[str, object]:
    return {
        "kind": "drop_events",
        "target": target,
        "amount": {"rate": 0.5},
        "placement": placement,
    }


def _freeze_series(target: dict[str, object]) -> dict[str, object]:
    return {
        "kind": "freeze_series",
        "target": target,
        "amount": {"rate": 0.5},
        "cut": "random",
    }


def _shift_sim_time(
    target: dict[str, object], shift: dict[str, object] | None = None
) -> dict[str, object]:
    return {
        "kind": "shift_sim_time",
        "target": target,
        "amount": {"rate": 0.5},
        "shift": shift if shift is not None else {"kind": "collide"},
    }


def _distort_intervals(
    target: dict[str, object], mode: str = "gap"
) -> dict[str, object]:
    return {
        "kind": "distort_intervals",
        "target": target,
        "amount": {"rate": 0.5},
        "mode": mode,
    }


def _distort_intervals_placement(
    target: dict[str, object], placement: dict[str, object]
) -> dict[str, object]:
    op = _distort_intervals(target)
    op["placement"] = placement
    return op


def _null_cells_placement(
    target: dict[str, object], columns: list[str], placement: dict[str, object]
) -> dict[str, object]:
    t = dict(target)
    t["columns"] = columns
    return {
        "kind": "null_cells",
        "target": t,
        "amount": {"rate": 0.5},
        "placement": placement,
    }


def _schema_drift(
    table: str,
    *,
    rename_to: dict[str, str] | None = None,
    retype_to: dict[str, str] | None = None,
    drop: list[str] | None = None,
) -> dict[str, object]:
    op: dict[str, object] = {"kind": "schema_drift", "target": {"table": table}}
    if rename_to is not None:
        op["rename_to"] = rename_to
    if retype_to is not None:
        op["retype_to"] = retype_to
    if drop is not None:
        op["drop"] = drop
    return op


def _config(*operations: dict[str, object]) -> CorruptConfig:
    return CorruptConfig.model_validate({"seed": 1, "operations": list(operations)})


# ---------------------------------------------------------------------------
# TableExists / ColumnsExist / WhereColumnsExist
# ---------------------------------------------------------------------------


def test_table_exists_rejects_unknown_table(sc: Sidecar) -> None:
    config = _config(_null_cells("records__nope", ["prop__name"]))
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*not in this emit"
    ):
        validate_corrupt_config(config, sc)


def test_column_entries_match_rejects_unknown_column(sc: Sidecar) -> None:
    config = _config(_null_cells("records__patient", ["prop__nope"]))
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*matches no eligible column"
    ):
        validate_corrupt_config(config, sc)


def test_where_columns_exist_rejects_unknown_column(sc: Sidecar) -> None:
    config = _config(
        _null_cells("records__patient", ["prop__name"], where={"prop__nope": "x"})
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*where names unknown column"
    ):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# SelectorResolves (generalizes TableExists)
# ---------------------------------------------------------------------------


def test_selector_resolves_rejects_tables_entry_absent_from_emit(sc: Sidecar) -> None:
    config = _config(
        _null_cells_target(
            {"tables": ["records__patient", "records__nope"]}, ["prop__name"]
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*'records__nope'.*not in this emit",
    ):
        validate_corrupt_config(config, sc)


def test_selector_resolves_rejects_zero_match_glob(sc: Sidecar) -> None:
    config = _config(_null_cells_target({"glob": "no_such__*"}, ["prop__name"]))
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*matches no table in this emit"
    ):
        validate_corrupt_config(config, sc)


def test_selector_resolves_rejects_zero_match_record_kind(sc: Sidecar) -> None:
    config = _config(
        _null_cells_target({"record_kind": "no_such_kind"}, ["prop__name"])
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*matches no table in this emit",
    ):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# ColumnEntriesMatch: multi-table match domain
# ---------------------------------------------------------------------------


def test_column_entries_match_passes_when_entry_matches_in_one_of_several_tables(
    sc: Sidecar,
) -> None:
    """prop__name exists only on records__patient, not records__doctor; the
    category selector resolves both, and the entry still passes."""
    config = _config(_null_cells_target({"category": "records"}, ["prop__name"]))
    validate_corrupt_config(config, sc)  # does not raise


def test_column_entries_match_rejects_when_entry_matches_in_no_resolved_table(
    sc: Sidecar,
) -> None:
    config = _config(_null_cells_target({"category": "records"}, ["prop__nonexistent"]))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*'prop__nonexistent'.*matches no eligible column",
    ):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# WhereColumnsExist: multi-table match domain
# ---------------------------------------------------------------------------


def test_where_columns_exist_generalized_passes_when_key_in_one_of_several_tables(
    sc: Sidecar,
) -> None:
    """prop__specialty exists only on records__doctor, not records__patient."""
    config = _config(
        _null_cells_target(
            {"category": "records"}, ["prop__name"], where={"prop__specialty": "x"}
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_where_columns_exist_generalized_rejects_when_key_in_no_table(
    sc: Sidecar,
) -> None:
    config = _config(
        _null_cells_target(
            {"category": "records"}, ["prop__name"], where={"prop__nope": "x"}
        )
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*where names unknown column"
    ):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# NullableColumns
# ---------------------------------------------------------------------------


def test_nullable_columns_accepts_value_columns(sc: Sidecar) -> None:
    config = _config(_null_cells("records__patient", ["prop__name", "deactivated_at"]))
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# ReferenceColumns
# ---------------------------------------------------------------------------


def test_reference_columns_rejects_non_reference_column(sc: Sidecar) -> None:
    config = _config(_dangle_reference("records__patient", ["prop__name"]))
    with pytest.raises(CorruptValidationError, match=r"matches no eligible column"):
        validate_corrupt_config(config, sc)


def test_reference_columns_glob_excludes_non_reference_columns(sc: Sidecar) -> None:
    """A glob matching only existing-but-ineligible columns is still a dead entry."""
    config = _config(
        _dangle_reference("membership__patient__capacity__holders", ["elem__*"])
    )
    with pytest.raises(CorruptValidationError, match=r"matches no eligible column"):
        validate_corrupt_config(config, sc)


def test_reference_columns_accepts_membership_member_id(sc: Sidecar) -> None:
    config = _config(
        _dangle_reference(
            "membership__patient__capacity__holders", ["member__consultant__id"]
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_column_entries_match_domain_is_reference_columns_for_dangle_reference(
    sc: Sidecar,
) -> None:
    """The match domain for dangle_reference is reference columns only, even
    when the selector resolves a whole category."""
    config = _config(
        _dangle_reference_target({"category": "membership"}, ["member__*"])
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_reference_columns_accepts_records_prop_reference_for_dangle_reference(
    sc: Sidecar,
) -> None:
    """A records prop__ column with references set is eligible for
    dangle_reference too -- the same ReferenceColumns branch
    mispoint_reference routes through."""
    config = _config(_dangle_reference("records__patient", ["prop__doctor_id"]))
    validate_corrupt_config(config, sc)  # does not raise


def test_reference_columns_rejects_non_reference_column_for_mispoint_reference(
    sc: Sidecar,
) -> None:
    """The ReferenceColumns rule extends unchanged to mispoint_reference."""
    config = _config(_mispoint_reference("records__patient", ["prop__name"]))
    with pytest.raises(CorruptValidationError, match=r"matches no eligible column"):
        validate_corrupt_config(config, sc)


def test_reference_columns_accepts_membership_member_id_for_mispoint_reference(
    sc: Sidecar,
) -> None:
    config = _config(
        _mispoint_reference(
            "membership__patient__capacity__holders", ["member__consultant__id"]
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_reference_columns_accepts_records_prop_reference_for_mispoint_reference(
    sc: Sidecar,
) -> None:
    """A records prop__ column with references set is eligible."""
    config = _config(_mispoint_reference("records__patient", ["prop__doctor_id"]))
    validate_corrupt_config(config, sc)  # does not raise


def test_column_entries_match_domain_is_reference_columns_for_mispoint_reference(
    sc: Sidecar,
) -> None:
    """A glob entry matches only reference-eligible columns, even when the
    selector resolves a whole category."""
    config = _config(
        _mispoint_reference_target({"category": "membership"}, ["member__*"])
    )
    validate_corrupt_config(config, sc)  # does not raise


@pytest.mark.parametrize(
    ("table", "entry"),
    [
        pytest.param("records__patient", "prop__name", id="value-column"),
        pytest.param("records__patient", "ref_index__doctor_id", id="index-sibling"),
        pytest.param("records__patient", "prop__nonexistent", id="no-column"),
        pytest.param(
            "membership__patient__capacity__holders", "elem__*", id="element-glob"
        ),
    ],
)
def test_mistype_reference_refuses_an_entry_matching_no_reference(
    sc: Sidecar, table: str, entry: str
) -> None:
    """One matching entry beside it does not save a dead one."""
    live = "prop__doctor_id" if table == "records__patient" else "member__*"
    with pytest.raises(CorruptValidationError) as refused:
        validate_corrupt_config(_config(_mistype_reference(table, [live, entry])), sc)
    assert str(refused.value) == (
        f"operation[0]: columns entry '{entry}' matches no eligible column in any"
        " resolved table"
    )


@pytest.mark.parametrize(
    ("table", "entry"),
    [
        ("records__patient", "prop__doctor_id"),
        ("records__patient", "prop__*"),
        ("membership__patient__capacity__holders", "member__consultant__id"),
        ("membership__patient__capacity__holders", "member__*"),
    ],
)
def test_mistype_reference_accepts_records_and_member_references(
    sc: Sidecar, table: str, entry: str
) -> None:
    validate_corrupt_config(_config(_mistype_reference(table, [entry])), sc)


def test_mispoint_reference_where_extends_unchanged(sc: Sidecar) -> None:
    """WhereColumnsExist extends unchanged over mispoint_reference."""
    config = _config(
        _mispoint_reference_target(
            {"table": "records__patient", "where": {"prop__patient_type": "adult"}},
            ["prop__doctor_id"],
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_mispoint_reference_placement_extends_unchanged(sc: Sidecar) -> None:
    """PlacementColumnExists extends unchanged over mispoint_reference."""
    config = _config(
        _mispoint_reference_placement(
            {"table": "records__patient"},
            ["prop__doctor_id"],
            {"kind": "correlated", "column": "prop__age", "value": "10", "weight": 2.0},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# DriftColumnsNonStructural
# ---------------------------------------------------------------------------


def test_drift_columns_non_structural_rejects_history_column(sc: Sidecar) -> None:
    config = _config(_schema_drift("history", drop=["value"]))
    with pytest.raises(CorruptValidationError, match=r"not a drift-eligible payload"):
        validate_corrupt_config(config, sc)


def test_drift_columns_non_structural_rejects_reference_column(sc: Sidecar) -> None:
    config = _config(_schema_drift("records__patient", drop=["prop__doctor_id"]))
    with pytest.raises(CorruptValidationError, match=r"not a drift-eligible payload"):
        validate_corrupt_config(config, sc)


def test_drift_columns_non_structural_accepts_enum_domained_kind_type_column(
    sc: Sidecar,
) -> None:
    """Decision 17 removed the discriminator exclusion: dropping the
    enum-domained `prop__patient_type` is a drift-eligible payload change."""
    config = _config(_schema_drift("records__patient", drop=["prop__patient_type"]))
    validate_corrupt_config(config, sc)  # does not raise


def _bed_world_sidecar(dest: Path) -> Sidecar:
    """The bed world's sidecar, its emit written into `dest`."""
    build_recipe_emit(dest)
    with open_emit(dest) as emit:
        return emit.sidecar


@pytest.mark.parametrize(
    "change",
    [
        pytest.param("rename_to", id="rename"),
        pytest.param("retype_to", id="retype"),
        pytest.param("drop", id="drop"),
    ],
)
@pytest.mark.parametrize(
    ("enum_sidecar", "table", "column"),
    [
        pytest.param(
            _bed_world_sidecar, "records__patient", "prop__status", id="status"
        ),
        pytest.param(
            _declared,
            "records__patient",
            "prop__patient_type",
            id="kind_type",
        ),
    ],
)
def test_claim_35_drift_of_an_enum_domained_column_is_not_refused(
    enum_sidecar: Callable[[Path], Sidecar],
    table: str,
    column: str,
    change: str,
    tmp_path: Path,
) -> None:
    """Claim 35 (Decision 17): `schema_drift` may rename, retype or drop an
    enum-domained `prop__*` column: the bed world's `prop__status`, and the
    `prop__<kind>_type` column the deleted discriminator exclusion refused."""
    changes: dict[str, object] = {
        "rename_to": {column: f"{column}_v2"},
        "retype_to": {column: "BIGINT"},
        "drop": [column],
    }
    operation = {
        "kind": "schema_drift",
        "target": {"table": table},
        change: changes[change],
    }
    validate_corrupt_config(_config(operation), enum_sidecar(tmp_path))


def test_drift_columns_non_structural_accepts_payload_columns(sc: Sidecar) -> None:
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__full_name"})
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# DriftRenamePreservesCategory
# ---------------------------------------------------------------------------


def test_drift_rename_preserves_category_rejects_cross_category_rename(
    sc: Sidecar,
) -> None:
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "elem__name"})
    )
    with pytest.raises(CorruptValidationError, match=r"changes .* column category"):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# DriftNoTargetCollision
# ---------------------------------------------------------------------------


def test_drift_no_target_collision_rejects_two_sources_sharing_a_target(
    sc: Sidecar,
) -> None:
    config = _config(
        _schema_drift(
            "records__patient",
            rename_to={"prop__name": "prop__merged", "prop__age": "prop__merged"},
        )
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*colliding column name"
    ):
        validate_corrupt_config(config, sc)


def test_drift_no_target_collision_rejects_target_colliding_with_survivor(
    sc: Sidecar,
) -> None:
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__age"})
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*colliding column name"
    ):
        validate_corrupt_config(config, sc)


def test_drift_rename_onto_simultaneously_dropped_column_accepted(sc: Sidecar) -> None:
    """Atomic set semantics: the drop removes prop__age before the rename's
    target lands, so the evolved catalog carries no duplicate."""
    config = _config(
        _schema_drift(
            "records__patient",
            rename_to={"prop__name": "prop__age"},
            drop=["prop__age"],
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# JitterColumnsNumeric
# ---------------------------------------------------------------------------


def test_jitter_columns_numeric_rejects_varchar_payload(sc: Sidecar) -> None:
    config = _config(_duplicate_rows_jitter("records__patient", ["prop__name"]))
    with pytest.raises(CorruptValidationError, match=r"matches no eligible column"):
        validate_corrupt_config(config, sc)


def test_jitter_columns_numeric_rejects_sim_time_column(sc: Sidecar) -> None:
    config = _config(
        _duplicate_rows_jitter(
            "membership__patient__capacity__holders", ["left_sim_time"]
        )
    )
    with pytest.raises(CorruptValidationError, match=r"matches no eligible column"):
        validate_corrupt_config(config, sc)


def test_jitter_columns_numeric_accepts_numeric_payload(sc: Sidecar) -> None:
    config = _config(_duplicate_rows_jitter("records__patient", ["prop__age"]))
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# MutableColumns
# ---------------------------------------------------------------------------

_SENTINEL_MUTATION: dict[str, object] = {"kind": "sentinel", "value": "SENTINEL"}
_TYPO_MUTATION: dict[str, object] = {"kind": "typo"}
_CASE_MUTATION: dict[str, object] = {"kind": "case", "form": "upper"}
_PRECISION_DROP_MUTATION: dict[str, object] = {"kind": "precision_drop", "digits": 2}
_SCALE_MUTATION: dict[str, object] = {"kind": "scale", "factor": 1000.0}
_RESAMPLE_MUTATION: dict[str, object] = {"kind": "resample"}
_OUT_OF_DOMAIN_MUTATION: dict[str, object] = {"kind": "out_of_domain"}


def _mutate_cells(
    table: str, columns: list[str], mutation: dict[str, object]
) -> dict[str, object]:
    return {
        "kind": "mutate_cells",
        "target": {"table": table, "columns": columns},
        "amount": {"rate": 0.5},
        "mutation": mutation,
    }


def _mutate_cells_placement(
    target: dict[str, object],
    columns: list[str],
    mutation: dict[str, object],
    placement: dict[str, object],
) -> dict[str, object]:
    t = dict(target)
    t["columns"] = columns
    return {
        "kind": "mutate_cells",
        "target": t,
        "amount": {"rate": 0.5},
        "mutation": mutation,
        "placement": placement,
    }


def _reference_refusal(gate: str, entry: str, table: str, column: str) -> str:
    """The reference refusal's exact text (Decision 9) for operation 0 of class
    `gate` whose `target.columns` entry `entry` names reference `table.column`."""
    return (
        f"operation 0 ({gate}): columns entry '{entry}' names reference column"
        f" '{table}.{column}'; a value operation never rewrites a reference id"
        " (dangle_reference, mispoint_reference or mistype_reference breaks a"
        " reference, null_cells removes one)"
    )


def test_mutable_columns_rejects_reference_prop_column(sc: Sidecar) -> None:
    """sentinel (any-type gate) still excludes prop__doctor_id: is_mutable_column
    requires references unset, and the refusal names the reference."""
    operation = _mutate_cells(
        "records__patient", ["prop__doctor_id"], _SENTINEL_MUTATION
    )
    assert _refusal(operation, sc) == _reference_refusal(
        "mutate_cells", "prop__doctor_id", "records__patient", "prop__doctor_id"
    )


def test_mutable_columns_case_rejects_bigint_column_type_gate(sc: Sidecar) -> None:
    """prop__age is BIGINT; case's type gate is VARCHAR-only."""
    config = _config(_mutate_cells("records__patient", ["prop__age"], _CASE_MUTATION))
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'prop__age' "
            r"matches no case-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_accepts_history_value_for_varchar_gated_kind(
    sc: Sidecar,
) -> None:
    """history.value is VARCHAR: sentinel (any-type gate) admits it -- the
    fixed-category branch of MutableColumns."""
    config = _config(_mutate_cells("history", ["value"], _SENTINEL_MUTATION))
    validate_corrupt_config(config, sc)  # does not raise

    config_case = _config(_mutate_cells("history", ["value"], _CASE_MUTATION))
    validate_corrupt_config(config_case, sc)  # does not raise


def test_mutable_columns_out_of_domain_rejects_history_value(sc: Sidecar) -> None:
    """out_of_domain requires a records prop__<p> enum-domain pair; history.value
    is ineligible per the matrix regardless of its VARCHAR type."""
    config = _config(_mutate_cells("history", ["value"], _OUT_OF_DOMAIN_MUTATION))
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'value' "
            r"matches no out_of_domain-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


@pytest.mark.parametrize(
    "column", ["sim_time", "property", "kind", "record_id", "fork_path"]
)
def test_mutable_columns_rejects_structural_history_columns(
    column: str, sc: Sidecar
) -> None:
    """Only history.value is name-class-eligible; every other structural
    history column stays ineligible even under sentinel's any-type gate."""
    config = _config(_mutate_cells("history", [column], _SENTINEL_MUTATION))
    with pytest.raises(
        CorruptValidationError,
        match=(
            rf"operation 0 \(mutate_cells\): columns entry '{column}' "
            r"matches no sentinel-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_pattern_entry_matches_eligible_set(sc: Sidecar) -> None:
    config = _config(_mutate_cells("records__patient", ["prop__na*"], _CASE_MUTATION))
    validate_corrupt_config(config, sc)  # does not raise


def test_mutable_columns_accepts_presentation_id(sc: Sidecar) -> None:
    config = _config(
        _mutate_cells("records__patient", ["presentation_id"], _SENTINEL_MUTATION)
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_mutable_columns_accepts_membership_elem(sc: Sidecar) -> None:
    config = _config(
        _mutate_cells(
            "membership__patient__capacity__holders", ["elem__slot"], _CASE_MUTATION
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_mutable_columns_precision_drop_rejects_bigint_column_type_gate(
    sc: Sidecar,
) -> None:
    """prop__age is BIGINT; precision_drop's type gate is DOUBLE-only."""
    config = _config(
        _mutate_cells("records__patient", ["prop__age"], _PRECISION_DROP_MUTATION)
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'prop__age' "
            r"matches no precision_drop-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_scale_accepts_bigint_and_double(sc: Sidecar) -> None:
    config_bigint = _config(
        _mutate_cells("records__patient", ["prop__age"], _SCALE_MUTATION)
    )
    validate_corrupt_config(config_bigint, sc)  # does not raise

    config_double = _config(
        _mutate_cells("records__patient", ["prop__weight_kg"], _SCALE_MUTATION)
    )
    validate_corrupt_config(config_double, sc)  # does not raise


def test_mutable_columns_scale_rejects_varchar_column_type_gate(sc: Sidecar) -> None:
    config = _config(_mutate_cells("records__patient", ["prop__name"], _SCALE_MUTATION))
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'prop__name' "
            r"matches no scale-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_deviant_integer_type_ineligible_for_typed_kinds(
    sc: Sidecar,
) -> None:
    """prop__legacy_score is INTEGER (not BIGINT): a deviant type is a dead
    entry for every typed kind, never a silent skip."""
    config = _config(
        _mutate_cells("records__patient", ["prop__legacy_score"], _SCALE_MUTATION)
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'prop__legacy_score' "
            r"matches no scale-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_typo_accepts_varchar_and_bigint(sc: Sidecar) -> None:
    config_varchar = _config(
        _mutate_cells("records__patient", ["prop__name"], _TYPO_MUTATION)
    )
    validate_corrupt_config(config_varchar, sc)  # does not raise

    config_bigint = _config(
        _mutate_cells("records__patient", ["prop__age"], _TYPO_MUTATION)
    )
    validate_corrupt_config(config_bigint, sc)  # does not raise


def test_mutable_columns_typo_rejects_double_column_type_gate(sc: Sidecar) -> None:
    config = _config(
        _mutate_cells("records__patient", ["prop__weight_kg"], _TYPO_MUTATION)
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'prop__weight_kg' "
            r"matches no typo-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_resample_accepts_any_type(sc: Sidecar) -> None:
    for column in ("prop__name", "prop__age", "prop__weight_kg"):
        config = _config(
            _mutate_cells("records__patient", [column], _RESAMPLE_MUTATION)
        )
        validate_corrupt_config(config, sc)  # does not raise


def test_mutable_columns_out_of_domain_accepts_declared_enum_domain(
    sc: Sidecar,
) -> None:
    """prop__patient_type is VARCHAR and the sidecar declares
    enum_domains['patient']['patient_type']."""
    config = _config(
        _mutate_cells(
            "records__patient", ["prop__patient_type"], _OUT_OF_DOMAIN_MUTATION
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_mutable_columns_out_of_domain_rejects_varchar_without_enum_domain(
    sc: Sidecar,
) -> None:
    """prop__name is VARCHAR but the sidecar declares no enum_domains entry
    for it: the enum-domain gate rejects it as a dead entry."""
    config = _config(
        _mutate_cells("records__patient", ["prop__name"], _OUT_OF_DOMAIN_MUTATION)
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'prop__name' "
            r"matches no out_of_domain-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_out_of_domain_rejects_presentation_id(sc: Sidecar) -> None:
    config = _config(
        _mutate_cells("records__patient", ["presentation_id"], _OUT_OF_DOMAIN_MUTATION)
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'presentation_id' "
            r"matches no out_of_domain-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_out_of_domain_rejects_membership_elem(sc: Sidecar) -> None:
    config = _config(
        _mutate_cells(
            "membership__patient__capacity__holders",
            ["elem__slot"],
            _OUT_OF_DOMAIN_MUTATION,
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(mutate_cells\): columns entry 'elem__slot' "
            r"matches no out_of_domain-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_mutable_columns_retyped_column_moves_across_type_gates(sc: Sidecar) -> None:
    """An earlier schema_drift retype moves a column across mutate_cells type
    gates, exactly as it does for JitterColumnsNumeric."""
    config = _config(
        _schema_drift("records__patient", retype_to={"prop__age": "DOUBLE"}),
        _mutate_cells("records__patient", ["prop__age"], _PRECISION_DROP_MUTATION),
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_mutate_cells_placement_extends_unchanged_and_passes(sc: Sidecar) -> None:
    """PlacementColumnExists extends over mutate_cells unchanged."""
    config = _config(
        _mutate_cells_placement(
            {"table": "records__patient"},
            ["prop__name"],
            _CASE_MUTATION,
            {"kind": "correlated", "column": "prop__age", "value": "10", "weight": 2.0},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_mutate_cells_placement_extends_unchanged_and_rejects_missing_column(
    sc: Sidecar,
) -> None:
    config = _config(
        _mutate_cells_placement(
            {"table": "records__patient"},
            ["prop__name"],
            _CASE_MUTATION,
            {"kind": "correlated", "column": "prop__nope", "value": "x", "weight": 2.0},
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*placement column 'prop__nope'",
    ):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# ConflictMutableColumns
# ---------------------------------------------------------------------------


def _duplicate_rows_mutation(
    table: str, columns: list[str], mutation: dict[str, object]
) -> dict[str, object]:
    return {
        "kind": "duplicate_rows",
        "target": {"table": table, "columns": columns},
        "amount": {"count": 1},
        "mutation": mutation,
    }


def test_conflict_mutable_columns_rejects_history_only_target(sc: Sidecar) -> None:
    """history.value is deliberately excluded from conflict-eligible columns
    (design doc § Semantics, the mutation mode): a history-only target is a
    dead entry."""
    config = _config(_duplicate_rows_mutation("history", ["value"], _SENTINEL_MUTATION))
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(duplicate_rows\): columns entry 'value' "
            r"matches no sentinel-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_conflict_mutable_columns_rejects_type_gated_mismatch(sc: Sidecar) -> None:
    """prop__age is BIGINT; case's type gate is VARCHAR-only."""
    config = _config(
        _duplicate_rows_mutation("records__patient", ["prop__age"], _CASE_MUTATION)
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(duplicate_rows\): columns entry 'prop__age' "
            r"matches no case-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_conflict_mutable_columns_rejects_out_of_domain_without_enum_domain(
    sc: Sidecar,
) -> None:
    """prop__name is VARCHAR but the sidecar declares no enum_domains entry
    for it: the enum-domain gate rejects it as a dead entry."""
    config = _config(
        _duplicate_rows_mutation(
            "records__patient", ["prop__name"], _OUT_OF_DOMAIN_MUTATION
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=(
            r"operation 0 \(duplicate_rows\): columns entry 'prop__name' "
            r"matches no out_of_domain-eligible column"
        ),
    ):
        validate_corrupt_config(config, sc)


def test_conflict_mutable_columns_accepts_membership_elem(sc: Sidecar) -> None:
    config = _config(
        _duplicate_rows_mutation(
            "membership__patient__capacity__holders", ["elem__slot"], _CASE_MUTATION
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# Evolved-schema simulation
# ---------------------------------------------------------------------------


def test_evolved_schema_rename_hides_old_name_exposes_new_name(sc: Sidecar) -> None:
    old_name_config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__full_name"}),
        _null_cells("records__patient", ["prop__name"]),
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[1\].*matches no eligible column"
    ):
        validate_corrupt_config(old_name_config, sc)

    new_name_config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__full_name"}),
        _null_cells("records__patient", ["prop__full_name"]),
    )
    validate_corrupt_config(new_name_config, sc)  # does not raise


def test_evolved_schema_drop_hides_dropped_column(sc: Sidecar) -> None:
    config = _config(
        _schema_drift("records__patient", drop=["prop__name"]),
        _null_cells("records__patient", ["prop__name"]),
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[1\].*matches no eligible column"
    ):
        validate_corrupt_config(config, sc)


def test_evolved_schema_retype_changes_jitter_eligibility(sc: Sidecar) -> None:
    config = _config(
        _schema_drift("records__patient", retype_to={"prop__age": "VARCHAR"}),
        _duplicate_rows_jitter("records__patient", ["prop__age"]),
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[1\].*matches no eligible column",
    ):
        validate_corrupt_config(config, sc)


def test_evolved_schema_pattern_no_longer_matches_renamed_away_column(
    sc: Sidecar,
) -> None:
    """A columns pattern loses its match when an earlier schema_drift renames
    the matching column away."""
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__full_name"}),
        _null_cells_target({"table": "records__patient"}, ["prop__na*"]),
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[1\].*matches no eligible column"
    ):
        validate_corrupt_config(config, sc)


def test_evolved_schema_pattern_matches_column_renamed_into_range(sc: Sidecar) -> None:
    """A columns pattern gains a match when an earlier schema_drift renames a
    column into its range."""
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__age": "prop__full_name"}),
        _null_cells_target({"table": "records__patient"}, ["prop__full*"]),
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_evolved_schema_two_drifts_on_same_table_fold_in_operation_order(
    sc: Sidecar,
) -> None:
    """A rename then a later retype (addressed by the *new* name) fold in
    operation order: the retype moves the renamed column out of the jitter
    type gate, so a following jitter target on that name is a dead entry."""
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__age": "prop__years"}),
        _schema_drift("records__patient", retype_to={"prop__years": "VARCHAR"}),
        _duplicate_rows_jitter("records__patient", ["prop__years"]),
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[2\].*matches no eligible column"
    ):
        validate_corrupt_config(config, sc)


def test_evolved_schema_second_drift_must_address_first_drifts_new_name(
    sc: Sidecar,
) -> None:
    """A second schema_drift on the same table still naming the pre-rename
    column fails ColumnsExist -- the old name no longer exists in the schema
    as of that position."""
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__age": "prop__years"}),
        _schema_drift("records__patient", retype_to={"prop__age": "VARCHAR"}),
    )
    with pytest.raises(CorruptValidationError, match=r"operation\[1\].*has no column"):
        validate_corrupt_config(config, sc)


def test_evolved_schema_rename_then_rename_chains(sc: Sidecar) -> None:
    """Two renames chain: the second addresses the first's target, and a
    following operation sees only the final name."""
    config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__nm"}),
        _schema_drift("records__patient", rename_to={"prop__nm": "prop__name_v2"}),
        _null_cells("records__patient", ["prop__name_v2"]),
    )
    validate_corrupt_config(config, sc)  # does not raise

    intermediate_name_config = _config(
        _schema_drift("records__patient", rename_to={"prop__name": "prop__nm"}),
        _schema_drift("records__patient", rename_to={"prop__nm": "prop__name_v2"}),
        _null_cells("records__patient", ["prop__nm"]),
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[2\].*matches no eligible column"
    ):
        validate_corrupt_config(intermediate_name_config, sc)


# ---------------------------------------------------------------------------
# PlacementColumnExists
# ---------------------------------------------------------------------------


def _sensor(name: str, ts_type: str) -> TypeDecl:
    return TypeDecl(
        name=name,
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(_tracked("prop__ts", ts_type), _tracked("prop__val", "VARCHAR")),
    )


def _placement_sidecar_bigint_mismatch(dest: Path) -> Sidecar:
    return declared_sidecar(
        dest,
        types=(_sensor("sensor_a", "BIGINT"), _sensor("sensor_b", "VARCHAR")),
        lifecycles=(),
        engine_kinds=(),
        extra=None,
        slice_at=0,
    )


def test_placement_column_exists_passes_when_in_one_of_several_tables(
    sc: Sidecar,
) -> None:
    """prop__age exists only on records__patient, not records__doctor; the
    category selector resolves both, and the placement column still passes."""
    config = _config(
        _null_cells_placement(
            {"category": "records"},
            ["prop__name"],
            {"kind": "correlated", "column": "prop__age", "value": "10", "weight": 2.0},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_placement_column_exists_rejects_when_in_no_resolved_table(sc: Sidecar) -> None:
    config = _config(
        _null_cells_placement(
            {"category": "records"},
            ["prop__name"],
            {
                "kind": "correlated",
                "column": "prop__nonexistent",
                "value": "x",
                "weight": 2.0,
            },
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*placement column 'prop__nonexistent'",
    ):
        validate_corrupt_config(config, sc)


def test_placement_column_exists_clustered_temporal_bigint_mismatch_raises(
    tmp_path: Path,
) -> None:
    """`prop__ts` is BIGINT on records__sensor_a but VARCHAR on records__sensor_b;
    the category selector resolves both and the mismatch fails."""
    config = _config(
        _null_cells_placement(
            {"category": "records"},
            ["prop__val"],
            {
                "kind": "clustered_temporal",
                "column": "prop__ts",
                "clusters": 1,
                "width": 10,
            },
        )
    )
    with pytest.raises(CorruptValidationError, match=r"operation\[0\].*must be BIGINT"):
        validate_corrupt_config(config, _placement_sidecar_bigint_mismatch(tmp_path))


def test_placement_column_checked_against_evolved_schema(sc: Sidecar) -> None:
    """A column dropped by an earlier schema_drift no longer satisfies
    PlacementColumnExists."""
    config = _config(
        _schema_drift("records__patient", drop=["prop__age"]),
        _null_cells_placement(
            {"table": "records__patient"},
            ["prop__name"],
            {"kind": "correlated", "column": "prop__age", "value": "10", "weight": 2.0},
        ),
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[1\].*placement column 'prop__age'"
    ):
        validate_corrupt_config(config, sc)


# ---------------------------------------------------------------------------
# EntityScopedRecordId
# ---------------------------------------------------------------------------


def test_entity_scoped_record_id_passes_on_records_and_membership_targets(
    sc: Sidecar,
) -> None:
    config = _config(
        _null_cells_placement(
            {"table": "records__patient"},
            ["prop__name"],
            {"kind": "entity_scoped", "entities": {"count": 1}},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_entity_scoped_record_id_rejects_table_lacking_record_id(
    tmp_path: Path,
) -> None:
    local_sidecar = _widget_without_record_id(tmp_path)
    config = _config(
        _null_cells_placement(
            {"table": "records__widget"},
            ["prop__val"],
            {"kind": "entity_scoped", "entities": {"count": 1}},
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*entity_scoped requires record_id",
    ):
        validate_corrupt_config(config, local_sidecar)


# ---------------------------------------------------------------------------
# HistoryOnlyTarget
# ---------------------------------------------------------------------------


_FAMILY_C_BUILDERS = {
    "drop_events": _drop_events,
    "freeze_series": _freeze_series,
    "shift_sim_time": _shift_sim_time,
}


@pytest.mark.parametrize("kind", ["drop_events", "freeze_series", "shift_sim_time"])
def test_history_only_target_rejects_records_table(kind: str, sc: Sidecar) -> None:
    config = _config(_FAMILY_C_BUILDERS[kind]({"table": "records__patient"}))
    with pytest.raises(
        CorruptValidationError,
        match=rf"operation 0 \({kind}\).*history table only.*records__patient",
    ):
        validate_corrupt_config(config, sc)


def test_history_only_target_rejects_glob_matching_history_plus_another_table(
    sc: Sidecar,
) -> None:
    config = _config(_drop_events({"glob": "*"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation 0 \(drop_events\).*history table only",
    ):
        validate_corrupt_config(config, sc)


def test_history_only_target_passes_for_concrete_history_table(sc: Sidecar) -> None:
    config = _config(_drop_events({"table": "history"}))
    validate_corrupt_config(config, sc)  # does not raise


def test_history_only_target_passes_for_glob_matching_only_history(sc: Sidecar) -> None:
    config = _config(_drop_events({"glob": "hist*"}))
    validate_corrupt_config(config, sc)  # does not raise


@pytest.mark.parametrize("kind", ["drop_events", "freeze_series", "shift_sim_time"])
def test_history_only_target_passes_for_family_c_on_history(
    kind: str, sc: Sidecar
) -> None:
    config = _config(_FAMILY_C_BUILDERS[kind]({"table": "history"}))
    validate_corrupt_config(config, sc)  # does not raise


@pytest.mark.parametrize("kind", ["drop_events", "freeze_series", "shift_sim_time"])
def test_family_c_where_columns_exist_over_history_columns(
    kind: str, sc: Sidecar
) -> None:
    config = _config(
        _FAMILY_C_BUILDERS[kind]({"table": "history", "where": {"nope": "x"}})
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*where names unknown column"
    ):
        validate_corrupt_config(config, sc)


def test_drop_events_clustered_temporal_on_sim_time_passes(sc: Sidecar) -> None:
    placement = {
        "kind": "clustered_temporal",
        "column": "sim_time",
        "clusters": 1,
        "width": 10,
    }
    config = _config(_drop_events_placement({"table": "history"}, placement))
    validate_corrupt_config(config, sc)  # does not raise


def test_drop_events_entity_scoped_legal_over_history(sc: Sidecar) -> None:
    config = _config(
        _drop_events_placement(
            {"table": "history"}, {"kind": "entity_scoped", "entities": {"count": 1}}
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_shift_sim_time_offset_passes_with_history_target(sc: Sidecar) -> None:
    config = _config(
        _shift_sim_time(
            {"table": "history"},
            {
                "kind": "offset",
                "distribution": {"shape": "normal", "mean": 0.0, "stddev": 1.0},
            },
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# NonHistoryTarget
# ---------------------------------------------------------------------------


def test_non_history_target_rejects_direct_history_table(sc: Sidecar) -> None:
    config = _config(_delete_rows({"table": "history"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*delete_rows target resolves to fixed-category"
        r" table 'history'",
    ):
        validate_corrupt_config(config, sc)


def test_non_history_target_rejects_category_fixed(sc: Sidecar) -> None:
    config = _config(_delete_rows({"category": "fixed"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*delete_rows target resolves to fixed-category",
    ):
        validate_corrupt_config(config, sc)


def test_non_history_target_rejects_glob_that_includes_history(sc: Sidecar) -> None:
    config = _config(_delete_rows({"glob": "*"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*delete_rows target resolves to fixed-category",
    ):
        validate_corrupt_config(config, sc)


def test_non_history_target_passes_for_records_only(sc: Sidecar) -> None:
    config = _config(_delete_rows({"table": "records__patient"}))
    validate_corrupt_config(config, sc)  # does not raise


def test_non_history_target_passes_for_membership_only(sc: Sidecar) -> None:
    config = _config(_delete_rows({"table": "membership__patient__capacity__holders"}))
    validate_corrupt_config(config, sc)  # does not raise


def test_non_history_target_passes_for_mixed_records_and_membership(
    sc: Sidecar,
) -> None:
    config = _config(
        _delete_rows(
            {"tables": ["records__patient", "membership__patient__capacity__holders"]}
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_delete_rows_selector_resolves_rejects_unknown_table(sc: Sidecar) -> None:
    config = _config(_delete_rows({"table": "records__nope"}))
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*not in this emit"
    ):
        validate_corrupt_config(config, sc)


def test_delete_rows_where_columns_exist_rejects_unknown_column(sc: Sidecar) -> None:
    config = _config(
        _delete_rows({"table": "records__patient", "where": {"prop__nope": "x"}})
    )
    with pytest.raises(
        CorruptValidationError, match=r"operation\[0\].*where names unknown column"
    ):
        validate_corrupt_config(config, sc)


def test_delete_rows_placement_column_exists_extends_unchanged(sc: Sidecar) -> None:
    config = _config(
        _delete_rows_placement(
            {"table": "records__patient"},
            {"kind": "correlated", "column": "prop__age", "value": "10", "weight": 2.0},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_delete_rows_entity_scoped_placement_extends_unchanged(sc: Sidecar) -> None:
    config = _config(
        _delete_rows_placement(
            {"table": "records__patient"},
            {"kind": "entity_scoped", "entities": {"count": 1}},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# RecordsCategoryTarget
# ---------------------------------------------------------------------------


def test_records_category_target_rejects_history_table(sc: Sidecar) -> None:
    config = _config(_insert_rows("history"))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*insert_rows target resolves to"
        r" non-records-category table 'history'",
    ):
        validate_corrupt_config(config, sc)


def test_records_category_target_rejects_membership_table(sc: Sidecar) -> None:
    config = _config(_insert_rows("membership__patient__capacity__holders"))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*insert_rows target resolves to"
        r" non-records-category table 'membership__patient__capacity__holders'",
    ):
        validate_corrupt_config(config, sc)


def test_records_category_target_passes_for_records_only(sc: Sidecar) -> None:
    config = _config(_insert_rows("records__patient"))
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# PhantomResampleColumns
# ---------------------------------------------------------------------------


def test_phantom_resample_columns_rejects_reference_prop_column(sc: Sidecar) -> None:
    """A resample entry naming a reference is refused by name (Decision 9)."""
    operation = _insert_rows("records__patient", ["prop__doctor_id"])
    assert _refusal(operation, sc) == _reference_refusal(
        "insert_rows", "prop__doctor_id", "records__patient", "prop__doctor_id"
    )


def test_phantom_resample_columns_passes_when_entry_matches_in_one_of_several_tables(
    sc: Sidecar,
) -> None:
    """prop__specialty exists only on records__doctor, not records__patient;
    the category selector resolves both, and the entry still passes."""
    config = _config(_insert_rows_target({"category": "records"}, ["prop__specialty"]))
    validate_corrupt_config(config, sc)  # does not raise


def test_phantom_resample_columns_accepts_presentation_id(sc: Sidecar) -> None:
    config = _config(_insert_rows("records__patient", ["presentation_id"]))
    validate_corrupt_config(config, sc)  # does not raise


def test_phantom_resample_columns_absent_target_columns_skips_check(
    sc: Sidecar,
) -> None:
    """No target.columns at all: PhantomResampleColumns is never invoked."""
    config = _config(_insert_rows("records__patient"))
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# MembershipOnlyTarget
# ---------------------------------------------------------------------------


def test_membership_only_target_rejects_history_table(sc: Sidecar) -> None:
    config = _config(_distort_intervals({"table": "history"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation 0 \(distort_intervals\): target must resolve to"
        r" membership-category tables only; got 'history'",
    ):
        validate_corrupt_config(config, sc)


def test_membership_only_target_rejects_records_category_table(sc: Sidecar) -> None:
    config = _config(_distort_intervals({"table": "records__patient"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation 0 \(distort_intervals\): target must resolve to"
        r" membership-category tables only; got 'records__patient'",
    ):
        validate_corrupt_config(config, sc)


def test_membership_only_target_rejects_glob_resolving_to_membership_plus_records(
    sc: Sidecar,
) -> None:
    """A glob matching both the patient's membership table and its records
    table -- the mixed-category resolution rejects on the records-category
    member."""
    config = _config(_distort_intervals({"glob": "*patient*"}))
    with pytest.raises(
        CorruptValidationError,
        match=r"operation 0 \(distort_intervals\): target must resolve to"
        r" membership-category tables only",
    ):
        validate_corrupt_config(config, sc)


def test_membership_only_target_passes_for_category_membership(sc: Sidecar) -> None:
    config = _config(_distort_intervals({"category": "membership"}))
    validate_corrupt_config(config, sc)  # does not raise


def test_membership_only_target_passes_for_membership_glob(sc: Sidecar) -> None:
    config = _config(_distort_intervals({"glob": "membership__*"}))
    validate_corrupt_config(config, sc)  # does not raise


def test_membership_only_target_passes_for_exact_membership_table(sc: Sidecar) -> None:
    config = _config(
        _distort_intervals({"table": "membership__patient__capacity__holders"})
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# Placement rules over insert_rows / distort_intervals
# ---------------------------------------------------------------------------


def test_insert_rows_placement_column_exists_extends_unchanged(sc: Sidecar) -> None:
    """PlacementColumnExists extends unchanged over insert_rows."""
    config = _config(
        _insert_rows_placement(
            {"table": "records__patient"},
            {"kind": "correlated", "column": "prop__age", "value": "10", "weight": 2.0},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_insert_rows_placement_column_exists_rejects_missing_column(
    sc: Sidecar,
) -> None:
    config = _config(
        _insert_rows_placement(
            {"table": "records__patient"},
            {"kind": "correlated", "column": "prop__nope", "value": "x", "weight": 2.0},
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*placement column 'prop__nope'",
    ):
        validate_corrupt_config(config, sc)


def test_insert_rows_entity_scoped_placement_extends_unchanged(sc: Sidecar) -> None:
    """EntityScopedRecordId extends unchanged over insert_rows."""
    config = _config(
        _insert_rows_placement(
            {"table": "records__patient"},
            {"kind": "entity_scoped", "entities": {"count": 1}},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_insert_rows_entity_scoped_rejects_table_lacking_record_id(
    tmp_path: Path,
) -> None:
    local_sidecar = _widget_without_record_id(tmp_path)
    config = _config(
        _insert_rows_placement(
            {"table": "records__widget"},
            {"kind": "entity_scoped", "entities": {"count": 1}},
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*entity_scoped requires record_id",
    ):
        validate_corrupt_config(config, local_sidecar)


def test_distort_intervals_placement_column_exists_extends_unchanged(
    sc: Sidecar,
) -> None:
    """PlacementColumnExists extends unchanged over distort_intervals."""
    config = _config(
        _distort_intervals_placement(
            {"table": "membership__patient__capacity__holders"},
            {"kind": "correlated", "column": "elem__slot", "value": "x", "weight": 2.0},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


def test_distort_intervals_placement_column_exists_rejects_missing_column(
    sc: Sidecar,
) -> None:
    config = _config(
        _distort_intervals_placement(
            {"table": "membership__patient__capacity__holders"},
            {"kind": "correlated", "column": "elem__nope", "value": "x", "weight": 2.0},
        )
    )
    with pytest.raises(
        CorruptValidationError,
        match=r"operation\[0\].*placement column 'elem__nope'",
    ):
        validate_corrupt_config(config, sc)


def test_distort_intervals_entity_scoped_placement_extends_unchanged(
    sc: Sidecar,
) -> None:
    """EntityScopedRecordId extends unchanged over distort_intervals."""
    config = _config(
        _distort_intervals_placement(
            {"table": "membership__patient__capacity__holders"},
            {"kind": "entity_scoped", "entities": {"count": 1}},
        )
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# A fully-valid multi-operation config
# ---------------------------------------------------------------------------


def test_fully_valid_multi_operation_config_returns_none(sc: Sidecar) -> None:
    config = _config(
        _null_cells("records__patient", ["prop__name"]),
        _duplicate_rows_exact("membership__patient__capacity__holders"),
        _schema_drift("records__patient", rename_to={"prop__name": "prop__full_name"}),
        _dangle_reference(
            "membership__patient__capacity__holders", ["member__consultant__id"]
        ),
        _drop_events({"table": "history"}),
        _freeze_series({"table": "history"}),
        _shift_sim_time({"table": "history"}),
    )
    validate_corrupt_config(config, sc)  # does not raise


# ---------------------------------------------------------------------------
# Claim 27: every identity column is refused by every writing class
# ---------------------------------------------------------------------------

_DECISION = "records__engine__decision"
_ROLES_BOUND = "membership__patient__roles__bound"

_IDENTITY_COLUMNS: tuple[tuple[str, str, str], ...] = (
    (_DECISION, "fork_path", "VARCHAR"),
    (_DECISION, "record_id", "VARCHAR"),
    (_DECISION, "record_index", "BIGINT"),
    (_DECISION, "origin", "VARCHAR"),
    (_DECISION, "origin_number", "BIGINT"),
    (_DECISION, "ref_kind__subject", "VARCHAR"),
    (_DECISION, "ref_index__subject", "BIGINT"),
    (_ROLES_BOUND, "join_index", "BIGINT"),
)
"""(table, identity column, declared type) on the conformance spanning
fixture: every records identity column on `engine__decision` (whose any-kind
`subject` carries the `ref_kind__` / `ref_index__` pair), and a membership
table's `join_index`."""

_GATED_MUTATIONS: dict[str, tuple[dict[str, object], ...]] = {
    "VARCHAR": (
        _SENTINEL_MUTATION,
        _TYPO_MUTATION,
        _CASE_MUTATION,
        {"kind": "whitespace", "where": "leading"},
        {"kind": "truncate", "max_length": 1},
        {"kind": "mojibake"},
        {"kind": "format_dirt"},
        _RESAMPLE_MUTATION,
        _OUT_OF_DOMAIN_MUTATION,
    ),
    "BIGINT": (_SENTINEL_MUTATION, _TYPO_MUTATION, _SCALE_MUTATION, _RESAMPLE_MUTATION),
}
"""Each mutation kind whose type gate a declared type passes."""

_RETYPE_TO = {"VARCHAR": "BIGINT", "BIGINT": "VARCHAR"}
"""A retype target for each identity column type: a different scalar type."""


def _identity_refusals(
    table: str, column: str, column_type: str
) -> list[tuple[str, dict[str, object], str]]:
    """Every writing class's operation on one identity column, each with an
    id suffix and the error the class refuses it with."""
    no_eligible = rf"'{column}'.*matches no eligible column"
    not_payload = rf"'{column}'.*not a drift-eligible payload"
    mutate_cells = [
        (
            f"mutate_cells_{mutation['kind']}",
            _mutate_cells(table, [column], mutation),
            rf"operation 0 \(mutate_cells\): columns entry '{column}' "
            rf"matches no {mutation['kind']}-eligible column",
        )
        for mutation in _GATED_MUTATIONS[column_type]
    ]
    insert_error = (
        rf"'{column}'.*matches no insert-eligible column"
        if table.startswith("records__")
        else rf"insert_rows target resolves to non-records-category table '{table}'"
    )
    return [
        ("null_cells", _null_cells(table, [column]), no_eligible),
        *mutate_cells,
        ("jitter", _duplicate_rows_jitter(table, [column]), no_eligible),
        (
            "conflict_mutation",
            _duplicate_rows_mutation(table, [column], _SENTINEL_MUTATION),
            rf"operation 0 \(duplicate_rows\): columns entry '{column}' "
            r"matches no sentinel-eligible column",
        ),
        ("insert_resample", _insert_rows(table, [column]), insert_error),
        (
            "drift_rename",
            _schema_drift(table, rename_to={column: f"{column}_v2"}),
            not_payload,
        ),
        (
            "drift_retype",
            _schema_drift(table, retype_to={column: _RETYPE_TO[column_type]}),
            not_payload,
        ),
        ("drift_drop", _schema_drift(table, drop=[column]), not_payload),
    ]


_IDENTITY_MATRIX = [
    pytest.param(table, column, column_type, operation, error, id=f"{column}-{name}")
    for table, column, column_type in _IDENTITY_COLUMNS
    for name, operation, error in _identity_refusals(table, column, column_type)
]
"""Claim 27's (identity column x writing class) pairs."""


def _spanning_sidecar(dest: Path) -> Sidecar:
    """The conformance spanning fixture's sidecar, its emit written into `dest`."""
    build_spanning(dest)
    with open_emit(dest) as emit:
        return emit.sidecar


@pytest.fixture(scope="module")
def spanning_sc(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The conformance spanning fixture's sidecar."""
    return _spanning_sidecar(tmp_path_factory.mktemp("validate_config_spanning"))


@pytest.mark.parametrize(
    ("table", "column", "column_type", "operation", "error"), _IDENTITY_MATRIX
)
def test_claim_27_identity_column_is_refused_by_every_writing_class(
    table: str,
    column: str,
    column_type: str,
    operation: dict[str, object],
    error: str,
    spanning_sc: Sidecar,
) -> None:
    """Claim 27 (Decision 12): `null_cells`, `mutate_cells` under each type
    gate the column's type passes, `duplicate_rows` jitter and conflict
    mutation, `insert_rows` resample and `schema_drift` rename, retype and
    drop each refuse every identity column with the class's error."""
    assert spanning_sc.column(table, column).type == column_type
    with pytest.raises(CorruptValidationError, match=error):
        validate_corrupt_config(_config(operation), spanning_sc)


# ---------------------------------------------------------------------------
# Claim 26: an any-kind reference is refused as payload, as a fixed one is
# ---------------------------------------------------------------------------

_ANY_KIND_VS_FIXED: tuple[tuple[str, str, str, str], ...] = (
    (_DECISION, "prop__subject", "records__patient", "prop__ward"),
    ("records__engine__queue", "prop__head", "records__engine__queue", "prop__ward"),
)
"""(any-kind table, any-kind column, fixed table, fixed reference column) on
the conformance spanning fixture: decision's constant `subject`, the queue's
tracked `head`, each beside a VARCHAR fixed reference to `ward`."""


def _payload_refusals(table: str, column: str) -> list[tuple[str, dict[str, object]]]:
    """Every payload class's operation on one VARCHAR reference column, each
    with its id suffix: claim 27's writing classes but `null_cells`, which
    writes a reference."""
    return [
        (name, operation)
        for name, operation, _ in _identity_refusals(table, column, "VARCHAR")
        if name != "null_cells"
    ]


def _reference_gate(name: str) -> str | None:
    """The operation class a `_payload_refusals` id suffix refuses at the
    reference gate (Decision 9), or None for `schema_drift`, which keeps its
    own text."""
    if name.startswith("mutate_cells_"):
        return "mutate_cells"
    if name in ("jitter", "conflict_mutation"):
        return "duplicate_rows"
    if name == "insert_resample":
        return "insert_rows"
    return None


_ANY_KIND_MATRIX = [
    pytest.param(
        table,
        column,
        operation,
        fixed_table,
        fixed_column,
        fixed_operation,
        _reference_gate(name),
        id=f"{column}-{name}",
    )
    for table, column, fixed_table, fixed_column in _ANY_KIND_VS_FIXED
    for (name, operation), (_, fixed_operation) in zip(
        _payload_refusals(table, column),
        _payload_refusals(fixed_table, fixed_column),
        strict=True,
    )
]
"""Claim 26's (any-kind column x payload class) pairs, each with the same
class's operation on a fixed reference column."""


def _refusal(operation: dict[str, object], sidecar: Sidecar) -> str:
    """The message `validate_corrupt_config` refuses `operation` with."""
    with pytest.raises(CorruptValidationError) as refused:
        validate_corrupt_config(_config(operation), sidecar)
    return str(refused.value)


@pytest.mark.parametrize(
    (
        "table",
        "column",
        "operation",
        "fixed_table",
        "fixed_column",
        "fixed_operation",
        "gate",
    ),
    _ANY_KIND_MATRIX,
)
def test_claim_26_any_kind_reference_is_refused_as_a_fixed_reference_is(
    table: str,
    column: str,
    operation: dict[str, object],
    fixed_table: str,
    fixed_column: str,
    fixed_operation: dict[str, object],
    gate: str | None,
    spanning_sc: Sidecar,
) -> None:
    """Claim 26 (Decision 11): `mutate_cells` under each type gate a VARCHAR
    passes, `duplicate_rows` jitter and conflict mutation, `insert_rows`
    resample and `schema_drift` rename, retype and drop each refuse an
    any-kind reference column with the error the class gives a fixed
    reference column. The four value gates give the one reference refusal
    naming the column (Decision 9 of fold-bed-world-recipes: the rule is one
    edge); `schema_drift` keeps its own text naming the column."""
    any_kind = spanning_sc.column(table, column)
    assert any_kind.type == "VARCHAR"
    assert any_kind.references_kind_column is not None
    message = _refusal(operation, spanning_sc)
    fixed_message = _refusal(fixed_operation, spanning_sc)
    if gate is None:
        assert f"'{column}'" in message
        assert message == fixed_message.replace(f"'{fixed_column}'", f"'{column}'")
        return
    assert message == _reference_refusal(gate, column, table, column)
    assert fixed_message == _reference_refusal(
        gate, fixed_column, fixed_table, fixed_column
    )


# ---------------------------------------------------------------------------
# The reference refusal at the four value gates (Decision 9 of
# fold-bed-world-recipes)
# ---------------------------------------------------------------------------


def _mutate_cells_sentinel(table: str, columns: list[str]) -> dict[str, object]:
    """A sentinel `mutate_cells` (the any-type gate) over `columns`."""
    return _mutate_cells(table, columns, _SENTINEL_MUTATION)


def _duplicate_rows_sentinel(table: str, columns: list[str]) -> dict[str, object]:
    """A sentinel conflict-mutation `duplicate_rows` over `columns`."""
    return _duplicate_rows_mutation(table, columns, _SENTINEL_MUTATION)


_VALUE_GATES: tuple[
    tuple[str, str, "Callable[[str, list[str]], dict[str, object]]"], ...
] = (
    ("mutate_cells", "mutate_cells", _mutate_cells_sentinel),
    ("jitter", "duplicate_rows", _duplicate_rows_jitter),
    ("conflict_mutation", "duplicate_rows", _duplicate_rows_sentinel),
    ("insert_resample", "insert_rows", _insert_rows),
)
"""(id, operation class, builder of the class's operation from a table and its
`target.columns`) for each gate that refuses an entry naming a reference."""

_NON_REFERENCE_REFUSALS: dict[str, str] = {
    "mutate_cells": "operation 0 (mutate_cells): columns entry 'prop__nonexistent'"
    " matches no sentinel-eligible column in any resolved table",
    "jitter": "operation[0]: columns entry 'prop__nonexistent' matches no"
    " eligible column in any resolved table",
    "conflict_mutation": "operation 0 (duplicate_rows): columns entry"
    " 'prop__nonexistent' matches no sentinel-eligible column in any resolved"
    " table",
    "insert_resample": "operation[0]: columns entry 'prop__nonexistent' matches"
    " no insert-eligible column in any resolved table",
}
"""Each gate's unchanged text for an entry that names no column at all."""


@pytest.fixture(scope="module")
def bed_sc(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """The bed world's sidecar."""
    return _bed_world_sidecar(tmp_path_factory.mktemp("validate_config_bed"))


@pytest.mark.parametrize(
    ("gate", "build"),
    [pytest.param(gate, build, id=name) for name, gate, build in _VALUE_GATES],
)
def test_reference_refusal_names_an_engine_written_reference(
    gate: str,
    build: Callable[[str, list[str]], dict[str, object]],
    bed_sc: Sidecar,
) -> None:
    """Each value gate refuses the bed world's engine-written
    `records__bed.prop__capacity__queue` with the reference refusal."""
    assert bed_sc.column("records__bed", "prop__capacity__queue").engine_written
    operation = build("records__bed", ["prop__capacity__queue"])
    assert _refusal(operation, bed_sc) == _reference_refusal(
        gate, "prop__capacity__queue", "records__bed", "prop__capacity__queue"
    )


@pytest.mark.parametrize(
    ("name", "build"),
    [pytest.param(name, build, id=name) for name, _, build in _VALUE_GATES],
)
def test_reference_refusal_leaves_a_non_reference_entry_its_text(
    name: str,
    build: Callable[[str, list[str]], dict[str, object]],
    sc: Sidecar,
) -> None:
    """An entry matching no eligible column and no reference keeps each
    gate's text exactly."""
    operation = build("records__patient", ["prop__nonexistent"])
    assert _refusal(operation, sc) == _NON_REFERENCE_REFUSALS[name]


@pytest.mark.parametrize(
    "build", [pytest.param(build, id=name) for name, _, build in _VALUE_GATES]
)
def test_reference_refusal_accepts_a_glob_reaching_payload_and_references(
    build: Callable[[str, list[str]], dict[str, object]], sc: Sidecar
) -> None:
    """`prop__*` on records__patient reaches its payload and its reference
    `prop__doctor_id`: an eligible match exists, so each gate accepts it and
    skips the reference."""
    assert sc.column("records__patient", "prop__doctor_id").references is not None
    validate_corrupt_config(_config(build("records__patient", ["prop__*"])), sc)
