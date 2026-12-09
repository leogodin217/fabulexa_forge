# Sprint: nhs-examples

Section 5, sprint 3 of the base-format-15 plan (`docs/sprints/section5-triage.md`
§ Work list, row 3; cut 5.0 h). Parent `base-format-15` at tag `base-format-15-34`
(f4b5595). It also takes sprint 2's first review observation (5.1: `init.py:280`
uncovered).

## Purpose

Write every nhs pack file for base format 15 on the 5f64ab82 emit: the warehouse, its
README overlay, the operational extract, the answer key, the live feed and its mixer
preset, the corrupted extract, and the empty-table allowlist.

A teacher running the NHS performance-pack track gets a format-15 warehouse that uses
the table names complex_queries' ten exercises already use, wherever the table still
means the same thing. Every renamed or split table is listed in the config header with
its reason. Each metric in the overlay names only tables and columns the export
declares. A data engineer gets an app database whose tables are the trust's
(patients, appointments, clinical events), not engine nouns. A mixer demo of nhs now
shows a fact→dimension join lagging.

## Scope

**Capabilities touched:**
- Example configs (pack contents, ruling 5): nhs `dimensional.yaml` (from `init` and
  the atlas, complex_queries' names kept where grain and meaning hold),
  `README-overlay.md`, `source.yaml` (ruling 3), `base.yaml` (ruling 3: excludes
  nothing), `stream.yaml`, `demo.yaml`, `corrupt.yaml`, `expected-empty.yaml` (new).
- Dimensional `init` tests: the fixed-reference-to-a-fact candidate branch
  (`init.py:280`) gets a test that fails without it (sprint 2 review 5.1).
- The demo-preset join test runs without a bundle (triage decision 13). The test reads
  only the config, so nhs's preset is proven in every checkout.
- The `export-config` and `corrupt-config` skills, wherever they were wrong or silent
  while these files were written.

**Not included:**
- Building the nhs pack, the manifest entry, and whether the archive carries
  `demo.yaml` (sprint 5).
- The three ledgered preset entries for retail, ride-sharing and the marketplace
  (sprints 4–5; this sprint changes how they fail, not whether they are ledgered).
- A grain that unions a type's lifecycle journeys into one fact (vault finding; see
  decision 4).
- complex_queries' re-vendor of its nhs warehouse (its own step).
- The `dev/demo/README.md` lines for the other presets.

## Breaking Changes

No grammar or `src/` change. Author- and consumer-visible: every nhs config is new
(§ Visible, in the report). `test_demo_joins_resolve_against_topic_set` no longer
skips when a bundle is absent. Its three ledgered cases change from skipped to
expected failures: they still fail, at load, and the ledger stays unchanged at five
entries.

## Success Criteria

- [ ] nhs dimensional, source and base each export on the 5f64ab82 emit, pass all
      five QA gates (`run_gates.sh --dataset`), and peak under 4 GiB (four DuckDB
      threads, 3 GiB memory limit, THP recorded).
- [ ] The stream (JSONL, `--fast`) and `corrupt` each finish under 4 GiB. `corrupt`
      exits 0, and `defects.json` declares exactly the operations and impacts the
      config intends. The dimensional config exports the corrupted output with exit 0.
- [ ] The dimensional header lists each of complex_queries' 31 vendored nhs table
      names as kept, renamed or dropped, with a reason and the 5f64ab82 census count.
      The phase 1 demo fails if a renamed or dropped name is missing from the header.
- [ ] Every table and `table.column` the overlay names exists in the real export
      (one scripted check on the phase 1 export). The phase 1 demo checks the same
      names against the config.
- [ ] `test_tracked_reference_to_a_fact_stays_a_correlation_candidate` passes, and
      fails on a copy of `init.py` with the line-280 branch removed.
- [ ] `test_demo_joins_resolve_against_topic_set[nhs]` passes in a worktree without
      a bundle, and `test_demo_join_structure_pinned[nhs]` pins the new joins.
- [ ] No nhs config names a table after the base layer's kind vocabulary (`actor`,
      `entity`, `journey_instance`, `tick_decision`, generic `id`), and none uses
      `sub_types` or `exclude: {kinds: ...}`. Base is the exception: by definition it
      keeps the engine kinds under their names.
