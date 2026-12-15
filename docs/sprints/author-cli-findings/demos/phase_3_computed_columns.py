#!/usr/bin/env python
"""
Demo: the README and manifest describe every column the plan computes.

Exports the spanning fixture emit through the `fabulexa-forge` command line,
with a config holding an `fk`, an `ordinal`, both `elapsed` renderings, both
`scd_window` bounds, one column the author describes, and a membership fact:

1. The README's section of each table, as written.
2. Every computed column is described, in the manifest as in the README; the
   author's own description wins, and its unit stays.
3. The template's paragraph on facts over holds, waits and memberships.

Exits non-zero on any step that does not hold.

Sprint: author-cli-findings
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/author-cli-findings/demos/phase_3_computed_columns.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.spanning import write_spanning  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"

SAMPLE_CONFIG = """
mode: dimensional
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
    - name: dim_order
      role: dim
      scd: type1
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
    - name: fact_order_state
      role: fact
      source: {grain: history_point, kind: order, property: state__fulfilment}
      key: [order_id, changed_at]
      columns:
        - {name: order_id, fk: {to: dim_order, via: reference}}
        - {name: changed_at, derived: {timestamp: {source: sim_time}}}
        - {name: state, from: value}
        - name: step
          derived: {ordinal: {partition_by: order_id, order_by: changed_at}}
        - name: since_placed
          description: Seconds since the order was placed.
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {property: state__fulfilment, value: placed}
              start_source: sim_time
              end_source: sim_time
              unit: seconds
        - name: since_placed_interval
          derived:
            elapsed:
              correlate_on: record_id
              other_where: {property: state__fulfilment, value: placed}
              start_source: sim_time
              end_source: sim_time
              as: interval
    - name: fact_holding
      role: fact
      source: {grain: membership, kind: courier, property: capacity__holders}
      key: [courier_id, join_index]
      columns:
        - {name: courier_id, from: record_id}
        - {name: join_index, from: join_index}
        - {name: joined_at, derived: {timestamp: {source: joined_sim_time}}}
        - {name: left_at, derived: {timestamp: {source: left_sim_time}}}
        - {name: order_id, fk: {to: dim_order, via: membership}}
"""

ELAPSED = "Elapsed time from the correlated event to this one."
ORDER_FK = (
    "Which `dim_order` this row belongs to; NULL when there is none in that table."
)

EXPECTED = {
    ("dim_customer", "valid_from"): ("When this version took effect.", None),
    ("dim_customer", "valid_to"): (
        "When this version stopped being current; NULL while it is.",
        None,
    ),
    ("fact_order_state", "order_id"): (ORDER_FK, None),
    ("fact_order_state", "step"): (
        "Position of the row within its `order_id`, from 1, in `changed_at` order.",
        None,
    ),
    ("fact_order_state", "since_placed"): (
        "Seconds since the order was placed.",
        "seconds",
    ),
    ("fact_order_state", "since_placed_interval"): (ELAPSED, None),
    ("fact_holding", "order_id"): (ORDER_FK, None),
}
"""(table, column) -> the description and unit both companions state."""


def check(label: str, holds: bool) -> None:
    """Print one step's result; exit 1 when it does not hold."""
    print(f"  {'ok  ' if holds else 'FAIL'} {label}")
    if not holds:
        raise SystemExit(1)


def export(work: Path) -> Path:
    """Export the sample config over the fixture emit; return the output."""
    emit, config, out = work / "emit", work / "dimensional.yaml", work / "out"
    emit.mkdir()
    write_spanning(emit, None)
    config.write_text(SAMPLE_CONFIG, encoding="utf-8")
    subprocess.run(
        [FORGE, "export", emit, config, out, "--fmt", "csv"],
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=300,
    )
    return out


def readme_sections(readme: str) -> dict[str, str]:
    """The README's section of each output table, by table name."""
    sections = readme.split("\n### ")[1:]
    return {
        section.partition("\n")[0]: section.partition("\n## ")[0]
        for section in sections
    }


def main() -> int:
    """Run the demo."""
    with tempfile.TemporaryDirectory() as tmp:
        out = export(Path(tmp))
        readme = (out / "dimensional-readme.md").read_text(encoding="utf-8")
        manifest = json.loads(
            (out / "dimensional-manifest.json").read_text(encoding="utf-8")
        )

    print("1. The README's section of each table")
    sections = readme_sections(readme)
    for section in sections.values():
        print("\n".join(f"     {line}" for line in section.splitlines()) + "\n")

    print("2. Every computed column is described, the same in both files")
    stated = {
        (table["name"], column["name"]): (column["description"], column["unit"])
        for table in manifest["tables"]
        for column in table["columns"]
    }
    for (table, column), (description, unit) in EXPECTED.items():
        text = description if unit is None else f"{description} [{unit}]"
        line = next(
            line
            for line in sections[table].splitlines()
            if line.startswith(f"- `{column}` (")
        )
        check(
            f"{table}.{column}",
            stated[(table, column)] == (description, unit) and line.endswith(text),
        )

    print("3. The paragraph on facts over memberships")
    paragraph = next(
        (part for part in readme.split("\n\n") if part.startswith("**Facts over")), ""
    )
    print("\n".join(f"     {line}" for line in paragraph.splitlines()))
    check("the README says how to read an ended interval", "ended ones" in paragraph)

    print("SUCCESS: both companions describe every computed column")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
