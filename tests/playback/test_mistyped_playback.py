"""Tier-1 playback over a mistyped reference: the raw id, and one closing `r`.

The bundle is the mistyped world (`_support.mistyped_world`, `slice_at` day
2): every reference of desk d01 and its visitor misspell owner `own02` as
`OWN02`, and so do the tracked references of d03, deactivated before the
tape's end. d02 is untouched. Tier 1 translates no id, so every event and
snapshot carries the misspelling itself: a constant reference and a member id
wherever they show, a tracked reference from the tape's end, where one closing
`r` brings it. A desk deleted first closes in tier 1, whose snapshot still
holds it, and not in a stream, which sends nothing after a delete.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.mistyped_world import (
    CHANGED_AT,
    COMMITMENT_KIND,
    D01_MISTYPED,
    DEACTIVATED_AT,
    JOINED_AT,
    LEFT_AT,
    ORPHAN_ID,
    REFERENCES,
    SLICE_AT,
    STYLES,
    TRACKED_REFERENCES,
    mistype,
    write_mistyped_bundle,
)
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fabulexa_forge.playback import Playback

_DESKS = PlaybackSelection(
    records=(
        RecordAtomSelection(
            kind=COMMITMENT_KIND,
            properties=REFERENCES,
            record_ids=None,
            identity=("record_id",),
        ),
    ),
    memberships=(
        MembershipAtomSelection(
            owner_kind=COMMITMENT_KIND,
            property_name="visitors",
            fields=None,
            owner_record_ids=None,
        ),
    ),
)
"""Every reference of every desk, and every visit."""


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bundle (see the module docstring)."""
    deleted = (
        mistype(f"records__{COMMITMENT_KIND}", "d03", f"prop__{name}")
        for name in TRACKED_REFERENCES
    )
    return write_mistyped_bundle(
        tmp_path_factory.mktemp("mistyped") / "world",
        STYLES["record_id"],
        [*D01_MISTYPED, *deleted],
    )


@pytest.fixture
def playback(bundle: Path) -> Iterator[Playback]:
    """A tier-1 head over the bundle, no anchor."""
    with open_emit(bundle) as emit:
        yield open_playback(emit, _DESKS, None, discard_notice_sink)


def _pairs(constant: str, tracked: str) -> dict[str, object]:
    """A desk's reference columns: its constant references' id and its
    tracked ones', every any-kind one naming an owner."""
    return {
        "prop__maker": constant,
        "prop__holder": tracked,
        "prop__subject": constant,
        "ref_kind__subject": "owner",
        "prop__head": tracked,
        "ref_kind__head": "owner",
    }


def _desk_events(playback: Playback, desk: str) -> list[tuple[str, int, object]]:
    """`desk`'s own events as (op, instant, after-image), tape order."""
    return [
        (event.op, event.event_sim_time, event.after)
        for event in playback.events(None, None)
        if event.record_id == desk and event.op in {"c", "u", "d", "r"}
    ]


def test_events_carry_the_raw_id_and_close_once(playback: Playback) -> None:
    """d01's after-images carry `OWN02` in its constant references from
    creation, and in both tracked ones in one closing `r` at `slice_at`; d02
    closes with none."""
    assert _desk_events(playback, "d01") == [
        ("c", 0, {"record_id": "d01", **_pairs(ORPHAN_ID, "own01")}),
        ("u", CHANGED_AT, {"record_id": "d01", **_pairs(ORPHAN_ID, "own02")}),
        ("r", SLICE_AT, {"record_id": "d01", **_pairs(ORPHAN_ID, ORPHAN_ID)}),
    ]
    assert _desk_events(playback, "d02") == [
        ("c", 0, {"record_id": "d02", **_pairs("own02", "own01")}),
        ("u", CHANGED_AT, {"record_id": "d02", **_pairs("own02", "own02")}),
    ]


def test_member_events_carry_the_raw_id(playback: Playback) -> None:
    """The visitor's join and its leave name `OWN02`."""
    visits = []
    for event in playback.events(None, None):
        if event.record_id == "d01" and event.op in {"join", "leave"}:
            assert event.after is not None
            visits.append(
                (event.op, event.event_sim_time, event.after["member__visitor__id"])
            )

    assert visits == [("join", JOINED_AT, ORPHAN_ID), ("leave", LEFT_AT, ORPHAN_ID)]


@pytest.mark.parametrize(
    ("at", "tracked"),
    [
        pytest.param(0, "own01", id="created"),
        pytest.param(SLICE_AT - 1, "own02", id="before_slice_at"),
        pytest.param(SLICE_AT, ORPHAN_ID, id="slice_at"),
    ],
)
def test_snapshot_carries_the_raw_id(playback: Playback, at: int, tracked: str) -> None:
    """d01's state shows `OWN02` in its constant references at every instant,
    and in its tracked ones from `slice_at`."""
    state = playback.snapshot(at).record_state(COMMITMENT_KIND).to_pylist()

    (d01,) = [row for row in state if row["record_id"] == "d01"]
    expected = _pairs(ORPHAN_ID, tracked)
    assert {column: d01[column] for column in expected} == expected


def test_member_snapshot_carries_the_raw_id(playback: Playback) -> None:
    """While the visit is open, d01's membership state names `OWN02`."""
    state = playback.snapshot(CHANGED_AT).membership_state(COMMITMENT_KIND, "visitors")

    visitors = {
        row["record_id"]: row["member__visitor__id"] for row in state.to_pylist()
    }
    assert visitors == {"d01": ORPHAN_ID, "d02": "own02"}


def _streamed_ops(bundle: Path) -> dict[str, list[tuple[str, int]]]:
    """Each desk's (op, instant) in a stream of the desks."""
    config = StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [
                {
                    "name": "desks",
                    "kind": COMMITMENT_KIND,
                    "properties": list(REFERENCES),
                }
            ],
        }
    )
    ops: dict[str, list[tuple[str, int]]] = {}
    with open_emit(bundle) as emit:
        for event in iter_stream_events(emit, config, None, discard_notice_sink):
            ops.setdefault(event.record_id, []).append((event.op, event.event_sim_time))
    return ops


def test_one_closing_event_per_mistyped_desk(bundle: Path, playback: Playback) -> None:
    """One closing `r` for d01, whose two tracked references are mistyped, in
    tier 1 and in a stream; none for d02. d03, mistyped alike but deleted
    first, closes in tier 1 alone, keeping its replay equal to the snapshot;
    its stream ends with the `d`."""
    d01 = [("c", 0), ("u", CHANGED_AT), ("r", SLICE_AT)]
    d02 = [("c", 0), ("u", CHANGED_AT)]
    d03 = [("c", 0), ("u", CHANGED_AT), ("d", DEACTIVATED_AT)]

    played = {
        desk: [(op, at) for op, at, _after in _desk_events(playback, desk)]
        for desk in ("d01", "d02", "d03")
    }

    assert played == {"d01": d01, "d02": d02, "d03": [*d03, ("r", SLICE_AT)]}
    assert _streamed_ops(bundle) == {"d01": d01, "d02": d02, "d03": d03}
