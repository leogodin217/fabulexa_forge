"""Row-state-events fold derivation: history → per-record c/u/d(/r) event stream.

Canonical relation, at records-row grain: per records row, a 'c' at its
created_sim_time, a 'u' at each later distinct history sim_time of its record's
selected history-tracked properties, a 'd' at its deactivated_at when it is
deactivated, and, under a closing reconciliation, an 'r' at the tape's end when
its cells disagree with its history (tape_end.py); an instant where a tracked
property has k tied history rows yields k sub-events, numbered by
tie_ordinal. After-image columns reconstruct the full row at the event
sim_time. Ordered (event_sim_time, event_class,
record_id, row_ordinal, tie_ordinal). The fold's spine numbers
each records row; build_records_row_ordinal_sql publishes that numbering as a
relation (a records grain and the per-row reference path key on it). Beside
it, the copy rank
that orders a repeated record_id's rows (build_copy_rank_sql), the fold joined
to it (build_copy_ranked_row_state_events_sql) and the one-row repeat check
that decides when a head needs it (build_record_id_repeat_sql, run by
record_id_repeats). Under a
`state` selection the fold classifies each event against the record's
selection (state-selection.md): enter 'c', exit 'd', events outside dropped.

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
sibling derivations residents, and stdlib. Never imports exporters.*, nor
config at runtime (its `PredicateValue` is TYPE_CHECKING only).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge._sql import sql_literal
from fabulexa_forge.derivations.properties import (
    TIE_PROBE_RANK_COLUMN,
    _validate_selected_properties,
    build_tie_counts_sql,
    build_tracked_carry_sql,
    fold_property_column_names,
    fold_property_exprs,
    has_presentation_id,
    partition_properties,
    selected_property_columns,
    tie_probe_rank_sql,
)
from fabulexa_forge.derivations.state_selection import (
    selected_state_properties,
    state_selected_condition_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    STATE_SQL_TYPE,
    lifecycle_state_column,
    lifecycle_state_property,
)
from fabulexa_forge.reader.relations import predicate_conditions

TIE_ORDINAL_COLUMN: Final[str] = "tie_ordinal"
"""A fold event's or version's position among the sub-events of its instant:
1..k, 1 on every row of an emit without same-instant ties."""

#: 'op' is a SQL CASE recode of event_class (0→'c', 1→'u', 2→'d', and 3→'r'
#: under a closing reconciliation); under a `state` selection, the event's
#: classification (an enter 'c' or an exit 'd' keeps its source event_class).
#: 'presentation_id' and prop__<p> columns follow when applicable.
ROW_STATE_EVENT_COLUMNS: tuple[str, ...] = (
    "record_id",
    "event_sim_time",
    "event_class",
    "op",
    TIE_ORDINAL_COLUMN,
)
"""The fold's fixed prefix columns; fold_row_column_names and every positional
reader of fold rows (streaming engine, tier-1 playback) follow it."""


#: event_class value for a create event (genesis on created_sim_time).
EVENT_CLASS_CREATE: int = 0

#: event_class value for an update event (later history change point).
EVENT_CLASS_UPDATE: int = 1

#: event_class value for a delete event (deactivation at deactivated_at).
EVENT_CLASS_DELETE: int = 2

EVENT_CLASS_RECONCILE: int = 3
"""event_class of a closing reconciliation (op 'r') at the tape's end; sorts
after a delete (2) at the same instant."""


@dataclass(frozen=True)
class TapeEndReconciliation:
    """A fold's closing reconciliation at the tape's end (see
    docs/architecture/derivations.md § The tape's end and reconciliation).

    Attributes:
        slice_at: The tape's end (the sole branch's slice_at), from the
            caller's physical sidecar.
        live_rows_only: True reconciles only records rows with a NULL
            deactivated_at (streaming: the stream delivered every other row's
            `d`, and a snapshot read sees only live rows); False reconciles
            every records row, deactivated included (tier-1 playback).
    """

    slice_at: int
    live_rows_only: bool


RECORD_IDENTITY_COLUMNS: Final[tuple[str, ...]] = (
    "record_index",
    "origin",
    "origin_number",
)
"""The identity columns a record fold may carry and a copy rank may read, in contract
column order: the domain of the folds' record_identity keyword and of the rank."""


def resolve_record_identity(
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    record_identity: tuple[str, ...],
) -> list[str]:
    """Validate a record_identity argument; return its columns in contract order.

    The single check every record fold and the copy rank apply, so the carried and
    the ranked identity accept exactly the same names.

    Args:
        kind: The record kind.
        cols: records__<kind> columns in sidecar order.
        record_identity: Identity column names, in any order.

    Returns:
        record_identity's columns in RECORD_IDENTITY_COLUMNS order.

    Raises:
        ExportError: record_identity names a column outside RECORD_IDENTITY_COLUMNS,
            or one records__<kind> does not declare.
    """
    declared = {col.name for col in cols}
    for name in record_identity:
        if name not in RECORD_IDENTITY_COLUMNS:
            raise ExportError(
                f"kind '{kind}': record identity column '{name}' is not one of"
                f" {', '.join(RECORD_IDENTITY_COLUMNS)}"
            )
        if name not in declared:
            raise ExportError(
                f"kind '{kind}': record identity column '{name}' is not declared"
                f" by records__{kind}"
            )
    return [name for name in RECORD_IDENTITY_COLUMNS if name in record_identity]


def resolve_stream_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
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
        record_identity: The identity columns the fold carries, a subset of
            RECORD_IDENTITY_COLUMNS in any order; () carries none.

    Returns:
        Column names in after-image order: 'record_id', then 'presentation_id' when
        the kind carries a surrogate, then record_identity's columns in contract
        order, then one 'prop__<p>' per selected property in
        sidecar column-declaration order, followed by 'ref_kind__<p>' when the
        column carries `references_kind_column`. This is the single after-image column
        order; the engine's fold-row column list is ROW_STATE_EVENT_COLUMNS +
        this[1:], and the fold's SELECT emits its after-image columns in this order.

    Raises:
        TableNotFoundError: The kind has no records__<kind> table.
        ExportError: A selected property has no prop__<property> column on the kind;
            record_identity names a column outside RECORD_IDENTITY_COLUMNS or one
            records__<kind> does not declare.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent

    _validate_selected_properties(kind, cols, properties, label="stream kind")

    names: list[str] = ["record_id"]

    # presentation_id second, when the kind carries a surrogate
    if has_presentation_id(sidecar, kind):
        names.append("presentation_id")

    names.extend(resolve_record_identity(kind, cols, record_identity))

    # prop__<p> columns in sidecar column-declaration order for selected
    # properties, each any-kind one followed by its ref_kind__<p>
    for col in selected_property_columns(cols, properties):
        names.extend(fold_property_column_names(col))

    return names


