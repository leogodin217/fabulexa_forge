"""Decision cases for the identity oracles: C19, C20, C23 and C25.

Each case simulates one operation on the spanning fixture (`Working`) and
asserts the exact set of declaring drafts against a verdict written out by
hand. C19 has a row subject (a type row's origin clauses, an engine row's
`engine` origin) and a group subject (an origin group: every numbered row
sharing origin, fork_path, origin_number and its own link), which an exact
copy breaks. C20's subject is one owner's rows of a membership table. C23's
are a records identity and a records table's index sequence. C25's is a key
group: the rows sharing a `presentation_id` within `unique_within`.

The spanning fixture: patient a01 is listed (origin_number NULL), a02 is
`generated:intake` 0, a03 `arrives:walkins` 0, a04 `made_by:patient.deliver`
0 linked to mother a02; ward b01 holds a02 (join_index 0, joined 15) and a03
(join_index 1, joined 15). Wards b01 and b02 are keyed W001 and W002, unique
within the emit; patients have no `presentation_id`.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from _support.corrupt_runs import insert_phantom, run_corrupt
from _support.typed_world import write_typed_emit

from fabulexa_forge.corrupters.impact.oracles_identity import (
    C19Oracle,
    C20Oracle,
    C23Oracle,
    C25Oracle,
)

from ._working import draft, probe

if TYPE_CHECKING:
    from pathlib import Path

    from ._working import Working

_PATIENTS = "records__patient"
_WARDS = "records__ward"
_QUEUES = "records__engine__queue"
_HOLDERS = "membership__ward__capacity__holders"
_CLAIMS = "membership__patient__presence__claims"
_A01 = {"record_id": "a01"}
_A02 = {"record_id": "a02"}
_A03 = {"record_id": "a03"}
_A04 = {"record_id": "a04"}
_B01 = {"record_id": "b01"}
_B02 = {"record_id": "b02"}
_HOLDER_0 = {"record_id": "b01", "join_index": 0}
_HOLDER_1 = {"record_id": "b01", "join_index": 1}


# ---------------------------------------------------------------------------
# C19: row clauses
# ---------------------------------------------------------------------------


def test_c19_unknown_origin_declares(working: Working) -> None:
    """a02's origin written outside the type's origins declares; its ward
    (unread) and a probe of a03's origin do not."""
    unknown = draft(working.write(_PATIENTS, _A02, "origin", "bogus"))
    unread = draft(working.write(_PATIENTS, _A02, "prop__ward", "b02"))
    passing = probe(_PATIENTS, working.row(_PATIENTS, _A03), "origin")

    assert working.declared(C19Oracle(), unknown, unread, passing) == {0}


def test_c19_origin_number_against_the_form_declares(working: Working) -> None:
    """A NULL number off the listed form and a number on it each declare;
    a02's number moved to an unused 7 does not."""
    nulled = draft(working.write(_PATIENTS, _A03, "origin_number", None))
    numbered = draft(working.write(_PATIENTS, _A01, "origin_number", 3))
    moved = draft(working.write(_PATIENTS, _A02, "origin_number", 7))

    assert working.declared(C19Oracle(), nulled, numbered, moved) == {0, 1}


def test_c19_link_off_its_declaring_entry_declares(working: Working) -> None:
    """a04's link nulled on the entry declaring it and a link set on a02's
    entry, which declares none, each declare."""
    unlinked = draft(working.write(_PATIENTS, _A04, "prop__mother", None))
    stray = draft(working.write(_PATIENTS, _A02, "prop__mother", "a01"))

    assert working.declared(C19Oracle(), unlinked, stray) == {0, 1}


def test_c19_engine_row_origin_declares(working: Working) -> None:
    """Queue c01's origin written to listed declares; c02's written back
    does not."""
    listed = draft(working.write(_QUEUES, {"record_id": "c01"}, "origin", "listed"))
    passing = probe(_QUEUES, working.row(_QUEUES, {"record_id": "c02"}), "origin")

    assert working.declared(C19Oracle(), listed, passing) == {0}


def test_c19_unread_cell_of_a_failing_row_does_not_declare(working: Working) -> None:
    """An earlier operation broke a02's origin; this operation's write to
    its ward declares nothing."""
    working.write(_PATIENTS, _A02, "origin", "bogus")
    working.begin()
    unread = draft(working.write(_PATIENTS, _A02, "prop__ward", "b02"))

    assert working.declared(C19Oracle(), unread) == frozenset()


# ---------------------------------------------------------------------------
# C19: origin groups
# ---------------------------------------------------------------------------


def test_c19_exact_copy_of_a_numbered_row_declares(working: Working) -> None:
    """An exact copy of a02 shares its origin group; an exact copy of
    listed a01 joins no group."""
    numbered = draft(working.add(_PATIENTS, working.row(_PATIENTS, _A02)))
    listed = draft(working.add(_PATIENTS, working.row(_PATIENTS, _A01)))

    assert working.declared(C19Oracle(), numbered, listed) == {0}


