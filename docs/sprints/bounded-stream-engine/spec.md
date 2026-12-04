# Sprint: bounded-stream-engine

Doc 5 sprint 1 of 3 (cut: `docs/sprints/streaming-mixer-and-stream-playback-cut.md`).
Design: `docs/architecture/pending/streaming-mixer-and-stream-playback.md`, cited as "the
doc". The doc is the WHY; read the decision named in each phase before implementing it.
Do not re-decide it.

## Purpose

The streaming engine, stream playback, the mixer and the unpaced file sink hold no
whole tape in memory, and every DuckDB connection runs under a memory limit whose
default is measured on this host, so an author streams security-logs' `init` proposal
under the 4 GiB bound with output byte-identical to today's.

## Scope

**Capabilities touched:**
- reader: a batched read surface on `Emit` (`query_batches`), with the connection's
  session zone copied onto its cursor (Decisions 4, 25); a DuckDB memory limit and
  per-process spill directory on every connection, each with an environment override
  (Decision 28.3)
- derivations: a required `ordered` keyword on the three fold builders (Decision 28.1)
- streaming engine: per-stream batched queries merged lazily (Decision 3); each
  stream's order stated once at its outermost `SELECT`, with the after-image tail only
  where a records table repeats a `record_id` (Decisions 5, 28.2); `where` as a SQL
  semi-join, so the eager pass reads no rows (Decision 6); a bounded ask stops at `end`
  (Decision 7); the seek snapshot filtered, selected, rendered and ordered in SQL
  (Decision 8)
- streaming driver: the unpaced file sink writes as it goes (Decision 27)
- mixer: a primed feed filled to the frontier (Decisions 11, 26)
- stream playback: inherits all of the above; open becomes sidecar-only

**Not included:** presentation (Decisions 12–19: the any-kind pair, `where` on base
column names, the locator, `init`) is sprint 2. `where` keys keep today's bare-property
form here. Recipes and the conformant row-state-events emits are sprint 3. The
real-emit check (claims 40–48) is control's.

## Breaking Changes

- `build_row_state_events_sql`, `build_membership_events_sql` and `build_state_at_sql`
  take a required keyword `ordered`. Every caller passes it; `ordered=True` returns
  today's text byte for byte.
- `resolve_stream_selection` returns the spine's SQL (or `None`), not an id set, and
  takes the sidecar and fork path instead of the emit. `StreamResolution.selection_by_stream`
  becomes `selection_sql_by_stream`.
- `seed_mixer_run` returns `(feed, buffers, control, frontier)`; `advance` and
  `schedule_releases` take the feed first; `MixerRunState` carries the feed. The
  buffers start empty. The `backlog` meter's formula is unchanged and now counts
  held-back events (the doc, § How stream playback and the mixer inherit the bound).
- Consumer-visible: a seek `r` image under a stream `render` map renders as the `c`/`u`
  image does (Decision 8); repeated events on a corrupted emit come out in a
  deterministic order (Decisions 5, 8); a database error in a `where` spine surfaces at
  the first pull instead of at open (Decision 6); on a corrupted emit the mixer can stop
  mid-run on `ElectedKeyDuplicate` (Decision 26); every mode's DuckDB work runs under a
  memory limit and spills to a per-process directory (Decision 28.3). JSONL, Debezium
  and file-sink bytes are otherwise unchanged.

## Success Criteria

- [ ] The goldens captured in phase 1 from today's engine are byte-identical after every
      later phase, at the engine's batch size and at `batch_rows` 1 (claims 1, 6, 15, 49).
- [ ] The engine reads every stream and every snapshot through `query_batches`, sorts
      each stream once, and holds Python memory independent of tape length (claims 5,
      51, and the phase 3 ratio test).
- [ ] Opening a stream head reads no rows; a bounded ask stops at `end` (claims 9, 10).
- [ ] The mixer's buffers hold only events at or before the frontier, and its releases
      equal today's for the captured tick script (claims 14–18).
- [ ] The default DuckDB memory limit is measured on both emits under THP `madvise` and
      written into code; security-logs' `init` proposal streams byte-identical to the
      pre-change engine and peaks under 4 GiB with both sinks (claims 13, 53).
- [ ] 51 ledger entries leave the ledger: streaming 41, playback 7, cli 3.

## Contracts

