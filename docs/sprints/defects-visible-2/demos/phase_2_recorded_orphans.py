#!/usr/bin/env python
"""
Demo: corrupt runs record orphan keys.

Corrupts the spanning presentation variant (customer BIGINT presentation_id
from 1001, courier VARCHAR "CR-01" / "CR-02") with `delete_rows` of customer
k02 and courier r02 (both referenced), `dangle_reference` on
`order.customer`, `order.courier` and the `waiters` member id, and
`duplicate_rows` then `delete_rows` of one `order` o01 copy (its sibling
survives, so it orphans nothing). Prints the run's `orphan_keys` and, for each
orphan, every `ref_index__` cell naming it beside the recorded index. Then
dangles `order.courier` on a variant whose couriers already hold
`__dangling__0` and `__dangling__1` as presentation keys: n moves past both
held mints, to 2. Finally, a run that orphans nothing writes `orphan_keys: []`.

Sprint: defects-visible-2
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/defects-visible-2/demos/phase_2_recorded_orphans.py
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

ORPHANING_CONFIG = """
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

COURIER_DANGLE_CONFIG = """
seed: 7
operations:
  - kind: dangle_reference
    target: {table: records__order, columns: [prop__courier]}
    amount: {count: 1}
"""

NOTHING_ORPHANED_CONFIG = """
seed: 7
operations:
  - kind: null_cells
    target: {table: records__customer, columns: [prop__segment]}
    amount: {count: 1}
"""


def corrupt(source: Path, config_yaml: str, out: Path) -> list[dict[str, object]]:
    """Run `config_yaml` over `source` into `out`; the run's orphan_keys."""
    config = CorruptConfig.model_validate(yaml.safe_load(config_yaml))
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out)
    sidecar = json.loads((out / "base.json").read_text(encoding="utf-8"))
    keys: list[dict[str, object]] = sidecar["forge_corruption"][-1]["orphan_keys"]
    return keys


def ref_index_cells(emit_dir: Path, kind: str, record_id: str) -> list[str]:
    """Every `ref_index__` cell of `emit_dir` whose reference names
    (`kind`, `record_id`), as `table.column=value` text."""
    cells: list[str] = []
    with open_emit(emit_dir) as emit:
        for spec in emit.sidecar.tables():
            if spec.category != "records":
                continue
            for col in spec.columns:
                sibling = "ref_index__" + col.name.removeprefix("prop__")
                if col.references == kind:
                    kind_filter = "TRUE"
                elif col.references_kind_column is not None:
                    kind_filter = f"\"{col.references_kind_column}\" = '{kind}'"
                else:
                    continue
                rows = emit.query_arrow(
                    f'SELECT "{sibling}" AS ix FROM "{spec.name}"'
                    f' WHERE "{col.name}" = ? AND {kind_filter}',
                    (record_id,),
                ).to_pylist()
                cells += [f"{spec.name}.{sibling}={row['ix']}" for row in rows]
    return cells


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "variant"
        source.mkdir()
        write_spanning_presentation(source, 1001, "CR-", 2, 1)

        out = root / "orphaned"
        keys = corrupt(source, ORPHANING_CONFIG, out)
        print("run orphan_keys:")
        print(json.dumps(keys, indent=2))
        recorded = {(key["kind"], key["record_id"]) for key in keys}
        for key in keys:
            cells = ref_index_cells(out, str(key["kind"]), str(key["record_id"]))
            print(
                f"  {key['kind']}:{key['record_id']} recorded index"
                f" {key['record_index']}: {cells or 'no ref_index__ cell'}"
            )
            if any(not cell.endswith(f"={key['record_index']}") for cell in cells):
                print("FAIL: a ref_index__ cell disagrees with the recorded index")
                return 1
        expected = {
            ("customer", "k02"),
            ("courier", "r02"),
            ("customer", "__dangling__0"),
            ("courier", "__dangling__0"),
        }
        if not expected <= recorded:
            print(f"FAIL: expected at least {sorted(expected)}")
            return 1
        if ("order", "o01") in recorded:
            print("FAIL: the deleted o01 copy whose sibling survives was recorded")
            return 1
        print("  order:o01 (one copy deleted, its sibling survives): not recorded")

        held = root / "held"
        held.mkdir()
        write_spanning_presentation(held, 1001, "__dangling__", 1, 0)
        held_keys = corrupt(held, COURIER_DANGLE_CONFIG, root / "held_out")
        print(
            "couriers holding presentation keys __dangling__0 and __dangling__1;"
            f" the dangle records: {held_keys}"
        )
        if held_keys != [
            {
                "kind": "courier",
                "record_id": "__dangling__2",
                "record_index": -3,
                "presentation_id": "__dangling__2",
            }
        ]:
            print("FAIL: n did not move past the held mints")
            return 1

        nothing = corrupt(source, NOTHING_ORPHANED_CONFIG, root / "nothing")
        print(f"a run orphaning nothing writes orphan_keys: {nothing}")
        if nothing != []:
            print("FAIL: expected an empty list")
            return 1

    print("SUCCESS: corrupt runs record orphan keys consistent with ref_index__ cells")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
