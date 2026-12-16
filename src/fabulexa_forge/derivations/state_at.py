"""State-at derivation: point-in-time row reconstruction, two entry points.

Canonical relation: one row per record of a kind, reconstructed from history and
records__<kind>. Models on the shipped row_state_events.py fold — same layer
contract, same `is True` tracked/current-value partition, same codec-VARCHAR
after-image rule — but reconstructs one row per record rather than one row per
state-change event. Designed here because snapshot delivery (Unit 3) is its first
consumer, not as scaffolding.

Two entry points share the fold: build_state_at_sql reconstructs at a single
constant horizon (a created-time row filter, horizon-rendered lifecycle, as-of
property values strictly before the horizon, the row's own cells at a horizon
past the tape's end); build_state_at_end_sql reconstructs at the tape's end
(every record, spine lifecycle verbatim, every property the row's own records
cell) — no horizon parameter, no horizon predicate, so composing it over a
truncated base relation bounds the answer at the truncation. The tape's end
is the sole branch's slice_at (docs/architecture/derivations.md § The tape's
end and reconciliation): past it the records cells, not `history`, are
authoritative.

Layer-direction invariant: imports only the reader, fabulexa_forge.errors, and
stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge._sql import sql_literal
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.derivations.properties import (
    build_history_asof_join,
    fold_property_exprs,
    has_presentation_id,
    partition_properties,
    selected_property_columns,
)
from fabulexa_forge.derivations.row_state_events import resolve_record_identity
from fabulexa_forge.reader.records_columns import PROP_PREFIX, REF_INDEX_PREFIX

#: The fixed canonical prefix columns for state-at reconstruction. presentation_id
#: (when the kind carries it) and prop__<p> columns follow this prefix, per
#: build_state_at_sql's documented column order.
STATE_AT_COLUMNS: tuple[str, ...] = (
    "record_id",
    "created_sim_time",
    "active",
    "deactivated_at",
)


def _build_tracked_prop_join(
    fork_path: str,
    kind: str,
    prop: str,
    horizon_ns: int,
) -> tuple[str, str]:
    """Build the LEFT JOIN resolving a tracked prop's most-recent as-of value.

    Thin wrapper over the shared `build_history_asof_join` (properties.py)
    at an exclusive horizon (only rows strictly before horizon_ns are ranked).

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        prop: The tracked property name (without prop__ prefix).
        horizon_ns: The exclusive reconstruction horizon in sim-time ns.

    Returns:
        A 2-tuple (join_sql, value_expr): the LEFT JOIN clause (leading space,
        bound to a per-property alias) and the VARCHAR value expression to select
        for this property's as-of value.
    """
    return build_history_asof_join(
        fork_path, kind, prop, f"_h_{prop}", horizon_ns, inclusive=False
    )


def _resolve_kind_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
) -> tuple[str, tuple["ColumnSpec", ...], set[str], bool]:
    """Resolve records__<kind> columns and the tracked/current property partition.

    Shared setup for both state-at builders: validates the kind and every selected
    property against the sidecar.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind to reconstruct.
        properties: The selected property names (bare).

    Returns:
        A 4-tuple (table_name, cols, tracked_set, has_pid).

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A selected property has no prop__<property> column on the kind.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent
    tracked_props, _current_props = partition_properties(sidecar, kind, properties)
    tracked_set = set(tracked_props)
    has_pid = has_presentation_id(sidecar, kind)
    return table_name, cols, tracked_set, has_pid


def _build_prop_select_and_joins(
    fork_path: str,
    kind: str,
    cols: tuple["ColumnSpec", ...],
    properties: frozenset[str],
    tracked_set: set[str],
    history_horizon_ns: int | None,
    *,
    index_cells: bool,
) -> tuple[list[str], list[str]]:
    """Build the property SELECT expressions and their supporting JOINs.

    Shared between build_state_at_sql and build_state_at_end_sql: iterates
    records__<kind> columns in sidecar declaration order, emitting a tracked
    property's as-of JOIN at history_horizon_ns (none when it is None: the
    tape's end, where every property reads the row's own cell, cast as an
    untracked one is) and each selected property's fold columns
    (fold_property_exprs: prop__<p>, plus ref_kind__<p> after an any-kind
    reference), then, under `index_cells`, a reference property's
    `ref_index__<p>` cell verbatim from the row's own records row.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        cols: records__<kind> columns in sidecar declaration order.
        properties: The selected property names (bare).
        tracked_set: The subset of properties that are history-tracked.
        history_horizon_ns: The exclusive horizon tracked properties read
            `history` at, or None for the tape's end (they read their cells).
        index_cells: Whether each selected reference property's
            `ref_index__<p>` cell follows its fold columns.

    Returns:
        A 2-tuple (select_parts, joins): the property SELECT expressions in
        column order, and their supporting LEFT JOIN clauses.
    """
    select_parts: list[str] = []
    joins: list[str] = []
    for col in selected_property_columns(cols, properties):
        prop = col.name[len(PROP_PREFIX) :]
        tracked_value_expr: str | None = None
        if history_horizon_ns is not None and prop in tracked_set:
            join_sql, tracked_value_expr = _build_tracked_prop_join(
                fork_path, kind, prop, history_horizon_ns
            )
            joins.append(join_sql)
        select_parts.extend(
            f'{expr} AS "{name}"'
            for expr, name in fold_property_exprs(col, tracked_value_expr)
        )
        if index_cells and (
            col.references is not None or col.references_kind_column is not None
        ):
            select_parts.append(f'"_rec"."{REF_INDEX_PREFIX}{prop}"')
    return select_parts, joins


