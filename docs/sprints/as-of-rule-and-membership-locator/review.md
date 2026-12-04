# Sprint Review: as-of-rule-and-membership-locator

**Date:** 2026-12-04
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)

Diff base 9ea4326 (merge-base with base-format-15), head b0309aa. Known context honoured: Decision 1 (C1-C20 do not flag ties, NULL-after-creation, exact duplicates, zero-width intervals; the tests say so) and later-port `membership__` compositions are not findings.

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 1 | `assert kind is not None` after the `category` test in `resolve_column_enum_options` |
| 2. Consistency / DRY | clean | 0 | carry extracted once; no duplicate helper; `_build_prop_asof_join` gone |
| 3. Test names | observations | 1 | `test_asof_values_match_correlated_semantics` names a mechanism that no longer exists |
| 4. Test value | clean | 0 | no weak-assertion shapes added; no multiplication |
| 5. Coverage | observations | 1 | the "other fixed table -> none" branch of `_structural_family` is unexecuted |
| 6. Type-ignore density | clean | 0 | 0 added |
| 7. Spec <-> codebase | observations | 2 | `test_manifest.py` listed but untouched; success-criterion wording on "unedited after phase 1" |
| 8. Workspace | clean | 0 | `git status --porcelain` empty |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, all hooks passed |
| 10. Demos | clean | 0 | 4 demos, 2 runs each, exit 0, byte-identical output |

No blockers.

## Evidence

**Files of the diff read:** src: derivations/{properties,row_state_events,versioned_intervals,membership_events,membership_state_at,truncated_tape}.py, reader/{relations,documentation,records_columns,__init__}.py, exporters/companion/dictionary.py, exporters/dimensional/{scd,grains,populations}.py. tests: _support/conformant.py, derivations/{test_as_of_rule,test_membership_events,test_truncated_tape,test_versioned_intervals}.py (read in full or by claim region), derivations/test_membership_state_at.py (symbol map, claim regions), derivations/_fixtures.py (stat, usage via tests), reader/{test_documentation,test_relations}.py, exporters/companion/test_readme.py, exporters/dimensional/{test_scd2_renderings,test_scd2_source_filter,test_scd}.py (diffs), port_ledger.yaml (diff). demos: phase_1..4 (executed, output compared). state.yaml, spec.md, git notes of all four commits.

**Mechanical checks:** no `discriminator_filter` / `records_kind_from_table` in src or tests; no composed `membership__` name in derivations or reader/relations.py (one docstring mention at truncated_tape.py:561, prose only); no bare base-format version literal added in src, tests or demos; no TODO/Future in src; no inert-rename assignments added; `git diff 6371e8c HEAD` on test_scd.py, test_scd2_source_filter.py, test_scd2_renderings.py, test_grains.py is empty (phase 2 left them untouched); `derivations:` key absent from tests/port_ledger.yaml. Config boundary: no author-config value defaulted; `records_filter` is passed explicitly with no default.

**Test run (gate script):** `tests/derivations tests/exporters tests/reader tests/playback` with coverage: 3189 passed, 489 xfailed (ledger), 0 failed; total 96%.

## Findings

### Gate 1: Dead code
- **finding 1** (observation): `src/fabulexa_forge/exporters/companion/dictionary.py:453` `assert kind is not None, "records table must declare record_kind"` guards a state the sidecar reader already guarantees for a records-category entry (impossible-error-handling row of the Over-Engineering table).

### Gate 3: Test names
- **finding 1** (observation): `tests/derivations/test_versioned_intervals.py:436` `test_asof_values_match_correlated_semantics` and its docstring ("ASOF lookback is inclusive...") name the correlated/ASOF mechanisms this sprint deleted; the body (inclusive boundary, NULL before first row) is correct. Stale name only.

### Gate 5: Coverage
- **finding 1** (observation): `src/fabulexa_forge/exporters/companion/dictionary.py:229` (`return None`: a fixed table other than `history`) is never executed. Spec Decision 7 table row "any other `fixed` -> none" has no test. All other changed src files 97-100%; new/changed files all above 85%.

