"""The versioned-intervals derivation: history → one row per (record_id, version).

Canonical relation: one row per (record_id, version) interval for a kind, over a
set of history-tracked properties. Version boundaries are the union of the tracked
properties' change points in history, deduplicated on (record_id, sim_time,
tie_ordinal): a same-instant tie of k rows gives k boundaries, versions 1..k-1
zero-length. Each prop__<p> is the property's value at its boundary by the
tie-ranked window carry (codec VARCHAR). Ordered (record_id, version_start,
tie_ordinal). Under a tape's-end bound (`reconcile_at`) the relation is per
records row and closes each disagreeing row with a closing version (design doc
§ Mechanism 3, Reconciliation; Decision 23).

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
sibling derivations residents, and stdlib. Never imports exporters.*, nor
config at runtime (its `PredicateValue` is TYPE_CHECKING only).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations.properties import (
    TIE_PROBE_RANK_COLUMN,
    build_tie_counts_sql,
    build_tracked_carry_sql,
    records_cell_history_value_sql,
    tie_probe_rank_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    TIE_ORDINAL_COLUMN,
    build_records_row_ordinal_sql,
)
from fabulexa_forge.derivations.tape_end import build_tape_end_disagreement_sql
from fabulexa_forge.reader.relations import build_records_relation_sql

#: The fixed canonical columns; one prop__<p> column per tracked property follows,
#: in the kind's sidecar column-declaration order.
VERSIONED_INTERVAL_COLUMNS: tuple[str, ...] = (
    "record_id",
    "version_start",
    "version_end",
    TIE_ORDINAL_COLUMN,
)


def _build_boundaries_cte(
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter_sql: str | None,
) -> str:
    """Build the _boundaries CTE: (record_id, sim_time) change points, tie-counted.

    One row per (record_id, sim_time) where some tracked property has a
    history row under the given kind and fork_path, with tie_count, the
    largest number of rows any one of them has there (build_tie_counts_sql).
    When a records filter is supplied, boundaries are restricted (semi-join)
    to the record_ids that filter selects — history carries no records columns
    to filter on, so the restriction reads through the reader records
    relation.

    Args:
        fork_path: The sole branch fork_path (from require_single_branch).
        kind: The record kind whose history is reconstructed.
        tracked_properties: Non-empty set of history-tracked property names.
        records_filter_sql: A SELECT over records__<kind> whose record_ids bound
            the boundary set (filtered sources), or None for all
            records of the kind.

    Returns:
        SQL for the _boundaries CTE body (without the WITH keyword): record_id,
        sim_time, tie_count.
    """
    boundaries = build_tie_counts_sql(
        fork_path, kind, sorted(tracked_properties), kept_keys={}
    )
    if records_filter_sql is not None:
        boundaries = (
            f"SELECT * FROM ({boundaries})"
            f' WHERE "record_id" IN (SELECT "record_id" FROM ({records_filter_sql}))'
        )
    return boundaries


def _build_versioned_cte(boundaries_alias: str) -> str:
    """Build the _versioned CTE: each boundary's k sub-boundaries and their ends.

    A boundary of tie_count k expands into tie_ordinal 1..k; version_end is
    LEAD(sim_time) in (sim_time, tie_ordinal) order, so versions 1..k-1 end at
    their own instant (zero length) and version k at the next instant's
    boundary. Each row carries its carry probe rank (tie_probe_rank_sql).

    Args:
        boundaries_alias: The alias of the boundaries CTE to read from.

    Returns:
        SQL for the _versioned CTE body: VERSIONED_INTERVAL_COLUMNS, then the
        probe rank.
    """
    tie = f'"{TIE_ORDINAL_COLUMN}"'
    probe_rank = tie_probe_rank_sql(tie, '"tie_count"')
    expanded = (
        f'SELECT "record_id", "sim_time", "tie_count",'
        f' unnest(generate_series(CAST(1 AS BIGINT), "tie_count")) AS {tie}'
        f' FROM "{boundaries_alias}"'
    )
    return (
        f'SELECT "record_id", "sim_time" AS "version_start",'
        ' LEAD("sim_time") OVER ('
        f'PARTITION BY "record_id" ORDER BY "sim_time", {tie}'
        f') AS "version_end", {tie},'
        f' {probe_rank} AS "{TIE_PROBE_RANK_COLUMN}"'
        f" FROM ({expanded})"
    )


def _ordered_tracked_properties(
    sidecar: "Sidecar",
    kind: str,
    tracked_properties: frozenset[str],
) -> list[str]:
    """Return tracked properties in sidecar column-declaration order.

    Queries the sidecar column list for records__<kind> to determine order.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.
        tracked_properties: The set of tracked property names (without prop__ prefix).

    Returns:
        Property names in sidecar column-declaration order, restricted to
        tracked_properties.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent
    ordered: list[str] = []
    for col in cols:
        if col.name.startswith("prop__"):
            prop = col.name[len("prop__") :]
            if prop in tracked_properties:
                ordered.append(prop)
    # Include any tracked properties not found in records (defensive; shouldn't happen)
    seen = set(ordered)
    for prop in sorted(tracked_properties):
        if prop not in seen:
            ordered.append(prop)
    return ordered


