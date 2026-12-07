# Sprint: bounded-tier-one

Doc 7, sprint 1 of 3 (`docs/sprints/playback-over-declared-types-cut.md`). Design:
`docs/architecture/pending/playback-over-declared-types.md` ("the doc"); its § Tier-1
bounded reading and § Canonical order and copies are this sprint's semantics and are not
repeated here.

## Purpose

Tier-1 `events` and `seek` read in bounded Python memory and replay a duplicated
record's copies in one order, with output on every conformant emit identical to
today's. A loom board or a student's script that plays security-logs' `host` no longer
holds the whole tape in Python (3.75 GiB today), and a corrupted bundle replays the same
way every run.

## Scope

**Capabilities touched:**
- playback tier 1: bounded `events` / `seek` (per-atom SQL bounds, instance axis and
  order; batched reads; lazy merge; SQL-counted `seq` offset); the total order among a
  record's copies in `events` and `record_state`;
- derivations: the `copy_rank` helper beside the row-state-events fold's spine;
- streaming (conditional on phase 1): the stream head's copy order computed through
  `copy_rank`, output byte-identical;
- tests: the 41 ledgered playback tests ported; the golden scenario recast.

**Not included** (sprint 2): the notice sink and the marked-bundle rule; identity
surfaces, the any-kind pair in the after-image, `join_index`; `snapshot`'s instance
axis; the membership locator; keyword-only selections; the fold keywords
`record_identity`, `with_join_index`, `ordered` on membership-state-at; the notice
module's move. (Sprint 3): shaped `state(T)`; conformant inline emits; the real-emit
kit.

## Breaking Changes

None on a conformant emit: every tier-1 answer is identical (the goldens hold it). On an
emit whose kind repeats a `record_id` (a corrupted bundle):
- `events`: a record's copies at one `(event_sim_time, event_class)` come in ascending
  order of their full fold row as the after-image renders it, `NULLS FIRST`, every run.
  Today the order can change between runs. The event set and `seq` count are unchanged.
- `record_state`: rows tied on `(created_sim_time, record_id)` continue in the order of
  every other published column (the `_ts` siblings excluded), as `VARCHAR`,
  `NULLS FIRST`. Today the tie is unordered.

No signature changes. Both go to `~/.claude/handoffs/playback/for-fold/` as one note.

## Success Criteria

- [ ] The `playback` area of `tests/port_ledger.yaml` is empty at sprint end; no test
      under `tests/playback` names `team` or `tags`.
- [ ] `tests/playback/golden/` is captured from today's code in phase 3 and unchanged
      after it; tier-1 answers meet it at batch sizes 1, 2 and the default.
- [ ] The Python-side peak ratio at 4× the tape is ≤ 1.5 (today about 4).
- [ ] A bounded `events(S, E)` reads no out-of-range fold row into Python.
- [ ] Copies replay in after-image order with consecutive `seq` in 30 of 30 runs;
      `record_state` over a duplicated kind is sorted by its published columns.
- [ ] The stream head's copy sort and tier 1's bounded read are measured once each on
      security-logs under `gate --exclusive`, every peak under 4 GiB, THP recorded.
- [ ] The sprint-end `gate make check` is as green as the ledger says.

## Contracts

### Tier-1 events (`src/fabulexa_forge/playback/events.py`)

`PlaybackEvent` and the after-image builders are unchanged.

