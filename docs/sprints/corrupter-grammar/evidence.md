# Evidence: corrupter-grammar

One block per phase: gate minutes and count, fix cycles, claims with deciding tests, findings with size.

## Step 0

Merged main c963371 (docs only). Control's change to decision 2 checked before building: the 5 `where` of the four packaged
`corrupt.yaml` and the 15 of the 12 recipes that have one name `kind`, `property`, `record_id`, `sim_time` or `join_index`, none `value`. No selection moves.

## Phase 1: a bundle with no row, and the broken queue column

Gate: `make check` 11,107 passed, 14 skipped, 7m09s, first run. Review: approved in round 1, no fix cycle; one of its notes was taken
(two of three drip windows on the conformance fixture held no new row: the windows are shorter now and the tests assert that the tape moves).

| Claim | Deciding tests |
|---|---|
| 15 | `tests/reader/test_conformance_structural.py`: `test_no_row_in_any_table_passes`, `test_only_row_on_undeclared_fork_path_fails`, `test_two_branches_fails` |
| 16 | `tests/corrupters/test_empty_bundle.py` (exit 0, defects one per removed row, manifest covers `validate`, four export modes, drips, tier-1 play, shaped `state`, chained run without a defect); `tests/corrupters/test_engine.py`, the former guard test |
| 17 | `tests/exporters/test_queue_column_break.py`: declares C3; export, stream, playback, drip; the outputs that take all columns |
| 18 | same module, the four refusals on the unmarked copy |

Findings: canonical docs name the old C8 clause and the guard (small, the fold; noted in for-fold).

## Phase 2: the predicate grammar in `where`

Main 9f27864 (the F26 fast follow) was merged before the phase. Gate: `make check` 11,327 passed, 14 skipped, 4m47s. Two earlier runs were
red: lint (a docstring line, 0 s, no test ran) and 1 failed / 11,326 passed in 6m05s (`tests/test_sql.py`'s list of the modules that read `not_in`
still named the value check's old home; the list moved). Review: approved, no fix cycle; a second pass read the three files the first had not read whole.

| Claim | Deciding tests (`tests/corrupters/` unless named) |
|---|---|
| 19 | `test_where_forms.py`: `test_records_form_removes_what_a_source_table_selects`, the open-interval test |
| 20, one draw | `test_where_forms.py`, the draw over three properties |
| 21 | `test_where_checks.py`: each refusal against the export's live message; `kind` / `property` against literals (no export checks those two) |
| 22 | `test_where_checks.py`: written, renamed, retyped, dropped-and-reused columns; a source marked by an earlier run |
| 23 | `test_fingerprint.py` (literal captured from `main`), `test_packaged_corrupt_config_passes_the_load_checks`, the recipes' twin; `test_golden_output.py` unchanged |
| Decision 2 | `test_where_forms.py`: `test_history_value_form_removes_what_a_history_fact_selects`, `test_history_value_of_no_single_property_is_compared_as_text`; mutant, the text comparison: `set() == {('g0', '0', 'qty')}` |
| Decision 4 | `test_where_forms.py`, the zoned column |
| F25 | `tests/exporters/dimensional/test_elapsed.py`: an enum value, a bound, the accepted cases |
| Parse | `tests/config/test_corrupt_config.py`: `test_malformed_where_value_is_a_config_error_at_its_entry` |

The reviewer's five mutants (no rename-following, no freeing on a marked source, no every-kind fallback, a dropped column staying written, the
first table's list instead of the union) were all killed. No golden, fingerprint or selection moved.

Decisions: the column-eligibility functions moved from `corrupters/validate.py` to `corrupters/eligibility.py`, which keeps `where_checks.py` and `validate.py`
out of an import cycle. A refused `prop__state__<L>` reads as a declared value of the property, the text an export gives for that column, not the
text of an export's `state:` entry. The `property` list is complete on a chained run too: `corrupt` refuses a source whose `history` names a property without a column (C11).

| Finding | Size | Proposed |
|---|---|---|
| An integer past its type (`99999999999999999999`), a non-ASCII digit, and by reading a decimal past its precision, pass the shared load check and fail in DuckDB during the run, in `corrupt` and in every export (`_sql.py`, `cast_predicate_element`; pre-existing) | small | Phase 4 cleanup: refused at load |
| `other_where: {property: [status]}` (a one-element list) compares `value` as text in an `elapsed`, typed in `corrupt` (`dimensional/columns.py`, `_one_property_type`) | small | Phase 4 cleanup: typed in both, the ruling "same `where`, same rows" |
| `selection.resolve_population` has no caller in `src` (pre-existing) | small | Phase 4 cleanup: delete, its tests to `resolve_population_with_indices` |
