"""Playback over the gated-capacity and shared-queue worlds.

A record selection on the gated `server` yields its open/closed updates and
a snapshot between t1 and t2 reads s01 open; a membership selection on
`engine__queue`'s `waiters` yields every element field, `acquired_delay`
included. Each world is `_support.capacity_origin_worlds`'.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.capacity_origin_worlds import (
    MINUTE,
    write_gated_world,
    write_shared_queue_world,
)
from _support.notices import discard_notice_sink

from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_SERVERS = PlaybackSelection(
    records=(RecordAtomSelection(kind="server", properties=None, record_ids=None),),
    memberships=(),
)
"""Every server, every property."""

_WAITERS = PlaybackSelection(
    records=(),
    memberships=(
        MembershipAtomSelection(
            owner_kind="engine__queue",
            property_name="waiters",
            fields=None,
            owner_record_ids=None,
        ),
    ),
)
"""Every queue's waiters, every element field."""


@pytest.fixture(scope="module")
def gated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The gated-capacity world, written once for the module."""
    dest = tmp_path_factory.mktemp("gated")
    write_gated_world(dest)
    return dest


def test_server_selection_yields_open_updates(gated: Path) -> None:
    """s01's updates at t1 and t2 carry `prop__capacity__open` `true` then
    `false`; s02 has no update."""
    with open_emit(gated) as emit:
        playback = open_playback(emit, _SERVERS, None, discard_notice_sink)
        updates = [
            (event.record_id, event.event_sim_time, event.after)
            for event in playback.events(None, None)
            if event.op == "u"
        ]

    assert [(record_id, at) for record_id, at, _ in updates] == [
        ("s01", 20 * MINUTE),
        ("s01", 60 * MINUTE),
    ]
    assert [after and after["prop__capacity__open"] for _, _, after in updates] == [
        "true",
        "false",
    ]


def test_snapshot_between_t1_and_t2_reads_open(gated: Path) -> None:
    """At minute 30 s01 is open and s02 closed."""
    with open_emit(gated) as emit:
        playback = open_playback(emit, _SERVERS, None, discard_notice_sink)
        table = playback.snapshot(30 * MINUTE).record_state("server")

    assert dict(
        zip(
            table.column("record_id").to_pylist(),
            table.column("prop__capacity__open").to_pylist(),
            strict=True,
        )
    ) == {"s01": "true", "s02": "false"}


def test_waiters_selection_yields_acquired_delay(tmp_path: Path) -> None:
    """Each waiter's join carries every element field: the waiter
    reference, `elem__priority`, `elem__acquired_delay` (p01's 5
    minutes, p02's 0) and the NULL `elem__on_acquired_rule`."""
    write_shared_queue_world(tmp_path)
    with open_emit(tmp_path) as emit:
        playback = open_playback(emit, _WAITERS, None, discard_notice_sink)
        joins = [
            event.after for event in playback.events(None, None) if event.op == "join"
        ]

    assert joins == [
        {
            "record_id": "q01",
            "join_index": "0",
            "member__subject__kind": "patient",
            "member__subject__id": "p01",
            "elem__priority": "0",
            "elem__acquired_delay": str(5 * MINUTE),
            "elem__on_acquired_rule": None,
        },
        {
            "record_id": "q01",
            "join_index": "1",
            "member__subject__kind": "patient",
            "member__subject__id": "p02",
            "elem__priority": "0",
            "elem__acquired_delay": "0",
            "elem__on_acquired_rule": None,
        },
    ]
