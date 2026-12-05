# Doc 5 step-0 triage: streaming, the mixer and stream playback

This triage ran before Doc 5's `/arch-design`. Doc 5 covers:

- the streaming exporter and the mixer;
- the stream half of playback (`playback/stream.py`, `stream_render.py`), which
  is built on the streaming engine;
- the `stream` and `mixer` CLI tests;
- the Kafka CLI integration test;
- the stream recipes.

The branch `triage/doc5` (from 9a796ed) moved these areas' fixture builders onto
the declaration builder and removed the ledger entries that now pass. It then
classified every in-scope test that still fails and measured one streaming
export on the real emit. It changes nothing in `src/`.

## Result

| | Before | After |
|---|---|---|
| In-scope files under `--runxfail` | 478 passed, 370 failed, 6 errors | 766 passed, **88 failed** |
| Port ledger (whole tree) | 710 entries | 408 entries |
| In-scope ledger entries | 378 | 88 |
| `make check` (whole tree) | — | 6,644 passed, 404 xfailed, 18 skipped, 0 failed |

- Before the migration, 369 of the 376 in-scope failures and errors stopped at
  `write_emit(tables=...)`. The other 7 were stream recipes, which already run
  over the bed world.
- 302 ledgered tests now pass and are off the ledger.
  - 290 are in scope: streaming 182, playback stream 51, cli 55, Kafka 2.
  - 12 are outside it, freed by the shared playback data fixture: playback
    `test_events` (8) and `test_snapshot` (4).
- Every in-scope ledger entry that remains fails. No test that passed before
  the migration fails now: every failure in a whole-tree `--runxfail` run was
  already on the ledger.

**One remaining failure needs a change to `src/`.** `init --mode streaming`
writes a bare `properties:` for a type with no properties, so its own loader
refuses the proposal (cause 6). Every other failure is test-side data: names,
configs or expected values written for format 13.

## Fixture modules moved

Every builder now writes through one adapter,
`tests/exporters/streaming/_helpers.write_positional_emit`. Its docstring lists
the mapping rules. Each builder keeps its name, signature and positional rows; its
body becomes one adapter call. `_ddl` and `_membership_table_spec` are gone.

- `tests/playback/_data_fixtures.py` (`build_data_emit`). It serves the three
  stream-playback files and Doc 7's `test_events` and `test_snapshot`.
- `tests/exporters/streaming/_election_fixtures.py` (`build_election_emit`).
- The test-local builders in these files:
  - streaming: `test_engine`, `test_driver`, `test_change_scope`,
    `test_notice_sink`, `test_mixer`, `test_presentation`,
    `test_value_election_stream`, `test_init`
  - CLI: `test_cli_stream`, `test_cli_mixer`
  - integration: `kafka/test_kafka_cli`
- The 7 `test_init` tests that called the retired
  `_source_fixtures.build_source_test_emit` now import the ported
  `_source_emits` version (same signature).

## Decisions

1. **One adapter for every in-scope builder.** It names each positional row
   tuple by the caller's old column list and hands declarations plus named rows
   to `write_emit`. Reason: 29 builders share one shape (DDL from positional
   tuples, then a sidecar-only call). One adapter keeps every scenario's rows
   byte-for-byte and applies one mapping, so the remaining failures are
   comparable. The alternative was 29 hand rewrites to named rows.
2. **The same mapping rules as Doc 4's triage (its decision 1).**
   - Each old kind becomes a declared type with a `listed` origin.
   - A collection owned by `queue` becomes the engine kind `engine__queue`,
     collection `waiters`.
   - Any other owner becomes a unit-capacity type whose collection is
     `capacity__holders`. Its rows get one unit, none allocated, not retiring and
     no queue. A zero-row `engine__queue` is declared because `capacity__queue`
     references it.
   - The caller's element columns carry over verbatim.
3. **`join_index` and a member kind column's `references_kinds` are derived from
   the rows.**
   - `join_index` is dense per owner by `joined_sim_time`, with ties in the order
     written. This is the contract's join order.
   - `references_kinds` on a `member__<f>__kind` column is the distinct kinds its
     rows name. The schema now requires it; 46 tests got past the builder only
     with it.
   - Reason: both are shape implied by the scenario's own values, not new values.
     A column whose rows name no kind is left alone (cause 5).
