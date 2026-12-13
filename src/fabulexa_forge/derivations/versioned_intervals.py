"""The versioned-intervals derivation: history → one row per (record_id, version).

Canonical relation: one row per (record_id, version) interval for a kind, over a
set of history-tracked properties. Version boundaries are the union of the tracked
properties' change points in history, deduplicated on (record_id, sim_time,
tie_ordinal): a same-instant tie of k rows gives k boundaries, versions 1..k-1
zero-length. Each prop__<p> is the property's value at its boundary by the
tie-ranked window carry (codec VARCHAR). Ordered (record_id, version_start,
tie_ordinal).

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations.properties import (
    TIE_PROBE_RANK_COLUMN,
    build_tie_counts_sql,
    build_tracked_carry_sql,
    tie_probe_rank_sql,
)
from fabulexa_forge.derivations.row_state_events import TIE_ORDINAL_COLUMN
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
    boundaries = build_tie_counts_sql(fork_path, kind, sorted(tracked_properties))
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


def build_versioned_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, str | list[str]],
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

    Static columns and per-source-type CAST are the mode's representation,
    not this relation: the mode composes the reader records relation
    (build_records_relation_sql) and LEFT JOINs it on record_id for them.
    Single-property → the history-interval grain; many → SCD-2 wide.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind whose history is reconstructed.
        tracked_properties: The history-tracked properties forming version
            boundaries; non-empty, pre-validated by the mode.
        records_filter: Column -> required value or list of alternatives
            restricting the record set (the dimensional source.filter); an
            empty mapping applies no restriction. Passed explicitly; no default.

    Returns:
        A complete SELECT: VERSIONED_INTERVAL_COLUMNS, then prop__<p> per
        tracked property in sidecar order.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A records_filter column's sidecar type is not one the
            shared typed-literal renderer recognizes (from the reader records
            relation).
    """
    ordered_props = _ordered_tracked_properties(sidecar, kind, tracked_properties)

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
