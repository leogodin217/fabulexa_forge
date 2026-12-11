---
status: draft
---

# Every declared defect visible in each export mode

A corrupted bundle exports "as well as it can, warts and all". Today four mechanisms
in the export modes hide or mangle defects that `corrupt` declared in `defects.json`.
This design gives each mechanism one rule that holds in every mode, so a student who
exports a corrupted bundle can find each declared defect in the data, and a grader
knows where each one shows. It also fixes the two `duplicate_rows` bugs: base crashes
at the tape's end, and dimensional multiplies rows.

Owner rulings this design implements and does not reopen:

- **S5 (2026-12-11):** every declared defect is visible in each export mode; an
  unresolved reference renders as its raw id.
- **Corrupted-bundle posture:** a corrupted bundle exports as well as it can. A
  **marked** bundle (its `base.json` carries the top-level `forge_corruption` member
  that `corrupt` writes) gets notices where an unmarked bundle raises.
- **S4:** a typo'd-reference-id corrupter comes after this design and builds on its
  raw-id rendering (§ What S4 needs).
- Every published example export peaks under 4 GiB at the default thread cap; every
  memory figure records the host's transparent-huge-pages setting.

---

## Problem

The bundle states the world twice. Each `records__<kind>` row states every column's
value **at the tape's end** (the sole branch's `slice_at`). `history` states **how**
each tracked value got there: one row per change, keyed
`(fork_path, kind, record_id, property, sim_time)`. On a conformant emit the two
agree: the contract's C6 cross-table round-trip says the latest pre-slice `history`
value equals the records cell. `history` strictly increases in `sim_time` within a
series. Every non-NULL reference resolves to exactly one target row (C17), and its
`ref_index__<p>` equals that row's `record_index`.

A corrupt run breaks these statements on purpose and declares each break in
`defects.json`. A synthetic probe ran every operation over a spanning fixture and
exported the result in source, dimensional, base (three configurations), streaming
and a streaming membership feed. It found four mechanisms by which a mode hides or
mangles a declared defect:

1. **An unresolved reference is blanked.** A reference whose target was deleted
   (`delete_rows`) or dangled (`dangle_reference`) has no row in the target kind's
   identity relation. Under a `record_index` or `presentation_id` election, every
   mode translates the id through that relation with an outer join, so the cell
   comes out NULL with nothing saying why:
   - source state columns, junction member ids and event-log `changes` entries;
   - dimensional foreign keys;
   - base's `<p>_key`, and base's `prop__<p>` under the target's `presentation_id`
     election.

   Under `record_index`, which `init` proposes for every kind, the probe showed
   `customer = ''` where the bundle carries `prop__customer = '__dangling__0'` and
   `ref_index__customer = -1`. The source event log's `create` row then dropped the
   reference's entry from `changes` altogether, because a translated NULL reads as
   "no value". Dimensional deliberately keeps a warehouse free of dangling foreign
   keys, so its FK column is NULL as well. Only streaming already falls back to the
   raw id.
