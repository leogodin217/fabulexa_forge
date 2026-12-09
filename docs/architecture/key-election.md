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
`check_elected_key_unique`),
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
[`tests/exporters/streaming/test_election_stream.py`](../../tests/exporters/streaming/test_election_stream.py)).

## Boundary

- **In:** the config `keys` block and dimensional's per-edge `fk.target_key`;
  the sidecar (records kinds and `Sidecar.presentation_keys()` — the strict
  accessor, read through the flat `PresentationKeys` view's `kinds()`, consumed
  as the reader ships it); at render time, the record-index and
  presentation-key join relations from the derivations layer.
- **Out:** the resolved, gate-checked `Election` view every mode plan consumes
  (none re-derives it); refusals (`ExportError` subclasses); identity and
  referencing columns rendered in elected surfaces. Election emits no notices —
  its failure modes are errors, not degradations.
- Election resolution is a pure function of (sidecar, config); the uniqueness
  guard is its single data-touching check.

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

A non-`record_id` elected value is always **re-derived at the export horizon**
through a join relation keyed on `record_id` — never read from a physical
`ref_index__` column, never trusted from an after-image:

| Surface | Relation | Provenance |
|---|---|---|
| `record_index` | the record-index derivation | verbatim, creation-constant |
| `presentation_id` | the presentation-key derivation — the record-index relation's exact sibling: horizoned + end-of-tape entry points, creation-time filter, verbatim projection, `DISTINCT`, `active` never a predicate ([`derivations.md`](derivations.md) § The presentation-key derivation) | genesis-minted, never re-minted, never in `history` — creation-constant by the same argument that makes the record-index projection temporally honest |

Both relations are fan-out-free on a conformant emit (`record_id` unique per
kind per branch). Source translates through a lookup built from the identity
relation alone (`build_identity_translation_sql`) — the end-of-tape record-index or
presentation-key relation grouped by `record_id`, its value the record's **least
key** (`MIN` over the typed surface before the `VARCHAR` cast, `NULL`s ignored), or
for a `record_id` surface the records spine's distinct `record_id`s — so the lookup
is one row per `record_id` on *any* emit and no referencing column, junction owner or
member column, `item_id` or `changes` reference multiplies a row. A source state
table's identity column reads its own records row's surface column instead of
joining. On a conformant emit both equal the joined value; the least key is a value
the emit carries. The relations compose at the same horizon as the table's
value reconstruction — end-of-tape, `slice_at: T`, or the incremental window's
end — the modes' horizon-binding rule. A table with no value-reconstruction
horizon composes the end-of-tape entry point: the event log (its span
*is* the tape) and every dimensional table (the mode is horizonless; FK
resolution is slice-state). For a windowed event log the window's horizon and
end-of-tape are provably equal — a record's creation precedes its every event —
so this is one rule, not two.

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
| Streaming | Every (kind, surface) relation a stream composes — the message key, each published identity surface, and each reference translation — once per relation |
| Source | Every `(kind, surface)` the invocation renders — a state table's identity, a referencing column's declared target, a junction owner or member target, the event log's `item_id` or a `changes` reference — once per invocation, at the end horizon. A failure is the `elected-key-duplicate` notice, never a refusal ([`source.md`](source.md) § Identity and key election) |

The three-way equality is deliberate: distinct-values-versus-rows alone would
pass the one corrupted shape `DISTINCT` cannot collapse — a duplicated row
whose elected value was then mutated (`duplicate_rows` + `mutate_cells`
reaches `presentation_id`, unlike `record_index`, whose identity columns sit
outside every cell operation's eligible population) yields two relation rows
for one `record_id` with *distinct* values, which fans the identity join's
spine out.

The guard is deterministic (no sampling) and runs per window under an
incremental invocation. In base, dimensional and streaming a violation fails the
export loudly (`ElectedKeyDuplicate`, raised by `check_elected_key_unique` from
the counts) naming the table, edge, or kind and the surface. Source reports the
same counts as a notice and proceeds, because `corrupt → source` is a teaching
pipeline whose dirty dump must land; its referencing columns then render a
record's least key. This
is the one data check election performs, and it is deliberate: election makes
the surface *the* join identity of the output, and emitting silently-broken
joins would violate integrity preservation (Principle #4). It complements, not
replaces, the static gates — the registry describes the emit as produced, and a
downstream corruption may falsify it (the contract anticipates exactly this).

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
| Reference-valued `prop__<p>` → `<p>` (state render) | verbatim | target's index through the lookup | target's `presentation_id` through the lookup |
| Any-kind `prop__<p>` → `<p>` beside `<p>_kind` | verbatim | per the row's named kind's election, typed by the rendered-type rule (§ Referencing columns over declared targets) | same |
| Junction owner `<K>_id` | verbatim | owner kind's election, same lookup | same |
| Junction member `<f>_id` | verbatim | per the member row's kind's election over the field's declared targets, typed by the rendered-type rule (the `<f>_kind` column is the disambiguator; cross-kind columns carry no uniqueness claim, per the contract's consumer rules) | same |
| Event-log `item_id` | fold's `record_id` (owner's, for a membership source) | the audited kind's election via the identity join — populated on deactivation rows too (identity is not an after-image) | same |
| Reference-valued entries inside event-log `changes` | verbatim after-image strings | target's index, translated before the diff's lag | target's `presentation_id`, same |

