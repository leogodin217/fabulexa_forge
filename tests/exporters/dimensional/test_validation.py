"""Tests for dimensional exporter business rules.

Each test verifies one business rule raises ExportError with the documented
message.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    enum_options,
    identity_column,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import constant_property

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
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
    ScdWindowSpec,
    SourceDecl,
    TableDecl,
    TimestampSpec,
)
from fabulexa_forge.errors import (
    DateParseSourceColumn,
    DecimalSourceIsDouble,
    ExportError,
    JsonPrecisionSourceIsVarchar,
    PredicateValueOutsideDomain,
    StateColumnAsWhereKey,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.dimensional.validation import (
    _grain_projectable_surface,
    _resolve_source_table_name,
    check_date_parse_source_column,
    check_date_ref_window_bound_on_scd2,
    check_decimal_source_column,
    check_excluded_kind_not_sourced,
    check_excluded_table_not_sourced,
    check_json_precision_source_column,
    check_key_columns_declared,
    check_ordinal_refs_siblings,
    check_projection_column_exists,
    check_reserved_table_name,
    check_scd2_column_mode_supported,
    check_scd2_needs_history,
    check_slice_only_column_reads,
    check_slice_only_where_keys,
    check_source_selection,
    check_source_table_exists,
    check_source_where_values,
    check_temporal_render_requires_anchor,
    check_timestamp_source_available,
    resolve_table,
)
from fabulexa_forge.exporters.slice_only import slice_only_refusal_message
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar


def _make_table_decl(
    name: str = "t",
    grain: str = "records",
    kind: str = "customer",
    *,
    columns: list[ColumnDecl] | None = None,
    key: list[str] | None = None,
    source_kwargs: dict[str, object] | None = None,
) -> TableDecl:
    """Build a minimal TableDecl for testing."""
    if columns is None:
        columns = [ColumnDecl(name="id", **{"from": "record_id"})]
    if key is None:
        key = ["id"]
    src_kwargs: dict[str, object] = {"grain": grain, "kind": kind}
    if grain in ("history_point", "history_interval"):
        src_kwargs["property"] = "state__loyalty"
    if grain == "membership":
        src_kwargs["property"] = "team_members"
    if source_kwargs:
        src_kwargs.update(source_kwargs)
    return TableDecl(
        name=name,
        role="dim",
        scd="type1",
        source=SourceDecl(**src_kwargs),  # type: ignore[arg-type]
        key=key,
        columns=columns,
    )


def _surface(tbl: TableDecl, sidecar: Sidecar) -> frozenset[str]:
    """The projectable surface of `tbl`'s grain source."""
    return _grain_projectable_surface(
        tbl.source, sidecar, _resolve_source_table_name(tbl.source)
    )


# ---------------------------------------------------------------------------
# SourceTableExists
# ---------------------------------------------------------------------------


def test_source_table_exists_records(spanning_dir: Path) -> None:
    """Known records kind resolves without error."""
    with open_emit(spanning_dir) as emit:
        name = check_source_table_exists(_make_table_decl(), emit.sidecar)
    assert name == "records__customer"


def test_source_table_exists_history(spanning_dir: Path) -> None:
    """history_point grain resolves to 'history'."""
    tbl = _make_table_decl(grain="history_point")
    with open_emit(spanning_dir) as emit:
        name = check_source_table_exists(tbl, emit.sidecar)
    assert name == "history"


def test_source_table_not_found(spanning_dir: Path) -> None:
    """Unknown kind raises ExportError with kind and grain in message."""
    with open_emit(spanning_dir) as emit:
        with pytest.raises(ExportError, match="unknown_kind"):
            check_source_table_exists(
                _make_table_decl(kind="unknown_kind"), emit.sidecar
            )


# ---------------------------------------------------------------------------
# KeyColumnsDeclared
# ---------------------------------------------------------------------------


def test_key_columns_declared_passes() -> None:
    """All key columns declared in columns list passes."""
    decl = _make_table_decl(key=["id"])
    check_key_columns_declared(decl)  # must not raise


def test_key_columns_undeclared_raises() -> None:
    """Key naming undeclared column raises ExportError."""
    decl = _make_table_decl(key=["id", "missing_col"])
    with pytest.raises(ExportError, match="missing_col"):
        check_key_columns_declared(decl)


# ---------------------------------------------------------------------------
# ProjectionColumnExists
# ---------------------------------------------------------------------------


def test_projection_from_valid(spanning_dir: Path) -> None:
    """from: naming a valid surface column does not raise."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(name="id", **{"from": "record_id"})
        tbl = _make_table_decl(columns=[col])
        surface = _surface(tbl, emit.sidecar)
        check_projection_column_exists(col, tbl, surface)  # must not raise


def test_projection_from_missing_raises(spanning_dir: Path) -> None:
    """from: naming absent column raises ExportError."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(name="x", **{"from": "nonexistent_column"})
        tbl = _make_table_decl(columns=[col], key=["x"])
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="nonexistent_column"):
            check_projection_column_exists(col, tbl, surface)


def test_value_map_from_missing_raises(spanning_dir: Path) -> None:
    """derived.value_map.from naming absent column raises ExportError."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="x",
            derived=DerivedSpec(value_map={"from": "ghost_col", "map": {"a": 1}}),
        )
        tbl = _make_table_decl(columns=[col], key=["x"])
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="ghost_col"):
            check_projection_column_exists(col, tbl, surface)


def test_decimal_from_missing_raises(spanning_dir: Path) -> None:
    """derived.decimal.from naming absent column raises ExportError."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="x",
            derived=DerivedSpec(
                decimal=DecimalSpec(**{"from": "ghost_col", "as": [4, 3]})
            ),
        )
        tbl = _make_table_decl(columns=[col], key=["x"])
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="ghost_col"):
            check_projection_column_exists(col, tbl, surface)


def test_json_precision_from_missing_raises(spanning_dir: Path) -> None:
    """derived.json_precision.from naming absent column raises ExportError."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="x",
            derived=DerivedSpec(
                json_precision=JsonPrecisionSpec(
                    **{"from": "ghost_col", "leaves": {"discount": 2}}
                )
            ),
        )
        tbl = _make_table_decl(columns=[col], key=["x"])
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="ghost_col"):
            check_projection_column_exists(col, tbl, surface)


# ---------------------------------------------------------------------------
# OrdinalRefsSiblings
# ---------------------------------------------------------------------------


def test_ordinal_refs_siblings_passes() -> None:
    """ordinal referencing declared siblings does not raise."""
    id_col = ColumnDecl(name="id", **{"from": "record_id"})
    ts_col = ColumnDecl(name="ts", **{"from": "last_mutation_sim_time"})
    ordinal_col = ColumnDecl(
        name="rank",
        derived=DerivedSpec(ordinal=OrdinalSpec(partition_by="id", order_by="ts")),
    )
    tbl = _make_table_decl(columns=[id_col, ts_col, ordinal_col], key=["id"])
    check_ordinal_refs_siblings(ordinal_col, tbl)  # must not raise


def test_ordinal_refs_undeclared_raises() -> None:
    """ordinal referencing an undeclared column raises ExportError."""
    id_col = ColumnDecl(name="id", **{"from": "record_id"})
    ordinal_col = ColumnDecl(
        name="rank",
        derived=DerivedSpec(ordinal=OrdinalSpec(partition_by="id", order_by="missing")),
    )
    tbl = _make_table_decl(columns=[id_col, ordinal_col], key=["id"])
    with pytest.raises(ExportError, match="missing"):
        check_ordinal_refs_siblings(ordinal_col, tbl)


# ---------------------------------------------------------------------------
# TimestampSourceAvailable
# ---------------------------------------------------------------------------


def test_timestamp_source_sim_time_on_history(spanning_dir: Path) -> None:
    """sim_time is available on history_point grain."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="ts",
            derived=DerivedSpec(timestamp=TimestampSpec(source="sim_time")),
        )
        tbl = _make_table_decl(
            grain="history_point",
            columns=[col],
            key=["ts"],
        )
        surface = _surface(tbl, emit.sidecar)
        check_timestamp_source_available(col, tbl, tbl.source, surface)


def test_created_by_sim_time_on_records_raises(spanning_dir: Path) -> None:
    """created_by_sim_time on records grain raises ExportError.

    created_by_sim_time cannot occur in a sanitised emit and is no longer
    accepted as a timestamp source on any grain.
    """
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="ts",
            derived=DerivedSpec(timestamp=TimestampSpec(source="created_by_sim_time")),
        )
        tbl = _make_table_decl(
            grain="records",
            kind="customer",
            columns=[col],
            key=["ts"],
        )
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="created_by_sim_time"):
            check_timestamp_source_available(col, tbl, tbl.source, surface)


