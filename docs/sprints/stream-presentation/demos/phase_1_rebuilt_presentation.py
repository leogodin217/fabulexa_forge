#!/usr/bin/env python
"""
Demo: a membership stream over `engine__queue.waiters` on the rebuilt fixtures.

Builds a format-15 emit through the streaming tests' shared adapter (an
`engine__queue` owning `waiters`, whose member field `waiter` names
`patient` rows), streams it with today's engine under a `record_index` key
election and a `render` map, and prints the owner rekey (q001 -> its
record_index), the member-field translation (p1/p2 -> their record_index)
and the rendered join/leave values (decimal (6, 3)).

Sprint: stream-presentation
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/stream-presentation/demos/phase_1_rebuilt_presentation.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import member_columns  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.sidecar_builder import identity_column  # noqa: E402

from exporters.streaming._helpers import (  # noqa: E402
    QUEUE_KIND,
    WAITERS,
    write_positional_emit,
)
from fabulexa_forge.config.loader import load_stream_config  # noqa: E402
from fabulexa_forge.exporters.streaming.engine import iter_stream_events  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SAMPLE_CONFIG = """
content: membership-events
streams:
  - name: waiting_room
    membership: {kind: engine__queue, property: waiters}
    fields: [waiter, amount]
    render:
      amount: {decimal: [6, 3]}
keys:
  engine__queue: record_index
  patient: record_index
"""

_STRUCTURAL = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

_WAITERS_COLUMNS = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    *member_columns("waiter", ("patient",)),
    {"name": "elem__amount", "type": "DOUBLE"},
]


def build_emit(dest: Path) -> Path:
    """One queue (q001) whose waiters are two patients (p1, p2)."""
    return write_positional_emit(
        dest,
        records={
            QUEUE_KIND: (_STRUCTURAL, [("trunk", "q001", 0, True, None, 0, 0)]),
            "patient": (
                _STRUCTURAL,
                [
                    ("trunk", "p1", 0, True, None, 0, 0),
                    ("trunk", "p2", 0, True, None, 0, 1),
                ],
            ),
        },
        memberships={
            (QUEUE_KIND, WAITERS): (
                _WAITERS_COLUMNS,
                [
                    ("trunk", "q001", 10, 50, "patient", "p2", 8.2564),
                    ("trunk", "q001", 20, None, "patient", "p1", 1.5),
                ],
            )
        },
        slice_at=100,
    )


def main() -> int:
    """Stream the waiters and check the rekey, translation and render."""
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = build_emit(Path(tmp))
        config_path = Path(tmp) / "stream.yaml"
        config_path.write_text(SAMPLE_CONFIG, encoding="utf-8")
        config = load_stream_config(config_path)
        with open_emit(emit_dir) as emit:
            events = list(
                iter_stream_events(emit, config, None, notice_sink=discard_notice_sink)
            )

    expected = [
        ("join", {"waiter_id": "1", "amount": "8.256"}),
        ("join", {"waiter_id": "0", "amount": "1.500"}),
        ("leave", {"waiter_id": "1", "amount": "8.256"}),
    ]
    ok = True
    print(f"{'op':<6} {'key':<14} after-image")
    for event, (op, member) in zip(events, expected, strict=False):
        print(f"{event.op:<6} {event.key_column}={event.key_value:<4} {event.after}")
        after = {"record_index": "0", "waiter_kind": "patient", **member}
        ok &= event.op == op and event.key_value == "0" and event.after == after
    ok &= len(events) == len(expected)
    if not ok:
        print("FAIL: the stream differs from the expected rekey/translation/render")
        return 1
    print(
        "SUCCESS: owner q001 rekeys to record_index 0, waiter p1/p2 translate to "
        "0/1, amount renders decimal (6, 3) on join and leave"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
