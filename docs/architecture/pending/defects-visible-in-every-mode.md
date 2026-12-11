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
- **Control rulings on this design (2026-12-11).**
  - Escalation 1, ruled by the owner: an orphan in an integer-surface column renders
    the real orphan key that the corrupter keeps for every id it orphans. Export
    invents nothing (§ Mechanism 1).
  - Escalation 2: the visibility scope reading is accepted (§ Visibility scope).
  - Escalation 3: `r` events in whole-tape plays are accepted.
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
  finds no target, the id renders the orphan key the corrupter recorded for it:
  `delete_rows` keeps the deleted record's keys, and `dangle_reference` mints `-1`
  beside its sentinel id. Both are written into `base.json`'s `forge_corruption`
  entry and named in `defects.json`. Failing that, the id renders verbatim in a
  column that can hold text. A NULL with a notice remains only for orphans no corrupt
  run recorded (hand edits) and two narrow corrupter cases. Dimensional renders the
  orphan key in its foreign-key column: a corrupted bundle's warehouse carries the
  corrupted bundle's dangling key.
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
reference cells ────────▶   raw id / raw index at the tape's end; elsewhere
 + identity relations       translated, else the orphan key the corrupter
 + orphan_keys (base.json)  recorded, else id-verbatim; NULL + notice only for
                            an orphan no corrupt run recorded
