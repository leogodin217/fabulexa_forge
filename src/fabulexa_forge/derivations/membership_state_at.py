"""Membership-state-at derivation: point-in-time membership containment fold.

Canonical relation: one row per interval of the membership table for
(owner_kind, property) that contains a constant horizon — the point-in-time
counterpart to membership-events (membership_events.py). Reuses that module's
column-order resolver so both folds' payload shapes are one source of truth.

Layer-direction invariant: imports only the reader, fabulexa_forge.errors, and
stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import _sql_literal
from fabulexa_forge.derivations.membership_events import (
    JOIN_INDEX_COLUMN,
    resolve_membership_columns,
)

#: Canonical leading columns of the membership-state-at fold, in order.
#: joined_sim_time is the raw containment-interval start (ns); join_index is the
#: row's key component beside record_id (BIGINT, never cast); left_sim_time is
#: never projected. Field-value columns from resolve_membership_columns follow.
MEMBERSHIP_STATE_AT_COLUMNS: tuple[str, ...] = (
    "record_id",
    "joined_sim_time",
    JOIN_INDEX_COLUMN,
)


def build_membership_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...],
    horizon_ns: int,
    *,
    ordered: bool,
) -> str:
    """Build the canonical membership containment SELECT at one horizon.

    One row per interval of the membership table Sidecar.membership_table(
    owner_kind, property_name) locates containing the exclusive horizon:
    joined_sim_time < horizon_ns AND (left_sim_time IS NULL OR left_sim_time
    >= horizon_ns). Columns are
    MEMBERSHIP_STATE_AT_COLUMNS -- record_id (the owner), joined_sim_time (raw
    ns), join_index (BIGINT, never cast) -- plus each selected element-schema
    field's column shape (scalar elem__<f>, or the reference pair
    member__<f>__kind / member__<f>__id) in resolve_membership_columns order,
    each cast to codec VARCHAR. left_sim_time is never projected (future state
    relative to the horizon). Declared order (joined_sim_time, record_id,
    join_index, <field tail>): join_index, with record_id the row's key, orders
    one owner's members by the engine's join order; the field tail (each
    CAST(... AS VARCHAR) NULLS FIRST) only orders a corrupted emit's repeated
    join_index. Matches build_membership_events_sql, so both halves of a
    playback seek (snapshot, then events) agree on one order. Total over
    structurally-conformant input: distorted intervals answer
    deterministically, never error.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        owner_kind: The membership table's owner kind.
        property_name: The membership table's collection property.
        fields: Selected element-schema field names (bare); may be empty
            (owner identity + joined_sim_time only).
        horizon_ns: The exclusive containment horizon in sim-time ns; >= 0.
        ordered: True returns the statement with its declared `ORDER BY`;
            False returns the same statement without its trailing `ORDER BY`,
            for a caller that filters and orders at its own outermost `SELECT`.
            Required: every caller states it.

    Returns:
        A SELECT producing MEMBERSHIP_STATE_AT_COLUMNS plus the selected field
        columns; under `ordered`, deterministic in the declared order.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind,
            property_name).
        ExportError: A selected field resolves to no elem__/member__ column
            shape on the table.
    """
    table_name = sidecar.membership_table(owner_kind, property_name).name
    # validates fields
    payload_cols = resolve_membership_columns(
        sidecar, owner_kind, property_name, fields
    )
    # payload_cols[0] == "record_id"; remainder are field columns

    fp_lit = _sql_literal(fork_path)

    select_parts = [
        *(f'"{col}"' for col in MEMBERSHIP_STATE_AT_COLUMNS),
        *(f'CAST("{col}" AS VARCHAR) AS "{col}"' for col in payload_cols[1:]),
    ]
    select_sql = ", ".join(select_parts)

    order_parts = ['"joined_sim_time"', '"record_id"', f'"{JOIN_INDEX_COLUMN}"']
    for col in payload_cols[1:]:
        order_parts.append(f'CAST("{col}" AS VARCHAR) NULLS FIRST')
    order_by = ", ".join(order_parts)

    statement = (
        f'SELECT {select_sql} FROM "{table_name}"'
        f' WHERE "fork_path" = {fp_lit}'
        f' AND "joined_sim_time" < {horizon_ns}'
        f' AND ("left_sim_time" IS NULL OR "left_sim_time" >= {horizon_ns})'
    )
    if not ordered:
        return statement
    return f"{statement} ORDER BY {order_by}"
