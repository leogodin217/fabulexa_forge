"""What tier 1's record answers show: the identity surfaces and the any-kind pair.

Claim 10: `identity=None` publishes `record_id`, `presentation_id` (on a
minting kind), `record_index`, `origin` and `origin_number` in contract order —
in every `after` map, and as `record_state`'s leading columns around the
lifecycle triple, `presentation_id` second. A narrower `identity` narrows both
halves and changes no event, order or `seq`. No golden fixture mints a
`presentation_id`, so the minting kind here (`device`, built through the fold
scaffold) is the only evidence of its place.

Claim 8: a selected any-kind reference carries `ref_kind__<p>` right after
`prop__<p>` in the event after-image, equal to `record_state`'s pair at the same
instant (`engine__queue.head` on the spanning fixture); `ref_kind__<p>` is
never selectable alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import history_row
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning
from derivations._fold_emits import fold_type, record_row, tracked, write_fold_emit

from fabulexa_forge.playback import (
    PlaybackError,
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
)

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.playback import PlaybackEvent

DEVICE = "device"
"""The minting kind: a BIGINT presentation_id and a tracked `serial`."""

ORDER = "order"
QUEUE = "engine__queue"

LIFECYCLE = ("created_sim_time", "active", "deactivated_at")
DECLARED_IDENTITY = ("record_index", "origin", "origin_number")
HORIZON = 100
"""A snapshot instant past both worlds' last event."""


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean spanning fixture, written once per module."""
    path = tmp_path_factory.mktemp("spanning")
    write_spanning(path, None)
    return path


@pytest.fixture(scope="module")
def device_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`device` minting presentation_id: dev01 created at 10, its serial changed
    at 30; dev02 created at 20."""
    return write_fold_emit(
        tmp_path_factory.mktemp("device"),
        fold_type(DEVICE, (tracked("serial"),), presentation_id_type="BIGINT"),
        [
            record_row(
                "dev01",
                created=10,
                last_mutation=30,
                record_index=0,
                props={"serial": "b"},
                presentation_id=101,
            ),
            record_row(
                "dev02",
                created=20,
                last_mutation=20,
                record_index=1,
                props={"serial": "c"},
                presentation_id=102,
            ),
        ],
        [
            history_row(DEVICE, "dev01", "serial", 10, "a"),
            history_row(DEVICE, "dev01", "serial", 30, "b"),
            history_row(DEVICE, "dev02", "serial", 20, "c"),
        ],
    )


def _selection(
    kind: str,
    properties: tuple[str, ...] | None = None,
    identity: tuple[str, ...] | None = None,
) -> PlaybackSelection:
    """One record atom over `kind`, no instance restriction."""
    return PlaybackSelection(
        records=(
            RecordAtomSelection(
                kind=kind, properties=properties, record_ids=None, identity=identity
            ),
        ),
        memberships=(),
    )


def play(
    emit_dir: Path, selection: PlaybackSelection, at_sim_time: int
) -> tuple[list[PlaybackEvent], list[str], list[dict[str, object]]]:
    """The full play, and record_state(T)'s column names and rows, of the
    selection's one record atom."""
    kind = selection.records[0].kind
    with open_emit(emit_dir) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = list(playback.events(None, None))
        table = playback.snapshot(at_sim_time).record_state(kind)
    return events, table.column_names, table.to_pylist()


def _state_prefix(identity: tuple[str, ...]) -> tuple[str, ...]:
    """record_state's leading columns for a published identity: record_id,
    presentation_id when published, the lifecycle triple, the rest."""
    head = 2 if "presentation_id" in identity else 1
    return (*identity[:head], *LIFECYCLE, *identity[head:])


@pytest.mark.parametrize(
    ("world", "kind", "expected"),
    [
        ("spanning", ORDER, ("record_id", *DECLARED_IDENTITY)),
        ("device", DEVICE, ("record_id", "presentation_id", *DECLARED_IDENTITY)),
    ],
)
def test_identity_none_publishes_every_surface_in_contract_order(
    spanning_dir: Path,
    device_dir: Path,
    world: str,
    kind: str,
    expected: tuple[str, ...],
) -> None:
    """Every non-d after map leads with the surfaces; record_state leads with
    them around the lifecycle triple."""
    emit_dir = spanning_dir if world == "spanning" else device_dir
    events, columns, _rows = play(emit_dir, _selection(kind), HORIZON)
    afters = [event.after for event in events if event.after is not None]
    assert afters
    for after in afters:
        assert tuple(after)[: len(expected)] == expected
    prefix = _state_prefix(expected)
    assert tuple(columns[: len(prefix)]) == prefix


