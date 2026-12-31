# Dimensional Exporter

**Status:** Implemented. Code is the contract — see
[`exporters/dimensional/`](../../src/fabulexa_forge/exporters/dimensional/),
[`config/`](../../src/fabulexa_forge/config/),
[`writers/`](../../src/fabulexa_forge/writers/), and
[`tests/exporters/dimensional/`](../../tests/exporters/dimensional/). Public API:
[`exporters/dimensional/export.py`](../../src/fabulexa_forge/exporters/dimensional/export.py).

The `mode: dimensional` exporter reshapes one base-layer emit into a star schema —
`dim_*` + `fact_*` tables, typed columns, SCD-2 — declaratively and
domain-agnostically. The dim-vs-fact role and the output grain are not in the base
tables and no reference-topology rule recovers them (a central dimension may point
nowhere; a terminal event record also points nowhere; a hybrid may be tracked, pointed
at, and point out), so the role and grain are author-declared (Principle #7). The emit
declares each kind's warehouse role in its type and engine-kind registries, so `init`
seeds its candidate's role from `Sidecar.role_of` and the author confirms or flips it;
the grain has no such declaration and `init` proposes it from table shape. A single
generic export config declares the output schema *and* its binding to the emit's
sources; the engine carries no domain knowledge, consumes no target-schema file, and
reads the declared role only in `init` — the export path never consults it. It reads
through the Stage-1 reader only, and reads the emit by the contract's declared record
types: its reference graph follows every reference the sidecar declares, any-kind
references included; every foreign key closes over the rows of the dimension it names,
so a split of one type into several dimensions never dangles; membership rows
are identified by their join order; predicate values are checked against the declared
domains and lifecycle states against the lifecycle registry; and a type-2 table versions
only on the tracked columns it outputs.

```
emit (run.duckdb + base.json @ the supported `base_format_version`)
   │  (reader: Emit + Sidecar; trunk-only — sole branch)
   ├─ fabulexa-forge init   ─▶ commented candidate export config (sidecar-driven)
   └─ fabulexa-forge export ─▶ build_query_specs → one QuerySpec per declared table
          dim  → SCD-2 wide (versioned-intervals) | Type-1
          fact → records grain | history point | history interval | membership grain | journey grain
          rows → where (the grain's own columns) | state (a lifecycle's states, records grain)
          FK   → labeled-edge pathfind { reference | membership | value }, closed over the destination's population
          col  → projection | dim FK | correlation key | derived | NULL-pad
                     │
                     ▼  writers (CSV via Emit.query_typed_batches | DuckDB via Emit.query_typed)
              dim_* + fact_*  (typed columns, SCD-2)
```

---

## Surface

| Module | Owns |
|---|---|
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | The two-tier config grammar (`ExportConfig`, `DimensionalConfig`, `TableDecl`, `SourceDecl`, `ColumnDecl`, `FkClause`, `DerivedSpec`, …) and its parse-time validators |
| [`config/loader.py`](../../src/fabulexa_forge/config/loader.py) | `load_export_config` — YAML → validated `ExportConfig` |
| [`exporters/dimensional/engine.py`](../../src/fabulexa_forge/exporters/dimensional/engine.py) | `build_query_specs`, `QuerySpec` — the compile entry point. `build_query_specs` takes an optional `window` and a required `base_relations: Mapping[str, str] \| None` (the full-export and windowed callers pass `None`; a dimensional `state(T)` compiles through `build_state_query_specs`, over a truncated-relation mapping — [`playback.md`](playback.md) § The compile indirection), and `QuerySpec` carries `write_mode` / `view_name` / `view_sql`, for the windowed compile path ([`incremental.md`](incremental.md)) |
| [`exporters/dimensional/warehouse.py`](../../src/fabulexa_forge/exporters/dimensional/warehouse.py) | `Warehouse` — the one place that puts a warehouse together: the declared tables, then `dim_date`, then the supplements, behind the range guard, then the query tables. `export_dimensional` asks it for the tape's end, `export_window` for a window, a shaped playback for a window or the state at T and, at open, for the list of tables, which also checks the query tables by their columns |
| [`exporters/dimensional/whole_tables.py`](../../src/fabulexa_forge/exporters/dimensional/whole_tables.py) | `WholeTables` — the tables wanted whole beside what is delivered, and what the compile stored of them |
| [`exporters/dimensional/export.py`](../../src/fabulexa_forge/exporters/dimensional/export.py) | `export_dimensional` — the full export: asks `Warehouse` for every table, refuses what the names show, writes the tables and the companion artifacts |
| [`exporters/dimensional/grains.py`](../../src/fabulexa_forge/exporters/dimensional/grains.py) | `build_grain_sql` and the per-grain SQL builders — composing the reader faithful-read, versioned-intervals and journey relations; a table's SQL is one or more ordered parts (§ Determinism and ordering) |
| [`exporters/dimensional/journey.py`](../../src/fabulexa_forge/exporters/dimensional/journey.py) | The `journey` grain's surface — its lifecycles in registry order, its `where` checks, its relation per lifecycle, and the declared values of its `lifecycle` and `state` columns |
| [`exporters/dimensional/scd.py`](../../src/fabulexa_forge/exporters/dimensional/scd.py) | `build_scd2_sql` — the SCD-2 wide reconstruction, composing the versioned-intervals derivation over `projected_tracked_props` and the reader records relation |
| [`exporters/dimensional/fk.py`](../../src/fabulexa_forge/exporters/dimensional/fk.py) | `build_fk_expr` — the labeled-edge pathfind, composing the reference-path and membership-edge derivations; `build_value_fk_expr` / `value_fk_hops` — the `via: value` edge; `find_membership_table` (delegating to the reader's membership locator) / `check_member_kind_declared` — the static member-kind check |
| [`exporters/dimensional/populations.py`](../../src/fabulexa_forge/exporters/dimensional/populations.py) | `fk_destination_population_sql` — the population an FK closes over; `state_selected_sql` / `owner_selected_sql` — the `state` and owner-key narrowings a grain and its population share; `resolve_fk_surface` — the edge's elected identity surface |
| [`exporters/dimensional/columns.py`](../../src/fabulexa_forge/exporters/dimensional/columns.py) | `build_column_expr` — the seven column source modes; `render_date_ref_expr` — the `date_ref` mode over the bare temporal and declared-parse renderers |
| [`exporters/date_dimension.py`](../../src/fabulexa_forge/exporters/date_dimension.py) | `compile_date_dimension_spec`, `stage_guarded_specs`, `check_date_refs_in_range` — the generated calendar and the range guard, called by `Warehouse` ([`date-dimension.md`](date-dimension.md)) |
| [`exporters/dimensional/lookup.py`](../../src/fabulexa_forge/exporters/dimensional/lookup.py) | `build_lookup_expr`, `check_lookup_temporal_safety` — the `lookup` mode (composing the reference-path derivation, terminal `prop__<property>`) and its type-1 temporal-safety business rule |
| [`exporters/dimensional/validation.py`](../../src/fabulexa_forge/exporters/dimensional/validation.py) | The business rules run against the sidecar before any SQL is emitted |
| [`exporters/dimensional/windowing.py`](../../src/fabulexa_forge/exporters/dimensional/windowing.py) | The one horizon-variance reading `KeyColumnsStable` and the delivery classifier share |
| [`exporters/dimensional/init.py`](../../src/fabulexa_forge/exporters/dimensional/init.py) | `generate_init_config` — the candidate-config proposer over the type, lifecycle and engine-kind registries |
| [`writers/duckdb.py`](../../src/fabulexa_forge/writers/duckdb.py), [`writers/csv.py`](../../src/fabulexa_forge/writers/csv.py) | The two output adapters; the DuckDB writer reads input through `Emit.query_typed`, the CSV writer through its batched form `Emit.query_typed_batches` ([`writers.md`](writers.md)) |
| [`errors.py`](../../src/fabulexa_forge/errors.py) | The export-pipeline error hierarchy (`ExporterError` → `ConfigError` / `ExportError` / `ExportRuntimeError`) |

## Boundary

- **Input.** An open `Emit` (trunk-only — sole branch) and a validated `ExportConfig`
  whose `mode` is `dimensional`. The engine consumes no target-schema file and no
  domain knowledge.
- **Output.** One `dim_*` / `fact_*` table per declared table, written either as a
  directory of `<table>.csv` files (`fmt='csv'`) or a single `.duckdb` file holding
  every table (`fmt='duckdb'`). The two output shapes are why `out` is a directory for
  CSV and a file for DuckDB.
- **Supplements.** `export_dimensional` takes the resolved supplement set
  beside the overlay (`supplements: Sequence[ResolvedSupplement]`, empty when the
  config declares none — [`supplements.md`](supplements.md)) and hands it to the
  warehouse, which compiles each supplement to a `QuerySpec`
  (`compile_supplement_specs`) after the plan compile and appends the specs after
  the declared tables in declaration order. They flow through the same write
  dispatch and companion write. Before any write `export_dimensional` runs the
  source-is-output gate over the invocation's planned output paths and validates
  the overlay's `table:` slots against the union of plan and supplement names (the
  `check_names` it gives the warehouse). A supplement is not a kind: it is
  neither an `fk` target nor a `lookup` source, takes no key election, and no
  `render:` / `derived:` election reaches it.
- **Date dimension.** With `date_dimension` declared, the warehouse compiles the
  generated calendar to a `QuerySpec` after the plan compile
  (`compile_date_dimension_spec`) and puts it after the declared tables and
  before the supplement specs; the overlay's `table:`
  slots and the source-is-output gate read the union of plan, `dim_date`, and
  supplement names. The range guard (`check_date_refs_in_range`) is the last
  pre-write gate — after the plan compile, the calendar compile, the supplement
  gates, the source-is-output gate, and the overlay check — so every
  declaration-level refusal surfaces before a data probe runs
  ([`date-dimension.md`](date-dimension.md)).
- **Query tables.** An author's `query_tables` come last, in config order
  ([`exporters/query_tables.py`](../../src/fabulexa_forge/exporters/query_tables.py);
  the design is [`pending/query-tables.md`](pending/query-tables.md)). Their names are in
  the overlay check and the source-is-output gate like all others. Before these
  (`plan_query_tables`) every query is checked against empty tables of the columns and types
  that it will read: what the columns show is refused before a table is built. The warehouse
  describes those tables for it (`table_columns`), registering what each reads immediately
  before; in a portion or an ask that builds the truncated tape's relations, which the tables
  need anyway. While DuckDB describes or runs an author's text, a table of the bundle named in
  it does not exist ([`reader.md`](reader.md) § Three read surfaces); a type or function of a
  DuckDB extension is refused on every machine (§ DuckDB resources there). The queries
  run after the range guard, so none is run for an export that is refused anyway.
  `compile_query_tables` gets each table that a query reads or links to, whole, and builds
  them first, so that what fails there is told of the declared table. Each query
  runs once, in order, on one thread, its answer a staged relation, and its key is counted;
  last, the links are. Every refusal is a `QueryTableRefused` that names the table, before
  anything is written. On a marked bundle the plan settles which query tables there are, and
  most refusals are notices (§ Over a corrupted bundle).
- **Whole tables.** The warehouse has what its query tables read or link to compiled
  *whole* (`WholeTables`), as it stands at the moment exported, whether it delivers them
  whole, as a window's changes, or not at all. Such a table's rows are stored once, as
  staged relations of that moment ([`reader.md`](reader.md) § Three read surfaces), and
  the key count, the range guard, the changes and the write read them there, so the
  table's own query runs once. A table in several parts is stored part by part, since
  a window's changes are ordered within each, and handed out as one SELECT over the
  parts in order. The key of a table that is only wanted whole may repeat, for that is a
  rule of delivering by key. A table that a query reads beside `dim_date`
  (`read_beside`, by way of other query tables too) is held to the calendar whole,
  delivered or not, once for all that is made of it: a join would drop a row outside the
  range without a word. Any other is held to it as it is delivered. Without a query table nothing more is stored.
- **Reader-first; authors no base-table SQL.** Every table and column fact flows from
  the `Sidecar`; the engine hard-codes no column list and opens `run.duckdb` only
  through `Emit`. The engine **names no base table in SQL it authors** — it composes
  the reader's faithful-read builders and the derivations layer's interpretive
  relations (§ Composition) and applies a representation step over them. The writers
  read each `QuerySpec` through `Emit.query_typed` or `Emit.query_typed_batches` — never a raw connection —
  and own only their *output* target.
- **Forbidden imports.** No dependency on the bundle's producer; the vendored
  `contract/` is the only coupling.

## Semantics

### Composition: the format authors no base-table SQL

The engine reshapes by **composing relations it does not author**, then representing
and writing them. It speaks in kinds and properties; the reader and the derivations map
those to physical base tables. Every base-table read the format performs is one of:

| Read | Tier | Composed relation |
|---|---|---|
| records grain | interpretive | `build_records_row_ordinal_sql` — every records row with the fold spine's row ordinal ([`derivations.md`](derivations.md) § The row-state-events derivation) |
| `history_point` | faithful | reader `build_history_relation_sql` |
| membership grain | faithful | reader `build_membership_relation_sql` |
| `history_interval` / SCD-2 wide | interpretive | `build_versioned_intervals_sql` — one tracked property → interval grain, many → SCD-2 |
| `journey` | interpretive | `build_journey_sql` — one relation per lifecycle over its state and run |
| a `state` selector | interpretive | `build_state_selected_at_sql` — the record ids selected at the horizon, as a semi-join |
| FK reference path / `lookup` | interpretive | `build_reference_path_sql` — terminal `record_id` (with `resolved_index` / `resolved_exists`) for FK, `prop__<property>` for `lookup`; one row per anchor records row on a records grain, one per `record_id` elsewhere |
| FK membership edge | interpretive | `build_membership_edge_sql` — one row per `(owner, member)` |

The engine embeds each builder's `SELECT` as a subquery, `LEFT JOIN`s the interpretive
resolution relations on `record_id` — on `(record_id, row_ordinal)` where a records
grain reads a reference path per records row — and applies its representation step over the
composition: renames, anchor rendering ([`anchor.md`](anchor.md)), per-source-type
`CAST`, `value_map`, ordinal, NULL-pad, and the total `ORDER BY`. "The format names no
base table" is a property of *authorship* — the base-table name appears only inside an
embedded reader or derivation relation, never in SQL the engine writes. The reader builders are faithful
([`reader.md`](reader.md)); the version and resolution relations are interpretive
([`derivations.md`](derivations.md)).

### The two-tier model

A config declares the output star schema and its binding in two tiers. The **table
tier** — per table, a grain source, a `role` (dim/fact), an SCD class (dims), a
`key`, and a column list — is author-declared and irreducible: role and grain cannot
be inferred (Principle #7). The **column tier** is mostly inferable; `init` proposes
it and the author confirms.

A column declaration carries **exactly one** source mode:

| Column mode | Meaning | Resolves to |
|---|---|---|
| `from: <src>` | Projection of a source column | `prop__<p>`, `elem__<f>`, `member__<f>__id`, `record_id`, `active`, … read directly off the grain |
| `fk: {to, via, …}` | Dim foreign key | A labeled-edge pathfind to the target dim's grain `record_id` |
| `date_ref: {source} \| {from, format} \| {scd_window}` | Calendar key | An `INTEGER` `yyyymmdd` key into the generated `dim_date` — a structural instant's local date in the anchor zone, a parsed date string, or (on an `scd: type2` table only) the local date of the version-window bound ([`date-dimension.md`](date-dimension.md)) |
| `correlation: <src>` | Degenerate correlation key | A reference-id column projected + renamed, **no** dim join |
| `derived: <spec>` | Computed column | ordinal / value-map / anchored timestamp / SCD window |
| `null: true` | NULL-pad | A constant **typed** `CAST(NULL AS VARCHAR)` for a target column the emit cannot fill |
| `lookup: {property, to, path}` | Type-1 record-attribute enrichment | A `prop__<property>` value projected from a related (or own) record's `records__<kind>` row, reached by a zero-hop self-join or the reference-edge pathfind (§ Lookup) |

A NULL-pad is `CAST(NULL AS VARCHAR)`, never a bare `NULL`: a typed all-NULL column is
what the DuckDB writer's Arrow path needs — a bare `NULL` is the untyped-object column
that trips the `register` failure the Arrow path exists to avoid. The exporter reads
no target schema, so it does not infer the column's intended type (Principle #7);
every pad is `VARCHAR` and any retype is a downstream concern.

Field shapes are defined by the Pydantic grammar in
[`config/models.py`](../../src/fabulexa_forge/config/models.py); the meaning of each
field is the semantics below.

### Grain sources

The base format is exhaustively four table categories plus sidecar metadata, so the
grain set is fully enumerable. One row of an output table corresponds to one row of
its grain source:

| `grain` | One output row = | Required source fields | Timestamp column(s) available | FK anchor record |
|---|---|---|---|---|
| `records` | one `records__<kind>` row | `kind`; optional `where`, optional `state` | `last_mutation_sim_time` (always), any `prop__<t>` | the grain record (kind = `kind`) |
| `history_point` | one matching `history` change event | `kind`, `property`; optional `where: {value: …}` | `sim_time` | the changed record (`record_id`, kind = `kind`) |
| `history_interval` | one occupancy interval (LEAD-windowed) | `kind`, `property`; optional `where: {value: …}` | `sim_time` (interval start), `lead_sim_time` (interval end = `LEAD(sim_time)`, `NULL` on a series' last row) | the changed record |
| `membership` | one membership-binding interval | `kind`, `property`; optional `where` | `joined_sim_time`, `left_sim_time` | owner record (`record_id`, kind = `kind`) **and** bound member (`member__<f>__id`) |
| `journey` | one interval a record holds one state of one run of one lifecycle (§ The journey grain) | `kind`, `lifecycles`; optional `where` | `sim_time` (interval start), `lead_sim_time` (interval end) | the record |

`where` on a `records` grain is how one kind splits into several output tables: a
predicate `{prop__decision_type: ed_arrival}` selects one slice of a kind into one
named table. It may key on any column of the records table but a `slice_only` one and a
lifecycle's state column, named verbatim as the relation renders it — so `origin` is the
contract's `origin` column even on a type whose author property `origin` renders as
`prop__origin`. A kind that splits by where its records are in a lifecycle splits by
`state` (§ Selecting rows: `where` and `state`).

A membership grain's source (`{grain: membership, kind, property}`) locates its table
by the sidecar entry whose `category` is `membership`, whose `record_kind` is `kind`
and whose `property` is `property` — never by matching a table name — the same locator
every membership edge reads (§ Foreign keys).

### Selecting rows: `where` and `state`

A table selects rows with the cross-mode grammar: `where` keyed on the grain's own row,
and on the `records` grain `state` keyed on a lifecycle. The value forms (a value, a
list that may name `null`, `{not_in: …}`) and the side each key reads are
[`row-predicates.md`](row-predicates.md)'s; the check every value meets at load is
[`selection-spine.md`](selection-spine.md)'s. A list is what projects several values of
one column into one named table: `{prop__decision_type: [ed_arrival, triage,
ed_assessment]}` yields the domain's own grouping, a clinical-process dataset spanning
several decision types. Per grain:

| Grain | `where` keys |
|---|---|
| `records` | any records column except `slice_only` ones and `prop__state__<L>` |
| `history_point`, `history_interval` | `value`, checked against the history property's own declaration |
| `membership` | `elem__<f>`, `member__<f>__kind`, `member__<f>__id` of the membership row; and the **owner's** creation-constant columns (`prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>`), read through the parent lookup |
| `journey` | `lifecycle`, `state`, `run` |

On the interval grains a `where` narrows the intervals after they are formed: a series
`a, v, b, v` under `where: {value: v}` keeps two intervals, the first ending at the
change to `b`. So the table is the time spent in `v`, and no kept interval stretches over
a value the predicate dropped.

`state: {<lifecycle>: <states>}` on a `records` grain holds the records whose state is
admitted at the table's horizon — the tape's end for a one-shot export, the window's
cutoff under a drip. On a type-2 dimension it picks which *records* version: every
version of a selected record renders. Its reading over time, and why the state column
itself is refused as a key, are [`state-selection.md`](state-selection.md)'s.

### Projectable columns per grain

`from:` and `correlation:` read a column **directly off the grain source** — there is
no cross-table `from:`. Reaching a record's other attributes — its own properties
absent from a history/membership grain, or another kind's — is never a bare projection:
a `lookup:` projects a type-1 attribute value (§ Lookup), and an `fk:` resolves to a
dim's `record_id`.

| `grain` | Projectable columns (`from` / `correlation`) |
|---|---|
| `records` | `fork_path`, `record_id`, `presentation_id` (when the emit carries one), `created_sim_time`, `active`, `deactivated_at`, `last_mutation_sim_time`, `record_index`, `origin`, `origin_number`; every `prop__<p>` of the kind, and each reference property's identity siblings (`ref_index__<p>`, plus `ref_kind__<p>` for an any-kind reference) |
| `history_point` | `fork_path`, `kind`, `record_id`, `property`, `sim_time`, `value` |
| `history_interval` | the `history_point` surface **plus** the virtual `lead_sim_time` (the engine's `LEAD(sim_time)` interval end; `NULL` on a series' last row) |
| `membership` | `fork_path`, `record_id`, `join_index`, `joined_sim_time`, `left_sim_time`; every `elem__<f>` element-field column; each reference field's `member__<f>__kind` / `member__<f>__id` pair |
| `journey` | `fork_path`, `record_id`, `lifecycle`, `state`, `run`, `sim_time`, `lead_sim_time` (§ The journey grain) |

`lead_sim_time` and the `journey` grain's own columns are the only non-sidecar entries;
every other column is one the sidecar lists for that grain's table. A `from:` naming anything outside its grain's
surface is a `ProjectionColumnExists` failure.

**The surface is sidecar-resolved, not a fixed list.** Each row above spells out the
shape the base-format contract guarantees for that grain, but the check itself is
"does the sidecar declare this column on the grain's table?" — so identity and
lifecycle columns project like any other, and a producer's additional columns (e.g.
opt-in provenance) become projectable without a change here. Read the emit's sidecar,
not this table, for what a *particular* emit offers.

**Projecting a column is not the same as anchoring on it.** A column being projectable
via `from:` does not make it a legal `derived: {timestamp: {source: ...}}` source: the
timestamp-source set is a separate, narrower per-grain set (§ Timestamp source and the
runtime anchor). The two surfaces genuinely differ — an author who can read a column
raw may still be refused when asking to render it as wallclock.

### Contract-added columns

Each column the contract adds beside author properties presents through an existing
column mode; none has a mode of its own:

| Column | Presentation |
|---|---|
| `origin` | projectable, a `where` key (domain-checked), relabelled by `derived: value_map`; never parsed. A published config never projects it ([`origin-columns.md`](origin-columns.md)) |
| `origin_number` | projectable; key-eligible (set once at creation) |
| `record_index` | projectable; key-eligible; the key `init` proposes for a dimension |
| `ref_kind__<name>` | projectable, a `where` key (domain-checked); key-eligible iff its sibling `prop__<name>` is `constant`; refused on a type-2 table when its sibling is tracked |
| `ref_index__<name>` | projectable; key-eligible iff its sibling is `constant`; refused on a type-2 table when its sibling is tracked |
| `join_index` | membership grain: projectable, key-eligible, the grain's order |
| `prop__state__<L>`, `prop__run__<L>` | payload, always tracked: versioned on a type-2 dimension, the slice value on a records fact; together the `journey` grain's series; the state column selects rows only through `state` |
| `prop__entered__<L>` | payload; refused wherever read while its class is `slice_only` (its default) |
| `prop__<link>` (a parent link) | a fixed reference to the parent type: an `fk` or `lookup` edge, `constant`, so `lookup` may traverse it |
| capacity and booking `prop__` columns | payload, by their declared temporal pair; `prop__capacity__queue` is a fixed reference to `engine__queue` |
| membership tables of engine-written collections | ordinary membership grains and edges |

**An identity sibling takes its sibling's class.** `ref_kind__<name>` and
`ref_index__<name>` carry no temporal class of their own, and the contract says each
changes only with its `prop__<name>` sibling. Every reading that asks a class —
`slice_only` refusal, `lookup` hop constancy, the windowing reading — asks the
sibling's: a read of either column whose sibling is `slice_only` is refused under
`SliceOnlyColumnRefused`, naming both columns; either column is horizon-invariant
only when its sibling is `constant`.

An origin entry's `copies` map is not read — the copied values are already in their
columns — and an `ids_of_kind_in` element field (an `elem__` column naming eligible
ids) is not resolved: it projects its text verbatim, as any element field does.

### Role and SCD class

`role` is author-declared (`dim` | `fact`); `scd` is declared only on dims.

| Role + SCD | Output | Reconstruction |
|---|---|---|
| `dim`, `scd: type2` | One row per record-version | SCD-2 wide via `LEAD` over `history` (below) |
| `dim`, `scd: type1` | One row per record (current state) | Direct projection of `records__<kind>`, narrowed by `where` / `state` |
| `fact` | One row per grain-source row | Per-grain (above) |

A Type-1 dim over one slice of a kind (`dim_consultant` from `staff` where
`prop__grade: consultant`) uses a `records` grain with a `where` on the column
that separates the slice.

### SCD-2 wide reconstruction (the versioned-intervals primitive)

For an `scd: type2` dim, version boundaries are the distinct `sim_time`s at which a
**history-tracked column the table projects** changes, and nowhere else. A tracked
column is projected when some column of the table carries it as its single source
(`resolve_carried_source_column`: `from`, a `derived` value rendering, an instant- or
parse-shape `date_ref`); a `where` key, a bound-shape `date_ref`,
`derived: scd_window` and `null` project nothing. A tracked column of the kind that the
table does not project — a lifecycle's `state__<L>` or `run__<L>`, an author property
left out, a capacity column — starts no version. The engine composes the
versioned-intervals derivation (`build_versioned_intervals_sql`,
[`derivations.md`](derivations.md)) over the dim's kind and that projected set
(`projected_tracked_props`): the derivation supplies one row per
`(record_id, version)` with `version_start` / `version_end` (raw ns; `version_end`
`NULL` on the last version) and each tracked `prop__<p>` as its as-of value at
`version_start`, read through the shared window carry row-state-events also reads
([`derivations.md`](derivations.md) § The as-of rule). This is the single interval
primitive the `history_interval` grain also composes — one implementation, two
consumers. On a corrupted `history` the versions follow the as-of rule: a `NULL`
written after creation is carried as `NULL` (never hidden behind an earlier value).
Rows tied at one instant expand into one version per tied state, in the tie order
(NULLs first, then non-NULL values in descending `VARCHAR` order, so the as-of winner
is last; [`derivations.md`](derivations.md) § The versioned-intervals derivation):
versions 1…*k*−1 at the instant are **zero-length** (`valid_from` = `valid_to`), and
the last runs to the next boundary carrying the winner, the value every snapshot at
that instant reads. A `tick_collision` therefore shows as a zero-length version, and
a type-2 table, base, and every windowed export agree with the source event log. The
dim's `source.where` reaches the derivation as its `records_filter`; its `state` narrows
the versioned relation to the selected records.

Within one property's series consecutive `history` values always differ on a
conformant emit (the contract makes a value-unchanged write a no-op), so every boundary
changes at least one projected column's source value — with three exceptions the mode
removes. A tracked any-kind reference presents per version as the id portion of its
`<kind>:<id>` history value (below), and `record_id` is unique only within a kind, so a
change from `order:x1` to `customer:x1` is a real history change whose presented id
does not move. And on a corrupted bundle an exact duplicate `history` row
(`duplicate_rows` on `history`) is a tie of two equal values, whose second version
repeats the first. And where every column that reads a JSON property publishes it under
`json_keys.keep`, the table presents its kept keys, and a write to a left-out key moves
none of them. The mode **merges**: a version whose presented source value of
every projected tracked column (the id portion for an any-kind reference, the kept text
for a property published by key, the history value otherwise; `NULL` equal to `NULL`) equals the previous version's of the same
records row is dropped, and each remaining version ends where the next remaining one
starts. Like the id split, the merge is a representation step over the versioned
relation, not a change to the derivation. It is composed on every type-2 table that
projects a tracked column and compares unrendered source values, so on a conformant emit it
drops only the any-kind and the left-out-key cases. Columns that read one property under
different `keep` lists compare on the union of their keys, and one column that reads it
without `keep` restores the raw comparison (`scd2_kept_keys`;
[`json-keys.md`](json-keys.md)). An exact duplicate tick therefore merges away in a type-2
table and shows in a `history_interval` fact as a zero-length row; a collision of two
different values survives as a zero-length version, unless it repeats the version before
it. No two consecutive versions of one records row carry the same source value in every
projected tracked column. Sameness is judged on source values, never on rendered output
(§ Invariants 13).

A type-2 table that projects no tracked column has no version boundaries and is
refused at load (`Scd2NeedsHistory`, § Validation Rules); `scd: type1` carries the
same columns once per record. Under the truncated tape the derivation reads `history`
truncated at the horizon, and a version starts at a change instant fixed once on the
tape while the merge reads only the version before, so the versions at a horizon T are
a prefix of those at every later horizon, each with the same `valid_from`.

**The closing version.** A type-2 dimension is state a consumer materializes from
versions, so it closes with the records cells wherever they disagree with `history` at
the tape's end. Per records row whose cells disagree with its as-of values at
`slice_at` (inclusive) on the **dimension's projected tracked columns** — the typed
disagreement rule ([`derivations.md`](derivations.md) § The row-state-events
derivation): the `history` value cast to the sidecar type, `IS DISTINCT FROM` the
cell, an uncastable value disagreeing — the table carries a **closing version** from
`slice_at` carrying that row's cells. It is a boundary at `slice_at` ranked after every
`history` row there: the version current at `slice_at` ends at `slice_at`; a version
already starting at `slice_at` is followed at its next tie ordinal (a zero-length
version); the closing version runs to the version a post-slice `history` row starts,
else it is open-ended. A record with no `history` row for the projected columns (an
`insert_rows` phantom) gets the closing version alone, from `slice_at`. The comparison
is with the as-of values at `slice_at`, not with the last version, so a post-slice row
never inverts an interval, and a version output and an event output reconcile the
same rows (the streaming and tier-1 `r`, [`playback.md`](playback.md)). A conformant
emit's cells equal the latest pre-slice `history` value (C6), so no clean dimension
carries one. A `history_interval` fact never reconciles: its intervals are the series'
own. The one-shot export reconciles at the physical `slice_at`; a drip window and a
tier-2 `state(T)` reconcile at the truncated tape's `tape_end`, which is `None` below
`slice_at`, so only a window or ask whose horizon passes `slice_at` carries a closing
version ([`incremental.md`](incremental.md)). The closing version is later than every
earlier version, so the prefix property holds.

**Versions per records row.** The versioned relation of a type-2 table is per records
row, keyed `(record_id, row_ordinal)` by the fold spine's numbering
(`build_records_row_ordinal_sql`; `row_ordinal` is 1 on every row whose `record_id` is
unique): each copy of a duplicated record carries the record's versions, its own
static columns and its own closing version, and the merge partitions per records row,
never across copies. Rows order `(record_id, version_start, tie_ordinal, row_ordinal)`.
`row_ordinal` and `tie_ordinal` are never output columns.

The disagreement relation and the row numbering are composed on every type-2 table that
projects a tracked column, clean ones included: a clean type-2 dimension reads its
`records__<kind>` table several times where a per-record read would read it once (nhs
dimensional's peak 0.33 → 0.40 GiB, under the 4 GiB bound; the cost and its named
remedy are [`derivations.md`](derivations.md) § Forward constraints).

A version whose `history` value the column's declared type cannot read (`mutate_cells` on
`history.value`) carries `NULL`, counted by `history-value-uncastable`. Boundaries come from
the text, so two different unreadable values are two versions, and where the value is the
latest the closing version restores the cell
([`declared-types.md`](declared-types.md) § Reading a `history` value).

Tracked and **static** (untracked) columns split **purely from the sidecar**:
`ColumnSpec.history_tracked` is read per column — `True` is tracked, `False` is static,
and a projection-introduced column (no upstream property) is never tracked. The flag is
**authoritative over `history` contents**: a column marked `history_tracked: true` that
never changed has no `history` change points and reconstructs to a single version —
`valid_from` at the record's first appearance, `valid_to` `NULL`, spanning the whole
run. The flag, not the emptiness of `history`, decides type-2 membership.

The split is **flag-only**: a flag-absent emit is refused at validation
(`Scd2NeedsHistory`, § Validation Rules), never reconstructed by `history`-table
inference. The flag is the authoritative SCD-class source; inference has a
false-negative tail — a type-2 property with no post-creation change contributes no
history rows yet is still type-2 — so reading the flag and failing fast without it is
the one policy shared with the `lookup` gate.

The tracked `prop__<p>` values come from the versioned-intervals derivation; each
**static** column comes from the records relation with the fold spine's row ordinal
(`build_records_row_ordinal_sql`) `LEFT JOIN`-ed on `(record_id, row_ordinal)` and
projected with its per-source-type `CAST` in the representation step, so each copy of a
duplicated record shows its own static columns. The `valid_from` /
`valid_to` output columns are `derived: { scd_window: … }`, optionally
electing a temporal rendering via the object form (§ Derived columns); an
elected `date` collapses same-day versions to `valid_from = valid_to` at
date grain (the underlying raw-ns bounds and version ordering are
unaffected), and the open interval's `NULL` `valid_to` stays `NULL` under
every election.

**The type-2 column-mode surface.** A column mode is legal on a `scd: type2`
table iff it is a **pure per-row value function** — a function of one row's
source value, with no cross-row read and no grain-surface semantics. The row
surface that supplies the source value follows the source's class: a
history-tracked `prop__<p>` reads **per version** from the versioned
reconstruction's cast value; every other source (an untracked property, a
structural column, a projection-introduced column) reads **per record** from the composed records relation — a per-record value
repeats identically across one record's version rows.

