"""Tests for the SCD-2 type2 wide reconstruction in the dimensional exporter.

Verifies: N-version reconstruction, valid_from/valid_to windowing, tracked vs
static column split (flag-authoritative), single-version for tracked-but-unchanged
columns, projection-only columns never tracked, Scd2NeedsHistory validation rule,
flag-absent emits refused, and total ORDER BY. Also the `scd_window` object
form's instant-rendering election: a date-grained window, same-day version
collapse, and the open interval's `valid_to` staying NULL under every
election (temporal-elections sprint Phase 4). Also the per-record derived
modes admitted on a type2 dim (derived: timestamp / date_parse / value_map,
untracked sources only) and their expression identity with the
records-grain builders (scd2-derived-temporal-parse sprint Phase 2). Also a
tracked any-kind reference's per-version id over the spanning fixture's
`engine__queue`, and Scd2TrackedSiblingRefused over its identity siblings
(dimensional-reference-edges sprint Phase 4). Also version boundaries over
the projected tracked columns only, on the security-logs-shaped emit, and the
refusal of a type2 table projecting no tracked column (claims 72, 74, 75);
the merge of a version whose any-kind reference repeats the previous version's
id in another kind, and the type2 table over the truncated tape at a horizon
(claims 73, 74, 76); the merge composed on every tracked type-2 table, a no-op
on a clean emit (defects-visible-4 sprint decision 5).
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import duckdb
import pytest
import yaml
from _support.conformant import assert_conformant
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    identity_column,
    prop_column,
    write_emit,
)

from exporters.dimensional._scd2_emits import (
    SECOND_NS,
    change_instants,
    flip_instants,
    write_any_kind_same_id_emit,
    write_lifecycle_dimension_emit,
)
from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import (
    ColumnDecl,
    DateParseSpec,
    DateRefSpec,
    DerivedSpec,
    DimensionalConfig,
    ScdWindowSpec,
    SourceDecl,
    TableDecl,
    TimestampSpec,
    ValueMapSpec,
)
from fabulexa_forge.derivations.guard import branch_slice_at, require_single_branch
from fabulexa_forge.derivations.truncated_tape import open_truncated_tape
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.columns import (
    build_date_parse_expr,
    build_timestamp_expr,
    build_value_map_expr,
)
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
)
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.exporters.dimensional.scd import (
    build_scd2_column_expr_flag,
    build_scd2_merge_sql,
    build_scd2_sql,
    projected_tracked_props,
)
from fabulexa_forge.exporters.dimensional.validation import (
    check_scd2_needs_history,
    resolve_table,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

if TYPE_CHECKING:
    from fabulexa_forge.reader.emit import Emit

# ---------------------------------------------------------------------------
# Column definitions for SCD-2 test emits
# ---------------------------------------------------------------------------

_PATIENT_PROPERTIES = [
    prop_column(
        "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__admission_count",
        "BIGINT",
        history_tracked=True,
        temporal_class="tracked",
    ),
]

# Adds the untracked per-record derived-mode sources (Phase 2) to the flags
# fixture: prop__birth_date / prop__admitted_at_str for derived: date_parse
# (date-only vs. datetime-denoting formats), prop__region for derived: value_map.
_PATIENT_PROPERTIES_WITH_DERIVED = [
    *_PATIENT_PROPERTIES,
    prop_column(
        "prop__birth_date", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__admitted_at_str",
        "VARCHAR",
        history_tracked=False,
        temporal_class="constant",
    ),
    prop_column(
        "prop__region", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
]

# Values of the derived-mode sources, shared by every derived-mode emit row.
_DERIVED_SOURCE_VALUES = {
    "prop__birth_date": "1990-05-12",
    "prop__admitted_at_str": "2024-06-01 08:30:00",
    "prop__region": "north",
}

_SCD2_SOURCE_TABLE = "records__patient"
_SCD2_TABLE_LABEL = "dim_patient"


def _scd2_column_expr_sidecar() -> Sidecar:
    """Sidecar for build_scd2_column_expr_flag unit tests: prop__ columns
    across the DuckDB types the tracked-path CAST wrapping exercises, plus
    the untracked derived-mode sources _PATIENT_PROPERTIES_WITH_DERIVED adds."""
    raw: dict = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 100}
        ],
        "tables": [
            {
                "name": _SCD2_SOURCE_TABLE,
                "category": "records",
                "record_kind": "patient",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {"name": "created_sim_time", "type": "BIGINT"},
                    {"name": "active", "type": "BOOLEAN"},
                    {"name": "deactivated_at", "type": "BIGINT"},
                    {"name": "last_mutation_sim_time", "type": "BIGINT"},
                    identity_column("record_index", "BIGINT"),
                    *_PATIENT_PROPERTIES_WITH_DERIVED,
                    prop_column(
                        "prop__surgical_referred",
                        "BOOLEAN",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ],
                "rows": 0,
            }
        ],
    }
    return Sidecar.from_raw(raw)


def _make_scd2_table_decl(name: str = "dim_patient") -> TableDecl:
    """Return a standard scd: type2 dim_patient TableDecl."""
    return TableDecl(
        name=name,
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="patient"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="name", **{"from": "prop__name"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="admission_count", **{"from": "prop__admission_count"}),
            ColumnDecl(
                name="valid_from",
                derived=DerivedSpec(scd_window="valid_from"),
            ),
            ColumnDecl(
                name="valid_to",
                derived=DerivedSpec(scd_window="valid_to"),
            ),
        ],
    )


def _make_config(table_decl: TableDecl) -> DimensionalConfig:
    return DimensionalConfig(tables=[table_decl])


def _make_scd2_table_decl_with(extra_column: ColumnDecl) -> TableDecl:
    """The standard scd: type2 dim_patient TableDecl plus one extra
    (typically derived) column."""
    decl = _make_scd2_table_decl()
    return decl.model_copy(update={"columns": [*decl.columns, extra_column]})


def _make_scd2_table_decl_elected(
    as_value: str, name: str = "dim_patient"
) -> TableDecl:
    """Return a scd: type2 dim_patient TableDecl whose valid_from/valid_to
    columns carry the object-form scd_window election `as_value`."""
    return TableDecl(
        name=name,
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="patient"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="name", **{"from": "prop__name"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="admission_count", **{"from": "prop__admission_count"}),
            ColumnDecl(
                name="valid_from",
                derived=DerivedSpec(
                    scd_window=ScdWindowSpec(bound="valid_from", **{"as": as_value})
                ),
            ),
            ColumnDecl(
                name="valid_to",
                derived=DerivedSpec(
                    scd_window=ScdWindowSpec(bound="valid_to", **{"as": as_value})
                ),
            ),
        ],
    )


def _patient_row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    name: str,
    status: str,
    admission_count: int,
) -> dict[str, object]:
    """One listed, active records__patient row on the trunk."""
    return {
        **structural_row(
            record_id, record_index, created, last_mutation, "listed", None
        ),
        "prop__name": name,
        "prop__status": status,
        "prop__admission_count": admission_count,
    }


def _status(record_id: str, sim_time: int, value: str) -> dict[str, object]:
    """One patient status history row."""
    return history_row("patient", record_id, "status", sim_time, value)


def _admission(record_id: str, sim_time: int, value: str) -> dict[str, object]:
    """One patient admission_count history row (a creation seed in these tests)."""
    return history_row("patient", record_id, "admission_count", sim_time, value)


def _build_scd2_emit(
    tmp_path: Path,
    properties: list[dict[str, object]],
    patient_rows: list[dict[str, object]],
    history_rows: list[dict[str, object]],
    slice_at: int = 1000,
) -> Path:
    """Build a test emit for SCD-2 tests: one listed dimension type `patient`.

    Asserts the emit passes C1–C25: each record's `created_sim_time` is its
    first history instant, where the caller's history rows carry a creation
    seed for every tracked property (`status`, `admission_count`).

    Args:
        tmp_path: Directory for the emit.
        properties: The patient type's prop__ columns (must have flags).
        patient_rows: Rows of records__patient.
        history_rows: Rows of history.
        slice_at: The trunk's `slice_at`; a caller whose history runs past
            the default moves it past its last history row (sprint decision
            11: a records cell is its history's as-of at `slice_at`).

    Returns:
        tmp_path.
    """
    write_emit(
        tmp_path,
        types=[
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=tuple(properties),
            )
        ],
        rows={"records__patient": patient_rows, "history": history_rows},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": slice_at,
                "replication": "",
            }
        ],
    )
    assert_conformant(tmp_path)
    return tmp_path


# ---------------------------------------------------------------------------
# Test: N-version reconstruction from tracked changes
# ---------------------------------------------------------------------------


def test_n_versions_from_n_change_points(tmp_path: Path) -> None:
    """A record with N distinct tracked sim_times reconstructs to N versions."""
    # patient a001 has status change at t=10, t=20, t=30 → 3 versions
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 30, "Alice", "discharged", 3),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "3"),
            _status("a001", 20, "under_treatment"),
            _status("a001", 30, "discharged"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

    assert len(specs) == 1
    sql = specs[0].sql

    with open_emit(emit_dir) as emit:
        result = emit.query_typed(sql, ()).data

    assert result.num_rows == 3


def test_valid_from_to_windowing(tmp_path: Path) -> None:
    """valid_from equals change sim_time; valid_to equals LEAD(sim_time); last is NULL."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 30, "Alice", "discharged", 3),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "3"),
            _status("a001", 20, "under_treatment"),
            _status("a001", 30, "discharged"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    # Sorted by record_id, version_start: a001 @ t=10, t=20, t=30
    assert rows["valid_from"] == [10, 20, 30]
    # valid_to: [20, 30, None]
    assert rows["valid_to"][0] == 20
    assert rows["valid_to"][1] == 30
    assert rows["valid_to"][2] is None


def test_tracked_column_takes_per_version_value(tmp_path: Path) -> None:
    """A tracked column takes the most-recent history.value at or before version start."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 30, "Alice", "discharged", 3),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "3"),
            _status("a001", 20, "under_treatment"),
            _status("a001", 30, "discharged"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["status"] == ["admitted", "under_treatment", "discharged"]


def test_static_column_constant_across_versions(tmp_path: Path) -> None:
    """A static column (history_tracked: false) is constant across all versions."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 30, "Alice", "discharged", 3),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "3"),
            _status("a001", 20, "under_treatment"),
            _status("a001", 30, "discharged"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    # prop__name is history_tracked: False → constant "Alice" across all 3 versions
    assert rows["name"] == ["Alice", "Alice", "Alice"]


def test_flag_authoritative_tracked_but_unchanged_single_version(
    tmp_path: Path,
) -> None:
    """A tracked-but-unchanged column → single version spanning the run."""
    # a001 has admission_count flagged as tracked but never changed in history
    # The flag is authoritative: there should be exactly 1 version from status changes
    # but admission_count appears as the snapshot value across that single version
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 10, "Alice", "admitted", 1),
        ],
        history_rows=[
            # Only status changes; admission_count never changes
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "1"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    # One version (only one change point for tracked columns)
    assert result.num_rows == 1
    # Flag-authoritative: tracked-but-unchanged column → single version spanning the run.
    # admission_count's only history row is its creation seed, at the status
    # change's instant, so it adds no boundary. The version count (1) is what
    # validates flag-authoritative behavior.
    assert rows["status"] == ["admitted"]


def test_projection_introduced_column_never_tracked(tmp_path: Path) -> None:
    """A projection-introduced column (no upstream prop__) is never tracked."""
    # record_id is not a prop__ column → always static (direct projection)
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 20, "Alice", "under_treatment", 3),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "3"),
            _status("a001", 20, "under_treatment"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    # id (from record_id) must be "a001" across all versions
    assert all(v == "a001" for v in rows["id"])


def test_total_order_by_record_id_valid_from(tmp_path: Path) -> None:
    """SCD-2 output carries total ORDER BY (record_id, version_start,
    tie_ordinal, row_ordinal): a duplicated record's copies of one version
    stay adjacent (sprint decision 13)."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 20, "Alice", "discharged", 2),
            _patient_row("a002", 1, 10, 10, "Bob", "admitted", 1),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "2"),
            _status("a001", 20, "discharged"),
            _status("a002", 10, "admitted"),
            _admission("a002", 10, "1"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

    sql = specs[0].sql
    assert sql.endswith(
        'ORDER BY "_versions"."record_id", "_versions"."version_start",'
        ' "_versions"."tie_ordinal", "_versions"."row_ordinal"'
    )


def test_build_twice_yields_identical_sql(tmp_path: Path) -> None:
    """Building query specs twice yields identical SQL."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[_patient_row("a001", 0, 10, 10, "Alice", "admitted", 1)],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "1"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs1 = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        specs2 = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

    assert specs1[0].sql == specs2[0].sql


# ---------------------------------------------------------------------------
# Test: Scd2NeedsHistory validation rule
# ---------------------------------------------------------------------------


def _make_sidecar_with_flags(kind: str = "patient") -> Sidecar:
    """Build a minimal Sidecar with history_tracked flags."""
    raw: dict = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 100}
        ],
        "tables": [
            {
                "name": f"records__{kind}",
                "category": "records",
                "record_kind": kind,
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {
                        "name": "prop__status",
                        "type": "VARCHAR",
                        "history_tracked": True,
                    },
                ],
                "rows": 0,
            }
        ],
    }
    return Sidecar.from_raw(raw)


