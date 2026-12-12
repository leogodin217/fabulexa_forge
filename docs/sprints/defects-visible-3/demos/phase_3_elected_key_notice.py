#!/usr/bin/env python
"""
Demo: the elected-key guard as a notice; streaming's identity.

1. A marked bundle: the presentation variant after one corrupt run that
   mutates customer k01's `presentation_id` (scale x10) and nulls k02's.
   Under a `presentation_id` election on customer, base, dimensional and a
   JSONL stream each export it with exactly one `elected-key-duplicate`
   notice; the customer table, the customer dimension and the customer
   stream's message keys carry each row's own key (10010 and NULL).
2. The unmarked copy (the same two cells, hand-edited): every mode refuses
   with `ElectedKeyDuplicate`; the stream refuses before its first event.
3. The presentation variant with k02 deleted and `order.customer` dangled:
   the order stream carries `"customer": "1"` / `"-1"` under `record_index`
   and `"1002"` / `"-1"` under `presentation_id`.

Sprint: defects-visible-3
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/defects-visible-3/demos/phase_3_elected_key_notice.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb
import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    dangle_order_reference,
    delete_record,
    presentation_dir,
    run_corrupt,
)

from fabulexa_forge.config.models import ExportConfig, StreamConfig  # noqa: E402
from fabulexa_forge.errors import ElectedKeyDuplicate  # noqa: E402
from fabulexa_forge.exporters.base.engine import build_base_query_specs  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import build_query_specs  # noqa: E402
from fabulexa_forge.exporters.election import (  # noqa: E402
    ELECTED_KEY_DUPLICATE_CODE,
    resolve_election,
)
from fabulexa_forge.exporters.streaming.engine import iter_stream_events  # noqa: E402
from fabulexa_forge.exporters.streaming.jsonl import render_jsonl_object  # noqa: E402
from fabulexa_forge.notices import Notice  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

MUTATE_K01 = {
    "kind": "mutate_cells",
    "target": {
        "table": "records__customer",
        "where": {"record_id": "k01"},
        "columns": ["presentation_id"],
    },
    "amount": {"count": 1},
    "mutation": {"kind": "scale", "factor": 10},
}
NULL_K02 = {
    "kind": "null_cells",
    "target": {
        "table": "records__customer",
        "where": {"record_id": "k02"},
        "columns": ["presentation_id"],
    },
    "amount": {"count": 1},
}
#: The seed whose dangle lands on o03, leaving o02 naming the deleted k02.
DANGLE_SEED = 1

BASE = {"mode": "base", "keys": {"customer": "presentation_id"}}
DIMENSIONAL = yaml.safe_load(
    """
mode: dimensional
keys: {customer: presentation_id}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_key]
      columns:
        - {name: customer_key, from: presentation_id}
        - {name: customer_id, from: record_id}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
"""
)
STREAMS = """
content: state-changes
keys: {customer: %s}
streams:
  - name: customers
    kind: customer
    properties: [segment]
  - name: orders
    kind: order
    properties: [customer]
"""


def _stream_config(surface: str) -> StreamConfig:
    """The customers + orders stream config under a customer election."""
    return StreamConfig.model_validate(yaml.safe_load(STREAMS % surface))


def _duplicate_notices(notices: list[Notice]) -> list[Notice]:
    """The `elected-key-duplicate` notices among `notices`."""
    return [n for n in notices if n.code == ELECTED_KEY_DUPLICATE_CODE]


def _base_customers(emit_dir: Path, notices: list[Notice]) -> dict[Any, Any]:
    """Base's customer table: the elected `id` (presentation key) by
    `customer_key` (record index: k01 is 0, k02 is 1)."""
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, ExportConfig.model_validate(BASE), None, None, notices.append
        )
        sql = next(s.sql for s in specs if s.table_name == "customer")
        rows = emit.query(f'SELECT "customer_key", "id" FROM ({sql}) AS "_c"', ())
    return {row[0]: row[1] for row in rows}


def _dim_customers(emit_dir: Path, notices: list[Notice]) -> dict[str, Any]:
    """The customer dimension: its own key by record id."""
    config = ExportConfig.model_validate(DIMENSIONAL)
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            notices.append,
            None,
            election=resolve_election(emit.sidecar, config.keys),
            tables=None,
        )
        sql = next(s.sql for s in specs if s.table_name == "dim_customer")
        rows = emit.query(
            f'SELECT "customer_id", "customer_key" FROM ({sql}) AS "_d"', ()
        )
    return {str(row[0]): row[1] for row in rows}


def _stream(
    emit_dir: Path, surface: str, notices: list[Notice]
) -> list[tuple[str, str, dict[str, Any]]]:
    """Every `c` event of the customers + orders streams: topic, record id,
    and its JSONL object."""
    with open_emit(emit_dir) as emit:
        events = iter_stream_events(emit, _stream_config(surface), None, notices.append)
        return [
            (e.topic, e.record_id, render_jsonl_object(e))
            for e in events
            if e.op == "c"
        ]


def _marked(work: Path) -> Path:
    """Part 1's bundle: k01 mutated, k02 nulled, by one corrupt run."""
    source = presentation_dir(work / "source")
    return run_corrupt(source, [MUTATE_K01, NULL_K02], work / "marked", 0)


