#!/usr/bin/env python
"""
Demo: the Phase 7 cleanup findings, one block per behaviour on a fixture.

On the spanning fixture (customer k01 `member` from 0 and `gold` from 40, k02
`member` from 15; order o01 placed 5 / dispatched 30 / delivered 60, o02
placed 25 / dispatched 30, o03 created 20 and placed 50):

1. `prop__state__<L>` as a `where` key is refused with the reworded
   StateColumnAsWhereKey message ("select the state of lifecycle 'L'"), no
   doubled quote.
2. A type-2 dim with `state: {loyalty: [gold]}` on a marked bundle that lost
   `prop__state__loyalty` has no version, and the `state` site's notice
   names the predicate as matching no row.
3. `--next` into one DuckDB warehouse replaces a state-selected fact's
   snapshot window by window: o01 and o02 dispatched at cutoff 40, o02 alone
   at cutoff 81 (o01 delivered at 60).
4. The part-A trace-domain demo (`phase_7_trace_domain.py`), run in-process.

Exits non-zero on any block that does not hold.

Sprint: lifecycle-selection
Phase: 7

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_7_cleanup.py
"""

from __future__ import annotations

import runpy
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_DEMOS = Path(__file__).resolve().parent
_REPO_ROOT = _DEMOS.parents[3]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.dimensional_export import export_dimensional_tables  # noqa: E402
from _support.notices import RecordingNoticeSink, discard_notice_sink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from exporters._corrupted_bundles import write_drifted_bundle  # noqa: E402
from fabulexa_forge.config.models import (  # noqa: E402
    ExportConfig,
    SchemaDrift,
    Target,
)
from fabulexa_forge.errors import StateColumnAsWhereKey  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    build_query_specs,
)
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

WHERE_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_open_order
      role: dim
      scd: type1
      source:
        grain: records
        kind: order
        where: {prop__state__fulfilment: placed}
      key: [id]
      columns:
        - {name: id, from: record_id}
"""

GOLD_HISTORY_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_customer_hist
      role: dim
      scd: type2
      source: {grain: records, kind: customer, state: {loyalty: [gold]}}
      key: [id, valid_from]
      columns:
        - {name: id, from: record_id}
        - {name: loyalty, from: prop__state__loyalty}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

DISPATCHED_CONFIG = """
mode: dimensional
incremental: {sim_period_ns: 41}
dimensional:
  tables:
    - name: fact_dispatched
      role: fact
      source: {grain: records, kind: order, state: {fulfilment: [dispatched]}}
      key: [id]
      columns:
        - {name: id, from: record_id}
"""

EXPECTED_WHERE_MESSAGE = (
    "dimensional.tables[dim_open_order].source.where.prop__state__fulfilment:"
    " select the state of lifecycle 'fulfilment' with `state: {fulfilment: …}`"
)


def _block_where_message(emit_dir: Path) -> bool:
    """Block 1: the reworded StateColumnAsWhereKey message."""
    try:
        export_dimensional_tables(emit_dir, yaml.safe_load(WHERE_CONFIG))
    except StateColumnAsWhereKey as exc:
        print(f"{type(exc).__name__}: {exc}")
        return str(exc) == EXPECTED_WHERE_MESSAGE
    print("FAIL: the where key was not refused")
    return False


def _block_type2_dropped_state(emit_dir: Path, root: Path) -> bool:
    """Block 2: a type-2 state-selected dim on a marked bundle missing the
    state column is empty, with the `state` site's notice."""
    drift = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__customer"),
        drop=["prop__state__loyalty"],
    )
    bundle = write_drifted_bundle(emit_dir, drift, root / "loyalty_dropped")
    mapping = yaml.safe_load(GOLD_HISTORY_CONFIG)
    rows = export_dimensional_tables(bundle, mapping).rows["dim_customer_hist"]
    dimensional = ExportConfig.model_validate(mapping).dimensional
    assert dimensional is not None
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        build_query_specs(
            emit, dimensional, None, None, sink, base_relations=None, tables=None
        )
    state_notices = [n.message for n in sink.notices if "(state)" in n.message]
    print(f"dim_customer_hist rows: {rows}")
    for message in state_notices:
        print(f"notice: {message}")
    return rows == [] and len(state_notices) == 1


def _block_driver_snapshot(emit_dir: Path, root: Path) -> bool:
    """Block 3: `--next` replaces the state-selected fact's snapshot."""
    config = ExportConfig.model_validate(yaml.safe_load(DISPATCHED_CONFIG))
    warehouse = root / "warehouse.duckdb"
    held: list[list[str]] = []
    with open_emit(emit_dir) as emit:
        for _ in range(2):
            outcome = export_incremental_next(
                emit, config, warehouse, "duckdb", None, discard_notice_sink, None, ()
            )
            with duckdb.connect(str(warehouse), read_only=True) as conn:
                ids = conn.execute('SELECT "id" FROM "fact_dispatched"').fetchall()
            held.append(sorted(str(row[0]) for row in ids))
            assert outcome.window is not None
            print(f"after window {outcome.window.label}: fact_dispatched={held[-1]}")
    return held == [["o01", "o02"], ["o02"]]


def main() -> int:
    """Run every block; 0 when each holds."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)

        print("== 1. StateColumnAsWhereKey's message ==")
        ok &= _block_where_message(emit_dir)
        print("== 2. a type-2 state dim on a marked bundle without the column ==")
        ok &= _block_type2_dropped_state(emit_dir, root)
        print("== 3. the incremental driver replaces a state-selected snapshot ==")
        ok &= _block_driver_snapshot(emit_dir, root)

    print("== 4. the trace-domain demo (part A) ==")
    try:
        runpy.run_path(str(_DEMOS / "phase_7_trace_domain.py"), run_name="__main__")
    except SystemExit as exit_:
        ok &= exit_.code in (0, None)

    if not ok:
        print("FAIL: a block did not hold")
        return 1
    print("SUCCESS: every Phase 7 cleanup behaviour holds on its fixture")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
