# Streaming Mixer

The headless correctness core of the FabulMixer live-performance driver: a
deliberately operator- and wall-clock-driven release scheduler that replays a finished
base emit as a live, mixable feed. It is a *sibling* of `pace_events`, not an extension
— where the pacer is a pure generator that releases every event in global `seq` order on
one fixed clock and is byte-identical, the mixer carries a mutable operator clock and
per-topic release edges, so an operator can `play` / `pause` / re-speed the master
transport and lag, rate-limit, or mute each topic independently mid-run. It perturbs
**delivery timing only** — never an event's value, `seq`, or `event_sim_time` — and
within a topic preserves release order; *across* topics it deliberately breaks global
`seq` order, because per-topic lag is out-of-order arrival, which is the point. The
streaming exporter is documented in [`streaming.md`](streaming.md) and the determinism-
preserving pacer in [`streaming-pacing.md`](streaming-pacing.md); this doc owns the
mixer's mutable state, its frontier release scheduler, and its pure-core / async-shell
contract.

**Source:**
[`exporters/streaming/mixer/scheduler.py`](../../src/fabulexa_forge/exporters/streaming/mixer/scheduler.py)
(`Transport`, `TopicDials`, `ControlState`, `FrontierState`, `MixerFeed`, `seed_mixer_run`,
`fill_buffers`, `advance`, `schedule_releases`), consuming the streaming engine
([`engine.py`](../../src/fabulexa_forge/exporters/streaming/engine.py):
`iter_stream_events`, `build_topic_set`) and `StreamEvent`
([`types.py`](../../src/fabulexa_forge/exporters/streaming/types.py)) unchanged.
Tests:
[`tests/exporters/streaming/test_mixer.py`](../../tests/exporters/streaming/test_mixer.py),
[`tests/exporters/streaming/test_mixer_feed.py`](../../tests/exporters/streaming/test_mixer_feed.py).

## Boundary

- **Input.** A `MixerFeed` — the engine's merged `iter_stream_events` iterator with
  one event of lookahead — per-topic FIFO buffers of `StreamEvent` filled from it only
  as far as the master frontier, a mutable `ControlState` (the operator dials), and an
  evolving `FrontierState`. Real time and delivery enter
  `schedule_releases` only through three injected callables — `monotonic`, `sleep`, and
  an async `sink` — so the loop is fully deterministic under fakes, exactly as the pacer
  is.
- **Output.** The same `StreamEvent` objects, unmodified, delivered to the async `sink`
  one at a time. The scheduler consumes each event by its `topic` (the dial / buffer key)
  and `event_sim_time` (the event-time key) and treats every other field as opaque
  payload; it reads, rewrites, and renders nothing else. It also exposes the read-only
  derived state — per-topic buffer depth (backlog), per-topic delivery edge, the master
  frontier — for a meters surface to render.
- **Reads only through the engine.** The mixer opens no `run.duckdb`, parses no
  `base.json`, and adds no coupling to the bundle: `seed_mixer_run` reaches the emit
  solely through `iter_stream_events` and `build_topic_set`, which read through the one
  base reader.
- **No config envelope, no Pydantic model, no new error class.** `ControlState` is
  *runtime* state layered over an existing `StreamConfig`, not config; it has no YAML
  surface. Every failure is the engine's own, left unwrapped for the caller: its eager
  validation (`ExportError`) and an unmarked bundle's `ElectedKeyDuplicate` from the
  identity pre-pass at seed, and during a fill a batch read's `RunDatabaseError`.
- **Does not touch the pacer or `fabulexa-forge stream`.** `pace_events` and the streaming CLI
  verb stay deterministic and byte-identical; the mixer adds nothing to them and depends
  on none of their timing.

## Semantics

The mixer splits into a **pure synchronous per-tick function** (`advance`) and a **thin
async shell** (`schedule_releases`) that confines real time and the sink to injected
callables — the same separation `pace_events` uses. `advance` is "pure" in the sense of
referential transparency of its return value (invariant 4): it reads a snapshot of
`control`, mutates `frontier` in place, and pops from `buffers`, then returns the events
released this tick. The runtime dataclasses (`Transport`, `TopicDials`, `ControlState`,
`FrontierState`) and the function signatures are defined in
[`scheduler.py`](../../src/fabulexa_forge/exporters/streaming/mixer/scheduler.py).

