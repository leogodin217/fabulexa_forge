"""Base-mode render SQL: state-at composition, horizon selection, anchor-or-raw-ns
lifecycle rendering, cast-back to sidecar types, rename projection, election
joins, and record-index key joins.

`build_base_render_sql` composes the shipped state-at derivation verbatim —
`build_state_at_end_sql` at the tape's end (`horizon_ns is None`),
`build_state_at_sql` at an exclusive horizon otherwise — then wraps the raw
state-at relation with base's own presentation: `created_sim_time` /
`deactivated_at` render wallclock through the shared anchor renderer (raw
sim-time ns when `anchor` is None, since `render_anchor_temporal_expr`
already handles that case); `presentation_id` and `prop__<p>` columns CAST
back from the state-at codec VARCHAR to their sidecar-declared type, except a
`prop__<p>` column named in `spec.render`, which reads its elected typed
rendering (§ `_render_elected_column` — `date_parse` / `instant` / `decimal`
/ `json_precision`) instead; `record_id` / `active` pass through verbatim
(the state-at derivation's own native columns). `origin` / `origin_number`
read the origin relation — the distinct `(record_id, origin,
origin_number)` of the kind's records rows on the branch — LEFT JOINed on
`record_id` (one row per record, so the join adds no rows). It also composes
the record-index resident at the same horizon selection — once for the
kind's own self key, once per declared target of each `spec.reference_keys`
entry for its edge key (an any-kind target's join also matching the row's
`ref_kind__<p>`) — and LEFT JOINs each onto the state-at spine: the self key
ahead of `id`, an edge key after its own `prop__<p>` (and `ref_kind__<p>`)
output column. A non-`record_id` election adds further joins onto the same
spine (§ `_key_join_clauses`): the presentation-key resident for a
`presentation_id` self election or a `presentation_id` target. Every column
is projected under `spec.column_renames`. Base never uses the
compile-indirection (`base_relations`) wrapping.

Layer-direction invariant: imports the reader (the structural-temporal
surface at runtime; `Sidecar` TYPE_CHECKING only), the derivations layer (the
state-at derivation and `partition_properties`), the mode-neutral election
module (the record-index / presentation-key horizon-dispatch helpers
`_record_index_sql` / `_presentation_key_sql`, shared with source's renders —
doc § module placement), fabulexa_forge.anchor (`render_anchor_temporal_expr` — every
lifecycle instant renders through it, in the spec's resolved `render`
election), fabulexa_forge._sql (`render_date_parse_expr` /
`render_decimal_expr` / `render_json_precision_expr` — the three typed-
election authorities `_render_elected_column` dispatches to, the one
dispatch every render composes), config.models (the `RenderElection` typed-
election classes — `DateParseElection` / `InstantElection` /
`DecimalElection` / `JsonPrecisionElection` — imported at runtime for the
render-map form dispatch; `RenderElection` TYPE_CHECKING only), the sibling
base.plan module (`ORIGIN_COLUMNS` / `_self_identity` at runtime; `BaseTableSpec` /
`ReferenceKey` TYPE_CHECKING only), and stdlib. Never imports
exporters.dimensional.*, exporters.source.*, or exporters.streaming.*.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import KeySurface, RenderElection
    from fabulexa_forge.exporters.base.plan import BaseTableSpec, ReferenceKey
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import (
    _sql_literal,
    render_date_parse_expr,
    render_decimal_expr,
    render_json_precision_expr,
)
from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.config.models import (
    DateParseElection,
    DecimalElection,
    InstantElection,
    JsonPrecisionElection,
)
from fabulexa_forge.derivations.properties import partition_properties
from fabulexa_forge.derivations.state_at import (
    STATE_AT_COLUMNS,
    build_state_at_end_sql,
    build_state_at_sql,
)
from fabulexa_forge.exporters.base.plan import (
    ORIGIN_COLUMNS,
    REF_INDEX_PREFIX,
    _self_identity,
)
from fabulexa_forge.exporters.election import _presentation_key_sql, _record_index_sql
from fabulexa_forge.reader.records_columns import structural_instant_columns

#: The `records__<kind>` name prefix a base spec's kind is read against.
_RECORDS_PREFIX = "records__"

#: The bare property-name prefix on a records-category column.
_PROP_PREFIX = "prop__"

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


def _state_at_column_order(
    sidecar: "Sidecar", spec: "BaseTableSpec"
) -> tuple[str, ...]:
    """The state-at column identities `spec`'s table carries, in fixed
    emission order.

    The self identity (§ `plan._self_identity` — the elected surface's
    contract column name, absent under `record_index`), then
    `STATE_AT_COLUMNS[1:]`, then `presentation_id` when the kind carries it
    and it is not absorbed into the self slot, then `origin` and
    `origin_number`, then one `prop__<p>` per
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
    identities.extend(ORIGIN_COLUMNS)
    table_name = f"{_RECORDS_PREFIX}{spec.kind}"
    for col in sidecar.columns(table_name):
        if not col.name.startswith(_PROP_PREFIX):
            continue
        prop = col.name[len(_PROP_PREFIX) :]
        if prop in spec.properties:
            identities.append(col.name)
    return tuple(identities)


