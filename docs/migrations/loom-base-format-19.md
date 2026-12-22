# Loom on base format 19: what the re-pin adds

What loom meets when it pins a forge built on base format 19, beside
[`loom-base-format-15.md`](loom-base-format-15.md), which still states the playback
seam and the stream head. One call on the playback surface changes: a shaped head
takes no `supplements` argument (§ Opening a shaped head). Every other call, and
every selection, answer shape, notice and error in that note, holds as written. What
else moves is one key in the export manifest, the columns a selection can now meet,
and the order of same-instant membership events, with the stream head's payload key
that publishes it.

Loom's re-pin is loom's own step. Nothing here is a forge task.

## Opening a shaped head

`open_shaped_playback` resolves the config's supplements itself. `load_supplements`
and `ResolvedSupplement` are no longer in `fabulexa_forge.playback`.

```python
# old
config = load_export_config(path)
supplements = load_supplements(config, path.parent)
head = open_shaped_playback(emit, config, anchor, notice_sink, supplements)

# new
config = load_export_config(path)
head = open_shaped_playback(emit, config, anchor, notice_sink)
```

- Supplements are ordinary tables of the head: `tables()`, `window()` and `state()`
  serve them as they serve the tables forge's own export writes.
- The loaded config carries its directory as `config.config_dir`. A supplement's
  `file` resolves against it, and `model_copy` keeps it.
- Supplement files are read when the head opens. A missing or malformed file raises
  its `ConfigError` (`SupplementFileMissing`, `SupplementFileInvalid`,
  `SupplementHeaderMismatch`) from `open_shaped_playback`.
- A config built in memory has no directory. Its inline supplements open; one with a
  `file` raises `SupplementFileMissing`.

## The export manifest

- The `emit` block carries `forked_at` after `fork_path`: the `sim_time` the emit's
  branch forked from its parent, the instant it starts at. It is JSON `null` on a
  trunk emit (a root branch has no start) and an integer on a non-root emit, never
  later than `slice_at`. The README's emit-identity section renders it as
  `forked_at: none (root branch)` on a trunk emit.
- `manifest_format_version` is 6, one past the last pin: a key every manifest
  carries was added. A loom check that pins the manifest format version sees it
  move; nothing else in the document changes meaning.
- Forge cuts nothing at a branch's start: no playback ask, window or export begins
  at `forked_at`. It is identity, carried for loom to read.

## Columns a selection can meet

Each passes through by the sidecar: loom lands it by name like any other column, and
no selection or call changes to reach it.

- **`prop__capacity__open`** on a gated unit-capacity type (its capacity declares
  `open_when`): a tracked BOOLEAN, never NULL, `false` at creation — whether the row
  is taking work now. It is engine-written, so it is in the default property set of
  `record_state` and the record event `after` map, and versions like
  `capacity__units`. On the stream head it is payload.
- **`elem__acquired_delay`** on `engine__queue`'s `waiters`: the last element field,
  BIGINT nanoseconds, the delay a queued seize drew before its acquire (0 when it
  declares none). A `MembershipAtomSelection(owner_kind="engine__queue",
  property_name="waiters", fields=None, ...)` carries it in the membership `after`
  map and `membership_state`.
- **Several `prop__shared__<p>`** on an `engine__queue` row: a shared queue lists its
  `shared_by` properties, and the row carries one column per listed property.
- **`rate_per` origins.** A record a parent's own arrival chain made has `origin`
  `rate_per:<stream key>`, an `origin_number` that restarts per parent, and a parent
  link (`prop__<link>`, a reference like a `made_by` link). The identity surfaces
  (`origin`, `origin_number`) carry them unchanged.

A DuckDB or Postgres target loom provisioned over an emit without these columns does
not match an emit with them; provision it afresh, as the base-format-15 note says.

## Membership join order

Every membership feed now carries the engine's join order (the join-order ruling,
sprint small-builds):

- **Tier 1.** A membership atom's `events` order `(event_sim_time, event_class,
  record_id, join_index, <field tail>)` and `membership_state` orders
  `(joined_sim_time, record_id, join_index, <field tail>)`: one owner's same-instant
  joins come in `join_index` order, where they came in field-value order before.
  `PlaybackEvent.join_index` and the `after` map's `join_index` entry are unchanged;
  `seq` renumbers only where an emit's field-value order differed from its join
  order.
- **The stream head.** A `membership-events` stream's `after` gains a `join_index`
  entry — digit-form text, after the owner identity entries and before the element
  fields — on every event, JSONL and Debezium alike, and the Debezium value schema
  declares it as a string field at that position. A loom check that pins the
  payload's key set sees one more key. A stream's `rename: {join_index: <name>}`
  renames it; it cannot be dropped. Same-instant events of one owner follow
  `join_index`, the same order as tier 1.

## When a record was created, on a stream

A kind stream may name its record's creation instant, so a table built from a topic can have the
column the source export has. It is opt-in: a stream config without the field gives the bytes it gave.

```yaml
- name: shop.order
  kind: order
  created_sim_time: placed_at      # source.yaml: rename: {created_sim_time: placed_at}
  properties: [status, amount]
```

- `after` gains one entry under that name, after the identity entries and before the properties, in
  every event that has an after-image: `c`, `u` and `r`, a seek's `r` included. The Debezium value schema declares it there as an
  optional string.
- It never changes for a record, and it is not always the `ts` of the `c`: a stream with a `state`
  writes a `c` each time a record comes back.
- The value is text, the anchor's wall clock with no offset (`2026-01-05 08:00:00`), equal to the
  source export's column in CSV. Cast it to the type the source table has: `TIMESTAMP` by default,
  or what `render: {created_sim_time: date}` elects, given to both configs.
- A `d` still has `after: null`, so it does not carry the column. A sink deletes by key.
- Source's `updated_at` has no such field. `ts` says when the topic last changed the record; the
  source column also counts writes the stream leaves out through `only` or `ignore`.

## Packs

`open_emit` refuses every `base_format_version` but the supported one, so a base
format 15 pack does not open. No pack is published yet for base format 19; the next
dataset release carries one. `fabulexa-forge datasets list` shows no entries and says
why, and `datasets get <name>` fails naming the same reason. The `datasets-v11`
release holds the base format 15 packs, for forge commits before the re-vendor (tag
`base-format-15`). Loom's recordings stay bound to a pack hash.