```

On a conformant emit every rule reduces to today's behavior. Records cells equal the
latest history (C6), so no reconciliation fires. No series ties, so every tie ordinal
is 1. Every reference resolves, and the cell equals the translation (C17). No update
is empty, and no record repeats. Clean exports are byte-identical to today's
(Claims 1–3).

---

## Affected Subsystems

- **Corrupters.**
  - `delete_rows` and `dangle_reference` record an orphan key for each id they
    orphan. `dangle_reference` mints a presentation key where the target kind carries
    one of a `VARCHAR` or integer type, and the sentinel's *n* is chosen so that key
    is absent too.
  - The base-emit writer writes the run's `orphan_keys` into its `forge_corruption`
    entry.
  - `defects.json` moves to version 3: `deleted_row` (records) and
    `dangling_reference` defects carry `orphan_key`.
  - A chained run counts earlier orphans in `insert_rows`' id universe and its index
    high-water mark, and refuses a marker with conflicting orphan keys.
- **Reader.** It parses `orphan_keys` in every `forge_corruption` entry and exposes
  their union as `Sidecar.orphan_keys`. A malformed or conflicting list is a
  malformed marker and refuses, as today.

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
  reference cell's value in every mode. A cell site reads its own cell. A translated
  site takes the key at the horizon, else a later record's key, else the recorded
  orphan key, else the id verbatim in a `VARCHAR` column, else NULL with a notice. The elected-key uniqueness guard becomes a notice on a marked bundle
  in every mode. On an unmarked bundle it still refuses in base, dimensional and
  streaming, as today.
- **Source exporter.**
  - State tables render references from their own cells at the tape's end.
  - Junction member and owner ids and history-valued sites take the translated
    order, so an orphan renders its recorded key.
  - The event log's `changes` entries render by the same order (`-1` or the old
    index under `record_index`). Entry omission and update
    detection compare raw bundle values, not translated ones.
  - The log no longer suppresses an `update` whose diff is empty; it renders
    `changes = {}`. The log orders tie sub-events and stays free of
    reconciliation events.
- **Dimensional exporter.**
  - A foreign key whose target is absent from the destination kind renders the cell
    or the recorded orphan key instead of NULL.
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
  - At an earlier horizon `<p>_key` takes the translated order: an orphan renders
    its recorded index. The `prop__<p>` beside it carries the raw id unless the
    election dropped it.
  - The elected-key guard is a notice on a marked bundle.
- **Streaming exporter.**
  - Whole-tape plays emit closing `r` events for records live at `slice_at` whose
    records cells disagree with their replayed state.
  - Tie sub-events stream as separate `u` events.
  - Reference rendering follows the shared rule. Under `record_index` an orphan
    streams its recorded key (`"-1"`, or the old index) where today the raw
    `record_id` streams.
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
- **Corrupter documentation surface.** `defects.json` moves to version 3 (the
  `orphan_key` field). The defect × mode visibility table below becomes forge's
  published promise to graders.

## What Doesn't Change

- **`defects.json`'s existing fields.** Locators, classes, impact codes, the
  `defect_id` derivation and ordering are unchanged; version 3 only adds
  `orphan_key`.
- **Corrupter selection.** What each operation selects, rewrites and declares as
  impact is unchanged. The only addition is the recorded keys, and the presentation
  mint's extra absence condition on *n*, which changes *n* only on a kind whose
  presentation column already holds `__dangling__<n>` or `-(n+1)`.
- **The base-format contract.** `contract/` is untouched. `orphan_keys` lives inside
  forge's own top-level member, which the contract leaves open. Every new read is
  through the reader.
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

**Orphan keys: the corrupter keeps the integer** (owner ruling, 2026-12-11). Every id
that names no record on a marked bundle was orphaned by forge's own corrupter:
`delete_rows` removed its target, or `dangle_reference` invented it. So the corrupter
records, for each id it orphans, the keys that id had or now stands for, as part of
the declared defect. An export reads those keys and invents none.

| Operation | Orphaned id | Recorded `record_index` | Recorded `presentation_id` (only when the target kind carries the column) |
|---|---|---|---|
| `delete_rows` on `records__<K>` | each removed row's `record_id` | the removed row's own `record_index`: the value every inbound `ref_index__` cell still holds | the removed row's own `presentation_id`: a real value |
| `dangle_reference` toward kind K (a records reference or a member id) | the sentinel `__dangling__<n>` | `-(n+1)`: the value it already co-writes into a records reference's `ref_index__` | minted with the same *n*: `__dangling__<n>` when the declared type is a `VARCHAR` type; `-(n+1)` when it is an integer type; none for any other scalar type |

The mint:
- *n* is the smallest non-negative integer such that `__dangling__<n>` is absent from
  K's `record_id` column (today's rule).
- Extended: the presentation key minted for *n* must also be absent from K's
  `presentation_id` column.
- Every dangle toward K shares one *n* and therefore one orphan key.
- A negative integer is absent from the 0-based index domain by construction, and no
  later `insert_rows` can collide with it (phantoms mint upward).

**Where they are recorded.**
- **`base.json`.** The run's `forge_corruption` entry gains `orphan_keys`: one object
  `{kind, record_id, record_index, presentation_id}` per distinct `(kind,
  record_id)`. `presentation_id` is omitted when the kind carries none or no key was
  minted. The list is sorted by `(kind, record_id)`.
- **The reader.** It exposes the union over every entry as `Sidecar.orphan_keys`.
- **`defects.json`.** Each records `deleted_row` and each `dangling_reference` defect
  names its key in a new field `orphan_key`, so the manifest moves to version 3
  (Decision 15).
- **Consistency guarantee.** After a corrupt run, every `ref_index__` cell that names
  an orphan equals that orphan's recorded index, so cell sites and translated sites
  render the same integer for the same orphan.

**Chained runs.** A corrupt run over a marked bundle:
- keeps the earlier entries verbatim (today's rule);
- adds every earlier orphan id to `insert_rows`' id universe, so no phantom
  resurrects an orphan;
- raises each kind's index high-water mark to at least the largest earlier orphan
  index, so no phantom takes an orphan's index;
- refuses a source whose entries record one `(kind, record_id)` with two different
  keys. Such a marker is malformed; a malformed marker already refuses.

**Sites.** Every place a mode renders a reference value is one of two sites:

| Site | What is rendered | Where it occurs |
|---|---|---|
| **cell site** | a records reference's value at the tape's end, read from its own records row | source state table at the tape's end (or a horizon past `slice_at`); base at the tape's end; a dimensional FK or lookup hop resolved from a records row (dimensional is horizonless, so every records-row hop is a cell site); the after-image of a streaming / tier-1 `r` reconciliation |
| **translated site** | an id that is not its own records row's tape's-end cell | a value reconstructed from `history` (any event after-image, any horizon before `slice_at`, any SCD-2 version, a point-in-time `as_of` FK); a membership member id; a junction owner id; an event-log `changes` value or a membership source's `item_id`; a dimensional membership FK |

**The rendering**, for a non-NULL id in the elected surface *S* of the kind the row
names (a NULL id renders NULL everywhere):

| Site | *S* = `record_id` | *S* = `record_index` | *S* = `presentation_id` |
|---|---|---|---|
| cell site | the `prop__<p>` cell | the `ref_index__<p>` cell | the translated-site order below (the bundle carries no presentation cell for an edge) |
| translated site | the id (a `record_id` column is `VARCHAR` and holds any id) | the first answer in the order below | the first answer in the order below |

At a translated site the value is the first answer in this order:

1. **Resolved at the horizon.** The target kind's identity relation at the site's
   horizon holds the id: the target's key (its least key, one row per `record_id`).
2. **A later record.** The relation at the tape's end holds it: the record exists but
   was created after the horizon (a point-in-time dangle, `mispoint_reference`'s
   `created_after_reference`). Its own key renders: a real key that joins no row at
   that horizon.
3. **A recorded orphan.** `Sidecar.orphan_keys` holds `(kind, id)` with a key in *S*:
   that key. A deleted target renders its old key, and a dangle renders `-1` (or its
   minted presentation key).
4. **A `VARCHAR` column.** The id verbatim.
5. **Otherwise.** NULL, counted by `reference-unrenderable`.

"The kind the row names" is:
- the fixed reference's target;
- the row's `ref_kind__<p>`;
- the member pair's `member__<f>__kind`.

When a member pair's kind half is NULL on a field with exactly one declared target,
that target is the kind. A column's type is fixed at plan time by the existing
rendered-type rule over the declared targets' surfaces, and the data never changes
it.

**When step 5 can still occur.** These are the `reference-unrenderable` notice's
cases. Each reaches the notice only in a non-`VARCHAR` column:

| Case | Why no key is knowable |
|---|---|
| an orphan no corrupt run recorded: an unmarked bundle carrying an unresolved id (hand-edited, or produced by another tool), or a marked bundle edited after `corrupt` | no record exists, and no corrupter kept its key |
| a member pair whose kind half `null_cells` nulled, on a field with several declared targets of one integer surface type | the row names no kind, so no kind's key applies |
| a row whose kind cell names a kind outside the column's declared targets | no corrupter writes a kind cell other than to NULL; only a hand edit produces this |
| a dangled id under a `presentation_id` surface whose declared type is neither a `VARCHAR` nor an integer type | no value of that type is absent by construction, so the corrupter mints none |

On a bundle a corrupt run made from a conformant emit, with no edits after it, only
the second and fourth cases can occur.

What each mode does with the rule:

| Mode | Cell sites | Translated sites |
|---|---|---|
| **source** | state-table reference columns at the tape's end: a `record_index` column shows `-1` for a dangle and the deleted target's old index for a delete | junction member `<f>_id` and owner `<K>_id`, a state table at a horizon before `slice_at`, every event-log `changes` reference entry, a membership source's `item_id`: the orphan key (`-1`, or the old index) under `record_index`; under `record_id` the id |
| **base** | `<p>_key` reads the `ref_index__<p>` cell; `prop__<p>` reads the `prop__<p>` cell (`record_id` target surface) | at `slice_at: T` before the tape's end, and in incremental windows ending at or before `slice_at`: `<p>_key` takes the translated order (a deleted target's old index, a dangle's `-1`, a later record's own index); `prop__<p>` keeps the id when shipped, and under a `presentation_id` target election takes the order in that surface |
| **dimensional** | an FK whose path ends at a records-row hop: the hop row's `prop__` / `ref_index__` cell per the FK's resolved surface | `via: membership` FKs, point-in-time `as_of` FKs, SCD-2 version FKs: the translated order |
| **streaming** | the after-image of a closing `r` | every `c`/`u` after-image reference entry and member field: the translated order rendered as codec text (under `record_index` a dangle streams `"-1"` and a deleted target its old index, where today the raw `record_id` streams) |
| **playback** | tier 1 publishes raw ids (no translation); tier-2 shapes follow source / base | — |

**Dimensional foreign keys** (the warehouse posture, reversed for unresolved
references only):

| Condition | FK column |
|---|---|
| Reference property absent, or a hop before the last is unresolved (the destination kind is unreachable) | `NULL` (today's pathfind posture; the broken hop is visible in an FK into that hop's own dimension when one is declared) |
| Target resolved and in the destination dimension's population | the target's value in the FK's resolved surface |
| Target resolved but outside the destination's population (a `filter`) | `NULL` (unchanged: an author's modeling choice, not a defect) |
| Target not a record of the destination kind | the cell site's cell, or the translated order: an orphan key under `record_index` / `presentation_id`, the id under `record_id` |
| `via: membership` member of a different kind | `NULL` (unchanged kind-mismatch posture) |

A corrupted bundle's warehouse therefore contains fact rows whose foreign key matches
no dimension row: a real key the corrupter kept, found by the standard orphan check.
Export adds no unknown-member row and no sentinel key.

**Raw values decide the event log.** An entry's omission from a `create`, join or
leave (`[null, null]` records nothing), and an `update`'s changed-property set,
compare the bundle's raw values before any translation. A dangled untracked
reference therefore logs its entry at `create`: `"customer": [null, "-1"]` under
`record_index`, `"customer": [null, "__dangling__0"]` under `record_id`. This fixes
the finding where the probe showed the entry missing. Translation is rendering only.

**The `reference-unrenderable` notice.** It is emitted once per (output table,
column) that renders at least one NULL by step 5. The notice gives the count of rows,
the column's surface, the target kind(s), and the remedy: an election of `record_id`
for the target kind renders every unresolved reference verbatim. Like
`elected-key-duplicate`, it is a data aggregate run after the compile and before any
data is written, and it never changes the output or the exit status. It fires on any
bundle, marked or not: it reports a policy outcome (a value the column's type cannot
hold), not a config error. A reference rendered by steps 1–4 draws no notice. The
data shows it, `defects.json` is the answer key, and a stderr count would hand a
student the answer.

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
| `delete_rows`, records | row absent; every inbound reference (state, junction member and owner, log `changes`) renders the deleted record's id (`record_id`) or its old key (`record_index`, `presentation_id`) | row absent; inbound FKs carry the old key (dangling) | row absent; inbound `prop__<p>` the id, `<p>_key` the old index, at every horizon | `c`/`u` absent; inbound references the id or old key | absent; raw ids |
| `delete_rows`, membership | junction row absent; join/leave absent | grain row absent | (scope) | events absent | absent |
| `insert_rows` (`phantom_row`) | phantom state row; `create` without tracked entries | phantom grain row; SCD-2 closing version | phantom row (tape's end) | phantom `c`; closing `r` | phantom `c`, `r` |
| `schema_drift` | drifted column name / type; `column-absent-from-corrupted-bundle` notice | same | same | same | same |
| `dangle_reference`, records | `-1` (`record_index`) / `__dangling__<n>` (`record_id`) / minted presentation key in state and log | dangling FK (`-1` or sentinel) | `<p>_key` `-1`, `prop__<p>` sentinel | `-1` or sentinel; closing `r` if tracked | raw id |
| `dangle_reference`, member id | junction `<f>_id` `-1` (`record_index`) or sentinel; log entry likewise | membership FK `-1` or sentinel | (scope) | member field `-1` or sentinel | raw id |
| `mispoint_reference` (`mispointed_reference`, `point_in_time_dangling_reference`) | the donor's key (resolves); at a horizon before the donor's creation, the donor's own key: a forward reference | FK to the donor; a point-in-time FK before the donor's creation carries the donor's key | donor's key at every horizon (before its creation, a key that joins no row there) | donor's id or key | donor's id |
| `drop_events` / `freeze_series` | log entries missing; state at horizons | SCD-2 versions missing + closing version; history facts missing | horizons after the gap | `u` missing; closing `r` | events missing; closing `r` |
| `shift_sim_time` `offset` (`shifted_event_time`) | log entry at the shifted time (after `slice_at` if pushed past it) | versions / history facts at the shifted time | horizons | `u` at the shifted time | event at the shifted time |
| `shift_sim_time` `collide` (`tick_collision`) | two `update` rows at one instant | zero-length version | horizons: the early state | two `u` at one instant | two `u`; snapshot = winner |
| `shift_sim_time` `swap` (`reordered_event`) | values in swapped order | versions in swapped order | horizons | `u` values swapped | events swapped |
| `distort_intervals` `overlap` / `gap` / `left_before_join` | junction interval columns; join/leave times | membership-grain interval | (scope) | join/leave at distorted times | membership events; the algebra breaks only for `left_before_join` (declared) |

### What `defects.json` promises a grader

`defects.json` moves to version 3. Its one addition is `defects[].orphan_key`, an
object `{kind, record_id, record_index, presentation_id}`:
- present on every records `deleted_row` defect: the removed row's own keys;
- present on every `dangling_reference` defect: the sentinel's minted keys;
- absent on every other defect.

`presentation_id` is omitted when the kind carries none or none was minted. The
field is not part of a defect's identity: `defect_id`, ordering and counts are
computed as in version 2. Workshop's answer-key port, downstream of this plan,
targets version 3.

Forge's promise to a grader is this design's table plus four rules:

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
3. An orphaned reference renders, in every integer- or presentation-surface column,
   exactly the key the defect's `orphan_key` names. A grader can match a dangling
   foreign key in any export to its defect by that key.
4. A conformant bundle's exports carry nothing in this table: no reconciliation, no
   `tie_ordinal` above 1, no empty `update`, no unresolved reference, no orphan key
   and no `reference-unrenderable` notice.

### What S4 needs from this design

S4 adds an operation that writes a wrong-but-plausible id into a reference. It takes
five things from this design:

1. **The orphan-key obligation.** A typo'd id that resolves to no record is an
   orphan forge made, so S4 records its keys exactly as `dangle_reference` does:
   - an `orphan_keys` entry in its run's `forge_corruption` member;
   - an `orphan_key` on its defect;
   - a `record_index` that equals whatever S4 writes into the edge's `ref_index__`
     cell (the consistency guarantee).

   An integer typo of the index itself is a real integer key, not a sentinel; S4
   chooses it absent from the kind's index set and records it. S4 also inherits the
   presentation mint rule. A typo that resolves by accident is a mis-point and
   records nothing.
2. **The absence domain.** S4's typo candidates must avoid every recorded orphan id
   and orphan index, as `insert_rows` does. Otherwise a typo would silently resolve
   to, or collide with, another defect's orphan.
3. **Each encoding renders its own cell at the tape's end.** Under `record_id` the
   `prop__<p>` cell renders, and under `record_index` the `ref_index__<p>` cell. A
   typo written into one encoding shows only under the surfaces that read that
   encoding. S4 decides whether to co-write both, and its visibility row states per
   election what a student sees.
4. **Translated sites read the id**, then the recorded orphan key. A member id, which
   has one encoding, therefore renders S4's recorded key in an integer column, and
   never draws `reference-unrenderable`.
5. **The visibility table and `defects.json` version 3.** S4 adds one row and uses
   the `orphan_key` field as it stands, with no further manifest change.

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
            on rows whose value renders NULL by step 5 of the translated-site
            order (a non-NULL id with no key at the horizon, at the tape's end
            or among the recorded orphan keys, in a column whose type cannot
            hold it); the literal `FALSE` when the column is VARCHAR or the
            site is a cell site under `record_id` / `record_index`.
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
    At a translated site (`index_cell_expr` None) a non-NULL id renders the
    first of: its key in the target kind's identity relation at `horizon_ns`
    (one row per `record_id`, its least key); its key in the relation at the
    tape's end (a record created after the horizon); its key in
    `sidecar.orphan_keys`; the id verbatim when `column_type` is VARCHAR;
    NULL. Under a `record_id` surface the id renders at once. A NULL id renders
    NULL. The kind is the row's `kind_expr` value, or the sole declared target
    when `kind_expr` is NULL and `target_kinds` has exactly one entry; a kind
    outside `target_kinds`, or a NULL kind over several targets, has no key.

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
            The count is non-zero only for the four cases § Mechanism 1 names:
            an unrecorded orphan, a NULL member kind over several targets, a
            kind outside the declared targets, a dangle under a presentation
            type with no mint.
        notice_sink: The caller's required notice sink.

    Raises:
        RunDatabaseError: A count query fails in DuckDB.
    """
```