- [ ] Sprint-end `~/.claude/handoffs/control2/gate make check` passes, with the
      ledger's five entries unchanged. The three preset entries now show as xfailed
      rather than skipped.

## Contracts

No Python contracts: no `src/` signature changes. The one test-side change:

```python
def write_edges_emit(dest: Path) -> None:
    """A rowless emit of the edges `init` must leave as candidates: a fact type
    `visit` with a tracked fixed reference `zone` to the dimension type `zone`,
    a tracked fixed reference `follows` to the fact type `visit` itself, an
    any-kind reference `about` (`zone`, `visit`) and a constant fixed reference
    `desk` to the dimension-role engine kind `engine__desk`; and a type-1
    dimension `zone` with a constant fixed reference `region` to the dimension
    type `region`."""
```

Configs, the overlay and the preset are specified in their phases.

## Phases

### Phase 1: The nhs warehouse

**Delivers:** the `init.py:280` test; `dimensional.yaml` from scratch; `README-overlay.md`
rewritten for it; `expected-empty.yaml` created with its `dimensional:` section; one
evidence export, gated and peaked.
**Demo:** `phase_1_nhs_warehouse.py`:
- (a) on a synthetic builder emit (`write_emit`), prints `init`'s commented
  `correlation` candidate for a tracked reference to a fact type;
- (b) loads `docs/examples/nhs/dimensional.yaml` with `load_export_config` and prints
  its tables beside complex_queries' 31 vendored names (as a literal list in the
  demo), marked kept, renamed or dropped; fails if a renamed or dropped name is not in
  the config header;
- (c) fails if any `dim_*`, `fact_*` or `bridge_*` token in `README-overlay.md` is not
  a declared table or `dim_date`, or if any `table.column` token on a declared table
  is not one of its declared columns;
- (d) fails if any declared table name is a kind-vocabulary name or starts with
  `engine__`.
**Contracts:** `write_edges_emit` (test helper).
**Steps:** `source (init test, dimensional.yaml, the demo) → source (README overlay,
expected-empty, the evidence run, skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/exporters/dimensional/test_init.py` |
| Modify | `docs/examples/nhs/dimensional.yaml` |
| Modify | `docs/examples/nhs/README-overlay.md` |
| Create | `docs/examples/nhs/expected-empty.yaml` |
| Create | `docs/sprints/nhs-examples/demos/phase_1_nhs_warehouse.py` |
| Modify | `.claude/skills/export-config/SKILL.md` (only where it was wrong or silent) |

(The overlay is listed because it is pack content, not an architecture doc.)

**`dimensional.yaml`.**
- Start from `init --mode dimensional` on the emit, `ATLAS.md` (372 lines) and the
  skill. Write domain names; never convert the format-13 file.
- The proposal's starting point (checked at planning): ten type-2 dims, one per type,
  every one `role: dimension`. Nine journey facts (`history_interval` over
  `state__<lifecycle>`), each with an active `patient_id` fk. Five engine-kind stubs,
  commented out.
  - There is no fact-role type, so sprint 2's active fact edges do not occur here
    (decision 1).
  - The facts the track needs come from `engine__decision` (118,764 rows, 31 decision
    types across 9 lifecycles) and `engine__booking` (9,554).
- **Names (decision 2).** complex_queries' vendored nhs warehouse
  (`fabulexa_complex_queries/datasets/nhs/warehouse.duckdb`, format 12) has 31 tables.
  Its exercises name 20 of them: `dim_ward`, `dim_patient`, `fact_admitted_care`,
  `dim_date`, `fact_pathway_state`, `fact_diagnostics`, `fact_consultant_allocation`,
  `dim_consultant`, `dim_procedure`, `fact_outpatient`, `dim_theatre`,
  `fact_ward_stay`, `fact_surgical_pathway`, `fact_theatre_session`, `fact_procedure`,
  `fact_cancer_pathway`, `fact_fft_response`, `fact_emergency_care`,
  `fact_consultant_caseload`, `fact_fft`.
  The other 11: `dim_appointment_book`, `dim_diagnostic_test`, `dim_medication`,
  `fact_booking`, `fact_diagnostic_test`, `fact_hai_status`,
  `fact_medication_administration`, `fact_patient_intake`, `fact_patient_status`,
  `fact_post_discharge`, `fact_waiting_list_deterioration`.
  - Rule, as saas-billing's decision 6: keep a known name when the table's grain and
    meaning hold on 5f64ab82. When one old table becomes several, a name that no
    longer fits any of them is renamed.
  - Every kept, renamed and dropped name goes in the header's mapping table, with
    its verdict, its reason and its census count.
  - complex_queries' warehouse may be read for its table names and grains only.
