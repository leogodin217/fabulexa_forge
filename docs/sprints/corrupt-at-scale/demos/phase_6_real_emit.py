#!/usr/bin/env python
"""
Demo: the corrupter measured on the real security-logs emit.

Runs the measurement kit's self-test (`~/.claude/handoffs/corrupters/measure/
selftest.sh`, which takes `gate --exclusive` itself for every forge call) and prints
its verdicts: each check's PASS/FAIL, each mutant's KILLED/SURVIVED and the final
SELFTEST line. Then prints what the real runs left under
`~/.cache/forge-control/doc6-s1/`: `results.tsv` (config, rc, wall s, peak kB,
peak GiB, bound status, THP setting), each run's out dir and the count-50 identity
verdict against the triage's kept output -- or "not run yet" for each one absent.

Exits non-zero when the self-test fails.

Sprint: corrupt-at-scale
Phase: 6

Run from the worktree root:
    uv run python docs/sprints/corrupt-at-scale/demos/phase_6_real_emit.py
"""

from __future__ import annotations

import subprocess
from pathlib import Path

SELFTEST = Path.home() / ".claude/handoffs/corrupters/measure/selftest.sh"
SELFTEST_TIMEOUT_S = 3600
REAL_RUNS = Path.home() / ".cache/forge-control/doc6-s1"
RUN_NAMES = ("drop_1pct", "count50", "every_op_1pct")
VERDICT_PREFIXES = ("PASS:", "FAIL:", "KILLED:", "SURVIVED:", "SELFTEST", "wall time:")


def run_selftest() -> tuple[int, str]:
    """Run the kit's self-test under `timeout`; return its exit code and output."""
    completed = subprocess.run(
        ["timeout", str(SELFTEST_TIMEOUT_S), str(SELFTEST)],
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.returncode, completed.stdout + completed.stderr


def verdict_lines(output: str) -> list[str]:
    """The self-test's check, mutant and summary lines, in order."""
    return [line for line in output.splitlines() if line.startswith(VERDICT_PREFIXES)]


def selftest_passed(returncode: int, verdicts: list[str]) -> bool:
    """The self-test passed: exit 0 and its last verdict is `SELFTEST OK`."""
    return returncode == 0 and bool(verdicts) and verdicts[-1] == "SELFTEST OK"


def describe_file(path: Path) -> str:
    """The file's contents, or "not run yet" when it is absent."""
    if not path.is_file():
        return f"{path}: not run yet"
    return f"{path}:\n{path.read_text().rstrip()}"


def describe_out_dir(path: Path) -> str:
    """The out dir's files with their sizes, or "not run yet" when it is absent."""
    if not path.is_dir():
        return f"{path}: not run yet"
    entries = [
        f"  {entry.name:<20}{entry.stat().st_size:>16,} bytes"
        for entry in sorted(path.iterdir())
        if entry.is_file()
    ]
    return "\n".join([f"{path}:", *entries])


def main() -> int:
    print(f"--- self-test: {SELFTEST} ---")
    returncode, output = run_selftest()
    verdicts = verdict_lines(output)
    for line in verdicts:
        print(line)
    passed = selftest_passed(returncode, verdicts)
    if not passed:
        print(output)

    print("--- real runs ---")
    print(describe_file(REAL_RUNS / "results.tsv"))
    for name in RUN_NAMES:
        print(describe_out_dir(REAL_RUNS / name))
    print(describe_file(REAL_RUNS / "compare_count50.txt"))

    if not passed:
        print(f"FAIL: the self-test exited {returncode}")
        return 1
    print("SUCCESS: the self-test passed, every mutant killed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