#: The self-key join's table alias (always-on record-index self key).
_SELF_KEY_ALIAS = "_key_self"

#: The self-value join's table alias (presentation-key self election only).
_SELF_PID_ALIAS = "_pid_self"

#: The origin relation's join alias.
_ORIGIN_ALIAS = "_origin"


def _edge_key_alias(property_name: str, target_position: int) -> str:
    """The join alias for one reference target's edge-key relation.

    Args:
        property_name: The bare reference property name.
        target_position: The target's position in `ReferenceKey.target_kinds`.

    Returns:
        A per-(property, target) alias, unique among a table's joins.
    """
    return f"_key_edge__{property_name}__{target_position}"


def _edge_value_alias(property_name: str, target_position: int) -> str:
    """The join alias for one reference target's elected edge-value relation.

    Args:
        property_name: The bare reference property name.
        target_position: The target's position in `ReferenceKey.target_kinds`.

    Returns:
        A per-(property, target) alias, unique among a table's joins.
    """
    return f"_value_edge__{property_name}__{target_position}"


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
        f' WHERE "fork_path" = {_sql_literal(fork_path)}'
    )


def _edge_join_condition(rk: "ReferenceKey", alias: str, target_kind: str) -> str:
    """The ON condition joining one reference target's relation to the spine.

    Args:
        rk: The resolved reference key.
        alias: The joined relation's alias.
        target_kind: The declared target the relation belongs to.

    Returns:
        The row's `prop__<p>` equal to the relation's `record_id` and, for an
        any-kind reference, the row's `ref_kind__<p>` naming `target_kind` —
        one relation row at most per spine row.
    """
    condition = f'"_base"."{_PROP_PREFIX}{rk.property_name}" = "{alias}"."record_id"'
    if rk.kind_column is not None:
        condition += f' AND "_base"."{rk.kind_column}" = {_sql_literal(target_kind)}'
    return condition


def _reference_join_clauses(
    sidecar: "Sidecar",
    fork_path: str,
    rk: "ReferenceKey",
    horizon_ns: int | None,
) -> list[str]:
    """The LEFT JOIN clauses one reference key's render needs.

    Per declared target, in `target_kinds` order: its record-index relation
    (always — the key, and a record_index row's value), then its
    presentation-key relation when that target elects presentation_id.
    Every declared target joins, whether or not `exclude` drops its table.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        rk: The resolved reference key.
        horizon_ns: The render's horizon selection.

    Returns:
        The clauses, none for an empty `target_kinds`.
    """
    clauses: list[str] = []
    for position, (target_kind, surface) in enumerate(rk.per_kind_surfaces):
        key_alias = _edge_key_alias(rk.property_name, position)
        key_sql = _record_index_sql(sidecar, fork_path, target_kind, horizon_ns)
        clauses.append(
            f'LEFT JOIN ({key_sql}) AS "{key_alias}"'
            f" ON {_edge_join_condition(rk, key_alias, target_kind)}"
        )
        if surface == "presentation_id":
            value_alias = _edge_value_alias(rk.property_name, position)
            value_sql = _presentation_key_sql(
                sidecar, fork_path, target_kind, horizon_ns
            )
            clauses.append(
                f'LEFT JOIN ({value_sql}) AS "{value_alias}"'
                f" ON {_edge_join_condition(rk, value_alias, target_kind)}"
            )
    return clauses


