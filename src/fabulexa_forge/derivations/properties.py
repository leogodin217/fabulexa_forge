"""Shared property-partition and surrogate-detection helpers for the derivations
layer.

Both the row-state-events fold and the state-at derivation reconstruct a kind's
after-image from the same sidecar-declared classes: history-tracked properties (the
`is True` convention) versus current-value properties, and the optional
`presentation_id` surrogate. This module is the single implementation both derivations
call, so the classification rule never drifts between them. It also holds the
as-of rule's two builders — the single-horizon history as-of join and the
tie-ranked window carry onto probe rows — the same-instant tie count and probe
rank both folds expand ties with, the any-kind `<kind>:<id>` history-value split the
point-in-time reconstructions share (and its inverse over a records cell), the
one read of a `history` text as its property's declared type
(`read_history_value`) with the two forms a text place takes (a zoned value in
the session's zone, `history_value_text`; an election, `election_or_text`), the
read of a text a fold printed (`printed_value_sql`), the text a typed stream
field cannot carry (`text_not_carried_sql`), and the per-property fold columns
(the any-kind id / kind pair) both folds select.

Layer-direction invariant: imports only the reader, `fabulexa_forge._sql`,
fabulexa_forge.errors, and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge._sql import (
    cast_to_declared_type,
    holds_zoned_instant,
    instant_family,
    is_varchar_type,
    kept_json_text_expr,
    render_wire_instant_expr,
    sql_literal,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.records_columns import PROP_PREFIX, REF_KIND_PREFIX


def _validate_selected_properties(
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    properties: frozenset[str],
    *,
    label: str,
) -> None:
    """Raise if any selected property has no prop__<property> column on the kind.

    Shared by `partition_properties`, `resolve_stream_columns` and
    `build_row_state_events_sql` (row_state_events.py) so the existence check
    never drifts between call sites. `label` preserves each
    call site's distinct error-message prefix ("kind" vs "stream kind").

    Args:
        kind: The record kind.
        cols: The kind's sidecar columns (from `sidecar.columns(...)`).
        properties: Selected property names (without prop__ prefix).
        label: The error-message prefix identifying the caller's context.

    Raises:
        ExportError: A selected property has no prop__<property> column on the kind.
    """
    sidecar_prop_names = {
        col.name[len("prop__") :] for col in cols if col.name.startswith("prop__")
    }
    for prop in properties:
        if prop not in sidecar_prop_names:
            raise ExportError(
                f"{label} '{kind}': property '{prop}' has no prop__{prop} column"
            )


def partition_properties(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
) -> tuple[list[str], list[str]]:
    """Partition selected properties into history-tracked and current-value sets.

    Uses the `is True` convention: a history_tracked flag of exactly True → type-2
    (history-tracked); False or None → type-1 (current-value). The class is read
    from the sidecar and never inferred from the history table.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.
        properties: Selected property names (without prop__ prefix).

    Returns:
        A 2-tuple of (tracked_props, current_props), each in sidecar
        column-declaration order.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A selected property has no prop__<property> column on the kind.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent

    _validate_selected_properties(kind, cols, properties, label="kind")

    # Partition into tracked vs current-value in sidecar column-declaration order
    tracked: list[str] = []
    current: list[str] = []
    for col in cols:
        if col.name.startswith("prop__"):
            prop = col.name[len("prop__") :]
            if prop in properties:
                if col.history_tracked is True:
                    tracked.append(prop)
                else:
                    current.append(prop)

    return tracked, current


