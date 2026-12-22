"""`join_index` on membership answers (claim 11) and the snapshot instance axis
(claim 13).

Claim 11: an owner holding two equal rows open at once, one of them leaving
(the membership scaffold's d1): ⊕ keyed on (record_id, payload) finds two
candidate rows for the `leave`, ⊕ keyed on (record_id, join_index) removes
exactly one and reproduces the snapshot after it. On the bed world each of
t002's `leave`s carries its `join`'s typed `join_index`, the second holding's
1. On the spanning fixture at T = 30, `membership_state(courier,
capacity__holders)` lists o02 (`join_index` 0) before o01 (1), the engine's join
order though o01 sorts first by field value, the two `join`s in the same order. `join_index` is None on every record event and the after
map's decimal string on every membership event.

Claim 13: `record_ids` / `owner_record_ids` restrict `record_state` /
`membership_state` at every instant; every surviving row equals its
unrestricted row; `seek(T)`'s two halves name the same instances.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning
from derivations._fixtures import DESK_KIND, build_membership_emit, holder
from recipes._recipe_fixture import build_recipe_emit

from exporters.streaming._helpers import HOLDERS
from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtom,
    RecordAtomSelection,
    open_emit,
    open_playback,
)

from ._golden_cases import (
    EVERY_ATOM,
    FIXTURES,
    GoldenCase,
    GoldenFixture,
    apply_event,
    case_selection,
    live_instants,
    snapshot_state,
)

if TYPE_CHECKING:
    from pathlib import Path

    import pyarrow

    from fabulexa_forge.playback import PlaybackSnapshot

LEAVE_AT = 150
"""d1's join_index-1 row leaves here, its join_index-0 twin still open."""

EQUAL_HOLDERS = (
    holder("d1", 100, None, 0, ("customer", "p1"), "seat"),
    holder("d1", 110, LEAVE_AT, 1, ("customer", "p1"), "seat"),
)
"""d1 holds two equal rows from 110; the second leaves at LEAVE_AT."""

SPANNING = next(fixture for fixture in FIXTURES if fixture.name == "spanning")


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean spanning fixture, written once per module."""
    path = tmp_path_factory.mktemp("spanning")
    write_spanning(path, None)
    return path


def _memberships(
    owner_kind: str, owner_record_ids: frozenset[str] | None = None
) -> PlaybackSelection:
    """One full-field capacity__holders atom over `owner_kind`."""
    return PlaybackSelection(
        records=(),
        memberships=(
            MembershipAtomSelection(
                owner_kind=owner_kind,
                property_name=HOLDERS,
                fields=None,
                owner_record_ids=owner_record_ids,
            ),
        ),
    )


def _records(kind: str, record_ids: frozenset[str] | None = None) -> PlaybackSelection:
    """One full-property record atom over `kind`."""
    return PlaybackSelection(
        records=(
            RecordAtomSelection(kind=kind, properties=None, record_ids=record_ids),
        ),
        memberships=(),
    )


def _payload(row: dict[str, object]) -> dict[str, object]:
    """A containment row's payload: every column but its key and join time."""
    return {
        name: value
        for name, value in row.items()
        if name not in ("record_id", "join_index", "joined_sim_time")
    }


def test_join_index_keys_the_leave_of_two_equal_open_rows(tmp_path: Path) -> None:
    """The payload key cannot choose d1's leaving row; (record_id, join_index)
    removes exactly it and reproduces snapshot(LEAVE_AT)."""
    build_membership_emit(tmp_path, holders=EQUAL_HOLDERS)
    selection = _memberships(DESK_KIND)
    with open_emit(tmp_path) as emit:
        playback = open_playback(emit, selection, None, discard_notice_sink)
        before = snapshot_state(playback, selection, LEAVE_AT - 1)
        after = snapshot_state(playback, selection, LEAVE_AT)
        events = list(playback.events(LEAVE_AT, LEAVE_AT + 1))
    (leave,) = events
    assert leave.op == "leave"
    assert leave.after is not None
    (rows,) = before.values()
    candidates = [
        row
        for row in rows.values()
        if row["record_id"] == leave.record_id
        and _payload(row) == _payload(dict(leave.after))
    ]
    assert len(candidates) == 2
    apply_event(before, leave)
    assert before == after
    (remaining,) = next(iter(after.values()))
    assert remaining == ("d1", "0")


def test_bed_world_leave_carries_its_join_index(bed_world_dir: Path) -> None:
    """t002 holds s001 twice in sequence: join 0, leave 0, join 1, leave 1."""
    with open_emit(bed_world_dir) as emit:
        playback = open_playback(emit, _memberships("team"), None, discard_notice_sink)
        events = [e for e in playback.events(None, None) if e.record_id == "t002"]
    assert [(e.op, e.join_index) for e in events] == [
        ("join", 0),
        ("leave", 0),
        ("join", 1),
        ("leave", 1),
    ]


