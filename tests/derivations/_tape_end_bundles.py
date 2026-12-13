"""The spanning fixture's tape's-end bundles the derivation tests share, and
the state-at read of o01 they compare against.

Each bundle is the spanning fixture (`slice_at` 100) corrupted by one or more
author-shaped operations, most on order o01, whose `state__fulfilment` series
is `placed@5, dispatched@30, delivered@60` and whose records cell is
`delivered` (`_support.spanning`). The tape's-end snapshot and
reconciliation tests and the SCD-2 closing-version tests read
them (design doc `docs/architecture/pending/defects-visible-in-every-mode.md`
§ Mechanism 3).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from _support.corrupt_runs import (
    collide_history,
    copy_record,
    drop_history_row,
    hand_edited,
    insert_phantom,
    mutate_cell,
    null_cell,
    offset_history_row,
    write_spanning_bundles,
)

from fabulexa_forge.derivations.state_at import STATE_AT_COLUMNS, build_state_at_sql
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

SLICE_AT = 100
"""The spanning trunk's `slice_at`: the tape's end."""

STATE = "state__fulfilment"
"""o01's corrupted tracked property, bare."""

STATE_COLUMN = f"prop__{STATE}"
"""Its records column."""

DRIFTED = f"{STATE}_drifted"
"""The bare name `schema_drift` renames `STATE` to in the `drifted` bundle."""

MUTATED_CELL = "lost"
"""The sentinel the `mutated` bundle writes into o01's `STATE_COLUMN` cell."""

MISMATCHED_INDEX = 7
"""The o01 `ref_index__customer` cell `mismatch_index` hand-sets (its
customer k01 holds record_index 0)."""

LOYALTY = "state__loyalty"
"""Customer k01's tracked property (`member@0, gold@40`; its cell `gold`)."""

LOYALTY_COLUMN = f"prop__{LOYALTY}"
"""Its records column."""

_SEED = 5

_K01_LOST = mutate_cell(
    "records__customer",
    "k01",
    LOYALTY_COLUMN,
    {"kind": "sentinel", "value": MUTATED_CELL},
)
"""k01's `LOYALTY_COLUMN` cell set to `MUTATED_CELL`."""

