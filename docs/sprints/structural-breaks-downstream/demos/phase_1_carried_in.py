#!/usr/bin/env python
"""
Demo: carried in, and the identity baseline.

1. The retired-names guard fails on a scratch copy of `src` and `tests` with
   one retired token planted (its failure names the planted file and line),
   and passes on the tree.
2. The identity harness, run twice, compares equal to the committed baseline
   both times (determinism).
3. The identity baseline was captured on untouched source:
   `git diff <baseline_sha> <baseline commit> -- src` is empty, where the
   baseline commit is the one that added `demos/identity_baseline.json`.

Exits non-zero on any step that does not hold.

Sprint: structural-breaks-downstream
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/structural-breaks-downstream/demos/phase_1_carried_in.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
_SPRINT_DIR = _REPO_ROOT / "docs" / "sprints" / "structural-breaks-downstream"
_GUARD = Path("tests") / "test_retired_format13_names.py"
_PLANTED = Path("tests") / "reader" / "test_planted_retired_name.py"
_TIMEOUT_SECONDS = 300


def _run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run `command` in `cwd`, capturing its output."""
    return subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )


def _guard(root: Path) -> subprocess.CompletedProcess[str]:
    """The retired-names guard's tree scan, run against `root`'s copy."""
    return _run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{root / _GUARD}::test_no_retired_format13_name_under_src_or_tests",
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(root),
        ],
        root,
    )


def guard_fails_on_planted() -> bool:
    """The guard fails on a scratch copy with `oncall` planted, naming the
    planted file and line."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        ignore = shutil.ignore_patterns("__pycache__")
        for tree in ("src", "tests"):
            shutil.copytree(_REPO_ROOT / tree, root / tree, ignore=ignore)
        (root / _PLANTED).write_text('ROSTER = "oncall"\n', encoding="utf-8")
        result = _guard(root)
    expected_hit = f"{_PLANTED}:1: oncall"
    print(f"  planted copy: exit {result.returncode}")
    print(f"  names the planted line ({expected_hit}): {expected_hit in result.stdout}")
    return result.returncode == 1 and expected_hit in result.stdout


def guard_passes_on_tree() -> bool:
    """The guard passes on the worktree."""
    result = _guard(_REPO_ROOT)
    print(f"  tree: exit {result.returncode}")
    return result.returncode == 0


def harness_compares_equal_twice() -> bool:
    """Two identity-harness compares both equal the baseline."""
    harness = _SPRINT_DIR / "demos" / "identity_harness.py"
    passed = True
    for attempt in (1, 2):
        result = _run([sys.executable, str(harness), "compare"], _REPO_ROOT)
        print(f"  compare {attempt}: exit {result.returncode}")
        for line in result.stdout.splitlines():
            print(f"    {line}")
        passed = passed and result.returncode == 0
    return passed


def baseline_captured_on_untouched_src() -> bool:
    """`git diff <baseline_sha> <commit adding the baseline> -- src` is empty."""
    state = yaml.safe_load((_SPRINT_DIR / "state.yaml").read_text(encoding="utf-8"))
    baseline_sha: str = state["baseline_sha"]
    baseline_file = _SPRINT_DIR / "demos" / "identity_baseline.json"
    added = _run(
        ["git", "log", "--diff-filter=A", "--format=%H", "--", str(baseline_file)],
        _REPO_ROOT,
    )
    added_sha = added.stdout.strip()
    print(f"  baseline_sha: {baseline_sha}")
    print(f"  identity_baseline.json added in: {added_sha or 'not found'}")
    if added.returncode != 0 or len(added_sha.split()) != 1:
        return False
    result = _run(
        ["git", "diff", "--stat", baseline_sha, added_sha, "--", "src"], _REPO_ROOT
    )
    print(
        f"  git diff {baseline_sha[:7]} {added_sha[:7]} -- src:"
        f" {result.stdout.strip() or 'empty'}"
    )
    return result.returncode == 0 and result.stdout == ""


def main() -> int:
    steps = (
        (
            "1a. retired-names guard fails on a planted copy",
            guard_fails_on_planted,
        ),
        ("1b. retired-names guard passes on the tree", guard_passes_on_tree),
        ("2. identity harness compares equal, twice", harness_compares_equal_twice),
        (
            "3. identity baseline captured on untouched src",
            baseline_captured_on_untouched_src,
        ),
    )
    failed = []
    for title, step in steps:
        print(title)
        if not step():
            failed.append(title)
    if failed:
        print(f"FAIL: {', '.join(failed)}")
        return 1
    print(
        "SUCCESS: guard proven to fail and pass; harness deterministic;"
        " baseline captured on untouched src"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