def build_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
    *,
    ordered: bool,
    record_identity: tuple[str, ...],
) -> str:
    """Build the canonical state-at SELECT for one kind at a single horizon.

    One row per record of the kind created strictly before the (exclusive) horizon,
    reconstructed from every event with sim_time < horizon_ns. Columns are
    STATE_AT_COLUMNS (record_id, created_sim_time, active, deactivated_at — the
    latter two horizon-rendered, raw ns), plus presentation_id when the kind
    carries it, plus record_identity's columns, plus one prop__<p> per selected
    property in sidecar
    column-declaration order: history-tracked properties as the most-recent
    history.value strictly before the horizon (codec VARCHAR; NULL when none is at
    or before), untracked properties as the current records value (the declared
    temporally-constant exception) cast to codec VARCHAR. An any-kind reference
    (a column carrying `references_kind_column`) is followed by ref_kind__<p>:
    beside an untracked sibling the records prop__<p> and kind values verbatim
    (VARCHAR); beside a tracked one the as-of history value split at its first
    colon (split_any_kind_history_value) — the id in prop__<p>, the kind in
    ref_kind__<p>, both NULL for a NULL value; one with no colon is an id of
    the column's sole declared kind (kind NULL when it declares several). A
    fixed reference is one column. No fold column reads ref_index__, and origin and
    origin_number only through record_identity. The history_tracked
    partition applies the `is True` convention: a flag of exactly True is type-2
    (history-tracked); False or None is type-1 (current-value). Under
    `ordered`, ordered by (created_sim_time, record_id). Reads history and
    records__<kind>, filtered to fork_path. Values are raw; wallclock
    rendering and type casts beyond the codec-VARCHAR after-image rule are the
    mode's representation.

    The tape's-end rule (design doc § Mechanism 3, Snapshots): when
    horizon_ns exceeds the sole branch's slice_at (read from `sidecar`), every
    selected history-tracked property reads the row's own records cell (cast
    to codec VARCHAR, as an untracked one does; an any-kind pair verbatim) and
    composes no history join. At a horizon at or below slice_at the text is
    byte-identical to the builder's before this rule. Reading the bound from
    the sidecar is safe under a truncation: a horizon past a truncation at
    T < slice_at never arises (horizon <= T + 1 <= slice_at), and at
    T >= slice_at the presentation is the identity.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind to reconstruct.
        properties: The selected property names (bare), of either class; may be
            empty (identity + lifecycle only).
        horizon_ns: The exclusive reconstruction horizon in sim-time ns; >= 0.
        ordered: True returns the statement with its declared `ORDER BY`,
            byte-identical to the builder's text before this option existed;
            False returns the same statement without its trailing `ORDER BY`,
            for a caller that states the order at its own outermost `SELECT`.
            Required: every caller states it.
        record_identity: Identity columns carried verbatim (raw type, not cast)
            from the row's records row after deactivated_at and presentation_id
            (when minted) and before the prop__ columns, in contract order
            whatever the order given; a subset of RECORD_IDENTITY_COLUMNS each
            declared by records__<kind>. () is byte-identical to the fold before
            this parameter. Required: every caller states it.

    Returns:
        A complete SELECT producing STATE_AT_COLUMNS (plus presentation_id
        when present, plus record_identity's columns, plus one prop__<p> per
        selected property, each any-kind one followed by its ref_kind__<p>);
        under `ordered`, ordered by (created_sim_time, record_id).

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A selected property has no prop__<property> column on the
            kind; record_identity names a column outside RECORD_IDENTITY_COLUMNS,
            or one records__<kind> does not declare.
    """
    table_name, cols, tracked_set, has_pid = _resolve_kind_columns(
        sidecar, kind, properties
    )
    identity_columns = resolve_record_identity(kind, cols, record_identity)

    fp_lit = sql_literal(fork_path)

    select_parts: list[str] = [
        '"_rec"."record_id"',
        '"_rec"."created_sim_time"',
        (
            'CASE WHEN "_rec"."deactivated_at" IS NOT NULL'
            f' AND "_rec"."deactivated_at" < {horizon_ns}'
            ' THEN FALSE ELSE TRUE END AS "active"'
        ),
        (
            'CASE WHEN "_rec"."deactivated_at" IS NOT NULL'
            f' AND "_rec"."deactivated_at" < {horizon_ns}'
            ' THEN "_rec"."deactivated_at" ELSE NULL END AS "deactivated_at"'
        ),
    ]

    if has_pid:
        select_parts.append(
            'CAST("_rec"."presentation_id" AS VARCHAR) AS "presentation_id"'
        )
    select_parts.extend(f'"_rec"."{name}"' for name in identity_columns)

    history_horizon_ns = (
        None if horizon_ns > branch_slice_at(sidecar, fork_path) else horizon_ns
    )
    prop_select_parts, joins = _build_prop_select_and_joins(
        fork_path,
        kind,
        cols,
        properties,
        tracked_set,
        history_horizon_ns,
        index_cells=False,
    )
    select_parts.extend(prop_select_parts)

    select_sql = ", ".join(select_parts)
    joins_sql = "".join(joins)

    statement = (
        f"SELECT {select_sql}"
        f' FROM "{table_name}" AS "_rec"'
        f"{joins_sql}"
        f' WHERE "_rec"."fork_path" = {fp_lit}'
        f' AND "_rec"."created_sim_time" < {horizon_ns}'
    )
    if not ordered:
        return statement
    return f'{statement} ORDER BY "_rec"."created_sim_time", "_rec"."record_id"'


