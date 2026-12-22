"""Decision cases for the reference oracles: C17 and C18.

Each case simulates one operation on the spanning fixture (`Working`) and
asserts the exact set of declaring drafts against a verdict written out by
hand. A subject is one row; an act reaches it through the cells the check
reads there, through a row the predicate resolves to (a reference target,
an owning record, a role's or a decision's subject record), or through a
column act on a column the predicate reads on that other table. Each
negative case is built so an over-declaring oracle fails it: an unrelated
subject is broken by an earlier operation, then this operation's act lands
on a cell, row or column the check does not read for the failing subject.

The spanning fixture: patients a01..a04 (a04's mother a02; every patient's
ward b01), wards b01 and b02 (capacity queues c01 and c02), queue c01 heads
a03 and owns the one waiter row (a03, `elem__eligible` b01, kinds named by
the queue's `prop__serves`), decision d01 on a03's care run 2, roles__bound
a03 at run 2 and roles__output a02 at run 1. The decisions' bindings, and a
role kept on its run under another lifecycle, run on `_bindings`' emit.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pyarrow as pa
import pytest

from fabulexa_forge.corrupters.impact.oracles_references import (
    C17Oracle,
    C18Oracle,
)
from fabulexa_forge.corrupters.state import WorkingTable
from fabulexa_forge.reader.emit import open_emit

from .._bindings import BINDINGS, WARD_ROLES, build_decision_bindings
from ._working import Working, draft, probe

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_PATIENTS = "records__patient"
_WARDS = "records__ward"
_QUEUES = "records__engine__queue"
_DECISIONS = "records__engine__decision"
_WAITERS = "membership__engine__queue__waiters"
_HOLDERS = "membership__ward__capacity__holders"
_BOUND = "membership__patient__roles__bound"
_OUTPUT = "membership__patient__roles__output"
_A01 = {"record_id": "a01"}
_A02 = {"record_id": "a02"}
_A03 = {"record_id": "a03"}
_B02 = {"record_id": "b02"}
_C01 = {"record_id": "c01"}
_D01 = {"record_id": "d01"}
_WAITER = {"record_id": "c01", "join_index": 0}
_D0 = {"record_id": "d0"}
_D1 = {"record_id": "d1"}


def _add_ward(working: Working, record_id: str, record_index: int) -> None:
    """Append a ward modelled on b02 under a fresh id and index."""
    b02 = working.row(_WARDS, _B02)
    working.add(
        _WARDS,
        {
            **b02,
            "record_id": record_id,
            "record_index": record_index,
            "presentation_id": record_id.upper(),
        },
    )


# ---------------------------------------------------------------------------
# C17: records references
# ---------------------------------------------------------------------------


def test_c17_fixed_reference_naming_no_row_declares(working: Working) -> None:
    """a02's ward written to b99 declares; a02's state cell (unread) and a
    probe of a03's resolving ward do not."""
    breaking = draft(working.write(_PATIENTS, _A02, "prop__ward", "b99"))
    unread = draft(working.write(_PATIENTS, _A02, "prop__state__care", "waiting"))
    passing = probe(_PATIENTS, working.row(_PATIENTS, _A03), "prop__ward")

    assert working.declared(C17Oracle(), breaking, unread, passing) == {0}


def test_c17_ref_index_off_its_target_declares(working: Working) -> None:
    """a02's `ref_index__ward` written to b02's index while it still names
    b01 declares; a03's ward and index moved to b02 together do not."""
    breaking = draft(working.write(_PATIENTS, _A02, "ref_index__ward", 1))
    moved = draft(
        working.write(_PATIENTS, _A03, "prop__ward", "b02"),
        working.write(_PATIENTS, _A03, "ref_index__ward", 1),
    )

    assert working.declared(C17Oracle(), breaking, moved) == {0}


