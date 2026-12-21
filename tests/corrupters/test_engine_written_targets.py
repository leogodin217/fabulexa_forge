"""The engine-written and drift claims, end to end.

Each test runs `corrupt_emit` on the fixture the claim names, reads the written
`defects.json` and `validate`'s verdict on the corrupted emit. One test per
claim of the corrupters-over-declared-types design (its claim list is in git
history at tag base-format-15-27; the contract is
`docs/architecture/corrupters.md`),
named `test_claim_<n>_...`; claim 20 is parametrized one id per line of
§ Engine kinds and engine-written columns' impact table.

Fixtures: the conformance spanning fixture (`reader._fixtures_build.build_spanning`)
for the lifecycle, parent-link, decision, queue and waiter lines; the bed world
(`recipes._recipe_fixture.build_recipe_emit`) for the capacity lines; a small
`write_emit` emit for the parent link's mispoint C19 branch; the dimensional
spanning fixture (`_support.spanning.write_spanning`) for Decision 10's type
drifts and the booking supply's never-NULL column.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, write_emit
from reader._fixtures_build import build_spanning
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.config.models import (
    Amount,
    DangleReference,
    DeleteRows,
    Distribution,
    DuplicateRows,
    MispointReference,
    MutateCells,
    MutationOutOfDomain,
    MutationResample,
    MutationScale,
    MutationSentinel,
    MutationTypo,
    NullCells,
    SchemaDrift,
    Target,
)
from fabulexa_forge.errors import CorruptValidationError

from ._bindings import BINDINGS, DECISIONS, WARD_ROLES, build_decision_bindings
from ._claims import corrupt_and_validate, rows_where, write_dimensional_spanning

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation, MutationSpec

_SENTINELS = frozenset({"none", "contract-only"})
"""The impact entries that name no check."""

_STRUCTURAL_CHECKS = frozenset({"C1", "C2", "C4", "C5", "C8", "C15"})
"""The structural checks no drift may break (claim 22), C13's structural clauses
aside."""

_C13_SEMANTIC_CLAUSE = "has no genesis history row"
"""The text of C13's one semantic clause, the genesis row; every other C13
failure is a structural clause."""


def _column_target(table: str, column: str, **where: object) -> Target:
    """`column` of `table`, narrowed by column equality when `where` is given."""
    return Target(
        table=table,
        columns=[column],
        where={k: str(v) for k, v in where.items()} if where else None,
    )


def _cell(
    table: str, column: str, mutation: MutationSpec, **where: object
) -> MutateCells:
    """`mutate_cells` of `column` on every row of `table` matching `where`."""
    return MutateCells(
        kind="mutate_cells",
        target=_column_target(table, column, **where),
        amount=Amount(rate=1.0),
        mutation=mutation,
    )


def _null_cell(table: str, column: str, **where: object) -> NullCells:
    """`null_cells` of `column` on every row of `table` matching `where`."""
    return NullCells(
        kind="null_cells",
        target=_column_target(table, column, **where),
        amount=Amount(rate=1.0),
    )


def _dangle(table: str, column: str, **where: object) -> DangleReference:
    """`dangle_reference` of `column` on every row of `table` matching `where`."""
    return DangleReference(
        kind="dangle_reference",
        target=_column_target(table, column, **where),
        amount=Amount(rate=1.0),
    )


def _mispoint(table: str, column: str, **where: object) -> MispointReference:
    """`mispoint_reference` of `column` on every row of `table` matching `where`."""
    return MispointReference(
        kind="mispoint_reference",
        target=_column_target(table, column, **where),
        amount=Amount(rate=1.0),
    )


def _drift(table: str, **change: object) -> SchemaDrift:
    """`schema_drift` of `table`: one `rename_to`, `retype_to` or `drop`."""
    return SchemaDrift.model_validate(
        {"kind": "schema_drift", "target": {"table": table}, **change}
    )


def _checks(impact: list[str]) -> frozenset[str]:
    """The check codes of an impact, its sentinels dropped."""
    return frozenset(impact) - _SENTINELS


_PATIENT = "records__patient"
_ROLES_BOUND = "membership__patient__roles__bound"
_WAITERS = "membership__engine__queue__waiters"
_QUEUE = "records__engine__queue"
_BED = "records__bed"
_DECISION = "records__engine__decision"
_SCALE_UP = MutationScale(kind="scale", factor=2.0)
_TYPO = MutationTypo(kind="typo")
_OUT_OF_DOMAIN = MutationOutOfDomain(kind="out_of_domain")
_TO_BILLING = MutationSentinel(kind="sentinel", value="billing")


def _jittered_entered(delta: int) -> DuplicateRows:
    """A copy of patient a04 whose `prop__entered__care` is `delta` later."""
    return DuplicateRows(
        kind="duplicate_rows",
        target=_column_target(_PATIENT, "prop__entered__care", record_id="a04"),
        amount=Amount(count=1),
        jitter=Distribution(shape="uniform", low=delta, high=delta),
    )


def _child_row(
    record_id: str, record_index: int, mother: str, mother_index: int
) -> dict[str, object]:
    """One `child` row, its cause's visit 0 under `mother`."""
    return {
        **structural_row(record_id, record_index, 0, 0, "made_by:child.birth", 0),
        "prop__mother": mother,
        "ref_index__mother": mother_index,
    }


