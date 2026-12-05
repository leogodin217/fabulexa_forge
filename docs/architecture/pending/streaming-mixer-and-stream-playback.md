---
status: draft
---

# Streaming, the mixer and stream playback

The streaming exporter, the mixer and the stream half of playback, finished for the
vendored contract's declared record types and held under the 4 GiB working bound. The
streaming engine reads each declared stream's fold in batches from its own DuckDB cursor
and merges the streams as it goes. The global `seq`, the interleave rules and Debezium's
`lsn` stay exactly as they are today. Stream playback answers through the same lazy
engine, and the mixer pulls from it only as far as its release frontier, so none of the
three holds a whole tape in memory. A stream presents what format 15 added the way the
source mode already does:

- engine-written columns are ordinary payload;
- an any-kind reference is the pair `<p>` / `<p>_kind`;
- `where` keys are base column names, which reach `origin`, `origin_number` and
  `ref_kind__<p>`;
- every surface finds a membership table through the reader's locator;
- `init` proposes every records kind as an active stream named by its kind, and leaves
  every membership stream's name to the author.

The seven stream recipes are rewritten over the bed world, each for what it teaches. The
row-state-events tests move to conformant emits, and `init`'s empty-list defect is
fixed. The `streaming` port-ledger area empties, as do the in-scope `cli`, `recipes` and
stream-playback entries (88). A real-emit check on security-logs and nhs at the pin,
with peak memory against 4 GiB, runs before the fold.

---

## Problem

Doc 5's step-0 triage (`base-format-15-17`, report `docs/sprints/doc5-triage.md`) moved
the area's fixtures onto the declaration builder. It left 88 failing tests in scope: 86
are test-side and 2 come from one small `src/` defect. It also measured one streaming
export on the real emit. Three things are wrong, and the measurement is the one that
matters.

**The engine holds every event of every stream in memory.** For each declared stream it
runs that stream's fold with `fetchall`, keeps the whole result as Python tuples, and
then merges the streams in Python. On security-logs at composite `5f64ab82`:

| Run | Peak RSS | Events |
|---|---|---|
| `stream --fmt jsonl --sink file --fast` on the `init` proposal | 4.22 GB | 1,195,644 |
| the `host` stream alone | 4.41 GB | 756,968 (36 published columns, 22 of them lifecycle columns, mostly `NULL`) |
| the `engine__decision` stream alone | 1.10 GB | 438,499 |

Both runs breach the 4 GiB working bound. These are the triage's peaks, taken with the
host's transparent huge pages (THP) set to `always`, like every peak in this doc. The
owner has ruled that every peak is re-measured after the host restarts with THP set to
`madvise` (Decision 28). The runs used the unpaced file sink, which
also holds the whole rendered tape until the end (Decision 27), so part of each peak is
the sink's. Fixing the engine alone would not bound the mixer:

```text
# seed_mixer_run, as it stands
for event in iter_stream_events(emit, config, anchor, notice_sink):
    buffers[event.topic].append(event)        # every event of the run, before play
```

The mixer drains the whole engine into per-topic deques before the first tick ("bounded
buffering is deferred"). Each `StreamEvent` carries a dict after-image, so on
security-logs the mixer would hold more than the engine does today. Stream playback's
bounded asks read the whole tape too: the bound filter skips every event past `end`
instead of stopping at the first one.

**Format-15 shapes reach a stream unvetted.**

- An any-kind reference publishes its id with no kind, because output naming skips
  `ref_kind__<p>`.
- `where` can name only bare properties, so a stream cannot select by `origin` or by the
  kind an any-kind reference names, which source and dimensional both can.
- Four sites compose `membership__<owner>__<property>` instead of asking the reader:
  - membership-stream validation;
  - streaming's own copy of the reference-field lookup;
  - two sites in `init`.
- `init` auto-names membership streams `<K>_<p>` (`engine__queue_waiters`,
  `host_roles__bound`), a name no author chose and that splices a kind and a property
  into one underscore-ambiguous string.
- `init` guards a name-collision case that format 15's naming grammar cannot produce.

**`init` writes YAML its own loader refuses.** A type with nothing to list is written as
a bare `properties:` (the membership alternative writes a bare `fields:`), which YAML
reads as `null`:

```yaml
streams:
  - name: engine__queue
    kind: engine__queue
    properties:            # null — StreamConfig refuses the proposal init just wrote
```

The seven stream recipes still name format-13 collections (`queue.waiters`,
`team.members`, `patient.visits`) and a sub-type split. The row-state-events tests run on
emits that fail conformance.

## Solution

The engine reads each stream's ordered fold through a new reader surface. That surface
fetches rows in fixed-size batches from a cursor opened for that one read. The engine
k-way-merges the per-stream readers with today's merge key and today's stable merge.
Each stream's query states a total order at its outermost `SELECT` and applies its
`where` selection as a SQL semi-join. As today, an answer computes nothing until it is
pulled, and from then on it holds one cursor per stream until it is exhausted or closed.
Stream playback's heads, seek and render already consume the engine's iterators, so they
inherit the bound; a bounded ask stops reading at its `end`. The mixer keeps a one-event
lookahead over the engine's iterator and moves events into its per-topic buffers only up
to the master frontier, so a buffer holds only what lag, rate or mute is holding back.

```text
            per-stream query: fold → render elections → semi-join selection → ORDER BY stream key
stream A ── cursor A ── batches ─┐
stream B ── cursor B ── batches ─┼── heapq-merge on (event_sim_time, event_class, stream_name, record_id)
stream C ── cursor C ── batches ─┘        │  seq stamped 1, 2, 3 … (unchanged)
                                          ▼
                       driver (stdout / files / Kafka)      — consumes lazily
                       stream playback head (events, seek) — lazy answers, each its own cursors
                       mixer feed ── fill to frontier ──▶ per-topic buffers ──▶ release edges
```

Presentation follows source, the closest mode (an application database and its change
feed):

```yaml
content: state-changes
streams:
  - name: theatre_bookings
    kind: engine__booking
    properties: [subject, supply, status]
    where: {ref_kind__supply: operating_list}   # base column names, as in source and dimensional
# after-image: {"record_id": "...", "subject": "<id in patient's elected surface>",
#               "subject_kind": "patient",
#               "supply": "<id in operating_list's elected surface>",
#               "supply_kind": "operating_list", "status": "..."}
```

---

## Affected Subsystems

- **Reader.** `Emit` gains one read surface: a query answered as an iterator of
  fixed-size row batches. Each call reads from its own cursor on the emit's database, so
  several answers can be read at once and the emit's own connection stays free for
  ordinary queries. The cursor is released when the answer is exhausted or closed. Rows
  and values are exactly what the row-tuple `query` returns. `open_emit` also sets a
  DuckDB memory limit (its default set from the post-restart re-measurement) and a
  spill directory on every connection, each
  with an environment override beside the thread cap. This affects every mode
  (Decision 28).
- **Streaming engine.** Each stream is read through the batched surface and merged
  lazily. The stream's query carries its own total order, sorted once: today's key,
  extended by every after-image column only for a kind whose records table repeats a
  `record_id`, so that ties are only between identical rows (Decision 28).
  `where` selection is a semi-join against the selection-spine relation; the engine no
  longer holds a materialized id set, and the eager pass no longer reads rows. A bounded
  ask stops at `end`. The seek snapshot phase is filtered, selected and ordered in SQL
  and read in batches. Output on a conformant emit is byte-identical to today's.
- **Streaming presentation.**
  - An any-kind reference publishes as `<p>` (the id in the elected surface of the kind
    the row names) and `<p>_kind` (that kind, through `kind_labels`).
  - `where` keys are the subject kind's base column names: `prop__<p>`, `origin`,
    `origin_number`, `ref_kind__<p>`.
  - Membership tables are found only through `Sidecar.membership_table`, and reference
    fields come from the reader's `membership_reference_fields`. Streaming's by-name copy
    of that lookup is deleted.
- **`init --mode streaming`.**
  - Active streams are every records kind, each named by its kind: the types in
    type-name order, then the engine kinds in name order.
  - Every membership alternative is written commented out, with a placeholder name
    left to the author.
  - An empty list is written `[]`.
  - The cross-block name-collision namespace and its guard are deleted.
- **Mixer.**
  - `seed_mixer_run` builds a primed feed instead of draining the engine.
  - `advance` fills the buffers from the feed up to the frontier before it releases.
  - `schedule_releases` ends when the feed is exhausted and every buffer is empty.
  - A topic's `backlog` meter counts the events at or before the frontier that it has
    not yet released.
  - Releases are identical to today's for every tick sequence.
  - An engine error during a fill fails the run through serve's existing failure path,
    and serve closes the feed at shutdown (Decision 26).
- **Streaming driver.** The unpaced file sink writes each line to its topic's open
  file as it goes instead of holding the tape in per-topic lists (Decision 27). Its
  bytes are unchanged.
- **Stream playback.** Its answers are unchanged. Its `events`, `seek` and render
  inherit the engine's bound; bounded asks stop at `end`; each outstanding lazy answer
  holds its own cursors, so outstanding answers stay independently pullable. One
  open-time change: open no longer reads the emit's rows, so it becomes sidecar-only
  like tier 1's open, and a database error in a `where` selection's read surfaces at the
  first pull instead of at open (Decision 6).
- **Derivations.** The row-state-events, membership-events and state-at builders take a
  required `ordered` keyword. `ordered=True` is today's statement text byte for byte,
  and every non-streaming caller passes it. `ordered=False` drops the trailing
  `ORDER BY`, for streaming's outer order (Decision 28). The folds' columns, rows and
  cardinality do not change. The row-state-events tests move to conformant emits with
  their creation seeds written as scenario data.
- **Recipes.** The seven format-13 stream recipes are rewritten over the bed world
  (Decision 20). `stream-where` keeps its story and moves to base column names; the
  rewritten `custom-stream-name` and `membership-owner-where` are written with them.

## What Doesn't Change

- The global merge key `(event_sim_time, event_class, stream_name, record_id)`, the
  within-stream order on a conformant emit, `seq`, Debezium's `lsn` and `ts_ms`, the
  JSONL and Debezium bytes, topic sets, declared-but-empty topics, pacing and the Kafka
  sink. Output changes only through the presentation decisions below (the any-kind pair
  and its per-row election, `where`'s key form, `init`'s proposal), through a seek `r`
  image under a `render` map now rendering as its `c`/`u` image does (Decision 8), and,
  on a corrupted emit only, through the now-deterministic order of repeated events
  (Decisions 5 and 8). The file sink's bytes are unchanged (Decision 27).
- The folds' columns, rows and cardinality. Under `ordered=True` (Decision 28) every
  builder returns today's statement text, so source's event log, Doc 7's playback
  events and snapshot, and base's renders, which pass it, are byte-identical.
- Membership streams publish no `join_index`, and same-instant events of one owner keep
  today's field-value order (Decision 14).
- Engine-written `prop__` columns stay ordinary payload properties (Decision 12).
- The notice channel, the notice codes (`predicate-value-outside-domain`), the eager
  pass's gate identities, the election and identity-projection gates, and `rename`,
  `kind_label` and `kind_labels` (except that `kind_labels` now also reaches
  `<p>_kind`).
- The mixer's wire models, dials, `advance`'s frontier and edge arithmetic, release
  ordering within a tick, the consumer instrument and the control plane's single-loop
  rule.
- The stream-playback contract: bounds, entry-point-invariant `seq`, seek's
  snapshot-then-stream equivalence, the render surface.
- Playback's shaped and primitive tiers (Doc 7), the corrupters (Doc 6) and the windowed
  export, including the other session's windowed-peak work on incremental.

---

## Semantics

### Scope and process

**Decision 1: Checkpoint 1 is decided here; the direction is the one above.** The doc
designs the whole of the triage's scope: bounded memory across the engine, playback and
the mixer; format-15 presentation; the recipes and fixtures. It is cut into three
sprints and the real-emit check (Decision 24). None of it drops scope, removes an ability
the plan does not already remove (§ Abilities this doc removes) or contradicts an owner
decision, so nothing goes to the owner. Reason: the triage measured the risk, and every
presentation question has a settled precedent in source or dimensional.

**Decision 2: the triage's list holds, with five corrections from the code.**

1. The mixer does not inherit a bound from the engine. It drains the engine into
   whole-run buffers at seed, so it gets its own change (Decision 11).
2. A stream's `where` selection is a second materialization, one id set per stream sized
   by the kind's records (`engine__decision` has 438,499). It moves into SQL
   (Decision 6).
3. A bounded ask (`events(start, end)`, and seek's `seq` count) reads the whole tape,
   because the bound filter skips past `end` instead of stopping (Decision 7).
4. Streaming duplicates the reader's `membership_reference_fields` by name, which is the
   reason one of the four composition sites exists (Decision 16).
5. The unpaced file sink (`--sink file` without a clock, the mode every measurement
   and the real-emit check use) holds the whole rendered tape. It appends every line
   to a per-topic list and writes each topic with one `b"".join` at the end. The
   triage's peaks therefore include the sink. Today's Debezium run of the
   security-logs `init` proposal peaks at 12.2 GB on 6.2 GB of output (Decision 27;
   THP `always`, to be re-measured).

The seven failure causes are confirmed as the triage states them. The 88 in-scope ledger
entries are streaming 70, stream playback 7, cli 3 and stream recipes 8.

### Bounded memory in the streaming engine

**Decision 3: a k-way merge over per-stream batched cursors, not a DuckDB-ordered
union.** Each stream keeps its own query and column layout, ordered by its own key, read
in batches from its own cursor. The merge is today's: Python's stable `heapq.merge`, on
today's key. Reasons:

- `seq` is identical by construction. Each per-stream order is the one today's fold
  delivers, and the merge code and key do not change. Stream names are unique, so no two
  streams' rows ever tie on the merge key, and within a stream the merge keeps the
  stream's own order.
- A single union would need one row shape for streams of different widths (after-images
  packed into a list), a per-stream ordinal column for within-stream ties, and a
  rewritten membership tie-break. That is new mechanism, and each piece is a place where
  `seq` could drift.
- DuckDB holds the same sorted data either way: N per-stream sorts, or one sort of their
  union.

A scratch probe on DuckDB 1.3.2 confirmed what the design relies on:

- a Python scalar function registered on the emit's connection is visible on its cursors;
- two cursors stream their results interleaved;
- the emit's own connection runs queries while cursors stream.

It also confirmed that batched reads really stream: an unordered 3-million-row read
peaked at 108 MB, against 3.7 GB for `fetchall`. An ordered read keeps DuckDB's sort
state resident (1.9 GB for that synthetic result), so DuckDB's side is what the real-emit
check measures (Decision 10).

"DuckDB holds the same sorted data either way" holds for the data but not for the
timing. Today each stream's sort is released before the next stream runs. Under the
merge, every stream's sort is resident at once, because the merge's first pull executes
every cursor. Decision 10 records what that costs.

**Decision 4: the batched surface belongs to the reader.** Principle 10 puts every read
of `run.duckdb` through the one reader. `Emit.query_batches` opens a cursor on the emit's
database for each call, so an answer's reads never invalidate another answer's result
or the emit's own connection. That matters because stream playback promises outstanding
answers that can each be pulled independently, and because the engine queries identity
indexes on the emit's connection while it merges.

| Condition | Result |
|---|---|
| `query_batches` called | Nothing executes until the first batch is pulled |
| First pull | The statement executes on a fresh cursor; the first batch returns |
| Each batch | At most `batch_rows` rows, in the statement's result order, values exactly as `query` returns them |
| Result exhausted | The iterator ends and its cursor is closed |
| Iterator closed or collected before exhaustion | Its cursor is closed |
| Statement fails, at execution or at any fetch | `RunDatabaseError`, raised from the pull that failed |
| The emit is closed while a batched answer is live | The next pull raises `RunDatabaseError` |
| An answer is closed or collected after its emit was closed | Nothing happens and nothing raises |
| Session state | The cursor runs under the emit connection's session state as it stands at the first pull: the registered render functions, and the connection's session zone, which `query_batches` copies onto the cursor (`SET TimeZone`) before it executes. Every pin happens at open or in the eager pass, before any answer is pulled, so every answer of an invocation renders under the same zone as `query` |

**Decision 25: a batched answer copies the connection's session zone onto its cursor at
its first pull.** A DuckDB cursor does not inherit its parent connection's session
settings. The probe pass showed it on DuckDB 1.3.2. `pin_session_timezone` writes a bare
`SET TimeZone`, which is session-scoped. A cursor opened after that pin runs under the
process's default zone, not the pinned one. Under `TZ=UTC` it reports `UTC`, and under
`TZ=America/Chicago` it reports `America/Chicago`, while the parent reports
`Asia/Kolkata`.

The difference reaches the bytes. An `instant` render with minute grain at an 1880 New
York anchor, where the local mean time offset is −4:56:02, renders `1880-01-01
00:00:00` through `query` and `1879-12-31 23:59:58` through an uncopied cursor under
`TZ=UTC`. So the output depended on the machine.

At its first pull, `query_batches` therefore reads the connection's
`current_setting('TimeZone')` and sets it on the new cursor before executing. With that
copy, the stream output is byte-identical to today's in the same case. Registered
functions need no copy: `forge_json_precision` resolves on a cursor.

Reason: one statement in the reader keeps the zone a property of the invocation, not of
the machine. A `SET GLOBAL` pin would instead leak to every other connection that the
process holds on the same database.

**The per-stream query.** For each declared stream, one statement, built in this order:

1. the stream's fold, built with `ordered=False` so that the stream is sorted once
   (Decision 28);
2. its render elections, applied as today at the codec seam;
3. its `where` selection as a semi-join (Decision 6);
4. an `ORDER BY` of the stream's order key at the outermost `SELECT`, evaluated over the
   fold's values before rendering.

**Decision 5: each stream's order is stated at its outermost `SELECT`, and total up to
identical rows.** Today the order lives inside the fold and survives the render wrap
only because DuckDB happens to preserve the order of a projection. The engine now states
it where the rows leave.

| Stream shape | Order key |
|---|---|
| kind (`state-changes`) | `event_sim_time`, `event_class`, `record_id`, then each after-image column of the fold in fold column order, compared as `VARCHAR`, `NULLS FIRST` |
| membership (`membership-events`) | `event_sim_time`, `event_class`, `record_id`, then each selected field column in element-schema order, compared as `VARCHAR`, `NULLS FIRST` (a reference field by its kind, then its id). This is the fold's key today, unchanged |

On a conformant emit a kind fold never ties on `(event_sim_time, event_class,
record_id)`, so the added tail is never reached and the order is today's. Decision 28
narrows the kind row: the tail is composed only for a kind whose records table repeats a
`record_id`, the only source of such ties.

On a corrupted emit a duplicated records row repeats that record's events. The fold's
cardinality is the derivations layer's, and this doc leaves it alone. The probe pass
measured it. The fold reads `c` events from the records table and, when the stream
selects a current-value property or the kind carries `presentation_id`, joins the
records table again on `record_id`. So with `n` rows for one record:

- `c` events are `n²` with that join and `n` without it;
- `u` events are `n` per instant with the join and 1 without it.

One duplicated `staff` row (n = 2) gives a `properties: [name]` stream 4 `c` events for
that record and a `properties: []` stream 2. The forward constraint for this is
§ Forward constraints introduced.

Today the order among the repeats is whatever DuckDB's sort yields, and a near-duplicate
with different values can come out in either order. With the tail, ties remain only
between rows whose output is identical, so the order no longer affects the bytes.
Reason: determinism is an invariant, and the tail costs a comparison only on a tie.

**Decision 6: selection is a semi-join, as in source.** A stream with a `where` composes
the selection-spine relation into its query (owner-scoped through the parent lookup for
a membership stream) as `record_id IN (spine)`. Semi-join semantics remove rows and never
multiply them, even if a corrupted emit repeats a spine `record_id`. Dropped rows consume
no `seq`, as today. `StreamResolution` carries each stream's spine SQL (or `None`)
instead of an id set. The eager pass no longer reads rows, so opening a stream head is
sidecar-only. Rule violations and notices still raise and fire at open; a database error
in the spine read now surfaces at the first pull. Reasons:

- it removes a per-record Python set from every selected stream;
- it brings streaming onto the composition source already uses;
- it is what lets the stream's own `ORDER BY` see only surviving rows.

| Condition | Result |
|---|---|
| A stream declares no `where` | No semi-join is composed, and the query is the fold, render and order alone |
| `where` on a kind stream | Every event of a non-satisfying record (`c`, `u` and `d`) is absent |
| `where` on a membership stream | Every `join` / `leave` of a non-satisfying owner's collection is absent |
| The selection satisfies no record | The declared-but-empty topic, exit 0 |

**Decision 7: a bounded ask stops at `end`.** Events arrive in non-decreasing
`event_sim_time`, so at the first event with `event_sim_time >= end` the bounded iterator
stops and releases its cursors. This is pure row selection: every surviving event,
`seq` included, is unchanged, and an ask with `start` still counts every in-scope event
before `start` to stamp the first `seq`. Reason: seek's snapshot phase counts its `seq`
by consuming the bounded iterator to `T + 1`, and that should not read the rest of the
tape.

**Decision 8: the seek snapshot phase reads in batches, filtered and ordered in SQL.**
For each covering stream, in stream-name order, the phase makes one state-at query at
horizon `T + 1`. The query keeps only the rows active at `T`, applies the stream's
selection semi-join, orders by `record_id` (and then, only for a kind whose records
table repeats a `record_id`, by Decision 5's tail: each after-image column in fold
column order, as `VARCHAR`, `NULLS FIRST`; Decision 28), and is read
through `query_batches`. DuckDB compares `VARCHAR` bytewise, and UTF-8 byte order is
code-point order, so on a conformant emit (one live row per `record_id`) this is the
order today's Python sort of the id strings gives. On a corrupted emit with a repeated
live record, today's order among the repeats is whatever DuckDB returns; the tail makes
it deterministic, as Decision 5 does for the live phase.

The state-at query also takes the stream's `render` elections, wrapped exactly as the
live fold's are (`_wrap_stream_render_sql` over the state-at columns). Today the
snapshot phase skips them, so an `r` image breaks the snapshot's own contract that it
renders "exactly as a `c`/`u` image". The probe pass showed this on the recipe world.
With `render: {capacity__units: {instant: timestamptz}}`, `t001`'s `c` image carries
`capacity__units: "2024-01-01 00:00:00.000000-05:00"`, and its seek `r` image at the
same instant carries `"1"`. This is a pre-existing defect, mechanical to fix in the
query this decision rewrites. Without a `render` map, each `r` event is unchanged.

**Merge and stamping.** Unchanged:

- The merge pulls each stream's next row lazily and yields events in merge-key order.
- `seq` runs from 1 with no gap over the in-scope events.
- Identity rendering, reference translation, output naming and `ts` rendering run per
  event, as today.
- The identity-index cache still builds a whole kind's index on first use.

**Decision 9: the per-record caches stay.** The identity-index cache and the reference
translation's index each hold one entry per record of a kind whose non-`record_id`
surface is published or translated. They scale with records, not events (security-logs:
121 hosts and 438,499 decisions), and only an election other than `record_id` builds
them. The real-emit check runs with the `init` proposal's `keys` block, which elects
`record_index` for every kind, so these caches are part of what it measures.

**Memory after the change.**

| Holder | Size |
|---|---|
| Python, per live stream | one batch of fold rows, plus one merge-heap entry |
| Python, per kind elected off `record_id` | one identity index (records-proportional, Decision 9) |
| DuckDB, per live stream query | its sort state, columnar, under DuckDB's buffer manager, spilled past the connection's memory limit (Decision 28) |
| The mixer | the events between each topic's release edge and the frontier (Decision 11) |
| Stream playback, the driver, the pacer, the sinks | one event at a time (nothing buffers a tape; the unpaced file sink changes to write as it goes, Decision 27) |

`batch_rows` is an internal constant fixed by the engine, not a config knob. Output does
not depend on it (Claim 6).

**Decision 10: no DuckDB memory limit is designed in now (superseded by Decision 28).** DuckDB's sort state for the
live streams is the remaining cost. If any peak is over 4 GiB, the remedy is a design-level
change that goes to control with the measurement: a memory limit with spill on the emit
connection, an environment setting like the thread cap. Reason: working before fast; the
bound is enforced on evidence.

**The probe pass's measurement.** Control ruled on it in Decision 28. The figures are
provisional: they were taken with THP `always`, and the owner has ruled that every peak
is re-measured after the host restarts with THP `madvise`. They record why the
direction was chosen, not the numbers the bound is judged on. The probe ran on
security-logs' `init` proposal, through `gate --exclusive` at the default thread cap,
with the stdout sink so that no sink buffers. The prototype was a scratch build of
Decisions 3 to 8.

- **DuckDB never spills here.** DuckDB 1.3.2 reports `memory_limit` as 1638.3 PiB on
  every connection on this machine, which is no limit. The "80 % of RAM" default the
  first draft cited does not apply.
- **The design as written raises the peak.** The table below shows it against today's
  engine. The cause is twofold. The fold's own `ORDER BY` is kept under the outer one,
  so `EXPLAIN` shows two `ORDER_BY` operators per stream. And Decision 5's tail makes
  the `host` sort key 3 integers plus 36 `VARCHAR` casts.
- **Every variant was byte-identical to today's output**, JSONL and Debezium (`lsn`
  included), on all 1,195,644 events.

| Engine (init proposal, stdout sink) | Peak RSS | Wall |
|---|---|---|
| today (`fetchall` per stream) | 3.90 GB (3.72 GiB) | 33 s |
| batched as designed (two sorts, tail) | 5.29 GB | 32 s |
| batched, one sort, tail | 5.47 GB | 32 s |
| batched, one sort, no tail | 3.53 GB | 32 s |
| as designed, `memory_limit` 2 GB | 4.06 GB (3.87 GiB) | 34 s |
| as designed, `memory_limit` 1 GB | fails: `Out of Memory Error: failed to pin block` | — |
| one sort, no tail, `memory_limit` 1 GB | 2.30 GB | 32 s |
| `host` alone: today / as designed | 3.44 GB / 5.05 GB | 25 s / 26 s |
| Debezium: today / batched, one sort, tail | 4.23 GB / 5.66 GB | 80 s / 80 s |

Today's engine alone is under 4 GiB on this proposal. The triage's breach came from the
file sink holding the tape (Decision 27). Batching bounds memory only together with a
DuckDB memory limit, and only if the per-stream sort stays narrow.

**Decision 28: one sort per stream, the tail only where a record repeats, and a DuckDB
memory limit with spill (control's ruling on the measurement above, as amended by the
owner).** This is the chosen direction. The memory-limit default and every peak figure
wait for the re-measurement after the host restarts with THP `madvise`. This supersedes
three earlier statements:

- Decision 3's per-stream query, which kept "the stream's fold, unchanged";
- Decision 5's and Decision 8's unconditional tail;
- Decision 10's "no DuckDB memory limit".

The rest of Decisions 3, 5, 8 and 10 stands.

1. **The fold builders take an explicit ordering option.** `build_row_state_events_sql`,
   `build_membership_events_sql` and `build_state_at_sql` gain a required keyword
   `ordered: bool`, so every caller states its choice.
   - `ordered=True` returns today's statement text byte for byte, its trailing `ORDER BY`
     included. Source's event log, playback's events and snapshot, base's renders and
     the derivations tests pass `True` and are unchanged.
   - `ordered=False` returns the same statement without its trailing `ORDER BY`. It is
     for a caller that imposes the order at its own outermost `SELECT`: only streaming's
     per-stream query and seek snapshot.
   - So each stream is sorted once. `EXPLAIN` shows one `ORDER_BY` per stream query,
     where the first draft had two.
2. **The tail only where a record repeats.** When the engine composes a kind stream's
   query, at the first pull, it reads
   `SELECT count(*) - count(DISTINCT record_id) FROM records__<kind> WHERE fork_path = ?`
   through `Emit.query`. This is one row, about 20 ms on security-logs' 438,499
   decisions.
   - When the count is 0, the order key is `(event_sim_time, event_class, record_id)`
     for the live phase and `record_id` for the seek snapshot. That order is already
     total: a conformant kind fold never ties on it.
   - When it is positive, Decision 5's tail follows: each after-image column as
     `VARCHAR`, `NULLS FIRST`.
   - Ties need a repeated `record_id`, because `u` events are `DISTINCT (record_id,
     sim_time)`. So the conditional tail keeps Decision 5's determinism on every emit,
     and costs nothing on a conformant one.
   - A membership stream's order key is unchanged: the membership fold's own key, field
     tail included, now stated once at the outermost `SELECT`.
   - The check reads the emit at the first pull, not at open, so opening a head stays
     sidecar-only (Claim 9).
3. **A DuckDB memory limit with spill, on every emit connection.** `open_emit` passes
   both settings in the connect config, beside `threads`, so they cover every mode and
   every cursor.
   - **`memory_limit`**: `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` if set, otherwise the
     default. The default is not fixed here: it is chosen from the re-measurement after
     the host restarts with THP `madvise`, in sprint 1's measurement phase (Choosing the
     default, below). The value is a
     DuckDB size string. Anything DuckDB refuses raises
     `RuntimeEnvironmentError` at open, as a bad thread count does.
   - **`temp_directory`** (the spill directory):
     `FABULEXA_FORGE_DUCKDB_TEMP_DIR` if set, otherwise one directory per process,
     created on the process's first open as `<system temp>/fabulexa-forge-duckdb-<pid>`
     and removed when the process exits. Never next to the emit, whose directory may be
     read-only and is the author's.
   - **Both values are fixed for the life of a process.** DuckDB refuses a second
     connection to one database with a different configuration (`ConnectionException`,
     probe pass), and refuses to move a spill directory that has been used.
   - **When a query cannot spill within the limit**, it fails with DuckDB's
     `Out of Memory Error`, surfaced as today's `RunDatabaseError`. The reader appends
     one sentence naming `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`.
   - **Output does not depend on the limit.** Spilling changes where sort state lives,
     not the result.
   - **Choosing the default.** Pick the largest limit under which every mode, with
     Python's side added (identity indexes, one batch per stream, rendering), peaks
     under 4 GiB on both emits after the restart. Sprint 1 measures it as its last
     phase, on a ladder from 3 GiB down in 0.5 GiB steps (the cut,
     `docs/sprints/streaming-mixer-and-stream-playback-cut.md`, decisions 3 and 4); the
     real-emit check re-confirms it on every mode. The THP-`always` probe suggests about
     1 GiB: the one-sort streaming run peaked at 2.30 GB under a 1 GB limit, and the
     first-draft design at 3.87 GiB under 2 GB. That figure is not the basis. The chosen
     value and its measurement are recorded here when the sprint that implements this
     decision takes it.

