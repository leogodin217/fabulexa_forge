"""The versioned-intervals derivation: history → one row per (record_id, version).

Canonical relation: one row per (record_id, version) interval for a kind, over a
set of history-tracked properties. Version boundaries are the union of the tracked
properties' change points in history, set-deduplicated on (record_id, sim_time).
Each prop__<p> is the property's value at version_start by the as-of rule
(the shared window carry; codec VARCHAR). Ordered (record_id, version_start).

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import _sql_literal
from fabulexa_forge.derivations.properties import build_tracked_carry_sql
from fabulexa_forge.reader.relations import build_records_relation_sql

#: The fixed canonical columns; one prop__<p> column per tracked property follows,
#: in the kind's sidecar column-declaration order.
VERSIONED_INTERVAL_COLUMNS: tuple[str, ...] = (
    "record_id",
    "version_start",
    "version_end",
)


def _build_boundaries_cte(
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter_sql: str | None,
) -> str:
    """Build the _boundaries CTE: deduplicated (record_id, sim_time) change points.

    UNIONs history rows for every tracked property under the given kind and
    fork_path, then SELECT DISTINCTs on (record_id, sim_time) to collapse
    same-sim_time boundaries from different properties into one. When a records
    filter is supplied, boundaries are restricted (semi-join) to the record_ids
    that filter selects — history carries no records columns to filter on, so
    the restriction reads through the reader records relation.

    Args:
        fork_path: The sole branch fork_path (from require_single_branch).
        kind: The record kind whose history is reconstructed.
        tracked_properties: Non-empty set of history-tracked property names.
        records_filter_sql: A SELECT over records__<kind> whose record_ids bound
            the boundary set (filtered sources), or None for all
            records of the kind.

    Returns:
        SQL for the _boundaries CTE body (without the WITH keyword).
    """
    selects: list[str] = []
    for prop in sorted(tracked_properties):
        selects.append(
            f'SELECT "record_id", "sim_time" FROM "history"'
            f' WHERE "fork_path" = {_sql_literal(fork_path)}'
            f' AND "kind" = {_sql_literal(kind)}'
            f' AND "property" = {_sql_literal(prop)}'
        )
    union_sql = " UNION ALL ".join(selects)
    boundaries = f'SELECT DISTINCT "record_id", "sim_time" FROM ({union_sql})'
    if records_filter_sql is not None:
        boundaries += (
            f' WHERE "record_id" IN (SELECT "record_id" FROM ({records_filter_sql}))'
        )
    return boundaries


def _build_versioned_cte(boundaries_alias: str) -> str:
    """Build the _versioned CTE: boundaries with LEAD(sim_time) as version_end.

    Args:
        boundaries_alias: The alias of the boundaries CTE to read from.

    Returns:
        SQL for the _versioned CTE body.
    """
    return (
        f'SELECT "record_id", "sim_time" AS "version_start",'
        f' LEAD("sim_time") OVER ('
        f'PARTITION BY "record_id" ORDER BY "sim_time"'
        f') AS "version_end"'
        f' FROM "{boundaries_alias}"'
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
    """Build the canonical versioned-intervals SELECT for a kind over history.

    One row per (record_id, version_start). Version boundaries are the union
    of the tracked properties' change points, set-deduplicated on (record_id,
    sim_time) and, when records_filter is non-empty, restricted to the
    record_ids it selects (a semi-join on the reader records relation).
    version_end is the next boundary (NULL on a record's last version). Each
    tracked property's value at version_start is read by the as-of rule
    through build_tracked_carry_sql (probes: the versioned rows, probe time
    version_start): the latest row at or before version_start, NULL carried
    as NULL, same-instant ties to the least value. No ASOF JOIN remains.
    Projected as prop__<p>, codec VARCHAR, in sidecar column order. A
    duplicated history or records row adds no version row. Ordered by
    (record_id, version_start).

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
        A complete SELECT: record_id, version_start, version_end, then
        prop__<p> per tracked property.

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
        f' ORDER BY "record_id", "version_start"'
    )
