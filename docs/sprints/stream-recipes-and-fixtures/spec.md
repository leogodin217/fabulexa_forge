# Sprint: stream-recipes-and-fixtures

Doc 5 sprint 3 of 3 (`docs/sprints/streaming-mixer-and-stream-playback-cut.md`, row 3).
Design: `docs/architecture/pending/streaming-mixer-and-stream-playback.md` ("the doc"),
Decisions 20, 22, 23 and 24 and claims 35–38; the real-emit check (claims 40–48) is
control's, after this sprint, on the kit phase 4 writes. Parent `base-format-15` at
`40ed487` (tag `base-format-15-20`).

## Purpose

The stream recipes teach format 15's bed world, the row-state-events tests run on
conformant emits, the mixer's `--consumer` setup stops re-reading the tape to find its
empty topics, and control receives a self-tested kit for the real-emit check. An author
reading `examples/recipes/streaming/` learns membership streams on the collections a
real emit carries (`engine__queue.waiters`, `<type>.capacity__holders`, member pair
`subject_kind` / `subject_id`), under domain topic names.

## Scope

**Capabilities touched:**
- streaming recipes: the seven ledgered recipes rewritten for the bed world (Decision 20);
  a corpus guard for Claim 36.
- streaming engine / mixer CLI: `streams_with_events`, the per-stream existence query
  behind `--consumer`'s gating set (sprint 1 finding F4).
- derivations tests: `test_row_state_events.py` on conformant emits (Decision 22).
- port ledger: the 8 in-scope `recipes` entries removed (Claim 38's last part).
- real-emit kit (outside the repo): the check's configs, scripts and `COMMANDS.md`, each
  script self-tested on a synthetic emit with a killed mutant.

**Not included:** the real-emit check's runs (control's); the fold (follows the check;
notes in `~/.claude/handoffs/streaming-mixer-and-stream-playback/for-fold/`); the four
`test_demo_presets` entries (section 5), playback's Doc 7 entries and the corrupt
entries (Doc 6), which stay ledgered (Decision 23); the point-in-time tests'
seedless emits on the same builder (`test_state_at.py`, `test_state_at_end.py`: Doc 7);
`docs/recipes/README.md`'s rows for the seven recipes (the fold; for-fold note 2).
No new recipe for the any-kind pair (the doc, Decision 21).

## Breaking Changes

- **Seven stream recipes change their streams, topics and output columns** (author-facing
  examples, not an API). Listed at the end of this spec's report and in Decision 2's
  table. Format-13 configs of these recipes no longer run on format-15 emits today; the
  rewrite makes them run, it breaks nothing that works.
- `_nonempty_mixer_topics` (`src/fabulexa_forge/cli.py`, private) keeps its signature and
  its answer; it no longer iterates the engine.

## Decisions

Recorded per RULES § Deciding: options, why the others lost, what would change the call.

1. **F4: `--consumer`'s gating set comes from one existence statement per stream, in the
   engine.** `streams_with_events` runs, per declared stream, `SELECT EXISTS (SELECT 1
   FROM (<the stream's fold, ordered=False>) WHERE <its selection predicates>)` through
   `Emit.query`: the same fold and selection its events are read from, built by the one
   per-stream builder the event path uses, without the render list or the ORDER BY. No
   event row reaches Python; nothing is sorted. `_nonempty_mixer_topics` filters the
   topic set by its answer. Options: (a) this; (b) a spine-only existence query (any
   selected record, any selected interval): cheaper on an empty stream, but a second
   definition of "this stream has an event" that must track the fold (a `c` per
   selected record today; any future bound or filter would have to be repeated there);
   (c) keep the Python pass but stop each stream after its first batch: still pulls up to
   a batch per stream into Python and renders it, and keeps the cursor dance; (d) let the
   consumer learn its topics as the feed fills: changes the consumer's contract (its
   gating set is fixed at setup, `seed_consumer_run(nonempty_topics=…)`). (a) is the only
   option where the answer is asked of the query that defines it and costs no Python
   memory. *Would change the call:* the real-emit check measuring the existence pass on a
   real emit's empty declared topic at more than a fifth of that config's own stream run
   (time or peak); then (b), with a test that it agrees with (a) on every golden scenario.
