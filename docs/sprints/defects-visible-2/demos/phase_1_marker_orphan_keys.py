#!/usr/bin/env python
"""
Demo: the reader's orphan keys and the chained-run carry.

Corrupts the spanning fixture with `delete_rows` of parcel p03 (unreferenced,
history-less, record_index 2), then hand-adds that run's `orphan_keys`
({parcel, p03, 2}) to the output base.json, as Phase 2 will write it, and
prints `Sidecar.orphan_keys`. Runs a chained `insert_rows` over every parcel
and prints each phantom's id and index (none p03, all above 2) and the
output's `forge_corruption` (the first entry carried unchanged). Then shows
the `SidecarStructureError` text for two entries recording p03 at 2 and at 5,
and an entry without `orphan_keys` reading as none.

Sprint: defects-visible-2
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defects-visible-2/demos/phase_1_marker_orphan_keys.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.reader import SidecarStructureError  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

DELETE_CONFIG = """
seed: 1
operations:
  - kind: delete_rows
    target:
      table: records__parcel
      where: {record_id: p03}
    amount: {count: 1}
"""

INSERT_CONFIG = """
seed: 1
operations:
  - kind: insert_rows
    target:
      table: records__parcel
    amount: {rate: 1.0}
"""

P03_AT_2 = {"kind": "parcel", "record_id": "p03", "record_index": 2}


def corrupt(source: Path, config_yaml: str, out: Path) -> Path:
    """Run `config_yaml` over `source` into `out`."""
    config = CorruptConfig.model_validate(yaml.safe_load(config_yaml))
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out)
    return out


def load_sidecar(emit_dir: Path) -> dict[str, object]:
    """The parsed base.json of `emit_dir`."""
    loaded: dict[str, object] = json.loads(
        (emit_dir / "base.json").read_text(encoding="utf-8")
    )
    return loaded


def set_marker(emit_dir: Path, entries: list[object]) -> None:
    """Replace the forge_corruption member of `emit_dir`'s base.json."""
    sidecar = load_sidecar(emit_dir)
    sidecar["forge_corruption"] = entries
    (emit_dir / "base.json").write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def parcels(emit_dir: Path) -> dict[str, int]:
    """record_id -> record_index of every parcel in `emit_dir`."""
    with open_emit(emit_dir) as emit:
        rows = emit.query_arrow(
            "SELECT record_id, record_index FROM records__parcel", ()
        ).to_pylist()
    return {row["record_id"]: row["record_index"] for row in rows}


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "spanning"
        source.mkdir()
        write_spanning(source, None)
        print(f"source parcels: {parcels(source)}")

        deleted = corrupt(source, DELETE_CONFIG, root / "deleted")
        marker = load_sidecar(deleted)["forge_corruption"]
        assert isinstance(marker, list)
        first_entry = {**marker[0], "orphan_keys": [P03_AT_2]}
        set_marker(deleted, [first_entry])
        with open_emit(deleted) as emit:
            orphan_keys = dict(emit.sidecar.orphan_keys)
        print(f"after delete_rows of p03, parcels: {parcels(deleted)}")
        print(f"Sidecar.orphan_keys: {orphan_keys}")

        chained = corrupt(deleted, INSERT_CONFIG, root / "chained")
        before = parcels(deleted)
        phantoms = {
            id_: index for id_, index in parcels(chained).items() if id_ not in before
        }
        print(f"chained insert_rows phantoms (id -> record_index): {phantoms}")
        written = load_sidecar(chained)["forge_corruption"]
        assert isinstance(written, list)
        print("chained output forge_corruption:")
        print(json.dumps(written, indent=2))
        if "p03" in phantoms or min(phantoms.values()) <= 2:
            print("FAIL: a phantom took p03's id or an index at or below 2")
            return 1
        if written[0] != first_entry:
            print("FAIL: the first entry was not carried unchanged")
            return 1

        conflict = {**first_entry, "orphan_keys": [{**P03_AT_2, "record_index": 5}]}
        set_marker(deleted, [first_entry, conflict])
        with open_emit(deleted) as emit:
            try:
                _ = emit.sidecar.orphan_keys
            except SidecarStructureError as exc:
                print(f"p03 at 2 and at 5 refuses: SidecarStructureError: {exc}")
            else:
                print("FAIL: conflicting orphan keys were accepted")
                return 1

        bare = {
            member: value
            for member, value in first_entry.items()
            if member != "orphan_keys"
        }
        set_marker(deleted, [bare])
        with open_emit(deleted) as emit:
            (mark,) = emit.sidecar.forge_corruption
            union = dict(emit.sidecar.orphan_keys)
        print(
            f"entry without orphan_keys: CorruptionMark.orphan_keys="
            f"{mark.orphan_keys}, Sidecar.orphan_keys={union}"
        )
        if mark.orphan_keys is not None or union:
            print("FAIL: an entry without the member read as recording keys")
            return 1

    print(
        "SUCCESS: orphan keys parse, carry, floor the index mark and refuse conflicts"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
