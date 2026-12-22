"""Tests for derivations.membership_state_at.

Covers build_membership_state_at_sql over the membership scaffold's two real
collections, the unit-capacity `desk`'s `capacity__holders` and
`engine__queue.waiters`, and over its named distortion variants. Materialized
against in-process emits via the reader.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

import pytest
from _support.conformant import assert_conformant, failing_checks

from fabulexa_forge.derivations.membership_state_at import (
    MEMBERSHIP_STATE_AT_COLUMNS,
    build_membership_state_at_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError

from ._fixtures import (
    DESK_KIND,
    HOLDERS,
    QUEUE_KIND,
    SCAFFOLD_HOLDERS,
    SCAFFOLD_WAITERS,
    VARIANT_JOINED,
    WAITERS,
    build_membership_emit,
    duplicate_variant,
    holder,
    inverted_variant,
    waiter,
    zero_width_variant,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

FORK_PATH = "trunk"

_HOLDER_FIELDS = ("subject", "claim")

_P1 = ("d1", 100, 0, "customer", "p1", "seat")
_E1 = ("d1", 250, 1, "staff", "e1", "seat")
_P2 = ("d2", 150, 0, "customer", "p2", None)
"""The scaffold's holders intervals as state-at rows over `subject`, `claim`:
record_id, joined_sim_time, join_index, member__subject__kind, member__subject__id,
elem__claim. p1 is closed 100-250, e1 open from 250, p2 closed 150-400."""


def _state_at(
    emit_dir: Path,
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...],
    horizon_ns: int,
) -> list[tuple[Any, ...]]:
    """Open the emit and materialize the membership state-at SQL."""
    with open_emit(emit_dir) as emit:
        sql = build_membership_state_at_sql(
            emit.sidecar,
            FORK_PATH,
            owner_kind,
            property_name,
            fields,
            horizon_ns,
            ordered=True,
        )
        return emit.query(sql, ())


def _holders_at(emit_dir: Path, horizon_ns: int) -> list[tuple[Any, ...]]:
    """The holders state-at over `subject`, `claim`."""
    return _state_at(emit_dir, DESK_KIND, HOLDERS, _HOLDER_FIELDS, horizon_ns)


def _assert_variant(
    tmp_path: Path,
    holders: Sequence[dict[str, object]],
    checks: set[str],
    expected: dict[int, list[tuple[Any, ...]]],
) -> None:
    """Build the holders variant twice: each build fails exactly `checks`,
    and each run returns `expected` (rows by horizon)."""
    runs = []
    for name in ("first", "second"):
        emit_dir = tmp_path / name
        emit_dir.mkdir()
        build_membership_emit(emit_dir, holders=holders)
        assert failing_checks(emit_dir) == checks
        runs.append({horizon: _holders_at(emit_dir, horizon) for horizon in expected})
    assert runs == [expected, expected]


# ---------------------------------------------------------------------------
# Containment over capacity__holders
# ---------------------------------------------------------------------------


class TestContainment:
    """build_membership_state_at_sql's containment rule over the holders."""

    @pytest.mark.parametrize(
        ("horizon", "expected"),
        [
            (100, []),
            (101, [_P1]),
            (250, [_P1, _P2]),
            (251, [_P2, _E1]),
            (400, [_P2, _E1]),
            (401, [_E1]),
        ],
    )
    def test_contains_exactly_joined_before_and_open_or_left_at_or_after(
        self, tmp_path: Path, horizon: int, expected: list[tuple[Any, ...]]
    ) -> None:
        """An interval is contained exactly when joined_sim_time < horizon and
        it is open or left_sim_time >= horizon: none at p1's join instant 100;
        p1 at 250, its leave instant, but e1, joining then, not until 251; p2
        at 400, its leave instant, not at 401; open e1 at every later
        horizon."""
        emit_dir = build_membership_emit(tmp_path)
        assert_conformant(emit_dir)
        assert _holders_at(emit_dir, horizon) == expected

    def test_left_sim_time_never_projected(self, tmp_path: Path) -> None:
        """left_sim_time is not among the leading columns, and a closed
        interval's row (p1 at 101, left 250) carries record_id, joined_sim_time,
        join_index and the selected fields, never its 250."""
        assert "left_sim_time" not in MEMBERSHIP_STATE_AT_COLUMNS
        rows = _holders_at(build_membership_emit(tmp_path), 101)
        assert rows == [_P1]


