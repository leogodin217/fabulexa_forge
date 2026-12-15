#!/usr/bin/env python
"""
Demo: every structural, computed and calendar column is described in a
reader's words, and the README and the manifest say the same.

One export per mode over the spanning fixture. Each described column is printed
with its text, read from the manifest and checked against the README's line.
The source config writes a change log; the base one is the bare export, whose
number columns had no description before; the dimensional one holds a version
range, an interval, a journey, an elapsed time and the calendar with its keys.

Sprint: consumer-readme
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/consumer-readme/demos/phase_1_words.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.computed_columns import (  # noqa: E402
    ColumnKey,
    manifest_column_docs,
    readme_column_docs,
    readme_text,
)
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

SOURCE_CONFIG = """
title: "Parcel shop: application database"
mode: source
source:
  tables:
    - {name: customers, kind: customer}
    - {name: orders, kind: order, rename: {record_id: order_no}}
    - {name: decisions, kind: engine__decision}
    - name: courier_orders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: change_log
    sources:
      - {kind: customer}
      - {kind: order}
"""

BASE_CONFIG = """
title: "Parcel shop: every record"
mode: base
base:
  rename:
    - {table: records__order, name: orders, columns: {ref_index__customer: customer_no}}
"""

DIMENSIONAL_CONFIG = """
title: "Parcel shop: data warehouse"
mode: dimensional
date_dimension: {from: "2024-01-01", to: "2024-01-31"}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
        - {name: valid_from_key, date_ref: {scd_window: valid_from}}
        - {name: valid_to_key, date_ref: {scd_window: valid_to}}
    - name: fact_order_state
      role: fact
      source: {grain: history_interval, kind: order, property: state__fulfilment}
      key: [order_id, entered]
      columns:
        - {name: run_of_data, from: fork_path}
        - {name: order_id, from: record_id}
        - {name: entered, from: sim_time}
        - {name: entered_key, date_ref: {source: sim_time}}
        - {name: left, from: lead_sim_time}
        - {name: state, from: value}
        - name: since_placed
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {property: state__fulfilment, value: placed}
              start_source: sim_time
              end_source: sim_time
              unit: seconds
    - name: fact_journey
      role: fact
      source: {grain: journey, kind: order, lifecycles: [fulfilment]}
      key: [order_id, lifecycle, run, entered]
      columns:
        - {name: order_id, from: record_id}
        - {name: lifecycle, from: lifecycle}
        - {name: run, from: run}
        - {name: state, from: state}
        - {name: entered, from: sim_time}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
        - {name: created_key, date_ref: {source: created_sim_time}}
"""

CONFIGS = {
    "source": SOURCE_CONFIG,
    "base": BASE_CONFIG,
    "dimensional": DIMENSIONAL_CONFIG,
}

EXPECTED: dict[str, dict[ColumnKey, str]] = {
    "source": {
        ("orders", "order_no"): (
            "Identifies the record. It carries no other meaning, and its order"
            " says nothing."
        ),
        ("courier_orders", "left_at"): (
            "When the link ended; NULL while it still holds."
        ),
        ("change_log", "id"): "Numbers the changes from 1, in the order they happened.",
    },
    "base": {
        ("orders", "order_key"): "Numbers the records from 0, in the order they began.",
        ("orders", "customer_no"): (
            "The number of the record it points to; NULL when there is none."
        ),
    },
    "dimensional": {
        ("dim_customer", "valid_to_key"): (
            "The day this version ended, as `yyyymmdd`; NULL on the latest."
        ),
        ("fact_order_state", "entered_key"): "The day of `entered`, as `yyyymmdd`.",
        ("fact_order_state", "left"): (
            "When the value stopped holding: the moment of the next change; NULL"
            " while it still holds."
        ),
        ("fact_order_state", "since_placed"): (
            "Time from the matching event to this one."
        ),
        ("fact_journey", "run"): (
            "Which time through the process: 1 for the first, one more each time"
            " it starts again."
        ),
        ("fact_order", "created_key"): "A day, as `yyyymmdd`.",
    },
}
"""One text of each family the config reaches."""


def export(emit: Path, work: Path, mode: str) -> Path:
    """Export `mode`'s config as CSV; the output directory."""
    config = work / f"{mode}.yaml"
    config.write_text(CONFIGS[mode], encoding="utf-8")
    out = work / mode
    out.mkdir()
    stderr = io.StringIO()
    argv = ["export", str(emit), str(config), str(out), "--fmt", "csv"]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        code = forge(argv)
    assert code == 0, stderr.getvalue()
    return out


def show(out: Path, mode: str) -> None:
    """Print each described column, having checked README and manifest agree."""
    manifest_path = out / f"{mode}-manifest.json"
    docs = manifest_column_docs(manifest_path)
    assert readme_column_docs(out / f"{mode}-readme.md") == {
        key: readme_text(*doc) for key, doc in docs.items()
    }
    for key, text in EXPECTED[mode].items():
        assert docs[key][0] == text, (key, docs[key])
    for table in json.loads(manifest_path.read_text(encoding="utf-8"))["tables"]:
        name = table["name"]
        print(
            f"  {name}" + (f": {table['description']}" if table["description"] else "")
        )
        for column in table["columns"]:
            description, _unit = docs[name, column["name"]]
            if description is not None:
                print(f"    {column['name']}: {description}")


def main() -> int:
    """Run the three exports on one spanning emit."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        for mode in CONFIGS:
            print(f"\n{mode}")
            show(export(emit, work, mode), mode)
    print("\nSUCCESS: every column reads the same in the README and the manifest")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
