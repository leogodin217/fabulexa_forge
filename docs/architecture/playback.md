# Playback Seam

The caller-driven, deterministic library surface for driving an emit as a
tape — its event-time line replayed as media. It sits between the derivations
layer and the exporter modes and exposes **one API in two tiers over one
inclusive-T event-time line**: primitive playback (atom populations →
events / point-in-time state) below the modes, and shaped playback (a
declared target shape → its tables per window or as of T) above them. Both
tiers are pull-only, deterministic, permissive, and stateless; the caller
owns the emit's lifetime and the frontier. Beside the shaped tier sits the
**stream-shaped head and render surface** — `StreamConfig`-bound playback of
the streaming exporter's event feed, with bounds, seek, and per-event byte
rendering — whose contract is owned by
[`stream-playback.md`](stream-playback.md). A **tape** is the emit under
playback — a repo-local name for the seam's view of it; the input remains the
emit, and the **truncated tape** (the emit presented as if its slice ended at
T) is how shaped `state` is realized.

**Source:** [`playback/`](../../src/fabulexa_forge/playback/),
[`tests/playback/`](../../tests/playback/). Public API:
[`playback/__init__.py`](../../src/fabulexa_forge/playback/__init__.py) — the
heads and their types, plus re-exports of what reaching a head needs
(`open_emit` / `Emit`, `load_export_config` / `load_stream_config`,
`resolve_effective_anchor` / `EffectiveAnchor`, `StreamEvent`), so a downstream
imports `fabulexa_forge.playback` alone. The package ships a `py.typed` marker.

## Boundary

Two tiers with different layer heights under one package:

- **Tier 1 (primitive)** — `open_playback` / `Playback` / `PlaybackEvent` /
  `PlaybackSnapshot` / `PlaybackPosition`. Imports the reader, the derivations
  layer, the anchor surface, and `errors`. It never imports `exporters.*` or
  `config`.
- **Tier 2 (shaped)** — `open_shaped_playback` / `ShapedPlayback` /
  `ShapedTable`. Imports `config` (the shape envelope), the modes' pure
  compile surfaces, the notice channel ([`notices.md`](notices.md)), the
  derivations truncated-tape surface, and the reader's `Emit` (to compose the
  truncated emit view). It sits above the modes. Its stream-shaped sibling —
  `open_stream_playback` / `StreamPlayback` / `resolve_stream_render` /
  `StreamRender` — sits at the same layer height and imports the streaming
  exporter's pure compile/render surfaces only; its contract is
  [`stream-playback.md`](stream-playback.md).

The dependency chain `tier 2 → modes → derivations → reader` is acyclic by
construction; tier 1 is a sibling consumer of derivations. No mode's
compile/render surface imports either tier; the one sanctioned mode-side
consumer of the seam is the streaming delivery driver (`stream_export`),
which consumes the stream head and render surface
([`stream-playback.md`](stream-playback.md) § Boundary).

**Inputs.** An open `Emit`; an atom `PlaybackSelection` (tier 1) or a
validated `ExportConfig` shape (tier 2); a resolved `EffectiveAnchor | None`;
and, for tier 2, a required `NoticeSink` and the config's loader-resolved
supplements (a `ResolvedSupplement` sequence, the shape `load_supplements`
produces — empty for a shape declaring none; § Shaped window). **Outputs.** Lazy `PlaybackEvent`
iterators, `pyarrow` snapshot tables, and shaped relation tuples.
**Non-inputs.** Nothing at the seam paces, buffers, pushes, connects to a
sink, opens a session, or reads a clock — those are caller concerns above it
(the boundary razor). Semantic validation belongs to `validate`.

## Semantics

### Two tiers, one API

| Tier | Takes | Answers | Layer height |
|---|---|---|---|
| 1 — primitive | an atom selection | `events` / `snapshot` / `seek` | below the modes |
| 2 — shaped | a target shape (`ExportConfig`) | `window` / `state`, as the shape's tables | above the modes |

Both tiers share the inclusive-T event-time line, the anchor rendering rules,
permissive totality, and determinism. Tier 2's `open` resolves an anchor and
materializes over the head's connection exactly as the export driver does, so
it joins the reader's session-zone pin the same way
([`reader.md`](reader.md) § The session-zone pin); because `state` and
`window` bind an `ExportConfig` and reuse the modes' own compile and
validation surfaces directly, an elected temporal rendering and its business
rules (the anchor requirement included) flow through tier 2 with no
seam-side handling ([`temporal-elections.md`](temporal-elections.md)). Tier 1
renders instants Python-side and carries no elected rendering.
Selection/identity/event types and the
head signatures are the dataclasses in
[`selection.py`](../../src/fabulexa_forge/playback/selection.py),
[`events.py`](../../src/fabulexa_forge/playback/events.py),
[`head.py`](../../src/fabulexa_forge/playback/head.py),
[`snapshot.py`](../../src/fabulexa_forge/playback/snapshot.py), and
[`shaped.py`](../../src/fabulexa_forge/playback/shaped.py) — the code is the
schema.

### One event-time line, inclusive T

Every ask is keyed on raw sim-time ns. **Position T is inclusive**: it means
"every event with `event_sim_time ≤ T` has been applied." All bounds are
expressed through one half-open convention over integer ns: `events(T1, T2)`
is `T1 ≤ event_sim_time < T2`; `snapshot(T)` reconstructs at the state-at
exclusive horizon `T + 1`; `seek(T)` is `snapshot(T)` composed with
`events(T + 1, None)`. `events(None, None)` is the whole tape.

