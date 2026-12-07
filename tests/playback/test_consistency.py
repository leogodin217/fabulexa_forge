"""The consistency algebra (claim 12): snapshot(T2) == snapshot(T1) ⊕ events(T1 + 1, T2 + 1).

For every (T1, T2), T1 < T2, drawn from the event instants (and the instant
before the first, when one exists) of the golden scenario and the spanning
fixture — records and memberships, under the every-atom selection and the
instance-restricted one — replaying events(T1 + 1, T2 + 1) in seq order over
snapshot(T1)'s Python-side state reproduces snapshot(T2) exactly. ⊕: 'c'
inserts, 'u' replaces the after-image, 'd' deactivates at the event key,
'join' adds a containment row, and 'leave' removes the one row keyed
(record_id, join_index) — a missing key fails.

The golden scenario's pairs include its coincident t=25 leave/d pair on both
sides of a boundary. Snapshot values compare under the after-image codec:
every column but the lifecycle ones as its VARCHAR text.
"""

from __future__ import annotations

import copy
from itertools import combinations
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink

from fabulexa_forge.playback import (
    MembershipAtom,
    RecordAtom,
    open_emit,
    open_playback,
)

from ._golden_cases import (
    EVERY_ATOM,
    FIXTURES,
    INSTANCE_RESTRICTED,
    GoldenCase,
    GoldenFixture,
    case_selection,
    live_instants,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.playback import Playback, PlaybackEvent, PlaybackSelection

_Row = dict[str, object]
_Key = str | tuple[str, str | None]
_State = dict[RecordAtom | MembershipAtom, dict[_Key, _Row]]

_RECORD_LIFECYCLE = frozenset({"created_sim_time", "active", "deactivated_at"})
_MEMBERSHIP_LIFECYCLE = frozenset({"joined_sim_time"})

ALGEBRA_FIXTURES = tuple(
    fixture for fixture in FIXTURES if fixture.name in ("golden_scenario", "spanning")
)
"""The golden scenario and the spanning fixture."""


@pytest.fixture(scope="module")
def emit_dirs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each algebra fixture's emit, written once per module."""
    root = tmp_path_factory.mktemp("algebra")
    return {
        fixture.name: fixture.build(root / fixture.name) for fixture in ALGEBRA_FIXTURES
    }


def _codec_row(row: _Row, lifecycle: frozenset[str]) -> _Row:
    """A snapshot row under the after-image codec: lifecycle columns raw,
    every other value its VARCHAR text or None."""
    return {
        name: value if name in lifecycle or value is None else str(value)
        for name, value in row.items()
    }


def _keyed(rows: list[_Row], key: str | tuple[str, str]) -> dict[_Key, _Row]:
    """Rows keyed by one column or a pair of columns; a key repeats -> fail."""
    keyed: dict[_Key, _Row] = {}
    for row in rows:
        row_key: _Key = (
            str(row[key])
            if isinstance(key, str)
            else (str(row[key[0]]), str(row[key[1]]))
        )
        assert row_key not in keyed, f"key {row_key!r} repeats"
        keyed[row_key] = row
    return keyed


def snapshot_state(
    playback: Playback, selection: PlaybackSelection, at_sim_time: int
) -> _State:
    """Every selected atom's snapshot(T) rows, codec'd and keyed: records by
    record_id, containment rows by (record_id, join_index)."""
    snapshot = playback.snapshot(at_sim_time)
    state: _State = {}
    for record in selection.records:
        rows = snapshot.record_state(record.kind).to_pylist()
        state[RecordAtom(kind=record.kind)] = _keyed(
            [_codec_row(row, _RECORD_LIFECYCLE) for row in rows], "record_id"
        )
    for membership in selection.memberships:
        atom = MembershipAtom(
            owner_kind=membership.owner_kind,
            property_name=membership.property_name,
        )
        rows = snapshot.membership_state(
            membership.owner_kind, membership.property_name
        ).to_pylist()
        state[atom] = _keyed(
            [_codec_row(row, _MEMBERSHIP_LIFECYCLE) for row in rows],
            ("record_id", "join_index"),
        )
    return state


def apply_event(state: _State, event: PlaybackEvent) -> None:
    """⊕ one event onto the state, in place."""
    rows = state[event.atom]
    after = event.after
    if event.op == "c":
        assert after is not None
        rows[event.record_id] = {
            **after,
            "created_sim_time": event.event_sim_time,
            "active": True,
            "deactivated_at": None,
        }
    elif event.op == "u":
        assert after is not None
        rows[event.record_id].update(after)
    elif event.op == "d":
        rows[event.record_id].update(active=False, deactivated_at=event.event_sim_time)
    elif event.op == "join":
        assert after is not None
        rows[(event.record_id, after["join_index"])] = {
            **after,
            "joined_sim_time": event.event_sim_time,
        }
    else:  # 'leave'
        assert after is not None
        del rows[(event.record_id, after["join_index"])]


def _points(instants: tuple[int, ...]) -> tuple[int, ...]:
    """The event instants, preceded by the instant before the first when it
    is a valid sim time."""
    return (instants[0] - 1, *instants) if instants[0] > 0 else instants


@pytest.mark.parametrize("selection_name", [EVERY_ATOM, INSTANCE_RESTRICTED])
@pytest.mark.parametrize("fixture", ALGEBRA_FIXTURES, ids=lambda f: f.name)
def test_algebra_holds_for_every_instant_pair(
    emit_dirs: dict[str, Path], fixture: GoldenFixture, selection_name: str
) -> None:
    """snapshot(T2) == snapshot(T1) ⊕ events(T1 + 1, T2 + 1) for every pair."""
    emit_dir = emit_dirs[fixture.name]
    points = _points(live_instants(emit_dir, fixture))
    with open_emit(emit_dir) as emit:
        selection = case_selection(GoldenCase(fixture, selection_name), emit.sidecar)
        playback = open_playback(emit, selection, None, discard_notice_sink)
        states = {at: snapshot_state(playback, selection, at) for at in points}
        for t1, t2 in combinations(points, 2):
            replayed = copy.deepcopy(states[t1])
            for event in playback.events(t1 + 1, t2 + 1):
                apply_event(replayed, event)
            assert replayed == states[t2], f"T1={t1}, T2={t2}"
