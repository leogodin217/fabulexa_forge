# S5 cut: every declared defect visible in each export mode

Design: `docs/architecture/pending/defects-visible-in-every-mode.md` (cited below as
"the doc"), merged to main as PR #93 after one review round and a probe. Five sprints,
in order; each is planned only after the one before it is accepted and merged. The
real-emit check (the doc's § Evidence, Claim 23) follows sprint 5 and is not a
sprint of this cut: control runs it with the kit sprint 5 leaves.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `defects-visible-1` (`duplicate_rows`) | A total row order in the dimensional history-point and membership grains (the nhs finding); the clean-identity test (fixture goldens for every mode, and a published-world baseline kit); the reference path one row per anchor records row on a records grain, hop targets and other anchors one per `record_id` reading the least of disagreeing copies; the membership edge one per `(owner, join_index)`; base's series-less fill one value per record; the drip's `window-key-duplicate` fallback on a marked bundle | — | 5.5 h |
| 2 | Orphan keys | `delete_rows` and `dangle_reference` record orphan keys (the mint's wider absence domain; a deleted copy with a surviving sibling records none); the base-emit writer's `orphan_keys` and its carry of earlier entries; the chained-run id universe and index high-water mark; `defects.json` version 3 (`orphan_key`, schema regenerated); `Sidecar.orphan_keys` and the reader's conflict refusal; a spanning variant with `presentation_id` kinds (one `VARCHAR`, one integer); the spanning fixture itself stays unchanged, so the clean-identity goldens stay valid | 1 | 3.5 h |
| 3 | Unresolved references | The shared edge render (`EdgeRender`, `build_edge_render`) in source, base, dimensional (`resolved` / `resolved_exists`, population closure kept), streaming and tier-2 shapes; the truncated presenter's `ref_index__` order; every identity relation a translated site joins one per `record_id` (least key); the `reference-unrenderable` notice; the elected-key guard as a notice on marked bundles in base, dimensional and streaming (streaming's guard moved to a pre-pass) | 2 | 5 h |
| 4 | Same-instant ties | The always-ranked carry (`probe_tie_column`, *k* over the change scope); `tie_ordinal` in row-state-events and versioned-intervals; the source log's tie order and empty `update`; streaming and playback sub-event order; zero-length versions and their drip fallback; the fold SQL goldens and the ordinal-window profile guard revised; tied fixtures re-based; Decision 12's peak measurement | 1 | 4 h |
| 5 | Tape's-end authority | Records-cell snapshots past `slice_at` (state-at, truncated presenter, base, source state, playback `snapshot`); base's fill removed; `reconcile` in row-state-events (streaming live rows, tier 1 every row, the copy order at `r`) and versioned-intervals (SCD-2 per records row); `r` in whole-tape plays and both formats; the algebra's new condition and the replay model's ⊕ for `r`; post-slice fixtures re-based; Decision 12's peak measurement again; the real-emit kit | 1, 3, 4 | 5.5 h |

Why this order (the doc's Decision 17, with two moves). Duplicates go first because
the base crash goes first, and the drip fallback sprints 4 and 5 rely on lands with
them. Orphan keys precede rendering, which reads them. Rendering reaches every mode
but no fold; ties and authority both rewrite the fold, ties first because they change
ordering only. Sprint 5 depends on 3 because a closing `r`'s after-image is a cell
site, and on 4 because the closing version ranks after every tied row.

Moves from the doc's proposed cut: the identity relations one per `record_id` go from
sprint 1 to sprint 3 (cut decision 3), and the dimensional total order joins sprint 1
(control's ruling). Sprints 2 and 4 are independent of each other; the order above
keeps one fold-free sprint between the duplicate rules and the fold rewrites.

Estimates are calibrated on the format-19 sprints (about 0.8 of plan). Total 23.5 h
planned; expected actual about 19 h.

## Claims

The doc's 26 claims, with the sprint that decides each. A claim split across sprints
is decided in parts. Claim 22 (each behaviour on a synthetic fixture, each test
killing a mutant) holds in every sprint for that sprint's claims.

| Claims | Sprint | Part |
|---|---|---|
| 1 | 1, held by 2–5 | S1 lands the clean-identity test over Claim 1's inputs in every mode; every later sprint keeps it green unedited |
| 2 | 1, 3, 4, 5 | S1: no `window-key-duplicate` on clean inputs. S3: no `reference-unrenderable`. S4: every fold row `tie_ordinal` 1. S5: no `r`, no closing version; zero reconciling rows on every clean published world |
| 3, 12, 13, 14 | 4 | — |
| 4, 5, 6, 8, 9, 10, 11, 25 | 3 | Claims 5 and 6's presentation halves read sprint 2's extended fixture |
| 7 | 2 | — |
| 15, 16, 17, 18, 19 | 5 | — |
| 20 | 1, 5 | S1: the minimal fill (one value per record). S5: the same exports with the fill removed |
| 21 | 1, 3 | S1: one extra row per duplicated anchor, none per duplicated target, the least lookup value, each copy's own reference under a `record_id` surface. S3: each copy's own key under `record_index` / `presentation_id` (the cell site) |
| 24 | 1, 4, 5 | S1: a duplicated record. S4: zero-length versions. S5: closing versions |
| 26 | 1 | — |
| 23 | control, after 5 | The real-emit check |

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| The phase's area suites, shuffled (never `-p no:randomly`), named with minutes in the phase note; pre-commit on the touched files | every phase | The phase's own surfaces are green in random order, so no fixture leaks state between tests |
| `tests/test_version_literal_hygiene.py` | every phase that adds or renames a test file | No bare base-format version literal entered a test |
| `~/.claude/handoffs/control2/gate make check` in the phase that lands a shared surface (derivations, key election, the reader's sidecar, the fixture builder, every exporter) | 1 (P3), 2, 3, 4, 5 | Lint and mypy strict are clean and the whole suite passes after a change other areas compose |
| `gate make check` once on the final committed tree | every sprint end | The sprint holds across areas; anything it caught that a phase gate missed goes to TRIAL.md |
| The clean-identity golden test (`tests/integration/test_clean_identity.py`, inside `make check`), never edited after S1 P2 | 1–5 | Claim 1: conformant output, notices and exit status byte-identical to the starting tree in every mode |
| The published-world identity compare, one `gate --exclusive` run per (world, config), THP and peak recorded | every sprint end | Clean exports of the nine published worlds are byte-identical to the sprint-1 baseline, and peak under 4 GiB |
| Decision 12's peaks: median of three under `gate --exclusive` at the sprint's start and end tree, nhs and security-logs, every carry-composing export (source, streaming, dimensional with SCD-2 or `history_interval`); its script first proven on a synthetic emit with a mutant killed | 4, 5 | No carry-composing export rises over 20% or past 4 GiB (the doc's trigger) |
| The manifest JSON Schema drift guard and `defects.json` version | 2 | Version 3 is the published schema, regenerated from the models |
| The real-emit kit's self-tests (each script on a synthetic emit, a mutant killed), with COMMANDS.md naming each item's command, expected result and bound | 5 | Control's real-emit check meets real data only after its checker has been proven |
| Control's Kafka rig (`make kafka-up`, `gate make kafka-it`, `make kafka-down`) | every acceptance | Streaming deliveries hold on a real broker |
| Each claim mapped to a test or listed as a gap | every sprint's delivery check | The sprint built what it claims |

Real-emit measurements inside a sprint come from `~/.cache/forge-control/emits/4a284c048/`
only, each after a synthetic-emit test with a killed mutant. Phase reviews list each file
of the diff they read and cite each claim's deciding test by file and line.

## The probe's 47 suite failures

The probe's prototype of every clean-touching rule failed 47 tests of the area suites
(the doc's § Probe). Re-run per rule subset on main 9bf4ee2 (s5-cut, 2026-12-11): the
sprint-1 rules (reference path and membership edge) fail none; the ranked carry with tie
expansion fails 10; reconciliation fails the other 37. Each sprint changes its own.

| Sprint | Shape-only (6) | Fixture (41) | Why |
|---|---|---|---|
| 4 | `test_fold_sql_golden.py` 4 (`test_fold_texts_match_golden`, `test_unordered_fold_texts_drop_the_golden_order_by`, each `[recipe]` and `[spanning]`); `test_fold_row_grain.py::test_ordinal_window_reads_only_repeated_rows` | `test_row_state_events.py::TestSameInstantTies` 3; `test_versioned_intervals.py::TestDuplicateRows::test_duplicate_history_row_adds_no_version` 2 | The ranked carry changes every fold's SQL text and contradicts the profile guard (revised for the always-ranked carry); the tie tests assert one event or version per tied instant, which ties now expand |
| 5 | `test_scd.py::test_no_merge_composed_without_any_kind_reference` (an SCD-2 SQL substring) | `test_engine.py` 13, `test_change_scope.py` 6, `test_corrupted_tape_consistency.py` 6, `test_driver.py` 5, `test_scd.py` 3, `test_mixer.py` 2, `test_date_ref.py` 1 | Their fixtures carry `history` past the builder's default `slice_at` or a corrupted cell, so a closing `r` or closing version appears (an extra event, row or version); fixtures are re-based to a contract-honest `slice_at`, the corrupted-tape tests take the replay model's ⊕ for `r`. Sprint 5 also re-regenerates the fold goldens if reconciliation composes into a golden text |

Each is changed in its sprint with a reason a reviewer can check: a re-based fixture
keeps its test's intent; an expectation that flips is the doc's rule, cited.

## What sprint 5 leaves for the real-emit check

Under `~/.claude/handoffs/s5-design/real-emit/` (outside the repo): the nhs and
security-logs configs (every example config, base at the tape's end and at one
`slice_at` between two declared `history` defects), the every-operation corrupt
command, the visibility checker and the replay-vs-snapshot checker for a whole-tape
tier-1 play (each with a self-test on a synthetic emit and a killed mutant), the
determinism and peak runners, and COMMANDS.md with each item's command, expected result
and bound. The published-world identity kit from sprint 1 stays at
`~/.claude/handoffs/s5-design/clean-identity/` and serves item 3 of the check.

Visible changes go as notes in `~/.claude/handoffs/s5-design/for-fold/` while the doc is
open, one file per sprint; the fold turns them into canonical docs.

## Cut decisions

1. **Total order in sprint 1, scoped to the grains that tie on today's code.** The
   history-point grain orders by `(record_id, sim_time, value)` in the tie order and
   the membership grain by its row key then content, so equal sort keys mean equal
   output rows on any bundle; the records grain gains `row_ordinal` with the per-row
   path (sprint 1); history-interval and SCD-2 ties take `tie_ordinal` (sprint 4).
   Lost: `record_id, sim_time` alone, which leaves a corrupted tie non-deterministic.
2. **The clean-identity test is two layers.** A committed golden test over Claim 1's
   inputs in every mode runs in every gate; a published-world kit, outside the repo
   because it reads machine-local emits, compares the nine worlds' example exports at
   each sprint end. Lost: real emits in the committed suite (CI has none, and RULES
   keeps real emits out of behaviour evidence); fixtures alone (the nhs row order
   showed only on a real world).
3. **The identity relations go to sprint 3.** While base, dimensional and streaming
   refuse a non-bijective identity relation, a conflicting `presentation_id` duplicate
   never reaches a translated join, so no sprint-1 test could kill the mutant. The rule
   lands with the guard-as-notice that makes it reachable. Would change the call: a
   translated join reachable today with two keys per `record_id`.
