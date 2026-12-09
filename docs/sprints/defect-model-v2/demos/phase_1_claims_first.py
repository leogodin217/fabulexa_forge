#!/usr/bin/env python
"""
Demo: C18 reads a retyped run column through TRY_CAST AS BIGINT.

Builds two copies of the conformance spanning fixture with
`records__patient.prop__run__care` retyped to VARCHAR (in `run.duckdb` and in
`base.json`) — before this phase `validate` raised `RunDatabaseError` on such
an emit. On the first copy every value casts and C18 passes; on the second
patient a03's run is made non-numeric and C18 fails at that row, naming the
column.

Then lists the claim tests phase 1 added (the `test_claim_<n>_...` tests,
named below), each with the claim it decides and whether
`tests/port_ledger.yaml` still ledgers it, and runs them with `--runxfail`:
a ledgered test must still fail, an unledgered one must pass now.

Sprint: defect-model-v2
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_1_claims_first.py
"""

from __future__ import annotations

import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from reader._fixtures_build import build_spanning_variant  # noqa: E402
from reader._spanning_variants import SpanningVariant, _retype_defect  # noqa: E402
from reader.test_conformance_run_cast import _non_numeric_defect  # noqa: E402

from fabulexa_forge.reader import CheckResult, open_emit, validate  # noqa: E402

if TYPE_CHECKING:
    from _support.sidecar_builder import Defect

_TABLE = "records__patient"
_COLUMN = "prop__run__care"
_ROW = "a03"
_LEDGER = Path("tests/port_ledger.yaml")
_CLAIM_TEST = re.compile(r"::test_claim_(\d+)_")
_OUTCOME = re.compile(r"^(PASSED|FAILED) (\S+)", re.MULTILINE)
_CLAIM_TESTS = (
    "tests/corrupters/test_declared_impact.py::test_claim_09_freeze_after_first_declares_c6_on_the_anchor_only",
    "tests/corrupters/test_declared_impact.py::test_claim_10_exact_copy_of_a_nulled_membership_row_declares_c20_not_c7",
    "tests/corrupters/test_declared_impact.py::test_claim_13_collide_onto_the_records_value_declares_contract_only",
    "tests/corrupters/test_declared_impact.py::test_claim_14_offset_of_a_non_anchor_past_slice_at_declares_contract_only",
    "tests/corrupters/test_declared_impact.py::test_claim_15_exact_copy_declares[holders_row]",
    "tests/corrupters/test_declared_impact.py::test_claim_15_exact_copy_declares[unreferenced_admission]",
    "tests/corrupters/test_declared_impact.py::test_claim_16_null_of_an_untracked_author_column_declares[required]",
    "tests/corrupters/test_declared_impact.py::test_claim_16_null_of_an_untracked_author_column_declares[untracked]",
    "tests/corrupters/test_declared_impact.py::test_claim_18_delete_of_a_two_row_owners_row_declares[join_index_0]",
    "tests/corrupters/test_declared_impact.py::test_claim_18_delete_of_a_two_row_owners_row_declares[join_index_1]",
    "tests/corrupters/test_declared_impact.py::test_claim_28_corruption_of_an_engine_or_membership_table_writes_its_manifest[engine_kind]",
    "tests/corrupters/test_declared_impact.py::test_claim_28_corruption_of_an_engine_or_membership_table_writes_its_manifest[membership_table]",
    "tests/corrupters/test_declared_impact.py::test_claim_29_membership_locator_keys_are_fork_path_record_id_join_index",
    "tests/corrupters/test_declared_impact.py::test_claim_31_c9_on_a_pinned_record[delete]",
    "tests/corrupters/test_declared_impact.py::test_claim_32_insert_rows_clones_origin_and_declares_c19_off_listed[arrives]",
    "tests/corrupters/test_declared_impact.py::test_claim_32_insert_rows_clones_origin_and_declares_c19_off_listed[made_by]",
    "tests/corrupters/test_declared_impact.py::test_claim_53_delete_of_a_roles_owner_declares_c18",
    "tests/corrupters/test_declared_impact.py::test_claim_53_delete_of_the_governing_queue_declares_c17",
    "tests/corrupters/test_declared_impact.py::test_claim_54_insert_rows_declares_c13_exactly_on_a_tracked_type[no_tracked_property]",
    "tests/corrupters/test_declared_impact.py::test_claim_58_null_of_capacity_retiring_declares_contract_only",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[capacity_retiring]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[engine_row_duplicate]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[entered_mutate]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[entered_null]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[history_value]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[never_null_engine_written]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[queue_serves]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[roles_elem_lifecycle]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[roles_elem_run]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[run]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[state_null]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[state_out_of_domain]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_20_engine_written_line_declares[waiters_elem_eligible]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_21_serves_rename_declares_c3_and_no_c17",
    "tests/corrupters/test_engine_written_targets.py::test_claim_21_type_drift_declares_exactly_the_listed_codes[booking_horizon_rename]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_21_type_drift_declares_exactly_the_listed_codes[capacity_units_drop]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_21_type_drift_declares_exactly_the_listed_codes[run_drop]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_21_type_drift_declares_exactly_the_listed_codes[state_rename]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_22_drift_keeps_the_structural_checks[serves_rename]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_57_non_casting_value_on_the_retyped_column_declares_c18",
    "tests/corrupters/test_engine_written_targets.py::test_claim_57_varchar_retype_whose_values_cast_declares_contract_only[decision_run]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_57_varchar_retype_whose_values_cast_declares_contract_only[lifecycle_run]",
    "tests/corrupters/test_engine_written_targets.py::test_claim_57_varchar_retype_whose_values_cast_declares_contract_only[roles_elem_run]",
    "tests/corrupters/test_validate_config.py::test_claim_35_drift_of_an_enum_domained_column_is_not_refused[kind_type-drop]",
    "tests/corrupters/test_validate_config.py::test_claim_35_drift_of_an_enum_domained_column_is_not_refused[kind_type-rename]",
    "tests/corrupters/test_validate_config.py::test_claim_35_drift_of_an_enum_domained_column_is_not_refused[kind_type-retype]",
)
"""The 46 claim tests phase 1 added, each named for the claim it decides."""


def _c18_on(root: Path, defect: Defect) -> CheckResult:
    """Build the spanning fixture with `defect` under root, validate it and
    return C18's result."""
    dest = root / defect.name
    dest.mkdir()
    build_spanning_variant(
        dest, SpanningVariant(defect=defect, clause=defect.name, fails=frozenset())
    )
    with open_emit(dest) as emit:
        report = validate(emit)
    return next(r for r in report.results if r.check == "C18")


def _show(title: str, result: CheckResult) -> None:
    """Print C18's verdict and messages under `title`."""
    print(f"--- {title}")
    print(f"C18 {'PASS' if result.passed else 'FAIL'}")
    for message in result.messages:
        print(f"  {message}")


def _ledgered() -> set[str]:
    """Every node id `tests/port_ledger.yaml` ledgers, across its areas."""
    ledger = yaml.safe_load(_LEDGER.read_text(encoding="utf-8"))
    return {node_id for node_ids in ledger.values() for node_id in node_ids}


def _outcomes_under_runxfail(node_ids: tuple[str, ...]) -> dict[str, str]:
    """Each node id's PASSED or FAILED outcome when run with `--runxfail`."""
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "--runxfail", "-q", "-rA", *node_ids],
        capture_output=True,
        text=True,
        check=False,
    )
    print(completed.stdout.strip().splitlines()[-1].split(" in ")[0])
    return {node_id: outcome for outcome, node_id in _OUTCOME.findall(completed.stdout)}


def _show_claims() -> int:
    """List phase 1's claim tests by claim with their ledger status, run them,
    and return the count whose outcome disagrees with that status."""
    ledgered = _ledgered()
    outcomes = _outcomes_under_runxfail(_CLAIM_TESTS)
    print(f"--- {len(_CLAIM_TESTS)} claim tests phase 1 added")
    mismatched = 0
    for node_id in sorted(_CLAIM_TESTS, key=_claim_of):
        status = "ledgered" if node_id in ledgered else "not ledgered"
        outcome = outcomes.get(node_id, "NOT RUN")
        expected = "FAILED" if node_id in ledgered else "PASSED"
        verdict = "ok" if outcome == expected else f"MISMATCH, expected {expected}"
        mismatched += outcome != expected
        name = node_id.split("::", 1)[1]
        print(
            f"  claim {_claim_of(node_id):>2}: {name} [{status}] {outcome} ({verdict})"
        )
    return mismatched


def _claim_of(node_id: str) -> int:
    """The claim number a claim test's name carries."""
    match = _CLAIM_TEST.search(node_id)
    assert match is not None, node_id
    return int(match.group(1))


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        casting = _c18_on(
            root, _retype_defect("varchar_casting", _TABLE, _COLUMN, "VARCHAR")
        )
        _show(f"{_TABLE}.{_COLUMN} retyped VARCHAR, every value casts", casting)
        broken = _c18_on(root, _non_numeric_defect(_TABLE, _COLUMN, _ROW))
        _show(f"{_TABLE}.{_COLUMN} VARCHAR, {_ROW}'s run made 'two'", broken)

    if not casting.passed:
        print("FAIL: C18 should pass while every run value casts")
        return 1
    expected = (
        f"table {_TABLE!r} record_id {_ROW!r}: {_COLUMN} 'two' does not cast to BIGINT"
    )
    if broken.passed or not any(expected in m for m in broken.messages):
        print(f"FAIL: C18 should fail with {expected!r}")
        return 1
    if _show_claims():
        print("FAIL: a ledgered claim test passes or an unledgered one fails")
        return 1
    print("SUCCESS: validate returns on a VARCHAR run column; C18 passes while")
    print("every value casts and fails at the one non-numeric row; every phase-1")
    print("claim test still ledgered fails under --runxfail and every other passes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
