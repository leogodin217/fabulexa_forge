"""The declared-impact claims, end to end.

Each test runs `corrupt_emit` on a fixture the claim names, reads the written
`defects.json` and, where the claim says so, `validate`'s verdict on the
corrupted emit. One test per claim of
the corrupters-over-declared-types design (its claim list is in git history at
tag base-format-15-27; the contract is `docs/architecture/corrupters.md`), named
`test_claim_<n>_...`; a claim that enumerates cases is parametrized one id per
case.

Fixtures: the bed world (`recipes._recipe_fixture.build_recipe_emit`), the
conformance spanning fixture (`reader._fixtures_build.build_spanning`), the
dimensional spanning fixture (`_support.spanning.write_spanning`) and, for
claim 16's `required` column, a one-type `write_emit` emit built here. The
series holding a NULL is `reader._fixtures_build.build_level_series`.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING, Any

import pytest
from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from reader._fixtures_build import build_level_series, build_spanning
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.config.models import (
    Amount,
    DeleteRows,
    Distribution,
    DropEvents,
    DuplicateRows,
    FreezeSeries,
    InsertRows,
    MutationTypo,
    SchemaDrift,
    ShiftCollide,
    ShiftOffset,
    ShiftSimTime,
    Target,
)
from fabulexa_forge.reader import open_emit

from ._claims import (
    corrupt_and_validate,
    null_every,
    rows_where,
    write_dimensional_spanning,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation


def _row_keys(defect: dict[str, Any]) -> dict[str, str]:
    """A row or cell defect's RowRef keys, by column name."""
    return dict(defect["location"]["row"]["keys"])


def _write_required_name_emit(dest: Path) -> None:
    """A one-type emit whose author column `prop__name` declares `required`.

    `person` is a listed dimension with one untracked VARCHAR `prop__name`
    (`required: true`) and one record, p1.
    """
    person = TypeDecl(
        name="person",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__name",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
                required=True,
            ),
        ),
    )
    write_emit(
        dest,
        types=(person,),
        rows={
            "history": [],
            "records__person": [
                {**structural_row("p1", 0, 0, 0, "listed", None), "prop__name": "Ada"}
            ],
        },
    )


def _write_bounded_score_emit(dest: Path) -> None:
    """A one-type emit whose untracked BIGINT `prop__score` declares `min` 0 and
    `max` 10; `item` i1 holds 5."""
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__score",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                min=0,
                max=10,
            ),
        ),
    )
    write_emit(
        dest,
        types=(item,),
        rows={
            "records__item": [
                {**structural_row("i1", 0, 0, 0, "listed", None), "prop__score": 5}
            ],
        },
    )


def _delete(target: Target) -> DeleteRows:
    """`delete_rows` of one row of `target`."""
    return DeleteRows(kind="delete_rows", target=target, amount=Amount(count=1))


def _insert(table: str, count: int) -> InsertRows:
    """`insert_rows` of `count` phantoms into `table`."""
    return InsertRows(
        kind="insert_rows", target=Target(table=table), amount=Amount(count=count)
    )


def _exact_copy(target: Target, *, name: str | None = None) -> DuplicateRows:
    """An exact `duplicate_rows` copy of one row of `target`."""
    return DuplicateRows(
        kind="duplicate_rows", name=name, target=target, amount=Amount(count=1)
    )


# ---------------------------------------------------------------------------
# The impact model
# ---------------------------------------------------------------------------


def test_claim_09_freeze_after_first_declares_c6_on_the_anchor_only(
    tmp_path: Path,
) -> None:
    """Claim 9: freezing p001's status after its first row removes the 2·DAY
    and 3·DAY rows; only the removed 3·DAY anchor declares C6."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        FreezeSeries(
            kind="freeze_series",
            target=rows_where(
                "history", kind="patient", record_id="p001", property="status"
            ),
            amount=Amount(count=1),
            cut="after_first",
        ),
    )
    by_time = {_row_keys(d)["sim_time"]: d["impact"] for d in run.defects}
    assert by_time == {str(3 * DAY): ["C6"], str(2 * DAY): ["none"]}


def test_claim_10_exact_copy_of_a_nulled_membership_row_declares_c20_not_c7(
    tmp_path: Path,
) -> None:
    """Claim 10: after the holders row's member id is nulled (C7), an exact
    copy of that row declares C20 and no C7."""
    holders = "membership__bed__capacity__holders"
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        null_every(holders, "member__subject__id", name="null_member"),
        _exact_copy(Target(table=holders), name="copy_row"),
    )
    (copy,) = (d for d in run.defects if d["rule"] == "copy_row")
    assert "C20" in copy["impact"]
    assert "C7" not in copy["impact"]


# ---------------------------------------------------------------------------
# Vocabulary and gap rulings
# ---------------------------------------------------------------------------


def test_claim_13_collide_onto_the_records_value_declares_c22(
    tmp_path: Path,
) -> None:
    """Claim 13: colliding t001's 3·DAY shift onto 1·DAY leaves C6's
    `value DESC` reading `night`, the records value: the tie declares C22, and
    validate passes C6 and C13."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        ShiftSimTime(
            kind="shift_sim_time",
            target=rows_where(
                "history",
                kind="team",
                record_id="t001",
                property="shift",
                sim_time=3 * DAY,
            ),
            amount=Amount(count=1),
            shift=ShiftCollide(kind="collide"),
        ),
    )
    assert run.impacts == [["C22"]]
    assert run.failing == {"C22"}


