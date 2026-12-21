"""The typed world (`write_typed_emit`, written through `write_emit`): columns
of types the four plain ones do not cover, for the tests of producer-declared
types.

Two types on a trunk sliced at day 20, zone UTC, starting 2024-01-01:

- `owner`, three records `own01`..`own03` created at 0, whose
  `presentation_id` type the caller picks (`PRESENTATION_IDS`) or leaves out;
- `gadget`, four records `g0`..`g3` created at 0: the tracked properties of
  `TRACKED_PROPERTIES` (`qty` BIGINT, `price` DOUBLE, `due` DATE, `tag` UUID,
  `ok` BOOLEAN, `big` HUGEINT) and a tracked reference to `owner`, each written
  at creation, changed once at `CHANGED_AT` (day 10) and marked
  `may_be_emptied`, so a test may write a later NULL; the constant `made`
  DATE and `batch` UUID of `GADGET_MADE` / `GADGET_BATCH` (NULL on g3); the
  lifecycle `sale` (`listed` initial, `sold` terminal), in which g0 and g1 are
  sold at the change and g2 and g3 stay listed.

`write_typed_emit` can write chosen `history` values as other text, or add a
`history` row at another instant, while the records cells keep the world's
values: the bundle of a run that damaged them. With none chosen the emit is
conformant.

`write_typed_pairs_emit` adds to the conformant world an engine kind whose one
collection, `PAIRS_TABLE`, holds gadgets under a `token` UUID and a `stake`
HUGEINT (`PAIR_INTERVALS`).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

DAY_NS = 86_400 * 10**9
"""One day of sim time."""

CHANGED_AT = 10 * DAY_NS
"""When every tracked property of every gadget changes."""

TYPED_SLICE_AT = 20 * DAY_NS
"""The trunk's slice."""

GADGET_IDS = ("g0", "g1", "g2", "g3")
"""Every gadget, record_index order."""

OWNER_IDS = ("own01", "own02", "own03")
"""Every owner, record_index order."""


def typed_uuid(number: int) -> str:
    """A UUID's canonical (lower-case) text, distinct per `number`."""
    return f"abcdef00-0000-4000-8000-{number:012d}"


@dataclass(frozen=True)
class TrackedProperty:
    """One tracked scalar of the gadget: its type and its values as text."""

    sql_type: str
    """The declared DuckDB type."""
    created: tuple[str, str, str, str]
    """Each gadget's value from creation, `GADGET_IDS` order."""
    changed: tuple[str, str, str, str]
    """Each gadget's value from `CHANGED_AT`, the records cell's."""


TRACKED_PROPERTIES: dict[str, TrackedProperty] = {
    "qty": TrackedProperty("BIGINT", ("5", "6", "7", "8"), ("15", "16", "17", "18")),
    "price": TrackedProperty(
        "DOUBLE", ("1.5", "2.5", "3.5", "4.5"), ("1.75", "2.75", "3.75", "4.75")
    ),
    "due": TrackedProperty(
        "DATE",
        ("2024-01-05", "2024-01-06", "2024-01-07", "2024-01-08"),
        ("2024-02-05", "2024-02-06", "2024-02-07", "2024-02-08"),
    ),
    "tag": TrackedProperty(
        "UUID",
        (typed_uuid(901), typed_uuid(902), typed_uuid(903), typed_uuid(904)),
        (typed_uuid(911), typed_uuid(912), typed_uuid(913), typed_uuid(914)),
    ),
    "ok": TrackedProperty(
        "BOOLEAN",
        ("true", "false", "true", "false"),
        ("false", "true", "false", "true"),
    ),
    "big": TrackedProperty(
        "HUGEINT",
        (str(10**20), str(10**20 + 1), str(10**20 + 2), str(10**20 + 3)),
        (str(10**30), str(10**30 + 1), str(10**30 + 2), str(10**30 + 3)),
    ),
}
"""The gadget's tracked scalars by bare name, column order."""


def tracked_but(*names: str) -> list[str]:
    """Every history-tracked property of the gadget but `names`: its scalars,
    its reference and its lifecycle's."""
    tracked = [*TRACKED_PROPERTIES, "owner", "state__sale", "run__sale"]
    return [name for name in tracked if name not in names]


GADGET_MADE: tuple[str | None, ...] = ("2024-01-05", "2024-01-05", "2024-03-01", None)
"""Each gadget's constant `made` DATE, `GADGET_IDS` order."""

GADGET_BATCH: tuple[str | None, ...] = (
    typed_uuid(1),
    typed_uuid(2),
    typed_uuid(1),
    None,
)
"""Each gadget's constant `batch` UUID, `GADGET_IDS` order."""

GADGET_OWNER_CREATED = "own01"
"""The owner every gadget references from creation."""

GADGET_OWNER_CHANGED = "own02"
"""The owner every gadget references from `CHANGED_AT`."""

SOLD_GADGETS = frozenset({"g0", "g1"})
"""The gadgets whose `sale` moves to `sold` at `CHANGED_AT`."""

PRESENTATION_IDS: dict[str, tuple[str, str, str]] = {
    "UUID": (typed_uuid(101), typed_uuid(102), typed_uuid(103)),
    "BIGINT": ("1001", "1002", "1003"),
    "VARCHAR": ("OW-01", "OW-02", "OW-03"),
}
"""Each `presentation_id` type `write_typed_emit` takes, with every owner's
key, `OWNER_IDS` order."""

_PRESENTATION_KEY_SPACES: dict[str, dict[str, object]] = {
    "UUID": key_space("uuid"),
    "BIGINT": key_space("counter", prefix="", width=0, start=1001),
    "VARCHAR": key_space("counter", prefix="OW-", width=2, start=1),
}


@dataclass(frozen=True)
class PairInterval:
    """One interval of a gadget in a pairing."""

    pairing: str
    """The owner, one of `PAIRING_IDS`."""
    gadget: str
    token: str
    """The `elem__token` UUID, as text."""
    stake: str
    """The `elem__stake` HUGEINT, as text."""
    joined_day: int
    left_day: int | None
    """None where the interval is open."""


PAIRS_TABLE = "membership__engine__pairing__pairs"
"""The membership table `write_typed_pairs_emit` adds."""

PAIRING_IDS = ("x01", "x02")
"""Every pairing, record_index order."""

PAIR_INTERVALS = (
    PairInterval("x01", "g0", typed_uuid(301), "9", 1, 3),
    PairInterval("x01", "g0", typed_uuid(301), "9", 5, 9),
    PairInterval("x01", "g0", typed_uuid(302), "9", 11, 13),
    PairInterval("x02", "g1", typed_uuid(303), str(10**30), 2, 6),
    PairInterval("x02", "g1", typed_uuid(303), str(10**30 + 1), 8, None),
)
"""Every interval, join order within its pairing. Only the first two are one
member's successive intervals under the same element values; the others differ
from a neighbour in the token or the stake alone."""

_PAIRING = EngineKindDecl(
    name="engine__pairing",
    role="fact",
    description="A pairing of gadgets",
    columns=(),
    element_columns={
        "pairs": (
            *member_columns("partner", ("gadget",)),
            {"name": "elem__token", "type": "UUID"},
            {"name": "elem__stake", "type": "HUGEINT"},
        )
    },
)

