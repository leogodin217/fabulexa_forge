#!/usr/bin/env python
"""
Demo: membership identity and the one locator, on the spanning fixture.
A membership grain over `courier.capacity__holders` keyed
`[courier_id, join_index]` exports the two same-instant holders in
`join_index` order; a membership FK whose destination kind is not a declared
member kind is refused from the sidecar alone; a membership FK with no
`property` on a lifecycle-bearing type is refused, listing its collections.
Sprint: dimensional-membership-and-domain
Phase: 2

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from _support.notices import discard_notice_sink  # noqa: E402

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.cli import main as cli_main  # noqa: E402
from fabulexa_forge.config import load_export_config  # noqa: E402
from fabulexa_forge.errors import ExportError  # noqa: E402
from fabulexa_forge.exporters.dimensional.validation import (  # noqa: E402
    validate_table,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

HOLDERS_CONFIG = """
mode: dimensional

dimensional:
  tables:
    - name: fact_courier_holder
      role: fact
      source:
        grain: membership
        kind: courier
        property: capacity__holders
      key: [courier_id, join_index]
      columns:
        - name: courier_id
          from: record_id
        - name: join_index
          from: join_index
        - name: joined_at
          from: joined_sim_time
        - name: order_id
          from: member__holder__id
        - name: claim
          from: elem__claim
"""

REFUSED_CONFIG = """
mode: dimensional

dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source:
        grain: records
        kind: customer
      key: [customer_id]
      columns:
        - name: customer_id
          from: record_id
    - name: dim_courier
      role: dim
      scd: type1
      source:
        grain: records
        kind: courier
      key: [courier_id]
      columns:
        - name: courier_id
          from: record_id
    - name: fact_courier_customer
      role: fact
      source:
        grain: records
        kind: courier
      key: [courier_id]
      columns:
        - name: courier_id
          from: record_id
        - name: customer_id
          fk:
            to: dim_customer
            via: membership
            property: capacity__holders
    - name: fact_customer_courier
      role: fact
      source:
        grain: records
        kind: customer
      key: [customer_id]
      columns:
        - name: customer_id
          from: record_id
        - name: courier_id
          fk:
            to: dim_courier
            via: membership
"""


def _export_holders(emit_dir: Path, root: Path) -> list[tuple[object, ...]]:
    """Export the holders membership grain to DuckDB; return its rows in order."""
    config = root / "holders.yaml"
    config.write_text(HOLDERS_CONFIG, encoding="utf-8")
    out = root / "holders.duckdb"
    code = cli_main(["export", str(emit_dir), str(config), str(out), "--fmt", "duckdb"])
    if code != 0:
        raise SystemExit(f"FAIL: export exited {code}")
    with duckdb.connect(str(out), read_only=True) as conn:
        return conn.execute('SELECT * FROM "fact_courier_holder"').fetchall()


def _refusal(emit_dir: Path, root: Path, table_name: str) -> str:
    """Compile one table against the sidecar alone; return its refusal message."""
    config_path = root / "refused.yaml"
    config_path.write_text(REFUSED_CONFIG, encoding="utf-8")
    dimensional = load_export_config(config_path).dimensional
    assert dimensional is not None
    table_decl = next(t for t in dimensional.tables if t.name == table_name)
    with open_emit(emit_dir) as emit:
        try:
            validate_table(table_decl, dimensional, emit.sidecar, discard_notice_sink)
        except ExportError as exc:
            return str(exc)
    raise SystemExit(f"FAIL: '{table_name}' compiled; expected a refusal")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "spanning"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)

        rows = _export_holders(emit_dir, root)
        print("fact_courier_holder (courier_id, join_index, joined_at, order, claim):")
        for row in rows:
            print(f"  {row}")
        if [row[3] for row in rows if row[0] == "r01"] != ["o02", "o01"]:
            print("FAIL: r01's holders are not in join_index order (o02, o01)")
            return 1

        undeclared = _refusal(emit_dir, root, "fact_courier_customer")
        print(f"\nUndeclared member kind:\n  {undeclared}")
        if "not a declared member kind" not in undeclared:
            print("FAIL: unexpected refusal message")
            return 1

        ambiguous = _refusal(emit_dir, root, "fact_customer_courier")
        print(f"\nNo property on a lifecycle-bearing type:\n  {ambiguous}")
        if "roles__bound" not in ambiguous or "roles__output" not in ambiguous:
            print("FAIL: refusal does not list roles__bound and roles__output")
            return 1

    print(
        "\nSUCCESS: holders export in join_index order; an undeclared member kind"
        " and an unnamed collection are refused at compile from the sidecar alone"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
