"""Claims 23-25: an any-kind reference is one edge to `null_cells`,
`dangle_reference` and `mispoint_reference`.

Each test runs `corrupt_emit` on the conformance spanning fixture
(`reader._fixtures_build.build_spanning`) against decision d01's any-kind
`subject` -- `prop__subject` a03, `ref_kind__subject` patient,
`ref_index__subject` 2 -- and reads the written `defects.json`, `validate`'s
verdict and the corrupted row's three encodings.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from reader._fixtures_build import build_spanning

from fabulexa_forge.config.models import (
    Amount,
    DangleReference,
    MispointReference,
    NullCells,
    Target,
)
from fabulexa_forge.corrupters.operations.dangle_reference import DANGLING_ID_PREFIX
from fabulexa_forge.reader import open_emit

from ._claims import corrupt_and_validate

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation

    from ._claims import Corrupted

_DECISION = "records__engine__decision"
_SUBJECT_TARGET = Target(table=_DECISION, columns=["prop__subject"])
"""Decision d01's `prop__subject`, the fixture's one decision row."""


def _null_subject() -> NullCells:
    return NullCells(kind="null_cells", target=_SUBJECT_TARGET, amount=Amount(rate=1.0))


def _dangle_subject() -> DangleReference:
    return DangleReference(
        kind="dangle_reference", target=_SUBJECT_TARGET, amount=Amount(rate=1.0)
    )


def _mispoint_subject() -> MispointReference:
    return MispointReference(
        kind="mispoint_reference", target=_SUBJECT_TARGET, amount=Amount(rate=1.0)
    )


def _subject_edge(run: Corrupted) -> tuple[object, ...]:
    """d01's `(prop__subject, ref_kind__subject, ref_index__subject)` in the
    corrupted emit."""
    with open_emit(run.out_dir) as corrupted:
        (edge,) = corrupted.query(
            "SELECT prop__subject, ref_kind__subject, ref_index__subject "
            f"FROM {_DECISION} WHERE record_id = ?",
            ("d01",),
        )
    return edge


def _patient_identities(run: Corrupted) -> set[tuple[object, ...]]:
    """Every `(record_id, record_index)` of `records__patient` in the corrupted
    emit."""
    with open_emit(run.out_dir) as corrupted:
        return set(
            corrupted.query("SELECT record_id, record_index FROM records__patient", ())
        )


def test_claim_23_null_writes_the_three_encodings_null_in_one_defect(
    tmp_path: Path,
) -> None:
    """Claim 23: `null_cells` on `prop__subject` writes `prop__subject`,
    `ref_kind__subject` and `ref_index__subject` NULL in one defect; C7 passes,
    C18 fails, and the defect declares exactly C18."""
    run = corrupt_and_validate(tmp_path, build_spanning, _null_subject())
    assert _subject_edge(run) == (None, None, None)
    assert run.impacts == [["C18"]]
    assert run.failing == {"C18"}


def test_claim_24_dangle_keeps_the_kind_and_dangles_id_and_index(
    tmp_path: Path,
) -> None:
    """Claim 24: `dangle_reference` on `prop__subject` keeps
    `ref_kind__subject`, writes `__dangling__<n>` and `-(n+1)` (n = 0: no
    patient sentinel exists), and declares C17 with the C18 the oracles find
    beside it -- exactly the checks `validate` fails."""
    run = corrupt_and_validate(tmp_path, build_spanning, _dangle_subject())
    assert _subject_edge(run) == (f"{DANGLING_ID_PREFIX}0", "patient", -1)
    assert run.impacts == [["C17", "C18"]]
    assert run.failing == {"C17", "C18"}


def test_claim_25_mispoint_draws_its_donor_from_the_rows_kind(
    tmp_path: Path,
) -> None:
    """Claim 25: `mispoint_reference` on `prop__subject` draws its donor from
    `records__patient` (the row's `ref_kind__subject`), writes the donor's id
    and record_index, leaves the kind unchanged and C17 passing; it declares
    C18, exactly the check `validate` fails."""
    run = corrupt_and_validate(tmp_path, build_spanning, _mispoint_subject())
    donor_id, kind, donor_index = _subject_edge(run)
    assert kind == "patient"
    assert donor_id != "a03"
    assert (donor_id, donor_index) in _patient_identities(run)
    assert run.impacts == [["C18"]]
    assert run.failing == {"C18"}


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(_dangle_subject(), id="dangle"),
        pytest.param(_mispoint_subject(), id="mispoint"),
    ],
)
def test_null_kind_row_is_filtered_out_of_dangle_and_mispoint(
    operation: CorruptOperation, tmp_path: Path
) -> None:
    """A preceding `null_cells` leaves d01's `ref_kind__subject` NULL; the
    reference operation that follows finds no eligible cell: only the null
    defect is declared and the edge stays NULL."""
    run = corrupt_and_validate(tmp_path, build_spanning, _null_subject(), operation)
    assert [defect["rule"] for defect in run.defects] == ["null_cells#0"]
    assert _subject_edge(run) == (None, None, None)
