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

## Phase 3: the contract rules by name

Gate: `make check` 11,615 passed, 14 skipped, 0:05:10. First run red: 2 failed / 11,607 passed in 7m19s (two unit fixtures built a working set with no
`history` table, which the interval rule reads and no legal bundle lacks; the fixtures got the table, no assertion and no source changed). One fix cycle.
Review: approved with no finding, and again on the fix.

| Claim | Deciding tests (`tests/corrupters/`) |
|---|---|
| 24 | `test_contract_rules_declared.py`: the golden cases, `test_run_declares_its_rules`, `test_every_rule_is_declared_beside_a_check`, against the independent `_contract_checker.py` |
| 25 | `impact/test_interval_rule.py`, holders and waiters: the 13 cases, the dropped claim, past `slice_at`, a run number that is no integer, tied run rows; through `corrupt` in `test_contract_rules_declared.py` |
| 26, schema half | `test_manifest_models.py`: version 4, `test_schema_drift_guard`, a manifest with and without the member |
| `impact` agreement | `impact/test_resolve.py`; the model's refusals in `test_manifest_models.py`; id, order and counts in `test_manifest_build.py` |
| Statements | `impact/test_oracle_statements.py` (the nine rules), `impact/test_interval_rule.py` (the interval rule); `test_scale.py` unchanged |

Goldens, by script against HEAD (the source agent's and the reviewer's, separately): 145 `defects.json` moved by `defect_manifest_version` and added `contract_rules` only;
no `impact` moved; no other golden moved. Rules named there: `record-index-dense` 30, `one-row-per-record` 15, `history-time-increases` 11, `membership-owner-exists` 3,
`history-value-changes` 3; the other four are in the fixtures.

Mutants, all killed: the end looked for only after `joined_sim_time` (the two over-before-it-began cases, in both collections); tied run rows read as the least number, and as text.

Decisions: a run value that is no integer is no run. The doc is silent on ties: tied run rows read as the greatest number; tied state rows cannot change the result (the run ends at
the first instant any terminal value is written). `groups.py` and `oracles_rows.py`, outside the spec's table, share four helpers with the rules; no check oracle changed.

| Finding | Size | Proposed |
|---|---|---|
| Two fixtures break contract rules as written: `history_series` (NULL `prop__capacity__queue` and its `ref_index__`), `build_interval_timelines` (12 holds whose owner has no row) | small | Phase 4 cleanup if the time box allows |

## Phase 4 cleanup list (control's rulings, 2026-12-15)

Beside the spec's own cleanup items and Phase 2's three findings above, all ruled into the cleanup:
- `docs/architecture/corrupters.md` and the corrupters row of `docs/architecture/reader.md` still name `Emit.query_arrow`, which sprint A removed (small, from batch A's review).

## Phase 4: published configs and cleanup

Main 0967c27 (batch A) was merged before the phase. Gate, on the final tree after the sprint review: `make check` 11,829 passed, 14 skipped, 7m30s. An
earlier run was red: 2 failed / 11,827 passed in 5m57s, one Phase 1 test that expected an empty stderr where batch A's `stream` now prints event counts
(it compares with the clean run's stderr now). Review: one finding, one fix cycle, then approved.

Finding fixed: on a marked bundle `corrupt` typed a history `value` by whichever properties still had a column while an `elapsed` read text. The rule sits in the shared
`single_tracked_property` now: on a marked bundle only a `property` that names one property types `value`.

Cleanup done, all small:

| Item | Deciding tests |
|---|---|
| A `where` element its type cannot hold is refused at load, in `corrupt` and every export: integers and decimals (ruled), and the same fault found beside them, a boolean with a space around it and text holding NUL | `tests/test_sql.py`, against DuckDB over the bounds and 19 types; `tests/exporters/test_predicate_checks.py`, `tests/corrupters/test_where_checks.py` |
| An `elapsed`'s `other_where` types and checks `value` as `corrupt` does, whenever the entries leave one property | `tests/exporters/dimensional/test_elapsed.py`, `tests/corrupters/test_where_checks.py` (a marked source) |
| `selection.resolve_population` deleted | its tests read `resolve_population_with_indices`, none dropped |
| `Emit.query_arrow` in `corrupters.md` and the corrupters row of `reader.md`; security-logs' header counts; the peak figures in `corrupters.md` and `CAPABILITIES.md`; the recipe count (28) | docs |
| From the sprint review: the `state__` / `run__` prefixes have one home, `R5` / `R8` in three test docstrings read the rules' names, the Phase 3 demo's bundle owes no row | no behaviour |

Mutants, all killed by assertions: no integer bounds; no decimal cast; spaces stripped from a boolean; only a scalar `property` typed; no marked-bundle rule; several names typed.

| Finding left | Size | Proposed |
|---|---|---|
| A decimal element with more places than its column is compared unrounded by the load check: over `DECIMAL(10,2)` with a maximum of 10, `10.004` is refused although DuckDB would read 10.00 | small | will not fix: a clear refusal, no wrong row |
| The fixtures `history_series` and `build_interval_timelines` break contract rules as written (Phase 3's finding) | small | will not fix: changing them moves goldens, and the checker compares before with after |
| `state__` is spelled inline in `oracles_references.py:496`, `conformance.py:2146` and `:3278` where `lifecycle_state_property` builds the name (pre-existing) | small | S4 sprint C's cleanup |
| Six demos of earlier sprints under `docs/sprints` call the removed `Emit.query_arrow` | small | will not fix: records of finished sprints |

## Sprint end

Review: two passes, together every file of the diff (the first left test files unread, a second reviewer read them). No blocker; `review.md`. The delivery check has
no gap: Claims 15-26 and F25 each have a deciding test or one of the two runs below.

Two real runs on c0e4b99f, emits `4a284c048`, once each under `gate --exclusive`, THP `madvise`:

| Run | Wall | Peak | Against § Predicted moves |
|---|---|---|---|
| security-logs, packaged `corrupt.yaml` | 43.4 s | 3,451,488 KiB (3.29 GiB) | 53,025 defects; every `impact` and `contract_rules` count equal; 93 defects carry a rule beside a code |
| nhs, packaged `corrupt.yaml` | 8.9 s | 1,862,412 KiB (1.78 GiB) | 2,499 defects; every `impact` and `contract_rules` count equal; windows of 420 and 816 events, 178 patients, 67 created inside a window |

Planned 39 s and 7.8 s: 11% and 14% over, inside the ±15% that counts as met; the stop lines (58 s, 4 GiB) are far. The nhs header's `fact_pathway_state` counts (513 rows short) are
the planning probe's: no export ran here, and the nightly's corrupted nhs export reads them.
`corrupters.md` and `CAPABILITIES.md` carry these measured figures. They are text only, so `make check` was not repeated after c0e4b99f.
