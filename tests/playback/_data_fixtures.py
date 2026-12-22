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
test's scenario data. A membership owner the scenario gives no records row
gets one (`with_owner_rows`), with its seeds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from _support.sidecar_builder import key_space, partition_key

from exporters.streaming._helpers import (
    QUEUE_KIND,
    UNIT_QUEUE,
    collection_of,
    write_positional_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"

CAPACITY_SEEDS: tuple[tuple[str, str], ...] = (
    ("capacity__units", "1"),
    ("capacity__allocated", "0"),
)
"""The creation values of the capacity block's tracked columns but the queue,
as the adapter declares the block (one unit, none allocated), in `history`'s
property naming. The queue's seed is the branch's queue (`unit_queues`)."""


def counter_keys(kind: str) -> dict[str, object]:
    """The `presentation_keys` extra declaring `kind`'s `presentation_id` an
    unprefixed counter, distinct across the emit (C25)."""
    return {
        "presentation_keys": {
            kind: {
                "key": partition_key(key_space("counter", prefix="", width=0, start=1))
            }
        }
    }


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
        records: One entry per records__<kind> table; a membership owner
            without a row in its kind's table gets one.
        memberships: One entry per membership__<owner>__<property> table.
        history_rows: Rows for the shared 'history' table (always created);
            the added owners' seeds and the capacity block's creation seeds
            are appended to them.
        branches: Sidecar branches list; defaults to a single trunk branch.
        extra: Extra top-level sidecar fields (e.g. enum_domains).

    Returns:
        tmp_path, ready for open_emit.
    """
    records, owner_seeds = with_owner_rows(records, memberships or [])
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
            *owner_seeds,
            *capacity_seed_rows(records, memberships or []),
        ],
        branches=branches,
        extra=extra,
    )


def with_owner_rows(
    records: list[RecordSpec], memberships: list[MembershipSpec]
) -> tuple[list[RecordSpec], list[tuple[Any, ...]]]:
    """Give every membership owner lacking a records row one (contract C10).

    An added owner is created at its first join and stays active, its other
    columns NULL; its `record_index` continues the table's rows, by first join.

    Args:
        records: The emit's records tables.
        memberships: The emit's membership tables.

    Returns:
        The records tables with the owners appended, and the added owners'
        NULL creation seeds, one `history` row per tracked property.
    """
    completed: list[RecordSpec] = []
    seeds: list[tuple[Any, ...]] = []
    for record in records:
        names = [str(column["name"]) for column in record.cols]
        tracked = [
            str(column["name"]).removeprefix("prop__")
            for column in record.cols
            if column.get("temporal_class") == "tracked"
        ]
        present = {
            (values["fork_path"], values["record_id"])
            for values in (dict(zip(names, row, strict=True)) for row in record.rows)
        }
        joins = sorted(
            (row[2], position, row[0], row[1])
            for membership in memberships
            if membership.owner_kind == record.kind
            for position, row in enumerate(membership.rows)
        )
        rows = list(record.rows)
        for joined, _, fork_path, record_id in joins:
            if (fork_path, record_id) in present:
                continue
            present.add((fork_path, record_id))
            owner = {
                "fork_path": fork_path,
                "record_id": record_id,
                "created_sim_time": joined,
                "active": True,
                "last_mutation_sim_time": joined,
                "record_index": len(rows),
            }
            rows.append(tuple(owner.get(name) for name in names))
            seeds.extend(
                (fork_path, record.kind, record_id, prop, joined, None)
                for prop in tracked
            )
        completed.append(RecordSpec(record.kind, record.cols, rows))
    return completed, seeds


def capacity_seed_rows(
    records: list[RecordSpec], memberships: list[MembershipSpec]
) -> list[tuple[Any, ...]]:
    """The capacity block's creation seeds for every collection owner's records.

    The adapter gives each owner of a collection other than the queue's
    `waiters` the unit-capacity block; each of that owner's records gets one
    `history` row per tracked capacity column at its own `created_sim_time`,
    the queue's naming its branch's queue (`unit_queues`).

    Args:
        records: The emit's records tables.
        memberships: The emit's membership tables.

    Returns:
        `(fork_path, kind, record_id, property, sim_time, value)` rows, by
        records table, then row, then `CAPACITY_SEEDS`, then the queue.
    """
    queues = unit_queues(records)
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
                for prop, value in (
                    *CAPACITY_SEEDS,
                    ("capacity__queue", queues.get(values["fork_path"], UNIT_QUEUE)),
                )
            )
    return seeds


def unit_queues(records: list[RecordSpec]) -> dict[object, str]:
    """The queue the adapter points each branch's unit-capacity rows at: the
    branch's `engine__queue` row of least `record_index`; a branch absent here
    gets the adapter's added `UNIT_QUEUE` row.

    Args:
        records: The emit's records tables.

    Returns:
        The queue's record id by fork_path, for each branch with a queue row.
    """
    queues: dict[object, tuple[int, str]] = {}
    for record in records:
        if collection_of(record.kind)[0] != QUEUE_KIND:
            continue
        names = [str(column["name"]) for column in record.cols]
        for row in record.rows:
            values = dict(zip(names, row, strict=True))
            index = int(values["record_index"])
            least = queues.get(values["fork_path"])
            if least is None or index < least[0]:
                queues[values["fork_path"]] = (index, str(values["record_id"]))
    return {fork_path: record_id for fork_path, (_, record_id) in queues.items()}