- **Shapes the emit supports (queried at planning).**
  - Per-pathway decision facts: a `records` grain over `engine__decision` with a list
    `filter` on `prop__decision_type`. For example `fact_emergency_care` is
    `[ed_arrival, triage, ed_assessment, ed_diagnosis]`, 8,546 each
    (dimensional.md § Grain sources).
  - Catalogue links come through decision bindings, with role `where`:
    `dx_test`→diagnostic (5,264 + 5,259), `admitted_meds`→medication (5,790),
    `surgery_procedure`→procedure (1,860 + 1,482), `surgery_theatre`→theatre (1,482),
    `spell_ward`→ward (2,837).
  - Consultants link through `consultant.capacity__holders` (membership, 12,865 rows),
    not through bindings.
  - `capacity__allocated` is tracked (25,661 history rows).
  - Bookings reference their clinic through an any-kind `supply` (outpatient_clinic,
    cancer_clinic or operating_list) and their patient through `subject`.
- **Journeys (decision 4).** `fact_pathway_state` was one table over every pathway.
  `history_interval` reads one property, so it cannot be one table now.
  - Ship nine journey facts named `fact_<lifecycle>_state`. Each carries `patient_id`,
    a `pathway` column projected from the grain's `property`, `state`, `entered_at`
    and `left_at`.
  - The header says that their `UNION ALL` is the old table, and that a query over a
    lifecycle's states reads `WHERE state IS NOT NULL` (dimensional.md § History
    point vs interval).
- **SCD.** Judge each dimension's tracked columns as a timeline or an attribute. The
  proposal marks all ten type 2 because `name` is tracked once per record.
  - `dim_patient` stays type 2 (status, admission_count, hai_status and more).
  - Catalogue dims whose only tracked column is a once-written `name` are type 1.
  - The three clinic books' `booking__next_opening` (372–1,073 versions per record)
    is a timeline; it belongs in a fact or out of the dim, not as a type-2 dim.
- `date_dimension`: cover the emit's span (`runtime.start_datetime`
  2023-01-01T00:00:00+00:00, `slice_at` 94,608,000,000,000,000 ns, 1,095 days). The
  header gives the range.
- `readme_overlay: README-overlay.md` stays.
- Header counts are queried on the emit. The header also names what each fact
  teaches the performance-pack track.

**`README-overlay.md`.**
- Keep its structure: overview, metric catalog with national targets, performance-pack
  spec, deliberate ambiguities, known traps.
- Rewrite each derivation for the new warehouse. Re-verify each claim on the 5f64ab82
  export: the 4-hour standard, bed occupancy and consultant utilisation each still hold
  or are restated.
- Drop or restate every trap that no longer exists. Add new ones the format-15 shape
  creates, for example the nine journey facts and the three clinic books.
- The NHS targets themselves are domain facts and carry over.
- State that complex_queries' vendored warehouse is format 12 and differs.

**`expected-empty.yaml`.** The `mode -> {table: reason}` convention (`tools/qa/zero_rows.py`).
The `dimensional:` section lists each declared table that exports empty, with its
census reason. Write `{}` if there is none, and say so in the header.

**Tests** (`tests/exporters/dimensional/test_init.py`, synthetic builder emit):
- `write_edges_emit` gains `follows`, a tracked fixed reference on `visit` to `visit`.
- `test_tracked_reference_to_a_fact_stays_a_correlation_candidate`:
  `{name: follows_id, correlation: prop__follows}` is among `fact_visit`'s candidates,
  and `follows_id` is not an active column.
  - **Mutant:** on a copy of `init.py` with line 280's `lines.append(...)` removed,
    this test fails. Restore and prove it with `cmp`.