def has_presentation_id(sidecar: "Sidecar", kind: str) -> bool:
    """Return True if the kind's records table carries a presentation_id column.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.

    Returns:
        True iff 'presentation_id' appears in the kind's sidecar column list.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent
    return any(col.name == "presentation_id" for col in cols)


def build_history_asof_join(
    fork_path: str,
    kind: str,
    prop: str,
    alias: str,
    bound_ns: int | None,
    *,
    inclusive: bool,
) -> tuple[str, str]:
    """Build a LEFT JOIN resolving one property's as-of history value.

    The as-of rule: the value of the record's latest history row for
    (kind, prop) at or before the bound (inclusive=True) or strictly before it
    (inclusive=False), every row when bound_ns is None (the tape's end;
    inclusive is then unused). NULL is carried as NULL. Rows tied on record
    and instant resolve to the least value in VARCHAR order, a non-NULL value
    beating NULL; the answer never depends on row order in the emit. A
    windowed rank (sim_time DESC, then value ASC NULLS LAST), one probe per
    record — a plain LEFT JOIN, not an ASOF JOIN (there is no per-row
    correlated time). Shared by state_at.py's build_state_at_sql /
    build_state_at_end_sql (exclusive horizon, unbounded end) and
    truncated_tape.py's build_truncated_records_sql (inclusive T), so the rule
    never drifts between the point-in-time reconstructions.

    The history read is schema-qualified (`main."history"`) and binds
    physical: truncated_tape.py composes this join inside a replacing
    relation that runs as a CTE under the base_relations shadow wrap, where
    an unqualified read would bind the `"history"` CTE — a CTE-to-CTE edge
    (binding rules, exporters/base_relations.py). Value-identical there
    because the truncated-tape caller inlines its `sim_time <= T` bound;
    state_at.py's compiles never run under the wrap, where `main."history"`
    is simply the physical table.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        prop: The tracked property name (without prop__ prefix).
        alias: The subquery's SQL alias; must be unique within the enclosing
            SELECT's FROM clause.
        bound_ns: The reconstruction bound in sim-time ns, or None for no
            bound (every history row ranked).
        inclusive: Whether a row at exactly bound_ns is ranked (True) or
            excluded (False). Ignored when bound_ns is None.

    Returns:
        A 2-tuple (join_sql, value_expr): the LEFT JOIN clause (leading
        space, bound to alias) and the VARCHAR value expression to select
        for this property's as-of value.
    """
    fp_lit = sql_literal(fork_path)
    kind_lit = sql_literal(kind)
    prop_lit = sql_literal(prop)
    if bound_ns is None:
        bound_predicate = ""
    else:
        op = "<=" if inclusive else "<"
        bound_predicate = f' AND "sim_time" {op} {bound_ns}'
    join_sql = (
        f" LEFT JOIN ("
        f'SELECT "record_id", "value" FROM ('
        f'SELECT "record_id", "value",'
        f" ROW_NUMBER() OVER ("
        f'PARTITION BY "record_id" ORDER BY "sim_time" DESC,'
        f' CAST("value" AS VARCHAR) ASC NULLS LAST'
        f') AS "_rn"'
        f' FROM main."history"'
        f' WHERE "fork_path" = {fp_lit} AND "kind" = {kind_lit}'
        f' AND "property" = {prop_lit}{bound_predicate}'
        f') AS "_ranked" WHERE "_rn" = 1'
        f') AS "{alias}" ON "{alias}"."record_id" = "_rec"."record_id"'
    )
    value_expr = f'CAST("{alias}"."value" AS VARCHAR)'
    return join_sql, value_expr


def build_tracked_carry_sql(
    fork_path: str,
    kind: str,
    tracked_props: Sequence[str],
    probes_cte: str,
    probe_time_column: str,
    probe_tie_column: str,
    probe_columns: Sequence[str],
) -> str:
    """Carry each tracked property's as-of value onto every probe row, tie-ranked.

    The one window carry behind row-state-events' tracked after-image and the
    SCD-2 version reconstruction. The kind's history rows for tracked_props
    are interleaved with the probe rows per record_id and ordered by
    (sim_time, tie rank). A history row's tie rank is its position in its
    series' tie order at its instant: row_number() over (record_id, property,
    sim_time) ordered by the value as VARCHAR DESC NULLS FIRST, so NULLs rank
    first and the as-of winner (the least non-NULL value, or NULL when every
    tied row is NULL) ranks last; byte-identical rows are interchangeable. A
    probe's tie rank is its probe_tie_column value; a NULL rank sorts after
    every history row at its instant. A history row sorts before a probe at
    the same instant and the same or a lower rank (the inclusive bound). So a
    probe at (t, j) carries, per property with n rows at t, that property's
    row min(j, n); a probe at (t, NULL) carries row n, the winner; with no row
    at t, the previous carried value. Each property's value is carried under
    that one window, wrapped in a one-element list so a NULL history value is
    a real carry (IGNORE NULLS skips only other properties' rows and the
    probes). One sort however many properties. With every probe rank NULL the
    output equals the untied as-of carry. Exactly one output row per probe
    row. Reads "history" unqualified, so under the base_relations shadow wrap
    it reads the truncated presentation, as its callers do.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: The history-tracked properties to carry (bare names),
            in output order; may be empty (the probes pass through alone).
        probes_cte: The name of a CTE in the enclosing WITH holding the probe
            rows; it has a record_id column.
        probe_time_column: The probe CTE's sim-time column (ns).
        probe_tie_column: The probe CTE's tie-rank column (BIGINT >= 1, or
            NULL for "after every history row at its instant"). It need not
            be one of probe_columns.
        probe_columns: The probe CTE's columns passed through, in order,
            record_id and probe_time_column included.

    Returns:
        A SELECT body emitting exactly one row per probe row: probe_columns,
        then one VARCHAR column "_v<i>" per tracked_props[i]. No ORDER BY.
    """
    probe_cols = ", ".join(f'"{col}"' for col in probe_columns)
    if not tracked_props:
        return f'SELECT {probe_cols} FROM "{probes_cte}"'

    # A history row fills the probe columns positionally: its record_id, its
    # sim_time under the probe time column, NULL for every other probe column.
    history_sources = {"record_id": '"record_id"', probe_time_column: '"sim_time"'}
    history_cols = ", ".join(
        history_sources.get(col, f'NULL AS "{col}"') for col in probe_columns
    )
    prop_list = ", ".join(sql_literal(p) for p in sorted(tracked_props))
    history_tie_rank = (
        'row_number() OVER (PARTITION BY "record_id", "property", "sim_time"'
        ' ORDER BY CAST("value" AS VARCHAR) DESC NULLS FIRST)'
    )
    stream_sql = (
        f'SELECT {probe_cols}, "{probe_tie_column}" AS "_tie", TRUE AS "_probe",'
        f' NULL AS "property", CAST(NULL AS VARCHAR) AS "value"'
        f' FROM "{probes_cte}"'
        f" UNION ALL SELECT {history_cols}, {history_tie_rank}, FALSE,"
        f' "property", CAST("value" AS VARCHAR)'
        f' FROM "history"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
        f' AND "kind" = {sql_literal(kind)}'
        f' AND "property" IN ({prop_list})'
    )
    carried = ", ".join(
        f'LAST_VALUE(CASE WHEN "property" = {sql_literal(prop)}'
        f' THEN ["value"] END IGNORE NULLS) OVER "_w"[1] AS "_v{index}"'
        for index, prop in enumerate(tracked_props)
    )
    return (
        f"SELECT {probe_cols}, {carried}"
        f" FROM ({stream_sql})"
        f' WINDOW "_w" AS (PARTITION BY "record_id"'
        f' ORDER BY "{probe_time_column}", "_tie" ASC NULLS LAST, "_probe"'
        f" ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)"
        f' QUALIFY "_probe"'
    )


def _raw_change_instants_sql(
    fork_path: str, kind: str, tracked_props: Sequence[str]
) -> str:
    """Each instant at which some of tracked_props has a history row.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: Non-empty history-tracked property names (bare).

    Returns:
        A SELECT of record_id, sim_time, tie_count (BIGINT). No ORDER BY.
    """
    prop_list = ", ".join(sql_literal(p) for p in sorted(tracked_props))
    return (
        'SELECT "record_id", "sim_time", max("_rows") AS "tie_count"'
        ' FROM (SELECT "record_id", "sim_time", count(*) AS "_rows"'
        ' FROM "history"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
        f' AND "kind" = {sql_literal(kind)}'
        f' AND "property" IN ({prop_list})'
        ' GROUP BY "record_id", "property", "sim_time")'
        ' GROUP BY "record_id", "sim_time"'
    )


def _kept_change_instants_sql(
    fork_path: str, kind: str, prop: str, keep: Sequence[str]
) -> str:
    """Each instant at which one property's kept text changes.

    An instant's winner is the kept text of its as-of winner (the least
    non-NULL raw value, NULL when every tied row is NULL). An instant is left
    out when every row tied there has one kept text, equal to the previous
    instant's winner. Otherwise all its tied rows count. The property's first
    instant always stays.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        prop: The history-tracked property (bare).
        keep: The keys its readers publish.

    Returns:
        A SELECT of record_id, sim_time, tie_count (BIGINT). No ORDER BY.
    """
    raw = 'CAST("value" AS VARCHAR)'
    # Written out twice: DuckDB refuses a window name two arms of a UNION share.
    by_instant = '(PARTITION BY "record_id" ORDER BY "sim_time")'
    return (
        'SELECT "record_id", "sim_time", "tie_count" FROM ('
        'SELECT "record_id", "sim_time", count(*) AS "tie_count",'
        ' arg_min("_kept", "_raw") AS "_winner",'
        ' count("_kept") IN (0, count(*))'
        ' AND min("_kept") IS NOT DISTINCT FROM max("_kept") AS "_one_text"'
        f' FROM (SELECT "record_id", "sim_time", {raw} AS "_raw",'
        f' {kept_json_text_expr(raw, keep)} AS "_kept" FROM "history"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
        f' AND "kind" = {sql_literal(kind)}'
        f' AND "property" = {sql_literal(prop)})'
        ' GROUP BY "record_id", "sim_time")'
        f' QUALIFY row_number() OVER {by_instant} = 1 OR NOT ("_one_text"'
        f' AND "_winner" IS NOT DISTINCT FROM lag("_winner") OVER {by_instant})'
    )


def build_tie_counts_sql(
    fork_path: str,
    kind: str,
    tracked_props: Sequence[str],
    *,
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> str:
    """Each instant at which tracked_props change, with its sub-event count.

    One row per (record_id, sim_time) where some of tracked_props has a
    history row: `tie_count`, the largest number of history rows any one of
    tracked_props has there (1 on every row of an emit without same-instant
    ties). The k of the doc's § Mechanism 2, shared by both folds so the
    sub-event count cannot drift between events and versions. A property in
    `kept_keys` has its rows counted only at the instants its kept text
    changes (_kept_change_instants_sql). Reads "history" unqualified, as the
    carry does.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: Non-empty history-tracked property names (bare).
        kept_keys: Bare property -> the keys its readers publish; a name
            outside tracked_props is not read. An empty mapping compares
            every property raw.

    Returns:
        A SELECT of record_id, sim_time, tie_count (BIGINT). No ORDER BY.
    """
    raw_props = [prop for prop in tracked_props if prop not in kept_keys]
    kept_props = sorted(prop for prop in tracked_props if prop in kept_keys)
    if not kept_props:
        return _raw_change_instants_sql(fork_path, kind, raw_props)
    arms = [
        _kept_change_instants_sql(fork_path, kind, prop, kept_keys[prop])
        for prop in kept_props
    ]
    if raw_props:
        arms.insert(0, _raw_change_instants_sql(fork_path, kind, raw_props))
    union = " UNION ALL ".join(f"({arm})" for arm in arms)
    return (
        'SELECT "record_id", "sim_time", max("tie_count") AS "tie_count"'
        f' FROM ({union}) GROUP BY "record_id", "sim_time"'
    )


#: The probe column a fold names its tie_probe_rank_sql value under; never an
#: output column.
TIE_PROBE_RANK_COLUMN = "_tie_rank"


def tie_probe_rank_sql(tie_ordinal_expr: str, tie_count_expr: str) -> str:
    """The carry probe rank of sub-event tie_ordinal of tie_count.

    Sub-event j < k reads the carry at tie rank j; sub-event k at NULL rank,
    so the last sub-event carries every property's winner (the as-of value).

    Args:
        tie_ordinal_expr: The sub-event's tie ordinal j (BIGINT SQL expression).
        tie_count_expr: The instant's sub-event count k (BIGINT SQL expression).

    Returns:
        A BIGINT SQL expression: j when j < k, else NULL.
    """
    return (
        f"CASE WHEN {tie_ordinal_expr} < {tie_count_expr} THEN {tie_ordinal_expr} END"
    )


def sole_declared_kind(col: "ColumnSpec") -> str | None:
    """The kind an any-kind reference's history value names without a colon.

    Args:
        col: The any-kind reference's `prop__<p>` column spec.

    Returns:
        The column's declared target when `references_kinds` holds exactly one,
        else None.
    """
    kinds = col.references_kinds or ()
    return kinds[0] if len(kinds) == 1 else None


def split_any_kind_history_value(
    value_expr: str, sole_kind: str | None
) -> tuple[str, str]:
    """Split a tracked any-kind reference's history value into kind and id.

    The contract's `<kind>:<id>` form, split at the first colon (a kind never
    contains one). A value without a colon, which only a corrupted bundle
    holds, is an id. Shared by every read of such a value so the split cannot
    drift.

    Args:
        value_expr: A VARCHAR SQL expression holding the history value.
        sole_kind: The column's declared target when it declares exactly one
            (`sole_declared_kind`), else None.

    Returns:
        (kind_expr, id_expr): VARCHAR SQL expressions. With a colon, the text
        before and after the first one; without, `sole_kind` (NULL when None)
        and the whole text. Both NULL for a NULL value.
    """
    colon = f"STRPOS({value_expr}, ':')"
    without_colon = (
        ""
        if sole_kind is None
        else f" WHEN {value_expr} IS NOT NULL THEN {sql_literal(sole_kind)}"
    )
    kind_expr = (
        f"CASE WHEN {colon} > 0 THEN SUBSTR({value_expr}, 1, {colon} - 1)"
        f"{without_colon} END"
    )
    # STRPOS is 0 without a colon, so the id is then the whole text.
    id_expr = f"SUBSTR({value_expr}, {colon} + 1)"
    return kind_expr, id_expr


@dataclass(frozen=True)
class HistoryValue:
    """A `history` text read as its property's declared type."""

    expr: str
    """The TRY_CAST, or the text itself under a VARCHAR type."""
    unreadable: str
    """A SQL predicate, never NULL: the text is non-NULL and the cast is NULL;
    the literal FALSE under a VARCHAR type."""