| Column mode on a type2 table | Value semantics |
|---|---|
| `from` | The row surface's value per the source class above |
| `null` | A typed `NULL` |
| `derived: scd_window` (bare or object form) | The version bounds, optionally elected |
| `date_ref: {scd_window}` | The calendar key of a version bound's local date — the version relation's `version_start` / `version_end` through the `date` election and `date_key_expr`, the same input `derived: scd_window` reads ([`date-dimension.md`](date-dimension.md) § The `date_ref` column mode) |
| `derived: timestamp` / `date_parse` / `value_map` / `decimal` / `duration` / `bool_parse` / `json_keys` / `date_ref` (instant or parse shape) | The rendering authority's output for the row surface's value — per version for a tracked source, per record otherwise |

References read per version as follows:

| Column on a type-2 table | Per-version value |
|---|---|
| tracked fixed reference `prop__<name>` | the history value: the target id |
| tracked any-kind reference `prop__<name>` | the id portion of the history value — the text after its first colon, the whole text of a value with no colon — so a version row carries the same form as the records column; the split is the truncated tape's, one shared helper (`split_any_kind_history_value`) |
| `ref_index__<name>` or `ref_kind__<name>` whose sibling is tracked | refused (`Scd2TrackedSiblingRefused`): history carries no per-version value for it, and a per-record read would stamp the slice value on every version |
| `ref_index__<name>` or `ref_kind__<name>` whose sibling is untracked | per record, as any untracked source |

The history grains present `history.value` as its property's declared type
(`read_history_value`): a BIGINT property's `value` is a `BIGINT`, a DOUBLE one's a `DOUBLE`,
and a text the type cannot hold is `NULL`, counted by a `history-value-uncastable` notice for
each column that carries it ([`declared-types.md`](declared-types.md) § Reading a `history`
value). On a clean bundle a BIGINT's and a DOUBLE's CSV cell is the producer's text byte for
byte; every other type prints as its records cell does (a BOOLEAN `True`, a zoned value in the
export's zone). The grain keeps the text beside the typed value, never as an output column, for
the count and the same-instant tie order. A tracked any-kind reference is `VARCHAR`, so it is
the contract's `<kind>:<id>` form, on both grains alike; the id split is a representation step
over the versioned relation, so the derivation keeps one output for every consumer.

`fk`, `correlation`, `derived: ordinal`, and `derived: elapsed` are refused
(`Scd2ColumnModeSupported`, § Validation Rules), as is `lookup`
(`LookupColumnSafety`, § Lookup) — each is a cross-row or grain-surface read,
not a value rendering, and a version-grain answer for it is not defined
(§ Boundaries). A `slice_only` source is refused by the export-wide
slice-only surface (`SliceOnlyColumnRefused`, [`slice-only.md`](slice-only.md)),
on type2 exactly as elsewhere.

Per-version rendering is the same election applied per row:

- **Source-class-blind rendering** (§ Invariants). The derivation serves
  tracked values as codec `VARCHAR`; the build casts each version's value to
  the sidecar declared type — the same representation step the tracked
  `from` path performs — before handing it to the rendering authority, so a
  tracked value renders byte-identically to the same value at any other
  attach site (a mode table, a `changes` entry, a streaming after-image).
- A version whose value is `NULL` (pre-first-assignment versions, including
  the creation row of a genesis-null property) renders `NULL` of the output
  type — the NULL rule, applied per version.
- The export-time guards range over **every version's value**: a decimal
  overflow, a strict-parse failure, or a JSON payload violation in a
  historical version fails the export loudly, not only one in current state.
- Adjacent versions whose rendered values collide (`4.801` / `4.804` →
  `4.80` under `decimal: [5, 2]`) both emit, values identical — version
  boundaries derive from raw history change points and the merge reads
  source values, so a rendering never merges, suppresses, or renumbers a
  version row (§ Invariants 13; the posture the `scd_window` date election also
  takes). `json_keys.keep` is no rendering in this sense: it decides what the
  column contains, and so what the merge compares.

**One compiler.** A derived column on a type2 table compiles through the
same per-column builders the records grain uses (`build_timestamp_expr` /
`build_date_parse_expr` / `build_value_map_expr` / `build_decimal_expr` / `build_partial_expr` /
`build_json_keys_expr`), handed a source expression per the source
class by `build_scd2_column_expr_flag`
([`scd.py`](../../src/fabulexa_forge/exporters/dimensional/scd.py)). The
type2 surface introduces no election site or rendering authority of its own,
so the anchor requirement, DST posture, precision, tie and overflow rules,
and mismatch errors are one contract across grains and source classes; for
an untracked source the rendered SQL is byte-identical to the records
grain's modulo alias. Examples:
[`test_scd2_renderings.py`](../../tests/exporters/dimensional/test_scd2_renderings.py).

A type2 dim *is* a records-grain table, so a `derived: timestamp`'s `source`
domain is the records-grain domain — the records category's instant-carrying
structural columns plus time-valued properties, tracked ones included, with
`TimestampSourceAvailable` applying as it does anywhere else. An unelected
`derived: timestamp` with no resolved anchor renders the raw ns integer;
any explicit election without an anchor is refused at validation
(`TemporalRenderRequiresAnchor`).

### Foreign keys — the labeled-edge pathfind

An `fk` column names a **destination dim table**; the engine finds the **path** over
the sidecar reference graph from the grain's anchor record to a record of the
destination dim's source kind. The same engine resolves three edge types:

| `via` | Edge | On a `records`/`history` grain | On a `membership` grain |
|---|---|---|---|
| `reference` | a reference hop: a `prop__<x>` column and one kind it declares (below) | Pathfind from the grain record's kind to the dim's source kind, joining each hop on `prop__<x> = records__<next>.record_id`. Multi-hop allowed (e.g. `admission → spell → patient`). | Pathfind from the **owner** record (`record_id`, kind = source `kind`) outward |
| `membership` | a membership table's `member__<f>__id`, reference field `<f>` named by `member_field` (inferred when the table has one reference field) | Locate the grain kind's membership table for `property` (inferred when the kind owns one collection), join on `record_id = grain.record_id` plus the `where` predicate over the membership row's columns, take `member__<member_field>__id` whose `member__<member_field>__kind` = the dim's source kind | The binding **is** the grain; project `member__<member_field>__id` directly (already narrowed by `source.where`) |
| `value` | the reference the history row's own `value` holds (§ The history value's edge) | On a `history_point` or `history_interval` grain over a reference property only | Refused (`FkValueNotReference`) |

On a `journey` grain an `fk` anchors on the record, as on the history grains.

**The reference graph.** Built from the sidecar alone, never the data. Each records
column `prop__<x>` that declares a target contributes **hops** — a hop is a column and
the one kind it lands on:

