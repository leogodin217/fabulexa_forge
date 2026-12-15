"""Tests for a chained corrupt run over a source whose `forge_corruption`
marker records orphan keys: no phantom takes an earlier orphan's id, every
phantom's `record_index` lies above an earlier orphan's (design doc
`docs/architecture/corrupters.md` § Orphan keys), and a chained dangle's mint
avoids every earlier orphan's id and presentation key (the S5 design's Decision 22 as amended
by defects-visible-3 sprint decision 2)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.corrupt_runs import add_orphan_keys, run_corrupt, spanning_dir
from _support.spanning import write_spanning_presentation

from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import OrphanKey

if TYPE_CHECKING:
    from pathlib import Path

_SEEDS = range(8)
"""Enough seeds that the id-derivation rotation tries each of a three-
character id's two transpositions first at least once."""


def _phantoms(source: Path, out: Path) -> dict[str, int]:
    """The parcel rows of `out` whose record_id `source` does not hold: the
    phantoms, record_id -> record_index."""
    sql = "SELECT record_id, record_index FROM records__parcel"
    with open_emit(source) as emit:
        before = {
            row["record_id"] for row in emit.query_typed(sql, ()).data.to_pylist()
        }
    with open_emit(out) as emit:
        rows = emit.query_typed(sql, ()).data.to_pylist()
    return {
        row["record_id"]: row["record_index"]
        for row in rows
        if row["record_id"] not in before
    }


def _insert_parcels(where: dict[str, str] | None) -> dict[str, object]:
    """An insert_rows over every parcel `where` selects, as an author writes it."""
    target: dict[str, object] = {"table": "records__parcel"}
    if where is not None:
        target["where"] = where
    return {"kind": "insert_rows", "target": target, "amount": {"rate": 1.0}}


def test_phantom_indexes_lie_above_an_earlier_orphans(tmp_path: Path) -> None:
    """After a real delete_rows of parcel p03 (index 2, the table's largest)
    whose marker records it, a chained insert_rows over every parcel mints
    every phantom index above 2 -- without the floor the first phantom would
    take 2 (the surviving parcels' largest index is 1)."""
    deleted = run_corrupt(
        spanning_dir(tmp_path / "src"),
        [
            {
                "kind": "delete_rows",
                "target": {"table": "records__parcel", "where": {"record_id": "p03"}},
                "amount": {"count": 1},
            }
        ],
        tmp_path / "deleted",
        1,
    )
    add_orphan_keys(
        deleted, 0, [{"kind": "parcel", "record_id": "p03", "record_index": 2}]
    )

    out = run_corrupt(deleted, [_insert_parcels(None)], tmp_path / "chained", 1)

    phantoms = _phantoms(deleted, out)
    assert len(phantoms) == 2
    assert "p03" not in phantoms
    assert min(phantoms.values()) > 2


def test_no_phantom_takes_an_earlier_orphans_id(tmp_path: Path) -> None:
    """A marker recording orphan `p10` (a transposition of surviving donor
    p01) keeps every seed's phantom off `p10`, over seeds where the unmarked
    source's phantom is `p10`."""
    unmarked = spanning_dir(tmp_path / "unmarked")
    marked = spanning_dir(tmp_path / "marked")
    add_orphan_keys(
        marked, 0, [{"kind": "parcel", "record_id": "p10", "record_index": 7}]
    )
    operation = _insert_parcels({"record_id": "p01"})

    unmarked_ids = set()
    marked_ids = set()
    for seed in _SEEDS:
        unmarked_ids |= set(
            _phantoms(
                unmarked,
                run_corrupt(unmarked, [operation], tmp_path / f"u{seed}", seed),
            )
        )
        marked_ids |= set(
            _phantoms(
                marked, run_corrupt(marked, [operation], tmp_path / f"m{seed}", seed)
            )
        )

    assert "p10" in unmarked_ids
    assert "p10" not in marked_ids


def test_chained_dangle_mints_past_an_earlier_orphans_id_and_key(
    tmp_path: Path,
) -> None:
    """The presentation variant (1001, "CR-", 2, 1) hand-marked with an
    earlier courier orphan holding id `__dangling__0` and presentation key
    `__dangling__1`: a chained dangle toward courier skips n 0 (the earlier
    id) and n 1 (the earlier key) and records `__dangling__2` for id, index and
    key alike; the output opens and its `orphan_keys` holds both orphans."""
    source = tmp_path / "src"
    source.mkdir()
    write_spanning_presentation(source, 1001, "CR-", 2, 1)
    earlier = {
        "kind": "courier",
        "record_id": "__dangling__0",
        "record_index": 9,
        "presentation_id": "__dangling__1",
    }
    add_orphan_keys(source, 0, [earlier])

    out = run_corrupt(
        source,
        [
            {
                "kind": "dangle_reference",
                "target": {"table": "records__order", "columns": ["prop__courier"]},
                "amount": {"count": 1},
            }
        ],
        tmp_path / "chained",
        7,
    )

    with open_emit(out) as emit:
        minted = emit.sidecar.forge_corruption[-1].orphan_keys
        held = dict(emit.sidecar.orphan_keys)
    assert minted == (OrphanKey("courier", "__dangling__2", -3, "__dangling__2"),)
    assert held == {
        ("courier", "__dangling__0"): OrphanKey(
            "courier", "__dangling__0", 9, "__dangling__1"
        ),
        ("courier", "__dangling__2"): OrphanKey(
            "courier", "__dangling__2", -3, "__dangling__2"
        ),
    }
