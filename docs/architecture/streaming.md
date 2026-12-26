# Streaming Exporter

**Status:** Implemented. Code is the contract — see
[`exporters/streaming/`](../../src/fabulexa_forge/exporters/streaming/)
(`types.py`, `engine.py`, `jsonl.py`, `driver.py`, `init.py`),
[`config/`](../../src/fabulexa_forge/config/) (`StreamConfig`,
`load_stream_config`), and
[`tests/exporters/streaming/`](../../tests/exporters/streaming/),
[`tests/config/test_stream_config.py`](../../tests/config/test_stream_config.py),
[`tests/test_cli_stream.py`](../../tests/test_cli_stream.py). Public API:
[`exporters/streaming/__init__.py`](../../src/fabulexa_forge/exporters/streaming/__init__.py).

The `fabulexa-forge stream` verb replays the base layer as an ordered, temporally-honest
event stream of author-**declared streams**. Each stream is declared by name, and the name
*is* the topic — the Kafka topic, the `<name>.jsonl` filename, the `events_per_topic` key.
A stream feeds from exactly one kind or from exactly one membership table — the source
exporter's declared-table grammar transposed to an event stream, so each feed carries its
own name and its own column list. The verb carries two content axes. `state-changes` replays
the `history` change ledger: the bundle's `history` table is a change-event ledger ordered
by `sim_time`, and `records__<kind>` carries each record's `created_sim_time` /
`deactivated_at` / `active` lifecycle spine and its current type-1 property values;
together they are a natural CDC stream — the shape a Debezium connector emits off an OLTP
database — and the exporter reconstructs, per record, the full row at every instant the
row changed and emits those reconstructions as ordered `c`/`u`/`d` change events.
`membership-events` replays the `membership__<K>__<p>` interval tables: each materialized
membership interval unpivots into a `join` event and, when the element left within the
slice, a `leave` event, sourced directly from the interval tables (collection-valued
property changes emit no `history` rows, so a history-sourced fold is blind to them). It
is a **delivery driver, not a shape-mode**: it declares no `mode`, no target schema, no
grain, and carries its own top-level `StreamConfig` envelope, a sibling of `ExportConfig`.
It reads through the Stage-1 reader only, composes the derivations layer's
row-state-events fold (`state-changes`) or membership-events fold (`membership-events`)
for its event content, and is the fourth consumer of the cross-mode key-election surface
([`key-election.md`](key-election.md)) — the elected surface is the message key.
The engine reads each declared stream in batches through the reader and merges the
streams lazily, so the `stream` verb, stream playback and the mixer each hold a bounded
window of the tape, never the whole of it (§ Bounded reading).

Each declared stream carries the three author surfaces the batch modes carry, with their
semantics: an **output vocabulary** (per-stream `rename`, plus `kind_labels` /
`kind_label` wherever a kind name renders as a value), **row selection** (`where` on both
stream shapes, and `state` on a kind stream), and **change scope** (`only` /
`ignore` on a kind stream). Vocabulary is presentation and never reaches event membership;
selection and change scope decide which events exist and never reach how survivors order.

```
emit (run.duckdb + base.json @ the supported `base_format_version`)
   │  (reader: Emit + Sidecar; trunk-only — sole branch)
   ▼
content fold (one per declared stream, derivations layer)
   state-changes:     row-state-events  (c at created_sim_time | u at each later history sim_time | d at deactivated_at)
   membership-events: membership-events (join at joined_sim_time | leave at left_sim_time when non-null)
   one full payload (after-image, the stream's declared projection) per event
   ▼
engine: one query per stream (fold, classified by `state` ▸ render ▸ where semi-join ▸ ORDER BY), read in batches ▸ lazy k-way merge by canonical order ▸ stamp global seq
      ▸ stamp topic = stream name + route_table (leaf) ▸ render elected key ▸ resolve output keys + kind vocabulary ▸ render ts
   ▼
format: jsonl {seq, op, ts, entity, key:{<elected>}, after}
      | debezium {schema?, payload:{before, after, source, op, ts_ms, transaction}} ▸ sink
   stdout (all topics interleaved, global seq order) | file (one <topic>.jsonl per topic)
```

---

## Surface

