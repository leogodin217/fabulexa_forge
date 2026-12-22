"""Shared emit-building scaffold for the derivation tests.

Every builder writes through `_support.sidecar_builder.write_emit`. The
records scaffold (`_build_emit`, with `listed_type` / `listed_rows` /
`history_dicts`) serves `test_record_index.py`, `test_presentation_key.py`,
`test_versioned_intervals.py` and `test_truncated_tape.py`; the membership
scaffold (`build_membership_emit`, over the two real collections
`engine__queue.waiters` and a unit-capacity type's `capacity__holders`)
serves `test_membership_events.py`, `test_membership_state_at.py` and
`test_truncated_tape.py`.

Where the base-format contract forces a difference in the records scaffold:

- A records kind is a declared type (listed origin, role dimension)
  whose properties are the `prop__` columns of the caller's column list; a
  sub-type discriminator stays a plain `prop__` column. The builder
  derives the structural columns, so the column list names only the
  positional layout of the callers' row tuples.
- Every records row carries `origin` (`listed`) and `origin_number` (NULL).
- A `presentation_id` column in the column list declares the type's
  `presentation_id` at that column's type, and the caller gives its
  `presentation_keys` entry.
- The trunk entry carries `replication` (the schema requires it).
- The builder adds no creation seed: the callers' history rows are the
  scenario, and a caller writes one row per tracked property and record there,
  at the record's `created_sim_time`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    enum_options,
    identity_column,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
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
    presentation_key: dict[str, object] | None = None,
) -> Path:
    """Build a minimal emit with records__<kind> and history tables.

    Each record row tuple follows `record_cols` (default `_RECORD_COLS`);
    each history row tuple is (fork_path, kind, record_id, property,
    sim_time, value), the creation seeds of the tracked columns included.
    `presentation_key` is the `key` claim of the kind's `presentation_keys`
    entry, given iff `record_cols` carries a `presentation_id`.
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
        extra=(
            {"presentation_keys": {kind: {"key": presentation_key}}}
            if presentation_key is not None
            else None
        ),
    )
    return tmp_path


QUEUE_KIND = "engine__queue"
"""The engine kind owning the `waiters` collection."""

WAITERS = "waiters"
"""`engine__queue`'s collection: member field `subject`, element `priority`."""

DESK_KIND = "desk"
"""The unit-capacity type owning the `capacity__holders` collection."""

HOLDERS = "capacity__holders"
"""`desk`'s collection: member field `subject`, element `claim`."""

VARIANT_JOINED = 500
"""The instant a distortion variant's extra interval joins, after every
scaffold instant."""

_LISTED = OriginDecl("listed", "listed")

_MEMBERS: dict[str, tuple[str, ...]] = {
    "customer": ("p1", "p2", "p3"),
    "staff": ("e1", "e2"),
}
"""The member kinds and their record ids. Each staff id sorts before every
customer id, so an order by kind then id differs from one by id alone."""

_DESK_QUEUES: dict[str, str] = {"d1": "q1", "d2": "q2"}
"""Each desk and the `engine__queue` row its `capacity__queue` names."""


def _subject_elements(
    subject: tuple[str, str] | None, scalar: str, value: str | None
) -> dict[str, object]:
    """The `subject` member pair (both NULL for None) and one scalar element."""
    kind, record_id = subject if subject is not None else (None, None)
    return {
        "member__subject__kind": kind,
        "member__subject__id": record_id,
        f"elem__{scalar}": value,
    }


def _collection_elements(scalar: str) -> tuple[dict[str, object], ...]:
    """A collection's element columns: the `subject` pair, then `elem__<scalar>`."""
    return (
        *member_columns("subject", tuple(_MEMBERS)),
        {"name": f"elem__{scalar}", "type": "VARCHAR"},
    )


_MEMBER_TYPES = tuple(
    TypeDecl(name=kind, role="dimension", origins=(_LISTED,)) for kind in _MEMBERS
)

_DESK = TypeDecl(
    name=DESK_KIND,
    role="dimension",
    origins=(_LISTED,),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={HOLDERS: _collection_elements("claim")},
)