**The consistency algebra** (the headline guarantee, testable directly): for
any `0 ≤ T1 ≤ T2`, with `snapshot(−1)` the empty state,

> `snapshot(T2 − 1)` = `snapshot(T1 − 1)` ⊕ (every event of `events(T1, T2)`
> applied in `seq` order)

where ⊕ applies each op (a `c` inserts the after-image, a `u` replaces it, a
`d` deactivates, a `join` adds a containment row, a `leave` removes the row
matching `(record_id, payload)`). A snapshot at T, a window ending at `T + 1`,
and a stream advanced through T agree exactly. The algebra is **conditional**
on temporal/interval integrity: on a tape whose defect manifest declares
family-C or family-E breakage there is no single consistent world-state, so
replay and snapshot disagree exactly where the manifest says the data is
broken — the manifest is the answer key, not a seam defect. Because
`snapshot(T)` consumes every event stamped exactly T, coincident events at one
instant are never split across a snapshot boundary.

### The atom selection surface

The atom is the kind — a declared type or an engine kind, each with its one
`records__<kind>` table: a `RecordAtom` names a `kind`, a `MembershipAtom` an
`(owner_kind, property_name)` pair. A kind is table identity — no corrupter can
re-home a row — so an atom's population is exactly its table's rows on the
sole branch, dirt included. Splitting one kind into several outputs is an
author filter on its columns in a shape above the seam, never an atom of its
own.

**Instance restriction is pure row selection.** `record_ids` /
`owner_record_ids`, when given, keep only the fold rows whose (owner) record id
is in the set, read in the fold's own canonical order — never recomputation,
so every surviving value equals its unrestricted value.

**Property/field selection is column projection only** — it narrows
after-images and snapshot columns, never the event row set, so `seq` is
invariant under `properties` / `fields`. This rests on a normative invocation
rule: the seam always invokes the record-event fold over the kind's **full**
tracked + constant property set and the
membership-events fold over the table's **full** element-schema field set, then
applies the caller's projection afterwards. Invoking a fold over a subset would
silently change its row set (record fold) or its ORDER-BY field tail
(membership fold) and therefore `seq`. The effective column set is ordered by
sidecar declaration, whichever selection form named it.

**Identity is projected too.** A record selection's optional `identity` tuple
governs which identity columns the published maps carry — the event `after`
map and the `record_state` snapshot table, coherently, because both are
presentations of the same selected population. `None` resolves to the full
available set — `record_id`, plus `presentation_id` when the kind mints one —
the seam's established absence convention (`None` = the full selectable set),
resolved at open into `ResolvedRecordSelection.identity`
([`selection.py`](../../src/fabulexa_forge/playback/selection.py)).
`record_id` is required in the published set — it is the event key, the
relation spine, and the seam's stated identity — so an empty `identity` is
refused, never read as "none". The admissible surfaces are `record_id` and
`presentation_id`: `record_index` is outside the tier-1 domain, because tier 1
sits below the modes and composes no election relations, so offering a surface
it cannot source would be an empty option — a caller wanting index identity
uses tier 2, which inherits the modes' identity rendering. A selected property
naming an identity surface is refused: identity is projected, never
property-selected. The projection is applied above the composed relation —
never threaded into the fold — so the event row set and `seq` are invariant
under `identity` exactly as under `properties`, and the typed
`PlaybackEvent.record_id` / `.presentation_id` fields are always populated
regardless of it (an unread typed field costs nothing; removing one would
conflate "no surrogate" with "suppressed"). Membership atom selections carry
no projection: their tier-1 payload is the owner's `record_id` only, and no
surrogate reaches them. The seam names the surfaces as string literals rather
than importing the config's `KeySurface` — the layer-direction invariant
(reader + derivations property helpers + stdlib only) is not spent on a shared
type.

A `properties` entry naming a `slice_only` column is refused at open: its
value at T is unknowable, and the contract forbids presenting a `slice_only`
column as an as-of-T value ([`slice-only.md`](slice-only.md)).

### Canonical total order and entry-point-invariant `seq`

The seam owns the canonical total order over all in-scope events:

> `(event_sim_time, event_class, family, source_identity, record_id[, field-value tail])`

`event_class` is one shared integer domain across both families
(`c`=0 < `u`=1 < `d`=2; `join`=0 < `leave`=1); `family` ranks record events
(0) before membership events (1); `source_identity` is compared within one
family only (the kind, or the `(owner_kind, property)` pair). The family rank
keeps the comparison total on every legal tape — a kind name may contain
`__`, so no string-flattening of a membership identity could be collision-free
against a kind. Two intra-instant consequences fall out: an owner's `c`
precedes its coincident `join`, and a `leave` precedes its owner's coincident
`d` (containment drains before the owner deactivates).

`seq` is the event's 1-based position in that order over the **whole in-scope
stream** — a pure function of `(tape, selection)`, never of where the head
entered. A head opened at a lower bound numbers its first event `1 + N`, where
`N` counts in-scope events strictly before the bound in canonical order (a
deterministic count, not a replay). Bounded and unbounded heads agree; `seek`
then iterate matches a full play byte-for-byte from `T + 1` onward.

Within each family this is the order the streaming engine realizes for a
single-content stream (see [`streaming.md`](streaming.md) § Cross-source merge
and global `seq`); the cross-family interleave is seam-new. `seq` is
per-selection, exactly as streaming's `seq` is per-config.

### The event stream