def test_c17_removed_target_declares(working: Working) -> None:
    """Removing ward b02, which queue c02 names, declares; removing a01,
    which nothing names, does not."""
    named = draft(working.remove(_WARDS, _B02))
    unnamed = draft(working.remove(_PATIENTS, _A01))

    assert working.declared(C17Oracle(), named, unnamed) == {0}


def test_c17_copied_target_declares(working: Working) -> None:
    """A copy of b02 makes c02's reference resolve to two rows; a copy of
    unnamed a01 resolves nothing."""
    named = draft(working.add(_WARDS, working.row(_WARDS, _B02)))
    unnamed = draft(working.add(_PATIENTS, working.row(_PATIENTS, _A01)))

    assert working.declared(C17Oracle(), named, unnamed) == {0}


def test_c17_reindexed_target_declares(working: Working) -> None:
    """Re-indexing b02 leaves c02's `ref_index__ward` behind; re-indexing
    unnamed a01 does not."""
    named = draft(working.write(_WARDS, _B02, "record_index", 7))
    unnamed = draft(working.write(_PATIENTS, _A01, "record_index", 9))

    assert working.declared(C17Oracle(), named, unnamed) == {0}


def test_c17_any_kind_reference_declares(working: Working) -> None:
    """c01's head kind written to ward (a03 is no ward) and d01's subject
    kind written outside its kinds each declare; c02's NULL head kind
    written back does not."""
    wrong_table = draft(working.write(_QUEUES, _C01, "ref_kind__head", "ward"))
    outside = draft(working.write(_DECISIONS, _D01, "ref_kind__subject", "bogus"))
    null_head = probe(_QUEUES, working.row(_QUEUES, {"record_id": "c02"}), "prop__head")

    assert working.declared(C17Oracle(), wrong_table, outside, null_head) == {0, 1}


def test_c17_column_act_on_a_read_column_reaches_every_row(working: Working) -> None:
    """An earlier operation broke a02's ward; retyping `ref_index__ward`,
    which the clause reads, declares; retyping `prop__entered__care` does
    not."""
    working.write(_PATIENTS, _A02, "prop__ward", "b99")
    working.begin()
    read = draft(working.retype(_PATIENTS, "ref_index__ward", "BIGINT", pa.int64()))
    unread = draft(
        working.retype(_PATIENTS, "prop__entered__care", "BIGINT", pa.int64())
    )

    assert working.declared(C17Oracle(), read, unread) == {0}


def test_c17_unread_cell_of_a_failing_row_does_not_declare(working: Working) -> None:
    """An earlier operation broke a02's ward; this operation's write to its
    state cell declares nothing."""
    working.write(_PATIENTS, _A02, "prop__ward", "b99")
    working.begin()
    unread = draft(working.write(_PATIENTS, _A02, "prop__state__care", "waiting"))

    assert working.declared(C17Oracle(), unread) == frozenset()


# ---------------------------------------------------------------------------
# C17: the ids_of_kind_in element and member kinds
# ---------------------------------------------------------------------------


def test_c17_element_naming_no_row_declares(working: Working) -> None:
    """The waiter's `elem__eligible` written to b99 declares."""
    dangling = draft(working.write(_WAITERS, _WAITER, "elem__eligible", "b99"))

    assert working.declared(C17Oracle(), dangling) == {0}


def test_c17_element_naming_rows_that_resolve_does_not_declare(
    working: Working,
) -> None:
    """`elem__eligible` written to `b01,b02`: each id is a ward row."""
    both = draft(working.write(_WAITERS, _WAITER, "elem__eligible", "b01,b02"))

    assert working.declared(C17Oracle(), both) == frozenset()


def test_c17_owner_kind_cell_declares(working: Working) -> None:
    """The owning queue's `prop__serves` written to patient, outside the
    element's references_kinds, declares through the owning row."""
    owner = draft(working.write(_QUEUES, _C01, "prop__serves", "patient"))

    assert working.declared(C17Oracle(), owner) == {0}


