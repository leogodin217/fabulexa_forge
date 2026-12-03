# Doc 3 cut: source and base over declared record types

Design: `docs/architecture/pending/source-and-base-over-declared-types.md` (cited below
as "the doc"). Four sprints, in order; each is accepted and tagged before the next is
planned. Every sprint's phases are held to `make check` (lint, mypy strict over `src`,
the whole suite with the port ledger in force), run through
`~/.claude/handoffs/control2/gate`. The real-emit check (the doc's § Real-emit check,
Decision 23, claim 77) follows sprint 4 and is not a sprint of this cut: control runs
it on security-logs' published emit at composite `d03cd379`.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `any-kind-folds-and-trail` | The spanning fixture moved to `tests/_support/` and extended (a zero-row engine kind owning a collection; a `slice_only` write that takes `last_mutation_sim_time` past the trail); the recorded-trail resident with both entry points, composed by the truncated records presenter; the any-kind pair in state-at (both entry points), row-state-events and `resolve_stream_columns`; streaming's skip of the fold's `ref_kind__` columns (Decision 25); the state-at, state-at end and row-state-events tests rebuilt on the builder | — | 2.5 h |
| 2 | `base-over-declared-types` | `column_target_kinds`; base's `origin` / `origin_number`, any-kind pair and per-row key over declared targets (Decision 24), `exclude` as one list, the absent-target branch and its notice deleted; the trace gate on base's new grammar and columns; the five gates on a base export of the fixture; every base test rebuilt; the `base` ledger area emptied | 1 | 2 h |
| 3 | `source-columns-and-selection` | The reader's membership locator (dimensional delegates); `declared_domain` moved to the shared layer; source's referencing columns over declared targets with the rendered-type rule; the contract-added columns (`origin`, `origin_number`, `<p>`/`<p>_kind`, `join_index` and the junction order); `where` on source column names with the widened domain notice; the event log's any-kind pairs and null-entry drops; `updated_at` as the recorded trail; `SourceHistoryTrackedRequired` deleted; the plan, where, render, event-log and provenance tests rebuilt | 2 | 4 h |
| 4 | `source-identity-and-init` | `elected_key_counts`; source's `elected-key-duplicate` notice over identity relations (Decisions 13, 26, 28, 29, 31, 32); identity lookups one row per `record_id` and state-table identity from its own row (Decision 33); `init --mode source` from the registries; determinism; the five gates on a source export of the fixture; the election, value-election, engine and init tests and the source CLI cases rebuilt; the `source` ledger area emptied | 3 | 3 h |