4. **The adapter writes no creation seeds.** This follows Doc 4's derivation
   fixtures: `open_emit` runs no conformance check, and the scenarios' history
   rows are the data under test. Whether Doc 5 makes these emits conform is design
   item 6.
5. **The two Kafka CLI tests leave the ledger without a broker run.** Docker is
   not available in this WSL distro, so `make kafka-it` cannot run here.
   - Evidence: the same emit and config through the file sink give rc 0 and 3
     events in both formats, keyed by `record_id`. Debezium `source.lsn` rises
     1, 2, 3, and `ts_ms` is set.
   - Everything the two tests assert above the sink holds. The sink itself
     passes in `test_driver`'s Kafka tests and in the unledgered rig tests.
   - Leaving them ledgered would turn CI's Kafka job red if they pass, as the
     evidence says they will.
   - **CI's Kafka job on the pushed commit is the confirmation.**
6. **The four `test_demo_presets` entries stay on the ledger and move to
   section 5.** They need format-15 bundles under `docs/examples/<preset>/bundle`
   for the mixer's demo presets (nhs, retail, ride-sharing,
   ride-sharing-marketplace). Those bundles are gitignored, so the tests skip here
   and in CI. They belong to section 5's example configs, not to Doc 5's code.
7. **The mypy errors in test files are left alone.** They are in
   `test_mixer` (2), `test_presentation` (3), `test_value_election_stream` (6)
   and `kafka/_harness` (3). Every one is in a line the migration did not touch.
   `make check` type-checks `src` only. These are nits.

## Shapes that no longer exist (noted, not invented)

- **Author collections.** Tests name `queue.waiters`, `team.members`,
  `person.team`, `patient.team`, `crew.team`, `item.team`, `beta.members` and
  `person.waiters`. They now resolve to `engine__queue.waiters` or
  `<owner>.capacity__holders`. The configs and assertions are left for the port
  (cause 1).
- **Two collections on one owner.** No in-scope builder needed this. The adapter
  refuses it by name.
- **A stream auto-name collision between author collections.**
  `test_membership_underscore_ambiguity_collision` guarded init's comment for
  `membership__a_b__c` against `membership__a__b_c`. Authors can no longer name
  collections. Both owners now map to `capacity__holders`, so the two names can no
  longer collide (design item 4).
- **Sub-types.** The recipe `custom-stream-name` splits `staff` with
  `sub_types: [nurse]`. The bed world's `staff` carries a plain `prop__staff_type`
  instead (cause 3).
- **Table descriptions on a kind or collection.** The adapter passes none. Two
  init documentation tests read them (cause 4). `TypeDecl.description` exists,
  so this is a fixture extension.

## Remaining failures by root cause

