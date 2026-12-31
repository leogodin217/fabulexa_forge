# Source Exporter

**Status:** Implemented. Code is the contract — see
[`exporters/source/`](../../src/fabulexa_forge/exporters/source/)
(`plan.py`, `renders.py`, `events.py`, `elected_keys.py`, `engine.py`, `init.py`,
`columns.py`),
[`exporters/populations.py`](../../src/fabulexa_forge/exporters/populations.py),
[`config/models.py`](../../src/fabulexa_forge/config/models.py) (`SourceConfig`,
`SourceTableDecl`, `SourceEventsDecl`, `SourceEventSourceDecl`, `MembershipRef`),
and [`tests/exporters/source/`](../../tests/exporters/source/),
[`tests/integration/test_corrupt_source.py`](../../tests/integration/test_corrupt_source.py).
Public API: [`exporters/source/engine.py`](../../src/fabulexa_forge/exporters/source/engine.py)
(`export_source`, `build_source_query_specs`),
[`exporters/source/plan.py`](../../src/fabulexa_forge/exporters/source/plan.py)
(`build_source_plan`), and
[`exporters/source/init.py`](../../src/fabulexa_forge/exporters/source/init.py)
(`generate_source_init_config`).

The `mode: source` exporter renders the emit as a **well-architected application
database** — the normalized OLTP schema a real system runs on, declared table by
table by the author. The rule of the shape: *things get tables; events get the
log.* A source config declares every output table — its author-verbatim name, its
source populations, its row selection, its columns — through a declared-table
grammar: thing tables
(`state` render), association tables (`junction` render), and one polymorphic
audit log (the event-log render). Sidecar facts gate what a declaration may ask
for (does the kind exist, is the surface electable);
they never decide layout. Defining output shape is this package's job, and in
source mode the author holds that lever directly: bundle vocabulary reaches
output through exactly one door — `init --mode source` proposals, which the
author edits and owns. Where dimensional hands the consumer a reconstructed star
schema and streaming replays a live CDC feed, source hands over the app-database
shape both of those are built *from*.

```
emit (run.duckdb + base.json @ the supported `base_format_version`)
   │  (reader: Emit + Sidecar; trunk-only — sole branch)
   ▼
source config: tables + events (declared; `init --mode source` proposes)
   │  check_kind_declared — declaration → its kind (shared exporter layer)
   ▼
build_source_plan → per-table plans + the event-log plan (all gates run here)
   ▼  build_source_query_specs (full) · build_source_horizon_specs (per horizon: window, shaped state)
        tables[].kind        ──▶ state render     (one current row per record)
        tables[].membership  ──▶ junction render  (one row per membership interval)
        events               ──▶ event-log render (one polymorphic audit table)
   ▼
writers (CSV | DuckDB — both via Emit.query_typed)
```

---

## Surface

