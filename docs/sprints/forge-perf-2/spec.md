# Sprint: forge-perf-2 — forge's performance round, second part (plan finish item H1)

## Purpose

The second part of forge's performance round: phases 3 to 9 of the plan control accepted at
44d25521 on 2026-12-22 (the date-range guard, `validate`, base copy order, `corrupt`'s memory, the
CSV writer, the DuckDB writers, cleanup). Control split the round on 2026-12-22: the first part
(**forge-perf**: phase 0 the cost kit `tools/qa/asks_cost.py`, phase 1 the horizon store, phase 2
the event log staged arm by arm) lands by itself because loom's whole-tape play (G2) waits only on
it. This part is cut from forge main after forge-perf lands and builds on its staging surface
(`reader/staging.py`: `StagedRelation`, `staged_relation`, `staged_reference`,
`Emit.register_staged`; single-read relations are dropped after the first statement that reads
them). Phase numbers are kept (3 to 9) so the plan's and the findings' references stay valid.

Standard tier. No demo files (control 2026-12-22): each phase's tests are its evidence. Owner
2026-12-22: no fixed percentage decides a phase. A phase is reverted only if its output moves, or if
it makes the code worse without the gain that was its reason; a change adding more than 50 % wall
or peak to a run is fixed in the same phase.

**Base and baselines.** The base is forge main once forge-perf has landed (forge-fixes and
format-20-examples are in it). Take every "before" of § 4 (items 3 to 6) again on that base before
phase 3: forge-perf's captures (on b0b1992a and on its own commits, deleted after it landed) are
not proof of identity for a later base. A difference between captures on two bases
is the base's, not this sprint's. forge-fixes (on main) changed `incremental/driver.py` and
`reader/conformance.py`, which phases 3 and 4 edit; read them on the base, not in the prototypes.
The figures below were taken on 787458a0 (the same `src/` as main 0d7aa9dc) and are the plan's;
phase 0's `tools/qa/asks_cost.py` takes the asks' figures from forge-perf on.

## Control's amendments at launch (2026-12-23)

Control's words on the plan, binding on every phase; they override the plan's text where the two differ.