def _unmarked(work: Path) -> Path:
    """Part 2's bundle: the same two cells, hand-edited."""
    emit_dir = presentation_dir(work / "unmarked")
    with duckdb.connect(str(emit_dir / "run.duckdb")) as con:
        con.execute(
            "UPDATE records__customer SET presentation_id = 10010"
            " WHERE record_id = 'k01'"
        )
        con.execute(
            "UPDATE records__customer SET presentation_id = NULL"
            " WHERE record_id = 'k02'"
        )
    return emit_dir


def _notice_per_mode(marked: Path) -> None:
    """Part 1: one notice per mode; each table's own key per row."""
    notices: list[Notice] = []
    keys = _base_customers(marked, notices)
    print(f"[base] customer id by customer_key: {keys}")
    assert keys == {0: 10010, 1: None}
    [notice] = _duplicate_notices(notices)
    print(f"[base] notice: {notice.message}")

    notices = []
    keys = _dim_customers(marked, notices)
    print(f"[dimensional] dim_customer.customer_key: {keys}")
    assert keys == {"k01": 10010, "k02": None}
    [notice] = _duplicate_notices(notices)
    print(f"[dimensional] notice: {notice.message}")

    notices = []
    objects = _stream(marked, "presentation_id", notices)
    [notice] = _duplicate_notices(notices)
    print(f"[streaming] notice: {notice.message}")
    customer_keys = {
        record_id: obj["key"]
        for topic, record_id, obj in objects
        if topic == "customers"
    }
    print(f"[streaming] customers message keys: {customer_keys}")
    assert customer_keys == {
        "k01": {"presentation_id": "10010"},
        "k02": {"presentation_id": None},
    }


def _refusal_per_mode(unmarked: Path) -> None:
    """Part 2: every mode refuses the unmarked copy."""
    exports = (
        ("base", lambda sink: _base_customers(unmarked, sink)),
        ("dimensional", lambda sink: _dim_customers(unmarked, sink)),
        ("streaming", lambda sink: _stream(unmarked, "presentation_id", sink)),
    )
    for mode, export in exports:
        try:
            export([])
        except ElectedKeyDuplicate as exc:
            print(f"[{mode}, unmarked] refused: {exc}")
        else:
            raise AssertionError(f"{mode} exported an unmarked broken key")


def _deleted_and_dangled(work: Path) -> None:
    """Part 3: the order stream renders the recorded orphan keys."""
    source = presentation_dir(work / "variant")
    bundle = run_corrupt(
        source,
        [
            delete_record("records__customer", "k02"),
            dangle_order_reference("prop__customer"),
        ],
        work / "deleted",
        DANGLE_SEED,
    )
    expected = {"record_index": ("1", "-1"), "presentation_id": ("1002", "-1")}
    for surface, (o02, o03) in expected.items():
        orders = {
            record_id: obj["after"]["customer"]
            for topic, record_id, obj in _stream(bundle, surface, [])
            if topic == "orders"
        }
        print(f"[{surface}] orders' customer: {orders}")
        assert orders["o02"] == o02
        assert orders["o03"] == o03


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        _notice_per_mode(_marked(work))
        _refusal_per_mode(_unmarked(work))
        _deleted_and_dangled(work)
    print(
        "SUCCESS: a marked bundle's broken elected key is one notice in base,"
        " dimensional and streaming, each row keeping its own key; the unmarked"
        " copy refuses in each; streams render recorded orphan keys"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