# ---------------------------------------------------------------------------
# Column shape and order
# ---------------------------------------------------------------------------


class TestShapeAndOrder:
    """The projected columns and the row order."""

    def test_scalar_field_column_shape(self, tmp_path: Path) -> None:
        """A scalar field projects as elem__<f>, cast VARCHAR."""
        rows = _state_at(
            build_membership_emit(tmp_path), DESK_KIND, HOLDERS, ("claim",), 101
        )
        assert rows == [("d1", 100, 0, "seat")]

    def test_reference_field_column_shape(self, tmp_path: Path) -> None:
        """The reference field `subject` projects as the kind/id pair, each
        VARCHAR."""
        rows = _state_at(
            build_membership_emit(tmp_path), DESK_KIND, HOLDERS, ("subject",), 251
        )
        assert rows == [("d2", 150, 0, "customer", "p2"), ("d1", 250, 1, "staff", "e1")]

    def test_empty_fields_returns_identity_and_joined_only(
        self, tmp_path: Path
    ) -> None:
        """Empty fields project record_id, joined_sim_time and join_index only."""
        rows = _state_at(build_membership_emit(tmp_path), DESK_KIND, HOLDERS, (), 251)
        assert rows == [("d2", 150, 0), ("d1", 250, 1)]

    def test_joined_sim_time_is_raw_integer(self, tmp_path: Path) -> None:
        """joined_sim_time is projected as a raw integer, not VARCHAR."""
        index = MEMBERSHIP_STATE_AT_COLUMNS.index("joined_sim_time")
        rows = _holders_at(build_membership_emit(tmp_path), 401)
        assert all(isinstance(row[index], int) for row in rows)

    def test_order_by_joined_then_record_id(self, tmp_path: Path) -> None:
        """Rows order by joined_sim_time, then record_id: q2 and q1 each gain
        a waiter at 100 (q2 written first), q1 another at 50."""
        waiters = [
            waiter("q2", 100, None, 0, ("customer", "p3"), "high"),
            waiter("q1", 100, None, 1, ("customer", "p1"), "high"),
            waiter("q1", 50, None, 0, ("staff", "e1"), "low"),
        ]
        emit_dir = build_membership_emit(tmp_path, waiters=waiters)
        assert_conformant(emit_dir)
        rows = _state_at(emit_dir, QUEUE_KIND, WAITERS, (), 200)
        assert rows == [("q1", 50, 0), ("q1", 100, 1), ("q2", 100, 0)]

    def test_joins_at_one_instant_follow_join_index(self, tmp_path: Path) -> None:
        """Ties on (joined_sim_time, record_id) break on join_index before the
        field tail: q1's joins at 300 (queue order e2, p3, p2, then a NULL
        subject) come in that order, though the field tail would order NULL,
        customer p2, customer p3, staff e2."""
        waiters = [*SCAFFOLD_WAITERS, waiter("q1", 300, None, 5, None, None)]
        emit_dir = build_membership_emit(tmp_path, waiters=waiters)
        assert_conformant(emit_dir)
        rows = _state_at(emit_dir, QUEUE_KIND, WAITERS, ("subject",), 301)
        assert [row[2:] for row in rows if row[1] == 300] == [
            (2, "staff", "e2"),
            (3, "customer", "p3"),
            (4, "customer", "p2"),
            (5, None, None),
        ]

    @pytest.mark.nonconformant_emit(
        checks={"C20"},
        reason="two rows repeat one join_index: how the field tail breaks that tie "
        "is the subject",
    )
    def test_field_tail_orders_a_repeated_join_index_nulls_first(
        self, tmp_path: Path
    ) -> None:
        """Deliberately non-conformant: q1 gains a NULL subject at 300 under
        p2's join_index 4, which breaks C20 (a repeated join_index). The tie
        on (joined_sim_time, record_id, join_index) breaks on the field
        tail, NULLS FIRST: the NULL subject before customer p2."""
        waiters = [*SCAFFOLD_WAITERS, waiter("q1", 300, None, 4, None, None)]
        emit_dir = build_membership_emit(tmp_path, waiters=waiters)
        assert failing_checks(emit_dir) == {"C20"}
        rows = _state_at(emit_dir, QUEUE_KIND, WAITERS, ("subject",), 301)
        assert [row[2:] for row in rows if row[1] == 300] == [
            (2, "staff", "e2"),
            (3, "customer", "p3"),
            (4, None, None),
            (4, "customer", "p2"),
        ]

    @pytest.mark.nonconformant_emit(
        checks={"C8", "C10"},
        reason="a row on a fork_path the sidecar does not declare is the row the "
        "fork_path filter must exclude",
    )
    def test_other_fork_path_excluded(self, tmp_path: Path) -> None:
        """Only the requested fork_path's intervals appear.

        Deliberately non-conformant: one holders row sits on
        `trunk@branch_a`, a fork_path the branches list does not name, which
        breaks C8 (branch enumeration matches table data) and C10 (its owner has
        no records row there).
        """
        stray = {
            **holder("d2", 50, None, 0, None, "stray"),
            "fork_path": "trunk@branch_a",
        }
        emit_dir = build_membership_emit(tmp_path, holders=[*SCAFFOLD_HOLDERS, stray])
        assert failing_checks(emit_dir) == {"C8", "C10"}
        assert _holders_at(emit_dir, 251) == [_P2, _E1]


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class TestErrors:
    """The builder's documented raises."""

    def test_raises_table_not_found_when_absent(self, tmp_path: Path) -> None:
        """An (owner, property) pair with no membership entry raises the
        locator's TableNotFoundError, naming the pair."""
        pair = re.escape(f"({DESK_KIND}, no_table)")
        with pytest.raises(TableNotFoundError, match=pair):
            _state_at(build_membership_emit(tmp_path), DESK_KIND, "no_table", (), 100)

    def test_raises_export_error_on_unknown_field(self, tmp_path: Path) -> None:
        """A selected field with no elem__/member__ column raises ExportError."""
        with pytest.raises(ExportError, match="resolves to neither"):
            _state_at(
                build_membership_emit(tmp_path), DESK_KIND, HOLDERS, ("nope",), 100
            )