def _key_join_clauses(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> str:
    """Build the LEFT JOIN clauses onto the record-index resident, the origin
    relation and, under a non-`record_id` election, the elected-surface
    relations: the kind's own self-key relation (always), the self-value
    relation (`presentation_id` self election only), the origin relation,
    then per `spec.reference_keys` entry its targets' relations
    (§ `_reference_join_clauses`).

    Each join is keyed one-to-one against a spine row — the self key and
    the origin relation on `record_id`, an edge relation on the
    horizon-reconstructed `prop__<p>` value (both sides VARCHAR, no cast)
    plus, for an any-kind reference, its `ref_kind__<p>` — so key resolution
    never fans the spine's row set out (invariant 7).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.

    Returns:
        The SQL fragment joining `"_base"` to every relation this table's
        render needs.
    """
    self_sql = _record_index_sql(sidecar, fork_path, spec.kind, horizon_ns)
    clauses = [
        f'LEFT JOIN ({self_sql}) AS "{_SELF_KEY_ALIAS}"'
        f' ON "_base"."record_id" = "{_SELF_KEY_ALIAS}"."record_id"'
    ]
    if spec.identity_surface == "presentation_id":
        self_pid_sql = _presentation_key_sql(sidecar, fork_path, spec.kind, horizon_ns)
        clauses.append(
            f'LEFT JOIN ({self_pid_sql}) AS "{_SELF_PID_ALIAS}"'
            f' ON "_base"."record_id" = "{_SELF_PID_ALIAS}"."record_id"'
        )
    clauses.append(
        f"LEFT JOIN ({_origin_relation_sql(fork_path, spec.kind)})"
        f' AS "{_ORIGIN_ALIAS}"'
        f' ON "_base"."record_id" = "{_ORIGIN_ALIAS}"."record_id"'
    )
    for rk in spec.reference_keys:
        clauses.extend(_reference_join_clauses(sidecar, fork_path, rk, horizon_ns))
    return " ".join(clauses)


def _reference_keys_by_property(
    spec: "BaseTableSpec",
) -> dict[str, "ReferenceKey"]:
    """Index `spec.reference_keys` by their bare property name.

    Args:
        spec: The resolved per-kind flat-output shape.

    Returns:
        {bare property name -> ReferenceKey}, for the render loop to look up
        an edge key immediately after emitting its `prop__<p>` column.
    """
    return {rk.property_name: rk for rk in spec.reference_keys}


def _target_value_expr(rk: "ReferenceKey", position: int, surface: "KeySurface") -> str:
    """One declared target's elected `prop__<p>` value, cast to the rendered type.

    Args:
        rk: The resolved reference key.
        position: The target's position in `rk.per_kind_surfaces`.
        surface: The target's elected surface.

    Returns:
        The id verbatim under record_id, the joined `presentation_id` under
        presentation_id, the joined key under record_index (digit-rendered
        when `rk.rendered_type` is VARCHAR) — each CAST to
        `rk.rendered_type`.
    """
    if surface == "record_id":
        source = f'"_base"."{_PROP_PREFIX}{rk.property_name}"'
    elif surface == "presentation_id":
        source = f'"{_edge_value_alias(rk.property_name, position)}"."presentation_id"'
    else:
        source = f'"{_edge_key_alias(rk.property_name, position)}"."record_index"'
    return f"CAST({source} AS {rk.rendered_type})"


def _render_reference_value(rk: "ReferenceKey", out: str) -> str:
    """Render one surviving `prop__<p>` reference column's SELECT expression.

    A fixed reference renders its one target's elected surface. An any-kind
    reference renders, per row, the surface of the target its
    `ref_kind__<p>` names; a row naming a kind outside the declared targets
    (none, for an empty `references_kinds`) renders its id verbatim when the
    column is VARCHAR, and NULL when the plan-fixed type cannot hold it.

    Args:
        rk: The resolved reference key.
        out: The output column name.

    Returns:
        The SELECT-list fragment, cast to `rk.rendered_type`, ending in
        `AS "<out>"`.
    """
    if rk.kind_column is None:
        ((_, surface),) = rk.per_kind_surfaces
        return f'{_target_value_expr(rk, 0, surface)} AS "{out}"'
    verbatim = f'CAST("_base"."{_PROP_PREFIX}{rk.property_name}" AS {rk.rendered_type})'
    if not rk.per_kind_surfaces:
        return f'{verbatim} AS "{out}"'
    branches = " ".join(
        f"WHEN {_sql_literal(target_kind)}"
        f" THEN {_target_value_expr(rk, position, surface)}"
        for position, (target_kind, surface) in enumerate(rk.per_kind_surfaces)
    )
    undeclared = verbatim if rk.rendered_type == "VARCHAR" else "NULL"
    return (
        f'CASE "_base"."{rk.kind_column}" {branches} ELSE {undeclared} END AS "{out}"'
    )


def _edge_key_expr(rk: "ReferenceKey") -> str:
    """One reference key's `<p>_key` expression.

    Args:
        rk: The resolved reference key.

    Returns:
        The joined target's `record_index` — the first non-NULL across the
        declared targets' relations, at most one of which matches a row —
        or a typed NULL BIGINT for an empty `target_kinds`.
    """
    if not rk.target_kinds:
        return "CAST(NULL AS BIGINT)"
    keys = [
        f'"{_edge_key_alias(rk.property_name, position)}"."record_index"'
        for position in range(len(rk.target_kinds))
    ]
    if len(keys) == 1:
        return keys[0]
    return f"COALESCE({', '.join(keys)})"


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
        qualified_source: The fully table-qualified source column SQL (the
            state-at codec-VARCHAR after-image).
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


def _seriesless_fill_exprs(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    horizon_ns: int | None,
) -> dict[str, str]:
    """A marked bundle's records-cell fill for tracked columns with no history series.

    A corrupt run can rename a tracked column away from its `history` series
    (`history` keeps the old property), so state-at's latest-history fill is
    NULL for every record although the column's records cell holds the value.
    At the tape's end on a marked bundle — a render with no horizon, or one
    past the sole branch's `slice_at` (a one-shot, a `slice_at` at or past
    the tape's end, or a drip window reaching it) — such a column reads its
    records cell, the value as of the emit's `slice_at`, when `history`
    carries no row of its `(kind, property)` series; at an earlier horizon it
    stays NULL. The cell is read one value per record, the least non-NULL in
    VARCHAR order over the record's rows (the tie rule), so a duplicated
    record never answers the lookup with two rows; DuckDB evaluates it
    whatever the `EXISTS` guard decides. The unmarked path is untouched: the
    marker is read only once
    some selected tracked column is not already known — from the sidecar's
    advisory `row_census`, when present — to have a series, and the series'
    absence is checked in SQL only on a marked bundle, so no unmarked export
    gains a read of `history`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's exclusive horizon, or None for the tape's end.

    Returns:
        `prop__<p>` identity -> the VARCHAR expression replacing its state-at
        value: the state-at value when the series has a row, else the
        records cell. Empty off a marked bundle's tape's-end render, or when
        every tracked column's series is in the census.
    """
    if horizon_ns is not None and horizon_ns <= sidecar.branches()[0].slice_at:
        return {}
    tracked, _current = partition_properties(sidecar, spec.kind, spec.properties)
    census = sidecar.row_census
    observed = census.history_series.get(spec.kind, {}) if census is not None else {}
    candidates = [prop for prop in tracked if prop not in observed]
    if not candidates or not sidecar.forge_corruption:
        return {}
    fp_lit = _sql_literal(fork_path)
    table = f"{_RECORDS_PREFIX}{spec.kind}"
    exprs: dict[str, str] = {}
    for prop in candidates:
        identity = f"{_PROP_PREFIX}{prop}"
        exprs[identity] = (
            'CASE WHEN EXISTS (SELECT 1 FROM "history"'
            f' WHERE "fork_path" = {fp_lit} AND "kind" = {_sql_literal(spec.kind)}'
            f' AND "property" = {_sql_literal(prop)})'
            f' THEN "_base"."{identity}"'
            f' ELSE (SELECT min(CAST("_cell"."{identity}" AS VARCHAR))'
            f' FROM "{table}" AS "_cell" WHERE "_cell"."fork_path" = {fp_lit}'
            ' AND "_cell"."record_id" = "_base"."record_id") END'
        )
    return exprs


def build_base_render_sql(
    sidecar: "Sidecar",
    fork_path: str,
    spec: "BaseTableSpec",
    anchor: "EffectiveAnchor | None",
    horizon_ns: int | None,
) -> str:
    """Render one `BaseTableSpec` to a complete, deterministic SELECT at a horizon.

    Base's counterpart to source's `build_snapshot_render_sql`. Composes the
    shipped state-at derivation verbatim — `build_state_at_end_sql(sidecar,
    fork_path, spec.kind, spec.properties)` when `horizon_ns is None` (the
    structural tape's end, current state), `build_state_at_sql(sidecar,
    fork_path, spec.kind, spec.properties, horizon_ns)` otherwise — then wraps
    the raw relation with base's own presentation: the lifecycle timestamps
    `created_sim_time` and `deactivated_at` render through
    `render_anchor_temporal_expr`, in `spec.render`'s elected rendering for
    that column (the mode-definitional default `timestamp` absent an entry),
    which already yields the raw sim-time column aliased when `anchor` is
    None (so base needs no conditional of its own — a None anchor with an
    explicit election is a caller bug, already refused at plan time by
    `TemporalRenderRequiresAnchor`); `prop__<p>` and `presentation_id` cast
    back from the state-at codec VARCHAR to their sidecar types (as source's
    snapshot render does), except a `prop__<p>` column named in
    `spec.render`, which reads its elected typed rendering
    (§ `_render_elected_column` — `date_parse` / `instant` / `decimal` /
    `json_precision`) instead, and a `prop__<p>` reference column, which
    reads, per row, the elected surface of the declared target the row
    names, typed by the rendered-type rule (§ `_render_reference_value` —
    takes priority over a `render` entry, mirroring source's precedent).
    `origin` / `origin_number` read the origin relation (one row per
    record) and an any-kind reference's `ref_kind__<p>` reads state-at's
    kind column, each cast to its sidecar type. Composes the record-index
    resident at the same horizon selection (invariant 3) and `LEFT JOIN`s
    it in: once for the kind's own self key (always), once per declared
    target of each `spec.reference_keys` entry for its always-on `<p>_key`
    (an any-kind key resolving in the relation of the kind the row's
    `ref_kind__<p>` names; NULL for a kind outside the targets, a typed NULL
    BIGINT for no target); under a non-`record_id` election it also joins
    the elected-surface relations spec's identity_surface and each target's
    surface resolve (§ `_key_join_clauses`). The self id-space
    slot follows the doc's self-column table: `record_id` (unchanged
    verbatim, ahead of `id`), `presentation_id` (the elected value in the id
    slot, the standalone payload column absorbed), or `record_index` (the
    slot dropped entirely — only `<kind>_key` ships). At the tape's end on a
    marked bundle, a tracked column with no `history` series reads its
    records cell (§ `_seriesless_fill_exprs`). Every column — key or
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

    Returns:
        A complete SELECT producing the flat table (self key, self id-space
        slot, lifecycle, `presentation_id` when carried, `origin`,
        `origin_number`, then per property `prop__<p>`, an any-kind
        reference's `ref_kind__<p>` and a reference's `<p>_key`), ordered by
        `(created_sim_time, record_id)` (raw, never a rendered timestamp).

    Raises:
        TableNotFoundError: `records__<kind>` or a reference's declared
            target's `records__<target_kind>` is absent (propagated from state-at,
            the record-index resident, or the presentation-key resident).
    """
    state_at_sql = (
        build_state_at_sql(
            sidecar,
            fork_path,
            spec.kind,
            spec.properties,
            horizon_ns,
            ordered=True,
            record_identity=(),
        )
        if horizon_ns is not None
        else build_state_at_end_sql(sidecar, fork_path, spec.kind, spec.properties)
    )
    col_types = _column_types(sidecar, f"{_RECORDS_PREFIX}{spec.kind}")
    identities = _state_at_column_order(sidecar, spec)
    reference_keys_by_property = _reference_keys_by_property(spec)
    render_map: dict[str, "RenderElection"] = dict(spec.render)
    seriesless = _seriesless_fill_exprs(sidecar, fork_path, spec, horizon_ns)

    self_key_out = spec.column_renames.get("record_index", "record_index")
    select_parts: list[str] = [
        f'"{_SELF_KEY_ALIAS}"."record_index" AS "{self_key_out}"'
    ]
    for identity in identities:
        out = spec.column_renames.get(identity, identity)
        qualified = seriesless.get(identity, f'"_base"."{identity}"')
        is_prop = identity.startswith(_PROP_PREFIX)
        prop = identity[len(_PROP_PREFIX) :] if is_prop else None
        rk = reference_keys_by_property.get(prop) if prop is not None else None
        is_elected_self = (
            identity == "presentation_id" and spec.identity_surface == "presentation_id"
        )

        if is_elected_self:
            select_parts.append(f'"{_SELF_PID_ALIAS}"."presentation_id" AS "{out}"')
        elif identity in _VERBATIM_COLUMNS:
            select_parts.append(f'{qualified} AS "{out}"')
        elif identity in ORIGIN_COLUMNS:
            select_parts.append(
                f'CAST("{_ORIGIN_ALIAS}"."{identity}" AS {col_types[identity]})'
                f' AS "{out}"'
            )
        elif identity in _WALLCLOCK_COLUMNS:
            render = render_map.get(identity, "timestamp")
            assert isinstance(render, str), (
                f"structural render key {identity!r} must be shorthand"
            )
            select_parts.append(
                render_anchor_temporal_expr(anchor, qualified, out, render)
            )
        elif rk is not None:
            # A dropped value column (every target elects record_index)
            # emits no SELECT part at all — the kind column and the
            # always-on `<p>_key` below are unaffected and still ship.
            if rk.value_column_shipped:
                select_parts.append(_render_reference_value(rk, out))
        elif identity in render_map:
            select_parts.append(
                _render_elected_column(
                    qualified,
                    out,
                    identity,
                    render_map[identity],
                    anchor,
                    spec.table_name,
                )
            )
        else:
            # presentation_id (standalone, non-elected) or a non-reference
            # prop__<p> payload column with no declared render entry: the
            # state-at derivation's value is codec VARCHAR; CAST back to the
            # sidecar type.
            select_parts.append(
                f'CAST({qualified} AS {col_types[identity]}) AS "{out}"'
            )

        if rk is not None:
            if rk.kind_column is not None:
                kind_out = spec.column_renames.get(rk.kind_column, rk.kind_column)
                select_parts.append(
                    f'CAST("_base"."{rk.kind_column}"'
                    f' AS {col_types[rk.kind_column]}) AS "{kind_out}"'
                )
            key_identity = f"{REF_INDEX_PREFIX}{rk.property_name}"
            key_out = spec.column_renames.get(key_identity, key_identity)
            select_parts.append(f'{_edge_key_expr(rk)} AS "{key_out}"')

    select_list = ", ".join(select_parts)
    key_joins_sql = _key_join_clauses(sidecar, fork_path, spec, horizon_ns)
    return (
        f'SELECT {select_list} FROM ({state_at_sql}) AS "_base" {key_joins_sql}'
        ' ORDER BY "_base"."created_sim_time", "_base"."record_id"'
    )
