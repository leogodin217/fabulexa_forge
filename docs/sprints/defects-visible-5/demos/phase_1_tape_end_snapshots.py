#!/usr/bin/env python
"""
Demo: tape's-end snapshots and tier-1 reconciliation.

Writes the spanning fixture (`slice_at` 100; order o01's `state__fulfilment`
series `placed@5, dispatched@30, delivered@60`) and two corrupt runs over it:

- `null_cells`: o01's `prop__state__fulfilment` records cell nulled;
- `drop_events`: o01's last `state__fulfilment` history row (`delivered@60`)
  dropped.

Prints, per bundle, o01's `prop__state__fulfilment` in a base export at the
tape's end (the records cell: NULL, then `delivered`) and at `slice_at: 50`
(the `history` as-of: `dispatched` on both); the last tier-1 events (one `r`
for o01 at 100 carrying the cell); and whether `snapshot(100)` equals the
replay of every event (an `r` replaces its row's values and keeps its
lifecycle). On the clean fixture no `r` appears.

Sprint: defects-visible-5
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defects-visible-5/demos/phase_1_tape_end_snapshots.py
"""

from __future__ import annotations

import csv
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    drop_history_row,
    null_cell,
    run_corrupt,
    spanning_dir,
)
from _support.notices import discard_notice_sink  # noqa: E402

from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.exporters.base.engine import export_base  # noqa: E402
from fabulexa_forge.playback import (  # noqa: E402
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)

KIND = "order"
RECORD_ID = "o01"
COLUMN = "prop__state__fulfilment"
SLICE_AT = 100
EARLY_SLICE = 50
SEED = 11

BUNDLES = {
    "null_cells": (null_cell(f"records__{KIND}", RECORD_ID, COLUMN),),
    "drop_events": (
        drop_history_row(KIND, RECORD_ID, "state__fulfilment", "delivered"),
    ),
}
"""Bundle name -> the corrupt operations run over the spanning fixture."""

SELECTION = PlaybackSelection(
    records=(RecordAtomSelection(kind=KIND, properties=None, record_ids=None),),
    memberships=(),
)


def base_cell(bundle: Path, out: Path, slice_at: int | None) -> str:
    """o01's COLUMN in a base CSV export of `bundle` (`slice_at` when given)."""
    raw: dict[str, object] = {"mode": "base"}
    if slice_at is not None:
        raw["base"] = {"slice_at": slice_at}
    out.mkdir()
    with open_emit(bundle) as emit:
        export_base(
            emit,
            ExportConfig.model_validate(raw),
            out,
            "csv",
            None,
            discard_notice_sink,
            None,
        )
    with (out / f"{KIND}.csv").open(encoding="utf-8", newline="") as fh:
        row = next(r for r in csv.DictReader(fh) if r["id"] == RECORD_ID)
    return row[COLUMN]


def replay_matches_snapshot(bundle: Path) -> tuple[bool, list[tuple[object, ...]]]:
    """Replay every tier-1 event; compare with snapshot(SLICE_AT).

    Returns:
        (equal, the last three events as (seq, op, record_id, time, cell)).
    """
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        playback = open_playback(emit, SELECTION, anchor, discard_notice_sink)
        events = list(playback.events(None, None))
        state = playback.snapshot(SLICE_AT).record_state(KIND)
    replay: dict[str, str | None] = {}
    for event in events:
        if event.after is not None:  # c, u and r replace; d keeps the values
            replay[event.record_id] = event.after[COLUMN]
    snapshot = {row["record_id"]: row[COLUMN] for row in state.to_pylist()}
    tail = [
        (e.seq, e.op, e.record_id, e.event_sim_time, (e.after or {}).get(COLUMN))
        for e in events[-3:]
    ]
    return replay == snapshot, tail


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = spanning_dir(root / "clean")
        bundles = {"clean": clean}
        for name, operations in BUNDLES.items():
            bundles[name] = run_corrupt(clean, operations, root / name, SEED)

        expected_end = {
            "clean": "delivered",
            "null_cells": "",
            "drop_events": "delivered",
        }
        for name, bundle in bundles.items():
            end = base_cell(bundle, root / f"{name}_end", None)
            early = base_cell(bundle, root / f"{name}_early", EARLY_SLICE)
            equal, tail = replay_matches_snapshot(bundle)
            print(f"== {name}")
            print(f"  base at the tape's end: {RECORD_ID} {COLUMN} = {end!r}")
            print(f"  base at slice_at {EARLY_SLICE}: {RECORD_ID} {COLUMN} = {early!r}")
            print("  last tier-1 events (seq, op, record_id, time, cell):")
            for event in tail:
                print(f"    {event}")
            print(f"  snapshot({SLICE_AT}) equals the replay: {equal}")

            if end != expected_end[name]:
                failures.append(f"{name}: tape's end shows {end!r}")
            if early != "dispatched":
                failures.append(f"{name}: slice_at {EARLY_SLICE} shows {early!r}")
            if not equal:
                failures.append(f"{name}: snapshot({SLICE_AT}) differs from replay")
            r_events = [event for event in tail if event[1] == "r"]
            if name == "clean" and r_events:
                failures.append("clean: an r event appeared")
            if name != "clean" and tail[-1][1:4] != ("r", RECORD_ID, SLICE_AT):
                failures.append(f"{name}: the play does not end with o01's r")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "\nSUCCESS: the tape's end shows each bundle's cell, slice_at 50 its"
        " history, and tier 1 closes with the r that makes replay equal snapshot"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
