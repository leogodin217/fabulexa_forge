# Sprint Review: defect-model-v2

**Date:** 2026-12-06 (re-review after blocker fix cycle 1)
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base 26f471c (merge-base with base-format-15), HEAD 41e82f2 (first review: 6dedc09). 379 files; 39 under `src/`.

## Re-review (blocker fix cycle 1)

All three blockers are **resolved**. Cleanup commit 41e82f2 touched five files (`impact/touched.py`, the phase 1 and phase 2 demos, `tests/reader/_fixtures_build.py`, review.md). Gates 1 and 10 re-run in full; gates 2, 3, 4, 7, 8, 9 applied to the cleanup diff; gates 5 and 6 carried forward (the diff deletes one uncovered function and edits one docstring, adds no `type: ignore`; the only coverage change is that `touched.py`'s uncovered lines 371-373 are gone). Recommendation moves from REVISIONS NEEDED to APPROVED-WITH-NOTES. Observations from the first review are carried forward verbatim below.

- Blocker 1 (`act_series`): deleted; module docstring rewritten and no longer names it. `find_references` on `series_reach` shows production callers in `contract_rules.py` and `oracles_history.py`. A name-count scan of every `def`/`class` the sprint added under `src/` found no symbol with fewer than two occurrences; the twelve public names with exactly two (`anchor_images`, `c10_clause`, `c16_clauses`, `c7_clauses`, `cell_clauses`, `eligible_clause`, `engine_clause`, `failing_rows`, `member_kind_clause`, `origin_clause`, `reference_clause`, `tracked_series_cells`) each have one production call site. No other dead sprint-added symbol.
- Blocker 2 (phase 1 demo): exits 0 in about 52s on both runs; output identical.
- Blocker 3 (phase 2 demo): exits 0 on both runs ("unclassified: 0", identical 112, apply to run 32, plus membership-key cases). The rebuild unpacks `git archive b8b7a49 src` (read-only) into `code-b8b7a49` under a `tempfile.TemporaryDirectory()` (`phase_2_locators.py:506,346`), not the repo; `git status --porcelain` is empty after the run.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 obs (blocker 1 resolved) | `act_series` deleted; no other sprint-added symbol without a production caller; no TODO/Future scaffolding |
| 2. Consistency / DRY | observations | 3 | ~45 single-call helpers in impact/; `_is_reference` beside `validate.is_reference_column`; `engine_column_contract` single-site |
| 3. Test names | observations | 1 | one trivially-true order test; others verified honest |
| 4. Test value | observations | 2 | chained `==` asserts on set fixtures; rest well pinned |
| 5. Coverage | observations | 2 | all new files >= 97%; 5 uncovered defensive/error lines |
| 6. Type-ignore density | clean | 0 | 2 added in total, 1 file |
| 7. Spec <-> codebase | observations | 3 | `resolve_impacts` drops `rule`; `declared_sidecar` gained `slice_at`; spec prescribed the dead `act_series` |
| 8. Workspace | clean | 0 | `git status --porcelain` empty; no untracked files |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, ruff format, mypy strict, bundles) |
| 10. Demos | observations | 1 obs (blockers 2, 3 resolved) | all 8 demos exit 0 on both runs; seven identical, phase_6 differs only in a temp-dir path inside a message |

Config boundary (primary CLAUDE.md focus): clean. Every `.get(...)` / `or ()` added in `src/` is on sidecar or internal state (`records.get(kind)`, `column.references_kinds or ()`); no author-config value is defaulted, no swallowed config-validation error. No hard-coded table/column lists beyond reader constants (C18 run columns) reused from the reader. No `print`, TODO, or commented-out code in `src/`.

## Findings

### Gate 1: Dead code