def test_c17_owner_removed_declares(working: Working) -> None:
    """An earlier operation pointed ward b01 at queue c02 (no records
    reference names c01 since); removing c01 leaves the element with no
    owning row; removing c02's unrelated decision does not declare."""
    working.write(_WARDS, {"record_id": "b01"}, "prop__capacity__queue", "c02")
    working.write(_WARDS, {"record_id": "b01"}, "ref_index__capacity__queue", 1)
    working.begin()
    owner = draft(working.remove(_QUEUES, _C01))
    unrelated = draft(working.remove(_DECISIONS, _D01))

    assert working.declared(C17Oracle(), owner, unrelated) == {0}


def _element_only_ward(working: Working) -> None:
    """An earlier operation's ward b03, which only the element names."""
    _add_ward(working, "b03", 2)
    working.write(_WAITERS, _WAITER, "elem__eligible", "b01,b03")
    working.begin()


def test_c17_element_target_removed_declares(working: Working) -> None:
    """Removing b03 declares through the element's exploded ids; removing
    unnamed a01 does not."""
    _element_only_ward(working)
    removed = draft(working.remove(_WARDS, {"record_id": "b03"}))
    unnamed = draft(working.remove(_PATIENTS, _A01))

    assert working.declared(C17Oracle(), removed, unnamed) == {0}


def test_c17_element_target_copied_does_not_declare(working: Working) -> None:
    """An element id needs a row, not exactly one: a copy of b03 leaves it
    resolving."""
    _element_only_ward(working)
    copied = draft(working.add(_WARDS, working.row(_WARDS, {"record_id": "b03"})))

    assert working.declared(C17Oracle(), copied) == frozenset()


def test_c17_column_act_on_the_named_owner_column_declares(
    working: Working,
) -> None:
    """An earlier operation broke the element; retyping the owner's
    `prop__serves` reaches every element row; retyping the owner's
    `prop__ward`, which the element does not read, does not."""
    working.write(_WAITERS, _WAITER, "elem__eligible", "b99")
    working.begin()
    named = draft(working.retype(_QUEUES, "prop__serves", "VARCHAR", pa.string()))
    unnamed = draft(working.retype(_QUEUES, "prop__ward", "VARCHAR", pa.string()))

    assert working.declared(C17Oracle(), named, unnamed) == {0}


def test_c17_element_skipped_when_its_owner_column_fails_c3(
    working: Working,
) -> None:
    """With `prop__serves` renamed the element fails C3, so `validate`
    skips it: neither the rename nor a dangling element write declares."""
    renamed = draft(working.rename(_QUEUES, "prop__serves", "prop__covers"))
    dangling = draft(working.write(_WAITERS, _WAITER, "elem__eligible", "b99"))

    assert working.declared(C17Oracle(), renamed, dangling) == frozenset()


def test_c17_member_kind_outside_its_kinds_declares(working: Working) -> None:
    """A waiter's member kind written to ward declares; a holder's member
    kind written back does not."""
    outside = draft(working.write(_WAITERS, _WAITER, "member__subject__kind", "ward"))
    holder = working.row(_HOLDERS, {"record_id": "b01", "join_index": 0})
    passing = probe(_HOLDERS, holder, "member__subject__kind")

    assert working.declared(C17Oracle(), outside, passing) == {0}


# ---------------------------------------------------------------------------
# C18: lifecycle rows, history states and table entries
# ---------------------------------------------------------------------------


def test_c18_lifecycle_row_declares(working: Working) -> None:
    """a02's run written negative and a04's state outside the lifecycle
    declare; a03's entered moved later does not."""
    negative = draft(working.write(_PATIENTS, _A02, "prop__run__care", -1))
    outside = draft(
        working.write(_PATIENTS, {"record_id": "a04"}, "prop__state__care", "bogus")
    )
    later = draft(working.write(_PATIENTS, _A03, "prop__entered__care", 31))

    assert working.declared(C18Oracle(), negative, outside, later) == {0, 1}


