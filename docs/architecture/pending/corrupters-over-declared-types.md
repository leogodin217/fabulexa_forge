---
status: draft
---

# Corrupters over declared record types

The corrupter family, finished for the vendored contract's declared record types and fast
enough to run at realistic defect amounts on the largest published emit. Five things
change:

- **Scale.** `corrupt` resolves every defect's impact with a fixed number of set-based
  queries per operation, never one scan of `history` per defect, and every DuckDB
  instance it opens runs under the reader's thread cap, memory limit and spill
  directory. A 1 % `drop_events` on security-logs, estimated at 7 hours today, is held
  to 120 seconds (a probe prototype ran it in 8 s).
- **The defect model.** An operation reports what it did to the working set (its
  *acts*). One resolver turns acts into impact, check by check: each semantic check has
  one oracle that mirrors `validate`, and one rule for which acts take part in a failing
  subject. Structural breaks are declared like semantic ones (owner ruling,
  2026-12-05). The impact vocabulary gains C3 and C17 to C20, and replaces the
  `beyond-c1-c12` sentinel with two: `contract-only` (the contract forbids it, no
  conformance check reads it) and `none` (a wrong but legal value). `corrupt` checks its
  own manifest against `validate` before it writes `defects.json`.
- **Format 15's shapes.** Engine kinds and engine-written columns are corruption
  targets (owner ruling, 2026-12-05). Any-kind references are references. Identity
  columns, `join_index` and `origin` included, stay outside corruption. `defects.json`
  goes to version 2: locators name tables from the sidecar, and a membership row is
  located by its `join_index`. `corrupt` marks the `base.json` it writes as corrupted
  (owner direction, 2026-12-05). On a marked bundle, an export config naming a column the
  bundle lacks exports best-effort with a notice instead of raising; a clean bundle stays
  strict.
- **The fold.** The row-state-events fold carries each records row once, whatever the
  projection, so a duplicated record yields the same event count in every stream,
  source's event log and playback.
- **The recipes.** The 27 corrupt recipes are rewritten over the bed world, each for
  what it teaches. The bed world gains a tracked numeric property and a re-joining
  holder. The corrupt-config skill is rewritten to match.

The `corrupters` port-ledger area empties, as do the in-scope `cli`, `recipes` and
`integration` entries (66 ledgered tests: `corrupters` 45, `cli` 2, `recipes` 18,
`integration` 1). The `datasets` entry and the four demo presets stay with
section 5. A real-emit check on security-logs and nhs at composite `5f64ab82`, with
peak memory and wall time, runs before the doc fold (this doc folded into the
architecture docs).

---

## Problem

Doc 6's step-0 triage (`base-format-15-22`, report `docs/sprints/doc6-triage.md`) moved
the corrupter fixtures onto the declaration builder and left 67 tests failing
for ten causes, 66 of them in this doc's scope (the `datasets` entry is section 5's). This design confirmed each cause against the code and found three more.

**1. `corrupt` does not finish at realistic amounts.** Impact resolution scans the whole
working `history` table in Python once per defect: `resolve_c6_anchor`,
`series_round_trip_fails`, `series_missing_genesis_row` and `history_series_exists` each
walk every row with `.as_py()`. On security-logs (903,617 `history` rows) a 1 %
`drop_events` (about 9,000 events) ran 842 s before it was stopped; a profile put the
whole run at about 7 hours. A 50-event run took 113 s and peaked at 2.27 GB.

The triage attributed the peak to the Arrow working set. Measured for this design
(security-logs, `gate --exclusive`, THP `madvise`), the Arrow working set of all ten
tables is **391 MB**. The rest of the peak is transient, and three of its sources are
visible in the code:

- the corrupter opens fresh in-memory DuckDB instances for selection, mutation and
  writing, and none of them carries the reader's thread cap, 3 GiB memory limit or
  spill directory;
- each operation materialises Python per-unit lists over its whole population (one
  tuple per pooled unit, one physical index per row);
- the source conformance pass runs first, on the emit connection.

Measured by the probe pass (security-logs, `gate --exclusive`, THP `madvise`), with the
set-based prototype in place of today's scans, the running peak (`ru_maxrss`) after
each phase of one 1 % `drop_events` run is: source conformance 551 MB, materialisation
749 MB (Arrow working set 373 MB), the operation 1,630 MB (its canonical-order selection
sort), the base-emit writer 2,164 MB (its uncapped instance and canonical sort). The
per-defect scans cost time, not memory: the prototype's peak (2.13 GB) is within 7 % of
today's (2.27 GB). The reader's settings bound each DuckDB instance at 3 GiB; they do
not by themselves lower a peak that is already below it.

**2. The defect model predates format 15.** On the real emit, the manifest declared C6,
C9, C10 and `beyond-c1-c12`, and `validate` failed C6, C10, C17 and C19:

```
manifest impact_union:   C6  C9  C10  beyond-c1-c12
validate failing:        C6      C10                  C17  C19
```

- No operation declares C17 to C20. Duplicating a referenced record fails C17;
  duplicating a `generated` record fails C19; duplicating a membership row fails C20.
  All three are declared `beyond-c1-c12`.
- `delete_rows` declares C9 for a pinned id left with no row. Format 15's C9 holds an
  emit to *at most* one row per pinned id, so the label is false.
- The agreement harness intersects `validate`'s failures with C1 to C13 and C16, so it
  passes while C17 to C20 go undeclared.
- The `defects.json` locator grammar matches `records__<seg>` and
  `membership__<seg>__<seg>` with single-underscore segments. Every format-15
  membership table (`membership__bed__capacity__holders`) and every engine-kind table
  (`records__engine__decision`) is refused as malformed, so no corruption of a
  membership table or an engine kind can write its manifest. Two ledgered tests stop
  at this rule today, and 45 more would once their fixtures are renamed.
- `distort_intervals` counts `join_index` as an element field, so every row is its own
  member timeline and `overlap` finds no pair.
- **New: any-kind references are treated as payload.** Every eligibility predicate
  recognises a reference by `ColumnSpec.references`, which an any-kind reference
  (`references_kind_column`) leaves unset. So `null_cells` nulls
  `records__engine__decision.prop__subject` and leaves `ref_kind__subject` and
  `ref_index__subject` set, which fails C7 and C18 (the decision no longer names its
  subject); and `mutate_cells` can typo it, which fails C17 and C18 and splits the edge.
  Neither can write its manifest today: the locator rule refuses the table (probe
  pass, on the conformance spanning fixture). The pair-atomicity
  invariant (no operation writes one side of a reference edge) is already broken for
  these columns.
- **New: `insert_rows` clones `origin` and `origin_number` verbatim.** A phantom cloned
  from a `generated`, `arrives` or `made_by` donor shares its donor's
  `(origin, origin_number)`, which fails C19. It is declared `C13` or `beyond-c1-c12`.
  (The triage's statement that phantoms take origin `listed` held only on its
  listed-origin fixtures.)

**3. The conformance-detection gap.** `validate` passes an emit with tied `history`
rows, an exact duplicate records row, or (in the old fixtures) a zero-width membership
interval, and the contract forbids each. Today all of them are declared `beyond-c1-c12`,
the same label as a typo in a free-text name. A reader of `defects.json` cannot tell a
contract violation `validate` misses from a legal value that is merely wrong.

**4. The fold squares a duplicated row.** `build_row_state_events_sql` takes its `c` and
`d` events from `records__<kind>`, then, when the projection needs a current-value
property or `presentation_id`, `LEFT JOIN`s `records__<kind>` again on `record_id`. A
record with `n` rows gives `n²` `c` events under one projection and `n` under another.
On security-logs with 12 hosts duplicated, a `name` stream carried 66,145 events (8.0 %)
beyond one per row.

**5. The recipes and their fixtures name shapes format 15 does not have.** Six recipes
name the author collection `membership__actor__appointments` and three name
`membership__actor__oncall`, which an author can no
longer declare; `hard-deleted-parents` teaches a C9 break format 15 does not make;
`clock-skew-and-collisions` collides onto a `history` row past `slice_at`, which the
contract does not allow; three numeric recipes need an author numeric property the bed
world lacks. The fixture `membership_intervals` carries five zero-width intervals, and
`history_series` carries a row past `slice_at`.

## Solution

```
run.duckdb + base.json ── open_emit ── validate (refuse non-conformant)
        │
        ▼
  working set: one Arrow table per sidecar table (391 MB on security-logs)
  working connection: one DuckDB instance, reader settings (4 threads, 3 GiB, spill)
        │
        │  for each operation, in order:
        │    select (canonical order, draw)  ──► apply ──► acts per defect
        │    resolve impact: for each check oracle, ONE query over the touched scope
        │        failing subjects ∩ read sets of the acts  ──► impact codes
        │        no code fired: contract-rule oracle ──► contract-only | none
        ▼
  write_base_emit (output DB under reader settings; row_census recomputed;
                   forge_corruption entry appended)
        │
  self-check: validate(output) failing ⊆ declared codes (structural ones included)
        │
        ▼
  defects.json  (defect_manifest_version 2)
```

Operations keep their grammar and their selection, drawing and rewrite semantics. What
changes is who decides impact. Today each operation carries its own rule table naming
which codes its defects trip; those tables missed C17 to C20 when format 15 added them,
and would multiply again with engine-written targets. Here an operation reports its
acts, and the resolver evaluates each semantic check once over the post-operation state.
A defect declares a check when the check fails at a subject whose read set the defect's
acts touched. The C6 oracle keeps today's anchor-participant refinement. The resolver is
set-based from the first sprint; that sprint changes no output. A later sprint changes
the vocabulary.

## Affected Subsystems

- **Corrupter engine and working set.** Holds the working set as Arrow, as today, and
  runs every DuckDB statement of a run on one working connection opened through the
  reader under the reader's three settings. Pooled units are addressed by position, not
  materialised as per-unit Python objects. After writing, the engine validates its own
  output against the manifest before it writes `defects.json`.
- **Corrupter operations.** Each operation's apply path is unchanged in what it selects,
  draws and rewrites, except where this doc names a change: `insert_rows` clones origin
  columns verbatim and declares C19; `distort_intervals` reads `join_index` as identity;
  the reference operations handle any-kind references as one three-column edge;
  `schema_drift` may rename or drop an engine-written column, declaring C12 (or C3).
  Operations stop choosing impact codes; each returns its
  defects as drafts carrying acts.
- **Impact resolution.** New: one resolver with one oracle per breakable check (C3, C6,
  C7, C9, C10, C11, C12, C13, C16, C17, C18, C19, C20) and one contract-rule oracle. The family-C
  C6 mirror, the C13 genesis mirror and the C16 domain mirror carry over as batched
  oracles.
- **Config business rules (`validate_corrupt_config`).** `ReferenceColumns` admits
  any-kind references; `MutableColumns`, `JitterColumnsNumeric`, `ConflictMutableColumns`
  and `PhantomResampleColumns` exclude them; `DriftColumnsNonStructural` drops the
  `prop__<kind>_type` exclusion. No config field changes.
- **Defect manifest.** Version 2: the impact vocabulary, sidecar-read locator tables,
  the membership `RowRef` keyed on `join_index`, and a build rule that checks each
  locator table against the source sidecar.
- **Base-emit writer.** Recomputes `row_census` from the rows it writes when the source
  carries one, appends this run to the sidecar's `forge_corruption` member (Decision 25),
  and opens its output database under the reader's settings.
- **Reader.** Gains one function that opens a DuckDB database under the three settings
  the emit connection already uses, and one sidecar accessor that reads the
  `forge_corruption` marker. C18 reads run values through a cast, so `validate` reports
  on a retyped run column instead of raising (Decision 26); no verdict on a conformant
  emit changes, and no check is added.
- **Dimensional, source, streaming and base exporters.** On a marked bundle, a config
  naming a column its table lacks resolves it as absent, with a
  `column-absent-from-corrupted-bundle` notice, instead of raising (Decision 25); for
  base that is its `rename` and `descriptions` maps. On an unmarked bundle nothing
  changes. Incremental inherits its mode's rule. Source's event log diffs each copy of a
  duplicated record against that copy's own previous event (Decision 27).
- **Derivations: the row-state-events fold.** Carries each records row once, telling a
  repeated `record_id`'s rows apart by an ordinal computed only where the id repeats,
  and hands that ordinal to a caller that asks (`with_row_ordinal`). On every
  conformant emit its output is byte-identical to today's; on an emit with a repeated
  `record_id` the event count no longer depends on the projection. Stream, source's
  event log and playback read it.
- **Recipe fixtures and recipes.** The bed world gains `team.prop__headcount` and a
  second hold of `s001` on `t002`. The 27 corrupt recipes and their expectations are
  rewritten. Named recipes in other modes change their expectations where this doc says.
- **Author guide.** The corrupt-config skill is rewritten for the bed world, the new
  vocabulary and engine targets.
- **CLI.** `fabulexa-forge corrupt` keeps its arguments. It exits 1 with a
  `CorruptError` when the self-check finds an undeclared break.

## What Doesn't Change

- The `CorruptConfig` grammar: the twelve operations, `Target`'s five selector forms,
  `Amount`, `Distribution`, `placement`, `MutationSpec`, `ShiftSpec`. No field is added,
  renamed or removed. A config valid today stays valid, except where it names a column
  this doc makes ineligible (§ Abilities this doc removes).
- Selection: canonical content order, the pooled population, the uniform and weighted
  draws, the RNG stream order, the no-mutation rule, `units_selected` and
  `units_affected`.
- Every operation's rewrite: what a null, a mutation, a copy, a removal, a phantom, a
  drift, a dangle, a mispoint, a freeze, a drop, a shift and a distortion write. The
  three named exceptions (`__dangling__<n>`, a `sentinel` literal, a phantom id) stay
  the only invented values.
- `run.duckdb`'s row content and canonical row order, and `base.json` apart from
  `row_census` and the `forge_corruption` member, for every config this doc does not
  name.
- The manifest's provenance fields, `defect_id` derivation, canonical defect order,
  occurrence ordinal, `rule` label and `counts`.
- The source gate: `corrupt` refuses a source failing any of C1 to C13 and C15 to C20.
- The contract, and forge's `validate` apart from C18's run cast (Decision 26): no check
  is added or removed, and no verdict on a conformant emit changes.
- Single-branch scope.
- The exporters' own behaviour on a corrupted emit, apart from the fold (§ The
  row-state-events fold), source's event log over a duplicated record (Decision 27) and
  a config naming a column a marked bundle lacks (Decision 25). Every export of an
  unmarked, conformant bundle is unchanged.

## Semantics

### Scope and process

**Decision 1: the triage's causes, confirmed and corrected.** The brief is the approval
for /arch-design's checkpoints; the direction above is the one the brief set. Every
cause and design item of the triage was checked against the code:

| Triage cause | Verdict | Settled by |
|---|---|---|
| 1. Configs name `membership__actor__appointments` / `__oncall` | confirmed | the fixtures and recipes move (Decisions 20, 22) |
| 2. Configs name the old spanning kinds | confirmed | each test's fixture is chosen in its operation's phase (Decision 20) |
| 3. Renamed spanning variants | confirmed, mechanical | Decision 20 |
| 4. The locator rejects `__` | confirmed; wider than membership names: every engine-kind table too | Decision 13 |
| 5. Impacts never name C17 to C20 | confirmed and wider: C18 as well, once engine-written columns are targets | Decisions 4, 7 |
| 6. `distort_intervals` reads `join_index` as an element | confirmed | Decision 16 |
| 7. `delete_rows` declares C9 | confirmed | Decision 14 |
| 8. `mutate-out-of-domain` expects C12 | confirmed | Decision 22 |
| 9. `corrupt` is O(defects × `history`) | confirmed; the 2.27 GB peak is not the Arrow working set (391 MB) | Decisions 2, 3 |
| 10. The shipped dataset manifest lists format-13 packs | confirmed | section 5 |
| **11 (new).** Any-kind references are payload to every eligibility predicate | found here | Decision 11 |
| **12 (new).** `insert_rows` clones `origin_number`, so a phantom of a non-listed donor fails C19 | found here | Decision 15 |
| **13 (new).** The corrupter's DuckDB instances run without the reader's thread cap, memory limit and spill directory | found here | Decision 2 |
| **14 (probe pass).** `validate` raises instead of reporting on a run column retyped to VARCHAR | found by the probe | Decision 26 |
| **15 (probe pass).** The contract-rule list missed the engine-written columns' types and never-NULL values | found by the probe | R8 |
| **16 (probe pass).** Source's event log pairs a duplicated record's copies with each other | found by the probe | Decision 27 |

None of the corrections drops scope or removes an ability beyond § Abilities this doc
removes. The owner ruled on Decisions 10 and 11 on 2026-12-05. Decision 10 makes
structural breaks declarable defects and adds Decision 25. Decision 11 is kept as
written. In review round 1 the owner widened Decision 25 to every column a corrupted
bundle lacks (owner direction, 2026-12-05).

### Corrupt at scale

**Decision 2: the working set stays Arrow; every DuckDB instance runs under the
reader's settings.** The working set is one Arrow table per sidecar table, materialised
once through `Emit.query_arrow`, exactly as today. All DuckDB work of one run goes
through one **working connection**: one in-memory DuckDB instance per run, opened
through the reader under the three settings the emit connection uses (thread cap,
memory limit, spill directory), with its own spill subdirectory. The working tables are
registered on it under run-unique relation names. Selection, `where` and placement
evaluation, canonical ordering, the mutation casts, the drift casts, every impact
oracle and the contract-rule oracle run there. The base-emit writer opens its output
database through the same reader function.