def test_lead_sim_time_on_records_raises(spanning_dir: Path) -> None:
    """lead_sim_time on records grain raises ExportError."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="ts",
            derived=DerivedSpec(timestamp=TimestampSpec(source="lead_sim_time")),
        )
        tbl = _make_table_decl(
            grain="records",
            kind="customer",
            columns=[col],
            key=["ts"],
        )
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="lead_sim_time"):
            check_timestamp_source_available(col, tbl, tbl.source, surface)


def test_joined_sim_time_off_membership_raises(spanning_dir: Path) -> None:
    """joined_sim_time on records grain raises ExportError."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="ts",
            derived=DerivedSpec(timestamp=TimestampSpec(source="joined_sim_time")),
        )
        tbl = _make_table_decl(
            grain="records",
            kind="customer",
            columns=[col],
            key=["ts"],
        )
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="joined_sim_time"):
            check_timestamp_source_available(col, tbl, tbl.source, surface)


@pytest.mark.parametrize(
    "source_name", ["created_sim_time", "deactivated_at", "last_mutation_sim_time"]
)
def test_records_grain_instant_sources_accepted(
    spanning_dir: Path, source_name: str
) -> None:
    """Each of the three records structural instants passes on records grain.

    The allowlist is the reader's structural-temporal surface, so every
    instant-carrying records structural column is a legal timestamp source —
    a record's birth and close instants as much as its last-touched one.
    """
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="ts",
            derived=DerivedSpec(timestamp=TimestampSpec(source=source_name)),
        )
        tbl = _make_table_decl(
            grain="records",
            kind="customer",
            columns=[col],
            key=["ts"],
        )
        surface = _surface(tbl, emit.sidecar)
        check_timestamp_source_available(
            col, tbl, tbl.source, surface
        )  # must not raise


def test_record_index_on_records_raises(spanning_dir: Path) -> None:
    """A non-instant records structural column (record_index) is still refused."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="ts",
            derived=DerivedSpec(timestamp=TimestampSpec(source="record_index")),
        )
        tbl = _make_table_decl(
            grain="records",
            kind="customer",
            columns=[col],
            key=["ts"],
        )
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(
            ExportError,
            match="timestamp source 'record_index' is not available on grain 'records'",
        ):
            check_timestamp_source_available(col, tbl, tbl.source, surface)


# ---------------------------------------------------------------------------
# TemporalRenderRequiresAnchor
# ---------------------------------------------------------------------------


def test_temporal_render_requires_anchor_explicit_timestamp_no_anchor_raises() -> None:
    """Explicit `as: timestamp` with no resolved anchor is refused at plan
    time, naming the column."""
    col = ColumnDecl(
        name="admitted_at",
        derived=DerivedSpec(
            timestamp=TimestampSpec(source="created_sim_time", **{"as": "timestamp"})
        ),
    )
    with pytest.raises(TemporalRenderRequiresAnchor, match="admitted_at"):
        check_temporal_render_requires_anchor(col, None)


def test_temporal_render_requires_anchor_unelected_timestamp_no_anchor_passes() -> None:
    """An unelected derived: timestamp (no `as`) with no anchor keeps today's
    raw-ns rendering — absence detection, not an election, so no raise."""
    col = ColumnDecl(
        name="raw_ts",
        derived=DerivedSpec(timestamp=TimestampSpec(source="created_sim_time")),
    )
    check_temporal_render_requires_anchor(col, None)  # must not raise


def test_temporal_render_requires_anchor_scd_window_object_form_no_anchor_raises() -> (
    None
):
    """The scd_window object form is always an explicit election — no anchor
    is refused, naming the column."""
    col = ColumnDecl(
        name="valid_from",
        derived=DerivedSpec(
            scd_window=ScdWindowSpec(bound="valid_from", **{"as": "date"})
        ),
    )
    with pytest.raises(TemporalRenderRequiresAnchor, match="valid_from"):
        check_temporal_render_requires_anchor(col, None)


def test_temporal_render_requires_anchor_scd_window_bare_literal_no_anchor_passes() -> (
    None
):
    """The scd_window bare-literal shorthand carries no election — no anchor
    does not raise."""
    col = ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from"))
    check_temporal_render_requires_anchor(col, None)  # must not raise


def test_temporal_render_requires_anchor_with_anchor_never_raises() -> None:
    """Any explicit election, with a resolved anchor present, never raises."""
    col = ColumnDecl(
        name="admission_date",
        derived=DerivedSpec(
            timestamp=TimestampSpec(source="created_sim_time", **{"as": "date"})
        ),
    )
    check_temporal_render_requires_anchor(col, MagicMock())  # must not raise


def test_date_ref_instant_shape_requires_anchor_raises() -> None:
    """A `date_ref` instant shape is always an explicit `date` election — no
    anchor is refused, naming the column."""
    col = ColumnDecl(
        name="event_date_key", date_ref=DateRefSpec(source="created_sim_time")
    )
    with pytest.raises(TemporalRenderRequiresAnchor, match="event_date_key"):
        check_temporal_render_requires_anchor(col, None)


def test_date_ref_parse_shape_no_anchor_passes() -> None:
    """A `date_ref` parse shape reads no sim_time — no anchor does not raise."""
    col = ColumnDecl(
        name="birth_date_key",
        date_ref=DateRefSpec(**{"from": "prop__dob"}, format="%Y-%m-%d"),
    )
    check_temporal_render_requires_anchor(col, None)  # must not raise


def test_date_ref_bound_shape_requires_anchor_raises() -> None:
    """A `date_ref` bound shape is always an explicit `date` election — no
    anchor is refused, naming the column."""
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    with pytest.raises(TemporalRenderRequiresAnchor, match="valid_to_key"):
        check_temporal_render_requires_anchor(col, None)


def test_date_ref_bound_shape_with_anchor_passes() -> None:
    """A `date_ref` bound shape with a resolved anchor never raises."""
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    check_temporal_render_requires_anchor(col, MagicMock())  # must not raise


# ---------------------------------------------------------------------------
# date_ref — TimestampSourceAvailable / ProjectionColumnExists /
# DateParseSourceColumn (instant shape reads TimestampSourceAvailable's
# source; parse shape reads ProjectionColumnExists' and
# DateParseSourceColumn's `from_`)
# ---------------------------------------------------------------------------


def test_date_ref_instant_lead_sim_time_on_records_raises(spanning_dir: Path) -> None:
    """A `date_ref` instant shape over lead_sim_time on records grain raises
    TimestampSourceAvailable's existing message."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="next_date_key", date_ref=DateRefSpec(source="lead_sim_time")
        )
        tbl = _make_table_decl(
            grain="records", kind="customer", columns=[col], key=["next_date_key"]
        )
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="lead_sim_time"):
            check_timestamp_source_available(col, tbl, tbl.source, surface)


def test_date_ref_instant_over_prop_bigint_accepted() -> None:
    """A `date_ref` instant shape over a `prop__` BIGINT source on the
    projectable surface passes — the same allowance `derived: timestamp`
    has."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__epoch_days", "type": "BIGINT"},
        ]
    )
    col = ColumnDecl(
        name="epoch_date_key", date_ref=DateRefSpec(source="prop__epoch_days")
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["epoch_date_key"])
    surface = _surface(tbl, sidecar)
    check_timestamp_source_available(col, tbl, tbl.source, surface)  # must not raise


def test_date_ref_parse_from_missing_raises(spanning_dir: Path) -> None:
    """A `date_ref` parse shape's `from_` naming an absent column raises
    ProjectionColumnExists' existing message."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="x",
            date_ref=DateRefSpec(**{"from": "nonexistent_column"}, format="%Y-%m-%d"),
        )
        tbl = _make_table_decl(columns=[col], key=["x"])
        surface = _surface(tbl, emit.sidecar)
        with pytest.raises(ExportError, match="nonexistent_column"):
            check_projection_column_exists(col, tbl, surface)


def test_date_ref_parse_from_non_varchar_raises() -> None:
    """A `date_ref` parse shape's `from_` naming a declared non-VARCHAR
    column raises DateParseSourceColumn's existing message."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__epoch_days", "type": "BIGINT"},
        ]
    )
    col = ColumnDecl(
        name="epoch_date_key",
        date_ref=DateRefSpec(**{"from": "prop__epoch_days"}, format="%Y-%m-%d"),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["epoch_date_key"])
    with pytest.raises(DateParseSourceColumn, match="epoch_date_key") as exc_info:
        check_date_parse_source_column(col, tbl, "records__actor", sidecar)
    assert "BIGINT" in str(exc_info.value)


def test_timestamp_source_available_passes_for_bound_shape(spanning_dir: Path) -> None:
    """check_timestamp_source_available is a no-op for a bound-shape
    `date_ref` column — it reads no `.source`."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(
            name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to")
        )
        tbl = _make_table_decl(columns=[col], key=["valid_to_key"])
        surface = _surface(tbl, emit.sidecar)
        check_timestamp_source_available(
            col, tbl, tbl.source, surface
        )  # must not raise


