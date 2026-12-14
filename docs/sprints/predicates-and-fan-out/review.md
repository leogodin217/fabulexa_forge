# Sprint Review: predicates-and-fan-out (re-review after fix cycle b45f21e)

**Date:** 2026-12-14
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git diff ade16a9..HEAD` (94 files); fix cycle = commit b45f21e

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | clean | 0 | No TODO/Future scaffolding; `_HISTORY_GRAINS` inlined; sprint-added public symbols all have production callers (`owner_selected_sql`: grains + populations) |
| 2. Consistency / DRY | clean | 0 | Owner-key narrowing is now one helper with two callers; the load-time re-check observation is overruled (see Dispute) |
| 3. Test names | clean | 0 | New/changed tests in b45f21e read against their bodies: honest |
| 4. Test value | clean | 0 | New destination tests decide clean and marked bundles; relation-builder tests parametrized; no weak assertions |
| 5. Coverage | observations | 1 | 7374 passed, total 94%; every changed src file 94-100%; one sprint-added guard line uncovered |
| 6. Type-ignore density | clean | 0 | One `type: ignore[` added across tests |
| 7. Spec <-> codebase | observations | 1 | Previous blocker closed; one spec-listing observation still open |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (all hooks Passed) |
| 10. Demos | clean | 0 | Five demos exit 0 on both runs; outputs byte-identical (`cmp`) |

Config boundary: PASS. `owner_selected_sql` and `_population_predicate` add no default: an absent key raises on an unmarked bundle and matches no row on a marked one (existing, sourced behaviour). No `or`/`.get` default on an author value in the fix cycle.

## Previous findings

- **Gate 7 blocker, populations.py membership branch ignores owner `where` keys: CLOSED.** `fk_destination_population_sql` now splits with `split_membership_where`, checks each side against its own table (`_population_predicate`), renders the membership side through `build_membership_relation_sql`, and narrows by owner key through `owner_selected_sql` (populations.py:190-227, 295-320), the same helper `grains._membership_query` calls (grains.py:603-606). `get_incoming_calls`: `owner_selected_sql` <- `_membership_query`, `fk_destination_population_sql`; `fk_destination_population_sql` <- `fk._narrow_to_population`, `fk._excluded_at_emit_end`, `windowing._fk_population_variance` (all take the fixed path). `tests/exporters/dimensional/test_membership_destination_owner_where.py` exports a real fixture end to end (CSV): clean bundle owner+element key (t1 only; k2, k3 NULL), owner key alone (t1, t3), marked bundle with present owner key (same as clean), marked bundle with absent owner key (dim empty, every fk NULL). Against the old code the first two raise `ExportError` (owner key looked up on the membership table) and the third gives an all-NULL fk, so :182/:226 decide the behaviour; the fourth pins the marked absent-key arm.
- **Gate 7 obs, records grain + `property` refusal uncovered / unlisted: PARTLY CLOSED.** Covered by `tests/config/test_models.py:1145`. Still absent from the spec's Breaking Changes / Visible to authors (observation below).
- **Gate 7 obs, stale `source.filter` wording, CAPABILITIES.md, `.test_durations`: DECIDED ELSEWHERE** (CAPABILITIES.md folds later; 10 stale `.test_durations` keys predate the sprint or belong to replaced tests). The two test-file wordings are fixed (`_recipe_fixture.py:34`, `test_versioned_intervals.py:474`).
- **Gate 7 obs, spec file-table lists `tests/playback/_stream_config.py` unmodified: DECIDED ELSEWHERE** (will not fix; sprint dir deleted at acceptance).
- **Gate 1 obs, `_HISTORY_GRAINS`: CLOSED** (inlined, models.py:970).
- **Gate 2 obs, `col_types` + table in streaming `_resolve_stream_where`: CLOSED** (parameter dropped; source's `_resolve_where_selection` unchanged, mypy-clean and not flagged again).
- **Gate 2 obs, load-time check re-run at render: DISPUTED-OVERRULED** (below).
- **Gate 2 obs, mirrored source/stream key gate and single-use helpers `_outside_values_message`, `_cast_element`: CLOSED** (both helpers inlined in `selection_spine.py`; the mirrored gate is by design per the module docstring).
- **Gate 4 obs, three absent-column refusal tests: CLOSED** (`test_relation_builders_refuse_absent_column`, 3 ids, asserts column and table in the message).
- **Gate 5 obs, uncovered sprint-added lines: CLOSED** (`selection_spine.py` 100%; `validation.py` 823/902/1703-1704 covered; `models.py` records+property covered). Residual below.

## Dispute: grains/populations re-check of owner `where` values

Premise verified. `_compile_tables` iterates `_selected_table_decls(config, tables)` and runs `resolve_table` only for selected tables; `resolve_table`'s fk branch runs `check_fk_target_is_dim` and `check_fk_where_values` (the edge's own `fk.where`), never the destination's `source.where` rules (`check_membership_where_keys`, `check_source_where_values`). `_guard_fk_columns` and the fk population still compile the destination's `where`. `tables=S` is a live path (`playback/shaped.py:363,374,422,769`; `incremental/driver.py:260`) and `test_selection.py:569 test_dim_side_leg_guard_runs_when_fact_selected_dim_is_not` pins a fact compiling its fk without the dim selected. The destination's `where` is checked nowhere else on that path.

Verdict: the re-check is the right place; extending the load-time check to unselected destinations would contradict the selection's projection invariance (an unselected table's refusals do not refuse the selection: `test_unselected_upsert_duplicate_key_does_not_refuse_sibling`). The re-check (`resolve_where_entry` -> `check_predicate_value`) is the value check at the point the destination's `where` is actually used. Previous observation withdrawn. Note only: the re-check covers value checks (castability, domain, selects-nothing), not the key-class gates (`is_where_key`, creation-constant), which an unselected destination skips; the same holds for the records-grain destination's slice_only check, so this is the existing selection posture and not a sprint defect.

## Findings

### Gate 5: Coverage (7374 passed, 6 warnings, 5m08s; total 94%)

No src file was added. Changed src files: `_sql.py` 99%, `config/models.py` 99%, `errors.py` 100%, `reference_resolution.py` 99%, `row_state_events.py` 100%, `versioned_intervals.py` 100%, `dimensional/engine.py` 99%, `fk.py` 99%, `grains.py` 100%, `populations.py` 100%, `scd.py` 100%, `validation.py` 97%, `windowing.py` 94%, `selection_spine.py` 100%, `source/events.py` 100%, `source/plan.py` 99%, `source/renders.py` 100%, `streaming/engine.py` 100%, `streaming/selection.py` 100%, `reader/relations.py` 100%. Other uncovered lines in these files predate the sprint (blame).

- **[observation, small]** `src/fabulexa_forge/config/models.py:948`: `return data` for a non-dict input in `retired_fields_named` (sprint-added, Phase 1) is not exercised.

### Gate 7: Spec <-> codebase

- **[observation, small]** `src/fabulexa_forge/config/models.py:966-970`: a records grain carrying `property` is refused ("does not take 'property'"), tested now, but not listed in the spec's Breaking Changes or "Visible to authors". Spec-only; the sprint dir is deleted at acceptance, so add the line to the folded docs if the user wants it recorded.

## Gate notes (clean gates)

- Gate 1: scaffolding scan finds no `# Future:` / `# TODO`; `pass` hits are pre-existing `except` arms. No inert renames added.
- Gate 3/4 (b45f21e tests): `test_two_repeating_edges_yield_the_distinct_product` asserts the 9 vs 4 arithmetic and exact ordered rows; `test_not_in_covering_closed_domain_selects_nothing_in_every_mode` asserts the exception and the config-path prefix per mode; `test_history_where_value_uncastable_to_property_type_refused` is parametrized (2 x 2) with the type in the message; `test_render_predicate_condition_is_the_only_predicate_renderer` scans the AST, with the authority required to carry all three markers (not vacuous); `test_source_membership_events_sources_split_by_role` checks disjointness and union; `test_column_without_its_declaration_has_no_domain` is 5 ids asserting `None`.
- Gate 6: one `# type: ignore[` added.
- Gate 7c: `owner_selected_sql` moved to `populations.py` (shared by two callers) instead of duplicating; no helper duplicates an existing one.

## Files read

CLAUDE.md; `.claude/skills/review-sprint/SKILL.md`; previous `review.md`; `git show b45f21e` (message, stat, src and test diffs); `src/fabulexa_forge/exporters/dimensional/grains.py` (full), `populations.py` (full); `engine.py` 255-345, 575-700; `validation.py` 740-930, 1927-2146; `selection_spine.py` 170-280; `incremental/driver.py` 330-380 (selection call sites by symbol); `config/models.py` 940-952; `tests/exporters/dimensional/test_membership_destination_owner_where.py` (full); `test_selection.py` 560-605; diffs of `test_predicate_value_paths.py`, `test_membership_fanout.py`, `test_predicate_modes.py`, `test_role_split.py`, `test_models.py`, `test_predicate_checks.py`, `test_relations_predicate_types.py`, `test_sql.py`, `tests/_support/fanout_emit.py`; spec Breaking Changes (38-60). Coverage, pre-commit and demo outputs under `/tmp/claude-1000/s/006745879087/scratchpad/rereview/`.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; two small observations (uncovered `models.py:948` guard line; records+`property` refusal not listed in the spec). Fix-vs-accept is the user's call.