def test_spanning_holders_at_30_list_o02_before_o01(spanning_dir: Path) -> None:
    """membership_state(courier, capacity__holders) at 30 lists o02
    (join_index 0) before o01 (1) — join order, not field order — and the two
    joins come in that order."""
    with open_emit(spanning_dir) as emit:
        playback = open_playback(
            emit, _memberships("courier"), None, discard_notice_sink
        )
        rows = playback.snapshot(30).membership_state("courier", HOLDERS).to_pylist()
        joins = [e for e in playback.events(30, 31) if e.op == "join"]
    assert [(row["member__subject__id"], row["join_index"]) for row in rows] == [
        ("o02", 0),
        ("o01", 1),
    ]
    assert [
        (e.after["member__subject__id"] if e.after else None, e.join_index)
        for e in joins
    ] == [("o02", 0), ("o01", 1)]


def test_typed_join_index_is_the_after_maps_on_every_event(spanning_dir: Path) -> None:
    """None on every record event; int(after["join_index"]) on every
    membership event."""
    with open_emit(spanning_dir) as emit:
        selection = case_selection(GoldenCase(SPANNING, EVERY_ATOM), emit.sidecar)
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = list(playback.events(None, None))
    memberships = [e for e in events if not isinstance(e.atom, RecordAtom)]
    assert memberships
    for event in events:
        if isinstance(event.atom, RecordAtom):
            assert event.join_index is None
        else:
            assert event.after is not None
            assert event.join_index == int(str(event.after["join_index"]))


# ---------------------------------------------------------------------------
# Claim 13: the snapshot instance axis
# ---------------------------------------------------------------------------

BED_WORLD = next(fixture for fixture in FIXTURES if fixture.name == "bed_world")

INSTANCE_CASES = (
    (SPANNING, "order", None, frozenset({"o01"})),
    (SPANNING, "order", None, frozenset({"o01", "o03"})),
    (BED_WORLD, "team", HOLDERS, frozenset({"t002"})),
)
"""(fixture, kind, property, ids): record_ids on spanning's order;
owner_record_ids on the bed world's team.capacity__holders (t001 and t002
both hold, so the restriction removes rows)."""


@pytest.fixture(scope="module")
def bed_world_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bed world, written once per module."""
    path = tmp_path_factory.mktemp("bed_world")
    build_recipe_emit(path)
    return path


def _restricted(
    kind: str, property_name: str | None, ids: frozenset[str] | None
) -> PlaybackSelection:
    """The kind's record atom, or its membership atom, restricted to ids."""
    if property_name is None:
        return _records(kind, ids)
    return _memberships(kind, ids)


def _state_table(
    snapshot: PlaybackSnapshot, kind: str, property_name: str | None
) -> pyarrow.Table:
    """The atom's state table in the snapshot."""
    if property_name is None:
        return snapshot.record_state(kind)
    return snapshot.membership_state(kind, property_name)


@pytest.mark.parametrize(
    ("fixture", "kind", "property_name", "ids"),
    INSTANCE_CASES,
    ids=lambda value: getattr(value, "name", None),
)
def test_snapshot_keeps_only_the_restricted_instances(
    spanning_dir: Path,
    bed_world_dir: Path,
    fixture: GoldenFixture,
    kind: str,
    property_name: str | None,
    ids: frozenset[str],
) -> None:
    """At every event instant the restricted table holds only ids' rows, each
    equal to its unrestricted row, in the unrestricted order."""
    emit_dir = spanning_dir if fixture is SPANNING else bed_world_dir
    instants = live_instants(emit_dir, fixture)
    with open_emit(emit_dir) as emit:
        restricted = open_playback(
            emit, _restricted(kind, property_name, ids), None, discard_notice_sink
        )
        full = open_playback(
            emit, _restricted(kind, property_name, None), None, discard_notice_sink
        )
        tables = [
            (
                _state_table(restricted.snapshot(at), kind, property_name).to_pylist(),
                _state_table(full.snapshot(at), kind, property_name).to_pylist(),
            )
            for at in instants
        ]
    for rows, full_rows in tables:
        assert rows == [row for row in full_rows if row["record_id"] in ids]
    assert any(rows for rows, _full_rows in tables)
    assert any(len(full_rows) > len(rows) for rows, full_rows in tables)


@pytest.mark.parametrize(
    ("fixture", "kind", "property_name", "ids"),
    INSTANCE_CASES,
    ids=lambda value: getattr(value, "name", None),
)
def test_seek_halves_name_the_same_instances(
    spanning_dir: Path,
    bed_world_dir: Path,
    fixture: GoldenFixture,
    kind: str,
    property_name: str | None,
    ids: frozenset[str],
) -> None:
    """seek(T)'s snapshot and its events both name only ids' instances."""
    emit_dir = spanning_dir if fixture is SPANNING else bed_world_dir
    instants = live_instants(emit_dir, fixture)
    with open_emit(emit_dir) as emit:
        playback = open_playback(
            emit, _restricted(kind, property_name, ids), None, discard_notice_sink
        )
        for at in instants:
            position = playback.seek(at)
            table = _state_table(position.snapshot(), kind, property_name)
            snapshot_ids = {str(rid) for rid in table.column("record_id").to_pylist()}
            event_ids = {event.record_id for event in position.events()}
            assert snapshot_ids | event_ids <= ids, f"T={at}"