2. **A same-instant collision is folded away.** `shift_sim_time` `collide` moves a
   change onto its predecessor's tick, and `duplicate_rows` on `history` repeats a
   tick. Every event-shaped and version-shaped output reads `history` through one
   shared window carry, and every snapshot reads it through one as-of join. Both
   resolve a tie to the least value. The probe's series `placed@00:05,
   dispatched@00:30, delivered@01:00` became `placed@00:05, delivered@00:30`
   (`dispatched` collided onto `delivered`'s tick and lost the tie). The source log
   showed one `update` `placed→delivered`. The `dispatched` state vanished from
   every mode: there was no second entry, no zero-length version and no second
   stream event.
3. **A nulled or mutated tracked cell is hidden** wherever a mode rebuilds tracked
   values from `history`. `null_cells` and `mutate_cells` on a records cell of a
   `history_tracked` column showed only in source state tables and dimensional
   records-grain tables. The source event log, streaming, playback and base all
   reconstruct the value from `history`, which the corrupt run did not touch. The
   converse hides too: a `drop_events` or `freeze_series` of a series' last change
   shows in base's tape's-end table only because base reads `history` there.
4. **`duplicate_rows` breaks two modes.**
   - Base fails at the tape's end with DuckDB `More than one row returned by a
     subquery used as an expression`.
   - Dimensional turned one duplicated `order` row into eight rows of `fact_order`:
     the two copies, then ×2 per joined edge relation.

The same posture explains a fifth gap: the elected-key uniqueness guard refuses
(`ElectedKeyDuplicate`) a nulled or mutated `presentation_id` in base, dimensional
and streaming. A marked bundle then exports nothing at all in those modes.

---

## Solution

One principle, four rules. **An export renders what the bundle states, where the
bundle states it.**

- **References.** A reference renders the bundle's own value for the edge. At the
  tape's end the edge's own records cells are that value: the `prop__<p>` id under a
  `record_id` surface, the `ref_index__<p>` index under `record_index`. Elsewhere
  the id is translated through the target's identity relation. When translation
  finds no target, the id renders verbatim in a column that can hold text. Where the
  column's surface type cannot hold it, the cell is NULL and one notice counts the
  loss. Dimensional renders the raw value in its foreign-key column: a corrupted
  bundle's warehouse carries the corrupted bundle's dangling key.
- **Tape's-end authority.** Every snapshot at or past `slice_at` reads the records
  cells: each row its own, tracked columns included. Every snapshot before
  `slice_at` reads `history`. Outputs whose consumer materializes state from changes
  close with a reconciliation at `slice_at` wherever the two statements disagree:
  - streaming emits a snapshot-read `r` event;
  - tier-1 playback emits an `r` event;
  - the dimensional SCD-2 dimension opens a closing version.

  Outputs that record writes (the source event log, history-grain facts) render
  `history` alone. Their disagreement with the state tables is the lesson.
- **Same-instant ties.** A tied instant expands into one event (or version) per tied
  state, ordered so the as-of winner comes last. Snapshots keep the winner. The
  source log stops suppressing an `update` that changed nothing.
- **`duplicate_rows`.** Every output row is one per bundle row of its grain, and no
  join multiplies it: every edge, lookup and identity relation an output joins is
  one row per `record_id`.

```
corrupted bundle            what each mode renders
─────────────────           ─────────────────────────────────────────────────────
records cells  ─────────▶   snapshots at/after slice_at (source state, base, dim
 (tape's end)               records grain, playback snapshot ≥ slice_at)
                ╲
                 ╲ where they disagree ─▶ closing r (stream, tier 1) / closing
                 ╱                         version (SCD-2 dim)
history rows   ─────────▶   events and versions (log, stream, playback, SCD-2,
 (the trail)                history facts) — each tied state its own event; and
                            snapshots before slice_at
reference cells ────────▶   raw id / raw index at the tape's end; translated or
 + identity relations       id-verbatim elsewhere; NULL + notice only where the
                            column's type cannot hold the id
```

On a conformant emit every rule reduces to today's behavior. Records cells equal the
latest history (C6), so no reconciliation fires. No series ties, so every tie ordinal
is 1. Every reference resolves, and the cell equals the translation (C17). No update
is empty, and no record repeats. Clean exports are byte-identical to today's
(Claims 1–3).

---

## Affected Subsystems

- **Derivations.** Changes in four places:
  - The window carry and its two folds (row-state-events and versioned-intervals)
    expand a same-instant tie into ordered sub-events or sub-versions. The fold
    rows carry a `tie_ordinal`.
  - Row-state-events gains an opt-in reconciliation event (`op` `r`,
    `event_class` 3) at `slice_at`.
  - Versioned-intervals gains an opt-in closing version at `slice_at`.
  - State-at, the truncated records presenter and the end-of-tape entry point read
    the records cells of tracked columns at every horizon past `slice_at`. The
    reference-path and membership-edge relations are one row per anchor `record_id`
    (per `(owner, member)` for a membership edge) on any bundle. A lookup over a
    target's conflicting copies resolves to the least value.
- **Key election (shared rendering).** One shared edge-render rule decides every
  reference cell's value in every mode: cell site, translated site, fall-through,
  unrenderable. The elected-key uniqueness guard becomes a notice on a marked bundle
  in every mode. On an unmarked bundle it still refuses in base, dimensional and
  streaming, as today.
- **Source exporter.**
  - State tables render references from their own cells at the tape's end.
  - Junction member ids and history-valued sites translate, then fall through.
  - The event log's `changes` entries render the raw id. Entry omission and update
    detection compare raw bundle values, not translated ones.
  - The log no longer suppresses an `update` whose diff is empty; it renders
    `changes = {}`. The log orders tie sub-events and stays free of
    reconciliation events.
- **Dimensional exporter.**
  - A foreign key whose target is absent from the destination kind renders the raw
    value instead of NULL.
  - A target present in the kind but outside the destination's population is still
    NULL.
  - Edges, lookups and the FK identity join never multiply a grain row.
  - SCD-2 dimensions open a closing version where the records cells disagree with
    the last version. Versions expand ties.
  - The elected-key guard is a notice on a marked bundle.
- **Base exporter.**
  - At the tape's end every value column reads its own records cell, and
    `<p>_key` reads the `ref_index__<p>` cell. This retires the marked-bundle
    "series-less" fill and its crash.
  - At an earlier horizon `<p>_key` translates, then is NULL with a notice. The
    `prop__<p>` beside it carries the raw id unless the election dropped it.
  - The elected-key guard is a notice on a marked bundle.
- **Streaming exporter.**
  - Whole-tape plays emit closing `r` events for records live at `slice_at` whose
    records cells disagree with their replayed state.
  - Tie sub-events stream as separate `u` events.
  - Reference rendering follows the shared rule (unchanged in effect: streaming
    already falls through).
  - The elected-key guard is a notice on a marked bundle.
- **Playback seam.**
  - Tier-1 events carry `r` (every records row, deactivated included) and tie
    sub-events.
  - `snapshot(T)` for `T ≥ slice_at` reads records cells.
  - The consistency algebra now holds across C6 disagreements and ties. It stays
    conditional on inverted intervals and duplicated records, and gains one
    condition: events stamped after `slice_at`.
  - Tier-2 shapes inherit their mode's rules.
- **Notice channel.** One new code, `reference-unrenderable`. `elected-key-duplicate`
  gains emitters: base, dimensional and streaming on a marked bundle.
- **Corrupter documentation surface.** `defects.json` is unchanged (version 2). The
  defect × mode visibility table below becomes forge's published promise to graders.

## What Doesn't Change

- **`defects.json`.** Schema, version (2), locators, impact codes and ordering are
  unchanged. No corrupter operation changes.
- **The base-format contract and the reader.** Every new read is through the reader;
  `contract/` is untouched.
- **Conformant output.** On a conformant emit every mode's output, notices and exit
  status are byte-identical to today's (Claims 1–3).
- **The as-of rule's winner.** A snapshot below `slice_at` still resolves a tie to
  the least non-NULL value in `VARCHAR` order.
- **Untracked (type-1) columns.** They keep reading the current records cell at every
  horizon, the declared temporal-honesty exception.
- **Lifecycle and derived time columns.** `created_sim_time`, `active`,
  `deactivated_at` and source's `updated_at` (the recorded trail) are computed as
  today. The tape's-end authority rule governs value columns only.
- **The seek phase's `r` events** (stream-playback), their numbering outside `seq`,
  and their `live at T` population. The closing reconciliation is a separate event
  class (below).
- **Membership events and membership snapshots.** Membership tables are their own
  single statement (no history twin), so no reconciliation applies. A repeated
  `join_index` keeps today's field-tail ordering.
- **Dimensional's destination-population closure** for resolved targets (a target
  filtered out of a dimension renders NULL). Also unchanged: the
  fk-into-omitted-table omission on a marked bundle, and the absence of `FOREIGN KEY`
  constraints in every writer.
- **The `column-absent-from-corrupted-bundle` rule** and every config-name site.
- **Base exports no membership tables.** This design does not add them (§ Visibility
  scope).
- **Config grammar.** No author-facing key is added or changed, and `init` proposals
  are unchanged.

---

## Semantics

### Visibility, defined

A declared defect is **visible** in an output when the output, at the place that
renders the defect's location, carries the corrupted bundle's own statement. The
statement can be a value, a row, a row's absence, a time or a column name. A value
forge derived from a *different* statement of the bundle does not count. Concretely:

| Defect location (`defects.json`) | The place that renders it |
|---|---|
| records cell `(table, record_id, column)` | the cell of that column on every output row rendered from that records row at the tape's end; for a reference, also every referencing cell elsewhere that names the edge's target |
| records row | the output row(s) rendered from it (its presence, its copy, or its absence) |
| `history` row `(kind, record_id, property, sim_time)` (post-corruption coordinate) | every event, version or horizoned snapshot value that reconstructs that series at or after that `sim_time` |
| membership row `(record_id, join_index)` / cell | the junction row, membership event or membership-grain row rendered from it |
| column (`schema_drift`) | the output column (its drifted name, type, or absence plus the `column-absent-from-corrupted-bundle` notice) |

A mode **shows** a defect when at least one of its outputs that export the damaged
data makes it visible.

### Visibility scope

A mode can show only data it exports. Three limits follow from a mode's shape, not
from a rendering choice. This design records them and does not change them:

| Limit | Where the defect shows instead |
|---|---|
| Base exports no membership tables | Every membership defect (`distort_intervals`, membership `duplicate_rows`, `delete_rows`, `dangle_reference`, `null_cells`) shows in base only through what it does to records (none), and in every other mode's membership outputs |
| A tape's-end snapshot has no time axis | A `history` defect whose damage lies before `slice_at` shows in base and source state only at an earlier horizon (`slice_at: T`, an incremental window, playback `state(T)`), and in every event or version output |
| An audit log records writes, not table state | A records-cell defect on a tracked column (`null_cells` / `mutate_cells` / `dangle_reference` on a tracked reference) shows in source's state table, not in its event log; the log's replay disagreeing with the state table *is* the lesson |

A config that does not declare the damaged table (a source config with no state
table for the kind, a dimensional config with no table over the property) shows
nothing for it. The defect lives in data the author chose not to export.

### Mechanism 1 — rendering a reference

**Sites.** Every place a mode renders a reference value is one of two sites:

| Site | What is rendered | Where it occurs |
|---|---|---|
| **cell site** | a records reference's value at the tape's end, read from its own records row | source state table at the tape's end (or a horizon past `slice_at`); base at the tape's end; a dimensional FK or lookup hop resolved from a records row (dimensional is horizonless, so every records-row hop is a cell site); the after-image of a streaming / tier-1 `r` reconciliation |
| **translated site** | an id that is not its own records row's tape's-end cell | a value reconstructed from `history` (any event after-image, any horizon before `slice_at`, any SCD-2 version, a point-in-time `as_of` FK); a membership member id; an event-log `changes` value; a dimensional membership FK |

**Unresolved.** An id is unresolved at a translated site when the target kind's
identity relation at that site's horizon has no row for it. That covers four cases:
- the id names no record of the kind (deleted or dangled);
- the id names a record created after the horizon (a point-in-time dangle);
- the row's `ref_kind__<p>` names a kind outside the declared targets;
- an any-kind row's kind is NULL while its id is not (a split pair).

The rendering, for a non-NULL id in elected surface *S* of the kind the row names:

| Site | *S* = `record_id` | *S* = `record_index` | *S* = `presentation_id` |
|---|---|---|---|
| cell site | the `prop__<p>` cell | the `ref_index__<p>` cell | as a translated site (the bundle carries no presentation cell for an edge) |
| translated site, resolved | the id | the target's least `record_index` in the relation | the target's least `presentation_id` in the relation |
| translated site, unresolved, column type `VARCHAR` | the id verbatim | the id verbatim | the id verbatim |
| translated site, unresolved, column type not `VARCHAR` | — (a `record_id` column is always `VARCHAR`) | `NULL`, counted by `reference-unrenderable` | `NULL`, counted by `reference-unrenderable` |

A NULL id renders NULL everywhere. A column's type is fixed at plan time by the
existing rendered-type rule over the declared targets' surfaces: one surface type
gives that type; differing types give `VARCHAR` with a `record_index` rendered as
digits. The data never changes a column's type.

What each mode does with the rule:

| Mode | Cell sites | Translated sites |
|---|---|---|
| **source** | state-table reference columns at the tape's end (a `record_index` column shows `-1` for a dangle and the deleted target's old index for a delete) | junction member `<f>_id` (`BIGINT` under a single-kind `record_index` election → NULL + notice when unresolved; `VARCHAR` when the targets' surface types differ → id verbatim); a state table at a horizon before `slice_at`; every event-log `changes` reference entry (`VARCHAR` JSON text → id verbatim); event-log `item_id` (the audited record's own identity, never unresolved) |
| **base** | `<p>_key` reads the `ref_index__<p>` cell; `prop__<p>` reads the `prop__<p>` cell (`record_id` target surface) | at `slice_at: T` before the tape's end and in incremental windows ending at or before `slice_at`: `<p>_key` → NULL + notice when unresolved; `prop__<p>` keeps the id when shipped, and under a `presentation_id` target election → presentation value or id verbatim (`VARCHAR`) or NULL + notice |
| **dimensional** | an FK whose path ends at a records-row hop: the hop row's `prop__` / `ref_index__` cell per the FK's resolved surface | `via: membership` FKs and point-in-time `as_of` FKs; SCD-2 version FKs |
| **streaming** | the after-image of a closing `r` | every `c`/`u` after-image reference entry and member field (codec `VARCHAR` → id verbatim, today's fallback, now the shared rule) |
| **playback** | tier 1 publishes raw ids (no translation); tier-2 shapes follow source / base | — |

**Dimensional foreign keys** (the warehouse posture, reversed for unresolved
references only):

| Condition | FK column |
|---|---|
| Reference property absent, or a hop before the last is unresolved (the destination kind is unreachable) | `NULL` (today's pathfind posture; the broken hop is visible in an FK into that hop's own dimension when one is declared) |
| Target resolved and in the destination dimension's population | the target's value in the FK's resolved surface (cell site: the cell; translated site: translation) |
| Target resolved but outside the destination's population (a `filter`) | `NULL` (unchanged: an author's modeling choice, not a defect) |
| Target unresolved (no record of the destination kind with that id) | the raw value by the rendering table above |
| `via: membership` member of a different kind | `NULL` (unchanged kind-mismatch posture) |

A corrupted bundle's warehouse therefore contains fact rows whose foreign key matches
no dimension row. The standard orphan check finds them: an outer join from fact to
dimension that keeps unmatched keys. Nothing is fabricated: no unknown-member row and
no sentinel key are added.

**Raw values decide the event log.** An entry's omission from a `create`, join or
leave (`[null, null]` records nothing), and an `update`'s changed-property set,
compare the bundle's raw values before any translation. A dangled untracked
reference therefore logs `"customer": [null, "__dangling__0"]` at `create`. This
fixes the finding where the probe showed the entry missing. Translation is
rendering only.

**The `reference-unrenderable` notice.** It is emitted once per (output table,
column) that renders at least one NULL by the last row of the rendering table. The
notice gives the count of rows, the column's surface, the target kind(s), and the
remedy: an election of `record_id` for the target kind renders every unresolved
reference verbatim. Like `elected-key-duplicate`, it is a data aggregate run after
the compile and before any data is written, and it never changes the output or the
exit status. It fires on any bundle, marked or not: it reports a policy outcome (a
value the column's type cannot hold), not a config error. A rendered unresolved
reference draws no notice. The data shows it, `defects.json` is the answer key, and
a stderr count would hand a student the answer.

**The elected-key guard on a marked bundle.** It applies when a kind's identity
relation under an elected surface is not one-to-one with `record_id`: a
`presentation_id` nulled, mutated, or duplicated-then-mutated.

| Bundle | Source | Base, dimensional, streaming |
|---|---|---|
| marked | `elected-key-duplicate` notice, proceed (today) | `elected-key-duplicate` notice, proceed: a table's own identity column renders each row's own key; every translated site renders the record's least key; a stream's message key is the row's own key (a NULL key is legal on every sink) |
| unmarked | notice, proceed (today) | `ElectedKeyDuplicate` refusal (today) |

### Mechanism 2 — same-instant ties

**Tie order.** All `history` rows of one series at one instant, in a fixed order:
- NULL values first;
- then non-NULL values in descending `VARCHAR` order, so the as-of winner (the least
  non-NULL value) is last;
- byte-identical rows are interchangeable.

The order is a function of the `history` row multiset.

**Sub-events.** For one records row and one instant *t* that drives an event, let
*k* be the largest number of rows any carried tracked property has at *t*. The
carried properties are the projection ∪ change scope. The fold emits *k* events at
*t*, with `tie_ordinal` 1…*k*:

| Condition | Result |
|---|---|
| No carried property has more than one row at *t* (every conformant emit, everywhere) | one event, `tie_ordinal` 1 — today's output |
| Property *p* has *n* ≥ 1 rows at *t* | at sub-event *j*, *p* carries its row *min(j, n)* in tie order — its own sequence, then held at its winner |
| Property *p* has no row at *t* | *p* carries its previous value at every sub-event |
| *t* is the record's creation instant | sub-event 1 is the `c`; sub-events 2…*k* are `u` |
| After sub-event *k* | every carried property holds its as-of winner, so the last sub-event agrees with every snapshot at *t* |

Events at an instant order by
`(event_sim_time, event_class, record_id, <copy order>, tie_ordinal)`. A duplicated
record's copy plays all its sub-events before the next copy at the same
`(event_sim_time, event_class)`. That preserves the existing total order among a
record's copies, with sub-events nested inside each copy.

**Versions.** Versioned-intervals deduplicates boundaries on
`(record_id, sim_time, tie_ordinal)`. Versions 1…*k*−1 at *t* run from *t* to *t*
(zero length), and version *k* runs to the next boundary. A type-2 dimension
therefore shows a collision as a zero-length version. A `history_interval` fact
shows the same zero-length interval.

**Snapshots** (state-at, the truncated presenter, base, source state at a horizon,
playback `snapshot`) keep the as-of winner. That is also the value of the last
sub-event at *t*.

**Per mode.** For `placed@00:05, dispatched@00:30, delivered@00:30` (a collide):

| Mode | Visible form |
|---|---|
| source event log | two `update` rows for one `item_id` at `00:30`: `placed→dispatched` (`tie_ordinal` 1, `delivered` > `dispatched` sorts first) then `dispatched→delivered` |
| streaming | two `u` events at `00:30`, consecutive `seq` |
| playback tier 1 | two `u` events at `00:30`; `snapshot(00:30)` = `delivered` |
| dimensional SCD-2 / `history_interval` | `dispatched` valid `00:30`–`00:30` (zero length), then `delivered` from `00:30` |
| base / source state at a horizon in `[00:30, 01:00)` | `delivered` — a state that arrives an hour early |

**Empty updates.** The source log renders every `update` the fold emits. One whose
audited diff is empty (an exact duplicate tick, or a `drop_events` that brings two
equal values together) is emitted with `changes = {}` and its own `id`. Today the log
suppresses it. On a conformant emit the log's change scope is its audited set, and
consecutive history values differ, so no update is ever empty. The rule changes only
corrupted output: a duplicated audit write shows as an empty audit row. Streaming and
playback already emit such an event, with an after-image identical to the previous
one.

### Mechanism 3 — tape's-end authority

**The tape's end** is the sole branch's `slice_at`. On a conformant emit every
`history` row is at or before it, and every records cell equals the series' latest
value (C6).

**Snapshots.**

| Horizon | Tracked value columns | Untracked value columns | Reference identity cells (`ref_index__<p>`) |
|---|---|---|---|
| exclusive horizon *H* ≤ `slice_at` (a snapshot strictly before the tape's end) | `history` as-of (winner) | current records cell (unchanged) | not read; references translate (translated sites) |
| *H* > `slice_at`, or no horizon (the tape's end) | **the row's own records cell** | current records cell | the row's own cell (cell sites) |

This governs state-at (both entry points), the truncated records presenter at
*T* ≥ `slice_at`, source state tables, base, and playback `snapshot(T)` for
*T* ≥ `slice_at`. Dimensional records-grain and type-1 tables already read the
cells. A tracked column with no series (renamed by `schema_drift`) reads its cell at
the tape's end and NULL before it. That is the special case base handles today,
now the general rule. `history` rows stamped after `slice_at` (only a
`shift_sim_time` `offset` can write one) are past the tape's end. Event outputs
render them at their stamped times; no snapshot absorbs them.

**Reconciliation.** An output whose consumer materializes state from changes closes
with the records cells where they disagree. **Disagree** is defined per records row
over **every history-tracked property of the kind**, whatever the output projects. That
keeps the event set, and playback's `seq`, independent of the projection, as both
already are. An `r` whose disagreement lies only in unprojected properties carries an
unchanged projected image: a snapshot read that changes nothing the consumer sees.
Per property, the as-of value at `slice_at` (inclusive),
cast to the column's sidecar type by the cast base already applies to `history`
values, is distinct (`IS DISTINCT FROM`) from the records cell. A value the cast
cannot read counts as distinct. An any-kind pair compares `(ref_kind__<p>,
prop__<p>)` with the split `history` value.

| Output | Reconciliation | Population |
|---|---|---|
| row-state-events with `reconcile=True` | one event per disagreeing records row: `op` `r`, `event_class` 3, `event_sim_time` = `slice_at`, after-image = the row's cells for every projected property (tracked and untracked), identity as on any event | every records row, deactivated included, each copy of a duplicated record separately |
| streaming state-changes | the fold's `r` events, minus those of a records row that has a `d` (the stream delivered its delete; a snapshot read sees only live rows) | records live at `slice_at` |
| playback tier 1 | the fold's `r` events | every records row (tier-1 state keeps deactivated rows) |
| versioned-intervals with `reconcile=True` (the dimensional SCD-2 dimension) | a closing version from `slice_at`, open-ended, carrying the cells; the previous last version closes at `slice_at`; if the last version already starts at `slice_at`, the closing version is its next tie ordinal | every records row |
| source event log, dimensional `history_point` / `history_interval` facts, journey facts | none — these record writes, and `history` is their whole statement | — |

Ordering:
- `event_class` 3 sorts after `d` (2) at the same instant.
- A closing `r` takes an ordinary position in the whole-tape order and `seq`, unlike
  the seek phase's `r`, which sits outside `seq`.
- Change scope does not govern the reconciliation set or image. An `r` publishes
  state, not change: the seek-phase rule.
- Formats render a closing `r` as they render a seek `r`: JSONL `op: "r"` with the
  full after-image; Debezium `op: "r"`, `before: null`, `source.snapshot: "true"`,
  and `lsn` = the event's own `seq`.

**What it shows**, per defect family:

| Defect | Snapshot at the tape's end | Events / versions | Reconciliation |
|---|---|---|---|
| `null_cells` / `mutate_cells` on a tracked records cell | the corrupted cell | the clean trail | `r` / closing version carrying the corrupted cell |
| `dangle_reference` / `mispoint_reference` on a tracked reference | the dangled / mis-pointed cell (raw) | the clean trail | `r` / closing version with the cell |
| `drop_events` / `freeze_series` of a series' tail, `null_cells` / `mutate_cells` on `history.value` of the latest row | the clean cell | the damaged trail | `r` / closing version restoring the cell: the "late correction" |
| `insert_rows` phantom (cells, no `history`) | the phantom's cloned cells | `c` with NULL tracked values | `r` with the cloned cells |
| a tracked column renamed by `schema_drift` | the cell under its drifted name | NULL (no series) | `r` / closing version with the cell |

**The playback consistency algebra.** The algebra states
`snapshot(T2 − 1) = snapshot(T1 − 1) ⊕ events(T1, T2)`, with ⊕ extended: an `r`
replaces the values of its records row (its copy, on a duplicated record) and keeps
its lifecycle. It holds on every tape whose manifest declares none of the following:

| Condition | Why replay and snapshot differ | Declared by |
|---|---|---|
| an inverted interval (`distort_intervals` `left_before_join`, C10) | the leave replays before its join (unchanged) | the defect's `C10` |
| a duplicated record or membership row | ⊕ keys state on `record_id` / `(record_id, join_index)` (unchanged) | the duplicate's defect |
| a `history` row stamped after `slice_at` | the event replays past the tape's end; no snapshot absorbs it (new) | a `shifted_event_time` defect whose post-corruption `sim_time` exceeds `slice_at` |

C6 disagreements no longer condition it. The closing `r` carries exactly the
difference, so replay to the end equals the tape's-end snapshot on a bundle with any
records-cell or `history` defect. Ties do not condition it either, because the last
sub-event at an instant equals the snapshot. A student who diffs replay against
snapshot finds the reconciliation events. Those are exactly the records rows on which
C6 fails, minus rows the manifest says had no tracked series to compare.

**Incremental.** A window whose end lies past `slice_at` reads records cells; earlier
windows read `history`. The closing `r` belongs to the window containing `slice_at`.
A drip therefore equals its one-shot export, as today.

### Mechanism 4 — `duplicate_rows`

**Root causes.**

| Symptom | Cause |
|---|---|
| Base: `More than one row returned by a subquery` at the tape's end | The marked-bundle fill for a tracked column with no `history` series looks the column's records cell up with a correlated scalar subquery keyed on `record_id`. A duplicated record answers it with two rows, and DuckDB evaluates the subquery for the whole set even when the guarding `EXISTS` is false. |
| Dimensional: one duplicated `order` → eight `fact_order` rows | The reference-path relation reads the anchor kind's records table row by row and joins each hop's records table on `record_id`, so it carries one row per anchor *row* and per target *row*. The engine joins one such relation per FK and lookup column on the grain's `record_id`: 2 grain copies × 2 × 2 (two FK relations) = 8. A duplicated *target* multiplies every row that references it the same way. |

**Designed behavior.**

| Mode | A duplicated records row (exact, near, conflicting) |
|---|---|
| every mode | an output row is one per bundle row of its grain; no join multiplies it |
| source | two state rows; each copy logs its own `create` / `update` / deactivation (unchanged) |
| base | two rows at every horizon, each with its own cells at the tape's end; no correlated lookup back into the records table remains |
| dimensional | a records-grain table carries both copies; every edge, lookup and membership-edge relation is one row per anchor `record_id` (per `(owner, member)` for a membership edge), so a duplicated anchor adds exactly its copy and a duplicated target adds nothing to the rows that reference it; a lookup whose target's copies disagree on the terminal value resolves to the least value (the as-of tie rule), and the target's own dimension shows both copies, a duplicate dimension member |
| streaming / playback | each copy's events in copy order (unchanged) |

Copies of one record always agree on every reference and identity column. No corrupter
value operation writes one: `duplicate_rows` copies them whole, and `mutation` mode
refuses reference columns. So "one row per anchor `record_id`" loses nothing.

### Defect × mode visibility (the grader's table)

Each cell names where the defect is visible under § Visibility, defined. "(scope)"
marks a § Visibility scope limit.

| Operation (class) | Source | Dimensional | Base | Streaming | Playback |
|---|---|---|---|---|---|
| `null_cells` / `mutate_cells`, records, untracked column | state row | records-grain row, type-1 dim | every horizon | every `c`/`u` after-image | events, snapshot |
| `null_cells` / `mutate_cells`, records, tracked column | state row at the tape's end (log: scope) | records-grain row; SCD-2 closing version | tape's end | closing `r` | closing `r`; `snapshot(T ≥ slice_at)` |
| `null_cells` / `mutate_cells`, `history.value` | log entry at that event; state at a horizon after it | SCD-2 version; history facts | horizons after it (tape's end too, if it is no longer the latest row) | `u` after-image; closing `r` when it was the latest | events; snapshot |
| `null_cells` / `mutate_cells`, membership `elem__` | junction row; log join/leave entry | membership-grain row | (scope) | membership event | membership event and snapshot |
| `duplicate_rows`, records (`duplicate_row`, `near_duplicate_row`, `conflicting_duplicate_row`) | two state rows; copies' log rows | two grain rows; duplicate dimension member | two rows | copies' events | copies' events and snapshot rows |
| `duplicate_rows`, `history` | empty `update` (`{}`) at that instant | zero-length version | (scope: snapshot) | second `u` at that instant | second `u` |
| `duplicate_rows`, membership | two junction rows; two join/leave | two grain rows | (scope) | two membership events | two events and rows |
| `delete_rows`, records | row absent; inbound references raw (state); member ids raw or NULL + notice | row absent; inbound FKs raw (dangling) | row absent; inbound `prop__<p>` / `<p>_key` raw at the tape's end | `c`/`u` absent; inbound references verbatim | absent; raw ids |
| `delete_rows`, membership | junction row absent; join/leave absent | grain row absent | (scope) | events absent | absent |
| `insert_rows` (`phantom_row`) | phantom state row; `create` without tracked entries | phantom grain row; SCD-2 closing version | phantom row (tape's end) | phantom `c`; closing `r` | phantom `c`, `r` |
| `schema_drift` | drifted column name / type; `column-absent-from-corrupted-bundle` notice | same | same | same | same |
| `dangle_reference`, records | `-1` / `__dangling__<n>` in state; log entry raw | dangling FK (raw) | `<p>_key` `-1`, `prop__<p>` sentinel | sentinel verbatim; closing `r` if tracked | raw id |
| `dangle_reference`, member id | junction `<f>_id` raw (`VARCHAR`) or NULL + notice (`BIGINT`); log entry raw | membership FK raw or NULL + notice | (scope) | member field verbatim | raw id |
| `mispoint_reference` (`mispointed_reference`, `point_in_time_dangling_reference`) | the donor's key (resolves); at a horizon before the donor's creation the reference is unresolved there: id verbatim (`VARCHAR`) or NULL + notice | FK to the donor; a point-in-time FK before the donor's creation renders by the unresolved rule | donor's key; before the donor's creation `prop__<p>` keeps the id and `<p>_key` is NULL + notice | donor's id or key | donor's id |
| `drop_events` / `freeze_series` | log entries missing; state at horizons | SCD-2 versions missing + closing version; history facts missing | horizons after the gap | `u` missing; closing `r` | events missing; closing `r` |
| `shift_sim_time` `offset` (`shifted_event_time`) | log entry at the shifted time (after `slice_at` if pushed past it) | versions / history facts at the shifted time | horizons | `u` at the shifted time | event at the shifted time |
| `shift_sim_time` `collide` (`tick_collision`) | two `update` rows at one instant | zero-length version | horizons: the early state | two `u` at one instant | two `u`; snapshot = winner |
| `shift_sim_time` `swap` (`reordered_event`) | values in swapped order | versions in swapped order | horizons | `u` values swapped | events swapped |
| `distort_intervals` `overlap` / `gap` / `left_before_join` | junction interval columns; join/leave times | membership-grain interval | (scope) | join/leave at distorted times | membership events; the algebra breaks only for `left_before_join` (declared) |

### What `defects.json` promises a grader

The file is unchanged at version 2. Forge's promise to a grader (workshop's answer key
reads `defects.json`; its port to version 2 is downstream) is this design's table
plus three rules:

1. Every declared defect is visible, by § Visibility, defined, in each mode cell of
   the table that is not marked (scope), provided the export declares the damaged
   table or column.
2. A location maps to output by the bundle's keys:
   - a records locator maps to the output rows rendered from that `record_id` (under
     a `record_index` or `presentation_id` election, through the bundle's own
     `records__<kind>` row);
   - a `history` locator maps to the event or version at its post-corruption
     `sim_time`;
   - a membership locator maps to the `(owner, join_index)` row.
3. A conformant bundle's exports carry nothing in this table: no reconciliation, no
   `tie_ordinal` above 1, no empty `update`, no unresolved reference and no
   `reference-unrenderable` notice.

### What S4 needs from this design

S4 adds an operation that writes a wrong-but-plausible id into a reference. It
inherits four guarantees:

1. **An unresolved id renders raw** at every site where the column can hold it, with
   the same rendering as a dangle (§ Mechanism 1). A typo'd id that resolves by
   accident renders its accidental target, as a mis-point does.
2. **Each encoding renders its own cell at the tape's end.** Under `record_id` the
   `prop__<p>` cell renders, and under `record_index` the `ref_index__<p>` cell. A
   typo written into one encoding therefore shows only under the surfaces that read
   that encoding. S4 decides whether to co-write a typo'd index beside a typo'd id.
   Each choice is rendered faithfully, so S4 states per election what a student sees.
3. **Translated sites read the id.** At every translated site the id decides,
   including history values, member ids and `changes`. A member id, which has one
   encoding, renders raw in `VARCHAR` columns and NULL + `reference-unrenderable` in
   `BIGINT` ones.
4. **The visibility table** gains S4's class as one more row, built by the same
   definition.

---

## Configuration

None. No author-facing key is added, and every behavior is determined by the bundle
and the existing elections.

---

## Interface Contracts

### Derivations

```python
def build_tracked_carry_sql(
    fork_path: str,
    kind: str,
    tracked_props: Sequence[str],
    probes_cte: str,
    probe_time_column: str,
    probe_tie_column: str,
    probe_columns: Sequence[str],
) -> str:
    """The window carry: each probe row's as-of value of every tracked property.

    The kind's `history` rows for `tracked_props` are interleaved with the probe
    rows per `record_id` and ordered by `(sim_time, tie rank)`, where a history
    row's tie rank is its position in its series' tie order at that instant
    (NULLs first, then non-NULL values in descending VARCHAR order — the as-of
    winner last) and a probe's tie rank is its `probe_tie_column` value. A
    history row sorts before a probe at the same instant and same-or-lower
    rank (the inclusive bound), so a probe at `(t, j)` carries, per property,
    that property's row `min(j, n)` of the `n` rows it has at `t`, or its
    previous carried value when it has none. Each value is carried wrapped, so a
    NULL value is a real carry. A probe with `tie_ordinal` 1 at an instant with
    no tie carries exactly today's as-of value.

    Args:
        fork_path: The sole branch.
        kind: The kind whose history is carried.
        tracked_props: The history-tracked properties to carry, bare names.
        probes_cte: SQL of the probe relation (one row per probe).
        probe_time_column: The probe column holding the probe instant (raw ns).
        probe_tie_column: The probe column holding the probe's tie ordinal
            (BIGINT, >= 1).
        probe_columns: The probe columns to pass through unchanged.

    Returns:
        A SELECT emitting exactly one row per probe row: the probe columns, then
        one codec-VARCHAR `prop__<p>` column per tracked property. No ORDER BY.

    Raises:
        ExportError: A name in `tracked_props` is not a history-tracked property
            of `kind`.
    """


def build_row_state_events_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
    record_identity: tuple[str, ...],
    reconcile: bool,
) -> str:
    """The row-state-events fold: per records row, its lifecycle and change events.

    Event sources per records row: one `c` at `created_sim_time`; one `u` per
    `(distinct history sim_time > created, tie ordinal)` of `change_scope`'s
    tracked properties; one `d` at a non-NULL `deactivated_at`; and, when
    `reconcile`, one `r` (event_class 3) at the sole branch's `slice_at` when
    the row's records cells disagree with its as-of value at `slice_at` on any
    history-tracked property of the kind, projected or not, so the event set
    never depends on `properties` (the as-of value cast to the column's sidecar
    type, `IS DISTINCT FROM` the cell; an uncastable value disagrees; an
    any-kind pair compares kind and id). At an instant where a carried tracked
    property has `k > 1` history rows the fold emits `k` events with
    `tie_ordinal` 1..k (at the creation instant the first is the `c`), each
    after-image carrying every property's tie-order row `min(j, n)`; the last
    sub-event's after-image equals the as-of value. An `r` after-image is the
    row's records cells for every projected property, cast to codec VARCHAR.

    Output columns: `record_id`, `event_sim_time`, `event_class`, `op`,
    `tie_ordinal`, then `presentation_id` when the kind carries it, the
    `record_identity` columns, and one `prop__<p>` per projected property in
    sidecar order (an any-kind property followed by its `ref_kind__<p>`).
    `row_ordinal` follows `tie_ordinal` when `with_row_ordinal`.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        properties: The after-image projection, bare property names.
        change_scope: The properties whose history change points drive `u`.
        ordered: Whether the SELECT carries the fold's ORDER BY
            `(event_sim_time, event_class, record_id[, row_ordinal], tie_ordinal)`.
        with_row_ordinal: Whether to carry the per-record row ordinal that tells
            a repeated record's copies apart.
        record_identity: Identity columns carried from the event's own records
            row (a subset of `record_index`, `origin`, `origin_number`).
        reconcile: Whether to emit the `slice_at` reconciliation events. True for
            streaming and tier-1 playback, including the seam's event-count
            fold, so a bounded head's `seq` counts the `r` events before its
            bound; False for the source event log.

    Returns:
        A complete SELECT of the fold.

    Raises:
        ExportError: A name in `properties` or `change_scope` is not a property
            of `kind`, or `record_identity` names a column outside the allowed
            subset or absent from the kind's table.
    """


def build_versioned_intervals_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    tracked_properties: frozenset[str],
    records_filter: Mapping[str, str | list[str]],
    *,
    reconcile: bool,
) -> str:
    """One row per (record_id, version) interval over a set of tracked properties.

    Version boundaries are the union of the properties' change points,
    deduplicated on `(record_id, sim_time, tie_ordinal)`; at an instant with a
    `k`-row tie, versions 1..k-1 are zero-length (`version_start` =
    `version_end` = t) and version k runs to the next boundary. Each property's
    value is its tie-order row `min(j, n)` at the boundary, read through the
    window carry. When `reconcile`, a record whose records cells disagree with
    its last version's values on any of `tracked_properties` (the disagreement
    rule of `build_row_state_events_sql`) gets a closing version from
    `slice_at`, open-ended, carrying the cells; the prior last version closes at
    `slice_at`, and a last version already starting at `slice_at` is followed
    at the next tie ordinal.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        tracked_properties: The history-tracked properties to version.
        records_filter: The records-row restriction (a semi-join; adds no row).
        reconcile: True for the dimensional SCD-2 wide reconstruction; False for
            the `history_interval` grain.

    Returns:
        A SELECT of `record_id`, `version_start`, `version_end` (NULL when
        open), `tie_ordinal`, then one `prop__<p>` per tracked property.

    Raises:
        ExportError: A name in `tracked_properties` is not history-tracked on
            `kind`.
    """


