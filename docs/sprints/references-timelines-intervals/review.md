# Sprint Review: references-timelines-intervals

**Date:** 2026-12-06
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No TODO/Future markers added; every sprint-added src symbol (`is_records_reference`, `records_reference_kind_column`, `reference_target_kind`) has production callers (find_references). The two `_resolve_target_kind*` copies are gone. |
| 2. Consistency / DRY | observations | 1 | The two copies of the target-kind rule merged into one helper, as spec decision 6 intended. One redundant guard. |
| 3. Test names | observations | 1 | `test_null_kind_row_is_filtered_out_of_dangle_and_mispoint` does not test the NULL-kind filter. |
| 4. Test value | observations | 1 | Claim 27's `insert_resample` row for `join_index` pins only a table-level refusal. |
| 5. Coverage | clean | 0 | 808 passed. `_units.py` 98%, `validate.py` 99%, `mispoint_reference.py` 99%, `dangle_reference.py`, `null_cells.py`, `distort_intervals.py` 100%. Every uncovered line is pre-existing and outside the diff. `_intervals.py` is exercised by the interval tests. |
| 6. Type-ignore density | clean | 0 | No `type: ignore` added in tests. |
| 7. Spec <-> codebase | observations | 3 | Contracts match the spec. Decisions P2-1, P3-1 and P3-2 are agreed with the caveats below. |
| 8. Workspace | clean | 0 | `git status --porcelain` is empty. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files`: every hook passed, exit 0. |
| 10. Demos | observations | 1 | Phase 3 passes. Phases 1 and 2 fail at HEAD, identically on both runs. |

## Findings

### Gate 2: Consistency / DRY

- `src/fabulexa_forge/corrupters/operations/_units.py:645-660`: `records_reference_kind_column` re-tests `col_spec.name.startswith("prop__")` before returning `references_kind_column`. The sidecar sets that field only on a records `prop__` edge, and the helper has two callers (`null_cells.py:123`, `_units.py:687`). The guard is redundant but harmless. Severity: observation.

### Gate 3: Test names

- `tests/corrupters/test_any_kind_references.py:125-139`: the test is named for a NULL `ref_kind__` row. Its docstring says a NULL kind is filtered. After `null_cells`, `prop__subject` is also NULL, so population filter (1) (NULL id) fires first and the kind filter is never reached. Only the unit tests (`test_dangle_reference.py` and `test_mispoint_reference.py`, param `null_kind`) isolate it. P3-2 records this. The spec line that prescribed the test (spec.md:470-472) cannot be observed through `null_cells`. Gate 7c: the spec asked for something unobservable. Severity: observation.

### Gate 4: Test value

- `tests/corrupters/test_validate_config.py` (`_identity_refusals`, `insert_error` branch): for `join_index` on a membership table, `insert_resample` is refused as "non-records-category table". That pins the table category, not the column's identity status. The `join_index` x insert pair therefore carries no column-level evidence. Severity: observation.

### Gate 7: Spec <-> codebase

- P1 decision: the `clock-skew-and-collisions` collide target is a pre-slice row. Agreed.
- P2-1: AGREE with caveat. Success Criterion 5 reads "no `membership_intervals` ... under `tests`". `tests/playback/test_events.py:261` (`test_duplicate_membership_intervals_tie_deterministically`, ledgered) still contains the string. The demo's regex uses `\bmembership_intervals\b`, which does not match it, so the criterion is met in the demo's sense only. The test uses the contract's own term. Severity: observation.
- P3-1: AGREE with caveat. spec.md:36-39 and 474-475 say "naming the column as a reference". The refusal is the class's existing error, which names the column but says nothing about a reference. `test_claim_26...` pins equality with the fixed-reference message. This is consistent with the "as a fixed one is" wording, but it departs from the spec's literal phrase. Severity: observation (spec wording to calibrate).
- P3-2: AGREE. The unit-level isolation exists (see Gate 3).
- Claim 29 (`pre_row` vs `post_row`) is unobservable because no mode writes identity (phase 2 note). `_location` correctly uses `pre_row`. `post_row` is still used by `_written_cells`, so it is not dead.
- The ledger has 184 entries and no `corrupters:` key. No `_resolve_target_kind`, `oncall` or format-13 collection names remain under `src` or `tests`, apart from the P2-1 test name.
- The golden diff outside `hs-*` is only `ivl-distort-overlap` and `cspan-null-engine-any-kind`.
- Config boundary: none of the changed src adds a default, `or` or `.get(key, fallback)` on an author value. The new `assert`s sit on sidecar-sourced values, which the scope test treats as sourced, not invented.

### Gate 10: Demos

- `docs/sprints/references-timelines-intervals/demos/phase_1_history_series.py`: exit 1 at HEAD with "FAIL: git diff against the phase start touches src". The demo diffs against its phase-start commit, which later phases' src changes now sit past. The failure is identical on both runs, so it is deterministic. It is a property of the demo design, not a code defect.
- `phase_2_identity_timelines.py`: exit 1 with "existing golden differs (M): .../cspan-null-engine-any-kind/defects.json". Phase 3 legitimately regenerated that golden. Everything else in phase 2's output is correct, including claim 34 (C10 alone vs C10+C20), the mutant yielding no overlap pair, and claim 40 reporting 0 retired names.
- `phase_3_any_kind_edge.py`: exit 0, "SUCCESS".
- Both runs of all three demos were byte-identical.
- Severity: observation. The phase 1 and 2 demos are valid only at their own phase commits.

## Recommendation

**APPROVED-WITH-NOTES** (no blockers; 7 observations).