def test_c18_run_retyped_to_text_that_casts_does_not_declare(
    working: Working,
) -> None:
    """Retyping `prop__run__care` to VARCHAR keeps every run castable."""
    retyped = draft(
        working.retype(_PATIENTS, "prop__run__care", "VARCHAR", pa.string())
    )

    assert working.declared(C18Oracle(), retyped) == frozenset()


def test_c18_run_that_does_not_cast_declares(working: Working) -> None:
    """After the retype, a02's run written to `x` fails the run cast: the
    write and the retype (a column C18 reads) both declare."""
    retyped = draft(
        working.retype(_PATIENTS, "prop__run__care", "VARCHAR", pa.string())
    )
    uncast = draft(working.write(_PATIENTS, _A02, "prop__run__care", "x"))

    assert working.declared(C18Oracle(), retyped, uncast) == {0, 1}


def test_c18_history_state_outside_the_lifecycle_declares(working: Working) -> None:
    """a02's state__care row at 15 written to bogus declares; a03's at 22
    written to another state and a02's run__care row written to bogus do
    not."""
    outside = draft(
        working.write(
            "history",
            {"record_id": "a02", "property": "state__care", "sim_time": 15},
            "value",
            "bogus",
        )
    )
    inside = draft(
        working.write(
            "history",
            {"record_id": "a03", "property": "state__care", "sim_time": 22},
            "value",
            "admitted",
        )
    )
    run_row = draft(
        working.write(
            "history",
            {"record_id": "a02", "property": "run__care", "sim_time": 5},
            "value",
            "bogus",
        )
    )

    assert working.declared(C18Oracle(), outside, inside, run_row) == {0}


def test_c18_dropped_lifecycle_column_declares_the_entry(working: Working) -> None:
    """Dropping `prop__entered__care` leaves the lifecycle block short;
    dropping ward `prop__name` does not."""
    dropped = draft(working.drop(_PATIENTS, "prop__entered__care"))
    unread = draft(working.drop(_WARDS, "prop__name"))

    assert working.declared(C18Oracle(), dropped, unread) == {0}


def test_c18_unread_cell_of_a_failing_row_does_not_declare(working: Working) -> None:
    """An earlier operation broke a02's run; this operation's write to its
    ward declares nothing."""
    working.write(_PATIENTS, _A02, "prop__run__care", -1)
    working.begin()
    unread = draft(working.write(_PATIENTS, _A02, "prop__ward", "b02"))

    assert working.declared(C18Oracle(), unread) == frozenset()


# ---------------------------------------------------------------------------
# C18: roles rows
# ---------------------------------------------------------------------------


def test_c18_role_run_out_of_bounds_declares(working: Working) -> None:
    """a03's bound role at run 5 (a03 has run 2) declares; a02's output
    role written back does not."""
    beyond = draft(working.write(_BOUND, _A03, "elem__run", 5))
    passing = probe(_OUTPUT, working.row(_OUTPUT, _A02), "elem__run")

    assert working.declared(C18Oracle(), beyond, passing) == {0}


def test_c18_role_reached_through_its_owner_run(working: Working) -> None:
    """An earlier operation removed decision d01; a03's run written to 1
    leaves its bound role (run 2) out of bounds; a02's run raised to 2
    keeps its output role (run 1) inside."""
    working.remove(_DECISIONS, _D01)
    working.begin()
    lowered = draft(working.write(_PATIENTS, _A03, "prop__run__care", 1))
    raised = draft(working.write(_PATIENTS, _A02, "prop__run__care", 2))

    assert working.declared(C18Oracle(), lowered, raised) == {0}


def test_c18_role_reached_through_its_owner_removed(working: Working) -> None:
    """An earlier operation removed decision d01; removing a02 leaves its
    output role with no owner; removing a01, which holds no role, does
    not."""
    working.remove(_DECISIONS, _D01)
    working.begin()
    owner = draft(working.remove(_PATIENTS, _A02))
    roleless = draft(working.remove(_PATIENTS, _A01))

    assert working.declared(C18Oracle(), owner, roleless) == {0}