def _make_sidecar_no_flags(kind: str = "patient") -> Sidecar:
    """Build a minimal Sidecar without history_tracked flags."""
    raw: dict = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 100}
        ],
        "tables": [
            {
                "name": f"records__{kind}",
                "category": "records",
                "record_kind": kind,
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {"name": "prop__status", "type": "VARCHAR"},
                ],
                "rows": 0,
            }
        ],
    }
    return Sidecar.from_raw(raw)


def _no_tracked_refusal(table: str) -> str:
    """Scd2NeedsHistory's refusal of a type2 table projecting no tracked column."""
    return (
        f"scd type2 table '{table}' projects no history-tracked column, so it has"
        " no versions to keep; project a tracked column here, or declare scd: type1"
    )


def test_scd2_needs_history_raises_missing_valid_from_key(tmp_path: Path) -> None:
    """scd: type2 without a valid_from scd_window column in key raises."""
    table_decl = TableDecl(
        name="dim_patient",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="patient"),
        key=["id"],  # valid_from NOT in key
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
        ],
    )
    sidecar = _make_sidecar_with_flags()
    expected = (
        "scd type2 table 'dim_patient' needs a valid_from scd_window column in its key"
    )

    with pytest.raises(ExportError, match=re.escape(expected)):
        check_scd2_needs_history(table_decl, "records__patient", sidecar)


