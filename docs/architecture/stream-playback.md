# Stream Playback

The playback seam's stream-shaped head and per-event render surface. A
`StreamConfig`-bound sibling of the shaped tier replays an emit as the
streaming exporter's ordered `StreamEvent` feed — bounded (`events`),
mid-tape joinable (`seek`: Debezium snapshot-then-stream), topic-enumerable
(`topics`) — and a render resolved once per `(emit, config, fmt, anchor)`
(`StreamRender`) turns one `StreamEvent` into its message-body bytes, key
bytes, Kafka record timestamp, and embedded value schema with no driver and
no sink. It is the seam's first byte-producing contract, and the
`fabulexa-forge stream` delivery driver is its one mode-side consumer — the
seam owns a verb through it. Bounds, seek position, and format are
library-call arguments: `StreamConfig` carries no field for them, and the
CLI verb is whole-tape.

**Source:** [`playback/stream.py`](../../src/fabulexa_forge/playback/stream.py),
[`playback/stream_render.py`](../../src/fabulexa_forge/playback/stream_render.py);
the bounded and snapshot iterators live in the streaming engine
([`exporters/streaming/engine.py`](../../src/fabulexa_forge/exporters/streaming/engine.py)).
Tests: [`tests/playback/test_stream_head.py`](../../tests/playback/test_stream_head.py),
[`test_stream_seek.py`](../../tests/playback/test_stream_seek.py),
[`test_stream_render.py`](../../tests/playback/test_stream_render.py).
Public API: [`playback/__init__.py`](../../src/fabulexa_forge/playback/__init__.py).

## Boundary

- **Inputs.** An open `Emit`, a validated `StreamConfig` (either content
  type), a resolved `EffectiveAnchor | None`, and a required `NoticeSink` —
  the shaped tier's open shape. `resolve_stream_render` additionally takes
  the format (`jsonl` / `debezium`). The head and render are independently
  openable; a caller composing both passes one sink and one anchor to both.
- **Outputs.** Lazy `Iterator[StreamEvent]` answers and the declared topic
  tuple from the head; unframed body bytes, key bytes, epoch-ms integers,
  and Connect value-schema dicts from the render.
- **Layer direction.** A tier-2 sibling of `shaped.py`: imports `config` and
  the streaming exporter's **pure** compile/render surfaces only (`engine`'s
  `resolve_streams` / `iter_resolved_stream_events` /
  `iter_resolved_snapshot_events` / `build_topic_set`, plus `jsonl`,
  `debezium`, `encoding`, `presentation`, `routing`) — never the driver, the
  Kafka sink, or the pacer. In the reverse direction the delivery driver
  (`stream_export`) is the **one sanctioned mode-side consumer** of the head
  and render surface; no mode's compile/render surface imports the seam. The
  graph is acyclic at module granularity.
