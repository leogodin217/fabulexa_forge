# Sprint Review: recipe-world-and-windowed-check

**Date:** 2026-12-04
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No new public src symbol; `materialized` kwarg has a production caller (engine.py:251). No TODO/Future/inert aliases. |
| 2. Consistency / DRY | observations | 1 | `_export_recipe` in test_base_recipes.py parallels sibling corpus run helpers (still distinct per mode). |
| 3. Test names | clean | 0 | Names match bodies, incl. notice-sequence and compare-equal tests. |
| 4. Test value | observations | 1 | Pinned notice literal is claimed "captured from unfixed code"; not re-derivable from the tree. |
| 5. Coverage | clean | 0 | base_relations.py 100%, source/engine.py 100%; new test file has no src module. |
| 6. Type-ignore | clean | 0 | 0 `type: ignore` added. |
| 7. Spec <-> codebase | observations | 2 | All claims decided by a passing test; base-slice-at horizon ids left the ledger by case removal (spec-sanctioned). |
| 8. Workspace | clean | 0 | `git status --porcelain` empty. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, format, mypy strict, bundles). |
| 10. Demos | observations | 1 | All 4 demos exit 0 twice; phase 3 demo's case-id list order varies run to run. |

## Findings

### Gate 2: Consistency / DRY
- **obs 1**: tests/recipes/test_base_recipes.py:48 `_export_recipe` is used by two tests (not a one-use helper); it duplicates the open/anchor/export shape the other corpora test files inline, but each corpus exports through a different engine, so no merge is due. observation.

### Gate 4: Test value
- **obs 2**: tests/exporters/source/test_windowed_event_log.py:82-85 `_DRIP_NOTICES` is documented as captured from the unfixed code. The tree holds only the fixed code, so the "unchanged" claim rests on the implementer's word. observation.

### Gate 7: Spec <-> codebase
- **obs 3**: tests/port_ledger.yaml: the five `base-slice-at` horizon ids (1 drip + 4 honest) left the ledger because the case is no longer generated (tests/incremental/test_horizon_acceptance.py:61), not because the case passes. This follows the spec (Decision 12), and test_case_list_excludes_every_base_slice_at_recipe (test_horizon_acceptance.py:198) pins the exclusion by reading configs; it does not meet the ledger rule's literal wording ("only by its test passing"). observation.
- **obs 4**: The spec's contract says Phase 1 test must pin the notice sequence "recorded as a literal ... captured once before the change"; the implementation did so (obs 2).

### Gate 10: Demos
- **obs 5**: docs/sprints/recipe-world-and-windowed-check/demos/phase_3_windowed_closeout.py prints the collected case ids in collection order, which pytest-randomly shuffles; the sorted output is identical across runs, the raw output is not.

## Delivery claims and deciding tests

Full run: `gate uv run pytest tests -q -p no:randomly --cov=src/fabulexa_forge`: 6344 passed, 18 skipped, 704 xfailed, no XPASS(strict), no failed/error.

| Claim | Deciding test | Result |
|---|---|---|
| 25 fixture passes C1-C20 + open_emit | tests/recipes/test_recipe_conformance.py:21 | pass; also asserts no skips |
| 26-28 dimensional recipes | tests/recipes/test_recipes.py:54 [fact-from-membership, fact-fk-via-membership, fact-identity-via-thin-dim] | pass |
| 29-31 source recipes | tests/recipes/test_source_recipes.py:61 | pass |
| 32-33 base-current-state, base-exclude-kind | tests/recipes/test_base_recipes.py:92 | pass |
| 34 rename-table / rename-descriptions | tests/recipes/test_base_recipes.py:92 and compare-equal test :102 | pass |
| 35 corpora + determinism | test_recipes.py:54, test_source_recipes.py:61, test_base_recipes.py:92, tests/recipes/test_determinism.py:133 | pass |
| 36 other consumers not flipped | full run: no unexpected pass, no off-ledger failure | pass |
| 37 no base.slice_at cases | tests/incremental/test_horizon_acceptance.py:198 (list built at :61 from configs) | pass |
| 38 horizon cases green | test_horizon_acceptance.py:150, :180 | pass |
| 39 where-narrowed drip / explicit window | tests/incremental/test_driver.py:1606, :1494 | pass |
| 40 7 history rows | tests/writers/test_csv.py:67, tests/writers/test_duckdb.py:53, tests/exporters/test_query_spec.py:52 (comment present in each) | pass |
| 41 notices | tests/exporters/test_notices.py:400, :501 | pass |
| 42 customer/order shadow | tests/exporters/test_base_relations.py:270 area (`test_dimensional_fk_hop_shadowed_total`) | pass |
| 43 ledger areas empty | tests/port_ledger.yaml (no incremental/exporters/writers key); phase 4 demo exit 0 | pass |
| 47 (diagnosis half, Decision 21 fix) | tests/exporters/source/test_windowed_event_log.py:171 (per-window oracle), :187 (notices), :195 (empty window), :206 (drained equals one-shot), :222 (only the log materializes); tests/exporters/test_base_relations.py:172 (materialized wrap) | pass; the real-emit peak numbers live in scratch REPORT.md and were not re-measured |

Ledger rule audit: the 23 in-scope recipes ids and the 4 exporters, 2 writers and incremental ids that left the ledger all pass in the full run. No test was skipped or deleted; the `pytest.skip` for base.slice_at was replaced by case exclusion (obs 3). No bare base-format version literal found in the added lines. Recipe target tables use domain names (`fact_bed_stay`, `bed_waits`, `queues`, `waiter_log`); engine kind names appear only as source addresses, and in `mode: base` configs.

Config boundary: the only src change adds `materialized: bool = False`, an internal helper argument set from `spec.event_log`; no author-configurable value is defaulted. PASS.

Src diff: shadow_base_relations (src/fabulexa_forge/exporters/base_relations.py:22) and `_compile_at` (src/fabulexa_forge/exporters/source/engine.py:246-254): output-identical (same CTE body, `AS MATERIALIZED` keyword only); docstrings updated.

## Files read

CLAUDE.md; .claude/skills/review-sprint/SKILL.md; docs/sprints/recipe-world-and-windowed-check/{spec.md,state.yaml}; src/fabulexa_forge/exporters/base_relations.py and source/engine.py (diff); tests/exporters/source/test_windowed_event_log.py; diffs of tests/exporters/{test_base_relations,test_notices,test_query_spec}.py, tests/incremental/{test_horizon_acceptance,test_driver}.py, tests/writers/{test_csv,test_duckdb}.py, tests/recipes/{test_base_recipes,test_recipe_conformance,_recipe_fixture}.py, tests/port_ledger.yaml; examples/recipes configs for the nine rewritten recipes (six read in full, base three via config body); phase_4 demo (head); demo outputs for all four demos (two runs each); pre-commit and coverage outputs.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; observations 1-5 recorded for the user's per-item decision.