def test_c18_role_reached_through_a_column_act_on_the_owner_run(
    working: Working,
) -> None:
    """An earlier operation broke a03's bound role; retyping the owner's
    `prop__run__care` reaches it; retyping the owner's `prop__ward` does
    not."""
    working.write(_BOUND, _A03, "elem__run", 5)
    working.begin()
    run = draft(working.retype(_PATIENTS, "prop__run__care", "BIGINT", pa.int64()))
    ward = draft(working.retype(_PATIENTS, "prop__ward", "VARCHAR", pa.string()))

    assert working.declared(C18Oracle(), run, ward) == {0}


@pytest.mark.parametrize(
    ("column", "value"),
    [
        pytest.param("elem__role_name", "placment", id="role_misspelt"),
        pytest.param("elem__role_name", None, id="role_emptied"),
        pytest.param("elem__role_name", "newborn", id="role_of_other_collection"),
        pytest.param("member__bound__kind", "patient", id="kind_changed"),
    ],
)
def test_c18_undeclared_role_declares(
    working: Working, column: str, value: str | None
) -> None:
    """a03's bound role `placement` (a ward) under a name `care` does not
    declare in this collection, or of another kind, declares; another ward
    bound does not."""
    breaking = draft(working.write(_BOUND, _A03, column, value))
    other_ward = draft(working.write(_BOUND, _A03, "member__bound__id", "b02"))

    assert working.declared(C18Oracle(), breaking, other_ward) == {0}


def test_c18_run_cell_of_an_undeclared_role_does_not_declare(
    working: Working,
) -> None:
    """An earlier operation misspelt a03's bound role; this operation's run
    written inside its bound touches a clause that holds."""
    working.write(_BOUND, _A03, "elem__role_name", "placment")
    working.begin()
    run = draft(working.write(_BOUND, _A03, "elem__run", 1))

    assert working.declared(C18Oracle(), run) == frozenset()


@pytest.mark.parametrize("column", ["elem__run", "elem__role_name", "elem__lifecycle"])
def test_c18_roles_entry_lacking_a_read_column_declares(
    working: Working, column: str
) -> None:
    """With a column C18 reads dropped the entry fails, so the drop declares; a
    member kind written outside the role's, in a row then unread, does not."""
    dropped = draft(working.drop(_BOUND, column))
    unread = draft(working.write(_BOUND, _A03, "member__bound__kind", "patient"))

    assert working.declared(C18Oracle(), dropped, unread) == {0}


def test_c18_empty_roles_entry_lacking_a_read_column_does_not_declare(
    working: Working,
) -> None:
    """An earlier operation removed the one bound role: no row breaks anything
    when its table loses `elem__role_name`."""
    working.remove(_BOUND, _A03)
    working.begin()
    renamed = draft(working.rename(_BOUND, "elem__role_name", "elem__role"))

    assert working.declared(C18Oracle(), renamed) == frozenset()


# ---------------------------------------------------------------------------
# C18: decision bindings
# ---------------------------------------------------------------------------


@pytest.fixture
def bindings(tmp_path: Path) -> Iterator[Working]:
    """The decision-binding emit (`_bindings`) as a fresh working set."""
    build_decision_bindings(tmp_path)
    with open_emit(tmp_path) as emit:
        opened = Working(emit)
        try:
            yield opened
        finally:
            opened.close()


def test_c18_role_moved_to_another_lifecycle_declares(bindings: Working) -> None:
    """w0's `carer` role moved from `stay` to `billing`, which w0 runs at the
    same run and which declares no `carer`, declares."""
    moved = draft(
        bindings.write(WARD_ROLES, {"record_id": "w0"}, "elem__lifecycle", "billing")
    )

    assert bindings.declared(C18Oracle(), moved) == {0}