- **BLOCKER 1 (RESOLVED in 41e82f2)**: `act_series` in `/home/leo/projects/worktrees/defect-model-v2/src/fabulexa_forge/corrupters/impact/touched.py:351` is a public sprint-added function with no references anywhere (`find_references` returns only the definition; `git grep` finds it only in the module docstring and spec/state docs). Lines 371-373 are the only uncovered lines in the file. Every consumer calls `series_reach` directly; the module docstring even calls `series_reach` "the one series-key builder". Delete it and fix the docstring sentence that calls it "its `(draft, series)` projection". Per gate 1 the chain must end in a production caller.
- observation: `impact/groups.py` `dense_order_sql` and similar are used (verified by name counts); no other zero-caller symbol found among the ~190 `def`/`class` added under `src/`.

### Gate 2: Consistency / DRY

Re-review: the cleanup diff adds no new top-level definition in `src/` and only removes one; the phase 1 and phase 2 demo helpers are demo code, not package helpers. Observations below carried forward verbatim.

- observation: about 45 sprint-added helpers are called from exactly one site (for example `_cell_touches`, `_pin_fails`, `_origin_projection`, `_bound_sql`, `cell_clauses`, `c10_clause`, `failing_rows`, `_c6_cell_value`). Most split long oracle bodies, which is readable, but several are tiny (`_is_reference`, `_is_member_kind`, `_retype_drafts` wrappers). CLAUDE.md "Premature helpers" row applies; recorded, not blocking.
- observation: `oracles_references.py:331` `_is_reference` (prop__ with `references` or `references_kind_column`) sits beside `corrupters/validate.py:88` `is_reference_column` (prop__ with `references`). Different predicate on purpose, but the near-twin names invite misuse; one docstring cross-reference would cover it.
- observation: `engine_column_contract` is referenced at 3 sites in `src/` (def, one caller, one doc mention); fine, listed for completeness.

### Gate 3: Test names

Re-review: cleanup changes no test function (one docstring in `tests/reader/_fixtures_build.py`). Observation below carried forward.

- observation: `tests/corrupters/operations/test_schema_drift.py:404` `test_declaration_order_of_maps_is_irrelevant_to_result` builds two ops with keyword arguments in different order; Python keyword order cannot affect a pydantic model, so the test cannot fail for the reason it names. Sampled and honest: `test_correlated_high_weight_lands_on_matching_row_deterministically` (asserts the located row), `test_check_oracles_are_one_per_check_code_in_number_order`, `test_one_record_per_draft_in_draft_order`.

### Gate 4: Test value

Re-review: no test body changed. Observations below carried forward.

- observation: chained equalities `assert declared == failing == expected` and `outcome.units_selected == outcome.units_affected == len(outcome.drafts) == 1` (4 sites in the diff). They are over non-None fixture values, so the transitive-None risk is theoretical.
- observation: the operation tests (`test_dangle_reference`, `test_delete_rows`, `test_duplicate_rows`, `test_null_cells`) were rewritten wholesale; group-of-3 bodies differing only in literals were not found in the sampled files. `tests/corrupters/impact/` carries a differential oracle suite against `validate`, which pins behavior strongly.

### Gate 5: Coverage

Carried forward from the first review (cleanup diff only deletes the uncovered `act_series`, so `touched.py` is now fully covered by the same suite).

`uv run pytest tests/corrupters tests/reader tests/recipes/test_corrupt_recipes.py --cov=corrupters --cov=reader`: 2497 passed, 23 xfailed, 99% total. New files: every `impact/*.py`, `_shapes.py`, `_acts.py`, `self_check.py`, `engine.py` at 100% except `oracles_rows.py` 99%, `touched.py` 98%, `_units.py` 98%, `manifest_build.py` 97%.

- observation: uncovered defensive paths: `oracles_rows.py:529` (C9 table lacking a pin column) and `:539` (more than one row for a pinned id), `mirrors.py:255` and `:306` (history absent / member kind column name guard), `manifest_build.py:287-288` (manifest write failure wrapped in `ExportRuntimeError`), `_units.py:190-191,620,668`.
- observation: `reader/conformance.py` new C18 cast branches are covered; remaining uncovered reader lines predate the sprint region.

### Gate 6: Type-ignore density

Carried forward unchanged (cleanup adds no `type: ignore`).

Clean: 2 `type: ignore` added in tests, both in `tests/corrupters/operations/test_null_cells.py`. Below the heuristic.

### Gate 7: Spec <-> codebase

