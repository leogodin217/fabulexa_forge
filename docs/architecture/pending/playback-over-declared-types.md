---
status: draft
---

# Playback over declared record types

Base format 15's port of the playback seam: tier 1 (`events`, `snapshot`, `seek`), tier 2
(shaped `window` and `state`), the atom selection surface and the seam's errors and
notices. It is the last port of base format 15 and the one loom meets: the playback seam
is loom's only dependency on forge.

The stream head and render surface (`open_stream_playback`, `resolve_stream_render`) are
already ported. This design changes them only where named: the shared folds they call take
new keywords that they pass as "off", and the notice channel they import moves.

---

## Problem

The seam's code runs on format-15 emits, but it has six faults, two of them at real scale.
All were found by probes and measurements, not by failing tests.

**1. Tier-1 `events` and `seek` hold the whole tape in Python.** Each selected atom's fold
is read whole (`Emit.query`), turned into Python tuples and dicts, and merged in memory
before the first event is yielded. The bounds and `record_ids` filter in Python afterwards,
because `seq` is counted from the tape start. Memory grows with events × after-image width,
about 5–7 KB per event.

| security-logs `host`, `properties=None` | Events | Peak | Wall |
|---|---|---|---|
| `events(None, None)` | 756,968 | **3.75 GiB** | 14.1 s |
| `seek(slice_at/2)`: snapshot, then the whole tail | 372,263 | **3.71 GiB** | 13.6 s |
| the stream head's seek over the same emit (bounded engine) | — | 2.79 GiB | — |

A wider kind, or two kinds in one selection, passes the 4 GiB rule.

**2. Shaped `state(T)` over a source shape runs out of DuckDB memory on both real emits.**

```text
security-logs, docs/examples/security-logs/source.yaml, T = slice_at / 2:
  RunDatabaseError: query_arrow failed: Out of Memory Error: failed to pin block of
  size 256.0 KiB (3.0 GiB/3.0 GiB used)        after 23.7 s, peak 3.76 GiB
nhs, Doc 5's init --mode source proposal:      the same, after 11.7 s, peak 3.28 GiB
```

The failing table is the source event log on both emits. Every other table reconstructs
under 1 GiB. `window()` over the same shapes, ending at the same T, works (1.91 and
1.06 GiB).

The cause is in the seam. `state(T)` compiles the source shape over the truncated tape
with a plain name-shadowing wrap. The event log reads a source kind's truncated records
relation at many sites, and a plain CTE is re-derived at each one. The source mode's own
horizon compile, which `window()` uses, builds the log under a materialized wrap, so each
replacing relation is derived once.

**3. A record's conflicting copies replay in a nondeterministic order.** On a bundle where
`duplicate_rows` gave customer k01 two records rows that differ in `segment`, 30 runs of
the same `events()` gave two distinct orders. The copies' `c` events at 0 and `u` events at
40 swap between runs, and `seq` stays the same. The merge key
`(event_sim_time, event_class, family, kind, record_id)` ties copies, and the fold's own
order ties them too. The snapshot's `record_state` ties them as well, on
`(created_sim_time, record_id)`. This breaks the determinism invariant. A student sees it
as a replay that changes between runs.

**4. Playback's own selections raise on a marked bundle.** After a `schema_drift` drop of
`patient.prop__status` and of a bed's `elem__claim`, both selections refuse at open:

```python
RecordAtomSelection(kind="patient", properties=("status", "name"), record_ids=None)
# PlaybackError: kind 'patient' has no property 'status'
```

The owner ruling is that a corrupted bundle exports as well as it can. Every other mode,
shaped playback and the stream head already apply it. Tier 1 has no notice sink, so it
cannot report a notice at all.

**5. Tier 1 hides or splits format-15 facts.**

- **The any-kind pair is split between the two halves.** `snapshot().record_state(
  "engine__queue")` carries `prop__head` and `ref_kind__head`. The event after-image
  carries `prop__head: 'o03'` with no kind. The fold emits `ref_kind__head`, but tier 1's
  after-image projection keeps only `presentation_id` and the selected `prop__` columns.
