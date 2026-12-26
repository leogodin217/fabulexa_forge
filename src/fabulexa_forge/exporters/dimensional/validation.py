"""Business-rule validation for the dimensional exporter.

Enforces all business rules at build_query_specs time:
SourceTableExists, KeyColumnsDeclared, SourceSelection (a lifecycle's
state column refused as a `where` key, StateColumnAsWhereKey; the records
grain's `state` checked against the lifecycle registry,
`check_state_selection`; a journey grain's `lifecycles` resolved against
it, JourneyLifecycleUnknown), ProjectionColumnExists,
OrdinalRefsSiblings, TimestampSourceAvailable, PredicateValueDeclared,
ExcludedKindNotSourced, ExcludedTableNotSourced, FkTargetIsDim,
ReferencePathResolvable, MembershipEdgeResolvable, Scd2NeedsHistory,
Scd2ColumnModeSupported, Scd2TrackedSiblingRefused, SliceOnlyColumnRefused
(where keys, column reads — identity siblings through their `prop__` — and
fk hops), ReservedPresentationName
(last_mutation_sim_time — always-on, full export included),
ReservedTableName (`_export_meta` / `_export_windows` — always-on, full
export included), KeyColumnsStable (every `key` column a stable row
identity over the whole run — always-on, run last).

The SingleBranch rule is enforced by derivations.require_single_branch (the
stage-wide guard); dimensional calls it but does not own it. The only
non-always-on rule is WindowKeyDuplicate (`windowing.py`), a data guard
that reads the compiled relation.

Each rule is a module-level function taking only what it needs, so each is
independently testable.

On a bundle `corrupt` marked (`Sidecar.forge_corruption` non-empty), a column
the config names but the bundle lacks is not refused: `resolve_table` reports
it with one `column_absent_notice` per (bundle table, column, config site) and
resolves it (Decision 25) — the output column is omitted (and any column
derived from it), a predicate over it (a `where` key, or a `state` entry's
`prop__state__<L>` column, selection-spine.md) matches no row, a type-2 table it left
with no versioning column keeps one version per record, and a table whose key
it takes is omitted with every fk into it. Each site finds its absent names
from the sidecar alone and reads the marker only when one is absent; on an
unmarked bundle every rule runs as before and raises as before.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import (
        ColumnDecl,
        DimensionalConfig,
        KeySurface,
        PredicateValue,
        SourceDecl,
        TableDecl,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.notices import Notice, NoticeSink
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

from fabulexa_forge._sql import is_numeric_type
from fabulexa_forge.anchor import (
    RAW_COUNT,
    REBASE_STEP,
    rebase_hint,
    requires_anchor,
)
from fabulexa_forge.config.models import (
    DurationElection,
    ScdWindowSpec,
    scd_window_bound,
)
from fabulexa_forge.derivations.journey import JOURNEY_COLUMNS
from fabulexa_forge.errors import (
    DateParseSourceColumn,
    DecimalSourceIsDouble,
    ElectionDimKeyDisagrees,
    ExportError,
    InstantSourceIsBigint,
    JsonKeepOnHistoryGrain,
    JsonKeysSourceIsVarchar,
    MembershipOwnerWhereNotConstant,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.dimensional.columns import (
    elapsed_value_types,
    history_grain_value_type,
    history_value_type,
    is_untyped_history_value,
    other_where_property,
    partial_derivation,
    resolve_carried_source_column,
    resolve_date_ref_source,
)
from fabulexa_forge.exporters.dimensional.fk import (
    check_fk_target_is_dim,
    declared_dim,
    find_membership_table,
    fk_where_absent_columns,
    fk_where_membership,
)
from fabulexa_forge.exporters.dimensional.journey import (
    check_journey_where_values,
    journey_lifecycles,
)
from fabulexa_forge.exporters.dimensional.lookup import (
    check_lookup_temporal_safety,
    lookup_terminal,
)
from fabulexa_forge.exporters.dimensional.populations import (
    absent_columns,
    absent_predicate_key_message,
    resolve_fk_surface,
)
from fabulexa_forge.exporters.dimensional.scd import projected_tracked_props
from fabulexa_forge.exporters.election import check_surface_declared, resolve_election
from fabulexa_forge.exporters.instant_formats import (
    is_marked_instant,
    missing_format_line,
    refuse_missing_formats,
)
from fabulexa_forge.exporters.partial_elections import (
    check_partial_source_type,
    partial_source_error,
)
from fabulexa_forge.exporters.reserved_names import (
    RESERVED_PRESENTATION_COLUMN_NAME,
    is_reserved_table_name,
)
from fabulexa_forge.exporters.selection_spine import (
    check_state_selection,
    is_where_key,
    refuse_state_column_where_key,
    split_membership_where,
    where_gate_column,
)
from fabulexa_forge.exporters.slice_only import (
    is_slice_only,
    slice_only_refusal_message,
)
from fabulexa_forge.notices import (
    MATCHES_NO_ROW,
    OMITTED_FROM_OUTPUT,
    column_absent_notice,
)
from fabulexa_forge.predicate_values import (
    check_predicate_value,
    declared_domain,
    history_value_domain,
)
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    lifecycle_state_column,
    ref_sibling_property,
    structural_instant_columns,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Grain surface helpers
# ---------------------------------------------------------------------------

#: Columns always available on a records grain surface.
_RECORDS_BASE_COLS: frozenset[str] = frozenset(
    {
        "fork_path",
        "record_id",
        "active",
        "deactivated_at",
        "last_mutation_sim_time",
    }
)

#: Columns always available on history_point / history_interval grain surfaces.
_HISTORY_BASE_COLS: frozenset[str] = frozenset(
    {
        "fork_path",
        "kind",
        "record_id",
        "property",
        "sim_time",
        "value",
    }
)

#: Columns always available on a membership grain surface.
_MEMBERSHIP_BASE_COLS: frozenset[str] = frozenset(
    {
        "fork_path",
        "record_id",
        "joined_sim_time",
        "left_sim_time",
    }
)

#: The one virtual column the interval grains (history_interval, journey) add.
_LEAD_SIM_TIME = "lead_sim_time"

#: The grains whose rows are intervals of `history` series, each carrying the
#: virtual `lead_sim_time`.
_INTERVAL_GRAINS: frozenset[str] = frozenset({"history_interval", "journey"})

#: Each grain's sidecar table category, for resolving timestamp sources
#: through the reader's structural-temporal surface. history_interval and
#: journey share history_point's category (each reads the `history` table);
#: their virtual `lead_sim_time` column is dimensional's own, layered in
#: separately below.
_GRAIN_CATEGORY: dict[str, str] = {
    "records": "records",
    "history_point": "fixed",
    "history_interval": "fixed",
    "membership": "membership",
    "journey": "fixed",
}

#: Timestamp sources available per grain: each grain's category's structural
#: instant columns, resolved through the reader (`structural_instant_columns`),
#: plus the virtual `lead_sim_time` for the interval grains only.
_TIMESTAMP_SOURCES_BY_GRAIN: dict[str, frozenset[str]] = {
    grain: (
        frozenset(structural_instant_columns(category)) | {_LEAD_SIM_TIME}
        if grain in _INTERVAL_GRAINS
        else frozenset(structural_instant_columns(category))
    )
    for grain, category in _GRAIN_CATEGORY.items()
}


def _resolve_source_table_name(source: "SourceDecl") -> str:
    """Return the sidecar table name a records or history source reads.

    A membership grain's table is located by its sidecar entry instead
    (`find_membership_table`, in `check_source_table_exists`).

    Args:
        source: A records, history_point, history_interval or journey grain
            source (a journey reads `history`).

    Returns:
        The DuckDB table name this source maps to.
    """
    if source.grain == "records":
        return f"records__{source.kind}"
    return "history"


def _grain_projectable_surface(
    source: "SourceDecl",
    sidecar: "Sidecar",
    table_name: str,
) -> frozenset[str]:
    """Return the set of column names projectable from a grain's source.

    Includes sidecar-declared columns for the grain's DuckDB table plus the
    virtual lead_sim_time for history_interval. The journey grain's surface
    is its relation's columns alone (`JOURNEY_COLUMNS`, dimensional.md).

    Args:
        source: The grain source binding.
        sidecar: The open emit's sidecar.
        table_name: The resolved DuckDB source table name.

    Returns:
        All column names available for from/correlation projection.
    """
    if source.grain == "journey":
        return frozenset(JOURNEY_COLUMNS)
    try:
        sidecar_cols = {col.name for col in sidecar.columns(table_name)}
    except TableNotFoundError as exc:
        raise ExportError(
            f"Source table '{table_name}' not found while resolving available columns"
            f" for validation; check the source binding in your scenario config."
        ) from exc

    grain = source.grain
    if grain == "records":
        surface = _RECORDS_BASE_COLS | sidecar_cols
    elif grain == "history_point":
        surface = _HISTORY_BASE_COLS | sidecar_cols
    elif grain == "history_interval":
        surface = _HISTORY_BASE_COLS | sidecar_cols | {_LEAD_SIM_TIME}
    else:
        surface = _MEMBERSHIP_BASE_COLS | sidecar_cols

    return frozenset(surface)


# ---------------------------------------------------------------------------
# Business rules
# ---------------------------------------------------------------------------


def check_source_table_exists(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
) -> str:
    """Enforce SourceTableExists: the grain's DuckDB table is in the sidecar.

    Args:
        table_decl: The output table declaration (its grain source).
        sidecar: The open emit's sidecar.

    Returns:
        The resolved DuckDB table name.

    Raises:
        ExportError: The expected source table is not in the sidecar
            (MembershipEdgeResolvable for a membership grain).
    """
    source = table_decl.source
    if source.grain == "membership":
        return find_membership_table(
            sidecar, source.kind, source.property, table_decl.name
        ).name
    table_name = _resolve_source_table_name(source)
    known = {t.name for t in sidecar.tables()}
    if table_name not in known:
        raise ExportError(
            f"table for source kind '{source.kind}' (grain '{source.grain}')"
            " not found in emit"
        )
    return table_name


def check_key_columns_declared(
    table_decl: "TableDecl",
) -> None:
    """Enforce KeyColumnsDeclared: each key entry names a declared column.

    Args:
        table_decl: The output table declaration.

    Raises:
        ExportError: A key column names an undeclared output column.
    """
    declared = {col.name for col in table_decl.columns}
    for key_col in table_decl.key:
        if key_col not in declared:
            raise ExportError(
                f"key column '{key_col}' is not declared in table '{table_decl.name}'"
            )


def check_projection_column_exists(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    surface: frozenset[str],
) -> None:
    """Enforce ProjectionColumnExists for a single column declaration.

    Checks from, correlation, derived.value_map.from, derived.date_parse.from,
    derived.decimal.from, derived.duration.from, derived.bool_parse.from,
    derived.json_keys.from, and a `date_ref` parse shape's `from_` against the grain
    surface — each derived `from` (and a `date_ref` parse shape's `from_`) resolves off
    the grain's projectable surface exactly as `value_map.from` does.

    Args:
        col_decl: The column declaration being validated.
        table_decl: The output table declaration (for error messages).
        surface: The set of projectable column names for the grain.

    Raises:
        ExportError: A referenced source column is absent from the grain surface.
    """
    src: str | None = None
    if col_decl.from_ is not None:
        src = col_decl.from_
    elif col_decl.correlation is not None:
        src = col_decl.correlation
    elif col_decl.derived is not None and col_decl.derived.value_map is not None:
        src = col_decl.derived.value_map.from_
    elif col_decl.derived is not None and col_decl.derived.date_parse is not None:
        src = col_decl.derived.date_parse.from_
    elif col_decl.derived is not None and col_decl.derived.decimal is not None:
        src = col_decl.derived.decimal.from_
    elif (partial := partial_derivation(col_decl)) is not None:
        src = partial[0]
    elif col_decl.derived is not None and col_decl.derived.json_keys is not None:
        src = col_decl.derived.json_keys.from_
    elif col_decl.date_ref is not None and col_decl.date_ref.from_ is not None:
        src = col_decl.date_ref.from_

    if src is not None and src not in surface:
        raise ExportError(
            f"column '{src}' not found on source of table '{table_decl.name}'"
        )


def check_ordinal_refs_siblings(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
) -> None:
    """Enforce OrdinalRefsSiblings: ordinal partition_by/order_by name sibling columns.

    Args:
        col_decl: The column declaration containing an ordinal derived spec.
        table_decl: The output table declaration (the sibling set).

    Raises:
        ExportError: An ordinal references a column not declared in the same table.
    """
    if col_decl.derived is None or col_decl.derived.ordinal is None:
        return
    ordinal = col_decl.derived.ordinal
    declared = {c.name for c in table_decl.columns}
    for ref in (ordinal.partition_by, ordinal.order_by):
        if ref not in declared:
            raise ExportError(
                f"ordinal in '{table_decl.name}.{col_decl.name}'"
                f" references undeclared column '{ref}'"
            )


def check_timestamp_source_available(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source: "SourceDecl",
    surface: frozenset[str],
) -> None:
    """Enforce TimestampSourceAvailable: derived timestamp source is on the grain.

    The source under test is `derived.timestamp.source` when set, else
    `date_ref.source` when the instant shape is set, else the rule does not
    apply. The accepted timestamp sources per grain are the structural
    columns (`_TIMESTAMP_SOURCES_BY_GRAIN`) and any `prop__<t>` source
    present on the grain surface; for a `derived: timestamp` also a history
    grain's `value` and a membership's `elem__<f>`
    (`check_timestamp_payload_source` holds their type). `created_by_sim_time` is no
    longer accepted — it cannot occur in a sanitised emit, so it now fails like any
    unavailable source.

    Args:
        col_decl: The column declaration with a timestamp derived spec or a
            `date_ref` instant shape.
        table_decl: The output table declaration (for error messages).
        source: The grain source binding.
        surface: The projectable column surface for the grain.

    Raises:
        ExportError: The timestamp source is not available on this grain.
    """
    if col_decl.derived is not None and col_decl.derived.timestamp is not None:
        ts_source = col_decl.derived.timestamp.source
    elif col_decl.date_ref is not None and col_decl.date_ref.source is not None:
        ts_source = col_decl.date_ref.source
    else:
        return

    grain = source.grain

    # The fixed per-grain allowed set
    grain_fixed = _TIMESTAMP_SOURCES_BY_GRAIN.get(grain, frozenset())

    if ts_source in grain_fixed:
        return

    if (
        col_decl.derived is not None
        and ts_source in surface
        and _is_payload_off_records(ts_source, source)
    ):
        return

    # A prop__<t> source: must exist on the grain surface (like ProjectionColumnExists)
    if ts_source.startswith("prop__"):
        if ts_source in surface:
            return
        raise ExportError(
            f"timestamp source '{ts_source}' is not available on grain"
            f" '{grain}' for '{table_decl.name}.{col_decl.name}'"
        )

    # lead_sim_time: history_interval only (already in grain_fixed if so)
    # joined_sim_time / left_sim_time: membership only (already in grain_fixed)
    raise ExportError(
        f"timestamp source '{ts_source}' is not available on grain"
        f" '{grain}' for '{table_decl.name}.{col_decl.name}'"
    )


def _is_payload_off_records(column: str, source: "SourceDecl") -> bool:
    """Whether a grain-surface column is a history grain's `value` or a
    membership's `elem__<f>`: payload that is no `prop__` column."""
    if source.grain == "membership":
        return column.startswith("elem__")
    return column == "value" and source.grain in ("history_point", "history_interval")


def check_timestamp_payload_source(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce InstantSourceIsBigint: a `derived: timestamp` over a history
    grain's `value` or a membership's field reads a BIGINT.

    A `value` whose property a corrupt run dropped has no type and is read as
    BIGINT (`is_untyped_history_value`).

    Args:
        col_decl: The column declaration.
        table_decl: The output table declaration.
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Raises:
        InstantSourceIsBigint: The source's declared type is another.
    """
    if col_decl.derived is None or col_decl.derived.timestamp is None:
        return
    column = col_decl.derived.timestamp.source
    if not _is_payload_off_records(column, table_decl.source):
        return
    if is_untyped_history_value(table_decl.source, sidecar, column):
        return
    sql_type = _resolve_grain_source_type(
        column, table_decl, source_table_name, sidecar
    )
    if sql_type != "BIGINT":
        raise InstantSourceIsBigint(
            f"timestamp column '{col_decl.name}' on '{table_decl.name}': instant"
            f" rendering requires a BIGINT sim-time source (got {sql_type})"
        )


def check_date_ref_window_bound_on_scd2(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
) -> None:
    """Enforce DateRefWindowBoundRequiresScd2: a bound-shape `date_ref`
    declares on an `scd: type2` table.

    Always-on, full export included; a pure function of the declaration.
    The version window the shape addresses exists only on a versioned dim.
    Run by `resolve_table`'s per-column loop ahead of
    `check_temporal_render_requires_anchor` (§ Validation Rules — rule
    ordering).

    Args:
        col_decl: The column declaration.
        table_decl: The output table declaration.

    Raises:
        ExportError: `col_decl.date_ref.scd_window` is set and
            `table_decl.scd != "type2"`. Message: "column '{name}' on table
            '{table}': date_ref scd_window: {bound} addresses the SCD-2
            version window, and the table is not scd: type2".
    """
    if col_decl.date_ref is None or col_decl.date_ref.scd_window is None:
        return
    if table_decl.scd == "type2":
        return
    raise ExportError(
        f"column '{col_decl.name}' on table '{table_decl.name}': date_ref"
        f" scd_window: {col_decl.date_ref.scd_window} addresses the SCD-2"
        " version window, and the table is not scd: type2"
    )


def check_temporal_render_requires_anchor(
    col_decl: "ColumnDecl",
    anchor: "EffectiveAnchor | None",
) -> None:
    """Enforce TemporalRenderRequiresAnchor: an explicit election needs an anchor.

    Covers `derived: timestamp` with `as` set (the mode-definitional default
    `timestamp` rendering, absence detection, is exempt), a `lookup` with `as`,
    the `scd_window` object form (always an explicit election — the object form
    exists to elect), and a `date_ref` instant or bound shape (each always an explicit
    `date` election). `elapsed: interval`, `date_parse`, and a `date_ref`
    parse shape are exempt: a duration is a physical delta and a parse reads
    no sim_time (§ Anchor requirement).

    Args:
        col_decl: The column declaration.
        anchor: The resolved EffectiveAnchor, or None.

    Raises:
        TemporalRenderRequiresAnchor: An explicit election is set and no
            anchor resolved.
    """
    if anchor is not None:
        return

    render: TemporalRender | None = None
    if col_decl.date_ref is not None and (
        col_decl.date_ref.source is not None or col_decl.date_ref.scd_window is not None
    ):
        render = "date"
    elif col_decl.derived is not None:
        derived = col_decl.derived
        if derived.timestamp is not None and derived.timestamp.as_ is not None:
            render = derived.timestamp.as_
        elif isinstance(derived.scd_window, ScdWindowSpec):
            render = derived.scd_window.as_
    elif col_decl.lookup is not None:
        render = col_decl.lookup.as_

    if render is not None and requires_anchor(render):
        raise TemporalRenderRequiresAnchor(
            f"column '{col_decl.name}': temporal rendering '{render}' requires"
            " a resolved anchor; this emit declares no runtime calendar and"
            f" none was supplied{rebase_hint(render)}"
        )


def _resolve_grain_source_type(
    from_: str,
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> str | None:
    """Resolve a grain-surface source column's declared DuckDB type, or None.

    A history grain's `value` has its property's declared type
    (`history_grain_value_type`), the type `value_map`'s literal typing reads
    too. Any other column's is the sidecar's for the resolved source table. A
    structural, virtual, or grain-constant source with no matching sidecar
    column returns None — no declared type behind it. Shared by the typed
    derived-source gates (`date_parse`, `decimal`, `duration`, `bool_parse`,
    `json_keys`).

    Args:
        from_: The source column's name (source spelling).
        table_decl: The output table declaration; its source types a history
            grain's `value`.
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Returns:
        The column's declared DuckDB type, or None when no sidecar column
        by that name exists on the source table.
    """
    value_type = history_grain_value_type(table_decl.source, sidecar, from_)
    if value_type is not None:
        return value_type
    try:
        cols = sidecar.columns(source_table_name)
    except TableNotFoundError:
        return None
    for col_spec in cols:
        if col_spec.name == from_:
            return col_spec.type
    return None


def check_date_parse_source_column(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce DateParseSourceColumn: the parse source is a declared VARCHAR column.

    Reads `derived.date_parse.from_` or a `date_ref` parse shape's `from_`.
    Existence/resolution is ProjectionColumnExists' (`from` resolves off the
    grain's projectable surface exactly as `value_map.from` does); this rule
    additionally requires the resolved column carry a declared VARCHAR type.

    Args:
        col_decl: The column declaration potentially containing a date_parse
            spec or a `date_ref` parse shape.
        table_decl: The output table declaration (for error messages).
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Raises:
        DateParseSourceColumn: The resolved source column carries no declared
            VARCHAR type.
    """
    if col_decl.derived is not None and col_decl.derived.date_parse is not None:
        dp_from = col_decl.derived.date_parse.from_
    elif col_decl.date_ref is not None and col_decl.date_ref.from_ is not None:
        dp_from = col_decl.date_ref.from_
    else:
        return

    resolved_type = _resolve_grain_source_type(
        dp_from, table_decl, source_table_name, sidecar
    )
    if resolved_type is None or resolved_type.upper() != "VARCHAR":
        got = resolved_type if resolved_type is not None else "no declared type"
        raise DateParseSourceColumn(
            f"date_parse column '{col_decl.name}' on '{table_decl.name}':"
            f" source must be an existing VARCHAR column (got {got})"
        )


def check_decimal_source_column(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce DecimalSourceIsDouble: the decimal source is a declared DOUBLE column.

    Existence/resolution is ProjectionColumnExists' (`from` resolves off the
    grain's projectable surface exactly as `value_map.from` does); this rule
    additionally requires the resolved column carry a declared DOUBLE type —
    the contract's one floating-point type. A history grain's `value` whose
    property a corrupt run dropped has no type and is read as DOUBLE
    (`is_untyped_history_value`).

    Args:
        col_decl: The column declaration potentially containing a decimal spec.
        table_decl: The output table declaration (for error messages).
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Raises:
        DecimalSourceIsDouble: The resolved source column carries no declared
            DOUBLE type.
    """
    if col_decl.derived is None or col_decl.derived.decimal is None:
        return

    dec_from = col_decl.derived.decimal.from_
    if is_untyped_history_value(table_decl.source, sidecar, dec_from):
        return
    resolved_type = _resolve_grain_source_type(
        dec_from, table_decl, source_table_name, sidecar
    )
    if resolved_type is None or resolved_type.upper() != "DOUBLE":
        got = resolved_type if resolved_type is not None else "no declared type"
        raise DecimalSourceIsDouble(
            f"decimal column '{col_decl.name}' on '{table_decl.name}':"
            f" source must be an existing DOUBLE column (got {got})"
        )


def check_partial_source_column(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce DurationSourceIsInteger and BoolParseSourceIsVarchar: a duration
    source is a payload column of a declared integer type, a bool_parse source
    one of the declared type VARCHAR.

    Existence/resolution is ProjectionColumnExists'. A structural column is
    refused whatever its type: it is an instant, an index or an id. A history
    grain's `value` whose property a corrupt run dropped has no type and is read
    as the election's source type (`is_untyped_history_value`).

    Args:
        col_decl: The column declaration potentially containing a duration or
            bool_parse spec.
        table_decl: The output table declaration (for error messages).
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Raises:
        DurationSourceIsInteger: A duration's source is a structural column, or
            carries no declared integer type.
        BoolParseSourceIsVarchar: A bool_parse's source is a structural column,
            or is not declared VARCHAR.
    """
    partial = partial_derivation(col_decl)
    if partial is None:
        return

    source_column, election = partial
    if is_untyped_history_value(table_decl.source, sidecar, source_column):
        return
    form = "duration" if isinstance(election, DurationElection) else "bool_parse"
    subject = f"{form} column '{col_decl.name}' on '{table_decl.name}'"
    is_payload = source_column.startswith(("prop__", "elem__")) or (
        history_grain_value_type(table_decl.source, sidecar, source_column) is not None
    )
    if not is_payload:
        raise partial_source_error(
            subject, election, source_column, "a structural column"
        )
    check_partial_source_type(
        subject,
        election,
        _resolve_grain_source_type(
            source_column, table_decl, source_table_name, sidecar
        ),
    )


def check_json_keys_source_column(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce JsonKeysSourceIsVarchar: the source is a declared VARCHAR column.

    Existence/resolution is ProjectionColumnExists' (`from` resolves off the
    grain's projectable surface exactly as `value_map.from` does); this rule
    additionally requires the resolved column carry a declared VARCHAR type.

    Args:
        col_decl: The column declaration potentially containing a
            json_keys spec.
        table_decl: The output table declaration (for error messages).
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Raises:
        JsonKeysSourceIsVarchar: The resolved source column carries no
            declared VARCHAR type.
    """
    if col_decl.derived is None or col_decl.derived.json_keys is None:
        return

    source_column = col_decl.derived.json_keys.from_
    resolved_type = _resolve_grain_source_type(
        source_column, table_decl, source_table_name, sidecar
    )
    if resolved_type is None or resolved_type.upper() != "VARCHAR":
        got = resolved_type if resolved_type is not None else "no declared type"
        raise JsonKeysSourceIsVarchar(
            f"column '{col_decl.name}' on '{table_decl.name}':"
            f" json_keys requires a VARCHAR JSON column (got {got})"
        )


def check_json_keep_grain(col_decl: "ColumnDecl", table_decl: "TableDecl") -> None:
    """Enforce JsonKeepOnHistoryGrain: no `json_keys.keep` on a history grain.

    Such a grain has one row per write, so a write to a left-out key would be
    a row. `round` alone is available there.

    Args:
        col_decl: The column declaration potentially containing a json_keys
            spec.
        table_decl: The output table declaration.

    Raises:
        JsonKeepOnHistoryGrain: The column sets `keep` and the table's grain
            is `history_point` or `history_interval`.
    """
    if col_decl.derived is None or col_decl.derived.json_keys is None:
        return
    grain = table_decl.source.grain
    if col_decl.derived.json_keys.keep is not None and grain in (
        "history_point",
        "history_interval",
    ):
        raise JsonKeepOnHistoryGrain(
            f"column '{col_decl.name}' on '{table_decl.name}': json_keys.keep is"
            f" not available on a {grain} grain, which has one row per write;"
            " use an scd: type2 dimension"
        )


def check_elapsed_columns_exist(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce ElapsedColumnsExist: all elapsed column references exist on the table.

    Validates that correlate_on, start_source, end_source, and every key in
    other_where all exist as columns on the source table.

    Args:
        col_decl: The column declaration potentially containing an elapsed spec.
        table_decl: The output table declaration (for error messages).
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar (to look up column names).

    Raises:
        ExportError: Any referenced column is absent from the source table.
    """
    if col_decl.derived is None or col_decl.derived.elapsed is None:
        return

    el = col_decl.derived.elapsed
    try:
        col_names = {cs.name for cs in sidecar.columns(source_table_name)}
    except Exception as exc:
        from fabulexa_forge.reader.errors import TableNotFoundError

        if isinstance(exc, TableNotFoundError):
            raise ExportError(
                f"elapsed column '{col_decl.name}' in '{table_decl.name}':"
                f" source table '{source_table_name}' not found in sidecar"
            ) from exc
        raise

    for ref_name, ref_col in [
        ("correlate_on", el.correlate_on),
        ("start_source", el.start_source),
        ("end_source", el.end_source),
    ]:
        if ref_col not in col_names:
            raise ExportError(
                f"elapsed column '{col_decl.name}' in '{table_decl.name}':"
                f" {ref_name} '{ref_col}' not found"
                f" on source table '{source_table_name}'"
            )

    for disc_col in el.other_where:
        if disc_col not in col_names:
            raise ExportError(
                f"elapsed column '{col_decl.name}' in '{table_decl.name}':"
                f" other_where key '{disc_col}' not found"
                f" on source table '{source_table_name}'"
            )


def check_elapsed_bounds_are_numeric(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce ElapsedBoundIsSimTime: each elapsed bound is a sim time or
    another number.

    A bound is nanoseconds of sim time, so its declared type is numeric
    (`is_numeric_type`). Every other type is refused: a `DATE` names a day,
    and placing it on that clock would invent a time of day and a zone. Over
    `history`, `value` has the type of the one property its rows are of, the
    one the bound is read in (`elapsed_value_types`); rows of no one property
    of the grain's kind hold text. Runs after `check_elapsed_columns_exist`.

    Args:
        col_decl: The column declaration potentially containing an elapsed spec.
        table_decl: The output table declaration.
        source_table_name: The grain's resolved DuckDB table.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: `start_source` or `end_source` is declared another type;
            the message names the bound's config path and the type.
    """
    if col_decl.derived is None or col_decl.derived.elapsed is None:
        return
    el = col_decl.derived.elapsed
    start_value_type, end_value_type = (
        elapsed_value_types(el, table_decl.source, sidecar)
        if source_table_name == "history"
        else (None, None)
    )
    col_types = {c.name: c.type for c in sidecar.columns(source_table_name)}
    for field, column, value_type in (
        ("start_source", el.start_source, start_value_type),
        ("end_source", el.end_source, end_value_type),
    ):
        sql_type = value_type or col_types[column]
        if not is_numeric_type(sql_type):
            raise ExportError(
                f"dimensional.tables[{table_decl.name}].columns[{col_decl.name}]"
                f".derived.elapsed.{field}: '{column}' is {sql_type} here, and an"
                " elapsed is measured between two sim times (nanoseconds); name a"
                " sim time or a numeric column, or deliver this one as a column of"
                " its own and compute with it in the exported data"
            )


def _check_predicate_map(
    where: "Mapping[str, PredicateValue]",
    table: "TableSpec",
    where_path: str,
    sidecar: "Sidecar",
) -> None:
    """The shared value check over one predicate mapping on one table: each
    key the table carries is checked against its sidecar type and its
    `declared_domain`, located `<where_path>.<key>`. A key the table lacks is
    left to the rule that refuses it (PredicateKeyDeclared, the
    membership-edge column rule).

    Args:
        where: Column -> predicate value.
        table: The table the keys name columns of.
        where_path: The mapping's config path.
        sidecar: The open emit's sidecar.

    Raises:
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
    """
    col_types = {c.name: c.type for c in table.columns}
    for key, value in where.items():
        if key in col_types:
            check_predicate_value(
                value,
                declared_domain(sidecar, table, key),
                col_types[key],
                f"{where_path}.{key}",
            )


def check_source_where_values(
    table_decl: "TableDecl", source_table_name: str, sidecar: "Sidecar"
) -> None:
    """Enforce PredicateValueDeclared over the grain's `source.where`, at
    load, before any SQL runs.

    A records grain checks each key against the grain table's column (its
    type, its `declared_domain`); a membership grain its element / member
    keys against the membership table and its owner keys against the owner
    kind's records table (row-predicates.md). A history grain's `value`
    checks against the property's own records column: its type for
    castability, the one the condition reads the value in
    (`history_value_condition`), and `history_value_domain` for the domain. A
    journey grain's keys check per `check_journey_where_values`.

    Args:
        table_decl: The output table declaration.
        source_table_name: The grain's resolved DuckDB table.
        sidecar: The open emit's sidecar.

    Raises:
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
    """
    source = table_decl.source
    if source.where is None:
        return
    where_path = f"dimensional.tables[{table_decl.name}].source.where"
    if source.grain == "records":
        _check_predicate_map(
            source.where, sidecar.table(source_table_name), where_path, sidecar
        )
        return
    if source.grain == "membership":
        membership_where, owner_where = split_membership_where(source.where)
        _check_predicate_map(
            membership_where, sidecar.table(source_table_name), where_path, sidecar
        )
        _check_predicate_map(
            owner_where,
            sidecar.table(f"{RECORDS_TABLE_PREFIX}{source.kind}"),
            where_path,
            sidecar,
        )
        return
    if source.grain == "journey":
        check_journey_where_values(
            sidecar, table_decl, journey_lifecycles(sidecar, table_decl), source.where
        )
        return
    assert source.property is not None, "a history grain carries its property"
    column = f"{PROP_PREFIX}{source.property}"
    col_types = {c.name: c.type for c in sidecar.columns(f"records__{source.kind}")}
    if column in col_types:
        check_predicate_value(
            source.where["value"],
            history_value_domain(sidecar, source.kind, source.property),
            col_types[column],
            f"{where_path}.value",
        )


def check_fk_where_values(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    destination: "TableDecl",
    sidecar: "Sidecar",
) -> None:
    """Enforce PredicateValueDeclared over a membership foreign key's
    `fk.where`, against the edge's membership table. An edge that does not
    resolve is left to MembershipEdgeResolvable.

    Args:
        col_decl: The FK column declaration.
        table_decl: The output table declaration.
        destination: The fk's destination dim declaration.
        sidecar: The open emit's sidecar.

    Raises:
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
    """
    assert col_decl.fk is not None
    if col_decl.fk.where is None:
        return
    membership = fk_where_membership(
        col_decl, table_decl.source.kind, destination, sidecar
    )
    if membership is None:
        return
    _check_predicate_map(
        col_decl.fk.where,
        membership,
        f"dimensional.tables[{table_decl.name}].columns[{col_decl.name}].fk.where",
        sidecar,
    )


def check_other_where_values(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce PredicateValueDeclared over an elapsed column's `other_where`,
    against the grain's source table. Runs after `check_elapsed_columns_exist`,
    which refuses a key the table lacks: every key is looked up unguarded, where
    `_check_predicate_map` skips an absent one. Over `history`, where the rows
    are of one property (`other_where_property`), `value` is typed as the
    condition reads it (`history_value_type`) and checked against that
    property's `history_value_domain`, as a history grain's is.

    Args:
        col_decl: The column declaration.
        table_decl: The output table declaration.
        source_table_name: The grain's resolved DuckDB table.
        sidecar: The open emit's sidecar.

    Raises:
        StateColumnAsWhereKey: A key is `prop__state__<L>` of a lifecycle the
            grain's kind runs (read only through `state`).
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
    """
    if col_decl.derived is None or col_decl.derived.elapsed is None:
        return
    other_where = col_decl.derived.elapsed.other_where
    where_path = (
        f"dimensional.tables[{table_decl.name}].columns[{col_decl.name}]"
        ".derived.elapsed.other_where"
    )
    for key in other_where:
        refuse_state_column_where_key(
            sidecar, table_decl.source.kind, key, f"{where_path}.{key}"
        )
    table = sidecar.table(source_table_name)
    col_types = {c.name: c.type for c in table.columns}
    domains = {key: declared_domain(sidecar, table, key) for key in other_where}
    if source_table_name == "history" and "value" in other_where:
        kind = table_decl.source.kind
        property_name = other_where_property(other_where, kind, sidecar)
        if property_name is not None:
            col_types["value"] = history_value_type(sidecar, kind, property_name)
            records_columns = sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}")
            if any(c.name == f"{PROP_PREFIX}{property_name}" for c in records_columns):
                domains["value"] = history_value_domain(sidecar, kind, property_name)
    for key, value in other_where.items():
        check_predicate_value(
            value,
            domains[key],
            col_types[key],
            f"{where_path}.{key}",
        )


def check_source_selection(table_decl: "TableDecl", sidecar: "Sidecar") -> None:
    """Enforce SourceSelection over the grain source, before the absent-key
    rule and every other predicate rule.

    A `where` key naming a lifecycle's state column is refused
    (row-predicates.md) — every key of a records or history grain, the owner keys of a
    membership grain (`split_membership_where`) — before the membership
    owner-key gate, so the author is pointed at `state`. A records grain's
    `state` is checked against the kind's lifecycles and each lifecycle's
    states (`check_state_selection`), on every bundle, so an unknown
    lifecycle is refused rather than read as an absent column. A journey
    grain's `lifecycles` resolve against the kind's lifecycles
    (`journey_lifecycles`).

    Args:
        table_decl: The output table declaration.
        sidecar: The open emit's sidecar.

    Raises:
        JourneyLifecycleUnknown: A journey `lifecycles` entry is not a
            lifecycle of the kind, or the kind is not a declared type.
        StateColumnAsWhereKey: A `where` key is `prop__state__<L>` of a
            lifecycle the kind runs.
        StateLifecycleUnknown, PredicateValueOutsideDomain,
            PredicateSelectsNothing: The `state` fails
            `check_state_selection`.
    """
    source = table_decl.source
    location = f"dimensional.tables[{table_decl.name}].source"
    where = source.where or {}
    keys = split_membership_where(where)[1] if source.grain == "membership" else where
    for key in keys:
        refuse_state_column_where_key(
            sidecar, source.kind, key, f"{location}.where.{key}"
        )
    if source.state is not None:
        check_state_selection(sidecar, source.kind, source.state, location)
    if source.grain == "journey":
        journey_lifecycles(sidecar, table_decl)


def check_membership_where_keys(
    source: "SourceDecl", table_decl: "TableDecl", sidecar: "Sidecar"
) -> None:
    """Enforce the membership grain's owner-key gate (row-predicates.md): a `where` key
    that is not an element / member column (`split_membership_where`) reads
    the owner's records row through the selection spine, so it must be a
    column row selection can read (`is_where_key`) whose gating column
    (`where_gate_column`) is creation-constant. A key a table lacks is left
    to PredicateKeyDeclared (and to Decision 25 on a marked bundle). No-op
    unless grain is membership with a `where`.

    Args:
        source: The grain source binding.
        table_decl: The output table declaration (for error messages).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: An owner key names a column row selection cannot read
            (a structural membership column, an identity or lifecycle column,
            a bare name).
        MembershipOwnerWhereNotConstant: An owner key's gating column is
            tracked or slice_only.
        TemporalClassUnavailableError: Propagated.
    """
    if source.grain != "membership" or not source.where:
        return
    _membership_where, owner_where = split_membership_where(source.where)
    records_table = f"{RECORDS_TABLE_PREFIX}{source.kind}"
    present = {col.name for col in sidecar.columns(records_table)}
    for key in owner_where:
        if not is_where_key(key):
            raise ExportError(
                f"output table '{table_decl.name}': membership where key '{key}'"
                " is neither an element or member column of the collection nor a"
                f" records column of owner kind '{source.kind}' that row"
                " selection can read"
            )
        gate_column = where_gate_column(key)
        if key not in present or gate_column is None:
            continue
        temporal_class = sidecar.temporal_class(records_table, gate_column)
        if temporal_class != "constant":
            raise MembershipOwnerWhereNotConstant(
                f"output table '{table_decl.name}': membership where key '{key}'"
                f" reads owner column '{gate_column}' of kind '{source.kind}',"
                f" which is temporal_class: {temporal_class}; an owner key must"
                " be creation-constant"
            )


def check_slice_only_where_keys(
    source: "SourceDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce SliceOnlyColumnRefused over records `where` keys.

    Row membership derives from the value, so a slice_only `where`
    key is refused, as is a `ref_index__<p>` / `ref_kind__<p>` key whose
    sibling `prop__<p>` is slice_only. No-op unless grain is records with a
    `where`.

    Args:
        source: The grain source binding.
        table_decl: The output table declaration (for error messages).
        source_table_name: The resolved DuckDB source table name (unused;
            kept for the check's sibling signature symmetry).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A `where` key resolves to a slice_only column.
        TemporalClassUnavailableError: Propagated.
    """
    if source.grain != "records" or not source.where:
        return
    for where_key in source.where:
        reached = _slice_only_column_reached(sidecar, source.kind, where_key)
        if reached is not None:
            raise ExportError(
                slice_only_refusal_message(
                    table_decl.name, where_key, "where key", source.kind, reached
                )
            )


def _slice_only_column_reached(
    sidecar: "Sidecar", kind: str, column_name: str
) -> str | None:
    """The slice_only column a read of `column_name` reaches, or None.

    A `ref_index__<p>` / `ref_kind__<p>` identity sibling takes its sibling
    `prop__<p>`'s class (it changes only with it), so the read reaches the
    sibling; every other name reaches itself.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records-category kind owning the column.
        column_name: The read's column name.

    Returns:
        The slice_only column name the read reaches, or None when it reaches
        none.

    Raises:
        TemporalClassUnavailableError: Propagated from `is_slice_only`.
    """
    sibling = ref_sibling_property(column_name)
    reached = sibling if sibling is not None else column_name
    return reached if is_slice_only(sidecar, kind, reached) else None


def _labeled_value_reads(col_decl: "ColumnDecl") -> list[tuple[str, str]]:
    """Every grain-surface source-column read of a column, with its config key.

    The one enumeration behind `_collect_value_read_sources` (the names) and
    the marked-bundle absent-input reading (`_absent_input`, which labels a
    notice's site with the key): `from`, `correlation`, `value_map` /
    `date_parse` / `decimal` / `duration` / `bool_parse` / `json_keys` `from`,
    `timestamp` `source`,
    elapsed `correlate_on` / `start_source` / `end_source` / `other_where`
    keys, and a `date_ref`'s `source` or `from`.

    Args:
        col_decl: The column declaration.

    Returns:
        (source-column name, config key as the author wrote it), declaration
        order.
    """
    reads: list[tuple[str, str]] = []
    if col_decl.from_ is not None:
        reads.append((col_decl.from_, "from"))
    if col_decl.correlation is not None:
        reads.append((col_decl.correlation, "correlation"))
    if col_decl.derived is not None:
        derived = col_decl.derived
        if derived.value_map is not None:
            reads.append((derived.value_map.from_, "from"))
        if derived.timestamp is not None:
            reads.append((derived.timestamp.source, "source"))
        if derived.elapsed is not None:
            reads.append((derived.elapsed.correlate_on, "correlate_on"))
            reads.append((derived.elapsed.start_source, "start_source"))
            reads.append((derived.elapsed.end_source, "end_source"))
            reads.extend((key, "other_where") for key in derived.elapsed.other_where)
        if derived.date_parse is not None:
            reads.append((derived.date_parse.from_, "from"))
        if derived.decimal is not None:
            reads.append((derived.decimal.from_, "from"))
        partial = partial_derivation(col_decl)
        if partial is not None:
            reads.append((partial[0], "from"))
        if derived.json_keys is not None:
            reads.append((derived.json_keys.from_, "from"))
    if col_decl.date_ref is not None:
        date_ref_source = resolve_date_ref_source(col_decl.date_ref)
        if date_ref_source is not None:
            field = "source" if col_decl.date_ref.source is not None else "from"
            reads.append((date_ref_source, field))
    return reads


def _collect_value_read_sources(col_decl: "ColumnDecl") -> list[str]:
    """Collect every source-column name a column declaration's value derives from.

    Covers from, correlation, resolved value_map.from, derived: timestamp
    source, derived: elapsed correlate_on/start_source/end_source/
    other_where keys, derived: date_parse.from, derived: decimal.from,
    derived: duration.from, derived: bool_parse.from, derived: json_keys.from, and
    date_ref.source / date_ref.from_ (whichever is set) — the exhaustive
    SliceOnlyColumnRefused value-read surface (lookup and fk hops are checked
    separately). Each derived source is a value-read like any other: it joins this
    surface list, so deriving from a slice_only column is refused at plan time (§ The
    declared date parse). A bound-shape `date_ref` contributes no name — it
    reads no base column — so `check_slice_only_column_reads` sees nothing
    to classify for it.

    Args:
        col_decl: The column declaration.

    Returns:
        Every referenced source-column name, in declaration order.
    """
    return [name for name, _ in _labeled_value_reads(col_decl)]


def check_slice_only_column_reads(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source: "SourceDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce SliceOnlyColumnRefused over one column's own value-reads.

    Covers from, correlation, resolved value_map.from, derived: timestamp
    source, derived: elapsed correlate_on/start_source/end_source/other_where
    keys. Only prop__-named references on the kind's records table are in the
    population (the predicate scopes), a `ref_index__<p>` / `ref_kind__<p>`
    read through its sibling `prop__<p>`; membership/history grain surface
    columns are classless and pass untouched. lookup is
    check_lookup_temporal_safety's; fk hops are check_fk_slice_only's.
    Always-on — runs in full and windowed exports alike.

    Args:
        col_decl: The column declaration being validated.
        table_decl: The output table declaration (for error messages).
        source: The grain source binding (source.kind owns the column).
        source_table_name: The resolved DuckDB source table name (unused;
            kept for the check's sibling signature symmetry).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A read resolves to a slice_only column;
            message names output table.column, base table.column, the
            class, and the slice-only contract fact.
        TemporalClassUnavailableError: Propagated.
    """
    for ref in _collect_value_read_sources(col_decl):
        reached = _slice_only_column_reached(sidecar, source.kind, ref)
        if reached is None:
            continue
        # An identity-sibling read names the identity column, then its sibling.
        output_column = col_decl.name if reached == ref else ref
        raise ExportError(
            slice_only_refusal_message(
                table_decl.name, output_column, "column", source.kind, reached
            )
        )


def check_excluded_kind_not_sourced(
    table_decl: "TableDecl",
    config: "DimensionalConfig",
) -> None:
    """Enforce ExcludedKindNotSourced: no declared table sources an excluded kind.

    Args:
        table_decl: The output table declaration.
        config: The dimensional config (for exclude.kinds).

    Raises:
        ExportError: A declared table sources an excluded kind.
    """
    if config.exclude is None or not config.exclude.kinds:
        return
    kind = table_decl.source.kind
    if kind in config.exclude.kinds:
        raise ExportError(f"table '{table_decl.name}' sources excluded kind '{kind}'")


def check_exclude_names_declared(
    config: "DimensionalConfig",
    sidecar: "Sidecar",
) -> None:
    """Enforce ExcludeNamesDeclared: every `exclude.kinds` entry is a record
    kind of the emit and every `exclude.tables` entry one of its tables, so a
    misspelt or stale name is refused rather than excluding nothing.

    Args:
        config: The dimensional config (for exclude).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: An entry names a kind or table the sidecar does not declare.
    """
    if config.exclude is None:
        return
    kinds = set(sidecar.record_kinds())
    for kind in config.exclude.kinds or ():
        if kind not in kinds:
            raise ExportError(
                f"exclude.kinds names {kind!r}, which is not a record kind of this emit"
            )
    tables = {table.name for table in sidecar.tables()}
    for table in config.exclude.tables or ():
        if table not in tables:
            raise ExportError(
                f"exclude.tables names {table!r}, which is not a table of this emit"
            )


def check_excluded_table_not_sourced(
    table_decl: "TableDecl",
    source_table_name: str,
    config: "DimensionalConfig",
) -> None:
    """Enforce ExcludedTableNotSourced: no table sources an excluded sidecar table.

    Args:
        table_decl: The output table declaration.
        source_table_name: The resolved DuckDB table name for this table's source.
        config: The dimensional config (for exclude.tables).

    Raises:
        ExportError: A declared table's source resolves to an excluded sidecar table.
    """
    if config.exclude is None or not config.exclude.tables:
        return
    if source_table_name in config.exclude.tables:
        raise ExportError(
            f"table '{table_decl.name}' sources excluded sidecar table"
            f" '{source_table_name}'"
        )


def _check_scd2_versionable(table_decl: "TableDecl", sidecar: "Sidecar") -> None:
    """Scd2NeedsHistory's first two refusals: a flag-absent emit, and no
    `derived: scd_window` `valid_from` column in `key`.

    Run alone for a type-2 table a marked bundle left with no versioning
    column (it keeps one version per record, so the third refusal does not
    apply); `check_scd2_needs_history` runs it first.

    Args:
        table_decl: The output table declaration (must be scd: type2).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: Either refusal.
    """
    # Refuse flag-absent emits — the SCD-2 reconstruction is flag-only.
    if not sidecar.history_tracked_available():
        raise ExportError(
            f"scd type2 table '{table_decl.name}' requires the history_tracked"
            " flag on prop__ columns; re-emit with history_tracked to use scd:"
            " type2"
        )

    key_set = set(table_decl.key)
    if not any(
        col_decl.name in key_set
        and col_decl.derived is not None
        and scd_window_bound(col_decl.derived.scd_window) == "valid_from"
        for col_decl in table_decl.columns
    ):
        raise ExportError(
            f"scd type2 table '{table_decl.name}' needs a valid_from scd_window"
            " column in its key"
        )


def check_scd2_needs_history(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce Scd2NeedsHistory: an scd: type2 table can be versioned.

    Refuses, in this order: a flag-absent emit (re-emit with history_tracked to
    use scd: type2); no `derived: scd_window` `valid_from` column in `key`; and a
    table projecting no history-tracked column (`projected_tracked_props` empty),
    whatever its kind declares — it has no version boundaries.

    Args:
        table_decl: The output table declaration (must be scd: type2).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: Any of the three refusals above; also when
            source_table_name is not in the sidecar.
    """
    _check_scd2_versionable(table_decl, sidecar)

    try:
        tracked = projected_tracked_props(table_decl, sidecar, source_table_name)
    except TableNotFoundError as exc:
        raise ExportError(
            f"Source table '{source_table_name}' not found while checking"
            f" history-tracked columns; check the source binding in your"
            f" scenario config."
        ) from exc
    if not tracked:
        raise ExportError(
            f"scd type2 table '{table_decl.name}' projects no history-tracked"
            " column, so it has no versions to keep; project a tracked column"
            " here, or declare scd: type1"
        )


def check_scd2_column_mode_supported(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
) -> None:
    """Enforce Scd2ColumnModeSupported: type2 columns use supported modes.

    The type2 surface admits from, null, derived: scd_window, date_ref, and
    the pure per-row value renderings derived: timestamp / date_parse /
    value_map / decimal / duration / bool_parse / json_keys — each a pure function of
    one row's source value, evaluated per record for constant sources and per version
    for tracked sources. It refuses fk, correlation, derived: ordinal, and
    derived: elapsed — cross-row or grain-surface semantics the type2 build
    does not define. (lookup is gated separately by LookupColumnSafety;
    slice_only sources by the export-wide slice-only surface.)

    Args:
        col_decl: The column declaration.
        table_decl: The output table declaration (gate applies iff
            scd: type2; also used for error messages).

    Raises:
        ExportError: The column uses an unsupported mode on an scd: type2
            table.
    """
    if table_decl.scd != "type2":
        return

    mode: str | None = None
    if col_decl.fk is not None:
        mode = "fk"
    elif col_decl.correlation is not None:
        mode = "correlation"
    elif col_decl.derived is not None and col_decl.derived.scd_window is None:
        if col_decl.derived.ordinal is not None:
            mode = "derived: ordinal"
        elif col_decl.derived.elapsed is not None:
            mode = "derived: elapsed"

    if mode is not None:
        raise ExportError(
            f"column '{col_decl.name}' on table '{table_decl.name}':"
            f" {mode} is not supported on an scd: type2 table; type2 columns"
            " support only from, null, derived: scd_window, date_ref, and the"
            " value renderings derived: timestamp, derived: date_parse,"
            " derived: value_map, derived: decimal, derived: duration,"
            " derived: bool_parse, and derived: json_keys"
        )


def check_scd2_tracked_sibling_refused(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce Scd2TrackedSiblingRefused (dimensional.md § SCD-2 wide reconstruction).

    No-op unless `table_decl.scd == "type2"`. For each value read of the
    column that a type-2 table admits (`from`, the `derived` value renderings
    value_map / timestamp / date_parse / decimal / duration / bool_parse /
    json_keys, and
    `date_ref`'s source), refuse a `ref_index__<p>` or `ref_kind__<p>` whose
    sibling `prop__<p>` is `history_tracked: true`. Runs in `resolve_table`'s
    per-column loop right after `check_scd2_column_mode_supported` (which
    refuses the reads a type-2 table does not admit first); reads only the
    sidecar.

    Args:
        col_decl: The column declaration.
        table_decl: The output table declaration (gate applies iff
            scd: type2; also used for error messages).
        source_table_name: The resolved records__<kind> DuckDB table name.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: "column '{name}' on table '{table}': {source} is the
            identity sibling of tracked property '{prop}' and has no
            per-version value on an scd: type2 table; project '{prop}' here, or
            read {source} on a type-1 dimension or a records fact".
    """
    if table_decl.scd != "type2":
        return
    tracked = {
        col.name
        for col in sidecar.columns(source_table_name)
        if col.history_tracked is True
    }
    for ref in _collect_value_read_sources(col_decl):
        sibling = ref_sibling_property(ref)
        if sibling in tracked:
            raise ExportError(
                f"column '{col_decl.name}' on table '{table_decl.name}': {ref} is"
                f" the identity sibling of tracked property '{sibling}' and has"
                " no per-version value on an scd: type2 table; project"
                f" '{sibling}' here, or read {ref} on a type-1 dimension or a"
                " records fact"
            )


# ---------------------------------------------------------------------------
# The presentation-name posture
# ---------------------------------------------------------------------------


def check_reserved_presentation_name(table_decl: "TableDecl") -> None:
    """Enforce the presentation-name posture: no output column named
    last_mutation_sim_time.

    Always-on, full export included — the same posture as the reserved
    table-name check (`check_reserved_table_name`) that runs beside it.
    `last_mutation_sim_time` is a sim-internal bookkeeping column: every
    value channel that reads it (the `from:` / `correlation:` /
    `derived: timestamp` sources, `ordinal.order_by`) stays untouched —
    only delivering it under its own output name is refused.

    Args:
        table_decl: The output table declaration.

    Raises:
        ExportError: A column resolves to output name last_mutation_sim_time.
    """
    for col_decl in table_decl.columns:
        if col_decl.name == RESERVED_PRESENTATION_COLUMN_NAME:
            raise ExportError(
                f"table '{table_decl.name}': column '{col_decl.name}' names the"
                " reserved last_mutation_sim_time column — it is sim-internal"
                " bookkeeping; deliver its value under a presentation name (a"
                " `from:` source) instead"
            )


def check_reserved_table_name(table_decl: "TableDecl") -> None:
    """Enforce the reserved table-name rule: no author table named for an
    incremental bookkeeping table.

    Always-on, full export included — beside `check_reserved_presentation_name`
    — so a full export and a later `--next` drip on the same target agree by
    construction (the source mode's posture, now both modes'). Reads the
    shared `exporters.reserved_names.is_reserved_table_name` predicate.

    Args:
        table_decl: The output table declaration.

    Raises:
        ExportError: The table is named `_export_meta` / `_export_windows`.
            Message (unchanged from today's windowed rule): "table '{name}':
            name '{name}' is reserved under incremental export".
    """
    if is_reserved_table_name(table_decl.name):
        raise ExportError(
            f"table '{table_decl.name}': name '{table_decl.name}' is reserved under"
            " incremental export"
        )


# ---------------------------------------------------------------------------
# Dim-key agreement (key election)
# ---------------------------------------------------------------------------


def check_dim_key_agreement(
    dim_table_decl: "TableDecl",
    resolved_surface: "KeySurface",
    target_key: "KeySurface | None",
    edge_name: str,
) -> None:
    """Gate one FK's resolved surface against its destination dim's declared key.

    Doc § Dim-key agreement: an FK's value is only useful if the destination
    dim is keyed on the same surface. Applies only to an *inherited*
    (`target_key is None`) non-`record_id` resolution — an explicit
    `target_key` is the author's own escape, and `record_id` is the
    default identity, always agreeable.

    Args:
        dim_table_decl: The destination dim's output table declaration.
        resolved_surface: The FK's one resolved surface.
        target_key: The edge's explicit override, verbatim from FkClause;
            None when the surface was inherited.
        edge_name: The referencing table · column identity, for the error.

    Raises:
        ElectionDimKeyDisagrees: The resolution is inherited and
            non-default, and no declared key column of `dim_table_decl`
            sources `from:` the elected contract column; names the dim,
            its key sources, and the elected surface.
    """
    if target_key is not None or resolved_surface == "record_id":
        return
    key_columns = [
        col for col in dim_table_decl.columns if col.name in set(dim_table_decl.key)
    ]
    if any(col.from_ == resolved_surface for col in key_columns):
        return
    key_sources = ", ".join(f"{col.name} (from: {col.from_!r})" for col in key_columns)
    raise ElectionDimKeyDisagrees(
        f"{edge_name}: inherits elected surface '{resolved_surface}' from"
        f" dim '{dim_table_decl.name}', but its declared key ({key_sources})"
        f" sources no column from: '{resolved_surface}' — add an explicit"
        " target_key on the edge, or re-key the dim"
    )


# ---------------------------------------------------------------------------
# Absent columns on a marked bundle (Decision 25)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AbsentColumn:
    """One config-named column a bundle table lacks, at one config site."""

    table: str
    """The bundle table the site resolves against."""
    column: str
    """The name as the config spells it."""
    site: str
    """The site label: `output table '<t>' column '<c>' (<field>)` for a column
    site, `output table '<t>' (<field>)` for a table site."""

    def notice(self, result: str) -> "Notice":
        """This absence's `column_absent_notice` with `result`.

        Args:
            result: One of the spec's result phrasings.

        Returns:
            The notice.
        """
        return column_absent_notice(self.table, self.column, self.site, result)


@dataclass(frozen=True)
class _Omission:
    """Why one output column is omitted on a marked bundle."""

    root: AbsentColumn
    """The absent column that caused it (its own, or the one it derives from)."""
    cause: Literal["direct", "derived", "cascade"]
    """`direct`: the column projects or looks up the absent name; `derived`: it
    renders an absent input, or is an ordinal over an omitted sibling;
    `cascade`: it is an fk into an omitted table."""
    target: str | None
    """The omitted output table a `cascade` fk points into; None otherwise."""


@dataclass(frozen=True)
class _AbsencePlan:
    """Every absent name one declaration names, read from the sidecar alone."""

    predicate: "tuple[AbsentColumn, ...]"
    """The grain predicate's absent keys (records or membership `where`)."""
    omissions: "Mapping[str, _Omission]"
    """Output column -> why it is omitted, declaration order."""
    fk_where: "Mapping[str, tuple[AbsentColumn, ...]]"
    """Fk output column -> its `where`'s absent keys (the fk resolves to NULL)."""

    def is_empty(self) -> bool:
        """Whether the declaration names no absent column."""
        return not (self.predicate or self.omissions or self.fk_where)

    def omitted_by(self, key: "Sequence[str]") -> AbsentColumn | None:
        """The absent column that omits the table: the root of its first
        omitted `key` column, or None when every key column survives."""
        return next(
            (self.omissions[name].root for name in key if name in self.omissions),
            None,
        )


def _column_site(table_name: str, column_name: str, field: str) -> str:
    """The dimensional label of a column site."""
    return f"output table '{table_name}' column '{column_name}' ({field})"


def _table_site(table_name: str, field: str) -> str:
    """The dimensional label of a table site."""
    return f"output table '{table_name}' ({field})"


def _grain_bundle_table(source: "SourceDecl", sidecar: "Sidecar") -> "TableSpec | None":
    """The bundle table whose columns a grain's column sites name, or None.

    A records grain reads `records__<kind>`, a membership grain its collection's
    table. A history or journey grain reads the fixed `history` table,
    whose sites stay strict on every bundle (no corruption removes a history
    column), so it has none; nor has a source whose table does not resolve
    (SourceTableExists refuses it). Never raises.

    Args:
        source: The grain source binding.
        sidecar: The open emit's sidecar.

    Returns:
        The bundle table, or None.
    """
    try:
        if source.grain == "records":
            return sidecar.table(f"records__{source.kind}")
        if source.grain == "membership":
            assert source.property is not None, "membership: parse requires 'property'"
            return sidecar.membership_table(source.kind, source.property)
    except TableNotFoundError:
        return None
    return None


def _absent_input(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    grain_table: "TableSpec | None",
    sidecar: "Sidecar",
) -> AbsentColumn | None:
    """The first config-named input of a column that its bundle table lacks.

    A `lookup` reads `prop__<property>` on its terminal kind's records table
    (`lookup_terminal`); every other input (`_labeled_value_reads`) reads the
    grain's surface — its bundle table's columns, the grain's structural
    columns and its timestamp sources, the names the existence rules accept.
    A terminal or grain table that does not resolve yields None (its own
    rule refuses it).

    Args:
        col_decl: The column declaration.
        table_decl: The output table declaration.
        grain_table: The grain's bundle table (`_grain_bundle_table`).
        sidecar: The open emit's sidecar.

    Returns:
        The first absent input, or None.
    """
    if col_decl.lookup is not None:
        terminal_kind, property_col = lookup_terminal(col_decl, table_decl.source.kind)
        try:
            terminal = sidecar.table(f"records__{terminal_kind}")
        except TableNotFoundError:
            return None
        if not absent_columns([property_col], terminal.columns):
            return None
        site = _column_site(table_decl.name, col_decl.name, "lookup")
        return AbsentColumn(terminal.name, col_decl.lookup.property, site)
    if grain_table is None:
        return None
    grain = table_decl.source.grain
    base = _RECORDS_BASE_COLS if grain == "records" else _MEMBERSHIP_BASE_COLS
    surface = base | _TIMESTAMP_SOURCES_BY_GRAIN[grain]
    for name, field in _labeled_value_reads(col_decl):
        if name not in surface and absent_columns([name], grain_table.columns):
            site = _column_site(table_decl.name, col_decl.name, field)
            return AbsentColumn(grain_table.name, name, site)
    return None


def _fk_absences(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
    visiting: frozenset[str],
) -> "tuple[_Omission | None, tuple[AbsentColumn, ...]]":
    """An fk column's cascade omission and its `where`'s absent keys.

    The fk is omitted when its destination dim is omitted (its plan's
    `omitted_by`); a destination already being planned up the fk chain
    (`visiting`) is not re-entered. Otherwise a via:membership `where` key the
    edge's membership table lacks is reported (`fk_where_absent_columns`).
    An undeclared destination or an unresolvable edge yields nothing (its own
    rule refuses it).

    Args:
        col_decl: The fk column declaration.
        table_decl: The output table declaration.
        config: The dimensional config.
        sidecar: The open emit's sidecar.
        visiting: The tables whose plans enclose this one.

    Returns:
        (the cascade omission or None, the absent `where` keys).
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    destination = declared_dim(config, fk.to)
    if destination is None:
        return None, ()
    if destination.name not in visiting:
        root = _absence_plan(
            destination, config, sidecar, visiting | {table_decl.name}
        ).omitted_by(destination.key)
        if root is not None:
            return _Omission(root, "cascade", destination.name), ()
    if fk.via != "membership" or not fk.where:
        return None, ()
    membership = fk_where_membership(
        col_decl, table_decl.source.kind, destination, sidecar
    )
    if membership is None:
        return None, ()
    site = _column_site(table_decl.name, col_decl.name, "fk where")
    return None, tuple(
        AbsentColumn(membership.name, key, site)
        for key in fk_where_absent_columns(fk.where, membership)
    )


def _omit_ordinals_over_omitted(
    table_decl: "TableDecl", omissions: "dict[str, _Omission]"
) -> None:
    """Omit, to a fixpoint, every ordinal partitioned or ordered by an omitted
    sibling; each carries its sibling's root.

    Args:
        table_decl: The output table declaration.
        omissions: Output column -> omission; extended in place.
    """
    changed = True
    while changed:
        changed = False
        for col_decl in table_decl.columns:
            derived = col_decl.derived
            if col_decl.name in omissions or derived is None or derived.ordinal is None:
                continue
            for sibling in (derived.ordinal.partition_by, derived.ordinal.order_by):
                if sibling in omissions:
                    omissions[col_decl.name] = _Omission(
                        omissions[sibling].root, "derived", None
                    )
                    changed = True
                    break


def _predicate_absences(
    table_decl: "TableDecl", grain_table: "TableSpec", sidecar: "Sidecar"
) -> tuple[AbsentColumn, ...]:
    """The grain predicate's absent keys, each against the table it reads.

    A records grain's keys read its records table, as does each of its
    `state` entries' `prop__state__<L>` column (site `state`, after the
    `where` keys; selection-spine.md). A membership grain's
    element / member keys read its membership table; its owner keys
    (`is_where_key`) the owner kind's records table (row-predicates.md) — any other
    owner-side key is no column site (the owner-key gate refuses it on every
    bundle), so it is never absent here. Never raises.

    Args:
        table_decl: The output table declaration.
        grain_table: The grain's bundle table (`_grain_bundle_table`).
        sidecar: The open emit's sidecar.

    Returns:
        The absent keys, the grain table's first, each in `where` order, then
        the absent state columns in `state` order.
    """
    source = table_decl.source
    site = _table_site(table_decl.name, "where")
    where = source.where or {}
    if source.grain != "membership":
        state_site = _table_site(table_decl.name, "state")
        state_columns = [
            lifecycle_state_column(lifecycle) for lifecycle in source.state or {}
        ]
        return (
            *(
                AbsentColumn(grain_table.name, key, site)
                for key in absent_columns(where, grain_table.columns)
            ),
            *(
                AbsentColumn(grain_table.name, column, state_site)
                for column in absent_columns(state_columns, grain_table.columns)
            ),
        )
    membership_where, owner_where = split_membership_where(where)
    absences = [
        AbsentColumn(grain_table.name, key, site)
        for key in absent_columns(membership_where, grain_table.columns)
    ]
    try:
        records = sidecar.table(f"{RECORDS_TABLE_PREFIX}{source.kind}")
    except TableNotFoundError:
        return tuple(absences)
    owner_keys = [key for key in owner_where if is_where_key(key)]
    absences.extend(
        AbsentColumn(records.name, key, site)
        for key in absent_columns(owner_keys, records.columns)
    )
    return tuple(absences)


def _absence_plan(
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
    visiting: frozenset[str],
) -> _AbsencePlan:
    """Every absent name one declaration names, and what each omits.

    Pure over the declaration and the sidecar: reads no marker, delivers no
    notice and never raises, so an unmarked bundle's rules run exactly as
    before. A grain predicate key (`where` on records or membership), a
    column's input (`_absent_input`), an fk into an omitted
    dim (`_fk_absences`), an fk `where` key, and an ordinal over an omitted
    sibling (`_omit_ordinals_over_omitted`).

    Args:
        table_decl: The output table declaration.
        config: The dimensional config (fk destinations).
        sidecar: The open emit's sidecar.
        visiting: The tables whose plans enclose this one (empty at the top).

    Returns:
        The plan.
    """
    source = table_decl.source
    grain_table = _grain_bundle_table(source, sidecar)
    predicate: tuple[AbsentColumn, ...] = ()
    if grain_table is not None:
        predicate = _predicate_absences(table_decl, grain_table, sidecar)
    omissions: dict[str, _Omission] = {}
    fk_where: dict[str, tuple[AbsentColumn, ...]] = {}
    for col_decl in table_decl.columns:
        root = _absent_input(col_decl, table_decl, grain_table, sidecar)
        if root is not None:
            direct = (
                col_decl.from_ is not None
                or col_decl.correlation is not None
                or col_decl.lookup is not None
            )
            omissions[col_decl.name] = _Omission(
                root, "direct" if direct else "derived", None
            )
        elif col_decl.fk is not None:
            cascade, where_absent = _fk_absences(
                col_decl, table_decl, config, sidecar, visiting
            )
            if cascade is not None:
                omissions[col_decl.name] = cascade
            if where_absent:
                fk_where[col_decl.name] = where_absent
    _omit_ordinals_over_omitted(table_decl, omissions)
    ordered = {
        col_decl.name: omissions[col_decl.name]
        for col_decl in table_decl.columns
        if col_decl.name in omissions
    }
    return _AbsencePlan(predicate, ordered, fk_where)


def _resolved_declaration(table_decl: "TableDecl", plan: _AbsencePlan) -> "TableDecl":
    """The declaration a marked bundle's compile carries.

    Every omitted column removed, and each absent predicate key dropped from
    the grain predicate — a `where` key, or a `state` entry whose column is
    absent (the predicate then matches no row: the compile narrows the table
    by `matching_no_row_sql`). An fk `where`'s absent key stays: the fk
    builder resolves it at its own site.

    Args:
        table_decl: The configured declaration.
        plan: Its absence plan.

    Returns:
        The resolved declaration (an unvalidated copy).
    """
    source = table_decl.source
    absent_keys = {absent.column for absent in plan.predicate}
    if source.where and absent_keys:
        present = {k: v for k, v in source.where.items() if k not in absent_keys}
        source = source.model_copy(update={"where": present})
    if source.state and absent_keys:
        selected = {
            lifecycle: value
            for lifecycle, value in source.state.items()
            if lifecycle_state_column(lifecycle) not in absent_keys
        }
        source = source.model_copy(update={"state": selected})
    columns = [c for c in table_decl.columns if c.name not in plan.omissions]
    return table_decl.model_copy(update={"source": source, "columns": columns})


def _one_version_column(
    table_decl: "TableDecl",
    resolved: "TableDecl",
    plan: _AbsencePlan,
    source_table_name: str,
    sidecar: "Sidecar",
) -> str | None:
    """The column whose omission left a type-2 table with one version per record.

    Decision 5: a type-2 table that projects no tracked column once its
    omitted columns are gone, and whose omissions include a column carrying
    its absent name (`resolve_carried_source_column`) — the versioning column
    the corruption took — keeps its declared shape, one version per record.
    The last such column in declaration order is the one whose omission
    left it unversioned.

    Args:
        table_decl: The configured declaration.
        resolved: Its resolved declaration.
        plan: Its absence plan.
        source_table_name: The table's `records__<kind>` name.
        sidecar: The open emit's sidecar.

    Returns:
        That column's output name, or None (not type 2, still versioned, or no
        omitted carried column: Scd2NeedsHistory refuses it as before).
    """
    if table_decl.scd != "type2" or projected_tracked_props(
        resolved, sidecar, source_table_name
    ):
        return None
    carried = [
        col_decl.name
        for col_decl in table_decl.columns
        if col_decl.name in plan.omissions
        and resolve_carried_source_column(col_decl)
        == plan.omissions[col_decl.name].root.column
    ]
    return carried[-1] if carried else None


def _omission_result(
    table_decl: "TableDecl",
    column: str,
    omission: _Omission,
    one_version_column: str | None,
) -> str:
    """The result phrasing of one omitted column's notice.

    Args:
        table_decl: The configured declaration.
        column: The omitted output column.
        omission: Why it is omitted.
        one_version_column: `_one_version_column`'s answer.

    Returns:
        The spec's phrasing: the table omission for a `key` column, the
        cascade for an fk into an omitted table, the one-version rule, a
        derived column, or a plain omission.
    """
    if column in table_decl.key:
        return (
            f"output table '{table_decl.name}' cannot be built without it and is"
            " omitted"
        )
    if omission.cause == "cascade":
        return (
            f"foreign key '{table_decl.name}.{column}' into omitted table"
            f" '{omission.target}' is omitted"
        )
    if column == one_version_column:
        return (
            "omitted from the output; it was the only versioning column of type-2"
            f" table '{table_decl.name}', which keeps one version per record"
        )
    if omission.cause == "derived":
        return f"derived column '{column}' is omitted"
    return OMITTED_FROM_OUTPUT


def _deliver_absence_notices(
    table_decl: "TableDecl",
    plan: _AbsencePlan,
    one_version_column: str | None,
    notice_sink: "NoticeSink",
) -> None:
    """Deliver one declaration's absent-column notices.

    The predicate's absent keys first, then per column in declaration order
    its omission or its fk `where`'s absent keys.

    Args:
        table_decl: The configured declaration.
        plan: Its absence plan.
        one_version_column: `_one_version_column`'s answer.
        notice_sink: Receiver for the notices.
    """
    for absent in plan.predicate:
        notice_sink(absent.notice(MATCHES_NO_ROW))
    for col_decl in table_decl.columns:
        omission = plan.omissions.get(col_decl.name)
        if omission is not None:
            result = _omission_result(
                table_decl, col_decl.name, omission, one_version_column
            )
            notice_sink(omission.root.notice(result))
        for absent in plan.fk_where.get(col_decl.name, ()):
            notice_sink(absent.notice(MATCHES_NO_ROW))


def _carried_instant(
    col_decl: "ColumnDecl", source: "SourceDecl", sidecar: "Sidecar"
) -> str | None:
    """The marked instant one output column carries as it is.

    Never raises: a source the bundle lacks is another rule's to refuse.

    Args:
        col_decl: The output column declaration.
        source: The table's grain source.
        sidecar: The open emit's sidecar.

    Returns:
        The name the config reads it by, for a `from`, a `correlation`, a
        `lookup` without a format or a `derived: timestamp` of a column the
        sidecar marks an instant, a history grain's `value` standing for its
        property's column; None otherwise.
    """
    on_history = source.grain in ("history_point", "history_interval")
    timestamp = None if col_decl.derived is None else col_decl.derived.timestamp
    name = col_decl.from_ or col_decl.correlation
    if timestamp is not None:
        name = timestamp.source
    if col_decl.lookup is not None:
        if col_decl.lookup.as_ is not None:
            return None
        kind, column = lookup_terminal(col_decl, source.kind)
        name = column
    elif on_history and name == "value":
        kind, column = source.kind, f"{PROP_PREFIX}{source.property}"
    elif name is None or on_history or source.grain == "journey":
        return None
    else:
        grain_table = _grain_bundle_table(source, sidecar)
        columns = () if grain_table is None else grain_table.columns
        marked = any(c.name == name and is_marked_instant(c) for c in columns)
        return name if marked else None
    try:
        columns = sidecar.table(f"{RECORDS_TABLE_PREFIX}{kind}").columns
    except TableNotFoundError:
        return None
    marked = any(c.name == column and is_marked_instant(c) for c in columns)
    return name if marked else None


def check_instant_formats(
    tables: "Iterable[TableDecl]",
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
) -> None:
    """Enforce InstantFormatMissing over a whole config, before its other rules.

    Every column that ships a marked instant as it is, in one refusal. A
    `derived: timestamp` names its format, so it is refused only without an
    anchor, where it would fall back to the raw integer.

    Args:
        tables: The declarations to check.
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.

    Raises:
        InstantFormatMissing: A column ships a marked instant without a format.
        TemporalRenderRequiresAnchor: None does, and a `derived: timestamp`
            that names no `as` renders one without an anchor.
    """
    missing: list[str] = []
    undated: list[str] = []
    for table_decl in tables:
        for col_decl in table_decl.columns:
            name = _carried_instant(col_decl, table_decl.source, sidecar)
            if name is None:
                continue
            place = [(table_decl.name, col_decl.name)]
            derived = col_decl.derived
            if derived is not None and derived.timestamp is not None:
                if anchor is None and derived.timestamp.as_ is None:
                    undated.append(
                        missing_format_line(
                            place, f"add as: {RAW_COUNT} to its timestamp"
                        )
                    )
                continue
            if col_decl.lookup is not None:
                remedy = "add as: timestamp to its lookup"
            else:
                mode = "from" if col_decl.from_ is not None else "correlation"
                remedy = (
                    f"write derived: {{timestamp: {{source: {name}}}}}"
                    f" in place of {mode}: {name}"
                )
            missing.append(missing_format_line(place, remedy))
    refuse_missing_formats(missing, dated=anchor is not None)
    if undated:
        listed = "\n".join(f"  {line}" for line in undated)
        raise TemporalRenderRequiresAnchor(
            "a timestamp needs a start date, and this data names none:"
            f" {REBASE_STEP}, or ship the count from the start of the data\n{listed}"
        )


# ---------------------------------------------------------------------------
# Main validation entry point
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TableResolution:
    """How one declaration resolves against the bundle (`resolve_table`)."""

    source_table_name: str
    """The resolved DuckDB source table name."""
    table_decl: "TableDecl"
    """The declaration the compile carries: the configured one, or on a marked
    bundle naming absent columns, it without its omitted columns and absent
    predicate keys."""
    matches_no_row: bool
    """The grain predicate names an absent column: the table has no row."""
    omitted: bool
    """A `key` column is omitted: the table is not built."""


def resolve_table(
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
    notice_sink: "NoticeSink",
    *,
    anchor: "EffectiveAnchor | None",
    election: "Election | None",
) -> TableResolution:
    """Run every business rule for one declaration, resolving a marked bundle's
    absent columns.

    Runs SourceTableExists, ExcludedKindNotSourced, ExcludedTableNotSourced,
    KeyColumnsDeclared and SourceSelection, then reads the declaration's
    absent names from
    the sidecar (`_absence_plan`). None, or an unmarked bundle
    (`Sidecar.forge_corruption` empty, read only when some name is absent):
    every remaining rule runs over the declaration as before, and an absent
    name raises (or reaches DuckDB) exactly as before. A marked bundle: one
    `column_absent_notice` per absent name (`_deliver_absence_notices`); a
    table whose `key` loses a column is omitted unvalidated; any other runs
    the remaining rules over its resolved declaration — a type-2 table left
    unversioned (`_one_version_column`) skips only Scd2NeedsHistory's
    no-tracked-column refusal.

    Args:
        table_decl: The output table declaration.
        config: The dimensional config.
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for plan notices.
        anchor: The resolved EffectiveAnchor, or None.
        election: The resolved election, or None for the all-default election.

    Returns:
        The table's resolution.

    Raises:
        ExportError: Any business rule fails.
        StateColumnAsWhereKey, StateLifecycleUnknown,
            JourneyLifecycleUnknown: SourceSelection fails
            (`check_source_selection`).
        TemporalRenderRequiresAnchor: An explicitly-elected instant rendering
            has no resolved anchor.
        DateParseSourceColumn: A date_parse source is not a declared VARCHAR
            column.
        DecimalSourceIsDouble: A decimal source is not a declared DOUBLE
            column.
        DurationSourceIsInteger: A duration source is not a payload column of
            a declared integer type.
        BoolParseSourceIsVarchar: A bool_parse source is not a payload column
            declared VARCHAR.
        JsonKeysSourceIsVarchar: A json_keys source is not a
            declared VARCHAR column.
        JsonKeepOnHistoryGrain: A json_keys column sets keep on a history
            grain.
        ElectionPresentationUndeclared: An fk column resolves
            presentation_id on a destination kind with no presentation_keys
            claim.
        ElectionDimKeyDisagrees: An fk column inherits a non-default
            surface the destination dim's declared key does not project.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
        SidecarStructureError: A name is absent and the bundle's
            forge_corruption member is malformed.
    """
    check_exclude_names_declared(config, sidecar)
    check_excluded_kind_not_sourced(table_decl, config)
    source_table_name = check_source_table_exists(table_decl, sidecar)
    check_excluded_table_not_sourced(table_decl, source_table_name, config)
    check_key_columns_declared(table_decl)
    check_source_selection(table_decl, sidecar)

    plan = _absence_plan(table_decl, config, sidecar, frozenset())
    if plan.is_empty() or not sidecar.forge_corruption:
        _validate_declaration(
            table_decl,
            config,
            sidecar,
            notice_sink,
            source_table_name,
            anchor,
            election,
            versioned=True,
        )
        # PredicateKeyDeclared: a grain predicate key no rule above refused
        # (a records `where` key outside prop__/ref_*, a membership `where`
        # key) would otherwise reach DuckDB as a Binder error.
        if plan.predicate:
            absent = plan.predicate[0]
            raise ExportError(
                absent_predicate_key_message(absent.site, absent.column, absent.table)
            )
        return TableResolution(source_table_name, table_decl, False, False)

    resolved = _resolved_declaration(table_decl, plan)
    one_version_column = _one_version_column(
        table_decl, resolved, plan, source_table_name, sidecar
    )
    _deliver_absence_notices(table_decl, plan, one_version_column, notice_sink)
    matches_no_row = bool(plan.predicate)
    if plan.omitted_by(table_decl.key) is not None:
        return TableResolution(source_table_name, resolved, matches_no_row, True)
    _validate_declaration(
        resolved,
        config,
        sidecar,
        notice_sink,
        source_table_name,
        anchor,
        election,
        versioned=one_version_column is None,
    )
    return TableResolution(source_table_name, resolved, matches_no_row, False)


def _validate_declaration(
    table_decl: "TableDecl",
    config: "DimensionalConfig",
    sidecar: "Sidecar",
    notice_sink: "NoticeSink",
    source_table_name: str,
    anchor: "EffectiveAnchor | None",
    election: "Election | None",
    *,
    versioned: bool,
) -> None:
    """Every rule `resolve_table` runs after KeyColumnsDeclared, in order.

    Args:
        table_decl: The declaration to validate (configured or resolved).
        config: The dimensional config.
        sidecar: The open emit's sidecar.
        notice_sink: Receiver for plan notices.
        source_table_name: The resolved DuckDB source table name.
        anchor: The resolved EffectiveAnchor, or None.
        election: The resolved election, or None for the all-default election.
        versioned: False for a type-2 table a marked bundle left with one
            version per record: Scd2NeedsHistory then runs only its first two
            refusals (`_check_scd2_versionable`).

    Raises:
        As `resolve_table`.
    """
    from fabulexa_forge.exporters.dimensional.fk import (
        build_fk_expr,
        check_fk_slice_only,
    )
    from fabulexa_forge.exporters.dimensional.windowing import (
        check_key_columns_stable,
    )

    resolved_election = (
        election if election is not None else resolve_election(sidecar, None)
    )
    source = table_decl.source

    check_membership_where_keys(source, table_decl, sidecar)
    check_source_where_values(table_decl, source_table_name, sidecar)
    check_slice_only_where_keys(source, table_decl, source_table_name, sidecar)
    check_reserved_presentation_name(table_decl)
    check_reserved_table_name(table_decl)

    if table_decl.scd == "type2":
        if versioned:
            check_scd2_needs_history(table_decl, source_table_name, sidecar)
        else:
            _check_scd2_versionable(table_decl, sidecar)

    surface = _grain_projectable_surface(source, sidecar, source_table_name)

    for col_decl in table_decl.columns:
        check_scd2_column_mode_supported(col_decl, table_decl)
        check_scd2_tracked_sibling_refused(
            col_decl, table_decl, source_table_name, sidecar
        )
        check_projection_column_exists(col_decl, table_decl, surface)
        check_ordinal_refs_siblings(col_decl, table_decl)
        check_timestamp_source_available(col_decl, table_decl, source, surface)
        check_timestamp_payload_source(col_decl, table_decl, source_table_name, sidecar)
        check_date_ref_window_bound_on_scd2(col_decl, table_decl)
        check_temporal_render_requires_anchor(col_decl, anchor)
        check_date_parse_source_column(col_decl, table_decl, source_table_name, sidecar)
        check_decimal_source_column(col_decl, table_decl, source_table_name, sidecar)
        check_partial_source_column(col_decl, table_decl, source_table_name, sidecar)
        check_json_keys_source_column(col_decl, table_decl, source_table_name, sidecar)
        check_json_keep_grain(col_decl, table_decl)
        check_elapsed_columns_exist(col_decl, table_decl, source_table_name, sidecar)
        check_other_where_values(col_decl, table_decl, source_table_name, sidecar)
        check_slice_only_column_reads(
            col_decl, table_decl, source, source_table_name, sidecar
        )
        check_elapsed_bounds_are_numeric(
            col_decl, table_decl, source_table_name, sidecar
        )

        if col_decl.fk is not None:
            target_table_decl = check_fk_target_is_dim(col_decl, table_decl, config)
            target_kind = target_table_decl.source.kind
            check_fk_where_values(col_decl, table_decl, target_table_decl, sidecar)
            edge_name = f"{table_decl.name}.{col_decl.name}"
            resolved_surface = resolve_fk_surface(
                resolved_election, target_kind, col_decl.fk.target_key
            )
            check_surface_declared(sidecar, target_kind, resolved_surface, edge_name)
            check_dim_key_agreement(
                target_table_decl, resolved_surface, col_decl.fk.target_key, edge_name
            )
            build_fk_expr(
                col_decl=col_decl,
                table_decl=table_decl,
                source_grain=source.grain,
                anchor_kind=source.kind,
                destination=target_table_decl,
                sidecar=sidecar,
                resolved_surface=resolved_surface,
            )
            check_fk_slice_only(
                col_decl=col_decl,
                table_decl=table_decl,
                source_grain=source.grain,
                anchor_kind=source.kind,
                target_kind=target_kind,
                sidecar=sidecar,
            )
        if col_decl.lookup is not None:
            check_lookup_temporal_safety(
                col_decl=col_decl,
                table_decl=table_decl,
                anchor_kind=source.kind,
                source_grain=source.grain,
                sidecar=sidecar,
            )

    check_key_columns_stable(table_decl, config, sidecar)