### Reader and corrupter

```python
@dataclass(frozen=True)
class OrphanKey:
    """The keys a corrupt run kept for one id it orphaned.

    Attributes:
        kind: The target kind (`record_kind` of its records table).
        record_id: The orphaned id: a deleted record's id or a dangle sentinel.
        record_index: The deleted record's own index, or the dangle's `-(n+1)`.
        presentation_id: The deleted record's own `presentation_id`, or the
            dangle's minted key (`__dangling__<n>` for a VARCHAR type,
            `-(n+1)` for an integer type), in the kind's declared type; None when
            the kind carries no `presentation_id` or the type admits no mint.
    """


class Sidecar:
    @property
    def orphan_keys(self) -> Mapping[tuple[str, str], OrphanKey]:
        """Every orphan key the bundle's corrupt runs recorded, by (kind, record_id).

        The union of the `orphan_keys` lists of every `forge_corruption` entry,
        parsed when the sidecar is opened. Empty on an unmarked bundle and on a
        marked bundle whose runs orphaned nothing.

        Raises:
            ReaderError: (at open) an entry's `orphan_keys` is malformed, names a
                kind the sidecar does not declare, or two entries record one
                `(kind, record_id)` with different keys.
        """


class ManifestDefect(BaseModel):
    orphan_key: OrphanKeyModel | None
    """Version 3. The keys this defect's id kept: set on every records
    `deleted_row` and every `dangling_reference`, None on every other defect.
    Not part of `defect_id`, ordering or `counts`."""
```

