# Sprint Review: structural-breaks-downstream (re-review)

**Date:** 2026-12-06
**Reviewer:** Claude (fresh eyes, tier-2 context loaded). Second pass, after cleanup commit e50e323
**Diff base:** a59699f (merge-base with base-format-15). 23 src files modified, none added; 7 test files and 7 demo files added.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | `validate_table` removed (fixed); `assert` subset checks remain; stale `validate_table` names in tests |
| 2. Consistency / DRY | clean | 0 | Cleanup only repointed callers and docstrings to `resolve_table`; no new helper |
| 3. Test names | observations | 1 | Test names and comments still say `validate_table` |
| 4. Test value | clean | 0 | Vacuous streaming param removed and a baseline assert added (fixed) |
| 5. Coverage | observations | 1 | Changed-module coverage 94-100%; some error paths uncovered |
| 6. Type-ignore density | clean | 0 | None added by the cleanup |
| 7. Spec <-> codebase | clean | 0 | `resolve_table` docstring now carries the full Raises list; decisions 9, 10, 19 unchanged |
| 8. Workspace | clean | 0 | No tracked change from the gates |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks Passed |
| 10. Demos | clean | 0 | All 5 demos exit 0 on both runs, outputs match across runs |

## Verification of the first review

- **Finding 5 (blocker, phase 1 demo step 3): FIXED.** Step 3 now asks that `git diff <baseline_sha> <commit that added identity_baseline.json> -- src` is empty (d838b37, empty). It exits 0 twice; steps 1a, 1b, 2 still pass (88 cases equal the baseline). The check is weaker than "no src change since" but is honest about what the demo proves.
- **Finding 1 (`validate_table` test-only): FIXED.** `validate_table` is deleted; `find_references`/grep show no use in src. Its Raises list moved onto `resolve_table`. All test and docs callers use `resolve_table(..., anchor=None, election=None).source_table_name`. `anchor` and `election` are keyword-required on `resolve_table` and the tests pass them explicitly, which is correct (no default on the internal signature).
- **Finding 3 (vacuous only/ignore streaming): FIXED.** Both tests parametrize over `_UPDATING_DRIFTS` (excludes `customer_loyalty_renamed`, which emits only `c`), and each asserts `u > 0` on the plain stream. Tests pass in the gate 5 run.
- **Finding 2 (asserts for decisions 9, 10): still true**, unchanged.
- **Finding 4 (uncovered error paths): still true**, see gate 5.

## Findings

### Gate 1 and 3: leftovers from the rename

- **observation A**: tests still carry the old name: `test_validate_table_*` function names in tests/exporters/dimensional/test_validation.py (lines 1078, 1269, 1287, 1332, 1351, 1367, 1387, 1406, 1425+), the helper `_scd2_derived_validate_table_decl` (:1314), and `validate_table` in tests/exporters/dimensional/test_elapsed.py:7 and :263 (comments). They name a function that no longer exists. Cosmetic; the cleanup commit renamed the docstrings but not these.
- **observation B (was finding 2)**: production `assert set(render_notices) <= set(head_notices)` (streaming/driver.py:88) and `assert set(start_notices) <= set(end_notices)` (dimensional/engine.py:963) guard decisions 10 and 9. They vanish under `python -O`. Behaviour is correct in normal runs. Left as is.

### Gate 5: Coverage

Command (constrained, shuffled): `pytest tests/exporters tests/playback tests/incremental --cov=src/fabulexa_forge/exporters --cov=src/fabulexa_forge/playback`.
Pytest summary line: `3086 passed, 163 xfailed, 1 warning in 487.94s (0:08:07)`, exit 0. TOTAL 97%. No src file was added, so no new-file threshold applies. Changed modules: dimensional/validation 97%, dimensional/engine 99%, base/plan 99%, streaming/driver 97%, playback/shaped 94%.

- **observation C (was finding 4)**: uncovered error branches remain, e.g. validation.py:669-677 and 1509-1513, streaming/driver.py:171, 303, 307. The cleanup changed no behaviour, so none are new. Every changed module is above 85%.

### Gate 10: Demos

| Demo | Run 1 | Run 2 | Outputs |
|---|---|---|---|
| phase_1_carried_in | exit 0 | exit 0 | same |
| phase_2_marker_census | exit 0 | exit 0 | same |
| phase_3_dimensional | exit 0 | exit 0 | same |
| phase_4_source_base | exit 0 | exit 0 | same |
| phase_5_streaming_incremental | exit 0 | exit 0 | same (SUCCESS line on both) |

## Other checks

- **Cleanup diff (01dc650..e50e323)**: source changes are the `validate_table` deletion plus docstring and comment renames; no logic change. No new defaults, `or` fallbacks or `dict.get` on author config (gate 7 config boundary holds). No `# TODO` or `# Future:` added.
- **Whole-sprint gates 1, 2, 7** (from a59699f): the earlier conclusions stand. The only gate-1 item the cleanup resolved was the test-only wrapper; reader-first, decision 19 and the spec contracts (`CorruptionMark`, `Sidecar.forge_corruption`, `write_base_emit(marks, census_branch)`, `column_absent_notice`) are unchanged by the cleanup.

## Recommendation

**APPROVED** with observations A-C surfaced for the user's per-item decision. No blockers remain.
