"""The corrupt-run helpers the corrupter, reader and exporter tests share:
write the spanning fixture or its presentation variant into a fresh
directory, build the delete, duplicate, mispoint and dangle operations (an
order's reference, a queue waiter's member id) the unresolved-reference tests
run and the history-row collide and duplicate the same-instant tie tests run,
run author-shaped operations over a source into an output bundle, and
hand-mark a bundle with an earlier run's orphan keys."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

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


def dangle_order_reference(column: str) -> dict[str, object]:
    """A dangle_reference operation on one `records__order` row's `column`."""
    return {
        "kind": "dangle_reference",
        "target": {"table": "records__order", "columns": [column]},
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
    """A dangle_reference operation on one `member__waiter__id` cell of the
    queue waiters whose member kind is `member_kind`."""
    return {
        "kind": "dangle_reference",
        "target": {
            "table": "membership__engine__queue__waiters",
            "where": {"member__waiter__kind": member_kind},
            "columns": ["member__waiter__id"],
        },
        "amount": {"count": 1},
    }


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
