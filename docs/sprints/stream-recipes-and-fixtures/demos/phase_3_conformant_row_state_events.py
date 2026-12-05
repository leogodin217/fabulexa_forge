#!/usr/bin/env python
"""
Demo: every row-state-events emit conforms, except the pinned same-instant ties.

Writes a pytest plugin to a temporary directory, then runs
`tests/derivations/test_row_state_events.py` in a subprocess under it. The
plugin wraps `_support.sidecar_builder.write_emit` (in every module that
imported it by name) and records, per emit written, the test that wrote it and
`failing_checks` of the written emit. The demo prints the emits grouped by
failing-check set.

Success: the test file passes, and every emit is conformant except the two
same-instant-tie emits (one per tie test, the write order whose records cell
differs from C6's tie-break), whose failing-check sets equal the sets their
tests pin.

Sprint: stream-recipes-and-fixtures
Phase: 3

Run from the worktree root (the demos/ directory of this sprint):
    uv run python <sprint>/demos/phase_3_conformant_row_state_events.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

TEST_FILE = "tests/derivations/test_row_state_events.py"

TIE_PINS: dict[str, tuple[frozenset[str], ...]] = {
    "test_least_value_wins_independent_of_write_order": (
        frozenset({"C6"}),
        frozenset(),
    ),
    "test_value_beats_null_at_the_same_instant": (frozenset(), frozenset({"C6"})),
}
"""The tie tests' names -> the failing-check set each pins, per emit in write order."""

PLUGIN = '''
"""Record failing_checks for every emit written through write_emit."""

import json
import os
import sys

import _support.sidecar_builder as builder
from _support.conformant import failing_checks

_ORIGINAL = builder.write_emit
_RECORDS = []
_CURRENT = {"test": None}


def _recording_write_emit(dest, *args, **kwargs):
    result = _ORIGINAL(dest, *args, **kwargs)
    _RECORDS.append(
        {"test": _CURRENT["test"], "failing": sorted(failing_checks(dest))}
    )
    return result


def pytest_collection_finish(session):
    for module in list(sys.modules.values()):
        if getattr(module, "write_emit", None) is _ORIGINAL:
            module.write_emit = _recording_write_emit


def pytest_runtest_setup(item):
    _CURRENT["test"] = item.name


def pytest_sessionfinish(session, exitstatus):
    with open(os.environ["PHASE3_EMIT_LOG"], "w") as handle:
        json.dump(_RECORDS, handle)
'''


class EmitRecord(NamedTuple):
    """One emit the test file wrote: the writing test and its failing checks."""

    test: str
    failing: frozenset[str]


def run_under_plugin(workdir: Path) -> tuple[int, list[EmitRecord]]:
    """Run the test file under the recording plugin; (exit code, emit records)."""
    (workdir / "phase3_emit_probe.py").write_text(PLUGIN)
    log = workdir / "emits.json"
    env = {
        **os.environ,
        "PHASE3_EMIT_LOG": str(log),
        "PYTHONPATH": os.pathsep.join([str(workdir), str(Path.cwd() / "tests")]),
    }
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", TEST_FILE, "-q", "-p", "phase3_emit_probe"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    print(completed.stdout.strip().splitlines()[-1])
    records = [
        EmitRecord(entry["test"], frozenset(entry["failing"]))
        for entry in json.loads(log.read_text())
    ]
    return completed.returncode, records


def group_by_failing(records: list[EmitRecord]) -> dict[frozenset[str], list[str]]:
    """Emits grouped by their failing-check set: set -> writing tests."""
    groups: dict[frozenset[str], list[str]] = defaultdict(list)
    for record in records:
        groups[record.failing].append(record.test)
    return groups


def unexpected_emits(records: list[EmitRecord]) -> list[str]:
    """Each test whose emits' failing sets differ from conformant or its tie pins."""
    per_test: dict[str, list[frozenset[str]]] = defaultdict(list)
    for record in records:
        per_test[record.test].append(record.failing)
    problems = []
    for test, actual in per_test.items():
        expected = list(TIE_PINS.get(test, (frozenset(),) * len(actual)))
        if actual != expected:
            problems.append(f"{test}: fails {actual}, expected {expected}")
    return problems


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        exit_code, records = run_under_plugin(Path(tmp))
    for failing, tests in sorted(
        group_by_failing(records).items(), key=lambda item: sorted(item[0])
    ):
        label = ", ".join(sorted(failing)) or "conformant"
        print(f"\n[{label}] {len(tests)} emit(s)")
        for test in tests:
            print(f"  {test}")
    problems = unexpected_emits(records)
    for problem in problems:
        print(f"UNEXPECTED: {problem}")
    pinned = sum(1 for record in records if record.failing)
    seen_ties = {record.test for record in records} & TIE_PINS.keys()
    if exit_code != 0 or problems or seen_ties != TIE_PINS.keys():
        print("FAILURE: see above")
        return 1
    print(
        f"\nSUCCESS: {len(records)} emits; {len(records) - pinned} conformant, "
        f"{pinned} pinned same-instant-tie emits fail exactly their pinned sets"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