`DEFECT_MANIFEST_VERSION` becomes 3. The published manifest JSON Schema is
regenerated from the models, and its drift guard still holds. The base-emit writer
appends `orphan_keys` to the run's `forge_corruption` entry (sorted by
`(kind, record_id)`, one per distinct pair, `presentation_id` omitted when None). A
run that orphans nothing writes an empty list.

### Notices

| `code` | Emitted by | Message |
|---|---|---|
| `reference-unrenderable` (new) | source, base, dimensional, the source horizon compile and tier-2 playback (any bundle) | `table '<t>' column '<c>': <n> reference(s) name no <kind> record and no corrupt run recorded a <surface> key for them (or the row names no declared kind); the column's type <type> cannot hold the id, so they render NULL. Elect record_id for <kind> to render them verbatim` |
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
| An unresolved reference | silent NULL (base, dimensional, source translated); id verbatim (streaming) | the cell, the translated key, a later record's key, the recorded orphan key, or the id verbatim (§ Mechanism 1); `reference-unrenderable` notice only in its four named cases |
| `corrupt` over a marked source whose `forge_corruption` entries record one `(kind, record_id)` with different keys | — | refused as a malformed marker (`ReaderError` at open) |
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
     Control accepted this reading (Escalation 2).

2. **At the tape's end a reference renders its own cells: the id under `record_id`,
   `ref_index__` under `record_index`.**
   - Lost: translating everywhere and falling back to the cell only when the
     translation misses. That has two rules for one site, and it hides an edge whose
     two encodings disagree, which S4 needs to see.
   - Lost: never reading `ref_index__`. That rule existed because the cell is wrong
     before the tape's end. It is right at the tape's end, and on a conformant emit
     it equals the translation (C17).
   - Would change the call: a contract change that drops `ref_index__`.

