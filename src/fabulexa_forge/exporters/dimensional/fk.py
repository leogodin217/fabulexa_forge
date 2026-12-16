"""FK labeled-edge pathfind for the dimensional exporter.

Builds JOIN SQL fragments for three edge types:
  - via: reference  — transitive equality joins along prop__<x> columns that
                      carry a `references` annotation in the sidecar. Multi-hop.
  - via: membership — locate the owner kind's membership table by its sidecar
                      entry (`find_membership_table`), refuse a member kind
                      its reference field never declares, join on record_id
                      + the where predicate, project member__<member_field>__id
                      whose kind = dim's source kind.
  - via: value      — history grains over a reference property: the history
                      row's own `value` is the edge's first reference, and any
                      further hop a reference path from the kind it lands on.

Every builder closes over its destination's population for a resolved
target: a record of the destination kind is narrowed to
`fk_destination_population_sql` (a target outside it is NULL) before the
elected surface is projected. A target that is not a record of the destination
kind renders through the shared edge render (`exporters.edge_render`): the
records-row hop's `ref_index__` cell, or the translated order (sprint
decision 15), except that a record of the kind at the emit's own tape's end
(created after a truncation's horizon) outside the population renders NULL, as
the one-shot export renders it. Each builder returns an `FkRender`, whose
`unrenderable` predicate the engine counts for the `reference-unrenderable`
notice.

On a bundle `corrupt` marked, a membership fk `where` key the membership table
lacks makes the `where` match no row, so the fk resolves to NULL, as an
unmatched fk does (`fk_where_absent_columns`; validation reports the key).

`check_fk_slice_only` enforces SliceOnlyColumnRefused over the traversed hop
chain (and, for point-in-time membership FKs, the as_of column) — called from
resolve_table immediately after build_fk_expr.

All functions are module-level for independent testability.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import (
        ColumnDecl,
        DimensionalConfig,
        KeySurface,
        PredicateValue,
        TableDecl,
    )
    from fabulexa_forge.derivations.reference_resolution import ReferenceHop
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

from fabulexa_forge._sql import render_predicate_condition, sql_literal
from fabulexa_forge.derivations.membership_events import JOIN_INDEX_COLUMN
from fabulexa_forge.derivations.properties import (
    sole_declared_kind,
    split_any_kind_history_value,
)
from fabulexa_forge.derivations.reference_resolution import (
    build_membership_edge_sql,
    build_record_ids_sql,
    build_reference_path_sql,
    column_target_kinds,
    get_fork_path_from_sidecar,
    resolve_path_hint,
    resolve_reference_path,
    resolve_value_path,
)
from fabulexa_forge.derivations.row_state_events import ROW_ORDINAL_COLUMN
from fabulexa_forge.derivations.translated_order import least_key_relation_sql
from fabulexa_forge.errors import (
    ExportError,
    FkIntoJourneyTable,
    FkValueNotReference,
)
from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.exporters.dimensional.populations import (
    absent_columns,
    dim_identity_relation_at_end_sql,
    fk_destination_population_sql,
)
from fabulexa_forge.exporters.edge_render import build_edge_render
from fabulexa_forge.exporters.election import surface_type
from fabulexa_forge.exporters.selection_spine import (
    is_membership_row_key,
    matching_no_row_sql,
)
from fabulexa_forge.exporters.slice_only import (
    is_slice_only,
    slice_only_refusal_message,
)
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import PROP_PREFIX, RECORDS_TABLE_PREFIX

# ---------------------------------------------------------------------------
# Reference-path wiring (shared by the reference FK, the point-in-time member
# path and lookup)
# ---------------------------------------------------------------------------


def reference_path_join(
    sidecar: "Sidecar",
    fork_path: str,
    anchor_kind: str,
    hops: "Sequence[ReferenceHop]",
    terminal_projection: str,
    source_grain: str,
    anchor_alias: str,
    deriv_alias: str,
) -> str:
    """LEFT JOIN the reference-path relation onto the grain row.

    On a records grain the relation is one row per anchor records row
    (`per_anchor_row`), joined on `(record_id, row_ordinal)`, so each copy of
    a repeated record reads its own reference cells and adds no row; on any
    other grain it is one row per record_id, joined on `record_id`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        anchor_kind: The grain's record kind.
        hops: The resolved hops; empty for the zero-hop case.
        terminal_projection: 'record_id' (fk) or 'prop__<property>' (lookup).
        source_grain: The grain type; 'records' joins per records row.
        anchor_alias: SQL alias for the grain's base table (e.g. "_grain").
        deriv_alias: A unique alias for the relation; its `resolved` column is
            the caller's value.

    Returns:
        The LEFT JOIN clause.

    Raises:
        ExportError: As `build_reference_path_sql`.
    """
    per_anchor_row = source_grain == "records"
    deriv_sql = build_reference_path_sql(
        sidecar,
        fork_path,
        anchor_kind,
        hops,
        terminal_projection,
        per_anchor_row=per_anchor_row,
    )
    keys = ("record_id", ROW_ORDINAL_COLUMN) if per_anchor_row else ("record_id",)
    on = " AND ".join(f'"{deriv_alias}"."{k}" = "{anchor_alias}"."{k}"' for k in keys)
    return f'LEFT JOIN ({deriv_sql}) AS "{deriv_alias}" ON {on}'


# ---------------------------------------------------------------------------
# FK surface dispatch (shared by every builder)
# ---------------------------------------------------------------------------


def _narrow_to_population(
    record_id_expr: str,
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
    population_alias: str,
) -> "tuple[str, list[str]]":
    """Narrow a resolved record_id to the FK destination's population.

    LEFT JOINs `fk_destination_population_sql` on `record_id_expr`; the
    narrowed expression is the population's `record_id`, NULL for a target
    outside it. The population is distinct, so the join never fans out. An
    unfiltered records destination has no population (the whole kind): the
    expression is returned verbatim and no join is composed.

    Args:
        record_id_expr: A qualified SQL expression producing the resolved
            target's record_id (or NULL when unresolved).
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `get_fork_path_from_sidecar`.
        destination: The fk's destination dim declaration.
        population_alias: A unique alias for the population join.

    Returns:
        (narrowed_record_id_expr, join_clauses) — join_clauses is empty when
        the destination has no population.
    """
    population_sql = fk_destination_population_sql(sidecar, fork_path, destination)
    if population_sql is None:
        return record_id_expr, []
    join = (
        f'LEFT JOIN ({population_sql}) AS "{population_alias}"'
        f' ON "{population_alias}"."record_id" = {record_id_expr}'
    )
    return f'"{population_alias}"."record_id"', [join]


def _dispatch_fk_surface(
    record_id_expr: str,
    sidecar: "Sidecar",
    fork_path: str,
    resolved_surface: "KeySurface",
    target_kind: str,
    ident_alias: str,
) -> "tuple[str, str | None]":
    """Project one FK's resolved surface off a record-id-producing expression.

    The shared private dispatch the doc's four FK builders replace their
    local `target_key == 'presentation_id'` arm with (sprint contracts § 4):
    `record_id` projects `record_id_expr` verbatim, no extra join;
    `record_index` / `presentation_id` LEFT JOINs the target kind's identity
    relation (`dim_identity_relation_at_end_sql`), wrapped one row per
    `record_id` with its least key (`least_key_relation_sql`, so a record
    carrying two keys fans no row), keyed on `record_id_expr` and projects
    the surface column — an unresolved target is NULL through the LEFT JOIN,
    no CASE logic.

    Args:
        record_id_expr: A qualified SQL expression producing the resolved,
            population-narrowed target's record_id (or NULL when
            unresolved/kind-mismatched/outside the population).
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `get_fork_path_from_sidecar`.
        resolved_surface: The FK's one resolved surface.
        target_kind: The dim's source kind.
        ident_alias: A unique alias for the identity-relation join.

    Returns:
        (value_expr, extra_join_clause_or_None) — the value unaliased.
    """
    if resolved_surface == "record_id":
        return record_id_expr, None
    relation_sql = least_key_relation_sql(
        dim_identity_relation_at_end_sql(
            sidecar, fork_path, target_kind, resolved_surface
        ),
        resolved_surface,
    )
    join = (
        f'LEFT JOIN ({relation_sql}) AS "{ident_alias}"'
        f' ON "{ident_alias}"."record_id" = {record_id_expr}'
    )
    return f'"{ident_alias}"."{resolved_surface}"', join


@dataclass(frozen=True)
class FkRender:
    """One FK column's rendering, composed into its table's SELECT.

    Attributes:
        select_expr: The SELECT-list expression, aliased to the column's name.
        joins: The LEFT JOIN clauses the expression needs (outside a scalar
            subquery), in order.
        unrenderable: A boolean SQL predicate over the table's FROM and
            joins, true exactly on rows rendering NULL by step 5 of the
            translated-site order; the literal `FALSE` when the column
            cannot (a `record_id` surface, a cell site under `record_index`,
            a zero-hop reference).
        column_type: The column's type (`surface_type` of its surface).
    """

    select_expr: str
    joins: tuple[str, ...]
    unrenderable: str
    column_type: str


def _resolved_value(
    resolved_expr: str,
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
    resolved_surface: "KeySurface",
    alias_ns: str,
) -> "tuple[str, list[str]]":
    """A resolved target's FK value: closed over the population, then keyed.

    Narrows `resolved_expr` to the destination's population
    (`_narrow_to_population`, NULL outside it) and projects the surface
    (`_dispatch_fk_surface`).

    Args:
        resolved_expr: SQL of the target's record_id (NULL when none).
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.
        resolved_surface: The FK's one resolved surface.
        alias_ns: The FK's alias namespace (`_fk_<column>`).

    Returns:
        (value_expr unaliased, join_clauses).
    """
    narrowed, joins = _narrow_to_population(
        resolved_expr, sidecar, fork_path, destination, f"{alias_ns}_pop"
    )
    value, ident_join = _dispatch_fk_surface(
        narrowed,
        sidecar,
        fork_path,
        resolved_surface,
        destination.source.kind,
        f"{alias_ns}_ident",
    )
    if ident_join is not None:
        joins.append(ident_join)
    return value, joins


def _fk_value(
    resolved_expr: str,
    exists_expr: str,
    index_cell_expr: str | None,
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
    resolved_surface: "KeySurface",
    alias_ns: str,
) -> "tuple[str, list[str], str, str]":
    """One FK's value: today's path for a resolved target, the edge render else.

    When `exists_expr` holds (the target is a record of the destination
    kind), the value is `_resolved_value`'s: the population closure, then
    the surface dispatch. Otherwise it renders through `build_edge_render`
    over the destination kind (sprint decision 15): a cell site when
    `index_cell_expr` is given (a records-row hop's `resolved_index`),
    else the translated order at the tape's end of the relations the query
    binds. A target the query's relations hold no record of but the emit's
    own tape's end does (a record created after a truncation's horizon)
    takes the population closure as the one-shot export evaluates it
    (`_excluded_at_emit_end`): NULL where the one-shot is NULL, so a drip
    window's FK equals the one-shot's. A NULL `resolved_expr` renders NULL
    either way.

    Args:
        resolved_expr: SQL of the target's record_id (NULL when none).
        exists_expr: A boolean SQL: whether the destination kind holds a
            row for `resolved_expr` (NULL only beside a NULL
            `resolved_expr`, read as not).
        index_cell_expr: The records-row hop's `ref_index__` cell, or None
            at a translated site.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.
        resolved_surface: The FK's one resolved surface.
        alias_ns: The FK's alias namespace (`_fk_<column>`).

    Returns:
        (value_expr unaliased, join_clauses, unrenderable predicate,
        column_type).

    Raises:
        SidecarStructureError: As `build_edge_render`.
    """
    target_kind = destination.source.kind
    resolved_value, joins = _resolved_value(
        resolved_expr, sidecar, fork_path, destination, resolved_surface, alias_ns
    )
    column_type = surface_type(sidecar, target_kind, resolved_surface)
    edge = build_edge_render(
        sidecar,
        fork_path,
        (target_kind,),
        {target_kind: resolved_surface},
        resolved_expr,
        None,
        index_cell_expr,
        None,
        column_type,
        f"{alias_ns}_edge",
    )
    joins.extend(edge.joins)
    unrenderable = (
        "FALSE"
        if edge.unrenderable == "FALSE"
        else f"(NOT {exists_expr} AND {edge.unrenderable})"
    )
    excluded, excluded_joins = _excluded_at_emit_end(
        resolved_expr, sidecar, fork_path, destination, alias_ns
    )
    joins.extend(excluded_joins)
    closure = "" if excluded is None else f" WHEN {excluded} THEN NULL"
    value = (
        f"CASE WHEN {exists_expr} THEN {resolved_value}{closure} ELSE {edge.expr} END"
    )
    return value, joins, unrenderable, column_type


def _at_emit_end_sql(sidecar: "Sidecar", sql: str) -> str:
    """`sql` read at the emit's own tape's end, beneath any truncation shadow.

    Rebinds every base table the sidecar declares to its schema-qualified
    physical table (`main."<table>"`, sprint decision 8) in a WITH of its
    own, which binds closer than a shadow wrapping the enclosing query. With
    no shadow it reads what `sql` reads.

    Args:
        sidecar: The open emit's sidecar.
        sql: A SELECT reading base tables by unqualified name.

    Returns:
        The wrapped SELECT.
    """
    physical = {
        table.name: f'SELECT * FROM main."{table.name}"' for table in sidecar.tables()
    }
    return shadow_base_relations(sql, physical)


def _excluded_at_emit_end(
    resolved_expr: str,
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
    alias_ns: str,
) -> "tuple[str | None, list[str]]":
    """Whether a target is a record the one-shot's population closure excludes.

    The destination's population (`fk_destination_population_sql`) and its
    kind's record_ids, both read at the emit's own tape's end
    (`_at_emit_end_sql`): the condition holds on a record of the kind there
    that the population does not hold, which the one-shot export renders
    NULL. Steps 3-5 of the edge render (no record at all) never meet it.

    Args:
        resolved_expr: SQL of the target's record_id (NULL when none).
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.
        alias_ns: The FK's alias namespace (`_fk_<column>`).

    Returns:
        (the condition, its LEFT JOINs); (None, []) for an unfiltered
        records destination, whose population is the whole kind.
    """
    population_sql = fk_destination_population_sql(sidecar, fork_path, destination)
    if population_sql is None:
        return None, []
    relations = (
        ("end_record", build_record_ids_sql(fork_path, destination.source.kind)),
        ("end_pop", population_sql),
    )
    joins: list[str] = []
    matched: list[str] = []
    for suffix, relation_sql in relations:
        alias = f"{alias_ns}_{suffix}"
        joins.append(
            f"LEFT JOIN ({_at_emit_end_sql(sidecar, relation_sql)}) AS"
            f' "{alias}" ON "{alias}"."record_id" = {resolved_expr}'
        )
        matched.append(f'"{alias}"."record_id"')
    record, member = matched
    return f"({record} IS NOT NULL AND {member} IS NULL)", joins


def _exists_join(
    resolved_expr: str, fork_path: str, target_kind: str, alias_ns: str
) -> "tuple[str, str]":
    """Whether a resolved id is a record of the destination kind, as a join.

    Args:
        resolved_expr: SQL of the target's record_id.
        fork_path: The sole branch.
        target_kind: The destination kind.
        alias_ns: The FK's alias namespace.

    Returns:
        (the LEFT JOIN of the kind's record_ids on `resolved_expr`, the
        never-NULL boolean SQL that the join matched).
    """
    alias = f"{alias_ns}_exists"
    join = (
        f"LEFT JOIN ({build_record_ids_sql(fork_path, target_kind)}) AS"
        f' "{alias}" ON "{alias}"."record_id" = {resolved_expr}'
    )
    return join, f'("{alias}"."record_id" IS NOT NULL)'


# ---------------------------------------------------------------------------
# FK target validation
# ---------------------------------------------------------------------------


def declared_dim(config: "DimensionalConfig", name: str) -> "TableDecl | None":
    """The declared role='dim' table named `name`, or None.

    Args:
        config: The dimensional config (its declared tables).
        name: An fk's `to`.

    Returns:
        The first declared dim of that name, or None when none is declared.
    """
    return next((t for t in config.tables if t.name == name and t.role == "dim"), None)


def check_fk_target_is_dim(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
) -> "TableDecl":
    """Enforce FkTargetIsDim: fk.to names a declared role='dim' table, and
    not a journey-grain one (FkIntoJourneyTable).

    Args:
        col_decl: The column declaration with fk set.
        table_decl: The output table declaration (for error messages).
        config: The dimensional config (to search declared tables).

    Returns:
        The target TableDecl.

    Raises:
        ExportError: fk.to does not name a declared dimension.
        FkIntoJourneyTable: fk.to names a `grain: journey` dimension.
    """
    assert col_decl.fk is not None
    to_name = col_decl.fk.to
    target = declared_dim(config, to_name)
    if target is not None and target.source.grain == "journey":
        raise FkIntoJourneyTable(
            f"FK target '{to_name}' on '{table_decl.name}.{col_decl.name}' is a"
            " journey-grain table: its rows are lifecycle intervals, not records,"
            " and an fk names a record; point the fk at a records-grain"
            f" dimension of kind '{target.source.kind}'"
        )
    if target is not None:
        return target
    raise ExportError(
        f"FK target '{to_name}' on '{table_decl.name}.{col_decl.name}'"
        " is not a declared dimension"
    )


# ---------------------------------------------------------------------------
# Reference FK SQL builder
# ---------------------------------------------------------------------------


def build_reference_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    anchor_alias: str,
    destination: "TableDecl",
    sidecar: "Sidecar",
    source_grain: str,
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of a via:reference FK column.

    Composes the reference-path derivation: resolves the hop chain and LEFT
    JOINs the relation resolving to record_id (`reference_path_join`: per
    records row on a records grain, per record_id elsewhere). Fan-out-free:
    the relation is one row per grain anchor row. A target that is a record
    of the destination kind (`resolved_exists`) is narrowed to the
    destination's population (`_narrow_to_population`), then projected
    through `_dispatch_fk_surface` — verbatim under `record_id`, or LEFT
    JOINed against the target kind's identity relation under `record_index`
    / `presentation_id`; any other renders the cell site of its records-row
    hop (`resolved_index`) through the shared edge render (`_fk_value`). A
    zero-hop path names the anchor's own record and takes the first path
    alone.

    For any non-records grain (history_point, history_interval, membership) the
    reference chain starts from records__<anchor_kind> read one row per
    record_id; only a records grain carries the anchor's own records row. Rows
    whose record_id has no matching records row emit NULL — the documented
    non-records-grain FK limitation. Every emitted JOIN alias is namespaced by
    the output column name, so multiple FK columns on one table never collide.

    Args:
        col_decl: The FK column declaration (fk.via == 'reference').
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind.
        anchor_alias: SQL alias for the grain's base table (e.g. "_grain").
        destination: The fk's destination dim declaration; its source kind is
            where the FK lands, its grain the population it closes over.
        sidecar: The open emit's sidecar.
        source_grain: The grain type ('records', 'history_point',
            'history_interval', 'membership'); only 'records' skips the
            preamble records JOIN.
        resolved_surface: The FK's one resolved surface (inherited or the
            explicit `target_key`).

    Returns:
        The FkRender — insert its joins before the ORDER BY, use its
        select_expr in the SELECT list.

    Raises:
        ExportError: ReferencePathResolvable (`resolve_reference_path`).
        SidecarStructureError: As `build_edge_render`.
    """
    assert col_decl.fk is not None
    target_kind = destination.source.kind

    hops = resolve_reference_path(
        anchor_kind,
        target_kind,
        col_decl.fk.path,
        sidecar,
        f"{table_decl.name}.{col_decl.name}",
    )

    alias_ns = f"_fk_{col_decl.name}"
    fork_path = get_fork_path_from_sidecar(sidecar)

    deriv_alias = f"{alias_ns}_rp"
    path_join = reference_path_join(
        sidecar,
        fork_path,
        anchor_kind,
        hops,
        "record_id",
        source_grain,
        anchor_alias,
        deriv_alias,
    )

    resolved = f'"{deriv_alias}"."resolved"'
    if not hops:
        value, join_clauses = _resolved_value(
            resolved, sidecar, fork_path, destination, resolved_surface, alias_ns
        )
        return FkRender(
            select_expr=f'{value} AS "{col_decl.name}"',
            joins=(path_join, *join_clauses),
            unrenderable="FALSE",
            column_type=surface_type(sidecar, target_kind, resolved_surface),
        )
    return _records_cell_fk_render(
        deriv_alias,
        path_join,
        col_decl.name,
        sidecar,
        fork_path,
        destination,
        resolved_surface,
    )