### Reader (`src/fabulexa_forge/reader/emit.py`)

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
    which this call copies onto the cursor (`SET TimeZone`) before executing
    (a DuckDB cursor does not inherit session settings; Decision 25). The
    cursor is closed when the answer is exhausted, when the iterator is
    closed, or when it is collected; closing or collecting an answer after
    the emit was closed does nothing and raises nothing.

    Args:
        sql: A read-only SELECT against run.duckdb.
        parameters: Positional bind parameters; the empty tuple when none.
        batch_rows: The most rows per batch; a positive integer.

    Returns:
        An iterator of row batches, each a non-empty list of tuples.

    Raises:
        RunDatabaseError: The statement fails to execute or a fetch fails
            (raised from the pull that failed), or the emit was closed
            before that pull. DuckDB's out-of-memory error carries one
            appended sentence naming FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT.
    """


def _duckdb_memory_limit() -> str | None:
    """Return the DuckDB memory limit for the emit connection.

    Phases 2-5: `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` when set, else None
    (no limit is passed; DuckDB's own behaviour, as today). Phase 6 replaces
    None with the measured default `_DEFAULT_DUCKDB_MEMORY_LIMIT` and this
    function then returns `str`. The value is a DuckDB size string, passed
    through verbatim. Read at every open, like the thread cap.

    Returns:
        The size string to pass as `memory_limit`, or None (phases 2-5 only).
    """


def _duckdb_temp_dir() -> Path:
    """Return the DuckDB spill directory for the emit connection.

    `FABULEXA_FORGE_DUCKDB_TEMP_DIR` when set (created if absent), else
    `<tempfile.gettempdir()>/fabulexa-forge-duckdb-<pid>`, created on the
    process's first open and removed at process exit (one `atexit`
    registration per process). Never beside the emit.

    Returns:
        An existing directory.

    Raises:
        RuntimeEnvironmentError: The directory cannot be created.
    """
```

`_open_duckdb_readonly` passes `memory_limit` (when not None) and `temp_directory` in
the connect config beside `threads`. A size string DuckDB refuses raises
`RuntimeEnvironmentError` naming `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`, as a bad thread
count does, never `RunDatabaseError`. `query` and `query_arrow` append the same
out-of-memory sentence as `query_batches`. `open_emit`'s docstring lists both variables
and the new `RuntimeEnvironmentError` cases.

### Derivations

```python
def build_row_state_events_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, properties: frozenset[str],
    change_scope: frozenset[str], *, ordered: bool,
) -> str: ...

def build_membership_events_sql(
    sidecar: "Sidecar", fork_path: str, owner_kind: str, property_name: str,
    fields: "Sequence[str]", *, ordered: bool,
) -> str: ...

def build_state_at_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, properties: frozenset[str],
    horizon_ns: int, *, ordered: bool,
) -> str: ...
```

Each docstring gains: "`ordered`: True returns the statement with its declared
`ORDER BY`, byte-identical to the builder's text before this option existed; False
returns the same statement without its trailing `ORDER BY`, for a caller that states the
order at its own outermost `SELECT`. Required: every caller states it." (Today's
`change_scope` is keyword-passed by the engine; keep each builder's existing parameter
kinds and add `ordered` keyword-only.)

### Streaming engine (`src/fabulexa_forge/exporters/streaming/engine.py`, `selection.py`)

```python
_BATCH_ROWS = 8192
"""Rows per batch for every engine read through Emit.query_batches. An internal
constant, not a knob: output does not depend on it (Claim 6). Tests patch it."""


@dataclass(frozen=True)
class StreamResolution:
    """The eager business-rule pass's resolved outputs for one (emit, config).

    A pure function of (emit sidecar, config): the pass reads no emit rows.
    """

    fork_path: str
    election: "Election"
    identity_by_stream: "Mapping[str, IdentityProjection]"
    kind_vocabulary: "Mapping[str, str]"
    selection_sql_by_stream: "Mapping[str, str | None]"
    """Every stream's selection-spine SELECT (record_id over the subject kind,
    owner kind for a membership stream), composed by the engine as a
    semi-join; None when the stream declares no `where`."""


def resolve_stream_selection(
    sidecar: "Sidecar",
    fork_path: str,
    stream: "KindStream | MembershipStream",
    notice_sink: "NoticeSink",
) -> str | None:
    """Resolve one stream's `where` to its selection-spine SQL.

    Today's key form (a bare property name of the subject kind, class
    constant); sprint 2 moves keys to base column names (Decision 13). The
    gates, casts and the per-element `predicate-value-outside-domain` notice
    are unchanged. Reads the sidecar only.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch's fork_path.
        stream: One declared stream.
        notice_sink: Receiver for the out-of-domain notices.

    Returns:
        The spine's `SELECT "record_id" …`, or None when the stream declares
        no `where`.

    Raises:
        StreamWhereColumnUnresolved, StreamWhereNotConstant,
        StreamWhereValueUncastable: Unchanged.
    """


def _kind_records_repeat(emit: "Emit", fork_path: str, kind: str) -> bool:
    """Whether records__<kind> repeats a record_id on the branch (Decision 28.2).

    One row through Emit.query:
    `SELECT count(*) - count(DISTINCT record_id) FROM records__<kind> WHERE fork_path = ?`.
    Read at the stream's first pull, never at open.

    Returns:
        True when the count is positive.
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

    Each declared stream is one query, built in this order: its fold with
    ordered=False; its render elections (`_wrap_stream_render_sql`, as
    today); its selection as `record_id IN (spine)`; an ORDER BY of the
    stream's order key at the outermost SELECT, over the fold's values
    before rendering. Kind stream key: (event_sim_time, event_class,
    record_id), then, only when `_kind_records_repeat`, each after-image
    column in fold column order as VARCHAR NULLS FIRST. Membership stream
    key: the membership fold's own key, field tail included. Each query is
    read through Emit.query_batches(sql, (), _BATCH_ROWS). The streams merge
    with heapq.merge on (event_sim_time, event_class, stream_name,
    record_id), stable within a stream; seq is stamped 1, 2, … over the
    in-scope events. Pure row selection by [start, end): every surviving
    event, seq included, is byte-identical to its (None, None) self; the
    first event of a bounded ask carries seq = 1 + N. Reading stops at the
    first event with event_sim_time >= end, and every cursor the answer
    opened is released when it stops, is exhausted, or is closed. No cursor
    opens before the first pull. Emits no notices and re-runs no gates. The
    identity-index cache and reference translation are unchanged
    (Decision 9).

    Raises:
        RunDatabaseError: A stream's query fails, raised from the pull that
            ran it.
        ExportError: ElectedKeyDuplicate on a kind's first use, unchanged.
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

    state-changes: per stream, in stream-name order, build_state_at_sql at
    horizon T + 1 with ordered=False, wrapped by the stream's render
    elections exactly as the live fold's are, filtered in SQL to rows active
    at T and to `record_id IN (spine)`, ordered by record_id (then, only
    when `_kind_records_repeat`, each after-image column in fold column
    order as VARCHAR NULLS FIRST), read through Emit.query_batches. seq = N,
    the in-scope events with event_sim_time <= T, counted by draining the
    engine's bounded iterator to T + 1, whose cursors are released before
    the first snapshot row is read. The image is a 'c'/'u' image's, render
    included (Decision 8). membership-events: yields nothing. Lazy; no
    notices.

    Raises:
        RunDatabaseError: A query fails, raised from the pull that ran it.
    """
```

`resolve_streams` calls `resolve_stream_selection(sidecar, fork_path, stream,
notice_sink)` and reads no rows. `iter_stream_events`' docstring states the lazy,
batched reading. `_filter_rows_by_selection` and `_filter_events_by_bounds` are
deleted (the semi-join and the stop replace them). `open_stream_playback`'s docstring:
open is sidecar-only; a database error in a spine read surfaces at the first pull.

### Streaming driver (`src/fabulexa_forge/exporters/streaming/driver.py`)

`write_line_stream`, unpaced `file` sink: opens a topic's file on its first event and
writes each line to it as the event arrives, through the paced path's per-topic
handles, closed in a `finally`; it skips only the per-line flush (Decision 27). The
docstring's "buffered/at-close delivery" becomes "unflushed delivery". Bytes unchanged;
signature unchanged.

### Mixer (`src/fabulexa_forge/exporters/streaming/mixer/`)

```python
@dataclass
class MixerFeed:
    """A single-pass reader over the engine's merged events with one event of
    lookahead, mutated in place by fill_buffers."""

    events: "Generator[StreamEvent, None, None]"
    """The engine's merged events (global seq order), delegated through a
    generator so that close() reaches the engine's iterator."""
    head: "StreamEvent | None"
    """The next unread event, or None once the engine is exhausted."""

    def close(self) -> None:
        """Close the events generator, releasing the engine's cursors.
        Idempotent (sprint decision F5, for the pending doc)."""