- `test_fact_stub_any_kind_and_engine_kind_edges_stay_candidates`: its exact candidate
  list gains the `follows_id` entry in sidecar column order.
- All existing `test_init.py` tests pass.

**Gate (phase 1):**
1. Area suites, shuffled: `uv run pytest tests/exporters/dimensional tests/recipes tests/datasets tests/test_version_literal_hygiene.py`
   (about 2.5 min).
2. Real-emit evidence run on `~/.cache/forge-control/emits/5f64ab82/nhs/bundle`, once,
   after the overlay is final. Use `~/.claude/handoffs/control2/gate --exclusive
   /usr/bin/time -v timeout <n>` and record THP.
   - Dimensional export to DuckDB, with its peak.
   - `run_gates.sh --dataset <out> --config docs/examples/nhs/dimensional.yaml
     --bundle <emit> --expected-empty docs/examples/nhs/expected-empty.yaml`: 5/5.
     Use `timeout 600` (the determinism gate re-exports twice) and write the reason
     in the status file first.
   - The overlay check: a scratch script lists every `table` and `table.column` token
     in the overlay and asserts each is in `duckdb_columns()` of the export.
   - Triage figure: the unedited proposal peaked at 0.41 GiB. Development exports
     also go through `gate --exclusive`.

### Phase 2: The operational extract and the answer key

**Delivers:** `source.yaml` rewritten (ruling 3) and `base.yaml` rewritten (ruling 3),
with `expected-empty.yaml`'s `source:` and `base:` sections; each exported, gated and
peaked once.
**Demo:** `phase_2_nhs_source_base.py`: loads both configs with `load_export_config`
and prints their tables. It asserts:
- source declares no `sub_types` and no kind-vocabulary or `engine__` table name;
- `consultant` and its `versions` source carry the `ignore:` of decision 5, and no
  source table reads `engine__queue`;
- base has no `exclude`;
- `expected-empty.yaml`'s `base:` keys are exactly `engine__pairing` and
  `engine__waiter`, each reason naming the 0-row census.
**Contracts:** none.
**Steps:** `source (source.yaml, its section of expected-empty, the demo, its run) →
source (base.yaml, its section, its run; skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/nhs/source.yaml` |
| Modify | `docs/examples/nhs/base.yaml` |
| Modify | `docs/examples/nhs/expected-empty.yaml` |
| Create | `docs/sprints/nhs-examples/demos/phase_2_nhs_source_base.py` |
| Modify | `.claude/skills/export-config/SKILL.md` (only where it was wrong or silent) |

**`source.yaml`** (from `init --mode source`, the atlas and the skill; the trust's app
database):
- Ten type tables with domain names.
- The care records the proposal leaves commented, because they are the database's
  substance (decision 6):
  - `engine__decision` as the clinical event log, keyed and typed by
    `decision_type`;
  - its `bindings` as the junction from an event to the ward, test, drug, procedure
    or theatre it used;
  - `engine__booking` as appointments;
  - `consultant.capacity__holders` as consultant assignments.
