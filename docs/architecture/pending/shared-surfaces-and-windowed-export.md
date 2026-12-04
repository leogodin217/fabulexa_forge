---
status: draft
---

# Shared surfaces and windowed export

The surfaces every ported mode stands on, finished for the vendored contract's declared
record types, and the windowed check of the three ported modes run to the end. Every
reconstruction of a records row (state-at, the truncated records presenter,
row-state-events and the SCD-2 version reconstruction) reads a property's value at an
instant by one as-of rule, so all of them agree on an emit with tied or `NULL`
`history` rows. Every forge surface in scope, the reader's own membership relation
included, finds a membership table through the reader's sidecar-entry locator, and the
companion dictionary takes a source table's family and kind from its sidecar entry. The recipe world is rebuilt around the
collections the engine actually writes: a ward's beds, the patients holding them, and
the queue patients wait in for a bed. The dimensional, source and base membership
recipes teach those collections, and the horizon acceptance suite checks their windowed
export at every cutoff. The derivations, incremental, exporters and writers areas of the
port ledger empty, as do the in-scope recipes entries, and an incremental drip on two
real emits at the pin must equal the full export, with every peak reported against the
4 GiB bound (Decision 21).

---

## Problem

Docs 1 to 3 ported the reader, conformance, and the dimensional, source and base modes.
The step-0 triage moved the shared test fixtures of the remaining shared areas onto the
declaration fixture builder: 585 ledgered tests now pass, and 120 in-scope tests still
fail, all on test-side data. Those failures and the forward constraints the canonical
docs record leave six things wrong or missing.

**1. The recipe world teaches collections that mean nothing.** Authors can no longer
declare collections, so the triage mapped each old author collection onto the nearest
engine-written one, keeping ids, times and values. The result is faithful to the old
rows but tells no story:

```yaml
# fact-from-membership, as it stands
source:
  grain: membership
  kind: patient          # the patient is now a unit-capacity resource...
  property: visits       # ...refused: no such collection
# The remapped fixture row: patient p001 "holds" doctor d001 under the claim "morning".
```

A patient is not capacity that a doctor holds. The queue the patients wait in serves
`team`, and the junction recipes export a table literally named `queue` from an engine
kind. Nine recipes (`fact-from-membership`, `fact-fk-via-membership`,
`fact-identity-via-thin-dim`, `source-junction-from-membership`, `source-log-only`,
`source-domain-vocabulary`, `base-exclude-kind`, `base-rename-table`,
`base-rename-descriptions`) are refused at load or compile because they name `queue`,
`queue.waiters` or `patient.visits`, and five expect files predate the remap.

**2. The windowed export of membership is unverified.** The horizon acceptance suite
(drip equals one-shot, and every window honest at its cutoff) passes 155 cases. Its 45
failing cases are exactly those nine recipes, refused before any window runs. They are
where windowing is most delicate: an interval open at one cutoff and closed at the next.

**3. Reconstructions disagree on a tied or `NULL` `history` row.** Row-state-events
carries a property's latest value with `NULL` carried as `NULL` and same-instant ties
resolved to the least value. The other three reconstructions do not:

| Reconstruction | Reads the as-of value by | On two rows tied at one instant | On a latest row whose value is `NULL` |
|---|---|---|---|
| row-state-events (source event log, streaming) | one window carry | least value | `NULL` |
| state-at (base) and the truncated records presenter (windowed dimensional and source, playback `state`) | a rank by `sim_time` only | whichever row DuckDB reads first | `NULL` |
| SCD-2 version reconstruction (dimensional type-2 tables, the history-interval grain) | DuckDB `ASOF LEFT JOIN` | whichever row DuckDB reads first | the earlier row's value |

DuckDB 1.3.2, on a builder emit whose record `r1` has property `a` written `a0` at 10,
`x` and `w` both at 20, and `NULL` at 40, with a second tracked property `b` writing
`NULL` and `bb` both at 20: the dimensional type-2 table gives `a` = `x` for the
versions starting at 20 and at 40 (the least tied value is `w`, and the write at 40 is
`NULL`); with the tied rows inserted in the opposite order it gives `w` at both.
State-at and the truncated presenter flip between `x`/`NULL` and `w`/`bb` the same way;
row-state-events answers `w`, `bb` and `NULL` in either order. A conformant emit never
holds either shape: the contract makes a
`NULL` property write illegal after creation and a series strictly increasing in
`sim_time`. A corrupted one does, from `null_cells` or `duplicate_rows` on `history`,
and the corrupt-then-export pipeline is a documented teaching path. There, a dimensional
type-2 table hides the injected `NULL` behind an earlier value, and base and a source
event log describe one record two ways.

**4. Three surfaces read a table's identity from its name.** The derivations compose
`membership__<owner>__<property>` themselves in four places, the reader's own membership
relation composes it a fifth time, and the companion dictionary answers "membership" for
a provenance source table whose name starts with `membership__` and reads a records
table's kind by stripping `records__`. All give the right answer in format 15, but the
contract identifies a table by its sidecar entry (names are composed, never parsed), and
the reader already has the entry locator
(`Sidecar.membership_table`) that dimensional and source use. Three surfaces keep a
second authority for the same fact.

**5. The derivation tests test collections that no longer exist.** The membership-events,
membership-state-at and truncated-membership tests name `queue.waiters`, `team.members`
and `queue.tasks` with fields `priority` and `ref`. Their emits have no owner records
rows and no creation seeds, which `open_emit` does not check, and their row assertions
expect rows with no `join_index` and no member pair. Two truncated-tape sidecar tests
assert a discriminator carve-out that format 15 deleted; one now passes only because its
kind has no `slice_only` column at all.

**6. Small test-side drift.** Expected `history` row counts written before the creation
seeds (3, now 7); a renamed notice code (`discriminator-value-unobserved` is
`predicate-value-outside-domain`); an incremental source config whose junction
`visit_team` reads the collection `visit.team`, which no longer exists, and a bare
`where` key `amount`; a dimensional config naming
`actor` / `journey_instance` over an emit that now builds `customer` / `order`.

## Solution

Fix the shared rule once, then let the recipes and the windowed suite prove the modes
over it.

- **One as-of rule.** A property's value at an instant is the value of its latest
  `history` row at or before the instant; `NULL` is carried as `NULL`; rows tied on
  record, property and instant resolve to the least value in `VARCHAR` order, a
  non-`NULL` value beating `NULL`. The single-horizon reconstructions keep their rank
  and order ties by it. The SCD-2 version reconstruction leaves DuckDB's `ASOF` join
  for the window carry row-state-events already uses, shared as one builder.
- **One membership locator.** The derivations and the reader's membership relation
  resolve every membership table through `Sidecar.membership_table`; the dictionary
  reads a source table's family and kind from the entry's `category` and `record_kind`,
  never from its name.
- **A recipe world with a story.** A ward's beds are unit-capacity supply; patients
  wait for a bed in the bed queue and then hold one:

```
day 1   p001 Alice arrives (pending)       joins the bed queue q002 (priority 2)
day 2   p001 admitted (active)             leaves q002, holds bed b001 (claim inpatient)
        p002 Bob arrives (pending)         joins q002 (priority 1), still waiting at the end
day 3   p001 discharged                    releases b001
```

  The membership recipes teach the two collections the engine writes for every
  unit-capacity type: holders (service episodes: `fact_bed_stay`, a bed's occupant FK)
  and waiters (queueing: the wait fact, the `bed_waits` junction, the wait log). Engine
  kind names leave the export through `rename` and `kind_labels`, except in `mode: base`,
  which is kind-shaped by definition.
- **The tests follow.** Derivation membership tests run on conformant emits over
  `engine__queue.waiters` and a unit-capacity `capacity__holders`; the two carve-out
  tests assert the plain slice-only predicate; the small causes are corrected; the
  horizon suite's 45 cases leave the ledger only by passing on the new world.
- **A real-emit drip.** Dimensional, source and base drip to drained on the
  security-logs and nhs emits of composite `5f64ab82`, equal their one-shot exports,
  and report every windowed and one-shot peak against 4 GiB; the windowed peak that
  breaches it is diagnosed (Decision 21).

## Affected Subsystems

- **Derivations** — one as-of rule for every records-row reconstruction.
  `build_history_asof_join` orders same-instant ties by value. The SCD-2 version
  reconstruction reads each property's value at a version start through the window
  carry row-state-events uses, now one shared builder, so it carries `NULL` and breaks
  ties the same way; its record-set restriction parameter loses the sub-type word
  (`discriminator_filter` becomes `records_filter`, Decision 20). The membership-events,
  membership-state-at and truncated-membership builders locate their table through the
  reader's entry locator. No derivation output shape changes.
- **Reader** — the membership relation (`build_membership_relation_sql`, behind the
  dimensional membership grain, a membership-grain FK target's population and the
  source junction) resolves its table through
  `Sidecar.membership_table` instead of composing the name (Decision 6). The records
  relation's restriction parameter becomes `records_filter` (Decision 20). A new
  `Documentation.table_entry` hands the companion a declared table's sidecar entry
  (Decision 7); the table-name parser `records_kind_from_table` loses its last caller and
  is removed.
- **Companion artifacts (documentation channel)** — the dictionary takes a provenance
  source table's family (structural rewrites) and kind (enum options) from its sidecar
  entry, through `Documentation.table_entry`. Rendered READMEs and manifests are
  byte-identical on a conformant emit.
- **Incremental, writers, shared exporter modules, CLI `export` / `init` /
  `readme_overlay`** — no contract or behavior change. Their remaining failing tests are
  corrected (§ Small test-side corrections). The incremental driver is proved by the
  horizon suite on the rebuilt recipe world and by the real-emit drip.
- **Dimensional, source and base** — no behavior change; dimensional's records-relation
  calls pass the renamed `records_filter`. On an emit with tied or `NULL`
  `history` rows, a dimensional type-2 table, base, and every windowed export now agree
  with the source event log (the as-of rule). Their membership and engine-kind recipes
  are rewritten.
- **Test support** — the recipe fixture's world is rebuilt (§ The recipe world). The
  derivations' shared membership scaffold produces conformant emits. The horizon
  acceptance suite stops generating cases for a recipe whose config pins
  `base.slice_at`.

## What Doesn't Change

- No config grammar, notice code, error class or output schema changes. No author-facing
  surface moves.
- The membership derivations' output columns stay as they are; they do not gain
  `join_index` (Decision 8).
- Out-of-domain predicate values stay notices (Decision 14).
- Streaming, the mixer and stream playback (Doc 5), corrupters (Doc 6) and playback
  (Doc 7) are untouched, including their own membership-name composition sites and
  their recipes. Their ledgered tests stay ledgered.
- The source event log's `LAG` / JSON memory stage stays as it is (source's forward
  constraint; performance work on measured evidence only).
- Example configs and the dataset pack (section 5). The real-emit check's nhs configs
  live in scratch, not in the repo (Decision 15).
- The vendored contract. Forge does not re-vendor while the branch is open.

## Semantics

### Scope and process

**Decision 1: one doc.** The triage found six small design items, four already settled
by forward constraints, and no failure needing a decision in incremental, companion,
writers or the CLI, so the midpoint review's 4a/4b split is not needed.

**Decision 2: nothing here needs an owner ruling.** Nothing in the problem or direction
drops scope, removes an ability (§ Abilities this doc removes lists none) or contradicts
an owner decision.

**Decision 3: the triage's "no `src/` change" holds for its 120 failures, not for the
doc.** Every remaining failure is test-side; a targeted `--runxfail` run of the
derivations, exporters, writers and incremental-driver entries reproduces the triage's
causes 1, 4 to 6, 7 and 8 exactly (52 failures). The doc itself changes `src/` in five
places, none changing an output on a conformant emit: the as-of tie order, the SCD-2
carry (a finding the triage did not have, § The as-of rule), the membership locator in
the derivations and the reader's membership relation, the dictionary's family and kind
lookup, and the `records_filter` rename.

### The as-of rule

**The rule.** For a record *r*, a tracked property *p* and an instant *T* (inclusive or
exclusive per the caller's bound), the as-of value is the `value` of the latest
`history` row for `(fork_path, kind, r, p)` at or before *T*:

| Condition | As-of value |
|---|---|
| One latest row | its `value`, `NULL` included |
| Several rows tied at the latest instant, at least one non-`NULL` | the least non-`NULL` value in `VARCHAR` order |
| Several rows tied at the latest instant, all `NULL` | `NULL` |
| No row at or before *T* | `NULL` (the record did not exist yet, or has no row for *p*) |
| Row order in the emit | irrelevant: the answer is a function of the row multiset |

This is the rule row-state-events already applies. A conformant emit never ties and
never writes `NULL` after creation, so on a conformant emit the rule changes no value.

**Decision 4: the single-horizon readers keep their rank.** `build_history_asof_join`
(behind both state-at entry points and the truncated records presenter) ranks a
record's rows by `sim_time` descending, then by value ascending with `NULL` last, and
takes the first. It already carries `NULL` as `NULL`. A rank is the right shape for one
probe per record; it needs only the tie order.

**Decision 5: the SCD-2 version reconstruction uses the shared window carry (finding,
this doc).** The version reconstruction has one probe per version start, so the rank
shape does not fit; it used `ASOF LEFT JOIN`, which mishandles both cases. It reads each
property's value at every version start through the same window pass row-state-events
uses: probe rows interleaved with the kind's `history` rows per record, a `history` row
sorting before a probe at the same instant (the inclusive bound), tied `history` rows
sorting so the carried value is the least, each value carried wrapped so a `NULL` value
is a real carry. One builder serves both callers, so the two can never drift. The
window pass is one sort however many tracked properties: the shape the fold-window-pass
sprint gave row-state-events, where the `ASOF` chain's cost grew about tenfold from 2 to
22 tracked columns and the window pass's stayed flat, and source's events-only export
fell from 5.6 GB to 2.6 GB peak at 32 threads (1.13 GB to 0.58 GB at 4). Its memory
does not grow with the number of tracked properties. Reason: the dimensional type-2
table is the export most likely to sit
downstream of a corrupted `history`, and it was the only reconstruction that replaced
an injected `NULL` with an older value.

**Version spine unchanged.** Version boundaries stay the union of the projected tracked
properties' change points, set-deduplicated on `(record_id, sim_time)` and semi-joined
to the records filter's `record_id`s. The relation (`build_versioned_intervals_sql`)
stays one row per `(record_id, version_start)` whatever the emit holds: a duplicated
`history` row adds no boundary, a duplicated records row only feeds the semi-join, and
the carry adds no row. A duplicated records row is not deduplicated anywhere downstream,
and this doc changes none of it: state-at, the truncated presenter and row-state-events'
`c` event each repeat the record, and the type-2 table repeats each of its versions
through its static-column join (measured: 7 rows for 5 versions with one record
doubled). That is the injected duplicate, carried.

**Decision 17: the readers agree at matching bounds.** State-at's horizon is exclusive
(it reads rows strictly before *H*, the half-open window arithmetic); the truncated
presenter, the SCD-2 version and row-state-events read inclusively (at or before the
instant). Sim time is integer nanoseconds, so state-at at *H* = *t* + 1 reads exactly
the rows the inclusive readers read at *t*. Every agreement below is stated at that
pairing; neither bound changes.

**Agreement.** On any emit, for every record, tracked property and instant *t*:

| Pair of readers | Agree on |
|---|---|
| state-at at horizon *t* + 1 and the truncated records presenter at *t* | the projected `prop__<p>` (and an any-kind pair's split) of every record both relations contain |
| the SCD-2 version starting at *s* and the truncated presenter at *s* | `prop__<p>` for every projected tracked *p* |
| a record's last SCD-2 version and state-at's end-of-tape entry point | `prop__<p>` for every projected tracked *p* |
| row-state-events' after-image on a `c` or `u` event at *s* and the SCD-2 version starting at *s*, with the stream's projection and change scope both the type-2 table's tracked properties | `prop__<p>` (a `d` event's after-image is `NULL` by definition and is outside the pairing) |

**Test.** One tied emit, built through the declaration fixture builder: a kind with two
tracked properties *a* and *b*; record r1 with creation seeds at *c*, two rows tied at
*t1* > *c* on *a* (different non-`NULL` values), a `NULL`/non-`NULL` tie at *t1* on *b*,
and a later `NULL` row on *a* at *t2* (a non-`NULL`→`NULL` write); record r2
conformant. It is deliberately non-conformant and says so. The probe instants are *t1*,
an instant *m* strictly between *t1* and *t2* (a carry across no change), and *t2*. At
each, the truncated records presenter at the instant, state-at at the instant + 1,
row-state-events' events at *t1* and *t2*, and a dimensional type-2 reconstruction
projecting both properties all answer per the as-of rule above, and r2 answers exactly
as on the conformant emit. The emit is built twice with the tied rows inserted in
opposite orders; every answer is identical.

### Membership tables through the reader

**Decision 6: every membership read resolves its table through the entry locator.**
Membership-events (both its column resolver and its builder), membership-state-at, the
truncated-membership builder and the reader's own membership relation (behind the
dimensional membership grain and the source junction) take the table from
`Sidecar.membership_table(owner_kind, property_name)`, the locator that reads the
entry's `category`, `record_kind` and `property`. The contract permits composing a name,
so this changes no answer on a conformant emit. It gives every consumer one authority
and one error: an absent pair raises `TableNotFoundError` naming the
`(owner, property)` pair rather than a composed name that never existed. Reason: least
new mechanism; the locator exists and dimensional and source already use it.

