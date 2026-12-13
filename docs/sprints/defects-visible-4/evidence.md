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

| Claim part | Deciding test | Mutant | Failing assertion |
|---|---|---|---|

Phase-end compare (match / wall vs a0af07f / peak):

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
