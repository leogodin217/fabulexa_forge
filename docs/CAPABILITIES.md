# Capabilities

**Purpose:** What the export package's exporters and corrupters do — the feature
inventory and its status. The tracking surface so we don't lose features between
stages.
**Audience:** LLM planners, architects, implementers; downstream authors.

---

## Status legend

Every feature bullet carries one marker. Read this as a capability inventory, not a
process tracker — the marker says whether an author can run the feature from the CLI
against a base-layer emit today.

| Symbol | Meaning |
|---|---|
| ✓ | Shipped end-to-end (CLI runs it against a base emit) |
| ◐ | Partial — works for some shape; gaps called out inline |
| ○ | Not shipped |

**Stage** tags reference the roadmap in
[`architecture/README.md`](architecture/README.md) (1 reader · 2 dimensional ·
3 source/base/streaming · 4 corrupter · 5 queue-state). The Stage-1 reader +
conformance (`fabulexa-forge validate`) and the Stage-2 dimensional exporter (`fabulexa-forge
export` + `init`, CSV + DuckDB) have shipped, along with two cross-mode surfaces —
timestamp rebasing and incremental export, the latter wired over the dimensional,
source, and base modes. The derivations layer (versioned-intervals + reference-resolution +
row-state-events + membership-events + state-at residents, the single-branch guard)
has shipped, composed by the dimensional, streaming, source, and base modes. All three
remaining Stage-3 modes have shipped — streaming (`fabulexa-forge stream` —
`state-changes` `c`/`u`/`d` CDC and `membership-events` `join`/`leave` content),
source (`mode: source` — the author-declared app database: `state` / `junction`
tables plus one polymorphic event log), and base (`mode: base` — the flat
one-row-per-record projection with an optional `slice_at` point-in-time horizon) —
as has the Stage-4 corrupter family (`fabulexa-forge corrupt`). Stage 5's
queue-state export remains planned; its point-in-time prong is retired, delivered
by `mode: base`.

Every mode reads the vendored contract's declared record types one kind at a time.
How each mode presents the columns the contract adds — lifecycle state, origins,
capacity and booking, any-kind references, membership join order — is that mode's
port. Every mode is ported, as are the derivations layer, incremental export, the
companion artifacts, playback (both tiers and the stream head), the mixer and the
corrupters, and so are the datasets.

---

## Overview

```
base-layer emit (run.duckdb + base.json @ the supported `base_format_version`)
        │
        ▼
   reader  ──▶ exporters  (base → different shape)
           └─▶ corrupters (base → realistically-broken base)
        │
        ▼
   datasets (CSV · DuckDB · Parquet ○ planned)
```

The input contract is the vendored base-layer spec (`contract/`). Every feature reads
through the one reader; the vendored `contract/` is the only coupling (see `../CLAUDE.md`).

---

## Reader and conformance — the foundation *(Stage 1)*

See [`architecture/reader.md`](architecture/reader.md) and
[`architecture/conformance.md`](architecture/conformance.md).

- ✓ **Open an emit** — `open_emit(emit_dir)` over `run.duckdb` + `base.json`, under
  three DuckDB settings each with an environment override: a 4-thread cap
  (`FABULEXA_FORGE_DUCKDB_THREADS`), a 3 GiB memory limit past which DuckDB spills
  (`FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT`), and a per-process spill directory under the
  system temp directory (`FABULEXA_FORGE_DUCKDB_TEMP_DIR`). None changes a result; a
  query that cannot finish within the limit fails naming the variable. Every measured
  run of every mode on the security-logs and nhs emits peaks under 4 GiB at the
  defaults. A batched read surface (`query_batches`, one cursor per answer) sits
  beside the row-tuple and columnar ones. See [`architecture/reader.md`](architecture/reader.md) § DuckDB
  resources.
- ✓ **Sidecar parse + version-gate** — typed view of `base.json`; refuse any
  `base_format_version` the vendored contract does not define (no auto-upgrade).
- ✓ **Typed accessors** — tables, columns, branches (each with its start,
  `forked_at`: the instant it forked from its parent, `None` on a root branch — a
  floor field like `parent`), `runtime` anchor, `pinned_ids`,
  `enum_domains`, per-column `references`, and the per-column temporal pair
  (`history_tracked` + the `Sidecar.temporal_class` narrowing accessor — verbatim
  carry, never inferred), `may_be_emptied` on a column whose property can be emptied
  and filled again, and each lifecycle's declared roles (`LifecycleEntry.roles`: name,
  kind, collection) — all read from the sidecar, never hard-coded.
- ✓ **Conformance C1–C13, C15–C26** — the contract's twenty-five checks (it defines no
  C14), reimplemented independently of the producer (`fabulexa-forge validate
  <emit_dir>`), every one exhaustive: the registry-consistency check (C12), reference
  resolution (C17), lifecycle state and role bindings (C18), origin and links (C19), join
  order (C20), the slice bound (C21), history series — ties, repeated values, a late NULL
  outside a `may_be_emptied` column (C22), record order (C23), column values — `required`,
  never-NULL, `min` / `max` (C24), presentation keys (C25) and holds and waits (C26) among
  them. Every check that tests a stored column for NULL runs with DuckDB's filter pushdown
  off, because DuckDB 1.3.2 can answer such a test wrongly on a column emptied by `UPDATE`. C8 holds each branch's start against its parent and its slice
  (`forked_at` null exactly on a root branch, never past `slice_at`), and passes an emit with
  no row; C12 holds
  `prop__capacity__open` exactly on a gated unit-capacity type, by presence and
  value; C19 keys a `rate_per` origin's numbers per parent link. The producer's reference conformance checker is a reference to
  read, never a dependency. See [`architecture/conformance.md`](architecture/conformance.md).
- ✓ **Records-column taxonomy** — `records_column_role` classifies every
  records-category column by name family (`identity` / `presentation` / `lifecycle` /
  `payload`, or loudly *no role*) — `origin`, `origin_number` and `ref_kind__<name>`
  are identity, engine-written `prop__` columns payload; the one classifier
  conformance C5, the source planner, and dimensional `init` read through.
  `ref_index_sibling` owns the `prop__<name>` ↔ `ref_index__<name>` pairing rule.
- ✓ **Declared registries** — `Sidecar.types()`, `Sidecar.lifecycles()` and
  `Sidecar.engine_kinds()` expose the sidecar's three registries as typed, verbatim,
  slice-stable views (a type's role, origins — `rate_per` among the forms, carrying
  its parent and link like `made_by` — lifecycles, collections and capacity, a gated
  type's `CapacitySpec.gated` and a shared queue's `QueueSpec.shared_by` tuple; a
  lifecycle's states and subject; an engine kind's role and collections), checked at
  the structural floor. `Sidecar.role_of(kind)` is the one narrowing point for a
  kind's warehouse role (`dimension` / `fact`) — read, never inferred. `ColumnSpec` /
  `TableSpec` carry `engine_written`, `engine_owned`, `references_kinds`,
  `references_kind_column` and `ids_of_kind_in` verbatim. See
  [`architecture/reader.md`](architecture/reader.md) § The declared registries.
- ✓ **Presentation-keys accessor** — `Sidecar.presentation_keys()` exposes the optional
  `presentation_keys` block as a typed `PresentationKeys` view (or `None` when absent —
  "no claims"), strict on read: a present-but-incoherent block raises
  `PresentationKeysInvalidError` rather than yielding claims a consumer would key on.
  One `key` claim per kind carrying `presentation_id`. See [`architecture/reader.md`](architecture/reader.md)
  § The presentation-keys registry is strict on read.
