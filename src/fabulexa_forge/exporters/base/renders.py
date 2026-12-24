"""Base-mode render SQL: state-at composition, horizon selection, anchor-or-raw-ns
lifecycle rendering, cast-back to sidecar types, rename projection, and every
reference column rendered by the shared edge render.

`build_base_render_sql` composes the shipped state-at derivation verbatim —
`build_state_at_end_sql` at the tape's end (`horizon_ns is None`),
`build_state_at_sql` at an exclusive horizon otherwise — then wraps the raw
state-at relation with base's own presentation: `created_sim_time` /
`deactivated_at` render wallclock through the shared anchor renderer (raw
sim-time ns when `anchor` is None, since `render_anchor_temporal_expr`
already handles that case); `presentation_id` and `prop__<p>` columns CAST
back from the state-at codec VARCHAR to their sidecar-declared type — a tracked
`prop__<p>` at a horizon is `history` text, read by `read_history_value`, so a
text the type cannot hold is NULL there — except a
`prop__<p>` column named in `spec.render`, which is that typed value in its
elected rendering (§ `_render_elected_column` — `date_parse` / `instant` /
`decimal` / `json_keys`); `record_id` / `active` pass through verbatim
(the state-at derivation's own native columns). `origin` / `origin_number`,
rendered only under `spec.include_origin`, read the origin relation — the
distinct `(record_id, origin, origin_number)` of the kind's records rows on
the branch — LEFT JOINed on `record_id` (one row per record, so the join adds
no rows). The self key
(ahead of `id`) and an elected self `presentation_id` read the row's own
cells, so a duplicated record's copies each keep their own. Each
`spec.reference_keys` entry's `prop__<p>` value and `<p>_key` render through
`exporters.edge_render.build_edge_render`: cell sites at the tape's end (the
row's own `ref_index__<p>` cell; a horizon past `slice_at` is the tape's
end), translated sites at a horizon (the target's
least key at the horizon, then at the tape's end, the recorded orphan key,
the id in a VARCHAR column, else NULL); `build_base_unrenderable_sites`
gives the columns whose rendering can reach NULL, for the
`reference-unrenderable` count, and `build_base_uncastable_sites` the typed
tracked columns a horizon reconstructs, for the `history-value-uncastable`
count. Every column is projected under
`spec.column_renames`. Base never uses the
compile-indirection (`base_relations`) wrapping.

Layer-direction invariant: imports the reader (the structural-temporal
surface at runtime; `Sidecar` TYPE_CHECKING only), the derivations layer (the
state-at derivation, `partition_properties` / `read_history_value`,
`typed_tracked_columns` and `branch_slice_at`), the mode-neutral edge
render module (`build_edge_render`, `EdgeRender`, `UnrenderableSite`) and
history notice module (`UncastableSite`, `unreadable_at_condition`),
fabulexa_forge.anchor (`render_anchor_temporal_expr` — every
lifecycle instant renders through it, in the spec's resolved `render`
election), fabulexa_forge._sql (`cast_to_declared_type` / `is_varchar_type`;
`render_date_parse_expr` / `render_decimal_expr` /
`render_json_keys_expr` — the three typed-
election authorities `_render_elected_column` dispatches to, the one
dispatch every render composes), config.models (the `RenderElection` typed-
election classes — `DateParseElection` / `InstantElection` /
`DecimalElection` / `JsonKeysElection` — imported at runtime for the
render-map form dispatch; `RenderElection` TYPE_CHECKING only), the sibling
base.plan module (`ORIGIN_COLUMNS` / `REF_INDEX_PREFIX` / `_self_identity` at
runtime; `BaseTableSpec` / `ReferenceKey` TYPE_CHECKING only), and stdlib. Never imports
exporters.dimensional.*, exporters.source.*, or exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import RenderElection
    from fabulexa_forge.exporters.base.plan import BaseTableSpec, ReferenceKey
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    cast_to_declared_type,
    is_varchar_type,
    records_render_order_by_sql,
    render_date_parse_expr,
    render_decimal_expr,
    render_json_keys_expr,
    sql_literal,
)
from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonKeysElection,
)
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.derivations.properties import (
    partition_properties,
    read_history_value,
)
from fabulexa_forge.derivations.state_at import (
    STATE_AT_COLUMNS,
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.derivations.unreadable_history import typed_tracked_columns
from fabulexa_forge.exporters.base.plan import (
    ORIGIN_COLUMNS,
    REF_INDEX_PREFIX,
    _self_identity,
)
from fabulexa_forge.exporters.edge_render import (
    EdgeRender,
    UnrenderableSite,
    build_edge_render,
)
from fabulexa_forge.exporters.history_notice import (
    UncastableSite,
    unreadable_at_condition,
)
from fabulexa_forge.reader.records_columns import structural_instant_columns

#: The `records__<kind>` name prefix a base spec's kind is read against.
_RECORDS_PREFIX = "records__"

#: The bare property-name prefix on a records-category column.
_PROP_PREFIX = "prop__"

#: The row's own records cells the spine carries for the self key.
_SELF_KEY_IDENTITY: tuple[str, ...] = ("record_index",)

#: State-at columns rendered verbatim — the derivation's own native
#: passthrough (`record_id`) or computed value (`active`); never wallclock,
#: never CAST back.
_VERBATIM_COLUMNS: frozenset[str] = frozenset({"record_id", "active"})

#: State-at columns rendered wallclock through the anchor renderer (or raw
#: sim-time ns, when `anchor` is None) — resolved through the reader's
#: structural-temporal surface. The state-at derivation never carries
#: `last_mutation_sim_time`, so this set's third member is inert here.
_WALLCLOCK_COLUMNS: frozenset[str] = frozenset(structural_instant_columns("records"))


def _column_types(sidecar: "Sidecar", table_name: str) -> dict[str, str]:
    """Map every column of `table_name` to its declared sidecar DuckDB type.

    Args:
        sidecar: The open emit's sidecar.
        table_name: A sidecar table name.

    Returns:
        {column name -> DuckDB type}, in no particular order.
    """
    return {col.name: col.type for col in sidecar.columns(table_name)}


def _history_identities(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> frozenset[str]:
    """The `prop__<p>` columns whose state-at value is reconstructed `history`
    text: the kind's tracked properties at a horizon, none at the tape's end
    (§ `_render_horizon`), where every column reads the row's own cell.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.

    Returns:
        The column names.
    """
    if _render_horizon(sidecar, fork_path, horizon_ns) is None:
        return frozenset()
    tracked, _ = partition_properties(sidecar, spec.kind, spec.properties)
    return frozenset(f"{_PROP_PREFIX}{prop}" for prop in tracked)


def _state_at_column_order(
    sidecar: "Sidecar", spec: "BaseTableSpec"
) -> tuple[str, ...]:
    """The state-at column identities `spec`'s table carries, in fixed
    emission order.

    The self identity (§ `plan._self_identity` — the elected surface's
    contract column name, absent under `record_index`), then
    `STATE_AT_COLUMNS[1:]`, then `presentation_id` when the kind carries it
    and it is not absorbed into the self slot, then `origin` and
    `origin_number` under `spec.include_origin`, then one `prop__<p>` per
    selected property in sidecar column-declaration order (`spec.properties`
    is an unordered frozenset; order is derived here, not stored on the
    plan). Unlike `plan._state_at_identities`'s validation-domain view, a
    reference property whose `prop__<p>` value column the election drops
    (`ReferenceKey.value_column_shipped=False`) stays in this order — the
    render loop visits its position to emit its `ref_kind__<p>` and the
    always-on `<p>_key`, just without a value SELECT part
    (§ `build_base_render_sql`).

    Args:
        sidecar: The open emit's sidecar.
        spec: The resolved per-kind flat-output shape.

    Returns:
        State-at column identities, in emission order.
    """
    identities: list[str] = []
    self_identity = _self_identity(spec.identity_surface)
    if self_identity is not None:
        identities.append(self_identity)
    identities.extend(STATE_AT_COLUMNS[1:])
    if spec.has_presentation_id and spec.identity_surface != "presentation_id":
        identities.append("presentation_id")
    if spec.include_origin:
        identities.extend(ORIGIN_COLUMNS)
    table_name = f"{_RECORDS_PREFIX}{spec.kind}"
    for col in sidecar.columns(table_name):
        if not col.name.startswith(_PROP_PREFIX):
            continue
        prop = col.name[len(_PROP_PREFIX) :]
        if prop in spec.properties:
            identities.append(col.name)
    return tuple(identities)


#: The origin relation's join alias.
_ORIGIN_ALIAS = "_origin"


def _origin_relation_sql(fork_path: str, kind: str) -> str:
    """The origin relation: one `(record_id, origin, origin_number)` per record.

    `DISTINCT` over creation-constant identity columns, so a duplicated row's
    copies collapse and the join onto the spine adds no rows. Reads
    `records__<kind>` by bare name, so it composes under the truncated tape's
    shadow wrap.

    Args:
        fork_path: The sole branch.
        kind: The records kind.

    Returns:
        A SELECT of `record_id`, `origin`, `origin_number` on the branch.
    """
    return (
        'SELECT DISTINCT "record_id", "origin", "origin_number"'
        f' FROM "{_RECORDS_PREFIX}{kind}"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
    )


def _render_horizon(
    sidecar: "Sidecar", fork_path: str, horizon_ns: int | None
) -> int | None:
    """The horizon base reads at: a horizon past `slice_at` is the tape's end.

    Design doc § Mechanism 3, Snapshots: past the sole branch's `slice_at`
    the records cells, not `history`, are authoritative, and every reference
    is a cell site, exactly as with no horizon.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        horizon_ns: The render's horizon selection.

    Returns:
        None when `horizon_ns` is None or exceeds the branch's `slice_at`;
        otherwise `horizon_ns`.
    """
    if horizon_ns is None or horizon_ns > branch_slice_at(sidecar, fork_path):
        return None
    return horizon_ns


@dataclass(frozen=True)
class _ReferenceRender:
    """One reference key's two rendered columns.

    Attributes:
        rk: The resolved reference key.
        value: The `prop__<p>` value column's render; None when the election
            drops the value column.
        key: The always-on `<p>_key` column's render.
    """

    rk: "ReferenceKey"
    value: EdgeRender | None
    key: EdgeRender


def _reference_render(
    sidecar: "Sidecar",
    fork_path: str,
    rk: "ReferenceKey",
    horizon_ns: int | None,
) -> _ReferenceRender:
    """Render one reference key's value and key columns by the shared rule.

    At the tape's end (`horizon_ns` None, or past `slice_at`:
    § `_render_horizon`) both are cell sites over the row's own `prop__<p>` /
    `ref_kind__<p>` / `ref_index__<p>` cells; at a horizon at or below
    `slice_at` both are translated sites. The value column takes each target's elected
    surface in `rk.rendered_type`; `<p>_key` takes `record_index` for every
    target, in BIGINT.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        rk: The resolved reference key.
        horizon_ns: The render's horizon selection.

    Returns:
        The reference's renders.
    """
    horizon_ns = _render_horizon(sidecar, fork_path, horizon_ns)
    id_expr = f'"_base"."{_PROP_PREFIX}{rk.property_name}"'
    kind_expr = None if rk.kind_column is None else f'"_base"."{rk.kind_column}"'
    index_cell_expr = (
        f'"_base"."{REF_INDEX_PREFIX}{rk.property_name}"'
        if horizon_ns is None
        else None
    )
    value = (
        build_edge_render(
            sidecar,
            fork_path,
            rk.target_kinds,
            rk.value_surfaces,
            id_expr,
            kind_expr,
            index_cell_expr,
            horizon_ns,
            rk.rendered_type,
            f"_value_edge__{rk.property_name}",
        )
        if rk.value_column_shipped
        else None
    )
    key = build_edge_render(
        sidecar,
        fork_path,
        rk.target_kinds,
        rk.key_surfaces,
        id_expr,
        kind_expr,
        index_cell_expr,
        horizon_ns,
        "BIGINT",
        f"_key_edge__{rk.property_name}",
    )
    return _ReferenceRender(rk=rk, value=value, key=key)


def _reference_renders(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> dict[str, _ReferenceRender]:
    """Every reference key's renders, by bare property name.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.

    Returns:
        {bare property name -> its renders}, in `spec.reference_keys` order.
    """
    return {
        rk.property_name: _reference_render(sidecar, fork_path, rk, horizon_ns)
        for rk in spec.reference_keys
    }


def _render_joins(renders: "dict[str, _ReferenceRender]") -> list[str]:
    """Every edge render's LEFT JOIN clauses, value before key per reference.

    Args:
        renders: The table's reference renders.

    Returns:
        The clauses, in `spec.reference_keys` order.
    """
    return [
        join
        for render in renders.values()
        for edge in (render.value, render.key)
        if edge is not None
        for join in edge.joins
    ]


def _state_at_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> str:
    """The state-at spine base wraps, carrying the row's own key cells.

    `build_state_at_end_sql` at the tape's end (no horizon, or one past
    `slice_at`: § `_render_horizon`), with the row's own `record_index` and
    every reference's `ref_index__<p>` cell; `build_state_at_sql` at a
    horizon at or below `slice_at`, with the row's own `record_index`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.

    Returns:
        The spine SELECT.
    """
    horizon_ns = _render_horizon(sidecar, fork_path, horizon_ns)
    if horizon_ns is None:
        return build_state_at_end_sql(
            sidecar,
            fork_path,
            spec.kind,
            spec.properties,
            record_identity=_SELF_KEY_IDENTITY,
            index_cells=True,
        )
    return build_state_at_sql(
        sidecar,
        fork_path,
        spec.kind,
        spec.properties,
        horizon_ns,
        ordered=True,
        record_identity=_SELF_KEY_IDENTITY,
    )


def build_base_unrenderable_sites(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> tuple[UnrenderableSite, ...]:
    """The table's reference columns whose rendering can reach step 5.

    Recomputes the renders `build_base_render_sql` composes (pure functions
    of the same arguments, so the two cannot disagree): one site per
    non-VARCHAR reference column (`prop__<p>` then `<p>_key`, output order)
    whose `unrenderable` predicate is not the literal `FALSE`, counting the
    spine rows the predicate holds on.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.

    Returns:
        The sites, in output column order.
    """
    renders = _reference_renders(sidecar, fork_path, spec, horizon_ns)
    spine_sql = _state_at_relation_sql(sidecar, fork_path, spec, horizon_ns)
    sites: list[UnrenderableSite] = []
    for render in renders.values():
        rk = render.rk
        columns = (
            (render.value, f"{_PROP_PREFIX}{rk.property_name}", rk.value_surfaces),
            (render.key, f"{REF_INDEX_PREFIX}{rk.property_name}", rk.key_surfaces),
        )
        for edge, identity, surfaces in columns:
            if edge is None or edge.unrenderable == "FALSE":
                continue
            sites.append(
                UnrenderableSite(
                    table=spec.table_name,
                    column=spec.column_renames.get(identity, identity),
                    surfaces=surfaces,
                    target_kinds=rk.target_kinds,
                    column_type=edge.column_type,
                    count_parts=(
                        f'SELECT COUNT(*) FROM ({spine_sql}) AS "_base"'
                        f" {' '.join(edge.joins)} WHERE {edge.unrenderable}",
                    ),
                )
            )
    return tuple(sites)


def build_base_uncastable_sites(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> tuple[UncastableSite, ...]:
    """The table's columns that render a reconstructed, typed tracked property.

    One site per non-VARCHAR tracked `prop__<p>` column at a horizon, elected
    rendering or not, counting the spine rows whose record's `history` value
    there cannot be read; none at the tape's end (§ `_render_horizon`), where
    the column reads the row's own cell. A reference column renders its id
    text through the shared edge render and is no site.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.

    Returns:
        The sites, in output column order.

    Raises:
        SidecarStructureError: A column's declared type is not a type name.
    """
    horizon_ns = _render_horizon(sidecar, fork_path, horizon_ns)
    if horizon_ns is None:
        return ()
    typed = typed_tracked_columns(sidecar, spec.kind)
    references = {rk.property_name for rk in spec.reference_keys}
    spine_sql = _state_at_relation_sql(sidecar, fork_path, spec, horizon_ns)
    sites: list[UncastableSite] = []
    for identity in _state_at_column_order(sidecar, spec):
        col = typed.get(identity)
        prop = identity[len(_PROP_PREFIX) :]
        if col is None or prop in references:
            continue
        unreadable = unreadable_at_condition(
            sidecar, fork_path, spec.kind, prop, horizon_ns - 1, "_base"
        )
        sites.append(
            UncastableSite(
                table=spec.table_name,
                column=spec.column_renames.get(identity, identity),
                kind=spec.kind,
                property_name=prop,
                read_as=col.type,
                column_dropped=False,
                count_parts=(
                    f'SELECT COUNT(*) FROM ({spine_sql}) AS "_base" WHERE {unreadable}',
                ),
            )
        )
    return tuple(sites)


def _elected_source_sql(qualified: str, sql_type: str, *, is_history: bool) -> str:
    """The typed value an election renders, from the state-at codec VARCHAR.

    The same input every other mode hands the election: a DOUBLE and the text
    it is written as can round to different DECIMALs.

    Args:
        qualified: The fully table-qualified state-at column SQL.
        sql_type: The column's declared sidecar type.
        is_history: Whether the value is reconstructed `history` text
            (§ `_history_identities`), NULL where the type cannot hold it.

    Returns:
        A SQL expression of `sql_type`; `qualified` itself under VARCHAR.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    if is_history:
        return read_history_value(qualified, sql_type).expr
    if is_varchar_type(sql_type):
        return qualified
    return cast_to_declared_type(qualified, sql_type, try_cast=False)


