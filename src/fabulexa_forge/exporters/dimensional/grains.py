"""Grain SQL builders for the dimensional exporter.

Each function builds the FROM / WHERE / ORDER BY clauses for one grain type.
Column expressions come from the columns module; grain builders assemble them
into complete SELECT statements.

All functions are module-level for independent testability.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import (
        DimensionalConfig,
        PredicateValue,
        TableDecl,
    )
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.query_spec import ColumnProvenance
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge.derivations.properties import read_history_value
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
    build_records_row_ordinal_sql,
)
from fabulexa_forge.derivations.versioned_intervals import (
    build_versioned_intervals_sql,
)
from fabulexa_forge.exporters.dimensional.columns import (
    build_column_expr,
    build_table_provenance,
    history_value_condition,
    history_value_type,
)
from fabulexa_forge.exporters.dimensional.fk import (
    find_membership_table,
    membership_edge_order_keys,
)
from fabulexa_forge.exporters.dimensional.journey import (
    journey_channel_docs,
    journey_lifecycles,
    journey_relation_parts,
)
from fabulexa_forge.exporters.dimensional.populations import (
    owner_selected_sql,
    state_selected_sql,
)
from fabulexa_forge.exporters.dimensional.scd import build_scd2_sql
from fabulexa_forge.exporters.selection_spine import split_membership_where
from fabulexa_forge.reader.relations import (
    build_history_relation_sql,
    build_membership_relation_sql,
)

HISTORY_TEXT_COLUMN: Final[str] = "value_text"
"""A history grain's `history` text behind its typed `value`, never an output
column: the `history-value-uncastable` count reads it to tell an unreadable
text from a NULL one."""


def _collect_column_exprs_and_joins(
    table_decl: "TableDecl",
    anchor: "EffectiveAnchor | None",
    source_grain: str,
    anchor_kind: str,
    config: "DimensionalConfig | None",
    sidecar: "Sidecar | None",
    source_table_name: str | None = None,
    election: "Election | None" = None,
) -> tuple[list[str], list[str]]:
    """Collect SELECT expressions and JOIN clauses for all columns.

    Args:
        table_decl: The output table declaration.
        anchor: The resolved EffectiveAnchor, or None.
        source_grain: The grain type string.
        anchor_kind: The anchor record kind.
        config: The dimensional config (for fk resolution), or None when no fk.
        sidecar: The open emit's sidecar (for fk resolution), or None when no fk.
        source_table_name: The resolved DuckDB source table name, forwarded to
            build_column_expr for value_map WHEN predicate type resolution.
        election: The resolved election (for fk columns), or None to resolve
            the all-default election internally.

    Returns:
        (col_exprs, join_clauses) — SELECT expressions and deduplicated JOIN clauses.
    """
    col_exprs: list[str] = []
    join_clauses: list[str] = []
    seen_joins: set[str] = set()

    for col_decl in table_decl.columns:
        expr, joins = build_column_expr(
            col_decl=col_decl,
            anchor=anchor,
            table_decl=table_decl,
            source_grain=source_grain,
            anchor_kind=anchor_kind,
            config=config,
            sidecar=sidecar,
            source_table_name=source_table_name,
            election=election,
        )
        col_exprs.append(expr)
        for j in joins:
            if j not in seen_joins:
                join_clauses.append(j)
                seen_joins.add(j)

    return col_exprs, join_clauses


@dataclass(frozen=True)
class _GrainQuery:
    """One grain's compiled query, in parts.

    Attributes:
        col_exprs: The SELECT-list expressions, column order.
        from_sql: `FROM (<grain relation>) AS "_grain"` and every column's
            LEFT JOIN clause.
        order_by: The grain's total ORDER BY list.
    """

    col_exprs: list[str]
    from_sql: str
    order_by: str

    def sql(self, extra_col_exprs: "list[str] | None") -> str:
        """The complete SELECT, `extra_col_exprs` appended to the list."""
        select_list = ", ".join([*self.col_exprs, *(extra_col_exprs or [])])
        return f"SELECT {select_list} {self.from_sql} ORDER BY {self.order_by}"


def _join_sql(join_clauses: "list[str]") -> str:
    """The JOIN clauses, each with a leading space."""
    return (" " + " ".join(join_clauses)) if join_clauses else ""


def _records_query(
    table_decl: "TableDecl",
    source_table_name: str,
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None",
    sidecar: "Sidecar",
    election: "Election | None",
) -> _GrainQuery:
    """The records grain's query parts (`build_records_sql`)."""
    source = table_decl.source
    col_exprs, join_clauses = _collect_column_exprs_and_joins(
        table_decl=table_decl,
        anchor=anchor,
        source_grain=source.grain,
        anchor_kind=source.kind,
        config=config,
        sidecar=sidecar,
        source_table_name=source_table_name,
        election=election,
    )
    # The grain relation: every records row with the fold spine's row ordinal,
    # numbered before source.where narrows. The format authors no base-table
    # SQL; row_ordinal keys the per-row joins and the order, never an output.
    records_filter: dict[str, PredicateValue] = (
        dict(source.where) if source.where else {}
    )
    grain_sql = build_records_row_ordinal_sql(
        sidecar, fork_path, source.kind, records_filter
    )
    if source.state:
        grain_sql = state_selected_sql(
            sidecar, fork_path, source.kind, source.state, grain_sql
        )
    order_by = ", ".join(
        [
            '"_grain"."record_id"',
            f'"_grain"."{ROW_ORDINAL_COLUMN}"',
            *membership_edge_order_keys(table_decl),
        ]
    )
    return _GrainQuery(
        col_exprs,
        f'FROM ({grain_sql}) AS "_grain"{_join_sql(join_clauses)}',
        order_by,
    )