- **No tier-1 answer names a membership row.** In format 15, `(record_id, join_index)`
  identifies a membership row, but no tier-1 answer carries `join_index`.
  - When one owner holds two equal rows at once (the contract permits overlapping equal
    intervals; `test_events.py`'s duplicate-interval test builds one), a `leave` cannot be
    paired with its `join`. The consistency algebra's "a `leave` removes the row matching
    `(record_id, payload)`" is ambiguous in exactly that case.
  - The bed world's t002 holds s001 twice in sequence (`join_index` 0, then 1). There the
    payload match is unambiguous, but nothing in either half says the second holding is a
    new row.
- **Identity stops at `record_id` / `presentation_id`.** `record_index` (dense creation
  order) and `origin` / `origin_number` (the record's cause: listed, generated, arrived on
  a stream, made by a parent) appear in no tier-1 answer. Base and source exports carry
  them. The reason recorded for leaving `record_index` out, "tier 1 composes no election
  relations", is stale: `record_index` is a column on every records row.

**6. Smaller gaps.**

- `snapshot` ignores the instance axis. `record_ids={o01}` returns o01, o03 and o02, while
  the event tail holds o01 only. `owner_record_ids` is ignored too. Loom already passes
  both from its plans and silently gets every record.
- Tier 1's selection resolver composes `membership__<owner>__<property>` itself, where
  every other surface (the membership folds tier 1 reads included) uses the reader's
  locator. The two disagree when an owner or property contains `__`: `courier__capacity` /
  `holders` composes the name of courier's `capacity__holders` table.
- Shaped `state(T)` over a source shape runs no elected-key check. On a conflicting copy
  with `keys: {customer: record_index}`, `window()` gives `elected-key-duplicate` and
  `state()` gives nothing over the same data. The state compile's own docstring says the
  check runs. It does not.

The ledger shows none of this. Its 41 `playback` entries are test-side:
- 37 name the format-13 collections `team` / `tags`, now `capacity__holders`;
- 3 expect the property set from before engine-written columns;
- 1 expects a sparse `record_index`.

## Solution

Tier 1 reads like the stream head: one SQL query per atom with the bounds and the instance
axis applied in SQL, read in batches and merged lazily. `seq`'s offset is counted in SQL,
not by replaying the prefix. Shaped `state(T)` over a source shape becomes the source mode's
own horizon compile at T, the compile `window()` already runs: one horizon, the log under a
materialized wrap, the elected-key check included. Tier 1 then shows what format 15 holds:

- the any-kind pair in both halves;
- `join_index` on every membership answer;
- `record_index`, `origin` and `origin_number` as identity surfaces;
- collections by the names the engine gives them.

A marked bundle plays with notices through a sink `open_playback` now requires. A record's
copies order by their content, the stream head's rule. The real-emit check holds every
call loom makes under 4 GiB.

```text
                 open_playback(emit, selection, anchor, notice_sink)
                        │  sidecar-only: resolve, apply the marked-bundle rule,
                        │  emit notices, read no row
   ┌────────────────────┼─────────────────────────────────────────┐
 events(start, end)   snapshot(T)                               seek(T)
   │ per atom:          │ per table: state-at / membership-        = snapshot(T)
   │  N = count(< start)│ state-at at T+1, instance axis in SQL,  + events(T+1, None)
   │  rows in [start,end), total order (content tail on copies)
   │  instance axis + total order in SQL, read in batches
   └─ lazy k-way merge; seq = N + position

 ShapedPlayback.state(T), source shape ─▶ source horizon compile at T, log from 0
   (= window()'s compile at its end horizon: one plan, log under a materialized wrap,
    the elected-key check)                          measured: 2.03 / 1.10 GiB
```

Measured in design: the horizon-compile `state(T)` on both real emits, under
`gate --exclusive`, the default four threads, the 3 GiB DuckDB limit and THP `madvise`:

| Shape at T = slice_at / 2 | Today | Horizon compile |
|---|---|---|
| security-logs source (`docs/examples/security-logs/source.yaml`), every table | out of memory, 3.76 GiB, 23.7 s | **2.03 GiB, 4.3 s**; `versions` 381,362 rows |
| nhs source (Doc 5's `init` proposal), every table | out of memory, 3.28 GiB, 11.7 s | **1.10 GiB, 1.9 s**; `versions` 104,672 rows |
| security-logs dimensional (`docs/examples/security-logs/dimensional.yaml`), unchanged path | — (not measured before) | 1.90 GiB, 7.8 s |
| nhs dimensional (Doc 5's `init` proposal), unchanged path | — | 1.11 GiB, 2.7 s |

The probe pass ran the same horizon compile at the other horizons (same conditions):

| Shape | slice_at/4 | slice_at/2 (design) | 3·slice_at/4 | slice_at |
|---|---|---|---|---|
| security-logs source | 1.21 GiB, 2.6 s; `versions` 195,933 | 2.03 GiB, 4.3 s | 2.75 GiB, 5.8 s; 574,890 | **3.36 GiB**, 7.2 s; 753,252 |
| nhs source | 0.86 GiB, 1.3 s; 47,318 | 1.10 GiB, 1.9 s | 1.35 GiB, 3.2 s; 166,880 | not run |

The security-logs peak grows about 0.7 GiB per quarter of the tape. At `slice_at` it is
3.36 GiB, above the one-shot export of the same shape (2.79 GB), with 0.64 GiB of headroom
under the 4 GiB rule. `slice_at` is where a board that plays to the end asks, so the
real-emit check measures it (decision 26).

On the spanning fixture, the horizon compile's `state(T)` equals today's, table for table:
- conformant emit, at T = 0, 20, 30, 50, 60 and 100;
- conflicting-copy emit, at T = 20, 50 and 100.

On the conflicting-copy emit it also gives one `elected-key-duplicate` notice where today's
gives none. The probe pass repeated the comparison at T = 0, 5, 30, 50, 99, 100 and 150 on
both spanning emits: every table equal, and on the conflicting-copy emit exactly one
`elected-key-duplicate` per `state` ask, the count `window(T − 20, T + 1)` gives at every
T. On the bed world (the `source-event-log` recipe, whose log starts at day 1) `state(0)`,
`state(49)` and `state(50)` give an empty log on both paths.

The truncated tape needs no redesign, so no split is needed (control's ruling
1).

## Affected Subsystems

- **Playback tier 1 (`open_playback`, `Playback`, `PlaybackEvent`, `PlaybackSnapshot`,
  `PlaybackPosition`).**
  - `events` and `seek` read in bounded memory: per-atom SQL bounds, batched reads, a lazy
    merge and a SQL-counted `seq` offset.
  - The order among a record's copies is total.
  - `open_playback` requires a notice sink and applies the marked-bundle rule to atom
    selections.
  - The record identity domain widens to `record_index`, `origin` and `origin_number`.
    The default publishes every available surface.
  - The record after-image carries the any-kind pair.
  - Membership events and containment rows carry `join_index`, and `PlaybackEvent` gains
    a typed `join_index`.
  - `snapshot` applies the instance axis.
  - Membership tables are found through the reader's locator.
  - The selection dataclasses become keyword-only.
- **Playback tier 2 (`ShapedPlayback.state`).**
  - Over a source shape, `state(T)` is the source mode's horizon compile at T, with the log
    taken from the tape start. It now runs the elected-key check `window()` runs.
  - Over a dimensional shape it is unchanged.
- **The source mode's horizon compile.** It gains one entry point: the compile at an
  inclusive position T with the event log narrowed from a given instant. The windowed
  compile (`window()` and the incremental driver) and shaped `state(T)` are its two callers,
  so windowed source output is unchanged.
- **Derivations: three folds gain opt-in, required keywords.** Every existing caller passes
  "off" and keeps byte-identical output.
  - Row-state-events and state-at take `record_identity`: the identity columns to carry
    from the event's (the row's) own records row. The one column-order producer and the
    fold-row column-name list take the same argument.
  - Membership-events takes `with_join_index`: it carries `join_index` in its payload and
    as the last component of its order. Its fold-row column-name list takes the same
    argument.
  - Membership-state-at always carries `join_index`, as the last component of its order,
    and gains the required `ordered` keyword every other fold has. Playback is its only
    consumer.
  - A copy rank beside the row-state-events fold's spine (decision 24): one `BIGINT` per
    records row of a repeated `record_id`, numbered as the spine numbers rows. Tier 1 and
    the stream head's live query read it, only when a kind repeats a `record_id` (sprint
    1 landed it, `build_copy_rank_sql` and the joined fold
    `build_copy_ranked_row_state_events_sql`). The joined fold's `record_identity` is both
    carried and ranked, so the rank orders copies as the published tail would; the
    identity domain is the one constant `RECORD_IDENTITY_COLUMNS`.
- **The notice channel.**
  - The module moves whole from `fabulexa_forge/exporters/notices.py` to the mode-neutral
    `fabulexa_forge/notices.py`, beside `errors` and `anchor`. It imports nothing from any mode, and tier 1 may import no mode code.
  - Its names and behaviour are unchanged. Nothing outside forge imports it.
  - `fabulexa_forge.playback` re-exports `Notice` and `NoticeSink`.
- **The stream head and render.** They change only in their calls: they pass the new fold
  keywords as off and import the moved notice channel. Their output is byte-identical.

## What Doesn't Change

- The stream head, its seek, `r` phase, render surface and `fabulexa-forge stream`. Their
  output stays byte-identical. Their seek still counts its offset by draining its bounded
  iterator.
- Shaped `window()` for both modes, and shaped `state(T)` over a dimensional shape. Their
  compiles, guards, notices and delivery classes are unchanged. They were measured under
  4 GiB on both real emits.
- The truncated-tape surface (`open_truncated_tape` and its builders). No relation it
  presents changes.
- The incremental driver's output, and the source mode's full export.
- Tier 1's event set, `seq` numbering and `ts` rendering on a conformant emit:
  - selection `properties` and `fields` stay projection only;
  - the fold is still invoked over the full property and field set;
  - the inclusive-T line, the half-open bounds, the bound and position errors, and the
    canonical order's prefix `(event_sim_time, event_class, family, source_identity,
    record_id)` are unchanged.
- The `slice_only` refusal: a named `slice_only` property still raises, on marked bundles
  too, because the column is present.
- The `PlaybackError` messages loom matches, `unknown kind` among them.
- The ledger's four demo-preset entries and its `datasets` entry. They stay with section 5.
- Pacing, sinks, sessions and per-table position. They stay above the seam, as before.

## Semantics

### Tier-1 bounded reading

Each selected atom is one query. The query is built from:
- the atom's fold, built unordered and invoked over the full property set and every
  available identity surface (record atoms), or over the full field set with
  `with_join_index` (membership atoms);
- the instance axis, as a semi-join on `record_id` with the ids bound as a parameter, never
  spliced into SQL text;
- the bounds `start ≤ event_sim_time < end`, each side omitted when `None`;
- an `ORDER BY` of the atom's canonical key (below), at the outermost SELECT.

Each query is read through `Emit.query_batches`, on its own cursor, in batches of a fixed
module constant: 8,192 rows, the stream engine's figure. It is not a knob, and no output
depends on it. The atoms merge lazily on the canonical key with a stable k-way merge, so an
atom's own order is kept. Python holds at most one batch per atom and the event being
yielded.

`seq` is entry-point-invariant without replaying the prefix:

- When `start` is given, `N` is the sum, over the atoms, of each atom's in-scope fold rows
  with `event_sim_time < start` (instance axis applied). Each atom's count is one
  aggregate statement, run when the answer is first pulled and before any batch cursor
  opens.
- A record atom's count reads the fold built with no after-image: `properties` empty,
  `change_scope` the full property set, `record_identity` empty. The fold's event set
  depends only on its change scope, never on its projection (derivations.md § The
  row-state-events derivation), so this count equals the count over the full fold row, and
  it skips the as-of carry over `history`. A membership atom's count reads its fold as
  built for the answer, unordered; the fold is two scans of its table (the join and leave
  arms).
- Probe pass: on security-logs the count over the no-after-image fold equals the event
  count of the full fold (756,968 for `host`; 1,407,867 for `host` +
  `host.roles__bound`).
- The first event yielded carries `seq = N + 1`. Later events count up from there.
- This equals the whole-tape numbering because `event_sim_time` leads the canonical key.
  Every in-scope event before `start` precedes every event at or after it, whatever the
  other key components are.

| Condition | Result |
|---|---|
| `events(None, None)` | Every in-scope event, `seq` 1, 2, …; identical to today's on a tape with no repeated `record_id` |
| `events(S, E)` | The events with `S ≤ event_sim_time < E`, `seq` continuing the whole-tape numbering; no row before `S` or at/after `E` reaches Python |
| `events(T, T)` | Empty; no statement runs |
| `start > end`, a negative bound | `PlaybackError` at the call, as today |
| `record_ids` / `owner_record_ids` given | Only those (owner) ids' rows are read, counted and numbered (instance restriction is part of "in scope", as today) |
| Two answers outstanding on one emit (`seek`'s halves, two heads) | Each holds its own cursors; pulling one never invalidates the other |
| An answer is closed or collected before exhaustion | Its cursors are released |
| A selected atom has no rows in range | It contributes nothing and closes its cursor at its first pull |

**Memory bound.**
- Python's share is O(atoms × batch × after-image width), independent of tape length. This
  is what the rewrite bounds.
- DuckDB's share still grows with the tape, under the connection's memory limit with
  spill, as for every forge read:
  - each record atom's fold evaluates over the kind's whole history whatever the bounds,
    because the as-of carry needs the prefix; the bounds filter its output, they do not
    shrink its input;
  - each atom's sort holds that atom's in-range rows, and the merge keeps every atom's
    query open, so a selection of k atoms holds k sorts at once;
  - all of it shares the one memory limit (3 GiB by default).
- The limit does not bound the process at 4 GiB. Measured in the probe pass, the process
  sits 1.1–1.5 GiB above DuckDB's buffer-managed memory (`duckdb_memory()`), and that
  margin is not Python's heap (about 40 MiB by `tracemalloc`). It is DuckDB's untracked
  allocations, the allocator's retained pages and the interpreter. A query that drives
  DuckDB to its limit therefore takes the process past 4 GiB. The 4 GiB rule is held by
  measurement on the real emits, not by the limit.
- This is the stream head's posture (2.79 GiB on security-logs `host`).

Measured in the probe pass with the bounded read prototyped (security-logs, `gate
--exclusive`, four threads, the 3 GiB limit, THP `madvise`):

| Call | Events | Peak | DuckDB buffers | Wall | Today |
|---|---|---|---|---|---|
| `events(None, None)`, `host` | 756,968 | **2.52 GiB** | 1.28 GiB | 13.7 s | 3.75 GiB, 14.1 s |
| `events(None, None)`, `host` + `host.roles__bound` | 1,407,867 | **2.61 GiB** | 1.28 GiB | 18.2 s | not measured |
| `seek(slice_at/2)`: snapshot, then the tail | 372,263 | **1.69 GiB** | 1.14 GiB | 8.5 s | 3.71 GiB, 13.6 s |
| `events(None, None)`, `host`, duplicated bundle, copy key of decision 24 | 866,806 | **2.94 GiB** | 1.34 GiB | 21.4 s | — |
| the same, with the full after-image tail in the `ORDER BY` | 866,806 | **4.47 GiB** | 2.95 GiB | 17.5 s | — |

What still grows with the tape is DuckDB's share. On a scaled synthetic `host` (120
records, 20 tracked properties), quadrupling the tape took the Python heap from 38.8 to
38.9 MiB, DuckDB's buffers from 0.05 to 0.21 GiB and the process from 0.34 to 0.64 GiB.
Today's code at the same two sizes: 100 and 404 MiB of Python heap (a ratio of 4.0).

### Canonical order and copies

Within a record atom the order key is `(event_sim_time, event_class, record_id)`. When the
kind's records table repeats a `record_id` on the branch, copies at one
`(event_sim_time, event_class)` come in the order of their full fold row's after-image
columns, in fold column order, compared as `VARCHAR`, `NULLS FIRST`: the stream head's
repeat tail, taken over tier 1's full fold row. The repeat is checked once per atom at
first pull by the stream engine's one-row count (`count(*) - count(DISTINCT
record_id)`). On a conformant emit the key and the output are exactly today's.

That order is computed once per records row, not per event (decision 24):

- `copy_rank` is the `dense_rank()` of a records row among the rows of its `record_id`,
  ordered by the columns the fold reads off the row itself: `presentation_id`, the
  identity surfaces and the current-value properties (each any-kind one with its
  `ref_kind__<p>`), in fold column order, each as the after-image renders it (the fold's
  codec `VARCHAR`), `NULLS FIRST`.
- The key continues with `copy_rank`, one `BIGINT`.
- This is the same order as the full after-image tail. Copies read one `history`, so at
  one instant their tracked columns are equal and cannot decide the comparison; the first
  column that differs is a row-read column, the same at every instant.
- Copies that tie on every row-read column take one rank and give byte-identical events.
- Measured in the probe pass on a duplicated security-logs bundle: the full tail in the
  `ORDER BY` peaks at 4.47 GiB (DuckDB at its limit); `copy_rank` gives the same events
  (equal hash) at 2.94 GiB.

Within a membership atom the key is the fold's own key,
`(event_sim_time, event_class, record_id, <field tail>)`, followed by `join_index`.

Across atoms the merge key is today's `(event_sim_time, event_class, family,
source_identity, record_id)`. No two atoms tie on it, because family and source identity
differ.

The fold is invoked over the full property set and every available identity surface. So
the record tail, and with it the copy order and `seq`, does not depend on `properties` or
`identity`. Events that tie on the whole key are byte-identical in every published field
under every projection, so their relative order cannot show.

| Records rows for one `record_id` | Events | Order among them at one `(event_sim_time, event_class)` | `seq` |
|---|---|---|---|
| 1 (conformant) | 1 + U + D | — | one per event |
| n identical copies | n·(1 + U + D) | Byte-identical events; order invisible | one per event: n consecutive numbers per instant and class |
| n conflicting copies | n·(1 + U + D) | By the full fold row as `VARCHAR`, `NULLS FIRST`. The same at every instant where the copies both have an event (below) | one per event |
| A `d` from each of n copies at one instant | n `d` events | `d` images are all `NULL`, so they tie and are identical | one per event |

**Why a copy keeps its place.** Every copy reads its record's one `history`, so at a
given instant the copies' tracked values are equal. No corrupter writes an identity column
(corrupters.md decision 26), so the copies' `record_index`, `origin` and `origin_number`
are equal too. Copies can differ only in their own rows' current-value properties and
`presentation_id`, which do not change between instants. So the first column that tells
two copies apart is the same at every instant, and a copy that leads at one instant leads
at every instant where both copies have an event. Copies that differ only in a column the
fold does not carry (a tracked column's records cell, a `slice_only` or provenance column)
give byte-identical events: the "n identical copies" row. The probe pass confirmed it on
both worlds: a `mutate_cells` on a tracked property's records cell (`patient.status` on
the bed world, `host.breadth` on security-logs) leaves the copies' events identical,
because the fold reads tracked values from `history`. Only a difference in a row-read
column (a constant property such as `name`, or `presentation_id`) makes copies conflict.

**What a student sees.** A duplicated record's events come n at a time, one per copy, with
consecutive `seq`, in the same order every run. Where the copies agree in every published
field the student sees the same event n times; where they differ the copies come sorted by
their values. The manifest (`defects.json`) says which record was duplicated. On the
probe's corrupted bed world, Alice (p001) has three copies, one whose `name` a typo made
`Alcie`. Each of her three events (created, admitted, discharged) comes three times, with
consecutive `seq`: the `Alcie` copy first, then the same `Alice` event twice, in every run.
Today's code gave three different orders in 30 runs of the same bundle.

**How this compares with the other surfaces on the same record.**
- The stream head sorts a kind stream's copies by its own projected after-image, so it
  agrees with tier 1 when the stream projects the kind's full property set
  (`record_index`, `origin` and `origin_number` never differ between copies, and
  `presentation_id`, which a corrupter may mutate, leads both tails). Under a narrower
  projection the two can order
  copies differently. Tier 1 cannot follow the stream head there: its order and `seq` must
  not depend on `properties`.
- Source's event log numbers copies by their records-row ordinal, which sorts whole
  records rows by typed value in sidecar column order. It can disagree with tier 1, for
  example on copies that differ in a tracked column's records cell (tier 1 sees no
  difference) or in a numeric constant compared as text (`'10'` before `'9'`).
- Each surface is deterministic, and none presents copy identity. The relative order of a
  defect's copies is not a fact any of them promises to share.

The snapshot uses the same kind of rule over what it publishes:

- `record_state` orders `(created_sim_time, record_id)`. When the kind repeats a
  `record_id`, it continues with every other column the table publishes, in table order,
  as `VARCHAR`, `NULLS FIRST` (the `_ts` siblings excluded; they render the raw columns).
  Two rows that still tie are identical in every published column. The order may depend
  on the projection; no `seq` rides it. This is the stream head's seek-snapshot rule.
- `membership_state` orders `(joined_sim_time, record_id, <field tail>, join_index)`:
  today's order, with `join_index` breaking only the ties that were byte-identical before,
  as in the event order.

**The consistency algebra on a duplicated record.**
- ⊕ keys record state on `record_id`. On a kind with a repeated `record_id`, there is no
  single state per key.
- So the algebra's guarantee is conditional there, as it is for family-C and family-E
  defects. The duplicate is a declared defect (`defects.json` names the check it breaks),
  and the manifest is the answer key.
- Determinism holds unconditionally: the same tape and selection give the same events,
  `seq` and tables.
- A corrupted membership table can repeat `(record_id, join_index)` (a `duplicate_rows`
  copy keeps its source's `join_index`). ⊕ on a `leave` is then ambiguous between the
  copies, and the guarantee is conditional in the same way.

### What tier 1 shows

**Record after-image and `record_state`.** The record `after` map and the `record_state`
table carry the same identity surfaces, in contract column order, ahead of the properties.

| Surface | Source | In `identity`'s domain | Default (`identity=None`) |
|---|---|---|---|
| `record_id` | the records row | yes; required in every published set | published |
| `presentation_id` | the records row, when the kind mints one | yes; only on a minting kind | published when minted |
| `record_index` | the records row (dense, 0-based creation order per kind) | yes | published |
| `origin` | the records row (`listed`, `generated…`, `arrives:<stream>`, `made_by:<type>.<step>`, `engine`) | yes | published |
| `origin_number` | the records row (number within its cause; `NULL` for a listed row or an engine kind named by the engine) | yes | published |

- `record_state` column order:
  1. `record_id`, then `presentation_id` when published;
  2. `created_sim_time`, `active`, `deactivated_at`;
  3. the published ones of `record_index`, `origin`, `origin_number`;
  4. the selected properties in sidecar order, each any-kind `prop__<p>` followed by its
     `ref_kind__<p>`;
  5. the `_ts` siblings.
- This moves `presentation_id`. Today `record_state` carries it after `deactivated_at`
  (the state-at fold's own order); in the new order it sits second, as in the contract
  and in the `after` map (decision 25). Tier 1 states this order at its own outermost
  `SELECT`; the state-at fold keeps `presentation_id` after `deactivated_at` and puts
  `record_identity` after it. nhs `patient` mints a `presentation_id`, so loom's nhs board
  sees the move.
- `after` map key order: `record_id`, `presentation_id`, `record_index`, `origin`,
  `origin_number` (each when published), then the selected `prop__<p>` keys, each any-kind
  one followed by `ref_kind__<p>`.
- Every `after` value is codec `VARCHAR` or `None`, as today.
- A `d` event's `after` is `None`, as today.

**The default property set** (`properties=None`) stays the kind's full tracked + constant
set in sidecar order. Engine-written properties ride it like author properties:
`state__<L>`, `run__<L>`, `capacity__units`, `capacity__queue`, `booking__next_opening`,
and `capacity__allocated` where the sidecar declares it tracked (the spanning fixture;
the bed world declares it `slice_only`). `slice_only` ones stay out (`entered__<L>`,
`capacity__retiring`, the booking constants). The rule is the sidecar's temporal class,
never a list of names. A named property may be engine-written, named bare
(`state__fulfilment`), as today.

**The any-kind pair.**
- When `prop__<p>` is selected and `<p>` is an any-kind reference, `ref_kind__<p>` rides
  beside it in the event `after` map, as it already does in `record_state`.
- It is never selectable on its own: selecting `<p>` selects the pair.
- The values are the fold's: for a tracked reference, split from the as-of history value;
  for a constant one, verbatim.
- A fixed reference stays one column, the id.
- `ref_index__<p>` rides no tier-1 answer (decision 21). The referenced record's index is
  its `record_index`, one join away.

**Membership events and `membership_state`.**
- The `after` payload key order is `record_id`, `join_index`, then the selected fields'
  columns (`elem__<f>`, or `member__<f>__kind` / `member__<f>__id`) in element-schema
  order.
- `membership_state` columns: `record_id`, `joined_sim_time`, `join_index`, the selected
  fields, then `joined_sim_time_ts` when the anchor resolves.
- `PlaybackEvent.join_index` is the row's `join_index` as an `int` on a `join` or a
  `leave`, and `None` on a record event. The `after` map carries the same value as its
  decimal string, like every `after` value; `membership_state` carries it as `BIGINT`.
- `join_index` is always published. It is the membership row's key with `record_id`, and
  no projection removes it.

| Condition | Result |
|---|---|
| An owner holds equal members twice (bed t002 holds s001 twice) | The two `join`s carry different `join_index`; each `leave` carries the `join_index` of the row it closes |
| A same-owner, same-instant tie on every field | Ordered by `join_index` |
| ⊕ on a `leave` | Removes the containment row matching `(record_id, join_index)`. This is exact where today's `(record_id, payload)` match was ambiguous: two equal rows of one owner open at once |
| `seek(T)`: a containment row in its snapshot, and the row's later `leave` in its events | Both carry the same `join_index` |

**Collections are named as the engine names them.**
- A `MembershipAtomSelection`'s `property_name` is the sidecar's `property` for the table,
  for example `capacity__holders`, `waiters`, `roles__bound`, `booking__free_list` or
  `pairs`.
- The table is the entry `Sidecar.membership_table(owner_kind, property_name)` returns.
  Its name is never composed.
- An absent pair raises `PlaybackError` naming the pair, as today.

**Engine kinds and their collections are ordinary atoms** (`engine__queue`,
`engine__decision`, `engine__queue.waiters`, `engine__pairing.pairs`).

### The marked-bundle rule for atom selections

On a bundle whose `base.json` carries `forge_corruption`, a name a selection gives that the
bundle's table lacks is omitted. Each omission gives one
`column-absent-from-corrupted-bundle` notice, at open. On an unmarked bundle the same name
raises the `PlaybackError` it raises today.

| Site | Absent on a marked bundle | Result | Notice site label |
|---|---|---|---|
| `RecordAtomSelection.properties` entry | the `prop__<p>` column | omitted from the projection (`omitted from the output`); the remaining named properties apply; if none remains, the projection is identity + lifecycle only | `record atom '<kind>' (properties)` |
| `MembershipAtomSelection.fields` entry | every column of the field's shape | omitted from the projection (`omitted from the output`) | `membership atom '<owner>.<property>' (fields)` |
| `RecordAtomSelection.identity` entry | — (no operation drops an identity column) | strict: `PlaybackError` as on an unmarked bundle | — |
| `kind`, or the `(owner_kind, property_name)` pair | — (no operation removes a table) | strict: `PlaybackError` | — |
| A named property that is present but `slice_only` | — | strict: `PlaybackError` (the column is present) | — |
| `properties=None` / `fields=None` | — | the full set the bundle's own sidecar declares; a renamed column appears under its new name; no notice | — |

- Why identity, kinds and tables stay strict: no corrupter operation can make them absent.
  No operation removes a table, and identity columns are never corruption-selectable
  (corrupters.md decision 26), `schema_drift` included. So the owner's ruling, "a column a
  selection names but the bundle lacks gives the notice", has no case at those sites. A
  miss there is a caller's error on any bundle, and it raises. This is the ruling, not a
  narrowing of it, and it is the streaming eager pass's split.
- A property name that is also an identity surface name (`origin`, say) and has no
  `prop__<name>` column: on a marked bundle the marked-bundle rule wins, so the name gives
  the notice and is omitted. The bundle may have dropped an author property of that name,
  and the ruling covers any name the bundle lacks. On an unmarked bundle
  `PropertiesDisjointFromIdentity` refuses it with its remedy. (Today `origin` is not an
  identity surface, so the same name raises `kind … has no property 'origin'`.)
- A reference field is present only when both its columns (`member__<f>__kind`,
  `member__<f>__id`) are (`field_resolves`, the predicate the fold already uses). A field
  missing either is absent for this rule: named, it gives the notice and is omitted whole;
  under `fields=None` it is not in the set. The surviving half is never published,
  because a reference is never half-present.
  - The same predicate builds the full field set the fold is invoked over, not only the
    named fields. Today's full set keys off `member__<f>__kind` alone, so on a bundle
    missing `member__<f>__id` the head opens and the first pull raises `ExportError` from
    the fold (probe pass, hand-made bundle). A named-field omission alone would not fix
    that.
  - `corrupt` cannot produce this case: `schema_drift` refuses every reference column
    ("touches only non-reference prop__ / elem__ columns"). It arises only on a
    hand-edited bundle (decision 23).
- The notice names the bundle table (`records__<kind>`, or the located membership table)
  and the name as the selection spells it (bare).
- Each `(table, column, site)` gives one notice.
- The event set and `seq` are the same whether or not the selection names the absent
  column, because the fold reads the bundle's full declared set. Against the clean bundle
  they differ: a dropped tracked column leaves the change scope, so its `u` events are gone
  (on the probe's bed world, dropping `patient.status` left each patient its `c` event
  only).
- A tracked column dropped by `schema_drift` leaves its `history` rows orphaned. They are
  not reconstructed: the bundle's own declared break, delivered as it is.

**Where notices go.**
- `open_playback` takes a required `NoticeSink` and calls it synchronously for each notice
  while resolving the selection, before it returns.
- Tier-1 asks emit no notices: every notice is a fact of the selection and the sidecar.
- A caller that wants silence passes a discarding sink, `lambda _notice: None`, as for the
  shaped and stream heads. `NoticeSink` is `Callable[[Notice], None]`; forge ships no named
  discarding sink, since a one-line lambda states the choice where it is made.
- Loom reads `code` and `message` from each notice and prints the notices it has collected
  to stderr once, after it builds a board. Tier 1's notices come at open, during the
  build, so loom prints them.

### Snapshot instance axis

- `record_state(kind)` keeps only rows whose `record_id` is in the record atom's
  `record_ids`, when given.
- `membership_state(owner, property)` keeps only rows whose owner `record_id` is in
  `owner_record_ids`, when given.
- Both filters are SQL row selection on the fold's relation, with ids bound as a parameter.
  Every surviving value equals its unrestricted value.
- So `seek(T)`'s two halves select the same instances, and the consistency algebra holds
  under every instance restriction.

### Shaped `state(T)` over a source shape

`state(T, tables=S)` over a source shape is the source mode's horizon compile at the
inclusive position T, with the event log taken from the tape start:

- one truncated tape at T;
- the whole-config plan built once against its sidecar view (plan notices reach the head's
  sink);
- the state and junction specs as the full-export render under the plain shadow wrap;
- the event log as the log numbered over the tape at T, every row kept (narrowed from
  instant 0), under the materialized shadow wrap;
- then the elected-key check over the selected units against the tape at T, whose
  `elected-key-duplicate` notices follow the plan notices.

`window(T1, T2)` is the same compile at `T2 − 1` with the log narrowed from `T1`.

| Condition | Result |
|---|---|
| Any T, any selection | Each selected table equals today's `state(T)` value, row for row (the log at T is still the full export's leading prefix, `id` included) |
| `T ≥ slice_at` | The bridging theorem holds: equal to the full export |
| A conflicting elected key at T | One `elected-key-duplicate` notice per affected unit and key, on every `state` ask that meets it, as `window()` gives on every window; the ask answers |
| T before the tape's first event | Every state and junction table empty, the log empty; no notice beyond the plan's |
| T inside an instant several events share | The tape at T holds every event at T, so the tables are state after the whole instant and the log keeps every row at T, as `window(…, T + 1)` |
| `state(T)` and `window(T1, T + 1)` over one shape | Every state and junction table is equal; the window's log is the state log's rows with `event_sim_time ≥ T1` |
| A dimensional shape | Unchanged: `build_query_specs` over the truncated tape with `base_relations` |
| A calendar-only or supplement-only selection | Unchanged: no horizon opened, no notice |

The data-guard posture is unchanged: a source shape's `state` never refuses for data, as
its `window` never does.

**Why the tables equal today's at every T, not only at the T tried.**
- The plan is the same: both compiles build the whole-config source plan against the
  tape's sidecar view, and the plan has no windowed variant.
- A state or junction table is the same SQL under the same wrap. Today's post-compile
  rewrite is the plain shadow wrap.
- The log at `log_from_sim_time = 0` is the full-export log over the same tape, filtered on
  `event_sim_time >= 0`. Every row passes, because sim-time is never negative. The `id`
  numbering runs before the filter, so it is unchanged.
- A materialized wrap changes how often DuckDB derives a relation, not its rows.
- So the only output difference is the elected-key check's notices, which today's path
  never ran. At `T ≥ slice_at` the tape at T is the whole emit, and the bridging theorem
  is today's.

### What a student sees in loom

| Change | What loom changes | What a student sees |
|---|---|---|
| `open_playback(…, notice_sink)` | Passes the sink its opener already holds (one argument at its `open_playback` call) | Nothing new on a clean bundle |
| Selections keyword-only | Its one positional test call; `sub_types` / `owner_sub_types` and `kind: actor` go anyway (Doc 4, format 15) | Nothing |
| `record_state` gains `record_index`, `origin`, `origin_number`, engine-written `prop__state__<L>` / `prop__run__<L>` / `prop__capacity__*`, and `ref_kind__<p>`; `presentation_id` moves from after `deactivated_at` to second (nhs `patient` mints one) | Columns pass through; its test asserting `sub_type` changes. A DuckDB or Postgres target provisioned under the old pin fails loom's column-name check and is provisioned afresh | The feature-row extract shows each record's creation order, its cause (e.g. `arrives:referrals`), its lifecycle state and run, a bed's capacity, and which kind an any-kind reference names |
| `membership_state` / membership events gain `join_index` | Nothing, beyond provisioning a target afresh as above | Membership extracts gain the column; two stays of one patient in one bed are told apart |
| A selection naming a column a corrupted bundle lacks | Nothing | The column is missing from the extract and a notice is printed, instead of a plan error |
| `snapshot` honours `record_ids` / `owner_record_ids` | Nothing (fixes a silent loom bug) | Only the records the plan selected |
| Collections by engine name | Board configs name `capacity__holders`, `waiters`, `roles__bound` | Collections under the names the bundle's `base.json` documents |
| Copies replay in a fixed order | Nothing | A duplicated record's events come in the same order every run |
| Shaped `state()` over a source shape works at real scale | Nothing | A source-shaped board over security-logs or nhs can seek. Each such ask takes seconds at real scale (§ Real-emit bounds) and loom runs it on its tick, so the board stalls for that long |
| `state()` over a source shape gives `elected-key-duplicate` | Nothing; loom collects it, but prints notices only after build, so a notice from a tick-time `state` ask is not shown today | Nothing yet; loom's own step decides whether to show it |

### Real-emit bounds

Every call below must peak under 4 GiB: principle 3's working rule, measured at the default
four DuckDB threads and the 3 GiB memory-limit default, under `gate --exclusive`, with THP
recorded. The time bounds exist for two reasons:

- loom's own spec runs every seam ask on its 50 ms tick, with no timeout, so a slow call
  stalls the whole board for its length and the next tick jumps the frontier by that much.
  At build loom makes the opens and one `state` ask per relation connector; on the tick it
  makes shaped `window` and `state` asks and tier-1 `snapshot` asks. It never calls
  tier-1 `events` or `seek`;
- tier 1's rewrite must not trade memory for a large slowdown.

The time bounds are regression bounds against today's figures. They are not a latency
promise. No forge change makes a horizon compile over a real emit fit a 50 ms tick: its
cost is the reconstruction itself, seconds at real scale. Where loom runs those asks, and
what a board shows while one runs, is loom's design. The migration note states the figures
plainly so loom's re-pin meets them as facts.

A peak breach is a defect, fixed before the fold (principle 3's working rule). A time
breach is reported to control with its figure and its cause. It is a performance item
under principle 3, not a fold blocker, unless control rules otherwise.

| Call | Peak | Time | Why |
|---|---|---|---|
| tier-1 `events(None, None)`, largest kind by events (security-logs `host`), on the clean emit and on a bundle that duplicates `host` rows | < 4 GiB | ≤ 30 s (today 14.1 s) | the bounded read must not cost more than 2× today's; a repeated `record_id` switches the copy key on (probe: 2.52 and 2.94 GiB) |
| tier-1 `seek(T)` at slice_at × ¼, ½, ¾ (snapshot plus the whole tail) | < 4 GiB | ≤ 30 s each | as above; it includes the SQL count |
| tier-1 `snapshot(T)` at the same positions | < 4 GiB | ≤ 5 s each (today 0.5 s) | loom asks it on the tick when an atom one-shot strip fires or re-arms |
| shaped `window` and `state` over a source and a dimensional shape at the same positions, and `state` at `slice_at` | < 4 GiB | ≤ 60 s each (today's working calls 1.9–7.8 s) | loom asks `window` on each cadenced flush and `state` on each one-shot strip, on the tick; a board played to its end asks `state` at `slice_at` (probe: 3.36 GiB on security-logs, the largest peak measured) |

## Configuration

No YAML changes. The playback seam is a library surface. Shape configs (dimensional,
source) and stream configs are unchanged, and the only config-visible change is a notice
`state(T)` now gives:

```text
notice: elected-key-duplicate …    # now from shaped state(T) over a source shape too,
                                   # exactly where window() already gave it