def test_date_parse_source_column_passes_for_bound_shape() -> None:
    """check_date_parse_source_column is a no-op for a bound-shape `date_ref`
    column — it reads no `.from_`."""
    sidecar = _date_parse_sidecar([identity_column("record_id", "VARCHAR")])
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = _make_table_decl(kind="actor", columns=[col], key=["valid_to_key"])
    check_date_parse_source_column(
        col, tbl, "records__actor", sidecar
    )  # must not raise


# ---------------------------------------------------------------------------
# DateRefWindowBoundRequiresScd2
# ---------------------------------------------------------------------------


def test_date_ref_window_bound_valid_from_passes_on_type2() -> None:
    """A bound-shape `date_ref` `valid_from` key passes
    DateRefWindowBoundRequiresScd2 on an `scd: type2` table."""
    tbl = _make_scd2_table_decl()
    col = ColumnDecl(
        name="valid_from_key", date_ref=DateRefSpec(scd_window="valid_from")
    )
    check_date_ref_window_bound_on_scd2(col, tbl)  # must not raise


def test_date_ref_window_bound_valid_to_passes_on_type2() -> None:
    """A bound-shape `date_ref` `valid_to` key passes
    DateRefWindowBoundRequiresScd2 on an `scd: type2` table."""
    tbl = _make_scd2_table_decl()
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    check_date_ref_window_bound_on_scd2(col, tbl)  # must not raise


def test_date_ref_window_bound_refused_on_type1_dim() -> None:
    """A bound-shape `date_ref` key on a `scd: type1` dim refuses, naming
    the column, table, and bound."""
    col = ColumnDecl(
        name="valid_from_key", date_ref=DateRefSpec(scd_window="valid_from")
    )
    tbl = _make_table_decl(columns=[col], key=["valid_from_key"])
    with pytest.raises(
        ExportError,
        match=(
            "column 'valid_from_key' on table 't': date_ref scd_window:"
            " valid_from addresses the SCD-2 version window, and the table"
            " is not scd: type2"
        ),
    ):
        check_date_ref_window_bound_on_scd2(col, tbl)


def test_date_ref_window_bound_refused_on_fact() -> None:
    """A bound-shape `date_ref` key on a fact table refuses — facts carry
    no SCD class at all."""
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = TableDecl(
        name="fact_visits",
        role="fact",
        source=SourceDecl(grain="records", kind="customer"),
        key=["valid_to_key"],
        columns=[col],
    )
    with pytest.raises(
        ExportError,
        match=(
            "column 'valid_to_key' on table 'fact_visits': date_ref"
            " scd_window: valid_to addresses the SCD-2 version window, and"
            " the table is not scd: type2"
        ),
    ):
        check_date_ref_window_bound_on_scd2(col, tbl)


def test_date_ref_window_bound_instant_shape_passes_on_any_table() -> None:
    """An instant-shape `date_ref` column is a no-op for this rule — passes
    on a `scd: type1` dim."""
    col = ColumnDecl(
        name="event_date_key", date_ref=DateRefSpec(source="created_sim_time")
    )
    tbl = _make_table_decl(columns=[col], key=["event_date_key"])
    check_date_ref_window_bound_on_scd2(col, tbl)  # must not raise


def test_date_ref_window_bound_parse_shape_passes_on_any_table() -> None:
    """A parse-shape `date_ref` column is a no-op for this rule — passes on
    a `scd: type1` dim."""
    col = ColumnDecl(
        name="birth_date_key",
        date_ref=DateRefSpec(**{"from": "prop__dob"}, format="%Y-%m-%d"),
    )
    tbl = _make_table_decl(columns=[col], key=["birth_date_key"])
    check_date_ref_window_bound_on_scd2(col, tbl)  # must not raise


# ---------------------------------------------------------------------------
# DateParseSourceColumn
# ---------------------------------------------------------------------------


def _date_parse_sidecar(columns: list[dict[str, object]]) -> Sidecar:
    """A bare records__actor sidecar carrying the given column list — the
    DateParseSourceColumn unit tests' fixture."""
    return _bare_sidecar(
        [
            {
                "name": "records__actor",
                "category": "records",
                "record_kind": "actor",
                "columns": columns,
                "rows": 0,
            }
        ]
    )