def build_records_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None" = None,
    sidecar: "Sidecar | None" = None,
    extra_col_exprs: "list[str] | None" = None,
    election: "Election | None" = None,
) -> str:
    """Build the SELECT SQL for a records grain (Type-1 dim or fact).

    Composes the row-ordinal relation (`build_records_row_ordinal_sql`) as a
    subquery aliased as "_grain": one row per records row, so a duplicated
    record's copies are two grain rows. The format authors no base-table SQL.
    Every reference-path join on it is per records row, on
    `(record_id, row_ordinal)`. Rows are ordered by `(record_id, row_ordinal)`
    then each via:membership FK edge's `join_index` in column order
    (`membership_edge_order_keys`): an owner's fan-out reads in the
    membership's join order. Total on any bundle (copies that tie are
    identical).

    Applies the optional `source.where` predicate, and the optional
    `source.state` selector at the compile's horizon (`state_selected_sql`:
    the records it selects, every row of each).
    When config and sidecar are provided, resolves fk columns via JOIN.

    Args:
        table_decl: The output table declaration.
        source_table_name: The resolved DuckDB records__<kind> table name.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path; composes the reader relation.
        config: The dimensional config (for fk resolution), or None.
        sidecar: The open emit's sidecar; required to compose the reader relation.
        extra_col_exprs: Additional SELECT-list expressions (already qualified
            against "_grain") appended after the declared columns — used to
            inject the internal raw-ns window-key helper for windowed export.
        election: The resolved election (for fk columns), or None to resolve
            the all-default election internally.

    Returns:
        A complete, deterministic SELECT statement.
    """
    assert sidecar is not None, "build_records_sql: sidecar is required"
    return _records_query(
        table_decl, source_table_name, anchor, fork_path, config, sidecar, election
    ).sql(extra_col_exprs)


def _trailing_order_keys(
    columns: "Sequence[ColumnSpec]", identity: "Collection[str]"
) -> list[str]:
    """Every column of `columns` not in `identity`, sidecar order, ascending,
    NULLS FIRST, qualified against "_grain": the keys that make a grain's
    order total, so rows that tie on every sort key are identical."""
    return [
        f'"_grain"."{c.name}" ASC NULLS FIRST'
        for c in columns
        if c.name not in identity
    ]


