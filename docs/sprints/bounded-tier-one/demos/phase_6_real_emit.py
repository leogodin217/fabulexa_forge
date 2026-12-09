#!/usr/bin/env python
"""
Demo: tier 1 measured — the kit's `events` and `seek` calls and their checks.

Runs the kit's self-test (~/.claude/handoffs/playback/measure/selftest.sh): the
tier-1 `events` and `seek` calls (open_playback over one record atom at
properties=None) on two synthetic duplicated emits, each measured through
`gate --exclusive` under time -v with THP recorded; expect.py's n x (1 + U + D)
per duplicated record; the checks (seq gapless, the seek tail's first seq =
1 + the events at or before T, copies consecutive in after-image order); and
all six mutants killed. Prints the self-test's verdicts, then its results.tsv,
then the kit's results.tsv (the real security-logs runs, once the orchestrator
has made them).

Sprint: bounded-tier-one
Phase: 6

Run from the worktree root (the self-test waits on the gate; allow ~40 min):
    uv run python docs/sprints/bounded-tier-one/demos/phase_6_real_emit.py
"""

from __future__ import annotations

from _measure_kit import run_demo

if __name__ == "__main__":
    raise SystemExit(run_demo())