def _records_cell_fk_render(
    path_alias: str,
    path_join: str,
    column_name: str,
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
    resolved_surface: "KeySurface",
) -> FkRender:
    """The FK render of a reference path's last records cell, a cell site.

    Takes `_fk_value` over the joined reference-path relation's `resolved`,
    `resolved_exists` and `resolved_index`.

    Args:
        path_alias: The alias `path_join` gives the relation
            (`build_reference_path_sql`, `record_id` terminal, at least one
            hop).
        path_join: The relation's LEFT JOIN.
        column_name: The FK column's output name.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender.

    Raises:
        SidecarStructureError: As `build_edge_render`.
    """
    value, joins, unrenderable, column_type = _fk_value(
        f'"{path_alias}"."resolved"',
        f'"{path_alias}"."resolved_exists"',
        f'"{path_alias}"."resolved_index"',
        sidecar,
        fork_path,
        destination,
        resolved_surface,
        f"_fk_{column_name}",
    )
    return FkRender(
        select_expr=f'{value} AS "{column_name}"',
        joins=(path_join, *joins),
        unrenderable=unrenderable,
        column_type=column_type,
    )


# ---------------------------------------------------------------------------
# History-value FK SQL builder
# ---------------------------------------------------------------------------

#: The grains whose rows carry a history `value`.
_HISTORY_VALUE_GRAINS: tuple[str, ...] = ("history_point", "history_interval")