def test_claim_14_offset_of_a_non_anchor_past_slice_at_declares_c21(
    tmp_path: Path,
) -> None:
    """Claim 14: p001's 2·DAY status row (not the anchor) moved +2 days, past
    `slice_at`, declares C21."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        ShiftSimTime(
            kind="shift_sim_time",
            target=rows_where(
                "history",
                kind="patient",
                record_id="p001",
                property="status",
                sim_time=2 * DAY,
            ),
            amount=Amount(count=1),
            shift=ShiftOffset(
                kind="offset",
                distribution=Distribution(shape="uniform", low=2 * DAY, high=2 * DAY),
            ),
        ),
    )
    assert run.impacts == [["C21"]]
    assert run.failing == {"C21"}


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        pytest.param(
            rows_where("records__admission", record_id="a001"),
            ["C23"],
            id="unreferenced_admission",
        ),
        pytest.param(
            rows_where("membership__bed__capacity__holders"), ["C20"], id="holders_row"
        ),
    ],
)
def test_claim_15_exact_copy_declares(
    target: Target, expected: list[str], tmp_path: Path
) -> None:
    """Claim 15: an exact copy of the unpinned, unreferenced, listed admission
    a001 declares C23; of the holders row, C20."""
    run = corrupt_and_validate(tmp_path, build_recipe_emit, _exact_copy(target))
    assert run.impacts == [expected]
    assert run.failing == frozenset(expected)


@pytest.mark.parametrize(
    ("build", "table", "expected"),
    [
        pytest.param(build_recipe_emit, "records__patient", "none", id="untracked"),
        pytest.param(
            _write_required_name_emit, "records__person", "C24", id="required"
        ),
    ],
)
def test_claim_16_null_of_an_untracked_author_column_declares(
    build: Callable[[Path], None], table: str, expected: str, tmp_path: Path
) -> None:
    """Claim 16: nulling the untracked, not-`required` patient.prop__name
    declares `none`; the same column declared `required: true` declares
    C24."""
    run = corrupt_and_validate(tmp_path, build, null_every(table, "prop__name"))
    assert run.impacts
    assert all(impact == [expected] for impact in run.impacts)


@pytest.mark.parametrize(
    ("join_index", "expected"),
    [
        pytest.param(1, ["none"], id="join_index_1"),
        pytest.param(0, ["C20"], id="join_index_0"),
    ],
)
def test_claim_18_delete_of_a_two_row_owners_row_declares(
    join_index: int, expected: list[str], tmp_path: Path
) -> None:
    """Claim 18: courier r01 holds two rows (`join_index` 0 and 1); deleting
    row 1 declares `none`, deleting row 0 leaves a gap and declares C20."""
    run = corrupt_and_validate(
        tmp_path,
        write_dimensional_spanning,
        _delete(
            rows_where("membership__courier__capacity__holders", join_index=join_index)
        ),
    )
    assert run.impacts == [expected]


@pytest.mark.parametrize(
    ("record_id", "expected"),
    [
        pytest.param("a002", ["none"], id="highest_index"),
        pytest.param("a001", ["C23"], id="lower_index"),
    ],
)
def test_delete_of_a_record_declares_c23_only_when_it_leaves_a_gap(
    record_id: str, expected: list[str], tmp_path: Path
) -> None:
    """Admissions a001 and a002, which nothing names, are numbered 0 and 1:
    deleting a002 breaks nothing, deleting a001 leaves 1 alone."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        _delete(rows_where("records__admission", record_id=record_id)),
    )
    assert run.impacts == [expected]
    assert run.failing == frozenset(expected) - {"none"}


