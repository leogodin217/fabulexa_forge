#!/usr/bin/env python
"""
Demo: kind streams split by `state`, with enter / exit events and seek.

On the ward world (`patient` runs `visit`: arrived -> treated -> discharged,
terminal and deactivating; the trunk is sliced at 100):

- p1, a deactivating terminal: arrived 0, treated 30, discharged 60;
- p2, a re-entry on a run restart: arrived 0, treated 20, arrived 50 (run 2);
- p3, never started: created 0, no visit state ever;
- p4, a late start: created 10 with no state, arrived 40;
- p5, created and arrived at 70.

1. Two topics, `arrived` (`state: {visit: [arrived]}`) and `elsewhere`
   (`state: {visit: {not_in: [arrived]}}`): each record's `c` / `u` / `d`
   sequence per topic — a `c` on entering, a `d` on leaving or on the
   deactivation while selected.
2. Materializing each topic up to T (upsert on `c` / `u` / `r`, delete on
   `d`) equals the live rows of the same split's source state table at T,
   at every instant of the tape and at its end.
3. `seek(T)` at every instant: the snapshot holds exactly the records the
   split selects at T, and snapshot plus tail materializes to the unseeked
   topic at the tape's end, its tail equal to the unseeked events after T.

Exits non-zero on any step that does not hold.

Sprint: lifecycle-selection
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/lifecycle-selection/demos/phase_3_state_split_streams.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
from derivations.test_state_selected_at import write_ward_emit  # noqa: E402

from fabulexa_forge.anchor import (  # noqa: E402
    EffectiveAnchor,
    resolve_effective_anchor,
)
from fabulexa_forge.config.models import ExportConfig, StreamConfig  # noqa: E402
from fabulexa_forge.exporters.election import resolve_election  # noqa: E402
from fabulexa_forge.exporters.source.engine import (  # noqa: E402
    build_windowed_source_query_specs,
)
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.playback.stream import open_stream_playback  # noqa: E402
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable

    from fabulexa_forge.exporters.streaming.types import StreamEvent

STREAM_CONFIG = """
content: state-changes
streams:
  - name: arrived
    kind: patient
    properties: [state__visit]
    state: {visit: [arrived]}
  - name: elsewhere
    kind: patient
    properties: [state__visit]
    state: {visit: {not_in: [arrived]}}
"""

SOURCE_CONFIG = """
mode: source
source:
  tables:
    - name: arrived
      kind: patient
      state: {visit: [arrived]}
    - name: elsewhere
      kind: patient
      state: {visit: {not_in: [arrived]}}
"""

TOPICS = ("arrived", "elsewhere")
TAPE_END = 100
"""The ward world's slice_at."""

Materialized = dict[str, dict[str, object]]
"""record_id -> its materialized image."""


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the ward world declares a runtime block"
    return anchor


def _materialize(events: Iterable[StreamEvent], topic: str) -> Materialized:
    """Apply one topic's events: upsert on c / u / r, delete on d."""
    rows: Materialized = {}
    for event in events:
        if event.topic != topic:
            continue
        if event.op == "d":
            rows.pop(event.record_id, None)
        else:
            rows[event.record_id] = dict(event.after or {})
    return rows


def _source_live_ids(emit: Emit, cutoff: int) -> dict[str, set[str]]:
    """Each split source state table's live record ids at horizon `cutoff`
    (inclusive): the window [0, cutoff + 1)."""
    config = ExportConfig.model_validate(yaml.safe_load(SOURCE_CONFIG))
    specs = build_windowed_source_query_specs(
        emit,
        config,
        _anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        Window(index=None, start_ns=0, end_ns=cutoff + 1, label=""),
        discard_notice_sink,
        tables=None,
    )
    live: dict[str, set[str]] = {}
    for spec in specs:
        sql = f'SELECT "id" FROM ({spec.sql}) WHERE "active"'
        live[spec.table_name] = {str(row[0]) for row in emit.query(sql, ())}
    return live


