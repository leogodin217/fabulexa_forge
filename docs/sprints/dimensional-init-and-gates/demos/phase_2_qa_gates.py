#!/usr/bin/env python
"""
Demo: the five QA gates on a format-15 dimensional dataset. Builds the
spanning fixture, exports `spanning_dimensional_config_text()` to DuckDB,
runs `tools/qa/run_gates.sh --dataset ... --config ... --bundle ...` through
control2's gate script and prints the gate matrix; then adds a type-2
`engine__queue` dimension projecting `prop__head` and shows the trace gate's
report passing on its version rows (`o03` traced through `order:o03`).
Succeeds on exit 0 and PASS in all five cells.
Sprint: dimensional-init-and-gates
Phase: 2

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from qa._gate_runs import (  # noqa: E402
    export_to_duckdb,
    matrix_cells,
    run_gate,
    run_gates_command,
    write_spanning_bundle,
)

from exporters.dimensional._spanning import (  # noqa: E402
    spanning_dimensional_config_text,
)

#: control2's gate script: every run of run_gates.sh goes through it.
GATE = Path.home() / ".claude" / "handoffs" / "control2" / "gate"

LABEL = "spanning"
GATES = ("scd2", "refs", "trace", "zero", "determinism")

QUEUE_TABLE = """
    - name: dim_queue
      role: dim
      scd: type2
      source: {grain: records, kind: engine__queue}
      key: [id, valid_from]
      columns:
        - {name: id, from: record_index}
        - {name: head, from: prop__head}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""


def export_quietly(bundle: Path, config_text: str, root: Path) -> tuple[Path, Path]:
    """Export, swallowing the CLI's stdout report."""
    root.mkdir()
    with contextlib.redirect_stdout(io.StringIO()):
        return export_to_duckdb(bundle, config_text, root)


def run_five_gates(bundle: Path, config: Path, dataset: Path) -> int:
    """Run run_gates.sh through the gate script and print its matrix.

    Returns 0 when it exits 0 with PASS in all five cells, else 1.
    """
    proc = subprocess.run(
        [str(GATE), *run_gates_command(bundle, config, dataset, LABEL)],
        capture_output=True,
        text=True,
        check=False,
    )
    print(proc.stdout)
    cells = matrix_cells(proc.stdout, LABEL)
    print(f"run_gates.sh exit {proc.returncode}; cells {dict(zip(GATES, cells))}")
    if proc.returncode != 0 or cells != ["PASS"] * len(GATES):
        print(proc.stderr)
        return 1
    return 0


def trace_queue_heads(bundle: Path, root: Path) -> int:
    """Export the spanning config plus a type-2 `dim_queue`; trace its heads."""
    config, dataset = export_quietly(
        bundle, spanning_dimensional_config_text() + QUEUE_TABLE, root
    )
    with duckdb.connect(str(dataset), read_only=True) as con:
        rows = con.execute(
            "SELECT id, head, valid_from, valid_to FROM dim_queue"
            " ORDER BY id, valid_from"
        ).fetchall()
    print("dim_queue version rows (id, head, valid_from, valid_to):")
    for row in rows:
        print(f"  {row}")
    code, report = run_gate("trace_domain.py", config, dataset, bundle / "run.duckdb")
    results = report["results"]
    assert isinstance(results, list)
    (head,) = [r for r in results if (r["table"], r["column"]) == ("dim_queue", "head")]
    print(f"trace_domain.py exit {code}; dim_queue.head: {head}")
    if code != 0 or "o03" not in {row[1] for row in rows}:
        print("FAIL: the queue heads did not trace by id portion")
        return 1
    return 0


def main() -> int:
    """Gate the spanning export, then trace a tracked any-kind reference."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bundle = write_spanning_bundle(root / "bundle")
        config, dataset = export_quietly(
            bundle, spanning_dimensional_config_text(), root / "spanning"
        )
        if run_five_gates(bundle, config, dataset) != 0:
            print("FAIL: run_gates.sh did not report PASS in all five cells")
            return 1
        if trace_queue_heads(bundle, root / "queue") != 0:
            return 1

    print("SUCCESS: five gates PASS on the spanning export; o03 traced via order:o03")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
