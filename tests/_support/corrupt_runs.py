"""The corrupt-run helpers the corrupter, reader and exporter tests share:
write the spanning fixture or its presentation variant into a fresh
directory, build the delete, duplicate, mispoint and dangle operations (an
order's reference, a queue waiter's member id) the unresolved-reference tests
run, the history-row collide and duplicate the same-instant tie tests run, and
the single-cell null and mutate, history-row drop and offset and phantom
insert the tape's-end tests run,
write the spanning fixture's corrupted bundles (its same-instant tie bundles
among them), run author-shaped operations over a source into an output
bundle, hand-edit a copy of a bundle, and hand-mark a bundle with an earlier
run's orphan keys."""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import duckdb

from _support.spanning import write_spanning, write_spanning_presentation
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


def spanning_dir(dest: Path) -> Path:
    """Create `dest` and write the plain spanning fixture into it.

    Returns:
        `dest`.
    """
    dest.mkdir()
    write_spanning(dest, None)
    return dest


def presentation_dir(dest: Path) -> Path:
    """Create `dest` and write the presentation variant into it (customer
    BIGINT 1001/1002, courier VARCHAR CR-01/CR-02).

    Returns:
        `dest`.
    """
    dest.mkdir()
    write_spanning_presentation(dest, 1001, "CR-", 2, 1)
    return dest


def delete_record(table: str, record_id: str) -> dict[str, object]:
    """A delete_rows operation removing `record_id`'s one row of `table`."""
    return {
        "kind": "delete_rows",
        "target": {"table": table, "where": {"record_id": record_id}},
        "amount": {"count": 1},
    }


def copy_record(table: str, record_id: str) -> dict[str, object]:
    """A duplicate_rows operation copying `record_id`'s one row of `table`
    exactly."""
    return {
        "kind": "duplicate_rows",
        "target": {"table": table, "where": {"record_id": record_id}},
        "amount": {"count": 1},
    }


