# Sprint Review: windowed-peaks-under-bound

**Date:** 2026-12-04
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** 9ddf028 (merge-base with base-format-15); phases 42c7cc6, dced288.
**Out of scope:** the real-emit re-measure (Phase 2 item 5, Claim 8) runs after this review.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | `_wrap_horizon_sql` has one call site; `log_sql is not None` is unreachable-false |
| 2. Consistency / DRY | clean | 0 | numbered-log builder is shared, not duplicated; no sibling duplicates found |
| 3. Test names | clean | 0 | renamed notice tests now say "once"; identity/boundary/one-horizon tests assert what they claim |
| 4. Test value | observations | 1 | after-fix ratios (8.25, 5.27) are far from the spec's ~1x; thresholds still carry the required margins |
| 5. Coverage | clean | 0 | 1204 passed; events.py/source engine.py 100%; dimensional engine.py 99% (only line 345, outside the diff) |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added |
| 7. Spec <-> codebase | observations | 1 | text-count read-site heuristic; all contracts otherwise match |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks passed |
| 10. Demos | clean | 0 | both demos exit 0; output byte-identical across two runs |

## Findings

### Gate 1: Dead code

- **finding 1** (observation): `_wrap_horizon_sql` is called from exactly one site (`_compile_horizon`), so it is a one-use helper. `src/fabulexa_forge/exporters/dimensional/engine.py:395`. It carries a real docstring and logic, so inlining is a judgment call.
- **finding 2** (observation): `log_sql if spec.event_log and log_sql is not None else spec.sql` in `_compile_at` (`src/fabulexa_forge/exporters/source/engine.py:214`, the `replace(...)` comprehension). `log_sql` is None exactly when `plan.events` is None, and then no spec has `event_log` set, so the `is not None` leg only narrows the type for mypy.

No `# TODO` / `# Future:` markers, no inert renames, and no unreferenced public symbols were found. `build_event_log_window_sql` has a production caller (`_compile_at`).

### Gate 4: Test value

- **finding 1** (observation): the memory tests pass with ratios well above the spec's "after ~1x". `tests/exporters/dimensional/test_windowed_compile.py` (`_PEAK_RATIO_LIMIT = 15.0`) records before 23.42 and after 8.25. `tests/exporters/source/test_windowed_event_log.py` (`_PEAK_RATIO_LIMIT = 7.5`) records before 10.51 and after 5.27. Both thresholds keep at least 1.25x margin (1.56x/1.82x and 1.40x/1.42x) and no retries were added. The residual of 5-8x one-shot is not asserted tighter, so a partial regression back toward the old number would still pass. The real-emit re-measure is what decides the bound.

### Gate 7: Spec <-> codebase

- **finding 1** (observation): `_wrap_horizon_sql` decides which presenters to materialize by counting occurrences of the quoted relation name in the SQL text (`sql.count(quote_identifier(name)) > 1`, `src/fabulexa_forge/exporters/dimensional/engine.py`, inside `_wrap_horizon_sql`, line 395 onward). A miscount (name inside a string literal or alias) moves only memory, never rows. The docstring states this. The identity test pins rows and `test_fixture_reaches_the_materialized_binding` pins that both bindings occur.

Contracts checked: `build_event_log_window_sql` signature, docstring and `>= from_sim_time ORDER BY id` narrowing match the spec; `build_event_log_sql` output is unchanged; the source engine no longer imports `compose_window_delta_sql`; `build_windowed_source_query_specs` opens one horizon and the notice literal is rewritten to once per window; the materialized count is 1; `measure_query_peak` matches its spec. The dimensional fix (materialize records presenters read more than once) is hypothesis (a) and stays inside the Phase 1 envelope. `base_relations.py` is untouched. No ledger entry flipped: `tests/playback/test_shaped_window.py` is 16 xfailed, `tests/port_ledger.yaml` unchanged. No bare base-format version literal was added.

## Recommendation

**APPROVED-WITH-NOTES** - no blockers; four observations recorded.
