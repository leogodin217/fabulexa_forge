#!/usr/bin/env python
"""
Demo: the manifest says where each reference points, in every mode.

1. One export per mode over the spanning fixture: each reference column is
   printed with its target tables and columns, the rows it speaks of and
   whether a value may have no row there. The source config splits one record
   type over two tables and renames an identity column; the dimensional one
   declares a dimension with history after the fact that names it.
2. The dimensional config again as a `--from` / `--to` range: the key into the
   dimension with history turns `partial`, the calendar key does not.

Sprint: title-and-references
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/title-and-references/demos/phase_2_references.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

SOURCE_CONFIG = """
title: "Parcel shop: application database"
mode: source
source:
  tables:
    - {name: retail_customers, kind: customer, where: {prop__segment: retail}}
    - {name: business_customers, kind: customer, where: {prop__segment: business}}
    - {name: couriers, kind: courier, rename: {record_id: courier_no}}
    - {name: orders, kind: order}
    - {name: decisions, kind: engine__decision}
    - name: courier_orders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: change_log
    sources:
      - {kind: customer, item_type: retail_customer, where: {prop__segment: retail}}
      - {kind: order}
"""

BASE_CONFIG = """
title: "Parcel shop: every record"
mode: base
"""

DIMENSIONAL_CONFIG = """
title: "Parcel shop: data warehouse"
mode: dimensional
date_dimension: {from: "2024-01-01", to: "2024-12-31"}
dimensional:
  tables:
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
        - name: created_key
          date_ref: {source: created_sim_time}
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
"""

CONFIGS = {
    "source": SOURCE_CONFIG,
    "base": BASE_CONFIG,
    "dimensional": DIMENSIONAL_CONFIG,
}

References = dict[str, list[dict[str, Any]]]


def export(emit: Path, work: Path, mode: str, window: list[str]) -> References:
    """Export `mode`'s config as CSV; its manifest's `table.column` ->
    references, the columns with none left out."""
    config = work / f"{mode}.yaml"
    config.write_text(CONFIGS[mode], encoding="utf-8")
    out = work / f"{mode}-{'range' if window else 'full'}"
    if not window:
        out.mkdir()
    stderr = io.StringIO()
    argv = ["export", str(emit), str(config), str(out), "--fmt", "csv", *window]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        code = forge(argv)
    assert code == 0, stderr.getvalue()
    manifest = json.loads((out / f"{mode}-manifest.json").read_text(encoding="utf-8"))
    return {
        f"{table['name']}.{column['name']}": column["references"]
        for table in manifest["tables"]
        for column in table["columns"]
        if column["references"] is not None
    }


def show(references: References) -> None:
    """Print each reference column with the places it may point."""
    for column, entries in references.items():
        print(f"  {column}")
        for entry in entries:
            when = entry["when"]
            condition = (
                "" if when is None else f" when {when['column']}={when['value']}"
            )
            partial = " (partial)" if entry["partial"] else ""
            print(f"    -> {entry['table']}.{entry['column']}{condition}{partial}")


def check_source(references: References) -> None:
    """The split type, the rename and the change log's narrowing."""
    split = references["orders.customer"]
    assert [entry["table"] for entry in split] == [
        "retail_customers",
        "business_customers",
    ]
    assert all(entry["partial"] for entry in split)
    assert references["orders.courier"][0]["column"] == "courier_no"
    logged = {
        entry["when"]["value"]: entry for entry in references["change_log.item_id"]
    }
    assert logged["retail_customer"]["table"] == "retail_customers"
    assert not logged["retail_customer"]["partial"]


def main() -> int:
    """Run the three exports and the range on one spanning emit."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        full = {}
        for mode in CONFIGS:
            print(f"1. {mode}, a full export")
            full[mode] = export(emit, work, mode, [])
            show(full[mode])
        check_source(full["source"])

        print("2. dimensional, a range")
        window = ["--from", "2024-01-01", "--to", "2024-01-02"]
        ranged = export(emit, work, "dimensional", window)
        show(ranged)
        marked = [column for column in ranged if ranged[column][0]["partial"]]
        print(f"  partial in the range only: {marked}")
        assert marked == ["fact_order.customer_key"]
        assert not full["dimensional"]["fact_order.customer_key"][0]["partial"]
        assert (
            ranged["fact_order.created_key"]
            == (full["dimensional"]["fact_order.created_key"])
        )
    print("SUCCESS: every reference column names the table and column it points at")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