```python
_BATCH_ROWS: Final[int] = 8192
"""Rows per batch of a tier-1 atom query: the stream engine's figure. Not a knob; no
output depends on it (the goldens are met at 1, 2 and this value)."""


def iter_playback_events(
    emit: "Emit",
    resolved: "ResolvedSelection",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    start_sim_time: int | None,
    end_sim_time: int | None,
) -> Iterator[PlaybackEvent]:
    """Yield in-scope PlaybackEvents in canonical order, seq entry-point-invariant.

    A generator: no statement runs until the first next(). At the first pull, when
    start_sim_time and end_sim_time are both given and equal, it returns at once and
    runs no statement. Otherwise, in order:

    1. When start_sim_time is given: one aggregate statement per selected atom
       through Emit.query counts the atom's in-scope fold rows with
       event_sim_time < start_sim_time (instance axis applied). A record atom's count
       reads the fold built with properties=frozenset() and change_scope = the full
       property set (no after-image; doc decision 18); a membership atom's count reads
       its fold as the answer builds it. N is their sum. Every count runs before any
       batch cursor opens.
    2. Per record atom: the one-row repeat check through Emit.query
       (count(*) - count(DISTINCT record_id) over records__<kind> on fork_path).
    3. Per atom: one SELECT over the fold built with ordered=False, restricted by
       a semi-join on record_id to record_ids / owner_record_ids (bound as one list
       parameter, never spliced into SQL text) and by start <= event_sim_time < end
       (each side omitted when None), with its canonical order stated at its
       outermost SELECT:
       - record atom: (event_sim_time, event_class, record_id), then copy_rank when
         the repeat check is positive — the fold built with with_row_ordinal=True and
         joined to build_copy_rank_sql(sidecar, fork_path, kind, full properties,
         every identity surface among record_index / origin / origin_number the
         kind's records table declares) on (record_id, row_ordinal); row_ordinal and
         copy_rank are dropped from the row read into Python;
       - membership atom: the fold's own declared key, (event_sim_time,
         event_class, record_id, then each field column in resolve_membership_columns
         order as CAST(... AS VARCHAR) NULLS FIRST).
       Each SELECT is read through Emit.query_batches(sql, params, _BATCH_ROWS), on
       its own cursor.
    4. The atoms merge lazily (heapq.merge, stable) on the cross-atom key
       (event_sim_time, event_class, family, source_identity, record_id); the first
       event yielded carries seq = N + 1.

    Python holds at most one batch per atom plus the event being yielded. An
    exhausted atom's cursor is released at once; closing or collecting the
    generator releases every open cursor. Two generators over one emit hold
    disjoint cursors and never invalidate each other.

    Args:
        emit: The open emit.
        resolved: The selection resolved against the sidecar at open.
        anchor: The resolved effective anchor, or None for raw-ns ts.
        fork_path: The sole branch's fork_path.
        start_sim_time: Inclusive lower bound (ns), or None for tape start.
        end_sim_time: Exclusive upper bound (ns), or None for tape end.

    Yields:
        PlaybackEvents with start <= event_sim_time < end; seq continues the
        whole-tape numbering.

    Raises:
        RunDatabaseError: A statement fails (from the pull that ran it).
    """
```

### Tier-1 snapshot (`src/fabulexa_forge/playback/snapshot.py`)

`record_state(kind)` (behaviour change only, private builder): the state-at fold is
built with `ordered=False` and the table states its order at its own outermost `SELECT`:
`(created_sim_time, record_id)`, then — when the kind's repeat check is positive — every
other column the table publishes, in table order, as `VARCHAR`, `NULLS FIRST`, the `_ts`
siblings excluded (doc decision 19). The repeat check runs when the table is first
materialized, not at `snapshot()`. Columns and values are unchanged. `membership_state`
is unchanged (its fold gains `ordered` in sprint 2).

### Derivations (`src/fabulexa_forge/derivations/row_state_events.py`)

```python
COPY_RANK_COLUMN: Final[str] = "copy_rank"


def build_copy_rank_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> str:
    """The rank of each records row among the rows of its record_id (doc decision 24).

    One row per records__<kind> row on fork_path: record_id, ROW_ORDINAL_COLUMN and
    COPY_RANK_COLUMN (BIGINT). row_ordinal is numbered exactly as the fold's spine
    numbers rows (built from the spine's own builder, so the two cannot drift): 1 for
    an unrepeated record_id, row_number() over the full content in sidecar order for a
    repeated one. copy_rank is dense_rank() over the rows of one record_id, ordered by
    the columns the fold reads off a records row, in fold column order, each as the
    after-image renders it (the fold's codec VARCHAR) ASC NULLS FIRST:
    presentation_id when the kind mints one; then record_identity's columns in
    contract order; then each current-value (constant) property in `properties`, in
    sidecar order, an any-kind one followed by its ref_kind__<p> column. Tracked
    properties never enter the rank: copies read one history, so at one instant they
    are equal. An unrepeated record_id ranks 1; copies equal in every rank column
    share a rank. The rank therefore orders copies exactly as the full after-image
    tail would, at every instant.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch's fork_path.
        kind: The record kind.
        properties: The property set whose current-value members rank (tier 1 passes
            its full fold property set).
        record_identity: Identity columns that rank, a subset of ('record_index',
            'origin', 'origin_number'), in any order (ranked in contract order).

    Returns:
        A SELECT of (record_id, row_ordinal, copy_rank), unordered.

    Raises:
        ExportError: record_identity names a column outside the subset, or one
            records__<kind> does not declare; a property is not a prop__ column of
            the kind.
    """
```

### Stream head (conditional: only if phase 1 measured 4 GiB or more)

`src/fabulexa_forge/exporters/streaming/engine.py`: a kind stream whose records table
repeats a `record_id` orders its live query and its seek snapshot by
`(…key…, copy_rank)` with `build_copy_rank_sql(sidecar, fork_path, kind, <the stream's
projected properties>, <the identity columns its after-image carries>)` in place of the
after-image tail. Output byte-identical (the stream goldens and
`test_duplicated_record_events.py`). The one-row repeat check moves to the derivations
layer beside the helper and both heads call it (cut decision 6). No other engine change.