2. **The seven recipes are Decision 20's table, verified on today's code.** Each config
   below was streamed over the bed world at `40ed487` in planning; every count, order and
   value in the doc's table held (the Debezium `ts_ms` 1704153600000, 1704240000000 twice;
   `source.table` `engine__queue__waiters`; `kind-vocabulary`'s interleave
   `admissions_desk` first at each instant; `south_ward_beds` an empty file). What a
   student learns from each:

   | Recipe | Streams | What it teaches |
   |---|---|---|
   | `custom-stream-name` | `cdc.nurse`, `cdc.physician` over `staff`, `where: {prop__staff_type: nurse}` / `physician`, `properties: [name]` | A topic is the author's `name`, verbatim; one kind feeds several named streams, split by `where` (replaces the retired sub-type split) |
   | `membership-events` | `bed_waits` over `engine__queue.waiters`, `fields: [subject, priority]` | The waiting line as an append-only join/leave log keyed by its queue; the member is the `subject_kind` / `subject_id` pair; an open interval is a join with no leave; join before leave at one instant |
   | `debezium-membership-events` | the same, Debezium, `rebase` UTC 2024-01-01 | Insert-only rendering (`op: c`, `before: null`, `event` in the after-image); `source.table` is the base relation `engine__queue__waiters` |
   | `kind-vocabulary` | `bed_waits` and `admissions_desk` over `engine__queue.waiters`, `kind_labels: {engine__queue: bed_queue, patient: inpatient}`, `admissions_desk` alone `kind_label: admissions` | An engine kind need never reach the wire: `kind_labels` relabels envelope and member-kind cells; `kind_label` overrides one stream's envelope only |
   | `membership-identity-only` | `bed_occupancy` over `bed.capacity__holders`, `fields: []` | The presence signal: which bed was taken or freed, and when |
   | `membership-owner-where` | `north_ward_beds`, `south_ward_beds` over `bed.capacity__holders`, `fields: [subject, claim]`, `where: {prop__ward: north}` / `{prop__ward: south}` | `where` reads the owner's constant columns; an interval goes whole to the topic its owner satisfies; a declared topic can be empty |
   | `multi-membership-streams` | `bed_waits` (waiters, `[subject, priority]`), `bed_stays` (holders, `[subject, claim]`) | One patient's journey across two topics under one global `seq`: wait, then stay |

   The membership recipes other than `kind-vocabulary` keep the engine's kind on the
   envelope (`kind: engine__queue`). Options: add `kind_labels` to every membership
   recipe, or keep. Labelling everywhere would teach two things in each recipe and hide
   from the student what the base layer calls the kind; `kind-vocabulary` is where the
   relabel is taught, and Decision 20 asks only that no engine kind name a topic. *Would
   change the call:* an owner ruling that no engine kind name reaches any wire value in
   a published example.
3. **Claim 36 gets a corpus guard test, not a search.** In `test_stream_recipes.py`,
   over every streaming recipe and the recipe emit's sidecar: no stream `name` is an
   engine kind's name or contains `engine__`, and every `where` key is a column of the
   stream's base table (the kind's records table; a membership stream's owner's).
   Options: rely on the run gate (it proves only that the recipes' keys resolve, and
   says nothing about names); a gate-time grep (not durable, not in the suite). *Would
   change the call:* the loader refusing an engine-kind stream name itself.
