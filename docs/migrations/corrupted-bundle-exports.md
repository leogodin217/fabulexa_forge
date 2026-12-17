# Corrupted-bundle exports: what a consumer reads

What loom, workshop and complex_queries read when they pin a forge whose exports
show every declared defect (forge main from `cb3ff87`, pull requests #94–#98). The
contract behind it is [`../architecture/defect-visibility.md`](../architecture/defect-visibility.md);
this note is the consumer's working view of it, and needs nothing else.

**On a clean bundle nothing here applies.** Every export, stream, play and notice of
a conformant emit is byte-identical to the previous pin's on all nine published
worlds: no `r` at the tape's end, no closing version, no sub-event, no empty update,
no orphan key, no new notice. Everything below appears only on a corrupted bundle
(one whose `base.json` carries `forge_corruption`, which `corrupt` writes) or on a
hand-made emit whose `history` disagrees with its records cells. No config key and
no `init` proposal changed.

Each consumer's re-pin is its own step. Nothing here is a forge task.

A later pin reads `defects.json` version 4, misspelt foreign keys and typed values:
[`typed-values-and-defects-json-4.md`](typed-values-and-defects-json-4.md).

## `defects.json` is version 3

- `defect_manifest_version` is `3`. Every version-2 field, `defect_id`, the canonical
  order and `counts` are as before; a defect without an orphan key is byte-for-byte
  its version-2 JSON.
- A defect may carry **`orphan_key`**: `{kind, record_id, record_index}` plus
  `presentation_id` when one was kept or minted. It is present on every
  `dangling_reference` (the sentinel's keys: `record_index` `-(n+1)`, `-1` for the
  run's first sentinel) and on every records `deleted_row` whose `record_id` names no
  row after the run (the deleted record's own keys). A deleted duplicate copy whose
  sibling survives, and every membership `deleted_row`, carry none.
- Absent members are omitted, never `null`: no `orphan_key` member on a keyless
  defect, no `presentation_id` member on a key without one. `presentation_id` is a
  JSON integer under an integer `presentation_id` type, a string otherwise.
- The published JSON Schema (`src/fabulexa_forge/corrupters/defect_manifest.schema.json`)
  carries `orphan_key` as optional. A strict version-2 reader refuses version 3.
- `base.json` mirrors it: each run's `forge_corruption` entry carries `orphan_keys`,
  one object per orphaned `(kind, record_id)`, sorted, `[]` when the run orphaned
  nothing; a chained run carries earlier entries exactly as written. A library
  consumer reads the union as `Sidecar.orphan_keys`. A malformed or conflicting
  member refuses the bundle with `SidecarStructureError`.

**For an answer key** (workshop): match a dangling foreign key to its defect by the
referencing row (the defect's locator), then check the key. Every integer- or
presentation-surface column that references the orphan renders exactly
`orphan_key`'s key for that surface; every dangle of one run toward one kind shares
one key.

## Dangling references render a real key

A reference whose target `delete_rows` removed or `dangle_reference` invented
renders, in every mode and at every horizon, the key the corrupter recorded:

| Elected surface of the target | What renders |
|---|---|
| `record_id` | the id: the deleted record's id, or the `__dangling__<n>` sentinel |
| `record_index` | the deleted record's old index, or the dangle's `-1` (`-(n+1)`) |
| `presentation_id` | the deleted record's old key, or the minted key (`__dangling__<n>` under a text type, `-(n+1)` under a signed integer type) |

The previous pin rendered NULL here in source, base and dimensional, and streamed the
raw `record_id`. Where it lands:

- **Source:** state-table reference columns, junction member and owner ids, event-log
  `changes` entries, a membership source's `item_id`. A dangled reference's `create`
  entry appears (`"customer": [null, "-1"]` under `record_index`); the previous pin
  dropped it.
- **Base:** `<p>_key` and, under a `presentation_id` election, `prop__<p>`.
- **Dimensional:** the foreign-key column carries the dangling key, so a fact row's
  FK matches no dimension row: the standard orphan check finds it. A target that
  exists but a dimension's `filter` excludes still renders NULL. No unknown-member
  row is added.
- **Streaming:** under `record_index` an orphan streams `"-1"` or the old index (the
  previous pin streamed the raw id).
- **Playback tier 1** publishes raw ids, as before.

A reference to a record created after the horizon renders that record's own key
(previously NULL) at base `slice_at: T`, in drip windows and in tier-2 `state(T)`.
A reference to a record whose elected key was nulled renders NULL (streams `null`).

## Notices on a corrupted bundle

- **`elected-key-duplicate`**: when a kind's elected `presentation_id` (or
  `record_index`) is not one-to-one with `record_id` — nulled, mutated or
  duplicated — base, dimensional and streaming deliver this notice on a marked
  bundle and export, where the previous pin refused. Each table's identity column
  shows each row's own key; a stream's message key is the row's own (`null` when
  nulled). On an unmarked bundle they still refuse with `ElectedKeyDuplicate`, and
  streaming and the mixer refuse before the first event (previously mid-tape).
- **`reference-unrenderable`** (new): a reference that names no record and has no
  recorded key, in a column whose type cannot hold the id, renders NULL and draws
  one notice per (table, column) with its row count. It occurs only on hand-edited
  or pre-pin marked bundles, a member kind nulled over several declared targets, or
  a dangle under a `presentation_id` type with no mint. Never on a clean bundle,
  never from streaming, never for the log's `changes`.
- **`window-key-duplicate`** (new): a drip window of a marked bundle whose state
  repeats an `upsert` table's key delivers that table as a snapshot (`replace`; tier
  2 reports delivery `snapshot`) with this notice, instead of refusing. The drained
  drip equals the one-shot export.

## Same-instant ties are several events

A `shift_sim_time` `collide` or a duplicated `history` row puts several values of one
series at one instant. Each tied state renders, in a fixed order (NULLs first, then
values in descending text order; the as-of winner last):

- **Source event log:** two `update` rows for one `item_id` at one instant, with
  consecutive `id`s. An exact duplicate tick is an `update` with `changes = {}` and
  its own `id`; later `id`s on that bundle shift by one per such row.
- **Streaming and tier-1 playback:** two `u` events for one record at one instant,
  with consecutive `seq`; the second equals `snapshot` there. No field is added
  (`StreamEvent`, `PlaybackEvent`, JSONL and Debezium are unchanged); `seq` is the
  only thing that orders sub-events. A duplicated record's copy plays all its
  sub-events before the next copy.
- **Dimensional:** a collision is a **zero-length version** (`valid_from =
  valid_to`) in an SCD-2 dimension, unless it repeats the version before it
  (it then merges away), and a zero-length `history_interval` row. An exact
  duplicate tick merges away in SCD-2 and shows in `history_interval`.

## `r` can appear anywhere a snapshot read can

A whole-tape stream and a tier-1 play close with an **`r` event at `slice_at`** for
every records row whose tape's-end cells disagree with its replayed `history`:

- **Streaming:** live rows only (a row whose `d` was delivered gets none). JSONL `op:
  "r"` with the full after-image; Debezium `op: "r"`, `before: null`,
  `source.snapshot: "true"`, `lsn` = the event's own `seq` — the same shape as a seek
  `r`, but with an ordinary position in `seq`.
- **Tier-1 playback:** every records row, deactivated included, each copy of a
  duplicated record separately; ordinary `seq` (a bounded head's `seq` counts it).
- A consumer that assumed `r` only at a seek boundary must treat `r` as a snapshot
  read anywhere: replace the row's values, keep its lifecycle.
- **Replay vs snapshot:** with that `r` applied, replay to the end equals
  `snapshot(slice_at)` except where the manifest declares one of four conditions:
  an inverted interval (C10), a duplicated record or membership row, a `history` row
  stamped after `slice_at`, or a history-tracked column retyped by `schema_drift`
  (its `column_retype` defect).

## SCD-2 closing versions

A dimensional SCD-2 dimension opens a **closing version** from `slice_at`, carrying
the records cells, for every records row whose cells disagree with its as-of values
at `slice_at` on the dimension's tracked columns. The version current at `slice_at`
closes there. Each copy of a duplicated record is versioned separately; a duplicated
record's rows order `(record_id, version_start, tie ordinal, copy)`. A
`history_interval` fact carries none. A drip window whose state repeats `(id,
valid_from)` through a closing or zero-length version takes the
`window-key-duplicate` snapshot on a marked bundle.

## Records cells at the tape's end

At the tape's end, and at any horizon past `slice_at`, a tracked column shows its
**records cell**, not `history`'s last value: base, source state tables, tier-2
`state(T ≥ slice_at)` and tier-1 `snapshot(T ≥ slice_at)`. Before `slice_at` it
shows `history`'s as-of value. So a `null_cells` or `mutate_cells` on a tracked cell
is visible in the snapshot (and its `r` / closing version), while the source event
log keeps rendering `history` alone: its replay disagreeing with the state table is
the lesson. A tracked column `schema_drift` renamed reads its cells at the tape's end
on any bundle. A duplicated record's copies each show their own cells.

## Rows and order on a duplicated bundle

- One output row per bundle row of the grain: a duplicated order adds one fact row
  (the previous pin multiplied it per joined edge); a duplicated target adds none
  and shows as a duplicate dimension member; a duplicated membership row adds none.
  Each copy renders its own reference; a lookup over disagreeing copies renders the
  least value.
- Base exports a duplicated bundle at the tape's end (the previous pin could fail
  with "More than one row returned by a subquery").
- Row order is total on any bundle: dimensional history-point rows by `(record_id,
  sim_time, value descending, remaining columns)`, membership rows by `(record_id,
  join_index, remaining columns)`, records-grain rows by record then copy then each
  fan-out edge's `join_index`; source state and base tables order a duplicated
  record's copies by their output columns.