def test_c19_origin_moved_onto_a_used_number_declares(working: Working) -> None:
    """a03 moved to `generated:intake` keeps number 0, which a02 holds
    there: its row clauses pass, its group fails."""
    moved = draft(working.write(_PATIENTS, _A03, "origin", "generated:intake"))

    assert working.declared(C19Oracle(), moved) == {0}


def test_c19_removal_leaving_a_shared_group_declares(working: Working) -> None:
    """An earlier operation copied a02 twice; removing one copy still
    leaves two rows in the group, so it declares; removing a03, alone in
    its group, does not."""
    a02 = working.row(_PATIENTS, _A02)
    working.add(_PATIENTS, {**a02, "record_index": 90})
    working.add(_PATIENTS, {**a02, "record_index": 91})
    working.begin()
    shared = draft(working.remove(_PATIENTS, {"record_id": "a02", "record_index": 91}))
    alone = draft(working.remove(_PATIENTS, _A03))

    assert working.declared(C19Oracle(), shared, alone) == {0}


def test_c19_group_touch_off_the_failing_group_does_not_declare(
    working: Working,
) -> None:
    """An earlier operation copied a02 (its group fails); moving a03's
    number, and a04 copied as a05 linked to a03 (same origin and number,
    another link: the link is part of the key), touch groups that pass."""
    working.add(_PATIENTS, working.row(_PATIENTS, _A02))
    working.begin()
    moved = draft(working.write(_PATIENTS, _A03, "origin_number", 5))
    relinked = draft(
        working.add(
            _PATIENTS,
            {**working.row(_PATIENTS, _A04), "record_id": "a05", "prop__mother": "a03"},
            transformed=("record_id", "prop__mother"),
        )
    )

    assert working.declared(C19Oracle(), moved, relinked) == frozenset()


# ---------------------------------------------------------------------------
# C20
# ---------------------------------------------------------------------------


def test_c20_join_index_gap_declares(working: Working) -> None:
    """The second holder's join_index written to 2 leaves a gap; its claim
    (unread) does not declare."""
    gap = draft(working.write(_HOLDERS, _HOLDER_1, "join_index", 2))
    unread = draft(working.write(_HOLDERS, _HOLDER_0, "elem__claim", "x"))

    assert working.declared(C20Oracle(), gap, unread) == {0}


def test_c20_joined_time_decreasing_declares(working: Working) -> None:
    """The second holder joined at 10, before the first's 15, declares; a
    claim's joined time moved within its own single-row owner does not."""
    earlier = draft(working.write(_HOLDERS, _HOLDER_1, "joined_sim_time", 10))
    single = draft(working.write(_CLAIMS, _A02, "joined_sim_time", 16))

    assert working.declared(C20Oracle(), earlier, single) == {0}


def test_c20_joined_time_kept_in_order_does_not_declare(working: Working) -> None:
    """The second holder joined at 20, after the first's 15."""
    later = draft(working.write(_HOLDERS, _HOLDER_1, "joined_sim_time", 20))

    assert working.declared(C20Oracle(), later) == frozenset()


def test_c20_removal_declares_only_when_it_leaves_a_gap(working: Working) -> None:
    """Removing join_index 0 leaves 1 alone (a gap); removing a03's one
    claim leaves no row to order."""
    first = draft(working.remove(_HOLDERS, _HOLDER_0))
    claim = draft(working.remove(_CLAIMS, _A03))

    assert working.declared(C20Oracle(), first, claim) == {0}


def test_c20_copied_row_repeats_its_join_index(working: Working) -> None:
    """A copy of a holder row repeats its join_index."""
    copy = draft(working.add(_HOLDERS, working.row(_HOLDERS, _HOLDER_1)))

    assert working.declared(C20Oracle(), copy) == {0}


def test_c20_row_moved_to_another_owner_declares(working: Working) -> None:
    """The second holder re-owned by b02 starts b02's order at 1."""
    moved = draft(working.write(_HOLDERS, _HOLDER_1, "record_id", "b02"))

    assert working.declared(C20Oracle(), moved) == {0}


def test_c20_touch_off_the_failing_owner_does_not_declare(working: Working) -> None:
    """An earlier operation left a gap in b01's holders; a first holder row
    for b02 in the same table, and a02's claim joined later, touch owners
    whose order passes."""
    working.write(_HOLDERS, _HOLDER_1, "join_index", 2)
    working.begin()
    b02_first = draft(
        working.add(
            _HOLDERS,
            {**working.row(_HOLDERS, _HOLDER_0), "record_id": "b02"},
            transformed=("record_id",),
        )
    )
    later = draft(working.write(_CLAIMS, _A02, "joined_sim_time", 16))

    assert working.declared(C20Oracle(), b02_first, later) == frozenset()


# ---------------------------------------------------------------------------
# C23
# ---------------------------------------------------------------------------