def test_date_parse_source_column_declared_varchar_passes() -> None:
    """A declared VARCHAR date_parse source passes."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__dob", "type": "VARCHAR"},
        ]
    )
    col = ColumnDecl(
        name="birth_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(**{"from": "prop__dob", "format": "%Y-%m-%d"})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["birth_date"])
    check_date_parse_source_column(
        col, tbl, "records__actor", sidecar
    )  # must not raise


def test_date_parse_source_column_non_varchar_raises() -> None:
    """A declared non-VARCHAR date_parse source raises DateParseSourceColumn,
    naming the column and the actual type."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__dob", "type": "BIGINT"},
        ]
    )
    col = ColumnDecl(
        name="birth_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(**{"from": "prop__dob", "format": "%Y-%m-%d"})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["birth_date"])
    with pytest.raises(DateParseSourceColumn, match="birth_date") as exc_info:
        check_date_parse_source_column(col, tbl, "records__actor", sidecar)
    assert "BIGINT" in str(exc_info.value)


def test_date_parse_source_column_structural_source_raises() -> None:
    """A structural source with no declared prop__ type behind it (no
    matching sidecar column) raises, naming 'no declared type'."""
    sidecar = _date_parse_sidecar([identity_column("record_id", "VARCHAR")])
    col = ColumnDecl(
        name="parsed",
        derived=DerivedSpec(
            date_parse=DateParseSpec(
                **{"from": "created_sim_time", "format": "%Y-%m-%d"}
            )
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["parsed"])
    with pytest.raises(DateParseSourceColumn, match="no declared type"):
        check_date_parse_source_column(col, tbl, "records__actor", sidecar)


# ---------------------------------------------------------------------------
# DecimalSourceIsDouble / JsonPrecisionSourceIsVarchar
# (value-rendering-elections Phase 5 — the dimensional derived spellings'
# source-type gates, mirroring DateParseSourceColumn's shape.)
# ---------------------------------------------------------------------------


def test_decimal_source_column_declared_double_passes() -> None:
    """A declared DOUBLE decimal source passes."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__amount", "type": "DOUBLE"},
        ]
    )
    col = ColumnDecl(
        name="amount",
        derived=DerivedSpec(
            decimal=DecimalSpec(**{"from": "prop__amount", "as": [4, 3]})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["amount"])
    check_decimal_source_column(col, tbl, "records__actor", sidecar)  # must not raise


def test_decimal_source_column_non_double_raises() -> None:
    """A declared non-DOUBLE decimal source raises DecimalSourceIsDouble,
    naming the column and the actual type."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__amount", "type": "BIGINT"},
        ]
    )
    col = ColumnDecl(
        name="amount",
        derived=DerivedSpec(
            decimal=DecimalSpec(**{"from": "prop__amount", "as": [4, 3]})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["amount"])
    with pytest.raises(DecimalSourceIsDouble, match="amount") as exc_info:
        check_decimal_source_column(col, tbl, "records__actor", sidecar)
    assert "BIGINT" in str(exc_info.value)


def test_decimal_source_column_structural_source_raises() -> None:
    """A structural source with no declared prop__ type behind it raises,
    naming 'no declared type'."""
    sidecar = _date_parse_sidecar([identity_column("record_id", "VARCHAR")])
    col = ColumnDecl(
        name="amount",
        derived=DerivedSpec(
            decimal=DecimalSpec(**{"from": "last_mutation_sim_time", "as": [4, 3]})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["amount"])
    with pytest.raises(DecimalSourceIsDouble, match="no declared type"):
        check_decimal_source_column(col, tbl, "records__actor", sidecar)


def test_json_precision_source_column_declared_varchar_passes() -> None:
    """A declared VARCHAR json_precision source passes."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__payload", "type": "VARCHAR"},
        ]
    )
    col = ColumnDecl(
        name="payload",
        derived=DerivedSpec(
            json_precision=JsonPrecisionSpec(
                **{"from": "prop__payload", "leaves": {"discount": 2}}
            )
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["payload"])
    check_json_precision_source_column(
        col, tbl, "records__actor", sidecar
    )  # must not raise


def test_json_precision_source_column_non_varchar_raises() -> None:
    """A declared non-VARCHAR json_precision source raises
    JsonPrecisionSourceIsVarchar, naming the column and the actual type."""
    sidecar = _date_parse_sidecar(
        [
            identity_column("record_id", "VARCHAR"),
            {"name": "prop__payload", "type": "DOUBLE"},
        ]
    )
    col = ColumnDecl(
        name="payload",
        derived=DerivedSpec(
            json_precision=JsonPrecisionSpec(
                **{"from": "prop__payload", "leaves": {"discount": 2}}
            )
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["payload"])
    with pytest.raises(JsonPrecisionSourceIsVarchar, match="payload") as exc_info:
        check_json_precision_source_column(col, tbl, "records__actor", sidecar)
    assert "DOUBLE" in str(exc_info.value)


# ---------------------------------------------------------------------------
# PredicateValueDeclared — the declared domain, never rows; refused at load
# ---------------------------------------------------------------------------


def _outside(column: str, element: str, table: str = "t") -> str:
    """The head of one PredicateValueOutsideDomain message: the config
    location and the element, as the rule words it."""
    return f"dimensional.tables[{table}].source.where.{column}:\n  '{element}'"


def _refusal(emit_dir: Path, kind: str, predicate: dict[str, object]) -> str | None:
    """The head (location and element) of the PredicateValueOutsideDomain
    check_source_where_values raises for one table `t` over `kind`, its source
    keys overridden by `predicate` (a records `where`, or a `history_point`
    `grain` + `property` + `where.value`); None when it raises nothing."""
    tbl = _make_table_decl(kind=kind, source_kwargs=predicate)
    with open_emit(emit_dir) as emit:
        try:
            check_source_where_values(
                tbl, _resolve_source_table_name(tbl.source), emit.sidecar
            )
        except PredicateValueOutsideDomain as exc:
            return str(exc).partition(" is not ")[0]
    return None


@pytest.fixture(scope="module")
def origin_property_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An emit with a type `site` carrying an author property `origin` (its
    `enum_domains` entry `north` / `south`) beside the contract `origin` column,
    and an engine kind whose any-kind reference `target` lists no kinds."""
    dest = tmp_path_factory.mktemp("origin_property")
    site = TypeDecl(
        name="site",
        role="dimension",
        origins=(
            OriginDecl("listed", "listed"),
            OriginDecl("arrives:survey", "arrives", name="survey"),
        ),
        properties=(constant_property("origin", "VARCHAR"),),
    )
    probe = EngineKindDecl(
        name="engine__probe",
        role="fact",
        description="A probe naming no kind",
        columns=any_kind_reference_columns(
            "target", (), history_tracked=False, temporal_class="constant"
        ),
    )
    write_emit(
        dest,
        types=(site,),
        engine_kinds=(probe,),
        rows={},
        extra={"enum_domains": {"site": {"origin": enum_options("north", "south")}}},
    )
    return dest


def test_property_where_outside_enum_domain_refused_in_config_order(
    spanning_dir: Path,
) -> None:
    """Claim 33: a `where` on `prop__<p>` is checked against
    `enum_domains[kind][p]`; the first outside element in config order across
    keys and elements is refused, and fixing it surfaces the next."""
    refusals = [
        _refusal(spanning_dir, "customer", {"where": where})
        for where in (
            {"prop__segment": ["vip", "retail", "staff"], "origin": "walk_in"},
            {"prop__segment": ["retail", "staff"], "origin": "walk_in"},
            {"prop__segment": ["retail"], "origin": "walk_in"},
        )
    ]
    assert refusals == [
        _outside("prop__segment", "vip"),
        _outside("prop__segment", "staff"),
        _outside("origin", "walk_in"),
    ]


def test_state_entry_checked_against_declared_states(spanning_dir: Path) -> None:
    """A records grain's `state` entry is checked against the lifecycle's
    declared states (SourceSelection, `check_source_selection`)."""
    tbl = _make_table_decl(source_kwargs={"state": {"loyalty": "platinum"}})
    with open_emit(spanning_dir) as emit:
        with pytest.raises(PredicateValueOutsideDomain) as exc_info:
            check_source_selection(tbl, emit.sidecar)
    assert str(exc_info.value).startswith(
        "dimensional.tables[t].source.state.loyalty:\n  'platinum' is not a state"
        " of lifecycle 'loyalty' (type customer)."
    )


def test_state_column_where_key_refused(spanning_dir: Path) -> None:
    """A `where` key naming a lifecycle's state column is refused with
    StateColumnAsWhereKey, though its value is a declared state: the state
    is read only through `state` (Claim 10)."""
    tbl = _make_table_decl(source_kwargs={"where": {"prop__state__loyalty": "lapsed"}})
    with open_emit(spanning_dir) as emit:
        with pytest.raises(StateColumnAsWhereKey) as exc_info:
            check_source_selection(tbl, emit.sidecar)
    assert str(exc_info.value) == (
        "dimensional.tables[t].source.where.prop__state__loyalty: select the"
        " state of lifecycle 'loyalty' with `state: {loyalty: …}`"
    )


def test_origin_where_checked_against_origin_ids(spanning_dir: Path) -> None:
    """Claim 35: a `where` on `origin` is checked against the type's origin ids,
    and on an engine kind against `engine`."""
    type_refusal = _refusal(
        spanning_dir, "courier", {"where": {"origin": ["listed", "arrives:walk_in"]}}
    )
    engine_refusal = _refusal(
        spanning_dir, "engine__decision", {"where": {"origin": "listed"}}
    )
    assert type_refusal == _outside("origin", "arrives:walk_in")
    assert engine_refusal == _outside("origin", "listed")


def test_origin_key_is_the_contract_column_beside_an_origin_property(
    origin_property_dir: Path,
) -> None:
    """Claim 35: on a type with an author property `origin`, the key `origin`
    is the contract column (origin ids) and `prop__origin` the property (its
    `enum_domains` entry)."""
    origin_refusal = _refusal(
        origin_property_dir, "site", {"where": {"origin": ["north", "listed"]}}
    )
    property_refusal = _refusal(
        origin_property_dir, "site", {"where": {"prop__origin": ["listed", "south"]}}
    )
    assert origin_refusal == _outside("origin", "north")
    assert property_refusal == _outside("prop__origin", "listed")


def test_ref_kind_where_checked_against_references_kinds(spanning_dir: Path) -> None:
    """Claim 36: a `where` on `ref_kind__<name>` is checked against the sibling
    `prop__<name>`'s `references_kinds`."""
    refusal = _refusal(
        spanning_dir,
        "engine__decision",
        {"where": {"ref_kind__subject": ["order", "courier"]}},
    )
    assert refusal == _outside("ref_kind__subject", "courier")


def test_ref_kind_where_empty_references_kinds_is_a_declared_empty_domain(
    origin_property_dir: Path,
) -> None:
    """Claim 36: an empty `references_kinds` is a declared, empty domain —
    every value is outside it."""
    refusal = _refusal(
        origin_property_dir, "engine__probe", {"where": {"ref_kind__target": "site"}}
    )
    assert refusal == _outside("ref_kind__target", "site")


def test_history_point_where_value_outside_property_domain_refused(
    spanning_dir: Path,
) -> None:
    """Claim 37: a `history_point` `where: {value}` outside its property's
    domain is refused; one inside raises nothing."""
    outside = _refusal(
        spanning_dir,
        "order",
        {
            "grain": "history_point",
            "property": "state__fulfilment",
            "where": {"value": "lost"},
        },
    )
    inside = _refusal(
        spanning_dir,
        "order",
        {
            "grain": "history_point",
            "property": "state__fulfilment",
            "where": {"value": "placed"},
        },
    )
    assert outside == _outside("value", "lost")
    assert inside is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("vip", "vip", id="scalar"),
        pytest.param(["vip", "staff"], "vip", id="wholly"),
        pytest.param(["business", "vip", "staff"], "vip", id="partly"),
    ],
)
def test_scalar_and_list_values_refused_alike(
    spanning_dir: Path, value: str | list[str], expected: str
) -> None:
    """Claim 38: a scalar, a wholly-outside list and a partly-outside list
    are refused alike, naming the first outside element."""
    refusal = _refusal(spanning_dir, "customer", {"where": {"prop__segment": value}})
    assert refusal == _outside("prop__segment", expected)


