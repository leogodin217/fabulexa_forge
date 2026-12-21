"""Tests for derivations.membership_events.

Covers resolve_membership_columns and build_membership_events_sql over the
membership scaffold's two real collections, `engine__queue.waiters` and the
unit-capacity `desk`'s `capacity__holders`, and over its named distortion
variants. Materialized against in-process emits via the reader.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pytest
from _support.conformant import assert_conformant, failing_checks

from fabulexa_forge.derivations.membership_events import (
    EVENT_CLASS_JOIN,
    EVENT_CLASS_LEAVE,
    build_membership_events_sql,
    resolve_membership_columns,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError

from ._fixtures import (
    DESK_KIND,
    HOLDERS,
    QUEUE_KIND,
    SCAFFOLD_WAITERS,
    VARIANT_JOINED,
    WAITERS,
    build_membership_emit,
    duplicate_variant,
    inverted_variant,
    waiter,
    zero_width_variant,
)

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"

_WAITER_FIELDS = ["subject", "priority"]
_HOLDER_FIELDS = ["subject", "claim"]

_P1_JOIN = ("q1", 100, EVENT_CLASS_JOIN, "join", 0, "customer", "p1", "high")
_P1_LEAVE = ("q1", 200, EVENT_CLASS_LEAVE, "leave", 0, "customer", "p1", "high")

_WAITER_EVENTS: list[tuple[Any, ...]] = [
    _P1_JOIN,
    ("q2", 120, EVENT_CLASS_JOIN, "join", 0, "customer", "p3", "high"),
    ("q1", 200, EVENT_CLASS_JOIN, "join", 1, "staff", "e1", None),
    _P1_LEAVE,
    ("q2", 260, EVENT_CLASS_LEAVE, "leave", 0, "customer", "p3", "high"),
    ("q1", 300, EVENT_CLASS_JOIN, "join", 2, "staff", "e2", "low"),
    ("q1", 300, EVENT_CLASS_JOIN, "join", 3, "customer", "p3", "low"),
    ("q1", 300, EVENT_CLASS_JOIN, "join", 4, "customer", "p2", "low"),
]
"""The scaffold's waiters events over `subject`, `priority`: record_id,
event_sim_time, event_class, op, join_index, member__subject__kind,
member__subject__id, elem__priority."""

_HOLDER_EVENTS: list[tuple[Any, ...]] = [
    ("d1", 100, EVENT_CLASS_JOIN, "join", 0, "customer", "p1", "seat"),
    ("d2", 150, EVENT_CLASS_JOIN, "join", 0, "customer", "p2", None),
    ("d1", 250, EVENT_CLASS_JOIN, "join", 1, "staff", "e1", "seat"),
    ("d1", 250, EVENT_CLASS_LEAVE, "leave", 0, "customer", "p1", "seat"),
    ("d2", 400, EVENT_CLASS_LEAVE, "leave", 0, "customer", "p2", None),
]
"""The scaffold's holders events over `subject`, `claim`."""


def _events(
    emit_dir: Path, owner_kind: str, property_name: str, fields: list[str]
) -> list[tuple[Any, ...]]:
    """Open the emit and materialize the membership events SQL."""
    with open_emit(emit_dir) as emit:
        sql = build_membership_events_sql(
            emit.sidecar,
            FORK_PATH,
            owner_kind,
            property_name,
            fields,
            ordered=True,
        )
        return emit.query(sql, ())


def _waiter_events(emit_dir: Path) -> list[tuple[Any, ...]]:
    """The waiters events over `subject`, `priority`."""
    return _events(emit_dir, QUEUE_KIND, WAITERS, _WAITER_FIELDS)


def _resolve(
    tmp_path: Path, owner_kind: str, property_name: str, fields: list[str]
) -> tuple[str, ...]:
    """Resolve the payload columns on the scaffold emit."""
    with open_emit(build_membership_emit(tmp_path)) as emit:
        return resolve_membership_columns(
            emit.sidecar, owner_kind, property_name, fields
        )


def _assert_variant(
    tmp_path: Path,
    waiters: list[dict[str, object]],
    checks: set[str],
    expected: list[tuple[Any, ...]],
) -> None:
    """Build the waiters variant twice: each build fails exactly `checks`, and
    each run returns `expected`."""
    runs = []
    for name in ("first", "second"):
        emit_dir = tmp_path / name
        emit_dir.mkdir()
        build_membership_emit(emit_dir, waiters=waiters)
        assert failing_checks(emit_dir) == checks
        runs.append(_waiter_events(emit_dir))
    assert runs == [expected, expected]


# ---------------------------------------------------------------------------
# The scaffold
# ---------------------------------------------------------------------------


def test_scaffold_passes_c1_to_c20(tmp_path: Path) -> None:
    """The shared membership scaffold, as every non-variant test builds it,
    passes C1 to C23."""
    assert_conformant(build_membership_emit(tmp_path))


