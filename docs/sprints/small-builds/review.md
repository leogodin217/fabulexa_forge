# Sprint Review: small-builds

**Date:** 2026-12-11
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base 92cd989 (merge-base with `small-builds`); commits 1c4c5ca, 0f4ad94, 5c58475; sprint notes read for all three.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No TODO/Future/pass scaffolding; no inert renames (only `loader = load_corrupt_config`, a branch of an if/elif chain); every sprint-added src symbol has a production caller; `with_join_index` is gone from src and tests. |
| 2. Consistency / DRY | observations | 2 | `_ENGINE_NAMESPACE` literal; two near-twin order-key index constants in engine.py. |
| 3. Test names | clean | 0 | New test names match bodies; determinism test builds twice; order tests assert exact sequences. |
| 4. Test value | observations | 2 | Cross-module test-builder import; one weak `is not None` assertion. |
| 5. Coverage | observations | 1 | All changed modules at or above 90%; refusal paths for a membership source's unknown name uncovered. |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added. |
| 7. Spec <-> codebase | observations | 4 | Contracts match; presentation.py absent from the Files table; example allowlists touched against "What Doesn't Change"; stale prior-sprint demo; matrix.md header churn. |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before this file. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, no file modified. |
| 10. Demos | clean | 0 | Three demos, run twice: exit 0 and byte-identical output. |

## Findings

### Gate 2: Consistency / DRY
- **O1** `src/fabulexa_forge/exporters/source/init.py:56` `_ENGINE_NAMESPACE = "engine__"`. Decision 8 says the namespace is contract-defined and composes no table name; the literal is still a hard-coded copy of a contract fact (the rest of src carries `engine__` only in docstrings and `reader/conformance.py:210-211`). It is contract vocabulary, not domain logic, and the sidecar exposes no prefix to read. Observation.
- **O2** `src/fabulexa_forge/exporters/streaming/engine.py:148` `_IDX_JOIN_INDEX = 4` beside `_AFTER_IMAGE_START = 4`; both are 4 because join_index is the first column after the prefix. Correct, but coupled by coincidence of value. Observation.

### Gate 4: Test value
- **O3** `tests/exporters/source/test_event_log_join_index.py:21-24, 19` imports `build_element_join_index_emit` from a streaming test module and `SAME_INSTANT_WAITERS` from a derivations test module. Builders living in test modules and imported across areas; the repo has `_support` / `_fixtures` for this. Observation.
- **O4** `tests/integration/test_corrupt_source_init.py:126` `assert before[run_at] is not None` pins existence, not value, on a known-state fixture. Line 125's chained `==` is safe (it compares to an int). Observation.

### Gate 5: Coverage
Coverage (pytest-cov, area test files, --cov per module):
- `exporters/source/init.py` 100%; `derivations/membership_state_at.py` 100%; `derivations/membership_events.py` 99% (miss line 270, the `ordered=False` return, unchanged code reached by callers outside the file set run).
- `tools/build_dataset_pack.py` 97% (misses 223, 443-445, 452; none of them lines this sprint changed).
- `exporters/source/events.py` 96%; `source/plan.py` 93%; `streaming/presentation.py` 98%; `streaming/debezium.py` 98%; `streaming/engine.py` 91%; `playback/events.py` 98%; `playback/snapshot.py` 90%; `playback/stream_render.py` 90%.
- **O5** `src/fabulexa_forge/exporters/source/plan.py:2233, 2357, 2365`: the `SourceColumnUnresolved` refusals for a membership source's unknown `rename` / `only` / `ignore` name stay uncovered (checked with the plan, ignore-plan and join-index tests). The sprint widened these paths (message now names `join_index`) and added no test for them. Observation.

### Gate 7: Spec <-> codebase
Contracts compared: `fold_row_column_names`, `build_membership_events_sql`, `build_membership_state_at_sql`, `generate_source_init_config`, `_load_packed_config` all match the spec's signatures, docstring meaning and Raises. Sprint-note decisions agree with the code.
- **O6** `src/fabulexa_forge/exporters/streaming/presentation.py` (not in the spec Files table). The spec's behaviour paragraph requires `rename` and the collision refusal "of the stream's naming authority", which lives in presentation.py; the Files table named only engine.py for it. Spec-time miss; the change is needed and in scope. Observation.
- **O7** `docs/examples/{saas-billing,parent-child}/expected-empty.yaml` and `tests/qa/test_run_gates.py` edited though "What Doesn't Change" lists curated example configs. These are QA zero-row allowlists, not export configs, and Decision 7 (engine kinds active) makes the empty `pairing` / `decision` tables ship, so the merge gate needs the entries. Spec-time miss in the "What Doesn't Change" list, not an implementation fault. Observation.
- **O8** `docs/sprints/playback-selection-surface/demos/phase_2_fold_keywords.py:100,150,153` still passes the removed `with_join_index` keyword and now raises TypeError. No test or Makefile target runs old sprint demos (checked), so nothing fails; the demo is a historical artifact. Observation.
- **O9** `docs/qa/merge-gate/matrix.md:3` header changed `--step-timeout 1800` to `900` and gained a readme-cell sentence (regenerated page). The timing columns of saas-billing rows other than `source` and `corrupted-source` moved too (corrupt-every-op 29.2 -> 30.1 s). Regeneration churn beyond what the spec asked to re-run. Observation.

Config-boundary: no defaults, `or` fallbacks or swallowed config errors added. `rename.get(JOIN_INDEX_COLUMN, JOIN_INDEX_COLUMN)` (presentation.py) is an identity default for an optional rename map, not an invented value. Pack builder's `operations` branch refuses an unrecognised document with a specific error.

## Recommendation

**APPROVED-WITH-NOTES** (no blockers; O1-O9 are observations for the user's per-item decision).