def value_fk_hops(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    target_kind: str,
    sidecar: "Sidecar",
) -> "tuple[ReferenceHop, ...]":
    """The hop chain of a `via: value` fk (`resolve_value_path`).

    Shared by the builder, the slice-only check and the window reading.

    Args:
        col_decl: The FK column declaration (fk.via == 'value').
        table_decl: The output table declaration.
        target_kind: The destination dim's source kind.
        sidecar: The open emit's sidecar.

    Returns:
        The hops: the first read from the history value, the rest from
        records cells.

    Raises:
        FkValueNotReference: The grain is not a history grain, or its
            property is not a reference of the kind.
        ExportError: ReferencePathResolvable.
    """
    assert col_decl.fk is not None
    source = table_decl.source
    context_label = f"{table_decl.name}.{col_decl.name}"
    if source.grain not in _HISTORY_VALUE_GRAINS:
        raise FkValueNotReference(
            f"fk '{context_label}': via: value reads a history row's value, and"
            f" grain '{source.grain}' has none; only"
            f" {' and '.join(_HISTORY_VALUE_GRAINS)} carry one"
        )
    assert source.property is not None, "a history grain carries its property"
    targets = column_target_kinds(
        sidecar,
        f"{RECORDS_TABLE_PREFIX}{source.kind}",
        f"{PROP_PREFIX}{source.property}",
    )
    if targets is None:
        raise FkValueNotReference(
            f"fk '{context_label}': via: value needs a reference property, and"
            f" '{source.property}' of kind '{source.kind}' is not a reference"
        )
    return resolve_value_path(
        source.kind,
        source.property,
        target_kind,
        col_decl.fk.path,
        sidecar,
        context_label,
    )