**Where names are still composed.** After this doc, no reader relation, derivation,
companion, incremental, writer, shared-exporter, dimensional, source or base site
composes or parses a membership table name, and none parses a records table name. The
one composition left in scope is conformance's check that each entry's name equals the
contract's naming rule.
Streaming's routing, init and engine, playback's selection and the corrupter manifest's
locator grammar (which also reads a table's category from its `records__` prefix) still
compose, match or parse names; each belongs to its own port (§ Forward constraints
introduced).

**Decision 7: the dictionary reads family and kind from the entry.** The dictionary
asks two things of a provenance source table: its family (`history`, `records` or
`membership`) for the structural-rewrite lookup, and, for a records table, its kind for
the enum-options lookup. Both now answer from the table's sidecar entry, through one
reader method, `Documentation.table_entry`, which returns the declared entry verbatim.
The family reads from `category`:

| Entry `category` | Family |
|---|---|
| `records` | `records` |
| `membership` | `membership` |
| `fixed`, table `history` | `history` |
| any other `fixed` table | none (no rewrite) |

The kind reads from `record_kind` on an entry whose `category` is `records`; any other
entry has no enum options. Every provenance source table is a declared table (provenance
is stamped from the plan's sidecar sources), and the structural lookup runs only after
`Documentation.column_doc` has resolved the column, so the entry always exists. The
contract says table names are composed, never parsed; with this change the dictionary's
`records__` prefix strip goes too, and `records_kind_from_table` is removed with its last
caller. Reason: one method serves both lookups, the shape `table_description` already
has.

### The membership derivations' tests

**Decision 8: no `join_index` in the membership derivations' output.** Their order is
total over the projected values: two rows tied on every ordered column are identical in
every projected column, so the output is deterministic without it. The junction render
and the dimensional membership grain already present `join_index` where an author can
see it. Whether streaming publishes it is Doc 5's call.

**The scenario.** The membership-events, membership-state-at and truncated-membership
tests run over two real collections built through the declaration builder:
`engine__queue.waiters` (member field `subject`, element `priority`) and a unit-capacity
type's `capacity__holders` (member field `subject`, element `claim`). A reference field
is the member pair `member__subject__kind` / `member__subject__id`; a scalar field is an
`elem__` column. Each test's emit carries the owner records rows and the creation
seeds, with every membership row carrying its `join_index`, and passes C1 to C20 (one
test validates the shared scaffold). The distortion tests (an inverted interval, a
zero-width interval, overlapping duplicate intervals) are named non-conformant variants
of that scaffold; they test totality on corrupted input, and their docstrings say which
check they break.

| Old subject | New subject |
|---|---|
| `queue.waiters` with fields `priority`, `ref` | `engine__queue.waiters` with `priority`, `subject` |
| `team.members` | a unit-capacity type's `capacity__holders` with `claim`, `subject` |
| `queue.tasks` (second collection on one owner) | the unit-capacity type's `capacity__holders` beside the queue's `waiters`: two tables, two owners |
| 5-column interval rows | the contract's interval rows: `join_index` plus the member pair |

**Decision 9: the truncated-tape carve-out tests assert the plain predicate.** The
truncated sidecar drops exactly the `slice_only` columns of each records entry and
nothing else. The rewritten
`test_drops_non_exempt_slice_only_and_keeps_discriminator` becomes a test that a records
entry loses every `slice_only` column, one with an `enum_domains` entry included (no
enum exemption), and keeps every other column, `last_mutation_sim_time` and the tracked
properties included. Its sibling, which passes today only because its kind has no
`slice_only` column, is renamed for what it checks and given a unit-capacity type with
the builder's default capacity block, so it shows the engine-written
`capacity__retiring` (`slice_only`) dropped and its tracked sibling
`capacity__allocated` kept. A records entry with no `slice_only` column passes through
unchanged, as a third case.

### The recipe world

**Decision 10: the world is a ward's beds.** Format 15 gives every unit-capacity type
two engine-written collections: its holders (`capacity__holders`, service) and the
waiters of the queue that serves it (`engine__queue.waiters`, queueing). The contract
itself names them for exactly these readings. The recipe world puts both on one new type,
`bed`, so a recipe teaches what a real emit holds, and the two collections tell one
story. `patient` stops being capacity. `team` keeps its unit capacity and staff holders
(a team's roster position); no recipe reads the team's holders today, and the ledgered
stream recipe `membership-owner-where`, which names `team.members`, inherits them
(§ Forward constraints introduced).

| Table | Content after this doc |
|---|---|
| `records__bed` (new type, role dimension, listed, no lifecycle) | `b001` ward `north`, `b002` ward `south` (`ward` a constant property); created at 50; unit capacity, one unit each, served by queue `q002`; `capacity__allocated` `slice_only`, 0 on both (the count at `slice_at`, after `b001`'s release); `capacity__retiring` `slice_only`, false (Decision 18) |
| `records__engine__queue` | `q001` serves `team`, `q002` serves `bed` (`enum_domains`: `serves` lists `bed`, `team`) |
| `records__patient` | as today, without the capacity block |
| `records__team`, `records__doctor`, `records__staff`, `records__admission` | as today |
| `membership__bed__capacity__holders` | `b001`: `p001`, joined 2·DAY, left 3·DAY, `join_index` 0, `claim` `inpatient` |
| `membership__engine__queue__waiters` | owner `q002`: `p001` `priority` `2`, 1·DAY to 2·DAY, `join_index` 0; `p002` `priority` `1`, from 2·DAY, open, `join_index` 1 |
| `membership__team__capacity__holders` | as today, member field renamed `subject` |
| `history` | patient and team series as today; capacity seeds for `b001`, `b002` at 50 and `t001`, `t002` at their creation; no patient capacity seeds |
| `pinned_ids`, `runtime`, `slice_at` | as today (`p001`; UTC 2024-01-01; 3·DAY) |

The p001 timeline is coherent across tables: `pending` while waiting, `active` from
the moment it leaves the queue and takes the bed, `discharged` when it releases the bed.
The join of `p002` and the leave of `p001` still coincide at 2·DAY, keeping the
join-before-leave order case.

**Decision 11: the fixture uses the engine's element field names.** The engine at the
pin writes the member pair `member__subject__kind` / `member__subject__id` on both
collections, `elem__claim` on `capacity__holders` and `elem__priority` on both (the nhs
emit at the pin, read from its sidecar). The recipe world uses those names (the triage's
`holder` / `waiter` were invented), so a recipe's `member_field: subject` or `rename`
key works unchanged on a real emit. The fixture declares only the fields the recipes
read; the engine's other element fields are left out. The fixture still writes nothing
the declarations do not derive.

**Decision 18: the bed's two scenario-variable capacity columns stay `slice_only`.** The
contract lets a scenario untrack `capacity__allocated`, and a run that can retire makes
`capacity__retiring` `slice_only`; the engine at the pin tracks the first and gives the
second class `constant` when nothing retires. The fixture keeps both `slice_only`, as
the triage built them, so it writes no occupancy counter series the holders table
already carries, and so the `slice_only` omission keeps a case in base and in the
truncated sidecar. Reason: least new fixture data; windowed honesty of a tracked
property is already covered by the patient and team series. Both columns are absent
from base output and from every truncated sidecar.

**What each membership recipe teaches.**

| Recipe | Teaches | Over | Output |
|---|---|---|---|
| `fact-from-membership` | a fact at membership grain: one row per interval, keyed on the contract's row key `(owner, join_index)`; owner, member, the interval's two instants and an element field | `bed.capacity__holders` | `fact_bed_stay`: 1 row — `b001`, `join_index` 0, `p001`, 2·DAY, 3·DAY, `inpatient` |
| `fact-fk-via-membership` | an FK resolved through a membership edge from the owner's dimension to the member's | `bed.capacity__holders`, `member_field: subject` | `dim_patient` 2 rows; `dim_bed` 2 rows, `stay_patient_fk` `p001` on `b001`, `NULL` on `b002` |
| `fact-identity-via-thin-dim` | an elected identity reaches a membership fact only through an FK into a thin dimension; a plain `from:` on the member column stays the raw id | `engine__queue.waiters`, `keys: {patient: record_index}` | `dim_patient` 2 rows keyed 0, 1; `fact_bed_wait` 2 rows keyed on the row key `[queue_id, join_index]` (Decision 19): `q002`, 0 / 1, `patient_key` 0 / 1, `patient_record_id` `p001` / `p002`, `priority` `2` / `1` |
| `source-junction-from-membership` | the junction render: one row per interval, `left_at` `NULL` while open, `join_index`, the member pair; `rename` maps its source columns (`record_id`, the member pair) to domain names; the two end tables it links | `engine__queue.waiters`, with state tables over `engine__queue` and `patient` | `bed_waits`: 2 rows on `queue_id` `q002`; `p001` closed, `p002` open; `bed_queues` 2 rows, `patients` 2 rows |
| `source-log-only` | a log-only source config; the event log's membership source shape (`item_id` is the owner, the member pair expands in `changes`); `item_type` named for the domain | `engine__queue.waiters` | `waiter_log`: 3 rows, `item_type` `bed_wait`, `item_id` `q002`: create, create, destroy |
| `source-domain-vocabulary` | `kind_labels` renders engine and type names as domain values: the default membership `item_type` and every `<f>_kind` value; per-source `item_type` and `rename` beside it | `engine__queue.waiters` and `admission` | `bed_waits` (owner column renamed `queue_id`) with `subject_kind` `person`; `versions` 6 rows: 3 `encounter` (two with changes keyed `department`; `a002`'s deactivation keyed `active` / `deactivated_at`, which `rename` does not reach), 3 `bed_queue.waiters` |

**Decision 19: the wait fact keys on the contract's row key.** Today's wait fact keys on
`[patient_key]`, which holds only while no patient waits twice; on a real emit a patient
can re-queue. Both membership-grain facts key on `(owner, join_index)`, so a recipe
copied onto a real emit keeps a valid key. `fact_bed_wait` gains `queue_id` (from
`record_id`) and `join_index`.

The FK recipe states its cardinality rule in its comments: the edge resolves every
binding the owner ever had, so a bed held by several patients over time fans its row
out unless a `where` narrows the bindings. `b001` has one stay, so `stay_patient_fk` is
a clean example. The column is named for a stay, not an occupant: `b001` is empty at the
tape's end, and the edge does not answer who holds a bed now.

**The engine-kind recipes in base.** `mode: base` is kind-shaped by definition, so its
output for `engine__queue` is the table `engine__queue` with self key
`engine__queue_key`.

| Recipe | Teaches | Output |
|---|---|---|
| `base-current-state` | the bare current-state dump: one table per kind, `engine__queue` and `bed` included | seven tables at the tape's end; `bed` carries the capacity block's columns other than its two `slice_only` columns, `capacity__allocated` and `capacity__retiring` |
| `base-exclude-kind` | `exclude` drops a kind's table; an excluded target keeps its key (base's rule) | `exclude: [engine__queue]`: six tables; `bed` and `team` still carry their `capacity__queue` key into the excluded kind |
| `base-rename-table` | `rename.table` is sidecar identity (`records__engine__queue`), the way an engine kind's table gets a domain name | `queues`: 2 rows, `prop__serves` `team` / `bed` |
| `base-rename-descriptions` | description overrides ride the `rename` entry and are documentation-inert | identical dataset to `base-rename-table`; the descriptions name `prop__serves` |

**Expect files.** Each expect is written from the semantics above and the fixture
table, then confirmed against a run. The nine rewritten recipes' expects follow the
world change. Of the five the triage found stale without a config change, the three
base ones (`base-current-state`, `base-render-election`, `base-slice-at`) are rewritten
for `bed` and `engine__queue`; `source-descriptions` and `source-state-tables` failed
only on `patient`'s capacity columns and pass unedited on the new world.

**Every other consumer of the recipe world keeps its status.** The recipe world also
feeds the stream and corrupt recipe corpora, the recipe conformance test
(`tests/recipes/test_recipe_conformance.py`), the incremental date-dimension test
(`tests/incremental/test_date_dimension.py`), playback's shaped-calendar tests, the
corrupt-then-base integration test and the mixer demo emit. A test among them that
passes today and that the world change breaks (a stream recipe over `patient` asserting
a capacity column, say) is corrected in this doc in its expect or assertion only,
keeping its scenario; its teaching stays its own port's. One that is ledgered today
stays ledgered (§ Forward constraints introduced).

**Decision 12: the horizon suite stops generating `base.slice_at` cases.** A recipe that
pins `base.slice_at` cannot take a cadence (the config refuses it), so the suite's five
`base-slice-at` cases skip on every run and could never leave the ledger by passing. The
suite's case list leaves out every recipe whose config sets `base.slice_at`, and the five
entries leave the ledger.

### Closing the horizon risk

The suite's two properties stay as they are: a drip to drained equals the one-shot
export, and after window *k* the warehouse equals the one-shot export of the emit sliced
at window *k*'s cutoff. Under the day cadence, window *k* covers day *k*, so the
cutoffs fall at the ends of days 0 to 3. The new world puts a membership transition on
each side of every cutoff that matters:

| Cutoff | Waiters at the cutoff | Holders at the cutoff | What honesty checks |
|---|---|---|---|
| end of day 0 | none | none | membership tables and facts empty; beds and queues present (created at 50) |
| end of day 1 | `p001` open | none | an interval joined in the window, its `left` masked open |
| end of day 2 | `p001` closed, `p002` open | `b001`/`p001` open | an open interval closing in a later window; a join and a leave in one instant; a holder interval opening |
| end of day 3 | `p002` open | `b001`/`p001` closed at 3·DAY | a leave at a window's first instant; a wait still open at the tape's end |

A junction row that changes from open to closed is reconciled by its key; a wait log's
`destroy` lands in the window of its leave; a membership-grain fact and a
membership-edge FK read the truncated intervals at each cutoff.

The 45 cases leave the ledger only by passing. A case that fails after its recipe loads
is a windowed defect in a mode already accepted: it is fixed in this doc before the
fold, or, if the fix is not mechanical, listed for control with the failing case. The
same holds for the determinism and recipe tests of the nine recipes.

### Small test-side corrections

| Cause | Correction |
|---|---|
| Expected `history` counts in the writer and query-spec tests | the count the fixture now writes, 7 (the creation seeds), stated with why |
| `discriminator-value-unobserved` in two notice tests | `predicate-value-outside-domain`; the run-twice test asserts the whole notice line, so it takes the new code's message text too |
| Incremental source configs | the membership table named by an existing `(owner, property)`; `where` keyed on the source column name `prop__amount` |
| `test_dimensional_fk_hop_shadowed_total` | its config names the builder's `customer` / `order` |

No correction weakens an assertion: each keeps the scenario and changes the name or the
number the contract forced.

### Forward constraints settled

| Constraint (recorded by) | Settlement |
|---|---|
| The two ledgered truncated-tape carve-out tests (derivations) | Decision 9: rewritten against the plain slice-only predicate; the sibling renamed and made non-vacuous |
| The shared point-in-time reader breaks same-instant ties arbitrarily (derivations) | Decisions 4 and 5: the as-of rule in every reconstruction, the tied-emit test |
| The dictionary finds membership tables by name (documentation channel) | Decision 7 |
| Locate membership tables through the reader (midpoint review) | Decision 6; the remaining sites are carried to their ports |
| `elem__deactivation_time` may lie past the run's stop (contract fact at `5f64ab82`) | Decision 13 |
| Out-of-domain predicate values stay notices until every mode refuses together (dimensional) | Decision 14: carried |
| Incremental and writers | none recorded; the triage's causes 2 and 6 match nothing in them |

**Decision 13: the deactivation-past-stop fact needs no change.** At `5f64ab82`
composite's contract says an `engine__event`'s activation windows are its `pair_list`
collection (`membership__engine__event__pair_list`, element fields
`elem__activation_start`, `elem__deactivation_time`), and that `elem__deactivation_time`
can lie past the run's stop. Forge's vendored contract does not describe `engine__event`
at all; forge sees the kind only through the sidecar, as any engine kind. Checked against
every forge reader:

| Reader | Reads interval bounds from | Effect of an element instant past the stop |
|---|---|---|
| membership-events, membership-state-at, truncated membership, the junction render, the dimensional membership grain and edge | `joined_sim_time` / `left_sim_time` only | none: `elem__` fields are payload, carried verbatim |
| the truncated tape at *T* | masks only `left_sim_time` past *T* | none: an element value is fixed when the element joins, so carrying it at *T* is what a producer slice at *T* holds |
| the `instant` value-rendering election, if an author elects it on such a field | the field's value through the anchor | renders a wallclock past the stop, faithfully; nothing bounds a rendered instant by the stop |
| the five QA gates | — | no gate bounds an instant by the stop |

No forge code derives "in effect at *T*" from element fields. A future feature that
does must not assume an end at or before the stop. The corrupters' `distort_intervals`
works on the interval columns and is Doc 6's to check against the same fact.

**Decision 14: the out-of-domain predicate constraint is carried.** It retires only
when dimensional, source and streaming refuse together. Streaming is not ported, so no
refusal can land in this doc.

### Determinism and memory

Same emit, same config, same code give identical output, unchanged. The as-of rule
makes every reconstruction a function of the `history` row multiset, so it also removes
a dependence on DuckDB's read order that the old rank and `ASOF` join had on a tied emit.
The shared carry is one window pass per kind, like the source fold; the real-emit check
measures the dimensional type-2 exports that use it.

### Tests and the port ledger

This doc removes every entry of the `derivations` (44), `incremental` (52),
`exporters` (4) and `writers` (2) areas, and the 23 in-scope `recipes` entries
(dimensional, source, base and determinism). The in-scope `cli` entries are already
gone. Of the 125: 120 pass after the corrections above, and the five `base-slice-at`
horizon cases stop being generated (Decision 12). Every other entry leaves by its test
passing as an ordinary test; none of those 120 is deleted with its test. Rebuild before change: the
tests of the reconstruction whose read mechanism the as-of change replaces (the
versioned-intervals and dimensional SCD-2 tests) move onto conformant builder emits, with
their creation seeds written as scenario data, before the tied emit is added and the
code changes, so Claim 11 is shown on the old code first. The state-at, truncated
presenter and row-state-events tests are already on the builder; the change gives them
only a tie-order term and an extraction that leave untied rows' answers alone.

### Real-emit check

Run once this doc's changes are in and before the fold, on the reusable published emits at
`~/.cache/forge-control/emits/5f64ab82/{security-logs,nhs}/bundle`, through
`~/.claude/handoffs/control2/gate` (no composite world runs, so no `--exclusive`), at the
default thread cap (`FABULEXA_FORGE_DUCKDB_THREADS` unset).

**Decision 15: the configs.** security-logs uses its three committed configs
(dimensional, source, base), which passed the re-pin check, and its committed zero-row
allowlist; its source config already carries the `engine__decision.bindings` junction
(325,939 rows), the emit's windowed membership case. nhs has no format-15 configs (its
committed ones name `actor` and `entity`). It uses the `init --mode dimensional` and
`init --mode source` proposals with the edits below. Its membership case is
`consultant.capacity__holders` (12,865 rows); `engine__queue.waiters` is empty on the
nhs emit at the pin, so it is not activated (the recipes carry the waiters case).
No committed config and no `init` proposal carries an `incremental:` block, and
`export --next` refuses a config without one (`IncrementalConfigMissing`), so every one
of the six configs, security-logs' three included, runs from a scratch copy with
`incremental: {period: <cadence>}` added (Decision 16); that block is the only edit to
the security-logs configs.

| nhs config | Edit to the unedited proposal |
|---|---|
| dimensional | One added fact, `fact_consultant_hold`: grain `membership` over `consultant.capacity__holders`, key `[consultant_id, join_index]`, columns `record_id`, `join_index`, `member__subject__id`, `joined_sim_time`, `left_sim_time`, `elem__claim` (the `fact-from-membership` shape). The proposal has no membership unit to uncomment: `dim_consultant` is type-2, which takes no candidates, and the membership candidates sit on unnamed engine-kind stubs |
| source | The commented `consultant.capacity__holders` junction made active and named `consultant_holds`; the commented `membership: {kind: consultant, property: capacity__holders}` events source made active in `versions` |
| base | A bare `mode: base`; the `incremental:` block is its only content beyond the mode |

A table these configs export empty fails the zero-row gate unless a scratch allowlist
names it with its reason, as security-logs' does. Base on nhs names the two empty engine
kinds, `engine__pairing` and `engine__waiter`; an active proposal table that exports
empty is allowlisted the same way, never edited out to pass. These configs and the
allowlist live in scratch, under
`~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/`, outside both repos;
section 5 authors the nhs examples.

**Decision 16: the cadence.** security-logs spans 90 days and takes `period: week`
(13 windows); nhs spans 1,095 days and takes `period: month` (36 windows). Each window
count sits between ten and forty, enough cutoffs to cross membership transitions
without the check costing more than the export.

**Decision 21: the windowed peak is diagnosed before the fold (control ruling).** The
bound is 4 GiB. The probe pass measured the one-shot exports under it (largest:
security-logs source, 2.86 GB) and two windowed runs over it: security-logs source's
last weekly window peaks at 7.6 GB, 2.7 times its one-shot, and still 8.06 GB at one
emit thread; nhs source's last monthly window at 3.84 GiB, nhs dimensional's windows up
to 3.19 GB. A peak that does not fall with threads points at a construct, not at scale.
So the real-emit check reports every windowed and one-shot peak, and the cut's last
sprint (the one carrying the real-emit check) includes a diagnosis step. It finds which
stage of the windowed compile dominates the security-logs source peak, and re-measures
with a stage sampler that attributes peak memory to each compiled stage, each run
through `~/.claude/handoffs/control2/gate --exclusive` so nothing else shares the
machine. Then:

| The cause | Outcome |
|---|---|
| in code this doc already changes (`build_history_asof_join`, the truncated records presenter, the SCD-2 carry), or a contained fix (about 2 h, output unchanged) | fixed in this doc before the fold; the re-measure shows every window under 4 GiB and items 3 and 4 still equal |
| anything else | recorded as a dated performance item (§ Forward constraints introduced), due before Doc 5's real-emit check |

Reason: a breach this size is evidence, not a tuning target, and the plan's "working
before fast" puts unbounded performance work after this doc; the 2 h cap and the
code-already-changing test keep the fix inside that rule.

It must show, for each of the six world × mode cases:

1. `fabulexa-forge validate` passes every check on both emits.
2. A drip through `fabulexa-forge export --next` from an empty warehouse reaches
   drained with every window `emitted`, and the window count is the one the cadence
   implies.
3. The drained warehouse equals the one-shot DuckDB export: `fabulexa-forge compare
   --tables <every author table>` exits 0. (A bare `compare` exits 1: the warehouse's
   bookkeeping tables `_export_meta` and `_export_windows` count as extra tables.)
4. Honesty at one cutoff: after the window nearest mid-tape, the warehouse equals the
   one-shot export of the emit sliced at that cutoff by the test-side producer slice
   (`tests/_support/slice_emit.py::slice_emit`, run from scratch). The sliced emit is
   exported, not validated: the slicer copies `slice_only` columns verbatim, so a sliced
   nhs emit fails C18 on `prop__entered__*`, which no export carries.
5. The five QA gates pass on each one-shot export, under Decision 15's zero-row
   allowlists (security-logs' passed at the re-pin; nhs's are new), so by item 3 they
   hold for the drained warehouse.
6. Peak resident memory (`/usr/bin/time -v`) of every invocation, each window and the
   one-shot, is reported per case: every window's peak and the one-shot's, against
   4 GiB. A one-shot peak over 4 GiB is a defect fixed before the fold. A windowed peak
   over 4 GiB goes through Decision 21's diagnosis.
7. A second drip of nhs source into a fresh warehouse is content-identical to the first.

## Configuration

No grammar changes. The rewritten membership recipes, in the new world:

```yaml
# fact-from-membership
mode: dimensional
dimensional:
  tables:
    - name: fact_bed_stay
      role: fact
      source:
        grain: membership
        kind: bed                      # the owner: a unit-capacity type
        property: capacity__holders    # the engine-written service collection
      key: [bed_id, join_index]        # the contract's membership row key
      columns:
        - name: bed_id
          from: record_id
        - name: join_index
          from: join_index
        - name: patient_id
          from: member__subject__id
        - name: admitted_sim_time
          from: joined_sim_time
        - name: released_sim_time
          from: left_sim_time          # NULL while the patient still holds the bed
        - name: claim
          from: elem__claim
```

```yaml
# fact-fk-via-membership (the edge)
        - name: stay_patient_fk
          fk:
            to: dim_patient
            via: membership
            property: capacity__holders  # inferable: bed owns one collection
            member_field: subject        # inferable: one reference field
```

```yaml
# source-junction-from-membership
mode: source
source:
  tables:
    - name: bed_waits
      membership:
        kind: engine__queue
        property: waiters
      rename:
        record_id: queue_id
        member__subject__kind: patient_kind
        member__subject__id: patient_id
    - name: bed_queues                 # the junction's two ends
      kind: engine__queue
    - name: patients
      kind: patient
```

```yaml
# source-domain-vocabulary (the map)
source:
  kind_labels:
    engine__queue: bed_queue
    patient: person
```

```yaml
# base-exclude-kind
mode: base
base:
  exclude: [engine__queue]
```

The exact column lists and orders of each expect come from the semantics and the
fixture, confirmed against a run (§ The recipe world).

## Interface Contracts

### Functions — reader

```python
class Documentation:
    def table_entry(self, table_name: str) -> TableSpec:
        """One declared table's sidecar entry, verbatim.

        The companion reads a table's family from `category` ("records",
        "membership" or "fixed"; in format 15 the one fixed table is
        `history`) and a records table's kind from `record_kind`. Read from
        the sidecar entry, never from the table name.

        Args:
            table_name: A table the sidecar declares.

        Returns:
            The entry, as `Sidecar.table(table_name)` returns it.

        Raises:
            TableNotFoundError: table_name is not declared by the sidecar.
        """


def build_membership_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    where_predicate: Mapping[str, str | list[str]],
) -> str:
    """Build a faithful SELECT over the membership table for (owner_kind, property).

    The table is the entry Sidecar.membership_table(owner_kind,
    property_name) returns; its name is read from the entry, never composed.
    Otherwise unchanged: filtered to fork_path and the predicate over elem__
    columns, the table's full sidecar column list, no ORDER BY.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind,
            property_name), with the locator's message.
        ExportError: A predicate column's sidecar type is not one the shared
            typed-literal renderer recognizes (unchanged).
    """
```

`Sidecar.membership_table(owner_kind, property_name)` is unchanged; the derivations and
the reader's membership relation become its callers. `build_records_relation_sql`
keeps its behavior; its record-set restriction parameter is renamed from
`discriminator_filter` to `records_filter` (Decision 20). `records_kind_from_table` is
removed.

**Decision 20: `records_filter` along the whole chain.** The sub-type word names a
format-13 concept. Renaming only the versioned-intervals parameter would leave the
reader's records relation, which receives the same mapping, under the old word, so the
one mapping changes name mid-call. The rename covers the records relation and
dimensional's callers; behavior and every argument value are unchanged.

### Functions — derivations

```python
def build_history_asof_join(
    fork_path: str,
    kind: str,
    prop: str,
    alias: str,
    bound_ns: int | None,
    *,
    inclusive: bool,
) -> tuple[str, str]:
    """Build a LEFT JOIN resolving one property's as-of history value.

    The as-of rule: the value of the record's latest history row for
    (kind, prop) at or before the bound (inclusive=True) or strictly before it
    (inclusive=False), every row when bound_ns is None. NULL is carried as
    NULL. Rows tied on record and instant resolve to the least value in
    VARCHAR order, a non-NULL value beating NULL; the answer never depends on
    row order in the emit. A windowed rank, one probe per record; shared by
    both state-at entry points and the truncated records presenter so the
    point-in-time reconstructions cannot drift. The history read is
    schema-qualified and binds physical, as today.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        prop: The tracked property name (without the prop__ prefix).
        alias: The subquery's SQL alias; unique within the enclosing FROM.
        bound_ns: The reconstruction bound in sim-time ns, or None for no bound.
        inclusive: Whether a row at exactly bound_ns is ranked. Ignored when
            bound_ns is None.

    Returns:
        (join_sql, value_expr): the LEFT JOIN clause (leading space, bound to
        alias) and the VARCHAR value expression for the property's as-of value.
    """


def build_tracked_carry_sql(
    fork_path: str,
    kind: str,
    tracked_props: Sequence[str],
    probes_cte: str,
    probe_time_column: str,
    probe_columns: Sequence[str],
) -> str:
    """Carry each tracked property's as-of value onto every probe row.

    The one window carry behind row-state-events' tracked after-image and the
    SCD-2 version reconstruction. The kind's history rows for tracked_props
    are interleaved with the probe rows per record_id and ordered by time, a
    history row sorting before a probe at the same instant (the bound is
    inclusive) and tied history rows sorting so the carried value is the
    least; each property's value is carried under that one window, wrapped so
    a NULL history value is a real carry. One sort however many properties;
    memory does not grow with probes per record. Exactly one output row per
    probe row. Reads "history" unqualified, so under the base_relations shadow
    wrap it reads the truncated presentation, as its callers do today.

    Args:
        fork_path: The sole branch fork_path.
        kind: The record kind.
        tracked_props: The history-tracked properties to carry (bare names),
            in output order; may be empty (the probes pass through alone).
        probes_cte: The name of a CTE in the enclosing WITH holding the probe
            rows; it has a record_id column.
        probe_time_column: The probe CTE's sim-time column (ns) each probe is
            read at.
        probe_columns: The probe CTE's columns passed through, in order,
            record_id and probe_time_column included.

    Returns:
        A SELECT body: probe_columns, then one VARCHAR column "_v<i>" per
        tracked_props[i] holding its as-of value at the probe's time.
    """


def build_versioned_intervals_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, str | list[str]],
) -> str:
    """Build the canonical versioned-intervals SELECT for a kind over history.

    One row per (record_id, version_start). Version boundaries are the union
    of the tracked properties' change points, set-deduplicated on (record_id,
    sim_time) and, when records_filter is non-empty, restricted to the
    record_ids it selects (a semi-join on the reader records relation).
    version_end is the next boundary (NULL on a record's last version). Each
    tracked property's value at version_start is read by the as-of rule
    through build_tracked_carry_sql: the latest row at or before
    version_start, NULL carried as NULL, same-instant ties to the least value.
    Projected as prop__<p>, codec VARCHAR, in sidecar column order. A
    duplicated history or records row adds no version row.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind whose history is reconstructed.
        tracked_properties: The history-tracked properties forming version
            boundaries; non-empty, pre-validated by the mode.
        records_filter: Column -> required value or list of alternatives
            restricting the record set (the dimensional source.filter); an
            empty mapping applies no restriction. Passed explicitly; no default.

    Returns:
        A complete SELECT: record_id, version_start, version_end, then
        prop__<p> per tracked property.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ExportError: A records_filter column's sidecar type is not one the
            shared typed-literal renderer recognizes (from the reader records
            relation).
    """
```

The membership builders keep their signatures and outputs; each resolves its table
through `Sidecar.membership_table`, and their `Raises` read:

```python
def resolve_membership_columns(
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str,
    fields: Sequence[str],
) -> tuple[str, ...]:
    """Resolve a membership payload's column order.

    record_id first, then each selected element-schema field's column(s) in
    element-schema declaration order: a scalar field f -> ('elem__<f>',); a
    reference field f -> ('member__<f>__kind', 'member__<f>__id'). The table
    is the sidecar entry whose record_kind is owner_kind and whose property is
    property_name, found through Sidecar.membership_table; its name is never
    composed here.

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The owning kind (a type or an engine kind).
        property_name: The collection property; may contain "__".
        fields: The selected element-schema field names (bare); may be empty.

    Returns:
        The payload column names, record_id first.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind, property_name).
        ExportError: A field resolves to neither elem__<f> nor the
            member__<f>__kind / member__<f>__id pair.
    """
```

`build_membership_events_sql(sidecar, fork_path, owner_kind, property_name, fields)`,
`build_membership_state_at_sql(sidecar, fork_path, owner_kind, property_name, fields,
horizon_ns)` and `build_truncated_membership_sql(sidecar, fork_path, owner_kind,
property_name, at_sim_time)` keep their Args and Returns. Each raises
`TableNotFoundError` when the sidecar has no membership entry for
`(owner_kind, property_name)`, through the locator, and the first two still raise
`ExportError` for an unresolvable field.

## Validation Rules

### Parse-Time (Pydantic)

None added or changed.

### Business Rules

None added or changed. An absent `(owner, property)` pair keeps raising
`TableNotFoundError` from the derivations and the reader's membership relation, now with
the locator's message.

## Abilities this doc removes

None. Consumer-visible changes that remove nothing:

- On an emit with tied or `NULL`-after-creation `history` rows (non-conformant; in
  practice a corrupted one), a dimensional type-2 table and the history-interval grain
  carry the `NULL` and the least tied value where they carried an earlier or arbitrary
  value, and base, playback's `state` and every windowed export take the least tied value
  where they took an arbitrary one (Decisions 4 and 5).
- The recipe world and the nine membership and engine-kind recipes change their story
  and names (recipes are teaching, not an export ability).

## Forward constraints introduced

- **The stream recipes inherit the bed world.** The eight ledgered stream recipe tests
  name `queue`, `queue.waiters`, `team.members` and `patient.visits`. The streaming port
  rewrites them over `engine__queue.waiters`, `bed.capacity__holders` and
  `team.capacity__holders`, with member field `subject`, deciding what each teaches.
  *Retirement trigger:* the streaming port's fold.
- **The corrupt recipes inherit the bed world.** Corrupt recipes over the recipe world
  name the old holder member `member__doctor__id` (`null-and-dangle`,
  `target-glob-and-record-kind`, `half-null-pair`, `point-in-time-dangle`,
  `mispoint-reference`), which no longer exists. The corrupter port rewrites
  them over the bed world's collections, deciding what each teaches. *Retirement
  trigger:* the corrupter port's fold.
- **Playback composes a membership table name.** Playback's selection builds
  `membership__<owner>__<property>`; the playback port moves it onto
  `Sidecar.membership_table`. *Retirement trigger:* the playback port's fold.
- **The corrupter manifest matches membership names by pattern.** The `defects.json`
  locator grammar matches `membership__<id>__<id>`, which cannot tell a kind containing
  `__` from a property containing it, and infers a table's category from its name (a
  `records__` prefix is records, anything else not `history` is membership). The
  corrupter port's locator redesign decides
  whether a locator names a table or an `(owner, property)` pair. *Retirement trigger:*
  the corrupter port's fold.

## Claims

Every rule above that a test or the real-emit check can decide.

**The as-of rule (§ The as-of rule)**

1. On the tied emit, the truncated presenter at *t1* and state-at at horizon *t1* + 1
   return, for r1's property *a*, the least of the tied non-`NULL` values.
2. On the tied emit, the `NULL`/non-`NULL` tie on property *b* gives the non-`NULL`
   value in state-at, the truncated presenter, row-state-events and the SCD-2 version.
3. On the tied emit, r1's later `NULL` row on *a* gives `NULL` at *t2* in all four
   readers (state-at at *t2* + 1); the SCD-2 version starting at *t2* carries `NULL`, not
   the earlier value.
4. At each probe instant *t* (*t1*, *m*, *t2*), state-at at horizon *t* + 1 equals the
   truncated records presenter at *t* on `prop__a` and `prop__b` of r1 and of r2.
5. The SCD-2 version starting at each change instant equals the truncated presenter at
   that instant on every projected tracked column, and a record's last version equals
   state-at's end-of-tape entry point.
6. With projection and change scope both the type-2 table's tracked properties,
   row-state-events' after-image on each `c` and `u` event equals the SCD-2 version
   starting at that event's instant on every projected tracked column.
7. Building the tied emit with the tied rows in the opposite order changes no answer of
   any of the four readers.
8. r2 (conformant) answers identically in all four readers to r2 on the tied emit's
   conformant twin, the same emit with r1's tied rows each replaced by its least value
   and r1's `NULL` write at *t2* removed.
9. `build_versioned_intervals_sql` returns one row per `(record_id, version_start)`, as
   many rows as on the emit without the duplicate, on an emit with an exact duplicate of
   one `history` row and on one with an exact duplicate of one records row (the
   `duplicate_rows` exact shape).
10. `build_versioned_intervals_sql` with a non-empty `records_filter` yields only the
    selected records' versions, and an empty mapping restricts nothing.
11. On every conformant fixture the dimensional, source and base outputs are unchanged
    by the as-of change (the existing dimensional SCD-2 and history-interval tests, once
    on conformant emits, pass unedited by the change).

**Membership through the reader (§ Membership tables through the reader)**

12. Each of `resolve_membership_columns`, `build_membership_events_sql`,
    `build_membership_state_at_sql`, `build_truncated_membership_sql` and
    `build_membership_relation_sql` resolves a table whose property contains `__`
    (`capacity__holders`) and an engine-kind owner's table (`engine__queue`,
    `waiters`): the resolver returns that table's payload columns, each builder its
    rows. (On a conformant emit a composed name finds the same table, so the
    locator is observable only through Claim 13's error.)
13. Each raises `TableNotFoundError` naming the `(owner, property)` pair for an absent
    pair.
14. `Documentation.table_entry` returns the declared entry for a records, a membership
    and the `history` table, and raises `TableNotFoundError` for an undeclared name.
15. The dictionary's structural rewrite of membership `record_id` applies to a junction
    column over `membership__engine__queue__waiters`, and the history and records
    rewrites apply as before; enum options resolve through the entry's `record_kind`; a
    README and manifest rendered over the recipe fixture (as the change finds it; it
    already holds `membership__engine__queue__waiters`) by the code before Decision 7's
    change and by the code after it are byte-identical.

**Membership derivation tests (§ The membership derivations' tests)**

16. The shared membership scaffold passes C1 to C20.
17. Membership-events over `engine__queue.waiters` produces a join at `joined_sim_time`
    and a leave at `left_sim_time` for a closed interval, a join only for an open one,
    and orders a join before a leave at one instant.
18. A reference field resolves to the `member__subject__kind` / `member__subject__id`
    pair and orders by kind then id; a scalar field resolves to its `elem__` column.
19. Membership-state-at over `capacity__holders` contains an interval exactly when
    `joined_sim_time` < horizon and the interval is open or `left_sim_time` ≥ horizon,
    and never projects `left_sim_time`.
20. The truncated membership at *T* drops intervals joined after *T*, masks a
    `left_sim_time` past *T* to `NULL`, and keeps one at or before *T*.
21. The inverted, zero-width and overlapping-duplicate variants each fail exactly the
    conformance check their docstring names, and each membership builder returns on them
    the rows the test states, identical across two runs.
22. The truncated sidecar drops every `slice_only` column of a records entry, one with
    an `enum_domains` entry included, and nothing else; `last_mutation_sim_time` and the
    tracked properties stay declared.
23. A unit-capacity type with the builder's default block loses `capacity__retiring`
    from its truncated sidecar entry and keeps `capacity__allocated`.
24. A records entry with no `slice_only` column, and every non-records entry, passes
    through the truncated sidecar unchanged.

**The recipe world (§ The recipe world)**

25. The recipe fixture passes C1 to C20 and `open_emit`.
26. `fact-from-membership` exports `fact_bed_stay` with one row: `b001`, 0, `p001`,
    2·DAY, 3·DAY, `inpatient`.
27. `fact-fk-via-membership` exports `dim_bed` with `stay_patient_fk` `p001` on `b001`
    and `NULL` on `b002`.
28. `fact-identity-via-thin-dim` exports `fact_bed_wait` keyed `[queue_id, join_index]`
    with `q002` / 0 and `q002` / 1, `patient_key` 0 / 1 and `patient_record_id` `p001` /
    `p002`.
29. `source-junction-from-membership` exports `bed_waits` with two rows on `q002`,
    `p001` with `left_at` set, `p002` with `left_at` `NULL`, and a `join_index` column,
    beside `bed_queues` (2 rows) and `patients` (2 rows).
30. `source-log-only` exports three `waiter_log` rows with `item_type` `bed_wait` and
    `item_id` `q002`: two creates and one destroy.
31. `source-domain-vocabulary` renders `subject_kind` as `person` in `bed_waits` and in
    the `versions` changesets, and the membership source's default `item_type` as
    `bed_queue.waiters`.
32. `base-current-state` exports exactly seven tables, `admission`, `bed`, `doctor`,
    `engine__queue`, `patient`, `staff` and `team`, and `bed` has no
    `prop__capacity__allocated` or `prop__capacity__retiring` column.
33. `base-exclude-kind` exports six tables, no `engine__queue`, and
    `capacity__queue_key` is non-`NULL` on every `bed` and `team` row.
34. `base-rename-table` and `base-rename-descriptions` export `queues` with two rows
    (`q001` serving `team`, `q002` serving `bed`), and `fabulexa-forge compare` of the
    two outputs exits 0.
35. Every recipe of the dimensional, source and base corpora passes its run-and-assert
    and determinism tests.
36. Over the recipe world outside those corpora (stream and corrupt recipes,
    `tests/recipes/test_recipe_conformance.py`,
    `tests/incremental/test_date_dimension.py`, playback's shaped-calendar tests, the
    corrupt-then-base integration test), no test off the ledger fails and no ledgered
    test passes unexpectedly.

**Windowed export (§ Closing the horizon risk)**

37. `pytest --collect-only` of the horizon suite lists no case for a recipe whose
    config sets `base.slice_at` (no `base-slice-at` case).
38. Every generated horizon case passes: each recipe's drip equals its one-shot export,
    and each window is honest at its cutoff, the nine rewritten recipes included.
39. The incremental driver's source `where`-narrowed drip equals the full export on the
    corrected config.

**Small corrections and the ledger (§ Small test-side corrections, § Tests and the
port ledger)**

40. The writer and query-spec tests assert the fixture's seven `history` rows.
41. The two notice tests assert `predicate-value-outside-domain`, the run-twice test
    with the new code's full notice line.
42. `test_dimensional_fk_hop_shadowed_total` passes over `customer` / `order`.
43. The port ledger has no `derivations`, `incremental`, `exporters` or `writers` area,
    and no `recipes` entry for the dimensional, source, base or determinism recipe tests;
    `make check` reports no unexpected pass and no failure.

**Real-emit check (§ Real-emit check)**

44. Each of the six world × mode drips reaches drained after the cadence's window count
    (13 weekly on security-logs, 36 monthly on nhs), and `fabulexa-forge compare
    --tables <its author tables>` of the drained warehouse against its one-shot export
    exits 0.
45. Each case is honest at its mid-tape cutoff.
46. The five QA gates pass on each one-shot export under Decision 15's zero-row
    allowlists.
47. The check's report lists, at the default thread cap, the peak of every window and of
    the one-shot for each of the six cases, in GiB; every one-shot peak is under 4 GiB.
    The diagnosis names the stage that dominates the security-logs source windowed peak,
    with its share of the peak from the stage sampler, and records Decision 21's outcome:
    either fixed in this doc, with every window of every case under 4 GiB on the
    re-measure and every comparison of items 3 and 4 unchanged, or a dated performance
    item due before Doc 5's real-emit check.
48. A second nhs source drip is content-identical to the first.