TAPE_END_BUNDLES: dict[str, tuple[dict[str, object], ...]] = {
    "null": (null_cell("records__order", "o01", STATE_COLUMN),),
    "mutated": (
        mutate_cell(
            "records__order",
            "o01",
            STATE_COLUMN,
            {"kind": "sentinel", "value": MUTATED_CELL},
        ),
    ),
    "drifted": (
        {
            "kind": "schema_drift",
            "target": {"table": "records__order"},
            "rename_to": {STATE_COLUMN: f"prop__{DRIFTED}"},
        },
    ),
    "dropped_tail": (drop_history_row("order", "o01", STATE, "delivered"),),
    "post_slice": (offset_history_row("order", "o01", STATE, "dispatched", 80),),
    "at_slice": (offset_history_row("order", "o01", STATE, "delivered", 40),),
    "collided": (collide_history("order", "o01", STATE, "delivered"),),
    "copied_null": (
        copy_record("records__order", "o01"),
        null_cell("records__order", "o01", STATE_COLUMN),
        drop_history_row("order", "o01", STATE, "delivered"),
    ),
    "tail_past_slice": (offset_history_row("order", "o01", STATE, "delivered", 50),),
    "phantom": (insert_phantom("records__order", "o01"),),
    "k01_mutated": (_K01_LOST,),
    "k01_at_slice_mutated": (
        offset_history_row("customer", "k01", LOYALTY, "gold", SLICE_AT - 40),
        _K01_LOST,
    ),
    "k01_copied": (copy_record("records__customer", "k01"),),
    "k01_copy_differs": (
        {
            "kind": "duplicate_rows",
            "target": {
                "table": "records__customer",
                "where": {"record_id": "k01"},
                "columns": [LOYALTY_COLUMN, "prop__segment"],
            },
            "amount": {"count": 1},
            "mutation": {"kind": "sentinel", "value": MUTATED_CELL},
        },
    ),
    "q02_head_unreadable": (
        {
            "kind": "mutate_cells",
            "target": {
                "table": "history",
                "where": {
                    "kind": "engine__queue",
                    "record_id": "q02",
                    "property": "head",
                    "value": "order:o03",
                },
                "columns": ["value"],
            },
            "amount": {"count": 1},
            "mutation": {"kind": "sentinel", "value": "x"},
        },
    ),
    "o03_run_uncastable": (
        {
            "kind": "mutate_cells",
            "target": {
                "table": "history",
                "where": {
                    "kind": "order",
                    "record_id": "o03",
                    "property": "run__fulfilment",
                    "value": "0",
                },
                "columns": ["value"],
            },
            "amount": {"count": 1},
            "mutation": {"kind": "sentinel", "value": "x"},
        },
    ),
}
"""Bundle name -> the corrupt operations run over the spanning fixture:
`null` nulls o01's cell and `mutated` sets it to `MUTATED_CELL`; `drifted`
renames the tracked column away from its series; `dropped_tail` drops
`delivered@60` (the as-of at 100 is `dispatched`); `post_slice` moves the
non-latest `dispatched@30` to 110 and `at_slice` moves `delivered@60` onto
100; `collided` moves `delivered` onto 30 (a tie with `dispatched`);
`copied_null` copies o01's row exactly, nulls one copy's cell and drops
`delivered@60`, so both copies disagree with the as-of, each its own way.

The closing-version bundles (design doc § Mechanism 3, Reconciliation;
Decision 23): `tail_past_slice` moves o01's latest `delivered@60` to 110 (the
as-of at 100 is `dispatched`, the cell `delivered`); `phantom` clones o01's
row into a phantom order (its cells, no `history`); `k01_mutated` sets
customer k01's `LOYALTY_COLUMN` cell (as-of `gold@40`) to `MUTATED_CELL`;
`k01_at_slice_mutated` also moves `gold@40` onto 100, so a version already
starts at the tape's end; `k01_copied` copies k01's row exactly;
`k01_copy_differs` adds a copy of k01 whose
`LOYALTY_COLUMN` and untracked `prop__segment` cells are `MUTATED_CELL` (the
original agrees); `o03_run_uncastable` sets order o03's non-latest BIGINT
`run__fulfilment` value `0@20` (its series `0@20, 1@50`) to `x`, which the
declared type cannot read (sprint decision 5's corner);
`q02_head_unreadable` sets engine queue q02's middle any-kind `head` value
`order:o03@20` (its series `NULL@10, order:o03@20, customer:k02@60`) to `x`,
a pair no `<kind>:<id>` split reads (the same corner on a column the SCD-2
render does not CAST)."""


def write_tape_end_bundles(root: Path, names: Sequence[str]) -> dict[str, Path]:
    """Write the spanning fixture into `root / "clean"` and each named
    `TAPE_END_BUNDLES` bundle into `root / <name>`.

    Returns:
        "clean" and each name -> its bundle directory.
    """
    return write_spanning_bundles(
        root, {name: TAPE_END_BUNDLES[name] for name in names}, _SEED
    )


def mismatch_index(source: Path, out: Path) -> Path:
    """Copy bundle `source` to `out` with o01's `ref_index__customer` cell
    hand-set to `MISMATCHED_INDEX`: a cell no corrupt operation writes, so
    the copy is marked only when `source` is.

    Returns:
        `out`.
    """
    return hand_edited(
        source,
        out,
        (
            'UPDATE "records__order"'
            f' SET "ref_index__customer" = {MISMATCHED_INDEX}'
            " WHERE \"record_id\" = 'o01'",
        ),
    )


def o01_value(rows: list[tuple[Any, ...]]) -> object:
    """o01's first property column of a state-at answer (one property)."""
    (value,) = [
        row[len(STATE_AT_COLUMNS)]
        for row in rows
        if row[STATE_AT_COLUMNS.index("record_id")] == "o01"
    ]
    return value


def state_at_o01(emit_dir: Path, prop: str, horizon_ns: int) -> object:
    """o01's `prop` under `build_state_at_sql` at `horizon_ns`."""
    with open_emit(emit_dir) as emit:
        sql = build_state_at_sql(
            emit.sidecar,
            "trunk",
            "order",
            frozenset({prop}),
            horizon_ns,
            ordered=True,
            record_identity=(),
        )
        return o01_value(emit.query(sql, ()))