def _history_value_id_expr(hop: "ReferenceHop") -> str:
    """The id a history grain row's `value` names along `hop`: the value itself
    for a fixed reference; for an any-kind one the id part, NULL on a row
    naming another kind than the hop's or none."""
    value = '"_grain"."value"'
    if hop.kind_column is None:
        return value
    kind_expr, id_expr = split_any_kind_history_value(
        value, sole_declared_kind(hop.column)
    )
    return f"CASE WHEN {kind_expr} = {sql_literal(hop.target_kind)} THEN {id_expr} END"


def build_value_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    destination: "TableDecl",
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of a `via: value` FK: the history row's `value` is
    the edge's first reference.

    A fixed reference's value is the target's id. An any-kind value
    `<kind>:<id>` is split by `split_any_kind_history_value` and gives its id
    only on rows naming the first hop's kind (a value without a colon names
    the column's sole declared kind), NULL on the others. With no
    further hop the value is the edge's reference, a translated site (no
    index cell); with further hops the reference-path relation from the
    landing kind, one row per record_id, is joined on the value's id, and the
    last hop's records cell is the site, as for `via: reference`. Closure,
    surface and unresolved references are `_fk_value`'s, every FK form's.
    Never multiplies a grain row.

    Args:
        col_decl: The FK column declaration (fk.via == 'value').
        table_decl: The output table declaration; its source gives the kind
            and property.
        destination: The fk's destination dim declaration.
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender.

    Raises:
        FkValueNotReference: As `value_fk_hops`.
        ExportError: ReferencePathResolvable (`resolve_value_path`).
        SidecarStructureError: As `build_edge_render`.
    """
    first, *further = value_fk_hops(
        col_decl, table_decl, destination.source.kind, sidecar
    )
    fork_path = get_fork_path_from_sidecar(sidecar)
    value_id = _history_value_id_expr(first)
    if not further:
        return _translated_fk_render(
            value_id,
            [],
            col_decl.name,
            sidecar,
            fork_path,
            destination,
            resolved_surface,
        )
    path_sql = build_reference_path_sql(
        sidecar,
        fork_path,
        first.target_kind,
        further,
        "record_id",
        per_anchor_row=False,
    )
    path_alias = f"_fk_{col_decl.name}_rp"
    return _records_cell_fk_render(
        path_alias,
        f'LEFT JOIN ({path_sql}) AS "{path_alias}"'
        f' ON "{path_alias}"."record_id" = {value_id}',
        col_decl.name,
        sidecar,
        fork_path,
        destination,
        resolved_surface,
    )


# ---------------------------------------------------------------------------
# Membership FK SQL builder
# ---------------------------------------------------------------------------


def find_membership_table(
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str | None,
    context_label: str,
) -> "TableSpec":
    """The membership table an edge or grain over `owner_kind` reads.

    Selected through the reader's locator (`Sidecar.membership_table` /
    `membership_tables`: entry fields, never table-name matching). The
    membership grain's source and every membership FK form call it; the
    owner kind is the edge form's (the anchor kind for `via:
    membership` on a records, history or membership grain; the destination
    kind for the point-in-time `as_of` form).

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The owning kind.
        property_name: The collection property, or None to take the kind's sole
            collection.
        context_label: `table.column` (or `table` for a grain), for messages.

    Returns:
        The membership table's entry.

    Raises:
        ExportError: MembershipEdgeResolvable — no entry for the pair; or
            `property_name` is None and the kind owns no collection or several
            (the message lists them).
    """
    if property_name is not None:
        try:
            return sidecar.membership_table(owner_kind, property_name)
        except TableNotFoundError as exc:
            raise ExportError(
                f"membership '{context_label}' is unresolvable: kind '{owner_kind}'"
                f" owns no collection '{property_name}' in emit"
            ) from exc
    owned = sidecar.membership_tables(owner_kind)
    if not owned:
        raise ExportError(
            f"membership '{context_label}' is unresolvable: kind '{owner_kind}'"
            " owns no collection in emit"
        )
    if len(owned) > 1:
        raise ExportError(
            f"membership '{context_label}' is unresolvable: kind '{owner_kind}'"
            f" owns several collections {[t.property for t in owned]};"
            " supply 'property' to disambiguate"
        )
    return owned[0]


def check_member_kind_declared(
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    context_label: str,
) -> None:
    """Refuse a membership edge whose member kind can never be a member.

    Called by every membership FK form after the member field resolves,
    before any SQL is built; reads only the sidecar entry.

    Args:
        membership: The edge's membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The kind the edge needs as member: the fk destination
            dim's source kind, or for the point-in-time form the terminal kind
            of `member_path` (the anchor kind when it is empty).
        context_label: `table.column`, for error messages.

    Raises:
        ExportError: MembershipEdgeResolvable — `member_kind` is not in the
            `references_kinds` of `member__<f>__kind`.
    """
    kind_col = f"member__{member_field}__kind"
    declared = next(
        c.references_kinds for c in membership.columns if c.name == kind_col
    )
    assert declared is not None
    if member_kind not in declared:
        raise ExportError(
            f"membership FK '{context_label}' is unresolvable: kind"
            f" '{member_kind}' is not a declared member kind of"
            f" '{membership.name}.{kind_col}' ({', '.join(declared)})"
        )


def reference_fields(membership: "TableSpec") -> list[str]:
    """The reference fields of a membership table, in column order.

    A field `<f>` is a `member__<f>__kind` column carrying `references_kinds`
    whose `member__<f>__id` sibling is present.

    Args:
        membership: The membership table entry.

    Returns:
        The field names `<f>`.
    """
    names = {c.name for c in membership.columns}
    fields: list[str] = []
    for col in membership.columns:
        if col.references_kinds is None:
            continue
        if not (col.name.startswith("member__") and col.name.endswith("__kind")):
            continue
        field = col.name[len("member__") : -len("__kind")]
        if f"member__{field}__id" in names:
            fields.append(field)
    return fields


def _find_member_field(
    membership: "TableSpec",
    member_field_hint: str | None,
    context_label: str,
) -> str:
    """Resolve the member_field (the reference field) on the membership table.

    When member_field_hint is given, verify it is a reference field; otherwise
    take the table's sole reference field (`reference_fields`).

    Args:
        membership: The located membership table entry.
        member_field_hint: The FK's member_field, or None when to be inferred.
        context_label: `table.column`, for error messages.

    Returns:
        The member field name (the <f> in member__<f>__id).

    Raises:
        ExportError: MembershipEdgeResolvable — field absent or ambiguous.
    """
    ref_fields = reference_fields(membership)

    if member_field_hint is not None:
        if member_field_hint not in ref_fields:
            raise ExportError(
                f"membership FK '{context_label}' is unresolvable:"
                f" member_field '{member_field_hint}' not found on"
                f" '{membership.name}'"
            )
        return member_field_hint

    if not ref_fields:
        raise ExportError(
            f"membership FK '{context_label}' is unresolvable:"
            f" no reference field found on '{membership.name}'"
        )
    if len(ref_fields) > 1:
        raise ExportError(
            f"membership FK '{context_label}' is unresolvable:"
            f" multiple reference fields {ref_fields} on '{membership.name}';"
            " supply 'member_field' to disambiguate"
        )
    return ref_fields[0]


def fk_where_absent_columns(
    where: "Mapping[str, PredicateValue]", membership: "TableSpec"
) -> list[str]:
    """The fk `where` keys that name an element / member column
    (`is_membership_row_key`: `elem__<f>`, `member__<f>__kind`,
    `member__<f>__id`) the membership table lacks.

    Reads the sidecar entry only, never the marker. A key outside those
    namespaces is not a column site (MembershipEdgeResolvable refuses it on
    every bundle), so it is never absent here.

    Args:
        where: The FK's where dict (col_name -> value).
        membership: The located membership table entry.

    Returns:
        The absent element / member keys, in `where` order.
    """
    return [
        name
        for name in absent_columns(where, membership.columns)
        if is_membership_row_key(name)
    ]


def fk_where_membership(
    col_decl: "ColumnDecl",
    anchor_kind: str,
    destination: "TableDecl",
    sidecar: "Sidecar",
) -> "TableSpec | None":
    """The membership table a via:membership fk's `where` is matched against.

    The point-in-time form's owner is the destination's kind; every other
    form's is the anchor kind (as the builders locate it). Never raises: an
    edge that does not resolve returns None, and the builder refuses it under
    MembershipEdgeResolvable in its own turn.

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        anchor_kind: The anchor grain's record kind.
        destination: The fk's destination dim declaration.
        sidecar: The open emit's sidecar.

    Returns:
        The membership table entry, or None when the edge does not resolve.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    owner_kind = destination.source.kind if fk.as_of is not None else anchor_kind
    try:
        return find_membership_table(sidecar, owner_kind, fk.property, "")
    except ExportError:
        return None


def _resolve_where_columns(
    where: "Mapping[str, PredicateValue]",
    membership: "TableSpec",
    context_label: str,
    sidecar: "Sidecar",
) -> "tuple[dict[str, PredicateValue], bool]":
    """Verify the where predicate's columns; resolve its absent ones.

    Every key must be an element or member column on the table
    (`is_membership_row_key`: `elem__<f>`, `member__<f>__kind`,
    `member__<f>__id`, row-predicates.md). On a marked bundle such a key the table
    lacks (`fk_where_absent_columns`) is dropped and the predicate matches no
    row; the marker is read only for such a key.

    Args:
        where: The FK's where dict (col_name -> value).
        membership: The located membership table entry.
        context_label: `table.column`, for error messages.
        sidecar: The open emit's sidecar (its marker).

    Returns:
        (the predicate to render, whether it matches no row).

    Raises:
        ExportError: MembershipEdgeResolvable — a where column is not an
            element or member column (on an unmarked bundle, an absent one
            included).
        SidecarStructureError: A key is absent and the bundle's
            forge_corruption member is malformed (propagated).
    """
    absent = fk_where_absent_columns(where, membership)
    col_names = {c.name for c in membership.columns}
    for where_col in where:
        if where_col in absent and sidecar.forge_corruption:
            continue
        if where_col not in col_names or not is_membership_row_key(where_col):
            raise ExportError(
                f"membership FK '{context_label}' is unresolvable:"
                f" where column '{where_col}' is not an elem__ column or a"
                f" member__<f>__kind / __id column on '{membership.name}'"
            )
    return {k: v for k, v in where.items() if k not in absent}, bool(absent)


def _resolve_membership_edge(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    owner_kind: str,
    member_kind: str,
    sidecar: "Sidecar",
) -> "tuple[TableSpec, str]":
    """Locate a membership FK's table and field, and check its member kind.

    The shared front half of every membership FK form: `find_membership_table`
    under the form's owner kind, the member field, then
    `check_member_kind_declared` — before any SQL is built.

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        table_decl: The output table declaration (for error messages).
        owner_kind: The form's owner kind.
        member_kind: The kind the edge needs as member.
        sidecar: The open emit's sidecar.

    Returns:
        (membership table entry, member field).

    Raises:
        ExportError: MembershipEdgeResolvable.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    context_label = f"{table_decl.name}.{col_decl.name}"
    membership = find_membership_table(sidecar, owner_kind, fk.property, context_label)
    member_field = _find_member_field(membership, fk.member_field, context_label)
    check_member_kind_declared(membership, member_field, member_kind, context_label)
    return membership, member_field


def build_membership_fk_expr_on_records(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    destination: "TableDecl",
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of a via:membership FK (records/history grain).

    Composes the membership-edge derivation: resolves membership table and
    member_field, calls build_membership_edge_sql to produce a subquery
    resolving to the member's record_id, and LEFT JOINs it on record_id. A
    member that is a record of the destination kind is narrowed to the
    destination's population, then projected through `_dispatch_fk_surface`;
    any other takes the translated order (`_translated_fk_render`).

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind.
        destination: The fk's destination dim declaration (the member kind is
            its source kind).
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender.

    Raises:
        ExportError: MembershipEdgeResolvable.
        SidecarStructureError: As `build_edge_render`.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    where = fk.where or {}
    target_kind = destination.source.kind

    membership, member_field = _resolve_membership_edge(
        col_decl, table_decl, anchor_kind, target_kind, sidecar
    )
    where_predicate, matches_no_row = _resolve_where_columns(
        where, membership, f"{table_decl.name}.{col_decl.name}", sidecar
    )

    fork_path = get_fork_path_from_sidecar(sidecar)

    deriv_sql = build_membership_edge_sql(
        fork_path=fork_path,
        membership=membership,
        member_field=member_field,
        member_kind=target_kind,
        where_predicate=where_predicate,
    )
    if matches_no_row:
        deriv_sql = matching_no_row_sql(deriv_sql)
    mem_alias = _membership_edge_alias(col_decl.name)
    edge_join = (
        f'LEFT JOIN ({deriv_sql}) AS "{mem_alias}"'
        f' ON "{mem_alias}"."record_id" = "_grain"."record_id"'
    )
    return _translated_fk_render(
        f'"{mem_alias}"."resolved"',
        [edge_join],
        col_decl.name,
        sidecar,
        fork_path,
        destination,
        resolved_surface,
    )


def _translated_fk_render(
    resolved_expr: str,
    leading_joins: list[str],
    column_name: str,
    sidecar: "Sidecar",
    fork_path: str,
    destination: "TableDecl",
    resolved_surface: "KeySurface",
) -> FkRender:
    """The FK render of a membership edge's member id or a history value's id,
    a translated site.

    Tests the id against the destination kind's records
    (`_exists_join`), then takes `_fk_value` with no index cell.

    Args:
        resolved_expr: SQL of the target's record_id (NULL when none).
        leading_joins: The joins that produce `resolved_expr`.
        column_name: The FK column's output name.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        destination: The fk's destination dim declaration.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender.

    Raises:
        SidecarStructureError: As `build_edge_render`.
    """
    alias_ns = f"_fk_{column_name}"
    exists_join, exists_expr = _exists_join(
        resolved_expr, fork_path, destination.source.kind, alias_ns
    )
    value, joins, unrenderable, column_type = _fk_value(
        resolved_expr,
        exists_expr,
        None,
        sidecar,
        fork_path,
        destination,
        resolved_surface,
        alias_ns,
    )
    return FkRender(
        select_expr=f'{value} AS "{column_name}"',
        joins=(*leading_joins, exists_join, *joins),
        unrenderable=unrenderable,
        column_type=column_type,
    )


def _membership_edge_alias(column_name: str) -> str:
    """The membership-edge join alias of the via:membership FK `column_name`."""
    return f"_fk_{column_name}_mem"


def membership_edge_order_keys(table_decl: "TableDecl") -> list[str]:
    """The fan-out order keys of a records grain: each edge's `join_index`.

    A via:membership FK without `as_of` on a records grain LEFT JOINs the
    membership edge (`build_membership_fk_expr_on_records`), one row per
    `(owner, member)` carrying the member's first `join_index`, so an owner
    holding several members fans the grain row out. Ordering by each edge's
    `join_index`, in column order, reads the fan-out in first-join order
    and makes the grain order total: within one `(record_id, row_ordinal)`
    every combination of edge rows is distinct on these keys.

    Args:
        table_decl: The records-grain output table declaration.

    Returns:
        The qualified `join_index` of every fanning edge, in column order;
        empty when no column fans out.
    """
    return [
        f'"{_membership_edge_alias(c.name)}"."{JOIN_INDEX_COLUMN}"'
        for c in table_decl.columns
        if c.fk is not None and c.fk.via == "membership" and c.fk.as_of is None
    ]


def build_membership_fk_expr_on_membership(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    destination: "TableDecl",
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of a via:membership FK when the grain IS a membership grain.

    The binding is already the grain — member__<member_field>__id, filtered
    by the destination's kind (a row whose member kind mismatches resolves to
    NULL), is the resolved record_id; a member that is a record of the
    destination kind is narrowed to the destination's population, then
    projected through `_dispatch_fk_surface`, and any other takes the
    translated order (`_translated_fk_render`).

    `fk.where` never reaches this builder: there is no separate membership
    relation left to narrow here, so `TableDecl.membership_grain_fk_where_refused`
    rejects the combination at parse time (row narrowing on this grain is
    `source.where`'s job).

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind (the membership owner kind).
        destination: The fk's destination dim declaration (the member kind is
            its source kind).
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender.

    Raises:
        ExportError: MembershipEdgeResolvable.
        SidecarStructureError: As `build_edge_render`.
    """
    target_kind = destination.source.kind
    _membership, member_field = _resolve_membership_edge(
        col_decl, table_decl, anchor_kind, target_kind, sidecar
    )

    id_col = f"member__{member_field}__id"
    kind_col = f"member__{member_field}__kind"
    record_id_expr = (
        f'CASE WHEN "_grain"."{kind_col}" = \'{target_kind}\''
        f' THEN "_grain"."{id_col}" ELSE NULL END'
    )
    return _translated_fk_render(
        record_id_expr,
        [],
        col_decl.name,
        sidecar,
        get_fork_path_from_sidecar(sidecar),
        destination,
        resolved_surface,
    )


# ---------------------------------------------------------------------------
# Point-in-time membership FK SQL builder
# ---------------------------------------------------------------------------


def build_point_in_time_membership_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_grain: str,
    anchor_kind: str,
    destination: "TableDecl",
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of a point-in-time via:membership FK.

    The grain is neither the owner nor the member.  `fk.as_of` names the
    grain column carrying firing time T; `fk.member_path` is the ordered
    reference chain from the grain kind to the MEMBER identity.

    The OWNER is the destination dim's source kind: the membership table is
    located under it, and the terminal kind of `member_path` (the anchor kind
    when it is empty) must be a declared member kind.

    The correlated pick is DETERMINISTIC (ORDER BY joined_sim_time DESC,
    record_id ASC LIMIT 1) — guarantees ≤1 owner per grain row, no fan-out.
    Pick, then admit: the picked owner (not the candidates), when it is a
    record of the destination kind, is narrowed to the destination's
    population, then projected through `_dispatch_fk_surface`; any other
    owner takes the translated order (`_fk_value`) — all inside one scalar
    subquery over the pick. The order's step 1 reads the relations the
    query binds at their end rather than at the row's `as_of`: an owner
    absent there is absent at every earlier horizon, so the two agree.

    Args:
        col_decl: The FK column declaration (fk.via=='membership', fk.as_of set).
        table_decl: The output table declaration (for error messages).
        source_grain: The grain type; the member path joins per records row on
            a records grain (`reference_path_join`).
        anchor_kind: The anchor grain's record kind.
        destination: The fk's destination dim declaration (its source kind is
            the OWNER kind in the membership).
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        The FkRender: its joins are the member-path LEFT JOINs, its
        select_expr the deterministic correlated subquery, and its
        unrenderable predicate a correlated subquery over the same pick.

    Raises:
        ExportError: Any structural assumption fails (missing column, table,
            member_path unresolvable, etc.).
        SidecarStructureError: As `build_edge_render`.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    assert fk.as_of is not None
    assert fk.member_path is not None

    as_of = fk.as_of
    target_kind = destination.source.kind
    context_label = f"{table_decl.name}.{col_decl.name}"

    # --- Validate as_of column exists on the grain surface ---
    grain_table = f"records__{anchor_kind}"
    try:
        grain_cols = sidecar.columns(grain_table)
    except Exception:
        raise ExportError(
            f"point-in-time FK '{context_label}':"
            f" kind '{anchor_kind}' has no records table"
        )
    grain_col_names = {c.name for c in grain_cols}
    if as_of not in grain_col_names:
        raise ExportError(
            f"point-in-time FK '{context_label}':"
            f" as_of column '{as_of}' not found on '{grain_table}'"
        )

    # --- Resolve member_path to the member identity expr P ---
    # The hint alone fixes the terminal (MEMBER) kind: the last hop's target,
    # the anchor kind when the path is empty.
    hops = resolve_path_hint(fk.member_path, anchor_kind, None, sidecar, context_label)
    member_kind = hops[-1].target_kind if hops else anchor_kind
    fork_path = get_fork_path_from_sidecar(sidecar)
    member_alias = f"_fk_{col_decl.name}_mp"
    join_clauses = [
        reference_path_join(
            sidecar,
            fork_path,
            anchor_kind,
            hops,
            "record_id",
            source_grain,
            "_grain",
            member_alias,
        )
    ]
    member_id_expr = f'"{member_alias}"."resolved"'

    # --- Resolve membership table (owner = target_kind) and member_field ---
    membership, member_field = _resolve_membership_edge(
        col_decl, table_decl, target_kind, member_kind, sidecar
    )
    mem_table_name = membership.name

    mf_id_col = f"member__{member_field}__id"
    mf_kind_col = f"member__{member_field}__kind"

    # --- Render where predicate against the membership table's columns ---
    # Consistent with the on_records / membership-grain paths: a `where` narrows
    # the membership interval by element / member column values. Silently
    # dropping it would let a misconfigured FK resolve unfiltered (Principle #7).
    where = fk.where or {}
    extra_where = ""
    if where:
        where_predicate, matches_no_row = _resolve_where_columns(
            where, membership, context_label, sidecar
        )
        mem_col_types = {c.name: c.type for c in membership.columns}
        for where_col, value in where_predicate.items():
            condition = render_predicate_condition(
                where_col, value, mem_col_types[where_col], "h"
            )
            extra_where += f"   AND {condition}\n"
        if matches_no_row:
            extra_where += "   AND FALSE\n"

    # INT64 max sentinel for open-interval containment
    _INT64_MAX = 9223372036854775807

    pick = (
        f'SELECT h."record_id" FROM "{mem_table_name}" h\n'
        f' WHERE h."{mf_id_col}" = {member_id_expr}\n'
        f"   AND h.\"{mf_kind_col}\" = '{member_kind}'\n"
        f"{extra_where}"
        f'   AND h."joined_sim_time" <= "_grain"."{as_of}"\n'
        f'   AND "_grain"."{as_of}" < COALESCE(h."left_sim_time", {_INT64_MAX})\n'
        f' ORDER BY h."joined_sim_time" DESC, h."record_id" ASC LIMIT 1'
    )
    pick_alias = f"_fk_{col_decl.name}_pick"
    owner = f'"{pick_alias}"."record_id"'
    alias_ns = f"_fk_{col_decl.name}"
    exists_join, exists_expr = _exists_join(owner, fork_path, target_kind, alias_ns)
    value, value_joins, unrenderable, column_type = _fk_value(
        owner,
        exists_expr,
        None,
        sidecar,
        fork_path,
        destination,
        resolved_surface,
        alias_ns,
    )
    from_pick = f'FROM ({pick}) AS "{pick_alias}"' + "".join(
        f" {j}" for j in (exists_join, *value_joins)
    )
    return FkRender(
        select_expr=f'(SELECT {value} {from_pick}) AS "{col_decl.name}"',
        joins=tuple(join_clauses),
        unrenderable=(
            "FALSE"
            if unrenderable == "FALSE"
            else f"COALESCE((SELECT {unrenderable} {from_pick}), FALSE)"
        ),
        column_type=column_type,
    )


# ---------------------------------------------------------------------------
# Unified FK expression builder (dispatches on grain + via)
# ---------------------------------------------------------------------------


def build_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_grain: str,
    anchor_kind: str,
    destination: "TableDecl",
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> FkRender:
    """Build the FK render of an fk column.

    Dispatches on fk.via and grain type. Returns the FkRender; the caller
    integrates its select_expr and joins into the grain SQL, and counts its
    unrenderable predicate (`engine`). `resolved_surface` is
    resolved once by the caller (`resolve_fk_surface`) — this function never
    touches `Election`; the presentation-claim check on the resolved surface
    runs earlier (`check_surface_declared`, in `resolve_table`).

    Args:
        col_decl: The FK column declaration (exactly one fk set).
        table_decl: The output table declaration (for error messages).
        source_grain: The table's grain type ('records', 'history_point',
            'history_interval', 'membership' or 'journey').
        anchor_kind: The record kind of the grain's anchor row.
        destination: The fk's destination dim declaration (`check_fk_target_is_dim`);
            the FK lands on its source kind and closes over its population.
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface (inherited or the
            explicit `target_key`).

    Returns:
        The FkRender.

    Raises:
        FkValueNotReference: A `via: value` fk on another grain than the
            history ones, or over a property that is not a reference.
        ExportError: Any FK validation or pathfind failure.
        SidecarStructureError: The marker's orphan keys are malformed
            (`build_edge_render`).
    """
    assert col_decl.fk is not None
    via = col_decl.fk.via

    if via == "reference":
        return build_reference_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind=anchor_kind,
            anchor_alias="_grain",
            destination=destination,
            sidecar=sidecar,
            source_grain=source_grain,
            resolved_surface=resolved_surface,
        )
    if via == "value":
        return build_value_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            destination=destination,
            sidecar=sidecar,
            resolved_surface=resolved_surface,
        )

    # via == "membership"
    if col_decl.fk.as_of is not None:
        return build_point_in_time_membership_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            source_grain=source_grain,
            anchor_kind=anchor_kind,
            destination=destination,
            sidecar=sidecar,
            resolved_surface=resolved_surface,
        )
    if source_grain == "membership":
        return build_membership_fk_expr_on_membership(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind=anchor_kind,
            destination=destination,
            sidecar=sidecar,
            resolved_surface=resolved_surface,
        )
    return build_membership_fk_expr_on_records(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind=anchor_kind,
        destination=destination,
        sidecar=sidecar,
        resolved_surface=resolved_surface,
    )


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused over fk-traversed hops
# ---------------------------------------------------------------------------


def _check_hop_chain_slice_only(
    hops: "Sequence[ReferenceHop]",
    table_decl: "TableDecl",
    col_decl: "ColumnDecl",
    sidecar: "Sidecar",
) -> None:
    """Refuse SliceOnlyColumnRefused over a traversed reference-hop chain.

    Each hop's column lives on its `source_kind`'s records table, so the
    check advances by each hop's target kind — through an any-kind hop too.

    Args:
        hops: The resolved hop chain.
        table_decl: The output table declaration (for error messages).
        col_decl: The fk column declaration (for error messages).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A traversed hop is slice_only.
        TemporalClassUnavailableError: Propagated.
    """
    for hop in hops:
        if is_slice_only(sidecar, hop.source_kind, hop.column.name):
            raise ExportError(
                slice_only_refusal_message(
                    table_decl.name,
                    col_decl.name,
                    "fk hop column",
                    hop.source_kind,
                    hop.column.name,
                )
            )


def check_fk_slice_only(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_grain: str,
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce SliceOnlyColumnRefused over an fk column's traversed hops.

    via: reference — the hop chain `resolve_reference_path` resolves (the
    resolver build_reference_fk_expr uses). via: value — the hops after the
    first (`value_fk_hops`), since the first reads `history`, which holds no
    slice_only property. via: membership with as_of — the
    member_path hop chain plus the as_of column on records__<anchor_kind>. Plain
    membership fk consults no classed column (member/element columns are
    classless): no-op. Called from resolve_table immediately after
    build_fk_expr, so path-resolution failures keep their existing messages.

    Args:
        col_decl: The FK column declaration.
        table_decl: The output table declaration (for error messages).
        source_grain: The table's grain type.
        anchor_kind: The record kind of the grain's anchor row.
        target_kind: The dim's source kind.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A traversed hop or the as_of column is slice_only.
        TemporalClassUnavailableError: Propagated.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    context_label = f"{table_decl.name}.{col_decl.name}"

    if fk.via == "reference":
        hops = resolve_reference_path(
            anchor_kind, target_kind, fk.path, sidecar, context_label
        )
        _check_hop_chain_slice_only(hops, table_decl, col_decl, sidecar)
        return
    if fk.via == "value":
        further = value_fk_hops(col_decl, table_decl, target_kind, sidecar)[1:]
        _check_hop_chain_slice_only(further, table_decl, col_decl, sidecar)
        return

    # via == "membership"
    if fk.as_of is None:
        return

    assert fk.member_path is not None
    member_hops = resolve_path_hint(
        fk.member_path, anchor_kind, None, sidecar, context_label
    )
    _check_hop_chain_slice_only(member_hops, table_decl, col_decl, sidecar)

    if is_slice_only(sidecar, anchor_kind, fk.as_of):
        raise ExportError(
            slice_only_refusal_message(
                table_decl.name, col_decl.name, "as_of column", anchor_kind, fk.as_of
            )
        )
