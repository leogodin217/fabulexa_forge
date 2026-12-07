"""The shared full-scenario data-bearing emit for tier-1 snapshot/seek tests.

Two record kinds (room, van), each a unit-capacity owner whose
`capacity__holders` membership table is its holders: a room's holders are
its occupants, a van's its loads. The tape crosses families with a
coincident-instant boundary (p1's membership 'leave' and record 'd' both at
t=25):

  room p1: c@10, status u@15, d@25.
  room p2: c@12.
  van  w1: c@8, count u@20.
  room holders (occupants): p1 join@10 leave@25 (role=lead);
                            p2 join@12 (role=member, no leave).
  van holders (loads):      w1 join@8 (tag=blue, no leave).
  Each record's capacity block (the holders' owner is a unit-capacity type)
  has its creation seeds; nothing changes it after creation.

Shared by test_snapshot.py and test_consistency.py so both back the same
golden scenario.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from _support.sidecar_builder import identity_column, prop_column

from exporters.streaming._helpers import HOLDERS
from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.playback.types import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
)

from ._data_fixtures import MembershipSpec, RecordSpec, build_data_emit

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"

_LIFECYCLE_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
]

ROOM_COLS: list[dict[str, object]] = [
    *_LIFECYCLE_COLS,
    prop_column(
        "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

VAN_COLS: list[dict[str, object]] = [
    *_LIFECYCLE_COLS,
    prop_column(
        "prop__label", "VARCHAR", history_tracked=False, temporal_class="constant"
    ),
    prop_column(
        "prop__count", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]

ROOM_HOLDERS_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__role", "type": "VARCHAR"},
]

VAN_HOLDERS_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "joined_sim_time", "type": "BIGINT"},
    {"name": "left_sim_time", "type": "BIGINT"},
    {"name": "elem__tag", "type": "VARCHAR"},
]


_CAPACITY_SEEDS: tuple[tuple[str, str | None], ...] = (
    ("capacity__units", "1"),
    ("capacity__allocated", "0"),
    ("capacity__queue", None),
)
"""The creation seeds of the capacity block's tracked columns, at the
adapter's capacity values (one unit, none allocated, no queue), so the emit
passes conformance (C11, C13)."""


def make_anchor() -> EffectiveAnchor:
    """A fixed UTC anchor for _ts-rendering tests."""
    return EffectiveAnchor(
        start_instant=datetime(2026, 1, 1, tzinfo=timezone.utc),
        timezone=ZoneInfo("UTC"),
    )


def build_full_scenario(tmp_path: "Path") -> "Path":
    """Build the module-docstring scenario: two kinds, two holders tables."""
    room_rows = [
        ("trunk", "p1", 10, False, 25, 25, 0, "Alice", "checked-in"),
        ("trunk", "p2", 12, True, None, 12, 1, "Bob", "waiting"),
    ]
    van_rows = [
        ("trunk", "w1", 8, True, None, 20, 0, "Gadget", "2"),
    ]
    room_holder_rows = [
        ("trunk", "p1", 10, 25, "lead"),
        ("trunk", "p2", 12, None, "member"),
    ]
    van_holder_rows = [
        ("trunk", "w1", 8, None, "blue"),
    ]
    history_rows = [
        ("trunk", "room", "p1", "status", 10, "waiting"),
        ("trunk", "room", "p1", "status", 15, "checked-in"),
        ("trunk", "room", "p2", "status", 12, "waiting"),
        ("trunk", "van", "w1", "count", 8, "1"),
        ("trunk", "van", "w1", "count", 20, "2"),
        *(
            ("trunk", kind, record_id, prop, created, value)
            for kind, record_id, created in (
                ("room", "p1", 10),
                ("room", "p2", 12),
                ("van", "w1", 8),
            )
            for prop, value in _CAPACITY_SEEDS
        ),
    ]
    return build_data_emit(
        tmp_path,
        records=[
            RecordSpec("room", ROOM_COLS, room_rows),
            RecordSpec("van", VAN_COLS, van_rows),
        ],
        memberships=[
            MembershipSpec("room", HOLDERS, ROOM_HOLDERS_COLS, room_holder_rows),
            MembershipSpec("van", HOLDERS, VAN_HOLDERS_COLS, van_holder_rows),
        ],
        history_rows=history_rows,
    )


def full_selection() -> PlaybackSelection:
    """Select every atom of the full scenario, full properties/fields."""
    return PlaybackSelection(
        records=(
            RecordAtomSelection(kind="room", properties=None, record_ids=None),
            RecordAtomSelection(kind="van", properties=None, record_ids=None),
        ),
        memberships=(
            MembershipAtomSelection(
                owner_kind="room",
                property_name=HOLDERS,
                fields=None,
                owner_record_ids=None,
            ),
            MembershipAtomSelection(
                owner_kind="van",
                property_name=HOLDERS,
                fields=None,
                owner_record_ids=None,
            ),
        ),
    )
