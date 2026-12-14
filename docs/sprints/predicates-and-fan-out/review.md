# Sprint Review: predicates-and-fan-out

**Date:** 2026-12-14
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff:** `git diff ade16a9..HEAD` (88 files, commits 3c23bfd, 74ef222, 0e64d73, 208831f, f899922)

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | No TODO/Future/pass scaffolding; every sprint-added public symbol has a production caller; one single-use 2-element constant |
| 2. Consistency / DRY | observations | 3 | Redundant `col_types` + table args; load-time check re-run at render; mirrored source/stream membership-key gate (error classes differ by design) |
| 3. Test names | clean | 0 | Spot-checked determinism, selects-nothing, owner-tracked, fanout and digest tests: bodies match names |
| 4. Test value | observations | 1 | Suites parametrized; three near-identical absent-column refusal tests in `tests/reader/test_relations_predicate_types.py`; no weak assertions in new tests |
| 5. Coverage | observations | 1 | 7349 passed; no new src file; all changed src files 94-100%; sprint-added error/edge lines uncovered (listed) |
| 6. Type-ignore density | clean | 0 | One `# type: ignore[...]` added across tests, under the heuristic |
| 7. Spec <-> codebase | blockers | 4 | One bug: the fk destination population ignores a membership grain's owner `where` keys; new unlisted refusal; stale docs |
| 8. Workspace | clean | 0 | `git status --porcelain` empty before and after pre-commit |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0 (ruff, ruff format, mypy strict, bundles check) |
| 10. Demos | clean | 0 | All five demos exit 0 on both runs; outputs byte-identical (`cmp`) |

Config boundary: PASS. Every added `or`, conditional default and `None` branch in src is absence detection on an optional author field (`where`, `fk.where`) or an internal value. `col_types.get(col, "VARCHAR")` (the planning candidate) is replaced by `ColumnNotFoundError`. No swallowed validation errors.

## Findings

### Gate 7: Spec <-> codebase

- **[blocker, small]** `src/fabulexa_forge/exporters/dimensional/populations.py:247-259`: `fk_destination_population_sql`'s membership branch passes the whole `source.where` to `_population_predicate` and `build_membership_relation_sql`. The sprint made a membership grain's `where` admit owner creation-constant keys (`check_membership_where_keys`, `grains._owner_selected_sql`), but this branch treats an owner key as a membership-table column. Reproduced by calling `fk_destination_population_sql` on a `role: dim` membership-grain table over the role-split fixture. `{"elem__role_name": "driver"}` renders. `{"prop__city": "X"}` raises `ExportError: output table 'dim_binding' (where): column 'prop__city' not found on 'membership__engine__trip__binding'`. On a marked bundle the owner key would be treated as absent and dropped, so the population is wrongly empty. The grain itself exports fine; the failure is any fk closure or windowing path (`fk.py:170`, `fk.py:417`, `windowing.py:266`) into such a dim. Fix: split with `split_membership_where` and narrow the population by the owner spine (as `grains._membership_query`), plus a test. The sprint's tests never combine an owner key with an fk destination (populations.py is 100% covered, but only through element keys).
- **[observation, small]** `src/fabulexa_forge/config/models.py:970`: a records grain carrying `property` is now refused ("does not take 'property'"). This is in the spec's contract docstring but not in Breaking Changes or "Visible to authors", and the line is uncovered (no test). Add a test and list it.
- **[observation, small]** `docs/CAPABILITIES.md:180,195,405` still describe `source.filter` / `source.value` and the `predicate-value-outside-domain` notice as live; `tests/recipes/_recipe_fixture.py:34` and `tests/derivations/test_versioned_intervals.py:474` still say `source.filter`; `.test_durations` still carries `dim-type1-filter-split` ids (xdist balance only). Architecture docs fold after sprint 3 per the spec; CAPABILITIES.md is not named there.
- **[observation, small]** Spec Phase 2 file table lists `tests/playback/_stream_config.py` as modified; it is untouched (nothing needed it). Spec-time over-listing only. 7c: no new helper duplicates an existing one (`render_predicate_condition` stays the sole authority; the Phase 5 `predicate_conditions` replaces `records_filter_conditions` and the inline membership loop).

### Gate 1: Dead code

- **[observation, small]** `src/fabulexa_forge/config/models.py:329`: `_HISTORY_GRAINS = frozenset({"history_point", "history_interval"})` has one reference (line 974). Inline it as a tuple.
- Also `assert source.property is not None` at `validation.py:~786` mirrors an existing pattern (grains/populations); not flagged.