def duplicate_record(
    table: str, record_id: str, column: str, value: object
) -> dict[str, object]:
    """A duplicate_rows operation copying `record_id`'s one row of `table`,
    the copy's `column` set to the sentinel `value`."""
    return {
        "kind": "duplicate_rows",
        "target": {
            "table": table,
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
        "mutation": {"kind": "sentinel", "value": value},
    }


def _history_row_target(
    kind: str, record_id: str, property_name: str, value: str
) -> dict[str, object]:
    """The `history` target selecting the one row of `record_id`'s
    `property_name` series whose value is `value`."""
    return {
        "table": "history",
        "where": {
            "kind": kind,
            "record_id": record_id,
            "property": property_name,
            "value": value,
        },
    }


def collide_history(
    kind: str, record_id: str, property_name: str, value: str
) -> dict[str, object]:
    """A shift_sim_time `collide` on the one history row of `record_id`'s
    `property_name` series whose value is `value`: the row moves onto its
    predecessor tick (a `tick_collision` defect)."""
    return {
        "kind": "shift_sim_time",
        "target": _history_row_target(kind, record_id, property_name, value),
        "amount": {"count": 1},
        "shift": {"kind": "collide"},
    }


def duplicate_history_row(
    kind: str, record_id: str, property_name: str, value: str
) -> dict[str, object]:
    """A duplicate_rows operation copying that one history row exactly (a
    `duplicate_row` defect: an exact duplicate tick)."""
    return {
        "kind": "duplicate_rows",
        "target": _history_row_target(kind, record_id, property_name, value),
        "amount": {"count": 1},
    }


def null_cell(table: str, record_id: str, column: str) -> dict[str, object]:
    """A null_cells operation nulling `record_id`'s one `column` cell of
    `table`."""
    return {
        "kind": "null_cells",
        "target": {
            "table": table,
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
    }


def mutate_cell(
    table: str, record_id: str, column: str, mutation: Mapping[str, object]
) -> dict[str, object]:
    """A mutate_cells operation applying `mutation` (as an author writes it)
    to `record_id`'s one `column` cell of `table`."""
    return {
        "kind": "mutate_cells",
        "target": {
            "table": table,
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
        "mutation": dict(mutation),
    }


def drop_history_row(
    kind: str, record_id: str, property_name: str, value: str
) -> dict[str, object]:
    """A drop_events operation removing the one history row of `record_id`'s
    `property_name` series whose value is `value`."""
    return {
        "kind": "drop_events",
        "target": _history_row_target(kind, record_id, property_name, value),
        "amount": {"count": 1},
    }


def offset_history_row(
    kind: str, record_id: str, property_name: str, value: str, delta: int
) -> dict[str, object]:
    """A shift_sim_time `offset` moving that one history row by exactly
    `delta` ns (a degenerate uniform distribution): a `shifted_event_time`
    defect, past `slice_at` when the shifted time exceeds it."""
    return {
        "kind": "shift_sim_time",
        "target": _history_row_target(kind, record_id, property_name, value),
        "amount": {"count": 1},
        "shift": {
            "kind": "offset",
            "distribution": {"shape": "uniform", "low": delta, "high": delta},
        },
    }


def insert_phantom(table: str, record_id: str) -> dict[str, object]:
    """An insert_rows operation cloning `record_id`'s one row of `table` into
    a phantom record (cells, no history)."""
    return {
        "kind": "insert_rows",
        "target": {"table": table, "where": {"record_id": record_id}},
        "amount": {"count": 1},
    }


def dangle_order_reference(column: str) -> dict[str, object]:
    """A dangle_reference operation on one `records__order` row's `column`."""
    return {
        "kind": "dangle_reference",
        "target": {"table": "records__order", "columns": [column]},
        "amount": {"count": 1},
    }


def dangle_record_reference(
    table: str, record_id: str, column: str
) -> dict[str, object]:
    """A dangle_reference operation on `record_id`'s one `column` cell of
    `table`."""
    return {
        "kind": "dangle_reference",
        "target": {
            "table": table,
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
    }


def mispoint_order_reference(record_id: str, column: str) -> dict[str, object]:
    """A mispoint_reference operation rewriting order `record_id`'s `column`
    to another real record of its target kind."""
    return {
        "kind": "mispoint_reference",
        "target": {
            "table": "records__order",
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
    }


def dangle_waiter(member_kind: str) -> dict[str, object]:
    """A dangle_reference operation on one `member__subject__id` cell of the
    queue waiters whose member kind is `member_kind`."""
    return {
        "kind": "dangle_reference",
        "target": {
            "table": "membership__engine__queue__waiters",
            "where": {"member__subject__kind": member_kind},
            "columns": ["member__subject__id"],
        },
        "amount": {"count": 1},
    }


SPANNING_TIE_BUNDLES: dict[str, tuple[dict[str, object], ...]] = {
    "collide_k01": (collide_history("customer", "k01", "state__loyalty", "gold"),),
    "collide_o01": (collide_history("order", "o01", "state__fulfilment", "delivered"),),
    "duplicate_o02": (
        duplicate_history_row("order", "o02", "state__fulfilment", "dispatched"),
    ),
    "run_tie_o03": (collide_history("order", "o03", "run__fulfilment", "1"),),
    "copy_then_collide_o01": (
        copy_record("records__order", "o01"),
        collide_history("order", "o01", "state__fulfilment", "delivered"),
    ),
}
"""The spanning fixture's same-instant tie bundles, by name -> the corrupt
operations run over it. `collide_k01` moves customer k01's `state__loyalty`
`gold` onto its predecessor tick 0 (`member@0, gold@0`). The orders are `o01` (`placed@5, dispatched@30,
delivered@60`), `o02` (`placed@25, dispatched@30`) and `o03` (`NULL@20,
placed@50`; `run__fulfilment` `0@20, 1@50`): `collide_o01` moves o01's
`delivered` onto 30 (two sub-events at 30); `duplicate_o02` writes o02's
`dispatched@30` twice (an empty second sub-event); `run_tie_o03` moves o03's
`run__fulfilment` `1` onto 20 (a tie on `run__fulfilment` only);
`copy_then_collide_o01` copies o01's records row exactly, then collides."""


def write_spanning_tie_bundles(
    root: Path, names: Sequence[str], seed: int
) -> dict[str, Path]:
    """Write the spanning fixture into `root / "clean"` and each named
    `SPANNING_TIE_BUNDLES` bundle into `root / <name>`.

    Returns:
        "clean" and each name -> its bundle directory.
    """
    return write_spanning_bundles(
        root, {name: SPANNING_TIE_BUNDLES[name] for name in names}, seed
    )


def write_spanning_bundles(
    root: Path,
    bundles: Mapping[str, Sequence[Mapping[str, object]]],
    seed: int,
) -> dict[str, Path]:
    """Write the spanning fixture into `root / "clean"` and, per name in
    `bundles`, `run_corrupt` its operations over it into `root / <name>`.

    Returns:
        "clean" and each name -> its bundle directory.
    """
    clean = spanning_dir(root / "clean")
    written = {"clean": clean}
    for name, operations in bundles.items():
        written[name] = run_corrupt(clean, operations, root / name, seed)
    return written


def run_corrupt(
    source: Path,
    operations: Sequence[Mapping[str, object]],
    out: Path,
    seed: int,
) -> Path:
    """Validate `operations` (each as an author writes it in YAML) into a
    CorruptConfig with `seed`, run `corrupt_emit` over `source` into `out`.

    Returns:
        `out`.
    """
    config = CorruptConfig.model_validate(
        {"seed": seed, "operations": list(operations)}
    )
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out)
    return out


def hand_edited(source: Path, out: Path, statements: Sequence[str]) -> Path:
    """Copy bundle `source` to `out` (must not exist) and run `statements`
    over the copy's run.duckdb: a defect no corrupt operation writes (a
    hand-mismatched cell, a hand-edited `history` value). The sidecar is
    copied verbatim.

    Returns:
        `out`.
    """
    shutil.copytree(source, out)
    with duckdb.connect(str(out / "run.duckdb")) as conn:
        for statement in statements:
            conn.execute(statement)
        conn.execute("CHECKPOINT")
    return out


def add_orphan_keys(emit_dir: Path, entry: int, keys: Sequence[object]) -> None:
    """Hand-add `keys` as `orphan_keys` to one `forge_corruption` entry of
    `emit_dir`'s base.json, adding an entry when the bundle is unmarked.

    Args:
        emit_dir: The bundle to mark.
        entry: The `forge_corruption` entry's position.
        keys: The orphan keys, each as the sidecar writes it.
    """
    path = emit_dir / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    marks = sidecar.setdefault(
        "forge_corruption",
        [{"code_version": "0.0.0", "config_fingerprint": "f" * 64}],
    )
    marks[entry]["orphan_keys"] = list(keys)
    path.write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