| Column declares | Hops | Join of one hop from row `a` to `records__<k>` row `t` |
|---|---|---|
| `references: k` (an author reference, a parent link, or a fixed reference to an engine kind) | one, to `k` | `t.record_id = a.prop__<x>` |
| `references_kinds: [k1, k2, …]` with `references_kind_column: ref_kind__<x>` (an any-kind reference) | one to each `ki` | `t.record_id = a.prop__<x>` and `a.ref_kind__<x> = 'ki'` |
| `references_kinds: []`, or neither attribute | none | — |

Every hop joins on `record_id` within one records table, and every hop target is read
one row per `record_id`, so a path stays fan-out-free on any bundle: an anchor row
resolves to at most one target. Where a duplicated target's copies disagree on the
next hop's cell (an any-kind hop: its kind cell, then its id cell) or on a lookup's
terminal value, the least value in `VARCHAR` order is read, `NULL`s last — the as-of
tie rule (§ Over a corrupted bundle). A row whose any-kind column names a different
kind than the hop's resolves `NULL` on that hop, as a membership edge's row of another
member kind does. Path finding enumerates the non-cyclic hop sequences (a kind visited
at most once per path) from the anchor kind to the destination kind; two paths differ
when any hop differs in column or in kind. Equal kinds give the zero-hop path; exactly
one path is taken; several with no `path` hint, or none, are refused
(`ReferencePathResolvable`) — several naming every candidate, each hop written `prop__<x>` or `prop__<x>→<kind>`. The slice-only
hop check, `lookup`'s constancy gate and the windowing reading advance along a path by
each hop's target kind and read each hop's `prop__` column's class.

**Locating a membership table.** A membership edge, like a membership grain, locates
its table by the sidecar entry whose `category` is `membership`, whose `record_kind`
is the edge's **owner kind** and whose `property` is the edge's `property` — never by
table name. A reference field `<f>` is a membership column `member__<f>__kind` carrying
`references_kinds`, paired with `member__<f>__id`. The owner kind and the **member
kind** the edge needs depend on its form:

| Edge form | Owner kind | Member kind |
|---|---|---|
| `via: membership` on a records or history grain | the anchor kind | the destination kind (the dim's source kind) |
| `via: membership` on a membership grain | the anchor kind (the grain's owner) | the destination kind |
| point-in-time (`as_of`) | the destination kind | the terminal kind of `member_path` (the anchor kind when `member_path` is empty) |

`property` absent takes the owner kind's sole collection; a kind owning several (every
lifecycle-bearing type owns `roles__bound` and `roles__output`) is refused, naming them.
`member_field` absent takes the sole reference field; several or none are refused. A
member kind outside `member__<f>__kind`'s `references_kinds` is refused statically —
the edge could never land, decided from the sidecar with no data read
(`MembershipEdgeResolvable`).

The membership edge carries no contract-fixed field names beyond its structural
columns (`fork_path`, `record_id`, `join_index`, `joined_sim_time`, `left_sim_time`);
every other column is an `element_schema` field the scenario author named (contract
§ Membership).
The binding's label column is whatever the author called it, so the author selects
bindings with a `where` predicate over the membership row's actual columns (`elem__<f>`,
`member__<f>__kind`, `member__<f>__id`), as `where: {elem__role_name: surgeon}`. The
engine verifies the edge lands on the destination dim's source kind by matching
`member__<member_field>__kind` against that kind — so the author need not restate the
member kind, and (because member kind is per-row) rows whose member kind differs
do not join and emit `NULL` rather than a fabricated value. No 1:1 role→kind mapping
is assumed.

The engine authors neither edge's SQL. A `via: reference` FK composes the reference-path
derivation (`build_reference_path_sql`, terminal `record_id`); a `via: membership` FK
composes the membership-edge derivation (`build_membership_edge_sql`,
[`derivations.md`](derivations.md) § The reference-resolution derivations). The
engine `LEFT JOIN`s each under a per-column alias and projects `resolved`:

- **Reference path.** On a records grain over the anchor kind the relation is one row
  per anchor records row, joined on `(record_id, row_ordinal)`, and each copy's first
  hop reads that copy's own reference cells, so each copy of a duplicated anchor renders
  its own reference. On a history or membership grain the anchor is read one row per
  `record_id`, like any hop, joined on `record_id`. The `record_id` terminal is the id
  the last reference cell names, read on the row that holds it whether or not a target
  row exists (the last hop's target is not joined for it), beside `resolved_index`, the
  `ref_index__` cell next to that reference column, and `resolved_exists`, whether a
  target row matched. reference-path is fan-out-free.
- **Membership edge.** One row per `(owner, member)`: the owner's rows that pass `where`
  and name one member collapse to one, carrying that member's least `join_index`, the
  first time it joined, as the edge's order. So an owner holding one member in several
  rows (it left and rejoined, or identical elements were held at once) never repeats the
  fact row. Distinct members do fan out, one fact row each in first-join order: narrowing
  them is the author's `where`. A repeated `join_index` exists only on a corrupted
  bundle; its copies first reduce to the least member id in `VARCHAR` order among those
  that pass `where`.

| The owner's rows passing `where` | Output rows per grain row |
|---|---|
| none | one, the FK `NULL` |
| one, or several naming one member | one |
| rows naming *m* distinct members | *m* |
| several such edges on one table | the product over the edges |

References resolve along a chain of hops. A `path` hint is an **ordered list of
hops** — one entry per hop, not a list of kinds. An entry is a reference column name or
a `PathHop` object `{column, kind}` naming which declared target an any-kind hop takes
([`config/models.py`](../../src/fabulexa_forge/config/models.py) `PathHop`); the same
entry forms serve `fk.path`, `fk.member_path` and `lookup.path`. A given hint is
validated hop by hop and the search is not run:

| Hint entry | On a fixed reference column | On an any-kind reference column |
|---|---|---|
| `prop__<x>` (string) | the hop to its `references` | admitted only as the **last** entry of an `fk via: reference` or `via: value` `path`, or a `lookup` `path`; the hop's kind is the destination kind (the dim's source kind, or `to`), which must be in `references_kinds` |
| `{column: prop__<x>, kind: k}` | refused: a fixed reference has one target and one spelling | the hop to `k`; `k` must be in `references_kinds` |
| a string any-kind entry that is not last, or any string any-kind entry in a `member_path` | — | refused: the hop's kind is not determined; the object form names it |
| a column that is not a reference on the current kind | refused | refused |

Naming the column pins both the edge and its target kind, which disambiguates two
paths between the same kinds *and* two columns from one kind to the same next kind.
When exactly one path exists `path` is optional; when several do it is required
(absence is a validation error — § Validation Rules).

An anchor record with no FK value on some rows — e.g. a `history` grain keyed only on
`record_id` whose path does not start resolvable from that record — emits `NULL` for
the FK. This is a documented limitation, never fabricated: a history row whose record
carries no reference to the dim's kind cannot reach it, so its FK is `NULL`.

**The history value's edge.** A history row of a tracked reference holds what the
reference named over that row: the target's `record_id`, or `<kind>:<id>` for an any-kind
reference. No dimension is keyed on that id when its kind elects another surface, and a
`via: reference` edge over the same property reads the records row, which names only the
last target. `fk: {to: D, via: value}` resolves the row's own value:

| The grain's property | First hop | Lands |
|---|---|---|
| a fixed reference to K | the value is the id of a K record | on K, always |
| an any-kind reference | the value splits at its first colon; one with no colon is an id of the column's sole declared kind, or of none | on the hop's kind, on rows naming that kind; `NULL` on the others, without a notice |
| the value is `NULL` (the reference was cleared) | none | `NULL` |