# ---------------------------------------------------------------------------
# Distortion variants: totality on non-conformant input
# ---------------------------------------------------------------------------


class TestDistortionVariants:
    """build_membership_state_at_sql on the scaffold's named distortion
    variants, each added to d2's holders."""

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves before it joins: the relation must be total "
        "on it",
    )
    def test_inverted_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: d2 gains p2 joined at 500, left at
        450, which breaks C10 (left_sim_time < joined_sim_time). It is
        contained at no horizon: before, at and after its join only e1
        holds."""
        _assert_variant(
            tmp_path,
            inverted_variant(SCAFFOLD_HOLDERS, "d2"),
            {"C10"},
            {
                VARIANT_JOINED - 25: [_E1],
                VARIANT_JOINED: [_E1],
                VARIANT_JOINED + 1: [_E1],
            },
        )

    @pytest.mark.nonconformant_emit(
        checks={"C10"},
        reason="an interval that leaves as it joins: the relation must be total on it",
    )
    def test_zero_width_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: d2 gains p2 joined and left at 500,
        which breaks C10 (a member that joins and leaves within one instant
        has no row). It
        is contained at no horizon: at and after the instant only e1 holds."""
        _assert_variant(
            tmp_path,
            zero_width_variant(SCAFFOLD_HOLDERS, "d2"),
            {"C10"},
            {VARIANT_JOINED: [_E1], VARIANT_JOINED + 1: [_E1]},
        )

    @pytest.mark.nonconformant_emit(
        checks={"C20"},
        reason="an interval written twice, under one join_index: the relation must "
        "be total on it",
    )
    def test_overlapping_duplicate_interval(self, tmp_path: Path) -> None:
        """Deliberately non-conformant: d2's p2 interval (150-400, join_index
        0) appears twice, which breaks C20 (a repeated join_index). At 200
        each copy yields one row, identical."""
        _assert_variant(
            tmp_path,
            duplicate_variant(SCAFFOLD_HOLDERS, "d2"),
            {"C20"},
            {200: [_P1, _P2, _P2]},
        )