def build_state_at_end_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    *,
    record_identity: tuple[str, ...],
    index_cells: bool,
) -> str:
    """Build the canonical end-of-tape state SELECT for one kind.

    The state-at resident's additive second entry point: the same canonical
    relation as build_state_at_sql with no horizon — no created-time row filter
    (every record of the kind), active / deactivated_at from the spine verbatim,
    every selected property, tracked or not, at the row's own records cell
    (design doc § Mechanism 3, Snapshots: the tape's end reads the cells). No
    history join remains, so a tracked column with no series (renamed by
    `schema_drift`) reads its cell, and a duplicated record's copies each read
    their own. Columns — the any-kind
    ref_kind__<p> pair included — and declared ORDER BY are exactly as the
    horizoned builder emits them. "The tape's end"
    is structural: the SQL carries no horizon predicate, so composing this relation
    over truncated base relations bounds it at the truncation position with no
    horizon ever computed. Composed over a truncated tape at T < slice_at it
    reads the presenter's cells, which are the history as-of values at T by
    construction. Equivalence contract: equal to build_state_at_sql at any
    horizon_ns strictly beyond every history and lifecycle instant of the
    composed relations. Total over structurally-conformant input.

    Two opt-in projections of the row's own records cells: `record_identity`
    (the same allowed subset and placement as build_state_at_sql's:
    `record_index`, `origin`, `origin_number`, after `presentation_id`) and
    `index_cells` (each selected reference property's `ref_index__<p>` cell,
    verbatim, after its `prop__<p>` — after `ref_kind__<p>` for an any-kind
    pair). Both are cells of the row, so a duplicated record's copies each
    carry their own. The horizoned entry point gains neither cell
    projection: a `ref_index__` cell is the tape's end's statement (the
    design's cell site), wrong before it.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind to reconstruct.
        properties: Selected bare property names; may be empty (identity +
            lifecycle only).
        record_identity: Identity columns carried verbatim (raw type) from the
            row's records row, as build_state_at_sql's; () adds none.
        index_cells: Whether each selected reference property's
            `ref_index__<p>` cell (raw BIGINT) follows its fold columns.

    Returns:
        A complete, deterministic SELECT producing STATE_AT_COLUMNS plus
        presentation_id when present, record_identity's columns and the
        selected property columns (each reference's `ref_index__<p>` after
        them under `index_cells`).

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A selected property resolves to no prop__ column;
            record_identity names a column outside RECORD_IDENTITY_COLUMNS,
            or one records__<kind> does not declare.
    """
    table_name, cols, tracked_set, has_pid = _resolve_kind_columns(
        sidecar, kind, properties
    )
    identity_columns = resolve_record_identity(kind, cols, record_identity)

    fp_lit = sql_literal(fork_path)

    select_parts: list[str] = [
        '"_rec"."record_id"',
        '"_rec"."created_sim_time"',
        '"_rec"."active"',
        '"_rec"."deactivated_at"',
    ]

    if has_pid:
        select_parts.append(
            'CAST("_rec"."presentation_id" AS VARCHAR) AS "presentation_id"'
        )
    select_parts.extend(f'"_rec"."{name}"' for name in identity_columns)

    prop_select_parts, joins = _build_prop_select_and_joins(
        fork_path, kind, cols, properties, tracked_set, None, index_cells=index_cells
    )
    select_parts.extend(prop_select_parts)

    select_sql = ", ".join(select_parts)
    joins_sql = "".join(joins)

    return (
        f"SELECT {select_sql}"
        f' FROM "{table_name}" AS "_rec"'
        f"{joins_sql}"
        f' WHERE "_rec"."fork_path" = {fp_lit}'
        f' ORDER BY "_rec"."created_sim_time", "_rec"."record_id"'
    )
