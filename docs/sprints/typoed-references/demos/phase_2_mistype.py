#!/usr/bin/env python
"""
Demo: `mistype_reference` writes an almost-right id, and an almost-right key.

Writes the typed world, its gadgets referencing owners keyed by UUID. Misspells
every gadget's `owner` under each of the three mutations. Prints each misspelt
id, index and presentation key beside the owner's own, and asserts that none of
the three names an owner, that the cell's `ref_index__` holds the recorded index,
and that the defects carry the recorded key.

Sprint: typoed-references
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/typoed-references/demos/phase_2_mistype.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.typed_world import write_typed_emit  # noqa: E402

from fabulexa_forge import cli  # noqa: E402

CORRUPT_CONFIG = """
seed: 11
operations:
  - kind: mistype_reference
    target: {{table: records__gadget, columns: [prop__owner]}}
    amount: {{rate: 1.0}}
    mutation: {mutation}
"""

MUTATIONS = {
    "typo": ("{kind: typo}", "mistyped_reference"),
    "case": ("{kind: case, form: upper}", "case_drift_reference"),
    "whitespace": ("{kind: whitespace, where: trailing}", "whitespace_pad_reference"),
}
"""Each mutation as an author writes it, and its defect class."""


def rows(emit: Path, sql: str) -> list[tuple[str, int, str]]:
    """One query's rows over an emit's `run.duckdb`."""
    with duckdb.connect(str(emit / "run.duckdb"), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def show(source: Path, scratch: Path, name: str) -> None:
    """Corrupt `source` under one mutation, print its orphans and check them."""
    mutation, defect_class = MUTATIONS[name]
    config = scratch / f"{name}.yaml"
    config.write_text(CORRUPT_CONFIG.format(mutation=mutation), encoding="utf-8")
    out = scratch / name
    code = cli.main(
        ["corrupt", str(source), "--config", str(config), "--out", str(out)]
    )
    assert code == 0

    owners = rows(
        out,
        "SELECT record_id, record_index, CAST(presentation_id AS VARCHAR)"
        " FROM records__owner ORDER BY record_index",
    )
    was = {
        gadget: owner
        for gadget, _index, owner in rows(
            source,
            "SELECT record_id, ref_index__owner, prop__owner FROM records__gadget",
        )
    }
    cells = rows(
        out,
        "SELECT record_id, ref_index__owner, prop__owner"
        " FROM records__gadget ORDER BY record_index",
    )
    sidecar = json.loads((out / "base.json").read_text(encoding="utf-8"))
    orphans = sidecar["forge_corruption"][-1]["orphan_keys"]
    keys = {orphan["record_id"]: orphan for orphan in orphans}

    print(f"\nmutation: {mutation}")
    print(f"  {'':10}{'id':9}{'index':>6}  presentation key")
    for gadget, index, new_id in cells:
        own_id, own_index, own_key = next(o for o in owners if o[0] == was[gadget])
        key = keys[new_id]
        print(f"  {gadget + ' was':10}{own_id!r:9}{own_index:>6}  {own_key}")
        print(f"  {'   now':10}{new_id!r:9}{index:>6}  {key['presentation_id']}")
        assert index == key["record_index"]
        for held, slipped in zip(
            zip(*owners, strict=True),
            (new_id, index, key["presentation_id"]),
            strict=True,
        ):
            assert slipped not in held

    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    assert len(manifest["defects"]) == len(cells)
    for defect in manifest["defects"]:
        assert defect["class"] == defect_class
        assert defect["impact"] == ["C6", "C17"]
        assert defect["orphan_key"] == keys[defect["orphan_key"]["record_id"]]
    print(f"  {len(cells)} defects, class {defect_class}, impact C6 and C17")


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        source = scratch / "emit"
        source.mkdir()
        write_typed_emit(source, presentation_id_type="UUID", history_texts={})
        for name in MUTATIONS:
            show(source, scratch, name)
    print("\nSUCCESS: no misspelt id, index or key names an owner")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