```

The library call a loom plan makes, after this change:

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

## Interface Contracts

### Runtime Types

```python
@dataclass(frozen=True, kw_only=True)
class RecordAtomSelection:
    """Select one kind's records, with properties, instances and identity.

    kind: a declared type or an engine kind (`records__<kind>` in the sidecar).
    properties: bare property names riding after-images and snapshot rows, of
        temporal class tracked or constant (author or engine-written); the
        empty tuple means identity + lifecycle only; None means the full
        selectable set — every tracked + constant property, sidecar order.
        A slice_only property fails at open. Projection only — never the
        event row set, its order, or seq. Selecting an any-kind reference
        selects its ref_kind__ column with it. On a marked bundle a name the
        bundle's table lacks is omitted with a notice.
    record_ids: the instance axis — restrict events, the seq count and
        record_state to these ids; None means no restriction. Non-empty when
        given. Unknown ids select nothing (never an error).
    identity: the identity surfaces the event `after` map and the
        `record_state` table carry, in contract column order whatever the
        order given; must contain 'record_id'. Domain: 'record_id',
        'presentation_id' (a minting kind only), 'record_index', 'origin',
        'origin_number'. None means every available surface. Projection
        only — never the typed PlaybackEvent fields, the event row set, its
        order, or seq. Strict on a marked bundle too.
    """

    kind: str
    properties: tuple[str, ...] | None
    record_ids: frozenset[str] | None
    identity: tuple[str, ...] | None = None