4. **Decision 22's rebuild lives in `test_row_state_events.py`; `write_fold_emit` stays
   seedless.** Planning probed every emit the file builds (a `write_emit` wrapper calling
   `failing_checks`): 30 of 53 fail. Each failing emit is fixed as scenario data, never by
   the builder (Owner decision 2):
   - 17 without a creation seed (C11/C13): add each tracked property's seed at
     `created_sim_time`; a property absent at creation seeds NULL (contract § creation
     seed). `test_type2_prop_null_before_first_history` keeps its intent through a NULL
     seed: the after-image is null until the first non-null value.
   - 4 whose records cell is not the series' latest value (C6): the cell takes the latest
     value, or the series ends on the cell's value, whichever keeps the test's claim.
   - 6 with no rows (C8: no `fork_path`): one record with its seeds; the tests read only
     the sidecar.
   - 2 same-instant-tie emits (§ "Same-instant ties and NULL carry (non-conformant
     emits)"): non-conformant on purpose; each pins `failing_checks(emit_dir)` to the set
     it breaks, as `_support/conformant.py` prescribes.
   - `test_history_tracked_none_treated_as_type1` is deleted: it declares a records
     `prop__` column with neither `history_tracked` nor `temporal_class`, which the
     contract forbids on every records `prop__` column (`base-format.md`, sidecar column
     table; C13's pairing clause), and which neither the producer nor a forge corrupter
     can make (corrupters keep C1–C5 structure). Options: pin `{C13}` (keeps a test of
     behaviour on an input forge never meets, which reads as a promise); rewrite to
     `history_tracked: false` (duplicates `test_history_tracked_false_treated_as_type1`).
   Every other emit calls `assert_conformant`. Options for placement: the assertion inside
   `write_fold_emit` (breaks `test_state_at.py` and `test_state_at_end.py`, whose seedless
   emits are Doc 7's forward constraint); a seeding parameter on the builder (the builder
   would derive values). *Would change the call:* Doc 7 landing first and making every
   fold test conformant, when the assertion moves into the builder.
5. **Item 9 tabulates; streaming peaks come from the check's own runs** (control's brief).
   `peaks_table.py` reads sprint 1 phase 6's `measure/runs/REPORT.md` and
   `3GiB/peaks.tsv` for the non-streaming invocations (exports, drips, `init`
   proposals' exports) and the check's own `/usr/bin/time -v` files for every streaming
   invocation: each check config in both formats, the `host` stream alone, items 7 and 8.
   This sprint changes `engine.py` (F4) and sprint 2 changed streaming after sprint 1's
   measurement, so sprint 1's streaming rows are reported beside the new ones, marked
   superseded. The check already runs each streaming invocation once under
   `gate --exclusive` (items 2, 7, 8), so nothing runs twice. Options: re-run every mode
   (the brief rules it out: nothing outside streaming changed since sprint 1); reuse
   sprint 1's streaming peaks (stale). *Would change the call:* a change in this sprint
   to a non-streaming path, which none of the phases makes.
6. **The kit opens no real emit in this sprint.** The authored configs (security-logs
   membership; nhs state-changes and membership) are written from Decision 24's table and
   load-checked with `load_stream_config` (no emit). Everything that opens a real emit
   (the two `init --mode streaming` proposals; the security-logs authored state-changes
   config derived from its proposal by renaming the `engine__decision` stream to
   `decisions`; the `host`-only config; resolving every config against its emit) is the
   check's step 0, `gen_configs.sh`, each forge invocation under `gate --exclusive`.
   Options: generate the proposals now (a real-emit run, which the brief excludes;
   `init` opens `run.duckdb`). *Would change the call:* control authorising a step-0 run
   in-sprint.
7. **Kit form: one script per check item, a self-test with killed mutants, copies not
   links.** Scripts: `counts.py` (item 3), `order.py` (4), `integrity.py` (5),
   `seek_check.py` (7), `mixer_check.py` (8), `peaks_table.py` (9), `profile.py` (10),
   `empty_topics.py` (the expected-empty allowlist), `stream_run.sh` (one gated, timed
   stream run with its peaks line), `gen_configs.sh` + `check_configs.py` (step 0). Items
   1, 2 and 6 are commands in `COMMANDS.md`. Each script exits with the number of failed
   assertions. Sprint 1's `measure/` helpers (`lib.sh`'s `timed`, `kit_playback.py`,
   `one_stream.py`, `debezium-block.yaml`) are copied into `real-emit/` and adapted, so
   the check's kit stands alone (`measure/` is kept only until control has its table).
   The independent SQL counts read `run.duckdb` read-only with `duckdb` directly: the kit
   is not forge, and its counts must not go through the reader they check. *Would change
   the call:* control preferring one driver script over per-item commands (Doc 4's
   `run_case.sh` form); the scripts would then be its steps, unchanged.
8. **Phase order: F4 first; no phase touches a shared surface.** F4 edits the engine;
   the recipes, the derivations tests and the kit then run on an engine that no longer
   changes. No phase edits `tests/_support`, the reader, the fold builders or
   `exporters/_shared` (Decision 4 keeps `_support` and `_fold_emits.py` unchanged), so
   every phase gates on its area suites and the full `make check` runs once, at the
   sprint end. *Would change the call:* a phase finding it must edit `tests/_support` (for
   example `assert_conformant` itself); that phase then takes the full
   `~/.claude/handoffs/control2/gate make check`.

## Success Criteria