def _render_elected_column(
    qualified_source: str,
    out: str,
    src: str,
    value: "RenderElection",
    anchor: "EffectiveAnchor | None",
    table_name: str,
) -> str:
    """Render one typed-election column's SQL fragment — the one dispatch
    every render composes for a `render`-map entry outside the bare
    shorthand form (a `prop__<p>` payload column).

    Args:
        qualified_source: The column's typed value SQL
            (§ `_elected_source_sql`).
        out: The resolved output column name.
        src: The source identity, for guard attribution (`column_label`).
        value: The elected typed election (never the bare shorthand form).
        anchor: The resolved wallclock anchor, or None — `instant` is the
            only form reaching this branch that reads it; a None anchor here
            is a caller bug, already refused at plan time by
            `TemporalRenderRequiresAnchor`.
        table_name: The output table name, for guard attribution.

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
    assert isinstance(value, JsonKeysElection), (
        f"unrecognized RenderElection form for {src!r}: {value!r}"
    )
    expr = render_json_keys_expr(
        qualified_source,
        value.json_keys.keep,
        value.json_keys.round or {},
        src,
        table_name,
    )
    return f'{expr} AS "{out}"'


def build_base_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    anchor: "EffectiveAnchor | None",
    horizon_ns: int | None,
    *,
    copied: bool,
) -> str:
    """Render one `BaseTableSpec` to a complete, deterministic SELECT at a horizon.

    Base's counterpart to source's `build_snapshot_render_sql`. Composes the
    shipped state-at derivation verbatim (§ `_state_at_relation_sql`) —
    `build_state_at_end_sql` with the row's own `record_index` and
    `ref_index__<p>` cells when `horizon_ns is None` (the structural tape's
    end, current state), `build_state_at_sql` with the row's own
    `record_index` otherwise — then wraps
    the raw relation with base's own presentation: the lifecycle timestamps
    `created_sim_time` and `deactivated_at` render through
    `render_anchor_temporal_expr`, in `spec.render`'s elected rendering for
    that column (the mode-definitional default `timestamp` absent an entry),
    which already yields the raw sim-time column aliased when `anchor` is
    None (so base needs no conditional of its own — a None anchor with an
    explicit election is a caller bug, already refused at plan time by
    `TemporalRenderRequiresAnchor`); `prop__<p>` and `presentation_id` cast
    back from the state-at codec VARCHAR to their sidecar types, a tracked
    `prop__<p>` at a horizon through `read_history_value` (NULL where the type
    cannot hold the `history` text), except a `prop__<p>` column named in
    `spec.render`, which is that typed value in its elected rendering
    (§ `_render_elected_column` — `date_parse` / `instant` / `decimal` /
    `json_keys`), and a `prop__<p>` reference column, which
    renders, per row, the elected surface of the declared target the row
    names, typed by the rendered-type rule (§ `_reference_render` — takes
    priority over a `render` entry, mirroring source's precedent).
    Under `spec.include_origin`, `origin` / `origin_number` read the origin
    relation (one row per record), joined only then; an any-kind
    reference's `ref_kind__<p>` reads state-at's kind column, each cast to
    its sidecar type. The self key `<kind>_key` is
    the row's own `record_index` cell. Each reference's always-on `<p>_key`
    renders in BIGINT under `record_index` for every target, and its
    `prop__<p>` under each target's elected surface, both through the shared
    edge render (§ `_reference_render`): the row's own cell at the tape's
    end, the translated order at a horizon. A horizon past the sole branch's
    `slice_at` is the tape's end (§ `_render_horizon`): every column, a
    tracked one with no `history` series included, reads the row's own
    records cell there. The self id-space slot follows
    the doc's self-column table: `record_id` (unchanged verbatim, ahead of
    `id`), `presentation_id` (the row's own cell in the id slot, the
    standalone payload column absorbed), or `record_index` (the slot dropped
    entirely — only `<kind>_key` ships). Every column — key or
    otherwise — is projected under `spec.column_renames`. Never uses the
    compile-indirection (`base_relations`) wrapping.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape from `build_base_plan`.
        anchor: The resolved effective anchor, or None to emit raw sim-time ns.
        horizon_ns: The exclusive reconstruction horizon — `T + 1` for
            `slice_at: T`, a window's `end_ns` under incremental — or None for
            the tape's end.
        copied: Whether `records__<spec.kind>` repeats a record_id on the
            branch (`record_id_repeats`): only then does the order carry the
            column tail.

    Returns:
        A complete SELECT producing the flat table (self key, self id-space
        slot, lifecycle, `presentation_id` when carried, `origin` and
        `origin_number` under `include_origin`, then per property
        `prop__<p>`, an any-kind reference's `ref_kind__<p>` and a
        reference's `<p>_key`), ordered by
        `(created_sim_time, record_id)` (raw, never a rendered timestamp),
        total alone where no record_id repeats; under `copied`, then every
        output column in output order, ASC NULLS FIRST
        (`records_render_order_by_sql`: a duplicated record's copies in one
        order whatever the records table's physical order).

    Raises:
        TableNotFoundError: `records__<kind>` or a reference's declared
            target's `records__<target_kind>` is absent (propagated from state-at,
            the record-index resident, or the presentation-key resident).
        SidecarStructureError: The marker's orphan keys are malformed, or a
            projected column's declared type or a target's `presentation_id`
            type is not a DuckDB type name.
    """
    state_at_sql = _state_at_relation_sql(sidecar, fork_path, spec, horizon_ns)
    col_types = _column_types(sidecar, f"{_RECORDS_PREFIX}{spec.kind}")
    history_identities = _history_identities(sidecar, fork_path, spec, horizon_ns)
    identities = _state_at_column_order(sidecar, spec)
    renders = _reference_renders(sidecar, fork_path, spec, horizon_ns)
    render_map: dict[str, "RenderElection"] = dict(spec.render)

    self_key_out = spec.column_renames.get("record_index", "record_index")
    select_parts: list[str] = [f'"_base"."record_index" AS "{self_key_out}"']
    for identity in identities:
        out = spec.column_renames.get(identity, identity)
        qualified = f'"_base"."{identity}"'
        is_prop = identity.startswith(_PROP_PREFIX)
        render = renders.get(identity[len(_PROP_PREFIX) :]) if is_prop else None

        if identity in _VERBATIM_COLUMNS:
            select_parts.append(f'{qualified} AS "{out}"')
        elif identity in ORIGIN_COLUMNS:
            origin_cell = cast_to_declared_type(
                f'"{_ORIGIN_ALIAS}"."{identity}"', col_types[identity], try_cast=False
            )
            select_parts.append(f'{origin_cell} AS "{out}"')
        elif identity in _WALLCLOCK_COLUMNS:
            instant_render = render_map.get(identity, "timestamp")
            assert isinstance(instant_render, str), (
                f"structural render key {identity!r} must be shorthand"
            )
            select_parts.append(
                render_anchor_temporal_expr(anchor, qualified, out, instant_render)
            )
        elif render is not None:
            # A dropped value column (every target elects record_index)
            # emits no SELECT part at all — the kind column and the
            # always-on `<p>_key` below are unaffected and still ship.
            if render.value is not None:
                select_parts.append(f'{render.value.expr} AS "{out}"')
        elif identity in render_map:
            source = _elected_source_sql(
                qualified,
                col_types[identity],
                is_history=identity in history_identities,
            )
            select_parts.append(
                _render_elected_column(
                    source,
                    out,
                    identity,
                    render_map[identity],
                    anchor,
                    spec.table_name,
                )
            )
        elif identity in history_identities:
            value = read_history_value(qualified, col_types[identity])
            select_parts.append(f'{value.expr} AS "{out}"')
        else:
            # presentation_id (standalone, or the elected self value in the id
            # slot — the row's own cell either way) or a non-reference
            # prop__<p> payload column read from its records cell, with no
            # declared render entry: the state-at derivation's value is codec
            # VARCHAR; CAST back to the sidecar type.
            cell = cast_to_declared_type(qualified, col_types[identity], try_cast=False)
            select_parts.append(f'{cell} AS "{out}"')

        if render is not None:
            rk = render.rk
            if rk.kind_column is not None:
                kind_out = spec.column_renames.get(rk.kind_column, rk.kind_column)
                kind_cell = cast_to_declared_type(
                    f'"_base"."{rk.kind_column}"',
                    col_types[rk.kind_column],
                    try_cast=False,
                )
                select_parts.append(f'{kind_cell} AS "{kind_out}"')
            key_identity = f"{REF_INDEX_PREFIX}{rk.property_name}"
            key_out = spec.column_renames.get(key_identity, key_identity)
            select_parts.append(f'{render.key.expr} AS "{key_out}"')

    select_list = ", ".join(select_parts)
    joins = _render_joins(renders)
    if spec.include_origin:
        joins.insert(
            0,
            f"LEFT JOIN ({_origin_relation_sql(fork_path, spec.kind)})"
            f' AS "{_ORIGIN_ALIAS}"'
            f' ON "_base"."record_id" = "{_ORIGIN_ALIAS}"."record_id"',
        )
    joins_sql = " ".join(joins)
    return (
        f'SELECT {select_list} FROM ({state_at_sql}) AS "_base" {joins_sql}'
        + records_render_order_by_sql(
            '"_base"."created_sim_time"',
            '"_base"."record_id"',
            len(select_parts) if copied else 0,
        )
    )
