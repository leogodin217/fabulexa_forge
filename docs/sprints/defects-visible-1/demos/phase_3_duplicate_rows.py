#!/usr/bin/env python
"""
Demo: a `duplicate_rows` bundle exports one output row per bundle row of its grain.

1. Writes the spanning fixture and corrupts it with `duplicate_rows`: order
   `o02`, customer `k01` with a conflicting `segment` copy, and the capacity
   membership row holding `o02`.
2. Exports it in dimensional (the `init` proposal plus a `customer` segment
   lookup on `fact_order` and a `via: membership` courier fact) and in base,
   and prints each table's rows beside the bundle's rows of its grain.
3. Corrupts the clean fixture with `duplicate_rows` on `o02` followed by
   `dangle_reference` on one of its copies, exports `fact_order` under a
   `record_id` surface, and prints the dangled copy's FK beside its sibling's.

Sprint: defects-visible-1
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/defects-visible-1/demos/phase_3_duplicate_rows.py
"""

from __future__ import annotations

import csv
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

DUPLICATE_CONFIG = """
seed: 5
operations:
  - kind: duplicate_rows
    name: dup_order
    target: {table: records__order, where: {record_id: o02}}
    amount: {count: 1}
  - kind: duplicate_rows
    name: dup_customer_conflict
    target:
      table: records__customer
      where: {record_id: k01}
      columns: [prop__segment]
    amount: {count: 1}
    mutation: {kind: typo}
  - kind: duplicate_rows
    name: dup_hold
    target:
      table: membership__courier__capacity__holders
      where: {member__holder__id: o02}
    amount: {count: 1}
"""

DANGLE_CONFIG = """
seed: 5
operations:
  - kind: duplicate_rows
    name: dup_order
    target: {table: records__order, where: {record_id: o02}}
    amount: {count: 1}
  - kind: dangle_reference
    name: dangle_one_copy
    target:
      table: records__order
      where: {record_id: o02}
      columns: [prop__customer]
    amount: {count: 1}
"""

#: Appended to the `init` proposal's tables / `fact_order` columns.
SEGMENT_LOOKUP = {
    "name": "customer_segment",
    "lookup": {"to": "customer", "property": "segment", "path": ["prop__customer"]},
}
COURIER_HOLD_FACT = {
    "name": "fact_courier_hold",
    "role": "fact",
    "source": {"grain": "records", "kind": "courier"},
    "key": ["courier_rid"],
    "columns": [
        {"name": "courier_rid", "from": "record_id"},
        {
            "name": "order_id",
            "fk": {
                "to": "dim_order_ref",
                "via": "membership",
                "property": "capacity__holders",
                "target_key": "record_id",
            },
        },
    ],
}
ORDER_REF_DIM = {
    "name": "dim_order_ref",
    "role": "dim",
    "scd": "type1",
    "source": {"grain": "records", "kind": "order"},
    "key": ["order_rid"],
    "columns": [{"name": "order_rid", "from": "record_id"}],
}

RECORD_ID_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_id]
      columns:
        - {name: customer_id, from: record_id}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
"""


def _run(*args: str) -> None:
    """Run one CLI command; fail the demo on a non-zero exit."""
    code = forge(list(args))
    if code != 0:
        raise SystemExit(f"FAILED: fabulexa-forge {' '.join(args)} exited {code}")


def _export(bundle: Path, config: Path, out: Path) -> None:
    """Export `bundle` under `config` to CSV in `out`."""
    out.mkdir()
    _run("export", str(bundle), str(config), str(out), "--fmt", "csv")


def _corrupt(clean: Path, config_text: str, work: Path, name: str) -> Path:
    """Corrupt `clean` with `config_text`; the corrupted bundle's directory."""
    config = work / f"{name}.yaml"
    config.write_text(config_text)
    out = work / name
    _run("corrupt", str(clean), "--config", str(config), "--out", str(out))
    return out


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _bundle_rows(bundle: Path, table: str) -> int:
    with open_emit(bundle) as emit:
        return int(emit.query(f'SELECT count(*) FROM "{table}"', ())[0][0])