def _write_colliding_link_emit(dest: Path) -> None:
    """Two listed parents m1, m2 and two children made by them at visit 0: x1
    of m1, x2 of m2. x2's link has one donor, m1, and mispointing it there
    repeats x1's origin group `(origin, 0, m1)`."""
    parent = TypeDecl(
        name="parent", role="dimension", origins=(OriginDecl("listed", "listed"),)
    )
    child = TypeDecl(
        name="child",
        role="fact",
        origins=(
            OriginDecl(
                "made_by:child.birth",
                "made_by",
                parent="parent",
                link="mother",
                step="birth",
            ),
        ),
    )
    write_emit(
        dest,
        types=(parent, child),
        rows={
            "records__parent": [
                structural_row("m1", 0, 0, 0, "listed", None),
                structural_row("m2", 1, 0, 0, "listed", None),
            ],
            "records__child": [
                _child_row("x1", 0, "m1", 0),
                _child_row("x2", 1, "m2", 1),
            ],
        },
    )


# ---------------------------------------------------------------------------
# Claim 20: the engine-written impact table's lines
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("build", "operation", "expected"),
    [
        pytest.param(
            build_spanning,
            _null_cell(_PATIENT, "prop__state__care", record_id="a02"),
            ["C6", "C18"],
            id="state_null",
        ),
        pytest.param(
            build_spanning,
            _cell(_PATIENT, "prop__state__care", _OUT_OF_DOMAIN, record_id="a02"),
            ["C6", "C16", "C18"],
            id="state_out_of_domain",
        ),
        pytest.param(
            build_spanning,
            _cell(
                _PATIENT,
                "prop__state__care",
                MutationResample(kind="resample"),
                record_id="a02",
            ),
            ["C6"],
            id="state_resample",
        ),
        pytest.param(
            build_spanning,
            _cell(
                "history",
                "value",
                _TYPO,
                kind="patient",
                record_id="a02",
                property="state__care",
                sim_time=15,
            ),
            ["C6", "C18"],
            id="history_value",
        ),
        pytest.param(
            build_spanning,
            _cell(
                _PATIENT,
                "prop__run__care",
                MutationScale(kind="scale", factor=0.5),
                record_id="a03",
            ),
            ["C6", "C18"],
            id="run",
        ),
        pytest.param(
            build_spanning,
            _null_cell(_PATIENT, "prop__entered__care", record_id="a02"),
            ["C18"],
            id="entered_null",
        ),
        pytest.param(
            build_spanning,
            _cell(_PATIENT, "prop__entered__care", _SCALE_UP, record_id="a02"),
            ["none"],
            id="entered_mutate",
        ),
        pytest.param(
            build_spanning,
            _cell(
                _PATIENT,
                "prop__entered__care",
                MutationScale(kind="scale", factor=10.0),
                record_id="a02",
            ),
            ["C21"],
            id="entered_scaled_past_slice_at",
        ),
        pytest.param(
            build_spanning,
            _jittered_entered(1),
            ["C19", "C23"],
            id="entered_jittered",
        ),
        pytest.param(
            build_spanning,
            _jittered_entered(100),
            ["C19", "C21", "C23"],
            id="entered_jittered_past_slice_at",
        ),
        pytest.param(
            build_recipe_emit,
            _cell(_BED, "prop__capacity__units", _SCALE_UP, record_id="b001"),
            ["C6"],
            id="capacity_units",
        ),
        pytest.param(
            build_recipe_emit,
            _cell(
                _BED,
                "prop__capacity__retiring",
                MutationSentinel(kind="sentinel", value=True),
                record_id="b001",
            ),
            ["none"],
            id="capacity_retiring",
        ),
        pytest.param(
            build_recipe_emit,
            _dangle(_BED, "prop__capacity__queue", record_id="b001"),
            ["C6", "C17"],
            id="capacity_queue_dangle",
        ),
        pytest.param(
            build_recipe_emit,
            _mispoint(_BED, "prop__capacity__queue", record_id="b001"),
            ["C6"],
            id="capacity_queue_mispoint",
        ),
        pytest.param(
            build_spanning,
            _null_cell(_PATIENT, "prop__mother", record_id="a04"),
            ["C19"],
            id="parent_link_null",
        ),
        pytest.param(
            build_spanning,
            _dangle(_PATIENT, "prop__mother", record_id="a04"),
            ["C17"],
            id="parent_link_dangle",
        ),
        pytest.param(
            build_spanning,
            _mispoint(_PATIENT, "prop__mother", record_id="a04"),
            ["none"],
            id="parent_link_mispoint",
        ),
        pytest.param(
            _write_colliding_link_emit,
            _mispoint("records__child", "prop__mother", record_id="x2"),
            ["C19"],
            id="parent_link_mispoint_collides",
        ),
        pytest.param(
            build_spanning,
            _dangle(_DECISION, "prop__subject", record_id="d01"),
            ["C17", "C18"],
            id="decision_subject_dangle",
        ),
        pytest.param(
            build_spanning,
            _null_cell(_DECISION, "prop__subject", record_id="d01"),
            ["C18"],
            id="decision_subject_null",
        ),
        pytest.param(
            build_spanning,
            _cell(_ROLES_BOUND, "elem__run", _SCALE_UP),
            ["C18"],
            id="roles_elem_run",
        ),
        pytest.param(
            build_spanning,
            _cell(_ROLES_BOUND, "elem__lifecycle", _TYPO),
            ["C18"],
            id="roles_elem_lifecycle",
        ),
        pytest.param(
            build_decision_bindings,
            _cell(WARD_ROLES, "elem__lifecycle", _TO_BILLING),
            ["C18"],
            id="roles_elem_lifecycle_on_the_same_run",
        ),
        pytest.param(
            build_spanning,
            _cell(_ROLES_BOUND, "elem__role_name", _TYPO),
            ["C18"],
            id="roles_elem_role_name",
        ),
        pytest.param(
            build_spanning,
            _null_cell(_ROLES_BOUND, "elem__role_name"),
            ["C18"],
            id="roles_elem_role_name_null",
        ),
        pytest.param(
            build_spanning,
            _null_cell(_ROLES_BOUND, "member__bound__kind"),
            ["C7", "C18"],
            id="roles_member_kind_null",
        ),
        pytest.param(
            build_spanning,
            _mispoint(_ROLES_BOUND, "member__bound__id"),
            ["none"],
            id="roles_member_id_mispoint",
        ),
        pytest.param(
            build_decision_bindings,
            _cell(BINDINGS, "elem__role_name", _TYPO),
            ["C18"],
            id="binding_role_name",
        ),
        pytest.param(
            build_decision_bindings,
            _cell(DECISIONS, "prop__lifecycle", _TO_BILLING, record_id="d0"),
            ["C18"],
            id="decision_lifecycle",
        ),
        pytest.param(
            build_decision_bindings,
            _cell(
                DECISIONS,
                "prop__lifecycle",
                MutationSentinel(kind="sentinel", value="stay"),
                record_id="d1",
            ),
            ["none"],
            id="decision_lifecycle_without_bindings",
        ),
        pytest.param(
            build_decision_bindings,
            DeleteRows(
                kind="delete_rows",
                target=rows_where(DECISIONS, record_id="d0"),
                amount=Amount(count=1),
            ),
            ["C10", "C18", "C23"],
            id="decision_deleted",
        ),
        pytest.param(
            build_spanning,
            _cell(_WAITERS, "elem__eligible", _TYPO),
            ["C17"],
            id="waiters_elem_eligible",
        ),
        pytest.param(
            build_spanning,
            _cell(_QUEUE, "prop__serves", _OUT_OF_DOMAIN, record_id="c01"),
            ["C16", "C17"],
            id="queue_serves",
        ),
        pytest.param(
            build_spanning,
            DuplicateRows(
                kind="duplicate_rows",
                target=rows_where(_QUEUE, record_id="c01"),
                amount=Amount(count=1),
            ),
            ["C17", "C23"],
            id="engine_row_duplicate",
        ),
        pytest.param(
            write_dimensional_spanning,
            _null_cell("records__depot", "prop__booking__horizon"),
            ["contract-only"],
            id="never_null_engine_written",
        ),
    ],
)
def test_claim_20_engine_written_line_declares(
    build: Callable[[Path], None],
    operation: CorruptOperation,
    expected: list[str],
    tmp_path: Path,
) -> None:
    """Claim 20: each line of the engine-written impact table declares the
    codes it lists, and `validate` fails exactly those checks.

    The rows: patient a02 (`care` run 1, `admitted` at 15, the anchor of its
    state series); a03 (run 2, which its `roles__bound` row and decision d01
    also carry, so halving it breaks both `≤` rules); a04, the one row whose
    parent link `mother` is set (to a02); decision d01, whose any-kind
    `subject` names patient a03; queue c01, which ward b01 references
    and whose waiter row carries `elem__eligible`; bed b001 and its tracked
    `capacity__queue`; child x2, whose only link donor collides inside its
    origin group; the `carer` binding of ward w0 and of decision d0, both on
    `stay`, moved to `billing`, which w0 also runs and which has no `carer`;
    decision d1, which binds nothing.
    """
    run = corrupt_and_validate(tmp_path, build, operation)
    assert run.impacts == [expected]
    assert run.failing == _checks(expected)


