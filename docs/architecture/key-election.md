# Key Election

The emit carries up to three identity surfaces per record — the opaque
`record_id` (always), the dense `record_index` (always), and the
projection-minted `presentation_id` where the `presentation_keys` registry
claims it. This doc owns the cross-mode **key election** surface: a top-level
`keys` config block electing, per kind, which surface presents as that
kind's exported identity, with every referencing column rendered in its
*target* kind's elected surface. Each kind carries exactly one elected surface.
Four modes consume it — source, base, dimensional,
and streaming (where the elected surface is the message key — § Rendering:
streaming). The flagship shape is the fully-declared kind, where
every identity and edge value is an operational code (`location: ALPHA_007`
joined to a table keyed `ALPHA_007`) rather than a substrate id the contract
forbids consumers to interpret. Forge never mints and never formats — it selects
among surfaces the emit already carries and lines the edges up. Absent the
block, every mode keys and renders record identity by `record_id`.

**Source:**
[`exporters/election.py`](../../src/fabulexa_forge/exporters/election.py)
(`resolve_election`, the `Election` view, the presentation-claim gate
`check_surface_declared`, the identity-translation relation
`build_identity_translation_sql`, the render-time uniqueness guard
`check_elected_key_unique` and its `elected-key-duplicate` notice),
[`exporters/edge_render.py`](../../src/fabulexa_forge/exporters/edge_render.py)
(`build_edge_render` — the shared reference rendering every mode but streaming
composes — `EdgeRender`, `UnrenderableSite`, `report_unrenderable_references`),
[`derivations/translated_order.py`](../../src/fabulexa_forge/derivations/translated_order.py)
(`build_translation_relations` — steps 1–3 of the translated order, shared with the
truncated presenter — and `least_key_relation_sql`),
[`exporters/dimensional/populations.py`](../../src/fabulexa_forge/exporters/dimensional/populations.py)
(`resolve_fk_surface` — an FK edge's resolved surface),
[`derivations/presentation_key.py`](../../src/fabulexa_forge/derivations/presentation_key.py)
(the presentation-key join relation),
[`exporters/keys_init.py`](../../src/fabulexa_forge/exporters/keys_init.py)
(`propose_key_election` / `render_keys_block` — the cross-mode `init` election
menu, § `init` proposals),
[`config/models.py`](../../src/fabulexa_forge/config/models.py) (`KeySurface`,
`ExportConfig.keys`, `FkClause.target_key`),
[`errors.py`](../../src/fabulexa_forge/errors.py) (the `Election*` /
`ElectedKeyDuplicate` taxonomy). Tests:
[`tests/exporters/test_election.py`](../../tests/exporters/test_election.py),
[`tests/derivations/test_presentation_key.py`](../../tests/derivations/test_presentation_key.py),
plus per-mode suites (`tests/exporters/{source,base}/test_election_{plan,renders}.py`,
[`tests/exporters/dimensional/test_election_fk.py`](../../tests/exporters/dimensional/test_election_fk.py),
[`tests/exporters/streaming/test_election_stream.py`](../../tests/exporters/streaming/test_election_stream.py)),
the reference-rendering suites ([`tests/exporters/test_edge_render.py`](../../tests/exporters/test_edge_render.py),
[`tests/derivations/test_translated_order.py`](../../tests/derivations/test_translated_order.py),
`tests/exporters/{source,base,dimensional,streaming}/test_unresolved_references.py`)
and [`tests/exporters/test_elected_key_guard.py`](../../tests/exporters/test_elected_key_guard.py).

## Boundary

- **In:** the config `keys` block and dimensional's per-edge `fk.target_key`;
  the sidecar (records kinds and `Sidecar.presentation_keys()` — the strict
  accessor, read through the flat `PresentationKeys` view's `kinds()`, consumed
  as the reader ships it); at render time, the record-index and
  presentation-key join relations from the derivations layer.
- **Out:** the resolved, gate-checked `Election` view every mode plan consumes
  (none re-derives it); refusals (`ExportError` subclasses); identity and
  referencing columns rendered in elected surfaces; two data-level notices — the
  uniqueness guard's `elected-key-duplicate` (on a marked bundle in every mode, and
  in source on any bundle) and the rendering's `reference-unrenderable`
  ([`notices.md`](notices.md)). Every static gate's failure is an error.
- Election resolution is a pure function of (sidecar, config); the uniqueness
  guard and the `reference-unrenderable` count are its data-touching checks, and
  neither changes a rendered value.

## Semantics

### The election grammar

An election addresses a **kind** — a declared type or an engine kind with a
`records__<kind>` table in the emit — and names one of three surfaces, by their
contract column names:

| Surface | Type in output |
|---|---|
| `record_id` | `VARCHAR`, verbatim |
| `record_index` | `BIGINT` (digit-rendered in a referencing column whose declared targets' surfaces differ in type — § Referencing columns over declared targets) |
| `presentation_id` | The sidecar's declared `presentation_id` type |

| Config shape | Meaning |
|---|---|
| `<kind>: <surface>` | The kind's election |
| `<kind>: <any non-surface value>` (a mapping included) | Load-time error — the value fails the `KeySurface` type |
| Kind absent from `keys` | `record_id` throughout (the default) |

`Election.surface_for(kind)` is total over the emit's kinds. One kind, one
surface: every table, stream, and edge that renders a kind's identity renders
that kind's one elected surface, so no identity column and no message key ever
carries a mix.

### Static gates (load/plan time, before any data is read)

All gates resolve from the sidecar and config alone — deterministic, data-free.
The `presentation_id` gate consults the strict accessor, so an incoherent
`presentation_keys` block fails any election-bearing export exactly as it fails
`declare_keys` — on the paths that consume claims, never elsewhere. The gates
run at two moments, both before any data is read: the **resolution gates** at
election resolution (they need only sidecar + config), and the **edge and
publication gates** at a mode's plan step (which surface an FK resolves, and
which surfaces a stream publishes, is mode knowledge).

| Gate | Runs at | Rule | On violation |
|---|---|---|---|
| Kind exists | resolution | Every `keys` key names a kind with a declared `records__<kind>` table | `ElectionKindUnknown` |
| `presentation_id` claimed | resolution | A kind electing `presentation_id` carries a `presentation_keys` claim (it is in `PresentationKeys.kinds()`) | `ElectionPresentationUndeclared`, naming the electing site, the kind, and (when the block is absent entirely) that the emit carries no claims |
| Published `presentation_id` claimed | mode plan (streaming) | A stream *publishing* `presentation_id` through its `identity` projection (§ Identity publication), elected or not, publishes it on a claimed kind | `ElectionPresentationUndeclared`, naming the stream and surface |
| Edge `presentation_id` claimed | mode plan (dimensional) | An FK resolving `presentation_id` — inherited or explicit `target_key` — targets a dim whose source kind is claimed | `ElectionPresentationUndeclared`, naming the edge and the kind |
| Dim-key agreement | mode plan (dimensional) | An FK inheriting a non-`record_id` surface targets a dim whose declared `key` projects that surface (§ Rendering: dimensional) | `ElectionDimKeyDisagrees` |