Reasons:

- One sort and a narrow key are what let DuckDB spill. In the probe (THP `always`) the
  first draft could not finish under a 1 GB limit.
- The explicit option keeps every other caller's statement identical by construction.
  Each caller states its choice, so nothing changes by default.
- The limit is an environment setting like the thread cap, and output does not depend
  on it.
- The real-emit check re-measures every mode under it, because the limit applies to
  every mode.

### How stream playback and the mixer inherit the bound

| Consumer | Reads through | What it holds |
|---|---|---|
| The `stream` driver (stdout, files, Kafka; paced or not) | the head's `events(None, None)` | one event at a time; Kafka's own producer queue; each file topic's open handle and its write buffer (Decision 27) |
| Stream playback `events(start, end)` | the engine's bounded iterator | per answer, its streams' batches; stops at `end` |
| Stream playback `seek(T, end)` | the snapshot phase (state-at in batches), then the bounded iterator | the snapshot's `seq` count opens and releases its cursors before the snapshot rows are read; then the live phase's |
| `StreamRender` | one event | nothing |
| The mixer | a feed over the engine's iterator (Decision 11) | held-back events only |

Each outstanding lazy answer holds its own cursors, so two answers of one head still
pull independently, as the stream-playback contract promises. Their memory adds up only
while both are live.

**Decision 11: the mixer fills its buffers from a feed, up to the frontier.**
`seed_mixer_run` builds a `MixerFeed`: the engine's iterator plus a one-event lookahead.
It primes the feed by reading the first event, so DuckDB's sorts run during the mixer's
synchronous setup, before serving starts. Its buffers start empty. `advance` keeps
today's arithmetic. After it sets or advances the frontier on a playing tick, it moves
every feed event with `event_sim_time <=` the frontier into its topic's buffer, in feed
order. Only then does its release step run, unchanged.

Releases are identical to today's. A topic's release edge never exceeds the frontier,
because lag is never negative and the edge is clamped to frontier minus lag. So every
event today's whole-run buffer would release at a tick is in the lazy buffer by then, in
the same order.

| Condition | Result |
|---|---|
| Seed | Topic set, neutral dials and a fresh frontier as today; buffers empty; feed primed (an eager-pass error raises here, as today) |
| The initialization tick (frontier `None`, playing) | The frontier starts at the smallest head `event_sim_time` among the feed's lookahead and the non-empty buffers; with none, it stays `None` and nothing releases |
| A playing tick | Frontier and edges advance as today; the buffers fill to the frontier; the release step runs as today |
| A paused tick | Nothing advances, fills or releases |
| A muted topic | Its edge holds, so its buffer keeps every event up to the frontier until unmuted. That backlog is the operator's held-back set: up to that topic's events in the muted span, never the rest of the run |
| `schedule_releases` termination | When the feed is exhausted and every buffer is empty |
| A zero-event emit | The feed is exhausted at seed; the first loop check returns, as today |
| `backlog` meter | `len(buffer)`: events at or before the frontier that the topic has not released. Before the first play tick it is 0. After the drain it is 0 |

Filling reads from the feed's cursors on the event loop, one batch at a time. The large
read (the sorts) happens at the priming in setup, so a fill during serving is a bounded,
short call.

**Decision 26: an engine error during a fill fails the release task, and serve closes
the feed.** Today the mixer drains the engine at seed, so every engine error raises
before serving. The lazy feed reads during serving, so two errors can now arise there:

- a `RunDatabaseError` from a batch read;
- an `ExportError` the merge raises on first use of a kind, today only
  `ElectedKeyDuplicate` (the elected-key uniqueness guard runs when a kind's identity
  index is first built, which on a corrupted emit can be mid-tape).

Such an error propagates out of `fill_buffers` and `advance`, so the release task fails.
The serve loop's existing failure path handles it unchanged: the task's done callback
stores the exception and starts the server's shutdown, and the serve call re-raises it,
so the `mixer` verb exits non-zero with that error. Events released before the error
stay delivered. At shutdown, after the release task is cancelled or ends, serve closes
the feed's iterator, which releases its cursors before the emit closes. No error is
pre-checked at seed. Reason: the failure path exists already, and the guard can fail
only on a corrupted emit; reading every identity index at seed to move the error earlier
would add a pass that a conformant emit never needs.

**Decision 27: the unpaced file sink writes each line as it goes.** Today
`write_line_stream` keeps every rendered line in a per-topic list when it is unpaced,
and writes each topic at the end with one `b"".join`. That holds the whole rendered tape
and copies the largest topic once more. On the security-logs `init` proposal the JSONL
output is 954 MB and the Debezium output 6.2 GB, and today's Debezium run peaks at
12.2 GB, whatever the engine does (THP `always`; re-measured after the restart). Output
size does not depend on THP, so the sink's cost scales with the tape either way.

