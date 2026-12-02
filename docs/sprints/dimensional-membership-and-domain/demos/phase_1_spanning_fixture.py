#!/usr/bin/env python
"""
Demo: the spanning dimensional fixture is conformant, its booking variant fails
exactly C12, and a small dimensional export over it projects the contract-added
columns (origin relabelled by value_map, an order journey over
state__fulfilment, a history-point table over the tracked any-kind head).
Sprint: dimensional-membership-and-domain
Phase: 1

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from _support.sidecar_builder import Defect  # noqa: E402

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.cli import main as cli_main  # noqa: E402
from fabulexa_forge.reader import open_emit, validate  # noqa: E402

SAMPLE_CONFIG = """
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
        - name: origin
          from: origin
        - name: origin_label
          derived:
            value_map:
              from: origin
              map:
                listed: "Founding customer"
                "arrives:signup": "Web signup"
    - name: fact_order_journey
      role: fact
      source:
        grain: history_interval
        kind: order
        property: state__fulfilment
      key: [order_id, entered]
      columns:
        - name: order_id
          from: record_id
        - name: state
          from: value
        - name: entered
          from: sim_time
        - name: exited
          from: lead_sim_time
    - name: fact_queue_head
      role: fact
      source:
        grain: history_point
        kind: engine__queue
        property: head
      key: [queue_id, changed_at]
      columns:
        - name: queue_id
          from: record_id
        - name: changed_at
          from: sim_time
        - name: head
          from: value
"""

_BOOKING_TABLE = "membership__depot__booking__free_list"


def _change_booking_engine_written(sidecar: dict[str, object]) -> dict[str, object]:
    """Change the depot free-list entry's `engine_written` to `capacity`."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    for table in tables:
        if table["name"] == _BOOKING_TABLE:
            table["engine_written"] = "capacity"
    return sidecar


def _failed_checks(emit_dir: Path) -> list[str]:
    """Validate the emit and print every check; return the failing check ids."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    for result in report.results:
        print(f"  {result.check}: {'pass' if result.passed else 'FAIL'}")
    return [r.check for r in report.results if not r.passed]


def _print_table(conn: duckdb.DuckDBPyConnection, table: str, order: str) -> None:
    """Print every row of one exported table."""
    print(f"\n{table}:")
    for row in conn.execute(f'SELECT * FROM "{table}" ORDER BY {order}').fetchall():
        print(f"  {row}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        positive = root / "spanning"
        positive.mkdir()
        write_dimensional_spanning(positive, None)
        print("Positive fixture:")
        failed = _failed_checks(positive)
        if failed:
            print(f"FAIL: positive fixture fails {failed}")
            return 1

        variant = root / "booking_variant"
        variant.mkdir()
        write_dimensional_spanning(
            variant,
            Defect(
                name="c12_booking_engine_written_changed",
                sidecar=_change_booking_engine_written,
            ),
        )
        print("\nBooking variant (free list engine_written changed to capacity):")
        failed = _failed_checks(variant)
        if failed != ["C12"]:
            print(f"FAIL: booking variant fails {failed}, expected exactly C12")
            return 1

        config = root / "config.yaml"
        config.write_text(SAMPLE_CONFIG, encoding="utf-8")
        out = root / "export.duckdb"
        code = cli_main(
            ["export", str(positive), str(config), str(out), "--fmt", "duckdb"]
        )
        if code != 0:
            print(f"FAIL: export exited {code}")
            return 1
        with duckdb.connect(str(out), read_only=True) as conn:
            _print_table(conn, "dim_customer", "customer_id")
            _print_table(conn, "fact_order_journey", "order_id, entered")
            _print_table(conn, "fact_queue_head", "queue_id, changed_at")

    print(
        "\nSUCCESS: fixture passes all nineteen checks, the booking variant fails"
        " exactly C12, and the export projects origin, the journey and the head"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