# ---------------------------------------------------------------------------
# Claims 21 and 22: drifts of engine-written and sidecar-named columns
# ---------------------------------------------------------------------------

_TYPE_DRIFTS = [
    pytest.param(
        _drift(
            "records__customer",
            rename_to={"prop__state__loyalty": "prop__loyalty_state"},
        ),
        ["C11", "C12", "C13", "C18"],
        id="state_rename",
    ),
    pytest.param(
        _drift("records__order", drop=["prop__run__fulfilment"]),
        ["C11", "C12", "C18"],
        id="run_drop",
    ),
    pytest.param(
        _drift("records__courier", drop=["prop__capacity__units"]),
        ["C11", "C12"],
        id="capacity_units_drop",
    ),
    pytest.param(
        _drift(
            "records__depot",
            rename_to={"prop__booking__horizon": "prop__booking_horizon"},
        ),
        ["C12"],
        id="booking_horizon_rename",
    ),
]
"""Decision 10's four type drifts on the dimensional spanning fixture, each with
the codes its table lists."""

_SERVES_RENAME = _drift(_QUEUE, rename_to={"prop__serves": "prop__serves_kind"})
"""A rename of the column `engine__queue`'s waiters' `ids_of_kind_in` names."""


@pytest.mark.parametrize(("drift", "expected"), _TYPE_DRIFTS)
def test_claim_21_type_drift_declares_exactly_the_listed_codes(
    drift: SchemaDrift, expected: list[str], tmp_path: Path
) -> None:
    """Claim 21: each type drift declares exactly the codes Decision 10's table
    lists, which are the checks `validate` fails."""
    run = corrupt_and_validate(tmp_path, write_dimensional_spanning, drift)
    assert run.impacts == [expected]
    assert run.failing == frozenset(expected)