def test_scd2_needs_history_raises_no_tracked_column(tmp_path: Path) -> None:
    """scd: type2 over a kind with no tracked column raises the no-tracked refusal."""
    # All columns have history_tracked: False
    raw: dict = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 100}
        ],
        "tables": [
            {
                "name": "records__patient",
                "category": "records",
                "record_kind": "patient",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {"name": "prop__name", "type": "VARCHAR", "history_tracked": False},
                ],
                "rows": 0,
            }
        ],
    }
    sidecar = Sidecar.from_raw(raw)
    table_decl = TableDecl(
        name="dim_patient",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="patient"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="name", **{"from": "prop__name"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
        ],
    )

    with pytest.raises(
        ExportError, match=re.escape(_no_tracked_refusal("dim_patient"))
    ):
        check_scd2_needs_history(table_decl, "records__patient", sidecar)


def test_scd2_needs_history_passes_valid_config() -> None:
    """A valid scd: type2 table passes Scd2NeedsHistory."""
    table_decl = _make_scd2_table_decl()
    sidecar = _make_sidecar_with_flags()
    # Should not raise
    check_scd2_needs_history(table_decl, "records__patient", sidecar)


def test_scd2_needs_history_refuses_flag_absent_emit() -> None:
    """Without flags, check_scd2_needs_history refuses with a clear re-emit message."""
    table_decl = _make_scd2_table_decl()
    sidecar = _make_sidecar_no_flags()
    with pytest.raises(ExportError, match="re-emit with history_tracked"):
        check_scd2_needs_history(table_decl, "records__patient", sidecar)


def test_scd2_needs_history_refuses_table_projecting_no_tracked_column(
    tmp_path: Path,
) -> None:
    """Claim 75: over `host`, whose kind declares tracked columns, a type2
    table projecting only static columns and the window is refused naming the
    table with the remedy; the same table plus `from: prop__os_version` passes."""
    emit_dir = _lifecycle_emit(tmp_path, 1, 2, 1)
    static_only = _host_scd2_table_decl(
        ColumnDecl(name="origin", **{"from": "origin"}), name="dim_host_static"
    )
    with_tracked = _host_scd2_table_decl(
        ColumnDecl(name="origin", **{"from": "origin"}), _OS_VERSION_COLUMN
    )
    with open_emit(emit_dir) as emit:
        with pytest.raises(
            ExportError, match=re.escape(_no_tracked_refusal("dim_host_static"))
        ):
            check_scd2_needs_history(static_only, _HOST_SOURCE_TABLE, emit.sidecar)
        check_scd2_needs_history(with_tracked, _HOST_SOURCE_TABLE, emit.sidecar)


# ---------------------------------------------------------------------------
# Test: multiple records, multiple versions each
# ---------------------------------------------------------------------------


def test_multiple_records_multiple_versions(tmp_path: Path) -> None:
    """Each record reconstructs independently to its own version count."""
    # a001: 2 versions (status changes at t=10, t=20)
    # a002: 1 version (status changes at t=15)
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 20, "Alice", "discharged", 2),
            _patient_row("a002", 1, 15, 15, "Bob", "admitted", 1),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "2"),
            _status("a001", 20, "discharged"),
            _status("a002", 15, "admitted"),
            _admission("a002", 15, "1"),
        ],
    )

    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    # 2 versions for a001 + 1 version for a002 = 3 rows total
    assert result.num_rows == 3
    rows = result.to_pydict()
    # Ordered by record_id, valid_from
    assert rows["id"][0] == "a001"
    assert rows["id"][1] == "a001"
    assert rows["id"][2] == "a002"


# ---------------------------------------------------------------------------
# scd_window object form — instant-rendering election
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("as_value", ["date", "time", "timestamptz"])
def test_scd_window_open_interval_valid_to_null_under_every_election(
    tmp_path: Path, as_value: str
) -> None:
    """The last (open) version's valid_to renders NULL under every election —
    date, time, and timestamptz alike."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[_patient_row("a001", 0, 10, 10, "Alice", "admitted", 1)],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "1"),
        ],
    )
    anchor = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2024-06-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl_elected(as_value))
        specs = build_query_specs(
            emit,
            config,
            anchor,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["valid_to"] == [None]


def test_scd_window_date_grained_same_day_versions_collapse(tmp_path: Path) -> None:
    """A date-grained window: same-day version boundaries collapse
    valid_from == valid_to for the earlier version, while raw version order
    is preserved — 3 distinct rows, not deduplicated."""
    t1 = 3_600_000_000_000  # +1h -> 2024-06-01 01:00 UTC
    t2 = 18_000_000_000_000  # +5h -> 2024-06-01 05:00 UTC (same day as t1)
    t3 = 108_000_000_000_000  # +30h -> 2024-06-02 06:00 UTC (next day)
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[_patient_row("a001", 0, t1, t3, "Alice", "discharged", 3)],
        history_rows=[
            _status("a001", t1, "admitted"),
            _admission("a001", t1, "3"),
            _status("a001", t2, "under_treatment"),
            _status("a001", t3, "discharged"),
        ],
        slice_at=t3 + 1,
    )
    anchor = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2024-06-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl_elected("date"))
        specs = build_query_specs(
            emit,
            config,
            anchor,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    # Raw version order preserved: 3 distinct rows, not deduplicated by date.
    assert result.num_rows == 3
    assert rows["status"] == ["admitted", "under_treatment", "discharged"]
    # Version 1 (t1 -> t2, same calendar day) collapses valid_from == valid_to.
    assert rows["valid_from"][0] == rows["valid_to"][0]
    # Version 2 (t2 -> t3, crosses midnight) does not collapse.
    assert rows["valid_from"][1] != rows["valid_to"][1]
    # Version 3 is open (last) -> valid_to is None.
    assert rows["valid_to"][2] is None


def test_build_scd2_column_expr_flag_scd_window_object_form_date() -> None:
    """The ScdWindowSpec object form with as: date renders a
    CAST(... AS DATE) window off the raw version_start column."""
    col = ColumnDecl(
        name="valid_from",
        derived=DerivedSpec(
            scd_window=ScdWindowSpec(bound="valid_from", **{"as": "date"})
        ),
    )
    anchor = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2024-01-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    expr = _flag_expr(col, frozenset(), anchor, _scd2_column_expr_sidecar())
    assert "CAST(" in expr
    assert "AS DATE)" in expr
    assert "version_start" in expr
    assert 'AS "valid_from"' in expr


def test_scd_window_bare_literal_unchanged_by_election_grammar(tmp_path: Path) -> None:
    """The bare-literal shorthand (no election) reconstructs identically
    against the same fixture the object-form tests use — the default
    `timestamp` rendering, unaffected by the new election grammar."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[
            _patient_row("a001", 0, 10, 30, "Alice", "discharged", 3),
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "3"),
            _status("a001", 20, "under_treatment"),
            _status("a001", 30, "discharged"),
        ],
    )
    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["valid_from"] == [10, 20, 30]
    assert rows["valid_to"] == [20, 30, None]


# ---------------------------------------------------------------------------
# Tests for expression-builder paths
# ---------------------------------------------------------------------------


def _make_col_decl_scd_window(name: str, bound: str) -> ColumnDecl:
    return ColumnDecl(name=name, derived=DerivedSpec(scd_window=bound))


