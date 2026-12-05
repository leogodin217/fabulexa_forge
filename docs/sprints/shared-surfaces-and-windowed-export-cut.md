# Doc 4 cut: shared surfaces and windowed export

Design: `docs/architecture/pending/shared-surfaces-and-windowed-export.md` (cited below
as "the doc"). Two sprints, in order; the second is planned only after the first is
accepted and tagged. Every sprint's phases are held to `make check` (lint, mypy strict
over `src`, the whole suite with the port ledger in force), run through
`~/.claude/handoffs/control2/gate`. The real-emit check (the doc's § Real-emit check,
claims 44–48) follows sprint 2 and is not a sprint of this cut: control runs it on the
security-logs and nhs emits at composite `5f64ab82`.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `as-of-rule-and-membership-locator` | The SCD-2 and versioned-intervals tests on conformant emits (rebuild before change); the as-of rule: `build_history_asof_join`'s tie order, the shared window carry `build_tracked_carry_sql` behind row-state-events and the SCD-2 version reconstruction, `records_filter` along the chain (Decision 20), the tied-emit test; the membership derivation tests on a conformant scaffold over `engine__queue.waiters` and `capacity__holders`, the two carve-out tests rewritten; every membership read through `Sidecar.membership_table`; `Documentation.table_entry` behind the dictionary's family and kind, `records_kind_from_table` removed; the `derivations` ledger area emptied | — | 3 h |
| 2 | `recipe-world-and-windowed-check` | The bed world in the recipe fixture; the nine membership and engine-kind recipes and the stale expects rewritten; the recipe world's other consumers kept at their status; the horizon suite without `base.slice_at` cases (Decision 12) and green on the new world; the small test-side corrections; the `incremental`, `exporters`, `writers` areas and the in-scope `recipes` entries emptied; Decision 21's diagnosis of the security-logs windowed source peak (fixed if contained); the real-emit kit for control | 1 | 3.5 h, plus up to 2 h if Decision 21's fix is contained |

