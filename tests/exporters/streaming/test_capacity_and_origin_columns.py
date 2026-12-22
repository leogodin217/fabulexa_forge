"""Streaming over the gated-capacity and shared-queue worlds.

A state-changes stream over the gated `server` publishes `capacity__open`
updates at t1 and t2; a membership-events stream over `engine__queue`'s
`waiters` publishes each waiter's `acquired_delay`. Each world is
`_support.capacity_origin_worlds`'; events are collected whole-run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.capacity_origin_worlds import (
    MINUTE,
    write_gated_world,
    write_shared_queue_world,
)
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import KindStream, MembershipStream, StreamConfig

from ._helpers import collect_events

if TYPE_CHECKING:
    from pathlib import Path


def test_open_updates_stream_at_t1_and_t2(tmp_path: Path) -> None:
    """s01's `capacity__open` publishes 'u' events at minute 20 (`true`) and
    minute 60 (`false`); s02, never opened, publishes no update."""
    write_gated_world(tmp_path)
    config = StreamConfig(
        content="state-changes",
        streams=[
            KindStream(name="servers", kind="server", properties=["capacity__open"])
        ],
    )

    events = collect_events(tmp_path, config, discard_notice_sink)

    assert [
        (event.record_id, event.event_sim_time, event.after)
        for event in events
        if event.op == "u"
    ] == [
        ("s01", 20 * MINUTE, {"record_id": "s01", "capacity__open": "true"}),
        ("s01", 60 * MINUTE, {"record_id": "s01", "capacity__open": "false"}),
    ]


def test_waiter_joins_carry_acquired_delay(tmp_path: Path) -> None:
    """Each waiter's join publishes its `acquired_delay`: p01's 5 minutes,
    p02's 0."""
    write_shared_queue_world(tmp_path)
    config = StreamConfig(
        content="membership-events",
        streams=[
            MembershipStream(
                name="waits",
                membership={"kind": "engine__queue", "property": "waiters"},
                fields=["subject", "priority", "acquired_delay"],
            )
        ],
    )

    events = collect_events(tmp_path, config, discard_notice_sink)

    assert [event.after for event in events if event.op == "join"] == [
        {
            "record_id": "q01",
            "join_index": "0",
            "subject_kind": "patient",
            "subject_id": "p01",
            "priority": "0",
            "acquired_delay": str(5 * MINUTE),
        },
        {
            "record_id": "q01",
            "join_index": "1",
            "subject_kind": "patient",
            "subject_id": "p02",
            "priority": "0",
            "acquired_delay": "0",
        },
    ]