def build_versions_per_row_sql(
    versions_sql: str, rows_sql: str, prop_columns: Sequence[str]
) -> str:
    """Repeat each record's versions on every records row of the record.

    `versions_sql` LEFT JOIN `rows_sql` on record_id: a record's versions
    once per records row, each carrying the row's ROW_ORDINAL_COLUMN; a
    version whose record has no records row in `rows_sql` once, its
    row_ordinal NULL.

    Args:
        versions_sql: A per-record versioned-intervals SELECT
            (VERSIONED_INTERVAL_COLUMNS and `prop_columns`).
        rows_sql: A SELECT of records rows carrying record_id and
            ROW_ORDINAL_COLUMN (build_records_row_ordinal_sql).
        prop_columns: The `prop__<p>` columns of `versions_sql` to carry.

    Returns:
        A SELECT of VERSIONED_INTERVAL_COLUMNS, ROW_ORDINAL_COLUMN, then
        `prop_columns`. No ORDER BY.
    """
    select_cols = ", ".join(
        [f'"_v"."{col}"' for col in VERSIONED_INTERVAL_COLUMNS]
        + [f'"_r"."{ROW_ORDINAL_COLUMN}"']
        + [f'"_v"."{col}"' for col in prop_columns]
    )
    return (
        f'SELECT {select_cols} FROM ({versions_sql}) AS "_v"'
        f' LEFT JOIN ({rows_sql}) AS "_r" ON "_r"."record_id" = "_v"."record_id"'
    )


def _build_record_versions_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    ordered_props: list[str],
    records_filter: Mapping[str, PredicateValue],
) -> str:
    """The per-record versioned relation (build_versioned_intervals_sql, None).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The record kind.
        tracked_properties: The versioned properties.
        ordered_props: `tracked_properties` in sidecar column order.
        records_filter: The records-row restriction; empty applies none.

    Returns:
        A complete SELECT: VERSIONED_INTERVAL_COLUMNS, then prop__<p> per
        `ordered_props`; ordered (record_id, version_start, tie_ordinal).
    """
    records_filter_sql: str | None = None
    if records_filter:
        records_filter_sql = build_records_relation_sql(
            sidecar=sidecar,
            fork_path=fork_path,
            kind=kind,
            records_filter=records_filter,
        )

    boundaries_sql = _build_boundaries_cte(
        fork_path, kind, tracked_properties, records_filter_sql
    )
    versioned_sql = _build_versioned_cte("_boundaries")
    carry_sql = build_tracked_carry_sql(
        fork_path,
        kind,
        ordered_props,
        "_versioned",
        "version_start",
        TIE_PROBE_RANK_COLUMN,
        VERSIONED_INTERVAL_COLUMNS,
    )

    select_cols = ", ".join(
        [f'"{col}"' for col in VERSIONED_INTERVAL_COLUMNS]
        + [f'"_v{index}" AS "prop__{prop}"' for index, prop in enumerate(ordered_props)]
    )

    return (
        f"WITH"
        f' "_boundaries" AS ({boundaries_sql}),'
        f' "_versioned" AS ({versioned_sql})'
        f" SELECT {select_cols}"
        f" FROM ({carry_sql})"
        f' ORDER BY "record_id", "version_start", "{TIE_ORDINAL_COLUMN}"'
    )


