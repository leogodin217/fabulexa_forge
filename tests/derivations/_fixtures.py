"""Shared emit-building scaffold for the derivation tests.

Every builder writes through `_support.sidecar_builder.write_emit`. The
records scaffold (`_build_emit`, with `listed_type` / `listed_rows` /
`history_dicts`) serves `test_record_index.py`, `test_presentation_key.py`,
`test_versioned_intervals.py` and `test_truncated_tape.py`; the membership
scaffold (`build_membership_emit`, over `membership_collection`) serves
`test_membership_events.py`, `test_membership_state_at.py` and
`test_truncated_tape.py`.

Where the base-format contract forces a difference from the old scaffold:

- A records kind is a declared type (listed origin, role dimension)
  whose properties are the `prop__` columns of the caller's column list; a
  sub-type discriminator stays a plain `prop__` column. The builder
  derives the structural columns, so the column list names only the
  positional layout of the callers' row tuples.
- Every records row carries `origin` (`listed`) and `origin_number` (NULL).
- A `presentation_id` column in the column list declares the type's
  `presentation_id` at that column's type.
- An author-declared collection no longer exists; see
  `membership_collection` for its mapping onto an engine-written one.
- The trunk entry carries `replication` (the schema requires it).
- Tracked columns get no creation-seed history row: the callers'
  history rows are the scenario, and `open_emit` runs no conformance check.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    identity_column,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

_RECORD_COLS: list[dict[str, object]] = [
    {"name": "fork_path", "type": "VARCHAR"},
    {"name": "record_id", "type": "VARCHAR"},
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    prop_column(
        "prop__score", "VARCHAR", history_tracked=False, temporal_class="slice_only"
    ),
]
"""The positional layout of a record row tuple; its `prop__` entries are the
type's properties."""

_HISTORY_NAMES = ("fork_path", "kind", "record_id", "property", "sim_time", "value")


def listed_type(kind: str, record_cols: list[dict[str, Any]]) -> TypeDecl:
    """A listed-origin dimension type whose properties are the `prop__`
    columns of `record_cols`, declaring `presentation_id` at the type of a
    `presentation_id` column there."""
    return TypeDecl(
        name=kind,
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=tuple(c for c in record_cols if str(c["name"]).startswith("prop__")),
        presentation_id_type=next(
            (str(c["type"]) for c in record_cols if c["name"] == "presentation_id"),
            None,
        ),
    )


def listed_rows(
    record_cols: list[dict[str, Any]], record_rows: list[tuple[Any, ...]]
) -> list[dict[str, object]]:
    """Name each row tuple's values by `record_cols` and add the listed origin."""
    names = [str(column["name"]) for column in record_cols]
    return [
        {
            **dict(zip(names, row, strict=True)),
            "origin": "listed",
            "origin_number": None,
        }
        for row in record_rows
    ]


def history_dicts(history_rows: list[tuple[Any, ...]]) -> list[dict[str, object]]:
    """Name each (fork_path, kind, record_id, property, sim_time, value) tuple."""
    return [dict(zip(_HISTORY_NAMES, row, strict=True)) for row in history_rows]


def _build_emit(
    tmp_path: Path,
    record_rows: list[tuple[Any, ...]],
    history_rows: list[tuple[Any, ...]],
    kind: str = "item",
    record_cols: list[dict[str, object]] | None = None,
) -> Path:
    """Build a minimal emit with records__<kind> and history tables.

    Each record row tuple follows `record_cols` (default `_RECORD_COLS`);
    each history row tuple is (fork_path, kind, record_id, property,
    sim_time, value).
    """
    if record_cols is None:
        record_cols = _RECORD_COLS
    write_emit(
        tmp_path,
        types=[listed_type(kind, record_cols)],
        rows={
            f"records__{kind}": listed_rows(record_cols, record_rows),
            "history": history_dicts(history_rows),
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 9999, "replication": ""}
        ],
    )
    return tmp_path


