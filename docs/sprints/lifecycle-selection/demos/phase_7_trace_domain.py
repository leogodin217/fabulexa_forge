#!/usr/bin/env python
"""
Demo: cleanup findings 16, 7 and 8, one block each.

16. The no-fabrication gate (`tools/qa/trace_domain.py`) traces a `journey`
    table: on the spanning world, a journey fact over `order`'s `fulfilment`
    traces `lifecycle`, `state`, `run` and `sim_time` to the lifecycle's
    tracked properties and passes; one `state` cell set to a value no source
    holds exits 1, sampled.
7.  The events-sources gate's overlap refusal names both sources: of three
    `state` sources on the ward world where only #1 and #3 overlap, the
    message names `#1 and #3`.
8.  Enter-then-deactivate at one instant: a source selecting `discharged`
    sees p1 enter at 60 and be deactivated at 60, rendered `create` then the
    deactivation `update` at consecutive ids (no other patient has an event
    at 60; the order key is time, item_type, event_class, record_id).

Exits non-zero on any block that does not hold.

Sprint: lifecycle-selection
Phase: 7

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_7_trace_domain.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.source_export import export_source_tables  # noqa: E402
from _support.ward_world import write_ward_emit  # noqa: E402
from qa._gate_runs import (  # noqa: E402
    export_to_duckdb,
    run_gate,
    set_one_cell,
    write_spanning_bundle,
)

from fabulexa_forge.errors import SourceEventSourceOverlap  # noqa: E402

JOURNEY_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: fact_order_journey
      role: fact
      source: {grain: journey, kind: order, lifecycles: [fulfilment]}
      key: [order_id, lifecycle, run, entered_sim_time]
      columns:
        - {name: order_id, from: record_id}
        - {name: lifecycle, from: lifecycle}
        - {name: run, from: run}
        - {name: state, from: state}
        - {name: entered_sim_time, from: sim_time}
        - {name: left_sim_time, from: lead_sim_time}
"""

OVERLAP_CONFIG = """
mode: source
source:
  events:
    name: audit_log
    sources:
      - {kind: patient, item_type: Arrived, state: {visit: [arrived]}}
      - {kind: patient, item_type: Treated, state: {visit: [treated]}}
      - {kind: patient, item_type: Bookends, state: {visit: [arrived, discharged]}}
"""

DISCHARGED_CONFIG = """
mode: source
source:
  events:
    name: audit_log
    sources:
      - {kind: patient, item_type: Discharged, state: {visit: [discharged]}}
"""

_FABRICATED_STATE = "returned"
"""A `fulfilment` state no `order` record or history row ever held."""


def _check(condition: bool, message: str) -> None:
    """Exit non-zero with `message` when `condition` fails."""
    if not condition:
        print(f"FAIL: {message}")
        raise SystemExit(1)


def _block_trace_journey(root: Path) -> None:
    """Finding 16: the trace gate traces a journey table."""
    print("16. trace_domain.py over a journey fact")
    bundle = write_spanning_bundle(root / "spanning")
    config, dataset = export_to_duckdb(bundle, JOURNEY_CONFIG, root)
    run_duckdb = bundle / "run.duckdb"

    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)
    results = report["results"]
    assert isinstance(results, list)
    for entry in results:
        print(
            f"   {entry['column']:<17} <- {entry['source_table']} fail={entry['fail']}"
        )
    _check(code == 0, f"the clean journey export exited {code}")
    _check(len(results) == 5, f"{len(results)} journey columns traced, not 5")

    set_one_cell(dataset, "fact_order_journey", "state", _FABRICATED_STATE)
    code, report = run_gate("trace_domain.py", config, dataset, run_duckdb)
    failures = report["failures"]
    assert isinstance(failures, list)
    print(f"   one state set to {_FABRICATED_STATE!r}: exit {code}, {failures}")
    _check(
        code == 1
        and [f["fabricated_sample"] for f in failures] == [[_FABRICATED_STATE]],
        "the fabricated journey state was not caught",
    )


def _block_overlap_names(emit_dir: Path, out: Path) -> None:
    """Finding 7: the overlap refusal names both sources."""
    print("7. three state sources, only #1 and #3 overlap")
    try:
        export_source_tables(emit_dir, yaml.safe_load(OVERLAP_CONFIG), out)
    except SourceEventSourceOverlap as exc:
        message = str(exc)
        print(f"   refused: {message}")
        _check(
            message.startswith("events: sources #1 and #3 overlap"),
            "the refusal does not name sources #1 and #3",
        )
        return
    _check(False, "overlapping state sources were accepted")


def _block_enter_then_deactivate(emit_dir: Path, out: Path) -> None:
    """Finding 8: enter then deactivate at one instant."""
    print("8. Discharged source: p1 enters and is deactivated at 60")
    tables = export_source_tables(emit_dir, yaml.safe_load(DISCHARGED_CONFIG), out)
    rows = [
        (int(str(row["id"])), str(row["item_id"]), str(row["event"]))
        for row in tables.rows["audit_log"]
    ]
    for row_id, item_id, event in rows:
        print(f"   {row_id:>2} {item_id} {event}")
    p1 = [(row_id, event) for row_id, item_id, event in rows if item_id == "p1"]
    _check(
        [event for _, event in p1] == ["create", "update"],
        f"p1's events: {p1}",
    )
    _check(p1[1][0] == p1[0][0] + 1, f"p1's create and update ids: {p1}")


def main() -> int:
    """Run the three blocks over fresh fixture emits."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        _block_trace_journey(root)
        ward = root / "ward"
        ward.mkdir()
        write_ward_emit(ward)
        _block_overlap_names(ward, root / "overlap.duckdb")
        _block_enter_then_deactivate(ward, root / "discharged.duckdb")
    print("SUCCESS: the trace gate traces journey tables, the overlap refusal")
    print("         names both sources, and enter-then-deactivate renders")
    print("         create then update")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
