"""Shared test helpers for exporters/streaming tests.

`write_positional_emit` is the one adapter the streaming, stream-playback,
mixer and CLI builders write through. Their scenarios were written as
positional row tuples over format-13 table layouts; the adapter names each
tuple's values by the caller's column list and hands declarations plus named
rows to `_support.sidecar_builder.write_emit`. It derives shape only; every
value is still the caller's, with these contract-forced mappings (the same
rules as the Doc 4 triage, docs/sprints/doc4-triage.md decision 1):

- A records kind becomes a declared type (role dimension, one `listed`
  origin) whose properties are the caller's `prop__` / `ref_index__` /
  `ref_kind__` columns; a `presentation_id` column declares the type's
  `presentation_id` at that column's type. Each row carries `origin`
  `listed` and `origin_number` NULL unless the layout names them.
- Authors can no longer declare collections. A collection owned by a kind
  named `queue` becomes the engine kind `engine__queue`, collection
  `waiters`; any other owner becomes a unit-capacity type whose collection
  is `capacity__holders` (its rows get one unit, none allocated, not
  retiring, no queue). The caller's element columns carry over verbatim.
  `history` rows and records rows of a remapped kind follow the rename.
- `join_index` is derived from the caller's rows: dense per owner, by
  `joined_sim_time`, ties in the order written (contract § Join order).
- A `member__<f>__kind` element column the caller declared without
  `references_kinds` (the schema now requires it) gets the distinct kinds its
  rows name; a column whose rows name none is left as written.
- A kind named by a reference but given no table gets a zero-row listed
  type, as the old builders' owner shells did.
- Each branch gains `replication: ""` (the schema requires it).
- Tracked columns get no creation-seed history row: the callers' history
  rows are the scenario, and `open_emit` runs no conformance check.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.anchor import EffectiveAnchor

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from _support.sidecar_builder import Defect

_UTC = timezone.utc

QUEUE_KIND = "engine__queue"
"""The engine kind a collection owned by `queue` becomes."""

WAITERS = "waiters"
"""`engine__queue`'s collection."""

HOLDERS = "capacity__holders"
"""The collection a unit-capacity owner carries."""

_LISTED = OriginDecl("listed", "listed")

_PROPERTY_PREFIXES = ("prop__", "ref_index__", "ref_kind__")

_MEMBERSHIP_LEAD = ("fork_path", "record_id", "joined_sim_time", "left_sim_time")

_HISTORY_NAMES = ("fork_path", "kind", "record_id", "property", "sim_time", "value")

_UNIT_CAPACITY_ROW: dict[str, object] = {
    "prop__capacity__units": 1,
    "prop__capacity__allocated": 0,
    "prop__capacity__retiring": False,
    "prop__capacity__queue": None,
    "ref_index__capacity__queue": None,
}


def make_anchor(
    start_instant: datetime | None = None,
) -> EffectiveAnchor:
    """Build an EffectiveAnchor with a known start_instant."""
    if start_instant is None:
        start_instant = datetime(2026, 1, 1, 0, 0, 0, tzinfo=_UTC)
    return EffectiveAnchor(
        start_instant=start_instant,
        timezone=ZoneInfo("UTC"),
    )


def collection_of(owner_kind: str) -> tuple[str, str]:
    """The (kind, property) a format-13 collection owned by `owner_kind` maps to."""
    if owner_kind == "queue":
        return QUEUE_KIND, WAITERS
    return owner_kind, HOLDERS


def _named(
    columns: Sequence[Mapping[str, object]], rows: Sequence[Sequence[Any]]
) -> list[dict[str, object]]:
    """Name each row tuple's values by `columns`."""
    names = [str(column["name"]) for column in columns]
    return [dict(zip(names, row, strict=True)) for row in rows]