Why this order: sprint 1 holds every `src/` change the doc makes (the as-of rule, the
locator, the dictionary lookup, the rename), all in derivations, the reader and the
companion. Sprint 2 is test-side but for a possible Decision 21 fix, so it runs on code
that no longer changes under it, and its horizon run checks the windowed modes over the
new as-of rule. The companion's entry lookup (Decision 7) rides sprint 1 with the
locator: one theme (a table is known by its sidecar entry, never by its name), and it
leaves sprint 2 free of `src/` design work. The diagnosis is sprint 2's first phase
(control, at sprint 2's planning: early enough that a contained fix fits): it still
measures the code both sprints leave, since sprint 2's other phases change no `src/`,
and the cause it finds may lie in code sprint 1 changed; the later horizon run then
re-proves the windowed modes over any fix.

Estimates are calibrated on Doc 3, whose four sprints took 1.7, 1.7, 2.2 and 2.8 h
against 2.5, 2.5, 3 and 2.5 h planned (about 0.8 of plan). The triage estimated 6 cut
hours; this cut adds the SCD-2 carry (a probe-pass finding), the reader's own
membership relation and the companion entry, the conformance rebuild of the SCD-2
tests, and the diagnosis. Total 6.5 h, 8.5 h if Decision 21's fix is contained;
expected actual about 5.2 h (7 h).

## Claims

The doc's 48 claims, with the sprint that decides each. A claim split across sprints is
decided in parts.

| Doc section | Claims | Sprint |
|---|---|---|
| The as-of rule: tied emit, four readers | 1–8 | S1 |
| The as-of rule: version spine and `records_filter` | 9, 10 | S1 |
| The as-of rule: conformant fixtures unchanged | 11 | S1 |
| Membership through the reader: builders and relation | 12, 13 | S1 |
| Membership through the reader: `Documentation.table_entry` and the dictionary | 14, 15 | S1 |
| Membership derivation tests: scaffold, events, state-at, truncation, distortions | 16–21 | S1 |
| Truncated sidecar: the plain slice-only predicate | 22–24 | S1 |
| The recipe world: fixture, recipes, expects | 25–35 | S2 |
| The recipe world's other consumers | 36 | S2 |
| Windowed export: horizon suite and the `where`-narrowed drip | 37–39 | S2 |
| Small corrections | 40–42 | S2 |
| Ledger | 43 | S2 (S1 empties `derivations`; S2 closes the claim) |
| Real-emit check: diagnosis of the security-logs windowed source peak | 47 (diagnosis half) | S2 |
| Real-emit check: drips, honesty, gates, peaks report, second drip | 44, 45, 46, 47 (report half), 48 | control, after S2 |

Count: S1 24, S2 19 (one in part), control 5 (one in part).

## Ledger entries each sprint takes

| Sprint | Own area | Other areas |
|---|---|---|
| S1 | derivations: all 44 (`test_membership_events.py` 21, `test_membership_state_at.py` 16, `test_truncated_tape.py` 7); the area is empty at S1's end | — |
| S2 | incremental: all 52 (`test_horizon_acceptance.py` 50, of which the five `base-slice-at` cases stop being generated; `test_driver.py` 2). exporters: all 4 (`test_base_relations.py` 1, `test_notices.py` 2, `test_query_spec.py` 1). writers: both (`test_csv.py`, `test_duckdb.py`). All three areas are empty at S2's end | recipes: the 23 in-scope entries (`test_recipes.py` 3, `test_source_recipes.py` 5, `test_base_recipes.py` 6, `test_determinism.py` 9). cli: none; its in-scope entries are already gone (only corrupt, mixer and stream cases remain) |

A rebuilt test that still fails for another area's reason (streaming, playback,
corrupters) moves to that area's list, never silenced. Any other test a sprint makes
pass (XPASS strict) is removed by that sprint. The stream and corrupt recipe entries
stay for Docs 5 and 6.

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| `make check` through `~/.claude/handoffs/control2/gate`, every phase | 1, 2 | Lint and mypy strict over `src` are clean, and every test passes except the ledgered ones, which fail as expected; strictness plus the stale-id check prove the ledger exact in both directions |
| The reconstruction consumers' suites (`tests/derivations tests/exporters/dimensional tests/exporters/source tests/exporters/base tests/exporters/streaming tests/playback`, plus `tests/reader tests/exporters/companion` for the locator and the dictionary) through the gate script, every phase | 1 | The tie order, the shared carry and the locator keep every shipped consumer of the four reconstructions and the membership tables green: dimensional's type-2 and history-interval tables, base's state-at, the windowed modes' truncated presenter, source's event log, streaming's fold, playback's `state` |
| No edit to `test_scd.py`, `test_scd2_source_filter.py`, `test_scd2_renderings.py` or `tests/exporters/dimensional/test_grains.py` between the end of S1's rebuild phase and the end of the sprint (`git diff`) | 1 | Claim 11: the existing SCD-2 and history-interval tests pass unedited by the as-of change, on emits that conform |
| No `discriminator_filter` and no `records_kind_from_table` in `src/` or `tests/`, and no `membership__` name composed in `src/fabulexa_forge/derivations` or `reader/relations.py`, at S1's end | 1 | Decisions 6, 7 and 20 are complete; absence by search, not a test |
| The horizon suite, the recipe corpora and `tests/incremental` through the gate script, every phase | 2 | The bed world's recipes run, are deterministic and are windowed-honest at every cutoff, and the incremental driver drips equal the one-shot |
| No `derivations:` key in `tests/port_ledger.yaml` at S1's end; no `incremental:`, `exporters:` or `writers:` key and no in-scope `recipes` id at S2's end | 1, 2 | Claim 43 |
| Each security-logs source run of the diagnosis through `~/.claude/handoffs/control2/gate --exclusive` | 2 | The stage sampler's peaks are measured alone on the machine, so the stage it names is the export's, not a neighbour's |
| CI on the pushed commit (control) | 1, 2 | The "lint + typecheck + test" and Kafka rig jobs are as green as the ledger says |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | 1, 2 | The sprint built what it claims |

Every phase review lists each file of the diff it read and cites, for each claim of
the phase, the deciding test by file and line; an approval without that list is
re-run, not counted.

## What sprint 2 leaves for the real-emit check

The doc's § Real-emit check needs, and the cut delivers: the as-of rule and the locator
in every reconstruction a drip runs (S1); the horizon suite green on the bed world,
including the membership recipes, so windowed membership is verified on the fixture
before the real emits (S2, claims 37, 38); the incremental driver's `where`-narrowed
source drip on corrected config (S2, 39); and the real-emit kit, written and loaded by
S2's last phase under
`~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/` (outside both
repos, so it survives until control's run):

- the nhs `dimensional`, `source` and `base` configs: the `init --mode dimensional` and
  `init --mode source` proposals with exactly Decision 15's edits, and a bare
  `mode: base`;
- the six scratch configs the drips run, each a copy of its one-shot config with
  `incremental: {period: week}` (security-logs) or `{period: month}` (nhs) added and
  nothing else (Decision 16);
- the nhs zero-row allowlist, naming `engine__pairing`, `engine__waiter` and every
  active proposal table that exports empty, each with its reason; security-logs uses
  its committed `docs/examples/security-logs/expected-empty.yaml`;
- the diagnosis report: the stage that dominates the security-logs source windowed
  peak, its share from the stage sampler, and Decision 21's outcome (fixed in S2, with
  the re-measured window peaks, or a dated performance item due before Doc 5's
  real-emit check).

The check's own run, its six drips, the honesty slices, the gates and the peak report
are control's.
