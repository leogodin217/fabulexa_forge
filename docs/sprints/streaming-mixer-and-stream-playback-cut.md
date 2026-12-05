# Doc 5 cut: streaming, the mixer and stream playback

Design: `docs/architecture/pending/streaming-mixer-and-stream-playback.md` (cited below as
"the doc"). Three sprints, in Decision 24's order; each is planned only after the one
before it is accepted and tagged. The real-emit check (the doc's § Real-emit check,
claims 40–48) follows sprint 3 and is not a sprint of this cut: control runs it on the
security-logs and nhs emits at composite `5f64ab82`.

## Sprints

| # | Sprint | Delivers | Depends on | Estimate |
|---|---|---|---|---|
| 1 | `bounded-stream-engine` | Identical-output goldens captured from today's engine, and the 51 ledgered engine, driver, mixer, notice, stream-playback and stream-CLI tests renamed onto format-15 collections (rebuild before change); `Emit.query_batches` with the cursor's session zone, the DuckDB memory limit and per-process spill directory, and the fold builders' required `ordered` keyword; the engine's per-stream batched queries, semi-join selection, one sort with the conditional tail, and the bounded stop; the seek snapshot in SQL with its `render` fix; the unpaced file sink writing as it goes; the mixer's feed; the memory-limit default measured under THP `madvise` and written into code | — | 4.0 h |
| 2 | `stream-presentation` | Engine-written columns as payload (Decision 12); `where` on base column names (13); no provenance or `join_index` in streams (14); the any-kind pair (15); every membership read through the reader's locator (16); `init` per Decisions 17–19; `stream-where`'s key form (moved from S3: sprint 2 breaks the bare-key grammar and the recipe is not ledgered); the 29 ledgered presentation, election and `init` tests rewritten first (rebuild before change); the `streaming` ledger area empty | 1 | 3.25 h |
| 3 | `stream-recipes-and-fixtures` | The seven stream recipes over the bed world (Decision 20); the row-state-events emits made conformant (22); the carried ledger entries (23); the in-scope `recipes` entries empty; the real-emit kit for control, each script self-tested on a synthetic emit with a killed mutant | 2 | 2.25 h |

Why this order: Decision 24's, and the code agrees. Sprint 2 changes the naming authority,
the per-row reference translation and `where` resolution, all inside the per-stream
query and the merge loop that sprint 1 rewrites; doing it second means it edits the
bounded engine, not code about to be replaced. Sprint 3 is test-side: it runs on an
engine that no longer changes under it, and its recipes use sprint 2's `where` keys and
pair.

One change from the doc's allocation (cut decision 1): each sprint first rewrites the
ledgered tests of the behaviour it changes. The doc puts every triage cause-1 and
cause-2 rewrite in sprint 3. The plan's rebuild-before-change rule says a sprint's
first step moves the tests of what it changes onto working fixtures; 39 of those tests
exercise the engine's membership read path and the file sink that sprint 1 rewrites,
and 29 exercise the presentation sprint 2 rewrites. Left ledgered, they would give
neither sprint any evidence. Sprint 3 keeps the recipes, the conformant
row-state-events emits and the ledger closure.

Estimates are calibrated on Docs 3 and 4, whose six sprints took 0.57 to 1.1 of plan
(about 0.7 on average). The triage estimated 10.5 cut hours and the design 12.5; this
cut totals 9.5 h, because the measurement and the real-emit kit are sized from Doc 4's
equivalents and the test rewrites are spread across the sprints that need them.
Expected actual about 6.7 h, plus up to 40 minutes of exclusive gate time for sprint
1's measurement.

## Claims

The doc's 53 claims, with the sprint that decides each. A claim split across sprints is
decided in parts.

