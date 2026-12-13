# Sprint Review: defects-visible-4

**Date:** 2026-12-13
**Reviewer:** Claude (fresh eyes, tier-2 context loaded)
**Diff base:** `git merge-base HEAD defects-visible-4-work` = 3c01334 (plan commit); commits 45224ad (P1), 58bf20f (P2), f61c5eb (P3), plus the uncommitted `evidence.md` edit (§ Sprint end).

## Summary

| Gate | Severity | Findings | Notes |
|---|---|---|---|
| 1. Dead code | observations | 2 | one single-use alias constant, one single-use constant; every sprint-added public symbol has a production caller |
| 2. Consistency / DRY | clean | 0 | `_trailing_order_keys`, `build_tie_counts_sql`, `is_history_relation_column` are shared extractions, not duplicates |
| 3. Test names | clean | 0 | every changed/new test name matches its body; renamed flips say why |
| 4. Test value | observations | 2 | one published-surface pin is equivalent by design; one claim part has no mutant row |
| 5. Coverage | clean | 0 | orchestrator's instrumented run on f61c5eb: exit 0, 9631 passed / 14 skipped, TOTAL 99%; every changed src file 98-100% |
| 6. Type-ignore density | clean | 0 | 0 `type: ignore` added in tests |
| 7. Spec <-> codebase | observations | 3 | 10 stale evidence citations (7.1, RESOLVED, re-verified); spec text for tied drips stale; spec file list missed 7 files; evidence § Sprint end incomplete |
| 8. Workspace | clean | 0 | only the expected `M docs/sprints/defects-visible-4/evidence.md` |
| 9. Pre-commit | clean | 0 | `pre-commit run --all-files` exit 0, every hook Passed (incl. mypy strict, ruff, ruff format) |
| 10. Demos | clean | 0 | 3 demos x 2 runs, exit 0 each, output byte-identical between runs (`cmp`) |

