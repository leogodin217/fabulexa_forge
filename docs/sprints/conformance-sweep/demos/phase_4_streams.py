#!/usr/bin/env python
"""
Demo: the streaming suite is clean, and a new test file is covered with no set-up.

Writes a new test file holding one conformant and one seedless emit, with no marker,
conftest or list entry, and runs it: the first passes, the second fails naming its
checks. Then runs the phase's streaming files under the sweep, as the other suite
demos do. Exit 0 only when both behave.

Sprint: conformance-sweep
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/conformance-sweep/demos/phase_4_streams.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

from judged_suites import run_suites

_REPO_ROOT = Path(__file__).resolve().parents[4]

_NEW_TEST_FILE = """
import pytest
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit


@pytest.mark.parametrize("seeded", [True, False], ids=["seeded", "seedless"])
def test_new(tmp_path, seeded):
    room = {**structural_row("r1", 0, 0, 0, "listed", None), "prop__status": "open"}
    seeds = [history_row("room", "r1", "status", 0, "open")]
    write_emit(
        tmp_path,
        types=(
            TypeDecl(
                name="room",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__status",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ),
            ),
        ),
        rows={"records__room": [room], "history": seeds if seeded else []},
    )
"""


def new_file_is_covered() -> bool:
    """Run a new test file in the suite; True when only its seedless emit fails."""
    with tempfile.TemporaryDirectory(dir=_REPO_ROOT / "tests") as directory:
        test_file = Path(directory) / "test_new_file.py"
        test_file.write_text(_NEW_TEST_FILE, encoding="utf-8")
        run = subprocess.run(
            [sys.executable, "-m", "pytest", str(test_file), "-q", "-n", "0"],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
    for line in run.stdout.splitlines():
        if line.startswith(("E   ", "FAILED")) or "passed" in line:
            print(f"  {line[:150]}")
    return (
        "1 failed, 1 passed" in run.stdout
        and "C13: " in run.stdout
        and "test_new[seedless]" in run.stdout
    )


def main() -> int:
    print("a new test file, with no set-up:")
    if not new_file_is_covered():
        print("FAILED: the sweep did not judge the new file")
        return 1
    return run_suites(4)


if __name__ == "__main__":
    raise SystemExit(main())
