#!/usr/bin/env python
"""
Demo: the real-emit kit (spec decisions 13 and 14), built outside the repo under
`~/.claude/handoffs/corrupters/real-emit/`.

1. The self-test. Runs the kit's `selftest.sh`: every script of the kit on forge's own
   fixtures (the conformance spanning fixture, the bed world, sprint 4's marked bed
   bundles), each with a mutant killed. Prints each script's verdict line, each
   KILLED (or SURVIVED) mutant, the run time, and the closing `SELFTEST OK`.
2. The load check. Runs the kit's `check_configs.py` on every real config against the
   two real sidecars of composite 5f64ab82 (security-logs: its corrupt, structural and
   stream configs and the earlier docs' configs; nhs: its corrupt config). It reads
   each emit's `base.json` only -- no `run.duckdb` is opened, no row is read -- and
   prints each config's verdict.

Exits non-zero when the self-test does not print `SELFTEST OK` or any config fails
its load check. The real emits are read only, and only their `base.json`.

Sprint: fold-bed-world-recipes
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/fold-bed-world-recipes/demos/phase_5_kit.py
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
_KIT = Path.home() / ".claude" / "handoffs" / "corrupters" / "real-emit"
_EMITS = Path.home() / ".cache" / "forge-control" / "emits" / "5f64ab82"
_SELFTEST_TIMEOUT_S = 1500
_CHECK_TIMEOUT_S = 300

_REAL_CHECKS: dict[str, list[Path]] = {
    "security-logs": sorted((_KIT / "configs" / "security-logs").glob("*.yaml"))
    + sorted((_KIT / "configs" / "earlier").glob("*.yaml")),
    "nhs": sorted((_KIT / "configs" / "nhs").glob("*.yaml")),
}
"""Per real world: every real config the kit runs on it."""

_SELFTEST_MARKERS = ("KILLED:", "SURVIVED:", "selftest:", "SELFTEST")
"""Self-test lines the demo prints: mutants, the run line, the closing verdict."""


def _selftest() -> bool:
    """Run selftest.sh; print each script's verdict and each mutant.

    Returns:
        True when it printed SELFTEST OK.
    """
    print(
        "== 1. selftest.sh (every kit script on forge's fixtures, each with a mutant)"
    )
    started = time.monotonic()
    result = subprocess.run(
        ["bash", str(_KIT / "selftest.sh")],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_SELFTEST_TIMEOUT_S,
        check=False,
    )
    lines = result.stdout.splitlines()
    verdicts = [
        line
        for line in lines
        if line.split(":", 1)[0].isidentifier()
        and (": PASS (" in line or ": FAIL (" in line)
    ]
    for line in lines:
        if line.startswith(_SELFTEST_MARKERS) or line.startswith("FAIL:"):
            print(f"  {line}")
    print("  -- script verdicts")
    for line in verdicts:
        print(f"  {line}")
    print(f"  (rc={result.returncode}, {time.monotonic() - started:.0f} s)")
    return result.returncode == 0 and "SELFTEST OK" in lines


def _load_check(world: str, configs: list[Path]) -> bool:
    """check_configs.py on one real sidecar; print each config's verdict."""
    emit = _EMITS / world / "bundle"
    print(f"== 2. check_configs.py {world}: {len(configs)} configs, {emit}/base.json")
    result = subprocess.run(
        [
            "uv",
            "run",
            "python",
            str(_KIT / "check_configs.py"),
            str(emit),
            *map(str, configs),
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_CHECK_TIMEOUT_S,
        check=False,
    )
    for line in result.stdout.splitlines():
        if line.startswith(("ok ", "FAIL:", "check_configs:")):
            print(f"  {line.replace(str(_KIT) + '/', '')}")
    if result.returncode != 0 and result.stderr:
        print(result.stderr[-2000:])
    return result.returncode == 0


def main() -> int:
    ok = _selftest()
    for world, configs in _REAL_CHECKS.items():
        ok = _load_check(world, configs) and ok
    if ok:
        print(
            "SUCCESS: SELFTEST OK, and every real config loads against its real sidecar"
        )
        return 0
    print("FAILURE: see the lines above")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
