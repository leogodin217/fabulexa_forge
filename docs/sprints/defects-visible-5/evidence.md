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
| Disagreement: `null_cells`, `mutate_cells`, `drop_events` of o01's tail each name exactly o01 | `tests/derivations/test_reconciliation.py:231::test_names_exactly_the_disagreeing_row` | none named by the spec for this part; not run | - |
| Disagreement: typed comparison, not text (Decision 10) | `tests/derivations/test_reconciliation.py:239::test_compares_typed_not_text` | text comparison `asof IS DISTINCT FROM CAST(cell AS VARCHAR)` (`tape_end.py:_disagreement_predicate`) | `assert [('o01', 1)] == []` |
| Disagreement: an uncastable history value disagrees, NULL cell included (Decision 10) | `tests/derivations/test_reconciliation.py:245::test_uncastable_history_value_disagrees` | the uncastable clause dropped (`tape_end.py:_disagreement_predicate`) | `assert [] == [('o01', 1)]` |
| Disagreement: inclusive bound at `slice_at` | `tests/derivations/test_reconciliation.py:251::test_history_row_at_slice_at_is_read` | exclusive bound `sim_time < slice_at` (`tape_end.py:_asof_values_sql`) | `assert [('o01', 1)] == []` |
| Disagreement: a post-slice `history` row is not read | `tests/derivations/test_reconciliation.py:257::test_history_row_past_slice_at_is_not_read` | history read without the `slice_at` bound (`tape_end.py:_asof_values_sql`) | `assert [('o01', 1)] == []` |
| Disagreement: an any-kind pair compares kind and id | `tests/derivations/test_reconciliation.py:264::test_any_kind_pair_compares_kind_and_id` | the kind clause dropped (`tape_end.py:_disagreement_predicate`) | `assert [] == [('q02', 1)]` [head_kind] |
| Claim 2 (S5): clean spanning and rejoin fixtures name no row, every kind | `tests/derivations/test_reconciliation.py:273::test_clean_fixtures_name_no_row` | none named by the spec; not run | - |
| Decision 15: the aggregate's winner on a tie equals state-at's | `tests/derivations/test_reconciliation.py:283::test_tie_winner_equals_state_at` | greatest value at the latest instant (`tape_end.py:_asof_values_sql`, `max` over `(sim_time, value IS NOT NULL, value)`) | `assert [('o01', 1)] == []` |
| Disagreement (Raises): a name in `tracked_properties` that is not a history-tracked property of the kind (`customer` on `order`) raises `ExportError` | `tests/derivations/test_reconciliation.py:292::test_untracked_property_raises` | the raise deleted (`tape_end.py:_tracked_property_columns`) | `KeyError: 'customer'` (not the `ExportError`) |
| Disagreement (Raises): a tracked property whose declared type is not a recognized SQL type (`run__fulfilment` hand-declared `BLOB` in a `hand_edited` copy's sidecar) raises `ExportError` | `tests/derivations/test_reconciliation.py:304::test_unrecognized_declared_type_raises` | the raise deleted (`properties.py:try_cast_to_declared_type`, reached through `tape_end.py:_disagreement_predicate`) | `Failed: DID NOT RAISE <class 'fabulexa_forge.errors.ExportError'>` |
| Fold `r`: one `r` at `slice_at`, class 3, tie 1, the row's cells as after-image | `tests/derivations/test_reconciliation.py:331::test_r_carries_the_rows_cells` | after-image from the carry, not the cells (`row_state_events.py:build_row_state_events_sql`) | `{'prop__state__fulfilment': 'delivered'} != {'prop__state__fulfilment': None}` |
| Fold `r`: the same `r` set under every projection (empty included) and identity | `tests/derivations/test_reconciliation.py:359::test_r_set_independent_of_projection_and_identity` | disagreement over the projected properties only (`row_state_events.py:_reconcile_rows_sql` call) | `assert [] == [('o01', 100, 3, 1, 1)]` (empty and `customer` projections) |
| Fold `r`: `None` byte-identical to the captured fold golden | `tests/derivations/test_reconciliation.py:376::test_reconcile_none_is_the_captured_fold` | the `r` op arm composed under `None` (`row_state_events.py:build_row_state_events_sql`) | `assert 'WITH "_rows"...' == 'WITH "_rows"...'` (op CASE differs) |
| Decision 6: copies' `r` in one order across two runs and a reversed physical order | `tests/derivations/test_reconciliation.py:397::test_copies_reconcile_in_one_order` | ORDER BY without row_ordinal (`row_state_events.py:build_row_state_events_sql`); the two `r` kept row_ordinal order under it on this engine, the copies' `c` events did not | `At index 0 diff: (5, 0, 'o01', 2, 1) != (5, 0, 'o01', 1, 1)` [change_scope1] |
| Fold `r`: sorts after a `d` at the same instant | `tests/derivations/test_reconciliation.py:472::test_r_sorts_after_d_at_the_same_instant` | none named by the spec; not run | - |
| Fold `r`: `live_rows_only` drops a deactivated row's `r` | `tests/derivations/test_reconciliation.py:491::test_live_rows_only_drops_the_deactivated_rows_r` | `live_rows_only` ignored (`row_state_events.py:_build_events_cte`) | `assert ['r1', 'r2'] == ['r2']` [True] |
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
| Versions: k01's mutated cell (`lost` against the as-of `gold`) ends `gold`@40 at 100 and a closing version carries the cell from 100, open-ended | `tests/derivations/test_reconciliation.py:534::test_mutated_cell_closes_the_last_version` | none named by the spec for this part; the three below each fail it or its neighbours | - |
| Versions: a version already starting at 100 (`gold` moved onto 100) is followed by the closing version at its next tie_ordinal | `tests/derivations/test_reconciliation.py:545::test_version_starting_at_the_tapes_end_is_followed` | ranked before the `history` rows at `slice_at` (`versioned_intervals.py:_build_closing_versions_sql`, tie_ordinal 0 instead of one past the last tie there) | `At index 1 diff: (100, 100, 0, 1, 'lost', '1') != (100, 100, 1, 1, 'gold', '1')`; 4 more closing-version tests fail |
| Versions: a post-slice `history` row ends the closing version (o01's `delivered`@60 offset +50: closing 100→110, the post-slice version from 110) | `tests/derivations/test_reconciliation.py:557::test_post_slice_history_row_ends_the_closing_version` | the closing version compared with the last version, not the as-of at `reconcile_at` (Decision 23's lost option; `versioned_intervals.py:_build_closing_versions_sql`, the disagreement join replaced by a cells-vs-last-version filter) | `At index 1 diff: (30, 110, 1, 1, 'dispatched', '1') != (30, 100, 1, 1, 'dispatched', '1')` |
| Versions: an `insert_rows` phantom gets the closing version alone | `tests/derivations/test_reconciliation.py:572::test_phantom_gets_the_closing_version_alone` | none named by the spec; not run | - |
| Versions: a duplicated k01 whose copies differ gets a closing version on the differing copy only | `tests/derivations/test_reconciliation.py:589::test_closing_version_on_the_differing_copy_only` | per record_id instead of per row (`versioned_intervals.py:_build_closing_versions_sql`, the row_ordinal join clause dropped) | `At index 2 diff: (40, 100, 1, 1, 'gold', '1') != (40, None, 1, 1, 'gold', '1')`; `Left contains one more item: (100, None, 1, 2, 'lost', '1')` |
| Versions: `reconcile_at=None` byte-identical to the per-record text (goldens captured from 3b65eba's code, every tracked spanning kind) | `tests/derivations/test_reconciliation.py:604::test_reconcile_at_none_is_the_captured_text` | none named by the spec; not run | - |
| Claim 2 (S5), versions: the clean spanning and rejoin fixtures carry no closing version (every tracked kind at `slice_at` equals its per-record versions repeated per row) | `tests/derivations/test_reconciliation.py:626::test_clean_fixtures_carry_no_closing_version` | none named by the spec; not run | - |
| Claim 17: untracked columns are each copy's own, the closing version on the differing copy's row | `tests/exporters/dimensional/test_closing_versions.py:216::test_each_copy_carries_its_own_untracked_columns` | static join on record_id (`scd.py:build_scd2_sql`, the row_ordinal join clause dropped); `test_merge_never_merges_across_copies` fails too | `At index 2 diff: ('member', 'retail', 0, 40) != ('gold', 'retail', 40, None)`; `Left contains 5 more items` |
| Claim 17: the merge never merges across copies (two exact k01 copies keep both versions each) | `tests/exporters/dimensional/test_closing_versions.py:232::test_merge_never_merges_across_copies` | merge partitioned by record_id (`scd.py:build_scd2_merge_sql`, `PARTITION BY "record_id"`); `test_each_copy_carries_its_own_untracked_columns` fails too | `At index 1 diff: ('gold', 40, None) != ('member', 0, 40)`; `Right contains 2 more items` |
| Claim 17: the SCD-2 dimension shows the closing version, a `history_interval` fact over the same property none | `tests/exporters/dimensional/test_closing_versions.py:244::test_mutated_cell_closes_the_dimension_not_the_history_fact` | `history_interval` passed the bound (`grains.py:_history_interval_query`, `reconcile_at=branch_slice_at(...)`) | `At index 1 diff: ('gold', 40, 100) != ('gold', 40, None)`; `Left contains one more item: ('lost', 100, None)` |
| Claim 19, dimensional: a drip equals the one-shot (k01 mutated; q02's unreadable middle any-kind value) | `tests/exporters/dimensional/test_closing_versions.py:269::test_drip_equals_the_one_shot` | `_compile_horizon` passes the physical `slice_at` (`engine.py:_compile_horizon`): survives, EQUIVALENT on rows (see the composition row) | - |
| Claim 19, dimensional: windows ending at or before `slice_at` deliver no closing version, the window past it k01's | `tests/exporters/dimensional/test_closing_versions.py:281::test_only_the_window_past_slice_at_carries_the_closing_version` | `_compile_horizon` passes the physical `slice_at`: survives, EQUIVALENT on rows. Below `slice_at` the reconciliation reads the shadowed (truncated) `history` and the presented cells, which agree except on an unreadable value; a BIGINT one refuses at the SCD-2 CAST (at 3b65eba too) and an any-kind one's closing version repeats the version carrying it in presented values and merges away (measured on `q02_head_unreadable`, windows [20, 40) and [40, 60)) | - |
| Claim 19, dimensional: windows ending at or before `slice_at` compose no reconciliation, the window past it reconciles at `slice_at` | `tests/exporters/dimensional/test_closing_versions.py:320::test_only_the_window_past_slice_at_composes_the_reconciliation` | `_compile_horizon` passes the physical `slice_at` instead of `tape.tape_end` (`engine.py:_compile_horizon`) | `{20: True, 40: True, ...} == {20: False, 40: False, ...}` (windows 20-100) |
| Sprint decision 5's corner: o03's uncastable non-latest BIGINT `run__fulfilment` (`0@20` → `x`) closes nothing at any window horizon below `slice_at`; the presented sidecar's bound would close o03 in [20, 40) | `tests/exporters/dimensional/test_closing_versions.py:355::test_uncastable_non_latest_value_closes_nothing_below_slice_at` | none in the engine reaches it (the SCD-2 CAST refuses the bundle); read beneath the render with `tape.tape_end`, the lost option asserted in the same test | - |
| Tier 2: dimensional `state(T)` carries no closing version below `slice_at`, k01's at T = 100 and 150 | `tests/exporters/dimensional/test_closing_versions.py:390::test_state_carries_the_closing_version_from_slice_at` | shaped passes None at every T (`playback/shaped.py:_compile_dimensional_state_specs`, `replace(tape, tape_end=None)`) | `At index 1 diff: ('gold', 40, None) != ('gold', 40, 100)` [100, 150] |
| Claim 24 (S5): a marked bundle whose closing version starts where `gold` starts (k01 `gold`@40 → 100, cell `lost`) delivers the window past `slice_at` as a snapshot with one `window-key-duplicate` notice and drains to the one-shot | `tests/exporters/dimensional/test_window_key_fallback.py:461::test_marked_closing_version_drip_snapshots_past_slice_at` | fallback forced off (`windowing.py:resolve_upsert_delivery`, `if True: raise`) | `ExportError: table 'dim_customer': key ['customer_id', 'valid_from'] is not unique at the window horizon (1 duplicated key values)...` |
| Claim 24 (S5): unmarked, the same drip refuses with `WindowKeyDuplicate` | `tests/exporters/dimensional/test_window_key_fallback.py:474::test_unmarked_closing_version_drip_refuses` | none (the fallback-off mutant leaves the refusal) | - |

Re-based or flipped tests:

- `tests/exporters/dimensional/test_scd.py::test_total_order_by_record_id_valid_from` → pinned ORDER BY gains `"_versions"."row_ordinal"` after tie_ordinal (sprint decision 13).
- `tests/exporters/dimensional/test_scd.py::test_merge_composed_without_any_kind_reference` → pinned SQL: the expected merge is over the per-row relation the one-shot composes, both built at the branch `slice_at` (spec Phase 3 contract: the merge partitions per `(record_id, row_ordinal)`).
- `tests/exporters/dimensional/test_scd.py::test_merge_drops_nothing_on_a_clean_emit` → feeds the merge the relation it now takes (the per-row versions at the branch `slice_at`, carrying row_ordinal); intent kept (spec Phase 3 contract).
- `tests/exporters/dimensional/test_scd.py::test_scd_window_date_grained_same_day_versions_collapse` → re-based: `_build_scd2_emit`'s `slice_at` 1000 lay before every history row (at hours); moved past the last (`t3 + 1`) via a new `slice_at` argument (sprint decision 11).
- `tests/exporters/dimensional/test_scd.py::test_derived_timestamp_elected_with_anchor_constant_across_versions` → re-based: `slice_at` moved past the last history row (`3_600_000_000_011`) (sprint decision 11).
- `tests/exporters/dimensional/test_date_ref.py::test_scd_window_same_local_date_versions_share_valid_from_key` → re-based `_build_scd_window_emit`: c001/c002 `prop__status` cells `pending` → their series' latest `active` (sprint decision 11).
- `tests/exporters/dimensional/test_windowed_compile.py::test_fixture_reaches_the_materialized_binding` → guard kept, binding updated with its measured cause: `dim_patient` now reads `records__patient` at 4 sites (the fold-spine numbered rows its static join keys on, `build_records_row_ordinal_sql`; 1 at 3b65eba), so its window binding is materialized; the inlined-binding check moves to `fact_status_event` (one read of each presenter).

Citation check over every row (Phases 1-3): `cite_check.py` — 76 citations, 0 misses (Phase 1's `test_reconciliation.py` rows re-cited after the Phase 3 imports shifted them).

Working suites (shuffled): `tests/exporters/dimensional tests/derivations tests/incremental tests/playback tests/exporters/test_base_relations.py tests/integration tests/test_version_literal_hygiene.py` 2267 passed / 0 failed / 14 skipped, 12.0 min (author); the orchestrator's own gate run 2267 passed / 14 skipped, 12.1 min. Phase gate per the owner ruling of 2026-12-13 (policy § Verification budget): area suites, pre-commit (PASS, reviewer over every diff file) and the citation check; no phase make check.

Phase-end compare: not run per the owner ruling of 2026-12-13; the published compare runs once at the sprint end on the final tree (§ Sprint end).

## Sprint end

Integration check (owner ruling 2026-12-13: the full suite runs once at the sprint end; P3's
make check rule no longer applies): `gate make check` on 2bfb1e6 exit 0, 9770 passed / 14
skipped, 35.4 min; rerun after the review cleanup (tests changed) on fb3fa95 exit 0, 9772
passed / 14 skipped, 34.5 min. `git diff --stat fb3fa95..92a49c5` = review.md only.
Review coverage run (`gate uv run pytest --cov=src/fabulexa_forge`, 2bfb1e6): 9770 passed,
48.2 min, TOTAL 99%; two untested contract error paths fixed in fb3fa95 (rows in Phase 1).

Decision 12's peaks: **deferred to the performance round by owner ruling (2026-12-13).** One
end-tree run had already completed when the ruling arrived and is kept as that round's input,
not as a gate: `peaks.sh <worktree> end-1acf026` (24 runs, each `gate --exclusive`, drip
`DRIP_TIMEOUT=600`, THP `always [madvise] never`, 14 min, every exit 0), against
logs/end-f61c5eb.txt:

| World / export | Start median (f61c5eb) | End median (1acf026) | Change |
|---|---|---|---|
| nhs / source | 1.35 | 1.33 | -1.3% |
| nhs / stream | 1.11 | 1.17 | +5.5% |
| nhs / dimensional | 0.33 | 0.39 | +17.9% |
| nhs / dimensional drip (2025-12-30..31) | 1.53 | 1.52 | -0.6% (wall ~199 s) |
| security-logs / source | 0.59 | 0.60 | +2.2% |
| security-logs / stream | 0.74 | 0.76 | +2.5% |
| security-logs / dimensional | 1.12 | 1.13 | +0.7% |
| security-logs / dimensional drip (2026-04-05..06) | 2.23 | 1.86 | -16.6% |

`peaks.sh compare end-f61c5eb end-1acf026`: within trigger. nhs/dimensional lands within 5
points of the trigger (decision 9's back-to-back re-measure was queued and stopped by the
ruling before it ran).

Peak kit self-test and its killed mutant: `peaks/selftest.sh <worktree>` after adding
`DRIP_TIMEOUT` (default 300): SELFTEST PASS, the median→min mutant KILLED; the `KIT_PY`
mutant copy gives SELFTEST FAIL (exit 1) as COMMANDS.md states.

Real-emit kit self-tests: `real-emit/selftest.sh <worktree>` on the final tree: SELFTEST PASS.
Checkers on the synthetic spanning emit (every-operation and extra configs, clean): corrupt,
export_all, pick_slice, visibility (+ negative control, + the SCD-2 closing-version sub-check),
orphan_keys (+ tamper), replay_snapshot, reconcile_count (clean 0, text/typed 0, every 4 rows,
extra 1 row), clean_absences, determinism, peaks — each PASS. Mutants, each KILLED: visibility
skipping `typo_value`; orphan_keys accepting any integer; replay_snapshot ignoring `r`;
reconcile_count comparing text; clean_absences skipping `r` (originals proved untouched by cmp).

Claim 2 (S5) on the published worlds: `gate --exclusive ./reconcile_count_all.sh <worktree>`
(2bfb1e6, one run, THP `always [madvise] never`): nhs, parent-child, retail,
ride-sharing-marketplace, ride-sharing, saas-billing, saas, security-logs, shipping — each
exit 0, shipped 0 rows, kit reference 0 rows; max peak 0.29 GiB, under 1 s each.

Published-world compare on the final tree (@92a49c5, 22 runs, each `gate --exclusive`, THP
`always [madvise] never`): 22/22 match, status 0. Wall vs 067f16e within +8.0% (retail/stream
2.25 → 2.43 s). Peak max 1.38 GiB (nhs/source). 20-50% band: nhs/dimensional peak 0.33 → 0.40
GiB (+21.2%; the per-row closing-version relation composed on every type-2 SCD table, clean
included: review Gate 7 finding 2). Base peaks fall (nhs -24%, ride-sharing-marketplace -42%).
Nothing over 50%.

Demos: phase 1-3 each twice on 92a49c5, exit 0, outputs byte-identical.

Citation check over every row: `cite_check.py` — 78 citations, 0 misses.

Vault findings resolved (slug → commit):
- `a-nulled-or-mutated-tracked-cell-is-hidden-by-every-mode-that-rebuilds-tracked-values-from-history`
  → 7b2fa66 (base, source state, tier-2 state, tier-1 snapshot and `r`), 3b65eba (streaming),
  1acf026 (SCD-2); the source event log stays `history`-only by the doc's Decision 8.
- `the-translated-reference-order-is-written-twice-in-the-truncated-presenter-derivations-and-in-the-edge-render-exporters` →
  7b2fa66 (`derivations/translated_order.py`, shared; `tests/derivations/test_translated_order.py`).