# ---------------------------------------------------------------------------
# A NULL in a history series
# ---------------------------------------------------------------------------


def _series(*values: str | None, marked: bool) -> Callable[[Path], None]:
    """The builder of thing t0's `level` series, `values` at 0, 10, 20..."""
    return partial(build_level_series, values=values, marked=marked, defect=None)


def _shift_creation_row(delta: int) -> ShiftSimTime:
    """`shift_sim_time` of the history row at 0 by exactly `delta`."""
    return ShiftSimTime(
        kind="shift_sim_time",
        target=rows_where("history", sim_time=0),
        amount=Amount(count=1),
        shift=ShiftOffset(
            kind="offset",
            distribution=Distribution(shape="uniform", low=delta, high=delta),
        ),
    )


def _drop_event(sim_time: int) -> DropEvents:
    """`drop_events` of the history row at `sim_time`."""
    return DropEvents(
        kind="drop_events",
        target=rows_where("history", sim_time=sim_time),
        amount=Amount(count=1),
    )


def _drift_thing(**change: object) -> SchemaDrift:
    """`schema_drift` of the things' table: one `rename_to` or `drop`."""
    return SchemaDrift.model_validate(
        {"kind": "schema_drift", "target": {"table": "records__thing"}, **change}
    )


_FREEZE_AFTER_FIRST = FreezeSeries(
    kind="freeze_series",
    target=Target(table="history"),
    amount=Amount(count=1),
    cut="after_first",
)
_RENAME_LEVEL = _drift_thing(rename_to={"prop__level": "prop__grade"})


@pytest.mark.parametrize(
    ("build", "operation", "expected"),
    [
        pytest.param(
            _series(None, "low", "high", marked=False),
            _shift_creation_row(15),
            [["C13", "C22"]],
            id="creation_null_shifted_unmarked",
        ),
        pytest.param(
            _series(None, "low", "high", marked=True),
            _shift_creation_row(15),
            [["C13"]],
            id="creation_null_shifted_marked",
        ),
        pytest.param(
            _series("low", None, "high", marked=True),
            _RENAME_LEVEL,
            [["C11", "C13", "C22"]],
            id="marked_column_renamed_late_null",
        ),
        pytest.param(
            _series("low", None, "high", marked=True),
            _drift_thing(drop=["prop__level"]),
            [["C11", "C22"]],
            id="marked_column_dropped_late_null",
        ),
        pytest.param(
            _series("low", "high", marked=True),
            _RENAME_LEVEL,
            [["C11", "C13"]],
            id="marked_column_renamed_no_late_null",
        ),
        pytest.param(
            _series(None, "low", "high", marked=False),
            _FREEZE_AFTER_FIRST,
            [["none"], ["C6"]],
            id="frozen_on_the_creation_null",
        ),
        pytest.param(
            _series(None, "low", None, marked=True),
            _drop_event(10),
            [["C22"]],
            id="event_between_two_nulls_dropped",
        ),
        pytest.param(
            _series("low", None, "low", marked=True),
            _drop_event(10),
            [["C22"]],
            id="null_between_two_equal_values_dropped",
        ),
    ],
)
def test_operation_beside_a_null_declares(
    build: Callable[[Path], None],
    operation: CorruptOperation,
    expected: list[list[str]],
    tmp_path: Path,
) -> None:
    """An operation declares C22 when it leaves a late NULL in a column with no
    `may_be_emptied` (the column renamed or dropped loses its mark), or two
    equal neighbours, NULLs included; a freeze keeps a creation NULL first. The
    checks `validate` fails are the declared ones."""
    run = corrupt_and_validate(tmp_path, build, operation)
    assert sorted(run.impacts) == sorted(expected)
    assert run.failing == {code for impact in expected for code in impact} - {"none"}


# ---------------------------------------------------------------------------
# Manifest version 2
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "table", "column"),
    [
        pytest.param(
            build_recipe_emit,
            "membership__bed__capacity__holders",
            "elem__claim",
            id="membership_table",
        ),
        pytest.param(
            build_spanning,
            "records__engine__decision",
            "prop__lifecycle",
            id="engine_kind",
        ),
    ],
)
def test_claim_28_corruption_of_an_engine_or_membership_table_writes_its_manifest(
    build: Callable[[Path], None], table: str, column: str, tmp_path: Path
) -> None:
    """Claim 28 (the run half): a corruption of the bed world's holders and of
    the conformance spanning fixture's `records__engine__decision` writes a
    `defects.json` locating the defect in that table."""
    run = corrupt_and_validate(tmp_path, build, null_every(table, column))
    assert run.defects
    assert {d["location"]["table"] for d in run.defects} == {table}