def fill_buffers(
    feed: MixerFeed,
    buffers: "dict[str, deque[StreamEvent]]",
    through_sim_time: int,
) -> None:
    """Move every feed event with event_sim_time <= through_sim_time into its
    topic's buffer, in feed order, leaving the first later event as the head.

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

    Unchanged arithmetic. The initialization tick (frontier None, playing)
    starts the frontier at the smallest event_sim_time among the feed's head
    and the non-empty buffers' heads (none: the frontier stays None, nothing
    releases). After the frontier is set or advanced, fill_buffers(feed,
    buffers, frontier) runs; then every topic, in control.topics order,
    releases its head events with event_sim_time <= its edge. Paused: nothing
    advances, fills or releases.

    Raises:
        RunDatabaseError, ExportError: From the fill, unchanged.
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

    The termination check at the top of each tick returns when feed.head is
    None and every buffer is empty; a zero-event emit returns before advance
    is ever called. Otherwise as before.

    Raises:
        RunDatabaseError, ExportError: From advance's fill; the task fails and
            serve's existing failure path shuts the server down and re-raises
            it (Decision 26).
    """
```

`MixerRunState` gains a required field `feed: MixerFeed` (before the defaulted
`consumer`). `serve_mixer` passes `state.feed` to `schedule_releases` and, at shutdown,
after the release task has ended or been cancelled, calls `feed.close()`, so its
cursors are released before the emit closes. The `mixer` verb in `cli.py` unpacks the
four-tuple, builds the state with the feed, and registers `feed.close` on the emit's
scope after the emit, so the feed closes first on every exit path (sprint decision F5, for the pending doc). `MixerFeed` and `fill_buffers` are exported beside `advance` from
`exporters.streaming.mixer` and `exporters.streaming`. `derive_meters` is unchanged.

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase; a review
that lists each file of the diff it read and cites, for each claim of the phase, the
deciding test by file and line (an approval without that list is re-run). Report gate
minutes in the phase note. Every agent prompt carries the RULES traps: never a bare
base-format version literal in a test or source file (compare against
`SUPPORTED_BASE_FORMAT_VERSION`); read pytest's summary line, not a trailing echo;
a DuckDB cursor does not inherit its connection's time zone; `rm` only on a literal
path or `"${VAR:?}"` set in the same command; single tests and scripts that could loop
run under `timeout 300`; full `make check` only through
`~/.claude/handoffs/control2/gate make check`; every real-emit run and peak measurement
only through `~/.claude/handoffs/control2/gate --exclusive`; kill by PID, never
`pkill -f`.

Area-suite minutes measured at the baseline (`1e6f6fd`, serial): `tests/exporters/streaming`
0.5, `tests/playback` 0.3, `tests/test_cli_stream.py tests/test_cli_mixer.py
tests/test_cli_init.py` 0.1, `tests/reader` 1.8, `tests/derivations` 0.6,
`tests/recipes/test_stream_recipes.py` under 0.1, full `make check` 6–11.

### Phase 1: Goldens and the engine-path tests on format-15 collections

**Delivers:** Rebuild before change. Today's engine output captured as goldens over a
conformant scenario set, and the 51 ledgered tests of the behaviour this sprint changes
renamed onto format-15 collections and off the ledger. No `src/` change.

**Demo:** Loads each golden scenario, runs today's engine, and prints each scenario's
event count, topic set and sha256 next to the golden's: all equal.

**Contracts:** none (test-side).

**Steps:** `author (goldens) → migrate (fan-out, 8 files) → author (ledger)`

- *Golden scenario emit.* A conformant emit (`assert_conformant`) built with the fixture
  builder, plus the recipe world (`tests/recipes/_recipe_fixture.build_recipe_emit`),
  together covering, each stream with at least five events so every scenario crosses a
  batch boundary at `batch_rows` 2: same-instant events across streams (the
  stream-name tie-break); `c` / `u` / `d` at one instant; membership ties between
  identical rows (two members with identical field values joining one owner at one
  instant); a `render` map (decimal and `instant`); `where` on a kind stream and on a
  membership stream (today's bare keys); a `keys` election (`record_index`); a seek at a
  mid-tape `T` on a state-changes config with no `render` map. No any-kind reference in
  any golden config (sprint 2 changes its presentation).
- *Goldens*, captured from today's engine and committed as files under
  `tests/exporters/streaming/golden/`: JSONL and Debezium output per scenario (stdout
  bytes, `seq` and `lsn` included); the unpaced file sink's per-topic files in both
  formats; the seek answer (snapshot phase, then live phase) as JSONL; the mixer tick
  script's per-tick released `seq` lists (play, lag, rate, mute, pause and unmute over
  two topics, with a fake clock) as JSON. Fold-builder texts under
  `tests/derivations/golden/fold_sql/`: `build_row_state_events_sql`,
  `build_membership_events_sql` and `build_state_at_sql` for every kind and collection
  of the recipe world and the spanning fixture (`tests/_support/spanning.py`), each as
  its own `.sql` file.
- *Migration* (triage causes 1 and 2, the doc § Fixtures and tests): configs and
  assertions move from `queue.waiters` and `<owner>.team`-style collections to
  `engine__queue.waiters` and `<owner>.capacity__holders`, member field `subject`;
  expected values follow (owner `q002`, kind `engine__queue`, `subject_kind` /
  `subject_id`); the notice code becomes `predicate-value-outside-domain`. Intent is
  preserved; a test whose rename does not make it pass on today's code is reported, not
  bent.

**Files:**
| Action | File |
|--------|------|
| Create | `tests/exporters/streaming/_golden_scenarios.py` |
| Create | `tests/exporters/streaming/golden/` (captured outputs) |
| Create | `tests/exporters/streaming/test_golden_output.py` |
| Create | `tests/exporters/streaming/test_mixer_golden.py` |
| Create | `tests/derivations/golden/fold_sql/` (captured texts) |
| Create | `tests/derivations/test_fold_sql_golden.py` |
| Modify | `tests/exporters/streaming/test_engine.py` |
| Modify | `tests/exporters/streaming/test_driver.py` |
| Modify | `tests/exporters/streaming/test_mixer.py` |
| Modify | `tests/exporters/streaming/test_notice_sink.py` |
| Modify | `tests/playback/test_stream_head.py` |
| Modify | `tests/playback/test_stream_render.py` |
| Modify | `tests/playback/test_stream_seek.py` |
| Modify | `tests/test_cli_stream.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/bounded-stream-engine/demos/phase_1_goldens.py` |

**Tests:**
- Each golden scenario's JSONL and Debezium stdout equals its golden file byte for byte.
- The unpaced file sink's files equal their goldens in both formats; a declared topic
  with no events has an empty golden file.
- The seek answer equals its golden.
- The mixer tick script's per-tick released `seq` lists equal the golden JSON.
- Each fold-builder text equals its golden `.sql` file.
- The 51 rewritten tests pass with `--runxfail` before their entries leave the ledger:
  `test_engine.py` 21, `test_driver.py` 18, `test_mixer.py` 1, `test_notice_sink.py` 1,
  `test_stream_head.py` 1, `test_stream_render.py` 4, `test_stream_seek.py` 2,
  `test_cli_stream.py` 3.
- Every other test in those files still passes.

**Gate:** `uv run pytest tests/exporters/streaming tests/playback tests/derivations
tests/test_cli_stream.py tests/test_cli_mixer.py` (about 1.5 min) and pre-commit.

### Phase 2: The batched read surface, the memory settings and the `ordered` option

**Delivers:** `Emit.query_batches` (Decisions 4, 25); the memory limit (override only)
and the spill directory on every connection (Decision 28.3, default deferred to phase
6); `ordered` on the three fold builders, every caller passing `ordered=True`
(Decision 28.1). The engine still reads through `query`; its output is unchanged.

**Demo:** Opens the recipe world, streams one query through `query_batches` at
`batch_rows` 3 beside `query` (equal rows), shows the cursor's `TimeZone` equals the
pinned zone, shows `current_setting('memory_limit')` and `temp_directory` with and
without the overrides, and prints a fold builder's text under `ordered=True` and
`ordered=False`.

**Contracts:** `query_batches`, `_duckdb_memory_limit`, `_duckdb_temp_dir`, the three
builders' `ordered`.

**Steps:** `source → migrate (codemod, 9 files) → author (2 files + 1)`

- *Codemod:* add `ordered=True` to every builder call in the listed test files (one
  uniform transform).

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/membership_events.py` |
| Modify | `src/fabulexa_forge/derivations/state_at.py` |
| Modify | `src/fabulexa_forge/exporters/source/events.py` |
| Modify | `src/fabulexa_forge/exporters/base/renders.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/snapshot.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `tests/derivations/_fold_emits.py` |
| Modify | `tests/derivations/test_any_kind_pair.py` |
| Modify | `tests/derivations/test_as_of_rule.py` |
| Modify | `tests/derivations/test_row_state_events.py` |
| Modify | `tests/derivations/test_membership_events.py` |
| Modify | `tests/derivations/test_state_at.py` |
| Modify | `tests/derivations/test_state_at_end.py` |
| Modify | `tests/exporters/base/test_any_kind_references.py` |
| Modify | `tests/exporters/base/test_renders.py` |
| Modify | `tests/derivations/test_fold_sql_golden.py` |
| Create | `tests/reader/test_query_batches.py` |
| Create | `tests/reader/test_duckdb_memory_settings.py` |
| Create | `docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py` |

**Tests:**
- `query_batches` executes nothing before the first pull (a statement that would fail
  raises only at the first `next`); returns `query`'s rows in order, in batches of at
  most `batch_rows`, none empty; closes its cursor on exhaustion and on `close()`;
  closing an answer after the emit is closed raises nothing (Claim 2).
- Under `TZ=UTC` with the connection pinned to `America/New_York`,
  `current_setting('TimeZone')` read through `query_batches` is `America/New_York`, and
  an `instant` render with `grain: minute` at an 1880-01-01 New York anchor equals the
  same statement through `query` (Claim 2, Decision 25).
- Two answers on one emit pulled alternately, with `query` calls between pulls, each
  return their full result (Claim 3).
- A failing statement raises `RunDatabaseError` from the first pull; a pull after the
  emit is closed raises `RunDatabaseError` (Claim 4).
- With `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` set, `current_setting('memory_limit')` on
  the connection and on a `query_batches` cursor reflects it; with
  `FABULEXA_FORGE_DUCKDB_TEMP_DIR` set, `current_setting('temp_directory')` is it;
  unset, the temp directory is `<gettempdir>/fabulexa-forge-duckdb-<pid>` and exists;
  two emits opened on one database in one process both open; an invalid size raises
  `RuntimeEnvironmentError`; an uncreatable temp directory raises
  `RuntimeEnvironmentError` (Claim 53, mechanism half). Each env case opens its own
  database path (DuckDB refuses a second connection with a different config).
- Spill, a DuckDB-metric test: under a 10 MiB limit a sort larger than the limit
  completes through `query_batches` with rows equal to `query`'s, and files appear in
  the temp directory during the read (fails before this phase: no limit, no spill
  directory).
- An out-of-memory failure (a 1 MiB limit on a large sort) raises `RunDatabaseError`
  whose message names `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`.
- For each builder and every golden case, `ordered=True` equals the golden `.sql`
  text, and `ordered=False` equals that text minus its trailing `ORDER BY` clause
  (Claim 50, text half).
- Every existing test in `tests/derivations`, `tests/exporters/base`,
  `tests/exporters/source`, `tests/playback` passes unchanged but for the `ordered`
  keyword (Claim 50, caller half).

**Gate:** `~/.claude/handoffs/control2/gate make check` (shared surfaces: the reader and
the fold builders).

### Phase 3: The engine's batched, merged, selected and bounded live phase

**Delivers:** Decisions 3, 5, 6, 7 and 28.2. The stream queries read through
`query_batches` and merge lazily; each stream is sorted once at its outermost `SELECT`,
with the tail only where a records table repeats a `record_id`; `where` is a semi-join
and the eager pass is sidecar-only; a bounded ask stops at `end`.

**Demo:** Streams the golden scenarios at `_BATCH_ROWS` 1 and the default and prints
their sha256 beside the goldens'; prints the `EXPLAIN` of one stream query with its
single `ORDER_BY`; opens a head with a `where` under a counting wrapper and prints the
zero statements run; pulls `events(start, end)` and prints the fold rows read after
`end` (none).

**Contracts:** `_BATCH_ROWS`, `StreamResolution`, `resolve_stream_selection`,
`_kind_records_repeat`, `iter_resolved_stream_events`; `open_stream_playback`'s
docstring.

**Steps:** `source → author (2 files)`

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/selection.py` |
| Modify | `src/fabulexa_forge/playback/stream.py` |
| Create | `tests/exporters/streaming/test_bounded_engine.py` |
| Modify | `tests/exporters/streaming/test_golden_output.py` |
| Create | `docs/sprints/bounded-stream-engine/demos/phase_3_bounded_engine.py` |

