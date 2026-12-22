"""Shared test helpers for exporters/streaming tests.

`write_positional_emit` is the one adapter the streaming, stream-playback,
mixer and CLI builders write through. Their scenarios were written as
positional row tuples over records and membership table layouts; the
adapter names each tuple's values by the caller's column list and hands
declarations plus named rows to `_support.sidecar_builder.write_emit`. It derives shape only; every
value is still the caller's, with these contract-forced mappings:

- A records kind becomes a declared type (role dimension, one `listed`
  origin) whose properties are the caller's `prop__` / `ref_index__` /
  `ref_kind__` columns; a `presentation_id` column declares the type's
  `presentation_id` at that column's type. Each row carries `origin`
  `listed` and `origin_number` NULL unless the layout names them.
- Authors can no longer declare collections. A collection owned by
  `engine__queue` (or a kind named `queue`) is the engine kind's `waiters`;
  any other owner becomes a unit-capacity type whose collection is
  `capacity__holders` (its rows get one unit, none allocated, not retiring).
  Each such row names its queue (contract § Engine-written columns: never
  NULL): the branch's `engine__queue` row of least `record_index` when the
  caller gives one, else one `UNIT_QUEUE` row the adapter adds, created with
  the branch's first unit-capacity row. The caller's element columns carry
  over verbatim; on a collection with rows the claim and the
  `member__subject__*` pair the caller leaves out follow them, NULL
  throughout (C26 reads them). `history` rows and records rows of a remapped
  kind follow the rename.
- `join_index` is derived from the caller's rows: dense per owner, by
  `joined_sim_time`, ties in the order written (contract § Join order).
- A `member__<f>__kind` element column the caller declared without
  `references_kinds` (the schema requires it) gets the distinct kinds its
  rows name; a column whose rows name none (a zero-row table) must declare
  them.
- Kind and collection descriptions are the caller's: a kind's rides its
  type or engine-kind declaration; a collection's rides its membership
  table entry (the builder declares no collection prose, so the adapter
  sets it through `write_emit`'s sidecar hook).
- A kind named by a reference but given no table gets a zero-row listed
  type, as the old builders' owner shells did.
- Each branch gains `replication: ""` (the schema requires it).
- Tracked columns get no creation-seed history row: the callers' history
  rows are the scenario, so each caller writes its own seeds.
"""

from __future__ import annotations

from datetime import datetime, timezone
from functools import partial
from typing import TYPE_CHECKING, Any, cast
from zoneinfo import ZoneInfo

from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.config.models import StreamConfig
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import NoticeSink

_UTC = timezone.utc

QUEUE_KIND = "engine__queue"
"""The engine kind owning `waiters` (a collection owned by `queue` maps here)."""

_QUEUE_DESCRIPTION = "A wait line."

WAITERS = "waiters"
"""`engine__queue`'s collection."""

HOLDERS = "capacity__holders"
"""The collection a unit-capacity owner carries."""

_LISTED = OriginDecl("listed", "listed")

_PROPERTY_PREFIXES = ("prop__", "ref_index__", "ref_kind__")

_MEMBERSHIP_LEAD = ("fork_path", "record_id", "joined_sim_time", "left_sim_time")

_HISTORY_NAMES = ("fork_path", "kind", "record_id", "property", "sim_time", "value")

UNIT_QUEUE = "q0"
"""The record id of the `engine__queue` row the adapter adds on a branch whose
unit-capacity rows the caller gives no queue row to name."""

