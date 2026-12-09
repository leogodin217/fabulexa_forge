#!/usr/bin/env python
"""
Demo: the corrupter goldens reproduce from today's code.

Builds the four golden fixtures (history_series, the bed world and both
spanning fixtures), runs every golden case at its level (a whole
`corrupt_emit` run, or the operations' `apply` on the membership and
engine-kind tables today's locator refuses) and prints, per case, its fixture,
its operations and the sha256 of its captured output beside the committed
golden's. Every pair must be equal. Then times the ratio test's two arms
(`drop_events` on a 50,000-row history at count 10 and count 1000, each a
`corrupt_emit` subprocess) and prints their ratio; the large arm is bounded
as the test bounds it, so an arm that outruns the bound prints the lower
bound on the ratio it proves.

Sprint: corrupt-at-scale
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/corrupt-at-scale/demos/phase_1_goldens.py
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path.cwd() / "tests"))

from corrupters._golden_cases import (  # noqa: E402
    GOLDEN_CASES,
    build_fixture_emits,
    capture_case,
)
from corrupters.test_scale import (  # noqa: E402
    LARGE_COUNT,
    RATIO_BOUND,
    SMALL_COUNT,
    build_scale_emit,
    run_arm,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


def output_sha256(files: Mapping[str, bytes]) -> str:
    """One digest over a case's files: each name and its bytes, by name."""
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(files[name]).digest())
    return digest.hexdigest()


def golden_files(directory: Path) -> dict[str, bytes]:
    """Every file of a committed golden directory, by name."""
    return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}


# Section 1: the goldens, captured from today's code.


def run_goldens(root: Path) -> int:
    """Capture every golden case and compare its digest with the golden's.

    Returns:
        The number of cases whose digest differs.
    """
    fixtures = root / "fixtures"
    fixtures.mkdir()
    emits = build_fixture_emits(fixtures)
    mismatches = 0
    for case in GOLDEN_CASES:
        work_dir = root / case.name
        work_dir.mkdir()
        captured = output_sha256(capture_case(case, emits, work_dir))
        golden = output_sha256(golden_files(case.golden_dir))
        operations = ", ".join(str(op["kind"]) for op in case.operations)
        verdict = "equal" if captured == golden else "DIFFERS"
        print(f"{case.name} [{case.level}] fixture={case.fixture} ops=({operations})")
        print(f"    captured {captured}")
        print(f"    golden   {golden}  {verdict}")
        mismatches += captured != golden
    print(f"{len(GOLDEN_CASES)} cases, {mismatches} differing")
    return mismatches


# Section 2: the ratio test's two arms, timed.


def run_ratio(root: Path) -> None:
    """Time both arms of the ratio test and print the ratio.

    The large arm runs under the test's bound, RATIO_BOUND times the small
    arm's wall time; if it outruns that, the printed ratio is the lower bound
    it proves.
    """
    emit_dir = root / "scale_emit"
    build_scale_emit(emit_dir)
    small = run_arm(emit_dir, root / "small", SMALL_COUNT, None)
    print(f"count={SMALL_COUNT}: {small:.2f} s")
    bound = RATIO_BOUND * small
    try:
        large = run_arm(emit_dir, root / "large", LARGE_COUNT, bound)
    except subprocess.TimeoutExpired:
        print(f"count={LARGE_COUNT}: outran {bound:.2f} s, killed")
        print(f"ratio > {RATIO_BOUND:g}: the ratio test fails")
        return
    print(f"count={LARGE_COUNT}: {large:.2f} s")
    print(f"ratio = {large / small:.2f}: within the ratio test's {RATIO_BOUND:g}")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        mismatches = run_goldens(Path(scratch))
    with tempfile.TemporaryDirectory() as scratch:
        run_ratio(Path(scratch))
    if mismatches:
        print(f"FAILURE: {mismatches} case(s) differ from their golden")
        return 1
    print("SUCCESS: every golden case reproduces byte for byte")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