def _with_join_index(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Number each owner's rows densely by `joined_sim_time`, ties as written."""
    counters: dict[tuple[object, object], int] = {}
    ordered = sorted(
        enumerate(rows),
        key=lambda pair: (
            str(pair[1]["fork_path"]),
            str(pair[1]["record_id"]),
            int(str(pair[1]["joined_sim_time"])),
            pair[0],
        ),
    )
    numbered: dict[int, dict[str, object]] = {}
    for position, row in ordered:
        owner = (row["fork_path"], row["record_id"])
        numbered[position] = {**row, "join_index": counters.get(owner, 0)}
        counters[owner] = counters.get(owner, 0) + 1
    return [numbered[position] for position in range(len(rows))]


def _with_member_kinds(
    elements: list[dict[str, object]], rows: Sequence[Mapping[str, object]]
) -> list[dict[str, object]]:
    """Give each `member__<f>__kind` column lacking `references_kinds` the
    distinct kinds its rows name (left as is when they name none)."""
    for column in elements:
        name = str(column["name"])
        if not (name.startswith("member__") and name.endswith("__kind")):
            continue
        kinds = sorted({str(row[name]) for row in rows if row[name] is not None})
        if "references_kinds" not in column and kinds:
            column["references_kinds"] = kinds
    return elements


def _referenced_kinds(columns: Sequence[Mapping[str, object]]) -> list[str]:
    """Every kind a column list names through `references` / `references_kinds`."""
    kinds: list[str] = []
    for column in columns:
        targets = column.get("references_kinds", [])
        if "references" in column:
            targets = [column["references"]]
        assert isinstance(targets, list)
        kinds.extend(str(target) for target in targets)
    return kinds


def write_positional_emit(
    dest: Path,
    *,
    records: Mapping[
        str, tuple[Sequence[Mapping[str, object]], Sequence[Sequence[Any]]]
    ] = {},
    memberships: Mapping[
        tuple[str, str],
        tuple[Sequence[Mapping[str, object]], Sequence[Sequence[Any]]],
    ] = {},
    history: Sequence[Sequence[Any]] = (),
    branches: Sequence[Mapping[str, object]] | None = None,
    slice_at: int = 9999,
    extra: Mapping[str, object] | None = None,
    defect: Defect | None = None,
) -> Path:
    """Write one fixture emit from format-13-shaped positional tables.

    Args:
        dest: The emit directory.
        records: Kind -> (column layout, row tuples). The layout is the old
            records column list in row-tuple order; its structural entries
            only name tuple positions.
        memberships: (owner kind, old property) -> (column layout, row
            tuples). The layout starts with fork_path, record_id,
            joined_sim_time, left_sim_time; the rest are element columns.
        history: (fork_path, kind, record_id, property, sim_time, value)
            tuples.
        branches: The branches list; None gives one trunk at `slice_at`.
        slice_at: The trunk's `slice_at` when `branches` is None.
        extra: Further top-level sidecar blocks, verbatim.
        defect: The one named defect of a negative fixture.

    Returns:
        `dest`.

    Raises:
        ValueError: Two old collections map onto one owner's single
            collection (format 15 cannot express it), or the builder refuses
            a declaration or row.
    """
    owners: dict[str, tuple[str, list[dict[str, object]], list[dict[str, object]]]] = {}
    for (owner_kind, old_property), (columns, row_tuples) in memberships.items():
        kind, collection = collection_of(owner_kind)
        if kind in owners:
            raise ValueError(
                f"collections {owner_kind}.{old_property} and another of "
                f"{owner_kind!r} both map to {kind}.{collection}"
            )
        lead = [str(column["name"]) for column in columns[: len(_MEMBERSHIP_LEAD)]]
        assert tuple(lead) == _MEMBERSHIP_LEAD, lead
        elements = [
            dict(column)
            for column in columns[len(_MEMBERSHIP_LEAD) :]
            if column["name"] != "join_index"
        ]
        named = _named(columns, row_tuples)
        if not any(column["name"] == "join_index" for column in columns):
            named = _with_join_index(named)
        owners[kind] = (collection, _with_member_kinds(elements, named), named)

    renamed = {old: collection_of(old)[0] for old, _ in memberships}
    layouts = {renamed.get(kind, kind): pair for kind, pair in records.items()}
    referenced = [
        kind
        for columns, _ in (*layouts.values(), *((e, ()) for _, e, _ in owners.values()))
        for kind in _referenced_kinds(columns)
    ]
    needs_queue = any(kind != QUEUE_KIND for kind in owners)
    all_kinds = dict.fromkeys(
        [*layouts, *owners, *([QUEUE_KIND] if needs_queue else []), *referenced]
    )

    types: list[TypeDecl] = []
    engine_kinds: list[EngineKindDecl] = []
    rows: dict[str, list[dict[str, object]]] = {}
    for kind in all_kinds:
        columns, row_tuples = layouts.get(kind, ((), ()))
        properties = tuple(
            dict(column)
            for column in columns
            if str(column["name"]).startswith(_PROPERTY_PREFIXES)
        )
        named = _named(columns, row_tuples)
        owned = owners.get(kind)
        if kind == QUEUE_KIND:
            engine_kinds.append(
                EngineKindDecl(
                    name=QUEUE_KIND,
                    role="dimension",
                    description="A wait line.",
                    columns=properties,
                    element_columns={WAITERS: tuple(owned[1])}
                    if owned is not None
                    else {WAITERS: ()},
                )
            )
            origin = "engine"
        else:
            capacity = owned is not None
            types.append(
                TypeDecl(
                    name=kind,
                    role="dimension",
                    origins=(_LISTED,),
                    properties=properties,
                    capacity="units" if capacity else None,
                    queue={"discipline": "fifo", "on_full": "queue"}
                    if capacity
                    else None,
                    presentation_id_type=next(
                        (
                            str(column["type"])
                            for column in columns
                            if column["name"] == "presentation_id"
                        ),
                        None,
                    ),
                    element_columns={HOLDERS: tuple(owned[1])}
                    if owned is not None
                    else {},
                )
            )
            origin = "listed"
            if capacity:
                named = [{**_UNIT_CAPACITY_ROW, **row} for row in named]
        rows[f"records__{kind}"] = [
            {"origin": origin, "origin_number": None, **row} for row in named
        ]
        if owned is not None:
            rows[f"membership__{kind}__{owned[0]}"] = owned[2]

    rows["history"] = [
        {**row, "kind": renamed.get(str(row["kind"]), row["kind"])}
        for row in _named([{"name": n} for n in _HISTORY_NAMES], history)
    ]
    write_emit(
        dest,
        types=types,
        engine_kinds=engine_kinds,
        rows=rows,
        branches=[
            {"replication": "", **branch}
            for branch in (
                branches
                if branches is not None
                else [{"fork_path": "trunk", "parent": None, "slice_at": slice_at}]
            )
        ],
        extra=extra,
        defect=defect,
    )
    return dest