def _history_point_order_by() -> str:
    """The history-point grain's total ORDER BY list.

    `record_id`, `sim_time`, the value's `history` text
    (`HISTORY_TEXT_COLUMN`) DESC NULLS FIRST (the same-instant tie order: NULL
    first, then texts descending; two unreadable texts, both NULL as the
    type, keep their own order). The history relation's other three columns
    (`fork_path`, `kind`, `property`) are constant within the grain, so rows
    that tie on every sort key are identical in every column.
    `(record_id, sim_time)` is unique within the grain's one property on a
    conformant emit.

    Returns:
        The ORDER BY expression list, qualified against "_grain".
    """
    return ", ".join(
        (
            '"_grain"."record_id"',
            '"_grain"."sim_time"',
            f'"_grain"."{HISTORY_TEXT_COLUMN}" DESC NULLS FIRST',
        )
    )


def _membership_order_by(columns: "Sequence[ColumnSpec]") -> str:
    """Build the membership grain's total ORDER BY list.

    `record_id`, then `join_index` (the contract's identity), then every
    remaining membership column in sidecar order, ascending, NULLS FIRST: copies
    of a repeated `(record_id, join_index)` can differ after a corrupter
    operation, and the trailing columns order them, so rows that tie on every
    sort key are identical (`_trailing_order_keys`).

    Args:
        columns: The membership table's sidecar column list.

    Returns:
        The ORDER BY expression list, qualified against "_grain".
    """
    identity = ("record_id", "join_index")
    keys = [f'"_grain"."{name}"' for name in identity]
    keys.extend(_trailing_order_keys(columns, identity))
    return ", ".join(keys)


def _history_point_query(
    table_decl: "TableDecl",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None",
    sidecar: "Sidecar",
    election: "Election | None",
) -> _GrainQuery:
    """The history_point grain's query parts (`build_history_point_sql`)."""
    source = table_decl.source
    col_exprs, join_clauses = _collect_column_exprs_and_joins(
        table_decl=table_decl,
        anchor=anchor,
        source_grain=source.grain,
        anchor_kind=source.kind,
        config=config,
        sidecar=sidecar,
        source_table_name="history",
        election=election,
    )
    property_name = source.property
    assert property_name is not None, "history_point grain: parse requires 'property'"

    # Compose the reader relation: the format authors no base-table SQL.
    reader_sql = build_history_relation_sql(
        fork_path=fork_path,
        kind=source.kind,
        property_name=property_name,
        value_condition=history_value_condition(source, sidecar, '"value"'),
    )
    value = read_history_value(
        '"value"', history_value_type(sidecar, source.kind, property_name)
    ).expr
    grain_inner = (
        f'SELECT * REPLACE ({value} AS "value"), "value" AS "{HISTORY_TEXT_COLUMN}"'
        f" FROM ({reader_sql})"
    )
    return _GrainQuery(
        col_exprs,
        f'FROM ({grain_inner}) AS "_grain"{_join_sql(join_clauses)}',
        _history_point_order_by(),
    )


def build_history_point_sql(
    table_decl: "TableDecl",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None" = None,
    sidecar: "Sidecar | None" = None,
    extra_col_exprs: "list[str] | None" = None,
    election: "Election | None" = None,
) -> str:
    """Build the SELECT SQL for a history_point grain.

    Composes the reader history relation as a subquery aliased as "_grain",
    its `value` read as the property's declared type (`read_history_value`:
    a text the type cannot hold is NULL) beside the text itself
    (`HISTORY_TEXT_COLUMN`). The format authors no base-table SQL.

    Filters history by kind and property, and by `where: {value}`, over the
    typed value, when set. Rows are ordered by `_history_point_order_by`, total
    on any bundle.
    When config and sidecar are provided, resolves fk columns via JOIN.

    Args:
        table_decl: The output table declaration.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path; composes the reader relation.
        config: The dimensional config (for fk resolution), or None.
        sidecar: The open emit's sidecar (for fk resolution), or None.
        extra_col_exprs: Additional SELECT-list expressions (already qualified
            against "_grain") appended after the declared columns — used to
            inject the internal raw-ns window-key helper for windowed export.
        election: The resolved election (for fk columns), or None to resolve
            the all-default election internally.

    Returns:
        A complete, deterministic SELECT statement.
    """
    assert sidecar is not None, "build_history_point_sql: sidecar is required"
    return _history_point_query(
        table_decl, anchor, fork_path, config, sidecar, election
    ).sql(extra_col_exprs)