def _make_col_decl_null(name: str) -> ColumnDecl:
    return ColumnDecl(name=name, null=True)


def _flag_expr(
    col: ColumnDecl,
    tracked_props: frozenset[str],
    anchor: EffectiveAnchor | None,
    sidecar: Sidecar,
) -> str:
    """Call build_scd2_column_expr_flag with the standard unit-test source
    binding (_SCD2_SOURCE_TABLE / _SCD2_TABLE_LABEL), varying only the
    per-test column/tracked-props/anchor/sidecar."""
    return build_scd2_column_expr_flag(
        col,
        "_versions",
        "_records",
        tracked_props,
        anchor,
        sidecar,
        _SCD2_SOURCE_TABLE,
        _SCD2_TABLE_LABEL,
    )


def test_build_scd2_column_expr_flag_with_anchor() -> None:
    """scd_window column with an anchor produces a TIMESTAMP offset expression."""
    col = _make_col_decl_scd_window("valid_from", "valid_from")
    anchor = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2024-01-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    expr = _flag_expr(col, frozenset(), anchor, _scd2_column_expr_sidecar())
    # Expression must include the anchor timestamp and microsecond offset
    assert "TIMESTAMPTZ '2024-01-01T00:00:00+00:00'" in expr
    assert "to_microseconds" in expr
    assert 'AS "valid_from"' in expr


def test_build_scd2_column_expr_flag_scd_window_no_runtime() -> None:
    """scd_window column without runtime anchor produces direct column alias."""
    col = _make_col_decl_scd_window("valid_to", "valid_to")
    expr = _flag_expr(col, frozenset(), None, _scd2_column_expr_sidecar())
    assert "version_end" in expr
    assert 'AS "valid_to"' in expr
    assert "TIMESTAMP" not in expr


def test_build_scd2_column_expr_flag_null_column() -> None:
    """null column produces CAST(NULL AS VARCHAR) expression."""
    col = _make_col_decl_null("placeholder")
    expr = _flag_expr(col, frozenset(), None, _scd2_column_expr_sidecar())
    assert "CAST(NULL AS VARCHAR)" in expr
    assert 'AS "placeholder"' in expr


# ---------------------------------------------------------------------------
# Test: SCD flag path CAST wrapping
# ---------------------------------------------------------------------------


def test_build_scd2_column_expr_flag_bigint_wraps_cast() -> None:
    """Tracked flag path reads the version's text as BIGINT, a text BIGINT
    cannot hold as NULL."""
    col = ColumnDecl(name="admission_count", **{"from": "prop__admission_count"})
    expr = _flag_expr(
        col, frozenset({"admission_count"}), None, _scd2_column_expr_sidecar()
    )
    # Projected from the derivation, not a correlated subquery (flag path)
    assert expr == (
        'TRY_CAST("_versions"."prop__admission_count" AS BIGINT) AS "admission_count"'
    )


def test_build_scd2_column_expr_flag_varchar_no_regression() -> None:
    """Tracked flag path with VARCHAR source projects the version's text
    itself."""
    col = ColumnDecl(name="status", **{"from": "prop__status"})
    expr = _flag_expr(col, frozenset({"status"}), None, _scd2_column_expr_sidecar())
    assert expr == '"_versions"."prop__status" AS "status"'


def test_build_scd2_column_expr_flag_boolean_wraps_cast() -> None:
    """Tracked flag path reads the version's text as BOOLEAN, a text BOOLEAN
    cannot hold as NULL."""
    col = ColumnDecl(name="referred", **{"from": "prop__surgical_referred"})
    expr = _flag_expr(
        col, frozenset({"surgical_referred"}), None, _scd2_column_expr_sidecar()
    )
    assert expr == (
        'TRY_CAST("_versions"."prop__surgical_referred" AS BOOLEAN) AS "referred"'
    )


def test_build_scd2_column_expr_flag_static_unchanged() -> None:
    """Static (not tracked) flag path reads from the reader records relation."""
    col = ColumnDecl(name="name", **{"from": "prop__name"})
    expr = _flag_expr(col, frozenset(), None, _scd2_column_expr_sidecar())
    # Static: direct projection from reader records relation, no tracked subquery
    assert "SELECT h.value" not in expr
    assert "_records" in expr
    assert 'AS "name"' in expr


# ---------------------------------------------------------------------------
# Test: per-record derived modes on type2 (Phase 2) — untracked sources only
# ---------------------------------------------------------------------------


def test_derived_date_parse_untracked_exports_date_constant_across_versions(
    tmp_path: Path,
) -> None:
    """derived: date_parse on an untracked VARCHAR prop exports a DATE
    column on a type2 dim, constant across one record's version rows."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES_WITH_DERIVED,
        patient_rows=[
            {
                **_patient_row("a001", 0, 10, 20, "Alice", "discharged", 2),
                **_DERIVED_SOURCE_VALUES,
            },
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "2"),
            _status("a001", 20, "discharged"),
        ],
    )
    table_decl = _make_scd2_table_decl_with(
        ColumnDecl(
            name="birth_date",
            derived=DerivedSpec(
                date_parse=DateParseSpec(
                    **{"from": "prop__birth_date", "format": "%Y-%m-%d"}
                )
            ),
        )
    )
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["birth_date"] == [date(1990, 5, 12), date(1990, 5, 12)]


def test_derived_date_parse_datetime_format_exports_timestamp_on_type2_dim(
    tmp_path: Path,
) -> None:
    """derived: date_parse with a datetime format exports TIMESTAMP on a
    type2 dim (composes Phase 1)."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES_WITH_DERIVED,
        patient_rows=[
            {
                **_patient_row("a001", 0, 10, 10, "Alice", "admitted", 1),
                **_DERIVED_SOURCE_VALUES,
            },
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "1"),
        ],
    )
    table_decl = _make_scd2_table_decl_with(
        ColumnDecl(
            name="admitted_ts",
            derived=DerivedSpec(
                date_parse=DateParseSpec(
                    **{
                        "from": "prop__admitted_at_str",
                        "format": "%Y-%m-%d %H:%M:%S",
                    }
                )
            ),
        )
    )
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["admitted_ts"][0] == datetime(2024, 6, 1, 8, 30, 0)


