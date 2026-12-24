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

An elected identity column (`table.identity_surface`, `state` only) is the
records row's own `record_index` / `presentation_id` column, projected
verbatim — never a join, so the table's rows are the emit's rows each with
the key it carries (source.md § Identity and key election). Edge
(`table.edge_surfaces`) columns resolving a non-default surface render
through the shared edge render (`exporters.edge_render.build_edge_render`,
design doc § Mechanism 1): a state table's reference column at the
one-shot export, and under a horizon compile at or past `slice_at`, is a
cell site (its own `ref_index__<p>` cell); a junction owner or member
column, and a state table under a horizon compile below `slice_at`, is a
translated site (the target's key at the tape's end of the
relations the query binds, then at the emit's own tape's end, then the
recorded orphan key, then the id in a VARCHAR column, else NULL). Each
column whose rendering can reach NULL that way is an `UnrenderableSite`
(`build_state_unrenderable_sites` / `build_junction_unrenderable_sites`).
Each typed tracked column a horizon compile reconstructs is an
`UncastableSite` (`build_state_uncastable_sites`). On a marked bundle each
column under a `duration` or `bool_parse` election is an `UnpublishableSite`
(`build_table_unpublishable_sites`).
A table with every surface at its default `record_id` composes
byte-identical SQL — no join, no CASE. A projected
`last_mutation_sim_time` joins the recorded trail
(`derivations.recorded_trail`).