- [ ] Each of the seven recipes loads, runs and matches its expect file with Decision 2's
      counts (Claim 35); the corpus guard holds for every streaming recipe (Claim 36).
- [ ] Every `test_row_state_events.py` emit asserts conformance, the two tie emits pin
      their failing checks, and the file passes (Claim 37).
- [ ] `tests/port_ledger.yaml` has no `test_stream_recipes.py` entry; 320 entries; the
      sprint-end `make check` reports no unexpected pass and no failure (Claim 38).
- [ ] `_nonempty_mixer_topics` reads no event row: no `query_batches` statement, one
      `SELECT EXISTS` statement per stream, on a fixture with an empty declared topic
      (fails at `40ed487`, passes after); `streams_with_events` equals the topics of a
      full run on every golden scenario (F4).
- [ ] The kit's self-tests pass with every mutant killed; `COMMANDS.md` lists items 1–10
      in Doc 4's form; no real emit was opened.

## Contracts

### Streaming engine (`src/fabulexa_forge/exporters/streaming/engine.py`)

```python
def streams_with_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
) -> frozenset[str]:
    """Return the names of the declared streams that carry at least one event.

    Runs streaming's eager pass (`resolve_streams`, which reads no emit rows),
    then one statement per declared stream, in declaration order, through
    `Emit.query`: `SELECT EXISTS (SELECT 1 FROM (<fold>) WHERE <selection>)`,
    where <fold> is the stream's fold built with ordered=False and <selection>
    its selection predicates, from the same per-stream builder
    `iter_resolved_stream_events` composes its event query from. No render list,
    no ORDER BY, no `Emit.query_batches`: no event row reaches Python. Answers
    over the whole tape (the (None, None) bounds): a stream is in the answer iff
    `iter_stream_events(emit, config, anchor, ...)` yields an event whose topic
    is its name.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        notice_sink: Receives the eager pass's notices (a caller that already
            ran the pass passes a discarding sink).

    Returns:
        The stream names (= topics) with at least one event.

    Raises:
        ExportError: An eager business rule failed, exactly as
            iter_stream_events raises it at call time.
        RunDatabaseError: A stream's existence statement failed.
    """
```

The event path keeps its contract (`iter_stream_events`, `iter_resolved_stream_events`,
the golden outputs byte-identical). The implementer factors the per-stream fold and
selection out of `_iter_kind_streams_inner` / `_iter_membership_streams_inner` (with
`_compose_fold_query`, `engine.py:1345`) so both paths read one builder.

### Mixer CLI (`src/fabulexa_forge/cli.py`)

`_nonempty_mixer_topics(emit, config, anchor, topic_set) -> tuple[str, ...]`: signature
and answer unchanged (the topics of `topic_set`, in its order, with at least one event).
Its docstring changes to: "the engine's per-stream existence query
(`streams_with_events`), notices discarded as one of the mixer's repeat engine
passes"; no iterator, no `Generator` narrowing. `_discard_mixer_repeat_notice`'s
docstring names `streams_with_events` in place of the second engine pass.

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase; a review
that lists each file of the diff it read and cites, for each claim of the phase, the
deciding test by file and line (an approval without that list is re-run, not counted).
Report gate minutes in the phase note. Area suites run in pytest-randomly's shuffled
order; never pass `-p no:randomly`. Every agent prompt carries the RULES traps: never a
bare base-format version literal in a test or source file (compare against
`SUPPORTED_BASE_FORMAT_VERSION`); read pytest's summary line, not a trailing echo; a
DuckDB cursor does not inherit its connection's time zone (set it on the cursor); `rm`
only on a literal path or `"${VAR:?}"` set in the same command, never a command
substitution or a path read from a file, never chained after another command; single
tests and scripts that could loop run under `timeout 300`; the full `make check` only
through `~/.claude/handoffs/control2/gate make check`; every peak measurement and every
real-emit run only through `~/.claude/handoffs/control2/gate --exclusive`, one at a
time; kill by PID, never `pkill -f`; never write `~/projects/leos_claude_starter` or
touch `~/projects/fabulexa_composite`. **No real-emit run in this sprint**: the kit
meets only synthetic emits; `~/.cache/forge-control/emits/` is not opened.