@pytest.mark.parametrize(
    ("column", "value"),
    [
        pytest.param("elem__role_name", "payer", id="role_of_other_lifecycle"),
        pytest.param("elem__role_name", None, id="role_emptied"),
        pytest.param("member__bound__kind", "ward", id="kind_changed"),
    ],
)
def test_c18_undeclared_binding_role_declares(
    bindings: Working, column: str, value: str | None
) -> None:
    """d0's `carer` binding under a role or kind `stay` does not declare
    declares; its bound id written does not."""
    breaking = draft(bindings.write(BINDINGS, _D0, column, value))
    bound_id = draft(bindings.write(BINDINGS, _D0, "member__bound__id", "n1"))

    assert bindings.declared(C18Oracle(), breaking, bound_id) == {0}


def test_c18_decision_entry_lacking_its_lifecycle_declares_once(
    bindings: Working,
) -> None:
    """With the decisions' `prop__lifecycle` dropped their entry fails (the
    engine clause's to declare); the bindings clause, which reads it to name
    a binding's roles, declares nothing of its own and does not fail."""
    dropped = draft(bindings.drop(_DECISIONS, "prop__lifecycle"))
    bound_id = draft(bindings.write(BINDINGS, _D0, "member__bound__id", "n1"))

    assert bindings.declared(C18Oracle(), dropped, bound_id) == {0}


def test_c18_binding_reached_through_its_decision_lifecycle(
    bindings: Working,
) -> None:
    """d0 moved to `billing`, which w0 also runs, leaves its `carer` binding
    undeclared; d1, which binds nothing, moved to `stay` does not declare."""
    moved = draft(bindings.write(_DECISIONS, _D0, "prop__lifecycle", "billing"))
    bindingless = draft(bindings.write(_DECISIONS, _D1, "prop__lifecycle", "stay"))

    assert bindings.declared(C18Oracle(), moved, bindingless) == {0}


def test_c18_binding_reached_through_its_decision_removed(
    bindings: Working,
) -> None:
    """Removing d0 leaves its binding with no lifecycle; removing d1 does
    not declare."""
    decision = draft(bindings.remove(_DECISIONS, _D0))
    bindingless = draft(bindings.remove(_DECISIONS, _D1))

    assert bindings.declared(C18Oracle(), decision, bindingless) == {0}


def test_c18_decision_cell_off_the_broken_binding_does_not_declare(
    bindings: Working,
) -> None:
    """An earlier operation misspelt d0's binding; d0's run written back and
    its `ref_index__subject` retyped, neither read for a binding, declare
    nothing; its `prop__lifecycle` retyped does."""
    bindings.write(BINDINGS, _D0, "elem__role_name", "carrer")
    bindings.begin()
    run = probe(_DECISIONS, bindings.row(_DECISIONS, _D0), "prop__run")
    index = draft(
        bindings.retype(_DECISIONS, "ref_index__subject", "BIGINT", pa.int64())
    )
    lifecycle = draft(
        bindings.retype(_DECISIONS, "prop__lifecycle", "VARCHAR", pa.string())
    )

    assert bindings.declared(C18Oracle(), run, index, lifecycle) == {2}


def test_c18_bindings_entry_lacking_the_role_column_declares(
    bindings: Working,
) -> None:
    """Dropping the bindings' `elem__role_name` fails the entry."""
    dropped = draft(bindings.drop(BINDINGS, "elem__role_name"))

    assert bindings.declared(C18Oracle(), dropped) == {0}


# ---------------------------------------------------------------------------
# C18: engine rows
# ---------------------------------------------------------------------------


def test_c18_decision_run_out_of_bounds_declares(working: Working) -> None:
    """d01's run written to 5 (a03 has run 2) declares."""
    beyond = draft(working.write(_DECISIONS, _D01, "prop__run", 5))

    assert working.declared(C18Oracle(), beyond) == {0}