## Phases

Every phase: pre-commit on the touched files; the gate named in the phase; a review
that lists each file of the diff it read and cites, for each claim of the phase, the
deciding test by file and line. Source files are read in full; a test file over about
500 lines may be read as its diff hunks plus every function they touch, and the review
says so. An approval without that list is re-run, not counted. Report gate minutes in
the phase note.

Every agent prompt carries the RULES traps and agent rules:
- never a bare base-format version literal in a test or source file (compare against
  `SUPPORTED_BASE_FORMAT_VERSION`);
- read pytest's own summary line; a background gate reports make's or pytest's exit
  code, never a trailing `tee`'s;
- a DuckDB cursor does not inherit its connection's time zone; set it on the cursor;
- area suites run shuffled (pytest-randomly's default), never `-p no:randomly`, not even
  while debugging;
- single tests and scripts that could loop run under `timeout 300`; a longer bound needs
  its reason in the status file before the run;
- full `make check` only through `~/.claude/handoffs/control2/gate make check`; every
  real-emit run and peak measurement only through
  `~/.claude/handoffs/control2/gate --exclusive`; never `flock` the lock files;
- parallel agents in one worktree get disjoint file lists;
- kill by PID, never `pkill -f`; a mutant check edits a copy, or restores the file and
  proves it with `cmp`;
- `rm` only on a literal path or `"${VAR:?}"` of a variable set in the same command,
  never chained after another command;
- never write ~/projects/leos_claude_starter or ~/projects/fabulexa_composite.

From phase 3 on, every phase leaves `tests/playback/golden/` byte-identical. A golden that
changes is a defect in the phase, never a regenerated expectation.

Area-suite minutes (triage, shuffled): `tests/playback` 0.5 (about 1.5 once phase 3's
goldens and scale tests land); `tests/derivations` about 1; `tests/exporters/streaming`
about 2; full `make check` about 21 (8,651 tests). The floor below is called **the
playback suite**: `uv run pytest tests/playback -q`.

### Phase 1: The stream head's copy sort measured

**Delivers:** Control's ruling and cut decision 1. Today's stream head sorts a
duplicated record's copies on its full projected after-image tail; at full projection on
a duplicated bundle that is unmeasured. This phase measures it, before any change, with
a kit reused in phase 6 and by sprint 3's real-emit kit. No `src/` or `tests/` change.

**Steps, in order (real runs only after the self-test passes):**

1. **The kit**, in `~/.claude/handoffs/playback/measure/` (outside the repo), modelled
   on `~/.claude/handoffs/streaming-mixer-and-stream-playback/measure/` and
   `~/.claude/handoffs/corrupters/measure/` (read them; do not edit them) and on the
   probe's `~/.cache/forge-control/doc7-probe/{cap.py,copies_real.py,measure_t1.py}`:
   - `measure.py <call> <bundle> <args>`: performs one call in-process and prints one
     JSON line: call, event count, sha256 over every event's fields in order, the
     per-record event counts of duplicated `record_id`s, and the in-process
     `duckdb_memory()` peak sampled at batch boundaries where the call allows. Calls
     this phase: `stream` (`fabulexa-forge stream <bundle> --config <cfg> --sink file
     --fast` into a scratch directory, the form Doc 5's `stream_run.sh` uses) and
     `stream-seek` (`open_stream_playback(...).seek(T)`, both halves drained). Phase 6
     adds `events` and `seek` (tier 1).
   - `run.sh <label> <cmd…>`: runs one call through
     `~/.claude/handoffs/control2/gate --exclusive timeout 300`, under
     `/usr/bin/time -v`, with `FABULEXA_FORGE_DUCKDB_THREADS` and
     `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` unset; appends one line to `results.tsv`:
     label, rc, wall s, peak kB, peak GiB, `ok|OVER_4GiB|OVER_<bound>s`,
     `thp=<cat /sys/kernel/mm/transparent_hugepage/enabled>`, the JSON line's count and
     hash.
   - `expect.py <bundle> <result-json>`: the expected event count per duplicated host
     computed independently in SQL from the bundle (n copies × (1 + distinct change
     instants of its tracked properties + 1 if deactivated)) and compared with the
     call's per-record counts.
   - `selftest.sh`: runs the kit on a synthetic duplicated emit (the spanning fixture
     through `write_spanning` with `CONFLICTING_K01_ROW`, and the bed world through
     `build_recipe_emit` corrupted by `fabulexa-forge corrupt` with a small
     `duplicate_rows` config including a `typo` mutation on `prop__name`), every
     measured invocation through `gate --exclusive`, a stream config at the kind's full
     projection; and kills three mutants: peak read as bytes instead of kB; `expect.py`
     comparing against n = 1; the 4 GiB bound compared the wrong way.
   - `COMMANDS.md`: each command, its expected result and bound.
2. **The real runs**, once each, on `~/.cache/forge-control/doc7-probe/sl-copies` (the
   probe's corrupted security-logs bundle: 19 duplicated hosts, 6 conflicting; its
   config `sl-copies.yaml`), with
   `~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit-runs/configs/security-logs/host.yaml`
   (the `host` stream at full projection): `stream`, then `stream-seek` at
   `T = slice_at / 2`.
3. **The verdict** in the phase note and the status file: each run's peak, wall, THP,
   event count and `expect.py` result. Under 4 GiB on both: phase 5 has no stream-head
   step. 4 GiB or more on either: phase 5 runs its stream-head step (§ Contracts), and
   control is told in the phase note. Not a re-run either way.

**Demo:** `docs/sprints/bounded-tier-one/demos/phase_1_stream_copies.py` runs the kit's
self-test (`selftest.sh`) and prints its verdicts, then prints `results.tsv`.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/bounded-tier-one/demos/phase_1_stream_copies.py` |

**Gate:** the self-test with its three mutants killed (about 3 min, mostly gate wait),
then the two real runs once each through `gate --exclusive` (about 2 min). No repo code
change, so no area suite.

### Phase 2: The mechanical port

**Delivers:** Rebuild before change. The 41 ledgered tests renamed to the engine's
collection names, their positional selections rewritten by keyword, the three
expectations the triage named updated, and all 41 off the ledger. The golden scenario's
owners recast (cut decision 4). Claims 9, 12 (records and memberships on the golden
scenario), 14 (the rename), 22 (ledger empty). No `src/` change.

**Steps:** `author (scenario, selection tests, ledger) → migrate (fan-out, 7 files)`

- *Author step*:
  - `tests/playback/_scenario.py`: `patient` → `room`, `widget` → `van`; ids, times,
    values, element fields (`role`, `tag`) and seeds verbatim; module docstring says a
    room's holders are its occupants and a van's its loads. `full_selection()` builds
    every selection by keyword (it already does).
  - `tests/playback/test_selection.py`: its 7 ledgered tests renamed (`team` / `tags`
    → `HOLDERS`), every selection by keyword; the cause-2 expectation (the full set
    now includes `capacity__units`, `capacity__allocated`, `capacity__queue` in sidecar
    order). Claim 9 (new): on the spanning fixture, `properties=None` for `courier`
    and the lifecycle kinds includes `state__<L>`, `run__<L>`, `capacity__units` /
    `allocated` / `queue` and excludes `entered__<L>` and `capacity__retiring`; on the
    bed world (`build_recipe_emit`), where `capacity__allocated` is `slice_only`, it
    excludes `capacity__allocated`. The rule is asserted against the sidecar's
    temporal class, not a list of names.
  - `tests/port_ledger.yaml`: the `playback` key and its 41 entries removed.
- *Migrate step* (fan-out, one agent per file; change: "rename `team`/`tags` to
  `HOLDERS` and the `widget.parts` item literal; every `RecordAtomSelection` /
  `MembershipAtomSelection` by keyword; `patient` → `room`, `widget` → `van` where the
  file reads `_scenario`; the triage's cause-2/3 expectations; no other edit; verify
  each named ledgered test passes"):
  - `tests/playback/test_events.py` (17; 20 positional constructions; inline emits keep
    their kind names);
  - `tests/playback/test_consistency.py` (8; reads `_scenario`);
  - `tests/playback/test_snapshot.py` (6; 6 positional; reads `_scenario`; cause 2's
    record-state column list);
  - `tests/playback/test_shaped_state.py` (2; cause 1, cause 3: dense `record_index`,
    `t2` is 1);
  - `tests/playback/test_shaped_selection.py` (1; cause 2: the `capacity__retiring`
    `slice-only-column-omitted` notice is expected);
  - `tests/playback/test_stream_seek.py`, `tests/playback/test_stream_render.py` (read
    `_scenario`; kind names only, every assertion's intent kept).

**Tests:** the 41 named tests pass un-ledgered; claim 9's two new tests; every other
playback test still passes; `grep -rn "\"team\"\|\"tags\"" tests/playback` empty.

**Demo:** `docs/sprints/bounded-tier-one/demos/phase_2_ported.py` prints the ledger's
`playback` entry count (0), builds the recast golden scenario, and prints its full play
(`seq`, `op`, atom, `record_id`, `ts`) and `snapshot(20)`'s two record tables.

**Files:**
| Action | File |
|--------|------|
| Modify | `tests/playback/_scenario.py` |
| Modify | `tests/playback/test_selection.py` |
| Modify | `tests/port_ledger.yaml` |
| Modify | `tests/playback/test_events.py` |
| Modify | `tests/playback/test_consistency.py` |
| Modify | `tests/playback/test_snapshot.py` |
| Modify | `tests/playback/test_shaped_state.py` |
| Modify | `tests/playback/test_shaped_selection.py` |
| Modify | `tests/playback/test_stream_seek.py` |
| Modify | `tests/playback/test_stream_render.py` |
| Create | `docs/sprints/bounded-tier-one/demos/phase_2_ported.py` |

**Gate:** the playback suite (about 0.5 min).

### Phase 3: Identical-output goldens and the scale tests

**Delivers:** The doc's "identical output first": today's tier-1 output captured before
the bounded read changes anything (claim 1's sprint-1 part), the `seq` claims that
already hold pinned (2, 5), and the two tests that must fail before the change
(claims 3, 4) landed and ledgered. No `src/` change.

**Steps:** `author (goldens) → author (scale tests, ledger) → author (seq tests)`

- *Goldens* (`tests/playback/_golden_cases.py`, `tests/playback/test_tier1_golden.py`,
  `tests/playback/golden/`), compared through `_support.golden`
  (`FORGE_REGENERATE_GOLDENS=1` regenerates and fails). The probe's 663 comparisons are
  the model.
  - Fixtures: the recast golden scenario; the spanning fixture (`write_spanning(dest,
    None)`); the bed world (`build_recipe_emit(dest)`). None repeats a `record_id`.
  - Selections per fixture: every record kind and every membership table at
    `None`/`None`; one record kind alone; an instance-restricted selection
    (`record_ids` and `owner_record_ids` each a strict, non-empty subset). Selections
    built by keyword.
  - Captured per (fixture, selection): the full play `events(None, None)` as JSONL,
    every `PlaybackEvent` field (`atom` as its dataclass fields); `snapshot(T)`'s
    tables (Arrow → canonical JSONL, column names and types in a header line) at every
    event instant on the golden scenario, and at three positions on the spanning
    fixture and the bed world (the event instants nearest ¼, ½, ¾ of the last one).
  - Asserted: `events(None, None)` equals its golden; for every `(S, E)` over the event
    instants plus one before the first and one after the last (the golden scenario and
    the spanning fixture; on the bed world, every `S` with `E = None` and every `E` with
    `S = None`), `events(S, E)` equals the golden full play filtered to
    `S ≤ event_sim_time < E`, `seq` unchanged; for every event instant `T`,
    `seek(T).events()` equals the golden filtered to `event_sim_time > T`, and
    `seek(T).snapshot()`'s tables equal `snapshot(T)`'s golden where captured.
  - All three emits are conformant; the module asserts it once per emit with
    `_support.conformant.assert_conformant` (sprint 3 sweeps the inline emits).
- *Scale tests* (`tests/playback/test_bounded_read.py`):
  - Claim 3: a synthetic kind (120 records, 20 tracked properties, the probe's shape) at
    1× (about 30,000 events) and 4× (about 120,000), built once per module; the
    tracemalloc peak of consuming `events(None, None)` at 4× is at most 1.5× the peak
    at 1×. Each arm in a subprocess under `timeout 300` so a slow arm fails fast.
    Today's ratio is about 4.
  - Claim 4: a spy on `Emit.query_batches` records every row it yields and a spy on
    `Emit.query` every statement; for `events(S, E)` at three `(S, E)` on the spanning
    fixture and the golden scenario, every row yielded has `S ≤ event_sim_time < E`, and
    every `Emit.query` statement is an aggregate (the per-atom count, or from phase 5 the
    repeat check).
  - Both test ids added to `tests/port_ledger.yaml` under a `playback` key, each
    confirmed failing (strict) on today's code.
- *Seq tests* (`tests/playback/test_events.py`, class `TestSeq`):
  - Claim 5: the first event of `events(S, None)` carries `1 +` the number of in-scope
    events before `S` (counted from the full play), for `S` before the tape, at an event
    instant, between two instants, and after the tape (empty), with and without an
    instance restriction.
  - Claim 2: at every event instant `T` of the golden scenario, `seek(T).events()`
    equals the full play's events after `T`, `seq` included.

**Demo:** `docs/sprints/bounded-tier-one/demos/phase_3_goldens.py` prints every golden
case (fixture, selection, event count, sha256 of today's output beside the golden's:
all equal) and runs the ratio test's two arms, printing the ratio (about 4).

**Files:**
| Action | File |
|--------|------|
| Create | `tests/playback/_golden_cases.py` |
| Create | `tests/playback/test_tier1_golden.py` |
| Create | `tests/playback/golden/` (generated) |
| Create | `tests/playback/test_bounded_read.py` |
| Modify | `tests/playback/test_events.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/bounded-tier-one/demos/phase_3_goldens.py` |

**Gate:** the playback suite (about 1.5 min), with the two new entries failing as
ledgered.

### Phase 4: The bounded read

**Delivers:** `iter_playback_events` per the contract: claims 1 (held), 2, 3, 4, 5. The
two phase-3 entries leave the ledger.

**Steps:** `source → author`

- *Source* (`src/fabulexa_forge/playback/events.py`; `head.py` docstrings only if they
  describe the read): the contract's four stages; the fold built with `ordered=False`
  and the order stated at the outermost `SELECT`; the instance axis as a parameter; the
  count over the no-after-image fold. Tier 1 imports no mode code. No repeat check or
  `copy_rank` yet (phase 5): on this phase's emits no kind repeats a `record_id`.
- *Author* (`tests/playback/test_bounded_read.py`, `tests/playback/test_tier1_golden.py`,
  `tests/playback/test_events.py`, `tests/port_ledger.yaml`):
  - the goldens parametrized over `_BATCH_ROWS` ∈ {1, 2, default} (monkeypatched);
  - `events(T, T)` runs no statement (spies); an atom with no rows in range contributes
    nothing and its cursor is closed after the first pull; a generator closed before
    exhaustion and one collected release their cursors (the reader's cursor count, or a
    spy on the batch iterators' close); two answers outstanding on one emit (`seek`'s
    halves, two `events` generators) advance independently;
  - `TestLaziness` spies extended to `Emit.query_batches`;
  - the two ledger entries removed; the playback key removed with them.

**Demo:** `docs/sprints/bounded-tier-one/demos/phase_4_bounded_read.py` prints the
tracemalloc peaks at 1× and 4× and their ratio (about 1.0), the rows a spy saw for one
bounded `events(S, E)` (all in range), and the golden equality.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/head.py` |
| Modify | `tests/playback/test_bounded_read.py` |
| Modify | `tests/playback/test_tier1_golden.py` |
| Modify | `tests/playback/test_events.py` |
| Modify | `tests/port_ledger.yaml` |
| Create | `docs/sprints/bounded-tier-one/demos/phase_4_bounded_read.py` |

(`test_bounded_read.py` and `test_tier1_golden.py` are created in phase 3; the plan
check validates them as Create there.)

**Gate:** the playback suite (about 1.5 min). Not a shared surface: tier 1 calls the
folds with arguments they already take.

### Phase 5: The copy order

**Delivers:** Claims 6 and 7 (doc decisions 3, 19, 24); claim 21 if the stream-head step
runs. A shared surface (derivations), so the full check.

**Steps:** `source (helper + tier 1) → [source (stream head), only if phase 1 measured
4 GiB or more] → author`

- *Source*: `build_copy_rank_sql` and `COPY_RANK_COLUMN` in
  `derivations/row_state_events.py`, exported from `derivations/__init__.py` beside `build_row_state_events_sql`; tier
  1's record atom query with the repeat check and the `copy_rank` join (contract stage
  2–3); `record_state`'s copy tail in `snapshot.py`. The existing fold SQL is
  untouched (`tests/derivations/test_fold_sql_golden.py` holds it).
- *Source, stream head (conditional)*: § Contracts, stream head. The stream goldens
  and `tests/exporters/streaming/test_duplicated_record_events.py` unchanged; the
  repeat check moved beside the helper.
- *Author*:
  - `tests/derivations/test_copy_rank.py`: on the spanning fixture with
    `DUPLICATED_K01_ROW` and with `CONFLICTING_K01_ROW`, and a three-copy variant,
    the helper's `(record_id, row_ordinal)` pairs equal the fold's spine's (the fold
    run with `with_row_ordinal=True`); unrepeated ids rank 1; identical copies share a
    rank; a copy whose `prop__segment` sorts first ranks first whatever its physical
    position; `record_index` 7 ranks after 0 when `record_identity` names it and ties
    when it does not; `ExportError` for an undeclared or out-of-subset identity
    column.
  - `tests/playback/test_copy_order.py` (claims 6, 7), on spanning variants built
    through the builder's `Defect` hook: a copy of k01 whose `segment` sorts before the
    original's, inserted after it (physical order and stated order disagree); three
    copies, two identical; `CONFLICTING_K01_ROW`; a copy differing only in a tracked
    column's records cell. Asserted in each of 30 runs (fresh head each run): at every
    `(event_sim_time, event_class)` k01's events come in ascending after-image order
    (as `VARCHAR`, `NULLS FIRST`) with consecutive `seq`; the copy that leads at one
    instant leads at every instant both share; `properties=()` keeps every event's
    `op`, `record_id`, `event_sim_time` and `seq`; the tracked-cell copy gives
    byte-identical events; n·(1 + U + D) events for k01. `record_state("customer")`
    at three T is sorted by `(created_sim_time, record_id)` then its other published
    columns as `VARCHAR NULLS FIRST`, the same in 30 runs. The deciding assertion is
    the stated order, not the run count (today's code also gives one order in 30 runs
    on two-copy variants).
  - A note in `~/.claude/handoffs/playback/for-fold/` (Breaking Changes above).

