# defects-visible-5 evidence: claim → test → mutant

Each phase rewrites its own section as it goes (written during the phase, not after).
One row per claim part: the deciding test as `file:line` (the line of the `def`,
checked against the file at commit time), the mutant (what it restores or breaks,
where), and the assertion that failed under it. A mutant is run on a copy, restored,
and the restore proved with `cmp`. An equivalent mutant is named as such with its
reason. **Every phase end runs the name-and-def citation check over every row of this
file, earlier phases' included**, and records its result in the phase section.

Claims: the doc's numbering (`docs/architecture/pending/defects-visible-in-every-mode.md`
§ Claims); "V…" rows are the scheduled vault findings (spec § Sprint decisions 5, 8).

## Phase 1: Tape's-end snapshots and tier-1 reconciliation

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|
| Claim 15, state-at: `build_state_at_end_sql` renders the corrupted cell (`null_cells`, `mutate_cells` on o01) | `tests/derivations/test_tape_end_snapshots.py:88::test_state_at_end_reads_the_corrupted_cell` | the end entry point keeps its `history` join (`state_at.py:build_state_at_end_sql` passes a horizon past every instant, not None) | `assert 'delivered' == None`; `assert 'delivered' == 'lost'` |
| Claim 15, state-at: `build_state_at_sql` at `slice_at + 1` renders the corrupted cell | `tests/derivations/test_tape_end_snapshots.py:96::test_state_at_past_slice_reads_the_corrupted_cell` | the tape's-end rule off: every horizon reads `history` (`state_at.py:build_state_at_sql`) | `assert 'delivered' == None`; `assert 'delivered' == 'lost'` |
| Claim 15, state-at: at `slice_at` (exclusive) and at 50 the `history` as-of | `tests/derivations/test_tape_end_snapshots.py:104::test_state_at_up_to_slice_reads_history` | horizoned rule at `>= slice_at` (`state_at.py:build_state_at_sql`) | `assert None == 'delivered'`; `assert 'lost' == 'delivered'` |
| Claim 15, state-at: a `schema_drift`-renamed tracked column reads its cell at the end, NULL at 50 | `tests/derivations/test_tape_end_snapshots.py:114::test_drifted_tracked_column_reads_its_cell_at_the_end` | the end entry point keeps its `history` join (`state_at.py:build_state_at_end_sql`) | `assert None == 'delivered'` |
| Presenter: identity at `T = slice_at` and `T > slice_at` (corrupted tracked cell, hand-mismatched `ref_index__` verbatim) | `tests/derivations/test_tape_end_snapshots.py:125::test_presenter_at_or_past_slice_is_the_identity` | identity only at `T > slice_at` (`truncated_tape.py:build_truncated_records_sql`) | `assert ('delivered', 0) == (None, 7)` at T=100 |
| Presenter: `ref_index__` verbatim at `T >= slice_at` | `tests/derivations/test_tape_end_snapshots.py:125::test_presenter_at_or_past_slice_is_the_identity` | `ref_index__` still re-derived at `T >= slice_at` (`truncated_tape.py:build_truncated_records_sql`, the identity branch off) | `assert (None, 0) == (None, 7)` at T=100 and 150 |
| Presenter: at `T = slice_at - 1` the `history` as-of and the translated index | `tests/derivations/test_tape_end_snapshots.py:133::test_presenter_below_slice_derives_from_history` | none named by the spec; not run | - |
| Presenter: `TruncatedTape.tape_end` is `slice_at` at `T >= slice_at`, None below | `tests/derivations/test_tape_end_snapshots.py:145::test_truncated_tape_end_is_slice_at_from_slice_at_on` | `tape_end` always `slice_at` (`truncated_tape.py:open_truncated_tape`) | `assert 100 == None` at T=99 |
| V (decision 8): the shared function's three relations in order (customer: deleted target, record created after T) | `tests/derivations/test_translated_order.py:134::test_customer_relations_in_order` | steps 1 and 2 swapped (`translated_order.py:build_translation_relations`) | `[[('k02', 1)], ...] == [[], [('k02', 1)], ...]` |
| V (decision 8): the three relations in order (courier: step 1 and step 2 keys differ, dangle in step 3) | `tests/derivations/test_translated_order.py:144::test_courier_relations_in_order` | steps 1 and 2 swapped (`translated_order.py:build_translation_relations`) | `At index 0 diff: [('r01', 0), ('r02', 0)] != [('r01', 0), ('r02', 1)]` |
| V (decision 8): the presenter's `ref_index__` takes the shared order (caller 1) | `tests/derivations/test_translated_order.py:154::test_presenter_ref_index_follows_the_translated_order` | steps 1 and 2 swapped (`translated_order.py:build_translation_relations`); the edge render's own `tests/exporters/test_edge_render.py:236::test_step1_answers_from_the_relation_the_query_binds` fails too | `At index 2 diff: ('o03', 0, 0) != ('o03', 0, 1)` |
| V (decision 8): the edge render's `record_index` rendering agrees with the presenter row for row (caller 2) | `tests/derivations/test_translated_order.py:162::test_edge_render_agrees_with_presenter_row_for_row` | steps 1 and 2 swapped (`translated_order.py:build_translation_relations`) | `At index 2 diff: ('o03', 0, 0) != ('o03', 0, 1)` |
| Disagreement: `null_cells`, `mutate_cells`, `drop_events` of o01's tail each name exactly o01 | `tests/derivations/test_reconciliation.py:211::test_names_exactly_the_disagreeing_row` | none named by the spec for this part; not run | - |
| Disagreement: typed comparison, not text (Decision 10) | `tests/derivations/test_reconciliation.py:219::test_compares_typed_not_text` | text comparison `asof IS DISTINCT FROM CAST(cell AS VARCHAR)` (`tape_end.py:_disagreement_predicate`) | `assert [('o01', 1)] == []` |
| Disagreement: an uncastable history value disagrees, NULL cell included (Decision 10) | `tests/derivations/test_reconciliation.py:225::test_uncastable_history_value_disagrees` | the uncastable clause dropped (`tape_end.py:_disagreement_predicate`) | `assert [] == [('o01', 1)]` |
| Disagreement: inclusive bound at `slice_at` | `tests/derivations/test_reconciliation.py:231::test_history_row_at_slice_at_is_read` | exclusive bound `sim_time < slice_at` (`tape_end.py:_asof_values_sql`) | `assert [('o01', 1)] == []` |
| Disagreement: a post-slice `history` row is not read | `tests/derivations/test_reconciliation.py:237::test_history_row_past_slice_at_is_not_read` | history read without the `slice_at` bound (`tape_end.py:_asof_values_sql`) | `assert [('o01', 1)] == []` |
| Disagreement: an any-kind pair compares kind and id | `tests/derivations/test_reconciliation.py:244::test_any_kind_pair_compares_kind_and_id` | the kind clause dropped (`tape_end.py:_disagreement_predicate`) | `assert [] == [('q02', 1)]` [head_kind] |
| Claim 2 (S5): clean spanning and rejoin fixtures name no row, every kind | `tests/derivations/test_reconciliation.py:253::test_clean_fixtures_name_no_row` | none named by the spec; not run | - |
| Decision 15: the aggregate's winner on a tie equals state-at's | `tests/derivations/test_reconciliation.py:263::test_tie_winner_equals_state_at` | greatest value at the latest instant (`tape_end.py:_asof_values_sql`, `max` over `(sim_time, value IS NOT NULL, value)`) | `assert [('o01', 1)] == []` |
| Fold `r`: one `r` at `slice_at`, class 3, tie 1, the row's cells as after-image | `tests/derivations/test_reconciliation.py:277::test_r_carries_the_rows_cells` | after-image from the carry, not the cells (`row_state_events.py:build_row_state_events_sql`) | `{'prop__state__fulfilment': 'delivered'} != {'prop__state__fulfilment': None}` |
| Fold `r`: the same `r` set under every projection (empty included) and identity | `tests/derivations/test_reconciliation.py:305::test_r_set_independent_of_projection_and_identity` | disagreement over the projected properties only (`row_state_events.py:_reconcile_rows_sql` call) | `assert [] == [('o01', 100, 3, 1, 1)]` (empty and `customer` projections) |
| Fold `r`: `None` byte-identical to the captured fold golden | `tests/derivations/test_reconciliation.py:322::test_reconcile_none_is_the_captured_fold` | the `r` op arm composed under `None` (`row_state_events.py:build_row_state_events_sql`) | `assert 'WITH "_rows"...' == 'WITH "_rows"...'` (op CASE differs) |
| Decision 6: copies' `r` in one order across two runs and a reversed physical order | `tests/derivations/test_reconciliation.py:343::test_copies_reconcile_in_one_order` | ORDER BY without row_ordinal (`row_state_events.py:build_row_state_events_sql`); the two `r` kept row_ordinal order under it on this engine, the copies' `c` events did not | `At index 0 diff: (5, 0, 'o01', 2, 1) != (5, 0, 'o01', 1, 1)` [change_scope1] |
| Fold `r`: sorts after a `d` at the same instant | `tests/derivations/test_reconciliation.py:418::test_r_sorts_after_d_at_the_same_instant` | none named by the spec; not run | - |
| Fold `r`: `live_rows_only` drops a deactivated row's `r` | `tests/derivations/test_reconciliation.py:437::test_live_rows_only_drops_the_deactivated_rows_r` | `live_rows_only` ignored (`row_state_events.py:_build_events_cte`) | `assert ['r1', 'r2'] == ['r2']` [True] |
| Flip: the tape's end reads the cell (`c`, not `gamma`) | `tests/derivations/test_state_at_end.py:249::test_tracked_prop_latest_recorded_value` | the end entry point keeps its `history` join (`state_at.py:build_state_at_end_sql`) | `assert 'gamma' == 'c'` |
| Claim 16, tier 1: exactly one `r` per disagreeing records row (deactivated p1, both `copied_null` copies), at `slice_at`, ordinary `seq` 1..N | `tests/playback/test_reconciliation.py:127::test_one_r_per_disagreeing_records_row` | the tier-1 answer fold without `reconcile` (`playback/events.py:_record_atom_read`, `fold=` passes `reconcile=None`) | `assert [] == [(RecordAtom(kind='room'), 'p1')]`; `assert [] == [(RecordAtom(kind='order'), 'o01')]` |
| Claim 16, tier 1: `snapshot(slice_at)` equals the replay of every event up to it | `tests/playback/test_reconciliation.py:144::test_snapshot_at_slice_at_equals_the_replay` | the tier-1 answer fold without `reconcile` (`playback/events.py:_record_atom_read`) | `assert {RecordAtom(kind='order'): {'o01': ...}} == {...}` (replay keeps `delivered`, snapshot the NULL cell) |
| Claim 16, tier 1: a head bounded past `slice_at` counts the `r` before its bound (count fold reconciles) | `tests/playback/test_reconciliation.py:161::test_bounded_head_counts_the_r_before_its_bound` | count fold without `reconcile` (`playback/events.py:_record_atom_read`, `count_fold=` passes `reconcile=None`) | `At index 0 diff: PlaybackEvent(seq=32, op='u', ...) != PlaybackEvent(seq=33, op='u', ...)` |
| Claim 16, tier 1: `PlaybackEvent` field set unchanged | `tests/playback/test_reconciliation.py:174::test_playback_event_fields_unchanged` | none named by the spec; not run | - |
| Claim 18: ⊕ for `r` replaces the values and keeps the lifecycle (golden scenario, deactivated p1's `status` nulled / mutated) | `tests/playback/test_corrupted_tape_consistency.py:290::test_algebra_breaks_exactly_where_c10_is_declared` | ⊕ for `r` also resets lifecycle (`tests/playback/_golden_cases.py:apply_event`, `active` True, `deactivated_at` None) | `assert {('room', 'p1')} == set()` [golden_scenario-null_cells_deactivated, -mutate_cells_deactivated] |
| Claim 18: the algebra holds on every `history` op, `null_cells`/`mutate_cells` on a tracked cell, `insert_rows` (the 6 measured failures pass through the model's ⊕, assertion unchanged) | `tests/playback/test_corrupted_tape_consistency.py:290::test_algebra_breaks_exactly_where_c10_is_declared` | ⊕ for `r` applies nothing (`_golden_cases.py:apply_event` writes the after-image to an unused key) | 10 of 21 fail, e.g. `assert {('room', 'p1'), ..., ('van', 'w1')} == set()` |
| Claim 18: breaks exactly where declared: C10, a duplicated record (`duplicate_row` on a records table), a `shifted_event_time` past `slice_at` (o01's non-latest `dispatched`@30 + 80) | `tests/playback/test_corrupted_tape_consistency.py:290::test_algebra_breaks_exactly_where_c10_is_declared` | the post-slice condition not declared (`test_corrupted_tape_consistency.py:_declared_row`, the `shifted_event_time` clause off) | `assert {('order', 'o01')} == set()` [spanning-post_slice_offset] |
| Flip (§ Mechanism 4, What copies share): the tracked-cell copy ends with its own `r` | `tests/playback/test_copy_order.py:253::test_k01_events_come_in_the_stated_order` | copy-ranked fold without `reconcile` (`playback/events.py:_record_atom_read`, `copy_order=`) | `assert 4 == ((2 * ((1 + 1) + 0)) + 1)` [tracked_cell] |
| Flip (§ Mechanism 4, What copies share): exact copy's events, then the copy's `r` (`lapsed`) | `tests/playback/test_copy_order.py:277::test_tracked_cell_copy_gives_the_exact_copys_events` | copy-ranked fold without `reconcile` (`playback/events.py:_record_atom_read`) | `assert "[...]" == "[...]"` (the `u` at 40 sits where the `r` should end the play) |
| Claim 15, base: the tape's end, `slice_at: 100` / `150` and window [80, 120) render the corrupted cell | `tests/exporters/base/test_tape_end_cells.py:119::test_past_slice_renders_the_corrupted_cell` | state-at end with its `history` join (`state_at.py:build_state_at_end_sql` passes `2**62`, not None) | `assert 'delivered' == ''`; `assert 'delivered' == 'lost'` (all 8) |
| Claim 15, base: at `slice_at: 50` the as-of | `tests/exporters/base/test_tape_end_cells.py:130::test_slice_before_the_tapes_end_renders_the_as_of` | none named by the spec; not run | - |
| Claim 15, base: `customer_key` reads the hand-mismatched `ref_index__` cell past `slice_at` (unmarked) | `tests/exporters/base/test_tape_end_cells.py:146::test_customer_key_reads_the_ref_index_cell_past_slice_at` | `_reference_render` cell site only at horizon None (`exporters/base/renders.py:_reference_render`, the `_render_horizon` call dropped) | `assert ('k01', '0') == ('k01', '7')` [slice_at_100, slice_at_150, window_80_120] |
| Claim 20 (S5): the drifted column of a duplicated record is its cell, one row per records row | `tests/exporters/base/test_duplicate_rows.py:153::test_duplicated_record_with_a_renamed_tracked_column_exports_two_rows` | the drifted column read through `history` (`state_at.py:build_state_at_end_sql` with its `history` join) | `assert [('k01', ''), ..., ('k02', '')] == [('k01', 'gold'), ...]` |
| Flip (Claim 20 S5, Decision 14): conflicting copies each render their own cell | `tests/exporters/base/test_duplicate_rows.py:172::test_conflicting_copies_each_render_their_own_cell` | the drifted column read through `history` (`state_at.py:build_state_at_end_sql`) | `assert ['', ''] == ['glod', 'gold']` |
| Flip (§ Mechanism 3, Snapshots): the unmarked loyalty rename carries the renamed column's cells | `tests/exporters/base/test_corrupted_bundle.py:405::test_unmarked_loyalty_rename_carries_the_renamed_column_cells` | the drifted column read through `history` (`state_at.py:build_state_at_end_sql`) | `assert {'k01': '', 'k02': ''} == {'k01': 'gold', 'k02': 'member'}` |
| Claim 15, source: window [80, 120) and `state(T)` at 100 / 150 render the corrupted cell | `tests/exporters/source/test_tape_end_cells.py:92::test_past_slice_renders_the_corrupted_cell` | presenter identity off at `T >= slice_at` (`derivations/truncated_tape.py`; re-run by the phase reviewer, restore proved with `cmp`); `cell_sites=False` does not reach a value column (equivalent for this part) | 6 of 6 cases fail: the as-of value instead of the corrupted cell |
| Claim 15, source: before `slice_at` (window [40, 80), `state(99)`, `state(50)`) the as-of | `tests/exporters/source/test_tape_end_cells.py:101::test_before_slice_renders_the_as_of` | none named by the spec; not run | - |
| Claim 15, source: `customer` reads the hand-mismatched `ref_index__` cell past `slice_at` | `tests/exporters/source/test_tape_end_cells.py:115::test_customer_reads_the_ref_index_cell_past_slice_at` | `cell_sites=False` at `T >= slice_at` (`exporters/source/engine.py:build_source_horizon_specs`) | `assert 0 == 7` [state_100, state_150, window_80_120] |
| Claim 19, source: a drip of the null_cells bundle equals the one-shot | `tests/incremental/test_corrupted_drip.py:517::test_null_cell_drip_equals_the_one_shot` | the presenter's identity off (`truncated_tape.py:build_truncated_records_sql`, `identity = False`) | `{'patient': (..., [('p001', ..., 'discharged', 'Alice'), ...])} != {... None ...}` [source] |
| Claim 19, source: only the window past `slice_at` shows the cell | `tests/incremental/test_corrupted_drip.py:538::test_only_the_window_past_slice_at_shows_the_cell` | the presenter's identity off (`truncated_tape.py:build_truncated_records_sql`) | `At index 3 diff: ['discharged'] != [None]` [source] |
| Claim 19, base: drip equals the one-shot; only the window past `slice_at` shows the cell | `tests/incremental/test_corrupted_drip.py:538::test_only_the_window_past_slice_at_shows_the_cell` | the presenter's identity off survives [base]: equivalent for base, whose window compiles state-at at its horizon without the presenter; so do `build_state_at_sql`'s past-slice rule off alone and base's `_render_horizon` off alone (each is sufficient). Both off together (`state_at.py:build_state_at_sql` + `renders.py:_render_horizon`) | KILLED together: `At index 3 diff: ['discharged'] != [None]`; `test_null_cell_drip_equals_the_one_shot[base]` fails too |

Re-based or flipped tests (file::test → reason: doc rule or sprint decision 11):

- `tests/derivations/test_state_at_end.py::TestPropertyReconstruction::test_tracked_prop_latest_recorded_value` → flipped to the cell (`c`): the tape's end reads the records cells (doc § Mechanism 3, Snapshots); the latest-of-several-rows as-of read stays pinned at a horizon by `tests/derivations/test_state_at.py::TestPropertyReconstruction::test_tracked_prop_most_recent_value_before_horizon`.
- `tests/exporters/base/test_corrupted_bundle.py::test_unmarked_loyalty_rename_leaves_the_renamed_column_null` → flipped and renamed `test_unmarked_loyalty_rename_carries_the_renamed_column_cells`: a series-less tracked column reads its cell at the tape's end on any bundle, marked or not (doc § Mechanism 3, Snapshots: "That is the special case base handles today, now the general rule").
- `tests/exporters/base/test_duplicate_rows.py::test_conflicting_copy_fill_renders_the_least_value_on_both_rows` → flipped and renamed `test_conflicting_copies_each_render_their_own_cell`: with the fill removed each copy renders its own cell (Decision 14, Claim 20); the module docstring and the two neighbouring tests' mutant notes no longer cite the deleted `_seriesless_fill_exprs`.
- `tests/playback/test_copy_order.py::test_k01_events_come_in_the_stated_order[tracked_cell]` → flipped: k01's event count gains R (the copies that disagree with `history`, 1 here), the `r` lands at `slice_at`, and the one-copy-order check reads the instants where every copy has an event (each copy reconciles against `history` with its own tracked cells: doc § Mechanism 4, What copies share).
- `tests/playback/test_copy_order.py::test_tracked_cell_copy_gives_the_exact_copys_events` → flipped: the exact copy's events, then the tracked-cell copy's own `r` at 100 (seq N + 1, `lapsed`) (doc § Mechanism 4, What copies share).
- `tests/playback/test_corrupted_tape_consistency.py::test_algebra_breaks_exactly_where_c10_is_declared` `[spanning|golden_scenario]-[drop_events|freeze_series|swap]` → not flipped: the replay model gained ⊕ for `r` (`_golden_cases.apply_event`, doc § Mechanism 3, The playback consistency algebra); the assertion stands. Extended (Claim 18) with the tape's-end cases and the two new declared conditions; the name is kept for the spec's citation.

Citation check over every row: `cite_check.py` (name-and-def, every `path.py:LINE::name` in this file; its mutant, a planted line shift and a wrong name, KILLED) — 49 citations, 0 misses.

Working suites (shuffled): `tests/derivations tests/exporters/base tests/exporters/source tests/playback tests/incremental tests/integration tests/exporters/test_base_relations.py tests/exporters/test_edge_render.py tests/test_version_literal_hygiene.py` 2337 passed / 0 failed / 14 skipped, 11.95 min. `gate make check` on the P1 tree: exit 0, 9733 passed / 14 skipped, 33.4 min.

Phase-end compare (match / wall and peak vs 067f16e): 22/22 match, status 0 (header @70ddcdf, the P1 working tree), THP `always [madvise] never`. Wall all within +3.3% (saas-billing/dimensional 26.05 → 26.91 s). Peak max 1.34 GiB; no rise over 20%; base peaks fall (nhs 0.54 → 0.42, retail 0.63 → 0.48, ride-sharing-marketplace 0.26 → 0.15: the fill and the end path's `history` joins removed).

## Phase 2: Streaming reconciliation

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|
| Claim 16, streaming: one `r` per disagreeing live records row (both `copied_null` copies), at `slice_at`, consecutive ordinary `seq` after every event at or before `slice_at` | `tests/exporters/streaming/test_reconciliation.py:193::test_one_r_per_disagreeing_live_row` | the plain stream fold without `reconcile` (`exporters/streaming/engine.py:_build_stream_fold`, `reconcile=None`) — not spec-named, run for the plain fold's own coverage | `assert [] == ['o01']` [mutated, null_post_slice]; 9 of 15 fail |
| Claim 16, streaming: the `r`'s after-image is the cells (o01 nulled; a post-slice `u` follows it) | `tests/exporters/streaming/test_reconciliation.py:211::test_r_after_image_is_the_cells` | the plain stream fold without `reconcile` (`engine.py:_build_stream_fold`) | `ValueError: not enough values to unpack (expected 1, got 0)` |
| Claim 16, streaming: no `r` for the golden scenario's deactivated room p1 with its tracked `status` nulled (tier 1 has it) | `tests/exporters/streaming/test_reconciliation.py:222::test_deactivated_row_streams_no_r` | `live_rows_only=False` in streaming (`engine.py:_stream_reconciliation`) | `assert 'r' == 'd'` (p1's last event is an `r`) |
| Claim 16, streaming: a projection excluding the corrupted property still gets the `r`, its image o01's last streamed image | `tests/exporters/streaming/test_reconciliation.py:232::test_projection_without_the_corrupted_property_still_reconciles` | the plain stream fold without `reconcile` (`engine.py:_build_stream_fold`); the projection-independent disagreement is Phase 1's row 39 | `ValueError: not enough values to unpack (expected 1, got 0)` |
| Claim 16, streaming (decision 6): a duplicated record's copies differing on a tracked cell stream two `r` in one order across two runs and a reversed physical order | `tests/exporters/streaming/test_reconciliation.py:249::test_duplicated_record_r_order_is_stable` | the copy-ranked fold without `reconcile` (`engine.py:_kind_stream_fold`, `reconcile=None`) | `assert [] == ["{'record_id': 'o01', 'state__fulfilment': None}", ...]`; `test_one_r_per_disagreeing_live_row[copied_null_reversed]` fails too |
| Formats: the whole-tape `r` renders byte-for-byte as the seek-at-`slice_at` `r` (JSONL `op "r"`, full after-image; Debezium `before` null, `source.snapshot` "true", `lsn` = `seq`) | `tests/exporters/streaming/test_reconciliation.py:266::test_closing_r_renders_as_the_seek_r` | none needed in the renderers (unchanged, spec); the plain fold without `reconcile` (`engine.py:_build_stream_fold`) fails it | `ValueError: not enough values to unpack (expected 1, got 0)` [jsonl, debezium] |
| Seek: at `T >= slice_at` (100, 150) the seek `r` reads the mutated cell; its `seq` N counts the whole-tape `r` | `tests/exporters/streaming/test_reconciliation.py:297::test_seek_at_or_past_slice_at_reads_the_cell` | the bounded fold without `reconcile` (`engine.py:_iter_kind_streams_inner` flags `end is not None`, `_stream_reconciliation` returns None under it) | `assert 7 == 8` [100, 150] |
| Bounded head: ending at `slice_at + 1` includes the closing `r` | `tests/exporters/streaming/test_reconciliation.py:312::test_bounded_head_past_slice_at_includes_the_r` | the bounded fold without `reconcile` (as above) | `Right contains one more item: StreamEvent(seq=7, op='r', ... record_id='o01' ...)` |
| Claim 2 (S5), streaming: the clean spanning `init` proposal and the clean golden scenario stream no `r` | `tests/exporters/streaming/test_reconciliation.py:324::test_clean_streams_have_no_r` | none named by the spec; not run (the clean-identity goldens pin the bytes) | - |
| Decision 15: the streaming goldens hold under the 10 MiB memory limit with the fold's `r` (the single grouped aggregate) | `tests/exporters/streaming/test_golden_output.py:157::test_goldens_hold_under_memory_limit` | none (a guard the source must satisfy); the planning prototype's one as-of join per property failed it [10MiB] (out of memory) | - |

Re-based or flipped tests:

tests/exporters/streaming/test_change_scope.py::_build_emit (all 6 failing tests: TestDefaultScope, TestOnlyNarrowing, TestIgnoreNarrowing) → re-based: r1 cells `a0`/`l0` → latest history `a2`/`l2`, r2 tracked cells (no history) → NULL; sprint decision 11
tests/exporters/streaming/test_driver.py::TestKafkaJsonlRenderValue → re-based `_build_emit`: slice_at 9999 (before the day-scale history) → 10 days, past the last history row; sprint decision 11
tests/exporters/streaming/test_driver.py::TestKafkaDebeziumRules → re-based `_build_emit`: slice_at 9999 → 10 days, past the last history row; sprint decision 11
tests/exporters/streaming/test_driver.py::TestDebeziumFileDelivery → re-based `_build_emit`: slice_at 9999 → 10 days, past the last history row; sprint decision 11
tests/exporters/streaming/test_driver.py::TestDebeziumStdoutDelivery (2 tests) → re-based `_build_emit`: slice_at 9999 → 10 days, past the last history row; sprint decision 11
tests/exporters/streaming/test_engine.py::TestSeq → re-based `_build_single_kind_emit` / `_build_two_kind_emit`: r1 `status` 'a' against 'c'@30, a1/b1 `status` with no history → latest history at slice_at (NULL with none); sprint decision 11
tests/exporters/streaming/test_engine.py::TestStreamNameInterleave (3 tests) → re-based `_build_two_kind_emit`: `status` cells with no history → NULL; sprint decision 11
tests/exporters/streaming/test_engine.py::TestOverlappingStreamMultiplicity → re-based `_build_single_kind_emit`: r1 `status` 'a' with no history → NULL; sprint decision 11
tests/exporters/streaming/test_engine.py::TestPayloadIndependentEventSet → re-based `_build_single_kind_emit`: r1 `status` 'a' against 'b'@20 → 'b'; sprint decision 11
tests/exporters/streaming/test_engine.py::TestLayerAOnlyRouting → re-based `_build_single_kind_emit`: r1 `status` 'a' with no history → NULL; sprint decision 11
tests/exporters/streaming/test_engine.py::TestStreamPropertySliceOnly → re-based `_build_single_kind_emit`: r1 `status` 'a' with no history → NULL; sprint decision 11
tests/exporters/streaming/test_engine.py::TestFoldColOrder → re-based `_build_single_kind_emit`: r1 `status` 'a' against 'b'@20 → 'b'; sprint decision 11
tests/exporters/streaming/test_engine.py::TestStateChangesRegression → re-based `_build_single_kind_emit`: r1 `status` 'a' against 'b'@20 → 'b'; sprint decision 11
tests/exporters/streaming/test_engine.py::TestResolvedBoundedIteration → re-based `_build_two_kind_emit`: a1/a2/b1/b2 `status` with no history → NULL; sprint decision 11
tests/exporters/streaming/test_mixer.py::test_seed_feed_events_route_to_buffer_topics → re-based `_build_two_kind_emit` callers' rows: r1/r2/r3 `status` 'a'/'b'/'c' with no history → NULL; sprint decision 11
tests/exporters/streaming/test_mixer.py::test_seed_feed_seq_order → re-based `_build_two_kind_emit` callers' rows: r1/r2/r3 `status` 'a'/'b'/'c' with no history → NULL; sprint decision 11

Citation check over every row (Phases 1 and 2): `cite_check.py` — 59 citations, 0 misses.

Working suites (shuffled): `tests/exporters/streaming tests/playback tests/derivations tests/test_cli_stream.py tests/test_cli_mixer.py tests/integration tests/test_version_literal_hygiene.py` 2131 passed / 0 failed / 14 skipped, 9.8 min. `gate make check` on the P2 tree: exit 0, 9748 passed / 14 skipped, 33.4 min.

Phase-end compare (match / wall and peak vs 067f16e): 22/22 match, status 0 (header @7b2fa66, the P2 working tree), THP `always [madvise] never`. Wall all within +7.5% (ride-sharing/stream 0.40 → 0.43 s; nhs/stream 7.08 → 7.52 s, +6.2%). Peak max 1.33 GiB; no rise over 20%; largest rise retail/stream 0.51 → 0.57 (+11.8%), the streaming disagreement aggregate.

## Phase 3: Closing versions in SCD-2

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Re-based or flipped tests:

Citation check over every row:

Phase-end compare (match / wall and peak vs 067f16e):

## Sprint end

Decision 12's peaks (start: logs/end-f61c5eb.txt, sprint decision 9; end tree; security-logs
dimensional also vs base-9bf4ee2; median of three each; THP; drip runs `timeout 600`):

| World / export | Start median | End median | Change | Trigger |
|---|---|---|---|---|

Peak kit self-test and its killed mutant:

Real-emit kit self-tests (each checker: command, synthetic result, mutant, KILLED):

Claim 2 (S5) on the published worlds (reconcile_count.py, nine worlds, zero rows):

Published-world compare on the final tree:

Citation check over every row:

Vault findings resolved (slug → commit):
