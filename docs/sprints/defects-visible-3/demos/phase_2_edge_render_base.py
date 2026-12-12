#!/usr/bin/env python
"""
Demo: the shared edge render, in base.

1. The presentation variant with customer k02 deleted and `order.customer`
   dangled (one corrupt run), exported in base at the tape's end and at
   `slice_at: 50`, before the fixture's corrupt-free tail (sim times 60-100):
   `order.customer_key` prints 1 (k02's old index, on o02) and -1 (the
   dangle's recorded index, on o03) at both horizons.
2. The same bundle under a `presentation_id` election on customer:
   `prop__customer` prints 1002 (k02's recorded presentation key) and -1 (the
   dangle's minted key) at both horizons.
3. An unmarked copy of the variant with a hand-dangled id on o03, at
   `slice_at: 50`: `customer_key` prints NULL (no record, no recorded key, a
   BIGINT column) and the export delivers exactly one
   `reference-unrenderable` notice naming the table, column and count 1.

Sprint: defects-visible-3
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/defects-visible-3/demos/phase_2_edge_render_base.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import run_corrupt  # noqa: E402
from _support.spanning import write_spanning_presentation  # noqa: E402

from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.base.engine import build_base_query_specs  # noqa: E402
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE, Notice  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

DELETE_K02 = {
    "kind": "delete_rows",
    "target": {"table": "records__customer", "where": {"record_id": "k02"}},
    "amount": {"count": 1},
}
DANGLE_CUSTOMER = {
    "kind": "dangle_reference",
    "target": {"table": "records__order", "columns": ["prop__customer"]},
    "amount": {"count": 1},
}
#: The seed whose dangle lands on o03, leaving o02 naming the deleted k02.
SEED = 1
#: Before the spanning fixture's tail (history at 60; slice_at 100).
SLICE_AT = 50
#: Each horizon's base-mode config sections.
HORIZONS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("tape's end", {"mode": "base"}),
    (f"slice_at {SLICE_AT}", {"mode": "base", "base": {"slice_at": SLICE_AT}}),
)


def _order_rows(
    emit_dir: Path, config: dict[str, Any], column: str
) -> tuple[dict[str, object], list[Notice]]:
    """Export `emit_dir` in base under `config`; the `order` table's `column`
    by order id, and the `reference-unrenderable` notices delivered."""
    notices: list[Notice] = []
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, ExportConfig.model_validate(config), None, None, notices.append
        )
        order = next(spec for spec in specs if spec.table_name == "order")
        rows = emit.query(f'SELECT "id", "{column}" FROM ({order.sql}) AS "_o"', ())
    unrenderable = [n for n in notices if n.code == REFERENCE_UNRENDERABLE]
    return {str(row[0]): row[1] for row in rows}, unrenderable


def _marked_bundle(work: Path) -> Path:
    """The presentation variant after deleting k02 and dangling one order's
    customer."""
    source = work / "presentation"
    source.mkdir()
    write_spanning_presentation(source, 1001, "CR-", 2, 1)
    return run_corrupt(source, [DELETE_K02, DANGLE_CUSTOMER], work / "marked", SEED)


def _deleted_and_dangled(marked: Path) -> None:
    """Parts 1 and 2: the recorded keys render at the tape's end and at a
    slice."""
    for label, config in HORIZONS:
        keys, notices = _order_rows(marked, config, "customer_key")
        print(f"[{label}] order.customer_key: {keys}")
        assert keys["o02"] == 1
        assert keys["o03"] == -1
        assert not notices

        elected = {**config, "keys": {"customer": "presentation_id"}}
        values, notices = _order_rows(marked, elected, "prop__customer")
        print(f"[{label}] presentation_id election, order.prop__customer: {values}")
        assert values["o02"] == 1002
        assert values["o03"] == -1
        assert not notices


def _hand_dangled(work: Path) -> None:
    """Part 3: an unmarked copy with a hand-dangled id renders NULL with one
    notice."""
    unmarked = work / "unmarked"
    unmarked.mkdir()
    write_spanning_presentation(unmarked, 1001, "CR-", 2, 1)
    with duckdb.connect(str(unmarked / "run.duckdb")) as con:
        con.execute(
            "UPDATE records__order SET prop__customer = 'k99' WHERE record_id = 'o03'"
        )
    keys, notices = _order_rows(
        unmarked, {"mode": "base", "base": {"slice_at": SLICE_AT}}, "customer_key"
    )
    print(f"[unmarked, slice_at {SLICE_AT}] order.customer_key: {keys}")
    for notice in notices:
        print(f"notice: {notice.message}")
    assert keys["o03"] is None
    assert len(notices) == 1
    assert notices[0].message.startswith(
        "table 'order' column 'customer_key': 1 reference(s)"
    )


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        _deleted_and_dangled(_marked_bundle(work))
        _hand_dangled(work)
    print(
        "SUCCESS: base renders a deleted target's old key and a dangle's recorded"
        " key at every horizon; an unknowable key renders NULL with one notice"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