def test_value_in_domain_no_row_holds_and_undeclared_column_raise_nothing(
    spanning_dir: Path,
) -> None:
    """Claim 39: a value inside the domain that no row holds (the `state`
    entry `lapsed`: no customer reaches it) raises nothing; a column with no
    declared domain is not checked."""
    state_tbl = _make_table_decl(
        source_kwargs={"state": {"loyalty": "lapsed"}, "where": {"record_id": "k99"}}
    )
    with open_emit(spanning_dir) as emit:
        check_source_selection(state_tbl, emit.sidecar)
        check_source_where_values(state_tbl, "records__customer", emit.sidecar)
    undeclared_property = _refusal(
        spanning_dir, "courier", {"where": {"prop__name": "Nobody"}}
    )
    assert undeclared_property is None


def test_resolve_table_runs_predicate_check(spanning_dir: Path) -> None:
    """resolve_table runs PredicateValueDeclared: an outside where value is
    refused at load, naming its config location."""
    tbl = _make_table_decl(
        name="dim_customer",
        kind="customer",
        source_kwargs={"where": {"prop__segment": "vip"}},
    )
    with open_emit(spanning_dir) as emit:
        with pytest.raises(PredicateValueOutsideDomain) as exc_info:
            resolve_table(
                tbl,
                DimensionalConfig(tables=[tbl]),
                emit.sidecar,
                discard_notice_sink,
                anchor=None,
                election=None,
            )
    assert str(exc_info.value).startswith(
        _outside("prop__segment", "vip", table="dim_customer")
    )


# ---------------------------------------------------------------------------
# ExcludedKindNotSourced
# ---------------------------------------------------------------------------


def test_excluded_kind_not_sourced_raises() -> None:
    """Table sourcing an excluded kind raises ExportError."""
    tbl = _make_table_decl(kind="customer")
    config = DimensionalConfig(
        tables=[tbl],
        exclude={"kinds": ["customer"]},
    )
    with pytest.raises(ExportError, match="excluded kind 'customer'"):
        check_excluded_kind_not_sourced(tbl, config)


def test_excluded_kind_not_present_passes() -> None:
    """Table sourcing a non-excluded kind does not raise."""
    tbl = _make_table_decl(kind="customer")
    config = DimensionalConfig(
        tables=[tbl],
        exclude={"kinds": ["scheduler"]},
    )
    check_excluded_kind_not_sourced(tbl, config)  # must not raise


# ---------------------------------------------------------------------------
# ExcludedTableNotSourced
# ---------------------------------------------------------------------------


def test_excluded_table_not_sourced_raises() -> None:
    """Table whose source resolves to an excluded sidecar table raises ExportError."""
    tbl = _make_table_decl(kind="customer")
    config = DimensionalConfig(
        tables=[tbl],
        exclude={"tables": ["records__customer"]},
    )
    with pytest.raises(ExportError, match="excluded sidecar table 'records__customer'"):
        check_excluded_table_not_sourced(tbl, "records__customer", config)


def test_excluded_table_not_matching_passes() -> None:
    """Table whose source resolves to a different table does not raise."""
    tbl = _make_table_decl(kind="customer")
    config = DimensionalConfig(
        tables=[tbl],
        exclude={"tables": ["records__other"]},
    )
    check_excluded_table_not_sourced(tbl, "records__customer", config)  # must not raise


# ---------------------------------------------------------------------------
# ExcludeNamesDeclared
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("exclude", "message"),
    [
        (
            {"kinds": ["order", "scheduler"]},
            "exclude.kinds names 'scheduler', which is not a record kind of this emit",
        ),
        (
            {"tables": ["history", "membership__customer__wishlist"]},
            "exclude.tables names 'membership__customer__wishlist', which is not a"
            " table of this emit",
        ),
    ],
)
def test_exclude_name_the_emit_lacks_is_refused(
    spanning_dir: Path, exclude: dict[str, list[str]], message: str
) -> None:
    """An exclude entry naming a kind or table the sidecar does not declare is
    refused through resolve_table, even when it is not the table's own source."""
    tbl = _make_table_decl(kind="customer")
    config = DimensionalConfig(tables=[tbl], exclude=exclude)
    with open_emit(spanning_dir) as emit, pytest.raises(ExportError) as raised:
        resolve_table(
            tbl, config, emit.sidecar, discard_notice_sink, anchor=None, election=None
        )
    assert str(raised.value) == message


def test_exclude_names_the_emit_declares_pass(spanning_dir: Path) -> None:
    """Declared kinds and tables that the table does not source pass."""
    tbl = _make_table_decl(kind="customer")
    config = DimensionalConfig(
        tables=[tbl], exclude={"kinds": ["order"], "tables": ["history"]}
    )
    with open_emit(spanning_dir) as emit:
        resolve_table(
            tbl, config, emit.sidecar, discard_notice_sink, anchor=None, election=None
        )  # must not raise


# ---------------------------------------------------------------------------
# Scd2NeedsHistory
# ---------------------------------------------------------------------------


def _make_scd2_table_decl(
    name: str = "dim_customer", kind: str = "customer"
) -> TableDecl:
    """Build a minimal scd: type2 TableDecl for Scd2NeedsHistory tests."""
    return TableDecl(
        name=name,
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind=kind),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
        ],
    )


def test_scd2_needs_history_refuses_flag_absent_emit() -> None:
    """check_scd2_needs_history refuses a flag-absent emit with a clear error.

    When history_tracked_available() is False the function raises ExportError
    immediately with a "re-emit with history_tracked" message — no inference.
    """
    table_decl = _make_scd2_table_decl()
    sidecar = MagicMock()
    sidecar.history_tracked_available.return_value = False

    with pytest.raises(ExportError, match="re-emit with history_tracked"):
        check_scd2_needs_history(table_decl, "records__customer", sidecar)


# ---------------------------------------------------------------------------
# Scd2ColumnModeSupported admits per-version renderings over tracked sources
# ---------------------------------------------------------------------------


def _scd2_derived_source_sidecar() -> Sidecar:
    """A records__actor sidecar spanning the source surfaces the type2 mode
    gate and records-grain column gates distinguish: a tracked prop__status,
    an untracked-and-constant prop__birth_date, a presentation-shaped
    prop__minted_on (history_tracked with temporal_class constant — the
    combination the contract mints for a presentation property bound to a
    constant source), a tracked non-VARCHAR prop__score, a slice_only
    prop__last_seen, and a structural created_sim_time."""
    return _bare_sidecar(
        [
            {
                "name": "records__actor",
                "category": "records",
                "record_kind": "actor",
                "columns": [
                    identity_column("record_id", "VARCHAR"),
                    {"name": "created_sim_time", "type": "BIGINT"},
                    prop_column(
                        "prop__status",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    prop_column(
                        "prop__birth_date",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                    prop_column(
                        "prop__minted_on",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="constant",
                    ),
                    prop_column(
                        "prop__score",
                        "BIGINT",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    prop_column(
                        "prop__last_seen",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="slice_only",
                    ),
                ],
                "rows": 0,
            }
        ]
    )


def test_scd2_column_mode_supported_message_lists_date_ref() -> None:
    """Scd2ColumnModeSupported's refusal message names `date_ref` among the
    admitted type2 modes."""
    col = ColumnDecl(name="link_id", correlation="prop__link_id")
    tbl = _scd2_derived_resolve_table_decl(col)
    with pytest.raises(ExportError, match="date_ref"):
        check_scd2_column_mode_supported(col, tbl)


def test_scd2_column_mode_supported_admits_date_ref_bound_shape() -> None:
    """Scd2ColumnModeSupported admits a bound-shape `date_ref` column — no
    raise."""
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = _scd2_derived_resolve_table_decl(col)
    check_scd2_column_mode_supported(col, tbl)  # must not raise


def test_resolve_table_type2_derived_date_parse_tracked_source_passes() -> None:
    """A derived: date_parse over a tracked prop__ source passes
    resolve_table on a type2 table — tracked sources render per version;
    no gate restricts type2 renderings to constant sources."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="status_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(**{"from": "prop__status", "format": "%Y-%m-%d"})
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    resolve_table(
        tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
    )  # must not raise


def test_resolve_table_type2_derived_slice_only_source_still_refused() -> None:
    """A slice_only derived source on a type2 table is refused —
    by the slice-only surface (check_slice_only_column_reads), not a
    type2-specific gate."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="last_seen_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(
                **{"from": "prop__last_seen", "format": "%Y-%m-%d"}
            )
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError) as exc_info:
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )
    _assert_slice_only_message(str(exc_info.value), column="prop__last_seen")


# ---------------------------------------------------------------------------
# resolve_table: type2 derived columns run the records-grain column gates
# ---------------------------------------------------------------------------


def _scd2_derived_resolve_table_decl(extra_col: ColumnDecl) -> TableDecl:
    """A tracked-and-keyed scd: type2 dim_patient decl (Scd2NeedsHistory-safe)
    carrying one extra derived column."""
    return TableDecl(
        name="dim_patient",
        role="dim",
        scd="type2",
        source=SourceDecl(grain="records", kind="actor"),
        key=["id", "valid_from"],
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
            ColumnDecl(name="valid_from", derived=DerivedSpec(scd_window="valid_from")),
            extra_col,
        ],
    )