Evidence is synthetic: the recipe world (`tests/recipes/_recipe_fixture.py`, the bed
world), the golden scenarios (`tests/exporters/streaming/_golden_scenarios.py`), the
spanning fixture (`tests/_support/spanning.py`: any-kind `engine__decision.subject`,
lifecycle, capacity), all built through `write_emit`.

Area-suite minutes at the baseline (`40ed487`, shuffled): `tests/recipes` 0.2,
`tests/derivations` 0.7, `tests/exporters/streaming tests/test_cli_mixer.py
tests/test_cli_stream.py` 1.0, `tests/playback` 0.3; full `make check` about 10.

### Phase 1: The consumer's gating set from a per-stream existence query

**Delivers:** F4 (Decision 1): `streams_with_events`; `_nonempty_mixer_topics` on it;
the per-stream fold-and-selection builder shared by the event path and the existence
path.
**Demo:** on the recipe world with a `patients` stream over `patient` and the empty
`south_ward_beds`, prints the answer, the statements run (each `SELECT EXISTS …`) and
the batches read (none); then the same through `_nonempty_mixer_topics`.
**Contracts:** `streams_with_events`; `_nonempty_mixer_topics` (docstring).
**Steps:** none (single implementer).
**Gate:** `uv run pytest tests/exporters/streaming tests/playback tests/test_cli_mixer.py tests/test_cli_stream.py tests/recipes/test_stream_recipes.py -q` (~1.4 min).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/cli.py` |
| Modify | `tests/test_cli_mixer.py` |
| Create | `tests/exporters/streaming/test_streams_with_events.py` |
| Create | `docs/sprints/stream-recipes-and-fixtures/demos/phase_1_stream_existence.py` |

**Tests:**
- `tests/test_cli_mixer.py`: `test_nonempty_mixer_topics_stops_once_every_topic_is_seen`
  is replaced by `test_nonempty_mixer_topics_reads_no_event_rows`: on the `EMPTY_TOPIC`
  golden scenario, `_nonempty_mixer_topics` over a `CountingEmit`
  (`tests/exporters/streaming/_engine_spies.py`) runs no `query_batches` statement, reads
  no batch, and runs exactly one `query` statement per declared stream, each starting
  `SELECT EXISTS`; the answer excludes the empty topic. **Run it against `40ed487`'s
  code first and record the failure in the phase note** (today the helper drains the
  engine through `query_batches`). The two existing correctness tests stay unchanged.
- `test_streams_with_events.py`: (1) on every golden scenario, the answer equals
  `{e.topic for e in iter_stream_events(...)}` (parametrized over the scenario names,
  `EMPTY_TOPIC` and `MIXER_SCENARIO` included); (2) on the recipe world,
  `north_ward_beds` / `south_ward_beds` (Decision 2's config) answers
  `{"north_ward_beds"}`: a `where`-emptied membership topic; (3) a kind stream whose
  `where` selects no record is absent, its sibling present; (4) each existence statement
  (captured through `CountingEmit`) has no `ORDER_BY` operator in its `EXPLAIN`
  (`plan_operators`); (5) a config failing an eager rule (an unknown `kind_labels` key)
  raises the same `ExportError` subclass as `iter_stream_events`, before any statement
  runs.
- Existing: the golden-output tests (byte-identical; `git diff 40ed487 -- '**/golden/**'`
  empty), `test_bounded_engine.py`, the mixer and stream-playback suites, unchanged.

### Phase 2: The seven stream recipes over the bed world

**Delivers:** Decision 20 as Decision 2's table; the Claim 36 guard (Decision 3); the 8
`test_stream_recipes.py` ledger entries removed.
**Demo:** streams each of the seven recipes over the bed world and prints, per topic, its
events (`seq`, `op`, envelope `kind`, key, after-image), then the guard's findings (none).
**Contracts:** none (configs and tests).
**Steps:** none (single implementer).
**Gate:** `uv run pytest tests/recipes -q` (~0.2 min).

**Files:**
| Action | File |
|--------|------|
| Modify | `examples/recipes/streaming/custom-stream-name/config.yaml` |
| Modify | `examples/recipes/streaming/custom-stream-name/expect.yaml` |
| Modify | `examples/recipes/streaming/membership-events/config.yaml` |
| Modify | `examples/recipes/streaming/membership-events/expect.yaml` |
| Modify | `examples/recipes/streaming/debezium-membership-events/config.yaml` |
| Modify | `examples/recipes/streaming/debezium-membership-events/expect.yaml` |
| Modify | `examples/recipes/streaming/kind-vocabulary/config.yaml` |
| Modify | `examples/recipes/streaming/kind-vocabulary/expect.yaml` |
| Modify | `examples/recipes/streaming/membership-identity-only/config.yaml` |
| Modify | `examples/recipes/streaming/membership-identity-only/expect.yaml` |
| Modify | `examples/recipes/streaming/membership-owner-where/config.yaml` |
| Modify | `examples/recipes/streaming/membership-owner-where/expect.yaml` |
| Modify | `examples/recipes/streaming/multi-membership-streams/config.yaml` |
| Modify | `examples/recipes/streaming/multi-membership-streams/expect.yaml` |
| Modify | `tests/recipes/test_stream_recipes.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/stream-recipes-and-fixtures/demos/phase_2_bed_world_recipes.py` |

Each config's header comment is rewritten for what the recipe teaches (Decision 2's
third column) and the bed world's story (`_recipe_fixture.py`'s docstring: p001 waits in
`q002` from day 1, takes `b001` at day 2 as p002 joins the line, leaves at day 3). Each
expect file is the engine's output reviewed by hand against that story, not a
transcript: `event_count` per topic, and `contains_events` with `seq`, `op`, `kind`,
`record_id` and the after-image cells that carry the lesson (the member pair, the field
values, the labels; Debezium `op`, `before`, `after.event`, `source.table`, `ts_ms`).
`membership-owner-where`'s expect declares `south_ward_beds` with `event_count: 0`
(`assert_stream_output` already requires the emitted file set to equal the declared
streams and checks the count, `tests/recipes/_harness.py:428`; no harness change).

**Tests:**
- `test_stream_recipe_config_loads[custom-stream-name]` and
  `test_stream_recipe_run_and_assert[<each of the seven>]` pass without `--runxfail`; their
  8 entries leave `tests/port_ledger.yaml` (328 → 320).
- New `test_stream_recipe_names_and_where_keys` (Decision 3), parametrized over every
  streaming recipe: names and `where` keys against the recipe emit's sidecar. Kill a
  mutant by hand and record it in the phase note (a scratch copy of a recipe named
  `engine__queue`, or with `where: {ward: north}`, fails the guard).
- Existing: every other streaming recipe and `test_recipes.py` / source / base / corrupt
  recipe tests as the ledger says.

### Phase 3: Conformant row-state-events emits

**Delivers:** Decision 22 as Decision 4.
**Demo:** runs `tests/derivations/test_row_state_events.py` in a subprocess under a
`pytest` plugin (written to a temporary directory by the demo) that wraps
`_support.sidecar_builder.write_emit` and records `failing_checks` per emit; prints the
emits by failing-check set. Success: every emit conformant except the tie emits, whose
sets equal the sets their tests pin.
**Contracts:** none (tests).
**Steps:** none (single implementer; one file, per-test judgment).
**Gate:** `uv run pytest tests/derivations -q` (~0.7 min).

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/derivations/test_row_state_events.py` |
| Create | `docs/sprints/stream-recipes-and-fixtures/demos/phase_3_conformant_row_state_events.py` |