| # | Cause | Count | Example | Where it raises or asserts | Kind |
|---|---|---|---|---|---|
| 1 | Configs and assertions name format-13 collections: `queue.waiters` (52), `person.team` (8), `person.waiters` (4), `patient.team` (3), `crew.team` (2), `team.members`, `item.team`, `beta.members` (1 each). Expected values (owner `q001`, kind `queue`, `patient_id`) follow from them. | 75: streaming 61 (`test_engine` 21, `test_driver` 18, `test_value_election_stream` 9, `test_presentation` 8, `test_election_stream` 4, `test_mixer` 1); stream recipes 6; playback stream 5; cli 3 | `test_engine.py::TestMembershipCrossTableMerge::test_open_interval_yields_join_only` | `exporters/streaming/engine.py:490` `ExportError` (has no `membership__queue__waiters` table); `reader/sidecar.py:1485` `TableNotFoundError`; `pytest.raises` regex mismatches in `test_driver.py:1553`–`:1665` and `test_engine.py:1734`; `test_cli_stream.py:1370`, `:1408`, `:1479` (rc 1) | mechanical (test-only); recipes need the bed-world mapping below |
| 2 | Tests expect the retired notice code `discriminator-value-unobserved`; streaming emits `predicate-value-outside-domain`. | 3 | `test_notice_sink.py::test_stream_export_emits_eager_pass_notices_twice` | `test_notice_sink.py:183`, `test_stream_render.py:549`, `test_stream_head.py:238` | mechanical |
| 3 | The recipe `custom-stream-name` uses `sub_types`. | 2 (config-load and run) | `test_stream_recipes.py::test_stream_recipe_config_loads[custom-stream-name]` | `config/loader.py:132` | mechanical; the `where` rewrite was checked and passes |
| 4 | Init documentation tests expect kind and collection descriptions the adapter does not pass. | 2 | `test_init.py::test_table_description_annotates_stream_stub` | `test_init.py:549`, `:573` | mechanical (fixture) |
| 5 | A zero-row membership table whose `member__owner__kind` column names no kind, so the schema's `references_kinds` cannot be derived. | 2 | `test_presentation.py::TestResolveMembershipOutputColumns::test_reference_field_renamed_in_place` | `_support/sidecar_builder.py:1209` | mechanical (declare the kinds) |
| 6 | **`init --mode streaming` writes a bare `properties:` (or `fields:`) when a type or collection has nothing to list.** The YAML value is null, and the loader refuses the init's own proposal. Format 15 makes this reachable: a type may have no author properties (the adapter's `engine__queue` here). It was reproduced on a one-type emit. | 2 | `test_init.py::test_documented_proposal_streams_clean` | `exporters/streaming/init.py:291` (`_write_properties_block`) and the membership alternative's `fields:` | **code port** (small) |
| 7 | Init tests over old collection names: `visit.team`, and the `a_b`/`a` collision. | 2 | `test_init.py::test_membership_underscore_ambiguity_collision` | `test_init.py:228`, `:286` | mechanical, plus design item 4 for the collision guard |

Total: 88 (75 + 3 + 2 + 2 + 2 + 2 + 2).

Nothing falls under these headings: a code path that reads a membership table by
a name it cannot find; a mixer defect (`test_cli_mixer` passes whole, and
`test_mixer` fails once, on cause 1); or a stream-playback defect (all 7 of its
failures are causes 1 and 2).

**The membership path works on format-15 collections.** Seven scratch configs
were run over the bed world with today's code: `engine__queue.waiters` (JSONL,
Debezium, kind vocabulary, identity only, two streams) and
`team.capacity__holders` with an owner `where`. Each ran and gave the expected
events. So cause 1 is renaming, not a code defect hiding behind the names.

## Forward constraints

- **Contract columns await the streaming port** (`streaming.md`). No failing test
  exposes them, but the real emit shows what they cost.
  - security-logs' `init` proposal publishes 22 engine-written lifecycle columns
    (`state__<L>` / `run__<L>`, 11 lifecycles) on `host`, beside 14 author
    properties.
  - It omits 11 `entered__<L>` columns as `slice_only`, with one notice each.
  - The `host` stream is 756,968 events and drives the memory number below.
  - Dimensional's `init` omits lifecycle columns from its `dim_<T>` stubs (Doc 2,
    Decision 25). Streaming's `init` proposes them.
  - Widening `where` to `origin` and `ref_kind__<name>` is still open. No test
    exercises it.
  - Design items 1 and 2.
- **The any-kind pair and the kind-column skip** (`streaming.md`, Decision 25 of
  the source-and-base sprint 1). The skip holds: on the real emit,
  `engine__decision.subject` publishes the 64-hex id under `subject`, with no
  kind. No test fails on it. How a stream presents the kind is design item 3.
- **Membership tables located by name** (`routing.py:100`). Confirmed, and
  wider than the constraint says. `engine.py:486` and `init.py:189`, `:396` also
  compose `membership__<owner>__<property>`.
  - The composed name is correct for `engine__queue.waiters`, and the contract
    allows composing (Doc 4 triage).
  - The port moves all four sites onto `Sidecar.membership_table`.
  - Every cause-1 failure is raised at `engine.py:490`, the error branch of the
    `engine.py:486` site.
  - Design item 4.
- **The eight ledgered stream-recipe tests over the bed world.** Confirmed: 6 run
  tests fail on cause 1 and 2 fail on cause 3. The scratch rewrites below all
  run on today's code. What each teaches is design item 5.