def test_resolve_table_type2_derived_timestamp_election_no_anchor_raises() -> None:
    """An explicit timestamp election on a type2 derived: timestamp column
    with no anchor raises TemporalRenderRequiresAnchor — now reachable
    through the admitted derived: timestamp mode."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="admitted_at",
        derived=DerivedSpec(
            timestamp=TimestampSpec(source="created_sim_time", **{"as": "date"})
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(TemporalRenderRequiresAnchor, match="admitted_at"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_type2_derived_timestamp_unavailable_source_raises() -> None:
    """TimestampSourceAvailable fires on a type2 derived: timestamp column
    exactly as on the records grain."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="bad_ts",
        derived=DerivedSpec(timestamp=TimestampSpec(source="prop__nonexistent")),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError, match="timestamp source 'prop__nonexistent'"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_type2_derived_date_parse_non_varchar_raises() -> None:
    """DateParseSourceColumn fires on a type2 derived: date_parse column
    exactly as on the records grain."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="created_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(
                **{"from": "created_sim_time", "format": "%Y-%m-%d"}
            )
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(DateParseSourceColumn, match="got BIGINT"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_type2_derived_date_parse_untracked_source_passes() -> None:
    """A derived: date_parse column with a valid untracked VARCHAR source
    passes resolve_table on a type2 dim."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="birth_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(
                **{"from": "prop__birth_date", "format": "%Y-%m-%d"}
            )
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    resolve_table(
        tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
    )  # must not raise


def test_resolve_table_type2_derived_decimal_non_double_tracked_source_raises() -> None:
    """DecimalSourceIsDouble fires on a type2 derived: decimal column reading
    a non-DOUBLE tracked source, exactly as on the records grain."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="status_amount",
        derived=DerivedSpec(
            decimal=DecimalSpec(**{"from": "prop__status"}, **{"as": (10, 2)})
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(DecimalSourceIsDouble, match="got VARCHAR"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_type2_derived_json_precision_non_varchar_raises() -> None:
    """JsonPrecisionSourceIsVarchar fires on a type2 derived: json_precision
    column reading a non-VARCHAR tracked source, exactly as on the records
    grain."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(
        name="score_precision",
        derived=DerivedSpec(
            json_precision=JsonPrecisionSpec(
                **{"from": "prop__score"}, leaves={"amount": 2}
            )
        ),
    )
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(JsonPrecisionSourceIsVarchar, match="got BIGINT"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


# ---------------------------------------------------------------------------
# resolve_table integration
# ---------------------------------------------------------------------------


def test_resolve_table_passes(spanning_dir: Path) -> None:
    """Valid table declaration against real emit passes validation."""
    with open_emit(spanning_dir) as emit:
        col = ColumnDecl(name="id", **{"from": "record_id"})
        tbl = _make_table_decl(
            kind="customer",
            columns=[col],
            key=["id"],
        )
        config = DimensionalConfig(tables=[tbl])
        src_name = resolve_table(
            tbl, config, emit.sidecar, discard_notice_sink, anchor=None, election=None
        ).source_table_name
    assert src_name == "records__customer"


# ---------------------------------------------------------------------------
# resolve_table: rule ordering pin — DateRefWindowBoundRequiresScd2 ahead of
# TemporalRenderRequiresAnchor
# ---------------------------------------------------------------------------


def test_resolve_table_bound_shape_on_type1_raises_window_bound_rule_not_anchor() -> (
    None
):
    """resolve_table's ordering pin: DateRefWindowBoundRequiresScd2 runs
    ahead of TemporalRenderRequiresAnchor — a bound-shape key on a type1
    dim with no anchor raises the window-bound rule's message, not the
    anchor rule's."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = _make_table_decl(kind="actor", columns=[col], key=["valid_to_key"])
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError, match="is not scd: type2"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_bound_shape_on_type2_with_anchor_passes() -> None:
    """A bound-shape `date_ref` key on a type2 dim, with a resolved anchor,
    passes resolve_table end-to-end."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    resolve_table(
        tbl, config, sidecar, discard_notice_sink, anchor=MagicMock(), election=None
    )  # must not raise


def test_resolve_table_bound_shape_on_type2_no_anchor_raises_anchor_rule() -> None:
    """A bound-shape `date_ref` key on a type2 dim passes the window-bound
    rule — with no anchor, TemporalRenderRequiresAnchor fires next."""
    sidecar = _scd2_derived_source_sidecar()
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = _scd2_derived_resolve_table_decl(col)
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(TemporalRenderRequiresAnchor, match="valid_to_key"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


# ---------------------------------------------------------------------------
# ReservedTableName — always-on, full export included
# ---------------------------------------------------------------------------


def test_reserved_table_name_refused() -> None:
    table = _make_table_decl(name="_export_meta")
    with pytest.raises(ExportError, match="reserved under incremental export"):
        check_reserved_table_name(table)
    check_reserved_table_name(_make_table_decl())  # must not raise


def test_resolve_table_refuses_reserved_table_name(spanning_dir: Path) -> None:
    """resolve_table refuses a table named for an incremental bookkeeping table."""
    with open_emit(spanning_dir) as emit:
        tbl = _make_table_decl(name="_export_meta", kind="customer")
        config = DimensionalConfig(tables=[tbl])
        with pytest.raises(ExportError, match="reserved under incremental export"):
            resolve_table(
                tbl,
                config,
                emit.sidecar,
                discard_notice_sink,
                anchor=None,
                election=None,
            )


# ---------------------------------------------------------------------------
# KeyColumnsStable — always-on, run last, every delivery class
# ---------------------------------------------------------------------------


def test_resolve_table_refuses_type1_dim_keyed_on_tracked_property() -> None:
    """A type-1 dim keyed on a tracked property is refused — the 'snapshot'
    delivery class no longer gates the rule."""
    sidecar = _scd2_derived_source_sidecar()
    tbl = _make_table_decl(
        kind="actor",
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="status", **{"from": "prop__status"}),
        ],
        key=["status"],
    )
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError) as exc_info:
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )
    message = str(exc_info.value)
    assert "table 't'" in message
    assert "key column 'status'" in message
    assert "reads tracked property 'status'" in message


def test_resolve_table_refuses_key_of_unknown_constancy() -> None:
    """A key column reading a producer column outside the structural set is
    refused as of unknown constancy — conservative, not admitted."""
    sidecar = _slice_only_actor_sidecar(
        extra_columns=[{"name": "custom_code", "type": "VARCHAR"}]
    )
    tbl = _make_table_decl(
        kind="actor",
        columns=[
            ColumnDecl(name="id", **{"from": "record_id"}),
            ColumnDecl(name="code", **{"from": "custom_code"}),
        ],
        key=["code"],
    )
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError, match="of unknown constancy"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_key_fk_undeclared_target_refuses_as_fk_target_is_dim() -> None:
    """A key column that is an fk with an undeclared target refuses under
    FkTargetIsDim's identity — the per-column fk block runs before
    KeyColumnsStable, so the stability rule never sees the column."""
    sidecar = _scd2_derived_source_sidecar()
    tbl = _make_table_decl(
        kind="actor",
        columns=[
            ColumnDecl(
                name="doctor_key",
                fk=FkClause(to="dim_missing", via="reference"),
            )
        ],
        key=["doctor_key"],
    )
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError, match="is not a declared dimension"):
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )


def test_resolve_table_stable_key_passes() -> None:
    """A table keyed on an invariant channel passes KeyColumnsStable."""
    sidecar = _scd2_derived_source_sidecar()
    tbl = _make_table_decl(
        kind="actor",
        columns=[ColumnDecl(name="id", **{"from": "record_id"})],
        key=["id"],
    )
    config = DimensionalConfig(tables=[tbl])
    resolve_table(
        tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
    )  # must not raise


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — shared fixtures
#
# check_slice_only_where_keys / check_slice_only_column_reads / resolve_table
# consult only the sidecar, never run.duckdb, so these tests skip
# the emit fixtures and parse a bare sidecar dict directly — mirroring
# tests/exporters/test_slice_only.py's own helper.
# ---------------------------------------------------------------------------


