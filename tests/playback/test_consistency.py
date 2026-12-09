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

from fabulexa_forge.playback import open_emit, open_playback

from ._golden_cases import (
    EVERY_ATOM,
    FIXTURES,
    INSTANCE_RESTRICTED,
    GoldenCase,
    GoldenFixture,
    apply_event,
    case_selection,
    live_instants,
    snapshot_state,
)

if TYPE_CHECKING:
    from pathlib import Path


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
