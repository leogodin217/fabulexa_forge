#!/usr/bin/env python
"""
Demo: an export's README says what the data is, which dates it covers, what
each table is and what joins to what, from what this export holds.

Prints two whole READMEs over the spanning fixture: a source export's, with a
junction, a table that selects rows and a change log; and that of a dimensional
CSV drip after its second window, with a version range, an interval, the
calendar and a side table. Each is checked for the lines only its own export
can have, and for the lines it must not have.

Sprint: consumer-readme
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/consumer-readme/demos/phase_2_readme.py
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.exporters.supplements import load_supplements  # noqa: E402
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SOURCE_CONFIG = """
title: "Parcel shop: application database"
mode: source
source:
  declare_keys: true
  tables:
    - {name: customers, kind: customer}
    - {name: couriers, kind: courier}
    - {name: orders, kind: order, rename: {record_id: order_no}}
    - name: delivered_orders
      kind: order
      state: {fulfilment: delivered}
    - {name: decisions, kind: engine__decision}
    - name: courier_orders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: change_log
    sources:
      - {kind: customer}
      - {kind: order}
"""

DIMENSIONAL_CONFIG = """
title: "Parcel shop: data warehouse"
mode: dimensional
incremental: {sim_period_ns: 40}
date_dimension: {from: "2024-01-01", to: "2024-01-31"}
supplements:
  - name: segment_names
    description: "The name each customer segment goes by."
    columns: {segment: VARCHAR, title: VARCHAR}
    rows:
      - {segment: retail, title: Shoppers}
      - {segment: business, title: Firms}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type2
      source: {grain: records, kind: customer}
      key: [customer_id, valid_from]
      columns:
        - {name: customer_id, from: record_id}
        - {name: segment, from: prop__segment}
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
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
    - name: fact_order_state
      role: fact
      source: {grain: history_interval, kind: order, property: state__fulfilment}
      key: [order_id, entered]
      columns:
        - {name: order_id, fk: {to: dim_order, via: reference}}
        - {name: entered, from: sim_time}
        - {name: left, from: lead_sim_time}
        - {name: state, from: value}
"""

SOURCE_LINES = (
    "| [`courier_orders`](#courier_orders) | Link over time | 2 |",
    "One row per link, from `joined_at` until `left_at` (NULL while it holds).",
    "This table leaves some records out: it keeps only those that meet a condition.",
)
"""Lines only an export with a junction and a selecting table has."""

DRIP_LINES = (
    "| [`dim_customer`](#dim_customer) | Dimension with history |",
    "One row per version, from `valid_from` until `valid_to` (NULL on the latest).",
    "Each folder holds this table whole: use the newest one.",
    "Each folder holds the rows new or changed in its period: for each `customer_id`"
    " and `valid_from`, keep the rows from the newest folder that has it.",
)
"""Lines only a `--next` CSV export with these tables has."""


def export_source(emit: Path, work: Path) -> str:
    """Export the source config as DuckDB, its keys declared; its README."""
    config = work / "source.yaml"
    config.write_text(SOURCE_CONFIG, encoding="utf-8")
    out = work / "shop.duckdb"
    stderr = io.StringIO()
    argv = ["export", str(emit), str(config), str(out), "--fmt", "duckdb"]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        code = forge(argv)
    assert code == 0, stderr.getvalue()
    return (work / "shop-source-readme.md").read_text(encoding="utf-8")


def drip_dimensional(emit_dir: Path, work: Path) -> str:
    """Deliver two windows of the dimensional config as CSV, with no anchor;
    the README the second one leaves."""
    path = work / "dimensional.yaml"
    path.write_text(DIMENSIONAL_CONFIG, encoding="utf-8")
    config = load_export_config(path)
    supplements = load_supplements(config, work)
    out = work / "dimensional"
    with open_emit(emit_dir) as emit:
        for _window in range(2):
            outcome = export_incremental_next(
                emit,
                config,
                out,
                "csv",
                None,
                discard_notice_sink,
                None,
                supplements=supplements,
            )
            assert outcome.status == "emitted"
    return (out / "dimensional-readme.md").read_text(encoding="utf-8")


def show(name: str, readme: str, expected: tuple[str, ...], absent: str) -> None:
    """Print one README, having checked what it says and does not say."""
    lines = readme.splitlines()
    for line in expected:
        assert line in lines, line
    assert absent not in readme
    print(f"\n===== {name} =====\n\n{readme}")


def main() -> int:
    """Render both READMEs from one spanning emit."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        show("source", export_source(emit, work), SOURCE_LINES, "folder")
        show(
            "dimensional, after two windows",
            drip_dimensional(emit, work),
            DRIP_LINES,
            "Rows |",
        )
    print("SUCCESS: each README describes its own export")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
