#!/usr/bin/env python
"""
Demo: shaped `state(T)` measured on security-logs and nhs — the real-emit kit's
item-4 `state` script, self-tested, and the four real runs beside the probe.

Runs the kit's self-test, phase-2 part (`~/.claude/handoffs/playback/real-emit/
selftest.sh --part phase2 --forge <this worktree>`: `item4_state.py` on the
synthetic spanning emit at `half` and `slice_at` against the in-repo answer, the
horizon chooser, mutants (a) and (b)) and prints its verdict lines and synthetic
peaks, each state ask's `state_peak_kib` and `state_wall_s` beside time -v's
peak. Then prints the four phase-2 state runs' lines of the kit's `results.tsv`
(label, rc, wall s, peak GiB, status, THP; later kit runs in the same file are
not this phase's and are skipped), each run's ask figures from its JSON line
(`state_peak_kib`, `state_wall_s` — the ask's own peak and wall, which time -v's
also cover the hashing, export and check) and the planner's probe figure; before
the four real runs exist it says so. Exit 0 after a passing self-test, 1 when
the self-test fails.

Sprint: shaped-state-and-fixtures
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/shaped-state-and-fixtures/demos/
        phase_2_state_real_emit.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

KIT = Path.home() / ".claude" / "handoffs" / "playback" / "real-emit"
RESULTS = KIT / "results.tsv"
LOGS = KIT / "logs"
WORKTREE = Path(__file__).resolve().parents[4]
SELFTEST_LIMIT_S = 2400

PROBE_GIB = {
    "s3-sl-state-half": "2.03",
    "s3-sl-state-slice": "3.36",
    "s3-nhs-state-half": "1.10",
    "s3-nhs-state-slice": "none (never measured; the probe curve puts it near 1.6)",
}
"""The planner's probe peak (GiB) per real run (Sprint decision 13)."""


def run_selftest() -> bool:
    """Run the self-test's phase-2 part, print its lines; True on SELFTEST OK."""
    done = subprocess.run(
        [str(KIT / "selftest.sh"), "--forge", str(WORKTREE), "--part", "phase2"],
        capture_output=True,
        text=True,
        timeout=SELFTEST_LIMIT_S,
        check=False,
    )
    print(done.stdout, end="")
    ok = done.returncode == 0 and "SELFTEST OK" in done.stdout.splitlines()
    print(f"self-test: {'SELFTEST OK' if ok else 'FAILED'} (rc {done.returncode})")
    return ok


def ask_figures(label: str) -> str:
    """The run's state_peak_kib and state_wall_s from its JSON line."""
    out = LOGS / f"{label}.out.txt"
    lines = (
        [ln for ln in out.read_text().splitlines() if ln.startswith("{")]
        if out.exists()
        else []
    )
    if not lines:
        return "ask -"
    r = json.loads(lines[-1])
    return f"state_peak_kib {r['state_peak_kib']} state_wall_s {r['state_wall_s']}"


def print_real_runs() -> None:
    """The four state runs' results lines beside the ask's and the probe's figures,
    or that none exist yet."""
    rows = []
    if RESULTS.exists():
        rows = [
            line.split("\t")
            for line in RESULTS.read_text().splitlines()
            if line.split("\t", 1)[0] in PROBE_GIB
        ]
    if not rows:
        print(f"real runs: none yet in {RESULTS} (the orchestrator runs the four)")
        return
    print(
        "real runs (label rc wall_s peak_GiB status thp"
        " | state_peak_kib state_wall_s | probe GiB):"
    )
    for fields in rows:
        label, rc, wall, _, gib, status, thp = fields[:7]
        probe = PROBE_GIB[label]
        print(
            f"  {label}\t{rc}\t{wall}\t{gib}\t{status}\t{thp}"
            f"\t| {ask_figures(label)}\t| probe {probe}"
        )
    missing = sorted(set(PROBE_GIB) - {fields[0] for fields in rows})
    if missing:
        print(f"  not yet run: {', '.join(missing)}")


def main() -> int:
    print("== self-test, phase-2 part ==")
    ok = run_selftest()
    print("== the four real runs ==")
    print_real_runs()
    if ok:
        print("SUCCESS: item4_state.py self-tested, mutants killed")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
