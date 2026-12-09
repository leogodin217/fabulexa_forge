#!/usr/bin/env python
"""
Demo: the cell and row operations' statements do not grow with their defects.

Builds the `history_series` fixture and corrupts it with the composed config
`tests/corrupters/test_mirrors.py` pins -- `null_cells`, `mutate_cells`,
`duplicate_rows`, `mispoint_reference` (constrained), `dangle_reference`,
`insert_rows` and `schema_drift` -- once at `count: 1` and once at `rate: 1.0`
(with more `schema_drift` renames), each through `corrupt_emit`, counting the
statements each operation issues on the run's working connection with that
test module's recording proxy. Prints,
per operation, its statements against its defect count in both arms. Each
operation resolves its impact through the set-based mirrors, one statement set
per operation, so the two arms issue the same statements however many defects
they declare.

Sprint: corrupt-at-scale
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/corrupt-at-scale/demos/phase_5_cell_row_mirrors.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters.test_mirrors import (  # noqa: E402
    ARMS,
    CELL_ROW_OPERATIONS_CONFIG,
    operation_statements,
)
from reader._fixtures_build import build_history_series  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        emit_dir = scratch / "emit"
        build_history_series(emit_dir)
        for arm, fields in ARMS.items():
            print(f"--- {arm} ---")
            print(CELL_ROW_OPERATIONS_CONFIG.format(**fields))
        results = {arm: operation_statements(emit_dir, scratch, arm) for arm in ARMS}

    small, large = results["count: 1"], results["rate: 1.0"]
    print(f"{'operation':<20}{'count: 1':>24}{'rate: 1.0':>24}")
    failures: list[str] = []
    for kind in small:
        (small_statements, small_defects) = small[kind]
        (large_statements, large_defects) = large[kind]
        print(
            f"{kind:<20}"
            f"{f'{small_statements} stmts / {small_defects} defects':>24}"
            f"{f'{large_statements} stmts / {large_defects} defects':>24}"
        )
        if small_statements != large_statements:
            failures.append(f"{kind} issues {small_statements} vs {large_statements}")
        if not large_defects > small_defects > 0:
            failures.append(
                f"{kind} declares {small_defects} vs {large_defects} defects"
            )
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    total = sum(defects for _statements, defects in large.values())
    print(
        f"SUCCESS: every operation issues the same statements at count: 1 and at"
        f" rate: 1.0 ({total} defects)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
