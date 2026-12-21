"""Decision cases for the row-grain oracles: C7, C9, C10 and C16, and the
copy refinement.

Each case simulates one operation on the spanning fixture (`Working`) and
asserts the exact set of declaring drafts against a verdict written out by
hand. The spanning fixture pins `a01` (patient) and `b01`, `b02` (ward) with
`slice_at` 100; enum-domains patient `state__care` and engine__queue `serves`;
and names `a02` and `a03` from ward `b01`'s holders.

The copy refinement: a byte-identical copy of a row an earlier operation
already broke declares no row-local code (C7, C10, C16); a copy whose
transformed columns include a failing clause's cell does. C9 is cross-row: a
copy of a pinned row declares it, and a removal never does (Decision 14).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa
import pytest

from fabulexa_forge.corrupters.impact.oracles_rows import (
    C7Oracle,
    C9Oracle,
    C10Oracle,
    C16Oracle,
)

from ._working import draft, probe

if TYPE_CHECKING:
    from fabulexa_forge.corrupters.impact.drafts import CheckOracle

    from ._working import Working

_PATIENTS = "records__patient"
_WARDS = "records__ward"
_QUEUES = "records__engine__queue"
_HOLDERS = "membership__ward__capacity__holders"
_CLAIMS = "membership__patient__presence__claims"
_OUTPUT = "membership__patient__roles__output"
_A02 = {"record_id": "a02"}
_HOLDER_A02 = {"record_id": "b01", "join_index": 0}
_HOLDER_A03 = {"record_id": "b01", "join_index": 1}


# ---------------------------------------------------------------------------
# C7
# ---------------------------------------------------------------------------


def test_c7_active_without_deactivated_at_declares(working: Working) -> None:
    """Clearing `active` alone breaks the row's group; another cell of the
    row and a passing row's group cell do not declare."""
    breaking = draft(working.write(_PATIENTS, _A02, "active", False))
    other_cell = draft(working.write(_PATIENTS, _A02, "prop__ward", "b02"))
    passing = probe(_PATIENTS, working.row(_PATIENTS, {"record_id": "a03"}), "active")

    assert working.declared(C7Oracle(), breaking, other_cell, passing) == {0}


def test_c7_group_written_whole_does_not_declare(working: Working) -> None:
    """Deactivating with both cells written keeps the group all-or-none."""
    active = working.write(_PATIENTS, _A02, "active", False)
    deactivated = working.write(_PATIENTS, _A02, "deactivated_at", 40)

    assert working.declared(C7Oracle(), draft(active, deactivated)) == frozenset()


def test_c7_partial_reference_declares(working: Working) -> None:
    """Nulling a04's `ref_index__mother` beside a set `prop__mother`."""
    partial = draft(
        working.write(_PATIENTS, {"record_id": "a04"}, "ref_index__mother", None)
    )

    assert working.declared(C7Oracle(), partial) == {0}


def test_c7_partial_member_pair_declares(working: Working) -> None:
    """Nulling a holder's member id beside its set member kind."""
    partial = draft(working.write(_HOLDERS, _HOLDER_A02, "member__subject__id", None))

    assert working.declared(C7Oracle(), partial) == {0}


def test_c7_column_act_on_a_group_column_reaches_every_row(working: Working) -> None:
    """An earlier operation cleared a02's `active` alone; retyping
    `deactivated_at` (a column of the failing group) reaches every row, so
    it declares; retyping `prop__entered__care`, which no clause reads, does
    not."""
    working.write(_PATIENTS, _A02, "active", False)
    working.begin()
    group = draft(working.retype(_PATIENTS, "deactivated_at", "VARCHAR", pa.string()))
    unread = draft(
        working.retype(_PATIENTS, "prop__entered__care", "VARCHAR", pa.string())
    )

    assert working.declared(C7Oracle(), group, unread) == {0}


# ---------------------------------------------------------------------------
# C9
# ---------------------------------------------------------------------------


def test_c9_second_row_of_pinned_id_declares(working: Working) -> None:
    """A copy of pinned a01's row declares; a copy of unpinned a02 does not."""
    pinned = draft(working.add(_PATIENTS, working.row(_PATIENTS, {"record_id": "a01"})))
    unpinned = draft(working.add(_PATIENTS, working.row(_PATIENTS, _A02)))

    assert working.declared(C9Oracle(), pinned, unpinned) == {0}


