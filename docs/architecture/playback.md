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
T) is how shaped `state` is realized. The seam is loom's only dependency on
forge; what loom meets on the current surface is collected in
[`migrations/loom-base-format-15.md`](../migrations/loom-base-format-15.md), and what
the move to base format 19 adds beside it in
[`migrations/loom-base-format-19.md`](../migrations/loom-base-format-19.md), and what
a seek, a shaped ask and nhs's journey table show under lifecycle selection in
[`migrations/lifecycle-selection.md`](../migrations/lifecycle-selection.md).

**Source:** [`playback/`](../../src/fabulexa_forge/playback/),
[`tests/playback/`](../../tests/playback/). Public API:
[`playback/__init__.py`](../../src/fabulexa_forge/playback/__init__.py) — the
heads and their types, plus re-exports of what reaching a head needs
(`open_emit` / `Emit`, `load_export_config` / `load_stream_config`,
`resolve_effective_anchor` / `EffectiveAnchor`, `StreamEvent`, and the notice
channel's `Notice` / `NoticeSink`), so a downstream imports
`fabulexa_forge.playback` alone. The package ships a `py.typed` marker.

## Boundary

Two tiers with different layer heights under one package:

- **Tier 1 (primitive)** — `open_playback` / `Playback` / `PlaybackEvent` /
  `PlaybackSnapshot` / `PlaybackPosition`. Imports the reader, the derivations
  layer, the anchor surface, `errors`, and the mode-neutral notice channel
  (`fabulexa_forge.notices`, [`notices.md`](notices.md)). It never imports
  `exporters.*` or `config`.
- **Tier 2 (shaped)** — `open_shaped_playback` / `ShapedPlayback` /
  `ShapedTable`. Imports `config` (the shape envelope), the modes' pure
  compile surfaces (a dimensional shape's is `Warehouse`,
  [`dimensional.md`](dimensional.md) § Surface, which opens the truncated tape
  for `state(T)`), the notice channel ([`notices.md`](notices.md)), and the
  reader's `Emit`. It sits above the modes. Its stream-shaped sibling —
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
and a required `NoticeSink` (both tiers). A shaped head also reads, once at open,
the supplement files its config declares (§ Shaped window). **Outputs.** Lazy `PlaybackEvent`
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
permissive totality, and determinism. Both tiers' `open` pin the zone of the anchor they
are given on the emit, as the export driver does
([`reader.md`](reader.md) § The session-zone pin), so a zoned property prints in it in
tier-1 events and snapshots too, and a replay equals its snapshot; with `anchor=None` the
session stays in UTC. In tier 2, because `state` and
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
`d` deactivates, an `r` replaces the values of its records row — its own copy on
a duplicated record — and keeps its lifecycle, a `join` adds a containment row, a
`leave` removes the row matching `(record_id, join_index)` — the membership row's
key, exact even when one owner holds two equal rows at once). A snapshot at T, a
window ending at `T + 1`, and a stream advanced through T agree exactly, under
every instance restriction (§ Snapshot).

The algebra is **conditional**. It holds on every tape whose defect manifest
declares none of these four conditions; on a tape that declares one, replay and
snapshot disagree on exactly the rows the condition reaches, and the manifest is
the answer key, not a seam defect:

| Condition | Why replay and snapshot differ | Declared by |
|---|---|---|
| An inverted interval (`distort_intervals` `left_before_join`) | the leave replays before its join | the defect's impact `C10` |
| A duplicated record or membership row (`duplicate_rows`) | ⊕ keys state on `record_id` / `(record_id, join_index)`, so a repeated key has no single state | the duplicate's defect |
| A `history` row stamped after `slice_at` (`shift_sim_time` `offset` past the tape's end) | the event replays past the tape's end; no snapshot absorbs it (§ Snapshot) | a `shifted_event_time` defect whose post-corruption `sim_time` exceeds `slice_at` |
| A history-tracked column retyped by `schema_drift` | the snapshot renders the retyped cell, the events the `history` text (`'1.0'` against `'1'`), and the typed reconciliation finds the two equal as values, so no `r` reconciles them | the column's `column_retype` defect |

Every other defect leaves the algebra holding. A records-cell or `history`
defect makes the bundle's two statements disagree (C6), and a whole-tape play
closes with an `r` at `slice_at` carrying exactly the difference (§ The event
stream), so replay to the end equals the tape's-end snapshot; the rows a student
finds reconciling are the rows on which C6 fails. A same-instant tie replays as
several sub-events whose last equals the snapshot at that instant. `gap` and
`overlap` intervals (impact `none`) leave it holding too. The holding cases and
the first three conditions are tested
(`tests/playback/test_corrupted_tape_consistency.py`); the fourth was found by the
real-emit check (security-logs' packed corrupt run: 27 hosts, finding
`retyped-history-tracked-column-breaks-the-playback-consistency-algebra-with-no-declared-condition`);
which defect shows where in
every mode is [`defect-visibility.md`](defect-visibility.md) § The defect × mode
table. Determinism holds unconditionally. Because `snapshot(T)` consumes every
event stamped exactly T, coincident events at one instant are never split across
a snapshot boundary.

### The atom selection surface

The atom is the kind — a declared type or an engine kind, each with its one
`records__<kind>` table: a `RecordAtom` names a `kind`, a `MembershipAtom` an
`(owner_kind, property_name)` pair. A kind is table identity — no corrupter can
re-home a row — so an atom's population is exactly its table's rows on the
sole branch, dirt included. Splitting one kind into several outputs is an
author's selection (`where`, `state`) in a shape above the seam, never an atom of its
own. Engine kinds (`engine__queue`, `engine__decision`) and their collections
(`engine__queue.waiters`, `engine__pairing.pairs`) are ordinary atoms.

A membership atom's `property_name` is the collection as the sidecar names it —
the membership entry's `property`: an author collection, or an engine-written
one such as `capacity__holders`, `waiters`, `roles__bound` or
`booking__free_list`. The table is the entry
`Sidecar.membership_table(owner_kind, property_name)` returns
([`reader.md`](reader.md) § The sidecar drives all discovery); its name is never
composed, so an owner or property containing `__` resolves exactly. An absent
pair raises `PlaybackError` naming it. The seam aliases nothing: a domain name
for a collection is a shape's or a board's.

The selection dataclasses are frozen and keyword-only. `properties`,
`record_ids`, `fields` and `owner_record_ids` have no defaults — `None` is the
caller's statement, not a forge default (Principle #7); only `identity`
defaults to `None`.

**Instance restriction is pure row selection.** `record_ids` /
`owner_record_ids`, when given, keep only the rows whose (owner) record id
is in the set — in the events, in the `seq` count, and in both snapshot tables —
as an SQL semi-join with the ids bound as one parameter, never spliced into
SQL text. It is never recomputation, so every surviving value equals its
unrestricted value, and `seek(T)`'s two halves select the same instances.
Unknown ids select nothing.

**Property/field selection is column projection only** — it narrows
after-images and snapshot columns, never the event row set, so `seq` is
invariant under `properties` / `fields`. This rests on a normative invocation
rule: the seam always invokes the record-event fold over the kind's **full**
tracked + constant property set and the
membership-events fold over the table's **full** element-schema field set, then
applies the caller's projection afterwards. Invoking a fold over a subset would
silently change its row set (record fold) or its ORDER-BY field tail
(membership fold) and therefore `seq`. The effective column set is ordered by
sidecar declaration, whichever selection form named it. The same holds for
identity: the record fold is invoked with every available identity surface,
so the event row, its order and `seq` never depend on `identity` either.

**The default property set** (`properties=None`) is the kind's full tracked +
constant set in sidecar order. Engine-written properties ride it like author
ones — `state__<L>` and `run__<L>` (a record's lifecycle state and run),
`capacity__units`, `capacity__queue`, `booking__next_opening`, and
`capacity__allocated` where the sidecar declares it tracked — and a named
property may be engine-written, named bare (`state__fulfilment`). `slice_only`
ones are never in it (`entered__<L>`, `capacity__retiring`, the booking constants). The
rule is the sidecar's temporal class, never a list of names. A membership
selection's `fields=None` is the table's full element-schema field set; a
reference field belongs to it only when both its columns
(`member__<f>__kind`, `member__<f>__id`) are declared — one predicate,
`field_resolves`, decides presence for the named fields, for `fields=None` and
for the full set the fold is invoked over, so a half-present pair is never
published and never reaches the fold.

**An any-kind reference is a pair.** Selecting an any-kind `<p>` selects
`prop__<p>` and `ref_kind__<p>` together, in the event `after` map and in
`record_state` alike; `ref_kind__<p>` is never selectable on its own. The values
are the fold's: split from the as-of history value for a tracked reference,
verbatim for a constant one. A fixed reference is one column, the id.
`ref_index__<p>` rides no tier-1 answer — the referenced record's index is its
own `record_index`, one join away.

**Identity is projected too.** A record selection's optional `identity` tuple
governs which identity columns the published maps carry — the event `after`
map and the `record_state` snapshot table, coherently, because both are
presentations of the same selected population. The domain is the records
row's identity surfaces: `record_id`, `presentation_id` (a minting kind only),
`record_index` (dense 0-based creation order per kind), `origin` (the record's
cause: `listed`, `generated…`, `arrives:<stream>`, `made_by:<type>.<step>`,
`engine`) and `origin_number` (its number within that cause; `NULL` for a listed
row or an engine kind named by the engine). Each is a column of the records row
itself, so tier 1 sources it without composing an election. Tier 1 is a player's raw
view of the bundle, not an export, so it keeps `origin` / `origin_number`, which every
export leaves out by default ([`origin-columns.md`](origin-columns.md)). A surface is
available when the kind's `records__<kind>` declares it — every conformant table
declares the last three; a hand-edited bundle may not. `None` resolves to every
available surface — the seam's established absence convention (`None` = the
full selectable set), resolved at open into `ResolvedRecordSelection.identity`
([`selection.py`](../../src/fabulexa_forge/playback/selection.py)). Published
surfaces come in contract column order whatever order the tuple gives.
`record_id` is required in the published set — it is the event key, the
relation spine, and the seam's stated identity — so an empty `identity` is
refused, never read as "none". Identity is never property-selected: a
`properties` entry selects the kind's `prop__<name>` whenever the kind declares
one, identity-surface name or not (the author name grammar admits a property
named `origin`, and tier 1's maps key on column names, so `prop__origin` and
`origin` never collide); only when there is no `prop__<name>` is an
identity-surface name refused, with the remedy to declare it in `identity`. The
projection is applied above the composed relation, so the typed
`PlaybackEvent.record_id` / `.presentation_id` fields are always populated
regardless of it (an unread typed field costs nothing; removing one would
conflate "no surrogate" with "suppressed"). A membership answer carries the
owner's `record_id` and the row's `join_index` — together the membership row's
key, never projected away — and no surrogate. The seam names the surfaces as
string literals rather than importing the config's `KeySurface` — the
layer-direction invariant is not spent on a shared type.

A `properties` entry naming a `slice_only` column is refused at open: its
value at T is unknowable, and the contract forbids presenting a `slice_only`
column as an as-of-T value ([`slice-only.md`](slice-only.md)).

### Over a marked bundle

A corrupted bundle plays as well as it can (owner ruling; [`corrupters.md`](corrupters.md)
§ The marked bundle). On a bundle whose `base.json` carries `forge_corruption`, a name
a tier-1 selection gives that the bundle's table lacks is omitted, and
`open_playback` delivers one `column-absent-from-corrupted-bundle`
[notice](notices.md) for it. On an unmarked bundle the same name raises
`PlaybackError`.

| Site | Absent on a marked bundle | Result | Notice site label |
|---|---|---|---|
| a `RecordAtomSelection.properties` entry | its `prop__<p>` column | omitted from the projection (`omitted from the output`); the remaining named properties apply; with none left, the projection is identity + lifecycle only | `record atom '<kind>' (properties)` |
| a `MembershipAtomSelection.fields` entry | every column of the field's shape (a reference field missing either column counts as absent) | omitted whole (`omitted from the output`) | `membership atom '<owner>.<property>' (fields)` |
| a property named like an identity surface, with no `prop__<name>` | the `prop__<name>` column | omitted with the notice, not refused | `record atom '<kind>' (properties)` |
| an `identity` entry, a `kind`, an `(owner_kind, property_name)` pair, a present `slice_only` property | — | strict: `PlaybackError`, as on an unmarked bundle | — |
| `properties=None` / `fields=None` | — | the full set the bundle's own sidecar declares; a renamed column appears under its new name; no notice | — |

- Identity, kinds and tables are strict because no corrupter operation can make
  them absent: no operation removes a table, and identity columns are never
  corruption-selectable, `schema_drift` included. A miss there is a caller's error on
  any bundle. This is the streaming eager pass's site and strictness split.
- The notice names the bundle table (`records__<kind>`, or the located membership
  table) and the name as the selection spells it (bare). Each `(table, column, site)`
  gives one notice, delivered synchronously while the selection resolves — atoms in
  selection order (records, then memberships), names in the order given — before
  `open_playback` returns. A bundle whose `forge_corruption` member is malformed raises
  `SidecarStructureError` at the first absent name.
- The event set and `seq` do not depend on whether the selection names the absent
  column, because the fold reads the bundle's full declared set. Against the clean
  bundle they differ where the bundle differs: a dropped tracked column leaves the
  change scope, so its `u` events are gone, and its orphaned `history` rows are not
  reconstructed — the bundle's own declared break, delivered as it is.

**Where notices go.** `open_playback` takes a required `NoticeSink`
(`Callable[[Notice], None]`), as the shaped and stream heads do. Every tier-1 notice is
a fact of the selection and the sidecar, so all of them come at open; the head keeps no
reference to the sink, and `events`, `snapshot`, `seek` and a position's halves deliver
none. A caller that wants silence passes `lambda _notice: None`; forge ships no named
discarding sink, since a one-line lambda states the choice where it is made.

### Canonical total order and entry-point-invariant `seq`

The seam owns the canonical total order over all in-scope events:

> `(event_sim_time, event_class, family, source_identity, record_id[, field-value tail])`

`event_class` is one shared integer domain across both families
(`c`=0 < `u`=1 < `d`=2 < `r`=3; `join`=0 < `leave`=1); `family` ranks record events
(0) before membership events (1); `source_identity` is compared within one
family only (the kind, or the `(owner_kind, property)` pair). The family rank
keeps the comparison total on every legal tape — a kind name may contain
`__`, so no string-flattening of a membership identity could be collision-free
against a kind. Two intra-instant consequences fall out: an owner's `c`
precedes its coincident `join`, and a `leave` precedes its owner's coincident
`d` (containment drains before the owner deactivates).

Within one atom the key continues:

- **A record atom** orders `(event_sim_time, event_class, record_id)`. When the
  kind's records table repeats a `record_id` on the branch (a corrupted bundle),
  the key continues with `copy_rank`, then the records row's ordinal (the copy
  order below). It ends with the fold's tie ordinal, so the sub-events of a
  same-instant tie play in tie order and each copy's sub-events are contiguous
  ([`derivations.md`](derivations.md) § The row-state-events derivation). On a
  conformant emit no record repeats, no series ties, and the three-column key is
  total.