1. **Baseline.** The base is forge main a0ee43a1 (PR #140, forge-perf, merged). The first part changed
   after this plan was written: every spec now carries its staged relations (`QuerySpec.staged`) and every
   site that runs a spec's parts registers them first (`register_spec_staging`, `query_spec_arrow`); the
   store holds two horizons, registrations included. Read `src/fabulexa_forge/reader/staging.py` whole
   before phase 3. **Phase 3 stages its guarded result through that same surface**: the staged guarded part
   is a staged relation the spec carries, registered by the same sites, not a private materialization.
   The contract of `stage_guarded_specs` below is adapted to it (its name and shape may follow the surface
   as landed; record the choice).
2. **"Before" captures** are taken on a0ee43a1, batched, before phase 3: on a frozen clone
   (`~/.cache/forge-perf-2-build/base-tree`, label `before0`) with forge-perf-a's kit copied to
   `~/.cache/forge-perf-2-build/kit/` (changed copies only there). Every phase's "after" is taken on a
   second clone at the phase commit, never in this worktree.
3. **Worth** (owner, policy.md § Performance): decided from the measurement, no fixed percentage. Finished
   work that is better architecture is kept; a phase is reverted only if output moves or the code is worse
   without its gain. The 50 % gate stays.
4. **Bounded state.** Nothing a phase keeps may grow with the length of a play or the number of asks.
   Every cache, registry or list a phase adds has a stated bound and a test of that bound over many asks
   (or windows, or operations).
5. **Docs, phase 9.** The old times and peaks that pages quote (`docs/corrupters.md` about lines 761 and
   766, `docs/CAPABILITIES.md` about 879-882 and 897-900, `docs/defect-visibility.md` about 367-384,
   `docs/qa/merge-gate/matrix.md`) are put right from the final measurements. Also, small: the spanning
   variant `c15_machinery_true` expects C12 beside C15 (composite's checker fails both, as the
   contract's C12 states).
6. **No golden and no capture may move** (`allowed/forge-perf-2.toml` lists none). A move is a defect:
   the phase stops and finds it.
7. **Files of the session beside this one** (log-render): `src/fabulexa_forge/config/models.py`,
   `src/fabulexa_forge/exporters/source/plan.py`, `src/fabulexa_forge/exporters/source/events.py`,
   `docs/architecture/source.md`. No phase edits them; phase 9's `source.md` § Forward constraints update
   is left to after log-render lands (recorded as a decision).

## How it was measured

- Trees: `landed` = forge main 5bd7eb3d + the three accepted branches merged (787458a0), and
  main 0d7aa9dc once it landed. The two have the same `src/` and `tests/`; they differ only in
  Cascade's `base.yaml` (comments) and `stream.yaml` (`created_sim_time` on six topics), so
  only Cascade's stream rows are re-measured on main.
- Emits: `~/.cache/forge-control/emits/65e40fad5/<world>/bundle` (nhs, security-logs, retail,
  cascade-coffee-supply), read only.
- Each row is one process under `~/.claude/handoffs/control2/gate --exclusive`
  `/usr/bin/time -v`: wall, peak RSS (GiB = kB / 1024²), CPU seconds (user + sys) and the
  1-minute load at its start. **THP `always [madvise] never` for every figure.** DuckDB at
  forge's defaults (4 threads, 3 GB limit). The harness (`m.sh`, `asks.py`, `baseline.sh`) is
  described in § Measurement kit; outputs and logs are kept in `~/.cache/forge-perf-plan/`.
- Disturbance: all runs share the machine with other sessions' editors and agents (load 2 to
  4 at most starts). Rows whose start load exceeded 8 are marked `*`: their wall may be
  disturbed, and their CPU seconds are given instead where it matters. The baseline agrees
  with the 2026-12-22 nightly on the same code (nhs drip 36.0 s nightly vs 35.5 s here; nhs
  dimensional 6.63 vs 6.58 s; security-logs dimensional 9.03 vs 8.97 s).
- Before/after figures are medians of two or three runs where the effect is small against run-to-run
  noise (up to 15 % on one tree); an effect of a factor of two or more is shown on one run each side,
  as control allowed (2026-12-22: "figures good enough to decide each item").

## 1. Where the time and memory go today

`F` = `<tree>/.venv/bin/fabulexa-forge`, `E` = the emit root, `X` = `<tree>/docs/examples`.
Peaks in GiB. One run each on `landed` (787458a0, same src as main).

| Row | Command | nhs | security-logs | retail | Cascade |
|---|---|---|---|---|---|
| validate | `F validate E/<w>/bundle` | 2.98 s / 0.27 | 2.46 s / 0.56 | 2.06 s / 0.36 | 15.49 s / 0.48 |
| base | `F export E/<w>/bundle X/<w>/base.yaml OUT --fmt csv` | 1.91 s / 0.40 | 3.02 s / 0.84 | 1.84 s / 0.56 | 4.98 s / 0.46 |
| source | same, `source.yaml` | 4.68 s / 1.37 | 4.25 s / 0.64 | 2.10 s / 0.56 | 13.70 s / **2.65** |
| dimensional | same, `dimensional.yaml` | 6.58 s / 0.46 | 8.97 s / 1.22 | 2.21 s / 0.51 | 11.18 s / 0.55 |
| stream | `F stream E/<w>/bundle X/<w>/stream.yaml --fmt jsonl --sink file --out OUT --fast` | 7.56 s / 1.10 | 6.12 s / 0.79 | 2.53 s / 0.59 | 12.79 s / 1.30 (main's `stream.yaml` with `created_sim_time`: not measured) |
| drip (the tape's last day) | `F export ... dimensional.yaml OUT --fmt csv --from D --to D+1` | **35.45 s / 2.10** | 10.26 s / 2.03 | 2.38 s / 1.01 | **refused**: DuckDB out of memory at 3 GB after 27-36 s (two runs) |
| corrupt | `F corrupt E/<w>/bundle --config X/<w>/corrupt.yaml --out OUT` (Cascade: `tools/every_operation.py`'s config, it publishes none) | 9.83 s / 1.80 | **45.61 s / 3.42** | 7.28 s / 1.94 | **75.7 s* / 6.98** (over the 4 GiB bound) |

The board's asks (Cascade, `docs/sprints/cascade-board/asks.md` on loom-port, reproduced
through forge's own API with `asks.py`: `open_shaped_playback(...).window(T1, T2, tables=(t,))`
or `.state(T, tables=(t,))`, one table per ask as loom asks; "mid" = the cadence edge after half
the tape). One process per round; peak is the round's.

| Round (Cascade) | Asks | Command | Wall / peak | Refused (out of memory at 3 GB) |
|---|---|---|---|---|
| the board's app (11 source tables), window 4 h, mid | 11 | `asks.py E/cascade/bundle X/cascade/source.yaml --at 0.5 --cadence 4h --tables <app>` | 24.7 s / 3.32 | `versions` |
| app, state at day 0 (what a relation connector provisions) | 11 | `... --at 0 --ask state` | 17.3 s / 2.38 | `versions` |
| the board's warehouse (14 dimensional tables), window 24 h, mid | 14 | `... dimensional.yaml --at 0.5 --cadence 24h --tables <warehouse>` | 11.4 s / 1.59 | none |
| warehouse, state at day 0 | 14 | `... --at 0 --ask state` | 58.8 s / 3.35 | `dim_account`, `dim_order`, `dim_employee` |
| warehouse, state mid | 14 | `... --at 0.5 --ask state` | 104.4 s / 3.62 | 5 |
| every source table, window 1 h, mid | 52 | `... source.yaml --at 0.5 --cadence 1h` | 58.4 s / 3.32 | `versions` |
| every dimensional table, window 24 h, mid | 56 | `... dimensional.yaml --at 0.5 --cadence 24h` | 76.9 s / 3.40 | `fact_shift`, `fact_roster_assignment` |
| every dimensional table, state mid | 56 | `... --ask state` | 357.7 s / 3.65 | most dimensions (asks.md's list) |
| the stream's one pull (cdc head) | 1 | `asks.py E/cascade/bundle X/cascade/stream.yaml` | 9.1 s / 1.28 (on main: not measured) | — |

**Where it goes** (statement-level profiles: every DuckDB statement on the emit's connection
timed, and the peak-RSS rise attributed to the statement that caused it; `expprof.py`, `sqlprof.py`):

1. **Every playback ask and every drip window re-derives the tape up to its instant inside each
   statement.** A truncated-tape relation (`records__<kind>` as of T: one history as-of join per
   tracked property, three translation joins per reference) is a CTE that DuckDB inlines at each
   read site. One source ask on Cascade (`support_cases`, 1,697 rows) runs 17 statements, each
   carrying all 100 CTEs (368 KB of SQL); its main statement takes 2.8 s. The same statement over
   the 10 relations it reads, each materialized once, takes 0.99 s to materialize and **0.05 s**
   to run, and a second ask at the same instant pays only the 0.05 s. `dim_account`'s state ask
   at mid-tape is refused for memory after 23.5 s as sent; over its 6 relations materialized
   (0.66 s) it answers in 0.05 s. The nhs drip runs 216 statements of 0.5 to 0.8 s each, every
   one re-deriving the horizon; its range-guard aggregates set most of the peak's rises.
   Pruning the 90 unread CTEs alone gains nothing (2.87 vs 2.76 s): the cost is the inlined
   derivation, not the SQL text.
2. **The source event log is one statement.** On Cascade, 23 arms (one per events source,
   358 `LAG` windows) under one global `ROW_NUMBER` sort of 714,645 wide rows: 5.2 s of 13.3 s,
   lifting the peak from 0.47 to 2.78 GiB alone. Thread count, a batched fetch and
   `preserve_insertion_order=false` do not move it (2.3 to 3.0 GiB in every variant): the memory is
   the plan, not the result. Run arm by arm into one staged table and numbered over it, the same
   rows come out (identical digest) in 3.4 s at 1.5 GiB.
3. **The date-range guard runs each guarded fact query twice** (MIN/MAX, then the write): 32
   statements, 1.5 s of nhs dimensional's 6.6 s (23 %); 0.3 s of security-logs' 9.0 s (3 %).
4. **The CSV writer is most of a large CSV export.** security-logs dimensional: 3.4 s converting
   Arrow columns to Python values (`_converted_at_once`, a round-trip check per temporal column)
   and 2.6 s in `csv.writerows`, of 9.0 s. No finding names it; found by this measurement.
5. `corrupt`, `validate`, the base copy order and the S5 memory rises: § 2 (profiles by three
   prototype agents in scratch worktrees, each measured through the same gate).

## 2. Each item: build, leave or file, ranked by what the data says it is worth

Owner, 2026-12-22: a round measures, then decides from the data what is worth doing; no fixed
percentage. Finished work that is better architecture is kept; what makes the code worse without
a gain that pays for it is left out. The gate stays: a change adding more than 50 % wall or peak to
a run is fixed in the same sprint. Ranked by gain × who feels it, against effort and the design.

| Rank | Item (finding) | Measured gain | Who feels it | Effort | Design | Decision and reason |
|---|---|---|---|---|---|---|
| 1 | **Horizon store** (`a-board-whose-asks-cost-more-than-their-windows-cover-...`, forge's part; closes `nhs-drip-s-peak-memory-rose-27-...`) | Cascade board rounds 4 to 28 times faster (app 24.7 → 6.2 s, warehouse state 104 → 5.2 s), peaks 3.3-3.7 → 0.3-1.3 GiB, **every refused ask answers**; nhs drip 35.5 → 8.2 s, 2.10 → 1.03 GiB; Cascade's drip, refused today, runs; output identical (306 source answers, 37 drip files) | loom's board (G2's whole-tape play waits on it), every drip (nightly, the One World daily drip), any playback consumer | 8 h | **Better**: a horizon derived once instead of in every statement; the `MATERIALIZED` heuristics go | **Build, phase 1.** The largest gain in the round and the one item that unblocks other work. |
| 2 | **validate** (`validate-on-cascade-43-at-base-format-20`) and C1's cached validator (`conformance-check-c1-...`) | Cascade 15.2 → 9.1 s, nhs 2.97 → ≈ 2.0 s; C1 alone 0.09 s per run and ≈ 10 s of each `make check`; output identical on three corrupted bundles | every `validate` and `corrupt` run (corrupt validates), the test suite | 4 h | One catalog snapshot: better. C6/C22 compare in SQL with the codec kept for rows that may fail: a second comparison path, kept narrow. C1: better (the schema checked once, its error path kept) | **Build, phase 4**, C1 included. |
| 3 | **The event log staged arm by arm** (`source-event-log-s-lag-json-stage-...`) | Cascade's source export 13.70 s / 2.65 GiB → 11.65 s / 1.80 GiB (one run each, output identical); the log stage alone 5.1 s / 2.68 GiB → 3.4 s / 1.5 GiB | every source export, source drip and the `versions` ask (the board's app log) | 4 h | Neutral: the same staging surface as rank 1; the arms' SQL unchanged | **Build, phase 2.** The largest peak of any published export. |
| 4 | **The CSV writer: stream, write, render by column** (new; closes `security-logs-s-dimensional-export-peak-rose-...`) | security-logs dimensional peak 1.23 → 0.99 GiB from streaming DuckDB's batches and writing straight to the file (medians of 3, marked agent); rendering columns in Arrow: **not measured** (identical on fixture edge cases; the build measures it first, see phase 7) | every CSV export of every published dataset | 5 h | Streaming and writing straight: better (no whole table held twice). Arrow rendering: two paths (Arrow for six types, today's Python path for the rest), justified only by a wall gain still to be measured | **Build, phase 7**: streaming and the direct write on their measured peak and better design; the Arrow rendering only if the phase's first measurement shows it takes a real share of the 6 s security-logs spends rendering (profile: 3.4 s converting, 2.6 s `writerows`), else left out. |
| 5 | **corrupt lets go of what it no longer needs** (`corrupt-holds-its-working-set-in-arrow-...`) | security-logs 3.40 → 2.69 GiB (one run), 45.9 → 41.7 s; Cascade 6.98 → 6.02 GiB; output identical | `corrupt` users (workshop's corrupted bundles, later) | 5 h | Better: releases each operation's kept tables, one copy fewer; DuckDB's allocator thresholds set on corrupt's own connections, not process-wide | **Build, phase 6.** |
| 6 | **Base mode orders copies only where a record is copied** (`s5-sprint-4-s-total-copy-order-...`) | security-logs base 0.84 → 0.64 GiB, retail −10 % (medians of 3); output identical clean and marked | base exports (the answer keys) | 3 h | Equal: the total order stays exactly where it means something (copies); one count decides | **Build, phase 5.** |
| 7 | **The date-range guard reads a staged result** (`the-date-reference-range-guard-re-runs-every-fact-query-...`) | nhs dimensional 6.82 s / 0.45 GiB / 15.2 CPU-s → 5.48 s / 0.38 GiB / 10.9 CPU-s (one run each, the second at load 11.5, so CPU seconds are the steadier figure: −28 %); output identical; the drip's share comes on top of rank 1's | dimensional exports and drips with a calendar (nhs, Cascade, saas-billing) | 3 h | Better: the fact query runs once; "refuse before any write" kept | **Build, phase 3.** A fifth of a calendar export's time, and the simpler flow (one evaluation). |
| 8 | **The DuckDB writers under the reader's settings** (`forge-s-export-writers-open-duckdb-without-...`) | not measured on the change (base: security-logs dimensional `--fmt duckdb` 3.98 s / 1.19 GiB, Cascade source 8.89 s / 2.84 GiB, nhs dimensional 4.85 s / 0.45 GiB) | `--fmt duckdb` exports and the incremental cursor | 1 h | Better: every connection under one settings builder, host-independent | **Build, phase 8** (the design reason alone carries it; the measurement only checks it costs nothing). |
| — | Ranking only tied kinds (`s5-sprint-4-s-always-ranked-carry-...`) | retail stream 0.54 → 0.52 GiB, nhs −2 % | — | 2 h | Worse: a branch for a gain within run-to-run noise | **Leave** (will not fix). |
| — | The closing-version relation on marked bundles only (`s5-sprint-5-s-per-row-closing-version-...`) | nhs dimensional 0.45 → 0.38 GiB, wall flat | — | 2 h | Worse: clean and marked bundles would compile differently, the uniformity S5 chose | **Leave**; the better remedy the finding names (share the SCD rows' numbering with the `_rows` CTE) is unmeasured: the finding stays open with these numbers. |
| — | corrupt's per-cell reads and DuckDB's failed `import pandas` per parameterized query | −9 % to −11.5 % of corrupt's wall; the whole-column read (−21 %) broke the operations' memory-scaling tests; the pandas fix as prototyped is a process-wide import hook | `corrupt` users | 6 h | The hook is a hack; a windowed read is fine but unproven | **File** (medium): a scaling-safe column read, and parameter-free hot queries instead of the hook. |
| — | Cascade's corrupt over 4 GiB (new) | 6.98 GiB today, 6.02 after rank 5: two ≈ 3.4 GB spikes of sorted `history` copies in `freeze_series` and `shift_sim_time` | Cascade's corrupted bundles (none published yet) | design | — | **File** (large, design), due before Cascade gets a corrupt config. |
| — | A literal per-window ask cost (§ 3 options 1, 2) | not needed by § 3's numbers | a later, longer board | design | — | **File** (large). |

## 3. The playback asks

**What forge must change.** An ask today costs its horizon because every statement of every ask
re-derives the truncated tape inline (§ 1, cause 1): the cost is per statement, and an ask has
10 to 20 statements. The change is a **horizon store**: each truncated-tape relation an ask reads
is materialized once per horizon, on the emit's own connection, and every later statement at that
horizon (the same ask's checks and notices, the next table's ask, the next window's start horizon)
reads it. Phase 1 builds it. Measured on the prototype (Cascade, the board's own tables):

| Round | Today | With the store |
|---|---|---|
| app (11 source tables), window 4 h, mid | 24.7 s, 3.32 GiB, `versions` refused | 6.2 s, 1.19 GiB, all answered |
| app, state at day 0 | 17.3 s, 2.38 GiB, `versions` refused | 4.0 s, 0.48 GiB |
| warehouse (14), window 24 h, mid | 11.4 s, 1.59 GiB | 6.5 s, 1.13 GiB |
| warehouse, state day 0 / mid | 58.8 s / 104.4 s, 3 / 5 refused | 4.4 s / 5.2 s, 0.34 / 0.66 GiB, none refused |
| all 52 source tables, window 1 h, mid | 58.4 s | 10.4 s, 1.28 GiB |
| all 56 dimensional tables, window 24 h, mid | 76.9 s, 2 refused | 17.5 s, 1.18 GiB, none refused |
| all 56 dimensional tables, state mid | 357.7 s, most refused | 12.9 s, 0.80 GiB, none refused |

Per ask after the store: median 0.1 to 0.3 s; the dearest are `versions` (the event log, 2.2 s)
and `fact_order_line` (0.9 s). **The whole-world asks fit in memory**: no round of the board's
tables passes 1.3 GiB, and every ask refused today at 3 GB (and at 6 GB) answers at 3 GB.

**Does an ask then cost about its window?** Close to it, not literally. With the store a
cadenced round pays one horizon's materialization (the relations its tables read, at the new
window end; the start horizon is the previous round's end, already held) plus each table's
compile over materialized relations, which grows with the state at T, not with the window. For
the board that is the difference that matters: loom's sustainable speed is cadence ÷ round
time, and the app's 4-hour round drops from 24.7 s to about 6 s (speed ≈ 2,300 instead of ≈ 580),
the warehouse's daily round from 11.4 s to 6.5 s. The one whole-tape play (G2's last proof) then
needs no ask over 3 GB and no round over about 18 s at the board's cadences.

**A literal per-window cost is design-sized**, and this plan files it rather than builds it
(it is not needed for G2 by these numbers). Options, for the finding:
1. *Advance the horizon*: derive the relations at T2 from those at T1 by applying only the
   history in (T1, T2] (records touched in the window recomputed, the rest carried). Cost ∝
   window for the store; each table's compile still reads the whole state at T.
2. *Per-table delta compile*: each output table compiled as a delta over the window's events
   (incremental view maintenance). Cost ∝ window end to end; a second compile path per mode
   to keep identical to the full export — the largest risk to fidelity.
3. *Batch the round on loom's side*: one ask naming all of a head's tables (forge supports
   `tables=S` today); with the store it saves only the per-ask Python (about 0.05 s per table).
Recommendation recorded in the finding: 1 if a later board needs sub-second rounds on a tape
longer than Cascade's; nothing before.


## Prototypes and data

Every prototype's diff against main's source is in `~/.cache/forge-perf-plan/prototypes/` (`horizon-logsplit-guard.patch`: phases 1-3, env-gated hacks at the reader to measure, not to copy; `validate.patch`; `marked.patch`: phase 5 under `MP_B`, phase 7's streaming under `MP_D1`/`MP_D3`; `corrupt.patch`; `csv-rendering.patch`; `duckdb-writers.patch`), with the measuring kit (`kit/`). Every row's log, time file and output: `~/.cache/forge-perf-plan/`.

## Scope

**Capabilities touched** (`docs/CAPABILITIES.md`): the dimensional exporter (the date-range
guard), playback tier 2 and the incremental driver (each window's write), conformance (`validate`),
the base exporter (copy order), the corrupters (memory) and the writers (CSV streaming and
rendering, DuckDB writers' settings).

**Not included**
- forge-perf's phases 0 to 2 (the cost kit, the horizon store, the event log): landed first.
- A literal per-window ask cost (§ 3, options 1 and 2): filed as a large finding.
- The streaming engine and tier-1 playback: they read physical tables through batched cursors.
- Anything that changes what an author writes or a consumer reads (§ Visible).

## Breaking changes

None outside forge.

## Success criteria

- [ ] Every phase's gain check is recorded (its named rows before and after on the real emits) and no
      § 1 row is more than 50 % worse; a gain far from its prediction is explained in the phase note.
- [ ] Every output byte-identical (§ 4): no golden under `tests/**/golden/**` moves; the
      clean-identity kit's `compare` matches on every published config (Cascade's included);
      the answer digests of § 4 match; drips and corrupted bundles equal.
- [ ] `make check` green at every phase (`flock -o ~/.claude/handoffs/control2/forge-suite.lock ~/.claude/handoffs/control2/gate make check`).

## Contracts

Signatures and docstrings only; no defaults (Principle 7); nothing for later work (Principle 8).
The staging surface (`reader/staging.py`, `Emit.register_staged`) is forge-perf's and is used as it
landed.

```python
# src/fabulexa_forge/exporters/date_dimension.py  (modified; phase 3 if kept)

def stage_guarded_specs(specs: "Sequence[QuerySpec]") -> "list[QuerySpec]":
    """Stage each part of every spec the range guard probes, and return the specs with those
    parts replaced by `staged_reference(...)` of their single-read relation, carried in the
    spec's `staged` (the others unchanged). Pure: the sites register the relations.
    `check_date_refs_in_range` then probes the staged rows and the writers or the asks read
    them: the fact query runs once, the guard still refuses before any write, and the rows
    written are the staged rows in their staged order."""
```

Adapted per amendment 1: the landed signature takes no emit (the sites register what the
returned specs carry, `register_spec_staging`).

## Phases

Gates, every phase (policy § Verification budget, forge; control 2026-12-22): `flock -o
~/.claude/handoffs/control2/forge-suite.lock ~/.claude/handoffs/control2/gate make check`
(lint, mypy strict, the whole suite at 12 workers; queue for the lock, never drop to 6). A
failing run stops early; after a fix the failed tests first, then `make check` once. Each phase
ends with its **gain check** on the real emits: its named rows, before (the phase's base commit)
and after, one exclusive run at a time, batched, letting waiting suites through after about ten
minutes of exclusive time. The check confirms the predicted gain and that no row of § 1 got more than
50 % worse (the policy's gate: fixed in the same phase). A phase is reverted only if its output moves
or it makes the code worse without the gain that was its reason (owner, 2026-12-22). The byte-identity check of § 4 for the rows it touches runs in the same batch.


### Phase 3: The date-range guard reads a staged result — 3 h
**Cause:** `check_date_refs_in_range` runs each guarded fact query a second time for MIN/MAX
(1.5 s of nhs dimensional's 6.6 s; where nhs drip's peak climbed). **Purpose:** each guarded part is
staged once as a single-read relation (`stage_guarded_specs`); the guard aggregates the staged rows,
the writers and the shaped asks read them; the fact query runs once; "refuse before any write" holds
(every guarded spec is staged and checked before the first write).
**Gain check:** nhs dimensional and nhs drip wall, CPU seconds and peak, Cascade's drip (prototype nhs dimensional 15.2 → 10.9 CPU-s, 0.45 → 0.38 GiB).
**Steps:** none.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/exporters/date_dimension.py` |
| Modify | `src/fabulexa_forge/exporters/dimensional/engine.py` (the full-export entry stages before guarding) |
| Modify | `src/fabulexa_forge/incremental/driver.py` (each window's write) |
| Modify | `src/fabulexa_forge/playback/shaped.py` (`window`, `state`) |
| Create | `tests/exporters/dimensional/test_guard_staged.py` (a violation still refuses before any file exists; written rows equal the part's, in order; a duckdb and a csv write; a window; a shaped ask) |

Prototype: scratch branch `proto-horizon`, commit `range guard reads a staged relation`; the
date-dimension, incremental, playback and recipe tests passed (but for phase 1's migrated files).


### Phase 4: validate reads the catalog once and compares cells in SQL — 4 h
**Cause:** each check re-reads the catalog, and C6 (and C22) render every cell in Python to
compare it (finding `validate-on-cascade-43-at-base-format-20`). **Purpose:** one catalog snapshot
per run; C6 and C17 compare in SQL (built: C22 already compares in SQL on a0ee43a1, `_series_breaks`; the prototype's second compare is C17's) and send only the rows that may fail to the codec, so every
message is the codec's as today. C1's validator is built and schema-checked once per process, its `SchemaError` path kept inside C1.
**Gain check:** Cascade and nhs `validate` wall (prototype −40 %, −30 %); its first check is `validate`'s
stdout, stderr and exit identical on the four clean emits and three corrupted bundles.
**Steps:** none.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/reader/conformance.py` |
| Create | `tests/reader/test_conformance_sql_compare.py` (C6/C17: every DuckDB type, a DOUBLE left to the codec, a failing row's message unchanged) |

Prototype: `~/.cache/forge-perf-plan/prototypes/validate.patch`.

### Phase 5: Base mode orders copies only where a record has copies — 3 h
**Cause:** S5 sprint 4's total copy order runs on every records table of every bundle. **Purpose:**
the total order only where a record is copied (a marked bundle, or a duplicated `record_id`).
**Gain check:** security-logs and retail base peak (prototype −24 %, −10 %, medians of 3).
**Steps:** none. Same files as origin-off (`exporters/base/renders.py`), already on main.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/exporters/base/engine.py`, `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `tests/exporters/base/test_renders.py` (add: a clean table takes the plain order; the existing copied-record test unchanged) |

### Phase 6: corrupt lets go of what it no longer needs — 5 h
**Cause:** `corrupt_emit` keeps every operation's pre-operation tables to the end, DuckDB keeps its
freed buffers, and the base writer sorts into a second Arrow copy. **Purpose:** drop each
operation's kept tables once its impacts resolve; sort straight into the output DuckDB; lower
DuckDB's allocator flush thresholds on corrupt's own connections (not process-wide).
**Gain check:** security-logs and Cascade corrupt, wall and peak, median of three (prototype:
3.40 → 2.69 GiB on one run). Kept on identical output even if the gain is smaller: the design is better.
**Steps:** none.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/corrupters/engine.py`, `src/fabulexa_forge/corrupters/base_writer.py`, `src/fabulexa_forge/corrupters/state.py` |
| Modify | `tests/corrupters/test_base_writer.py`, `tests/corrupters/test_working_connection.py` (the tests that patch `_canonical_rows`), and the spy test of typed projections |

**Handoff after phase 5** (`HANDOFF.md`, "HANDOFF READY").

### Phase 7: The CSV writer streams, writes and renders by column — 5 h
**Cause:** `write_csv` materializes a whole part as Arrow, renders every cell in Python
(`to_pylist`, a round-trip check per temporal column) and buffers the table's whole CSV text before
writing it. **Purpose:** read the part as DuckDB record batches (`fetch_record_batch` on the emit's
connection), write each batch straight to the file, and render the six common types (string,
integer, boolean, date, timestamptz at µs, nothing else) as Arrow compute does it, byte for byte as
`csv.writer` would; every other type keeps today's Python path.
**Gain check:** security-logs dimensional and Cascade source wall and peak (streaming and direct
write: 1.23 → 0.99 GiB on security-logs, medians of 3); the Arrow rendering is measured first, on its own, against `_converted_at_once` + `writerows` (≈ 6 s of security-logs dimensional's 9 s): kept if it takes most of that, left out otherwise.
**Steps:** none.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/writers/csv.py` |
| Modify | `src/fabulexa_forge/reader/carriage.py` (a batched form of `carry_query`) |
| Create | `tests/writers/test_csv_rendering_parity.py` (per rendered type: NULL, quoting of `,` `"` `\r` `\n`, a lone empty field, DST offsets, pre-1970 instants, floats left to Python; byte-equal to `csv.writer` over `_format_column`) |

Prototypes: `forge-csv` (rendering) and the marked agent's `MP_D1`/`MP_D3` (streaming, direct write).

### Phase 8: The DuckDB writers open under the reader's settings — 1 h
**Cause:** `writers/duckdb.py` (two sites) and `incremental/cursor.py` call `duckdb.connect` directly,
taking the host's cores and memory instead of the 4-thread cap, 3 GB limit and spill directory.
**Purpose:** `connect_configured` at each site. **Gain check:** security-logs dimensional `--fmt duckdb`
wall and peak no worse than the base figures in § 2 rank 8; the reason to build is the design.
**Steps:** none.

| Action | File |
|---|---|
| Modify | `src/fabulexa_forge/writers/duckdb.py`, `src/fabulexa_forge/incremental/cursor.py` |
| Modify | `tests/reader/test_connect_configured.py` (the writers' connections carry the settings) |

**Handoff after phase 8.**

### Phase 9: Cleanup — 6 h (15 % of the estimate)
The small findings of the touched code and the phase reviews; the clean-identity compare and the
answer digests once more over the final tree; `docs/architecture` (`playback.md` § Realization and
§ Real-scale bounds, `derivations.md` § The truncated-tape surface, `reader.md`, `source.md`
§ Forward constraints, `corrupters.md` § Forward constraints) after the sprint, not in a phase.
Files: those the small findings name. No demo (control 2026-12-22): the clean-identity compare
and the digest check are run as the phase's gain check.

**Total: 27 h** (phases 3-8: 21 h; cleanup 6 h). Handoffs after phases 5 and 8.

## 4. How byte-identical output is proven

No row may move: this round has no named cause for any output change, so every golden and
capture is held to "no move" (control's allowed-moves file for the sprint lists none). The proof,
in the order a phase meets it:

1. **forge's own goldens**, `tests/**/golden/**` (factory.toml `repos.goldens`; the corrupter
   goldens, the clean-identity goldens of `tests/integration/test_clean_identity.py`, the playback
   and streaming goldens): `make check` at every phase, and `git diff --stat <phase base> --
   'tests/**/golden/**'` empty at every phase end. A golden that moves stops the phase.
2. **The new and migrated tests** of each phase compare the staged path with the inline path
   on the fixture worlds, row for row and in order (phase 1: every truncated relation, staged vs
   recipe, at several T on the spanning fixture and a marked bundle; phase 2: the event log arm by
   arm vs one statement; phase 3: guarded tables written from the staged result vs the part).
   The existing consistency algebra (`tests/playback`, `tests/incremental` horizon acceptance:
   `window` deltas reconcile to `state`, `state(slice_at)` equals the export) runs unchanged.
3. **The clean-identity kit** (`~/.claude/handoffs/s5-design/clean-identity`, read by the nightly):
   `run_all.sh capture` on this sprint's base before phase 3 into the sprint's own baseline directory,
   then `run_all.sh compare` after each phase whose rows it covers (every published world and config,
   Cascade's four now that main carries them): every line `match`, exit 0.
4. **The real-emit captures** (every mode, the drips and the corrupted bundles of nhs, security-logs,
   retail and Cascade), taken again on this sprint's base before phase 3 (the plan's, on 787458a0, and
   forge-perf's, on b0b1992a, are no proof for a later base): `diff -r` of each phase's outputs, drips included (the nhs and security-logs
   drips are the horizon store's one-shot evidence). Cascade's drip has no baseline (it is refused
   today); its proof is the fixture algebra plus `state(T)` = export at the tape's end.
5. **Answer digests of playback asks** (`asks.py --hash`: per table its name, delivery class, Arrow
   schema and every row in order, SHA-256): Cascade source windows at ¼, ½, 0.97 and states at 0,
   ¼, end; dimensional windows at ¼, ½, 0.97 and states at 0, ¼, end; nhs and security-logs source
   and dimensional windows at ¼ and ¾, dimensional states at ½ and end. Every ask that answers on
   main must give the same digest; an ask refused on main has no digest to hold (its answer is held
   by 2 and by the bridging theorem at the end).
6. **Corrupt and validate** (if their phases are kept): the corrupted bundle's `defects.json` and
   `base.json` byte-identical and every table equal both ways (EXCEPT ALL); `validate`'s stdout,
   stderr and exit identical on the four clean emits and on the three corrupted bundles of item 4.

What the prototypes passed: 1 and 2 with the named test migrations (phases 1 to 3); 4 for the nhs drip (37 files), nhs and security-logs one-shot dimensional, security-logs and retail base clean and marked (phase 5), the corrupted bundles of security-logs and Cascade (phase 6), `validate` on three corrupted bundles (phase 4); 5 for 306 Cascade source answers (none different, 6 newly answered). Not yet run, so the build runs them first: the dimensional answer digests, `validate` on the clean emits, phase 6's final code on security-logs.

## 6. What tonight's nightly measures, and what to add

The nightly (`factory.toml` `[nightly]`, 02:00, forge's checks) measures today:
- `clean-identity`: every published (world, config) exported once, compared with the accepted
  records, wall and peak per export (22 configs; **Cascade's four join from main 0d7aa9dc**, since
  `run_all.sh` runs every world with a `docs/examples/<world>/`).
- `drip-timings`: nhs and security-logs drips (the peaks kit), one run, wall and peak.
- `real-emit-nhs`, `real-emit-security-logs`: corrupt (every operation and the packed config) and
  every export of the corrupted bundles, wall and peak per step.
- `coverage`, `kit-selftests`.

Not measured anywhere, so a loss of this round's gains would not show:
1. **The playback asks** (added after forge-perf: its report gives the line). A nightly check `asks` that runs a fixed round on Cascade through
   forge's own API: the board's app tables (window 4 h at ½, state at 0), its warehouse tables
   (window 24 h at ½, state at ½), every dimensional table's state at ½, with wall, peak and the
   number of refused asks. The driver belongs in forge (`tools/qa/asks_cost.py`, phase 0), the
   check line in factory.toml (control's). Flag: any refused ask; wall or peak drift as configured.
2. **Cascade's drip** in `drip-timings`: added after forge-perf (phase 1) landed; its line is in forge-perf's report.
3. **validate** and **corrupt** wall and peak as rows of their own for Cascade (the largest emit):
   `validate` is timed nowhere; corrupt on Cascade (6.98 GiB today, over the 4 GiB bound) is not run.
   Both are built in this round (phases 4 and 6), so both need a row to hold their gain.
4. The source export of Cascade is in clean-identity from tonight (2.65 GiB today): no new check.

Tonight's nightly runs on main 0d7aa9dc, i.e. this plan's baseline: its figures become the
"before" the build's gain checks can be read against.

## Decisions (recorded; none needs control)

1. **The horizon store stages relations on the emit's connection, lazily, per relation.**
   Options: (a) `AS MATERIALIZED` CTEs per statement (today's partial form): still derived once per
   statement, and DuckDB derives every materialized CTE a wrap declares even unread (the source log
   wraps all 100: the `versions` refusals); (b) materialize a whole horizon eagerly: pays every
   relation of the tape (100 on Cascade) for an ask that reads 6; (c) hold horizons as Arrow in
   Python: outside DuckDB's memory limit and spill, the very thing `corrupt`'s finding warns of; (d)
   advance a horizon incrementally (§ 3 option 1): design-sized, not needed for G2. (e) was chosen:
   lazy, per relation, temp tables, two horizons held, named by their recipe so compiles share them.
   What would change it: a consumer that asks many distinct instants out of order (then (d)).
2. **Temp tables, not an attached database.** A read-only DuckDB instance refuses `ATTACH ':memory:'`
   and a file attach; temp tables are per connection, so a batched cursor cannot read them: the
   reader refuses that combination (no shipped path does it) rather than open the emit read-write.
3. **One staging surface for three causes** (horizons, the event log, the guarded results): one
   lifecycle, one memory accounting, one refusal; the alternative, three private materializations,
   lost on duplicated lifetime rules. Each phase still has one cause and keeps only if it gains.
4. **No sprint worktree now** (create-sprint steps 10–11 skipped): the build is cut from main
   after control accepts this plan, by control's launch; a worktree from today's plan branch would
   only duplicate that.
5. **Medians of three where an effect is small against noise; single runs where it is several times
   larger** (control 2026-12-22: figures good enough to decide). The build's gain checks follow the same rule.
6. **Phase 0 first**: the build needs § 3's rounds as a repo command for its own gain checks;
   the nightly takes the same command.
7. **Ranked by worth, not by a line** (owner, 2026-12-22): built where the gain or the design pays for
   the effort (C1's cache, the DuckDB writers and corrupt's memory carry themselves on design); left where
   the change adds a branch for a small gain (tie ranking, marked-only closing versions).
8. **The CSV writer**, which no finding names, is planned because the measurement found it (two-thirds of security-logs dimensional's wall, and with
   the marked agent's streaming, its peak) — policy § Deciding: adding scope is allowed with notice; this is the notice.

## Risks

- **Row order from a staged table.** A guarded result and the event log's arms are read back from a
  temp table; DuckDB returns a table's rows in insertion order while `preserve_insertion_order` is on
  (its default; forge never turns it off). Every prototype output was byte-identical; the phases'
  tests pin order on fixtures with ties.
- **Memory held between asks.** The store keeps two horizons; on Cascade the rounds peaked at 1.3 GiB
  with it, against 3.3 to 3.7 GiB without. A consumer asking two far-apart instants alternately
  re-stages each time (correct, slower): the finding of § 3 covers it.
- **Phase 6's gain is from one run** (−21 % peak on security-logs); the median may be smaller. It is kept on its design either way.
- **The tests that pin the old wrap** are rewritten on purpose (phase 1); a reviewer must read them
  as such, not as weakened tests. The fixture-level comparisons of § 4 item 2 replace what they pinned.
- **Shared gate.** The build's gain checks share `gate --exclusive` with composite's round; each
  phase's check is about 5–10 minutes of exclusive time, batched.

## Visible to authors and consumers

- **No output changes**: every export, stream, drip, corrupted bundle and `validate` message is
  byte-identical (§ 4). No config key, CLI flag or table changes.
- **Refusals that go away**: playback asks refused today with DuckDB's out-of-memory error at the
  default 3 GB (Cascade: `versions`, most dimensions' `state`, `fact_shift`, `fact_roster_assignment`)
  answer; Cascade's dimensional drip (`export ... --from/--to`), refused today, runs.
- **One new internal refusal**: a statement over a staged relation through `Emit.query_batches`
  (no shipped caller; a library user of the reader could meet it only by composing a truncated tape
  themselves).
- Timing and memory figures in `docs/architecture/playback.md` § Real-scale bounds change (after
  the sprint).

## What Doesn't Change

- The base-format contract and `contract/`; the reader's version gate and conformance verdicts.
- The streaming engine and tier-1 playback (`exporters/streaming/`, `playback/events.py`): they read
  physical tables through batched cursors.
- Every compile's SQL text apart from the wrap; the derivations' recipes (`build_truncated_*_sql`)
  are staged as they are.
- The one-shot dimensional and source compiles (no tape); the base exporter outside phase 5.
- DuckDB settings on the emit connection (threads, memory limit, spill directory).

## Module Changes Summary

| File | Change |
|---|---|
| `src/fabulexa_forge/exporters/date_dimension.py`, `incremental/driver.py`, `reader/staging.py`, `reader/emit.py` | guarded parts staged once (3) |
| `src/fabulexa_forge/reader/conformance.py` | one catalog snapshot; C6/C17 compare in SQL (C22 already compared in SQL on a0ee43a1) (4) |
| `src/fabulexa_forge/exporters/base/engine.py`, `renders.py`, `playback/snapshot.py`, `exporters/streaming/engine.py` | total copy order only where copied (5) |
| `src/fabulexa_forge/corrupters/engine.py`, `base_writer.py`, `state.py` | drop kept tables; write without the Arrow copy; allocator thresholds (6) |
| `src/fabulexa_forge/writers/csv.py`, `reader/carriage.py`, `reader/emit.py` | streamed batches, direct write, Arrow rendering (7) |
| `src/fabulexa_forge/writers/duckdb.py`, `incremental/cursor.py`, `reader/__init__.py`, `corrupters/state.py`, `corrupters/base_writer.py`, docs | `connect_configured` (8) |
| `src/fabulexa_forge/reader/conformance.py`, `reader/staging.py`, `derivations/truncated_tape.py`, `exporters/date_dimension.py` | C12's engine-kind role clause; one `create_temp_table_from` for both staged builds (9) |
| tests | as each phase's table |