Layer-direction invariant: imports the reader, the derivations layer only
via `build_recorded_trail_end_sql` / `RECORDED_TRAIL_COLUMNS` (the
`updated_at` trail), `build_state_selected_at_sql` (a state table's
`state` selection) and `typed_tracked_columns`, fabulexa_forge.anchor,
fabulexa_forge._sql
(`render_predicate_condition` composes a `where` entry's condition;
`render_date_parse_expr` / `render_decimal_expr` / `render_json_keys_expr`,
and `exporters.partial_elections`' `render_partial_expr`, are the typed-election
authorities `_render_elected_column` dispatches to — the one dispatch every render
composes), the mode-neutral
`exporters.selection_spine` (`build_selection_spine_sql` — the promoted
row-selection device), the mode-neutral `exporters.edge_render`
(`build_edge_render`, `EdgeRender`, `UnrenderableSite`) and
`exporters.history_notice` (`UncastableSite`, `unreadable_at_condition`) and
`exporters.partial_elections` (`UnpublishableSite`, `on_unpublishable`,
`render_partial_expr`, `unpublishable_sql`),
the reader's `REF_INDEX_PREFIX`, source.columns (`_PROP_PREFIX`, and the one labeling
authority `build_kind_label_expr` the junction render's
`member__<f>__kind` and the state render's `ref_kind__<p>` columns render
through) and source.plan modules (the
`_MEMBER_PREFIX` / `_MEMBER_KIND_SUFFIX` / `_JOIN_INDEX_COLUMN` name
constants at runtime; `SourceEdgeSurface` / `SourceStateTablePlan` /
`SourceJunctionTablePlan` TYPE_CHECKING only), config.models (the
`SourceRenderElection` typed-election classes — `DateParseElection` /
`InstantElection` / `DecimalElection` / `JsonKeysElection` /
`PartialElection` — imported
at runtime for the render-map form dispatch; TYPE_CHECKING only otherwise),
and stdlib. Never imports exporters.dimensional.* or exporters.streaming.*.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import SourceRenderElection
    from fabulexa_forge.exporters.source.plan import (
        SourceEdgeSurface,
        SourceJunctionTablePlan,
    )
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    records_render_order_by_sql,
    render_date_parse_expr,
    render_decimal_expr,
    render_json_keys_expr,
    render_predicate_condition,
)
from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonKeysElection,
    PartialElection,
)
from fabulexa_forge.derivations.recorded_trail import (
    RECORDED_TRAIL_COLUMNS,
    build_recorded_trail_end_sql,
)
from fabulexa_forge.derivations.state_selection import build_state_selected_at_sql
from fabulexa_forge.derivations.unreadable_history import typed_tracked_columns
from fabulexa_forge.exporters.edge_render import (
    EdgeRender,
    UnrenderableSite,
    build_edge_render,
)
from fabulexa_forge.exporters.history_notice import (
    UncastableSite,
    unreadable_at_condition,
)
from fabulexa_forge.exporters.partial_elections import (
    UnpublishableSite,
    on_unpublishable,
    partial_elections,
    render_partial_expr,
    unpublishable_sql,
)
from fabulexa_forge.exporters.selection_spine import (
    build_selection_spine_sql,
    matching_no_row_sql,
    membership_row_conditions,
)
from fabulexa_forge.exporters.source.columns import _PROP_PREFIX, build_kind_label_expr
from fabulexa_forge.exporters.source.plan import (
    _ELEM_PREFIX,
    _JOIN_INDEX_COLUMN,
    _MEMBER_KIND_SUFFIX,
    _MEMBER_PREFIX,
    SourceStateTablePlan,
)
from fabulexa_forge.reader.records_columns import (
    REF_INDEX_PREFIX,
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

#: The `state` render's records-relation alias.
_STATE_ALIAS = "_rec"

#: The junction render's membership-relation alias.
_JUNCTION_ALIAS = "_mem"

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
    render_map: "Mapping[str, SourceRenderElection]", key: str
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
    render_map: "Mapping[str, SourceRenderElection]",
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
    value: "SourceRenderElection",
    anchor: "EffectiveAnchor",
    table_name: str,
    sidecar: "Sidecar",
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
        sidecar: The plan's sidecar, whose corruption marker decides what a
            value the election cannot publish does (`on_unpublishable`).

    Returns:
        A SQL SELECT-list expression fragment ending in `AS "<out>"`.
    """
    if isinstance(value, DateParseElection):
        return render_date_parse_expr(
            qualified_source, value.date_parse, out, src, table_name
        )
    if isinstance(value, InstantElection):
        return render_anchor_temporal_expr(anchor, qualified_source, out, value.instant)
    if isinstance(value, DecimalElection):
        precision, scale = value.decimal
        expr = render_decimal_expr(qualified_source, precision, scale, src, table_name)
        return f'{expr} AS "{out}"'
    if isinstance(value, PartialElection):
        expr = render_partial_expr(
            qualified_source,
            value,
            on_unpublishable(sidecar),
            table_name,
            out,
        )
        return f'{expr} AS "{out}"'
    assert isinstance(value, JsonKeysElection), (
        f"unrecognized render election form for {src!r}: {value!r}"
    )
    expr = render_json_keys_expr(
        qualified_source,
        value.json_keys.keep,
        value.json_keys.round or {},
        src,
        table_name,
    )
    return f'{expr} AS "{out}"'


# ---------------------------------------------------------------------------
# Key election: identity + edge joins
# ---------------------------------------------------------------------------


def _edge_renders(
    sidecar: "Sidecar",
    fork_path: str,
    edges: "tuple[SourceEdgeSurface, ...]",
    relation_alias: str,
    *,
    cell_sites: bool,
) -> dict[str, EdgeRender]:
    """Every translating edge's shared edge render over one render relation.

    An edge whose every declared target (or none) elects `record_id` gets
    none: the render's own verbatim id column already carries the value
    (join-free SQL). Every other edge renders through `build_edge_render`
    over the relation's id column, keyed per row on its `kind_column` when
    it has one, typed `edge.rendered_type`, at the tape's end of the
    relations the query binds. At a cell site (`cell_sites`, a records
    reference read from its own records row at the tape's end) the render
    reads the row's own `ref_index__<p>` cell; otherwise (a junction column,
    or a state table under the horizon compile's shadow) the translated
    order.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        edges: The table's resolved edges.
        relation_alias: The SQL alias of the render's own relation, which
            carries each edge's id, kind and index columns.
        cell_sites: True for a state table's one-shot render (each edge a
            `prop__<p>` of the relation's records row).

    Returns:
        Source column -> its render, edge order, for every translating edge.
    """
    renders: dict[str, EdgeRender] = {}
    for edge in edges:
        if not edge.translates:
            continue
        kind_expr = (
            None
            if edge.kind_column is None
            else f'"{relation_alias}"."{edge.kind_column}"'
        )
        index_cell_expr = (
            f'"{relation_alias}"."{REF_INDEX_PREFIX}'
            f'{edge.source_column[len(_PROP_PREFIX) :]}"'
            if cell_sites
            else None
        )
        renders[edge.source_column] = build_edge_render(
            sidecar,
            fork_path,
            edge.target_kinds,
            edge.surfaces,
            f'"{relation_alias}"."{edge.source_column}"',
            kind_expr,
            index_cell_expr,
            None,
            edge.rendered_type,
            f"_edge__{edge.source_column}",
        )
    return renders


def _edge_joins_sql(renders: "Mapping[str, EdgeRender]") -> str:
    """Every edge render's LEFT JOIN clauses, each with a leading space.

    Args:
        renders: The table's edge renders.

    Returns:
        The clauses, edge order.
    """
    return "".join(f" {join}" for render in renders.values() for join in render.joins)


def _unrenderable_sites(
    table_name: str,
    columns: "tuple[tuple[str, str], ...]",
    edges: "tuple[SourceEdgeSurface, ...]",
    renders: "Mapping[str, EdgeRender]",
    from_sql: str,
    conditions: "list[str]",
) -> tuple[UnrenderableSite, ...]:
    """One site per rendered column whose rendering can reach step 5.

    Args:
        table_name: The output table name.
        columns: The table's (source, output) column pairs.
        edges: The table's resolved edges.
        renders: The table's edge renders (`_edge_renders`).
        from_sql: The render's `FROM (<relation>) AS "<alias>"` clause.
        conditions: The render's own row-selection conditions, AND-joined
            with each site's predicate.

    Returns:
        The sites, output column order, each counting the table's rows whose
        `unrenderable` predicate holds; none for a predicate that is the
        literal `FALSE` (a VARCHAR column, or a cell site that cannot miss).
    """
    outputs = dict(columns)
    sites: list[UnrenderableSite] = []
    for edge in edges:
        render = renders.get(edge.source_column)
        if render is None or render.unrenderable == "FALSE":
            continue
        where = " AND ".join([*conditions, render.unrenderable])
        sites.append(
            UnrenderableSite(
                table=table_name,
                column=outputs[edge.source_column],
                surfaces=edge.surfaces,
                target_kinds=edge.target_kinds,
                column_type=render.column_type,
                count_parts=(
                    f"SELECT COUNT(*) FROM {from_sql}"
                    f"{_edge_joins_sql({edge.source_column: render})} WHERE {where}",
                ),
            )
        )
    return tuple(sites)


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


def _state_from_and_conditions(
    sidecar: "Sidecar", fork_path: str, table: "SourceStateTablePlan"
) -> tuple[str, list[str]]:
    """The `state` render's relation clause and its row-selection conditions.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved state-table unit.

    Returns:
        (`(<records relation>) AS "_rec"`, each `where` entry's
        `render_predicate_condition`, declaration order, then, when
        `table.state` is set, the `record_id` semi-join against
        `build_state_selected_at_sql` at the records cells: the tape's end at
        the one-shot export, the truncated tape's cells — the as-of values —
        under a horizon compile's shadow).
    """
    relation_sql = build_records_relation_sql(sidecar, fork_path, table.kind, {})
    conditions = [
        render_predicate_condition(
            entry.source_column, entry.value, entry.sql_type, _STATE_ALIAS
        )
        for entry in table.where
    ]
    if table.state:
        selected_sql = build_state_selected_at_sql(
            sidecar, fork_path, table.kind, dict(table.state), horizon=None
        )
        conditions.append(f'"{_STATE_ALIAS}"."record_id" IN ({selected_sql})')
    return f'({relation_sql}) AS "{_STATE_ALIAS}"', conditions


def build_state_unrenderable_sites(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceStateTablePlan",
    *,
    cell_sites: bool,
) -> tuple[UnrenderableSite, ...]:
    """The state table's reference columns whose rendering can reach step 5.

    Recomputes the edge renders `build_state_render_sql` composes (pure
    functions of the same arguments, so the two cannot disagree) and counts,
    per typed column, the table's rows (its `where` applied) rendering NULL
    by step 5.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved state-table unit.
        cell_sites: As `build_state_render_sql`.

    Returns:
        The sites, output column order; none under
        `table.where_matches_no_row` (the table has no row).
    """
    if table.where_matches_no_row:
        return ()
    renders = _edge_renders(
        sidecar, fork_path, table.edge_surfaces, _STATE_ALIAS, cell_sites=cell_sites
    )
    from_sql, conditions = _state_from_and_conditions(sidecar, fork_path, table)
    return _unrenderable_sites(
        table.name, table.columns, table.edge_surfaces, renders, from_sql, conditions
    )


def build_state_uncastable_sites(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceStateTablePlan",
    at_sim_time: int,
) -> tuple[UncastableSite, ...]:
    """The state table's columns that render a typed tracked property
    reconstructed at `at_sim_time`.

    Called by the horizon compile below the tape's end only: at or past it,
    and at the one-shot export, the render reads the records cells.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved state-table unit.
        at_sim_time: The inclusive position the tape is truncated at (ns).

    Returns:
        The sites, output column order, each counting the table's rows (its
        `where` and `state` applied) whose record's value cannot be read;
        none under `table.where_matches_no_row` (the table has no row).

    Raises:
        SidecarStructureError: A column's declared type is not a type name.
    """
    if table.where_matches_no_row:
        return ()
    typed = typed_tracked_columns(sidecar, table.kind)
    from_sql, conditions = _state_from_and_conditions(sidecar, fork_path, table)
    sites: list[UncastableSite] = []
    for src, out in table.columns:
        col = typed.get(src)
        if col is None:
            continue
        prop = src[len(_PROP_PREFIX) :]
        unreadable = unreadable_at_condition(
            sidecar, fork_path, table.kind, prop, at_sim_time, _STATE_ALIAS
        )
        where = " AND ".join([*conditions, unreadable])
        sites.append(
            UncastableSite(
                table=table.name,
                column=out,
                kind=table.kind,
                property_name=prop,
                read_as=col.type,
                column_dropped=False,
                count_parts=(f"SELECT COUNT(*) FROM {from_sql} WHERE {where}",),
            )
        )
    return tuple(sites)


def build_state_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceStateTablePlan",
    anchor: "EffectiveAnchor",
    *,
    cell_sites: bool = True,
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
    (the row's own surface column, projected verbatim — never a join, source.md
    § Identity and key election), reference columns per
    `table.edge_surfaces` through the shared edge render (`_edge_renders`,
    typed the edge's rendered_type): at the one-shot export a cell site
    (`cell_sites`: a `record_index` target reads the row's own
    `ref_index__<p>` cell, a `presentation_id` target the translated
    order), under a horizon compile below `slice_at` a translated site; NULL
    stays NULL.
    When `table.where` is non-empty, each entry's
    `render_predicate_condition` (source column, sidecar type, base-relation
    alias) AND-composes into the WHERE clause; when `table.state` is set,
    the table holds the records it selects at the render's horizon (doc §
    5): `record_id` semi-joins `build_state_selected_at_sql` over the
    records cells the query binds; under `table.where_matches_no_row` the
    render yields no row. Total ORDER BY
    `(created_sim_time, record_id)` — raw keys, never rendered timestamps —
    then every output column in output order, ASC NULLS FIRST
    (`records_render_order_by_sql`: a duplicated record's copies in one order
    whatever the records table's physical order). A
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
        cell_sites: True for the one-shot export (the records rows at the
            tape's end); False for the horizon compile, whose shadow
            presents the truncated tape's records.

    Returns:
        The render SELECT.
    """
    base_alias = _STATE_ALIAS
    from_sql, conditions = _state_from_and_conditions(sidecar, fork_path, table)

    edge_renders = _edge_renders(
        sidecar, fork_path, table.edge_surfaces, base_alias, cell_sites=cell_sites
    )
    joins_sql = _edge_joins_sql(edge_renders)
    trail_expr: str | None = None
    if any(src == _TRAIL_SLOT for src, _ in table.columns):
        trail_join, trail_expr = _recorded_trail_join_clause(
            fork_path, table.kind, base_alias
        )
        joins_sql += trail_join

    render_map = dict(table.render)
    select_parts: list[str] = []
    for src, out in table.columns:
        if src in edge_renders:
            select_parts.append(f'{edge_renders[src].expr} AS "{out}"')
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
                    sidecar,
                )
            )
        else:
            select_parts.append(
                _render_wallclock_column(
                    src, out, base_alias, anchor, _RECORDS_WALLCLOCK_COLUMNS, render_map
                )
            )
    select_list = ", ".join(select_parts)
    where_clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""

    sql = (
        f"SELECT {select_list} FROM {from_sql}{joins_sql}"
        f"{where_clause}"
        + records_render_order_by_sql(
            f'"{base_alias}"."created_sim_time"',
            f'"{base_alias}"."record_id"',
            len(select_parts),
        )
    )
    return matching_no_row_sql(sql) if table.where_matches_no_row else sql