3. **The corrupter keeps a real orphan key for every id it orphans. A translated
   site renders, in order: the key at the horizon, a later record's key, the
   recorded orphan key, the id verbatim (`VARCHAR`), NULL with a notice.** Owner
   ruling on Escalation 1.
   - Lost, by the ruling: NULL plus a notice, widening the column to `VARCHAR`, and
     a bundle-wide lookup assembled from other rows' cells.
   - The ruling's reason holds as architecture. The orphans are forge's own, so the
     maker of a defect keeps its key and declares it. A deleted target's old
     `record_index` and a dangle's `-1` are the integers the corrupter already
     leaves in `ref_index__` cells. Cell sites and translated sites therefore render
     one integer per orphan, and export invents nothing.
   - A later record's own key (step 2) comes before the orphan record. A
     point-in-time dangle is a real record, and its real key is what an
     integer-keyed source would hold.
   - Would change the call: a corrupter that orphans ids without recording them.
     That would be a defect of that corrupter, not of the export.

4. **Dimensional renders the raw value (the cell or the orphan key) in its FK
   column; a target filtered out of a dimension stays NULL.**
   - Lost: an unknown-member row (Kimball's `-1 / Unknown`). It fabricates a
     dimension row and key, a new Principle-3 exception, and it hides the defect
     behind a conformed pattern.
   - Lost: NULL FK plus a degenerate raw-id column. A NULL FK is indistinguishable
     from "no reference", and the raw column exists only if the author declared one.
   - The dangling key teaches the orphan check, the most-taught warehouse
     data-quality check. No writer declares FOREIGN KEY constraints, so loads
     succeed.
   - Would change the call: a dimensional writer that enforces FK constraints.

5. **No notice for a rendered unresolved reference; `reference-unrenderable` only
   in its four named cases.** Those cases are:
   - an orphan no corrupt run recorded;
   - a NULL member kind over several targets;
   - a kind outside the declared targets;
   - a dangle under a presentation type with no mint.

   Reasoning:
   - Lost: a notice per unresolved column. The data already shows the defect, and a
     count on stderr is the answer key.
   - Lost: dropping the notice. Two of the cases arise from `corrupt` itself (a
     nulled member kind, an exotic presentation type), and the others from hand
     edits. A NULL there loses a value the bundle has, a policy outcome the author
     must hear, like the `slice_only` omission.
   - Would change the call: none of the four cases occurring on any published world
     and hand-edited bundles leaving scope. The notice would then be dead code, and
     Principle 8 would delete it.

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
      tie rule). Sprint 5 removes the fill entirely under the tape's-end rule.
    - Lost: waiting for sprint 5. The brief schedules the crash first.
    - Lost: making the copies unique by `copy_rank` in every join. Copies agree on
      every column a join reads, so deduplication loses nothing.
    - Would change the call: a corrupter that rewrites reference or identity
      columns of one copy.