def test_minting_kind_record_state_carries_presentation_id_second(
    device_dir: Path,
) -> None:
    """On the minting kind presentation_id moves to record_state's second
    column, valued as the records row's, as is the after map's."""
    events, columns, rows = play(device_dir, _selection(DEVICE), HORIZON)
    assert columns[1] == "presentation_id"
    assert {row["record_id"]: str(row["presentation_id"]) for row in rows} == {
        "dev01": "101",
        "dev02": "102",
    }
    created = {event.record_id: event.after for event in events if event.op == "c"}
    assert {
        rid: after["presentation_id"] for rid, after in created.items() if after
    } == {
        "dev01": "101",
        "dev02": "102",
    }


def event_keys(events: list[PlaybackEvent]) -> list[tuple[object, ...]]:
    """Each event's (seq, op, record_id, event_sim_time), in play order."""
    return [(e.seq, e.op, e.record_id, e.event_sim_time) for e in events]


@pytest.mark.parametrize(
    ("world", "kind", "identity"),
    [
        ("spanning", ORDER, ("record_id", "origin")),
        ("spanning", ORDER, ("record_id",)),
        ("device", DEVICE, ("record_id", "presentation_id")),
        ("device", DEVICE, ("origin_number", "record_id")),
    ],
)
def test_narrower_identity_narrows_both_halves_and_moves_no_event(
    spanning_dir: Path,
    device_dir: Path,
    world: str,
    kind: str,
    identity: tuple[str, ...],
) -> None:
    """A named identity narrows the after maps and record_state's columns to
    those surfaces in contract order; seq, op, record_id, event_sim_time and
    both row orders are the default's."""
    emit_dir = spanning_dir if world == "spanning" else device_dir
    full_events, full_columns, full_rows = play(emit_dir, _selection(kind), HORIZON)
    events, columns, rows = play(emit_dir, _selection(kind, identity=identity), HORIZON)
    published = tuple(name for name in full_columns if name in identity)
    assert event_keys(events) == event_keys(full_events)
    for event, full_event in zip(events, full_events, strict=True):
        if event.after is None:
            continue
        assert full_event.after is not None
        assert tuple(event.after)[: len(published)] == published
        assert event.after == {
            name: value
            for name, value in full_event.after.items()
            if name in identity or name.startswith(("prop__", "ref_kind__"))
        }
    assert columns == [
        name
        for name in full_columns
        if name in identity or name not in ("presentation_id", *DECLARED_IDENTITY)
    ]
    assert [row["record_id"] for row in rows] == [row["record_id"] for row in full_rows]


def _last_after_by_instant(
    events: list[PlaybackEvent],
) -> dict[int, dict[str, dict[str, str | None]]]:
    """Per instant, each record's after map as its last event there leaves it."""
    by_instant: dict[int, dict[str, dict[str, str | None]]] = {}
    for event in events:
        if event.after is not None:
            by_instant.setdefault(event.event_sim_time, {})[event.record_id] = (
                event.after
            )
    return by_instant


def test_any_kind_pair_rides_the_after_image_and_matches_record_state(
    spanning_dir: Path,
) -> None:
    """engine__queue with properties=("head",): every non-d after ends with
    prop__head then ref_kind__head, and record_state at each event instant
    carries the same pair for the record."""
    selection = _selection(QUEUE, properties=("head",))
    events, _columns, _rows = play(spanning_dir, selection, HORIZON)
    pair = ("prop__head", "ref_kind__head")
    by_instant = _last_after_by_instant(events)
    assert any(
        after["ref_kind__head"] is not None
        for afters in by_instant.values()
        for after in afters.values()
    )
    with open_emit(spanning_dir) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        for at_sim_time, afters in by_instant.items():
            state = {
                str(row["record_id"]): row
                for row in playback.snapshot(at_sim_time)
                .record_state(QUEUE)
                .to_pylist()
            }
            for record_id, after in afters.items():
                assert tuple(after)[-2:] == pair
                assert tuple(state[record_id][name] for name in pair) == tuple(
                    after[name] for name in pair
                )


def test_ref_kind_is_never_selectable_alone(spanning_dir: Path) -> None:
    """Selecting ref_kind__head by name refuses: selecting head selects the pair."""
    with open_emit(spanning_dir) as emit:
        with pytest.raises(PlaybackError) as excinfo:
            open_playback(
                emit,
                _selection(QUEUE, properties=("ref_kind__head",)),
                None,
                discard_notice_sink,
            )
    assert str(excinfo.value) == (f"kind {QUEUE!r} has no property 'ref_kind__head'")
