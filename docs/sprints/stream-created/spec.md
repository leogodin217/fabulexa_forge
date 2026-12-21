# Sprint: stream-created

A state-changes stream can carry when its record was created. Plan `finish`, before loom's G2. Standard tier, small.
Branch `stream-created`, cut from `revendor-20` at `7a8058cf`. Finding: `a-state-changes-stream-cannot-carry-a-record-s-creation-time`.

## Cause

A kind stream's after-image is its published identity surfaces, then its `properties`: bare names of `prop__` columns.
`created_sim_time` is a structural column of `records__<kind>`, so no entry can name it. Source's `state` table has it
(`created_at`, or the author's `placed_at`). A sink that builds the table from the after-image has no such column.

The `ts` of the `c` is not a substitute. Under a `state` selection a `c` is also written when a record enters or
re-enters the selection, and a consumer that starts from a seek's `r` never sees the `c`.

## Grammar

One optional field on a kind stream. Its value is the author's name for the column:

```yaml
streams:
  - name: cascade.order
    kind: order
    created_sim_time: placed_at          # optional; absent = today's bytes
    properties: [state__order_fulfillment, for_account]
    render:
      created_sim_time: date             # optional; absent = timestamp
```

- The key is the base column, as in source's `rename: {created_sim_time: placed_at}`: that line is copied between the two configs.
- The value is the text source's column prints: the anchor's wall clock, pinned by `pinned_temporal_text_sql`
  (`2024-01-15 13:00:00`). `render.created_sim_time` takes source's bare form: `timestamp`, `date`, `time`, `timestamptz`. `rebase.grain` applies.
- Its place is after the identity entries and before the properties.
- It is payload: it changes no event, order, `seq`, `ts` or message key.

## Decisions

1. **A field of its own, whose value is the output name.** Rejected:
   - *`properties: [created_sim_time]`*: `properties` holds bare author names, and an author may have a property called that
     (`prop__created_sim_time`). The same clash keeps `origin` out of `properties` (streaming.md § Rationale).
   - *`rename: {created_sim_time: placed_at}` alone*: `rename` relabels what is published and never adds a column.
   - *A list, `instants: [created_sim_time]`, named through `rename`*: with decision 3 the list has one legal member,
     and it needs a default name nobody asked for.
   - *`{name: placed_at, as: date}`*: a second place for a rendering that `render` already holds in every mode.

   Would change the call: a second structural column worth streaming. It gets its own field in the same way.
2. **`created_sim_time` is the key, not `created_at`.** Config keys are source identities in every mode; `created_at` is one of source's output names.
3. **`updated_at` does not come along.** On a `c` or a `u` it is the event's own instant, which `ts` already gives. Beyond that it is wrong or costly:
   - Source's `updated_at` counts a write to every tracked property. A stream with `only` or `ignore` has no event for
     the writes it leaves out, so the last image would be older than the table's cell. Cascade ignores columns on all nine topics.
   - On an `r` (a seek's, or the closing one at `slice_at`) it is not the event's instant: it needs the recorded trail at T, a second relation.

   A sink that wants a last-changed column takes `ts`, and it then means "last change this topic carries".
4. **`deactivated_at` and `active` are not added.** A `d` says both: its `ts` is `deactivated_at`, and `active` is false from then on;
   every other event is of an active record. Under a `state` selection a `d` also means the record left the selection, so there the `d` alone does not tell the two apart.
   Reported, not built: nobody asked.
5. **A `d` does not carry the column.** The brief says "constant in every event, `r` and `d` included". The value is constant for
   the record's life, but a `d` publishes no after-image: JSONL writes `after: null`, Debezium the key-only `before`.
   streaming.md records that as the tombstone (§ The Debezium format), and it is what lets a compacted topic drop the key.
   Adding one payload column to it would change that contract and give JSONL and Debezium different contents.
   A sink deletes, or marks deleted, by key. **Control ruled this on 2026-12-21**: a `d` stays as it is, and the docs say the column is in every event that has an after-image (`c`, `u`, `r`).
6. **Kind streams only, every kind; membership streams refuse the field** (unknown field, at load). Each records row has a creation instant.
   A membership event is about an interval, whose instants are its `join` and `leave`, each its own event's `ts`. Source's junction table has no creation column either.
7. **No anchor: refused** (`TemporalRenderRequiresAnchor`), with or without a `render` entry. Source refuses too. Raw nanoseconds as text under `placed_at` would read as a wrong value.
8. **The cell is the event's own records row's**, so each copy of a duplicated record carries its own. On a repeating kind the
   join key becomes `(record_id, row_ordinal)`: copies may differ in this cell alone, which the copy rank does not see.
9. **`init` does not propose it, and its output does not change.** The value is a name, and a name is the author's. Naming the field in `init`'s
   trailing comment was built and taken out: the first gate showed that two goldens hold that text (`init-streaming` in the clean-identity goldens,
   `spanning` and `spanning-rejoin`), and this sprint may move none. Control may allow those two moves; the change is one line.
10. **Loom's guide**: the section goes in `docs/migrations/loom-base-format-19.md`, the newest on this branch and where the stream head's
    last change is described. `revendor-20-a` creates the format-20 guide as a new file, so the two do not conflict.

## Refusals

| Where | Condition | Error |
|---|---|---|
| load | `created_sim_time` is empty, or written with no value | `ValidationError` |
| load | the field is set and `properties` also names `created_sim_time` | `ValidationError`: one name, two columns |
| load | the field is set and `rename` has the key `created_sim_time` | `ValidationError`: the field already names it |
| load | a bare rendering (`date`) on any other `render` key, or with the field absent | `ValidationError`, pointing at `{instant: …}` |
| load | the field is set and `render.created_sim_time` is a typed form (`{instant: …}`, `{decimal: …}`) | `ValidationError`: takes a bare rendering |
| load | the field on a membership stream | `ValidationError` (unknown field) |
| eager pass | no anchor resolves | `TemporalRenderRequiresAnchor`, naming stream and field |
| eager pass | the name equals another output key or a published identity key | `StreamOutputNameCollision` |

A stream without the field keeps today's meaning for a property that happens to be named `created_sim_time`, in `properties`, `rename` and `render`.

## Changes

| File | Change |
|---|---|
| `config/models.py` | `KindStream.created_sim_time: str \| None`; `KindStream.render` also admits `TemporalRender`; the load rules above. `MembershipStream` and `StreamRenderElection` unchanged |
| `exporters/streaming/presentation.py` | `resolve_stream_output_columns` takes `created_name: str \| None` (required) and claims one payload entry, source `created_sim_time`, after the identity entries |
| `exporters/streaming/engine.py` | the anchor rule; the render gate and the marked-bundle key drop leave the field's `render` entry alone; the live fold's cells join also carries `created_sim_time`; `_render_select_list` renders it; the seek snapshot renders its own `created_sim_time` column, publishes it, and orders a repeated record's copies by it |
| `playback/stream_render.py` | the Debezium value schema passes the stream's name through |

Three call sites must pass the same name: the live events, the seek and the Debezium schema. They read it from the resolved stream.

No change to the reader, conformance, corrupters, the derivations or any golden.

**Other surfaces.** Tier-1 playback has no stream config; its record snapshot already has `created_sim_time` and `created_sim_time_ts`.
Tier 2 plays source's own `created_at`. The stream head, its seek and its render, the mixer and Kafka read the engine's events, so they follow.
Streaming has no incremental windows; its bounded asks are checked instead, against source's window at the same cutoff.
On a corrupted bundle the column cannot be absent, because no corrupter operation drops or renames a structural column, so no notice is added.

## Phases

### Phase 1: the column on the wire

The four source files above, and the tests.

| Test file | Proves |
|---|---|
| `tests/config/test_stream_config.py` | the field parses; each load refusal; a property named `created_sim_time` still works without the field |
| `tests/exporters/streaming/test_presentation.py` | the entry's place and name; collisions with a property, a renamed property and an identity key |
| `tests/exporters/streaming/test_created_instant.py` (new) | everything below |

`test_created_instant.py`:

1. **Constant.** For every record of a world, the value is one text on all its `c`, `u` and closing `r`; a `d` has `after: null` and Debezium's key-only `before`.
2. **State selection.** A record that re-enters keeps its creation instant, and it differs from the second `c`'s `ts`.
3. **Agreement with source.** For every kind of the spanning world and every record, the feed's text equals source's `created_sim_time` cell written as CSV:
   default, `date`, `time`, `timestamptz`, a zone with a daylight-saving change, and `rebase.grain: second`.
4. **`compare`.** Write a sink's table from the last after-image per record as CSV and `compare_datasets` it with the source export (DuckDB): equal. Without the field: `column-missing`.
5. **Cutoffs.** `events(None, T + 1)` folded to a table agrees with source's window at cutoff T on the column; each bounded event equals its whole-tape self.
6. **Seek.** A seek's `r` carries the value, before and past `slice_at`, and equals the closing `r` byte for byte at `slice_at`, in both formats.
7. **Envelopes.** JSONL key order; Debezium `after`; the value schema's field list equals the after-image's keys with schemas on, for both `table_identity` values, and `value_schemas()` lists it.
8. **Corrupted bundle.** A duplicated record whose copies differ only in `created_sim_time` streams each copy's own instant, in one order at `_BATCH_ROWS` 1 and the default and on a seek; `render.created_sim_time` draws no notice on a marked bundle.
9. **Opt-in.** With the field removed from the after-image, the events equal the run without it (`seq`, `ts`, keys, all other entries). The existing goldens prove the bytes of configs without it.
10. **Refusals** of the eager pass: no anchor, with and without `render`; the collision, led by the stream's name.

### Phase 2: what authors read

- `docs/architecture/streaming.md`: a section on the field beside § Output names and `rename`; the lines it makes false (after-image columns, `render`, corrupted bundle, `init`, validation rules, one-producer order); decisions 1 and 3 to 8 as Rationale and Boundaries.
- `docs/architecture/value-rendering-elections.md`, `temporal-elections.md`: the bare form attaches to a stream at this one key. `stream-playback.md` § Seek. `docs/CAPABILITIES.md`.
- `.claude/skills/export-config/SKILL.md` § Streaming: when to name it, with source's `rename` line beside it.
- Recipe `examples/recipes/streaming/stream-created/` and its row in `docs/recipes/README.md`.
- `docs/migrations/loom-base-format-19.md`: the section of decision 10.

## Predicted moves

No golden moves, and no golden is added. The new recipe is a new folder with its own `expect.yaml`. `init --mode streaming` prints what it printed.

## Gates

`make check` through control's gate, once per phase. One review per phase; the sprint ends with one review of the whole diff.