def test_claim_29_membership_locator_keys_are_fork_path_record_id_join_index(
    tmp_path: Path,
) -> None:
    """Claim 29 (the key half): the holders row's cell locator is keyed
    `fork_path`, `record_id`, `join_index`, in that order."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        null_every("membership__bed__capacity__holders", "elem__claim"),
    )
    (defect,) = run.defects
    assert defect["location"]["row"] == {
        "category": "membership",
        "keys": [["fork_path", "trunk"], ["record_id", "b001"], ["join_index", "0"]],
    }


# ---------------------------------------------------------------------------
# Operation changes
# ---------------------------------------------------------------------------


def _pinned_ward(*columns: str) -> Target:
    """The pinned ward b01's row, its columns narrowed when any are named."""
    return Target(
        table="records__ward",
        where={"record_id": "b01"},
        columns=list(columns) if columns else None,
    )


@pytest.mark.parametrize(
    ("operation", "declares_c9"),
    [
        pytest.param(
            _delete(rows_where("records__patient", record_id="a01")), False, id="delete"
        ),
        pytest.param(_exact_copy(_pinned_ward()), True, id="exact_copy"),
        pytest.param(
            DuplicateRows(
                kind="duplicate_rows",
                target=_pinned_ward("prop__capacity__units"),
                amount=Amount(count=1),
                jitter=Distribution(shape="uniform", low=1, high=1),
            ),
            True,
            id="jitter_copy",
        ),
        pytest.param(
            DuplicateRows(
                kind="duplicate_rows",
                target=_pinned_ward("prop__name"),
                amount=Amount(count=1),
                mutation=MutationTypo(kind="typo"),
            ),
            True,
            id="mutation_copy",
        ),
    ],
)
def test_claim_31_c9_on_a_pinned_record(
    operation: CorruptOperation, declares_c9: bool, tmp_path: Path
) -> None:
    """Claim 31: deleting the pinned patient a01 never declares C9; a copy of
    the pinned ward b01 declares C9 in each of `duplicate_rows`' three
    modes."""
    run = corrupt_and_validate(tmp_path, build_spanning, operation)
    (impact,) = run.impacts
    assert ("C9" in impact) is declares_c9


@pytest.mark.parametrize(
    ("build", "table", "declares_c19"),
    [
        pytest.param(write_dimensional_spanning, "records__order", True, id="arrives"),
        pytest.param(write_dimensional_spanning, "records__parcel", True, id="made_by"),
        pytest.param(build_recipe_emit, "records__staff", False, id="listed"),
    ],
)
def test_claim_32_insert_rows_clones_origin_and_declares_c19_off_listed(
    build: Callable[[Path], None], table: str, declares_c19: bool, tmp_path: Path
) -> None:
    """Claim 32: a phantom cloned from an `arrives` (order) or `made_by`
    (parcel) donor carries a donor's `origin` and `origin_number` and declares
    C19; one cloned from the listed staff declares no C19."""
    run = corrupt_and_validate(tmp_path, build, _insert(table, 1))
    (defect,) = run.defects
    assert ("C19" in defect["impact"]) is declares_c19
    phantom = _row_keys(defect)["record_id"]
    with open_emit(run.out_dir) as corrupted:
        rows = corrupted.query(
            f"SELECT record_id, origin, origin_number FROM {table}", ()
        )
    donors = {(origin, number) for rid, origin, number in rows if rid != phantom}
    (cloned,) = [(origin, number) for rid, origin, number in rows if rid == phantom]
    assert cloned in donors


# ---------------------------------------------------------------------------
# Review round 1 additions
# ---------------------------------------------------------------------------


def test_claim_53_delete_of_a_roles_owner_declares_c18(tmp_path: Path) -> None:
    """Claim 53: deleting patient a02, which owns the `roles__output` row,
    declares C18, and validate fails C18."""
    run = corrupt_and_validate(
        tmp_path,
        build_spanning,
        _delete(rows_where("records__patient", record_id="a02")),
    )
    (impact,) = run.impacts
    assert "C18" in impact
    assert "C18" in run.failing


