# Sprint Review: lifecycle-selection

**Date:** 2026-12-14 (cycle 2, after commit 9c5c0f6)
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** 67bbe7b..HEAD (102 files).

## Cycle 1

Closed and verified on the final tree: the dead-code blocker (`build_state_selection_intervals_sql` / `_interval_probes_sql` now only in `tests/_support/selection_intervals.py` with module-level imports; no in-function import left in `derivations/state_selection.py`; re-export dropped); unreachable `where is None` branch (the `where` is now a parameter); FK-into-journey-dim and journey-count tests (`test_journey_grain.py:745`, `:790` after the edit; the commit's :516/:562 are stale line numbers); nhs `fact_pathway_state` tests (`test_nhs_pathway_state.py:70`, `:96`); streaming docstring. Ruled not to fix: 3, 4 (accepted); 8, 10 go to the fold note.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | Every sprint-added public symbol in src/ has a production caller (find_references) |
| 2. Consistency / DRY | observations | 2 | Rulings 3, 4 carried over (per-mode resolvers; single-caller CTE builders) |
| 3. Test names | clean | 0 | New journey/nhs tests match their bodies and name their mutants |
| 4. Test value | blockers | 1 | Image comparison in `state_split_mismatches` has no negative test |
| 5. Coverage | clean | 0 | 5939 passed shuffled; added src files 100% (derivations/journey 14/0, derivations/state_selection 39/0, dimensional/journey 47/0) |
| 6. Type-ignore density | clean | 0 | None added |
| 7. Spec <-> codebase | observations | 2 | Findings 8, 10 (go to fold note) |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `--all-files` exit 0 |
| 10. Demos | clean | 0 | 8 demos exit 0 twice; outputs identical after normalising paths/timings |

Config boundary: clean. Cycle-1 edits add no defaults or fallbacks on author values.

## Findings

### Gate 4: Test value

- **finding 1 (blocker, small)**: `tests/_support/state_split_compare.py:176-205` (`state_split_mismatches` image comparison, `SplitMismatch.image_differs`) and `tests/exporters/streaming/test_state_split_streams.py:227`. The commit message says "an enter c with the previous image reports mismatches", but `test_state_split_streams.py` is unchanged in 9c5c0f6 and nothing in tests references `image_differs`. The only caller asserts `mismatches == []`, so deleting the image comparison (or making `topic_columns[topic] & rows[record_id].keys()` empty) leaves every test green. Add a test that feeds `state_split_mismatches` events whose enter `c` carries the previous image and asserts `image_differs` is non-empty.

### Gate 2: Consistency / DRY

- **finding 2 (observation, small)**: `source/plan.py` `_resolve_unit_state` / `streaming/selection.py` `_resolve_stream_state` near-twins; ruled not to fix (per-mode pattern).
- **finding 3 (observation, small)**: `row_state_events.py` `_selection_states_sql` / `_build_selected_fold_cte` single-caller; ruled not to fix.

### Gate 7: Spec <-> codebase

- **finding 4 (observation, medium)**: spec Phase 3 prescribed the intervals derivation as production code; it is now a test oracle. Fold note.
- **finding 5 (observation, small)**: spec Phase 1 `StateColumnAsWhereKey` wording differs from the implementation. Fold note.

## Recommendation

**REVISIONS NEEDED** — one blocker (finding 1), plus 4 observations.