def build_reference_path_sql(
    fork_path: str,
    anchor_kind: str,
    hops: Sequence[ReferenceHop],
    terminal_projection: str,
) -> str:
    """The reference-path relation: exactly one row per anchor record_id.

    One hop per reference column, joining the target kind on `record_id` (and,
    for an any-kind hop, the previous row's kind column). The relation is one
    row per anchor `record_id` on any bundle: a repeated anchor record's copies
    agree on every reference column, and each hop reads its target kind
    deduplicated on `record_id`. A `record_id` terminal is the target's id; a
    `prop__<property>` terminal (lookup) over a target whose copies disagree
    resolves to the least value in VARCHAR order. A hop's `prop__` and
    `ref_index__` cells are carried to the caller when it renders a cell site
    (the last hop's row at the tape's end). A broken chain resolves NULL.

    Args:
        fork_path: The sole branch.
        anchor_kind: The kind the chain starts from.
        hops: The resolved hops; empty for the zero-hop case.
        terminal_projection: 'record_id' (fk) or 'prop__<property>' (lookup).

    Returns:
        A SELECT producing (record_id, resolved[, resolved_index]) with one row
        per anchor record_id; `resolved_index` (the last hop row's
        `ref_index__` cell) is present for a 'record_id' terminal with at least
        one hop. No ORDER BY.

    Raises:
        ExportError: `terminal_projection` is neither 'record_id' nor
            'prop__<p>'.
    """