15. **Orphan keys live in the run's `forge_corruption` entry in `base.json`, and
    `defects.json` names each defect's key in a new field, so the manifest moves to
    version 3.**
    - Lost: a forge-owned table in `run.duckdb`. It is a table outside the sidecar's
      registry, which risks the contract's table-set checks, and every reader would
      have to know to skip it.
    - Lost: a third file beside the bundle. An export would depend on a file outside
      the contract's two, and a student given only the bundle would lose the keys:
      the reason the marker itself lives in `base.json`.
    - Lost: `defects.json` alone. A student's bundle has no answer key, so exports
      would render differently with and without it.
    - Lost: an additive field kept at version 2. The manifest's schema is published
      and drift-guarded, and a strict version-2 reader would refuse the field.
      Workshop has not ported yet, so it targets version 3 directly.
    - Cost: someone reading `base.json` directly sees the orphaned ids. They name no
      referencing row, and an anti-join over the data finds the same ids. No export
      writes the member.
    - The presentation mint covers `VARCHAR` and integer types only. Those types have
      an absent-by-construction value tied to *n*; for any other scalar type a mint
      would be an arbitrary invented value.
    - Would change the call: a contract field for forge-local data, or an owner
      ruling that the bundle must not reveal orphan ids.

16. **The real-emit check runs on nhs and security-logs.**
    - nhs covers `presentation_id` elections, multi-hop dimensional paths, SCD-2,
      collections and all four example configs.
    - security-logs covers `record_index` everywhere and is the widest emit, the
      peak driver.
    - Lost: retail. Its coverage overlaps nhs, and it does not drive the peak.