### Gate 7: Spec <-> codebase
- **finding 1** (observation): spec Phase 4 file table lists `tests/exporters/companion/test_manifest.py` as Modify; it is untouched. Claim 15 is covered by `test_readme.py` and unedited existing manifest tests, so no claim is lost.
- **finding 2** (observation, spec wording): Success Criteria says the four dimensional test files are "unedited after phase 1", but Phase 1 edits three of them by design. The intended reading (unedited by phase 2 onward) holds; fix the spec wording.
- Implementation notes: `build_history_asof_join`, `build_tracked_carry_sql`, `build_versioned_intervals_sql`, `build_records_relation_sql`, `build_membership_relation_sql`, `Documentation.table_entry` and the membership builders match the spec signatures and Raises. The carry's docstring is more precise than the spec's on tie ordering (value descending, NULLs first, last wins); worth taking back into the spec. Dictionary lookups now raise `TableNotFoundError` for a provenance source table the sidecar does not declare (spec-prescribed by `table_entry`'s contract; no test pins it).

#### Claim map (spec claim -> deciding test)

| Claim | Deciding test |
|---|---|
| 1 | tests/derivations/test_as_of_rule.py:227 |
| 2 | test_as_of_rule.py:233 |
| 3 | test_as_of_rule.py:241 |
| 4 | test_as_of_rule.py:249 (parametrized r1/r2 x t1/m/t2) |
| 5 | test_as_of_rule.py:258 |
| 6 | test_as_of_rule.py:273 |
| 7 | test_as_of_rule.py:279 (plus the `tied` fixture params at :221) |
| 8 | test_as_of_rule.py:289 |
| 9 | tests/derivations/test_versioned_intervals.py:555 (history), :584 (records) |
| 10 | test_versioned_intervals.py:489 (`TestRecordsFilter`: :492, :504, :510); rename in tests/reader/test_relations.py (records_filter cases) |
| 11 | git diff 6371e8c..HEAD empty for test_scd.py, test_scd2_source_filter.py, test_scd2_renderings.py, test_grains.py; full-suite run green (3189 passed) |
| 12 | tests/derivations/test_membership_events.py:143-175, :244; test_membership_state_at.py:114-126; test_truncated_tape.py:347; tests/reader/test_relations.py `test_membership_relation_returns_the_located_tables_rows` (both tables) |
| 13 | test_membership_events.py:182 (resolver), :272 (events); test_membership_state_at.py:225; test_truncated_tape.py:382; tests/reader/test_relations.py `test_membership_relation_missing_table_raises` |
| 14 | tests/reader/test_documentation.py `test_table_entry_records_table_is_the_declared_entry`, `_membership_table_`, `_history_table_`, `_undeclared_table_raises_table_not_found` (diff hunk after `test_table_description_unknown_table_raises_table_not_found`) |
| 15 | tests/exporters/companion/test_readme.py `test_membership_record_id_rewrite_applies_to_engine_owned_junction_column`; existing `test_structural_identity_strings_rewritten_for_export` unedited; byte-identity: orchestrator's four-digest comparison (accepted); demo phase_4 reruns identical here. Gap: the "other fixed -> none" branch (dictionary.py:229) |
| 16 | test_membership_events.py:125 |
| 17 | test_membership_events.py:203, :209, :216 |
| 18 | test_membership_events.py:154, :143 (resolution); :221 (kind then id); test_membership_state_at.py:150, :143, :184 |
| 19 | test_membership_state_at.py:114, :126 |
| 20 | test_truncated_tape.py:304, :320, :332 (plus :312, :339) |
| 21 | test_membership_events.py:299/:319/:340 (two-run `_assert_variant` at :102); test_membership_state_at.py:249/:265/:277; test_truncated_tape.py:395/:416/:437 |
| 22 | test_truncated_tape.py:475 |
| 23 | test_truncated_tape.py:497 |
| 24 | test_truncated_tape.py:514 |

All 24 claims have a deciding test. The only gap is a spec decision-table branch under claim 15 (no test for the "other fixed -> none" family), recorded in Gate 5.

## Recommendation

**APPROVED-WITH-NOTES** — no blockers; 5 observations recorded (mergeable; fix-vs-accept is the user's call).