- **The row-state-events seedless emits**
  (`tests/derivations/test_row_state_events.py`). Still current: 53 tests pass on
  two seedless builders (`_write_oracle_emit`, `wide_emit`). No failure is tied
  to it. Every emit the adapter writes is seedless too (decision 4). Design
  item 6.
- **The out-of-domain predicate notice rule.** It holds. Streaming's eager pass
  emits `predicate-value-outside-domain` as a notice, and no stream path refuses
  an out-of-domain element. The only failures are three tests that expect the old
  code name (cause 2).
- **Playback's stream half** (`playback.md`). None of its forward constraints
  touches `stream.py` or `stream_render.py`. The any-kind pair and the snapshot
  constraints are Doc 7's.

## The stream recipes over the bed world

Each rewrite was run as a scratch config. The rewrites are not committed.

| Recipe | Rewrite | What the run gave |
|---|---|---|
| `custom-stream-name` | `sub_types: [nurse]` → `where: {staff_type: nurse}` (and `physician`) | s001 Nora Vega and s002 Owen Reed, 1 event each: the current expect file unchanged |
| `membership-events` | `{kind: engine__queue, property: waiters}`, fields `[subject, priority]` | 3 events on owner `q002` (not `q001`), kind `engine__queue`, `subject_kind`/`subject_id` (not `patient_id`) |
| `debezium-membership-events` | as above, stream `engine__queue__waiters` | `source.table` is `engine__queue__waiters`; `ts_ms` is 1704153600000, then 1704240000000 twice |
| `kind-vocabulary` | `kind_labels: {engine__queue: station, patient: person}`, `kind_label: triage_desk` | the label beats the kind; `subject_kind: person` |
| `membership-identity-only` | engine queue waiters, `fields: []` | 3 events, `after.record_id: q002` only |
| `membership-owner-where` | `{kind: team, property: capacity__holders}`, fields `[claim]`, `where: {name: Alpha}` | 1 join, t001, `claim: lead` |
| `multi-membership-streams` | `queue.waiters` → engine queue waiters; `patient.visits` → `{kind: bed, property: capacity__holders}`, fields `[claim, subject]` | 5 events, not 4: the bed stay joins at 2·DAY (seq 2) and leaves at 3·DAY (seq 5) |

## Measurement (security-logs at composite 5f64ab82)

The emit has `history` 903,617 rows; `records__engine__decision` 438,499;
`membership__engine__decision__bindings` 325,939;
`membership__host__roles__bound` 325,792. It has 121 hosts. Every run used the
default thread cap and `gate --exclusive`.

| Run | Peak RSS | Wall | Output |
|---|---|---|---|
| `init --mode streaming` | 0.10 GB | 0.3 s | 6 kind streams (`account`, `engine__decision`, `engine__pairing`, `fw_rule`, `host`, `server`) and a commented membership alternative |
| `stream --fmt jsonl --sink file --fast` on that proposal | **4.22 GB (4,219,924 kB)** | 24 s | 1,195,644 events, 1.0 GB of JSONL |
| the `host` stream alone | **4.41 GB** | 18 s | 756,968 events, 850 MB |
| the `engine__decision` stream alone | 1.10 GB | 5 s | 438,499 events |

**The streaming export breaches the 4 GB bound on the init proposal, and the
`host` stream alone breaches it.**

- The engine materializes each stream's whole fold as Python tuples with
  `emit.query` (`fetchall`) at `engine.py:1366` (kind streams) and `:1505`
  (membership streams).
- It then merges all the streams in Python.
- The `host` fold is 756,968 rows by 36 published columns, 22 of them lifecycle
  columns that are mostly NULL.
- The stream half of playback and the mixer read through the same engine.

This is design item 1. The init proposal's width (design item 2) multiplies it.

## The Kafka rig

`make kafka-it` cannot run in this environment: Docker is not available in the
WSL distro. Decision 5 records the evidence for the two Kafka CLI tests. CI's
`kafka` job (`.github/workflows/ci.yml:46`) runs the rig on the pushed commit.

## What the design must decide (`/arch-design` starts here)

