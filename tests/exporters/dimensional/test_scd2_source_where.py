"""Regression tests for three dimensional-exporter fixes.

1. SCD-2 builders honor table_decl.source.where: a column-restricted
   scd: type2 dim contains only the matching records' rows.
2. Scd2ColumnModeSupported: resolve_table rejects column modes the type2
   build does not define (fk, correlation, derived: ordinal / elapsed)
   instead of rendering them as silent NULLs, while admitting the pure
   per-version value renderings timestamp / date_parse / value_map / decimal
   / json_precision.
3. Windowed fact export fails fast when no output column projects the grain's
   window key, instead of falling back to the raw key name.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _support.conformant import assert_conformant
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge.config.models import (
    ColumnDecl,
    DateParseSpec,
    DateRefSpec,
    DecimalSpec,
    DerivedSpec,
    DimensionalConfig,
    ElapsedSpec,
    FkClause,
    JsonPrecisionSpec,
    OrdinalSpec,
    SourceDecl,
    TableDecl,
    TimestampSpec,
    ValueMapSpec,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.validation import (
    check_scd2_column_mode_supported,
)
from fabulexa_forge.reader.emit import open_emit

# ---------------------------------------------------------------------------
# Emit: person type, restrictable by `where` on its prop__person_type column
# ---------------------------------------------------------------------------

_PERSON = TypeDecl(
    name="person",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
        prop_column(
            "prop__person_type",
            "VARCHAR",
            history_tracked=False,
            temporal_class="constant",
        ),
    ),
)

_BRANCHES = [
    {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""}
]


def _person_row(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    name: str,
    status: str,
    person_type: str,
) -> dict[str, object]:
    """One listed person row; its first status history row is the creation
    seed at `created`."""
    return {
        **structural_row(
            record_id, record_index, created, last_mutation, "listed", None
        ),
        "prop__name": name,
        "prop__status": status,
        "prop__person_type": person_type,
    }


def _build_split_emit(tmp_path: Path) -> Path:
    """Emit with a patient (a001, 2 status versions) and a staff (s001, 1);
    asserted to pass C1–C20."""
    write_emit(
        tmp_path,
        types=[_PERSON],
        rows={
            "records__person": [
                _person_row("a001", 0, 10, 20, "Alice", "discharged", "patient"),
                _person_row("s001", 1, 15, 15, "Sam", "active", "staff"),
            ],
            "history": [
                history_row("person", "a001", "status", 10, "admitted"),
                history_row("person", "a001", "status", 20, "discharged"),
                history_row("person", "s001", "status", 15, "active"),
            ],
        },
        branches=_BRANCHES,
    )
    assert_conformant(tmp_path)
    return tmp_path


def _build_three_category_emit(tmp_path: Path) -> Path:
    """Emit with three person_type values: patient (2 versions), staff (1),
    visitor (1) — for list-`where` semi-join restriction tests; asserted to
    pass C1–C20."""
    write_emit(
        tmp_path,
        types=[_PERSON],
        rows={
            "records__person": [
                _person_row("a001", 0, 10, 20, "Alice", "discharged", "patient"),
                _person_row("s001", 1, 15, 15, "Sam", "active", "staff"),
                _person_row("v001", 2, 5, 5, "Vic", "browsing", "visitor"),
            ],
            "history": [
                history_row("person", "a001", "status", 10, "admitted"),
                history_row("person", "a001", "status", 20, "discharged"),
                history_row("person", "s001", "status", 15, "active"),
                history_row("person", "v001", "status", 5, "browsing"),
            ],
        },
        branches=_BRANCHES,
    )
    assert_conformant(tmp_path)
    return tmp_path


def _make_scd2_decl(
    where: dict[str, str | list[str]] | None,
    extra_columns: list[ColumnDecl] | None = None,
) -> TableDecl:
    """A dim_patient scd: type2 decl, optionally column-restricted by `where`."""
    return TableDecl(
        name="dim_patient",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="person", where=where),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="name", **{"from": "prop__name"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            ColumnDecl(name="valid_to", derived=DerivedSpec(scd_window="valid_to")),
        ]
        + (extra_columns or []),
    )


# ---------------------------------------------------------------------------
# SCD-2 honors source.where
# ---------------------------------------------------------------------------


def test_scd2_full_export_honors_source_where(tmp_path: Path) -> None:
    """A column-restricted (`where`) type2 dim contains only the matching records."""
    emit_dir = _build_split_emit(tmp_path)
    config = DimensionalConfig(
        tables=[_make_scd2_decl({"prop__person_type": "patient"})]
    )
    with open_emit(emit_dir) as emit:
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
    # Only a001 (patient): 2 versions. s001 (staff) must be absent.
    assert result.num_rows == 2
    assert set(rows["id"]) == {"a001"}
    assert rows["name"] == ["Alice", "Alice"]
    assert rows["status"] == ["admitted", "discharged"]


def test_scd2_full_export_without_where_keeps_every_record(tmp_path: Path) -> None:
    """No `where`: every record's versions appear (contrast case)."""
    emit_dir = _build_split_emit(tmp_path)
    config = DimensionalConfig(tables=[_make_scd2_decl(None)])
    with open_emit(emit_dir) as emit:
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
    assert result.num_rows == 3
    assert set(rows["id"]) == {"a001", "s001"}


