#!/usr/bin/env python
"""
Demo: the reference graph of (column, kind) hops, over the spanning fixture.
Exports dim_customer, dim_order and fact_decision (over engine__decision) to
DuckDB: customer_key follows `path: [prop__subject]` (a bare any-kind entry,
last, taking the destination's kind) and order_key follows
`[{column: prop__subject, kind: order}]`, so x01 resolves k01 / NULL and x02
resolves NULL / o03. Without a hint the customer FK is refused, naming both
candidate paths. fact_parcel's FK to dim_order follows the `made_by` parent
link (`prop__shipment`), and a lookup of the constant `customer` across it
resolves the parent order's customer.
Sprint: dimensional-reference-edges
Phase: 2

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from _support.notices import discard_notice_sink  # noqa: E402

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.errors import ExportError  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

SAMPLE_CONFIG = """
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
    - name: dim_order
      role: dim
      scd: type1
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
    - name: fact_decision
      role: fact
      source: {grain: records, kind: engine__decision}
      key: [decision_id]
      columns:
        - {name: decision_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__subject]}
        - name: order_key
          fk:
            to: dim_order
            via: reference
            path: [{column: prop__subject, kind: order}]
    - name: fact_parcel
      role: fact
      source: {grain: records, kind: parcel}
      key: [parcel_id]
      columns:
        - {name: parcel_id, from: record_id}
        - name: order_key
          fk: {to: dim_order, via: reference}
        - name: order_customer
          lookup: {property: customer, to: order}
"""

#: The same customer FK with no hint: two paths reach `customer`.
UNHINTED_CUSTOMER_FK = {"to": "dim_customer", "via": "reference"}


def _config(unhinted: bool) -> ExportConfig:
    """The sample config; `unhinted` drops the customer FK's path."""
    raw = yaml.safe_load(SAMPLE_CONFIG)
    if unhinted:
        raw["dimensional"]["tables"][2]["columns"][1]["fk"] = UNHINTED_CUSTOMER_FK
    return ExportConfig.model_validate(raw)


def _export(emit_dir: Path, out_path: Path, config: ExportConfig) -> None:
    """Export `config` over the emit to a DuckDB file."""
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            config,
            out_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)
        out_path = Path(tmp) / "out.duckdb"
        _export(emit_dir, out_path, _config(unhinted=False))
        with duckdb.connect(str(out_path), read_only=True) as conn:
            decisions = conn.execute(
                "SELECT decision_id, customer_key, order_key"
                " FROM fact_decision ORDER BY decision_id"
            ).fetchall()
            parcels = conn.execute(
                "SELECT parcel_id, order_key, order_customer"
                " FROM fact_parcel ORDER BY parcel_id"
            ).fetchall()

        print("fact_decision (decision_id, customer_key, order_key):")
        for row in decisions:
            print("   ", row)
        print("fact_parcel (parcel_id, order_key, order_customer):")
        for row in parcels:
            print("   ", row)

        try:
            _export(emit_dir, Path(tmp) / "refused.duckdb", _config(unhinted=True))
        except ExportError as exc:
            refusal = str(exc)
        else:
            print("FAILURE: the unhinted customer FK was not refused")
            return 1
        print(f"no-hint refusal: {refusal}")

    expected_decisions = [("x01", "k01", None), ("x02", None, "o03")]
    if decisions != expected_decisions:
        print(f"FAILURE: fact_decision {decisions} != {expected_decisions}")
        return 1
    if parcels[0][:3] != ("p01", "o01", "k01"):
        print(f"FAILURE: fact_parcel p01 row is {parcels[0]}")
        return 1
    candidates = ("prop__subject→customer", "prop__subject→order, prop__customer")
    if not all(candidate in refusal for candidate in candidates):
        print("FAILURE: the refusal does not name both candidate paths")
        return 1
    print("\nSUCCESS: references resolve over (column, kind) hops")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