- The `versions` events table as the audit log of tracked changes.
- Empty collections (every clinic's `free_list` and `supply_modulations`) are left
  out, with the census reason in the header.
- `ignore: [prop__capacity__queue]` on `consultant` and `ignore: [capacity__queue]`
  on its `versions` source stay (decision 5). The header says why.
- Header counts are queried on the emit.

**`base.yaml`** (the kind-shaped answer key):
- `exclude` nothing, so every engine kind ships, `engine__queue` (6) and the two
  empty kinds included.
- Domain table renames for the ten types; engine kinds keep their names; column
  renames where they help a reader. This follows security-logs' and parent-child's
  base configs.
- The header states the census and why the empty kinds ship.
- The dimensional guard `exclude: {kinds: [queue]}` does not exist in format 15 and
  is not carried over (ruling 3).

**`expected-empty.yaml`.**
- `source:` lists each declared table that exports empty.
- `base:` lists `engine__pairing` (0 rows: the world declares no match) and
  `engine__waiter` (0 rows: no demand ever went unmet, and the six consultant queues
  never held a waiter). Base ships no membership tables, so none needs an entry.

**Tests:** none new (configs). The demo checks the configs; the real runs are the
evidence.

**Gate (phase 2):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets` (about 1.4 min).
2. Real-emit evidence runs, each once: `gate --exclusive /usr/bin/time -v timeout <n>`,
   THP recorded.
   - The source export and `run_gates.sh --dataset ... --expected-empty ...`: 5/5.
     The triage measured the proposal at 1.36 GiB (gates 1.39). The event log adds
     118,764 rows. Use `timeout 900` for `run_gates` and write the reason in the
     status file.
   - The base export and `run_gates.sh`: 5/5.

### Phase 3: The live feed, its preset and the corrupted extract

**Delivers:** `stream.yaml` rewritten, `demo.yaml` rewritten with a fact→dimension
join, the demo-preset test running without a bundle, the nhs row of
`dev/demo/README.md`, and `corrupt.yaml` rewritten. The stream and the corrupt run go
once each.
**Demo:** `phase_3_nhs_stream_corrupt.py`:
- loads `stream.yaml` with `load_stream_config` and prints `build_topic_set`;
- asserts every `demo.yaml` join resolves against that set and equals the pinned
  list;
- loads `corrupt.yaml` through the corrupt config loader and prints its operations;
- asserts every target table is one of the 5f64ab82 sidecar's table names (a literal
  list in the demo, so it runs without the emit), and that none is a format-13 name.
**Contracts:** none.
**Steps:** `source (stream.yaml, demo.yaml, test_demo_presets.py, dev/demo README row,
the demo, the stream run) → source (corrupt.yaml with the corrupt-config skill, its
runs, skill feedback)`.

**Files:**
| Action | File |
|--------|------|
| Modify | `docs/examples/nhs/stream.yaml` |
| Modify | `docs/examples/nhs/demo.yaml` |
| Modify | `tests/recipes/test_demo_presets.py` |
| Modify | `dev/demo/README.md` (the nhs preset row only) |
| Modify | `docs/examples/nhs/corrupt.yaml` |
| Create | `docs/sprints/nhs-examples/demos/phase_3_nhs_stream_corrupt.py` |
| Modify | `.claude/skills/export-config/SKILL.md`, `.claude/skills/corrupt-config/SKILL.md` (only where wrong or silent) |

**`stream.yaml`** (from `init --mode streaming`, the atlas and the skill; decision 7):
- The trust's live feed under `nhs.*` topic names, which match the source extract's
  table words: patient state changes, appointments (`engine__booking` status),
  consultant allocation, and the clinical events if their payload carries the
  patient.
- Whether the three clinic books' `next_opening` drift streams is the author's call;
  the header records it.
- `ignore: [capacity__queue]` on the consultant stream, for the same reason as source.
- Header counts are measured from the emit.

**`demo.yaml`** (decision 8): joins from each fact topic that names a patient to
`nhs.patient`, for example `{fact: nhs.appointment, dim: nhs.patient}`. The header
rewrites "no fact→dimension edges" and lists the topic set.

**`test_demo_presets.py`** (decision 8):
- `test_demo_joins_resolve_against_topic_set` drops its bundle-absence skip:
  `build_topic_set` is a pure function of the config (`engine.py:2537`).
- The module docstring says so.
- `_EXPECTED_JOINS["nhs"]` pins the new joins.
- `test_entity_not_in_marketplace_topic_set` keeps its skip (sprint 5 rewrites it).
- Expected run: `[nhs]` passes. `[retail]`, `[ride-sharing]` and
  `[ride-sharing-marketplace]` report xfailed, failing at load as the ledger expects.
  No ledger edit.

**`corrupt.yaml`** (corrupt-config skill; decision 9):
- Teaches the same three lessons, on format-15 tables:
  - MNAR-missing ethnicity, weighted to emergency arrivals: `records__patient`,
    correlated on `prop__pathway_type`;
  - missing GP codes;
  - double-keyed appointments: `duplicate_rows` on `records__engine__booking`;
  - an ADT feed outage: `drop_events` on `history` where the patient's inpatient-spell
    journey (or every `state__*` journey the skill can target) changes.
- The rates are re-sized to the 5f64ab82 populations (15,313 patients, 9,554
  bookings), and the header gives the counts.

**Tests:** `tests/recipes/test_demo_presets.py` as above.

**Gate (phase 3):**
1. Area suites, shuffled: `uv run pytest tests/recipes tests/datasets` (about
   1.4 min). Read the summary line: the three ledgered preset cases are
   xfailed, not skipped.
2. Real-emit runs, each once, under `gate --exclusive /usr/bin/time -v timeout <n>`,
   with THP recorded:
   - `fabulexa-forge stream ... --fmt jsonl --fast` to a temp dir. The triage
     measured the proposal at 1.19 GiB.
   - `fabulexa-forge corrupt` with `corrupt.yaml`: exit 0, and `defects.json`
     declares every operation and the impacts intended.
   - The dimensional export of the corrupted output: exit 0. This checks the header's
     "compose it with any export config".

### Sprint end

The full `~/.claude/handoffs/control2/gate make check` runs once, on the final
committed tree. It is the ledger check and the acceptance gate. Expected: green, with
the five ledgered entries unchanged (three preset cases now xfailed instead of
skipped, plus the marketplace entity test and the datasets entry). For TRIAL.md,
record each phase gate's minutes and anything this run caught that a phase gate
missed.

## Gates and agent rules (RULES v2; binding on every agent this sprint runs)

- Area suites run in shuffled order. Never pass `-p no:randomly`, not even while
  debugging. Every phase that adds or renames a test file also runs
  `tests/test_version_literal_hygiene.py`. Name each suite run and its minutes in the
  phase note.
- Single tests and one-off scripts run under `timeout 300`. A longer bound needs its
  reason in `~/.claude/handoffs/forge-control/status/<session>.md` before the run
  starts. A timeout is a failure to diagnose.
- A background gate reports pytest's or make's own exit code, never a trailing
  `tee`'s. Read pytest's summary line before any commit.
- `make check` and a full pytest go through `~/.claude/handoffs/control2/gate`.
- Every real-emit run goes through `~/.claude/handoffs/control2/gate --exclusive`, one
  at a time: an export, stream or corrupt run, a gate run on its output, and every
  development export. So does every peak measurement.
  - Run at the default four DuckDB threads and the 3 GiB memory limit
    (`FABULEXA_FORGE_DUCKDB_THREADS` and `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset).
  - Take the peak from `/usr/bin/time -v`, with
    `cat /sys/kernel/mm/transparent_hugepage/enabled` recorded beside it.
  - Never `flock` the lock files.
  - Area suites, pre-commit and targeted pytest need no gate.
  - Each evidence run runs once; its output is its evidence.
