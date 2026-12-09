# Doc 6 cut: corrupters over declared record types

Design: `docs/architecture/pending/corrupters-over-declared-types.md` (cited below as "the
doc"). Five sprints, in Decision 23's order; each is planned only after the one before it
is accepted and tagged. The real-emit check (Decision 24, items 1–12; claims 45–46)
follows sprint 5 and is not a sprint of this cut: control runs it on security-logs and
nhs at composite `5f64ab82`.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `corrupt-at-scale` | Rebuild first: identical-output goldens at two levels (whole runs, and operation applies on the tables today's locator refuses), the ratio test ledgered as failing, and 14 ledgered tests re-pointed and off the ledger. Then the reader's `connect_configured`; one working connection per run under the reader's settings, used by every corrupter DuckDB statement and the writer; pooled units addressed by position; the per-defect scans replaced by set-based mirrors of today's C6, C11 and C13 checks; one real-emit measurement of its own operations (cut decision 4) | — | 4.5 h |
| 2 | `defect-model-v2` | The reader's C18 run cast (Decision 26) first; manifest version 2 (locators from the sidecar, `join_index` row keys, the vocabulary); every operation's `apply` returning drafts with acts (all twelve, cut decision 2); the resolver with every check oracle and the contract-rule oracle (R1–R8); the self-check; the widened agreement harness; Decisions 14, 15, 17 and 10; the 16 `_helpers` files onto declaration-backed sidecars as their operations' tests move to acts | 1 | 7.5 h |
| 3 | `references-timelines-intervals` | Any-kind references as one edge (Decision 11: eligibility, `null_cells`' three-column write, `dangle_reference`, `mispoint_reference`); `distort_intervals`' timelines keyed on identity (16); the identity invariant's negative tests (12); `history_series` without its post-slice row; `membership_intervals` and `oncall` retired | 2 | 2.75 h |
| 4 | `structural-breaks-downstream` | The writer's `forge_corruption` entry and `row_census` recomputed (Decisions 25, 18, cut decision 3); `Sidecar.forge_corruption`; dimensional, source, streaming and base resolving a column a marked bundle lacks, with the notice, the per-column-map row and the omitted-output cascade; incremental equal to one-shot; unmarked bundles raising as today | 2 | 5.25 h |
| 5 | `fold-bed-world-recipes` | The fold's repeated-rows ordinal (19) and source's ordinal-partitioned log (27), identical-output tests on conformant emits first; the bed world's extensions (21) with the named expectation changes; the 27 recipes (22); the corrupt-config skill; the real-emit kit for control, self-tested | 2, 3, 4 | 4.5 h |

Why this order: Decision 23's, and the code agrees with one change (cut decision 2).
Sprint 1 changes no output, so the defect model in sprint 2 builds on a scaled engine
whose identity is pinned. Sprint 3 changes the semantics of operations that sprint 2
has already moved to drafts. Sprint 4 needs sprint 2's declarable C12 and could run before
sprint 3; it stays fourth because sprint 3's fixtures (`history_series`, the retired
`membership_intervals`) are read by its tests. Sprint 5 needs the finished grammar,
vocabulary and marker: every recipe's expect file asserts `defects.json`, and the skill
teaches the notices.

Estimates total 24.5 cut hours against the doc's 22.5. The 2 h difference: sprint 1's
real-emit measurement (0.5) and its apply-level goldens and 14 rebuilt tests (0.5);
sprint 2 moving all twelve operations to drafts and all 16 `_helpers` files (net +0.75
over the doc's split); `row_census` moved with the writer (neutral). Calibration: Doc 5
took 8.5 h against 9.5 (0.89), Doc 4 4 h against 6.5 (0.62). At about 0.75, expect
about 18 h of sprint time, plus about 25 minutes of exclusive gate time for sprint 1's
measurement and the sprint-end `make check`s (about 11 min each).

## Claims

The doc's 61 claims, with the sprint that decides each. A claim split across sprints is
decided in parts.

| Doc section | Claims | Sprint |
|---|---|---|
| Scale | 1–4; 5 for the mirrors sprint 1 adds | S1 |
| Scale: statement counts for every oracle | 5 (rest) | S2 |
| Impact model, vocabulary, gap rulings | 6, 7 (agreement cases), 9–16, 18 | S2 |
| Engine kinds and engine-written columns | 19, 20 (the lines whose operation sprint 3 does not change: lifecycle `state`, `history.value`, `run`, `entered`, capacity `units` and `retiring`, roles, waiters, `prop__serves`, the engine-row duplicate, the never-NULL null), 21, 22 | S2 |
| Engine-written lines on references | 20 (reference lines: `capacity__queue` dangle and mispoint; the parent link's null, dangle and mispoint; `engine__decision.prop__subject` dangle and null) | S3 |
| Zero-width invariant; `overlap`/`gap` silent | 17, 56 | S3 |
| Any-kind references and identity | 23–27 | S3 |
| Manifest version 2 | 28, 29 (key half), 30 | S2 |
| `left_before_join` keeps its locator | 29 (its half) | S3 |
| Operation changes | 31, 32, 35 | S2 |
| Member timelines on identity | 33 (unit-test emit), 34 | S3 |
| Member timelines on the bed world | 33 (bed-world half) | S5 |
| Writer census | 36 | S4 (cut decision 3) |
| Fold, event log | 37–39, 55, 59 | S5 |
| Fixtures | 40 | S3 |
| Bed world, recipes, ledger | 41–43; 7 and 8 on the recipes; 44 (S1–S3 take their parts, S5 closes it) | S5 |
| Structural breaks downstream | 47–52, 60, 61 | S4 |
| Review round 1 and probe additions | 53, 54, 57, 58 | S2 |
| Real-emit check | 45, 46 | control, after S5 |

Count: S1 4 and one in part (5); S2 22 and four in part (5, 7, 20, 29); S3 9 and three
in part (20, 29, 33); S4 9; S5 9 and three in part (7, 33, 44); control 2. 55 whole and
6 split: 61.

## Ledger entries each sprint takes

The `corrupters` area (45), `cli` (2), `recipes` (18) and `integration` (1): 66. Rule: an
entry clears in the first sprint whose change makes it pass, and that sprint's first
phase runs it with `--runxfail` before the change where it can pass on the old code.

| Sprint | Entries |
|---|---|
| S1 | corrupters 11 (`test_engine.py`: the 7 that pass once re-pointed to `history_series` and the 4 `test_refuses_non_conformant_source` variants renamed to today's); cli 2 (`test_cli_corrupt.py`); integration 1 (`test_corrupt_source.py`). All 14 were probed passing on today's code once re-pointed. The ratio test enters the ledger in phase 1 and leaves it in the phase that makes it pass |
| S2 | corrupters 27: `test_engine.py` 11 (10 name the format-13 tables `records__actor` and `membership__actor__appointments`, so they stop at config validation today and at the locator rule once re-pointed; 1 pools `records__engine__queue`, Decision 9) and `test_agreement.py` 16 (every agreement entry but the distort ones; they too name the format-13 tables) |
| S3 | corrupters 7: `test_distort_intervals.py` 2 and `test_agreement.py`'s 5 distort entries (`family_e` ×3, `distort_left_before_join_fails_c10`, `distort_overlap_and_gap_validate_fully_passes`). The `corrupters`, `cli` and `integration` areas are empty at S3's end |
| S5 | recipes 18 (`test_corrupt_recipes.py`); the in-scope `recipes` entries are empty at S5's end |

S2 confirms its 27 with `--runxfail` before it removes them; an entry that still fails
for an S3 reason moves to S3's list, named. The `datasets` entry and the four
`test_demo_presets` entries stay (section 5), as do playback's 163 (Doc 7). Any other
test a sprint makes pass (XPASS strict) is read, removed and named by that sprint.

`_helpers` files: the 16 that import `tests/corrupters/_helpers.py` all move to
declaration-backed sidecars in S2, each in the phase that moves its operation's tests
to acts; S3 edits only the reference and distort files' semantics. The empty-registry
`sidecar()` is deleted with its last caller in S2.

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| Each phase's area suites, shuffled (pytest-randomly's default, never `-p no:randomly`), named per phase with minutes, and pre-commit. The corrupter floor: `uv run pytest tests/corrupters tests/recipes/test_corrupt_recipes.py tests/test_cli_corrupt.py tests/integration/test_corrupt_source.py` (about 2 min) | all | The phase's own areas pass, with the ledger in force for them |
| `~/.claude/handoffs/control2/gate make check` for a phase that changes a shared surface: the reader (`connect_configured` S1; the C18 cast S2; the marker accessor S4), `exporters/_shared` and the column checks (S4), the fold builders (`with_row_ordinal`, S5), the fixture builder or `tests/_support` (S3, S5) | 1, 2, 4, 5 (3 if it touches `tests/_support`) | Lint and mypy strict over `src`, and every other area's suite, unchanged by a change every mode reads through |
| `~/.claude/handoffs/control2/gate make check` once on each sprint's final committed tree | all | The port-ledger check: every test passes except the ledgered ones, which fail as expected; no area flipped another's entry. Each sprint reports anything it caught that a phase gate missed |
| No change to the golden files after S1's phase 1 (`git diff <phase-1 commit> -- tests/corrupters/golden` empty at S1's end); at S2's end only the differences the doc names (vocabulary, locator keys, impact order, C9 on deletes, newly declared codes), each named | 1, 2 | Claims 1 and 3's identity: set-based resolution and the working connection are judged against outputs captured before the change |
| The ratio test, ledgered as failing before the change and passing after | 1 | Claim 2: the run's cost no longer grows with the defect count times `history` |
| A tracemalloc ratio test and a statement-count test on synthetic emits that fail before the change | 1, 2 | Claims 4 and 5: no per-unit Python objects; statements per oracle independent of the draft count |
| S1's measurement kit self-test, with its mutants killed, before its one real run per config through `~/.claude/handoffs/control2/gate --exclusive` at the default thread cap, under `/usr/bin/time -v`, THP recorded beside each figure | 1 | RULES § Evidence; the 120 s and 4 GiB bounds on the real emit for sprint 1's operations, and byte identity with the triage's kept count-50 output |
| A differential test per oracle against `validate` on the conformance variants; the runtime self-check on every corrupt run in every suite | 2 (3, 4, 5 inherit) | Claims 6, 7, 11: the oracles mirror `validate`; no undeclared break leaves `corrupt` |
| No `duckdb.connect` under `src/fabulexa_forge/corrupters` at S1's end (search); no `beyond-c1-c12` under `src` or `examples` at S2's end; no format-13 author collection or `membership_intervals` under `tests` at S3's end | 1, 2, 3 | Claims 3, 12, 40 |
| No `corrupters:`, in-scope `cli:`, `integration:` key in `tests/port_ledger.yaml` at S3's end; no corrupt-recipe id at S5's end | 3, 5 | Claim 44 |
| The real-emit kit's self-tests, each with a killed mutant, at S5's end | 5 | Every script control runs has met a synthetic emit of the same shape first |
| CI on the pushed commit (control) | all | The "lint + typecheck + test" job is as green as the ledger says |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | all | The sprint built what it claims |

Every phase review lists each file of the diff it read and cites, for each claim of the
phase, the deciding test by file and line; an approval without that list is re-run, not
counted.

## What sprint 5 leaves for the real-emit check

Under `~/.claude/handoffs/corrupters/real-emit/`, outside the repo: the two worlds'
corrupt configs as Decision 24's table and the probe's adjustments state them (the
pinned-host `where` duplicate; `overlap` only on security-logs), and the second,
structural security-logs config; the earlier docs' dimensional, source, streaming and
base configs items 6, 11 and 12 run, named from their kits; the scripts for items 2–5,
7 and 10–12 (the contract-rule checker independent of the corrupter's oracle, the census
derivation, the n·(1 + U + D) counter, the notice counter), each self-tested on a
synthetic emit of the same shape with a killed mutant; the pre-sprint-5 tree's commit
for item 12's baseline; a `COMMANDS.md` in the form of Doc 5's. S1's measurement kit
(`~/.claude/handoffs/corrupters/measure/`) is reused for items 8 and 9. The check's runs,
report and peak table are control's.

## Cut decisions

1. **The CLI and integration entries clear in sprint 1, not sprint 3.** The doc puts
   them in S3. Re-pointed from the ported spanning fixture to `history_series`, all
   three pass on today's code (probed), and they are the end-to-end tests of the path
   sprint 1 rewrites (the CLI verb and corrupt-then-source). Rebuild before change puts
   them first in S1. *Would change the call:* none; the probe is the evidence.
2. **Sprint 2 moves all twelve operations to drafts, not six.** The doc ports six in S2
   and `freeze_series`, `drop_events` and `shift_sim_time` (plus the reference
   operations' new semantics) in S3. `Corrupter.apply`'s return type is one protocol:
   with half the operations on drafts, the engine would carry both protocols and an
   adapter turning rule-table impacts into version-2 codes (`beyond-c1-c12` has no
   version-2 spelling) for one sprint. That is a shim, and the plan forbids it. Moving
   the protocol is cheap per operation (its acts are what it already writes); the cost
   is each operation's tests, whose impact assertions become act assertions, which is
   also when each `_helpers` file moves onto declarations. Claims 9, 13 and 14 follow
   (the resolver decides them in S2). S3 keeps the semantic changes. Options: the doc's
   split with an adapter (lost: shim); S2 and S3 merged (lost: a 10 h sprint with one
   acceptance). *Would change the call:* S2 overrunning by half at its midpoint; its
   last phase (the reference and distort operations' test files) then moves to S3.
3. **`row_census` (Decision 18) moves from S2 to S4.** Both it and the
   `forge_corruption` entry change `write_base_emit`'s sidecar output, so one sprint
   changes the writer's contract once (`write_base_emit(state, source_raw, out_dir,
   mark)`). It lightens S2, the largest sprint. *Would change the call:* a consumer
   needing a correct census before S4's tag; none is known (workshop reads
   `defects.json`).
4. **Sprint 1 measures its own operations on security-logs once, as its last phase.**
   The doc assigns real-emit items 8 and 9 to S1 but runs the check after S5. Scale is
   S1's whole purpose and the probe measured a prototype, not the code; four sprints
   would build on an unmeasured engine. S1 runs, each once through `gate --exclusive`:
   the 1 % `drop_events`; the triage's count-50 config (fingerprint `598b8ef6…`),
   whose output must equal the triage's kept run byte for byte (identity on real data);
   and a 1 % config over every operation that can write a version-1 manifest (types and
   `history` only). Bounds: 120 s and 4 GiB, THP recorded. The real-emit check repeats
   items 8 and 9 on the finished code. *Would change the call:* none.
5. **Sprint 1's goldens have two levels.** The doc captures whole runs, and a config
   that cannot write its manifest today has no golden. Today's locator refuses every
   membership and engine-kind table, so `distort_intervals` and every membership target
   would have none while sprint 1 rewrites their unit addressing. Apply-level goldens
   capture `apply`'s rewritten tables and its `OperationOutcome` on those targets. S2
   replaces them with run-level goldens once the locator admits the tables. *Would
   change the call:* none.
6. **The C16 mirror stays a sidecar lookup.** Decision 23 names "batched oracles for
   C6, C11, C13 and C16". Today's C16 predicate reads the sidecar's domain for one value
   and issues no statement, so it is already independent of the defect count; S2's C16
   oracle replaces it. Claim 5 in S1 covers the C6, C11 and C13 mirrors.
