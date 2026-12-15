# Sprint lifecycle-selection: evidence

Sprint 2 of 3 of the S1 design (`docs/architecture/pending/lifecycle-selection-and-predicates.md`).
Plan 67bbe7b from main 146a515. Sessions: s1s2-impl (phases 1-3), s1s2-impl-b (phases 4-7, review, sprint end).

## Commits

| Commit | Cause |
|---|---|
| 5d02143 | Phase 1: `state` on source state tables |
| bc5c49c | Phase 2: `state` on the dimensional records grain |
| bb6aa20 | Phase 3: the selection-aware fold, kind streams, stream seek |
| dab7d50 | Phase 4: source events sources and the gate |
| 34d595e | Phase 5: the journey grain and `init` |
| 3b26090 | Phase 6: nhs `fact_pathway_state` and the skill |
| 852606b | Phase 7: cleanup (findings 1-5, 7, 8, 10, 11, 13, 16, F2) |
| 9c5c0f6 | Sprint review cycle 1: the dead intervals derivation moved to a test oracle; 6 small findings |
| aeac293 | Sprint review cycle 2: a negative test for Claim 17's image comparison |
| 4740940 | Sprint-end docs from the real-emit runs (corrupt.yaml, README, profile, domain-reading) |
| 163488a | Journey grain: multi-part spec, lifecycle-major order (the +68% peak; control ruling, option 2) |
| 56261a3 | Journey order: run / sim_time and tie-breaker tests (option-2 review) |

## Gates (union, `-n 6`, shuffled, through control2/gate; hygiene pair 14 passed each time)

| Step | Passed | Minutes |
|---|---|---|
| P1 | 7774 | 5.0 |
| P2 | 7803 | 5.0 |
| P3 | 7879 | 4.5 |
| P4 | 7897 | 5.2 |
| P5 | 7933 | 5.2 |
| P6 | 7933 | 4.5 |
| P7 (+tests/qa/test_trace_domain.py) | 7951 | 4.8 |
| Review cycle 1 | 7955 | 4.3 |
| Review cycle 2 | 7956 | 4.8 |
| Option 2 (+tests/writers) | 8022 | 4.3 |
| Option 2, the suites outside the union (corrupters, compare, datasets, the other CLI tests) | 2100 | 2.8 |
| Order tests | 8024 | 4.3 |

Breach: the option-2 implementer ran the full suite locally once (10,271 passed, 14 skipped), against the brief's
"no local full suite". Nothing depends on it; CI is the integration check.

## Claims -> deciding test -> mutant killed

Every citation is the `def` line of the deciding test at HEAD.

| Claim | Deciding test | Mutant killed |
|---|---|---|
| 9 | tests/exporters/test_state_checks.py:144, :158, :183 | not_in elements; selects nothing; `[null]` typed |
| 10 | test_state_checks.py:302 (every mode); tests/exporters/source/test_state_tables.py:266; tests/exporters/dimensional/test_records_state.py:264 | constant gate before the state key |
| 11 | test_state_checks.py:125, :192; tests/config/test_state_selection.py:102; test_records_state.py:187; tests/exporters/source/test_state_events_sources.py:290; tests/exporters/streaming/test_state_split_streams.py:350 | state never checked |
| 13 | test_state_tables.py:96, :119; test_records_state.py:292, :308, :341 | selection at the wrong horizon |
| 14 | test_state_tables.py:133; test_records_state.py:358, :381, :396 (incremental driver) | `_source_variance` treats state invariant; writer appends |
| 15 | test_records_state.py:434 | FK closure ignores the selection |
| 16 | tests/derivations/test_state_selection_fold.py:331, :361, :396; test_state_split_streams.py:161 | enter/exit misclassified |
| 17 | test_state_split_streams.py:217 (every horizon, clean and corrupted), :237 (wrong enter image) | drop exit `d`; image comparison off |
| 18 | test_state_events_sources.py:142, :152, :178, :208; tests/playback/test_stream_seek_state.py:98 | exit as update; destroy filter; tape's-end selection |
| 19 | test_stream_seek_state.py:81, :98 | seek ignores the selection |
| 20 | tests/exporters/source/test_events_gate_forms.py:221, :245 | gate ignores `state`; wrong pair named |
| 21 | test_state_selection_fold.py:506 | tape's-end `r` classified by the selection |
| 22 | tests/derivations/test_journey.py:276, :282, :322, :344, :354, :388 | intervals over state alone; keep run 0 |
| 23 (fixture) | tests/exporters/dimensional/test_nhs_pathway_state.py:82, :111; tests/recipes/test_example_configs.py | no run >= 1 filter; record-major order |
| 24 | tests/exporters/dimensional/test_journey_grain.py:932 | lifecycle label |
| 25 | tests/exporters/dimensional/test_init.py:269, :294, :1072, :1123 | one stub per lifecycle; first lifecycle only |
| 29 | test_state_selection_fold.py:345, :484 | enter after the deactivation's `d` |
| 30 | test_state_selection_fold.py:558 | |
| 33 | test_journey_grain.py:713, :727 | gloss from the first lifecycle |
| 34 | test_state_tables.py:310, :344; test_records_state.py:493, :518, :541; test_state_events_sources.py:242, :252; test_state_split_streams.py:310, :331 | absent column ignored; type-2 empty wrap skipped |
| Journey row order | test_journey_grain.py:570, :588, :619; test_nhs_pathway_state.py:82 | config list order; run/sim_time swap; tie-breakers dropped; record-major |
| Journey peak | test_journey_grain.py:983 (9 vs 1 lifecycle within 2x; 6.76x before) | single-union query |
| Multi-part executors | tests/exporters/test_query_spec.py:346, :373; tests/writers/test_csv.py:364; tests/writers/test_duckdb.py:282; tests/writers/test_duckdb_window.py:646; test_journey_grain.py:1059, :1076, :1093, :1112, :1125; tests/exporters/test_edge_render.py:596; tests/exporters/test_date_dimension.py:339 | cross-part key repeat |
| FK into a journey table refused | test_journey_grain.py:834 | |
| trace_domain journey grain | tests/qa/test_trace_domain.py:320, :340 | journey branch off; state on run__ |