17. **Sprint cut** (below):
    - Duplicates first, because the crash goes first.
    - Orphan keys next: the corrupter, reader and manifest change that rendering
      depends on, gated alone because it changes `defects.json`'s version.
    - Reference rendering after that: it reaches every mode but no shared fold.
    - Ties before authority: both rewrite the fold, and ties change only ordering
      while authority adds an event class and changes snapshots.
    - Lost: one sprint for both fold changes. That is too large to gate well.

### Control rulings (2026-12-11)

1. **Escalation 1, unrenderable references: ruled by the owner.** The corrupter
   keeps the integer for every id it orphans; translated sites render that real
   orphan key. Applied as Decisions 3, 5 and 15. The same rule is applied to
   `presentation_id`:
   - a deleted target keeps its real key;
   - a dangle gets a key minted with the sentinel's *n*, for `VARCHAR` and integer
     types only.
2. **Escalation 2, the visibility scope: accepted.** Visible wherever the mode
   exports the damaged data.
3. **Escalation 3, `r` in whole-tape plays: accepted.**

No escalation remains open.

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
   visible form its class has in the visibility table. For every `deleted_row` and
   `dangling_reference` defect, the checker asserts that every integer- or
   presentation-surface column referencing the orphan carries exactly the defect's
   `orphan_key`. Each (defect, mode) pair is either found or listed against a scope
   limit. The run also counts `reference-unrenderable` notices, which are expected
   only for a member kind nulled over several targets.
