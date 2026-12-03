#!/usr/bin/env python
"""
Demo: the five QA gates on a base export.
Sprint: base-over-declared-types
Phase: 3

Writes the spanning fixture (tests/_support/spanning.py), exports the gated
config of tests/qa/test_run_gates.py (`mode: base`) to DuckDB, then runs
`tools/qa/run_gates.sh` over the dataset with an expected-empty allowlist
naming `engine__pairing` under `base:` (the fixture fires no pairing). Prints
the gate matrix and asserts five PASS cells (scd2, refs, trace, zero,
determinism). Exits non-zero otherwise.

Run from the repo root: uv run python
docs/sprints/base-over-declared-types/demos/phase_3_base_gates.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

from qa._gate_runs import (
    export_to_duckdb,
    matrix_cells,
    run_gates_command,
    write_spanning_bundle,
)

SAMPLE_CONFIG = """
mode: base
"""

EXPECTED_EMPTY = """
base:
  engine__pairing: "the spanning fixture fires no pairing, so the kind has no record"
"""

GATES = ("scd2", "refs", "trace", "zero", "determinism")

LABEL = "base"


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bundle = write_spanning_bundle(root / "bundle")
        allowlist = root / "expected-empty.yaml"
        allowlist.write_text(EXPECTED_EMPTY, encoding="utf-8")
        config, dataset = export_to_duckdb(bundle, SAMPLE_CONFIG, root)

        proc = subprocess.run(
            run_gates_command(bundle, config, dataset, LABEL, allowlist),
            capture_output=True,
            text=True,
            check=False,
        )

    print(proc.stdout)
    cells = matrix_cells(proc.stdout, LABEL)
    print(f"cells {dict(zip(GATES, cells, strict=False))}")
    if proc.returncode != 0 or cells != ["PASS"] * len(GATES):
        print(f"FAIL: run_gates.sh exited {proc.returncode}; cells {cells}")
        print(proc.stderr)
        return 1
    print(
        "SUCCESS: all five gates PASS on a DuckDB base export of the spanning fixture"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
