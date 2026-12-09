#!/usr/bin/env python
"""
Demo: tier 1 re-measured on security-logs, beside sprint 1's phase-6 figures.

Reads the measurement kit (`~/.claude/handoffs/playback/measure/`, outside the
repo) and prints:

1. the kit's self-test verdicts, read from the gate's `selftest.out` (the
   file the phase gate's one self-test run wrote; this demo does not re-run
   the five-minute self-test): every PASS / FAIL / KILLED / SURVIVED line,
   the SELFTEST verdict and the recorded rc;
2. the `p7-` lines of the kit's `results.tsv` (label, peak GiB, wall s, thp,
   status), each beside its sprint-1 (`p6-`) figure, then the `p6-` lines.

Exit 0 only when the self-test reads SELFTEST OK with rc 0 and all four
`p7-` lines exist with rc 0, status `ok` and a peak under 4 GiB; so it fails
until the orchestrator's real runs are made.

Sprint: playback-selection-surface
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/playback-selection-surface/demos/
        phase_5_real_emit.py
"""

from __future__ import annotations

from pathlib import Path

KIT = Path.home() / ".claude" / "handoffs" / "playback" / "measure"
SELFTEST_OUT = KIT / "selftest.out"
RESULTS = KIT / "results.tsv"

PEAK_BOUND_KIB = 4194304
"""4 GiB in kB: a peak at or over it fails the rule."""

P7_TO_S1: dict[str, str | None] = {
    "p7-clean-events": "p6-clean-events",
    "p7-copies-events": "p6-copies-events",
    "p7-clean-seek-half": "p6-clean-seek-half",
    "p7-clean-roles": None,
}
"""Each phase-5 run and its sprint-1 counterpart (None: no S1 figure)."""

VERDICT_PREFIXES = (
    "PASS:",
    "FAIL:",
    "KILLED:",
    "SURVIVED:",
    "SELFTEST",
    "selftest rc=",
)


def selftest_ok() -> bool:
    """Print the self-test's verdict lines; True on SELFTEST OK with rc 0."""
    print(f"== self-test verdicts ({SELFTEST_OUT}) ==")
    if not SELFTEST_OUT.exists():
        print("  MISSING: no selftest.out (run the self-test gate first)")
        return False
    lines = SELFTEST_OUT.read_text().splitlines()
    for line in lines:
        if line.startswith(VERDICT_PREFIXES):
            print(f"  {line}")
    passes = sum(line.startswith("PASS:") for line in lines)
    killed = sum(line.startswith("KILLED:") for line in lines)
    print(f"  ({passes} PASS, {killed} KILLED)")
    return "SELFTEST OK" in lines and "selftest rc=0" in lines


def results_lines() -> dict[str, list[str]]:
    """The kit's results.tsv lines keyed by label (its 9 tab-separated fields)."""
    if not RESULTS.exists():
        return {}
    rows = (line.split("\t") for line in RESULTS.read_text().splitlines() if line)
    return {row[0]: row for row in rows}


def figure(label: str, row: list[str] | None) -> str:
    """label, peak GiB, wall s, thp, status of one results line ("-" when absent)."""
    if row is None:
        return f"{label} -"
    _label, _rc, wall_s, _kib, gib, status, thp = row[:7]
    return f"{label} {gib} GiB {wall_s} s {thp} {status}"


def p7_ok(label: str, row: list[str] | None) -> bool:
    """True when the p7 line exists with rc 0, status ok and a peak under 4 GiB."""
    if row is None:
        print(f"  FAIL: {label} missing (real run not made)")
        return False
    rc, peak_kib, status = row[1], int(row[3]), row[5]
    ok = rc == "0" and status == "ok" and peak_kib < PEAK_BOUND_KIB
    if not ok:
        print(f"  FAIL: {label} rc={rc} status={status} peak_kB={peak_kib}")
    return ok


def main() -> int:
    good = selftest_ok()
    rows = results_lines()
    print(f"\n== p7 runs beside S1 ({RESULTS}) ==")
    for label, s1 in P7_TO_S1.items():
        s1_text = (
            figure(s1, rows.get(s1))
            if s1
            else "no S1 figure (probe prototype 2.61 GiB)"
        )
        print(f"  {figure(label, rows.get(label))}  |  S1: {s1_text}")
    print("\n== p6 lines (sprint 1) ==")
    for label, row in rows.items():
        if label.startswith("p6-"):
            print(f"  {figure(label, row)}")
    print("\n== verdict ==")
    p7_good = [p7_ok(label, rows.get(label)) for label in P7_TO_S1]
    if good and all(p7_good):
        print("SUCCESS: self-test OK; every p7 run ok and under 4 GiB")
        return 0
    if not good:
        print("  FAIL: self-test is not SELFTEST OK with rc 0")
    print("FAILURE: phase 5 measurement incomplete or out of bound")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
