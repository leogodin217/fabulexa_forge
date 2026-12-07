# Loom on base format 15: the playback seam and the stream head

What loom meets when it pins a forge built on base format 15. The playback seam
([`architecture/playback.md`](../architecture/playback.md)) is loom's only dependency on
forge; this note lists every surface of it, and of the stream head, that a loom built
against the base-format-13 seam reads differently. It states the current surface. Where
loom has to change code, it gives the old form too.

Loom's re-pin is loom's own step. Nothing here is a forge task.

## Calls loom changes

| Surface | Old form | Current form |
|---|---|---|
| `open_playback` | `open_playback(emit, selection, anchor)` | `open_playback(emit, selection, anchor, notice_sink)`. The sink is required; omitting it is a `TypeError`. Pass the sink loom's opener already holds. A caller that wants silence passes `lambda _notice: None`; forge ships no named discarding sink |
| Selections | `RecordAtomSelection("patient", None, None)`, `MembershipAtomSelection(...)`, `PlaybackSelection((rec,), ())` positionally | Keyword-only: `RecordAtomSelection(kind="patient", properties=None, record_ids=None)`. A positional call is a `TypeError`. `properties`, `record_ids`, `fields` and `owner_record_ids` have no defaults; `identity` defaults to `None` |
| Sub-type fields | `sub_types` / `owner_sub_types` on the selections | Gone. A kind is a declared type or an engine kind, one `records__<kind>` table each, and a kind is the atom. Splitting a kind is a shape's filter above the seam |
| Kind names | `kind: actor`, a `sub_type` column | No `actor` kind and no `sub_type` column. Kinds are the bundle's declared types plus `engine__<name>` |
| Collection names | `team`, `tags`, or a name composed as `membership__<owner>__<property>` | The engine's own name, as `base.json` gives it in the membership entry's `property`: `capacity__holders`, `waiters`, `roles__bound`, `booking__free_list`, `pairs`. The table is found through `Sidecar.membership_table(owner_kind, property_name)`, never by composing a name. `MembershipAtomSelection(owner_kind="courier", property_name="capacity__holders", ...)` opens `courier`'s `capacity__holders` table; an absent pair raises `PlaybackError("no membership table for 'courier__capacity'.'holders'")` |
| `PlaybackEvent` built positionally (tests) | `PlaybackEvent(seq, op, atom, record_id, presentation_id, event_sim_time, ts, after)` | `join_index: int \| None` sits after `presentation_id` |

The loom files this touches, from loom's own answer: its opener's selection
construction; the integration test's sink and positional call; the test that asserts
`sub_type`; the demo board's `kind: actor`.

A library call after the change:

```python
head = open_playback(
    emit,
    PlaybackSelection(
        records=(RecordAtomSelection(kind="patient", properties=None, record_ids=None),),
        memberships=(
            MembershipAtomSelection(
                owner_kind="bed",
                property_name="capacity__holders",
                fields=None,
                owner_record_ids=None,
            ),
        ),
    ),
    anchor,
    notice_sink,
)
```

## Listing kinds and collections

Everything comes from `emit.sidecar`:

- `emit.sidecar.record_kinds()`: every kind with a `records__<kind>` table, declared
  types and engine kinds alike (`engine__queue`, `engine__decision`), in sidecar order.
  Engine kinds are ordinary record atoms.
- `emit.sidecar.membership_tables(owner_kind)`: the membership entries a kind owns. Each
  entry's `record_kind` and `property` are the `owner_kind` and `property_name` a
  `MembershipAtomSelection` takes (`engine__queue.waiters`, `engine__pairing.pairs` are
  ordinary atoms too).
- `emit.sidecar.engine_kinds()`: the engine kinds, if a board treats them apart.

## Columns, per answer

Loom lands columns by name, so most of these pass through. A DuckDB or Postgres target
provisioned under the old pin no longer matches, and loom's column-name check refuses
it: provision it afresh.

**`record_state` and the record event `after` map.**

- Identity: with `identity=None` both carry every available surface, in contract order,
  ahead of the properties: `record_id`, `presentation_id` (a minting kind only),
  `record_index` (0-based creation order within the kind), `origin` (the record's cause:
  `listed`, `generated…`, `arrives:<stream>`, `made_by:<type>.<step>`, `engine`) and
  `origin_number` (its number within that cause). Narrow with
  `identity=("record_id", "origin")` and so on; `seq`, `op`, the event set and the order
  never change with `identity`.
- `record_state` column order: `record_id`, `presentation_id`, `created_sim_time`,
  `active`, `deactivated_at`, `record_index`, `origin`, `origin_number`, the properties,
  then the `_ts` siblings. The three new surfaces are typed (`int64`, string, `int64`).
- On a minting kind `presentation_id` is the second column. Under the old pin it came
  after `deactivated_at`. nhs `patient` mints one, so loom's nhs board sees the move.