Why this order: the fold change comes first because both modes compose it and three
shipped consumers (streaming, playback, source's event log) read it; landing it alone
lets its gate be the derivations, streaming and playback suites. It is invisible to
base and source until their ports: both select fold columns by name, so the new kind
column is ignored and only the tracked any-kind id is corrected. The reader locator
and `column_target_kinds` are not in sprint 1: each lands with its first consumer
(`column_target_kinds` with base's any-kind keys, the locator with source's
`membership:` declaration), so no sprint adds a function nothing calls. Base goes
before source because it is small (77 ledgered tests) and needs only the fold and the
declared targets; source then reuses `column_target_kinds`. Source is two sprints,
split on test-file ownership: sprint 3 rebuilds the files about what a table or the
log carries and which rows it selects; sprint 4 rebuilds the files about identity
(elections, the engine's write path, `init`), which the elected-key notice and
Decision 33 change.

Estimates are calibrated on Doc 2, whose five sprints took 3.6, 3.2, 1.3, 0.3 and
0.75 h against 3.5, 4.5, 3, 1 and 2 h planned. Total 11.5 h.

## Claims

The doc's 79 claims (77 at convergence; 78 and 79 added by this cut's doc fixes),
with the sprint that decides each. A claim split across modes is decided in parts.

| Doc section | Claims | Sprint |
|---|---|---|
| Folds (§ Any-kind references in the folds) | 1–8 | S1 |
| Recorded trail, entry points one row per `record_id` | 42 (entry-point half) | S1 |
| Declared targets: `column_target_kinds` | 9 | S2 |
| Empty kinds, never-started lifecycles: base | 54, 55 (base halves) | S2 |
| Base (§ Base) | 56–66, 67 (base half) | S2 |
| Determinism: base | 75 (base half) | S2 |
| QA gates | 78; 79 (base half) | S2 |
| Declared targets in source renders | 10–13 | S3 |
| Source columns (§ Source: presenting the contract-added columns) | 14–22 | S3 |
| Source row selection, domain notice | 23–32 | S3 |
| Source event log | 33–39 | S3 |
| `updated_at` | 40, 41; 42 (source state-table half) | S3 |
| Empty kinds, never-started lifecycles: source | 54, 55 (source halves) | S3 |
| `SourceHistoryTrackedRequired` deleted | 67 (source half) | S3 |
| Reader and locator | 68, 69 | S3 |
| Elected-key notice; identity one row per record | 43–53 | S4 |
| `init --mode source` | 70–74 | S4 |
| Determinism: source | 75 (source half) | S4 |
| Ledger and no hand-built emits | 76 | S4 (S1–S3 each leave their own files compliant; S4 closes the claim) |
| QA gates on a source export | 79 (source half) | S4 |
| Real-emit check | 77 | control, after S4 |

Count: S1 9 (one in part), S2 18 (five in part), S3 38 (four in part), S4 19 (two in
part), control 1; the six split claims are counted in each sprint that decides a part.

## Ledger entries each sprint takes

| Sprint | Own area | Other areas |
|---|---|---|
| S1 | — | derivations: all of `test_state_at.py` (22), `test_state_at_end.py` (14), `test_row_state_events.py` (43) |
| S2 | base: all 77 (`test_election_renders`, `test_engine`, `test_provenance`, `test_reference_keys`, `test_renders`, `test_value_election_renders`); the area is empty at S2's end | cli: `test_cli_export.py::test_cmd_export_base_mode_duckdb_success`, `::test_cmd_export_base_mode_from_to_supported` |
| S3 | source: `test_plan` (71), `test_where_plan` (30), `test_renders` (33), `test_events_render` (27), `test_provenance` (16) | — |
| S4 | source: `test_election_plan` (6), `test_election_renders` (8), `test_value_election_events` (19), `test_value_election_plan` (12), `test_value_election_renders` (6), `test_engine` (15), `test_init` (15) — 81 at S4's planning; the area is empty at S4's end | cli: the seven `test_cmd_export_source_mode_*` cases and `test_main_export_source_mode_dispatches` of `test_cli_export.py`; `test_cli_init.py::test_mode_source_dispatches_to_source_engine`. exporters: the seven `TestBuildIdentityTranslationSql` / `TestCheckElectedKeyUnique` cases of `test_election.py` (added at S4's planning: S4 changes both functions) |

A rebuilt test that still fails for another area's reason (incremental threading,
playback, companion, recipes) moves to that area's list, never silenced (the doc's
Decision 22). Any other test a sprint makes pass (XPASS strict) is removed by that
sprint. `tests/derivations/_fixtures.py` stays: the ledgered record-index and
presentation-key tests import it (the doc's § Tests and the port ledger). Recipes stay
for plan section 5.

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| `make check` through `~/.claude/handoffs/control2/gate`, every phase | 1–4 | Lint and mypy strict over `src` are clean, and every test passes except the ledgered ones, which fail as expected; strictness plus the stale-id check prove the ledger exact in both directions |
| The derivations, streaming and playback suites (`tests/derivations tests/exporters/streaming tests/playback`), every phase | 1 | The fold change keeps every shipped fold consumer that runs today green, and the rebuilt fold tests guard the folds' unchanged behavior |
| The spanning fixture's own test, every phase from the phase that moves it | 1–4 | The shared fixture stays conformant (all nineteen checks) after each extension |
| `tests/qa` through the gate script, every phase from the phase that adds the run | 2, 4 | The five gates pass on a base (S2) and a source (S4) export of the fixture before control points them at a composite emit |
| No `base:` key in `tests/port_ledger.yaml` at S2's end; no `source:` key at S4's end | 2, 4 | The doc's "empties the `source` and `base` ledger areas" (claim 76) |
| No `reference-key-target-absent` or `SourceHistoryTrackedRequired` in `src/` at S2's and S3's ends | 2, 3 | The retired branches are gone (claim 67); absence by search, not a test |
| CI on the pushed commit (control) | 1–4 | The "lint + typecheck + test" and Kafka rig jobs are as green as the ledger says |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | 1–4 | The sprint built what it claims |

Every phase review lists each file of the diff it read and cites, for each claim of
the phase, the deciding test by file and line; an approval without that list is
re-run, not counted.

## What sprint 4 leaves for the real-emit check

The doc's § Real-emit check needs, and the cut delivers: `validate` on a format-15
emit (Doc 1); `init --mode source` whose active part exports unedited with every
active table named for a type (S4, claims 70–74, and the CLI dispatch case); source
and base each exporting to DuckDB and CSV deterministically (S2 and S4, claim 75; the
CLI export cases rebuilt); `where: {origin: …}` splits with disjoint events sources
(S3, 23, 27); the any-kind `subject` / `subject_kind` pair and base's `subject_key`
(S2, 58; S3, 15); the junction's `join_index` (S3, 20, 21); no `[null, null]` create
entry (S3, 36–38); `updated_at` as the trail (S3, 40, 41); the elected-key notice
silent on a conformant emit (S4, 44); the five QA gates on source and base datasets,
with a mode-keyed `expected-empty.yaml` allowlist exercised by base's zero-row engine
kind (S2 and S4, 78, 79). The check's own outputs (`docs/examples/security-logs/`
`source.yaml`, `base.yaml` and the `expected-empty.yaml` entries) and its memory
measurement (Decision 21) are control's, not a sprint's.