def build_membership_edge_sql(
    fork_path: str,
    membership: TableSpec,
    member_field: str,
    member_kind: str,
    where_predicate: Mapping[str, str | list[str]],
) -> str:
    """The membership-edge relation: one row per distinct (owner, member) pair.

    Narrows the located membership table to `member__<field>__kind` =
    `member_kind` and the author's `where_predicate`, and projects the owner
    `record_id` and `member__<field>__id` as `resolved`, DISTINCT. An owner
    bound to several distinct members still yields several rows (the author's
    `where` governs that fan-out); a repeated membership row adds none.

    Args:
        fork_path: The sole branch.
        membership: The located membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The destination kind the member must be.
        where_predicate: The author's `elem__` predicate.

    Returns:
        A SELECT producing (record_id, resolved). No ORDER BY.

    Raises:
        ExportError: `member_field` is not a reference field of the table.
    """
```

The state-at entry points and the truncated records presenter keep their signatures.
Their contract gains the tape's-end rule (§ Mechanism 3): at an exclusive horizon past
`slice_at`, or with no horizon, every value column reads the row's own records cell.

### Key election (shared edge rendering)

```python
@dataclass(frozen=True)
class EdgeRender:
    """One reference column's rendering, composed into a mode's SELECT.

    Attributes:
        joins: LEFT JOIN clauses the expression needs (empty at a cell site
            under `record_id` or `record_index`).
        expr: The SELECT-list expression rendering the value, ending in no
            alias.
        unrenderable: A boolean SQL predicate, over the same joins, true exactly
            on rows whose value renders NULL by the unrenderable rule (an
            unresolved non-NULL id in a column whose type cannot hold it); the
            literal `FALSE` when the column is VARCHAR.
        column_type: The column's plan-fixed type (the rendered-type rule).
    """