**Tests:**
- Every emit the file builds is followed by `assert_conformant(emit_dir)`
  (`tests/_support/conformant.py`), through one local helper in the file, except the
  same-instant-tie emits, which assert `failing_checks(emit_dir) == <the set>`; the
  probe found C6 for both; pin what the rebuilt emit actually breaks.
- Per Decision 4's categories: seeds as scenario data (NULL seeds where a property is
  absent at creation); C6 cells aligned to the series' latest value; the row-less
  `resolve_stream_columns` / unknown-kind emits get one seeded record;
  `test_history_tracked_none_treated_as_type1` deleted.
- Every assertion keeps its intent; an expected value changes only where a seed adds a
  `c`-time value the test reads, and the phase note lists each such change.
  `measure_fold_peak`'s test and the oracle test (already conformant) are unchanged.
- `_fold_emits.py`, `test_state_at.py` and `test_state_at_end.py` unchanged (Doc 7).
- Existing: the rest of `tests/derivations` unchanged.

### Phase 4: The real-emit kit

**Delivers:** the kit under
`~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit/` (outside both
repos), Decisions 5–7: the check's configs, scripts, expected-empty allowlist,
self-tests with killed mutants and `COMMANDS.md` in Doc 4's form
(`~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/COMMANDS.md`).
**Demo:** runs both self-tests and prints each script's cases and each mutant's verdict
(KILLED / SURVIVED); exit non-zero on a failed case or a surviving mutant.
**Contracts:** the kit's command lines (below); no repo source changes.
**Steps:** `author (outputs: data checks) → author (runs: generation, playback, mixer, peaks, COMMANDS.md)`.
**Gate:** `timeout 1800 bash ~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit/selftest_outputs.sh` and `timeout 1800 bash ~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit/selftest_runs.sh` (estimate 5 min; `stream_run.sh`'s case goes through `gate --exclusive` and may wait for the slot), plus the phase 1–3 area suites unchanged (`tests/recipes tests/exporters/streaming`, ~1.2 min) since the kit builds its emits from them.

**Files (repo):**
| Action | File |
|--------|------|
| Create | `docs/sprints/stream-recipes-and-fixtures/demos/phase_4_real_emit_kit.py` |

**Kit (outside the repo), `K=~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit`:**

| File | What | Step |
|---|---|---|
| `configs/security-logs/membership.yaml` | `host_roles` over `host.roles__bound`, `decision_bindings` over `engine__decision.bindings` (Decision 24) | outputs |
| `configs/nhs/state-changes.yaml` | `bookings` over `engine__booking`, `properties: [subject, supply, status, rebooked_to]`; `theatre_bookings` with `where: {ref_kind__supply: operating_list}` | outputs |
| `configs/nhs/membership.yaml` | `consultant_holds` (`consultant.capacity__holders`), `patient_roles` (`patient.roles__bound`), `waits` (`engine__queue.waiters`) | outputs |
| `expected-empty.yaml` | per world, topic → reason: nhs `engine__pairing`, `engine__waiter` (the proposal's topics for those kinds, named as `init` names them) and `waits` | outputs |
| `counts.py <emit> <config> <out_dir>` | item 3: each topic's `c`/`u`/`d` or `join`/`leave` count equals an independent SQL count over `run.duckdb` (the doc's item 3 definitions) | outputs |
| `order.py <out_dir> <fmt>` | item 4: merged by `seq`, 1..N, no gap, non-decreasing `event_sim_time`; Debezium `lsn` = `seq` | outputs |
| `integrity.py <emit> <config> <out_dir>` | item 5: every fixed reference, `<p>`/`<p>_kind` pair (kind among `references_kinds`, `<p>` the elected surface of a record of that kind) and member pair resolves; with `--nhs`, the `theatre_bookings` / `bookings` / `rebooked_to` assertions | outputs |
| `profile.py <emit> <config> <out_dir>` | item 10: per-topic counts and an after-image sample; lifecycle states declared; `<p>_kind` among `references_kinds`; `state__<L>` null exactly when `run__<L>` is `"0"` | outputs |
| `empty_topics.py <config> <out_dir> <allowlist> <world>` | every declared topic has a file; a zero-event topic is allowlisted with a reason; an allowlisted topic is empty | outputs |
| `selftest_outputs.sh` | the five scripts above on synthetic emits (recipe world; spanning fixture for the pair, lifecycle and `where: {ref_kind__…}`), each case and ≥1 mutant per script (e.g. a dropped event line, two swapped lines, a dangled id, a `<p>_kind` outside its list, a `state__` set where `run__` is `"0"`, an unlisted empty topic), each mutant KILLED; writes `selftest_outputs.out` | outputs |
| `lib.sh`, `stream_run.sh <emit> <config> <fmt> <out_dir> <label> <runs_dir>` | one forge `stream --sink file --fast` run through `gate --exclusive` under `/usr/bin/time -v` and `timeout`, the peaks line with `thp=` (from `measure/lib.sh`'s `timed`) | runs |
| `gen_configs.sh <world> <emit> <out_configs>` + `check_configs.py` | step 0: the `init --mode streaming` proposal; for security-logs the authored state-changes (the proposal with the `engine__decision` stream renamed `decisions`) and `host.yaml` (the `host` stream alone); every config's `-debezium` variant (+ `debezium-block.yaml`); load and resolve each config against its emit (`resolve_streams`, no rows read) | runs |
| `seek_check.py <emit> <config>` | item 7 at `T` = `slice_at // 2`: `seek(T)` equals the full play over `[T+1, end)` after its snapshot; the snapshot's `r` count equals the records live at `T` by SQL; the head's Debezium render equals the driver's file output | runs |
| `mixer_check.py <emit> <config>` | item 8: headless `seed_mixer_run` + `advance` on a fake clock and in-memory sink; per-topic release order equals the engine's; a run with one topic muted for the first half releases the same events once unmuted | runs |
| `peaks_table.py <s1_runs_dir> <check_runs_dir>` | item 9 (Decision 5): one table of every invocation, source (sprint 1 3 GiB rung, or this check), rc, peak GiB, ok/OVER_4GiB, THP; sprint 1's streaming rows marked superseded; exit = rows not ok | runs |
| `selftest_runs.sh` | the run-side scripts on synthetic emits (recipe world via `build_recipe_emit`; a spanning-fixture emit), each with ≥1 killed mutant (e.g. a peaks row over 4 GiB, a misread kB, a rename that leaves `engine__decision`, a seek whose snapshot drops a record, a mixer release out of order); writes `selftest_runs.out` | runs |
| `COMMANDS.md` | Doc 4's form: Setup (`G`, `K`, `SL`, `NHS`, `RUN`, threads unset), Kit table, step 0, items 1–10 as command blocks (items 1, 2, 6 as plain commands), per-world facts left for step 0 to print (midpoint `T`, topic lists), the preparatory self-test results | runs |

The two steps' files are disjoint. Scripts run from the forge checkout root with
`uv run python …` (forge's `.venv`; `tests/` on `PYTHONPATH` for the self-tests'
builders only). The self-tests use synthetic configs of Decision 24's shapes; no
script, self-test or `gen_configs.sh` run in this sprint opens
`~/.cache/forge-control/emits/`.

**Tests:** the two self-tests (every case passes, every mutant KILLED); the demo; the
area suites above.

## What Doesn't Change

- The event path's output: golden files byte-identical, `iter_stream_events` /
  `iter_resolved_stream_events` / the seek snapshot contracts unchanged (phase 1 only
  factors the per-stream fold-and-selection builder out).
- `_support/sidecar_builder.py`, `_support/conformant.py`, `tests/derivations/_fold_emits.py`,
  `test_state_at.py`, `test_state_at_end.py` (Decision 4, Decision 8).
- The recipe world (`tests/recipes/_recipe_fixture.py`): the recipes are rewritten for
  it, not it for them (Decision 21: no any-kind recipe).
- Stream recipes outside the seven (`stream-where` done in sprint 2; the rest pass).
- The ledger's `test_demo_presets`, playback and corrupt entries (Decision 23).
- The mixer's consumer instrument and `seed_consumer_run` (only the gating set's
  computation changes, not its value).
- `docs/recipes/README.md` and the live architecture docs (the fold).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/exporters/streaming/engine.py` | `streams_with_events`; per-stream fold-and-selection builder shared with the event path |
| `src/fabulexa_forge/cli.py` | `_nonempty_mixer_topics` on `streams_with_events`; docstrings |
| `tests/test_cli_mixer.py` | the stop-early test → reads-no-event-rows test |
| `tests/exporters/streaming/test_streams_with_events.py` | new: correctness, EXPLAIN, eager-pass errors |
| `examples/recipes/streaming/{seven recipes}/{config,expect}.yaml` | bed-world rewrites (Decision 2) |
| `tests/recipes/test_stream_recipes.py` | Claim 36 corpus guard |
| `tests/port_ledger.yaml` | 8 `test_stream_recipes.py` entries removed (328 → 320) |
| `tests/derivations/test_row_state_events.py` | conformant emits; tie emits pinned; one test deleted |
| `docs/sprints/stream-recipes-and-fixtures/demos/phase_{1..4}_*.py` | phase demos |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check: 320 entries expected, none in `streaming`, no `test_stream_recipes.py`
id); report anything it caught that a phase gate missed, and every phase's gate minutes.
The delivery check maps claims 35, 36, 37 and 38 and Decision 1 (F4) each to its
deciding test by file and line, or lists it as a gap; claim 39 is control's (CI `kafka`
job); claims 40–48 map to the kit script that decides each. Update
`~/.claude/handoffs/streaming-mixer-and-stream-playback/for-fold/s3_planning_notes.md` if
the code landed differently from it.
