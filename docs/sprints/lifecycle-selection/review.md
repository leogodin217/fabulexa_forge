# Sprint Review: lifecycle-selection

**Date:** 2026-12-14
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** 67bbe7b..HEAD (98 files), sprint notes read for 5d02143 bc5c49c bb6aa20 dab7d50 34d595e 3b26090 852606b.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | blockers | 2 | `build_state_selection_intervals_sql` + `_interval_probes_sql` have no production caller (blocker); unreachable `where is None` branch |
| 2. Consistency / DRY | observations | 2 | `_resolve_unit_state` / `_resolve_stream_state` near-twins (per-mode pattern); single-caller fold helpers |
| 3. Test names | clean | 0 | Sampled names in journey_grain, state_checks, state_tables, config/state_selection against bodies; Phase 7 relabelled the Claim 33 tests |
| 4. Test value | observations | 1 | Parametrization used well; no weak-assertion shapes beyond `is not None` narrowing asserts; `build_state_selection_intervals_sql` is exercised only as a test oracle |
| 5. Coverage | observations | 2 | Added src files 99% (131 stmts, 1 miss); journey-dim FK population and journey count path untested |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests |
| 7. Spec <-> codebase | observations | 3 | Spec 7c miss: intervals function prescribed but fold classifies per sub-event; docstring drift in streaming selection; StateColumnAsWhereKey wording moved off the spec text |
| 8. Workspace | clean | 0 | `git status --porcelain` empty after demos ran (demo `__pycache__` is gitignored) |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (trailing ws, eof, yaml, toml, ruff, ruff format, mypy strict, understand bundles) |
| 10. Demos | clean | 0 | All 8 demos exit 0 twice; outputs identical after normalising tmp paths and timings |

Config boundary (primary focus): clean. No `or`-fallbacks or `dict.get` defaults on author-configurable values were added. `where = stream.where or {}`, `source.state or {}` and `source.where or {}` are optional-field absence detection over `None` defaults. `journey_lifecycles` asserts the parse-required `lifecycles` rather than defaulting it. `init` proposes the journey fact, as the boundary allows. The new `StateSelection`, `lifecycles` and `state` fields are all `None`-default optional with parse refusals. No config-validation error is swallowed.

## Findings

### Gate 1: Dead code

- **finding 1 (blocker, medium)**: `src/fabulexa_forge/derivations/state_selection.py:257` `build_state_selection_intervals_sql` and its sole helper `_interval_probes_sql` (:211), about 150 lines, have no production caller. `find_references` shows only the `derivations/__init__.py` re-export (:93, :146) and `tests/derivations/test_state_selection_fold.py:44,211`, which uses it as a spans oracle. Phase 3's decision recorded that "events [are] classified per sub-event, not from intervals", so the fold never reads it. CLAUDE.md Dead Code ("uncalled functions") and Principle 8 apply: a derivation shipped in `src/` for tests to check the fold against. The fix is to move the oracle to `tests/_support` (or delete it with the tests that read it) and drop the `__init__` re-export. This also removes the in-function import of `build_records_row_ordinal_sql` (the cycle in finding 6, ruled medium/not-fixed): that import exists only to serve this dead function. The finding-6 cycle therefore has a cheaper fix than the one that was ruled on.
- **finding 2 (observation, small)**: `src/fabulexa_forge/exporters/dimensional/journey.py:170-171`. `check_journey_where_values` begins `if where is None: return`, but its only caller (`validation.py:788`, `check_source_where_values`) already returns when `source.where is None`. Coverage confirms line 171 is never reached. This is an unreachable branch ("impossible error handling").

### Gate 2: Consistency / DRY

- **finding 3 (observation, small)**: `source/plan.py:1856` `_resolve_unit_state` and `streaming/selection.py:169` `_resolve_stream_state` have the same body shape (check, drop absent columns via `BundleTableSites.drop`, refuse an unmarked absent column, filter the kept entries). They differ only in error class and wording. Both docstrings name this as the existing per-mode mirror of `_resolve_where_selection` / `_resolve_stream_where`, so it follows the package pattern. Recording it as the cost of that pattern.
- **finding 4 (observation, small)**: `row_state_events.py:595` `_selection_states_sql` and `:640` `_build_selected_fold_cte` are each called from exactly one site (the latter from `build_row_state_events_sql`). Both are large, documented CTE builders, so keeping them out of an already very long function is defensible; recording it against the "single-caller helper" rule.
- Finding 6 (in-function import, ruled medium): recorded per the brief. The view is that it is a symptom of finding 1 and not independently a defect.
- Finding 9 (plan.py discards typed forms for state tables, `plan.py:2053`): agree it is harmless. `_resolve_unit_state` computes `typed` and `_build_state_table_plan` throws it away, but the check still runs through `check_state_selection`. No defect.
- Finding 12 (demo fixture duplication): agree, the sprint directory is deleted at completion.
- Finding 14 (`journey_lifecycles` re-resolved on three paths: validation, grains, populations): cheap and pure. No defect found; each path resolves the same registry order.