1. **Bounded memory in the streaming engine.**
   - Today each stream's fold is fetched whole and merged in Python.
   - The design chooses one of:
     - per-stream cursors (one DuckDB cursor each) merged k-way on the global
       order (§ Cross-stream merge and global `seq`);
     - one union that DuckDB orders, fetched in batches.
   - Either must keep `seq`, the interleave rules and Debezium `lsn` identical.
   - It covers the stream half of playback (head, seek, render) and the mixer's
     seed run, which read through the same engine.
   - Real-emit check before the fold: security-logs' init proposal under 4 GB.
     Re-measure the `host` stream alone.
2. **Engine-written columns in streams** (forward constraint 1).
   - Does streaming's `init` propose lifecycle `state__<L>` / `run__<L>` columns,
     as now, or omit them as dimensional's does (Decision 25)?
   - Do capacity, booking and parent-link columns stay ordinary payload?
   - Does `where` widen to `origin` and `ref_kind__<name>`?
3. **The any-kind pair** (forward constraint 2). Does a stream publish the kind
   column, project it away (today's skip), or present the pair some other way?
   Real case: `engine__decision.subject`.
4. **Membership tables through the reader's locator.**
   - Move `routing.py:100`, `engine.py:486` and `init.py:189`, `:396` onto
     `Sidecar.membership_table`.
   - Decide whether init's stream auto-name collision guard survives. With
     engine-named collections a collision may be unreachable. If so, delete the
     guard and its test.
5. **The stream recipes.** Rewrite the seven recipes over `engine__queue.waiters`,
   `bed.capacity__holders` and `team.capacity__holders` (the table above), and
   decide what each teaches. For example, `kind-vocabulary` relabelling the engine
   kind is a better story than relabelling `queue` was.
6. **Conformant fixtures.**
   - Rebuild the row-state-events emits with creation seeds written as scenario
     data (forward constraint 5).
   - Decide whether the streaming adapter writes seeds and runs
     `assert_conformant`. Doc 4 left its derivation fixtures non-conformant.

## Estimate

| Work | Kind | Cut |
|---|---|---|
| Bounded-memory engine merge, with an identical-output test first (rebuild before change), and the real-emit re-measure (design item 1) | code port, the main risk | 3.0 h |
| Engine-written columns and init proposal, `where` widening (design item 2) | code port with design | 1.25 h |
| The any-kind pair presentation (design item 3) | code port with design | 0.75 h |
| Membership locator at four sites; the collision guard; init's empty-list defect (design item 4, cause 6) | code port | 1.0 h |
| Rewrite the 69 non-recipe cause-1 tests to the remapped collections; causes 2, 4, 5 and 7 | mechanical | 2.5 h |
| The seven stream recipes and expects (design item 5, causes 1 and 3) | mechanical with a small design choice | 1.0 h |
| Seeded row-state-events emits, and seeds in the adapter if chosen (design item 6) | mechanical | 1.0 h |
| **Total cut** | | **10.5 h** |

- Sprint hours: 10.5 × 0.8 ≈ **8.4 h**. With the usual +25% after the real-emit
  check, **about 10.5 h**.
- Active wall time at 1.6–1.9×: **about 13–16 h.**
- This sits inside the midpoint forecast (8–10 h sprint, 13–17 h wall).
  Memory (design item 1) is the main risk. Without it, the remainder is about
  6 h of mostly mechanical work.
- The remaining 408 ledger entries:
  - Doc 5: 88;
  - Doc 6, corrupters: 152 (corrupters 91, `test_cli_corrupt` 6, corrupt recipes
    54, `test_corrupt_source` 1);
  - Doc 7, playback: 163;
  - section 5: demo presets 4 and datasets 1.

## Split

**Do not split Doc 5 into streaming + mixer and stream playback.**

- The stream half of playback has 7 failures left, all test-side (5 on cause 1,
  2 on cause 2).
- The mixer has 1, on cause 1.
- Both read through the streaming engine, so design item 1 changes them with
  streaming. Splitting would put one engine change in two docs.

Run Doc 5 as one doc with three sprints:

1. **Bounded-memory engine:** design item 1. Its tests are already green, so the
   identical-output test goes first. Then the real-emit check.
2. **Format-15 presentation:** design items 2–4 and cause 6.
3. **Tests and recipes:** design items 5 and 6, and causes 1–5 and 7.