def membership_collection(
    owner_kind: str,
    property_name: str,
    mem_cols: list[dict[str, Any]],
    mem_rows: list[tuple[Any, ...]],
) -> tuple[tuple[TypeDecl, ...], EngineKindDecl, str, list[dict[str, object]]]:
    """Map an author-declared format-13 collection onto an engine-written one.

    A `waiters` collection becomes `engine__queue`'s `waiters` (member field
    `waiter`; scalar `elem__` fields kept verbatim); any other becomes the
    `capacity__holders` of a unit-capacity type named `owner_kind` (member
    field `holder`; `elem__priority` carried as `elem__claim`, other scalar
    fields dropped), whose `capacity__queue` needs `engine__queue` declared.
    The old `member__ref` field becomes the member field; a collection without
    one has NULL members. The member field declares no `references_kinds`:
    the old members name no declared kind. `join_index` numbers each owning
    record's rows from 0 in row order. No owner records rows are written:
    `open_emit` runs no conformance check.

    Args:
        owner_kind: The old owning kind.
        property_name: The old collection property.
        mem_cols: The old membership column list (the row tuples' layout).
        mem_rows: The old membership row tuples.

    Returns:
        The types to declare, the `engine__queue` engine kind, the membership
        table name, and its rows.
    """
    names = [str(column["name"]) for column in mem_cols]
    waiters = property_name == "waiters"
    field = "waiter" if waiters else "holder"
    if waiters:
        scalars = tuple(c for c in mem_cols if str(c["name"]).startswith("elem__"))
    else:
        scalars = ({"name": "elem__claim", "type": "VARCHAR"},)
    elements = (*member_columns(field, ()), *scalars)
    types: tuple[TypeDecl, ...] = ()
    table = "membership__engine__queue__waiters"
    if not waiters:
        types = (
            TypeDecl(
                name=owner_kind,
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                capacity="units",
                queue={"discipline": "fifo", "on_full": "queue"},
                element_columns={"capacity__holders": elements},
            ),
        )
        table = f"membership__{owner_kind}__capacity__holders"
    queue = EngineKindDecl(
        name="engine__queue",
        role="dimension",
        description="A wait line.",
        columns=(),
        element_columns={"waiters": elements} if waiters else {},
    )
    joins: Counter[tuple[object, object]] = Counter()
    rows: list[dict[str, object]] = []
    for row in mem_rows:
        old = dict(zip(names, row, strict=True))
        owner = (old["fork_path"], old["record_id"])
        new: dict[str, object] = {
            "fork_path": old["fork_path"],
            "record_id": old["record_id"],
            "joined_sim_time": old["joined_sim_time"],
            "left_sim_time": old["left_sim_time"],
            "join_index": joins[owner],
            f"member__{field}__kind": old.get("member__ref__kind"),
            f"member__{field}__id": old.get("member__ref__id"),
        }
        joins[owner] += 1
        if waiters:
            new.update({str(c["name"]): old[str(c["name"])] for c in scalars})
        else:
            new["elem__claim"] = old.get("elem__priority")
        rows.append(new)
    return types, queue, table, rows


def build_membership_emit(
    tmp_path: Path,
    owner_kind: str,
    property_name: str,
    mem_cols: list[dict[str, Any]],
    mem_rows: list[tuple[Any, ...]],
) -> Path:
    """Build a minimal emit with one membership table (see `membership_collection`).

    Each row tuple follows `mem_cols`: (fork_path, record_id, joined_sim_time,
    left_sim_time, *element fields).
    """
    types, queue, table, rows = membership_collection(
        owner_kind, property_name, mem_cols, mem_rows
    )
    write_emit(
        tmp_path,
        types=types,
        engine_kinds=(queue,),
        rows={table: rows},
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 9999, "replication": ""}
        ],
    )
    return tmp_path