def test_claim_21_serves_rename_declares_c3_and_no_c17(tmp_path: Path) -> None:
    """Claim 21: renaming `engine__queue`'s `prop__serves` declares C3 and no
    C17; `validate` fails C3 and reports C17 skipped on the C3 failure."""
    run = corrupt_and_validate(tmp_path, build_spanning, _SERVES_RENAME)
    assert run.impacts == [["C3"]]
    assert run.failing == {"C3"}
    (c17,) = (r for r in run.report.results if r.check == "C17")
    assert any("(C3 failure)" in skip for skip in c17.skips)


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"rename_to": {"elem__role_name": "elem__role"}}, id="rename"),
        pytest.param({"drop": ["elem__role_name"]}, id="drop"),
    ],
)
@pytest.mark.parametrize(
    ("build", "table", "expected"),
    [
        pytest.param(build_spanning, _ROLES_BOUND, ["C18"], id="with_rows"),
        pytest.param(
            write_dimensional_spanning,
            "membership__order__roles__bound",
            ["none"],
            id="empty",
        ),
    ],
)
def test_role_name_drift_declares_c18_on_a_table_with_rows(
    build: Callable[[Path], None],
    table: str,
    expected: list[str],
    change: dict[str, object],
    tmp_path: Path,
) -> None:
    """A role collection losing `elem__role_name` breaks C18 through its rows;
    an empty one breaks nothing."""
    run = corrupt_and_validate(tmp_path, build, _drift(table, **change))
    assert run.impacts == [expected]
    assert run.failing == _checks(expected)


def test_claim_21_parent_link_stays_drift_ineligible(tmp_path: Path) -> None:
    """Claim 21: a parent link (patient's `prop__mother`, a reference) is
    refused as a drift target."""
    with pytest.raises(CorruptValidationError, match=r"'prop__mother'"):
        corrupt_and_validate(
            tmp_path, build_spanning, _drift(_PATIENT, drop=["prop__mother"])
        )


def test_claim_22_retype_of_capacity_units_to_double_declares_c6_and_c12(
    tmp_path: Path,
) -> None:
    """Claim 22: retyping the bed world's `prop__capacity__units` to DOUBLE
    succeeds and declares C6 (its history no longer round-trips) and C12 (its
    contract type is BIGINT), the two checks `validate` fails."""
    run = corrupt_and_validate(
        tmp_path,
        build_recipe_emit,
        _drift("records__bed", retype_to={"prop__capacity__units": "DOUBLE"}),
    )
    assert run.impacts == [["C6", "C12"]]
    assert run.failing == {"C6", "C12"}


@pytest.mark.parametrize(
    ("build", "drift"),
    [
        *(
            pytest.param(write_dimensional_spanning, param.values[0], id=param.id)
            for param in _TYPE_DRIFTS
        ),
        pytest.param(build_spanning, _SERVES_RENAME, id="serves_rename"),
        pytest.param(
            build_recipe_emit,
            _drift("records__bed", retype_to={"prop__capacity__units": "DOUBLE"}),
            id="capacity_units_retype",
        ),
    ],
)
def test_claim_22_drift_keeps_the_structural_checks(
    build: Callable[[Path], None], drift: SchemaDrift, tmp_path: Path
) -> None:
    """Claim 22: on every drift of claim 21 and the capacity retype, C1, C2,
    C4, C5, C8, C15 and C13's structural clauses pass (a C13 failure is only
    ever its genesis-row clause)."""
    run = corrupt_and_validate(tmp_path, build, drift)
    assert not run.failing & _STRUCTURAL_CHECKS
    (c13,) = (r for r in run.report.results if r.check == "C13")
    assert all(_C13_SEMANTIC_CLAUSE in message for message in c13.messages)


# ---------------------------------------------------------------------------
# Claim 57: a run column retyped to VARCHAR (the corrupt halves)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "column", "expected"),
    [
        pytest.param(_PATIENT, "prop__run__care", ["C12"], id="lifecycle_run"),
        pytest.param(_ROLES_BOUND, "elem__run", ["none"], id="roles_elem_run"),
        pytest.param(_DECISION, "prop__run", ["none"], id="decision_run"),
    ],
)
def test_claim_57_varchar_retype_whose_values_cast_declares_its_type_alone(
    table: str, column: str, expected: list[str], tmp_path: Path
) -> None:
    """Claim 57: retyping a run column to VARCHAR, every value still casting,
    never declares C18, and declares C12 only where `engine_written` marks the
    column: the contract holds no type on a roles `elem__run` or a decision
    `prop__run`."""
    run = corrupt_and_validate(
        tmp_path, build_spanning, _drift(table, retype_to={column: "VARCHAR"})
    )
    assert run.impacts == [expected]
    assert run.failing == _checks(expected)


def test_claim_57_non_casting_value_on_the_retyped_column_declares_c18(
    tmp_path: Path,
) -> None:
    """Claim 57: after the VARCHAR retype of `prop__run__care`, a sentinel
    `n/a` written on a02 does not cast; `validate` fails C18 and the mutation
    declares it. (Not a `typo`: an adjacent exchange cannot change the
    fixture's one-digit runs.)
    """
    mutation = MutateCells(
        kind="mutate_cells",
        name="non_casting_run",
        target=_column_target(_PATIENT, "prop__run__care", record_id="a02"),
        amount=Amount(rate=1.0),
        mutation=MutationSentinel(kind="sentinel", value="n/a"),
    )
    run = corrupt_and_validate(
        tmp_path,
        build_spanning,
        _drift(_PATIENT, retype_to={"prop__run__care": "VARCHAR"}),
        mutation,
    )
    (declared,) = (d["impact"] for d in run.defects if d["rule"] == "non_casting_run")
    assert "C18" in declared
    assert "C18" in run.failing