@dataclass(frozen=True, kw_only=True)
class MembershipAtomSelection:
    """Select one membership table, with fields and owner instances.

    owner_kind: the owning kind.
    property_name: the collection as the sidecar names it (`property` of the
        membership entry): an author collection, or an engine-written one
        such as `capacity__holders`, `waiters`, `roles__bound`. The table is
        found through Sidecar.membership_table.
    fields: bare element-schema field names riding payloads and containment
        rows; the empty tuple means owner identity and join_index only; None
        means the full field set. Projection only. On a marked bundle a name
        the table lacks is omitted with a notice.
    owner_record_ids: restrict events, the seq count and membership_state to
        these owners; None means no restriction. Non-empty when given.
    """

    owner_kind: str
    property_name: str
    fields: tuple[str, ...] | None
    owner_record_ids: frozenset[str] | None


@dataclass(frozen=True, kw_only=True)
class PlaybackSelection:
    """The head's full atom selection: at most one RecordAtomSelection per
    kind and one MembershipAtomSelection per (owner_kind, property_name); at
    least one selection overall."""

    records: tuple[RecordAtomSelection, ...]
    memberships: tuple[MembershipAtomSelection, ...]


@dataclass(frozen=True)
class PlaybackEvent:
    """One ordered change event on the seam's canonical event-time line.

    seq: 1-based position in the canonical total order over the whole
        in-scope stream; a pure function of (tape, selection).
    op: 'c'/'u'/'d' for record events; 'join'/'leave' for membership events.
    atom: the population the event belongs to.
    record_id: the changed record's id, or the membership owner's id.
    presentation_id: the record's surrogate when the kind mints one and the
        event is not a 'd'; None on membership events.
    join_index: the membership row's join_index on a 'join' or 'leave' —
        with record_id, the row's key; None on record events.
    event_sim_time: the raw event-time key (ns).
    ts: offset-bearing ISO-8601 str when the anchor resolves, else the raw
        event_sim_time int.
    after: the projected after-image, every value codec VARCHAR or None;
        None on a 'd'. Record events: the published identity surfaces, then
        the selected prop__<p> (each any-kind one followed by ref_kind__<p>).
        Membership events: record_id, join_index (its decimal string), then
        the selected fields' columns.
    """

    seq: int
    op: Literal["c", "u", "d", "join", "leave"]
    atom: RecordAtom | MembershipAtom
    record_id: str
    presentation_id: str | None
    join_index: int | None
    event_sim_time: int
    ts: str | int
    after: dict[str, str | None] | None
```

### Functions

```python
def open_playback(
    emit: Emit,
    selection: PlaybackSelection,
    anchor: EffectiveAnchor | None,
    notice_sink: NoticeSink,
) -> Playback:
    """Bind a tier-1 head to an open emit and an atom selection.

    Sidecar-only: enforces the single-branch guard, resolves every selection
    element against the sidecar (kinds and membership tables through the
    reader; membership tables through Sidecar.membership_table), and applies
    the marked-bundle rule — on a bundle whose sidecar carries
    forge_corruption, a properties or fields name the bundle's table lacks
    is omitted and one column-absent-from-corrupted-bundle notice per
    (table, column, site) is delivered to notice_sink before return. Reads
    no table row. Every later ask is pull-only and emits no notice.

    Args:
        emit: An open emit (version-gated by open_emit).
        selection: The atom selection.
        anchor: The resolved effective anchor, or None for raw sim-time.
        notice_sink: Receiver for the selection's notices (required; a
            caller wanting silence passes a discarding sink).

    Returns:
        A Playback head bound to (emit, resolved selection, anchor).

    Raises:
        PlaybackError: The selection fails a rule — empty selection, duplicate
            atom, unknown kind, unknown membership pair, on an unmarked bundle
            an unknown property or field, a duplicate property or field, a
            slice_only property, an empty record_ids / owner_record_ids, an
            identity rule (empty, duplicate, outside the domain, no record_id,
            presentation_id on a non-minting kind, a surface records__<kind>
            does not declare), a property naming an identity surface the kind
            has no prop__ column for.
        ExportError: The single-branch guard trips (passed through).
    """


class Playback:
    def events(
        self, start_sim_time: int | None, end_sim_time: int | None
    ) -> Iterator[PlaybackEvent]:
        """In-scope events with start <= event_sim_time < end, canonical order.

        Lazy: no statement runs until the first pull. Then, when start is
        given, one count per atom fixes the seq offset N (in-scope events
        before start); then each atom's bounded, ordered query is read in
        batches on its own cursor and the atoms merge lazily. Memory on the
        Python side is bounded by one batch per atom. Cursors are released
        on exhaustion, close or collection.

        Args:
            start_sim_time: Inclusive lower bound (ns), or None.
            end_sim_time: Exclusive upper bound (ns), or None.

        Returns:
            A lazy iterator; seq continues the whole-tape numbering.

        Raises:
            PlaybackError: A negative bound, or start > end (at the call).
            RunDatabaseError: A statement fails (from the pull that ran it).
        """

    def snapshot(self, at_sim_time: int) -> PlaybackSnapshot:
        """Point-in-time state at inclusive T, the instance axis applied.

        Args:
            at_sim_time: The inclusive position T (ns); >= 0.

        Returns:
            A lazy PlaybackSnapshot; each table materializes on first access.

        Raises:
            PlaybackError: at_sim_time < 0.
        """

    def seek(self, at_sim_time: int) -> PlaybackPosition:
        """snapshot(T) composed with events(T + 1, None); both halves lazy and
        independently pullable.

        Args:
            at_sim_time: The inclusive position T (ns); >= 0.

        Returns:
            A PlaybackPosition.

        Raises:
            PlaybackError: at_sim_time < 0.
        """


