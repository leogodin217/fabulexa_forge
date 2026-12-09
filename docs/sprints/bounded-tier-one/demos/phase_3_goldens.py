#!/usr/bin/env python
"""
Demo: the tier-1 identical-output goldens.

Builds the three golden emits (the recast golden scenario, the spanning
fixture, the bed world), captures every golden case from today's code and
prints, per case, the fixture, the selection, the full play's event count and
the sha256 of today's capture beside the committed golden's: all equal. Then
runs the scale test's two arms (claim 3: the synthetic kind at 1x and 4x the
tape) and prints each arm's tracemalloc peak and their ratio (about 4 before
the bounded read).

Sprint: bounded-tier-one
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/bounded-tier-one/demos/phase_3_goldens.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from playback._golden_cases import (  # noqa: E402
    CASES,
    EVENTS_FILE,
    FIXTURES,
    capture_case,
    files_digest,
    golden_files,
)
from playback.test_bounded_read import measure_peak_ratio  # noqa: E402


def print_goldens() -> bool:
    """Print every golden case's digests; True when today's output equals
    every golden."""
    all_equal = True
    with tempfile.TemporaryDirectory() as tmp:
        emit_dirs = {
            fixture.name: fixture.build(Path(tmp) / fixture.name)
            for fixture in FIXTURES
        }
        print(f"{'fixture':<16}{'selection':<21}{'events':>7}  today / golden sha256")
        for case in CASES:
            today = capture_case(emit_dirs[case.fixture.name], case)
            golden = golden_files(case)
            events = today[EVENTS_FILE].count(b"\n")
            today_digest, golden_digest = files_digest(today), files_digest(golden)
            equal = today_digest == golden_digest
            all_equal = all_equal and equal
            print(
                f"{case.fixture.name:<16}{case.selection_name:<21}{events:>7}  "
                f"{today_digest[:16]} / {golden_digest[:16]}  "
                f"{'equal' if equal else 'DIFFERENT'}"
            )
    return all_equal


def print_peak_ratio() -> None:
    """Run the scale test's two arms and print their peaks and ratio."""
    with tempfile.TemporaryDirectory() as tmp:
        measured = measure_peak_ratio(Path(tmp))
    for scale, arm in (("1x", measured.one_x), ("4x", measured.four_x)):
        print(
            f"events(None, None) at {scale}: {arm.events} events, "
            f"tracemalloc peak {arm.peak_bytes / 2**20:.1f} MiB"
        )
    print(f"peak ratio 4x / 1x: {measured.ratio:.2f}")


def main() -> int:
    if not print_goldens():
        print("FAIL: today's output differs from a golden")
        return 1
    print_peak_ratio()
    print("SUCCESS: every golden case equals today's output")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