def read_history_value(text_expr: str, sql_type: str) -> HistoryValue:
    """A reconstructed `history` value in its property's declared type.

    The one place `history` text becomes a typed value: a text the type cannot
    hold reads NULL instead of failing the query, and `unreadable` tells that
    NULL from a NULL text.

    Args:
        text_expr: SQL of the reconstructed text (VARCHAR); an any-kind
            reference's id part.
        sql_type: The property column's declared type.

    Returns:
        The typed expression and its unreadable predicate.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    if is_varchar_type(sql_type):
        return HistoryValue(expr=text_expr, unreadable="FALSE")
    typed = cast_to_declared_type(text_expr, sql_type, try_cast=True)
    return HistoryValue(
        expr=typed, unreadable=f"({text_expr} IS NOT NULL AND {typed} IS NULL)"
    )


def history_value_text(text_expr: str, sql_type: str) -> str:
    """A `history` text as an output prints it.

    `history` carries the producer's text, whose offset no session zone
    changes; a zoned value is printed as its records cell is.

    Args:
        text_expr: SQL of the stored text (VARCHAR).
        sql_type: The property column's declared type.

    Returns:
        `text_expr` unchanged unless `holds_zoned_instant(sql_type)`; then a
        VARCHAR expression: the typed value's text in the session's zone where
        the type can read the text, else the text itself. NULL text gives NULL.
        A container's text is read when its form is: an element the type cannot
        hold is then printed NULL, its own text lost.

    Raises:
        SidecarStructureError: A zoned `sql_type` is not a type name.
    """
    if not holds_zoned_instant(sql_type):
        return text_expr
    typed = read_history_value(text_expr, sql_type).expr
    return f"COALESCE(CAST({typed} AS VARCHAR), {text_expr})"


def election_or_text(text_expr: str, source_type: str, rendered_expr: str) -> str:
    """An elected rendering inside a text place (the event log).

    `rendered_expr` where `text_expr` reads as `source_type`, otherwise the
    text itself.

    Args:
        text_expr: The codec text (VARCHAR).
        source_type: The election's fixed source type (DOUBLE, BIGINT).
        rendered_expr: The election's VARCHAR rendering of the typed value.

    Returns:
        A VARCHAR SQL expression; NULL text gives NULL.
    """
    unreadable = read_history_value(text_expr, source_type).unreadable
    return f"CASE WHEN {unreadable} THEN {text_expr} ELSE {rendered_expr} END"


def printed_value_sql(text_expr: str, sql_type: str) -> str:
    """The value a fold printed as text, in its declared type.

    DuckDB prints a zoned value's offset without its seconds, so where the
    session's zone has some (a local mean time) the text read back is off by
    them; they are taken out here.

    Args:
        text_expr: SQL of the text a fold carries (VARCHAR): a cell's, or a
            `history` value's as `history_value_text` prints it.
        sql_type: The column's declared type.

    Returns:
        The typed expression, NULL where the type cannot read the text.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    typed = read_history_value(text_expr, sql_type).expr
    if instant_family(sql_type) != "TIMESTAMPTZ":
        return typed
    lost_seconds = f"COALESCE(date_part('timezone', {typed}) % 60, 0)"
    return f"({typed} - to_seconds({lost_seconds}))"