def _grain_sql_literal(value: str) -> str:
    """Render a Python string as a single-quoted SQL literal for grain builders.

    Args:
        value: The string value to quote.

    Returns:
        A SQL single-quoted string literal with internal single-quotes escaped.
    """
    return "'" + value.replace("'", "''") + "'"


def _build_history_interval_grain_inner(
    derivation_sql: str,
    text_column: str,
    value_expr: str,
    kind: str,
    property_name: str,
    fork_path: str,
    value_condition: str | None,
) -> str:
    """Build the inner subquery for the history-interval grain (_grain alias).

    Maps versioned-interval derivation columns to the history-grain projectable
    surface (sim_time, lead_sim_time, value, kind, property, fork_path), and
    passes tie_ordinal through for the grain's order and the text behind
    `value` as `HISTORY_TEXT_COLUMN` (never output columns).
    A `value_condition` keeps the intervals whose value it selects, applied
    over the derivation's output: the intervals are formed over the whole
    series first, so a kept interval ends at the series' next change whatever
    that value is (dimensional.md).

    Args:
        derivation_sql: The versioned-intervals derivation SELECT.
        text_column: The derivation's quoted prop__<p> column (its text).
        value_expr: SQL of that column read as the property's declared type
            (`read_history_value`).
        kind: The source kind (projected as a SQL constant).
        property_name: The sole tracked property (projected as a SQL constant).
        fork_path: The sole branch fork_path (projected as a SQL constant).
        value_condition: The source's `where: {value}` as a condition over
            that column read as its type (`history_value_condition`), or None
            to keep every interval.

    Returns:
        A SELECT fragment forming the _grain inner subquery.
    """
    k_lit = _grain_sql_literal(kind)
    p_lit = _grain_sql_literal(property_name)
    fp_lit = _grain_sql_literal(fork_path)
    narrowing = "" if value_condition is None else f" WHERE {value_condition}"

    return (
        f'SELECT "record_id",'
        f' "version_start" AS "sim_time",'
        f' "version_end" AS "lead_sim_time",'
        f' "{TIE_ORDINAL_COLUMN}",'
        f' {value_expr} AS "value",'
        f' {text_column} AS "{HISTORY_TEXT_COLUMN}",'
        f' {k_lit} AS "kind",'
        f' {p_lit} AS "property",'
        f' {fp_lit} AS "fork_path"'
        f' FROM ({derivation_sql}) AS "_vi"'
        f"{narrowing}"
    )


def build_history_interval_sql(
    table_decl: "TableDecl",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None" = None,
    sidecar: "Sidecar | None" = None,
    election: "Election | None" = None,
) -> str:
    """Build the SELECT SQL for a history_interval grain.

    Composes the versioned-intervals derivation as a subquery aliased as "_grain",
    mapping derivation columns to the history-grain projectable surface:
    version_start → sim_time, version_end → lead_sim_time, prop__<p> → value,
    read as the property's declared type (`read_history_value`: a text the
    type cannot hold is NULL), its text kept as `HISTORY_TEXT_COLUMN`.
    The format authors no base-table SQL.

    Row order is (record_id, version_start, tie_ordinal) — the grain's true
    identity: a same-instant tie's zero-length versions precede the version
    that runs on. tie_ordinal is never an output column. The grain is the
    `history` series' own intervals: the derivation is composed with
    `reconcile_at=None`, so no closing interval reaches it. A `where: {value}`
    keeps the intervals whose value it selects AFTER the derivation formed them
    over the whole series, so a kept interval ends at the series' next change
    whatever that value is (dimensional.md).

    When config and sidecar are provided, resolves fk columns via JOIN.

    Args:
        table_decl: The output table declaration.
        anchor: The resolved EffectiveAnchor, or None.
        config: The dimensional config (for fk resolution), or None.
        sidecar: The open emit's sidecar (for fk resolution and derivation); required.
        fork_path: The sole branch fork_path; composes reader relations.
        election: The resolved election (for fk columns), or None to resolve
            the all-default election internally.

    Returns:
        A complete, deterministic SELECT statement using a CTE.

    Raises:
        TableNotFoundError: records__<kind> is absent from the sidecar.
    """
    assert sidecar is not None, "build_history_interval_sql: sidecar is required"
    return _history_interval_query(
        table_decl, anchor, fork_path, config, sidecar, election
    ).sql(None)