`events(start, end)` yields `PlaybackEvent`s lazily in canonical order;
nothing computes until the iterator is pulled. Outstanding lazy answers are
**independently pullable**: pulling one never invalidates another on the same
open emit (each pull runs over its own cursor on the caller's connection), so
`seek`'s two halves interleave freely and two heads over one emit do not
contend. Event content is exactly the shipped fold semantics — `c`/`u`/`d`
per row-state-events, `join`/`leave` per membership-events
([`derivations.md`](derivations.md)); after-image keys are the column-order
producers' names verbatim, the record `after` map carrying one entry per
published identity surface (the selection's `identity` — § The atom selection
surface) in sidecar column order ahead of the selected `prop__<p>` entries;
every value is codec `VARCHAR` or `None`. `ts`
renders per the anchor exactly as streaming renders it — offset-bearing
ISO-8601 with the same microsecond-truncation rule, or the raw
`event_sim_time` int when no anchor resolves; never a naive local timestamp,
never `now()`.

### Snapshot

`snapshot(T)` returns a lazy `PlaybackSnapshot`; each table materializes on
first access as a `pyarrow.Table`, typed even at zero rows. Record-state tables
are the state-at fold at horizon `T + 1`, membership-containment tables the
membership-state-at fold at the same horizon, each restricted to the
selection's population. A record created after T is absent, not
present-with-nulls; a zero-width membership interval (`joined = left`) contains
no T. **Wallclock siblings**: when the anchor resolves, each raw-ns lifecycle
column gains a `<name>_ts` sibling through the tier-1 rule; the raw ns columns
are always present and ordering always keys on them. **Column order is
contract**: the composed fold's canonical relation verbatim (properties/fields
in sidecar declaration order), then the `_ts` siblings in their raw columns'
order. A `record_state` table carries one identity column per published
surface (the selection's `identity` — § The atom selection surface); an
unpublished identity column is absent, the surviving columns keeping the
canonical relation's order. Presentation-property and identity columns beyond
`presentation_id` / `record_id` appear in no tier-1 answer.

### Shaped window (tier 2)

`window(T1, T2, tables=S)` returns one relation per **selected** output table
the shape declares, each tagged with its **delivery class** (`snapshot` /
`upsert` / `append`) so a caller lands it correctly. Classes are static per
declaration and knowable at open through `tables()` — never a refusal — so a
caller provisions sinks before the first ask. For a dimensional shape the
answer is the incremental driver's horizon compile, run through the same
`build_query_specs` call ([`incremental.md`](incremental.md) § Horizon
windowing): per table, `state(T2 − 1)` whole for a `snapshot` declaration, else
its delta against `state(T1 − 1)` reconciled by the declared key — so
`window(T1, T2)` and `state(T2 − 1)` agree on every `snapshot` table, and
successive `window()` deltas reconcile to `state()` at every horizon (the
consistency algebra, extended to tier 2). For a source shape the answer is the
mode's own horizon compile ([`source.md`](source.md) § Incremental
composition): `state` and `junction` tables `snapshot`, the event log `append`
(the events in `[T1, T2)`, the end horizon's log narrowed to the window).

**Static completeness at open.** Every rule that is a pure function of the
declaration and the sidecar — the dimensional key rule `KeyColumnsStable` and
the reserved table-name rule ([`dimensional.md`](dimensional.md) § Validation
Rules), the source mode's plan rules — runs at `open_shaped_playback` as part
of the mode's always-on validation. A shape that opens has no static reason any
table cannot be windowed: `tables()` carries the complete windowability surface
(the delivery class), and no `window()` ask raises a rule the one-shot export
of the same config would not. The only ask-time refusals are a dimensional shape's
data guards (`WindowKeyDuplicate` over an `upsert` table's end-horizon relation,
`ElectedKeyDuplicate` on a guarded fk edge or a reached dim) and the selection gates
below. A source shape has no data-level refusal: its `window()` runs the windowed
source compile's elected-key check, which reports a corrupted elected key by the
`elected-key-duplicate` notice and answers ([`source.md`](source.md) § Identity and
key election).

**Supplement tables.** A dimensional shape's table set includes its supplements
([`supplements.md`](supplements.md)): `open_shaped_playback` binds the
loader-resolved set beside the config (empty for a source shape, whose config
cannot declare any), `tables()` reports each with class `snapshot` after the
declared tables in declaration order, and each is a legal member of the
per-ask `tables` selection — the three gates range over the union of declared
and supplement names. Static completeness holds for supplements outright: every
supplement gate (the reserved-name gate, the `TIMESTAMPTZ` anchor rule, the
cell probe) is a pure function of the declaration, the resolved rows, and the
anchor, touches no emit table, and runs at open through
`compile_supplement_specs`; open still reads no emit data, and no supplement
ask ever refuses. A supplement's answer is horizon-invariant and never depends
on the selection, so projection invariance holds for it trivially.

**The calendar table.** With `date_dimension` declared, a dimensional shape's
table set also carries the generated `dim_date`
([`date-dimension.md`](date-dimension.md)): `tables()` reports it with class
`snapshot` after the declared tables and before the supplements, and it is a
legal member of the `tables` selection. Its compile reads no emit table, so a
selection naming no declared table materializes it without opening a horizon
or a truncated tape, and its answer is identical at every `T` and every
window. The range guard is data-dependent and so runs per ask, over the ask's
materialized tables, after the selection gates and `WindowKeyDuplicate` and
before the ask returns; a violation raises `DateRefOutOfRange` from the ask —
the one way a `date_ref`-bearing ask refuses after open.

**Table selection.** `tables` is any non-empty collection of the names
`tables()` reports (a singleton included), or `None` for the whole shape. Set
semantics: a repeated name selects its table once; the answer is the selected
tables in `tables()` order whatever the ask's order. Selection is a
**projection over the whole-shape compile, never a config rewrite**: every
declaration still resolves against the full config (fk targets, the election),
while per-table compile, per-table data guards, plan
notices, and materialization run for the selected tables only
([`incremental.md`](incremental.md) § Horizon windowing — the compile over a
selection). The head is stateless — bounds, grouping, and position are the
caller's; the seam defines no table groupings.

Three gates run after the bounds gate and before any compile, each
sidecar-only and each a `PlaybackError`: a bare `str` (a `str` is a
`Collection[str]` of its characters, so it is refused before any name is
read); an empty collection (an ask that names nothing is a caller error, not
an empty answer); a name `tables()` does not report (the message names every
unknown name, sorted, and the declared names in `tables()` order). Messages
and order: [`shaped.py`](../../src/fabulexa_forge/playback/shaped.py)
`_resolve_selection`; examples:
[`tests/playback/test_shaped_selection.py`](../../tests/playback/test_shaped_selection.py).

**An ask is atomic.** One call returns every selected table or raises: a data
guard failing on any selected table — or on a dim a selected table's guarded
edge reaches — refuses the whole ask, naming the offending table, and no
sibling in that ask is delivered. Isolation is the caller's, by asking
separately: two tables asked together share one fate; asked in two calls, a
key duplicate on one refuses that one alone. An unselected table's own gates
never affect a selected table. The one way an unselected table's name appears
in a selected ask's refusal is the dim-side leg guard: a selected table's fk
edge reaches a dim whose declared `key` projects the edge's resolved surface
and whose population surface fails uniqueness; the ask refuses with the
engine's label (`"<dim> (dim-side leg)"`). That is the selected edge's guard —
a fact of the tape, the edge, and the reached dim's declaration — so the dim
need not be selected for it to run, and selecting the dim alone does not run
it (a dim no selected edge reaches is not guarded, exactly as in the full
export).

**Horizons per ask.** For a dimensional shape, a selection is
**delta-bearing** when some selected table's class is `upsert` or `append`;
otherwise it is **delta-free**. The whole shape is delta-bearing exactly when
some declared table is. A delta-bearing dimensional `window()` opens the tape
at both horizons (`T2 − 1` and `T1 − 1`); a delta-free one opens the end
horizon only — no compile, guard, or notice at the start horizon. A source
`window()` opens the end horizon only, whatever it selects: its event log is
the end horizon's log narrowed to the window ([`source.md`](source.md)
§ Incremental composition). The answer never depends on which case applies: a
`snapshot` table's relation is its end-horizon compile in every case.
`state(T, tables=S)` opens one horizon in either mode: the mode's full-export
compile over the truncated tape, the selected specs materialized. The cost of
an ask is therefore a per-ask floor (one horizon opened per delta-free or
source ask, two per delta-bearing dimensional one; for a source shape one
whole-config plan build) plus a per-selected-table marginal, never a
sibling's.
A selection naming no dimensional table — supplements and the calendar only — opens no horizon,
runs no dimensional compile, and emits no plan notices: the horizon economy at
its floor. A mixed selection compiles the dimensional part as above and appends
the selected supplements in declaration order.