**Demo:** `docs/sprints/bounded-tier-one/demos/phase_5_copy_order.py` builds the
conflicting-segment variant, prints k01's events (`seq`, `op`, `event_sim_time`,
`after`) from three fresh heads (identical), and `record_state("customer")` at 50.

**Files:**
| Action | File |
|--------|------|
| Modify | `src/fabulexa_forge/derivations/row_state_events.py` |
| Modify | `src/fabulexa_forge/derivations/__init__.py` |
| Modify | `src/fabulexa_forge/playback/events.py` |
| Modify | `src/fabulexa_forge/playback/snapshot.py` |
| Modify | `src/fabulexa_forge/exporters/streaming/engine.py` (conditional) |
| Create | `tests/derivations/test_copy_rank.py` |
| Create | `tests/playback/test_copy_order.py` |
| Create | `docs/sprints/bounded-tier-one/demos/phase_5_copy_order.py` |

**Gate:** `~/.claude/handoffs/control2/gate make check` (about 21 min; shared surface:
the derivations helper). Before it, the playback, derivations and (with the stream-head
step) streaming suites, shuffled (about 4.5 min), so a failure is found before the gate
slot.

### Phase 6: Tier 1 measured on security-logs

**Delivers:** Cut decision 2: the 4 GiB and 30 s bounds on sprint 1's code, real data.