- Behaviour is proven on synthetic builder emits (`tests/_support/sidecar_builder.py`,
  `write_emit`), as in phase 1's init test. This sprint adds no real-emit check that
  lacks a fast synthetic twin. The overlay check is a name lookup over an export,
  proven first by the phase 1 demo's config-level twin.
- Emits: `~/.cache/forge-control/emits/5f64ab82/nhs/bundle`, read only. Outputs go to
  a temp dir. Nothing under `docs/examples/*/exports` or `docs/examples/*/bundle` is
  committed.
- Phase reviews list every file of the diff they read and cite each claim's deciding
  test or run by file and line. Configs and READMEs are read in full. An approval
  without both is re-run.
- Parallel agents in one worktree get disjoint file lists.
- Kill by PID, never `pkill -f`. A mutant check edits a copy, or restores the file and
  proves it with `cmp`.
- `rm` only a literal path, or `"${VAR:?}"` of a variable set in the same command.
  Write `"${S:?}"/"${f:?}"`, never `$S/$f`. Never use a command substitution or a path
  read from a file, and never chain `rm` after another command.
- Never write a bare base-format version literal in a test or source file. Compare
  against `SUPPORTED_BASE_FORMAT_VERSION` (`test_version_literal_hygiene` refuses a
  bare literal).
- A DuckDB cursor does not inherit its connection's time zone; set it on the cursor.
- Write every config from the world's `init` proposal and `ATLAS.md`, with the skill
  and with domain table names, never converted from the format-13 file. Query header
  counts on the 5f64ab82 emit. Where a skill was wrong or silent, fix it in the same
  phase and say so in the phase note.
- Check a premise against the file before writing a claim on it (sprint 2's review
  7.3).
- Do not push, merge or tag. Never touch `~/projects/fabulexa_composite`,
  `~/projects/leos_claude_starter`, or `~/projects/fabulexa_complex_queries` (read
  only). No GitHub CI on sprint branches.