| Module | Owns |
|---|---|
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | `ExportConfig.source: SourceConfig \| None`; `SourceConfig` (`tables`, `events`, `declare_keys`), `SourceTableDecl`, `SourceEventsDecl`, `SourceEventSourceDecl`, `MembershipRef`; the `source_section_required`, `table_shape`, `source_shape`, `events_shape`, `kind_labels_shape`, and `table_source_exclusive` parse-time validators |
| [`exporters/populations.py`](../../src/fabulexa_forge/exporters/populations.py) | `check_kind_declared` — the shared-layer kind-existence check every config population address passes (`SourceTableKindUnknown`): a population is a kind, a key of the sidecar's `types` or `engine_kinds` registry. Shared by `tables` entries and `events` sources; election resolution keeps its own gate (`ElectionKindUnknown`) and is not routed through it |
| [`exporters/source/plan.py`](../../src/fabulexa_forge/exporters/source/plan.py) | `SourceStateTablePlan`, `SourceJunctionTablePlan`, `SourceEdgeSurface`, `SourcePlan`; `build_source_plan` — declaration resolution, column classification through the records-column taxonomy, `columns` / `rename` resolution, each referencing column resolved over its declared targets, the row-selection gates and their plan-time predicate-literal casts, the audited-set resolution with any-kind pair expansion, the collision and reserved-name checks |
| [`exporters/source/elected_keys.py`](../../src/fabulexa_forge/exporters/source/elected_keys.py) | `check_source_elected_keys` — the pre-write elected-key check and its `elected-key-duplicate` notice (§ Identity and key election) |
| [`exporters/source/columns.py`](../../src/fabulexa_forge/exporters/source/columns.py) | The shared `prop__<p>` scalar-property lookup `plan.py` and the renders both need, so neither duplicates it |
| [`exporters/source/renders.py`](../../src/fabulexa_forge/exporters/source/renders.py) | `build_state_render_sql` / `build_junction_render_sql` — the thing-table renders, each carrying its total `ORDER BY` and wallclock rendering through the shared anchor renderer |
| [`exporters/selection_spine.py`](../../src/fabulexa_forge/exporters/selection_spine.py) | The mode-neutral row-selection device source composes: the value check, the form rule, and `build_selection_spine_sql`, the parent lookup every owner-keyed narrowing reads through. Its contract is owned by [`selection-spine.md`](selection-spine.md) |
| [`exporters/source/events.py`](../../src/fabulexa_forge/exporters/source/events.py) | `SourceEventSourcePlan`, `SourceEventLogPlan`, `build_event_log_sql` — the event-log render: the row-state-events and membership-events folds composed with the previous-after-image diff and the deterministic JSON `changes` assembly, all rendered in SQL |
| [`exporters/source/engine.py`](../../src/fabulexa_forge/exporters/source/engine.py) | `export_source`, `build_source_query_specs` — plan → per-table render → optional windowing → dispatch to the shared writer. The compile is connection-free and pure; it carries no `base_relations` parameter. `build_source_horizon_specs` is the compile at one inclusive position: it opens the truncated tape and wraps the plain specs so their base reads resolve to the tape's relations (§ Incremental composition; [`playback.md`](playback.md) § The compile indirection) |
| [`exporters/source/init.py`](../../src/fabulexa_forge/exporters/source/init.py) | `generate_source_init_config` — the `init --mode source` proposal engine |
| [`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py) | `QuerySpec`, `write_query_specs` — the mode-neutral compiled-table shape and write dispatch every mode shares |
| [`exporters/reserved_names.py`](../../src/fabulexa_forge/exporters/reserved_names.py) | `is_reserved_table_name` / `is_reserved_column_name` — the cross-mode bookkeeping-name check |
| [`errors.py`](../../src/fabulexa_forge/errors.py) | The `Source*` error hierarchy (`ExportError` subclasses) |
| [`cli.py`](../../src/fabulexa_forge/cli.py) | `cmd_export` — dispatches on `config.mode`; `cmd_init` — `--mode` selector (`dimensional`, the default, or `source`) |

## Boundary

- **Input.** An open `Emit` (trunk-only — sole branch), a validated `ExportConfig`
  with `mode: source` and its required `source` section, the resolved
  `EffectiveAnchor` (or `None` — checked as a business rule, not tolerated as a
  silent fallback), the `fmt`, and an optional `Window` for an incremental
  invocation.
- **Output.** Per `fmt`: one `<table>.csv` per declared output table into the
  output directory, or one typed table per declared output table in a single
  `.duckdb` file — both through the shared writer dispatch
  (`exporters/query_spec.py`). A zero-row table is still emitted.
- **Reader-first; no base-table SQL authored directly.** Every base read is an
  embedded reader relation (`build_records_relation_sql`,
  `build_membership_relation_sql`) or a derivations-layer fold (row-state-events,
  membership-events, state-at) — the mode composes, never hand-writes
  `FROM records__…`. Source consumes no registry role: neither the export path
  nor `init --mode source` reads `Sidecar.role_of`.
- **Forbidden imports.** `exporters.source` never imports `exporters.dimensional`
  or `exporters.streaming`, and neither imports it back — the mode packages are
  independent leaves composing only the reader, the derivations layer, and the
  mode-neutral shared exporter modules. No dependency on the bundle's producer;
  the vendored `contract/` is the only coupling.

## Semantics

### Populations and declared tables

The unit a declaration resolves to is the **population**: one kind — a declared
type or an engine kind, each with its one `records__<kind>` table. Resolution is
presence-driven from the sidecar, through the shared-layer check
(`check_kind_declared` in
[`exporters/populations.py`](../../src/fabulexa_forge/exporters/populations.py)).
A `tables` entry addresses exactly one kind — tabular combination is
same-kind-only, because column shape forces it:

| Declaration | Population |
|---|---|
| `kind: K` | The whole kind `K` — a type or an engine kind |
| `membership: {kind: K, property: p}` | The one membership table whose sidecar entry has `record_kind` `K` and `property` `p`, located through the reader's membership locator ([`reader.md`](reader.md) § The sidecar drives all discovery) — never by its name, since a property name may itself contain `__` |

A declaration selects rows by value: `where` is an optional row predicate over
the subject kind's creation-constant columns — a `constant`-class property,
`origin`, `origin_number`, or the kind column beside a `constant` any-kind
reference — which changes which rows render without changing the addressed
kind (§ Row selection). It is legal on a records-backed and a membership
declaration alike; on a membership declaration the subject is the **owner**
kind, and the membership row's own element and member columns are keys too. A
records declaration also takes `state`, which selects by where a record is in a
lifecycle.

| Condition | Result |
|---|---|
| A declared kind (a `tables` kind, an events-source kind, or a membership owner) is a key of neither `types` nor `engine_kinds` | Error `SourceTableKindUnknown` |
| A declared membership reference resolves to no sidecar membership entry | Error `SourceTableMembershipUnknown` |
| A declared population materializes zero rows | Its table is emitted empty — declared intent, not observed rows, drives table existence; an events source over a zero-row kind contributes no rows |
| A kind appears in no declaration | It is not exported. Omission is the exclusion mechanism; references *to* an undeclared kind from declared tables remain ordinary reference columns, rendered in the target kind's elected surface as anywhere (an undeclared kind may still carry an election — the key-election exclusion posture) — a restricted extract, documented, not an error |
| Two declared tables share a kind | Legal — both render it (the dimensional posture for overlapping dims) |
| Two output tables resolve one name, or two columns of one table resolve one name, upper and lower case being the same | Error — never a silent suffix or drop: at load where two `tables[]` entries have it, else `SourceNameCollision` at plan time |

Table names are author-verbatim (`name` is required); there are no default table
names to derive. `init` proposes a type's own name for its state table and
leaves every other name to the author (§ `init --mode source` inference
contract). A source config declaring no output — no `tables`, no `events` block —
is a load-time error: no implicit layout exists to fall back to. Either side
stands alone: tables without a log (a Type-1-only app), or the log without
tables (an audit-stream-only extract).

The render is determined by the declaration's source shape — a records
population has exactly one thing-render (`state`), a membership table exactly
one (`junction`) — so no `render` field exists; one appears only when a second
render for the same source shape ships.

### The `state` render

The faithful records relation — the reader's records builder, narrowed by the
table's `where` and `state`, if any (§ Row selection). One row per records row,
current state, with soft-delete lifecycle. The column set is classified through
the reader's records-column taxonomy
([`reader.md`](reader.md) § The records-column taxonomy), never enumerated.
Two sets govern it: the **default set** (what projects absent `columns`) and the
**projectable set** (what `columns` may name). They differ by exactly the
opt-in identity labels `origin` and `origin_number`:

| Base column | Default set | Output (default name) |
|---|---|---|
| `record_id` | yes | `id` — or the table's elected surface under key election; always projects |
| `presentation_id` | yes | Kept unprefixed, producer-typed — unless it *is* the elected identity, in which case it renders as the identity column and is not duplicated |
| `created_sim_time` | yes | `created_at`, wallclock |
| `last_mutation_sim_time` | yes | `updated_at`, wallclock — the **recorded trail**, never the physical value (below) |
| `active` / `deactivated_at` | yes | Verbatim / wallclock — the soft-delete pair |
| `origin` | no — opt-in through `columns` | `origin`, verbatim text; never parsed |
| `origin_number` | no — opt-in through `columns` | `origin_number`, verbatim `BIGINT` |
| `prop__<p>` | yes | `<p>`, native type. Engine-written columns (`state__<L>`, `run__<L>`, `entered__<L>`, capacity, booking, parent links) are payload like any property. A referencing property renders, per row, the elected surface of the kind it names (§ Identity and key election) |
| `ref_kind__<p>` beside an any-kind `prop__<p>` | yes, with its sibling | `<p>_kind`, values rendered through `kind_labels` (§ Domain vocabulary); its temporal class is its sibling's |
| `fork_path`, `record_index`, `ref_index__<name>` | no — never projectable (`SourceColumnNotAddressable`) | Mechanism columns no operational system carries. `record_index` renders only as a table's elected identity, never as payload (its one addressable use is the identity rename key, below) |
| `slice_only` columns | no | Omitted with a `slice-only-column-omitted` notice (§ The `slice_only` posture); an any-kind `slice_only` property is omitted with its kind column under its one notice |
| A records column with no taxonomy role | — | Error `SourceUnclassifiedColumn` |

**Current state is the records cells.** The full export renders the tape's end, where
the records table is the bundle's own statement of every value: each row reads its own
cells, tracked columns included, and each reference column is a cell site (§ Identity
and key election). Under the horizon compile (§ Incremental composition) a cutoff
past the emit's `slice_at` is the tape's end as well — the truncated presenter is the
identity there — and a cutoff at or before it reads each tracked column's `history`
as-of value, which on a conformant emit equals the cell at the tape's end (the
contract's C6) ([`derivations.md`](derivations.md) § The state-at derivation). So a
nulled or mutated tracked cell shows in the state table, and the log's replay of
`history` disagreeing with it is the lesson (§ The event log).

**An any-kind reference is a polymorphic pair.** A property whose sidecar entry
carries `references_kinds` (and `references_kind_column`) projects as `<p>`, the
id in the elected surface of the kind the row names, and `<p>_kind`, that kind —
the `commentable_id` / `commentable_type` idiom the junction member pair already
follows. The two select and rename independently; omitting `<p>_kind` is a legal
restricted extract. The values come from the folds' any-kind carriage
([`derivations.md`](derivations.md) § The state-at derivation): a tracked
property's history value `<kind>:<id>` is split at its first colon, so `<p>`
never carries the kind prefix.

**`updated_at` is the recorded trail.** In every export and every window,
`updated_at` renders the greatest of the record's `created_sim_time`, its latest
`history` instant at or before the horizon over every tracked column of its kind,
and `deactivated_at` when at or before the horizon — the recorded-trail resident
([`derivations.md`](derivations.md) § The recorded-trail derivation), one row per
`record_id`. The full export composes its end-of-tape entry point over the
physical tables; a windowed compile composes the same entry point under the
truncated tape's shadow wrap, which is the trail at the cutoff. The physical
`last_mutation_sim_time` exceeds the trail only through writes `history` does not
record — at the supported format, writes to `slice_only` columns
(`entered__<L>` by default), which source omits — so the trail is the high-water
mark over everything the export can show. A `columns` / `rename` entry naming
`last_mutation_sim_time` addresses `updated_at`.

**Column selection and renames.** Per-table `columns` (optional) lists exactly
the columns that project — any subset of the projectable set, so naming `origin`
adds it; the taxonomy still decides *representation*, and projected columns keep
records-table order whatever the `columns` order. Entries are source
column names (`prop__status`, `created_sim_time`, `ref_kind__subject`), never
derived output names.
The identity column is outside `columns`' reach: it always projects (a
thing-table without identity is not a thing-table), and a `columns` entry naming
the table's **elected** surface is refused (`SourceColumnNotAddressable` —
identity is election-governed, not selection-governed). A *non-elected* surface
name resolves by its own rule: `presentation_id` when not elected is an ordinary
selectable column; `record_id` under a non-`record_id` election is a surface the
election leaves unrendered — `SourceColumnUnresolved`, the message naming the
election; `record_index` when not elected is a mechanism column —
`SourceColumnNotAddressable`. Everything else — `presentation_id` (when not
elected), the lifecycle columns, `origin`, `origin_number`, payload properties
and their kind columns — is selectable and omittable. Absent `columns`, the
default set projects. A `columns` / `rename` entry naming the `ref_kind__<p>` of
a `slice_only` property is refused under its sibling's rule
(`SourceSliceOnlyRead`).

Per-table `ignore` (optional) states the same choice from the other side: the
default set less the named columns, default order kept. It is for dropping a
few columns from a wide table without listing the rest. Entries are source
column names, the same vocabulary as `columns` and `rename`; `columns` and
`ignore` together are refused at load (`table_shape` — they state one set two
ways). `ignore` never adds a column. Each entry passes the checks a `columns`
entry passes (unknown → `SourceColumnUnresolved`; a mechanism column or the
elected identity surface → `SourceColumnNotAddressable`; a `slice_only` column
or the kind column beside one → `SourceSliceOnlyRead`), and must name a column
of the default set: a real, addressable column outside it (`origin`,
`origin_number`) is `SourceColumnUnresolved` ("not among this table's default
columns; ignore removes default columns"), since an entry that changes nothing
would teach the author it did something. An ignored column is outside the
projection, so a `rename`, `descriptions` or `render` key naming it fails as
for a column outside `columns`; `where` is independent of projection. Ignoring
a reference property drops its edge with it (the edge surfaces derive from the
projected columns); ignoring `prop__<p>` alone leaves `<p>_kind`, as `columns`
would.

Per-table `rename` (optional) overrides the default output name of any projected
column, keyed on the source column name (never a derived output name, so a
default-name collision is always resolvable). The **identity column's** rename
key is the elected surface's contract column name (`record_id` / `record_index`
/ `presentation_id` — the key-election posture); a key naming a surface the
election leaves unrendered (`record_id` under a `presentation_id` election) is
unsatisfiable and errors (`SourceColumnUnresolved`).

**Render elections.** A per-table `render` map is the unified property-first
election surface: a bare scalar elects a structural instant column's
rendering — `created_sim_time` → `date`, say — in place of the default
`created_at` wallclock `TIMESTAMP`; the typed forms address payload columns
(`prop__<p>`) — `{date_parse: "<format>"}` declares a VARCHAR temporal
string rendered as its format's denoted type, `{instant: <election>}`
declares a BIGINT a sim-instant rendered through the anchor,
`{decimal: [p, s]}` renders a DOUBLE as exact `DECIMAL(p, s)`,
`{json_keys: {…}}` publishes a JSON payload by named keys, or rounds named
numbers in it ([`json-keys.md`](json-keys.md)), `{duration: days}` (or `hours`,
`minutes`) publishes a length of time in nanoseconds as a whole `BIGINT`, and
`{bool_parse: {true: "yes", false: "no"}}` a text of two values as `BOOLEAN`. All entries are keyed on source identity, re-render the projected
column in place, and require the column to be one the render already emits
([`temporal-elections.md`](temporal-elections.md) § Per-mode attach points;
[`value-rendering-elections.md`](value-rendering-elections.md) § The
unified render map).

### The `junction` render

One association row per membership interval — every interval of the table, or
those the declaration's `where` selects (§ Row selection):

| Membership column | Output (default) |
|---|---|
| `record_id` | `<K>_id` — the owner, in the owner kind's elected surface |
| `joined_sim_time` / `left_sim_time` | `joined_at` / `left_at` wallclock (`left_at` NULL while the membership is open — the soft-delete idiom, faithful, never fabricated) |
| `join_index` | `join_index`, `BIGINT` — in the default set; selectable, omittable, renameable; not a `render` key |
| `elem__<f>` | `<f>` native; an `ids_of_kind_in` field projects its text verbatim |
| `member__<f>__kind` / `member__<f>__id` | `<f>_kind` / `<f>_id` — the member id rendering, per row, the elected surface of the kind `<f>_kind` names, over the field's declared targets (§ Identity and key election) |

`join_index` is the row's position in its owner's join order, set once by the
producer; it projects under the contract's own name because no application idiom
names exactly that (an ordered association's `position` moves when a member
leaves), and `rename` relabels it. It is the junction's row key with the owner,
which is why it leads the junction's order (§ Ordering and determinism).

Per-table `columns` / `ignore` / `rename` apply to the membership surface the
same way: the owner column always projects and is addressed by its source name
`record_id` (it always renders, whatever surface it carries; naming it in
`columns` or `ignore` is `SourceColumnNotAddressable`); the interval columns,
element fields, and member fields are selectable and omittable, and every one of
them is in the default set, so any of them may be ignored. The member pair's two
columns (`member__<f>__kind` / `member__<f>__id`) select and rename
independently by their own source names — keeping `<f>_id` while omitting
`<f>_kind` is a legal restricted extract (per-row election resolution consults
the kind internally regardless); the pair is atomic only inside the event log's
`changes` expansion.

The same unified `render` map applies to a junction table: the bare
shorthand elects `joined_sim_time` / `left_sim_time`'s rendering; the typed
election forms key the `elem__<f>` element columns — the junction's source
identities, exactly as `columns` / `rename` address them. The member pair
columns (`member__<f>__kind` / `member__<f>__id`) are outside the
typed-election key domain — reference identity is key election's surface
([`value-rendering-elections.md`](value-rendering-elections.md) § The
unified render map).

### Row selection

Two selectors narrow which rows a declared unit renders, and AND-join when both are set:

| Selector | On | Selects by |
|---|---|---|
| `where` | state tables, junctions, events sources | column values: the subject kind's creation-constant columns, and on a membership unit the membership row's own columns |
| `state` | state tables and records events sources | the state a record holds in a lifecycle |

Absent both, a unit renders every row its kind carries. A kind whose rows partition on a
constant property splits into separate tables with separate audit streams, its
membership estate alongside; a collection splits by role; and a kind splits by lifecycle
state into the operational tables a real system keeps. The value grammar, NULL and
`{not_in: …}` included, is [`row-predicates.md`](row-predicates.md)'s.

**The creation-constant gate.** A `where` key names a records column of the
declaring unit's **subject kind** — the declared kind on a records-backed unit,
the **owner** kind on a membership unit — by its source column name, on every
unit alike: tables, junctions and events sources. The source name is what tells
an author property named `origin` (`prop__origin`) from the contract's `origin`
column, and it never collides with a membership unit's element and member columns,
whose names carry their own prefixes.

| `where` key names | Result |
|---|---|
| `prop__<p>` of `temporal_class: constant` | Accepted |
| `origin`, `origin_number` | Accepted — set once at creation |
| `ref_kind__<p>` whose sibling `prop__<p>` is `constant` | Accepted |
| on a membership unit, `elem__<f>`, `member__<f>__kind`, `member__<f>__id` | Accepted with no gate: it reads the membership row itself, whose element and member values are fixed for the row's life |
| `prop__state__<L>` of a lifecycle the subject kind runs | `StateColumnAsWhereKey`, naming the `state: {L: …}` to write |
| `prop__<p>` of class `tracked` | `SourceWhereNotConstant` — under a horizon reconstruction its as-of value and its current value select different rows |
| `prop__<p>` of class `slice_only` | `SourceWhereNotConstant` — its past is unknowable, so row selection cannot read it (the [`slice_only`](slice-only.md) posture; `where` keys are this rule's to refuse, not `SourceSliceOnlyRead`'s) |
| `ref_kind__<p>` whose sibling is `tracked` or `slice_only` | `SourceWhereNotConstant`, naming both columns and the sibling's class |
| An identity or lifecycle column (`record_id`, `presentation_id`, `record_index`, `created_sim_time`, `active`, `deactivated_at`, `last_mutation_sim_time`, `fork_path`, `ref_index__<p>`) | `SourceWhereColumnUnresolved` — not a row-selection key |
| A structural membership column (`join_index`, `joined_sim_time`, `left_sim_time`), an element or member column the unit's table lacks or on a records unit, a bare property name, or any name not on the subject kind's records table | `SourceWhereColumnUnresolved` |

The gate makes the as-of-which-horizon question unposable rather than answering
it. Every accepted key is horizon-invariant: a `constant`-class property's value
is identical at every horizon — the mode renders constant properties current in
windowed snapshots as its declared temporal-honesty exception — and `origin`,
`origin_number` and a constant sibling's kind column are set once at creation,
so the full export, every incremental window, and every event time select the
same rows. The gate reads a column's declared class, never its values.

**Values are checked too.** Every element of a `where` or `state` value is cast to its
column's declared type and checked against its declared domain at plan time, before any
write, by the check every mode shares ([`selection-spine.md`](selection-spine.md) § The
value check): `PredicateValueUncastable`, `PredicateValueOutsideDomain` (an
`enum_domains` list, a numeric range, a type's origin ids, a reference's kinds, a
lifecycle's states) and `PredicateSelectsNothing`. The check reads declarations, never
rows: a value the domain declares and no row holds is legal, its unit is empty, and one
config serves a family of emits.

**Selecting by lifecycle state.** `state: {<lifecycle>: <states>}` holds a record while
its state is admitted: a state table, the records selected at the render's horizon; a
records events source, the record's events while it is selected, with a `create` when it
enters and a `destroy` when it leaves (§ The event log). The reading, its agreement
between table and log, and the registry checks are
[`state-selection.md`](state-selection.md)'s. A membership declaration refuses `state` at
parse time: a junction splits by role, `where: {elem__role_name: driver}`, or by a
constant column of its owner.

**The parent lookup.** A membership unit's rows carry no owner attributes, so an
owner-side key evaluates against the owner: an identity join from the membership rows'
owner column (`record_id`) to the owner kind's records spine, where the
predicate columns live. The join is fan-out-free (`record_id` is unique on the
spine) and horizon-free (`where` columns are creation-constant), so it is exactly
the records-spine device a records-backed `where` composes, applied from the
membership side. It is a read for selection
only: no owner attribute is projected into the unit's columns, and the membership
surface — interval columns, element fields, member pairs — is untouched. The
relation is mode-neutral and shared with the streaming exporter and the dimensional
`membership` grain; its contract lives in
[`selection-spine.md`](selection-spine.md).

`where` never narrows the addressed kind — it is value-level: a `where`-bearing
membership unit's owner column, and a membership source's `item_id`, render the
owner kind's one elected surface whatever rows the predicate then selects.

**Selection outcomes.**

| Condition | Result |
|---|---|
| State table with `where` | Renders the rows of its kind satisfying the conjunction; the taxonomy, `columns` / `rename`, lifecycle, and election semantics are unaffected by the selection |
| State table with `state` | Renders the records selected at its horizon, one row each; a selected record deactivated by then renders `active = false`, as any soft-deleted row does |
| Junction table with `where` | Renders the membership intervals whose owner satisfies the owner-side entries, via the parent lookup, and whose own row satisfies the element and member entries. Two junctions over one collection split by `elem__role_name` hold disjoint rows |
| Selection matches zero rows | The table is emitted empty — declared intent drives existence, as for a kind with no records |
| A row whose predicated column is NULL | Selected by a value that lists `null` and by a `not_in` that does not, and by nothing else. So a kind split by X and by `{not_in: X}` places every row in exactly one unit |
| Predicate column absent from `columns` | Legal — selection and projection are orthogonal; the predicate reads the subject relation, not the projected output |
| Predicate on a reference-valued constant property | Legal, no special case: the comparison is over base-layer values (record ids), literal-typed from the sidecar, whatever surface the column *renders* |
| Two declarations' selections overlap, or exhaust nothing | Legal — declared tables require neither disjointness nor coverage (two may already share a kind); rows matching no declaration are not exported |
| Events records source with `where` | The fold input narrows to the satisfying records through the records-spine semi-join; every event of an excluded record is excluded, `create` and the deactivation update included |
| Events records source with `state` | The fold classifies each event by whether the record is selected before and after it: `create` on entering, `destroy` on leaving, the record's ordinary events between, nothing outside (§ The event log) |
| Events membership source with `where` | The fold input narrows to the intervals whose owner and own row satisfy the selection; a `join` and its `leave` are kept or dropped together |
| `where` beside `only` / `ignore` on one events source | Orthogonal: `where` selects *records* (or owners), `only` / `ignore` select the audited *property set*. A property may be predicated and ignored at once |

Predicates evaluate over source (base-layer) values — before rename, before
elected-surface rendering — and every condition compiles through the one
rendering authority the whole package shares
([`row-predicates.md`](row-predicates.md)).

### The event log

One declared polymorphic audit table at event grain — the app's own history
idiom. Fixed columns; the author names the table, not the columns:

| Column | Content |
|---|---|
| `id` | `BIGINT`, the audit table's key. The event's 1-based position in the log's total order (below) over the **whole tape** — every row the log emits, across every source, one counter. A row-number, never a value-based rank: two rows tying the order key take consecutive numbers. Assigned above changeset resolution (every row the fold yields renders and takes a number, so `id` is dense) and beneath the window predicate (so an event's number does not depend on which window or invocation exported it). The log's emitted row order is `ORDER BY id` |
| `item_type` | The source's **resolved** item-type: an events source's declared `item_type` override, else its kind's `source.kind_labels` label (the owner kind's label for a membership source, forming `<label>.<property>`), else the kind name verbatim (`<K>.<property>` for membership) — sidecar-derived by default, independent of which thing-tables are declared, unless an author declares it otherwise (§ Domain vocabulary). The contract identity everywhere item-type governs: this stamped column, the `item_id` dereference key, and the order-key component |
| `item_id` | For a records source: the record's identity in its kind's elected surface (`record_id` verbatim absent an election); on a `d` (deactivation) row the value comes from the identity join relation, not the fold's nulled after-image, so it is never NULL. For a membership source: the **owner** record's identity in the owner kind's election — the junction-owner-column render. Column type over every source's elected surface: the common declared type when all agree, else `VARCHAR` with `record_index` digit-rendered |
| `event` | `create` / `update` / `destroy` — deterministic recode of the folds' ops: `c` → `create`; `u` → `update`; a records source's `d` (the record's deactivation) → `update` carrying the deactivation changeset (below) — the state render's lifecycle is soft-delete, so the log records the UPDATE the application actually wrote, never a hard delete the state tables refute. `destroy` is reserved for an item the source shape actually drops: a record leaving a `state` selection (it is gone from that table's population, where a deactivated row is not), and a membership `leave`. Membership `join` → `create`, `leave` → `destroy` of a membership in the named collection (the association itself ends; its closed interval is the *record of* that ended association), recorded against the owner — `item_type` is what separates collection changes from the owner's own lifecycle rows |
| `occurred_at` | Wallclock `TIMESTAMP` through the anchor renderer, or the events block's `render:` election — the log's one legal `render` key is its own instant column `event_sim_time`, a constant of the log's published contract rather than a reader question |
| `changes` | Serialized JSON text (codec `VARCHAR`): an object mapping each audited property's **output key** — its bare name, or its source's declared `rename` target (§ Domain vocabulary) — to `[old, new]` pairs — an audited any-kind property expands in place to its `<p>` / `<p>_kind` entry pair (the state render's names, id then kind — any-kind entries, below), and a membership reference field expands in place to its `<f>_kind` / `<f>_id` entry pair (the junction render's names, kind then id, each renamed in place by a `rename` targeting the bare field name; `only` / `ignore` still address the bare field name). Keys in sidecar column-declaration order of the *source* properties — rename relabels, never reorders; values are the folds' `CAST(… AS VARCHAR)` after-image strings verbatim or `null` — the row-state-events / membership-events rendering, the text form of the values streaming's payloads carry typed, never the conformance codec — reference-valued entries in the target's elected surface (below), render-elected properties in their elected text form (below), and `<f>_kind` entry values rendered through `source.kind_labels` (§ Domain vocabulary). The JSON assembly (object construction, string escaping) is mode-owned SQL, rendered deterministically in the SELECT |

**The audited property set** per source: every `tracked` and `constant`-class
property of the kind (the temporally honest set — `slice_only` is
policy-omitted), narrowed by `only` or widened-by-subtraction via `ignore`
(mutually exclusive). The folds' selected-property set *is* the audited set,
`history_tracked` or not: a tracked-flagged property reads as-of each event from
its history rows; an untracked `constant`-class property renders the current
spine value in every after-image (the folds' type-1 path) — temporally honest
precisely because `constant` means current equals genesis. Selecting by
`history_tracked` instead of by class would silently drop untracked constants
from `create` (and membership `destroy`) changesets. For a membership source,
`join_index` and the element-schema fields, in the membership table's declaration
order — `join_index` first, since the table declares it before every element column —
and `only`, `ignore` and `rename` address `join_index` as they address a field
(`ignore: [join_index]` drops it). Each policy-omitted `slice_only` property emits one
`slice-only-column-omitted` notice per events source.

| Event | `changes` content |
|---|---|
| `create` | Every audited property whose value is not `NULL`: `[null, value]` from the `c` after-image |
| `update` | Exactly the audited properties whose after-image value differs from the record's previous event's after-image (a property under `json_keys.keep`: whose kept keys differ): `[old, new]`. Coincident changes of different properties coalesce into one event (the fold's per-`(record, sim_time)` grain); a same-instant tie of one property logs one `update` per tied state (below) |
| `update` whose audited diff is empty | Emitted with `changes = {}` and its own `id` — a duplicated audit write (an exact duplicate tick, or a `drop_events` that brings two equal values together). On a conformant emit consecutive `history` values differ and the fold's change scope is the audited set, so no `update` is empty |
| records `d` (deactivation) | Exactly the deactivation changeset: `"active": ["true", "false"]`, `"deactivated_at": [null, <instant>]` — the fields deactivation writes, nothing else; payload properties are untouched by a soft delete and carry no entry |
| `create` on entering a `state` selection | Every audited property whose value at that instant is not `NULL`: `[null, value]`, at each entry |
| `destroy` on leaving a `state` selection | Every audited property whose value before that instant is not `NULL`: `[value, null]` |
| `create` with an empty audited set, or whose every audited value is `NULL` | Emitted with `changes = {}` — the lifecycle event is itself information; the deactivation changeset is the event's own content, not an audited-set projection, so it is never empty |
| membership `create` (join) | `"join_index": [null, "<n>"]` first when audited (never `NULL`, so never omitted), then every selected field whose value is not `NULL`: `[null, value]` |
| membership `destroy` (leave) | `"join_index": ["<n>", null]` first when audited — the `join_index` of the row the leave closes — then every selected field whose value is not `NULL`: `[value, null]` — the leave carries what left |

Old values derive from the previous after-image per record (a lag over the
fold's own output, audited subset) — a deterministic reshape of fold values,
nothing recomputed from base state.

**The log renders `history` alone.** Every `update` is a change `history` records, so
the log carries no reconciliation event at the tape's end. On a corrupted bundle whose
records cells disagree with `history` — a nulled or mutated tracked cell, a dropped or
frozen tail — the state table shows the cells and the log the trail: replaying the log
does not reach the state table, and that disagreement is the lesson. An audit log
records the writes an application made; an out-of-band write to the table is exactly
what it does not see.

**A same-instant tie logs one `update` per tied state.** A corrupted bundle can carry
several `history` rows of one series at one instant (`shift_sim_time` `collide`,
`duplicate_rows` on `history`). The fold expands such an instant into consecutive
sub-events in the tie order — `NULL` values first, then non-`NULL` values in descending
`VARCHAR` order, so the as-of winner comes last
([`derivations.md`](derivations.md) § The row-state-events derivation). The log renders
each: `placed@00:05, dispatched@00:30, delivered@00:30` logs two `update` rows for one
`item_id` at `00:30`, `placed→dispatched` then `dispatched→delivered`, with consecutive
`id`s. The lag pairs each sub-event with the one before it, ordered by
`(event_sim_time, event_class, tie_ordinal)` within a copy, and the row ordinal then the
tie ordinal fill the log's order key, so a record's copies number in ordinal order and
each copy's sub-events in tie order. An exact duplicate tick logs its second row as an
empty `update`, and every later `id` on that bundle shifts by one per such row; the
drip's window log numbers identically.

**A repeated record diffs each copy against itself.** The row-state-events fold
carries each records row once ([`derivations.md`](derivations.md)), so a records
table that repeats a `record_id` (only a corrupted emit can) gives each copy its
own `create`, its own `update` per change instant and its own deactivation. The
fold hands the log a per-record `row_ordinal`, numbered over the row's full
content where a `record_id` repeats and 1 on every other row, and the lag
partitions by `(record_id, row_ordinal)`: each copy's `update` diffs against that
copy's own previous event, and the copies' rows number in ordinal order. On a
conformant emit every ordinal is 1 and the log is the per-record lag. A record
with n rows therefore logs n `create` rows and n `update` rows per change instant
of the source's audited properties. A lag keyed on `record_id` alone, ordered by
`(event_sim_time, event_class)`, is total only while the fold emits at most one
event per `(record_id, event_sim_time, event_class)`; copies break that, so an
exact copy's updates would diff to `{}` against the other copy's, and a
conflicting copy would log phantom flips between the copies'
values in an order the window leaves open. Breaking the tie afterwards, by the
rendered `changes`, cannot repair this: the tie is upstream of `changes`, which
the lag has already computed from the wrong neighbour.

**An entry records a change.** `[null, null]` records nothing, so no `create`,
join or leave carries one. Omission is decided on raw values before rendering,
like the update diff, so the event set and `id` numbering are unaffected, and
a replay reads an absent key at `create` as `NULL`, losing nothing. A record whose
lifecycle starts after creation therefore shows no `state__<L>` entry at its
`create` and `[null, <first state>]` at its start, while its `run__<L>` shows
`[null, "0"]` at `create`.

**Any-kind entries.** An audited any-kind property expands to two entries,
`<p>` (the id, in the elected surface of the kind the row names) then `<p>_kind`
(through `kind_labels`), each `[old, new]`. The pair is **one audited property
for change detection**: an `update` carries both entries when either raw half
differs and neither when both are equal, and a `create`, join or leave omits both
when both are `NULL` (C7 keeps them `NULL` together). Taken half by half, a change
of kind with the same id text would carry only `<p>_kind` while `<p>`'s rendered
value — the new kind's elected surface — silently changed, and a replay would
pair the new kind with the old kind's surface. An events-source `rename` of `<p>`
renames the pair (`<r>`, `<r>_kind`); `only` / `ignore` address `<p>`; a records
source's changes-key collision check includes `<p>_kind`.

**`join_index` in a membership changeset.** A membership source audits
`join_index` by default: `(item_type, item_id)` names the owner's collection, the
changeset says what joined or left, and `join_index` — the row's key with its
owner — says which row: a replay pairs a leave with its join even when an owner
holds equal members twice, and reads the engine's join order (the owner's
join-order ruling, sprint small-builds). Its entry renders the `BIGINT` as
digit-form text, `[null, "<n>"]` on a join and `["<n>", null]` on a leave, first in
`changes`. `rename: {join_index: position}` renames it; an element field whose
output key is `join_index` collides with it under the existing `changes`-key rule
(`SourceNameCollision`, resolved by `rename`). The log's `id` numbers same-instant
joins of one owner in `join_index` order whether or not the entry is audited
(§ Ordering and determinism).

**The deactivation changeset.** A record's end-of-life renders as an
`update` whose changeset is exactly the state render's soft-delete pair,
under its default output names — fixed, mode-definitional keys
(`DEACTIVATION_CHANGES_KEYS`, [`exporters/source/events.py`](../../src/fabulexa_forge/exporters/source/events.py)):
`"active": ["true", "false"]` (the CAST-AS-VARCHAR boolean text) and
`"deactivated_at": [null, <text>]`, the text the log's own `render` election
applied to the event's instant in the pinned in-JSON form — the same instant
`occurred_at` carries, as the state table's `deactivated_at` column would
render it. Both pairs are deterministic recodings of the one base fact the
`d` event already stands on (`deactivated_at` non-NULL at that instant; the
contract's C7 biconditional ties `active` to it, and `deactivated_at` is
NULL while active by contract) — the same fidelity class as the op → event
recode, never an invention. The pair is outside the audited property set and
outside `only` / `ignore` / `rename` reach: it is the event's own content —
what deactivation writes — not an audited-set projection, so narrowing never
removes it and it is never an empty changeset. A records
source's final `changes`-key surface includes both keys, so an audited
property's output key landing on `active` or `deactivated_at` is refused at
plan time (`SourceNameCollision` — resolve by renaming the property); a
membership source emits no deactivation changeset and its field names are
unconstrained. A records source therefore never emits `destroy`: the state
render keeps every deactivated row, so there is no population the mode
drops on a records source's account. A future hard-delete state shape would
be the author election that reintroduces it; none exists, so no knob is
invented (CLAUDE.md Principle #8).

**Elected rendering inside `changes`.** An audited reference-valued property
renders its old/new values in the elected surface of the kind each value names —
the every-referencing-column rule applied to the diff — and a membership reference
field's `<f>_id` entry renders the member kind's election (`<f>_kind` is
the qualifier, as in the junction render). Every `changes` reference entry is a
translated site of the shared edge render (§ Identity and key election): a deleted
target renders its old key, a dangle its recorded orphan key (`-1` for the run's
first sentinel under `record_index`), and an id no step resolves renders verbatim,
because `changes` is a text carrier — an unrecorded orphan logs `"k99"` under
`record_index`, and `changes` never draws `reference-unrenderable`. `NULL` stays
`NULL`. No type rule is needed: `changes` values are `VARCHAR`
strings, so a digit-rendered `record_index` is just another string. The
`changes` column is plain `VARCHAR` JSON text rendered in the SELECT, so writers
serialize it as any other column — no writer extension, no JSON column type.

**Raw values decide the log.** An entry's omission from a `create`, join or leave and
an `update`'s changed-property set compare the bundle's raw values before any
translation — a fixed reference's raw `prop__<p>` lag pair, as for any-kind and
membership entries. Translation is rendering only. A dangled untracked reference
therefore logs its entry at `create`: `"customer": [null, "-1"]` under
`record_index`, `"customer": [null, "__dangling__0"]` under `record_id`. A reference
to a present record whose elected key is `NULL` logs `[null, null]` at `create` (the
raw id is not `NULL`), and an `update` between two such records is logged
(`"owner": [null, null]`): two raw ids that render one key are still a change.

A property elected `json_keys.keep`, by its tables or by the events source's own `render`,
is compared on the kept keys of its raw values. A write that changes only left-out keys is
no `update` of the log and takes no `id`; beside another audited change, the `update` has no
entry for the JSON property. A payload with no kept key is `{}`, not `NULL`, so its `create`
lists it. An audited property that no table emits and the source does not elect shows its
whole value ([`json-keys.md`](json-keys.md) § What `keep` does not hide).

**Render elections inside `changes`.** A render-elected property — every
election kind, the temporal spellings included — carries its elected text
form in its `[old, new]` entries, inherited from the kind's declared tables
under the per-kind agreement rule (`ElectionKindConflict`). An events source
may elect for itself: its own `render`, keyed by audited bare name as its
`rename` is (`due_on: {instant: timestamp}`; an element-field name on a
membership source), takes the typed forms a table's does, checked by the same
rules with the same messages. It is how a log exported without its kind's
tables reads as those tables would. A property with no election anywhere
renders raw codec text; for a column the sidecar marks an instant that is refused. The
log applies each
rendering authority to the folds' codec strings cast back to their declared
source types, at the same site key election renders reference entries; the
export-time guards (parse mismatch, decimal overflow, the JSON payload
guards) fire at the log site exactly as at a table site. A `duration` entry is the whole
number's text (`[null, "14"]`) and a `bool_parse` entry `"true"` / `"false"`; a value either
cannot publish fails an unmarked bundle's export and is shown as its own text on a marked one,
where the table's column is `NULL`. The audited-property
diff — changeset membership, the empty `update`, `id` numbering — compares
unrendered values, so no rendering moves the event set. In-JSON
temporal text is pinned to the writers' per-type forms. The full reach rule,
its scoping to what the log renders, and the pinned forms:
[`value-rendering-elections.md`](value-rendering-elections.md) § Event-log
and after-image reach.

**One rendering per property.** The declaring parties of an audited property
are every declared table of its kind that publishes it and every source of
that kind (or `(kind, property)` membership) that elects it:

| Tables publishing the property | Sources electing it | `changes` rendering |
|---|---|---|
| None | None | Raw codec text |
| None | One or more, all identical | The sources' election, for every source of the kind (a silent source takes it) |
| One or more, all electing identically | None | The tables' election (as before a source could elect) |
| One or more, all electing identically | One or more, identical to the tables' | That election |
| Any | Any, with two parties differing — a source electing beside a silent publishing table included | `ElectionKindConflict`, naming the two parties (a table by name, a source as `events source #<n>`) |

A silent source takes what the other parties agree; a silent publishing table
asserts the raw form, as it always has, so a log may not elect what a table
beside it shows raw. A table that leaves the property out (`columns`,
`ignore`) is no party.

**An instant without a format is refused.** When the sidecar marks a published or audited
property `time: instant` and no election renders it, the plan refuses the config
(`InstantFormatMissing`, [`date-formats.md`](date-formats.md) § The rule), every
such property of every table and of the log in one message, before the agreement rule above is asked. A property the
declared tables publish gets one line for all of them and the log together: `table '<t>'
column '<c>', in the changes entries of events '<log>' too: add prop__<p>: {instant:
epoch_seconds} to the render of table '<t>'`. The tables must elect it, since a source's
election beside a silent table is refused, and one setting then mends both; where another
table or a source has a format already, the line names that one. A property the log alone
shows gets a line per source: `… to the render of events source #<n> (kind '<kind>')`. A
membership's element field is named the same way, its kind as `<kind>.<property>` and its
table key as `elem__<f>`.

An emit older than the mark declares one instant, by `engine_written: lifecycle_entered` (a
lifecycle's `prop__entered__<L>`, audited where a scenario tracks it): left raw in a log it
draws an `instant-written-as-nanoseconds` notice ([`notices.md`](notices.md)) and nothing is
refused. A column with `unit: ns` and no `time` is never asked for a format: it may be a
length of time. Nor is a marked column a corrupt run retyped, since an `instant` election
takes a BIGINT alone.

**Identity semantics.** `(item_type, item_id)` names the **audited item** — the
polymorphic-reference idiom: the record for a records source, the owner's
collection for a membership source. It is a dereference key, not a per-row key:
an owner's collection logs one `create` per joining member under the same pair,
the association recovered from `changes`. `item_id` is a kind-targeted edge
render — structurally the junction member column, with `item_type` as its
qualifier: it is not a thing-table identity column, and `item_type` makes
cross-type collision structurally irrelevant, exactly as `<f>_kind` does. One
item-type's `item_id` values share one identity space — its kind's one elected
surface. Under `declare_keys` the log declares `PRIMARY KEY (id)` — `id` is
per-row unique by construction, so the key stands on the render rather than on a
contract guarantee or an author's claim ([`declared-keys.md`](declared-keys.md)
§ Key resolution per output table).

**`id` numbers this log's configured events.** It is the event's position among
the rows *this* log emits, not an absolute address for an event in the emit.
Narrowing the audited set with `only` / `ignore` narrows the fold's change scope, so
a change to an unaudited property is no event of this log and takes no number, and
two configs over one emit number differently. A selection-excluded record's events consume no number for the same
reason — a log numbers what it was configured to audit. The guarantee is
per-export monotonicity, not cross-export
identity — an application's audit-table key numbers what that application chose
to audit and is not comparable to another's.

**`id` is not a `seq`.** Three sequence numbers exist in the package and they
are deliberately distinct. The log's `id` orders by `(event_sim_time,
item_type, event_class, record_id, records row ordinal and tie ordinal or
membership field tail)` over the log's
configured event set; the [stream](streaming.md)'s `seq` and the
[playback seam](playback.md)'s `seq` order by the seam's canonical order over
their own selections. The log and the stream differ only in the relative
priority of `event_class` and the source identity — both are deterministic,
both resolve the update-before-deactivation tie identically (within one record
the source identity is constant), and they interleave distinct item types at
one instant differently. The log reports its own emitted row order rather than
adopting the seam's: a table whose key is not monotone in its own rows is not
what an audit table is. Hence `id`, the audit-table key, not `seq`, the seam's
word for a per-selection canonical position.

**Cross-kind legality.** The log is the one tabular output spanning kinds. This
does not breach same-kind-only tabular combination: that rule governs
*thing*-rows sharing a column shape; the log's columns are event-shaped and
`item_type`-qualified — the same reason a stream may interleave kinds on one
topic. A delivery lane for events, not a population table.

**Sources.** Each `events` source addresses a population exactly as a `tables`
entry does (a kind, or a membership) and resolves with the same errors. A
source's `where` narrows which records (or which intervals) feed the
stream through semi-joins, temporally honest at every event
time because the columns it reads never change (§ Row selection); its `state` is read at
each event's own instant. Sources
auditing one item space must be selection-disjoint (below) — one audit stream
per item, so no event is double-logged and no two *sources* contribute rows
colliding on the order key.
Within one source the key still ties exactly where the input permits
byte-identical rows (the contract's byte-identical membership intervals), which
is why the log's key is `id` and not a composite of the rendered columns; a
corrupter's repeated records rows are told apart by the row ordinal the records
arm's key carries. A kind may be audited without having a
declared state table and vice versa — the log is its own declaration. Absent
`events` block: no log, and the emit's history is dropped from the export —
legal, author-declared dropping (a Type-1-only app), never an error. No new
derivation resident backs the log: it composes the existing row-state-events and
membership-events folds; the changeset diff and JSON serialization are source
render concerns, single-consumer, and live in the mode.

**Selection-aware disjointness.** Two sources can collide only where they audit
one item space — two records sources of one kind, or two membership sources of
one `(kind, property)`. Disjointness is
decidable from the config alone, so exactly these shapes establish it:

| Two sources auditing one item space | Result |
|---|---|
| Both declare a `where` entry on a **common column**, or (records sources) a `state` entry on a **common lifecycle**, and the two entries are disjoint by the form rule | Legal — no record can satisfy both at one instant, whatever their other entries do |
| Any other shape | `SourceEventSourceOverlap` at plan time, naming both sources |

The **form rule** ([`selection-spine.md`](selection-spine.md) § The form rule) decides
each pair from the two values alone: two positive values are disjoint when they share no
element, `null` counting as one; a positive value and a `{not_in: Y}` when every element
of the first is in Y; two `not_in`s never.

Two sources split by disjoint states may both audit one record over its life, never at
one instant: a move is a `destroy` in one and a `create` in the other at the same
instant, the two writes an application makes when it moves a row between tables.

Legality is existential: one common column or lifecycle with disjoint entries
suffices, and entries the sources do not share — or shared keys whose entries
overlap — do not defeat a disjointness another establishes. Elements compare as typed
values under the column's sidecar-declared type, never as written strings: `'5'` and
`'05'` on a `BIGINT` are one value, and string comparison would silently license
double-logging. An element without an offset on a zoned column reads in the anchor's zone, as
the selection itself reads it. The gate consults no row data, so two predicates that happen to select
disjoint rows while sharing a typed value are still refused. Disjointness never implies
coverage: a record neither source selects is audited by neither.

### Domain vocabulary

Two opt-in declarations extend the event log's and junction render's
kind-name and `changes`-key surfaces with author-chosen vocabulary — the
reach no table/column declaration touches, because these are kind names and
property names rendered as *values*, not as columns. Both default to
engine-verbatim names (no invented mapping — CLAUDE.md Principle #7):

- **Per events source, `item_type` and `rename`.** `item_type` overrides
  that source's resolved item-type wholesale — per-source granularity,
  naming each `where`-split of a kind for the concept it actually represents
  (kinds are the engine's grouping, not the consumer's vocabulary —
  § Rationale). `rename` maps an audited property (or
  membership element field) bare name to its `changes` output key, mirroring
  the declared-table `rename` grammar; a reference field's entry renames its
  expanded `<f>_kind` / `<f>_id` pair in place. An optional `description`
  re-voices the gloss the README gives that source's `item_type` label
  ([`documentation-channel.md`](documentation-channel.md) § The author
  description override); it shapes no data and is excluded from the
  incremental fingerprint.
- **`SourceConfig.kind_labels`** — one engine-kind → domain-label map,
  applied everywhere a kind name renders **as a value**: the default
  `item_type` of every events source (including the owner half of a
  membership source's `<label>.<property>` identity), `<f>_kind` and
  `<p>_kind` entries inside `changes`, a state table's `<p>_kind` column, and
  junction `member__<f>__kind` column values. It is
  the only reach into surfaces carrying no per-source declaration — a
  junction's member-kind values are structurally kind-valued — and it
  carries the one-concept-kind case in a single declaration.

**Item-type resolution**, per events source, first match wins:

| Condition | Resolved item-type |
|---|---|
| `item_type` declared on the source | The declared string, verbatim |
| Records source, kind in `kind_labels` | The kind's label |
| Records source, kind not labeled | The kind name |
| Membership source, owner kind `K` labeled | `<label(K)>.<property>` |
| Membership source, owner kind not labeled | `<K>.<property>` |

**Item-type distinctness.** Records item-types (kind names) and membership
item-types (`<K>.<property>`) are distinct by construction absent aliasing;
aliasing makes collisions expressible, and the `(item_type, item_id)`
dereference idiom (§ The event log) decides which are legal — refused as
`SourceItemTypeCollision`:

| Condition | Result |
|---|---|
| Two records sources of one kind resolve one item-type | Legal — one item space behind one dereference key (a kind split across sources by `where`) |
| Two membership sources of one `(kind, property)` resolve one item-type | Legal — the same shape at the membership grain |
| Two records sources of different kinds resolve one item-type | Refused — two identity spaces behind one dereference key |
| A membership source resolves the same item-type as a source auditing another item space | Refused — item-type is what separates collection changes from the owner's own lifecycle rows |
| Two records sources of one kind resolve different item-types | Legal — each item-type is its own dereference key |
| A source's resolved item-type equals the **rendered name of another kind** (that kind's label, or its verbatim name when unlabeled) | Refused — one rendered name identifies at most one kind, audited or not |

The rendered-kind-name clause ranges over the emit's whole kind universe,
the same range as label injectivity (below) — an unaudited kind's rendered
name still reaches the output through `<f>_kind` and junction member-kind
values. Override, label, and verbatim name are one vocabulary that must not
contradict itself; no layer outranks another.

**`changes` key resolution.** An audited property's output key is its
`rename` entry when declared, else its bare name; key order stays sidecar
column-declaration order of the *source* properties — rename relabels, it
never reorders. A membership reference field's rename renames its expanded
`<f>_kind` / `<f>_id` pair in place; `only` / `ignore` still address the
bare field name. Two properties resolving one output key, a `rename` key
naming a non-property or a narrowed-away property, or a `rename` key naming
a `slice_only` property are each refused at plan time (never a
silent collision or drop) — the collision case joins the output-table /
output-column collision `SourceNameCollision` already covers (§ Validation
Rules).

**Kind-label rendering.** `<f>_kind` and `<p>_kind` entries (event log),
`ref_kind__<p>` values (state render) and `member__<f>__kind` values (junction)
render through
`build_kind_label_expr` ([`exporters/source/columns.py`](../../src/fabulexa_forge/exporters/source/columns.py))
— a compile-time `CASE` over the declared `(kind, label)` pairs with
**identity fall-through**: a value matching no pair (an unlabeled kind, or a
corrupted emit's mutated cell) renders verbatim, and `NULL` stays `NULL` —
the mapping is total, so a corrupter's defect surfaces unchanged, never
masked and never a render-time error. Inside `changes`, an `<f>_kind`
entry's `[old, new]` halves each render through the map independently — a
pure value recode commutes with the old-value lag. Byte-identical
passthrough when no labels are declared, mirroring the no-join composition
rule for default elections (§ Identity and key election). The mapping is
the same fidelity class as a table rename (CLAUDE.md Principle #3): the
value still traces to the base-layer kind name through a config-declared
bijection.

**Label vocabulary integrity.** `<f>_kind` disambiguates per row and a
junction may admit several kinds, so the *rendered* kind vocabulary must
stay injective over the emit's whole kind universe — not just kinds in
declared tables, since a member field's admitted kind universe is not
bounded by the declaration list: every `kind_labels` key names a sidecar
kind (`SourceKindLabelUnknown`), two kinds cannot map to one label
(parse-time), and a label cannot equal the rendered name of another kind
(`SourceKindLabelCollision`).

**Ordering consequence.** `item_type` is a component of the log's order key
(§ Ordering and determinism); the key uses the *resolved* item-type, so
declaring `item_type` or `kind_labels` can reorder events that share an
instant across item-types and therefore renumber `id` — within the log's
existing per-export-monotonicity contract ("two configs over one emit
number differently", above), not a new guarantee.

Vocabulary resolution is compile-time and window-invariant — no interaction
with incremental export beyond the existing rule that the window
fingerprint binds the config; touches no key column under `declare_keys`;
and is a render-time presentation concern the derivations folds and the
reader never see.

### Identity and key election

Which identity surface each column carries is the cross-mode key-election
surface's contract ([`key-election.md`](key-election.md) § Rendering: source).
The source-mode summary:

| Rule | Behavior |
|---|---|
| State-table identity | The identity column renders the kind's one elected surface, read from each records row's own surface column (`record_index` or `presentation_id`) — never joined — so the table's rows are the emit's rows, each with the key it carries |
| Referencing columns | Render, per row, the elected surface of the kind the row names, over the column's **declared targets** — a fixed reference's one kind, an any-kind `prop__<p>`'s `references_kinds` (the row's `ref_kind__<p>` naming its kind), a member field's `member__<f>__kind` `references_kinds`, a junction owner's `record_kind` — never which tables exist. The column's type follows the rendered-type rule ([`key-election.md`](key-election.md) § Referencing columns over declared targets). Every value goes through the shared edge render, at a cell site or a translated site (below) |
| Event log `item_id` / `changes` | Kind-targeted edge renders: `item_id` in the audited (or owner) kind's surface, typed by the same rule over every source's surface; each audited reference property in the surface of the kind it names (§ The event log) |
| `declare_keys` | State tables declare the identity-column primary key, plus `presentation_id` uniqueness when the kind's `presentation_keys` claim carries a `unique_within` and the column survives un-absorbed ([`declared-keys.md`](declared-keys.md) § Key resolution per output table). The event log declares `PRIMARY KEY (id)`; junction tables declare nothing |

**Cell sites and translated sites.** Every reference value source renders goes through
the shared edge render ([`key-election.md`](key-election.md) § Rendering a reference: cell sites and translated sites; the cell sites and the
translated order):

| Site | Where in source | Value |
|---|---|---|
| Cell site | A state table's reference columns at the full export, and under the horizon compile at a cutoff past the emit's `slice_at` | The row's own cells: under `record_index` its `ref_index__<p>` cell (a dangle's `-1`, a deleted target's old index); under `record_id` the id (a dangle's sentinel); under `presentation_id` the translated order, since the bundle carries no presentation cell for an edge |
| Translated site | A junction's owner `<K>_id` and member `<f>_id`; every `changes` reference entry; a membership source's `item_id`; a state table under the horizon compile at a cutoff at or before `slice_at` | The first of: the target's least key at the horizon; a later record's own key at the emit's tape's end; the key a corrupt run recorded for the orphaned id (`Sidecar.orphan_keys`); the id verbatim in a `VARCHAR` column; else `NULL` |

A deleted target therefore renders its old keys at every site — `k02`, `1` or `1002`
under `record_id`, `record_index` or `presentation_id` — and a dangle its recorded
mint. The keyword `cell_sites` on `build_source_query_specs` (and on the state render
and its site builder) selects the state table's site: `True` at `export_source`, and at
the horizon compile `tape.tape_end is not None` — the truncated tape exposes a
tape's-end cell only past `slice_at`. A records source's `item_id` names the event's own
record, which always exists: it joins the kind's identity translation
(`build_identity_translation_sql`) on the fold's own `record_id`, one row per
`record_id` at the record's least key. A column whose every declared target elects
`record_id` (or that has none) composes plain SQL — no join and no `CASE` — so an
all-`record_id` export's SQL is the id read verbatim. Every translated join is one row
per `record_id`, the record's least key, so no translation multiplies a row even over a
corrupted emit ([`key-election.md`](key-election.md) § The identity join relations).

**The `reference-unrenderable` notice.** A typed reference column (a state column, a
junction owner or member column, a membership source's `item_id`) that renders `NULL`
for an id no step resolves draws one `reference-unrenderable` [notice](notices.md) per
(table, column) with the row count, its surface and target kinds, and the remedy
`Elect record_id for <kind> to render them verbatim`. It is counted at the full export
after the elected-key check and before any data, and at every horizon compile — each
drip window and each tier-2 `state(T)` / `window()` ask its own; the log's `item_id`
count covers only the rows the compile delivers (`event_sim_time >=
log_from_sim_time`). `changes` is text, so step 4 renders every unresolved id there
verbatim and `changes` never draws the notice. The notice changes neither the output
nor the exit status; a reference the order renders draws none.

The election's gates — `ElectionKindUnknown` and `ElectionPresentationUndeclared` —
run once when the export resolves its `keys` block, before the plan; the plan
renders the resolved surfaces and adds no identity gate of its own.

**The elected-key notice.** Before any writer runs, the export checks every
`(kind, surface)` it renders with a non-`record_id` surface — through a state
table's identity, a referencing column's declared target, a junction owner or
member target, the event log's `item_id` or a `changes` reference — once per
invocation however many columns render it. The check counts the kind's identity
relation (the record-index or presentation-key relation, projecting
`(record_id, <surface>)`) with the shared aggregate `elected_key_counts`:
`rows = COUNT(DISTINCT record_id) = COUNT(DISTINCT value)` and no `NULL` value.
A relation that fails draws one `elected-key-duplicate` [notice](notices.md) and
the export proceeds:

| Condition | Result |
|---|---|
| Every checked relation passes | No notice |
| A relation fails — a value shared by two records, two rows of one record with different values, or a `NULL` value | One notice per `(kind, surface)`, naming the kind, the surface, the four counts and every output table and column that renders it; the exit status is unaffected; every table's rows are the emit's; a record carrying more than one key renders its least key in referencing columns, and the notice says so |
| Several relations fail | One notice each, in `(kind, surface)` name order, after the plan's notices and before any data |
| A conformant emit | Never fires: the contract makes every identity surface a bijection on `record_id` |

The notice text is
`elected key '<surface>' of kind '<kind>' is not one-to-one with record_id
(rows=<n>, distinct record_id=<n>, distinct <surface>=<n>, NULL <surface>=<n>);
rendered by <table>.<column>[, …]; the export proceeds with the emit's rows as
they are`, followed, when rows exceed distinct `record_id`s, by `; a reference to
a record with more than one <surface> renders its least <surface>`. The rendering
list is in output order — tables in declared order with the event log last, a
table's columns in output order, output names after `rename`; the event log
contributes at most `<log>.item_id` then `<log>.changes`, the latter once however
many `changes` keys carry the kind.

| Entry point | Check |
|---|---|
| `export_source` | At the tape's end, after compiling; order: plan notices, overlay validation, elected-key notices, `keys-not-declarable-csv`, then data |
| The horizon compile (`build_source_horizon_specs`) — the windowed compile (the incremental driver, shaped playback's `window()`) and shaped playback's `state(T)` | Once per invocation or ask, at its position over the truncated tape, after the compile, over the relations the units it *returns* render: a kind only an unselected unit renders is not checked, and each notice names only selected tables. `state(T)` therefore gives exactly the notices `window(…, T + 1)` gives over the same selection |

A creation-constant surface unique over a horizon's rows is unique over any
earlier horizon's, so one end-horizon check covers both horizons of a windowed
compile. A `duplicate_rows` defect alone never draws the notice — the identity
relations are `DISTINCT` over `(record_id, <surface>)` and the operation copies
identity columns whole — so it fires on a `presentation_id` nulled or mutated by a
corrupt run (a duplicated record's copy included) or on a hand-edited emit. Source's
check is the shared guard ([`key-election.md`](key-election.md) § The elected-key
uniqueness guard): base, dimensional and streaming give the same notice on a marked
bundle and refuse on an unmarked one, where source notices on every bundle.

### The `slice_only` posture

Auto-projected surfaces — the `state` render's classified projection and the
event log's audited set — narrow to `tracked` + `constant` columns, per the
export-wide policy ([`slice-only.md`](slice-only.md)): a `slice_only` column is
**omitted** with one `slice-only-column-omitted` [notice](notices.md) per column
per unit (per events source for the log), in plan order. A *declaration* entry —
`columns`, `rename`, `only`, `ignore` — naming a `slice_only` column
is refused (`SourceSliceOnlyRead`): the entry is unsatisfiable, an error rather
than a silent ignore. A `where` key is refused by the stricter constant-class
gate instead (`SourceWhereNotConstant`, § Row selection), which admits only
`constant` and so covers `slice_only` and `tracked` under one message.

Omission is column-projection-only: row sets, ordering, and incremental window
membership are identical with or without it. The junction render is untouched
(membership columns carry no class).

### Operational presentation defaults

Source output looks like a real system's tables. Every column default in the
render sections above is **derived** from sidecar identity — never invented —
and overridable via per-table `rename`. Payload columns keep their sidecar
DuckDB types untouched: the mode cannot know a `BIGINT` property is a duration
or a count, so it renders only the *structural* sim-time columns as wallclock.
Which structural columns those are is the reader's answer, not source's — the
renders read the instant-carrying columns of their table category off the
structural-temporal surface ([`reader.md`](reader.md) § The structural-temporal
surface); the *names* those instants take in output (`created_at` /
`updated_at` / `deactivated_at` / `joined_at` / `left_at` / `occurred_at`) are
source's presentation policy.

**Collision policy.** After defaults and renames resolve: two output tables with
one name (the event log's included), or two columns of one table with one name,
is `SourceNameCollision` — an error at plan time, never a silent suffix or drop.
Names that differ only in upper and lower case are one name, as they are to DuckDB
([`dimensional.md`](dimensional.md) § Output naming); the keys inside the log's
`changes` are JSON, where case tells them apart.
Every `rename` key is source identity — the source column name — never a derived
output name, precisely so a default-name collision is always resolvable.

### Presentation-name posture

`last_mutation_sim_time` is a sim-internal bookkeeping column — a high-water
mark over a record's content lifecycle. Its **value** channels as the recorded
trail: the `updated_at` presentation default (§ The `state` render). Its **raw name** never reaches output: the
name is a reserved output column name (the shared check in
[`exporters/reserved_names.py`](../../src/fabulexa_forge/exporters/reserved_names.py)),
so a `rename` targeting that output name is refused at plan build. This is the
companion of the playback seam's posture ([`playback.md`](playback.md) § The
recorded trail); [`dimensional.md`](dimensional.md) carries the same
reserved-output-name check on its author-named columns.

### Wallclock timestamps: the anchor is required

Every structural sim-time column renders through the effective anchor via the
shared renderer (`render_anchor_temporal_expr`) — byte-identical rendering
semantics to every other wallclock mode, same precedence (CLI → config `rebase`
→ sidecar `runtime`), same DST and ambiguity failure rules
(see [`anchor.md`](anchor.md)). Source **requires** a resolved anchor — a
requirement independent of, and stricter than, the general anchor-required-
for-an-explicit-election rule ([`temporal-elections.md`](temporal-elections.md)
§ Anchor requirement): source has no default-rendering fallback path at all:

| Anchor resolution outcome | Result |
|---|---|
| `EffectiveAnchor` resolves (sidecar runtime, possibly overridden) | Export proceeds; all structural sim-time columns are wallclock `TIMESTAMP` |
| No anchor resolves (`None`) | Error `SourceAnchorRequired` — an operational dump never shows ns offsets; silently emitting raw integers would be a fallback |

A bare-shorthand `render` key on a declared table (`state` / `junction`)
must name an instant-carrying structural column of the table's category,
resolved through the reader's structural-temporal surface
([`reader.md`](reader.md) § The structural-temporal surface) — never a
hardcoded list — and must name a column the render actually emits
(`RenderKeyResolves`, [`temporal-elections.md`](temporal-elections.md)
§ Validation Rules).

### Ordering and determinism

The exporter is a pure function of `(emit, config, code version)`. Every emitted
table carries a total `ORDER BY` over raw sim-time keys and identity — never
over rendered timestamps (microsecond truncation would make ties
nondeterministic):

| Render | Total order |
|---|---|
| `state` | `(created_sim_time, record_id)`, then every output column by select-list position, ascending, `NULLS FIRST` (`_sql.records_render_order_by_sql`, shared with base). The tail orders only a corrupted bundle's copies of one `record_id`: copies equal on every column are byte-identical, so any physical row order gives the same bytes |
| `junction` | `(record_id, join_index)`, then a tie-break only a corrupted emit's repeated `join_index` reaches: `joined_sim_time`, then every other non-structural column in table order, each `VARCHAR`-compared, `NULLS FIRST` |
| event log | `id`, which is the row-number of `(event_sim_time, item_type, event_class, record_id, then a records source's row ordinal (1 on every row of a conformant emit) and tie ordinal (1 on every row of a conformant emit) or a membership source's `join_index` — the engine's join order, in the ordinal's place — then its fields in element-schema declaration order, VARCHAR-compared, NULLS FIRST, which order only a corrupted emit's repeated `join_index`)` — the folds' raw keys (`event_class` is the folds' own ordering ordinal) with `item_type` (the *resolved* item-type — § Domain vocabulary) interposed to disambiguate across sources. Sorting by the ordinal rather than restating the key is what keeps emitted row order monotone in `id` where the key ties (§ The event log) |

Determinism is judged per writer: **CSV output is byte-identical** across runs;
**DuckDB output is content-identical** — the same tables, column names, types,
and rows in the same order — not file-byte-identical (two writes of the same
tables differ in bytes). The notice sequence is identical.

**Memory.** Peak resident memory is measured, not designed for. It scales with
the DuckDB threads the emit connection runs, capped at 4 by default, and DuckDB's
own share is bounded by the reader's memory limit, 3 GiB by default, past which it
spills — `FABULEXA_FORGE_DUCKDB_THREADS` and `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`
are the levers on a memory-constrained host ([`reader.md`](reader.md) § DuckDB
resources). The driver is the event log's after-image width — an events source's
audited columns, not its rows — and within it the previous-after-image `LAG` and
`changes` JSON stage. The log is built one source at a time: each source's arm
(its fold, `LAG` and `changes` assembly) is a statement of its own, staged into one
table — created from the first arm, each later arm inserted — and `id` is numbered
over the staged rows ([`exporters/source/events.py`](../../src/fabulexa_forge/exporters/source/events.py)
`_build_numbered_log_sql`). So the peak is the widest source's arm, never every
arm planned at once. Measured on Cascade's source export when the staging landed
(forge-perf, one run each, output identical): 2.65 GiB to 1.80 GiB, the log's own
stage 2.68 GiB to 1.5 GiB. A windowed export's peak is per window (§ Incremental
composition).

### Delivery

`--fmt csv` writes one `<table>.csv` per output table into the output directory;
`--fmt duckdb` writes one typed table per output table into a single `.duckdb`
file. Both via the shared writer dispatch (`exporters/query_spec.py`),
materializing through `Emit.query_typed`; see [`writers.md`](writers.md). A
zero-row table is still emitted (header-only CSV / empty typed table). The
return contract matches every other mode: a mapping of every output table name
to its row count.

### Corrupter composition (the dirty source dump)

`corrupt → source` is a pipeline, not a feature, and its product is a dirty
operational dump with `defects.json` as the label-grade answer key — the
data-cleaning teaching corpus. Corrupters break conformance on purpose, and every
break is declared in `defects.json`. Structural checks are among those they may
break, but only a `schema_drift` column act can, and only C3 and C12
([`corrupters.md`](corrupters.md)). The source mode reads only sidecar-declared
structure, and the corrupted bundle's sidecar declares the drifted structure, so a
structural break reaches a source export only through a config naming a column
the bundle lacks — the marked-bundle rule below. Injected defects flow
through faithfully: schema-drifted columns export under their drifted names,
duplicated/deleted/phantom rows land in the dump, a mutated or nulled records cell
rides the state table and a mutated or nulled `history` value the log's after-images,
collided and duplicated ticks land as their own `update` rows, dangling references render the key the
corrupt run recorded for the orphan — the id under a `record_id` surface, the old or
minted key under `record_index` and `presentation_id` (§ Identity and key election) —
distorted intervals land in the junction tables. A defect that reaches an
elected key is reported by the `elected-key-duplicate` notice, never refused, so
the dump still lands (§ Identity and key election); every identity translation and
the recorded trail are one row per `record_id`, so a duplicated record lands as its
own copies and never multiplies the rows that reference it. No corrupter-aware
branch exists in the render; the guarantee holds by construction, verified by
[`tests/integration/test_corrupt_source.py`](../../tests/integration/test_corrupt_source.py).

The event log numbers whatever emit it is given. Removed history rows and
dropped events renumber densely; added rows — a duplicated record, a phantom
insert, a tie's second sub-event, an empty `update` — take numbers of their own. The log's `id` is dense, monotone, and per-row
unique whatever the emit, because the render constructs it, so the declared
primary key survives a corrupted emit where a contract-guarantee key would not: a
duplicated `record_id` lands as distinctly-numbered rows rather than a load
failure. A duplicated record's copies are told apart by the fold's row ordinal
(§ The event log): each copy logs its own `create` and its own `update` rows,
diffed against that copy's own previous event, and the copies number in ordinal
order. The ordinal is numbered over each row's full content, so a conflicting
copy (`duplicate_rows` in `mutation` mode) takes a deterministic place, and exact
copies, which share every value, are interchangeable. Over a corrupted emit the
export is as deterministic as over a conformant one, and `defects.json` names the
injected duplicate.

### An emptied value

An **emptied** value is one a record held and then lost: a patient leaves her
ward, an account loses its representative until the next one takes over. The
bundle's `history` gives the column a NULL row at that instant, and the value
stays empty until a later row fills it again. Only a column the sidecar marks
`may_be_emptied` can be emptied; the mark says "may", not "does". Source shows it
as the application database would:

| Output | What stands there |
|---|---|
| state table | the cell is empty when the record ends empty |
| event log | an update from the old value to null (`"ward":["w001",null]`), later one from null to the new value |
| any table, written as CSV | nothing between the commas: read it as NULL (DuckDB's `read_csv` does). An empty text is `""`, which `read_csv` reads as NULL too unless told `allow_quoted_nulls = false` |

The queries below run on this config over the pathway recipe world
([`../recipes/README.md`](../recipes/README.md) § The pathway world), where Cara
(`p003`) leaves her ward on 2024-01-03 at 18:00 and her ward is empty from then
to the tape's end. A test exports the world with this config and runs every query.

```yaml
# source.yaml
title: "Riverside Hospital: app database"
mode: source
source:
  tables:
    - {name: patients, kind: patient}
    - {name: wards, kind: ward}
  events:
    name: versions
    sources:
      - kind: patient
```

Each trap below says what a learner would wrongly conclude, then gives the query
that is right. A log entry's `changes` is JSON text, each changed column a pair
`[old, new]`; `changes->>'$.ward[1]'` is the new ward, NULL when it was emptied.

**1. "The latest value" skips the gap.** `arg_max(new_ward, id)`, `max_by` and
`last_value(new_ward IGNORE NULLS)` pass over NULLs, so each reads Cara's last
change as `w001`. Use `arg_max_null`, which keeps a NULL, or
`ORDER BY id DESC LIMIT 1`:

```sql
-- on the source.yaml export
select item_id as patient_id,
       arg_max_null(changes->>'$.ward[1]', id) as ward
from versions
where item_type = 'patient' and json_exists(changes, '$.ward')
group by item_id
order by patient_id;
```

Result:

| patient_id | ward |
|---|---|
| p001 | w002 |
| p003 | NULL |

**2. Dropping the null rows before a window function lets the old value run on.**
A learner who builds ward stays from the log, keeping only the rows with a ward
before `lead` finds each stay's end, sees Cara still on `w001`: the row that ended
her stay is gone. Find the ends over every row, then drop the empty ones:

```sql
-- on the source.yaml export
select patient_id, ward, entered_at, left_at
from (select item_id as patient_id,
             changes->>'$.ward[1]' as ward,
             occurred_at as entered_at,
             lead(occurred_at) over (partition by item_id order by id) as left_at
      from versions
      where item_type = 'patient' and json_exists(changes, '$.ward'))
where ward is not null
order by patient_id, entered_at;
```

Result:

| patient_id | ward | entered_at | left_at |
|---|---|---|---|
| p001 | w001 | 2024-01-02 12:00:00 | 2024-01-03 12:00:00 |
| p001 | w002 | 2024-01-03 12:00:00 | NULL |
| p003 | w001 | 2024-01-02 18:00:00 | 2024-01-03 18:00:00 |

**3. An inner join to the owner drops the rows with none.** Counting patients by
ward through `join wards` leaves out Cara (emptied) and Bob (never on a ward), so
the counts add up to 1 patient of 3. Keep them, on a line "nobody":

```sql
-- on the source.yaml export
select coalesce(w.name, 'nobody') as ward, count(*) as patients
from patients p
left join wards w on w.id = p.ward
group by all
order by ward;
```

Result:

| ward | patients |
|---|---:|
| Surgery | 1 |
| nobody | 2 |

**4. On a corrupted extract, an empty cell may be planted or real.** A `corrupt`
run can empty a cell on purpose (a planted defect, § Over a corrupted bundle),
and a learner takes every empty ward for a patient who left hers. The state table
shows the cells and the log the trail (§ The event log), so a planted empty is an
empty cell whose last logged ward is not empty; a real one ends empty in the log
too. With the bundle, `fabulexa-forge validate` fails a planted empty under C6;
the answer key (`defects.json`, the list of every defect the run planted) names
each. This corrupt config empties every patient's ward; Bob's and Cara's are
empty already, so it plants one, Alice's:

```yaml
# corrupt.yaml
seed: 1
operations:
  - kind: null_cells
    name: plant_empty_wards
    target: {table: records__patient, columns: [prop__ward]}
    amount: {rate: 1.0}
```

```sql
-- on the source.yaml export
select p.id as patient_id, p.ward as cell, l.ward as last_logged
from patients p
left join (select item_id, arg_max_null(changes->>'$.ward[1]', id) as ward
           from versions
           where item_type = 'patient' and json_exists(changes, '$.ward')
           group by item_id) l on l.item_id = p.id
where p.ward is null
order by patient_id;
```

Result:

| patient_id | cell | last_logged |
|---|---|---|
| p002 | NULL | NULL |
| p003 | NULL | NULL |

Result on the corrupted extract:

| patient_id | cell | last_logged |
|---|---|---|
| p001 | NULL | w002 |
| p002 | NULL | NULL |
| p003 | NULL | NULL |

### Over a corrupted bundle

A bundle `corrupt` wrote is **marked**: its `base.json` carries a top-level
`forge_corruption` member ([`corrupters.md`](corrupters.md) § The marked bundle).
On a marked bundle a column a source config names that the bundle's table lacks —
dropped or renamed by a corrupt run, or misspelled — does not raise. The export
drops the name, carries on, and emits one `column-absent-from-corrupted-bundle`
[notice](notices.md) per (bundle table, column, config site). On an unmarked
bundle every such name raises the plan error it names in § Validation Rules.

| Config site | Site label | Bundle table | Result |
|---|---|---|---|
| a table's `columns` | `table '<t>' (columns)` | `records__<kind>` (state), `membership__<K>__<p>` (junction) | `omitted from the output` |
| a table's `rename`, `descriptions` or `render` entry | `table '<t>' (rename)` · `(descriptions)` · `(render)` | as `columns` | `the entry is dropped; the rest of the map applies` |
| a table's `where` key; a `state` entry, whose column is `prop__state__<L>` | `table '<t>' (where)` · `(state)` | the subject kind's `records__<kind>` (a junction's owner kind); the membership table for an element or member key | `the predicate matches no row`: the table is written with zero rows |
| an events source's `only` / `ignore` entry | `events source #<n> (only)` · `(ignore)` | `records__<kind>`, or the membership table for a membership source | `it contributes no update` |
| an events source's `rename` or `render` entry | `events source #<n> (rename)` · `(render)` | as `only` | `the entry is dropped; the rest of the map applies` |
| an events source's `where` key or `state` entry | `events source #<n> (where)` · `(state)` | as a table's | `the predicate matches no row`: the source logs no event and overlaps no other source |

The column is the config's spelling: the base column name for a table site, every
`where` and every `state` entry,
the bare property or field name for an events source's `only`, `ignore`,
`rename` and `render`. Notices follow declaration order, per table `columns`, `rename`,
`descriptions`, `render`, `where`, `state`, and per events source `only`, `ignore`,
`rename`, `render`, `where`, `state`. Strict on every bundle: a kind or membership the config names,
every identity and election surface (`record_id`, `record_index`,
`presentation_id`, a source's `item_id` surface) and `keys:`. Each output is built
on an election surface no corrupter operation removes, so source has no omitted
table, and a reference translates against its target kind's records rather than an
output table, so no omission cascades. A retyped column is present, and its sidecar
type is read as for any column. One example line, a state table `patient` listing
`prop__name` over a bundle that dropped it:

`notice: table 'records__patient': column 'prop__name' is named by table 'patient' (columns) but is absent from this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it); omitted from the output`

**What a corrupted bundle shows.** These rules are bundle-agnostic; on a corrupted
bundle they put each declared defect where source exports it — the state table at the
tape's end for a records cell, the event log at its instant for a `history` row, the
junction for a membership row, every referencing column for an orphan — and the
defect × mode table states it per operation
([`defect-visibility.md`](defect-visibility.md) § The defect × mode table). A
records-cell defect on a tracked column shows in the state table, not in the log (an
audit log records writes, not table state), and a `history` defect before the tape's end
shows in the state table only at an earlier horizon
([`defect-visibility.md`](defect-visibility.md) § Visibility scope). A config that
declares no table or source over the damaged data shows nothing for it.

### Incremental composition

`--next` / `--from` / `--to` work over source exports through the cross-mode
driver (see [`incremental.md`](incremental.md)) — window math, cursor,
fingerprint, drained detection, labels, empty-window emission, and staging are
its shared mechanics. The source mode contributes its horizon compile, one entry
point at an inclusive position:
`build_source_horizon_specs(emit, config, anchor, election, at_sim_time,
log_from_sim_time, notice_sink, *, tables)`. It opens the **truncated tape** at
`at_sim_time`, builds the plan whole-config against the tape's sidecar view (plan
notices to the sink), compiles every unit's full-export render with its base reads
shadowed by the tape's relations, keeps the event log's rows from
`log_from_sim_time` on (each with its whole-tape `id`; `0` keeps every row), then
runs the elected-key check over the selected units against the tape, its notices
after the plan's ([`derivations.md`](derivations.md) § The truncated-tape surface,
[`incremental.md`](incremental.md) § Horizon windowing). Below the tape's first
event instant — a negative position included — the tape is empty. It has two
callers: the windowed compile (`build_windowed_source_query_specs`, the
incremental driver's and shaped `window()`'s), which calls it at the cutoff
`end_ns − 1` with the log kept from the window's start and sets the delivery write
modes; and shaped playback's `state(T)` over a source shape, which calls it at T
with the log kept from instant 0 ([`playback.md`](playback.md) § Shaped state). So
a source shape's `state` and `window` are one compile: one horizon, whatever units
are delivered. Each unit of a window is delivered by a static class:

| Render | Class | Window k delivers |
|---|---|---|
| `state` | `snapshot` | The current-row table as a producer slice at the cutoff would have written it — records created by the cutoff, tracked properties as of it (the records cells once the cutoff passes the emit's `slice_at`), references at translated sites (cell sites past `slice_at`), `active` / `deactivated_at` rendered at it, `updated_at` the recorded trail — replaced whole every window |
| `junction` | `snapshot` | Every interval joined by the cutoff, an interval still open at the cutoff carrying a NULL `left_at` — replaced whole every window |
| event log | `append` | The log over the tape at the cutoff, narrowed to the events at or after the window's start (`build_event_log_window_sql`): exactly the events in the window, each carrying its whole-tape `id`. This equals the log at the cutoff minus the log at the previous cutoff, because the log over a tape at a cutoff is a prefix of the log over a longer tape (below) |

The plan is the mode's unit of validation, and its gates and notices are
plan-scoped, not per output table, so the horizon compile builds the whole plan
once per window, and its notices reach the sink once per window. Its `tables`
selection — the shaped playback head's per-ask projection
([`playback.md`](playback.md) § Shaped window); the incremental driver passes
`None` — decides only which units' specs are returned. The floor of a source
horizon compile is therefore one whole-config plan build. The data-reading
steps, the elected-key check and the `reference-unrenderable` count, run once per
invocation after the compile (§ Identity and key election) and report by notice, so a
source shape has no data-level refusal. A drip of a corrupted bundle drains to its
one-shot export: only a window whose cutoff passes `slice_at` reads the records cells
of tracked columns, every earlier window delivering `history`'s as-of state, and every
translated reference renders the same key in every window.

**Every unit reads the tape's staged tables.** The horizon compile wraps a
spec so its base-table reads resolve to the tape's replacing relations
(`shadow_base_relations`, [`playback.md`](playback.md) § The compile indirection).
The event log's arms read a source kind's truncated records relation at many sites,
and DuckDB inlines a CTE at every reference, so a wrap holding the replacing SELECT
would re-derive the truncated records presenter's per-record fold over `history` once
per read. Each replacing relation is therefore a temporary table staged once per
horizon, and the one plain wrap `state`, `junction` and the log share reads it: no CTE
is declared `MATERIALIZED`. The log's own arms are staged one at a time under the same
wrap, before `id` is numbered (§ Ordering and determinism).

The window's event-log spec builds the log once, over the end horizon, and narrows it
to the window's events after numbering — never a difference of two whole-tape logs.
On the security-logs emit (903,617 `history` rows; a weekly drip of 13 windows), at
the default thread cap and DuckDB memory limit (THP `madvise`), the windows peak from
0.84 GiB to 3.465 GiB (the last, 1.35 times the same config's 2.56 GiB one-shot):
a window's log is numbered over every event up to its cutoff, so its cost grows with
the tape behind it. Output identity with the two-horizon difference is pinned in
[`tests/exporters/source/test_windowed_event_log.py`](../../tests/exporters/source/test_windowed_event_log.py).

No render sees a window, so there is no windowed render shape and no
windowed refusal: a `columns` / `rename` entry naming `last_mutation_sim_time`
windows like any other column, its value honest at every cutoff. A `where`
selects the same rows in every window, because the columns it reads never change
(§ Row selection). A `state` is read at each cutoff, so a record whose state changes
between two windows leaves one split table and appears in its sibling in the later
snapshot. The
incremental estate is the real-world archetype whole: nightly full extracts of
app tables and their association tables plus an appended audit log — the
no-CDC teaching shape.

**`id` under incremental.** The log's numbering is anchored at the tape's start,
not the window's: the log over the tape truncated at a cutoff is a prefix of
the log over the whole tape (the same total order over fewer events), so an
event carries the same `id` whichever window delivers it, and a re-run
reproduces it. Successive windows from the tape's first event concatenate into
a dense prefix `1 .. N` with no renumbering and no overlap; an empty window
contributes no rows and consumes no number. A `state` selection keeps this: whether an
event is an enter, an exit or nothing depends only on the series up to it. A range export starting mid-tape
(`--from` after the first event) begins above 1, and the front gap is the honest
report that earlier events exist and were not exported — tape-anchoring is what
makes the number stable, and window-local numbering would trade that away.

The bookkeeping table names (the DuckDB `_export_meta` / `_export_windows`
tables) are reserved for source output table names under the existing
cross-mode rule (`exporters/reserved_names.py`), enforced at plan build so a
full export and a later incremental drip on the same target agree.

### `init --mode source` inference contract

`init` proposes; the author edits and owns. `generate_source_init_config` is a
pure function of `(emit, code version)` emitting a commented candidate config.
It reads the `types` and `engine_kinds` registries (each kind's collections
located through the reader's membership locator), per-column temporal classes,
and the `presentation_keys` registry — never a table name and never a kind's
registry role. No split is proposed and no `columns` list: no `where` on any
unit. The proposal is annotated with the emit's forwarded
documentation as YAML comments — scenario narrative and table descriptions —
under the shared
annotation contract ([`documentation-channel.md`](documentation-channel.md)
§ `init` annotations); comments are not grammar, so the self-gating posture is
untouched. The required `title` is proposed from the emit's scenario name
([`companion-artifacts.md`](companion-artifacts.md) § The title).

| Emit condition | Proposal |
|---|---|
| Each type, in type-name order | One **active** state table: `name: <type>`, `kind: <type>`, with the type's description as a comment; on a multi-origin type, a comment listing each origin id with its form and name and noting that `where` can split by `origin`, then, under the stub, the sentence saying why `origin` and `origin_number` are left out and a commented `columns:` line naming them and the default projection (less what the stub's `ignore:` drops), which loads uncommented ([`origin-columns.md`](origin-columns.md)); on a zero-row type, a comment saying it has no rows in this emit |
| Each engine kind, in name order, after the types | One **active** state table named for the kind without the contract's engine namespace (`engine__decision` → `name: decision`, `kind: engine__decision`: every engine kind's name is `engine__` plus its name), headed by the kind's registry description; on a zero-row kind, the no-rows comment |
| Each collection — owners in the order above (types, then engine kinds), each owner's collections in registry order | One junction table, **commented out**, its `name` left for the author, the table's description beside it (every collection is engine-written) |
| ≥ 1 kind with an active table and a class-`tracked` property | One `events` stub named `versions`, under its `sources:` a comment naming a source's own `render` (the proposal elects none there: a source takes its kind's table's election), one active source entry per such kind — types, then engine kinds — an engine kind's carrying `item_type: <its table name>`; untracked kinds, collision-commented engine kinds and membership sources as commented-out entries (an engine kind's with its `item_type` line) |
| No such kind | The `events` stub is emitted fully commented out, under a comment noting the emit's auditable history is lifecycle-only; uncommenting opts in |
| Every kind | One `keys` entry per the key-election `init` contract ([`key-election.md`](key-election.md) § `init` proposals) |
| A proposed name equal to an earlier active proposal's | The later one emitted commented-out under a comment naming the collision: an engine kind whose short name equals a type's (its table, and its `versions` source as a commented alternative), or the `versions` stub beside an active table named `versions` |
| Each proposed kind and collection, marked or not | A `render:` on its table entry, in sidecar column order: each of the table's own times (`created_sim_time`, `deactivated_at`, `last_mutation_sim_time`; a junction's `joined_sim_time`, `left_sim_time`) elected `epoch_seconds`; each column marked `time: instant` elected `{instant: epoch_seconds}`; each marked `duration` a commented `{duration: minutes}` line that says how to choose the unit. A `slice_only` column and any other column without a mark get no line |
| The `versions` stub, active or commented | `render: {event_sim_time: epoch_seconds}` |
| Every proposal | One comment under `source:`: epoch time is a starting point and not a recommendation, the other formats by name, and that a table's own time taken out of `render` is a timestamp ([`date-formats.md`](date-formats.md) § What `init` proposes) |
| `slice_only` columns | Never proposed; one `slice-only-column-omitted` notice each |
| An active kind's non-`slice_only` reference property `prop__<p>` whose every target kind (`references`, or a non-empty `references_kinds`) gets no active state table — reachable only when a collision comments an engine kind's table | The kind's state table carries `ignore:` listing `prop__<p>` (plus `ref_kind__<p>` for an any-kind reference), and its active `versions` source carries `ignore:` listing `<p>`, sidecar column order across such properties; each `ignore:` line is preceded, per property, by a comment naming the property, its target kind(s), that their table is proposed commented out, and that the entry is deleted when that table is uncommented. A reference with at least one shipped target is kept (§ Boundaries' restricted extract); commented-out entries get no `ignore:` |

No active name carries the base layer's machinery vocabulary: every active
`tables` entry is named for a type the scenario named or for an engine kind
without its namespace, and the active `versions` events stub keeps its
mode-definitional name. The namespace is contract-defined (`engine_owned` ⇔ an
`engine__` name), so the short name composes nothing from a table name. An
engine kind's `versions` source carries the same name as `item_type`, so the
log's `(item_type, item_id)` dereferences against the table of that name. The
active part, unedited, parses, plans and exports clean on a conformant emit —
the key-election `init` self-gating posture.

**A reference into a commented-out table is ignored.** An unedited proposal
ships no column and no `changes` key referencing a kind it ships no table for.
Every kind's table is active unless a name collides, so the case arises only
there: beside a type named `decision`, `engine__decision`'s table is proposed
commented out, and a `widget` whose `pick` names only `engine__decision` gets (each
`render:` left out here)

```yaml
    - name: widget
      kind: widget
      # pick references engine__decision, whose table is proposed commented out below; delete this entry if you uncomment it
      ignore: [prop__pick]
    # NOTE: name 'decision' collides with an earlier proposal above; rename one before uncommenting
    # - name: decision
    #   kind: engine__decision
...
      - kind: widget
        # pick references engine__decision, whose table is proposed commented out above; delete this entry if you uncomment it
        ignore: [pick]
```

The two entries speak their own declarations' vocabularies (a table's source
column name, an events source's bare property name). An author who renames and
uncomments the decision table deletes both lines and the edge returns.

## Invariants

1. **Declared intent drives output.** Every output table exists because a
   declaration names it; a declared table is emitted even when empty. No table
   layout is inferred from sidecar classification — sidecar facts gate
   declarations, never decide layout.
2. **Every projected column classifies.** Within a state table every records
   column resolves to a records-column taxonomy role; a no-role column is
   `SourceUnclassifiedColumn` at plan time — never a silent pass-through or a
   raw leak into output.
3. **Faithful reshaping.** Every output value traces to a base-layer value or a
   deterministic recoding of one (a cast, a wallclock render, a horizon mask, a
   lag over fold output, a row-number over an order those same values
   determine); the mode fabricates nothing (CLAUDE.md Principle #3). The
   row-number is the one recoding that is a function of a row's *position*
   among the others rather than of its own cells, and it is inside the
   principle because the line the principle draws is invention, not arity: the
   lag also reaches outside the row, and a row-number reaches no further than
   the `ORDER BY` the render computes and emits under. The position is
   published, not manufactured.
   A source export over a corrupted emit surfaces the corrupter's declared
   defects unchanged, never manufacturing new ones.
4. **Wallclock rendering requires a resolved anchor.** Unlike other modes'
   raw-integer fallback, source refuses (`SourceAnchorRequired`) rather than
   emit ns offsets.
5. **Total order over raw sim-time, never rendered timestamps.** Every emitted
   table carries a deterministic `ORDER BY` over raw ns keys and identity, so
   microsecond truncation in wallclock rendering cannot introduce ties. The
   event log sorts by `id` rather than restating its key, which does not weaken
   this: `id` is the row-number *of* that raw-ns order, computed over the raw
   keys and never over the rendered `occurred_at`.
6. **No event is double-logged.** Event-log sources auditing one item space are
   selection-disjoint, so each item feeds exactly one audit stream and no two
   sources contribute rows colliding on the log's order key. The key is total
   *up to permitted duplicates*, not unconditionally: within one source it ties
   exactly where the input permits byte-identical rows — the contract's
   byte-identical membership intervals. A corrupter's repeated records rows do
   not tie: the records arm's key carries the row ordinal (§ The event log).
7. **The log's `id` is total, dense, and tape-anchored.** It is 1-based and
   gapless over a full export; monotone in emitted row order in every export and
   every window, which the outermost `ORDER BY id` mechanizes where the order
   key itself ties; invariant across which window or invocation exported the
   event; and per-row unique by construction, including across the ties in
   invariant 6. Constructed values cannot be falsified by the data, which is
   what makes the declared primary key honest over a corrupted emit.
8. **Over a conformant emit every log column is a function of the order key.**
   Two rows tying the key therefore render identically, so which takes the lower
   `id` cannot change the emitted bytes. This binds any column added to the log
   later: either it is a function of the key, or the key grows to cover it. A
   corrupter's repeated records row, exact or conflicting, keeps it: the row
   ordinal in the key tells the copies apart, each copy's `changes` diffs
   against that copy alone, and exact copies, interchangeable under the
   ordinal, render identically (§ Corrupter composition).
9. **Windowed renders are horizon-honest.** Every window is the full-export
   render over the tape truncated at the cutoff, so every value — `updated_at`
   included, as the recorded trail — is what a producer slice at the cutoff
   would have written. The full export renders the same trail at the tape's
   end, so after the tape drains the warehouse equals the one-shot export by
   construction, on any conformant emit
   (`tests/incremental/test_horizon_acceptance.py`) and on a corrupted bundle, where
   only a window whose cutoff passes `slice_at` reads the tape's-end cells
   (`tests/incremental/test_corrupted_drip.py`).
10. **Determinism.** Same emit + export config + code version → identical output
    (CLAUDE.md § Key Invariants). `init` output is likewise a pure function of
    `(emit, code version)` and always parses and plans clean. Where the log's
    order key ties, determinism rests on invariant 8.
11. **`slice_only` omission is column-projection-only.** Row sets, ordering, and
    window membership are invariant under the policy; omission never suppresses
    an output table ([`slice-only.md`](slice-only.md)).
12. **A `where` selects one row set for the whole tape.** No row's membership in a
    unit narrowed by `where` alone depends on the horizon, the window, or the
    invocation. Over a conformant emit the creation-constant gate
    guarantees it, not evaluation discipline. Every owner- or records-side narrowing
    nonetheless evaluates current records cells, so even over a corrupted emit, where a
    mutated "constant" falsifies current-equals-genesis, selection stays consistent
    across windows and invocations: a corrupter can change *which* rows a
    predicate selects, never make the selection horizon-dependent. A `state` selection
    moves with the horizon by definition, and a table and an audit stream split by it
    agree at every horizon ([`state-selection.md`](state-selection.md)).
13. **Selection is value-blind at plan time.** Every `where` and `state` check — the
    class, castability, domain and disjointness gates —
    reads sidecar declarations and config literals only. The casts included:
    they type config literals by the sidecar's declaration and read no rows.
14. **Selection filters, never transforms.** A `where` or `state` changes which rows
    render; it never changes a rendered value, an ordering
    key, or the log's tape-anchored numbering rule. The parent lookup in
    particular projects nothing.
15. **Referencing columns resolve over declared targets.** The kinds a
    referencing column can name come from the sidecar's reference declarations,
    never from which tables exist or from data; a row naming a kind outside them
    renders its id verbatim under a `VARCHAR` column and `NULL` under a column
    whose plan-fixed type cannot hold it (counted by `reference-unrenderable`), and
    never errors.
16. **Identity joins never multiply rows.** Every relation source joins for
    identity — every translated site's identity relations and the recorded trail —
    is one row per `record_id` on any emit, and a state table's identity and its
    cell-site references read its own row, so every output table's rows are the
    emit's rows.
17. **An elected-key breach is reported, never refused.** The check runs before
    any write, once per invocation per rendered `(kind, surface)`, and its
    notice changes neither the data nor the exit status; nor does
    `reference-unrenderable`.
18. **A corrupted bundle exports best-effort.** On a marked bundle a column the
    config names and the bundle's table lacks is dropped from its site with one
    `column-absent-from-corrupted-bundle` notice per (bundle table, column,
    config site), and the export carries on; on an unmarked bundle the same name
    raises. Kinds, memberships and every identity and election surface are
    strict on every bundle (§ Over a corrupted bundle).
19. **The state table reads the tape's end; the log reads `history`.** At the tape's
    end a state row's values are its records cells and its references its own cells;
    every `update` the log carries is a `history` change, and the log renders every
    one the fold yields, an empty one as `changes = {}`. A conformant emit gives no
    empty `update` and no second `update` of one record at one instant.
20. **Raw values decide the event set.** Entry omission and the `update` diff compare
    raw bundle values before any translation, so the event set and `id` numbering do
    not depend on the key election or on a rendering. A property published under
    `json_keys.keep` compares the kept keys of its raw values.

## Validation Rules

Field shapes are defined by the Pydantic grammar in
[`config/models.py`](../../src/fabulexa_forge/config/models.py); business-rule
message text is owned by
[`exporters/source/plan.py`](../../src/fabulexa_forge/exporters/source/plan.py).
The rules below state *what* is rejected and *when*.

**Parse-time (Pydantic).**

| Validator | Rejects |
|---|---|
| `source_section_required` (`SourceConfig`) | A `mode: source` config declaring no output — no `tables` entry and no `events` block (two-sided with the other modes' sections; there is no bare zero-config dump) |
| `table_shape` (`SourceTableDecl`) · `source_shape` (`SourceEventSourceDecl`) | Anything but exactly one of `kind` / `membership` per declaration; empty `name` / `columns` / `rename` / `only` / `ignore` (a table's or an events source's); non-distinct entries; non-distinct `rename` values; a table's `columns` and `ignore` together; an events source's `only` and `ignore` together; an events source's empty `item_type`; an events source's blank `description`; a `rename`, `where`, `state` or (an events source's) `render` mapping present-but-empty or carrying an empty key (and, for `rename`, an empty value); `state` on a membership declaration. Per-entry `where` and `state` value rules ride `PredicateValue` ([`row-predicates.md`](row-predicates.md)) and are reported at the offending entry's path |
| `events_shape` (`SourceEventsDecl`) | An empty log `name`; an empty `sources` list. The single log is structural — `events` is one optional field, never a list |
| `table_source_exclusive` (`SourceConfig`) | Two `tables` entries sharing one `name` — the cross-declaration check the per-declaration validators cannot see |
| `kind_labels_shape` (`SourceConfig`) | An empty `kind_labels` map; an empty key or value; two kinds mapping to one label |

**Business rules.** Run at plan time against the open emit, before any write;
each raises an `ExportError` subclass surfaced through the CLI's existing error
funnel. `{owner}` in a message is the declaring unit's label: `table '<name>'`
for a `tables` entry, `events source #<n>` (1-based, declaration order) for an
`events` source.

| Rule | Checks | Error |
|---|---|---|
| `SourceTableKindUnknown` | Every declared `kind`, events-source kind and membership owner is a key of `types` or `engine_kinds` | `"{owner}: kind '{kind}' not in this emit"` |
| `SourceWhereColumnUnresolved` | Every `where` key is a records column of the declaring unit's subject kind, by source name, and not an identity or lifecycle column other than `origin` / `origin_number` / `ref_kind__<p>`, or, on a membership unit, an element or member column of its table (§ Row selection). A structural membership column, an element key on a records unit and a bare property name fail here | `"{owner}: where key '{key}' is not a records column of kind '{kind}' that row selection can read"`; for an element or member key the table lacks, `"{owner}: where key '{key}' is not a column of membership table '{table}' that row selection can read"` |
| `StateColumnAsWhereKey` | No `where` key is a lifecycle's state column; checked before the class gate | `"{path}: select the state of lifecycle '{L}' with `state: {{L}: …}`"` |
| `StateLifecycleUnknown` | Every `state` key is a lifecycle the unit's kind runs | The config path, the key, the kind's lifecycles and the close match |
| `SourceWhereNotConstant` | Every `prop__<p>` key's `temporal_class` is `constant`; every `ref_kind__<p>` key's sibling's is | `tracked`: `"{owner}: where key '{key}' is temporal_class: tracked; under a horizon reconstruction its as-of and current values select different rows — row selection requires a constant column"`. `slice_only`: `"{owner}: where key '{key}' is temporal_class: slice_only; its past is unknowable, so row selection cannot read it"`. A `ref_kind__<p>` key's message names its sibling and the sibling's class |
| `PredicateValueUncastable` / `PredicateValueOutsideDomain` / `PredicateSelectsNothing` | Every `where` and `state` element casts to its column's declared type and lies in its declared domain, on every unit; no `not_in` excludes a whole closed domain and `null` ([`selection-spine.md`](selection-spine.md) § The value check). The disjointness gate reuses the typed results | The config path (`source.tables[<name>].where.<key>`, `source.events.sources[<i>].state.<L>`), the element, the domain, its declared values and the close match |
| `SourceTableMembershipUnknown` | Every `membership` reference resolves through the reader's membership locator | `"{owner}: no membership table for ({kind}, {property})"` |
| `SourceColumnUnresolved` | Every `columns` / `ignore` / `rename` key resolves on the table's source surface — the projectable set, `origin`, `origin_number`, `ref_kind__<p>` and a junction's `join_index` included; a state table's identity column by its elected surface's contract name only, the junction owner column by its source name `record_id` whatever surface it carries; every `only` / `ignore` entry names a property (element field) of its source; an events source's `rename` or `render` key names an audited property (element field) of its source, surviving `only` / `ignore` narrowing; a state table's `ignore` entry names a column of the default set (`origin` / `origin_number` are refused there) | `"{owner}: '{entry}' not a column of its source"` (the unrendered-surface and narrowed-away-rename-key cases name the election / `only`-or-`ignore` entry); a table `ignore` entry outside the default set: `"table '{name}': '{entry}' is not among this table's default columns; ignore removes default columns"` |
| `SourceColumnNotAddressable` | No `columns` / `ignore` / `rename` entry names `fork_path` / `ref_index__*`, or `record_index` other than as the table's elected surface; no `columns` or `ignore` entry names the table's elected surface (identity is election-governed) or a junction's owner column `record_id` — a non-elected, unrendered surface name (`record_id` under a `presentation_id` election) is `SourceColumnUnresolved` instead | `"table '{name}': '{column}' is not addressable here"`, naming why |
| `SourceEventSourceOverlap` | Two `events.sources` auditing one item space — records sources of one kind, or membership sources of one `(kind, property)` — are disjoint by the form rule on a common `where` column or, records sources, a common `state` lifecycle (§ The event log — selection-aware disjointness). A source a marked bundle's absent column empties overlaps none | `"events: sources #{i} and #{j} overlap on population '{kind}'; selections do not establish disjointness: no common `where` column and no common `state` lifecycle carries disjoint entries"` |
| `SourceKindLabelUnknown` | Every `kind_labels` key is a kind of the emit — a type or an engine kind | `"kind_labels: kind '{kind}' not in this emit"` |
| `SourceKindLabelCollision` | After labeling, kind → rendered name is injective over the emit's whole kind universe (a label equals no other kind's label and no unlabeled kind's own name) | `"kind_labels: label '{label}' collides with kind '{kind}'"` |
| `SourceItemTypeCollision` | Resolved item-types are pairwise distinct across sources, except that sources auditing one item space may share one — records sources of one kind, and membership sources of one `(kind, property)`; and no resolved item-type equals the rendered name of another kind (of any kind, for a membership source) — ranged over the emit's whole kind universe (§ Domain vocabulary) | `"events: sources #{m} and #{n} resolve one item_type '{item_type}' over two audited item spaces"`; the rendered-name clause: `"events source #{n}: item_type '{item_type}' collides with kind '{kind}'"` |
| `SourceSliceOnlyRead` | No table `columns` / `ignore` / `rename` or events-source `only` / `ignore` entry names a `slice_only` column or the `ref_kind__<p>` beside one. `where` keys are outside this rule's population — `SourceWhereNotConstant` refuses them, with the message the selection surface needs | Names the entry, the column, and the omission reason; a kind column's message names both columns |
| `SourceUnclassifiedColumn` | Every projected records column classifies to a taxonomy role ([`reader.md`](reader.md) § The records-column taxonomy) | Names the table and column |
| `SourceAnchorRequired` | An `EffectiveAnchor` resolved | `"source export renders wallclock timestamps and requires a resolved anchor: the emit declares no runtime block; supply rebase.base_date/timezone or --base-date/--timezone"` |
| `RenderKeyResolves` | A declared-table `render` key resolves in its value form's domain: the bare shorthand names an instant-carrying structural column of the table's category (reader-sourced); the typed forms name payload columns of the table's kind (`elem__<f>` element columns on a junction; the member pair columns are outside the domain); the event log's key domain is mode-definitional (`event_sim_time` only); an events source's `render` takes the typed forms only, on a payload property — never a reference (its entries render the target's elected key) or `join_index`. A key must also name a column the render emits ([`temporal-elections.md`](temporal-elections.md); [`value-rendering-elections.md`](value-rendering-elections.md)) | Per-form message shapes, e.g. `"render key '{column}' on '{table}': not an instant-carrying structural column of this table"` |
| `DateParseSourceColumn` | A declared `{date_parse: …}` source is a declared VARCHAR payload column, read from the sidecar type directly, not `slice_only`, and on a state table not a reference, whose cells are keys ([`temporal-elections.md`](temporal-elections.md)) | `"date_parse column '{column}' on '{table}': source must be an existing VARCHAR column (got {type})"` |
| `DecimalSourceIsDouble` / `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar` | Each typed value election's source column carries its admitted declared type — DOUBLE / BIGINT / VARCHAR respectively, and for `json_keys` is not a reference; an events source's entries included (named `events source #<n>` in the message) ([`value-rendering-elections.md`](value-rendering-elections.md) § Validation Rules) | Per rule, e.g. `"render key '{column}' on '{table}': decimal rendering requires a DOUBLE source (got {type})"` |
| `DurationSourceIsInteger` / `BoolParseSourceIsVarchar` | A `duration`'s source column is declared an integer type, a `bool_parse`'s VARCHAR, and neither is a reference; an events source's entries included ([`value-rendering-elections.md`](value-rendering-elections.md) § Validation Rules) | Per rule, e.g. `"render key '{column}' on '{table}': duration rendering requires an integer payload column of nanoseconds (got {type})"` |
| `DurationNotWhole` / `BoolTextUnmatched`; `duration-not-whole` / `bool-text-unmatched` (notices) | Every value shown is a whole number of the unit, or one of the two texts: raised by the write on an unmarked bundle; on a marked one `NULL` in the table column and one notice per column with the count, after the `history-value-uncastable` ones and before any data ([`value-rendering-elections.md`](value-rendering-elections.md) § Inexact and unmatched values) | `"column '{column}' on '{table}': value {ns} ns is not a whole number of {unit}"`; `"column '{column}' on '{table}': value '{text}' is neither '{true}' nor '{false}'"` |
| `ElectionKindConflict` | Across the declared tables of one kind that emit a property the event log renders and the events sources of the kind that elect it in their own `render`, every party declares the identical render election (`json_keys.keep` compared as a set) — a silent emitting table counts as differing, a silent source does not (§ The event log — one rendering per property) ([`value-rendering-elections.md`](value-rendering-elections.md) § Event-log and after-image reach) | `"property '{column}' of kind '{kind}': '{a}' and '{b}' declare conflicting render elections"` (silent-table variant names the electing and silent tables) |
| `SourceNameCollision` | Output table names (the event log's included) and per-table column names unique after defaults + renames, upper and lower case being the same, `<p>_kind` included; within one events source, resolved `changes` keys are distinct after renames (a membership pair's expanded `_kind` / `_id` names and an any-kind pair's `<p>_kind` included; a records source's surface includes the fixed deactivation changeset keys `active` / `deactivated_at` — § The event log) | `"output name collision: '{a}', '{b}'; give one of them another name"`, for columns `"output name collision in table '{table}': '{a}', '{b}'; resolve via rename"`, each with the reason where only the case differs; the `changes`-key case: `"{owner}: changes key collision: {keys}; resolve via rename"` |
| Reserved-name check (`exporters/reserved_names.py`, raised as `ExportError`) | No output table name collides with bookkeeping names / suffixes; no output column named `last_mutation_sim_time` (§ Presentation-name posture) — checked at plan build over all output names, so a full export and a later `--next` on the same target agree | — |
| `ElectionKindUnknown` / `ElectionPresentationUndeclared` | Resolved once per export, before the plan: every `keys` entry names a records kind, and a `presentation_id` election names a kind carrying a `presentation_keys` claim (§ Identity and key election) | Per [`key-election.md`](key-election.md) |
| `reference-unrenderable` (notice) | A typed reference column — state, junction owner or member, a membership source's `item_id` — renders `NULL` for an id no step of the translated order resolves; one notice per (table, column) with the count, per compile, after the elected-key check and before any data; `changes` never draws it (§ Identity and key election) | Through the [notice channel](notices.md): the table, column, count, surface, target kinds and the remedy; never changes output or exit status |
| `InstantFormatMissing` | Every published or audited property the sidecar marks an instant renders through some election (§ The event log — an instant without a format is refused); one refusal over every table and the log | `"<n> dates have no format, and would ship as bare counts of nanoseconds. Name one of …"`, then a line per property: its tables and columns, or the log, and the `render` entry to add |
| `instant-written-as-nanoseconds` (notice) | On an emit without the `time` mark, an audited `lifecycle_entered` property renders through some election; one notice per (source, property), at plan time | Through the [notice channel](notices.md): the log, the source and the kind; the property and the `render` entry to add |
| `elected-key-duplicate` (notice) | Before any write, every rendered `(kind, non-record_id surface)` identity relation is a bijection on `record_id` with no `NULL` value (§ Identity and key election); a failure is reported, never refused | Through the [notice channel](notices.md): the kind, the surface, the four counts, the rendering tables and columns |
| `json-key-unseen` (notice) | Each key a table's `json_keys` election names is in some value of its column in the whole emit; one notice per (table, column, key) that is not, over the selected tables, after the compile and before any data, whatever the window. The log adds one per election no declared table makes — a source's own `render` — named for the log; an election a table makes is that table's notice alone | [`json-keys.md`](json-keys.md) § A named key no value has |
| `column-absent-from-corrupted-bundle` (notice, marked bundle only) | A `columns`, `ignore`, `rename`, `descriptions`, `render`, `where` or `state` name of a table, or an `only`, `ignore`, `rename`, `render`, `where` or `state` name of an events source, that the bundle's table lacks; on a marked bundle the name is dropped with its site's result (§ Over a corrupted bundle) in place of the resolution error an unmarked bundle raises for it (`SourceColumnUnresolved` for a `columns`, `ignore` or `rename` name); a table `ignore` name's result is "omitted from the output", like `columns` | Through the [notice channel](notices.md): the bundle table, the column, the site label and the result |
| `TemporalClassUnavailableError` (reader-owned; see [`reader.md`](reader.md)) | Every consulted flagged column declares an in-enum `temporal_class` — audited-set resolution and the row-selection gate alike — a C13 breach surfaced on the consuming path | `"… declares history_tracked but no temporal_class; the emit is non-conformant (C13). Run \`fabulexa-forge validate\`."` |
| Single-branch guard (`derivations/guard.py`, cross-mode) | Exactly one branch | — |

`declare_keys` (`SourceConfig`, optional boolean, default false) is the opt-in
key-declaration capability: state tables declare the identity-column primary key
plus `presentation_id` uniqueness where the kind's `presentation_keys` claim
carries a `unique_within`; the event log declares `PRIMARY KEY (id)`; junction tables
declare nothing. Resolution rules,
writer semantics, CSV posture, and incremental gating are owned by
[`declared-keys.md`](declared-keys.md).

## Rationale

- **The author declares layout; the sidecar gates it.** The sidecar's type
  registry gives each kind a role (`dimension` / `fact`) — an analytical
  classification, not app-database vocabulary. Classifying output layout from it
  outsources this package's entire job (defining output shape) to the
  producer's declarations, and leaves the author no lever: no way to split a
  kind or choose which tables exist.
  The declared-table grammar puts the lever in the config; sidecar facts answer
  only "may this declaration resolve?".
- **The partition line is author-declared.** A kind can carry a property that
  partitions its rows — an interleaved table whose rows belong to different
  subsystems with different lifecycles and different consumers — and a mode whose thesis is output-that-looks-like-a-real-system
  cannot call that shape someone else's problem. Realism decides: the split must
  be expressible, and the author, who knows which constant properties partition
  a kind, is the one who draws it. What that costs is bounded by
  what the sidecar keeps: layout is author-declared, the sidecar's
  contribution is a gate (the constant class) and never a decision, and `init`
  proposes no `where`, so the mode never manufactures a value-drawn split. The
  line is determinism — propose from declared structure, never from observed
  values. Nothing forces a split either, so the analytical anti-pattern
  (table-per-enum-value over a genuine enum axis) requires an author to spell it
  out deliberately, the same trust the mode already extends over table naming
  and `columns` selection.
- **The gate is on the column's class, not on the horizon.** A predicate on a
  `tracked` property is ambiguous under horizon reconstruction — the
  as-of-the-horizon value and the current records value select different row
  sets. Restricting records-side `where` keys to creation-constant
  columns makes the question unposable rather than picking an answer, and it
  is what makes a `where`'s row set one set for the tape (invariant 12). A
  lifecycle's state is the one changing value with a declared answer, so it has a
  selector of its own ([`state-selection.md`](state-selection.md) § Rationale).
- **Selection splits the estate, not just the table.** State tables, junctions,
  and events sources all take selection because splitting one without the others
  leaves an undivided surface covering both halves — an association table whose
  owner column points into a different table row by row, or one audit stream
  spanning two concepts — the exact incoherence row selection exists to remove.
  A membership unit reads its owner through the lookup because its rows carry no owner
  attributes, and its own element and member columns directly; a split spells its
  selection on every declaring unit.
- **A value outside its declared domain is refused; an undeclared domain is not
  invented.** Whether a value is checkable is a producer choice: `enum_domains` covers a
  property only where the scenario declared it closed-domain, and a property that
  partitions a kind's rows often declares none. A typo there still empties the unit at exit 0, and the net for it is the run-and-profile authoring
  workflow. That is no reason to let a typo on a declared column ship an empty table
  too.
- **The log publishes its order in a column.** A relation has no inherent row
  order, so an order expressed only as physical row order is lost the moment a
  consumer loads the export and re-`SELECT`s it. None of the rendered values
  recovers it: `occurred_at` is a wallclock `TIMESTAMP` whose microsecond
  precision collides distinct nanosecond events, and `event` is a word, not an
  ordinal — a coincident payload update and deactivation are two `update`
  rows `(occurred_at, event)` cannot separate at all. The before-images do
  not supply it either: a record's coincident payload update and deactivation
  are two `update` rows at one instant whose changesets share no key, and
  membership events carry no chained before-image to deduce from at all. A
  consumer replaying the log to reconstruct state would get wrong answers with
  nothing in the data to signal it. `id` is the ActiveRecord audit-log idiom:
  `paper_trail`, `audited`, and Django's `auditlog` all key their polymorphic
  versions table by an auto-incrementing `id`, and this log matches that table
  column-for-column — `id` is the key every one of them orders by.
- **The outermost sort is `ORDER BY id`, not a restatement of the key.** The two
  agree wherever the key is injective, and the key is not injective everywhere
  (invariant 6). For a tied pair, a sort restating the key is free to emit `n+1`
  ahead of `n` — falsifying monotonicity, and costing byte-stability even over a
  conformant emit, since two rows identical in all five non-ordinal columns
  still emit as two distinct byte sequences depending on which the sort put
  first. Sorting by the ordinal removes the freedom, because the ordinal is
  total where the key is not.
- **Things get tables; events get the log.** A real application's schema
  contains thing tables and an audit log — not per-kind wide CDC dumps. A
  per-kind CDC table is an *extraction* artifact: what a CDC tool produces
  *from* an app database. That archetype is streaming's charter; an author
  wanting CDC-shaped output uses `stream`, not `export --mode source`.
- **`init`-then-zero-edits is the bar, not zero-config.** An implicit layout
  *is* config — invisible and uneditable. A proposal engine makes the layout
  visible in the author's file where they see, edit, and own it, and a config
  declaring no output is an error precisely because no implicit layout remains
  to fall back to.
- **Same-kind-only tabular combination.** Column shape forces it: thing-rows of
  different kinds share no column set. The event log spans kinds legally because
  its columns are event-shaped and `item_type`-qualified — a delivery lane, not
  a population table.
- **The audited set keys on the class, not the `history_tracked` bit.**
  `constant` means current equals genesis, so an untracked constant's current
  value is temporally honest in every after-image; selecting by the bit would
  silently drop untracked constants from `create` (and membership `destroy`)
  changesets.
- **The author names the concepts.** A kind is the engine's grouping; the
  concept a consumer recognizes may be the whole kind or one `where`-split of
  it. That is why the per-source `item_type` override is the primary naming
  surface (each split names its own concept), and why `kind_labels` is a
  convenience for the one-concept kind and for the structurally kind-valued
  surfaces.
- **A naming surface, not a derivation.** Resolving `item_type` from the
  declared state table for the same kind is not viable: a kind split by
  `where` maps to several tables, a kind may be audited without any
  declared table, and coupling the log's vocabulary to table declarations
  would make it change silently when tables do. Item-type stays
  sidecar-derived, independent of which thing-tables are declared, by
  default; what an author gains is the ability to *declare* the vocabulary
  explicitly, matching the mode's own thesis (declared intent drives
  output). Deriving a label from table names remains the author's own read
  while writing `kind_labels`.
- **Mode-level `kind_labels` plus per-source override, not per-source
  only.** Kind names surface where no per-source declaration exists
  (junction member kinds), and one kind can appear as a value across many
  sources and tables — a single map keeps the kind-level vocabulary
  consistent by construction. The per-source `item_type` stays the
  first-class naming over it; the rendered-name collision clause is what
  keeps the two layers from contradicting each other — no layer outranks
  another, one rendered name identifies one kind.
- **Identity fall-through, not strictness, at render time.** Plan-time
  validation runs against the sidecar; render-time values may be corrupted
  by design (the dirty source dump, § Corrupter composition). A total
  mapping preserves declared defects and keeps the render infallible.
- **Every fold update renders, an empty one as `changes = {}`.** The fold's change
  scope is the audited set, so a change to an unaudited property is no event of the
  log and nothing about it leaks; and on a conformant emit consecutive `history`
  values differ, so no `update` the fold yields is empty. An empty one therefore
  exists only where the bundle repeats a write — an exact duplicate tick, or a
  `drop_events` that brings two equal values together — and suppressing it would hide
  exactly that defect. Rendering `[v, v]` for the written property instead would
  need a per-property "written here" flag carried through the window carry, widening
  the stage that already dominates a source export's peak. Lifecycle events are
  information in themselves — a `create` emits even with an empty changeset, and the
  deactivation update always carries the soft-delete pair.
- **A source elects only beside agreement, and a silent source defers.** A log
  exported without its kind's tables had no way to read as they would; the source
  is the declaration the log has, so it carries the election. The alternatives
  lost: a source election overriding the tables' would let one value read two ways
  in one export with no word said; refusing any source election where a table of the
  kind exists would make an author repeat an election on the source the tables
  already make; treating a silent source as "raw" would make every existing config
  whose tables elect refuse. Silence on a table already means "raw" — that table
  shows the raw value — while a silent source shows nothing of its own, so it
  defers. Revisit if a log must deliberately read differently from its tables.
- **The notice reads the sidecar, never the value.** An instant and a length of
  time are both BIGINT `unit: ns`; guessing from the unit would tell an author to
  read a length of time as a date, and a notice that cannot be silenced by a right
  config trains authors to ignore notices. So the notice fires where the sidecar
  says "instant" (`time`, or a lifecycle's `prop__entered__<L>`).
- **A length of time left raw draws no notice.** Its nanoseconds are a true, usable
  number, which a date read as `2881500000000000` is not, and `duration` is exact:
  where no unit fits every value (nhs's `acquired_delay`), no config could silence the
  notice. The export's README says that the column is a length, and `init` offers the
  election.
- **The audit log renders `history` alone.** A reconciliation event at the tape's end
  would put a write in the audit trail that the application never made; a real audit
  log does not see an out-of-band write to the table, and its replay disagreeing with
  the state table is what a student hunting a nulled or mutated tracked cell finds.
  Streaming, tier-1 playback and SCD-2 dimensions, whose consumers materialize state
  from changes, close with the reconciliation instead
  ([`defect-visibility.md`](defect-visibility.md) § The four rules).
- **A tie is several `update` rows, not one.** Folding a collided instant into one
  row resolves the tie to one value and loses the other state from the log; one row
  per tied state, in a fixed tie order with the as-of winner last, keeps every
  written state and ends on the value every snapshot at that instant shows.
- **End-of-life is an update, not a destroy.** One database tells one
  lifecycle story. The state render presents soft deletion — deactivated rows
  persist with `active = false` / `deactivated_at` set — so the log records
  what the application it imitates actually wrote: an UPDATE to the
  soft-delete pair. A `destroy` beside a persisting row is two contradictory
  stories in one export (the audit trail claiming a hard delete the state
  tables refute), and a completed journey "destroyed" is itself a domain tell
  — real systems do not destroy flown flights. The ActiveRecord idiom the log
  matches agrees: under `paranoia` / `discard`-style soft deletion,
  `paper_trail` records an update version over `deleted_at`; a destroy
  version marks a real SQL `DELETE`, which the source shape never performs on
  a record. `destroy` stays for the one thing the shape actually drops — a
  membership leaving its collection ends the association itself, and the
  junction's closed interval is interval-grain history *of* that ended
  association, not a soft-deleted current row, so no second story is told.
  The changeset carries exactly the pair deactivation writes (payload values
  survive a soft delete unchanged — nulling them is the hard-delete story
  again), under the state render's own output names, fixed rather than
  renameable: one surface, one vocabulary, and a collision with an audited
  property is loud at plan time. The streaming exporter deliberately keeps
  `op: d`: CDC-extraction vocabulary is *its* published archetype (§ Things
  get tables; events get the log), not the app's own audit idiom.
- **The anchor is required, not defaulted.** An operational dump has no natural
  "no timestamp" representation; silently emitting raw ns integers would be a
  fallback masking a missing anchor as valid output.
- **A window is a slice, not a filter.** Selecting rows out of the full export
  by a per-render window key forced a windowed state shape without
  `updated_at` (not reconstructible from the slice), a horizon-masked junction
  `left_at`, and a refusal for any declaration naming the omitted column.
  Rendering the unchanged full export over the truncated tape makes every
  value honest at the cutoff by construction — `updated_at` as the recorded
  trail ([`playback.md`](playback.md) § The recorded trail) — and leaves no
  windowed shape to validate against.
- **The corrupter-composition guarantee is by construction, never
  special-cased.** No corrupter-aware branch exists in the renders; the
  guarantee that a dirty emit yields a dirty dump follows from the mode reading
  only sidecar-declared structure, and is verified by a dedicated integration
  test rather than asserted by inspection. The marker is read only where a
  config name fails to resolve, and decides only whether that name raises or is
  dropped with a notice (§ Over a corrupted bundle).
- **An absent column is omitted, never filled.** Exporting a column the bundle
  lacks as all-`NULL` would claim "unknown" for values the bundle carries under
  another name or not at all; omission with a notice shows the wart. Refilling
  a tracked column from its orphaned `history` rows would hide the very defect
  the corrupter injected. Why the marker, and not `defects.json`, `validate` or
  a flag, decides is [`corrupters.md`](corrupters.md) § The marked bundle's.
- **Declared targets, one type rule.** A referencing column's kinds are the
  sidecar's declaration (`references`, `references_kinds`, a member field's
  `member__<f>__kind` `references_kinds`), so a member field of one kind gets that
  kind's surface type rather than a forced `VARCHAR`, and the any-kind records
  reference reuses the junction's per-row mechanism instead of a second one.
  "Every kind with a records table" would make a column's type depend on which
  tables exist in an emit rather than on what the scenario declares.
- **An any-kind reference ships its kind by default.** The id alone is
  ambiguous across kinds, so `<p>_kind` is in the default set beside `<p>`; the
  pair follows the polymorphic-association idiom the junction member pair
  already uses.
- **`origin` and `origin_number` are opt-in.** Identity columns are never
  auto-projected by a publishing layer that states what it publishes
  ([`key-election.md`](key-election.md) § Identity publication), they can give away
  a planted cause ([`origin-columns.md`](origin-columns.md)), and on a one-origin type `origin` is the same value on every
  row. `init` writes a multi-origin type's `columns:` line naming them commented,
  never active.
- **Engine-written columns are payload under their property names.** `state__<L>`,
  `run__<L>`, `entered__<L>`, capacity, booking and parent-link columns project as
  `<p>`, audit by their class and render by their declared type; an author name
  contains no `__`, so they never collide with one. `entered__<L>` is an instant
  but is a raw `BIGINT` unless the author elects `{instant: …}`; its default
  class is `slice_only`, so it is usually omitted with a notice.
- **`where` keys are source column names everywhere.** A bare key on an events
  source cannot tell an author property named `origin` from the `origin` column;
  the source name can, and one spelling on every unit removes the membership
  unit's owner-versus-element ambiguity. `only` / `ignore` / events `rename` keep
  bare property names because they address the changeset vocabulary, not the
  records spine.
- **One value check.** Source cannot import dimensional, and a second resolver would
  drift, so the declared domains and the check over them live in the shared
  selection-spine module and every mode reads them.
- **The trail, not the physical value, for `updated_at`.** The physical value
  exceeds the trail only through writes `history` does not record, which at the
  supported format are writes to `slice_only` columns source never shows. The
  trail is the high-water mark over everything the export can show, and it makes
  the drained warehouse equal the full export by construction rather than by a
  producer condition the reference producer does not hold (`entered__<L>` is
  untracked yet advances `last_mutation_sim_time`). One resident computes it for
  the truncated tape and for source.
- **An elected-key breach is a notice, not a refusal.** Election makes the
  surface the output's join identity, so the author must be told when a corrupted
  emit breaks it. But `corrupt → source` is a teaching pipeline whose dirty dump
  lands a corrupter's defects on purpose with `defects.json` as the answer key;
  refusing would take that dump away whenever a defect reaches an elected key.
  Base, dimensional and streaming keep `ElectedKeyDuplicate`: their outputs make
  no such promise.
- **One count, two outcomes.** `elected_key_counts` is the one aggregate behind
  both the refusal (`check_elected_key_unique`) and source's notice. Catching the
  error and parsing its message would couple source to wording; a second
  aggregate would let the two checks drift. It counts the kind's identity relation
  rather than each joined translation wrapper, which would check one relation
  several times under different SQL.
- **The check covers what the invocation writes.** The notice names output tables,
  and a playback or `--tables` invocation writes only its selected units, so the
  check ranges over those; running it after every horizon compile keeps "after
  the plan's notices, before any data" true for the two-horizon windowed compile.
  The event log is named by its two columns, not each `changes` key, which would
  restate the audited set the author already wrote.
- **Identity joins are one row per record.** A lookup built over the records
  spine has one row per records row, so one extra copy of a referenced record
  multiplies every row that references it; a state-table identity joined to the
  lookup multiplies the table itself when the copies' keys differ. Grouping the
  lookup by `record_id` with the least key, and reading a state table's identity
  from its own row, keeps every table at the emit's rows. The least key is a value
  the emit carries, so nothing is fabricated, and on a conformant emit the output
  is the joined value exactly.
- **A state table's reference is its own cell.** At the tape's end the row's
  `ref_index__<p>` cell is the bundle's statement of the edge, equal to the
  translation on a conformant emit (C17). Translating there would blank an orphaned
  reference that the cell holds as a real key, and would hide an edge whose two
  encodings a corrupt run made disagree. Junction, log and horizon sites have no
  tape's-end cell of their own, so they translate, and the orphan key the corrupt run
  recorded keeps them on the same integer the cell carries.
- **`changes` is text, so an unresolved id renders verbatim.** Step 4 of the
  translated order applies to any `VARCHAR` carrier; the log's `changes` values are
  codec text, so an orphan no corrupt run recorded keeps its id there rather than
  becoming `null`, and the notice is reserved for typed columns that cannot hold it.
- **An audit entry is a change.** `[null, null]` records nothing — the
  ActiveRecord audit idiom omits unset attributes from a create — and at the
  supported format every never-started lifecycle and every `NULL` engine column
  would put one in every create.
- **Empty kinds keep their tables; never-started lifecycles are faithful.** The
  table set is fixed by the scenario in every emit and slice, and an incremental
  run must not grow a table mid-run, so a zero-row kind's declared table is
  emitted empty. A `NULL` state is the contract's value for a lifecycle not yet
  started; a unit that should leave such records out says so (`state: {<L>: {not_in: [null]}}`),
  and the audit-entry rule keeps the value out of changesets.
- **`init` proposes every engine kind's table active, unlike dimensional's.** A
  first extract of a world without its decision log, bookings, queues and
  waiters hides the very behaviour a student looks for, and streaming already
  streams every engine kind. Source's table needs only a name, and the kind
  without its contract-defined `engine__` namespace reads like the type tables
  beside it; dimensional's stubs need a `dim_` / `fact_` role name and a grain
  per kind, so `init --mode dimensional` keeps engine kinds commented. The
  selection is every engine kind, not a named list (kind names in
  domain-agnostic code) and not the registry `role` (which says warehouse
  shape, not whether an app database holds the table). The verbatim kind name
  would teach the base layer's vocabulary, not the domain. Engine-written
  collections stay commented junction stubs with the name left to the author:
  whether an extract wants a decision's bindings or a type's roles is the
  author's call.
- **A table's `ignore` speaks source column names and excludes `columns`.**
  Bare property names (the events-source vocabulary) cannot name the structural
  columns an author drops most (`deactivated_at`, `presentation_id`,
  `ref_kind__<p>`, a junction's `join_index`), and would give one table
  declaration two vocabularies beside `columns`, `rename`, `where`,
  `descriptions` and `render`. Together, `columns` and `ignore` state one set two
  ways and invite a contradiction, so they are refused together, as an events
  source's `only` and `ignore` are.
- **An `ignore` name that changes nothing is refused.** An unknown name, or a
  real column outside the default set (`origin`, `origin_number`), is
  `SourceColumnUnresolved` at plan time, matching `columns` and an events
  source's `ignore`: a misspelt or stale name fails before a row is written
  instead of shipping the column it meant to drop, and an entry that removes
  nothing would teach the author it did something. On a marked bundle the
  absent-column notice posture applies (§ Over a corrupted bundle).
- **`ignore` applies to junction tables too.** It is one field on the one
  declaration model with the rules `columns` already has there; a state-only
  field would need an extra validator and an asymmetry `columns` does not have.
- **`init` ignores an unshipped reference on the table and on its event-log
  source.** Every kind's table is active, so a reference into a commented-out
  kind arises only when a name collision comments an engine kind's table; the
  mechanism stays for that case, since without it the proposal would ship a
  reference into a table it comments out. A `tracked` such reference reaches
  the unedited `versions` log's `changes` as well as the state table; ignoring
  only the table column would leave half the edge. Each entry uses its
  declaration's vocabulary, so the two adjacent lines show the author the
  difference. A reference with a shipped target stays (the restricted extract,
  § Boundaries).

## Forward constraints

- **The widest source's arm sets a source export's peak.** Each events source's
  arm — its fold, the previous-after-image `LAG` and the `changes` JSON assembly —
  runs as a statement of its own, staged before the log is numbered (§ Ordering and
  determinism), so the peak is that of the widest one. Any performance work on
  source starts there, on measured evidence. Retirement trigger: a measured
  source-memory design.

## Boundaries

- **No warehouse features.** Source's feature-admission profile excludes
  `lookup`, FK pathfind, and SCD windows — a well-architected app is
  consistently normalized; denormalizing enrichment is dimensional's charter.
- **No CDC render.** Per-kind wide CDC output is streaming's charter — the same
  row-state-events fold, replayed as a live event feed. Source owns the
  app-database shape a CDC tool extracts *from*.
- **Omission is the exclusion mechanism.** There is no `exclude` block:
  a kind not named in any declaration is not exported, and references to it
  remain ordinary columns — a restricted extract by declaration, not
  configuration.
- **References are not closed over declared tables.** A source reference column
  names a kind, not a table: a kind split across tables by `where` has no one
  destination to close over, and an undeclared kind has none at all. The column
  carries the target record's identity whether or not a declared table holds that
  record — every value is a records value of the emit, so the reshape creates no
  dangling reference. Closure belongs to a declared foreign key to a named table,
  which is dimensional's grammar ([`dimensional.md`](dimensional.md)), not
  source's.
- **Normalized-export posture over denormalized payload is the author's
  omission.** A producer may retain a parent value on a child kind by
  necessity; which payload columns are "really" denormalized is not forge's to
  decide (Principle #7) — dropping one is an author `columns` selection, never
  a mode default.
- **No EAV / long-form history passthrough.** The emit's `history` table
  already is that shape; a passthrough toggle would reproduce the input
  verbatim rather than teach a reshape. The event log is the app-idiom
  presentation of history, not a passthrough.
- **No point-in-time slice export.** A `slice_at`-style horizon is base mode's
  contract ([`base.md`](base.md)); source's only horizons are incremental
  window horizons.
- **Single-branch, like every mode.** Source uses the derivations layer's
  single-branch guard; branch-aware export is parked pending a contract
  extension (see [`README.md`](README.md) § Staged roadmap).
- **CSV + DuckDB only.** No Parquet — the cross-mode writer boundary
  (see [`writers.md`](writers.md)).
- **No value mapping for property values or any payload cell.** Domain vocabulary (§ Domain vocabulary) covers kind
  names and `changes` keys only; a general value-map surface is
  dimensional's `derived` territory, outside source's fidelity posture.
- **Not the streaming vocabulary.** Source's `kind_labels` reaches source exports only. A stream
  config declares its own `kind_labels`, `kind_label` and `envelope`
  ([`streaming.md`](streaming.md) § Kind vocabulary).
- **No `init` proposal for labels.** `init` proposes engine-verbatim table
  names, under which every label is the identity mapping — there is nothing
  to propose until an author renames, and the author who renames owns the
  labels.
- **No per-table label scoping.** `kind_labels` is one vocabulary per
  export, not per declared table.
- **No generic selection on a changing column.** A `where` key on a `tracked`
  or `slice_only` property is refused, not resolved to a horizon; a lifecycle's state is
  selected through `state`, and nothing else that changes is (§ Row selection).
- **No `state` on a junction.** A junction cannot select by its owner's current state;
  it splits by element or member column, or by a constant column of the owner.
- **No owner-attribute projection into junction rows.** The parent lookup is a
  selection read; junction columns are exactly the membership surface. Merging
  a split kind's memberships into one polymorphic junction enriched with an
  owner-type column is a different shape, and splitting is expressible instead.

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | The rule for a column of any declared type: the cast, an unreadable `history` value, and the zone a zoned value prints in |
| [`reader.md`](reader.md) | The records-column taxonomy the state render classifies through; the `temporal_class` accessor the audited set resolves through |
| [`bundle.md`](bundle.md) | The column temporal classes and the genesis guarantee behind the audited set's temporal honesty |
| [`derivations.md`](derivations.md) | The row-state-events and membership-events folds the event log composes, and the truncated tape the windowed compile runs over |
| [`dimensional.md`](dimensional.md) | The contrasting mode — reconstructed star schema vs. source's app-database shape; both compile to the mode-neutral `QuerySpec` |
| [`defect-visibility.md`](defect-visibility.md) | Where each declared defect of a corrupted bundle shows in source — state table, event log, junction — and the scope limits (an audit log records writes, not table state) |
| [`streaming.md`](streaming.md) | The owner of the CDC extraction archetype — the same folds, replayed as a live event feed instead of landed as an app schema |
| [`incremental.md`](incremental.md) | The cross-mode window/cursor/fingerprint driver source's windowed compile plugs into |
| [`playback.md`](playback.md) | The seam whose tier-2 `state` compiles this mode over a truncated tape via the post-compile relation rewrite; the presentation-name posture's companion |
| [`anchor.md`](anchor.md) | The effective-anchor resolution source requires — its first mandatory consumer |
| [`corrupters.md`](corrupters.md) | The corrupt → source composition — a source export over a corrupted emit surfaces declared defects unchanged; the marked bundle (§ The marked bundle) the best-effort rule reads |
| [`notices.md`](notices.md) | The notice channel, and the `column-absent-from-corrupted-bundle`, `slice-only-column-omitted`, `elected-key-duplicate`, `reference-unrenderable` and `json-key-unseen` codes source emits |
| [`writers.md`](writers.md) | The CSV / DuckDB adapters source shares with every mode |
| [`declared-keys.md`](declared-keys.md) | The opt-in `declare_keys` capability — per-render declared primary-key / uniqueness constraints |
| [`key-election.md`](key-election.md) | The cross-mode key-election surface — elected identity and edge rendering, and the election gates source's export runs |
| [`references.md`](references.md) | Where each reference column, a junction's two sides and the change log's `item_id` point, as the README and the manifest state it |
| [`temporal-elections.md`](temporal-elections.md) | The cross-mode temporal election vocabulary the unified `render` map's temporal spellings render through |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The unified `render` map's grammar, the typed value elections (`instant` / `decimal` / `duration` / `bool_parse` / `json_keys`), and the event-log election-reach rule |
| [`json-keys.md`](json-keys.md) | What a JSON column published by key shows in a table and the log, and why a write to a left-out key is no `update` |
| [`slice-only.md`](slice-only.md) | The export-wide `slice_only` policy source's omit-with-notice, `SourceSliceOnlyRead` refusal, and row-selection class gate instantiate |
| [`row-predicates.md`](row-predicates.md) | The predicate value grammar, the side each `where` key reads, and the rendering authority |
| [`state-selection.md`](state-selection.md) | What `state` selects on a state table and an events source, and why the two agree |
| [`selection-spine.md`](selection-spine.md) | The value check, the form rule behind the events-source gate, and the owner lookup |
| [`config-docstrings.md`](config-docstrings.md) | The docstring convention the `SourceConfig` family follows |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Source-mode feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