- Engine-written properties are in the default property set like author properties:
  `state__<L>` and `run__<L>` (a record's lifecycle state and run),
  `capacity__units`, `capacity__queue`, `booking__next_opening`, and
  `capacity__allocated` where the bundle declares it tracked. `slice_only` ones
  (`entered__<L>`, `capacity__retiring`, the booking constants) are never selectable.
- An any-kind reference is a pair: a selected `prop__<p>` is followed by
  `ref_kind__<p>` (the referenced record's kind) in the event `after` map as in
  `record_state`. Selecting `<p>` selects the pair; `ref_kind__<p>` alone is not
  selectable. A fixed reference is one column. `ref_index__<p>` is in no tier-1 answer:
  the referenced record's index is its own `record_index`.

**`membership_state` and membership events.**

- `PlaybackEvent.join_index` is the membership row's `join_index` on a `join` or a
  `leave` (a `leave` carries the `join_index` of the row it closes), `None` on a record
  event.
- The membership `after` map is `record_id`, `join_index` (its decimal string), then
  the selected fields' columns. `fields=()` gives `record_id` and `join_index`.
- `membership_state` columns: `record_id`, `joined_sim_time`, `join_index` (`int64`),
  the fields, then `joined_sim_time_ts`.
- `join_index` is always published. With `record_id` it is the membership row's key,
  so two stays of one patient in one bed are two rows. Apply a `leave` to a snapshot by
  matching `(record_id, join_index)`, not the payload.

**Instance restriction reaches the snapshot.** `record_state(kind)` keeps only the
atom's `record_ids` and `membership_state` only its `owner_record_ids`, when given. Loom
already passes both from its plans; under the old pin `snapshot` ignored them and
returned every record.

## Errors and notices

- A bundle `corrupt` wrote (its `base.json` carries `forge_corruption`, a "marked"
  bundle) plays as well as it can. A selection naming a property or field the bundle's
  table lacks omits it and gives one `column-absent-from-corrupted-bundle` notice per
  name, at `open_playback`. Under the old pin that was a `PlaybackError`. An unmarked
  bundle still raises: `"kind 'patient' has no property 'status'"`.
- Kinds, membership pairs, identity names and a named `slice_only` property are
  strict on every bundle, and `unknown kind {kind!r}` is the message loom matches.
- Tier-1 notices all come at open, during loom's build, so loom prints them as it
  prints every notice it collects.
- A source shape's `state()` and `window()` give `slice-only-column-omitted` (one per
  `slice_only` column a unit auto-projects) and, on a corrupted bundle whose elected key
  is not one-to-one with `record_id`, `elected-key-duplicate`. That notice comes on every
  ask that meets the conflict, at tick time. Loom prints notices only after it builds a
  board, so a tick-time notice is not shown today; whether to show it is loom's call.
- `Notice` and `NoticeSink` import from `fabulexa_forge.playback`, beside
  `open_playback`. The module behind them is `fabulexa_forge.notices`; nothing imports
  it from its old home under `exporters`, and loom duck-types notices (`code`,
  `message`), so loom needs no import change.

## Fixed behaviour loom inherits

- A duplicated record's copies replay in the same order on every run. Each copy gives
  its own `c` / `u` / `d` events with consecutive `seq`; copies that differ come sorted
  by their values, the same copy first at every instant.
- `snapshot` honours `record_ids` and `owner_record_ids` (above).
- Shaped `state()` over a source shape works on both real emits, where the old pin ran
  DuckDB out of memory.

## Latency at real scale

Measured on composite `5f64ab82`'s security-logs and nhs emits, one run per call, at
forge's defaults (four DuckDB threads, the 3 GiB DuckDB memory limit), transparent huge
pages `madvise` on every figure. Horizons are ¼, ½ and ¾ of `slice_at`, and `slice_at`
for `state`. Every call peaked under 4 GiB.

| Ask (loom's tick) | security-logs | nhs |
|---|---|---|
| shaped `state`, source shape | 2.2 / 3.9 / 5.2 / 6.8 s at ¼ / ½ / ¾ / `slice_at`; ask peak 1.23 / 1.88 / 2.75 / 3.52 GiB | 0.9 / 1.6 / 3.0 / 4.3 s; 0.89 / 1.08 / 1.30 / 1.63 GiB |
| shaped `state`, dimensional shape (whole process: the ask plus hashing) | 7.2 – 15.4 s; 1.54 – 2.52 GiB | 2.3 – 6.0 s; 0.82 – 1.60 GiB |
| shaped `window(T − slice_at/10, T)`, source shape | 2.3 / 3.6 / 5.2 s at ¼ / ½ / ¾; 1.28 / 2.06 / 2.66 GiB | 0.9 / 1.5 / 2.7 s; 0.83 / 1.09 / 1.28 GiB |
| shaped `window`, dimensional shape | 6.0 / 8.4 / 10.9 s; 1.58 / 1.75 / 1.84 GiB | 3.0 / 4.5 / 6.2 s; 1.12 / 1.42 / 1.60 GiB |
| tier-1 `snapshot` | ≤ 2.9 s (`engine__decision`, 438,499 records, at ¾); 0.14 – 0.22 s for `host` | ≤ 0.76 s |

Loom does not call tier-1 `events` or `seek`. For reference: `events(None, None)` over
security-logs `host` + `host.roles__bound` (the largest selection) took 28.6 s at
2.92 GiB, and `seek` at most 21.4 s.

Loom's spec runs each of these asks on its 50 ms tick, so each stalls the board for its
length. A horizon compile costs seconds at real scale because it is the reconstruction
itself; forge does not make it fit a tick. Where loom runs these asks, and what a board
shows meanwhile, is loom's design.

## Stream head

- A stream's `where` keys are base column names (`prop__<p>`, `origin`, …).
- An any-kind reference streams as `<p>` / `<p>_kind`.
- Engine-written columns are payload.
- `init --mode streaming` proposes every records kind, engine kinds included.

## Packs and recordings

- `open_emit` refuses every `base_format_version` but the supported one, so a
  format-12 pack does not open. The format-15 packs are published by the forge plan's
  dataset step (section 5); `fabulexa-forge datasets get` serves them from then.
- Loom's recordings are bound to a pack hash, so a recording made over an old pack does
  not replay over a new one.