| Module | Owns |
|---|---|
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | `StreamConfig` (the `content` axis, the `streams` declaration list, and the cross-mode `keys` election block), the `StreamDeclaration` union — `KindStream` (name / kind / `identity` / `created_sim_time` / `properties`) and `MembershipStream` (name / `MembershipRef` / `identity` / `fields`), discriminated on which of `kind` / `membership` an entry carries so a shape-mixing declaration is unrepresentable — the `rename` object form `PairRename`, the optional `StreamEnvelope` block, the optional `DebeziumConfig` (home of `table_identity`) / `DebeziumSourceIdentity` block, and the optional `KafkaConfig` connection block — the top-level streaming envelope and its parse-time validators |
| [`config/loader.py`](../../src/fabulexa_forge/config/loader.py) | `load_stream_config` — YAML → validated `StreamConfig`, hard-bound (no mode dispatch) |
| [`exporters/streaming/types.py`](../../src/fabulexa_forge/exporters/streaming/types.py) | `StreamEvent` (one format-agnostic change event — `op` admits `c`/`u`/`d`, `join`/`leave`, and the snapshot-read `r` — a seek's ([`stream-playback.md`](stream-playback.md) § Seek) or a whole-tape play's closing `r` (§ Per-stream folds and after-images); carries `topic`, `route_table`, and the rendered `key_column` / `key_value` pair) and `StreamOutcome` (run counts) |
| [`exporters/streaming/engine.py`](../../src/fabulexa_forge/exporters/streaming/engine.py) | `iter_stream_events` — the up-front business-rule pass (per-stream resolvability, the vocabulary / naming / selection / change-scope gates, the election gates), then per-stream query composition (kind-shaped: the row-state-events fold with change scope = the stream's declared audited set and projection = the declared `properties`; membership-shaped: the membership-events fold over the located table and `fields`; each built unordered, wrapped by its render elections and its `where` semi-join, and ordered by the stream's order key at the outermost `SELECT`), batched reads through `Emit.query_batches`, the lazy cross-stream k-way merge, `seq` stamping, per-event `topic` / `route_table` stamping, identity-projection resolution and gating (`resolve_identity_projection` / `resolve_stream_identities` — the per-stream gated published-surface set), elected-key rendering, the render seam that reads each value back in its wire type, `deliver_text_carried_values` (the `stream-value-sent-as-text` counts), output-key assembly, and Python-side `ts` rendering; `resolve_streams` — the eager pass factored as a standalone resolution (`StreamResolution`, a pure function of sidecar and config that reads no row) the playback surfaces run at open; `iter_resolved_stream_events` — the bounded post-pass iterator (pure row selection, entry-point-invariant `seq`, reading stopped at `end`) and `iter_resolved_snapshot_events` — the seek `r` phase, both promoted by the stream head ([`stream-playback.md`](stream-playback.md)); `streams_with_events` — the declared streams with at least one event, one `SELECT EXISTS` per stream over its fold and selection, no event row read (the mixer's `--consumer` gating set, [`mixer-control-plane.md`](mixer-control-plane.md)); `build_topic_set` — the run's topic set (the declared names, declaration order) |
| [`exporters/streaming/presentation.py`](../../src/fabulexa_forge/exporters/streaming/presentation.py) | The per-stream naming and vocabulary resolution — `IdentityProjection` / `OutputEntry` (the runtime types), `resolve_identity_output_key` (the single producer of every published identity surface's wire name), `resolve_stream_output_columns` / `resolve_membership_output_columns` (the single naming authority: the ordered `OutputEntry` list — identity entries and payload entries with their resolved output keys and wire types — both the after-image assembly and the Debezium value-schema build read), `resolve_stream_kind_vocabulary` (the run's kind vocabulary, validated and returned as the declared value mapping), `resolve_stream_envelope_kind`, and `apply_kind_vocabulary` (the per-value identity-fall-through map). Pure config + sidecar; imports neither the engine nor the drivers |
| [`exporters/streaming/selection.py`](../../src/fabulexa_forge/exporters/streaming/selection.py) | `resolve_stream_selection` — a stream's declared `where` resolved to its semi-joins and its checked `state` handed to the fold: the selection-spine SQL (the satisfying record ids; owner ids, membership-shaped) for the engine to compose as a semi-join: the base-column key walk, the constant-column gate and plan-time literal casts over the shared parent-lookup relation ([`selection-spine.md`](selection-spine.md)), and the per-element out-of-domain notice. Reads the sidecar only |
| [`exporters/streaming/routing.py`](../../src/fabulexa_forge/exporters/streaming/routing.py) | The Layer-A leaf derivation — `route_attributes` / `membership_route_attributes` (the per-event `route_table`, consumed by the Debezium `source_table` masquerade) — and the election-support sidecar read `kind_reference_targets`. A membership table's reference fields are the reader's `membership_reference_fields` |
| [`exporters/streaming/wire.py`](../../src/fabulexa_forge/exporters/streaming/wire.py) | `WireType` and the one place it is decided: `wire_type_for_declared` / `wire_type_for_election` / `wire_type_for_surface` / `wire_type_for_targets`, the SQL that reads a fold's text back in it (`typed_cell_sql`) and the JSON value of a fetched cell (`encode_wire_value`) (§ Values on the wire) |
| [`exporters/streaming/encoding.py`](../../src/fabulexa_forge/exporters/streaming/encoding.py) | `ExactNumber` (a decimal written as its own digits), the `WireValue` type, and `encode_pinned` — the single byte-stable JSON encoder shared by every sink (stdout / file / kafka), so a given `(event, fmt, anchor, schema)` yields byte-identical message bodies across all three |
| [`exporters/streaming/jsonl.py`](../../src/fabulexa_forge/exporters/streaming/jsonl.py) | `render_jsonl_object` (the JSONL object shape, keyed by the elected key map) and `resolve_entity_field` (the run's name for the `entity` field) |
| [`exporters/streaming/debezium.py`](../../src/fabulexa_forge/exporters/streaming/debezium.py) | `render_debezium_message` / `build_debezium_value_schema` / `rebased_epoch_ms` (the Debezium value-message shape, the embedded Connect schema, and the epoch-millisecond timestamp) |
| [`exporters/streaming/kafka_sink.py`](../../src/fabulexa_forge/exporters/streaming/kafka_sink.py) | `resolve_bootstrap_servers` (CLI → config block → environment bootstrap precedence) and `write_kafka_stream` (the Kafka producer lifecycle — topic pre-creation, per-event produce keyed by the elected key map, flush-before-return); `confluent-kafka` is imported lazily here only |
| [`exporters/streaming/pacer.py`](../../src/fabulexa_forge/exporters/streaming/pacer.py) | `ResolvedClock` / `resolve_clock` / `pace_events` — the realtime-pacing surface the driver composes. Its contract is owned by [`streaming-pacing.md`](streaming-pacing.md) |
| [`exporters/streaming/driver.py`](../../src/fabulexa_forge/exporters/streaming/driver.py) | `stream_export` — the delivery driver over the playback seam's stream head and render surface ([`stream-playback.md`](stream-playback.md) § The delivery driver): opens `StreamPlayback`, resolves `StreamRender`, consumes the whole-tape events → (pace when realtime) → sink; owns sink selection and framing, the Kafka anchor business rule, and the declared-but-empty-topic backfill (empty files + zero counts); `write_line_stream` — the format-agnostic stdout / per-topic-file line writer over the render's `encode_pinned` bytes, each line written as its event arrives, with the `paced` per-line flush ([`streaming-pacing.md`](streaming-pacing.md)) |
| [`exporters/streaming/init.py`](../../src/fabulexa_forge/exporters/streaming/init.py) | `generate_stream_init_config` — the `init --mode streaming` proposal engine (§ `init --mode streaming`); tests in [`tests/exporters/streaming/test_init.py`](../../tests/exporters/streaming/test_init.py) |
| [`derivations/row_state_events.py`](../../src/fabulexa_forge/derivations/row_state_events.py), [`derivations/membership_events.py`](../../src/fabulexa_forge/derivations/membership_events.py) | The composed event-content folds — their semantics are owned by [`derivations.md`](derivations.md) § The row-state-events derivation and § The membership-events derivation |
| [`cli.py`](../../src/fabulexa_forge/cli.py) | `cmd_stream` — the `fabulexa-forge stream` verb, flag-level usage checks (including the `--speed` / `--idle-cap` / `--fast` clock checks and the `--sink stdout\|file\|kafka` / `--out` pairing), clock resolution, the `--bootstrap-servers` flag and `FABEXPORT_KAFKA_BOOTSTRAP` read for the kafka sink, the `init --mode streaming` arm, and the `(ReaderError, ExporterError)` funnel |
| [`anchor.py`](../../src/fabulexa_forge/anchor.py) | The `EffectiveAnchor` the engine renders each event's `ts` from — see [`anchor.md`](anchor.md) |

## Boundary

- **Input.** An open `Emit` (trunk-only — sole branch), a validated `StreamConfig`,
  a resolved `EffectiveAnchor` — `None` is admissible for `jsonl` (raw-ns
  timestamps) but not for `debezium`, whose `ts_ms` must be epoch-milliseconds — and a
  caller-supplied `NoticeSink`, required with no default ([`notices.md`](notices.md)); a
  caller wanting silence passes a discarding sink. The
  driver consumes no target-schema file and no domain knowledge.
- **Output.** Newline-delimited JSON change events — a JSONL object or a Debezium
  value message per line — to **stdout** (all topics interleaved in global `seq` order)
  or to a **directory** (one `<topic>.jsonl` per topic in the run's topic set, including
  declared-but-empty ones); or, on the **kafka** sink, one message per event to a Kafka
  broker (one topic per declared stream, each pre-created with a single partition). The
  output is an event stream, not a relation.
- **Reader-first; authors no base-table SQL.** Every table and column fact flows from
  the `Sidecar`. The driver composes the row-state-events derivation (`state-changes`) or
  the membership-events derivation (`membership-events`) for content and reuses the reader's
  sidecar accessors for the records spine and membership tables. It finds a membership
  table only through the reader's locator (`Sidecar.membership_table` /
  `Sidecar.membership_tables`) and its reference fields only through
  `membership_reference_fields`; no streaming module composes a membership table name or
  reads an owner or property out of one. It hard-codes no column list, reads every stream
  through `Emit.query_batches`, and renders each event's `ts` in Python from the anchor.
- **The streaming sinks are not generic writers.** Every streaming sink — stdout,
  file, and kafka — consumes a lazily merged, `seq`-stamped `Iterable[StreamEvent]` —
  not a `SELECT` — and adds non-relation targets (stdout, a
  Kafka broker). They are therefore streaming-local, co-located with the engine, and are
  **not** members of the generic `writers/` family and do not use its `SELECT →
  typed Arrow read → row-count` contract.
- **Forbidden imports.** No dependency on the bundle's producer; the vendored
  `contract/` is the only coupling. `confluent-kafka` is an optional install extra
  (`[kafka]`), imported lazily inside the kafka sink only — never at package import time,
  so the boundary is physical for a non-kafka install. Layer direction: the engine
  imports derivations, config, reader, anchor, and errors — never `writers` or `cli`; the
  driver imports the engine and the format/sink modules — never `cli` or `writers`.

## Semantics

### The content × format × sink model

The streaming exporter is organized along three independent axes:

| Axis | Value | Meaning |
|---|---|---|
| `content` | `state-changes` | The event content: per-record `c`/`u`/`d` full-row reconstruction from `history` + the records spine, closed by an `r` at `slice_at` wherever a live row's records cells disagree with that reconstruction. Selects the row-state-events fold; every declaration must be kind-shaped (`KindStream`). |
| `content` | `membership-events` | The event content: per-interval `join`/`leave` events from the `membership__<K>__<p>` tables. Selects the membership-events fold; every declaration must be membership-shaped (`MembershipStream`). |
| format | `jsonl` / `debezium` | How each event is rendered — a flat JSONL object, or a Debezium value message (see § The Debezium format). Both formats render both content types. |
| sink | `stdout` / `file` / `kafka` | Where the rendered stream is delivered — interleaved on stdout, one `<topic>.jsonl` per topic, or one Kafka message per event (see § The Kafka sink). |

Each axis is a closed `Literal`, so a further content type, format, or sink is
additive. `content` selects the fold family the engine reads and the required
declaration shape of every `streams` entry. The model composes: `content` selects the
fold, format renders each `StreamEvent` to a serializable object, and the sink delivers
it. *Delivery timing* is an orthogonal fourth knob: an optional `clock` paces the
rendered stream against wall-clock time without touching any of the three axes or the
bytes (see [`streaming-pacing.md`](streaming-pacing.md)). It is unpaced by default.

**One content per config; two configs for a feed of both.** A config carries one
`content`, so a kind's record events and its collection's `join`/`leave` events (an
event's `bindings`, say) cannot share one config. A feed that needs both is two
configs, one per content, each streamed to its own output; each output carries its own
`seq` from 1, so `seq` orders events only within its own output. A consumer that wants
one interleaved feed merges the two by `ts`, which renders the same way in both when
both configs resolve the same anchor (§ Timestamp rendering). Events at one instant in
different outputs have no canonical order between them; the merge below puts the
records output first and keeps each output's own order by its `seq`:

```sql
-- DuckDB, over two `--sink file` outputs (one <topic>.jsonl per topic each)
SELECT feed, json
FROM (
    SELECT 1 AS feed, json FROM read_ndjson_objects('records_out/*.jsonl')
    UNION ALL
    SELECT 2 AS feed, json FROM read_ndjson_objects('bindings_out/*.jsonl')
)
ORDER BY CAST(json ->> 'ts' AS TIMESTAMPTZ), feed, CAST(json ->> 'seq' AS BIGINT);
```

With no anchor, `ts` is raw nanoseconds: order by `CAST(json ->> 'ts' AS BIGINT)`
instead. Compare instants, not `ts` strings: an ISO-8601 string with an offset does not
sort by instant across a daylight-saving change. Several content types in one config
are not planned (forge decision sheet S11).

### Declared streams

A run's output is a list of **declared streams**. The declaration unit mirrors the
source exporter's declared table: a stream addresses exactly one kind, or exactly one
membership table.

| Declaration | Resolves to |
|---|---|
| `kind: K` | The one `records__<K>` table — the whole kind |
| `membership: {kind: K, property: p}` | The one `membership__<K>__<p>` table |
| A kind or membership table appearing in no declaration | Not streamed. Omission is the exclusion mechanism |
| Two streams covering the same kind | Legal — both stream it (the source-mode overlapping-declaration posture); each event of the shared kind appears once per covering stream, with distinct `seq` |
| Two streams declaring one `name` | Error — never a silent merge. Cross-stream topic merging is not expressible; a combined feed is declared as one stream |

`name` is author-verbatim and is the topic: the Kafka topic, the `<name>.jsonl`
filename, and the `events_per_topic` key. There are no default stream names to derive
(`init` proposes names verbatim from sidecar identity). Because the sink is a CLI flag —
a config never knows its sink — `name` must be legal for all three up front: it is
validated at parse time against the topic-name rule — `^[A-Za-z0-9._-]+$` and not `.` or
`..` (the Kafka topic-name convention, and a `<name>.jsonl` filename stem safe on every
filesystem — path traversal is unrepresentable). One eager rule covers every sink; no
delivery-time naming verdict exists.

The declaration grammar lives in [`config/models.py`](../../src/fabulexa_forge/config/models.py)
(`KindStream` / `MembershipStream` / `MembershipRef`); the two stream shapes are a
discriminated union on which of `kind` / `membership` the entry carries, so a
declaration mixing the shapes' fields is unrepresentable, not validated away. Recipes:
[`examples/recipes/streaming/`](../../examples/recipes/streaming/), indexed by
[`docs/recipes/README.md`](../recipes/README.md).

### Events are the facts; columns are a lens

A stream's **event set is payload-independent**: it is a function of the stream's
declared **row scope** (the kind × `where` × `state`) and its declared **change
scope** (`only` / `ignore`) — never of its column selection or its naming. One election
narrows it further, because it decides what a property contains: where a projected
property is published under `json_keys.keep`, a write that changes only left-out keys is no
change of it ([`json-keys.md`](json-keys.md)).

| Event | Fires |
|---|---|
| `c` | At each in-scope record's `created_sim_time`; on a stream with a `state`, at each instant the record enters the admitted states (its creation included, when it is created in them) |
| `d` | At each in-scope record's `deactivated_at`; on a stream with a `state`, at each instant the record leaves the admitted states |
| `u` | At every distinct history `sim_time` carrying a change to a property in the stream's change scope; a property under `json_keys.keep` changes when its kept keys do |

The `properties` list controls **only the after-image projection**. Two streams over one
kind with equal row and change scope, and the same `json_keys.keep` on the JSON properties
they publish, have the *same* event set, whatever else they project or however they name it; a `properties: []` stream is a notification feed — the
same events, identity-only payload ("something changed on this identity; dereference it
yourself"). A stream selecting only constant properties carries the same `u` events with
those constants as payload. This is row-level CDC semantics: a real connector emits an
event whenever the row changes, whatever the consumer projects — and it is exactly how
`membership-events` works (`join`/`leave` events are the intervals; `fields` only projects
the payload). One rule spans both content types.

The two scopes are the author's, and with `json_keys.keep` they are the *only*
declarations that move the event set. Row scope decides which records' events exist at all (§ Row selection); change scope
decides which instants of a surviving record fire a `u` (§ Change scope). Both are
declaration-level facts, fixed before any fold runs — which is why narrowing either one
never renumbers what remains out of order: dropped events consume no `seq`, and the
survivors keep the canonical order they would have had.

The slice-only policy is satisfied vacuously at the event level: `slice_only` implies
`history_tracked: false` (the contract's three-way `temporal_class`), so a `slice_only`
column contributes no history rows and has no change points to fire — no event
membership can derive from one by class, not by filter
([`slice-only.md`](slice-only.md)). Selecting a `slice_only` column is
refused outright (`StreamPropertySliceOnly`).

### Per-stream folds and after-images

Each declared stream reads its **own** fold over its own declaration — the
stream is an independent feed, exactly as its real-world counterpart would be.

| Condition | Result |
|---|---|
| `state-changes` stream | One row-state-events fold over the kind, `u` rows at the change points of the stream's change scope, classified against the stream's `state` when it has one, composed with its `where` as a semi-join on `record_id` (§ Row selection) |
| `membership-events` stream | One membership-events fold over the located table and `fields`, composed with the stream's `where` as semi-joins: owner keys on the owner `record_id`, element and member keys on the row key `(record_id, join_index)` |
| After-image column set | Per stream: the published identity surfaces (§ Identity projection), then the record's creation instant when the stream names it (§ The record's creation instant), then the stream's declared `properties` resolved in the kind's column order — the single column-order producer (`resolve_stream_columns`) is consulted per stream. The fold's own column list is complete by definition (it always carries `record_id`, and the kind's `presentation_id` where minted — [`key-election.md`](key-election.md) § Identity publication); the publication projection applies above the fold, never inside it. Each entry's **output key** is resolved beside it by the single naming authority (§ Output names and `rename`), so the Debezium value schema and the rendered rows are the same list, under the same names, by construction |
| After-image identity | One entry per published identity surface (§ Identity projection), in the kind's sidecar column order, ahead of the payload entries. Identity is never read from an after-image — every published non-`record_id` surface rides the fold's `record_id` and renders through its identity join (§ Message key) |

The payload-independence of the event set is realized **in the shared fold, not by
engine-side trimming**. The row-state-events fold takes two independently-scoped property
sets — a **change scope** governing `u` event membership and a **projection** set the
SELECT emits (see [`derivations.md`](derivations.md) § The row-state-events derivation).
Streaming invokes every kind-shaped stream's fold with change scope = the stream's
declared audited set (§ Change scope) and projection = the stream's declared
`properties`, two sets the author moves independently: the SELECT still emits exactly the
declared columns in the single producer's order — no engine-side column trimming, and the
schema ↔ row agreement invariant holds by construction. Source's event log invokes the
same fold with its own two sets; the playback seam invokes it with equal ones.

The after-image column set is a **per-stream fact** — two streams over one kind need
not share one.

**A repeated records row is carried once per row.** The fold's unit is a records row,
not a `record_id` ([`derivations.md`](derivations.md) § The row-state-events
derivation). A records table that repeats a `record_id` (only a corrupted emit can)
gives each row its own `c`, a `u` at each change instant of the record's change scope,
and a `d` when the row is deactivated, each event's current-value after-image read from
its own row: n·(1 + U + D) events for a record with n rows, U the record's change
instants and D 1 for a deactivated row. The count is the same under every `properties`
projection, because the change scope, not the projection, sets U; a `duplicate_rows`
defect of n−1 copies adds (n−1)·(1 + U + D) events, whichever columns the stream
publishes. The stream carries the injected duplicate rather than collapsing it, and
`defects.json` names it.

**A same-instant tie streams as several `u` events.** Where a property of the
change scope has several `history` rows of one series at one instant (a corrupted
bundle's `tick_collision` or duplicated `history` row), the fold emits one event
per tied state, in tie order with the as-of winner last, and each is its own `u`
at consecutive `seq` (the first is the `c` at a creation instant). The last one's
after-image equals the state at that instant. No event carries a tie ordinal:
`seq` orders the sub-events. The number of events depends on the change scope
only ([`derivations.md`](derivations.md) § The row-state-events derivation).

**A `state-changes` stream closes with `r` where the bundle disagrees with
itself.** Each kind stream's fold reconciles at the tape's end
(`TapeEndReconciliation(slice_at, live_rows_only=True)`, the sole branch's
`slice_at` read from the physical sidecar): one `r` event per records row live at
`slice_at` whose records cells disagree with its `history` as-of values there, over
every history-tracked property of the kind, one under `json_keys.keep` compared on its kept
keys. A row with a `d` gets none — the stream
delivered its delete, and a snapshot read sees only live rows. The `r` has
`event_sim_time` = `slice_at`, sorts after every event at or before it, takes an
ordinary consecutive `seq`, and carries the row's records cells as its after-image
(each published identity surface and every projected property). It fires under any
projection: an `r` whose disagreement lies only in a property the stream does not
project carries the last streamed image unchanged, so the event set and `seq`
never depend on `properties`. A duplicated record whose copies differ on a tracked
cell streams one `r` per disagreeing copy, in the copy order (§ Bounded reading).
On a conformant emit the cells equal `history` (C6) and no closing `r` occurs.
Which defects the closing `r` shows is [`defect-visibility.md`](defect-visibility.md)
§ The four rules.

**Engine-written columns are ordinary payload.** The lifecycle columns (`state__<L>`,
`run__<L>`, `entered__<L>`) and the capacity, booking and parent-link columns the engine
writes are `prop__` columns like any other: selectable in `properties` under their
property names, audited by their temporal class, and proposed by `init` unless
`slice_only` — `entered__<L>` is `slice_only` by default, so `properties` refuses it and
`init` omits it with a notice. In every after-image `state__<L>` is `null` exactly when
`run__<L>` is `0`, the contract's never-started lifecycle; a terminal state is kept.

**Value elections on after-images.** A declared stream's optional `render:` map
carries `decimal`, `json_keys`, `duration`, `bool_parse` and payload `instant`
entries keyed by the stream's bare property (or membership field) names; an elected
property's after-image entry (`c` / `u` / `r`, `join` / `leave`) carries the elected
value — a number with `s` fraction digits, the payload's published keys, a whole number of
days, hours or minutes, `true` / `false`, or the anchor-rendered instant — in the wire type
the election has (§ Values on the wire), and the Debezium value schema types the field to
match. The `d` tombstone, the message key, merge order, `seq`, and `ts`
are all unaffected. The authorities apply in the post-fold
SELECT that feeds the after-image assembly — the fold's values stay raw, and the
elected value equals the table modes' render of the same value
([`value-rendering-elections.md`](value-rendering-elections.md) § Streaming
attach). An `instant` entry requires a resolved anchor
(`TemporalRenderRequiresAnchor` at the eager pass); `date_parse` does not attach, and the bare
structural shorthand attaches at one key, `created_sim_time` (§ The record's creation instant).

**A zoned value prints in the anchor's zone.** The eager pass pins the resolved anchor's zone
on the emit whatever the stream elects, so every zoned entry of an after-image, and a `where`
element without an offset, reads in it; with no anchor both read in UTC
([`declared-types.md`](declared-types.md) § One zone for a zoned value).

### Values on the wire

A stream carries each value as what its column declares: a number as a JSON number, a truth
value as `true` or `false`, everything else as a string, and `null` for NULL. The JSONL
`after`, the `key` map, the Kafka key and the Debezium payload hold the same values. The
type comes from the sidecar (a column `corrupt` retyped is read as its new type), and one
module decides it, [`wire.py`](../../src/fabulexa_forge/exporters/streaming/wire.py), read
by the rows and by the Debezium schema alike.

| Declared type, or election | JSON value | Debezium field type |
|---|---|---|
| `TINYINT`, `SMALLINT`, `INTEGER`, `BIGINT` | number | `int8`, `int16`, `int32`, `int64` |
| `UTINYINT`, `USMALLINT`, `UINTEGER` | number | `int16`, `int32`, `int64` |
| `UBIGINT`, `HUGEINT`, `UHUGEINT` | string: the digits | `string` |
| `FLOAT`, `DOUBLE` | number; the strings `"NaN"`, `"Infinity"`, `"-Infinity"` for a value that is not finite | `float32`, `float64` |
| `DECIMAL(p, s)`, a `decimal` election | number with exactly `s` fraction digits | `float64` |
| `BOOLEAN`, a `bool_parse` election | `true` / `false` | `boolean` |
| a `duration` election | number, whole units | `int64` |
| `DATE`, `TIME`, `TIMESTAMP`, `TIMESTAMPTZ`, an `instant` election, the creation instant | string, in the form `ts` has (below) | `string` |
| everything else: `VARCHAR`, `UUID`, `ENUM`, `JSON`, `LIST`, `STRUCT`, a `json_keys` election | string: DuckDB's text | `string` |

An event of a kind keyed by `record_index`, with a `BIGINT`, a `decimal: [10, 2]` election
over a `DOUBLE`, a `DATE`, a `BOOLEAN`, a `HUGEINT` and a reference to a kind keyed by an
integer `presentation_id`:

```json
{"seq":1,"op":"c","ts":"2024-01-01T00:00:00+00:00","entity":"gadget","key":{"record_index":0},"after":{"record_index":0,"qty":5,"price":1.50,"due":"2024-01-05","ok":true,"big":"100000000000000000000","owner":1001}}
```

- **A number's digits are DuckDB's text of the value.** A decimal keeps its fraction digits
  (`1.50`) and passes through no float on the way. A consumer whose JSON parser makes every
  number a double loses the trailing zero, and the digits a double cannot hold.
- **An integer above 2^53 is still a number.** JavaScript's `JSON.parse` rounds it. A raw
  nanosecond column passes 2^53 after about 104 days of simulated time; an `instant` or
  `duration` election turns it into a value every parser holds.
- **Identity takes its surface's type.** `record_id` is a string, `record_index` and
  `join_index` are numbers, `presentation_id` is what its kind declares. A reference has the
  type of its target's elected surface. An any-kind reference or a membership member has the
  one type its declared kinds' surfaces share, or is a string when they differ, so a field
  never changes type from row to row.
- **An instant reads as `ts` reads**: `2026-01-05T08:00:00`, with six fraction digits when
  the fraction is not zero, and with the offset (`2026-01-05T08:00:00+00:00`) when the type
  or the rendering is `timestamptz`. A `DATE` is `2026-01-05`, a `TIME` `08:00:00`. The value
  equals the table modes'; the spelling does not, since their CSV puts a space where this
  has a `T`. A value Python's `datetime` cannot hold (`infinity`, a year outside 1 to 9999)
  and a `TIMESTAMP_NS` print DuckDB's text with the `T`. Epoch time and the raw count
  (`epoch_seconds`, `nanoseconds_from_start`) are JSON integers, `int64` in the Debezium
  schema ([`date-formats.md`](date-formats.md)).

**A value its field cannot carry goes out as the text it is.** `history.value` is text, and a
corrupt run may have damaged it. The stream mends nothing and hides nothing:

| Bundle | A number or boolean goes out as one | Otherwise |
|---|---|---|
| marked (`forge_corruption`) | only when its text is exactly the text DuckDB writes for the value | the text, a JSON string: `"twelve"`, `"12,345"`, `" 16"`, `"TRUE"` |
| unmarked | when the type reads the text: the contract lets a producer spell a value its own way (`7.50` for a DOUBLE) | the text, a JSON string |

- **A temporal column** follows the same rule. A text that is DuckDB's own, or already in
  the stream's form, goes out in the stream's form; any other goes out as it stands.
- **Under an election, an untidy text is not sent as text.** `decimal`, `instant` and
  `duration` render every text their source type can read: `" 7"` under `decimal: [10, 2]` goes
  out as `7.00` and is not counted. A text the source type cannot read goes out as itself. So
  does, on a marked bundle, a value the election cannot publish: one a `DECIMAL` cannot hold
  (`nan`, `inf`, too many digits), a length that is not whole units, a text that is neither of
  `bool_parse`'s two.
- **An id with no known key** goes out raw, a string in a field typed as a number too
  (§ Message key).
- **A schema change shows.** On a column `schema_drift` retyped from BIGINT to DOUBLE, the
  `history` text `7` is not the text of a DOUBLE (`7.0`), so it goes out as `"7"`.
- **A `UUID`, an `ENUM` or a nested value** is text on every bundle, so nothing marks a
  damaged one apart from its text.
- **One limit.** A zoned `history` text the type can read is printed in the session's zone
  before the stream sees it, so an untidy one goes out tidied.

Two events of a marked bundle whose `history` has `twelve` and ` 16` for a `BIGINT`, and
`TRUE` for a `BOOLEAN`:

```json
{"seq":5,"op":"u","ts":"2024-01-11T00:00:00+00:00","entity":"gadget","key":{"record_id":"g0"},"after":{"record_id":"g0","qty":"twelve","price":1.75,"ok":false}}
{"seq":6,"op":"u","ts":"2024-01-11T00:00:00+00:00","entity":"gadget","key":{"record_id":"g1"},"after":{"record_id":"g1","qty":" 16","price":2.75,"ok":"TRUE"}}
```

Record `g0`'s stream closes with an `r` that carries its cell. `g1`'s does not: ` 16` and its
cell's 16 are one value, so nothing disagrees.

```json
{"seq":9,"op":"r","ts":"2024-01-21T00:00:00+00:00","entity":"gadget","key":{"record_id":"g0"},"after":{"record_id":"g0","qty":15,"price":1.75,"ok":false}}
```

**The notice.** Before the first event the run prints one `stream-value-sent-as-text`
[notice](notices.md) per stream and field that carries such a value, with the number of
events that do, over the whole tape:

`notice: stream 'gadget' field 'qty': 2 event(s) carry a value of gadget.qty that is not written as a BIGINT, sent as the text it is. The field is a number or a boolean, so a consumer may refuse the text, or read it as 0 or false as Kafka Connect's JSON converter does`

The run finishes and exits 0. A conformant bundle never draws it.

**The Debezium schema keeps the declared type**, so such a message contradicts the schema
it embeds: `{"field":"qty","type":"int64","optional":true}` over `"qty":"twelve"`. What
happens next depends on the consumer, and that is the lesson: one that checks the payload
against the schema rejects the message, and one that does not check stores a wrong value. Two
things to know when the consumer is Kafka Connect:

- **Connect's own `JsonConverter` rejects nothing here.** With the schema embedded it
  reads a string in an `int64`, `float64` or `boolean` field as `0`, `0.0` or `false`, with no
  error, so the table holds a plausible wrong value. `"NaN"` and `"Infinity"` on a clean bundle
  become `0.0` the same way. To catch them, watch for forge's `stream-value-sent-as-text`
  notice, or check the types in the raw JSON before the converter.
- **A sink that does reject a record stops its task** at the first one unless it has a
  dead-letter queue: `errors.tolerance: all` and `errors.deadletterqueue.topic.name`. The
  queue takes what a converter or a transform fails on, and what a sink that supports it
  reports.

### Identity projection

A stream declares which identity surfaces its rows carry: the optional per-stream
`identity` list, on both stream shapes. Identity is **projected, never
property-selected** — `properties` and `fields` are payload, and the three surface
names sit outside the payload namespace entirely (below). Absent `identity`, the
stream publishes its elected surface alone: a stream declares what ships
(`properties` is required with no default; an absent `rename` means bare keys), so
the absent path publishes the minimum a topic cannot do without — its key.

| Shape | Declaration | Admissible surfaces | Absent |
|---|---|---|---|
| Kind-shaped | `identity` | `record_id`, `record_index`, `presentation_id` | The elected surface alone |
| Membership-shaped | `identity` (over the **owner**) | as above, resolved against the owner's election | The owner's elected surface alone |

The declared set resolves against the stream's gated election into an ordered
**published set** (`IdentityProjection`, resolved and gated by
`resolve_identity_projection` — recomputed as the same pure function by the engine's
eager pass and the driver's Debezium schema build, so the two cannot disagree). The
published set must contain the elected surface — a topic must publish its own key
(`StreamIdentityMissingElected`).

**Order is sourced, never invented.** The published set renders in the kind's
`records__<kind>` sidecar column order restricted to the published surfaces —
`record_id`, then `presentation_id`, then `record_index`, the contract's own
positions. A declaration's list order never reaches output; the list is a set.

**Values are the row's own cells, or its owner's translated key.** A kind stream's
published non-`record_id` surfaces are the event's own records row's identity cells
(`record_index`, `presentation_id`), joined to the fold row by `record_id` — or, for
a kind whose records table repeats a `record_id`, by `record_id` and copy rank — so
each copy of a duplicated record carries its own key, and a nulled key renders
`null`. A membership stream's owner surfaces translate the owner `record_id`
through the stream identity index (§ Message key). Neither is read from the fold's
after-image, and a reference's `ref_index__` column is never read. `record_id` is
the fold's own column verbatim and composes no relation.

**Every published surface runs the election's gates**, not only the elected one —
a published identity column cannot reach a row unexamined. This is a widening of
the gated surface set, not a new gate ([`key-election.md`](key-election.md)
§ Identity publication):

| Gate | Ranges over | On violation |
|---|---|---|
| `presentation_id` declared | The stream's kind (kind-shaped) or owner kind (membership-shaped), when `presentation_id` is published | `ElectionPresentationUndeclared`, naming the stream and the surface |
| Published-key uniqueness | The identity pre-pass, before the first event, per rendered (kind, surface): `rows = DISTINCT record_id = DISTINCT value`, value non-NULL | On an unmarked bundle `ElectedKeyDuplicate`, naming the kind and the surface; on a marked bundle one `elected-key-duplicate` notice and the stream proceeds |

Two consequences worth naming. Publishing `presentation_id` requires the registry
to declare the kind — the claim-consuming-path posture the election and
`declare_keys` share; the escape is not publishing it, one line. And
`record_index` is publishable on any kind. The uniqueness guard ranges over
surfaces a kind did not elect, so a violation on a published non-elected surface
names the **surface**, not the election.

**Identity surfaces are not properties.** One rule replaces what a payload
reclassification would need as a set of exceptions:

| Condition | Result |
|---|---|
| `record_id`, `record_index`, or `presentation_id` in a stream's `properties` | `StreamPropertyNotAddressable` — identity is projected through `identity`, not selected through `properties` |
| A membership stream's `fields` naming `presentation_id` | `MembershipFieldResolvable` — a membership stream's payload is element fields |
| `presentation_id` published on a kind that mints no surrogate | `StreamIdentityUnavailable` |

The rule claims the three bare names out of the payload namespace deliberately: a
producer payload property that shares one — the contract does not forbid a
property named `record_index`, so `prop__record_index` can exist — is
unaddressable on a stream, full stop. That is source's posture
(`SourceColumnNotAddressable`); on the wire an identity name must mean identity,
and a payload column borrowing one would be a join trap.

Because an identity surface never enters the property namespace, the remaining
author surfaces need no carve-out. None widens; each already resolves its keys
against the payload namespace:

| Surface | Why an identity surface stays outside |
|---|---|
| `properties` / `fields` slice-only refusal | Its keys resolve to `prop__<p>` / `elem__<f>` columns; identity columns carry no `temporal_class` (the contract omits it on all three), so the question is not askable of them — and, with identity out of the property namespace, is never asked |
| `only` / `ignore` change scope | Genesis-minted or creation-constant, never re-minted, never in `history` — not in any kind's audited set. Naming one is `StreamChangeScopeUnresolvable` |
| `where` predicates | Keyed on four base column forms of the subject kind (§ Row selection); an identity column is not one of them (`StreamWhereColumnUnresolved`) |
| `render` value elections | Keyed on the stream's declared `properties` / `fields`, and on `created_sim_time` when the stream names the creation instant; an identity surface fails as a non-member (`RenderKeyResolves`, not a type mismatch) |

A membership stream's after-image carries the published **owner** identity
surfaces (in the owner kind's sidecar column order, after the leading Debezium
`event` column where that format applies), then the row's `join_index`, then the
selected element fields.

### Output names and `rename`

Every after-image column resolves one **output key** per stream — the key it carries on
the wire. Payload keys are **bare**: the `prop__` / `elem__` / `member__` prefixes are
reader plumbing and do not reach the wire.

| Column | Default output key | `rename` entry |
|---|---|---|
| Kind-stream property `prop__<p>` | `<p>` | `<p>: <target>` → `<target>` |
| Kind-stream any-kind reference `prop__<p>` with its `ref_kind__<p>` | `<p>` / `<p>_kind`, adjacent, at `<p>`'s position | `<p>: <target>` → `<target>` / `<target>_kind`, renamed in place as a pair; or `<p>: {id: <i>, kind: <k>}` → `<i>` / `<k>` |
| Membership `join_index` (always published; not selectable through `fields`) | `join_index` | `join_index: <target>` → `<target>` (e.g. `join_index: queue_position`) — unless a selected element field is itself named `join_index`: that field takes the key, as every field does, and its default output key collides with the column's until the rename gives the field another name |
| Membership scalar element field `elem__<f>` | `<f>` | `<f>: <target>` → `<target>` |
| Membership reference field `member__<f>__kind` / `member__<f>__id` | `<f>_kind` / `<f>_id` — the event log's `changes` pair convention | `<f>: <target>` → `<target>_kind` / `<target>_id`, renamed in place as a pair; or `<f>: {id: <i>, kind: <k>}` → `<k>` / `<i>` |
| A published identity surface (§ Identity projection), the membership owner identity entries included | The surface's contract column name | `<surface>: <target>` → `<target>` — the surface's contract column name is a legal `rename` key exactly when the stream publishes it |
| The record's creation instant (§ The record's creation instant) | None: the `created_sim_time` field's value is its name | Not a `rename` key: the field already names it |
| Debezium membership `event` | `event`, fixed | Not addressable |

The grammar is source's `rename` grammar — keys are *source* identities, never
output keys — with source's identity-column handle: a state table renames its
identity column by the elected surface's contract column name, and a stream
renames a published surface the same way.

| Condition | Result |
|---|---|
| No `rename`, or no entry keyed on a published surface | Each published surface ships under its contract column name |
| `rename` key not in the stream's `properties` / `fields`, not a published surface's contract column name and (membership stream) not `join_index` | Refused (`StreamRenameUnresolvable`) — when the key is an *unpublished* surface name the message names the stream's published set; a plain property-name typo does not advertise identity surfaces |
| `rename: {<key>: {id: …, kind: …}}` where the key publishes one field, not a reference pair | Refused (`StreamRenameUnresolvable`) |
| Two output keys collide (two targets; a target against an unrenamed bare default; a renamed pair member against anything) | Refused — never a silent collision |
| An output key equals a reserved name on that stream — each published identity surface's **resolved** output key, or `event` on a membership stream | Refused (`StreamOutputNameCollision`). The reservation tracks what actually publishes, under its resolved name, so a rename moves the reservation with it. `event` is reserved on a membership stream under **both** formats: a config never knows its format, so one eager rule covers both (the topic-name-rule posture) |
| Rename present, after-image order | The single column-order producer's order — rename relabels, never reorders |
| `render:` map keys | Bare source identities — rename does not move election keys |

**Naming or dropping a reference's kind field.** A reference pair is an any-kind property
or a membership reference field. A string entry renames both halves by the pattern above; the
object form names each, and `kind: false` publishes the id alone:

| `rename` entry on a member field `subject` | Fields published |
|---|---|
| none | `subject_kind`, `subject_id` |
| `subject: holder` | `holder_kind`, `holder_id` |
| `subject: {id: patient_id, kind: patient_type}` | `patient_type`, `patient_id` |
| `subject: {id: patient_id, kind: false}` | `patient_id` |

Both parts of the object are required. The order of the pair does not change, nor how the id
renders: it goes through the kind its row names whether or not the kind is published.
`kind: false` is refused where the sidecar lets the reference name more than one kind
(`StreamKindFieldRequired`, naming them), because such an id cannot be joined without it.

```json
{"seq":1,"op":"join","ts":"2024-01-02T00:00:00+00:00","entity":"engine__queue","key":{"record_id":"q002"},"after":{"record_id":"q002","join_index":0,"subject_kind":"patient","subject_id":"p001","priority":"2"}}
```

and under the last row of the table, with the envelope's `entity` dropped as well
(§ Kind vocabulary):

```json
{"seq":1,"op":"join","ts":"2024-01-02T00:00:00+00:00","key":{"record_id":"q002"},"after":{"record_id":"q002","join_index":0,"patient_id":"p001","priority":"2"}}
```

(`priority` is a `VARCHAR` in that bundle, so it is a string.)

**An any-kind reference publishes as a pair.** The row-state-events fold carries an
any-kind reference as `prop__<p>` (the id, a tracked value's `<kind>:<id>` already
split) followed by `ref_kind__<p>` ([`derivations.md`](derivations.md) § The
row-state-events derivation). The naming authority gives the pair two output entries,
`<p>` and `<p>_kind` — the `commentable_id` / `commentable_type` idiom source's state
tables and streaming's own member pairs use — because without the kind a consumer
cannot join the id.

| Condition | Result |
|---|---|
| `properties` selects an any-kind `<p>` | The after-image carries `<p>` and then `<p>_kind`, adjacent, at `<p>`'s position in column order; the Debezium value schema lists both, the id under its wire type (§ Values on the wire) and the kind a string |
| The row names kind `K` | `<p>` is the id rendered in `K`'s elected surface — per-row translation, the rule membership member fields follow (§ Message key). Under the default `record_id` election it is the id verbatim |
| The id names no record of `K` on a corrupted emit | `<p>` renders the orphan key the corrupter recorded for it under `K`'s surface (`-1` for a dangle, the deleted record's old key for a delete); an id no corrupt run recorded renders the base `record_id` verbatim, the fixed-reference fallback (§ Message key) |
| `<p>` is `NULL` | Both entries are `null`; the contract's three columns are `NULL` together |
| `kind_labels` maps `K` | `<p>_kind` renders the label; a per-stream `kind_label` is envelope-only and does not reach it |
| `rename: {<p>: <r>}` | The pair becomes `<r>` and `<r>_kind`. A `rename` key `<p>_kind` names no property: `StreamRenameUnresolvable` |
| `rename: {<p>: {id: <i>, kind: <k>}}` | The pair becomes `<i>` and `<k>`; with `kind: false`, `<i>` alone |
| `<p>_kind` (or `<r>_kind`) equals another output key | `StreamOutputNameCollision` |
| `only` / `ignore` names `<p>` | Change scope over `<p>`; the kind column adds no event of its own |
| `<p>` is `slice_only` | `StreamPropertySliceOnly`; `init` omits the pair under one `slice-only-column-omitted` notice |
| A `d` event | `after: null`, as for every `d` |
| A seek `r` event | The same pair, from the state-at relation ([`stream-playback.md`](stream-playback.md) § Seek) |
| A closing `r` event | The same pair, from the row's records cells (§ Per-stream folds and after-images) |

Shaped playback's stream render names its payload keys through the same function, so
the pair reaches every rendered surface alike.

Two consequences follow from the reservation tracking what publishes.
`rename: {record_index: status}` on a stream that publishes `record_index` and
also selects a `status` property is a collision — the identity moved onto the
payload's name. And `rename: {status: record_index}` is legal on a stream that
does not publish `record_index`, and a collision on one that does: a contract
column name is free for payload use exactly when no identity surface claims it.

The **elected** surface's resolved key applies to **all four** of its sites at
once — the message key map entry, the after-image identity entry, the Debezium
key-only `d` before-image entry, and the Debezium value-schema field — one name,
four sites, one producer (`resolve_identity_output_key`), so key and payload can
never disagree. A published non-elected surface appears in the after-image and
the value schema only; it is never a message key. Membership streams resolve
owner identity keys by the same rule, reading the owner's election and the
stream's owner projection.

Output keys are produced by **one resolver per stream shape**
([`presentation.py`](../../src/fabulexa_forge/exporters/streaming/presentation.py)) — the
single-producer discipline extended from column order to column naming. The engine's
after-image assembly and the Debezium value-schema build read the same ordered
`OutputEntry` list — identity entries (a surface rendered through its election
relation, or `record_id` verbatim) and payload entries (a fold column read
verbatim), each with its resolved output key — so the declared schema and the
rendered rows cannot diverge under any rename. The format renderers are not
consumers: they write the assembled after-image verbatim. Each entry also carries its wire type (§ Values on the wire). The schema builder takes
an ordered list of (output key, Connect type) pairs and knows nothing of naming or of
declared types — its caller supplies the resolver's, after the leading membership `event`.

The resolver takes the stream's **gated identity projection** rather than a
pre-resolved key, because the published set is what decides which rename keys are
legal and which names are reserved. Naming applies where after-image maps are
assembled, never in SQL: the fold's own column names are the base-derived ones
throughout.

### The record's creation instant

A kind stream can carry when its record was created. The optional `created_sim_time` field takes
the author's name for the column; without it the stream publishes nothing for it, and its bytes are
those of a config that predates the field.

```yaml
- name: clinic.patient
  kind: patient
  created_sim_time: registered_at     # the output name
  properties: [status, name]
  render:
    created_sim_time: date            # optional; absent = timestamp
```

This is the column source's `state` table publishes as `created_at`
([`source.md`](source.md) § The `state` render), under the same base name, so source's
`rename: {created_sim_time: registered_at}` becomes the field's line. A sink that builds the table
from the after-images then has the column.

| Fact | Result |
|---|---|
| Value | The event's own records row's `created_sim_time`, rendered through the anchor and spelled as `ts` is, without the offset: `2026-01-05T08:00:00`. It is the instant source's column holds, which a CSV writes `2026-01-05 08:00:00` |
| `render.created_sim_time` | Source's bare rendering: `timestamp` (the default) or any other format of [`date-formats.md`](date-formats.md), a JSON integer under epoch time and the raw count. `rebase.grain` applies as it does to every rendered instant |
| Events | The same value in every event of the record that has an after-image: `c`, `u` and `r`, a seek's `r` and the closing `r` included. A `d` has none (`after: null`, and Debezium's `before` is the key alone), so it does not carry the column; a consumer has the value from the `c` or `r` |
| Under a `state` | The creation, not the entry: a record that comes back gets a second `c` whose `ts` is the return and whose creation instant has not moved |
| Position | After the identity entries, before the properties |
| Debezium value schema | An optional string field at that position |
| Event set, order, `seq`, `ts`, message key | Unchanged: it is payload |
| A repeated records row (a corrupted emit) | Each copy's events carry that copy's own cell |

| Condition | Result |
|---|---|
| No anchor resolves | Refused (`TemporalRenderRequiresAnchor`), unless `render` names the raw count `nanoseconds_from_start`: raw nanoseconds under a name like `registered_at` would read as a wrong value |
| The name equals another output key | Refused (`StreamOutputNameCollision`) |
| The field is set and `properties` names a property called `created_sim_time`, or `rename` has that key | Refused at load. Without the field, such a property is an ordinary one |
| A bare rendering on any other `render` key | Refused at load; a property that holds an instant takes `{instant: <rendering>}` |
| A typed form on `render.created_sim_time` while the field is set | Refused at load |
| The field on a membership stream | Refused at load: its events are an interval's `join` and `leave`, and each one's instant is its `ts` |

### Kind vocabulary

Two declarations govern what a kind name looks like where it renders **as a value**:
the config-level `kind_labels` map and a per-stream `kind_label`. Both default to the
engine's verbatim kind name — the package invents no vocabulary.

The JSONL envelope carries the stream's kind name in the field `entity`. Its value resolves
per stream, first match wins:

| Condition | Value of `entity` |
|---|---|
| `kind_label` declared on the stream | The declared string, verbatim |
| The stream's kind (owner kind, membership-shaped) is in `kind_labels` | That kind's label |
| Neither | The kind name, verbatim |

The value is per-stream constant — a stream feeds from one kind.

**The field itself is named once per run**, by the optional top-level `envelope` block. One
name covers every stream, because on stdout the lines of all topics interleave and must share
one shape:

| `envelope` | The JSONL line |
|---|---|
| absent | `{seq, op, ts, entity, key, after}` |
| `{entity: object_type}` | `{seq, op, ts, object_type, key, after}` |
| `{entity: false}` | `{seq, op, ts, key, after}`, for a consumer that reads one topic at a time, where the value never changes |

A name that is empty, or that the envelope already has (`seq`, `op`, `ts`, `key`, `after`), is
refused at load. Debezium's envelope has no such field, so the block changes nothing there.

`kind_labels` additionally applies per value to membership member-kind payload entries
(`<f>_kind` under the bare-name default) and to an any-kind reference's `<p>_kind` entry,
with **identity fall-through**: a value matching
no declared pair renders verbatim and `NULL` stays `NULL`. The mapping is total, so a
corrupted emit's mutated kind cell surfaces unchanged — never masked, never a render
error. With no labels declared the passthrough is byte-identical.

**Vocabulary integrity splits by the claim each surface makes.** `kind_labels` is a
*value mapping* — member-kind values render through it — so it stays injective over the
emit's whole kind universe: every key names a sidecar kind, two kinds cannot share a
label, and a label cannot equal a *different* kind's rendered name (its label, or its
verbatim name when unlabeled). Member-kind values are not bounded by the declaration
list, which is why the range is the whole universe rather than the declared streams.
Within the value mapping, one rendered kind name therefore identifies at most one kind.

A per-stream `kind_label` is *feed presentation*, not a kind claim: it names the domain
concept the stream represents, which need not be the kind's own name. It carries one
constraint, the masquerade refusal: it cannot equal a
*different* kind's rendered name, because that string does identify a kind wherever
member-kind values render. Within that bound, sharing is legal declared intent — two
streams, of one kind or of different kinds, may declare the same `kind_label`.

**Reach.** JSONL carries `entity` at the top level; the Debezium envelope has no kind
field, so a per-stream label does not reach Debezium at all, and `kind_labels` reaches it
only through member-kind and `<p>_kind` **values** in the after-image. Labeling is applied where the
engine assembles each event — `StreamEvent.kind` carries the stream's resolved envelope
value, and member-kind and `<p>_kind` entries carry mapped values — at the same assembly site `rename`
applies. The format renderers are byte-transparent to it, which is what makes the
element-field format-parity invariant hold by construction. Event membership, ordering,
`seq`, and topic assignment never read the vocabulary, and the Debezium masquerade is
schema identity rather than a payload value: `kind_labels` does not reach `route_table`,
`source.table`, or the value-schema names.

### Row selection

A stream selects records by column value (`where`) and, on a kind stream, by the state a
record holds in a lifecycle (`state`); the two AND-join. The value grammar, NULL and
`{not_in: …}` included, is the one every mode takes
([`row-predicates.md`](row-predicates.md)).

`where` keys are **base column names** — of the declared kind on a `KindStream`, and on a
`MembershipStream` of the **owner** kind or of the membership row itself — the spelling
source and dimensional use, so one predicate carries from one mode's config to another's.

| Key | Accepted when |
|---|---|
| `prop__<p>` | `<p>`'s class is `constant` |
| `origin`, `origin_number` | always — set at creation |
| `ref_kind__<p>` | the any-kind `<p>`'s class is `constant` |
| `elem__<f>`, `member__<f>__kind`, `member__<f>__id` | on a membership stream, always: the key reads the membership row, whose element and member values are fixed for its life |

The **constant-column gate** on records columns applies as it does in source, and its
purpose is sharper here than anywhere: a stream replays every instant of the tape, so only
a column whose value is identical at every horizon can select rows without making the event
set time-dependent. The gate makes the as-of-which-instant question unposable.

| `where` key | Result |
|---|---|
| `prop__state__<L>` of a lifecycle the subject kind runs | Refused (`StateColumnAsWhereKey`), naming the `state: {L: …}` to write |
| `prop__<p>` of class `tracked` | Refused (`StreamWhereNotConstant`) — its value at event time and its current value select different rows |
| `prop__<p>` of class `slice_only` | Refused (`StreamWhereNotConstant`) — its past is unknowable ([`slice-only.md`](slice-only.md)) |
| `ref_kind__<p>` beside a non-`constant` `<p>` | Refused (`StreamWhereNotConstant`) |
| A bare property name, `<p>_kind`, any other structural column (an identity column, a membership row's `join_index` or interval bound), an element or member key on a kind stream or absent from the membership table, an unknown name | Refused (`StreamWhereColumnUnresolved`) |

**Values are checked at open.** Every element of a `where` or `state` value is cast to its
column's declared type and checked against its declared domain by the check every mode
shares ([`selection-spine.md`](selection-spine.md) § The value check), before any query
runs: `PredicateValueUncastable`, `PredicateValueOutsideDomain`,
`PredicateSelectsNothing`. A declared value no row holds is legal: one config serves a
family of emits.

**A `state` stream shows records arriving and leaving.** `state: {<lifecycle>: <states>}`
carries a record's events while its state is admitted: a `c` with the full after-image
when it enters, a `d` when it leaves or is deactivated while in, its `u`s between, and
nothing while it is outside. Enter and exit fire under every `only` / `ignore` and every
`properties`. A record that comes back gets a new `c`. Two streams split by disjoint
states show a move as a `d` on one topic and a `c` on the other, the shape a change feed
has when an application moves a row between tables, and a stream materialized up to T
holds the live rows of the same split's source table at T. The event table, the order
within one instant and that equality are [`state-selection.md`](state-selection.md)'s.

**A `where` is a semi-join.** The eager pass resolves each stream's `where` to the
selection-spine relation's SQL ([`selection-spine.md`](selection-spine.md)) — the
satisfying record ids, or for a membership stream the satisfying owner ids through the
shared parent lookup, and the row keys its element and member entries keep — and reads no
row doing so. The engine composes it into the
stream's query as `record_id IN (<spine>)` (and the row key beside it). A `state` is not a
semi-join: the fold itself classifies each event against it. Dropped rows consume no `seq`, and the
stream's own `ORDER BY` sees only survivors.

| Condition | Result |
|---|---|
| A stream declares neither `where` nor `state` | No semi-join is composed and the fold is unclassified: the query is the fold, its render elections and its order |
| Kind stream with `where` | Every event of a non-satisfying record is excluded — `c`, `u` and `d` |
| Membership stream with `where` | Every `join` / `leave` of a non-satisfying owner's collection, and of a membership row its element and member entries leave out, is excluded; a join and its leave go together, so streams split by role are disjoint |
| A corrupted emit repeats a spine `record_id` | The semi-join removes rows and never multiplies them: each surviving event appears once per fold row, not once per spine row |
| Selection matches zero rows | The declared-but-empty topic: the topic exists (empty file, pre-created Kafka topic, `events_per_topic == 0`), exit 0 — declared intent drives existence |
| A row whose predicated column is NULL | Selected by a value that lists `null` and by a `not_in` that does not |
| Predicated property absent from `properties` | Legal — selection and projection are orthogonal; the predicate reads the subject relation, not the payload |
| Predicate on a reference-valued constant property | Legal — compared over base-layer values (record ids), whatever surface the column renders |
| Overlapping streams with different `where` | Legal — each stream's selection scopes its own feed independently |
| Election gates under `where` | Unaffected — `where` is value-level, so the election and identity gates see the stream's whole kind (owner kind, membership-shaped) whatever rows the predicate selects |
| A database error reading the spine | Raised at the first pull of the stream's answer, not at open — the eager pass reads no row |

Predicates evaluate over source (base-layer) values — before rename, before elected-surface
rendering, before labels.

### Change scope

`only` and `ignore` (mutually exclusive, bare names) narrow the change scope the engine
passes to the row-state-events fold. The **audited scope** is the kind's temporally honest
property set — every `tracked`- and `constant`-class property; `only` narrows to its
entries, `ignore` subtracts its entries. The projection (`properties`) is untouched: the
two scopes are independent, as the fold's contract provides.

| Condition | Result |
|---|---|
| Both fields absent | Change scope is the full audited set |
| A scoped tracked property changes | A `u` fires at that change point |
| Only out-of-scope properties change at an instant | No `u` exists for that instant — the event is never produced and consumes no `seq` |
| In-scope and out-of-scope changes coincide at one instant | One `u` — the fold's per-`(record, sim_time)` grain |
| A property projected but not in change scope | Its changes fire no `u`, but its as-of value still rides every after-image the surviving events carry |
| A property in change scope but not projected | Its change fires a `u` whose after-image does not show it — a notification-shaped feed for that property |
| A `constant`-class (or untracked) name in change scope | Legal and inert for `u` membership — no history rows, no change points (the fold's rule) |
| `ignore` covering every tracked property | A lifecycle-only feed — `c` / `d` only; legal, the no-tracked-property population shape |
| `c` / `d` events | Never affected — lifecycle always fires |
| Membership streams | No change-scope fields — `join` / `leave` are the facts and `fields` is already pure projection; the fields do not exist on the model |

A `slice_only` property is history-untracked and contributes no change points, so its
absence from the audited default costs no event. The change scope is compared over
unrendered base values: renames, labels, and how a value is shown play no part in event
membership, as in the source log's diff. A projected property under `json_keys.keep`
compares its kept keys. One in the change scope but not projected has no `render` entry, so
it compares raw, and a write to a key another stream hides still fires a `u`; `ignore`
silences it.

### Cross-stream merge and global `seq`

There is one **canonical total order** over all events of all declared streams, where
the *source identity* is the per-stream constant that makes the inter-stream tiebreak
deterministic — the **declared stream name**, unique by the name-collision rule:

> `(event_sim_time ASC, event_class ASC, stream_name ASC, record_id ASC[, field-value tail])`

Each stream's query delivers its rows sorted by its order key — the canonical order
with the stream name held constant (§ Bounded reading). The engine realizes the global
order by a **k-way merge** of the pre-sorted per-stream readers (Python's stable
`heapq.merge` under the canonical key); it does not concatenate-and-re-sort. The merge
key is `(event_sim_time, event_class, stream_name, record_id)`, read from each stream's
current batch. The stream-name component is load-bearing twice over: `heapq.merge` breaks
*inter-stream* ties by stream-argument order, not by the key, unless the identity is in
the key — so the engine injects it per-stream (it is constant within each stream and is
not a fold column) — and, because two streams may cover one kind, `record_id`
alone cannot break an inter-stream tie. For membership-events the merge key
deliberately stops *before* `join_index` and the selected-field tail — the values that
realize the rest of the canonical order. It can, because the stream name is unique per
fold: two rows with an equal merge key always come from the same fold, where the stream's
`ORDER BY` has already sorted them by `join_index` and the field tail and `heapq.merge` (being stable)
preserves that order; rows from different folds never tie on the merge key. So field
values — including a SQL `NULL` or a reference `(kind, id)` pair, neither safely
comparable in Python — are never compared across folds.

`seq` is the 1-based position of an event in that order — a monotonic integer spanning
the whole stream, not reset per stream — stamped once as the engine merges. For
`state-changes` on a conformant emit the key is a **total** order with no ties: within a
stream a record has at most one `c` (at its `created_sim_time`), one `d` (at its
`deactivated_at`), and one `u` per distinct history `sim_time`, so no two events share
all four components and `seq` resolves nothing the key left ambiguous. On a corrupted
emit the stream's order key carries a tail (§ Bounded reading): a same-instant tie's
sub-events follow the tie ordinal, a closing `r` (class 3) follows every `d` at
`slice_at`, and a repeated records row leaves ties only between identical rows, so the
bytes never depend on which repeat DuckDB sorted first. For `membership-events` on a conformant emit the key is
total before the field tail: `(record_id, join_index)` is the membership row's key, so
two joins of one owner at one instant come in the engine's join order, whatever their
element values. On a corrupted emit that repeats a `join_index` the order is total
**up to byte-identical events**: repeated intervals produce byte-identical events (same
time, class, owner, `join_index`, fields, op, payload) and so tie the canonical key — but whichever the merge
places first takes the lower `seq`, and because the two differ only in `seq` the
emitted byte stream is identical regardless of which physical row sorted first. The
merge reads its sort key — including `event_class` — from the fold rows; the
`StreamEvent` is constructed only after the merge and carries `seq` and `op`, not
`event_class` (once `seq` is stamped the order lives in `seq`).

**Overlapping streams.** Under overlapping streams the same base change yields one
event per covering stream — distinct `seq`, distinct topic, identical key, identical
event set, after-image content differing only by each stream's projection. Faithful
reshaping holds: every event still traces to base values; duplication across declared
feeds is declared intent, the streaming analog of two source tables rendering one
kind.

**Coincident change-and-deactivation.** When a record's final history change lands
exactly at its `deactivated_at = D`, the `u` (its event time is the history `sim_time`)
and the `d` (its event time is `deactivated_at`) carry the same `event_sim_time = D`.
They tie on `sim_time`, and the `event_class` tiebreak — `u` is `1`, `d` is `2` —
orders the `u` strictly before the `d`. No final change is lost, and the `d` still
terminates the record.

**The canonical order and `seq` are seam-owned guarantees.** The canonical total order
and the global-`seq` definition are owned by the playback seam
([`playback.md`](playback.md) § Canonical total order and entry-point-invariant `seq`);
a streaming stream's per-content output conforms to them by construction, with four
scoped divergences, each following from declaration:

- **Interleave:** where the seam's canonical order tiebreaks on the record `kind` /
  `(owner_kind, property)` identity, a declared-stream run tiebreaks on the author's
  stream names — the interleave of same-instant, same-class events across streams
  follows declaration naming, not bundle identity. Per-topic sequences are unaffected
  (a topic is one stream); only the cross-topic interleave (stdout order, global `seq`
  assignment) is declaration-relative.
- **Multiplicity:** the seam plays each in-scope base event once; overlapping declared
  streams emit one event per covering stream.
- **Membership field-subset tail:** a field-subset declaration's intra-instant
  membership ordering tail spans the subset, so order agreement holds up to
  intra-instant same-class same-owner ties.
- **Row and change scope:** a scoped stream plays the subset of the seam's row set its
  declaration selects (§ Row selection, § Change scope). Within the surviving events the
  canonical order holds — scope removes events, it never reorders them.

The `u` event set is invariant to *projection*, matching the seam's column-selection-invariant
row set by design (§ Events are the facts). A declared stream is single-content and never merges
the two event families, so its per-content order is the canonical order with `family`
held constant; the cross-family interleave lives only at the seam.

### Bounded reading

The engine never holds a stream's whole event set. Each declared stream is one
statement, read from its own cursor in fixed-size batches through the reader's batched
surface (`Emit.query_batches`, [`reader.md`](reader.md) § Three read surfaces), and the
streams merge lazily as the caller pulls. An answer computes nothing until its first
pull; from then on it holds one cursor per stream until it is exhausted or closed.

**The per-stream query** is built in this order:

1. the stream's fold, built with `ordered=False` ([`derivations.md`](derivations.md)
   § The layer contract), so the stream is sorted once;
2. its render elections, applied at the render seam (§ Per-stream folds and
   after-images);
3. its `where` selection as semi-joins (§ Row selection; its `state` is already the
   fold's);
4. an `ORDER BY` of the stream's order key at the outermost `SELECT`, evaluated over the
   fold's values before rendering.

| Stream shape | Order key |
|---|---|
| kind (`state-changes`) | `event_sim_time`, `event_class`, `record_id`; then, only for a kind whose records table repeats a `record_id`, the fold row's `copy_rank` — the order of its after-image columns in fold column order, compared as `VARCHAR`, `NULLS FIRST`, computed once per records row — and its records row ordinal; then the fold's tie ordinal, so a same-instant tie's sub-events stream in tie order and each copy's sub-events are contiguous ([`derivations.md`](derivations.md) § The row-state-events derivation) |
| membership (`membership-events`) | `event_sim_time`, `event_class`, `record_id`, `join_index` (as `BIGINT` — the engine's join order), then each selected field column in element-schema order, compared as `VARCHAR`, `NULLS FIRST` (a reference field by its kind, then its id), which orders only a corrupted emit's repeated `join_index` — the membership fold's own key |

**The repeat tail is conditional.** At a kind stream's first pull the engine reads one
row, `count(*) - count(DISTINCT record_id)` over the kind's records on the branch (about
20 ms over security-logs' 438,499 decisions). A tie on `(event_sim_time, event_class,
record_id)` needs a repeated `record_id` or a same-instant tie — `u` events are
otherwise distinct per `(record_id, sim_time)` — so when the count is 0, the stream
sorts on the three columns and the tie ordinal, which is 1 on every row of a
conformant emit. When it is positive the stream reads the copy-ranked fold
(`build_copy_ranked_row_state_events_sql`, over the stream's projected properties,
carrying `record_index` when the stream publishes it) and sorts on `copy_rank`, the
records row ordinal and the tie ordinal after the three columns. The row ordinal
numbers a repeated record's rows over their full content, tracked cells included,
so copies that tie on `copy_rank` still come in one order: their `c`/`u`/`d` events
are byte-identical unless the stream publishes a creation instant they differ in, and
those events, like their closing `r` events, which carry each copy's own
tracked cells, keep one order across runs and physical row orders. A conflicting
copy's events sort by their after-image values. The rank is that order computed once per
records row rather than as after-image sort keys on every event: at full projection on
security-logs with 19 duplicated hosts the after-image tail peaked at 4.30 GiB, the
rank at 2.92 GiB, output byte-identical. The seek snapshot orders its one row per live
record by the creation instant when the stream names it, then by the after-image columns themselves ([`stream-playback.md`](stream-playback.md)
§ Seek). How many events a repeated records row yields is the
fold's, and does not depend on the projection (§ Per-stream folds and after-images). The
check runs at the first pull, not at open, so opening a stream head reads no row.

**Bounded asks stop at `end`.** Events arrive in non-decreasing `event_sim_time`, so a
bounded answer stops at its first event with `event_sim_time >= end` and releases every
cursor it opened. Bounding is pure row selection: an ask with a `start` still counts
every in-scope event before `start` to stamp its first `seq`, and every surviving event
is byte-identical to its whole-tape self.

| Holder | Size |
|---|---|
| Python, per live stream | one batch of fold rows and one merge-heap entry. The batch size is an engine constant (8,192 rows), not a config knob; output does not depend on it |
| Python, per (kind, surface) a stream renders other than `record_id` | one identity index, built whole by the identity pre-pass before the first event (§ Message key) — one entry per record and per recorded orphan, not per event |
| DuckDB, per live stream query | its sort state, columnar, under DuckDB's buffer manager, spilled past the reader's memory limit ([`reader.md`](reader.md) § DuckDB resources) |
| The mixer | the events between each topic's release edge and the frontier ([`streaming-mixer.md`](streaming-mixer.md) § Seeding and filling) |
| Stream playback, the driver, the pacer, the sinks | one event at a time; the Kafka producer's own queue; each file topic's open handle and its write buffer |

Every live stream's sort is resident at once: the merge's first pull executes every
stream's cursor. DuckDB holds the same sorted data that per-stream sorts run one after
another would, but together, and the reader's memory limit with spill is what bounds it.
Two outstanding answers each hold their own cursors, so their memory adds up only while
both are live.

**Measured on real emits.** On composite `5f64ab82`'s emits, at the default thread cap
under the default 3 GiB DuckDB limit (THP `madvise`): security-logs' unedited `init`
proposal (1,195,644 events) streams to files at 2.63 GiB peak in JSONL and 2.51 GiB in
Debezium, its 36-column `host` stream alone at 2.47 GiB, a mid-tape seek at 2.79 GiB and
a headless mixer drain at 2.72 GiB; nhs's proposal streams at 1.15 GiB. Batching costs
nothing in output: on stdout the security-logs proposal's JSONL streams at 2.845 GiB,
byte-identical (sha256) to a whole-result read of the same streams, which peaks at
3.545 GiB with no limit.

### Message key

`StreamConfig` carries the cross-mode `keys` block — the election grammar, surfaces,
and defaults of [`key-election.md`](key-election.md): per kind, elect `record_id`
(the default), `record_index`, or `presentation_id`. Streaming reuses that
machinery wholesale — the resolution gates, the identity join relations, and the
render-time uniqueness guard — and adds the identity projection that widens the
gated surface set to every published surface (§ Identity projection), and its
render sites
([`key-election.md`](key-election.md) § Rendering: streaming):

| Render site | Rendering |
|---|---|
| Message key (every op, including the `d` tombstone) | The record's elected surface: the Kafka key and the `key: {…}` map (one entry, keyed by the elected surface's **resolved output key** — its contract column name, or its `rename` target — § Output names and `rename`), never schema-wrapped (the value-only stream emits no key message). The Debezium `d` key-only before-image carries the same one entry under the same key. On a kind stream the value is the event's own records row's cell — each copy of a duplicated record its own, `null` for a nulled key (a NULL key is legal on every sink). For `membership-events`, the **owner's** elected surface, through the identity index. The key stays single: publishing several identity surfaces widens the after-image, never the key |
| After-image identity (`c`/`u`/`r` rows; the membership `after`'s owner entries) | One entry per published surface (§ Identity projection) — on a kind stream the event's own records row's cell, on a membership stream the owner's key through the identity index (`record_id` itself verbatim) — each under its resolved output key, in sidecar column order ahead of the payload entries. A state-changes `d` keeps `after: null` — its identity lives in the message key and the Debezium key-only before-image, both elected-surface-rendered. Under a `presentation_id` election the surface publishes once, as identity; under any other election `presentation_id` ships only when the stream's `identity` declares it |
| Fixed-reference `prop__<p>` entries in the after-image (the column's sidecar `references` names a kind in the emit) | The **target's** elected surface, translated through the target's identity index — referential integrity is non-negotiable: a consumer must be able to join any stream against any other elected output on equal values |
| Any-kind reference `<p>` entries | Per row, the elected surface of the kind its `ref_kind__<p>` cell names (§ Output names and `rename`), through that kind's identity index |
| Membership `member__<f>` reference fields | The member row's kind's elected surface (the `__kind` component remains the disambiguator, and its *value* renders through the kind vocabulary — § Kind vocabulary), the junction-member analog. The pair ships under its resolved output keys, `<f>_kind` / `<f>_id` by default |

Two render facts span the table. **One type per surface:** a surface has one wire type at every site — the key map, the
after-image identity entry, reference `prop__` entries, membership `member__<f>` fields
(§ Values on the wire). `record_index` is a number, `record_id` a string, `presentation_id`
what its kind declares, so a key and a reference to it are equal JSON values. Under
`keys: {engine__queue: record_index, patient: record_index}` the queue's key and its member's
id are both numbers:

```json
{"seq":1,"op":"join","ts":"2024-01-02T00:00:00+00:00","entity":"engine__queue","key":{"record_index":1},"after":{"record_index":1,"join_index":0,"subject_kind":"patient","subject_id":0,"priority":"2"}}
```

**The membership owner entries key by election:** in both formats' membership `after`
(JSONL, and Debezium's `{event, …}` payload) the owner-identity entries are the
published owner surfaces under their resolved output keys; the element-field
format-parity invariant is unaffected.

Contract consequences, all inherited from the cross-mode election surface:

- **One stream, one key surface.** A stream is a topic, and a topic's key is one
  identity space. A stream's keys draw from one kind — the declared kind, or the owner
  kind of a membership stream — and the election carries one surface per kind, so a
  topic carries one key space by construction.
- **Edges render per target kind.** Each after-image fixed-reference column renders its
  target kind's elected surface; each membership member field renders, per row, the
  elected surface of the kind its `member__<f>__kind` cell names.
- **Compaction stays coherent.** Every electable surface is creation-constant
  (`record_index` by construction; `presentation_id` genesis-minted, never re-minted),
  so a record's `c`/`u`/`d` events keep one key for its whole life and the `d` keys the
  tombstone — guaranteed by the election gates.
- **The uniqueness guard runs — over every published surface.** Every composed
  identity relation, elected or published through `identity`, asserts
  `rows = DISTINCT record_id = DISTINCT value`, value non-NULL, over the kind
  drawn through it, in the identity pre-pass below. Streaming composes every
  relation at the end-of-tape entry point: a record's creation precedes its every
  event, the same argument that fixes the source event log's horizon.
- **Ordering is untouched.** The canonical order and merge key read the fold's
  `record_id`; the election renders identity, it does not re-sort.

**The identity pre-pass.** Before the first event — right after the eager pass
(`resolve_streams`) — `build_stream_identity` collects, statically from the
resolution, every (kind, surface) other than `record_id` that any stream renders:
a kind stream's elected and published surfaces, each reference's target kinds'
surfaces, each membership stream's owner and member-field kinds' surfaces. For each,
in sorted order, it runs the elected-key uniqueness guard over the kind's
end-of-tape relation, then builds the kind's `record_id` → key index, each key in its
surface's wire type, in the
translated order ([`key-election.md`](key-election.md)): the record's least key at
the tape's end; else, for an id that names no record, the orphan key a corrupt run
recorded for it (`-1` for a dangle under `record_index`, the deleted record's old
key for a delete); else the raw id. A JSON field holds a string whatever its type is, so the
raw id goes out even where the field is a number, counted by the
`stream-value-sent-as-text` notice, and streaming draws no `reference-unrenderable`. A record
whose every key is NULL maps to `null`, so a reference to it streams `null`, as the
table modes render it; the raw id would leak `record_id` under a `presentation_id`
election and hide the nulled key.

| Bundle | A composed relation not one-to-one with `record_id` |
|---|---|
| unmarked | `ElectedKeyDuplicate`, naming the kind and the surface, before any event is produced — the mixer releases nothing (`seed_mixer_run` raises) |
| marked (`forge_corruption` present) | one `elected-key-duplicate` notice per guarded (kind, surface), labelled `kind '<kind>'`, and the stream proceeds: each kind-stream row's message key and identity entries are its own cells, every translated reference the record's least key |

After the guard and the indexes the pre-pass checks each key a stream's `json_keys` election
names, and delivers one `json-key-unseen` notice per (stream, property, key) that no value
in the emit has ([`json-keys.md`](json-keys.md) § A named key no value has). It then
refuses an unmarked bundle that holds a value a `duration` or `bool_parse` election cannot
publish and the stream may show (`DurationNotWhole`, `BoolTextUnmatched`), and delivers the
`stream-value-sent-as-text` notices (§ Values on the wire). All of it is here
and not in the eager pass because it reads rows; none of it lets an event out first, so a
refused stream leaves no partial output. The notice's count runs only for a stream and field
that hold such a value: one scan of `history`, and one statement over the ids and elected
values, decide that, so a conformant emit counts nothing.

The stream head runs the pre-pass once, at the first pull of any ask, and memoizes it,
so a seek's two phases and later asks deliver its notices once
([`stream-playback.md`](stream-playback.md) § Seek).

No `keys` block → `record_id` throughout: every identity render site — the key map,
the after-image identity entry, reference `prop__` entries, membership `member__<f>`
fields — renders the natural `record_id` verbatim, and no identity join is composed.
Keying on a creation-constant identity is what lets a record's `c`/`u`/`d` events share
one key, so a downstream log-compacted topic collapses them and the `d` keys the
tombstone. For `membership-events` the key is the **owner's** — the aggregate root of
the collection — so all of one collection's `join`/`leave` events share a key and stay
ordered together on one partition (a queue's arrival/departure order survives).
Membership-events are **not** log-compaction-coherent on this key: one owner holds many
concurrent members, so the key does not identify a single upserted row. That is the
append-only-log consequence of the owner key (an invariant below), not a defect —
`membership-events` is a fact log, not an upsert stream.

### Timestamp rendering

Each event's `ts` is the rebased wallclock instant of its `sim_time`, rendered in
Python directly from the resolved `EffectiveAnchor`:

> `instant = start_instant.astimezone(UTC) + event_sim_time ns`
>
> `ts = instant.astimezone(anchor.timezone).isoformat()`

The elapsed `sim_time` is added in the **absolute (UTC) frame**, not by wall-clock
arithmetic on the zone-aware `start_instant` (which is what Python's `+` on a
`ZoneInfo` datetime does and would mis-add an hour across a DST boundary). This is the
same absolute-instant computation `render_anchor_timestamp_expr` performs in SQL,
minus its final lossy `timezone()` strip — so streaming keeps the true offset:

| Anchor | `ts` on the event |
|---|---|
| resolves | the absolute instant projected into `anchor.timezone`, rendered ISO-8601 **with offset** (e.g. `2026-01-01T08:00:00+00:00`) — a `str` |
| `None` (no `rebase`, no sidecar runtime) | the raw `event_sim_time` nanoseconds — an `int` |

Streaming does **not** route `ts` through the anchor's SQL `TIMESTAMP` projection
(`render_anchor_timestamp_expr`): that projection yields a *naive* local-wallclock
`TIMESTAMP` whose UTC offset is discarded, and a naive timestamp that lands in a DST
fall-back fold cannot be re-localized to its true offset — re-attaching a zone
would misrepresent the absolute instant for fold-region events, a Faithful-reshaping
violation (see [`anchor.md`](anchor.md) § Anchored-timestamp rendering and § Ambiguous
/ nonexistent origin). Because the instant is projected *from* the absolute frame, the
offset is always the true offset for that instant: a fall-back-fold event renders
`…+00:00` vs `…+01:00` unambiguously, never a guessed fold. `ts` is never `now()` — it
is a pure function of `event_sim_time` and the resolved anchor. Anchored `ts` is
microsecond resolution (Python `datetime`), or whole seconds / minutes under the
anchor's grain election ([`temporal-elections.md`](temporal-elections.md) § The
grain election) — the temporal election that reaches `ts`, because the
rendering clock carries it rather than any column (a *payload* sim-instant
renders through its own per-stream `instant` election — § Value elections on
after-images). Merge order and `seq` never
read `ts`, so coarsening manufactures display ties only; the full-ns event-time
key always remains on `event_sim_time` for any consumer needing nanosecond
precision.

### Topics, empty streams, and `route_table`

| Condition | Result |
|---|---|
| Run's topic set | The declared stream names, in declaration order (`build_topic_set`) |
| A declared stream yields zero events | Its topic still exists: empty `<name>.jsonl`, pre-created empty Kafka topic, `events_per_topic[name] == 0` — declared intent, not observed rows, drives topic existence |
| Event's `topic` | The declaring stream's `name` |
| Event's `route_table` | The per-event leaf logical table: the kind for a kind stream, `<owner_kind>__<property>` for a membership stream |

`route_table` is the *logical source table* an event's record belongs to — the table a
real CDC stream would carry it on. A membership stream's leaf `<owner_kind>__<property>`
is a presentation value built from the located table entry's owner and property — equal
to the table name without its category prefix under the contract's naming rule — not a
lookup: nothing reads an owner or a property out of it. It is derived per event by the Layer-A functions in
[`routing.py`](../../src/fabulexa_forge/exporters/streaming/routing.py)
(`route_attributes` / `membership_route_attributes`), a pure function of the stream's
kind (or owner kind and property) that reads no row and no warehouse role, so every
event of a stream carries the same `route_table`. Its sole consumer is the Debezium `source_table`
masquerade (§ The Debezium format); topic assignment is the declared stream name and
never derives from `route_table`.

| Sink | Layout |
|---|---|
| `stdout` | all topics interleaved, one JSON object per line, global `seq` order |
| `file` | one `<topic>.jsonl` per topic under the output directory, each in `seq` order |
| `kafka` | one topic per declared stream, each pre-created with a single partition; one message per event, per-partition order == `seq` order (see § The Kafka sink) |

The `file` sink writes each line to its topic's file as its event arrives: a topic's
handle opens on its first event, stays open, and closes in a `finally`; a paced run adds
a per-line flush and nothing else ([`streaming-pacing.md`](streaming-pacing.md)). The
sink holds no tape, so its cost does not grow with the stream (a Debezium stream of the
security-logs proposal is 6.2 GB of output).

**The file sink's target.** The output directory is created when missing, parents
included, once the head is open and the render resolved, so a refused stream creates
nothing. A run never writes over an earlier one: when a `<topic>.jsonl` of the run's
topic set is already there, an empty one included, or the output path is not a
directory, the stream is refused before the head opens. The rule is per topic file, so
two stream configs with different topics share a directory. A stream that fails or is
interrupted keeps the events it delivered; delete its topic files to run it again.

The `file` sink emits one `<topic>.jsonl` for every topic in the run's topic set even
when that topic yields zero events — an empty file, mirroring the generic writers'
zero-row-still-emits rule so the file set is exactly the declared topic set regardless
of data. The `stdout` sink writes no bytes for a fully empty stream.
`StreamOutcome.events_per_topic` is keyed by the run's topic set, not by what emitted:
it carries one entry per topic — value `0` for a topic that produced nothing — across
**all three** sinks alike. The `kafka` sink's form of the guarantee is a pre-created
empty topic (see § The Kafka sink). This declared-but-empty-topic guarantee (the empty
files, the pre-created empty topics, and the zero counts) is performed by
`stream_export` (the driver), layered over the writers' seen-only counts, so the CLI
summary (one count per topic) always lists every declared topic. The summary goes to
stdout under the `file` and `kafka` sinks and to stderr under `stdout`, where stdout
carries events and nothing else: every line of it parses as JSON. Either case is a
successful run (exit 0).

### Membership-events content

`content: membership-events` streams `join`/`leave` events from the membership tables the
membership-shaped streams declare — one membership-events fold per declared stream, merged
into the one `seq`-ordered stream exactly as kind-shaped folds merge for `state-changes`.
The fold's unpivot, payload, and ordering contract are owned by
[`derivations.md`](derivations.md) § The membership-events derivation; this section is the
content-level reading the engine and formats give a membership `StreamEvent`.

`StreamEvent.op` admits `join` / `leave` alongside `c` / `u` / `d` — the only structural
difference; every other field carries its usual meaning. Per membership event:

- `op` is `join` or `leave`; both carry a full `after` payload (the membership-events log is
  append-only, so a `leave` is not a key-only tombstone — it carries what left).
- The envelope's `entity` carries the stream's resolved value for the **owner kind** (the record
  kind whose collection changed) — the owner kind's name verbatim absent a declared
  vocabulary (§ Kind vocabulary); the relation's `property` and the member identity live
  in the payload and the topic, not in `entity`.
- `record_id` is the **owner `record_id`**; the message key is the owner's elected
  surface (§ Message key), which equals `record_id` under the default.
- `route_table` is `<owner_kind>__<property>` (§ Topics, empty streams, and `route_table`).
- `after` is the published owner identity entries (§ Identity projection — the
  owner's elected surface alone absent an `identity` declaration, each under its
  resolved output key), then `join_index` — the membership row's key with its owner,
  a number, never null — then one entry per selected element-schema field
  under its resolved output key (§ Output names and `rename`), each value in its
  wire type (§ Values on the wire) or `null` — non-null on both `join` and `leave`. A `leave`
  carries the `join_index` of the row it closes, so a consumer pairs a leave with its
  join even when an owner holds equal members twice.

**Both formats render a membership event.** `render_jsonl_object` writes `op` / `entity` /
the elected key map / `after` verbatim — the domain op sits at the top level and `after`
carries only the resolver's output keys — owner identity, `join_index`, then the
fields in `resolve_membership_columns` order (the transparent format).
`render_debezium_message` re-wraps the same event as a canonical insert (see § The Debezium
format): envelope `op` is `c`, `before` is `null`, and `after` gains a leading `event`
column carrying the `join` / `leave` op. The element-field portion of the
Debezium `after`, minus that `event` column, equals the JSONL `after` byte-for-byte — the
transparent-JSONL / masquerade-Debezium split.

### The JSONL format

`render_jsonl_object` shapes each event as `{seq, op, ts, entity, key: {…}, after}`,
keys inserted in exactly that serialized order (the encoder does not sort). `entity` holds the
stream's resolved kind name, and the config's `envelope` block renames or drops the field
(§ Kind vocabulary). The key map is the one-entry
elected-surface map `{<elected surface's resolved output key>: <key>}` —
`{record_id: …}` under the default. `after` is the reconstructed full-row map, keyed by
the stream's resolved output keys (§ Output names and `rename`) — every value a number, a boolean, a string or `null`
(§ Values on the wire) — on `c`/`u`/`r`, and `null` on `d`. A closing `r` renders
exactly as a seek's `r`: `op: "r"` with the full after-image.
The key-plus-after nesting matches the Debezium format's re-wrap of the same
after-image (see § The Debezium format), so both formats render one event stream.

The shared encoder `encode_pinned` pins the bytes for the deterministic-stream invariant: UTF-8,
compact `separators=(",", ":")` with no inter-token whitespace, `ensure_ascii=False`
(non-ASCII property text passes through as UTF-8, not `\uXXXX` escapes),
`sort_keys=False` (construction order preserved), exactly one `\n` terminating each
record, and no BOM. A decimal is written as its own digits, never through a float, and a
float as its shortest round-trip text, which is DuckDB's text of the DOUBLE. A float that is
not finite is a string by the time it reaches the encoder, which refuses a bare one, so every
line is valid JSON and a given event sequence always yields byte-identical output.

### The Debezium format

The `debezium` format is a second renderer over the same `StreamEvent` stream — same
fields, same `seq`, same canonical total order. It renders both content types: the
`state-changes` upsert log (`c` / `u` / `d`) and the `membership-events` append-only log
(insert-only `c`, see § Membership-events content above). It is pure output re-wrapping: no
new fold, no engine change, no new sink. Each `StreamEvent` becomes the Debezium **value**
message, the shape a Debezium connector emits off an OLTP database, so an author can feed a
CDC pipeline or teach against the message envelope. The mapping is a deterministic recoding
of the same after-image, so the streaming invariants hold for it. The format is implemented
in [`debezium.py`](../../src/fabulexa_forge/exporters/streaming/debezium.py); the
config block is `DebeziumConfig` / `DebeziumSourceIdentity` in
[`config/models.py`](../../src/fabulexa_forge/config/models.py).

**Op → before / after (`state-changes`).** The Debezium `op` is the `StreamEvent.op`
verbatim. The stream is an **upsert log** — insert on `c`, upsert on `u`, keyed by the
elected message key, with `d` retiring the key:

| `op` | `before` | `after` |
|---|---|---|
| `c` | `null` | full-row after-image, reconstructed at `created_sim_time` |
| `u` | `null` | full-row after-image at the event `sim_time` |
| `d` | the one-entry elected key map (`{ "record_id": <id> }` under the default) | `null` |
| `r` | `null` | the full-row after-image a snapshot read gives: the closing `r` carries the row's records cells at `slice_at`, a seek's `r` the state at T |

The key-only `before` on `d` is canonical Debezium under `REPLICA IDENTITY DEFAULT`,
where a delete carries only the primary key. The elected key is creation-constant,
known at every time ≤ the event, so it is the one before-image producible without state
reconstruction — it keeps the deleted identity visible in the value even though the
value-only stream emits no separate key message. No before-image reconstruction, no
`t`/`m`. The snapshot-read `r` comes from two places: a whole-tape play's closing `r`
at `slice_at` (§ Per-stream folds and after-images) and the playback seam's `seek`
phase ([`stream-playback.md`](stream-playback.md) § Seek). Both render alike —
`before: null`, `source.snapshot: "true"`, and an `lsn` from the event's own `seq`; a
whole-tape `r` and a seek `r` at `slice_at` over the same row render byte-for-byte
equal in both formats.

**Membership-events content.** For `content: membership-events` the Debezium stream is an
**append-only event log**, not an upsert log. Every `join` / `leave` event renders as a
canonical insert — envelope `op` is `c`, `before` is `null`, `after` is the membership
payload — with the domain op carried as the leading `event` column of the after-image. There
is no `d` and no key-only tombstone:

| `StreamEvent.op` | envelope `op` | `before` | `after` |
|---|---|---|---|
| `join` | `c` | `null` | `{ event: "join", <owner identity>, join_index, <element fields> }` |
| `leave` | `c` | `null` | `{ event: "leave", <owner identity>, join_index, <element fields> }` |

Insert-only is the *faithful* Debezium rendering of an owner-keyed event log, not a
simplification: a real Outbox/Event-Router connector over an append-only event table emits
`op: c` for every row, with the event nature carried as a column (§ Rationale covers why the
owner key forces this append-only model rather than an upsert/delete stream). The `event`
value (`"join"` / `"leave"`, a string, never null) is a deterministic recoding of the
fold's `event_class` — the same value `StreamEvent.op` carries — known at the event's own
time, never the counterpart boundary time. Its name is fixed, and because payload keys are
bare it is a **reserved output name** on every membership stream: a field or rename target
resolving to `event` is refused at validation time, under both formats (§ Output names and
`rename`).

After the leading `event` column the after-image is the membership after-image verbatim —
the published owner identity entries (each under its resolved output key, in the
owner kind's sidecar column order), then `join_index` under its resolved output
key, then one column per selected element-schema
field in `resolve_membership_columns` declaration order, each under its resolved
output key (a scalar `f` → `<f>`; a reference `f` → the `<f>_kind` / `<f>_id`
pair, both null or both non-null). With empty `fields` it is
`{event, <owner identity>, join_index}`. The portion after `event` equals the
JSONL `after` byte-for-byte; the `event` column is the Debezium home of the op JSONL
carries at its top level. The full after-image order — `(event, <owner identity>,
join_index, <element fields>)` — is the single order both the rendered map and the value schema
follow.

Everything else derives exactly as for `state-changes`: `source`, `lsn` (=`seq`),
`sequence`, `snapshot`, `txId`, the `table_identity` masquerade (over the membership
`route_table` `<owner_kind>__<property>` — below), `ts_ms` (rebased event time), and
`transaction` (`null`). The value schema is built from `event` followed by the naming
authority's output keys for the membership stream — `join_index` among them, an `int64`
field at its after-image position, so the schema's fields equal the event's `after`
keys; `event` is an optional string field, optional as
every other after-image column is — only the rendered payload, not the schema slot,
guarantees it is always present, so it must not be special-cased as a required schema
field — and the always-`null` membership `before` is schema-legal because the `before`
struct is optional.

**The value envelope.** When schemas are disabled the message *is* the `payload`
envelope; when enabled it is `{ "schema": <value schema>, "payload": <envelope> }`. The
envelope carries `before`, `after`, `source`, `op`, `ts_ms`, `transaction`. The
after-image (one entry per published identity surface under its resolved output
key, then one entry per selected property under its resolved output key) is
the same map, value for value, the JSONL `after` carries. The `source` block
is the author-supplied identity plus the derived `ts_ms` / `lsn` / `sequence` /
`snapshot` / `txId` / `table`: `lsn` is `StreamEvent.seq`, `sequence` is
`"[null,\"<seq>\"]"` (mimicking Postgres `[last_commit, current]`), `snapshot` is
`"false"` on every op except the snapshot-read `r` — a seek's or a whole-tape play's
closing `r` — which renders `"true"`
([`stream-playback.md`](stream-playback.md) § Rendering `r`), `txId` is `null`, and
`table` follows `debezium.table_identity` (below). Two
values are declared deviations from canonical Debezium: `payload.transaction` is always
`null` (the sanitised subset has no transaction grain), and `payload.ts_ms` equals
`payload.source.ts_ms` equals the rebased event time — the determinism invariant
forbids the connector *processing* time (`now()`) canonical Debezium stamps into
envelope `ts_ms`. `ts_us` / `ts_ns` are not emitted. The exact field set and types are
the contract of `render_debezium_message`.

**`table_identity` — the masquerade knob.** `debezium.table_identity` governs what the
Debezium `source.table` (and the value-schema name `<source.name>.<table>.Value`)
reports. It is a *realism* knob — the question is what a real Debezium connector would
emit, not what is faithful to the bundle. It is read only by the `debezium` format;
`jsonl` ignores it — JSONL is the transparent format, Debezium is the masquerade.

| `table_identity` | `source.table` reports |
|---|---|
| `source_table` (default) | the event's `route_table` (leaf logical table) — canonical Debezium: the *origin* table. For a kind stream this is the kind itself. |
| `topic` | the declaring stream's `name` (the routed destination). |

**Schema wrapping (`schemas_enable`).** The toggle is global to the run and defaults to
`true` — each message is then self-describing (`{schema, payload}`, what a learner sees
in every Debezium-JSON tutorial, needing no registry). At `false` each message is the
bare envelope. The value schema is built **per stream** — one declared column list per
topic, for both `table_identity` values — so a per-topic schema is well-defined by
construction (one topic = one stream = one column list, and one key space per topic by
the one-stream-one-key-surface gate); no schema-ambiguity check exists because no
ambiguous case is expressible. Which schema a given message embeds is resolved per
event from its `(topic, table-identity value)` pair — the render surface's contract
([`stream-playback.md`](stream-playback.md) § The render surface), which keeps
schema ↔ row agreement unconditional when overlapping streams share a `route_table`
leaf under `source_table` identity. It is a Kafka-Connect `struct` descriptor of the
envelope: `before` and `after` are each an **optional** struct of optional
columns in after-image order, each field carrying the single naming authority's output key
and its column's Connect type (§ Values on the wire) (the `resolve_stream_columns` order — see
[`derivations.md`](derivations.md) § The row-state-events derivation), the struct itself
named `<source.name>.<table>.Value`; `source` is a non-optional struct; `op` is a
non-optional string; `ts_ms` is an optional `int64`; `transaction` is an optional
struct; the envelope is named `<source.name>.<table>.Envelope`. The `before`/`after`
field set equals the stream's after-image column set, so the declared schema and the
rendered rows never diverge. The `before`/`after` structs are `optional` precisely so
the key-only `d` before-image is legal: on a `d` the other declared fields are **absent
from the message, not null-filled**. The `payload.before` content is identical under
both `schemas_enable` settings — exactly the one-entry key map on a `d`, `null` on
`c`/`u`; the schema's `optional` flags govern only schema legality, not payload
content.

The `after` struct of a stream carrying a `VARCHAR`, a `BIGINT` under `{duration: days}` and
a plain `BIGINT`, and the payload's `after` beneath it:

```json
{"field":"after","type":"struct","fields":[{"field":"record_id","type":"string","optional":true},{"field":"currency","type":"string","optional":true},{"field":"terms","type":"int64","optional":true},{"field":"amount","type":"int64","optional":true}],"optional":true,"name":"billing.invoice.Value"}
```

```json
{"record_id":"i001","currency":"USD","terms":14,"amount":12000}
```

A decimal is a `float64` field, what Debezium's `decimal.handling.mode=double` declares. On a
corrupted bundle a value may contradict its field's type, on purpose (§ Values on the wire).

**Serialized key order.** The encoder is the JSONL writer's pinned encoder (UTF-8,
compact separators, `sort_keys=False`, one trailing newline), so insertion order is
wire order and is pinned for byte-identity. The pinned orders, normative for any
reimplementation:

- message (schemas enabled): `schema`, `payload`.
- `payload` (the envelope): `before`, `after`, `source`, `op`, `ts_ms`, `transaction`.
- `source`: `version`, `connector`, `name`, `ts_ms`, `snapshot`, `db`, `sequence`,
  `schema`, `table`, `txId`, `lsn`.
- `before` / `after` maps and the schema's `before`/`after` field lists: the after-image
  column order under the resolved output keys — the published identity surfaces in
  sidecar column order, then the projected properties in sidecar order
  (`resolve_stream_columns`).

The per-field Connect types and optionality follow `_SOURCE_FIELDS` and
`build_debezium_value_schema`; `source.ts_ms` is non-optional (always present) while
envelope `ts_ms` is optional, matching Debezium.

**Timestamps — epoch-milliseconds from the anchor.** `payload.ts_ms` and
`payload.source.ts_ms` are the rebased event instant in epoch-milliseconds, computed by
`rebased_epoch_ms` in the same absolute (UTC) frame the JSONL `ts` uses — the anchor's
resolved `start_instant` plus `event_sim_time` nanoseconds, truncated to milliseconds.
The derivation is **integer-only**: `EffectiveAnchor` carries no epoch field, so the
epoch microseconds are taken from its tz-aware `start_instant` by `timedelta`
floor-division and scaled to nanoseconds — `datetime.timestamp()` (float) is never used,
preserving determinism. Because `start_instant` is microsecond-resolution the
derivation is exact, and the millisecond value agrees with the JSONL path's
microsecond-truncated ISO string. The value is a pure function of `event_sim_time` and
the anchor, never `now()`, and never routes through the SQL/`ts` projection. A resolved
anchor is therefore mandatory: the format is refused up front when none resolves,
because emitting the raw-nanosecond `jsonl` fallback under the name `ts_ms` would
misrepresent an epoch-millisecond field.

**Source identity — masquerade vs derived.** `connector`, `name`, `db`, `schema`, and
`version` are the author-set masquerade block, required with no defaults; the author may
present any identity, including a real connector name, so identity-pattern-matching
consumers work unchanged. `ts_ms`, `lsn`, `sequence`, `snapshot`, `txId`, and `table`
are derived per event and are never configured. The identity maps to no base value;
rather than invent one (Principle #7), the exporter requires the author to declare it,
so omitting `debezium.source` under `--fmt debezium` is a load-time error. The
`schema` wire key maps to the model field `schema_` (a bare `schema` would shadow
`BaseModel.schema`); the renderer writes the literal key `schema`.

### The Kafka sink

The `kafka` sink delivers the merged, `seq`-stamped stream to a Kafka broker, one
message per event, in place of stdout or a file directory. It consumes the same
`Iterable[StreamEvent]` the stdout and file sinks consume and renders each event through
the same format renderer and the shared pinned encoder
([`encoding.py`](../../src/fabulexa_forge/exporters/streaming/encoding.py)), so for a
given `(event, fmt, anchor, schema)` the message value is **byte-identical to the
file-sink line minus its trailing newline**. The sink is format-agnostic: the driver
builds a per-event value-render closure from the selected format — the shared
`build_kafka_render_value` builder — and `write_kafka_stream`
([`kafka_sink.py`](../../src/fabulexa_forge/exporters/streaming/kafka_sink.py)) holds no
`jsonl`/`debezium` knowledge. The live mixer
([`mixer-control-plane.md`](mixer-control-plane.md)) calls the same builder, so the
format branch and the Debezium business rules are single-sourced across the stream Kafka
path and the mixer.

**Message shape.** Each event becomes one Kafka message:

| Field | Value |
|---|---|
| topic | `event.topic` — the declaring stream's name. Kafka does not preserve cross-topic order; the global order lives in `seq` / `source.lsn`, exactly as for one-file-per-topic. |
| key | the pinned-encoded one-entry elected key map (UTF-8, no newline), on every op including `d`. The key is **never** schema-wrapped, even under `schemas_enable`; one key space per topic by the one-stream-one-key-surface gate. The entry name is the elected surface's resolved output key, and its value has the surface's wire type (`{"record_index":3}`), so the key bytes are part of what an identity `rename` changes — **value**-identical under rename, not byte-identical; one topic still carries exactly one identity space. |
| value | `render_value(event)` — the JSONL object or Debezium value message, pinned-encoded without the trailing newline. |
| record timestamp | `rebased_epoch_ms(event.event_sim_time, anchor)` — the rebased event instant in epoch-milliseconds (equal to the Debezium `source.ts_ms`), never broker append time. |
| partition | each topic has exactly **one** partition, so produce-order equals `seq`-order on the partition. |

**Ordering and delivery.** The producer is idempotent, `acks=all`, in-order under
retries — no silent reordering or drops. The sink `flush`es (blocks until every message
is acknowledged) before returning; an unacked message at flush, or a delivery callback
reporting failure, is a `KafkaDeliveryError` and fails the run. Under a realtime clock
(`paced=True`) the sink serves delivery (`poll`) incrementally as the pacer releases each
event, then flushes once at the end; unpaced (`paced=False`) it produces all events then
flushes once. The produced keys, values, timestamps, topics, and per-partition order are
identical across both pacing modes — only wall-clock produce timing differs.

**Topic pre-creation.** Every topic in the run's topic set is created — 1 partition,
replication factor 1, idempotently — **before** the first produce (broker auto-create is
off). A topic that already exists with 1 partition is used as-is; one that exists with
any other partition count is a `KafkaDeliveryError`, because the global-`seq` guarantee
depends on a single partition and the sink never alters an existing topic. An existing
topic's partition count is read from cluster metadata, re-read for a bounded settle
window (~5s) because a just-created topic can lag into the broker's metadata cache; one
still absent after that window is a `KafkaDeliveryError` — an unverifiable partition
count fails closed. A topic that
receives zero events is still created and still appears in
`StreamOutcome.events_per_topic` with count 0 — the Kafka form of the
declared-but-empty-topic guarantee (an empty topic, not an empty file). Partition count
(1) and replication factor (1) are fixed by the ordering invariant and the single-broker
target, not author knobs.

**Bootstrap resolution.** The one effective bootstrap-servers string resolves by
CLI-wins precedence — `--bootstrap-servers`, then the config `kafka` block, then the
`FABEXPORT_KAFKA_BOOTSTRAP` environment value — mirroring anchor and clock resolution. An
empty or whitespace-only CLI or environment value counts as absent and falls through to
the next source; the package invents no default endpoint (Principle #7), so when no
source contributes a non-blank string the run fails with `KafkaBootstrapUnresolvable`.
`resolve_bootstrap_servers` reads no environment itself — the CLI passes
`os.environ['FABEXPORT_KAFKA_BOOTSTRAP']` in — so it is a pure, testable function.

**Debezium over the kafka sink.** Under `--fmt debezium` the driver enforces the same
Debezium business rules before delivery — the `debezium` block is required. The
value-render closure reuses `render_debezium_message` and `rebased_epoch_ms`, so the
value bytes equal the Debezium file-sink line minus its newline.

**The client is an optional extra.** `confluent-kafka` is the `[kafka]` install extra,
imported lazily inside the sink only. With the kafka sink selected and the client not
importable, the run fails with `KafkaClientUnavailable` naming the fix.

### An emptied value

An **emptied** value is one a record held and then lost: a patient leaves her
ward, an account loses its representative until the next one takes over. The
bundle's `history` gives the column a NULL row at that instant, and the value
stays empty until a later row fills it again. Only a column the sidecar marks
`may_be_emptied` can be emptied; the mark says "may", not "does". A stream, and
playback, show it as an update event whose after-image holds null for the
column: a change like any other, never "no change".

The queries below run on this stream over the pathway recipe world
([`../recipes/README.md`](../recipes/README.md) § The pathway world), where Cara
(`p003`) leaves her ward on 2024-01-03 at 18:00 and her ward is empty from then
to the tape's end. The stream is written as JSONL and loaded into DuckDB as one
table per topic (`create table patient as from read_json('patient.jsonl')`),
where `ts` reads as text: cast it to `timestamptz` to order or subtract it. A
test streams the world with this config and runs every query.

```yaml
# stream.yaml
content: state-changes
streams:
  - name: patient
    kind: patient
    properties: [name, ward]
    only: [ward]          # an event only when the ward changes
```

Each trap below says what a learner would wrongly conclude, then gives the query
that is right.

**1. "The latest value" skips the gap.** A consumer that folds the events with
`arg_max(after.ward, seq)`, `max_by` or `last_value(after.ward IGNORE NULLS)`,
or that ignores a null in an after-image, keeps Cara on `w001`. Use
`arg_max_null`, which keeps a NULL, or the last event by `seq`:

```sql
-- on the stream.yaml export
select key.record_id as patient_id, arg_max_null(after.ward, seq) as ward
from patient
group by all
order by patient_id;
```

Result:

| patient_id | ward |
|---|---|
| p001 | w002 |
| p002 | NULL |
| p003 | NULL |

**2. Dropping the null events before a window function lets the old value run
on.** A learner who builds ward stays from the events, keeping only those with a
ward before `lead` finds each stay's end, sees Cara still on `w001`: the event
that ended her stay is gone. Find the ends over every event, then drop the empty
ones:

```sql
-- on the stream.yaml export
select patient_id, ward, entered_at, left_at
from (select key.record_id as patient_id,
             after.ward as ward,
             ts::timestamptz as entered_at,
             lead(ts::timestamptz) over (partition by key.record_id order by seq)
               as left_at
      from patient)
where ward is not null
order by patient_id, entered_at;
```

Result:

| patient_id | ward | entered_at | left_at |
|---|---|---|---|
| p001 | w001 | 2024-01-02 12:00:00+00:00 | 2024-01-03 12:00:00+00:00 |
| p001 | w002 | 2024-01-03 12:00:00+00:00 | NULL |
| p003 | w001 | 2024-01-02 18:00:00+00:00 | 2024-01-03 18:00:00+00:00 |

### Over a corrupted bundle

A bundle `corrupt` wrote is **marked**: its `base.json` carries a top-level
`forge_corruption` member ([`corrupters.md`](corrupters.md) § The marked bundle).
On a marked bundle a column a stream names that the bundle's table lacks — dropped
or renamed by a corrupt run, or misspelled — does not raise. The eager pass drops
the name, the stream carries on, and the pass emits one
`column-absent-from-corrupted-bundle` [notice](notices.md) per (bundle table,
column, stream site). On an unmarked bundle every such name raises the rule it
names in § Validation Rules.

| Stream site | Site label | Result |
|---|---|---|
| `properties` (kind stream), `fields` (membership stream) | `stream '<n>' (properties)` · `(fields)` | `omitted from the output`: the after-image, and the Debezium value schema, carry no key for it |
| `only`, `ignore` | `stream '<n>' (only)` · `(ignore)` | `it contributes no update`; an `only` left empty emits no `u` event |
| a `render` or `rename` entry's key | `stream '<n>' (render)` · `(rename)` | `the entry is dropped; the rest of the map applies` |
| a `where` key; a `state` entry, whose column is `prop__state__<L>` | `stream '<n>' (where)` · `(state)` | `the predicate matches no row`: the topic is declared, with no events |

The bundle table is the kind's `records__<kind>` for a kind stream's sites and for a
membership stream's owner-side `where` keys (the owner kind's records table), and the
membership table `membership__<K>__<p>` for a membership stream's `fields`, `render`,
`rename` and its element and member `where` keys. The column is the config's spelling: the bare property or
field name at every site but `where` and `state`, which name the base column. Notices
follow stream declaration order, per stream `properties` / `fields`, `only`,
`ignore`, `render`, `rename`, `where`, `state`. Strict on every bundle: the stream's kind or membership table, the stream
key, every identity surface name (`record_id`, `record_index`, `presentation_id`)
at any site, and `keys:` — a stream is built on an election surface no corrupter
operation removes, so no stream is omitted. `created_sim_time` is as safe: no operation drops or
renames a structural column, so the field and its `render` entry draw no notice. A retyped column is present, and its
sidecar type is read as for any column. The playback seam's stream head and seek
resolve the stream the same way ([`stream-playback.md`](stream-playback.md)). An
absent column is omitted rather than published as `null`, since a `null` entry
would claim "unknown" for values the bundle carries under another name or not at
all. One example line, a stream `patient` with `properties: [status, name]` over a
bundle that dropped `prop__name`:

`notice: table 'records__patient': column 'name' is named by stream 'patient' (properties) but is absent from this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it); omitted from the output`

Beyond absent names, a corrupted bundle's defects reach the stream as the bundle
states them ([`defect-visibility.md`](defect-visibility.md) § The defect × mode
table):

| Defect | What the stream carries |
|---|---|
| A reference whose target was deleted or dangled | the orphan key the corrupter recorded under the target's surface (`-1` for a dangle under `record_index`, the deleted record's old index or key), under `record_id` the id; an id no corrupt run recorded streams raw, a string (§ Message key) |
| A records cell of a tracked column nulled, mutated or dangled; a phantom's cloned cells; a tracked column renamed by `schema_drift` | a closing `r` at `slice_at` carrying the cell, for a live record (§ Per-stream folds and after-images); a deactivated record's delivered `d` leaves no state to reconcile, so the stream shows none |
| A `history` defect (`drop_events`, `freeze_series`, `shift_sim_time`, a mutated `history.value`) | the `u` events as the damaged series states them; a closing `r` restoring the cell where the series' last value changed |
| A `history` value, or a value under `decimal`, `duration` or `bool_parse`, that its field's type cannot carry | the text it is, a JSON string, counted by `stream-value-sent-as-text`; the Debezium schema keeps the declared type (§ Values on the wire) |
| A same-instant tie (`tick_collision`, a duplicated `history` row) | one `u` per tied state at that instant, consecutive `seq` |
| A duplicated records row | each copy's events, in copy order; each copy's own message key |
| A nulled, mutated or duplicated elected key | the `elected-key-duplicate` notice; each row keys by its own cell |

### `init --mode streaming`

`init` proposes; the author edits and owns. The proposal is a commented candidate
config, a pure function of `(emit, code version)`, implemented by
`generate_stream_init_config`
([`init.py`](../../src/fabulexa_forge/exporters/streaming/init.py)) and wired to the
CLI's `init --mode streaming` arm — a sibling of the dimensional and source proposal
engines. It consumes the types and engine-kinds registries, the records tables'
per-column temporal classes and `history_tracked` flags, the slice-only policy, the
`presentation_keys` registry (for the `keys` proposal), and each owner's membership
tables through the reader's locator — a kind's role plays no part in a stream. The
temporal surface is required as consumed: an emit predating per-column temporal classes
fails with the reader's own refusal (`TemporalClassUnavailableError`), exactly as the
stream engine's slice-only check does — no dedicated `init` error exists
(`SourceHistoryTrackedRequired` is source's posture because source *export* requires the
flags; streaming's does not). It infers no intent. The proposal is annotated with the
emit's forwarded documentation as YAML comments — scenario narrative, each kind's
registry description on its stream, per-property description/unit, membership table and
field documentation — under the shared annotation contract
([`documentation-channel.md`](documentation-channel.md) § `init` annotations); comments
are not grammar, so the self-gating posture is untouched.

Every proposed active stream is **live**, and a stream is commented out for one of two
reasons: it belongs to a genuine alternative (the membership-events block), or its
source has no rows in the emit. Commenting out never carries advice. Active
stream names are kind names, distinct by construction (a type name has no `__`; an
engine kind is `engine__<name>`), so no two proposals collide and the emitted config
parses and streams clean on a conformant emit. A membership stream's name is the
author's to choose: every membership entry carries a placeholder the loader refuses
until it is named.

| Emit condition | Proposal |
|---|---|
| ≥ 1 records kind with rows | Live `content: state-changes` config; the membership alternative fully commented (below) |
| Each type, in type-name order, then each engine kind, in name order, with rows | One live stream: `name: <kind>`, `kind: <kind>`, `properties` = the kind's `prop__` properties in sidecar order, bare, minus `slice_only`, block-listed with each property's documentation — `properties: []` when none remains. Engine-written columns are proposed like any property; `ref_index__*` / `ref_kind__*` / `origin` / `origin_number` are identity columns and never proposed, and `presentation_id` is not property-selectable. An any-kind property proposes the pair (§ Output names and `rename`) |
| A proposed property or element field the sidecar marks `time` | A `render:` on the entry: an `instant` elected `{instant: timestamp}`, or `{instant: nanoseconds_from_start}` where the emit has no `runtime` (any other format would refuse the stream), under a comment naming the other formats; a `duration` a commented `{duration: minutes}` line that says how to choose the unit |
| A kind none of whose proposed properties is history-tracked | Its stream proposed **live**, headed by a comment noting the feed is lifecycle-only (`c`/`d`); deleting it opts out |
| A kind with no rows (its sidecar entry's `rows` is 0) | Its entry keeps its place with every line commented out, under a note that the emit has no rows for it: its topic would be empty. Uncommented, it is the entry a kind with rows gets, and streams as a declared-but-empty topic. The `keys` block still elects for it |
| Key election | The `keys` block per the key-election `init` contract ([`key-election.md`](key-election.md) § `init` proposals): the shared election menu, spliced verbatim — a uniform `record_index` active election plus per-kind commented alternatives (`record_id` always, `presentation_id` where the registry claims the kind). The uniform proposal is gate-clean by construction, so the emitted config parses and streams clean with no repair pass |
| Each collection, owners in the order above, each owner's collections in sidecar order | One entry in the fully-commented `content: membership-events` alternative: `name: <name this stream>`, `membership: {kind: <K>, property: <p>}`, `fields` = every element field (bare), or `fields: []`, with the table's and each field's documentation. Uncommented and named, the block loads |
| A collection with no rows | Its entry in the alternative is commented one level deeper under the same note, so it stays commented when the block is uncommented |
| No collection with rows | One comment line saying so, in the alternative's place: a block with no live stream would not load |
| No records kind, or none with rows | Error (`StreamInitNothingToStream`) — a candidate config that cannot stream is not proposed. A membership table cannot exist without its owner's records table (an interval requires an owner record within the slice — the contract's § Membership-category and § Records-category existence rules), so a recordless emit has nothing to stream and no membership-only branch exists |
| `slice_only` columns | Never proposed; one `slice-only-column-omitted` notice each through the caller-supplied `NoticeSink`, and one for an any-kind pair |
| `debezium` block | Shown commented: `debezium:` with `source:` and its five keys (`connector`, `name`, `db`, `schema`, `version`) empty, headed by a comment that `--fmt debezium` requires it and that the source identity is the author's to name. The unedited proposal streams in JSONL; under `--fmt debezium` it is refused with the message naming `source` and its keys; the block uncommented but unfilled is refused at load, naming its empty keys; filled, it streams |
| `envelope` block | Never proposed, and not listed in the trailing comment: the published name `entity` stands without it |
| `rebase` / `clock` / `kafka` blocks | Never proposed — delivery and environment knobs, not emit-derived (no invented endpoints); one trailing comment names them and where they would go |
| `identity` / `rename` / `kind_label` / `kind_labels` / `where` / `only` / `ignore` | Never proposed — an identity projection, a rename target, a label, a predicate, and a change scope are each author intent with no sidecar-derived value, and proposing one would be invention (Principle #7). They join the same trailing comment naming the never-proposed surfaces and where they would go. The consequence for `identity` is the intended default: a generated streaming config publishes each topic's elected surface alone |
| `created_sim_time` | Never proposed, for the same reason: its value is a name, and what a creation means (placed, packed, opened) is the author's to say. The trailing comment does not list it |

Every empty list is written `[]`, in the commented alternative too: a bare
`properties:` reads as YAML `null`, which the loader refuses. A placeholder name such as
`<name this stream>` is a string the topic-name rule refuses, which is what makes naming
a membership stream an explicit authoring step.

`StreamInitNothingToStream` is a direct child of `ExporterError` (`init` runs no engine
and reads no config, so its failure is not an `ExportError`); the CLI `init` verb reports it as a clear stderr
message with a non-zero exit.

## Invariants

1. **Deterministic stream.** Same emit + same `StreamConfig` + same code version →
   byte-identical event sequence (content and `seq`), independent of wall-clock timing,
   of the engine's batch size, and of DuckDB's thread count and memory limit. Each
   stream's order is total up to identical rows, on a corrupted emit too, so the bytes
   never depend on DuckDB's sort among repeated events. Byte-identity is the contract of
   the pinned encoder — shared by every format and sink — not incidental.
2. **Faithful reshaping.** Every emitted value is a base value, a deterministic
   recoding of base values (`op` / `event_class` / `seq` / `ts` / a published identity
   surface), or `null` with one declared meaning. Nothing is fabricated. Duplication
   across overlapping declared streams is declared intent, each copy tracing to the
   same base values. Projection never invents and never hides a value: an identity
   surface's entry ships iff the stream publishes it — an unpublished surface is
   absent, not null-filled; a published one is the row's own identity cell, or on a
   membership stream the owner's translated key, in the surface's wire type. An
   unresolved reference renders the orphan key the corrupter recorded, else its raw
   id — a value the bundle holds, never an invented one. A value its field's type cannot
   carry goes out as its own text and is counted, never mended, never nulled.
3. **Temporal honesty.** No value on an event derives from base state later than the
   event's `sim_time`, except selected type-1 properties (carried at current value on
   every event by their current-value-only contract). Elected identity surfaces are
   creation-constant, so the identity join introduces no late knowledge. Row selection
   honors the same rule and needs no exception: the columns a `where` reads never change, so
   the satisfying set is one set for the whole tape, and a `state` is read at each event's own
   instant; no event's *inclusion* depends on state later than the event.
4. **Single-branch.** The stream is over the sole branch; more than one branch is
   refused via the single-branch guard (`require_single_branch`).
5. **Declaration-determined event set.** A stream's event set is a function of its
   declared row scope (the kind × `where` × `state`) and its change scope
   (`only` / `ignore`), less the writes that change only keys a projected property's
   `json_keys.keep` leaves out — never of `properties` / `fields`, `created_sim_time`, `rename`,
   `kind_label`, or any rendering. Two streams over one kind with equal scopes and equal `keep` lists carry
   identical event sets, whatever else they project or however they name it.
6. **Presentation invariance.** For a fixed declaration, adding or changing `rename` /
   `kind_labels` / `kind_label` changes output key strings and `entity` / member-kind
   value strings only — payload keys, published identity keys, and therefore the
   Kafka message key bytes, whose one-entry map carries the entry name (the key is
   **value**-identical under rename, not byte-identical). Event count, order, `seq`,
   `ts`, elected values, and topic assignment are byte-identical. Adding or removing
   a published identity surface changes which entries a row carries and nothing
   else. A run declaring no vocabulary renders byte-identically to one where the
   vocabulary surfaces did not exist. Renaming never moves a value: every join that
   holds under contract names holds after a rename.
7. **One naming authority.** Every after-image output key on a stream — identity and
   payload alike — is produced by that stream's one resolver, which the after-image
   assembly and the Debezium value-schema build both read — so no rename can make
   the declared schema and the rendered rows disagree, and no output key silently
   collides. The elected surface carries one resolved key across its four sites
   (message key map, after-image identity entry, Debezium `d` before-image, Debezium
   value schema): a consumer joining a topic's key against its own payload cannot
   mismatch.
8. **One stream, one key surface — and no ungated identity.** A stream's keys draw
   from one kind, which elects one surface, so a topic carries one key space; a
   record's events keep one key for its whole life (creation-constant surfaces) and
   the `d` keys the tombstone. No identity surface reaches a published row without
   passing resolution and the uniqueness guard over the stream's kind
   (§ Identity projection). An identity rename is per-stream
   presentation and does not propagate: a reference column in another stream still
   renders its target's elected surface under its own property's output key — a
   topic keyed `id` may be referenced as `patient_id` elsewhere; the values join,
   the names need not match, the shape real CDC feeds have.
9. **Ordering reads `record_id`.** The canonical order and merge key read the fold's
   `record_id` regardless of the elected message key — election changes what the
   consumer keys on, never how the stream is sequenced. Scope removes events; it never
   reorders the survivors, and a dropped event consumes no `seq`.
10. **Schema ↔ row agreement (Debezium).** When schemas are enabled, the Debezium
    `before`/`after` struct field set equals the stream's after-image column set, under
    the same output keys and in the same order. Each field's type is its column's wire
    type, and on a conformant emit every value is of it; `"NaN"` and the infinities are the
    one string in a float field. On a corrupted bundle a value its type cannot carry is a
    string there, counted by `stream-value-sent-as-text`. For `state-changes` that set is the stream's
    `resolve_stream_columns` order; for `membership-events` it is
    `(event, <owner identity>, <element fields>)`. Per-topic schemas are well-defined
    by construction: one topic = one stream = one column list.
11. **Epoch-millis honesty (Debezium).** `ts_ms` is epoch-milliseconds whenever it is
    emitted; the format is unavailable when no anchor can produce epoch-milliseconds.
12. **Upsert-log shape (Debezium).** Per records row of a stream with no `state` the message sequence is one `c`,
    zero or more `u`, then optionally one terminal `d` or, for a live row whose
    records cells disagree with its `history` at `slice_at`, one closing `r`;
    `before` is `null` except the key-only image on `d`. Under a `state` the sequence repeats,
    `c` to `d`, at each stay in the admitted states.
13. **Deterministic produced messages (Kafka).** Same emit + same config + same code →
    the identical produced message sequence: per topic, ordered `(key, value bytes,
    timestamp_ms)` tuples. Wall-clock produce timing (governed by the clock) and
    broker-assigned metadata (offsets, log-append metadata) are excluded.
14. **Single partition per topic (Kafka).** Each topic carries exactly one partition; it
    is a hard precondition of the global-`seq` ordering guarantee, not a tuning choice. A
    pre-existing topic with any other partition count fails the run.
15. **Flush-before-return (Kafka).** The sink returns only after every produced message
    is acknowledged; a partial delivery is an error, never a silent success.
16. **Faithful unpivot (membership-events).** Every membership event traces to one
    materialized interval row; `op` / `event_class` / `seq` / `ts` are deterministic
    recodings. No interval is invented and none dropped, except the faithful
    no-`leave`-for-an-open-interval rule and the declared owner scope. No event carries
    the counterpart boundary time — a `join`'s payload never reflects `left_sim_time`.
17. **Append-only owner-keyed log (membership-events).** Membership events form an
    append-only fact log keyed on the owner's elected surface; they are not an
    upsert/compaction stream, and no `leave` tombstones a key.
18. **Total order up to byte-identical events (membership-events).** The canonical order
    ties only between byte-identical events (multiplicity ≥ 2); `seq` resolves the tie and
    the emitted byte stream is deterministic regardless of which physical row sorted first.
19. **Insert-only membership Debezium.** Every membership Debezium message has envelope
    `op: c` and `before: null`; there is no `u`, no `d`, and no key-only tombstone. The
    append-only event-table model is the faithful Debezium rendering of an owner-keyed
    membership log.
20. **Faithful op recoding (membership Debezium).** `payload.after.event` ∈ {`join`,
    `leave`} is a deterministic 1-to-1 recoding of the fold's `event_class` (the value
    `StreamEvent.op` carries) — no fabrication.
21. **Element-field format-parity (membership).** The membership Debezium `payload.after`,
    minus its leading `event` column, equals the membership JSONL `after` for the same event,
    byte-for-byte. The `event` column is the Debezium home of the value JSONL carries as its
    top-level `op`.
22. **Bounded reading.** No streaming surface holds a stream's whole event set: per live
    stream the engine holds one batch and one merge entry, each stream is sorted once,
    and a bounded answer reads no row past its `end`. The eager pass reads no emit row.
23. **Membership tables by entry.** Every streaming surface — validation, the engine,
    `init` — finds a membership table through the reader's locator and its reference
    fields through the reader; none composes or parses a table name.
24. **An any-kind reference carries its kind.** Wherever a stream publishes an any-kind
    reference's id it publishes the kind beside it, and the id is rendered in that kind's
    elected surface.
25. **A repeated records row is carried per row.** On a stream with no `state`, a record with n records rows yields
    n·(1 + U + D) `state-changes` events under every `properties` projection, plus one
    closing `r` per live copy whose cells disagree with `history`; the conditional
    repeat tail orders a conflicting copy's tied events by after-image, then by the
    records row ordinal.
26. **A corrupted bundle streams best-effort.** On a marked bundle a name a stream gives
    that the bundle's table lacks is dropped from its site with one
    `column-absent-from-corrupted-bundle` notice per (bundle table, column, stream site),
    and the stream carries on; on an unmarked bundle the same name raises. The stream's
    kind or membership table, its key, every identity surface name and `keys:` are
    strict on every bundle (§ Over a corrupted bundle). A broken elected key is a
    notice on a marked bundle and a refusal, before any event, on an unmarked one
    (§ Message key).
27. **The bundle's own statement, where it states it.** A `state-changes` stream closes
    with one `r` at `slice_at` per live records row whose cells disagree with its
    `history` as-of values, whatever the projection, and a same-instant tie streams as
    one `u` per tied state with the as-of winner last. On a conformant emit neither
    occurs, and the stream is the clean stream byte for byte. Under a `state` the closing
    `r` is classified like any event: an `r`, a `c`, a `d` or nothing.
28. **The creation instant agrees with source.** Where a stream names `created_sim_time`, every
    after-image of a records row carries one instant, and it is the instant source's `created_sim_time` column
    has for that row under the same anchor and rendering. The published name reaches the live
    events, a seek and the Debezium value schema through the one naming authority.

## Validation Rules

**Parse-time** (Pydantic; `StreamConfig`, `KindStream`, `MembershipStream`,
`MembershipRef`, `DebeziumConfig`, `DebeziumSourceIdentity` in
[`config/models.py`](../../src/fabulexa_forge/config/models.py)): `extra='forbid'`;
`content` is the `state-changes` / `membership-events` literal. The `StreamDeclaration`
union discriminates on which of `kind` / `membership` an entry carries — an entry with
neither or both fails parse with a message naming the two shapes, so the illegal shapes
are unrepresentable rather than validated away. `kind_stream_well_formed` requires the
stream `name` to match the topic-name rule (`^[A-Za-z0-9._-]+$` and not `.` or `..`),
`properties` entries bare (no `prop__` prefix) and duplicate-free;
a present `created_sim_time` is a non-empty name (the key with no value is refused), beside which `properties` and `rename` may not
name `created_sim_time`, and it is the one `render` key that takes the bare rendering form, and only that form;
`membership_stream_well_formed` applies the same name rule and requires `fields` entries
bare (no `elem__` / `member__` prefix) and duplicate-free.
On both shapes `identity` is optional with no default — non-empty and duplicate-free
when present, its members the `KeySurface` literal, so an unknown surface name is
unrepresentable rather than validated away; whether the set contains the elected
surface, and whether the kind can source each member, are business rules — parse time
knows neither the election nor the sidecar.
Both apply the shared rename- and where-map helpers to the author surfaces: a present
`rename` is non-empty with non-empty keys and targets and no output name written twice, by two keys or
by the two halves of one `{id, kind}` object, whose `kind` is a name or the boolean `false`;
a present `where`, or a kind stream's `state`, is non-empty with non-empty keys, its per-entry value shape carried by
`PredicateValue` ([`row-predicates.md`](row-predicates.md)); `only` and `ignore` are
mutually exclusive, each non-empty and distinct when present; `kind_label` is non-empty
when present. `kind_labels_well_formed` requires a present `StreamConfig.kind_labels` map
to be non-empty with non-empty keys and values and no two keys sharing one label — the
injectivity half that needs no emit. Each of these fields is optional with no default, so
absence is genuinely absent (Principle #7): no `rename` means bare keys, no `where` means
every row, no `only` / `ignore` means the full audited set. `properties` and `fields`, by
contrast, are **required with no default**: `[]` must
be written to declare an identity-only feed — omission is an error, never a silent
notification stream. On `StreamConfig`, `streams_match_content` requires a non-empty
`streams` list whose every entry's shape matches `content` (kind-shaped for
`state-changes`, membership-shaped for `membership-events`); `stream_names_unique`
rejects two streams sharing a name (same-kind and same-table repeats are legal —
identity is the name); `keys_well_formed` is `ExportConfig`'s validator verbatim (a
present `keys` map is non-empty; each value is a `KeySurface`, so a mapping value fails
the type at load). The reused `RebaseConfig`
block, when present, sets at least one of `base_date` / `timezone`. The optional
`debezium` block (omittable for `jsonl`, the same optional-block exception `rebase`
takes) forbids unknown fields; `table_identity` is the `source_table` / `topic` literal
defaulting to `source_table`; `schemas_enable` defaults to `true`; its `source` and
every `source.*` field are required, non-empty strings. The optional `envelope` block takes one required
field, `entity`: a non-empty name none of `seq`, `op`, `ts`, `key`, `after`, or the boolean
`false`. The optional `kafka` block (the
same optional-block exception, inert unless `--sink kafka`) forbids unknown fields and
requires a non-empty `bootstrap_servers`.

**Business rules** run in `iter_stream_events` as one **eager** pass — at call time,
before the iterator yields and before any stream query executes; the pass reads the
sidecar only (matching the dimensional
engine — the engine surfaces business rules itself; there is no separate config-load
pass). `iter_stream_events` validates, then returns an inner generator for the fold /
merge / yield, so the pass has already run when the Debezium driver builds per-stream
value schemas *between* constructing the iterator and consuming it; the schema build
therefore cannot reach an unresolved kind or property. Each rule raises `ExportError`
(an `ExporterError`) — or an election error, the election surface's `ExporterError` subclasses —
all caught by the CLI's `(ReaderError, ExporterError)` funnel (exit 1). The pass is
authoritative: it renders the fold's own `TableNotFoundError` / `ExportError`
unreachable defensive backstops. Every per-stream rule's message leads with the stream
name — the author's handle, and (with overlapping streams legal) the only component
that identifies the offending declaration.

The pass is also where streaming's plan notices are emitted — on a marked bundle, the
absent column (§ Over a corrupted bundle) — through
the required caller-supplied `notice_sink` `iter_stream_events` takes
([`notices.md`](notices.md)), before any stream query runs, so an author sees them before
any byte is delivered. The notices that need a row, `elected-key-duplicate`,
`json-key-unseen` and `stream-value-sent-as-text`, come from the identity pre-pass (§ Message key), still before the first
event. Every consumer threads the sink: the stream driver paths (the CLI
passes the stderr renderer) and the mixer's `seed_mixer_run`, which takes the same
required parameter and passes it through. `fabulexa-forge stream` prints each eager-pass
notice once: the head's pass delivers to the CLI's sink, and the render's repeat of the
pass, the same pure function of sidecar and config, is asserted a subset of the head's
and dropped. The mixer discards its render pass's notices likewise.

| Rule | Checks | Message |
|---|---|---|
| `SingleBranch` (reused guard) | the sidecar enumerates exactly one branch | `require_single_branch`'s verbatim message (see [`derivations.md`](derivations.md) § Validation Rules) |
| `StreamKindResolvable` | each kind-shaped stream's `kind` has a `records__<kind>` table | `"stream '{name}': kind '{kind}' has no records__{kind} table"` |
| `StreamPropertyResolvable` | each selected property resolves to a `prop__` column on the stream's kind | `"stream '{name}': property '{property}' has no prop__{property} column on kind '{kind}'"` |
| `StreamPropertySliceOnly` | no author-named property resolves to a `temporal_class: slice_only` column ([`slice-only.md`](slice-only.md)) — over `properties` and over the `only` / `ignore` change scope alike, the refuse-only posture applied to each new author-named surface. The after-image is wholly author-named — there is no auto-projection to narrow — so streaming refuses rather than omitting, and emits no notices; `membership-events` is outside the population (membership columns carry no class). The reader's `TemporalClassUnavailableError` surfaces through the same funnel | Leads with `stream '{name}'`; names the kind, the property, and the class |
| `MembershipResolvable` | each membership-shaped stream's collection has a table: `Sidecar.membership_table(K, p)` locates an entry | `"stream '{name}': membership '{K}.{p}' has no membership table in this emit"` |
| `MembershipFieldResolvable` | each selected field resolves to an `elem__<f>` column or a `member__<f>__kind` / `member__<f>__id` pair on its table | `"stream '{name}': field '{field}' has no elem__/member__ column"` |
| `StreamPropertyNotAddressable` | no selected property names an identity surface — identity is projected through `identity`, never selected through `properties` (a distinct authoring mistake from "no such property", warranting its own remedy) | `"stream '{name}': '{property}' is an identity surface — declare it in identity, not properties"` |
| `StreamIdentityMissingElected` | a declared `identity` contains the stream's elected surface — a topic must publish its own key | `"stream '{name}': identity omits the elected surface '{surface}'; a topic must publish its own key"` |
| `StreamIdentityUnavailable` | `presentation_id` is published only on a kind that mints a surrogate | `"stream '{name}': the kind '{kind}' mints no presentation_id"` |
| `StreamRenameUnresolvable` | every `rename` key names a selected property (field) of its stream, or a published identity surface's contract column name; an any-kind pair's `<p>_kind` is not a key — the pair renames through `<p>` | `"stream '{name}': rename key '{key}' names no selected property"` (field-variant for a membership stream) — with `"; this stream publishes {surfaces}"` appended only when the key is an unpublished surface name (a plain property-name typo does not advertise identity surfaces) |
| `StreamRenameUnresolvable`, the object form | `{id, kind}` names a reference pair of the stream: an any-kind property or a membership reference field | `"stream '{name}': rename key '{key}' takes one output name, not {id, kind}: it publishes no reference pair"` |
| `StreamKindFieldRequired` | `kind: false` only where the sidecar lets the reference name one kind | `"stream '{name}': rename.{key}.kind is false, but '{key}' may name more than one kind ({kinds}): its id cannot be joined without the kind field"` |
| `StreamOutputNameCollision` | per stream, output keys, the creation instant's name included, pairwise distinct and disjoint from the reserved names — each published identity surface's **resolved** output key, and the membership `event`; an any-kind pair claims `<p>_kind` (or `<r>_kind`) like any key | `"stream '{name}': output name '{key}' collides with '{other}'"` |
| `column-absent-from-corrupted-bundle` (notice, marked bundle only) | a `properties`, `fields`, `only`, `ignore`, `render`, `rename`, `where` or `state` name the bundle's table lacks, on a marked bundle, is dropped with its site's result (§ Over a corrupted bundle) in place of `StreamPropertyResolvable`, `MembershipFieldResolvable`, `StreamChangeScopeUnresolvable`, `StreamRenameUnresolvable`, the render-key rule or `StreamWhereColumnUnresolved`, which an unmarked bundle raises; an identity surface name is strict | A per-site **notice**, never an error: `table '{bundle table}': column '{column}' is named by stream '{name}' ({field}) but is absent from this corrupted bundle …; {result}` |
| `InstantFormatMissing` | a `properties` or `fields` name the sidecar marks `time: instant` has a `render` entry; all streams' at once, in the eager pass | `"stream '{name}' property '{property}': add {property}: {{instant: timestamp}} to the render of stream '{name}'"`, a line each; with no anchor it names `rebase` too ([`date-formats.md`](date-formats.md)) |
| Creation instant anchor | a stream that names `created_sim_time` has a resolved anchor, unless `render` names the raw count | `TemporalRenderRequiresAnchor`, naming the stream and the field |
| `StreamKindLabelUnknown` | every `kind_labels` key names a sidecar kind | `"kind_labels: '{kind}' is not a kind in this emit"` |
| `StreamKindLabelCollision` | no label, and no per-stream `kind_label`, equals a **different** kind's rendered name over the emit's whole kind universe. Two streams sharing one `kind_label` is legal — the rule is the masquerade refusal, not cross-stream uniqueness | `"stream '{name}': kind_label '{label}' collides with kind '{kind}'"`; the config-level variant carries no stream prefix |
| `StreamWhereNotConstant` | a `prop__<p>` key's class is `constant`, and a `ref_kind__<p>` key's `<p>` is `constant` (tracked and `slice_only` refused) | `"stream '{name}': where key '{key}' is not creation-constant ({class})"` |
| `StreamWhereColumnUnresolved` | every `where` key is `prop__<p>`, `origin`, `origin_number` or `ref_kind__<p>` of the subject (owner) kind, or an element or member column of a membership stream's table — a bare property name, `<p>_kind`, any other structural column, an element key on a kind stream and an unknown name are refused | `"stream '{name}': where key '{key}' is not a records column of kind '{kind}' that row selection can read"`; for an element or member key the table lacks, `"… is not a column of membership table '{table}' that row selection can read"` |
| `StateColumnAsWhereKey` | no `where` key is a lifecycle's state column; checked before the constant gate | `"streams[{name}].where.{key}: select the state of lifecycle '{L}' with `state: {{L}: …}`"` |
| `StateLifecycleUnknown` | every `state` key is a lifecycle the stream's kind runs | The config path, the key, the kind's lifecycles and the close match |
| `PredicateValueUncastable` / `PredicateValueOutsideDomain` / `PredicateSelectsNothing` | every `where` and `state` element casts to its column's declared type (`origin_number` is `BIGINT`) and lies in its declared domain, and no `not_in` excludes a whole closed domain and `null` ([`selection-spine.md`](selection-spine.md) § The value check) | The config path (`streams[{name}].where.{key}`, `streams[{name}].state.{L}`), the element, the domain, its declared values and the close match |
| `StreamChangeScopeUnresolvable` | every `only` / `ignore` entry resolves to a `prop__` column of the stream's kind | `"stream '{name}': {field} entry '{property}' has no prop__{property} column on kind '{kind}'"` |
| Election resolution gates | `ElectionKindUnknown` / `ElectionPresentationUndeclared` — the election surface's gates, reused verbatim ([`key-election.md`](key-election.md) § Static gates) | Those messages |
| Stream render elections | each `render:` key names a declared property (or membership field) of the stream's projection, and its source column carries the election's admitted sidecar type — `DecimalSourceIsDouble` / `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar` / `DurationSourceIsInteger` / `BoolParseSourceIsVarchar`, run per declared stream (the last three refuse a reference too); an `instant` entry additionally requires a resolved anchor (`TemporalRenderRequiresAnchor`) ([`value-rendering-elections.md`](value-rendering-elections.md) § Validation Rules) | Leads with `stream '{name}'`; names the property and the type |
| Identity projection gates | every **published** surface (§ Identity projection) runs the election's own gate over the stream's kind (owner kind, membership-shaped): `presentation_id` published only where the registry declares the kind | `ElectionPresentationUndeclared`, naming the stream and the surface |
| Published-key uniqueness | the identity pre-pass, before the first event, per composed identity relation (elected, published or a reference target's) at the end-of-tape entry point: `rows = DISTINCT record_id = DISTINCT value`, value non-NULL | On an unmarked bundle `ElectedKeyDuplicate`, naming the kind and the surface — a violation on a published non-elected surface reads as that surface's, never as an election the author did not declare — raised before any event; on a marked bundle the `elected-key-duplicate` notice, and the stream proceeds (§ Message key) |
| `DurationNotWhole` / `BoolTextUnmatched` | the identity pre-pass, unmarked bundle only: every value the stream may show under a `duration` is a whole number of the unit, under a `bool_parse` one of its two texts. On a marked bundle the value goes out as its text | `"column '{field}' on '{stream}': value {ns} ns is not a whole number of {unit}"`; `"column '{field}' on '{stream}': value '{text}' is neither '{true}' nor '{false}'"` |
| `stream-value-sent-as-text` (notice) | the identity pre-pass, any bundle: a field typed as a number, a boolean or an instant, or under a `decimal`, `instant`, `duration` or `bool_parse` election, whose events carry a value as text. One per (stream, field), in stream then after-image order, with the count of events over the whole tape, a closing `r` included | `"stream '{name}' field '{field}': {n} event(s) carry {what}, sent as the text it is. …"` (§ Values on the wire) |
| `DebeziumRequiresConfig` | format `debezium` carries a `debezium` config block (both content types) | `"format 'debezium' requires a 'debezium' config block with a 'source' identity (connector, name, db, schema, version)"` |
| `DebeziumRequiresAnchor` | format `debezium` has a resolved `EffectiveAnchor` | `"format 'debezium' requires a resolved effective anchor (set rebase.base_date / rebase.timezone, or rely on the sidecar runtime anchor); ts_ms must be epoch-milliseconds"` |
| `KafkaRequiresAnchor` | sink `kafka` has a resolved `EffectiveAnchor` — for **all** formats, `jsonl` included | `ExportError` — `"sink 'kafka' requires a resolved effective anchor …; the Kafka record timestamp must be epoch-milliseconds"` |
| `KafkaBootstrapUnresolvable` | sink `kafka` resolves a non-blank bootstrap string from CLI / config / env | `KafkaBootstrapUnresolvable` — `"sink 'kafka' requires a bootstrap-servers address; set --bootstrap-servers, a kafka.bootstrap_servers config block, or FABEXPORT_KAFKA_BOOTSTRAP"` |
| `KafkaClientUnavailable` | sink `kafka` can import `confluent-kafka` (the `[kafka]` extra) | `KafkaClientUnavailable` — names the fix (install the extra) |
| File sink target | sink `file` finds no `<topic>.jsonl` of its topic set already in the output directory, and the output path is a directory or absent; checked before the head opens | `OutputTargetExists`, naming the files; `ExportRuntimeError`, naming the path |
| Pre-existing topic partition mismatch | each topic in the run's topic set has exactly 1 partition | `KafkaDeliveryError` — checked at delivery time |

**Ordering.** The election's own gates run first: the election resolves before any
projection, so `resolve_identity_projection` takes the kind's one elected surface as
precondition, then checks the declared `identity` contains it.

The resolvability rules are content-conditional: the declaration union already
guarantees every entry is the right shape, so for `content: membership-events` only the
membership rules apply, in the same eager pass, needing only `config` + sidecar.
`MembershipResolvable`'s locator check is intentionally strict: the contract
emits a `membership__<owner_kind>__<property>` table only for a collection-struct
property with at least one interval in the slice, so a validly-declared property with
zero intervals has no table and fails the rule (the reader-first failure mode — the
reader refuses to interpret a table that was never emitted). This is distinct from a
declared-but-empty topic, which covers a table that *exists* but yields no events on
the branch.

The two `Debezium*` rules raise `ExportError` from `stream_export` and surface through
the same funnel; they are reachable only because the CLI's flag-level `--fmt` guard
accepts `debezium` (a flag-level rejection would pre-empt them). They run in the driver
— not the eager pass — because `iter_stream_events` never receives `fmt`, so the path
where `fmt` is in scope owns them. The two driver paths are **not** identically
ordered: the stdout/file path (`_stream_export_debezium`) checks
`DebeziumRequiresConfig` → `DebeziumRequiresAnchor`; the kafka path
(`_stream_export_kafka`) checks `KafkaRequiresAnchor` first, *before* the
`fmt == "debezium"` block (the Kafka record timestamp needs the anchor regardless of
format), then `DebeziumRequiresConfig` — it has **no** `DebeziumRequiresAnchor`, since
`KafkaRequiresAnchor` already guarantees a resolved anchor by the time the Debezium
block runs.

The four `Kafka*` rules fire only for `--sink kafka`. `KafkaRequiresAnchor` reuses
`ExportError` with a message constant (mirroring `DebeziumRequiresAnchor`) and, unlike
the file/stdout sinks — which tolerate `anchor=None` and emit raw-ns `ts` — applies to
`jsonl` too, since a Kafka record timestamp must be epoch-milliseconds.
`KafkaBootstrapUnresolvable` and `KafkaClientUnavailable` are direct `ExporterError`
children resolved before delivery; the partition-count check is a `KafkaDeliveryError`
(an `ExportRuntimeError`, the writer-failure domain) raised by the sink at delivery time.
All land in the CLI's `(ReaderError, ExporterError)` funnel as exit 1.

**CLI usage** (`cmd_stream`, flag-level, before the engine runs): the sink (`--sink` in
`{stdout, file, kafka}`), the sink/out pairing (`--sink file` supplies an output
directory; `--sink stdout` and `--sink kafka` supply none — `--out` is forbidden for
both), and the format (`--fmt` in `{jsonl, debezium}`) are usage constraints the CLI
guards directly — a violation is a usage error to stderr (exit 1), before the funnel. The
engine and the writers also assert the sink/out pairing defensively
(`ExportRuntimeError`), and `stream_export` rejects an unsupported `fmt`.

## Rationale

- **A corrupted stream carries the bundle's own statement.** A reference that names
  no record streams the orphan key the corrupter kept for it, so a stream and the
  table modes render one key for one orphan and a consumer joining a stream against
  a warehouse finds the same dangling key; the raw id is the last answer only for an
  id no corrupt run recorded, and a JSON field can hold it whatever its type is, so
  streaming never renders an unresolvable reference as NULL and draws no
  `reference-unrenderable` notice. A records-cell defect on a tracked column shows
  only through the closing `r`: a stream materializes state from changes, and the
  `r` is the snapshot read every CDC format already renders, where a `u` at
  `slice_at` would claim a change happened then. A deactivated row gets no `r`,
  because the stream delivered its `d`. The identity pre-pass guards and builds
  every index before the first event so an unmarked bundle's broken key refuses
  before any release, rather than mid-tape after events a mixer has delivered.
- **A damaged value reaches the consumer as it is** (owner ruling). The point of a corrupted
  bundle is to send bad data, and forge should still finish the run. A consumer that checks types
  rejects the value; one that does not stores a wrong one. `null` with a notice would hide it from
  both, and mending `" 7"` to `7` would undo the defect.
  A table column cannot hold the text, so there it is NULL; a JSON field can.
- **Only a marked bundle's text must match the type's own.** The contract lets a producer spell a
  value any way that round-trips, so a conformant bundle must never send a string for `7.50`.
- **Values are typed at the render seam, not in the fold.** Source's event log and tier-1
  playback read the same folds as text. Typing them there would need a second cast back.
- **A decimal is a JSON number in a `float64` field.** Connect's own `Decimal` is base64 bytes,
  unreadable in a JSON line. The digits in the message are exact either way.
- **Typed is the one form.** A setting that kept every value a string would double the wire
  contract for a consumer that can stringify a number itself.
- **`entity`, not `kind`.** The field is read by people who never see the bundle, to whom
  "kind" says nothing. It is a run-level name because the lines of one stdout stream share one
  shape. `<p>_kind` keeps its name by default because source's state tables and event log use it.
- **A delivery driver, not a shape-mode.** Streaming produces no target schema — no
  grain, no tables, no `mode` — so `StreamConfig` is a top-level envelope, a sibling of
  `ExportConfig`, not another `mode` value. Folding it into `ExportConfig` would force
  a schema-shaped two-tier grammar onto an event stream that has no schema to declare.
- **The name is on the declaration.** The dimensional and source modes both put the
  output name on the declaration; streaming follows them: the stream name *is* the
  topic. Routing naming through a template-plus-groups indirection would make the
  author predict a rendered intermediate name to rename one topic; renaming is editing
  `name`.
- **Events are population facts — row-level CDC.** A real connector emits an event
  whenever the row changes, whatever columns the consumer projects; a feed silent
  about changes to unselected columns, or an identity-only feed with no `u` events at
  all, matches no real CDC system. Making the event set payload-independent also makes
  `state-changes` consistent with `membership-events` (whose `join`/`leave` events
  were payload-independent from the start) and aligns streaming's event set with the
  playback seam's selection-invariant row set. The split lives in the fold — a change
  scope and a projection scope — so the single column-order producer rule survives
  verbatim rather than being patched around by engine-side trimming. `json_keys.keep` is
  the one exception, and a deliberate one: a `u` with nothing new in it would tell the
  consumer when a key the stream hides moved.
- **Payload keys are bare because the prefixes are plumbing.** `prop__` / `elem__` /
  `member__` are the reader's disambiguation of a records table's column families; they
  describe how the bundle stores a value, not what the value *is*. A consumer of a CDC
  topic sees a row from an application database, and no such database names a column
  `prop__status`. Shipping the prefixes put engine vocabulary on the wire in the one mode
  that could not rename its way out of it, so the bare name is the default and `rename`
  addresses it.
- **The batch modes' grammars, reused rather than re-invented.** `rename`, `kind_labels`,
  `where`, and `only` / `ignore` all mean in a stream exactly what they mean
  in source, down to the refusals. An author who has written a source config can read a
  stream config, and the shared helpers, the shared predicate authority, and the shared
  selection spine leave no second implementation to drift. A mode adding a selection
  surface adds a *gate* on which columns are addressable, never a second value grammar.
- **The constant gate is what makes a stream's selection well-defined.** A stream replays
  every instant of the tape, so a predicate on a `tracked` column would have to answer
  *as of when* — its value at each event's own time and its current value select different
  records, and either answer makes the event set a function of the horizon. Gating `where`
  to `constant`-class properties makes the question unposable, and is what lets the
  satisfying record set be resolved once, before any stream query runs, and applied uniformly.
  A lifecycle's state is the one changing value with a declared answer, each event's own
  instant, so it has a selector of its own ([`state-selection.md`](state-selection.md)).
- **`kind_label` is feed presentation; `kind_labels` is a kind claim.** The two carry
  different integrity rules because they make different claims. A label in `kind_labels`
  renders as a *value* wherever a member-kind cell ships, so the rendered vocabulary must
  stay injective over the whole kind universe or one rendered name would identify two
  kinds. A per-stream `kind_label` names the domain concept the feed represents, which
  need not be the kind's own name. Two feeds may legitimately
  present as the same concept, so sharing is legal; what remains refused is masquerading as
  a *different* kind, because that string does identify a kind elsewhere in the payload.
- **Scope is declaration-dependent; payload is not.** Narrowing a stream's `u` volume is a
  real authoring need — a security feed wants decision changes, not every attribute touch —
  and the fold already separated change scope from projection. Routing the narrowing
  through change scope keeps the event set a property of the *declaration* while leaving it
  independent of what the stream projects, so the two knobs stay orthogonal and a
  notification-shaped feed (in scope, not projected) and a context-carrying feed (projected,
  not in scope) are both expressible.
- **No disjointness gate across streams.** Source's event log is one numbered log, so two
  sources auditing one item space would corrupt a single sequence and are gated. Streams
  have no such shared artifact: each topic is an independent declared feed, and duplication
  across overlapping streams is declared intent. There is nothing for a disjointness rule
  to protect, so selection may overlap freely.
- **Two declaration models, discriminated.** The kind-shaped and membership-shaped
  declarations are two Pydantic models discriminated on which of `kind` / `membership`
  an entry carries, so a shape-mixing declaration is unrepresentable and each shape's
  required fields stay required — no silent identity-only feed from a forgotten
  `properties` key.
- **The message key follows the election.** A real connector keys on the table's
  primary key — in the masqueraded app database, the app-visible identity, not a
  simulation-internal id. Streaming therefore consumes the cross-mode key-election
  surface rather than pinning `record_id`: the elected surface is the message key, and
  every reference the after-image carries renders in its target's elected surface, so
  a consumer can join a stream against a key-elected source or base export on equal
  values. The compaction property the fixed-`record_id` key provided — one key per
  record lifetime, `d` keys the tombstone — is guaranteed instead by the election
  gates: every electable surface is creation-constant, and one stream's kind elects
  one surface. `record_id` remains the default, so an election-free config renders the
  natural id everywhere.
- **Membership Debezium is insert-only, forced by the owner key.** A membership stream is
  keyed on the owner, and one owner holds many concurrent members — so a `d` keyed on
  the owner would tombstone the whole collection under log compaction, and a `u` keyed
  on the owner would let one member's event overwrite another's. The only shape
  consistent with owner-keying is an append-only event table, whose faithful Debezium
  rendering is insert-only (`op: c`) with the membership op carried as the `event`
  column. Rendering the domain verb into `op` (`op: join`) would emit output no
  connector produces and no standard consumer recognizes, defeating the format's
  purpose — so insert-only is both the canonical choice and the faithful one.
- **Render `ts` in Python, not SQL.** The anchor's SQL projection strips the offset to
  a naive `TIMESTAMP`, which is unrecoverable across a DST fall-back fold; rendering the
  absolute instant in Python and projecting it into the zone keeps the true offset, so
  the timestamp remains faithful to the absolute instant.
- **The JSONL sink is streaming-local.** It consumes a lazily
  merged, `seq`-stamped event iterable rather than a single `SELECT`, and it adds stdout
  as a target class — neither fits the generic writer's `SELECT → typed Arrow read →
  row-count` contract, so JSONL serialization lives with the engine, not in `writers/`.
- **The author declares the Debezium source identity.** The `source.connector` / `name`
  / `db` / `schema` / `version` identity maps to no base value; rather than invent a
  connector identity the exporter requires the author to supply it (Principle #7), so the
  `debezium.source` block is required under `--fmt debezium` with no defaults.
  `schemas_enable` keeps a behavioral default (`true`) because it is a shape toggle, not
  an invented identity.
- **`source_table` is the default `table_identity`.** Canonical Debezium reports the
  *origin* table, so `source_table` — the event's `route_table` leaf — is the faithful
  default. `table_identity` lives in `DebeziumConfig` because the Debezium format is
  its only reader.
- **Debezium `ts_ms` requires an anchor.** Debezium `ts_ms` is epoch-milliseconds by
  definition; with no resolved anchor the only honest timestamp is the raw-nanosecond
  `jsonl` fallback, and emitting that under the name `ts_ms` would misrepresent the
  field. The format is refused up front rather than emit a mislabelled timestamp.
- **A single column-order producer, extended to a single naming producer.** The Debezium
  value schema, the engine's after-image keying, and the fold's SELECT all read column
  order from `resolve_stream_columns`, consulted per stream (see
  [`derivations.md`](derivations.md)). Renaming could have broken that agreement by giving
  the schema builder and the row assembler each their own view of the output names, so the
  resolver returns ordered `OutputEntry` values — each entry naming its source (an
  identity surface rendered through its election relation, or a fold column read
  verbatim) and its resolved output key — and both consumers read the one list: the
  declared schema and the rendered rows stay the same list under the same names
  by construction, and collisions are caught once, centrally, rather than surfacing as a
  schema/row mismatch at delivery.
- **Identity is projected, not property-selected.** The alternative — admitting
  `presentation_id` into a stream's `properties` — reads as the smaller grammar, but
  it reclassifies a column the base format places in the structural block, gives no
  `temporal_class`, and holds outside the value-column population, and which key
  election names as one of three identity surfaces. The reclassification pays for
  itself in exceptions: a "property" that is not `render`-addressable, not in
  `only` / `ignore`, not `where`-addressable, has no temporal class for the
  slice-only rule to read, and duplicates the identity entry when the kind
  elects it. Five carve-outs for one column is the classification being wrong;
  projection needs none of them, because the surface never enters the payload
  namespace.
- **The fold stays complete; publishing layers project.** The row-state-events fold
  has three consumers with three audiences — the streaming engine, the source event
  log, the playback seam. A projection applied in the fold would impose one
  consumer's presentation choice on the other two, so derivation-layer identity is
  complete by definition and each publishing layer projects above the composed
  relation ([`key-election.md`](key-election.md) § Identity publication).
- **Publishing an identity surface earns the gates.** A published identity column
  that is not unique over its kind would be a join trap — and suppression alone would
  let an author re-create one by publishing a surrogate deliberately. Running the
  gates over every published surface means a published identity column either joins
  cleanly or the export refuses; the registry tightening (publishing `presentation_id` requires the claim)
  is the claim-consuming-path posture the election and `declare_keys` already
  share, and the escape — not publishing — costs one line.
- **Elected-only is the stream's absence default.** A stream declares what ships —
  `properties` is required with no default, an absent `rename` means bare keys — so
  an absent `identity` publishes the minimum a topic cannot do without: its key. An
  unelected surrogate riding beside the message key would sit there looking equally
  key-like, the join trap the projection exists to prevent. The playback seam's
  absence default is deliberately the opposite, per its own convention
  ([`playback.md`](playback.md)).
- **No invented bootstrap endpoint.** A bootstrap address is environment-specific; the
  package supplies no default and resolves CLI → config → env, failing loudly when none
  is given (Principle #7) — the same stance anchor and clock resolution take.
- **Single partition, fixed by the ordering guarantee.** Global `seq` order survives
  end-to-end only on a single partition, so partition count is 1 by the ordering
  invariant, not an author knob; replication factor is 1 for the single-broker
  dev/educational target.
- **The key is never schema-wrapped.** Even under `schemas_enable` the message key is
  the bare one-entry key map; a Kafka key message schema is a separate key-channel
  artifact, so the after-image schema never leaks onto the key.
- **The client is an optional, lazily-imported extra.** `confluent-kafka` is needed only
  on the kafka path, so it is an `[kafka]` install extra imported inside the sink — a
  non-kafka install neither carries the dependency nor can defeat the import-time
  boundary.
- **Per-stream cursors merged in Python, not one DuckDB-ordered union.** Each stream
  keeps its own query, column layout and order, and the merge is the stable `heapq.merge`
  on the canonical key, so `seq` is identical by construction: stream names are unique,
  so no two streams' rows tie on the merge key, and within a stream the merge keeps the
  stream's own order. A single union would need one row shape for streams of different
  widths, a per-stream ordinal for within-stream ties and a rewritten membership
  tie-break — new mechanism at every point where `seq` could drift — and DuckDB would hold
  the same sorted data either way.
- **The order is stated where the rows leave.** An order inside the fold survives a
  wrapping projection (the render elections, the semi-join) only by DuckDB's
  implementation, not by its contract. Stating it at the outermost `SELECT` makes it the
  query's own guarantee, and building the fold unordered keeps that one sort.
- **One sort and a narrow key are what let a stream spill.** Every live stream's sort is
  resident while the streams merge, so the per-stream sort is the engine's memory. A
  probe on security-logs' `init` proposal (THP `always`, before the memory limit)
  measured it: an engine that kept the fold's own sort under the outer one and always
  carried the after-image tail — for `host`, 3 integers and 36 `VARCHAR` casts per row —
  peaked at 5.29 GB against 3.90 GB for the whole-result engine, and could not finish
  under a 1 GB DuckDB limit; one sort on the three-column key finished in 2.30 GB under
  that limit. Batching bounds Python; one narrow sort plus the memory limit bounds
  DuckDB. The tail is kept where a records row repeats because determinism is an
  invariant, and there it costs a comparison only on a tie.
- **Selection is a semi-join, as in source.** A materialized satisfying-id set would be
  one Python set per selected stream sized by the kind's records (438,499 for
  security-logs' `engine__decision`). Composing the selection-spine relation into the
  stream's query removes it, puts streaming on the composition source already uses, lets
  the stream's own `ORDER BY` see only survivors, and leaves the eager pass reading no
  row — so a stream head opens on the sidecar alone. Semi-join semantics remove rows and
  never multiply them, whatever a corrupted spine repeats.
- **Identity indexes are held whole.** An identity index holds one entry per record of a kind
  published or translated off `record_id`: it scales with records, not events, and only
  an election other than `record_id` builds it. The real-emit measurements ran under
  `init`'s `keys` proposal, which elects `record_index` for every kind, so their peaks
  include every index.
- **`where` keys are base column names.** Source and dimensional key their predicates by
  base column names, and that is what tells an author property named `origin` — which
  the author name grammar allows — apart from the contract's `origin` column; a bare-key
  scheme would need a precedence rule leaving one of the two unreachable. One spelling
  across the three modes carries a predicate between configs, and a membership stream's
  element and member keys carry their own prefixes, so no owner-versus-element precedence
  has to be stated.
- **The any-kind pair, not the id alone.** An id that can name several kinds is not
  joinable without its kind: on nhs, `engine__booking.supply` names a cancer clinic, an
  operating list or an outpatient clinic. The pair is the idiom source's state tables
  and streaming's member pairs already publish, and per-row translation is the rule
  member fields already follow.
- **Engine-written columns are payload because a stream is a table's change feed.** A
  record's lifecycle state is its application table's status column, as source's state
  tables and event log treat it. Dimensional leaves lifecycle columns off its dimension
  stubs because each change would version the dimension, and its journey facts carry
  them instead; a stream has no such sibling. A stream's event set does not depend on
  its payload, so leaving the columns out of `properties` while the default change scope
  audits them would emit `u` events whose after-image shows no change, and leaving them
  out of both would need `init` to propose `ignore` — author intent `init` never proposes.
- **The creation instant is a field of its own.** `properties` holds bare author names, and an author may
  have a property called `created_sim_time`, so listing the column there would leave one of the two
  unreachable; `origin` stays out of `properties` for the same reason (below). `rename` relabels what is published and never adds a
  column. The field's value is the name because the column has no default worth inventing: what a
  creation means (placed, packed, opened) is the author's to say.
- **`ts` does not stand in for it.** Under a `state` a record's later `c` events are returns, and a
  consumer that joins at a seek never sees the first one.
- **`updated_at` is not offered.** On a `c` or a `u` it would repeat `ts`. Source's column counts a write
  to any tracked property, and a stream with `only` or `ignore` has no event for the writes it leaves
  out, so the feed's last value would be older than the table's. On an `r` it is not the event's instant
  at all. A sink that wants the column takes `ts`, and then it means the last change the topic carries.
- **Provenance selects a feed; it does not ride every event.** A stream's after-image is
  the record's property state. `where: {origin: …}` gives one topic per origin; publishing
  `origin` / `origin_number` on every event would need a second addressing form in
  `properties` that clashes with an author property named `origin`.
- **A membership stream's name is the author's.** Kind names are distinct by construction,
  so every records kind can be an active stream under its own name. A collection has no
  such name: `<K>_<p>` splices a kind and a property into one underscore-ambiguous string
  no author chose. A placeholder the loader refuses keeps naming an explicit step.
- **The Debezium source identity is shown, not proposed.** Nothing in an emit says which
  database a consumer believes it reads, so `init` cannot fill `debezium.source` without
  inventing it (Principle #7), and a forge default identity would put an invented
  connector on every wire. The commented skeleton teaches the block's shape and required
  keys, where a prose hint would name keys without their nesting.
- **The file sink writes as it goes.** A sink that buffers the rendered tape holds it whole
  however the engine reads: a Debezium run of the security-logs proposal is 6.2 GB of
  output. The paced path's per-topic handles already wrote line by line, so the unpaced
  path writes through them and skips only the flush.

## Forward constraints

None open. The join-order item (a membership feed ordered same-instant events by field
values and published no `join_index`) retired with the owner's join-order ruling (forge
decision sheet, S2; sprint small-builds): streaming's membership events and source's
event log both publish `join_index` and order a same-owner, same-instant tie by it. The
queue-state export (stage 5) stays deferred until a world has priority waits.

## Boundaries

What the streaming exporter deliberately does not own:

- **Queue-state projection.** `membership-events` streams the raw `join`/`leave` interval
  boundaries faithfully; it does not derive wait time, FIFO/priority position, or any
  queue-state aggregate. That projection is a separate (queue-state) concern, not a streaming
  content type.
- **Cross-stream topic merging.** Two streams cannot share a name; a combined feed is
  declared as one stream. There is no post-declaration regrouping surface.
- **The message key stays single.** A topic's key is the one-entry map of the
  elected surface. Publishing several identity surfaces widens the after-image,
  never the key.
- **The `identity` grammar reaches only layers whose identity columns are not
  author-declared.** The unifying rule is that identity columns are never
  auto-projected — every publishing surface states what it publishes. Source states
  it through each declared table's `columns` list and its identity-column rename
  key; dimensional through author-declared dim columns — both already per-column
  and author-owned, so a second grammar saying the same thing would be a
  regression, not a unification. `identity` exists for the streaming after-image
  and the playback seam's tier-1 maps. Base is the one deliberate exception —
  its standalone surrogate ships auto-projected beside the re-derived key columns
  ([`base.md`](base.md) § Boundaries).
- **The three surface names are outside the payload namespace.** A producer payload
  property named `record_id`, `record_index`, or `presentation_id` is unaddressable
  on a stream (§ Identity projection) — on the wire an identity name means
  identity.
- **The other lifecycle columns.** `deactivated_at` and `active` are not payload: a `d` says both, its
  `ts` being the deactivation instant, and every other event is of an active record. Under a `state` a
  `d` can also mean the record left the selection, and the event does not say which of the two it was.
- **Reordering.** `rename` relabels; it never reorders. After-image order is the single
  column-order producer's, and no author surface moves a column within it.
- **Row selection over changing values other than a lifecycle's state.** `where` reaches
  creation-constant records columns and a membership row's own columns. A tracked author
  enum does not split a stream: it has no registry and no as-of qualifier, and the gate
  refuses it rather than picking an instant. A lifecycle's state does, through `state`.
- **`state` on a membership stream.** A membership row has no lifecycle, and selecting by
  its owner's state would need `join` and `leave` events at instants no binding changed.
- **Provenance on the wire.** A stream publishes neither `origin` nor `origin_number`
  (§ Rationale; [`origin-columns.md`](origin-columns.md)). A membership row's `join_index` is published, always (§ Membership-events
  content).
- **Structural temporal elections and `date_parse`.** A stream `render:` map
  carries the typed value elections — `decimal`, `json_keys`, `duration`, `bool_parse` and the
  payload `instant`
  ([`value-rendering-elections.md`](value-rendering-elections.md) § Streaming
  attach). The bare structural shorthand attaches only to the record's creation
  instant, the one structural instant a payload can carry; the event's own is
  `ts`'s separate contract. `date_parse` does not attach: a producer string
  rides the wire as-is ([`temporal-elections.md`](temporal-elections.md)
  § Boundaries).
- **Nested values as JSON.** A `LIST` or a `STRUCT` goes out as DuckDB's text of it: a JSON
  array would need a type rule per element and a schema for each.
- **Member-kind / per-field partitioning of memberships.** A membership stream feeds
  from one `(owner_kind, property)` table; the per-row member kind is a payload column
  (`member__<f>__kind`), not a declarable feed axis — one table may reference several
  member kinds, so there is no single stable per-relation member kind to declare on.
- **The Debezium key message and the null-value tombstone.** Each event becomes a
  single message carrying the **value** only. The Debezium key message and the
  post-delete null-value compaction tombstone are separate key-channel artifacts the
  sink does not emit; a delete is the format's normal delete value (a `null`-after JSONL
  object, or the Debezium `d` value). Keying every op on the record's creation-constant
  elected surface already lets a log-compacted topic collapse a record's `c`/`u`/`d`.
- **Avro, Schema Registry, and a key schema.** Message values are JSON (optionally with
  the embedded Debezium Connect schema); there is no Avro encoding, no Confluent Schema
  Registry integration, and the message key is never schema-wrapped.
- **Multi-partition and multi-broker topics.** Topics are single-partition,
  replication-factor-1 — the global-`seq` ordering guarantee and the single-broker target
  fix both. Partition count and replication are not author knobs, and multi-broker
  replication is out of scope.
- **Pacing.** The pacer is its own post-merge timing surface, not the driver's. The
  driver wraps the event stream through it and selects per-line-flushed delivery only
  when a realtime clock resolves; the scheduling, clock resolution, and paced-sink
  contract live in [`streaming-pacing.md`](streaming-pacing.md). Absent a clock the
  driver delivers unpaced, exactly as the default.
- **Time bounds and mid-tape join live at the seam, not the verb.** Bounded replay
  and snapshot-then-stream seek are library-call arguments on the playback seam's
  stream head ([`stream-playback.md`](stream-playback.md)); `StreamConfig` carries no
  horizon field, and a `stream` run emits the whole stream in one invocation. The
  `--from` / `--to` / `--next` window machinery (see
  [`incremental.md`](incremental.md)) is not wired into `stream`.
- **Before-images.** The stream is after-only CDC: a record's terminal state is
  delivered by the preceding `c`/`u`, and no full before-image is reconstructed. The
  JSONL `d` is a `null`-after tombstone; the Debezium `d` carries only the elected key
  map as its before-image — the one image producible without state reconstruction —
  never a full before-row.
- **Branch reshaping.** It streams the emit's sole branch and refuses more than one.
  Branch selection and per-branch streams are parked — the sanitised subset mandates one
  branch.

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | The rule for a column of any declared type: the cast, an unreadable `history` value, and the zone a zoned value prints in |
| [`key-election.md`](key-election.md) | The cross-mode election surface streaming consumes — the `keys` grammar, resolution gates, identity join relations, uniqueness guard, the streaming render sites (§ Rendering: streaming), and the derivation/publication identity layer split (§ Identity publication) |
| [`../migrations/stream-values-entity-and-lengths.md`](../migrations/stream-values-entity-and-lengths.md) | What a consumer changes to read typed values and `entity` |
| [`streaming-pacing.md`](streaming-pacing.md) | The realtime-pacing surface this driver composes — clock resolution (config × CLI), the drift-free release schedule, paced per-line-flush delivery, and the clock validation rules |
| [`derivations.md`](derivations.md) | The row-state-events fold (`state-changes` — including the change-scope / projection two-scope contract) and the membership-events fold (`membership-events`) this driver composes — `c`/`u`/`d` and `join`/`leave` generation, op classification, after-image reconstruction, and per-source order; the source of the shared `require_single_branch` guard |
| [`playback.md`](playback.md) | The seam that owns the canonical total order and the global-`seq` definition this stream conforms to |
| [`stream-playback.md`](stream-playback.md) | The stream-shaped head and per-event render surface the delivery driver consumes — bounds, seek and the `r` op, per-event schema resolution, and the driver-adds-no-bytes contract |
| [`selection-spine.md`](selection-spine.md) | The value check, and the mode-neutral parent-lookup relation a stream's `where` resolves through |
| [`row-predicates.md`](row-predicates.md) | The predicate value grammar, the side each `where` key reads, and the one rendering authority streaming compiles through |
| [`state-selection.md`](state-selection.md) | What a `state` stream carries: enter, exit, and its agreement with the source table of the same split |
| [`notices.md`](notices.md) | The channel the `column-absent-from-corrupted-bundle`, `elected-key-duplicate`, `json-key-unseen` and `stream-value-sent-as-text` notices flow through, and the required-sink posture `iter_stream_events` follows |
| [`slice-only.md`](slice-only.md) | The export-wide `slice_only` policy — streaming's refuse-only posture over every author-named surface, and the class-level event-set vacuity |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The per-stream `render:` map's value elections (`decimal` / `json_keys` / `duration` / `bool_parse` / payload `instant`) and their application to after-images |
| [`json-keys.md`](json-keys.md) | What a JSON property published by key shows, and why a write to a left-out key is no `u` |
| [`anchor.md`](anchor.md) | The `EffectiveAnchor` resolution surface — origin/zone precedence, `rebase` + CLI flags; the absolute instant `ts` renders from |
| [`reader.md`](reader.md) | The `Emit` / `Sidecar` surface this reads through — the batched read surface every stream reads through, the DuckDB memory limit and spill directory, the membership locator and reference fields, the records spine, current values, per-column temporal classes, and the `history_tracked` flag |
| [`corrupters.md`](corrupters.md) | The marked bundle (§ The marked bundle) the best-effort rule reads |
| [`streaming-mixer.md`](streaming-mixer.md) | The mixer, which pulls the engine's merged iterator only as far as its release frontier |
| [`config-docstrings.md`](config-docstrings.md) | The three-channel docstring convention the `StreamConfig` models follow |
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | The `StreamConfig` / `StreamDeclaration` grammar these semantics bind |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary |
