"""Table render SQL builders for source-mode export: `state` and `junction`.

The two declared-table renders `build_source_plan` resolves output tables to
(`docs/sprints/source-declared-tables/spec.md` § 3b): `build_state_render_sql`
(one current row per record of a declared table's kind) and
`build_junction_render_sql` (one row per membership interval). The event log
is its own render, `exporters/source/events.py` (§ 3c) — composes the
row-state-events / membership-events folds plus lag/diff/JSON machinery this
module has no use for. The old genre trichotomy (change-log / reference /
transaction) and its dispatcher `build_render_sql` are gone with the declared
grammar; the engine dispatches on the plan unit's own type instead.

Both renders wrap a faithful reader relation (`build_records_relation_sql`,
`build_membership_relation_sql`) at full export, or a reconstruction
(`build_state_at_sql`, `state` only) when windowed; every structural sim-time
column renders wallclock through the shared anchor renderer
(`render_anchor_temporal_expr`); every render carries its own total
`ORDER BY` over raw sim-time keys and identity — never a rendered timestamp
(§ Ordering and determinism). `build_selection_spine_sql` (promoted to
`exporters.selection_spine`, streaming's shared row-selection device too) is
the one row-selection seam (source-row-selection sprint § The parent lookup):
a `record_id`-producing SELECT over a kind's records spine filtered by a
resolved `where` conjunction — `build_state_render_sql` composes its own
predicate inline (over its own base relation), while
`build_junction_render_sql` semi-joins the membership rows' owner `record_id`
against this seam called on the owner kind.

Elected identity (`table.identity_surface`, `state` only) and edge
(`table.edge_surfaces`) columns are rendered via
`build_identity_translation_sql` (`exporters.election`, § 3a) — the shared
per-row identity-translation relation — LEFT JOINed onto the render's own
relation: the self-identity join at the render's own horizon
(`_self_identity_join_clause`, mirroring base's `_key_join_clauses` pattern
— the surface's own value-existence horizon, distinct from the horizon-free
identity-translation relation an edge joins); one join per
referencing/member column resolving a non-default surface
(`events.edge_translation_join`, the join the event log's change edges
share), keyed on `record_id` (a fixed reference, the junction owner) or
`(kind column, record_id)` via a `UNION ALL` across the column's declared
targets (an any-kind `prop__<p>` or a junction member field — the target
kind is per-row). A table with every surface at its default `record_id`
composes byte-identical SQL — no join, no CASE. A projected
`last_mutation_sim_time` joins the recorded trail
(`derivations.recorded_trail`).

Layer-direction invariant: imports the reader, the derivations layer only
via `build_recorded_trail_end_sql` / `RECORDED_TRAIL_COLUMNS` (the
`updated_at` trail), the mode-neutral
election module (the record-index / presentation-key horizon dispatchers
`_record_index_sql` / `_presentation_key_sql` the self-identity join
composes, shared with base's renders — doc § module placement),
fabulexa_forge.anchor, fabulexa_forge._sql (`render_predicate_condition`
composes a `where` entry's condition; `render_date_parse_expr` /
`render_decimal_expr` / `render_json_precision_expr` are the three
typed-election authorities `_render_elected_column` dispatches to — the one
dispatch every render composes), the mode-neutral
`exporters.selection_spine` (`build_selection_spine_sql` — the promoted
row-selection device), the sibling source.events (`edge_translation_join` —
the identity-translation join the event log's change edges share),
source.columns (the one labeling authority `build_kind_label_expr` the
junction render's `member__<f>__kind` and the state render's
`ref_kind__<p>` columns render through) and source.plan modules (the
`_MEMBER_PREFIX` / `_MEMBER_KIND_SUFFIX` / `_JOIN_INDEX_COLUMN` name
constants at runtime, mirroring base's runtime
import of `_self_identity`; `SourceEdgeSurface` / `SourceStateTablePlan` /
`SourceJunctionTablePlan` TYPE_CHECKING only), config.models (the
`RenderElection` typed-election classes — `DateParseElection` /
`InstantElection` / `DecimalElection` / `JsonPrecisionElection` — imported
at runtime for the render-map form dispatch; TYPE_CHECKING only otherwise),
and stdlib. Never imports exporters.dimensional.* or exporters.streaming.*.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import KeySurface, RenderElection
    from fabulexa_forge.exporters.source.plan import (
        SourceEdgeSurface,
        SourceJunctionTablePlan,
        SourceStateTablePlan,
    )
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    render_date_parse_expr,
    render_decimal_expr,
    render_json_precision_expr,
    render_predicate_condition,
)
from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonPrecisionElection,
)
from fabulexa_forge.derivations.recorded_trail import (
    RECORDED_TRAIL_COLUMNS,
    build_recorded_trail_end_sql,
)
from fabulexa_forge.exporters.election import (
    _presentation_key_sql,
    _record_index_sql,
)
from fabulexa_forge.exporters.selection_spine import build_selection_spine_sql
from fabulexa_forge.exporters.source.columns import build_kind_label_expr
from fabulexa_forge.exporters.source.events import edge_translation_join
from fabulexa_forge.exporters.source.plan import (
    _JOIN_INDEX_COLUMN,
    _MEMBER_KIND_SUFFIX,
    _MEMBER_PREFIX,
)
from fabulexa_forge.reader.records_columns import (
    REF_KIND_PREFIX,
    structural_instant_columns,
)
from fabulexa_forge.reader.relations import (
    build_membership_relation_sql,
    build_records_relation_sql,
)

#: The records-table structural sim-time columns rendered wallclock in the
#: `state` render (§ Operational presentation defaults) — resolved through
#: the reader's structural-temporal surface.
_RECORDS_WALLCLOCK_COLUMNS: frozenset[str] = frozenset(
    structural_instant_columns("records")
)

#: The membership-table structural sim-time columns rendered wallclock in the
#: junction render — resolved through the reader's structural-temporal
#: surface.
_JUNCTION_WALLCLOCK_COLUMNS: frozenset[str] = frozenset(
    structural_instant_columns("membership")
)

#: The records slot the `state` render fills from the recorded trail (doc §
#: Source: `updated_at` is the recorded trail).
_TRAIL_SLOT = "last_mutation_sim_time"

#: The membership table's fixed, non-element prefix columns — excluded from
#: the junction render's element-field ORDER BY tail.
_JUNCTION_FIXED_COLUMNS: frozenset[str] = frozenset(
    {"fork_path", "record_id", "joined_sim_time", "left_sim_time"}
)

#: The `state-at` derivation's own columns rendered verbatim in a windowed
#: `state` render — `record_id` is passthrough, `active` is a native computed
#: boolean (never codec VARCHAR). `created_sim_time` / `deactivated_at`
#: render wallclock (via `_RECORDS_WALLCLOCK_COLUMNS`, a superset); every
#: other windowed column (`presentation_id`, `prop__<p>`) is codec VARCHAR
#: and CASTs back to its sidecar type.


def _shorthand_render(
    render_map: "Mapping[str, RenderElection]", key: str
) -> "TemporalRender":
    """The bare-shorthand rendering elected for a structural instant column key.

    A structural key's `render` entry is always the bare shorthand form —
    the `RenderKeyResolves` domain gate admits no other form there — so this
    narrows the map's mixed-form value type back to `TemporalRender` for
    callers that only ever address structural keys.

    Args:
        render_map: The table's resolved `render` map.
        key: A structural instant column's source identity.

    Returns:
        The elected rendering, or the mode-definitional default `timestamp`
        when `key` carries no entry.
    """
    value = render_map.get(key, "timestamp")
    assert isinstance(value, str), f"structural render key {key!r} must be shorthand"
    return value


def _render_wallclock_column(
    src: str,
    out: str,
    alias: str,
    anchor: "EffectiveAnchor",
    wallclock_columns: "frozenset[str]",
    render_map: "Mapping[str, RenderElection]",
) -> str:
    """Render one faithful-read column expression.

    A structural sim-time column (a member of `wallclock_columns`) renders
    wallclock through the shared anchor renderer, in `render_map`'s elected
    rendering for that source identity (the mode-definitional default
    `timestamp` absent an entry); every other column is a verbatim, aliased
    passthrough of the source relation's value.

    Args:
        src: The source column name (on the wrapped relation aliased `alias`).
        out: The resolved output column name.
        alias: The SQL alias of the wrapped source relation.
        anchor: The resolved effective anchor.
        wallclock_columns: The structural sim-time column names for this render.
        render_map: The table's resolved `render` map (source identity ->
            elected form; § `SourceStateTablePlan.render` /
            `SourceJunctionTablePlan.render`), as a dict.

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out>"`.
    """
    qualified = f'"{alias}"."{src}"'
    if src in wallclock_columns:
        return render_anchor_temporal_expr(
            anchor, qualified, out, _shorthand_render(render_map, src)
        )
    return f'{qualified} AS "{out}"'


def _render_elected_column(
    qualified_source: str,
    out: str,
    src: str,
    value: "RenderElection",
    anchor: "EffectiveAnchor",
    table_name: str,
) -> str:
    """Render one typed-election column's SQL fragment — the one dispatch
    every render composes for a `render`-map entry outside the bare
    shorthand form (state's payload columns, junction's `elem__<f>`
    columns).

    Args:
        qualified_source: The fully table-qualified source column SQL.
        out: The resolved output column name.
        src: The source identity, for guard attribution (`column_label`).
        value: The elected typed election (never the bare shorthand form).
        anchor: The resolved wallclock anchor.
        table_name: The output table name, for guard attribution.

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out>"`.
    """
    if isinstance(value, DateParseElection):
        return render_date_parse_expr(
            qualified_source, value.date_parse, out, table_name
        )
    if isinstance(value, InstantElection):
        return render_anchor_temporal_expr(anchor, qualified_source, out, value.instant)
    if isinstance(value, DecimalElection):
        precision, scale = value.decimal
        expr = render_decimal_expr(qualified_source, precision, scale, src, table_name)
        return f'{expr} AS "{out}"'
    assert isinstance(value, JsonPrecisionElection), (
        f"unrecognized RenderElection form for {src!r}: {value!r}"
    )
    expr = render_json_precision_expr(
        qualified_source, value.json_precision, src, table_name
    )
    return f'{expr} AS "{out}"'


# ---------------------------------------------------------------------------
# Key election: identity + edge joins
# ---------------------------------------------------------------------------

#: The self-identity join's table alias (record_index or presentation_id).
_SELF_IDENTITY_ALIAS = "_self_ident"


def _self_identity_join_clause(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    identity_surface: "KeySurface",
    horizon_ns: int | None,
    join_key_expr: str,
) -> str:
    """Build the self-identity LEFT JOIN clause, or '' under `record_id`
    (byte-identical — no join).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        kind: The table's record kind.
        identity_surface: The table's own resolved identity election.
        horizon_ns: The render's horizon selection.
        join_key_expr: The qualified `record_id` expression on the render's
            own relation to join against (e.g. `'"_rec"."record_id"'`).

    Returns:
        The LEFT JOIN SQL fragment (leading space), or '' under `record_id`.
    """
    if identity_surface == "record_id":
        return ""
    relation_sql = (
        _record_index_sql(sidecar, fork_path, kind, horizon_ns)
        if identity_surface == "record_index"
        else _presentation_key_sql(sidecar, fork_path, kind, horizon_ns)
    )
    return (
        f' LEFT JOIN ({relation_sql}) AS "{_SELF_IDENTITY_ALIAS}"'
        f' ON {join_key_expr} = "{_SELF_IDENTITY_ALIAS}"."record_id"'
    )


def _self_identity_value_expr(identity_surface: "KeySurface") -> str:
    """The self-identity value expression, reading the join alias.

    Args:
        identity_surface: The table's own resolved identity election; never
            `record_id` (callers only invoke this under a non-default
            election).

    Returns:
        The qualified value expression on `_SELF_IDENTITY_ALIAS`.
    """
    return f'"{_SELF_IDENTITY_ALIAS}"."{identity_surface}"'


def _edge_alias(source_column: str) -> str:
    """The join alias for one referencing/member column's elected relation.

    Args:
        source_column: The referencing/member column's source identity.

    Returns:
        A per-column alias, unique among a table's joins.
    """
    return f"_edge__{source_column}"


def _edge_join_and_expr(
    sidecar: "Sidecar",
    fork_path: str,
    edge: "SourceEdgeSurface",
    relation_alias: str,
) -> tuple[str, str] | None:
    """Resolve one edge's LEFT JOIN clause and CAST-to-rendered_type value expr.

    Composes `edge_translation_join` over the render's own relation: the
    edge's id column, keyed per row on its `kind_column` when it has one
    (an any-kind `prop__<p>` or a junction member field — a row naming a
    kind outside the declared targets falls through, claim 12), on the id
    alone otherwise (a fixed reference, the junction owner column).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        edge: The resolved edge.
        relation_alias: The SQL alias of the render's own relation, which
            carries the edge's id and kind columns.

    Returns:
        None when every declared target elects record_id, or there is none
        (byte-identical — no join, the render's own verbatim column already
        carries the value); else `(join clause, value expression)`, the
        value CAST to `edge.rendered_type` when it is not `'VARCHAR'`.
    """
    if all(surface == "record_id" for _, surface in edge.per_kind_surfaces):
        return None

    kind_expr = (
        f'"{relation_alias}"."{edge.kind_column}"'
        if edge.kind_column is not None
        else None
    )
    join, value_expr = edge_translation_join(
        sidecar,
        fork_path,
        edge,
        _edge_alias(edge.source_column),
        f'"{relation_alias}"."{edge.source_column}"',
        kind_expr,
    )
    if edge.rendered_type != "VARCHAR":
        value_expr = f"CAST({value_expr} AS {edge.rendered_type})"
    return join, value_expr


def _edge_joins_and_exprs(
    sidecar: "Sidecar",
    fork_path: str,
    edges: "tuple[SourceEdgeSurface, ...]",
    relation_alias: str,
) -> tuple[list[str], dict[str, str]]:
    """Every edge's join clause and value expression over one render relation.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        edges: The table's resolved edges.
        relation_alias: The SQL alias of the render's own relation.

    Returns:
        The join clauses, edge order, and source column -> value expression,
        for every edge that needs a join (§ `_edge_join_and_expr`).
    """
    joins: list[str] = []
    edge_exprs: dict[str, str] = {}
    for edge in edges:
        resolved = _edge_join_and_expr(sidecar, fork_path, edge, relation_alias)
        if resolved is not None:
            join_clause, value_expr = resolved
            joins.append(join_clause)
            edge_exprs[edge.source_column] = value_expr
    return joins, edge_exprs


#: The recorded-trail join's table alias in the `state` render.
_TRAIL_ALIAS = "_trail"


def _recorded_trail_join_clause(
    fork_path: str, kind: str, relation_alias: str
) -> tuple[str, str]:
    """The `state` render's recorded-trail LEFT JOIN and trail expression.

    Composes `build_recorded_trail_end_sql` (one row per record_id, so the
    join never multiplies rows): over the physical tables at full export,
    and — read by bare name — over the truncated tape's relations under a
    windowed compile's shadow wrap, which is the trail at the cutoff
    (doc § Source: `updated_at` is the recorded trail).

    Args:
        fork_path: The sole branch.
        kind: The table's record kind.
        relation_alias: The SQL alias of the render's own records relation.

    Returns:
        (LEFT JOIN clause with leading space, qualified trail expression).
    """
    trail_id_column, trail_column = RECORDED_TRAIL_COLUMNS
    join = (
        f" LEFT JOIN ({build_recorded_trail_end_sql(fork_path, kind)})"
        f' AS "{_TRAIL_ALIAS}" ON "{relation_alias}"."record_id"'
        f' = "{_TRAIL_ALIAS}"."{trail_id_column}"'
    )
    return join, f'"{_TRAIL_ALIAS}"."{trail_column}"'


# ---------------------------------------------------------------------------
# `state` render
# ---------------------------------------------------------------------------


def build_state_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceStateTablePlan",
    anchor: "EffectiveAnchor",
) -> str:
    """The `state` render: one current row per record of the table's kind.

    The faithful records read (`build_records_relation_sql`), with the
    `last_mutation_sim_time` slot (`updated_at`) rendered from the recorded
    trail (`_recorded_trail_join_clause`), never the physical value. A
    windowed export runs this same render over the truncated tape at each
    horizon (`engine.build_windowed_source_query_specs`), where the trail
    composes over the truncated relations — the trail at the cutoff — so the
    render never sees a window. A projected `ref_kind__<p>` renders through
    `build_kind_label_expr(table.kind_labels)`. The plan's (source ->
    output) projection, wallclock rendering of structural instants through
    the anchor renderer, identity column per `table.identity_surface`
    (self-identity join for a non-default surface, mirroring the current
    elected-identity join pattern), reference columns per
    `table.edge_surfaces` (LEFT JOIN on `build_identity_translation_sql` per
    non-default edge, CAST to the edge's rendered_type), NULL stays NULL.
    When `table.where` is non-empty, each entry's
    `render_predicate_condition` (source column, sidecar type, base-relation
    alias) AND-composes into the WHERE clause. Total ORDER BY
    `(created_sim_time, record_id)` — raw keys, never rendered timestamps. A
    table with every surface at its default composes join-free SQL.
    `table.render` elects each structural instant's rendering (the
    mode-definitional default `timestamp` for an unelected one), and each
    keyed payload column's typed election through `_render_elected_column`
    in place.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved state-table unit.
        anchor: The resolved wallclock anchor.

    Returns:
        The render SELECT.
    """
    kind = table.kind

    base_alias = "_rec"
    relation_sql = build_records_relation_sql(sidecar, fork_path, kind, {})

    joins = [
        _self_identity_join_clause(
            sidecar,
            fork_path,
            kind,
            table.identity_surface,
            None,
            f'"{base_alias}"."record_id"',
        )
    ]
    edge_joins, edge_exprs = _edge_joins_and_exprs(
        sidecar, fork_path, table.edge_surfaces, base_alias
    )
    joins.extend(edge_joins)
    trail_expr: str | None = None
    if any(src == _TRAIL_SLOT for src, _ in table.columns):
        trail_join, trail_expr = _recorded_trail_join_clause(
            fork_path, kind, base_alias
        )
        joins.append(trail_join)
    joins_sql = "".join(joins)

    render_map = dict(table.render)
    select_parts: list[str] = []
    for src, out in table.columns:
        if src == table.identity_surface and table.identity_surface != "record_id":
            select_parts.append(
                f'{_self_identity_value_expr(table.identity_surface)} AS "{out}"'
            )
        elif src in edge_exprs:
            select_parts.append(f'{edge_exprs[src]} AS "{out}"')
        elif src == _TRAIL_SLOT:
            assert trail_expr is not None, "a projected trail slot joins the trail"
            select_parts.append(
                render_anchor_temporal_expr(
                    anchor, trail_expr, out, _shorthand_render(render_map, src)
                )
            )
        elif src.startswith(REF_KIND_PREFIX):
            labeled_expr = build_kind_label_expr(
                f'"{base_alias}"."{src}"', table.kind_labels
            )
            select_parts.append(f'{labeled_expr} AS "{out}"')
        elif src in render_map and not isinstance(render_map[src], str):
            select_parts.append(
                _render_elected_column(
                    f'"{base_alias}"."{src}"',
                    out,
                    src,
                    render_map[src],
                    anchor,
                    table.name,
                )
            )
        else:
            select_parts.append(
                _render_wallclock_column(
                    src, out, base_alias, anchor, _RECORDS_WALLCLOCK_COLUMNS, render_map
                )
            )
    select_list = ", ".join(select_parts)

    conditions = [
        render_predicate_condition(
            entry.source_column, entry.value, entry.sql_type, base_alias
        )
        for entry in table.where
    ]
    where_clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""

    return (
        f'SELECT {select_list} FROM ({relation_sql}) AS "{base_alias}"{joins_sql}'
        f"{where_clause}"
        f' ORDER BY "{base_alias}"."created_sim_time", "{base_alias}"."record_id"'
    )


# ---------------------------------------------------------------------------
# `junction` render
# ---------------------------------------------------------------------------


def build_junction_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceJunctionTablePlan",
    anchor: "EffectiveAnchor",
) -> str:
    """The `junction` render: one row per membership interval.

    Carried over from the current junction render in shape (faithful membership
    relation, wallclock `joined_at` / `left_at` with open intervals NULL, member ids in
    the target kind's elected surface per row) — now projection-aware: renders exactly
    `table.columns` (the owner column always present; a member pair's two columns
    project independently; per-row election resolution consults the member kind
    internally even when `<f>_kind` is omitted). A projected `member__<f>__kind`
    column's value renders through `build_kind_label_expr(table.kind_labels)` — identity
    fall-through, byte-identical passthrough when no labels are declared. When
    `table.where` is non-empty, the membership rows' owner `record_id` is semi-joined
    against `build_selection_spine_sql(table.owner_kind, …)` (doc § The parent lookup) —
    no owner attribute projects, only membership. A windowed export runs this same
    render over the truncated tape at each horizon, where an interval open at the
    horizon presents a NULL `left_sim_time`. Total ORDER BY `(record_id, join_index)`,
    then the tie-break only a corrupted emit's repeated `join_index` reaches:
    `joined_sim_time`, then every other non-structural column in table order,
    VARCHAR-compared, NULLS FIRST. `table.render` elects each interval column's
    rendering (the masked `left_at` included) and each keyed `elem__<f>` payload
    column's typed election through `_render_elected_column` in place.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved junction unit.
        anchor: The resolved wallclock anchor.

    Returns:
        The render SELECT.
    """
    relation_sql = build_membership_relation_sql(
        sidecar, fork_path, table.owner_kind, table.property, {}
    )

    joins, edge_exprs = _edge_joins_and_exprs(
        sidecar, fork_path, table.edge_surfaces, "_mem"
    )
    joins_sql = "".join(joins)

    render_map = dict(table.render)
    select_parts: list[str] = []
    for src, out in table.columns:
        if src in edge_exprs:
            select_parts.append(f'{edge_exprs[src]} AS "{out}"')
        elif src in render_map and not isinstance(render_map[src], str):
            select_parts.append(
                _render_elected_column(
                    f'"_mem"."{src}"', out, src, render_map[src], anchor, table.name
                )
            )
        elif src.startswith(_MEMBER_PREFIX) and src.endswith(_MEMBER_KIND_SUFFIX):
            labeled_expr = build_kind_label_expr(f'"_mem"."{src}"', table.kind_labels)
            select_parts.append(f'{labeled_expr} AS "{out}"')
        else:
            select_parts.append(
                _render_wallclock_column(
                    src, out, "_mem", anchor, _JUNCTION_WALLCLOCK_COLUMNS, render_map
                )
            )
    select_list = ", ".join(select_parts)

    spine_sql = build_selection_spine_sql(
        sidecar, fork_path, table.owner_kind, table.where
    )
    where_clause = (
        f' WHERE "_mem"."record_id" IN ({spine_sql})' if spine_sql is not None else ""
    )

    element_columns = [
        col.name
        for col in sidecar.columns(table.source_table)
        if col.name not in _JUNCTION_FIXED_COLUMNS
    ]
    order_terms = [
        '"_mem"."record_id"',
        f'"_mem"."{_JOIN_INDEX_COLUMN}"',
        '"_mem"."joined_sim_time"',
    ]
    order_terms.extend(
        f'CAST("_mem"."{name}" AS VARCHAR) NULLS FIRST' for name in element_columns
    )

    return (
        f'SELECT {select_list} FROM ({relation_sql}) AS "_mem"{joins_sql}'
        f"{where_clause}"
        f" ORDER BY {', '.join(order_terms)}"
    )