Absorption is the `presentation_id` election's effect alone: under a
`record_id` or `record_index` election the standalone `presentation_id`
payload column ships verbatim.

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

Dropping is reshaping, not fabrication; what is lost is the id-space NULL
separation (a dangled sentinel and an unresolvable edge both render `NULL`
under a joined surface, where a verbatim id column separates them). The
condition table for an elected edge value column:

| Condition | `prop__<p>` under the target's `presentation_id` election |
|---|---|
| Property absent on the record | `NULL` |
| Target created before the horizon | target's `presentation_id` |
| Target created at-or-after the horizon | `NULL` |
| Dangled sentinel (no such record) | `NULL` |

No row renders `NULL` for *undeclaredness*: a kind electing
`presentation_id` is registry-claimed (gate), and a claimed kind's
`presentation_id` is total non-NULL (the contract) — a `NULL` inside one is a
corruption, which the uniqueness guard refuses loudly on the target kind's own
table when that table is emitted (§ The elected-key uniqueness guard). An author who needs the
separations keeps the default election; the pair `prop__<p>` + `<p>_key`
under `record_id` election is the maximally-informative shape.

### Rendering: dimensional

`fk.to` names a declared dim table; the edge targets that *table*, so an FK
column renders exactly **one** surface, and its identity relation is the
destination dim's source kind's (`source.kind`) — the whole kind's relation. The
edge's resolved `record_id` is first narrowed to the destination dim's population
(the record ids its grain relation holds, so a target outside a `filter` renders
`NULL`); the identity relation then renders the surviving ids, so every surface
closes the same way and the uniqueness guard checks the whole kind.
`via: reference` and `via: membership` edges alike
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

Under a non-`record_id` resolved surface, the FK condition table:

| Condition | FK column |
|---|---|
| Reference property absent, or path unresolvable | `NULL` (the pathfind posture) |
| Resolved target of the dim's source kind | the target's elected-surface value |
| `via: membership` member of a different kind | `NULL` (the kind-mismatch posture) |
| Dangled sentinel (no such record) | `NULL` |

