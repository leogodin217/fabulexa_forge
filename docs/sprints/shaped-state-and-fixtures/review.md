# Sprint Review: shaped-state-and-fixtures

**Date:** 2026-12-07
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base: `git merge-base HEAD base-format-15` (5317597). Src changed: `exporters/source/engine.py`, `playback/shaped.py` (read via full diff plus the whole new functions). `tests/playback/test_shaped_state.py` (~900 lines) and `tests/exporters/source/test_horizon_compile.py` read as diff hunks / in full respectively; `tests/_support/conformance_sweep.py` read in full. Other test files read as diff-stat plus spot hunks.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | `_compile_at`, `_rewrite_specs_base_relations`, `apply_base_relations` import removed; `source_window_delivery` still has production callers (shaped.py:531,538). No TODO/Future/pass scaffolding in src. |
| 2. Consistency / DRY | observations | 2 | Two parallel delivery-class determinations; spanning source shape declared in three test files. |
| 3. Test names | clean | 0 | Names match bodies; mutants documented in docstrings. |
| 4. Test value | clean | 0 | Exact-value / oracle assertions; parametrized rather than multiplied. |
| 5. Coverage | observations | 1 | engine.py 100%, shaped.py 99% (line 178, unchanged pre-sprint); conformance_sweep.py 94%. |
| 6. Type-ignore density | observations | 1 | 2 same-shape ignores in test_shaped_state.py; 5 in the phase-1 demo. |
| 7. Spec <-> codebase | clean | 0 | Signatures, docstrings, Raises match spec; write-mode contract met. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before review.md. |
| 9. Pre-commit | clean | 0 | `pre-commit run --files` on all surviving changed files: all hooks passed (ruff, format, mypy strict src). |
| 10. Demos | deferred | 0 | deferred to orchestrator |

## Findings

### Gate 2: Consistency / DRY

- **obs 1 (observation)**: `build_windowed_source_query_specs` (engine.py, final comprehension) decides `write_mode` from `spec.event_log`, while `source_window_delivery` (engine.py:191) classifies the same unit for `tables()` from the plan unit type. Two determinations of one delivery class, agreeing today by the spec's design; only the windowed test (`test_windowed_is_the_horizon_compile_at_the_window_end`) ties them together.
- **obs 2 (observation)**: The spanning source shape is declared three times in tests: `_SPANNING_SHAPE` dict (tests/playback/test_shaped_state.py), `_SPANNING_TABLES`/`_SPANNING_LOG` (tests/exporters/source/test_horizon_compile.py), and the one in test_spanning_export.py. A shared builder under `_support/` would remove the drift risk.

### Gate 5: Coverage

- **obs 3 (observation)**: tests/_support/conformance_sweep.py lines 101 and 106 (the `checks` non-string and empty `reason` usage-error branches of `expected_checks`) and 125 (skip of an emit whose files are gone) are uncovered, as is 46 (outside-test return). Error branches in a test plugin; the marker-validation errors are the plugin's only guard against a mis-written marker.

### Gate 6: Type-ignore density

- **obs 4 (observation)**: tests/playback/test_shaped_state.py `_NOTICING_SHAPE` carries two `# type: ignore[dict-item]` / `[index]` on indexing `_SPANNING_SHAPE: dict[str, object]`; typing the constant (or a typed builder, cf. obs 2) removes both. The phase-1 demo adds five more (demos are outside the tests/ heuristic, noted only).

## Notes

- Config boundary: no config-sourced defaults introduced. `tables: ... | None` and `assert declared.issuperset(tables)` are internal-seam validation after both callers validate; `log_from_sim_time=0` is passed explicitly by shaped `state`, not defaulted.
- Gate 7: `build_source_horizon_specs` and `build_windowed_source_query_specs` match spec signatures and Raises; `_compile_state_specs` was renamed `_compile_dimensional_state_specs` (spec permitted); `_rewrite_specs_base_relations` deleted as specified.
- Gate 5 command: `pytest tests/exporters/source tests/playback tests/exporters/test_base_relations.py --cov=...` : 962 passed, shuffled. `tests/_support`: 134 passed.
- Gate 9 output: trailing whitespace, end of files, check yaml, ruff, ruff format, mypy (strict, src): Passed; toml and understand-bundles skipped (no files).
- Gate 10: deferred to orchestrator (the exclusive gate is held by the running make check).

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 4 observations recorded.