The unpaced path now writes through the paced path's per-topic handles: opened on a
topic's first event, kept open, closed in a `finally`. It just skips the per-line
flush. A declared topic with no events still gets its empty file from the driver, as
today. The bytes of every file are unchanged. Reason: the paced path already has the
mechanism, and the 4 GiB bound cannot hold over a sink that buffers the tape.

**The `backlog` meter's meaning changes.** Today it counts every unreleased event, so it
starts at the topic's whole size and only falls. Now it counts what lag, rate or mute is
holding back. That is the reading the FabulMixer board was built to show: turn a lag
fader up and that strip's backlog climbs; mute a strip and its backlog runs away; raise
the speed to drain. The board's own simulated backend already behaves that way. The
field, its type and its formula (`len(buffer)`) do not change.

### Engine-written columns

**Decision 12: engine-written `prop__` columns stay ordinary payload, and `init` keeps
proposing them.** The lifecycle columns (`state__<L>`, `run__<L>`, `entered__<L>`) and
the capacity, booking and parent-link columns are selectable in `properties`, audited by
their class, and proposed by `init` unless `slice_only` (`entered__<L>` is `slice_only`
by default, so it is omitted with a notice). Reasons:

- A stream is the change feed of an application table, and a record's lifecycle state is
  that table's status column; source made the same choice for its state tables and
  event log.
- Dimensional dropped lifecycle columns from its dimension stubs because each change
  versioned the dimension, and its journey facts carry them instead. A stream has no
  such sibling.
- A stream's event set does not depend on its payload (on a conformant emit; Decision 5
  gives the corrupted-emit exception). Leaving the columns out of
  `properties` while the default change scope still audits them would emit `u` events
  whose after-image shows no change. Leaving them out of both would need `init` to
  propose `ignore`, which is author intent that `init` never proposes.

The width cost (22 lifecycle columns on security-logs' `host`) is a memory question, and
Decisions 3 to 11 answer it.

On security-logs, the unedited proposal streams `host`'s `approach_*` lifecycle states,
which are the attacker's ground truth. Whether that world's pack should expose them is
a section 5 pack decision, taken with the stage leak, and not this doc's: a stream
publishes the columns the emit carries.

**Decision 13: `where` keys are base column names, as in source and dimensional.** A key
names a records column of the subject kind (the owner kind on a membership stream):

| Key | Accepted when | Declared domain for the notice |
|---|---|---|
| `prop__<p>` | `<p>`'s class is `constant` | `enum_domains[kind][p]`, when present |
| `origin` | always: it is set at creation | the type's origin ids (`("engine",)` for an engine kind) |
| `origin_number` | always | none |
| `ref_kind__<p>` | the any-kind `<p>`'s class is `constant` | `<p>`'s `references_kinds` |

Literals are typed by the column's sidecar type (`origin` and `ref_kind__<p>` are
`VARCHAR`; `origin_number` is `BIGINT`). Every other key is refused:

| Key | Result |
|---|---|
| `prop__<p>` of class `tracked` | `StreamWhereNotConstant`, as today |
| `prop__<p>` of class `slice_only` | `StreamWhereNotConstant`, as today (as in source, `where` keys are this rule's to refuse) |
| `ref_kind__<p>` beside a non-`constant` `<p>` | `StreamWhereNotConstant` |
| a bare property name, `<p>_kind`, any other structural column, an element field, or an unknown name | `StreamWhereColumnUnresolved` |

Reasons:

- Source and dimensional key their predicates by base column names, and that is what
  tells an author property named `origin` (which the author name grammar allows) apart
  from the contract's `origin` column. A bare-key scheme would need a precedence rule
  that leaves one of the two unreachable.
- One spelling across the three modes lets an author carry a predicate from one mode's
  config to another's.
- It keeps the existing rule that element fields are not predicate-addressable, with no
  owner-versus-element precedence.

This breaks every streaming config with a `where`. Two recipes and about forty test
sites move to `prop__<p>`; the grammar may break (principle 1).

**Decision 14: streams publish neither `origin` / `origin_number` nor `join_index`, and
membership order is unchanged.**

- A stream's after-image is the record's property state. Provenance selects a feed
  (`where: {origin: …}` gives one topic per origin) rather than riding every event.
  Publishing it would need a second addressing form in `properties` that clashes with an
  author property named `origin`.
- For `join_index` and same-instant order, streaming stays consistent with source's
  event log, which audits no `join_index` and orders same-instant membership events by
  field values. Replay is deterministic without `join_index`, because the producer
  closes the open row with the lowest `join_index` when one of several identical members
  leaves.
- Whether a feed should carry the engine's join order at an instant is a fidelity
  question for both modes together. It belongs to the queue-state export (stage 5;
  § Forward constraints introduced).

### The any-kind reference pair

**Decision 15: an any-kind reference publishes as `<p>` and `<p>_kind`, as in source.**
The fold already carries `ref_kind__<p>` after an any-kind `prop__<p>`. The one naming
authority now gives it an output entry instead of skipping it.

| Condition | Result |
|---|---|
| `properties` selects an any-kind `<p>` | The after-image carries `<p>` and then `<p>_kind`, adjacent, at `<p>`'s position in column order |
| The row names kind `K` | `<p>` is the id rendered in `K`'s elected surface. This is per-row translation, the rule membership member fields already follow. Under the default `record_id` election the value is today's |
| The id has no entry in `K`'s identity index (a dangling or unknown id on a corrupted emit) | `<p>` renders the base `record_id` verbatim, the fixed-reference fallback today |
| `<p>` is `NULL` | Both are `null` (the three contract columns are `NULL` together) |
| `kind_labels` maps `K` | `<p>_kind` renders the label. A per-stream `kind_label` stays envelope-only |
| `rename: {<p>: <r>}` | The pair becomes `<r>` and `<r>_kind`. A `rename` key `<p>_kind` names no property and is `StreamRenameUnresolvable` |
| `<p>_kind` (or `<r>_kind`) equals another output key | `StreamOutputNameCollision` |
| A `d` event | after-image `null`, as today |
| A seek `r` event | the same pair, from the state-at relation |
| Debezium | Both fields are in the stream's value schema, as optional strings like every after-image field |
| `only` / `ignore` names `<p>` | As today. The kind column adds no event of its own |
| `<p>` is `slice_only` | `StreamPropertySliceOnly`, as today. `init` omits the pair under one `slice-only-column-omitted` notice |

Reason: this is the `commentable_id` / `commentable_type` idiom that source's state tables
and streaming's own member pairs already use. Without the kind, a consumer cannot join
the id. On nhs, `engine__booking.supply` names a cancer clinic (2,337 rows), an
operating list (1,858) or an outpatient clinic (5,359). Security-logs'
`engine__decision.subject` declares only `host` in `references_kinds`, and every one of
its 438,499 rows names a host.

### Membership tables through the reader

**Decision 16: all four sites use the reader's locator.**

- Membership-stream validation resolves the table with `Sidecar.membership_table(K, p)`.
  An absent table is `ExportError`: `"stream '{name}': membership '{K}.{p}' has no
  membership table in this emit"`.
- Reference fields come from the reader's `membership_reference_fields` over the located
  entry, intersected with the stream's `fields`. Streaming's by-name duplicate is
  deleted.
- `init` enumerates each owner's collections with `Sidecar.membership_tables(owner)`,
  in the order it returns them (sidecar order), and reads each entry's columns and
  description from the located entry.

The Debezium `route_table` leaf of a membership stream stays `<K>__<p>`. It is a
presentation value built from the entry's fields, equal to the table name without its
category prefix under the contract's naming rule. It does not look a table up, and
nothing reads an owner or a property out of a name.

### `init --mode streaming`

**Decision 17: every records kind is an active stream named by its kind; only
membership names are left to the author.** This keeps today's rule (streaming's `init`
contract: every proposed stream is live, and the commented-out mechanism is reserved for
genuine alternatives, never advice). A kind's role plays no part in a stream. In format
15 every type of the real worlds is a dimension and every fact is an engine kind, so a
proposal that commented engine kinds out would leave the unedited proposal without
`engine__decision`, the world's event log. One namespace of active names remains, and
it is kind names, which are distinct by construction.

| Emit condition | Proposal |
|---|---|
| Each type, in type-name order, then each engine kind, in name order | One active kind stream: `name: <kind>`, `kind: <kind>`, the kind's registry description as a comment, `properties` every non-`slice_only` property (block-listed with each property's documentation), or `properties: []` when there is none |
| A kind with no tracked property among those proposed | The lifecycle-only advisory comment, as today |
| A kind with no rows | Proposed active like any kind; it streams as a declared-but-empty topic |
| Each collection (owners in the order above, each owner's collections in sidecar order) | One entry in the commented `content: membership-events` alternative: `name: <name this stream>`, `membership: {kind, property}`, `fields` every element field (or `fields: []`), with the table's and each field's documentation |
| Every kind | The `keys` menu, unchanged |
| A `slice_only` column | Never proposed; one notice each, and one for an any-kind pair |
| No records kind | `StreamInitNothingToStream`, as today |

The proposal's order is a stated change: today `init` walks the sidecar's table order.
A placeholder name such as `<name this stream>` is a YAML string that fails the
topic-name rule, so an uncommented membership entry refuses to load until it is named.
The active part, unedited, parses and streams clean on a conformant emit (Claim 30).

**Decision 18: the auto-name and the collision guard are deleted.** The contract's
naming grammar makes a collision between `init` proposals unreachable:

- an author name has no `__`;
- every collection property is either engine-written (it contains `__`) or one of the
  three engine-kind collections (`waiters`, `bindings`, `priority_map`);
- an engine-kind name is reserved as `engine__<name>`.

Active names are kind names: a type name has no `__` and an engine-kind name is
`engine__<name>`, so no two active streams can share a name. Decision 17 leaves every
membership stream's name to the author, so no membership proposal is active. The
`<K>_<p>` auto-name, the collision classification and its NOTE lines therefore go,
together with the tests of the now-unreachable collision cases.

**Decision 19: an empty list is written `[]`** (`properties: []`, `fields: []`, in the
commented alternative too). This fixes triage cause 6: the proposal's own loader refused
it.

### The stream recipes

**Decision 20: each recipe is rewritten for what it teaches in the bed world.** In the
bed world, patients wait in `q002` for a bed (`engine__queue.waiters`), hold one
(`bed.capacity__holders`) and leave. Stream names are domain words; no engine kind name
reaches a topic.

| Recipe | Streams | What it teaches | Expected events |
|---|---|---|---|
| `custom-stream-name` | `cdc.nurse` and `cdc.physician` over `staff`, `where: {prop__staff_type: nurse}` / `physician` | `name` is the author's topic, verbatim; one kind can feed several named streams. This replaces the retired sub-type split | `s001` and `s002`, one `c` each (the current expect, unchanged) |
| `membership-events` | `bed_waits` over `engine__queue.waiters`, fields `[subject, priority]` | The waiting line as an append-only join/leave log, keyed by its queue; a member reference is the `subject_kind` / `subject_id` pair; an open interval gives a join and no leave | 3 events on owner `q002`: `p001` joins at 1×DAY; at 2×DAY `p002` joins, then `p001` leaves (join before leave); `p002` never leaves |
| `debezium-membership-events` | the same in Debezium | Insert-only rendering; `source.table` reports the base relation `engine__queue__waiters` unless `table_identity: topic` | `ts_ms` 1704153600000, then 1704240000000 twice |
| `kind-vocabulary` | `bed_waits` and `admissions_desk`, both over `engine__queue.waiters` with fields `[subject, priority]`, under `kind_labels: {engine__queue: bed_queue, patient: inpatient}`; only `admissions_desk` declares `kind_label: admissions` | An engine kind's name need never reach the wire: `kind_labels` relabels the envelope and the value cells, and `kind_label` overrides the envelope of its own stream alone. Two streams are needed for both labels to show, because `engine__queue` is never a member kind here | 6 events, 3 per topic, interleaved at each instant by event class, then stream name (`admissions_desk` first); `bed_waits` envelope `kind` is `bed_queue`, `admissions_desk`'s is `admissions`; `subject_kind` is `inpatient` in both |
| `membership-identity-only` | `bed_occupancy` over `bed.capacity__holders`, `fields: []` | `fields: []` is the presence signal: which bed was taken or freed, and when | `b001` join at 2×DAY, leave at 3×DAY |
| `membership-owner-where` | `north_ward_beds` and `south_ward_beds` over `bed.capacity__holders`, fields `[subject, claim]`, `where: {prop__ward: north}` / `{prop__ward: south}` | `where` on a membership stream reads the owner's constant columns through the parent lookup; an interval goes whole to the topic its owner satisfies and is wholly absent from the other. Both streams are needed: only `b001` (north) ever holds a patient, so north alone would equal the unfiltered stream | `north_ward_beds`: `b001`'s join at 2×DAY and leave at 3×DAY; `south_ward_beds`: the declared-but-empty topic |
| `multi-membership-streams` | `bed_waits` (waiters, `[subject, priority]`) and `bed_stays` (holders, `[subject, claim]`) | One patient's journey across two topics, ordered by one global `seq`: wait, then stay | 5 events; at 2×DAY the joins precede the leave, and the two streams' joins order by stream name |

The `queue.waiters`-to-`engine__queue.waiters` renames the triage ran on today's code
confirm the event counts. Each expect file is the engine's output reviewed by hand
against the world's story, not a transcript. `stream-where`, which already passes and
is not one of the seven, changes only its `where` key form (`prop__name`).
`membership-owner-where` moves from the triage's `team` rewrite to the bed world, so its
expect comes from the engine's run, reviewed as above.

**Decision 21: no new recipe for the any-kind pair.** The recipe world has no any-kind
reference. Adding one (an engine decision about a patient) would change the world under
every mode's recipes, which is section 5's scope. The pair is tested in the streaming
tests and shown on nhs' `engine__booking.supply`, a reference over three kinds, in the
real-emit check's configs.

### Fixtures and tests

**Decision 22: the row-state-events emits become conformant; the streaming adapter writes
no seeds.**

- The emits `tests/derivations/test_row_state_events.py` builds are rebuilt as
  conformant emits. At `base-format-15-20` 30 of its 53 emits fail conformance: 17 lack
  a creation seed (C11, C13; one of them also C6), 4 hold a records cell that is not
  the series' latest value (C6), 6 have no rows, so no `fork_path` (C8), and 1
  declares a `prop__` column with neither temporal attribute (C13's pairing clause, a
  shape the contract forbids on every records `prop__` column; its test goes). The
  other 2 are the same-instant-tie emits, non-conformant on purpose. Each tracked property's
  creation seed, a NULL one included, is written as scenario data, and each conformant
  emit asserts `assert_conformant`, following the versioned-intervals tests. Each tie
  emit pins `failing_checks` to the checks it breaks, as `_support/conformant.py`
  prescribes for a deliberately non-conformant emit. The shared `write_fold_emit` stays
  seedless: the point-in-time tests that also build on it are Doc 7's (`playback.md`
  § Forward constraints). This retires the row-state-events forward constraint (triage
  design item 6).