The `NULL` conflates absent, dangled, and kind-mismatched — the same trade base
accepts, with the same escapes: no election, or an explicit
`target_key: record_id` (a dangling reference is visible as a verbatim id).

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
| Message key (every op, including the `d` tombstone) | The record's — for membership-events, the **owner's** — elected surface, as the one-entry key map `{<resolved output key>: <codec value>}` (the surface's contract column name, or its per-stream `rename` target — [`streaming.md`](streaming.md) § Output names and `rename`): the Kafka key, the JSONL `key` map, and the Debezium `d` key-only before-image |
| After-image identity (`c`/`u`; the membership `after`'s owner entries) | One entry per **published** surface — the stream's `identity` projection, the elected surface alone absent it ([`streaming.md`](streaming.md) § Identity projection) — each via its identity join at the fold's `record_id`, each under its resolved output key, in sidecar column order. Under a `presentation_id` election the surface publishes once, as identity; no surface ships unelected and undeclared |
| Reference-valued `prop__<p>` after-image entries | The target's elected surface through the target's identity join — the state-render analog |
| Membership `member__<f>` reference fields | The member row's kind's elected surface (`__kind` remains the disambiguator) — the junction-member analog |

Elected values keep the streaming codec at every site — codec `VARCHAR`
(`str`) or `null`, `record_index` digit-form, `presentation_id` its declared
value's codec rendering — so no site emits a typed JSON number and streaming's
byte-determinism needs no extra case. Streaming composes every identity
relation at the **end-of-tape entry point** (a record's creation precedes its
every event — the event-log argument), and the uniqueness guard runs per
composed relation naming the kind and surface. The per-stream `identity`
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
plan-fixed type cannot hold it, its kind column still naming the undeclared kind; the
render never errors on it. The no-target column is the same rule: every non-`NULL`
value names a kind outside the empty set. Cross-kind values carry no uniqueness claim;
the kind column disambiguates. Streaming's membership `member__<f>` fields are codec
`VARCHAR` like every streaming site, so the rule does not reach them.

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
| Corrupt→export composition | Election composes over a corrupted emit like any config. Two sharpenings: a corruption that leaves the carried `presentation_keys` block incoherent fails the strict accessor on election-bearing exports (the claim-consuming-path posture); a corruption that falsifies the elected key itself (e.g. `mutate_cells` on `presentation_id`) fails the uniqueness guard loudly wherever the mode guards that relation (§ The elected-key uniqueness guard). To surface such defects as data, export without election — the default. |
| `exclude` | An excluded target kind keeps its edge columns in every encoding (the base posture: the author who excluded the kind chose the dangling edge). The election gates still apply to the edge — exclusion changes emitted tables, not the reference graph. A `keys` entry naming an excluded kind is legal and composes the same way: the kind's own tables are not emitted, but edges into it render its elected surface (the records table is still in the emit — exclusion is an output choice, not an input one). |

## Invariants

1. **Determinism.** Election resolution is a pure function of (sidecar,
   config); rendered values are a pure function of (emit, config, code) —
   identical across runs.
2. **Faithful selection.** Every elected value traces verbatim to a base-layer
   cell (`record_id`, `record_index`, `presentation_id`); forge mints,
   formats, and renumbers nothing.
3. **One kind, one surface.** Each kind carries exactly one elected surface,
   so no output table's identity column — and no declared stream's message
   key — mixes surfaces; a dimensional identity column is a single
   author-declared projection. Only a cross-kind junction member column
   varies per row, by member kind.
4. **Edges agree with identities.** Within one export, a referencing column
   and its target table's identity column render the same surface per
   kind, at the same horizon — a join between them succeeds or the
   export failed loudly.
5. **Gates precede data.** Every election refusal except the uniqueness guard
   is static — load/plan time, sidecar-only, before any output exists. The
   guard is the single data-touching check and it can only fail the export,
   never mend it.
6. **Absence composes to identity.** A config without a `keys` block (or
   without an entry for some kind) resolves the affected kinds to the
   default `record_id` rendering. The one carve-out is dimensional's explicit
   `target_key: presentation_id`, whose registry gating applies with or
   without a `keys` block (§ Rendering: dimensional).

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
agreement check (`check_dim_key_agreement` — § Rendering: dimensional). The
render-time uniqueness guard (§ The elected-key uniqueness guard) is the single
data-touching rule, raising `ElectedKeyDuplicate`.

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
  emitting silently-broken joins would violate integrity preservation
  (Principle #4). The guard refuses instead — and an author who wants defects
  *surfaced as data* exports without election, the default.
- **`init` proposes `record_index`** because every emit carries it, it needs
  no registry claim, and it is one dense, creation-constant space per kind —
  no gate can reject it.
- **The NULL conflation trade is accepted** (absent / dangled / kind-mismatched
  all render `NULL` under a joined surface) because the escapes are cheap and
  explicit: no election or `target_key: record_id` — and
  the maximally-informative shape (`prop__<p>` + `<p>_key` under `record_id`)
  is the default.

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
- **No new notice codes.** Election's failure modes are errors, not
  degradations; `rename`, `exclude`, `slice_only`, anchor resolution, and the
  notice channel compose with their own semantics.
- **Corrupters carry no election surface.** No corrupter reads the `keys`
  block and the `defects.json` vocabulary names no election concept; a
  corrupted emit flows through an election-bearing export under the gates and
  guard above.

## Related

| Document | Why |
|---|---|
| [`reader.md`](reader.md) | The strict `presentation_keys` accessor every claim gate composes |
| [`derivations.md`](derivations.md) | The record-index and presentation-key join relations elected values resolve through |
| [`source.md`](source.md) · [`base.md`](base.md) | The kind-targeted modes — identity columns rendered from the election, per-declared-table / per-kind-table render surfaces; source's event-log `item_id` edge render |
| [`streaming.md`](streaming.md) | The fourth consuming mode — the elected surface as the message key, the per-stream `identity` projection and its gate widening, the after-image render sites |
| [`dimensional.md`](dimensional.md) | The FK pathfind the resolved surface rides; author-declared keys, `target_key`, `init` stubs |
| [`declared-keys.md`](declared-keys.md) | The declared primary key follows the elected identity column |
| [`incremental.md`](incremental.md) | The window driver; elected values are creation-constant merge keys |
| [`playback.md`](playback.md) | Tier-2 shaped compile over the same relations; truncated-tape equivalence |
| [`corrupters.md`](corrupters.md) | The compositions the guard defends against — falsified claims, duplicated-and-mutated identity |
| [`../../contract/base-format.md`](../../contract/base-format.md) | `record_id` / `record_index` / `presentation_id` and the `presentation_keys` claims |
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | The `keys` / `target_key` grammar these semantics bind |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
