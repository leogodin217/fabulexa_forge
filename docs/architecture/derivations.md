# Derivations Layer

**Status:** Implemented. Code is the contract — see
[`derivations/`](../../src/fabulexa_forge/derivations/)
(`versioned_intervals.py`, `reference_resolution.py`, `row_state_events.py`,
`membership_events.py`, `state_at.py`, `membership_state_at.py`,
`record_index.py`, `presentation_key.py`, `recorded_trail.py`, `truncated_tape.py`,
`state_selection.py`, `journey.py`,
`properties.py` — the as-of builders, `tape_end.py` — the tape's-end disagreement
relation, `translated_order.py` — the translated-site order's relations, `guard.py`),
[`tests/derivations/`](../../tests/derivations/).
Public API (`derivations/__init__.py` `__all__`): `require_single_branch`,
`VERSIONED_INTERVAL_COLUMNS`, `build_versioned_intervals_sql`,
`REFERENCE_RESOLUTION_COLUMNS`, `build_reference_path_sql`,
`build_membership_edge_sql`, `build_state_selected_at_sql`, `JOURNEY_COLUMNS`,
`build_journey_sql`, `ROW_STATE_EVENT_COLUMNS`, `EVENT_CLASS_CREATE` /
`EVENT_CLASS_UPDATE` / `EVENT_CLASS_DELETE` / `EVENT_CLASS_RECONCILE`,
`TapeEndReconciliation`, `build_row_state_events_sql`, `RECORD_IDENTITY_COLUMNS`,
`COPY_RANK_COLUMN`, `build_copy_rank_sql`, `build_copy_ranked_row_state_events_sql`,
`build_record_id_repeat_sql`, `build_records_row_ordinal_sql`,
`MEMBERSHIP_EVENT_COLUMNS`, `EVENT_CLASS_JOIN` / `EVENT_CLASS_LEAVE`,
`JOIN_INDEX_COLUMN`, `resolve_membership_columns`, `build_membership_events_sql`,
`MEMBERSHIP_STATE_AT_COLUMNS`, `build_membership_state_at_sql`,
`RECORDED_TRAIL_COLUMNS`, `build_recorded_trail_at_sql`,
`build_recorded_trail_end_sql`, `TruncatedTape`, `open_truncated_tape`,
`build_tape_end_disagreement_sql`, `least_key_relation_sql`,
`build_translation_relations`. The other residents' entry points — state-at, record-index,
presentation-key, the reference graph and path functions, and the truncated-tape
relation builders and sidecar view — are imported from their own modules.

The interpretive layer between the base reader and the exporter modes. The reader
is faithful — it makes no reshaping choices. A derivation makes the *shared*
reshaping choices that more than one mode needs (interval reconstruction,
reference resolution, point-in-time replay), so each mode composes a derivation
rather than re-deriving the answer. Every derivation is a pure SQL fold whose
output values each trace to reader-visible base values; the mode materializes the
SQL through the reader's query surfaces, wraps it in a representation step, and
dispatches to a writer. The layer holds eleven residents: `history` →
versioned-intervals, the reference-resolution pair (reference-path and
membership-edge), `history` → row-state-events (the per-record `c`/`u`/`d`
change-event stream the streaming exporter replays and the source exporter's
event log folds into audit rows), `membership__<K>__<p>` → membership-events
(the `join`/`leave` event stream the streaming exporter replays for
collection-valued properties), `history` + `records__<kind>` → state-at (the
point-in-time row reconstruction, with a horizoned and an end-of-tape entry
point), `membership__<K>__<p>` → membership-state-at (interval containment
at a horizon), `records__<kind>` → record-index (the id-space-to-index-space
join relation a mode `LEFT JOIN`s to resolve integer surrogate keys, with the same
horizoned / end-of-tape entry-point split), and `records__<kind>` →
presentation-key (record-index's exact sibling — the `record_id` →
`presentation_id` join relation the key-election surface resolves elected
identities through, same entry-point split), and `history` + `records__<kind>` →
recorded-trail (the `record_id` → last recorded content change join relation behind
source's `updated_at` and the truncated records presenter's
`last_mutation_sim_time`, same entry-point split), `history` + `records__<kind>` →
state-selection (the records a lifecycle `state` selector selects at a horizon, and the
admission test the row-state-events fold classifies its events by), and `history` →
journey (a type's (state, run) intervals over several lifecycles, composing
versioned-intervals). Alongside the folds it carries the
**truncated-tape surface** —
three relation presenters and a sidecar view that render the emit sliced at T
for a mode to compile over. The playback seam composes state-at,
membership-state-at, and the truncated-tape surface for its point-in-time and
shaped-`state` answers ([`playback.md`](playback.md)).

```
reader        — faithful, no choices
  ▼
derivations   — interpretive shared folds (this layer)
  │   residents: history → versioned-intervals  (one row per record-version)
  │              reference resolution           (reference-path · membership-edge)
  │              history → row-state-events      (one event per record state change: c/u/d)
  │              membership → membership-events  (join/leave per membership interval)
  │              history + records → state-at    (one row per record, as of a horizon or the tape's end)
  │              membership → membership-state-at (one row per interval containing a horizon)
  │              records → record-index            (record_id → record_index, for a mode to LEFT JOIN)
  │              records → presentation-key        (record_id → presentation_id, its exact sibling)
  │              history + records → recorded-trail (record_id → last recorded content change)
  │              history + records → state-selection (the record ids a lifecycle state selects)
  │              history → journey             (one row per (record, lifecycle, state, run) interval)
  │              truncated-tape presenters        (base tables rendered sliced at T, for a mode to compile over)
  │   owns:      the temporal-honesty contract and the single-branch guard
  ▼
exporters     — modes compose a derivation + a representation step + a writer
```

---

## Boundary

- **Inputs.** The reader's typed `Sidecar` plus plain parameters — `str`,
  `frozenset[str]`, ints. A derivation signature never names a mode's config-model
  type (`TableDecl`, `DimensionalConfig`, …). This is the anti-weld rule: a
  derivation usable by one mode is usable by all.
- **Output.** One complete `SELECT` string over base tables, producing a
  documented, ordered, canonical column list. The derivation performs no I/O and
  holds no connection; the calling mode materializes it through `Emit.query` /
  `Emit.query_typed`.
- **Forbidden imports.** A derivation imports only the reader,
  [`errors.py`](../../src/fabulexa_forge/errors.py), and stdlib — never
  `exporters.*` and never `config`. Importing *from* this layer is open in the
  other direction — any higher layer (a mode, or `config` for parse-time
  validation against a derivation's canonical column list) may import a
  derivation's public symbols, and no cycle results because derivations never
  import config or `exporters.*`.

## Semantics

### The layer contract

Every derivation — the resident and any future one — obeys six rules:

1. **Pure SQL fold.** A function of the sidecar plus plain parameters, returning
   one complete `SELECT` over base tables. No I/O, no connection handling.
2. **Anti-weld.** Signatures take the sidecar and plain values, never a mode's
   config-model types.
3. **Canonical raw output.** Output columns are a documented, ordered, canonical
   list; values are raw (`sim_time` as ns `BIGINT`, property values as the codec's
   `VARCHAR`). Renaming and wallclock rendering are mode-side representation.
4. **Traceability.** Every output value is a base value, a deterministic recoding
   of base values (a cast, a `LEAD`/`LAG`, a row number over a defined total
   order), or a `NULL` with exactly one declared meaning. Nothing is invented.
5. **Determinism.** Same emit + same parameters + same code version → an identical
   relation. A fold — a relation read in its own right — declares its own `ORDER BY`
   and is identical under it. The row-state-events, membership-events, state-at and
   membership-state-at builders take a required keyword `ordered`: `True` returns the
   statement with its declared `ORDER BY`; `False` returns the same statement without
   its trailing `ORDER BY`, for a caller that filters and orders at its own outermost
   `SELECT` — the streaming engine's per-stream query and seek snapshot, so a stream
   is sorted once ([`streaming.md`](streaming.md) § Bounded reading), and the playback
   seam's tier-1 event queries and snapshot tables, which apply the instance axis,
   the bounds and the copy order there ([`playback.md`](playback.md) § Bounded
   reading). Every other caller passes `True`. The columns, rows and cardinality are the same either way. A **join relation** — reference-resolution,
   record-index — is deterministic as a set and declares no `ORDER BY`: a consumer
   `LEFT JOIN`s it rather than reading it ordered, and the reading mode's own order
   governs the result.
6. **Temporal honesty.** Every output row carries a derivation-defined **event-time
   key** (raw ns). No value on the row derives from base state later than that key,
   except sources the derivation declares temporally constant. This is the one
   shared contract that makes any derivation safe to window under a cadence driver
   without per-mode re-analysis; the truncated tape (§ The truncated-tape surface)
   is its whole-emit form — every relation honest at one horizon — and the
   dimensional windowed compile runs over it rather than re-analysing per mode.

Derivations are single-branch at this stage: each takes the sole branch's
`fork_path` from `require_single_branch` and filters every base read to it.

### The as-of rule

Every reconstruction of a past records row — state-at (both entry points), the
truncated records presenter, row-state-events' tracked after-image and the
versioned-intervals derivation — reads a tracked property's value at an instant by one
rule. For a record *r*, a tracked property *p* and an instant *T* (inclusive or
exclusive per the reader's bound), the **as-of value** is the `value` of the latest
`history` row for `(fork_path, kind, r, p)` at or before *T*:

| Condition | As-of value |
|---|---|
| One latest row | its `value`, `NULL` included — `NULL` is carried as `NULL`, never replaced by an earlier row's value |
| Several rows tied at the latest instant, at least one non-`NULL` | the least non-`NULL` value in `VARCHAR` order |
| Several rows tied at the latest instant, all `NULL` | `NULL` |
| No row at or before *T* | `NULL` (the record did not exist yet, or has no row for *p*) |

The answer is a function of the `history` row multiset: row order in the emit never
changes it. A conformant emit never ties (a series strictly increases in `sim_time`,
C22), so there the rule reduces to "the latest row's value". A `NULL` row after a
series' first is conformant in a column marked `may_be_emptied`: the property was
emptied at that instant, and the as-of value is `NULL` from then until the series'
next row — the rule never reaches back past it to the value before. The tie cases are
what keep every reconstruction total and in agreement on a corrupted emit —
`duplicate_rows` on `history`, or a `shift_sim_time` collide, the corrupt-then-export
teaching path.

**The tie order.** The rows of one series at one instant have one fixed order, a
function of the `history` row multiset: `NULL` values first, then non-`NULL` values in
descending `VARCHAR` order, so the as-of winner (the least non-`NULL` value) is last;
byte-identical rows are interchangeable. Every snapshot (state-at, the truncated
presenter, a version's value at its start) reads the winner. The event and version
folds read every tied row in this order (§ Same-instant ties), and the last of them is
the winner, so the last event or version at an instant agrees with every snapshot
there.

Two builders in [`properties.py`](../../src/fabulexa_forge/derivations/properties.py)
realize the rule, one per probe shape:

- **One probe per record** — `build_history_asof_join`, behind both state-at entry
  points and the truncated records presenter: a rank of the record's rows by
  `sim_time` descending, then value ascending with `NULL` last, taking the first.
- **One probe per row** — `build_tracked_carry_sql`, the window carry behind
  row-state-events' tracked after-image and the versioned-intervals derivation: the
  kind's `history` rows for the carried properties are interleaved with the probe rows
  per `record_id` and ordered by `(time, tie rank)`. A `history` row's tie rank is its
  position in its series' tie order at that instant (`row_number()` over
  `(record_id, property, sim_time)` in the tie order, inside the carry's `history`
  arm); a probe's tie rank is its `probe_tie_column` value, a `NULL` rank sorting after
  every `history` row at its instant. A `history` row sorts before a probe at the same
  instant and the same or a lower rank (the inclusive bound), so a probe at `(t, j)`
  carries, per property, that property's row `min(j, n)` of the `n` rows it has at
  `t`, and a probe at `(t, NULL)` carries row `n`, the winner — exactly the as-of
  value. With no row at `t` a probe carries the previous value. Each value is carried
  wrapped, so a `NULL` value is a real carry. It emits exactly one row per probe row,
  and is one sort however many properties it carries, so its memory grows with neither
  the probe count per record nor the property count.

**Bounds.** State-at's horizon is exclusive (strictly before *H*, the half-open window
arithmetic); the truncated presenter, row-state-events and versioned-intervals read
inclusively (at or before the instant). Sim time is integer nanoseconds, so state-at at
*H* = *t* + 1 reads exactly the rows an inclusive reader reads at *t*. At that pairing,
on any emit, for every record, tracked property and instant *t* before `slice_at`:

| Pair of readers | Agree on |
|---|---|
| state-at at horizon *t* + 1 and the truncated records presenter at *t* | the projected `prop__<p>` (and an any-kind pair's split) of every record both relations contain |
| the version starting at *s* and the truncated presenter at *s* (the last version at *s* when *s* ties) | `prop__<p>` for every projected tracked *p* |
| the version current at `slice_at` under reconciliation and state-at's end-of-tape entry point | `prop__<p>` for every projected tracked *p* |
| row-state-events' after-image on the last `c` or `u` event at *s* and the version starting at *s*, the stream's projection and change scope both the versioned properties | `prop__<p>` (a `d` event's after-image is `NULL` by definition and outside the pairing) |

At and past `slice_at` every snapshot reads the records cells (§ The tape's end and
reconciliation); an event or version output reaches the same values through its
closing reconciliation. The agreement is exercised on a deliberately tied emit, built
in both insertion orders, in
[`tests/derivations/test_as_of_rule.py`](../../tests/derivations/test_as_of_rule.py).

### Same-instant ties

A records row ties at instant *t* when a tracked property has more than one `history`
row there. Row-state-events and versioned-intervals expand the tie; every snapshot keeps
the winner. For one records row and one instant *t* that drives an event or a version,
*k* is the largest number of rows any tracked property **of the change scope** (for
versioned-intervals: of the versioned properties) has at *t*. The fold emits *k*
events (versions) at *t*, numbered by `tie_ordinal` 1…*k*:

| Condition | Result |
|---|---|
| No property in scope has more than one row at *t* (every conformant emit, everywhere) | one event, `tie_ordinal` 1 |
| Property *p* has *n* ≥ 1 rows at *t* | at sub-event *j* < *k*, *p* carries its tie-order row `min(j, n)`; at sub-event *k*, its winner (row *n*). A property outside the change scope may have *n* > *k*; its rows *k*…*n*−1 show in no event, as any change outside the change scope does not |
| Property *p* has no row at *t* | *p* carries its previous value at every sub-event |
| *t* is the record's creation instant | sub-event 1 is the `c`, carrying each property's first tie-order row (not the records cell); sub-events 2…*k* are `u` |
| After sub-event *k* | every carried property holds its winner, so the last sub-event agrees with every snapshot at *t* |

*k* is computed over the change scope alone (`build_tie_counts_sql` in
[`properties.py`](../../src/fabulexa_forge/derivations/properties.py), one count per
`(record_id, sim_time)`, shared by both folds), never over the projection, so the event set is a function
of the change scope — the two-scope contract (§ The row-state-events derivation), on
which playback's event-count fold (empty projection, full change scope) relies to count
the events tier 1 plays.

**A property published by key.** `build_tie_counts_sql` takes a required keyword
`kept_keys`: bare property → the JSON keys its readers publish. A property in it has its
`history` rows counted only at the instants its **kept text** changes
(`kept_json_text_expr`), so a write to a left-out key drives no event. The rule for such an
instant, ties included, is [`json-keys.md`](json-keys.md) § A change to a left-out key is
not a change. A property outside the mapping compares raw, and an empty mapping gives the
same SQL text as no mapping would (`tests/derivations/test_fold_sql_golden.py`). The
mapping is plain values, so the anti-weld rule holds: no fold reads an election. Output
values stay raw.

The fold realizes the rule through the window carry: sub-event
*j* < *k* probes with tie rank *j*, sub-event *k* with a `NULL` rank.

`tie_ordinal` is an internal column of both folds: `ROW_STATE_EVENT_COLUMNS` is
`record_id`, `event_sim_time`, `event_class`, `op`, `tie_ordinal`, and
`VERSIONED_INTERVAL_COLUMNS` is `record_id`, `version_start`, `version_end`,
`tie_ordinal`. It is 1 on every row of a conformant emit, and no export, stream or
tier-1 event publishes it: an event output orders sub-events by it and publishes `seq`
or the source log's `id`; a version output renders a tie's earlier versions as
zero-length intervals.

### The tape's end and reconciliation

**The tape's end** is the sole branch's `slice_at`. A bundle states each tracked value
twice: the `history` series (how it got there) and the records cell (its value at the
tape's end). On a conformant emit they agree (C6) and every `history` row lies at or
before `slice_at`; a corrupted bundle can break either. One rule decides which statement
a reconstruction reads:

| Horizon | Tracked value columns | Untracked value columns | `ref_index__<p>` cells |
|---|---|---|---|
| exclusive horizon *H* ≤ `slice_at` (strictly before the tape's end) | `history` as-of value (the winner) | the current records cell | not read; a reference translates ([`key-election.md`](key-election.md) § Rendering a reference: cell sites and translated sites) |
| *H* > `slice_at`, or no horizon (the tape's end) | **the row's own records cell** | the current records cell | the row's own cell |

It governs state-at (both entry points), the truncated records presenter at
*T* ≥ `slice_at`, and every mode snapshot built on them. A tracked column with no
series (renamed away by `schema_drift`) reads its cell at the tape's end and `NULL`
before it. `history` rows stamped after `slice_at` lie past the tape's end: an event or
version output renders them at their stamped times, and no snapshot absorbs them.

**Reconciliation.** An output whose consumer materializes state from changes closes
with the records cells where the two statements disagree: row-state-events with an `r`
event, versioned-intervals with a closing version (§ The row-state-events derivation,
§ The versioned-intervals derivation). An output that records writes (the source event
log, a `history_interval` fact) renders `history` alone and never reconciles.

**The disagreement relation.** `build_tape_end_disagreement_sql(sidecar, fork_path,
kind, tracked_properties, slice_at, *, kept_keys)`
([`tape_end.py`](../../src/fabulexa_forge/derivations/tape_end.py)) names the records
rows, keyed `(record_id, row_ordinal)` by the spine's numbering, whose cells disagree on
any of `tracked_properties` with their `history` as-of values at `slice_at`, inclusive;
`history` rows past `slice_at` are not read. It is the one reconciliation predicate; every
fold that reconciles reads it, so the predicate cannot drift between them. Per
property:

- the as-of value is read in the column's sidecar type
  ([`declared-types.md`](declared-types.md) § Reading a `history` value) and compared
  `IS DISTINCT FROM` the cell;
- a value the type cannot read counts as distinct;
- an any-kind pair compares `(ref_kind__<p>, prop__<p>)` with the split `history`
  value, so a value with no colon that names its own cell's record, over a column of one
  declared kind, agrees;
- a property in `kept_keys` compares the kept text of both sides, so a row that differs
  from its `history` only in a left-out JSON key does not disagree.

The as-of winner is one grouped aggregate per `(record, property)` —
`min(struct_pack(-sim_time, value IS NULL, value))`, no window and no per-property
join. That form is a memory requirement: the per-property join exceeded the 10 MiB
memory limit of the streaming golden guard
(`tests/exporters/streaming/test_golden_output.py`). Over all nine published worlds
the relation names zero records rows.

### The versioned-intervals derivation

`build_versioned_intervals_sql(sidecar, fork_path, kind, tracked_properties,
records_filter, *, reconcile_at)` produces one row per `(record_id, version)` interval
for a kind over a set of history-tracked properties, optionally restricted to the
records the predicate selects. Canonical columns are `VERSIONED_INTERVAL_COLUMNS` —
`record_id`, `version_start`, `version_end` (raw ns; `version_end` is `NULL` on a
record's last version), `tie_ordinal` — then `row_ordinal` when `reconcile_at` is
given, then one `prop__<p>` column per tracked property, in the kind's sidecar
column-declaration order. Declared order: `(record_id, version_start, tie_ordinal)`,
`row_ordinal` after `tie_ordinal` when present. The fold reads `history` (filtered to
the kind and the tracked properties) and the sidecar (to order the `prop__` columns);
under `reconcile_at` it also reads `records__<kind>`.

Version boundaries are the union of the tracked properties' change points,
**set-deduplicated on `(record_id, sim_time, tie_ordinal)`**: two tracked properties
that change at the same `sim_time` for a record contribute one boundary, not two, and a
*k*-row tie contributes *k* boundaries (§ Same-instant ties). Versions 1…*k*−1 at *t*
are zero-length (`version_start` = `version_end` = *t*); version *k* runs to the next
boundary. Each `prop__<p>` is that property's tie-order row `min(j, n)` at boundary
`(t, j)` and its as-of value at `(t, k)`, inclusive (§ The as-of rule), read through
the shared window carry with the version boundaries as probes; codec `VARCHAR`. A
`prop__<p>` is `NULL` when no history row precedes the boundary (the property's first
write postdates the version start); this is indistinguishable from a `history.value`
that is itself `NULL` (carried as `NULL`), both rendering `NULL`. An exact duplicate
`history` row is a *k* = 2 tie: it adds a zero-length version carrying the same value.

**Reconciliation (`reconcile_at`).** `None` gives the per-record relation above. The
tape's end gives the relation per records row: every records row of the kind
(`build_records_row_ordinal_sql`, numbered before `records_filter` narrows) carries its
record's versions, keyed `(record_id, row_ordinal)` (`build_versions_per_row_sql`, the
one per-row form the dimensional SCD-2 table also reads). A row the disagreement
relation names over `tracked_properties` (§ The tape's end and reconciliation) gets a
**closing version** carrying its cells (codec `VARCHAR`, an any-kind cell as
`<kind>:<id>`): a boundary at `reconcile_at` ranked after every `history` row there.
The version current at `reconcile_at` ends there; a version already starting at
`reconcile_at` is followed at its next `tie_ordinal` (a zero-length version); the
closing version runs to the next boundary (a `history` row past the tape's end), else
it is open. A record with no `history` row for `tracked_properties` (an `insert_rows`
phantom) has no version from `history`, so a disagreeing phantom carries the closing
version alone. The comparison is with the as-of values at `slice_at`, the comparison
row-state-events reconciles by, so a version output and an event output reconcile the
same rows. The one-shot export passes the physical `slice_at`; a compile under a
truncated tape passes `TruncatedTape.tape_end`, which is `None` below `slice_at`
(§ The truncated-tape surface).

The relation without `reconcile_at` is one row per `(record_id, version_start,
tie_ordinal)` whatever the emit holds: a duplicated records row only feeds the
restriction's semi-join, and the carry adds no row. A duplicated records row is not
deduplicated downstream of the derivation: state-at, the truncated presenter and
row-state-events (every event, one set per row — § The row-state-events derivation)
each repeat the record, and under `reconcile_at` each copy carries its record's
versions and its own closing version — the injected duplicate, carried.

One fold serves three consumers:

| Consumer | Tracked properties passed | Version boundaries | `reconcile_at` |
|---|---|---|---|
| the dimensional `history_interval` grain | exactly one — the grain's property | that property's change points | `None`: an interval fact records the series' writes and never reconciles |
| the journey derivation (§ The journey derivation) | two per lifecycle: `state__<L>` and `run__<L>` | the deduplicated union of the two series' change points | `None` |
| the dimensional SCD-2 wide reconstruction | the tracked properties the type-2 table projects — one or more, never the kind's whole tracked set ([`dimensional.md`](dimensional.md) § SCD-2 wide reconstruction) | the deduplicated union of those properties' change points | the tape's end |

The cases are one fold because `sim_time` strictly increases within a
`(fork_path, kind, record_id, property)` series, so for a single property "every
history row" and "distinct change point" coincide — no per-property `DISTINCT` is
needed, and the cross-property union deduplicated on `sim_time` reproduces both
primitives. In the single-property case the as-of value on a boundary is trivially
that boundary row's own `value` (the boundary *is* that property's change point); in
the multi-property case a boundary set by property A takes property B's last-known
value at or before it, so each `prop__<p>` resolves independently against its own
series.

The event-time key is `version_start`: the first version's values come from the
earliest tracked change rows, each read at its own `sim_time`, so no value on a
version row derives from base state later than `version_start` (the temporal-honesty
contract). The derivation carries no static (untracked) columns and no provenance
columns — static values, per-source-type casts, and provenance enrichment are
mode-side representation (see [`dimensional.md`](dimensional.md)). `tracked_properties`
is non-empty; the empty set is not a valid call. A record with no history row for any
tracked property contributes no boundary and is absent from the relation — no
creation-time version is synthesized; only a closing version (`reconcile_at`) can give
it one. The restriction, `records_filter` (the
dimensional `source.where`; an empty mapping restricts nothing), is a semi-join on
the reader's records relation, which owns the predicate rendering
([`row-predicates.md`](row-predicates.md)); this fold passes the predicate through
untouched and renders no condition of its own. Behavioral cases are exercised in
[`tests/derivations/test_versioned_intervals.py`](../../tests/derivations/test_versioned_intervals.py).

### The row-state-events derivation

`build_row_state_events_sql(sidecar, fork_path, kind, properties, change_scope, *,
ordered, with_row_ordinal, record_identity, reconcile, kept_keys, selection)` produces one event row per records row, instant and tie ordinal at which
a record of `kind` changes state — on a conformant emit, where each record has one
row, one per `(record_id, sim_time)` — the per-record `c`/`u`/`d` change-event stream
the streaming exporter replays
(see [`streaming.md`](streaming.md)). The fold takes **two independently-scoped
property sets** — the two-scope contract: `change_scope` governs `u` **event
membership** (a `u` at each distinct change point of its history-tracked subset, a
property in `kept_keys` changing only when its kept text does), and
`properties` is the after-image **projection** the SELECT emits. The projection scope
never widens or narrows the event set, and the change scope never adds a column to the
SELECT. Callers state both scopes explicitly — there is no default: source's event log
and the playback seam pass equal sets (one property set serving both roles — source's
audited-change-point event-membership rule and the seam's normative full-set
invocation both live in that equality), while streaming passes change scope = the
kind's audited properties under the stream's `only` / `ignore` and projection = the
stream's declared `properties`, which is
what makes a stream's event set a fact of its population rather than of its column
selection (see [`streaming.md`](streaming.md) § Events are the facts). Canonical
columns are `ROW_STATE_EVENT_COLUMNS` — `record_id`, `event_sim_time` (raw ns),
`event_class`, `op`, `tie_ordinal` (§ Same-instant ties) — followed by
`presentation_id` when the kind carries it, the `record_identity` columns, and one
`prop__<p>` after-image column per projected property, in the kind's sidecar
column-declaration order — an any-kind reference's `prop__<p>` followed by its
`ref_kind__<p>` (below). Rows are ordered `(event_sim_time, event_class, record_id,
row_ordinal, tie_ordinal)`; `row_ordinal` is ordered whether or not `with_row_ordinal`
projects it, so a repeated record's copies keep their sub-events contiguous.
It reads `history` (filtered to the kind and each scope's history-tracked subset) and
`records__<kind>` (lifecycle spine, current values, column order). It is distinct from
versioned-intervals: it anchors a genesis event on `created_sim_time`, carries type-1
current values in the after-image, and emits delete events.

Four event sources, one per `event_class`:

| Source | `event_class` | `op` | Time | Condition |
|---|---|---|---|---|
| `records__<kind>.created_sim_time` | 0 | `c` | `C` | always — exactly one genesis per records row, including records with zero history-tracked properties (followed by `u` sub-events 2…*k* when the creation instant ties) |
| `change_scope`'s type-2 `history` change points | 1 | `u` | each distinct `sim_time > C` | *k* per distinct history `sim_time` strictly after creation — one on every conformant emit (§ Same-instant ties) |
| `records__<kind>.deactivated_at` | 2 | `d` | `D` | once per records row whose `deactivated_at IS NOT NULL` |
| the records cells at the tape's end | 3 | `r` | `slice_at` | `reconcile` given and the row's cells disagree with its `history` (§ Reconciliation events below) |

Without a `state` selection (§ The classified fold, below) `op` is a deterministic,
invertible 1-to-1 recoding of `event_class`, projected in SQL
by the fold as `CASE event_class WHEN 0 THEN 'c' WHEN 1 THEN 'u' WHEN 2 THEN 'd' WHEN 3
THEN 'r' END` —
both columns ride on the fold output with distinct jobs: `event_class` is the ordering
key (and the streaming engine's cross-kind merge tiebreak; see
[`streaming.md`](streaming.md)), `op` is the renderable code a format reads.

**After-image reconstruction.** The after-image is the full row reconstructed at the
event's `sim_time = t`, every column cast to codec `VARCHAR` so the whole map is
`str`-or-`NULL`. Source's event log and tier-1 playback read it so; a stream reads each text back
in its wire type above the fold ([`streaming.md`](streaming.md) § Values on the wire):

- **identity** — `record_id`, and `presentation_id` when the kind carries it (the
  base-format optional slot immediately after `record_id`, read from the event's own
  records row), cast to codec `VARCHAR` (a
  `BIGINT` `presentation_id` is cast, not assumed already-string); then the
  `record_identity` columns.
- **`record_identity`** — a required keyword: the identity columns to carry from
  the event's own records row, a subset of `RECORD_IDENTITY_COLUMNS`
  (`record_index`, `origin`, `origin_number`) each present in the kind's sidecar
  column list, emitted in contract order whatever the order given, cast to codec
  `VARCHAR`. `()` carries none. The event set and its order never depend on it.
  Only the playback seam's tier 1 carries identity; streaming, source and base pass
  `()`. A column outside the subset, or one the kind's table does not declare,
  raises `ExportError`.
- **selected type-2 property** — its as-of value at `t`, inclusive (§ The as-of rule;
  codec `VARCHAR`; `NULL` when no row is at or before), the same rule versioned-intervals
  reads at `version_start`; at a tied instant, sub-event *j* carries its tie-order row
  `min(j, n)` and the last sub-event the winner (§ Same-instant ties).
- **selected type-1 property** — the **current** `records__<kind>.prop__<p>` value of
  the event's own records row, cast to codec `VARCHAR`, temporally constant — the
  declared temporal-honesty exception.

**Any-kind references.** A selected property whose sidecar entry carries
`references_kind_column` is carried as two adjacent columns, `prop__<p>` then
`ref_kind__<p>`. Beside an untracked sibling both are the records pair verbatim;
beside a tracked one the as-of history value `<kind>:<id>` is split at its first
colon — the id after it into `prop__<p>`, the kind before it into `ref_kind__<p>`.
A value with no colon, which only a corrupted bundle holds, is an id: the whole text,
of the column's declared kind when it declares exactly one, of no kind (`NULL`) when it
declares several. A `NULL` value gives `NULL` in both, so the split is total, as every
tracked read is (`split_any_kind_history_value`, the one split every mode reads through). The kind column adds no event: the split reads the one value
the property's lookback already selects. This is the truncated records presenter's
rule (§ The truncated-tape surface), so every relation that reconstructs a records
row agrees on it. A fixed reference is one column, the id.

**The tracked after-image is one window pass.** Every tracked after-image column comes
from the shared window carry (`build_tracked_carry_sql`, § The as-of rule) with the
event rows as probes — one sort, however many tracked columns are selected, so the
fold's memory does not grow with the after-image's width. The carry is total and
write-order independent: `NULL` is carried as `NULL`, and a same-instant tie is read
in its tie order, the last sub-event carrying the winner (the least value, a
non-`NULL` value beating `NULL`). The carry always ranks tied rows: there is one fold
path, with no per-kind tie detection.

On a `d` row every after-image column (`presentation_id`, the `record_identity`
columns, and each `prop__<p>` and `ref_kind__<p>`) projects `NULL`: a canonical after-only delete, the terminal state already delivered by the
preceding `c`/`u`. The after-image keys are the fold's output column names verbatim —
`record_id`, `presentation_id`, and `prop__<name>` per selected property (the same
`prop__` prefix the base table uses), so a property selected by its bare config name
`name` appears under the key `prop__name`.

**Type-1 vs type-2 by the sidecar.** Both `properties` and `change_scope` are
partitioned by each column's sidecar `history_tracked` flag under the `is True`
convention: exactly `True` is type-2 (history-tracked, as-of value); `False` — or
`None` on a non-conformant emit — is type-1 (current value). A current-value name in
`change_scope` contributes no `u` events. The split is never inferred from `history`
and has no inference fallback; the version gate admits the emit but does not re-check
conformance, so the `None`-as-current-value rule defines the otherwise-undefined case
rather than failing. Every history-tracked property carries a genesis `history` row at
its record's `created_sim_time` (the unconditional creation seed —
[`bundle.md`](bundle.md) § Column temporal classes), so the genesis fold at `C`
(below) is load-bearing for every flagged property, presentation values included: the
inclusive lookback folds the seed row into the `c` after-image while `t > C` keeps it
from spawning a spurious `u` at the record's own creation instant.

**The genesis fold at `C`.** The `t > C` condition governs only which distinct history
`sim_time`s spawn a `u`; it never governs the after-image read, which is the inclusive
`sim_time ≤ t` lookback at every event. At the `c` event `t = C`, so the inclusive
lookback folds a creation-seed history row at exactly `C` into the `c` after-image
while `t > C` excludes the same row from spawning a separate `u`. This is the
versioned-intervals `sim_time <= version_start` rule applied at `t = C`, and it is why a
record with zero type-2 history still gets a `c` carrying its creation values.

The event-time key is `event_sim_time`. `properties` may be empty (identity + lifecycle
only — no `prop__` columns; the event set is whatever `change_scope` drives); one
event is emitted per records row, distinct `sim_time` and tie ordinal, so changes of
several properties at one instant coalesce into a single after-image with no
per-property events — only a same-instant tie of one property adds events. Behavioral
cases are exercised in
[`tests/derivations/test_row_state_events.py`](../../tests/derivations/test_row_state_events.py)
and [`tests/derivations/test_tie_expansion.py`](../../tests/derivations/test_tie_expansion.py).

**Reconciliation events.** `reconcile` is a required keyword:
`TapeEndReconciliation(slice_at, live_rows_only)` or `None`. Given one, the fold emits
one `r` event (`event_class` 3, `EVENT_CLASS_RECONCILE`) at `event_sim_time` =
`slice_at` per records row the disagreement relation names (§ The tape's end and
reconciliation). Disagreement is taken over **every history-tracked property of the
kind**, projected or not, so the event set, and every `seq` numbered over it, never
depends on the projection; an `r` whose disagreement lies only in unprojected
properties carries a projected image equal to the row's previous one. The `r` after-image is the row's own
records cells for every projected property, tracked and untracked, cast to codec
`VARCHAR`; its identity columns are any event's. The change scope does not govern the
reconciliation set or image: an `r` publishes state, not change.

`kept_keys` is a required keyword of this fold and of its copy-ranked form, and governs both
the change instants and the disagreement:

| Caller | `kept_keys` |
|---|---|
| streaming (plain and copy-ranked folds) | the stream's projected properties under `json_keys.keep`; one in the change scope but not projected compares raw |
| source's event log | the source's audited properties whose tables elect `keep` |
| playback tier 1, and its event-count fold | empty: tier 1 plays whole payloads |
| versioned-intervals, both its change points and its closing versions | empty: the dimensional type-2 merge drops a version that repeats the kept text of the one before ([`dimensional.md`](dimensional.md) § SCD-2 wide reconstruction) |

| Caller | `reconcile` | Population |
|---|---|---|
| streaming (`state-changes`, plain and copy-ranked folds) | `TapeEndReconciliation(slice_at, live_rows_only=True)` | records rows with a `NULL` `deactivated_at`: the stream delivered every other row's `d`, and a snapshot read sees only live rows |
| playback tier 1, and its event-count fold | `TapeEndReconciliation(slice_at, live_rows_only=False)` | every records row, deactivated included; the count fold reconciles too, so a bounded head's `seq` counts the `r` events before its bound |
| source's event log | `None` | none: the log records writes, and `history` is its whole statement |

`live_rows_only` lives in the fold, not in the caller, because a seek or a bounded head
cannot see a later `d`. The caller holding the physical sidecar passes `slice_at`. An
`r` sorts after `d` (class 2) at the same instant and takes an ordinary place in the
fold's order — unlike a seek's snapshot `r`, which sits outside `seq`
([`stream-playback.md`](stream-playback.md) § Seek). On a conformant emit the
disagreement relation is empty and the fold with `reconcile` given is the fold without
it, row for row. Cases are exercised in
[`tests/derivations/test_reconciliation.py`](../../tests/derivations/test_reconciliation.py).

**The classified fold.** `selection` is a required keyword: a unit's checked `state`
mapping (lifecycle → admitted states) or `None`. With `None` the fold is the one above,
SQL text included. With a selection, each event is classified by whether its records row
is **selected** before and after it ([`state-selection.md`](state-selection.md) owns the
reading and the event table):

- *Selected after* an event: the selected lifecycles' states at that event's own
  sub-event satisfy the selection. At an `r` the states are the records cells, and a `d`
  is never selected after, since the row is gone. *Selected before* is the previous
  event's *after* on the same records row, in `(event_sim_time, event_class,
  tie_ordinal)` order, and false before the creation.
- The op follows: after and not before, `c`; before and not after, `d`; both, `r` on a
  closing reconciliation and `u` on an in-scope change; anything else is no row. One lag
  over the fold's own events decides it, per sub-event, so a tie that leaves and
  re-enters renders `d` then `c`, and an enter at a deactivation instant renders `c` then
  `d`.
- The selected lifecycles' `state__<L>` series join the instants the fold visits and the
  sub-event count there, whatever `properties` and `change_scope` say, and are projected
  only when in `properties`. A `u` the change scope alone would not have fired is not
  emitted.
- An enter or exit **keeps its source `event_class`**: a deactivation is the `d` at class
  2, and a `d` at any other class is an exit. `event_class` stays the order key and `op`
  carries the classification; source's event log tells an exit from a soft delete by
  exactly this.

The spans over which a records row is selected are built independently of the fold by a
test oracle
([`tests/_support/selection_intervals.py`](../../tests/_support/selection_intervals.py)),
and [`tests/derivations/test_state_selection_fold.py`](../../tests/derivations/test_state_selection_fold.py)
checks the fold against it.

**The spine unit is a records row.** The contract gives each record one records row, so
on a conformant emit row and record coincide; a corrupted bundle can repeat a
`record_id` ([`corrupters.md`](corrupters.md) § The marked bundle), and the fold
carries each row once, whatever the projection:

- each records row yields one `c` at its `created_sim_time`, and one `d` at its
  `deactivated_at` when that is non-`NULL`;
- each records row yields one `u` at each distinct later change instant of its
  record's change scope — the `history` rows of its `record_id`, which carry no row
  identity, so every copy reads its record's whole history;
- each event's current-value after-image columns and `presentation_id` come from its
  own records row; its tracked after-image columns come from its record's `history`.

Rows sharing a `record_id` are told apart by a **row ordinal**, computed only where a
`record_id` repeats. The spine is two arms joined by `UNION ALL`: the rows whose
`record_id` is not in the repeated set (`GROUP BY record_id HAVING count(*) > 1`)
take ordinal 1 with no sort; the rows whose `record_id` is in it are numbered by
`row_number()` over their full content, ascending, `NULLS FIRST`, in sidecar column
order. The current-value join matches `(record_id, ordinal)`, so no join fans an
event out over a record's other rows. Identical copies tie and are interchangeable, so
the output does not depend on which copy took which ordinal. On a conformant emit the
second arm is empty and the output is the one-row-per-record stream byte for byte. The
numbering is published as `build_records_row_ordinal_sql(sidecar, fork_path, kind,
records_filter)` — every records row with its `row_ordinal`, numbered before
`records_filter` narrows — so every relation that keys a records row (the copy rank,
the disagreement relation, the per-row versions, the dimensional records-grain and
reference-path relations) numbers rows exactly as the spine does.

`with_row_ordinal` is a required keyword, as `ordered` is. `True` appends one last
column, `row_ordinal` (`BIGINT`: 1 for a row whose `record_id` is unique on the
branch, else the row's 1-based rank among its `record_id`'s rows); `False` returns the
columns above. Only source's records arm passes `True`: its event log diffs each event
against its record's previous event, and partitioning by `(record_id, row_ordinal)`
diffs each copy against its own ([`source.md`](source.md) § The event log). Every
other caller passes `False`.

| Records rows for one `record_id` | `c` events | `u` events | `d` events |
|---|---|---|---|
| 1 (every conformant emit) | 1 | U | D |
| n (a `duplicate_rows` defect gave n−1 copies) | n | n·U | n·D |

U is the number of distinct change instants of the record's change scope after its
creation; D is 1 when the row is deactivated, else 0 (n·D counts copies that agree on
`deactivated_at`). A defect that adds n−1 copies of a record adds (n−1)·(1 + U + D)
events downstream, under every projection. Each caller sets the change scope U counts
over:

| Caller | Change scope | So the count across projections |
|---|---|---|
| streaming (`state-changes`) | the kind's audited properties under the stream's `only` / `ignore`, independent of `properties` | the same n·(1 + U + D) under every `properties` |
| source's event log | the log source's audited properties | n·(1 + U + D), U over those properties |
| playback | the selection's full property set | n·(1 + U + D), U over that set |

In no caller does the count depend on whether the projection reads a current-value
column.

**Order among a record's copies.** The declared order orders a record's copies by
`row_ordinal` and nests each copy's sub-events inside it, so a copy plays all its
sub-events at one `(event_sim_time, event_class)` before the next copy. Identical
copies give byte-identical event rows, so their order cannot show; a conflicting copy's
rows differ, and each consumer states the published order at its own outermost
`SELECT`: the playback seam's tier 1 and the streaming engine's live query order
copies by `(copy_rank, row_ordinal, tie_ordinal)` — `row_ordinal` between, so copies
equal on `copy_rank` never interleave their sub-events
([`playback.md`](playback.md) § Canonical total order,
[`streaming.md`](streaming.md) § Bounded reading); the streaming seek snapshot by the
creation instant when the stream names it, then its after-image columns ([`stream-playback.md`](stream-playback.md) § Seek); source's
event log by row ordinal. At `r` a copy's own tracked cells enter the after-image, and
`row_ordinal`, numbered over the row's full content (tracked cells included), orders
the copies there: two copies whose `r` events differ never tie.

**The copy rank.** `build_copy_rank_sql(sidecar, fork_path, kind, properties,
record_identity)` returns one row per records row of the kind on the branch:
`record_id`, `row_ordinal` and `copy_rank` (`BIGINT`), unordered. `row_ordinal` is
numbered by the spine's own builder, so the two cannot drift. `copy_rank` is the
`dense_rank()` of the row among the rows of its `record_id`, ordered by the columns the
fold reads off a records row, in fold column order, each as the after-image renders it
(codec `VARCHAR`), ascending, `NULLS FIRST`: `presentation_id` when the kind mints
one, the `record_identity` columns, then each current-value property of `properties`,
an any-kind one followed by its `ref_kind__<p>`. Tracked properties never enter the
rank: copies read one `history`, so at one instant their tracked values are equal and
cannot decide the comparison. So the rank orders copies exactly as the full after-image
tail would, at every instant, and copies equal in every rank column share a rank (and
give byte-identical events). An unrepeated `record_id` ranks 1.
`build_copy_ranked_row_state_events_sql(sidecar, fork_path, kind, properties,
change_scope, record_identity)` is the one joined form every head that ranks copies
reads: the fold (`ordered=False`, `with_row_ordinal=True`, carrying `record_identity`)
joined on `(record_id, row_ordinal)` to the rank over the same `properties` and
`record_identity` — one rank row per fold row, so the join neither drops nor fans out
an event — with `copy_rank` as its last column. The ranked identity is the carried
identity, so the rank orders copies as the published tail would. Its readers build it
only when the kind repeats a `record_id`.

**One column-order producer.** The after-image column order — `record_id`, then
`presentation_id` when the kind carries a surrogate, then each projected `prop__<p>` in
sidecar column-declaration order, an any-kind one followed by its `ref_kind__<p>` — is
produced by the single function
`resolve_stream_columns(sidecar, kind, properties, record_identity)`, which places the
`record_identity` columns after `presentation_id` in contract order. It takes a
sidecar, a bare kind, a property set (the projection scope — `change_scope` plays no
part in column order) and the carried identity, and imports no config, so every consumer of that order calls it: the fold's
SELECT ordering, the streaming engine's after-image keying, and the Debezium
value-schema builder — the latter two once per declared stream (see
[`streaming.md`](streaming.md)). The fold — itself a derivation-layer module that
imports no config — calls it directly; the engine and the schema builder destructure
their stream declaration at the call site. Every consumer therefore receives the
kind column in the fold relation, whether or not it presents it (streaming skips it —
[`streaming.md`](streaming.md) § Output names and `rename`). One producer, three
callers, pinned by a test: a single producer is what keeps the after-image key order and the fold's SELECT
order identical by construction, so a kind whose sidecar interleaves history-tracked
and current properties cannot mis-pair after-image keys with their values. The fold
row's column names are `fold_row_column_names(sidecar, kind, properties,
record_identity)`: `ROW_STATE_EVENT_COLUMNS` plus this list past `record_id`.

### The membership-events derivation

`build_membership_events_sql(sidecar, fork_path, owner_kind, property_name, fields, *,
ordered)` produces one `join`/`leave` event row per membership interval over a single
`membership__<owner_kind>__<property_name>` table — the event stream the streaming
exporter replays for `content: membership-events` (see [`streaming.md`](streaming.md)).
Canonical columns are `MEMBERSHIP_EVENT_COLUMNS` — `record_id` (the collection owner),
`event_sim_time` (raw ns), `event_class`, `op` — then `join_index` (`BIGINT`, never
cast), then one payload column per selected element-schema field, in element-schema
declaration order. Rows are ordered `(event_sim_time, event_class, record_id,
join_index, <selected-field columns>)`. It reads only the
one membership table (filtered to `fork_path`) and the sidecar — never `history` or the
records spine, the distinguishing source from row-state-events. The membership table is
the entry the reader's membership locator returns,
`Sidecar.membership_table(owner_kind, property_name)` (selecting on the entry's
`category`, `record_kind` and `property` — [`reader.md`](reader.md) § The sidecar
drives all discovery); its name is never composed. An absent pair raises
`TableNotFoundError` naming the `(owner, property)` pair. Membership-state-at, the
truncated membership presenter and the reader's own membership relation locate their
table the same way.

The fold always carries `join_index`, and orders by it right after `record_id`.
`(record_id, join_index)` is the contract's row key, so on a conformant emit the order
is total before the field tail: two joins of one owner at one instant come in the
engine's join order (contract § Membership-category tables, Join order; C20), whatever
their element values. The field tail — each column `CAST(... AS VARCHAR) NULLS FIRST`,
a reference field by `member__<f>__kind` then `member__<f>__id` — orders only a
corrupted emit's repeated `join_index`, keeping it deterministic. Every caller —
streaming, the source event log, the playback seam's tier 1 — publishes or orders by
it. The fold row's column names are membership-events' own
`fold_row_column_names(sidecar, owner_kind, property_name, fields)`: the four prefix
columns, `join_index`, then the field columns.

**Interval → events (the unpivot).** Each membership interval row contributes one or two
events:

| Interval row | Events emitted |
|---|---|
| `joined_sim_time = J`, `left_sim_time = L` (non-null) | a `join` at `J`, then a `leave` at `L` |
| `joined_sim_time = J`, `left_sim_time IS NULL` (present at the slice boundary) | a `join` at `J` only |

`joined_sim_time` is non-null on every interval row, so every interval yields exactly one
`join`. `left_sim_time` is null exactly when the element is still present at the slice
boundary (`base-format.md` § Membership-category tables), so a null `left_sim_time`
faithfully emits no `leave`: absence of departure within the emitted slice is not
departure, and no synthetic `leave` is fabricated. The leave projection is a `UNION ALL`
arm gated on `left_sim_time IS NOT NULL`, so `event_sim_time` is non-null on every emitted
row.

`op` is a deterministic 1-to-1 recoding of `event_class`, projected in SQL by the fold:
`event_class 0 → 'join'` (time `joined_sim_time`), `1 → 'leave'` (time `left_sim_time`).
As with row-state-events, `event_class` is the ordering key (and the streaming engine's
cross-source merge tiebreak; see [`streaming.md`](streaming.md) § Cross-source merge and
global `seq`), `op` is the renderable code a format reads. `event_sim_time` carries the one
event-time value the unpivot selects — `joined_sim_time` on a join row, `left_sim_time` on
a leave row — so the engine's shared `ts` rendering, `seq` stamping, and k-way merge key on
that single column with no content-specific branch, exactly as row-state-events folds
`created_sim_time` / a history `sim_time` / `deactivated_at` into one `event_sim_time`.

**The payload (after-image) and temporal honesty.** Both `join` and `leave` carry a full
payload — membership-events are an append-only event log, not an upsert/compaction log, so
a `leave` is not a key-only tombstone; it carries what left. The payload is the owner
`record_id` (also the message key), then one column per selected element-schema field in
declaration order — a scalar field `f` → `elem__<f>`; a reference field `f` → the pair
`member__<f>__kind` / `member__<f>__id`. Every payload value is wrapped
`CAST(<col> AS VARCHAR)` — the same inline cast row-state-events applies to its after-image
columns — so each is `VARCHAR`-or-`NULL`; `event_sim_time` and `event_class` are projected
as raw integers, never cast, so the merge key's int components hold. An empty `fields` list
carries owner identity only.

Element-field values are constant over an interval — an interval is by definition a
contiguous span of unchanged membership; a change closes one interval and opens another. So
neither event derives a payload value from base state later than its own event-time key,
satisfying the temporal-honesty contract. The counterpart boundary time is never carried in
the payload: a `join` at `J` carries no `L` (`L > J` is future state), and the `leave`
carries no boundary time either; the event time is conveyed by `ts` / `event_sim_time`
alone.

**The fold's `ORDER BY`.** Each fold emits its rows sorted by
`(event_sim_time, event_class, record_id, <selected-field columns>)`, the selected-field
tail in `resolve_membership_columns` order (element-schema declaration order, not author
`fields` order). Each field column is compared as `CAST(<col> AS VARCHAR)` — the same
expression the payload renders — and ordered `NULLS FIRST` explicitly (DuckDB's `ASC`
default is `NULLS LAST`), realizing the contract's NULL-first membership row-order rule; a
reference field orders by its `member__<f>__kind` then `member__<f>__id` column.
`event_class 0 < 1` orders a coincident `join` strictly before a `leave` at one instant.
This `ORDER BY` *extends* the engine's
`(event_sim_time, event_class, source_identity, owner_record_id)` merge-key prefix with the
field-value tail, so the cross-source k-way merge — keyed only on the prefix — receives each
fold's rows already in canonical order and never compares a field value across folds (see
[`streaming.md`](streaming.md) § Cross-stream merge and global `seq`). Behavioral cases are
exercised in
[`tests/derivations/test_membership_events.py`](../../tests/derivations/test_membership_events.py).

**One column-order producer.** The payload column order — `record_id`, then each selected
element-schema field's column(s) in declaration order — is produced by the single function
`resolve_membership_columns(sidecar, owner_kind, property_name, fields)`, which imports no
config. Both the fold's SELECT and the streaming engine's after-image keying call it, so the
declared order and the rendered rows are one list by construction — the membership analog of
`resolve_stream_columns`. A conformant emit makes each field exactly one shape — scalar
(`elem__<f>`) or reference (`member__<f>__*`), never both (`base-format.md` § Membership
tables) — so the bare field name resolves to one column shape; the resolver probes the
reference pair first, then the scalar column, and uses the first that resolves rather than
defending against a non-conformant table carrying both.

### The state-at derivation

`build_state_at_sql(sidecar, fork_path, kind, properties, horizon_ns, *, ordered,
record_identity)` reconstructs one row per record of the kind, alive or deactivated, as of an
exclusive horizon — the point-in-time counterpart to versioned-intervals' per-version
rows. A row reflects every event with `sim_time < horizon_ns` and nothing
at-or-after; the exclusive horizon aligns the fold with half-open window
arithmetic (the snapshot at window `k`'s end is exactly the state produced by
windows `0..k`). `properties` may be empty (identity + lifecycle only); an
unresolvable property name raises `ExportError`, a missing `records__<kind>`
table raises `TableNotFoundError`.

Canonical columns are `STATE_AT_COLUMNS` — `record_id`, `presentation_id` when the
kind carries it, `created_sim_time`, `active`, `deactivated_at` (both
horizon-rendered, raw ns) — then the `record_identity` columns (as for
row-state-events, but carried from the row's own records row at their raw type, not
cast; `()` carries none) — followed by one `prop__<p>` per selected property in
sidecar column-declaration order: a history-tracked property as its as-of value
strictly before the horizon (§ The as-of rule; codec `VARCHAR`; `NULL` when none)
when the horizon is at or before `slice_at`, and as the row's own records cell when
the horizon passes `slice_at` (§ The tape's end and reconciliation; the builder reads
`slice_at` from the sidecar it is given); an untracked property as its current records
value (the declared temporally-constant exception every other derivation and mode
representation shares). An any-kind reference is followed by its `ref_kind__<p>`, split from a
tracked as-of value or read verbatim beside an untracked one, exactly as in
row-state-events (§ The row-state-events derivation). The `history_tracked`
partition applies the `is True` convention. The
relation's event-time key is the constant horizon: every value derives from base
state strictly earlier than it, so the fold is temporally honest by the same test
as every other resident. Declared order: `(created_sim_time, record_id)`. Reads
only `history` and `records__<kind>`, filtered to `fork_path`. Values are raw;
wallclock rendering and per-source-type casts are mode-side representation — the
base exporter's horizons (see [`base.md`](base.md) § Three horizons) are this
fold's consumer. Behavioral cases are exercised in
[`tests/derivations/test_state_at.py`](../../tests/derivations/test_state_at.py).

**The end-of-tape entry point.** `build_state_at_end_sql(sidecar, fork_path,
kind, properties, *, record_identity, index_cells)` is the resident's second entry
point: the same canonical `STATE_AT_COLUMNS` relation and declared ORDER BY as the
horizoned builder, reconstructed with no horizon — no `created_sim_time` row filter
(every record of the kind), `active` / `deactivated_at` from the spine verbatim, and
every value column, tracked or not, the row's own records cell. The raw cell's text
equals the `history` codec's for the same value: measured identical over all nine
published worlds. A tracked column with no `history` series (renamed away by
`schema_drift`) therefore reads its cell on any bundle, and each copy of a duplicated
record reads its own. `record_identity` carries identity columns as the horizoned
builder does; `index_cells=True` also carries each selected reference's
`ref_index__<p>` cell, the cell site a mode's `record_index` key reads at the tape's end
([`key-election.md`](key-election.md) § Rendering a reference: cell sites and
translated sites). "The tape's end" is **structural**: the SQL carries no
horizon parameter and no horizon predicate, so composing this relation over
truncated base relations bounds it at the truncation position with no horizon
ever computed — the property the playback seam's shaped `state` and the base
exporter's tape's-end horizon both rest on ([`playback.md`](playback.md),
[`base.md`](base.md)). The equivalence is the testable
contract: this relation equals `build_state_at_sql` at any `horizon_ns` strictly
beyond `slice_at` and every lifecycle instant of the composed relations — a
horizon cleared against `history` alone is wrong, rendering a later-deactivated
record active, because a deactivation is a spine fact, not a `history` row.
`build_state_at_end_sql` raises the same cause-based errors as the horizoned
builder (`TableNotFoundError`, `ExportError`). Cases are exercised in
[`tests/derivations/test_tape_end_snapshots.py`](../../tests/derivations/test_tape_end_snapshots.py).

### The recorded-trail derivation

`build_recorded_trail_at_sql(fork_path, kind, at_sim_time)` answers, per record of the
kind created at or before an inclusive position T, its **recorded trail**: the
greatest of `created_sim_time`, its latest `history` instant at or before T over every
tracked column of the kind, and `deactivated_at` when at or before T — the last
*recorded* content change, computable at every T. Canonical columns are
`RECORDED_TRAIL_COLUMNS` — `record_id`, `recorded_trail`. It is a join relation (no
`ORDER BY`) and **one row per `record_id` on any emit**: each component is the greatest
over the record's rows, so joining it onto a records-grain relation never multiplies
rows even on a row-duplicated emit, and on a conformant emit it is the per-row value.
Membership activity is not a component: a membership interval is its own fact on its
own tables. `build_recorded_trail_end_sql(fork_path, kind)` is the structural
end-of-tape entry point, grouped the same way.

The two entry points bind their tables in opposite ways because they are composed in
opposite places. The end-of-tape entry point reads `records__<kind>` and `history` by
bare name, so composed under the truncated tape's shadow wrap it is the trail at the
truncation — source's `updated_at` composes it for both the full export and every
window ([`source.md`](source.md) § The `state` render). The horizoned entry point is the
one the truncated records presenter composes *inside* its own `records__<kind>`
relation, so it reads `main."records__<kind>"` and `main."history"` schema-qualified
and bounds both by its own inclusive T; a bare-name read there would bind the
presenter's own relation and form a cycle. Behavioral cases are exercised in
[`tests/derivations/test_recorded_trail.py`](../../tests/derivations/test_recorded_trail.py).

### The membership-state-at derivation

`build_membership_state_at_sql(sidecar, fork_path, owner_kind, property_name,
fields, horizon_ns, *, ordered)` is the point-in-time counterpart to membership-events —
interval containment at an exclusive horizon, under the same six-rule layer
contract. One row per interval of the owner's membership table (the entry
`Sidecar.membership_table` returns, filtered to `fork_path`) satisfying
`joined_sim_time < horizon_ns AND (left_sim_time IS NULL OR left_sim_time >=
horizon_ns)`. Canonical columns are `MEMBERSHIP_STATE_AT_COLUMNS` — `record_id`
(the owner), `joined_sim_time` (raw ns), `join_index` (`BIGINT`; with `record_id` the
row's key) — followed by each selected
element-schema field's column shape in `resolve_membership_columns` order
(`elem__<f>` for a scalar field, the `member__<f>__kind` / `member__<f>__id`
pair for a reference field), each cast to codec `VARCHAR`. **`left_sim_time` is
never projected**: for a contained interval it is `NULL` or strictly-future
state relative to the horizon, and carrying it would break temporal honesty.
Declared order is `(joined_sim_time, record_id, join_index, <field tail>)`:
`join_index`, with `record_id` the row's key, orders one owner's members by the
engine's join order; the tail, compared `CAST(... AS VARCHAR) NULLS FIRST` (the
membership-events tail rule), orders only a corrupted emit's repeated `join_index`.
It matches membership-events' order, so both halves of a playback seek (snapshot,
then events) agree.
The event-time key is the constant horizon; every projected field value is
interval-constant by the same upstream guarantee membership-events relies on, so
the fold is temporally honest. Totality holds as for every resident: an inverted
interval (`left < joined`) satisfies the predicate for no horizon and answers
deterministically, overlapping duplicates yield one row each — faithfully wrong,
never an error. A missing membership table raises `TableNotFoundError`; an
unresolvable field raises `ExportError`. Its first consumer is the playback
seam's tier-1 `snapshot` ([`playback.md`](playback.md)). Behavioral cases are
exercised in
[`tests/derivations/test_membership_state_at.py`](../../tests/derivations/test_membership_state_at.py).

### The reference-resolution derivations

**The reference graph.** References resolve over a graph of `ReferenceHop`s
([`reference_resolution.py`](../../src/fabulexa_forge/derivations/reference_resolution.py)):
a hop is a source kind, a `prop__<name>` column, the one target kind it lands on, and —
for an any-kind reference — the row's kind column `ref_kind__<name>`, whose value must
equal the target kind for the hop to resolve. `build_reference_graph(sidecar)` builds
it from declared column attributes alone, never data: one hop per `references` column,
one per kind in an any-kind column's `references_kinds` (none for an empty list), in
sidecar column order and, within one any-kind column, `references_kinds` order.
`find_reference_paths(from_kind, to_kind, graph)` returns every non-cyclic hop sequence
(a kind visited at most once per path) in breadth-first order — the zero-hop path for
equal kinds, none when no path exists. `resolve_path_hint` turns an author hint into
hops, validating each entry against the sidecar; an object entry is typed by shape
(`HopHint`, a `column` and a `kind`), since the layer never imports config — the
config's `PathHop` satisfies it without conversion. The hint grammar is the
dimensional mode's ([`dimensional.md`](dimensional.md) § Foreign keys).

`column_target_kinds(sidecar, table_name, column_name)` answers the same declaration
for any referencing column — its **declared targets**, in declared order: `(k,)` for a
`prop__` with `references: k`, the `references_kinds` list (possibly empty) for an
any-kind `prop__`, and for a membership `member__<f>__id` its `member__<f>__kind`
sibling's `references_kinds`; `None` for a column that references nothing. It reads
sidecar attributes alone, never which tables exist or data — every declared target has
a records table by contract, so no "target absent" outcome exists. The source and base
modes resolve every referencing column's rendered surface over this answer
([`key-election.md`](key-election.md) § Referencing columns over declared targets).

Two functions resolve an anchor record to a related value, each returning
`REFERENCE_RESOLUTION_COLUMNS` — `(record_id, resolved)` — plus the columns below,
that a mode `LEFT JOIN`s on its key:

| Function | Resolves | `resolved` is |
|---|---|---|
| `build_reference_path_sql(sidecar, fork_path, anchor_kind, hops, terminal_projection, *, per_anchor_row)` | an ordered chain of hops from an anchor kind to a terminal record; each hop joins the target kind, read one row per `record_id`, on `record_id` and, for an any-kind hop, on the previous row's kind column equalling the hop's target kind | the terminal `record_id` (FK use) or a terminal `prop__<property>` (lookup use) |
| `build_membership_edge_sql(fork_path, membership, member_field, member_kind, where_predicate)` | a located membership table entry (the mode locates it by `record_kind` and `property`, never by name), narrowed by a `where` over element and member columns and by member kind | the bound `member__<field>__id`, beside the member's least `join_index` |

**reference-path is one row per anchor records row on a records grain, else one per
anchor `record_id`, on any bundle.** With `per_anchor_row` (a records grain over the
anchor kind) the anchor is `build_records_row_ordinal_sql`, keyed `(record_id,
row_ordinal)` — the caller joins on both — and each row's first hop reads that row's
own cells, so each copy of a repeated anchor renders its own reference. Without it (a
history or membership grain) the anchor is read one row per `record_id`. Every hop's
target kind is read one row per `record_id`: where a target's copies disagree, the
copy whose next-hop reference cell (an any-kind next hop: its kind cell, then its id
cell) or, on the last hop, whose terminal value is least in `VARCHAR` order, `NULLS
LAST`, is read — the as-of tie rule applied to copies. So a duplicated anchor adds
exactly its copy, a duplicated target adds no row to the rows that reference it, and
the relation on a bundle with no repeated `record_id` is one row per anchor record,
each hop a `LEFT JOIN` on `record_id`.

A **`record_id` terminal** is the id the last reference column names, read on the row
that holds it, whether or not a target row exists — the last hop's target is not read
for it — so an orphan's id reaches the caller. It is `NULL` when an any-kind cell names
another kind or a hop before the last finds no row (the broken chain). Beside it, for a
path of at least one hop:

- `resolved_index` — the `ref_index__` cell beside the last reference column on the
  same row (the anchor row for a one-hop path, each copy its own under
  `per_anchor_row`; the least over a hop target's disagreeing copies otherwise),
  `NULL` with `resolved`;
- `resolved_exists` (`BOOLEAN`) — whether the last hop's target kind holds a row for
  `resolved`, read by unqualified name (so under a truncation shadow, at the shadow's
  end); `FALSE` when `resolved` is `NULL`.

They let the dimensional FK tell "a record outside the destination's population"
(`NULL`) from "not a record of the kind" (the cell, or the orphan key)
([`dimensional.md`](dimensional.md) § Foreign keys — the labeled-edge pathfind). A
**`prop__<property>` terminal** (lookup) is the target row's value, the least over
disagreeing copies, `NULL` when no target row exists. The empty hop sequence is the
zero-hop case (terminal = the anchor row's own); it occurs on a history or membership
grain, for a `via: reference` FK whose destination is the anchor's own kind, and for a
point-in-time FK with `member_path: []`. `build_record_ids_sql(fork_path, kind)` is the
shared "is the id a record of the kind" relation (the kind's distinct `record_id`s, read
unqualified) behind `resolved_exists`.

**membership-edge is one row per `(owner, member)`.** It projects `(record_id,
join_index, resolved)`, unique on `(record_id, resolved)`. The owner's rows that pass
`where` and name one member collapse to one, carrying that member's least `join_index`,
so an owner holding one member in several rows (a rejoin after a leave, identical
elements held at once) adds no row. Distinct members yield one row each, so the edge
still fans the anchor out over them, and the author's `where` is what narrows an owner to
a single member; a records grain orders that fan-out by each edge's `join_index`, the
first-join order. A repeated `join_index` exists only on a corrupted bundle (C20): its
copies first reduce to one row, the least member id in `VARCHAR` order among those that
pass `where` (a later corrupt operation can rewrite one copy's member id), so a row
copied by `duplicate_rows` adds none. An anchor whose path does not start resolvable, or
a member-kind mismatch, projects `NULL` — never fabricated.

**A history value's chain.** `resolve_value_path` resolves the hops of a dimensional
`via: value` edge: the grain property's own hop, whose reference is read from the history
value, then the reference hops from the kind it lands on. The search starts at that kind,
so a reference to the grain's own kind is one hop. A hint names the whole chain and its
first entry must be the property's column.

The edge's `where` entries compile through the one predicate-rendering authority
([`row-predicates.md`](row-predicates.md)) against each element column's sidecar
type, which is how the layer narrows by an author predicate without importing the
exporters: the authority takes plain values and a type string, never a config
object.

**The faithful-vs-interpretive boundary.** Both the faithful membership relation
(reader tier) and the membership edge name the membership table; the deciding fact is
the **member-kind narrow**. The faithful relation returns the membership rows
verbatim, filtered only by `fork_path` and the author's `where`, with no notion of
which member kind an FK targets. The edge additionally narrows `member__<field>__kind
= member_kind` and projects the resolved id. `member_kind` is a reference-graph fact
(which kind the FK lands on), not an author predicate; encoding it is the interpretive
act that keeps it out of the format. So the membership **grain** (all bindings)
composes the faithful reader relation; the membership **FK** (a resolution) composes
the edge. The test: a relation narrowed only by author predicates is faithful; one
narrowed by a reference-graph fact and projecting a resolved value is interpretive —
even over the same table.

**Error taxonomy is by cause.** A missing base table — the only failure the faithful
reader builders and the introspection helper can hit — raises `TableNotFoundError`;
an invalid interpretive resolution (a `terminal_projection` that is neither
`record_id` nor a `prop__` column, a `member_field` whose `member__<f>__id` the located
entry lacks, a path hint entry the sidecar does not admit) raises `ExportError`. The path-resolution logic is shared with validation's resolvability
rules (`ReferencePathResolvable`, `MembershipEdgeResolvable`, `LookupColumnSafety` in
[`dimensional.md`](dimensional.md)), so the "is this resolvable?" check and the
executed resolution give one answer.

### The state-selection derivation

`build_state_selected_at_sql(sidecar, fork_path, kind, selection, *, horizon)` returns the
distinct `record_id`s of the kind that a `state` selector selects at one horizon: the
semi-join every table render narrows through. With `horizon=None` each entry's state is
the records cell `prop__state__<L>`; otherwise it is the tie-order as-of winner of
`state__<L>` in `history` at or before the horizon, inclusive, `NULL` when the lifecycle
had not started. The admission test is the predicate value rendered by
`render_predicate_condition` over that state as `VARCHAR`, and the classified fold reads
the same test (`state_selected_condition_sql`), so no form of the grammar has a second
meaning here. It reads `history` and the kind's records relation by unqualified name, so
under a truncated tape it gives the selection at that tape, and it is fan-out-free. A
duplicated record is returned when any of its copies is admitted. An absent state column
is a `ColumnNotFoundError`; the caller applies the absent-column rule first. What the
selection means is [`state-selection.md`](state-selection.md)'s.

### The journey derivation

`build_journey_sql(sidecar, fork_path, kind, lifecycles, *, reconcile_at)` returns a
type's journey relation as one SELECT per lifecycle, in the order given: the
versioned-intervals derivation over the pair `state__<L>` and `run__<L>`, narrowed to
`run >= 1` and labelled with the lifecycle's name. Reading the pair makes a run change a
boundary even where the state's name repeats, and the narrowing drops the span before a
lifecycle's first start, and a span whose run number cannot be read. Columns are `JOURNEY_COLUMNS`: `fork_path`, `record_id`,
`lifecycle`, `state`, `run` (`BIGINT`), `sim_time`, `lead_sim_time`. The relation is the
SELECTs' concatenation, and no single query states it, because one query over every
lifecycle holds every lifecycle's interval operators at once
([`dimensional.md`](dimensional.md) § Determinism and ordering). Ties follow the
versioned-intervals rule. No SELECT carries an `ORDER BY`; the dimensional `journey` grain
is the one consumer and orders each.

### The record-index derivation

`build_record_index_at_sql(sidecar, fork_path, kind, horizon_ns)` resolves a kind's
id-space identity to its index-space identity at an exclusive horizon: one row per
distinct `(record_id, record_index)` pair among the kind's records created strictly
before `horizon_ns`, filtered to `fork_path`. Canonical columns are
`RECORD_INDEX_COLUMNS` — `(record_id, record_index)`. Like the reference-resolution
pair this is a **join relation**, not a fold: it declares no `ORDER BY`, because a
mode `LEFT JOIN`s it onto a spine it already orders. A missing `records__<kind>`
raises `TableNotFoundError`, by the layer's cause-based taxonomy.

Three projection rules carry the contract:

- **`record_index` is projected verbatim, never recomputed.** The format pins it as
  set once at creation and never renumbered, so it is a temporally-constant value
  read at a creation instant the horizon predicate has already bounded below — the
  fold is temporally honest against the constant horizon by the same test as
  state-at. Recomputing it as a row number over the surviving set would renumber
  after a horizon filter and destroy the cross-emit stability the column exists to
  provide.
- **`DISTINCT`, so a repeated pair is one row.** On a conformant emit the pair is
  already unique per record and the `DISTINCT` is a no-op. Over a corrupted emit an
  exactly-duplicated row carries the *identical* pair, which collapses here. The
  relation is `DISTINCT (record_id, record_index)` rather than one row per
  `record_id` because the elected-key uniqueness guard counts it: a record with two
  keys must remain visible to the guard. A translated site joins the least-key relation
  over it instead (`least_key_relation_sql`, one row per `record_id`;
  [`key-election.md`](key-election.md) § The identity join relations), so no
  consumer's key join fans its spine out (two rows of one kind sharing a `record_id`
  with differing `record_index` is not producible anyway, since identity columns sit
  outside every corrupter cell operation's eligible population).
- **`active` is never a predicate.** Rows are filtered on creation time only. A
  record deactivated before the horizon remains a legal reference target; filtering
  it out would manufacture a dangling edge the base layer does not contain.

Filtering on creation time alone also makes the surviving set a creation-order
**prefix**: `record_index` is the ordinal in creation order and is monotone in
`created_sim_time`, and records sharing a `created_sim_time` are retained or dropped
together, so no tie perforates the prefix. Over a conformant emit the relation's
indexes at any horizon are therefore exactly `0 .. n-1` for its row count. This is
inherited, never enforced — the relation asserts no density check, so a corrupted
emit's perforated or repeated indexes surface verbatim.

**The end-of-tape entry point.** `build_record_index_at_end_sql(sidecar, fork_path,
kind)` is the resident's second entry point: the same `DISTINCT
RECORD_INDEX_COLUMNS` relation filtered only to `fork_path`. "The tape's end" is
**structural** in the state-at sense — the SQL carries no horizon parameter and no
horizon predicate, so composing it over a truncated base relation bounds it at the
truncation with no horizon ever computed. The equivalence is the testable contract:
this relation equals `build_record_index_at_sql` at any `horizon_ns` strictly beyond
every creation instant of the composed relation.

The signature names no mode's concept (the anti-weld rule), so the one relation
answers any mode's surrogate-key question. Its consumers are the base exporter,
which joins it once per output table for the record's own key and once per
reference edge for that edge's key ([`base.md`](base.md) § Record-index key
columns), and any mode rendering a `record_index` key election
([`key-election.md`](key-election.md)). Behavioral cases are exercised in
[`tests/derivations/test_record_index.py`](../../tests/derivations/test_record_index.py).

### The presentation-key derivation

`build_presentation_key_at_sql(sidecar, fork_path, kind, horizon_ns)` is the
record-index derivation's **exact sibling** over the projection-minted identity:
one row per distinct `(record_id, presentation_id)` pair among the kind's records
created strictly before the exclusive `horizon_ns`, filtered to `fork_path`.
Canonical columns are `PRESENTATION_KEY_COLUMNS` — `(record_id,
presentation_id)`. A join relation, not a fold: it declares no `ORDER BY`,
because a mode `LEFT JOIN`s it onto a spine it already orders. A missing
`records__<kind>` raises `TableNotFoundError`; a kind whose records table
declares no `presentation_id` column raises `ExportError` — a caller gating
error, since the key-election gates make the call unreachable from a gated plan
([`key-election.md`](key-election.md) § Static gates).

The record-index derivation's projection rules hold here too, each by the same
argument:

- **`presentation_id` is projected verbatim, never re-derived.** The format pins
  it as genesis-minted, never re-minted, and never carried in `history`, so it is
  a temporally-constant value read at a creation instant the horizon predicate
  has already bounded below — temporally honest against the constant horizon by
  the same test as record-index.
- **`DISTINCT` collapses exactly-duplicated corrupted rows.** Unlike
  `record_index`, the value itself is reachable by cell operations
  (`mutate_cells`, `null_cells`), so a duplicated-then-mutated record carries two
  pairs here. That shape is the render-time uniqueness guard's to report or refuse,
  and the guard counts this relation as it is; every translated site joins the
  least-key relation over it, one row per `record_id`, so no spine fans out
  ([`key-election.md`](key-election.md) § The identity join relations, § The
  elected-key uniqueness guard).
- **`active` is never a predicate.** A deactivated record remains a legal
  reference target.

`NULL` `presentation_id` rows project verbatim — an undeclared population's
honest surface value; whether a consumer may draw from such a population is the
election gates' question, not the relation's.

**The end-of-tape entry point.** `build_presentation_key_at_end_sql(sidecar,
fork_path, kind)` mirrors the record-index split exactly: the same `DISTINCT`
relation with no horizon parameter and no horizon predicate — structural in the
state-at sense, so composed over a truncated base relation it is bounded by the
truncation with no horizon computed. It equals the horizoned entry point at any
horizon strictly beyond every creation instant of the composed relation.

The consumer is the key-election surface: any mode rendering a
`presentation_id` election for an identity column or a reference edge joins
this relation at the table's value horizon. Behavioral cases are exercised in
[`tests/derivations/test_presentation_key.py`](../../tests/derivations/test_presentation_key.py).

### The truncated-tape surface

Three relation builders and one sidecar view present the emit as the producer
would have emitted it sliced at `at_sim_time` (inclusive) — the input to the
playback seam's shaped `state` ([`playback.md`](playback.md) § Shaped state).
Unlike the folds, these are relation **presenters**: each returns a complete
SELECT that *replaces* a base table inside a mode's full-export compile, so each
carries the replaced table's column shape (with declared deviations) rather than
a canonical ORDER BY — a replacing relation's order is imposed by the compile
that reads it. They are pure, anti-weld and deterministic, and like the folds they are
total over structurally-conformant input and over a bundle carrying a declared C3 or
C12 break: they read the sidecar's column lists, never the contract's, so a
`schema_drift`-renamed, dropped or retyped column is read as the sidecar declares it.
They compose the residents — the
records presenter joins the recorded trail — and never alter one.

- `build_truncated_history_sql(fork_path, at_sim_time)` — `history` rows with
  `sim_time <= at_sim_time`, filtered to `fork_path`; column shape verbatim.
  History is a fixed table, so there is no resolvability to check.
- `build_truncated_membership_sql(sidecar, fork_path, owner_kind, property_name,
  at_sim_time)` — intervals with `joined_sim_time <= at_sim_time`, filtered to
  `fork_path`, with `left_sim_time` masked `NULL` when `> at_sim_time` (an
  interval still open at T, exactly as a slice-at-T emit renders it); every
  other column verbatim. The table is located through
  `Sidecar.membership_table`; an absent pair raises `TableNotFoundError`.
- `build_truncated_records_sql(sidecar, fork_path, kind, at_sim_time)` — one row
  per record with `created_sim_time <= at_sim_time`. `fork_path`, `record_id`,
  `record_index`, `origin` and `origin_number` verbatim (`record_index` is
  slice-stable by contract; `origin` and `origin_number` are set once at
  creation, so a kept row holds at T its value at the slice);
  `active` / `deactivated_at` horizon-rendered; `constant` properties verbatim;
  `tracked` properties at their as-of value at T (§ The as-of rule), read in their
  sidecar-declared type (`NULL` where the type cannot hold the text;
  [`declared-types.md`](declared-types.md) § Reading a `history` value); presentation-property columns by the same per-class rule;
  each `ref_index__<name>` re-derived from the reconstructed `prop__<name>` by the
  **translated order** in the `record_index` surface
  ([`key-election.md`](key-election.md) § Rendering a reference: cell sites and
  translated sites), its relations built by `build_translation_relations`
  ([`translated_order.py`](../../src/fabulexa_forge/derivations/translated_order.py)):
  first the target kind's spine at T; then the target's spine at the emit's own tape's
  end, read schema-qualified from `main."records__<K>"` beneath the truncation's
  shadow (a record created after T renders its own index); then the orphan index a
  corrupt run recorded (`Sidecar.orphan_keys`); else `NULL`. Every kind a reference
  names has a records table at every slice (contract § Required tables), so the
  re-derivation always joins. Each spine is read **one row per `record_id`, carrying
  the record's least `record_index`** (`least_key_relation_sql`), so a row-duplicated
  target never repeats a referencing row and a target whose copies conflict on the
  index resolves to the least — on a conformant emit, the one index the record
  carries. The presenter is what every compiled read under a truncation's shadow sees —
  a dimensional drip window and a tier-2 dimensional shape — so a foreign key read
  through it renders what the one-shot export renders at the tape's end: an orphan's
  recorded key and a later record's own key at every horizon, which keeps a fact row's
  key horizon-invariant. On a conformant emit no reference names a record created
  after its horizon (the base layer's no-forward-reference guarantee), and none is an
  orphan, so the later steps never fire. An **any-kind
  reference** carries its three columns by its sibling's class:

  | Sibling `prop__<name>` class | `prop__<name>` at T | `ref_kind__<name>` at T | `ref_index__<name>` at T |
  |---|---|---|---|
  | `constant` | verbatim | verbatim | re-derived from the verbatim pair |
  | `slice_only` | absent, as any `slice_only` column | verbatim | re-derived from the verbatim pair |
  | `tracked` | the as-of history value's text after its first colon, read in the column's type | the as-of history value's text before its first colon | re-derived from the split pair |

  A `NULL` as-of value gives `NULL` in all three; a value with no colon is an id, of the
  column's sole declared kind or of none (§ The row-state-events derivation). An any-kind
  `ref_index__<name>` is re-derived by the same order against the kind the row's
  `ref_kind__<name>` names, ranging over the column's `references_kinds`: `NULL`
  when no step holds the id or the kind value is `NULL`, a typed `NULL` for an
  empty `references_kinds`.

  **At or past `slice_at` the presenter is the identity** for every tracked cell and
  every `ref_index__<name>`: T ≥ `slice_at` presents the bundle's own tape's end, so a
  compile under it reads the records cells, the cell sites, as the one-shot export
  does (§ The tape's end and reconciliation).
  `slice_only` columns are absent ([`slice-only.md`](slice-only.md)), and
  `last_mutation_sim_time` is presented as the recorded trail, joined from the
  recorded-trail resident's horizoned entry point (§ The recorded-trail derivation),
  never the physical value ([`playback.md`](playback.md) § The recorded trail). A
  missing table raises `TableNotFoundError`.

**One consistent truncated world.** Wherever a builder's recipe reads a base
table other than the one it presents — the records builder's tracked
reconstruction reads `history`; its `ref_index__` re-derivation reads the target
kind's spine — the read carries truncated-world semantics via an inline
truncation predicate, so its result equals a read of that table's truncated
presentation, never the physical table. Every base-table read a builder emits —
the read of the table it *presents* (the source being truncated) and every
cross-read alike — is schema-qualified (`main.<table>`) and binds physical: the
self-read because the shadow wrap would otherwise read the CTE it is defining,
the cross-reads because an unqualified cross-read would bind a *sibling* CTE,
turning a contract-legal kind-reference cycle into a circular CTE graph DuckDB
refuses. The inline predicates make qualification value-identical (§ The
compile indirection in [`playback.md`](playback.md), binding rules).

`open_truncated_tape(sidecar, fork_path, at_sim_time)` composes the surface:
it returns a `TruncatedTape` — the truncated sidecar view, the `base_relations`
mapping (one replacing relation per base table the physical sidecar declares,
so any compiled read of any base table resolves truncated), the `staged`
relations those entries name, the position, and
`tape_end` — pure data, no connection. Each replacing relation is a **staged
relation** ([`reader.md`](reader.md) § Three read surfaces): `base_relations` maps the
table to a reference to it, and `staged` carries one per base table, built by the
presenter above and keyed to the horizon T, so a horizon's truncated tables are derived
once on the emit's connection however many statements read them, and the same
`(sidecar, fork_path, T)` names the same relations. The holder registers `staged` on
the emit before any statement of a compile against the tape runs, and every spec
compiled there carries the relations it reads (`QuerySpec.staged`), so a spec run later
registers them again. A part the date-range guard probes is staged once more, as a
single-read relation over the compiled part (`stage_guarded_specs`,
[`date-dimension.md`](date-dimension.md)): the guard aggregates it without consuming it,
and the write or the ask that delivers it reads it once and drops it, so the
part's query over the tape runs once. `tape_end` is the sole branch's `slice_at`
when the position is at or past it (the identity presentation: a compile under it
renders cell sites and reconciles at the tape's end) and `None` below it (the
presented cells derive from `history`, so the two statements agree by construction
and nothing reconciles). It is computed from the physical sidecar, so a compile
under the tape takes its reconciliation bound from `tape_end`, never from the
presented sidecar: a fold that read the bound there would reconcile below
`slice_at` against the physical `history`, where an uncastable non-latest value
presents as a `NULL` cell. The holder of the connection presents the sidecar
over it (`Emit.with_sidecar`) and wraps each compiled query with the mapping
(`exporters.base_relations.shadow_base_relations`). T at or beyond the branch's
slice bound is the identity presentation in value (`last_mutation_sim_time`
excepted where the producer's physical value exceeds the recorded trail); T
below every data instant — a negative T included — is the empty tape.

`build_truncated_sidecar(sidecar)` is a pure `Sidecar` derivation identical to
the physical sidecar except that each `records__<kind>` entry's column list
drops exactly the columns its truncated relation lacks (every `slice_only`
column, one carrying an `enum_domains` entry included — the predicate has no
exemption; `last_mutation_sim_time` and every tracked property remain declared — the
relation presents the former as the trail), and every other entry passes through
unchanged. It is T-independent — the dropped set is a function of the declared
schema — and column-list agreement with the relation builders is a stated
invariant of the surface for every records table. The `types` / `lifecycles` / `engine_kinds` registries
pass through verbatim — they are fixed for the run, so truncation never changes
them. Every other sidecar field remains physical, the branch's slice bound
included, which is why no compile
path under `state` may read a slice bound from the sidecar: the truncated world's
end is defined by its data, never by metadata.

### Relied-on upstream guarantees

The derivation depends on base-layer invariants it does not re-check: `sim_time`
strictly increases within a `(fork_path, kind, record_id, property)` series;
`deactivated_at` is `NULL` iff `active`; `last_mutation_sim_time` bounds every
content change including deactivation; the sole branch's `slice_at` bounds all data
`sim_time`s. C22 and C21 enforce the first and the last, so a conformant bundle carries
no tie and no `history` past `slice_at`; a corrupted bundle can tie, carry `history`
past `slice_at`, or disagree with its cells, and the folds are total there: a tie expands (§ Same-instant
ties), a post-slice row is an event past the tape's end that no snapshot absorbs, and
a disagreement reconciles (§ The tape's end and reconciliation). Row-state-events additionally relies on `created_sim_time` being present
and non-null on every record; no selected-property history row preceding
`created_sim_time`; deactivation being terminal (no selected-property history row with
`sim_time > deactivated_at`); and the creation-seed guarantee — a type-2 property's
creation value is recoverable as its as-of value at `created_sim_time`, so the `c`
event's after-image carries it and no separate `u` is spawned at `C`. Membership-events
additionally relies on `joined_sim_time` being non-null on every interval row;
`left_sim_time` being null exactly when the element is present at the slice boundary;
element-field values being constant across an interval; a reference field's
`(member__<f>__kind, member__<f>__id)` pair being all-null or all-non-null (C7); and each
element-schema field carrying exactly one column shape — scalar or reference, never both.
Record-index relies on the format's `record_index` guarantees: set once at creation and
never renumbered, dense over each `(fork_path, kind)`, stable for a record across
every emit of its branch, and monotone in `created_sim_time` — creation order
agrees with creation time, which is what makes a creation-time filter carve a
creation-order prefix rather than a perforated set. Agreement between a `prop__<name>`
and its `ref_index__<name>` sibling is producer-guaranteed and outside the conformance
procedure ([`conformance.md`](conformance.md)) — the same trust class as id-space
referential integrity; the layer consumes the guarantee and never re-verifies it.

## Invariants

1. **Determinism.** Same emit + parameters + code version → an identical relation
   under the declared `ORDER BY`.
2. **Faithful reshaping.** Every output value traces to a `history`, `records__*`, or
   `membership__*` value or is a deterministic recoding (a `LEAD`-derived `version_end`, a
   row number over a defined order, the `event_class` / `op` event class of row-state-events
   or membership-events, a horizon-rendered `CASE` recoding of `active` / `deactivated_at`
   in state-at); `NULL` appears only with its declared meanings. The
   membership-events unpivot drops no interval and invents none, except the faithful
   no-`leave`-for-an-open-interval rule.
3. **Temporal honesty.** Every value on an event row derives from base state at or
   before the event's `sim_time` key, or from a declared-constant source.
4. **Layer direction.** Modes import derivations; derivations import only the
   reader, `errors`, and stdlib. No derivation imports `exporters.*` or `config`;
   importing *from* derivations is open to any higher layer.
5. **Inherited.** Version-gated input, no producer dependency, and sidecar-driven
   schema discovery (the derivation enumerates `records__*` tables and columns from
   the sidecar, never `SELECT *`, never a hard-coded list).
6. **One as-of rule.** Every reconstruction of a past records row reads a tracked
   property's value by § The as-of rule, so the readers agree at matching bounds on
   any emit, tied or `NULL`-written `history` rows included, and each answer is a
   function of the `history` row multiset.
7. **Membership tables by entry.** A derivation locates a membership table through
   `Sidecar.membership_table`, never composing its name, and reads no table's family,
   kind or property from its name.
8. **One tie order.** Every event and version fold expands a same-instant tie in the
   tie order, *k* over the change scope, the winner last; so the last event or version
   at an instant equals every snapshot there. The event set depends on the change scope and
   `kept_keys`, never on the projection. On a conformant emit every `tie_ordinal` is 1.
9. **One tape's-end rule.** A snapshot past `slice_at` (or with no horizon) reads each
   row's own records cells; one before it reads `history`. A reconciling fold closes
   exactly the records rows the disagreement relation names, the same rows in every
   fold that reconciles; on a conformant emit it names none, so no `r` event and no
   closing version appears.
10. **Copies never multiply a row.** Every relation a reshape joins is one row per
    `record_id` (a hop target, an identity relation), per anchor records row (a
    records-grain reference path), or per `(owner, member)` (the membership edge);
    where copies disagree, the least value is read.

## Validation Rules

| Rule | Checks | Error |
|---|---|---|
| `SingleBranch` | The sidecar enumerates exactly one branch. `require_single_branch` is the one implementation; every mode invokes it, so all raise the same message | `"export requires a single-branch emit (trunk-only stage); emit has {n} branches (branch-aware export is Stage 5)"` |

`require_single_branch` returns the sole branch's `fork_path` for derivations to
filter on; it raises `ExportError` on zero or more than one branch.

## Rationale

- **A layer, not per-mode helpers.** Interpretive folding knowledge that more than
  one mode needs lives here once, not welded inside a single mode behind a
  config-model signature. Without a shared layer a new mode either re-implements a
  fold — yielding two subtly different answers to "what interval was this row valid
  for" — or imports a sibling mode's internals, inverting the dependency direction.
  The layer gives each shared fold one home with one anti-weld signature and fixes
  the import direction: modes depend on derivations, never the reverse, never on each
  other. Versioned-intervals is the single interval primitive — the dimensional
  `history_interval` grain and the SCD-2 wide reconstruction both compose it, so the
  "what interval was this row valid for" question has exactly one implementation.
- **Representation is mode-side.** A derivation returns one canonical raw relation;
  column renames and anchor-rendered timestamps belong to the mode. This keeps a
  derivation reusable across modes whose presentation differs.
- **Temporal honesty stated once.** Enforcing "no value reflects base state later
  than its own event time" per surface led to ad-hoc, per-mode window analysis. The
  layer states it as one contract every derivation declares an event-time key
  against, so a cadence driver can window any derivation without re-deriving it.
- **One as-of rule, stated where it is read.** The contract's own point-in-time
  lookup carries `NULL` as `NULL`, and a reconstruction that answered a tie by read
  order would make output depend on DuckDB's scan, so the rule fixes both cases for
  every reader rather than per reader. It matters most for the dimensional type-2
  table, the export most likely to sit downstream of a corrupted `history`: an
  injected `NULL` must surface there, not hide behind an older value.
- **Two builders, one rule.** A rank is the natural shape for one probe per record,
  and needs only the tie order. A probe per row (a version start, an event) needs a
  carry: DuckDB's `ASOF` join replaces a `NULL` payload with an earlier row's value
  and picks a tied row by read order, so it cannot realize the rule. The window carry
  is shared between row-state-events and versioned-intervals so the two can never
  drift, and it is one sort however many properties it carries — where an `ASOF` chain
  grew about tenfold from 2 to 22 tracked columns, the window pass stayed flat, and a
  source events-only export fell from 5.6 GB to 2.6 GB peak at 32 threads (measured
  with THP `always`, before the reader's DuckDB memory limit —
  [`reader.md`](reader.md) § DuckDB resources).
- **Each records row carries its own events.** A `c` and `d` per row with one `u` per
  record would have to take the `u`'s current-value after-image from one of the copies,
  which means choosing one, and a conflicting duplicate's copies differ there.
  Collapsing copies to one event set per `record_id` would hide a declared defect: a
  stream that hid the duplicate would not carry it, and the layer's rule is the
  injected duplicate, carried. A current-value join on `record_id` alone would fan
  each event out over the record's other rows, so the event count would depend on
  whether the projection reads a current-value column; the row ordinal makes it a
  function of the rows alone.
- **The ordinal only where a record repeats.** A full-content sort over every row
  nearly doubled the peak of a stream over an emit where no record repeats: on clean
  security-logs (THP `madvise`), a stream of `host` and `engine__decision` (438,499
  rows) peaked at 1,206 MB with an ordinal over every row, against 662 MB with no
  ordinal. Numbering only the repeated rows costs 1.00 times the wall and 1.09 times
  the peak there (10.79 s, 724 MB, against 10.74 s), and 6.33 s / 2.79 GB against
  6.05 s / 2.65 GB for `docs/examples/security-logs/source.yaml` (an event log of
  753,252 rows); every variant's output was identical, and on the bed world's
  duplicated and conflicting emits the two forms agree.
- **The fold orders two integers past the record, never the after-image.** Appending
  the after-image columns to the fold's `ORDER BY` would give every consumer a total
  order among a record's copies, but it widens the sort key of every ordered fold, on
  conformant emits too. The fold orders `row_ordinal` and `tie_ordinal` — two
  `BIGINT`s, constant 1 on a conformant emit — which keep a copy's sub-events
  contiguous. Its readers order copies only when a kind repeats a `record_id` — tier 1
  and the streaming live query by `copy_rank` — and source needs the copies told
  apart, not only ordered, which the ordinal gives it.
- **Copies rank once per records row.** The after-image columns in an event query's
  `ORDER BY` sort every event of a repeating kind on every column: on security-logs
  with 19 duplicated hosts that sort peaked at 4.47 GiB in tier 1 (DuckDB at its 3 GiB
  limit) and 4.30 GiB in the streaming live query. `copy_rank` gives the same order as
  one `BIGINT` per event — 2.94 and 2.92 GiB, output identical — because tracked
  columns cannot tell copies apart at one instant, so only the row-read columns rank,
  once per row. The rank lives beside the spine because it must number rows exactly as
  the spine does, and its consumers may not reach the spine's private builder.
- **Identity is an opt-in, required keyword; `join_index` is always carried.**
  `record_identity` serves the one consumer that publishes it (playback's tier 1);
  every other caller states the off value and its output is byte-identical to the fold
  without the keyword. `join_index` was opt-in the same way until every membership
  consumer — streaming, the source event log, playback — came to publish or order by
  it (the join-order ruling, sprint small-builds): a keyword selecting "without" would
  be an option nobody takes, so both membership folds carry it unconditionally and
  order by it before the field tail.
- **The membership locator, not name composition.** The contract identifies a table by
  its sidecar entry; names are composed by the producer and never parsed by a
  consumer, since a kind or property may itself contain `__`. Reading the entry gives
  every consumer one authority and one error — an absent pair names the
  `(owner, property)` pair, not a composed name that never existed.
- **`ordered` is required, not defaulted.** A fold sorted inside a caller's own
  `ORDER BY` is sorted twice; the streaming engine, which states each stream's order
  at its outermost `SELECT`, would otherwise carry two sort operators per stream, and
  every live stream's sort is resident at once while its streams merge. Dropping the
  inner order is a caller's statement, so every caller makes it: `ordered=True` is the
  fold's declared text byte for byte, and nothing changes for a caller by default.
- **A reference path keys a records grain per anchor row.** Copies of one record agree
  only on `record_id` and `record_index`: a later operation in the same corrupt run
  (`null_cells`, `dangle_reference`, `mispoint_reference`) rewrites one physical row.
  One row per `record_id` would render one copy's reference on both copies' rows,
  hiding the other copy's own cell, so a records grain keys the path by the spine's
  `(record_id, row_ordinal)`, which renders each copy's own cell and adds no row. Hops
  past the first, and anchors of other grains, have no own row: they read one row per
  `record_id` and take the least of disagreeing copies. Making copies unique by
  `copy_rank` in every join would add a sort per join for an order the row ordinal
  already gives.
- **The membership edge keys on `(owner, member)`.** What the edge resolves is the
  member, and `join_index` identifies a membership row: a second row for a member the
  owner already holds would repeat the anchor with nothing new in it, on a clean emit
  with a rejoin. Distinct members are distinct answers and each stays a row. Repeated
  `join_index` copies reduce before the collapse, to the least member id, which is
  deterministic where "any copy" is not; reducing after it would let two disagreeing
  copies of one row stand as two members.
- **The fold classifies its own events.** Joining the events against precomputed
  selection spans would lose the order inside a tied instant, where a record can leave
  and re-enter, and an enter must precede a deactivation there. A lag over the fold's own
  sub-events reads the same answer in the order the events are emitted.
- **Tape's-end authority: a snapshot past `slice_at` reads each row's own records
  cells, tracked columns included; an earlier snapshot reads `history`.** Reading
  `history` everywhere would leave a records-cell defect on a tracked column (a
  `null_cells` or `mutate_cells`, a phantom's cells) visible at no horizon in base,
  streaming or playback. Reading the cell for a class of columns at every horizon
  would be wrong before the tape's end, where the cell does not hold. Per-mode choices
  would break tier-2 bridging (a shape must equal its mode's export over the truncated
  tape) and set base at `slice_at: T` against source state at the same horizon. The
  cost is that a tape's-end snapshot does not show a dropped tail event: it shows at
  any horizon after the drop, in every event and version output, and in the closing
  reconciliation that restores the cell. A contract that made records cells
  history-derived would change the call.
- **Reconciliation closes the outputs whose consumer materializes state from
  changes.** Without it a records-cell defect would be invisible in streaming, and
  replaying a tier-1 play would disagree with its own snapshot on every C6 defect. A
  full closing snapshot of every record would change every clean stream and double
  small ones; a `u` at `slice_at` would claim a change happened then, where `r` is the
  snapshot-read op the formats already render. An audit log (source's event log) and a
  `history_interval` fact record writes, and a real audit log does not record an
  out-of-band write: their replay disagreeing with the state table is the lesson. The
  disagreement set is taken over every tracked property of the kind, not the
  projection, so the event set and `seq` are projection-independent, as they are for
  `c`/`u`/`d`; the SCD-2 closing version compares the versioned properties
  only, since a version that changes nothing would be a duplicate version.
- **`history` past `slice_at` is an event past the tape's end.** A snapshot that
  applied such a row on top of the cells would show a value the records table does
  not hold, and a drip's windows would need to extend past `slice_at`. Event and
  version outputs render the row at its stamped time; playback's consistency algebra
  names it as a declared condition ([`playback.md`](playback.md)).
- **Disagreement is a typed comparison.** Comparing codec text would raise a spurious
  `r` on a clean emit wherever the producer's codec and `CAST(cell AS VARCHAR)` render
  one value differently (float formatting); base already relies on the typed cast for
  every `history` value. Measured exhaustively over all nine published worlds (5.4
  million `history` rows, 195,692 records rows; BIGINT, BOOLEAN, DOUBLE and VARCHAR
  tracked types), the relation names zero rows. One consequence is declared rather than
  hidden: a tracked column retyped by `schema_drift` holds a typed-equal cell beside
  `history` text in the old type, so nothing reconciles and replay and snapshot differ
  in text ([`playback.md`](playback.md), the algebra's conditions). A clean real emit
  that reconciled would change the call.
- **Ties expand into sub-events with the winner last; snapshots keep the winner.**
  Ordering tied rows by emit row order is not a function of the bundle; carrying the
  tied values as an array in one event changes column types; a notice is not visible
  in the data; the winner first would leave the last sub-event disagreeing with the
  snapshot at that instant. A ruling that a collision should keep the corrupt run's
  pre-shift order would change the call, but that order is unrecoverable from the
  bundle.
- **One path for tie expansion: the carry always ranks tied rows.** Per-kind tie
  detection would add a second fold path to test on every consumer. Every added stage
  is linear in the tape: the tie rank is a window over the rows the carry already
  reads, the disagreement relation's as-of is one value per (records row, tracked
  property), and the identity relations a translated site joins are records-sized.
  Measured (median of three, THP `madvise`, default thread cap) on every
  carry-composing export of nhs and security-logs, the always-ranked carry is
  within a 20% bound of its starting peak (largest: nhs dimensional, +9.8%); the
  reconciliation's peaks are the performance round's (§ Forward constraints).
- **The tie count is over the change scope.** Taking *k* over the projection as well
  would make the event set depend on the projection — a stream projecting one more
  tied property would gain events — and break the two-scope contract every count fold
  relies on. Holding a projected-only property at row `min(k, n)` at the last
  sub-event would leave it disagreeing with the snapshot; it carries its winner.
  A change-scope contract that lets the projection add events would change the call.
- **The translated order is written once.** The truncated presenter (in this layer)
  and the shared edge render (in the exporters) both need it, and a derivation never
  imports an exporter, so its relations live here
  (`build_translation_relations`) and the edge render composes them; the two cannot
  drift. Steps 4 and 5 depend on the rendered column's type, which only the edge render
  knows.

## Forward constraints

- **The tie rank and the tape's-end disagreement relation compose on every bundle,
  clean included.** No conformant emit ties or reconciles, yet both stages run on
  every export that composes the carry or a reconciling fold, and they show in peak
  memory: the per-row closing-version relation makes a clean type-2 SCD dimension
  read `records__<kind>` twelve times instead of once, raising the clean nhs
  dimensional export's peak 21% (0.33 → 0.40 GiB; vault finding
  `s5-sprint-5-s-per-row-closing-version-relation-raised-a-clean-nhs-dimensional-export-s-peak-21-0-33-to-0-40-gib`),
  and the always-ranked carry raised retail's stream peak about 20% (0.38–0.42 →
  0.49–0.51 GiB, single runs; vault finding
  `s5-sprint-4-s-always-ranked-carry-raised-retail-stream-peak-memory-about-20-0-38-0-42-to-0-49-0-51-gib-single-runs`).
  Every published export is under the 4 GiB bound. The named remedies, by stage:
  compose the disagreement relation only on a marked bundle (an unmarked bundle can
  still disagree, so this trades a hand-made bundle's reconciliation for the clean
  cost); compose the tie rank only for kinds whose `history` ties (one count per kind,
  the copy-rank precedent); share the SCD rows' numbering with the derivation's own.
  *Retirement trigger:* the performance round's measured design for these stages.

## Boundaries

- **Eleven residents plus the truncated-tape surface.** The residents are `history` →
  versioned-intervals, the reference-resolution pair (reference-path and
  membership-edge), `history` → row-state-events, `membership__<K>__<p>` →
  membership-events, `history` + `records__<kind>` → state-at,
  `membership__<K>__<p>` → membership-state-at, `records__<kind>` →
  record-index and its sibling presentation-key, and `history` + `records__<kind>` →
  recorded-trail, `history` + `records__<kind>` → state-selection, and `history` →
  journey; the truncated-tape surface adds
  three base-table presenters and a sidecar view. The dimensional exporter's
  interval reconstruction and its reference / membership FK and `lookup`
  resolution compose the first two residents, and its `journey` grain the journey
  resident; every unit with a `state` selector composes state-selection; the streaming exporter composes
  row-state-events (for `state-changes`) and membership-events (for
  `membership-events`); the source exporter composes row-state-events and
  membership-events (its event log), recorded-trail (its `updated_at`) and,
  windowed, the truncated tape; the base exporter
  composes state-at for its values and record-index for its identity columns; the
  playback seam
  composes state-at, membership-state-at, and the truncated-tape surface — rather
  than any mode authoring its own base-table SQL. Grain assembly and the
  representation step (renames, casts, anchor rendering, the total `ORDER BY`) are
  mode-side — the format's own concern, not a derivation's.
- **Named, unbuilt slots.** Further derivations are anticipated but carry no code
  until a mode consumes them (Principle #8): membership *queue-state* reconstruction
  (wait time, FIFO/priority — distinct from membership-events, which streams the raw
  `join`/`leave` interval boundaries, not a queue-state projection), and
  `record-genesis` — a shared first-appearance fold that would supply creation events
  to record-grain modes. `record-genesis` reads the
  structural `created_sim_time` column — non-NULL on every records row, set once at
  creation — so a record's genesis time is always exact, with no availability
  gating; row-state-events reads that column directly for its `c` event rather than
  composing this shared primitive. Current-state reconstruction and point-in-time
  replay-to-T (feature-store rows) both compose the state-at resident above — the
  playback seam's point-in-time answers are its consumers, and the `base` exporter is the consumer for which the resident
  *is* the whole output, materialized at three horizons: the tape's end (via the
  horizon-free end-of-tape entry point), `slice_at: T` at horizon `T + 1`, and each
  window's end under an incremental invocation ([`base.md`](base.md)).
- **Single-branch.** Each derivation filters to the sole `fork_path`. Branch-aware
  derivation (paired counterfactuals, per-branch slices) is parked — the sanitised
  subset carries exactly one branch.
- **Collection-valued (membership) property changes emit no `history` rows** — they
  are invisible to any history-sourced derivation (versioned-intervals, row-state-events).
  The membership-events resident reaches them by reading the `membership__<K>__<p>`
  interval tables directly instead, never `history`.
- **Interval bounds come from `joined_sim_time` / `left_sim_time` alone.** Element
  fields are payload, carried verbatim; the truncated tape masks only
  `left_sim_time`, since an element value is fixed when the element joins. No
  derivation reads "in effect at T" from an element field. An element instant may lie
  past the run's stop — an engine event's activation windows are its `pair_list`
  collection, whose `elem__deactivation_time` can — so a surface that ever derives
  effect from element fields must not assume an end at or before the stop.
- **The folds do not lean on the genesis guarantee.** The unconditional creation seed
  makes an as-of lookup over `history` complete for a flagged property — an empty
  result means exactly `T < created_sim_time` — but state-at and row-state-events
  retain their `records__<kind>` join for type-1 current values and identity, and no
  fold substitutes a pure-`history` as-of read for it. A fold redesign that exploits
  the guarantee (dropping the `records__` fallback, an exact variable-horizon form)
  is a contract change to this layer, designed on its own.
- **Reconstruction never carries `ref_index__` values to another horizon.**
  `history.value` is id-space only, and `ref_index__<name>` is a point-in-time key
  valid only at its own slice ([`bundle.md`](bundle.md) § The dense record index) —
  so any reconstruction surface that surfaces the index before the tape's end
  **re-derives** `ref_index__<name>` from the reconstructed `prop__<name>` via the
  target's `record_index`; it never carries the emitted slice's `ref_index__` value
  to another horizon. At the tape's end the cell is right and is read as the cell
  site (`build_state_at_end_sql(..., index_cells=True)`, the presenter's identity at
  T ≥ `slice_at`). Two surfaces
  apply the rule, and **they bound the target spine with opposite inclusivity** —
  reading one as a template for the other is an off-by-one boundary defect:
  - the **truncated-records presenter** re-derives each `ref_index__<name>` inline
    against a target spine bounded **inclusively** at `at_sim_time`, and carries
    `record_index` verbatim (slice-stable by contract);
  - the **record-index resident** hands a mode the relation to join, bounded
    **exclusively** at a horizon.

  Collapsing the presenter's inline re-derivation onto the resident is a legitimate
  simplification of two implementations of one idea; it is not required by either
  surface's contract, and each is independently tested. The folds themselves remain
  narrower than both: the only identity columns state-at or row-state-events emits
  are `record_id`, `presentation_id`, the `record_identity` columns a caller names
  (`record_index`, `origin`, `origin_number`, read off the row's own records row), and
  the `ref_kind__<p>` beside a selected any-kind `prop__<p>`; no fold reads or emits
  `ref_index__` except state-at's end-of-tape entry point under `index_cells`, which
  carries the row's own cell at the tape's end. State-at's column set is
  `STATE_AT_COLUMNS`, `presentation_id` when carried, the `record_identity` columns,
  then the selected `prop__` columns, each any-kind one followed by its kind column.
- **A `slice_only` column has no faithful point-in-time read.** State-at and the
  row-state-events after-image render a type-1 column's *current* `records__` value
  at every horizon — the declared temporal-honesty exception. For a `constant` column
  that value is exact at every T; for a `slice_only` column it is a slice value
  stamped at horizons the emit cannot speak to. The class makes the difference
  visible ([`bundle.md`](bundle.md) § Column temporal classes); the folds do not
  consult it, and the policy that refuses or omits such a column is mode-side —
  the export-wide `slice_only` posture ([`slice-only.md`](slice-only.md)), whose
  column-projection-only invariance rests on exactly this class-agnosticism:
  narrowing a fold's input property set removes after-image columns only, never
  event rows.

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | How a `history` text becomes a typed value, and how many a table could not read (`unreadable_properties`, `build_unreadable_ids_sql`) |
| [`reader.md`](reader.md) | The `Sidecar` and the query surfaces every derivation reads and materializes through. |
| [`anchor.md`](anchor.md) | The wallclock rendering a mode applies on top of a derivation's raw `sim_time`. |
| [`dimensional.md`](dimensional.md) | The mode that composes the versioned-intervals and reference-resolution residents; the consumer that shares the single-branch guard. |
| [`streaming.md`](streaming.md) | The delivery driver that composes the row-state-events resident (`state-changes`) and the membership-events resident (`membership-events`) into ordered event streams. |
| [`source.md`](source.md) | The mode that composes row-state-events and membership-events (its event log), recorded-trail (its `updated_at`) and, windowed, the truncated tape |
| [`base.md`](base.md) | The mode that composes state-at for its values and the record-index resident for its integer key columns. |
| [`key-election.md`](key-election.md) | The cross-mode surface that composes the record-index and presentation-key relations to render elected identities and edges, and defines the translated order the presenter and the edge render share. |
| [`defect-visibility.md`](defect-visibility.md) | The cross-mode promise these rules serve: every declared defect of a corrupted bundle visible in each export mode. |
| [`json-keys.md`](json-keys.md) | What `kept_keys` means: kept text, and which instants change a property published by key. |
| [`row-predicates.md`](row-predicates.md) | The predicate grammar and rendering authority the membership edge and the state selection narrow through and the versioned-intervals fold passes along. |
| [`state-selection.md`](state-selection.md) | What the state-selection relation and the classified fold mean, at a horizon and over events. |
| [`playback.md`](playback.md) | The seam that composes state-at, membership-state-at, and the truncated-tape surface for its point-in-time and shaped-`state` answers. |
| [`../../contract/base-format.md`](../../contract/base-format.md) | The vendored input contract — `history`, `records__*`, branch enumeration. |
| [`README.md`](README.md) | Design index, package layout, staged roadmap. |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary. |
