#!/usr/bin/env python
"""
Demo: defects.json version 3 names each orphaning defect's orphan key.

Runs Phase 2's corruption of the spanning presentation variant (customer
BIGINT presentation_id from 1001, courier VARCHAR "CR-01" / "CR-02"):
`delete_rows` of customer k02 and courier r02, `dangle_reference` on
`order.customer`, `order.courier` and the `waiters` member id, and
`duplicate_rows` then `delete_rows` of one `order` o01 copy. Prints
`defect_manifest_version`, each `dangling_reference` and `deleted_row`
defect's `orphan_key` beside the run's `base.json` `orphan_keys` entry for the
same (kind, record_id), the deleted o01 copy's defect without one (its sibling
survives), and the schema's `orphan_key` property.

Sprint: defects-visible-2
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/defects-visible-2/demos/phase_3_manifest_v3.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning_presentation  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SAMPLE_CONFIG = """
seed: 7
operations:
  - kind: delete_rows
    target: {table: records__customer, where: {record_id: k02}}
    amount: {count: 1}
  - kind: delete_rows
    target: {table: records__courier, where: {record_id: r02}}
    amount: {count: 1}
  - kind: dangle_reference
    target: {table: records__order, columns: [prop__customer]}
    amount: {count: 1}
  - kind: dangle_reference
    target: {table: records__order, columns: [prop__courier]}
    amount: {count: 1}
  - kind: dangle_reference
    target: {table: membership__engine__queue__waiters, columns: [member__waiter__id]}
    amount: {count: 1}
  - kind: duplicate_rows
    target: {table: records__order, where: {record_id: o01}}
    amount: {count: 1}
  - kind: delete_rows
    target: {table: records__order, where: {record_id: o01}}
    amount: {count: 1}
"""

SCHEMA_PATH = Path("src/fabulexa_forge/corrupters/defect_manifest.schema.json")


def _subject(defect: dict[str, object]) -> str:
    """A defect's class and locator, as one line of text."""
    location = defect["location"]
    assert isinstance(location, dict)
    where = f"{location['table']}"
    if "row" in location:
        where += f" {dict(location['row']['keys'])['record_id']}"
    if "column" in location:
        where += f".{location['column']}"
    return f"{defect['class']} @ {where}"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "variant"
        source.mkdir()
        write_spanning_presentation(source, 1001, "CR-", 2, 1)
        out = root / "corrupted"
        config = CorruptConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
        with open_emit(source) as emit:
            corrupt_emit(emit, config, out)
        sidecar = json.loads((out / "base.json").read_text(encoding="utf-8"))
        manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))

    recorded = {
        (key["kind"], key["record_id"]): key
        for key in sidecar["forge_corruption"][-1]["orphan_keys"]
    }
    print(f"defect_manifest_version: {manifest['defect_manifest_version']}")
    if manifest["defect_manifest_version"] != 3:
        print("FAIL: expected version 3")
        return 1

    carried: set[tuple[str, str]] = set()
    o01_without_key = False
    for defect in manifest["defects"]:
        if defect["class"] not in ("dangling_reference", "deleted_row"):
            if "orphan_key" in defect:
                print(f"FAIL: {_subject(defect)} carries an orphan_key")
                return 1
            continue
        key = defect.get("orphan_key")
        print(_subject(defect))
        if key is None:
            print("    orphan_key: (none)")
            o01_without_key |= _subject(defect) == "deleted_row @ records__order o01"
            continue
        pair = (key["kind"], key["record_id"])
        carried.add(pair)
        print(f"    orphan_key:          {json.dumps(key, sort_keys=True)}")
        entry = json.dumps(recorded.get(pair), sort_keys=True)
        print(f"    base.json entry:     {entry}")
        if recorded.get(pair) != key:
            print("FAIL: the defect's orphan_key differs from the run's entry")
            return 1

    if carried != set(recorded):
        print(f"FAIL: carried {sorted(carried)} != recorded {sorted(recorded)}")
        return 1
    if not o01_without_key:
        print("FAIL: the deleted o01 copy's defect should carry no orphan_key")
        return 1

    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    defect_schema = schema["$defs"]["ManifestDefect"]
    print("schema ManifestDefect.properties.orphan_key:")
    print(f"    {json.dumps(defect_schema['properties']['orphan_key'])}")
    print(f"    required: {'orphan_key' in defect_schema['required']}")
    key_required = schema["$defs"]["OrphanKeyModel"]["required"]
    print(f"schema OrphanKeyModel.required: {key_required}")

    print(
        "SUCCESS: every dangling_reference and orphaning records deleted_row"
        " carries its run entry's orphan_key; the surviving-sibling copy carries none"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
