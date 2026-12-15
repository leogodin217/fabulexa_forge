"""Claims 23-25: an any-kind reference is one edge to `null_cells`,
`dangle_reference` and `mispoint_reference`.

Each claim test runs `corrupt_emit` on the conformance spanning fixture
(`reader._fixtures_build.build_spanning`) against decision d01's any-kind
`subject` -- `prop__subject` a03, `ref_kind__subject` patient,
`ref_index__subject` 2 -- and reads the written `defects.json`, `validate`'s
verdict and the corrupted row's three encodings. The kind-alone NULL case
cannot pass `corrupt`'s source gate, so it is tested at the eligibility rule.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import Defect
from reader._fixtures_build import build_spanning, build_spanning_variant
from reader._spanning_variants import SpanningVariant

from fabulexa_forge.config.models import (
    Amount,
    DangleReference,
    MispointReference,
    NullCells,
    Target,
)
from fabulexa_forge.corrupters.operations._units import reference_target_kind
from fabulexa_forge.corrupters.operations.dangle_reference import DANGLING_ID_PREFIX
from fabulexa_forge.reader import open_emit, validate

from ._claims import corrupt_and_validate

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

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
def test_null_edge_row_is_filtered_out_of_dangle_and_mispoint(
    operation: CorruptOperation, tmp_path: Path
) -> None:
    """A preceding `null_cells` writes d01's whole edge NULL (`prop__subject`,
    `ref_kind__subject` and `ref_index__subject`), so this proves the NULL-id
    filter, the one the eligibility rule reaches first: the reference
    operation that follows finds no eligible cell, only the null defect is
    declared and the edge stays NULL."""
    run = corrupt_and_validate(tmp_path, build_spanning, _null_subject(), operation)
    assert [defect["rule"] for defect in run.defects] == ["null_cells#0"]
    assert _subject_edge(run) == (None, None, None)


def _null_subject_kind_alone(connection: duckdb.DuckDBPyConnection) -> None:
    """Write d01's `ref_kind__subject` NULL, its id and index kept."""
    connection.execute(
        f"UPDATE {_DECISION} SET ref_kind__subject = NULL WHERE record_id = 'd01'"
    )


def _subject_target_kind(emit_dir: Path) -> str | None:
    """`reference_target_kind` of d01's `prop__subject` in the emit at
    `emit_dir`: the eligibility rule `dangle_reference` and
    `mispoint_reference` share."""
    with open_emit(emit_dir) as emit:
        col_spec = next(
            col
            for col in emit.sidecar.table(_DECISION).columns
            if col.name == "prop__subject"
        )
        content = emit.query_typed(
            f"SELECT prop__subject, ref_kind__subject FROM {_DECISION}"
            " WHERE record_id = ?",
            ("d01",),
        ).data
    return reference_target_kind("prop__subject", col_spec, content, 0)


def test_null_kind_alone_row_is_not_eligible_for_dangle_or_mispoint(
    tmp_path: Path,
) -> None:
    """A d01 whose `ref_kind__subject` alone is NULL (id present) is not
    eligible for `dangle_reference` or `mispoint_reference`.

    Tested at the eligibility rule both operations share
    (`reference_target_kind`), not through `corrupt`: the row is a
    `write_emit` copy of the spanning fixture's decision row, and C7 holds the
    edge NULL together, so `corrupt`'s source gate refuses it. The same row
    with its kind present is eligible, pointing into `patient`."""
    clean = tmp_path / "clean"
    clean.mkdir()
    build_spanning(clean)
    kind_null = tmp_path / "kind_null"
    kind_null.mkdir()
    build_spanning_variant(
        kind_null,
        SpanningVariant(
            defect=Defect(
                name="c7_subject_kind_alone_null", database=_null_subject_kind_alone
            ),
            clause="an any-kind edge with its kind alone NULL",
            fails=frozenset({"C7", "C17", "C18"}),
        ),
    )
    with open_emit(kind_null) as emit:
        failing = {r.check for r in validate(emit).results if not r.passed}

    assert "C7" in failing
    assert _subject_target_kind(clean) == "patient"
    assert _subject_target_kind(kind_null) is None
