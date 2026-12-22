"""Decision cases for the structural oracles: C3 and C12.

Each case simulates one operation on the spanning fixture (`Working`) and
asserts the exact set of declaring drafts against a verdict written out by
hand. A subject is a table entry and its read set the entry's column list, so
only a column act participates: every column act on an entry failing after
the operation declares, a cell act never does, and a column act on an entry
that passes never does, whatever else fails. C3 also reaches an
`ids_of_kind_in` entry (the waiters' `elem__eligible`, naming engine__queue's
`prop__serves`) through a column act on the owning kind's records table.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pyarrow as pa
import pytest

from fabulexa_forge.corrupters.impact.oracles_structural import C3Oracle, C12Oracle

from ._working import draft, probe

if TYPE_CHECKING:
    from ._working import Working

_PATIENTS = "records__patient"
_WARDS = "records__ward"
_QUEUES = "records__engine__queue"
_DECISIONS = "records__engine__decision"
_ROLES_BOUND = "membership__patient__roles__bound"


# ---------------------------------------------------------------------------
# C3
# ---------------------------------------------------------------------------


def test_c3_renamed_ref_kind_column_declares(working: Working) -> None:
    """Renaming `ref_kind__head` leaves `prop__head`'s references_kind_column
    naming no following column; renaming ward `prop__name` breaks nothing."""
    breaking = draft(working.rename(_QUEUES, "ref_kind__head", "ref_kind__lead"))
    harmless = draft(working.rename(_WARDS, "prop__name", "prop__label"))

    assert working.declared(C3Oracle(), breaking, harmless) == {0}


def test_c3_every_column_act_on_the_failing_entry_declares(working: Working) -> None:
    """The entry is the subject: a retype on the same table, after the
    breaking rename, participates too."""
    rename = draft(working.rename(_QUEUES, "ref_kind__head", "ref_kind__lead"))
    retype = draft(working.retype(_QUEUES, "prop__serves", "VARCHAR", pa.string()))

    assert working.declared(C3Oracle(), rename, retype) == {0, 1}


def test_c3_owner_column_renamed_declares_through_the_element(
    working: Working,
) -> None:
    """Renaming the queue's `prop__serves` leaves the waiters'
    `ids_of_kind_in` naming no owner column: the owner's column act
    declares."""
    renamed = draft(working.rename(_QUEUES, "prop__serves", "prop__covers"))

    assert working.declared(C3Oracle(), renamed) == {0}


def test_c3_owner_column_dropped_declares_through_the_element(
    working: Working,
) -> None:
    """Dropping the queue's `prop__serves` declares as its rename does."""
    dropped = draft(working.drop(_QUEUES, "prop__serves"))

    assert working.declared(C3Oracle(), dropped) == {0}


def test_c3_owner_column_retyped_keeps_the_element_passing(working: Working) -> None:
    """Retyping `prop__serves` keeps its name, so the element still names
    an owner column."""
    retyped = draft(working.retype(_QUEUES, "prop__serves", "VARCHAR", pa.string()))

    assert working.declared(C3Oracle(), retyped) == frozenset()


def test_c3_column_act_off_the_failing_entry_does_not_declare(
    working: Working,
) -> None:
    """An earlier operation broke the queue's entry; this operation's
    column acts on the ward and patient entries, which pass, declare
    nothing."""
    working.rename(_QUEUES, "ref_kind__head", "ref_kind__lead")
    working.begin()
    ward = draft(working.rename(_WARDS, "prop__name", "prop__label"))
    patient = draft(working.retype(_PATIENTS, "prop__ward", "VARCHAR", pa.string()))

    assert working.declared(C3Oracle(), ward, patient) == frozenset()


def test_c3_cell_act_on_the_failing_entry_does_not_declare(working: Working) -> None:
    """A cell act never changes a column list, even on a failing entry."""
    working.rename(_QUEUES, "ref_kind__head", "ref_kind__lead")
    working.begin()
    cell = probe(_QUEUES, working.row(_QUEUES, {"record_id": "c01"}), "prop__serves")

    assert working.declared(C3Oracle(), cell) == frozenset()