# ---------------------------------------------------------------------------
# `junction` render
# ---------------------------------------------------------------------------


def _junction_from_and_conditions(
    sidecar: "Sidecar", fork_path: str, table: "SourceJunctionTablePlan"
) -> tuple[str, list[str]]:
    """The junction render's relation clause and its row-selection conditions.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved junction unit.

    Returns:
        (`(<membership relation>) AS "_mem"`, the owner `record_id`
        semi-join against `build_selection_spine_sql` when `table.where`
        has an owner entry, then `membership_row_conditions` over the
        membership row; empty when `table.where` restricts nothing).
    """
    relation_sql = build_membership_relation_sql(
        sidecar, fork_path, table.owner_kind, table.property, {}
    )
    spine_sql = build_selection_spine_sql(
        sidecar, fork_path, table.owner_kind, table.where
    )
    conditions = (
        []
        if spine_sql is None
        else [f'"{_JUNCTION_ALIAS}"."record_id" IN ({spine_sql})']
    )
    conditions.extend(membership_row_conditions(table.where, f'"{_JUNCTION_ALIAS}"'))
    return f'({relation_sql}) AS "{_JUNCTION_ALIAS}"', conditions


def build_junction_unrenderable_sites(
    sidecar: "Sidecar", fork_path: str, table: "SourceJunctionTablePlan"
) -> tuple[UnrenderableSite, ...]:
    """The junction's owner and member columns whose rendering can reach step 5.

    Recomputes the edge renders `build_junction_render_sql` composes (pure
    functions of the same arguments) and counts, per typed column, the
    table's rows (its owner selection applied) rendering NULL by step 5.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved junction unit.

    Returns:
        The sites, edge order (the owner column first); none under
        `table.where_matches_no_row`.
    """
    if table.where_matches_no_row:
        return ()
    renders = _edge_renders(
        sidecar, fork_path, table.edge_surfaces, _JUNCTION_ALIAS, cell_sites=False
    )
    from_sql, conditions = _junction_from_and_conditions(sidecar, fork_path, table)
    return _unrenderable_sites(
        table.name, table.columns, table.edge_surfaces, renders, from_sql, conditions
    )