## Decisions

1. **Start from the dimensional proposal, but it has no live fact edges to start
   from.**
   - The brief's premise does not hold for nhs. This disagreement is reported.
   - Sprint 2 activated a fact-role *type's* constant references. Every nhs type is a
     dimension, so the proposal's only facts are the nine journey facts, which
     already carry `patient_id`, plus five commented engine-kind stubs.
   - Checked at planning: `init --mode dimensional` on the emit has no active fk
     outside the journey facts.
   - The care facts come from `engine__decision` filters and bindings, which are the
     author's work.
   - What would change it: an `init` that proposes engine-kind facts active, which
     the triage's vault finding already asks about for source.
2. **Keep complex_queries' nhs names where grain and meaning hold** (saas-billing's
   rule, decision 6 of sprint 2).
   - complex_queries vendors an nhs warehouse with ten exercises over 20 of its 31
     tables. Keeping the names makes the re-vendor a data change, not a rename
     exercise.
   - A name whose table changed meaning would mislead, so it changes, and the
     header says why.
   - Rejected: proposal names throughout. `fact_patient_ed_attendance` reads as one
     visit, not a state journey, and every exercise would break on names alone.
   - What would change it: complex_queries retiring its nhs track.
3. **`dim_appointment_book` (one dim over three clinic books) does not keep its
   name** unless one table can still hold it.
   - The three books are three types now, and a dimensional table reads one.
   - The header names the three tables that replace it.
   - Bookings reach their clinic through the any-kind `supply`, one fk per book type.
4. **`fact_pathway_state` becomes nine journey facts, `fact_<lifecycle>_state`, each
   with a `pathway` column from the grain's `property`.**
   - Options considered:
     - nine facts (chosen);
     - a `history_point` fact over one lifecycle only, which loses the other eight;
     - a `src/` grain over several properties: a new surface and a design doc
       (triage § Design doc or not), after the merge.
   - The `pathway` column makes the `UNION ALL` self-describing; teaching that union
     is a fair exercise. The `_state` suffix keeps the word students know from the
     old table.
   - Vault finding: no dimensional grain unions a type's lifecycle journeys into one
     fact.
   - What would change it: that grain landing.
5. **Keep `ignore: [prop__capacity__queue]` on `consultant` and its `versions`
   source.**
   - The extract is the trust's app database. The queue records hold six rows of
     engine configuration: every queue serves `consultant`, with discipline
     `priority`, `on_full: queue`, and one queue per specialty.
   - In this emit no patient ever waited: `engine__waiter` and the waiters collection
     are 0 rows.
   - `consultant.main_specialty` already shows which consultants share a queue, and
     `capacity__allocated` against `capacity__units` shows saturation.
   - Shipping the queue would add a table that teaches only the engine's settings,
     plus an empty junction.
   - Rejected: ship `engine__queue` as `specialty_queue` and keep the reference
     (consistent, but no lesson); `columns:` (opaque, the triage's ruling 4).
   - What would change it: a world whose queues hold waiters. ride-sharing has 840,
     so sprint 4 should weigh the opposite answer there.
6. **Source ships the clinical event log, its bindings, appointments and consultant
   assignments**, which the proposal leaves commented.
   - A hospital app database without encounters and appointments teaches nothing
     about care. The triage's vault finding (source init comments out every event
     log) is about `init`'s default, not this config.
   - Rejected: the proposal's types only.
7. **The stream's topics match the source extract's table words** (the old header's
   parity rule, kept because a consumer joins the feed against the app database).
   For that reason phase 3 follows phase 2.
8. **nhs's preset gains joins, and the join test stops skipping.**
   - nhs's `demo.yaml` is not one of the four ledgered entries:
     `test_demo_joins_resolve_against_topic_set[nhs]` is unledgered and skips without
     a bundle. So the sprint takes no ledger entry and proves nhs by making the test
     run without a bundle.
   - `build_topic_set` reads only the config (`engine.py:2537`), which answers the
     triage's decision-13 question. The skip guarded nothing.
   - Lifting the skip turns the three ledgered cases from skipped into strict
     expected failures. They fail at load, so the ledger stays exact and sprints 4–5
     still remove them.
   - Joins: the old preset had none because its config had no fact→dimension edge.
     Format 15's bookings name their patient, so the preset now shows what the mixer
     demo exists for: a dimension strip that lags drives the join's null rate up.
   - Rejected: leaving the skip (nhs unproven in every worktree); copying the bundle
     into the worktree (proves it locally only).
   - Moved earlier, not dropped: sprint 4's "drop the skip".
