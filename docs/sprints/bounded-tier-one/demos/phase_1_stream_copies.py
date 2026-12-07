#!/usr/bin/env python
"""
Demo: the stream head's copy-sort measurement kit, proven on synthetic copies.

Runs the kit's self-test (~/.claude/handoffs/playback/measure/selftest.sh): the
`stream` and `stream-seek` calls on two synthetic duplicated emits, each measured
through `gate --exclusive` under time -v with THP recorded, expect.py's
per-record counts, the bound statuses, and its three mutants killed. Prints the
self-test's verdicts, then its results.tsv, then the kit's results.tsv (the real
runs on security-logs, once the orchestrator has made them).

Sprint: bounded-tier-one
Phase: 1

Run from the worktree root (the self-test waits on the gate; allow ~20 min):
    uv run python docs/sprints/bounded-tier-one/demos/phase_1_stream_copies.py
"""

from __future__ import annotations

import subprocess
from pathlib import Path

KIT = Path.home() / ".claude/handoffs/playback/measure"
SELFTEST_TIMEOUT_S = 1200
VERDICTS = (
    "PASS:",
    "FAIL:",
    "KILLED:",
    "SURVIVED:",
    "SELFTEST",
    "selftest run dir:",
    "wall time:",
)


def run_selftest() -> tuple[int, list[str]]:
    """Run selftest.sh under its timeout; its exit code and output lines."""
    proc = subprocess.run(
        ["timeout", str(SELFTEST_TIMEOUT_S), str(KIT / "selftest.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, (proc.stdout + proc.stderr).splitlines()


def selftest_results(lines: list[str]) -> Path:
    """The results.tsv of the run the self-test reported."""
    [run_dir] = [
        ln.split(": ", 1)[1].split(" (")[0]
        for ln in lines
        if ln.startswith("selftest run dir:")
    ]
    return Path(run_dir) / "results.tsv"


def print_tsv(title: str, path: Path) -> None:
    print(f"\n{title}: {path}")
    if not path.exists():
        print("  (none yet)")
        return
    print("  label\trc\twall_s\tpeak_kB\tpeak_GiB\tstatus\tthp\tevents\tsha256")
    for line in path.read_text().splitlines():
        print(f"  {line}")


def main() -> int:
    rc, lines = run_selftest()
    print("Self-test verdicts:")
    for line in lines:
        if line.startswith(VERDICTS):
            print(f"  {line}")
    print_tsv("Self-test results.tsv", selftest_results(lines))
    print_tsv("Kit results.tsv (real runs)", KIT / "results.tsv")
    if rc != 0:
        print(f"\nFAILURE: selftest.sh exited {rc}")
        return 1
    print("\nSUCCESS: the kit's self-test passed with its three mutants killed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