- The streaming tests' emit adapter stays seedless. Owner decision 2 says
  the builder derives shape, never values, and a seed is a value. The streaming engine
  tests test presentation, merge and selection over the rows they declare.
- The tests this doc adds for ordering, batching, the mixer feed and the pair are built
  conformant (the recipe world, or an emit asserted conformant), so their answers do not
  rest on a non-conformant shape.

**Rebuild before change.** The first sprint lands identical-output tests before the
engine changes:

- Golden JSONL and Debezium outputs captured from today's engine over a scenario set that
  covers the following, each across more than one batch boundary at the test's batch
  size:
  - same-instant events across streams (the stream-name tie-break);
  - `c` / `u` / `d` at one instant;
  - membership ties between identical rows;
  - render elections;
  - `where` on both shapes;
  - a `keys` election;
  - seek at a mid-tape `T`.
- A mixer tick script (play, lag, rate, mute, pause and unmute over two topics) whose
  per-tick released `seq` lists are captured from today's whole-run seeding.

The change must leave both byte-identical.

**The remaining test work** (triage causes 1 to 5 and 7):

- **Cause 1.** Configs and assertions move to `engine__queue.waiters` and
  `<owner>.capacity__holders`, member field `subject`; expected values follow.
- **Cause 2.** The notice code becomes `predicate-value-outside-domain`.
- **Cause 3.** `custom-stream-name` moves to `where`.
- **Cause 4.** The adapter passes kind and collection descriptions through the builder's
  declarations, as scenario data.
- **Cause 5.** The two zero-row membership tables declare their member kinds.
- **Cause 7.** The `init` tests move to new names; the collision tests go with the guard
  (Decision 18).

Every `where` in the tests moves to base column names (Decision 13).

**Decision 23: the ledger's carried entries.**

- The four `test_demo_presets` entries stay ledgered for section 5, which owns the
  format-15 demo bundles (triage Decision 6).
- The two Kafka CLI tests leave the ledger on the triage's file-sink evidence; CI's
  `kafka` job on the pushed commit confirms them (triage Decision 5).
- The test-file mypy errors are nits and are left alone (triage Decision 7).

### Forward constraints settled

| Constraint (raised by) | Settlement |
|---|---|
| Contract columns await the streaming port (streaming) | Decisions 12 to 15 |
| Streaming receives the any-kind pair from row-state-events (streaming) | Decision 15 |
| Streaming locates membership tables by name (streaming) | Decision 16 (and 18) |
| The stream recipes inherit the bed world (streaming; Doc 4) | Decision 20 |
| The row-state-events tests run on emits without creation seeds (streaming) | Decision 22 |
| Out-of-domain predicate values stay notices until every mode refuses together (dimensional) | Carried. Streaming keeps the notice; no mode refuses alone |
| Playback's constraints (positional selections, the any-kind pair in playback, `snapshot` ignoring `record_ids`, playback composing a membership name, seedless point-in-time tests) | Doc 7's. None touches `playback/stream.py` or `stream_render.py` (triage-verified) |
| Windowed peaks over their one-shots (incremental) | Not this doc's. Another session is working on it |

### Determinism

Same emit, same config and same code give identical output. This doc strengthens that:

- each stream's order, and each seek snapshot's, is total up to identical rows
  (Decisions 5 and 8), so output no longer depends on DuckDB's sort order among a
  corrupted emit's repeated events;
- the output does not depend on `batch_rows` or on DuckDB's thread count;
- the mixer stays non-deterministic in timing only, as designed, and its release
  sequence for a given tick script is deterministic (Claim 15).

### Real-emit check

**Decision 24: the cut and the check.** Three sprints, as the triage proposed:

1. **Bounded engine, mixer feed and file sink** (Decisions 3 to 11 and 25 to 28): the identical-output tests
   first, then the change. At acceptance, the security-logs `init` proposal's streamed
   JSONL is byte-identical (sha256) to the pre-change engine's output, and its peak and
   the `host` stream's peak are re-measured under the bound, on the host restarted with
   THP `madvise`.
2. **Format-15 presentation** (Decisions 12 to 19).
3. **Tests, recipes and fixtures** (Decisions 20, 22 and 23; triage causes 1 to 5 and 7).

The cut moves each ledgered test rewrite into the sprint whose behaviour it tests: the
engine, driver, mixer, notice, stream-playback and stream-CLI rewrites into sprint 1,
the presentation, election and `init` rewrites into sprint 2. Sprint 3 keeps the
recipes, the conformant row-state-events emits and the ledger closure (cut decision 1).

The real-emit check follows, before the fold.

The check runs on the reusable emits at
`~/.cache/forge-control/emits/5f64ab82/{security-logs,nhs}/bundle`, each invocation
through `~/.claude/handoffs/control2/gate --exclusive`, at the default thread cap
(`FABULEXA_FORGE_DUCKDB_THREADS` unset). Its configs live in scratch under the task's
handoff directory, outside both repos.

| World | Config | Shape |
|---|---|---|
| security-logs | `init` proposal, unedited | the four types (`account`, `fw_rule`, `host`, `server`) and the two engine kinds (`engine__decision`, `engine__pairing`) active; with the `keys` block it proposes |
| security-logs | authored state-changes | the proposal, with the `engine__decision` stream renamed `decisions` (properties including `subject`, a pair whose `references_kinds` is `[host]`) |
| security-logs | authored membership-events | `host_roles` over `host.roles__bound` (325,792 intervals) and `decision_bindings` over `engine__decision.bindings` (325,939) |
| nhs | `init` proposal, unedited | the ten types and the five engine kinds active (`engine__pairing` and `engine__waiter` have no rows: declared-but-empty topics) |
| nhs | authored state-changes | `bookings` over `engine__booking` with `properties: [subject, supply, status, rebooked_to]` (`supply` names three kinds; `rebooked_to` declares `references_kinds: []` and is `NULL` on every row), plus `theatre_bookings` with `where: {ref_kind__supply: operating_list}` (1,858 of 9,554 bookings) |
| nhs | authored membership-events | `consultant_holds` over `consultant.capacity__holders`, `patient_roles` over `patient.roles__bound`, and `waits` over `engine__queue.waiters` (empty at the pin: a declared-but-empty topic) |

It must show:

1. `fabulexa-forge validate` passes on both emits.
2. Every config streams with exit 0 in `--fmt jsonl --sink file --fast` and
   `--fmt debezium --sink file --fast`.
3. **Counts.** Each topic's event count equals an independent SQL count over the emit:
   - a kind stream: `c` = rows of the kind (selected), `d` = rows with `deactivated_at`
     set, `u` = distinct `(record_id, sim_time)` pairs among the `history` rows of its
     change scope's tracked properties with `sim_time` after the record's
     `created_sim_time`;
   - a membership stream: `join` = intervals, `leave` = closed intervals.
4. **Order.** Ordered by `seq`, the merged files run 1 to N with no gap and
   non-decreasing `event_sim_time`; Debezium `lsn` equals `seq`.
5. **Integrity.** Every published reference resolves to a record in the emit: fixed
   references, each `<p>` / `<p>_kind` pair (with `<p>_kind` among `<p>`'s
   `references_kinds`, and `<p>` the elected surface of a record of that kind), and each
   member pair. Every `theatre_bookings` event's `supply_kind` is `operating_list`, its
   `c` count is the 1,858 operating-list bookings, and `bookings` carries all three
   `supply_kind` values. `rebooked_to` and `rebooked_to_kind` are both `null`
   throughout.
6. **Determinism.** A second run of the security-logs authored state-changes config is
   byte-identical (sha256) in both formats.
7. **Stream playback.** On security-logs' authored state-changes config, at `T` the
   tape's midpoint:
   - `seek(T)` equals a full play over `[T + 1, end)` byte for byte after its snapshot
     phase;
   - the snapshot phase's `r` count equals the records live at `T` by SQL;
   - the Debezium render of the head's events equals the driver's file output (the
     driver adds no bytes).
8. **The mixer, headless.** The mixer verb is Kafka-only and Docker is not available
   here, so the check drives `seed_mixer_run` and `advance` through the library with a
   fake clock and an in-memory sink, at a speed that drains the tape:
   - its released `seq` order per topic equals the engine's;
   - a second run with one topic muted for the first half of the tape releases the same
     events once unmuted.
9. **Peak memory, every mode.** The DuckDB memory limit applies to every mode
   (Decision 28), so the check re-measures every mode under the default limit, not just
   streaming. It runs after the host restarts with THP set to `madvise`. Sprint 1's
   measurement sets Decision 28's memory-limit default; this run re-confirms it, and
   every peak in this doc is re-measured: the THP-`always` figures above are
   provisional. It also runs the six windowed drips of Doc 4's kit once each under the
   default (cut decision 6). On both emits it runs `export` with
   the dimensional and source `init`
   proposals and with `mode: base`, in addition to the streaming configs above. The
   peak RSS (`/usr/bin/time -v`) of every invocation is reported in GiB, including the
   `host` stream alone and items 7 and 8. Each report also records the host's THP
   setting as it stands (`/sys/kernel/mm/transparent_hugepage/enabled`: `always` at the
   probe pass, `madvise` expected after the restart), taken as the host has it, not
   changed. Every invocation must exit 0 and
   peak under 4 GiB. A failure under the limit or a peak over the bound is brought to
   control with the measurement.