def build_edge_render(
    sidecar: Sidecar,
    fork_path: str,
    target_kinds: tuple[str, ...],
    surfaces: Mapping[str, KeySurface],
    id_expr: str,
    kind_expr: str | None,
    index_cell_expr: str | None,
    horizon_ns: int | None,
    alias: str,
) -> EdgeRender:
    """Render one reference column by the shared rule, in every mode.

    At a cell site (`index_cell_expr` given: the edge's own records row at the
    tape's end) a `record_id` surface renders `id_expr` and a `record_index`
    surface renders `index_cell_expr`; a `presentation_id` surface translates.
    At a translated site (`index_cell_expr` None) the id translates through
    the target kind's identity relation at `horizon_ns` (one row per
    `record_id`, its least key); an unresolved non-NULL id renders verbatim
    when `column_type` is VARCHAR and NULL otherwise. A NULL id renders NULL.
    A row whose `kind_expr` names a kind outside `target_kinds` is unresolved.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        target_kinds: The column's declared targets (one for a fixed reference).
        surfaces: Each target kind's resolved surface.
        id_expr: SQL of the id-space value (VARCHAR).
        kind_expr: SQL of the row's target-kind column for an any-kind edge or a
            member field; None for a fixed reference.
        index_cell_expr: SQL of the edge's own `ref_index__` cell at a cell
            site; None at a translated site.
        horizon_ns: The site's exclusive horizon; None for the tape's end.
        alias: A unique alias prefix for the joins.

    Returns:
        The EdgeRender.

    Raises:
        ExportError: `surfaces` names a kind outside `target_kinds`. (An empty
            `target_kinds` is legal: every non-NULL value is unresolved and the
            column is VARCHAR.)
    """