| Doc section | Claims | Sprint |
|---|---|---|
| Bounded engine: goldens, `query_batches`, the engine's reads, batch size, ordering, selection, open, bounded stop, two answers | 1–10, 12 | S1 |
| Bounded engine: the seek snapshot phase | 11 | S1 |
| Bounded engine: security-logs sha256 and peaks under the default limit | 13 | S1 (measurement phase) |
| The mixer | 14–18 | S1 |
| File sink | 49 | S1 |
| One sort, conditional tail, memory limit | 50–52, 53 | S1 (53's default half in the measurement phase) |
| Presentation: the any-kind pair | 19–22, 23 (pair half) | S2 |
| Presentation: a seek `r` image under `render` | 23 (render half) | S1 |
| Presentation: `where`, the locator, engine-written columns | 24–29 | S2 |
| `init` | 30–34 | S2 |
| Recipes and fixtures | 35–37 | S3 |
| Ledger | 38 | S3 (S1 and S2 take their parts; S3 closes the claim) |
| Kafka CLI tests in CI | 39 | control, on S3's pushed commit |
| Real-emit check | 40–48 | control, after S3 |

Count: S1 23 (one in part), S2 16 (one in part), S3 4 (one closing), control 10.

## Ledger entries each sprint takes

| Sprint | Entries |
|---|---|
| S1 | streaming 41 (`test_engine.py` 21, `test_driver.py` 18, `test_mixer.py` 1, `test_notice_sink.py` 1); playback's 7 stream entries (`test_stream_head.py` 1, `test_stream_render.py` 4, `test_stream_seek.py` 2); cli 3 (`test_cli_stream.py`) |
| S2 | streaming 29 (`test_presentation.py` 10, `test_value_election_stream.py` 9, `test_init.py` 6, `test_election_stream.py` 4); the `streaming` area is empty at S2's end |
| S3 | recipes 8 (`test_stream_recipes.py`); the in-scope `recipes` entries are empty at S3's end |

Stay ledgered: the four `test_demo_presets` entries (section 5), playback's 163 Doc 7
entries, and the corrupt entries (Doc 6). A rewritten test that still fails for another
area's reason moves to that area's list; it is never silenced. Any other test a sprint
makes pass (XPASS strict) is read, removed and named by that sprint.

## Gates

| Gate | Sprints | Proves |
|---|---|---|
| Each phase's area suites (named per phase in the sprint spec, with minutes) and pre-commit | 1, 2, 3 | The phase's own areas pass, with the ledger in force for them |
| `~/.claude/handoffs/control2/gate make check` for a phase that changes a shared surface: the reader, the fold builders' `ordered` keyword, the fixture builder | 1 (reader and builders; the default), 3 (if the row-state-events rebuild touches `tests/_support`) | Lint and mypy strict over `src`, and every other area's suite, unchanged by a change every mode reads through |
| `~/.claude/handoffs/control2/gate make check` once on each sprint's final committed tree | 1, 2, 3 | The port-ledger check: every test passes except the ledgered ones, which fail as expected; a change in one area flipped no entry in another |
| No change to the golden files after S1's rebuild phase (`git diff <phase-1 commit> -- '**/golden/**'` empty at S1's end); at S2's end only the golden configs' `where` keys changed, no golden output | 1, 2 | Claims 1, 15, 49, 50: the bounded engine, the mixer feed and the file sink are judged against outputs captured before the change, which the change could not edit |
| The measurement harness's synthetic self-test, with its mutants killed, before its one real run | 1 | RULES § Evidence: the harness does not meet real data first at its real run |
| Each real-emit invocation of S1's measurement once, through `~/.claude/handoffs/control2/gate --exclusive`, at the default thread cap, under `/usr/bin/time -v`, with the THP setting recorded beside it | 1 | Claim 13 and Decision 28's default: peaks measured alone on the host, as the host has THP |
| A ratio or DuckDB-metric test on a fixture that fails before the fix, for each memory behaviour | 1 | The engine's Python side does not grow with the tape; one sort per stream; the limit reaches every cursor; the file sink and the mixer hold no tape |
| No `membership__` name composed under `src/fabulexa_forge/exporters/streaming`, no `_K_p` auto-name and no collision guard in `init`, at S2's end (search) | 2 | Claim 28, Decision 18 |
| No `streaming:` key in `tests/port_ledger.yaml` at S2's end; no stream-playback, stream-CLI or stream-recipe id at S3's end | 2, 3 | Claim 38 |
| The real-emit kit's self-tests, each with a killed mutant, at S3's end | 3 | Every script control runs has met a synthetic emit of the same shape first |
| CI on the pushed commit (control) | 1, 2, 3 | The "lint + typecheck + test" and Kafka jobs are as green as the ledger says (S3: claim 39) |
| Each claim above mapped to a test, or listed as a gap, in the sprint's delivery check | 1, 2, 3 | The sprint built what it claims |

Every phase review lists each file of the diff it read and cites, for each claim of the
phase, the deciding test by file and line; an approval without that list is re-run, not
counted.

## What sprint 3 leaves for the real-emit check

The doc's § Real-emit check needs, and the cut delivers:

- the bounded engine, the mixer feed and the file sink, and Decision 28's default
  measured and set (S1); the pair, `where` keys, the locator and `init` (S2); the
  recipes on the bed world (S3);
- S1's measurement harness (`~/.claude/handoffs/streaming-mixer-and-stream-playback/measure/`),
  reused for item 9;
- the real-emit kit, written and self-tested by S3's last phase under
  `~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit/` (outside both
  repos):
  - the six configs of Decision 24's table, each as the table states it;
  - the dimensional, source and base configs item 9 exports (security-logs: its
    committed examples and its two `init` proposals; nhs: Doc 4's kit configs);
  - the expected-empty topic allowlist per world: nhs `engine__pairing`,
    `engine__waiter` and `waits`, each with its reason;
  - the scripts for items 3 (counts), 4 (order), 5 (integrity), 7 (seek), 8 (the
    headless mixer) and 10 (profile), each with its synthetic self-test and a killed
    mutant;
  - a `COMMANDS.md` in the form of Doc 4's.
- One addition to item 9 (cut decision 6): the six windowed drips of Doc 4's kit, run
  once each under the default limit, because the limit reaches the windowed modes too
  and sprint 1's measurement runs before `windowed-peaks-under-bound` is on the branch.

The check's own runs, its report and its peak table are control's.

## Cut decisions

1. **Each sprint first rewrites the ledgered tests of the behaviour it changes.**
   Options: every cause-1 and cause-2 rewrite in S3 (the doc); each in the sprint that
   changes its behaviour; all of them in S1 before any change. The doc's allocation lost
   because the rewritten tests would arrive after the change they test, so the engine
   rewrite and the presentation change would be judged by goldens alone. All-in-S1
   lost because S2's presentation tests (election, naming, `init`) assert behaviour S2
   changes and would be edited twice. *Would change the call:* a cause-1 test that
   cannot pass on the sprint's pre-change code, which would show the rename is not
   behaviour-neutral there.
2. **Sprint 1 is one sprint, not two.** Options: split the reader and engine from the
   mixer, sink and measurement. One sprint won because the measurement must run on the
   finished bounded path (engine, sink and mixer together), and the default it sets is
   the one fact the later sprints build on. *Would change the call:* sprint 1's phases
   overrunning by more than 50 % at its midpoint, in which case the mixer and the
   measurement become their own sprint.
3. **The memory-limit default is measured in sprint 1, as its last phase** (control's
   brief). Until then, the limit is set only from `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`;
   with the variable unset, DuckDB runs without a limit, as today. The spill directory's
   default is not measured and lands with the mechanism. Options: a provisional default
   (the THP-`always` 1 GiB) replaced later; none until measured. A provisional value
   would be an unevidenced number that the tests and code bake in for five phases.
   The real-emit check re-confirms the default on every mode.
4. **The measurement's ladder runs from 3.0 GiB down in 0.5 GiB steps**, and the default
   is the first rung at which every invocation exits 0 and peaks under 4 GiB. Rungs
   above 3.0 GiB cannot hold the bound once DuckDB reaches its limit: everything outside
   DuckDB's limit took about 1.2 GB in the probe (2.30 GB peak under a 1 GB limit, THP
   `always`). The report states, per rung, whether the limit bound (an invocation's
   peak above the rung) so control can see whether the chosen default was ever
   exercised. *Would change the call:* every rung passing without the limit binding
   anywhere; the default then rests on the bound rather than on evidence, and that goes
   to control with the table.
5. **Only one pre-change run on the real emit: the hash and peak Claim 13 needs.** The
   doc's other pre-change figures (the triage's 4.22 and 4.41 GB, the 12.2 GB Debezium
   file sink) describe code sprint 1 deletes. Re-running the 12.2 GB case would risk
   the 15 GB host that composite's sessions share.
6. **The six windowed drips join the real-emit check's item 9 under the default limit.**
   They are not in sprint 1's measurement because the sprint branch will not carry
   `windowed-peaks-under-bound` and its window peaks would mislead. *Would change the
   call:* that sprint being on `base-format-15` before sprint 1's measurement phase;
   control may then rebase sprint 1 and the drips join the measurement.