10. **Profile.** Each topic's counts and a sample of after-images read sensibly for the
    domain:
    - lifecycle states are declared states;
    - each `<p>_kind` value is among `<p>`'s `references_kinds`;
    - in every after-image, `state__<L>` is `null` exactly when `run__<L>` is `"0"`
      (the contract: a never-started lifecycle; a terminal state is kept).

The probe pass ran the corrupted-emit probe on the recipe world, with `corrupt` and
`duplicate_rows` (exact, and with `mutation: {kind: case, form: upper}`) on
`records__patient`, `records__staff`, `records__bed`, `records__team`, `history` and two
membership tables. It prototyped the batched engine in scratch. It found:

- **Determinism.** Two runs are identical under today's engine and the prototype.
- **Ordering.** The prototype's tail puts the repeated events adjacent and in byte order
  (`NORA VEGA` before `Nora Vega`). Today's engine happens to give the other order.
- **Selection.** The semi-join neither drops nor multiplies. A spine repeating `s001`,
  and a membership owner `t001` repeated in `records__team`, give the same events as
  today's id-set filter.
- **Fold cardinality.** The count depends on the projection (Decision 5).
- **Mixer.** A randomized differential of today's whole-run seeding against the lazy
  feed shows no release difference. It covered 2,000 tick scripts over the fixture and
  both corrupted emits, with tied instants, lag up and down, rate 0 to 4, mute, pause
  and speed. Claims 16 and 18 held on every tick.
- **Batch size.** Output at `batch_rows` 1 equals the output at 8,192.
- **Repeated target under `record_index`.** The identity relation is `SELECT DISTINCT
  record_id, record_index` over the kind's own records table. A duplicated row with the
  same `record_index` therefore collapses and translates normally: under `keys: {staff:
  record_index}`, the duplicated `s001` renders as `"0"`. The elected-key guard raises
  `ElectedKeyDuplicate` only when the copies' elected values differ. Because the index
  reads one kind's table, a `record_id` repeated in another type's table cannot be
  mistranslated, and per-row translation looks up the kind the row names.

---

## Configuration

The stream configs keep their grammar. Two author-facing changes: `where` keys are base
column names (Decision 13), and an any-kind property publishes its kind column
(Decision 15).

```yaml
# custom-stream-name — one kind, two author-named topics
content: state-changes
streams:
  - name: cdc.nurse
    kind: staff
    where: {prop__staff_type: nurse}
    properties: [name]
  - name: cdc.physician
    kind: staff
    where: {prop__staff_type: physician}
    properties: [name]
```

```yaml
# membership-owner-where — occupancy by ward
content: membership-events
streams:
  - name: north_ward_beds
    membership: {kind: bed, property: capacity__holders}
    where: {prop__ward: north}       # the owner's constant column, through the parent lookup
    fields: [subject, claim]
  - name: south_ward_beds
    membership: {kind: bed, property: capacity__holders}
    where: {prop__ward: south}       # no south bed is ever held: declared-but-empty
    fields: [subject, claim]
```

```yaml
# kind-vocabulary — no engine kind name on the wire
content: membership-events
kind_labels:
  engine__queue: bed_queue
  patient: inpatient
streams:
  - name: bed_waits                 # envelope kind: bed_queue
    membership: {kind: engine__queue, property: waiters}
    fields: [subject, priority]
  - name: admissions_desk
    membership: {kind: engine__queue, property: waiters}
    fields: [subject, priority]
    kind_label: admissions          # this stream's envelope only; beats kind_labels[engine__queue]
```

```yaml
# an any-kind pair, selected by the kind it names (nhs)
content: state-changes
streams:
  - name: theatre_bookings
    kind: engine__booking
    properties: [supply]                    # publishes supply and supply_kind
    where: {ref_kind__supply: operating_list}
    rename: {supply: slot}                  # → slot, slot_kind
```

`init`'s proposal for a type with no properties, for an engine kind, and one entry of
the commented membership alternative:

```yaml
streams:
  - name: ward              # a type that declares no property
    kind: ward
    properties: []
  # <the engine kind's registry description>.
  - name: engine__queue     # an engine kind: active, named by its kind
    kind: engine__queue
    properties:
      - serves
# content: membership-events
# streams:
#   - name: <name this stream>
#     membership: {kind: bed, property: capacity__holders}
#     fields:               # every element field of the located table
#       - subject
#       - claim
```

| Field | Type | Required | Change |
|---|---|---|---|
| `streams[].where` (both shapes) | map of base column name → `PredicateValue` | No | Keys are `prop__<p>`, `origin`, `origin_number` or `ref_kind__<p>` of the subject (owner) kind; a bare property name is refused |
| `streams[].properties` | list of bare property names | Yes | An any-kind name publishes `<p>` and `<p>_kind` |
| `streams[].rename` | map | No | A key `<p>` of an any-kind property renames the pair |
| `kind_labels` | map | No | Also relabels `<p>_kind` values |

## Interface Contracts

### Functions: reader

```python
def query_batches(
    self,
    sql: str,
    parameters: tuple[object, ...],
    batch_rows: int,
) -> "Iterator[list[tuple[object, ...]]]":
    """Execute a read-only SELECT and yield its rows in batches, on its own cursor.

    The batched read surface over the emit's DuckDB, beside the row-tuple
    `query` and the columnar `query_arrow`. Lazy: nothing executes until the
    first batch is pulled. The statement then runs on a cursor opened for this
    call alone on the emit's database, so several batched answers read
    concurrently and the emit's own connection stays free for `query`. Rows
    and values are exactly what `query` returns for the same statement, in the
    statement's result order, at most `batch_rows` per batch; the last batch
    may be shorter and no batch is empty. The cursor opens at the first pull
    and runs under the emit connection's session state as it stands then:
    the registered render functions, and the connection's session zone,
    which this call copies onto the cursor before executing (a DuckDB
    cursor does not inherit session settings). The cursor
    is closed when the answer is exhausted, when the iterator is closed, or
    when it is collected; closing or collecting an answer after the emit
    was closed does nothing and raises nothing.

    Args:
        sql: A read-only SELECT against run.duckdb.
        parameters: Positional bind parameters; the empty tuple when none.
        batch_rows: The most rows per batch; a positive integer.

    Returns:
        An iterator of row batches, each a non-empty list of tuples.

    Raises:
        RunDatabaseError: The statement fails to execute or a fetch fails
            (raised from the pull that failed), or the emit was closed
            before that pull.
    """
```

`open_emit` gains two environment settings beside `FABULEXA_FORGE_DUCKDB_THREADS`, both
passed in the DuckDB connect config (Decision 28):

| Variable | Default | Invalid value |
|---|---|---|
| `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` | set from the re-measurement after the THP `madvise` restart (Decision 28) | DuckDB refuses the size string: `RuntimeEnvironmentError` |
| `FABULEXA_FORGE_DUCKDB_TEMP_DIR` | `<tempfile.gettempdir()>/fabulexa-forge-duckdb-<pid>`, created on the process's first open, removed at process exit | not creatable: `RuntimeEnvironmentError` |

A `RunDatabaseError` raised for DuckDB's `Out of Memory Error` names
`FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`.

### Functions: derivations

```python
def build_row_state_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
) -> str: ...

def build_membership_events_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: "Sequence[str]",
    *,
    ordered: bool,
) -> str: ...

def build_state_at_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
    *,
    ordered: bool,
) -> str: ...
```

Each docstring gains one `Args` entry: "`ordered`: True returns the statement with its
declared `ORDER BY`, byte-identical to the builder's text before this option existed;
False returns the same statement without its trailing `ORDER BY`, for a caller that
states the order at its own outermost `SELECT`. Required: every caller states it." The
row and column contracts are otherwise unchanged.

### Runtime types: streaming

```python
@dataclass(frozen=True)
class StreamResolution:
    """The eager business-rule pass's resolved outputs for one (emit, config).

    A pure function of (emit sidecar, config): the pass reads no emit rows.
    """

    fork_path: str
    """The resolved single branch's fork_path."""
    election: "Election"
    """The resolved message-key election."""
    identity_by_stream: "Mapping[str, IdentityProjection]"
    """Every stream's gated identity projection, by stream name."""
    kind_vocabulary: "Mapping[str, str]"
    """The resolved config-level kind -> label map."""
    selection_sql_by_stream: "Mapping[str, str | None]"
    """Every stream's selection-spine SELECT (record_id over the subject kind,
    owner kind for a membership stream), composed by the engine as a
    semi-join; None when the stream declares no `where`."""
```

### Functions: streaming

```python
def resolve_stream_selection(
    sidecar: "Sidecar",
    fork_path: str,
    stream: "StreamDeclaration",
    notice_sink: "NoticeSink",
) -> str | None:
    """Resolve one stream's `where` to its selection-spine SQL.

    Each key resolves to a records column of the subject kind (the owner kind
    on a membership stream) by its base column name: `prop__<p>` of class
    constant, `origin`, `origin_number`, or `ref_kind__<p>` beside a constant
    any-kind `<p>`. Each element is cast to the column's sidecar type at
    resolution time. An element outside the column's declared domain draws
    one `predicate-value-outside-domain` notice; keys in config order,
    elements in declared order. Reads the sidecar only.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the out-of-domain notices.

    Returns:
        The spine's `SELECT "record_id" …`, or None when the stream declares
        no `where`.

    Raises:
        StreamWhereColumnUnresolved: A key is not one of the four addressable
            forms on the subject kind.
        StreamWhereNotConstant: A `prop__<p>` key's class is not constant, or
            a `ref_kind__<p>` key's sibling's class is not constant.
        StreamWhereValueUncastable: An element does not cast to the column's
            sidecar type.
    """


def iter_resolved_stream_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    start: int | None,
    end: int | None,
) -> "Iterator[StreamEvent]":
    """Yield bounded events under a pre-resolved eager pass, reading lazily.

    Each declared stream is one query (its fold, its render elections, its
    selection semi-join, ordered by the stream's order key at the outermost
    SELECT) read through `Emit.query_batches`. The streams merge on
    (event_sim_time, event_class, stream_name, record_id), stable within a
    stream, and seq is stamped 1, 2, … over the in-scope events. Pure row
    selection by [start, end): every surviving event, seq included, is
    byte-identical to its (None, None) self; the first event of a bounded ask
    carries seq = 1 + N, N the in-scope events strictly before start.
    Reading stops at the first event at or past `end`, and every cursor the
    answer opened is released when it stops, is exhausted, or is closed. No
    cursor opens before the first pull. Emits no notices and re-runs no
    gates.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None (raw-ns ts).
        resolution: The pair's own eager-pass result.
        start: Inclusive lower bound (ns), or None for tape start.
        end: Exclusive upper bound (ns), or None for tape end.

    Returns:
        An iterator of StreamEvent in canonical order.

    Raises:
        RunDatabaseError: A stream's query fails, raised from the pull that
            ran it.
    """


def iter_resolved_snapshot_events(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    resolution: StreamResolution,
    at_sim_time: int,
) -> "Iterator[StreamEvent]":
    """Yield the seek snapshot phase: one 'r' event per record live at T per
    covering stream, ordered (stream_name ASC, record_id ASC).

    state-changes content: per stream, in stream-name order, the state-at
    relation at horizon T + 1, its render elections applied as on the live
    fold, filtered in SQL to rows active at T and to the
    stream's selection, ordered by record_id (then, for a kind whose
    records table repeats a record_id, by each after-image column in fold
    column order, as VARCHAR, NULLS FIRST), read through
    `Emit.query_batches`. Each 'r' carries seq = N (the in-scope events with
    event_sim_time <= T, counted by the engine's bounded iterator to T + 1,
    whose cursors are released before the first snapshot row is read),
    event_sim_time = T, ts = T rendered under `anchor`, and the record's
    published image at T exactly as a 'c'/'u' image renders, the any-kind
    pair included. membership-events content: yields nothing. Lazy; no
    notices.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        resolution: The pair's own eager-pass result.
        at_sim_time: The snapshot position T (ns), inclusive.

    Returns:
        An iterator of 'r' StreamEvents, possibly empty.

    Raises:
        RunDatabaseError: A query fails, raised from the pull that ran it.
    """


def resolve_stream_output_columns(
    sidecar: "Sidecar",
    kind: str,
    properties: "Sequence[str]",
    rename: "Mapping[str, str] | None",
    identity: IdentityProjection,
) -> list[OutputEntry]:
    """Resolve a kind-shaped stream's after-image entries.

    The single naming authority. Order: published identity surfaces in
    sidecar column order, then the selected properties in the column-order
    producer's order. An any-kind `prop__<p>` yields `<p>` (or its rename
    target `<r>`) and the following `ref_kind__<p>` yields `<p>_kind` (or
    `<r>_kind`); every output key, the kind columns included, is claimed
    through the one collision check.

    Args:
        sidecar: The typed sidecar.
        kind: The stream's records kind, bare.
        properties: The stream's declared projection, bare names.
        rename: The stream's rename map, or None.
        identity: The stream's resolved, gated identity projection.

    Returns:
        Ordered OutputEntry list, the one list the after-image keying, the
        JSONL renderer, and the Debezium value schema all consume.

    Raises:
        StreamRenameUnresolvable: A rename key names neither a selected
            property nor a published surface (a `<p>_kind` key included).
        StreamOutputNameCollision: Two output keys collide, or one collides
            with a published identity key.
    """


def generate_stream_init_config(emit: "Emit", notice_sink: "NoticeSink") -> str:
    """Generate a commented candidate StreamConfig YAML from an emit's registries.

    A pure function of (emit, code version). Every records kind is one
    active kind stream named by its kind, types in type-name order then
    engine kinds in name order, each with every non-slice_only property
    block-listed, or `properties: []`; then the `keys` menu; then a fully
    commented membership-events alternative with one entry per collection
    (owners in the order above, each owner's collections in the order
    `Sidecar.membership_tables` returns them), each with a placeholder name
    the author replaces and its element fields, or `fields: []`. Annotated through the emit's documentation view. The active
    part, unedited, parses into a valid StreamConfig and streams clean on a
    conformant emit.

    Args:
        emit: An open, version-gated emit.
        notice_sink: Receives one 'slice-only-column-omitted' notice per
            omitted column, one per omitted any-kind pair.

    Returns:
        The candidate config YAML.

    Raises:
        StreamInitNothingToStream: The emit carries no records kind.
        ReaderError: Sidecar access failures surface unchanged.
    """
```