@dataclass(frozen=True)
class UnrenderableSite:
    """One translated site whose column type cannot hold an unresolved id.

    Attributes:
        table: The output table name (after `rename`).
        column: The output column name (after `rename`).
        surface: The column's rendered surface.
        target_kinds: The column's declared targets.
        count_sql: A SELECT returning one BIGINT: the rows whose
            `EdgeRender.unrenderable` predicate holds.
    """


def check_elected_key_unique(
    emit: Emit,
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
    context_label: str,
    notice_sink: NoticeSink,
) -> None:
    """Guard an elected surface's identity relation as a bijection on record_id.

    Counts rows, distinct record_ids, distinct values and NULL values. When the
    three counts agree and no value is NULL, does nothing. Otherwise, on a
    marked bundle (`emit.sidecar.forge_corruption` non-empty) delivers one
    `elected-key-duplicate` notice naming `context_label`, the surface and the
    four counts, and returns so the export proceeds; on an unmarked bundle
    raises.

    Args:
        emit: The open emit.
        relation_sql: SQL projecting (record_id, <surface>) over the whole kind.
        surface: The elected surface.
        context_label: The table, edge or kind the guard names.
        notice_sink: The caller's required notice sink.

    Raises:
        ElectedKeyDuplicate: The relation is not a bijection and the bundle is
            unmarked.
    """


def report_unrenderable_references(
    emit: Emit,
    sites: Sequence[UnrenderableSite],
    notice_sink: NoticeSink,
) -> None:
    """Deliver one `reference-unrenderable` notice per site with a NULL rendering.

    Each site carries the output table, column, surface, target kinds and the
    SQL counting rows whose `EdgeRender.unrenderable` predicate holds. Sites are
    counted in output order (tables in declared order, columns in output
    order); a site with zero such rows delivers nothing. Runs after the compile
    and before any data is written. Never raises on a count; never changes
    output.

    Args:
        emit: The open emit.
        sites: The plan's translated sites whose column type is not VARCHAR.
        notice_sink: The caller's required notice sink.

    Raises:
        RunDatabaseError: A count query fails in DuckDB.
    """
```

### Notices

| `code` | Emitted by | Message |
|---|---|---|
| `reference-unrenderable` (new) | source, base, dimensional, the source horizon compile and tier-2 playback (any bundle) | `table '<t>' column '<c>': <n> reference(s) name no <kind> record at this horizon and the column's surface '<surface>' (<type>) cannot hold their id; rendered NULL. Elect record_id for <kind> to render them verbatim` |
| `elected-key-duplicate` (extended) | source (any bundle, unchanged); base, dimensional, streaming (marked bundle) | the existing text; base, dimensional and streaming append `; the export proceeds with the emit's rows as they are` |

### Streaming and playback events

`StreamEvent.op` and the tier-1 `PlaybackEvent.op` admit `r` from a whole-tape play.
`StreamEvent` already admits it from seek. A closing `r` carries `event_sim_time` =
`slice_at`, a full after-image, its elected message key, and an ordinary `seq`. The
tier-1 event row gains `tie_ordinal` (`BIGINT`, 1 on every conformant event), placed
after `event_class`. Streaming publishes no `tie_ordinal`, because `seq` already
orders sub-events.

---

## Validation Rules

No parse-time rule changes, and no config key is added. Business rules:

| Rule | Before | After |
|---|---|---|
| `ElectedKeyDuplicate` (base, dimensional, streaming) | refuses on any bundle | refuses on an unmarked bundle; on a marked bundle, `elected-key-duplicate` notice and proceed |
| An unresolved reference | silent NULL (base, dimensional, source translated); id verbatim (streaming) | raw by § Mechanism 1; `reference-unrenderable` notice only where the column type cannot hold the id |
| Every other refusal | — | unchanged |

---

## Decisions

1. **"Visible" means the output carries the bundle's own statement at the defect's
   location, within the data the mode exports.**
   - Lost: "every mode shows every defect in its default output". Base has no
     membership tables and a snapshot has no time axis, so meeting that would need
     a fabricated membership table or a time column.
   - Lost: "a notice per defect". A notice is not data, and it would hand a student
     the answer key.
   - The definition is mechanical, so the real-emit check can assert it per defect.
   - Would change the call: a ruling that base must carry membership tables.
     Escalation 2 asks control to confirm the reading.