### Gate 2: Consistency / DRY

- **[observation, small]** `src/fabulexa_forge/exporters/streaming/selection.py` `_resolve_stream_where` takes both `records_table` and `col_types` (derived from it in the caller); source's `_resolve_where_selection` likewise derives `col_types` from the table it also passes on. Pass one.
- **[observation, small]** `src/fabulexa_forge/exporters/dimensional/grains.py` `_owner_selected_sql` calls `resolve_where_entry`, which re-runs `check_predicate_value` on values `check_source_where_values` already checked at load (internal re-validation).
- **[observation, small]** `_gate_membership_where_key` (`source/plan.py:1675`) and the inline check in `streaming/selection.py` are the same column-presence test with mode-specific error classes (by design, per the module docstring). One-use helpers `_outside_values_message` and `_cast_element` (`selection_spine.py`) are each called once; acceptable as documented seams, noted per CLAUDE.md "premature helpers".

### Gate 4: Test value

- **[observation, small]** `tests/reader/test_relations_predicate_types.py:104-136`: three tests (records, row-ordinal, membership) assert the same `ColumnNotFoundError` against `{missing: "x"}`; parametrize over the three builders.

### Gate 5: Coverage (full gate: 7349 passed, 6 warnings, 5m24s; total 94%)

No src file was added. Changed src files: `_sql.py` 99%, `config/models.py` 99%, `errors.py` 100%, `derivations/reference_resolution.py` 99%, `row_state_events.py` 100%, `versioned_intervals.py` 100%, `dimensional/engine.py` 99%, `fk.py` 98%, `grains.py` 100%, `populations.py` 100%, `scd.py` 100%, `validation.py` 96%, `windowing.py` 94%, `selection_spine.py` 97%, `source/events.py` 100%, `source/plan.py` 99%, `source/renders.py` 100%, `streaming/engine.py` 100%, `streaming/selection.py` 100%, `reader/relations.py` 100%.

- **[observation, small]** Sprint-added uncovered lines: `selection_spine.py:593,663,674,705,722` (the "no declaration" `return None` arms of `declared_domain` and helpers), `validation.py:823` (fk where on a non-membership fk), `validation.py:902` (owner key absent on a marked bundle, skipped), `validation.py:1703-1704` (`_predicate_absences` when the owner records table is missing), `models.py:970` (above). Each is an edge/error arm with no test.

## Files read

CLAUDE.md; `.claude/skills/review-sprint/SKILL.md`; `docs/sprints/predicates-and-fan-out/spec.md`; sprint notes for all five commits; full diffs of every changed src file (`_sql.py`, `config/models.py`, `errors.py`, `selection_spine.py` in full, `source/{plan,renders,events}.py`, `streaming/{selection,engine}.py`, `dimensional/{validation,grains,fk,populations,scd,windowing,engine}.py`, `reader/relations.py`, `derivations/{reference_resolution,row_state_events,versioned_intervals}.py`); `populations.py:205-290`; `source/events.py:142-195`; `tests/_support/role_split.py:120-235`; `tests/exporters/dimensional/test_membership_fanout.py`, `test_membership_grain_where.py` (head), `test_where_per_grain.py:100-220`; `tests/reader/test_relations_predicate_types.py:50-137`; selected bodies in `tests/exporters/test_predicate_checks.py` and `tests/exporters/source/test_membership_where.py`; test function lists of every added test file; coverage, pre-commit and demo outputs under the scratchpad.

## Claim -> deciding test (spot-checked)

- Claim 26 (8 -> 6, 10 -> 6, first-join order): `tests/exporters/dimensional/test_membership_fanout.py` `test_one_row_per_owner_member`, `test_distinct_members_in_first_join_order`.
- Claim 31 / 32: `tests/exporters/dimensional/test_where_per_grain.py` `test_history_interval_where_value_keeps_full_spans`, `test_history_point_where_value_bytes_match_pre_rename`.
- Claim 12: `tests/exporters/test_role_split.py` (three modes).
- Claims 2-9, 36: `tests/test_sql.py`, `tests/config/test_predicate_value.py`, `tests/exporters/test_predicate_checks.py`, `tests/exporters/test_predicate_modes.py`, `tests/exporters/source/test_events_gate_forms.py`.

## Recommendation

**REVISIONS NEEDED** — one blocker (membership-grain owner `where` keys break the fk destination population). Observations above are for the user's per-item decision.