- **Non-inputs.** Nothing here paces, buffers, pushes, connects to a sink,
  or reads a clock (the seam's boundary razor). Sink selection, framing,
  pacing composition, the Kafka topic lifecycle, and `StreamOutcome`
  accounting are driver concerns ([`streaming.md`](streaming.md)).

## Semantics

### Typed events

A `StreamEvent`'s `after` values and its `key_value` are typed as the wire is
([`streaming.md`](streaming.md) § Values on the wire). A caller that reads events without
rendering them meets:

| Python value | For |
|---|---|
| `int` | an integer column of up to 64 signed bits, `record_index`, `join_index`, an integer `presentation_id`, a `duration` |
| `float` | a finite `FLOAT` or `DOUBLE` |
| `bool` | a `BOOLEAN`, a `bool_parse` |
| `ExactNumber` | a `DECIMAL`, a `decimal` election: its `text` holds the digits (`"1.50"`) |
| `str` | everything else: text, an instant in the form `ts` has, a wider integer, `"NaN"` and the infinities, and any value its field's type cannot carry |
| `None` | NULL |

So a field typed as a number can hold a `str` on a corrupted bundle, and a caller that adds
up a column tests for it. `value_schema_for(event)` gives the field's declared type, not the
value's. A seek's `r`, a closing `r` and a whole-tape play give one state the same typed
values. `StreamEvent.kind` holds the value the JSONL envelope publishes under `entity`.

### Bounds

`events(start, end)` follows the seam's one event-time line: half-open over
integer ns, `start ≤ event_sim_time < end`, either bound `None` for
unbounded. `events(None, None)` is the whole tape — byte-identical to the
verb's whole-tape run.

Bounding is **pure row selection over the merged in-scope event set** — the
seam's established restriction mechanism: every surviving event is
byte-identical (op, `ts`, after-image, key, topic, `route_table`, *and*
`seq`) to its whole-tape self. Bounds select events; they never recompute
them. Reading stops at the first event at or past `end`: a bounded answer
reads no row beyond it and releases its cursors there
([`streaming.md`](streaming.md) § Bounded reading).

| Condition | Result |
|---|---|
| `events(T, T)` | Empty iterator |
| `start > end`, or a negative bound | `PlaybackError` (caller-contract violation, never a data condition) |
| A pull forge cannot answer (a failed statement, a data guard) | `PlaybackRefused`, chained from the reader's or exporters' error |
| Bound beyond the tape's last event | Exhaustion — total, no range check |
| Declared stream with zero in-window events | Yields nothing; `topics()` still lists it (declared intent drives topic existence) |

### Entry-point-invariant `seq`

`seq` is the event's 1-based position in the canonical total order over the
**whole in-scope stream** — a pure function of `(tape, config)`, never of
where the head entered. A head opened at a lower bound numbers its first
event `1 + N`, where `N` counts in-scope events strictly before the bound in
canonical order — a deterministic count, not a replay. Bounded and unbounded
heads agree; `seek(T, end)` then iterate matches a full play byte-for-byte
over `[T + 1, end)`.

The count is well-defined under the one order-totality caveat the stream
carries ([`streaming.md`](streaming.md) § Cross-stream merge): on a conformant
emit a membership stream's key is total — `(record_id, join_index)` is the
row's key, so one owner's same-instant joins count in the engine's join order —
and byte-identical membership events (a corrupted emit's repeated `join_index`)
tie the canonical key, but they are counted by multiplicity and differ only in
`seq`, so the emitted byte stream is unaffected by which physical row sorts first.

### Seek

`seek(T, end)` = an initial-state phase at T, then `events(T + 1, end)`.
Position T is inclusive: the phase represents "every event with
`event_sim_time ≤ T` applied," and the live phase resumes at the next
instant, so no event is duplicated or lost across the boundary. `end` is
the live phase's exclusive upper bound under the seam's one half-open
convention — `None` for the tape's end, `T + 1` for the initial-state phase
alone (an empty live phase) — and must exceed T.

**`state-changes` content — the `r` phase.** For each declared stream, one
`r` (read) event per record in the stream's scoped row set that is **live at
T**: `created_sim_time ≤ T` and not deactivated at any instant `≤ T`. This
is compacted-topic semantics: a record whose `d` already passed had its key
retired, and a mid-tape joiner of a log-compacted topic never sees dropped
keys. Each `r` carries `op = "r"`, `event_sim_time = T`, `ts` rendered as on
every event, the record's identity/key/routing fields as on every event of
that record and stream, and:

- `seq = N` — the count of in-scope events with `event_sim_time ≤ T`: the
  stream position the snapshot represents, shared by every `r` of the phase
  (`0` when the phase precedes every event); the live phase begins at
  `N + 1`. A seek `r` sits outside the 1-based total-order numbering. `N` is
  counted by the engine's bounded iterator to `T + 1`, whose cursors are
  released before the first snapshot row is read. That iterator reconciles
  as the whole tape does, so for `T ≥ slice_at` `N` counts the stream's
  closing `r` events at `slice_at` ([`streaming.md`](streaming.md) § Per-stream
  folds and after-images).
- `after` — the record's full published after-image reconstructed at T:
  identity entries per the stream's identity projection, then the record's creation
  instant when the stream names it ([`streaming.md`](streaming.md) § The record's creation
  instant), then the declared `properties` — the same naming authority, renames, vocabulary, `render`
  elections, any-kind pairs and wire types as a `c`/`u`
  after-image, so an `r` image equals a `c`/`u` image of the same state.
  Reconstruction invokes the state fold over the kind's full tracked +
  constant property set and projects afterwards (the seam's normative
  invocation rule). For `T ≥ slice_at` the state fold reads every value
  column from the row's records cells, tracked columns included, so a seek
  past the tape's end shows the cell a closing `r` carries; before it,
  tracked values are their `history` as-of values
  ([`derivations.md`](derivations.md) § The state-at derivation).

Each covering stream's phase is one query, in stream-name order: the state-at
relation at horizon `T + 1`, built unordered, wrapped by the stream's render
elections exactly as the live fold is, filtered in SQL to the rows active at
T, to the stream's selection semi-joins and, under a `state`, to the records selected at
T, ordered by `record_id`, and read
in batches. DuckDB compares `VARCHAR` bytewise and UTF-8 byte order is
code-point order, so this is the order of the record id strings. For a kind
whose records table repeats a `record_id` (a corrupted emit), the order
continues by the creation instant when the stream names it, then by each after-image
column as `VARCHAR`, `NULLS FIRST` — the live phase's tail — so repeated `r` events order deterministically.

Phase ordering is the canonical order restricted to one instant and one
class: `(stream_name ASC, record_id ASC)` — deterministic, merge-compatible,
and per covering stream (an overlapping-streams record snapshots once per
covering stream, the multiplicity rule).

Change scope does **not** govern the `r` set or image: `only` / `ignore`
narrow *change* (`u`) membership; the `r` phase publishes *state*, which is
projection-scoped only. A record whose every post-creation change was
ignored is still live and still snapshots with its state at T.

| Condition (state-changes seek) | Result |
|---|---|
| Record created at exactly T, no `d` ≤ T | In the `r` phase; its `c` (time ≤ T) is not replayed |
| Record with `c` and `d` both ≤ T | Absent entirely — key retired (compaction semantics) |
| Record created after T | Arrives via its `c` in the live phase |
| `u` at exactly T | Folded into the `r` after-image; not replayed |
| Coincident `u` and `d` at exactly T | The `d` ≤ T retires the record — absent from the phase |
| No record live at T | Empty phase, then the live stream |
| Row outside the stream's `where` scope | Absent, as everywhere |
| Stream with a `state`: record whose state is admitted at T | In the `r` phase with its image at T; the live phase continues with its classified events, an exit's `d` included |
| Stream with a `state`: record not admitted at T, whatever it held before | Absent; it arrives via its enter `c` when it next enters |

**`membership-events` content — no snapshot phase.** A membership event's
payload is streaming's own ([`streaming.md`](streaming.md) § Membership-events
content): the owner identity entries, `join_index` (a number, always
published, renameable), then the selected fields; the stream-shaped render's
Debezium value schema declares `join_index` as an `int64` field at that position.
`seek(T, end)` is `events(T + 1, end)` with an empty initial phase. The content is an
owner-keyed append-only *fact log* — there is no per-key upsert state for a
snapshot to seed, and a connector snapshot over an outbox table replays
historical rows, which in this shape is a bounded replay the caller can
already express (`events(None, T + 1)`, then the live phase). Containment
*state* at T is a different answer shape, owned by the primitive tier's
membership snapshot ([`playback.md`](playback.md) § Snapshot). The two
content types are behaviorally distinct at seek exactly as they are at
delivery (upsert log vs fact log).

**One verb, both shapes.** `seek` is the head's one composed answer —
Debezium snapshot-then-stream — and the `end` bound is how a caller
addresses its parts: `seek(T, T + 1)` is the stream-shaped snapshot alone,
`seek(T, E)` snapshot-then-bounded-window, `seek(T)` snapshot-then-tape's-end.
There is no separate snapshot verb; the bounded live phase subsumes it.

**The seek-state equivalence (the testable headline).** For any consumer
folding the `state-changes` stream as an upsert log keyed by the elected key
(insert on `c`/`r`, upsert on `u`, retire on `d`): the folded state after
`seek(T, end)` equals the folded state after `events(None, end)`, for every
T and every `end` (the full play when `end` is `None`), on a stream with a `state`
included: the selection at T is read where the state fold reads, from `history` before
`slice_at` and from the records cells at or past it, as the closing `r` classifies
([`state-selection.md`](state-selection.md)). Byte equality holds
over `[T + 1, end)`; the prefix is state-equivalent, not byte-equivalent,
by design. A head bounded past `slice_at` includes the closing `r` events,
and a consumer folds a closing `r` as it folds a seek's (an upsert). The
equivalence is **conditional** exactly as the seam's consistency algebra it
is built on is ([`playback.md`](playback.md) § One event-time line,
inclusive T): a condition the defect manifest declares (an inverted
interval, a duplicated row, a `history` row past `slice_at`, a retyped
history-tracked column) breaks it on the rows the manifest names — the
manifest is the answer key, not a seam defect — while records-cell and
`history` defects do not, because the closing `r` reconciles them.

### The render surface

A render is resolved once per `(emit, config, fmt, anchor)` and is
thereafter a pure per-event function:

- **`render_bytes(event)`** — the message body: the UTF-8 encoding of the
  pinned compact JSON (`encode_pinned` settings) of the format's rendered
  object. In JSONL the config's `envelope` block names or drops the entity field; the
  render resolves it once for the run. **No framing**: line sinks append their one `\n`; the Kafka sink
  uses the bytes verbatim as the message value. One event yields one body
  byte sequence regardless of sink.
- **`render_key_bytes(event)`** — the UTF-8 pinned encoding of the one-entry
  elected key map `{key_column: key_value}` (the Kafka message key), the value in
  its surface's type: `{"record_id":"g0"}`, `{"record_index":0}`.
- **`timestamp_ms(event)`** — the Kafka record timestamp: the rebased event
  instant in epoch milliseconds under the render's anchor, per the
  integer-truncation rule ([`streaming.md`](streaming.md) § The Debezium
  format) — exposed so a producing adapter never re-derives the epoch frame.
  Available only on a render resolved with an anchor: on an anchorless
  (`jsonl`) render the call raises `ExportError` under the render surface's
  **own** anchor-requirement rule — the other anchor requirements are
  sink-scoped (the Kafka sink's) and format-scoped (the Debezium format's),
  and neither covers a sink-free anchorless render. An epoch instant without
  a declared calendar would be an invented value.
- **`value_schema_for(event)`** — the value schema this event's rendered
  message embeds, each after-image field under its column's Connect type, resolved from the event's own
  **`(topic, table-identity value)`** pair: the stream name under
  `table_identity: topic` (the pair degenerates to `(name, name)`) and the
  `route_table` leaf under `source_table`. The topic component is
  load-bearing: overlapping streams over one kind are legal with distinct
  `properties`, so under `source_table` identity one leaf carries a
  differently-fielded schema per covering stream — the leaf alone is not a
  schema identity. Each message embeds its own stream's schema. `None` when
  `fmt = jsonl` or schemas are disabled. Total over the head's events, so no
  unknown-key ask exists.
- **`value_schemas()`** — the one run-level accessor: the declared-domain
  schema map itself, a read-only mapping keyed by the same
  `(topic, table-identity value)` pair, so a registry-registering adapter
  pre-registers what the messages will embed before the first event is
  pulled. Insertion order is stream declaration order, one entry per
  stream, so the enumeration is deterministic. Under `source_table` one
  leaf may recur under several topics: the key is the pair, never the leaf
  alone. Every event's `value_schema_for` answer is the enumerated entry
  under its own key. Empty when `fmt = jsonl` or schemas are disabled (no
  message embeds one).

Resolution is **self-vetting**: it runs streaming's eager business-rule pass
exactly as `open_stream_playback` does — the per-stream naming/schema state
it builds presupposes that pass's resolutions — raising the pass's own gate
identities and emitting the pass's notices through the required
`NoticeSink`, so a render resolves with no head open. A caller composing
head and render pays the eager pass twice and receives the same notices from
each; `stream` and `mixer` deliver the head's and drop the render's (`stream`
first asserts the render's are a subset of the head's), so each notice
reaches the author once. Neither pass reads an emit row. On top of
the pass, resolution enforces the format's business rules at resolve time
under their existing error identities: `debezium` with no resolved anchor is
refused (the `ts_ms` epoch-milliseconds rule); `debezium` with no `debezium`
block is refused (no invented mapping values — the block carries the source
identity). `jsonl` resolves with or without an anchor.

**One run, one anchor.** The render's `anchor` is the same resolved anchor
the head was opened with — the verb threads one; a caller composing head and
render passes one. The seam does not compare them: a mismatched pair is a
caller error whose only symptom is incoherent timestamps (`ts` renders under
the head's anchor; `ts_ms` and `timestamp_ms` under the render's).

### Rendering `r`

Both formats render the snapshot-read op, which reaches a renderer from two
places: a seek's `r` phase, and the closing `r` a whole-tape (or bounded) play
carries at `slice_at` for each live records row whose cells disagree with its
`history` ([`streaming.md`](streaming.md) § Per-stream folds and after-images).
One renderer serves both; a consumer treats an `r` anywhere in the stream as a
snapshot read of that record.

| Format | `r` rendering |
|---|---|
| `jsonl` | `{seq, op: "r", ts, entity, key, after}` — the standard object with the full after-image |
| `debezium` | Envelope `op: "r"`, `before: null`, `after`: the full after-image; `source.snapshot: "true"` (every other op renders `"false"`). `source.lsn` is the event's `seq` and `sequence` is `"[null,\"<seq>\"]"`. A closing `r` has an ordinary `seq`, unique per message. A seek `r`'s `seq` is the shared snapshot position `N`, so every `r` of one seek phase repeats one `lsn`, deliberately: snapshot reads share one source position, the one place `lsn` is not unique per message. Every other `source` field derives as on any op. Canonical Debezium snapshot-read semantics. Declared deviation: no `"last"` marker on the final snapshot record — every `r` renders `snapshot: "true"` (one fewer stateful special case; the phase boundary is observable as the op change) |

A closing `r` in JSONL, over a record whose last `history` value of `qty` is unreadable:

```json
{"seq":9,"op":"r","ts":"2024-01-21T00:00:00+00:00","entity":"gadget","key":{"record_id":"g0"},"after":{"record_id":"g0","qty":15,"price":1.75,"ok":false}}
```

A whole-tape `r` and a seek `r` at `slice_at` over the same row render
byte-for-byte equal in both formats (the format tests pin it).

### Open-time behavior and errors

Open runs streaming's existing eager pass — the per-stream resolvability,
vocabulary, naming, selection, change-scope, and election gates, the
open anchor threaded in for the payload-`instant` render gate
(`TemporalRenderRequiresAnchor` on an anchorless `instant` entry, and the
session-zone pin when one is declared) — before any
event materializes, raising the pass's own error identities
(`ExportError` and its election/streaming subclasses, plus the reader-domain
`TemporalClassUnavailableError` the pass's `slice_only` check propagates).
The single-branch guard applies. Seam contract violations — negative bounds,
`start > end`, a negative `seek` position, a `seek` end at or before its
position — raise `PlaybackError`.

Open is **sidecar-only**, like tier 1's open: the eager pass resolves each
stream's `where` to its selection SQL, checks its `state`, and reads no row, so every rule
violation and every eager-pass notice still arrives at open, and no statement runs
against `run.duckdb`. A database error in a selection's read surfaces at
the first pull of an answer instead. Opening replays nothing: no answer
computes until an iterator is pulled. Each outstanding lazy answer holds its
own cursors on the emit's database, so outstanding answers — of one head or
of two heads over one emit — pull independently and never contend; their
memory adds up only while each is live.

The identity pre-pass ([`streaming.md`](streaming.md) § Message key) reads
rows, so it runs at the first pull of any answer, not at open, and once per
head: the head memoizes it, so a seek's two phases and later asks share one
index and deliver its `elected-key-duplicate`, `json-key-unseen` and
`stream-value-sent-as-text` notices once; the last counts events over the whole tape, whatever
the ask's bounds. On an unmarked
bundle its `ElectedKeyDuplicate`, `DurationNotWhole` or `BoolTextUnmatched` refuses that first pull (`PlaybackRefused`, chained
from it; [`playback.md`](playback.md) § Edge and error semantics), before any event
is yielded.

Permissive totality is inherited: semantic defects flow through verbatim; a
corrupted tape plays identically to an intact one, and seek and replay disagree
exactly where the defect manifest declares one of the consistency algebra's
conditions ([`playback.md`](playback.md) § One event-time line, inclusive T).

### The delivery driver

`stream_export` consumes `events(None, None)` and the render surface —
opening the head and resolving the render over one
`(emit, config, anchor, notice_sink)`, an accepted double run of the eager
pass. The driver owns sink selection and framing, pacing composition, the
declared-but-empty-topic guarantee (empty files, pre-created empty Kafka
topics, zero counts), and `StreamOutcome`. The driver adds no bytes: every
message's body, key, and record timestamp are the render's.

## Invariants

1. **Entry-point-invariant stream `seq`.** Every replayed event's `seq` is a
   pure function of `(tape, config)`; bounded, unbounded, and seek heads
   agree on every event they share. A seek's `r` event sits outside the
   1-based total-order numbering: its `seq` is the snapshot position `N`, a
   function of `(tape, config, T)`. A closing `r` at `slice_at` is an
   ordinary event in that numbering.
2. **Bounds select, never recompute.** Every bounded answer's events are
   byte-identical to their whole-tape selves.
3. **Seek-state equivalence.** The upsert-log fold of `seek(T, end)` equals
   the fold of `events(None, end)`, every T and end (state-changes content) —
   conditional exactly as the seam's consistency algebra: where the defect
   manifest declares one of its conditions the two disagree on the rows it
   names; records-cell and `history` defects leave it holding through the
   closing `r`.
4. **Render purity and sink-independence.** `render_bytes` is a pure
   function of `(event, resolved render)` (`render_key_bytes` and
   `timestamp_ms` likewise); one event yields one body byte sequence and one
   record timestamp regardless of sink.
5. **The driver adds no bytes.** The verb's per-message bytes, key bytes,
   and record timestamps are exactly the render's; the driver contributes
   sink selection, framing, pacing, and the empty-topic guarantee only.
6. **Inherited.** Pull-only (open reads the sidecar only; nothing computes
   until pulled), bounded (no answer holds a tape, and a bounded answer reads
   no row past its `end`), deterministic (corrupted tapes included, repeated
   events ordered by the stream's tail),
   permissive totality, one event-time line, version-gated input,
   sidecar-driven schema discovery, single-branch guard, no producer
   dependency. Layer direction as § Boundary.

## Validation Rules

No config models — bounds, seek position, and format are plain typed
arguments. All checks are open-, resolve-, or call-time business rules:

| Rule | Checks | Error |
|---|---|---|
| Open gates | The streaming eager pass: resolvability, vocabulary, naming, selection, change scope, elections; single-branch | The pass's `ExportError` / election identities (plus the reader-domain `TemporalClassUnavailableError`), at `open_stream_playback` |
| Bound validity | `start ≤ end`, both non-negative when given; `seek` position non-negative and its `end`, when given, greater than the position | `PlaybackError` (seam contract) |
| Render self-vetting | `resolve_stream_render` runs the eager pass verbatim, head or no head | The same identities, at `resolve_stream_render` |
| A selection's database read | A `where` selection's spine runs inside the stream's query | `PlaybackRefused`, chained from the reader's `RunDatabaseError`, from the first pull of an answer, never at open |
| Debezium anchor | `fmt='debezium'` requires a resolved anchor | The format's `ExportError` identity, at `resolve_stream_render` |
| Debezium block | `fmt='debezium'` requires the `debezium` block (the source identity) | The format's `ExportError` identity, at `resolve_stream_render` |
| Timestamp anchor | `timestamp_ms` requires a render resolved with an anchor | `ExportError` — the render surface's own anchor-requirement rule, at the call |

Enforced in [`playback/stream.py`](../../src/fabulexa_forge/playback/stream.py)
and [`playback/stream_render.py`](../../src/fabulexa_forge/playback/stream_render.py).

## Rationale

- **A declared surface, not exporter internals.** The streaming engine's
  event machinery is pure, pull-based, pacing-free, and sink-free, but it is
  mode internals; a caller honoring the playback-API-only dependency rule
  (topics, elected message keys, per-stream projections, rendered envelopes)
  needs a seam entry in stream shape — the alternative is importing
  `exporters.streaming.engine` directly, the squat-on-internals pattern the
  mixer established and the seam exists to end.
- **Seek composes what the primitive tier already proved.** The seam's
  `seek(T, end)` = `snapshot(T)` + `events(T + 1, end)` identity is exactly
  Debezium snapshot-then-stream semantics; the stream head emits that
  composition as `StreamEvent`s rather than inventing a second mid-tape-join
  mechanism.
- **One verb with an end bound, not a snapshot verb.** A start/stop/seek
  consumer needs the `r` phase alone (re-seed one topic) and
  snapshot-then-bounded-window (release between two frontier positions).
  Both are the composed verb with its live phase bounded — `end = T + 1`
  is the degenerate empty tail — so the head's answer set stays minimal and
  the bound follows the same half-open convention as `events`.
- **Enumeration is the map, not a second schema authority.** `value_schemas`
  exposes the very map `value_schema_for` reads, under the same pair key —
  a registry adapter registers ahead of delivery, and what it registers is
  by construction what each message embeds. A by-topic projection was
  declined: under `source_table` identity "the topic's schema" does not
  exist, and a keyed view that flattened it would invent one.
- **Compaction semantics for the `r` set.** A mid-tape joiner models a
  consumer attaching to a log-compacted topic: dropped keys are invisible,
  so a record whose `d` passed is absent rather than replayed-then-retired.
- **Open reads no row.** Selection composes into each stream's query as a
  semi-join, so the eager pass needs only the sidecar and the head's open
  matches tier 1's. Moving a selection's read error from open to first pull
  is the price; the error's identity is the same at either point.
- **An `r` image renders as a `c`/`u` image does.** The snapshot phase
  wraps the state-at relation in the stream's render elections because a
  consumer folding the stream as an upsert log must see one rendering of a
  value whether it arrived by snapshot or by change.
- **State, not change, in the `r` phase.** `only` / `ignore` scope which
  *changes* publish; a snapshot publishes *state*. Letting change scope
  thin the `r` image would make the snapshot disagree with the record's
  actual published state at T.
- **A render beside the head, not inside it.** Byte production is per-event
  and format-scoped; welding it to the head would force every head consumer
  through a format. Resolving it separately — self-vetting, so it stands
  alone — lets a delivery adapter render without replaying and lets the head
  serve consumers that never render.
- **The `(topic, table-identity)` schema key.** Overlapping streams over one
  kind with distinct `properties` are legal, so under `source_table`
  identity one `route_table` leaf legitimately carries a differently-fielded
  schema per covering stream — the leaf alone under-identifies, and keying
  per event keeps schema ↔ row agreement unconditional.
- **A render-scoped anchor rule.** The sink-scoped (Kafka) and format-scoped
  (Debezium) anchor requirements cannot cover a sink-free anchorless render
  asked for an epoch timestamp; without its own rule the surface would have
  to invent an epoch frame.
- **One run, one anchor is a caller contract.** Comparing anchors at the
  seam would require an anchor identity the surface otherwise never needs;
  the verb threads one anchor, and a composing caller does the same.

## Forward constraints

- **The seek snapshot orders copies by the after-image tail, not `copy_rank`.** On a
  kind that repeats a `record_id`, the live phase orders copies by `copy_rank`
  ([`streaming.md`](streaming.md) § Bounded reading) while the `r` phase sorts by the
  full projected after-image tail (§ Seek): two mechanisms for one order, with the same
  output, because the copies' tracked values are equal at one instant. The state-at fold
  has no row ordinal to join the rank on, and the phase sorts one row per live record,
  not per event (121 `host` rows at `slice_at/2` on security-logs; the seek peaks at
  2.98 GiB on a duplicated bundle, in its drain and live phase). *Retirement trigger:* a
  stream over a kind with both a wide after-image and a live-record count at T near an
  event sort's scale (`engine__decision` holds 438,499 records on security-logs)
  measured at or above 4 GiB on a duplicated bundle — then give state-at a row ordinal
  and rank the phase with `copy_rank` (vault finding
  `the-stream-head-s-seek-snapshot-still-orders-a-duplicated-record-s-copies-by-the-full-after-image-tail-not-copy-rank`).

## Boundaries

- **No author-facing bounds.** Bounds and seek are library-call arguments,
  not YAML: `StreamConfig` carries no horizon field, and the `stream` verb
  is whole-tape with no `--from` / `--to` (time bounds arrive via the
  playback API — see [`incremental.md`](incremental.md) for the windowed
  batch machinery, which is a different surface).
- **No separate snapshot verb.** The `r` phase alone is `seek(T, T + 1)`;
  the head offers no second entry point for it — § Rationale.
- **No by-topic schema projection.** `value_schemas` is keyed by the
  `(topic, table-identity)` pair only; the surface offers no
  topic → schema map, because under `source_table` identity none exists.
- **Delivery is above the surface.** Pacing, sinks, framing, and the Kafka
  topic lifecycle are the driver's; the mixer is a sibling consumer of the
  engine, not of this surface.

## Related

| Document | Why |
|---|---|
| [`playback.md`](playback.md) | The seam this head belongs to — the tiers, the inclusive-T event-time line, the consistency algebra, `PlaybackError`, and the layer-direction rule whose one sanctioned mode-side consumer this doc's Boundary names |
| [`streaming.md`](streaming.md) | The stream shape being replayed — declared streams, folds and after-images, canonical order and `seq`, message-key election, the JSONL and Debezium formats, the delivery driver |
| [`streaming-pacing.md`](streaming-pacing.md) | The timing overlay the driver composes over the head's events |
| [`derivations.md`](derivations.md) | The row-state-events and membership-events folds the engine materializes; the state fold the `r` after-image reconstruction invokes |
| [`notices.md`](notices.md) | The required-sink posture both `open_stream_playback` and `resolve_stream_render` follow |
| [`anchor.md`](anchor.md) | The `EffectiveAnchor` the head's `ts` and the render's epoch timestamps derive from |
| [`corrupters.md`](corrupters.md) | The defect manifest that conditions the seek-state equivalence on family-C/E breakage |
