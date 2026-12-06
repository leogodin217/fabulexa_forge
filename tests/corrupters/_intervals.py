"""The declaration-backed interval emits `distort_intervals` is tested on.

`build_interval_timelines` is Decision 20's conformant interval emit: one owner
per member-timeline edge case. `build_join_order_pair` is claim 34's emit: one
owner holding one member at `join_index` 0 and 1. Both are written through
`_support.sidecar_builder.write_emit`, the one fixture authority, and share
one declaration set:

- `crew`: a zero-record, unit-capacity owner type (its declared fifo queue the
  schema requires, so a zero-row `engine__queue` is declared); its
  `capacity__holders` collection carries a nullable `elem__claim` and a
  `member__worker__*` pair.
- `worker`: the member type; every member a holder row names is a
  `records__worker` row created before its first join.

Every interval is closed with `left_sim_time > joined_sim_time` or open
(NULL), every timing value is at most `slice_at` = 100, and `join_index` is
dense per owner in join order (contract § Join order).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.emit_rows import member_columns, membership_row, structural_row
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

INTERVAL_TABLE = "membership__crew__capacity__holders"
"""The emits' one membership table."""

SLICE_AT = 100
"""The sole trunk branch's slice boundary."""

_CREW = TypeDecl(
    name="crew",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "capacity__holders": (
            {"name": "elem__claim", "type": "VARCHAR"},
            *member_columns("worker", ("worker",)),
        )
    },
)

_WORKER = TypeDecl(
    name="worker",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line; declared because capacity__queue references it.",
    columns=(),
)

_WORKERS: tuple[tuple[str, str], ...] = (("w001", "Ada"), ("w002", "Bo"))
"""Each member's (record_id, name), in record_index order."""


def _worker_rows() -> list[dict[str, object]]:
    """The member records, each created at 1, before every join."""
    return [
        {**structural_row(record_id, index, 1, 1, "listed", None), "prop__name": name}
        for index, (record_id, name) in enumerate(_WORKERS)
    ]


def _hold(
    owner: str,
    worker: str,
    claim: str | None,
    joined: int,
    left: int | None,
    join_index: int,
) -> dict[str, object]:
    """One holder interval of `worker` under `owner`, claiming `claim`."""
    return membership_row(
        owner,
        joined,
        left,
        join_index,
        {
            "elem__claim": claim,
            "member__worker__kind": "worker",
            "member__worker__id": worker,
        },
    )


def _write_intervals(dest: Path, holds: Sequence[dict[str, object]]) -> None:
    """Write the crew/worker emit with `holds` as its holder intervals."""
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(
        dest,
        types=(_CREW, _WORKER),
        engine_kinds=(_QUEUE,),
        rows={"records__worker": _worker_rows(), INTERVAL_TABLE: list(holds)},
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": SLICE_AT,
                "replication": "",
            },
        ),
    )


def _timeline_holds() -> list[dict[str, object]]:
    """Every member-timeline edge case, one owner each.

    c001 (claim 33): w001 held twice with equal elements, [10, 20) then
    [30, 40) -- one timeline, one `overlap` pair (B's span 10).
    c002: a closed then an open interval of one member -- B's boundary reads
    as `slice_at`. c003: a lone closed interval of span 5 -- in the `gap` and
    `left_before_join` populations. c004: a lone open interval -- in no
    population. c005: co-joining siblings, w001 and w002 joining at 20 -- two
    timelines. c006: a NULL versus a non-NULL `elem__claim` at one instant --
    two timelines. c007: one member's two holds joining at 12 and 60, on
    either side of a `where` on `joined_sim_time` (a non-identity column).
    """
    return [
        _hold("c001", "w001", "day", 10, 20, 0),
        _hold("c001", "w001", "day", 30, 40, 1),
        _hold("c002", "w001", "night", 10, 20, 0),
        _hold("c002", "w001", "night", 30, None, 1),
        _hold("c003", "w001", "single", 10, 15, 0),
        _hold("c004", "w001", "lone", 50, None, 0),
        _hold("c005", "w001", "pair", 20, 30, 0),
        _hold("c005", "w002", "pair", 20, 30, 1),
        _hold("c006", "w001", None, 40, 45, 0),
        _hold("c006", "w001", "present", 40, 45, 1),
        _hold("c007", "w002", "split", 12, 20, 0),
        _hold("c007", "w002", "split", 60, 80, 1),
    ]


def build_interval_timelines(dest: Path) -> None:
    """Build the conformant, declaration-backed interval emit (Decision 20).

    Written through `write_emit`, so the sidecar's registries and declarations come from
    the one fixture authority. One owner per edge case, every interval with
    `left_sim_time > joined_sim_time` or NULL, `join_index` dense per owner in join
    order, every member a records row:
    - claim 33's shape: one owner holding one member twice with the same element values
      (`join_index` 0 and 1, both closed, B's span >= 2): one timeline, one `overlap`
      pair;
    - a closed then an open interval of one member (B's boundary reads as `slice_at`);
    - a lone closed interval of span >= 2 (`gap` and `left_before_join` populations);
    - a lone open interval (in no population);
    - co-joining siblings: two members joining one owner at one instant (two timelines);
    - a NULL versus a non-NULL element value (two timelines);
    - a pair whose rows fall on either side of a `where` boundary on a non-identity
      column.
    `validate` reports no failing check.

    Args:
        dest: The emit directory; created when absent.
    """
    _write_intervals(dest, _timeline_holds())


JOIN_ORDER_ROW_0: tuple[int, int] = (10, 30)
"""`build_join_order_pair`'s row 0 (`joined_sim_time`, `left_sim_time` L)."""


def build_join_order_pair(dest: Path, row_1_joined: int) -> None:
    """Build claim 34's emit: one owner, one member, rows at `join_index` 0 and 1.

    Row 0 is closed with `left_sim_time` L; row 1 joins at `row_1_joined` (> row 0's
    join). `row_1_joined < L` makes `left_before_join` on row 0 raise its join above
    row 1's (C20 beside C10); `row_1_joined > L` keeps C10 alone. Conformant either way.

    Row 0 is `JOIN_ORDER_ROW_0`; row 1 is open. Both hold w001 with one claim.

    Args:
        dest: The emit directory; created when absent.
        row_1_joined: Row 1's `joined_sim_time`.
    """
    joined, left = JOIN_ORDER_ROW_0
    _write_intervals(
        dest,
        [
            _hold("c001", "w001", "day", joined, left, 0),
            _hold("c001", "w001", "day", row_1_joined, None, 1),
        ],
    )
