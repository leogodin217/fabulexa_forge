"""Tests for derivations.state_selection.build_state_selected_at_sql (Claim 13,
the derivation): the records a `state` selector selects at the tape's end
(the records cells) and at a horizon (the `history` as-of winner).

The ward world is `_support.ward_world`'s (its docstring tells each
record's story).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.ward_world import WARD_KIND, WARD_ROWS, write_ward_emit

from fabulexa_forge.config.models import NotIn
from fabulexa_forge.derivations.state_selection import build_state_selected_at_sql
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import ColumnNotFoundError

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import PredicateValue

pytestmark = pytest.mark.conformant_emits


@pytest.fixture
def ward_emit(tmp_path: Path) -> Path:
    """The ward world, written for the test (the sweep validates it)."""
    return write_ward_emit(tmp_path)


def _selected(
    emit_dir: Path, selection: dict[str, PredicateValue], horizon: int | None
) -> list[str]:
    """The record ids `selection` selects at `horizon`, sorted, duplicates
    kept."""
    with open_emit(emit_dir) as emit:
        sql = build_state_selected_at_sql(
            emit.sidecar, "trunk", WARD_KIND, selection, horizon=horizon
        )
        return sorted(str(row[0]) for row in emit.query(sql, ()))


_ARRIVED_OR_TREATED: dict[str, PredicateValue] = {"visit": ["arrived", "treated"]}
_NOT_ARRIVED: dict[str, PredicateValue] = {"visit": NotIn(not_in=["arrived"])}
_NOT_ARRIVED_NOR_NULL: dict[str, PredicateValue] = {
    "visit": NotIn(not_in=["arrived", None])
}
_NEVER_STARTED: dict[str, PredicateValue] = {"visit": [None]}
_ARRIVED_AND_OPEN: dict[str, PredicateValue] = {
    "visit": ["arrived"],
    "billing": ["open"],
}

_SELECTIONS = {
    "arrived_or_treated": _ARRIVED_OR_TREATED,
    "not_arrived": _NOT_ARRIVED,
    "not_arrived_nor_null": _NOT_ARRIVED_NOR_NULL,
    "never_started": _NEVER_STARTED,
    "arrived_and_open": _ARRIVED_AND_OPEN,
}

_EXPECTED: dict[str, dict[int | None, list[str]]] = {
    "arrived_or_treated": {
        25: ["p1", "p2"],
        40: ["p1", "p2", "p4"],
        65: ["p2", "p4"],
        None: ["p2", "p4", "p5"],
    },
    "not_arrived": {
        25: ["p2", "p3", "p4"],
        40: ["p1", "p2", "p3"],
        65: ["p1", "p3"],
        None: ["p1", "p3"],
    },
    "not_arrived_nor_null": {
        25: ["p2"],
        40: ["p1", "p2"],
        65: ["p1"],
        None: ["p1"],
    },
    "never_started": {
        25: ["p3", "p4"],
        40: ["p3"],
        65: ["p3"],
        None: ["p3"],
    },
    "arrived_and_open": {
        25: ["p1"],
        40: ["p4"],
        65: ["p4"],
        None: ["p4", "p5"],
    },
}
"""Selection -> horizon (None: the tape's end) -> the ids selected. At 25 p1
is arrived, p2 treated, p3 and p4 never started; at 40 (p4's start,
inclusive) p1 and p2 are treated; at 65 p1 is discharged and p2 re-entered
arrived with billing paid; p5 exists only at the tape's end."""


@pytest.mark.parametrize("horizon", [25, 40, 65, None], ids=str)
@pytest.mark.parametrize("name", list(_SELECTIONS))
def test_selected_at_horizon(name: str, horizon: int | None, ward_emit: Path) -> None:
    """Each selector selects exactly the records whose state admits it: the
    records cells at the tape's end, the `history` as-of winner at a
    horizon (NULL before a late start), each record once."""
    assert _selected(ward_emit, _SELECTIONS[name], horizon) == _EXPECTED[name][horizon]


@pytest.mark.parametrize("horizon", [25, 40, 65, None], ids=str)
def test_not_in_is_the_complement(horizon: int | None, ward_emit: Path) -> None:
    """`[arrived]` and `{not_in: [arrived]}` split the records existing at the
    horizon: disjoint, their union every record created by then."""
    positive = _selected(ward_emit, {"visit": ["arrived"]}, horizon)
    complement = _selected(ward_emit, _NOT_ARRIVED, horizon)
    existing = [
        str(row["record_id"])
        for row in WARD_ROWS
        if horizon is None or int(str(row["created_sim_time"])) <= horizon
    ]

    assert set(positive).isdisjoint(complement)
    assert sorted(positive + complement) == existing


def test_absent_state_column_raises(ward_emit: Path) -> None:
    """A `prop__state__<L>` the records table lacks raises
    ColumnNotFoundError naming the column."""
    with pytest.raises(ColumnNotFoundError, match="prop__state__shift"):
        _selected(ward_emit, {"shift": ["on"]}, None)