| Holder | Size |
|---|---|
| Arrow, the working set | every table's current content: 391 MB on security-logs, measured |
| Arrow, operation-start snapshots | the operation-start version of each table an operation replaces, kept until its impact is resolved; at most the resolved tables of one operation |
| DuckDB, the working connection | sort and join state of the current statement, under the memory limit, spilled past it |
| Python, per operation | the drawn units and their drafts, O(selected units); one float per pooled unit for a weighted draw (today's RNG contract) |
| Python, never | a list, dict or tuple per pooled unit or per population row |

Pooled units are addressed by position: a unit index maps to its table, row and column
by arithmetic over per-table population sizes and resolved-column counts. The physical
index of a population row is read from the canonically ordered result as an Arrow array,
never converted to a Python list of the whole population.

Options considered:

- **A DuckDB-held working set** (copy the source into a scratch database and rewrite
  every operation as SQL over it). It would bound memory by the DuckDB limit at any emit
  size. It lost because the measured Arrow working set of the largest published emit is
  391 MB, a tenth of the bound. Rewriting twelve operations' apply paths would put every
  rewrite at risk for no measured gain.
- **Leave the scratch connections as they are and fix only the scans.** It lost: an
  uncapped DuckDB instance takes the machine's core count and up to 80 % of memory, so a
  corrupt run's peak would be a property of the host, not of the run. That is the
  defect the reader's settings exist to prevent.

What would change the call: a published emit whose Arrow working set passes 1.5 GiB (four
times security-logs'), or a real-emit check whose peak the Arrow working set dominates.

**Decision 3: impact resolution is set-based, and the first sprint changes no output.**
Each oracle answers for every touched subject of one operation in one query over the
working connection. The anchor of every touched series, before and after; the
round-trip verdict of every touched series; the genesis row of every touched series;
the converse C11 count of every touched `(kind, property)`. Each is one statement
joining the working `history` (and the touched records tables) to a relation of touched
keys. The number of statements an operation issues depends on its kind and on how many
tables it resolves, never on its defect count.

The first sprint makes this change with **output identical to today's**. Before it
changes any code, it lands a golden test: on the synthetic fixtures (`history_series`,
the bed world, the spanning fixture), one config per operation, every mode and
composition the corrupter tests already exercise, plus three composed configs (the
canonical-order, healing and cross-operation composition cases the corrupter tests
exercise), it
captures `run.duckdb`'s content in canonical order, `base.json` and `defects.json`. A
config whose target today's locator refuses (a membership table or an engine kind) is
captured at the apply level instead: the tables the operation replaced and its outcome,
before the manifest; sprint 2 turns those into run-level goldens. A config whose test is
ledgered as failing for another reason gains its expectation when its operation's phase
moves it (Decision 20). After
the change, all three are byte-identical. The vocabulary change (Decision 7) lands in a
later sprint, which updates the goldens only where it names the difference.

**The time bound.** On security-logs, each corrupt run of the real-emit check (§ The cut
and the real-emit check) finishes within **120 seconds** of wall time at the default
thread cap. The reasons for 120 s:

- the fixed costs of a run on this emit are a few seconds each: the source conformance
  pass 1.4 s, materialisation 0.5 s, the writer 3.7 s (probe pass, phase timings), and
  the self-check another `validate` (1.6 s on a corrupted security-logs emit, measured
  by the triage);
- each operation's own cost is a canonical sort of its population plus a fixed number of
  oracle statements;
- so a run of about twenty operations at 1 % amounts should take tens of seconds, and
  120 s leaves room for the slowest;
- 120 s is about what today's 50-event run took (113 s). Realistic amounts, 180 times
  more defects, must cost no more than today's toy amount.

An author iterating with the corrupt-config skill reruns `corrupt` until `defects.json`
says what they meant; two minutes on the largest published emit keeps that loop usable.

The synthetic guard is a **ratio test**: on a synthetic emit with a 50,000-row `history`,
`drop_events` at `count: 1000` takes less than four times the wall time of `count: 10`.
Today's per-defect scans give a ratio near 100, so the test fails before the change and
passes after.

**Probe pass result.** A scratch prototype resolved `drop_events` and `delete_rows`
impact set-based on one connection under the reader's settings, with today's selection,
draws, rewrites and rule tables. On the synthetic fixtures (`history_series`, the bed
world, both spanning fixtures) its `defects.json`, `base.json` and `run.duckdb` content
equalled today's on all 123 (fixture, config) pairs, composed and tied (`collide` then
`drop_events`) configs included; a mutant that dropped the C13 fold and one that
reversed the anchor's `value DESC` tie-break were each caught. On a 50,000-row synthetic
`history`, `count: 1000` took 1.09 times the wall of `count: 10` (6 statements each);
today's code took 6.5 times as long for `count: 100` as for `count: 10`. On security-logs
(`gate --exclusive`, THP `madvise`), the 1 % `drop_events` (9,036 defects) ran in
**8.0 s** and peaked at 2.13 GB; the triage's count-50 config ran in 6.95 s (today:
110.5 s) and peaked at 2.17 GB (today: 2.30 GB), with output byte-identical to today's
and to the triage's run. The bound is reachable with a wide margin.

### The impact model

**Decision 4: impact is resolved check by check from acts, not chosen per operation.**
An operation's apply returns, for each defect it injects, a **draft**: the defect's
class, rule and locator, as today, plus its **acts**: what it did to the working set.

| Act | Recorded by | Footprint it carries |
|---|---|---|
| cell written | `null_cells`, `mutate_cells`, `dangle_reference`, `mispoint_reference` (the edge's co-written cells included), `shift_sim_time` (`sim_time`), `distort_intervals` (the timing cells) | table, the row's identity, column, value before and after |
| row added | `duplicate_rows` (each copy, with the columns its jitter or mutation transformed), `insert_rows` (each phantom) | table, the new row's identity and content, the transformed columns |
| row removed | `delete_rows`, `drop_events`, `freeze_series` | table, the removed row's identity and content |
| column changed | `schema_drift` (rename, retype, drop) | table, column before and after |

A **subject** is the unit at which one check passes or fails: a `history` series for C6,
a membership row for C10, a referencing cell for C17. Each check names, for each subject,
its **read set**: the rows and cells its predicate reads. A draft **participates** in a
subject when one of its acts touches the subject's read set, in the operation-start state
or in the post-operation state. The rule:

> A defect declares check C exactly when some subject of C fails on the post-operation
> working state and the defect participates in it.

Two refinements keep today's sound labels:

- **C6 keeps the anchor-participant rule.** A `history` act participates in its series
  only when its row was the series' anchor at operation start or is the anchor after.
  Without this, every row of a frozen tail would declare C6. With it, today's proof
  holds: if a series flips to failing, some touched row is an anchor participant.
- **A copy inherits, it does not re-declare.** A row added by copying is in the read set
  of every cross-row subject (C6's series, C9's pin, C17's target identity, C19's origin
  group, C20's join order, the contract rules on uniqueness and density). For its own
  row-local subjects (C7, C10, C16 and C18's row clauses), only the cells the operation
  transformed in that copy count. A byte-identical copy of a row that an earlier
  operation already broke declares nothing new there. That earlier defect already names
  the code, as today.

| Check | Subject | Read set (what a participating act touches) |
|---|---|---|
| C3 | a column entry carrying `ids_of_kind_in` | its own table entry and the owning kind's records-table entry (a column act on either) |
| C12 | a type's records-table entry | that entry's column list (a column act on it) |
| C6 | a series `(kind, record_id, property)` with a non-empty C6 view | the series' anchor rows (see above); every `records__<kind>` row with that `record_id`, cell `prop__<property>` (and `ref_kind__<property>` for an any-kind reference); the column itself |
| C7 | one row's NULL group (`deactivated_at`/`active`; a reference's two or three columns; a member pair) | that row's group cells |
| C9 | a pinned id | every `records__<type>` row with that id |
| C10 | one membership row | its timing cells; its member pairs; every records row its member pairs name |
| C11 | a `(kind, property)` pair | every `history` row of the pair; the `prop__<property>` column of `records__<kind>` |
| C13 | a record's genesis row for a tracked round-trippable property | the record's `records__<kind>` row; the `history` row at its `created_sim_time`; the column |
| C16 | one records cell of an enum-domained column | that cell |
| C17 | one referencing cell (a records reference, an `ids_of_kind_in` element, a member kind cell) | that cell and its co-written siblings; for an `ids_of_kind_in` element, the governing row's cell in the column `ids_of_kind_in` names (`prop__serves`) and that column's entry; every row of the target identity `(kind, id)`. A records reference or member pair must resolve to exactly one row; an `ids_of_kind_in` id to at least one row of the served kind, so copying a named row breaks only the former |
| C18 | one row C18 reads (a lifecycle row, a `state__<L>` history row, a roles row, an `engine__decision` or `engine__waiter` row) | that row's cells C18 reads; every row its predicate resolves to (a roles row's owning record, a decision's or waiter's subject record) |
| C19 | a type row's origin clauses; an origin group `(origin, origin_number, link)` | the row's `origin`, `origin_number` and link cells; every row of the group |
| C20 | one owner's rows in one membership table | every row of that owner in that table |

**The oracles mirror `validate`.** Each oracle evaluates its check's predicate, gates,
skips and duplicate handling exactly as forge's `validate` does, restricted to the
operation's touched subjects. Where forge's `validate` and the contract disagree, that is
a reader defect, fixed in the reader, never mirrored. C6 and C13 are exhaustive in forge's
`validate`, and so are their oracles.

**Soundness.** A subject's verdict depends only on its read set. If an operation flips a
subject from passing to failing, it touched the read set, so some draft participates and
declares the code. Composed over operations, `validate`'s failing set on the final
output is contained in the union of declared codes. The C6 refinement keeps this by
today's argument. The copy refinement keeps it because an untransformed copy can fail a
row-local subject only by repeating a failure its source already carried.

Options considered:

- **Extend each operation's rule table with C17 to C20 and the engine-written rows.** It
  lost. That shape is what missed C17, C19 and C20 when format 15 added them. Engine
  targets would add about thirty rows across twelve tables, and each would need to know
  every check that reads its columns. With one oracle and one read set per check, a new
  operation or a new eligible column needs nothing new.
- **Shared failing-subject builders in `reader/conformance.py`, used by both `validate`
  and the corrupter.** The label and the check would then share one predicate by
  construction. It lost because it reshapes a 3,800-line shared module for one consumer;
  the differential tests and the runtime self-check (Decision 5) give the same
  guarantee from outside. What would change the call: a second consumer needing failing
  subjects, such as a `validate --subjects` report for students.

What would change the call to per-operation rules: none foreseen. The model is a strict
generalisation of today's rules.

**Decision 5: `corrupt` checks its own manifest before writing it.** After the base-emit
writer has written `run.duckdb` and `base.json`, the engine opens the output through
`open_emit` and runs `validate`. It then requires:

| Condition | Result |
|---|---|
| Every failing check, structural or semantic, is a code some defect declares | `defects.json` is written; the run succeeds |
| A failing check no defect declares (a structural one included) | `CorruptError` naming each undeclared code and saying it is a forge defect; `defects.json` is not written |

A declared structural failure (C3 or C12, from a `schema_drift` column act) passes the
self-check: the owner ruled that a corrupter breaks structural checks on purpose
(Decision 10).

This turns the agreement invariant from a test property into a runtime guarantee at the
grain `validate` reports: workshop's answer key can never omit a check code `validate`
fails. The comparison is by code, not by subject: `validate` reports failing checks; its
messages name subjects in free text, but it returns no structured list of failing
subjects, so a failing subject whose code another defect declares is
not caught here. The per-subject guarantee rests on the soundness argument (Decision 4)
and on the differential tests (Decision 6). What would change that: a `validate` that
reports failing subjects (Decision 4's rejected shared builders), which would let the
self-check compare subjects. The cost is one `validate`
on the output: 1.6 s and 0.55 GB on security-logs, measured by the triage on a corrupted
security-logs emit. The output directory keeps `run.duckdb` and `base.json` on failure,
and the message says so, so the author can inspect the emit.

Options considered: assert agreement only in tests, as today. It lost: the tests cover the
synthetic fixtures, and the real run is where the triage found C17 and C19 undeclared.
What would change the call: a `validate` cost on some published emit that breaks the time
bound.

**Decision 6: the agreement harness sees every code.** The recipe and agreement tests
compare `validate`'s whole failing set with the manifest's declared codes:

| Comparison | Requirement |
|---|---|
| a structural check other than C3 and C12 failing | never, on any test config |
| failing set ⊆ declared codes (C3, C6, C7, C9 to C13, C16 to C20) | every test config |
| failing set = declared codes | every curated recipe, and every agreement case built without healing |
| each `contract-only` defect breaks a contract rule | confirmed by a test-side rule checker written independently of the corrupter's oracle, run on every recipe |
| each `none` defect breaks no rule | the same checker |

The C14 and C15 comments of today's harness, which explained the vocabulary by a sub-type
check format 15 does not have, go. A differential test per oracle builds small corrupted
emits on which `validate`'s verdict for that check is known (each of the spanning
fixture's named conformance variants that fails one semantic check, plus one passing
emit) and requires
that the oracle find a failing subject exactly when `validate` fails the check.

### The impact vocabulary

**Decision 7: the vocabulary is the checks an operation can break, plus two
sentinels.**

| `impact` entry | Meaning | `validate` sees it |
|---|---|---|
| `C3`, `C12` (structural); `C6`, `C7`, `C9`, `C10`, `C11`, `C13`, `C16`, `C17`, `C18`, `C19`, `C20` (semantic) | this defect makes that conformance check fail | yes |
| `contract-only` | no conformance check fails from this defect, but it breaks a rule the contract states that its conformance procedure does not check (the table below) | no |
| `none` | no conformance check fails, and no contract rule is broken: the stored values are legal and wrong | no |

- A defect's `impact` is either a non-empty set of check codes, or exactly one sentinel.
  A sentinel never joins a code.
- `C3` joins and `C12` gets its declaring operation: a `schema_drift` rename or drop of an
  engine-written column (C12), a rename of any column to a name whose property part
  contains `__` (C12: "every column whose property name contains `__`" must be
  engine-written; measured by the probe pass with `prop__seg__x`), or a rename or drop of
  a column an `ids_of_kind_in` names (C3) (Decision 10). No other structural check can be broken (Decision 10's invariant), so the
  vocabulary lists exactly the codes an operation can declare.
- `beyond-c1-c12` is retired. A defect that declared it now declares `contract-only` or
  `none`, decided by the contract-rule oracle.

**The contract rules** the contract-rule oracle evaluates when no check code fires. The
list is closed: each rule is contract text that no clause of C1 to C20 reads, and that
an operation can break.

| Rule | Contract text | Broken by |
|---|---|---|
| R1. A series' `sim_time` strictly increases | § `history`: "`sim_time` is strictly increasing within a series" | a `shift_sim_time` collide or offset onto an existing tick; `duplicate_rows` on `history` |
| R2. Consecutive rows of a series differ in value | § `history`: "Consecutive rows in a series always differ in `value`" | `drop_events` that brings two equal values together; a `mutate_cells` rewrite or a `shift_sim_time` swap that makes neighbours equal; `duplicate_rows` on `history` |
| R3. `history` is bounded by `slice_at` | § `history`, Row order: "bounded by `sim_time <= slice_at`" | a `shift_sim_time` offset past `slice_at` |
| R4. One records row per `(fork_path, record_id)` | § Required tables | `duplicate_rows` on a records table |
| R5. `record_index` is dense and follows creation order | § Dense record index | `duplicate_rows` (a repeat); `delete_rows` (a gap, unless it removed the highest index); `insert_rows` (a phantom whose index outranks a later-created record) |
| R6. A value declaration holds | § Column value declarations: `required`, `min`, `max` | `null_cells` on a `required` column; `mutate_cells`, jitter or resample past a declared `min` or `max` |
| R7. A membership row's owner has a records row | § Membership-category tables: `record_id` is the owning record's id | `delete_rows` of a records row that owns membership rows. C10 and C20 never read the owner row, so they stay silent. Two checks do fire beside the rule and are found by their oracles: C18 for the deleted owner's roles rows, and C17 when the deleted row is an `engine__queue` (every queue is named by its capacity owners' `prop__capacity__queue`, and by any waiter's non-NULL `elem__eligible` it governs) |
| R8. An engine-written column holds its contract type and, where the contract says so, a value | § Engine-written columns: each column's type, and "never NULL" on the emitted values | `null_cells` on a never-NULL engine-written column no check reads (`capacity__retiring`, `booking__horizon`, `booking__slot_interval`, `booking__discipline`, `booking__retiring`); `schema_drift` retype of an engine-written column away from its contract type (`capacity__units` or `run__<L>` to VARCHAR, `entered__<L>` to DOUBLE) |

The rules are evaluated per defect, on the post-operation state, with the same read-set
participation as the checks. Each rule's subject is the series (R1 to R3), the records
identity (R4), the table's index sequence (R5), the cell (R6), the membership row
(R7), or the cell or column entry (R8).

R8 was found by the probe pass: nulling `capacity__retiring` or `booking__horizon`, or
retyping `capacity__units` to VARCHAR, passes `validate`, and R1 to R7 would have
labelled each `none`. The contract fixes those types and values, so `none` (a legal
value) was wrong.

**Decision 8: the conformance-detection gap is declared, not checked.** Each of the five
shapes was ruled against its contract text:

| Shape | Contract text | Operation that injects it | Ruling |
|---|---|---|---|
| Tied `history` rows | § `history`: strictly increasing `sim_time` | `shift_sim_time` collide; `duplicate_rows` on `history` | declared `contract-only` (R1) when no check fires. C6 stays deterministic through its `value DESC` tie-break, and the exporters' as-of rule reads ties by least value |
| A NULL write after creation | § `history`: "producers reject NULL creation fills and NULL writes" | none writes a NULL into `history.value` (`null_cells` cannot target it; `mutate_cells` never yields NULL). A NULL records cell reads as "property absent", which a never-supplied property legitimately is | a NULL records cell is `none`, unless the column declares `required` (R6, `contract-only`) or a check fires (C6 on a tracked column, C7, C18, C19) |
| An exact duplicate row | § Required tables (one row per record); § Dense record index | `duplicate_rows` | records: C9, C17 or C19 when they fire, else `contract-only` (R4, R5). `history`: `contract-only` (R1). Membership: C20, always (a repeated `join_index`) |
| A zero-width membership interval | § Membership-category tables, Join order: "A member that joins and leaves within one instant has no row" | none. `gap` keeps `left' ≥ joined + 1`; `overlap` keeps `left' > B.joined ≥ joined`; `left_before_join` inverts strictly | no declaration is needed. "No operation writes a zero-width interval" becomes an invariant with a test. The fixture rows that carried one are removed (Decision 20) |
| A second `fixed` table | § Required tables: `history` is "exactly one", and no tables beyond the three categories | none: no operation adds a table | not a corrupter defect. The contract's C3 text does not require exactly one fixed table, and forge's C3 mirrors it. This is a gap in composite's procedure, recorded for composite, not a forge check |

Composite's procedure (C1 to C20) covers none of the five. Forge adds no check beyond it:
forge's `validate` implements the contract's procedure, and a forge-only check would make
"conformant" mean different things to forge and to composite's own checker. The
contract-rule oracle lives in the corrupter and labels defects; it is not a conformance
check. No new check follows. One reader fix does (Decision 26): `validate` must return a
verdict on every bundle `corrupt` can write.

Options considered:

- **Add forge checks (an `F1` for ties and so on).** It lost for the reason above, and
  because the source gate would then refuse emits composite calls conformant.
- **One sentinel, as today.** It lost: a student and a grader both need to tell "the
  contract forbids this, and only a careful reader of the contract would catch it" from
  "nothing forbids this, only domain knowledge catches it". That is the teaching
  difference between a tick collision and a misspelt name.

What would change the call: composite adding these rules to its procedure in a later
format (forge then mirrors the new checks, and `contract-only` shrinks), or an owner
request for a student-facing "contract lint" verb (a separate checker, section 7).

**Decision 26 (probe pass): `validate` returns a verdict on every bundle `corrupt` can
write; C18 reads run columns through a cast.** The probe found `validate` raising
`RunDatabaseError` instead of reporting: after a legal `schema_drift` retype of
`records__order.prop__run__fulfilment` to VARCHAR (dimensional spanning fixture), C18's
SQL compares the VARCHAR column with an integer. The same holds for a roles
`elem__run` and `engine__decision.prop__run` retyped to VARCHAR. A DOUBLE retype
reports C6 and nothing else. The self-check (Decision 5) and the C18 oracle would crash
on such a run, so the fix goes first:

- forge's C18 reads each run value (`prop__run__<L>`, a roles `elem__run`, an
  `engine__decision` or `engine__waiter` `prop__run`) through `TRY_CAST(... AS BIGINT)`.
  A non-NULL value that does not cast fails C18 at that row ("`prop__run__<L>` >= 0"
  cannot hold for it); a value that casts is checked as today. On a conformant emit the
  cast is the identity, so no verdict changes;
- a retype whose values all cast (VARCHAR `'0'`, `'1'`) then breaks no check and is
  declared `contract-only` (R8);
- sprint 2 lands it with a test per engine-written column retyped to VARCHAR and to
  DOUBLE on the conformance spanning fixture, each requiring `validate` to return. The
  sprint already ends on the full `make check`.

Options considered:

- **Refuse a retype of an engine-written column away from its contract type.** It lost:
  it narrows the owner's ruling on Decision 10, and `validate` would still crash on any
  other producer's broken bundle.
- **Fail C12 for an engine-written column whose type differs from the contract's.** It
  lost: the contract's C12 reads names and `engine_written` tags, not types, and forge
  adds no check beyond the procedure (Decision 8). R8 labels the break instead.

What would change the call: a contract version whose C12 checks engine-written types;
forge then mirrors it and R8 shrinks.

### Engine kinds and engine-written columns

The owner ruled on 2026-12-05 that engine kinds and engine-written columns are corruption
targets: several engine kinds carry data a consumer needs (the decision log, queues,
bookings), so their defects are first-class.

**Decision 9: selectors pool engine kinds and engine-written tables; nothing is excluded
by kind.** `category`, `record_kind` and `glob` resolve over every sidecar table, engine
kinds' tables and engine-written membership tables included, exactly as today's code
does. So `category: records` resolves `records__engine__queue` on the bed world, and
`record_kind: engine__queue` resolves `records__engine__queue` and
`membership__engine__queue__waiters`. A resolved table that lacks a column entry, a
`where` key or a placement column contributes no units, by the existing lenient rule, so
a class selector over author columns stays portable. No flag excludes engine tables:
excluding them would be the narrowing the ruling forbids, and an author who wants only
types names them with `tables` or a glob.

Options considered: a `category: records` that skips `engine_owned` tables unless asked.
It lost under the ruling, and because "every records table" is what the selector says.

**Engine-written columns are eligible as their name class already makes them.** An
engine-written column renders as `prop__<name>` (§ Engine-written columns of the
contract), so `NullableColumns`, `MutableColumns`, `JitterColumnsNumeric` and the
conflict, insert and resample classes already admit it. A parent link and
`capacity__queue` carry `references`, so they are reference columns, eligible for
`dangle_reference` and `mispoint_reference` and excluded from the payload classes, like
any reference. An engine-written membership table's `elem__*` columns are element
payload, and its `member__*` columns are member pairs, as in any membership table.

What each defect on these columns declares comes from the oracles (Decision 4), not from
a rule per column. The table below shows what the oracles find, for the skill and the
recipes. Each line assumes a conformant source and no earlier operation, and names the
cell's own codes: a copy also declares what the copied row breaks (C9 on a pinned id,
C17 on a referenced row, C19 on a `generated`, `arrives` or `made_by` row; measured by
the probe pass as C6, C17, C19 on a jittered copy of a referenced, generated row). The
probe pass built each line with today's code or by hand on the conformance spanning
fixture and the bed world and ran `validate`; the lines below match.

| Target | Operation | Declares | Why |
|---|---|---|---|
| `prop__state__<L>` (tracked, enum-domained) | `null_cells` on a row with `run__<L>` > 0 | C6, C18 | the cell no longer round-trips; state NULL while the run is not 0 |
| `prop__state__<L>` | `mutate_cells` to a value outside L's states (`out_of_domain`, `typo`, `case`, …) | C6, C16, C18 | C12 holds `enum_domains[T]["state__<L>"]` to exactly L's states, so C16 and C18 fire together, as the contract intends |
| `prop__state__<L>` | `mutate_cells` `resample` to another state of L | C6 | a legal state, the wrong one |
| `history.value` of property `state__<L>` | `mutate_cells` to a non-state value | C18, and C6 when the row is an anchor participant | C18's history clause |
| `prop__run__<L>` | `mutate_cells` `scale`, or jitter on a copy (`typo` writes nothing on a BIGINT) | C6, and C18 when the new run breaks `run ≥ 0`, the NULL rule, a roles row's `elem__run ≤ run` or a decision's `run ≤` the subject's | |
| `prop__entered__<L>` (untracked) | `null_cells` on a row with `run__<L>` > 0 | C18 | entered NULL while the run is not 0 |
| `prop__entered__<L>` | `mutate_cells` | `none` | no check reads its value |
| `prop__capacity__units` (always tracked) | `mutate_cells` `scale`, jitter on a copy | C6 | |
| `prop__capacity__retiring` (untracked BOOLEAN) | `mutate_cells` `sentinel` | `none` | |
| `prop__capacity__queue` (tracked reference to `engine__queue`) | `dangle_reference` | C6, C17 | the id no longer resolves, and the cell no longer round-trips |
| `prop__capacity__queue` | `mispoint_reference` | C6 | resolves to the wrong queue; the history disagrees |
| a parent link `prop__<link>` (immutable, untracked reference) | `null_cells` | C19 | a link is non-NULL exactly on its origin entry's rows |
| a parent link | `dangle_reference` | C17 | |
| a parent link | `mispoint_reference` | C19 when the new link value collides inside the origin group, else `none` | |
| `membership__<T>__roles__bound` `elem__run` / `elem__lifecycle` | `mutate_cells` | C18 | |
| `membership__engine__queue__waiters` `elem__eligible` (`ids_of_kind_in`) | `mutate_cells` `typo` | C17 | an id that no longer names a row of the served kind |
| `records__engine__queue` `prop__serves` (enum-domained) | `mutate_cells` `out_of_domain` | C16, and C17 for each waiter row with a non-NULL `elem__eligible` that it governs | |
| a row of an engine kind | `duplicate_rows` | C17 when another row references it, else `contract-only` | C19 holds an engine row only to `origin = engine` |
| `records__engine__decision` `prop__subject` (any-kind) | `dangle_reference` | C17, C18 | the subject no longer resolves (Decision 11) |
| `records__engine__decision` `prop__subject` (any-kind) | `null_cells` (all three encodings, Decision 11) | C18 | C7 holds (the edge is NULL together); C18 finds no subject for the decision |
| `prop__capacity__retiring`, `prop__booking__horizon` and the other never-NULL untracked engine-written columns | `null_cells` | `contract-only` (R8) | no check reads them; the contract says they are never NULL |

**Decision 10 (owner ruling, 2026-12-05): every operation may target an engine-written
column, `schema_drift` rename and drop included, and every break is declared, structural
ones too.** The owner ruled that corrupters break conformance on purpose, structural
checks included, and that a corrupted bundle exports as best it can, with its intended
warts. So:

- `schema_drift` may rename, retype or drop an engine-written column and a column
  another sidecar entry names (`engine__queue`'s `prop__serves`, which an
  `ids_of_kind_in` names). The eligibility rule is the payload rule alone (Decision 17).