def test_derived_timestamp_elected_with_anchor_constant_across_versions(
    tmp_path: Path,
) -> None:
    """derived: timestamp on a structural instant (created_sim_time) with an
    anchor and an explicit election renders the elected type on every
    version row; identical value across versions."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES_WITH_DERIVED,
        patient_rows=[
            {
                **_patient_row(
                    "a001",
                    0,
                    3_600_000_000_000,
                    3_600_000_000_010,
                    "Alice",
                    "discharged",
                    2,
                ),
                **_DERIVED_SOURCE_VALUES,
            },
        ],
        history_rows=[
            _status("a001", 3_600_000_000_000, "admitted"),
            _admission("a001", 3_600_000_000_000, "2"),
            _status("a001", 3_600_000_000_010, "discharged"),
        ],
        slice_at=3_600_000_000_011,
    )
    table_decl = _make_scd2_table_decl_with(
        ColumnDecl(
            name="created_at",
            derived=DerivedSpec(
                timestamp=TimestampSpec(source="created_sim_time", **{"as": "date"})
            ),
        )
    )
    anchor = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2024-06-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _make_config(table_decl),
            anchor,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["created_at"] == [date(2024, 6, 1), date(2024, 6, 1)]


def test_derived_timestamp_default_unelected_no_anchor_renders_raw_ns(
    tmp_path: Path,
) -> None:
    """Default (unelected) derived: timestamp with no anchor renders the raw
    ns integer."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES_WITH_DERIVED,
        patient_rows=[
            {
                **_patient_row(
                    "a001",
                    0,
                    3_600_000_000_000,
                    3_600_000_000_000,
                    "Alice",
                    "admitted",
                    1,
                ),
                **_DERIVED_SOURCE_VALUES,
            },
        ],
        history_rows=[
            _status("a001", 3_600_000_000_000, "admitted"),
            _admission("a001", 3_600_000_000_000, "1"),
        ],
        slice_at=3_600_000_000_001,
    )
    table_decl = _make_scd2_table_decl_with(
        ColumnDecl(
            name="created_raw",
            derived=DerivedSpec(timestamp=TimestampSpec(source="created_sim_time")),
        )
    )
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["created_raw"] == [3_600_000_000_000]


def test_derived_value_map_untracked_exports_typed_case_constant_across_versions(
    tmp_path: Path,
) -> None:
    """derived: value_map on an untracked prop exports the typed CASE
    value, constant across versions."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES_WITH_DERIVED,
        patient_rows=[
            {
                **_patient_row("a001", 0, 10, 20, "Alice", "discharged", 2),
                **_DERIVED_SOURCE_VALUES,
            },
        ],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "2"),
            _status("a001", 20, "discharged"),
        ],
    )
    table_decl = _make_scd2_table_decl_with(
        ColumnDecl(
            name="region_code",
            derived=DerivedSpec(
                value_map=ValueMapSpec(
                    **{"from": "prop__region"}, map={"north": 1, "south": 2}
                )
            ),
        )
    )
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    rows = result.to_pydict()
    assert rows["region_code"] == [1, 1]


# ---------------------------------------------------------------------------
# Expression identity: type2 derived expr == records-grain builder output,
# modulo the grain alias (_records on both sides here).
# ---------------------------------------------------------------------------


def test_derived_timestamp_expression_identical_to_records_grain_builder() -> None:
    """The type2 derived: timestamp expression equals build_timestamp_expr's
    output, modulo the grain alias."""
    col = ColumnDecl(
        name="created_at",
        derived=DerivedSpec(
            timestamp=TimestampSpec(source="created_sim_time", **{"as": "date"})
        ),
    )
    anchor = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2024-06-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    scd2_expr = _flag_expr(col, frozenset(), anchor, _scd2_column_expr_sidecar())
    records_expr = build_timestamp_expr(col, anchor, '"_records"."created_sim_time"')
    assert scd2_expr == records_expr


def test_derived_date_parse_expression_identical_to_records_grain_builder() -> None:
    """The type2 derived: date_parse expression equals build_date_parse_expr's
    output, modulo the grain alias."""
    col = ColumnDecl(
        name="birth_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(
                **{"from": "prop__birth_date", "format": "%Y-%m-%d"}
            )
        ),
    )
    table_decl = _make_scd2_table_decl()
    scd2_expr = _flag_expr(col, frozenset(), None, _scd2_column_expr_sidecar())
    records_expr = build_date_parse_expr(
        col, '"_records"."prop__birth_date"', table_decl.name
    )
    assert scd2_expr == records_expr


def test_derived_value_map_expression_identical_to_records_grain_builder() -> None:
    """The type2 derived: value_map expression equals build_value_map_expr's
    output, modulo the grain alias."""
    col = ColumnDecl(
        name="region_code",
        derived=DerivedSpec(
            value_map=ValueMapSpec(
                **{"from": "prop__region"}, map={"north": 1, "south": 2}
            )
        ),
    )
    scd2_expr = _flag_expr(col, frozenset(), None, _scd2_column_expr_sidecar())
    records_expr = build_value_map_expr(
        col, '"_records"."prop__region"', source_col_type="VARCHAR"
    )
    assert scd2_expr == records_expr


def test_build_scd2_sql_flag_path_uses_cast_for_bigint(tmp_path: Path) -> None:
    """build_scd2_sql with BIGINT tracked column emits CAST(... AS BIGINT) in SQL."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[_patient_row("a001", 0, 10, 10, "Alice", "admitted", 1)],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "1"),
        ],
    )
    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

    sql = specs[0].sql
    # admission_count is BIGINT tracked → projected from derivation with CAST(... AS BIGINT)
    assert "prop__admission_count" in sql
    assert "AS BIGINT)" in sql