### Shaped state (tier 2): the truncated tape

`state(T)` returns the shape's tables **as if the emit's slice ended at T** —
realized literally, not per class: the mode's full-export compile runs over the
**truncated tape**, the derivations-owned presentation of the emit sliced at T
(see [`derivations.md`](derivations.md) § The truncated-tape surface).
Delivery is `snapshot` on every table, a dimensional shape's supplement and
calendar tables included — identical at every `T`. Because the compile is the shipped
full-export compile, as-of-T correctness is by construction — no per-class
rules: type-1 dims read as-of-T values, SCD-2's `LEAD` over truncated `history`
yields change points ≤ T, records-grain facts reconstruct as of T, source's
state tables read the truncated records spine (current-at-T), and its event
log's folds range over exactly the events ≤ T.

**The compile indirection.** A `base_relations: Mapping[str, str]` mapping —
physical base-table name to a replacing relation — redirects a compiled
query's base reads. It has two equivalent realizations, one per mode shape:
dimensional's pure compile surface carries it as an additive, time-agnostic
parameter (`base_relations: Mapping[str, str] | None`, required, no default;
`None` compiles byte-identical to a full export; the full-export caller passes
`None` and the windowed compile passes each horizon's tape mapping); source's
compile carries no such parameter —
the seam applies the mapping itself, post-compile, as a pure SQL rewrite over
the engine's plain specs (`apply_base_relations` in
[`exporters/base_relations.py`](../../src/fabulexa_forge/exporters/base_relations.py),
composed by `playback/shaped.py`). Tier-2 `state` opens the truncated tape (`open_truncated_tape`,
[`derivations.md`](derivations.md) § The truncated-tape surface — one mapping
entry per base table the sidecar declares, since fk-hop target spines and
lookup reads must resolve truncated too) and runs the compile against the
truncated emit view (`Emit.with_sidecar`) so every faithful builder enumerates
exactly the columns the replacing relations carry; the mode never sees a
horizon.

**Realization: name shadowing** — a normative algorithm an independent
reimplementation must honor. The mapping wraps the compiled query in one CTE
per mapped name (`WITH history AS (<replacing SELECT>), ... SELECT * FROM
(<compiled query>)`), a wrap because a compiled query may open with its own
`WITH`. Two binding rules make it correct under DuckDB's binder:

1. **A replacing relation's every base-table read binds physical.** Each
   replacing SELECT schema-qualifies every base table it reads
   (`main.<table>`) — the self-read because a bare unqualified self-read is a
   circular CTE reference under DuckDB's binder, and every cross-read because
   unqualified it would bind the *sibling CTE*, turning a kind-reference cycle
   in the emit (contract-legal: `person.prop__employer → company`,
   `company.prop__owner → person`) into a circular CTE graph the binder
   refuses. Qualification is value-identical: a replacing SELECT's read
   inlines its own truncation predicate (`sim_time ≤ T`,
   `created_sim_time ≤ T`) and touches only columns verbatim under
   truncation, so the physical read equals the truncated presentation. With
   no CTE-to-CTE edge at all, cycles are impossible for any kind graph. Tests
   pin both the self-read and the cross-read so an engine upgrade cannot
   silently rebind either.
2. **The mode's reads shadow totally.** Base tables are always read as
   unqualified quoted identifiers (`FROM "history"`) — schema-qualification is
   barred — and no internal CTE alias may equal a physical base-table name (the
   underscore-prefixed alias convention, load-bearing here).

**One consistent truncated world.** Wherever a truncated relation's recipe
reads a base table other than the one it presents, the read carries
truncated-world semantics — its result equals a read of that table's truncated
presentation, never the physical table. This is load-bearing for the
`ref_index__<name>` re-derivation: the physical spine would mint an index from
a record created after T (future base state and a dangling index in the
delivered dataset), so a reconstructed reference resolving to no truncated
spine row re-derives `ref_index__` as `NULL` beside the verbatim reference — a
faithful break of the physical pair-agreement where the manifest is the answer
key.

**The recorded trail.** The physical `last_mutation_sim_time` advances on every
content event and the contract binds it only as a high-water mark, so a
`slice_only` write may advance it without leaving history. The truncated records
relation therefore presents it as the **recorded trail** —
`greatest(created_sim_time, the latest tracked history instant ≤ T,
deactivated_at when ≤ T)`, the last *recorded* content change, computable at
every T ([`derivations.md`](derivations.md) § The recorded-trail derivation).
Membership activity is deliberately not a component: a membership interval is
its own fact on its own tables. The trail never exceeds the physical value, and
falls short of it exactly through writes `history` does not record — at the
supported format, writes to `slice_only` columns (`entered__<L>` by default).
Every shipped value channel that reads `last_mutation_sim_time` — the source
`updated_at` default, a dimensional records-grain source, a records-grain
`ordinal.order_by` — works over the presented column, honest at T. Source's
`updated_at` renders the trail in its full export too, so the two agree by
construction; a dimensional lmst-sourced column's full export reads the physical
value, so there they agree exactly when the producer holds the trail on the
record (the **recorded-trail condition**).

**The bridging theorem.** Truncation at the slice bound is the identity
presentation of the tape, so `state(T_slice)` is value-identical to the shape's
full export for every shape that opens — an lmst-sourced value under the
recorded-trail condition (the only possible direction of divergence). This is
what makes `base` mode a thin renderer over shaped state and defines the
incremental driver's re-seam bar.

### Permissive playback

The seam validates nothing beyond what the reader gates plus its own
selection-resolvability checks; semantic conformance (C6/C7/C9–C12) is never
re-checked and defects flow through faithfully — which is what makes corrupted
tapes play identically to intact ones (the learning environment's answer keys
and record/replay stand on it). Totality is the sharpened form: every fold and
every seam operation is a **total** function of structurally-conformant input,
and of a bundle carrying a declared structural break (a C3 or C12 break from a
`schema_drift` column act) — the folds read the sidecar's column lists, never the
contract's, so a renamed, dropped or retyped column is read as the sidecar declares
it — and no inner join, filter, or cast may drop or error on a row a defect
made weird. A playback selection naming a column a marked bundle lacks is the one
open case (§ Forward constraints). A tier-2 `state` tracked value whose corrupted history text does
not parse reconstructs `NULL` via `TRY_CAST` (a cast never errors). The same
posture governs published identity: the seam runs no publication gate — the
uniqueness guard is a data check permissive totality forbids (a `mutate_cells`
defect on `presentation_id` must play at the layer built to play it, and the
export's escape — export without election — does not exist where there is no
election to drop), and a static publication gate would require tier 1 to
reach up into the election, which the layer direction forbids
([`key-election.md`](key-election.md) § Identity publication). A published
surface at the seam is the column verbatim, defects included — on a corrupted
tape the colliding surrogate is the deliverable the answer key scores against,
which is also why the absent-`identity` default is the full available set: a
default that suppressed the surrogate would hide the corrupter's own output
from the environment built to teach from it. The seam shows what the tape
holds; the caller narrows. Behavioral
cases per injected defect are exercised in
[`tests/playback/`](../../tests/playback/).

### Edge and error semantics

`events(T, T)` is an empty iterator; `events(start > end)`, a negative bound,
or a negative `at_sim_time` raises `PlaybackError` (a caller-contract
violation, never a data condition). `at_sim_time` beyond the slice bound yields
final state / exhaustion — total, no range check. An empty population yields
zero events and zero-row typed tables (declared atoms always answer).
Selection-resolvability failure raises `PlaybackError` at open, before any data
read; a source shape with `anchor=None` raises at `open_shaped_playback`; a
tier-2 table selection that is a bare `str`, empty, or names an undeclared
table raises `PlaybackError` before any compile; a dimensional shape's data
guards (`WindowKeyDuplicate` / `ElectedKeyDuplicate`) raise on the ask whose
selection runs them and refuse that ask whole, while a source shape's elected-key
check notices and answers; `window(T, T)` (the empty tape
at both horizons for `T = 0`) answers empty deltas and whole snapshots. Upstream guard/reader
errors (`ExportError`, `TableNotFoundError`, the version gate) pass through
untouched.