The three `presentation_id` gates are one check (`check_surface_declared`) run
on every kind target: the table identity election, a dimensional FK's resolved
surface, and a stream's published surfaces. The built-in surfaces
(`record_id`, `record_index`) always pass.

The kind-exists gate has a consequence worth naming: an emit legally omits
`records__<K>` when kind *K* has no records in the slice, so a config electing
*K* applies only to emits that carry it — on any other emit the election fails
loudly rather than silently ignoring an entry (Principle #7). The strictness is
also what makes every *edge* resolvable by construction: a kind absent from the
emit cannot carry an election, so an edge into it renders the default verbatim
`record_id` and needs no join — no separate target-presence gate exists because
none is reachable.

### The identity join relations

A table's own identity column reads its own records row's surface column, each row
its own key (a duplicated record's copies each their own, a nulled key `NULL`). A
referencing value in a non-`record_id` surface is read from the edge's own
`ref_index__` cell at a cell site, and otherwise **re-derived at the site's horizon**
through a join relation keyed on `record_id` — never trusted from an after-image
(§ Rendering a reference: cell sites and translated sites):

| Surface | Relation | Provenance |
|---|---|---|
| `record_index` | the record-index derivation | verbatim, creation-constant |
| `presentation_id` | the presentation-key derivation — the record-index relation's exact sibling: horizoned + end-of-tape entry points, creation-time filter, verbatim projection, `DISTINCT`, `active` never a predicate ([`derivations.md`](derivations.md) § The presentation-key derivation) | genesis-minted, never re-minted, never in `history` — creation-constant by the same argument that makes the record-index projection temporally honest |

Both relations are `DISTINCT (record_id, key)`, and the uniqueness guard counts
them as they are (§ The elected-key uniqueness guard). A translated site never joins
them directly: it joins `least_key_relation_sql` over them
([`translated_order.py`](../../src/fabulexa_forge/derivations/translated_order.py)) —
one row per `record_id`, its value the record's **least key** (a typed `MIN` over the
surface, `NULL`s ignored; `NULL` only when the record carries no non-`NULL` key) — so
no referencing column, junction owner or member column, `item_id`, `changes` reference
or foreign key multiplies a row on *any* emit, a conflicting duplicate's two keys
included. A records source's event-log `item_id` (the event's own record) translates
through `build_identity_translation_sql`, the same least key as a `VARCHAR` lookup.
On a conformant emit every form equals the joined value; the least key is a value the
emit carries. The relations compose at the same horizon as the table's
value reconstruction — end-of-tape, `slice_at: T`, or the incremental window's
end — the modes' horizon-binding rule. A table with no value-reconstruction
horizon composes the end-of-tape entry point: the event log (its span
*is* the tape) and every dimensional table (the mode is horizonless; FK
resolution is slice-state). For a windowed event log the window's horizon and
end-of-tape are provably equal — a record's creation precedes its every event —
so this is one rule, not two.

### Rendering a reference: cell sites and translated sites