def test_c9_pinned_row_moved_past_slice_declares(working: Working) -> None:
    """a01 created after slice_at declares; b02 moved within it does not."""
    late = draft(
        working.write(_PATIENTS, {"record_id": "a01"}, "created_sim_time", 150)
    )
    early = draft(working.write(_WARDS, {"record_id": "b02"}, "created_sim_time", 50))

    assert working.declared(C9Oracle(), late, early) == {0}


def test_c9_removal_of_a_pinned_row_never_declares(working: Working) -> None:
    """b01 carries three rows (an earlier operation's copies); removing one
    leaves the pin failing, yet only the write to a remaining row's
    created_sim_time declares."""
    b01 = working.row(_WARDS, {"record_id": "b01"})
    working.add(_WARDS, {**b01, "record_index": 90})
    working.add(_WARDS, {**b01, "record_index": 91})
    working.begin()
    removed = draft(working.remove(_WARDS, {"record_id": "b01", "record_index": 91}))
    written = draft(
        working.write(
            _WARDS, {"record_id": "b01", "record_index": 90}, "created_sim_time", 0
        )
    )

    assert working.declared(C9Oracle(), removed, written) == {1}


# ---------------------------------------------------------------------------
# C10
# ---------------------------------------------------------------------------


def test_c10_interval_ending_before_it_starts_declares(working: Working) -> None:
    """a03's holder interval [15, 10) declares; its elem__claim write and a
    valid close of a02's open interval do not."""
    backwards = draft(working.write(_HOLDERS, _HOLDER_A03, "left_sim_time", 10))
    claim = draft(working.write(_HOLDERS, _HOLDER_A03, "elem__claim", "x"))
    closed = draft(working.write(_HOLDERS, _HOLDER_A02, "left_sim_time", 40))

    assert working.declared(C10Oracle(), backwards, claim, closed) == {0}


def test_c10_interval_of_zero_length_declares(working: Working) -> None:
    """a03's holder interval [15, 15) declares; a02's closed one tick after its
    join does not."""
    empty = draft(working.write(_HOLDERS, _HOLDER_A03, "left_sim_time", 15))
    shortest = draft(working.write(_HOLDERS, _HOLDER_A02, "left_sim_time", 16))

    assert working.declared(C10Oracle(), empty, shortest) == {0}


def test_c10_interval_closed_in_order_does_not_declare(working: Working) -> None:
    """Moving a03's holder exit later keeps the interval ordered."""
    later = draft(working.write(_HOLDERS, _HOLDER_A03, "left_sim_time", 40))

    assert working.declared(C10Oracle(), later) == frozenset()


def test_c10_member_id_naming_no_record_declares(working: Working) -> None:
    """A holder naming patient a99, which has no records row."""
    dangling = draft(working.write(_HOLDERS, _HOLDER_A02, "member__subject__id", "a99"))

    assert working.declared(C10Oracle(), dangling) == {0}


def test_c10_removed_named_record_declares(working: Working) -> None:
    """Removing a02, which a holder names, declares; removing a01, which no
    membership row names, does not."""
    named = draft(working.remove(_PATIENTS, _A02))
    unnamed = draft(working.remove(_PATIENTS, {"record_id": "a01"}))

    assert working.declared(C10Oracle(), named, unnamed) == {0}


@pytest.mark.parametrize("act", ["remove", "rekey"])
def test_c10_removed_or_rekeyed_owner_declares(working: Working, act: str) -> None:
    """Queue c01 owns the one waiter row and no member pair names it: removing
    it, or re-keying it, leaves the row with no owner; the same act on c02,
    which owns none, does not declare."""
    owner, ownerless = (
        draft(
            working.remove(_QUEUES, {"record_id": queue})
            if act == "remove"
            else working.write(_QUEUES, {"record_id": queue}, "record_id", f"{queue}x")
        )
        for queue in ("c01", "c02")
    )

    assert working.declared(C10Oracle(), owner, ownerless) == {0}


