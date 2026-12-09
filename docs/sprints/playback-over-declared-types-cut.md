# Doc 7 cut: playback over declared record types

Design: `docs/architecture/pending/playback-over-declared-types.md` (cited below as "the
doc"). Three sprints, in decision 14's order; each is planned only after the one before it
is accepted and tagged. The real-emit check (the doc's § The real-emit check, items 1–7
with the probe pass's additions; claim 23) follows sprint 3 and is not a sprint of this
cut: control runs it on security-logs and nhs at composite `5f64ab82`, from the kit
sprint 3 leaves.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `bounded-tier-one` | First, the stream head's copy sort measured on a duplicated security-logs bundle at full projection (cut decision 1). Rebuild before change: the 41 ledgered tests renamed, rewritten by keyword and off the ledger; the golden scenario's two owners recast as `room` and `van`. Identical-output goldens for tier-1 `events`, `seek` and `snapshot`, captured from today's code; the ratio and read-spy tests ledgered as failing. Then the bounded read (per-atom SQL bounds, instance axis and order, batches, lazy merge, SQL `seq` offset); the copy order through the derivations `copy_rank` helper (and the stream head on it, if the first phase measured 4 GiB or more); tier 1 measured on security-logs (cut decision 2) | — | 7.0 h (7.75 with the stream-head step) |
| 2 | `playback-selection-surface` | The notice module's move to a mode-neutral module (its own phase, full check); the fold keywords `record_identity`, `with_join_index` and `ordered` (full check); identity surfaces, the any-kind pair, `join_index` typed and in payloads, keyword-only selections, the required notice sink and the marked-bundle rule, `snapshot`'s instance axis, membership tables through the locator; sprint 1's goldens re-captured with exactly the named additions | 1 | 6.0 h |
| 3 | `shaped-state-and-fixtures` | `build_source_horizon_specs` (the windowed source compile becomes its caller, output unchanged) and shaped `state(T)` over a source shape on it, with the elected-key check; every playback test emit conformant (the inline `_data_fixtures` emits and the four reconstruction files); the triage reviewer's three weak shaped-state tests fixed; the real-emit kit under `~/.claude/handoffs/playback/real-emit/`, self-tested | 1, 2 | 5.5 h |

Why this order: decision 14's. Sprint 1 changes the read path while the output is
pinned by goldens captured before it; sprint 2 changes what tier 1 shows on the bounded
per-atom query instead of on code about to be replaced, and its golden diff is exactly
the named additions. Sprint 3 is independent of sprint 2's tier-1 work in code, but it
follows it: it needs the moved notice channel (the horizon compile's sink type) and the
conformant-fixture rebuild touches the same tier-1 test files sprint 2 rewrites.

Estimates total 18.5 cut hours against the triage's 16. The 2.5 h difference: sprint 1's
two measurement phases (1.0), the golden infrastructure for three fixtures with
batch-size independence (0.5), and sprint 3's real-emit kit with self-tests and
COMMANDS.md (1.0), none of which the triage priced. Calibration: Doc 6's sprints ran at
1.10 of their cuts (6.5, 8.85, 2.4, 5.25, 3.9 h against 4.5, 7.5, 2.75, 5.25, 4.5), so
expect about 20 h of sprint time, plus about 70 minutes of gate time for the three
sprint-end `make check`s (21 min each on the triage's tree) and about 45 minutes for the
shared-surface phase checks (sprint 1 phase 5; sprint 2's two).

## Claims

The doc's 23 claims, with the sprint that decides each. A claim split across sprints is
decided in parts.

| Claim | Sprint |
|---|---|
| 1 Identical output: `events(None, None)` and `events(S, E)` | S1 (golden captured before the bounded read and held through it); S2 (re-captured; the diff is exactly the identity surfaces, `ref_kind__<p>` and `join_index`) |
| 2 `seek(T)` then iterate equals a full play from `T + 1` | S1 |
| 3 Python-side peak ratio at 4× the tape ≤ 1.5 | S1 |
| 4 A bounded `events(S, E)` reads no out-of-range row into Python | S1 |
| 5 `seq` of the first event of `events(S, None)` | S1 |
| 6 Copies' events in after-image order, consecutive `seq`, 30 runs | S1 |
| 7 `record_state` over a duplicated kind sorted by its published columns | S1 |
| 8 The any-kind pair in the event after-image | S2 |
| 9 The default property set keeps engine-written properties | S1 (the triage's cause-2 expectation; the spanning fixture and the bed world) |
| 10 `identity=None` publishes every surface in contract order | S2 |
| 11 `join_index` on membership events and `membership_state` | S2 |
| 12 The consistency algebra | S1 (records and memberships on the golden scenario, the ledgered tests un-ledgered); S2 (`join_index` keying, the spanning fixture, instance restriction) |
| 13 `snapshot` applies the instance axis | S2 |
| 14 Collections by engine name; engine kinds as atoms | S1 (the rename); S2 (the locator) |
| 15 A marked bundle plays with notices | S2 |
| 16 Identity, kinds and pairs stay strict on a marked bundle | S2 |
| 17 `open_playback` requires a sink; asks emit no notice | S2 |
| 18 Shaped `state(T)` over a source shape equals today's | S3 |
| 19 Shaped `state(T)` gives `elected-key-duplicate` where `window()` does | S3 |
| 20 Windowed source export and incremental drips byte-identical | S3 |
| 21 Stream head and `stream` byte-identical across the fold keywords and the notice move | S2 (and S1 phase 5 if the stream head adopts `copy_rank`) |
| 22 Every playback test emit conformant; `playback` ledger area empty | S1 (ledger empty at sprint end); S3 (conformant fixtures) |
| 23 Real-emit check | control, after S3 (S1 phases 1 and 6 measure ahead of it; S3 leaves the kit) |

Count: S1 7 whole (2–7, 9) and four in part (1, 12, 14, 22), plus 21 if the stream head
adopts `copy_rank`; S2 7 whole (8, 10, 11, 13, 15–17) and four in part (1, 12, 14, 21);
S3 3 whole (18–20) and one in part (22); control 1 (23). 18 whole and 5 split: 23.

## Ledger entries each sprint takes

The `playback` area holds 41 entries: `test_events.py` 17, `test_consistency.py` 8,
`test_selection.py` 7, `test_snapshot.py` 6, `test_shaped_state.py` 2,
`test_shaped_selection.py` 1. Every one is test-side (the triage's causes 1–3: the
format-13 collection names, three expectations written before owners carried
engine-written columns, one sparse `record_index`), so **all 41 clear in sprint 1,
phase 2**, the mechanical port, before any `src/` change. Sprint 1 phase 3 adds two
strict failures to the area (the ratio test and the read-spy test, claims 3 and 4) and
phase 4 removes them; the area is empty at sprint 1's end and stays empty.

The four `test_demo_presets.py` entries and the `datasets` entry stay with section 5.
Any other test a sprint makes pass (XPASS strict) is read, removed and named by that
sprint.

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| Each phase's area suites, shuffled (pytest-randomly's default, never `-p no:randomly`), named per phase with minutes, and pre-commit. The playback floor: `uv run pytest tests/playback -q` (0.5 min on the triage's tree; about 1.5 with sprint 1's goldens and scale tests). Phases that touch other areas add them: `tests/derivations` (S1 phase 5, S2), `tests/exporters/streaming` (S1 phase 5's stream-head step, S2), `tests/exporters/source tests/incremental` (S3) | all | The phase's own areas pass, with the ledger in force for them |
| `~/.claude/handoffs/control2/gate make check` for a phase that changes a shared surface: the `copy_rank` derivations helper (S1 phase 5); the notice module's move (S2); the fold keywords `record_identity`, `with_join_index`, `ordered` (S2); the source horizon compile, which the incremental driver calls (S3); the fixture builder or `tests/_support` if a phase touches them (S3) | 1, 2, 3 | Lint and mypy strict over `src`, and every other area's suite, unchanged by a change every mode reads through |
| `~/.claude/handoffs/control2/gate make check` once on each sprint's final committed tree | all | The port-ledger check: every test passes except the ledgered ones, which fail as expected; no area flipped another's entry. Each sprint reports anything it caught that a phase gate missed |
| No change to `tests/playback/golden/` after S1 phase 3 (`git diff <phase-3 commit> -- tests/playback/golden` empty at S1's end); at S2 one re-capture whose diff is exactly the named additions, each named; none after it | 1, 2 | Claim 1: the bounded read and the copy order are judged against outputs captured before the change |
| The goldens met at the batch size 1, 2 and the default (S1 phase 4 on) | 1 | No output depends on the batch constant |
| The ratio test and the read-spy test, ledgered as failing before the bounded read and passing after | 1 | Claims 3 and 4 |
| The stream goldens (`tests/exporters/streaming/test_golden_output.py`) and `test_duplicated_record_events.py` unchanged | 1 (if the stream head adopts `copy_rank`), 2 | Claim 21: the stream head's output is byte-identical |
| A measurement kit self-test with its mutants killed on a synthetic duplicated emit, before each one real run through `~/.claude/handoffs/control2/gate --exclusive` at the default thread cap and the 3 GiB limit, THP recorded beside each figure | 1 (phases 1 and 6), 3 (the real-emit kit) | RULES § Evidence; the 4 GiB rule on the stream head's copy sort and on the bounded read, ahead of the real-emit check |
| No `"playback":` key in `tests/port_ledger.yaml` at S1's end; no `team` / `tags` collection name under `tests/playback`; no positional atom selection under `tests` at S2's end (keyword-only makes it a `TypeError`) | 1, 2 | Claims 14 and 22; the forward constraint on positional selections |
| No import of `fabulexa_forge.exporters.notices` anywhere at S2's end (search); tier 1 (every `fabulexa_forge.playback` module but `__init__`, `shaped`, `stream`, `stream_render`, which cross deliberately) imports no `exporters` module (the layer test, `test_playback_package_imports_no_exporters_or_config`) | 2 | Decision 11 |
| Conformance C1–C20 asserted on every playback test emit (an `assert_conformant` sweep over every emit builder `tests/playback` uses) | 3 | Claim 22 |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | all | The sprint built what it claims |

Every phase review lists each file of the diff it read and cites, for each claim of the
phase, the deciding test by file and line; source files are read in full, and a test
file over about 500 lines may be read as its diff hunks plus every function they touch,
which the review says. An approval without that list is re-run, not counted.

## What sprint 3 leaves for the real-emit check

Under `~/.claude/handoffs/playback/real-emit/`, outside the repo: the shapes items 4
names (security-logs `docs/examples/security-logs/{source,dimensional}.yaml`; nhs Doc 5's
`init` proposals, named from Doc 5's kit); item 5's `schema_drift` config and item 6's
duplicate config (sprint 1's `measure/` copies config reused); scripts for items 1–7
(event count against the fold's row count, `seq` gap check, the seek tail's first `seq`,
the consistency algebra over two horizons, the leading-prefix check of `state`'s log,
the notice counter with its site labels, the copy-order and n·(1 + U + D) checker, the
hash of every event and table), each self-tested on a synthetic emit of the same shape
with a killed mutant; horizons chosen so `T + 1` is an event instant (the doc's note); a
`COMMANDS.md` giving each item's command, expected result and bound. Sprint 1's
`~/.claude/handoffs/playback/measure/` kit is reused for the peaks. The check's runs,
report and peak table are control's.

## Visible changes go to the fold as notes

Every change visible to loom, a student or an author (signatures, columns, column
order, notices, errors) goes as a note in `~/.claude/handoffs/playback/for-fold/` in
the phase that lands it. The fold turns them into the doc's loom migration note for
Docs 4–7. Sprint 1's one note: copies replay in a fixed order in `events` and
`record_state` (and nothing else changes on a conformant emit).

## Cut decisions

1. **The stream head's copy sort is measured in sprint 1's first phase, before any
   change.** Control ruled the measurement into sprint 1, with the stream head adopting
   `copy_rank` in the same sprint if it peaks at 4 GiB or more. The measurement reads
   only today's stream head and the probe's duplicated bundle, so nothing stops it
   running first. Run first, its result fixes phase 5's scope before phase 5 is
   planned in detail: the stream-head step is in the spec, conditional on phase 1's
   figure, instead of a contingent seventh phase discovered late. Options: measure it
   last, after tier 1's own measurement (lost: an over-4-GiB result would reopen a
   finished phase); measure it in phase 5 (lost: phase 5 would start without knowing
   its size). *Would change the call:* none.
2. **Sprint 1 measures tier 1 on security-logs once, as its last phase.** The doc
   leaves every real-emit figure to the check after sprint 3. Scale is sprint 1's whole
   purpose and the probe measured a prototype, not the code; sprints 2 and 3 would build
   on an unmeasured read. Three runs once each: `events(None, None)` over `host` on the
   clean emit and on the duplicated bundle, and `seek(slice_at/2)` over `host`, with the
   doc's bounds (4 GiB, 30 s). The real-emit check repeats them on the finished code.
   This follows Doc 6's cut decision 4. *Would change the call:* none.
3. **`copy_rank` is a derivations helper beside the fold's spine, not a keyword on the
   fold.** The doc leaves the form to the planner. A keyword would be a new required
   argument on every caller of `build_row_state_events_sql` (streaming, source, base,
   tier 1). A helper, `build_copy_rank_sql(sidecar, fork_path, kind, properties,
   record_identity)`, numbers rows with the spine's own builder, changes no existing
   caller, and takes the rank columns' projection as arguments, so the stream head
   can rank over its own after-image (output identical) if phase 1 calls for it. Tier
   1 passes its full property set and every available identity surface from sprint 1
   on, so the copy order is the doc's final order from the start, and sprint 2 changes
   no copy order. *Would change the call:* a second caller needing the rank inside the
   fold's own SELECT.
4. **The golden scenario's owners become `room` and `van`; ids, times, values and
   element fields stay verbatim.** Decision 14 asks for owners whose holders read
   naturally, every time and edge kept. Renaming the two kinds (`patient` → `room`,
   `widget` → `van`) does that; the names keep the kinds' relative order, and the
   scenario has no cross-kind tie at any `(event_sim_time, event_class)`, so the merge
   order is unchanged. Renaming the ids too (`p1` → `r1`) would add churn in every
   expectation without making anything clearer. The stream tests that share
   `_scenario` follow the rename in the same phase. *Would change the call:* none.
5. **The ratio and read-spy tests enter the ledger in phase 3 and leave it in phase 4.**
   RULES keeps strict expected failures only in the ledger, and both must fail before the
   bounded read. Claim 22's "empty from the first sprint's mechanical port on" is read
   as "at sprint 1's end and after"; the doc is corrected to say so.
6. **Tier 1 keeps its own one-row repeat check.** The stream engine has the same check,
   but the doc changes the stream head only where it names, and tier 1 may not import
   mode code. If phase 5's stream-head step runs, the check moves into the derivations
   layer beside `copy_rank` and both heads call it. *Would change the call:* that step
   running.
7. **Sprint 2 lands the notice move and the fold keywords in two phases of their own,
   each on the full check, before any presentation change.** Both are mechanical and
   shared; isolating them keeps every presentation phase on the playback floor and
   makes claim 21's byte identity a property of two small diffs.
