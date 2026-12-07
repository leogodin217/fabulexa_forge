#!/usr/bin/env python
"""
Demo: the mechanical port's author step — the ledger's playback key gone and
the golden scenario recast (patient -> room, widget -> van).

Prints the port ledger's `playback` entry count (0), builds the recast golden
scenario, prints its full play (seq, op, atom, record_id, ts) and
snapshot(20)'s two record tables.

Sprint: bounded-tier-one
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/bounded-tier-one/demos/phase_2_ported.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from playback._scenario import (  # noqa: E402
    build_full_scenario,
    full_selection,
    make_anchor,
)

from fabulexa_forge.playback import open_playback  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

LEDGER = REPO / "tests" / "port_ledger.yaml"
SNAPSHOT_AT = 20
RECORD_KINDS = ("room", "van")


def ledger_playback_count() -> int:
    """The number of entries under the port ledger's `playback` key."""
    ledger = yaml.safe_load(LEDGER.read_text(encoding="utf-8"))
    return len(ledger.get("playback", []))


def main() -> int:
    count = ledger_playback_count()
    print(f"port ledger playback entries: {count}")
    if count != 0:
        print("FAIL: the ledger still carries playback entries")
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = build_full_scenario(Path(tmp))
        with open_emit(emit_dir) as emit:
            playback = open_playback(emit, full_selection(), make_anchor())
            events = list(playback.events(None, None))
            print(f"\nfull play ({len(events)} events): seq, op, atom, record_id, ts")
            for event in events:
                print(
                    f"  {event.seq:>3}  {event.op:<5}  {event.atom}  "
                    f"{event.record_id}  {event.ts}"
                )
            snapshot = playback.snapshot(SNAPSHOT_AT)
            for kind in RECORD_KINDS:
                table = snapshot.record_state(kind)
                print(f"\nsnapshot({SNAPSHOT_AT}).record_state({kind!r}):")
                print(f"  columns: {table.column_names}")
                for row in table.to_pylist():
                    print(f"  {row}")

    print("\nSUCCESS: ledger empty for playback; recast scenario plays and snapshots")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
