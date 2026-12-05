#!/usr/bin/env python
"""
Demo: the real-emit kit's two self-tests, every case and every mutant's verdict.

Runs, from the forge checkout root, the kit's output-side self-test
(`selftest_outputs.sh`: counts, order, integrity, profile and the expected-empty
allowlist on the recipe world and the spanning fixture) and its run-side
self-test (`selftest_runs.sh`: config generation, stream runs, playback seek,
the headless mixer and the peaks table). Each self-test prints one verdict line
per setup step, case and mutant -- `PASS:` / `FAIL:` for a case, `KILLED:` /
`SURVIVED:` for a mutant -- and exits with its failures plus its survivors. The
demo prints every verdict line grouped by script, then each self-test's tally.

Success: both self-tests exist, exit 0, report no FAIL and no SURVIVED line, and
kill at least one mutant each. A missing self-test fails the demo by name. No
real emit is opened: the kit's self-tests meet only synthetic emits.

Sprint: stream-recipes-and-fixtures
Phase: 4

Run from the worktree root (the demos/ directory of this sprint):
    uv run python <sprint>/demos/phase_4_real_emit_kit.py
"""

from __future__ import annotations

import subprocess
from collections import defaultdict
from pathlib import Path

KIT = Path.home() / ".claude/handoffs/streaming-mixer-and-stream-playback/real-emit"
REPO_ROOT = Path(__file__).resolve().parents[4]
SELF_TESTS = ("selftest_outputs.sh", "selftest_runs.sh")
SELF_TEST_TIMEOUT_S = 1800
VERDICTS = ("PASS:", "FAIL:", "KILLED:", "SURVIVED:")
BAD_VERDICTS = ("FAIL:", "SURVIVED:")


def verdict_lines(output: str) -> list[str]:
    """The self-test's verdict lines, in print order."""
    return [line for line in output.splitlines() if line.startswith(VERDICTS)]


def subject(line: str) -> str:
    """What a verdict line judges: its first word after the verdict (the script,
    or `setup:`)."""
    return line.split(maxsplit=2)[1]


def run_self_test(name: str) -> tuple[int, list[str]]:
    """Run one self-test from the forge checkout root: (exit code, verdict lines)."""
    proc = subprocess.run(
        ["timeout", str(SELF_TEST_TIMEOUT_S), "bash", str(KIT / name)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, verdict_lines(proc.stdout + proc.stderr)


def report(name: str, rc: int, lines: list[str]) -> bool:
    """Print one self-test's verdicts grouped by script; True when it held."""
    grouped: dict[str, list[str]] = defaultdict(list)
    for line in lines:
        grouped[subject(line)].append(line)
    print(f"\n=== {name} (exit {rc})")
    for script, script_lines in grouped.items():
        print(f"  {script}")
        for line in script_lines:
            print(f"    {line}")
    counts = {v: sum(line.startswith(v) for line in lines) for v in VERDICTS}
    print(
        f"  cases passed {counts['PASS:']}, failed {counts['FAIL:']};"
        f" mutants KILLED {counts['KILLED:']}, SURVIVED {counts['SURVIVED:']}"
    )
    bad = sum(counts[v] for v in BAD_VERDICTS)
    return rc == 0 and bad == 0 and counts["KILLED:"] > 0 and counts["PASS:"] > 0


def main() -> int:
    held = True
    for name in SELF_TESTS:
        if not (KIT / name).is_file():
            print(f"\n=== {name}\n  FAILURE: {KIT / name} is missing")
            held = False
            continue
        rc, lines = run_self_test(name)
        held = report(name, rc, lines) and held
    if not held:
        print("\nFAILURE: a self-test is missing, failed a case, or a mutant survived")
        return 1
    print("\nSUCCESS: both self-tests pass every case and kill every mutant")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