def build_table_unpublishable_sites(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceStateTablePlan | SourceJunctionTablePlan",
) -> tuple[UnpublishableSite, ...]:
    """The table's columns under a `duration` or `bool_parse` election, on a marked
    bundle.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        table: The resolved state-table or junction unit.

    Returns:
        The sites, output column order, each counting the table's rows (its row
        selection applied) whose value the election cannot publish; none on an unmarked
        bundle, which refuses such a value, nor under `table.where_matches_no_row`.
    """
    partials = partial_elections(table.render)
    if (
        not partials
        or table.where_matches_no_row
        or on_unpublishable(sidecar) == "error"
    ):
        return ()
    if isinstance(table, SourceStateTablePlan):
        alias, prefix, owner = _STATE_ALIAS, _PROP_PREFIX, table.kind
        from_sql, conditions = _state_from_and_conditions(sidecar, fork_path, table)
    else:
        alias, prefix = _JUNCTION_ALIAS, _ELEM_PREFIX
        owner = f"{table.owner_kind}.{table.property}"
        from_sql, conditions = _junction_from_and_conditions(sidecar, fork_path, table)
    sites: list[UnpublishableSite] = []
    for src, out in table.columns:
        if src not in partials:
            continue
        unpublishable = unpublishable_sql(f'"{alias}"."{src}"', partials[src])
        where = " AND ".join([*conditions, unpublishable])
        sites.append(
            UnpublishableSite(
                table=table.name,
                column=out,
                source=f"{owner}.{src.removeprefix(prefix)}",
                election=partials[src],
                column_dropped=False,
                count_parts=(f"SELECT COUNT(*) FROM {from_sql} WHERE {where}",),
            )
        )
    return tuple(sites)