Re-review: the `act_series` removal agrees with the 7c observation below (the spec's builder was superseded); the `_fixtures_build.py` docstring now matches Decision 17 (no `prop__<kind>_type` exclusion from `schema_drift`). Observations carried forward verbatim.

- observation (7b): spec contract `resolve_impacts(scope, rule)`; implementation is `resolve_impacts(scope)` with `DefectDraft` carrying `rule`. The spec explicitly allowed either; engine passes the scope only. Acceptable.
- observation (7b): `declared_sidecar` in `tests/corrupters/_helpers.py` takes a required `slice_at` the spec signature lacks (notes P7-b). Improvement; update the spec/doc at the fold.
- observation (7c): the spec prescribed `act_series` as "the one series-key builder" while the implementation (correctly) built `series_reach` with reach/phase columns, leaving `act_series` an unused projection. A spec-time miss: the spec's builder was replaced by a richer one and the leftover was kept. Also `docs/architecture/corrupters.md` still names the deleted `_impact.py` / `beyond-c1-c12` (scheduled doc fold; observation only).
- Contract compliance: `check_output_against_manifest` message and sort order match spec; `build_defect_manifest(tables=...)` present; `DEFECT_MANIFEST_VERSION` bump present; `Corrupter.apply` returns `AppliedOperation`; engine order matches the seven steps with self-check before `write_defect_manifest`.

### Gate 8: Workspace

Clean: `git status --porcelain` empty (the review.md write is the only change). Re-review: empty before and after the demo runs.

### Gate 9: Pre-commit

Clean: `pre-commit run --all-files` once, exit 0, all hooks passed. Re-review at 41e82f2: exit 0 again.

### Gate 10: Demos

Each `docs/sprints/defect-model-v2/demos/phase_*.py` run twice under `timeout 600`. First-review results below; re-review results follow.

**Re-review:** all eight demos exit 0 on both runs. Outputs identical between runs excluding timing, except:
- observation: `phase_6_self_check.py` prints the random temp dir of a `CorruptError` message (`/tmp/tmpXXXX/out-forced`), so its output differs run to run in that one line; not a determinism fault in the product, but a normalising step in the demo would make it comparable.


- **BLOCKER 2 (RESOLVED in 41e82f2; demo now exits 0, ~52s)**: `/home/leo/projects/worktrees/defect-model-v2/docs/sprints/defect-model-v2/demos/phase_1_claims_first.py` produces no output and is killed at 600s on both runs (exit 124); a further `-u` run was killed at 150s with the machine otherwise quiet. It reads `tests/port_ledger.yaml["corrupters"]` and runs those node ids under `--runxfail`; this sprint removed the `corrupters` entries from the ledger (`tests/port_ledger.yaml` -29), so the demo no longer matches the tree it ships in.
- **BLOCKER 3 (RESOLVED in 41e82f2; demo now exits 0)**: `/home/leo/projects/worktrees/defect-model-v2/docs/sprints/defect-model-v2/demos/phase_2_locators.py` exits 1 on both runs: "FAIL: 137 golden case(s) fit no named category". It classifies the goldens against start commit 57c61af, and phase 5 (manifest v2, new impact codes) later changed those goldens again, so the phase-2 categories no longer cover them. Outputs of the two runs are byte-identical (111301 bytes each), so this is staleness, not nondeterminism. The product code is not at fault.
- phases 3, 4, 5, 6, 7, 8: exit 0 on both runs; output byte-identical between runs (timing lines excluded; none differed).

## Recommendation

**APPROVED-WITH-NOTES** (re-review) - no blockers; the three blockers of the first review are resolved in 41e82f2. Observations (gate 1: 1, gate 2: 3, gate 3: 1, gate 4: 2, gate 5: 2, gate 7: 3, gate 10: 1) are surfaced for the user's per-item decision. Mergeable.

First-review recommendation, kept for the record: REVISIONS NEEDED - three blockers (mechanical rule: any blocker). Blocker 1 was a genuine dead symbol; blockers 2 and 3 were demos that failed at sprint HEAD because later phases changed what they read.