def _build_closing_versions_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    ordered_props: list[str],
    reconcile_at: int,
) -> str:
    """One closing version per disagreeing records row (Decision 23).

    Reads the enclosing WITH's "_rows" (the records rows, numbered and
    filtered) and "_record_versions" (the per-record versions). Each "_rows"
    row build_tape_end_disagreement_sql names over `ordered_props` at
    `reconcile_at` gets a version starting at `reconcile_at`, ranked after
    every `history` row there (tie_ordinal one past the record's last version
    starting at `reconcile_at`, else 1), carrying the row's cells in their
    history value form (records_cell_history_value_sql). version_end is NULL;
    the caller derives it.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The record kind.
        ordered_props: The versioned properties, in sidecar column order.
        reconcile_at: The tape's end.

    Returns:
        A SELECT of VERSIONED_INTERVAL_COLUMNS, ROW_ORDINAL_COLUMN, then
        prop__<p> per `ordered_props`. No ORDER BY.

    Raises:
        ExportError, SidecarStructureError: As
            build_tape_end_disagreement_sql.
    """
    disagreement_sql = build_tape_end_disagreement_sql(
        sidecar, fork_path, kind, ordered_props, reconcile_at, kept_keys={}
    )
    cells = ", ".join(
        records_cell_history_value_sql(
            sidecar.column(f"records__{kind}", f"prop__{prop}"), "_rec"
        )
        + f' AS "prop__{prop}"'
        for prop in ordered_props
    )
    tie = f'"{TIE_ORDINAL_COLUMN}"'
    row_ordinal = f'"{ROW_ORDINAL_COLUMN}"'
    last_ties_sql = (
        f'SELECT "record_id", max({tie}) AS "_last_tie" FROM "_record_versions"'
        f' WHERE "version_start" = {reconcile_at} GROUP BY "record_id"'
    )
    return (
        f'SELECT "_rec"."record_id",'
        f' CAST({reconcile_at} AS BIGINT) AS "version_start",'
        ' CAST(NULL AS BIGINT) AS "version_end",'
        f' COALESCE("_ties"."_last_tie", 0) + 1 AS {tie},'
        f' "_rec".{row_ordinal}, {cells}'
        ' FROM "_rows" AS "_rec"'
        f' JOIN ({disagreement_sql}) AS "_d"'
        ' ON "_d"."record_id" = "_rec"."record_id"'
        f' AND "_d".{row_ordinal} = "_rec".{row_ordinal}'
        f' LEFT JOIN ({last_ties_sql}) AS "_ties"'
        ' ON "_ties"."record_id" = "_rec"."record_id"'
    )