# ---------------------------------------------------------------------------
# C12
# ---------------------------------------------------------------------------


def test_c12_renamed_lifecycle_column_declares(working: Working) -> None:
    """Renaming patient `prop__state__care` leaves the type's lifecycle
    block incomplete; renaming ward `prop__name` breaks nothing."""
    breaking = draft(working.rename(_PATIENTS, "prop__state__care", "prop__care"))
    harmless = draft(working.rename(_WARDS, "prop__name", "prop__label"))

    assert working.declared(C12Oracle(), breaking, harmless) == {0}


def test_c12_dropped_capacity_column_declares(working: Working) -> None:
    """Dropping ward `prop__capacity__units` breaks the capacity block."""
    dropped = draft(working.drop(_WARDS, "prop__capacity__units"))

    assert working.declared(C12Oracle(), dropped) == {0}


@pytest.mark.parametrize(
    ("table", "column", "type_name", "arrow_type", "breaks"),
    [
        pytest.param(
            _WARDS, "prop__capacity__units", "VARCHAR", pa.string(), True, id="capacity"
        ),
        pytest.param(
            _PATIENTS,
            "ref_index__mother",
            "VARCHAR",
            pa.string(),
            True,
            id="link_index",
        ),
        pytest.param(
            _PATIENTS, "prop__run__care", "VARCHAR", pa.string(), True, id="run"
        ),
        pytest.param(
            _PATIENTS, "prop__mother", "VARCHAR", pa.string(), False, id="link_id"
        ),
        pytest.param(
            _PATIENTS, "prop__state__care", "VARCHAR", pa.string(), False, id="state"
        ),
        pytest.param(
            _WARDS,
            "prop__capacity__units",
            "bigint",
            pa.int64(),
            False,
            id="contract_type_respelt",
        ),
        pytest.param(
            _PATIENTS, "ref_index__ward", "VARCHAR", pa.string(), False, id="author"
        ),
        pytest.param(
            _ROLES_BOUND, "elem__run", "VARCHAR", pa.string(), False, id="roles_run"
        ),
        pytest.param(
            _DECISIONS, "prop__run", "VARCHAR", pa.string(), False, id="decision_run"
        ),
    ],
)
def test_c12_engine_column_retyped_off_its_contract_declares(
    working: Working,
    table: str,
    column: str,
    type_name: str,
    arrow_type: pa.DataType,
    breaks: bool,
) -> None:
    """A retype declares exactly when it leaves an `engine_written` column with
    a type other than its contract type. The run columns no tag marks (a roles
    `elem__run`, a decision `prop__run`) are not C12's."""
    retyped = draft(working.retype(table, column, type_name, arrow_type))

    assert working.declared(C12Oracle(), retyped) == ({0} if breaks else frozenset())


def test_c12_author_column_renamed_with_double_underscore_declares(
    working: Working,
) -> None:
    """A ward author column renamed to `prop__full__name` reads as an
    engine-written name the type does not write."""
    renamed = draft(working.rename(_WARDS, "prop__name", "prop__full__name"))

    assert working.declared(C12Oracle(), renamed) == {0}


def test_c12_column_act_off_the_failing_type_does_not_declare(
    working: Working,
) -> None:
    """An earlier operation broke ward's capacity block; renaming a patient
    author column and retyping a queue column (no type's table) declare
    nothing."""
    working.drop(_WARDS, "prop__capacity__units")
    working.begin()
    patient = draft(working.rename(_PATIENTS, "prop__ward", "prop__site"))
    queue = draft(working.retype(_QUEUES, "prop__serves", "VARCHAR", pa.string()))

    assert working.declared(C12Oracle(), patient, queue) == frozenset()


def test_c12_cell_act_on_the_failing_type_does_not_declare(working: Working) -> None:
    """A cell act on ward's table, whose entry already fails, declares
    nothing."""
    working.drop(_WARDS, "prop__capacity__units")
    working.begin()
    cell = probe(_WARDS, working.row(_WARDS, {"record_id": "b01"}), "prop__name")

    assert working.declared(C12Oracle(), cell) == frozenset()
