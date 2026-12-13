# defects-visible-4 evidence: claim → test → mutant

Each phase rewrites its own section as it goes (written during the phase, not after).
One row per claim part: the deciding test as `file:line` (the line of the `def`,
checked against the file at commit time), the mutant (what it restores or breaks,
where), and the assertion that failed under it. A mutant is run on a copy, restored,
and the restore proved with `cmp`. An equivalent mutant is named as such with its
reason. A sprint-end edit to a test file re-runs the citation check over every row.

Claims: the doc's numbering (`docs/architecture/pending/defects-visible-in-every-mode.md`
§ Claims); "V…" rows are the scheduled vault findings (spec § Sprint decisions 8, 9,
12 and the coverage items).

## Phase 1: The ranked carry and the two folds

Every mutant below was applied to the named src file, the deciding test run under
`timeout 300`, and the file restored from a saved copy; `cmp` of copy and restored
file exited 0 every time (17 runs of 13 distinct mutants).

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|
| Carry: probe at (t, j) carries tie-order row min(j, n); NULL rank the winner; a one-row property its row at every rank | `tests/derivations/test_tie_expansion.py:246` `test_carry_reads_tie_order_row_min_j_n` | exclusive bound: `properties.py` `build_tracked_carry_sql` window `ORDER BY …, "_tie" ASC NULLS LAST, "_probe" DESC` (probe before history at its rank) | `{1: ('s', 'g0')} != {1: (None, 'g1')}`, `{2: (None, 'g1')} != {2: ('b', 'g1')}` |
| Carry: tie order is values DESC | same test, `:246` | `properties.py` history tie rank `ORDER BY CAST("value" AS VARCHAR) ASC NULLS FIRST` | `{None: ('b', 'g1')} != {None: ('a', 'g1')}`, `{2: ('a', 'g1')} != {2: ('b', 'g1')}` |
| Carry: a NULL probe rank sorts after every history row at its instant | same test, `:246` | `properties.py` window `"_tie" ASC NULLS FIRST` | `{None: ('s', 'g0')} != {None: ('a', 'g1')}` |
| Claim 12 (fold): o01 collide gives two `u` at 30, `dispatched` (tie 1) then `delivered` (tie 2); last after-image equals `build_state_at_sql` just after 30 | `tests/derivations/test_tie_expansion.py:265` `test_collide_gives_two_updates_in_tie_order` | today's one event per instant: `properties.py` `build_tie_counts_sql` `CAST(1 AS BIGINT) AS "tie_count"` | `[('u', 1, 'delivered')] == [('u', 1, 'dispatched'), ('u', 2, 'delivered')]`: right contains one more item |
| Claim 12 (change scope only, Decision 19): o03 `run__fulfilment` tie adds no event under scope `{state__fulfilment}`, projected or not; projected run carries winner `0` | `tests/derivations/test_tie_expansion.py:297` `test_tie_outside_the_change_scope_adds_no_event` | k over projection ∪ change scope: `row_state_events.py` `build_tie_counts_sql(fork_path, kind, sorted({*change_tracked_props, *after_image_tracked_props}))` | `[state+run]`: `('u', 2, 20) != ('u', 1, 50)`, left contains one more item (`[state]` passes, as it must) |
| Creation instant: `c` tie 1, `u` 2..k (o01 `placed`→`dispatched` per § Mechanism 2's tie order, orchestrator ruling 1; o03 NULL→`placed`; k01 `member`→`gold`) | `tests/derivations/test_tie_expansion.py:355` `test_tie_at_creation_is_c_then_u` | `u` only strictly after creation: `row_state_events.py` `_build_events_cte` `WHERE "i"."sim_time" > "r"."created_sim_time"` | all 3 params: right contains one more item `('u', 2, 'dispatched')` / `('u', 2, 'placed')` / `('u', 2, 'gold')` |
| Creation instant: NULLs first in the tie order | same test, `:355` | NULLs ranked last: `properties.py` tie rank `DESC NULLS LAST` | `[o03-null-placed]`: `('c', 1, 'placed') != ('c', 1, None)` |
| Claim 13 (fold): o02's doubled `dispatched@30` gives two `u` at 30 with equal after-images | `tests/derivations/test_tie_expansion.py:377` `test_exact_duplicate_tick_gives_two_equal_updates` | tie rank by `dense_rank`: **equivalent for this test** (k is `count(*)` in `build_tie_counts_sql`, not the rank, so two events remain, and both read `dispatched` either way); killed by the next row | survived (1 passed) |
| Claim 13 inside a tie: `dispatched, dispatched, delivered` at 30 plays three `u`, each copy its own sub-event | `tests/derivations/test_tie_expansion.py:402` `test_duplicate_inside_a_collide_plays_each_copy` | `properties.py` history tie rank `dense_rank() OVER (…)` (exact rows share a rank) | `('u', 2, 'delivered') != ('u', 2, 'dispatched')` |
| Claim 14 (fold order): copied o01 plus collide, ordered rows at 30 read copy 1 ties 1, 2 then copy 2 ties 1, 2 | `tests/derivations/test_tie_expansion.py:427` `test_copies_play_their_sub_events_contiguously` | `row_state_events.py` fold ORDER BY `… "record_id", "tie_ordinal", "row_ordinal", "tie_ordinal"` (tie before row_ordinal) | `(2, 1, 'dispatched') != (1, 2, 'delivered')` at index 1 |
| Versions: o01 collide gives `(30, 30, 1, dispatched)`, `(30, NULL, 2, delivered)`; a two-property instant (5) with one row each stays one boundary | `tests/derivations/test_tie_expansion.py:472` `test_collide_gives_a_zero_length_version` | boundaries deduplicated on (record_id, sim_time): `versioned_intervals.py` `_build_versioned_cte` `generate_series(CAST(1 AS BIGINT), CAST(1 AS BIGINT))` | `(30, None, 1, 'dispatched') != (30, 30, 1, 'dispatched')`, right contains one more item |
| Versions: version j < k read at tie rank j | same test, `:472` | every version at NULL rank: `versioned_intervals.py` probe rank `CAST(NULL AS BIGINT)` | `(30, 30, 1, 'delivered') != (30, 30, 1, 'dispatched')` |
| Versions: an exact duplicate adds a zero-length version of the same value | `tests/derivations/test_tie_expansion.py:484` `test_duplicate_tick_gives_a_zero_length_version_of_the_same_value`; also `tests/derivations/test_versioned_intervals.py:558` (flip below) | one event per instant (`build_tie_counts_sql` `CAST(1 AS BIGINT) AS "tie_count"`), run on the flip | `('r1', 20, None, 1, 'b', None) != ('r1', 20, 20, 1, 'b', None)` (both params) |
| Claim 2, S4: spanning and its rejoin variant, every fold row (every kind, full scope) and version (every kind, all tracked) has tie_ordinal 1 | `tests/derivations/test_tie_expansion.py:503` `test_conformant_rows_are_all_tie_ordinal_one` | tie count over all properties' rows: `properties.py` `build_tie_counts_sql` inner `GROUP BY "record_id", "sim_time"` | `[clean]` and `[rejoin]`: `assert {1, 2, 3} == {1}` |
| Claim 2, S4 on the fold-identity worlds (ruling 2: goldens unchanged; every row tie_ordinal 1, the rest equals the golden) | `tests/derivations/test_fold_identity.py:244` `test_fold_output_matches_golden`, `:264` `test_fold_with_row_ordinal_is_golden_plus_ordinal_one` | same mutant (`GROUP BY "record_id", "sim_time"`), run on `[spanning-order-full]` | both: `assert {1, 2} <= {1}` |
| Flip (§ Mechanism 2, tie order): `TestSameInstantTies` (3) asserts sub-events in tie order instead of one least-value event | `tests/derivations/test_row_state_events.py:1704`, `:1720`, `:1734` (class `:1692`) | one event per instant (`build_tie_counts_sql` `CAST(1 AS BIGINT)`) | `(5, 'a') != (5, 'b')`; `(5, 'x') != (5, None)`; `(6, None) != (5, None)` — each right contains one more item |
| Flip (§ Mechanism 2, Versions): `TestDuplicateRows::test_duplicate_history_row_adds_a_zero_length_version` (2 params; was `…_adds_no_version`) | `tests/derivations/test_versioned_intervals.py:558` | one event per instant (as above) | `('r1', 20, None, 1, 'b', None) != ('r1', 20, 20, 1, 'b', None)` |
| Flip: fold SQL goldens re-captured through `_support.golden` (`FORGE_REGENERATE_GOLDENS=1`); only the 15 `row_state_events__*.sql` changed (7 recipe, 8 spanning), every `state_at__*` and `membership_events__*` byte-identical to HEAD (scratch structural checker: PASS; planted one byte on a copy of `spanning/state_at__order.sql`: FAIL, exit 1, `non-row_state_events files changed: ['state_at__order.sql']`) | `tests/derivations/test_fold_sql_golden.py:124` `test_fold_texts_match_golden` | `row_state_events.py` ORDER BY tie before row_ordinal | `row_state_events__courier.sql differs from golden …` (`[spanning]`), `row_state_events__admission.sql …` (`[recipe]`) |
| Flip: unordered fold texts equal the re-captured golden minus its ORDER BY | `tests/derivations/test_fold_sql_golden.py:145` `test_unordered_fold_texts_drop_the_golden_order_by` | one event per instant (`build_tie_counts_sql` `CAST(1 AS BIGINT)`; the ORDER BY mutant is equivalent here by design, the test strips it) | `AssertionError: row_state_events__courier.sql` (text diff at `max("_rows") AS "tie_count"`) |
| Flip (sprint decision 6; doc Decision 12): profile guard — spine ordinal window 0 rows on the clean bed world and the wide emit, 2 on the `t001` copy; the tie-rank window reads exactly the change scope's tracked history rows; no other `ROW_NUMBER` window | `tests/derivations/test_fold_row_grain.py:272` `test_ordinal_window_reads_only_repeated_rows` | ordinal window over every records row: `row_state_events.py` `_build_rows_cte` returns the `row_number()` arm without its repeated-rows filter | `clean`: `assert [2, 2, 2] == [0, 0, 0]` |
| `VERSIONED_INTERVAL_COLUMNS` is four columns | `tests/derivations/test_versioned_intervals.py:386` `test_versioned_interval_columns_constant` | none run: a constant pin (the positional updates in `test_row_state_events.py` / `test_versioned_intervals.py` read their indices from the constants) | — |

Phase-end compare (match / wall vs a0af07f / peak): run on the P1 working tree (header reads @3c01334: the compare ran before the phase commit), 2026-12-12 23:56, THP `always [madvise] never`. 22/22 `match`, exit 0. Wall: every run within +8% of a0af07f (largest security-logs/source 10.17 -> 10.95 s, +7.7%). Peak: max 1.32 GiB (nhs/source); one run in the 20-50% band, saas-billing/dimensional 1.04 -> 1.29 GiB (+24%), inside that export's single-run range on unchanged code (1.04-1.31 GiB over the five earlier compares and captures), so noise, not a P1 cost. Gate: `gate make check` exit 0, 9574 passed / 14 skipped, 31.0 min.

## Phase 2: Event outputs: source log, streaming, tier-1 playback

### Ties (author step 1)

Mutant protocol: edit the src file, run the deciding test under `timeout 300`, restore from a saved copy, `cmp` exit 0 (every row below: RESTORE cmp exit 0). Runner: /tmp/claude-1000/s/101672418057/scratchpad/mut.py.

Adversarial order: on the spanning fixture every stage hands sub-events on already in tie order, so the order mutants survive a plain result test. The tie-order tests are parametrized `[as_built, ties_reversed]`; `ties_reversed` patches the consumer's `build_row_state_events_sql` with `tests/_support/fold_order.py::ties_reversed_fold` (and, in the source log, each records arm with `reversed_arm`), so only an order that names `tie_ordinal` survives.

| Claim part | Deciding test (file:line of def) | Mutant (what, where) | Failing assertion |
|---|---|---|---|
| Claim 12 source: LAG pairs sub-events in tie order | tests/exporters/source/test_same_instant_ties.py:165 `test_collide_renders_two_updates_in_tie_order[ties_reversed]` | `_build_records_arm_sql` LAG `ORDER BY event_sim_time, event_class` without `tie_ordinal` (src/fabulexa_forge/exporters/source/events.py) | `At index 0 diff: {'state__fulfilment': ['delivered', 'dispatched']} != {'state__fulfilment': ['placed', 'dispatched']}` |
| Claim 12 source: id key numbers sub-events in tie order | same test `[ties_reversed]` | `_order_fields` = row ordinal only (no `\|\| _ordinal_sort_text(tie_ordinal)`), events.py records arm | `At index 0 diff: {'state__fulfilment': ['dispatched', 'delivered']} != {'state__fulfilment': ['placed', 'dispatched']}` |
| Claim 13 source: empty update renders `{}` with its own id | tests/exporters/source/test_same_instant_ties.py:180 `test_duplicate_renders_an_empty_update_with_its_own_id` | `WHERE NOT (_event = 'update' AND _changes = '{}')` restored on the records arm's return | `Right contains one more item: {}` |
| Source drip: windowed log = one-shot, ids included | tests/exporters/source/test_same_instant_ties.py:204 `test_drip_log_equals_the_one_shot_log[ties_reversed]` | window log ordered without `tie_ordinal` — the shared `_build_numbered_log_sql` id key (same edit as the id-key row; the drip and one-shot share the builder, so both mis-number alike and `drip == one_shot` holds; the tie-order assertion on the drip kills it) | `At index 0 diff: {'state__fulfilment': ['dispatched', 'delivered']} != {'state__fulfilment': ['placed', 'dispatched']}` |
| Claim 12 streaming: stream order ends in tie_ordinal | tests/exporters/streaming/test_same_instant_ties.py:155 `test_collide_streams_two_updates_in_tie_order[ties_reversed]` | `_stream_order_by_sql` "tie" branch appends nothing (src/fabulexa_forge/exporters/streaming/engine.py) | `assert ['delivered', 'dispatched'] == ['dispatched', 'delivered']` |
| Claim 12 streaming: no ordinal reaches an after-image | tests/exporters/streaming/test_same_instant_ties.py:199 `test_no_raw_after_image_carries_an_ordinal` | `_FOLD_AFTER_IMAGE_START = 4` (engine.py) | `Extra items in the left set: 'tie_ordinal'` |
| (equivalent at the published surface) | tests/exporters/streaming/test_same_instant_ties.py:169 `test_no_line_or_schema_carries_an_ordinal[jsonl/debezium]` | `_FOLD_AFTER_IMAGE_START = 4` | survives (2 passed): EQUIVALENT at every JSONL line and Debezium schema — `_apply_output_columns` re-keys the raw after-image to the resolved output entries only, so the leaked raw `tie_ordinal` entry is dropped before publishing. Killed by `test_no_raw_after_image_carries_an_ordinal` (row above), which spies the raw after-image before re-keying. |
| Claim 14 streaming: copies contiguous | tests/exporters/streaming/test_same_instant_ties.py:249 `test_copies_stream_contiguously` | copy tail `(copy_rank, tie_ordinal)` without `row_ordinal` (engine.py `_stream_order_by_sql`) | `At index 1 diff: 'dispatched' != 'delivered'` |
| Claim 12 tier 1: order ends in tie_ordinal; last after-image = snapshot(30) | tests/playback/test_same_instant_ties.py:107 `test_collide_plays_two_updates_agreeing_with_the_snapshot[ties_reversed]` | `_RECORD_ORDER = (*_ATOM_ORDER_PREFIX,)` (src/fabulexa_forge/playback/events.py) | `assert ['delivered', 'dispatched'] == ['dispatched', 'delivered']` |
| Claim 14 tier 1: copies contiguous | tests/playback/test_same_instant_ties.py:143 `test_copies_play_contiguously` | `_COPY_RANKED_ORDER` without `row_ordinal` (playback/events.py) | `At index 1 diff: 'dispatched' != 'delivered'` |
| Seek and bounded heads: same seq as the whole play | tests/playback/test_same_instant_ties.py:153 `test_bounded_heads_keep_the_whole_play_seq[copy_then_collide_o01]` | count fold given the projection (`frozenset()`) as change scope (playback/events.py `_record_atom_read` `count_fold`) | `AssertionError: 31 … PlaybackEvent(seq=5, … o03 …) != PlaybackEvent(seq=10, … o03 …)` |
| Copy-ranked relation ends `row_ordinal, copy_rank` | tests/derivations/test_fold_keywords.py:419 `test_copy_ranked_fold_carries_and_ranks_identity` | `SELECT "_fold".* EXCLUDE ("row_ordinal"), "_rank"."copy_rank"` restored (src/fabulexa_forge/derivations/row_state_events.py) | `At index 11 diff: 'copy_rank' != 'row_ordinal'` |

Streaming seek / bounded head (tests/exporters/streaming/test_same_instant_ties.py:270 `test_bounded_heads_and_seek_keep_the_whole_play_seq`) has no count fold to mutate: the streaming engine stamps `seq` by reading from the tape's start and skipping rows before `start`. The named count-fold mutant lives in tier 1 and is killed by the tier-1 bounded-head row above.

Flipped pinned tests (orchestrator ruling 1), each with its one-line reason comment:
- tests/exporters/base/test_renders.py:289 `test_ordered_by_created_sim_time_record_id_over_raw_ns` — raw key then every output column ASC NULLS FIRST (spec sprint decision 8).
- tests/exporters/source/test_events_render.py:617 `TestEventLogId::test_empty_update_takes_its_own_id_density_holds` (renamed from `test_suppressed_update_consumes_no_id_density_holds`; the old name asserted the removed suppression) — doc Decision 13 / spec decision 7.
- tests/exporters/streaming/test_bounded_engine.py:596 `test_conditional_copy_order_equals_unconditional_copy_order[recipe, staff_repeat]` — order ends (copy_rank, row_ordinal, tie_ordinal) (spec decision 4).
- tests/derivations/test_fold_keywords.py:419 — columns end row_ordinal, copy_rank.

### Scheduled vault items (author step 2)

| Item | Deciding test (file:line of `def`) | Mutant | Failing assertion (under mutant) | Restore |
|---|---|---|---|---|
| Copy order, source (decision 8) | tests/exporters/source/test_corrupted_bundle.py:515 `test_copies_export_identically_whatever_the_physical_order[typo]` | `_sql.py` `records_render_order_by_sql` returns ` ORDER BY {created_sim_time}, {record_id}` alone | `assert {'team.csv'} == set()` (`[exact]` passes: its copies are byte-equal) | `cp` saved copy; `cmp` exit 0 |
| Copy order, base (decision 8) | tests/exporters/base/test_duplicate_rows.py:195 `test_copies_export_identically_whatever_the_physical_order[typo]` | same mutant, same run | `assert {'team.csv'} == set()` | same run's restore; `cmp` exit 0 |
| created_after_reference (decision 12) | tests/corrupters/operations/test_mispoint_reference.py:1391 `test_constrained_spanning_order_references_select_nothing[1,2,3]` (positive half: :1406 `test_constrained_spanning_mispoints_each_eligible_cell_once`, 9 cases) | `mispoint_reference.py` `resolve_reference_write_anchor` records branch returns `_row_sim_time(row, "created_sim_time")` (and `created_sim_time` added to `_LIFECYCLE_COLUMNS` so the row carries it) | `assert [('point_in_time_dangling_reference', ..., ('record_id', 'o01'))] == []`, all three seeds | `cp` saved copy; `cmp` exit 0 |
| source/renders.py junction where-no-row | tests/exporters/source/test_renders.py:366 `test_junction_where_matching_no_row_has_no_unrenderable_site` | `renders.py` `build_junction_unrenderable_sites`: `if table.where_matches_no_row: return ()` deleted | `assert (UnrenderableSite(table='holders', column='holder_id', ...),) == ()` | `cp` saved copy; `cmp` exit 0 |

Non-vacuity of the reversed twin: tests/_support/test_copy_order.py `test_twin_reverses_every_records_table` (every records__* table's physical rows are the bundle's reversed; records__team holds two t001 rows).
Mutants: 3 run, 3 killed, 0 equivalent. No src change.

Phase-end compare (match / wall vs a0af07f / peak): run on the P2 working tree (header reads @45224ad: the compare ran before the phase commit), 2026-12-13 01:27, THP `always [madvise] never`. 22/22 `match`, exit 0. Wall: every run within +7.7% of a0af07f (largest retail/stream 2.08 -> 2.24 s). Peak: max 1.30 GiB (nhs/source). One run in the 20-50% band: security-logs/base 0.75 -> 1.07 GiB (+43%); two more runs under `gate --exclusive` gave 0.94 and 0.97, median of three 0.97 GiB (+29%), against 0.74-0.82 GiB over seven earlier runs on four trees; wall flat (13.4-13.8 s). Named, not fixed (under the 50% bound): the likely cause is the base records render's total ORDER BY (sprint decision 8); reported to control as a new finding. Gate: `gate make check` exit 0, 9616 passed / 14 skipped, 31.3 min.

## Phase 3: Versions in dimensional

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Phase-end compare (match / wall vs a0af07f / peak):

## Sprint end

Decision 12's peaks (start b683357, end tree; security-logs dimensional also 9bf4ee2;
median of three each, THP):

| World / export | Start median | End median | Change | Trigger |
|---|---|---|---|---|

Kit self-test and its killed mutant:

Published-world compare on the final tree:

Vault findings resolved (slug → commit):