Config boundary (primary focus): PASS. The sprint adds no config key, model field, default, `or`-fallback or `dict.get` on an author value; `tie_ordinal`, the tie order, the `_instants` count and the order tails are mode-definitional internals, and every column name and list is read from the sidecar (`is_history_relation_column` names the reader's own projection rule, not a spec list).

## Files read

Opened in full or by the sprint's diff hunks (every file of the diff was read through one of the two; "ran" means executed, its source head and output read).

- src (diff hunks read in full): `src/fabulexa_forge/_sql.py`, `derivations/properties.py`, `derivations/row_state_events.py`, `derivations/versioned_intervals.py`, `exporters/base/renders.py`, `exporters/dimensional/grains.py`, `exporters/dimensional/scd.py`, `exporters/source/events.py`, `exporters/source/renders.py`, `exporters/streaming/engine.py`, `playback/events.py`, `reader/relations.py`; plus `playback/events.py` `_record_atom_read` body, `derivations/membership_events.py` and `derivations/state_at.py` column constants (tier 2).
- tests opened in full: `tests/derivations/test_tie_expansion.py`, `tests/exporters/source/test_same_instant_ties.py`, `tests/exporters/streaming/test_same_instant_ties.py` (lines 60-288; the module header above line 60 not opened), `tests/playback/test_same_instant_ties.py`, `tests/exporters/dimensional/test_same_instant_ties.py`, `tests/_support/copy_order.py`, `tests/_support/test_copy_order.py`, `tests/_support/fold_order.py`.
- tests read as diffs: `tests/derivations/test_fold_identity.py`, `test_fold_keywords.py`, `test_fold_row_grain.py`, `test_row_state_events.py`, `test_versioned_intervals.py`, `tests/exporters/base/test_duplicate_rows.py`, `tests/exporters/base/test_renders.py`, `tests/exporters/source/test_corrupted_bundle.py`, `test_events_render.py`, `test_renders.py`, `tests/exporters/streaming/test_bounded_engine.py`, `tests/exporters/dimensional/test_grain_order.py`, `test_scd.py`, `test_unresolved_references.py`, `test_window_key_fallback.py`, `tests/corrupters/operations/test_mispoint_reference.py`, `tests/_support/corrupt_runs.py`, `tests/_support/dimensional_export.py`.
- goldens: the 15 `row_state_events__*.sql` files appear in the stat (7 recipe, 8 spanning), no `state_at__*` or `membership_events__*` file; one (`spanning/row_state_events__order.sql`) opened as a diff.
- demos: `docs/sprints/defects-visible-4/demos/phase_{1,2,3}_*.py` headers read and all three run twice, output read.
- docs: `spec.md` (whole), `evidence.md` (whole), `state.yaml` head, the three phase commits' sprint notes.

## Claim -> deciding test (as opened in the test file) -> evidence check

Every evidence citation was resolved against the working tree by script (`path:line` -> the line text). All land on the test's `def` except the ten P1 rows listed in Finding 7.1.

| Spec claim | Deciding test as opened (def line) | Evidence row | Mutant checked |
|---|---|---|---|
| SC1 / Claim 12 fold: two `u`, last = snapshot | `tests/derivations/test_tie_expansion.py:259` `test_collide_gives_two_updates_in_tie_order` | P1 row 25 cites `:265` (STALE) | RE-RUN here: `build_tie_counts_sql` `max("_rows")` -> `CAST(1 AS BIGINT)`: failed `('u', 1, 'delivered') != ('u', 1, 'dispatched')`, right contains one more item; restored, `cmp` 0 |
| Carry min(j, n), NULL rank winner | `test_tie_expansion.py:240` `test_carry_reads_tie_order_row_min_j_n` | rows 22-24 cite `:246` (STALE) | read against code: each of the three mutants changes a window sort key / rank the assertion dict pins; consistent |
| Claim 12 change scope only (Decision 19) | `test_tie_expansion.py:291` `test_tie_outside_the_change_scope_adds_no_event` | row 26 `:297` (STALE) | read against code: k over projection union scope makes the `state+run` param gain the creation-instant `u` |
| Creation instant c then u | `test_tie_expansion.py:349` `test_tie_at_creation_is_c_then_u` | rows 27-28 `:355` (STALE) | read: `WHERE sim_time > created` drops the `u` (all 3 params) |
| Claim 13 fold | `test_tie_expansion.py:371` `test_exact_duplicate_tick_gives_two_equal_updates`; `:396` `test_duplicate_inside_a_collide_plays_each_copy` | rows 29-30 `:377`, `:402` (STALE) | dense_rank equivalent on the first (k is `count(*)`; both events read `dispatched`), killed by the second (ranks 1,1,2 -> sub-event 2 reads `delivered`): evidence reasoning verified |
| Claim 14 fold | `test_tie_expansion.py:421` `test_copies_play_their_sub_events_contiguously` | row 31 `:427` (STALE) | read: ORDER BY with tie before row_ordinal interleaves copies |
| Versions zero-length | `test_tie_expansion.py:466`, `:478` | rows 32-34 `:472`, `:484` (STALE) | read: `generate_series(1,1)` / NULL probe rank each break the pinned tuples |
| Claim 2 S4 | `test_tie_expansion.py:497` `test_conformant_rows_are_all_tie_ordinal_one` (clean, rejoin) | row 35 `:503` (STALE) | read: tie count over all properties' rows expands the genesis rows |
| Claim 2 S4, goldens (ruling) | `tests/derivations/test_fold_identity.py:244`, `:264` (def lines, verified) | row 36 | read |
| P1 flips | `tests/derivations/test_row_state_events.py:1704`, `:1720`, `:1734`, class `:1692`; `test_versioned_intervals.py:558`; `test_fold_sql_golden.py:124`, `:145`; `test_fold_row_grain.py:272`; `test_versioned_intervals.py:386` | rows 37-42 | all land on `def`; each flipped test's docstring cites the doc's rule |
| Claim 12 source (LAG, id key) | `tests/exporters/source/test_same_instant_ties.py:165` | row 56-57 | RE-RUN here: LAG ORDER BY without `tie_ordinal`, `[ties_reversed]` failed `{'state__fulfilment': ['delivered','dispatched']} != {... ['placed','dispatched']}`; `[as_built]` passed (the documented adversarial design); restored, `cmp` 0 |
| Claim 13 source | `test_same_instant_ties.py:180` | row 58 | read: predicate restored drops the `{}` row |
| Source drip = one-shot | `test_same_instant_ties.py:204` | row 59 | read |
| Claim 12 streaming | `tests/exporters/streaming/test_same_instant_ties.py:155`, `:169`, `:199`, `:231` (`test_projection_adds_no_event`), `:249`, `:270` | rows 60-63, 69 | `:231` has no evidence row (Finding 4.2) |
| Claim 12 / 14 tier 1, seek / bounded | `tests/playback/test_same_instant_ties.py:107`, `:127`, `:143`, `:153` | rows 64-66 | read |
| Copy-ranked columns | `tests/derivations/test_fold_keywords.py:419` | rows 67, 75 | lands on `def` |
| Copy order source / base | `tests/exporters/source/test_corrupted_bundle.py:515`, `tests/exporters/base/test_duplicate_rows.py:195`; non-vacuity `tests/_support/test_copy_order.py` (ran, 2 passed) | rows 81-82, 86 | read: ORDER BY keys alone leave `Alpah`/`Alpha` order to the physical order |
| created_after_reference | `tests/corrupters/operations/test_mispoint_reference.py:1391` (+ `:1406`) | row 83 | read |
| junction where-no-row | `tests/exporters/source/test_renders.py:366` | row 84 | read |
| SC1 / Claim 12 SCD-2, history_interval | `tests/exporters/dimensional/test_same_instant_ties.py:177`, `:192` | rows 97-101 | read; `[as_built]` equivalence for the merge-window mutant stated and consistent |
| Decision 5 duplicate merge | `test_same_instant_ties.py:213` | rows 102-103 | RE-RUN here: merge composed only with an any-kind reference: failed `At index 1 diff: ('dispatched', 30, 30) != ('dispatched', 30, None)`, left contains one more item; restored, `cmp` 0 |
| scd text / merge / clean | `tests/exporters/dimensional/test_scd.py:552`, `:1998`, `:2034` | rows 100, 104, 105 | land on `def` |
| build_one_version_sql | `test_same_instant_ties.py:240`; `test_corrupted_bundle.py:565` | row 106 | lands on `def` |
| Claim 24 S4 | `tests/exporters/dimensional/test_window_key_fallback.py:381`, `:415` | rows 107-108 | read |
| History-point order | `tests/exporters/dimensional/test_grain_order.py:370` | row 109 | read: `[za]` fails on a constant order, `[az]` passes by insertion order, as stated |
| History-grain notice count | `tests/exporters/dimensional/test_unresolved_references.py:387` | row 110 | read |
| SC Decision 12 peaks | none (out-of-repo kit) | § Sprint end table | trigger column read; see Finding 7.4 |
| SC Clean identity / Claim 3 | `tests/integration/test_clean_identity.py` (not in the diff: unedited, verified by the stat) | P1-P3 compare lines | not re-run (the gate) |

Mutants re-run: 3 (killed 3), each on a saved copy with `cmp` exit 0 after restore; `git status` shows only the evidence edit afterwards.

## Changed-test intent (flipped expectations)

Each flip cites its reason and matches the spec: `test_row_state_events.py` `TestSameInstantTies` (3) -> doc § Mechanism 2 tie order; `test_versioned_intervals.py::test_duplicate_history_row_adds_a_zero_length_version` -> doc § Mechanism 2, Versions; `test_fold_row_grain.py::test_ordinal_window_reads_only_repeated_rows` -> sprint decision 6; `test_fold_keywords.py:419` -> spec decision 4 (row_ordinal kept); `test_events_render.py::test_empty_update_takes_its_own_id_density_holds` -> doc Decision 13; `base/test_renders.py:289` -> sprint decision 8; `test_bounded_engine.py:596` -> spec decision 4; `test_scd.py:552`, `:1998` -> sprint decision 5. No expectation was loosened to pass: every flipped assertion is stricter or equal.

## Findings

### Gate 1: Dead code
- **1.1** `src/fabulexa_forge/exporters/streaming/engine.py:168` `_ORDER_TAIL_START = _STATE_AFTER_IMAGE_START` is an alias with one reference (line 1722); it couples the state-at prefix length to `MEMBERSHIP_EVENT_COLUMNS`' length by comment only. Inline `_STATE_AFTER_IMAGE_START` or assert the equality. Observation.
- **1.2** `src/fabulexa_forge/exporters/dimensional/scd.py:66` `_VERSION_ORDER` is a constant used once (the merge window); the final ORDER BY spells the same keys out. Observation (Over-Engineering, one-use abstraction).

### Gate 4: Test value
- **4.1** `tests/exporters/streaming/test_same_instant_ties.py:169` `test_no_line_or_schema_carries_an_ordinal` is equivalent at the published surface (evidence row 62 says so and names `:199` as the killer). It stays as a regression pin; no action. Observation.
- **4.2** `tests/exporters/streaming/test_same_instant_ties.py:231` `test_projection_adds_no_event` (SC1: "adding a tied property to a stream's projection alone adds no event", at the stream level) has no evidence row and no mutant; only the fold-level row 26 is mutant-backed. Observation.

### Gate 7: Spec <-> codebase
- **7.1 RESOLVED (was blocker; re-verified after the fixer's edit: `check_cites.py docs/sprints/defects-visible-4/evidence.md` gives checked=61 mismatches=0; the ten old numbers no longer occur in evidence.md; rows opened at `test_tie_expansion.py:259`, `:291`, `:421` land on `def test_collide_gives_two_updates_in_tie_order`, `def test_tie_outside_the_change_scope_adds_no_event`, `def test_copies_play_their_sub_events_contiguously`)** `docs/sprints/defects-visible-4/evidence.md` rows 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35: ten citations into `tests/derivations/test_tie_expansion.py` do not land on their test's `def`. Cited -> actual def: `:246` -> `:240`, `:265` -> `:259`, `:297` -> `:291`, `:355` -> `:349`, `:377` -> `:371`, `:402` -> `:396`, `:427` -> `:421`, `:472` -> `:466`, `:484` -> `:478`, `:503` -> `:497`. Cause: Phase 2 (58bf20f) removed six lines from that file (the `_COPY_O01` constant moved to `copy_record`) and no citation re-check followed, which the spec's sprint-end step 5 and the evidence header require. Fix: re-point the ten citations.
- **7.2** Observation (spec-time miss, "the audit caught what the spec didn't"): the spec's Files tables omit `tests/derivations/test_fold_identity.py`, `tests/exporters/base/test_renders.py`, `tests/exporters/source/test_events_render.py`, `tests/exporters/streaming/test_bounded_engine.py` (the four P2 flips outside the list, plus the P1 fold-identity change adding a column to every golden row), `tests/_support/dimensional_export.py` and `src/fabulexa_forge/reader/relations.py` (`is_history_relation_column`), and `tests/_support/copy_order.py` / `fold_order.py` / `test_copy_order.py` (the adversarial-order support). Each is required by the spec's own contracts (ROW_STATE_EVENT_COLUMNS growth, decision 8, decision 9) and each was forced by the plan's checks not listing them.
- **7.3** Observation: the spec text for tied drips (Success Criteria line 83-85 and the P3 Claim 24 test bullet: "one notice per repeating window, later windows `upsert`") is stale against ruling 20: `test_window_key_fallback.py:381` asserts every window from the tie instant on is `replace` with one notice, before it `upsert`. See disagreements: none.
- **7.4** Observation: evidence.md § Sprint end ends with two empty headings, "Published-world compare on the final tree:" and "Vault findings resolved (slug -> commit):" (lines 138-140); spec sprint-end items 4 and 5 are therefore not yet recorded. Also named, not blocked: security-logs dimensional is +61.5% against 9bf4ee2 (sent to control as a decision, evidence line 134) and security-logs base peaked +26% to +43% in P2/P3 compares (named, under the 50% bound, not a carry export, so outside Decision 12's table).

Contract compliance (7b): `build_tracked_carry_sql`, `build_row_state_events_sql`, `build_versioned_intervals_sql`, `build_copy_ranked_row_state_events_sql`, `build_scd2_merge_sql`, `build_one_version_sql`, `_history_point_order_by`, `ROW_STATE_EVENT_COLUMNS`, `VERSIONED_INTERVAL_COLUMNS`, `TIE_ORDINAL_COLUMN` match the spec's signatures and docstring semantics; the implementation adds `build_tie_counts_sql`, `tie_probe_rank_sql`, `TIE_PROBE_RANK_COLUMN`, `records_render_order_by_sql`, `_trailing_order_keys`, `is_history_relation_column` (each has two or more production call sites or is the one shared builder two exporters call; none is dead).

## Orchestrator rulings

All six are agreed; no DISAGREEMENT.
1. fold_identity goldens kept, `tie_ordinal` 1 asserted (`test_fold_identity.py` `untied_rows`): AGREE. It keeps Claim 1's goldens byte-stable and asserts Claim 2 S4 on all three worlds; regenerating would have hidden a drift.
2. Creation-instant example follows the doc's tie order: AGREE. `test_tie_expansion.py:349` asserts `c` `placed` then `u` `dispatched`, which is the doc's order (values descending, least last, the as-of winner on the last sub-event, equal to every snapshot); the spec bullet's inverse would have left the last sub-event off the winner.
3. Tier-1 keeps `tie_ordinal` in its internal row, readers skip `len(ROW_STATE_EVENT_COLUMNS)`: AGREE; `PlaybackEvent`'s fields are pinned unchanged (`tests/playback/test_same_instant_ties.py:127`).
4. Five pinned tests flipped in P2 outside the spec's list: AGREE; each flip's reason is in the test, and none is weaker.
5. SCD-2 merge composed on every tracked type-2 table: AGREE; sprint decision 5 needs it, and `test_scd.py:2034` proves it drops nothing on a clean emit.
6. Tied drips snapshot every window from the tie instant on: AGREE (the same repeat-every-window behaviour sprint 1's o02 duplicate test already pins); the spec text is stale (Finding 7.3).
7. `reader/relations.py` `is_history_relation_column`: AGREE; one rule for the reader and the grain, no hard-coded list.

## Gate 5: Coverage

Orchestrator's run (`gate uv run pytest --cov=src/fabulexa_forge --cov-report=term-missing -q`, shuffled, tree f61c5eb): exit 0, 9631 passed, 14 skipped, TOTAL 99%. Changed src files: `_sql.py` 99% (missing 870, 924, 931), `reader/relations.py` 98% (missing 175), every other changed src file 100% (properties, row_state_events, versioned_intervals, base/renders, grains, scd, source/events, source/renders, streaming/engine, playback/events). No new src file. Checked against `git diff -U0 3c01334..HEAD`: the sprint's hunks are `_sql.py` 48-72 and `relations.py` 47-54 and 170; `_sql.py` 870/924/931 are pre-existing JSON-precision error paths (`_json_precision_payload_error`, a `ValueError` branch, a `return pairs`) outside the hunk, and `relations.py:175` is the pre-existing fixed-columns fallback, five lines after the sprint's line-170 edit. No sprint line is uncovered. Clean.

## Recommendation

**APPROVED-WITH-NOTES.** No blockers (7.1 resolved and re-verified). Observations 1.1, 1.2, 4.1, 4.2, 7.2, 7.3, 7.4 stand as written; 7.4 (empty trailing headings in evidence.md § Sprint end) should be filled before the evidence edit is committed.