def test_c10_owner_cell_naming_no_record_declares(working: Working) -> None:
    """a02's claim re-owned by a99 declares; a03's re-owned by a01 does
    not."""
    dangling = draft(working.write(_CLAIMS, _A02, "record_id", "a99"))
    resolving = draft(working.write(_CLAIMS, {"record_id": "a03"}, "record_id", "a01"))

    assert working.declared(C10Oracle(), dangling, resolving) == {0}


def test_c10_touch_off_the_ownerless_row_does_not_declare(working: Working) -> None:
    """An earlier operation re-owned a02's claim by a99; this operation's
    write to that row's claim cell, write to a03's claim and removal of a04
    (which owns and is named by nothing once its output role is gone) declare
    nothing."""
    working.write(_CLAIMS, _A02, "record_id", "a99")
    working.remove(_OUTPUT, _A02)
    working.begin()
    same_row = draft(working.write(_CLAIMS, {"record_id": "a99"}, "elem__claim", "x"))
    claim = draft(working.write(_CLAIMS, {"record_id": "a03"}, "elem__claim", "x"))
    ownerless = draft(working.remove(_PATIENTS, {"record_id": "a04"}))

    assert working.declared(C10Oracle(), same_row, claim, ownerless) == frozenset()


# ---------------------------------------------------------------------------
# C16
# ---------------------------------------------------------------------------


def test_c16_value_outside_domain_declares(working: Working) -> None:
    """An undeclared state declares; a declared state and NULL do not."""
    outside = draft(working.write(_PATIENTS, _A02, "prop__state__care", "bogus"))
    inside = draft(
        working.write(_PATIENTS, {"record_id": "a03"}, "prop__state__care", "admitted")
    )
    null = draft(
        working.write(_PATIENTS, {"record_id": "a04"}, "prop__state__care", None)
    )

    assert working.declared(C16Oracle(), outside, inside, null) == {0}


def test_c16_engine_kind_domain_declares(working: Working) -> None:
    """An engine__queue `serves` outside its author enum domain."""
    outside = draft(working.write(_QUEUES, {"record_id": "c01"}, "prop__serves", "x"))

    assert working.declared(C16Oracle(), outside) == {0}


# ---------------------------------------------------------------------------
# The copy refinement
# ---------------------------------------------------------------------------

_BROKEN_ROWS = (
    pytest.param(C7Oracle(), _PATIENTS, _A02, "active", False, "prop__ward", id="C7"),
    pytest.param(
        C10Oracle(), _HOLDERS, _HOLDER_A03, "left_sim_time", 10, "elem__claim", id="C10"
    ),
    pytest.param(
        C16Oracle(),
        _PATIENTS,
        _A02,
        "prop__state__care",
        "bogus",
        "prop__ward",
        id="C16",
    ),
)
"""(oracle, table, row, the clause cell, its failing value, a cell the
oracle's clauses do not read)."""

_BROKEN_ROW_ARGS = ("oracle", "table", "match", "column", "value", "unread")


@pytest.mark.parametrize(_BROKEN_ROW_ARGS, _BROKEN_ROWS)
def test_exact_copy_of_broken_row_declares_no_row_local_code(
    working: Working,
    oracle: CheckOracle,
    table: str,
    match: dict[str, object],
    column: str,
    value: object,
    unread: str,
) -> None:
    """An earlier operation broke the row; this operation's exact copy of
    it declares nothing, and a copy transforming only an unread column
    neither."""
    working.write(table, match, column, value)
    working.begin()
    broken = working.row(table, match)
    exact = draft(working.add(table, broken))
    unread_copy = draft(working.add(table, broken, transformed=(unread,)))

    assert working.declared(oracle, exact, unread_copy) == frozenset()


@pytest.mark.parametrize(_BROKEN_ROW_ARGS, _BROKEN_ROWS)
def test_copy_transforming_the_failing_cell_declares(
    working: Working,
    oracle: CheckOracle,
    table: str,
    match: dict[str, object],
    column: str,
    value: object,
    unread: str,
) -> None:
    """A copy whose transformed columns include the failing cell declares."""
    source = working.row(table, match)
    copy = draft(
        working.add(table, {**source, column: value}, transformed=(column, unread))
    )

    assert working.declared(oracle, copy) == {0}
