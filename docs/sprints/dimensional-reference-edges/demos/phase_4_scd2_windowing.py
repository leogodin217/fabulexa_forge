#!/usr/bin/env python
"""
Demo: SCD-2 and windowing over identity siblings, over the spanning fixture.
A type-2 dim_queue over engine__queue projecting the tracked any-kind
`prop__head` carries q02's head per version as its id (NULL at its mint
version, then `o03`, then `k02`);
adding `{name: head_kind, from: ref_kind__head}` is refused
(Scd2TrackedSiblingRefused) with its remedy. The delivery classifier reads a
fact keyed on `ref_kind__subject` (constant sibling) as `append`, a fact with an
FK into `dim_gold_customer` (filtered on the tracked loyalty state) as `upsert`,
and one with an FK into `dim_staff_courier` (filtered on the set-once `origin`)
as `append`; KeyColumnsStable refuses a key on the FK into `dim_gold_customer`.
Sprint: dimensional-reference-edges
Phase: 4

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
from fabulexa_forge.exporters.dimensional.windowing import (  # noqa: E402
    check_key_columns_stable,
    window_delivery_class,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

SCD2_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_queue
      role: dim
      scd: type2
      source: {grain: records, kind: engine__queue}
      key: [queue_id, valid_from]
      columns:
        - {name: queue_id, from: record_id}
        - {name: head, from: prop__head}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

#: The head_kind column whose read of a tracked sibling a type-2 dim refuses.
HEAD_KIND_COLUMN = {"name": "head_kind", "from": "ref_kind__head"}

WINDOWING_CONFIG = """
mode: dimensional
dimensional:
  tables:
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
    - name: dim_staff_courier
      role: dim
      scd: type1
      source: {grain: records, kind: courier, filter: {origin: listed}}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
    - name: fact_decision
      role: fact
      source: {grain: records, kind: engine__decision}
      key: [subject_kind, decision_id]
      columns:
        - {name: decision_id, from: record_id}
        - {name: subject_kind, from: ref_kind__subject}
    - name: fact_order_gold
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: gold_customer_key
          fk: {to: dim_gold_customer, via: reference, path: [prop__customer]}
    - name: fact_order_staff
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: staff_courier_key
          fk: {to: dim_staff_courier, via: reference}
"""

EXPECTED_CLASSES = {
    "fact_decision": "append",
    "fact_order_gold": "upsert",
    "fact_order_staff": "append",
}


def _export(emit_dir: Path, raw: dict[str, object], out_path: Path) -> None:
    """Export a parsed config dict to DuckDB."""
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            ExportConfig.model_validate(raw),
            out_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )


def _q02_versions(emit_dir: Path, out_path: Path) -> list[tuple[object, ...]]:
    """Export dim_queue; return q02's (head, valid_from) versions."""
    _export(emit_dir, yaml.safe_load(SCD2_CONFIG), out_path)
    with duckdb.connect(str(out_path), read_only=True) as conn:
        return conn.execute(
            "SELECT head, valid_from FROM dim_queue WHERE queue_id = 'q02'"
            " ORDER BY valid_from"
        ).fetchall()


def _head_kind_refusal(emit_dir: Path, out_path: Path) -> str | None:
    """Export dim_queue with head_kind added; return the refusal, if any."""
    raw = yaml.safe_load(SCD2_CONFIG)
    raw["dimensional"]["tables"][0]["columns"].append(HEAD_KIND_COLUMN)
    try:
        _export(emit_dir, raw, out_path)
    except ExportError as exc:
        return str(exc)
    return None


def _windowing_readings(emit_dir: Path) -> tuple[dict[str, str], str | None]:
    """The delivery class per fact, and KeyColumnsStable's gold-FK refusal."""
    config = ExportConfig.model_validate(yaml.safe_load(WINDOWING_CONFIG))
    dimensional = config.dimensional
    assert dimensional is not None
    tables = {t.name: t for t in dimensional.tables}
    with open_emit(emit_dir) as emit:
        classes = {
            name: window_delivery_class(tables[name], dimensional, emit.sidecar)
            for name in EXPECTED_CLASSES
        }
        keyed_on_fk = tables["fact_order_gold"].model_copy(
            update={"key": ["order_id", "gold_customer_key"]}
        )
        try:
            check_key_columns_stable(keyed_on_fk, dimensional, emit.sidecar)
        except ExportError as exc:
            return classes, str(exc)
    return classes, None


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp) / "emit"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)
        versions = _q02_versions(emit_dir, Path(tmp) / "scd2.duckdb")
        refusal = _head_kind_refusal(emit_dir, Path(tmp) / "refused.duckdb")
        classes, key_refusal = _windowing_readings(emit_dir)

    print("dim_queue q02 versions (head, valid_from):")
    for row in versions:
        print("   ", row)
    print(f"\nhead_kind refused: {refusal}")
    print("\nwindow_delivery_class:")
    for name, delivery in classes.items():
        print(f"    {name}: {delivery}")
    print(f"\nKeyColumnsStable on the gold-customer FK: {key_refusal}")

    heads = [row[0] for row in versions]
    if heads != [None, "o03", "k02"]:
        print(f"FAILURE: q02 heads {heads} != [None, 'o03', 'k02']")
        return 1
    if refusal is None or "project 'prop__head' here" not in refusal:
        print("FAILURE: head_kind was not refused with its remedy")
        return 1
    if classes != EXPECTED_CLASSES:
        print(f"FAILURE: delivery classes {classes} != {EXPECTED_CLASSES}")
        return 1
    if key_refusal is None or "gold_customer_key" not in key_refusal:
        print("FAILURE: KeyColumnsStable admitted the gold-customer FK key")
        return 1
    print("\nSUCCESS: identity siblings read by their sibling's class")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