### The master frontier

The frontier is a single integer-nanosecond event-time position shared by all topics —
the performance clock. It is stored as `FrontierState.frontier_sim_time` and is `None`
until the first tick observed with `transport.playing = True`.

- **Initialization tick** — the first tick with `playing = True`, taken iff
  `frontier_sim_time is None and transport.playing`. If the feed is exhausted and every
  buffer is empty, the frontier is left uninitialized (`None`) and nothing releases.
  Otherwise it is set to the **global minimum `event_sim_time`** among the feed's
  lookahead and the non-empty buffers' heads, each edge
  is initialized to `frontier − lag_T`, and **no frontier or edge advance is applied this
  tick** — but the per-topic release step still runs.
- **A subsequent playing tick** advances the frontier by
  `Δfrontier = int(speed · Δreal · 1e9)`, where `Δreal` is the **measured** real time
  elapsed since the previous tick (`monotonic` now minus the previous reading), not the
  nominal tick quantum. Measuring the true elapsed time keeps the frontier tracking
  `wall × speed` without accumulating drift across a slow tick.
- **A paused tick** (`playing = False`) holds the frontier and all edges and releases
  nothing; the shell still re-reads `monotonic` and refreshes its previous reading, so a
  paused interval is **discarded**, never banked into the first post-pause playing tick.

Integer nanoseconds are used because `event_sim_time` is raw ns at epoch magnitude, where
float64 loses ~100 ns of precision. The only quantization is the sub-nanosecond remainder
discarded by `int(speed · Δreal · 1e9)`, negligible at event-time (ms / s) scale.

### Per-topic release edge

Each topic `T` carries a release edge in integer nanoseconds (`FrontierState.edges[T]`),
`None` until the initialization tick sets it, monotonic non-decreasing thereafter. With
`lag_ns = lag_ms_T · 1_000_000`, the edge evolves each playing tick by the recurrence

> `edge_T ← max( edge_T,  min( frontier − lag_ns,  edge_T + int(rate_T · Δfrontier) ) )`

(the rate term is `int(rate_T · Δfrontier)` for an un-muted topic and `0` for a muted
one). This integer form is authoritative; the three terms unify the three dials:

- The inner `min(frontier − lag_ns, …)` is the **hard ceiling** — no stream ever leads
  the frontier, whatever `rate_T`. `lag_ms_T` is a fixed event-time offset: at steady
  state the edge trails the frontier by exactly `lag`.
- The `int(rate_T · Δfrontier)` term **rate-limits** the approach to the ceiling.
  `rate < 1` advances the edge slower than the frontier (the stream falls progressively
  behind, backlog grows); `rate > 1` advances faster but **only drains backlog** — once
  the edge reaches the ceiling, the ceiling binds and excess rate is inert.
- The outer `max(edge_T, …)` keeps the edge **monotonic**. Raising `lag_ms_T` at runtime
  drops the ceiling below the current edge; the `max` holds the edge, so already-delivered
  events stay delivered and no new event releases until the frontier rises enough that the
  ceiling re-passes the edge. Lowering `lag_ms_T` raises the ceiling and the edge resumes
  advancing, rate-limited by `rate_T`.

A **muted** topic (`mute_T = True`) holds its edge exactly: the rate term is zero, so the
`min` is `≤ edge_T` and the `max` returns `edge_T` identically. `rate_T = 0` un-muted is
the same held edge by the same arithmetic — mute and `rate = 0` are the two spellings of a
held edge, and backlog accumulates behind it, draining deterministically on un-mute or a
`rate` raised above zero.

After the edge is updated, topic `T` releases — in buffer (FIFO) order — every head event
whose `event_sim_time ≤ edge_T`, recording the last released event's `event_sim_time` as
its **delivery edge** (`FrontierState.delivery_edges[T]`).

### Release ordering within a tick