def test_scd2_bigint_column_execution_succeeds(tmp_path: Path) -> None:
    """SCD-2 query with BIGINT tracked column executes without error."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[_patient_row("a001", 0, 10, 20, "Alice", "discharged", 3)],
        history_rows=[
            _status("a001", 10, "admitted"),
            _status("a001", 20, "discharged"),
            history_row("patient", "a001", "admission_count", 10, "1"),
            history_row("patient", "a001", "admission_count", 20, "3"),
        ],
    )
    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        result = emit.query_typed(specs[0].sql, ()).data

    # Should produce rows without SQL type errors
    assert result.num_rows >= 1


def test_scd2_sql_embeds_versioned_intervals_derivation(tmp_path: Path) -> None:
    """Generated SQL embeds the versioned-intervals derivation (no raw FROM history)."""
    emit_dir = _build_scd2_emit(
        tmp_path,
        _PATIENT_PROPERTIES,
        patient_rows=[_patient_row("a001", 0, 10, 10, "Alice", "admitted", 1)],
        history_rows=[
            _status("a001", 10, "admitted"),
            _admission("a001", 10, "1"),
        ],
    )
    with open_emit(emit_dir) as emit:
        config = _make_config(_make_scd2_table_decl())
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )

    sql = specs[0].sql
    # The composed SQL must reference _versions (derivation alias) and _records
    # (records relation alias), not raw base-table reads authored by the format.
    assert "_versions" in sql
    assert "_records" in sql
    # version_start is the derivation's column name for the change point
    assert "version_start" in sql


# ---------------------------------------------------------------------------
# Identity siblings on a type2 dim over the spanning fixture's engine__queue:
# the tracked any-kind `prop__head` reads per version as its id (claim 41);
# a read of a tracked property's identity sibling is refused
# (Scd2TrackedSiblingRefused, claim 42)
# ---------------------------------------------------------------------------


def _queue_scd2_table_decl(extra_column: ColumnDecl | None = None) -> TableDecl:
    """A scd: type2 dim_queue over engine__queue projecting the tracked
    any-kind `prop__head`, plus `extra_column` when given."""
    columns = [
        ColumnDecl(name="queue_id", **{"from": "record_id"}),
        ColumnDecl(name="head", **{"from": "prop__head"}),
        ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
        ColumnDecl(name="valid_to", derived=DerivedSpec(scd_window="valid_to")),
    ]
    if extra_column is not None:
        columns.append(extra_column)
    return TableDecl(
        name="dim_queue",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="engine__queue"),
        key=["queue_id", "valid_from"],
        columns=columns,
    )


def _queue_scd2_rows(spanning_dir: Path, table_decl: TableDecl) -> list[dict]:
    """Export `table_decl` over the spanning fixture; its rows in
    (queue_id, valid_from) order."""
    with open_emit(spanning_dir) as emit:
        (spec,) = build_query_specs(
            emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        rows = emit.query_typed(spec.sql, ()).data.to_pylist()
    return sorted(rows, key=lambda row: (row["queue_id"], row["valid_from"]))


def test_tracked_any_kind_reference_reads_per_version_id(spanning_dir: Path) -> None:
    """Claim 41: a type2 dim over engine__queue projecting the tracked
    any-kind `prop__head` carries q02's head per version as the id part of
    its versioned `<kind>:<id>` value — NULL at q02's mint (10), then `o03`
    (20), then `k02` (60) — and each record's current version equals the
    records column."""
    rows = _queue_scd2_rows(spanning_dir, _queue_scd2_table_decl())
    with open_emit(spanning_dir) as emit:
        records = emit.query_typed(
            "SELECT record_id, prop__head FROM records__engine__queue", ()
        ).data.to_pylist()

    assert [row["head"] for row in rows if row["queue_id"] == "q02"] == [
        None,
        "o03",
        "k02",
    ]
    current = {row["queue_id"]: row["head"] for row in rows if row["valid_to"] is None}
    assert current == {row["record_id"]: row["prop__head"] for row in records}


@pytest.mark.parametrize(
    ("column", "source"),
    [
        (
            ColumnDecl(name="head_index", **{"from": "ref_index__head"}),
            "ref_index__head",
        ),
        (
            ColumnDecl(
                name="head_kind",
                derived=DerivedSpec(
                    value_map=ValueMapSpec(
                        **{"from": "ref_kind__head"},
                        map={"customer": "C", "order": "O"},
                    )
                ),
            ),
            "ref_kind__head",
        ),
        (
            ColumnDecl(
                name="head_date", date_ref=DateRefSpec(source="ref_index__head")
            ),
            "ref_index__head",
        ),
    ],
    ids=["from", "value_map", "date_ref"],
)
def test_tracked_sibling_read_refused_on_type2(
    spanning_dir: Path, column: ColumnDecl, source: str
) -> None:
    """Claim 42: on a type2 dim, `from: ref_index__head`, a `derived:
    value_map` over `ref_kind__head` and a `date_ref` over `ref_index__head`
    are each refused by resolve_table (Scd2TrackedSiblingRefused) before any
    SQL is built, naming the table, the column and the tracked `prop__head`
    with the remedy."""
    table_decl = _queue_scd2_table_decl(column)
    expected = (
        f"column '{column.name}' on table 'dim_queue': {source} is the identity"
        " sibling of tracked property 'prop__head' and has no per-version value"
        " on an scd: type2 table; project 'prop__head' here, or read"
        f" {source} on a type-1 dimension or a records fact"
    )
    with (
        open_emit(spanning_dir) as emit,
        pytest.raises(ExportError, match=re.escape(expected)),
    ):
        resolve_table(
            table_decl,
            _make_config(table_decl),
            emit.sidecar,
            discard_notice_sink,
            anchor=None,
            election=None,
        )


def test_constant_sibling_read_per_record_on_type2(spanning_dir: Path) -> None:
    """Claim 42: `ref_index__courier` on a type2 dim — its sibling
    `prop__courier` constant — is admitted and reads per record: every
    version of a queue carries its records row's value."""
    rows = _queue_scd2_rows(
        spanning_dir,
        _queue_scd2_table_decl(
            ColumnDecl(name="courier_index", **{"from": "ref_index__courier"})
        ),
    )
    with open_emit(spanning_dir) as emit:
        records = emit.query_typed(
            "SELECT record_id, ref_index__courier FROM records__engine__queue", ()
        ).data.to_pylist()

    by_record = {row["record_id"]: row["ref_index__courier"] for row in records}
    assert [row["queue_id"] for row in rows] == ["q01", "q02", "q02", "q02"]
    assert [row["courier_index"] for row in rows] == [
        by_record[row["queue_id"]] for row in rows
    ]


# ---------------------------------------------------------------------------
# Version boundaries are the projected tracked columns, over the
# security-logs-shaped emit: `host`'s lifecycle flips between changes of its
# tracked `os_version` (claims 72, 74)
# ---------------------------------------------------------------------------

_HOST_SOURCE_TABLE = "records__host"

_OS_VERSION_COLUMN = ColumnDecl(name="os_version", **{"from": "prop__os_version"})


def _lifecycle_emit(tmp_path: Path, records: int, flips: int, changes: int) -> Path:
    """Write the security-logs-shaped emit under `tmp_path`; its directory."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_lifecycle_dimension_emit(emit_dir, records, flips, changes)
    return emit_dir


def _host_scd2_table_decl(*columns: ColumnDecl, name: str = "dim_host") -> TableDecl:
    """A scd: type2 table over `host`: its id, `columns`, and the window."""
    return TableDecl(
        name=name,
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="host"),
        key=["host_id", "valid_from"],
        columns=[
            ColumnDecl(name="host_id", **{"from": "record_id"}),
            *columns,
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(name="valid_to", derived=DerivedSpec(scd_window="valid_to")),
        ],
    )


def _host_versions(emit_dir: Path, table_decl: TableDecl) -> dict[str, list[dict]]:
    """Export `table_decl` (raw sim-time window); each host's versions by valid_from."""
    with open_emit(emit_dir) as emit:
        (spec,) = build_query_specs(
            emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        rows = emit.query_typed(spec.sql, ()).data.to_pylist()
    by_host: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda row: (row["host_id"], row["valid_from"])):
        by_host.setdefault(row["host_id"], []).append(row)
    return by_host


def _version_starts(by_host: dict[str, list[dict]]) -> dict[str, list[int]]:
    """Each host's version starts (valid_from) in order."""
    return {
        host: [row["valid_from"] for row in versions]
        for host, versions in by_host.items()
    }


def _whole_tracked_set_ratio(emit_dir: Path, kind: str) -> float:
    """Versions per record the derivation composes over `kind`'s whole tracked set
    (read from the sidecar)."""
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        whole = frozenset(
            spec.name[len("prop__") :]
            for spec in sidecar.columns(f"records__{kind}")
            if spec.history_tracked is True and spec.name.startswith("prop__")
        )
        sql = build_versioned_intervals_sql(
            sidecar, "trunk", kind, whole, {}, reconcile_at=None
        )
        ((versions, records),) = emit.query(
            f"SELECT count(*), count(DISTINCT record_id) FROM ({sql})", ()
        )
    return float(versions / records)


def _init_export_ratio(emit_dir: Path, root: Path, table: str) -> float:
    """Export `init`'s proposal unedited to DuckDB; `table`'s versions per record."""
    with open_emit(emit_dir) as emit:
        proposal = generate_init_config(emit, discard_notice_sink)
    config_path = root / "dimensional.yaml"
    config_path.write_text(proposal, encoding="utf-8")
    db_path = root / "out.duckdb"
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            load_export_config(config_path),
            db_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    (decl,) = (
        t
        for t in yaml.safe_load(proposal)["dimensional"]["tables"]
        if t["name"] == table
    )
    with duckdb.connect(str(db_path), read_only=True) as con:
        row = con.execute(
            f'SELECT count(*), count(DISTINCT "{decl["key"][0]}") FROM "{table}"'
        ).fetchone()
    assert row is not None
    return float(row[0] / row[1])


