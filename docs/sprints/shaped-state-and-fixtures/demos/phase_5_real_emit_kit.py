#!/usr/bin/env python
"""
Demo: the real-emit kit — every script self-tested on synthetic emits with its
mutant killed, the shape-load check, and the commands control runs.

Runs the kit's whole self-test (`~/.claude/handoffs/playback/real-emit/
selftest.sh --forge <this worktree>`: parts phase2, phase5a and phase5b) and
prints its verdict lines (PASS / FAIL per case, KILLED / SURVIVED per mutant,
each part's count and verdict, the combined count and SELFTEST OK). Then prints
`check_shapes.py`'s line per shape from the `s3-check-shapes` run (its line in
the kit's `results.tsv` and its log), or "not yet run" before control runs it.
Then prints `COMMANDS.md`'s item list. Exit 0 after a passing self-test, 1 when
the self-test fails.

Sprint: shaped-state-and-fixtures
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/shaped-state-and-fixtures/demos/
        phase_5_real_emit_kit.py
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

KIT = Path.home() / ".claude" / "handoffs" / "playback" / "real-emit"
RESULTS = KIT / "results.tsv"
CHECK_SHAPES_LABEL = "s3-check-shapes"
WORKTREE = Path(__file__).resolve().parents[4]
SELFTEST_LIMIT_S = 600
VERDICT_PREFIXES = ("PASS:", "FAIL:", "KILLED:", "SURVIVED:", "PART ", "SELFTEST ")


def run_selftest() -> bool:
    """Run the whole self-test, print its verdict lines; True on rc 0, SELFTEST OK."""
    done = subprocess.run(
        [str(KIT / "selftest.sh"), "--forge", str(WORKTREE)],
        capture_output=True,
        text=True,
        timeout=SELFTEST_LIMIT_S,
        check=False,
    )
    for line in done.stdout.splitlines():
        if line.startswith(VERDICT_PREFIXES) or line.endswith(" KILLED"):
            print(line)
    ok = done.returncode == 0 and "SELFTEST OK" in done.stdout.splitlines()
    print(f"self-test: {'SELFTEST OK' if ok else 'FAILED'} (rc {done.returncode})")
    if not ok:
        print(done.stderr, end="")
    return ok


def print_check_shapes() -> None:
    """check_shapes.py's line per shape from its s3- run, or that it has not run."""
    results = RESULTS.read_text().splitlines() if RESULTS.exists() else []
    run = [ln.split("\t") for ln in results if ln.split("\t")[0] == CHECK_SHAPES_LABEL]
    out = KIT / "logs" / f"{CHECK_SHAPES_LABEL}.out.txt"
    if not run or not out.exists():
        print(f"check_shapes: not yet run ({CHECK_SHAPES_LABEL} absent from {RESULTS})")
        return
    label, rc, wall_s, _peak_kb, peak_gib, status, thp, *_ = run[-1]
    print(
        f"check_shapes: {label} rc {rc} wall {wall_s} s "
        f"peak {peak_gib} GiB {status} {thp}"
    )
    for line in out.read_text().splitlines():
        if not line.startswith("{"):
            continue
        r = json.loads(line)
        print(
            f"  {Path(r['bundle']).parent.name} {r['mode']} {Path(r['shape']).name}: "
            f"{r['tables']} tables (expected {r['expected']}) "
            f"table_count {r['checks']['table_count']}"
        )


def print_items() -> None:
    """COMMANDS.md's item list."""
    print("COMMANDS.md items:")
    in_list = False
    for line in (KIT / "COMMANDS.md").read_text().splitlines():
        if line.startswith("## "):
            in_list = line == "## Item list"
        elif in_list and line.startswith("- "):
            print(f"  {line}")


def main() -> int:
    ok = run_selftest()
    print()
    print_check_shapes()
    print()
    print_items()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