def test_delete_of_a_collection_owner_declares_c10(tmp_path: Path) -> None:
    """Deleting depot d01, which owns a free-list row and which nothing names,
    declares C10 for that row beside C6 for its series, the two checks
    `validate` fails."""
    run = corrupt_and_validate(
        tmp_path,
        write_dimensional_spanning,
        _delete(rows_where("records__depot", record_id="d01")),
    )
    assert run.impacts == [["C6", "C10"]]
    assert run.failing == {"C6", "C10"}


def test_claim_53_delete_of_the_governing_queue_declares_c17(tmp_path: Path) -> None:
    """Claim 53: deleting queue c01, which governs a03's waiter row, declares
    C17; validate's C17 failures name the waiter's `elem__eligible` beside the
    capacity owner's `prop__capacity__queue` (the subjects the C17 oracle
    mirrors)."""
    run = corrupt_and_validate(
        tmp_path,
        build_spanning,
        _delete(rows_where("records__engine__queue", record_id="c01")),
    )
    (impact,) = run.impacts
    assert "C17" in impact
    (c17,) = (r for r in run.report.results if r.check == "C17")
    assert any("'elem__eligible'" in message for message in c17.messages)
    assert any("'prop__capacity__queue'" in message for message in c17.messages)


@pytest.mark.parametrize(
    ("table", "count", "expected"),
    [
        pytest.param("records__patient", 2, "C13", id="tracked_property"),
        pytest.param("records__doctor", 1, "none", id="no_tracked_property"),
    ],
)
def test_claim_54_insert_rows_declares_c13_exactly_on_a_tracked_type(
    table: str, count: int, expected: str, tmp_path: Path
) -> None:
    """Claim 54: each phantom of patient (tracked `status`) declares C13; a
    phantom of doctor (no tracked property) declares `none`."""
    run = corrupt_and_validate(tmp_path, build_recipe_emit, _insert(table, count))
    assert len(run.impacts) == count
    assert all(expected in impact for impact in run.impacts)


# ---------------------------------------------------------------------------
# Probe pass additions
# ---------------------------------------------------------------------------


def test_claim_58_null_of_capacity_retiring_declares_c24(tmp_path: Path) -> None:
    """Claim 58: nulling bed.prop__capacity__retiring, never NULL, declares
    C24, and validate fails C24 alone."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        null_every("records__bed", "prop__capacity__retiring"),
    )
    assert run.impacts
    assert all(impact == ["C24"] for impact in run.impacts)
    assert run.failing == frozenset({"C24"})


# ---------------------------------------------------------------------------
# Cell values and presentation keys (C24, C25)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("type_name", "expected"),
    [
        pytest.param("VARCHAR", ["C24"], id="varchar"),
        pytest.param("DOUBLE", ["none"], id="double"),
    ],
)
def test_bounded_column_retyped_declares_c24_off_a_number(
    type_name: str, expected: list[str], tmp_path: Path
) -> None:
    """A bound stands on BIGINT or DOUBLE alone: `score` retyped to VARCHAR
    declares C24, retyped to DOUBLE breaks nothing."""
    drift = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__item"),
        retype_to={"prop__score": type_name},
    )
    run = corrupt_and_validate(tmp_path, _write_bounded_score_emit, drift)
    assert run.impacts == [expected]
    assert run.failing == frozenset(expected) - {"none"}


@pytest.mark.parametrize(
    ("target", "keyed"),
    [
        pytest.param(rows_where("records__ward", record_id="b02"), True, id="keyed"),
        pytest.param(
            rows_where("records__patient", record_id="a03"), False, id="unkeyed"
        ),
    ],
)
def test_duplicate_rows_declares_c25_on_a_keyed_kind(
    target: Target, keyed: bool, tmp_path: Path
) -> None:
    """An exact copy of ward b02 repeats its presentation_id W002 and declares
    C25; a copy of patient a03, whose kind mints none, does not."""
    run = corrupt_and_validate(tmp_path, build_spanning, _exact_copy(target))
    (impact,) = run.impacts
    assert ("C25" in impact) is keyed
    assert run.failing == frozenset(impact)


def test_null_presentation_id_declares_c25(tmp_path: Path) -> None:
    """Nulling every ward's presentation_id declares C25 on each."""
    run = corrupt_and_validate(
        tmp_path, build_spanning, null_every("records__ward", "presentation_id")
    )
    assert run.impacts == [["C25"], ["C25"]]
    assert run.failing == frozenset({"C25"})