def test_projected_tracked_column_sets_the_only_boundaries(tmp_path: Path) -> None:
    """Claim 72: projecting `os_version` only, each host holds 3 versions,
    starting at 0 and at the two change instants; none starts at a flip."""
    emit_dir = _lifecycle_emit(tmp_path, 3, 6, 2)
    starts = _version_starts(
        _host_versions(emit_dir, _host_scd2_table_decl(_OS_VERSION_COLUMN))
    )

    expected = [0, *change_instants(6, 2)]
    assert starts == {host: expected for host in ("h000", "h001", "h002")}
    assert not set(expected) & set(flip_instants(6))


def test_projected_lifecycle_column_versions_only_at_flips(tmp_path: Path) -> None:
    """Claim 72: projecting `state__posture` only, each host versions at 0 and
    at each flip (7 versions), and none at an `os_version` change."""
    emit_dir = _lifecycle_emit(tmp_path, 3, 6, 2)
    starts = _version_starts(
        _host_versions(
            emit_dir,
            _host_scd2_table_decl(
                ColumnDecl(name="posture", **{"from": "prop__state__posture"})
            ),
        )
    )

    expected = [0, *flip_instants(6)]
    assert starts == {host: expected for host in ("h000", "h001", "h002")}
    assert not set(expected) & set(change_instants(6, 2))


def test_value_map_rendering_projects_its_tracked_source(tmp_path: Path) -> None:
    """Claim 72: `os_version` projected only through `derived: value_map`
    counts as projected — the same 3 versions per host."""
    emit_dir = _lifecycle_emit(tmp_path, 3, 6, 2)
    rendered = ColumnDecl(
        name="os_major",
        derived=DerivedSpec(
            value_map=ValueMapSpec(
                **{"from": "prop__os_version"},
                map={"build-0": 0, "build-1": 1, "build-2": 2},
            )
        ),
    )
    by_host = _host_versions(emit_dir, _host_scd2_table_decl(rendered))

    expected = [0, *change_instants(6, 2)]
    assert _version_starts(by_host) == {
        host: expected for host in ("h000", "h001", "h002")
    }
    assert [row["os_major"] for row in by_host["h000"]] == [0, 1, 2]


def test_init_type2_proposal_versions_per_record_vs_whole_tracked_set(
    tmp_path: Path,
) -> None:
    """Claim 72, the measure: on (120, 60, 2), `init`'s proposal exported
    unedited gives `dim_host` 3.00 versions per record; the derivation composed
    over the kind's whole tracked set gives 63.00 on the same emit."""
    emit_dir = _lifecycle_emit(tmp_path, 120, 60, 2)

    assert round(_init_export_ratio(emit_dir, tmp_path, "dim_host"), 2) == 3.00
    assert round(_whole_tracked_set_ratio(emit_dir, "host"), 2) == 63.00


def test_consecutive_versions_differ_in_projected_tracked_value(
    tmp_path: Path,
) -> None:
    """Claim 74: on the security-logs emit, no two consecutive versions of one
    host (by valid_from) carry the same `os_version`."""
    emit_dir = _lifecycle_emit(tmp_path, 3, 6, 2)
    by_host = _host_versions(
        emit_dir,
        _host_scd2_table_decl(
            ColumnDecl(name="origin", **{"from": "origin"}), _OS_VERSION_COLUMN
        ),
    )

    for versions in by_host.values():
        values = [row["os_version"] for row in versions]
        assert all(prev != curr for prev, curr in zip(values, values[1:]))


def test_projected_tracked_props_reads_carried_tracked_sources(tmp_path: Path) -> None:
    """projected_tracked_props returns {os_version} for a table carrying
    `prop__os_version`, ignoring a `state` selector on tracked `posture`,
    a bound-shape `date_ref` and a `null` column."""
    emit_dir = _lifecycle_emit(tmp_path, 1, 2, 1)
    decl = _host_scd2_table_decl(
        _OS_VERSION_COLUMN,
        ColumnDecl(
            name="valid_from_key", date_ref=DateRefSpec(scd_window="valid_from")
        ),
        ColumnDecl(name="placeholder", null=True),
    )
    filtered = decl.model_copy(
        update={
            "source": SourceDecl(
                grain="records", kind="host", state={"posture": "clean"}
            )
        }
    )
    with open_emit(emit_dir) as emit:
        assert projected_tracked_props(
            filtered, emit.sidecar, _HOST_SOURCE_TABLE
        ) == frozenset({"os_version"})
        assert (
            projected_tracked_props(
                _host_scd2_table_decl(), emit.sidecar, _HOST_SOURCE_TABLE
            )
            == frozenset()
        )


# ---------------------------------------------------------------------------
# The any-kind merge: a version whose any-kind reference names the previous
# version's id in another kind, every other projected tracked value equal, is
# merged into it (claims 73, 74); and the type2 table over the truncated tape
# at a horizon is the full export's versions up to it (claim 76)
# ---------------------------------------------------------------------------

_QUEUE_HEAD_COLUMN = ColumnDecl(name="head", **{"from": "prop__head"})
_QUEUE_DEPTH_COLUMN = ColumnDecl(name="depth", **{"from": "prop__depth"})


def _any_kind_emit(tmp_path: Path) -> Path:
    """Write the any-kind same-id emit under `tmp_path`; its directory."""
    emit_dir = tmp_path / "any_kind_emit"
    emit_dir.mkdir()
    write_any_kind_same_id_emit(emit_dir)
    return emit_dir


def _same_id_queue_table_decl(*columns: ColumnDecl) -> TableDecl:
    """A scd: type2 dim_queue over engine__queue: its id, `columns`, the window."""
    return TableDecl(
        name="dim_queue",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="engine__queue"),
        key=["queue_id", "valid_from"],
        columns=[
            ColumnDecl(name="queue_id", **{"from": "record_id"}),
            *columns,
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(name="valid_to", derived=DerivedSpec(scd_window="valid_to")),
        ],
    )


def _scd2_versions_at(
    emit_dir: Path, table_decl: TableDecl, at: int | None
) -> dict[str, list[dict]]:
    """Compile `table_decl` (raw sim-time window) over the full emit, or over
    the truncated tape at `at` (as claim 22's test compiles); each record's
    versions by valid_from, keyed by the table's first key column."""
    record_key = table_decl.key[0]
    with open_emit(emit_dir) as emit:
        if at is None:
            compiled_emit, base_relations = emit, None
        else:
            tape = open_truncated_tape(
                emit.sidecar, require_single_branch(emit.sidecar), at
            )
            emit.register_staged(tape.staged)
            compiled_emit = emit.with_sidecar(tape.sidecar)
            base_relations = tape.base_relations
        (spec,) = build_query_specs(
            compiled_emit,
            _make_config(table_decl),
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=base_relations,
            tables=None,
        )
        rows = compiled_emit.query_typed(spec.sql, ()).data.to_pylist()
    by_record: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda row: (row[record_key], row["valid_from"])):
        by_record.setdefault(row[record_key], []).append(row)
    return by_record


