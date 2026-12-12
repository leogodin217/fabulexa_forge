#!/usr/bin/env python
"""
Demo: orphan-key plumbing and the chained-run mint seam.

1. A chained `dangle_reference` over a hand-marked source: the presentation
   variant whose marker records an earlier courier orphan holding id
   `__dangling__0` and presentation key `__dangling__1`. The mint avoids both,
   so the chained run mints `__dangling__2` for id and key alike, and the
   output opens with both orphans in `Sidecar.orphan_keys`.
2. The orphan-key relation over the UUID variant after deleting customer k02
   and dangling `records__order.prop__customer`: k02's recorded key comes back
   in the bundle's declared `presentation_id` type (UUID on the UUID source
   carrying the run's marker), and the dangle carries no presentation key (no
   row).
3. The UBIGINT variant's dangle records no presentation key either.

Sprint: defects-visible-3
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defects-visible-3/demos/phase_1_orphan_key_plumbing.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import run_corrupt  # noqa: E402
from _support.spanning import (  # noqa: E402
    write_spanning_presentation,
    write_spanning_presentation_typed,
)

from fabulexa_forge.reader.emit import open_emit  # noqa: E402
from fabulexa_forge.reader.records_columns import presentation_id_type  # noqa: E402
from fabulexa_forge.reader.relations import build_orphan_key_relation_sql  # noqa: E402
from fabulexa_forge.reader.sidecar import OrphanKey  # noqa: E402

DANGLE_COURIER = {
    "kind": "dangle_reference",
    "target": {"table": "records__order", "columns": ["prop__courier"]},
    "amount": {"count": 1},
}
DELETE_K02 = {
    "kind": "delete_rows",
    "target": {"table": "records__customer", "where": {"record_id": "k02"}},
    "amount": {"count": 1},
}
DANGLE_CUSTOMER = {
    "kind": "dangle_reference",
    "target": {"table": "records__order", "columns": ["prop__customer"]},
    "amount": {"count": 1},
}
K02_UUID = "00000000-0000-4000-8000-000000000002"
EARLIER_ORPHAN = {
    "kind": "courier",
    "record_id": "__dangling__0",
    "record_index": 9,
    "presentation_id": "__dangling__1",
}


def _mark(emit_dir: Path, keys: list[dict[str, Any]]) -> None:
    """Hand-mark `emit_dir` with one earlier run recording `keys`."""
    path = emit_dir / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    sidecar["forge_corruption"] = [
        {"code_version": "0.0.0", "config_fingerprint": "f" * 64, "orphan_keys": keys}
    ]
    path.write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def _marks(emit_dir: Path) -> list[dict[str, Any]]:
    """`emit_dir`'s `forge_corruption` entries, as written."""
    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    marks: list[dict[str, Any]] = sidecar["forge_corruption"]
    return marks


def _last_run_keys(emit_dir: Path) -> tuple[OrphanKey, ...]:
    """The orphan keys `emit_dir`'s last corrupt run recorded."""
    with open_emit(emit_dir) as emit:
        keys = emit.sidecar.forge_corruption[-1].orphan_keys
    assert keys is not None
    return keys


def _chained_mint(work: Path) -> None:
    """Part 1: the chained run avoids the earlier orphan's id and key."""
    source = work / "marked"
    source.mkdir()
    write_spanning_presentation(source, 1001, "CR-", 2, 1)
    _mark(source, [EARLIER_ORPHAN])
    out = run_corrupt(source, [DANGLE_COURIER], work / "chained", 7)

    minted = _last_run_keys(out)
    print("chained run minted:", minted)
    assert minted == (OrphanKey("courier", "__dangling__2", -3, "__dangling__2"),)
    with open_emit(out) as emit:
        held = sorted(emit.sidecar.orphan_keys)
    print("Sidecar.orphan_keys:", held)
    assert held == [("courier", "__dangling__0"), ("courier", "__dangling__2")]


def _print_relations(emit_dir: Path, label: str) -> None:
    """Print customer's orphan-key relation on both surfaces over `emit_dir`;
    the presentation surface carries k02 only, typed as the bundle declares
    `records__customer.presentation_id`."""
    with open_emit(emit_dir) as emit:
        declared = presentation_id_type(emit.sidecar.table("records__customer"))
        for surface in ("record_index", "presentation_id"):
            sql = build_orphan_key_relation_sql(emit.sidecar, "customer", surface)
            assert sql is not None
            rows = emit.query_arrow(sql, ()).to_pylist()
            column_type = emit.query_arrow(f"DESCRIBE {sql}", ()).to_pylist()[1][
                "column_type"
            ]
            print(f"{label} customer {surface} ({column_type}): {rows}")
            if surface == "presentation_id":
                assert column_type == declared
                assert [row["record_id"] for row in rows] == ["k02"]
                assert str(rows[0]["presentation_id"]) == K02_UUID
            else:
                assert {row["record_id"] for row in rows} == {"k02", "__dangling__0"}


def _uuid_relation(work: Path) -> None:
    """Part 2: the orphan-key relation over the UUID variant. The corrupt
    output's writer round-trips through Arrow, which declares the column
    VARCHAR there; the same recorded marker on the UUID source shows the key
    cast to UUID."""
    source = work / "uuid"
    source.mkdir()
    write_spanning_presentation_typed(source, "UUID")
    out = run_corrupt(source, [DELETE_K02, DANGLE_CUSTOMER], work / "uuid_out", 7)
    _print_relations(out, "corrupt output:")

    marked = work / "uuid_marked"
    marked.mkdir()
    write_spanning_presentation_typed(marked, "UUID")
    _mark(marked, _marks(out)[-1]["orphan_keys"])
    with open_emit(marked) as emit:
        assert presentation_id_type(emit.sidecar.table("records__customer")) == "UUID"
    _print_relations(marked, "UUID source with the run's marker:")


def _ubigint_dangle(work: Path) -> None:
    """Part 3: the UBIGINT variant's dangle records no presentation key."""
    source = work / "ubigint"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    keys = _last_run_keys(
        run_corrupt(source, [DANGLE_CUSTOMER], work / "ubigint_out", 7)
    )
    print("UBIGINT dangle recorded:", keys)
    assert keys == (OrphanKey("customer", "__dangling__0", -1, None),)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        _chained_mint(work)
        _uuid_relation(work)
        _ubigint_dangle(work)
    print(
        "SUCCESS: the chained mint avoids earlier orphans; the orphan-key"
        " relation types UUID keys and omits keyless dangles"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
