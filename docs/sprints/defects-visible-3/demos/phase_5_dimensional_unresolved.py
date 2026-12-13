#!/usr/bin/env python
"""
Demo: unresolved references render a real key in dimensional mode.

The presentation variant after one corrupt run that deletes customer k02 and
dangles one order's `customer` (seed 1: the dangle lands on o03; o02 still
names the deleted k02). Exported in dimensional, a customer dimension plus an
order fact whose `customer_key` is a reference FK:

1. Under `record_index`: `fact_order.customer_key` holds 1 (k02's old index,
   on o02) and -1 (the dangle's recorded index, on o03); under
   `presentation_id`: 1002 (k02's old key) and -1 (the minted key). No
   `dim_customer` row matches either: the standard orphan check finds both.
2. A customer dimension whose `filter` excludes k01 (segment `business`
   only): o01's FK into it is NULL (a resolved target outside the
   population), while o02 and o03 still render their orphan keys.
3. A three-window drip ([0, 40), [40, 80), [80, 120)) delivers, window by
   window, the same FK values the one-shot export carries.

No export draws a `reference-unrenderable` notice.

Sprint: defects-visible-3
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/defects-visible-3/demos/phase_5_dimensional_unresolved.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    dangle_order_reference,
    delete_record,
    presentation_dir,
    run_corrupt,
)

from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import build_query_specs  # noqa: E402
from fabulexa_forge.exporters.election import resolve_election  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE, Notice  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

#: The seed whose dangle lands on o03, leaving o02 naming the deleted k02.
SEED = 1
#: The drip's sim-time windows over the spanning tape's `slice_at` 100.
WINDOWS = ((0, 40), (40, 80), (80, 120))
DIMENSIONAL = """
mode: dimensional
keys: {customer: %(surface)s}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer%(filter)s}
      key: [customer_key]
      columns:
        - {name: customer_key, from: %(surface)s}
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
#: The dimension filter that keeps k02's segment and excludes k01.
BUSINESS_ONLY = ", filter: {prop__segment: business}"


def _config(surface: str, dim_filter: str) -> ExportConfig:
    """The demo's dimensional config under a customer election of `surface`."""
    return ExportConfig.model_validate(
        yaml.safe_load(DIMENSIONAL % {"surface": surface, "filter": dim_filter})
    )


def _rows(emit: Any, sql: str) -> list[dict[str, Any]]:
    """`sql`'s rows against the open emit, keyed by column."""
    columns = [str(row[0]) for row in emit.query(f"DESCRIBE {sql}", ())]
    return [dict(zip(columns, row, strict=True)) for row in emit.query(sql, ())]


def _compile(
    bundle: Path, config: ExportConfig, window: Window | None
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str], list[Notice]]:
    """Compile and run `config` over `bundle` (one-shot, or one drip window):
    each table's rows, each table's write mode, and the notices."""
    assert config.dimensional is not None
    notices: list[Notice] = []
    with open_emit(bundle) as emit:
        specs = build_query_specs(
            emit,
            config.dimensional,
            None,
            window,
            notices.append,
            None,
            election=resolve_election(emit.sidecar, config.keys),
            tables=None,
        )
        tables = {spec.table_name: _rows(emit, spec.sql) for spec in specs}
    return tables, {spec.table_name: spec.write_mode for spec in specs}, notices


def _fk_by_order(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """`fact_order.customer_key` keyed by order id."""
    return {str(row["order_id"]): row["customer_key"] for row in rows}


def _orphans(tables: dict[str, list[dict[str, Any]]]) -> list[Any]:
    """The orphan check: non-NULL fact FKs no dimension row carries."""
    keys = {row["customer_key"] for row in tables["dim_customer"]}
    return sorted(
        row["customer_key"]
        for row in tables["fact_order"]
        if row["customer_key"] is not None and row["customer_key"] not in keys
    )


def _unrenderable(notices: list[Notice]) -> list[Notice]:
    """The `reference-unrenderable` notices among `notices`."""
    return [notice for notice in notices if notice.code == REFERENCE_UNRENDERABLE]


def _one_shot(bundle: Path, surface: str, dim_filter: str) -> dict[str, Any]:
    """The one-shot export's FK values, printed, with the orphan check."""
    tables, _, notices = _compile(bundle, _config(surface, dim_filter), None)
    fks = _fk_by_order(tables["fact_order"])
    print(f"[{surface}{dim_filter}] fact_order.customer_key: {fks}")
    print(f"[{surface}{dim_filter}] orphan check finds: {_orphans(tables)}")
    assert not _unrenderable(notices)
    return fks


def _drip(bundle: Path, surface: str, one_shot: dict[str, Any]) -> None:
    """A three-window drip: every delivered FK equals the one-shot's."""
    config = _config(surface, "")
    delivered: dict[str, Any] = {}
    for start, end in WINDOWS:
        window = Window(index=None, start_ns=start, end_ns=end, label="")
        tables, modes, notices = _compile(bundle, config, window)
        rows = _fk_by_order(tables["fact_order"])
        print(f"[{surface}] window [{start}, {end}) {modes['fact_order']}: {rows}")
        assert all(one_shot[order] == key for order, key in rows.items())
        assert not _unrenderable(notices)
        if modes["fact_order"] == "replace":
            delivered = {}
        delivered.update(rows)
    assert delivered == one_shot


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        bundle = run_corrupt(
            presentation_dir(work / "presentation"),
            [
                delete_record("records__customer", "k02"),
                dangle_order_reference("prop__customer"),
            ],
            work / "marked",
            SEED,
        )

        by_index = _one_shot(bundle, "record_index", "")
        assert by_index == {"o01": 0, "o02": 1, "o03": -1}
        by_key = _one_shot(bundle, "presentation_id", "")
        assert by_key == {"o01": 1001, "o02": 1002, "o03": -1}

        filtered = _one_shot(bundle, "record_index", BUSINESS_ONLY)
        assert filtered == {"o01": None, "o02": 1, "o03": -1}

        _drip(bundle, "record_index", by_index)
        _drip(bundle, "presentation_id", by_key)
    print(
        "SUCCESS: dimensional FKs render a deleted target's old key and a"
        " dangle's recorded key, which no dimension row matches; a filtered"
        " dimension still closes over resolved targets; a three-window drip"
        " delivers the one-shot's FK values"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
