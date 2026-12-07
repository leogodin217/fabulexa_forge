"""Data-bearing emit scaffold for playback event-stream tests.

`_fixtures.py` is sidecar-only (resolve_selection needs no data); the event
stream reads real rows, so this module builds an in-process emit with actual
records, membership and `history` tables -- generic over an arbitrary set of
record kinds and membership tables so one builder serves the whole Phase 6
test matrix.

Every emit is written through `exporters.streaming._helpers.write_positional_emit`,
whose docstring lists what the base-format contract forces: each kind a
listed-origin declared type, a `queue`-owned collection the engine kind
`engine__queue`'s `waiters`, any other collection its owner's
`capacity__holders`, and `join_index` derived from the rows. The adapter
writes no creation seeds (the streaming goldens are its evidence), so this
builder writes the seeds of the capacity block the adapter declares on each
collection owner; seeds of author-declared tracked properties are each
test's scenario data.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from exporters.streaming._helpers import (
    QUEUE_KIND,
    collection_of,
    write_positional_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"

CAPACITY_SEEDS: tuple[tuple[str, str | None], ...] = (
    ("capacity__units", "1"),
    ("capacity__allocated", "0"),
    ("capacity__queue", None),
)
"""The creation values of the capacity block's tracked columns, as the adapter
declares the block (one unit, none allocated, no queue), in `history`'s
property naming."""


class RecordSpec:
    """One records__<kind> table's columns and rows."""

    def __init__(
        self, kind: str, cols: list[dict[str, object]], rows: list[tuple[Any, ...]]
    ) -> None:
        self.kind = kind
        self.cols = cols
        self.rows = rows


class MembershipSpec:
    """One membership__<owner_kind>__<property> table's columns and rows."""

    def __init__(
        self,
        owner_kind: str,
        property_name: str,
        cols: list[dict[str, object]],
        rows: list[tuple[Any, ...]],
    ) -> None:
        self.owner_kind = owner_kind
        self.property_name = property_name
        self.cols = cols
        self.rows = rows


def build_data_emit(
    tmp_path: Path,
    records: list[RecordSpec],
    memberships: list[MembershipSpec] | None = None,
    history_rows: list[tuple[Any, ...]] | None = None,
    branches: list[dict[str, object]] | None = None,
    extra: dict[str, object] | None = None,
) -> Path:
    """Build a multi-table emit: N record kinds, N membership tables, history.

    Args:
        tmp_path: pytest tmp_path — both run.duckdb and base.json land here.
        records: One entry per records__<kind> table.
        memberships: One entry per membership__<owner>__<property> table.
        history_rows: Rows for the shared 'history' table (always created);
            the capacity block's creation seeds are appended to them.
        branches: Sidecar branches list; defaults to a single trunk branch.
        extra: Extra top-level sidecar fields (e.g. enum_domains).

    Returns:
        tmp_path, ready for open_emit.
    """
    return write_positional_emit(
        tmp_path,
        records={record.kind: (record.cols, record.rows) for record in records},
        memberships={
            (membership.owner_kind, membership.property_name): (
                membership.cols,
                membership.rows,
            )
            for membership in memberships or []
        },
        history=[
            *(history_rows or []),
            *capacity_seed_rows(records, memberships or []),
        ],
        branches=branches,
        extra=extra,
    )


def capacity_seed_rows(
    records: list[RecordSpec], memberships: list[MembershipSpec]
) -> list[tuple[Any, ...]]:
    """The capacity block's creation seeds for every collection owner's records.

    The adapter gives each owner of a collection other than the queue's
    `waiters` the unit-capacity block; each of that owner's records gets one
    `history` row per tracked capacity column at its own `created_sim_time`.

    Args:
        records: The emit's records tables.
        memberships: The emit's membership tables.

    Returns:
        `(fork_path, kind, record_id, property, sim_time, value)` rows, by
        records table, then row, then `CAPACITY_SEEDS`.
    """
    owners = [
        membership.owner_kind
        for membership in memberships
        if collection_of(membership.owner_kind)[0] != QUEUE_KIND
    ]
    seeds: list[tuple[Any, ...]] = []
    for record in records:
        if record.kind not in owners:
            continue
        names = [str(column["name"]) for column in record.cols]
        for row in record.rows:
            values = dict(zip(names, row, strict=True))
            seeds.extend(
                (
                    values["fork_path"],
                    record.kind,
                    values["record_id"],
                    prop,
                    values["created_sim_time"],
                    value,
                )
                for prop, value in CAPACITY_SEEDS
            )
    return seeds