**Steps, in order (real runs only after the self-test passes):**

1. The kit gains `events` and `seek` calls (tier 1, `open_playback` over one record
   atom at `properties=None`) and checks: `seq` runs 1..n with no gap; the seek tail's
   first `seq` = 1 + the count of events with `event_sim_time ≤ T`, at a `T` whose
   `T + 1` is an event instant; copies at one `(event_sim_time, event_class)` in
   after-image order with consecutive `seq`; per duplicated record n·(1 + U + D)
   (`expect.py`). `selftest.sh` extended with these on the synthetic duplicated emits
   and three more mutants killed: the seek-tail check using `<` for `≤`; the gap check
   skipping the last event; the copy-order check accepting descending order.
2. The real runs, once each through `run.sh` (`gate --exclusive`):
   `events(None, None)` over `host` on
   `~/.cache/forge-control/emits/5f64ab82/security-logs/bundle` (probe prototype:
   2.52 GiB, 13.7 s); the same on `~/.cache/forge-control/doc7-probe/sl-copies` (probe:
   2.94 GiB, 21.4 s); `seek(slice_at / 2)` over `host` on the clean bundle, snapshot
   then the whole tail (probe: 1.69 GiB, 8.5 s).
3. The report in the phase note: peak, wall, THP, count and every check's verdict. A
   peak at or over 4 GiB is a defect diagnosed in this phase (on a synthetic emit
   first), not a re-run; a time over 30 s is reported to control with its cause.

