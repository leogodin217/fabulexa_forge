#!/usr/bin/env python
"""
Demo: the suites that fold and drip write conformant emits, or name the defect.

Prints the phase's files the sweep judges, their `nonconformant_emit` markers by the
checks they name, and pytest's summary. Exit 0 only when every test passes.

Sprint: conformance-sweep
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/conformance-sweep/demos/phase_2_folds.py
"""

from __future__ import annotations

from judged_suites import run_suites

if __name__ == "__main__":
    raise SystemExit(run_suites(2))
