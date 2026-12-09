"""The recorded-trail resident: each record's last recorded content change.

The recorded trail of a record at position T is greatest(created_sim_time, its
latest `history` sim_time <= T over every property of its kind, deactivated_at
when <= T) — never the physical `last_mutation_sim_time`, whose advances need
not leave history (a high-water mark only). Membership activity is not a
component. Each component is the greatest over the record's rows, grouped by
record_id, so the relation holds one row per record_id even on a
row-duplicated emit.

Two entry points: `build_recorded_trail_at_sql` bounds both reads by T and
reads the base tables schema-qualified (it is composed inside the truncated
records presenter, under the shadow wrap, where a bare name would bind the
presenter's own relation); `build_recorded_trail_end_sql` reads them by bare
name with no horizon, so composed under the truncated tape's shadow wrap it
is the trail at the truncation. Both are join relations with no ORDER BY.

Layer-direction invariant: imports only fabulexa_forge._sql and stdlib.
"""

from __future__ import annotations

from fabulexa_forge._sql import _sql_literal

RECORDED_TRAIL_COLUMNS: tuple[str, ...] = ("record_id", "recorded_trail")


def _build_recorded_trail_sql(
    fork_path: str,
    kind: str,
    records_ref: str,
    history_ref: str,
    at_sim_time: int | None,
) -> str:
    """The recorded-trail SELECT over the given table references.

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        records_ref: The SQL reference to records__<kind>.
        history_ref: The SQL reference to the history table.
        at_sim_time: Inclusive position T (ns), or None for no horizon.

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS, one row per record_id.
    """
    fp_lit = _sql_literal(fork_path)
    kind_lit = _sql_literal(kind)
    if at_sim_time is None:
        records_bound = history_bound = ""
        deactivated = '"_rec"."deactivated_at"'
    else:
        records_bound = f' AND "_rec"."created_sim_time" <= {at_sim_time}'
        history_bound = f' AND "sim_time" <= {at_sim_time}'
        deactivated = (
            f'CASE WHEN "_rec"."deactivated_at" <= {at_sim_time}'
            ' THEN "_rec"."deactivated_at" END'
        )
    return (
        'SELECT "_rec"."record_id" AS "record_id",'
        ' GREATEST(MAX("_rec"."created_sim_time"), MAX("_hist"."max_sim_time"),'
        f' MAX({deactivated})) AS "recorded_trail"'
        f' FROM {records_ref} AS "_rec"'
        " LEFT JOIN ("
        f'SELECT "record_id", MAX("sim_time") AS "max_sim_time" FROM {history_ref}'
        f' WHERE "fork_path" = {fp_lit} AND "kind" = {kind_lit}{history_bound}'
        ' GROUP BY "record_id"'
        ') AS "_hist" ON "_hist"."record_id" = "_rec"."record_id"'
        f' WHERE "_rec"."fork_path" = {fp_lit}{records_bound}'
        ' GROUP BY "_rec"."record_id"'
    )


def build_recorded_trail_at_sql(fork_path: str, kind: str, at_sim_time: int) -> str:
    """The recorded trail at an inclusive position T.

    Per record of `kind` created at or before T: greatest(created_sim_time,
    its latest `history` sim_time <= T over every property of the kind,
    deactivated_at when <= T), grouped by record_id with each component the
    greatest over the record's rows, so one row per record_id even on a
    row-duplicated emit. Membership activity is not a component. A join
    relation with no ORDER BY. Reads `main."records__<kind>"` and
    `main."history"` schema-qualified and bounds both by T: it is composed
    inside the truncated records presenter, under the shadow wrap, where a
    bare name would bind the presenter's own relation.

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        at_sim_time: Inclusive position T (ns).

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS.
    """
    return _build_recorded_trail_sql(
        fork_path, kind, f'main."records__{kind}"', 'main."history"', at_sim_time
    )


def build_recorded_trail_end_sql(fork_path: str, kind: str) -> str:
    """The recorded trail at the tape's end: no horizon predicate; one row
    per record_id, grouped as the horizoned entry point is. Reads
    `records__<kind>` and `history` by bare name, so composed under the
    truncated tape's shadow wrap it is the trail at the truncation.

    Args:
        fork_path: The sole branch.
        kind: The records kind.

    Returns:
        A SELECT of RECORDED_TRAIL_COLUMNS.
    """
    return _build_recorded_trail_sql(
        fork_path, kind, f'"records__{kind}"', '"history"', None
    )
