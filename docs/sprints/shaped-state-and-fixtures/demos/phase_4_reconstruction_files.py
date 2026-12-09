#!/usr/bin/env python
"""
Demo: the four reconstruction files under the conformance sweep.

Runs `tests/derivations/test_state_at.py`, `test_state_at_end.py`,
`test_truncated_records.py` and `tests/exporters/dimensional/test_windowing.py`
under the sweep, prints pytest's summary line, then for each file whether it sets
`pytestmark = pytest.mark.conformant_emits` and every `nonconformant_emit`
marker in it with the checks and reason it names. Exit 0 only when that pytest
run passes and all four files carry the sweep's marker (unmarked, a passing run
proves nothing about their emits).

Sprint: shaped-state-and-fixtures
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/shaped-state-and-fixtures/demos/
        phase_4_reconstruction_files.py
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from phase_3_conformance_sweep import _check_literal  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[4]
_FILES = (
    "tests/derivations/test_state_at.py",
    "tests/derivations/test_state_at_end.py",
    "tests/derivations/test_truncated_records.py",
    "tests/exporters/dimensional/test_windowing.py",
)
_PYTEST_LIMIT_S = 900


def run_files() -> bool:
    """Run the four files, print pytest's summary line; True when it passes."""
    done = subprocess.run(
        ["uv", "run", "pytest", *_FILES, "-q"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_PYTEST_LIMIT_S,
        check=False,
    )
    lines = done.stdout.strip().splitlines()
    print(f"pytest (the four files): {lines[-1] if lines else '(no output)'}")
    return done.returncode == 0


def is_swept(relpath: str) -> bool:
    """Whether the file sets `pytestmark` to (a list holding)
    `pytest.mark.conformant_emits`."""
    tree = ast.parse((_REPO_ROOT / relpath).read_text(encoding="utf-8"))
    return any(
        isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "pytestmark"
            for target in node.targets
        )
        and any(
            isinstance(sub, ast.Attribute) and sub.attr == "conformant_emits"
            for sub in ast.walk(node.value)
        )
        for node in tree.body
    )


def print_markers(relpath: str) -> int:
    """Print each `nonconformant_emit` marker in one file with its checks and
    reason; return how many it names."""
    path = _REPO_ROOT / relpath
    count = 0
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "nonconformant_emit"
        ):
            continue
        keywords = {kw.arg: kw.value for kw in node.keywords}
        checks = sorted(ast.literal_eval(_check_literal(keywords["checks"], path)))
        reason = ast.literal_eval(keywords["reason"])
        print(f"  {path.name}:{node.lineno} checks={{{', '.join(checks)}}}")
        print(f"    reason: {reason}")
        count += 1
    return count


def main() -> int:
    passed = run_files()
    for relpath in _FILES:
        swept = is_swept(relpath)
        passed = passed and swept
        print(f"{relpath}: {'swept' if swept else 'NOT marked conformant_emits'}")
        if not print_markers(relpath):
            print("  no nonconformant_emit marker")
    if not passed:
        print("FAIL: the four reconstruction files do not pass under the sweep")
        return 1
    print("SUCCESS: every emit the four files build is conformant or a named negative")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