def build_junction_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    table: "SourceJunctionTablePlan",
    anchor: "EffectiveAnchor",
) -> str:
    """The `junction` render: one row per membership interval.

    Carried over from the current junction render in shape (faithful membership
    relation, wallclock `joined_at` / `left_at` with open intervals NULL, member ids in
    the target kind's elected surface per row, owner and member ids translated
    sites through the shared edge render) — now projection-aware: renders exactly
    `table.columns` (the owner column always present; a member pair's two columns
    project independently; per-row election resolution consults the member kind
    internally even when `<f>_kind` is omitted). A projected `member__<f>__kind`
    column's value renders through `build_kind_label_expr(table.kind_labels)` — identity
    fall-through, byte-identical passthrough when no labels are declared. When
    `table.where` has owner entries, the membership rows' owner `record_id` is
    semi-joined against `build_selection_spine_sql(table.owner_kind, …)` (doc § The
    parent lookup) — no owner attribute projects, only membership; its element and
    member entries narrow the membership rows themselves (`membership_row_conditions`,
    row-predicates.md); under `table.where_matches_no_row`
    the render yields no row. A windowed export runs this same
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
    from_sql, conditions = _junction_from_and_conditions(sidecar, fork_path, table)
    edge_renders = _edge_renders(
        sidecar, fork_path, table.edge_surfaces, _JUNCTION_ALIAS, cell_sites=False
    )

    render_map = dict(table.render)
    select_parts: list[str] = []
    for src, out in table.columns:
        if src in edge_renders:
            select_parts.append(f'{edge_renders[src].expr} AS "{out}"')
        elif src in render_map and not isinstance(render_map[src], str):
            select_parts.append(
                _render_elected_column(
                    f'"_mem"."{src}"',
                    out,
                    src,
                    render_map[src],
                    anchor,
                    table.name,
                    sidecar,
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
    where_clause = f" WHERE {' AND '.join(conditions)}" if conditions else ""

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

    sql = (
        f"SELECT {select_list} FROM {from_sql}{_edge_joins_sql(edge_renders)}"
        f"{where_clause}"
        f" ORDER BY {', '.join(order_terms)}"
    )
    return matching_no_row_sql(sql) if table.where_matches_no_row else sql