Topics release in `ControlState.topics` display order (`build_topic_set` order); within a
topic, eligible head events follow in FIFO order, which the engine guarantees equals
`seq` / `event_sim_time` order. Two events on **different** topics with the same
`event_sim_time` are ordered by their topics' edges, not their relative `seq`: cross-topic
arrival order is governed by lag, not by global `seq`.

### The async shell

`schedule_releases` drives the loop until the feed is exhausted and every buffer is
empty. It takes a baseline `monotonic` reading before the first tick, so the first
iteration's measured delta is `0.0`. Each tick begins with the **termination check** — if
the feed is exhausted and every buffer is empty, return immediately, before the
`monotonic` read and the `advance` call, so a zero-event emit returns before `advance` is
ever invoked. Otherwise it reads `monotonic`, computes the
delta since the previous reading, stores this reading as the new previous reading **on
every tick including paused ticks** (so a pause's real duration is never folded forward),
calls `advance`, awaits `sink` once per released event in release order, then awaits
`sleep(tick_seconds)`.

Draining the feed and every buffer is the **only** internal exit: the coroutine carries
no stop flag, so a run that never drains — a permanently muted non-empty topic, or a
launch left paused — runs until the caller cancels the task. Because the loop awaits
`sleep` every tick, cancellation always has a suspension point to land on. An engine
error raised by a fill propagates out of `advance` and fails the task; the caller's
failure path owns it ([`mixer-control-plane.md`](mixer-control-plane.md) § Shutdown and
error mapping).

### Seeding and filling

`seed_mixer_run` runs the engine's eager pass (`iter_stream_events`), wraps the merged
iterator in a `MixerFeed`, and **primes** it by reading the first event, so every
stream's query executes during the mixer's synchronous setup, before serving starts. It
creates one empty FIFO buffer per topic in `build_topic_set` order — declared-but-empty
topics included — and builds the initial `ControlState` (the launch `Transport` plus one
**neutral** `TopicDials` per topic) and a fresh `FrontierState` (`frontier_sim_time`
`None`, an `edges` and a `delivery_edges` key for every topic, all `None`). It holds no
event but the feed's head.

`advance` fills before it releases. On a playing tick, once the frontier is set or
advanced, `fill_buffers` moves every feed event with `event_sim_time ≤` the frontier into
its topic's buffer, in feed order, leaving the first later event as the head; only then
does the per-topic release step run. Events arrive in global `seq` order, so each topic's
buffer stays in `seq` / `event_sim_time` order. A paused tick neither fills nor releases.
Filling reads the feed's cursors on the caller's thread one batch at a time; the large
read — the streams' sorts — happens at priming, so a fill during serving is short.

| Condition | Result |
|---|---|
| Seed | Topic set, neutral dials and a fresh frontier; buffers empty; feed primed (an eager-pass error raises here) |
| A playing tick | Frontier and edges advance; the buffers fill to the frontier; the release step runs |
| A paused tick | Nothing advances, fills or releases |
| A muted topic | Its edge holds, so its buffer keeps every event up to the frontier until unmuted: up to that topic's events in the muted span, never the rest of the run |
| A zero-event emit | The feed is exhausted at seed; the first termination check returns |
| `backlog` (buffer depth) | Events at or before the frontier that the topic has not released: 0 before the first play tick and after the drain; it climbs while lag, rate or mute holds a topic back |
| An engine error during a fill | Propagates out of `fill_buffers` and `advance` unchanged; events released before it stay released |

Releases are identical to a whole-run buffer's for every tick sequence: a topic's release
edge never exceeds the frontier — lag is never negative and the edge is clamped to
`frontier − lag` — so every event a whole-run buffer would release at a tick is in the
filled buffer by then, in the same order. The mixer holds only what the operator is
holding back.

**The feed owns one idempotent close.** `MixerFeed.events` is a generator delegating to
the engine's iterator (`yield from`), so `MixerFeed.close()` closes the engine's iterator
and releases its cursors; closing a closed or exhausted generator does nothing. Its
callers close it before the emit closes ([`mixer-control-plane.md`](mixer-control-plane.md)
§ Launch lifecycle).

## Invariants

1. **No stream leads the frontier.** Every released event satisfies
   `event_sim_time ≤ frontier − lag_T` at its release tick, for every topic `T`. The
   `min(frontier − lag_ns, …)` ceiling enforces it unconditionally.
2. **Rate caps at the frontier; speed-up only drains backlog.** A topic's edge never
   exceeds `frontier − lag_T`, whatever `rate_T`. `rate_T > 1` advances the edge faster
   only while it is below the ceiling (i.e. while backlog exists); at the ceiling, excess
   rate is inert.
3. **Only arrival is perturbed.** Released `StreamEvent`s are identical in `seq`, `op`,
   `kind`, `record_id`, `event_sim_time`, `ts`, `after`, `topic`, `route_table`,
   `key_column`, and `key_value` to the engine's events. Within a topic, release order is `seq` order;
   across topics it may differ — the intended out-of-order arrival. No value, no
   `event_sim_time`, and no `seq` is ever rewritten.
4. **Determinism is relative to the injected clock and observed control.** `advance`'s
   return value is a function of `(feed contents, buffers, control snapshot, frontier
   state, Δreal)` — reads beyond the feed's lookahead are its only I/O: the same engine
   output, the same per-tick `Δreal` sequence, and the same `ControlState` values
   observed at each tick yield an identical released `(topic, event, tick-index)`
   sequence. The mixer makes no absolute-determinism guarantee over wall-clock or operator
   input — that is its declared purpose — but its core is fully reproducible under a fake
   clock and a scripted dial sequence, which is what makes it testable exactly as
   `pace_events` is.

5. **Buffers are filled to the frontier and no further.** After every tick, every
   buffered event has `event_sim_time` at or before the frontier, and every feed event at
   or before the frontier is in a buffer. Releases equal a whole-run buffer's releases
   for every tick sequence.

These build on the engine guarantees the mixer relies on: `event_sim_time` is
non-decreasing in `seq` within a topic, and every `StreamEvent` carries `topic` and
`event_sim_time`.

## Validation Rules

No parse-time or business-rule validation is added. `Transport`, `TopicDials`, and
`ControlState` are runtime dataclasses, not Pydantic models; `advance` assumes every dial
is within its documented bounds and does not re-validate or clamp. The wire-level bounds —
`speed ∈ [0.1, 1000]`, `rate ∈ [0.0, 4.0]`, `lag_ms ∈ [0, 300000]`, unknown-topic
rejection — are enforced by the control-plane request models, not here. The three release
invariants are enforced **structurally** by `advance` (the `min` ceiling, the rate-limited
edge, the monotonic `max`), not by a validation runner. The error paths are the
engine's: its eager validation (`ExportError`) and an unmarked bundle's
`ElectedKeyDuplicate`, both surfaced from `seed_mixer_run` — the engine runs its
identity pre-pass before the first event, so a broken elected key refuses before any
release ([`streaming.md`](streaming.md) § Message key) — and a fill's
`RunDatabaseError`, raised from `advance`; each is left to the caller to funnel. On a
marked bundle the guard delivers its `elected-key-duplicate` notice at seed and the run
proceeds; on any bundle the same pre-pass delivers its `json-key-unseen` notices there.

## Rationale

- **A pure `advance` plus a thin async shell.** Confining the schedule math to a pure
  synchronous function — with real time and the sink injected into a separate loop — makes
  the three invariants unit-testable with no async, no sleeping, and no I/O, and mirrors
  how `pace_events` confines `sleep` / `monotonic` to its parameters. The riskiest
  semantics are provable before any HTTP or Kafka surface exists.
- **A sibling of `pace_events`, not an extension.** `pace_events` is a pure generator that
  must stay deterministic and byte-identical; the mixer is the deliberately
  non-deterministic, operator-driven counterpart. Welding a mutable clock and per-topic
  edges into `pace_events` would forfeit the streaming determinism invariant. Two
  functions share one idea — release scheduled against an event-time position — and
  nothing else.
- **One recurrence unifies lag, rate, and mute.** A single per-topic edge update — a
  `frontier − lag` ceiling, a rate-limited approach to it, and a monotonic clamp —
  expresses all three dials and their runtime changes without special cases. Lag is a
  fixed event-time offset, rate is a derivative limit on how fast the edge approaches the
  ceiling, and mute is `rate = 0` for the duration.
- **Integer-nanosecond frontier, measured per tick.** An integer frontier avoids the
  ~100 ns float64 precision loss at epoch magnitude; measuring actual elapsed real time
  each tick (rather than assuming the nominal quantum) keeps the frontier tracking
  `wall × speed` without drift.
- **Neutral dial seed is the identity transform.** Seeding `rate = 1`, `lag = 0`,
  `mute = False` makes the mixer at rest a faithful passthrough the operator perturbs
  *from*. These are runtime control rest positions, never author-specified scenario values
  (the educator writes none), so they are not a Principle-#7 default. The launch transport
  and the tick quantum, which the caller genuinely chooses, are required parameters with no
  default.
- **Fill to the frontier, not a whole-run drain.** Draining the engine into per-topic
  buffers before the first tick would hold every event of the run, each with a dict
  after-image — more than the engine itself holds. Filling up to the frontier keeps the
  buffers to what lag, rate or mute holds back, which is also the reading the FabulMixer
  board shows: turn a lag fader up and that strip's backlog climbs; mute a strip and its
  backlog runs away; raise the speed to drain. Priming at seed keeps the expensive read
  in synchronous setup, where an error still exits before serving.
- **The feed's close is the feed's.** Wrapping the engine's iterator in a delegating
  generator gives the feed a close that reaches the engine through the language's
  `yield from` semantics, without changing the engine's published `Iterator` contract
  (shared by every streaming surface) and without production code testing whether a
  feed is a generator. Test feeds are built from generators.
- **`FrontierState` separate from `ControlState`.** The operator owns the dials; only
  `advance` owns the derived schedule. Splitting them keeps the mutation surface
  (`ControlState`) free of schedule internals and gives the meters surface a clean
  read-only state (`FrontierState` plus buffer depths) to render from. One asyncio loop
  owns the state, so no lock is required.

## Boundaries

The mixer owns the headless scheduler and nothing downstream of it:

- **All I/O and serving.** No FastAPI, no asyncio serving topology, no run lifecycle
  wiring, no `mixer` verb. `schedule_releases` is the seam the control plane
  ([`mixer-control-plane.md`](mixer-control-plane.md)) builds on — it provides the
  injection points (`sink`, `sleep`, `monotonic`) but owns no transport.
- **Rendering and Kafka.** No `ts` / format rendering, no topic pre-creation, no keying,
  produce, poll, or flush. Those live behind the async `sink` a caller injects; the mixer
  deals only in `StreamEvent` objects.
- **The meters wire shape and its computation.** The mixer exposes the raw read-only state
  (per-topic backlog as buffer depth, per-topic delivery edge, the frontier); deriving
  delivery-lag and the meters envelope from it belongs to a separate surface.
- **Multi-content runs.** A run carries the one content axis of its `StreamConfig`; every
  `TopicDials.content` equals that run's content. Merging `state-changes` and
  `membership-events` into one mixer run is out of scope.
- **`seek`, `solo`, per-event warts (jitter / drop / duplicate), scenes / automation /
  record, and scripted-determinism replay.** The scheduler exposes only the transport and
  per-topic lag / rate / mute dials.

## Related

| Doc | Why |
|---|---|
| [`streaming.md`](streaming.md) | The streaming exporter whose `iter_stream_events` / `build_topic_set` / `StreamEvent` the mixer consumes unchanged as its event source and dial-set enumerator, and whose bounded reading (§ Bounded reading) the feed pulls only as far as the frontier — the declared stream names are the topic set (declared-but-empty topics included) the mixer seeds one buffer and one dial strip per. |
| [`streaming-pacing.md`](streaming-pacing.md) | The pure, deterministic pacing sibling — the same pure-core / injected-clock split, the opposite determinism contract. |
| [`mixer-control-plane.md`](mixer-control-plane.md) | The control plane that drives this scheduler — the run lifecycle, the HTTP control API, the async Kafka sink, and the meters derivation built over `schedule_releases`'s injection seam. |