def text_not_carried_sql(text_expr: str, sql_type: str, marked: bool) -> str:
    """The text a typed field cannot carry, or NULL.

    The contract lets a producer spell a value its own way as long as it round
    trips (`7.50` for a DOUBLE), so only a marked bundle is held to the type's
    own text. A temporal text already in the stream's form
    (`render_wire_instant_expr`) is what the field carries anyway.

    Args:
        text_expr: SQL of the text a fold carries (VARCHAR). A zoned one the
            type can read is already printed in the session's zone
            (`history_value_text`), however `history` spells it.
        sql_type: The type the field reads it as.
        marked: The bundle carries `forge_corruption`.

    Returns:
        A VARCHAR expression: `text_expr` where the type cannot read it, and on
        a marked bundle also where neither the typed value's DuckDB text nor
        its stream form is `text_expr`; NULL otherwise and for NULL.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    if not marked:
        unreadable = read_history_value(text_expr, sql_type).unreadable
        return f"CASE WHEN {unreadable} THEN {text_expr} END"
    typed = printed_value_sql(text_expr, sql_type)
    carried = [f"CAST({typed} AS VARCHAR)"]
    if instant_family(sql_type) is not None:
        carried.append(render_wire_instant_expr(typed, sql_type))
    differs = " AND ".join(f"{text} IS DISTINCT FROM {text_expr}" for text in carried)
    return f"CASE WHEN {differs} THEN {text_expr} END"


def records_cell_history_value_sql(col: "ColumnSpec", records_alias: str) -> str:
    """A tracked records cell in its `history` value form (codec VARCHAR).

    The inverse of split_any_kind_history_value: an any-kind reference's cell
    pairs with its `references_kind_column` as `<kind>:<id>` (NULL when
    either is NULL); every other cell is cast to VARCHAR.

    Args:
        col: The tracked `prop__<p>` column spec.
        records_alias: The SQL alias of the records row.

    Returns:
        A VARCHAR SQL expression.
    """
    cell = f'CAST("{records_alias}"."{col.name}" AS VARCHAR)'
    if col.references_kind_column is None:
        return cell
    kind_cell = f'CAST("{records_alias}"."{col.references_kind_column}" AS VARCHAR)'
    return f"({kind_cell} || ':' || {cell})"


def selected_property_columns(
    cols: "tuple[ColumnSpec, ...]", properties: frozenset[str]
) -> list["ColumnSpec"]:
    """The `prop__<p>` columns of `cols` whose bare name is selected, in sidecar
    column-declaration order — the order both folds emit their properties in.

    Args:
        cols: records__<kind> columns in sidecar declaration order.
        properties: The selected property names (bare).

    Returns:
        The selected property columns, in `cols` order.
    """
    return [
        col
        for col in cols
        if col.name.startswith(PROP_PREFIX)
        and col.name[len(PROP_PREFIX) :] in properties
    ]


def fold_property_column_names(col: "ColumnSpec") -> list[str]:
    """The fold column names one selected `prop__<p>` column yields.

    The one rule both folds' column orders follow: `prop__<p>`, then — when
    the column carries `references_kind_column` (an any-kind reference) —
    `ref_kind__<p>` immediately after it. A fixed reference or a scalar
    yields its one column.

    Args:
        col: A records__<kind> `prop__<p>` column spec.

    Returns:
        `[prop__<p>]`, or `[prop__<p>, ref_kind__<p>]` for an any-kind reference.
    """
    if col.references_kind_column is None:
        return [col.name]
    return [col.name, REF_KIND_PREFIX + col.name[len(PROP_PREFIX) :]]


def fold_property_exprs(
    col: "ColumnSpec", tracked_value_expr: str | None
) -> list[tuple[str, str]]:
    """One selected property's fold columns as (VARCHAR expression, name) pairs.

    Names follow fold_property_column_names. A constant (untracked) property
    reads the records row `"_rec"` verbatim, cast to VARCHAR — for an any-kind
    reference both the id column and its `references_kind_column`. A tracked
    property reads `tracked_value_expr`, a zoned one printed in the session's
    zone as its cell is (history_value_text); for an any-kind reference that
    `<kind>:<id>` history value is split at its first colon
    (split_any_kind_history_value) into the id (`prop__<p>`) and the kind
    (`ref_kind__<p>`), both NULL for a NULL value; one with no colon is an id
    of the column's sole declared kind, of no kind when it declares several.

    Args:
        col: A records__<kind> `prop__<p>` column spec.
        tracked_value_expr: The as-of history value expression (VARCHAR) for a
            tracked property, or None for a constant one.

    Returns:
        The (expression, column name) pairs in fold column order.

    Raises:
        SidecarStructureError: A tracked zoned column's type is not a type name.
    """
    names = fold_property_column_names(col)
    if tracked_value_expr is None:
        sources = [col.name]
        if col.references_kind_column is not None:
            sources.append(col.references_kind_column)
        exprs = [f'CAST("_rec"."{source}" AS VARCHAR)' for source in sources]
    elif col.references_kind_column is None:
        exprs = [history_value_text(tracked_value_expr, col.type)]
    else:
        kind_expr, id_expr = split_any_kind_history_value(
            tracked_value_expr, sole_declared_kind(col)
        )
        exprs = [id_expr, kind_expr]
    return list(zip(exprs, names, strict=True))
