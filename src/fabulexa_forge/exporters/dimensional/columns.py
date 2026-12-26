"""Column SQL fragment builders for the dimensional exporter.

Each function produces a SQL expression fragment (and optional JOIN clauses)
for one column mode: from, correlation, derived (ordinal / value_map /
timestamp), null, fk.

All functions are module-level for independent testability.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge._sql import OnUnreadable
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import (
        ColumnDecl,
        DateRefSpec,
        DimensionalConfig,
        ElapsedSpec,
        PartialElection,
        PredicateValue,
        SourceDecl,
        TableDecl,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.query_spec import GrainChannelDoc
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    date_key_expr,
    date_parse_expr,
    is_integer_type,
    is_numeric_type,
    render_date_parse_expr,
    render_decimal_expr,
    render_expression_predicate,
    render_json_keys_expr,
    render_predicate_condition,
    render_typed_literal,
    sql_literal,
)
from fabulexa_forge.anchor import anchor_temporal_expr, render_anchor_temporal_expr
from fabulexa_forge.config.models import (
    BoolParseElection,
    DurationElection,
    scd_window_bound,
    scd_window_render,
    timestamp_render,
)
from fabulexa_forge.derivations.properties import read_history_value
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.json_keys import (
    JsonKeysRead,
    json_keys_read,
    named_json_keys,
)
from fabulexa_forge.exporters.partial_elections import (
    on_unpublishable,
    partial_source_type,
    render_partial_expr,
)
from fabulexa_forge.exporters.query_spec import ColumnProvenance
from fabulexa_forge.predicate_values import (
    named_properties,
    selected_kinds,
    single_tracked_property,
)
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX

__all__ = ["render_anchor_temporal_expr", "render_typed_literal"]


def resolve_source_column_type(
    sidecar: "Sidecar",
    source_table_name: str,
    column_name: str,
    error_context: str,
) -> str:
    """Look up a source column's sidecar DuckDB type.

    Args:
        sidecar: The emit's typed sidecar.
        source_table_name: The source table to look the column up in.
        column_name: The column to resolve.
        error_context: Description of the calling column, for the ExportError
            message (e.g. "value_map column 'status_label'").

    Returns:
        The column's sidecar-declared DuckDB type, or VARCHAR when the table
        is found but the column is not (no-op cast for VARCHAR columns).

    Raises:
        ExportError: source_table_name is not found in the sidecar.
    """
    try:
        col_specs = sidecar.columns(source_table_name)
    except TableNotFoundError as exc:
        raise ExportError(
            f"{error_context}: source table '{source_table_name}' not found in sidecar"
        ) from exc
    for col_spec in col_specs:
        if col_spec.name == column_name:
            return col_spec.type
    return "VARCHAR"


def _value_map_duckdb_type(map_values: dict[str, int | float | str]) -> str:
    """Infer the DuckDB type for a value_map column from its map values.

    BIGINT when every mapped value is an int; DOUBLE when any is float;
    VARCHAR otherwise.

    Args:
        map_values: The author-supplied {source_value: output_value} mapping.

    Returns:
        A DuckDB type literal string.
    """
    has_float = False
    for v in map_values.values():
        if isinstance(v, bool):
            return "VARCHAR"
        if isinstance(v, float):
            has_float = True
        elif not isinstance(v, int):
            return "VARCHAR"
    return "DOUBLE" if has_float else "BIGINT"


def build_from_expr(col_decl: "ColumnDecl", grain_alias: str | None = None) -> str:
    """Build a SQL expression for a `from:` column (direct projection).

    Args:
        col_decl: A ColumnDecl with from_ set.
        grain_alias: Optional SQL alias for the grain table; when provided,
            qualifies the source column to avoid ambiguity with FK JOINs.

    Returns:
        A SQL expression fragment: `"<src>" AS "<name>"` or
        `"<alias>"."<src>" AS "<name>"` when grain_alias is given.
    """
    assert col_decl.from_ is not None
    src = (
        f'"{grain_alias}"."{col_decl.from_}"'
        if grain_alias is not None
        else f'"{col_decl.from_}"'
    )
    return f'{src} AS "{col_decl.name}"'


def build_correlation_expr(
    col_decl: "ColumnDecl", grain_alias: str | None = None
) -> str:
    """Build a SQL expression for a `correlation:` column (rename, no join).

    Args:
        col_decl: A ColumnDecl with correlation set.
        grain_alias: Optional SQL alias for the grain table; when provided,
            qualifies the source column to avoid ambiguity with FK JOINs.

    Returns:
        A SQL expression fragment: `"<src>" AS "<name>"` or
        `"<alias>"."<src>" AS "<name>"` when grain_alias is given.
    """
    assert col_decl.correlation is not None
    src = (
        f'"{grain_alias}"."{col_decl.correlation}"'
        if grain_alias is not None
        else f'"{col_decl.correlation}"'
    )
    return f'{src} AS "{col_decl.name}"'


def build_null_expr(col_decl: "ColumnDecl") -> str:
    """Build a SQL expression for a `null: true` column (typed NULL pad).

    Args:
        col_decl: A ColumnDecl with null=True.

    Returns:
        A SQL expression fragment: `CAST(NULL AS VARCHAR) AS "<name>"`.
    """
    return f'CAST(NULL AS VARCHAR) AS "{col_decl.name}"'


def _find_raw_ns_source_for_ordinal(
    order_by: str,
    table_decl: "TableDecl | None",
) -> str | None:
    """Return the raw-ns source column for an ordinal order_by, or None.

    The ordinal amendment: when order_by names a rendered-time sibling column
    (derived: timestamp, or scd_window: valid_from) whose election is
    monotone in its raw-ns source (timestamp / date / timestamptz, or the
    default rendering), compile ORDER BY to the column's raw ns source
    instead of the rendered column. A `time`-elected sibling is excluded —
    time-of-day is not monotone in the instant, so the rendered value orders
    correctly and raw-ns substitution would not.

    - For a derived: timestamp sibling: the source is timestamp.source.
    - For an scd_window: valid_from sibling: the source is 'version_start'
      (the CTE column name used in the SCD-2 builder).

    Args:
        order_by: The ordinal.order_by column name.
        table_decl: The enclosing table declaration, or None when unavailable.

    Returns:
        The raw-ns source column name, or None when no amendment applies.
    """
    if table_decl is None:
        return None

    for col in table_decl.columns:
        if col.name != order_by:
            continue
        if col.derived is None:
            return None
        if col.derived.timestamp is not None:
            if timestamp_render(col.derived.timestamp) == "time":
                return None
            return col.derived.timestamp.source
        if scd_window_bound(col.derived.scd_window) == "valid_from":
            assert col.derived.scd_window is not None
            if scd_window_render(col.derived.scd_window) == "time":
                return None
            return "version_start"
    return None


def build_ordinal_expr(
    col_decl: "ColumnDecl",
    grain_alias: str = "_grain",
    table_decl: "TableDecl | None" = None,
) -> str:
    """Build a SQL expression for a `derived: ordinal` column (ROW_NUMBER).

    Appends record_id as the final ORDER BY tie-break after the declared order_by.
    The partition_by/order_by reference sibling output column names, not grain
    surface columns, so they are left unqualified (window function scope).

    Ordinal amendment: when order_by names a sibling rendered-time column
    (derived: timestamp or scd_window: valid_from), the ORDER BY compiles to
    that column's raw ns source, then record_id — full and windowed export alike.
    This ensures same-microsecond rows order by true event order.

    Args:
        col_decl: A ColumnDecl with derived.ordinal set.
        grain_alias: SQL alias for the grain table (used for record_id tie-break).
        table_decl: The enclosing table declaration; enables the ordinal amendment
            when the order_by names a rendered-time sibling.

    Returns:
        A SQL expression fragment with ROW_NUMBER() OVER (...).
    """
    assert col_decl.derived is not None and col_decl.derived.ordinal is not None
    ordinal = col_decl.derived.ordinal

    raw_src = _find_raw_ns_source_for_ordinal(ordinal.order_by, table_decl)
    if raw_src is not None:
        order_by_sql = f'"{grain_alias}"."{raw_src}"'
    else:
        order_by_sql = f'"{ordinal.order_by}"'

    return (
        f"ROW_NUMBER() OVER ("
        f'PARTITION BY "{ordinal.partition_by}" '
        f'ORDER BY {order_by_sql}, "{grain_alias}"."record_id"'
        f') AS "{col_decl.name}"'
    )


def build_value_map_expr(
    col_decl: "ColumnDecl",
    source_expr: str,
    source_col_type: str,
) -> str:
    """Build a SQL expression for a `derived: value_map` column (CASE).

    Types every branch (including the unmapped NULL) to the inferred DuckDB
    type. The WHEN comparison side uses render_typed_literal so the
    predicate literal matches source_col_type — the source's sidecar
    declared type, which the caller also uses for any representation cast
    inside source_expr, so predicate and value agree. A pure per-row value
    function of source_expr.

    Args:
        col_decl: A ColumnDecl with derived.value_map set.
        source_expr: SQL expression producing the source value.
        source_col_type: DuckDB declared type of the source column, for
            WHEN predicate literal typing.

    Returns:
        A SQL CASE expression fragment ending in `AS "<col_decl.name>"`.
    """
    assert col_decl.derived is not None and col_decl.derived.value_map is not None
    vm = col_decl.derived.value_map
    duckdb_type = _value_map_duckdb_type(vm.map)

    when_clauses = []
    for src_val, out_val in vm.map.items():
        src_literal = render_typed_literal(src_val, source_col_type)
        if isinstance(out_val, str):
            out_literal = sql_literal(out_val)
        elif isinstance(out_val, bool):
            out_literal = "TRUE" if out_val else "FALSE"
        elif isinstance(out_val, int):
            out_literal = str(out_val)
        else:
            out_literal = str(out_val)
        when_clauses.append(
            f"WHEN {source_expr} = {src_literal}"
            f" THEN CAST({out_literal} AS {duckdb_type})"
        )

    when_sql = " ".join(when_clauses)
    null_cast = f"CAST(NULL AS {duckdb_type})"
    return f'CASE {when_sql} ELSE {null_cast} END AS "{col_decl.name}"'


def build_timestamp_expr(
    col_decl: "ColumnDecl",
    anchor: "EffectiveAnchor | None",
    source_expr: str,
) -> str:
    """Build a SQL expression for a `derived: timestamp` column.

    When an anchor is present, renders the elected wallclock type (absent
    `as` = the mode-definitional default `timestamp` rendering) via
    `render_anchor_temporal_expr`. When absent, returns the raw sim-time
    integer value (the caller enforces `TemporalRenderRequiresAnchor` for
    any explicit election before this runs). A pure per-row value function
    of source_expr: the caller supplies the qualified (and, for type2
    tracked sources, declared-type-cast) BIGINT-producing expression.

    Args:
        col_decl: A ColumnDecl with derived.timestamp set.
        anchor: The resolved EffectiveAnchor, or None when absent.
        source_expr: SQL expression producing the BIGINT sim-instant source
            value.

    Returns:
        A SQL expression fragment ending in `AS "<col_decl.name>"`.
    """
    assert col_decl.derived is not None and col_decl.derived.timestamp is not None
    ts = col_decl.derived.timestamp
    return render_anchor_temporal_expr(
        anchor, source_expr, col_decl.name, timestamp_render(ts)
    )


_ELAPSED_DIVISORS: dict[str, int] = {
    "minutes": 60_000_000_000,
    "seconds": 1_000_000_000,
    "hours": 3_600_000_000_000,
}


HISTORY_TEXT_COLUMN: Final[str] = "value_text"
"""A history grain's `history` text behind its typed `value`, never an output
column: the `history-value-uncastable` count reads it to tell an unreadable
text from a NULL one, and an `elapsed` correlated on `value` to match rows of
another type."""


def history_value_type(sidecar: "Sidecar", kind: str, property_name: str) -> str:
    """The type the `history` values of one property are read in.

    Args:
        sidecar: The open emit's sidecar.
        kind: The property's record kind.
        property_name: The property, bare name.

    Returns:
        The declared type of its records column; VARCHAR, the text itself,
        where a marked bundle lacks that column.

    Raises:
        ExportError: The kind's records table is not in the sidecar.
    """
    return resolve_source_column_type(
        sidecar,
        f"records__{kind}",
        f"prop__{property_name}",
        f"history value of '{property_name}'",
    )


def history_grain_value_type(
    source: "SourceDecl", sidecar: "Sidecar", column: str
) -> str | None:
    """The type a history grain's `value` has on the grain's surface.

    The grain reads its `history` text as the property's declared type
    (`history_value_type`), so every column over `value` (a carry, an
    election, a `value_map`'s literals, a derived-source gate) sees that type.

    Args:
        source: The table's grain source.
        sidecar: The open emit's sidecar.
        column: A grain-surface column name.

    Returns:
        The property's declared type for `value` on a history grain; None for
        any other column or grain.

    Raises:
        ExportError: The kind's records table is not in the sidecar.
    """
    if column != "value" or source.grain not in ("history_point", "history_interval"):
        return None
    assert source.property is not None, "a history grain carries its property"
    return history_value_type(sidecar, source.kind, source.property)


def _lacks_property_column(sidecar: "Sidecar", kind: str, property_name: str) -> bool:
    """Whether a kind's records table has no column for a property: a corrupt
    run dropped or renamed it.

    Args:
        sidecar: The open emit's sidecar.
        kind: The property's record kind.
        property_name: The property, bare name.

    Returns:
        True when no `prop__<property_name>` column is declared.
    """
    column = f"prop__{property_name}"
    return all(spec.name != column for spec in sidecar.columns(f"records__{kind}"))


def is_untyped_history_value(
    source: "SourceDecl", sidecar: "Sidecar", column: str
) -> bool:
    """Whether a column is a history grain's `value` that no declared type reads:
    on a bundle `corrupt` marked, its property's records column is gone.

    An election over it reads the text as its own source type
    (`election_source`), and renders NULL what it cannot read
    (`untyped_value_read` counts it).

    Args:
        source: The table's grain source.
        sidecar: The open emit's sidecar.
        column: A grain-surface column name.

    Returns:
        False on an unmarked bundle, whatever it lacks.
    """
    if column != "value" or source.grain not in ("history_point", "history_interval"):
        return False
    assert source.property is not None, "a history grain carries its property"
    return _lacks_property_column(sidecar, source.kind, source.property) and bool(
        sidecar.forge_corruption
    )


def election_source(
    table_decl: "TableDecl",
    sidecar: "Sidecar | None",
    grain_alias: str,
    column: str,
    source_type: str,
) -> "tuple[str, OnUnreadable]":
    """An election's source value on a grain row, and what one it cannot read does.

    Args:
        table_decl: The output table declaration.
        sidecar: The open emit's sidecar, or None.
        grain_alias: SQL alias of the grain table.
        column: The election's source column.
        source_type: The type the election takes.

    Returns:
        (the typed SQL expression, "error"); over an untyped `value`
        (`is_untyped_history_value`), its text read as `source_type` and "null".
    """
    qualified = f'"{grain_alias}"."{column}"'
    if sidecar is None or not is_untyped_history_value(
        table_decl.source, sidecar, column
    ):
        return qualified, "error"
    return read_history_value(qualified, source_type).expr, "null"


class UntypedValueRead(NamedTuple):
    """How a column reads the text of a `value` without a declared type."""

    read_as: str
    """What the column takes, after "not a"."""
    unreadable: str
    """A SQL predicate, never NULL: the text is not NULL and is none."""


def untyped_value_read(
    col_decl: "ColumnDecl", text_expr: str
) -> UntypedValueRead | None:
    """What a column over an untyped `value` (`is_untyped_history_value`)
    renders NULL because it cannot read it.

    A `duration` counts a text that is no BIGINT; a length it reads but that is
    not whole is `duration-not-whole`'s.

    Args:
        col_decl: A column whose source, or `elapsed` end bound or
            correlation, is `value`.
        text_expr: SQL of the `history` text (VARCHAR).

    Returns:
        The read; None for a column that takes any text: a plain carry, a
        `value_map`, a `bool_parse` (a text of neither value is
        `bool-text-unmatched`'s) and an `elapsed` only correlated on `value`.
    """
    derived = col_decl.derived
    date_ref = col_decl.date_ref
    if derived is not None and derived.decimal is not None:
        precision, scale = derived.decimal.as_
        double = read_history_value(text_expr, "DOUBLE").expr
        read_as = f"DECIMAL({precision},{scale})"
        rendered = render_decimal_expr(double, precision, scale, "", "", "null")
    elif derived is not None and (
        derived.duration is not None
        or derived.timestamp is not None
        or (derived.elapsed is not None and derived.elapsed.end_source == "value")
    ):
        read_as = "BIGINT"
        rendered = read_history_value(text_expr, "BIGINT").expr
    elif derived is not None and derived.json_keys is not None:
        keys = derived.json_keys
        read_as = "JSON object json_keys can publish"
        rendered = render_json_keys_expr(
            text_expr, keys.keep, keys.round or {}, "", "", "null"
        )
    elif derived is not None and derived.date_parse is not None:
        read_as = f"text in the format '{derived.date_parse.format}'"
        rendered = date_parse_expr(text_expr, derived.date_parse.format, "", "", "null")
    elif date_ref is not None and date_ref.format is not None:
        read_as = f"text in the format '{date_ref.format}'"
        rendered = date_parse_expr(text_expr, date_ref.format, "", "", "null")
    else:
        return None
    return UntypedValueRead(
        read_as, f"({text_expr} IS NOT NULL AND {rendered} IS NULL)"
    )


def history_value_condition(
    source: "SourceDecl", sidecar: "Sidecar", value_column: str
) -> str | None:
    """A history grain's `where: {value: …}` as a condition over the value
    read in its property's declared type (a text the type cannot hold is NULL).

    The one rendering of the predicate: the grain's own rows and the
    population an fk into the table closes over share it.

    Args:
        source: The history grain's source.
        sidecar: The open emit's sidecar.
        value_column: The quoted column holding the `history` text.

    Returns:
        One SQL condition, or None when the source has no `where`.

    Raises:
        ExportError: The kind's records table is not in the sidecar.
        SidecarStructureError: The property's type is not a type name.
    """
    predicate = source.history_value()
    if predicate is None:
        return None
    assert source.property is not None, "a history grain carries its property"
    sql_type = history_value_type(sidecar, source.kind, source.property)
    typed = read_history_value(value_column, sql_type).expr
    return render_expression_predicate(typed, predicate, sql_type)


def other_where_property(
    other_where: "Mapping[str, PredicateValue]", grain_kind: str, sidecar: "Sidecar"
) -> str | None:
    """The one property of the grain's kind the `history` rows an `elapsed`'s
    `other_where` selects are of.

    The one lookup its start bound, its condition over `value` and that
    condition's load check share: the corrupters' over the same entries
    (`single_tracked_property`), and beside it the one property named whose
    column a corrupt run dropped or renamed.

    Args:
        other_where: The `elapsed`'s `other_where`.
        grain_kind: The table's grain kind, which the rows are of unless
            `other_where` names a `kind`.
        sidecar: The open emit's sidecar.

    Returns:
        The property's bare name; None when the rows are of several
        properties, of none, or of another kind's.
    """
    where = {"kind": grain_kind, **other_where}
    tracked = single_tracked_property(where, sidecar)
    if tracked is not None:
        return tracked.name if tracked.kind == grain_kind else None
    named = named_properties(where)
    if len(named) != 1 or selected_kinds(where, sidecar) != (grain_kind,):
        return None
    return next(iter(named))


def elapsed_value_types(
    elapsed: "ElapsedSpec", source: "SourceDecl", sidecar: "Sidecar"
) -> tuple[str | None, str | None]:
    """The types an `elapsed`'s two bounds over `history.value` are read in.

    The one lookup the bounds' reads and their load check share. Called for a
    grain whose source table is `history`.

    Args:
        elapsed: The column's `elapsed` spec.
        source: The table's grain source.
        sidecar: The open emit's sidecar.

    Returns:
        (start, end): the declared type of the one property `other_where`
        leaves at the start, of the grain's at the end; BIGINT, what a bound is, where
        the kind's records table lacks the property's column (a corrupt run
        dropped or renamed it); None for a bound that is not `value`, or whose
        rows are of no one property of the grain's kind.

    Raises:
        ExportError: The kind's records table is not in the sidecar.
    """
    start_property = other_where_property(elapsed.other_where, source.kind, sidecar)
    types: list[str | None] = []
    for column, property_name in (
        (elapsed.start_source, start_property),
        (elapsed.end_source, source.property),
    ):
        value_type = None
        if column == "value" and property_name is not None:
            value_type = history_value_type(sidecar, source.kind, property_name)
            if _lacks_property_column(sidecar, source.kind, property_name):
                value_type = "BIGINT"
        types.append(value_type)
    return types[0], types[1]


def _elapsed_instant_sql(qualified: str, history_type: str | None) -> str:
    """One bound of an `elapsed` delta as BIGINT ns.

    Args:
        qualified: SQL of the bound's column.
        history_type: For `history.value`, the type its text is read in
            first (`read_history_value`: a text the type cannot hold is
            NULL); None for every other column.

    Returns:
        A BIGINT SQL expression.
    """
    if history_type is not None:
        qualified = read_history_value(qualified, history_type).expr
    return f"CAST({qualified} AS BIGINT)"


def _elapsed_correlation_sql(
    correlate_on: str,
    grain_type: str | None,
    counterpart_type: str | None,
    grain_alias: str,
) -> tuple[str, str]:
    """The two sides an `elapsed` matches its rows on.

    A history grain's `value` is typed and the counterpart rows hold `history`
    text. Rows of the grain's own type match by typed value, and so do those of
    another numeric type, each side read in its own: read as the grain's type, a
    DOUBLE's `5.4` would be a BIGINT's 5. Any others match by text. A grain
    value its type cannot read is NULL and matches no row either way. The
    counterpart side is grouped as it is compared, so a grain row meets one
    group at most.

    Args:
        correlate_on: The column both sides are matched on.
        grain_type: The type the grain's `correlate_on` was read in from
            `history`; None for any other column.
        counterpart_type: The declared type of the one property the
            counterpart rows are of; None for rows of no one property.
        grain_alias: SQL alias for the grain table.

    Returns:
        (counterpart, grain): the SQL of each side, the grain's qualified.
    """
    counterpart = f'"{correlate_on}"'
    grain = f'"{grain_alias}"."{correlate_on}"'
    if grain_type is None:
        return counterpart, grain
    if counterpart_type is not None:
        typed = read_history_value(counterpart, counterpart_type).expr
        if counterpart_type == grain_type or (
            is_integer_type(counterpart_type) and is_integer_type(grain_type)
        ):
            return typed, grain
        if is_numeric_type(counterpart_type) and is_numeric_type(grain_type):
            return f"CAST({typed} AS DOUBLE)", f"CAST({grain} AS DOUBLE)"
    text = f'"{grain_alias}"."{HISTORY_TEXT_COLUMN}"'
    return counterpart, f"CASE WHEN {grain} IS NOT NULL THEN {text} END"


def build_elapsed_expr(
    col_decl: "ColumnDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    grain_alias: str,
    table_decl: "TableDecl",
) -> tuple[str, list[str]]:
    """Build a SQL expression for a `derived: elapsed` column (cross-row time delta).

    Resolves the counterpart row via a LEFT JOIN to a pre-aggregated subquery
    aliased as ``_el_<colname>``.  The subquery selects MIN(start_source) for each
    correlate_on group filtered by other_where, so duplicates are handled
    deterministically (earliest row wins) and there is no fan-out.

    Renders one of two exclusive forms per ElapsedSpec.exactly_one_rendering:
    a numeric DOUBLE at the declared `unit` (today's rendering), or a
    µs-precision INTERVAL (`as: interval`) — sign-preserving, equal to the
    numeric rendering at µs.

    Each bound is cast to BIGINT. Over `history.value` a bound is read in its
    property's declared type first (`elapsed_value_types`): at the end bound
    the grain's own `value`, already that type (the grain reads it so); at
    the start and in a condition over `value`, the `history` text of the one
    property `other_where` leaves. Rows of no one property have no
    declared type: a bound over them is refused at load
    (`check_elapsed_bounds_are_numeric`), the condition compares the text. An
    unreadable end renders NULL; an unreadable start is skipped by the MIN;
    an unreadable value is NULL in the condition. A correlation on `value`
    matches a value, never an unreadable one (`_elapsed_correlation_sql`).

    Args:
        col_decl: A ColumnDecl with derived.elapsed set.
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar (for other_where column type lookup).
        grain_alias: SQL alias for the grain table.
        table_decl: The output table declaration; its source types a bound
            over a history grain's `value`.

    Returns:
        (select_expr, [join_clause]) — the SELECT expression and a single JOIN clause.

    Raises:
        ExportError: source_table_name is not found in the sidecar.
    """
    assert col_decl.derived is not None and col_decl.derived.elapsed is not None
    el = col_decl.derived.elapsed
    col_name = col_decl.name
    subquery_alias = f"_el_{col_name}"

    # Resolve column types for other_where literals
    try:
        col_types = {cs.name: cs.type for cs in sidecar.columns(source_table_name)}
    except Exception as exc:
        from fabulexa_forge.reader.errors import TableNotFoundError

        if isinstance(exc, TableNotFoundError):
            raise ExportError(
                f"elapsed column '{col_name}': source table"
                f" '{source_table_name}' not found in sidecar"
            ) from exc
        raise

    # Build the other_where filter for the subquery (there is exactly one k/v pair
    # per the spec, but the model allows multiple; handle all of them)
    source = table_decl.source
    value_type = None
    if source_table_name == "history":
        property_name = other_where_property(el.other_where, source.kind, sidecar)
        if property_name is not None:
            value_type = history_value_type(sidecar, source.kind, property_name)
    where_parts = []
    for disc_col, disc_val in el.other_where.items():
        if disc_col == "value" and value_type is not None:
            typed = read_history_value('"value"', value_type).expr
            where_parts.append(render_expression_predicate(typed, disc_val, value_type))
            continue
        # disc_col existence is guaranteed by check_elapsed_columns_exist at
        # resolve_table; hard lookup fails loud if that invariant is ever bypassed.
        col_type = col_types[disc_col]
        where_parts.append(
            render_predicate_condition(disc_col, disc_val, col_type, None)
        )
    where_sql = " AND ".join(where_parts)

    start_type, end_type = (
        elapsed_value_types(el, source, sidecar)
        if source_table_name == "history"
        else (None, None)
    )
    start_sql = _elapsed_instant_sql(f'"{el.start_source}"', start_type)
    end_sql = _elapsed_instant_sql(f'"{grain_alias}"."{el.end_source}"', end_type)
    corr_sql, grain_corr_sql = _elapsed_correlation_sql(
        el.correlate_on,
        history_grain_value_type(source, sidecar, el.correlate_on),
        value_type,
        grain_alias,
    )
    join_clause = (
        f"LEFT JOIN ("
        f"SELECT {corr_sql} AS corr,"
        f" MIN({start_sql}) AS start_ns"
        f' FROM "{source_table_name}"'
        f" WHERE {where_sql}"
        f" GROUP BY {corr_sql}"
        f') AS "{subquery_alias}"'
        f' ON "{subquery_alias}".corr = {grain_corr_sql}'
    )

    delta_ns = f'({end_sql} - "{subquery_alias}".start_ns)'
    if el.as_ == "interval":
        select_expr = f'to_microseconds({delta_ns} // 1000) AS "{col_name}"'
    else:
        assert el.unit is not None
        div = _ELAPSED_DIVISORS[el.unit]
        select_expr = f'{delta_ns} / {div} AS "{col_name}"'

    return select_expr, [join_clause]


def build_date_parse_expr(
    col_decl: "ColumnDecl",
    source_expr: str,
    table_label: str,
    on_unreadable: "OnUnreadable" = "error",
) -> str:
    """Build a SQL expression for a `derived: date_parse` column.

    Delegates to `render_date_parse_expr` — the one VARCHAR->DATE parse
    renderer every mode shares. Type and existence gates run at plan time
    (DateParseSourceColumn, ProjectionColumnExists); this builder assumes
    both already passed. A pure per-row value function of source_expr.

    Args:
        col_decl: A ColumnDecl with derived.date_parse set.
        source_expr: SQL expression producing the VARCHAR source value.
        table_label: The output table name interpolated into the strict-
            parse guard's error message.
        on_unreadable: What a value not matching the format does.

    Returns:
        A SQL expression fragment ending in `AS "<col_decl.name>"`.
    """
    assert col_decl.derived is not None and col_decl.derived.date_parse is not None
    dp = col_decl.derived.date_parse
    return render_date_parse_expr(
        source_expr, dp.format, col_decl.name, dp.from_, table_label, on_unreadable
    )


def build_decimal_expr(
    col_decl: "ColumnDecl",
    source_expr: str,
    table_label: str,
    on_unreadable: "OnUnreadable" = "error",
) -> str:
    """Build a SQL expression for a `derived: decimal` column.

    Delegates to `render_decimal_expr` — the one decimal rendering
    authority every mode shares — and aliases its bare expression. The
    source-type gate (DecimalSourceIsDouble) runs at plan time; this
    builder assumes it already passed. A pure per-row value function of
    source_expr.

    Args:
        col_decl: A ColumnDecl with derived.decimal set.
        source_expr: SQL expression producing the DOUBLE source value.
        table_label: The output table name interpolated into the overflow
            guard's error message.
        on_unreadable: What a value the type cannot hold does.

    Returns:
        A SQL expression fragment ending in `AS "<col_decl.name>"`.
    """
    assert col_decl.derived is not None and col_decl.derived.decimal is not None
    dec = col_decl.derived.decimal
    precision, scale = dec.as_
    expr = render_decimal_expr(
        source_expr, precision, scale, col_decl.name, table_label, on_unreadable
    )
    return f'{expr} AS "{col_decl.name}"'


def partial_derivation(
    col_decl: "ColumnDecl",
) -> "tuple[str, PartialElection] | None":
    """A `derived: duration` or `bool_parse` column's source and election.

    Args:
        col_decl: The column declaration.

    Returns:
        (grain-surface source column, the election as a `render` map spells it),
        or None for any other column.
    """
    derived = col_decl.derived
    if derived is None:
        return None
    if derived.duration is not None:
        return derived.duration.from_, DurationElection(duration=derived.duration.unit)
    if derived.bool_parse is not None:
        texts = derived.bool_parse.texts
        return derived.bool_parse.from_, BoolParseElection(bool_parse=texts)
    return None


def build_partial_expr(
    col_decl: "ColumnDecl",
    source_expr: str,
    table_label: str,
    sidecar: "Sidecar",
) -> str:
    """Build a SQL expression for a `derived: duration` or `bool_parse` column.

    Delegates to `render_partial_expr` — the one rendering of either every mode
    shares — and aliases its bare expression. The source gate
    (DurationSourceIsInteger, BoolParseSourceIsVarchar) runs at plan time; this
    builder assumes it already passed. A pure per-row value function of
    source_expr.

    Args:
        col_decl: A ColumnDecl with derived.duration or derived.bool_parse set.
        source_expr: SQL expression producing the source value.
        table_label: The output table name interpolated into the error a value
            the election cannot publish raises on an unmarked bundle.
        sidecar: The open emit's sidecar (`on_unpublishable`).

    Returns:
        A SQL expression fragment ending in `AS "<col_decl.name>"`.
    """
    read = partial_derivation(col_decl)
    assert read is not None, "a duration or bool_parse column"
    expr = render_partial_expr(
        source_expr, read[1], on_unpublishable(sidecar), table_label, col_decl.name
    )
    return f'{expr} AS "{col_decl.name}"'


def build_json_keys_expr(
    col_decl: "ColumnDecl",
    source_expr: str,
    table_label: str,
    on_unreadable: "OnUnreadable" = "error",
) -> str:
    """Build a SQL expression for a `derived: json_keys` column.

    Delegates to `render_json_keys_expr` — the one JSON rendering
    authority every mode shares — and aliases its bare expression. The
    source-type gate (JsonKeysSourceIsVarchar) runs at plan time; this
    builder assumes it already passed. A pure per-row value function of
    source_expr.

    Args:
        col_decl: A ColumnDecl with derived.json_keys set.
        source_expr: SQL expression producing the VARCHAR JSON payload.
        table_label: The output table name interpolated into the payload
            guard's error messages.
        on_unreadable: What a payload the election cannot publish does.

    Returns:
        A SQL expression fragment ending in `AS "<col_decl.name>"`.
    """
    assert col_decl.derived is not None and col_decl.derived.json_keys is not None
    json_keys = col_decl.derived.json_keys
    expr = render_json_keys_expr(
        source_expr,
        json_keys.keep,
        json_keys.round or {},
        col_decl.name,
        table_label,
        on_unreadable,
    )
    return f'{expr} AS "{col_decl.name}"'


def resolve_date_ref_source(spec: "DateRefSpec") -> str | None:
    """The one base column a `date_ref` spec reads, or None.

    The instant shape's `source`, the parse shape's `from_`, or None for
    the bound shape, which reads no base column — its input is the SCD-2
    version relation's bound. Shared by every reader of a `date_ref`
    column's source identity (provenance, the slice-only read surface,
    window-variance classification, the records-grain builder); each takes
    its no-column path on None, and a reader that needs the bound reads
    `spec.scd_window`.

    Args:
        spec: The column's `date_ref` spec.

    Returns:
        The source column name as declared, or None for the bound shape.
    """
    if spec.source is not None:
        return spec.source
    if spec.from_ is not None:
        return spec.from_
    return None


def render_date_ref_expr(
    spec: "DateRefSpec",
    qualified_source: str,
    out_name: str,
    table_label: str,
    anchor: "EffectiveAnchor | None",
    on_unreadable: "OnUnreadable" = "error",
) -> str:
    """Render the SQL SELECT fragment for one `date_ref` column.

    Instant and bound shapes: `anchor_temporal_expr` with the `date`
    election over `qualified_source` (the caller has already enforced the
    anchor rule, so `anchor` is non-None here — asserted), then
    `date_key_expr`. Parse shape: over `date_parse_expr` (its loud
    non-matching-cell failure naming `table_label`, unchanged) cast to
    DATE, then `date_key_expr`. Either way the fragment ends in
    `AS "<out_name>"` and is NULL-propagating; every shape composes the
    bare forms of the shared renderers, never a re-spelling of their SQL.

    Args:
        spec: The column's `date_ref` spec.
        qualified_source: The fully table-qualified SQL for whichever
            input the spec's shape reads — the caller qualifies
            `spec.source` or `spec.from_` (grain alias, or the SCD-2
            tracked cast), or for the bound shape the version relation's
            `version_start` / `version_end` column.
        out_name: The output column name.
        table_label: The output table name, interpolated into the parse
            shape's mismatch error; unused by the other shapes.
        anchor: The resolved anchor; consulted by the instant and bound
            shapes only.
        on_unreadable: What a value not matching the parse shape's format does.

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out_name>"`.
    """
    if spec.from_ is not None:
        assert spec.format is not None
        parsed = date_parse_expr(
            qualified_source, spec.format, spec.from_, table_label, on_unreadable
        )
        date_sql = f"CAST({parsed} AS DATE)"
    else:
        assert anchor is not None, (
            "date_ref instant/bound shape requires a resolved anchor"
        )
        date_sql = anchor_temporal_expr(anchor, qualified_source, "date")
    return f'{date_key_expr(date_sql)} AS "{out_name}"'


def build_column_expr(
    col_decl: "ColumnDecl",
    anchor: "EffectiveAnchor | None",
    table_decl: "TableDecl | None" = None,
    source_grain: str | None = None,
    anchor_kind: str | None = None,
    config: "DimensionalConfig | None" = None,
    sidecar: "Sidecar | None" = None,
    election: "Election | None" = None,
    grain_alias: str = "_grain",
    source_table_name: str | None = None,
) -> tuple[str, list[str]]:
    """Dispatch a ColumnDecl to the appropriate expression builder.

    Returns a (select_expr, join_clauses) pair. For non-FK columns,
    join_clauses is always empty. For fk columns, join_clauses contains
    the LEFT JOIN fragment(s) required to resolve the path.

    Non-FK grain columns are qualified with grain_alias to avoid ambiguity
    when FK JOINs introduce additional tables (e.g. both the grain and a
    joined records table expose a `record_id` column).

    Args:
        col_decl: The column declaration (exactly one mode set).
        anchor: The resolved EffectiveAnchor, or None.
        table_decl: The output table declaration (required for fk columns).
        source_grain: The grain type string (required for fk columns).
        anchor_kind: The record kind of the grain's anchor (required for fk).
        config: The dimensional config (required for fk columns).
        sidecar: The open emit's sidecar (required for fk columns).
        election: The resolved election (for fk columns), or None to
            resolve the all-default election internally (every kind
            elects record_id).
        grain_alias: SQL alias of the base grain table (default: "_grain").
            Used to qualify from/correlation column references.
        source_table_name: The resolved DuckDB source table name, used to look
            up the DuckDB type of value_map.from_ for WHEN predicate typing.
            When None, value_map predicates use VARCHAR.

    Returns:
        (select_expr, join_clauses) — join_clauses is [] for non-FK modes.

    Raises:
        AssertionError: No column mode is set (parse-time validators prevent
            this); a `date_ref` column's `resolve_date_ref_source` returns
            None (the bound shape reads no source column, and
            `DateRefWindowBoundRequiresScd2` refuses it on every
            non-type-2 table before compile, so the records-grain builder
            never sees it) — "date_ref on the records-grain builder reads
            a source column".
    """
    if col_decl.from_ is not None:
        return build_from_expr(col_decl, grain_alias), []
    if col_decl.correlation is not None:
        return build_correlation_expr(col_decl, grain_alias), []
    if col_decl.null is not None:
        return build_null_expr(col_decl), []
    if col_decl.date_ref is not None:
        assert table_decl is not None, "table_decl required for date_ref column"
        date_ref = col_decl.date_ref
        source_column = resolve_date_ref_source(date_ref)
        assert source_column is not None, (
            "date_ref on the records-grain builder reads a source column"
        )
        qualified_source, on_unreadable = election_source(
            table_decl, sidecar, grain_alias, source_column, "VARCHAR"
        )
        return (
            render_date_ref_expr(
                date_ref,
                qualified_source,
                col_decl.name,
                table_decl.name,
                anchor,
                on_unreadable,
            ),
            [],
        )
    if col_decl.fk is not None:
        assert table_decl is not None, "table_decl required for fk column"
        assert source_grain is not None, "source_grain required for fk column"
        assert anchor_kind is not None, "anchor_kind required for fk column"
        assert config is not None, "config required for fk column"
        assert sidecar is not None, "sidecar required for fk column"
        from fabulexa_forge.exporters.dimensional.fk import (
            build_fk_expr,
            check_fk_target_is_dim,
        )
        from fabulexa_forge.exporters.dimensional.populations import (
            resolve_fk_surface,
        )

        target_table_decl = check_fk_target_is_dim(col_decl, table_decl, config)
        target_kind = target_table_decl.source.kind
        resolved_election = (
            election if election is not None else resolve_election(sidecar, None)
        )
        resolved_surface = resolve_fk_surface(
            resolved_election, target_kind, col_decl.fk.target_key
        )
        fk_render = build_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            source_grain=source_grain,
            anchor_kind=anchor_kind,
            destination=target_table_decl,
            sidecar=sidecar,
            resolved_surface=resolved_surface,
        )
        return fk_render.select_expr, list(fk_render.joins)
    if col_decl.derived is not None:
        derived = col_decl.derived
        if derived.ordinal is not None:
            return build_ordinal_expr(col_decl, grain_alias, table_decl), []
        if derived.value_map is not None:
            # Resolve source column type for WHEN predicate literal typing
            source_col_type = "VARCHAR"
            if sidecar is not None and source_table_name is not None:
                grain_type = (
                    None
                    if table_decl is None
                    else history_grain_value_type(
                        table_decl.source, sidecar, derived.value_map.from_
                    )
                )
                source_col_type = grain_type or resolve_source_column_type(
                    sidecar,
                    source_table_name,
                    derived.value_map.from_,
                    f"value_map column '{col_decl.name}'",
                )
            source_expr = f'"{grain_alias}"."{derived.value_map.from_}"'
            return build_value_map_expr(col_decl, source_expr, source_col_type), []
        if derived.timestamp is not None:
            assert table_decl is not None, "table_decl required for timestamp column"
            source_expr, _ = election_source(
                table_decl, sidecar, grain_alias, derived.timestamp.source, "BIGINT"
            )
            return build_timestamp_expr(col_decl, anchor, source_expr), []
        if derived.elapsed is not None:
            assert sidecar is not None, "sidecar required for elapsed column"
            assert source_table_name is not None, (
                "source_table_name required for elapsed column"
            )
            assert table_decl is not None, "table_decl required for elapsed column"
            return build_elapsed_expr(
                col_decl, source_table_name, sidecar, grain_alias, table_decl
            )
        if derived.date_parse is not None:
            assert table_decl is not None, "table_decl required for date_parse column"
            source_expr, on_unreadable = election_source(
                table_decl, sidecar, grain_alias, derived.date_parse.from_, "VARCHAR"
            )
            return (
                build_date_parse_expr(
                    col_decl, source_expr, table_decl.name, on_unreadable
                ),
                [],
            )
        if derived.decimal is not None:
            assert table_decl is not None, "table_decl required for decimal column"
            source_expr, on_unreadable = election_source(
                table_decl, sidecar, grain_alias, derived.decimal.from_, "DOUBLE"
            )
            return (
                build_decimal_expr(
                    col_decl, source_expr, table_decl.name, on_unreadable
                ),
                [],
            )
        partial = partial_derivation(col_decl)
        if partial is not None:
            assert table_decl is not None, "table_decl required for partial column"
            assert sidecar is not None, "sidecar required for partial column"
            source_column, partial_election = partial
            source_expr, _ = election_source(
                table_decl,
                sidecar,
                grain_alias,
                source_column,
                partial_source_type(partial_election),
            )
            return (
                build_partial_expr(col_decl, source_expr, table_decl.name, sidecar),
                [],
            )
        if derived.json_keys is not None:
            assert table_decl is not None, "table_decl required for json_keys column"
            source_expr, on_unreadable = election_source(
                table_decl, sidecar, grain_alias, derived.json_keys.from_, "VARCHAR"
            )
            return (
                build_json_keys_expr(
                    col_decl, source_expr, table_decl.name, on_unreadable
                ),
                [],
            )
        # scd_window columns are assembled by the SCD-2 builder in scd.py;
        # if reached here the caller passed an scd_window column outside that path
        raise AssertionError(f"unsupported derived spec on column '{col_decl.name}'")
    if col_decl.lookup is not None:
        assert table_decl is not None, "table_decl required for lookup column"
        assert source_grain is not None, "source_grain required for lookup column"
        assert anchor_kind is not None, "anchor_kind required for lookup column"
        assert sidecar is not None, "sidecar required for lookup column"
        from fabulexa_forge.exporters.dimensional.lookup import build_lookup_expr

        return build_lookup_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind=anchor_kind,
            anchor_alias=grain_alias,
            source_grain=source_grain,
            sidecar=sidecar,
            anchor=anchor,
        )
    raise AssertionError(f"no column mode set on '{col_decl.name}'")


def resolve_carried_source_column(col_decl: "ColumnDecl") -> str | None:
    """Resolve the single source column name a ColumnDecl's value faithfully carries.

    Covers every source-bearing spelling: `from` -> from_; `correlation` ->
    correlation; the pure per-row value renderings `derived: decimal` /
    `duration` / `bool_parse` / `json_keys` / `date_parse` / `value_map` -> the
    mode's own `from_`;
    `derived: timestamp` -> timestamp.source; `date_ref` -> its instant
    shape's `source` or its parse shape's `from_` (via `resolve_date_ref_source`;
    a bound-shape `date_ref` returns None — it reads no single source column,
    exactly as `derived: scd_window` does — so `build_column_provenance`
    stamps no entry for it). Every other mode (`null`, `fk`, `lookup`,
    `derived: ordinal` / `elapsed` / `scd_window`) carries no single
    faithfully-mapped source column and returns None — a computed value,
    not a carry.

    Args:
        col_decl: The output column declaration.

    Returns:
        The source column name as declared, or None when the mode reads no
        single source column.
    """
    if col_decl.from_ is not None:
        return col_decl.from_
    if col_decl.correlation is not None:
        return col_decl.correlation
    if col_decl.derived is not None:
        derived = col_decl.derived
        if derived.decimal is not None:
            return derived.decimal.from_
        partial = partial_derivation(col_decl)
        if partial is not None:
            return partial[0]
        if derived.json_keys is not None:
            return derived.json_keys.from_
        if derived.date_parse is not None:
            return derived.date_parse.from_
        if derived.value_map is not None:
            return derived.value_map.from_
        if derived.timestamp is not None:
            return derived.timestamp.source
    if col_decl.date_ref is not None:
        return resolve_date_ref_source(col_decl.date_ref)
    return None


def _value_map_display(out_val: "int | float | str") -> str:
    """The declared-values display text of one value_map output value.

    Mirrors `build_value_map_expr`'s literal forms as DuckDB renders them:
    strings verbatim, booleans lowercase, numbers via str().

    Args:
        out_val: One `value_map.map` output value.

    Returns:
        The value as it appears in the materialized column's text form.
    """
    if isinstance(out_val, bool):
        return "true" if out_val else "false"
    if isinstance(out_val, str):
        return out_val
    return str(out_val)


def build_column_provenance(
    col_decl: "ColumnDecl",
    source_table_name: str,
    anchor_kind: str,
    history_property: str | None,
    channels: "Mapping[str, GrainChannelDoc]",
) -> ColumnProvenance | None:
    """Stamp one output column's provenance entry, or None for a computed column.

    A `lookup` column's entry names the looked-up property's own source:
    `records__<terminal kind>` / `prop__<property>` — the terminal kind is
    `lookup.to` when given, else the grain's own anchor_kind (zero-hop self
    lookup). Every other carried column (`resolve_carried_source_column`)
    is keyed against source_table_name — the grain's resolved DuckDB source
    table, the same identity already used for column-type resolution. A
    `derived: value_map` column additionally stamps its applied map as
    (source value, rendered text) pairs in declaration order, so the
    documentation channel declares the post-map domain rather than the
    source property's. A `derived: json_keys` column under `keep` stamps its
    published keys, and a `derived: duration` or `bool_parse` column its election.
    A carry of a grain channel (a key of `channels`) stamps the channel's documentation,
    and one of a history grain's `value` the property it holds.

    Args:
        col_decl: The output column declaration.
        source_table_name: The grain's resolved DuckDB source table name.
        anchor_kind: The grain's record kind (table_decl.source.kind).
        history_property: A history grain's property; None on every other grain.
        channels: The grain's channels by surface column (the journey
            grain's `lifecycle`, `state`, `run`); empty on every other grain.

    Returns:
        The column's ColumnProvenance, or None for a computed column
        (`null`, `fk`, `derived: ordinal` / `elapsed` / `scd_window`).
    """
    if col_decl.lookup is not None:
        terminal_kind = (
            col_decl.lookup.to if col_decl.lookup.to is not None else anchor_kind
        )
        return ColumnProvenance(
            source_table=f"records__{terminal_kind}",
            source_column=f"prop__{col_decl.lookup.property}",
        )
    src = resolve_carried_source_column(col_decl)
    if src is None:
        return None
    value_map = None
    if col_decl.derived is not None and col_decl.derived.value_map is not None:
        value_map = tuple(
            (src_val, _value_map_display(out_val))
            for src_val, out_val in col_decl.derived.value_map.map.items()
        )
    kept_keys = None
    if col_decl.derived is not None and col_decl.derived.json_keys is not None:
        keep = col_decl.derived.json_keys.keep
        kept_keys = tuple(keep) if keep is not None else None
    partial = partial_derivation(col_decl)
    return ColumnProvenance(
        source_table=source_table_name,
        source_column=src,
        value_map=value_map,
        channel=channels.get(src),
        kept_keys=kept_keys,
        partial=partial[1] if partial is not None else None,
        history_of=(
            (f"{RECORDS_TABLE_PREFIX}{anchor_kind}", f"prop__{history_property}")
            if history_property is not None and src == "value"
            else None
        ),
    )


def json_keys_reads(
    table_decl: "TableDecl", source_table_name: str, sidecar: "Sidecar"
) -> list[JsonKeysRead]:
    """The table's `derived: json_keys` columns, as the unseen-key check reads
    them.

    A history grain's `value` is one property's values, so its read names that
    property: its records column and its `history` rows. It has no read when
    the records table lacks the column.

    Args:
        table_decl: The resolved output table declaration.
        source_table_name: The grain's resolved DuckDB source table name.
        sidecar: The open emit's sidecar.

    Returns:
        One read per such column, `columns` declaration order.
    """
    source = table_decl.source
    on_history = source.grain in ("history_point", "history_interval")
    reads: list[JsonKeysRead] = []
    for col_decl in table_decl.columns:
        if col_decl.derived is None or col_decl.derived.json_keys is None:
            continue
        spec = col_decl.derived.json_keys
        if not on_history or spec.from_ != "value":
            reads.append(
                json_keys_read(
                    sidecar, table_decl.name, source_table_name, spec.from_, spec
                )
            )
            continue
        assert source.property is not None, "a history grain names its property"
        records_table = f"{RECORDS_TABLE_PREFIX}{source.kind}"
        column = f"prop__{source.property}"
        if column in {col_spec.name for col_spec in sidecar.columns(records_table)}:
            reads.append(
                JsonKeysRead(
                    output_table=table_decl.name,
                    source_table=records_table,
                    source_column=column,
                    tracked_property=source.property,
                    keys=named_json_keys(spec),
                )
            )
    return reads


def build_table_provenance(
    table_decl: "TableDecl",
    source_table_name: str,
    anchor_kind: str,
    channels: "Mapping[str, GrainChannelDoc]",
) -> "Mapping[str, ColumnProvenance]":
    """Stamp every declared column's provenance entry for one output table.

    Shared by every grain builder (records, history_point, history_interval,
    membership, journey, scd: type2) — all resolve the same source_table_name
    that `resolve_table` already returned, so one pass over table_decl.columns
    covers every grain uniformly.

    Args:
        table_decl: The output table declaration.
        source_table_name: The grain's resolved DuckDB source table name.
        anchor_kind: The grain's record kind (table_decl.source.kind).
        channels: The grain's channels by surface column
            (`build_column_provenance`).

    Returns:
        Output column name -> ColumnProvenance, for every faithfully carried
        column; computed columns get no entry.
    """
    source = table_decl.source
    on_history = source.grain in ("history_point", "history_interval")
    history_property = source.property if on_history else None
    provenance: dict[str, ColumnProvenance] = {}
    for col_decl in table_decl.columns:
        entry = build_column_provenance(
            col_decl, source_table_name, anchor_kind, history_property, channels
        )
        if entry is not None:
            provenance[col_decl.name] = entry
    return provenance