def _history_interval_query(
    table_decl: "TableDecl",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None",
    sidecar: "Sidecar",
    election: "Election | None",
) -> _GrainQuery:
    """The history_interval grain's query parts (`build_history_interval_sql`)."""
    source = table_decl.source
    kind = source.kind
    property_name = source.property
    assert property_name is not None, (
        "history_interval grain: parse requires 'property'"
    )

    # Build the versioned-intervals derivation for the single tracked property
    # over the whole kind: `where: {value}` narrows the formed intervals, never
    # the series they are formed from.
    derivation_sql = build_versioned_intervals_sql(
        sidecar=sidecar,
        fork_path=fork_path,
        kind=kind,
        tracked_properties=frozenset({property_name}),
        records_filter={},
        reconcile_at=None,
    )

    text_column = f'"prop__{property_name}"'

    grain_inner = _build_history_interval_grain_inner(
        derivation_sql=derivation_sql,
        text_column=text_column,
        value_expr=read_history_value(
            text_column, history_value_type(sidecar, kind, property_name)
        ).expr,
        kind=kind,
        property_name=property_name,
        fork_path=fork_path,
        value_condition=history_value_condition(source, sidecar, text_column),
    )

    col_exprs, join_clauses = _collect_column_exprs_and_joins(
        table_decl=table_decl,
        anchor=anchor,
        source_grain=source.grain,
        anchor_kind=source.kind,
        config=config,
        sidecar=sidecar,
        source_table_name="history",
        election=election,
    )
    return _GrainQuery(
        col_exprs,
        f'FROM ({grain_inner}) AS "_grain"{_join_sql(join_clauses)}',
        f'"_grain"."record_id", "_grain"."sim_time", "_grain"."{TIE_ORDINAL_COLUMN}"',
    )


#: The journey grain's ORDER BY within one lifecycle's part (dimensional.md):
#: `record_id`, `run`, the raw entered `sim_time`; then `lead_sim_time` ASC
#: NULLS LAST and `state` ASC NULLS FIRST, so a corrupted bundle's
#: same-instant tie reads its zero-length interval before the one that runs
#: on (derivations.md) and rows that tie on every key are identical.
_JOURNEY_ORDER_BY = ", ".join(
    (
        '"_grain"."record_id"',
        '"_grain"."run"',
        '"_grain"."sim_time"',
        '"_grain"."lead_sim_time" ASC NULLS LAST',
        '"_grain"."state" ASC NULLS FIRST',
    )
)


