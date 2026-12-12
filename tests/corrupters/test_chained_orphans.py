"""Tests for a chained corrupt run over a source whose `forge_corruption`
marker records orphan keys: no phantom takes an earlier orphan's id, and every
phantom's `record_index` lies above an earlier orphan's (design doc
`defects-visible-in-every-mode.md` § Chained runs)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from _support.spanning import write_spanning

from fabulexa_forge.config.models import (
    Amount,
    CorruptConfig,
    DeleteRows,
    InsertRows,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation

_SEEDS = range(8)
"""Enough seeds that the id-derivation rotation tries each of a three-
character id's two transpositions first at least once."""


def _spanning(dest: Path) -> Path:
    """Write the conformance spanning fixture into `dest` (created)."""
    dest.mkdir()
    write_spanning(dest, None)
    return dest


def _corrupt(source: Path, operation: CorruptOperation, seed: int, out: Path) -> Path:
    """Run one operation over `source` into `out`."""
    config = CorruptConfig(seed=seed, operations=[operation])
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out)
    return out


def _add_orphan_keys(emit_dir: Path, entry: int, keys: list[dict[str, object]]) -> None:
    """Hand-add `keys` as `orphan_keys` to one `forge_corruption` entry of
    `emit_dir`'s base.json, adding an entry when the bundle is unmarked."""
    path = emit_dir / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    marks = sidecar.setdefault(
        "forge_corruption",
        [{"code_version": "0.0.0", "config_fingerprint": "f" * 64}],
    )
    marks[entry]["orphan_keys"] = keys
    path.write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def _phantoms(source: Path, out: Path) -> dict[str, int]:
    """The parcel rows of `out` whose record_id `source` does not hold: the
    phantoms, record_id -> record_index."""
    sql = "SELECT record_id, record_index FROM records__parcel"
    with open_emit(source) as emit:
        before = {row["record_id"] for row in emit.query_arrow(sql, ()).to_pylist()}
    with open_emit(out) as emit:
        rows = emit.query_arrow(sql, ()).to_pylist()
    return {
        row["record_id"]: row["record_index"]
        for row in rows
        if row["record_id"] not in before
    }


def _insert_parcels(where: dict[str, str] | None) -> InsertRows:
    """An insert_rows over every parcel `where` selects."""
    return InsertRows(
        kind="insert_rows",
        target=Target(table="records__parcel", where=where),
        amount=Amount(rate=1.0),
    )


def test_phantom_indexes_lie_above_an_earlier_orphans(tmp_path: Path) -> None:
    """After a real delete_rows of parcel p03 (index 2, the table's largest)
    whose marker records it, a chained insert_rows over every parcel mints
    every phantom index above 2 -- without the floor the first phantom would
    take 2 (the surviving parcels' largest index is 1)."""
    deleted = _corrupt(
        _spanning(tmp_path / "src"),
        DeleteRows(
            kind="delete_rows",
            target=Target(table="records__parcel", where={"record_id": "p03"}),
            amount=Amount(count=1),
        ),
        1,
        tmp_path / "deleted",
    )
    _add_orphan_keys(
        deleted, 0, [{"kind": "parcel", "record_id": "p03", "record_index": 2}]
    )

    out = _corrupt(deleted, _insert_parcels(None), 1, tmp_path / "chained")

    phantoms = _phantoms(deleted, out)
    assert len(phantoms) == 2
    assert "p03" not in phantoms
    assert min(phantoms.values()) > 2


def test_no_phantom_takes_an_earlier_orphans_id(tmp_path: Path) -> None:
    """A marker recording orphan `p10` (a transposition of surviving donor
    p01) keeps every seed's phantom off `p10`, over seeds where the unmarked
    source's phantom is `p10`."""
    unmarked = _spanning(tmp_path / "unmarked")
    marked = _spanning(tmp_path / "marked")
    _add_orphan_keys(
        marked, 0, [{"kind": "parcel", "record_id": "p10", "record_index": 7}]
    )
    operation = _insert_parcels({"record_id": "p01"})

    unmarked_ids = set()
    marked_ids = set()
    for seed in _SEEDS:
        unmarked_ids |= set(
            _phantoms(
                unmarked, _corrupt(unmarked, operation, seed, tmp_path / f"u{seed}")
            )
        )
        marked_ids |= set(
            _phantoms(marked, _corrupt(marked, operation, seed, tmp_path / f"m{seed}"))
        )

    assert "p10" in unmarked_ids
    assert "p10" not in marked_ids
