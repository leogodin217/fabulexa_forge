# Sprint Review: lifecycle-selection

**Date:** 2026-12-14 (cycle 2, after commit 9c5c0f6)
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** 67bbe7b..HEAD (102 files).

## Cycle 1

Closed and verified on the final tree: the dead-code blocker (`build_state_selection_intervals_sql` / `_interval_probes_sql` now only in `tests/_support/selection_intervals.py` with module-level imports; no in-function import left in `derivations/state_selection.py`; re-export dropped); unreachable `where is None` branch (the `where` is now a parameter); FK-into-journey-dim and journey-count tests (`test_journey_grain.py:745`, `:790` after the edit; the commit's :516/:562 are stale line numbers); nhs `fact_pathway_state` tests (`test_nhs_pathway_state.py:70`, `:96`); streaming docstring. Ruled not to fix: 3, 4 (accepted); 8, 10 go to the fold note.

## Cycle 2

Blocker (cycle-1 finding 1) closed. `test_wrong_enter_image_is_an_image_mismatch` (`test_state_split_streams.py:237`) rewrites e2's enter `c` image (bed b9) and asserts exactly `SplitMismatch("elsewhere", "elsewhere_rows", 60, (), (), ("e2",))`. Mutant check run: replacing the image-column iteration in `state_split_mismatches` (`tests/_support/state_split_compare.py`) with `()` makes that test fail (1 failed, 2 passed); the file was restored (`cmp` identical) and the file passes unmutated, shuffled. Gates 3, 4, 9 re-run on the changed file: names match bodies, value is a precise assertion, pre-commit exit 0. Other gates carried forward unchanged.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | Every sprint-added public symbol in src/ has a production caller (find_references) |
| 2. Consistency / DRY | observations | 2 | Rulings 3, 4 carried over (per-mode resolvers; single-caller CTE builders) |
| 3. Test names | clean | 0 | New journey/nhs tests match their bodies and name their mutants |
| 4. Test value | clean | 0 | Image comparison now has a mutant-killing negative test (cycle 2) |
| 5. Coverage | clean | 0 | 5939 passed shuffled; added src files 100% (derivations/journey 14/0, derivations/state_selection 39/0, dimensional/journey 47/0) |
| 6. Type-ignore density | clean | 0 | None added |
| 7. Spec <-> codebase | observations | 2 | Findings 8, 10 (go to fold note) |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `--all-files` exit 0 |
| 10. Demos | clean | 0 | 8 demos exit 0 twice; outputs identical after normalising paths/timings |

Config boundary: clean. Cycle-1 edits add no defaults or fallbacks on author values.

## Findings

### Gate 2: Consistency / DRY

- **finding 1 (observation, small)**: `source/plan.py` `_resolve_unit_state` / `streaming/selection.py` `_resolve_stream_state` near-twins; ruled not to fix (per-mode pattern).
- **finding 2 (observation, small)**: `row_state_events.py` `_selection_states_sql` / `_build_selected_fold_cte` single-caller; ruled not to fix.

### Gate 7: Spec <-> codebase

- **finding 3 (observation, medium)**: spec Phase 3 prescribed the intervals derivation as production code; it is now a test oracle. Fold note.
- **finding 4 (observation, small)**: spec Phase 1 `StateColumnAsWhereKey` wording differs from the implementation. Fold note.

## Recommendation

**APPROVED** — no blockers, 4 observations.