class PlaybackSnapshot:
    def record_state(self, kind: str) -> pyarrow.Table:
        """The kind's state at T: record_id, presentation_id (when published),
        created_sim_time, active, deactivated_at, the published record_index /
        origin / origin_number, the selected prop__<p> (each any-kind one
        followed by ref_kind__<p>), then the _ts siblings when the anchor
        resolves. Rows restricted to record_ids when given; ordered
        (created_sim_time, record_id), then — when the kind repeats a
        record_id — every other published column in table order (the _ts
        siblings excluded) as VARCHAR NULLS FIRST. Typed at zero rows.

        Args:
            kind: A kind named by the head's selection.

        Returns:
            The materialized table; identical on repeated calls.

        Raises:
            PlaybackError: kind is not in the head's selection.
        """

    def membership_state(self, owner_kind: str, property_name: str) -> pyarrow.Table:
        """Containment at T: record_id, joined_sim_time, join_index, the
        selected fields' columns, then joined_sim_time_ts when the anchor
        resolves. Rows restricted to owner_record_ids when given; ordered
        (joined_sim_time, record_id, <field tail>, join_index). left_sim_time
        is never present. Typed at zero rows.

        Args:
            owner_kind: The owner kind of a selected membership table.
            property_name: Its collection, as the selection names it.

        Returns:
            The materialized table; identical on repeated calls.

        Raises:
            PlaybackError: The pair is not in the head's selection.
        """
```

The source mode's horizon compile, shared by the windowed compile and shaped `state(T)`:

```python
def build_source_horizon_specs(
    emit: Emit,
    config: ExportConfig,
    anchor: EffectiveAnchor,
    election: Election,
    at_sim_time: int,
    log_from_sim_time: int,
    notice_sink: NoticeSink,
    *,
    tables: Collection[str] | None,
) -> list[QuerySpec]:
    """The source mode's compile at one inclusive position, optionally a selection.

    Opens the truncated tape at at_sim_time, builds the whole-config plan once
    against its sidecar view (plan notices to notice_sink), and compiles it with
    every base read shadowed by the tape's relations: a state or junction unit's
    full-export render under the plain wrap; the event log numbered over the
    tape at at_sim_time and kept from log_from_sim_time (each kept row with its
    whole-tape id), under the materialized wrap. Then runs the elected-key check
    over the selected units against the tape, its notices after the plan's.
    Specs carry write_mode 'create'; the windowed caller sets its delivery
    write modes.

    Args:
        emit: The open physical emit.
        config: The export config (mode: source).
        anchor: The resolved wallclock anchor.
        election: The resolved key-election view.
        at_sim_time: The inclusive position the tape is truncated at. Any int:
            below the first event instant (a negative value included) the tape is
            empty; the windowed caller compiles a window [0, 0) at -1.
        log_from_sim_time: The event log keeps rows with event_sim_time at or
            after this instant; 0 keeps every row.
        notice_sink: Receiver for plan notices, then elected-key notices.
        tables: Output table names to return (set semantics), or None for
            every unit; each must be an output table of the plan.

    Returns:
        One QuerySpec per selected unit, declared order, the event log last.

    Raises:
        ExportError: A source business rule fails for the plan at the position.
    """
```

The derivations folds gain these keywords. The signatures show only the added parameters.
Every existing caller other than tier 1 passes the "off" value.

```python
def build_row_state_events_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    ordered: bool,
    with_row_ordinal: bool,
    record_identity: tuple[str, ...],
) -> str:
    """... (unchanged contract) ...

    record_identity: identity columns to carry from the event's own records
        row, a subset of ('record_index', 'origin', 'origin_number') each
        present in the sidecar's column list; emitted after presentation_id
        and before the prop__ columns, in contract order whatever the order
        given, cast to codec VARCHAR, NULL on a 'd' row. () carries none —
        byte-identical to the fold before this parameter. The event set and
        its order never depend on it.

    Raises:
        ExportError: record_identity names a column outside the subset, or
            one the kind's table does not declare (the caller resolves it).
    """


def resolve_stream_columns(
    sidecar: Sidecar,
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> list[str]:
    """... (unchanged contract) ... with record_identity's columns after
    presentation_id, contract order — the one column-order producer for the
    fold's SELECT, the stream engine and the Debezium schema builder."""


def fold_row_column_names(
    sidecar: Sidecar,
    kind: str,
    properties: frozenset[str],
    record_identity: tuple[str, ...],
) -> list[str]:
    """... (unchanged contract) ... ROW_STATE_EVENT_COLUMNS followed by
    resolve_stream_columns(sidecar, kind, properties, record_identity)[1:] —
    the names of the fold row build_row_state_events_sql emits for the same
    arguments."""


def build_state_at_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    properties: frozenset[str],
    horizon_ns: int,
    *,
    ordered: bool,
    record_identity: tuple[str, ...],
) -> str:
    """... (unchanged contract) ...

    record_identity: as for row-state-events — carried verbatim from the row's
        own records row after deactivated_at and presentation_id (when the kind
        mints one) and before the prop__ columns, contract order, raw type (not
        cast). () is byte-identical to the fold before this parameter. Tier 1's
        record_state states its own column order (presentation_id second) at
        its outermost SELECT.
    """


def build_membership_events_sql(
    sidecar: Sidecar,
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...],
    *,
    ordered: bool,
    with_join_index: bool,
) -> str:
    """... (unchanged contract) ...

    with_join_index: True carries the row's join_index (BIGINT, never cast)
        as the first payload column after op, and appends it as the last
        component of the ORDER BY; False is byte-identical to the fold
        before this parameter.
    """


def fold_row_column_names(  # membership_events
    sidecar: Sidecar,
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...],
    *,
    with_join_index: bool,
) -> list[str]:
    """... (unchanged contract) ... with 'join_index' after 'op' under
    with_join_index — the names of the fold row build_membership_events_sql
    emits for the same arguments."""


def build_membership_state_at_sql(
    sidecar: Sidecar,
    fork_path: str,
    owner_kind: str,
    property_name: str,
    fields: tuple[str, ...],
    horizon_ns: int,
    *,
    ordered: bool,
) -> str:
    """... (unchanged contract) ... with canonical columns record_id,
    joined_sim_time, join_index (BIGINT), then the fields; declared order
    (joined_sim_time, record_id, <field tail>, join_index) — today's order
    with join_index as the last tie-breaker.

    ordered: True returns the statement with its declared ORDER BY; False
        omits it, for a caller that filters and orders at its own outermost
        SELECT (tier 1's snapshot, which applies owner_record_ids there).
        Required, as on every other fold.
    """