- **A membership atom** orders by the fold's own key, `(event_sim_time,
  event_class, record_id, join_index, <field tail>)`. With `record_id`,
  `join_index` is the membership row's key, so one owner's same-instant joins come
  in the engine's join order whatever their field values; the field tail orders
  only a corrupted emit's repeated `join_index`.

Across atoms no two events tie on the prefix, because family and source identity
differ.

**The order among a record's copies.** At one `(event_sim_time, event_class)` a
record's copies come in ascending order of their full fold row's after-image —
`presentation_id`, the identity surfaces, then the properties, each as the
after-image renders it (codec `VARCHAR`), `NULLS FIRST`, in fold column order.
That order is computed once per records row, not per event: `copy_rank` is the
`dense_rank()` of a records row among the rows of its `record_id`, over the
columns the fold reads off the row itself — `presentation_id`, the identity
surfaces and the current-value properties (each any-kind one with its
`ref_kind__<p>`) — rendered and ordered the same way ([`derivations.md`](derivations.md)
§ The row-state-events derivation). The two orders are the same: every copy reads
its record's one `history`, so at one instant the copies' tracked values are equal
and cannot decide the comparison, and no corrupter writes an identity column, so
the first column that tells two copies apart is a row-read column, the same at
every instant. A copy that leads at one instant therefore leads at every instant
where both have an event. Copies that tie on every row-read column take one rank
and continue by the records row's ordinal, which numbers a repeated record's rows
over their full content, tracked cells included. Their `c`/`u`/`d` events are
byte-identical, so that order cannot show there; it decides the closing `r`
events, which carry each copy's own tracked cells, so two copies that differ only
in a tracked cell reconcile in one fixed order on every run. The fold is invoked
over the full property set and every identity surface, so the copy order, like
`seq`, never depends on `properties` or `identity`. The repeat is detected once
per atom at its first pull by a one-row count (`count(*) - count(DISTINCT
record_id)` over the kind's records on the branch); only then is the rank built.

| Records rows for one `record_id` | Events | Order among them at one `(event_sim_time, event_class)` |
|---|---|---|
| 1 (conformant) | 1 + U + D | — |
| n identical copies | n·(1 + U + D) | byte-identical events; order invisible |
| n conflicting copies | n·(1 + U + D) | ascending `copy_rank`; the same at every instant both copies share |
| a `d` from each of n copies at one instant | n `d` events | identical (`after` is `None`) |
| copies whose tracked cells disagree with `history` | one closing `r` per disagreeing copy, besides the above | ascending `copy_rank`, then row ordinal |

So a duplicated record's events come n at a time with consecutive `seq`, in the
same order every run, and the manifest (`defects.json`) names the duplicated record.
Each surface that replays copies is deterministic, and none presents copy identity:
the stream head sorts copies by its own projected after-image (it agrees with tier 1
when a stream projects the kind's full property set), and source's event log numbers
them by records-row ordinal (whole records rows by typed value, which can disagree:
a numeric constant sorts `9` before `10` there and `'10'` before `'9'` here, and a
tracked column's records cell counts there among every column, here only after the
row-read columns tie).
The relative order of a defect's copies is not a fact the surfaces promise to share.

`seq` is the event's 1-based position in that order over the **whole in-scope
stream** — a pure function of `(tape, selection)`, never of where the head
entered. A head opened at a lower bound numbers its first event `1 + N`, where
`N` counts in-scope events with `event_sim_time` strictly before the bound — a
deterministic SQL count per atom, never a replay of the prefix. It equals the
whole-tape numbering because `event_sim_time` leads the canonical key: every
in-scope event before the bound precedes every event at or after it. A record
atom's count reads the fold built with no after-image (`properties` empty, the full
property set as `change_scope`, no identity): the fold's event set depends on its
change scope only, so the count is the same and skips the as-of carry over
`history`. Bounded and unbounded heads agree; `seek` then iterate matches a full
play byte-for-byte from `T + 1` onward.

Within each family this is the order the streaming engine realizes for a
single-content stream (see [`streaming.md`](streaming.md) § Cross-source merge
and global `seq`); the cross-family interleave is seam-new. `seq` is
per-selection, exactly as streaming's `seq` is per-config.

### The event stream

`events(start, end)` yields `PlaybackEvent`s lazily in canonical order;
nothing computes until the iterator is pulled. Outstanding lazy answers are
**independently pullable**: pulling one never invalidates another on the same
open emit (each holds its own cursors on the caller's connection), so
`seek`'s two halves interleave freely and two heads over one emit do not
contend. Event content is exactly the shipped fold semantics — `c`/`u`/`d`
per row-state-events, `join`/`leave` per membership-events
([`derivations.md`](derivations.md)); after-image keys are the column-order
producers' names verbatim; every value is codec `VARCHAR` or `None`, and a `d`
event's `after` is `None`.

- **A same-instant tie** (several `history` rows of one series at one instant, a
  corrupted bundle's `tick_collision` or duplicated `history` row) plays as one
  event per tied state, in tie order with the as-of winner last, at consecutive
  `seq`; at the record's creation instant the first is the `c` and the rest are
  `u`. The last sub-event's after-image equals `snapshot` at that instant.
  `PlaybackEvent` carries no tie ordinal: `seq` orders the sub-events.
- **The closing `r`.** A whole-tape play closes with one `r` event at the sole
  branch's `slice_at` (`event_class` 3, after every `d` at that instant) for each
  records row whose tape's-end cells disagree with its `history` as-of values
  there, over every history-tracked property of the kind, whatever the selection
  projects — every records row, deactivated included, and each copy of a
  duplicated record separately. Its after-image is the row's records cells; it
  takes an ordinary `seq`, and the count fold reconciles too, so a bounded head's
  `seq` counts the `r` events before its bound. On a conformant emit the cells
  equal `history` (C6) and no `r` occurs. The disagreement rule and the fold are
  [`derivations.md`](derivations.md) § The row-state-events derivation; which
  defects it shows is [`defect-visibility.md`](defect-visibility.md) § The
  four rules.

- **A record `after` map** is the published identity surfaces in contract order
  (`record_id`, `presentation_id`, `record_index`, `origin`, `origin_number`,
  each when published), then the selected `prop__<p>` in sidecar order, each
  any-kind one followed by `ref_kind__<p>`.
- **A membership `after` map** is `record_id`, `join_index` (its decimal
  string), then the selected fields' columns (`elem__<f>`, or
  `member__<f>__kind` / `member__<f>__id`) in element-schema order.
- **`PlaybackEvent.join_index`** is the membership row's `join_index` as an `int`
  on a `join` or a `leave` — a `leave` carries the `join_index` of the row it
  closes — and `None` on a record event. With `record_id` it is the pairing key,
  as `record_id` alone is for record events.

`ts`
renders per the anchor exactly as streaming renders it — offset-bearing
ISO-8601 with the same microsecond-truncation rule, or the raw
`event_sim_time` int when no anchor resolves; never a naive local timestamp,
never `now()`.

### Bounded reading (tier 1)

Tier 1 never holds the tape in Python. Each selected atom is one query, built from:

- the atom's fold, built unordered and invoked over the full property set and every
  available identity surface (a record atom, joined to `copy_rank` when the kind
  repeats a `record_id`), or over the full field set with `join_index` (a membership
  atom);
- the instance axis, as a semi-join on `record_id` with the ids bound as a
  parameter;
- the bounds `start ≤ event_sim_time < end`, each side omitted when `None`;
- an `ORDER BY` of the atom's key (§ Canonical total order) at the outermost
  `SELECT`.

Each query is read through `Emit.query_batches` on its own cursor, in batches of a
fixed module constant — 8,192 rows, the stream engine's figure, not a knob; no output
depends on it — and the atoms merge lazily on the canonical key with a stable k-way
merge, so an atom's own order is kept. When `start` is given, the `seq` counts run
first, at the first pull and before any batch cursor opens.

| Condition | Result |
|---|---|
| `events(S, E)` | Only rows with `S ≤ event_sim_time < E` reach Python; `seq` continues the whole-tape numbering |
| `events(T, T)` | Empty; no statement runs |
| `record_ids` / `owner_record_ids` given | Only those (owner) ids' rows are read, counted and numbered |
| Two answers outstanding on one emit | Each holds its own cursors; pulling one never invalidates the other |
| An answer closed or collected before exhaustion | Its cursors are released |
| A selected atom with no rows in range | Contributes nothing; its cursor closes at its first pull |

**Who holds what.** Python holds at most one batch per atom and the event being
yielded: O(atoms × batch × after-image width), independent of tape length. DuckDB's
share still grows with the tape, under the connection's memory limit with spill, as
for every forge read: a record atom's fold evaluates over the kind's whole history
whatever the bounds (the as-of carry needs the prefix; the bounds filter its output),
and the merge keeps every atom's query open, so a selection of k atoms holds k sorts
at once. The limit does not bound the process: the process sits 1.1–1.5 GiB above
DuckDB's buffer-managed memory (DuckDB's untracked allocations, the allocator's
retained pages and the interpreter; Python's heap is about 40 MiB of it), so the
4 GiB rule is held by measurement (§ Real-scale bounds), not by the limit. This is
the stream head's posture ([`streaming.md`](streaming.md) § Bounded reading).
The Python-side bound is pinned by a ratio test: consuming `events(None, None)` over
a synthetic kind at four times the tape peaks at most 1.5 times the peak at one
([`tests/playback/test_bounded_read.py`](../../tests/playback/test_bounded_read.py)).

### Snapshot

`snapshot(T)` returns a lazy `PlaybackSnapshot`; each table materializes on
first access as a `pyarrow.Table`, typed even at zero rows (a type Arrow cannot hold is
named in the field's metadata; [`declared-types.md`](declared-types.md) § Carriage), identical on repeated
calls. Record-state tables are the state-at fold at horizon `T + 1`,
membership-containment tables the membership-state-at fold at the same horizon,
each built unordered and restricted to the selection's population — instance axis
included — at tier 1's own outermost `SELECT`, which also states the column order
and the row order. A record created after T is absent, not present-with-nulls; a
zero-width membership interval (`joined = left`) contains no T. **Tracked values
follow the tape's-end rule**: for `T ≥ slice_at` (horizon past the tape's end) a
record-state table reads every value column from the row's own records cell,
tracked columns included; before it, a tracked column is its `history` as-of
value ([`derivations.md`](derivations.md) § The state-at derivation). A `history`
row stamped after `slice_at` is an event past the tape's end, which no snapshot
absorbs. **Wallclock
siblings**: when the anchor resolves, each raw-ns lifecycle column gains a
`<name>_ts` sibling through the tier-1 rule; the raw ns columns are always present
and ordering always keys on them.

**Column order is contract.**

- `record_state(kind)`: `record_id`, then `presentation_id` when published;
  `created_sim_time`, `active`, `deactivated_at`; the published ones of
  `record_index` (`BIGINT`), `origin`, `origin_number` (`BIGINT`); the selected
  properties in sidecar order, each any-kind `prop__<p>` followed by its
  `ref_kind__<p>`; then the `_ts` siblings. The identity block is the `after` map's,
  in the same order — contract column order, so `presentation_id` is second on a
  minting kind. An unpublished identity column is absent.
- `membership_state(owner, property)`: `record_id`, `joined_sim_time`,
  `join_index` (`BIGINT`), the selected fields' columns, then `joined_sim_time_ts`.
  `left_sim_time` is never present.

**Row order.**

- `record_state` orders `(created_sim_time, record_id)`. When the kind repeats a
  `record_id`, it continues with every other column the table publishes, in table
  order, as `VARCHAR`, `NULLS FIRST` (the `_ts` siblings excluded; they render the
  raw columns). Two rows that still tie are identical in every published column. The
  order may depend on the projection; no `seq` rides it.
- `membership_state` orders `(joined_sim_time, record_id, join_index, <field
  tail>)`, the event order's rule: one owner's members in the engine's join order,
  the field tail ordering only a corrupted emit's repeated `join_index`.

A containment row in `seek(T)`'s snapshot and that row's later `leave` in its events
carry the same `join_index`.

### Shaped window (tier 2)

`window(T1, T2, tables=S)` returns one relation per **selected** output table
the shape declares, each tagged with its **delivery class** (`snapshot` /
`upsert` / `append`) so a caller lands it correctly. Classes are static per
declaration and knowable at open through `tables()` — never a refusal — so a
caller provisions sinks before the first ask. For a dimensional shape the
answer is the incremental driver's horizon compile, run through the same
`Warehouse.window` call ([`incremental.md`](incremental.md) § Horizon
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
data guards on an unmarked bundle (`WindowKeyDuplicate` over an `upsert` table's
end-horizon relation, `ElectedKeyDuplicate` on a guarded fk edge or a reached dim),
what the rows of a query table show, and the selection gates below. On a bundle `corrupt` marked, neither data guard refuses:
a window whose end-horizon state repeats an `upsert` table's key delivers that table
as a `snapshot` with one `window-key-duplicate` notice, and a broken elected key
draws the `elected-key-duplicate` notice and answers
([`incremental.md`](incremental.md) § Validation Rules,
[`key-election.md`](key-election.md) § The elected-key uniqueness guard). A source
shape has no data-level refusal: its `window()` runs the windowed source compile's
elected-key check, which reports a corrupted elected key by the
`elected-key-duplicate` notice and answers ([`source.md`](source.md) § Identity and
key election). Every ask runs its own compile, so each `window()` and each
`state(T)` delivers its own `reference-unrenderable` notices — one per output
column whose typed rendering of an unresolvable reference reaches NULL
([`key-election.md`](key-election.md)) — after the compile and before the answer.

**Supplement tables.** A dimensional shape's table set includes its supplements
([`supplements.md`](supplements.md)): `open_shaped_playback` resolves them from
the config through `load_supplements`, once the config is validated, against the
directory the config was loaded from (`ExportConfig.config_dir`). The caller passes nothing for them. Each declared
file is read once, at open; the head never reads it again. A file that is missing or
malformed refuses the open with the resolver's `ConfigError`, and so does a `file`
on a config built in memory, which has no directory. `tables()` reports each with
class `snapshot` after the declared tables in declaration order, and each is a legal
member of the per-ask `tables` selection — the three gates range over the union of
declared and supplement names. Static completeness holds for supplements outright: every
supplement gate (the reserved-name gate, the `TIMESTAMPTZ` anchor rule, the
cell probe) is a pure function of the declaration, the resolved rows, and the
anchor, touches no emit table, and runs at open, once, through
`compile_supplement_specs` (`Warehouse.delivery_classes`); open still reads no emit
data, and no supplement ask ever refuses. A supplement's answer is horizon-invariant and never depends
on the selection, so projection invariance holds for it trivially.

**The calendar table.** With `date_dimension` declared, a dimensional shape's
table set also carries the generated `dim_date`
([`date-dimension.md`](date-dimension.md)): `tables()` reports it with class
`snapshot` after the declared tables and before the supplements, and it is a
legal member of the `tables` selection. Its compile reads no emit table, so a
selection naming no declared table materializes it without opening a horizon
or a truncated tape, and its answer is identical at every `T` and every
window. The range guard is data-dependent and so runs per ask, after the
selection gates and `WindowKeyDuplicate` and before any table of the ask is
materialized: each part of a `date_ref`-bearing table is staged once as a single-read
relation, the guard aggregates the staged rows, and the ask's materialization reads
them (§ Shaped state, Realization: staged relations). A table that a selected query
table reads beside the calendar is guarded whole instead, selected or not. A violation refuses the ask
(`PlaybackRefused`, chained from `DateRefOutOfRange`) — the one way a
`date_ref`-bearing ask refuses after open.

**Query tables.** With `query_tables` declared, a dimensional shape's table set ends
in them ([`pending/query-tables.md`](pending/query-tables.md)), after the supplements,
in the config's order. At every position a query table is its query over the other
tables as they stand there, whole.

| Question | Answer |
|---|---|
| Delivery | `snapshot` always. `window(T1, T2)` gives the table of `state(T2 − 1)`, whole, whatever part of its inputs the window delivers |
| What open refuses | A bookkeeping name, and all that the columns show: a column that does not exist, a type or function of a DuckDB extension, a result column without a usable name, a `key`, `descriptions` or `references` entry that points nowhere. DuckDB describes each input's compiled query and then the author's over empty tables of those types (`Warehouse.delivery_classes`). It runs none of them, and reads no emit data |
| What an ask refuses | What the rows show: a value the query fails on, a repeated key, a link without a row (`PlaybackRefused`, chained from `QueryTableRefused`). It can hold at one position and not at another; the head answers the next ask as if this one had not been |
| A bundle `corrupt` marked | A query table that the columns show cannot be made is not in `tables()`, so an ask for it is one for an undeclared name; open says so in a notice, and so does each later ask for every table. A dropped entry, a repeated key and a broken link are notices of the ask that selects the table, or one that reads or links to it. A value the query fails on refuses the ask, and so does a declared table that it reads or links to and that cannot be built, under that table's name ([`pending/query-tables.md`](pending/query-tables.md) § On a corrupted bundle) |
| An ask for a query table alone | What it reads or links to is built and not delivered. A repeated `upsert` key of such a table is no refusal, for that rule is about delivering by key. A `date_ref` value outside the calendar is one where the query reads `dim_date` as well, either of the two also by way of other query tables: a join would drop the row without a word, so the ask is refused as the one for both tables is, in a window that delivers only later rows too. A query that does not read the calendar loses nothing and is answered. Its plan notices are given, for they speak of values in the answer |
| Two heads with different zones on one emit | An open emit has one zone, the last anchor pinned on it ([`reader.md`](reader.md) § The session-zone pin). Opening the second head changes what the first one's queries make of a zoned time, such as `…::DATE`. Open the bundle once for each zone |
| A query that reads only the calendar, supplements or nothing | No horizon opened, no notice |
| A `HUGEINT`, such as DuckDB's sum of whole numbers | Text, its field naming the type, as every type Arrow cannot carry; cast in the query, it is a number |

Examples: [`tests/playback/test_shaped_query_tables.py`](../../tests/playback/test_shaped_query_tables.py).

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
key duplicate on one refuses that one alone (an unmarked bundle; a marked one
answers with notices, above). An unselected table's own gates
never affect a selected table. A selected query table is refused with every query
table it reads or links to, under that one's name. Otherwise the one way an unselected
table's name appears in a selected ask's refusal is the dim-side leg guard: a selected table's fk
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
A selection of supplements and the calendar only, or of query tables that read nothing
else, opens no horizon, runs no dimensional compile, and emits no plan notices: the
horizon economy at its floor. A mixed selection compiles the dimensional part as above,
with the declared tables that its query tables read or link to, and appends the selected
supplements, then the query tables, in declaration order.

### Shaped state (tier 2): the truncated tape

`state(T)` returns the shape's tables **as if the emit's slice ended at T** —
realized literally, not per class: the mode's full-export compile runs over the
**truncated tape**, the derivations-owned presentation of the emit sliced at T
(see [`derivations.md`](derivations.md) § The truncated-tape surface).
Delivery is `snapshot` on every table; a dimensional shape's supplement and
calendar tables are identical at every `T`, and a query table is the query over the
answer's position. Because the compile is the shipped
full-export compile, as-of-T correctness is by construction — no per-class
rules: type-1 dims read as-of-T values, SCD-2's `LEAD` over truncated `history`
yields change points ≤ T, records-grain facts reconstruct as of T, source's
state tables read the truncated records spine (current-at-T), and its event
log's folds range over exactly the events ≤ T.

**The tape's end inside `state(T)`.** At `T ≥ slice_at` the truncated tape is the
identity presentation for every tracked cell and every `ref_index__` cell, so a
tracked column reads its records cell and a reference key is the row's own cell,
as in the one-shot export; below `slice_at` tracked values come from `history`
and references take the translated order ([`derivations.md`](derivations.md)
§ The truncated-tape surface). The compile reconciles at the truncated tape's own
end (`TruncatedTape.tape_end`, `None` below `slice_at`), so an SCD-2 dimension's
closing version appears from `T = slice_at` and in no earlier `state(T)`.

**The compile indirection.** A `base_relations: Mapping[str, str]` mapping —
physical base-table name to a replacing relation — redirects a compiled
query's base reads. It has two equivalent realizations, one per mode shape:
dimensional's pure compile surface carries it as an additive, time-agnostic
parameter (`base_relations: Mapping[str, str] | None`, required, no default;
`None` compiles byte-identical to a full export; the full-export caller passes
`None` and the windowed compile passes each horizon's tape mapping); source's
compile carries no such parameter — the source mode's own horizon compile
applies the mapping to the engine's plain specs (below). The truncated tape
(`open_truncated_tape`, [`derivations.md`](derivations.md) § The truncated-tape
surface) carries one mapping entry per base table the sidecar declares, since
fk-hop target spines and lookup reads must resolve truncated too, and the
compile runs against the truncated emit view (`Emit.with_sidecar`) so every
faithful builder enumerates exactly the columns the replacing relations carry;
the mode never sees a horizon.

**A source shape's `state(T)` is the source horizon compile at T.**
`state(T, tables=S)` over a source shape calls `build_source_horizon_specs` —
the one compile `window()` and the incremental driver run at a window's end
([`source.md`](source.md) § Incremental composition) — at the inclusive position T
with the event log kept from instant 0: one truncated tape at T; the whole-config
plan built once against its sidecar view (plan notices to the head's sink); each
`state` and `junction` unit's full-export render under the shadow wrap; the
event log numbered over the tape at T, every row kept, its staged arms under the
same wrap; then the elected-key check over the selected units against the tape,
whose `elected-key-duplicate` notices follow the plan's. `window(T1, T2)` is the
same compile at `T2 − 1` with the log kept from `T1`. So `state` and `window` are
one compile and cannot drift: a source shape's `state` runs the elected-key check
`window()` runs and, like it, never refuses for data. A dimensional shape's
`state(T)` is `build_state_query_specs`, the compile over the truncated tape.

| Condition (a source shape's `state(T)`) | Result |
|---|---|
| Any T, any selection | Each selected table is the full-export compile over the tape truncated at T, row for row; the log is the full export's leading prefix, `id` included |
| `T ≥ slice_at` | Equal to the full export (the bridging theorem) |
| A conflicting elected key at T | One `elected-key-duplicate` per affected unit and key, on every ask that meets it — the list `window(…, T + 1)` gives over the same selection; the ask answers |
| T before the tape's first event | Every table empty, the log empty; no notice beyond the plan's |
| T inside an instant several events share | The tape at T holds every event at T: the tables are state after the whole instant, as `window(…, T + 1)` |
| `state(T)` and `window(T1, T + 1)` over one shape | Every `state` and `junction` table equal; the window's log is the state log's rows with `event_sim_time ≥ T1` |
| A calendar-only or supplement-only selection | No horizon opened, no notice |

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

**Realization: staged relations.** A replacing relation is not inlined: each is a
staged relation of the horizon ([`reader.md`](reader.md) § Three read surfaces), a
temporary table on the emit's connection built from the replacing SELECT (rule 1 binds
its reads) the first time a statement reads it, and the CTE reads that table. So a
horizon's truncated tables are derived once however many tables, guards and notice
counts read them, and the reader's staging store holds the two most recently used
horizons — a delta-bearing window's two — evicting beyond them. A `date_ref`-bearing
part is staged once more, single-read (§ Shaped window, the calendar table): the range
guard probes it, and the one read that delivers it drops it — an ask's
materialization, or a drip window's write, which the CSV writer streams a batch at a
time through `Emit.query_typed_batches` on the same connection
([`writers.md`](writers.md) § The CSV writer streams). A part a refusal leaves unread
is forgotten with its horizon. Staging changes how often DuckDB derives a relation,
never its rows or their order.

**One consistent truncated world.** Wherever a truncated relation's recipe
reads a base table other than the one it presents, the read carries
truncated-world semantics — its result equals a read of that table's truncated
presentation, never the physical table. This is load-bearing for the
`ref_index__<name>` re-derivation's first answer: a reconstructed reference
resolves against the truncated spine at T. A reference that resolves there to no
row takes the rest of the translated order: the spine at the emit's own tape's
end (a record created after T renders its own index, a real key that joins no row
at T — the point-in-time dangle a forward-reference defect declares), then the
orphan key the corrupter recorded, else `NULL` beside the verbatim reference. A
foreign key's value is therefore horizon-invariant, and a drip window or a
`state(T)` carries the key the one-shot export carries
([`derivations.md`](derivations.md) § The truncated-tape surface).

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
made weird. A selection naming a column a marked bundle lacks plays with a notice
(§ Over a marked bundle), and a duplicated record replays each copy in a fixed order
(§ Canonical total order). A tier-2 `state` tracked value whose corrupted history text does
not parse reconstructs `NULL`, with a `history-value-uncastable` notice
([`declared-types.md`](declared-types.md)); tier 1 renders the text itself. The same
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
read — except a `properties` / `fields` name absent on a marked bundle, which
becomes a notice at open (§ Over a marked bundle); a statement that fails during
a pull (DuckDB's memory limit included) refuses the pull that ran it; a source shape with
`anchor=None` raises at `open_shaped_playback`; a
tier-2 table selection that is a bare `str`, empty, or names an undeclared
table raises `PlaybackError` before any compile; a dimensional shape's data
guards (`WindowKeyDuplicate` / `ElectedKeyDuplicate`) raise on an unmarked
bundle's ask whose selection runs them and refuse that ask whole, and on a marked
bundle deliver their notices and answer, while a source shape's elected-key
check notices and answers on any bundle; `window(T, T)` (the empty tape
at both horizons for `T = 0`) answers empty deltas and whole snapshots.

Two exception types leave the seam. `PlaybackError` is the caller's contract
violation. `PlaybackRefused` (`playback.refusal`) is an ask forge cannot answer:
every ask — tier 1's `events`, `snapshot` tables and `seek` halves, tier 2's
`window` / `state`, a stream head's `events` / `seek` — turns a reader or exporter
error raised while answering (a failed statement, a data guard that refuses the ask)
into `PlaybackRefused`, with that error's message and notes and the error itself as
`__cause__`; a lazy ask raises it from the pull. It is an `ExporterError`, so the
`stream` command, which plays a stream head, reports it as any export failure.
Opening a head is not an ask: its errors (`ExportError`, `TableNotFoundError`, the
version gate) pass through untouched.

### Real-scale bounds

Every published call peaks under 4 GiB — the working bound every forge read is held
to ([`reader.md`](reader.md) § DuckDB resources) — measured at the
default four DuckDB threads, the 3 GiB DuckDB memory-limit default and transparent
huge pages `madvise`, one run per call under an exclusive gate. Loom calls every
published call: at build the opens and one `state` per relation connector; on its tick
shaped `window` and `state` and tier-1 `snapshot`. A peak breach is a defect, fixed
before the change lands. The time bounds are regression bounds, not a latency promise
— a horizon compile costs seconds at real scale because it is the reconstruction
itself, and where a consumer runs those asks is the consumer's design; a time breach
is a performance item under the same principle.

| Call | Peak bound | Time bound | Measured on composite `5f64ab82` (security-logs; nhs) |
|---|---|---|---|
| tier-1 `events(None, None)` over the largest kinds and collections, and a duplicated-`host` bundle | < 4 GiB | ≤ 30 s | 2.85 GiB, 19.5 s (`host`); 2.92 GiB, 28.6 s (`host` + `host.roles__bound`, the tightest time); 3.29 GiB, 22.9 s (19 duplicated hosts); nhs ≤ 1.06 GiB |
| tier-1 `seek(T)` at `slice_at` × ¼, ½, ¾, at T and at an event instant | < 4 GiB | ≤ 30 s | ≤ 2.29 GiB, ≤ 21.4 s; nhs ≤ 1.10 GiB, ≤ 5.0 s |
| tier-1 `snapshot(T)` at the same positions | < 4 GiB | ≤ 5 s | ≤ 2.9 s; nhs ≤ 0.76 s |
| shaped `window` over a source and a dimensional shape at ¼, ½, ¾ | < 4 GiB | ≤ 60 s | ≤ 2.66 GiB, ≤ 10.9 s; nhs ≤ 1.60 GiB, ≤ 6.2 s |
| shaped `state` over a source shape at ¼, ½, ¾, `slice_at` | < 4 GiB | ≤ 60 s | 2.92 / 2.85 / 3.16 / **3.52** GiB, ask 2.2–6.8 s; nhs 1.35–1.63 GiB, ask 0.9–4.3 s |
| shaped `state` over a dimensional shape at the same horizons | < 4 GiB | ≤ 60 s | 1.54–2.52 GiB, ≤ 15.4 s; nhs 0.82–1.60 GiB, ≤ 6.0 s |

Peaks are the whole measuring process's (for source `state`, which also ran the
one-shot export it compared against). The source `state` peak grows with T — its log
is numbered over every event up to T — and security-logs at `slice_at`, 0.48 GiB under
the rule, is the tightest published call (§ Forward constraints). Each run first passed
the same check on a synthetic emit of the same shape, where it was also shown to fail
on a deliberately broken build. The same run held, on both emits: the event count equal
to the fold's row count, `seq` gapless; the first tail `seq` of `seek(T)` equal to 1 +
the count of events ≤ T, at T and at T = e for an event instant e (where the snapshot
includes the event at e); the consistency algebra exactly, for (¼, ½) and (½, ¾); a
source `state` log equal to the leading prefix of the one-shot export's; a marked
bundle opening with one notice per absent name and refusing once unmarked; a duplicated
record's copies in one order across two runs; and every event and table hash equal on a
repeat.

## Invariants

1. **Pull-only.** No operation performs I/O until an answer is pulled;
   `open_*` reads the sidecar only (the stream head is the one declared,
   scoped divergence: its open runs streaming's eager pass, whose selection
   resolution reads the records spine — a bounded scope check, never a
   replay; [`stream-playback.md`](stream-playback.md) § Open-time behavior
   and errors). No clock, sleep, sink, or session exists at
   the seam. Outstanding lazy answers are independently pullable.
2. **Deterministic.** Same tape + selection + anchor + ask arguments + code
   version → identical events, `seq`, notices and tables. Corrupted tapes
   included: every tier-1 order is total, a duplicated record's copies and a
   same-instant tie's sub-events included (`copy_rank`, the row ordinal and the
   tie ordinal in events, the published-column tail in `record_state`, the
   field tail after `join_index` in membership answers).
3. **Entry-point-invariant `seq`.** `seq` is a pure function of
   `(tape, selection)`; bounded and unbounded heads agree.
4. **One event-time line, across both tiers.** On a tape whose manifest declares
   none of the algebra's four conditions (§ One event-time line, inclusive T) the
   tier-1 consistency algebra holds for every `(selection, T1, T2)`, the closing
   `r` included; tier-2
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
   reading the sidecar's column lists; defects flow through verbatim. On a
   marked bundle a selection naming an absent column opens, with a notice per
   name; on an unmarked one it raises.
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
    refusals are the data guards on an unmarked bundle and the selection gates.
13. **Horizon economy (tier 2).** A dimensional `window()` ask opens the start
    horizon if and only if it delivers a delta; a source ask never opens it.
    Skipping it is verdict-preserving, not
    merely answer-preserving: every start-horizon guard's verdict is implied
    by the end horizon's ([`incremental.md`](incremental.md) § Horizon
    windowing — horizon economy).
14. **Inherited.** Version-gated input, sidecar-driven schema discovery,
    single-branch guard, no producer dependency.
15. **Bounded tier-1 reads.** Python holds at most one batch per selected atom;
    no fold row outside an ask's bounds reaches Python, and `Emit.query` runs only
    the `seq` counts and the one-row repeat checks.
16. **Projection never moves an event.** `properties`, `fields` and `identity`
    change columns only: the event set, its order (copies included) and `seq` are
    the same under every projection.
17. **One source compile per horizon (tier 2).** A source shape's `state(T)` and
    `window(…, T + 1)` are the same horizon compile; their `state` and `junction`
    tables are equal, the window's log is the state log narrowed, and both run the
    elected-key check.
18. **Every published call under 4 GiB** at the default four threads, the 3 GiB
    DuckDB limit and THP `madvise` on the published emits (§ Real-scale bounds).

## Validation Rules

No config models — the seam is a Python library surface; the selection
dataclasses are plain frozen, keyword-only dataclasses. All checks are
open-time or ask-time business rules over plain typed values. Tier 1's run at
`open_playback`, sidecar-only, each a `PlaybackError` unless marked; the messages
are a consumer contract (loom matches them):

| Rule | Checks | Message |
|---|---|---|
| `SelectionNonEmpty` | at least one record or membership selection | `playback selection is empty` |
| `AtomsUnique` | one record selection per kind, one membership selection per pair | `duplicate selection for {atom!r}` |
| `RecordKindResolvable` | `records__<kind>` in the sidecar | `unknown kind {kind!r}` |
| `MembershipResolvable` | `Sidecar.membership_table(owner, property)` resolves | `no membership table for {owner!r}.{property!r}` |
| `InstanceSetNonEmpty` | `record_ids` / `owner_record_ids` is `None` or non-empty | `empty {field} — pass None for no restriction` |
| `PropertiesResolvable` | each named property is a `prop__` column; on a marked bundle an absent name is a notice instead | `kind {kind!r} has no property {name!r}` |
| `PropertiesNotSliceOnly` | no named property is `slice_only`, marked bundle or not | `property {name!r} on kind {kind!r} is slice_only — its value at T is unknowable` |
| `PropertiesUnique` / `FieldsUnique` | no name repeats | `duplicate property {name!r}` / `duplicate field {name!r}` |
| `MembershipFieldsResolvable` | each named field is an `elem__` column or a complete `member__<f>__kind` / `__id` pair; on a marked bundle an absent name is a notice instead | `membership {owner!r}.{property!r} has no field {name!r}` |
| `IdentityShape` | `identity` non-empty and duplicate-free | `record atom {kind!r}: identity must be non-empty and duplicate-free` |
| `IdentityDomain` | each surface is `record_id`, `presentation_id`, `record_index`, `origin` or `origin_number` | `record atom {kind!r}: {surface!r} is not a tier-1 identity surface` |
| `IdentitySpine` | `record_id` is a member | `record atom {kind!r}: identity must contain record_id — it is the event key` |
| `IdentityAvailable` | `presentation_id` only on a minting kind; the other surfaces only where `records__<kind>` declares them | `record atom {kind!r}: the kind mints no presentation_id`; `record atom {kind!r}: records__{kind} declares no {surface!r}` |
| `PropertiesDisjointFromIdentity` | a named property equal to an identity surface name is refused only when the kind has no `prop__<name>`; on a marked bundle that is the absent-column notice instead | `record atom {kind!r}: {prop!r} is an identity surface — declare it in identity, not properties` |
| `column-absent-from-corrupted-bundle` (notice; marked bundle only) | replaces `PropertiesResolvable`, `MembershipFieldsResolvable` and `PropertiesDisjointFromIdentity` for an absent name | [`notices.md`](notices.md) § Notice codes, `<result>` `omitted from the output` |

The single-branch guard passes through as `ExportError`. Ask-time rules:
a negative bound, `start > end`, a negative `at_sim_time`, and a snapshot
accessor naming an atom outside the head's selection, each a `PlaybackError`.
Enforced in [`selection.py`](../../src/fabulexa_forge/playback/selection.py),
[`head.py`](../../src/fabulexa_forge/playback/head.py) and
[`shaped.py`](../../src/fabulexa_forge/playback/shaped.py). Tier-2 additionally
runs the mode's own full config validation at open, a query table's columns
included (passed through as `ExportError`), the supplement resolver's rules at open (passed through as
`ConfigError`), the source-shape anchor requirement at open, and the three
table-selection gates on every `window` / `state` ask — a bare `str`, an empty
collection, an undeclared name (§ Shaped window). Every static rule of the
mode runs at open; the data guards keep their `ExportError` identities and run
on the ask whose selection reaches them, refusing on an unmarked bundle and
delivering their notice on a marked one. Unknown record ids are deliberately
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
- **Tier 1 reads like the stream head, with its own merge and an SQL-counted
  offset.** Each atom's bounds, instance axis and order run in SQL and its rows
  arrive in batches, so Python's memory is independent of the tape. Reading every
  atom from the tape start and discarding the prefix in Python — the stream head's
  way — would pull a mid-tape `seek`'s whole prefix through Python only to number
  it, with time growing in the position; the SQL count costs one aggregate fold per
  atom. Tier 1 keeps its own lazy merge over `Emit.query_batches` rather than the
  stream engine's: tier 1 imports no mode code, and two callers with different keys
  and row shapes would share a dozen lines through a key-callback API. The shared
  primitive is `Emit.query_batches` and its cursor contract.
- **Copies order by their after-image, computed as `copy_rank`.** Sorting copies
  by what the default projection shows keeps events and snapshot telling one story
  — copies come sorted by their values. The fold's row ordinal (whole records rows,
  typed, sidecar order) would sort by columns tier 1 does not show, so two copies
  with identical events could still be ordered by a difference no student can see,
  and a numeric constant would sort by number where the event shows text. The order
  is realized as one `BIGINT` rank per records row rather than the after-image
  columns in the event `ORDER BY`: on security-logs with 19 duplicated hosts the full
  tail in the sort peaked at 4.47 GiB (DuckDB at its limit), and `copy_rank` gave the
  same events at 2.94 GiB. A change payload (a before-image) would pair events by
  `(record_id, row_ordinal)`, as source's log does, and make the ordinal the order.
  The row ordinal does follow `copy_rank`: copies that tie on every row-read column
  can still differ in a tracked cell, which only their closing `r` shows, and the
  ordinal (over the full content, tracked cells included) orders those `r` events
  without a second after-image sort key.
- **Ties play as several events, published through `seq` alone.** A tied instant
  expands into one event per tied state with the as-of winner last, so the last
  sub-event agrees with `snapshot` at that instant and the algebra survives ties.
  A `tie_ordinal` field on `PlaybackEvent` would change every clean tier-1 play and
  what loom and the mixer read, and `seq` already orders the sub-events
  (consecutive positions for one record at one instant are the tie). Carrying tied
  values as an array would change column types; ordering ties by emit row order is
  not a function of the bundle. A tier-1 consumer that must tell sub-events apart
  without `seq` would reopen the field.
- **A whole-tape play closes with `r` where the bundle's two statements disagree.**
  Records cells state the world at the tape's end and `history` states how it got
  there; a corrupted bundle can make them disagree. An output whose consumer
  materializes state from changes (tier 1, streaming, the SCD-2 dimension) closes
  with the cells at `slice_at` wherever they disagree, so a records-cell defect is
  visible in the play and replay to the end equals the tape's-end snapshot. `r` is
  the snapshot-read op every format already renders; a `u` at `slice_at` would claim
  a change happened then, and a full closing snapshot of every record would change
  every clean play. Tier 1 reconciles every records row, deactivated included,
  because its state keeps deactivated rows; streaming reconciles live rows only,
  because it delivered the `d`. The source event log and history facts record
  writes and render `history` alone: a real audit log does not record an
  out-of-band write, and its replay disagreeing with the state table is the
  lesson. Loom asking that whole-tape plays never carry `r` would reopen this.
- **`record_state` sorts copies by what it publishes.** The snapshot has no `seq`,
  so its order need not be projection-independent; sorting by the published columns
  makes any remaining tie identical in every published column, and avoids building
  a full-width state relation for a narrow selection.
- **Engine-written properties are in the default set.** A record's lifecycle state
  lives only in `state__<L>` / `run__<L>`, and a bed's occupancy only in
  `capacity__*`; a default of author properties only would hide what a board about
  patients and beds is about, and would invent a split the `None` = full selectable
  set convention does not make. `properties=(...)` narrows.
- **The identity domain is the records row's own identity.** `record_index` gives
  the creation order an opaque `record_id` cannot; `origin` / `origin_number` give
  the record's cause, the central idea of declared types. Each is a records-row
  column, so tier 1 sources it without an election. They are published by default
  in both halves: snapshot-only publication would break the `after` map /
  `record_state` coherence the identity projection exists for, and a default-off
  surface would hide the cause from the students it teaches. Streaming's "provenance
  selects a feed" rule does not transfer — its reason is an addressing clash in
  `properties`, and tier-1 identity has its own axis keyed by column name.
- **An any-kind reference is published as a pair.** An event naming `o03` without
  saying "order" cannot be joined, and an event stream must stand alone. Streaming
  publishes the pair as `<p>` / `<p>_kind`, source and base as `prop__<p>` /
  `ref_kind__<p>`. `ref_index__<p>` is not carried: for a tracked reference the
  records cell is the referent's index at the slice, not at T, and the as-of index is
  the referent's own `record_index`.
- **`join_index` is always published, and orders before the field tail.** It is the
  membership row's key with `record_id`; without it a `leave` cannot be paired with
  its `join` when an owner holds equal members twice. As a typed field it is the
  pairing key. Ordering by it right after `record_id` gives both halves of `seek` the
  engine's join order — the owner's join-order ruling (sprint small-builds), which
  streaming and the source event log follow too; the field tail stays only to keep a
  corrupted emit's repeated `join_index` deterministic.
- **Collections keep the engine's names.** `capacity__holders`, `waiters` and
  `roles__bound` are what `base.json` and the atlas document, so a student reading
  the sidecar finds the same name; a seam-side alias table would be forge inventing
  names (Principle #7).
- **The marked-bundle rule at `properties` and `fields` only.** It follows the owner
  ruling at every site where a corrupter can make a name absent. When a property
  named like an identity surface has no column on a marked bundle, the bundle cannot
  tell a dropped author property from a misplaced identity name, and the notice
  names the column, so the mistake is visible. A reference field missing either
  column is absent whole because a reference is never half-present (C7); one
  presence predicate across named fields, `fields=None` and the fold's full set turns
  a pull-time fold error on a hand-edited bundle into a notice at open. `corrupt`
  itself cannot produce that case — `schema_drift` refuses every reference column.
- **A required sink and a mode-neutral notice channel.** The sink matches the
  shaped and stream heads. The channel lives at `fabulexa_forge.notices` because it
  imports no mode code and tier 1 may import none; an exception to tier 1's layer
  rule for a misplaced module would erode the rule.
- **Keyword-only selections, no new defaults.** A future field cannot silently
  shift a positional call, and a required field is the caller's statement.
- **A source shape's `state(T)` is the horizon compile.** One change fixes the
  memory (the event log over staged arms — a post-compile rewrite of the
  plain specs under a plain wrap re-derives the truncated records relation at every
  read the log makes, and runs DuckDB out of memory on both published emits) and
  the elected-key check a separate compile path would lack, and makes `state` and
  `window` one compile. Its tables equal the plain-wrap compile's at every T: both build the same
  whole-config plan against the tape's sidecar view; a `state` or `junction` table is
  the same SQL under the same plain wrap; the log kept from instant 0 is the
  full-export log over the same tape (sim-time is never negative, and `id` numbers
  before the filter); and staging changes how often DuckDB derives a
  relation, not its rows.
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
  makes independently-asked tables independent — on an unmarked bundle one table's
  key duplicate refuses that table's ask and no other — and is exact because every guard is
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

- **A source shape's `state(slice_at)` on security-logs is the tightest published
  call.** Over `docs/examples/security-logs/source.yaml` it peaks at 3.52 GiB, 0.48 GiB
  under the 4 GiB rule (§ Real-scale bounds), and the peak grows with T, because the
  event log is numbered over every event up to T (1.23 / 1.88 / 2.75 / 3.52 GiB for the
  ask at ¼, ½, ¾, `slice_at`). A longer published tape, or a wider source shape over
  it, meets the rule here first. *Retirement trigger:* a source-memory design that
  bounds the log's cost by something other than the tape behind T (the source
  constraint on the event log's `LAG` / JSON stage, [`source.md`](source.md)
  § Forward constraints, is where that work starts), or a measured published call
  that takes the tightest place.
- **The conformance sweep is opt-in.** Every emit a test writes is checked against
  C1–C26 only in suites that opt in (§ Inputs and fixtures in
  [`README.md`](README.md)): `tests/playback` and the four point-in-time
  reconstruction files (`tests/derivations/test_state_at.py`, `test_state_at_end.py`,
  `test_truncated_records.py`, `tests/exporters/dimensional/test_windowing.py`). Every
  other suite may still build emits a real engine never writes, so a test can pass for
  the wrong reason (vault finding
  `test-emits-outside-playback-and-four-derivation-files-are-still-not-checked-for-conformance`).
  *Retirement trigger:* every suite opted in, one at a time, and the sweep made the
  default.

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
- **No horizon memoization at the head.** The head holds no truncated tape across
  asks; the seam opens the tape per ask. The reader's staging store, on the emit's
  connection, keeps the two most recently used horizons' tables, so an ask at a held
  horizon reuses them — bounded by the two, never by the number of asks.
- **No selection on tier 1 or the stream head.** Tier 1 selects atoms; the
  stream head's per-topic independence is a client-side partition of one
  merged feed by design.
- **No latency promise.** The seam bounds memory, not ask time: a horizon
  compile over a real emit costs seconds. Where a consumer runs an ask, and
  what it shows meanwhile, is the consumer's design.
- **No collection aliases, no named discarding sink, no copy identity.** A
  domain name for a collection is a shape's or a board's; silence is a one-line
  lambda at the call; the seam orders a record's copies but never names which copy
  is which — the manifest does.
- **No config surface for selection.** Table selection is an ask argument;
  YAML never declares which tables a consumer may select.
- **Trunk-only.** The seam composes `require_single_branch` and is
  single-branch; multi-branch playback is Stage 5.

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | What a returned column of a type Arrow cannot hold carries (the `duckdb_type` metadata entry), and the zone a zoned value prints in |
| [`derivations.md`](derivations.md) | The folds the seam composes, plus the membership-state-at, end-of-tape, and truncated-tape residents it owns |
| [`source.md`](source.md) · [`dimensional.md`](dimensional.md) | The modes tier 2 compiles; the `base_relations` compile parameter and the `last_mutation_sim_time` reserved-output-name posture |
| [`incremental.md`](incremental.md) | The horizon compile and delivery classes tier-2 `window` shares with the driver, the compile over a selection, and the horizon economy |
| [`streaming.md`](streaming.md) | The canonical order and `seq` a single-content stream conforms to |
| [`stream-playback.md`](stream-playback.md) | The stream-shaped head and per-event render surface — bounds, seek (snapshot-then-stream), the `r` op, and the seam's one byte-producing contract |
| [`key-election.md`](key-election.md) | The identity-publication layer split (§ Identity publication) — why the seam projects published identity but never gates it |
| [`slice-only.md`](slice-only.md) | The `slice_only` policy the seam inherits at selection and at open |
| [`supplements.md`](supplements.md) | The supplement tables a dimensional shape carries — in the table set and the selection domain, every gate at open |
| [`date-dimension.md`](date-dimension.md) | The generated calendar a dimensional shape carries — in the table set and the selection domain; the per-ask range guard |
| [`pending/query-tables.md`](pending/query-tables.md) | The tables an author's query makes of a dimensional shape's finished ones |
| [`anchor.md`](anchor.md) | The `EffectiveAnchor` both tiers render wallclock through |
| [`temporal-elections.md`](temporal-elections.md) | The election vocabulary tier 2 renders by reusing the modes' own compile and validation surfaces directly |
| [`notices.md`](notices.md) | The mode-neutral notice channel both tiers deliver through; `column-absent-from-corrupted-bundle`, `elected-key-duplicate`, and tier 2's `reference-unrenderable` and `window-key-duplicate` |
| [`defect-visibility.md`](defect-visibility.md) | Where each declared defect shows in each mode, tier 1 and tier 2 included; the algebra's conditions are this doc's (§ One event-time line, inclusive T) |
| [`corrupters.md`](corrupters.md) | The marked bundle and the `duplicate_rows` copies tier 1 plays with notices and a fixed copy order |
| [`migrations/loom-base-format-15.md`](../migrations/loom-base-format-15.md) | What loom meets on this surface: changed calls, columns, notices, and the real-scale latency figures |
| [`migrations/loom-base-format-19.md`](../migrations/loom-base-format-19.md) | What the move to base format 19 adds for loom: the manifest's `emit.forked_at` and the pass-through columns a selection can meet; no call changes |