# ---------------------------------------------------------------------------
# resolve_membership_columns
# ---------------------------------------------------------------------------


class TestResolveMembershipColumns:
    """resolve_membership_columns over both real collections."""

    @pytest.mark.parametrize(
        ("owner_kind", "property_name", "field"),
        [(QUEUE_KIND, WAITERS, "priority"), (DESK_KIND, HOLDERS, "claim")],
    )
    def test_scalar_field_resolves_to_its_elem_column(
        self, tmp_path: Path, owner_kind: str, property_name: str, field: str
    ) -> None:
        """A scalar field f resolves to ('record_id', 'elem__f')."""
        result = _resolve(tmp_path, owner_kind, property_name, [field])
        assert result == ("record_id", f"elem__{field}")

    @pytest.mark.parametrize(
        ("owner_kind", "property_name"),
        [(QUEUE_KIND, WAITERS), (DESK_KIND, HOLDERS)],
    )
    def test_reference_field_resolves_to_member_pair(
        self, tmp_path: Path, owner_kind: str, property_name: str
    ) -> None:
        """The reference field `subject` resolves to the member pair, kind
        first."""
        result = _resolve(tmp_path, owner_kind, property_name, ["subject"])
        assert result == ("record_id", "member__subject__kind", "member__subject__id")

    def test_empty_fields_returns_record_id_only(self, tmp_path: Path) -> None:
        """Empty fields yield ('record_id',) only."""
        assert _resolve(tmp_path, QUEUE_KIND, WAITERS, []) == ("record_id",)

    def test_declaration_order_not_fields_order(self, tmp_path: Path) -> None:
        """The result follows element-schema declaration order (the member
        pair, then elem__priority), not the order the fields are given."""
        result = _resolve(tmp_path, QUEUE_KIND, WAITERS, ["priority", "subject"])
        assert result == (
            "record_id",
            "member__subject__kind",
            "member__subject__id",
            "elem__priority",
        )

    def test_raises_export_error_on_unknown_field(self, tmp_path: Path) -> None:
        """A field with no elem__/member__ column raises ExportError."""
        with pytest.raises(ExportError, match="resolves to neither"):
            _resolve(tmp_path, QUEUE_KIND, WAITERS, ["nonexistent"])

    def test_raises_table_not_found_when_absent(self, tmp_path: Path) -> None:
        """An (owner, property) pair with no membership entry raises the
        locator's TableNotFoundError, naming the pair."""
        pair = re.escape(f"({QUEUE_KIND}, no_such_collection)")
        with pytest.raises(TableNotFoundError, match=pair):
            _resolve(tmp_path, QUEUE_KIND, "no_such_collection", [])


# ---------------------------------------------------------------------------
# build_membership_events_sql
# ---------------------------------------------------------------------------