The real halves of Claims 1, 17, 23 and 28 are the sprint-end runs below.

## Compare (Claims 1, 28)

Capture at 146a515 (detached worktree s2-baseline-146a515), compare at 9c5c0f6 (src then as final except the
journey order): 22 runs, kit status 1 by design.
- 6 base and 5 stream runs: match.
- 5 source and 5 non-nhs dimensional runs: DIFFERS, manifest only. Content-checked by exporting both trees:
  each manifest moves only by `state: null` (source `tables` and `events.sources`; dimensional `source`) and
  `lifecycles: null` (dimensional); zero other paths.
- nhs dimensional: the nine `fact_*_state` tables (311,149 rows) gone; `fact_pathway_state` new, 187,301 rows
  (34,992 / 43,140 / 16,031 / 25,262 / 27,246 / 17,493 / 10,074 / 8,412 / 4,651, as predicted); readme and
  manifest move; the 33 other tables' manifest entries and CSVs identical; every common config declaration
  differs only by `state` / `lifecycles` null.
- After option 2 (163488a): `fact_pathway_state` rows set-equal to the 9c5c0f6 export (typed EXCEPT ALL, 0 both
  ways), lifecycle-major in registry order. Prediction now: order differs within the table, content identical.

## Echo check (Decision 26)

`~/.claude/handoffs/s1-design/compare/echo_check_s2.py`, final tree: 47/47 equal (nhs dimensional on the baseline
text, 5 + 5 published configs, 27 dimensional and 9 source recipes). Mutant (the move forgets `events.sources`)
killed on two recipes.

## Real-emit runs (4a284c048 emit; THP `always [madvise] never`; each first on a synthetic emit with a mutant killed)

| Run | Command (gate --exclusive) | Exit | Wall | Peak | Median |
|---|---|---|---|---|---|
| nhs dimensional (aeac293) | real-emit/nhs_dimensional.sh: export, key, run_gates, readme_sql, profile | 0 (0 failed steps) | export 4.37 s | 0.73 GiB | 7 s, 0.44 GiB |
| security-logs state split (aeac293) | real-emit/seclogs_state_split.sh | 0 | stream 8.68 s, compare 10.6 s | 0.97 / 2.31 GiB | stream 5 s, 0.75 GiB (other config, reference) |
| nhs corrupted (aeac293) | real-emit/nhs_corrupted.sh | 0 | corrupt 7.2 s, export 4.2 s | 1.53 / 0.74 GiB | |
| nhs dimensional, final tree 4740940 | clean_identity.py capture | 0 | 6.80 s | 0.74 GiB (+68%) | 7 s, 0.44 GiB |
| nhs dimensional, final tree 56261a3 | clean_identity.py capture | 0 | 6.91 s (-1%) | 0.41 GiB (-7%) | 7 s, 0.44 GiB |

- nhs dimensional: 187,301 rows, key (patient_id, pathway_type, episode_number, entered_sim_time) unique,
  per-lifecycle counts exact; run_gates scd2/refs/trace/zero PASS; readme_sql and profile pass.
  Synthetic mutant: the cut's (key without episode_number) does not kill on clean data; key on
  (patient, pathway, state) repeats on a run restart (killed).