## Invariants

1. **Pull-only.** No operation performs I/O until an answer is pulled;
   `open_*` reads the sidecar only (the stream head is the one declared,
   scoped divergence: its open runs streaming's eager pass, whose selection
   resolution reads the records spine — a bounded scope check, never a
   replay; [`stream-playback.md`](stream-playback.md) § Open-time behavior
   and errors). No clock, sleep, sink, or session exists at
   the seam. Outstanding lazy answers are independently pullable.
2. **Deterministic.** Same tape + selection + anchor + ask arguments + code
   version → identical events, `seq`, and tables. Corrupted tapes included.
3. **Entry-point-invariant `seq`.** `seq` is a pure function of
   `(tape, selection)`; bounded and unbounded heads agree.
4. **One event-time line, across both tiers.** On a temporally-intact tape the
   tier-1 consistency algebra holds for every `(selection, T1, T2)`; tier-2
   agreement is exact at every horizon for both shapes (a `snapshot` table is
   `state(T2 − 1)`; successive `upsert` / `append` deltas reconciled equal
   `state()`). A shaped
   event-log table over `[T1, T2)` and a tier-1 `events(T1, T2)` pull carry
   the same change set.
5. **Faithful reshaping + temporal honesty, per answer.** Every delivered value
   traces to a base value or a declared recoding; no value derives from base
   state later than the answer's time key, with one stated exception —
   `temporal_class: constant` sources. A `slice_only` source
   appears in no answer of either tier; `last_mutation_sim_time` appears under
   its own name in no answer of either tier (never selectable at tier 1, a
   reserved output name at tier 2 — see [`source.md`](source.md) /
   [`dimensional.md`](dimensional.md)) while its value flows under presentation
   names, presented as the recorded trail in a `state` answer.
6. **Permissive totality.** Every operation is total over
   structurally-conformant input and over a declared C3 or C12 break, the folds
   reading the sidecar's column lists; defects flow through verbatim.
7. **Rendered-instant agreement.** One absolute instant renders byte-identically
   wherever it appears — event `ts`, snapshot `_ts` — under one resolved anchor
   (a tier-1 guarantee); tier-2 values keep their mode's shipped full-export
   rendering, a different representation of the same instant.
8. **Layer direction.** As § Boundary; the chain is acyclic, no mode's
   compile/render surface imports a tier, and the streaming delivery driver
   is the one sanctioned mode-side consumer of the seam.
9. **Bridging (a theorem, not a stipulation).** `state(T_slice)` equals the
   shape's full export for every shape that opens, so the seam is provably
   sufficient to rewrite the shipped verbs on.
10. **Projection invariance (tier 2).** For every shape, bounds, and selection
    `S`, and every `t ∈ S`: the `ShapedTable` for `t` under `window(T1, T2,
    tables=S)` equals the `ShapedTable` for `t` under `window(T1, T2)`,
    row-for-row and byte-for-byte; likewise for `state`. A consumer that
    records asks grouped one way may replay them grouped another way and see
    the same data. Exact because every table's compiled SQL is self-contained
    (it reads base tables through the horizon's truncated relations, never a
    sibling's output) and the only cross-table coupling is declaration-level,
    satisfied by the full config being present rather than by the dim being in
    the ask.
11. **Guard locality (tier 2).** The outcome of every ask-time gate is a
    function of the gated table's declaration, its reached dims' declarations,
    the bounds, and the tape — never of which siblings share the ask. Whether
    a table is *delivered* is the ask's outcome — the conjunction of the gates
    the selection runs — so grouping never changes a gate's verdict, only
    which verdicts one call collects.
12. **Static completeness at open (tier 2).** After `open_shaped_playback`,
    `tables()` carries everything about windowability that is knowable without
    data, and every table that opens windows. No `window()` ask raises a rule
    the one-shot export of the same config would not; the only ask-time
    refusals are the data guards and the selection gates.
13. **Horizon economy (tier 2).** A dimensional `window()` ask opens the start
    horizon if and only if it delivers a delta; a source ask never opens it.
    Skipping it is verdict-preserving, not
    merely answer-preserving: every start-horizon guard's verdict is implied
    by the end horizon's ([`incremental.md`](incremental.md) § Horizon
    windowing — horizon economy).
14. **Inherited.** Version-gated input, sidecar-driven schema discovery,
    single-branch guard, no producer dependency.

## Validation Rules

No config models — the seam is a Python library surface. All checks are
open-time or ask-time business rules over plain typed values, each raising
`PlaybackError`; the rule set (selection resolvability, uniqueness,
slice-only refusal, bound validity, and the identity-projection rules — a
given `identity` non-empty and duplicate-free, every member a tier-1 surface
(`record_id` / `presentation_id`), `record_id` a member, `presentation_id`
published only on a kind that mints one, and no selected property naming an
identity surface) is enforced in
[`head.py`](../../src/fabulexa_forge/playback/head.py) and
[`shaped.py`](../../src/fabulexa_forge/playback/shaped.py). Tier-2 additionally
runs the mode's own full config validation at open (passed through as
`ExportError`), the source-shape anchor requirement at open, and the three
table-selection gates on every `window` / `state` ask — a bare `str`, an empty
collection, an undeclared name (§ Shaped window). Every static rule of the
mode runs at open; the data guards keep their `ExportError` identities and run
on the ask whose selection reaches them. Unknown record ids are deliberately
not a rule — an id filter is a predicate, and a corrupted tape may have deleted
any id.

## Rationale