### Gate 4: Test value

- **finding 5 (observation, small)**: `tests/derivations/test_state_selection_fold.py:206-226` (`selection_spans` / `spanned_at`) is the only consumer of the dead intervals derivation (see finding 1). If the oracle moves to tests, these helpers move with it. Otherwise the tests are well parametrized (`test_journey_grain.py:394/547/588`, `test_state_checks.py:95/137/167/270`, `test_state_tables.py:111/150/169/256`). The `assert x is not None` hits are type-narrowing asserts, not value checks. The repo points at no mutant registry, so that check did not apply.

### Gate 5: Coverage (`gate --parallel uv run pytest -n 6 --cov ...`, 5935 passed, shuffled)

Files added this sprint under `src/`:

| File | Stmts | Miss | Cover | Missing |
|---|---|---|---|---|
| `derivations/journey.py` | 14 | 0 | 100% | |
| `derivations/state_selection.py` | 67 | 0 | 100% | |
| `exporters/dimensional/journey.py` | 50 | 1 | 98% | 171 |
| Total added | 131 | 1 | 99.2% | |

Overall TOTAL for the run is 91%, but the run is a subset of the suite (CLI, integration and recipes are excluded).

- **finding 6 (observation, small)**: `exporters/dimensional/populations.py:389`. The `journey` arm of `fk_destination_population_sql` (an fk into a journey-grain dim) is never executed by the run. This is sprint-added behavior with no test.
- **finding 7 (observation, small)**: `exporters/dimensional/grains.py:833`. The `journey` arm of `build_grain_count_sql` is not executed, so the count path for a journey table is untested. Other missed lines in the changed files (`validation.py` 553-554, 699-707, 1618-1656, 1739-1743; `windowing.py` 141-142, 198-202; `init.py` 99-102, 612, 746) were checked against the diff and are pre-existing branches or not in sprint-added hunks.

### Gate 7: Spec <-> codebase

- **finding 8 (observation, medium; spec 7c, "the audit caught what the spec didn't")**: spec § Phase 3 prescribed `build_state_selection_intervals_sql` and described the fold as classifying events "against its selection intervals". Implementation instead classifies per sub-event, with `lag(_selected)` in `_build_selected_fold_cte`, and the spec's function became unused. The spec prescribed a derivation the fold did not need once ties required per-sub-event classification (Phase 3 decision). The process fix is to have the spec name the intervals relation as a test oracle if that is its purpose. See finding 1 for the code side.
- **finding 9 (observation, small)**: `exporters/streaming/selection.py`, `resolve_stream_selection` docstring `Raises`. It lists an absent `state` column on an unmarked bundle under `StreamWhereNotConstant`, but `_resolve_stream_state` raises `StreamWhereColumnUnresolved` (and the new `errors.py` docstring says so). The docstring contradicts the code.
- **finding 10 (observation, small)**: spec § Phase 1 gives the `StateColumnAsWhereKey` message as `"... select lifecycle 'L''s state with ..."`. Phase 7 finding 2 changed it to "select the state of lifecycle 'L' with `state: {L: ...}`". The implementation is better than the spec; update the spec/doc wording before the sprint directory is removed.
- Contracts compared and matching: `StateSelection`, `lifecycle_state_domain`, `check_state_selection`, `build_state_selected_at_sql`, `build_row_state_events_sql` / copy-ranked (required `selection` keyword, no defaults), `KindStream.state`, `SourceEventSourceDecl.state`, `SourceDecl.lifecycles` / `state` parse rules, `build_journey_sql`, `JourneyLifecycleUnknown`, journey ORDER BY (spec keys plus tie-breakers), init's `fact_<T>_journey` and key. The sprint notes' decisions match the code (events classified per sub-event; exit = fold `d` at a non-deactivation class; plan carries `state_typed`).

### Gates 3, 6, 8, 9, 10: clean

- Gate 3: sampled test names against bodies in the four largest new files; no mismatches.
- Gate 6: no `type: ignore` markers added in tests.
- Gate 8: tree clean after the demos ran.
- Gate 9: pre-commit exit 0 on `--all-files`.
- Gate 10: `phase_1` through `phase_7_cleanup` and `phase_7_trace_domain` all exit 0 and print their SUCCESS line; run-1 and run-2 outputs identical after normalising tmp paths and elapsed times.

## Recommendation

**REVISIONS NEEDED** — one blocker (finding 1, dead derivation in `src/`), plus 9 observations.
