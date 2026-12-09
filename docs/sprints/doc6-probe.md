# Doc 6 probe pass: the corrupters design tested against running code

The probe pass of `docs/architecture/pending/corrupters-over-declared-types.md` after
review round 1 (d1c2fe0). The reviews read the doc; this pass ran it. Every figure below
was measured on this branch's code at d1c2fe0. Real-emit runs went through
`~/.claude/handoffs/control2/gate --exclusive`, one at a time, at the default thread cap
and the 3 GiB memory-limit default, with THP `always [madvise] never` for every figure.
Each real-emit script ran first on a synthetic emit of the same shape, and each script
that checks output killed a mutant before its real run. Nothing in `src/` or `tests/`
changed.

## Result

- **Statements:** 62 statements about today's code and contract checked: 47 true, 12
  imprecise, 3 false. All 15 are fixed in the doc. The impact-model rows add 10 more
  differences, and the recipe and real-emit walks add 9. All are fixed.
- **Set-based resolution works and is fast.** A 1 % `drop_events` on security-logs
  (9,036 defects) ran in 8.0 s, against the 120 s bound and today's estimated 7 hours.
  The prototype's output equals today's on 123 synthetic (fixture, config) pairs and on
  the real count-50 config.
- **Three design changes,** each recorded in the doc as a decision:
  - Decision 26: `validate` crashes on a legal retype, so the reader's C18 gains a cast.
  - R8: the contract-rule list was not closed.
  - Decision 27 (a disagreement with round 1): the event log's tie-break could not work,
    so the fold hands the event log a row ordinal.
- **One cost change:** the fold's ordinal is computed only where a `record_id` repeats
  (Decision 19). Computing it over every row nearly doubled a clean stream's peak.
- **Decision 25 gains one row and one edge:** per-column maps (`rename`, `descriptions`,
  `render`, vocabulary), with base in scope, and sites that read `history` by property.
- **Nothing for control:** no finding contradicts an owner ruling, removes an ability,
  or drops scope.

## Set-based impact resolution (Decisions 3 to 5)

The scratch prototype replaced only impact resolution for `drop_events` and
`delete_rows`: anchors, round-trip, genesis, the C11 converse, pins and membership pairs.
It ran as a fixed number of statements on one DuckDB connection under the reader's three
settings. Selection, draws, rewrites and the rule tables were today's.

| Check | Result |
|---|---|
| Identity, synthetic | `defects.json`, `base.json` and `run.duckdb` content equal on all 123 pairs: `history_series`, the bed world and both spanning fixtures; `count` and `rate` amounts, `clustered_temporal` placement, composed configs, and a tied series (`collide` then `drop_events`) |
| Mutants | dropping the C13 fold: caught 6/6; reversing the anchor's `value DESC`: caught 4/4 on the tied configs (conformant fixtures have no ties) |
| Ratio, 50,000-row `history` | prototype: `count: 1000` / `count: 10` = 0.85 s / 0.78 s (1.09), 6 statements each; today: 14.65 s for `count: 100`, 2.24 s for `count: 10` |
| security-logs, 1 % `drop_events` | **8.0 s**, peak 2,125,256 kB, 7 statements |
| security-logs, the triage's count-50 config (fingerprint `598b8ef6…` reproduced) | prototype 6.95 s, 2,169,172 kB; today 110.5 s, 2,304,680 kB; outputs equal, and today's equals the triage's run (determinism) |

Peak by phase (`ru_maxrss` after each phase, prototype, 1 % run):

| Phase | MB | Seconds |
|---|---|---|
| source conformance | 551 | 1.4 |
| materialisation | 749 | 0.5 |
| `drop_events` (canonical selection sort) | 1,630 | 1.6 |
| base-emit writer | 2,164 | 3.7 |

The Arrow working set is 373 MB. The per-defect scans cost time, not memory. The writer
and the selection sort set the peak. The reader's settings bound each instance at 3 GiB;
they do not lower a peak that is already below the bound.

## The impact model (Decisions 4, 7, 10, 11, 14 to 16)

For 66 rows, each defect was built on the bed world, `history_series` or a spanning
fixture: with today's code where it runs, by calling the operation directly where the
locator rule refuses the table, or by hand. `validate` was run on each result. 56 rows
match the doc's declared set. The 10 that differed, all fixed in the doc:

| Row | Found |
|---|---|
| retype a run column (`run__<L>`, roles `elem__run`, `engine__decision.prop__run`) to VARCHAR | `validate` raises `RunDatabaseError` (C18's SQL compares VARCHAR with an integer). A DOUBLE retype gives C6. Fixed by Decision 26 |
| null `capacity__retiring` or `booking__horizon`; retype `capacity__units` to VARCHAR | passes `validate`, but the contract fixes the type and says never NULL. Added as R8 (`contract-only`) |
| the configuration example's rename of `capacity__units` | C11, C12, C13 (the doc said C11, C12) |
| claim 23: null all three encodings of `prop__subject` | C7 passes, C18 fails |
| `typo` on `prop__run__<L>` | writes nothing on a BIGINT; dropped from the table |
| jitter on a copy (`run__<L>`, `capacity__units`) | the copy also fails C17 or C19 when its row is referenced or generated |
| a rename to a name containing `__` | fails C12 (the C12 bullet named only engine-written columns) |
| Problem §2, any-kind null and typo | null fails C7 and C18; typo fails C17 and C18; neither can write a manifest today |
| R7 and claim 53 | deleting any `engine__queue` row fails C17 through `prop__capacity__queue`; the waiter path is one subject among several |
| C17's read set | an `ids_of_kind_in` id needs at least one row of the served kind, not exactly one; copying a named row passes |

Matched, among others:

- Decision 10's four drifts;
- the `prop__serves` rename: C3 only, C17 "skipped (C3 failure)";
- Decision 14 (pinned delete: never C9; copy: C9);
- Decision 15 (C19 on `made_by` and `arrives` phantoms, C13 on a tracked type, nothing on
  `doctor`, `staff` or `engine__decision`);
- Decision 16 (C20 beside C10 exactly when the join rises; `overlap` and `gap` silent;
  highest-index delete silent, lower C20);
- Decision 8's ties and post-slice offsets, which pass;
- Problem §2's C17, C19 and C20.

`validate` runs C1 to C20 in order. Each check reads the sidecar itself, so C17 skips by
its own C3 test, not because C3 ran first.

Only the conformance spanning fixture (`tests/reader/_fixtures_build.build_spanning`)
carries `elem__eligible` with `ids_of_kind_in: prop__serves`. The doc now names it
wherever it meant that fixture.

## The fold (Decision 19), the event-log tie-break and the cost

The row-grain fold was prototyped as a drop-in builder and patched into every caller.

**Identity.** The derivations, streaming, source and playback suites run with the
prototype: 1,693 passed and 163 xfailed, exactly as without it. Only the four fold-text
golden tests changed. No shipped test pins today's squared count. The doc said some did;
fixed.

**Counts.** Bed world, `t001` duplicated. Each run was repeated, and every output was
deterministic:

| Emit | Projection | Today `c`/`u` | Row-grain `c`/`u` |
|---|---|---|---|
| clean | every projection | 1 / 2 | 1 / 2 (byte-identical) |
| exact copy | `[name]`, `[name, status]` | 4 / 4 | 2 / 4 |
| exact copy | `[]`, `[status, shift]` | 2 / 2 | 2 / 4 |
| conflicting copy (`name` typo) | every projection | as exact | 2 / 4 |
| tied (`collide` `t001` `shift` onto 1·DAY) | every projection | 1 / 1 | 1 / 1 (byte-identical) |

**The event log.** The fold fixes the count, but the log's `changes` comes from a `LAG`
partitioned by `record_id` alone, so copies are diffed against each other:

- exact copy: 2 `create`, **2** `update` (the second copy's updates diff to `{}` and are
  dropped), so claim 38's 4 was false under the design;
- conflicting copy: 4 `update`, two of them phantom `name` flips between the copies.

Round 1's tie-break on the `changes` text cannot help: `changes` is computed before
`id`. Partitioning the `LAG` by `(record_id, ordinal)`, with the ordinal in the `id`
key, gives 2 `create` and 4 `update` for both copies, each copy's own changes,
deterministic, and unchanged on the clean emit. That is Decision 27.

**Cost on clean security-logs.** Two streams: `host` with `[name]` (756,968 events) and
`engine__decision` with `[decision_type, context]` (438,499 events). Then
`docs/examples/security-logs/source.yaml`, with an event log of 753,252 rows.

| Run | Today | Ordinal over every row | Ordinal only where a `record_id` repeats |
|---|---|---|---|
| streams | 10.74 s, 662,488 kB | 11.42 s, 1,205,964 kB | 10.79 s, 723,672 kB |
| source export (ordinal-partitioned log) | 6.05 s, 2,647,804 kB | 6.53 s, 2,875,068 kB | 6.33 s, 2,791,924 kB |

In every variant the stream files were byte-identical to today's and the source database
was equal table by table. Decision 19 now specifies the repeated-rows form. The
checked-in `docs/examples/security-logs/stream.yaml` still names format-13 kinds, so
item 12 now names its own streams.

## Corrupted-emit probe

| Joined, ordered or recomputed surface | Probe | Result |
|---|---|---|
| fold grain | exact, conflicting and tied bed-world emits, every projection, twice | n·(1 + U + D) in every projection; deterministic; current-value image from its own row |
| event log on `changes` | as above | Decision 27 |
| relaxed column check on a marked bundle | bed world with `patient.prop__name` (author) and `bed.prop__capacity__units` (engine) dropped, marker added; all 59 non-corrupt recipes | the marker leaves `validate` unchanged (C11, C12); 18 of 59 recipes raise today, each at an output column list; base raises on a `rename` of a dropped column, which the site table now covers; no recipe names the engine column, so none raises for it |
| foreign keys into an omitted table | site analysis | a join column is a reference or identity column, which no operation drops, so the cascade arises only from a key built from a payload column; the doc says so |
| `row_census` recompute | the contract's derivation in SQL, synthetic first with a one-count mutant | on clean security-logs it equals the producer's own census; on the corrupted outputs the copied census is stale (`history`, `records__host`, `records__account`, the `host` and `account` series) |
| base writer marker | added to a bed-world bundle by hand | all checks unchanged; the sidecar's top level is open |

## Real-emit check observability (Decision 24)

Each target was checked read-only against security-logs and nhs at `5f64ab82`. The doc
now says, for each item, what can be observed:

- **C9 depends on the draw.** All 17 pinned hosts are listed, so a 12-host draw misses
  them 14.8 % of the time. The config adds a pinned-host duplicate by `where`.
- **More codes than listed:** `insert_rows` on `host` adds C13; mispointing a
  decision's subject can add C18.
- **`overlap` injects nothing on nhs.** Each holder row's `elem__granted_at` equals its
  join, so every member timeline is one row. It is observed on security-logs'
  `roles__bound` (273 multi-row timelines).
- **Waiter outcomes are fixture-only:** nhs has no waiters at the pin, and security-logs
  has no queue.
- **Item 7:** D is 0 for every host.
- **Item 11:** the earlier base config renames `prop__state__dispatch`. Before this pass,
  base would have raised.
- **Item 12:** no earlier streaming wall time survives. The baseline is now the
  pre-sprint-5 tree, run in the same check.

## The recipe read (Decision 22)

All 27 lines were run on the extended bed world, built in scratch (21 `history` rows,
3 team holders, conformant), and `validate` was run on each. Each recipe changes
something visible, and the failing sets match the code part of each line. The fixes:

- `mutate-string-dirt`: the union gains `none`.
- `event-outage-window`: p002's and t002's lost seeds give C13 only. C6 cannot fail on
  an emptied series.
- `phantom-ghost-records`: moves to `staff`. One doctor gives an empty resample pool, so
  the "ghost" is a same-named copy.
- `mispoint-reference`: gains `where: {join_index: "1"}`. At rate 1.0 it repeated
  `point-in-time-dangle`'s lesson.
- `interval-overlap-and-gap`: quotes `join_index` (a `where` value is a string), and its
  comment says both holds end at 2·DAY + 21 h.
- No recipe teaches R6 to R8, and the doc says so.

## Disagreements

- **Decision 27 against review round 1's event-log tie-break** (`changes` text). The tie
  sits upstream of `changes`, in the `LAG`. Round 1's rule made claim 38 false for an
  exact copy and left a conflicting copy's `changes` content order-dependent.

## Scratch and kept outputs

Scratch (prototypes, fixtures, forks' experiments) is deleted. Kept under
`~/.cache/forge-control/doc6-probe/`: result, timing, hash and log text files only. The
run outputs (corrupted emits, streams, exports) were deleted after their hashes were
recorded.
