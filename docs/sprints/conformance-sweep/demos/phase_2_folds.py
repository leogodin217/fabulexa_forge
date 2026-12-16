#!/usr/bin/env python
"""
Demo: the suites that fold and drip write conformant emits, or name the defect.

Reads the phase's test files from the sprint's state.yaml and checks that the sweep
judges each. Collects them and counts their `nonconformant_emit` markers by the
checks they name, then runs them under the sweep and prints pytest's summary.
Exit 0 only when every test passes.

Sprint: conformance-sweep
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/conformance-sweep/demos/phase_2_folds.py
"""

from __future__ import annotations

import contextlib
import io
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support import conformance_sweep  # noqa: E402

_STATE = Path(__file__).resolve().parents[1] / "state.yaml"
_PHASE = 2


class MarkerCount:
    """The tests collected, and how many are marked with each set of checks."""

    def __init__(self) -> None:
        self.tests = 0
        self.marked: Counter[tuple[str, ...]] = Counter()

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        """Count the collected tests and their markers."""
        self.tests = len(session.items)
        for item in session.items:
            checks = conformance_sweep.expected_checks(item)
            if checks is not None:
                by_number = sorted(checks, key=lambda check: (len(check), check))
                self.marked[tuple(by_number)] += 1


def phase_files() -> list[str]:
    """The test files of the phase's migrate steps, relative to the repo root."""
    state = yaml.safe_load(_STATE.read_text(encoding="utf-8"))
    steps = state["phases"][_PHASE]["steps"]
    return [
        file for step in steps if step["kind"] == "migrate" for file in step["files"]
    ]


def count_markers(files: list[str]) -> MarkerCount | None:
    """Collect `files` and count their markers; None when collection fails."""
    count = MarkerCount()
    output = io.StringIO()
    arguments = [str(_REPO_ROOT / file) for file in files]
    arguments += [f"--rootdir={_REPO_ROOT}", "--collect-only", "-q"]
    with contextlib.redirect_stdout(output):
        code = pytest.main(arguments, plugins=[count])
    if code != pytest.ExitCode.OK:
        print(output.getvalue())
        return None
    return count


def main() -> int:
    files = phase_files()
    outside = getattr(conformance_sweep, "_OUTSIDE", frozenset()) & set(files)
    if outside:
        print(f"FAILED: the sweep does not judge {sorted(outside)}")
        return 1
    print(f"{len(files)} files, all judged by the sweep")

    count = count_markers(files)
    if count is None:
        print("FAILED: the files could not be collected")
        return 1
    print(f"{count.marked.total()} of {count.tests} tests marked nonconformant_emit:")
    for checks, tests in sorted(count.marked.items()):
        print(f"  {', '.join(checks)}: {tests}")

    run = subprocess.run(
        [sys.executable, "-m", "pytest", *files, "-q", "-n", "4"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = (run.stdout.strip() or run.stderr.strip()).splitlines()
    for line in lines:
        if line.startswith(("FAILED", "ERROR")):
            print(line)
    print(f"pytest: {lines[-1]}")
    if run.returncode != 0:
        print("FAILED")
        return 1
    print("SUCCESS: every emit is conformant, or its test names the checks it breaks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