def _bare_sidecar(tables: list[dict[str, object]]) -> Sidecar:
    """Build a minimal Sidecar (no DuckDB) for the slice_only-check unit tests."""
    raw: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
        "branches": [
            {"fork_path": "trunk", "parent": None, "forked_at": None, "slice_at": 0}
        ],
        "tables": tables,
    }
    return Sidecar.from_raw(raw)


_SLICE_ONLY_ACTOR_COLUMNS: list[dict[str, object]] = [
    identity_column("record_id", "VARCHAR"),
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    prop_column(
        "prop__tier", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]


def _slice_only_actor_sidecar(
    extra_columns: list[dict[str, object]] | None = None,
) -> Sidecar:
    """Sidecar with one records__actor table carrying a slice_only prop__tier."""
    columns = list(_SLICE_ONLY_ACTOR_COLUMNS)
    if extra_columns:
        columns.extend(extra_columns)
    return _bare_sidecar(
        [
            {
                "name": "records__actor",
                "category": "records",
                "record_kind": "actor",
                "columns": columns,
                "rows": 0,
            }
        ]
    )


def _assert_slice_only_message(message: str, column: str = "prop__tier") -> None:
    """Assert a SliceOnlyColumnRefused message names the base column, class,
    and slice-fact contract clause (design doc § Error-message shapes)."""
    assert f"records__actor.{column}" in message
    assert "temporal_class: slice_only" in message
    assert "known only at the emit's slice" in message


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — from / correlation / value_map.from
# ---------------------------------------------------------------------------


def test_from_refuses_slice_only() -> None:
    """from: reading a slice_only column raises SliceOnlyColumnRefused."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(name="tier", **{"from": "prop__tier"})
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


def test_correlation_refuses_slice_only() -> None:
    """correlation: reading a slice_only column raises."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(name="tier", correlation="prop__tier")
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


def test_value_map_from_refuses_slice_only() -> None:
    """derived.value_map.from: reading a slice_only column raises."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(
        name="tier",
        derived=DerivedSpec(value_map={"from": "prop__tier", "map": {"gold": 1}}),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — derived: timestamp
# ---------------------------------------------------------------------------


def test_derived_timestamp_source_refuses_slice_only() -> None:
    """derived.timestamp.source: reading a slice_only column raises."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(
        name="tier_ts",
        derived=DerivedSpec(timestamp=TimestampSpec(source="prop__tier")),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier_ts"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — derived: elapsed
# ---------------------------------------------------------------------------


def _elapsed_col(
    correlate_on: str = "last_mutation_sim_time",
    start_source: str = "last_mutation_sim_time",
    end_source: str = "last_mutation_sim_time",
    other_where: dict[str, str] | None = None,
) -> ColumnDecl:
    """Build a wait_minutes ColumnDecl with elapsed spec, harmless defaults.

    `other_where` defaults to a harmless non-empty entry — ElapsedSpec now
    requires `other_where` non-empty (Breaking Changes)."""
    return ColumnDecl(
        name="wait",
        derived=DerivedSpec(
            elapsed=ElapsedSpec(
                correlate_on=correlate_on,
                other_where=other_where or {"last_mutation_sim_time": "0"},
                start_source=start_source,
                end_source=end_source,
                unit="minutes",
            )
        ),
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        pytest.param({"correlate_on": "prop__tier"}, id="correlate_on"),
        pytest.param({"start_source": "prop__tier"}, id="start_source"),
        pytest.param({"end_source": "prop__tier"}, id="end_source"),
        pytest.param({"other_where": {"prop__tier": "gold"}}, id="other_where_key"),
    ],
)
def test_derived_elapsed_refuses_slice_only(kwargs: dict[str, object]) -> None:
    """Each derived.elapsed surface refuses a slice_only column."""
    sidecar = _slice_only_actor_sidecar()
    col = _elapsed_col(**kwargs)  # type: ignore[arg-type]
    tbl = _make_table_decl(kind="actor", columns=[col], key=["wait"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — derived: date_parse
# ---------------------------------------------------------------------------


def test_derived_date_parse_from_refuses_slice_only() -> None:
    """derived.date_parse.from: reading a slice_only column
    raises — a date parse source joins the value-read surface list exactly
    as from/correlation/value_map.from do."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(
        name="tier_date",
        derived=DerivedSpec(
            date_parse=DateParseSpec(**{"from": "prop__tier", "format": "%Y-%m-%d"})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier_date"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — date_ref (both shapes)
# ---------------------------------------------------------------------------


def test_date_ref_instant_source_refuses_slice_only() -> None:
    """A `date_ref` instant shape's `source` reading a slice_only
    column raises."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(name="tier_key", date_ref=DateRefSpec(source="prop__tier"))
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier_key"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


def test_date_ref_parse_from_refuses_slice_only() -> None:
    """A `date_ref` parse shape's `from_` reading a slice_only
    VARCHAR column raises."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(
        name="tier_date_key",
        date_ref=DateRefSpec(**{"from": "prop__tier"}, format="%Y-%m-%d"),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier_date_key"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


def test_collect_value_read_sources_bound_shape_returns_empty() -> None:
    """A bound-shape `date_ref` column reads no base column —
    `_collect_value_read_sources` returns an empty list."""
    from fabulexa_forge.exporters.dimensional.validation import (
        _collect_value_read_sources,
    )

    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    assert _collect_value_read_sources(col) == []


def test_slice_only_column_reads_passes_for_bound_shape_on_all_slice_only_kind() -> (
    None
):
    """check_slice_only_column_reads passes for a bound-shape `date_ref`
    column even when every `prop__` column on the kind is slice_only — the
    collector contributes nothing for it to classify."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(name="valid_to_key", date_ref=DateRefSpec(scd_window="valid_to"))
    tbl = _make_table_decl(kind="actor", columns=[col], key=["valid_to_key"])
    check_slice_only_column_reads(
        col, tbl, tbl.source, "records__actor", sidecar
    )  # must not raise


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — derived: decimal / derived: json_precision
# (value-rendering-elections Phase 5)
# ---------------------------------------------------------------------------


def test_derived_decimal_from_refuses_slice_only() -> None:
    """derived.decimal.from: reading a slice_only column raises —
    a decimal source joins the value-read surface list exactly as
    from/correlation/value_map.from do."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(
        name="tier_amount",
        derived=DerivedSpec(
            decimal=DecimalSpec(**{"from": "prop__tier", "as": [4, 3]})
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier_amount"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


def test_derived_json_precision_from_refuses_slice_only() -> None:
    """derived.json_precision.from: reading a slice_only column
    raises."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(
        name="tier_payload",
        derived=DerivedSpec(
            json_precision=JsonPrecisionSpec(
                **{"from": "prop__tier", "leaves": {"discount": 2}}
            )
        ),
    )
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier_payload"])
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — records where key
# ---------------------------------------------------------------------------


def test_where_key_refuses_slice_only() -> None:
    """A records where key resolving to a slice_only column raises."""
    sidecar = _slice_only_actor_sidecar()
    tbl = _make_table_decl(
        kind="actor",
        source_kwargs={"where": {"prop__tier": "gold"}},
    )
    with pytest.raises(ExportError) as exc_info:
        check_slice_only_where_keys(tbl.source, tbl, "records__actor", sidecar)
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused — identity siblings read through their prop__
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def slice_only_reference_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An emit with a slice_only fixed reference `actor.owner` (to `site`) and
    a slice_only any-kind reference `engine__probe.target` (over `site`)."""
    dest = tmp_path_factory.mktemp("slice_only_reference")
    site = TypeDecl(
        name="site", role="dimension", origins=(OriginDecl("listed", "listed"),)
    )
    actor = TypeDecl(
        name="actor",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=reference_columns(
            "owner", "site", history_tracked=False, temporal_class="slice_only"
        ),
    )
    probe = EngineKindDecl(
        name="engine__probe",
        role="fact",
        description="A probe naming a site",
        columns=any_kind_reference_columns(
            "target", ("site",), history_tracked=False, temporal_class="slice_only"
        ),
    )
    write_emit(dest, types=(site, actor), engine_kinds=(probe,), rows={})
    return dest


#: (kind, identity column, its slice_only sibling): on a fixed reference and
#: on an any-kind one, each identity prefix the kind carries.
_SLICE_ONLY_SIBLING_READS = [
    pytest.param("actor", "ref_index__owner", "prop__owner", id="fixed-index"),
    pytest.param(
        "engine__probe", "ref_index__target", "prop__target", id="any-kind-index"
    ),
    pytest.param(
        "engine__probe", "ref_kind__target", "prop__target", id="any-kind-kind"
    ),
]


def _validate_sibling_table(
    emit_dir: Path,
    table_decl: TableDecl,
    surface: str,
    kind: str,
    identity: str,
    sibling: str,
) -> None:
    """resolve_table refuses `table_decl` with SliceOnlyColumnRefused, naming
    the identity column as the read on `surface` and its sibling as the base
    column."""
    expected = slice_only_refusal_message("t", identity, surface, kind, sibling)
    with open_emit(emit_dir) as emit, pytest.raises(ExportError) as exc_info:
        resolve_table(
            table_decl,
            DimensionalConfig(tables=[table_decl]),
            emit.sidecar,
            discard_notice_sink,
            anchor=None,
            election=None,
        )
    assert str(exc_info.value) == expected


@pytest.mark.parametrize(("kind", "identity", "sibling"), _SLICE_ONLY_SIBLING_READS)
def test_identity_sibling_column_read_refused(
    slice_only_reference_dir: Path,
    kind: str,
    identity: str,
    sibling: str,
) -> None:
    """Claim 44: `from: <identity>` is refused when its sibling `prop__<p>` is
    slice_only, the message naming the identity column, then its sibling."""
    columns = [
        ColumnDecl(name="id", **{"from": "record_id"}),
        ColumnDecl(name="reached", **{"from": identity}),
    ]
    tbl = _make_table_decl(kind=kind, columns=columns)
    _validate_sibling_table(
        slice_only_reference_dir, tbl, "column", kind, identity, sibling
    )


@pytest.mark.parametrize(("kind", "identity", "sibling"), _SLICE_ONLY_SIBLING_READS)
def test_identity_sibling_where_key_refused(
    slice_only_reference_dir: Path,
    kind: str,
    identity: str,
    sibling: str,
) -> None:
    """Claim 44: a records where key on `<identity>` is refused when its
    sibling `prop__<p>` is slice_only, naming the key, then its sibling."""
    # A declared value no row holds: `ref_kind__` is checked against its
    # sibling's `references_kinds`, `ref_index__` only for castability.
    value = "site" if identity.startswith("ref_kind__") else "0"
    tbl = _make_table_decl(kind=kind, source_kwargs={"where": {identity: value}})
    _validate_sibling_table(
        slice_only_reference_dir, tbl, "where key", kind, identity, sibling
    )


@pytest.mark.parametrize(("kind", "identity", "sibling"), _SLICE_ONLY_SIBLING_READS)
def test_identity_sibling_key_column_refused(
    slice_only_reference_dir: Path,
    kind: str,
    identity: str,
    sibling: str,
) -> None:
    """Claim 44: a `key` column reading `<identity>` is refused by
    SliceOnlyColumnRefused when its sibling `prop__<p>` is slice_only."""
    columns = [ColumnDecl(name="reached", **{"from": identity})]
    tbl = _make_table_decl(kind=kind, columns=columns, key=["reached"])
    _validate_sibling_table(
        slice_only_reference_dir, tbl, "column", kind, identity, sibling
    )


# ---------------------------------------------------------------------------
# A prop__<type>_type column is an ordinary column
# ---------------------------------------------------------------------------


def test_type_named_column_slice_only_refused() -> None:
    """A prop__<type>_type column marked slice_only is refused like any other
    slice_only column."""
    sidecar = _slice_only_actor_sidecar(
        extra_columns=[
            prop_column(
                "prop__actor_type",
                "VARCHAR",
                history_tracked=False,
                temporal_class="slice_only",
            )
        ]
    )
    col = ColumnDecl(name="actor_type", **{"from": "prop__actor_type"})
    tbl = _make_table_decl(kind="actor", columns=[col], key=["actor_type"])
    with pytest.raises(ExportError, match="temporal_class: slice_only"):
        check_slice_only_column_reads(col, tbl, tbl.source, "records__actor", sidecar)


# ---------------------------------------------------------------------------
# Population scoping — membership/history grain surfaces are classless
# ---------------------------------------------------------------------------


def _membership_and_history_sidecar() -> Sidecar:
    """Sidecar carrying a slice_only records__actor plus a membership table and
    a history table, so membership/history grain surfaces can be exercised
    against a kind whose records columns are (outside their population) all
    slice_only."""
    membership_table = {
        "name": "membership__actor__team",
        "category": "membership",
        "record_kind": "actor",
        "property": "team",
        "columns": [
            identity_column("record_id", "VARCHAR"),
            {"name": "joined_sim_time", "type": "BIGINT"},
            {"name": "left_sim_time", "type": "BIGINT"},
            {"name": "elem__role", "type": "VARCHAR"},
            {"name": "member__actor__kind", "type": "VARCHAR"},
            {"name": "member__actor__id", "type": "VARCHAR"},
        ],
        "rows": 0,
    }
    history_table = {
        "name": "history",
        "category": "fixed",
        "columns": [
            {"name": "kind", "type": "VARCHAR"},
            {"name": "record_id", "type": "VARCHAR"},
            {"name": "property", "type": "VARCHAR"},
            {"name": "sim_time", "type": "BIGINT"},
            {"name": "value", "type": "VARCHAR"},
        ],
        "rows": 0,
    }
    actor_table = {
        "name": "records__actor",
        "category": "records",
        "record_kind": "actor",
        "columns": _SLICE_ONLY_ACTOR_COLUMNS,
        "rows": 0,
    }
    return _bare_sidecar([actor_table, membership_table, history_table])


def test_membership_source_scoping_untouched_by_slice_only_records() -> None:
    """A membership grain's source.where / member surface columns validate
    untouched against a kind whose records columns are slice_only — grain
    surface columns are classless, outside the population."""
    sidecar = _membership_and_history_sidecar()
    col = ColumnDecl(name="role", **{"from": "elem__role"})
    tbl = TableDecl(
        name="fact_team",
        role="fact",
        key=["record_id"],
        source=SourceDecl(
            grain="membership",
            kind="actor",
            property="team",
            where={"elem__role": "surgeon"},
        ),
        columns=[ColumnDecl(name="record_id", **{"from": "record_id"}), col],
    )
    config = DimensionalConfig(tables=[tbl])
    resolve_table(
        tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
    )  # must not raise


def test_history_grain_scoping_untouched_by_slice_only_records() -> None:
    """A history grain's source.property / value scoping validates untouched
    against a kind whose records columns are slice_only — grain surface
    columns are classless, outside the population."""
    sidecar = _membership_and_history_sidecar()
    tbl = TableDecl(
        name="fact_state",
        role="fact",
        key=["record_id"],
        source=SourceDecl(
            grain="history_point",
            kind="actor",
            property="status",
            where={"value": "active"},
        ),
        columns=[
            ColumnDecl(name="record_id", **{"from": "record_id"}),
            ColumnDecl(name="value", **{"from": "value"}),
        ],
    )
    config = DimensionalConfig(tables=[tbl])
    resolve_table(
        tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
    )  # must not raise


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused fires on a full (window=None) compile — always-on
# ---------------------------------------------------------------------------


def test_resolve_table_refuses_slice_only_on_full_compile() -> None:
    """SliceOnlyColumnRefused fires on a full (window=None) resolve_table
    compile — the check is always-on, not incremental-only."""
    sidecar = _slice_only_actor_sidecar()
    col = ColumnDecl(name="tier", **{"from": "prop__tier"})
    tbl = _make_table_decl(kind="actor", columns=[col], key=["tier"])
    config = DimensionalConfig(tables=[tbl])
    with pytest.raises(ExportError) as exc_info:
        resolve_table(
            tbl, config, sidecar, discard_notice_sink, anchor=None, election=None
        )
    _assert_slice_only_message(str(exc_info.value))


# ---------------------------------------------------------------------------
# ReservedPresentationName fires on a full (window=None) compile — always-on
# (the presentation-name posture, Phase 9)
# ---------------------------------------------------------------------------


def test_resolve_table_refuses_last_mutation_sim_time_on_full_compile(
    spanning_dir: Path,
) -> None:
    """An author-named output column last_mutation_sim_time raises at
    load-time naming the fix, on a full (window=None) compile — the
    presentation-name posture is always-on, not incremental-only."""
    with open_emit(spanning_dir) as emit:
        id_col = ColumnDecl(name="id", **{"from": "record_id"})
        bad_col = ColumnDecl(name="last_mutation_sim_time", **{"from": "record_id"})
        tbl = _make_table_decl(columns=[id_col, bad_col], key=["id"])
        config = DimensionalConfig(tables=[tbl])
        with pytest.raises(ExportError, match="last_mutation_sim_time"):
            resolve_table(
                tbl,
                config,
                emit.sidecar,
                discard_notice_sink,
                anchor=None,
                election=None,
            )
