"""Shared by the measurement-kit demos (phases 1 and 6): run the kit's self-test,
print its verdicts, its results.tsv and the kit's results.tsv.

The kit lives outside the repo, at ~/.claude/handoffs/playback/measure/; its
selftest.sh waits on the exclusive gate, so a run may take most of its timeout.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

KIT = Path.home() / ".claude/handoffs/playback/measure"
SELFTEST_TIMEOUT_S = 2400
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


def run_demo() -> int:
    """Run the self-test, print its verdicts and both results files; 0 if it passed."""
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
    killed = sum(line.startswith("KILLED:") for line in lines)
    print(f"\nSUCCESS: the kit's self-test passed with its {killed} mutants killed")
    return 0
