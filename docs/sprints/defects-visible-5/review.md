# Sprint Review: defects-visible-5

**Date:** 2026-12-13
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** 70ddcdf (plan commit); commits 7b2fa66, 3b65eba, 1acf026.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No Future/TODO/pass scaffolding or dead aliases in the diff; four helpers have a single production caller (see Findings) |
| 2. Consistency / DRY | observations | 2 | `branch_slice_at` duplicates the corrupters' copy verbatim; tracked-property listing written twice |
| 3. Test names | clean | 0 | Spot-read 6 tests against name, docstring and body (state-at-end cell, relations in order, one `r` per row with seq, own untracked columns, marked drip, post-slice history); each pins what its name says. The 3-run determinism tests also assert content, not only equality |
| 4. Test value | clean | 0 | Weak-assertion grep hits are `is not None` type narrowings on a following assertion and list comparisons (not transitive-None); 4 mutants re-run, all killed (below) |
| 5. Coverage | clean (after fix fb3fa95) | 0 | Orchestrator's run (`gate uv run pytest --cov=src/fabulexa_forge`, shuffled, 2bfb1e6): 9770 passed / 14 skipped, 48.2 min, TOTAL 99%; every sprint-changed src line covered except two contract error paths (below), now covered: `test_untracked_property_raises` and `test_unrecognized_declared_type_raises` (35 passed; `tape_end.py` 100%, `properties.py:415` no longer missing; tape_end mutant killed, restore proved with `cmp`) |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests or src by the diff |
| 7. Spec <-> codebase | observations | 2 | Signatures checked against spec (build_row_state_events_sql `reconcile` kw, build_tape_end_disagreement_sql, build_translation_relations, least_key_relation_sql); evidence.md "Sprint end" section is empty headings only |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after the mutant edits |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` once: exit 0 (ruff, ruff format, mypy strict, understand bundles all Passed) |
| 10. Demos | observations | 1 | The 3 sprint demos exit 0 twice with byte-identical output; the three earlier-sprint demos this sprint edited still exit 1 |

Protected paths: `git diff 70ddcdf..HEAD --stat` over tests/integration/test_clean_identity.py, tests/_support/spanning.py, tests/derivations/golden/fold_sql/ and tests/derivations/golden/fold_identity/ is empty (unchanged). tests/derivations/test_fold_identity.py and test_fold_sql_golden.py gain only a `reconcile=None` argument.

Config boundary: new code adds no author-config defaults. `reconcile` / `reconcile_at` are internal helper parameters, `slice_at` is sourced from the sidecar (`branch_slice_at`), and tracked-property names come from the sidecar's `history_tracked`. Nothing to flag.

## Findings

### Gate 1: Dead code

- **finding 1 (observation)**: single-caller helpers added this sprint: `_reconciled_tracked_exprs` (src/fabulexa_forge/derivations/row_state_events.py:494, caller at :742), `_reconcile_rows_sql` (row_state_events.py:516, caller at :767), `_tracked_property_columns` (src/fabulexa_forge/derivations/tape_end.py:37, caller at :193), `records_cell_history_value_sql` (src/fabulexa_forge/derivations/properties.py:372, caller versioned_intervals.py:285). CLAUDE.md Over-Engineering "premature helpers". All have production callers (no dead chain); the docstring-heavy ones are readable, so left as observation.

### Gate 2: Consistency / DRY

- **finding 1 (observation)**: `branch_slice_at` at src/fabulexa_forge/derivations/guard.py:39 has a body identical to the pre-existing `branch_slice_at` at src/fabulexa_forge/corrupters/operations/_units.py:787 (`next(b.slice_at for b in sidecar.branches() if b.fork_path == fork_path)`), same name, same signature. Spec-time miss (gate 7c): the spec prescribed a new helper without finding the sibling.
- **finding 2 (observation)**: the "history-tracked `prop__` columns of a kind" derivation (`col.name.startswith(PROP_PREFIX) and col.history_tracked is True`, name stripped of the prefix) is written inline at row_state_events.py:543 (in `_reconcile_rows_sql`) and again as a dict at tape_end.py:55-58 (`_tracked_property_columns`); the first could take the second's result.

### Gate 7: Spec <-> codebase

- **finding 1 (observation)**: docs/sprints/defects-visible-5/evidence.md lines 160-178 ("Sprint end": peaks table, kit self-tests, Claim 2 on published worlds, published compare, vault findings resolved) are headings with no content. The spec's Sprint end phase is not yet recorded; fill before merge. Phase 3's phase-end compare is deliberately not run (owner ruling).
- **finding 2 (observation, known, performance)**: a clean one-shot type-2 SCD dimension now reads `records__<kind>` 12 times instead of 1 (evidence.md line 152 records `dim_patient` at 4 sites in one binding). Measured only at the sprint end, which is not yet recorded.

### Gate 10: Demos

- **finding 1 (observation)**: the sprint edited three earlier-sprint demos (adding `reconcile=None`) that still exit 1, independent of this sprint: docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py and docs/sprints/fold-bed-world-recipes/demos/phase_2_fold_row_grain.py fail with `TypeError: build_row_state_events_sql() missing 1 required keyword-only argument: 'record_identity'`; docs/sprints/playback-selection-surface/demos/phase_2_fold_keywords.py fails with `fold_row_column_names() got an unexpected keyword argument 'with_join_index'`. Confirmed pre-existing (failures name arguments this sprint did not touch).

## Verification detail

- Citation check: `python3 .../scratchpad/cite_check.py docs/sprints/defects-visible-5/evidence.md .` -> `citations=76 unique=72 misses=0`. Spot-read 6 rows at the cited line (tape_end_snapshots:88, translated_order:134, streaming reconciliation:193, closing_versions:216, window_key_fallback:461, derivations reconciliation:521): def and claim match.
- Mutants re-run (copy saved, restored, `cmp` clean each time):
  1. tape_end.py `sim_time <= slice_at` -> `<` : KILLED (`test_history_row_at_slice_at_is_read`).
  2. tape_end.py uncastable clause dropped : KILLED (`test_uncastable_history_value_disagrees`).
  3. streaming/engine.py `_stream_reconciliation` `live_rows_only=True` -> False : KILLED (`test_deactivated_row_streams_no_r`).
  4. tape_end.py aggregate `min` -> `max` : KILLED (`test_compares_typed_not_text`, `test_tie_winner_equals_state_at`).
- Demos: phase_1/2/3 each run twice under `timeout 300 uv run python`, exit 0, outputs identical (`cmp`), logs in the scratchpad.
- Equivalent mutant (`_compile_horizon`) and function-local `tape_end` import in `row_state_events.py:538` (breaks an import cycle, commented): accepted, not findings.

### Gate 5: Coverage (orchestrator)

- **finding 5.1**: `src/fabulexa_forge/derivations/tape_end.py:61` — the `ExportError` raised when a name in `tracked_properties` is not a history-tracked property of the kind (the contract's Raises clause) is never executed by a test; blocker. **FIXED in fb3fa95**
- **finding 5.2**: `src/fabulexa_forge/derivations/properties.py:415` — the `ExportError` for an unrecognized declared SQL type in the sprint's new helper (reached through `build_tape_end_disagreement_sql`'s Raises clause: "its declared type is not a recognized SQL type") is never executed by a test; blocker. **FIXED in fb3fa95**

## Recommendation

**APPROVED-WITH-NOTES** (Gate 5 fixed in fb3fa95, findings 5.1 and 5.2 closed; fix loop cycle 1). 0 blockers; 6 observations (1+2+2+1).