def test_any_kind_repeated_id_merges_its_version(tmp_path: Path) -> None:
    """Claim 73: projecting `head` and `depth`, q01's 20 s version (`head`
    `customer:x1` after `order:x1`, `depth` unchanged) is merged: versions at
    0, 10 s, 30 s with valid_to 10 s, 30 s, NULL and `head` NULL, x1, x2; q02,
    whose `depth` changes at 20 s, keeps it (0, 10 s, 20 s, 30 s)."""
    by_queue = _scd2_versions_at(
        _any_kind_emit(tmp_path),
        _same_id_queue_table_decl(_QUEUE_HEAD_COLUMN, _QUEUE_DEPTH_COLUMN),
        None,
    )

    q01 = by_queue["q01"]
    assert [row["valid_from"] for row in q01] == [0, 10 * SECOND_NS, 30 * SECOND_NS]
    assert [row["valid_to"] for row in q01] == [10 * SECOND_NS, 30 * SECOND_NS, None]
    assert [row["head"] for row in q01] == [None, "x1", "x2"]
    assert [row["valid_from"] for row in by_queue["q02"]] == [
        0,
        10 * SECOND_NS,
        20 * SECOND_NS,
        30 * SECOND_NS,
    ]


def test_any_kind_head_alone_merges_on_every_queue(tmp_path: Path) -> None:
    """Claim 73: projecting `head` alone, both queues merge their 20 s
    version — q02's `depth` change no longer sets a boundary."""
    by_queue = _scd2_versions_at(
        _any_kind_emit(tmp_path), _same_id_queue_table_decl(_QUEUE_HEAD_COLUMN), None
    )

    expected = [0, 10 * SECOND_NS, 30 * SECOND_NS]
    assert _version_starts(by_queue) == {"q01": expected, "q02": expected}


def test_any_kind_consecutive_versions_differ_in_projected_values(
    tmp_path: Path,
) -> None:
    """Claim 74: on the any-kind emit, no two consecutive versions of one
    queue carry the same (`head`, `depth`)."""
    by_queue = _scd2_versions_at(
        _any_kind_emit(tmp_path),
        _same_id_queue_table_decl(_QUEUE_HEAD_COLUMN, _QUEUE_DEPTH_COLUMN),
        None,
    )

    for versions in by_queue.values():
        values = [(row["head"], row["depth"]) for row in versions]
        assert all(prev != curr for prev, curr in zip(values, values[1:]))


def test_merge_composed_without_any_kind_reference(tmp_path: Path) -> None:
    """The merge is composed on every type-2 table that tracks a property:
    the security-logs table projecting `os_version` (no any-kind reference)
    reads the merged per-row derivation the one-shot composes (reconciled at
    the branch `slice_at`), and its rows are phase 1's (0 and the change
    instants, build-0..build-2)."""
    # Flipped (spec sprint decision 5): without the merge on every tracked
    # type-2 table, an exact duplicate history tick would add a version.
    emit_dir = _lifecycle_emit(tmp_path, 3, 6, 2)
    decl = _host_scd2_table_decl(_OS_VERSION_COLUMN)
    tracked = frozenset({"os_version"})
    with open_emit(emit_dir) as emit:
        slice_at = branch_slice_at(emit.sidecar, "trunk")
        sql = build_scd2_sql(
            decl, _HOST_SOURCE_TABLE, emit.sidecar, None, "trunk", reconcile_at=slice_at
        )
        merged = build_scd2_merge_sql(
            build_versioned_intervals_sql(
                emit.sidecar, "trunk", "host", tracked, {}, reconcile_at=slice_at
            ),
            tracked,
            emit.sidecar,
            _HOST_SOURCE_TABLE,
            kept_keys={},
        )
    assert f'FROM ({merged}) AS "_versions"' in sql

    by_host = _host_versions(emit_dir, decl)
    expected = [0, *change_instants(6, 2)]
    assert _version_starts(by_host) == {
        host: expected for host in ("h000", "h001", "h002")
    }
    assert all(
        [row["os_version"] for row in versions] == ["build-0", "build-1", "build-2"]
        for versions in by_host.values()
    )


def _sorted_rows(emit: Emit, sql: str) -> list[dict[str, object]]:
    """`sql`'s rows as dicts, sorted by their items' text."""
    return sorted(emit.query_typed(sql, ()).data.to_pylist(), key=lambda row: str(row))


def test_merge_drops_nothing_on_a_clean_emit(spanning_dir: Path) -> None:
    """On the conformant spanning fixture the merge drops no version: for
    every kind, over its tracked properties other than any-kind references
    (whose repeated id in another kind is the one repeat a conformant emit
    has), the merged versions equal the unmerged per-row derivation's, the
    relation the one-shot merges (reconciled at the branch `slice_at`)."""
    compared = 0
    with open_emit(spanning_dir) as emit:
        sidecar = emit.sidecar
        slice_at = branch_slice_at(sidecar, "trunk")
        for kind in sidecar.record_kinds():
            table = f"records__{kind}"
            tracked = frozenset(
                c.name.removeprefix("prop__")
                for c in sidecar.columns(table)
                if c.name.startswith("prop__")
                and c.history_tracked is True
                and c.references_kind_column is None
            )
            if not tracked:
                continue
            derivation = build_versioned_intervals_sql(
                sidecar, "trunk", kind, tracked, {}, reconcile_at=slice_at
            )
            merged = build_scd2_merge_sql(
                derivation, tracked, sidecar, table, kept_keys={}
            )
            assert _sorted_rows(emit, merged) == _sorted_rows(emit, derivation), kind
            compared += 1
    assert compared > 1


def _versions_up_to(full: dict[str, list[dict]], at: int) -> dict[str, list[dict]]:
    """The full export's versions with valid_from <= `at`, each record's last
    left open (valid_to NULL)."""
    expected: dict[str, list[dict]] = {}
    for record, versions in full.items():
        kept = [dict(row) for row in versions if row["valid_from"] <= at]
        if kept:
            kept[-1]["valid_to"] = None
            expected[record] = kept
    return expected


@pytest.mark.parametrize(
    ("emit_name", "columns", "horizon"),
    [
        ("lifecycle", (_OS_VERSION_COLUMN,), 20 * SECOND_NS),
        ("lifecycle", (_OS_VERSION_COLUMN,), 40 * SECOND_NS),
        ("any_kind", (_QUEUE_HEAD_COLUMN, _QUEUE_DEPTH_COLUMN), 15 * SECOND_NS),
        ("any_kind", (_QUEUE_HEAD_COLUMN, _QUEUE_DEPTH_COLUMN), 25 * SECOND_NS),
    ],
)
def test_type2_over_truncated_tape_is_full_export_up_to_horizon(
    tmp_path: Path, emit_name: str, columns: tuple[ColumnDecl, ...], horizon: int
) -> None:
    """Claim 76: the type2 table compiled over the truncated tape at T holds
    exactly the full export's versions with valid_from <= T — the same
    valid_froms and values — with valid_to NULL on each record's last. Horizons
    fall between changes (20 s, 40 s on the security-logs emit; 15 s on the
    any-kind emit) and just after a merged instant (25 s, after q01's 20 s)."""
    if emit_name == "lifecycle":
        emit_dir = _lifecycle_emit(tmp_path, 3, 6, 2)
        decl = _host_scd2_table_decl(*columns)
    else:
        emit_dir = _any_kind_emit(tmp_path)
        decl = _same_id_queue_table_decl(*columns)

    full = _scd2_versions_at(emit_dir, decl, None)
    truncated = _scd2_versions_at(emit_dir, decl, horizon)

    assert truncated == _versions_up_to(full, horizon)
    assert any(
        len(versions) < len(full[record]) for record, versions in truncated.items()
    )