class TestBuildMembershipEventsSql:
    """build_membership_events_sql over the scaffold."""

    def test_waiters_events(self, tmp_path: Path) -> None:
        """The waiters table unpivots to its join and leave events, in
        (event_sim_time, event_class, record_id, join_index, field tail)
        order."""
        assert _waiter_events(build_membership_emit(tmp_path)) == _WAITER_EVENTS

    def test_closed_interval_joins_and_leaves(self, tmp_path: Path) -> None:
        """A closed interval (q1's p1, 100-200) gives a join at
        joined_sim_time and a leave at left_sim_time."""
        rows = _waiter_events(build_membership_emit(tmp_path))
        assert [row for row in rows if row[6] == "p1"] == [_P1_JOIN, _P1_LEAVE]

    def test_open_interval_joins_only(self, tmp_path: Path) -> None:
        """An open interval (q1's e1, from 200) gives a join only."""
        rows = _waiter_events(build_membership_emit(tmp_path))
        assert [row for row in rows if row[6] == "e1"] == [
            ("q1", 200, EVENT_CLASS_JOIN, "join", 1, "staff", "e1", None)
        ]

    def test_join_ordered_before_leave_at_one_instant(self, tmp_path: Path) -> None:
        """At 200 q1 gains e1 and loses p1: the join comes first."""
        rows = _waiter_events(build_membership_emit(tmp_path))
        assert [row[3] for row in rows if row[1] == 200] == ["join", "leave"]

    def test_joins_at_one_instant_follow_join_order(self, tmp_path: Path) -> None:
        """q1's three joins at 300 come in join order e2, p3, p2 — join_index
        2, 3, 4 — though member__subject__kind then member__subject__id would
        order them customer p2, customer p3, staff e2."""
        rows = _events(
            build_membership_emit(tmp_path), QUEUE_KIND, WAITERS, ["subject"]
        )
        assert [row[4:] for row in rows if row[1] == 300] == [
            (2, "staff", "e2"),
            (3, "customer", "p3"),
            (4, "customer", "p2"),
        ]

    def test_times_and_classes_are_raw_integers(self, tmp_path: Path) -> None:
        """event_sim_time, event_class and join_index are integers; the owner
        and every payload column are VARCHAR or NULL."""
        for row in _waiter_events(build_membership_emit(tmp_path)):
            assert isinstance(row[1], int)
            assert isinstance(row[2], int)
            assert isinstance(row[4], int)
            assert all(
                value is None or isinstance(value, str)
                for value in (row[0], row[3], *row[5:])
            )

    def test_holders_beside_waiters_two_tables_two_owners(self, tmp_path: Path) -> None:
        """The desk's holders table beside the queue's waiters: each reads its
        own table and its own owners (d1, d2 against q1, q2)."""
        emit_dir = build_membership_emit(tmp_path)
        holders = _events(emit_dir, DESK_KIND, HOLDERS, _HOLDER_FIELDS)
        assert holders == _HOLDER_EVENTS
        assert {row[0] for row in _waiter_events(emit_dir)} == {"q1", "q2"}

    @pytest.mark.nonconformant_emit(
        checks={"C8", "C10"},
        reason="a row on a fork_path the sidecar does not declare is the row the "
        "fork_path filter must exclude",
    )
    def test_other_fork_path_excluded(self, tmp_path: Path) -> None:
        """Only the requested fork_path's intervals appear.

        Deliberately non-conformant: one waiters row sits on
        `trunk@branch_a`, a fork_path the branches list does not name, which
        breaks C8 (branch enumeration matches table data) and C10 (its owner has
        no records row there).
        """
        stray = {
            **waiter("q2", 50, None, 0, None, "stray"),
            "fork_path": "trunk@branch_a",
        }
        emit_dir = build_membership_emit(tmp_path, waiters=[*SCAFFOLD_WAITERS, stray])
        assert failing_checks(emit_dir) == {"C8", "C10"}
        assert _waiter_events(emit_dir) == _WAITER_EVENTS

    def test_unknown_field_raises_export_error(self, tmp_path: Path) -> None:
        """A selected field with no elem__/member__ column raises ExportError."""
        with pytest.raises(ExportError, match="resolves to neither"):
            _events(build_membership_emit(tmp_path), QUEUE_KIND, WAITERS, ["nope"])

    def test_absent_table_raises_table_not_found(self, tmp_path: Path) -> None:
        """An (owner, property) pair with no membership entry raises the
        locator's TableNotFoundError, naming the pair."""
        pair = re.escape(f"({QUEUE_KIND}, no_table)")
        with pytest.raises(TableNotFoundError, match=pair):
            _events(build_membership_emit(tmp_path), QUEUE_KIND, "no_table", [])


# ---------------------------------------------------------------------------
# Distortion variants: totality on non-conformant input
# ---------------------------------------------------------------------------


_P2_LATE_JOIN = (
    "q1",
    VARIANT_JOINED,
    EVENT_CLASS_JOIN,
    "join",
    5,
    "customer",
    "p2",
    "low",
)


class TestDistortionVariants:
    """build_membership_events_sql on the scaffold's named distortion variants."""

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves before it joins: the relation must be total "
        "on it",
    )
    def test_inverted_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: q1 gains p2 joined at 500, left at
        450, which breaks C10 (left_sim_time < joined_sim_time). The events
        add its leave at 450, then its join at 500."""
        leave = (
            "q1",
            VARIANT_JOINED - 50,
            EVENT_CLASS_LEAVE,
            "leave",
            5,
            "customer",
            "p2",
            "low",
        )
        _assert_variant(
            tmp_path,
            inverted_variant(SCAFFOLD_WAITERS, "q1"),
            {"C10"},
            [*_WAITER_EVENTS, leave, _P2_LATE_JOIN],
        )

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves as it joins: the relation must be total on it",
    )
    def test_zero_width_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: q1 gains p2 joined and left at 500,
        which breaks C10 (a member that joins and leaves within one instant
        has no row). The
        events add its join, then its leave, at 500."""
        leave = (
            "q1",
            VARIANT_JOINED,
            EVENT_CLASS_LEAVE,
            "leave",
            5,
            "customer",
            "p2",
            "low",
        )
        _assert_variant(
            tmp_path,
            zero_width_variant(SCAFFOLD_WAITERS, "q1"),
            {"C10"},
            [*_WAITER_EVENTS, _P2_LATE_JOIN, leave],
        )

    @pytest.mark.nonconformant_emit(
        checks={"C20"},
        reason="an interval written twice, under one join_index: the relation must "
        "be total on it",
    )
    def test_overlapping_duplicate_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: q1's p1 interval (100-200, join_index
        0) appears twice, which breaks C20 (a repeated join_index). The events
        carry p1's join and its leave twice each, identical."""
        _assert_variant(
            tmp_path,
            duplicate_variant(SCAFFOLD_WAITERS, "q1"),
            {"C20"},
            [
                _P1_JOIN,
                *_WAITER_EVENTS[:3],
                _P1_LEAVE,
                *_WAITER_EVENTS[3:],
            ],
        )