_SALE = LifecycleDecl(
    name="sale",
    initial_state="listed",
    states=(
        StateDecl("listed"),
        StateDecl("sold", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_GADGET = TypeDecl(
    name="gadget",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    lifecycles=("sale",),
    properties=(
        *(
            prop_column(
                f"prop__{name}",
                tracked.sql_type,
                history_tracked=True,
                temporal_class="tracked",
                may_be_emptied=True,
            )
            for name, tracked in TRACKED_PROPERTIES.items()
        ),
        *reference_columns(
            "owner",
            "owner",
            history_tracked=True,
            temporal_class="tracked",
            may_be_emptied=True,
        ),
        prop_column(
            "prop__made", "DATE", history_tracked=False, temporal_class="constant"
        ),
        prop_column(
            "prop__batch", "UUID", history_tracked=False, temporal_class="constant"
        ),
    ),
    element_columns={"roles__bound": role_elements(), "roles__output": role_elements()},
)


def _owner_decl(presentation_id_type: str | None) -> TypeDecl:
    """The `owner` type under one `presentation_id` type, or none."""
    return TypeDecl(
        name="owner",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
        presentation_id_type=presentation_id_type,
    )


def _owner_rows(presentation_id_type: str | None) -> list[dict[str, object]]:
    """Every owner's records row."""
    rows: list[dict[str, object]] = []
    for index, record_id in enumerate(OWNER_IDS):
        row = structural_row(record_id, index, 0, 0, "listed", None)
        row["prop__name"] = f"Owner {index + 1}"
        if presentation_id_type is not None:
            row["presentation_id"] = PRESENTATION_IDS[presentation_id_type][index]
        rows.append(row)
    return rows


def _gadget_rows() -> list[dict[str, object]]:
    """Every gadget's records row at the tape's end."""
    rows: list[dict[str, object]] = []
    for index, record_id in enumerate(GADGET_IDS):
        row = structural_row(record_id, index, 0, CHANGED_AT, "listed", None)
        sold = record_id in SOLD_GADGETS
        row["prop__state__sale"] = "sold" if sold else "listed"
        row["prop__run__sale"] = 1
        row["prop__entered__sale"] = CHANGED_AT if sold else 0
        for name, tracked in TRACKED_PROPERTIES.items():
            row[f"prop__{name}"] = tracked.changed[index]
        row["prop__owner"] = GADGET_OWNER_CHANGED
        row["ref_index__owner"] = OWNER_IDS.index(GADGET_OWNER_CHANGED)
        row["prop__made"] = GADGET_MADE[index]
        row["prop__batch"] = GADGET_BATCH[index]
        rows.append(row)
    return rows


def _gadget_history() -> dict[tuple[str, str, int], str]:
    """Every gadget `history` value, keyed (record_id, property, sim_time)."""
    values: dict[tuple[str, str, int], str] = {}
    for index, record_id in enumerate(GADGET_IDS):
        values[record_id, "state__sale", 0] = "listed"
        values[record_id, "run__sale", 0] = "1"
        if record_id in SOLD_GADGETS:
            values[record_id, "state__sale", CHANGED_AT] = "sold"
        for name, tracked in TRACKED_PROPERTIES.items():
            values[record_id, name, 0] = tracked.created[index]
            values[record_id, name, CHANGED_AT] = tracked.changed[index]
        values[record_id, "owner", 0] = GADGET_OWNER_CREATED
        values[record_id, "owner", CHANGED_AT] = GADGET_OWNER_CHANGED
    return values


def write_typed_emit(
    dest: Path,
    *,
    presentation_id_type: str | None,
    history_texts: Mapping[tuple[str, str, int], str],
) -> Path:
    """Write the typed world (module docstring) into `dest`, an existing
    directory.

    Args:
        dest: The emit directory.
        presentation_id_type: The owners' `presentation_id` type, a key of
            `PRESENTATION_IDS`; None writes no such column.
        history_texts: (gadget id, bare property, sim_time) -> the text of
            that `history` value: it replaces the world's at an instant where
            the property has one, and is a row of its own at any other. The
            records cells are unchanged. Empty writes the conformant world.

    Returns:
        `dest`.

    Raises:
        ValueError: A `history_texts` key names no `history` series of the
            world.
    """
    history = _gadget_history()
    series = {(record_id, prop) for record_id, prop, _ in history}
    unknown = sorted(key for key in history_texts if key[:2] not in series)
    if unknown:
        raise ValueError(f"history_texts names no history series: {unknown[0]!r}")
    history.update(history_texts)
    return _write_world(
        dest,
        presentation_id_type=presentation_id_type,
        history=history,
        engine_kinds=(),
        engine_rows={},
    )


def write_typed_pairs_emit(dest: Path) -> Path:
    """Write the conformant typed world, its owners keyed by UUID, with the
    pairings and their typed collection (module docstring) into `dest`, an
    existing directory.

    Returns:
        `dest`.
    """
    return _write_world(
        dest,
        presentation_id_type="UUID",
        history=_gadget_history(),
        engine_kinds=(_PAIRING,),
        engine_rows={
            "records__engine__pairing": [
                structural_row(pairing, index, 0, 0, "engine", None)
                for index, pairing in enumerate(PAIRING_IDS)
            ],
            PAIRS_TABLE: _pair_rows(),
        },
    )


def _pair_rows() -> list[dict[str, object]]:
    """Every `PAIR_INTERVALS` row, `join_index` dense per pairing."""
    joined: Counter[str] = Counter()
    rows: list[dict[str, object]] = []
    for pair in PAIR_INTERVALS:
        left = None if pair.left_day is None else pair.left_day * DAY_NS
        elements: dict[str, object] = {
            "member__partner__kind": "gadget",
            "member__partner__id": pair.gadget,
            "elem__token": pair.token,
            "elem__stake": pair.stake,
        }
        rows.append(
            membership_row(
                pair.pairing,
                pair.joined_day * DAY_NS,
                left,
                joined[pair.pairing],
                elements,
            )
        )
        joined[pair.pairing] += 1
    return rows


def _write_world(
    dest: Path,
    *,
    presentation_id_type: str | None,
    history: Mapping[tuple[str, str, int], str],
    engine_kinds: tuple[EngineKindDecl, ...],
    engine_rows: Mapping[str, list[dict[str, object]]],
) -> Path:
    """Write the owners and gadgets with `history`, beside `engine_kinds` and
    their tables' rows, into `dest`; returns it."""
    extra: dict[str, object] = {
        "runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"}
    }
    if presentation_id_type is not None:
        extra["presentation_keys"] = {
            "owner": {
                "key": partition_key(_PRESENTATION_KEY_SPACES[presentation_id_type])
            }
        }
    write_emit(
        dest,
        types=(_owner_decl(presentation_id_type), _GADGET),
        lifecycles=(_SALE,),
        engine_kinds=engine_kinds,
        rows={
            "records__owner": _owner_rows(presentation_id_type),
            "records__gadget": _gadget_rows(),
            "history": [
                history_row("gadget", record_id, prop, sim_time, value)
                for (record_id, prop, sim_time), value in history.items()
            ],
            **engine_rows,
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": TYPED_SLICE_AT,
                "replication": "",
            }
        ],
        extra=extra,
    )
    return dest
