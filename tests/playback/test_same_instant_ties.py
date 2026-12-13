"""Same-instant ties in a tier-1 play (Claims 12 and 14).

The derivations doc (`docs/architecture/derivations.md` § Same-instant ties
and `docs/architecture/playback.md` § Canonical total order and entry-point-invariant `seq`) gives the rule: an instant
where a change-scope property has k `history` rows plays k `u` events in tie
order with consecutive `seq`, the last agreeing with `snapshot` at that
instant; a duplicated record's copy plays all its sub-events before the next
copy; and tier 1 publishes no `tie_ordinal` — `PlaybackEvent`'s fields are
unchanged (Decision 18).

The bundles are corrupt runs over the spanning fixture
(`SPANNING_TIE_BUNDLES`): `collide_o01` (o01 `placed@5, dispatched@30,
delivered@30`) and `copy_then_collide_o01` (o01's records row copied exactly,
then the collide). On a bundle this small the fold hands its sub-events on
already in tie order, so the tie-order test also runs with the atom's fold
handing its rows on in reverse tie order (`ties_reversed_fold`).
"""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import write_spanning_tie_bundles
from _support.fold_order import ties_reversed_fold
from _support.notices import discard_notice_sink

from fabulexa_forge.playback import (
    PlaybackEvent,
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)
from fabulexa_forge.playback import events as tier1_events

if TYPE_CHECKING:
    from pathlib import Path

_SEED = 1
_KIND = "order"
_TIE_INSTANT = 30
_STATE_COLUMN = "prop__state__fulfilment"

_SELECTION = PlaybackSelection(
    records=(
        RecordAtomSelection(
            kind=_KIND, properties=("state__fulfilment",), record_ids=None
        ),
    ),
    memberships=(),
)
"""Every order, projecting `state__fulfilment`."""


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The spanning fixture's collide and copy-then-collide bundles."""
    return write_spanning_tie_bundles(
        tmp_path_factory.mktemp("playback_ties"),
        ("collide_o01", "copy_then_collide_o01"),
        _SEED,
    )


@pytest.fixture(params=["as_built", "ties_reversed"])
def fold_order(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The atom's fold as built, or handing its rows on in reverse tie order."""
    if request.param == "ties_reversed":
        monkeypatch.setattr(
            tier1_events, "build_row_state_events_sql", ties_reversed_fold
        )


def play(emit_dir: Path, start: int | None) -> list[PlaybackEvent]:
    """A tier-1 head's answer over [start, tape end)."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_playback(emit, _SELECTION, anchor, discard_notice_sink)
        return list(head.events(start, None))


def snapshot_row(emit_dir: Path, record_id: str, at_sim_time: int) -> dict[str, object]:
    """`record_id`'s row of the tier-1 snapshot at `at_sim_time`."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_playback(emit, _SELECTION, anchor, discard_notice_sink)
        rows = head.snapshot(at_sim_time).record_state(_KIND).to_pylist()
    (row,) = [row for row in rows if row["record_id"] == record_id]
    return row


def o01_updates(events: list[PlaybackEvent]) -> list[PlaybackEvent]:
    """o01's `u` events, in play order — on both collided bundles every one
    is at the tie instant (the collide moved o01's `delivered@60` onto 30)."""
    return [e for e in events if e.record_id == "o01" and e.op == "u"]


def states(events: list[PlaybackEvent]) -> list[object]:
    """Each event's after-image `state__fulfilment`."""
    return [(e.after or {})[_STATE_COLUMN] for e in events]


@pytest.mark.usefixtures("fold_order")
def test_collide_plays_two_updates_agreeing_with_the_snapshot(
    bundles: dict[str, Path],
) -> None:
    """Claim 12: a whole-tape play gives two `u` for o01 at 30 with
    consecutive `seq`, `dispatched` then `delivered`; the second's
    after-image properties equal `snapshot(30)`'s o01 row's."""
    updates = o01_updates(play(bundles["collide_o01"], None))
    assert [e.event_sim_time for e in updates] == [_TIE_INSTANT, _TIE_INSTANT]
    assert states(updates) == ["dispatched", "delivered"]
    assert updates[1].seq == updates[0].seq + 1
    snapshot = snapshot_row(bundles["collide_o01"], "o01", _TIE_INSTANT)
    assert snapshot[_STATE_COLUMN] == "delivered"
    after = updates[1].after or {}
    properties = {
        key: value for key, value in after.items() if key.startswith("prop__")
    }
    assert properties == {key: snapshot[key] for key in properties}
    assert properties


def test_playback_event_fields_are_unchanged() -> None:
    """Decision 18: tier 1 publishes no ordinal; `PlaybackEvent`'s fields
    are exactly those it had before ties expanded."""
    assert tuple(field.name for field in dataclasses.fields(PlaybackEvent)) == (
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


def test_copies_play_contiguously(bundles: dict[str, Path]) -> None:
    """Claim 14: with o01 copied and collided, the play gives copy 1's two
    `u` at 30, then copy 2's two `u`, with consecutive `seq`."""
    updates = o01_updates(play(bundles["copy_then_collide_o01"], None))
    assert states(updates) == ["dispatched", "delivered", "dispatched", "delivered"]
    seqs = [e.seq for e in updates]
    assert seqs == list(range(seqs[0], seqs[0] + 4))


@pytest.mark.parametrize("name", ["collide_o01", "copy_then_collide_o01"])
def test_bounded_heads_keep_the_whole_play_seq(
    bundles: dict[str, Path], name: str
) -> None:
    """A bounded head from the tie instant and from one past it gives every
    event the `seq` the whole play gives it: the count fold counts the tie's
    sub-events before the bound."""
    whole = play(bundles[name], None)
    for start in (_TIE_INSTANT, _TIE_INSTANT + 1):
        bounded = play(bundles[name], start)
        assert bounded == [e for e in whole if e.event_sim_time >= start], start
