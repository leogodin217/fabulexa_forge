#!/usr/bin/env python
"""
Demo: source events sources split by `state`, and the events gate.

On the ward world (`patient` runs `visit`: arrived, treated, discharged
(terminal, deactivating); p1 arrived 0 / treated 30 / discharged and
deactivated 60, p2 arrived 0 / treated 20 / re-entered arrived 50, p3 never
started, p4 created 10 / arrived 40, p5 created and arrived 70):

1. An `audit_log` with `EdPatient` (`state: {visit: [arrived]}`) and
   `Inpatient` (`state: {visit: {not_in: [arrived]}}`) sources: a move
   between them is a `destroy` in one and a `create` in the other at one
   instant (adjacent `id`s, in `item_type` order), the `destroy` carrying
   `[value, null]` and the `create` `[null, value]`; p1's discharge is an
   `update` and its deactivation the soft-delete `update` in `Inpatient`.
2. The same log under the incremental driver's drip windows: every event
   keeps its `id` in the window that delivers it.
3. Two `state` sources that overlap (`{not_in: [arrived]}` and
   `{not_in: [treated]}`) are refused, the message naming both readings
   (a common `where` column, a common `state` lifecycle).

Exits non-zero on any step that does not hold.

Sprint: lifecycle-selection
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_4_events_sources.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.source_export import (  # noqa: E402
    compile_source_window,
    export_source_tables,
)
from derivations.test_state_selected_at import write_ward_emit  # noqa: E402

from fabulexa_forge.errors import SourceEventSourceOverlap  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402

SPLIT_CONFIG = """
mode: source
source:
  events:
    name: audit_log
    sources:
      - kind: patient
        item_type: EdPatient
        state: {visit: [arrived]}
      - kind: patient
        item_type: Inpatient
        state: {visit: {not_in: [arrived]}}
"""

OVERLAP_CONFIG = """
mode: source
source:
  events:
    name: audit_log
    sources:
      - kind: patient
        item_type: NotArrived
        state: {visit: {not_in: [arrived]}}
      - kind: patient
        item_type: NotTreated
        state: {visit: {not_in: [treated]}}
"""

_WINDOW_ENDS = (26, 41, 51, 61, 101)
"""Drip windows ending after p1's treatment, p4's arrival, p2's re-entry,
p1's discharge, and the tape's end."""

Row = tuple[int, str, str, str, str]
"""(id, item_type, item_id, event, changes)."""


def _rows(table: list[dict[str, object]]) -> list[Row]:
    """The log's rows as (id, item_type, item_id, event, changes)."""
    return [
        (
            int(str(row["id"])),
            str(row["item_type"]),
            str(row["item_id"]),
            str(row["event"]),
            str(row["changes"]),
        )
        for row in table
    ]


def _print_rows(rows: list[Row]) -> None:
    """Print each log row on one line."""
    for row_id, item_type, item_id, event, changes in rows:
        print(f"  {row_id:>2} {item_type:<10} {item_id} {event:<8} {changes}")


def _check(condition: bool, message: str) -> None:
    """Exit non-zero with `message` when `condition` fails."""
    if not condition:
        print(f"FAIL: {message}")
        raise SystemExit(1)


def _step_split(emit_dir: Path, out: Path) -> list[Row]:
    """Step 1: the split log over the whole tape."""
    print("1. audit_log split by visit: EdPatient [arrived] / Inpatient not_in")
    config = yaml.safe_load(SPLIT_CONFIG)
    rows = _rows(export_source_tables(emit_dir, config, out).rows["audit_log"])
    _print_rows(rows)

    moves = [
        (item_id, at_id)
        for at_id, item_type, item_id, event, _ in rows
        if event == "destroy"
    ]
    _check(bool(moves), "the split logs no move")
    by_id = {row[0]: row for row in rows}
    for item_id, at_id in moves:
        creates = [
            by_id[other]
            for other in (at_id - 1, at_id + 1)
            if other in by_id
            and by_id[other][2:4] == (item_id, "create")
            and by_id[other][1] != by_id[at_id][1]
        ]
        _check(
            len(creates) == 1,
            f"{item_id}'s destroy at id {at_id} has no adjacent create in the"
            " sibling source",
        )
        _check(
            ",null]" in by_id[at_id][4] and "[null," in creates[0][4],
            f"{item_id}'s move does not carry [value, null] / [null, value]",
        )
    p1_inpatient = [row[3] for row in rows if row[1:3] == ("Inpatient", "p1")]
    _check(
        p1_inpatient == ["create", "update", "update"],
        f"p1 in Inpatient: {p1_inpatient}",
    )
    print(f"   {len(moves)} moves, each a destroy and a create at adjacent ids")
    return rows


def _step_windows(emit_dir: Path, whole: list[Row]) -> None:
    """Step 2: the drip windows deliver the same ids."""
    print("2. the same log under drip windows ending at", _WINDOW_ENDS)
    config = yaml.safe_load(SPLIT_CONFIG)
    delivered: list[Row] = []
    start = 0
    for end in _WINDOW_ENDS:
        window = Window(index=None, start_ns=start, end_ns=end, label="")
        rows = _rows(compile_source_window(emit_dir, config, window).rows["audit_log"])
        print(f"   [{start}, {end}): ids {[row[0] for row in rows]}")
        delivered.extend(rows)
        start = end
    _check(delivered == whole, "the windows' rows differ from the whole log")
    print("   every event keeps its id")


def _step_overlap(emit_dir: Path, out: Path) -> None:
    """Step 3: two overlapping `state` sources are refused."""
    print("3. two not_in sources on visit")
    try:
        export_source_tables(emit_dir, yaml.safe_load(OVERLAP_CONFIG), out)
    except SourceEventSourceOverlap as exc:
        message = str(exc)
        print(f"   refused: {message}")
        _check(
            "`where` column" in message and "`state` lifecycle" in message,
            "the refusal does not name both readings",
        )
        return
    _check(False, "two overlapping state sources were accepted")


def main() -> int:
    """Run the three steps over a fresh ward world."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        emit_dir = root / "ward"
        emit_dir.mkdir()
        write_ward_emit(emit_dir)
        whole = _step_split(emit_dir, root / "split.duckdb")
        _step_windows(emit_dir, whole)
        _step_overlap(emit_dir, root / "overlap.duckdb")
    print("SUCCESS: state-split events sources render enter / exit, keep ids,")
    print("         and overlapping state sources are refused")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