_UNIT_CAPACITY_ROW: dict[str, object] = {
    "prop__capacity__units": 1,
    "prop__capacity__allocated": 0,
    "prop__capacity__retiring": False,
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


def collect_events(
    emit_dir: Path, config: StreamConfig, notice_sink: NoticeSink
) -> list[StreamEvent]:
    """Every event `iter_stream_events` yields for `config` over the emit at
    `emit_dir`, whole-run (no window)."""
    with open_emit(emit_dir) as emit:
        return list(iter_stream_events(emit, config, None, notice_sink))


def collection_of(owner_kind: str) -> tuple[str, str]:
    """The (kind, property) a collection owned by `owner_kind` maps to."""
    if owner_kind in ("queue", QUEUE_KIND):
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
    distinct kinds its rows name.

    Raises:
        ValueError: Such a column's rows name no kind, so its member kinds
            must be declared.
    """
    for column in elements:
        name = str(column["name"])
        if not (name.startswith("member__") and name.endswith("__kind")):
            continue
        if "references_kinds" in column:
            continue
        kinds = sorted({str(row[name]) for row in rows if row[name] is not None})
        if not kinds:
            raise ValueError(
                f"element column {name!r}: no row names a member kind; "
                "declare its references_kinds"
            )
        column["references_kinds"] = kinds
    return elements


def _with_interval_columns(
    collection: str,
    elements: list[dict[str, object]],
    rows: list[dict[str, object]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The elements and rows of a holders or waiters collection, with every
    column C26 reads that the caller leaves out appended, NULL on each row.

    Args:
        collection: `WAITERS` or `HOLDERS`.
        elements: The caller's element columns.
        rows: The caller's rows; a collection without any is returned as given.

    Returns:
        The completed element columns and rows.
    """
    claim = "elem__on_acquired_rule" if collection == WAITERS else "elem__claim"
    declared = {column["name"] for column in elements}
    left_out = [
        column
        for column in (
            {"name": claim, "type": "VARCHAR"},
            *member_columns("subject", ()),
        )
        if rows and column["name"] not in declared
    ]
    nulls = {str(column["name"]): None for column in left_out}
    return [*elements, *left_out], [{**row, **nulls} for row in rows]


def _with_unit_queues(
    rows: dict[str, list[dict[str, object]]], kinds: list[str]
) -> None:
    """Point every unit-capacity row of `kinds` at its branch's queue, adding a
    `UNIT_QUEUE` row to `records__engine__queue` on a branch that has none.

    Args:
        rows: The records rows by table, edited in place.
        kinds: The unit-capacity kinds.
    """
    if not kinds:
        return
    queues = rows[f"records__{QUEUE_KIND}"]
    named: dict[object, tuple[str, int]] = {}
    for queue in sorted(queues, key=lambda row: int(str(row["record_index"]))):
        named.setdefault(
            queue["fork_path"],
            (str(queue["record_id"]), int(str(queue["record_index"]))),
        )
    owners = [row for kind in kinds for row in rows[f"records__{kind}"]]
    for fork_path in dict.fromkeys(row["fork_path"] for row in owners):
        if fork_path in named:
            continue
        created = min(
            int(str(row["created_sim_time"]))
            for row in owners
            if row["fork_path"] == fork_path
        )
        queues.append(
            {
                "fork_path": fork_path,
                "record_id": UNIT_QUEUE,
                "created_sim_time": created,
                "active": True,
                "deactivated_at": None,
                "last_mutation_sim_time": created,
                "record_index": 0,
                "origin": "engine",
                "origin_number": None,
            }
        )
        named[fork_path] = (UNIT_QUEUE, 0)
    for row in owners:
        row["prop__capacity__queue"], row["ref_index__capacity__queue"] = named[
            row["fork_path"]
        ]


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


def _describe_collections(
    descriptions: Mapping[tuple[str, str], str], sidecar: dict[str, object]
) -> dict[str, object]:
    """Set each described (kind, property) membership table's description."""
    for table in cast("list[dict[str, object]]", sidecar["tables"]):
        if table["category"] != "membership":
            continue
        key = (str(table["record_kind"]), str(table["property"]))
        if key in descriptions:
            table["description"] = descriptions[key]
    return sidecar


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
    kind_descriptions: Mapping[str, str] = {},
    collection_descriptions: Mapping[tuple[str, str], str] = {},
    branches: Sequence[Mapping[str, object]] | None = None,
    slice_at: int = 9999,
    extra: Mapping[str, object] | None = None,
    defect: Defect | None = None,
) -> Path:
    """Write one fixture emit from positional tables.

    Args:
        dest: The emit directory.
        records: Kind -> (column layout, row tuples). The layout is the
            records column list in row-tuple order; its structural entries
            only name tuple positions.
        memberships: (owner kind, property) -> (column layout, row tuples),
            the key mapped by `collection_of`. The layout starts with
            fork_path, record_id, joined_sim_time, left_sim_time; the rest
            are element columns.
        history: (fork_path, kind, record_id, property, sim_time, value)
            tuples.
        kind_descriptions: Kind (as the caller names it) -> its records
            table description. `engine__queue` defaults to "A wait line."
            (an engine kind always carries one).
        collection_descriptions: A `memberships` key -> its membership
            table description.
        branches: The branches list; None gives one trunk at `slice_at`.
        slice_at: The trunk's `slice_at` when `branches` is None.
        extra: Further top-level sidecar blocks, verbatim.
        defect: The one named defect of a negative fixture; not combined
            with `collection_descriptions`, which take the sidecar hook.

    Returns:
        `dest`.

    Raises:
        ValueError: Two collections map onto one owner's single collection
            (format 15 cannot express it); a description names a kind or
            collection the emit does not carry; `defect` is given with
            `collection_descriptions`; a member kind column names no kind;
            or the builder refuses a declaration or row.
    """
    if defect is not None and collection_descriptions:
        raise ValueError(
            "collection_descriptions take the sidecar hook; pass no defect with them"
        )
    stray = sorted(set(collection_descriptions) - set(memberships))
    if stray:
        raise ValueError(f"collection description for undeclared {stray[0]}")
    owners: dict[str, tuple[str, list[dict[str, object]], list[dict[str, object]]]] = {}
    for (owner_kind, property_name), (columns, row_tuples) in memberships.items():
        kind, collection = collection_of(owner_kind)
        if kind in owners:
            raise ValueError(
                f"collections {owner_kind}.{property_name} and another of "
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
        elements, named = _with_interval_columns(
            collection, _with_member_kinds(elements, named), named
        )
        owners[kind] = (collection, elements, named)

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
    descriptions = {renamed.get(k, k): text for k, text in kind_descriptions.items()}
    unknown = sorted(set(descriptions) - set(all_kinds))
    if unknown:
        raise ValueError(f"kind description for undeclared kind {unknown[0]!r}")

    types: list[TypeDecl] = []
    engine_kinds: list[EngineKindDecl] = []
    rows: dict[str, list[dict[str, object]]] = {}
    capacity_kinds: list[str] = []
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
                    description=descriptions.get(QUEUE_KIND, _QUEUE_DESCRIPTION),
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
                    description=descriptions.get(kind),
                )
            )
            origin = "listed"
            if capacity:
                capacity_kinds.append(kind)
                named = [{**_UNIT_CAPACITY_ROW, **row} for row in named]
        rows[f"records__{kind}"] = [
            {"origin": origin, "origin_number": None, **row} for row in named
        ]
        if owned is not None:
            rows[f"membership__{kind}__{owned[0]}"] = owned[2]

    _with_unit_queues(rows, capacity_kinds)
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
        defect=Defect(
            "described collections",
            sidecar=partial(
                _describe_collections,
                {
                    collection_of(owner): text
                    for (owner, _), text in collection_descriptions.items()
                },
            ),
        )
        if collection_descriptions
        else defect,
    )
    return dest