**Demo:** `docs/sprints/bounded-tier-one/demos/phase_6_real_emit.py` runs the self-test
and prints its verdicts, then `results.tsv`.

**Files:**
| Action | File |
|--------|------|
| Create | `docs/sprints/bounded-tier-one/demos/phase_6_real_emit.py` |

**Gate:** the self-test with its six mutants killed (about 4 min), then the three real
runs once each (about 2 min). No repo code change.

## What Doesn't Change

- `PlaybackEvent`, the selection dataclasses, `open_playback`'s signature, every
  `PlaybackError` message, the after-image builders, `ts` rendering. Sprint 2 changes
  them.
- `membership_state` and `membership_state_at` (sprint 2 gives the fold `ordered` and
  `join_index`).
- Every existing fold's SQL and signature: `build_row_state_events_sql`,
  `build_state_at_sql`, `build_membership_events_sql`, `resolve_stream_columns`,
  `fold_row_column_names` (sprint 2 adds the keywords).
- The stream head, its seek and render, `fabulexa-forge stream`, unless phase 5's
  conditional step runs, and then only its copy-order computation, with byte-identical
  output.
- Shaped playback (`shaped.py`), the truncated tape, the source and dimensional modes.
- `tests/_support/` and the fixture builder; `_data_fixtures.py` and the seedless inline
  emits (sprint 3).

## Module Changes Summary

| File | Change |
|------|--------|
| `src/fabulexa_forge/playback/events.py` | Bounded per-atom read: SQL bounds, instance axis, order; batches; lazy merge; SQL `seq` offset; repeat check and `copy_rank` join |
| `src/fabulexa_forge/playback/head.py` | Docstrings for the read, if they describe it |
| `src/fabulexa_forge/playback/snapshot.py` | `record_state` built unordered with its order (and copy tail) at the outermost `SELECT` |
| `src/fabulexa_forge/derivations/row_state_events.py` | `build_copy_rank_sql`, `COPY_RANK_COLUMN` |
| `src/fabulexa_forge/derivations/__init__.py` | Export the helper and its column name (the package's public surface) |
| `src/fabulexa_forge/exporters/streaming/engine.py` | Conditional: copy order through `copy_rank`; repeat check moved to derivations |
| `tests/playback/_scenario.py` | `room` / `van` recast |
| `tests/playback/test_selection.py` | 7 entries ported; claim 9 |
| `tests/playback/test_events.py` | 17 entries ported, keyword selections; claims 2 and 5; laziness spies |
| `tests/playback/test_consistency.py`, `test_snapshot.py`, `test_shaped_state.py`, `test_shaped_selection.py` | 17 entries ported |
| `tests/playback/test_stream_seek.py`, `test_stream_render.py` | Recast kind names |
| `tests/playback/_golden_cases.py`, `test_tier1_golden.py`, `golden/` | Identical-output goldens (claims 1, 2) |
| `tests/playback/test_bounded_read.py` | Claims 3, 4; cursor lifetime |
| `tests/playback/test_copy_order.py` | Claims 6, 7 |
| `tests/derivations/test_copy_rank.py` | The helper |
| `tests/port_ledger.yaml` | 41 entries out (phase 2); 2 in (phase 3) and out (phase 4) |

## Sprint end

`~/.claude/handoffs/control2/gate make check` once on the final committed tree (the
port-ledger check; about 21 min). Report anything it caught that a phase gate missed,
and every phase's gate minutes. `git diff <phase-3 commit> -- tests/playback/golden` is
empty. No `playback:` key in `tests/port_ledger.yaml`. The delivery check maps claims
1 (sprint-1 part), 2–7, 9, 12 (sprint-1 part), 14 (the rename), 22 (ledger) and, if the
stream-head step ran, 21, each to its deciding test by file and line, or lists it as a
gap; and the phase 1 and 6 figures to `results.tsv`. The for-fold note names every
change visible to loom, a student or an author.

## Sprint decisions

Cut decisions 1–6 (`docs/sprints/playback-over-declared-types-cut.md`) bind this sprint.
Added here:

1. **The goldens store each fixture's full play and derive every bounded answer from
   it.** Options: one golden per `(S, E)` (the probe's 663 comparisons as files: large,
   and a sprint-2 re-capture diff would repeat each change hundreds of times); hashes
   (say that an output changed but not where). Today's `events(S, E)` is by construction
   the full play filtered with `seq` kept, and phase 3 asserts that against today's code
   before any change, so one full-play file per case pins every bounded answer, and the
   sprint-2 re-capture shows each added column once per event. *Would change the call:*
   none.
2. **`snapshot` tables are in the goldens too.** The bounded read does not change
   them, but phase 5 rewrites `record_state`'s order clause; a golden at every instant of
   the golden scenario and at three positions elsewhere pins that the rewrite changes
   nothing on a conformant emit.
3. **`record_state` moves to an unordered fold with its order at the outermost `SELECT`
   in this sprint, not sprint 2.** The copy tail needs it, and the doc states it as
   tier 1's posture for every fold. `membership_state` waits for sprint 2, whose fold
   change gives membership-state-at its `ordered` keyword; no copy tail is needed there
   (its order already ends in the field tail, and `join_index` arrives with sprint 2).
4. **The instance axis is one list parameter in a semi-join**
   (`record_id IN (SELECT unnest(CAST(? AS VARCHAR[])))`, ids sorted). The doc requires a
   bound parameter; one list keeps the statement text independent of the id count, so
   two restrictions of different sizes run the same SQL.
5. **The scale tests run each arm in a subprocess.** tracemalloc's peak is per process
   and the 4× arm's emit build is the slow part; isolating the arms keeps one arm's
   allocations out of the other's peak and lets a slow arm time out.