_QUEUE = EngineKindDecl(
    name=QUEUE_KIND,
    role="dimension",
    description="A desk's wait line.",
    columns=(
        prop_column(
            "prop__serves", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
    element_columns={
        WAITERS: (
            *_collection_elements("priority"),
            {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
        )
    },
)


def waiter(
    record_id: str,
    joined: int,
    left: int | None,
    join_index: int,
    subject: tuple[str, str] | None,
    priority: str | None,
) -> dict[str, object]:
    """One `engine__queue.waiters` interval; `subject` is (kind, id) or None. It
    names no claim: no member kind runs a lifecycle that could have queued it."""
    return membership_row(
        record_id,
        joined,
        left,
        join_index,
        {
            **_subject_elements(subject, "priority", priority),
            "elem__on_acquired_rule": None,
        },
    )


def holder(
    record_id: str,
    joined: int,
    left: int | None,
    join_index: int,
    subject: tuple[str, str] | None,
    claim: str | None,
) -> dict[str, object]:
    """One `desk.capacity__holders` interval; `subject` is (kind, id) or None."""
    return membership_row(
        record_id,
        joined,
        left,
        join_index,
        _subject_elements(subject, "claim", claim),
    )


SCAFFOLD_WAITERS: tuple[dict[str, object], ...] = (
    waiter("q1", 100, 200, 0, ("customer", "p1"), "high"),
    waiter("q1", 200, None, 1, ("staff", "e1"), None),
    waiter("q1", 300, None, 2, ("staff", "e2"), "low"),
    waiter("q1", 300, None, 3, ("customer", "p3"), "low"),
    waiter("q1", 300, None, 4, ("customer", "p2"), "low"),
    waiter("q2", 120, 260, 0, ("customer", "p3"), "high"),
)
"""The scaffold's waiters. q1: p1 closed 100-200; e1 joins at 200, the
instant p1 leaves, and stays; e2, p3, p2 join at 300 in that queue order, all
open. q2: p3 closed 120-260."""

SCAFFOLD_HOLDERS: tuple[dict[str, object], ...] = (
    holder("d1", 100, 250, 0, ("customer", "p1"), "seat"),
    holder("d1", 250, None, 1, ("staff", "e1"), "seat"),
    holder("d2", 150, 400, 0, ("customer", "p2"), None),
)
"""The scaffold's holders. d1: p1 closed 100-250, then e1 from 250, open.
d2: p2 closed 150-400 with a NULL claim."""


def _owner_rows() -> dict[str, list[dict[str, object]]]:
    """The records rows of the members, the desks and their queues, all
    created at 0 and never changed."""
    rows: dict[str, list[dict[str, object]]] = {
        f"records__{kind}": [
            structural_row(record_id, index, 0, 0, "listed", None)
            for index, record_id in enumerate(ids)
        ]
        for kind, ids in _MEMBERS.items()
    }
    rows[f"records__{DESK_KIND}"] = [
        {
            **structural_row(desk, index, 0, 0, "listed", None),
            "prop__capacity__units": 1,
            "prop__capacity__allocated": 0,
            "prop__capacity__retiring": False,
            "prop__capacity__queue": queue,
            "ref_index__capacity__queue": index,
        }
        for index, (desk, queue) in enumerate(_DESK_QUEUES.items())
    ]
    rows[f"records__{QUEUE_KIND}"] = [
        {
            **structural_row(queue, index, 0, 0, "engine", None),
            "prop__serves": DESK_KIND,
        }
        for index, queue in enumerate(_DESK_QUEUES.values())
    ]
    return rows


def _creation_seeds() -> list[dict[str, object]]:
    """Each desk's tracked capacity properties at its creation, 0."""
    return [
        history_row(DESK_KIND, desk, prop, 0, value)
        for desk, queue in _DESK_QUEUES.items()
        for prop, value in (
            ("capacity__units", "1"),
            ("capacity__allocated", "0"),
            ("capacity__queue", queue),
        )
    ]


def build_membership_emit(
    tmp_path: Path,
    waiters: Sequence[dict[str, object]] = SCAFFOLD_WAITERS,
    holders: Sequence[dict[str, object]] = SCAFFOLD_HOLDERS,
) -> Path:
    """Build the membership scaffold: two collections, two owners.

    `membership__engine__queue__waiters` (owners q1, q2, each serving
    `desk`) and `membership__desk__capacity__holders` (owners d1, d2, the
    unit-capacity desks whose `capacity__queue` names q1, q2), with the
    owner and member (`customer`, `staff`) records rows and the desks'
    creation seeds. With the default intervals the emit passes C1-C25.

    Args:
        tmp_path: The emit directory.
        waiters: The waiters intervals (`waiter` rows).
        holders: The holders intervals (`holder` rows).

    Returns:
        tmp_path (the emit directory).
    """
    write_emit(
        tmp_path,
        types=(*_MEMBER_TYPES, _DESK),
        engine_kinds=(_QUEUE,),
        rows={
            **_owner_rows(),
            f"membership__{QUEUE_KIND}__{WAITERS}": waiters,
            f"membership__{DESK_KIND}__{HOLDERS}": holders,
            "history": _creation_seeds(),
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 9999, "replication": ""}
        ],
        extra={"enum_domains": {QUEUE_KIND: {"serves": enum_options(DESK_KIND)}}},
    )
    return tmp_path


def _with_interval(
    rows: Sequence[dict[str, object]], record_id: str, joined: int, left: int | None
) -> list[dict[str, object]]:
    """`rows` plus a copy of `record_id`'s last interval at the next
    `join_index`, spanning `joined` to `left`."""
    owned = [row for row in rows if row["record_id"] == record_id]
    extra = {
        **owned[-1],
        "joined_sim_time": joined,
        "left_sim_time": left,
        "join_index": len(owned),
    }
    return [*rows, extra]


def inverted_variant(
    rows: Sequence[dict[str, object]], record_id: str
) -> list[dict[str, object]]:
    """`rows` plus an inverted interval on `record_id`: joined at
    VARIANT_JOINED, left 50 earlier. Breaks C10 (left_sim_time <
    joined_sim_time)."""
    return _with_interval(rows, record_id, VARIANT_JOINED, VARIANT_JOINED - 50)


def zero_width_variant(
    rows: Sequence[dict[str, object]], record_id: str
) -> list[dict[str, object]]:
    """`rows` plus a zero-width interval on `record_id`, joined and left at
    VARIANT_JOINED. Breaks C10 (left_sim_time <= joined_sim_time: a member that
    joins and leaves within one instant has no row)."""
    return _with_interval(rows, record_id, VARIANT_JOINED, VARIANT_JOINED)


def duplicate_variant(
    rows: Sequence[dict[str, object]], record_id: str
) -> list[dict[str, object]]:
    """`rows` plus an exact copy of `record_id`'s first interval, overlapping
    it whole. Breaks C20 (a repeated `join_index`)."""
    first = next(row for row in rows if row["record_id"] == record_id)
    return [*rows, dict(first)]