def build_versioned_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, PredicateValue],
    *,
    reconcile_at: int | None,
) -> str:
    """One row per (record_id, version) over tracked_properties, ties expanded.

    Version boundaries are the union of the tracked properties' change
    points, deduplicated on (record_id, sim_time, tie_ordinal) and, when
    records_filter is non-empty, restricted to the record_ids it selects (a
    semi-join on the reader records relation): at an instant where some
    tracked property has k history rows the record has k boundaries,
    tie_ordinal 1..k. Versions 1..k-1 at t are zero-length (version_start =
    version_end = t); version k runs to the next boundary (NULL when last).
    Each tracked property's value at boundary (t, j) is read through
    build_tracked_carry_sql at tie rank j for j < k and NULL rank for j = k:
    its tie-order row min(j, n) (NULLs first, then values descending in
    VARCHAR order), the as-of winner at k; NULL carried as NULL. Projected as
    prop__<p>, codec VARCHAR, in sidecar column order. An exact duplicate
    history row is a k = 2 tie: it adds a zero-length version carrying the
    same value; a duplicated records row adds no version row. On an emit
    without same-instant ties every row is tie_ordinal 1. Ordered by
    (record_id, version_start, tie_ordinal).

    With `reconcile_at` (the tape's end), the relation is per records row
    (the doc's closing version, Decision 23): every records row of the kind
    (after `records_filter`, numbered before it,
    `build_records_row_ordinal_sql`) carries its record's versions, keyed
    `(record_id, row_ordinal)` (build_versions_per_row_sql; a version whose
    record has no records row keeps a NULL row_ordinal). A row that
    `build_tape_end_disagreement_sql` names over `tracked_properties` at
    `reconcile_at` gets a closing version: a boundary at `reconcile_at`
    ranked after every `history` row there, carrying the row's cells (codec
    VARCHAR, an any-kind cell as `<kind>:<id>`) for every tracked property.
    The version current at `reconcile_at` ends there; a version already
    starting at `reconcile_at` is followed at its next tie_ordinal; the
    closing version runs to the next boundary (a post-slice `history` row)
    else NULL. A record with no `history` row for `tracked_properties` (an
    `insert_rows` phantom) has no version, so a disagreeing phantom gets the
    closing version alone. `None` is byte-identical to the per-record text
    (no row_ordinal column).

    Static columns and per-source-type CAST are the mode's representation,
    not this relation: the mode composes a records relation and LEFT JOINs
    it for them. Single-property → the history-interval grain; many → SCD-2
    wide.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind whose history is reconstructed.
        tracked_properties: The history-tracked properties forming version
            boundaries; non-empty, pre-validated by the mode.
        records_filter: Column -> required value or list of alternatives
            restricting the record set (the dimensional source.where); an
            empty mapping applies no restriction. Passed explicitly; no default.
        reconcile_at: The tape's end the closing versions reconcile at, or
            None for the per-record relation. Passed explicitly; no default.

    Returns:
        A complete SELECT: VERSIONED_INTERVAL_COLUMNS, then `row_ordinal`
        when `reconcile_at` is given, then prop__<p> per tracked property in
        sidecar order; ordered (record_id, version_start, tie_ordinal),
        row_ordinal after tie_ordinal when present.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        SidecarStructureError: A records_filter column's sidecar type is not
            a type name (from the reader records relation).
        ExportError, SidecarStructureError: Under `reconcile_at`, as
            build_tape_end_disagreement_sql.
    """
    ordered_props = _ordered_tracked_properties(sidecar, kind, tracked_properties)
    record_versions_sql = _build_record_versions_sql(
        sidecar, fork_path, kind, tracked_properties, ordered_props, records_filter
    )
    if reconcile_at is None:
        return record_versions_sql

    prop_columns = [f"prop__{prop}" for prop in ordered_props]
    rows_sql = build_records_row_ordinal_sql(sidecar, fork_path, kind, records_filter)
    per_row_sql = build_versions_per_row_sql(
        'SELECT * FROM "_record_versions"', 'SELECT * FROM "_rows"', prop_columns
    )
    closing_sql = _build_closing_versions_sql(
        sidecar, fork_path, kind, ordered_props, reconcile_at
    )
    tie = f'"{TIE_ORDINAL_COLUMN}"'
    row_ordinal = f'"{ROW_ORDINAL_COLUMN}"'
    select_cols = ", ".join(
        [
            '"record_id"',
            '"version_start"',
            'LEAD("version_start") OVER ('
            f'PARTITION BY "record_id", {row_ordinal}'
            f' ORDER BY "version_start", {tie}) AS "version_end"',
            tie,
            row_ordinal,
        ]
        + [f'"{col}"' for col in prop_columns]
    )
    return (
        f'WITH "_record_versions" AS ({record_versions_sql}),'
        f' "_rows" AS ({rows_sql})'
        f" SELECT {select_cols}"
        f" FROM ({per_row_sql} UNION ALL {closing_sql})"
        f' ORDER BY "record_id", "version_start", {tie}, {row_ordinal}'
    )