- **A seam, not a second door.** Every playback answer already lived welded
  inside a verb-specific engine (streaming, the incremental driver, source
  snapshot) and was unreachable as a library call. Exposing them once, as data
  and statelessly, is what lets a caller above forge get "exactly what changed
  in `[T1, T2)` for these atoms" without assembling an `ExportConfig`, a cursor
  file, and a writer directory. A seam that spoke only events and state would
  leave the shaped compositions (a star-schema drip, a source system as of T)
  needing a reimplementation of forge's reshaping — hence two tiers.
- **Pull-only, no timing.** Timing authority cannot exist at the seam by
  construction, because pacing, cadence boundaries, cursors, and sessions are
  caller concerns (the boundary razor). This keeps the seam a pure function and
  makes the consistency algebra worth stating.
- **`last_mutation_sim_time` is sim-internal bookkeeping.** It is read freely
  and delivered under its own name never — a high-water mark the contract binds
  in one direction, not a data-domain value. The reserved-output-name posture
  and the recorded-trail presentation follow from that one fact.
- **Truncation over per-class reconstruction.** Realizing `state(T)` as the
  full-export compile over a truncated tape makes as-of-T correctness a
  property of the data, not of per-class reassembly rules that would drift from
  the full-export path.
- **Identity projection reaches the published maps, not the typed fields.**
  Projection control exists where publishing costs something — where a row
  leaves as an untyped map (the event `after` map, the `record_state` table)
  for a consumer who did not declare a schema and would otherwise serialize a
  second identity onward with no way to say otherwise. A typed field costs an
  unread consumer nothing, so `PlaybackEvent.record_id` / `.presentation_id`
  stay always-populated; projection governs the `after` map, never the typed
  fields.
- **Table selection over lazy tables.** A lazy `ShapedTable` would remove
  materialization only; the compile's per-table data guards run at every
  horizon opened regardless and dominate a whole-shape ask's cost. Selection
  scopes every per-table term — compile, guards, notices, materialization —
  and keeps the tier-2 answer a value rather than a handle bound to the head's
  connection.
- **Selection over per-table sub-heads.** A `head.table(name)` object would be
  a stateless wrapper over the same compile that loses the ability to batch
  tables sharing bounds into one ask. A set-valued, caller-defined selection
  makes per-table bounds unconditional (any table can be asked alone) while
  letting tables that share bounds amortize the per-ask floor. The seam
  defines no groupings — a fixed grouping is a scheduling concept, which is
  the consumer's.
- **Projection, not config rewrite.** Narrowing the config per ask would
  change semantics (an fk target must be declared) and re-run whole-config
  validation per ask. Projecting over the whole-shape compile keeps
  declaration resolution exactly as the full export sees it.
- **Ask-scoped, atomic guards.** Scoping data guards to the selection is what
  makes independently-asked tables independent — one table's key duplicate
  refuses that table's ask and no other — and is exact because every guard is
  per table or per reached dim. An ask is atomic rather than partial because
  a partial answer would need a per-table error channel on a value-returning
  call, and grouping is already the caller's choice: a caller that wants
  isolation asks alone. The trade: a defect on an unasked table is discovered
  when that table is asked, not before.
- **A delta-free ask opens one horizon.** The start horizon exists to subtract
  from; a `snapshot` table subtracts nothing. Opening it anyway costs a whole
  compile to produce a relation the compile discards, guards whose verdicts the end horizon implies, and a duplicate
  notice emission. The rule is decided at the selection, not per table, so an
  ask mixing a `snapshot` table with a delta table opens both horizons and
  answers the `snapshot` table from the end — projection invariance is
  untouched either way.
- **Source selection reaches the specs and the horizon, never the plan.** The
  source plan reads no rows and is whole-config by construction (junctions and
  the event log span tables). Threading a selection into the plan would change what it validates;
  the selection reaches the source engine only to choose which specs come back.
- **An empty selection refuses.** An ask that names nothing is far more likely
  a caller bug than intent; an empty answer would hide it.

## Forward constraints

- **Playback over a marked bundle.** On a marked bundle
  ([`corrupters.md`](corrupters.md) § The marked bundle), a playback selection naming a
  column the bundle lacks must follow the corrupted-bundle rule: the column is omitted
  from what playback returns, matches nothing in a predicate, and raises one
  `column-absent-from-corrupted-bundle` [notice](notices.md), never an error. Shaped
  playback (through dimensional validation) and the stream head and seek (through the
  streaming eager pass) follow it already, through shared code; playback's own
  selections do not. Retires with the playback port.
- **Playback's order among a record's copies.** Playback reads the row-state-events
  fold in its own order, which ties a duplicated record's copies
  ([`derivations.md`](derivations.md) § The row-state-events derivation). Its event
  order must be total on a conflicting copy, as streaming's repeat tail and source's
  row ordinal make theirs; and if playback pairs a record's consecutive events (a
  change payload), it partitions by the row ordinal (`with_row_ordinal=True`), as
  source's event log does. Retires with the playback port.
- **Positional atom selections in the playback tests.**
  [`tests/playback/test_events.py`](../../tests/playback/test_events.py) and
  [`tests/playback/test_snapshot.py`](../../tests/playback/test_snapshot.py)
  build `RecordAtomSelection` / `MembershipAtomSelection` positionally; the
  playback port rewrites them to build selections by field name. Retires with
  the playback port.
