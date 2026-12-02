#!/usr/bin/env python
"""
Demo: FK closure over the destination population, over the spanning fixture.
Exports dim_staff_courier (`origin: listed`), dim_agency_courier
(`origin: "arrives:agency"`), dim_gold_customer (`prop__state__loyalty: gold`)
and fact_order with an FK into each to DuckDB: o01/o02 resolve r01's staff key
and agency NULL, o03 resolves staff NULL and r02's agency key, and o02's
gold-customer key is NULL (k02 is not gold). Then the same config, with the
any-kind fact_decision FK, runs as a two-window windowed export, and the
engine kind's truncated relation at each window's horizon carries
`ref_kind__subject`.
Sprint: dimensional-reference-edges
Phase: 3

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
from fabulexa_forge.derivations.guard import require_single_branch  # noqa: E402
from fabulexa_forge.derivations.truncated_tape import open_truncated_tape  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.incremental.driver import export_window  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402

SAMPLE_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_staff_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: listed}}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
    - name: dim_agency_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: "arrives:agency"}}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
    - name: dim_gold_customer
      role: dim
      scd: type1
      source:
        grain: records
        kind: customer
        filter: {prop__state__loyalty: gold}
      key: [customer_id]
      columns:
        - {name: customer_id, from: record_id}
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
        - name: staff_courier_key
          fk: {to: dim_staff_courier, via: reference}
        - name: agency_courier_key
          fk: {to: dim_agency_courier, via: reference}
        - name: gold_customer_key
          fk: {to: dim_gold_customer, via: reference, path: [prop__customer]}
    - name: fact_decision
      role: fact
      source: {grain: records, kind: engine__decision}
      key: [decision_id]
      columns:
        - {name: decision_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__subject]}
"""

#: The two windows of the windowed export, in sim time (no anchor).
WINDOWS: tuple[tuple[int, int], ...] = ((0, 50), (50, 100))
ENGINE_TABLE = "records__engine__decision"


def _config() -> ExportConfig:
    """The sample config, parsed."""
    return ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))


def _full_export(emit_dir: Path, out_path: Path) -> list[tuple[object, ...]]:
    """Export the config to DuckDB; return fact_order's FK rows."""
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            _config(),
            out_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    with duckdb.connect(str(out_path), read_only=True) as conn:
        return conn.execute(
            "SELECT order_id, staff_courier_key, agency_courier_key,"
            " gold_customer_key FROM fact_order ORDER BY order_id"
        ).fetchall()


def _windowed_export(emit_dir: Path, out_dir: Path) -> bool:
    """Run the two windows; True iff each horizon carries ref_kind__subject."""
    carried = True
    with open_emit(emit_dir) as emit:
        fork_path = require_single_branch(emit.sidecar)
        for start, end in WINDOWS:
            window = Window(
                index=None, start_ns=start, end_ns=end, label=f"w{start}_{end}"
            )
            export_window(
                emit,
                _config(),
                out_dir / f"{window.label}.duckdb",
                "duckdb",
                None,
                window,
                None,
                discard_notice_sink,
                None,
                supplements=(),
            )
            tape = open_truncated_tape(emit.sidecar, fork_path, end)
            columns = [c.name for c in tape.sidecar.columns(ENGINE_TABLE)]
            has_kind = "ref_kind__subject" in columns
            carried = carried and has_kind
            print(
                f"window [{start}, {end}) completed;"
                f" {ENGINE_TABLE} at T={end} carries ref_kind__subject: {has_kind}"
            )
    return carried


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)
        orders = _full_export(emit_dir, Path(tmp) / "out.duckdb")
        print("fact_order (order_id, staff_courier, agency_courier, gold_customer):")
        for row in orders:
            print("   ", row)
        carried = _windowed_export(emit_dir, Path(tmp))

    expected = [
        ("o01", "r01", None, "k01"),
        ("o02", "r01", None, None),
        ("o03", None, "r02", "k01"),
    ]
    if orders != expected:
        print(f"FAILURE: fact_order {orders} != {expected}")
        return 1
    if not carried:
        print("FAILURE: a horizon's engine relation lacks ref_kind__subject")
        return 1
    print("\nSUCCESS: every FK closes over its destination's population")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