def _journey_queries(
    table_decl: "TableDecl",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None",
    sidecar: "Sidecar",
    election: "Election | None",
) -> tuple[_GrainQuery, ...]:
    """The journey grain's query parts, one per lifecycle in registry order.

    Each is one lifecycle's journey relation narrowed by `where` after its
    intervals are formed (`journey_relation_parts`), aliased "_grain";
    foreign keys anchor on the record (`record_id`, kind `source.kind`), as
    on the history grains. Each part is ordered by `_JOURNEY_ORDER_BY`, so
    the table — the parts concatenated — is ordered by the lifecycle's
    registry position (independent of the config's list order), then
    `record_id`, `run`, `sim_time`, total on any bundle.
    """
    source = table_decl.source
    lifecycles = journey_lifecycles(sidecar, table_decl)
    col_exprs, join_clauses = _collect_column_exprs_and_joins(
        table_decl=table_decl,
        anchor=anchor,
        source_grain=source.grain,
        anchor_kind=source.kind,
        config=config,
        sidecar=sidecar,
        source_table_name="history",
        election=election,
    )
    joins = _join_sql(join_clauses)
    return tuple(
        _GrainQuery(col_exprs, f'FROM ({part}) AS "_grain"{joins}', _JOURNEY_ORDER_BY)
        for part in journey_relation_parts(sidecar, fork_path, table_decl, lifecycles)
    )


def build_membership_sql(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None" = None,
    election: "Election | None" = None,
) -> str:
    """Build the SELECT SQL for a membership grain.

    Locates the source table through `find_membership_table` (owner kind and
    property from the grain source) and composes the reader membership
    relation as a subquery aliased as "_grain". The format authors no
    base-table SQL. Rows are ordered by the contract's identity, `record_id`
    then `join_index`, then every remaining column (`_membership_order_by`),
    so the order is total on any bundle.

    Applies an optional `where` (row-predicates.md): its element / member entries narrow
    the membership rows through the reader relation's predicate; its owner
    entries (creation-constant records columns of the owner kind, gated at
    load) semi-join the rows' owner `record_id` against the selection spine.
    When config is provided, resolves fk columns via JOIN.

    Args:
        table_decl: The output table declaration.
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path; composes the reader relation.
        config: The dimensional config (for fk resolution), or None.
        election: The resolved election (for fk columns), or None to resolve
            the all-default election internally.

    Returns:
        A complete, deterministic SELECT statement.

    Raises:
        ExportError: MembershipEdgeResolvable — the source's owner kind owns
            no collection named by its property.
    """
    return _membership_query(
        table_decl, sidecar, anchor, fork_path, config, election
    ).sql(None)


def _membership_query(
    table_decl: "TableDecl",
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None",
    election: "Election | None",
) -> _GrainQuery:
    """The membership grain's query parts (`build_membership_sql`)."""
    source = table_decl.source
    property_name = source.property
    assert property_name is not None, "membership grain: parse requires 'property'"
    membership = find_membership_table(
        sidecar, source.kind, property_name, table_decl.name
    )

    col_exprs, join_clauses = _collect_column_exprs_and_joins(
        table_decl=table_decl,
        anchor=anchor,
        source_grain=source.grain,
        anchor_kind=source.kind,
        config=config,
        sidecar=sidecar,
        source_table_name=membership.name,
        election=election,
    )
    where_predicate, owner_where = split_membership_where(source.where or {})
    reader_sql = build_membership_relation_sql(
        sidecar=sidecar,
        fork_path=fork_path,
        owner_kind=source.kind,
        property_name=property_name,
        where_predicate=where_predicate,
    )
    if owner_where:
        reader_sql = owner_selected_sql(
            table_decl, sidecar, fork_path, owner_where, reader_sql
        )
    return _GrainQuery(
        col_exprs,
        f'FROM ({reader_sql}) AS "_grain"{_join_sql(join_clauses)}',
        _membership_order_by(membership.columns),
    )


