"""The membership folds' join order.

Over the membership scaffold's `engine__queue.waiters`: q1 gains two members at
one instant, `join_index` 0 holding element values that sort after
`join_index` 1's (`priority` `b` against `a`, `subject` p2 against p1), so a
field-first order and the engine's join order disagree. Covers both folds'
ORDER BY (membership-events and membership-state-at), `fold_row_column_names`
against the SELECT's own columns, and a corrupted emit's repeated
`(record_id, join_index)` ordered by the field tail.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from _support.conformant import assert_conformant, failing_checks

from fabulexa_forge.derivations.membership_events import (
    JOIN_INDEX_COLUMN,
    MEMBERSHIP_EVENT_COLUMNS,
    build_membership_events_sql,
    fold_row_column_names,
)
from fabulexa_forge.derivations.membership_state_at import (
    build_membership_state_at_sql,
)
from fabulexa_forge.reader.emit import open_emit

from ._fixtures import QUEUE_KIND, WAITERS, build_membership_emit, waiter

if TYPE_CHECKING:
    from pathlib import Path

FORK_PATH = "trunk"

JOINED = 100
"""The instant q1 gains both members."""

LEFT = 200
"""The instant SAME_INSTANT_WAITERS' join_index 0 member leaves."""

HORIZON = JOINED + 1
"""A state-at horizon after JOINED, where q1 holds both members."""

_FIELDS = ("subject", "priority")

SAME_INSTANT_WAITERS = (
    waiter("q1", JOINED, None, 1, ("customer", "p1"), "a"),
    waiter("q1", JOINED, LEFT, 0, ("customer", "p2"), "b"),
)
"""join_index 0 holds (p2, b) and leaves at LEFT, 1 holds (p1, a) and stays:
every field sorts against join order, and the table lists join_index 1 first."""

REPEATED_KEY_WAITERS = (
    waiter("q1", JOINED, None, 0, ("staff", "e1"), "b"),
    waiter("q1", JOINED, None, 0, ("customer", "p1"), "a"),
)
"""Two rows repeating (q1, 0), the field-later one written first. Breaks C20."""


def _event_rows(emit_dir: Path) -> list[tuple[Any, ...]]:
    """The waiters membership-events fold over _FIELDS, ordered."""
    with open_emit(emit_dir) as emit:
        sql = build_membership_events_sql(
            emit.sidecar, FORK_PATH, QUEUE_KIND, WAITERS, _FIELDS, ordered=True
        )
        return emit.query(sql, ())


def _state_rows(emit_dir: Path) -> list[tuple[Any, ...]]:
    """The waiters membership-state-at fold over _FIELDS at HORIZON, ordered."""
    with open_emit(emit_dir) as emit:
        sql = build_membership_state_at_sql(
            emit.sidecar, FORK_PATH, QUEUE_KIND, WAITERS, _FIELDS, HORIZON, ordered=True
        )
        return emit.query(sql, ())


@pytest.fixture
def same_instant_dir(tmp_path: Path) -> Path:
    """The scaffold with q1's waiters replaced by the same-instant pair."""
    return build_membership_emit(tmp_path, waiters=SAME_INSTANT_WAITERS)


def test_same_instant_pair_is_conformant(same_instant_dir: Path) -> None:
    """The same-instant pair passes C1 to C20: the order is the engine's."""
    assert_conformant(same_instant_dir)


def test_events_fold_orders_by_join_index_before_fields(
    same_instant_dir: Path,
) -> None:
    """The two joins come join_index 0 (p2, b) then 1 (p1, a); 0 leaves."""
    rows = _event_rows(same_instant_dir)
    assert [(row[1], row[3], *row[4:]) for row in rows] == [
        (JOINED, "join", 0, "customer", "p2", "b"),
        (JOINED, "join", 1, "customer", "p1", "a"),
        (LEFT, "leave", 0, "customer", "p2", "b"),
    ]


def test_state_at_fold_orders_by_join_index_before_fields(
    same_instant_dir: Path,
) -> None:
    """At HORIZON q1 holds join_index 0 (p2, b), then 1 (p1, a)."""
    rows = _state_rows(same_instant_dir)
    assert [(row[0], *row[2:]) for row in rows] == [
        ("q1", 0, "customer", "p2", "b"),
        ("q1", 1, "customer", "p1", "a"),
    ]


@pytest.mark.parametrize(
    ("fields", "payload"),
    [
        ((), ()),
        (("priority",), ("elem__priority",)),
        (("subject",), ("member__subject__kind", "member__subject__id")),
    ],
    ids=["no-fields", "scalar", "reference"],
)
def test_join_index_is_fifth_and_matches_the_select(
    same_instant_dir: Path, fields: tuple[str, ...], payload: tuple[str, ...]
) -> None:
    """fold_row_column_names is the four-column prefix, join_index, then the
    payload columns; the fold SELECT's own columns equal it."""
    with open_emit(same_instant_dir) as emit:
        names = fold_row_column_names(emit.sidecar, QUEUE_KIND, WAITERS, fields)
        sql = build_membership_events_sql(
            emit.sidecar, FORK_PATH, QUEUE_KIND, WAITERS, fields, ordered=True
        )
        selected = emit.query_typed(sql, ()).data.column_names
    assert names == [*MEMBERSHIP_EVENT_COLUMNS, JOIN_INDEX_COLUMN, *payload]
    assert names[4] == JOIN_INDEX_COLUMN
    assert selected == names


@pytest.mark.nonconformant_emit(
    checks={"C20"},
    reason="two rows repeat one join_index: how the field tail breaks that tie "
    "is the subject",
)
def test_repeated_key_orders_by_field_tail_deterministically(
    tmp_path: Path,
) -> None:
    """Deliberately non-conformant: q1's two rows repeat join_index 0 (C20).
    The field tail orders them customer p1 before staff e1, the same on two
    independent builds."""
    runs = []
    for name in ("first", "second"):
        emit_dir = tmp_path / name
        emit_dir.mkdir()
        build_membership_emit(emit_dir, waiters=REPEATED_KEY_WAITERS)
        assert failing_checks(emit_dir) == {"C20"}
        runs.append(([row[4:] for row in _event_rows(emit_dir)], _state_rows(emit_dir)))
    expected_events = [(0, "customer", "p1", "a"), (0, "staff", "e1", "b")]
    assert runs[0][0] == expected_events
    assert [row[3:] for row in runs[0][1]] == [
        ("customer", "p1", "a"),
        ("staff", "e1", "b"),
    ]
    assert runs[0] == runs[1]