**Tests:**
- Every golden scenario (live phase) is byte-identical at `_BATCH_ROWS` 1, 2 and the
  default (claims 1 and 6).
- A wrapper over the emit's query surfaces sees every per-stream read go through
  `query_batches`; its only `query` reads at pull time are the identity indexes and one
  `_kind_records_repeat` row per kind stream (Claim 5, live half).
- Claim 7's emit, built with the fixture builder: the recipe world with `staff` row
  `s001` repeated, the copy's `prop__name` upper-cased (the shape `duplicate_rows` with
  `mutation: {kind: case, form: upper}` writes; the corrupter itself is Doc 6's and is
  not run). A `properties: [name]` stream over `staff` gives byte-identical output on two
  runs; the repeated `s001` `c` events are adjacent, every `NORA VEGA` image before
  every `Nora Vega` image (Claim 7, live half). Output at `_BATCH_ROWS` 1 equals the
  default on this emit too (Claim 6).
- On that emit, `where: {staff_type: nurse}` gives exactly the `s001` events of the
  unselected `staff` stream; on the recipe world with `team` row `t001` repeated, a
  membership stream over `team.capacity__holders` with `where: {name: Alpha}` gives
  each of `t001`'s holder intervals once per membership row (Claim 8; today's key
  form, which sprint 2 moves).
- Opening a stream head over a config with `where` runs no statement against
  `run.duckdb` (a counting wrapper over `query`, `query_arrow` and `query_batches` sees
  none) and still raises every eager-pass rule and notice at open (Claim 9).
- A bounded `events(start, end)` stops at the first event at or past `end`: a counting
  wrapper over the batches sees no fold row read past the batch holding that event,
  and the events equal the slice of the whole-tape output (Claim 10).
- Two outstanding answers of one head, pulled alternately, each equal their
  independently pulled selves (Claim 12).
- Each per-stream query's `EXPLAIN` has exactly one `ORDER_BY` operator (Claim 51,
  live half; fails before: two).
- On the recipe world no kind stream's order key carries an after-image column; on
  Claim 7's emit the `staff` key carries the tail and the `patient` key does not;
  output equals the unconditional-tail output on both emits (Claim 52).
- Ratio test (memory): the Python heap peak (`tracemalloc`) while draining a
  single-stream config over a conformant synthetic emit of N events and of 4N events
  (N at least 20,000, `_BATCH_ROWS` at its default) differs by a factor under 1.5. It
  fails before this phase (today's `fetchall` holds every row: about 4).

**Gate:** `uv run pytest tests/exporters/streaming tests/playback tests/test_cli_stream.py
tests/test_cli_mixer.py tests/recipes/test_stream_recipes.py` (about 1 min) and
pre-commit.

### Phase 4: The seek snapshot in SQL and the file sink that writes as it goes

**Delivers:** Decision 8 (the snapshot phase filtered, selected, rendered and ordered
in SQL, read in batches, its `seq` count released before its rows are read) and
Decision 27 (the unpaced file sink writes each line as it arrives).

**Demo:** Seeks the golden seek case and prints its sha256 beside the golden's; on the
recipe world's `team` under `render: {capacity__units: {instant: timestamptz}}`, prints
`t001`'s `c` image and its seek `r` image (equal); streams to the file sink through a
recording sink and prints the order of pulls and writes.

**Contracts:** `iter_resolved_snapshot_events`; `write_line_stream`'s unpaced file
behaviour.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/driver.py` |
| Modify | `tests/playback/test_stream_seek.py` |
| Create | `tests/exporters/streaming/test_file_sink.py` |
| Modify | `tests/exporters/streaming/test_golden_output.py` |
| Create | `docs/sprints/bounded-stream-engine/demos/phase_4_snapshot_and_sink.py` |

**Tests:**
- The golden seek case's snapshot phase equals its golden, and `seek(T)` after its
  snapshot equals `events(T + 1, None)` (Claim 11).
- Under `render: {capacity__units: {instant: timestamptz}}` on the recipe world's
  `team`, `t001`'s seek `r` image at its creation instant equals its `c` image (claims
  11 and 23, render half; fails before: `"1"`).
- A `seek` at `T = 50` on Claim 7's emit orders the repeated `s001` `r` events with
  every `NORA VEGA` image first (Claim 7, seek half).
- Each snapshot query's `EXPLAIN` has exactly one `ORDER_BY` operator (Claim 51,
  snapshot half); the snapshot reads through `query_batches` (Claim 5, snapshot half);
  the `seq` count's cursors are closed before the first snapshot batch is pulled.
- The unpaced file sink's files equal the goldens in both formats; a declared topic
  with no events gets an empty file; a recording sink over an event iterator sees the
  first line written before the second event is pulled (Claim 49; fails before: all
  writes after exhaustion).

**Gate:** `uv run pytest tests/exporters/streaming tests/playback tests/test_cli_stream.py`
(about 1 min) and pre-commit.

### Phase 5: The mixer's feed

**Delivers:** Decisions 11 and 26. `seed_mixer_run` primes a feed; `advance` fills the
buffers to the frontier before releasing; `schedule_releases` ends when the feed and
the buffers are empty; serve closes the feed at shutdown; an engine error during a
fill fails the run through serve's existing path.

**Demo:** Seeds a mixer run on the recipe world, prints the empty buffers and the
primed head, runs the golden tick script and prints each tick's released `seq` list,
backlog and buffered count beside the golden's.

**Contracts:** `MixerFeed`, `fill_buffers`, `seed_mixer_run`, `advance`,
`schedule_releases`, `MixerRunState.feed`, serve's shutdown close.

**Steps:** `source → author (test_mixer.py) → migrate (fan-out, 3 files) → author (2 files)`

- *author (test_mixer.py):* every `advance(...)` and `schedule_releases(...)` call takes
  a feed first (an exhausted feed, `MixerFeed(events=(e for e in ()), head=None)`, where the
  test pre-fills its buffers, which keeps its intent); the seed tests move to the
  feed's contract (empty buffers, primed head) rather than asserting whole-run buffers.
- *migrate:* `MixerRunState` construction and the serve and CLI call shapes take the
  feed.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/exporters/streaming/mixer/scheduler.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/mixer/run_state.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/mixer/serve.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/mixer/__init__.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/__init__.py` |
| Modify | `src/fabulexa_forge/cli.py` |
| Modify | `tests/exporters/streaming/test_mixer.py` |
| Modify | `tests/exporters/streaming/mixer/_helpers.py` |
| Modify | `tests/exporters/streaming/mixer/test_mixer_serve.py` |
| Modify | `tests/test_cli_mixer.py` |
| Modify | `tests/exporters/streaming/test_mixer_golden.py` |
| Create | `tests/exporters/streaming/test_mixer_feed.py` |
| Create | `docs/sprints/bounded-stream-engine/demos/phase_5_mixer_feed.py` |

**Tests:**
- `seed_mixer_run` returns empty buffers and a feed whose head is the engine's first
  event; an eager-pass error raises from it unchanged (Claim 14).
- The golden tick script's per-tick released `seq` lists equal the golden through the
  feed (Claim 15).
- After every tick of that script and of a randomized set of tick scripts over the
  golden scenarios (fixed seed, at least 200), every buffered event's `event_sim_time` is
  at or before the frontier and every feed event at or before the frontier has been
  moved into a buffer (Claim 16; fails before: seed buffers the whole run).
- `schedule_releases` returns when the feed is exhausted and the buffers are empty, and
  before any `advance` on a zero-event emit; a fill that raises `RunDatabaseError` (a
  feed whose iterator raises) or `ElectedKeyDuplicate` (a corrupted emit whose elected
  key repeats on a kind first used mid-tape) fails the release task, is re-raised by
  `serve_mixer` after shutdown, and the feed's iterator is closed at shutdown
  (Claim 17).
- `backlog` is 0 for every topic before the first play tick and after the drain, and
  for a muted topic equals its events in `(edge, frontier]` (Claim 18).

**Gate:** `uv run pytest tests/exporters/streaming tests/test_cli_mixer.py` (about
0.6 min) and pre-commit.

### Phase 6: The memory-limit default, measured

**Delivers:** Decision 28.3's default, chosen by measurement on both real emits under
THP `madvise`, and Claim 13. Then the default written into code. The control-side
artifacts live outside the repo, in
`~/.claude/handoffs/streaming-mixer-and-stream-playback/measure/` (the kit).

**Steps, in order (the real runs happen only after the self-test passes):**

1. **The harness**, in the kit, modelled on
   `~/.claude/handoffs/windowed-peaks-under-bound/remeasure/` (read it; do not edit it):
   - `run_rung.sh <rung> <runs_dir>`: runs every invocation below with
     `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT=<rung>`, each through
     `~/.claude/handoffs/control2/gate --exclusive` under `/usr/bin/time -v`, with
     `FABULEXA_FORGE_DUCKDB_THREADS` unset, heaviest first, stopping the rung at its
     first invocation that exits non-zero or peaks at or over 4 GiB (4,194,304 kB).
     Each line of `peaks.tsv`: invocation, rc, peak kB, peak GiB, `ok|OVER_4GiB`,
     `thp=<setting>` (`/sys/kernel/mm/transparent_hugepage/enabled`, as the host has
     it), `bound=<yes|no>` (peak above the rung).
   - `report.py`: the rung table, the chosen rung (the first, from the top, at which
     every invocation is `ok` with rc 0), and the Claim 13 hash comparison.
   - `selftest.sh`: builds the recipe world as a synthetic emit and runs the harness on
     it with a two-rung ladder and the bound passed as a parameter (one case where every
     rung passes, one where none does), checks the report, and runs two mutants, each
     of which must be killed: the RSS unit read as bytes instead of kB, and the rung
     choice taking the last passing rung instead of the first. Every forge invocation
     in the self-test also goes through `gate --exclusive`.
2. **The configs**, generated once into the kit, each `init` through `gate --exclusive`:
   - streaming: `init --mode streaming` on each emit (the active part, unedited);
     security-logs' `host` stream alone; an authored membership-events config per emit
     (security-logs: `host_roles` over `host.roles__bound` and `decision_bindings` over
     `engine__decision.bindings`; nhs: `consultant_holds` over
     `consultant.capacity__holders` and `patient_roles` over `patient.roles__bound`);
   - the other modes: security-logs' committed `docs/examples/security-logs/
     {dimensional,source,base}.yaml` and its `init --mode dimensional` and
     `init --mode source` proposals; nhs's Doc 4 kit configs
     (`~/.claude/handoffs/shared-surfaces-and-windowed-export/real-emit/nhs/
     {dimensional,source,base}.yaml`).
3. **The invocations**, per emit (`~/.cache/forge-control/emits/5f64ab82/{security-logs,nhs}/bundle`):
   streaming `init` proposal `--fmt jsonl --sink stdout` (piped to `sha256sum`),
   `--fmt jsonl --sink file --fast`, `--fmt debezium --sink file --fast`; on
   security-logs the `host` stream alone with `--sink stdout` and with `--sink file
   --fast`; the authored membership-events config `--fmt jsonl --sink file --fast`;
   `export` for each of the other modes' configs; a seek at the tape's midpoint over the
   `init` proposal drained through the library, and a headless mixer drain (fake clock,
   in-memory sink, a speed that drains the tape) over it, both by a kit script that the
   self-test also runs. File output goes to a scratch directory under the kit's run
   directory, removed after each rung by a literal path.
4. **The pre-change run**: security-logs' streaming `init` proposal, `--fmt jsonl --sink
   stdout`, piped to `sha256sum`, once, on the baseline commit (`baseline_sha` in
   `state.yaml`, checked out detached in a scratch worktree under the session's
   scratchpad, its own `uv sync`), through `gate --exclusive` under `/usr/bin/time -v`
   with no memory-limit variable set (the baseline has none).
5. **The ladder**: rungs `3GiB`, `2.5GiB`, `2GiB`, `1.5GiB`, `1GiB`, from the top; stop at
   the first rung where every invocation passes. If no rung passes, or the chosen rung's
   report shows `bound=no` on every invocation, stop and bring the table to control
   (cut decision 4).
6. **The default**: `_DEFAULT_DUCKDB_MEMORY_LIMIT` in `reader/emit.py` set to the chosen
   rung; `_duckdb_memory_limit` returns it when the variable is unset; the docstrings
   name the value, the THP setting and the date of the measurement.

**Demo:** Prints the kit's report (every rung's table with its THP column, the chosen
default, the Claim 13 sha256 pair), then opens the recipe world with no override and
prints `current_setting('memory_limit')` and `temp_directory`.

**Contracts:** `_duckdb_memory_limit` (now returning `str`), `_DEFAULT_DUCKDB_MEMORY_LIMIT`.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/reader/emit.py` |
| Modify | `tests/reader/test_duckdb_memory_settings.py` |
| Create | `docs/sprints/bounded-stream-engine/demos/phase_6_memory_default.py` |

**Tests:**
- The harness self-test passes and kills both mutants (run before any real run; its
  output saved in the kit).
- With the variable unset, `current_setting('memory_limit')` on a connection and on a
  `query_batches` cursor equals the measured default (Claim 53, default half; DuckDB
  reports the value in its own units, so compare against what DuckDB reports for the
  default's size string).
- Streaming output on the golden scenarios is byte-identical at a 10 MiB limit and at
  the default (Claim 53).
- Claim 13, from the real runs: the security-logs `init` proposal's sprint-1 JSONL
  sha256 equals the pre-change run's; the run's peak and the `host` stream's peak are
  each under 4 GiB with `--sink stdout` and with `--sink file --fast`, at the default
  limit and the default thread cap, with THP recorded.

**Gate:** the self-test, then the real runs as above (each once); then
`~/.claude/handoffs/control2/gate make check` (the reader is a shared surface).

**After acceptance, not in this sprint:** the pending doc's Decision 28 records the
chosen value, its rung table and the THP setting (a doc commit by control or the next
planning session).

## What Doesn't Change

- The global merge key, `seq`, Debezium's `lsn` and `ts_ms`, the JSONL and Debezium
  bytes, topic sets, declared-but-empty topics, pacing and the Kafka sink (the doc,
  § What Doesn't Change). The goldens are the check.
- The folds' columns, rows and cardinality; under `ordered=True` every builder's text
  is today's. Source's event log, base's renders and Doc 7's playback events and
  snapshot pass `ordered=True` and change in nothing else.
- Presentation: output naming, `where`'s bare-key form, the membership-name composition
  sites, the any-kind skip and `init` are sprint 2's. Do not touch
  `exporters/streaming/presentation.py`, `routing.py` or `init.py`.
- The identity-index cache and reference translation (Decision 9).
- The mixer's wire models, dials, `advance`'s frontier and edge arithmetic, release
  order within a tick, the consumer instrument, `derive_meters`' formula and the control
  plane's single-loop rule.
- The stream-playback contract (bounds, entry-point-invariant `seq`, seek's
  snapshot-then-stream equivalence, the render surface).
- `exporters/selection_spine.py` (shared; streaming composes its SQL, it does not
  change it), the incremental driver and windowed export, the corrupters, Doc 7's
  playback tiers.
- `_duckdb_threads` and the thread cap.
- `tests/_support/` (the fixture builder): new fixtures are built through it, not by
  changing it.

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/reader/emit.py` | `query_batches`; memory limit and spill directory in the connect config; out-of-memory sentence; the measured default (phase 6) |
| `src/fabulexa_forge/derivations/row_state_events.py` | required `ordered` |
| `src/fabulexa_forge/derivations/membership_events.py` | required `ordered` |
| `src/fabulexa_forge/derivations/state_at.py` | required `ordered` |
| `src/fabulexa_forge/exporters/source/events.py` | passes `ordered=True` |
| `src/fabulexa_forge/exporters/base/renders.py` | passes `ordered=True` |
| `src/fabulexa_forge/playback/events.py` | passes `ordered=True` |
| `src/fabulexa_forge/playback/snapshot.py` | passes `ordered=True` |
| `src/fabulexa_forge/exporters/streaming/engine.py` | batched per-stream queries, lazy merge, semi-join, conditional tail, bounded stop, snapshot in SQL |
| `src/fabulexa_forge/exporters/streaming/selection.py` | returns the spine SQL; sidecar-only |
| `src/fabulexa_forge/exporters/streaming/driver.py` | unpaced file sink writes as it goes |
| `src/fabulexa_forge/playback/stream.py` | docstring: open is sidecar-only |
| `src/fabulexa_forge/exporters/streaming/mixer/scheduler.py` | `MixerFeed`, `fill_buffers`; seed, advance, schedule over the feed |
| `src/fabulexa_forge/exporters/streaming/mixer/run_state.py` | `feed` field |
| `src/fabulexa_forge/exporters/streaming/mixer/serve.py` | passes the feed; closes it at shutdown |
| `src/fabulexa_forge/exporters/streaming/mixer/__init__.py`, `exporters/streaming/__init__.py` | export `MixerFeed`, `fill_buffers` |
| `src/fabulexa_forge/cli.py` | `mixer` verb takes the four-tuple |
| `tests/exporters/streaming/_golden_scenarios.py`, `golden/`, `test_golden_output.py`, `test_mixer_golden.py` | goldens (phase 1), run at several batch sizes (3) and through the snapshot and feed (4, 5) |
| `tests/derivations/golden/fold_sql/`, `test_fold_sql_golden.py` | builder-text goldens (1), `ordered` halves (2) |
| `tests/exporters/streaming/test_engine.py`, `test_driver.py`, `test_mixer.py`, `test_notice_sink.py` | cause-1/2 renames (1); mixer feed shape (5) |
| `tests/playback/test_stream_head.py`, `test_stream_render.py`, `test_stream_seek.py` | cause-1/2 renames (1); snapshot claims (4) |
| `tests/test_cli_stream.py`, `tests/test_cli_mixer.py` | renames (1); mixer shape (5) |
| `tests/port_ledger.yaml` | 51 entries removed |
| `tests/derivations/*`, `tests/exporters/base/*` (9 files) | `ordered=True` codemod |
| `tests/reader/test_query_batches.py`, `test_duckdb_memory_settings.py` | new (2), default (6) |
| `tests/exporters/streaming/test_bounded_engine.py` | new (3) |
| `tests/exporters/streaming/test_file_sink.py` | new (4) |
| `tests/exporters/streaming/test_mixer_feed.py`, `mixer/_helpers.py`, `mixer/test_mixer_serve.py` | new / feed shape (5) |
| `docs/sprints/bounded-stream-engine/demos/phase_{1..6}_*.py` | one demo per phase |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check); report anything it caught that a phase gate missed, and every
phase's gate minutes. `git diff <phase-1 commit> -- tests/exporters/streaming/golden
tests/derivations/golden` is empty. The delivery check maps claims 1–18 (19–22 and
24–48 are not this sprint's), 23 (render half), 49–53 each to its deciding test by file
and line, or lists it as a gap.
