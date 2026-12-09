#!/usr/bin/env python
"""
Demo: the conformance sweep over playback's emits.

Builds two emits in a temp dir — the spanning fixture (conformant) and the same
fixture with its `history` emptied (seedless: no creation seed backs a tracked
cell) — and prints the sweep's verdict on each through `failing_checks`. Then
runs `uv run pytest tests/playback -q`, where every test carries
`conformant_emits`, prints pytest's summary line, and counts the
`nonconformant_emit` markers under `tests/playback` with their check sets.
Exit 0 only when that pytest run passes.

Sprint: shaped-state-and-fixtures
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/shaped-state-and-fixtures/demos/
        phase_3_conformance_sweep.py
"""

from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.conformant import failing_checks  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

_PLAYBACK = _REPO_ROOT / "tests" / "playback"
_PYTEST_LIMIT_S = 900


def verdict(emit_dir: Path) -> str:
    """The sweep's verdict on one emit: conformant, or the checks it fails."""
    checks = failing_checks(emit_dir)
    if not checks:
        return "conformant"
    return "fails " + ", ".join(sorted(checks, key=lambda check: int(check[1:])))


def marker_check_sets(test_dir: Path) -> Counter[tuple[str, ...]]:
    """Count the `nonconformant_emit` markers in `test_dir`'s test files by the
    check set each names — one per marker definition in source (a module-level
    constant applied to several tests counts once)."""
    counts: Counter[tuple[str, ...]] = Counter()
    for path in sorted(test_dir.glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "nonconformant_emit"
            ):
                continue
            checks = next(kw.value for kw in node.keywords if kw.arg == "checks")
            counts[tuple(sorted(ast.literal_eval(_check_literal(checks, path))))] += 1
    return counts


def _check_literal(checks: ast.expr, path: Path) -> ast.expr:
    """The literal a marker's `checks=` names: a `frozenset(...)` / `set(...)`
    call unwrapped to its one argument, or a bare set/tuple literal."""
    if (
        isinstance(checks, ast.Call)
        and isinstance(checks.func, ast.Name)
        and checks.func.id in ("frozenset", "set")
        and len(checks.args) == 1
        and not checks.keywords
    ):
        checks = checks.args[0]
    if not isinstance(checks, (ast.Set, ast.Tuple)):
        raise ValueError(
            f"{path.name}:{checks.lineno}: nonconformant_emit checks= is not a "
            f"set/tuple literal: {ast.unparse(checks)}"
        )
    return checks


def run_playback_suite() -> bool:
    """Run tests/playback, print pytest's summary line; True when it passes."""
    done = subprocess.run(
        ["uv", "run", "pytest", "tests/playback", "-q"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_PYTEST_LIMIT_S,
        check=False,
    )
    lines = done.stdout.strip().splitlines()
    print(f"pytest tests/playback: {lines[-1] if lines else '(no output)'}")
    return done.returncode == 0


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        conformant = Path(tmp) / "conformant"
        seedless = Path(tmp) / "seedless"
        for emit_dir in (conformant, seedless):
            emit_dir.mkdir()
            write_spanning(emit_dir, None)
        with duckdb.connect(str(seedless / "run.duckdb")) as conn:
            conn.execute("DELETE FROM history")
        print(f"spanning fixture:            {verdict(conformant)}")
        print(f"spanning, history emptied:   {verdict(seedless)}")

    passed = run_playback_suite()
    markers = marker_check_sets(_PLAYBACK)
    print(f"nonconformant_emit markers in tests/playback: {sum(markers.values())}")
    for checks, count in sorted(markers.items()):
        print(f"  {count} x checks={{{', '.join(checks)}}}")
    if not passed:
        print("FAIL: tests/playback does not pass under the sweep")
        return 1
    print("SUCCESS: every playback emit is conformant or a named negative fixture")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
