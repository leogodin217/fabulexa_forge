#!/usr/bin/env python
"""
Demo: unresolved references render a real key in source mode.

The presentation variant after one corrupt run that deletes customer k02,
dangles one order's `customer` and dangles one waiter member id (seed 1: the
dangle lands on o03's `customer` and on q02's order waiter; o02 still names
the deleted k02, and q02's customer waiter is k02). Exported in source:

1. Under `record_index` for customer and order: the `orders` state table
   shows `customer` 1 (k02's old index, on o02) and -1 (the dangle's recorded
   index, on o03); the `waiters` junction shows `waiter_id` -1 (the dangled
   order) and 1 (the deleted k02); the log's `create` of o03 carries
   `"customer": [null, "-1"]`. No `reference-unrenderable` notice.
2. Under `record_id` (no election): o03's `customer` is the sentinel
   `__dangling__0` in the state table and in the log's `create`.
3. A drip window [0, 30), before k02's waiter joins and before the fixture's
   tail: the same keys render in the state table, the junction and the log.

Sprint: defects-visible-3
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/defects-visible-3/demos/phase_4_source_unresolved.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    dangle_order_reference,
    delete_record,
    presentation_dir,
    run_corrupt,
)

from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.election import resolve_election  # noqa: E402
from fabulexa_forge.exporters.source.engine import (  # noqa: E402
    build_windowed_source_query_specs,
    export_source,
)
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE, Notice  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

DANGLE_WAITER = {
    "kind": "dangle_reference",
    "target": {
        "table": "membership__engine__queue__waiters",
        "columns": ["member__waiter__id"],
    },
    "amount": {"count": 1},
}
#: The seed whose dangles land on o03's customer and q02's order waiter.
SEED = 1
#: The drip window's exclusive end: after o03 (20) and o02 (25), before k02's
#: waiter joins (60).
WINDOW_END = 30
#: The demo's source tables and event log.
SOURCE: dict[str, Any] = {
    "tables": [
        {"name": "orders", "kind": "order"},
        {
            "name": "waiters",
            "membership": {"kind": "engine__queue", "property": "waiters"},
        },
    ],
    "events": {"name": "log", "sources": [{"kind": "order"}]},
}
RECORD_INDEX = {"customer": "record_index", "order": "record_index"}


def _config(keys: dict[str, str] | None) -> ExportConfig:
    """The demo's source config under the election `keys`."""
    return ExportConfig.model_validate(
        {"mode": "source", "source": SOURCE, "keys": keys}
    )


def _tables(emit: Any, specs: list[Any]) -> dict[str, list[dict[str, object]]]:
    """Every compiled spec run against the open emit, rows keyed by column."""
    tables: dict[str, list[dict[str, object]]] = {}
    for spec in specs:
        columns = [str(row[0]) for row in emit.query(f"DESCRIBE {spec.sql}", ())]
        tables[spec.table_name] = [
            dict(zip(columns, row, strict=True)) for row in emit.query(spec.sql, ())
        ]
    return tables


def _full_export(
    bundle: Path, out: Path, keys: dict[str, str] | None
) -> tuple[dict[str, list[dict[str, object]]], list[Notice]]:
    """Export `bundle` in source to a DuckDB file; its tables and notices."""
    notices: list[Notice] = []
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, _config(keys), out, "duckdb", anchor, notices.append, None)
    with duckdb.connect(str(out), read_only=True) as con:
        tables = {}
        for name in ("orders", "waiters", "log"):
            cursor = con.execute(f'SELECT * FROM "{name}"')
            columns = [str(d[0]) for d in cursor.description]
            tables[name] = [
                dict(zip(columns, row, strict=True)) for row in cursor.fetchall()
            ]
    return tables, notices


def _window(
    bundle: Path, keys: dict[str, str]
) -> tuple[dict[str, list[dict[str, object]]], list[Notice]]:
    """The drip window [0, WINDOW_END) compiled and run over `bundle`."""
    notices: list[Notice] = []
    config = _config(keys)
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        specs = build_windowed_source_query_specs(
            emit,
            config,
            anchor,
            resolve_election(emit.sidecar, config.keys),
            Window(index=None, start_ns=0, end_ns=WINDOW_END, label=""),
            notices.append,
            tables=None,
        )
        return _tables(emit, specs), notices


def _customer_by_order(tables: dict[str, list[dict[str, object]]]) -> dict[str, object]:
    """The orders table's `customer` keyed by its identity column's value."""
    rows = tables["orders"]
    identity = next(iter(rows[0]))
    return {str(row[identity]): row["customer"] for row in rows}


def _waiter_ids(tables: dict[str, list[dict[str, object]]]) -> list[object]:
    """The waiters junction's `waiter_id` column, row order."""
    return [row["waiter_id"] for row in tables["waiters"]]


def _create_customer(
    tables: dict[str, list[dict[str, object]]], item_id: object
) -> list[object]:
    """The `customer` entry of the log's `create` for `item_id`."""
    (row,) = [
        r for r in tables["log"] if r["item_id"] == item_id and r["event"] == "create"
    ]
    return list(json.loads(str(row["changes"]))["customer"])


def _show(label: str, tables: dict[str, list[dict[str, object]]], o03: object) -> None:
    """Print the three views the demo checks."""
    print(f"[{label}] orders.customer: {_customer_by_order(tables)}")
    print(f"[{label}] waiters.waiter_id: {_waiter_ids(tables)}")
    print(f"[{label}] log create of o03, customer: {_create_customer(tables, o03)}")


def _unrenderable(notices: list[Notice]) -> list[Notice]:
    return [notice for notice in notices if notice.code == REFERENCE_UNRENDERABLE]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        bundle = run_corrupt(
            presentation_dir(work / "presentation"),
            [
                delete_record("records__customer", "k02"),
                dangle_order_reference("prop__customer"),
                DANGLE_WAITER,
            ],
            work / "marked",
            SEED,
        )

        tables, notices = _full_export(bundle, work / "index.duckdb", RECORD_INDEX)
        # o03 is order index 1, o02 index 2 (creation order o01, o03, o02).
        _show("record_index", tables, 1)
        assert _customer_by_order(tables) == {"0": 0, "1": -1, "2": 1}
        assert _waiter_ids(tables) == [-1, 1]
        assert _create_customer(tables, 1) == [None, "-1"]
        assert not _unrenderable(notices)

        tables, notices = _full_export(bundle, work / "id.duckdb", None)
        _show("record_id", tables, "o03")
        assert _customer_by_order(tables)["o03"] == "__dangling__0"
        assert _customer_by_order(tables)["o02"] == "k02"
        assert _create_customer(tables, "o03") == [None, "__dangling__0"]
        assert not _unrenderable(notices)

        tables, notices = _window(bundle, RECORD_INDEX)
        _show(f"window [0, {WINDOW_END}), record_index", tables, 1)
        assert _customer_by_order(tables) == {"0": 0, "1": -1, "2": 1}
        assert _waiter_ids(tables) == [-1]
        assert _create_customer(tables, 1) == [None, "-1"]
        assert not _unrenderable(notices)
    print(
        "SUCCESS: source renders a deleted target's old key and a dangle's"
        " recorded key in state tables, junctions and the log, at the tape's"
        " end and in a drip window; record_id renders the sentinel"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