One rule decides every reference cell's value in every mode
(`build_edge_render`, [`edge_render.py`](../../src/fabulexa_forge/exporters/edge_render.py);
streaming applies the same order through its identity index, § Rendering:
streaming). It renders the bundle's own statement of the edge: the edge's own
records cells where they are the statement (the tape's end), the target's
identity elsewhere, and on a corrupted bundle the orphan key the corrupter
recorded for an id that names no record. Every place a mode renders a reference
value is one of two sites:

| Site | What is rendered | Where it occurs |
|---|---|---|
| **cell site** | a records reference's value at the tape's end, read from its own records row | a source state table at the tape's end (or a horizon past `slice_at`); base at the tape's end; a dimensional FK or lookup hop resolved from a records row (the last hop of a `via: value` chain included) in the one-shot export or a drip window whose end passes `slice_at`; the after-image of a streaming or tier-1 closing `r` |
| **translated site** | an id that is not its own records row's tape's-end cell | a value reconstructed from `history` (any event after-image, any horizon before `slice_at`, any SCD-2 version, a point-in-time `as_of` FK, a `via: value` FK with no further hop); a records-row hop in a drip window before `slice_at`; a membership member id; a junction owner id; an event-log `changes` value; a membership source's `item_id`; a dimensional membership FK |

For a non-`NULL` id in the surface *S* the kind the row names elects (a `NULL` id
renders `NULL` everywhere):

| Site | *S* = `record_id` | *S* = `record_index` | *S* = `presentation_id` |
|---|---|---|---|
| cell site | the `prop__<p>` cell | the `ref_index__<p>` cell | the translated order (the bundle carries no presentation cell for an edge) |
| translated site | the id (a `record_id` column holds any id) | the translated order | the translated order |

**The translated order.** At a translated site the value is the first answer of:

1. **Resolved at the horizon.** The target kind's identity relation at the site's
   horizon holds the id: its least key. The relation is read by unqualified table
   name, so it binds a truncation shadow when one wraps the query.
2. **A later record.** The target's identity relation at the emit's own tape's end,
   read schema-qualified from the physical `main."records__<K>"` beneath any shadow,
   holds it: the record exists but was created after the horizon (a point-in-time
   dangle, `mispoint_reference`'s `created_after_reference`). Its own key renders — a
   real key that joins no row at that horizon.
3. **A recorded orphan.** `Sidecar.orphan_keys` holds `(kind, id)` with a key in *S*
   (`build_orphan_key_relation_sql`): that key. A deleted target renders its old key;
   a dangle renders `-(n+1)` (`-1` for the run's first sentinel) or its minted
   presentation key; a mistyped id renders the slip of its target's key
   ([`corrupters.md`](corrupters.md) § Orphan keys).
4. **A `VARCHAR` column.** The id verbatim.
5. **Otherwise** `NULL`, counted by the `reference-unrenderable` notice.

A stream never reaches step 5: a JSON field can hold a string whatever its type is, so step 4
answers there for every field, one typed as a number included (§ Rendering: streaming).

A step answers when its relation holds the id, so a record whose least key is `NULL`
(a nulled `presentation_id`) renders `NULL` at the step that holds it, never a later
step's value. Steps 1–3 are `build_translation_relations`
([`derivations.md`](derivations.md) § The truncated-tape surface composes the same
relations for its `ref_index__` re-derivation, so the two cannot drift); steps 4–5
depend on the column type, which only the render knows. Every step's key is cast to the
column's type through the one cast function ([`declared-types.md`](declared-types.md)), so a
`VARCHAR` column receives each kind's key as text and a UUID-keyed target renders a
UUID.

- **The kind the row names** is the fixed reference's target, the row's
  `ref_kind__<p>`, or the member pair's `member__<f>__kind`; when that kind half is
  `NULL` on a column with exactly one declared target, that target. A kind outside the
  declared targets, or a `NULL` kind over several targets, has no key (steps 4–5).
- **The column type is an input** (`column_type`): the mode's plan-fixed type from the
  rendered-type rule (§ Referencing columns over declared targets), `BIGINT` for
  base's `<p>_key` whatever the election. The data never changes it.
- **Each step joins on one equality.** An any-kind or member column's kind match is
  folded into each step's join key (`CASE WHEN <kind matches> THEN <id> END =
  step.record_id`), not added to the `ON` as a left-only conjunct, which DuckDB plans
  as a nested-loop join. The joins are one-to-one per spine row, so no step
  multiplies a row.
- **Step 2 is silent on a clean emit.** It changes a value only where a reference
  names a record created after the site's horizon; C17 checks resolution, not timing,
  and the base layer's no-forward-reference guarantee (Principle 4) is what keeps it
  silent. `mispoint_reference`'s `point_in_time_dangling_reference` is its declared
  break. Steps 3–5 need an id that names no record, which no conformant emit carries.

**When step 5 occurs.** Each case reaches `NULL` only in a non-`VARCHAR` column:

| Case | Why no key is knowable |
|---|---|
| an orphan no corrupt run recorded: an unmarked bundle carrying an unresolved id (hand-edited, or made by another tool), a marked bundle edited after `corrupt`, or a `forge_corruption` entry written without `orphan_keys` | no record exists and no corrupter kept its key |
| a member pair whose kind half `null_cells` nulled, on a field with several declared targets of one non-`VARCHAR` surface type | the row names no kind, so no kind's key applies |
| a row whose kind cell names a kind outside the column's declared targets | no corrupter writes a kind cell other than to `NULL`; only a hand edit produces it |
| a tracked any-kind reference rebuilt from a `history` value whose kind a `mutate_cells` broke (`oredr:o03`), or that has no colon on a column declaring several kinds | the value names no kind, so no kind's key applies |
| a dangled id under a `presentation_id` surface whose declared type is neither a `VARCHAR` nor a signed integer type; a mistyped id whose target's key is `NULL` or has no legal slip | the corrupter recorded no key |

On a bundle that `corrupt` made from a conformant emit, with no edit after it, the first
and third cases do not occur.

**The `reference-unrenderable` notice.** `report_unrenderable_references` delivers one
notice per output (table, column) whose rendering reaches step 5 on at least one row,
with the row count, the column's surface and type, the target kind(s), and the
remedy: an election of `record_id` for the target kind renders every unresolved
reference verbatim. Each site (`UnrenderableSite`) carries the count over the
compiled table's own `FROM` and joins, so a fan-out counts each rendered row. The
count runs after the compile and before any data is written, per compile — each drip
window and each tier-2 ask delivers its own — in table, then output-column order. It
fires on any bundle, marked or not: it reports a policy outcome (a value the column's
type cannot hold), not a config error, and never changes output or exit status. The
remedy text is the same on every column; on base's `BIGINT` `<p>_key` it shows the
ids in the `prop__<p>` column beside it, not in the key. A reference rendered by steps
1–4 draws no notice: the data shows it, `defects.json` is the answer key, and a stderr
count would hand a student the answer. A place that can carry the id never draws it — a
streamed field, an event-log `changes` entry. A stream has its own count of the ids it sends
raw in a field typed as a number, `stream-value-sent-as-text`: they break a consumer that
holds the field to its type.

### The elected-key uniqueness guard

When a kind's identity renders in a non-`record_id` surface, the export checks
at render time, over a composed identity relation projecting
`(record_id, <surface>)`, the four counts of the one shared aggregate
`elected_key_counts` (rows, distinct `record_id`s, distinct values, `NULL` values):

```
row count  =  COUNT(DISTINCT record_id)  =  COUNT(DISTINCT elected value)
```

with the elected value non-NULL throughout. The check ranges over the join
relation, never the output rows (the event log legitimately repeats an item's
identity once per event; a junction repeats its owner's per binding), and the
relation spans the whole kind. Where it runs, per mode:

| Mode | Guarded relations |
|---|---|
| Base | Each emitted table's self identity relation, when its kind's election is non-`record_id` — before any writer runs |
| Dimensional | Every FK column whose resolved surface is non-`record_id`: the destination dim's source kind's identity relation — the relation the FK render joins, which is also the dim's own key relation, so one check covers both sides of the join |
| Streaming | Every (kind, surface) a stream renders — the message key, each published identity surface, and each reference translation — once per pair, in a pre-pass before the first event (§ Rendering: streaming) |
| Source | Every `(kind, surface)` the invocation renders — a state table's identity, a referencing column's declared target, a junction owner or member target, the event log's `item_id` or a `changes` reference — once per invocation, at the end horizon ([`source.md`](source.md) § Identity and key election) |

The three-way equality is deliberate: distinct-values-versus-rows alone would
pass the one corrupted shape `DISTINCT` cannot collapse — a duplicated row
whose elected value was then mutated (`duplicate_rows` + `mutate_cells`
reaches `presentation_id`, unlike `record_index`, whose identity columns sit
outside every cell operation's eligible population) yields two relation rows
for one `record_id` with *distinct* values. A nulled or mutated `presentation_id`
fails it too.

The guard is deterministic (no sampling) and runs per window under an
incremental invocation. `check_elected_key_unique(emit, relation_sql, kind, surface,
context_label, notice_sink)` counts the `DISTINCT` relation, never the least-key
relation, so a record with two keys remains visible to it. What a violation does
depends on the bundle and the mode:

| Bundle | Source | Base, dimensional, streaming |
|---|---|---|
| marked (`base.json` carries `forge_corruption`) | `elected-key-duplicate` notice; the export proceeds | `elected-key-duplicate` notice; the export proceeds |
| unmarked | `elected-key-duplicate` notice; the export proceeds | `ElectedKeyDuplicate` refusal naming the table, edge or kind, the surface and the four counts |

The notice text is one (`elected_key_duplicate_notice`): `elected key '<surface>' of
kind '<kind>' is not one-to-one with record_id (rows=…, distinct record_id=…, distinct
<surface>=…, NULL <surface>=…); rendered by <label>; the export proceeds with the
emit's rows as they are`, with `; a reference to a record with more than one
<surface> renders its least <surface>` appended when rows exceed distinct
`record_id`s. Source's label names its rendering columns; base's the table's
identity column (`customer.id`), dimensional's the FK column
(`fact_order.customer_key`), streaming's the kind (`kind 'customer'`). When the
export proceeds, each table's own identity column renders each row's own key (`NULL`
renders `NULL`; a duplicated record's copies keep their own), every translated site
renders the record's least key, and a stream's message key is the row's own key (a
`NULL` key is legal on every sink).

The guard complements, not replaces, the static gates — the registry describes the
emit as produced, and a downstream corruption may falsify it (the contract
anticipates exactly this). Election makes the surface *the* join identity of the
output, so on an unmarked bundle — where no corrupt run declared the break — emitting
silently-broken joins would violate integrity preservation (Principle #4), and base,
dimensional and streaming refuse. A marked bundle carries its own answer key, and
the corrupted-bundle posture applies: it exports as well as it can.

### Identity publication

Identity has two layers, and the election means something different in each:

| Layer | What identity means there | Who decides |
|---|---|---|
| Derivation | Complete: a fold carries `record_id` and the kind's `presentation_id`, always, so every consumer can key and re-derive from one honest row | The contract — never a config |
| Publication | Projected: what a published row actually carries, and under what names | The author, per publishing declaration |

The row-state-events fold has three consumers with three audiences — the
streaming engine, the source event log, the playback seam. A projection applied
in the fold would be one consumer's presentation choice imposed on the other
two, so the fold stays complete and each publishing layer projects **above** the
composed relation, never inside a shared resident (`mode: base` and the
incremental driver read the same state-at resident).

At the publication layer the unifying rule is that **identity columns are never
auto-projected** — every publishing surface states what it publishes:

| Publishing layer | How the author states it |
|---|---|
| Source | Each declared table's `columns` list; the identity column renames by the elected surface's contract column name |
| Dimensional | Author-declared dim columns |
| Streaming | The per-stream `identity` projection ([`streaming.md`](streaming.md) § Identity projection) |
| Playback tier 1 | The record selection's `identity` tuple ([`playback.md`](playback.md)) |
| Base | The one deliberate exception: the standalone surrogate ships auto-projected beside the re-derived key columns ([`base.md`](base.md) § Boundaries) |

Projection control exists where publishing costs something — where a row leaves
as an untyped map for a consumer who did not declare a schema (the streaming
wire, the seam's tier-1 maps). It does not reach typed fields like
`PlaybackEvent.record_id` / `.presentation_id`, where an unread field costs
nothing and removing one would conflate "no surrogate" with "suppressed".

On a stream, every published surface — elected or not — runs the election's
presentation-claim gate and the render-time uniqueness guard, so no identity
column reaches a published row unexamined; the gated set widens, the gates do
not change. The playback seam is outside
this by its own contract rather than by omission: the uniqueness guard is a
data check that permissive totality forbids (a corrupted surrogate must play,
not refuse — on a corrupted tape the colliding surrogate is the deliverable the
answer key scores against), and the static claim gate would require
tier 1 to reach up into the election, which the layer direction forbids. The
seam's control is projection alone, and it declares its own surface vocabulary
as string literals rather than importing the config's `KeySurface` — the two
layers share the concept and the surface names, not a Python type.

### Rendering: source

Source's tables are author-declared ([`source.md`](source.md) § Populations and
declared tables); each state table is one kind's. The elected surface renders as
each state table's identity column, and every referencing column renders its
target kind's election:

| Render site | No election / `record_id` | `record_index` | `presentation_id` |
|---|---|---|---|
| State-table `id` | `record_id` verbatim | `BIGINT` index, the row's own `record_index` | declared type, the row's own `presentation_id`; the standalone `presentation_id` payload column is absorbed (it *is* `id` — emitting both would duplicate a column) |
| Reference-valued `prop__<p>` → `<p>` (state render) | verbatim | at the tape's end the row's own `ref_index__<p>` cell (cell site); at an earlier horizon the translated order | the translated order at every horizon |
| Any-kind `prop__<p>` → `<p>` beside `<p>_kind` | verbatim | per the row's named kind's election, typed by the rendered-type rule (§ Referencing columns over declared targets) | same |
| Junction owner `<K>_id` | verbatim | owner kind's election, the translated order | same |
| Junction member `<f>_id` | verbatim | per the member row's kind's election over the field's declared targets, typed by the rendered-type rule (the `<f>_kind` column is the disambiguator; cross-kind columns carry no uniqueness claim, per the contract's consumer rules) | same |
| Event-log `item_id` | fold's `record_id` (owner's, for a membership source) | the audited kind's election via the identity join — populated on deactivation rows too (identity is not an after-image); a membership source's owner by the translated order | same |
| Reference-valued entries inside event-log `changes` | verbatim after-image strings | the translated order as text (`changes` is a text carrier, so step 4 renders an id no step resolves verbatim and `changes` never draws `reference-unrenderable`); entry omission and update detection compare the raw values before translation | same |

Absorption is the `presentation_id` election's effect alone: under a
`record_id` or `record_index` election the standalone `presentation_id`
payload column ships verbatim.

The junction member and owner columns and every state table under the horizon compile
(a drip window or a tier-2 `state(T)` before `slice_at`) are translated sites; a state
table at the one-shot export, or at a horizon past `slice_at`, is a cell site
([`source.md`](source.md) § The `state` render). So a dangle renders `-1` under
`record_index` and a deleted target its old index, at every site.

The event log's `item_id` is a kind-targeted edge render, not a thing-table
identity column: each row's `item_id` renders its item-type's one elected
surface, and no gate applies across item-types — the full contract is
[`source.md`](source.md) § The event log.

`rename` addressing follows source identity, so a state table's identity-column
rename key is the elected surface's contract column name (`record_index`,
`presentation_id`, or `record_id`); a rename keyed on a surface the election
absorbs or leaves unrendered is unsatisfiable and errors
(`SourceColumnUnresolved`, the message naming the election).

### Rendering: base

The index keys (`<kind>_key`, `<p>_key`) always ship; election chooses the
id-space *value* surface beside them. Self columns follow the table's **own**
kind's election; each edge's value column follows its **target** kind's
election — the two axes are independent:

| Own election | Self identity columns |
|---|---|
| none / `record_id` | `<kind>_key`, `id` |
| `presentation_id` | `<kind>_key`, then the elected value column — default name `id` (it occupies the id-space slot), rename key `presentation_id`; the standalone `presentation_id` payload column is absorbed |
| `record_index` | `<kind>_key` only — the id-space self column is dropped; the index key *is* the election |

The standalone `presentation_id` payload column (present when the kind carries
it) is independent of the identity slot: absorbed under the table's own
`presentation_id` election, verbatim under `record_id` or `record_index`.

| Target kind's election | Per-edge columns |
|---|---|
| `record_id` (default) | `prop__<p>` verbatim, `<p>_key` |
| `presentation_id` | `prop__<p>` renders the target's `presentation_id` (its declared type), `<p>_key` untouched by the election |
| `record_index` | `prop__<p>` dropped — it would duplicate `<p>_key`, which already carries exactly this surface |

An any-kind edge applies the per-edge rule per row, to the kind the row's
`ref_kind__<p>` names: `prop__<p>` renders that kind's elected surface, typed by the
rendered-type rule over the declared targets, and is dropped only when its
`references_kinds` is non-empty and every declared target elects `record_index`
(`ref_kind__<p>` and `<p>_key` then still ship).

`rename` addressing follows the same rule as source: the self value column's
rename key is the elected surface's contract column name, and a rename keyed
on a column the election absorbed or dropped is unsatisfiable and errors.

Dropping is reshaping, not fabrication. Base's `<p>_key` is a `record_index`-surface
site whatever the election (`BIGINT`): at the tape's end it is the row's own
`ref_index__<p>` cell (a cell site, on any bundle), at `slice_at: T` before the tape's
end and in an incremental window ending at or before `slice_at` the translated order.
`prop__<p>` reads its own cell under `record_id`, and under a `presentation_id` target
election takes the translated order in that surface at every horizon. The condition
table for an elected edge value column:

| Condition | `prop__<p>` under the target's `presentation_id` election |
|---|---|
| Property absent on the record | `NULL` |
| Target created before the horizon | target's least `presentation_id` |
| Target created at-or-after the horizon (a forward reference: only a corrupted bundle) | the target's own `presentation_id` (step 2) |
| Deleted target, or dangled sentinel, on a marked bundle | the key the corrupt run recorded (its old key, or the minted key) |
| An orphan no corrupt run recorded | the id verbatim when the column is `VARCHAR`, else `NULL` with `reference-unrenderable` |

A conformant emit reaches only the first two rows. A `NULL` key on the target kind is
a corruption, which the uniqueness guard reports or refuses on the target kind's own
table when that table is emitted (§ The elected-key uniqueness guard). The pair
`prop__<p>` + `<p>_key` under the default `record_id` election is the
maximally-informative shape: the raw id beside its index.

### Rendering: dimensional

`fk.to` names a declared dim table; the edge targets that *table*, so an FK
column renders exactly **one** surface, and its identity relation is the
destination dim's source kind's (`source.kind`) — the whole kind's relation. The
edge's resolved `record_id` is first narrowed to the destination dim's population
(the record ids its grain relation holds, so a target the dimension's `where` or `state` leaves out renders
`NULL`); the identity relation then renders the surviving ids, so every surface
closes the same way and the uniqueness guard checks the whole kind.
`via: reference`, `via: membership` and `via: value` edges alike
([`dimensional.md`](dimensional.md) § Foreign keys).

An `fk` edge without `target_key` inherits the destination dim's source kind's
election (`resolve_fk_surface`). An explicit `target_key` — `record_id` /
`record_index` / `presentation_id` — overrides per edge. Inheritance is
resolution-time only; the config value the author wrote is never rewritten.
`presentation_id` resolution (inherited or explicit) requires the dim's source
kind registry-claimed (`check_surface_declared`, naming the edge). The explicit
`target_key: presentation_id` is gated whether or not a `keys` block is
present — its column-presence condition is the registry-membership gate
(statically earlier than any data read).

Under a non-`record_id` resolved surface, a target that is a record of the
destination kind renders its key in that surface; a target that is no record of it —
a deleted or dangled target, or a later record at a drip window's horizon — renders
the cell or the translated order, an orphan's recorded key, so a corrupted bundle's
warehouse carries the corrupted bundle's dangling key. A target filtered out of the
destination's population renders `NULL`. The full FK condition table, the cell site
(`resolved_index`) and the drip-window closure are
[`dimensional.md`](dimensional.md) § Foreign keys — the labeled-edge pathfind. An
explicit `target_key: record_id` renders every unresolved reference as its id.

**Dim-key agreement.** An FK's value is only useful if the destination dim is
keyed on the same surface. When the destination dim's source kind
carries a non-default election (and the edge does not override with an
explicit `target_key`), the dim's declared `key` must include a column whose
declaration projects that surface (`from:` the elected contract column);
violation is a load-time `ElectionDimKeyDisagrees` naming the dim, its
declared key sources, and the elected surface. The escape is one line — an
explicit `target_key` on the inbound edges, or re-keying the dim. This is the
same refuse-silently-broken-joins posture as the uniqueness guard, applied
statically: the two sides of every dimensional join are forced to agree before
any data is read.

### Rendering: streaming

Streaming's declared streams are topics, and the elected surface is the
**message key** ([`streaming.md`](streaming.md) § Message key). A stream
addresses one kind — a kind-shaped stream its own kind, a membership-shaped
stream its owner kind — so one stream carries one key surface by construction:
that kind's election. `where` selects rows, never the surface. The render sites
are:

| Render site | Rendering |
|---|---|
| Message key (every op, including the `d` tombstone) | The record's — for membership-events, the **owner's** — elected surface, as the one-entry key map `{<resolved output key>: <key>}` (the surface's contract column name, or its per-stream `rename` target — [`streaming.md`](streaming.md) § Output names and `rename`): the Kafka key, the JSONL `key` map, and the Debezium `d` key-only before-image |
| After-image identity (`c`/`u`; the membership `after`'s owner entries) | One entry per **published** surface — the stream's `identity` projection, the elected surface alone absent it ([`streaming.md`](streaming.md) § Identity projection) — each via its identity join at the fold's `record_id`, each under its resolved output key, in sidecar column order. Under a `presentation_id` election the surface publishes once, as identity; no surface ships unelected and undeclared |
| Reference-valued `prop__<p>` after-image entries | The target's elected surface through the target's identity join — the state-render analog |
| Membership `member__<f>` reference fields | The member row's kind's elected surface (`__kind` remains the disambiguator) — the junction-member analog |

An elected value has its surface's wire type at every site
([`streaming.md`](streaming.md) § Values on the wire): `record_id` is a string,
`record_index` a number, `presentation_id` what its kind declares. A key and a reference to
it are therefore equal JSON values. A reference that may name several kinds has the type
their elected surfaces share, and is a string for every row when they differ. A kind stream's message key and identity
fields are the event's own records row's cells (`null` for a nulled key; each copy of
a duplicated record its own); a membership stream keys by its owner through the
identity index below.

**The identity index.** `build_stream_identity(emit, resolution, notice_sink)`
([`streaming/engine.py`](../../src/fabulexa_forge/exporters/streaming/engine.py))
collects, statically from the resolved streams, every (kind, non-`record_id` surface)
the streams render, runs the uniqueness guard on each in sorted order, and builds each
pair's `record_id` → key index, each key in the surface's wire type, by the translated order at the tape's end: the
record's least key at the **end-of-tape entry point** (a record's creation precedes
its every event — the event-log argument), then the recorded orphan key, else the
raw id. **Step 4 answers in every streamed field**, whatever type its schema declares: an id
no step resolves goes out verbatim, a JSON string even where the field is a number. That is
an orphan no corrupt run recorded, an id whose row names no usable kind, or an any-kind value
whose kind was broken (`oredr:o03`). Such an id is counted by `stream-value-sent-as-text`, and
streaming emits no `reference-unrenderable`. The keys a corrupt run recorded (`-1`, a slipped
index) are step 3's and stream as numbers. Under `keys: {owner: record_index}`, a reference
to an owner `ghost` that no record and no corrupt run knows:

```json
{"seq":5,"op":"u","ts":"2024-01-11T00:00:00+00:00","entity":"gadget","key":{"record_id":"g0"},"after":{"record_id":"g0","owner":"ghost"}}
```

A record present in the index with a `NULL` least
key streams `null` there, as the edge render renders `NULL` — streaming the raw id
would leak `record_id` under a `presentation_id` election and hide the nulled key.
The index is a pre-pass: the stream engine builds it right after resolving the
streams and before the first event, so an unmarked bundle's `ElectedKeyDuplicate`
comes before any event is released (the mixer raises at its seed); the playback
head builds it at the first pull of any ask and keeps it, so a seek's two phases and
later asks deliver one notice. The per-stream `identity`
projection widens the gated set: every published surface, elected or not, runs
the presentation-claim gate and the uniqueness guard (§ Identity
publication). The canonical order and merge key
still read the fold's `record_id`: election renders identity, it never
re-sorts. Every electable surface is creation-constant, so a record's events
keep one key for life and the `d` keys the tombstone — the compaction property
the gates guarantee.

### Referencing columns over declared targets

In source and base, a referencing column renders, per row, the elected surface of the
kind that row names, over the column's **declared targets** — the reference graph's
answer ([`derivations.md`](derivations.md) § The reference-resolution derivations):
a fixed reference's one kind, an any-kind `prop__<p>`'s `references_kinds` (the row's
`ref_kind__<p>` naming its kind), a member field's `member__<f>__kind`
`references_kinds`, a junction owner's `record_kind`. Which tables exist never enters
the answer. One **rendered-type rule** (`rendered_reference_type`, in
[`election.py`](../../src/fabulexa_forge/exporters/election.py)) types every such
column, and source's event-log `item_id` over its sources' surfaces:

| Elected surfaces of the declared targets | Column type |
|---|---|
| One target, or every target's surface of one type | That type — `VARCHAR` for `record_id`, `BIGINT` for `record_index`, the declared `presentation_id` type |
| Targets whose surface types differ | `VARCHAR`, a `record_index` digit-rendered |
| No target (`references_kinds: []`) | `VARCHAR`; every value renders verbatim (no surface to translate to) — on a conformant emit every value is `NULL`, since no rule can fill the column |

A row whose kind column names a kind outside the declared targets (a corrupted cell)
renders its id verbatim, untranslated, when the column is `VARCHAR` — the label
render's identity fall-through applied to identity — and `NULL` when the column's
plan-fixed type cannot hold it, its kind column still naming the undeclared kind,
counted by `reference-unrenderable` (steps 4–5 of the translated order); the render
never errors on it. The no-target column is the same rule: every non-`NULL`
value names a kind outside the empty set. Cross-kind values carry no uniqueness claim;
the kind column disambiguates. Streaming applies the same rule to
the JSON type of a reference's id: the targets' one type, or a string when they differ
(§ Rendering: streaming).

### `init` proposals

`init` proposes the `keys` block as a **visible election menu**, in every mode
(dimensional, source, streaming) — the pick is the feature, so the generated
config shows the choice, not just a value. The proposal is cross-mode and
sidecar-only, produced by `propose_key_election` and rendered by
`render_keys_block`
([`exporters/keys_init.py`](../../src/fabulexa_forge/exporters/keys_init.py)):
one renderer, spliced verbatim by the three mode `init` engines, so one menu
cannot render three ways — the menu is the first thing the proposal engines
emit that an author is meant to *edit*, and the single-producer discipline
holds for it exactly as it does for after-image column order.

| Kind state | Active proposal | Commented alternatives |
|---|---|---|
| Any kind | `record_index` | `record_id`; and `presentation_id` iff the kind is registry-claimed |

The rules:

- **The active proposal is uniform `record_index` across every kind.** It is
  always available (every emit carries `record_index`), needs no registry
  claim, and is gate-clean by construction: it elects no `presentation_id`,
  and the dimensional dim keys `init` proposes source `from: record_index`, so
  the dim-key agreement check holds. Because the proposal cannot fail its own
  gates, no repair pass exists — the keys block is gate-clean by construction,
  not by degradation.
- **Only resolvable alternatives are emitted.** A `presentation_id` line
  appears only for a registry-claimed kind (the strict accessor, sharing its
  refusal behavior) — an alternative that could not resolve would be a trap,
  not an offer.
- **Alternatives are resolvability-checked, not gate-checked.** An author who
  activates an alternative may still hit dimensional's dim-key agreement check
  (the proposed dim keys source `record_index`); that failure is loud and names
  its remedy.
- **Alternatives are a swap, not an uncomment.** The comment block leads with
  one line stating that an alternative replaces the active line. The safety
  net is load-time: every config loader parses through `load_yaml_mapping`
  ([`config/loader.py`](../../src/fabulexa_forge/config/loader.py)), which
  refuses a YAML mapping carrying the same key twice at any depth —
  `ConfigError`, naming the file, the key, and its line — a config-wide rule
  shared by the export, streaming, and corrupt loaders. Duplicate keys are
  refused rather than resolved last-wins, so activating an alternative while
  the active line remains is a named error, never silent order-dependent
  behavior.
- **No mode proposes author-intent surfaces alongside the menu.** A stream's
  `identity` projection, like `rename` and `where`, has no sidecar-derived
  value and is never proposed ([`streaming.md`](streaming.md)
  § `init --mode streaming`).

Dimensional's `init` aligns its dim proposals with the active election: each
proposed dim's key column keeps its default name and sources
`from: record_index`, so the dim-key agreement check holds by construction, and
the natural-key advisory comment naming `presentation_id` as the
contract-declared natural key is emitted for every registry-claimed kind. FK
candidates are comments and carry no `target_key` — an uncommented candidate
inherits, which *is* the aligned rendering. As with
every `init` output, the proposal lands in the author's file where they see,
edit, and own it.

### Interplay

| Feature | Interaction |
|---|---|
| Incremental | Elected values are creation-constant, so a record carries the same elected identity in every window of a run — the merge-key property. The `keys` block participates in the config fingerprint as any config field does. Windowed tables resolve their identity joins at each window's horizon (the horizon-binding rule); tables with no value horizon compose the end-of-tape entry point (§ The identity join relations). |
| `declare_keys` | On a DuckDB export with both features, the declared primary key follows the elected identity column; its table-wide uniqueness is guard-established in base, and in source — whose elected-key check reports by notice rather than refusing — the declared constraint itself is the enforcement point ([`declared-keys.md`](declared-keys.md) § Key resolution per output table). |
| `slice_only` | Prior and independent: an omitted reference property omits its edge in every encoding, election included. |
| Playback (tier 2) | Shaped playback compiles the same relations; a `slice_at: T` export and the base-shape compile over the tape truncated at `T` are column-for-column equal with election in the config — the end-of-tape entry points are structural, so truncation bounds them with no horizon computed. |
| Corrupt→export composition | Election composes over a corrupted emit like any config. Three sharpenings: a corruption that leaves the carried `presentation_keys` block incoherent fails the strict accessor on election-bearing exports (the claim-consuming-path posture); a corruption that falsifies the elected key itself (e.g. `mutate_cells` on `presentation_id`) draws the `elected-key-duplicate` notice on the marked bundle `corrupt` writes, and every table shows each row's own key (§ The elected-key uniqueness guard); an orphaned reference renders the key the corrupter recorded for it (§ Rendering a reference: cell sites and translated sites). Which defect shows where in each mode is [`defect-visibility.md`](defect-visibility.md). |
| `exclude` | An excluded target kind keeps its edge columns in every encoding (the base posture: the author who excluded the kind chose the dangling edge). The election gates still apply to the edge — exclusion changes emitted tables, not the reference graph. A `keys` entry naming an excluded kind is legal and composes the same way: the kind's own tables are not emitted, but edges into it render its elected surface (the records table is still in the emit — exclusion is an output choice, not an input one). |

## Invariants

1. **Determinism.** Election resolution is a pure function of (sidecar,
   config); rendered values are a pure function of (emit, config, code) —
   identical across runs.
2. **Faithful selection.** Every elected value traces verbatim to a base-layer
   cell (`record_id`, `record_index`, `presentation_id`, an edge's `ref_index__`
   cell) or, for an id a corrupt run orphaned, to the key that run recorded in the
   sidecar's `forge_corruption` member; forge mints, formats, and renumbers
   nothing.
3. **One kind, one surface.** Each kind carries exactly one elected surface,
   so no output table's identity column — and no declared stream's message
   key — mixes surfaces; a dimensional identity column is a single
   author-declared projection. Only a cross-kind junction member column
   varies per row, by member kind.
4. **Edges agree with identities.** Within one export, a referencing column
   and its target table's identity column render the same surface per
   kind, at the same horizon, so a join between them succeeds wherever the
   reference resolves. A reference that names no record renders a key that
   joins no row — the orphan the corrupter declared — never a fabricated match.
5. **Gates precede data.** Every election refusal except the uniqueness guard
   is static — load/plan time, sidecar-only, before any output exists. The
   guard and the `reference-unrenderable` count are the data-touching checks;
   they report or refuse, and never change a rendered value.
6. **Absence composes to identity.** A config without a `keys` block (or
   without an entry for some kind) resolves the affected kinds to the
   default `record_id` rendering. The one carve-out is dimensional's explicit
   `target_key: presentation_id`, whose registry gating applies with or
   without a `keys` block (§ Rendering: dimensional).
7. **One rendering rule.** Every reference value in every mode is a cell site or a
   translated site rendered by § Rendering a reference: cell sites and translated
   sites. Cell sites and translated sites render the same integer for the same
   orphan, because every `ref_index__` cell naming an orphan equals its recorded
   index ([`corrupters.md`](corrupters.md)).
8. **A conformant emit renders as the translation.** There every reference
   resolves (C17) and names no record created after its horizon, so each cell
   equals its translation and steps 2–5 never fire: no orphan key, no
   `reference-unrenderable`.

## Validation Rules

Parse-time, the config is emit-independent: `keys` (when present) is
non-empty and every value is a `KeySurface` literal — a mapping value fails the
type ([`config/models.py`](../../src/fabulexa_forge/config/models.py)
`keys_well_formed`); `fk.target_key` is a `KeySurface` literal by type.
Emit-dependent checks are deliberately export-time — the same config may be
applied to many emits.

Export-time, the gates are the table in § Static gates: the resolution gates
run inside `resolve_election`; the presentation-claim gate
(`check_surface_declared`) also runs in dimensional's per-table validation for
every FK's resolved surface and in streaming's identity-projection resolution
for every published surface; dimensional additionally runs the dim-key
agreement check (`check_dim_key_agreement` — § Rendering: dimensional).

Render-time, two data rules:

| Rule | Bundle | Outcome |
|---|---|---|
| `ElectedKeyUnique` (§ The elected-key uniqueness guard) | unmarked | `ElectedKeyDuplicate` in base, dimensional and streaming; the `elected-key-duplicate` notice in source |
| `ElectedKeyUnique` | marked | the `elected-key-duplicate` notice in every mode; the export proceeds |
| A translated site reaches step 5 | any | the `reference-unrenderable` notice; the value is `NULL`, the export proceeds |

## Rationale

- **Selection, never minting.** The operational identifier a projection mints
  (`ALPHA_007`) is the id a real operational system keys and references by;
  the substrate `record_id` is one the base-format contract forbids consumers
  to interpret. Rendering the minted identifier as the join identity is a
  reshape of surfaces the emit already carries; formats, prefixes, templates,
  and surrogate generation are the projection layer's job. Election therefore
  *selects* — and every elected value traces verbatim to a base-layer cell
  (Principle #3).
- **One config block, cross-mode.** Identity is a property of the exported
  dataset, not of one mode's grammar; a per-edge-only switch would force an
  author to repeat the choice per fact table with nothing checking the dim's
  own key agrees. The `keys` block states the choice once; dimensional edges
  inherit it, and the dim-key agreement check makes both sides of the join
  agree statically.
- **The registry is composed, not re-derived.** `presentation_id`
  electability comes from `Sidecar.presentation_keys()`, consumed verbatim
  through the flat per-kind view. A kind with no claim is distinguishable
  statically — so the gate refuses statically, before any data is read.
- **Re-derive at the horizon, never trust an after-image.** Elected values
  resolve through join relations on the records spine because identity
  surfaces are creation-constant; an after-image (`NULL` `presentation_id` on
  a deletion) reflects event payload, not identity. The join relations make identity rendering temporally honest at
  any horizon.
- **The guard exists because the registry describes the emit as produced.** A
  downstream corruption may falsify a claim the static gates accepted;
  emitting silently-broken joins from a bundle nothing declared broken would
  violate integrity preservation (Principle #4), so base, dimensional and
  streaming refuse an unmarked bundle. On a marked bundle the guard is a notice in
  every mode: a refusal would export nothing in three modes, against the
  corrupted-bundle posture (a corrupted bundle exports as well as it can), and the
  bundle's `defects.json` already declares the break. A notice on every bundle would
  reverse the deliberate refusal on bundles no corrupt run marked; an owner ruling
  that base, dimensional and streaming should match source there would change the
  call.
- **`init` proposes `record_index`** because every emit carries it, it needs
  no registry claim, and it is one dense, creation-constant space per kind —
  no gate can reject it.
- **At the tape's end a reference renders its own cells.** The `prop__<p>` id
  under `record_id`, the `ref_index__<p>` cell under `record_index`. Translating
  everywhere and falling back to the cell only when the translation misses would be
  two rules for one site, and it would hide an edge whose two encodings disagree.
  Never reading `ref_index__` is right only before the tape's end, where the cell is
  wrong; at the tape's end it is the bundle's statement, and on a conformant emit it
  equals the translation (C17). A contract change that dropped `ref_index__` would
  change the call.
- **The corrupter keeps a real orphan key for every id it orphans** (owner ruling).
  The orphans on a marked bundle are forge's own, so the maker of a defect keeps and
  declares its key: a deleted target's old `record_index` and a dangle's `-(n+1)` are
  the integers the corrupter already leaves in `ref_index__` cells, so cell sites and
  translated sites render one integer per orphan and export invents nothing. A `NULL`
  plus a notice, widening the column to `VARCHAR`, and a bundle-wide lookup assembled
  from other rows' cells all lost to it. A later record's own key (step 2) comes
  before the recorded orphan: a point-in-time dangle is a real record, and its real
  key is what an integer-keyed source would hold. A corrupter that orphaned ids
  without recording them would change the call — as a defect of that corrupter, not
  of the export.
- **No notice for a rendered unresolved reference; `reference-unrenderable` only at
  step 5.** A notice per unresolved column would repeat what the data already shows,
  and a count on stderr is the answer key. Dropping the notice would let a `NULL`
  lose a value the bundle has without the author hearing it — two of its four cases
  arise from `corrupt` itself (a nulled member kind, an unmintable presentation
  type). None of the four cases occurring on any published world, with hand-edited
  bundles out of scope, would make the notice dead code to delete.
- **The escapes for an unrenderable reference are explicit.** An author who wants
  every unresolved reference as its id elects `record_id` (or sets
  `target_key: record_id`); the pair `prop__<p>` + `<p>_key` under the default
  `record_id` election is the maximally-informative shape.

## Boundaries

- **Forge never mints.** No id formats, prefixes, templates, or surrogate
  generation. Formatting is the projection layer's surface; forge selects
  among surfaces the emit carries.
- **The reader and the C-set are consumed, not extended.**
  `Sidecar.presentation_keys()`, strict-on-read, and the conformance checks
  are composed as the reader ships them.
- **Dimensional identity columns are author-declared.** Election renders no
  dimensional identity column; its dimensional surface is edge defaults, the
  dim-key agreement check, and `init` proposals. `correlation:` columns are
  raw projections of reference-id columns, not resolved edges — verbatim
  `record_id`-space under any election; an author wanting the elected surface
  there declares an `fk` instead.
- **The record-index derivation and base's key-column contract** — naming,
  horizon binding, density-inherited-never-enforced, edge-keys-re-derived —
  are composed as owned by [`derivations.md`](derivations.md) and
  [`base.md`](base.md); election adds the sibling presentation-key relation
  and composes both.
- **The row-state-events fold is untouched by election.** Elected identity is
  joined onto the fold's output by the source and streaming renders; the
  fold's column set, ordering contract, and two-scope contract are the fold's
  own.
- **The playback seam composes no election.** Tier 1 sits below the modes and
  imports no config; its identity control is projection alone, and it runs no
  publication gate — permissive totality obliges it to deliver a corrupted
  tape's colliding surrogate rather than refuse it (§ Identity publication;
  [`playback.md`](playback.md)). Its identity domain is the records row's own
  columns — `record_id`, `presentation_id`, `record_index`, `origin`,
  `origin_number` — published verbatim from the row, so tier 1 sources every
  surface without composing an election relation; a caller wanting elected
  rendering uses tier 2, which inherits the modes'.
- **Two notice codes, both data-level.** Every static gate's failure is an
  error; the only notices election emits are the uniqueness guard's
  `elected-key-duplicate` and the rendering's `reference-unrenderable`. `rename`,
  `exclude`, `slice_only`, anchor resolution, and the notice channel compose with
  their own semantics.
- **Corrupters carry no election surface.** No corrupter reads the `keys`
  block and the `defects.json` vocabulary names no election concept; a
  corrupted emit flows through an election-bearing export under the gates and
  guard above. The orphan keys a corrupt run records name each orphan's
  `record_index` and `presentation_id` whatever the export elects; the rendering
  reads the one its site's surface needs.
- **Tier 1 translates nothing.** Playback tier 1 publishes raw ids; only tier-2
  shapes, which compile their mode's export, render references by this rule.

## Related

| Document | Why |
|---|---|
| [`reader.md`](reader.md) | The strict `presentation_keys` accessor every claim gate composes |
| [`derivations.md`](derivations.md) | The record-index and presentation-key join relations elected values resolve through; the truncated presenter, which composes the same translated order for its `ref_index__` |
| [`source.md`](source.md) · [`base.md`](base.md) | The kind-targeted modes — identity columns rendered from the election, per-declared-table / per-kind-table render surfaces; source's event-log `item_id` edge render |
| [`streaming.md`](streaming.md) | The fourth consuming mode — the elected surface as the message key, the per-stream `identity` projection and its gate widening, the after-image render sites |
| [`dimensional.md`](dimensional.md) | The FK pathfind the resolved surface rides; author-declared keys, `target_key`, `init` stubs |
| [`declared-keys.md`](declared-keys.md) | The declared primary key follows the elected identity column |
| [`incremental.md`](incremental.md) | The window driver; elected values are creation-constant merge keys |
| [`playback.md`](playback.md) | Tier-2 shaped compile over the same relations; truncated-tape equivalence |
| [`corrupters.md`](corrupters.md) | The compositions the guard defends against — falsified claims, duplicated-and-mutated identity — and the orphan keys a corrupt run records for the translated order's step 3 |
| [`defect-visibility.md`](defect-visibility.md) | The cross-mode promise this rendering serves: where each declared defect shows in each mode |
| [`notices.md`](notices.md) | The `elected-key-duplicate` and `reference-unrenderable` codes |
| [`../../contract/base-format.md`](../../contract/base-format.md) | `record_id` / `record_index` / `presentation_id` and the `presentation_keys` claims |
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | The `keys` / `target_key` grammar these semantics bind |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
