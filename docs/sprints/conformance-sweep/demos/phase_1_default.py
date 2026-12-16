#!/usr/bin/env python
"""
Demo: the conformance sweep judges a new test file with no set-up.

Writes one test file in a temp dir, with no marker and no conftest, and runs it
under the sweep plugin. Prints the sweep's verdict on a conformant emit, a seedless
one (no creation seed), the same seedless one written with `defect=`, and one the
reader refuses to open; then the number of validations three equal emits take.
Exit 0 only when each is as expected.

Sprint: conformance-sweep
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/conformance-sweep/demos/phase_1_default.py
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support import conformance_sweep  # noqa: E402

_TEST_FILE = """
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    Defect, OriginDecl, TypeDecl, prop_column, write_emit
)

_ROOM = TypeDecl(
    name="room",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
        ),
    ),
)


def write_room(dest, status, seeded=True, defect=None):
    seed = history_row("room", "r1", "status", 0, status)
    row = {**structural_row("r1", 0, 0, 0, "listed", None), "prop__status": status}
    write_emit(
        dest,
        types=[_ROOM],
        rows={"records__room": [row], "history": [seed] if seeded else []},
        defect=defect,
    )


def test_conformant(tmp_path):
    write_room(tmp_path, "open")


def test_seedless(tmp_path):
    write_room(tmp_path, "open", seeded=False)


def test_defect(tmp_path):
    write_room(tmp_path, "open", seeded=False, defect=Defect("no creation seed"))


def test_unreadable(tmp_path):
    write_room(tmp_path, "open")
    (tmp_path / "run.duckdb").write_text("not a database")


def test_three_equal(tmp_path_factory):
    for _ in range(3):
        write_room(tmp_path_factory.mktemp("equal"), "closed")
"""

_EXPECTED: dict[str, tuple[str, ...]] = {
    "test_conformant": (),
    "test_seedless": ("C11", "C13"),
    "test_defect": (),
    "test_unreadable": ("unreadable",),
    "test_three_equal": (),
}
"""Test -> the ids its failure names; none for a test that passes."""


class SweepLog:
    """Each test's failure text, and the emit directories validated."""

    def __init__(self) -> None:
        self.failures: dict[str, str | None] = {}
        self.validated: list[Path] = []
        self._validate = conformance_sweep.failing_checks

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Keep the outcome of a test's call, or of a phase that failed."""
        if report.when == "call" or report.failed:
            name = report.nodeid.rpartition("::")[2]
            self.failures[name] = report.longreprtext if report.failed else None

    def failing_checks(self, emit_dir: Path) -> set[str]:
        """Validate, and note it."""
        self.validated.append(emit_dir)
        return self._validate(emit_dir)


def run_under_sweep(directory: Path) -> SweepLog:
    """Run the test file in `directory` under the sweep plugin."""
    test_file = directory / "test_new_file.py"
    test_file.write_text(_TEST_FILE, encoding="utf-8")
    log = SweepLog()
    arguments = [str(test_file), f"--rootdir={directory}", f"--confcutdir={directory}"]
    arguments += [f"--basetemp={directory / 'emits'}", "-p", "no:cacheprovider"]
    arguments += ["-p", "_support.conformance_sweep", "-c", "/dev/null"]
    with (
        patch.object(conformance_sweep, "failing_checks", log.failing_checks),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        pytest.main(arguments, plugins=[log])
    return log


def verdict_holds(failure: str | None, ids: tuple[str, ...]) -> bool:
    """Whether a test passed when no id is expected, or failed naming each."""
    if failure is None or not ids:
        return failure is None and not ids
    return all(f"{check_id}: " in failure for check_id in ids)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        log = run_under_sweep(Path(tmp).resolve())
    if set(log.failures) != set(_EXPECTED):
        print(f"FAILED: the run reported {sorted(log.failures)}")
        return 1
    ok = True
    for name, ids in _EXPECTED.items():
        failure = log.failures[name]
        holds = verdict_holds(failure, ids)
        ok = ok and holds
        verdict = "passes" if failure is None else f"fails ({', '.join(ids)})"
        print(f"{name}: {verdict}{'' if holds else '  <- NOT AS EXPECTED'}")
        if failure is not None and not holds:
            print(failure)
    equal = [emit for emit in log.validated if emit.name.startswith("equal")]
    print(f"three equal emits: {len(equal)} validation(s)")
    if not ok or len(equal) != 1:
        print("FAILED")
        return 1
    print("SUCCESS: a new test file is swept with no set-up")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