- ✓ **Documentation view** — `Sidecar.documentation()` resolves the emit's five
  documentation surfaces (per-column `description`/`unit`, `tables[].description`,
  `enum_domains` per-value glosses, `scenario_description`, and the vendored
  contract's pinned structural-column strings) behind one authority-per-column
  rule — contract strings for structural columns, the sidecar for every other
  declared column, absence is silence. `ColumnSpec`/`TableSpec` carry the
  contract's optional documentation and value-declaration attributes verbatim.
  See [`architecture/reader.md`](architecture/reader.md) § The documentation
  view.

---

## Exporters

### Modes

Each mode reads the same emit and writes a different target shape.

- ✓ **base** *(Stage 3)* — flat single-branch projection: one table per kind (each
  type and engine kind of the emit), one row per record, every tracked property
  carrying its reconstituted value. No declared-table grammar and no classification —
  every kind yields exactly one table, empty when the kind has no rows; membership,
  junction, and fact tables are never emitted. Each table presents
  both encodings of every identity: an integer `<kind>_key` surrogate first (the
  record's `record_index`), the opaque `id` beside it, and after each reference
  property's id column a `<p>_key` carrying the target's index — re-derived at the
  table's own horizon, never read from the emitted `ref_index__` column, and NULL for a
  reference that resolves to nothing. Every reference resolves over its declared
  targets: an **any-kind reference** ships its id, its `ref_kind__<p>` kind and a
  per-row `<p>_key` into the kind it names, a tracked one's `<kind>:<id>` history value
  split correctly at every horizon. `origin` and `origin_number` ship on every table
  only under `include_origin` ([`architecture/origin-columns.md`](architecture/origin-columns.md)).
  It composes the shipped state-at derivation for values, the record-index derivation
  for keys and the origin relation for the creation-constant labels as its
  *whole* engine (no new point-in-time
  reconstruction path) at one of three horizons: the tape's end by default (current
  state, via the end-of-tape entry point), an inclusive `slice_at: T` point-in-time
  horizon for a full export, or each window's horizon under an incremental
  invocation (a per-window full-table snapshot) — `slice_at` and `incremental` are
  mutually exclusive at load time. A `slice_only` property is omitted with a
  `slice-only-column-omitted` notice (the source-style auto-projection posture; a
  `rename` naming an omitted column errors). Operational presentation defaults (prefix-stripped table names,
  `record_id` → `id`, `<kind>_key` / `<p>_key` for the two key families) apply,
  overridable via `rename` keyed on the contract identity, with `exclude` one list of
  kind names; a name collision fails fast. Data columns cast back from the state-at codec VARCHAR to their
  declared sidecar types, so the table is typed, not all-string. The wallclock
  anchor is **optional** — absent one, lifecycle timestamps stay raw sim-time ns
  (explicitly unlike source, which requires a resolved anchor) — so raw sim-time
  keys remain a legitimate landing shape. A base export over a corrupted emit
  shows every declared defect it exports (test-guarded, never special-cased): at the
  tape's end each row renders its own records cells, `<p>_key` its own
  `ref_index__` cell (a dangle's `-1`, a deleted target's old index), and a
  duplicated record exports one row per copy with its own cells
  ([`architecture/defect-visibility.md`](architecture/defect-visibility.md)).
  CSV + DuckDB output (CSV byte-identical, DuckDB content-identical across runs). See
  [`architecture/base.md`](architecture/base.md). *Teaches: incremental ETL, SCD
  merge, point-in-time / feature-store reconstruction.*
- ✓ **dimensional** *(Stage 2)* — star schema over the contract's declared record
  types. `records__<kind>` → `dim_*` (SCD-2 wide via `LEAD`, or Type-1; one type
  splits into several dims by a `where` on any column, `origin` included, or by a `state`
  on its lifecycle); `history` point/interval (a `value` of its property's declared type),
  membership-binding and **journey** grains → `fact_*`; typed
  `prop__` columns read directly (no JSON expansion). FK labeled-edge pathfind over
  reference, membership and history-value edges, **any-kind references included** — an `engine__decision`
  fact reaches the dimension of the record it decided about, a `{column, kind}` path
  hop naming which declared target an any-kind hop takes. **FK closure over the
  destination**: every FK resolves over the population of the dimension it names, so
  an FK into a narrowed dimension is `NULL` where its target lies outside the selection —
  no dangling key, full, windowed and shaped playback alike. A `via: membership` FK
  yields one fact row per member its owner held, however many times it held it. Membership tables are
  located by sidecar entry and membership rows keyed and ordered by `join_index`; a
  membership edge's member kind is checked against the declared `references_kinds`.
  **Journeys:** `grain: journey` lists several lifecycles of one type and yields one row
  per interval a record holds one state of one run, with the lifecycle and the run as
  columns, so a fact spans every pathway and joins the decisions of the same episode.
  Published: nhs's `fact_pathway_state`, nine pathways in 187,301 rows; the export peaks
  at 0.39 GiB in 4.3 s (forge `ed6a2f8f`, emit `65e40fad5`, THP `madvise`). **Past references join:** `fk: {via: value}` on a
  history grain follows the reference a row's own value names, so a driver's zone over
  time joins `dim_zone`. Published: ride-sharing-marketplace's `fact_driver_zone`, 5,777
  stays. **SCD-2 version boundaries over projected
  tracked columns**: a type-2 table versions only at the change instants of the tracked
  columns it outputs (a lifecycle it does not project starts no version), never repeats
  a version, and a type-2 table projecting no tracked column is refused. The
  contract-added columns (`origin`, `origin_number`, `ref_kind__`, `join_index`, the
  engine-written lifecycle, capacity, booking and parent-link columns) present through
  the existing column modes. `lookup` record-attribute enrichment (slice-value
  projection, gated to `temporal_class: constant`, any-kind hops included).
  Declarative, domain-agnostic config; CSV + DuckDB output (CSV byte-identical,
  DuckDB content-identical across runs). See
  [`architecture/dimensional.md`](architecture/dimensional.md). *Teaches: data
  warehousing, BI, star-schema design.*
- ✓ **source** *(Stage 3)* — the well-architected app database, declared table by
  table: *things get tables; events get the log.* A source config declares every
  output table through the declared-table grammar — author-verbatim name, source
  population (a `kind` or a `membership` reference),
  optional per-table `columns` or `ignore` / `rename` (`columns` enumerates the
  projection, `ignore` drops a few source columns from the default projection;
  both keyed on source column names), and optional row selection. A records declaration renders as a
  `state` thing-table (one current row per record, soft-delete lifecycle:
  `created_at` / `updated_at` / `active` / `deactivated_at`, `updated_at` the recorded
  trail in every export and window); a membership
  declaration as a `junction` association table (`joined_at` / `left_at`, NULL
  while open; `join_index` leading its order), located by sidecar entry. Every
  referencing column renders the elected surface of the kind each row names over its
  declared targets; an **any-kind reference** presents as a polymorphic `<p>` /
  `<p>_kind` pair in state tables and changesets; `origin` and `origin_number` are
  opt-in columns; engine-written lifecycle, capacity, booking and parent-link columns
  are ordinary payload. The single `events` block as one polymorphic audit log at event
  grain (`id`, `item_type`, `item_id`, `event`, `occurred_at`, `changes` — a
  deterministic JSON changeset of `[old, new]` pairs composing the
  row-state-events and membership-events folds, keyed by a dense tape-anchored
  `id` that publishes the log's total order and is its primary key under
  `declare_keys`; no `[null, null]` entry in any changeset), with `only` / `ignore`
  audited-property filters per source. A `changes` value takes the `render` election
  of its kind's declared tables, or a source's own `render` (keyed by bare property
  name) when the log ships without them; both must agree where both elect. A
  property the sidecar declares an instant that no election renders draws one notice
  for its tables and the log together, naming the setting. A membership source's `create` / `destroy`
  carries `"join_index": [null, "<n>"]` / `["<n>", null]` first in `changes`
  (addressable by `only` / `ignore` / `rename`), and `id` numbers same-instant joins
  of one owner in the engine's join order. Row selection narrows a declared unit by
  `where`, keyed on source column names: creation-constant columns of the kind
  (`constant` properties, `origin` / `origin_number`, a constant reference's kind
  column), so its row set is identical at every horizon, and on a membership unit the
  membership row's own element and member columns beside its **owner's**, read through a
  fan-out-free identity join. So a kind splits by `origin` or a constant property into
  separate tables with separate audit streams, and a collection splits by role into its
  own junctions. `state` splits a kind by where its records are in a lifecycle: the
  patients in the emergency department now, with a log that shows each arriving as a
  `create` and leaving as a `destroy`. Every value is checked at plan time against the
  column's type and declared domain, and two event sources auditing one item space are
  legal only where their selections on a common column or lifecycle are disjoint.
  `init` proposes from the registries: an active state table per type, named for it,
  then per engine kind, named for the kind without its `engine__` namespace
  (`decision`, `queue`), collections commented with the name left to the author,
  the `versions` event log over each kind with a tracked column (an engine kind's
  under that short name as `item_type`), every date as epoch time, and never a `where` or a
  `state`; an engine kind whose short name collides with a type's is proposed commented, and a reference
  whose every target kind is then commented out is written as a commented
  `ignore:` on the referencing table and its `versions` source, so the unedited
  proposal ships no edge into a table it does not ship. An author-declared domain vocabulary
  resolves kind names and `changes` keys that would otherwise render engine
  vocabulary as data: `source.kind_labels` (engine kind → domain label,
  applied wherever a kind name renders as a value — item-type defaults,
  `<f>_kind` entries, junction member-kind values, identity fall-through for
  anything unmapped) plus per-events-source `item_type` (wholesale item-type
  override) and `rename` (audited property → `changes` output key). Sidecar facts gate declarations (unknown
  kind / membership fails fast); they never decide layout — omission
  is the exclusion mechanism, and a config declaring no output is a load-time
  error. Operational presentation defaults (prefix-stripped names,
  `record_id` → `id`) apply throughout; a name collision fails fast. Source
  *requires* a resolved wallclock anchor rather than falling back to raw
  integers. `--next` / `--from` / `--to` compose the cross-mode incremental
  driver through the horizon compile: every window is the full export over the
  tape truncated at the cutoff — `state` and `junction` tables snapshotted
  whole (`updated_at` the honest recorded trail, open intervals open), the event
  log appended with exactly the window's events — the no-CDC nightly-extract
  archetype whole. A
  source export over a corrupted emit shows every declared defect it exports
  (test-guarded, never special-cased): a dangling reference renders the corrupter's
  recorded orphan key (`-1`, the deleted target's old index or key), a tick collision
  logs two `update` rows, an exact duplicate tick an `update` with `changes = {}`,
  a corrupted elected key draws the `elected-key-duplicate` notice and the dirty dump
  still lands, every identity join one row per record. CSV + DuckDB output (CSV byte-identical, DuckDB
  content-identical across runs). See
  [`architecture/source.md`](architecture/source.md). *Teaches: app-database
  schemas, audit logs, source-to-warehouse ETL.*
- ◐ **streaming** *(Stage 3)* — `fabulexa-forge stream` replays the base layer as an ordered
  event stream of author-declared streams: a `streams` list of named declarations, each
  feeding from one kind or one membership table, where the stream `name` *is* the topic — the Kafka topic, the
  `<name>.jsonl` filename. Each stream projects its own `properties` / `fields` after-image
  (`[]` is an identity-only notification feed), while the event set is
  payload-independent — a fact of the stream's kind, row-level CDC (a write to a JSON key the
  stream leaves out is the one change it does not carry). Two content axes: `state-changes` replays
  `history` + the records spine as a `c`/`u`/`d` CDC stream, one event per record state
  change; `membership-events` replays the `membership__<K>__<p>` interval tables,
  unpivoting each interval into a `join` (always) and a `leave` (when the element left
  within the slice), keyed on the owner — an append-only fact log; every membership
  event's after-image carries the row's `join_index` (a number, renameable, not
  droppable; an `int64` field in the Debezium value schema), and one owner's
  same-instant joins come in the engine's join order. The cross-mode `keys`
  election block elects the message key per kind (`record_id` default /
  `record_index` / `presentation_id`), with after-image references rendered in their
  target's elected surface ([`architecture/key-election.md`](architecture/key-election.md)).
  Serialized to stdout (all topics interleaved in global `seq` order), one
  `<topic>.jsonl` per topic, or one message per event to a Kafka broker (`--sink kafka`:
  topic pre-creation at 1 partition, elected-key keying, and CLI/config/env bootstrap
  resolution). Two formats: `jsonl` (flat `{seq, op, ts, entity, key, after}`) and
  `debezium` (the Debezium value message — `{schema?, payload}` with per-stream value
  schemas, the configurable masquerade `source` identity, the `table_identity` knob
  reporting the per-event `route_table` leaf (the kind) or the stream name, and epoch-millisecond
  `ts_ms`; requires a resolved anchor; both content types — `membership-events` renders
  insert-only with the domain op as a leading `event` column). Full-row after-images,
  anchored timestamps. **Typed values:** a number, a boolean or a string by the column's
  declared type, in the after-image, the key and every reference; a decimal keeps its digits,
  an instant reads as `ts` does, and the Debezium value schema types each field to match. On a
  corrupted bundle a value its field's type cannot carry goes out as the text it is, counted by
  one `stream-value-sent-as-text` notice per field: the run finishes, and the damage reaches the
  consumer, which rejects it if it checks types. For consumers:
  [`migrations/stream-values-entity-and-lengths.md`](migrations/stream-values-entity-and-lengths.md).
  Composes the row-state-events (two-scope) and membership-events
  derivations. A configurable clock paces emission — `realtime × speed` with an idle
  cap, or as-fast-as-possible (`--speed` / `--idle-cap` / `--fast`). Each stream carries
  the same three author surfaces the batch modes carry. **Output vocabulary:** after-image
  keys are bare property / field names (a reference field expands to a `<f>_kind` /
  `<f>_id` pair, and an any-kind reference to a `<p>` / `<p>_kind` pair whose id renders
  in the elected surface of the kind its row names), renamable per stream with `rename`
  (`{id: …, kind: …}` names a pair's two halves, and `kind: false` drops the kind where the
  reference can name one kind only),
  while `kind_labels` maps engine kind → domain label wherever a kind name renders as a
  *value* (the envelope's `entity` field, member-kind and `<p>_kind` payload entries;
  identity fall-through for anything unmapped) and a per-stream `kind_label` names the
  concept that feed represents. A run-level `envelope: {entity: <name>}` renames that field,
  and `false` drops it. Engine-written columns — lifecycle state, capacity,
  booking, parent links — are ordinary payload properties. A kind stream's
  `created_sim_time: <name>` adds when the record was created, under the author's name and
  with the instant source's `created_at` column has. **Identity
  projection:** a per-stream `identity` list declares which gated identity surfaces the
  after-image publishes beside the elected message key (the elected surface alone by
  default), every published surface running the election's gates; a published
  surface's contract column name is a legal `rename` key, and the elected surface's
  resolved key applies to the message key, the after-image entry, the Debezium `d`
  before-image, and the value schema at once. One naming authority feeds the rendered
  rows and the Debezium value schema, so they cannot disagree. **Row selection:** `where` — the same
  predicate grammar, keyed by base column names (`prop__<p>`, `origin`,
  `origin_number`, `ref_kind__<p>`, the spelling source and dimensional use) and gated
  to creation-constant columns, so a stream's event set is identical at every instant
  of the tape — on both stream shapes, read through the shared fan-out-free parent
  lookup (the owner's, on a membership stream) beside the membership row's own element
  and member columns; a selection matching nothing yields a declared-but-empty topic. A
  kind stream also takes `state`: a record is a `c` on the topic when it enters the
  admitted states and a `d` when it leaves, so a move between two split topics is a
  delete on one and an insert on the other, and the topic materialized to any instant
  equals the same split's source table there (843,512 events of a security-logs split at
  0.97 GiB peak, THP `madvise`). **Change scope:**
  `only` / `ignore` narrow which properties' changes fire a `u`, independently of what the
  stream projects — so a notification-shaped feed and a lifecycle-only feed are both
  expressible. `init` proposes none of the three: each is author intent with no
  sidecar-derived value. **Bounded memory:** each stream is one query read in batches
  from its own cursor and merged lazily, so neither the verb, stream playback nor the
  mixer holds a tape — security-logs' 1.2-million-event `init` proposal streams in
  2.63 GiB peak; on a corrupted bundle a duplicated record's copies stream in one
  fixed order, ranked once per records row (2.92 GiB with 19 duplicated hosts), and a
  whole-tape stream closes with a snapshot-read `r` for every live record whose cells
  disagree with its replayed `history`. The CLI verb is delivered over the playback seam's
  stream head + render surface, which also offers (library-only, no CLI or YAML
  surface) bounded replay (`events(T1, T2)`), mid-tape join (`seek(T, end)` —
  Debezium snapshot-then-stream with `r` read events, the live phase bounded
  or tape's-end, `end = T + 1` the snapshot alone), per-event byte
  rendering, and the run-level `(topic, table-identity)`-keyed value-schema
  enumeration a registry-registering adapter pre-registers from
  ([`architecture/stream-playback.md`](architecture/stream-playback.md)).
  *Gaps:* the Debezium
  value message only (no separate key message or compaction tombstone); the verb
  itself is whole-stream (bounds are library arguments, not flags). See
  [`architecture/streaming.md`](architecture/streaming.md).
  *Teaches: streaming ingestion, event-time processing, CDC.*

### Shared exporter features *(Stage 2 unless noted)*

- ✓ **Type / table exclusion** — dimensional's `exclude.kinds` / `exclude.tables` are
  guardrails: no declared table may source a listed record kind or sidecar table, and
  a name the emit does not declare is refused; base's `exclude` is one list of kind
  names (an unknown one is refused); source excludes by omission.
- ✓ **Table / column rename** — every output `name` is author-verbatim; `init` proposes
  prefix-stripped names with a structural-column collision check. Every output mode can
  name its payload columns: the dimensional grammar names each column outright, source
  and base carry per-table `rename`, and streaming carries per-stream `rename` over bare
  after-image keys and published identity surfaces (keyed by contract column name).
  Identity output keys are reserved under their resolved names — a rename colliding
  with one, or with another output key, is refused rather than silently collided.
- ◐ **Output transforms** — `derived` columns ship (ordinal, value-map, anchored
  timestamp, SCD window, elapsed, declared temporal parse, decimal precision,
  a length of time in whole units, a two-valued text as BOOLEAN,
  JSON key selection and rounding); arbitrary per-table transforms beyond these are not. On
  an `scd: type2` dim the pure per-row value renderings (`timestamp`,
  `date_parse`, `value_map`, `decimal`, `duration`, `bool_parse`, `json_keys`) apply over both
  source classes — per record for untracked sources, per version for tracked
  ones; `fk`, `correlation`, `ordinal`, and `elapsed` are refused there.
- ✓ **`init`** — generate a commented candidate config from the sidecar; `--mode`
  selects the target (`dimensional`, the default, `source`, or `streaming`). In every mode a
  column the sidecar marks a moment (`time: instant`) is proposed in a date format (a
  `timestamp`; `epoch_seconds` for source, which gives it to each table's own times and the
  log's too, as a starting point to decide on), the others in a comment, and one it
  marks a length (`time: duration`) offered commented, for the author to name the unit.
  Dimensional
  proposes **from the registries**: one stub per type in name order (`dim_<T>` or
  `fact_<T>` by its role from `Sidecar.role_of`; a dimension stub proposes no lifecycle
  columns, offers the engine's capacity and booking timelines as comment candidates,
  and is type-2 only when a column it proposes can change over the run), each followed by one
  active journey fact over all its lifecycles when it runs any (`fact_<T>_journey`); then one commented-out stub per engine kind, its name left to the author
  beside the kind's description, so no active table is named for the base layer's
  vocabulary. `origin` and `origin_number` are commented lines on a multi-origin type,
  never active (source writes a commented `columns:` line naming them). A fact stub's constant
  fixed references to other types are proposed **active**, following the target's
  declared role — an `fk` to a dimension, a correlation key to a fact — so the
  unedited proposal's facts join their dimensions. Every other reference edge (on a
  dimension stub, tracked, any-kind, or into an engine kind) and every membership
  reference field is offered as a comment candidate; the active part exports unedited. Each tracked column of a type-2 stub, and each supply candidate, states its versions-per-record ratio
  from the sidecar's advisory `row_census` — the evidence that a tracked column is
  operational state rather than a slowly-changing attribute — and says so
  explicitly when the emit carries no census. Source proposes one active state table per records kind (an engine kind's
  named without its `engine__` namespace, so source differs from dimensional
  here on purpose), one commented junction stub per membership table, an
  `events` stub covering every tracked kind (lifecycle-only kinds and membership
  sources commented out), and the election-menu `keys` block; the emitted config always parses and plans clean. Streaming
  proposes one live stream per records kind with rows, named by its kind (types, then
  engine kinds), a kind with no rows commented out under a note, the membership-events alternative fully commented with each stream's name
  left to the author, a commented `debezium.source` skeleton for `--fmt debezium`, and
  the election-menu `keys` block; the emitted config always parses and streams clean,
  and an emit whose kinds have no rows is refused rather than proposed. Every mode's `keys`
  proposal is the one shared election menu — a uniform `record_index` active line
  with each kind's resolvable alternatives as comments, rendered by a single
  renderer and gate-clean by construction.
- ✓ **Any declared column type** *(every mode)* — a producer may declare any DuckDB type:
  `DATE`, `UUID`, `HUGEINT`, `ENUM`, nested ones. Exports, streams, drips, playback and
  `corrupt` keep the type in DuckDB output and in the manifest, `where` and `value_map` work
  over it, and a zoned value prints in the anchor's zone in every mode. A `history` value its
  property's type cannot read is NULL with a `history-value-uncastable` notice in a typed
  column, a history fact's `value` included, and the text itself in the event log or a
  stream (there a string in a typed field, with a notice of its own); it never stops an export. See [`architecture/declared-types.md`](architecture/declared-types.md).
- ✓ **One selection grammar** *(dimensional, source, streaming, `corrupt`)* — every declared unit
  selects rows with `where`, keyed on its own columns, and a unit over records with
  `state`, keyed on a lifecycle. A predicate value is a value, a list (which may name
  `null`: `[null]` selects NULL rows), or `{not_in: …}`, the exact complement: a split by
  X and by `{not_in: X}` places every row once, NULL rows included, unlike SQL's
  `NOT IN`. A list groups several values into one named table — the domain's own shape
  (an NHS "Emergency Care" dataset spanning several decision types) instead of one table
  per value. Every value is checked at load against the column's declared domain
  (`enum_domains`, a numeric range, origin ids, a reference's kinds, a lifecycle's
  states, the roles a lifecycle declares for `elem__role_name`), and one outside it is
  refused in every mode with the declared values and the close match. Each mode adds its own gate on which
  columns are addressable — never a second value grammar. See
  [`architecture/row-predicates.md`](architecture/row-predicates.md),
  [`architecture/selection-spine.md`](architecture/selection-spine.md).
  *Teaches: authoring warehouse subject areas that don't line up 1:1 with source
  event types.*
- ✓ **Split by lifecycle state** *(dimensional records grain, source, streaming)* —
  `state: {<lifecycle>: <states>}` cuts one record type into the tables or topics an
  operational system keeps (active and archived orders, a ward's current patients). A
  table holds the records in the admitted states at its horizon; a stream or audit log
  shows them entering and leaving; both agree at every horizon. Recipes: `dim-type1-state-split`,
  `source/source-state-split`, `streaming/stream-state-split`
  ([`recipes/README.md`](recipes/README.md)); no published config uses `state` yet. The
  rules are in [`architecture/state-selection.md`](architecture/state-selection.md), and
  consumers' view of these changes is
  [`migrations/lifecycle-selection.md`](migrations/lifecycle-selection.md).
  *Teaches: operational table design, moved rows in a change feed.*
- ✓ **Incremental drip-feed** — window-at-a-time export, wired for the
  dimensional, source, and base modes: `--next` reads a cursor and emits the next window
  (or `--from`/`--to` runs a stateless range), one calendar period
  (`day`/`week`/`month`, anchor-resolved) or sim-time interval per window.
  Dimensional: horizon windowing — every window is the unchanged full export
  compiled over the tape truncated at the window's cutoff, delivered per table
  by a static class: `snapshot` (type-1 dims, tables selecting on a changing value — replaced
  whole), `upsert` (the keyed delta against the previous cutoff — open
  intervals close, spells extend, length-of-stay fills in), or `append` (a
  delta that never revises an earlier row). Any config that exports one-shot
  drips: every table's `key` must identify the same row for the whole run, and
  that is a load-time rule of the mode (`KeyColumnsStable`), not a windowed one,
  so the one-shot export and the drip refuse the same configs. Source: the same
  horizon compile at the cutoff alone — `state` / `junction` snapshots, the event log
  narrowed to the window's events and appended. A dimensional window with no
  delta-delivered table compiles the cutoff horizon only. Base: every table reconstructed at the window horizon — a full-table
  snapshot per kind per window. Any mode: a growing DuckDB warehouse (cursor
  atomic with data) or one CSV drop directory per window. Drip ≡ one-shot is
  checked on every recipe that takes a cadence and on two real emits
  (security-logs weekly, nhs monthly). Peak memory is per window and every window of
  both emits' drips is under 4 GiB (highest 3.465 GiB, security-logs' last source
  window); a dimensional window still peaks at 2.5–3.8 times its one-shot. See
  [`architecture/incremental.md`](architecture/incremental.md). *Teaches:
  incremental / merge ETL, landing zones, late-arriving data, building SCD-2
  yourself.*
- ✓ **Playback seam** *(Stage 3; a library surface, no CLI verb of its own)* —
  drive an emit as a tape from Python. Tier 1: `open_playback(emit, selection,
  anchor, notice_sink)` → `events` / `snapshot` / `seek` over atom populations —
  each kind (declared types and `engine__<name>` kinds alike) and each collection,
  named as the engine names it (`capacity__holders`, `waiters`, `roles__bound`).
  It reads in bounded memory (per-atom SQL in batches, merged lazily; Python's peak
  does not grow with the tape) and numbers `seq` the same from any entry point.
  Every answer shows what the bundle holds: each record's identity — `record_id`,
  `presentation_id`, its creation order `record_index` and its cause `origin` /
  `origin_number` (narrow with `identity`) — engine-written state such as
  `state__<L>` and `capacity__*` in the default property set, an any-kind reference
  as the `prop__<p>` / `ref_kind__<p>` pair, and `join_index` on every membership
  answer, so two stays of one member in one owner are told apart and a `leave`
  pairs with its `join`. `snapshot` honours the selection's instance ids. A
  corrupted bundle plays too: a duplicated record's copies replay in the same order
  every run, a tie plays as consecutive-`seq` sub-events, a whole-tape play closes
  with an `r` for every records row whose cells disagree with its `history`, and on a
  `corrupt`-marked bundle a property or field the bundle lacks
  is omitted with a `column-absent-from-corrupted-bundle` notice instead of an
  error. Tier 2: `open_shaped_playback` → `window(T1, T2, tables=…)` /
  `state(T, tables=…)` over a declared dimensional or source shape, each answer
  tagged with its static delivery class (`snapshot` / `upsert` / `append`), with
  per-ask table selection — any subset of `tables()`, answered identically however
  the tables are grouped, and a selection with no delta table opening one horizon.
  A source shape's `state(T)` is the same compile as its `window()`, so it gives
  the same `elected-key-duplicate` notice on a corrupted key. Pull-only,
  deterministic, stateless; every static rule runs at open, so every table that
  opens can be windowed. At real scale (composite's security-logs and nhs emits,
  four DuckDB threads, the 3 GiB limit, THP `madvise`) every call peaks under
  4 GiB — highest 3.52 GiB, security-logs' source `state(slice_at)` — with shaped
  asks taking about 1–15 s, tier-1 `snapshot` under 3 s and `events` / `seek` under
  30 s. See [`architecture/playback.md`](architecture/playback.md); loom's view of
  the surface, with every figure, is
  [`migrations/loom-base-format-15.md`](migrations/loom-base-format-15.md), with
  what base format 19 adds in
  [`migrations/loom-base-format-19.md`](migrations/loom-base-format-19.md) and what base
  format 20 adds in [`migrations/loom-base-format-20.md`](migrations/loom-base-format-20.md).
  *Teaches: CDC replay, point-in-time reconstruction, feeding a live consumer
  from a finished run at its own cadence, reading a corrupted feed.*
- ✓ **Timestamp rebasing** *(Stage 2)* — map `sim_time` (ns offset) to wallclock
  through the resolved effective anchor: an author-chosen origin (`rebase.base_date` /
  `--base-date`) and zone (`rebase.timezone` / `--timezone`), falling back to the
  sidecar `runtime` anchor. CLI-wins precedence per knob; DST and ambiguous-origin
  rules fail fast. Cross-mode (one anchor per invocation): the dimensional, source,
  streaming, and base renderers all consume it — source and the `debezium` stream
  format *require* a resolved anchor, dimensional and base fall back to raw
  sim-time ns. See [`architecture/anchor.md`](architecture/anchor.md).
- ✓ **Temporal rendering elections** — author-electable output types on the render
  sites that already compute temporal values: an instant renders as `date` / `time`
  / `timestamptz`, as epoch time (`epoch_seconds` / `_milliseconds` /
  `_microseconds`) or as the raw count (`nanoseconds_from_start`) in place of the
  default `timestamp` (dimensional `derived:
  timestamp` / `scd_window`; source's declared-table and event-log `render` maps;
  base's per-table render declarations), an elapsed delta renders as `interval` in
  place of the divided numeric, and a declared VARCHAR source column parses under
  an author format (`date_parse`, never sniffed) as the type that format denotes
  — `DATE`, `TIME`, or naive `TIMESTAMP`, derived from the date and time-of-day
  directives the author wrote, with no second type knob. One shared election
  vocabulary through the one renderer every wallclock mode shares; an explicit
  election requires a resolved anchor, while a parse never reads one. The reader's session-zone pin and pinned
  CSV text forms make zone-bearing output machine-independent. A date the sidecar marks
  (`time: instant`) must name its format: an export that leaves one out is refused before
  anything is written, every such column at once. See
  [`architecture/temporal-elections.md`](architecture/temporal-elections.md) and
  [`architecture/date-formats.md`](architecture/date-formats.md).
- ✓ **Temporal grain election** — `rebase.grain` (`second` / `minute`) truncates
  every rendered temporal value to a realistic operational clock resolution;
  absent, the default µs rendering is byte-identical. Config-wide by design (a
  source system stamps at its clock's grain, uniformly) and carried on the
  resolved anchor, so every renderer coarsens together — the instant elections,
  SCD-2 window bounds, and streaming/playback `ts` alike; durations, declared
  parses, supplement cells, ordering, and window math are untouched. See
  [`architecture/temporal-elections.md`](architecture/temporal-elections.md)
  § The grain election.
  *Teaches: realistic warehouse/app-database column typing (admission dates,
  wait-time intervals, zone-aware timestamps) instead of one universal
  `TIMESTAMP`.*
- ✓ **Value rendering elections** — author-elected renderings of payload column
  *values*, declared in one property-first `render:` map on source declared
  tables and base render entries (shared with the temporal shorthand and
  `date_parse`, so one column can never carry two elections), as
  `derived:` columns on dimensional, and per
  declared stream on streaming: `decimal` renders a
  DOUBLE payload as exact `DECIMAL(p, s)` (ties away from zero, loud
  overflow/NaN error, except in a stream of a corrupted bundle, which sends the text; pinned
  CSV text form); `instant` declares a payload
  BIGINT a sim-instant and renders it through the temporal vocabulary and the
  anchor (one the sidecar marks a moment must have such an election, or the export is
  refused; a bare base export alone ships it raw); `duration` publishes a length of time held in nanoseconds as whole
  `days`, `hours` or `minutes`, and `bool_parse` a text of two values (`"yes"` / `"no"`)
  as BOOLEAN, both in source, dimensional and streams but not base, both refusing a value
  they cannot publish on a clean bundle and rendering it NULL with a notice (its own text in a
  stream or the event log) on a corrupted one; `json_keys` publishes a JSON payload by named
  keys, rounds named numbers in it, or both (next entry). One rendering authority per
  election gives every mode the same value; in source, elections reach the
  event log's `changes` entries under a per-kind agreement gate, while
  changeset membership and `id` numbering compare unrendered values. A config with no
  election renders every value in its default form. See
  [`architecture/value-rendering-elections.md`](architecture/value-rendering-elections.md).
  *Teaches: realistic numeric precision (no 17-digit floats in payloads) and
  consistent wallclock rendering of payload-held instants across modes.*
- ✓ **JSON keys** — `json_keys` publishes a JSON column by the top-level keys the author
  names (`keep`), rounds named numbers in it (`round`), or both, in every mode. A key left
  out shows nowhere: not its value, not its name, and not the moments it changed, so a write
  that touches only such keys is no event-log `update`, no stream `u` and no type-2 version.
  The README and manifest describe the column by its published keys, an error withholds the
  payload, and a named key no value has prints a `json-key-unseen` notice. What the election
  cannot hide, `updated_at` first among it, is listed. Recipe:
  [`source/source-json-keys`](../examples/recipes/source/source-json-keys/config.yaml);
  security-logs' unlabelled products publish `details` this way. See
  [`architecture/json-keys.md`](architecture/json-keys.md), and for consumers
  [`migrations/json-keys-and-csv-cells.md`](migrations/json-keys-and-csv-cells.md).
  *Teaches: publishing by allowlist, and that timing leaks what a value hides.*
- ✓ **`slice_only` export policy** — export-wide: no output value, row membership,
  linkage, or ordering derives from a `slice_only` column's value. Author-named reads
  refused always-on (dimensional + streaming); auto-projected surfaces omit with a
  notice (source renders, base's flat projection, `init` proposals); `lookup` regated to
  `temporal_class: constant`. The declared class alone decides — engine-written
  columns included, so a lifecycle's `entered__<L>` column is refused or omitted like
  any other; dimensional also refuses a `ref_kind__` / `ref_index__` identity column
  whose sibling reference is `slice_only`. See [`architecture/slice-only.md`](architecture/slice-only.md).
- ✓ **Declared keys** *(post-Stage 4)* — opt-in `declare_keys` on the base and source
  modes: each output table declares a record-identity primary key plus
  `presentation_id` uniqueness exactly where the sidecar's `presentation_keys` block
  claims it; DuckDB materializes real `PRIMARY KEY` / `UNIQUE` constraints (full and
  windowed export alike), CSV records the undeliverable declaration with a
  `keys-not-declarable-csv` notice, and dimensional `init` annotates its stubs with
  the claimed natural key. Off by default — output byte-identical; claims are never
  validated against data. See
  [`architecture/declared-keys.md`](architecture/declared-keys.md).
- ✓ **Key election** *(post-Stage 4)* — cross-mode `keys` config block electing, per
  kind, which of the emit's identity surfaces — `record_id` / `record_index` /
  `presentation_id` — presents as that kind's exported identity, with every referencing column rendered in its
  *target's* elected surface (re-derived at the export horizon through the record-index
  / presentation-key join relations). Statically gated against the sidecar's
  `presentation_keys` registry (electing or publishing `presentation_id` on a kind with
  no claim is refused, on every kind target); a render-time uniqueness guard in base,
  dimensional and streaming refuses silently-broken joins over an unmarked bundle's
  identities, and reports the breach as an `elected-key-duplicate` notice on a
  `corrupt`-marked bundle and in source on any bundle. Source renders the elected
  surface per declared table (the event-log `item_id` as a polymorphic edge); base
  makes the id-space value surface elective beside its
  always-on index keys; dimensional FKs inherit the destination dim's election
  (`fk.target_key` per-edge override, dim-key agreement check); streaming renders the
  elected surface as the message key (one stream, one key surface) and lets a
  per-stream `identity` list publish further gated surfaces in the after-image, every
  published surface running the election's gates; `init` proposes the `keys` block as
  a visible election menu — a uniform `record_index` active line plus per-kind
  commented alternatives, gate-clean by construction, with the config loaders
  refusing duplicate YAML mapping keys so activating an alternative without removing
  the active line is a named error. Absent the block, output keeps the `record_id`
  default. Forge never mints — election selects among surfaces the emit carries. See
  [`architecture/key-election.md`](architecture/key-election.md).
- ✓ **Companion artifacts** *(post-Stage 4; dimensional, source, base)* — every
  file-writing export invocation deposits a human-readable `<prefix>-readme.md`
  and a deterministic machine-readable `<prefix>-manifest.json` beside its
  datasets (inside a CSV output directory; as `<db-stem>-<mode>-*` siblings of a
  `.duckdb` file). Every export config has a required one-line `title`, the README's
  first line; `init` proposes one from the scenario's name. The README is written for the
  person who opens the data, without engine words: the dates covered, an overview, how to
  read the kinds of table this export holds, an index with types and row counts, then each
  table, with joins and listed values on the column's line. A description or overlay text
  that leaves a code fence open stays in its own section. The last line says the data is
  synthetic. A windowed export says which period it holds and how to take each table. The
  optional author `readme_overlay` markdown has the H2 slots `## overview` (the README's
  overview, alone), `## scenario` (replaces, or with an empty body withholds, the emit's
  scenario narrative in the manifest, and in a README without an overview, the manifest
  naming the overlay as its origin) and `## table: <name>` (exact-match grammar, plan-time
  refusal of notes naming tables the export does not produce).
  The manifest (version 7) carries the title, the full config, the emit's identity, the
  anchor and per-table facts under a pinned byte form.
  Streams and corrupted bundles get no README. A full export never writes over an earlier one: an existing file (CSV) or
  table (DuckDB) is refused by name, missing directories are created, and a failed run
  leaves nothing of its own. Two configs of one mode in one `.duckdb` file share one
  artifact pair, which describes the later run's tables. Artifacts are inert (dataset bytes, notices, exit codes identical with
  or without them) and rewritten whole-state per emitting incremental window;
  the incremental fingerprint ignores `title`, `readme_overlay` and the per-column and
  table-level description overrides, so documentation can improve mid-drip. See
  [`architecture/companion-artifacts.md`](architecture/companion-artifacts.md); the
  consumers' view of the title, the manifest and the README is
  [`migrations/titles-references-and-readme.md`](migrations/titles-references-and-readme.md).
  *Teaches: reading an unfamiliar dataset from its own docs — the habit real
  handed-off extracts demand.*
- ✓ **References** *(dimensional, source, base)* — every column that points at another
  table says where, in the manifest (`columns[].references`) and the README ("joins"): the
  target table and column, the rows the statement covers when the target depends on a type
  column, and whether a value may have no row there even in clean data. A source change log's
  item types each point at the table that holds their items; a `--from` / `--to` range marks
  keys into dimensions with history, whose other versions it does not hold. A link whose
  target cannot be told from the row states nothing. The reference gate proves every complete
  entry on the exported rows, in any mode. See
  [`architecture/references.md`](architecture/references.md).
- ✓ **Documentation channel (data dictionary + annotated proposals)** — the
  companion README and manifest embed the emit's forwarded documentation:
  scenario narrative, per-table descriptions, per-column description/unit under
  the single-source inheritance rule (provenance stamped at plan compile), forge's own
  description, in a reader's words, of every structural column, each dimensional `fk`,
  `ordinal`, `elapsed` and `scd_window` column and base's number columns, and
  declared-value gloss lists; descriptions that come with the data keep their words; the manifest mirrors it machine-readably (`null`
  for absence). An optional per-column `description` override in each
  companion-writing mode's config (dimensional column entry, source / base
  `descriptions` maps) re-voices a column's rendered description author-first
  — inherited prose and forge's computed-column text replaced, units and value
  lists untouched; a source events source's `description` re-voices its
  `item_type` label's gloss. An optional table-level `description` on the same modes'
  table-addressing entries (dimensional / source table entries, base rename
  entries) replaces the forwarded `tables[].description` the same way. The
  source event log — whose forge-constructed table and columns inherit
  nothing and take no author prose — renders a forge-pinned table + column
  dictionary in every source export, undocumented emits included. All three
  `init` engines annotate their proposals with the same
  documentation as YAML comments (comments are not grammar — proposals still
  plan clean), and the corrupter's base-emit writer forwards the attributes so
  a corrupted emit keeps its dictionary. Sourced, never invented — an
  undocumented item renders nothing. See
  [`architecture/documentation-channel.md`](architecture/documentation-channel.md).
- ✓ **Supplementary tables** *(dimensional only)* — a `supplements` block on the
  export config carries author-supplied tables verbatim into the warehouse as
  ordinary tables: the manually-entered-warehouse-data case (region codes,
  negotiated price ladders, product categories nobody generated). Each is
  declared with a name, an ordered typed column list, its data (a CSV beside
  the config or inline `rows`), and optional prose; forge casts the cells to
  the declared types under DuckDB's own `VARCHAR` cast and asserts nothing
  else — no key, reference, order, or timing. A bad cell, a `TIMESTAMPTZ`
  column without an anchor, or a source file the export would overwrite is
  refused before any table is written. Supplements land after the declared
  tables, delivered whole as `snapshot` in every incremental window (the
  fingerprint tracks the file's SHA-256, not its path), join a shaped
  playback's table set, are recorded in the manifest under
  `tables[].supplement`, and travel inside dataset packs. See
  [`architecture/supplements.md`](architecture/supplements.md).
  *Teaches: the hand-maintained reference table every real warehouse
  carries beside its generated facts.*
- ✓ **Date dimension** *(dimensional only)* — a top-level `date_dimension:
  {from, to}` block materializes `dim_date`, a forge-generated calendar over
  the declared inclusive range: one row per day, a pinned thirteen-column set
  (`date_key` `yyyymmdd`, `date`, year / quarter / month / day, ISO weekday,
  day-of-year, ISO year / week, English month and day names, `is_weekend`),
  byte-identical for the same range regardless of emit or anchor. The
  `date_ref` column mode — beside `fk`, on any grain — renders the matching
  `yyyymmdd` key from a structural instant's local date in the anchor zone,
  from a parsed date string, or (on an `scd: type2` dim) from the version
  window's `valid_from` / `valid_to` bound, through the one key expression
  `dim_date` itself uses, so a fact's key, a version row's key, and the
  calendar's agree by construction — every table family the mode produces
  reaches the calendar by key. A key
  outside the declared range is a dangling reference and is refused before
  any table is written (`DateRefOutOfRange`). `dim_date` lands after the
  declared tables and before supplements, delivered `snapshot` every
  incremental window, joins a shaped playback's table set, and is recorded in
  the manifest under `tables[].calendar`. The generated calendar is
  Principle #3's second named exception — driven by a range, never a value.
  See [`architecture/date-dimension.md`](architecture/date-dimension.md).
  *Teaches: the calendar dimension every star schema joins its fact instants
  to for by-month / by-weekday / by-quarter analysis.*
- ✓ **Query tables** *(dimensional only)* — a `query_tables` block makes warehouse
  tables by an author's DuckDB `SELECT` over the finished tables of the same export
  (declared tables, `dim_date`, supplements, other query tables): several tables
  joined into a wide one, a bridge table, the latest row for each thing, sums and
  groups. Forge counts the `key`, checks that every value of a declared link has a row
  in its target, and takes a description for any column. A query that could answer
  differently another time, or that nobody could run on the published tables, is
  refused before anything is written. The table is delivered whole (`snapshot`) in a
  full export, every portion, a range and shaped playback, and the manifest shows its
  query under `tables[].query`. On a corrupted bundle the query reads the damaged
  tables; a repeated key or a broken link is a notice, and a query table whose columns
  are gone is left out with one. How to write one: [`recipes/README.md`](recipes/README.md#query-tables); the
  design: [`architecture/pending/query-tables.md`](architecture/pending/query-tables.md).
  *Teaches: the model answer to "build this table yourself", in the language the
  learner uses.*
- ✓ **Notice channel** — deterministic, non-fatal informational records (`Notice`)
  through a required caller-supplied sink, in every mode and every playback head; CLI
  renders one line per notice to stderr, off stdout. A library caller imports
  `Notice` / `NoticeSink` from `fabulexa_forge.playback` (or `fabulexa_forge.notices`). See [`architecture/notices.md`](architecture/notices.md).
- ○ **Dry-run / combine** — preview without writing; compose multiple emits.

### Queue-state export *(Stage 5)*

Builds on the sanitised subset (one branch, no provenance); it needs no
branch-awareness.

- ✓ **Join order in the feeds** — shipped (sprint small-builds): the membership folds
  always carry `join_index` and order same-instant ties by it; streaming's membership
  events and the source event log publish it, and playback's tier-1 `events` and
  `snapshot` order by it before the field tail.
- ○ **Membership / queue export** — `membership__*` → queue-state facts (wait time,
  FIFO/priority order as SQL). Explicitly **not** subsumed by base: a different
  grain (member intervals, not per-record state) over a different derivation
  (membership-state-at, not state-at). Deferred until a world has priority waits
  (owner ruling); the join-order part shipped above.
- ✓ **Point-in-time reconstruction** — *retired as a separate item; shipped as
  `mode: base` with `slice_at: T`* — replay `history` to any `sim_time` → one flat
  row per record, the ML feature-store shape. See
  [`architecture/base.md`](architecture/base.md).

### Parked — needs a future contract extension

The sanitised-subset contract mandates exactly one branch and carries no provenance, so
these are out of reach until the contract restores multi-branch / provenance:

- ○ **Branch selection** — export a chosen `fork_path`.
- ○ **Paired-counterfactual export** — aligned datasets across two branches.
- ○ **Provenance lineage columns** — carry `caused_by` / `written_by` into outputs.

---

## Corrupters *(Stage 4)*

Read base, write base. Break conformance on purpose — the semantic checks (C6, C7,
C9–C11, C13's genesis clause, C16–C26) and, through `schema_drift`, the structural C3 and
C12 — and declare every break; every exporter runs downstream of a corrupter, best-effort
on what the bundle lacks. A `CorruptConfig` YAML envelope (sibling of `ExportConfig` /
`StreamConfig`) declares a seed and an ordered list of operations over a shared
selector/distribution/placement grammar; every run also writes `defects.json`, a
deterministic, label-grade defect manifest naming every injected defect and the check
it breaks. `corrupt` refuses a source that fails `validate`, as it always has: a bundle
with one duplicate, one deleted record or one tied event is refused, and defects chain as
operations in one config. See [`architecture/corrupters.md`](architecture/corrupters.md).

- ✓ **Missing values** (`null_cells`) — null sampled value cells.
- ✓ **Wrong values** (`mutate_cells`) — eleven type-preserving transforms over records/
  membership payload columns and the `history.value` changelog side of C6: a
  sentinel-disguised null, identity mutations (typo, case, whitespace), truncation,
  precision-drop, magnitude-scale, mojibake/format-dirt, an intra-column resample, and an
  out-of-domain synthesize. Family A's completion, alongside `null_cells` — never nulls a
  value itself; its out-of-domain synthesize (with `duplicate_rows`' mutation mode)
  is what trips C16.
- ✓ **Duplicate, near-duplicate & conflicting-duplicate rows** (`duplicate_rows`) — exact
  copies, near-duplicates perturbed by a numeric-additive `jitter` distribution, or
  conflicting duplicates whose copy is transformed through a `mutation` (the same
  eleven-kind vocabulary `mutate_cells` uses) — the split-brain / fuzzy-entity-resolution
  shape (`"Jon"` / `"John"`, a stale price on a second copy).
- ✓ **Row deletion** (`delete_rows`) — remove sampled rows from records/membership
  tables, declaring the referential and history wake the removal trips: an orphaned
  `history` series (C6), a dangling membership reference (C10), an unresolved reference
  (C17), an ownerless roles row or subjectless decision (C18), a gap in a member's join
  order (C20), a gap in `record_index` (C23), or an ownerless membership row (C10). A
  deletion never trips the pin check (C9 holds a pinned id to at most one row).
- ✓ **Phantom-row injection** (`insert_rows`) — clone sampled donor rows under a fresh,
  plausible `record_id` guaranteed absent from the kind's id universe; optionally
  resample matched payload columns so the ghost record doesn't mirror its donor. A phantom
  keeps its donor's cause (`origin`, `origin_number`), so a `generated` / `arrives` /
  `made_by` phantom is caught by its cause key (C19), one on a tracked kind by its
  missing genesis row (C13), and one that keeps its donor's presentation key by C25.
- ✓ **Schema drift** (`schema_drift`) — rename/retype/drop payload columns,
  engine-written and enum-domained columns included; a rename or drop of an engine-written
  column is a declared structural break (C12), of a column an `ids_of_kind_in` names C3; a
  retype of an engine-written column off its contract type breaks C12, of a bounded
  column to text C24.
- ✓ **Referential breakage** (`dangle_reference`) — rewrite sampled reference ids to a
  guaranteed-absent sentinel (C10 on a member pair, C17 on a records reference), fixed,
  any-kind and engine-written references alike, every encoding of the edge in one defect.
- ✓ **Misspelt references** (`mistype_reference`) — rewrite sampled reference ids that
  resolve to almost-right ids that name nothing: two characters swapped (`typo`), the wrong
  case, or a stray space, each its own class. The orphan's integer and business keys are
  slips of the target's, so an integer-keyed warehouse shows a plausible number that joins
  nothing (C17, with C6 on a tracked reference; C10 on a member pair). *Teaches: which
  foreign-key dirt a join, a normalisation or only the orphan check finds.*
- ✓ **Referential mis-pointing** (`mispoint_reference`) — rewrite sampled reference ids to
  a wrong-but-real donor row of the same target kind: RI holds (C10, C7 and C17 pass
  by construction), but the reference points at the wrong entity — recoverable only via
  `defects.json`. `constraint: created_after_reference` narrows the donor pool to a
  point-in-time dangling reference: one that resolves now but was dangling when written.
- ✓ **Temporal defects over `history`** (family C: `freeze_series`, `drop_events`,
  `shift_sim_time`) — suppress a change series' tail so its value sticks, drop sampled
  events (lost CDC messages), or skew/collide/reorder event timestamps. Each defect
  declares `C6`, `C11` or `C13` where C6's round-trip, C11's converse or C13's genesis
  clause fails, `C21` for a tick past the slice, `C22` for a tick collision, a
  non-increasing tick or two equal neighbours, `C26` where a moved state or run row ends a
  hold or wait sooner, and `none` otherwise.
- ✓ **Interval defects over membership timelines** (family E: `distort_intervals`) —
  overlap an adjacent interval pair, shrink a closed interval into a coverage gap, or
  invert a closed interval's `joined_sim_time`/`left_sim_time`. `overlap`/`gap` declare
  `none` (C10 and C20 cannot fire), and `overlap` across two runs of one holder `C26`;
  `left_before_join` declares `C10`, and `C20` when the raised join passes the member's
  next join.
- ✓ **Multi-table class targeting** — a five-way table selector (`table` / `tables` /
  `glob` / `category` / `record_kind`) with exact-or-pattern `columns` entries; one
  operation, one pooled `amount`, over a whole class of tables — emit-portable
  defect profiles.
- ✓ **One selection grammar with the exports** — `target.where` takes a value, a list or
  `{not_in: …}`, rendered and checked as an export's `where`: one outage over nine journeys
  is one operation and one draw, and a misspelt `kind`, property, enum value or state is
  refused at load with the closest declared value.
- ✓ **Biased placement** (`placement`, on every sampling operation) — weight *which*
  units the draw hits: `entity_scoped` (seeded entity subset), `clustered_temporal`
  (sim-time windows), `correlated` (MNAR cross-column weighting); a seeded weighted draw
  that preserves `amount`'s exactness.
- ✓ **Engine kinds and engine-written columns as targets** — `category`, `record_kind`
  and `glob` pool engine kinds' tables and engine-written collections like any other;
  lifecycle state/run/entered, capacity and booking columns, queues, waiters and the
  decision log are corruptible, each defect declaring what the oracles find (C16 and C18
  on a state, C17 on a queue or waiter, C6 on a tracked capacity column, …).
- ✓ **Impact resolved by check oracles** — each operation reports what it did (its acts);
  one oracle per breakable check mirrors `validate` over the touched subjects, so a defect
  names the checks it breaks — a tick collision C22, an exact duplicate C23, a never-NULL
  engine column nulled C24, a hold that outlives its holder or its run C26 — or `none`
  (legal and wrong — a misspelt name). A planted NULL on a tracked column of a type C6 round-trips (BIGINT, DOUBLE, BOOLEAN,
  VARCHAR) fails C6; a real
  emptying in a `may_be_emptied` column passes, so in an export without its bundle only the
  answer key tells them apart.
- ✓ **`defects.json` version 5** — locators name tables verbatim from `base.json`
  (engine kinds and `membership__<K>__<p>` included), membership rows are keyed on
  `join_index`, impact codes are C3, C6, C7, C9–C13, C16–C26 sorted by number, or the one
  sentinel `none`: a student who finds a duplicate with `validate` and a grader with the
  key use one word for it, C23. Every defect that orphans an id carries `orphan_key` (the
  keys every reference to the orphan renders), equal to the `orphan_keys` entry in the
  bundle's `forge_corruption` marker. Breaking for a version-4 reader. See
  [`architecture/corrupters.md`](architecture/corrupters.md) § `defects.json`: what a
  consumer reads; consumers' view:
  [`migrations/defects-json-5.md`](migrations/defects-json-5.md), and before it
  [`migrations/typed-values-and-defects-json-4.md`](migrations/typed-values-and-defects-json-4.md).
- ✓ **Every declared defect visible in each export mode** — an export of a corrupted
  bundle renders what the bundle states, where it states it: a dangling reference its
  recorded orphan key (never a silent NULL; `reference-unrenderable` names the few cases
  with no knowable key), a tracked records-cell defect in every tape's-end snapshot and
  as a closing `r` in streams and tier-1 plays or a closing SCD-2 version, a
  same-instant tie as ordered sub-events (two `u`, two log `update`s, a zero-length
  version), a duplicated row as exactly one more output row. A marked bundle's broken
  elected key or repeated drip key gives a notice (`elected-key-duplicate`,
  `window-key-duplicate`) instead of a refusal. Clean exports are byte-identical on
  every published world (zero reconciling rows on all nine). The defect × mode table is
  the grader's answer map. Real-emit check on nhs and security-logs (emit `4a284c048`,
  THP `madvise`): 0 missing over 133,693 declared defects of the every-operation and
  packed runs in every mode, every orphan key exact, byte-identical reruns, and the
  whole-tape tier-1 play under 3.26 GiB. On forge `ed6a2f8f` (emit `65e40fad5`) every
  export of the nhs and security-logs bundles corrupted by their shipped and
  every-operation configs peaks at most 1.22 GiB and every stream at most
  1.25 GiB. A chained
  `shift_sim_time` collide, which then declared 211 `tick_collision` defects on a tick
  holding one row, is now skipped; the security-logs re-check finds 0 missing and no
  one-row collision. See
  [`architecture/defect-visibility.md`](architecture/defect-visibility.md).
- ✓ **Self-check** — every corrupt run validates its own output: a failing check no
  defect declares is a forge defect, and `corrupt` exits 1 without writing `defects.json`. A
  run may erase every row: a bundle of empty tables is legal and exports.
- ✓ **The marked bundle** — `corrupt` writes a `forge_corruption` marker into the
  `base.json` it writes and recomputes `row_census` from the written rows. On a marked
  bundle, a column an export or stream config names but the bundle lacks gives a
  `column-absent-from-corrupted-bundle` notice and the export carries on without it, in
  dimensional, source, base, streaming, incremental and playback (a tier-1 selection's
  properties and fields too); an unmarked bundle raises as always.
- ✓ **Corrupt at scale** — every DuckDB instance runs under the reader's thread cap,
  memory limit and spill directory; impact resolves in a fixed number of statements per
  operation. On forge `ed6a2f8f` and emit `65e40fad5` (THP `madvise`): on security-logs,
  all thirteen kinds at about 1 % (57,409 defects) take 44.2 s at a 2.42 GiB peak; on nhs
  the shipped `corrupt.yaml` (2,499 defects) 7.8 s at 1.15 GiB; on Cascade, the largest
  published emit, the every-operation config (29,507 defects) 58.4 s at 4.84 GiB, over the
  4 GiB bound (an open finding). A 1 % `drop_events` on security-logs took 8.45 s at
  2.24 GiB when measured by 2026-12-07.
- ✓ **Bed-world corrupt recipes** — 29 recipes on the bed world, each with its lesson,
  what `validate` reports and what `defects.json` declares. See
  [`recipes/README.md`](recipes/README.md) § Corrupters.
- ✓ **Documentation fidelity** — the base-emit writer round-trips every sidecar
  column attribute the reader models, the documentation and value-declaration
  attributes included, plus `tables[].description`: attributes follow a
  `schema_drift` rename, drop with a dropped column, and survive a retype, so a
  corrupted emit keeps its data dictionary for every corrupt→export
  composition. See
  [`architecture/documentation-channel.md`](architecture/documentation-channel.md).

---

## Output formats (writers)

- ✓ **CSV** *(Stage 2)* · ✓ **DuckDB** *(Stage 2)* · ○ **Parquet** *(Stage 3)*.
  Generic relation → file/table serializers; a writer holds no mode or schema
  knowledge. In a CSV a list, struct or map cell is DuckDB's own text, in the export's
  zone, which casts back to the column's type, and a `BLOB` cell is lowercase hex. See
  [`architecture/writers.md`](architecture/writers.md).

## Dataset comparison

- ✓ **Compare surface** — `compare_datasets()` + `fabulexa-forge compare`: an exact
  dataset-equivalence verdict (boolean + deterministic, bounded discrepancy report)
  on an actual dataset (DuckDB or CSV directory) against an authoritative expected
  forge render (DuckDB), under a forge-owned canonical form — canonical type
  families absorbing lossless representation drift (a decimal family keeps
  decimal-elected renders comparable, scale-normalized), Python-side canonical
  value encoding, a UTC-pinned compare session, multiset row comparison. No tolerances,
  no scoring; a pure two-input surface that never opens an emit. Text and
  byte-stable JSON report renderers. The deterministic-grading consumer's verdict
  surface and the shared engine for internal agreement checks. See
  [`architecture/compare.md`](architecture/compare.md).
- ✓ **Manifest row-count diff** — `diff_manifest_row_counts()` + `fabulexa-forge
  compare --manifests`: per-table row-count deltas (unchanged / changed / appeared /
  disappeared / zeroed) between a fresh render's companion manifest and the
  previously published one. Deltas are informational; a table going to zero is the
  one failure. The fleet dataset QA round's first look at a re-export. See
  [`architecture/compare.md`](architecture/compare.md) § The manifest row-count diff.

## Dataset distribution

- ✓ **Published example datasets** — `fabulexa-forge datasets list` / `datasets get
  <name>`: real producer-emitted example datasets (bundle + authored export /
  corrupt / stream configs) as self-contained packs on GitHub Releases, named by
  an authored-allowlist manifest shipped inside the wheel. `list` is fully
  offline (`--format text|json`, byte-stable JSON); `get` downloads over
  anonymous HTTPS, verifies (byte count, sha256, archive-member safety) before
  touching the target path, extracts, and prints the entry's ready-to-run
  example commands. A hygiene test pins every entry's `base_format_version` to
  `SUPPORTED_BASE_FORMAT_VERSION`, so an install can only list datasets its own
  reader opens. Packs are built by a deterministic repo-side builder
  (`tools/build_dataset_pack.py`) that loads every packed config — export,
  stream or corrupt — through its own loader, and that writes a page into every
  pack, `bundle/COLUMNS.md`, on what the columns every raw table has mean. The
  shipped catalog lists the
  eight packs of the `datasets-v14` release, base format 20: parent-child,
  ride-sharing, ride-sharing-marketplace, retail, saas-billing, security-logs, nhs
  and cascade-coffee-supply. The `datasets-v11` release holds the base format 15
  packs, for forge commits before the re-vendor (tag `base-format-15`). See
  [`architecture/datasets.md`](architecture/datasets.md).

## CLI

- ✓ `fabulexa-forge validate` *(Stage 1)* — run C1–C13, C15–C26 against an emit.
- ✓ `fabulexa-forge export` *(Stage 2)* — run an export config against an emit,
  dispatching on `config.mode` to the dimensional, source, or base engine;
  `--fmt csv|duckdb` selects delivery; a full export creates missing directories and
  refuses to write over an existing file or table; `--next` / `--from` / `--to` drive
  incremental window-at-a-time export. A CSV shows an empty text as `""` and a
  missing value as nothing; how to read that:
  [`migrations/csv-empty-texts-and-lengths.md`](migrations/csv-empty-texts-and-lengths.md). Two tables, or
  two columns of a table, whose names differ only in upper and lower case are refused in
  every mode and both formats:
  [`migrations/names-that-differ-only-in-case.md`](migrations/names-that-differ-only-in-case.md).
- ✓ `fabulexa-forge stream` *(Stage 3)* — replay the base layer as a CDC event stream;
  `--fmt jsonl|debezium`, `--sink stdout|file|kafka` (output directory for `file`,
  created when missing, refused when it holds one of the topic files; per-topic counts
  on stdout, or on stderr under the `stdout` sink;
  `--bootstrap-servers` / `FABEXPORT_KAFKA_BOOTSTRAP` for `kafka`), plus the
  shared `--base-date` / `--timezone` anchor overrides. See
  [`architecture/streaming.md`](architecture/streaming.md).
- ✓ `fabulexa-forge mixer` *(Stage 3)* — replay the base layer as a live, operator-mixable
  Kafka feed: an asyncio app that serves the FabulMixer control API (play / pause /
  re-speed the master transport; lag, rate-limit, or mute each topic mid-run) and reads
  producer-side meters back. The mixer pulls the stream engine only as far as its
  release frontier, so a topic's `backlog` meter counts what lag, rate or mute is
  holding back, and memory stays bounded however long the run. Kafka-only; `--fmt jsonl|debezium`, `--bootstrap-servers`,
  `--host` / `--port`, plus launch transport / tick flags; `--consumer` enables the
  consumer instrument (`--window` tumbling window sizes in event-time ms, `--join`
  fact/dimension topic pairings, `--consumer-group` / `--consumer-offset` for the
  Kafka group id and initial offset). Behind a `[mixer]` install
  extra composing `[kafka]`. See
  [`architecture/mixer-control-plane.md`](architecture/mixer-control-plane.md).
- ✓ `fabulexa-forge init` *(Stage 2)* — propose a candidate config from the sidecar;
  `--mode dimensional` (default), `--mode source`, or `--mode streaming`.
- ✓ `fabulexa-forge corrupt` *(Stage 4)* — `fabulexa-forge corrupt <emit_dir> --config <corrupt.yaml>
  --out <out_dir>`: apply a corrupter config, writing the broken `run.duckdb` +
  regenerated `base.json` (carrying the `forge_corruption` marker) plus `defects.json`
  (always written; no suppress flag). Exits 1, writing no `defects.json`, when its
  self-check finds a failing check no defect declares — a forge defect. See
  [`architecture/corrupters.md`](architecture/corrupters.md).
- ✓ `fabulexa-forge compare` — `fabulexa-forge compare EXPECTED ACTUAL [--tables ...]
  [--max-row-diffs N] [--format text|json]`: exact-equality verdict + discrepancy
  report on two materialized datasets; exit codes `0` equal · `1` not equal ·
  `2` input error (its own contract, distinct from the other verbs' `0/1/3`).
  `compare --manifests PREVIOUS FRESH [--format text|json]` diffs two companion
  manifests' row counts instead: `0` no table went to zero · `1` one did · `2`
  input error. See [`architecture/compare.md`](architecture/compare.md).
- ✓ `fabulexa-forge datasets` — the first verb with sub-verbs: `datasets list
  [--format text|json]` (offline catalog of published example datasets) and
  `datasets get <name> [--dir DIR] [--force]` (download, verify, extract a
  pack; prints ready-to-run example commands). Exit codes `0` success · `1`
  failure · `2` usage error. See
  [`architecture/datasets.md`](architecture/datasets.md).

---

## What this enables

- ○ Teaching datasets — ETL, SCD-2, star schema, dimensional modeling, CDC, streaming.
- ✓ Realistic data-quality corpora — corrupter-injected defects on faithful data, with
  a label-grade defect manifest (`defects.json`) as the answer key.
- ✓ ML feature-store training data — point-in-time reconstruction from `history`
  via `mode: base` + `slice_at: T`, one flat as-of-T row per record.
- ✓ Deterministic grading — a learner-built dataset judged exactly equal (or not,
  with a structured discrepancy report) against forge's own render of the same
  emit, via `fabulexa-forge compare`.
- ○ Entity-resolution / MDM workloads — multi-observer views (needs a multi-branch
  contract + multi-emit; parked).

---

## Related

| Document | Why |
|---|---|
| [`architecture/README.md`](architecture/README.md) | Design index, package layout, staged roadmap |
| [`../contract/base-format.md`](../contract/base-format.md) | The input contract these features consume |
| [`../CLAUDE.md`](../CLAUDE.md) | Principles, boundary, vocabulary |