def build_grain_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig | None" = None,
    election: "Election | None" = None,
    *,
    reconcile_at: int | None,
) -> tuple[tuple[str, ...], "Mapping[str, ColumnProvenance]"]:
    """Dispatch a table declaration to the appropriate grain SQL builder.

    Returns the full-export ordered parts (`QuerySpec.parts`: one SELECT,
    or one per lifecycle on the journey grain) and the per-output-column
    provenance map —
    one entry per faithfully carried column (projection, rename, cast-back,
    temporal/value rendering election, `lookup`), keyed by output column
    name. Computed columns (derived measures, elapsed, ordinal, SCD-2
    valid_from / valid_to, re-derived fk identity surfaces) get no entry.
    Uniform across every grain and scd: type2 — source_table_name is already
    the grain's resolved DuckDB source table (`resolve_table`'s
    `source_table_name`), the same identity provenance stamps against. A
    window is never seen here: a windowed export runs this same compile over
    the truncated tape (`engine.build_query_specs`).

    Args:
        table_decl: The output table declaration.
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path; grain builders compose the reader
            relation instead of naming base tables directly.
        config: The dimensional config (for fk resolution), or None.
        election: The resolved election (for fk columns), or None to resolve
            the all-default election internally.
        reconcile_at: The tape's end an scd: type2 table's closing versions
            reconcile at (`build_scd2_sql`), or None for none; every other
            grain ignores it (a `history_interval` fact never reconciles).

    Returns:
        (parts, provenance)
    """
    channels = (
        journey_channel_docs(sidecar, journey_lifecycles(sidecar, table_decl))
        if table_decl.source.grain == "journey"
        else {}
    )
    provenance = build_table_provenance(
        table_decl, source_table_name, table_decl.source.kind, channels
    )
    if table_decl.scd == "type2":
        sql = build_scd2_sql(
            table_decl,
            source_table_name,
            sidecar,
            anchor,
            fork_path,
            reconcile_at=reconcile_at,
        )
    else:
        grain = table_decl.source.grain
        if grain == "records":
            sql = build_records_sql(
                table_decl,
                source_table_name,
                anchor,
                fork_path,
                config,
                sidecar,
                election=election,
            )
        elif grain == "history_point":
            sql = build_history_point_sql(
                table_decl, anchor, fork_path, config, sidecar, election=election
            )
        elif grain == "history_interval":
            sql = build_history_interval_sql(
                table_decl, anchor, fork_path, config, sidecar, election=election
            )
        elif grain == "journey":
            return tuple(
                query.sql(None)
                for query in _journey_queries(
                    table_decl, anchor, fork_path, config, sidecar, election
                )
            ), provenance
        else:
            sql = build_membership_sql(
                table_decl,
                sidecar,
                anchor,
                fork_path,
                config,
                election=election,
            )
    return (sql,), provenance


def build_grain_count_sql(
    table_decl: "TableDecl",
    source_table_name: str,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: "DimensionalConfig",
    election: "Election",
    predicate: str,
) -> tuple[str, ...]:
    """Count a non-type-2 table's output rows on which `predicate` holds,
    one count per part of the table.

    Each part's own FROM and every column's JOIN clause (`build_grain_sql`'s
    query for the grain, without its select list and order), so the counts
    sum to exactly the output rows, an edge's fan-out included, and no count
    plans two parts at once.

    Args:
        table_decl: The output table declaration (`scd` not type2).
        source_table_name: The resolved DuckDB source table name.
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch fork_path.
        config: The dimensional config (for fk resolution).
        election: The resolved election.
        predicate: A boolean SQL over the table's FROM and joins.

    Returns:
        One SELECT returning one BIGINT per part, part order.
    """
    assert table_decl.scd != "type2", "a type-2 table compiles no fk column"
    grain = table_decl.source.grain
    queries: tuple[_GrainQuery, ...]
    if grain == "records":
        queries = (
            _records_query(
                table_decl,
                source_table_name,
                anchor,
                fork_path,
                config,
                sidecar,
                election,
            ),
        )
    elif grain == "history_point":
        queries = (
            _history_point_query(
                table_decl, anchor, fork_path, config, sidecar, election
            ),
        )
    elif grain == "history_interval":
        queries = (
            _history_interval_query(
                table_decl, anchor, fork_path, config, sidecar, election
            ),
        )
    elif grain == "journey":
        queries = _journey_queries(
            table_decl, anchor, fork_path, config, sidecar, election
        )
    else:
        queries = (
            _membership_query(table_decl, sidecar, anchor, fork_path, config, election),
        )
    return tuple(
        f"SELECT COUNT(*) {query.from_sql} WHERE {predicate}" for query in queries
    )
