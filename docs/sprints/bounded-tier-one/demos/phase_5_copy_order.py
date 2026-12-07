#!/usr/bin/env python
"""
Demo: tier 1's copy order on a kind that repeats a record_id.

Builds the spanning fixture with one extra copy of customer k01 whose
`segment` (`business`) sorts before the original's (`retail`), inserted after
it, so the physical order and the stated order disagree. Prints k01's events
(seq, op, event_sim_time, after) from three fresh heads, which are identical:
at every instant the `business` copy leads, with consecutive seq. Then prints
record_state("customer") at 50, sorted by (created_sim_time, record_id) and
then its other published columns as VARCHAR NULLS FIRST.

Sprint: bounded-tier-one
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/bounded-tier-one/demos/phase_5_copy_order.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.sidecar_builder import Defect  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.playback import (  # noqa: E402
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)

if TYPE_CHECKING:
    import duckdb

KIND = "customer"
RECORD_ID = "k01"
SNAPSHOT_AT = 50
HEADS = 3


def _insert_business_k01(conn: duckdb.DuckDBPyConnection) -> None:
    """Insert, after k01's row, a copy of it whose segment sorts first."""
    conn.execute(
        'INSERT INTO "records__customer"'
        " SELECT * REPLACE ('business' AS \"prop__segment\")"
        ' FROM "records__customer" WHERE "record_id" = \'k01\''
    )


CONFLICTING_SEGMENT = Defect(
    name="conflicting_k01_segment", database=_insert_business_k01
)

SELECTION = PlaybackSelection(
    records=(RecordAtomSelection(kind=KIND, properties=None, record_ids=None),),
    memberships=(),
)


def k01_events(emit_dir: Path) -> list[tuple[object, ...]]:
    """k01's events from a fresh head: (seq, op, event_sim_time, after)."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        playback = open_playback(emit, SELECTION, anchor)
        return [
            (event.seq, event.op, event.event_sim_time, event.after)
            for event in playback.events(None, None)
            if event.record_id == RECORD_ID
        ]


def print_record_state(emit_dir: Path) -> None:
    """Print record_state(KIND) at SNAPSHOT_AT, one row per line."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        snapshot = open_playback(emit, SELECTION, anchor).snapshot(SNAPSHOT_AT)
        state = snapshot.record_state(KIND)
    print(f'\nrecord_state("{KIND}") at {SNAPSHOT_AT}: {state.column_names}')
    for row in state.to_pylist():
        print(f"  {row}")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp)
        write_spanning(emit_dir, CONFLICTING_SEGMENT)
        runs = [k01_events(emit_dir) for _ in range(HEADS)]
        print(f"{RECORD_ID}'s events (seq, op, event_sim_time, after):")
        for event in runs[0]:
            print(f"  {event}")
        identical = all(run == runs[0] for run in runs)
        print(f"\n{HEADS} fresh heads give identical events: {identical}")
        print_record_state(emit_dir)

    if not identical:
        print("FAIL: the copy order differs between heads")
        return 1
    print("\nSUCCESS: k01's copies come in one stated order on every head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