From the kind the value lands on, the edge continues as a `via: reference` path to D's
source kind: no further hop when the two are one kind, otherwise the pathfind, starting
there (so a reference to the grain's own kind is one hop, never the record itself).
`path` names the whole chain and starts with the grain's own property column; an
any-kind property needs it in `{column, kind}` form unless it is the last entry. With no
further hop the FK is a translated site; with one, the last records cell is the site, as
for `via: reference`. Closure, surface and unresolved references are every FK form's
(below), and the edge never multiplies a grain row. `via: value` takes `path` and
`target_key` and none of the membership fields.

On a `history_interval` grain the FK is the reference held over the interval, so a
driver's zone over time is `{grain: history_interval, kind: driver, property: zone}` with
`fk: {to: dim_zone, via: value}`. Into a type-2 dimension it carries the durable key, as
every FK does; picking the version valid at the row's time is the reader's join on the
version window.

**A journey table is never a destination.** An `fk` into a `journey`-grain dimension is
refused (`FkIntoJourneyTable`): a journey row is an interval, not the record an FK names.
Point the FK at the kind's `records`-grain dimension.

**Foreign keys close over the destination population.** The **population** of a
declared table is the set of `record_id`s its grain relation holds, read through the
same composed relations as the table itself
([`fk_destination_population_sql`](../../src/fabulexa_forge/exporters/dimensional/populations.py)).
It reads base tables by name, as every compiled read does, so under a truncated-tape
compile the name-shadowing wrap substitutes the truncated relations into it exactly as
into the table:

| Destination grain | Population |
|---|---|
| `records`, no `where` and no `state` | every record of the kind — no narrowing is composed, and the edge's SQL is the unnarrowed edge's |
| `records` with `where` or `state` (any `scd`) | the record ids the narrowed records relation selects — the slice state, so the rows the dimension holds |
| `history_point`, `history_interval` | the distinct `record_id`s with a history row for the grain's property, its value passing `where: {value: …}` when set |
| `membership` | the distinct owner `record_id`s of the membership relation under `source.where`, element and owner keys alike |

The closure is over **records**: it decides an edge whose target is a record of the
destination kind. An edge whose target is not a record of the kind — a reference a
corrupt run orphaned — has no population to close over and renders its own value
instead (the table below). The FK column per condition:

| Condition | FK column |
|---|---|
| no reference (a `NULL` id, no binding), or a hop before the last unresolved (the destination kind is unreachable) | `NULL`; a broken earlier hop shows in an FK into that hop's own dimension, when one is declared |
| target a record of the destination kind, in the destination's population | the target's value in the FK's resolved surface |
| target a record of the destination kind, outside the population (a `where` or a `state`) | `NULL`: the author's modeling choice, not a defect |
| target not a record of the destination kind (a deleted target, a dangle) | the reference's own value: at a cell site the cell — `resolved` under `record_id`, `resolved_index` under `record_index` — and at a translated site, or under `presentation_id`, the translated order: the corrupter's recorded orphan key, else the id where the column holds text |
| a `via: membership` member of a different kind | `NULL` (the kind-mismatch posture) |

The cell site is a reference a records cell holds — a `via: reference` FK, or a
`via: value` FK with a further hop — in the one-shot export (or a drip window whose end
horizon passes `slice_at`); every `via: membership` FK, point-in-time `as_of` FK,
`via: value` FK with no further hop, and FK under a drip window before `slice_at` is a
translated site. Both, and the translated order, are the key-election surface's
([`key-election.md`](key-election.md) § Rendering a reference: cell sites and
translated sites). A point-in-time FK passes no horizon to the translated order: an
owner absent from the relations the query binds at their end is absent at every
earlier horizon. A corrupted bundle's warehouse therefore holds fact rows whose foreign
key matches no dimension row — a real key the corrupter kept, named by the defect's
`orphan_key` in `defects.json` — which the standard orphan check finds. Export adds no
unknown-member row and no sentinel key, and no writer declares `FOREIGN KEY`
constraints, so the load succeeds.

The rule holds for every FK form — `via: reference`, `via: value`, `via: membership` on a
records or history grain, `via: membership` on a membership grain (the binding's member), and the
point-in-time `as_of` form (the resolved owner) — and the closure is applied to the
resolved `record_id` before the elected surface is projected, so `record_index` and
`presentation_id` edges close the same way. Two dimensions over one type with different
selections each close their own edges. Under a drip window, a target that is no record at
the window's horizon but is one at the emit's own tape's end (a record created after
the horizon) takes the population closure as the one-shot export evaluates it: the
destination's population and the kind's record ids are read beneath the truncation's
shadow, at the emit's end (`fk._excluded_at_emit_end`), so a target the destination's
selection excludes there renders `NULL` in that window too, as in the one-shot, and an FK value is the
same in every window as in the one-shot export ([`incremental.md`](incremental.md)). The identity relation the render joins is the destination
kind's whole relation, which is what the elected-key guard checks
([`key-election.md`](key-election.md) § The elected-key uniqueness guard): a narrowed
edge looks up a subset of the same `record_id`s in it.
[`resolve_fk_surface`](../../src/fabulexa_forge/exporters/dimensional/populations.py)
resolves the surface; FK rendering, the edge gates, and the guard consume its one
answer.

**The FK identity surface.** Which identity surface the resolved FK column
*carries* is the key-election surface's contract
([`key-election.md`](key-election.md) § Rendering: dimensional). In brief:
`fk.target_key` accepts `record_id` / `record_index` / `presentation_id`;
absent, the edge inherits the destination dim's source kind's elected surface
(`record_id` when the kind carries no election). A non-`record_id` surface
resolves through the kind's record-index or presentation-key join relation, read one
row per `record_id` at the record's least key (`least_key_relation_sql`), so a
conflicting duplicate's two keys never fan a fact row out — and `presentation_id` resolution requires the
kind's `presentation_keys` claim (`ElectionPresentationUndeclared`), with or
without a config `keys` block. The dim-key agreement check
(`ElectionDimKeyDisagrees`) forces an inheriting edge's destination dim to
declare a `key` column sourced `from:` the elected contract column, so both
sides of the join agree before any data is read.

### Lookup — type-1 record-attribute enrichment

A `lookup` column projects a record's scalar `prop__<property>` value onto an output row
whose grain table does not carry it — the history, `journey` and `membership` grains, and cross-kind pulls on any grain. The record is reached by a
**zero-hop self-join** on `record_id` (the grain's own changed or owner record — the
common case) or, when `to` names a different kind, by the **same reference-edge pathfind
the `fk` mode uses**. Unlike `fk`, `lookup` projects the terminal row's attribute value
rather than its surrogate key, and the terminal kind need not be a declared dimension.

`anchor_kind` is the grain's `source.kind`. The terminal kind is `to` when set, else
`anchor_kind` (zero-hop self). The path is empty for a zero-hop self lookup, else the
ordered reference-column hops from `anchor_kind` to the terminal kind — discovered over
the sidecar reference graph, or taken from the `path` hint (the same hop-entry
convention as `fk.path`, any-kind hops included). Every join is a `LEFT JOIN` keyed on
`record_id`, and every hop target is read one row per `record_id`, so every hop matches
at most one row: a lookup is **fan-out-free** and preserves the output row count on any
bundle. Where a duplicated terminal record's copies disagree on `prop__<property>`, the
lookup renders the least value in `VARCHAR` order (the as-of tie rule; § Over a
corrupted bundle). A row whose `record_id` has no matching terminal row — or whose
matched `prop__<property>` is itself `NULL` — projects `NULL`, the same documented
behavior as a non-records-grain `fk`. The engine composes `build_reference_path_sql`
(the same reference-path derivation the `fk` mode uses) with `terminal_projection =
prop__<property>` rather than `record_id`, including the zero-hop self case (empty hops
→ `prop__<property>` off the anchor's own records row); `lookup` differs from `fk` only
in that terminal projection and in not requiring a dim target.

**Temporal safety (the crux).** `records__<kind>` holds only the *slice* value — each
record's state at the branch's `slice_at`. That value is exact at a past interval only
if the property is contract-valid at every T, i.e. `temporal_class: constant`. A
`tracked` property's slice value is its *final* value; a `slice_only` property's past
is unknowable outright; stamping either onto a past history-grain interval would
fabricate a value that never (verifiably) held there. So `lookup` is gated to
`temporal_class: constant` **along the entire path** — the terminal property and every
reference hop column ([`slice-only.md`](slice-only.md)). The class is read per column through the sidecar's narrowing accessor.

| Path class (terminal or any hop) | Result |
|---|---|
| All `constant` | Allowed — the value is contract-valid at every T; projection is exact at any interval |
| Any `tracked` | Refused — a capability boundary: the slice value is the *final* value, and an as-of reconstruction is not a `lookup`; the error names the tracked column |
| Any `slice_only` | Refused — permanent: the value at the row's interval is unknowable; the error names the column and the class |
| Temporal pair unavailable on a consulted column | Refused via the reader's `TemporalClassUnavailableError` — unverifiable is refused, never inferred |

`Scd2NeedsHistory` keys on `history_tracked`:
it asks the SCD-class question ("does this table project a column with priors in
`history`?"), which is exactly what the bit answers; constancy questions — lookup safety, and
`KeyColumnsStable` / fk-hop stability's `constant` admission (§ Validation Rules) —
key on `temporal_class`.

Resolution and grain applicability:

| Condition | Result |
|---|---|
| `to` omitted | Zero-hop self: terminal kind = `anchor_kind`, path empty |
| Zero-hop self (`to` omitted or `to == anchor_kind`) on a `records` grain | Refused — the property is already a grain column; use `from:` |
| Zero-hop self on a `history_point` / `history_interval` / `journey` / `membership` grain | Allowed — the zero-hop reference-path relation projects `prop__<property>` off the anchor's own records row |
| `to` set and differs from `anchor_kind` | Reference pathfind over the sidecar graph (or the `path` hint) to the terminal kind's `prop__<property>` |
| `to` set, multiple reference paths, no `path` hint | Refused — ambiguous; the author supplies `path` |
| `to` set, no reference path | Refused — unresolvable |
| `path` given but `to` omitted | Refused at parse time — a zero-hop self lookup has no hops |
| `scd: type2` table | Refused — the SCD-2 wide builder does not project lookup columns |

On a **membership grain**, `lookup` enriches from the **owner** record (the grain's
`record_id` is the owner's id); the *member* is reached with `fk via: membership`, not
`lookup`.

The engine `LEFT JOIN`s each lookup's reference-path relation on the anchor's
`record_id` (on `(record_id, row_ordinal)` over a records grain, as an `fk` joins) under
a per-column alias (`_lookup_<col>_rp`), so multiple lookups never
collide, and the JOINs are collected and emitted before the `ORDER BY` exactly as `fk`
JOINs are. A `lookup` and an `fk` anchoring on the same record each compose their own
relation under different aliases — duplicate but harmless, both fan-out-free over the
same rows. Cross-mode relation reuse is not attempted; the per-column-namespaced
composition is the contract.

### Degenerate correlation keys

A `correlation: prop__spell` column projects a reference-id column and
renames it (`attendance_id`, `spell_id`, …). It links facts **to each other**, not to
a dimension — there is no `dim_spell`. It is a distinct column mode
precisely so validation does not require a target dim (unlike `fk`). The source column
may carry a `references` annotation in the sidecar; the correlation key deliberately
does not resolve it.

### Derived columns

| Derived spec | Output | Determinism |
|---|---|---|
| `ordinal: {partition_by, order_by}` | `ROW_NUMBER()` over the partition, ordered by `order_by` | The engine **always** appends `record_id` (the grain's identity column) as the final `ORDER BY` tie-break, so the ordinal is total and reproducible even when `order_by` ties. When `order_by` names a rendered-time column, the `ORDER BY` compiles to that column's **raw ns source** (the ordinal amendment, below) |
| `value_map: {from, map}` | Each source value replaced by its mapped value (typed per the map — below) | Unmapped source values → `NULL` (faithful: never invent a mapping) |
| `timestamp: {source, as}` | The named `sim_time` column rendered as wallclock `TIMESTAMP` via the runtime anchor, or — with `as` — the same instant in another format of [`date-formats.md`](date-formats.md) | Pure function of the anchor; `sim_time = 0` → `start_datetime`; `as` absent renders the default `timestamp` byte-identically |
| `scd_window: valid_from \| valid_to \| {bound, as}` | The SCD-2 version-window bound, or — the object form — that bound in an elected temporal type | From the `LEAD` reconstruction; election is a rendering choice over the same raw bounds |
| `elapsed: {…, unit \| as}` | A cross-row time delta, as a `unit`-divided `DOUBLE` or — `as: interval` — a µs-precision `INTERVAL` | Same ns delta either way; exactly one of `unit` / `as` is set. Both bounds are sim times or other numbers: any other type, `DATE` included, is refused (`ElapsedBoundIsSimTime`, § Validation Rules) |
| `date_parse: {from, format}` | A declared VARCHAR source column reinterpreted as the format's denoted temporal type — `DATE`, `TIME`, or naive `TIMESTAMP` ([`temporal-elections.md`](temporal-elections.md)) | Value-preserving; a non-matching non-`NULL` value fails the export loudly (§ Validation Rules) |
| `decimal: {from, as: [p, s]}` | A declared DOUBLE source column rendered as exact `DECIMAL(p, s)` — ties away from zero, loud overflow/NaN/Infinity error ([`value-rendering-elections.md`](value-rendering-elections.md)) | Pure value function, compiled through the one decimal authority |
| `json_keys: {from, keep, round}` | A declared VARCHAR JSON column published by the keys `keep` names, its numeric keys in `round` shown at the declared fraction digits; either part alone, or both ([`json-keys.md`](json-keys.md)) | Pure value function via the registered function; payload guards fail loudly. `keep` is refused on the history grains |
| `duration: {from, unit}` | A payload integer column of nanoseconds as a whole number of `days`, `hours` or `minutes`, `BIGINT` ([`value-rendering-elections.md`](value-rendering-elections.md) § The `duration` election) | Pure value function; a value that is not whole fails an unmarked bundle's export and is `NULL` with a `duration-not-whole` notice on a marked one |
| `bool_parse: {from, texts: {true, false}}` | A payload VARCHAR column of two texts as `BOOLEAN`, matched exactly ([`value-rendering-elections.md`](value-rendering-elections.md) § The `bool_parse` election) | Pure value function; any other text fails an unmarked bundle's export and is `NULL` with a `bool-text-unmatched` notice on a marked one |

`partition_by` and `order_by` name **sibling output columns** of the same table (e.g.
`partition_by: patient_id` references the FK-resolved patient id; `order_by: timestamp`
references the anchored timestamp).

**The ordinal amendment.** When `order_by` names a rendered-time column — a
`derived: timestamp` whose `source` is the grain's time column, or an SCD-2 dim's
`scd_window: valid_from` — the `ORDER BY` compiles to that column's **raw ns source**,
then `record_id`, rather than to the rendered value. Rendered timestamps truncate to
microseconds (§ Timestamp source and the runtime anchor), so two rows inside one
microsecond tie at the rendered value and the `record_id` tie-break could order them
against true event order. The rendered value is monotone in its source, so ordering by
the raw ns source changes output only on same-microsecond ties — where raw order *is*
the event order. This is the row-ordering doctrine ("pinned by `sim_time`, never by the
rendered timestamp", § Determinism and ordering) applied to ordinals, and it is what
lets an ordinal over the grain's raw time key count as horizon-invariant under
windowed export, where a rendered-µs ordering could let a same-microsecond tie
renumber an earlier window's row (see [`incremental.md`](incremental.md)
§ Horizon windowing). The amendment is implemented in
[`columns.py`](../../src/fabulexa_forge/exporters/dimensional/columns.py)
(`_find_raw_ns_source_for_ordinal`).

The amendment is election-aware. `timestamp`, `timestamptz`, `date`, epoch
and raw-count elections (and the default) all substitute the raw-ns source, since each is
monotone in its source — the substitution changes output only on
rendered-value ties, where raw order is event order. A `time` election is
excluded: time-of-day is **not** monotone in the instant, so raw-ns
substitution would contradict the author's evident intent (ordering by time
of day across days) — a `time`-elected amendment column instead orders by
its own rendered value, `record_id` tie-broken as any ordinary column.
`interval`-rendered `elapsed` columns, `date_parse` columns, and `date_ref`
columns are never amendment columns; they order by value, `record_id` tie-broken. An SCD-2
`valid_to` bound stays outside the amendment under every election — it
orders by rendered value like any other column. Under windowed export the
delivery classifier reads the same amendment: an ordinal ordered by the
grain's raw time key under a window-monotone rendering is horizon-invariant,
a `time`-elected one is not (the table is then delivered `upsert`, never
refused) — see [`incremental.md`](incremental.md) § Horizon windowing.

A `value_map` column is **typed from its map's values**, and its generated `CASE`
casts *every* branch — including the unmapped `→ NULL` — to that type, so the column
reaches the writer typed (the same untyped-NULL Arrow hazard the NULL-pad rule
avoids): `BIGINT` when every mapped value is an `int`, `DOUBLE` when they are
`int`/`float`, else `VARCHAR`. The map is author-supplied, so this types the column
without inventing a value (Principle #7). A `value_map`'s `from` reads off the grain's
projectable surface, so an unresolvable `from` fails `ProjectionColumnExists` with a
clean `ExportError`, never a raw SQL failure.

A `date_parse`'s `from` resolves off the grain's projectable surface exactly
as `value_map.from` does, and the resolved column must carry a declared
VARCHAR type — the sidecar type for `prop__` columns, the element-schema
type for a membership grain's `elem__` fields; a column with no declared
type behind it (a structural column, a virtual column, a grain constant) is
refused as non-VARCHAR (`DateParseSourceColumn`, § Validation Rules). On a
history grain `value`'s declared type is its property's, the type the grain
reads it in, and the same type `value_map`'s literal typing reads: a
`date_parse`, a `json_keys` or a `bool_parse` over it needs a VARCHAR property, a `decimal` a
DOUBLE one, a `duration` an integer one. On a marked bundle whose property column is gone
there is no declared type to read (§ Over a corrupted bundle). The full election
vocabulary, the anchor requirement, and the declared-parse contract — its
closed directive vocabulary and the denoted type derived from it — are
[`temporal-elections.md`](temporal-elections.md)'s.

A `decimal`'s and a `json_keys`' `from` resolve off the grain's
projectable surface the same way, and their source-type gates
(`DecimalSourceIsDouble`, `JsonKeysSourceIsVarchar`) check the same
declared-type authority through the mode's grain-projection resolution.
Their semantics, guards, and rendering authorities are
[`value-rendering-elections.md`](value-rendering-elections.md)'s and
[`json-keys.md`](json-keys.md)'s. On a history grain `round` works on `value`
and `keep` is refused (`JsonKeepOnHistoryGrain`): the grain has one row per
write, so a write to a left-out key would be a row.
A `duration`'s and a `bool_parse`'s `from` is a payload column alone: `prop__<p>`, `elem__<f>`,
or a history grain's `value`. A structural column is refused whatever its type
(`DurationSourceIsInteger`, `BoolParseSourceIsVarchar`): an interval bound is an instant, and the
time between two of them is `elapsed`'s. Two columns of a type-1 dimension:

```yaml
- {name: terms_days, derived: {duration: {from: prop__terms, unit: days}}}
- {name: is_usd, derived: {bool_parse: {from: prop__currency, texts: {true: "USD", false: "EUR"}}}}
```

The payload-instant case is `derived: timestamp`'s own surface — a payload
BIGINT is a legal `timestamp` source here, so dimensional needs no
`instant` spelling.

### Timestamp source and the runtime anchor

A grain's timestamp sources are the instant-carrying structural columns of the
grain's table category, resolved through the reader's structural-temporal surface
([`reader.md`](reader.md) § The structural-temporal surface), plus the grain's
virtual interval-end column where it defines one. The category mapping and the one
virtual column are dimensional's own — both are dimensional concepts the contract
does not define — but which structural columns carry an instant is never restated
here.

| `timestamp.source` | Availability |
|---|---|
| `created_sim_time` | `records` grain — the record's birth instant |
| `deactivated_at` | `records` grain — the record's close instant; `NULL` for a still-active row, which propagates to a `NULL` timestamp |
| `last_mutation_sim_time` | `records` grain — the record's last-touched instant |
| `prop__<t>` | A time-valued property column |
| `sim_time` | The history grains' change time (the interval **start** on `history_interval` and `journey`) |
| `lead_sim_time` | `history_interval` and `journey` grains only — the interval end; `NULL` on a series' last interval (open-ended), mirroring SCD-2 `valid_to`. The one virtual (non-contract) source |
| `joined_sim_time` / `left_sim_time` | `membership` grain only — the binding interval's join / leave time (`left_sim_time` `NULL` while still bound) |

All three records instants render through one path: the renderer qualifies whatever
column it is given and hands it to the anchor renderer, so each renders through the
same expression and each falls back to the raw nanosecond integer when no anchor
resolves. A `NULL` `deactivated_at` renders as a `NULL` timestamp rather than an
error — the honest rendering, since the record has not closed, and the same
treatment the membership grain gives a `NULL` `left_sim_time`.

`derived: timestamp` renders through the resolved `EffectiveAnchor` — the one
wallclock anchor `cmd_export` resolves for the invocation (see
[`anchor.md`](anchor.md)). The column is a SQL SELECT fragment, never
per-row Python. When the anchor is `None` and no election is explicitly set
(no sidecar `runtime` and no rebase input), the renderer emits the raw
`sim_time` integer column (no conversion). A plain `from:
last_mutation_sim_time` projection always yields the raw integer; only
`derived: timestamp` applies the anchor. Availability is enforced as
`TimestampSourceAvailable` (§ Validation Rules).

**A marked instant names its format.** A column that carries a property the sidecar marks
`time: instant` as it is (`from`, `correlation`, a `lookup` without `as`, a history grain's
`value`, a membership's `elem__<f>`) is refused, every such column of the config in one
`InstantFormatMissing`, before any other rule ([`date-formats.md`](date-formats.md)
§ The rule). `derived: {timestamp: {source}}` names the format `timestamp`; without a start date it is refused on a
marked column too, where it would fall back to the raw integer. A structural instant (`from:
created_sim_time`) is not marked: the config asked for the raw column.

**Every instant a grain carries can take one.** Beside the sources above, `derived:
timestamp` reads a history grain's `value` and a membership's `elem__<f>`, each declared
BIGINT (`InstantSourceIsBigint`), and a looked-up instant takes `as` on its clause: `lookup:
{property: issued_on, as: date}`. A `value` whose property a corrupt run dropped is read as
BIGINT, and a text that is none is `NULL` and counted (`history-value-uncastable`).

`timestamp`'s `as` field elects the rendering — any format of
[`date-formats.md`](date-formats.md) in place of the default `timestamp` — and the `scd_window`
object form carries the same election over an SCD-2 bound; both compile
through `render_anchor_temporal_expr`, the one renderer every wallclock mode
shares ([`anchor.md`](anchor.md), [`temporal-elections.md`](temporal-elections.md)).
Any explicit election but the raw count — `as: timestamp` included — requires a
resolved anchor: with none, the column is refused at validation
(`TemporalRenderRequiresAnchor`, § Validation Rules) rather than silently
falling back to the raw integer, since a raw column under an elected `date`
name would misrepresent what was rendered.

When an anchor resolves, the `timestamp` election renders a naive local
wall-clock `TIMESTAMP` in `anchor.timezone`:

```sql
timezone('<anchor.timezone>',
         TIMESTAMPTZ '<anchor.start_instant ISO-8601 with offset>'
           + to_microseconds(CAST("<grain>"."<source>" AS BIGINT) // 1000))
```

The `TIMESTAMPTZ` literal fixes the absolute origin; the microsecond interval adds
physical elapsed time; `timezone(zone, …)` projects the resulting instant to the
local wall clock in the effective zone, with DST resolved by DuckDB's bundled tz
database. The two interpolations are pinned: `<anchor.timezone>` is
`str(anchor.timezone)` (the IANA key) and `<anchor.start_instant …>` is
`anchor.start_instant.isoformat()` — a literal carrying the UTC offset at the
origin instant only. DuckDB re-derives each event's local wall clock with full DST
rules, so a single origin offset is sufficient and correct. The renderer uses
exactly these two serializations; the byte content of the SQL and the
value-identity claim below depend on them.

The declared IANA `timezone` is applied, so DST is observed. For a UTC-anchored
emit with no rebase input the materialized column *values* equal a naive
`TIMESTAMP '<start_datetime>' + sim_time` rendering, because a `+00:00` origin's
projected UTC wall clock coincides with the wall-clock reading of the bare literal;
for a DST-observing sidecar zone the projected wall clock reflects the declared
zone. A naive local wall clock is ambiguous across a DST fall-back (two instants
share one local string) and steps backward at the fold; this is faithful to real
wall clocks and accepted — row ordering is pinned by `sim_time`, never by the
rendered timestamp. The dimensional `TIMESTAMP` is microsecond-resolution; a
sub-microsecond `sim_time` tail is truncated (§ Boundaries). The `date` and
`time` elections project this same local wall clock; `timestamptz` renders
the absolute instant instead — the full election vocabulary, DST posture,
and precision rule are [`temporal-elections.md`](temporal-elections.md)'s.

### Membership-grain facts (multi-pick)

When a binding role attaches multiple members per owner decision — e.g. several
medications per decision, an ordinal the scenario carries in an `element_schema` field
projected as `elem__pick_index` — the fact grain must be the **binding**, not the
decision, or rows would be dropped (a fidelity violation). A `membership` grain emits
one row per binding interval: `from: member__<f>__id` resolves the bound member,
`from: elem__<ordinal>` projects a scalar element field as a measure, `from: record_id`
is the owner decision id, `fk: {via: reference}` pathfinds from the owner decision
outward, and `derived: timestamp {source: joined_sim_time}` anchors the binding's join
time. Single-pick roles (one binding per decision) are equally expressible as a
membership-grain fact or as a membership-edge FK on a `records` grain; the author
chooses by whether the binding is the grain or an enrichment.

### History point vs interval facts

| Grain | Row | Use |
|---|---|---|
| `history_point` | One property change of `(kind, property)`, its value passing `where: {value: …}` when set | Terminal-state events that emit no decision row (`discharged`, `deceased`) and outcome mutations like an FFT rating |
| `history_interval` | One occupancy interval per `(kind, record_id, property)` series, `sim_time → LEAD(sim_time)` | How long a record held each value of one property: a loyalty band, a driver's zone |
| `journey` | One interval of one (state, run) of one lifecycle | State-by-state traces of one or more lifecycles (§ The journey grain) |

The interval end is the virtual `lead_sim_time` column (`= LEAD(sim_time)` over the
series). A series' final interval has `lead_sim_time = NULL` (open-ended through the
slice boundary), so a `derived: timestamp {source: lead_sim_time}` column renders
`NULL` there — the same open-ended convention as SCD-2 `valid_to`. `lead_sim_time`
exists only on the interval grains; the membership grain's interval bounds are
`joined_sim_time` / `left_sim_time`. History grains key on `record_id` only, so
reference-path FKs whose path does not start resolvable from that record emit `NULL`.

On a corrupted `history` both grains show the trail as the bundle states it. A
`history_interval` row follows the versioned-intervals derivation's tie rule: a
`tick_collision` shows as a zero-length interval (`sim_time` = `lead_sim_time`) before
the winner's, and an exact duplicate tick as a zero-length row the merge does not
remove (the grain composes no merge). A `history_interval` never carries a closing
version: its intervals are the series', and `history` is its whole statement. A
`history_point` row is one `history` row, so a tie shows as two rows at one instant.

A history grain's `where: {value: …}` is the author's scope. A value it drops
shows nowhere in that fact, and a tie it thins below two rows shows as
one row, the predicate's reading of the trail: a declared defect there lies in data the
config chose not to export ([`defect-visibility.md`](defect-visibility.md) § Visibility
scope).

A `history_interval` grain over a lifecycle's `state__<L>` is legal and is not a journey:
it reads one lifecycle, does not see its runs, and keeps the `NULL`-valued interval from
a record's creation to the lifecycle's first start, the contract's creation row for the
series, as every history grain keeps every row. It is the grain for an author who wants
that span.

**Composition.** The `history_point` grain composes the reader history relation
(`build_history_relation_sql`, narrowed to `(kind, property)` and the value predicate). The
`history_interval` grain composes the versioned-intervals derivation over the grain's
**single** tracked property; because that derivation carries only `record_id`,
`version_start`, `version_end`, and the one `prop__<p>`, the format rewrites each author
projection onto those canonical columns in the representation step:

| Author projection (`from:` / `correlation:`) | Composed source |
|---|---|
| `record_id` | the derivation's `record_id` |
| `sim_time` | `version_start` (the interval start *is* the change-point `sim_time`) |
| `lead_sim_time` | `version_end` (`= LEAD(sim_time)`; `NULL` on the last interval) |
| `value` | the sole `prop__<p>` (the boundary is that property's change point, so its as-of value is the row's own `value`) |
| `property`, `kind` | constants the format already holds (the grain's sole tracked property and source kind) |
| `fork_path` | the sole branch from `require_single_branch` |

The per-source-type `CAST`, rename, `value_map`, and ordinal apply on top of the
rewritten source exactly as they do for any projection. The grain projects no provenance
columns — the sanitised subset carries none — so it composes the versioned-intervals
derivation directly, with no secondary join.

### The journey grain

`{grain: journey, kind: T, lifecycles: [L1, …, Ln]}` is one row per interval during which
a record of type T holds one state of one **run** of one listed lifecycle. A run is one
pass through a lifecycle, counted from 1 each time it starts. One table carries every
pathway a type runs, and a row joins to the decisions made in the same run.

| What happens | Rows |
|---|---|
| A record never starts Li | none for Li |
| Li starts at *t* | a row from *t* in its first state, run 1 |
| Li moves to another state at *t* | the open row ends at *t*; one opens in the new state, same run |
| Li re-enters the state it is in | no boundary: `history` records no change |
| Li reaches a terminal state | a row in that state, open until Li starts again |
| Li starts again at *t* | the open row ends at *t*; a row of the next run opens, even when the state's name repeats |
| Li finishes and starts again at one instant | the next run's row opens at *t*; the finished run's last state lasted no time, so it has no `history` row and no journey row |
| The record is deactivated while Li runs | the last row stays open, as on every interval grain |

The grain's columns, each from `history` or from the config's lifecycle names:

| Column | Type | Value | Declared values |
|---|---|---|---|
| `fork_path` | `VARCHAR` | the sole branch | — |
| `record_id` | `VARCHAR` | the record | — |
| `lifecycle` | `VARCHAR` | the lifecycle's name | the grain's lifecycles in registry order, each with its registry description |
| `state` | `VARCHAR` | the state held | the lifecycles' states, each name once in first-occurrence order; a description only where every listed lifecycle declaring the name gives the same one |
| `run` | `BIGINT` | the run, from 1 | — |
| `sim_time` | `BIGINT` | the interval's start | — |
| `lead_sim_time` | `BIGINT` | its end; `NULL` on a series' last interval | — |

The declared values and the columns' structural descriptions reach the companion README
and the manifest's `enum_options` ([`documentation-channel.md`](documentation-channel.md)).
Every column but `lead_sim_time` is horizon-invariant, so any of them may be in a `key`,
and the table drips as a `history_interval` one does ([`incremental.md`](incremental.md)).

- **The natural key** is (`record_id`, `lifecycle`, `run`, `sim_time`). It is unique on a
  conformant emit, since `history` keeps one net value per series and instant. Project
  `from: sim_time` and key on it rather than on a rendered `entered_at`, which truncates
  to the microsecond and repeats across a DST fall-back. On a corrupted bundle the key
  can repeat: a same-instant tie shows as a zero-length interval before the winner's.
- **An episode** is (record, lifecycle, run). An `engine__decision` row and a role binding
  carry the lifecycle and run they were made in, so they join the journey rows of their
  episode on those three columns. One exception is the contract's: a run that began and
  ended inside one instant has no `history` row, so its decisions join none.
- **`where`** reads the row's own `lifecycle`, `state` and `run`, after the intervals are
  formed: `where: {state: {not_in: [discharged_home, admitted]}}` keeps the open
  emergency-department intervals.
- **Rows are lifecycle-major.** The table compiles to one ordered part per lifecycle, in
  registry order whatever the config's list order, and is the parts' concatenation
  (§ Determinism and ordering).

The published journey table is nhs's `fact_pathway_state`, nine pathways in 187,301 rows
([`docs/examples/nhs/dimensional.yaml`](../examples/nhs/dimensional.yaml)); the published
`via: value` edge is ride-sharing-marketplace's `fact_driver_zone`
([`docs/examples/ride-sharing-marketplace/dimensional.yaml`](../examples/ride-sharing-marketplace/dimensional.yaml)).
The recipes [`fact-from-journey`](../../examples/recipes/fact-from-journey/config.yaml)
and [`fact-fk-via-value`](../../examples/recipes/fact-fk-via-value/config.yaml) show the
two, and [`dim-type1-state-split`](../../examples/recipes/dim-type1-state-split/config.yaml)
a `state` selector, all on the recipes' pathway world.

### Output naming

Output column and table names are always the author-chosen `name` field; the engine
never strips prefixes or renames automatically. `init` *proposes* clean names
(stripping `prop__`/`elem__`/`member__`) as defaults and runs a collision check
against the five structural record columns (`fork_path`, `record_id`, `active`,
`deactivated_at`, `last_mutation_sim_time`) before suggesting a stripped name; the
author edits freely thereafter.

**Upper and lower case are the same.** No two tables of an export, and no two columns
of a table, may have names that differ only in case: `table_names_unique` and
`column_names_unique` refuse them at load, for both formats alike. DuckDB holds one
table of such a pair and renames the second column (`valid_to` beside `VALID_TO_1`),
while the CSV writer would give both. Every check of output names, in all three modes,
compares by `first_alike` in [`_sql.py`](../../src/fabulexa_forge/_sql.py), which folds
names as DuckDB's catalog does; so do the names that forge keeps for itself.

**`last_mutation_sim_time` is a reserved output name** — the presentation-name
posture. The column is a sim-internal bookkeeping high-water mark; its value is
freely projectable (it is the default records-grain `timestamp.source` and any
`from:` reads it), but naming an output column `last_mutation_sim_time` is refused
at plan build (`check_reserved_presentation_name`, the shared check in
[`exporters/reserved_names.py`](../../src/fabulexa_forge/exporters/reserved_names.py)).
[`source.md`](source.md) carries the same reservation on its `rename` targets, and
the playback seam presents the column as the recorded trail under `state`
([`playback.md`](playback.md) § The recorded trail).

A supplement's `name` shares the output-table namespace: it is a SQL identifier,
may not equal another supplement's or a declared table's `name`, case aside (parse-time,
`supplements_names_unique` — both lists are on the config, so the collision is
decidable before any emit opens), and may not be a bookkeeping name
(`is_reserved_table_name`, applied to the supplement set at plan compile with
its own message). Its CSV file is `<name>.csv` like any table's
([`supplements.md`](supplements.md) § Output naming and the source-is-output
gate).

`dim_date` is the generated calendar's published name. With `date_dimension`
declared, no declared table and no supplement may carry it, in any case (parse-time,
`dim_date_name_reserved`); without the block the name is the author's to use.
It joins the output-name list every caller hands the source-is-output gate, so
a supplement sourced from a `dim_date.csv` the invocation would write is refused
like any other collision ([`date-dimension.md`](date-dimension.md)).

### Determinism and ordering

The exporter is a pure function of `(emit, config, code version)`: same inputs →
identical output rows in identical order. Every emitted table carries a `ORDER BY`
that is total on any bundle, corrupted ones included, so row order is reproducible
regardless of DuckDB scan order. Ordinals append the same tie-break. No RNG, clock, or
network is consulted. Per grain:

| Grain | Row order |
|---|---|
| `records` (type-1 dim, fact) | `(record_id, row_ordinal)`, then each `via: membership` FK edge's `join_index` (the member's first join) in column order, so an owner's several members read in first-join order with any number of fan-out FKs |
| `records`, `scd: type2` | `(record_id, version_start, tie_ordinal, row_ordinal)` (§ SCD-2 wide reconstruction) |
| `history_point` | `(record_id, sim_time)`, then the value's `history` text descending with `NULL`s first (the same-instant tie order; two unreadable texts, both `NULL` as the type, keep their own order); the relation's other three columns (`fork_path`, `kind`, `property`) are constant within the grain |
| `history_interval` | `(record_id, version_start, tie_ordinal)` |
| `journey` | lifecycle-major: the lifecycle's position in `types[T].lifecycles`, then `record_id`, `run`, the raw entered `sim_time`; then `lead_sim_time` ascending with `NULL`s last and `state` ascending with `NULL`s first, which order only a corrupted bundle's tie |
| `membership` | `(record_id, join_index)`, then every remaining membership column of the grain relation in sidecar order, ascending, `NULL`s first |

`row_ordinal` and `tie_ordinal` are 1 on every row of a conformant emit, and are never
output columns. Rows that tie on every key are byte-identical, so the order is total
in output. The `history_interval` grain's identity is `(record_id, version_start)`: a
record with several intervals would otherwise leave their relative order to the
engine's scan, so ordering on the interval start (raw ns) is what makes that grain
deterministic.

**Ordered parts.** A compiled table is one or more ordered parts (`QuerySpec.parts`), its
rows their concatenation. Every grain compiles to one part except `journey`, which
compiles to one per lifecycle, in registry order. Every executor runs the parts one at a
time and appends: the writers, the incremental driver and its window delta, shaped
playback, the `reference-unrenderable` count, the date-range guard. One query over all
the parts makes DuckDB hold every lifecycle's interval operators at once: on a fixture,
nine lifecycles in one query peaked at about six times one lifecycle's. Run in parts, the
nhs dimensional export peaks at 0.39 GiB in 4.3 s (forge `ed6a2f8f`, emit `65e40fad5`,
THP `madvise`).

A membership grain row's identity is `(record_id, join_index)` — the contract's row
key on the sole branch. `join_index` numbers each owning record's rows densely in join
order and is the same at every slice, so it alone orders one owner's rows (two rows
joining at one instant keep their join order), it projects through `from: join_index`
as an identity column with no temporal class to read, and in a `key` it is
horizon-invariant.

Determinism is judged per writer on what the writer guarantees: two CSV exports of one
`(emit, config, code version)` are byte-identical; two DuckDB exports are
content-identical — the same tables holding the same rows — but not byte-identical,
since a DuckDB file differs in bytes between two writes of the same tables with no
forge code involved. A determinism check over a DuckDB dataset therefore compares
table contents, never file bytes (the QA determinism gate,
[`tools/qa/determinism.sh`](../../tools/qa/determinism.sh)).

### An emptied value

An **emptied** value is one a record held and then lost: a patient leaves her
ward, an account loses its representative until the next one takes over. The
bundle's `history` gives the column a NULL row at that instant, and the value
stays empty until a later row fills it again. Only a column the sidecar marks
`may_be_emptied` can be emptied; the mark says "may", not "does" (a marked column
may never be emptied in a given emit). The export shows an emptied value as it is,
an empty cell from that instant, never as "no change":

| Table | What stands there |
|---|---|
| type 2 dimension (one row per version of a record) | a version of its own with the column empty, between the value before and the one after, or last when the record ends empty |
| type 1 dimension, or a fact's own column | empty when the record ends empty |
| fact key `fk: {via: reference}` through the column | empty for every fact of a record that ends empty, earlier facts too: the key is read from the record as it stands at the tape's end |
| history fact, `fk: {via: value}` | a row with an empty key for the gap; `where: {value: {not_in: [null]}}` leaves it out, and the rows before and after keep their own ends |
| any table, written as CSV | nothing between the commas; an empty text is `""` |

The queries below run on this config over the pathway recipe world
([`../recipes/README.md`](../recipes/README.md) § The pathway world), where Cara
(`p003`) leaves her ward on 2024-01-03 at 18:00 and her ward is empty from then
to the tape's end. A test exports the world with this config and runs every query.

```yaml
# dimensional.yaml
title: "Riverside Hospital: data warehouse"
mode: dimensional
dimensional:
  tables:
    - name: dim_ward
      role: dim
      scd: type1
      source: {grain: records, kind: ward}
      key: [ward_id]
      columns:
        - {name: ward_id, from: record_id}
        - {name: ward_name, from: prop__name}
    - name: dim_patient                 # one row per version of a patient
      role: dim
      scd: type2
      source: {grain: records, kind: patient}
      key: [patient_id, valid_from]
      columns:
        - {name: patient_id, from: record_id}
        - {name: patient_name, from: prop__name}
        - {name: ward_id, from: prop__ward}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: fact_patient                # one row per patient, as it ends
      role: fact
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - name: ward_id
          fk: {to: dim_ward, via: reference}
    - name: fact_inpatient_state        # one row per change of the inpatient stay
      role: fact
      source: {grain: history_point, kind: patient, property: state__inpatient_stay}
      key: [patient_id, entered_at]
      columns:
        - {name: patient_id, from: record_id}
        - {name: state, from: value}
        - name: ward_id                 # the ward at the tape's end, not then
          fk: {to: dim_ward, via: reference}
        - {name: entered_at, derived: {timestamp: {source: sim_time}}}
```

Each trap below says what a learner would wrongly conclude, then gives the query
that is right.

**1. "The latest value" skips the gap.** `arg_max(ward_id, valid_from)`, `max_by`
and `last_value(ward_id IGNORE NULLS)` all pass over NULLs, so each says Cara is
still on ward `w001`. Take the version whose range holds the instant (the latest
has `valid_to` NULL), `ORDER BY valid_from DESC LIMIT 1`, or `arg_max_null`, which
keeps a NULL:

```sql
-- on the dimensional.yaml export
select patient_id, arg_max_null(ward_id, valid_from) as ward_id
from dim_patient
group by patient_id
order by patient_id;
```

Result:

| patient_id | ward_id |
|---|---|
| p001 | w002 |
| p002 | NULL |
| p003 | NULL |

**2. An `ASOF` join answers the value before the gap.** An `ASOF` join matches
each row to the latest row at or before its instant. On DuckDB 1.3 (this
repository's environment runs 1.3.2), an `ASOF` join onto a type 2 dimension or a
history fact, with fewer than 64 rows on its left side, answers the old value at
an instant inside the gap: it says Cara was on `w001` at 20:00. DuckDB 1.4 answers
right. Join on the version's range, `valid_from` to `valid_to`, which every
version of DuckDB answers right:

```sql
-- on the dimensional.yaml export
select asked.patient_id, p.ward_id
from (values ('p003', timestamp '2024-01-03 20:00')) as asked(patient_id, asked_at)
join dim_patient p
  on p.patient_id = asked.patient_id
 and asked.asked_at >= p.valid_from
 and (p.valid_to is null or asked.asked_at < p.valid_to);
```

Result:

| patient_id | ward_id |
|---|---|
| p003 | NULL |

**3. A key read through the record loses the owner of earlier rows.**
`fact_inpatient_state.ward_id` is `fk: {via: reference}`: it reads the ward from
the patient's record at the tape's end. Once Cara's ward is empty, her admission
row says she came onto no ward (and Alice's says `w002`, where she moved later).
Read the ward at the row's own instant, from the version that held it:

```sql
-- on the dimensional.yaml export
select s.patient_id, s.entered_at, p.ward_id
from fact_inpatient_state s
left join dim_patient p
  on p.patient_id = s.patient_id
 and s.entered_at >= p.valid_from
 and (p.valid_to is null or s.entered_at < p.valid_to)
where s.state = 'on_ward'
order by s.patient_id;
```

Result:

| patient_id | entered_at | ward_id |
|---|---|---|
| p001 | 2024-01-02 12:00:00 | w001 |
| p003 | 2024-01-02 18:00:00 | w001 |

A fact over the column's own history reads it from the row's own value instead:
`fk: {via: value}` (`examples/recipes/fact-fk-via-value/config.yaml`).

**4. An inner join to the owner drops the rows with none.** Counting patients by
ward through `join dim_ward` leaves out Cara (emptied) and Bob (never on a ward),
so the counts add up to 1 patient of 3. Keep them, on a line "nobody":

```sql
-- on the dimensional.yaml export
select coalesce(w.ward_name, 'nobody') as ward, count(*) as patients
from fact_patient f
left join dim_ward w using (ward_id)
group by all
order by ward;
```

Result:

| ward | patients |
|---|---:|
| Surgery | 1 |
| nobody | 2 |

**5. On a corrupted extract, an empty cell may be planted or real.** A `corrupt`
run can empty a cell on purpose (a planted defect, § Over a corrupted bundle),
and a learner takes every empty ward for a patient who left hers. With the bundle,
a planted empty disagrees with the record's own `history`, and `fabulexa-forge
validate` fails it under C6. In the export, a type 2 dimension closes with the
records cells (§ SCD-2 wide reconstruction), so a planted empty opens a version at
the emit's `slice_at`, its tape's end (here 2024-01-04 00:00), where the record's
own history has no change. A real change can fall at `slice_at` too, so the
instant only points; the answer key (`defects.json`, the list of every defect the
run planted) decides. On the extract of [`source.md`](source.md) § An emptied
value's `corrupt.yaml`, which plants one empty ward, Alice's:

```sql
-- on the dimensional.yaml export
select patient_id, valid_from
from dim_patient
where ward_id is null and valid_to is null
order by patient_id;
```

Result:

| patient_id | valid_from |
|---|---|
| p002 | 2024-01-02 12:00:00 |
| p003 | 2024-01-03 18:00:00 |

Result on the corrupted extract:

| patient_id | valid_from |
|---|---|
| p001 | 2024-01-04 00:00:00 |
| p002 | 2024-01-02 12:00:00 |
| p003 | 2024-01-03 18:00:00 |

### Over a corrupted bundle

A bundle `corrupt` wrote is **marked**: its `base.json` carries a top-level
`forge_corruption` member ([`corrupters.md`](corrupters.md) § The marked bundle).
On a marked bundle a column the config names that the bundle's table lacks —
dropped or renamed by a corrupt run, or misspelled — does not raise. The export
resolves the name as absent, carries on, and emits one
`column-absent-from-corrupted-bundle` [notice](notices.md) per (bundle table,
column, config site); a consequence (a derived or ordinal column, a cascaded fk,
the table's omission) is one more notice carrying the root column's table, column
and site. On an unmarked bundle every such name raises exactly the error it names
in § Validation Rules (or, for a `where` or `state` key, the reader's error or
`PredicateKeyDeclared`).

| Config site | Site label | Result |
|---|---|---|
| a column's `from` or `correlation` | `output table '<t>' column '<c>' (from)` · `(correlation)` | `omitted from the output` |
| a `lookup` column's terminal property | `output table '<t>' column '<c>' (lookup)` | `omitted from the output` |
| a derived column's input: the `from` of `value_map`, `date_parse`, `decimal`, `duration`, `bool_parse`, `json_keys` or a `date_ref` parse shape; the `source` of `timestamp` or a `date_ref` instant shape; `elapsed`'s `correlate_on`, `start_source`, `end_source` or an `other_where` key | `… column '<c>' (from)` · `(source)` · `(correlate_on)` · `(start_source)` · `(end_source)` · `(other_where)` | `derived column '<c>' is omitted`; an ordinal over an omitted sibling is omitted the same way |
| a type-2 table's last projected tracked column | its column site | `omitted from the output; it was the only versioning column of type-2 table '<t>', which keeps one version per record`: the table keeps its declared columns and key, each record one version from its creation, `valid_to` `NULL` |
| a `key` column (it reads, derives from, or is an fk into something omitted) | its column site | `output table '<t>' cannot be built without it and is omitted`: no CSV or DuckDB table, no README or manifest entry |
| an `fk` into an omitted table, in any table | the root column's site | `foreign key '<t>.<c>' into omitted table '<target>' is omitted`, so the export holds no dangling reference |
| a records or membership `source.where` key; a `state` entry, whose column is `prop__state__<L>` | `output table '<t>' (where)` · `(state)` | `the predicate matches no row`: the table is written with zero rows, and every fk into it is `NULL` |
| an `fk` `where` key | `… column '<c>' (fk where)` | `the predicate matches no row`: the fk is `NULL` |

**Query tables** follow what the bundle lost ([`pending/query-tables.md`](pending/query-tables.md)
§ On a corrupted bundle), each with a [notice](notices.md) of its own. One that reads an omitted
table or column, or a type its query cannot take, is left out with every one that reads it; an
entry of `descriptions` or `references` that names what is gone is dropped; a key that repeats
and a link without a row are reported, and the table is written. A README note
(`table: <name>`) for a query table that is left out is refused, as one for an omitted declared
table is (`ReadmeOverlayUnknownTable`). A value that a query cannot take is refused.

The column is the config's spelling: the `prop__…` name at every site but
`lookup`, whose column is the clause's bare `property` and whose bundle table is
the terminal kind's `records__<kind>`; an fk `where` names the membership table, and a
membership grain's owner key the owner kind's records table.
Notices for one output table come in order: its `where` keys, its `state` entries, then
per column in declaration order. A history-grain site (`history_point`,
`history_interval`, `journey`) is not a column site: it reads the bundle's `history` rows by
property, which a drop or rename of the tracked column leaves in place, and exports
them as the bundle carries them, with no notice for the column. With the column gone the
sidecar declares no type for the property, so the fact's `value` is the `history` text, and
an election over it works on that text:

| `derived` over `value`, the property's column absent | Marked bundle | The same bundle without its mark |
|---|---|---|
| `decimal` | each text is read as a `DOUBLE` and rounded; one that is no number, or does not fit `DECIMAL(p, s)`, is `NULL` | refused at plan time, `DecimalSourceIsDouble` |
| `duration` | each text is read as a `BIGINT` and divided; one that is no integer is `NULL`, and so is a length that is not whole units, counted by `duration-not-whole` | refused at plan time, `DurationSourceIsInteger` |
| `date_parse`, a `date_ref` parse shape, `json_keys` | the text is the election's source as it stands; one it cannot read is `NULL` | a text it cannot read fails the export; of several, the message names any one |
| `bool_parse` | the text is matched as it stands; one that is neither of the two is `NULL`, counted by `bool-text-unmatched` | a text that is neither of the two fails the export; of several, the message names any one |

Every `NULL` for a text the election cannot read is counted by `history-value-uncastable`:

`notice: table 'f' column 'v': 1 reconstructed value(s) of gadget.price are not a DECIMAL(10,2), so they render NULL. The bundle's history holds the text`

The `duration-not-whole` and `bool-text-unmatched` notices of such a column end the same way, with
`The bundle's history holds the nanoseconds` and `The bundle's history holds the text`: no event
log or stream shows a property whose column is gone.

On a bundle that still has the column its declared type decides, as anywhere: `decimal` over a
`DOUBLE`, `date_parse` and `json_keys` over a `VARCHAR`, any other pair refused. Strict on every bundle: a source
table, kind or membership the config names (no corrupter operation removes a
table), and every rule over a column that is present — a retyped column is read at
its sidecar type and its type rules apply. An absent column is omitted rather
than exported all-`NULL`, since a `NULL` column would claim "unknown" for values
the bundle carries under another name or not at all; it is never refilled from its
orphaned `history` rows, which would hide the defect the corrupter injected. One
example line, a `dim_courier` column `capacity__units` over a bundle that dropped
`prop__capacity__units`:

`notice: table 'records__courier': column 'prop__capacity__units' is named by output table 'dim_courier' column 'capacity__units' (from) but is absent from this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it); omitted from the output`

**Every declared defect the export reaches is visible.** The mode renders what the
bundle states where the bundle states it; where each corrupter defect shows in a
dimensional export is the dimensional column of
[`defect-visibility.md`](defect-visibility.md) § The defect × mode table. The mode's
part, on any bundle:

- **One output row per bundle row of the grain.** A duplicated anchor record adds
  exactly its copy to that kind's records-grain tables; each copy's first hop reads its
  own reference cells, so after `duplicate_rows` then a `dangle_reference` of one copy,
  that copy's FK carries the dangling key and its sibling's the clean key. A duplicated
  target adds no row to any table that references it, and is a duplicate member in its
  own dimension. A duplicated membership row adds no fact row through a `via:
  membership` FK. Where a hop, lookup or membership row key reads one of several
  disagreeing copies, it reads the least value (the next hop's id, a lookup's terminal,
  a member id, a key); an SCD-2 dimension versions each copy apart (§ SCD-2 wide
  reconstruction).
- **Records cells at the tape's end.** A records-grain or type-1 table reads each row's
  own cells; an SCD-2 dimension closes with a closing version wherever a records row's
  cells disagree with its `history` (§ SCD-2 wide reconstruction). History-grain facts
  render `history` alone.
- **An orphaned reference renders its key** in its FK column (§ Foreign keys); a
  target the dimension's selection leaves out is still `NULL`.
- **A broken elected key is a notice.** Where a corrupt run nulled, mutated or
  duplicated a kind's `presentation_id` under a `presentation_id` election, the
  elected-key guard emits one `elected-key-duplicate` notice naming the edge (e.g.
  `fact_order.customer_key`) and the export proceeds: each dimension's identity column
  renders each row's own key, and every FK renders the record's least key
  ([`key-election.md`](key-election.md) § The elected-key uniqueness guard). An
  unmarked bundle refuses (`ElectedKeyDuplicate`).
- **`reference-unrenderable`.** An FK column whose typed rendering reaches no key for
  some rows — an orphan no corrupt run recorded, a member kind nulled over several
  targets, a dangle under a `presentation_id` type with no minted key — renders `NULL`
  there and draws one [notice](notices.md) per (table, column) with the row count.
  The count is of the compiled table's own output rows (its `FROM` and joins), so a
  `via: membership` fan-out counts each rendered row, and a `journey` table's count sums
  its parts. It is counted at the one-shot
  export, in every drip window and at every tier-2 ask, before any data is written.

### `init` inference contract

[`generate_init_config`](../../src/fabulexa_forge/exporters/dimensional/init.py) reads
the emit and emits a **commented candidate config** the author edits — a starting point
(~70–80% on a clean scenario) whose every `role` / `scd` proposal is author-authoritative,
confirmed or flipped, never a decision the engine enforces. The proposal is annotated
with the emit's forwarded documentation as YAML comments — scenario narrative, table
descriptions, per-property description/unit — under the shared
annotation contract ([`documentation-channel.md`](documentation-channel.md) § `init`
annotations); comments are not grammar, so the self-gating posture is untouched. The
required `title` is proposed from the emit's scenario name
([`companion-artifacts.md`](companion-artifacts.md) § The title).

**Role is read from the registries, never inferred from topology.** `init` proposes one
stub for every key of `Sidecar.types()` and `Sidecar.engine_kinds()` — one stub per kind,
over its one `records__<kind>` table — and takes each kind's role from
`Sidecar.role_of(kind)`. The registry's contract tokens `"dimension"` / `"fact"` map to
the config `role` tokens `dim` / `fact` — the only transformation between registry
value and emitted token. `init` proposes no `source.where` and no `state`: splitting one
kind into several output tables is the author's (§ Selecting rows: `where` and `state`).
The one `where` it writes is a role candidate's `fk.where`, which binds the edge to the
role the lifecycle declares (§ Edge candidates).

**Order and names.** The `keys` block, then one entry per type in name order — the
type's stub followed by its one journey fact when the type runs a lifecycle — then one
stub per engine kind in name order:

| Stub | Proposed name |
|---|---|
| type `T`, role `dimension` | `dim_<T>` |
| type `T`, role `fact` | `fact_<T>` |
| journey fact of `T` over all its lifecycles | `fact_<T>_journey` |
| engine kind `K` | none — the stub is written commented out with its `name` left for the author and `K`'s registry description beside it |
| a name equal to an earlier stub's | the later stub is written commented out, with a note naming the collision |

No active table name carries the base layer's machinery vocabulary: every active name
comes from a type the scenario named.

**Stubs.**

| Kind | Stub |
|---|---|
| role `dimension`, ≥ 1 tracked proposed column | `role: dim`, `scd: type2`, records grain, `key: [id, valid_from]`, `id` from `record_index`, the proposed columns, `valid_from` / `valid_to` |
| role `dimension`, no tracked proposed column | `role: dim`, `scd: type1`, records grain, `key: [id]`, `id` from `record_index`, the proposed columns |
| role `fact` | `role: fact`, records grain, `key: [id]`, `id` from `record_id`, the proposed columns, then its active fact edges (below) |
| type `T` running a lifecycle | a journey fact: `role: fact`, `grain: journey`, `kind: T`, `lifecycles` every lifecycle of `T` in registry order, `key: [<T>_id, lifecycle, run, entered_sim_time]`; columns `<T>_id` (an `fk` to `dim_<T>` via `reference` when `T` is a dimension, else `from: record_id`), `lifecycle`, `run`, `state`, `entered_sim_time` from `sim_time`, `entered_at` and `left_at` as `derived: timestamp` of `sim_time` and `lead_sim_time` |

A dimension stub is type-2 exactly when a column it proposes is tracked: its
`temporal_class` is `tracked`, so its value can change over the run. `history_tracked`
alone does not decide it: a `constant` column may be history-tracked, and its one
genesis row versions nothing. A type's lifecycle columns are not among a dimension
stub's proposals, and its supply timelines and reference columns are offered as
candidates, so a dimension whose only tracked columns are lifecycle, supply or
reference columns is proposed `scd: type1`. The journey fact carries the lifecycles'
states over time (§ The journey grain). A fact stub keeps its type's lifecycle columns: a
fact is never type-2, so they cost one value per record.

**Proposed columns.** On every records stub, the kind's payload and presentation
columns in sidecar order, less `slice_only` columns (one `slice-only-column-omitted`
notice each), reference columns (a `prop__` column carrying `references` or
`references_kinds`), which become active fact edges or candidates, and — on a dimension stub — the type's
lifecycle columns (those the sidecar marks `engine_written` `lifecycle_state`,
`lifecycle_run` or `lifecycle_entered`) and its supply timelines (below). On a type with more than one origin entry,
`{name: origin, from: origin}` (its comment listing each origin id with its form and
name) and `{name: origin_number, from: origin_number}` follow `id` as commented lines,
under the sentence saying why they are left out; uncommented, each is a column the stub
takes ([`origin-columns.md`](origin-columns.md)). A column the sidecar marks `time: instant` is
proposed `{name: <p>, derived: {timestamp: {source: prop__<p>}}}` in place of its `from:`,
per version on a type-2 stub, and the raw integer where no anchor resolves. Under one
marked `time: duration` stands a commented `derived: duration` candidate, its unit the
author's ([`value-rendering-elections.md`](value-rendering-elections.md) § Rationale).

**Active fact edges.** On a fact-role type's records stub, after the proposed columns,
each fixed (single-target) reference `prop__<p>` of `temporal_class: constant` whose
target `T` is a declared type is proposed **active**, in sidecar column order, so the
unedited proposal's facts carry their dimension keys:

| Edge | Active column |
|---|---|
| constant fixed reference `prop__<p>` to a dimension-role type `T` | `{name: <p>_id, fk: {to: dim_<T>, via: reference, path: [prop__<p>]}}  # proposal: constant reference to dimension-role '<T>'` |
| constant fixed reference `prop__<p>` to a fact-role type `T` | `{name: <p>_id, correlation: prop__<p>}  # proposal: constant reference to fact-role '<T>'` |

Every other edge of a fact type stays a candidate: an any-kind reference, a tracked
reference (the records grain would read the record's last value, not the fact's), a
reference into an engine kind (its stub is commented out and its name is the author's),
and every membership edge (without a role `where` it fans the fact out per binding; a
role candidate carries its declared role's `where`, but which roles a fact keys on is
the author's, and a declared role may bind no row). Dimension stubs, journey facts and
engine-kind stubs gain no active edge. The `fk` renders the target's `record_index`
election and the correlation stays `record_id`-space, as the dim and fact ids do
([`key-election.md`](key-election.md) § Boundaries), so the two agree.

**Supply candidates.** A type's supply timelines are its `tracked` columns the sidecar
marks `engine_written` `capacity` or `booking_supply`, the `capacity__queue` reference
apart: the engine's bookkeeping of what is free, not attributes of the entity. On every
dimension stub, type-1 or type-2, each is one comment candidate after the proposed
columns, `{name: <p>, from: prop__<p>}`, with its versions-per-record ratio and the
advice to keep its changes as a fact at grain `history_interval`. Uncommented, it
exports on either stub.

**Edge candidates.** On each records stub that is not type-2, one comment candidate per
reference edge of the kind not proposed active, read through the same reference graph
and membership locator the export uses:

| Edge | Candidate |
|---|---|
| fixed reference `prop__<p>` to a dimension-role kind | `{name: <p>_id, fk: {to: <target's stub name>, via: reference, path: [prop__<p>]}}` |
| fixed reference `prop__<p>` to a fact-role kind | `{name: <p>_id, correlation: prop__<p>}` |
| any-kind reference `prop__<p>` | one `fk` candidate per dimension-role kind in `references_kinds`, named `<p>_<kind>_id`, with `path: [{column: prop__<p>, kind: <kind>}]`; and, when any listed kind is fact-role, `{name: <p>_id, correlation: prop__<p>}` followed by `{name: <p>_kind, from: ref_kind__<p>}` |
| membership reference field `<f>` of a collection `<c>` the kind owns, not a collection of role bindings | one `fk via: membership` candidate per dimension-role kind in `member__<f>__kind`'s `references_kinds`, with `property: <c>` and `member_field: <f>` |
| a collection of role bindings `<c>` (`engine_written: roles`) of a type | one candidate per role the type's lifecycles declare in `<c>` whose `kind` has role `dimension`, in lifecycle then role order: `{name: <role>_id, fk: {to: <stub of the role's kind>, via: membership, property: <c>, member_field: bound, where: {elem__role_name: <role>}}}`. A role name two of the type's lifecycles declare in `<c>` adds `elem__lifecycle: <L>` to its `where`. Bound to one role, the edge does not repeat a record bound to several roles; it is bound by role, not by run, so a record that binds the same role again (a second run) repeats its row, and the comment says so. A role no row holds is proposed too, and the comment says so: the declaration, not the rows, is what `init` reads. When two candidates are named `<role>_id` — a role name two lifecycles declare, or one name in both `roles__bound` and `roles__output` — the comment says to rename one: two columns of one name are refused at load |

A target's stub name is `dim_<T>` for a type and, for an engine kind `K`, the
placeholder `<name of the K table>`, since that stub's name is the author's.
Candidates are named from the property, the author's domain word, never from the
target kind alone.

**Gate-clean by construction.** The active part of the proposal — every type stub and
every journey fact, unedited — loads and exports without error on a conformant emit:
every active column reads a declared column of its grain, no active column is a mode a
type-2 table refuses (no edge candidate is active, no active fact edge sits on a type-2
stub, and no identity sibling is proposed), the journey fact's `fk` and every active
fact edge's `fk` is a zero-hop `via: reference` edge to a stub `init` itself proposed,
every active correlation is a raw `prop__` reference to a fact type, and every key column
is horizon-invariant.

**Every tracked column on a type-2 stub, and every supply candidate, carries its
versions-per-record evidence.** A tracked
column with many versions per record is operational state wearing an attribute's
name, and proposing it as an SCD-2 column materializes a dimension that many times
its record count — a scenario's own stock counter can run to a hundred versions per
record. `init` states the ratio in the column's comment,
sourced from the sidecar's advisory `row_census` ([`reader.md`](reader.md)). The
ratio never decides the proposal: no threshold separates an attribute from a timeline,
and the ratio grows with the length of the run. What the sidecar declares decides it
(`temporal_class` and `engine_written`), and moving a scenario's own column to its own
fact grain is the author's call, made against evidence instead of against a measurement
they would otherwise take only after exporting and profiling.

When the emit carries no census, or the census enumerates no rows for that series,
the comment says so explicitly. Silence would read as *measured, and fine* on
exactly the emits where nothing was measured.

`init` trusts a conformant emit exactly as the engine does — it does not re-validate —
and relies on C12's registry consistency: every records kind is a declared type or an
engine kind, so `init` does not re-check coverage. A role outside the enum surfaces as
the reader's `RegistryValueError` from `Sidecar.role_of`.

**Column proposals are role-scoped.** The proposal loop classifies every
records column through the reader's records-column taxonomy
([`reader.md`](reader.md) § The records-column taxonomy) and proposes **payload
and presentation columns only**. Identity columns (`fork_path`, `record_id`,
`record_index`, `origin`, `origin_number`, `ref_kind__<name>`, `ref_index__<name>`)
are never proposed, save `record_index` as a dimension's key (`origin` and
`origin_number` are commented lines on a multi-origin type); the structural lifecycle columns (`created_sim_time`, `active`,
`deactivated_at`, `last_mutation_sim_time`) are never proposed either — the SCD-2
stub's `valid_from` / `valid_to` are `history`-derived. Engine-written `prop__`
columns are payload, proposed like any other save a dimension stub's lifecycle
columns and supply timelines. `slice_only` columns join the never-proposed set
([`slice-only.md`](slice-only.md)); the skip is column-level — it never removes a kind
from proposal. Any base column is reachable by explicit author projection: identity
columns are neither proposed nor specially forbidden in author config — a base column
named explicitly projects faithfully, as any base value does.

**The natural-key advisory and the `keys` proposal.** When the emit's
`presentation_keys` block carries a claim for a proposed kind, the kind's stub
carries one comment naming `presentation_id` as the contract-declared natural key
and its `unique_within` scope. No claim, no comment — and no config grammar
change: the advisory is a comment, never a field. `init` also proposes the
cross-mode `keys` election block — `record_index` active for every kind, each
kind's resolvable alternatives (`record_id` always, `presentation_id` where the
kind carries a claim) offered as swap-not-join comments — and aligns its dim
stubs with it: every proposed dim's `id` column sources `from: record_index`, so
the dim-key agreement check holds by construction; proposed `fk`s, active or
candidate, are `target_key`-free ([`key-election.md`](key-election.md) § `init` proposals).
`init` consults the reader's strict accessor and shares its strict-on-read
behavior — an incoherent present block refuses `init` too
([`reader.md`](reader.md) § The presentation-keys registry is strict on read,
[`declared-keys.md`](declared-keys.md)).

`init` is a pure function of `(emit, code version)`: types, then engine kinds, each in
name order; no topology traversal, RNG, or clock participates. The CLI
`init` verb reports any `ReaderError` or `ExporterError` as a clear stderr message with
a non-zero exit.

## Invariants

1. **Determinism.** The exporter is a pure function of `(emit, config, code version)`:
   identical output rows in identical order. Every table carries an `ORDER BY` total
   on any bundle (§ Determinism and ordering); ordinals append `record_id` as a tie-break.
   No RNG, clock, or network. CSV output is byte-identical across runs; DuckDB output
   is content-identical.
2. **Faithful reshaping.** Every output value traces to a base-layer value. An
   unmapped `value_map` value, an FK whose path breaks before its last hop, and a
   declared-but-unfillable column resolve to a **typed** `NULL`, never a fabricated
   value. An orphaned reference renders the bundle's own cell or the orphan key the
   corrupter recorded in `base.json`, never a key the export invents.
3. **Reader-first.** Every table and column fact flows from the `Sidecar`; the engine
   hard-codes no column list, opens `run.duckdb` only through `Emit`, and the writers
   read input only through `Emit.query_typed` and `Emit.query_typed_batches`.
4. **Every declared table is emitted.** A grain that resolves to zero rows yields an
   empty *typed* table (DuckDB) or a header-only file (CSV), never a dropped table —
   so the declared star schema is always present downstream. Both writers obey this
   identically. The one exception is a marked bundle's table whose `key` loses a
   column: it cannot be built, and is omitted with a notice (§ Over a corrupted
   bundle).
5. **Trunk-only.** An emit whose sidecar enumerates more than one branch is refused at
   `build_query_specs`.
6. **Author owns role and grain.** The engine never infers `role` or grain; `init`
   only proposes a candidate.
7. **Lookup enrichment is temporally exact.** An accepted `lookup` column reads only
   `temporal_class: constant` columns along its entire path, so its projected value is
   independent of `slice_at` and equals the value that held at the output row's
   interval. A path that reads any `tracked` or `slice_only` column, or a column whose temporal pair
   is unavailable, is refused at `build_query_specs` — never silently approximated.
8. **Authors no base-table SQL.** The engine names no base table in SQL it writes; it
   composes the reader's faithful-read builders and the derivations layer's interpretive
   relations and represents over them. A base-table name appears only inside an embedded
   reader or derivation relation.
9. **`init` requires a declared role.** It reads warehouse role through
   `Sidecar.role_of` and has no inference fallback; a role outside the enum is refused
   (`RegistryValueError`), not guessed.
10. **`init` derives role from the registry, never from topology.** Role for every kind
    is read from the type and engine-kind registries; reference topology influences no
    role or exclusion decision.
11. **`init` column proposals are role-scoped.** Only payload and presentation
    columns are proposed (plus `record_index` as a dimension's key; `origin` and
    `origin_number` only as commented lines on a multi-origin type); other identity columns, structural lifecycle columns, a
    dimension stub's lifecycle columns, and `slice_only` columns never are.
    Explicit author projection remains the path to any base column — except a
    `slice_only` column, which `SliceOnlyColumnRefused` rejects. The active part of
    the proposal names no table in the base layer's machinery vocabulary and loads
    and exports unedited on a conformant emit.
12. **The `slice_only` posture.** No config-referenced value-read resolves to a
    `slice_only` column, or to the identity sibling of one; the rules run always-on,
    full export included ([`slice-only.md`](slice-only.md)).
13. **Version structure is independent of rendering.** No rendering election creates,
    merges, suppresses, renumbers, or reorders an SCD-2 version row; `valid_from` /
    `valid_to` are computed from raw bounds regardless of any value election on
    the table. The one merge the mode composes (a version whose presented source
    values repeat the previous one's: a tracked any-kind reference naming the same id,
    a write to keys every reader's `json_keys.keep` leaves out, or an exact duplicate
    `history` tick) compares source values, never rendered ones, so two
    versions whose rendered values collide both emit.
14. **Source-class-blind rendering.** For the same source value, the rendered
    output is byte-identical whether the value was read per-record or per-version —
    an election has one semantics; the source class only selects which rows supply
    values.
15. **Key identity.** On every table of every config that loads, the declared `key`
    is a stable row identity — a row keeps its key at every horizon at which it
    exists (`KeyColumnsStable`). A load-time fact of every mode entry (`export`, the
    incremental driver, the shaped playback head), independent of delivery class.
16. **FK closure.** On every table of every dimensional export — full, windowed, or a
    shaped playback ask — every non-`NULL` FK value whose target is a record of the
    destination kind equals the value of the elected-surface key column (the
    destination's `key` column projecting `record_id`, `record_index` or
    `presentation_id`) on at least one row of its destination dimension at the same
    horizon; on a type-2 or history-grain dimension several rows carry it. Principle
    #4 for the mode, dimensions narrowed by `where` or `state` included. An FK whose target is no record — a
    reference a corrupt run orphaned — carries the bundle's own dangling key, the
    declared defect.
17. **Versions follow projected columns.** A type-2 table's versions of a records row
    start at exactly the distinct change instants of the tracked columns the table
    projects — one version per tied state at an instant, and the closing version at
    `slice_at` where the row's cells disagree with `history` — and no two consecutive
    versions carry the same source value in every projected tracked column.
18. **A corrupted bundle exports best-effort.** On a marked bundle a column the
    config names and the bundle's table lacks is omitted, or its predicate matches no
    row, with one `column-absent-from-corrupted-bundle` notice per (bundle table,
    column, config site), and the export carries on; on an unmarked bundle the same
    name raises. An omitted table takes every fk into it along, so FK closure
    (invariant 16) holds on the export that lands (§ Over a corrupted bundle).
19. **One output row per bundle row of the grain.** A duplicated anchor adds exactly its
    copy, and a duplicated target or membership row adds none. The one edge that fans a
    grain row out is `via: membership` over several *distinct* members.
20. **A journey row has a state and a run.** Every `journey` row holds a run of 1 or
    more; a run change opens a row even when the state's name repeats; and no row starts
    an interval the lifecycle's series does not record.

## Validation Rules

Two phases, by recoverability. **Parse-time** failures (malformed config, before any
emit is touched) raise `ConfigError`; **business-rule** failures (a well-formed config
that does not fit *this* emit) raise `ExportError` at `build_query_specs` before any
SQL is emitted.

Parse-time validation is the Pydantic model validators in
[`config/models.py`](../../src/fabulexa_forge/config/models.py): exactly one column
source mode; exactly one `derived` sub-field; exactly one `date_ref` shape, a
`date_ref` only under a `date_dimension` block, and `dim_date` reserved while the
block is present ([`date-dimension.md`](date-dimension.md) § Validation Rules); `scd` set iff `role == dim`; source
fields matching the grain (`property` required on history and membership grains and
refused on `records` and `journey`; `lifecycles` required, non-empty and duplicate-free,
on `journey` and refused elsewhere; `state` only on `records`; a history grain's `where`
exactly the key `value`, a journey grain's only `lifecycle` / `state` / `run`); the
spellings `filter` and `value` refused, naming `where`; membership FK fields (`where`,
`member_field`, `property`, `as_of`, `member_path`) only on `via: membership` and `path`
only on `via: reference` and `via: value`; `fk.where` refused on a membership-grain table's plain
membership fk (the grain row already is the binding, so there is nothing left for
the predicate to narrow — `source.where` narrows rows there; the point-in-time
`as_of` form keeps `where`); a `lookup` `path` only with its `to` set; each `path` /
`member_path` entry a string or a `PathHop` carrying exactly a non-empty `column` and
`kind`; and non-empty collections.
Predicate values carry their own well-formedness rule on the value type rather than on
the models
([`row-predicates.md`](row-predicates.md) § Validation Rules), and `other_where`,
the grammar's one required predicate mapping, must name at least one entry.

The `SingleBranch` guard is the derivations layer's `require_single_branch`
([`derivations.md`](derivations.md)), invoked from `export_dimensional` before the
sidecar business rules — one implementation shared with every other mode, with one
error message. The remaining business rules run against the sidecar in
[`validation.py`](../../src/fabulexa_forge/exporters/dimensional/validation.py):

| Rule | Checks |
|---|---|
| `SingleBranch` | Exactly one branch — the layer's `require_single_branch`, not in `validation.py` |
| `SourceTableExists` | The `records__<kind>` / `history` table for each source is in the sidecar, and a membership source's table is found by its entry's `record_kind` and `property` |
| `KeyColumnsDeclared` | Every `key` entry is a declared column of its table |
| `ProjectionColumnExists` | Each `from` / `correlation` source — and each `derived: value_map`'s and `date_ref` parse shape's `from` — exists on the grain's projectable surface; no cross-table reach |
| `FkTargetIsDim` / `FkIntoJourneyTable` | Each `fk.to` names a declared `role: dim` table, and not a `journey`-grain one: a journey row is an interval, and an FK names a record. The refusal points at a `records`-grain dimension of the kind |
| `ReferencePathResolvable` | A `via: reference` FK has exactly one hop path from the anchor kind to the dim's source kind over the reference graph (any-kind hops included), or a `path` hint the hop-by-hop rules accept (§ Foreign keys). Error `"no reference path for '{table}.{column}': {reason}"`; an ambiguity names every candidate path. A `via: value` FK's chain resolves under the same rule from the kind its value lands on, and its `path` starts with the grain's property |
| `FkValueNotReference` | A `via: value` FK is on a `history_point` or `history_interval` grain whose `property` is a reference; the message names the grain and the two that carry a value, or the property and its kind. The same in a one-shot and an incremental export |
| `MembershipEdgeResolvable` | A `via: membership` FK's table is found by `(record_kind, property)` under the edge form's owner kind (`property` names it when the kind owns several collections); every `where` key is a real element or member column of the table (an owner column is refused there); `member_field` resolves among the reference fields (inferred when unique); the edge form's member kind is in `member__<member_field>__kind`'s `references_kinds` — decided from the sidecar, no data read (§ Foreign keys) |
| `SourceSelection` | Runs before every other predicate rule and the absent-column rule. A `where` or `other_where` key that is a lifecycle's state column is `StateColumnAsWhereKey`; a `state` key the kind does not run is `StateLifecycleUnknown`; a `journey` grain's `lifecycles` entry the kind does not run, or a kind that is not a declared type, is `JourneyLifecycleUnknown`, with the kind's lifecycles and the close match |
| `PredicateValueDeclared` | Every element of `source.where`, `source.state`, `fk.where` and `other_where` casts to its column's type and lies in its declared domain, through the check every mode shares ([`selection-spine.md`](selection-spine.md) § The value check): `PredicateValueUncastable`, `PredicateValueOutsideDomain`, `PredicateSelectsNothing`. A history grain's `value` checks against the history property's own declaration, and so does an `other_where`'s `value` whenever the entries leave exactly one tracked property of the grain's kind: one name, a one-element list, a list with null, a `not_in`, or a kind that tracks one ([`row-predicates.md`](row-predicates.md) § Literal typing). A value outside it is refused: the counterpart would match no row, and the column would be all `NULL` |
| `MembershipOwnerWhereNotConstant` | A `membership` grain's owner-side `where` key is creation-constant: the owner is read at the tape's end, so only such a column selects the same rows at every horizon. An owner-side key that is no row-selection column (a structural, identity or lifecycle-mechanism column, a bare name) is refused as unresolved |
| `column-absent-from-corrupted-bundle` (notice, marked bundle only) | A column site (`from`, `correlation`, `lookup`, a derived column's input, `fk where`) or a table predicate (a `where` key, a `state` entry's column) naming a column the bundle's table lacks; on a marked bundle the name resolves as absent with its site's result (§ Over a corrupted bundle) in place of the error an unmarked bundle raises for it (`ProjectionColumnExists` for a `from`; for a predicate key, the reader's `ColumnNotFoundError` on a `prop__` / `ref_*` key, else `PredicateKeyDeclared`). History-grain sites are not column sites. Through the [notice channel](notices.md), in output-table order: predicate keys, then columns in declaration order |
| `InstantFormatMissing` | Every column that carries a marked instant names a format (§ Timestamp source and the runtime anchor); all of a config's at once, before the other rules. A `derived: timestamp` without `as` over a marked column and no anchor is `TemporalRenderRequiresAnchor`, listed likewise |
| `SliceOnlyColumnRefused` | No config-referenced value-read resolves to a `temporal_class: slice_only` column ([`slice-only.md`](slice-only.md)), or to a `ref_kind__<name>` / `ref_index__<name>` whose sibling `prop__<name>` is `slice_only` (the message names the identity column and its sibling; a `key` entry is refused through its column's own value read). The surface list is exhaustive over the grammar: `from`, `correlation`, records `where` keys, `value_map.from`, `derived: timestamp` `source`, `derived: elapsed` `correlate_on` / `start_source` / `end_source` / `other_where` keys, `derived: date_parse` `from`, `derived: decimal` `from`, `derived: json_keys` `from`, `date_ref` `source` / `from` (the bound shape reads no base column and contributes no name), `fk via: reference` resolved-path hop columns (the check runs over the hops the resolution actually traverses, advancing by each hop's target kind; a `via: value` FK's hops past the first), `fk via: membership` `member_path` hop columns and `as_of`. (`lookup` reads are `LookupColumnSafety`'s. Membership element and member predicates and history-grain scoping are outside the population — those columns carry no class; a membership grain's owner keys are `MembershipOwnerWhereNotConstant`'s.) Always-on, full export included |
| `OrdinalRefsSiblings` | `ordinal.partition_by` / `order_by` name sibling output columns of the same table |
| `TimestampSourceAvailable` | Each `derived: timestamp`'s `source` and each `date_ref` instant shape's `source` is available on the table's grain: an instant-carrying structural column of the grain's table category (resolved through the reader's structural-temporal surface, not a private list), the grain's virtual interval-end column where the grain defines one, or a `prop__<name>` present on the grain's projectable surface; for a `derived: timestamp` also a history grain's `value` and a membership's `elem__<f>` (§ Timestamp source) |
| `TemporalRenderRequiresAnchor` | Every explicitly-elected instant rendering — `derived: timestamp`'s `as`, the `scd_window` object form, or a `date_ref` instant or bound shape (each inherently a `date` election) — has a resolved effective anchor; naming the column when it does not ([`temporal-elections.md`](temporal-elections.md)) |
| `ElapsedBoundIsSimTime` | `start_source` and `end_source` of a `derived: elapsed` are each a sim time or another column of a numeric type: an integer of any width, `FLOAT` / `DOUBLE` or `DECIMAL`, read as nanoseconds. Every other declared type is refused. Over a history grain `value` has the declared type of the one property its rows are of (the one the `other_where` entries leave at the start, the grain's at the end); over rows of no one property of the grain's kind it is text, and refused. A property whose records column a corrupt run dropped or renamed has no declared type: its rows are read as integers, and a text that is none is `NULL`. A date names a day, not an instant: measuring from it would invent a time of day and a zone, and would move with a rebase while the date does not; deliver it as a column and subtract in the exported data. The message names the bound's config path, the type and what to do |
| `DateParseSourceColumn` | Each `derived: date_parse`'s and each `date_ref` parse shape's `from` resolves off the grain's projectable surface and carries a declared VARCHAR type (§ Derived columns); not `slice_only` |
| `DateRefWindowBoundRequiresScd2` | A bound-shape `date_ref` (`{scd_window: valid_from \| valid_to}`) declares on an `scd: type2` table — the version window it addresses exists only on a versioned dim. Always-on, full export included, a pure function of the declaration; runs in the per-column loop ahead of `TemporalRenderRequiresAnchor`, the one ordering that matters, since no other per-column rule reads the shape ([`date-dimension.md`](date-dimension.md) § Validation Rules). Error: `"column '{name}' on table '{table}': date_ref scd_window: {bound} addresses the SCD-2 version window, and the table is not scd: type2"`. Implementation: [`validation.py`](../../src/fabulexa_forge/exporters/dimensional/validation.py) `check_date_ref_window_bound_on_scd2` |
| `DecimalSourceIsDouble` / `JsonKeysSourceIsVarchar` | Each `derived: decimal`'s / `derived: json_keys`' `from` resolves off the grain's projectable surface and carries a declared DOUBLE / VARCHAR type respectively ([`value-rendering-elections.md`](value-rendering-elections.md) § Validation Rules) |
| `DurationSourceIsInteger` / `BoolParseSourceIsVarchar` | Each `derived: duration`'s / `derived: bool_parse`'s `from` is a payload column declared an integer type / VARCHAR ([`value-rendering-elections.md`](value-rendering-elections.md) § Validation Rules) |
| `DurationNotWhole` / `BoolTextUnmatched`; `duration-not-whole` / `bool-text-unmatched` (notices) | Every rendered value is a whole number of the unit / one of the two texts: raised by the write on an unmarked bundle; on a marked one `NULL` and one notice per column, after the `history-value-uncastable` ones and before any write ([`value-rendering-elections.md`](value-rendering-elections.md) § Inexact and unmatched values) |
| `JsonKeepOnHistoryGrain` | No `derived: json_keys` column of a `history_point` or `history_interval` table sets `keep`; the message points at an `scd: type2` dimension ([`json-keys.md`](json-keys.md) § Validation Rules) |
| `json-key-unseen` (notice) | Each key a `json_keys` column names is in some value of its column in the whole emit; one notice per (table, source column, key) that is not, after the compile and before any write, a window compiling it at the end horizon alone ([`json-keys.md`](json-keys.md) § A named key no value has) |
| `Scd2ColumnModeSupported` | Every column of an `scd: type2` table uses an admitted mode — `from`, `null`, `derived: scd_window`, or a pure per-row value rendering (`derived: timestamp` / `date_parse` / `value_map` / `decimal` / `duration` / `bool_parse` / `json_keys`, or `date_ref` in any shape — the bound shape reading the version relation's bounds directly), evaluated per record for untracked sources and per version for tracked ones (§ SCD-2 wide reconstruction). `fk`, `correlation`, `derived: ordinal`, and `derived: elapsed` are refused; the error names the column, the table, and the offending mode. The source-type gates (`DecimalSourceIsDouble`, `JsonKeysSourceIsVarchar`, `DateParseSourceColumn`, `TimestampSourceAvailable`) and the export-time guards apply to tracked sources through the same sidecar declared-type authority — the declared type is a sidecar fact independent of source class |
| `Scd2TrackedSiblingRefused` | No column on an `scd: type2` table reads `ref_index__<name>` or `ref_kind__<name>` whose sibling `prop__<name>` is history-tracked, through any read the table admits (`from`, the `derived` value renderings, `date_ref`); runs in the per-column loop after `Scd2ColumnModeSupported`, before any SQL. The error names the table, the column and the tracked property, and states the remedy: project `prop__<name>`, which carries the reference per version, or read the sibling on a type-1 dimension or a records fact |
| `Scd2NeedsHistory` | An `scd: type2` table declares a `valid_from` `derived: scd_window` column in `key` (a `date_ref {scd_window: valid_from}` key does not satisfy it — a date-grained key cannot identify a version), the emit carries the `history_tracked` flag, and the table projects at least one tracked column (`projected_tracked_props` non-empty — the kind having tracked columns is not enough; flag-authoritative, so a tracked-but-unchanged column qualifies). A flag-absent emit is refused — re-emit with `history_tracked` — never reconstructed by `history`-table inference. A table projecting no tracked column is refused with the remedy: project a tracked column, or declare `scd: type1`. A table whose tracked columns a marked bundle lacks is not refused: it keeps one version per record (§ Over a corrupted bundle) |
| `LookupColumnSafety` | A `lookup` column resolves and reads only temporally exact data: the terminal `records__<kind>` table and its `prop__<property>` exist; a unique reference path resolves from the anchor kind to `to` (or the `path` hint validates hop-by-hop); the terminal property plus every traversed hop column are `temporal_class: constant`; a zero-hop self lookup is not on a `records` grain (redundant with `from`); and the table is not `scd: type2` (the SCD-2 wide builder does not project lookup columns) |
| `PredicateKeyDeclared` | On an unmarked bundle, every grain predicate key (a records or membership `where` key, a `state` entry's column) is a column of the bundle table it reads, and so is every such key of an fk destination dim in the population the fk closes over. Error: `"output table '{table}' ({where\|state}): column '{column}' not found on '{bundle_table}'"`, raised at plan time, before any write; it runs after the declaration's other rules, so a `prop__` / `ref_*` key still gets the reader's `ColumnNotFoundError`. On a marked bundle the key is the `column-absent-from-corrupted-bundle` notice instead |
| `ExcludeNamesDeclared` | Every `exclude.kinds` entry is a record kind of the emit and every `exclude.tables` entry one of its sidecar tables; a misspelt or stale name is refused, not silently excluding nothing. Errors: `"exclude.kinds names '{kind}', which is not a record kind of this emit"` / `"exclude.tables names '{table}', which is not a table of this emit"`. Runs first in `resolve_table`, so every compile path (export, window, shaped ask) refuses alike |
| `ExcludedKindNotSourced` | No declared table sources an `exclude.kinds` kind |
| `ExcludedTableNotSourced` | No declared table's source resolves to an `exclude.tables` sidecar table name |
| `check_reserved_presentation_name` | No author-named output column is `last_mutation_sim_time` — a reserved output name (the presentation-name posture; § Output naming). The shared check in [`exporters/reserved_names.py`](../../src/fabulexa_forge/exporters/reserved_names.py); the value channels freely under any other name |
| `ReservedTableName` | No declared table is named `_export_meta` / `_export_windows` — the incremental driver's bookkeeping tables. Always-on, full export included, through the shared predicate in [`exporters/reserved_names.py`](../../src/fabulexa_forge/exporters/reserved_names.py) (the source mode's posture at every plan build), so a one-shot export and a later drip on the same target agree by construction; runs immediately after `check_reserved_presentation_name` |
| `KeyColumnsStable` | Every `key` column of every table is a horizon-invariant value channel under the windowing module's one reading ([`incremental.md`](incremental.md) § Horizon windowing — horizon-invariant value channels): a row keeps its key at every horizon at which it exists. Always-on, every delivery class, full export included — the declared `key` is the table's row identity and recorded warehouse PK, and an identity that changes is wrong one-shot exactly as under a window. Conservative: a channel whose constancy the sidecar cannot establish (a producer-added column outside the structural set, an undeclared `prop__` column, a `prop__` column declaring neither temporal attribute, a `via: reference` fk, or a `via: value` one with a further hop, on an emit without `history_tracked` flags) is refused, not admitted, with the unknown constancy named as the varying source. Constancy keys on `temporal_class`, aligned with `LookupColumnSafety`: a `temporal_class: constant` property is admitted whatever its `history_tracked` flag — `history_tracked` answers the SCD-class question, not "does this value change" (contract § Column temporal semantics), so a projection-minted presentation column (`constant` with `history_tracked: true`; its history holds only its genesis row) is key-eligible — and the sidecar `immutable` flag is never consulted. Runs last among the per-table rules, after every rule the reading presumes (`KeyColumnsDeclared`, `ProjectionColumnExists`, `OrdinalRefsSiblings`, `FkTargetIsDim`, `ReferencePathResolvable`, `MembershipEdgeResolvable`, `LookupColumnSafety`), so those refuse under their own identities first — the position the delivery classifier occupies, reading the same function. The first varying channel in `key` order refuses, naming the table, the column, and the varying source. Stability, not uniqueness (§ Boundaries). A `date_ref` column in `key` is horizon-invariant iff its source column is, under the reading `derived: timestamp`'s `source` / `date_parse.from` share; a bound-shape `date_ref` is admitted for `valid_from` and refused for `valid_to`, the reading `derived: scd_window` has. `ref_kind__<name>` / `ref_index__<name>` are invariant iff their sibling is `constant`; `origin`, `origin_number`, `record_index` and a membership grain's `join_index` always are; an `fk` into a narrowed population varies unless that population is a `records` `where` on horizon-invariant columns (§ Foreign keys); every `journey` column but `lead_sim_time` is invariant — the full reading is [`incremental.md`](incremental.md)'s. Implementation: [`windowing.py`](../../src/fabulexa_forge/exporters/dimensional/windowing.py) `check_key_columns_stable` |
| `DateRefOutOfRange` | The one data guard: every non-`NULL` `date_ref` value in every compiled relation lies in the declared `date_dimension` range, probed by `MIN` / `MAX` beside the two bound keys through the one key authority; the last pre-write gate of the invocation, the window, and the shaped ask ([`date-dimension.md`](date-dimension.md) § The range guard) |

The engine does not validate author `role` against the declared role: role is
author-authoritative (Principle #7), and the registry informs only `init`'s proposal.

`ReferencePathResolvable`, `MembershipEdgeResolvable`, and `LookupColumnSafety` share
the reference-resolution derivations' path-resolution logic
([`derivations.md`](derivations.md)), so validation's "is this resolvable?" and the
executed resolution give one answer; all three read the sidecar (the temporal pair
included), never base tables.

`build_query_specs` and every entry point that can emit a notice take a required
`notice_sink` ([`notices.md`](notices.md)); the CLI supplies the stderr renderer.

Output `fmt` is not a business rule: it is a CLI argument, so `cmd_export` rejects an
unknown `--fmt` as a usage error before the emit opens, and `export_dimensional`
always receives a validated `Literal["csv","duckdb"]`.

## Rationale

- **Kind split = per-table selection, no `split` shorthand.** Each output table over a
  slice of a kind is its own declaration with a `where` on the column that separates
  the slice, or a `state` on the lifecycle that does; `init` proposes one stub per kind
  and leaves the split to the author. This matches the heterogeneous reality of
  per-decision facts (different correlation keys, extra columns, NULL-pads) and avoids a
  second abstraction a homogeneous-only case would need. A `split` block fanning one
  source into N templated tables is not added until a homogeneous case demands it
  (Principle #8).
- **The journey is a grain of its own.** A fact per lifecycle makes a student comparing
  pathways write a nine-way `UNION ALL`, and a `history_interval` over a state property
  carries no run, so its rows join no decision. A union over declared tables would still
  leave the run out. The grain names the concept, reads a lifecycle's state and run as
  the pair they are, and is checked against the registry.
- **A journey starts when the lifecycle does.** The span before a lifecycle's first start
  has no state. Keeping it would give every record one empty row per lifecycle it never
  ran (on nhs, 123,848 of 311,149 intervals) and put `WHERE state IS NOT NULL` on every
  query. The span stays reachable: it runs from the record's creation to its first
  journey row, and `history_interval` over the state keeps it as a row.
- **A proposed journey key names the raw instant.** A rendered wall clock is not
  injective: it truncates to the microsecond and repeats across a DST fall-back. A
  published config ships no raw instant: it keys on the rendered start once that is shown
  unique on its data, else on an `ordinal`.
- **Journey rows are lifecycle-major** because the table is built one lifecycle at a
  time (§ Determinism and ordering). Record-major order would need every lifecycle's
  intervals in one query, or staged through a scratch database by every executor. A
  reader who wants a record's whole timeline orders by it.
- **The history value's edge is a `via`, not a new grammar.** A history row of a
  reference names a record, so the edge's first hop reads that value in place of a
  records cell, and the pathfind, the closure and the surface are the ones every FK
  uses. Picking a type-2 destination's version at the row's time would be an as-of
  foreign key, a different feature.
- **`init` reads role from the registries, not reference topology.** Role is not
  recoverable from topology — a central dimension may point nowhere, a terminal event
  record also points nowhere, and a hybrid may be tracked, pointed at, and point out —
  and a topology heuristic is right only ~70–80% of the time. The emit declares each
  kind's role, so `init` reads the declaration directly through `Sidecar.role_of`: it
  runs no topology role heuristic and proposes no structural-island `exclude` entry.
  The engine never reads the declared role — role is author-declared (Principle #7)
  and the registry informs only `init`'s proposal.
- **SCD window columns are explicit `derived: scd_window` columns**, not columns
  synthesized implicitly from `scd: type2`. This keeps the column tier uniform — every
  output column names exactly one source mode — and lets the author choose the window
  column names.
- **Unmapped `value_map` values resolve to `NULL`**, faithful to the principle that
  the exporter never invents a mapping. An author who wants strictness lists every
  value.
- **Output naming is author-verbatim; prefix-stripping lives only in `init`'s
  proposal** (with the structural-column collision check there). The engine does no
  implicit renaming.
- **`fact` fidelity for multi-pick is enforced by making the binding the grain**
  (`grain: membership`), not by deduplicating decisions. Single-pick roles may be
  expressed either way.
- **Membership edges are selected by a `where` predicate over `elem__` columns, not a
  bare `role` string.** The contract fixes only four structural membership columns; the
  label, ordinal, and reference fields are all `element_schema` names the scenario
  author chose (`elem__role_name` / `elem__pick_index` / `member__clinician__id` are
  domain-specific, not contract columns — hardcoding them is a Principle #1/#2 hazard).
  So the membership FK takes `where`,
  `member_field` (which `member__<f>__id` to follow; inferred when unique), and
  `property` (which `membership__<kind>__<p>` table; inferred when the kind owns one).
  A global `membership_label_column` convention is a near-universal assumption the
  contract does not license. This also keeps "role" meaning only dim/fact.
- **A reference `path` hint is an ordered list of hops, not intermediate kinds.**
  Naming the edge column pins both the hop and its target kind, so it disambiguates
  two paths between the same kinds *and* two columns from one kind to the same next
  kind in one mechanism, rather than kinds plus a separate per-hop tiebreak (two
  constructs for one job). An any-kind column has several targets, so its hop names
  one with the `{column, kind}` object form; a bare any-kind entry is admitted only
  last, where the destination fixes its kind.
- **Any-kind references are edges.** The contract declares every target an any-kind
  column can name (`references_kinds`) and the per-row kind (`ref_kind__<name>`), so
  the edge is decidable from the sidecar and joins exactly like a membership edge
  narrowed by member kind. Without it a decision fact cannot reach the dimension of
  the record it decided about.
- **An FK into a narrowed dimension narrows rather than refuses.** A `where` or a `state`
  is the only way to split a type, so refusing an FK into a narrowed dimension would
  leave every table split from one type unjoinable. Narrowing adds no grammar and gives
  the warehouse's usual reading of a role-playing dimension: a fact row whose target is
  not in that dimension has no key in it.
- **The population is the destination's own grain relation.** One rule for every
  grain, read through the relations the destination already composes. A history- or
  membership-grain dimension does not hold every record of its kind either, so
  closing only over narrowed records grains would leave those edges dangling.
- **The elected-key guard checks the whole kind.** The narrowing applies to the
  resolved `record_id`, so the identity relation the render joins is the destination
  kind's whole relation. A guard that passes for the kind passes for every narrowed
  edge into it; checking a narrowed copy too would add a relation per edge and could
  never fail differently.
- **The membership grain is keyed on `join_index`.** The contract numbers one owner's
  rows densely in join order and keeps the number at every slice, so it is both the
  deterministic tie-break and a key an author can declare; element columns, which two
  rows of one owner may share, take no part in ordering.
- **An orphaned FK renders the bundle's raw value; a target left out is `NULL`.**
  An unknown-member row (Kimball's `-1 / Unknown`) would fabricate a dimension row and
  key — a new Principle-3 exception — and hide the defect behind a conformed pattern. A
  `NULL` FK plus a degenerate raw-id column is indistinguishable from "no reference",
  and the raw column would exist only if the author declared one. The dangling key
  teaches the orphan check, the most-taught warehouse data-quality check, and since no
  writer declares `FOREIGN KEY` constraints the load succeeds. A target outside
  the dimension's selection is a record the author chose not to model, so it keeps the closure's `NULL`.
  A dimensional writer that enforced FK constraints would reopen this.
- **One output row per grain row; a records grain reads each copy's own reference
  cells; every other joined relation is one row per `record_id`.** A copy agrees with
  its sibling only on `record_id` and `record_index`: a later operation in the same
  corrupt run (`null_cells`, `dangle_reference`, `mispoint_reference`) rewrites one
  physical row. One row per `record_id` on the anchor would render one copy's
  reference on both copies' rows and hide the other's own cell, so the path is keyed
  by the fold spine's `(record_id, row_ordinal)`, which adds no row. Hops past the
  first and anchors of other grains have no own row, so they read the least of
  disagreeing copies — the as-of tie rule, deterministic without a sort per join, as
  ranking copies by `copy_rank` in every join would need. A corrupter that rewrote
  one copy's `record_index` would reopen this; none targets the column.
- **The membership edge yields one row per `(owner, member)`.** The FK value is the
  member, so a second row for a member that left and rejoined would repeat the fact row
  with nothing new in it and break the fact's grain on a clean emit; `join_index`
  identifies the membership row, which is not the FK's grain. One row per owner would
  discard distinct members that each trace to the emit (Principle #3), so those stay the
  author's to narrow. Repeated `join_index` copies reduce first, to the least member id,
  because a later corrupt operation can rewrite one copy's member.
- **The SCD-2 closing version is per records row and compares with the as-of values
  at `slice_at`.** A conflicting duplicate can differ on a tracked cell and the
  dimension carries each copy's versions, so a per-record rule would have to pick one
  copy's cells. Comparing with the last version would close it at `slice_at` even when
  a post-slice `history` row started it later, a negative interval; the as-of
  comparison is the one the event outputs use, so a version output and an event output
  reconcile the same rows. An SCD-2 dimension that collapsed copies would reopen this.
- **No new column modes for the contract-added columns.** Each presents through an
  existing mode — projection, selection, reference edge, payload. An origin label or a
  lifecycle-state dimension would each be a new value source or a new grammar for
  something `value_map`, `where` and `state` already express.
- **The identity sibling of a tracked reference is refused on a type-2 table.**
  History carries no per-version value for `ref_index__<name>` or `ref_kind__<name>`,
  so a per-record read would stamp the slice value on every version — a wrong value on
  every version but the last, and common, since `capacity__queue` is always tracked.
  Refusing names the remedy; rebuilding the sibling per version would need a
  record-index join the mode does not otherwise make.
- **A type-2 table versions on the tracked columns it outputs.** Every lifecycle
  column is tracked, so versioning on the kind's whole tracked set gave a
  lifecycle-bearing dimension a version at every lifecycle change, identical to the one
  before in every column it outputs but the window — on a security-logs emit, hundreds
  of thousands of versions for about a hundred hosts. Boundaries from the projected set
  remove the cause whole. A table projecting no tracked column is refused rather than
  given one version per record from its creation: that is a type-1 table with a window,
  and would need a creation-instant read the mode does not otherwise make.
- **Version sameness is judged on source values.** Merging on rendered values would
  make version structure, and so `valid_from`, depend on a rendering election; a lossy
  rendering on a versioned column is the author's choice and is visible in the output
  (§ Invariants 13). A property under `json_keys.keep` is judged on its kept keys: a
  second, equal version would show when a hidden key moved.
- **`init` writes engine-kind tables commented out, unnamed.** An engine kind's name
  is the base layer's machinery vocabulary, and export tables are named from the
  domain; the registry gives no domain name for an engine kind, so `init` proposes its
  full shape and leaves the name to the author, who reads the description beside it.
  No export ability is lost: the author uncomments and names the stub.
- **`init`'s candidates follow the target's declared role.** A reference to a
  fact-role kind cannot be an `fk` (`FkTargetIsDim`), so offering one would propose an
  error; the degenerate correlation key is the warehouse's shape for it.
- **A fact type's constant fixed edges are proposed active.** With every edge a
  comment, the unedited star's facts carried no dimension key and joined nothing. A
  constant fixed reference to a type is safe to activate: a zero-hop edge to a stub
  `init` proposed, read at the fact's own grain. Tracked references stay candidates (a
  records-grain fact would read the last value, not the fact's), as do any-kind,
  engine-kind and membership edges (no target name yet, a fan-out per binding, or a
  role `init` declares but whose use as a fact key is the author's call). Keying fact stubs `from: record_index` instead was rejected: fact ids
  and correlations are `record_id`-space by contract, so it would break fact-to-fact
  joins.
- **A dimension stub offers its supply timelines as candidates only.** A supply
  timeline is the engine's running record of what an entity has free, written at every
  claim and release. As an active column it would make the dimension type-2 with a
  version per claim and release, none of them a change to the entity itself. Its
  changes belong in a fact; the column stays one uncomment away for an author who wants
  it on the dimension.
- **`init` proposes one journey fact per type.** One table over all a type's lifecycles is
  the shape the published worlds use, and the one that answers a question across
  pathways.
- **A dimension stub proposes no lifecycle columns.** The journey fact carries the
  lifecycles' states over time; proposing them on the dimension made every
  lifecycle-bearing dimension type-2 and versioned at every state change. An author who
  wants a state on the dimension adds the column — the slice value on a type-1 table,
  versioned on a type-2 one.
- **A journey fact's record column is `<T>_id` in both forms.** The name comes from
  the type, the author's domain word, and stays the same whether the column is an `fk`
  or the record id, so changing a type's role keeps the column name.
- **`key` is the declared logical primary key — validated, not materialized as a
  physical constraint.** The engine checks every `key` column is declared
  (`KeyColumnsDeclared`) and treats `key` as the table's documented grain (it drives
  `init`'s proposals and records the warehouse PK) but emits no DuckDB `PRIMARY KEY` /
  `UNIQUE`. Reasons: *writer symmetry* — the CSV writer cannot express a constraint, so
  materializing one only in DuckDB would split the two writers' output semantics;
  *faithful reshaping* — a `PRIMARY KEY` index would fail the export on faithful-but-
  duplicate keys, violating good-enough (Principle #6); and the deterministic
  `ORDER BY` already owns reproducible row order, so `key` is not load-bearing there.
- **NULL-pad columns are typed `VARCHAR` (`CAST(NULL AS VARCHAR)`), not bare `NULL`.**
  A bare all-`NULL` column is exactly the untyped-object column the DuckDB Arrow writer
  is built to avoid; the `CAST` makes the column typed and registrable. The exporter
  consumes no target file, so it does not infer the column's intended type
  (Principle #7); retyping is a downstream concern.
- **Every declared table is emitted, even at zero rows** — an empty typed table
  (DuckDB) or header-only file (CSV), uniform across both writers. "Skip empties" would
  make the two writers' table sets diverge for the same config and would surprise an
  author whose `where` names a declared value the run did not produce; the
  uniform rule falls out for free because a zero-row typed read (`Emit.query_typed`,
  `Emit.query_typed_batches`) still carries its typed schema.
- **`lookup` projects an attribute *value*; `fk` projects a *key*.** A history- or
  membership-grain fact carries the changed or owner record's `record_id` but none of
  its other scalar properties, and `from:` reads only the grain's own surface. `fk:`
  reaches another record but yields its surrogate key and forces declaring that kind a
  dimension. `lookup` fills the gap — it projects a related (or own) record's
  `prop__<property>` value directly, and its terminal kind need not be a declared dim.
  It reuses the `fk` reference-edge pathfind, differing only in the terminal projection
  (the attribute, not the key) and in not requiring a dim target.
- **`lookup` is gated to type-1 and refuses type-2 rather than approximating it.**
  `records__<kind>` carries each record's slice value (state at `slice_at`). For a
  type-1 property that value held at every past interval, so projecting it onto a
  history-grain row is exact; a type-2 property's slice value is its final value, and
  stamping it onto a past interval would fabricate a value that never held (a
  temporal-integrity violation). Reading a type-2 value as it stood *during* an interval
  needs a correlated as-of join over `history` — a separate, larger feature — so
  `lookup` refuses type-2 targets. Like the SCD-2 reconstruction, the gate is
  **flag-only**: an emit that cannot verify the SCD class is refused rather than inferred
  from `history` contents, because a `lookup` false negative would admit the very
  temporal paradox the gate prevents.

- **A key is an identity, not a delivery detail.** The declared `key` is the table's
  documented grain and recorded warehouse PK. A column whose value the run changes
  does not identify a row; a table keyed on one has a wrong key on a one-shot export
  too — the windowed reconciliation is merely where the wrongness first has a
  consequence. Checking it once, at load, on every table, is cheaper to reason about
  than a windowed rule with a class-dependent scope, and it is the posture the mode
  takes for silently-broken joins (the dim-key agreement gate refuses statically
  before any data is read). The alternative — deliver an unstable-key table whole and
  notify — keeps a wrong key working and slows the windowed path silently; refusing
  at load says what to fix. It is also what lets the shaped playback head's `tables()`
  be the complete windowability surface with no seam-side gate
  ([`playback.md`](playback.md) § Shaped window).
- **Reserved table names are config errors.** A table named for an incremental
  bookkeeping table is wrong whether or not this invocation drips; refusing it at
  every load, as the source mode does at every plan build, makes a one-shot export and
  a later `--next` on the same target agree by construction.

## Boundaries

What the dimensional exporter deliberately does not own:

- **Branch reshaping.** It operates on the emit's sole branch and refuses an emit with
  more than one. Branch selection, paired-counterfactual export, per-branch slices, and
  provenance lineage columns are parked — the sanitised subset mandates one branch and
  carries no provenance.
- **Timestamp resolution.** The rendered `derived: timestamp` is microsecond-resolution
  (the DuckDB `TIMESTAMP` / interval limit); a sub-microsecond `sim_time` tail is
  truncated. Anchor *resolution* (origin/zone precedence, DST, ambiguity) is owned by
  the effective-anchor surface, not here — see [`anchor.md`](anchor.md).
- **Key uniqueness one-shot.** `KeyColumnsStable` is about stability, not uniqueness:
  a faithful-but-duplicate key still exports one-shot (Principle #6), and the declared
  `key` is a validated logical key, never a materialized constraint. `WindowKeyDuplicate`
  under a windowed compile of an unmarked bundle is the one data-level key refusal; on
  a marked bundle that window delivers the table as a snapshot with a
  `window-key-duplicate` notice ([`incremental.md`](incremental.md) § Validation
  Rules).
- **`firings`-as-facts.** The sanitised subset carries no `firings` table, and rule-firing
  fact tables are not a grain source; the fact backbone is the five grains above.
- **Provenance columns.** The sanitised subset carries no `created_by_*` / `written_by_*`
  / `deactivated_by_*` provenance columns, and the engine projects none: a config naming
  one fails `ProjectionColumnExists` (the column is absent from the sidecar) like any
  unavailable source, or, on a marked bundle, is omitted with the absent-column
  notice (§ Over a corrupted bundle).
- **Type-2 (as-of) enrichment.** Reading a history-tracked property's value as it stood
  *during* a row's interval — a correlated as-of join over `history`, with its own
  interval-edge and determinism semantics — is not owned here. `lookup` serves only the
  type-1 case and refuses type-2 targets at validation.
- **Version-grain relational semantics.** A type-2 table admits only pure
  per-row value modes (§ SCD-2 wide reconstruction). `fk`, `correlation`,
  `derived: ordinal`, and `derived: elapsed` each raise a genuine semantic
  question on version rows — which version an edge resolves against, what an
  ordinal partitions over when one record contributes several rows, which
  version bound anchors a cross-row delta — and a version-grain answer is
  not defined here.
- **`lookup` candidate generation in `init`.** `init` proposes no `lookup` columns: an
  unfillable type-1 history- or membership-grain attribute is not auto-surfaced as a
  candidate, and the `init` inference contract carries no `lookup` proposal. The author
  adds `lookup` columns by hand.
- **The version a foreign key means.** An FK into a type-2 dimension, `via: value`
  included, carries the durable key; picking the version valid at the fact's time is the
  reader's join on the version window.
- **Queue-state derivation.** Membership read-joins and membership-grain role-binding
  facts are in scope; deriving queue state (wait time, FIFO/priority order) and
  materializing `waiters`/`holders` as queue/bridge tables is not.
- **Presentation-id remap.** The join *mechanism* is `record_id` — every pathfind
  hop keys on it. A `presentation_id` surrogate, when the emit carries one, is a
  faithful passthrough column and an electable FK surface
  ([`key-election.md`](key-election.md)); minting `PAT_`-style ids or synthesizing
  names from scratch is a separate package's job, never the exporter's.
- **Other modes and corrupters.** Only `mode: dimensional` is defined here; `base` /
  `source` / `streaming` modes and corrupters are separate surfaces. CSV and DuckDB are
  the writers; Parquet is not.
- **Conformance re-validation.** Neither the engine nor `init` re-validates the emit: the
  engine consumes `history_tracked` (C11) and `init` reads the type and engine-kind
  registries (C12) on an emit both trust to be conformant (as they trust every
  conformance check) — see
  [`conformance.md`](conformance.md) § Boundaries.

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | The rule for a column of any declared type: the cast, an unreadable `history` value, and the zone a zoned value prints in |
| [`anchor.md`](anchor.md) | The `EffectiveAnchor` resolution surface — origin/zone precedence, the `rebase` config + CLI flags, the anchor `derived: timestamp` renders through |
| [`derivations.md`](derivations.md) | The interpretive layer this mode composes — versioned-intervals and reference-resolution; the source of the shared `require_single_branch` guard |
| [`playback.md`](playback.md) | The seam whose tier-2 `state` compiles this mode over a truncated tape via `base_relations`; the presentation-name posture's companion |
| [`reader.md`](reader.md) | The `Emit` / `Sidecar` surface this reads through — `query_typed`, the `history_tracked` flag, the faithful-read builders, the per-type decode contract |
| [`row-predicates.md`](row-predicates.md) | The predicate value grammar, the key each grain's `where` reads, and the one rendering authority |
| [`state-selection.md`](state-selection.md) | What a `records` grain's `state` selects at a horizon, beside the source and streaming units it agrees with |
| [`selection-spine.md`](selection-spine.md) | The value check every mode shares, and the parent lookup a `membership` grain's owner keys read through |
| [`notices.md`](notices.md) | The `column-absent-from-corrupted-bundle`, `elected-key-duplicate` and `reference-unrenderable` notices |
| [`../migrations/lifecycle-selection.md`](../migrations/lifecycle-selection.md) | What a consumer of nhs's journey table, of manifests and of drip cursors reads |
| [`corrupters.md`](corrupters.md) | The marked bundle (§ The marked bundle) the best-effort rule reads, and the orphan keys a corrupt run records |
| [`defect-visibility.md`](defect-visibility.md) | Where each declared defect shows in a dimensional export, and what `defects.json` promises a grader |
| [`incremental.md`](incremental.md) | The horizon-variance reading `KeyColumnsStable` and the delivery classifier share, FK populations and identity siblings included |
| [`slice-only.md`](slice-only.md) | The export-wide `slice_only` posture `SliceOnlyColumnRefused` enforces, identity siblings included |
| [`conformance.md`](conformance.md) | The conformance checks the input is trusted to satisfy |
| [`key-election.md`](key-election.md) | The cross-mode key-election surface — FK `target_key` semantics, inheritance, the dim-key agreement check, `init`'s `keys` proposal |
| [`references.md`](references.md) | Where each `fk` and `date_ref` points, as the README and the manifest state it |
| [`temporal-elections.md`](temporal-elections.md) | The cross-mode election vocabulary `derived: timestamp` / `scd_window` / `elapsed` / `date_parse` render through — the full election set, anchor-requirement rule, and declared date-parse contract |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The value elections `derived: decimal` / `derived: duration` / `derived: bool_parse` / `derived: json_keys` spell per column — semantics, guards, and the shared rendering authorities |
| [`json-keys.md`](json-keys.md) | What `derived: json_keys` publishes, and why a write to a left-out key is no version |
| [`supplements.md`](supplements.md) | Author-supplied tables carried verbatim beside the declared tables — the declaration, the loader, the compile gates, the source-is-output gate |
| [`date-dimension.md`](date-dimension.md) | The generated calendar `dim_date` and the `date_ref` column mode — the seventh column mode, the calendar compile appended beside the supplements, the range guard as the last pre-write gate |
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | The config grammar these semantics bind |
| [`../../contract/base-format.md`](../../contract/base-format.md) | The input contract (table categories, `references` / `references_kinds`, membership and `join_index`, `history_tracked`, the type / lifecycle / engine-kind registries) |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary |
