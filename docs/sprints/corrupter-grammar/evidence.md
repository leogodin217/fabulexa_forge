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
