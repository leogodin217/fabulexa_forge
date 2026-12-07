#!/usr/bin/env python
"""
Demo: the identity baseline, captured on untouched `src` (claim 37's evidence).

1. `src` is untouched: `git diff HEAD -- src` and `git status -- src` are empty.
2. The identity harness captures a baseline to a scratch file (never the
   tracked `identity_baseline.json`, which later phases extend).
3. The fold-identity test passes: every (world, kind, projection) fold output
   equals its golden under `tests/derivations/golden/fold_identity/`.
4. The identity harness's `compare` equals the scratch baseline just captured
   (a second run: deterministic; any difference fails, none is named).

Exits non-zero on any step that does not hold.

Sprint: fold-bed-world-recipes
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/fold-bed-world-recipes/demos/phase_1_identity_baseline.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
_HARNESS = Path(__file__).resolve().parent / "identity_harness.py"
_FOLD_IDENTITY_TEST = Path("tests") / "derivations" / "test_fold_identity.py"
_TIMEOUT_SECONDS = 600


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run `command` from the repo root, capturing its output."""
    return subprocess.run(
        command,
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )


def last_line(result: subprocess.CompletedProcess[str]) -> str:
    """The last non-empty line of `result`'s stdout."""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def step(title: str, result: subprocess.CompletedProcess[str]) -> bool:
    """Print `title` with `result`'s outcome; True when it exited 0."""
    print(f"[{'ok' if result.returncode == 0 else 'FAIL'}] {title}")
    for line in result.stdout.splitlines()[-4:]:
        print(f"      {line}")
    if result.returncode != 0:
        print(result.stderr[-2000:])
    return result.returncode == 0


def src_untouched() -> bool:
    """Whether `src` has no change against HEAD, staged, unstaged or untracked."""
    diff = run(["git", "diff", "HEAD", "--stat", "--", "src"])
    status = run(["git", "status", "--porcelain", "--", "src"])
    clean = not diff.stdout.strip() and not status.stdout.strip()
    print(f"[{'ok' if clean else 'FAIL'}] src untouched against HEAD")
    if not clean:
        print(diff.stdout + status.stdout)
    return clean


def main() -> int:
    if not src_untouched():
        return 1
    with tempfile.TemporaryDirectory() as scratch:
        baseline = Path(scratch) / "identity_baseline.json"
        captured = run(
            [sys.executable, str(_HARNESS), "capture", "--baseline", str(baseline)]
        )
        if not step("identity harness: capture (scratch baseline)", captured):
            return 1
        fold_test = run(
            [sys.executable, "-m", "pytest", str(_FOLD_IDENTITY_TEST), "-q"]
        )
        if not step("fold-identity goldens: equal", fold_test):
            return 1
        compared = run(
            [sys.executable, str(_HARNESS), "compare", "--baseline", str(baseline)]
        )
        if not step("identity harness: compare", compared):
            return 1
    harness_verdict = compared.stdout.splitlines()[-2]
    print(f"SUCCESS: {last_line(fold_test)}; harness {harness_verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