2. **At the tape's end a reference renders its own cells: the id under `record_id`,
   `ref_index__` under `record_index`.**
   - Lost: translating everywhere and falling back to the cell only when the
     translation misses. That has two rules for one site, and it hides an edge whose
     two encodings disagree, which S4 needs to see.
   - Lost: never reading `ref_index__`. That rule existed because the cell is wrong
     before the tape's end. It is right at the tape's end, and on a conformant emit
     it equals the translation (C17).
   - Would change the call: a contract change that drops `ref_index__`.

3. **At a translated site an unresolved id falls through verbatim in a `VARCHAR`
   column and is NULL with a notice otherwise.** (Escalation 1.)
   - Lost: widening the column to `VARCHAR` on a marked bundle. The schema would
     depend on the marker, and the integer-keyed shape `record_index` stands for
     would be lost exactly where its dangling-FK lesson lives.
   - Lost: a bundle-wide id → index lookup assembled from other rows' `ref_index__`
     cells. Its coverage would depend on unrelated rows: a member dangle would
     render `-1` only if some records reference was dangled toward the same kind.
   - Lost: a typed sentinel. That is fabrication.
   - Would change the call: an owner ruling that the raw id must appear even at the
     cost of a column type.

4. **Dimensional renders the raw value in its FK column; a target filtered out of a
   dimension stays NULL.**
   - Lost: an unknown-member row (Kimball's `-1 / Unknown`). It fabricates a
     dimension row and key, a new Principle-3 exception, and it hides the defect
     behind a conformed pattern.
   - Lost: NULL FK plus a degenerate raw-id column. A NULL FK is indistinguishable
     from "no reference", and the raw column exists only if the author declared one.
   - The dangling key teaches the orphan check, the most-taught warehouse
     data-quality check. No writer declares FOREIGN KEY constraints, so loads
     succeed.
   - Would change the call: a dimensional writer that enforces FK constraints.

5. **No notice for a rendered unresolved reference; one notice per column for an
   unrenderable one.**
   - Lost: a notice per unresolved column. The data already shows the defect, and a
     count on stderr is the answer key.
   - The unrenderable case loses a value the bundle has. That is a policy outcome
     the author must hear, the same reason the `slice_only` omission is announced.
   - Would change the call: a consumer that needs an unresolved-reference inventory
     separate from `defects.json`.

6. **The elected-key guard is a notice on a marked bundle in every mode.**
   - Lost: keeping the refusal. A marked bundle would export nothing in three modes,
     which contradicts the owner's corrupted-bundle posture.
   - Lost: a notice on every bundle. That reverses a deliberate refusal on clean
     bundles, beyond this design.
   - Would change the call: an owner ruling that base, dimensional and streaming
     should match source on unmarked bundles too.

7. **Tape's-end authority: a snapshot at or past `slice_at` reads each row's own
   records cells, tracked columns included; earlier snapshots read `history`.**
   - Lost: `history` everywhere. Records-cell defects on tracked columns are then
     visible at no horizon in base, streaming or playback.
   - Lost: the cell for a class of columns at every horizon. The cell is wrong
     before the tape's end.
   - Lost: per-mode choices. They break tier-2 bridging (a base or source shape must
     equal its mode's `slice_at` export).
   - Cost: base no longer shows a dropped tail event at the tape's end. It shows it
     at any horizon after the drop, and every event and version output shows it.
   - Would change the call: a contract change that makes records cells
     history-derived.

8. **Reconciliation closes every output whose consumer materializes state: streaming
   (live records), tier-1 playback (every row) and SCD-2 dimensions. The source log
   and history facts render `history` alone.**
   - Lost: no reconciliation. Records-cell defects would be invisible in streaming,
     and the playback algebra would fail on every C6 defect.
   - Lost: a full closing snapshot of every record. It changes every clean stream
     and doubles small ones.
   - Lost: a `u` at `slice_at`. It claims a change happened then; `r` is the
     snapshot-read op the formats already render.
   - Lost: reconciliation in the audit log. A real audit log does not record an
     out-of-band write, and its replay disagreeing with the state table is the
     lesson.
   - Streaming drops the `r` of a record it deleted, because its `d` is a delete.
   - Would change the call: loom asks that whole-tape plays never carry `r`
     (Escalation 3).

9. **History rows after `slice_at` are events past the tape's end. Event outputs
   render them; snapshots do not absorb them; the algebra gains a declared
   condition.**
   - Lost: snapshots past the slice that apply them on top of the cells. A
     tape's-end snapshot would then show a value the records table does not hold,
     and a drip's windows would need to extend past `slice_at`.
   - Would change the call: a corrupter that writes post-slice rows on purpose as a
     lesson in snapshots.

10. **Disagreement is a typed comparison**: the `history` value cast to the sidecar
    type, `IS DISTINCT FROM` the cell, with a failed cast counting as distinct.
    - Lost: comparing codec text. `CAST(cell AS VARCHAR)` and the producer's codec
      can differ in text for one value (float formatting), which would raise a
      spurious `r` on a clean emit.
    - Base already relies on this cast for every `history` value.
    - Would change the call: a clean real emit showing any reconciliation (Claim 2
      measures it).

11. **Ties expand into sub-events with the as-of winner last; snapshots keep the
    winner.**
    - Lost: ordering ties by emit row order. That is not a function of the bundle.
    - Lost: carrying tied values as an array in one event. That changes column
      types.
    - Lost: a notice. It is not visible in the data.
    - Lost: the winner first. The last sub-event would then disagree with the
      snapshot at that instant, which breaks the algebra and the versions/state-at
      agreement.
    - Would change the call: an owner ruling that a collision should keep the
      corrupt run's pre-shift order. That is unrecoverable from the bundle.

12. **One path for tie expansion: the carry always ranks tied rows. There is no
    per-kind tie detection.**
    - The plan's principle is "working before fast"; detection adds a second fold
      path to test on every consumer.
    - The real-emit check measures the source and streaming peaks against the
      4 GiB bound and today's published figures.
    - Would change the call: a measured peak over 4 GiB, or more than 10% above
      today's figure, on a published world. The named remedy is to compose the
      ranking only for kinds whose `history` has a tie (one count per kind, the
      copy-rank detection precedent).

13. **The source log renders every fold update, including an empty one as
    `changes = {}`.**
    - On a conformant emit the log's change scope is its audited set, so suppression
      never fires there. Suppression hides only corrupted writes: exact duplicate
      ticks and the equal-neighbor rows `drop_events` leaves.
    - Lost: rendering `[v, v]` for the written property. That needs a per-property
      "written here" flag through the carry, widening the stage that already
      dominates a source export's peak.
    - Would change the call: a measured peak budget that admits the flag.

14. **`duplicate_rows`: every output row is one per grain row; every joined relation
    is one per `record_id`. The base crash fix lands first in its minimal form.**
    - Sprint 1 makes the series-less fill read one value per record (least, the
      tie rule). Sprint 4 removes the fill entirely under the tape's-end rule.
    - Lost: waiting for sprint 4. The brief schedules the crash first.
    - Lost: making the copies unique by `copy_rank` in every join. Copies agree on
      every column a join reads, so deduplication loses nothing.
    - Would change the call: a corrupter that rewrites reference or identity
      columns of one copy.

15. **`defects.json` stays at version 2; the visibility table is the grader's
    promise.**
    - Lost: per-mode locations in the manifest. The manifest is mode-agnostic and
      written before any export; per-mode locators would couple `corrupt` to every
      export config.
    - Would change the call: workshop's version-2 port needs a machine-readable
      visibility table, which would be added as a published artifact.

16. **The real-emit check runs on nhs and security-logs.**
    - nhs covers `presentation_id` elections, multi-hop dimensional paths, SCD-2,
      collections and all four example configs.
    - security-logs covers `record_index` everywhere and is the widest emit, the
      peak driver.
    - Lost: retail. Its coverage overlaps nhs, and it does not drive the peak.

17. **Sprint cut** (below):
    - Duplicates first, because the crash goes first.
    - References next: they reach every mode but no shared fold.
    - Ties before authority: both rewrite the fold, and ties change only ordering
      while authority adds an event class and changes snapshots.
    - Lost: one sprint for both fold changes. That is too large to gate well.

### Escalations to control

1. **Unrenderable references (kind 1: narrows the S5 ruling's text).**
   - Under a `record_index` election, or a non-`VARCHAR` `presentation_id`, a
     `BIGINT` column cannot hold the raw id. This happens at a translated site: a
     junction member id, a value reconstructed before the tape's end, a dimensional
     membership or point-in-time FK. The bundle carries no index for that id.
   - The options are those of Decision 3:
     - **NULL + `reference-unrenderable` (recommended).** The kind half of a member
       pair still shows the break, and electing `record_id` shows the raw id.
     - Widen such columns to `VARCHAR` on a marked bundle. The schema then follows
       the marker.
     - A bundle-wide index lookup. Coverage then depends on unrelated rows.
   - Impact: source exports with junctions (the init default elects `record_index`)
     show deleted or dangled members as NULL plus one notice.
2. **The visibility scope (kind 1 / 4).**
   - Three (defect, mode) pairs are visible only outside the mode's default output:
     - membership defects never show in base, which exports no membership;
     - `history`-tail defects show in base only at a horizon;
     - records-cell defects on tracked columns show in source's state tables, not
       its event log.
   - **Recommendation: confirm "visible wherever the mode exports the damaged data"
     as the ruling's reading.** Base membership tables would be their own feature.
3. **Whole-tape plays may carry `r` (kind 3: consumers read a new op outside
   seek).**
   - On a corrupted bundle a stream, mixer feed or tier-1 play can end with `r`
     events. Loom and the mixer already apply `r` from seek.
   - **Recommendation: accept.** Alternatives: no reconciliation, which loses
     records-cell visibility in streaming and the algebra's C6 coverage; or a `u`,
     which misstates a change.

---

## Evidence and the real-emit check

Every behavior change is proven on a synthetic fixture emit built with forge's own
builder. The starting point is the probe's spanning fixture (orders, parcels,
customers, couriers with a capacity collection, an engine queue with waiters,
decisions), extended as each sprint needs: a tracked reference, an any-kind
reference, a duplicated target, a tie at a creation instant, a post-slice row. Each
test kills a mutant that restores today's behavior.

**The real-emit check** is the standing step and runs before the fold. Worlds:
`nhs` and `security-logs` from `~/.cache/forge-control/emits/4a284c048/`. Each run
goes through `~/.claude/handoffs/control2/gate --exclusive`, one at a time, after a
synthetic run of the same commands. It must show:

1. **Corrupt every operation.** `tools/every_operation.py` writes a corrupted bundle
   and its `defects.json` per world. The world's packed `corrupt.yaml` runs too.
2. **Export the corrupted bundle in every mode** with the world's example configs:
   source, dimensional, base (tape's end and one `slice_at` before it, chosen
   between two declared `history` defects) and streaming (JSONL). A checker, first
   proven on the fixture with a mutant killed, asserts for every declared defect the
   visible form its class has in the visibility table. Each (defect, mode) pair is
   either found or listed against a scope limit.
3. **Export the clean world** in the same modes and assert:
   - zero `r` events;
   - no `tie_ordinal` above 1 in a tier-1 dump;
   - no empty `update` in the source log;
   - no `reference-unrenderable` notice;
   - no closing SCD-2 version.
4. **Determinism.** A second run of every export is byte-identical, notices
   included.
5. **Peaks.** Every export's peak RSS is under 4 GiB at the default thread cap, with
   `cat /sys/kernel/mm/transparent_hugepage/enabled` recorded beside each figure.
   Source and streaming peaks are compared with today's published figures for
   Decision 12's trigger.

## Proposed sprint cut

| Sprint | Scope | Shared surfaces → gate |
|---|---|---|
| **1. `duplicate_rows`** (S) | Base's series-less fill reads one value per record (the crash). Dimensional's reference-path, lookup and membership-edge relations are one row per anchor; a lookup over disagreeing target copies takes the least value. Fixtures: a duplicated anchor, a duplicated target (exact and conflicting), a duplicated binding, base at the tape's end | derivations → full `gate make check` |
| **2. Unresolved references** (M) | The shared edge render (cell sites, translation, fall-through, unrenderable) in source (state, junction, log; raw-value omission and diff), base (`<p>_key` from the cell at the tape's end), dimensional (raw FK, population closure unchanged), streaming (the shared rule), tier-2 shapes. The `reference-unrenderable` notice. The elected-key guard as a notice on marked bundles | election, every exporter → full `gate make check` |
| **3. Same-instant ties** (M) | Tie order and `probe_tie_column` in the carry; `tie_ordinal` in row-state-events and versioned-intervals; the log's ordering and empty `update`; streaming and playback ordering; zero-length versions | derivations → full `gate make check` |
| **4. Tape's-end authority** (M–L) | Records-cell snapshots past `slice_at` (state-at, truncated presenter, base, source state, playback `snapshot`); removal of base's series-less fill; `reconcile` in row-state-events (streaming live rows, tier-1 every row) and versioned-intervals (SCD-2); the `r` op in whole-tape plays; the algebra's new condition; incremental agreement | derivations, playback → full `gate make check` |
| **Real-emit check, then fold** | § Evidence, on the final tree of sprint 4 | `gate --exclusive`, one run each |

---

## Claims

1. On a conformant emit, every mode's output, notice sequence and exit status are
   byte-identical before and after this design. That covers source, dimensional,
   base (every horizon), streaming (both formats), the incremental driver, and
   playback tiers 1 and 2.
2. On a conformant emit no reconciliation `r` event and no closing SCD-2 version is
   produced. Every fold row has `tie_ordinal` 1. No `reference-unrenderable` notice
   fires.
3. On a conformant emit, no update in the source event log has an empty diff, so
   removing suppression changes no output.
4. A `dangle_reference` on a records reference renders, at the tape's end, the
   sentinel id under a `record_id` surface and `-1` (the `ref_index__` cell) under
   `record_index`. This holds in source state tables, base (`prop__<p>` and
   `<p>_key`) and dimensional FKs.
5. A `delete_rows` of a referenced record renders each inbound records reference, at
   the tape's end, as the deleted record's id (`record_id`) or its last
   `record_index` (`record_index`), in source, base and dimensional.
6. At a translated site an unresolved non-NULL id renders verbatim in a `VARCHAR`
   column. That covers a source log `changes` entry, a streaming after-image entry
   or member field, and a junction member column over mixed surfaces. In a
   non-`VARCHAR` column it renders NULL and draws exactly one
   `reference-unrenderable` notice per (table, column) with the correct count.
7. The source event log's `create` row of a record whose untracked reference was
   dangled carries `"<p>": [null, "<raw id>"]`.
8. A dimensional FK whose target is absent from the destination kind renders the raw
   value. A target present but outside the dimension's `filter` still renders NULL.
9. On a marked bundle a nulled or mutated `presentation_id` under a
   `presentation_id` election draws `elected-key-duplicate` and exports in base,
   dimensional and streaming. On an unmarked bundle the same condition still raises
   `ElectedKeyDuplicate` there.
10. A `tick_collision` yields, for the record, one event per tied state at that
    instant: two source `update` rows, two streaming `u`, two tier-1 `u`, and one
    zero-length SCD-2 / `history_interval` version. The last sub-event's
    after-image equals `snapshot` at that instant.
11. An exact duplicate `history` row yields a second event at its instant. In the
    source log that event is an `update` with `changes = {}` and its own `id`.
12. Tie sub-events are ordered by the tie order (NULLs first, values descending, the
    least non-NULL last). On a duplicated record, each copy's sub-events are
    contiguous and copies keep their existing relative order.
13. At the tape's end (no horizon, or a horizon past `slice_at`), source state, base,
    and playback `snapshot` render a tracked column's records cell. That covers a
    `null_cells` / `mutate_cells` defect, and a series-less renamed column. Before
    `slice_at` they render the `history` as-of value.
14. A records row whose tape's-end cells disagree with its as-of state at `slice_at`
    yields exactly one `r` at `slice_at` (`event_class` 3) in tier-1 playback. It
    yields one in streaming too, unless the stream delivered the row's `d`. Its
    after-image is the row's cells, and it holds an ordinary `seq` position.
15. A dimensional SCD-2 dimension shows a closing version from `slice_at` for every
    record whose cells disagree with its last version. A `history_interval` fact
    does not.
16. The playback consistency algebra holds on a corrupted tape carrying every
    records-cell, `history`, phantom and tie defect. It fails only where the
    manifest declares an inverted interval, a duplicated row, or a `history` row
    past `slice_at`.
17. A drip of a corrupted bundle equals its one-shot export in base and source,
    notices included, with the closing `r` in the window containing `slice_at`.
18. Base exports a bundle carrying a duplicated records row at the tape's end
    without error, one output row per records row. Sprint 1 achieves this in the
    minimal form; sprint 4 keeps it with the fill removed.
19. A dimensional export of a bundle carrying one duplicated anchor record has
    exactly one extra row in that anchor's records-grain tables. A duplicated target
    record adds no row to any table that references it. A lookup over its
    disagreeing copies renders the least value.
20. Every behavior in Claims 4–19 is proven on a synthetic fixture emit, each test
    killing a mutant that restores today's behavior.
21. The real-emit check on nhs and security-logs (§ Evidence):
    - finds every declared defect of the every-operation run in each mode cell of
      the visibility table not marked as a scope limit;
    - shows clean exports free of every Claim-2 artifact;
    - repeats byte-identically;
    - peaks under 4 GiB at the default thread cap, with THP recorded.