def show_sequences(events: list[StreamEvent]) -> bool:
    """Step 1: print each topic's sequence; check the ward world's moves."""
    print("== 1. the c / u / d sequence per topic ==")
    sequences: dict[str, list[tuple[int, str, str]]] = {topic: [] for topic in TOPICS}
    for event in events:
        sequences[event.topic].append((event.event_sim_time, event.op, event.record_id))
    for topic in TOPICS:
        print(f"{topic}:")
        for at, op, record_id in sequences[topic]:
            print(f"  t={at:>3} {op} {record_id}")
    expected = {
        "arrived": [
            (0, "c", "p1"),
            (0, "c", "p2"),
            (20, "d", "p2"),
            (30, "d", "p1"),
            (40, "c", "p4"),
            (50, "c", "p2"),
            (70, "c", "p5"),
        ],
        "elsewhere": [
            (0, "c", "p3"),
            (10, "c", "p4"),
            (20, "c", "p2"),
            (30, "c", "p1"),
            (40, "d", "p4"),
            (50, "d", "p2"),
            (60, "u", "p1"),
            (60, "d", "p1"),
        ],
    }
    return sequences == expected


def show_materialized(emit: Emit, events: list[StreamEvent]) -> bool:
    """Step 2: each topic materialized to T equals the source split at T."""
    print("== 2. materialized topic == source split table, at every T ==")
    ok = True
    for at in sorted({event.event_sim_time for event in events} | {TAPE_END}):
        source = _source_live_ids(emit, at)
        upto = [event for event in events if event.event_sim_time <= at]
        for topic in TOPICS:
            stream_ids = set(_materialize(upto, topic))
            equal = stream_ids == source[topic]
            ok &= equal
            print(
                f"T={at:>3} {topic:<9} stream={sorted(stream_ids)}"
                f" source={sorted(source[topic])} {'ok' if equal else 'MISMATCH'}"
            )
    return ok


def show_seek(emit: Emit, config: StreamConfig, events: list[StreamEvent]) -> bool:
    """Step 3: seek(T)'s snapshot is the split at T; snapshot plus tail
    equals the unseeked topic."""
    print("== 3. seek(T): snapshot of the selected records, then the tail ==")
    head = open_stream_playback(emit, config, _anchor(emit), discard_notice_sink)
    full_end = {topic: _materialize(events, topic) for topic in TOPICS}
    ok = True
    for at in sorted({event.event_sim_time for event in events}):
        answer = list(head.seek(at))
        snapshot = [event for event in answer if event.op == "r"]
        tail = answer[len(snapshot) :]
        expected_tail = [event for event in events if event.event_sim_time > at]
        tail_ok = tail == expected_tail
        for topic in TOPICS:
            seeded = {e.record_id for e in snapshot if e.topic == topic}
            upto = [event for event in events if event.event_sim_time <= at]
            selected_ok = seeded == set(_materialize(upto, topic))
            end_ok = _materialize(answer, topic) == full_end[topic]
            ok &= selected_ok and end_ok
            print(
                f"T={at:>3} {topic:<9} snapshot={sorted(seeded)}"
                f" selected-at-T={'ok' if selected_ok else 'MISMATCH'}"
                f" snapshot+tail={'ok' if end_ok else 'MISMATCH'}"
            )
        ok &= tail_ok
        print(f"T={at:>3} tail equals the unseeked events after T: {tail_ok}")
    return ok


def main() -> int:
    """Run the three steps; 0 when every one holds."""
    config = StreamConfig.model_validate(yaml.safe_load(STREAM_CONFIG))
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = write_ward_emit(Path(tmp))
        with open_emit(emit_dir) as emit:
            head = open_stream_playback(
                emit, config, _anchor(emit), discard_notice_sink
            )
            events = list(head.events(None, None))
            ok = show_sequences(events)
            ok &= show_materialized(emit, events)
            ok &= show_seek(emit, config, events)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: state-split topics enter, exit, materialize and seek faithfully")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