- security-logs: 0 mismatches over 4 horizons (1/4, 1/2, 3/4, tape's end) x 2 topics; 43,272 enters and exits.
  Synthetic mutant (drop exits) killed with 5 mismatches.
- nhs corrupted: `fact_pathway_state` 187,263 rows, 38 short of clean, all inpatient_spell; no duplicate keys.
- Peaks all under 4 GiB.

## Decisions

Phases 1-3 (s1s2-impl): I1-I6 as in HANDOFF (state renders read cells with no horizon; missing state column
rules; type-2 dims render every version; fold classified per sub-event; u-then-d at a co-instant deactivation;
streaming absent-key rule mirrors source).

- D4 (P4): an exit is the fold's `d` at a non-deactivation class; create-then-deactivation-update ids are
  consecutive only when no other same-item_type record has an event at that instant (order key unchanged;
  docstring says so). Alternative (a new order key) lost: it would move every source log.
- D5 (P5): the declared values travel on `ColumnProvenance.channel` (query_spec.py, dictionary.py) rather than a
  TableReport change; the grain keeps `reconcile_at=None` as history_interval does.
- D6 (P6): the cut's Claim 23 mutant does not kill; the killing mutant is the key on (patient, pathway, state).
- D7 (orchestration): phase 5's author groups and phase 7's cleanup ran as parallel agents with disjoint files.
- D8 (review): `build_state_selection_intervals_sql` had no production caller (the fold classifies per
  sub-event); moved to tests/_support as the fold's oracle rather than deleted (keeps an independent check of the
  fold's spans) or kept in src (dead code, principle 8). Closed finding 6's import cycle with it.
- D9 (sprint end): tools/qa/trace_domain.py's missing journey grain was sprint-caused (found by the synthetic
  rehearsal); fixed in the sprint.
- D10 (control ruling): the journey peak. Option 1 (stage each arm in a writable scratch database through every
  executor, keeping record-major order) lost to option 2 (multi-part spec, lifecycle-major order): about 3 h of
  scratch staging through every executor to keep an order nobody reads yet. Option C (per-lifecycle nhs tables)
  out under ruling 13.
- D11: an `fk` into a journey-grain table is refused at load (`FkIntoJourneyTable`). Its population would
  rebuild the union (312 vs 43 MiB measured), and a journey row is an interval, not the record an fk names. The
  spec contracted only fks from the journey row to its record.

## Findings (opened in the sprint's area -> closed)

| # | Finding | Size | Closed |
|---|---|---|---|
| 1 | state_selection.py imported private `_sql_literal` | small | 852606b |
| 2 | StateColumnAsWhereKey doubled quote | small | 852606b |
| 3 | no type-2 dim test on a marked bundle without the state column | small | 852606b |
| 4 | Claim 14 not through the incremental driver | small | 852606b |
| 5 | test modules imported fixtures from other test modules | small | 852606b |
| 6 | in-function import dodging a cycle | medium -> closed by D8 | 9c5c0f6 |
| F2 | StreamWhereColumnUnresolved docstring | small | 852606b |
| 7 | events-gate refusal did not name both sources | small | 852606b |
| 8 | same-instant create/update adjacency undocumented | small | 852606b |
| 10 | weak two-lifecycle init test | small | 852606b |
| 11 | mislabelled Claim 33 tests | small | 852606b |
| 13 | single-caller `journey_lifecycle_options` | small | 852606b |
| 16 | trace_domain lacked the journey grain | small (sprint-caused) | 852606b |
| R1 | dead `build_state_selection_intervals_sql` (review blocker) | medium | 9c5c0f6 |
| R2 | unreachable `where is None` branch | small | 9c5c0f6 |
| R6/R7 | journey FK-population and count arms untested | small | 9c5c0f6 |
| R9 | resolve_stream_selection docstring error name | small | 9c5c0f6 |
| C23 | no pytest for fact_pathway_state's key | small | 9c5c0f6 |
| C17 | split comparison ignored row images; then no negative test | small | 9c5c0f6, aeac293 |
| P | journey grain peak +68% | large (ruled fixed) | 163488a |
| O1 | journey order below lifecycle/record untested | small | 56261a3 |
| O2 | misleading local in `_duplicate_key_count` | small | 56261a3 |

Will not fix (recorded): 9 (plan.py discards typed forms for state tables; harmless), 12 (phase 5 demo
duplicates fixture; the sprint dir is deleted), 14 (`journey_lifecycles` re-resolved; cheap), review 3
(per-mode resolver twins, decision I6), review 4 (single-caller CTE builders name stages of a long builder).
To the S1 fold: review 8 (the spec prescribed the intervals derivation the fold does not read), review 10 (the
StateColumnAsWhereKey wording), the journey row order for dimensional.md's grain row-order table.
Open in the area after the sprint: none.