3. **Export the clean world** in the same modes and assert:
   - zero `r` events;
   - no `tie_ordinal` above 1 in a tier-1 dump;
   - no empty `update` in the source log;
   - no `reference-unrenderable` notice;
   - no closing SCD-2 version;
   - an empty `Sidecar.orphan_keys`.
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
| **2. Orphan keys** (S–M) | `delete_rows` and `dangle_reference` record orphan keys (the presentation mint and its absence condition on *n*); the base-emit writer's `orphan_keys`; `defects.json` version 3 (`orphan_key`, schema regenerated); the chained-run rules (id universe, high-water mark, conflict refusal); `Sidecar.orphan_keys` in the reader. Fixtures: a delete and a dangle toward a kind with and without `presentation_id`, a chained run, a conflicting marker | reader, corrupters → full `gate make check` |
| **3. Unresolved references** (M) | The shared edge render (cell sites; the translated order through the orphan key; unrenderable) in source (state, junction, log; raw-value omission and diff), base (`<p>_key` from the cell at the tape's end), dimensional (raw FK, population closure unchanged), streaming (the shared rule), tier-2 shapes. The `reference-unrenderable` notice. The elected-key guard as a notice on marked bundles | election, every exporter → full `gate make check` |
| **4. Same-instant ties** (M) | Tie order and `probe_tie_column` in the carry; `tie_ordinal` in row-state-events and versioned-intervals; the log's ordering and empty `update`; streaming and playback ordering; zero-length versions | derivations → full `gate make check` |
| **5. Tape's-end authority** (M–L) | Records-cell snapshots past `slice_at` (state-at, truncated presenter, base, source state, playback `snapshot`); removal of base's series-less fill; `reconcile` in row-state-events (streaming live rows, tier-1 every row) and versioned-intervals (SCD-2); the `r` op in whole-tape plays; the algebra's new condition; incremental agreement | derivations, playback → full `gate make check` |
| **Real-emit check, then fold** | § Evidence, on the final tree of sprint 5 | `gate --exclusive`, one run each |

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
5. A `delete_rows` of a referenced record renders each inbound reference as the
   deleted record's id under `record_id`, its old `record_index` under
   `record_index`, and its old `presentation_id` under `presentation_id`. This
   holds at cell and translated sites alike: state tables, junction member and owner
   columns, log `changes`, base at every horizon, dimensional FKs and streaming
   after-images.
6. A `dangle_reference` (records reference or member id) renders `-1` (`-(n+1)`)
   under `record_index` and the minted presentation key under a `VARCHAR` or
   integer `presentation_id`, at every cell and translated site. Under `record_id`
   it renders the sentinel.
7. After every corrupt run, each `ref_index__` cell that names an orphan equals the
   orphan's recorded `record_index`. Every records `deleted_row` and
   `dangling_reference` defect in `defects.json` (version 3) carries the
   `orphan_key` that `base.json`'s `forge_corruption` entry records. A chained run
   neither resurrects an earlier orphan id nor reuses an earlier orphan index, and
   refuses a marker with conflicting keys.
8. At a translated site whose id has no key at the horizon, at the tape's end or
   among the orphan keys, the id renders verbatim in a `VARCHAR` column. In a
   non-`VARCHAR` column it renders NULL and draws exactly one
   `reference-unrenderable` notice per (table, column) with the correct count.
   This happens only in the four named cases. A reference to a record created after
   the horizon renders that record's own key.
9. The source event log's `create` row of a record whose untracked reference was
   dangled carries `"<p>": [null, "-1"]` under `record_index` and
   `"<p>": [null, "__dangling__<n>"]` under `record_id`.
10. A dimensional FK whose target is not a record of the destination kind renders
    the cell or the orphan key. A target present but outside the dimension's
    `filter` still renders NULL.
11. On a marked bundle a nulled or mutated `presentation_id` under a
   `presentation_id` election draws `elected-key-duplicate` and exports in base,
   dimensional and streaming. On an unmarked bundle the same condition still raises
   `ElectedKeyDuplicate` there.
12. A `tick_collision` yields, for the record, one event per tied state at that
    instant: two source `update` rows, two streaming `u`, two tier-1 `u`, and one
    zero-length SCD-2 / `history_interval` version. The last sub-event's
    after-image equals `snapshot` at that instant.
13. An exact duplicate `history` row yields a second event at its instant. In the
    source log that event is an `update` with `changes = {}` and its own `id`.
14. Tie sub-events are ordered by the tie order (NULLs first, values descending, the
    least non-NULL last). On a duplicated record, each copy's sub-events are
    contiguous and copies keep their existing relative order.
15. At the tape's end (no horizon, or a horizon past `slice_at`), source state, base,
    and playback `snapshot` render a tracked column's records cell. That covers a
    `null_cells` / `mutate_cells` defect, and a series-less renamed column. Before
    `slice_at` they render the `history` as-of value.
16. A records row whose tape's-end cells disagree with its as-of state at `slice_at`
    yields exactly one `r` at `slice_at` (`event_class` 3) in tier-1 playback. It
    yields one in streaming too, unless the stream delivered the row's `d`. Its
    after-image is the row's cells, and it holds an ordinary `seq` position.
17. A dimensional SCD-2 dimension shows a closing version from `slice_at` for every
    record whose cells disagree with its last version. A `history_interval` fact
    does not.
18. The playback consistency algebra holds on a corrupted tape carrying every
    records-cell, `history`, phantom and tie defect. It fails only where the
    manifest declares an inverted interval, a duplicated row, or a `history` row
    past `slice_at`.
19. A drip of a corrupted bundle equals its one-shot export in base and source,
    notices included, with the closing `r` in the window containing `slice_at`.
20. Base exports a bundle carrying a duplicated records row at the tape's end
    without error, one output row per records row. Sprint 1 achieves this in the
    minimal form; sprint 5 keeps it with the fill removed.
21. A dimensional export of a bundle carrying one duplicated anchor record has
    exactly one extra row in that anchor's records-grain tables. A duplicated target
    record adds no row to any table that references it. A lookup over its
    disagreeing copies renders the least value.
22. Every behavior in Claims 4–21 is proven on a synthetic fixture emit, each test
    killing a mutant that restores today's behavior.
23. The real-emit check on nhs and security-logs (§ Evidence):
    - finds every declared defect of the every-operation run in each mode cell of
      the visibility table not marked as a scope limit;
    - finds every orphaned reference rendering exactly its defect's `orphan_key`;
    - shows clean exports free of every Claim-2 artifact;
    - repeats byte-identically;
    - peaks under 4 GiB at the default thread cap, with THP recorded.