- **What such a drift breaks**, measured with today's corrupter for this design and
  confirmed by the probe pass: the four type drifts on the dimensional spanning fixture
  (`tests/_support/spanning.py`), the `prop__serves` row on the conformance spanning
  fixture (`tests/reader/_fixtures_build.build_spanning`), the only fixture whose
  waiters carry `elem__eligible` with `ids_of_kind_in: prop__serves`:

  | Drift | `validate` fails |
  |---|---|
  | rename `records__customer.prop__state__loyalty` (tracked, lifecycle state) | C11, C12, C13, C18 |
  | drop `records__order.prop__run__fulfilment` (tracked, lifecycle run) | C11, C12, C18 |
  | drop `records__courier.prop__capacity__units` (tracked, capacity) | C11, C12 |
  | rename `records__depot.prop__booking__horizon` (untracked, booking supply) | C12 |
  | rename or drop `records__engine__queue.prop__serves` (named by `ids_of_kind_in`) | C3 only: C17 skips an `ids_of_kind_in` element whose governing column fails C3 (forge's C17 reports it as "skipped (C3 failure)"), so no C17 fires |

  C12 fails because the type must carry the column under its composed name. C3 fails
  because `ids_of_kind_in` must name a column of the owning kind's table. The column-act
  oracles declare each code (Decision 4): the C12 and C3 oracles read the sidecar the
  writer will write, so their subject is the table entry and their read set its column
  list.
- **The structural-preservation invariant is replaced** by: *every break a corrupted emit
  carries, structural or semantic, is declared by some defect.* Only `schema_drift`'s
  column acts can break a structural check, and only C3 and C12. Every other structural
  check (C1, C2, C4, C5, C8, C13's structural clauses, C15) still holds by construction,
  because no operation adds, removes or renames a table, writes an identity column, or
  touches `branches`, and the writer regenerates the catalog half of the sidecar.
- The self-check (Decision 5) refuses only an undeclared failure.
- `C3` and `C12` are in the vocabulary (Decision 7).
- This is part 1 of vault finding
  `corrupters-break-conformance-on-purpose-structural-breaks-declared-and-exported-best-effort-and-typo-d-reference-ids-need-their-own-design`:
  structural breaks declared and exported best-effort. Every mode but playback gets its
  best-effort behaviour here (Decision 25); playback's is left to Doc 7.

Options considered and why the others lost:

- **Refuse rename and drop of fixed-name columns, allow retype.** This was this doc's
  first recommendation, and the owner did not take it. It kept every corrupted emit
  structurally conformant, but it removed an ability and a realistic defect: a vendor
  renaming a lifecycle or capacity column.
- **Refuse every operation on engine-written columns.** It contradicts the first ruling.

The first recommendation rested on a premise the survey for this revision disproved:
that forge's exporters find engine-written columns by composing their names from the
registries. Only `validate` and dimensional `init`'s journey-fact proposal compose them,
and that proposal reads the `history` property (`state__<L>`), which a rename leaves in
place, so it still exports. Every mode reads its column lists from the sidecar, so a structural break reaches a mode only through a config that names the
vanished column (Decision 25).

**Decision 25 (owner direction, 2026-12-05, review round 1): a corrupted bundle exports
best-effort; a column the config names and the bundle lacks is a notice, not an error.**
The owner's direction: on a corrupted bundle an export does not hold the config strictly
to the bundle's columns. A column the config names that the bundle lacks, author or
engine-written, becomes a notice, and the export carries on without it. Clean bundles
keep today's strict behaviour. This replaces the designer's narrower rule (engine-written
and `ids_of_kind_in`-named columns only); it is an owner direction, not a reviewer
disagreement.

The survey that led here ran each mode's unedited `init` proposal, and the spanning
fixture's clean-world proposals, on Decision 10's four drifts:

| Mode | Its own `init` proposal on the broken emit | The clean world's config on the broken emit (today) |
|---|---|---|
| dimensional | exports | raises when a table's `columns` names the vanished column (`column 'prop__run__fulfilment' not found on source of table 'fact_order'`) |
| source | exports | exports (its proposal names no engine-written column) |
| base | exports; the renamed column is carried verbatim, and `history` keeps the old property's rows | — (base takes no column list) |
| streaming | streams | raises when a stream's `properties` names the vanished column (`stream 'customer': property 'state__loyalty' has no prop__state__loyalty column on kind 'customer'`) |
| incremental | the same as its mode, window by window | the same as its mode |
| playback | not run: playback is Doc 7's port | — |

The same failure follows from any drift of an author column a config names
(`drift-and-duplicates` renames `prop__name`, which every patient dimension lists).

**How a mode knows a bundle is corrupted: a marker in `base.json`.** The base-emit writer
adds one top-level member to the sidecar it writes:

```json
"forge_corruption": [
  {"code_version": "<package version>", "config_fingerprint": "<the run's fingerprint>"}
]
```

One entry per corrupt run that produced the bundle, oldest first: a run whose source
already carries the member appends its entry; otherwise it writes a one-entry list. The
entry's two values are the ones that run's `defects.json` records, so a holder of the
answer key can match it to the bundle; the marker names no defect, table or column. The
contract makes this legal: the sidecar's top level is open (`additionalProperties: true`),
and a reader meeting an unknown top-level member "MAY warn but MUST NOT fail", so
composite's checker and every contract reader accept the bundle. The name carries forge's
prefix so that a future contract field cannot collide with it. The reader exposes it on
the sidecar (`Sidecar.forge_corruption`); a bundle is **marked** when the member is
present and non-empty. No exporter writes the member into its output.

Options considered for detection:

- **`defects.json` beside `base.json`.** It lost. `defects.json` is the answer key, and
  the bundle's main audience (a student given a corrupted bundle to clean) receives it
  without one, so the relaxation would vanish exactly where it is needed. It would also
  make an export's behaviour depend on a third file outside the contract's two, and on
  whether an answer key was copied along.
- **Infer from `validate`.** It lost: a rename of an untracked author column declares
  `none`, so the most common drift leaves a bundle that passes every check.
- **A CLI flag or a config key** (`--lenient`, `best_effort: true`). It lost: it puts the
  decision on the author for every corrupted bundle, changes what an author writes, and
  would relax typos on clean bundles too.

What would change the call: a contract version that defines a provenance member of its
own, which the marker would then move into.

**What the relaxation covers: every column the config names that the marked bundle's
table lacks.** On a marked bundle, a config site naming a column absent from its table's
sidecar entry does not raise. The mode resolves the name as absent and emits one notice,
`column-absent-from-corrupted-bundle`, per `(table, column, config site)`:

| Where the config names it | Best-effort result |
|---|---|
| an output column list (dimensional `columns`, source `columns`, a stream's `properties`) | the column is omitted from that output |
| a row predicate (`where`, `filter`) | the predicate matches no row, as a comparison with an all-NULL column would |
| a stream's change scope (`only`, `ignore`) | the property contributes no `u` event |
| a dimensional type-2 table's versioning | the column is not a versioning column; a type-2 table left with none keeps its declared columns and key with one version per record, from its creation, open-ended, and the notice says so (sprint 4 decision 5: `init` keys type-2 tables on `[id, valid_from]`, so rendering as type 1 would drop declared key columns; the one version is what the versioned relation yields for a record whose versioning columns never change) |
| the input of a derived column | the derived column is omitted |
| a per-column map entry: a `rename` or `descriptions` entry in source, streaming or base (dimensional has neither map), a source, stream or base `render` entry, a domain-vocabulary entry | the entry is dropped; the rest of the map applies |
| a site the output cannot be built without (a table's grain or natural key, a source log's `item_id` surface, a stream key) | that output (the table, log source or stream) is omitted, with the notice; every foreign key or reference column into an omitted table is omitted from its own output with its own notice, so no reference dangles (Principle 4). A join column is a reference or identity column, which no operation drops (Decisions 12, 17), so this row is reached only through a key built from a payload column: a dimensional `key` (sprint 4 decision 6). Source and streaming build every output on an election surface (`record_id`, `record_index`, `presentation_id`) or `item_id`, which no operation removes, so those sites stay strict on a marked bundle too, and source references translate against the target kind's records, not output tables, so source has no cascade |

Notice message (sprint 4 decision 4): `table '<table>': column '<column>' is named by
<site> but is absent from this corrupted bundle (base.json carries forge_corruption: a
corrupt run dropped or renamed it, or the config misspells it); <result>`, where `<site>`
is the mode's label for the config site (an output table and column, a stream, a source
table or events source, a base `rename` or `render`, with the config key in parentheses)
and `<result>` is the row's result above, in the exact phrasings sprint 4's spec fixes. The
CLI's notice renderer prefixes `notice: `, as for every notice; the message does not. The
site is named because two outputs naming one column would otherwise print identical lines,
and the cause clause tells a student what the marker means. On an unmarked bundle every such name raises the error it raises
today.

Options considered for scope:

- **Only the columns the bundle's `defects.json` declares dropped or renamed**, so a real
  typo on a corrupted bundle still raises. It lost: it needs the answer key, which the
  student does not have (above), and an exporter reading the answer key would let the
  key's presence change the export. The cost of the chosen rule is that a config typo on
  a marked bundle becomes a notice instead of an error. The notice names the table and
  the column, and the output lacks the column, so the typo stays visible; on a clean
  bundle it still raises.
- **Only the columns the sidecar itself requires** (engine-written columns the registries
  compose, and `ids_of_kind_in` targets: the designer's first rule). It lost to the
  owner's direction: a drifted author column is the most common vendor drift, and the
  rule left every config naming one failing.
- **Read an absent column as all-NULL** (kept in the output). It lost: an output column
  full of NULLs claims "unknown" for values the bundle does not carry under that name.
  Omission with a notice shows the wart.
- **Reconstruct a tracked absent column from its orphaned `history` rows.** It lost
  because it would make the export hide the very defect the corrupter injected.

What would change the call: evidence that authors miss typos on corrupted bundles because
notices go unread; the fix would then be a stronger notice channel (a summary line at the
end of the run), not a narrower rule.

The rule's edges:

- A retyped column is present, so the rule does not apply: every mode reads its sidecar
  type, as for any column, and a site whose type rule refuses the new type raises as
  today.
- No corrupter operation removes a table, so the rule covers columns only. A config
  naming an absent table raises on a marked bundle too.
- **Base** reads its output columns from the sidecar, but its `rename` and `descriptions`
  maps name columns, so it takes the per-column-map row. The probe pass found base
  raising on a drifted bed world (`table 'records__patient': column 'prop__name' is not
  a state-at or key column identity this emit produces`) for a `rename` of a dropped
  column; the earlier docs' security-logs `base.yaml` renames `prop__state__dispatch`,
  which real-emit item 11's second config renames. Base is in sprint 4.
- **A site that reads `history` by property** (a dimensional history or history-interval
  fact, a journey fact) is not a column site: it reads the bundle's `history` rows, which
  a rename or drop of a tracked column leaves in place, and exports them as the bundle
  carries them, with no notice. That is the bundle's own C11 break, declared in
  `defects.json`, delivered as it is; it is not the rejected reconstruction above, which
  would refill an output column list from those rows.
- **Incremental** inherits its mode's compile, so it inherits the rule, and a drip of a
  marked bundle equals its one-shot export, notices included.
- **`init`** in every mode proposes from the broken sidecar, so its proposal never names
  an absent column (dimensional's journey-fact proposal names the `history` property, the
  row above).
- **Playback** is Doc 7's port, and its best-effort behaviour is left to Doc 7: its
  selections naming a column a marked bundle lacks follow the same rule, carried as a
  forward constraint for Doc 7. This is part 1 of vault finding
  `corrupters-break-conformance-on-purpose-structural-breaks-declared-and-exported-best-effort-and-typo-d-reference-ids-need-their-own-design`
  (structural breaks declared and exported best-effort).

### Any-kind references

**Decision 11: an any-kind reference is a reference: one edge with three encodings.** A
records column whose sidecar entry carries `references_kind_column` is
`prop__<name>` (the id), `ref_kind__<name>` (the target kind) and `ref_index__<name>`
(the target's `record_index`). They are NULL together (C7) and resolve together (C17).
Every rule that today treats a fixed reference as one edge now treats an any-kind
reference the same way.

| Rule | Fixed reference (today) | Any-kind reference (now) |
|---|---|---|
| Eligible for `dangle_reference`, `mispoint_reference` (`ReferenceColumns`) | yes | yes |
| Eligible for `mutate_cells`, jitter, resample, conflict mutation, phantom resample, `schema_drift` | no | no |
| `null_cells` | writes `prop__` and `ref_index__` NULL | writes all three NULL |
| `dangle_reference` | `prop__` ← `__dangling__<n>`, `ref_index__` ← `-(n+1)` | the same; `ref_kind__` is kept, so the edge names a real kind and an absent id. `n` is minted per target kind, the row's `ref_kind__` value |
| `mispoint_reference` | donor drawn from `records__<references>` | donor drawn from the records table of the row's own `ref_kind__` value, which stays unchanged; a row whose kind's table is absent from the working set is filtered out, as a fixed reference to an absent table is |
| A cell whose `ref_kind__` is NULL | — | filtered out of `dangle_reference` and `mispoint_reference` (an unresolvable edge cannot be dangled), as a member pair with a NULL kind is |

Pair atomicity is restated over the edge: no operation writes one or two
of an edge's encodings without the others, except `dangle_reference`, which by design
keeps a real kind beside an absent id.

An element column carrying `ids_of_kind_in` (`elem__eligible`) stays element payload. It
holds ids as text, one field of a struct, not an edge with siblings, and its breaks are
C17's, found by the oracle.

Options considered: leave any-kind references as payload and add C7 and C17 declarations.
It lost: a `typo` on one encoding of an edge is the split-edge state pair atomicity
forbids, and the label would describe a defect no producer could make. The owner ruled
this way on 2026-12-05. Value dirt on reference ids (a typo'd foreign key), for fixed and
any-kind references alike, is deferred to its own design after Doc 6 (part 2 of vault finding
`corrupters-break-conformance-on-purpose-structural-breaks-declared-and-exported-best-effort-and-typo-d-reference-ids-need-their-own-design`).

### Identity columns

**Decision 12: every identity column is outside every column class, and named in the
invariant.** The identity columns are `fork_path`, `record_id`, `record_index`,
`origin`, `origin_number`, every `ref_kind__<name>` and `ref_index__<name>`, and a
membership table's `join_index`. Today's predicates already exclude all of them (each
class is a positive enumeration of `prop__` / `elem__` / `member__` and a few named
columns). The invariant now names every one:

> No operation selects an identity column through `target.columns`, `where`-independent
> eligibility, `schema_drift`, jitter, resample or a placement weight's write path.
> `ref_kind__<name>` and `ref_index__<name>` are written only as the co-writes of their
> edge (Decision 11). A copy carries its source's identity columns verbatim, and a
> phantom takes a fresh `record_id` and `record_index` and its donor's `origin` and
> `origin_number` (Decision 15).

Each identity column gets a negative test per column class: `null_cells`, `mutate_cells`
for each type gate it would pass, jitter, conflict mutation, phantom resample,
`schema_drift` rename, retype and drop. Each is refused with the class's error.

`where` keys and placement columns may still *read* identity columns (`where:
{record_id: p001}` is how a recipe targets one record); only writes are excluded.

### The defect manifest, version 2

**Decision 13: `defects.json` names tables from the sidecar and locates membership rows
by `join_index`; the manifest version becomes 2.**

- **Locator tables.** A locator's `table` is a table name from the source sidecar,
  verbatim. `build_defect_manifest` receives the source's table registry (name and
  category per table) and checks each locator's table against it (`KnownLocatorTable`).
  It never parses a name. It is still a pure function of its arguments.
- **Row categories.** A `RowRef`'s category is the table's sidecar category (`records`,
  `membership`, or `history` for the `fixed` table). `RowRefCategoryMatchesTable` reads
  it from the registry, not from a name prefix.
- **The membership `RowRef`** is `(fork_path, record_id, join_index)`, the contract's
  row key, in place of `(fork_path, record_id, joined_sim_time)`. A membership locator is
  now exact: it names one row, not a group of co-joining siblings. The one exception is a
  `duplicate_rows` copy, which repeats its source's `join_index` (that repeat is the C20
  defect), exactly as a records copy repeats its `record_id`. `distort_intervals`'
  `left_before_join` no longer moves its own locator, because `join_index` is never
  rewritten.
- **Records and `history` `RowRef`s** are unchanged: `(fork_path, record_id)` and
  `(fork_path, kind, record_id, property, sim_time)`.
- **`impact`** takes Decision 7's vocabulary. `normalize_impact` sorts check codes
  numerically by their number (`C6` < `C10` < `C17`), not lexically, and rejects a
  sentinel mixed with a code or two sentinels together.
- **`DEFECT_MANIFEST_VERSION` = 2.** The published schema
  (`defect_manifest.schema.json`) is regenerated and the drift guard holds it.

What workshop reads differently in version 2:

| Field | Version 1 | Version 2 |
|---|---|---|
| `defect_manifest_version` | 1 | 2 |
| `source.base_format_version` | the source's (13 on main) | the source's (15 on this branch) |
| `location.table` | `history`, `records__<seg>`, `membership__<seg>__<seg>` | any sidecar table name; a kind or property may contain `__` (`records__engine__decision`, `membership__bed__capacity__holders`); read `record_kind` and `property` from `base.json`'s entry for that name, never by splitting it |
| `location.row.keys` for a membership row | `fork_path`, `record_id`, `joined_sim_time` | `fork_path`, `record_id`, `join_index` |
| `impact` codes | `C6`, `C7`, `C9`–`C13`, `C16` | `C3`, `C12` (structural, from `schema_drift`), `C6`, `C7`, `C9`, `C10`, `C11`, `C13`, `C16`, `C17`, `C18`, `C19`, `C20` |
| sentinels | `beyond-c1-c12` | `contract-only`, `none` |
| `counts.by_impact` keys | the version-1 vocabulary | the version-2 vocabulary |
| C9 on a deleted pinned id | declared | never (Decision 14) |
| a defect's `impact` | chosen by the operation's rule table | resolved by the oracles: the same defect may now declare more (C17 to C20, C18 on engine-written columns, C19 on a phantom) or a sentinel in place of `beyond-c1-c12` |
| `defect_id` of a membership-row defect | derived from a locator keyed on `joined_sim_time` | derived from the `join_index` locator, so it differs |
| a `left_before_join` defect's locator | the row's rewritten `joined_sim_time` | the row's unchanged `join_index` |
| the bundle's `base.json` | `row_census` copied from the source | `row_census` recomputed from the written rows (Decision 18), and a `forge_corruption` member naming the run (Decision 25) |
| `fabulexa-forge corrupt` | exits 0 whenever the run completes | exits 1 with a `CorruptError`, writing no `defects.json`, when the self-check finds an undeclared failure (Decision 5) |

Every other field is as in version 1. `defect_id` derives from `(class, rule, locator,
ordinal)` and the canonical order is impact-inclusive, so a defect keeps its id and
place exactly when its locator and its impact are unchanged, and so do the defects it
ties with. The order compares impacts as sequences: check codes by number, then the
sentinels after every code, `contract-only` before `none`. Version 1 compared codes as
text (`C10` before `C6`), so two defects with the same class, rule and locator and
different impacts can swap ordinals, and so `defect_id`s, between versions even when
neither changed (the probe pass found the case: `{C6, C10}` sorted before `{C6}` in
version 1 and after it in version 2). Sprint 1's goldens are unaffected; sprint 2's name
each such swap.

Options considered for the locator: carry `(record_kind, property)` beside the table.
It lost: the sidecar already holds both per table name, and a second copy in
`defects.json` is a second source of truth. What would change the call: a consumer that
reads `defects.json` without its `base.json`.

### Operation changes

**Decision 14: C9 comes only from a second row.** Format 15's C9 holds a pinned id to at
most one row, created at or before `slice_at`. A deletion can never break it: a listed
id may have no row. A copy of a pinned record's row breaks it (two rows), and the oracle
declares C9 on that copy in every `duplicate_rows` mode. `insert_rows` cannot (phantom
isolation), and no operation writes `created_sim_time`. `delete_rows` of a pinned row
declares what else its removal breaks (C6, C10, C17, C18, R5, R7), never C9. C18 fires
when the deleted row owns roles rows (they find no owner run) or is the subject of an
`engine__decision` or `engine__waiter` row (it finds no subject). This changes
workshop's answer key, as plan section 1 records.

**Decision 15: a phantom keeps its donor's origin, and declares what that breaks.**
`insert_rows` clones `origin` and `origin_number` verbatim, as it does today. The
alternatives each invent a value: a fresh `origin_number`, or `listed` with NULL, which
also fails C19 where the type has no listed entry. Principle 3 names the phantom
`record_id` as the one invented value; a fresh cause number would be a second. A phantom
of a `generated`, `arrives` or `made_by` donor on a type table therefore shares its
donor's origin group, and the C19 oracle declares C19 on it. The lesson is real: a ghost
row that claims the same cause as a real one is detectable by its cause key. A phantom
of a listed donor, or on an engine kind, breaks no origin clause. Its `record_index`
(the high-water mark plus one) is checked by R5 for creation order. Phantom isolation
(no inbound reference, no history, no pin) is unchanged. Because a phantom has no
history, a phantom on a type with a tracked property fails C13 (no genesis row), and
the C13 oracle declares it, as today's rule does. A phantom is a ghost that passes every
check only on a kind with no tracked property.

**Decision 16: a member timeline is keyed on identity, not on `join_index`.** A member
timeline's element fields are every column other than `fork_path`, `record_id`,
`joined_sim_time`, `left_sim_time` and `join_index`, per the contract's row prefix.
`join_index` is identity, never an element value. The three modes' populations and
rewrites are unchanged. `overlap` and `gap` rewrite only `left_sim_time`, so C20, which
reads `joined_sim_time` against `join_index`, cannot fire from them; nor can C10, since
`gap` keeps `left' ≥ joined + 1` and `overlap` keeps `left' > B.joined ≥ joined`.
`left_before_join` rewrites `joined_sim_time` to the row's old `left_sim_time`, which is
later than its old join, so the C20 oracle declares C20 beside C10 when the rewritten
join instant rises above the join instant of a later row (higher `join_index`) of the
same owner. "No operation writes a
zero-width interval" is stated as an invariant (Decision 8).

**`delete_rows` on a membership row** removes the row; it no longer declares a constant
sentinel. C20 fires when a later `join_index` of the same owner survives (a gap). The
removal of the owner's highest-index row breaks no check and no rule: the member simply
never joined, a legal history. That defect declares `none`.

**Decision 17: `schema_drift` eligibility is restated.** A column is drift-eligible when
it is a records `prop__*` that is not a reference (fixed or any-kind), or a membership
`elem__*`. Rename, retype and drop are all allowed on every eligible column, an
engine-written column and a column an `ids_of_kind_in` names included (Decision 10); the
oracles declare what each breaks, C3 and C12 among them.

The `prop__<kind>_type` exclusion (`_is_enum_discriminator`) is deleted. It guarded a
sub-type axis format 15 does not have, and an author's enum-domained column is ordinary.
Drifting it declares what the oracles find: a rename of an untracked enum column breaks
nothing C16 can see (the column is gone from its entry's view) and declares `none`; a
rename of a tracked one declares C11 and C13, like any tracked rename.

### The base-emit writer: `row_census`

**Decision 18: the census describes the written rows.** When the source sidecar carries
`row_census`, the writer recomputes it from the tables it writes, by the contract's
derivation: `table_rows` from each written table's row count, and `history_series` from
the written `history`'s rows and distinct `record_id`s per `(kind, property)`, keys
sorted at every level. When the source carries none, the output carries none: a census is
optional, and the writer computes only what its input had. The contract asks this of any
tool that rewrites rows: "a tool that rewrites the rows recomputes the census rather than
inheriting its input's". Every other top-level field is still copied verbatim.

### The row-state-events fold

**Decision 19: the fold carries each records row once, whatever the projection.** The
unit of the fold's spine is a records row, not a `record_id`:

- each records row yields one `c` event at its `created_sim_time`, and one `d` event at
  its `deactivated_at` when that is non-NULL;
- each records row yields one `u` event at each distinct later change instant of its
  record's change-scope properties (the `history` rows of its `record_id`);
- each event's current-value after-image columns and `presentation_id` come from its own
  records row; its tracked after-image columns come from its record's `history`, as
  today.

Rows sharing a `record_id` are told apart by a per-record row ordinal over the row's full
content. Identical copies tie and are interchangeable, so the output does not depend on
which copy took which ordinal. No join fans an event out over a record's other rows.

**The ordinal is computed only where a `record_id` repeats** (probe pass). A row whose
`record_id` is unique on the branch takes ordinal 1 with no sort; only the rows of a
repeated `record_id` are numbered, by `row_number()` over their full content, ascending,
NULLS FIRST, in sidecar column order. In SQL the spine is two arms: the rows whose
`record_id` is not in the repeated set (`GROUP BY record_id HAVING count(*) > 1`) with
ordinal 1, `UNION ALL` the rows whose `record_id` is, numbered. The current-value join
matches `(record_id, ordinal)`. Measured on clean security-logs (`gate --exclusive`,
THP `madvise`), against today's fold:

| Run | Today | Ordinal over every row | Ordinal over repeated rows only |
|---|---|---|---|
| stream of `host` (`[name]`) and `engine__decision` (`[decision_type, context]`, 438,499 rows) | 10.74 s, 662 MB | 11.42 s, 1,206 MB | 10.79 s, 724 MB |
| `docs/examples/security-logs/source.yaml` (event log of 753,252 rows), with the ordinal-partitioned log below | 6.05 s, 2.65 GB | 6.53 s, 2.88 GB | 6.33 s, 2.79 GB |

Every variant's output equalled today's (the stream's files byte for byte, the source
database table by table). The full-content sort over every row nearly doubled the
stream's peak for an emit where no record repeats; the repeated-rows form costs 1.00 times
the wall and 1.09 times the peak. On the bed world's duplicated and conflicting emits the
two forms give identical output.

| Records rows for one `record_id` | `c` events | `u` events | `d` events |
|---|---|---|---|
| 1 (every conformant emit) | 1 | U | D |
| n (a `duplicate_rows` defect gave n−1 copies) | n | n·U | n·D |

Here U is the number of distinct change instants of the record's change scope after its
creation, and D is 1 when the row is deactivated, else 0. A defect that adds n−1 copies
of a record adds (n−1)·(1 + U + D) events downstream, in every projection. U is counted
over the fold's change scope, which each caller sets:

| Caller | Change scope | So the count across projections |
|---|---|---|
| streaming | the kind's audited properties under `only` / `ignore`, independent of `properties` | the same n·(1 + U + D) under every `properties` |
| source's event log | the log source's audited properties | n·(1 + U + D) with U over those properties |
| playback | the selection's full property set | n·(1 + U + D) with U over that set |

In every caller the count no longer depends on whether the projection needs a
current-value column, which is the defect today's join causes.

On a conformant emit the output is byte-identical to today's (every record has one row).
The builder's SQL text changes, so the fold-text goldens (`row_state_events__<kind>.sql`
of the recipe and spanning worlds) are regenerated, named as a change; the output
goldens are not. No shipped test pins today's event count for a repeated record: the probe
ran the derivations, streaming, source and playback suites with the prototype fold
patched in, and only the four fold-text golden tests changed (1,693 passed, 163 xfailed,
as before); the stream engine's repeat cases assert order and content, which hold. The
count tests are new (claim 38). The fold is a shared surface, so the sprint that changes it gates on the full
`make check`, and it lands identical-output tests on conformant emits first.

**Order among a record's copies.** The fold's declared order, `(event_sim_time,
event_class, record_id)`, ties a record's copies. Identical copies give byte-identical
event rows, so their order cannot show. A conflicting copy's rows differ, and the
determinism invariant needs a total order there. Each consumer states it:

- streaming: the conditional repeat tail orders tied rows by their after-image columns
  (unchanged);
- source's event log: see Decision 27. It pairs each event with its record's previous
  event (`changes` is a `LAG` diff), so it needs the copies told apart, not only
  ordered; the fold gives it the ordinal;
- playback reads the fold in its own order and inherits the tie. Its tie-break is Doc 7's,
  carried as a forward constraint.

Options considered for the tie-break: append the after-image columns to the fold's own
`ORDER BY`, so every consumer inherits a total order. It lost: it widens the sort key of
every ordered fold, on conformant emits too, where the declared key is already
injective; streaming already avoids that cost with a tail it adds only when a kind
repeats a `record_id`. What would change the call: Doc 7 finding that playback needs
the same tail, when the fold could offer it as an option every consumer shares.

How a duplicated record appears in each mode, after this change:

| Mode | A record with n rows |
|---|---|
| streaming (`state-changes`) | n `c` events with the same key and the same `event_sim_time`, n `u` events per change instant, n `d` events; ties ordered by the after-image tail, so a conflicting copy's events sort by their values (the existing repeat tail) |
| source's event log | n `create` rows and n `update` rows per change instant for the entity, each copy's `changes` diffed against that copy's own previous event (Decision 27) |
| playback (event surfaces built on the fold) | n creates and n updates per change instant, as the stream |
| source tables and base | n rows, verbatim (unchanged by this doc); a reference into the record resolves to one key, the least, with the `elected-key-duplicate` notice (unchanged) |
| dimensional | each row's versions: on the bed world with `team` `t001` duplicated, `dim_team` goes from 4 rows to 7 (measured for this design; unchanged by this doc) |

On security-logs with 12 of 121 hosts duplicated, a `host` stream carries each duplicated
host's events twice, whatever its `properties`. The 66,145 events beyond one per row,
which the triage measured under `properties: [name]`, become exactly the duplicated
hosts' own event count, the same under every projection.

Options considered:

- **`c` and `d` per row, `u` once per record.** It lost: a `u` event's current-value
  after-image would have to come from one of the copies, which means choosing one, and a
  conflicting duplicate's copies differ there.
- **Collapse copies to one event set per `record_id`.** It lost: the duplicate is a
  declared defect, and a stream that hid it would not carry it. The derivations layer's
  rule is "the injected duplicate, carried".

What would change the call: a contract change letting a records table repeat a
`record_id` legitimately.

**Decision 27 (probe pass; DISAGREEMENT with review round 1's tie-break): source's event
log diffs each copy against itself; the fold hands it the row ordinal.** Round 1 broke
the tie among a record's copies in the log's `id` by the row's `changes` text. The probe
showed that cannot work. `changes` is computed before `id`: an update row's old values
are a `LAG` over the record's events, `PARTITION BY record_id ORDER BY (event_sim_time,
event_class)`, which the code documents as total "because the fold emits at most one
event per (record_id, event_sim_time, event_class)". Copies break that. With the
row-grain fold and `t001` duplicated on the bed world (`properties` the log's audited
set):

| Copy | Log rows for `t001` (`LAG` by `record_id`) | Log rows for `t001` (`LAG` by `record_id`, ordinal) |
|---|---|---|
| exact | 2 `create`, **2** `update`: the second copy's updates diff to `{}` against the first copy's and are dropped | 2 `create`, 4 `update` |
| conflicting (`name` typo) | 2 `create`, 4 `update`, two of them phantom `{"name": ["Alpha", "Alhpa"]}` flips between the copies; which copy's values come first depends on the `LAG` tie | 2 `create`, 4 `update`, each copy's own `status` and `shift` changes |

So round 1's rule made claim 38's "4 `update`" false for an exact copy, and left the
conflicting copy's `changes` content depending on an unordered window. The ruling:

- `build_row_state_events_sql` gains a required keyword, `with_row_ordinal: bool`. When
  true, the SELECT ends with one more column, `row_ordinal` (BIGINT, 1 on every row of a
  conformant emit). Streaming and playback pass false, so their columns are unchanged;
  source's records arm passes true;
- the records arm's `LAG` partitions by `(record_id, row_ordinal)`, so each copy's update
  diffs against that copy's previous event;
- the log's `id` order key fills the records arm's `_order_fields` slot (NULL today) with
  the ordinal, so a record's copies number in ordinal order, deterministically;
- on a conformant emit every ordinal is 1 and the log is unchanged (probe: the
  security-logs `source.yaml` export equals today's table by table).

Options considered:

- **Round 1's `changes`-text tie-break.** It lost for the reasons in the table: the
  tie is upstream of `changes`.
- **Always emit the ordinal column.** It lost: streaming orders a repeat by its
  after-image tail and pairs no events, so a column it never reads would change
  `fold_row_column_names` and every consumer's column list for nothing.
- **Order the `LAG` by after-image columns instead of partitioning.** It lost: it orders
  copies but still diffs one copy against another, which is the phantom change.

What would change the call: Doc 7 finding that playback pairs consecutive events of a
record (a change payload); it then passes `with_row_ordinal: true` and partitions the
same way, which the forward constraint names.

### Fixtures and tests

**Decision 20: corrupter fixtures are conformant by contract text, and every operation's
tests move onto declaration-backed sidecars in that operation's phase.**

- **`history_series`** keeps its scenarios and loses its one row past `slice_at`
  ("Alice-future" at 150 with `slice_at` 100). The contract bounds `history` by
  `slice_at` (R3). The C6 pre-slice gate it exercised is exercised instead by a
  `shift_sim_time` offset that moves a row past `slice_at`, a shape an operation makes,
  not one a fixture asserts. Removing the row moves every golden on `history_series`
  (its `history` row count, the sidecar hash, and the draws and series reads over
  a001's `name`), and corrects a false `contract-only`: a drop in that series was
  declared R3 because the source itself broke R3. The same drop declares `none` on the
  conformant fixture (the agreement test and the `event-outage-window` recipe move to
  it; `clock-skew-and-collisions`, which named the row, targets a pre-slice row).
- **`membership_intervals` is retired**, and the `oncall` type with it (triage decision
  1's "what would change the call"). Its five zero-width rows break the join-order rule.
  Its scenarios split two ways. `distort_intervals`' unit tests build small
  declaration-backed emits through `write_emit`, one per edge case: a NULL successor
  read at `slice_at`, co-joining siblings, a byte-identical copy, a pair spanning a
  `where` boundary. The agreement, end-to-end and golden tests share one conformant
  emit carrying every such case, including a member held twice with equal elements (the
  `overlap` pair claim 33 decides; its golden is the first `overlap` golden). The recipes
  use the bed world from sprint 5; until then the recipe suite runs on `history_series`
  and the interval recipes stay ledgered.
- **`tests/corrupters/_helpers.py`** gains a declaration-backed sidecar constructor that
  fills the `types`, `lifecycles` and `engine_kinds` registries and reads
  `engine_written`, `references_kinds`, `references_kind_column` and `ids_of_kind_in`
  from the declarations. The empty-registry `sidecar()` is deleted when its last caller
  moves. Each of the 16 test files that import it moves in the phase that ports its operation (control's
  ruling 3); a file shared by several operations moves with the first. No file keeps a
  format-13 author collection (`membership__patient__visits`,
  `membership__actor__oncall` and the rest) or a `_type`-suffixed discriminator column.
- **The 66 in-scope ledgered tests** clear by cause: 1 to 3 as their operation's phase moves its
  fixture (each test's fixture is chosen there: `history_series`, the bed world or the
  spanning fixture); 4 with the manifest; 5 with the resolver; 6 with Decision 16; 7 with
  Decision 14; 8 with the recipe. The ledger's `corrupters` area, the in-scope `cli`
  entries (2), `recipes` entries (18) and `integration` entry (1) are removed by the
  sprint that clears them.
- **Rebuild before change.** Each sprint first lands, on the builder, the tests of the
  behaviour it changes, with outputs unchanged. Then it changes the behaviour and
  updates expectations only where this doc names a difference.

### The bed world's extensions

**Decision 21: the bed world gains a tracked numeric property on `team` and a re-joining
holder on `t002`.** Both go where the fewest other recipes read. `team` is read by 7
non-corrupt recipe configs (6 base, 1 stream) and `patient` by 48. `team`'s holders are read by none.

1. **`team.prop__headcount`**: `BIGINT`, `history_tracked: true`, `temporal_class:
   tracked`, after `prop__team_type` in the schema. Values, in `history` and the records
   cell:

   | Team | `history` rows | Records cell |
   |---|---|---|
   | `t001` | 4 at 1·DAY (its creation seed), 6 at 2·DAY | 6 |
   | `t002` | 3 at 2·DAY (its creation seed) | 3 |

   `headcount` changes only at instants where `t001` already changes `status`, so no
   team gains a change instant: no stream's event set, no `u` event and no SCD-2 version
   set changes. `history` goes from 18 rows to 21.
   - It teaches what `prop__wait_minutes` taught: a numeric value scaled, jittered or
     retyped is caught by the round-trip (C6), because the history disagrees.
2. **`t002`'s hold of `s001` is split in two.** Today one closed hold, `[2·DAY, 3·DAY)`,
   `join_index` 0, claim `float`. Now two holds of the same member and claim:
   `[2·DAY, 2·DAY + 12 h)` at `join_index` 0 and `[2·DAY + 18 h, 3·DAY)` at
   `join_index` 1. `membership__team__capacity__holders` goes from 2 rows to 3. The story:
   the float nurse is released from the nursing team for six hours and rostered back.
   - It gives `overlap` its pair (two intervals of one member with equal elements, under
     one owner), so the corrupt recipes can teach a double-booked nurse and a coverage
     gap.
   - Its second hold is the interval a `gap` distortion shortens, beside the `overlap`
    on its first (`interval-overlap-and-gap`).

**What changes in other modes' recipes.** Only these expectations change, and only by
these amounts:

| Output | Change |
|---|---|
| every base recipe whose output includes `records__team` (the base recipes output the records tables only, never `history` or a membership table) | one more column, `prop__headcount`, after `prop__team_type`: 6 for `t001` and 3 for `t002` at the bed world's slice; `base-slice-at` carries the value as of its own slice |
| the recipe world's fold-text goldens `row_state_events__team.sql` and `state_at__team.sql` | the new tracked property appears in the text |
| the 42 `bed-*` corrupter goldens | regenerated: every `run.jsonl` carries the new column, the three `history` rows and the split hold; a draw over a population they changed moves its defects (a fixture cause, classified case by case) |
| `bed-distort-overlap`, and the bed-world `overlap` case of claims 17 and 56's tests | `overlap` now finds `t002`'s pair: one `overlapping_interval` (hold 0's leave stretched to 2·DAY + 21 h, `none`), where it found none |
| every other recipe and test: no recipe outputs `history` or the team holders, no source recipe has a `team` table, and every team stream, SCD-2 table and event log names only `status` or `shift` in its change scope. Source's windowed event-log test and the stream engine's bounded-read tests read the team holders but derive their expectations from the emit, and pass unchanged (sprint 5's probe: the extension changed 52 tests, all in this table) | none |

A recipe outside this table whose output changes is a defect in the extension, reported
rather than re-expected.

Options considered:

- **The numeric on `patient`**, where `wait_minutes` lived on `actor`. It lost: about 40
  recipes read `patient`, and many list its columns.
- **The re-join on the queue's waiters** (a patient who reneges and re-joins). It is the
  richer queue story. It lost because 5 recipe configs and the stream recipes read the
  waiters, and a new waiter interval adds events to every one. The queue-state export
  (stage 5) can revisit it.
- **Use an engine-written numeric** (`capacity__units`) instead of extending. It lost for
  `mutate-numeric-scale`: a scaled author value is the error authors meet, and the
  engine-written case is taught by `target-glob-and-record-kind`.

What would change the call: the stage-5 queue-state recipes needing a re-joining waiter.

### The corrupt recipes

**Decision 22: each recipe is rewritten over the bed world for what it teaches.** Every
recipe runs on the extended bed world. Its `expect.yaml` asserts `defects.json` (counts
by class, the impact union, the named defects) and set equality with `validate` (the
widened harness, Decision 6). The impacts below are this design's reading of the
oracles. The sprint pins exact counts. A disagreement between an oracle and a line here
is reported as an oracle defect or a doc error, never silently re-expected.

| Recipe | Operations and targets | Teaches | Impact union |
|---|---|---|---|
| `category-null-cells` | `null_cells`, `category: records`, `prop__name` | a class selector pools every records table, `records__engine__queue` included; tables without the column contribute nothing | `none` |
| `entity-scoped-placement` | `null_cells` on `records__patient`, columns `prop__name` and `prop__dob`, `rate: 1.0`, `entity_scoped` placement with `entities: {count: 1}` | defects concentrated on one record: both of one patient's cells go, the other patient keeps both | `none` |
| `mnar-correlated-nulls` | `null_cells` on `records__patient.prop__name`, `count: 1`, correlated on `prop__status = discharged`; the recipe's seed draws the discharged `p001` | missing-not-at-random: the weighting makes the discharged patient the likelier loss (the bed world has two patients, so the recipe shows the grammar and one weighted draw, not a rate) | `none` |
| `mutate-typo-mnar-placement` | `mutate_cells` `typo` on `records__patient.prop__name`, `count: 1`, correlated on `prop__status`; the seed draws `p001` | a correlated typo `validate` cannot see | `none` |
| `mutate-string-dirt` | `whitespace` on `records__doctor.prop__name` and on `records__patient.prop__status` | the same dirt is invisible on free text and caught twice on a tracked closed-domain column. (`mojibake` is the identity on ASCII text, and the bed world's names are ASCII, so it is not used here) | C6, C16, `none` (the doctor's name) |
| `mutate-sentinel-and-case` | `case: upper` on `records__doctor.prop__name`; `sentinel: unknown` on `membership__bed__capacity__holders.elem__claim` | case dirt in a record and a sentinel-disguised value in an engine-written collection | `none` |
| `mutate-out-of-domain` | `out_of_domain` on `records__patient.prop__status` and on `records__engine__queue.prop__serves` | closed domains on author and engine columns alike; the tracked one also fails the round-trip | C6, C16 |
| `mutate-numeric-scale` | `scale: 1000` on `records__team.prop__headcount`, `rate: 1.0` | a unit error on a tracked number, caught by the history | C6 |
| `duplicate-rows-near-duplicate` | `duplicate_rows` of `team` `t001` with `jitter` on `prop__headcount` | a near-duplicate whose jittered count disagrees with its history | C6 |
| `schema-drift-retype-and-drop` | retype `records__team.prop__headcount` to `DOUBLE`; drop `records__patient.prop__status` | a retype changes how values encode (C6); a dropped tracked column orphans its history (C11) | C6, C11 |
| `drift-and-duplicates` | exact `duplicate_rows` of `patient` `p002`; rename `records__patient.prop__name` to `prop__full_name` | the two defects `validate` cannot see: a duplicate breaks the contract's one-row rule, a rename of an untracked column breaks nothing | `contract-only`, `none` |
| `split-brain-duplicates` | `duplicate_rows` of the pinned `p001` with a `typo` mutation on `prop__name` | split brain on a pinned entity: two rows for one listed id | C9 |
| `phantom-ghost-records` | `insert_rows` on `records__staff`, `columns: [prop__name]`, `count: 1`; the seed draws the other staff member's name | a ghost that passes every check and every contract rule; only the answer key knows. `staff` has no tracked property, so no C13 (Decision 15). (On `records__doctor` the resample pool is the one doctor's name, so the ghost is a same-named copy under a new id: a duplicate entity, not a ghost; claim 54 keeps `doctor` for its `none`) | `none` |
| `hard-deleted-parents` | `delete_rows` of `doctor` `d001`; `delete_rows` of the pinned `p001` | format 15's checks: a referenced record's deletion fails reference resolution (C17); a member's deletion fails its memberships (C10) and orphans its history (C6); a pinned id may lack a row, so C9 stays silent | C6, C10, C17 |
| `null-and-dangle` | `null_cells` on `records__patient.prop__name`; `dangle_reference` on `membership__engine__queue__waiters.member__subject__id` | a missing name breaks nothing; a dangling waiter fails membership integrity | C10, `none` |
| `half-null-pair` | `null_cells` on `membership__bed__capacity__holders.member__subject__id` | a half-present member pair | C7 |
| `mispoint-reference` | `mispoint_reference` on `membership__engine__queue__waiters.member__subject__id` where `join_index: "1"` (p002's open wait now names p001) | a waiter pointing at the wrong patient, invisible to `validate`. Without the `where`, rate 1.0 also rewrites `join_index` 0 to name p002 before p002 exists; the manifest declares that `mispointed_reference` too. Only `constraint: created_after_reference` gives the point-in-time class, which is `point-in-time-dangle`'s lesson | `none` |
| `point-in-time-dangle` | the same operation without the `where`, `constraint: created_after_reference` (`p001`'s wait from 1·DAY, donor `p002` created at 2·DAY; with the `where` the constraint selects nothing and the run declares no defect) | a reference that resolves now but did not exist when it was written | `none` |
| `target-glob-and-record-kind` | `dangle_reference`, `record_kind: bed`, columns `prop__capacity__queue` and `member__subject__id`; `null_cells`, `glob: "*__capacity__holders"`, `elem__claim` | `record_kind` pools a kind's records and collections; an engine-written reference is a target (C17, and C6 because it is tracked); a glob reaches the same engine-written collection on every type that has one | C6, C10, C17, `none` |
| `interval-overlap-and-gap` | `distort_intervals` `overlap` on `membership__team__capacity__holders` where `record_id: t002, join_index: "0"`, then `gap` where `record_id: t002, join_index: "1"` (a `where` value is a YAML string; an integer is a parse error). By construction both holds then end at 2·DAY + 21 h, which the recipe's comment says | a nurse double-booked across her break (the first hold now runs past the second's start); a coverage gap where the second hold ends early; neither is visible to `validate`. Each mode has its own row: a `gap` on the first hold would shrink it back and erase the overlap | `none` |
| `inverted-intervals` | `distort_intervals` `left_before_join` on `membership__bed__capacity__holders` | a stay that ends before it begins | C10 |
| `event-outage-window` | `drop_events` on `history` where `property: status`, `clustered_temporal` on `sim_time`, a window that takes the four rows at 2·DAY | a CDC outage: `p001`'s 2·DAY change is lost invisibly; `t001`'s latest value is lost (C6); `p002`'s and `t002`'s creation seeds are lost (C13 only: C6 cannot fail on a series left with no row at or before the slice; probe pass). The seed and `count: 4`, `clusters: 1`, `width: 1` take exactly those four rows | C6, C13, `none` (the sprint pins each defect's set) |
| `frozen-status-series` | `freeze_series` of `p001`'s `status` only, `cut: after_first` | a stuck feed: the record moved on, its history did not. The removed 3·DAY anchor declares C6; the removed 2·DAY row declares `none` | C6, `none` |
| `mutate-history-value` | `case: upper` on `p001`'s `status` row at 3·DAY (the anchor) | a history value that no longer matches its record | C6 |
| `mutate-resample` | `resample` on `history.value` where `property: status` | a plausible wrong value drawn from the column; caught on an anchor, a contract break where it repeats a neighbour, invisible elsewhere | C6, `contract-only`, `none` (the sprint pins which) |
| `shift-sim-time-swap` | `swap` of `p001`'s `status` at 3·DAY with its predecessor | reordered events: the latest value is now the wrong one | C6 |
| `clock-skew-and-collisions` | `offset` of `p001`'s `status` at 2·DAY by +2 days; `collide` of `t001`'s `shift` at 3·DAY onto 1·DAY | two clock defects `validate` cannot see: an event dated after the slice end (R3), and two changes at one instant that C6's tie-break hides (R1: `value DESC` reads `night`, the records value; an exporter's as-of rule reads the least, `day`). The collide lands on `t001`'s genesis instant; the sprint confirms C13 passes there | `contract-only` |

The probe pass ran each line's operations on the bed world with Decision 21's extensions
(built in scratch: 21 `history` rows, 3 team holders, C1 to C20 passing), through
today's code where it runs and by hand where it does not (`overlap`), and ran
`validate`: every failing set matches the line's codes. Each recipe changes a value a
reader of the bed world can see. The bed world declares no `required`, `min` or `max`
and deletes no owner of a membership row in a recipe, so no recipe teaches R6, R7 or R8;
the contract-rule checker's own tests (Decision 6) cover them on synthetic emits.

Sprint 5's probe pinned what the lines leave open: `mutate-string-dirt` declares 3
defects, `mutate-out-of-domain` 4, `mutate-numeric-scale` 2 (`rate: 1.0` reaches both
rows of each table), and `shift-sim-time-swap` 2 `reordered_event` defects (one per moved
row, each C6). `mutate-resample` (seed 11, `rate: 1.0`, 7 defects) declares C6 on the
four series' anchors (p001 at 3·DAY; p002, t001 and t002 at 2·DAY), `contract-only` on
p001 at 1·DAY and 2·DAY (both drew `discharged`, an R2 repeat) and `none` on t001 at
1·DAY. Its pool is `history.value` across kinds, so the seed is pinned: another can give
a patient a team status, which no check reads.

- `hard-deleted-parents` loses its premise (C9 on a deleted pin, C10 through an author
  collection). It now teaches the three checks a hard delete trips in format 15, and why
  C9 does not.
- `clock-skew-and-collisions` loses its post-slice row. It now teaches the two
  contract-only clock defects. The C6 cases of `shift_sim_time` are taught by
  `shift-sim-time-swap`.

### The corrupt-config skill

The skill is rewritten for this doc's model. It keeps its run-iterate loop (exit 0 and a
`defects.json` that says what was meant) and its recipe-first stance. It changes:

- its recipe pointers become the bed-world recipes above;
- the impact section reads Decision 7's vocabulary, with the contract-rule table, and
  explains `contract-only` against `none` by example (`clock-skew-and-collisions`
  against `phantom-ghost-records`);
- a new section on engine kinds and engine-written columns carries the table of what
  each defect declares;
- it lists the operation models, all twelve (the current skill names seven);
- it teaches structural breaks as declared defects: a drift of an engine-written column
  declares C12, and an export of the result runs with
  `column-absent-from-corrupted-bundle` notices where a config names a vanished column
  (author or engine-written), because `corrupt` marks the bundle it writes;
- it explains the self-check error: a `CorruptError` naming an undeclared code is a forge
  defect to report, not a config to change.

### Forward constraints settled

| Constraint | Raised in | Settled by |
|---|---|---|
| The `prop__<kind>_type` drift exclusion | corrupters | Decision 17: deleted |
| Operations and the manifest over the registries, `engine__` names and C17 to C20; C12 in `ImpactCode` | corrupters | Decisions 4, 7, 9, 13; C12 by Decision 10 |
| The `history_series` fixture | corrupters | Decision 20 |
| Identity columns outside corruption | corrupters | Decision 12 |
| The row-state-events fold squares a duplicated row | corrupters | Decision 19 |
| `row_census` copied unchanged | corrupters | Decision 18 |
| Conformance does not detect four defects, and accepts a second fixed table | corrupters | Decision 8 |
| The manifest names membership tables by pattern | corrupters | Decision 13 |
| The corrupt recipes inherit the bed world | corrupters | Decisions 21, 22 |
| How many events a repeated records row yields depends on the projection | streaming, § Bounded reading | Decision 19: n·(1 + U + D) in every projection. The stream's conditional repeat tail stays: conflicting copies still need it to order their events by value |

The streaming constraint on membership join order names the queue-state export (stage 5)
and stays with it.

### The cut and the real-emit check

**Decision 23: five sprints.**

| # | Sprint | Contents | Gate |
|---|---|---|---|
| 1 | `corrupt-at-scale` | the identical-output goldens first; the reader's `connect_configured`; the working connection; positional units; the batched oracles for today's C6, C11, C13 and C16 mirrors; the ratio test and the settings test | full `make check` (it changes the reader) |
| 2 | `defect-model-v2` | the reader's C18 run cast (Decision 26) first, before the self-check; manifest version 2; the vocabulary; the resolver with every check oracle and the contract-rule oracle (R1 to R8); the self-check; the widened agreement harness; `null_cells`, `mutate_cells`, `duplicate_rows`, `delete_rows`, `insert_rows` and `schema_drift` onto drafts (Decisions 14, 15, 17, and Decision 10 as control rules); `row_census`; each of those operations' `_helpers` files and ledgered tests | area suites per phase; full `make check` at the end |
| 3 | `references-timelines-intervals` | `dangle_reference` and `mispoint_reference` with any-kind references, and Decision 11's eligibility predicates and `null_cells`' three-column write; `freeze_series`, `drop_events` and `shift_sim_time` onto drafts; `distort_intervals` (Decision 16); the identity invariant's negative tests; `history_series` without its post-slice row; `membership_intervals` and `oncall` retired; the remaining `_helpers` files and the `cli` and `integration` entries | area suites per phase; full `make check` at the end |
| 4 | `structural-breaks-downstream` | the writer's `forge_corruption` entry and the reader's `Sidecar.forge_corruption`; dimensional, source, streaming and base resolving a column a marked bundle lacks per Decision 25 with the notice, the per-column-map row and the omitted-output cascade included; tests on the spanning fixture's four drifts and an author-column drift (each mode's clean-world config and its own `init` proposal), an incremental drip equal to its one-shot, and the same configs on the unmarked copies raising as today | full `make check` (it changes the reader and four exporters) |
| 5 | `fold-bed-world-recipes` | the fold (Decision 19, the repeated-rows ordinal) and source's ordinal-partitioned event log (Decision 27), identical-output tests on conformant emits first; the bed world's extensions with the named expectation changes; the 27 recipes and their expectations; the skill; the real-emit kit, self-tested on synthetic emits | full `make check` (the fold and the bed world are shared surfaces) |

The cut (`docs/sprints/corrupters-over-declared-types-cut.md`) keeps this order and
moves four things, each a cut decision: the `cli` and `integration` entries clear in
sprint 1 (they pass on today's code once re-pointed); sprint 2 moves all twelve
operations to drafts, since one return protocol cannot be half-moved without an
adapter, so sprint 3 keeps only the reference, timeline and interval semantics; `row_census`
moves to sprint 4 with the writer's marker; sprint 1 measures its own operations on
security-logs once. The cut's claim and ledger tables supersede this table's and the
claims-by-sprint table's allocation.

Sprint 1 has no dependency on the vocabulary, so it can start as soon as the doc is
accepted. Sprint 4 depends only on sprint 2 (C12 is declarable there). It could run
before sprint 3.

Estimate: about 22.5 cut hours: 17.5 for sprints 1 to 3 and 5, and 5 for sprint 4.
Sprints 1 to 3 and 5 carry the source event log's ordinal pairing (0.75, Decision 27),
the C18 run cast with its retype tests (0.5, Decision 26) and R8 (0.25). The 5 hours
of sprint 4 are the writer's marker and the reader accessor 0.5, dimensional 1.5 (the
type-1 fallback and the omitted-table cascade included), streaming 1, source 0.75 (log
sources included), base 0.5 (its `rename` and `descriptions` maps), and the fixtures and
incremental test 0.75. On the calibration the triage recorded (0.62 to 0.89), that is
about 14 to 20 sprint hours.

**Decision 24: the real-emit check.** It runs once, after sprint 5 and before the doc fold,
on composite `5f64ab82`'s emits in `~/.cache/forge-control/emits/5f64ab82/` (security-logs
and nhs). Every run goes through `~/.claude/handoffs/control2/gate --exclusive`, at the
default thread cap and the 3 GiB memory-limit default, with THP recorded beside each
figure. Every script of the kit first runs on a synthetic emit of the same shape, with a
mutant its assertions kill.

The check writes one corrupt config per world, at realistic amounts (about 1 %), covering
every operation family:

| World | Operations (target) |
|---|---|
| security-logs | `null_cells` on `records__host.prop__state__dispatch` (engine-written state); `mutate_cells` `out_of_domain` on a `records__host` lifecycle state column and `typo` on an author VARCHAR of `records__account`; `mutate_cells` `scale` on `membership__host__roles__bound.elem__run`; `duplicate_rows` on `records__host` (count 12: C9 on pinned hosts, C17 through `account.prop__owner`, C19 on generated hosts) and on `records__engine__decision` (rate 0.01); `delete_rows` on `records__account` (count 3) and on `membership__host__roles__bound` (rate 0.01, C20); `insert_rows` on `records__host` (count 5, generated donors: C19); `schema_drift` retype of `records__host.prop__run__dispatch` to `DOUBLE`, and, in a second config of its own, a rename of `records__host.prop__state__dispatch`, a drop of `records__host.prop__entered__dispatch` (C12, with C11, C13 and C18 as the oracles find) and a drop of an author column that the earlier docs' security-logs dimensional or source config names (the kit names it from those configs); `dangle_reference` on `records__account.prop__owner` and on the any-kind `records__engine__decision.prop__subject`; `mispoint_reference` on `records__engine__decision.prop__subject`; `drop_events` on `history` at `rate: 0.01`; `freeze_series` on `state__dispatch` series; `shift_sim_time` `offset` and `collide`; `distort_intervals` in all three modes on `membership__host__roles__bound` |
| nhs | `mutate_cells` `scale` on `records__consultant.prop__capacity__units`; `dangle_reference` and `mispoint_reference` on `records__consultant.prop__capacity__queue`; `duplicate_rows` on `records__engine__queue` (count 1, C17 from every consultant on it); `null_cells` and `dangle_reference` on `membership__consultant__capacity__holders`' member pair; `delete_rows` on those holders (rate 0.01); `distort_intervals` in all three modes on those holders; `mispoint_reference` on the any-kind `records__engine__booking.prop__subject`; `insert_rows` on `records__patient` (`arrives` donors: C19, C13); `mutate_cells` on `history.value` of a `patient` lifecycle state (C18); `drop_events` and `freeze_series` on `patient` lifecycle series |

The probe pass checked each target against the two emits (read-only) and adjusts the
table:

- **C9 does not ride on the draw.** All 17 pinned hosts are listed-origin, and a
  12-host draw misses every one of them 14.8 % of the time (the triage's seed 7 did).
  The security-logs config adds a second `duplicate_rows` of one pinned host by `where`
  on its `record_id`.
- `insert_rows` on `records__host` declares C13 beside C19 (`host` has tracked
  properties, Decision 15); `mispoint_reference` on `engine__decision.prop__subject` may
  declare C18 when the new subject's run is lower than the decision's.
- **`overlap` injects nothing on nhs.** Each consultant-holder row carries its own
  `elem__granted_at`, equal to its `joined_sim_time`, so even with Decision 16 every
  member timeline is one row. nhs keeps `gap` and `left_before_join`; `overlap` is
  observed on security-logs' `roles__bound` (273 multi-row timelines).
- **No waiter outcome is observable on a real emit.** nhs has no waiters at the pin and
  security-logs has no queue, so the waiter lines (an `elem__eligible` typo, an
  out-of-domain `prop__serves`, claim 53's second half, C18 on waiter rows) are decided
  on the conformance spanning fixture only.
- Item 7's D is 0 for every host (no host is deactivated), so the D term is decided on
  the bed world (`admission` `a002`), not here.

The check must show:

1. Every corrupt run exits 0, so the self-check passed: every failing check, structural
   or semantic, is declared, and no structural check other than a declared C3 or C12
   fails.
2. On each world, every code the manifest declares fails in `validate`. The config
   composes no healing operations, so the expected relation is equality, and any
   difference is listed and explained.
3. Every `contract-only` defect breaks its rule, confirmed by the kit's own contract-rule
   script, which is independent of the corrupter's oracle. Every `none` defect breaks no
   rule.
4. A repeat run gives byte-identical `base.json` and `defects.json`, and `run.duckdb`
   content identical in canonical order.
5. The output's `row_census` equals the written row counts and series counts.
6. Corrupt-then-source: `init --mode source` on each corrupted emit and an export of the
   unedited proposal exit 0.
7. A stream of the corrupted security-logs `host` kind, under `properties: [name]` and
   under `properties: []`, carries exactly n·(1 + U + D) events for each duplicated host
   and the clean emit's events for every other host, in both projections.
8. Each corrupt run on security-logs finishes within 120 s, and on nhs within 120 s.
9. Every run of the check (corrupt, `validate`, `init`, export, stream) peaks under
   4 GiB.
10. Every one of the twelve operations injected at least one defect. Among the targets
    are an engine kind's records table, an engine-written column, an engine-written
    membership table and an any-kind reference.
11. On the structurally broken security-logs emit (the second config), `validate` fails
    C12 and the manifest declares it, and `base.json` carries one `forge_corruption`
    entry whose fingerprint equals `defects.json`'s. The dimensional, source and
    streaming configs of the earlier docs' security-logs real-emit checks, written for
    the clean emit, export with exit 0 and one `column-absent-from-corrupted-bundle`
    notice per named vanished column, the author column included. Base exports the
    renamed column verbatim, and its own config's `rename` entry for the renamed
    `prop__state__dispatch` is dropped with the notice (Decision 25's per-column-map
    row). Each run peaks under 4 GiB.
12. After the fold change (Decision 19), a stream of `host` (`[name]`) and
    `engine__decision` (`[decision_type, context]`) and the `source.yaml` export (its
    event log included), on the clean emit, peak under 4 GiB and take no more than 1.2
    times the wall time of the same commands on the tree before sprint 5, run in the
    same check (no earlier streaming wall time survives, only peaks). The probe pass
    measured 1.00 and 1.05 times with the repeated-rows ordinal (Decision 19's table).

**The probe pass** (after review round 1; report `docs/sprints/doc6-probe.md`) ran:

- set-based resolution for `drop_events` and `delete_rows`: identity on the synthetic
  fixtures and on security-logs' count-50 config, and the 1 % `drop_events` in 8.0 s
  (§ Corrupt at scale);
- the fold at row grain on a duplicated, a conflicting and a tied bed world, in every
  stream projection and the event log, each twice (deterministic); its cost on clean
  security-logs (Decision 19), and the event-log pairing that led to Decision 27;
- `validate` on each operation's defect over records, `history`, membership and engine
  kinds, which found Decision 26 and R8;
- the census derivation: on clean security-logs it equals the producer's own
  `row_census`; on the corrupted outputs the copied block is stale;
- every shipped non-corrupt recipe over a marked bed world with `patient.prop__name`
  and `bed.prop__capacity__units` dropped: 18 of 59 raise today, at an output column
  list (dimensional `columns`, source `columns`, a stream's `properties`); base raises on
  a `rename` of a dropped column, which Decision 25's per-column-map row now covers.
  The marker leaves `validate`'s verdict unchanged.

## Configuration

The `CorruptConfig` grammar does not change. What an author can now target, and what
`defects.json` then says:

```yaml
seed: 11
operations:
  # An engine kind's records table: a selector reaches it like any other.
  - kind: duplicate_rows
    name: duplicate_a_queue
    target:
      table: records__engine__queue
      where: { record_id: q002 }
    amount: { count: 1 }

  # An engine-written, tracked reference on a type.
  - kind: dangle_reference
    name: lose_the_beds_queue
    target:
      table: records__bed
      columns: [prop__capacity__queue]
    amount: { rate: 0.5 }

  # An engine-written column renamed: a declared structural break.
  - kind: schema_drift
    name: units_renamed
    target: { table: records__team }
    rename_to: { prop__capacity__units: prop__unit_count }
```

Its manifest entries (abridged; the rename's set was measured by the probe pass on the bed
world: a rename of the always-tracked `capacity__units` also loses each record's genesis
row under the new name, so C13 joins the drop's C11 and C12):

```json
{"class": "duplicate_row", "impact": ["C17"],
 "location": {"kind": "row", "table": "records__engine__queue",
              "row": {"category": "records",
                      "keys": [["fork_path", "/"], ["record_id", "q002"]]}}}
{"class": "dangling_reference", "impact": ["C6", "C17"],
 "location": {"kind": "cell", "table": "records__bed", "column": "prop__capacity__queue", "...": "..."}}
{"class": "column_rename", "impact": ["C11", "C12", "C13"],
 "location": {"kind": "column", "table": "records__team", "column": "prop__unit_count"}}
```

A membership locator in version 2:

```json
{"kind": "row", "table": "membership__team__capacity__holders",
 "row": {"category": "membership",
         "keys": [["fork_path", "/"], ["record_id", "t002"], ["join_index", "1"]]}}
```

Export configs do not change. On a bundle `corrupt` wrote (a non-empty `forge_corruption`
member), a column an export config names and the bundle lacks gives a notice instead of
an error (Decision 25); on any other bundle the config is held to its columns as today.

| Config the doc refuses that today's code accepts | Error |
|---|---|
| `mutate_cells`, `duplicate_rows` `jitter` or `mutation`, `insert_rows` resample, or `schema_drift` naming an any-kind reference column (Decision 11) | `CorruptValidationError` from the class's rule, naming the column as a reference |

## Interface Contracts

### Reader

```python
def connect_configured(database: str) -> "duckdb.DuckDBPyConnection":
    """Open a DuckDB database under the reader's three resource settings.

    The same thread cap, memory limit and spill directory `open_emit` applies to the
    emit connection, read from the same environment variables with the same defaults
    and the same refusals. The connection spills into its own subdirectory of the
    process spill directory, created on open, so two configured connections in one
    process never share spill files. No setting changes what a statement returns.

    Args:
        database: ":memory:" for an in-memory instance, or the path of a database file
            to create or open read-write.

    Returns:
        An open connection with `threads`, `memory_limit` and `temp_directory` set.

    Raises:
        RuntimeEnvironmentError: An environment variable carries a value `open_emit`
            would refuse.
        ExportRuntimeError: The database file cannot be created or opened.
    """
```

```python
@dataclass(frozen=True)
class CorruptionMark:
    """One corrupt run that produced this bundle, as base.json's forge_corruption records it."""

    code_version: str
    config_fingerprint: str
    """Equal to that run's defects.json config_fingerprint."""


class Sidecar:
    @property
    def forge_corruption(self) -> tuple[CorruptionMark, ...]:
        """The bundle's forge_corruption entries, oldest first; empty when the member is
        absent. A bundle is marked when this is non-empty.

        Raises:
            SidecarStructureError: The member is present but is not a list of objects each
                carrying a string code_version and a string config_fingerprint.
        """
```

`column-absent-from-corrupted-bundle` joins the notice vocabulary (Decision 25's text).
Dimensional, source, streaming and base config validation reads `Sidecar.forge_corruption`
before raising a missing-column error. On a marked bundle the name resolves per Decision
25's table; on an unmarked bundle every missing name raises as today.

### Corrupter runtime types

```python
@dataclass
class CorruptState:
    """The working set threaded through the ordered operations."""

    tables: dict[str, "WorkingTable"]
    """Every source table by name, as Arrow; operations replace the entries they touch."""
    connection: "duckdb.DuckDBPyConnection"  # field(init=False)
    """The run's one working connection, opened by the state on construction
    (connect_configured(":memory:")) and closed by its close(); every DuckDB
    statement of the run, selection to impact, executes here."""
    deleted_record_ids: dict[str, set[str]]
    """Tombstones, as today."""
    # Today's record-index high-water marks and mint_record_index, which insert_rows
    # needs, are unchanged and omitted here.


@dataclass(frozen=True)
class CellAct:
    """A value written into an existing row's cell (an edge's co-writes are separate acts)."""

    table: str
    row: "Mapping[str, object]"
    """The row's full content after the write."""
    column: str
    before: object
    after: object


@dataclass(frozen=True)
class RowAddedAct:
    """A row added by copying (duplicate_rows) or cloning (insert_rows)."""

    table: str
    row: "Mapping[str, object]"
    transformed: tuple[str, ...]
    """The columns this act transformed in the new row (jitter, mutation, resample,
    a phantom's fresh record_id and record_index); empty for an exact copy."""


@dataclass(frozen=True)
class RowRemovedAct:
    """A row removed (delete_rows, drop_events, freeze_series)."""

    table: str
    row: "Mapping[str, object]"
    """The removed row's content in the operation-start state."""


@dataclass(frozen=True)
class ColumnAct:
    """A column renamed, retyped or dropped (schema_drift)."""

    table: str
    change: Literal["rename", "retype", "drop"]
    column_before: str
    column_after: str | None
    """The column's name after the change; None for a drop."""


DefectAct = CellAct | RowAddedAct | RowRemovedAct | ColumnAct


@dataclass(frozen=True)
class DefectDraft:
    """One defect as an operation reports it, before its impact is resolved."""

    defect_class: str
    rule: str
    location: "Locator"
    acts: tuple[DefectAct, ...]
    """Non-empty: every act this one defect performed."""


@dataclass(frozen=True)
class AppliedOperation:
    """What one operation's apply returns to the engine."""

    kind: str
    tables: tuple[str, ...]
    units_selected: int
    units_affected: int
    drafts: tuple[DefectDraft, ...]
    before: "Mapping[str, pyarrow.Table]"
    """The operation-start content of every table the operation replaced."""
```

`OperationOutcome` and `CorruptReport` keep their fields; an outcome's `defects` are the
resolved `DefectRecord`s.

### Corrupter functions

```python
class Corrupter(Protocol):
    def apply(
        self,
        state: CorruptState,
        operation: "CorruptOperation",
        rule: str,
        rng: "random.Random",
        fork_path: str,
        sidecar: "Sidecar",
    ) -> AppliedOperation:
        """Select, draw and rewrite as today; report each injected defect as a draft.

        Args:
            state: The working set; the operation replaces the tables it touches.
            operation: The parsed operation.
            rule: The operation's rule label.
            rng: The operation's RNG sub-stream.
            fork_path: The sole branch.
            sidecar: The source sidecar.

        Returns:
            The applied operation, with one draft per defect and the operation-start
            content of every replaced table.

        Raises:
            CorruptValidationError: An apply-time cast fails (retype, sentinel).
        """


@dataclass(frozen=True)
class ResolutionScope:
    """Everything one operation's impact resolution reads."""

    before: "Mapping[str, pyarrow.Table]"
    state: CorruptState
    drafts: tuple[DefectDraft, ...]
    sidecar: "Sidecar"
    fork_path: str
    slice_at: int


class CheckOracle(Protocol):
    code: "CheckCode"
    """One of C3, C6, C7, C9, C10, C11, C12, C13, C16, C17, C18, C19, C20. The C3 and
    C12 oracles read the sidecar the writer will write; their subject is a table entry
    and their read set its column list (Decision 10)."""

    def declaring_drafts(self, scope: ResolutionScope) -> frozenset[int]:
        """The drafts that declare this check.

        Finds every subject of the check that the drafts' acts can reach and that fails
        on the post-operation state, then returns the index of each draft that
        participates in one (§ The impact model). Mirrors forge's validate for this
        check: the same predicate, gates, skips and duplicate handling. Issues a fixed
        number of statements on scope.state.connection, independent of len(drafts).

        Args:
            scope: The operation's resolution scope.

        Returns:
            Indices into scope.drafts.
        """


def contract_rule_drafts(scope: ResolutionScope, candidates: frozenset[int]) -> frozenset[int]:
    """The candidate drafts that break a contract rule (R1 to R8).

    Args:
        scope: The operation's resolution scope.
        candidates: The drafts no check oracle declared.

    Returns:
        The subset of candidates whose acts participate in a broken rule's subject on
        the post-operation state; the rest of the candidates declare `none`.
    """


def resolve_impacts(scope: ResolutionScope) -> tuple["DefectRecord", ...]:
    """Turn one operation's drafts into defect records.

    Runs every check oracle, gives each draft the sorted set of codes whose oracle
    returned it, and gives each draft no oracle returned `contract-only` or `none` by
    contract_rule_drafts.

    Args:
        scope: The operation's resolution scope.

    Returns:
        One DefectRecord per draft, in draft order.
    """


def check_output_against_manifest(out_dir: "Path", manifest: "DefectManifest") -> None:
    """The self-check: validate the written emit against the manifest's declarations.

    Opens out_dir through open_emit, runs validate, and compares.

    Args:
        out_dir: The directory holding the written run.duckdb and base.json.
        manifest: The assembled manifest, not yet written.

    Raises:
        CorruptError: A check, structural or semantic, fails and no defect declares its
            code; the message names each such code and says it is a forge defect.
    """
```

`corrupt_emit` keeps its signature. Its order becomes:

1. guard the branch, gate the source, validate the config, check `out_dir`;
2. materialise, and open the working connection;
3. apply each operation and resolve its impact;
4. apply the erasure guard and write the base emit;
5. build the manifest;
6. run the self-check;
7. write `defects.json`.

### Manifest

```python
CheckCode = Literal[
    "C3", "C6", "C7", "C9", "C10", "C11", "C12", "C13", "C16",
    "C17", "C18", "C19", "C20",
]
"""A check an operation can break: what an oracle declares (never a sentinel)."""

Sentinel = Literal["contract-only", "none"]

ImpactCode = CheckCode | Sentinel

DEFECT_MANIFEST_VERSION = 2

# RowRef.keys per category
#   records    -> (fork_path, record_id)
#   history    -> (fork_path, kind, record_id, property, sim_time)
#   membership -> (fork_path, record_id, join_index)


def normalize_impact(v: object) -> tuple[ImpactCode, ...]:
    """Validate and canonicalise an impact set.

    Args:
        v: The declared codes.

    Returns:
        Check codes sorted by number and de-duplicated, or a one-element sentinel tuple.

    Raises:
        ValueError: v is empty; mixes a sentinel with a check code; or holds both
            sentinels.
    """


def build_defect_manifest(
    *,
    source: DefectSource,
    config_fingerprint: str,
    code_version: str,
    records: "Sequence[DefectRecord]",
    tables: "Mapping[str, RowCategory]",
) -> DefectManifest:
    """Canonicalise, assign ids and count, as today.

    Args:
        source: The input emit's identity.
        config_fingerprint: The config fingerprint.
        code_version: The package version.
        records: Every operation's resolved records.
        tables: The source sidecar's table names, each with its RowRef category
            (records, membership, or history for the fixed table).

    Returns:
        The manifest, at DEFECT_MANIFEST_VERSION.

    Raises:
        CorruptError: A locator names a table absent from `tables`
            (KnownLocatorTable), or a RowRef's category differs from its table's
            (RowRefCategoryMatchesTable).
    """
```

### Base-emit writer

```python
def write_base_emit(
    state: CorruptState,
    source_sidecar_raw: "Mapping[str, object]",
    out_dir: "Path",
    marks: "tuple[CorruptionMark, ...]",
    census_branch: str | None,
) -> None:
    """Write run.duckdb and base.json from the final working set, as today, with the
    output database opened through connect_configured, with `forge_corruption` written
    as `marks` in order (the caller passes the source's marks, read through
    Sidecar.forge_corruption, followed by this run's), and with row_census recomputed
    from the database just written when census_branch is not None (absent otherwise).
    Every other top-level member is copied verbatim.

    Args:
        state: The final working set.
        source_sidecar_raw: The source sidecar's raw mapping.
        out_dir: The output directory.
        marks: Every corrupt run that produced the output, oldest first; non-empty.
        census_branch: The sole branch's fork_path when the source carries a
            row_census; None when it carries none.

    Raises:
        ExportRuntimeError: Opening or writing the output fails.
    """
```

The census is counted from the written `run.duckdb` (each table's written rows; per
`(kind, property)` the written `history` rows and distinct `record_id`s), so it describes the
file it sits in; it is the writer's private step, not a public function (sprint 4 decision 7:
the engine reads the source's marks through the accessor, so a malformed member refuses before
any work, and the writer stays a serializer).


### Config eligibility predicates

```python
def is_reference_column(col: "ColumnSpec") -> bool:
    """ReferenceColumns: a membership member__<f>__id, or a records prop__ column whose
    entry carries references or references_kind_column."""

```

Every payload predicate (`is_mutable_column`, `is_jitter_eligible`, the conflict, insert
and resample classes, drift eligibility) excludes a column for which `is_reference_column`
holds.

### Derivations

```python
def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
) -> str:
    """As today, with Decision 19's event rule: one `c` and at most one `d` per records
    row, one `u` per records row per change instant, each event's current-value
    after-image from its own row (matched on record_id and the row ordinal).

    Args:
        with_row_ordinal: Required, as `ordered` is. True appends one column,
            `row_ordinal` (BIGINT): 1 for a row whose record_id is unique on the
            branch, else the row's 1-based rank among its record_id's rows by full
            content (sidecar column order, ascending, NULLS FIRST). False returns
            today's columns. Only source's records arm passes True (Decision 27).
    """
```

Every other caller passes `with_row_ordinal=False` and reads the columns it reads today.

## Validation Rules

### Parse-time (Pydantic)

Unchanged.

### Business rules (`validate_corrupt_config`)

| Rule | Checks (changes in bold) |
|---|---|
| `ReferenceColumns` | `dangle_reference` / `mispoint_reference` target a member id, a fixed records reference, **or an any-kind records reference** |
| `NullableColumns` | unchanged; **nulling an any-kind reference writes its three columns** |
| `MutableColumns` | as today, **excluding any-kind references** |
| `JitterColumnsNumeric` | as today, **excluding any-kind references** |
| `ConflictMutableColumns` | as today, **excluding any-kind references** |
| `PhantomResampleColumns` | as today, **excluding any-kind references** |
| `DriftColumnsNonStructural` | a records non-reference `prop__*` (**fixed or any-kind references excluded; no `prop__<kind>_type` exclusion; engine-written and `ids_of_kind_in`-named columns eligible, Decision 10**) or a membership `elem__*` |
| every other rule | unchanged |

Error text names the operation index, the table and the column, as today.

### Manifest build rules

| Rule | Checks |
|---|---|
| `CanonicalOrder` | unchanged |
| `UniqueDefectId` | unchanged |
| `KnownLocatorTable` | (replaces `WellFormedTableName`) the locator's table is a table of the source sidecar |
| `RowRefCategoryMatchesTable` | the RowRef's category equals the table's sidecar category |
| `NoExistenceRequirement` | unchanged (a removed row or dropped column is named by its source coordinate) |

### Runtime rule

| Rule | Checks | Error |
|---|---|---|
| `ManifestCoversValidate` (Decision 5) | on the written output, every failing check, structural or semantic, is declared | `CorruptError: corrupted emit fails <codes> but defects.json would not declare them; this is a forge defect (run.duckdb and base.json were written to <out_dir>, defects.json was not)` |

## Abilities this doc removes

1. **C9 on a deleted pinned record.** Plan section 1 already removes it: format 15's C9
   does not fail there.
2. **Value operations on any-kind reference columns** (`mutate_cells`, jitter, conflict
   mutation, resample, `schema_drift`), by the owner's ruling on Decision 11. Every use
   today splits a three-column edge (pair atomicity). Breaking such a reference stays
   possible through `null_cells`, `dangle_reference` and `mispoint_reference`. Value dirt
   on reference ids (a typo'd foreign key), for every reference, is deferred to its own
   design after Doc 6: part 2 of vault finding
   `corrupters-break-conformance-on-purpose-structural-breaks-declared-and-exported-best-effort-and-typo-d-reference-ids-need-their-own-design`.
3. **The `beyond-c1-c12` sentinel**, replaced by `contract-only` and `none`. A consumer
   reading version 2 gets a finer answer, not a missing one.
4. **Membership locators by `joined_sim_time`**, replaced by `join_index`. Exact rather
   than coarse.

No ability of `schema_drift` is removed: by the owner's ruling on Decision 10, rename and
drop of engine-written and `ids_of_kind_in`-named columns stay, now declared.

Test-only: the `membership_intervals` fixture and the `oncall` type.

## Forward constraints introduced

- **The corrupter's working set is Arrow.** It holds every table in memory as Arrow:
  391 MB on security-logs. *Retirement trigger:* a published emit whose Arrow working set
  passes 1.5 GiB, which reopens Decision 2.
- **The export writers open DuckDB outside the reader's settings.** `writers/duckdb.py`
  and `writers/relation.py` connect without the thread cap, memory limit or spill
  directory, and so do `incremental/cursor.py` and `compare/`. That is pre-existing, outside this doc's subsystems, and unmeasured as a
  cost (the export real-emit checks put the peak in the compile, not the write).
  *Retirement trigger:* the next design that changes the writers adopts
  `connect_configured`.
- **Reference ids cannot be dirtied.** No operation writes a wrong-but-plausible value
  into a reference id (a typo'd foreign key): `dangle_reference` writes a sentinel,
  `mispoint_reference` a real donor, and value operations are refused on every reference
  (Decision 11). *Retirement trigger:* the design the owner filed as part 2 of vault finding
  `corrupters-break-conformance-on-purpose-structural-breaks-declared-and-exported-best-effort-and-typo-d-reference-ids-need-their-own-design`.
- **Playback over a marked bundle.** On a bundle carrying `forge_corruption`, a playback
  selection that names a column the bundle lacks follows Decision 25's rule: omitted
  from what it returns, no match in a predicate, one
  `column-absent-from-corrupted-bundle` notice, never a raise. Part 1 of
  vault finding `corrupters-break-conformance-on-purpose-structural-breaks-declared-and-exported-best-effort-and-typo-d-reference-ids-need-their-own-design`.
  Two playback paths already follow it from sprint 4 on, through shared code: shaped
  playback (dimensional validation) and the `stream` CLI (the streaming eager pass, reached
  through `playback/stream.py`). Playback's own selections stay Doc 7's.
  *Retirement trigger:* Doc 7 (playback), which ports playback's selection surface.
- **Playback's order among a record's copies.** Playback reads the row-state-events
  fold in its own order, which ties a duplicated record's copies (Decision 19). Its
  event order must be total on a conflicting copy, as the stream's repeat tail and
  source's ordinal (Decision 27) make theirs; and if playback pairs a record's
  consecutive events (a change payload), it partitions by the row ordinal
  (`with_row_ordinal=True`), as source's event log does. *Retirement trigger:* Doc 7
  (playback).
- **Composite's C3 accepts a second fixed table.** The contract text says `history` is
  "exactly one" fixed table, and C3 does not check it. Forge mirrors the procedure, so
  this is composite's, recorded for its next format. *Retirement trigger:* a re-vendor
  whose C3 checks it.

## Text for the fold

At control's request (Decision 10's ruling), this lists the text that says a corrupted emit
stays structurally conformant, or that corrupters break only semantic checks, for the fold
to restate as "every break, structural or semantic, is declared". CLAUDE.md is not edited
by this doc.

| Where | Text |
|---|---|
| `CLAUDE.md`, principle 3, the corrupters bullet | "they intentionally break **semantic** conformance (C6/C7) … while preserving **structural** conformance (C1–C5)" |
| `CLAUDE.md`, DO NOT | "Only corrupters break conformance, and only C6/C7." |
| `docs/architecture/corrupters.md`, opening paragraph | "a structurally-conformant (C1–C5, C8, C12, C15 …) but semantically-broken … base emit" |
| `docs/architecture/corrupters.md`, the output layout | "`base.json`  # sidecar, C1–C5 conformant" |
| `docs/architecture/corrupters.md` § Boundary, Output | "a structurally-conformant base emit — any exporter can run on it downstream" |
| `docs/architecture/corrupters.md` § `distort_intervals` | "structural conformance holds by construction exactly as for every cell-rewriting operation" |
| `docs/architecture/corrupters.md` § What each operation breaks | "Every operation **preserves structural conformance** … and breaks only semantic conformance" |
| `docs/architecture/corrupters.md` § Locators, `RowRef`, and `impact` | "A corrupter preserves structural conformance (C1–C5, C8, C12, C15 …)" and `ImpactCode` "omits the structural codes it never declares" |
| `docs/architecture/corrupters.md` § Manifest / validate agreement invariant | "**structural preservation** (no structural code can fail)" |
| `docs/architecture/corrupters.md` § Invariants, 1 | "**Structural preservation.** Corrupt output … passes C2, C4, C5, C8, C15 …" |
| `docs/architecture/corrupters.md` § Validation Rules, the erasure guard | "where structural preservation cannot hold by construction" (still true of C8; restate as the one undeclarable break the guard prevents) |
| `docs/architecture/corrupters.md` § Related | "structural preserved, semantic broken" |
| `docs/architecture/corrupters.md` § Rationale, `distort_intervals`' cardinality | "Cardinality preservation keeps the operation in the cell-rewrite class, where structural preservation is free" |
| `docs/architecture/README.md`, the corrupter family item | "breaks semantic checks while preserving the structural ones (C1–C5, C8, C12, C15 and C13's structural clauses) by construction" |
| `docs/CAPABILITIES.md`, corrupters | "Break **semantic** conformance … while preserving **structural** conformance (C1–C5, C8, C12, C13's structural clauses, and C15); output stays base-shaped so any exporter can run downstream" |
| `docs/architecture/source.md`, `corrupt → source` | "corrupter output is structurally-conformant base shape (C1–C5, C8 preserved)" |
| `docs/architecture/playback.md`, totality, and invariant 6 | "every fold and every seam operation is a **total** function of structurally-conformant input"; "Every operation is total over structurally-conformant input" (with Decision 25 these hold over a declared C3 or C12 break too; Doc 7 restates them) |
| `docs/architecture/notices.md` § Semantics, "Errors vs notices" and "Severity" | "Anything knowable as wrong at validation time is an error, never a notice"; "a notice never changes output data, table sets, or the exit code" (on a marked bundle a column the config names and the bundle lacks is a notice instead of an error, and the policy, not the notice, may omit an output column, table or foreign key; restate both) |
| `docs/architecture/derivations.md`, the residents | "total over structurally-conformant input like the folds" (the folds read sidecar column lists, so they stay total over a declared C3 or C12 break) |
| `docs/examples/nhs/corrupt.yaml`, `docs/examples/retail/corrupt.yaml`, `docs/examples/ride-sharing-marketplace/corrupt.yaml`, header comments | "The output is a structurally-conformant base emit; compose it with any export config" (section 5's demo presets; restated when section 5 ports them) |
| `.claude/skills/corrupt-config/SKILL.md`, hard rules | "Structural conformance survives; semantic conformance is the point … If a config accidentally breaks C1–C5/C8, that is a bug" (rewritten in sprint 5 with the skill) |
| `docs/architecture/README.md`, the `corrupters.md` index row (line 42) and the `corrupters/` package row (line 70) | "the base-emit writer that regenerates a structurally-conformant `run.duckdb` + `base.json`"; "breaking semantic checks while preserving the structural ones (C1–C5, C8, C12, C15 and C13's structural clauses) by construction" |
| code docstrings the sprints restate with the code they touch (found by the probe pass) | `cli.py` (the `corrupt` handler: "structurally-conformant, semantically-broken"), `corrupters/__init__.py` (module docstring), `corrupters/engine.py` (`corrupt_emit`: "a structurally-conformant (C1-C5, C8) base emit"), `corrupters/manifest.py` (`ImpactCode`: "a corrupter preserves structural conformance (C1-C5, C8) by construction"), and the totality notes in `derivations/state_at.py`, `derivations/membership_state_at.py` and `derivations/truncated_tape.py` |

## Claims

Every rule above that a test or the real-emit check can decide.

**Scale (Decisions 2, 3)**

1. On the synthetic fixtures, for every golden config, sprint 1's `run.duckdb` content
   in canonical order, `base.json` and `defects.json` are byte-identical to the captured
   pre-change output.
2. On a synthetic emit with a 50,000-row `history`, `drop_events` at `count: 1000` takes
   less than four times the wall time of `count: 10`.
3. Every DuckDB instance a corrupt run opens reports the reader's `threads` and
   `memory_limit`, and spills into a subdirectory of the process spill directory; under
   `FABULEXA_FORGE_DUCKDB_THREADS=2` the working connection and the output connection
   report 2.
4. No operation materialises a Python object per pooled unit: with `count: 1`, each
   operation's Python allocation (tracemalloc peak, which excludes Arrow buffers) on a
   200,000-row population is less than 1.5 times its allocation on a 20,000-row one.
5. Each oracle issues the same number of statements for 1 draft and for 1,000 drafts of
   one operation over the same tables (on a synthetic emit with one tracked kind; the
   probe prototype issued 6 for both). The count may grow with the number of tables the
   drafts touch, never with the number of drafts.

**The impact model (Decisions 4, 5, 6)**

6. For each check oracle, on each of the conformance spanning fixture's named variants
   (`build_spanning_variant`) that fails that check and on the passing fixture itself, the oracle finds a failing subject exactly when
   `validate` fails the check.
7. On every recipe and agreement case, `validate`'s failing set, structural checks
   included, is contained in the manifest's declared codes. No structural check other
   than C3 and C12 ever fails.
8. On every curated recipe, the failing set equals the declared codes.
9. On the bed world, `freeze_series` of `p001`'s `status` with `cut: after_first`
   declares C6 on the removed 3·DAY anchor row only; the removed 2·DAY row declares
   `none`.
10. On the bed world, after `null_cells` on
    `membership__bed__capacity__holders.member__subject__id` (C7), an exact
    `duplicate_rows` of that row declares C20 and no C7.
11. A corrupt run whose resolver is made to omit one code (a test double that drops C17
    from one draft) exits with `CorruptError` naming C17, writes `run.duckdb` and
    `base.json`, and writes no `defects.json`.

**Vocabulary and gap rulings (Decisions 7, 8)**

12. `ImpactCode` holds exactly C3, C6, C7, C9, C10, C11, C12, C13, C16 to C20,
    `contract-only` and `none`; `normalize_impact` sorts `["C17", "C6", "C10"]` to `["C6", "C10", "C17"]` and
    rejects `["none", "C6"]` and `["none", "contract-only"]`.
13. On the bed world, a `collide` of `t001`'s `shift` at 3·DAY onto 1·DAY (C6's
    `value DESC` reads `night`, the records value) declares `contract-only`, and
    `validate` passes C6 and C13.
14. On the bed world, an `offset` of `p001`'s `status` at 2·DAY (not the anchor) by +2
    days, past `slice_at`, declares `contract-only`.
15. On the bed world, an exact `duplicate_rows` copy of `admission` `a001` (unpinned,
    unreferenced, listed) declares `contract-only`; an exact copy of the
    `membership__bed__capacity__holders` row declares C20.
16. `null_cells` on the bed world's `patient.prop__name` (untracked, not `required`)
    declares `none`; on a synthetic emit whose author column declares `required: true`,
    the same operation declares `contract-only`.
17. No `distort_intervals` mode writes a row whose `left_sim_time` equals its
    `joined_sim_time`: on each of Decision 20's unit-test emits and the bed world's
    three membership tables, in each mode, every rewritten row has `left_sim_time` >
    `joined_sim_time`.
18. On a two-row owner (`join_index` 0 and 1), `delete_rows` of the `join_index` 1 row
    declares `none`; of the `join_index` 0 row, C20.

**Engine kinds and engine-written columns (Decisions 9, 10)**

19. `category: records` resolves `records__engine__queue` on the bed world;
    `record_kind: engine__queue` resolves `records__engine__queue` and
    `membership__engine__queue__waiters`.
20. Each line of the engine-written impact table holds: the lifecycle, parent-link,
    decision, queue and waiter lines on the conformance spanning fixture
    (`tests/reader/_fixtures_build.build_spanning`, whose waiters carry `elem__eligible`
    with `ids_of_kind_in: prop__serves`), the capacity lines on the bed world. The parent
    link's mispoint C19 branch (a new link that collides inside its origin group) is
    decided on a small unit-test emit: the spanning fixture's one linked row has no donor
    that collides, so it decides only the `none` branch.
21. On the dimensional spanning fixture (`tests/_support/spanning.py`), each of
    Decision 10's four type drifts declares exactly the codes the table lists, and the
    self-check passes. On the conformance spanning fixture, a rename of
    `engine__queue`'s `prop__serves` declares C3 and no C17, and `validate` reports C17
    skipped there. A parent link stays drift-ineligible (it is a reference).
22. `schema_drift` `retype_to: DOUBLE` on the bed world's `prop__capacity__units`
    succeeds, declares C6, and the output passes C12. On every drift of claim 21 and
    this retype, C1, C2, C4, C5, C8, C13's structural clauses and C15 pass.

**Any-kind references and identity (Decisions 11, 12)**

23. `null_cells` on `records__engine__decision.prop__subject` (conformance spanning
    fixture) writes `prop__subject`, `ref_kind__subject` and `ref_index__subject` NULL
    in one defect; C7 passes, C18 fails, and the defect declares C18.
24. `dangle_reference` on it keeps `ref_kind__subject`, writes `__dangling__<n>` and
    `-(n+1)`, and declares C17.
25. `mispoint_reference` on it draws its donor from the records table of the row's own
    `ref_kind__subject`, and C17 passes.
26. `mutate_cells`, jitter, conflict mutation, phantom resample and `schema_drift` on an
    any-kind reference are refused at validate time.
27. Every identity column (`fork_path`, `record_id`, `record_index`, `origin`,
    `origin_number`, `ref_kind__*`, `ref_index__*`, `join_index`) is refused by every
    column class that writes, one negative test each.

**Manifest version 2 (Decision 13)**

28. A corruption of `membership__bed__capacity__holders` and of
    `records__engine__decision` writes its manifest; `KnownLocatorTable` refuses a
    locator naming a table absent from the sidecar.
29. A membership locator's keys are `fork_path`, `record_id`, `join_index`; after
    `left_before_join` the locator's keys equal the row's pre-operation keys.
30. `defect_manifest_version` is 2, and the checked-in schema equals the regenerated one.

**Operation changes (Decisions 14, 15, 16, 17)**

31. `delete_rows` of a pinned record never declares C9; a `duplicate_rows` copy of a
    pinned record declares C9 in each of its three modes.
32. `insert_rows` on a type whose donor is `generated`, `arrives` or `made_by` clones
    `origin` and `origin_number` and declares C19 (the dimensional spanning fixture's
    `order` and `parcel`); on a listed donor (the bed world's `staff`) it declares no C19.
33. A member timeline ignores `join_index`: on a unit-test emit with two holds of one
    member and claim under one owner (the shape Decision 21 gives `t002`; sprint 3 runs
    before the bed world is extended), the two rows form one timeline and one `overlap`
    pair; sprint 5 repeats it on the bed world.
34. On a unit-test emit with an owner's rows at `join_index` 0 and 1, `left_before_join`
    on row 0 declares C20 beside C10 exactly when its rewritten join instant rises above
    row 1's; with row 1 joining later than row 0's old leave, C10 alone.
35. `schema_drift` on an enum-domained `prop__status` is no longer refused.

**Writer (Decision 18)**

36. After `duplicate_rows`, `delete_rows` and `drop_events` on a synthetic emit that
    carries a census, the output's `row_census` equals the contract's derivation over the
    written rows (`table_rows` per table; `history_series` rows and distinct
    `record_id`s per `(kind, property)`; keys sorted); a source with no census gives an
    output with none. (The probe's derivation equals security-logs' own census on the
    clean emit.)

**The fold (Decision 19)**

37. On every conformant emit in the derivations, streaming, source and playback test
    suites, the fold's output is byte-identical before and after the change.
38. On the bed world with `t001` duplicated (n = 2, U = 2, D = 0), exactly and with a
    `name` typo, the fold gives 2 `c` and 4 `u` events for `t001` under
    `properties: [name]`, `[]`, `[status, shift]` and `[name, status]`; source's event log
    over `team` gives 2 `create` and 4 `update` rows for `t001`, each copy's `changes`
    holding only its own `status` and `shift` changes. With `admission` `a002` duplicated
    (D = 1), the fold gives 2 `d` events for it.
39. With a conflicting copy, each event's current-value after-image comes from its own
    row, and the stream orders the two copies' events by the after-image tail.

**Fixtures, bed world, recipes (Decisions 20, 21, 22)**

40. `history_series` has no `history` row past `slice_at`; `membership_intervals` and
    the `oncall` type are gone; no test names a format-13 author collection.
41. The extended bed world passes C1 to C20; its `history` has 21 rows and
    `membership__team__capacity__holders` has 3.
42. Every non-corrupt recipe expectation that changed is in § The bed world's
    extensions' table, by the amounts it states; no other changed.
43. Each of the 27 corrupt recipes runs, declares the impact union its line in
    § The corrupt recipes states (or the sprint's pinned refinement where the line
    says so), and passes set equality with `validate`.
44. The port ledger has no `corrupters` area and no in-scope `cli`, `recipes` or
    `integration` entry.

**Real-emit check (Decision 24)**

45. Items 1 to 12 of § The cut and the real-emit check hold on security-logs and nhs
    (items 11 and 12 on security-logs).
46. Every corrupt run of the check finishes within 120 s and peaks under 4 GiB.

**Structural breaks downstream (Decision 25)**

47. A corrupt run writes a `forge_corruption` list whose last entry's `code_version` and
    `config_fingerprint` equal its `defects.json`'s; corrupting that output again appends
    a second entry; `Sidecar.forge_corruption` reads both, oldest first, and is empty on
    every uncorrupted fixture. A malformed member raises `SidecarStructureError`.
48. On each of the spanning fixture's four drifted emits and on an emit whose author
    column a config lists was renamed, the clean-world dimensional, source and streaming
    configs export or stream with exit 0. Each prints one
    `column-absent-from-corrupted-bundle` notice per named vanished column and omits
    that column from its output.
49. A `where` or `filter` on such a column matches no row, with the notice. A stream's
    change scope naming one adds no `u` event. A type-2 dimension whose only versioning
    column vanished keeps its declared columns and key with one version per record, with
    the notice. A table whose grain or natural
    key vanished is omitted, and so is every foreign key into it, each with its notice;
    the export has no dangling reference.
50. The same configs on the same emits with the `forge_corruption` member removed raise
    the error they raise today; a misspelt column on an uncorrupted emit raises as
    today, and on a marked emit gives the notice.
51. A windowed drip of a marked emit equals its one-shot export, and each invocation's
    `column-absent-from-corrupted-bundle` notices equal the one-shot's (other codes already
    differ between a drip and a one-shot: the truncated tape carries no slice-only column).
52. Base exports a drifted emit with the renamed column verbatim and `history`'s rows
    under the old property name, and writes no `forge_corruption` member into its output.

**Review round 1 additions**

53. On the conformance spanning fixture, `delete_rows` of a `patient` that owns a roles
    row (`a02`, owner of the `roles__output` row; no pinned patient owns one) declares
    C18; `delete_rows` of the `engine__queue` row that governs the
    waiter declares C17, and the C17 oracle's failing subjects include the waiter's
    `elem__eligible` cell beside the capacity owners' `prop__capacity__queue` cells.
54. `insert_rows` on a type with a tracked property declares C13 on each phantom; on
    `records__doctor` (no tracked property) it declares `none`.
55. With a conflicting copy of a records row (the bed world's `t001` with a `name`
    typo), source's event log is byte-identical across repeat runs, numbers the copies'
    rows in row-ordinal order, and contains no `update` row whose `changes` holds only
    the other copy's `name`.
56. `overlap` and `gap` never make C10 or C20 fail on a conformant source.

**Probe pass additions**

57. After `schema_drift` retypes each engine-written run column (`prop__run__<L>`, a
    roles `elem__run`, `engine__decision.prop__run`) to VARCHAR and to DOUBLE on the
    conformance spanning fixture, `validate` returns a report (no raise); a VARCHAR
    retype whose values cast declares `contract-only` (R8); a `mutate_cells` `sentinel`
    (`n/a`) on the retyped VARCHAR column, leaving a value that does not cast, fails C18 and
    declares it (a `typo`, an adjacent exchange, cannot change the fixture's one-digit runs)
    (Decision 26).
58. `null_cells` on the bed world's `bed.prop__capacity__retiring` declares
    `contract-only` (R8), and `validate` passes.
59. On an emit where no records table repeats a `record_id`, the fold's SQL computes no
    full-content `row_number()` over any non-repeated row (the repeated-rows ordinal of
    Decision 19), and with `with_row_ordinal=True` every `row_ordinal` is 1.
60. On the bed world with `patient.prop__name` dropped and marked, a base config whose
    `rename` and `descriptions` name `prop__name`, and a source and a stream config
    whose `render` elections name it, export with exit 0 and one notice per entry; on the
    unmarked copy each raises as today.
61. On the bed world with `patient.prop__status` dropped and marked, the
    `fact-from-history` recipe's fact exports the `status` history rows unchanged, with
    no notice.

**Claims by sprint.** Claims needing real data are decided by the real-emit check items
named; every other claim by a synthetic-fixture test in its sprint. The cut's claim
table supersedes this one (Decision 23): claims 9, 13 and 14 move to sprint 2 and 36 to
sprint 4, and claim 5 in sprint 1 covers the C6, C11 and C13 mirrors (the C16 predicate
is a sidecar lookup that issues no statement).

| Sprint | Claims | Real-emit items |
|---|---|---|
| 1 `corrupt-at-scale` | 1 to 4; 5 for the four batched oracles it adds | 8, 9 (the time and peak bounds) |
| 2 `defect-model-v2` | 5 for every oracle; 6; 7 on the agreement cases; 10 to 12; 15; 16; 18; 19; 20 (its cell, row and drift lines); 21; 22; 28; 29 (its key half); 30 to 32; 35; 36; 53; 54; 57; 58 | 1 to 5, 10 |
| 3 `references-timelines-intervals` | 9; 13; 14; 17; 20 (its reference lines); 23 to 27; 29 (its `left_before_join` half); 33; 34; 40; 56 | 1, 2, 10 |
| 4 `structural-breaks-downstream` | 47 to 52; 60; 61 | 11 |
| 5 `fold-bed-world-recipes` | 7 and 8 on the recipes; 33 on the bed world; 37 to 39; 41 to 44; 55; 59; 45 and 46 (the check itself) | 6, 7, 12 |