9. **corrupt keeps its three lessons on format-15 tables** and adds one run that
   exports the corrupted output.
   - The header claims the output composes with any export config; that claim now
     has a run behind it.
   - Rejected: new lessons. The current dose already covers missing data, duplicates
     and lost events, the three defect families a teacher wants first.
10. **The overlay is checked twice by name:** once against the config (demo, no emit
    needed) and once against the real export (a scratch check in the evidence run).
    - Its derivations are SQL a student runs, and a stale name is the likeliest way
      for it to break.
    - Rejected: running complex_queries' reference query. It names format-12 tables,
      and the re-vendor is complex_queries' step.
11. **The empty kinds base ships are `engine__pairing` and `engine__waiter`.**
    `engine__queue` has 6 rows and `engine__booking` 9,554. Base ships no membership
    table, so none of the ten empty tables needs an entry (12 membership tables, 8
    empty and 4 populated, plus 2 empty records tables).
12. **Three phases: warehouse, then extract and answer key, then feed, preset and
    corruption.**
    - The warehouse is the biggest unknown (the triage's risk), and it carries the
      `init` test.
    - The stream follows source (decision 7).
    - Each phase has two fresh-context steps: the large config before the smaller
      work.
13. **The emit is read from the cache path**, as in sprint 2's decision 12.
    `run_gates.sh` takes `--bundle`.
14. **`demo.yaml` is pack content, but the pack builder does not carry it today.** It
    packs the entry's configs and the overlay and supplements they name. Whether the
    nhs entry ships the preset is sprint 5's manifest step. This sprint writes the
    preset to pack quality.
15. **The `init.py:280` test reaches the branch through a tracked fixed reference to
    a fact type** on `write_edges_emit`.
    - A tracked reference stays a candidate on a fact stub (sprint 2's decision 4),
      so it is the one reachable path that does not overlap the active-edge rule.
    - nhs reaches the same branch through `engine__booking.rebooked_from` (a reference
      into a fact-role engine kind), but its stub is commented. A synthetic type is
      the clearer fixture.

## What Doesn't Change

- `src/` entirely: the reader, the builder, `exporters/`, the config models, `init`.
- `tools/qa/*` and `run_gates.sh`.
- The port ledger (five entries) and `src/fabulexa_forge/datasets/manifest.yaml`.
- Every other world's files; `dev/demo/README.md` outside the nhs row.
- complex_queries (read only).

## Module Changes Summary

| File | Change |
|------|--------|
| `tests/exporters/dimensional/test_init.py` | `follows` edge; correlation-candidate test; exact list updated |
| `docs/examples/nhs/dimensional.yaml` | Rewritten from `init` and the atlas; complex_queries' names where they hold |
| `docs/examples/nhs/README-overlay.md` | Rewritten for the format-15 warehouse |
| `docs/examples/nhs/expected-empty.yaml` | New: dimensional, source, base sections |
| `docs/examples/nhs/source.yaml` | Rewritten (ruling 3): domain tables, event log, appointments, `ignore:` kept |
| `docs/examples/nhs/base.yaml` | Rewritten: excludes nothing, domain renames |
| `docs/examples/nhs/stream.yaml` | Rewritten: `nhs.*` topics in source's words |
| `docs/examples/nhs/demo.yaml` | Fact→patient joins |
| `tests/recipes/test_demo_presets.py` | Join test runs without a bundle; nhs joins pinned |
| `dev/demo/README.md` | nhs preset row |
| `docs/examples/nhs/corrupt.yaml` | Same three lessons on format-15 tables |
| `.claude/skills/export-config/SKILL.md`, `.claude/skills/corrupt-config/SKILL.md` | Where wrong or silent |
| `docs/sprints/nhs-examples/demos/phase_{1,2,3}_*.py` | Phase demos |