- **Playback receives the any-kind pair from both folds.** The record-state table
  is the state-at relation, so it carries `ref_kind__<name>` after an any-kind
  `prop__<name>`; the event after-image keeps selected `prop__` columns only, so it
  carries the id — split from a tracked `<kind>:<id>` value — without its kind
  ([`derivations.md`](derivations.md) § The state-at derivation). How playback
  presents the pair, and whether its after-image gains the kind, is the playback
  port's decision. So is whether shaped `state(T)` over a source shape runs the
  elected-key check: it compiles through the connection-free compile and rewrites
  its relations afterwards, so it runs none, while `window()` runs it through
  the windowed compile. Retires with the playback port.
- **`snapshot` ignores `record_ids`.** The instance axis (§ The atom selection
  surface) reaches the event stream only: `snapshot(T)` composes state-at and
  membership-state-at over the whole kind or table, never narrowing by a record
  atom's `record_ids` or a membership atom's `owner_record_ids`
  ([`playback/snapshot.py`](../../src/fabulexa_forge/playback/snapshot.py)). Under an
  instance restriction a `PlaybackPosition` therefore pairs a snapshot of every
  record with an event tail of the selected ones. The playback port applies the
  instance axis to both snapshot tables, as pure row selection on the (owner) record
  id, so the two halves of the consistency algebra select the same instances.
  Retires with the playback port.
- **Playback composes a membership table name.** Playback's selection
  ([`playback/selection.py`](../../src/fabulexa_forge/playback/selection.py)) builds
  `membership__<owner>__<property>`, where every other ported surface finds the table
  through the reader's locator (`Sidecar.membership_table`, [`reader.md`](reader.md)
  § Faithful-read SQL builders). The playback port moves it onto the locator.
  Retires with the playback port.
- **The point-in-time reconstruction tests run on emits without creation seeds.** The
  emits of
  [`test_state_at.py`](../../tests/derivations/test_state_at.py),
  [`test_state_at_end.py`](../../tests/derivations/test_state_at_end.py),
  [`test_truncated_records.py`](../../tests/derivations/test_truncated_records.py) and
  [`tests/exporters/dimensional/test_windowing.py`](../../tests/exporters/dimensional/test_windowing.py),
  built on the declaration fixture builder, carry no creation seeds, so they fail
  conformance; the tests pass because the reconstructions'
  answers on untied rows do not depend on the seeds. The playback port, the next to
  change these readers,
  rebuilds them on conformant emits, seeds written as scenario data. Retires with the
  playback port.

## Boundaries

- **Pacing, cadence, cursors, sinks, and sessions are above the seam.** Tier 2
  speaks raw-ns bounds only; computing *which* bounds (civil-calendar math, a
  live wallclock cadence) is the caller's job — the incremental driver today,
  loom's timeline later.
- **Named atom groups are deferred.** The seam speaks atoms; a named-group
  vocabulary resolves to a set of atoms before the seam sees it, so it can be
  added above the selection surface later without changing any seam contract.
- **Tier 2 carries no identity grammar of its own.** Shaped playback compiles
  a declared target shape through the modes and inherits their identity
  rendering (the `keys` election, per-mode render rules); a second grammar at
  that tier would duplicate the modes'.
- **The seam owns one verb.** `fabulexa-forge stream` is delivered over the
  stream head and render surface
  ([`stream-playback.md`](stream-playback.md) § The delivery driver); the
  incremental driver and tier-2 `window()` share one dimensional compile
  (`build_query_specs` with a window) while the driver keeps its cadence,
  cursor, and writer mechanics above the seam.
- **No per-table position.** The seam holds no cursor, edge, last-flush, or
  cache per table; the caller owns all of it. Grouping tables that share
  bounds into one ask is the caller's optimization, never a seam requirement.
- **No horizon memoization.** Materializing the truncated tape once per
  horizon and sharing it across asks would add connection state at the head;
  the seam opens the tape per ask.
- **No selection on tier 1 or the stream head.** Tier 1 selects atoms; the
  stream head's per-topic independence is a client-side partition of one
  merged feed by design.
- **No config surface for selection.** Table selection is an ask argument;
  YAML never declares which tables a consumer may select.
- **Trunk-only.** The seam composes `require_single_branch` and is
  single-branch; multi-branch playback is Stage 5.

## Related

| Document | Why |
|---|---|
| [`derivations.md`](derivations.md) | The folds the seam composes, plus the membership-state-at, end-of-tape, and truncated-tape residents it owns |
| [`source.md`](source.md) · [`dimensional.md`](dimensional.md) | The modes tier 2 compiles; the `base_relations` compile parameter and the `last_mutation_sim_time` reserved-output-name posture |
| [`incremental.md`](incremental.md) | The horizon compile and delivery classes tier-2 `window` shares with the driver, the compile over a selection, and the horizon economy |
| [`streaming.md`](streaming.md) | The canonical order and `seq` a single-content stream conforms to |
| [`stream-playback.md`](stream-playback.md) | The stream-shaped head and per-event render surface — bounds, seek (snapshot-then-stream), the `r` op, and the seam's one byte-producing contract |
| [`key-election.md`](key-election.md) | The identity-publication layer split (§ Identity publication) — why the seam projects published identity but never gates it |
| [`slice-only.md`](slice-only.md) | The `slice_only` policy the seam inherits at selection and at open |
| [`supplements.md`](supplements.md) | The supplement tables a dimensional shape carries — in the table set and the selection domain, every gate at open |
| [`date-dimension.md`](date-dimension.md) | The generated calendar a dimensional shape carries — in the table set and the selection domain; the per-ask range guard |
| [`anchor.md`](anchor.md) | The `EffectiveAnchor` both tiers render wallclock through |
| [`temporal-elections.md`](temporal-elections.md) | The election vocabulary tier 2 renders by reusing the modes' own compile and validation surfaces directly |