def test_c23_identity_on_two_rows_declares(working: Working) -> None:
    """b02 re-keyed as b01 (its index kept) duplicates b01's identity; ward
    b03 appended at the next index and creation time does not."""
    b02 = working.row(_WARDS, _B02)
    rekeyed = draft(working.write(_WARDS, _B02, "record_id", "b01"))
    appended = draft(
        working.add(
            _WARDS,
            {**b02, "record_id": "b03", "record_index": 2, "presentation_id": "W003"},
            transformed=("record_id", "record_index", "presentation_id"),
        )
    )

    assert working.declared(C23Oracle(), rekeyed, appended) == {0}


def test_c23_index_gap_declares(working: Working) -> None:
    """b01's index written to 5 leaves the ward sequence 1, 5; a04 created
    later keeps the patient sequence in creation order."""
    gap = draft(working.write(_WARDS, _B01, "record_index", 5))
    later = draft(working.write(_PATIENTS, _A04, "created_sim_time", 25))

    assert working.declared(C23Oracle(), gap, later) == {0}


def test_c23_removal_declares_only_when_it_leaves_a_gap(working: Working) -> None:
    """Removing ward b01 leaves index 1 alone (a gap); removing a04, the last
    patient, leaves 0, 1, 2."""
    first = draft(working.remove(_WARDS, _B01))
    last = draft(working.remove(_PATIENTS, _A04))

    assert working.declared(C23Oracle(), first, last) == {0}


def test_c23_creation_order_reversed_declares(working: Working) -> None:
    """a03 created at 1, before a02 (index 1, created 5), breaks the
    order."""
    reversed_order = draft(working.write(_PATIENTS, _A03, "created_sim_time", 1))

    assert working.declared(C23Oracle(), reversed_order) == {0}


def test_c23_touch_off_the_broken_sequence_does_not_declare(working: Working) -> None:
    """An earlier operation left a gap in the ward sequence; a04 created
    later and b01's name written touch nothing C23 reads there."""
    working.write(_WARDS, _B01, "record_index", 5)
    working.begin()
    later = draft(working.write(_PATIENTS, _A04, "created_sim_time", 25))
    name = draft(working.write(_WARDS, _B01, "prop__name", "East"))

    assert working.declared(C23Oracle(), later, name) == frozenset()


def test_c23_touch_off_the_broken_identity_does_not_declare(working: Working) -> None:
    """An earlier operation copied b01 at the next index (its identity on
    two rows); re-keying b02 as b05 in the same table touches identities
    that each hold one row, and no index."""
    working.add(_WARDS, {**working.row(_WARDS, _B01), "record_index": 2})
    working.begin()
    rekeyed = draft(working.write(_WARDS, _B02, "record_id", "b05"))

    assert working.declared(C23Oracle(), rekeyed) == frozenset()


# ---------------------------------------------------------------------------
# C25
# ---------------------------------------------------------------------------


def test_c25_copy_of_a_keyed_row_declares(working: Working) -> None:
    """An exact copy of ward b01 repeats W001; an exact copy of patient a02,
    whose kind is unkeyed, does not declare."""
    keyed = draft(working.add(_WARDS, working.row(_WARDS, _B01)))
    unkeyed = draft(working.add(_PATIENTS, working.row(_PATIENTS, _A02)))

    assert working.declared(C25Oracle(), keyed, unkeyed) == {0}


def test_c25_phantom_keeping_its_donors_key_declares(working: Working) -> None:
    """A phantom of b01 under a fresh id keeping W001 declares; one with an
    unused key W009 does not."""
    donor = working.row(_WARDS, _B01)
    kept = draft(
        working.add(
            _WARDS,
            {**donor, "record_id": "b08", "record_index": 2},
            ("record_id", "record_index"),
        )
    )
    fresh = draft(
        working.add(
            _WARDS,
            {**donor, "record_id": "b09", "record_index": 3, "presentation_id": "W009"},
            ("record_id", "record_index", "presentation_id"),
        )
    )

    assert working.declared(C25Oracle(), kept, fresh) == {0}


def test_c25_key_nulled_declares(working: Working) -> None:
    """b01's key nulled declares; b02's key written to itself does not."""
    nulled = draft(working.write(_WARDS, _B01, "presentation_id", None))
    same = probe(_WARDS, working.row(_WARDS, _B02), "presentation_id")

    assert working.declared(C25Oracle(), nulled, same) == {0}


def test_c25_key_written_onto_another_declares(working: Working) -> None:
    """b02's key written to W001 repeats b01's; b01's name written does not
    declare."""
    repeated = draft(working.write(_WARDS, _B02, "presentation_id", "W001"))
    name = draft(working.write(_WARDS, _B01, "prop__name", "East"))

    assert working.declared(C25Oracle(), repeated, name) == {0}


def test_c25_phantom_keeping_a_uuid_key_declares(tmp_path: Path) -> None:
    """A UUID key is carried as text: a phantom of owner own01 keeping its
    UUID repeats it, and defects.json declares C25 (the run would refuse its
    own output otherwise)."""
    source = tmp_path / "src"
    source.mkdir()
    write_typed_emit(source, presentation_id_type="UUID", history_texts={})

    out = run_corrupt(
        source, [insert_phantom("records__owner", "own01")], tmp_path / "out", 0
    )

    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    assert [defect["impact"] for defect in manifest["defects"]] == [["C25"]]