def test_c18_decision_run_inside_its_bound_does_not_declare(working: Working) -> None:
    """d01's run written to 1 stays within a03's run 2."""
    inside = draft(working.write(_DECISIONS, _D01, "prop__run", 1))

    assert working.declared(C18Oracle(), inside) == frozenset()


def test_c18_decision_without_a_lifecycle_declares(working: Working) -> None:
    """A decision is held whatever its lifecycle: a NULL one fails."""
    nulled = draft(working.write(_DECISIONS, _D01, "prop__lifecycle", None))

    assert working.declared(C18Oracle(), nulled) == {0}


def test_c18_decision_reached_through_its_subject_run(working: Working) -> None:
    """An earlier operation removed a03's bound role; a03's run written to
    1 leaves d01 (run 2) out of bounds; a02's run raised to 2 does not."""
    working.remove(_BOUND, _A03)
    working.begin()
    lowered = draft(working.write(_PATIENTS, _A03, "prop__run__care", 1))
    raised = draft(working.write(_PATIENTS, _A02, "prop__run__care", 2))

    assert working.declared(C18Oracle(), lowered, raised) == {0}


def test_c18_decision_reached_through_a_column_act_on_a_subject_run(
    working: Working,
) -> None:
    """An earlier operation broke d01's run; retyping patient
    `prop__run__care` reaches it; retyping ward `prop__name` does not."""
    working.write(_DECISIONS, _D01, "prop__run", 5)
    working.begin()
    run = draft(working.retype(_PATIENTS, "prop__run__care", "BIGINT", pa.int64()))
    unread = draft(working.retype(_WARDS, "prop__name", "VARCHAR", pa.string()))

    assert working.declared(C18Oracle(), run, unread) == {0}


def test_c18_decision_run_that_does_not_cast_declares(working: Working) -> None:
    """d01's run retyped to VARCHAR casts; written to `x` it fails."""
    retyped = draft(working.retype(_DECISIONS, "prop__run", "VARCHAR", pa.string()))
    uncast = draft(working.write(_DECISIONS, _D01, "prop__run", "x"))

    assert working.declared(C18Oracle(), retyped, uncast) == {0, 1}


def test_c18_decision_entry_lacking_a_read_column_declares(working: Working) -> None:
    """Dropping d01's `prop__run` fails the entry, so every column act on
    it participates (a retype of `ref_index__subject` too); a retype of
    ward `prop__name` does not."""
    dropped = draft(working.drop(_DECISIONS, "prop__run"))
    same_entry = draft(
        working.retype(_DECISIONS, "ref_index__subject", "BIGINT", pa.int64())
    )
    other = draft(working.retype(_WARDS, "prop__name", "VARCHAR", pa.string()))

    assert working.declared(C18Oracle(), dropped, same_entry, other) == {0, 1}


def test_c18_waiter_rows_are_held_only_with_a_lifecycle(working: Working) -> None:
    """An engine__waiter table (d01's entry under the waiter kind) holds
    only rows carrying a lifecycle: a lifecycle-less row out of bounds
    does not declare, the same run on a row with a lifecycle does."""
    decisions = working.state.tables[_DECISIONS]
    d01 = working.row(_DECISIONS, _D01)
    rows = [
        {**d01, "record_id": "w01", "prop__lifecycle": None, "prop__run": 9},
        {**d01, "record_id": "w02", "record_index": 1, "prop__run": 9},
    ]
    working.state.tables["records__engine__waiter"] = WorkingTable(
        spec=replace(
            decisions.spec,
            name="records__engine__waiter",
            record_kind="engine__waiter",
        ),
        data=pa.Table.from_pylist(rows, schema=decisions.data.schema),
    )
    lifecycleless, held = (
        probe("records__engine__waiter", row, "prop__run") for row in rows
    )

    assert working.declared(C18Oracle(), lifecycleless, held) == {1}