def test_scd2_full_export_honors_list_where(tmp_path: Path) -> None:
    """A list `where` on a column restricts to the listed values.

    The versioned-intervals semi-join composed from a two-value list matches
    exactly patient + staff rows, excluding visitor.
    """
    emit_dir = _build_three_category_emit(tmp_path)
    config = DimensionalConfig(
        tables=[_make_scd2_decl({"prop__person_type": ["patient", "staff"]})]
    )
    with open_emit(emit_dir) as emit:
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
    # a001 (patient): 2 versions; s001 (staff): 1 version. v001 (visitor) absent.
    assert result.num_rows == 3
    assert set(rows["id"]) == {"a001", "s001"}


# ---------------------------------------------------------------------------
# Scd2ColumnModeSupported: unimplemented modes rejected at validate time
# ---------------------------------------------------------------------------


def _type2_decl_with(col_decl: ColumnDecl) -> TableDecl:
    return TableDecl(
        name="dim_patient",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="person"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            col_decl,
        ],
    )


_UNSUPPORTED_MODE_COLUMNS: list[ColumnDecl] = [
    ColumnDecl(name="hospital_id", fk=FkClause(to="dim_hospital", via="reference")),
    ColumnDecl(name="link_id", correlation="prop__link_id"),
    ColumnDecl(
        name="row_num",
        derived=DerivedSpec(
            ordinal=OrdinalSpec(partition_by="id", order_by="valid_from")
        ),
    ),
    ColumnDecl(
        name="wait_minutes",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on="id",
                other_where={"status": "admitted"},
                start_source="last_mutation_sim_time",
                end_source="last_mutation_sim_time",
                unit="minutes",
            )
        ),
    ),
]


@pytest.mark.parametrize(
    "col_decl",
    _UNSUPPORTED_MODE_COLUMNS,
    ids=["fk", "correlation", "ordinal", "elapsed"],
)
def test_scd2_unsupported_column_mode_raises(col_decl: ColumnDecl) -> None:
    """Every mode the type2 builder does not implement raises at validate time."""
    table_decl = _type2_decl_with(col_decl)
    with pytest.raises(ExportError, match="not supported on an scd: type2 table"):
        check_scd2_column_mode_supported(col_decl, table_decl)


_SUPPORTED_MODE_COLUMNS: list[ColumnDecl] = [
    ColumnDecl(name="status", **{"from": "prop__status"}),
    ColumnDecl(name="placeholder", null=True),
    ColumnDecl(name="valid_to", derived=DerivedSpec(scd_window="valid_to")),
    ColumnDecl(
        name="mutated_at",
        derived=DerivedSpec(timestamp=TimestampSpec(source="last_mutation_sim_time")),
    ),
    ColumnDecl(
        name="birth_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(**{"from": "prop__dob", "format": "%Y-%m-%d"})
        ),
    ),
    ColumnDecl(
        name="status_code",
        derived=DerivedSpec(
            value_map=ValueMapSpec(**{"from": "prop__status"}, map={"admitted": 1})
        ),
    ),
    ColumnDecl(
        name="score",
        derived=DerivedSpec(
            decimal=DecimalSpec(**{"from": "prop__score"}, **{"as": (4, 3)})
        ),
    ),
    ColumnDecl(
        name="payload",
        derived=DerivedSpec(
            json_precision=JsonPrecisionSpec(
                **{"from": "prop__payload"}, leaves={"amount": 2}
            )
        ),
    ),
    ColumnDecl(
        name="birth_date_key",
        date_ref=DateRefSpec(**{"from": "prop__name"}, format="%Y-%m-%d"),
    ),
]


@pytest.mark.parametrize(
    "col_decl",
    _SUPPORTED_MODE_COLUMNS,
    ids=[
        "from",
        "null",
        "scd_window",
        "timestamp",
        "date_parse",
        "value_map",
        "decimal",
        "json_precision",
        "date_ref",
    ],
)
def test_scd2_supported_column_modes_pass(col_decl: ColumnDecl) -> None:
    """from/null/derived: scd_window and every value rendering
    (timestamp/date_parse/value_map/decimal/json_precision) stay supported
    on type2 — mode-gate only; the source-column-type gates
    (DecimalSourceIsDouble, JsonPrecisionSourceIsVarchar, ...) are separate
    checks run by resolve_table."""
    check_scd2_column_mode_supported(col_decl, _type2_decl_with(col_decl))


def test_non_type2_table_exempt_from_mode_gate() -> None:
    """The gate applies only to scd: type2 tables."""
    col_decl = ColumnDecl(
        name="mutated_at",
        derived=DerivedSpec(timestamp=TimestampSpec(source="last_mutation_sim_time")),
    )
    fact_decl = TableDecl(
        name="fact_person",
        role="fact",
        source=SourceDecl(grain="records", kind="person"),
        key=["id"],
        columns=[ColumnDecl(name="id", **{"from": "record_id"}), col_decl],
    )
    # Should not raise
    check_scd2_column_mode_supported(col_decl, fact_decl)


def test_scd2_unsupported_mode_rejected_via_build_query_specs(tmp_path: Path) -> None:
    """The gate is wired into resolve_table: build_query_specs rejects it."""
    emit_dir = _build_split_emit(tmp_path)
    ordinal_col = ColumnDecl(
        name="row_num",
        derived=DerivedSpec(
            ordinal=OrdinalSpec(partition_by="id", order_by="valid_from")
        ),
    )
    config = DimensionalConfig(
        tables=[_make_scd2_decl(None, extra_columns=[ordinal_col])]
    )
    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportError, match="not supported on an scd: type2 table"):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                tables=None,
            )


# ---------------------------------------------------------------------------
# Windowed fact: missing window-key projection fails fast
# ---------------------------------------------------------------------------
