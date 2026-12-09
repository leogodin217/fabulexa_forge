#!/usr/bin/env python
"""
Demo: an operation's Python memory does not grow with its population.

Loads the embedded config -- `null_cells`, `drop_events` and `duplicate_rows`, each
at `count: 1` -- and applies each operation to the claim-4 synthetic working set
(`tests/corrupters/test_scale.py`) at 20,000 and at 200,000 population rows.
Prints each operation's tracemalloc peak (Python allocations only, not Arrow
buffers) at both sizes and the ratio; exits non-zero if any ratio is 1.5 or more.
Units are located by position, so no Python object per pooled unit or per
population row is built and the peaks stay level.

Sprint: corrupt-at-scale
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/corrupt-at-scale/demos/phase_3_positional_units.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters.test_scale import (  # noqa: E402
    LARGE_POPULATION,
    PEAK_RATIO_BOUND,
    SMALL_POPULATION,
    build_world,
    measure_peak,
    warm_up,
)

from fabulexa_forge.config.loader import load_corrupt_config  # noqa: E402

SAMPLE_CONFIG = """
seed: 7
operations:
  - kind: null_cells
    target:
      table: records__item
      columns: [prop__name]
    amount: {count: 1}
  - kind: drop_events
    target:
      table: history
    amount: {count: 1}
  - kind: duplicate_rows
    target:
      table: records__item
    amount: {count: 1}
"""


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        config_path = Path(scratch) / "corrupt.yaml"
        config_path.write_text(SAMPLE_CONFIG, encoding="utf-8")
        config = load_corrupt_config(config_path)

    small_world = build_world(SMALL_POPULATION)
    large_world = build_world(LARGE_POPULATION)
    failures = []
    for operation in config.operations:
        warm_up((small_world, large_world), operation)
        small_peak, _ = measure_peak(small_world, operation)
        large_peak, _ = measure_peak(large_world, operation)
        ratio = large_peak / small_peak
        print(
            f"{operation.kind}: peak {small_peak / 1024:.1f} KiB at"
            f" {SMALL_POPULATION:,} rows, {large_peak / 1024:.1f} KiB at"
            f" {LARGE_POPULATION:,} rows, ratio {ratio:.3f}"
        )
        if ratio >= PEAK_RATIO_BOUND:
            failures.append(f"{operation.kind} ratio {ratio:.3f}")

    if failures:
        print(f"FAIL: ratio at or over {PEAK_RATIO_BOUND:g}: {', '.join(failures)}")
        return 1
    print(f"SUCCESS: every ratio is under {PEAK_RATIO_BOUND:g}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