def fold_row_column_names(
    sidecar: "Sidecar",
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> list[str]:
    """The row-state-events fold's row column names, in emission order.

    ROW_STATE_EVENT_COLUMNS (the fixed prefix columns) followed by
    resolve_stream_columns' after-image columns after its leading
    'record_id' (already covered by the prefix) — the single column-name
    list matching build_row_state_events_sql's SELECT order. Shared by every
    caller that must destructure a fold row by name (the streaming engine,
    the playback seam).

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.
        properties: The selected property names (bare), of either class.
        record_identity: The identity columns the fold carries (as
            resolve_stream_columns).

    Returns:
        Ordered column names: 'record_id', 'event_sim_time', 'event_class',
        'op', 'tie_ordinal', then 'presentation_id' (when the kind carries one), then
        record_identity's columns in contract order, then one 'prop__<p>' per
        selected property in sidecar declaration order, each any-kind one
        followed by its 'ref_kind__<p>'.

    Raises:
        TableNotFoundError: The kind has no records__<kind> table.
        ExportError: As resolve_stream_columns.
    """
    after_image = resolve_stream_columns(sidecar, kind, properties, record_identity)
    # after_image[0] == 'record_id', which is already in ROW_STATE_EVENT_COLUMNS[0]
    return list(ROW_STATE_EVENT_COLUMNS) + after_image[1:]


#: The spine's per-record row ordinal: 1 for a row whose record_id is unique on
#: the branch, the full-content row_number() among the rows of a repeated one.
ROW_ORDINAL_COLUMN = "row_ordinal"


def _build_rows_cte(
    fork_path: str,
    kind: str,
    content_columns: list[str],
    carried_columns: list[str],
) -> str:
    """Build the _rows CTE: the fold's spine, one row per records row.

    Two arms (Decision 19): the rows whose record_id is not repeated on the
    branch (`GROUP BY record_id HAVING count(*) > 1`) take ordinal 1 with no
    sort; UNION ALL the rows of a repeated record_id, numbered by row_number()
    over their full content in sidecar column order, ascending, NULLS FIRST.
    Identical copies tie and are interchangeable. On a conformant emit the
    second arm reads no row. The one numbering of records rows: the
    row-ordinal relation (`build_records_row_ordinal_sql`) renders it here.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        content_columns: Every records__<kind> column, sidecar order (the
            repeated rows' sort key).
        carried_columns: The records columns the fold reads off a row, in
            order: record_id, created_sim_time, deactivated_at, then the
            after-image's current-value sources.

    Returns:
        SQL for the _rows CTE body: carried_columns, then ROW_ORDINAL_COLUMN.
    """
    records_table = f"records__{kind}"
    fp_lit = sql_literal(fork_path)
    carried = ", ".join(f'"{col}"' for col in carried_columns)
    repeated = (
        f'SELECT "record_id" FROM "{records_table}"'
        f' WHERE "fork_path" = {fp_lit}'
        ' GROUP BY "record_id" HAVING count(*) > 1'
    )
    content_order = ", ".join(f'"{col}" ASC NULLS FIRST' for col in content_columns)
    unique_rows = (
        f'SELECT {carried}, CAST(1 AS BIGINT) AS "{ROW_ORDINAL_COLUMN}"'
        f' FROM "{records_table}"'
        f' WHERE "fork_path" = {fp_lit}'
        f' AND "record_id" NOT IN ({repeated})'
    )
    repeated_rows = (
        f"SELECT {carried},"
        f' row_number() OVER (PARTITION BY "record_id" ORDER BY {content_order})'
        f' AS "{ROW_ORDINAL_COLUMN}"'
        f' FROM "{records_table}"'
        f' WHERE "fork_path" = {fp_lit}'
        f' AND "record_id" IN ({repeated})'
    )
    return f"{unique_rows} UNION ALL {repeated_rows}"


def build_records_row_ordinal_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    records_filter: "Mapping[str, PredicateValue]",
) -> str:
    """Every records row of `kind`, carrying the fold spine's row ordinal.

    The ordinal is the one `_build_rows_cte` numbers: 1 on a row whose
    record_id is unique on the branch; on the rows of a repeated record_id,
    row_number() over their full content in sidecar column order, ascending,
    NULLS FIRST. It is numbered over every row of the kind on `fork_path`
    before `records_filter` narrows, so a filter never renumbers a copy. Both
    builders render the numbering through `_build_rows_cte`. Narrowing follows
    `build_records_relation_sql`'s semantics (`predicate_conditions`); a
    marked bundle's absent filter key is the caller's, which drops it and
    narrows the whole query to no row. Reads `records__<kind>` by name, so a
    truncated-tape shadow substitutes into it.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        records_filter: The records-row restriction; empty applies none.

    Returns:
        A SELECT of every records__<kind> column in sidecar order, then
        ROW_ORDINAL_COLUMN. No ORDER BY.

    Raises:
        TableNotFoundError: records__<kind> is absent.
        ColumnNotFoundError, ExportError: As build_records_relation_sql for a
            filter key.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)
    names = [col.name for col in cols]
    numbered = _build_rows_cte(fork_path, kind, names, names)
    conditions = predicate_conditions(table_name, cols, records_filter)
    if not conditions:
        return numbered
    return f'SELECT * FROM ({numbered}) AS "_numbered" WHERE {" AND ".join(conditions)}'


def _build_fold_cte(
    fork_path: str,
    kind: str,
    tracked_props: list[str],
) -> str:
    """Build the _fold CTE: the event rows, each carrying its tracked after-image.

    The as-of rule's window carry (build_tracked_carry_sql) over the _events
    rows as probes, read at (event_sim_time, the event's probe tie rank): one
    sort, however many tracked properties; NULL carried as NULL; sub-event j
    of k reads each property's tie-order row min(j, n), sub-event k its
    winner. Every copy of a record reads its record's history.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: The after-image history-tracked property names (may be
            empty: the CTE is then the event rows alone).

    Returns:
        SQL for the _fold CTE body: record_id, row_ordinal, event_sim_time,
        event_class, tie_ordinal, then one VARCHAR column "_v<i>" per
        tracked_props[i].
    """
    return build_tracked_carry_sql(
        fork_path,
        kind,
        tracked_props,
        "_events",
        "event_sim_time",
        TIE_PROBE_RANK_COLUMN,
        (
            "record_id",
            ROW_ORDINAL_COLUMN,
            "event_sim_time",
            "event_class",
            TIE_ORDINAL_COLUMN,
        ),
    )


def _build_events_cte(
    has_instants: bool, reconcile: TapeEndReconciliation | None
) -> str:
    """Build the _events CTE: the create, update, and delete events, ties expanded.

    Read off the _rows spine, one event set per records row: genesis (c) at the
    row's created_sim_time; at each "_instants" row (a change-scope instant of
    its record, with its sub-event count k) at or after created_sim_time, k
    sub-events with tie_ordinal 1..k, all u, except at the creation instant,
    where the c is tie_ordinal 1 and 2..k are u (no u there when k = 1);
    deletes (d) at its deactivated_at when non-NULL. The c and d are
    tie_ordinal 1. Each event carries its row's ordinal and its carry probe
    rank (tie_probe_rank_sql: j for sub-event j < k, NULL for the last; NULL
    on a d). Under `reconcile`, each "_rows" row the enclosing WITH's
    "_recon" CTE names (live rows only under `live_rows_only`) adds an r at
    reconcile.slice_at, tie_ordinal 1, probe rank NULL.

    Args:
        has_instants: Whether the enclosing WITH holds an "_instants" CTE
            (build_tie_counts_sql over the change scope's tracked properties);
            False when the change scope tracks none (no u event).
        reconcile: The closing reconciliation, or None (no r event, and the
            text is byte-identical to the CTE before this parameter).

    Returns:
        SQL for the _events CTE body: record_id, row_ordinal, event_sim_time,
        event_class, tie_ordinal, _tie_rank.
    """
    ordinal = f'"{ROW_ORDINAL_COLUMN}"'
    tie = f'"{TIE_ORDINAL_COLUMN}"'
    one = "CAST(1 AS BIGINT)"
    no_rank = "CAST(NULL AS BIGINT)"

    # c events: genesis on created_sim_time for every row, sub-event 1 of the
    # creation instant's tie
    if has_instants:
        create_rank = tie_probe_rank_sql(one, '"i"."tie_count"')
        create_join = (
            ' LEFT JOIN "_instants" AS "i" ON "i"."record_id" = "r"."record_id"'
            ' AND "i"."sim_time" = "r"."created_sim_time"'
        )
    else:
        create_rank = no_rank
        create_join = ""
    create_sel = (
        f'SELECT "r"."record_id", "r".{ordinal},'
        f' "r"."created_sim_time" AS "event_sim_time",'
        f' {EVENT_CLASS_CREATE} AS "event_class", {one} AS {tie},'
        f' {create_rank} AS "{TIE_PROBE_RANK_COLUMN}"'
        f' FROM "_rows" AS "r"{create_join}'
    )

    parts = [create_sel]

    # u events: the sub-events of every change instant at or after creation,
    # the creation instant's first sub-event being the c
    if has_instants:
        first_update = (
            'CAST(CASE WHEN "i"."sim_time" = "r"."created_sim_time"'
            " THEN 2 ELSE 1 END AS BIGINT)"
        )
        expanded = (
            f'SELECT "i"."record_id", "r".{ordinal},'
            f' "i"."sim_time" AS "event_sim_time", "i"."tie_count",'
            f' unnest(generate_series({first_update}, "i"."tie_count")) AS {tie}'
            f' FROM "_instants" AS "i"'
            f' JOIN "_rows" AS "r" ON "r"."record_id" = "i"."record_id"'
            f' WHERE "i"."sim_time" >= "r"."created_sim_time"'
        )
        update_rank = tie_probe_rank_sql(tie, '"tie_count"')
        update_sel = (
            f'SELECT "record_id", {ordinal}, "event_sim_time",'
            f' {EVENT_CLASS_UPDATE} AS "event_class", {tie},'
            f' {update_rank} AS "{TIE_PROBE_RANK_COLUMN}"'
            f" FROM ({expanded})"
        )
        parts.append(update_sel)

    # d events: deactivated rows (deactivated_at is non-NULL)
    delete_sel = (
        f'SELECT "record_id", {ordinal},'
        f' "deactivated_at" AS "event_sim_time",'
        f' {EVENT_CLASS_DELETE} AS "event_class", {one} AS {tie},'
        f' {no_rank} AS "{TIE_PROBE_RANK_COLUMN}"'
        f' FROM "_rows"'
        f' WHERE "deactivated_at" IS NOT NULL'
    )
    parts.append(delete_sel)

    if reconcile is not None:
        live_only = (
            ' WHERE "r"."deactivated_at" IS NULL' if reconcile.live_rows_only else ""
        )
        parts.append(
            f'SELECT "r"."record_id", "r".{ordinal},'
            f' CAST({reconcile.slice_at} AS BIGINT) AS "event_sim_time",'
            f' {EVENT_CLASS_RECONCILE} AS "event_class", {one} AS {tie},'
            f' {no_rank} AS "{TIE_PROBE_RANK_COLUMN}"'
            f' FROM "_rows" AS "r"'
            ' JOIN "_recon" AS "x" ON "x"."record_id" = "r"."record_id"'
            f' AND "x".{ordinal} = "r".{ordinal}{live_only}'
        )

    return " UNION ALL ".join(parts)


_RECONCILE_OP_ARM: Final[str] = f" WHEN {EVENT_CLASS_RECONCILE} THEN 'r'"
"""The op recode's arm for a closing reconciliation."""


def _reconciled_tracked_exprs(
    history_exprs: list[tuple[str, str]], cell_exprs: list[tuple[str, str]]
) -> list[tuple[str, str]]:
    """A tracked property's fold columns, reading the cells on an 'r' event.

    Args:
        history_exprs: The property's fold columns from the carry.
        cell_exprs: The same columns read off the event's records row "_rec".

    Returns:
        Per column, the cell on an EVENT_CLASS_RECONCILE row, else the carry.
    """
    return [
        (
            f'CASE WHEN "_fold"."event_class" = {EVENT_CLASS_RECONCILE}'
            f" THEN {cell} ELSE {carried} END",
            name,
        )
        for (carried, name), (cell, _) in zip(history_exprs, cell_exprs, strict=True)
    ]


def tracked_prop_columns(sidecar: "Sidecar", kind: str) -> dict[str, "ColumnSpec"]:
    """Each history-tracked `prop__<p>` column of `kind`, keyed by bare `p`.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.

    Returns:
        Bare property name to its column spec, in sidecar column order.

    Raises:
        TableNotFoundError: records__<kind> is absent.
    """
    return {
        col.name[len(PROP_PREFIX) :]: col
        for col in sidecar.columns(f"records__{kind}")
        if col.name.startswith(PROP_PREFIX) and col.history_tracked is True
    }


def _reconcile_rows_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    reconcile: TapeEndReconciliation,
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> str:
    """The disagreement relation over every history-tracked property of `kind`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        reconcile: The closing reconciliation (its slice_at).
        kept_keys: Passed through to the relation.

    Returns:
        build_tape_end_disagreement_sql's SELECT of (record_id, row_ordinal).

    Raises:
        ExportError, SidecarStructureError: As
            build_tape_end_disagreement_sql.
    """
    # tape_end builds on this module's row numbering; importing it here, at the
    # one call, keeps the two modules' imports acyclic.
    from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql

    return build_tape_end_disagreement_sql(
        sidecar,
        fork_path,
        kind,
        list(tracked_prop_columns(sidecar, kind)),
        reconcile.slice_at,
        kept_keys=kept_keys,
    )


def _with_extra(names: list[str], extra: list[str]) -> list[str]:
    """`names`, then each of `extra` not already among them, in order.

    Args:
        names: The leading names.
        extra: Names to append when absent.

    Returns:
        A new list.
    """
    return [*names, *(name for name in extra if name not in names)]


#: The classified fold's op column under a `state` selection.
_SELECTED_OP_COLUMN: Final[str] = "_op"


def _selection_states_sql(
    selection: "Mapping[str, PredicateValue]",
    carried_columns: "Mapping[str, str]",
    *,
    reconcile: bool,
    has_scope: bool,
) -> str:
    """Each "_carry" event row with its selected lifecycles' states and scope flag.

    A lifecycle's state is the carry's value at the event (its sub-event's
    tie-order row), or, on an 'r' event, the records cell (the 'r'
    after-image's state). "_in_scope" is TRUE on a 'u' sub-event j at an
    instant where the change scope's tracked properties have k_scope >= j
    rows ("_scope", build_tie_counts_sql over the change scope): the 'u' the
    unselected fold would emit there.

    Args:
        selection: Lifecycle -> checked `state` value.
        carried_columns: Lifecycle -> its "_carry" column ("_v<i>").
        reconcile: Whether the fold closes with an 'r' (the cells are read).
        has_scope: Whether the enclosing WITH holds "_scope" (the change
            scope tracks some property).

    Returns:
        A SELECT of "_carry".*, one "state__<L>" per entry, "_in_scope".
    """
    columns: list[str] = []
    for lifecycle in selection:
        state = f'"_carry"."{carried_columns[lifecycle]}"'
        if reconcile:
            cell = (
                f'CAST("_cell"."{lifecycle_state_column(lifecycle)}"'
                f" AS {STATE_SQL_TYPE})"
            )
            state = (
                f'CASE WHEN "_carry"."event_class" = {EVENT_CLASS_RECONCILE}'
                f" THEN {cell} ELSE {state} END"
            )
        columns.append(f'{state} AS "{lifecycle_state_property(lifecycle)}"')
    joins = ""
    if reconcile:
        joins += (
            ' LEFT JOIN "_rows" AS "_cell"'
            ' ON "_cell"."record_id" = "_carry"."record_id"'
            f' AND "_cell"."{ROW_ORDINAL_COLUMN}" = "_carry"."{ROW_ORDINAL_COLUMN}"'
        )
    if has_scope:
        joins += (
            ' LEFT JOIN "_scope" AS "_s" ON "_s"."record_id" = "_carry"."record_id"'
            ' AND "_s"."sim_time" = "_carry"."event_sim_time"'
        )
        in_scope = (
            f'("_carry"."event_class" = {EVENT_CLASS_UPDATE}'
            f' AND "_carry"."{TIE_ORDINAL_COLUMN}" <= "_s"."tie_count") IS TRUE'
        )
    else:
        in_scope = "FALSE"
    columns.append(f'{in_scope} AS "_in_scope"')
    return f'SELECT "_carry".*, {", ".join(columns)} FROM "_carry"{joins}'


def _build_selected_fold_cte(
    selection: "Mapping[str, PredicateValue]",
    carried_columns: "Mapping[str, str]",
    *,
    reconcile: bool,
    has_scope: bool,
) -> str:
    """Build the classified _fold CTE over "_carry" (state-selection.md's event table).

    Each event is selected-after when its states satisfy the selection (a
    'd' never is: the row is gone); selected-before is the previous event's
    selected-after on the same records row, in (event_sim_time, event_class,
    tie_ordinal) order (FALSE before creation). The op: selected after and
    not before, 'c' (an enter, the creation's own 'c' included); before and
    not after, 'd' (an exit, or a deactivation while selected); both, 'r' on
    an 'r' and 'u' on an in-scope 'u'; otherwise no row. Sub-event order is
    the fold's, so a tie leaving and re-entering renders 'd' then 'c' and an
    enter at a deactivation instant renders 'c' then the 'd'.

    Args:
        selection: Lifecycle -> checked `state` value.
        carried_columns: Lifecycle -> its "_carry" column.
        reconcile: As _selection_states_sql.
        has_scope: As _selection_states_sql.

    Returns:
        SQL for the _fold CTE body: "_carry"'s columns, the states, the
        flags and _SELECTED_OP_COLUMN, on the classified rows only.
    """
    states = _selection_states_sql(
        selection, carried_columns, reconcile=reconcile, has_scope=has_scope
    )
    condition = state_selected_condition_sql(selection, '"_st"')
    selected = (
        f'CASE WHEN "_st"."event_class" = {EVENT_CLASS_DELETE} THEN FALSE'
        f" ELSE {condition} END"
    )
    flagged = f'SELECT "_st".*, {selected} AS "_selected" FROM ({states}) AS "_st"'
    previous = (
        'COALESCE(lag("_selected") OVER (PARTITION BY "record_id",'
        f' "{ROW_ORDINAL_COLUMN}" ORDER BY "event_sim_time", "event_class",'
        f' "{TIE_ORDINAL_COLUMN}"), FALSE)'
    )
    op = (
        "CASE"
        """ WHEN "_selected" AND NOT "_was_selected" THEN 'c'"""
        """ WHEN "_was_selected" AND NOT "_selected" THEN 'd'"""
        f""" WHEN "_selected" AND "event_class" = {EVENT_CLASS_RECONCILE} THEN 'r'"""
        """ WHEN "_selected" AND "_in_scope" THEN 'u'"""
        " END"
    )
    return (
        f'SELECT * FROM (SELECT *, {op} AS "{_SELECTED_OP_COLUMN}"'
        f' FROM (SELECT *, {previous} AS "_was_selected" FROM ({flagged})))'
        f' WHERE "{_SELECTED_OP_COLUMN}" IS NOT NULL'
    )


def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
    record_identity: tuple[str, ...],
    reconcile: TapeEndReconciliation | None,
    selection: "Mapping[str, PredicateValue] | None",
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> str:
    """Build the canonical row-state-events SELECT for one kind.

    The two-scope contract (design doc § Per-stream folds and after-images):
    event membership and after-image projection are independently scoped.
    The fold's unit is a records row, not a record_id (Decision 19). Each
    records row of the kind on `fork_path` yields one 'c' at its
    created_sim_time, one 'u' at each distinct later change instant of its
    record's `change_scope` history-tracked subset, and one 'd' at its
    deactivated_at when non-NULL. A record with n rows yields n·(1 + U + D)
    events under every `properties` on an emit without same-instant ties.
    The after-image columns are
    `properties` resolved by resolve_stream_columns — the projection scope
    never widens or narrows the event set, and the change scope never adds a
    column to the SELECT.

    The after-image columns reconstruct the full row at the event sim_time —
    each selected history-tracked property as the value of its latest history
    row at or before that time (inclusive sim_time <= event_sim_time; codec
    VARCHAR; NULL when none is at or before), each selected current-value
    property as the event's own records row's value cast to codec VARCHAR
    (temporally constant). Every tracked after-image column comes from
    one window pass: the kind's history rows for the selected tracked
    properties are interleaved with the event rows per record_id, ordered by
    time with a history row sorting before an event row at the same instant
    (the inclusive bound), and each property's latest value is carried forward
    under that single window — one sort, however many tracked columns are
    selected. The carried value is the latest row's, NULL included: a NULL
    history value reads NULL, as the contract's point-in-time lookup does.

    Same-instant ties (a non-conformant emit; the design doc's § Mechanism 2)
    expand into sub-events. At an instant t >= created_sim_time where
    `change_scope`'s tracked properties have history rows, k is the largest
    number of rows any one of them has at t (k never depends on `properties`):
    k events with tie_ordinal 1..k, all 'u' at a later instant; at the
    creation instant the 'c' is tie_ordinal 1 and 2..k are 'u' (no 'u' there
    when k = 1). The 'd' is tie_ordinal 1. A series' tie order is NULLs
    first, then values descending in VARCHAR order, so its as-of winner (the
    least non-NULL value, or NULL when every tied row is NULL) is last;
    byte-identical rows are interchangeable. Sub-event j < k carries every
    projected tracked property's tie-order row min(j, n), sub-event k each
    one's winner (equal to every snapshot at t). A projected property outside
    `change_scope` with n > k rows shows rows k..n-1 in no event. On an emit
    without same-instant ties every row is tie_ordinal 1 and the rows are the
    untied fold's. The identity after-image columns are likewise cast to
    codec VARCHAR (a BIGINT presentation_id is cast, not assumed
    already-string), so every after-image column is VARCHAR (str-or-NULL). An
    any-kind reference's prop__<p> is followed by ref_kind__<p>: the records
    pair verbatim beside an untracked sibling, the as-of history value split
    at its first colon (split_any_kind_history_value) beside a tracked one —
    both NULL for a NULL value, a colon-less one read as an id of the column's
    sole declared kind (kind NULL when it declares several); the kind column
    adds no event.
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

    Rows are told apart by a per-record row ordinal computed only where a
    record_id repeats: a row whose record_id is unique on the branch takes
    ordinal 1 with no sort; the rows of a repeated record_id are numbered by
    row_number() over their full content in sidecar column order, ascending,
    NULLS FIRST. Identical copies tie and are interchangeable. The
    current-value join matches (record_id, ordinal); no join fans an event out
    over a record's other rows. On a conformant emit the output is
    byte-identical to the fold before this change.

    The closing reconciliation (design doc § Mechanism 3, Reconciliation):
    when `reconcile` is given, each records row in its population that
    build_tape_end_disagreement_sql (over every history-tracked property of
    the kind, projected or not) names yields one event: op 'r', event_class
    EVENT_CLASS_RECONCILE, event_sim_time `reconcile.slice_at`, tie_ordinal
    1, the row's own row_ordinal. Its after-image is the row's records cells
    for every projected property (tracked and untracked, cast to codec
    VARCHAR; an any-kind pair verbatim), with identity columns as on any
    event. The event set never depends on `properties` or `record_identity`,
    so the playback count fold (empty projection, full change scope) counts
    the same 'r' events the answer fold plays. In the fold's order an 'r'
    sorts after a 'd' at the same instant and before any event stamped after
    slice_at; copies of a repeated record order by row_ordinal, which numbers
    rows over their full content, tracked cells included, so two copies whose
    'r' after-images differ never tie. `None` composes none and is
    byte-identical to the fold before this parameter.

    A property in `kept_keys` is published by some of its JSON keys only, so
    its change instants and its part of the closing reconciliation compare
    kept text (kept_json_text_expr): a write to a left-out key adds no 'u' and
    a cell that differs from its history only there no 'r'. Its after-image
    stays the raw value.

    With `selection` None and `kept_keys` empty the fold and its SQL text are
    exactly today's (tests/derivations/test_fold_sql_golden.py). With a selection, each
    records row's events are classified against its selection (state-selection.md's
    table; the spans build_state_selection_intervals_sql reports, read per
    sub-event): an event inside a span keeps its op; a span opening after
    creation adds a 'c' at its start carrying the after-image there; a
    span closing before deactivation adds a 'd' at its end; a deactivation
    inside a span keeps its 'd'; events outside every span are dropped.
    Enter and exit fire whatever `change_scope` says; a 'u' inside a span
    follows the change scope as today. The selected lifecycles'
    `state__<L>` series are read whatever `properties` and `change_scope`
    say and projected only when in `properties`; they join the change
    scope's instants for the sub-event count, and a 'u' sub-event beyond
    the change scope's own count is not emitted. Within one instant the
    sub-event order holds, and inside one sub-event an enter precedes a
    deactivation's 'd'. A closing 'r' is classified against its
    after-image: selected before and after 'r', entering 'c', leaving 'd',
    neither nothing. An enter or exit keeps its source
    event_class (the fold's order key); `op` carries the classification,
    and every after-image column is NULL on a 'd'.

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
        ordered: True returns the statement with its declared `ORDER BY`;
            False returns the same statement without its trailing `ORDER BY`,
            for a caller that states the order at its own outermost `SELECT`.
            Required: every caller states it.
        with_row_ordinal: True appends one last column, `row_ordinal` (BIGINT;
            1 on every row of a conformant emit), for a caller that pairs a
            record's consecutive events per copy (source's event log). False
            leaves the columns fold_row_column_names names. Required: every
            caller states it.
        record_identity: Identity columns to carry from the event's own records
            row, a subset of RECORD_IDENTITY_COLUMNS each declared by
            records__<kind>; emitted after presentation_id and before the prop__
            columns, in contract order whatever the order given, cast to codec
            VARCHAR, NULL on a 'd' row, read off the "_rows" spine like
            presentation_id. () carries none and is byte-identical to the fold
            before this parameter. The event set and its order never depend on
            it. Required: every caller states it.
        reconcile: The closing reconciliation, or None (the source event log:
            an audit log records writes, not out-of-band state). Required:
            every caller states it.
        selection: Lifecycle -> checked `state` value, or None for no
            selection. Required keyword: every caller states it.
        kept_keys: Bare property -> the keys its readers publish. An empty
            mapping compares every property raw. Required: every caller
            states it.

    Returns:
        A complete SELECT producing fold_row_column_names' columns
        (ROW_STATE_EVENT_COLUMNS — tie_ordinal BIGINT after op —, presentation_id
        when present, record_identity's columns, the selected properties' fold
        columns), plus `row_ordinal` last under `with_row_ordinal`; under
        `ordered`, ordered by (event_sim_time, event_class, record_id,
        row_ordinal, tie_ordinal): row_ordinal is ordered whether or not it is
        projected (1 on every row of a conformant emit), so a repeated record's
        copies are contiguous, each playing its sub-events in tie order.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar. Defensive: the
            engine's up-front validation (StreamKindResolvable) catches this first.
        ExportError: A name in `properties` or `change_scope` has no
            prop__<name> column on the kind. Likewise defensive —
            StreamPropertyResolvable catches it first. record_identity names a
            column outside RECORD_IDENTITY_COLUMNS, or one records__<kind> does
            not declare. Under `reconcile`, as build_tape_end_disagreement_sql.
        ColumnNotFoundError: Under `selection`, a `prop__state__<L>` column
            is absent.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent
    _validate_selected_properties(kind, cols, properties, label="stream kind")
    identity_columns = resolve_record_identity(kind, cols, record_identity)

    change_tracked_props, _ = partition_properties(sidecar, kind, change_scope)
    after_image_tracked_props, _ = partition_properties(sidecar, kind, properties)
    has_pid = has_presentation_id(sidecar, kind)
    state_props = (
        [] if selection is None else selected_state_properties(sidecar, kind, selection)
    )
    instant_props = _with_extra(change_tracked_props, state_props)
    carry_props = _with_extra(after_image_tracked_props, state_props)

    # The window pass carries each after-image history-tracked property (properties
    # ∩ the full tracked set — independent of change_scope's tracked subset, which
    # drives event membership only) as "_fold"."_v<i>", keyed by prop below.
    tracked_value_exprs = {
        prop: f'"_fold"."_v{index}"'
        for index, prop in enumerate(after_image_tracked_props)
    }

    # After-image columns in resolve_stream_columns order: presentation_id, the
    # carried identity columns, then each selected property's fold columns in
    # sidecar order (fold_property_exprs:
    # the any-kind pair included), the current-value ones read off the event's own
    # row "_rec"; under reconcile a tracked one reads "_rec" on an 'r' row. Every
    # after-image column is NULL on a 'd' row.
    after_image_exprs: list[tuple[str, str]] = []
    rec_columns: list[str] = []
    if has_pid:
        after_image_exprs.append(
            ('CAST("_rec"."presentation_id" AS VARCHAR)', "presentation_id")
        )
        rec_columns.append("presentation_id")
    for name in identity_columns:
        after_image_exprs.append((f'CAST("_rec"."{name}" AS VARCHAR)', name))
        rec_columns.append(name)
    for col in selected_property_columns(cols, properties):
        tracked_value_expr = tracked_value_exprs.get(col.name[len(PROP_PREFIX) :])
        exprs = fold_property_exprs(col, tracked_value_expr)
        if tracked_value_expr is not None and reconcile is not None:
            exprs = _reconciled_tracked_exprs(exprs, fold_property_exprs(col, None))
        after_image_exprs.extend(exprs)
        if tracked_value_expr is None or reconcile is not None:
            rec_columns.append(col.name)
            if col.references_kind_column is not None:
                rec_columns.append(col.references_kind_column)

    # An 'r' is classified against its records cells' states
    state_cells = (
        [lifecycle_state_column(lifecycle) for lifecycle in selection]
        if selection is not None and reconcile is not None
        else []
    )
    rows_cte_sql = _build_rows_cte(
        fork_path,
        kind,
        [col.name for col in cols],
        [
            "record_id",
            "created_sim_time",
            "deactivated_at",
            *_with_extra(rec_columns, state_cells),
        ],
    )
    instants_cte_sql = ""
    if instant_props:
        instants_sql = build_tie_counts_sql(
            fork_path, kind, instant_props, kept_keys=kept_keys
        )
        instants_cte_sql = f' "_instants" AS ({instants_sql}),'
    events_cte_sql = _build_events_cte(bool(instant_props), reconcile)
    recon_cte_sql = (
        ""
        if reconcile is None
        else (
            ' "_recon" AS'
            f" ({_reconcile_rows_sql(sidecar, fork_path, kind, reconcile, kept_keys)}),"
        )
    )
    carry_cte_sql = _build_fold_cte(fork_path, kind, carry_props)
    if selection is None:
        fold_ctes_sql = f' "_fold" AS ({carry_cte_sql})'
        op_sql = (
            'CASE "_fold"."event_class"'
            f" WHEN {EVENT_CLASS_CREATE} THEN 'c'"
            f" WHEN {EVENT_CLASS_UPDATE} THEN 'u'"
            f" WHEN {EVENT_CLASS_DELETE} THEN 'd'"
            f"{_RECONCILE_OP_ARM if reconcile is not None else ''}"
            " END"
        )
        is_delete_sql = f'"_fold"."event_class" = {EVENT_CLASS_DELETE}'
    else:
        scope_cte_sql = ""
        if change_tracked_props:
            scope_sql = build_tie_counts_sql(
                fork_path, kind, change_tracked_props, kept_keys=kept_keys
            )
            scope_cte_sql = f' "_scope" AS ({scope_sql}),'
        selected_fold_sql = _build_selected_fold_cte(
            selection,
            {
                lifecycle: f"_v{carry_props.index(prop)}"
                for lifecycle, prop in zip(selection, state_props, strict=True)
            },
            reconcile=reconcile is not None,
            has_scope=bool(change_tracked_props),
        )
        fold_ctes_sql = (
            f'{scope_cte_sql} "_carry" AS ({carry_cte_sql}),'
            f' "_fold" AS ({selected_fold_sql})'
        )
        op_sql = f'"_fold"."{_SELECTED_OP_COLUMN}"'
        is_delete_sql = f"{op_sql} = 'd'"

    # Fixed prefix: record_id, event_sim_time, event_class, op, tie_ordinal
    select_parts: list[str] = [
        '"_fold"."record_id"',
        '"_fold"."event_sim_time"',
        '"_fold"."event_class"',
        f'{op_sql} AS "op"',
        f'"_fold"."{TIE_ORDINAL_COLUMN}"',
    ]
    select_parts.extend(
        f'CASE WHEN {is_delete_sql} THEN NULL ELSE {expr} END AS "{name}"'
        for expr, name in after_image_exprs
    )
    if with_row_ordinal:
        select_parts.append(f'"_fold"."{ROW_ORDINAL_COLUMN}"')

    select_sql = ", ".join(select_parts)

    # The event's own records row, for presentation_id and current-value props
    # (and, under reconcile, the tracked cells an 'r' carries)
    if rec_columns:
        join_clause = (
            ' LEFT JOIN "_rows" AS "_rec"'
            ' ON "_rec"."record_id" = "_fold"."record_id"'
            f' AND "_rec"."{ROW_ORDINAL_COLUMN}" = "_fold"."{ROW_ORDINAL_COLUMN}"'
        )
    else:
        join_clause = ""

    statement = (
        f'WITH "_rows" AS ({rows_cte_sql}),{instants_cte_sql}{recon_cte_sql}'
        f' "_events" AS ({events_cte_sql}),'
        f"{fold_ctes_sql}"
        f" SELECT {select_sql}"
        f' FROM "_fold"'
        f"{join_clause}"
    )
    if not ordered:
        return statement
    return (
        f'{statement} ORDER BY "_fold"."event_sim_time", "_fold"."event_class",'
        f' "_fold"."record_id", "_fold"."{ROW_ORDINAL_COLUMN}",'
        f' "_fold"."{TIE_ORDINAL_COLUMN}"'
    )


#: The rank of a records row among the rows of its record_id (build_copy_rank_sql).
COPY_RANK_COLUMN: Final[str] = "copy_rank"


def build_record_id_repeat_sql(fork_path: str, kind: str) -> str:
    """The one-row repeat check: does records__<kind> repeat a record_id?

    `count(*) - count(DISTINCT record_id)` over records__<kind> on fork_path,
    one aggregate row: positive exactly when some record_id has more than one
    row on the branch. The single definition every head that orders copies
    runs (through Emit.query) before choosing its copy order.

    Args:
        fork_path: The sole branch's fork_path.
        kind: The record kind.

    Returns:
        A one-row, one-column SELECT (BIGINT).
    """
    return (
        f'SELECT count(*) - count(DISTINCT "record_id") FROM "records__{kind}"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
    )


def record_id_repeats(emit: Emit, fork_path: str, kind: str) -> bool:
    """Whether records__<kind> repeats a record_id on fork_path.

    Runs the one-row repeat check (build_record_id_repeat_sql) through
    Emit.query: the one count every head that orders copies reads before
    choosing its copy order.

    Args:
        emit: The open emit.
        fork_path: The sole branch's fork_path.
        kind: The record kind.

    Returns:
        True exactly when some record_id has more than one row on the branch.
    """
    ((repeats,),) = emit.query(build_record_id_repeat_sql(fork_path, kind), ())
    return cast(int, repeats) > 0


def _copy_rank_exprs(
    sidecar: "Sidecar",
    kind: str,
    cols: "tuple[ColumnSpec, ...]",
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> tuple[list[str], list[str]]:
    """The copy rank's sort expressions and the records columns they read.

    In fold column order, each as the after-image renders it (codec VARCHAR
    over the records row "_rec"): presentation_id when the kind mints one;
    record_identity's columns in contract order; each current-value property
    of `properties` in sidecar order, an any-kind one followed by its
    ref_kind__<p>.

    Args:
        sidecar: The emit's sidecar.
        kind: The record kind.
        cols: records__<kind> columns in sidecar order.
        properties: The property set whose current-value members rank.
        record_identity: Identity columns that rank.

    Returns:
        (rank_exprs, source_columns): the VARCHAR sort expressions, and the
        records columns they read, in order.

    Raises:
        ExportError: As resolve_record_identity.
    """
    sources: list[str] = []
    if has_presentation_id(sidecar, kind):
        sources.append("presentation_id")
    sources.extend(resolve_record_identity(kind, cols, record_identity))
    rank_exprs = [f'CAST("_rec"."{name}" AS VARCHAR)' for name in sources]

    _, current_props = partition_properties(sidecar, kind, properties)
    for col in selected_property_columns(cols, frozenset(current_props)):
        rank_exprs.extend(expr for expr, _ in fold_property_exprs(col, None))
        sources.append(col.name)
        if col.references_kind_column is not None:
            sources.append(col.references_kind_column)
    return rank_exprs, sources


def build_copy_rank_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> str:
    """The rank of each records row among the rows of its record_id (derivations.md).

    One row per records__<kind> row on fork_path: record_id, ROW_ORDINAL_COLUMN and
    COPY_RANK_COLUMN (BIGINT). row_ordinal is numbered exactly as the fold's spine
    numbers rows (built from the spine's own builder, so the two cannot drift): 1 for
    an unrepeated record_id, row_number() over the full content in sidecar order for a
    repeated one. copy_rank is dense_rank() over the rows of one record_id, ordered by
    the columns the fold reads off a records row, in fold column order, each as the
    after-image renders it (the fold's codec VARCHAR) ASC NULLS FIRST:
    presentation_id when the kind mints one; then record_identity's columns in
    contract order; then each current-value (constant) property in `properties`, in
    sidecar order, an any-kind one followed by its ref_kind__<p> column. Tracked
    properties never enter the rank: copies read one history, so at one instant they
    are equal. An unrepeated record_id ranks 1; copies equal in every rank column
    share a rank. The rank therefore orders copies exactly as the full after-image
    tail would, at every instant.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch's fork_path.
        kind: The record kind.
        properties: The property set whose current-value members rank (tier 1 passes
            its full fold property set).
        record_identity: Identity columns that rank, a subset of
            RECORD_IDENTITY_COLUMNS, in any order (ranked in contract order).

    Returns:
        A SELECT of (record_id, row_ordinal, copy_rank), unordered.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: record_identity names a column outside the subset, or one
            records__<kind> does not declare; a property is not a prop__ column of
            the kind.
    """
    cols = sidecar.columns(f"records__{kind}")  # raises TableNotFoundError if absent
    rank_exprs, sources = _copy_rank_exprs(
        sidecar, kind, cols, properties, record_identity
    )
    rows_cte_sql = _build_rows_cte(
        fork_path, kind, [col.name for col in cols], ["record_id", *sources]
    )
    if rank_exprs:
        rank_order = ", ".join(f"{expr} ASC NULLS FIRST" for expr in rank_exprs)
        copy_rank = (
            f'dense_rank() OVER (PARTITION BY "_rec"."record_id" ORDER BY {rank_order})'
        )
    else:
        copy_rank = "CAST(1 AS BIGINT)"
    return (
        f'WITH "_rows" AS ({rows_cte_sql})'
        f' SELECT "_rec"."record_id", "_rec"."{ROW_ORDINAL_COLUMN}",'
        f' {copy_rank} AS "{COPY_RANK_COLUMN}"'
        f' FROM "_rows" AS "_rec"'
    )


def build_copy_ranked_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    record_identity: tuple[str, ...],
    *,
    reconcile: TapeEndReconciliation | None,
    selection: "Mapping[str, PredicateValue] | None",
    kept_keys: "Mapping[str, tuple[str, ...]]",
) -> str:
    """The row-state-events fold with each row's row_ordinal and copy rank.

    The fold (build_row_state_events_sql, ordered=False, with_row_ordinal=True,
    carrying `record_identity`) joined on (record_id, ROW_ORDINAL_COLUMN) to
    build_copy_rank_sql over the same `properties` and `record_identity`: one rank
    row per fold row, so the join neither drops nor fans out an event. The ranked
    identity is the carried identity, so the rank orders copies exactly as the
    published after-image tail would. The single definition every head
    that orders a repeated record_id's copies by COPY_RANK_COLUMN reads; each
    states its own order at its own outermost SELECT.

    Heads order a repeated record_id's events by (copy_rank, row_ordinal,
    tie_ordinal) after (event_sim_time, event_class, record_id), so each copy plays
    all its sub-events before the next copy and copies keep their copy_rank order;
    copies equal on copy_rank publish equal after-images at every sub-event, so
    row_ordinal only makes them contiguous. Each head projects row_ordinal,
    copy_rank and tie_ordinal out before publishing.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch's fork_path.
        kind: The record kind.
        properties: The after-image property names (bare); also the property set
            whose current-value members rank.
        change_scope: The property names whose history-tracked subset drives 'u'
            event membership.
        record_identity: Identity columns the fold carries and the rank reads
            (build_row_state_events_sql, build_copy_rank_sql).
        reconcile: Passed through to the fold (build_row_state_events_sql).
        selection: Passed through to the fold; the copy rank is the records
            row's and does not read it.
        kept_keys: Passed through to the fold; the copy rank reads no tracked
            property.

    Returns:
        A SELECT of fold_row_column_names(sidecar, kind, properties,
        record_identity)'s columns, then ROW_ORDINAL_COLUMN, then
        COPY_RANK_COLUMN; unordered.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: As build_row_state_events_sql and build_copy_rank_sql.
    """
    fold = build_row_state_events_sql(
        sidecar,
        fork_path,
        kind,
        properties,
        change_scope,
        ordered=False,
        with_row_ordinal=True,
        record_identity=record_identity,
        reconcile=reconcile,
        selection=selection,
        kept_keys=kept_keys,
    )
    copy_rank = build_copy_rank_sql(
        sidecar, fork_path, kind, properties, record_identity
    )
    return (
        f'SELECT "_fold".*, "_rank"."{COPY_RANK_COLUMN}"'
        f' FROM ({fold}) AS "_fold"'
        f' JOIN ({copy_rank}) AS "_rank"'
        ' ON "_rank"."record_id" = "_fold"."record_id"'
        f' AND "_rank"."{ROW_ORDINAL_COLUMN}" = "_fold"."{ROW_ORDINAL_COLUMN}"'
    )