### Runtime types and functions: the mixer

```python
@dataclass
class MixerFeed:
    """A single-pass reader over the engine's merged events with one event of
    lookahead, mutated in place by fill_buffers."""

    events: "Iterator[StreamEvent]"
    """The engine's merged iterator (global seq order)."""
    head: "StreamEvent | None"
    """The next unread event, or None once the engine is exhausted."""


def fill_buffers(
    feed: MixerFeed,
    buffers: "dict[str, deque[StreamEvent]]",
    through_sim_time: int,
) -> None:
    """Move every feed event with event_sim_time <= through_sim_time into its
    topic's buffer, in feed order, leaving the first later event as the head.

    Args:
        feed: The run's feed; advanced in place.
        buffers: Per-topic FIFO buffers; appended in place.
        through_sim_time: The inclusive fill bound (the master frontier).

    Raises:
        RunDatabaseError: A batch read fails.
        ExportError: The engine's merge raised on a kind's first use
            (ElectedKeyDuplicate), unchanged.
    """


def seed_mixer_run(
    emit: "Emit",
    config: "StreamConfig",
    anchor: "EffectiveAnchor | None",
    transport: Transport,
    notice_sink: "NoticeSink",
) -> "tuple[MixerFeed, dict[str, deque[StreamEvent]], ControlState, FrontierState]":
    """Resolve the streams, prime the feed and build the initial mixer state.

    Runs the engine's eager pass (iter_stream_events), wraps its iterator in a
    MixerFeed and primes the head by reading the first event, so the stream
    queries execute here, in synchronous setup, before serving. Creates an
    empty FIFO buffer for every topic of build_topic_set(config), and a
    ControlState and FrontierState exactly as before. Holds no event but the
    head.

    Args:
        emit: The open emit.
        config: The validated streaming configuration.
        anchor: The resolved effective anchor, or None.
        transport: The launch transport from the mixer-verb flags.
        notice_sink: Passed through to the eager pass.

    Returns:
        (the primed feed, the empty per-topic buffers, the seeded
        ControlState, a fresh FrontierState).

    Raises:
        ExportError: The engine's eager pass failed, unchanged.
        RunDatabaseError: Priming the feed failed.
    """


def advance(
    feed: MixerFeed,
    buffers: "dict[str, deque[StreamEvent]]",
    control: ControlState,
    frontier: FrontierState,
    delta_real_seconds: float,
) -> "list[StreamEvent]":
    """Advance the frontier and per-topic edges by one tick; return released events.

    Synchronous; no clock and no sleep. Reads beyond the feed's lookahead are
    its only I/O, and the return value is a function of the inputs and the
    feed's contents. Unchanged arithmetic: when paused, nothing advances and
    the list is empty. The initialization tick (frontier None, playing) starts
    the frontier at the smallest event_sim_time among the feed's head and the
    non-empty buffers' heads (none: the frontier stays None, nothing
    releases) and each edge at frontier - lag. A later playing tick advances
    the frontier by speed × delta and each non-muted edge by rate × the
    frontier's advance, clamped to [previous edge, frontier - lag]. After the
    frontier is set or advanced, fill_buffers(feed, buffers, frontier) runs;
    then every topic, in control.topics order, releases its head events with
    event_sim_time <= its edge.

    Args:
        feed: The run's feed; advanced in place.
        buffers: Per-topic FIFO buffers; filled and popped in place.
        control: The current operator state (read only).
        frontier: The evolving frontier / edge / delivery-edge state.
        delta_real_seconds: Measured real seconds since the previous tick.

    Returns:
        The events released on this tick, in release order.

    Raises:
        RunDatabaseError: A fill's batch read fails.
        ExportError: A fill's engine merge raised (ElectedKeyDuplicate),
            unchanged.
    """


async def schedule_releases(
    feed: MixerFeed,
    buffers: "dict[str, deque[StreamEvent]]",
    control: ControlState,
    frontier: FrontierState,
    sink: "Callable[[StreamEvent], Awaitable[None]]",
    sleep: "Callable[[float], Awaitable[None]]",
    monotonic: "Callable[[], float]",
    tick_seconds: float,
) -> None:
    """Drive the release loop until the feed is exhausted and every buffer is empty.

    As before, with the termination check at the top of each tick: return
    when feed.head is None and every buffer is empty. A zero-event emit
    returns before advance is ever called. A run that never drains (a
    permanently muted topic, a launch left paused) runs until cancelled.

    Args:
        feed: The run's feed.
        buffers: Per-topic FIFO buffers.
        control: The mutable operator state, re-read every tick.
        frontier: The evolving frontier / edge state.
        sink: Async per-event delivery callable.
        sleep: Async sleep of N real seconds.
        monotonic: Monotonic real-clock reading in seconds.
        tick_seconds: The release-loop tick quantum in real seconds.

    Returns:
        None, once drained.

    Raises:
        RunDatabaseError, ExportError: Raised by advance's fill; the task
            fails and serve's existing failure path shuts the server down
            and re-raises it (Decision 26).
    """
```

`MixerRunState` carries the feed beside the buffers. Serve closes the feed's iterator
at shutdown, after the release task has ended or been cancelled (Decision 26). `derive_meters` keeps its formula:
`backlog` is `len(buffers[topic])`, which now means the events at or before the frontier
that the topic has not released.

## Validation Rules

### Parse-Time (Pydantic)

No new model validators. The docstrings of `KindStream.where` and `MembershipStream.where`
state the base-column key forms, and the `properties` and `rename` docstrings state the
any-kind pair (the config-docstring convention).

### Business Rules

| Rule | Checks | Error Message |
|---|---|---|
| `StreamWhereColumnUnresolved` | Each `where` key is `prop__<p>`, `origin`, `origin_number` or `ref_kind__<p>` of the subject (owner) kind | `"stream '{name}': where key '{key}' is not a records column of kind '{kind}' that row selection can read"` |
| `StreamWhereNotConstant` | A `prop__<p>` key is class `constant`; a `ref_kind__<p>` key's `<p>` is class `constant` | `"stream '{name}': where key '{key}' is not creation-constant ({class})"` |
| `StreamWhereValueUncastable` | Unchanged; literals typed by the column (`origin_number` `BIGINT`) | unchanged |
| `StreamRenameUnresolvable` | Unchanged; `<p>_kind` is not a key | unchanged |
| `StreamOutputNameCollision` | Also claims each `<p>_kind` / `<r>_kind` | unchanged |
| `MembershipResolvable` (`ExportError`) | `Sidecar.membership_table(K, p)` locates an entry | `"stream '{name}': membership '{K}.{p}' has no membership table in this emit"` |
| `StreamPropertySliceOnly` | Unchanged; an any-kind `slice_only` property takes its kind column with it | unchanged |

`init`'s name-collision rule is removed (Decision 18). Its active names are type names.

## Abilities this doc removes

None. Consumer-visible changes that remove nothing:

- A streaming `where` keyed by a bare property name is refused; the same selection is
  written `prop__<p>` (Decision 13).
- An any-kind property's after-image gains `<p>_kind`, and under a non-`record_id`
  election `<p>` renders the elected surface of the kind its row names (Decision 15).
- The mixer's `backlog` meter counts held-back events rather than every unreleased event
  (Decision 11).
- On a corrupted emit with repeated kind events, their order is now deterministic
  (Decisions 5 and 8).
- A seek `r` image under a stream `render` map carries the rendered values a `c`/`u`
  image carries, where today it carries the raw codec text (Decision 8).
- A stream head's open reads no rows; a database error in a `where` selection's read
  surfaces at the first pull (Decision 6).
- On a corrupted emit, the mixer's `ElectedKeyDuplicate` (or a database error) can now
  stop a run mid-way instead of at launch (Decision 26).
- Stream recipes change their story and names.
- Every mode's DuckDB work runs under a memory limit (default set after the
  re-measurement) and spills to a
  per-process temp directory. A query that cannot finish within the limit fails with a
  `RunDatabaseError` that names `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`, where today it
  would use more memory. The real-emit check measures every mode under the default
  (Decision 28).

## Forward constraints introduced

- **On a corrupted emit, a kind stream's event count depends on its projection.** The
  row-state-events fold joins `records__<kind>` again on `record_id` only when the
  projection needs a current-value property or `presentation_id`. A duplicated records
  row then yields `n²` `c` events and `n` `u` events per instant, against `n` and 1
  without the join (Decision 5). "The injected duplicate, carried" holds only for the
  unjoined shape. The fold is shared with source's event log and Doc 7's playback
  events, so this doc leaves its cardinality alone. *Retirement trigger:* the corrupters
  port (Doc 6), which carries each records row once whatever the projection
  ([`corrupters.md`](../corrupters.md) § Forward constraints).
- **A membership feed orders same-instant events by field values, not by the engine's
  join order.** Source's event log and streaming's membership events both order a
  same-owner, same-instant tie by element values, and neither publishes `join_index`. A
  consumer replaying a queue therefore cannot recover the engine's order among
  simultaneous joins. *Retirement trigger:* the queue-state export design (stage 5),
  which decides for both modes whether a feed carries join order.

## Claims

