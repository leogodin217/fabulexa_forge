"""Row-state-events fold derivation: history → per-record c/u/d event stream.

Canonical relation: one row per (record_id, sim_time) at which the record's
state changes — a 'c' at created_sim_time for every record, a 'u' at each later
distinct history sim_time of the selected history-tracked properties, and a 'd' at
deactivated_at when the record is deactivated. After-image columns reconstruct the
full row at the event sim_time. Ordered (event_sim_time, event_class, record_id).

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import _sql_literal
from fabulexa_forge.derivations.properties import (
    _validate_selected_properties,
    fold_property_column_names,
    fold_property_exprs,
    has_presentation_id,
    partition_properties,
    selected_property_columns,
)
from fabulexa_forge.reader.records_columns import PROP_PREFIX

#: The fixed canonical prefix columns for row-state-events.
#: 'op' is a SQL CASE recode of event_class (0→'c', 1→'u', 2→'d').
#: 'presentation_id' and prop__<p> columns follow when applicable.
ROW_STATE_EVENT_COLUMNS: tuple[str, ...] = (
    "record_id",
    "event_sim_time",
    "event_class",
    "op",
)

#: event_class value for a create event (genesis on created_sim_time).
EVENT_CLASS_CREATE: int = 0

#: event_class value for an update event (later history change point).
EVENT_CLASS_UPDATE: int = 1

#: event_class value for a delete event (deactivation at deactivated_at).
EVENT_CLASS_DELETE: int = 2


def resolve_stream_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
) -> list[str]:
    """The ordered carried-column names for a kind's after-image.

    The single rule the fold's SELECT ordering, the engine's after-image keying, and
    the Debezium value schema all follow, so the declared schema matches the rendered
    rows. A derivation-layer function: it takes a sidecar + bare kind + property set,
    never a config model, so the fold — which imports no config — calls it directly;
    the engine and the schema builder destructure their StreamKindSelection at the
    call site, the established convention.

    Args:
        sidecar: The open emit's sidecar (resolves the surrogate and prop__ columns).
        kind: The record kind.
        properties: The selected property names (bare).

    Returns:
        Column names in after-image order: 'record_id', then 'presentation_id' when
        the kind carries a surrogate, then one 'prop__<p>' per selected property in
        sidecar column-declaration order, followed by 'ref_kind__<p>' when the
        column carries `references_kind_column`. This is the single after-image column
        order; the engine's fold-row column list is ROW_STATE_EVENT_COLUMNS +
        this[1:], and the fold's SELECT emits its after-image columns in this order.

    Raises:
        TableNotFoundError: The kind has no records__<kind> table.
        ExportError: A selected property has no prop__<property> column on the kind.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent

    _validate_selected_properties(kind, cols, properties, label="stream kind")

    names: list[str] = ["record_id"]

    # presentation_id second, when the kind carries a surrogate
    if has_presentation_id(sidecar, kind):
        names.append("presentation_id")

    # prop__<p> columns in sidecar column-declaration order for selected
    # properties, each any-kind one followed by its ref_kind__<p>
    for col in selected_property_columns(cols, properties):
        names.extend(fold_property_column_names(col))

    return names


def fold_row_column_names(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
) -> list[str]:
    """The row-state-events fold's row column names, in emission order.

    ROW_STATE_EVENT_COLUMNS (the four fixed prefix columns) followed by
    resolve_stream_columns' after-image columns after its leading
    'record_id' (already covered by the prefix) — the single column-name
    list matching build_row_state_events_sql's SELECT order. Shared by every
    caller that must destructure a fold row by name (the streaming engine,
    the playback seam).

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.
        properties: The selected property names (bare), of either class.

    Returns:
        Ordered column names: 'record_id', 'event_sim_time', 'event_class',
        'op', then 'presentation_id' (when the kind carries one), then one
        'prop__<p>' per selected property in sidecar declaration order, each
        any-kind one followed by its 'ref_kind__<p>'.

    Raises:
        TableNotFoundError: The kind has no records__<kind> table.
        ExportError: A selected property has no prop__<property> column.
    """
    after_image = resolve_stream_columns(sidecar, kind, properties)
    # after_image[0] == 'record_id', which is already in ROW_STATE_EVENT_COLUMNS[0]
    return list(ROW_STATE_EVENT_COLUMNS) + after_image[1:]


def _build_fold_cte(
    fork_path: str,
    kind: str,
    tracked_props: list[str],
) -> str:
    """Build the _fold CTE: the event rows, each carrying its tracked after-image.

    One window pass: the kind's history rows for `tracked_props` are interleaved
    with the _events rows per record_id, ordered by time with a history row
    sorting before an event row at the same instant (the inclusive bound), and
    each property's latest value is carried forward under that single window —
    one sort, however many tracked properties. Each value is carried wrapped in
    a one-element list so a NULL history value is a non-NULL carry (IGNORE
    NULLS skips only the rows of other properties and the event rows): the
    latest row's value is read, NULL included. History rows tied on one
    instant sort by value descending, NULLs first, so the last — the carried
    one — is the least non-NULL value, or NULL when every tied row is NULL.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: The after-image history-tracked property names (may be
            empty: the CTE is then the event rows alone).

    Returns:
        SQL for the _fold CTE body: record_id, event_sim_time, event_class,
        then one VARCHAR column "_v<i>" per tracked_props[i].
    """
    event_cols = '"record_id", "event_sim_time", "event_class"'
    if not tracked_props:
        return f'SELECT {event_cols} FROM "_events"'

    prop_list = ", ".join(_sql_literal(p) for p in sorted(tracked_props))
    stream_sql = (
        f'SELECT "record_id", "event_sim_time", "event_class",'
        f' NULL AS "property", CAST(NULL AS VARCHAR) AS "value"'
        f' FROM "_events"'
        f' UNION ALL SELECT "record_id", "sim_time", NULL,'
        f' "property", CAST("value" AS VARCHAR)'
        f' FROM "history"'
        f' WHERE "fork_path" = {_sql_literal(fork_path)}'
        f' AND "kind" = {_sql_literal(kind)}'
        f' AND "property" IN ({prop_list})'
    )
    carried = ", ".join(
        f'LAST_VALUE(CASE WHEN "property" = {_sql_literal(prop)}'
        f' THEN ["value"] END IGNORE NULLS) OVER "_w"[1] AS "_v{index}"'
        for index, prop in enumerate(tracked_props)
    )
    return (
        f"SELECT {event_cols}, {carried}"
        f" FROM ({stream_sql})"
        f' WINDOW "_w" AS (PARTITION BY "record_id"'
        f' ORDER BY "event_sim_time", "event_class" IS NOT NULL,'
        f' "value" DESC NULLS FIRST'
        f" ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)"
        f' QUALIFY "event_class" IS NOT NULL'
    )


def _build_events_cte(
    fork_path: str,
    kind: str,
    tracked_props: list[str],
) -> str:
    """Build the _events CTE: the union of create, update, and delete event times.

    Genesis (c) comes from records__<kind>.created_sim_time for every record.
    Updates (u) come from the distinct later history sim_times of tracked props.
    Deletes (d) come from records__<kind>.deactivated_at when non-NULL.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: History-tracked property names (may be empty).

    Returns:
        SQL for the _events CTE body.
    """
    records_table = f"records__{kind}"
    fp_lit = _sql_literal(fork_path)
    kind_lit = _sql_literal(kind)

    # c events: genesis on created_sim_time for every record
    create_sel = (
        f'SELECT "record_id",'
        f' "created_sim_time" AS "event_sim_time",'
        f' {EVENT_CLASS_CREATE} AS "event_class"'
        f' FROM "{records_table}"'
        f' WHERE "fork_path" = {fp_lit}'
    )

    parts = [create_sel]

    # u events: later distinct history change points (strictly after created_sim_time)
    if tracked_props:
        prop_filters = " OR ".join(
            f'"property" = {_sql_literal(p)}' for p in sorted(tracked_props)
        )
        update_sel = (
            f'SELECT DISTINCT "h"."record_id",'
            f' "h"."sim_time" AS "event_sim_time",'
            f' {EVENT_CLASS_UPDATE} AS "event_class"'
            f' FROM "history" AS "h"'
            f' JOIN "{records_table}" AS "r"'
            f' ON "r"."record_id" = "h"."record_id"'
            f' AND "r"."fork_path" = {fp_lit}'
            f' WHERE "h"."fork_path" = {fp_lit}'
            f' AND "h"."kind" = {kind_lit}'
            f" AND ({prop_filters})"
            f' AND "h"."sim_time" > "r"."created_sim_time"'
        )
        parts.append(update_sel)

    # d events: deactivated records (deactivated_at is non-NULL)
    delete_sel = (
        f'SELECT "record_id",'
        f' "deactivated_at" AS "event_sim_time",'
        f' {EVENT_CLASS_DELETE} AS "event_class"'
        f' FROM "{records_table}"'
        f' WHERE "fork_path" = {fp_lit}'
        f' AND "deactivated_at" IS NOT NULL'
    )
    parts.append(delete_sel)

    union_sql = " UNION ALL ".join(parts)
    return union_sql


def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
) -> str:
    """Build the canonical row-state-events SELECT for one kind.

    The two-scope contract (design doc § Per-stream folds and after-images):
    event membership and after-image projection are independently scoped.
    One event row per (record_id, sim_time) at which the record's state
    changes: a 'c' at created_sim_time for every record, a 'u' at each later
    distinct history sim_time of `change_scope`'s history-tracked subset, and
    a 'd' at deactivated_at when deactivated. The after-image columns are
    `properties` resolved by resolve_stream_columns — the projection scope
    never widens or narrows the event set, and the change scope never adds a
    column to the SELECT.

    The after-image columns reconstruct the full row at the event sim_time —
    each selected history-tracked property as the value of its latest history
    row at or before that time (inclusive sim_time <= event_sim_time; codec
    VARCHAR; NULL when none is at or before), each selected current-value
    property as the record's current records__<kind> value cast to codec
    VARCHAR (temporally constant). Every tracked after-image column comes from
    one window pass: the kind's history rows for the selected tracked
    properties are interleaved with the event rows per record_id, ordered by
    time with a history row sorting before an event row at the same instant
    (the inclusive bound), and each property's latest value is carried forward
    under that single window — one sort, however many tracked columns are
    selected. The carried value is the latest row's, NULL included: a NULL
    history value reads NULL, as the contract's point-in-time lookup does. Two
    history rows for one record, property and instant (a non-conformant emit)
    resolve to the least value (VARCHAR order); a non-NULL value beats NULL,
    and NULL results only when every tied row is NULL — independent of row
    order in the emit. The identity after-image columns are likewise cast to
    codec VARCHAR (a BIGINT presentation_id is cast, not assumed
    already-string), so every after-image column is VARCHAR (str-or-NULL). An
    any-kind reference's prop__<p> is followed by ref_kind__<p>: the records
    pair verbatim beside an untracked sibling, the as-of history value split
    at its first colon (split_any_kind_history_value) beside a tracked one —
    both NULL for a NULL or colon-less value; the kind column adds no event.
    On a 'd' row the after-image columns are NULL. Both `properties` and
    `change_scope` are partitioned into history-tracked vs current-value
    classes by reading each column's sidecar history_tracked flag, applying
    the shipped `is True` convention (projected_tracked_props, scd.py): a flag
    of exactly True is type-2 (history); anything else — False, or None on a
    non-conformant emit — is type-1 (current value); a current-value name in
    `change_scope` contributes no 'u' events. The class is never inferred from
    history and has no inference fallback. Reads history (filtered to the kind
    and each scope's history-tracked subset) and records__<kind> (spine +
    current values + column order). Single-branch: filtered to fork_path.
    Values are raw — wallclock rendering and the global seq are the engine's
    representation.

    See § After-image reconstruction, § Op classification, § Event generation per
    record, § Ordering and `seq`.

    Args:
        sidecar: The open emit's sidecar (schema, column order, history_tracked,
            presentation_id presence).
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind whose row state is reconstructed.
        properties: The after-image property names (bare), of either class;
            may be empty (identity + lifecycle only).
        change_scope: The property names (bare) whose history-tracked subset
            drives 'u' event membership; may equal `properties` (the shipped
            single-scope behavior, byte-identical) and may be a superset or
            disjoint. Callers state both scopes explicitly — no default.

    Returns:
        A complete, deterministic SELECT producing fold_row_column_names'
        columns (ROW_STATE_EVENT_COLUMNS, presentation_id when present, the
        selected properties' fold columns), ordered by (event_sim_time,
        event_class, record_id).

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar. Defensive: the
            engine's up-front validation (StreamKindResolvable) catches this first.
        ExportError: A name in `properties` or `change_scope` has no
            prop__<name> column on the kind. Likewise defensive —
            StreamPropertyResolvable catches it first.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent
    _validate_selected_properties(kind, cols, properties, label="stream kind")

    change_tracked_props, _ = partition_properties(sidecar, kind, change_scope)
    after_image_tracked_props, _ = partition_properties(sidecar, kind, properties)
    has_pid = has_presentation_id(sidecar, kind)

    fp_lit = _sql_literal(fork_path)

    events_cte_sql = _build_events_cte(fork_path, kind, change_tracked_props)
    fold_cte_sql = _build_fold_cte(fork_path, kind, after_image_tracked_props)

    # Fixed prefix: record_id, event_sim_time, event_class, op
    select_parts: list[str] = [
        '"_fold"."record_id"',
        '"_fold"."event_sim_time"',
        '"_fold"."event_class"',
        (
            'CASE "_fold"."event_class"'
            f" WHEN {EVENT_CLASS_CREATE} THEN 'c'"
            f" WHEN {EVENT_CLASS_UPDATE} THEN 'u'"
            f" WHEN {EVENT_CLASS_DELETE} THEN 'd'"
            ' END AS "op"'
        ),
    ]

    # The window pass carries each after-image history-tracked property (properties
    # ∩ the full tracked set — independent of change_scope's tracked subset, which
    # drives event membership only) as "_fold"."_v<i>", keyed by prop below.
    tracked_value_exprs = {
        prop: f'"_fold"."_v{index}"'
        for index, prop in enumerate(after_image_tracked_props)
    }

    # After-image columns in resolve_stream_columns order: presentation_id, then
    # each selected property's fold columns in sidecar order (fold_property_exprs:
    # the any-kind pair included). Every after-image column is NULL on a 'd' row.
    after_image_exprs: list[tuple[str, str]] = []
    if has_pid:
        after_image_exprs.append(
            ('CAST("_rec"."presentation_id" AS VARCHAR)', "presentation_id")
        )
    for col in selected_property_columns(cols, properties):
        tracked_value_expr = tracked_value_exprs.get(col.name[len(PROP_PREFIX) :])
        after_image_exprs.extend(fold_property_exprs(col, tracked_value_expr))
    select_parts.extend(
        f'CASE WHEN "_fold"."event_class" = {EVENT_CLASS_DELETE}'
        f' THEN NULL ELSE {expr} END AS "{name}"'
        for expr, name in after_image_exprs
    )

    select_sql = ", ".join(select_parts)

    # We need a JOIN to records__<kind> for presentation_id and current-value props
    current_props_in_selection = properties - tracked_value_exprs.keys()
    need_rec_join = has_pid or bool(current_props_in_selection)

    if need_rec_join:
        join_clause = (
            f' LEFT JOIN "{table_name}" AS "_rec"'
            f' ON "_rec"."record_id" = "_fold"."record_id"'
            f' AND "_rec"."fork_path" = {fp_lit}'
        )
    else:
        join_clause = ""

    return (
        f'WITH "_events" AS ({events_cte_sql}), "_fold" AS ({fold_cte_sql})'
        f" SELECT {select_sql}"
        f' FROM "_fold"'
        f"{join_clause}"
        f' ORDER BY "_fold"."event_sim_time", "_fold"."event_class",'
        f' "_fold"."record_id"'
    )
