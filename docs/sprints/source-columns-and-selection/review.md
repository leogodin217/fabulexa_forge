# Sprint Review: source-columns-and-selection

**Date:** 2026-12-03
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base e5dd21f (merge-base with base-format-15); commits 2fff207, 3ec9ead, d4b9f6f, 4b5023b.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | No scaffolding markers, no inert renames. Every sprint-added public symbol has a production caller. Two small items below. |
| 2. Consistency / DRY | observations | 1 | Moved helpers (`declared_domain`, `surface_type`, `rendered_reference_type`) replace their old copies; no duplicates left. Three single-call helpers in source/plan.py. |
| 3. Test names | clean | 0 | New test names checked against bodies (claims 28-31, 34, 35, 37, 39 sampled in full). Names match what the bodies assert. |
| 4. Test value | clean | 0 | Parametrization is used where inputs vary. The only `is not None` asserts are type-narrowing guards carrying messages. No exact-value asserts replaced by weak ones. |
| 5. Coverage | observations | 2 | Targeted run: 2223 passed, 192 xfailed (ledger), exit 0. No new file under 85%. Two uncovered branches in the sprint diff (below). |
| 6. Type-ignore density | clean | 0 | Zero `type: ignore` markers added in tests. |
| 7. Spec <-> codebase | observations | 2 | Contracts match the spec. Spec file tables missed files the work had to touch. Orchestrator decisions S3-1..S3-4 judged acceptable. |
| 8. Workspace | clean | 0 | `git status --porcelain` is empty. |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit code 0; all hooks passed. |
| 10. Demos | clean | 0 | All four demos exit 0 and are byte-identical across two runs. |

## Findings

### Gate 1: Dead code

- **finding 1 (observation)**: `SourceStateTablePlan.kind_labels` defaults to `()` (src/fabulexa_forge/exporters/source/plan.py, field after `description`). Its docstring says the default exists so that "a unit built for pure type discrimination (never compiled)" needs no change. That is a default added for test construction on a production type. It is not author config (the planner always stamps it), so it is not a config-boundary violation.
- **finding 2 (observation)**: `membership_reference_fields` (src/fabulexa_forge/reader/sidecar.py:1694) has no `continue` coverage at :1712. This is non-load-bearing.
- find_references results: `membership_tables`, `membership_table`, `membership_reference_fields`, `rendered_reference_type`, `KIND_OUTPUT_SUFFIX` and `declared_domain` all have production callers. `surface_type` is called only by `rendered_reference_type` and tests, and that chain ends in production callers in base and source plan. `build_changes_object_expr` is still called at events.py:884.

### Gate 2: Consistency / DRY

- **finding 1 (observation)**: Single-call helpers in src/fabulexa_forge/exporters/source/plan.py: `_member_kind_column` (:448, one call at :481), `_is_where_key` (:1500, one call at :1550), `_where_not_constant_message` (:1466, one call at :1562), `_records_changes_keys` (one call in `_build_event_source_plan`). Each reads fine and has a docstring. This is CLAUDE.md "Premature helpers", cosmetic only.

### Gate 5: Coverage

Per-file coverage of files the sprint changed (targeted dirs):

| File | Coverage |
|---|---|
| exporters/source/plan.py | 94% |
| exporters/source/events.py | 93% |
| exporters/source/renders.py | 89% |
| exporters/source/columns.py | 100% |
| exporters/election.py | 100% |
| exporters/populations.py | 100% |
| exporters/selection_spine.py | 97% |
| exporters/base/plan.py | 99% |
| exporters/dimensional/fk.py | 98% |
| exporters/dimensional/validation.py | 98% |
| reader/sidecar.py | 98% |
| exporters/source/init.py | 22% |

`init.py` is exercised by S4 tests outside the targeted dirs; the sprint only deleted a guard from it.

Uncovered lines inside the sprint's diff:

- **finding 1 (observation)**: events.py:453 (`return "", id_expr`, the no-declared-target edge in `edge_translation_join`). No events-source test covers an any-kind property with an empty `references_kinds`. The state render covers this case (claim 11), but the event log arm does not.
- **finding 2 (observation)**: events.py:706 (`_records_changes_group`, the branch where an elected `render` value is rendered inside `changes`). This is a refactored behavior path with no coverage in the targeted dirs. Also selection_spine.py:233 and :257 (`declared_domain` returning None for a kind in neither registry, and `_ref_kind_domain` with an absent sibling) became uncovered when the function moved out of dimensional. These are moved-verbatim code, not new error paths.
- No other uncovered error path is in the sprint's diff. Every new raise site (`SourceWhereColumnUnresolved`, `SourceWhereNotConstant`, `SourceSliceOnlyRead` for a kind column, `SourceTableMembershipUnknown`) is exercised.

### Gate 7: Spec <-> codebase

- **finding 1 (observation, spec-time miss, 7c)**: The phase file tables left out files the work had to touch. Phase 3 omitted `test_events_render.py` and `tests/exporters/test_election.py` (S3-3). Phase 4 omitted `test_renders.py` (S3-4) and `exporters/source/columns.py` (`KIND_OUTPUT_SUFFIX`). Phase 2 omitted `tests/exporters/test_populations.py` and `tests/exporters/dimensional/test_grains_failfast.py` (the mock now raises from `membership_table`). Success criterion 4 says dimensional tests are "unchanged apart from imports", and `test_grains_failfast.py` has a 4-line change. It follows from the locator delegation, so it is justified. The fix belongs in the spec process: grep for consumers of every changed contract when building file tables.
- **finding 2 (observation)**: Orchestrator decisions judged:
  - S3-1 (three `test_where_plan` tests follow the shipped `predicate-value-outside-domain` rename): acceptable. It is a rename already in the codebase, and the tests keep their subject.
  - S3-2 (six version-neutral tests un-ledgered): acceptable. They pass, and the ledger's strict xfail rule requires removing passing ids.
  - S3-3 and S3-4 (migrating files in the phase that turned them red): acceptable, with the spec-table miss above.
  - Old author collections moved onto each owner's engine-written `booking__free_list`: consistent with format 15.
- Contract compliance: `surface_type` and `rendered_reference_type` signatures and docstrings match the spec. The junction `ORDER BY` is `record_id, join_index, joined_sim_time`, then the non-structural columns. `SourceEdgeSurface.kind_column` is required. `check_kind_declared` reads the registries. `declared_domain` moved verbatim. The config docstrings are updated.
- Config boundary: no defaulted author value, no swallowed validation error, no invented mapping value. `TableNotFoundError` is converted to the same named exceptions with unchanged messages. Population, where and render keys all raise on a missing or invalid name.

## Closing checks (Phase 4 gate, at sprint end)

- No ledger id of `tests/exporters/source/test_(plan|where_plan|renders|events_render|provenance).py` in `tests/port_ledger.yaml`: HOLDS (0 matches).
- `test_emit_predating_history_tracked_raises` in the ledger: HOLDS (0 matches).
- `SourceHistoryTrackedRequired` under `src/`: HOLDS (Python text search finds none).

## Recommendation

**APPROVED-WITH-NOTES**: no blockers; 7 observations recorded across gates 1, 2, 5 and 7.
