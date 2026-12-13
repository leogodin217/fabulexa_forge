"""Tier 1 closes with an `r` per records row that disagrees with `history` at
the tape's end (design doc
`docs/architecture/derivations.md` § The tape's end and reconciliation
and `docs/architecture/playback.md` § One event-time line, inclusive T; the S5
design's Claim 16).

Every fold tier 1 reads (the answer, copy-ranked and count fold) passes
`TapeEndReconciliation(slice_at, live_rows_only=False)`: a whole-tape play
carries exactly one `r` per disagreeing records row, a deactivated row's and
each copy's of a duplicated record included, at `slice_at` and an ordinary
`seq`; the replay of every event up to `slice_at` equals `snapshot(slice_at)`,
which reads the cells; a head bounded past `slice_at` numbers its events
counting the `r` before its bound. `PlaybackEvent` keeps its fields.

Bundles: the spanning fixture's tape's-end bundles (`_tape_end_bundles`,
`slice_at` 100; o01's `state__fulfilment` corrupted), `null_post_slice` (o01's
cell nulled and its non-latest `dispatched`@30 moved to 110, so its `r` at 100
precedes a post-slice `u`), and the golden scenario with its deactivated room
p1's tracked `status` cell nulled.
"""

from __future__ import annotations

from dataclasses import fields
from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import null_cell, run_corrupt, write_spanning_bundles
from _support.notices import discard_notice_sink
from derivations._tape_end_bundles import SLICE_AT, TAPE_END_BUNDLES

from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.playback import PlaybackEvent, RecordAtom, open_emit, open_playback

from ._golden_cases import (
    DEACTIVATED_TRACKED_CELL,
    EVERY_ATOM,
    FIXTURES,
    GoldenCase,
    apply_event,
    case_selection,
    empty_state,
    open_case_playback,
    snapshot_state,
)

if TYPE_CHECKING:
    from pathlib import Path

_SEED = 5

_FIXTURES = {fixture.name: fixture for fixture in FIXTURES}

_NULL_POST_SLICE = "null_post_slice"
"""o01's cell nulled and its `dispatched`@30 moved to 110."""

_GOLDEN_NULL = "golden_null"
"""The golden scenario with room p1's tracked `status` cell nulled."""

_SPANNING_BUNDLES = {
    name: TAPE_END_BUNDLES[name] for name in ("null", "dropped_tail", "copied_null")
} | {_NULL_POST_SLICE: TAPE_END_BUNDLES["null"] + TAPE_END_BUNDLES["post_slice"]}
"""The spanning bundles played here, by name."""

_RECONCILED: dict[str, list[tuple[str, str]]] = {
    "clean": [],
    "null": [("order", "o01")],
    "dropped_tail": [("order", "o01")],
    "copied_null": [("order", "o01"), ("order", "o01")],
    _NULL_POST_SLICE: [("order", "o01")],
    "golden_clean": [],
    _GOLDEN_NULL: [("room", "p1")],
}
"""Bundle -> its `r` events' (kind, record_id), in play order: one per
records row whose cells disagree with `history` at `slice_at`; both o01
copies in `copied_null`, each its own way; p1, deactivated, in
`golden_null`."""

_UNDUPLICATED = sorted(set(_RECONCILED) - {"copied_null"})
"""The bundles whose snapshots key every record by record_id (a duplicated
record conditions the algebra: design doc § Mechanism 3)."""

_PLAYBACK_EVENT_FIELDS = (
    "seq",
    "op",
    "atom",
    "record_id",
    "presentation_id",
    "join_index",
    "event_sim_time",
    "ts",
    "after",
)


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Every `_RECONCILED` bundle, by name."""
    root = tmp_path_factory.mktemp("tier1_reconciliation")
    written = write_spanning_bundles(root, _SPANNING_BUNDLES, _SEED)
    golden = _FIXTURES["golden_scenario"].build(root / "golden_clean")
    written["golden_clean"] = golden
    written[_GOLDEN_NULL] = run_corrupt(
        golden, [null_cell(*DEACTIVATED_TRACKED_CELL)], root / _GOLDEN_NULL, _SEED
    )
    return written


def every_atom(bundle: str) -> GoldenCase:
    """The every-atom case over the fixture `bundle` corrupts."""
    fixture = "golden_scenario" if bundle.startswith("golden") else "spanning"
    return GoldenCase(_FIXTURES[fixture], EVERY_ATOM)


def full_play(emit_dir: Path, case: GoldenCase) -> list[PlaybackEvent]:
    """The case's whole-tape play from a fresh head."""
    with open_case_playback(emit_dir, case) as (playback, _selection):
        return list(playback.events(None, None))


def tape_end(emit_dir: Path) -> int:
    """The bundle's `slice_at`."""
    with open_emit(emit_dir) as emit:
        return branch_slice_at(emit.sidecar, "trunk")


@pytest.mark.parametrize("bundle", sorted(_RECONCILED))
def test_one_r_per_disagreeing_records_row(
    bundles: dict[str, Path], bundle: str
) -> None:
    """The play's `r` events are exactly one per disagreeing records row
    (deactivated and copies included), each at `slice_at`, and every event's
    `seq` is its ordinary position, 1..N over the play."""
    events = full_play(bundles[bundle], every_atom(bundle))
    reconciled = [event for event in events if event.op == "r"]

    assert [(event.atom, event.record_id) for event in reconciled] == [
        (RecordAtom(kind=kind), record_id) for kind, record_id in _RECONCILED[bundle]
    ]
    assert {event.event_sim_time for event in reconciled} <= {tape_end(bundles[bundle])}
    assert [event.seq for event in events] == list(range(1, len(events) + 1))


@pytest.mark.parametrize("bundle", _UNDUPLICATED)
def test_snapshot_at_slice_at_equals_the_replay(
    bundles: dict[str, Path], bundle: str
) -> None:
    """Every event up to `slice_at`, the `r` included, ⊕-ed onto the empty
    state equals `snapshot(slice_at)`, which reads the records cells (raw
    sim-time ints, as the consistency algebra compares them)."""
    with open_emit(bundles[bundle]) as emit:
        slice_at = branch_slice_at(emit.sidecar, "trunk")
        selection = case_selection(every_atom(bundle), emit.sidecar)
        playback = open_playback(emit, selection, None, discard_notice_sink)
        replayed = empty_state(selection)
        for event in playback.events(None, slice_at + 1):
            apply_event(replayed, event)

        assert replayed == snapshot_state(playback, selection, slice_at)


def test_bounded_head_counts_the_r_before_its_bound(bundles: dict[str, Path]) -> None:
    """A fresh head bounded past `slice_at` gives the whole play's events
    there, `seq` included: its count fold counts o01's `r` at 100."""
    case = every_atom(_NULL_POST_SLICE)
    play = full_play(bundles[_NULL_POST_SLICE], case)
    with open_case_playback(bundles[_NULL_POST_SLICE], case) as (playback, _selection):
        bounded = list(playback.events(SLICE_AT + 1, None))

    assert [event.op for event in play if event.event_sim_time == SLICE_AT][-1] == "r"
    assert bounded
    assert bounded == [event for event in play if event.event_sim_time > SLICE_AT]


def test_playback_event_fields_unchanged() -> None:
    """`r` adds an op value, not a field."""
    assert tuple(field.name for field in fields(PlaybackEvent)) == (
        _PLAYBACK_EVENT_FIELDS
    )