def _dimensional_config(bundle: Path, work: Path) -> Path:
    """The `init` proposal over `bundle`, plus the segment lookup and the
    `via: membership` courier fact."""
    proposal = work / "proposal.yaml"
    _run("init", "--mode", "dimensional", str(bundle), str(proposal))
    config = yaml.safe_load(proposal.read_text())
    tables = config["dimensional"]["tables"]
    fact_order = next(t for t in tables if t["name"] == "fact_order")
    fact_order["columns"].append(SEGMENT_LOOKUP)
    tables.extend([ORDER_REF_DIM, COURIER_HOLD_FACT])
    path = work / "dimensional.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False))
    return path


def _show_dimensional(clean: Path, duplicated: Path, work: Path) -> None:
    """Each records-grain table gains exactly the copies its grain gained."""
    config_path = _dimensional_config(duplicated, work)
    _export(clean, config_path, work / "dimensional_clean")
    _export(duplicated, config_path, work / "dimensional")
    config = yaml.safe_load(config_path.read_text())
    print("\ndimensional (records grains): output rows clean -> duplicated,")
    print("beside the bundle's grain rows clean -> duplicated")
    for table in config["dimensional"]["tables"]:
        source = table["source"]
        if source["grain"] != "records" or table.get("scd") == "type2":
            continue
        name = table["name"]
        grain_table = f"records__{source['kind']}"
        before = len(_csv_rows(work / "dimensional_clean" / f"{name}.csv"))
        after = len(_csv_rows(work / "dimensional" / f"{name}.csv"))
        grain_before = _bundle_rows(clean, grain_table)
        grain_after = _bundle_rows(duplicated, grain_table)
        print(
            f"  {name:<18} {before} -> {after} rows;"
            f" {grain_table} {grain_before} -> {grain_after}"
        )
        assert after - before == grain_after - grain_before, name
    segments = [
        (row["id"], row["customer_segment"])
        for row in _csv_rows(work / "dimensional" / "fact_order.csv")
    ]
    print(f"  fact_order (id, customer_segment): {segments}")
    holds = [
        (row["courier_rid"], row["order_id"])
        for row in _csv_rows(work / "dimensional" / "fact_courier_hold.csv")
    ]
    print(f"  fact_courier_hold (courier, order): {holds}")


def _show_base(bundle: Path, work: Path) -> None:
    """Base at the tape's end: one row per records row of each kind."""
    config = work / "base.yaml"
    config.write_text("mode: base\n")
    out = work / "base"
    _export(bundle, config, out)
    print("\nbase (tape's end): rows per kind beside the bundle's records rows")
    for kind in ("customer", "order"):
        rows = _csv_rows(out / f"{kind}.csv")
        grain = _bundle_rows(bundle, f"records__{kind}")
        print(f"  {kind:<10} {len(rows)} rows, records__{kind} {grain} rows")
        assert len(rows) == grain, kind


def _show_dangle(bundle: Path, work: Path) -> None:
    config = work / "record_id.yaml"
    config.write_text(RECORD_ID_CONFIG)
    out = work / "dangle_dimensional"
    _export(bundle, config, out)
    copies = [r for r in _csv_rows(out / "fact_order.csv") if r["order_id"] == "o02"]
    print("\nduplicate then dangle: o02's copies in fact_order (record_id surface)")
    for row in copies:
        print(f"  order_id={row['order_id']} customer_id={row['customer_id']!r}")
    assert len(copies) == 2
    assert copies[0]["customer_id"] != copies[1]["customer_id"]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        clean = work / "clean"
        clean.mkdir()
        write_spanning(clean, None)

        duplicated = _corrupt(clean, DUPLICATE_CONFIG, work, "duplicated")
        dup_work = work / "dup_out"
        dup_work.mkdir()
        _show_dimensional(clean, duplicated, dup_work)
        _show_base(duplicated, dup_work)

        dangled = _corrupt(clean, DANGLE_CONFIG, work, "dangled")
        _show_dangle(dangled, work)

    print("\nSUCCESS: every output row is one per bundle row of its grain")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