Every rule above that a test or the real-emit check can decide.

**Bounded engine (§ Bounded memory in the streaming engine)**

1. On the golden scenario set, JSONL and Debezium output after the change is
   byte-identical to the captured pre-change output, `seq` and `lsn` included.
2. `Emit.query_batches` is lazy (no statement runs before the first pull), returns the
   rows `query` returns, in order, in batches of at most `batch_rows`, none empty, and
   closes its cursor on exhaustion and on `close()`; closing an answer after the emit is
   closed raises nothing. Under a process zone (`TZ=UTC`) that differs from the pinned
   zone (`America/New_York`), `current_setting('TimeZone')` read through it is the
   pinned zone, and an `instant` render with `grain: minute` at an 1880-01-01 New York
   anchor equals the same statement through `query` (Decision 25).
3. Two `query_batches` answers on one emit read interleaved, with `query` calls between
   pulls, and each returns its full result.
4. A failing statement raises `RunDatabaseError` from the first pull; a pull after the
   emit is closed raises `RunDatabaseError`.
5. The engine reads no stream through `Emit.query`: each per-stream fold and each
   snapshot state-at read goes through `query_batches`. Its only `Emit.query` reads at
   pull time are the identity indexes and Decision 28's one-row repeat check per kind
   stream.
6. Streaming output at `batch_rows` 1 equals the output at the engine's batch size, on
   the golden scenarios and on a corrupted emit.
7. On the recipe world with `staff` row `s001` duplicated as `duplicate_rows` with
   `mutation: {kind: case, form: upper}` on `prop__name` writes it (built with the fixture
   builder; the corrupter is Doc 6's), a stream over `staff` with
   `properties: [name]` gives byte-identical output on two runs. Its repeated `s001`
   `c` events are adjacent, every `NORA VEGA` image before every `Nora Vega` image
   (bytewise order). A `seek` at `T = 50`, where `s001` is live, orders its repeated
   `r` events the same way (Decision 8).
8. A stream with `where` composes the selection as a semi-join, and its output equals
   the pre-change output. On the emit of Claim 7, `where: {prop__staff_type: nurse}`,
   whose spine repeats `s001`, gives exactly the `s001` events of the unselected
   `staff` stream. On the recipe world with `team` row `t001` duplicated, a membership
   stream over `team.capacity__holders` with `where: {prop__name: Alpha}` gives each of
   `t001`'s holder intervals once per membership row, not once per owner row.
9. Opening a stream head over a config with `where` executes no statement against
   `run.duckdb` (a counting wrapper over the emit's query surfaces sees none), and
   still raises every eager-pass rule and notice at open.
10. A bounded `events(start, end)` stops at the first event at or past `end` (a counting
    wrapper sees no fold row after it), and its events equal the corresponding slice of
    the whole-tape output.
11. `seek(T)`'s snapshot phase equals the pre-change snapshot phase on the golden seek
    case (a config with no `render` map), and `seek(T)` after its snapshot equals
    `events(T + 1, None)`. Under `render: {capacity__units: {instant: timestamptz}}`
    on the recipe world's `team`, `t001`'s seek `r` image at its creation instant
    equals its `c` image (Decision 8).
12. Two outstanding answers of one stream head, pulled alternately, each equal their
    independently pulled selves.
13. On security-logs' `init` proposal, sprint 1's JSONL output is byte-identical
    (sha256) to the pre-change engine's. The run's peak and the `host` stream's peak are
    each under 4 GiB (4,194,304 kB), as `/usr/bin/time -v` reports maximum resident set
    size, on the host restarted with THP `madvise`, under `gate --exclusive` at the
    default thread cap and the default DuckDB memory limit, with both `--sink stdout`
    and `--sink file --fast`.

**The mixer (§ How stream playback and the mixer inherit the bound)**

14. `seed_mixer_run` returns empty buffers and a primed feed whose head is the engine's
    first event; an eager-pass error raises from it unchanged.
15. For the captured tick script (play, lag, rate, mute, pause and unmute over two
    topics), the per-tick released `seq` lists equal the pre-change lists.
16. After every tick, every buffered event has `event_sim_time` at or before the
    frontier, and every feed event at or before the frontier has been moved into a
    buffer.
17. `schedule_releases` returns when the feed is exhausted and the buffers are empty,
    and returns before any `advance` on a zero-event emit. An engine error raised by a
    fill (a failing batch read, or `ElectedKeyDuplicate` on a kind's first use) fails
    the release task and is re-raised by the serve call after shutdown, and the feed's
    cursors are released at shutdown (Decision 26).
18. `backlog` is 0 for every topic before the first play tick and after the drain, and
    for a muted topic it equals its events in `(edge, frontier]`.

**Presentation (§ Engine-written columns, § The any-kind reference pair, § Membership
tables through the reader)**

19. A stream selecting an any-kind `<p>` publishes `<p>` then `<p>_kind`, adjacent, in
    the JSONL after-image and the Debezium value schema; both `null` when the reference
    is `NULL`.
20. Under a `record_index` election on the named kind, `<p>` renders that kind's
    `record_index` per row, for rows naming two different kinds in one stream.
21. `kind_labels` relabels `<p>_kind`; a per-stream `kind_label` does not.
22. `rename: {<p>: <r>}` yields `<r>` and `<r>_kind`; a `rename` key `<p>_kind` is
    `StreamRenameUnresolvable`; an author property `<p>_kind` selected beside `<p>` is
    `StreamOutputNameCollision`.
23. A seek `r` event carries the same pair as a same-instant `c`/`u` image, and the
    same rendered values under the stream's `render` map (Decision 8).
24. `where: {origin: …}`, `{origin_number: …}`, `{ref_kind__<p>: …}` and
    `{prop__<p>: …}` each select exactly the satisfying records' events, on a kind stream
    and on a membership stream's owner.
25. A bare-property `where` key, a `<p>_kind` key, an element-field key and a
    `record_id` key each raise `StreamWhereColumnUnresolved`; a `ref_kind__<p>` key
    beside a tracked `<p>` raises `StreamWhereNotConstant`.
26. An `origin` value outside the type's origin ids, and a `ref_kind__<p>` value
    outside `references_kinds`, each draw one `predicate-value-outside-domain` notice
    and no error.
27. A membership stream over a table whose property contains `__`
    (`capacity__holders`) and one over an engine-kind owner (`engine__queue`,
    `waiters`) both resolve, validate and stream; an absent collection raises the
    `MembershipResolvable` message naming `'{K}.{p}'`.
28. No streaming module composes a membership table name; streaming's reference-field
    lookup is the reader's `membership_reference_fields`.
29. Engine-written lifecycle, capacity and parent-link columns selected in `properties`
    publish under their property names; `entered__<L>` of class `slice_only` is refused
    in `properties` and omitted by `init` with one notice.

**`init` (§ `init --mode streaming`)**

30. The unedited `init` proposal over the recipe world and over the spanning fixture
    parses and streams with exit 0.
31. A type with no properties is proposed `properties: []`, and a collection with no
    element fields `fields: []`. Uncommenting the membership alternative and naming its
    entries yields a config that loads (triage cause 6).
32. Active streams are exactly the records kinds, each named by its kind: the types in
    type-name order, then the engine kinds in name order. No active stream is
    commented out, and every membership entry's `name` is a placeholder the loader
    refuses.
33. Each collection appears in the commented alternative, enumerated through the
    reader's locator, with a placeholder name; no proposed line names `<K>_<p>`.
34. A slice-only any-kind property draws one notice and neither column is proposed.

**Recipes and fixtures (§ The stream recipes, § Fixtures and tests)**

35. Each of the seven rewritten recipes loads and runs, and its events match its expect
    file, with the counts Decision 20's table states.
36. No stream recipe names an engine kind as a stream `name`, and every streaming
    recipe's `where` uses base column names.
37. Each row-state-events test emit passes `assert_conformant`, except the
    same-instant-tie emits, which pin `failing_checks` to the checks they break, and
    every row-state-events test passes on its emit.
38. The port ledger has no `streaming` area and no in-scope `cli`, `recipes` (stream
    recipes) or stream-playback entry; the four `test_demo_presets` entries remain;
    `make check` reports no unexpected pass and no failure.
39. The two Kafka CLI tests pass in CI's `kafka` job on the pushed commit.

**Real-emit check (§ Real-emit check)**

40. `validate` passes on both emits, and every check config streams with exit 0 in
    both formats.
41. Every topic's event count equals the independent SQL count for its shape
    (§ Real-emit check, item 3).
42. The merged output is `seq` 1 to N with no gap and non-decreasing `event_sim_time`,
    and Debezium `lsn` equals `seq`.
43. Every published reference resolves. On nhs, every `theatre_bookings` event's
    `supply_kind` is `operating_list`, with 1,858 `c` events. `bookings` carries all
    three `supply_kind` values, each `supply` the elected surface of a record of that
    kind. `rebooked_to` and `rebooked_to_kind` are `null` together.
44. A second run of the security-logs authored state-changes config is byte-identical in
    both formats.
45. On security-logs, `seek(T)` at mid-tape equals the full play over `[T + 1, end)`
    after its snapshot; its `r` count equals the live records at `T`; the head's
    Debezium render equals the driver's file output.
46. The headless mixer releases each topic's events in the engine's order, and the
    muted-then-unmuted run releases the same events.
47. On the host restarted with THP `madvise`, the check's report lists the peak RSS in
    GiB of every invocation under the default DuckDB memory limit, with the host's THP
    setting, and confirms the default sprint 1's measurement chose. That covers every mode
    (dimensional, source and base `export`, and streaming) on both emits, the `host`
    stream alone included. Every invocation exits 0 and every peak is under 4 GiB.
48. The profile's lifecycle states are declared states, and each `<p>_kind` value is
    among `<p>`'s `references_kinds`. In every after-image, `state__<L>` is `null`
    exactly when `run__<L>` is `"0"`.

**File sink (Decision 27)**

49. The unpaced file sink's files are byte-identical to the pre-change files, in both
    formats, on the golden scenarios. A declared topic with no events still gets an
    empty file. A test sink that records every write sees each topic's lines written
    before the iterator is exhausted: the first line is written before the second event
    is pulled.

**One sort, conditional tail, memory limit (Decision 28)**

50. For each of `build_row_state_events_sql`, `build_membership_events_sql` and
    `build_state_at_sql`, the text with `ordered=True` equals the pre-change text,
    captured as a golden over the recipe world's kinds and collections and the spanning
    fixture. With `ordered=False` the text is the `ordered=True` text minus its trailing
    `ORDER BY` clause. Every caller other than streaming passes `ordered=True`, and its
    suite passes unchanged (ledgered entries stay ledgered):
    - source's event log: `tests/exporters/source/test_events_render.py`,
      `test_windowed_event_log.py`, `test_value_election_events.py`;
    - playback: `tests/playback/test_events.py`, `tests/playback/test_snapshot.py`;
    - base's renders: `tests/exporters/base/test_renders.py`;
    - the derivations: `tests/derivations/test_row_state_events.py`,
      `test_membership_events.py`, `test_state_at.py`, `test_any_kind_pair.py`,
      `test_as_of_rule.py`.
51. Each streaming per-stream query and each seek snapshot query has exactly one
    `ORDER_BY` operator in its `EXPLAIN` plan.
52. On the recipe world, no kind stream's order key carries an after-image column. On
    Claim 7's emit, the `staff` stream's key carries the tail and the `patient` stream's
    does not; output equals the unconditional-tail output on both emits.
53. `open_emit` sets `memory_limit` to Decision 28's default (the value recorded after
    the re-measurement) and `temp_directory` to the per-process
    directory by default, and to the overrides when
    `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` and `FABULEXA_FORGE_DUCKDB_TEMP_DIR` are set. A
    cursor reads the same `memory_limit`. Two emits opened on one database in one
    process both open. An invalid size raises `RuntimeEnvironmentError`. Streaming
    output on the golden scenarios is byte-identical at a 10 MiB limit (forcing spill)
    and at the default.