```

Tier 1's snapshot builds both state folds with `ordered=False` and states, at its own
outermost `SELECT`, the instance semi-join and the table's order (§ Canonical order and
copies). Tier 1's event queries build both event folds with `ordered=False` likewise.

When a record atom's kind repeats a `record_id`, the event query also needs each event's
`copy_rank` (decision 24). It is computed over the kind's records rows and joined to the
fold's rows on `(record_id, row_ordinal)`, so that query builds the fold with
`with_row_ordinal=True` and drops `row_ordinal` and `copy_rank` from the published row.
On a conformant emit neither is built. The rank must number rows exactly as the fold's
own spine does, so it lives in the derivations layer beside that spine, not in tier 1,
which may not reach the spine's private builder. The cut makes it a helper,
`build_copy_rank_sql(sidecar, fork_path, kind, properties, record_identity)`, rather than a
keyword on the fold (`docs/sprints/playback-over-declared-types-cut.md`, cut decision 3).
The probe prototyped it with that builder. Sprint 1 added the joined form,
`build_copy_ranked_row_state_events_sql(sidecar, fork_path, kind, properties,
change_scope, record_identity)`: the fold (`with_row_ordinal=True`, `row_ordinal` dropped)
joined to the rank, which tier 1 and the stream head read; tier 1's projection drops
`copy_rank`.

### The notice channel

The notice module moves whole and unchanged (`Notice`, `NoticeSink`, `render_notice_stderr`,
`record_notice`, `column_absent_notice`, `BundleTableSites`, the notice code and the
result-phrasing constants) to a mode-neutral module at the package's top level. Every
importer follows it; nothing re-exports it from the old path. The module is
`fabulexa_forge/notices.py`; its tests move from `tests/exporters/test_notices.py` to
`tests/test_notices.py`. No repository outside forge
imports it (checked: loom, workshop, complex_queries, teach, tales). `fabulexa_forge.playback`
re-exports `Notice` and `NoticeSink`, so a library caller can type its sink from the one
import surface.

## Validation Rules

### Parse-Time

None: the seam has no config models. The selection dataclasses are plain frozen,
keyword-only dataclasses.

### Business Rules (at `open_playback`, sidecar-only, each a `PlaybackError` unless marked)

| Rule | Checks | Message |
|---|---|---|
| `SelectionNonEmpty` | at least one record or membership selection | `"playback selection is empty"` |
| `AtomsUnique` | one record selection per kind, one membership selection per pair | `"duplicate selection for {atom!r}"` |
| `RecordKindResolvable` | `records__<kind>` in the sidecar | `"unknown kind {kind!r}"` |
| `MembershipResolvable` | `Sidecar.membership_table(owner, property)` resolves | `"no membership table for {owner!r}.{property!r}"` |
| `InstanceSetNonEmpty` | `record_ids` / `owner_record_ids` is None or non-empty | `"empty {field} — pass None for no restriction"` |
| `PropertiesResolvable` | each named property is a `prop__` column. **Marked bundle:** an absent name becomes a notice (§ The marked-bundle rule) | `"kind {kind!r} has no property {name!r}"` |
| `PropertiesNotSliceOnly` | no named property is `slice_only` (marked or not) | `"property {name!r} on kind {kind!r} is slice_only — its value at T is unknowable"` |
| `PropertiesUnique` / `FieldsUnique` | no name repeats | `"duplicate property {name!r}"` / `"duplicate field {name!r}"` |
| `MembershipFieldsResolvable` | each named field is an `elem__` column or a `member__<f>__kind` / `__id` pair. **Marked bundle:** an absent name becomes a notice | `"membership {owner!r}.{property!r} has no field {name!r}"` |
| `IdentityShape` | `identity` non-empty and duplicate-free | `"record atom {kind!r}: identity must be non-empty and duplicate-free"` |
| `IdentityDomain` | each surface in `record_id`, `presentation_id`, `record_index`, `origin`, `origin_number` | `"record atom {kind!r}: {surface!r} is not a tier-1 identity surface"` |
| `IdentitySpine` | `record_id` is a member | `"record atom {kind!r}: identity must contain record_id — it is the event key"` |
| `IdentityAvailable` | each named surface is available: `presentation_id` only on a minting kind; `record_index` / `origin` / `origin_number` only where `records__<kind>` declares them (every format-15 table does; a hand-edited bundle may not). `identity=None` publishes the available ones | `"record atom {kind!r}: the kind mints no presentation_id"`; otherwise `"record atom {kind!r}: records__{kind} declares no {surface!r}"` |
| `PropertiesDisjointFromIdentity` | a named property equal to an identity surface name (`record_id`, `presentation_id`, `record_index`, `origin`, `origin_number`) is refused **only when the kind has no `prop__<name>` column**; where it has one, the entry selects that property. **Marked bundle:** the absent `prop__<name>` gives the notice instead (decision 22) | `"record atom {kind!r}: {prop!r} is an identity surface — declare it in identity, not properties"` |
| `column-absent-from-corrupted-bundle` (notice, marked bundle only) | replaces `PropertiesResolvable` / `MembershipFieldsResolvable` / `PropertiesDisjointFromIdentity` for absent names (a reference field with either column missing is absent) | `table '{table}': column '{name}' is named by {site} but is absent from this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it); omitted from the output` |

`PropertiesDisjointFromIdentity` covers the widened domain without making any property
unaddressable. The author name grammar allows a property named `origin`, and tier 1's maps
key on column names, so `prop__origin` and the identity column `origin` never collide. An
entry `"origin"` therefore selects `prop__origin` when the kind declares it. On a kind with
no such property, the rule refuses with its remedy instead of the plainer "has no
property". Identity is never property-selected, and no property is shadowed by an identity
name. Streaming differs here (it reserves three surface names) because its after-image
renames columns into one namespace; tier 1 does not.

Ask-time rules (unchanged): `AskBoundsValid` (negative bound, `start > end`, negative
`at_sim_time`), and the snapshot accessors' "not in the head's selection".

## Decisions

1. **Tier 1 reads each atom with its bounds, instance axis and order in SQL, in batches,
   and counts `seq`'s offset in SQL.**
   - Options considered:
     - Stream every atom from the tape start and discard rows before `start` in Python.
       This is the stream head's way. It lost: a mid-tape `seek` would pull the whole
       prefix through Python only to number it (372k events at security-logs' midpoint),
       and its time grows with the position.
     - Keep materializing and only cap memory. It lost: memory stays O(tape).
   - The count adds one aggregate fold evaluation per atom when `start` is given. DuckDB
     runs it within its limit.
   - What would change the call: a real-emit check showing the count costs more than the
     Python replay it replaces.
2. **Tier 1 keeps its own lazy merge over `Emit.query_batches`; it does not reuse the
   stream engine's.**
   - Options considered:
     - Call the stream engine's merge. It lost: tier 1 may not import mode code.
     - Lift a generic batched k-way merge into the reader. It lost: two callers with
       different keys and row shapes would share a dozen lines through a key-callback
       API.
   - The shared primitive is `Emit.query_batches`. Its cursor, zone and release contract
     is what both rely on.
   - What would change the call: a third batched-merge consumer.
3. **A record's copies order by their after-image as `VARCHAR`, `NULLS FIRST`: the stream
   head's repeat tail, in events and in `record_state`.**
   - Options considered: the fold's row ordinal (`with_row_ordinal`). It orders copies by
     their whole records-row content, typed, in sidecar column order. It would agree with
     source's event log and cost one integer key with no first-pull check. It lost on
     what a student can explain:
     - it sorts by columns tier 1 does not show (a tracked column's records cell, a
       `slice_only` or provenance column), so two copies whose events are identical can
       still be "ordered" by a difference the student cannot see, and a numeric constant
       sorts by number where the event shows text;
     - the after-image tail sorts by exactly the values the default projection shows, and
       `record_state` sorts by the same rule over what it publishes, so events and snapshot
       tell one story: "copies come sorted by their values".
   - Review round 1 corrected two statements made for this decision. Both orders keep a
     copy's place at every instant (§ Why a copy keeps its place), so stability does not
     separate them. Tier 1 and the stream head agree only when the stream projects the
     full property set, because tier 1's order must not depend on `properties` and the
     stream head's does; neither option makes them agree in general.
   - The tail is computed only where a `record_id` repeats, so conformant emits are
     unchanged.
   - The probe pass kept the order and changed how it is computed (decision 24): one
     `copy_rank` per records row instead of the after-image columns in the `ORDER BY`.
     That gives the chosen order the row ordinal's one-integer cost too, so cost no longer
     separates the options and the teaching argument decides alone.
   - What would change the call: playback gaining a change payload (a before-image). It
     would then pair events by `(record_id, row_ordinal)`, as source's log does, and the
     row ordinal would become the order too.
4. **Shaped `state(T)` over a source shape is the source mode's horizon compile at T, with
   the log kept from instant 0.**
   - It fixes the memory failure (the log under the materialized wrap) and the missing
     elected-key check (Problem 6) with one change.
   - It makes `state` and `window` one compile, so they cannot drift.
   - Options considered:
     - Pass `materialized` to the seam's own rewrite only. It lost: it fixes memory but
       keeps a second source compile path without the elected-key check.
     - Compile the log against the physical tape bounded at T, the triage's suggestion.
       It lost: the log is already correct over the truncated tape, and the cost was the
       unmaterialized wrap, not truncation.
     - Redesign the truncated tape. It lost: it was not needed (measured: 2.03 and
       1.10 GiB), so no split.
   - The windowed source compile becomes a caller of the same entry point, with its write
     modes. Its output is unchanged.
   - What would change the call: a source shape whose `state(T)` log still exceeds 4 GiB
     at real scale.
5. **The event after-image carries `ref_kind__<p>` beside a selected any-kind
   `prop__<p>`, as `record_state` does.**
   - It teaches that an any-kind reference is a pair.
   - An event that names `o03` without saying "order" cannot be joined. Streaming
     publishes the pair as `<p>` / `<p>_kind`, and source and base as `prop__<p>` /
     `ref_kind__<p>`.
   - Options considered: the id only, with the kind read from the snapshot. It lost: an
     event stream must stand alone.
   - This is tier 1's own projection. The fold already emits the column.
6. **The default property set keeps engine-written properties.**
   - In format 15 a record's lifecycle state lives only in `state__<L>` / `run__<L>`, and
     a bed's occupancy only in `capacity__*`.
   - A default of author properties only would hide the one thing a board about patients
     and beds is about. It would also invent a split the seam's "None = the full
     selectable set" convention does not make.
   - Streaming made the same call (engine-written columns are payload).
   - What would change the call: a consumer that needs author-only state, which
     `properties=(...)` already gives.
7. **The tier-1 identity domain widens to `record_index`, `origin` and `origin_number`,
   all published by default, through a `record_identity` keyword on the two record
   folds.**
   - `record_index` gives the creation order an opaque `record_id` cannot.
   - `origin` / `origin_number` give the record's cause, the central idea of declared
     types (a patient who arrived on the referrals stream, a parcel made by an order's
     pack step).
   - Base and source exports carry them. Loom lands them as columns.
   - Options considered:
     - Snapshot only. It lost: the `after` map and `record_state` would no longer publish
       the same identity, the coherence rule the identity projection exists for.
     - Opt-in, default off. It lost: it breaks the seam's absence convention and hides the
       cause from the students it would teach.
     - Streaming's rule ("provenance selects a feed; it does not ride every event"). It
       does not transfer: its reason is an addressing clash in `properties`, and tier-1
       identity has its own axis keyed by column name.
   - The fold keyword is required, so every caller states it. Streaming, source and base
     pass `()`.
   - What would change the call: event width becoming a measured memory or bandwidth cost
     for a consumer. A caller can already narrow `identity`.
8. **`join_index` rides every membership answer, as a typed field and in the payload, and
   is the last component of the membership order.**
   - It is the membership row's key with `record_id`. Without it a `leave` cannot be
     paired with its `join` when an owner holds equal members twice, and ⊕ is ambiguous.
   - It is never projected away.
   - Options considered:
     - Order membership events by `join_index` before the field tail (the engine's join
       order). It lost: whether a feed carries the engine's join order is the queue-state
       export's question, for streaming and source together. That forward constraint
       stays with stage 5. Here `join_index` only breaks ties that were byte-identical
       before.
     - Payload only, no typed field. It lost: the typed field is the pairing key, as
       `record_id` is for record events.
   - The membership-events fold takes `with_join_index`, off for streaming.
     Membership-state-at always carries it (playback is its only consumer), last in its
     order too (decision 20).
   - What would change the call: the stage-5 design choosing join order for feeds.
     Playback would then follow it.
9. **Collections are named as the engine names them; the seam aliases nothing.**
   - `capacity__holders`, `waiters` and `roles__bound` are what the bundle's `base.json`
     and atlas document, so a student who reads the sidecar finds the same name.
   - A domain alias ("a bed's patients") is a shape's or a board's job, above the seam,
     where the author names things.
   - Options considered: a seam-side alias table. It lost: it would be forge inventing
     names (principle 7).
10. **The marked-bundle rule applies at `properties` and `fields`; identity, kinds and
    tables stay strict; notices are delivered at open.**
    - This follows the owner ruling, and the streaming eager pass's site and strictness
      split ("an identity surface name is strict").
    - No operation drops an identity column or removes a table.
    - An unmarked bundle raises as today.
    - The rest of the absence vocabulary (predicate, change scope, map entry) has no
      tier-1 site.
11. **`open_playback` takes a required `NoticeSink`, and the notice channel moves to a
    mode-neutral module.**
    - The sink matches the shaped and stream heads. Loom passes the sink it already
      holds.
    - The channel imports no mode code and already calls itself mode-neutral. Tier 1 may
      import no mode code.
    - Options considered: let tier 1 import `exporters.notices` as an exception to its
      layer rule. It lost: an exception erodes the rule for a module that is misplaced,
      not special.
    - Cost: a mechanical import move across 41 files (21 under `src/`, every mode among
      them, and 20 under `tests/`, `tests/_support/notices.py` among them). It touches every mode, so the phase that lands it gates on the full
      check, as a shared-surface change; so does the phase that adds the fold keywords.
    - Loom duck-types notices, so the move cannot break it, and no repository outside
      forge imports the module.
    - What would change the call: nothing short of the layer rule being dropped.
12. **`snapshot` applies `record_ids` / `owner_record_ids` as SQL row selection.**
    - It closes the gap between `seek`'s two halves and fixes a silent loom bug.
13. **The selection dataclasses are keyword-only, with no new defaults.**
    - Forward constraint 3 asked for the tests to build selections by field name.
    - Keyword-only makes that the only form, so a future field cannot silently shift
      positional calls.
    - The required fields stay required: `properties=None` is the caller's statement,
      not a forge default (principle 7).
    - What would change the call: nothing in loom, whose one positional call is in a
      test that format 15 rewrites anyway.
14. **The sprint cut: three sprints, tier 1's bounded read first.**
    1. **Tier 1 at scale and in order.** It opens with the mechanical port: the 41
       ledgered tests renamed and rewritten by keyword, and the golden scenario's two
       collections recast onto types whose holders read naturally, every time and edge
       kept. It then lands the identical-output goldens and the ratio test, then the
       bounded read and the copy order.
    2. **The selection surface over format 15.** Identity, the any-kind pair,
       `join_index`, the marked-bundle rule and the sink, the instance axis, the locator,
       keyword-only selections and the notice-channel move.
    3. **Tier 2 at scale, the conformant fixtures, and the loom migration note.** It runs
       the real-emit kit's synthetic self-test.
    - This reverses the triage's order of sprints 1 and 2. The brief asks for `events`
      and `seek` bounded "with output identical to today's", and for the identical-output
      test to land before the first sprint that changes them. That is exact only if the
      read path changes before the output does.
    - Doing it this way, the presentation changes land on the bounded per-atom query
      instead of code about to be replaced.
    - The triage's reason for its order ("fix what loom reads before performance work
      moves the code") is met another way: the goldens pin today's output across the
      move.
    - One doc and three sprints stand (control's ruling 1).
    - What would change the call: control preferring the triage's order. Sprint 2's
      golden would then be captured from sprint 1's output.
15. **Every playback test emit is conformant; creation seeds are written as scenario
    data.**
    - This covers playback's own fixtures, which pass seeds through to the shared
      streaming adapter, and the four reconstruction test files of the seedless-emits
      constraint (`tests/derivations/test_state_at.py`, `test_state_at_end.py`,
      `test_truncated_records.py`, `tests/exporters/dimensional/test_windowing.py`).
    - Sprint 3 writes the capacity block's seeds (the adapter's declaration fixes their
      creation values) in playback's data builder, and an author property's seed in each
      test. A sweep over every emit the fixture builder writes during a playback test
      holds the rule; an emit whose defect is the test's subject carries a marker naming
      exactly the checks it breaks.
    - The shared adapter stays seedless, as its goldens are Doc 5's evidence.
    - This ends that constraint's Doc 7 part.
    - Options considered: the adapter writes seeds. It lost: it would move the stream
      goldens for a playback concern.
    - What would change the call: a stream-test change that needs conformant emits for
      its own reasons.
16. **The real-emit bounds are per call: peak under 4 GiB, plus a time bound** (§
    Real-emit bounds). Memory is the rule. Time is bounded where loom calls
    interactively, and against regression for the bounded rewrite.
    - Review round 1: loom's spec runs every ask on its tick with no budget, and a horizon
      compile costs seconds at real scale. Forge cannot close that gap from the seam, so
      it is loom's design, and the migration note gives loom the figures. A time breach is
      reported, not a fold blocker (principle 3); a peak breach is a defect.
    - What would change the call: loom specifying a latency budget.
17. **Forward constraints and where each settles.**
    - Settled here, playback.md's seven:
      - the marked bundle (decision 10);
      - copy order (decision 3);
      - positional selections (decision 13);
      - the any-kind pair from both folds, both halves (decisions 5 and 4);
      - `snapshot`'s instance axis (decision 12);
      - the composed membership name (decision 9 and § Collections);
      - seedless emits (decision 15).
    - Settled here, from other docs:
      - `structural-breaks-downstream` decision 13 (playback's own selections) is
        decision 10;
      - `fold-bed-world-recipes` decision 3 (playback inherits the tie) is decision 3.
        No pairing is added, so `with_row_ordinal` stays source's.
      - corrupters.md § Forward constraints names the same two (playback's own selections
        over a marked bundle; the order among a duplicated record's copies): decisions 10
        and 3.
    - Superseded here: Doc 5's statement that playback's events and snapshot pass
      `ordered=True` and change in nothing else. Tier 1 now builds every fold unordered and
      states its order at its own outermost `SELECT`, as the stream engine does (§ Functions,
      after the fold signatures).
    - Carried: streaming's "a membership feed orders same-instant events by field values,
      not by the engine's join order" stays with the stage-5 queue-state design
      (decisions 8 and 20). This doc neither retires it nor contradicts it.
    - No new forward constraint.

Decisions 18–23 were taken in review round 1.

18. **A record atom's `seq` count reads the fold with no after-image.**
    - The fold's event set depends on its change scope only (derivations.md), so the count
      over `properties=∅`, `change_scope` = the full set, no identity equals the count over
      the full fold row. It skips the as-of carry, the fold's one window over `history`.
    - Options considered: count over the fold as the answer builds it. It lost: a mid-tape
      `seek` would then evaluate the full as-of carry twice, once to count and once to
      read, for a number the carry cannot change.
    - What would change the call: a fold whose event set depends on its projection, which
      the two-scope contract forbids.
19. **`record_state`'s copy tail is over the columns the table publishes, not the full
    relation.**
    - The snapshot has no `seq`, so its order need not be projection-independent. Sorting
      by what it shows makes two tied rows identical in every published column, so the tie
      cannot show, and it avoids building a full-width state relation for a narrow
      selection.
    - Options considered: build state-at over the full property set and every identity
      surface, sort, then project, as the events do. It lost: it reads columns the caller
      did not ask for into a table that is materialized whole, to fix an order nobody can
      observe beyond the projection.
    - What would change the call: a snapshot `seq` or row number, which would need the
      events' projection-independent order.
20. **`membership_state` orders `(joined_sim_time, record_id, <field tail>, join_index)`.
    DISAGREEMENT** with the design's `(joined_sim_time, record_id, join_index, <field
    tail>)`.
    - With `join_index` before the tail, `join_index` decides the order of an owner's rows
      joined at one instant, which today's field tail decides. That changes the row order
      of a conformant emit's snapshot, puts the engine's join order into one half of
      `seek` and field order into the other, and contradicts decision 8's own reason:
      `join_index` should break only ties that were byte-identical before.
    - With `join_index` last, both halves follow one rule, today's snapshot order is kept,
      and the stage-5 queue-state design moves both together when it rules on join order.
    - What would change the call: the stage-5 design choosing join order for feeds. Both
      halves then move `join_index` ahead of the tail together.
21. **`ref_index__<p>` rides no tier-1 answer.**
    - Its records cell is the referent's index at the slice. For a tracked reference the
      referent at T can differ, so carrying the cell would publish a slice value as an
      as-of value. Deriving the as-of index is a join to the target's records, which no
      fold does, and its result is the referent's `record_index`, which the referent's
      own atom already shows.
    - Options considered: carry the cell for constant references only. It lost: a column
      present on some references and not others teaches an exception, not the format.
    - What would change the call: a consumer that needs the index join done for it; that
      is a shape's job (base and source carry it), above the seam.
22. **On a marked bundle, a property name that is also an identity surface name and has no
    `prop__<name>` column gives the absent-column notice, not `PropertiesDisjointFromIdentity`.**
    - The owner's ruling covers any column a selection names that the bundle lacks, and a
      `schema_drift` can drop an author property named `origin`. The bundle cannot tell a
      dropped property from a misplaced identity name, and the notice names the column, so
      the mistake stays visible.
    - On an unmarked bundle the refusal and its remedy stand.
    - What would change the call: the author name grammar reserving the identity names.
23. **A reference field with only one of its two columns is absent, in the named fields
    and in the full field set alike.**
    - A reference is never half-present (C7), so publishing the surviving half would
      present a value the contract says cannot exist. Absent, it takes the rule's notice
      when named and leaves the `None` set.
    - Probe pass, DISAGREEMENT with the round-1 reasoning (not the outcome). Its "what
      would change the call" already holds: `schema_drift` refuses every reference column,
      so `corrupt` cannot make the case. The decision stands on a different reason. One
      predicate, `field_resolves` (both columns), decides presence for the named fields,
      for `fields=None` and for the full set the fold is invoked over. Today the full set
      keys off `member__<f>__kind` alone, so a hand-edited bundle missing
      `member__<f>__id` opens and then fails at the first pull with an `ExportError` from
      the fold. One predicate removes that failure and costs nothing.
    - Options considered: drop the rule as unreachable. It lost: a hand-edited bundle is
      still input, and the alternative is a fold error at pull time instead of a notice at
      open.
    - What would change the call: the reader refusing a half-present reference pair at
      open (a C7 gate), which would make the case unreachable on every bundle.

Decisions 24–26 were taken in the probe pass.

24. **Copies are ordered by a `copy_rank` computed once per records row, not by the
    after-image columns in the event query's `ORDER BY`.** The order is decision 3's; this
    decides how it is computed.
    - Measured on a security-logs bundle with 19 duplicated hosts (`corrupt`: Doc 6's
      duplicates-only config, a conflicting duplicate on `name`, a `mutate_cells` on the
      tracked `breadth`): `events(host)` with the full after-image tail in the `ORDER BY`
      peaks at 4.47 GiB, DuckDB at 2.95 GiB of its 3 GiB limit. Once one `record_id`
      repeats, every one of the kind's 866,806 rows sorts on about 45 extra `VARCHAR` keys.
      That breaches the 4 GiB rule on the real-emit check's own item 6.
    - With `copy_rank` (a `dense_rank()` over the copies' row-read columns, § Canonical
      order and copies) the same call peaks at 2.94 GiB, 21.4 s, and its events hash equals
      the full tail's (`7f86b66b38dbb5fb`, over all 866,806 events, twice). It also gives
      events equal to the full tail's on six synthetic copy fixtures, under `properties=None`
      and `()`.
    - Options considered:
      - The full tail, as designed. It lost: it breaches the peak bound, and a peak breach
        is a defect.
      - The tail only on the repeated `record_id`s (a `CASE` that is `NULL` elsewhere). It
        lost: every row still carries the extra sort-key columns, so it cuts the payload but
        not the key width. It was not measured, because `copy_rank` is exact and cheaper.
      - The fold's `row_ordinal`. It lost on decision 3's teaching grounds, which still
        decide alone now that the costs are equal.
    - The stream head's repeat tail has the same shape over its projected after-image.
      Sprint 1 measured it at full projection on the duplicated security-logs bundle
      (4.30 GiB live, 4.64 GiB seek) and moved the live query onto `copy_rank` (2.92 /
      2.98 GiB, output byte-identical). Its seek snapshot keeps the after-image tail:
      state-at has no row ordinal to join the rank on, and the snapshot sorts one row per
      live record (121 `host` rows at `slice_at/2`), not per event (sprint 2's decision
      4).
    - What would change the call: a fold whose copies can differ in a tracked column at
      one instant, which the shared-`history` rule forbids.
25. **`record_state` publishes identity in contract column order, so `presentation_id`
    moves from after `deactivated_at` to second.**
    - The `after` map and `record_state` then list the same identity block in the same
      order, and it is `base.json`'s order. With three new identity surfaces, one rule
      for both halves reads better than the fold's historical position.
    - Options considered: keep `presentation_id` where the fold puts it and add the new
      surfaces after it. It lost: the two halves would order identity differently.
    - Cost: a column-position change loom sees on a minting kind (nhs `patient`). Loom
      lands columns by name; a target provisioned under the old pin is provisioned afresh
      anyway (§ What a student sees in loom).
    - What would change the call: a consumer that reads `record_state` positionally.
26. **The real-emit check asks shaped `state` at `slice_at` as well as ¼, ½ and ¾.**
    - The source horizon compile's peak grows with T: 1.21, 2.03, 2.75 and 3.36 GiB on
      security-logs at ¼, ½, ¾ and `slice_at`. The largest peak is at the end of the
      tape, where a board played to its end asks, and the doc's horizons stopped at ¾.
    - What would change the call: a shape whose peak is not monotone in T, which would
      need a scan of horizons rather than the end point.

## Claims

Each claim maps to a test (synthetic) or to the real-emit check (named).

1. `events(None, None)` and `events(S, E)` at several S and E give output identical to the
   pre-change code on every synthetic tier-1 fixture with no repeated `record_id`. The
   golden is captured before the change and holds through the bounded read. The
   selection-surface change then re-captures it, and the diff is exactly the named
   additions: the identity surfaces, `ref_kind__<p>` and `join_index`.
2. `seek(T)` then iterate equals a full play from `T + 1`, `seq` included, at every T of
   the golden scenario.
3. The Python-side peak (tracemalloc) of consuming `events(None, None)` on a synthetic
   kind at 4× the tape is at most 1.5× the peak at 1×. Before the change the ratio is
   about 4. The probe's kind (120 records, 20 tracked properties, 30,120 and 120,120
   events) gave 4.03 before and 1.00 with the bounded read prototyped; the tape must
   exceed a few batches (8,192 rows) at 1× for the ratio to separate.
4. A bounded `events(S, E)` reads no fold row outside `[S, E)` into Python. A spy on
   `Emit.query_batches` sees only in-range rows, and `Emit.query` runs only the `seq`
   counts and the one-row repeat check.
5. `seq` of the first event of `events(S, None)` is `1 +` the number of in-scope events
   before S, for S before, inside and after the tape, and under an instance restriction.
6. On spanning variants whose k01 copies differ in a row-read column, the copies' events
   at every `(event_sim_time, event_class)` come in ascending after-image order
   (`VARCHAR`, `NULLS FIRST`) with consecutive `seq`, in each of 30 runs. The variants:
   - a copy whose `segment` sorts before the original's, inserted after it, so physical
     order and the stated order disagree;
   - three copies, two of them identical;
   - `CONFLICTING_K01_ROW` (the copies differ in `record_index` only).
   A copy that leads at one instant leads at every instant both copies share.
   `properties=()` and `identity=("record_id",)` keep every event's `op`, `record_id`,
   `event_sim_time` and `seq`. A copy that differs only in a tracked column's records cell
   gives byte-identical events. Run counts alone do not decide this claim: today's code
   also gave one order in 30 runs on the two-copy variants (two orders on the three-copy
   one, three on the bed world's), so the deciding assertion is the stated order.
7. `record_state` over a duplicated kind is sorted by its published columns after
   `(created_sim_time, record_id)` (asserted on the same variants, not only by repetition),
   with the same row order across 30 runs.
8. A selected any-kind property carries `ref_kind__<p>` in the event after-image, equal
   to `record_state`'s at the same instant (`engine__queue.head` on the spanning fixture).
9. On the spanning fixture, `properties=None` includes `state__<L>`, `run__<L>`,
   `capacity__units` / `allocated` / `queue` and excludes `entered__<L>` and
   `capacity__retiring`. On the bed world, where `capacity__allocated` is `slice_only`, it
   excludes `capacity__allocated`.
10. `identity=None` publishes `record_id`, `presentation_id` (when minted), `record_index`,
    `origin` and `origin_number` in contract order in both the after map and
    `record_state`; on a minting kind `record_state`'s second column is
    `presentation_id`. A narrower `identity` narrows both and changes no event, order or
    `seq`.
11. Membership events and `membership_state` carry `join_index`.
    - On a fixture where one owner holds two equal rows at once and one of them leaves,
      ⊕ keyed on `(record_id, payload)` cannot choose the row, and ⊕ keyed on
      `(record_id, join_index)` reproduces the later snapshot.
    - On the bed world (t002 holds s001 twice in sequence) each `leave` carries the
      `join_index` of its `join`.
    - On the spanning fixture at T = 30, `membership_state(courier, capacity__holders)`
      lists o01 (`join_index` 1) before o02 (`join_index` 0), today's row order, and the
      two `join` events come in the same order.
12. The consistency algebra holds on the golden scenario and on the spanning fixture for
    every `(T1, T2)` drawn from their event instants, records and memberships, with and
    without an instance restriction.
13. `snapshot` applies `record_ids` and `owner_record_ids`, so `seek(T)`'s halves select
    the same instances.
14. A membership atom names `capacity__holders` / `waiters` / `roles__bound` /
    `booking__free_list` / `pairs`, and engine kinds are record atoms. A pair with no
    table raises `PlaybackError` naming it.
15. On a marked bundle (`corrupt` with a `schema_drift` drop of a property and of an
    element field), `open_playback` opens. It delivers one
    `column-absent-from-corrupted-bundle` notice per absent name, with the stated site
    labels, and the answers omit the columns. On the same bundle unmarked, it raises
    today's `PlaybackError`. A marked bundle that dropped an author property named like an
    identity surface gives the notice for it (decision 22). A reference field with one
    column missing is absent whole (decision 23). `corrupt` cannot drop a reference
    column, so that bundle is hand-made through the builder's `Defect` hook. On it the
    named field gives the notice, `fields=None` omits the field, and `events(None, None)`
    plays without error.
16. An identity name, a kind or a membership pair absent on a marked bundle still raises.
17. `open_playback` without a sink is a type error. Tier-1 asks deliver no notice.
18. Shaped `state(T)` over a source shape equals the previous `state(T)` value, table by
    table, on every tier-2 fixture and on the spanning fixture at several T. Its log is the
    full export's leading prefix, `id` included.
19. Shaped `state(T)` over a source shape gives `elected-key-duplicate` exactly where
    `window()` ending at `T + 1` does (the spanning conflicting copy with
    `keys: {customer: record_index}`).
20. The windowed source export and the incremental driver's source drips are
    byte-identical before and after the horizon-compile entry point.
21. The stream head, its seek and `fabulexa-forge stream` are byte-identical before and
    after the fold keywords and the notice move. Streaming's, source's and base's fold
    calls pass the off values.
22. Every playback test emit passes conformance C1–C20, or, when its defect is the test's
    subject (a repeated `record_id`, the truncated-tape oracle, an unmarked corrupted
    copy), fails exactly the checks its test names; this includes the four reconstruction
    files'. The `playback` ledger area is empty from the end of the first sprint on (its
    phase 3 ledgers the ratio and read-spy tests as failing until the bounded read lands).
23. **Real-emit check** (one run per item, before the fold; § The real-emit check):
    - every listed call is under its peak bound, and under its time bound or reported to
      control with its figure (§ Real-emit bounds);
    - a repeat run is identical;
    - the consistency algebra holds on real data;
    - a marked bundle plays with notices;
    - a duplicated record with a conflicting copy replays in one order.

Where each claim lands (decision 14's three sprints) and the real-emit item that carries it
at scale:

| Claim | Sprint | Real-emit item |
|---|---|---|
| 1 | 1 (golden through the bounded read); 2 (re-captured with the named additions) | 1, 7 |
| 2, 5 | 1 | 2 |
| 3 | 1 | 1 (peak) |
| 4 | 1 | — |
| 6, 7 | 1 | 6 |
| 9 | 1 (cause 2's expectation) | — |
| 8, 10, 11, 16, 17 | 2 | — |
| 12 | 1 (records and memberships, golden scenario: the ledgered consistency tests); 2 (`join_index`, the spanning fixture, instance restriction) | 3 |
| 13 | 2 | 3 |
| 14 | 1 (the rename); 2 (the locator) | — |
| 15 | 2 | 5 |
| 21 | 2 (the fold keywords and the notice move) | — |
| 18 | 3 | 4 |
| 19, 20 | 3 | — |
| 22 | 1 (ledger empty); 3 (conformant fixtures) | — |
| 23 | 3 | 1–7 |

## The real-emit check

The check runs once, before the fold, on composite `5f64ab82`'s emits
(`~/.cache/forge-control/emits/5f64ab82/{security-logs,nhs}/bundle`). Each run goes through
`gate --exclusive` at the default four threads and the 3 GiB DuckDB limit, with THP
recorded beside every figure. Every script first passes a fast test against a small
synthetic emit of the same shape, with a mutant killed by an assertion. Horizons are
T ∈ {slice_at/4, slice_at/2, 3·slice_at/4}, and shaped `state` also at `slice_at`
(decision 26). A `seq`-offset check needs a horizon whose T + 1 is an event instant to
kill a `<` / `≤` mutant; the probe's first choice of T missed it.

| # | Calls | Must show |
|---|---|---|
| 1 | tier-1 `events(None, None)` over security-logs `host` (756,968 events today), `engine__decision` (438,499 records), the collection `host.roles__bound` (325,792 rows), and one selection of `host` + `host.roles__bound`; nhs `patient`, `engine__decision`, `patient.roles__bound` | Each under 4 GiB and 30 s; the event count equals the fold's row count; `seq` runs 1..n with no gap |
| 2 | tier-1 `seek(T)` (snapshot, then the whole tail) and `snapshot(T)` at the three horizons, same selections | Each under 4 GiB; seek ≤ 30 s, snapshot ≤ 5 s; the tail's first `seq` = 1 + the count of events ≤ T |
| 3 | The consistency algebra on real data: for each selection in 2, `snapshot(T2)` = `snapshot(T1)` ⊕ `events(T1 + 1, T2 + 1)`, for (¼, ½) and (½, ¾) | Exact equality (both emits are clean) |
| 4 | Shaped `window(T − slice_at/10, T)` and `state(T)` at the three horizons (and `state(slice_at)`), over a source shape (security-logs `docs/examples/security-logs/source.yaml`; nhs Doc 5's `init --mode source` proposal, `~/.claude/handoffs/streaming-mixer-and-stream-playback/real-emit-runs/configs/nhs/source-init.yaml`, because the nhs example `source.yaml` does not load, a section-5 item) and a dimensional shape (security-logs `docs/examples/security-logs/dimensional.yaml`; nhs Doc 5's `init` proposal, `dimensional-init.yaml` beside it) | Each under 4 GiB and 60 s; `state`'s log has the expected row count and is the leading prefix of the one-shot export's log |
| 5 | A marked bundle: a fresh `corrupt` of security-logs with a `schema_drift` that drops one non-reference author property of `host` (e.g. `prop__zone`) and one element field of `host.roles__bound` (e.g. `elem__run`; `schema_drift` admits an engine-written table's `elem__` columns, never a `member__` column), then `open_playback` naming both | Opens; one notice per absent name with the stated site; the answers omit the columns; the same selection on the clean emit raises nothing; on the corrupted bundle with its marker removed it raises `PlaybackError` |
| 6 | A duplicated record: a fresh `corrupt` with Doc 6's duplicates-only host config, plus a `duplicate_rows` in `mutation` mode on a constant property (`prop__name`, `typo`), so copies conflict, plus a `mutate_cells` on a tracked property's records cell (`prop__breadth`), whose copies stay byte-identical in every tier-1 answer. A tracked-cell mutation alone makes no copy conflict, because the fold reads tracked values from `history`. `events` over `host`, twice, and `snapshot(T)` twice | Each under 4 GiB and 30 s; two runs byte-identical; each duplicated host yields n·(1 + U + D) events, n times its event count on the clean emit; copies at one instant come in after-image order with consecutive `seq`; the hosts whose copies differ only in the tracked cell give identical events. Probe pass, with decision 24's copy key: 2.94 GiB, 21.4 s, 19 duplicated hosts, 6 conflicting |
| 7 | Determinism: item 1's `host` events, item 2's `seek(slice_at/2)` and item 4's `state(slice_at/2)` on both shapes, repeated | A hash of every event (all fields) and of every table equal across runs |

The check is evidence for claims 1–23 at scale. A breach of a peak bound is a defect,
fixed before the fold.

## The probe pass

Run after review round 1 (session f-d7p). Everything ran in scratch: tier 1 was
prototyped beside today's code, nothing in `src/` or `tests/` changed. Each real-emit run
went once through `gate --exclusive` at four threads and the 3 GiB limit, THP `madvise`,
after the same script passed on a synthetic emit and killed a mutant. Logs and scripts:
`~/.cache/forge-control/doc7-probe/`.

- **The bounded read equals today's output.** The prototype (per-atom SQL bounds,
  instance axis and order, batches of 8,192, a lazy `heapq.merge`, the `seq` offset from
  the no-after-image count) gave events identical to today's `events(S, E)` and
  `seek(T).events()` in 663 checks. The checks covered the golden scenario, the spanning
  fixture and the bed world, under a full, an instance-restricted and a one-kind
  selection, with every (S, E) over the event instants and every seek T. Three mutants
  (count `≤` for `<`, the count without the instance axis, `seq` off by one) were killed.
- **Peaks and times** are in § Tier-1 bounded reading and § Solution. On security-logs:
  `events(host)` 2.52 GiB / 13.7 s (today 3.75 / 14.1); `host` + `host.roles__bound`
  2.61 / 18.2 s; `seek(slice_at/2)` 1.69 / 8.5 s (today 3.71 / 13.6). The ratio test's
  Python heap: 4.03 before, 1.00 after.
- **Copy order** held on six synthetic copy fixtures, on the bed world corrupted by
  `corrupt`, and on security-logs corrupted by `corrupt` (19 duplicated hosts), twice:
  events and `record_state` byte-identical across runs, n·(1 + U + D) per host,
  consecutive `seq`, after-image order. The full after-image tail breached 4 GiB there,
  which decision 24 fixes with an equal-output key.
- **Shaped `state(T)`** matched today's at every T tried, and drew `elected-key-duplicate`
  exactly where `window()` does. Its horizons, `slice_at` included, peak at 0.86–3.36 GiB
  (§ Solution; decision 26).
- **The marked bundle** (bed world, `schema_drift` drops of `patient.status` and the
  holders' `claim`) gave the two notices at the stated sites with the columns omitted.
  With the marker removed, it raised today's `PlaybackError`. The hand-made half-present
  reference pair exposed the full-field-set gap that decision 23 now covers.
- **`membership_state` order** (decision 20): with `join_index` last, the spanning
  fixture's snapshot keeps today's order and matches the event order; with `join_index`
  before the field tail it would flip o01 and o02.

## Loom migration note (written at the fold)

Loom's re-pin is loom's own cross-repo step, sequenced after this doc's fold. It is not a
forge sprint. The fold writes one migration note for loom covering Docs 4–7. It must hold:

- **Playback surface:**
  - `sub_types` / `owner_sub_types` removed (Doc 4);
  - selections keyword-only;
  - `open_playback(…, notice_sink)`;
  - `PlaybackEvent.join_index`;
  - `Notice` / `NoticeSink` importable from `fabulexa_forge.playback`.
- **Vocabulary:**
  - kinds are declared types plus `engine__<name>`, with no `actor` and no `sub_type`
    column;
  - collections are named by the engine;
  - how to list both from `emit.sidecar` (record kinds, membership entries).
- **Columns, per answer:**
  - `record_state` and the record after-image: identity surfaces, engine-written
    properties, the any-kind pair;
  - `record_state` on a minting kind (nhs `patient`): `presentation_id` moves to the
    second column (decision 25);
  - `membership_state` and membership events: `join_index`;
  - a DuckDB or Postgres target provisioned under the old pin no longer matches, and loom's
    column-name check refuses it, so it is provisioned afresh.
- **Errors and notices:**
  - on a marked bundle, `column-absent-from-corrupted-bundle` replaces `PlaybackError`
    for absent properties and fields;
  - the new `slice-only-column-omitted` and `elected-key-duplicate` notices a source
    shape's `state()` and `window()` give. `elected-key-duplicate` comes on every ask
    that meets the conflict, at tick time, and loom prints notices only after build
    today, so it is not shown until loom decides to show tick-time notices;
  - `unknown kind` unchanged.
- **Latency at real scale**, measured on composite 5f64ab82's emits at the default four
  threads and the 3 GiB limit (the real-emit check's figures replace these at the fold):
  - shaped `state` and `window`: about 1–8 s per ask (source `state` 2.6–7.2 s on
    security-logs from slice_at/4 to slice_at and 1.3–3.2 s on nhs from ¼ to ¾;
    dimensional `state` 7.8 s and 2.7 s at ½);
  - tier-1 `snapshot`: about 0.5 s;
  - loom's spec runs each of these asks on its 50 ms tick, so each stalls the board for its
    length. Forge does not make them fit a tick; where loom runs them is loom's design.
- **Behaviour fixed:**
  - `snapshot` honours `record_ids`;
  - copies replay in a fixed order;
  - shaped `state()` over a source shape works at real scale.
- **Stream head (Doc 5):**
  - `where` keys are base column names;
  - any-kind references stream as `<p>` / `<p>_kind`;
  - engine-written columns are payload;
  - `init` proposes every records kind.
- **Packs and recordings:**
  - format-12 packs are refused, and section 5 publishes format-15 packs;
  - recordings are bound to a pack hash and do not replay over the new packs.
- **The loom files that change**, from loom's own answer:
  - its opener's selection construction;
  - the integration test's sink and positional call;
  - the `sub_type` assertion;
  - the demo board's `kind: actor`.
