#!/usr/bin/env python
"""
Demo: the stream head's copy-sort measurement kit, proven on synthetic copies.

Runs the kit's self-test (~/.claude/handoffs/playback/measure/selftest.sh): the
`stream` and `stream-seek` calls on two synthetic duplicated emits, each measured
through `gate --exclusive` under time -v with THP recorded, expect.py's
per-record counts, the bound statuses, and its mutants killed (phase 1's three,
phase 6's three since). Prints the self-test's verdicts, then its results.tsv,
then the kit's results.tsv (the real runs on security-logs, once the
orchestrator has made them).

Sprint: bounded-tier-one
Phase: 1

Run from the worktree root (the self-test waits on the gate; allow ~40 min):
    uv run python docs/sprints/bounded-tier-one/demos/phase_1_stream_copies.py
"""

from __future__ import annotations

from _measure_kit import run_demo

if __name__ == "__main__":
    raise SystemExit(run_demo())
