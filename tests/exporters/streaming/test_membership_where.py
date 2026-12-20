"""Streaming `where` keys on membership streams (row-predicates.md, Claim 12): an
`elem__<f>`, `member__<f>__kind` or `member__<f>__id` key reads the
membership row itself, ungated, and keeps a binding's join and leave
together; owner keys keep the creation-constant gate and AND-join with them;
a structural membership column stays `StreamWhereColumnUnresolved`.

The fixture is `_support/role_split.py`'s emit (seven trip bindings, roles
driver / rider, member `party` over `person`; t1's driver d1 and t2's rider
r3 leave).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.corrupted_marker import mark_bundle
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.role_split import (
    BINDING_TABLE,
    PAIRING,
    membership_stream_events,
    write_role_split_emit,
)

from fabulexa_forge.errors import (
    PredicateValueOutsideDomain,
    StreamWhereColumnUnresolved,
    StreamWhereNotConstant,
)
from fabulexa_forge.notices import MATCHES_NO_ROW, column_absent_notice

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The role-split emit, built once per module."""
    dest = tmp_path_factory.mktemp("role_split")
    write_role_split_emit(dest)
    return dest


def _events(
    emit_dir: Path, where: dict[str, PredicateValue] | None
) -> list[tuple[object, ...]]:
    """(op, trip, party) of every event of the binding stream narrowed by
    `where` when given, delivery order."""
    return [
        (event.op, event.record_id, event.after["party_id"])
        for event in membership_stream_events(emit_dir, where, discard_notice_sink)
    ]


@pytest.mark.parametrize(
    ("where", "expected"),
    [
        (
            {"elem__role_name": "driver"},
            [
                ("join", "t1", "d1"),
                ("join", "t2", "d2"),
                ("join", "t3", "d1"),
                ("leave", "t1", "d1"),
            ],
        ),
        (
            {"member__party__id": "r3"},
            [("join", "t2", "r3"), ("join", "t3", "r3"), ("leave", "t2", "r3")],
        ),
    ],
    ids=["elem", "member-id"],
)
def test_element_and_member_keys_select_join_and_leave(
    emit_dir: Path,
    where: dict[str, PredicateValue],
    expected: list[tuple[object, ...]],
) -> None:
    """Each element / member key keeps exactly its bindings' join and leave
    events."""
    assert _events(emit_dir, where) == expected


def test_member_kind_inside_references_kinds_keeps_every_event(
    emit_dir: Path,
) -> None:
    """`member__party__kind: person` (every binding's) keeps the unsplit
    stream's events."""
    assert _events(emit_dir, {"member__party__kind": "person"}) == _events(
        emit_dir, None
    )


def test_member_kind_outside_references_kinds_refused(emit_dir: Path) -> None:
    """A `member__<f>__kind` value outside the field's `references_kinds` is
    refused by the shared domain check, at the stream's location."""
    with pytest.raises(
        PredicateValueOutsideDomain,
        match=r"streams\[binding\]\.where\.member__party__kind:\n  'vehicle'",
    ):
        _events(emit_dir, {"member__party__kind": "vehicle"})


def test_element_and_owner_keys_and_join(emit_dir: Path) -> None:
    """An element key and an owner constant key AND-join: the riders of
    north trips (t1, t3)."""
    assert _events(emit_dir, {"elem__role_name": "rider", "prop__city": "north"}) == [
        ("join", "t1", "r1"),
        ("join", "t1", "r2"),
        ("join", "t3", "r3"),
    ]


@pytest.mark.parametrize(
    "key",
    ["fork_path", "record_id", "join_index", "joined_sim_time", "left_sim_time"],
)
def test_structural_membership_column_unresolved(emit_dir: Path, key: str) -> None:
    """A structural membership column is not a row-selection key: the mode's
    unresolved-key error, naming the owner kind."""
    with pytest.raises(
        StreamWhereColumnUnresolved,
        match=f"stream 'binding': where key '{key}' is not a records column"
        f" of kind '{PAIRING}' that row selection can read",
    ):
        _events(emit_dir, {key: "0"})


@pytest.mark.parametrize("key", ["elem__nope", "member__other__id"])
def test_membership_key_the_table_lacks_unresolved(emit_dir: Path, key: str) -> None:
    """An element / member key the membership table lacks is unresolved on
    an unmarked bundle, naming the membership table."""
    with pytest.raises(
        StreamWhereColumnUnresolved,
        match=f"stream 'binding': where key '{key}' is not a column of"
        f" membership table '{BINDING_TABLE}' that row selection can read",
    ):
        _events(emit_dir, {key: "x"})


@pytest.mark.parametrize("key", ["elem__nope", "member__other__id"])
def test_membership_key_absent_from_marked_bundle_matches_no_row(
    tmp_path: Path, key: str
) -> None:
    """On a corrupt-marked bundle an element / member key the membership
    table lacks draws one notice naming the membership table, and the
    stream's predicate matches no row: no event (Decision 25)."""
    write_role_split_emit(tmp_path)
    sink = RecordingNoticeSink()
    events = membership_stream_events(
        mark_bundle(tmp_path), {"elem__role_name": "driver", key: "x"}, sink
    )
    assert sink.notices == [
        column_absent_notice(
            BINDING_TABLE, key, "stream 'binding' (where)", MATCHES_NO_ROW
        )
    ]
    assert events == []


def test_owner_tracked_key_refused(emit_dir: Path) -> None:
    """An owner tracked key beside an element key is still refused
    not-constant."""
    with pytest.raises(StreamWhereNotConstant, match="tracked"):
        _events(emit_dir, {"elem__role_name": "driver", "prop__fare": "10"})
