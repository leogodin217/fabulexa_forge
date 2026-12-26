# Corrupters

**Status:** Implemented. Code is the contract — see
[`corrupters/`](../../src/fabulexa_forge/corrupters/),
[`config/`](../../src/fabulexa_forge/config/), and
[`tests/corrupters/`](../../tests/corrupters/). Public API:
[`corrupters/engine.py`](../../src/fabulexa_forge/corrupters/engine.py) (`corrupt_emit`).

The corrupter family reads a conformant base-layer emit and writes a realistically-broken
one, plus `defects.json` — a deterministic, label-grade ground-truth artifact naming every
defect it injected and every conformance check that defect breaks.
Corrupters break conformance on purpose, structural checks included: a semantic break
(C6, C7, C9–C11, C13, C16–C26) or a structural one (C3 or C12, only from a `schema_drift`
column act) is equally a declared defect, and `corrupt` refuses (exit 1) an output that
fails a check it did not declare. Engine kinds and engine-written columns are corruption
targets like any other. The written `base.json` carries a `forge_corruption` marker, and an
export of a marked bundle runs best-effort, warts and all (§ The marked bundle). A third top-level YAML envelope, `CorruptConfig`, sibling of
`ExportConfig` / `StreamConfig`, declares a master `seed` and an ordered list of
`kind`-discriminated operations. Every operation shares one domain-agnostic grammar: a
**selector** (`target` — a five-way table selector naming one concrete table or a whole
class of tables, an optional row filter in the predicate grammar every export mode uses,
and optional exact-or-pattern column entries)
and, for the sampling operations, a **distribution** (`amount` — the seeded quantity,
plus an optional magnitude `Distribution` when the operation perturbs a value) and an
optional **placement** (`placement` — a biased-draw axis weighting *which* units the
draw lands on: entity-scoped, temporally clustered, or cross-column-correlated
missing-not-at-random). Thirteen operations compose
this grammar: two **family-A** cell-value mutations — `null_cells` (missing values) and
`mutate_cells` (eleven type-preserving wrong-value transforms: sentinel-disguised nulls,
identity mutations, truncation/precision/magnitude drift, mojibake/format dirt, an
intra-column resample, and an out-of-domain synthesis) — three **family-B** row-set
operations — `duplicate_rows` (exact, near-duplicate via numeric `jitter`, or
conflicting-duplicate via a `mutation` transform), `delete_rows` (remove sampled rows,
declaring the referential and history wake the removal trips), and `insert_rows` (inject
phantom rows cloned from a donor under a fresh, plausible id) — `schema_drift`
(rename/retype/drop), three **family-D** referential
operations — `dangle_reference` (rewrite a sampled reference id to a guaranteed-absent
sentinel), `mispoint_reference` (rewrite one to a wrong-but-real donor row, so the
reference stays resolvable but points at the wrong entity) and `mistype_reference`
(misspell one, so it looks almost right and names nothing) — three **family-C**
operations over the long-form `history` table's temporal dimension — `freeze_series`
(suppress a change series' tail so its value sticks), `drop_events` (remove sampled
events — lost CDC messages), and `shift_sim_time` (skew, collide, or reorder event
timestamps) — and one **family-E** operation over the membership tables' SCD-2 interval
timeline — `distort_intervals` (overlap an adjacent interval pair, shrink an interval into
a coverage gap, or invert a closed interval's `joined_sim_time`/`left_sim_time`). Family C
introduces two selection units
beyond cell and row — the **event** (one `history` row) and the **series** (one `(kind,
record_id, property)` change timeline). Family E introduces a third — the **interval
unit**, an adjacent pair or a single closed interval within one **member timeline**.

The engine and the manifest are one subsystem with two internal seams. An operation
selects, draws and rewrites, and reports each defect it injects as a **draft** carrying its
**acts** — what it did to the working set. One **resolver** turns acts into impact, check by
check: one oracle per breakable check mirrors `validate` (§ The impact model). The engine assembles the resolved records into
`DefectManifest`, validates its own output against it, and serializes it to `defects.json`
beside the corrupted `run.duckdb` and a regenerated `base.json`. Both seams — report, then
resolve; resolve, then assemble — are internal, never cross-document contracts, which is why
every half lives in this one doc (§ Rationale).

```
run.duckdb + base.json (conformant)
        │  open_emit  →  Emit (read-only)
        ▼
   require_single_branch  →  fork_path;  conformance.validate → refuse a
        │                                 non-conformant source (CorruptValidationError)
        ▼
   CorruptState: {table_name → WorkingTable(spec, arrow)}   ← every source table,
        │        + one working connection                     materialized once (verbatim)
        │          (configured_connection: the reader's thread cap, memory limit, spill dir)
        │  for each operation, in order (seeded from (seed, op_index)):
        │    Target → resolve tables (lexicographic) → filter each CURRENT WorkingTable
        │             by where → canonical content order → pooled unit sequence
        │    Amount (± placement weights) → draw_sample / draw_weighted_sample
        │    Corrupter.apply → rewrites the touched WorkingTables;
        │                      returns an AppliedOperation: one draft (acts) per defect
        │    resolve_impacts → per check oracle, a fixed set of statements over the
        │                      touched subjects → codes
        ▼
   write_base_emit        →  run.duckdb + base.json (row_census recomputed,
        │                                        forge_corruption entry appended,
        │                                        carrying the run's orphan_keys)
   build_defect_manifest  →  canonicalised, id-assigned DefectManifest (version 5)
   self-check             →  validate(output) failing ⊆ declared codes, else CorruptError
   write_defect_manifest  →  defects.json (deterministic, label-grade ground truth)
```

```
out/
  run.duckdb      # corrupted emit — every exporter runs on it
  base.json       # sidecar; carries forge_corruption (the marker), never a defect list
  defects.json    # THE MANIFEST — our artifact, our schema; never part of base.json
```

---

## Surface

| Module | Owns |
|---|---|
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | `CorruptConfig` and its parts — `Target`, `Amount`, `Distribution`, the thirteen operation models (`NullCells`, `DuplicateRows`, `DeleteRows`, `InsertRows`, `SchemaDrift`, `DangleReference`, `MispointReference`, `MistypeReference` with its three-member `ReferenceMutationSpec`, `FreezeSeries`, `DropEvents`, `ShiftSimTime`, `MutateCells`, `DistortIntervals`), `ShiftSimTime`'s `kind`-discriminated `ShiftSpec` union (`ShiftOffset` / `ShiftCollide` / `ShiftSwap`), `MutateCells`'s `kind`-discriminated `MutationSpec` union (eleven members, also `DuplicateRows.mutation`'s vocabulary), and the `kind`-discriminated `CorruptOperation` union |
| [`config/loader.py`](../../src/fabulexa_forge/config/loader.py) | `load_corrupt_config` — the corrupter sibling of `load_export_config` / `load_stream_config`: YAML → validated `CorruptConfig`, hard-bound (corrupting is not a mode) |
| [`corrupters/validate.py`](../../src/fabulexa_forge/corrupters/validate.py) | `validate_corrupt_config` — the emit-dependent business rules, checked against a per-operation evolved-schema simulation |
| [`corrupters/eligibility.py`](../../src/fabulexa_forge/corrupters/eligibility.py) | Which columns of a table each operation may write or draw from |
| [`corrupters/where_checks.py`](../../src/fabulexa_forge/corrupters/where_checks.py) | The load check of `target.where` and placement values: `check_where_values`, `check_placement_value`, and `written_columns`, the columns an earlier operation of the config may have written (§ Validation Rules). The value check itself is [`predicate_values.py`](../../src/fabulexa_forge/predicate_values.py)'s, shared with every export mode |
| [`corrupters/selection.py`](../../src/fabulexa_forge/corrupters/selection.py) | The selection surface: `resolve_target_tables` (five-way table-selector resolution), `match_column_entries` (exact-or-pattern column matching), the canonical-content-order builder every operation and the base-emit writer share, `derive_row_weights` (per-placement row weights), and the two samplers — `draw_sample` (uniform) and `draw_weighted_sample` (placement-weighted) |
| [`corrupters/state.py`](../../src/fabulexa_forge/corrupters/state.py) | `WorkingTable`, `CorruptState` (the working set and the run's one working connection, closed by `close()`), `OperationOutcome`, `CorruptReport` — the in-flight working set and the per-operation report |
| [`corrupters/operations/__init__.py`](../../src/fabulexa_forge/corrupters/operations/__init__.py) | The `Corrupter` protocol (`apply` → `AppliedOperation`) and the `kind → Corrupter` dispatch registry |
| [`corrupters/operations/`](../../src/fabulexa_forge/corrupters/operations/) (`null_cells.py`, `duplicate_rows.py`, `delete_rows.py`, `insert_rows.py`, `schema_drift.py`, `dangle_reference.py`, `mispoint_reference.py`, `mistype_reference.py`, `freeze_series.py`, `drop_events.py`, `shift_sim_time.py`, `mutate_cells.py`, `distort_intervals.py`) | One handler per operation kind |
| [`corrupters/operations/_units.py`](../../src/fabulexa_forge/corrupters/operations/_units.py), [`_mutations.py`](../../src/fabulexa_forge/corrupters/operations/_mutations.py), [`_acts.py`](../../src/fabulexa_forge/corrupters/operations/_acts.py), [`_history_references.py`](../../src/fabulexa_forge/corrupters/operations/_history_references.py) | The handlers' shared machinery: canonical-order populations and the positional unit pools (`pool_series_units` among them), the `mutate_cells` transforms and `resample` donor-pool contract, and the write-back that returns each replaced table's operation-start content and builds one `CellAct` per written cell, and the orphans a rewritten `history.value` makes |
| [`corrupters/orphan_slips.py`](../../src/fabulexa_forge/corrupters/orphan_slips.py) | Misspelt ids and the keys slipped for them (§ Orphan keys) |
| [`corrupters/impact/`](../../src/fabulexa_forge/corrupters/impact/) | Impact resolution (§ The impact model): the runtime types (`drafts.py` — `CellAct`, `RowAddedAct`, `RowRemovedAct`, `ColumnAct`, `DefectDraft`, `AppliedOperation`, `ResolutionScope`, the `CheckOracle` protocol), the subjects acts touch (`touched.py`, `groups.py`), one oracle per breakable check (`oracles_history.py` C6 / C11 / C13 / C21 / C22, `oracles_rows.py` C7 / C9 / C10 / C16 / C24, `oracles_references.py` C17 / C18, `oracles_identity.py` C19 / C20 / C23 / C25, `oracles_structural.py` C3 / C12, `interval_rule.py` C26) and `resolve_impacts` (`resolve.py`) |
| [`corrupters/mirrors.py`](../../src/fabulexa_forge/corrupters/mirrors.py) | The set-based `history` mirrors the history oracles and the handlers read, each one statement over a relation of touched keys whatever the key count: each series' anchor (`series_anchors`), the C6 round-trip verdict (`c6_failures`), C13's genesis clause (`c13_genesis_failures`), a `(kind, property)` pair's presence (`pairs_present`) and the series timelines (`series_timelines`) |
| [`corrupters/self_check.py`](../../src/fabulexa_forge/corrupters/self_check.py) | `check_output_against_manifest` — the runtime agreement guarantee (§ The self-check and the agreement harness) |
| [`corrupters/engine.py`](../../src/fabulexa_forge/corrupters/engine.py) | `corrupt_emit` — the driver: guard single-branch, verify source conformance, validate the config, materialize the working set and open the working connection, thread the operations and resolve each one's impact, write the output, assemble the manifest, run the self-check, write the manifest |
| [`corrupters/base_writer.py`](../../src/fabulexa_forge/corrupters/base_writer.py) | `write_base_emit` — the base-emit writer (the output opened through `configured_connection`, `row_census` recomputed, the `forge_corruption` marker written with each run's `orphan_keys`); the one place in the package that writes base-format knowledge, deliberately kept out of the schema-agnostic `writers/` |
| [`corrupters/manifest.py`](../../src/fabulexa_forge/corrupters/manifest.py) | The manifest value/model types — `CheckCode`, `Sentinel`, `ImpactCode`, `DEFECT_MANIFEST_VERSION` (5), `normalize_impact`, `RowCategory`, `RowRef`, `Locator` (`ColumnLocator` / `RowLocator` / `CellLocator`), `OrphanKeyModel`, `DefectRecord`, `ManifestDefect`, `DefectSource`, `DefectCounts`, `DefectManifest` |
| [`corrupters/manifest_build.py`](../../src/fabulexa_forge/corrupters/manifest_build.py) | `build_defect_manifest`, `write_defect_manifest`, `derive_defect_id` — canonicalization, id assignment, locator checks against the source sidecar's table registry, and byte-deterministic serialization |
| [`corrupters/fingerprint.py`](../../src/fabulexa_forge/corrupters/fingerprint.py) | `fingerprint_config` — the config fingerprint |
| [`corrupters/defect_manifest.schema.json`](../../src/fabulexa_forge/corrupters/defect_manifest.schema.json) | The manifest's published JSON Schema, generated from `DefectManifest.model_json_schema(by_alias=True)`; a drift-guard test regenerates it and asserts byte-equality with the checked-in file |
| [`errors.py`](../../src/fabulexa_forge/errors.py) | `CorruptError(ExporterError)` / `CorruptValidationError(CorruptError)` — a sibling family under the CLI's `(ReaderError, ExporterError)` funnel |
| [`cli.py`](../../src/fabulexa_forge/cli.py) | `cmd_corrupt` — the `fabulexa-forge corrupt <emit_dir> --config <corrupt.yaml> --out <out_dir>` verb |

## Boundary

- **Input.** An open `Emit` (trunk-only — sole branch) and a validated `CorruptConfig`.
- **Output.** `run.duckdb` + a regenerated `base.json` carrying the `forge_corruption`
  marker, plus `defects.json`, into `out_dir` (created if absent). Every exporter runs on
  the output: its structure is the source's except where a declared `schema_drift`
  column act changed it, and a mode resolves a column a marked bundle lacks best-effort
  (§ The marked bundle). A corrupt run never clobbers an existing emit: it refuses if
  `out_dir` already holds a `run.duckdb` or `base.json`. The manifest is always written;
  there is no flag to suppress it.
- **Reader-first; one faithful read.** The engine's sole read is `Emit.query_typed`,
  materializing every source table once, verbatim, into `CorruptState`. Every later read
  is over that working set, never the source — the reader's relation builders emit SQL
  over the immutable `run.duckdb` and are blind to in-flight mutations, so they are
  deliberately not used to fetch operation populations. The engine reuses the derivations
  layer's `require_single_branch` guard and reads table category, column type, identity
  columns, and reference targets from the typed `Sidecar`.
- **The reader's resource settings bind every DuckDB instance.** The run's one working
  connection and the output `run.duckdb` open through the reader's `configured_connection`
  ([`reader.md`](reader.md)), so `FABULEXA_FORGE_DUCKDB_THREADS`,
  `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` and `FABULEXA_FORGE_DUCKDB_TEMP_DIR` govern a
  corrupt run exactly as they govern an export, with the same refusals; an out-of-memory
  failure surfaces as `RunDatabaseError` carrying the reader's memory-limit sentence.
- **The Principle #3 exception.** A corrupter is the one place in the package that
  fabricates a value: a `dangle_reference` sentinel guaranteed absent from its target
  kind — the id `__dangling__<n>`, its index `-(n+1)` and, where the target's
  `presentation_id` type admits one, a presentation key minted with the same `n`
  (§ Orphan keys) — a `mutate_cells` `sentinel` mutation's author-specified literal (Principle #7
  keeps that literal author-chosen, never a built-in default), and an `insert_rows`
  phantom `record_id` — deterministically derived from a real donor id by adjacent-
  character transposition and guaranteed absent from the kind's id universe (§
  `insert_rows`) — and an orphan key slipped from a real record's key (§ Orphan keys). Every other output value traces to a base-layer value — nulled,
  perturbed (`jitter`), transformed in place (`mutate_cells`'s other ten kinds each
  transform, or draw a real value from, the stored data), cloned or intra-column
  resampled (`insert_rows`' non-id payload, its donor's `origin` and `origin_number`
  included), or, for `mispoint_reference`, a real donor id drawn from the reference's own
  target kind — only the four invented values above break the
  tracing rule, and only on purpose. A deleted record's orphan keys are its own stored
  values.
- **`defects.json` is this package's own artifact.** Its schema is ours, checked in at
  `corrupters/defect_manifest.schema.json`. It is never a `base.json` top-level field and
  never enters `contract/` — either would redefine the external base-format contract.
  `open_emit` reads only `run.duckdb` + `base.json` by name, so an extra file in the emit
  directory is invisible to it.
- **Forbidden.** No dependency on the bundle's producer; the vendored `contract/` is the
  only coupling. `CorruptConfig` is a sibling envelope of `ExportConfig` / `StreamConfig`,
  not a mode of either — no discriminator is extended. The generic `writers/` (CSV /
  DuckDB) stay schema-agnostic; base-emit serialization is corrupter-owned because it
  carries sidecar knowledge writers otherwise never touch.

## Semantics

### The selector and distribution grammar

Every operation targets a `Target` — a **table selector** (exactly one of five forms; §
Table-selector resolution), an optional `where` row filter, and an optional
`columns` list of exact names or fnmatch patterns (§ Column entries) — and, for the
sampling operations, an `Amount` (`rate` or `count`) plus an optional `placement` biasing
which units the draw lands on (§ Placement: weights over units).

**`where` is the grammar every export mode uses**, rendered by the same function
([`row-predicates.md`](row-predicates.md)): a value, a list that may name `null`, or
`{not_in: …}`. So one outage over nine journeys is one operation with nine names in its
`property` list. What is the corrupter's own:

- **A key is a column of the resolved table**, exact, never a pattern. It never reaches
  through to another row: over `membership__bed__capacity__holders`, `prop__ward` is an
  absent column, not the owner's ward. `prop__state__<L>` is an ordinary key and there is no
  `state` entry, because the corrupter selects rows of the bundle as they stand, with no
  horizon to read a state at.
- **A list is one population with one draw.** `amount: {count: 500}` over nine journeys is
  500 events in all, and each defect names its own row.
- **Elements are typed per resolved table**, against that table's *current* column type, and
  checked at load (§ Validation Rules).
- **`history.value` compares the typed value** when the `kind` and `property` entries leave
  one tracked property: the stored text is read in that property's declared type as an
  export's history grain reads it, so `'05'` selects a `BIGINT` 5, and a text the type cannot
  hold reads NULL (`[null]` selects it). Otherwise the comparison is of text. On a marked
  bundle only a `property` entry that names one property types it, since an earlier run may
  have dropped another property's column.
- **A literal without an offset is UTC** ([`declared-types.md`](declared-types.md) § One zone
  for a zoned value).

The condition runs in DuckDB over the working Arrow, registered as an ephemeral relation.
Absent `where` selects every row on the sole `fork_path`. `schema_drift` uses the same DuckDB
`CAST` for its retype path.

Two different "units" appear, one per phase, and they are not the same thing:

- The **selection unit** is what `amount` samples — it depends on the operation: one cell
  (`null_cells`, `mutate_cells`), one row (`duplicate_rows`), one reference cell
  (`dangle_reference`, `mispoint_reference`, `mistype_reference`), one adjacent interval pair or one closed interval row
  (`distort_intervals`, mode-dependent; § Member timelines and adjacency).
  `schema_drift` names its columns exactly and carries no `amount`.
- The **declared defect** is one atomic act of corruption — one `DefectRecord`. An
  operation that injects three duplicate copies of a row emits three records (same
  location, distinct ids); one that nulls one cell emits one.

Most operations keep a strict 1:1 between a selected unit and its declared defects; family C
is the exception — a `freeze_series` unit (one series) can yield several removed-row
defects, and a `shift_sim_time` swap unit yields two (§ What freeze_series, drop_events, and
shift_sim_time do). `distort_intervals` keeps the strict 1:1 (§ Member timelines and
adjacency).

### Table-selector resolution

Exactly one selector field of `Target` is set (parse time). Resolution
(`resolve_target_tables`) is a pure function of the selector and sidecar table metadata
(`name`, `category`, `record_kind`) — reader-only, no data read. The resolved set is
ordered **lexicographically ascending by table name** — a pure function of the resolved
name set, independent of sidecar array order — and that order is the canonical table
order everywhere below: pooling, unit enumeration, and defect emission. The table set is
static across a run (no operation adds, drops, or renames a *table*), so resolution is
position-independent; column-level matching is not (§ Validation Rules).

| Selector | Resolves to | Zero-match handling |
|---|---|---|
| `table: T` | the one table `T` | `T` absent from the sidecar → validate-time error |
| `tables: [T1, T2, …]` | exactly the listed tables | any listed name absent → validate-time error naming it |
| `glob: G` | every sidecar table whose name matches `G` (`fnmatch.fnmatchcase` — case-sensitive on every platform) | no match → validate-time error |
| `category: C` | every sidecar table with `category == C` (`fixed` / `records` / `membership`) | no table of that category in the emit → validate-time error |
| `record_kind: K` | every sidecar table with `record_kind == K` (its `records__K` and every `membership__K__*`) | no table of that kind → validate-time error |

A selector resolving to zero tables is a misconfiguration, not an empty population: the
config asks to corrupt something the emit does not have. This is deliberately distinct
from the data-dependent zero-*row* population, which is a no-op (§ Rationale).
`schema_drift` takes the concrete `table` form only — its rename/retype/drop maps name
exact columns of one table and do not generalize to a class.

### Column entries: exact names and patterns

Every `target.columns` entry is either an exact column name or an fnmatch pattern — an
entry containing `*`, `?`, or `[` is a pattern; anything else is exact — and both resolve
through one matching rule, `fnmatch.fnmatchcase` (the same case-sensitive form the table
`glob` uses, never the platform-folding `fnmatch.fnmatch`). Per resolved table, an entry
matches against the operation's **eligible** columns of that table's current working
schema — null-eligible value columns for `null_cells`, reference columns for
the three referential operations, numeric payload columns for `jitter`, mutation-eligible columns for
`mutate_cells` (the classes `NullableColumns` / `ReferenceColumns` / `JitterColumnsNumeric`
/ `MutableColumns` define; § Validation Rules, § mutate_cells vocabulary and eligibility).
A table's resolved column list is: entries in list order, each entry's matches in
working-schema column order, deduplicated at first match (`match_column_entries`).

| Condition | Result |
|---|---|
| An entry matches ≥ 1 eligible column in ≥ 1 resolved table | valid; each table contributes its own matches |
| An entry matches zero eligible columns in **every** resolved table | validate-time error naming the entry — a dead entry is a misconfiguration |
| An entry matches in some resolved tables, not others | valid; non-matching tables contribute no units for that entry |
| A pattern matches an existing but ineligible column | not a match — patterns see only eligible columns |
| `duplicate_rows` near mode: no entry matches in some resolved table | that table contributes zero row units — a zero-perturbation copy is not a near-duplicate (§ The pooled population) |
| A single concrete `table` with exact entries | the resolved column list is exactly the listed columns |

`schema_drift`'s `rename_to` / `retype_to` / `drop` keys, every `target.where` key, and
every placement `column` (`correlated.column`, `clustered_temporal.column`) are exact
names — no patterns. Only `target.columns` entries take patterns.

### mutate_cells vocabulary and eligibility

- **Mutation** — one type-preserving transform of one stored cell value, named by
  `mutation.kind` (eleven kinds; § What mutate_cells does).
- **Eligible column** — a column the family-wide name class admits *and* the mutation
  kind's type gate admits (the matrices below). Eligibility is evaluated per resolved
  table against the current working schema — evolved by earlier `schema_drift` — exactly
  as `NullableColumns` and `ReferenceColumns` are.
- **Donor pool** (`resample` only) — the distinct non-NULL values of the mutated cell's
  own column, read from the state the operation began with, narrowed to the sole
  `fork_path` but never to `target.where` (the same whole-timeline stance a
  `freeze_series` / `shift_sim_time` swap partner takes), excluding the cell's current
  value, ordered ascending in DuckDB's total order for the column's type. For
  `history.value` the pool narrows to rows of the same `(kind, property)` — the
  per-property value population is the meaningful "column" there; pooling across
  properties would draw a name into a weight series.
- **No-mutation unit** — a selected unit whose transform leaves the stored value
  unchanged, or cannot apply. It emits no defect and is not counted in `units_affected`;
  its RNG draws are still consumed (the shipped unchanged-unit stance; § What each
  operation breaks, and the impact it declares).

The family-wide **name class** (`MutableColumns`), per resolved table:

| Table category | Eligible columns |
|---|---|
| `records` | `prop__*` that is not a reference (neither `references` nor `references_kind_column` set); `presentation_id` |
| `membership` | `elem__*` |
| `history` (fixed) | `value` only |

Per mutation kind, the **type gate** narrows the name class by the column's current
declared type:

| `mutation.kind` | Eligible types | Additional gate |
|---|---|---|
| `sentinel` | any | the literal must cast into the column's type (apply-time cast oracle) |
| `typo` | `VARCHAR`, `BIGINT` | — |
| `case` | `VARCHAR` | — |
| `whitespace` | `VARCHAR` | — |
| `truncate` | `VARCHAR` | — |
| `precision_drop` | `DOUBLE` | — |
| `scale` | `BIGINT`, `DOUBLE` | — |
| `mojibake` | `VARCHAR` | — |
| `format_dirt` | `VARCHAR` | — |
| `resample` | any | — |
| `out_of_domain` | `VARCHAR` | records `prop__<p>` only, where the sidecar declares `enum_domains[kind][p]`; `history.value`, `presentation_id`, and `elem__*` are ineligible |

A type gate matches the column's declared type in the current working schema by exact
DuckDB type identity — no type families, no coercion. A deviant-typed column is simply
ineligible for the typed kinds, and a config entry addressing it surfaces as the
`MutableColumns` validation error naming the mutation kind, never a silent skip. `any`
means any declared type, `BOOLEAN` and `BLOB` included: `sentinel` leans on the cast
oracle (an uncastable literal fails loudly), and `resample`'s donor-pool ordering is
bytewise for `BLOB` and `NaN`-greatest for `DOUBLE` — DuckDB's own total order, never a
Python-side sort that would invent a different one.

An `enum_domains`-backed `prop__` column **is** eligible — a value mutation preserves
structure (C5 categorization and the column's type are untouched), and mutating it is
exactly the C16 / out-of-domain teaching case. Engine-written columns are in the class as
their `prop__` / `elem__` names place them (§ Engine kinds and engine-written columns).

### Selection is faithful; sampling is deterministic

The one faithful read happens once, at materialization. From then on the working set *is*
the truth every operation sees: the selector resolves each resolved table's population
over its **current** `WorkingTable` — the evolving Arrow and the evolving schema
(`WorkingTable.spec`) — narrowed to the sole `fork_path` and `target.where`. A
`null_cells` after a `duplicate_rows` selects among the duplicated rows because it reads
the mutated table; a column renamed by an earlier `schema_drift` resolves against the
current schema, not the source sidecar.

The working Arrow carries no inherent order (DuckDB scan order is not byte-stable —
`reader.md` § Determinism), so the selector imposes a **canonical content order** as a
pure function of row content: order by every column ascending, NULLS FIRST. Selection is
therefore deterministic regardless of scan order; byte-identical rows (legal duplicate
`history` ticks, membership multiplicity ≥ 2) tie, and ties are interchangeable —
mutating one such row versus another yields the identical table multiset.

Each operation draws from its own RNG stream seeded from `(seed, operation_index)` via a
stable combiner (fed to `random.Random`, never Python's per-process-salted `hash()`).
Within an operation the stream is consumed in a fixed order: **(1)** placement setup
draws — the `entity_scoped` subset or the `clustered_temporal` centers (one `rng.sample`
over the sorted universe; `correlated` and an absent `placement` draw nothing here);
**(2)** the unit draw — the uniform `rng.sample` without `placement`, or one
`rng.random()` per pooled unit for the weighted keys (§ The weighted draw); **(3)** mode draws — near-duplicate `jitter`
deltas, one per selected row in pooled canonical order per that row's table's resolved
columns in resolved-column order; and, for family C, one draw per selected unit in
ascending selected-unit order: `freeze_series` with `cut: random` draws one uniform
kept-prefix length per selected series (`rng.randrange(1, N)`, the `[1, N−1]` range);
`shift_sim_time`'s `offset` mode draws one delta per selected event (the same delta-draw
primitive jitter uses); `cut: after_first`, `collide`, and `swap` draw nothing at this
step; and `mutate_cells` draws one `rng.random()` per selected unit, in ascending
selected-unit order, for its three seeded kinds — `typo` (edit position), `resample`
(donor index), `out_of_domain` (candidate rotation) — the other eight kinds draw nothing.
`mistype_reference` draws one `rng.random()` per selected unit, for every mutation kind.
`delete_rows` draws nothing at this step (it has no mode); `insert_rows` draws, per
phantom in ascending selected-unit order, one `rng.random()` for the id-derivation
rotation then one per resolved resample column in resolved-column order; `duplicate_rows`'
`mutation` mode draws, per selected row in pooled canonical order per resolved column in
resolved-column order, one `rng.random()` for the three seeded kinds (`typo`, `resample`,
`out_of_domain`) — the other eight kinds draw nothing, the same `mutate_cells`
discipline. `distort_intervals` draws nothing at this step for any of its three
modes — every rewrite target is a pure function of the operation-start working state,
the same knobless discipline `collide` and `swap` follow. Adding or reordering operations
changes later indices and is a different config — the config is the identity.

| `amount` | Units chosen from a pooled population of size N |
|---|---|
| `rate: r` (0 < r ≤ 1) | exactly `floor(r · N)`, drawn without replacement in canonical order |
| `count: k` (k ≥ 1) | exactly `min(k, N)`, drawn without replacement |
| N = 0 | zero units; the operation is a no-op and reports `units_affected: 0` |
| `count: k`, k > N | all N units — not an error; the population is the ceiling |

### The pooled population and unit enumeration

A multi-table operation resolves one population per resolved table (the current working
Arrow, narrowed to the sole `fork_path` and `target.where`, in canonical content order),
then concatenates them in canonical table order into one **pooled** unit sequence:

- **Cell units** (`null_cells`, `dangle_reference`, `mispoint_reference`, `mistype_reference`, `mutate_cells`): for each table in
  canonical table order → each row in canonical content order → each resolved column in
  resolved-column order.
- **Row units** (`duplicate_rows`): for each table in canonical table order → each row in
  canonical content order. In near mode (`jitter` present), a resolved table whose
  `columns` entries match zero of its eligible columns contributes zero rows — its rows
  could only yield zero-perturbation copies, which are not near-duplicates. Exact mode
  carries no `columns`; every resolved table contributes all its rows.
- **Event units** (`drop_events`; every `shift_sim_time` mode): each `history` row
  narrowed to `fork_path` + `where`, in canonical content order — family C's
  `HistoryOnlyTarget` rule (§ Validation Rules) confines these operations to `history`
  alone, so this is a single-table population.
- **Series units** (`freeze_series`): the distinct `(kind, record_id, property)`
  change-timelines among the narrowed rows, subject to a ≥ 2-row timeline filter (§
  Family-C vocabulary and populations) — one of the pool's two units that is not one row.
- **Interval units** (`distort_intervals`): resolved over member timelines within each
  membership table (fork-narrowed; never narrowed by `target.where`, which decides only
  unit *membership* — § Member timelines and adjacency) — an adjacent interval pair,
  keyed on its earlier row, for `overlap`; one closed interval row for `gap` and
  `left_before_join`.

`amount` applies to the pooled population (the table above): defect *volume* is a
property of the whole target, not of any one table — a rate names a fraction of the
class, and how it lands across tables follows from the draw (uniform or placed), never
from a per-table quota. For `freeze_series`, the pool is series, so N is the series
count, not the row count; for `distort_intervals`, N is the mode's interval-unit count,
not the row count.

| Condition | Result |
|---|---|
| a `where` key is absent from some resolved tables | those tables contribute zero units — no row can satisfy the filter; the key must exist in ≥ 1 resolved table (§ Validation Rules) |
| `where` matches zero rows in some resolved tables | those tables contribute zero units; the draw runs over the rest |
| `where` matches zero rows in every resolved table | a pooled population of zero → no-op, `units_affected: 0` |
| one resolved table (any selector form) | the pool is that table's population |

### Family-C vocabulary and populations

The three family-C operations (`freeze_series`, `drop_events`, `shift_sim_time`) target
`history` only (`HistoryOnlyTarget`, § Validation Rules).

- **Series** — the events sharing one `(kind, record_id, property)` on the sole
  `fork_path` (single-branch stage: `fork_path` is constant).
- **Timeline** — all of a series' rows in the current working `history` table, narrowed
  to the sole `fork_path` (never narrowed by `target.where`), ordered by `sim_time`
  ascending, ties by canonical content order; remaining ties are byte-identical rows and
  interchangeable.
- **Tick** — one `sim_time` value within a series. Distinct series may share ticks
  freely; within a series, duplicate ticks are legal data (a shipped `duplicate_rows`
  defect, or a `shift_sim_time` `collide` result).
- **Predecessor tick** of an event — the greatest tick strictly less than the event's
  tick in its series' timeline; rows at a series' minimum tick have none.
- **C6 view** of a series — its timeline rows with `sim_time ≤ slice_at` (the sole
  branch's sidecar `slice_at`).
- **Anchor** of a series — the `(sim_time, value)` pair C6 itself selects: rank 1 under
  `ORDER BY sim_time DESC, value DESC` over the C6 view, or none when the view is empty.
  This mirrors `_check_c6`'s deterministic tie-break exactly. Within a series the other
  four history columns are constant, so the pair is a row's full distinguishing content —
  the anchor is unique even when byte-identical duplicates tie completely, and every row
  carrying the pair is the anchor: anchor identity is content, never position.

| Operation | Selection unit | Population |
|---|---|---|
| `drop_events` | event row | working `history` rows narrowed to `fork_path` + `where`, canonical content order |
| `shift_sim_time`, `shift.kind: offset` | event row | same as `drop_events` |
| `shift_sim_time`, `shift.kind: collide` / `swap` | event row | same, minus rows with no predecessor tick |
| `freeze_series` | series | distinct `(kind, record_id, property)` triples among the narrowed rows whose timeline has ≥ 2 rows, ordered lexicographically ascending (`pool_series_units`) |

For `freeze_series`, `where` decides series-universe *membership* (a series qualifies
when at least one of its rows survives the narrowing), but a selected freeze acts on the
whole timeline — `where` keys on series-constant columns (`kind`, `property`,
`record_id`) behave intuitively.

### Member timelines and adjacency

A **member timeline** is the unit of interval adjacency for `distort_intervals`, resolved
per working membership table on the sole `fork_path`:

- **Identity.** Rows sharing `(record_id, every element-field value)` — the element-field
  columns are all columns other than `fork_path`, `record_id`, `joined_sim_time`,
  `left_sim_time` and `join_index`, per the contract's row prefix — `join_index` is
  identity, never an element value — compared by typed equality on the current working values, NULL
  grouping with NULL (the same NULLS-first stance canonical content order takes). One
  timeline is one member's presence record in one collection.
- **Order.** Within a timeline, rows order by `joined_sim_time` ascending, ties by
  canonical content order; remaining ties are byte-identical rows (legal multiplicity ≥ 2)
  and interchangeable.
- **Adjacency.** An **adjacent pair** is two consecutive rows (A, B) of one timeline — A
  the earlier row, B its immediate successor. A row is the earlier row of at most one
  pair, so no two pair units rewrite the same cell.
- **Whole-timeline resolution.** Timelines and adjacency are resolved over the full
  working table narrowed only to `fork_path` — never by `target.where`. `where` decides
  unit *membership*: a pair qualifies when its earlier row A survives the narrowing; a
  single-row unit qualifies when its own row does — the same whole-timeline stance
  `freeze_series` takes for series (§ Family-C vocabulary and populations).

Because timeline identity reads working values, earlier operations compose by
working-set truth: a `dangle_reference`d or `mutate_cells`-mutated member value places
its row in the timeline that value now defines.

### distort_intervals: modes, populations, and rewrites

`distort_intervals` rewrites sampled membership intervals' timing boundaries in one of
three **knobless** modes — no `Distribution`, no magnitude field; every rewrite target
derives deterministically from the data itself, the same stance `shift_sim_time`'s
`collide` and `swap` take. The mechanism is **boundary perturbation, cardinality-
preserving**: it rewrites `left_sim_time` (and, for `left_before_join`, `joined_sim_time`)
of existing rows; no row is added, removed, or split, so every table's row count is
preserved and no structural check can fail, exactly as for every cell-rewriting operation
that touches no column.

`slice_at` is the sole branch's sidecar `slice_at`. All resolutions — timelines,
adjacency, successor boundaries, population filters — read the state the operation began
with, and all rewrites apply as one simultaneous set (the family-wide simultaneous-
rewrite stance; § Operations apply in order over a shared working set). Per resolved
table the units enumerate in timeline order (timelines by their first row's canonical
content order, units within a timeline by position); tables pool in canonical table order
(§ The pooled population and unit enumeration).

| Mode | Selection unit | Population (per resolved table, after `where`) | Rewrite (operation-start values) |
|---|---|---|---|
| `overlap` | adjacent pair (A, B), keyed on A | pairs where `A.left_sim_time` is non-NULL and `B_end − B.joined_sim_time ≥ 2`, with `B_end = B.left_sim_time` when non-NULL else `slice_at` | `A.left_sim_time ← B.joined_sim_time + floor((B_end − B.joined_sim_time) / 2)` |
| `gap` | one interval row | rows where `left_sim_time` is non-NULL and `left_sim_time − joined_sim_time ≥ 2` | `left_sim_time ← joined_sim_time + floor((left_sim_time − joined_sim_time) / 2)` |
| `left_before_join` | one interval row | rows where `left_sim_time` is non-NULL and `left_sim_time > joined_sim_time` | swap `joined_sim_time` and `left_sim_time` |

Each rewrite holds properties load-bearing for C10:

| Property | Why it holds |
|---|---|
| `overlap` post-state overlaps: `A.left' > B.joined` | the span filter guarantees `floor(span/2) ≥ 1` |
| `overlap` keeps C10 green on A: `A.left' ≥ A.joined` | timeline order gives `B.joined ≥ A.joined`, and `A.left' > B.joined` |
| `overlap` never lands past the slice: `A.left' ≤ slice_at` | `A.left' < B_end ≤ slice_at` (non-NULL boundaries are pre-slice — the inherited guarantee below; the NULL fallback is `slice_at` itself) |
| `gap` strictly shrinks: `joined ≤ left' < left` | duration `d ≥ 2` gives `1 ≤ floor(d/2) ≤ d − 1` |
| `gap` keeps C10 green | `left' ≥ joined` by the same bound |
| `left_before_join` violates C10 strictly: `left' < joined'` | the population requires `left > joined` strictly; the swap inverts it |
| no two units rewrite one cell | pair units key on distinct earlier rows; single-row units are distinct rows |

`B_end ≤ slice_at` is an **inherited producer guarantee**, not a conformance predicate: the
producer constructs membership intervals from a slice-bounded series, so every non-NULL
`joined_sim_time` / `left_sim_time` is ≤ the branch's `slice_at` — for `left_sim_time` the
contract's NULL biconditional (non-NULL *means* the member left before the slice boundary)
entails it outright. No conformance check enforces the bound on disk; the design leans on
it the way exporters lean on the other inherited guarantees (`bundle.md`). It survives any
corruption chain inductively: no other shipped operation writes membership timing values,
and all three `distort_intervals` modes rewrite both timing columns to values ≤ `slice_at`
(the table above).

An open interval (`left_sim_time` NULL) is never a mutated row in any mode — NULL timing
is `null_cells`' defect, not a distortion — though it may serve as an `overlap` pair's
successor B (its boundary read as `slice_at`).

A selected unit whose rewrite changes nothing — possible only for `overlap`, when the
earlier interval's `left_sim_time` already equals the rewrite target — emits no defect
and is not counted in `units_affected`, the family-wide no-mutation rule (the cell-rewrite
stance; § What each operation breaks, and the impact it declares). `gap` and
`left_before_join` cannot produce one, since their population filters guarantee a strict
change. The unit draw is unaffected; RNG consumption stays a fixed function of population
size and selected count.

### Placement: weights over units

`placement` (optional, on every operation but `schema_drift`, which samples nothing) derives
one weight per pooled unit. It is a
`kind`-discriminated union of three models, deliberately a distinct family from the
jitter `Distribution` — the two axes are orthogonal: `Distribution` shapes a
perturbation's magnitude, `placement` shapes where the draw lands. Weights are derived at
**row** granularity — every placement kind is a property of the unit's row — and a cell
unit inherits its row's weight. All value comparisons go through the one predicate
renderer; all seeded choices draw from the operation's one RNG stream in a
fixed order (§ Selection is faithful; sampling is deterministic).

A placement `column` must exist in **≥ 1 resolved table** — zero everywhere is a dead
config, a validate-time error — and in a table that lacks it, every row takes the kind's
NULL-value weight: the absent column behaves as an all-NULL column. This is the same
lenient-across-the-set, dead-config-backstop stance as `target.columns` entries, so a
class profile stays portable when only some kinds carry the condition or timestamp
column.

Match flags and column values are read back through the same ephemeral-DuckDB-relation
mechanism `where` uses, with one addition for alignment: the canonically-ordered
population Arrow is registered with an explicit 0-based row index, the per-row flag/value
is projected, and the result is ordered by that index — never by DuckDB result order,
which is not stable (`reader.md` § Determinism).

**`entity_scoped`** — concentrate defects on a seeded subset of entities. The entity
universe is the set of distinct `record_id` values across the pooled population's rows,
ordered lexicographically ascending. A subset is drawn from it using the
`entities: Amount` quantity (the same `floor(rate · E)` / `min(count, E)` rules). Entity
identity is the row's `record_id` value — contract-pinned (the record itself for records
and history rows, the owner for membership rows), not configurable.

| Row | Weight |
|---|---|
| `record_id` in the drawn subset | 1 |
| `record_id` not in the subset | 0 |

**`clustered_temporal`** — defects as contiguous sim-time neighborhoods. The center
universe is the set of distinct non-NULL values of `column` (a `BIGINT` sim-time-valued
column, author-named: `sim_time`, `joined_sim_time`, `deactivated_at`, …) across the
pooled population's rows of the tables that carry the column, sorted ascending.
`min(clusters, |universe|)` centers are drawn without replacement. `width` is the window
half-width in the column's own units (ns offsets).

| Row | Weight |
|---|---|
| `column` value within `width` of any drawn center (`\|v − c\| ≤ width`) | 1 |
| `column` value outside every window | 0 |
| `column` value NULL | 0 |
| `column` absent from the row's table | 0 |

**`correlated`** — missing-not-at-random: defect likelihood conditioned on another
column. No seeded setup. `value` is one value, compared as a `where` entry on that column is
(over `history.value`, typed by the operation's `kind` and `property` entries) and checked
at load the same way (§ Validation Rules).

| Row | Weight |
|---|---|
| `column = value` (as `where` compares) | `weight` |
| `column ≠ value`, or `column` NULL | 1 |
| `column` absent from the row's table | 1 |

`weight` is any positive float — above 1 concentrates defects on matching rows, below 1
repels them. This is the deliberate MNAR shape: a *weighted draw with an exact total*,
not a per-unit Bernoulli — `amount` keeps its exactness invariant, one sampling mechanism
serves all three kinds, and the missingness is still genuinely conditional on the column
(§ Rationale; per-unit independent-probability quantities are excluded, § Boundaries).

A **series unit** (`freeze_series`) takes the weight of its **terminal row** — rank 1
under `ORDER BY sim_time DESC, value DESC` over its full timeline (the same rule as the
anchor, without the pre-slice gate). Placement weight derivation then runs over the set
of terminal rows, one per series in the universe: the `entity_scoped` entity universe is
the distinct `record_id` values among them, and `clustered_temporal` centers draw from
their `sim_time` values. The terminal row is where a freeze visibly bites, so this one
rule keeps every placement kind well-defined for a multi-row unit.

An `overlap` **pair unit** (`distort_intervals`) takes the weight of its **earlier row
A** — the row the rewrite bites — mirroring the series-unit terminal-row rule; a
single-row `gap` / `left_before_join` unit takes its own row's weight. The placement
universes follow the same rule: `entity_scoped`'s entity set and `clustered_temporal`'s
center set derive from each unit's weight row — a pair's A row, a single-row unit's own
row — exactly as the series-unit universes derive from terminal rows. Both rows of a
pair share `record_id` (one timeline, one owner), so `entity_scoped` is unambiguous;
`clustered_temporal` typically centers on `joined_sim_time` (`BIGINT` in every membership
table).

### The weighted draw

With `placement` present, the unit draw is seeded weighted sampling without replacement
over the pooled units (Efraimidis–Spirakis): one uniform draw `u_i = rng.random()` per
unit in pooled order — every unit, zero-weight included, so RNG consumption is a function
of the pooled population size alone — key `u_i^(1/w_i)` for positive-weight units, select
the `k` largest keys, ties broken by lower pooled index. The chosen indices are returned
in ascending pooled-index order. Zero-weight units are excluded from the draw but
**counted in the population size** — `amount` names a fraction/count of the population;
placement decides where it can land.

| Condition | Result |
|---|---|
| `k` ≤ positive-weight unit count | exactly `k` units, weighted |
| `k` > positive-weight unit count | all positive-weight units — the *drawable* population is the ceiling |
| every unit has weight 0 (e.g. an all-NULL-or-absent temporal column, an empty entity subset from `floor`) | zero units → no-op, `units_affected: 0` |
| `placement` absent | the uniform `rng.sample` draw (`draw_sample`) |

### Operations apply in order over a shared working set

`corrupt_emit` threads the operations through the `CorruptState` in list order; each
operation sees the prior operations' output.

| Situation | Result |
|---|---|
| Two operations target the same table | applied in list order; the second sees the first's mutations |
| An operation's selector resolves to zero tables, or a `tables` entry names a table absent from the sidecar | business-rule failure at validate time, before any write |
| An operation names a column absent from the table's schema as of its position (e.g. renamed away by an earlier `schema_drift`) | business-rule failure at validate time — `validate_corrupt_config` simulates the catalog evolution across operations, so the miss is caught before any read or write |
| `target.where` matches zero rows | empty population → no-op for that operation |
| `duplicate_rows` exact on `history` before a family-C operation | duplicate ticks are ordinary timeline rows of the working set (C22 fails them in the output); ties resolve by canonical content order (byte-identical → interchangeable) |
| An earlier `shift_sim_time` `collide` created a differing-value tick pair, a later operation makes that tick the anchor | the round-trip evaluation resolves the pair via `value DESC`, exactly as `validate` will |
| An earlier `schema_drift` renamed/retyped/dropped a series' records `prop__` column | the round-trip evaluation reads the current working schema — a skipped series cannot fail, so the family-C defect declares no C6 |
| An earlier `null_cells` nulled a series' records cell | the series already fails; family-C anchor participants declare `C6` jointly and soundly, non-participants declare no C6 |
| A family-C operation before `duplicate_rows` on `history` | later operations select over the mutated timeline (the shipped shared-working-set rule) |
| Two family-C operations on the same series | the second resolves timelines, predecessors, and anchors against the first's output |
| An earlier `schema_drift` renamed/retyped a column `mutate_cells` later targets | eligibility and the type gate evaluate against the evolved schema; a renamed column is addressable only by its new name, a retyped column moves across type gates |
| An earlier `null_cells` nulled a cell `mutate_cells` later selects | the cell is a no-mutation unit — a mutation transforms a present value, NULL stays NULL |
| A later `null_cells` / `dangle_reference` / family-C operation over a `mutate_cells`-mutated cell | sees the mutated value as working-set truth; a mutated `history.value` participates in later canonical orders and anchor resolutions |
| `duplicate_rows` after `mutate_cells` | copies carry the mutated values — composition, not conflict |
| An earlier `null_cells` nulled a `mispoint_reference` target's id or membership `kind` partner | filtered out — the same population-filter stance `dangle_reference` takes |
| An earlier `dangle_reference` dangled a cell `mispoint_reference` later selects | eligible: the sentinel is non-NULL and, being absent from the target table, is trivially excluded from the donor pool — the mis-point heals the dangle |
| `null_cells`, `mispoint_reference` or `dangle_reference` over a cell `mistype_reference` mistyped | heals or replaces the defect; the earlier declaration stands |
| `mistype_reference` over a dangled, or an already mistyped, cell | filtered out: the id names no live record, so there is no right answer left to misspell |
| `insert_rows` after `mistype_reference`, or after a `mutate_cells` that orphaned a reference's history value | no phantom takes an orphan's id or index (§ `insert_rows`), so an insert never repairs a typo |
| `dangle_reference` after either | the sentinel avoids those orphans' ids and keys (§ Orphan keys) |
| A later `dangle_reference` re-dangles a `mispoint_reference`-mispointed cell | declares what its dangle breaks (`C10` on a member id, `C17` on a records reference); the earlier mis-point's label stands |
| `duplicate_rows` on a `mispoint_reference` target's referencing table | copies join the pooled population like any other operation |
| `duplicate_rows` on a `mispoint_reference` target's donor table | the distinct-id universe and donor creation times are unchanged — copies carry the same `record_id` and `created_sim_time` as their source row |
| A family-C operation rewrote/removed a series' events before a `mispoint_reference` on the same records reference | the write anchor and the C6 mirror oracle both read the mutated working `history` |
| `delete_rows` then any sampling operation on the same table | later populations exclude the removed rows |
| `duplicate_rows` then `delete_rows` on the same table | copies are ordinary population rows; a deletion never declares `C9`, and deleting all but one copy of a pinned id heals the duplicate's `C9` — a sound over-declaration (§ `delete_rows`) |
| `delete_rows` removes a records row an earlier `null_cells` / `mutate_cells` declared `C6` against | the series is unresolved — C6 still fails, via the missing row rather than the value; the delete's own `C6` declares it, and the earlier `C6` stands — joint, sound declarations |
| `delete_rows` removes the membership row an earlier `dangle_reference` dangled | C10 no longer fails there — the earlier `C10` stands as a sound over-declaration |
| `delete_rows` removes every records row of a `mispoint_reference` donor's id | the mis-pointed cell now dangles: a membership mis-point is a surviving non-NULL member pair resolving to the deleted id, so the delete declares `C10`; a records-prop mis-point resolves to nothing, so the delete declares `C17`, and any `C6` was already declared by the mis-point itself, whose round-trip verdict a donor deletion cannot change |
| `delete_rows` empties a table | the table remains in the catalog with zero rows; later operations see an empty population (no-op). A run may empty every table: exit 0, a bundle of empty tables with their columns, one defect per removed row. `validate` passes it, every mode exports it, and corrupting it again samples nothing |
| `insert_rows` then `delete_rows` | a phantom is an ordinary deletable row; deleting it declares `none`, or `C23` when it leaves a gap in `record_index` — no pin, no series, no inbound reference |
| `insert_rows` then `dangle_reference` / `mispoint_reference` on the same kind | phantom ids join the id universe and donor pools — a mis-point may land on a phantom donor (it resolves; the shipped rules apply) |
| `insert_rows` after `delete_rows` on the same kind | the id universe (evaluated at the insert's start) contains every deleted id — via surviving history rows and reference cells where any exist, and via the tombstone set in every case — a phantom never resurrects a deleted entity, even one that left no other trace |
| `delete_rows` / `insert_rows` after `schema_drift` on the same table | rows are removed/cloned under the evolved schema; a phantom clones post-drift columns; resample eligibility evaluates against the evolved schema |
| family C after `delete_rows` orphaned a series | family-C operations still select those `history` rows; the C6-mirror oracle fails the round-trip (no records row — an unresolved series), so an anchor participant declares `C6` beside the delete's own `C6` — the joint declaration on an already-failing series; non-participants declare no C6 |
| `duplicate_rows` `mutation` after `mutate_cells` on the same cells | copies clone the mutated working values, then transform them — composition, not conflict |
| an earlier `null_cells` nulled a row's `left_sim_time` | the row is filtered from every `distort_intervals` mode's population (all three require non-NULL `left_sim_time`); it may still serve as an `overlap` pair's successor B, read at `slice_at` |
| an earlier `null_cells` / `mutate_cells` / `dangle_reference` / `mispoint_reference` changed a membership row's element or member values | `distort_intervals` timeline identity reads the working values — the row groups under its current values, and adjacency follows |
| an earlier `delete_rows` removed membership intervals | `distort_intervals` timelines and adjacency resolve over the survivors |
| an earlier `duplicate_rows` duplicated an interval | the copy joins its timeline; byte-identical copies tie and are interchangeable; a copy may form an `overlap` pair with its twin — the rewrite rule needs no special case |
| an earlier `distort_intervals left_before_join` inverted a row, a later `overlap` selects it as the pair's earlier row A | the rewrite sets `A.left' ≥ A.joined` — the inversion is healed; the earlier `C10` stands as a sound over-declaration |
| an earlier `distort_intervals left_before_join` inverted a row, a later `gap` / `left_before_join` targets it | filtered out — both populations require `left ≥ joined` (+2 / strict >) on working values |
| `distort_intervals` then `null_cells` / `dangle_reference` / `delete_rows` / `duplicate_rows` on the same table, or a second `distort_intervals` on the same table | later populations, canonical orders, and timeline resolutions see the rewritten timing values — working-set truth |
| an earlier `schema_drift` renamed / dropped an `elem__` column | `distort_intervals` timeline identity groups on the current working schema's element columns — the evolved schema, as everywhere |

Selection is **category-uniform**: it filters and orders the working table's own columns,
so `records`, `membership`, and `fixed` (`history`) tables are all valid targets with no
per-category code path. `duplicate_rows` may target `history` (a duplicate tick is a
legitimate defect); `mutate_cells` may target `history.value`, its one eligible
fixed-category column (§ mutate_cells vocabulary and eligibility); `null_cells`,
the referential operations, and `schema_drift` are confined by their column-eligibility business
rules (§ Validation Rules) to records/membership value columns, so only `duplicate_rows`
and `mutate_cells` ever reach `history` — near-duplicate `jitter` is confined to numeric
`prop__` / `elem__` payload columns, and `history` has none (its one numeric column,
`sim_time`, is structural).

### The working set, the working connection, and scale

The working set is one Arrow table per sidecar table, materialized once through
`Emit.query_typed`. The operations' DuckDB work goes through one **working connection**: an
in-memory DuckDB instance the `CorruptState` opens on construction through
`corrupt_connection(":memory:")`: the reader's `configured_connection`, under the emit
connection's thread cap, memory limit and spill directory, spilling into its own
subdirectory, with DuckDB's two allocator flush thresholds lowered to 16 MiB on that
instance alone, so freed buffers go back between operations. Working tables register on it under
run-unique relation names, each unregistered when the code that registered it is done;
`corrupt_emit` closes the connection on success and on failure. Selection, `where` and
placement evaluation, the canonical ordering of populations, the `sentinel` and
`resample` donor-pool queries, the mutation and retype casts and every impact oracle run
there. The base-emit writer's canonical sort does not: the writer opens its output
database through the same `corrupt_connection` and sorts each working table straight into it
on that **output connection**, holding no sorted Arrow copy.

| Holder | Size |
|---|---|
| Arrow, the working set | every table's current content (391 MB on security-logs) |
| Arrow, operation-start snapshots | the operation-start content of each table one operation replaces, released once that operation's impact is resolved |
| DuckDB, the working and output connections | sort and join state of the current statement (an operation's on the working connection, the writer's canonical sort on the output connection), under the memory limit, spilled past it |
| Python, per operation | the drawn units and their drafts, O(selected units); one float per pooled unit for a weighted draw (the RNG contract) |
| Python, never | a list, dict or tuple per pooled unit or per population row |

Pooled units are addressed by position: a unit index maps to its table, row and column by
arithmetic over per-table population sizes and resolved-column counts, and a population
row's physical index is read from the canonically ordered result as an Arrow array.
Impact resolution is set-based: each oracle answers for every touched subject of one
operation in a fixed number of statements, joining the working tables to a relation of
touched keys. How many statements an operation issues depends on its kind and on how many
tables it resolves, never on how many defects it injects. The one statement that grows
with the config is `schema_drift`'s cast, one per `retype_to` column.

**The time bound.** Each corrupt run finishes within 120 seconds of wall time on the
largest published emit at the default thread cap. An author iterating with the
`corrupt-config` skill reruns `corrupt` until `defects.json` says what they meant; two
minutes keeps that loop usable. Cascade (cascade-coffee-supply) is the largest published
emit; its 58.4 s holds the bound. Measured on composite's published emits at the default
thread cap and the 3 GiB memory-limit default, THP `madvise`; the rows measured on `ed6a2f8f`
ran one process per run under an exclusive gate (medians of 3 where marked):

| Run | Wall | Peak RSS | Measured on |
|---|---|---|---|
| cascade-coffee-supply, [`tools/every_operation.py`](../../tools/every_operation.py)'s config (29,507 defects; Cascade publishes no `corrupt.yaml`), median of 3 | 58.4 s | 4.84 GiB | forge `ed6a2f8f`, emit `65e40fad5` |
| security-logs, the shipped [`docs/examples/security-logs/corrupt.yaml`](../examples/security-logs/corrupt.yaml), all thirteen kinds at about 1 % (57,409 defects), median of 3 | 44.2 s | 2.42 GiB | forge `ed6a2f8f`, emit `65e40fad5` |
| security-logs, `tools/every_operation.py`'s config (17,854 defects) | 34.0 s | 2.05 GiB | forge `ed6a2f8f`, emit `65e40fad5` |
| security-logs, `mistype_reference` `typo` at 1 % of the decisions' subjects (4,384 cells, thousands of distinct orphans) | 8.8 s | 2.03 GiB | forge `5f176bb4`, emit `4a284c048` |
| security-logs, `drop_events` at `rate: 0.01` on `history` | 8.45 s | 2.24 GiB | by 2026-12-07; forge and emit not recorded |
| security-logs, engine-written columns renamed and dropped, an author column dropped | 7.6 s | 2.054 GiB | by 2026-12-07; forge and emit not recorded |
| nhs, an earlier operation set at about 1 % (2,013 defects), not the shipped `corrupt.yaml` | 8.2 s | 1.80 GiB | by 2026-12-08; forge and emit not recorded |
| nhs, the shipped [`docs/examples/nhs/corrupt.yaml`](../examples/nhs/corrupt.yaml) (2,499 defects) | 7.8 s | 1.15 GiB | forge `ed6a2f8f`, emit `65e40fad5` |
| nhs, `tools/every_operation.py`'s config (6,407 defects) | 16.1 s | 1.57 GiB | forge `ed6a2f8f`, emit `65e40fad5` |

Cascade's run peaks over the 4 GiB published-export bound: two sorted copies of `history`,
in `freeze_series` and `shift_sim_time`, are an open finding. On forge `ed6a2f8f`, every
export of the nhs and security-logs bundles corrupted by their shipped and every-operation
configs (base, source, dimensional) peaks at most 1.22 GiB and every stream at most
1.25 GiB. In the check of 2026-12-15, every run (corrupt, `validate`, `init`, export, stream
over the corrupted outputs) peaked under 4 GiB, the highest at 3.33 GiB. The synthetic guard is a ratio test:
on a 50,000-row `history`, `drop_events` at `count: 1000` takes less than four times the
wall time of `count: 10` ([`tests/corrupters/test_scale.py`](../../tests/corrupters/test_scale.py)).

### The impact model

An operation's `apply` returns an `AppliedOperation`: the tables it replaced with their
operation-start content, and one **draft** per defect it injected — the defect's class,
rule and locator, plus its **acts**, what it did to the working set.

| Act | Recorded by | Footprint |
|---|---|---|
| `CellAct` — a value written into an existing row's cell | `null_cells`, `mutate_cells`, `dangle_reference`, `mispoint_reference`, `mistype_reference` (an edge's co-written cells are acts of their own), `shift_sim_time` (`sim_time`), `distort_intervals` (the timing cells) | table, the row after the write, column, value before and after |
| `RowAddedAct` — a row added | `duplicate_rows` (each copy), `insert_rows` (each phantom) | table, the new row, the columns this act transformed in it (empty for an exact copy) |
| `RowRemovedAct` — a row removed | `delete_rows`, `drop_events`, `freeze_series` | table, the removed row's operation-start content |
| `ColumnAct` — a column renamed, retyped or dropped | `schema_drift` | table, the change, the column before and after |

A **subject** is the unit at which one check passes or fails: a `history` series for C6, a
membership row for C10, a referencing cell for C17. Each check names, for each subject,
its **read set**: the rows and cells its predicate reads. A draft **participates** in a
subject when one of its acts touches the subject's read set, in the operation-start state
or in the post-operation state. The rule:

> A defect declares check C exactly when some subject of C fails on the post-operation
> working state and the defect participates in it.

Two refinements keep the labels sound and tight:

- **C6 keeps the anchor-participant rule.** A `history` act participates in its series only
  when its row was the series' anchor at operation start or is the anchor after (§ The C6
  oracle and the anchor-participant rule). Without it, every row of a frozen tail would
  declare C6.
- **A copy inherits; it does not re-declare.** A row added by copying is in the read set of
  every cross-row subject (C6's series, C9's pin, C17's target identity, C19's origin
  group, C20's join order, C23's record identity and index sequence, C25's key group). For
  its own row-local subjects (C7, C10, C16, C18's row clauses, C21 and C24) only the cells the operation
  transformed in that copy count, so a byte-identical copy of a row an earlier operation
  already broke declares nothing new there — the earlier defect already names the code.

| Check | Subject | Read set (what a participating act touches) |
|---|---|---|
| C3 | a column entry carrying `ids_of_kind_in` | its own table entry and the owning kind's records-table entry (a column act on either) |
| C12 | a type's records-table entry | that entry's column list (a column act on it) |
| C6 | a series `(kind, record_id, property)` with a non-empty C6 view | the series' anchor rows; every `records__<kind>` row with that `record_id`, cell `prop__<property>` (and `ref_kind__<property>` for an any-kind reference); the column itself |
| C7 | one row's NULL group (`deactivated_at` / `active`; a reference's two or three encodings; a member pair) | that row's group cells |
| C9 | a pinned id | an added or removed row carrying the id in its `records__<type>` table |
| C10 | one membership row | its timing cells; its member pairs; an added or removed records row its member pairs name |
| C11 | a `(kind, property)` pair | an added or removed `history` row of the pair; the `prop__<property>` column of `records__<kind>` |
| C13 | a record's genesis row for a tracked round-trippable property | the records row's `record_id` and `created_sim_time` cells, or the row added or removed; the `history` row at its `created_sim_time` (added, removed, or its `sim_time` written); the column |
| C16 | one records cell of an enum-domained column | that cell |
| C17 | one referencing cell (a records reference, an `ids_of_kind_in` element, a member kind cell) | that cell and its co-written encodings; for an `ids_of_kind_in` element, the governing row's cell in the column `ids_of_kind_in` names (`prop__serves`) and that column's entry; an added or removed row of the target identity `(kind, id)`. A records reference or member pair must resolve to exactly one row; an `ids_of_kind_in` id to at least one row of the served kind, so copying a named row breaks only the former |
| C18 | one row C18 reads (a lifecycle row, a `state__<L>` history row, a roles row, an `engine__decision` or `engine__waiter` row) | that row's cells C18 reads; an added or removed row its predicate resolves to (a roles row's owning record, a decision's or waiter's subject record); a column act on a column C18 reads |
| C19 | a type row's origin clauses; an origin group `(origin, origin_number, link)` | the row's `origin`, `origin_number` and link cells; a row added to or removed from the group, or a write to a cell of the group the check reads |
| C20 | one owner's rows in one membership table | a row of that owner added or removed, or a write to its `joined_sim_time` |
| C21 | one instant already reached (a `history.sim_time`, a records or membership instant cell) | that cell, written or in a row added |
| C22 | a `history` series | a row of the series added, removed, or its `sim_time` or `value` written; the records column's `may_be_emptied` mark |
| C23 | a records identity `(fork_path, record_id)`; a table's index sequence on one `fork_path` | a row added or removed; its `record_index` or `created_sim_time` written |
| C24 | one cell or `history` row of a `required`, never-NULL or bounded column; a bounded column's entry | that cell or row, written or added; a column act on the column |
| C25 | the rows sharing a `presentation_id` within its `unique_within` | a row of the group added or removed, or its `presentation_id` written |
| C26 | a hold, a wait, or an `engine__waiter` row (§ C26: holds and waits) | the row's timing, member and claim cells; the holder's `deactivated_at` and records row; its state and run series; the waiter's `status` series, `prop__requested_at`, subject and `prop__book_rule` |

**The oracles mirror `validate`.** Each oracle evaluates its check's predicate, gates, skips
and duplicate handling exactly as forge's `validate` does, restricted to the operation's
touched subjects; the C3 and C12 oracles read the post-operation `WorkingTable` specs,
which are what the writer writes, and evaluate the reader's own clause functions on them.
The oracles read those clauses and the contract names they key on through the
conformance module's public rule surface ([`conformance.md`](conformance.md) § The rule
surface the corrupter shares): one copy of each rule, never a mirror kept in step by hand.
Where `validate` and the contract disagree, that is a reader defect, fixed in the reader,
never mirrored. A draft no oracle returns declares `none` (§ The impact vocabulary).

**Soundness.** A subject's verdict depends only on its read set. If an operation flips a
subject from passing to failing, it touched the read set, so some draft participates and
declares the code. Composed over operations, `validate`'s failing set on the final output
is contained in the union of declared codes. The C6 refinement keeps this by the
anchor argument (§ The C6 oracle and the anchor-participant rule); the copy refinement
keeps it because an untransformed copy can fail a row-local subject only by repeating a
failure its source already carried. The engine checks the conclusion at run time (§ The
self-check and the agreement harness).

### The impact vocabulary

| `impact` entry | Meaning | `validate` sees it |
|---|---|---|
| `C3`, `C12` (structural); `C6`, `C7`, `C9`, `C10`, `C11`, `C13`, `C16`–`C26` (semantic) | this defect makes that conformance check fail | yes |
| `none` | no conformance check fails from this defect: the stored values are legal and wrong | no |

A defect's `impact` is either a non-empty set of check codes or exactly `none`; `none`
never joins a code. The codes are exactly the checks an operation can break: no
operation adds, removes or renames a table, writes an identity column, or touches
`branches`, so C1, C2, C4, C5, C8, C13's structural clauses and C15 hold by construction
(§ Structural breaks). Some clauses of the breakable checks are out of reach too: no
operation writes a structural column NULL (C24), a membership or creation instant past
the slice (C21), or a second fixed table (C3).

**Every rule the contract states is a check.** The contract's conformance procedure reads
every statement an operation can break but one, so `impact` is one vocabulary: a student who
finds a duplicate with `validate` and a grader with the answer key use one word for it, C23.
What each check covers that the corrupter injects:

| Shape | Operation that injects it | Declares |
|---|---|---|
| A row or instant past `slice_at` | `shift_sim_time` `offset`; `mutate_cells` scaling or `duplicate_rows` jitter of `prop__entered__<L>` | C21 |
| Tied `history` rows | `shift_sim_time` `collide`, or an `offset` onto an existing tick; `duplicate_rows` on `history` | C22; C6 too when the tie-break moves the anchor (C6 is deterministic through its `value DESC` tie-break, and the exporters' as-of rule reads a tie by its least value) |
| Two equal neighbours in a series | `drop_events`; a `mutate_cells` rewrite or a `shift_sim_time` swap; `duplicate_rows` on `history` | C22 |
| A late NULL in an unmarked series | `shift_sim_time` moving a creation row that holds NULL behind another row | C22 |
| A repeated record | `duplicate_rows` on a records table | C23, with C9, C17 or C19 when they fire. Membership: C20, always (a repeated `join_index`) |
| A gap or a misorder in `record_index` | `delete_rows` (unless it removed the highest index); `insert_rows` (a phantom whose index outranks a later-created record) | C23 |
| A NULL in a `required` or never-NULL engine-written column; a value past a declared `min` / `max`, in a cell or in `history`; a `history` value of a bounded column that does not decode, or NaN; a bounded column retyped to text | `null_cells`; `mutate_cells`, jitter or resample; `schema_drift` | C24 |
| An engine-written column retyped off its contract type | `schema_drift` | C12 |
| A membership row whose owner is gone | `delete_rows` of a records row that owns membership rows | C10 |
| A repeated or emptied presentation key | `duplicate_rows`, `insert_rows` (a phantom that keeps its donor's key), `null_cells`, `mutate_cells` on a kind with a `presentation_id` | C25 |
| A misspelt or emptied role name; a changed `elem__lifecycle` or `member__bound__kind` | `mutate_cells`; `null_cells` | C18 |
| A hold or wait that outlives its record, its run or its state | below | C26 |

Two breaks stay `none`, because the contract checks neither: a record whose latest change
no longer sits at its `last_mutation_sim_time` (the contract states it, and says no check
reads it), and a roles `elem__run` or an `engine__decision` / `engine__waiter` `prop__run`
retyped to `VARCHAR` whose values still cast (C12 holds the type of `engine_written`
columns only, and C18 reads a run through a cast). A zero-length membership interval
would fail C10, but no operation writes one (§ Invariants).

**A planted NULL or a real one.** `null_cells` touches the records cell only; it cannot
target `history.value`, and no mutation yields NULL. On a tracked column of a type C6
round-trips (BIGINT, DOUBLE, BOOLEAN, VARCHAR) the series still ends on a value, so C6 fails and `defects.json` lists the cell. A real emptying — a later
`history` row holding NULL, in a column the sidecar marks `may_be_emptied` — has NULL in
both and passes: a NULL after creation is no defect in a marked column, and still breaks
C22 in an unmarked one. On an untracked column a planted NULL is `none`, unless the column
is `required` or never-NULL (C24) or a check reads it (C7, C18, C19, C25). In an export
without its bundle, only the answer key tells a planted NULL from a real one.

### C26: holds and waits

C26's subjects are the rows of a type's `capacity__holders` collection and of
`engine__queue`'s `waiters`, each naming a record through its member pair, the **holder**,
and the rows of `engine__waiter`. An interval ends at `left_sim_time`, or is open when that
is NULL. It is broken when it outlives an **end**: a closed interval ends after it, or an
open one exists at all, whatever instant the end is at.

| Clause | The end |
|---|---|
| the record | the holder's `deactivated_at`, when it has one |
| the run | the end of the lifecycle run that took the hold or queued the wait |
| the state (a wait only) | the first `history` row of the holder, after the join, that leaves the state its claim names: a `state__<L>` row of another value, or any `run__<L>` row |
| an `engine__waiter` row | its first `status` row other than `waiting` (else never) is no later than its subject's `deactivated_at`, when that is at or after `prop__requested_at`, and, with a `prop__book_rule`, no later than its subject's first leaving of that rule's state after `prop__requested_at` |

The claim column (`elem__claim` on a holder, `elem__on_acquired_rule` on a waiter) holds a
transition id `<lifecycle>:<state>:<transition>`, which names the lifecycle L. The **run** is
the one the holder was in when the interval began: its latest `run__<L>` row of `history` at
or before `joined_sim_time`, when that value is 1 or more. It ends at the earliest row of the
holder, at or after the run's own row, that is

- a `state__<L>` row whose value is a terminal state of L; or
- a `run__<L>` row whose number is greater.

The second is needed because the contract keeps one net value per instant: a lifecycle that
finishes and restarts in one instant shows no terminal state, only the increment. The search
starts at the run's own row, not at `joined_sim_time`, because a hold pointed at a patient
whose pathway was already over outlived that run from its first instant. Run values are text
in `history` and compare as integers. When the claim names no lifecycle of the holder's
type, the holder was in no run at `joined_sim_time`, or neither end exists, the run clause
does not apply: there is no run to outlive. The state clause counts only rows strictly after
the join instant, so a state row at the join instant is not counted; equal instants pass;
holds are bound to no state.

A defect takes part when it writes the row's timing, member or claim cells (in a copy, only
the cells the operation transformed), writes the holder's `deactivated_at` or adds its records
row, adds, removes or rewrites a row of its state or run series, or changes an
`engine__waiter` row's `status` series, `prop__requested_at` or subject:

| Operation | Breaks it when |
|---|---|
| `distort_intervals` `overlap` | the pair's two intervals belong to different runs of one member: the first then ends inside the second run |
| `distort_intervals` `gap`, `left_before_join` | never: both end the interval no later than before |
| `null_cells` on `left_sim_time` | the interval's holder or run has ended, or a wait's state was left |
| `mispoint_reference` on the member id or a waiter's subject | the new holder was deactivated, or its run or state ended, before the interval does, even before it began |
| `shift_sim_time`, `mutate_cells` on the state or run series | the run's end, or a wait's leaving of its state, then lies before the interval's end |
| `mutate_cells` on an `engine__waiter`'s `status` series | the rewritten series leaves `waiting` later than its subject's end or state |

### Structural breaks

Corrupters break structural checks on purpose, and declare each break. Only a
`schema_drift` column act can break a structural check, and only two:

| Column act | Breaks | Why |
|---|---|---|
| a rename or drop of an engine-written column | C12 | the type must carry the column under its composed name |
| a retype of an engine-written column away from its contract type, values still casting (`capacity__units`, `run__<L>` to `VARCHAR`; `entered__<L>` to `DOUBLE`) | C12 | an engine-written column has its contract type |
| a rename of any column to a name whose property part contains `__` | C12 | every column whose property name contains `__` must be engine-written |
| a rename or drop of a column an `ids_of_kind_in` names (`engine__queue`'s `prop__serves`) | C3 | `ids_of_kind_in` must name a column of the owning kind's table; C17 skips an `ids_of_kind_in` element whose governing column fails C3, so no C17 fires there |

The same act breaks whatever semantic checks read the column, found by their oracles.
Measured on the spanning fixtures:

| Drift | `validate` fails, and the defect declares |
|---|---|
| rename a lifecycle state column (`prop__state__<L>`, tracked) | C11, C12, C13, C18 |
| drop a lifecycle run column (`prop__run__<L>`, tracked) | C11, C12, C18 |
| drop `prop__capacity__units` (always tracked) | C11, C12 |
| rename an untracked engine-written column (`prop__booking__horizon`) | C12 |
| rename or drop `engine__queue.prop__serves` | C3, where a waiters column declares that its ids are of the kind `prop__serves` names; `none` on a bundle without one |

Every other structural check holds by construction: no operation adds, removes or renames a
table, writes an identity column, or touches `branches`, and the writer regenerates the
catalog half of the sidecar from what it wrote (§ The base-emit writer). C8 holds whatever is
removed: it constrains the `fork_path` values present, and an emit with no row is legal
([`conformance.md`](conformance.md)). A retype changes no name, so it breaks a structural
check only through C12's type clause, on an `engine_written` column; a roles `elem__run` or a
decision's `prop__run` carries no `engine_written`, so its retype is `none` while its values
cast. A bounded column retyped to text breaks C24, a semantic check.

### Engine kinds and engine-written columns

Engine kinds and engine-written columns are corruption targets: several engine kinds carry
data a consumer needs (the decision log, queues, bookings), so their defects are
first-class. `category`, `record_kind` and `glob` resolve over every sidecar table, engine
kinds' tables and engine-written membership tables included: `category: records` resolves
`records__engine__queue` on the bed world, and `record_kind: engine__queue` resolves
`records__engine__queue` and `membership__engine__queue__waiters`. No flag excludes engine
tables — "every records table" is what the selector says — and an author who wants only
types names them with `tables` or a glob. A resolved table that lacks a column entry, a
`where` key or a placement column contributes no units (the lenient rule), so a class
selector over author columns stays portable.

Engine-written columns are eligible as their name class makes them: an engine-written
column renders as `prop__<name>`, so the payload classes admit it; a parent link and
`capacity__queue` carry `references`, so they are reference columns (§ Reference edges);
an engine-written membership table's `elem__*` columns are element payload and its
`member__*` columns member pairs. What a defect on one declares comes from the oracles, not
from a rule per column. On a conformant source with no earlier operation, the cell's own
codes are (a copy also declares what the copied row breaks — C9 on a pinned id, C17 on a
referenced row, C19 on a `generated`, `arrives` or `made_by` row):

| Target | Operation | Declares |
|---|---|---|
| `prop__state__<L>` (tracked, enum-domained) | `null_cells` on a row whose `run__<L>` > 0 | C6, C18 |
| `prop__state__<L>` | `mutate_cells` to a value outside L's states | C6, C16, C18 (C12 holds `enum_domains[T]["state__<L>"]` to exactly L's states, so C16 and C18 fire together) |
| `prop__state__<L>` | `mutate_cells` `resample` to another state of L | C6 |
| `history.value` of property `state__<L>` | `mutate_cells` to a non-state value | C18, and C6 when the row is an anchor participant |
| `prop__run__<L>` | `mutate_cells` `scale`, or jitter on a copy | C6, and C18 when the new run breaks `run ≥ 0`, the NULL rule, a roles row's `elem__run ≤ run` or a decision's `run ≤` its subject's |
| `prop__entered__<L>` (untracked) | `null_cells` on a row whose `run__<L>` > 0; `mutate_cells` | C18; `none`, or C21 when the new instant lies past `slice_at` |
| `prop__capacity__units` (always tracked) | `mutate_cells` `scale`, jitter on a copy | C6 |
| `prop__capacity__units` | `schema_drift` retype to `VARCHAR` | C12 |
| `prop__capacity__queue` (tracked reference to `engine__queue`) | `dangle_reference`; `mispoint_reference` | C6, C17; C6 |
| a parent link `prop__<link>` (immutable, untracked reference) | `null_cells`; `dangle_reference`; `mispoint_reference` | C19; C17; C19 when the new link collides inside its origin group, else `none` |
| a roles `elem__run` / `elem__lifecycle` / `elem__role_name` | `mutate_cells` | C18 |
| `membership__engine__queue__waiters.elem__eligible` (`ids_of_kind_in`) | `mutate_cells` `typo` | C17 |
| `records__engine__queue.prop__serves` (enum-domained) | `mutate_cells` `out_of_domain` | C16, and C17 for each waiter row with a non-NULL `elem__eligible` it governs |
| a row of an engine kind | `duplicate_rows` | C23, and C17 when another row references it (C19 holds an engine row only to `origin = engine`) |
| `records__engine__decision.prop__subject` (any-kind) | `dangle_reference`; `mispoint_reference`; `null_cells` | C17, C18; C18 when the new subject's run is lower than the decision's, else `none`; C18 (the edge is NULL together, so C7 holds) |
| a never-NULL untracked engine-written column (`capacity__retiring`, `booking__horizon`, …) | `null_cells` | C24 |

The waiter lines are decided on the conformance spanning fixture: neither published emit has
a waiter at the pin with `elem__eligible` set.

### What each operation breaks, and the impact it declares

Every operation reports drafts; the resolver decides each defect's `impact` (§ The impact
model). The table lists what the oracles can find for each operation — a guide for authors
and graders, not a rule an operation applies.

| Operation | `class` | Locator | Can declare |
|---|---|---|---|
| `null_cells` | `missing_value` | cell | C6 (a tracked round-trippable cell), C7 (a half-NULL group), C18, C19 (a parent link), C24 (a `required` or never-NULL column), C25 (a `presentation_id`), C26 (`left_sim_time`); `none` |
| `mutate_cells` | one per mutation kind (§ What mutate_cells does) | cell | C6, C16, C17 (an `ids_of_kind_in` element; a governing `prop__serves`), C18, C21 (an instant past the slice), C22 (on `history.value`), C24, C25, C26 (a state, run or waiter `status` series); `none` |
| `duplicate_rows` exact / `jitter` / `mutation` | `duplicate_row` / `near_duplicate_row` / `conflicting_duplicate_row` | row (post-corruption) | C9, C17, C19, C20, C22 (on `history`), C23, C25, and for a transformed cell C6, C16, C18, C21, C24 |
| `delete_rows` | `deleted_row` | row (source coordinate) | records: C6, C10, C17, C18, C23; never C9. Membership: C20 when a later `join_index` of the owner survives, else `none` |
| `insert_rows` | `phantom_row` | row (post-corruption) | C13 (a kind with a tracked round-trippable property), C19 (a `generated`, `arrives` or `made_by` donor), C23 (an index that outranks a later-created record), C25 (a donor's key kept); `none` |
| `schema_drift` | `column_rename` / `column_retype` / `column_drop` | column | C3, C12 (§ Structural breaks), C6, C11, C13, C18, C24 (a bounded column retyped to text), C26 (a column it reads); `none` |
| `dangle_reference` | `dangling_reference` | cell | C6 (a tracked reference), C10 (a member id), C17, C18 (an any-kind subject) |
| `mistype_reference` | `mistyped_reference` (`typo`) / `case_drift_reference` (`case`) / `whitespace_pad_reference` (`whitespace`) | cell | C17 (a records reference), C6 with it when tracked; C10 (a member id); C18 with C17 (a decision's or waiter's `subject`); C19 with C17 in the rare case of a parent link whose orphan id two children of one `(origin, origin_number)` share |
| `mispoint_reference` | `mispointed_reference` / `point_in_time_dangling_reference` | cell | C6 (a tracked reference), C18, C19 (a parent link), C26 (a member id or a waiter's subject); `none`. `constraint` changes the `class`, never the `impact` |
| `freeze_series`, `drop_events`, `shift_sim_time` | § What freeze_series, drop_events, and shift_sim_time do | row | § The C6 oracle and the anchor-participant rule: C6, C11, C13, C21, C22, C26 (a moved state or run row ends a hold's run or a wait's state sooner); `none` |
| `distort_intervals` `overlap` / `gap` | `overlapping_interval` / `interval_gap` | cell (`left_sim_time`) | `none` — C10 and C20 cannot fire (Invariants); `overlap` across two runs of one holder is C26 |
| `distort_intervals` `left_before_join` | `inverted_interval` | row | C10; and C20 when the rewritten join instant rises above the join instant of the owner's next row (higher `join_index`) |

A multi-table operation's defects are resolved per defect, so a pooled `null_cells` over
`category: records` declares `C6` for a tracked cell in one table and `none` for an
untracked cell in another, exactly as two single-table operations would. Locators carry each
defect's own table, and the canonical defect order discriminates by table first. Placement
is invisible to the manifest — it never appears in a `DefectRecord` — because it changes
selection, not the nature or location vocabulary of any defect.

**C7 groups are structural**, driven by column shape: the membership pair
`member__<f>__kind` / `member__<f>__id` (all-NULL or all-non-NULL), a reference's
encodings (NULL together), and the records `deactivated_at` gated by `active`. Nulling one
half of a both-non-NULL membership pair trips C7; nulling the second half (same operation
or a later one) completes an all-NULL pair — C7-conformant — so that second null declares
no C7 and **heals** the first half's C7, leaving a declared-but-no-longer-firing code: a
sound over-declaration, never an under-declaration (§ The self-check and the agreement
harness). For `deactivated_at`, a non-NULL value marks an inactive row, so nulling it
always violates NULL-iff-active. Nulling a records reference writes every encoding of the
edge in one defect (§ Reference edges).

**Retype and the round-trip.** A `schema_drift` retype trips C6 only when the cast changes a
tracked value's codec encoding: `BIGINT → VARCHAR` round-trips, `BIGINT → DOUBLE` does not,
and a retype to a non-round-trippable type (`DATE`, `DECIMAL`, …) makes C6 skip the series.
The C6 oracle reads the latest value of each touched series in one statement and applies the
same codec, on the same gate, C6 itself evaluates. `validate` returns a verdict on every
retype `corrupt` can write: C18 reads run values through a cast
([`conformance.md`](conformance.md)), so a run column retyped to `VARCHAR` whose values
still cast breaks C18 nowhere — it breaks C12 when the column is `engine_written`
(`run__<L>`), and nothing on a roles `elem__run` or a decision's `prop__run` — and a non-NULL
value that does not cast fails C18 at its row.

**`dangle_reference`'s population is restricted three ways**, each an instance of one
precondition — an unresolvable reference cannot be dangled: (1) the reference id is
non-NULL; (2) its kind partner is non-NULL (a membership `member__<f>__kind`, or an
any-kind reference's `ref_kind__<name>`); (3) the target kind's records table is present
in the working set (a conformant emit may omit a referenced kind's table entirely). The
rewrite uses a fixed sentinel prefix `DANGLING_ID_PREFIX = "__dangling__"` plus the
smallest non-negative integer suffix absent from the target table's id column on the sole
`fork_path` — deterministic and guaranteed-absent, verified against the working set (so it
accounts for prior operations); for an any-kind reference the target is the row's own
`ref_kind__<name>` value. The kind partner stays non-NULL, so the C7 group stays whole while
resolution fails; a records reference's `ref_index__<name>` is co-written with the index
sentinel `-(n+1)` (§ Reference edges).

**`mispoint_reference` extends `dangle_reference`'s three population filters with a
fourth — a non-empty donor pool — and rewrites the id to a real row instead of a
sentinel.** A cell survives filtering only when: (1)–(3) are `dangle_reference`'s own,
verbatim; (4) its **donor pool** — the working target table's distinct `record_id` values on
the sole `fork_path`, excluding the cell's current id, sorted ascending — is non-empty. The
target table is `records__<references>` for a fixed reference, the records table of the
row's own `ref_kind__<name>` value (which is kept) for an any-kind reference, and the
member kind's table for a member pair. Each selected cell draws exactly one donor by pool
index (`rng.randrange(len(pool))`, one draw per selected unit, ascending selected-unit
order). Only the id cell is rewritten — plus, for a records reference, its
`ref_index__<name>` sibling, co-written with the donor's `record_index`; a membership id
cell's `kind` partner is untouched, so the C7 pair and C10's resolution both stay intact
by construction — `mispointed_reference` is invisible to `validate` unless a check that
reads the target's content fires (C6 on a tracked reference, C18 on a decision's subject,
C19 on a parent link), and is otherwise recoverable only via `defects.json`.

`constraint: created_after_reference` narrows the donor pool to ids whose creation time
(the minimum `created_sim_time` among a donor's rows) is strictly greater than the
cell's **write anchor** — an upper bound on when the reference's current value was
written, read from the same operation-start working state as the pool:

| Referencing cell | Write anchor |
|---|---|
| membership `member__<f>__id` | the row's `joined_sim_time` |
| records `prop__` reference, `history_tracked`, with a resolvable C6 anchor (`series_anchors`) | the C6 anchor's `sim_time` — the exact write time |
| records `prop__` reference otherwise (untracked, no `record_kind`, no series, or an empty C6 view) | the row's `last_mutation_sim_time` — no property write postdates it |

Anchoring at `last_mutation_sim_time` rather than an unknowable exact write time keeps
every `point_in_time_dangling_reference` label sound at the cost of a smaller donor
pool — soundness of the ground-truth artifact over defect volume. The narrowed pool
flips the declared `defect_class` from `mispointed_reference` to
`point_in_time_dangling_reference`, labeling the late-arriving-dimension case: a reference
that resolves *now* but was dangling *at the moment it was written*. An empty pool (no
donor, or none late enough) population-filters the cell rather than erroring — the same
data-vs-config distinction every zero-row population in this family follows.

No `history` co-write hides a mis-pointed tracked reference: `defects.json` carries the
truth, the same stance `dangle_reference` takes. A `dangle_reference` that later mis-points
a cell (or a `mispoint_reference` that later re-dangles one) **heals** the earlier defect's
resolution — the sentinel is trivially excluded from any donor pool, so the mis-point is
always eligible, and the earlier declaration stands as a sound over-declaration.

**`mistype_reference` misspells a reference that resolves.** Its unit is one reference cell,
as `dangle_reference`'s is: a records reference (fixed, any-kind or engine-written) or a
membership member id. Beside `dangle_reference`'s three population filters it has a fourth:
the id names a live record of its kind, because an id that names nothing has no right answer
left to misspell. `mutation` is required and takes the three transforms that leave a
recognisable id:

| `mutation` | Candidates for the new id |
|---|---|
| `{kind: typo}` | each exchange of two adjacent characters that changes the id, positions scanned from the unit's seeded start, then the id with its last character struck again, and again |
| `{kind: case, form: upper \| lower \| title \| swap}` | the id in that case |
| `{kind: whitespace, where: leading \| trailing}` | the id with one space added |

The unit takes the first **acceptable** candidate: one that differs from the id and is absent
from the kind's **held ids**, which are its live records, the records this run deleted, its
pinned ids, every orphan an earlier run recorded, and every orphan this run made by another
route (a dangle's sentinel, a rewritten history value). So a typo never resolves by accident.
It may meet an orphan an earlier `mistype_reference` unit made: both cells then name one
orphan and share its key. `case` and `whitespace` have one candidate each, and a unit whose
candidate is not acceptable (an all-digit id has no case) is a no-mutation unit.

A records reference's `ref_index__<name>` is co-written with the orphan's recorded index,
and its `ref_kind__<name>` is kept; a member pair has no index column, so only the id is
written. `history` is never touched, so a tracked reference's trail keeps the right id and
C6 catches the cell. The new id's keys are slipped from the target's own (§ Orphan keys).

**`schema_drift` transforms the catalog, not row identities.** A rename relabels the
column in `WorkingTable.spec` and the Arrow field, preserving the `ColumnSpec`'s other
fields; a retype casts via DuckDB `CAST`, updating `type` while keeping `references` /
`history_tracked`; a drop removes the column from spec and Arrow. `DriftRenamePreservesCategory`
rejects a rename target that would change the column's structural category (a `prop__`
renames only to a `prop__`, an `elem__` only to an `elem__`), so C5 holds by construction.
The `rename_to` / `retype_to` / `drop` maps within one `schema_drift` resolve against the
**pre-operation schema** and apply as a single atomic set-semantics transform, not chained
left-to-right — a drift whose targets would collide fails at apply time. This
order-independence is what makes sorting those keys in the config fingerprint sound (§
Determinism, canonical ordering, and the config fingerprint). An enum-domained column is
drift-eligible like any payload column: a rename of an untracked one declares `none` (the
column leaves its entry's view, so C16 cannot see it), a rename of a tracked one C11 and
C13.

**Near-duplicate `jitter`** perturbs each copied row's `target.columns` cells (numeric
`prop__` / `elem__` payload cells only) by an additive delta drawn from the `Distribution`:
a `DOUBLE` cell stores `value + delta` as-is; a `BIGINT` cell stores
`round(value + delta)` (round-half-to-even) back in the integer type, so the column keeps
its type; a NULL cell stays NULL (no delta applied). Deltas are drawn in canonical row
order, then `target.columns` list order. A delta may vanish in the store (rounding,
float absorption) — the copy is still injected, and the oracles find only what its stored
values break, so a no-op perturbation never declares a code it cannot trip.

### Reference edges: one edge, two or three encodings

A records reference is one edge. A fixed reference (the column's sidecar entry carries
`references`) has two encodings — id-space `prop__<name>` (joining the target's
`record_id`) and index-space `ref_index__<name>` (joining the target's `record_index`;
[`bundle.md`](bundle.md) § The dense record index). An any-kind reference (the entry
carries `references_kind_column`) has three: `prop__<name>`, `ref_kind__<name>` (the
target kind) and `ref_index__<name>`. The encodings are NULL together (C7) and resolve
together (C17). The rule: an operation that rewrites a reference rewrites the **edge, not
a column** — it writes every encoding it changes in the same defect. Rewriting only the
id-space encoding would leave the index-join still resolving to the old target: an
undeclared recovery path, so `defects.json` would misdescribe the injected defect. One
defect, one `DefectRecord`, one `CellAct` per written cell; the locator is the
`prop__<name>` cell.

| Operation | `prop__<name>` | `ref_index__<name>` | `ref_kind__<name>` (any-kind) | Edge after |
|---|---|---|---|---|
| `null_cells` | NULL | NULL | NULL | consistent: a whole missing reference |
| `dangle_reference` | `__dangling__<n>` | `-(n + 1)` — negative, hence absent from the 0-based index domain; deterministic from the same suffix `n` | kept, so the edge names a real kind and an absent id; `n` is minted per target kind, the row's `ref_kind__` value | consistent in shape, unresolvable |
| `mistype_reference` | the misspelt id | the orphan's recorded index, a slip of the target's (§ Orphan keys) | kept | consistent in shape, unresolvable |
| `mispoint_reference` (both `constraint` modes) | the donor's `record_id` | the donor's `record_index`, read from the operation-start working state | kept; the donor is drawn from that kind's records table | fully consistent: resolves to the wrong row |

A cell whose `ref_kind__<name>` is NULL is filtered out of all three referential
operations (an unresolvable edge cannot be broken), as a member pair with a NULL
kind is. Every value operation — `mutate_cells`, jitter, conflict mutation, phantom
resample, `schema_drift` — refuses every reference column, fixed, any-kind, engine-written
or member id, at validate time (§ Validation Rules): a value rewrite of one encoding is the
split-edge state no producer makes.

The index sentinel `-(n+1)`: negative values are absent from a 0-based ordinal domain *by
construction* — immune to later `insert_rows` phantoms (which mint upward); deriving it from the id sentinel's suffix `n` keeps the edge visibly one
defect and preserves determinism. `n` is minted once **per target kind** and shared by that
kind's dangles, so every row dangled toward the same kind carries the same
(`__dangling__<n>`, `-(n+1)`) pair — harmless, since edge consistency is a per-row property
and each dangled row has its own `DefectRecord`. How `n` is chosen, and the presentation
key minted beside it, is § Orphan keys.

Row-scoped operations keep the edge whole by construction. `delete_rows` removes whole
rows: inbound `ref_index__` cells elsewhere dangle *alongside* their `prop__` siblings —
both encodings of the same now-broken edge, which C17 finds and the delete declares.
`duplicate_rows` copies whole rows: the edge travels together, and the copy's duplicated
`record_index` is part of the declared duplicate-row defect, exactly as its duplicated
`record_id` is. `insert_rows` clones the donor's reference encodings verbatim — they resolve
to the same targets the donor's do. An element column carrying `ids_of_kind_in`
(`elem__eligible`) is element payload, not an edge: it holds ids as text, one field of a
struct, and its breaks are C17's, found by the oracle.

### Orphan keys

An **orphan** is an id on a marked bundle that names no record; a corrupt run made it. The
corrupter records, for each id it orphans, the keys an export renders in its place, and
declares them with the defect. So an integer- or presentation-keyed column shows a real
orphan key at every site and export invents nothing ([`key-election.md`](key-election.md)
for the rendering, [`defect-visibility.md`](defect-visibility.md) § The four rules for what a
student sees).

| Route | Orphaned id | `record_index` recorded | `presentation_id` recorded (only when the target kind carries the column) |
|---|---|---|---|
| `delete_rows` on `records__<K>` | each removed row's `record_id` that names no row of K after the run's last operation (deleting one copy of a duplicated record, its sibling kept, orphans nothing) | the removed row's own `record_index` — the value every inbound `ref_index__` cell still holds; over several removed copies, the least | the removed row's own value; over several removed copies, the least non-NULL in the column's type order; none when every copy's is NULL |
| `dangle_reference` toward kind K (a records reference or a member id) | the sentinel `__dangling__<n>` | `-(n+1)`, the value it co-writes into a records reference's `ref_index__` | minted with the same `n`: `__dangling__<n>` under a `VARCHAR` or `VARCHAR(n)` type; `-(n+1)` under a signed integer type that can hold it (`TRY_CAST`); none under any other type (an unsigned integer, `UUID`, `DATE`, …) |
| `mistype_reference` | the misspelt id | a slip of the target's index, co-written into `ref_index__` | a slip of the target's key |
| `mutate_cells` on a reference property's `history.value` | the id the new text names, when it names none | a slip of the key of the record the old text named | the same |

A membership removal orphans nothing: no entity id is removed. An `ids_of_kind_in` element
(`elem__eligible`) is payload, not a reference: no export translates it, and it records no
orphan. Every cast to a `presentation_id` type goes through the one cast function
([`declared-types.md`](declared-types.md) § The name check).

**The mint.** A dangle's `n` is the smallest non-negative integer such that `__dangling__<n>`
is absent from K's working `record_id` column at the operation's start, its presentation key,
when one is minted, is absent from K's working `presentation_id` column, and none of the id,
the index `-(n+1)` and the presentation key is recorded for a record this run deleted from K,
for an earlier run's orphan of K (the source's `Sidecar.orphan_keys`), or for an orphan of K
this run made by changing text (a slipped negative key, or a history value set to
`__dangling__0`, could otherwise meet a sentinel's). The run's own dangles toward K are not
avoided, so they share one `n` and one orphan key.

**The slip.** A mistyped id's key is the key of the record the id named before, with the same
kind of slip. One orphan `(kind, id)` has one key for the whole run, derived for the first
unit that makes it, in canonical unit order. A candidate key is acceptable when no live record
of the kind holds it and it is recorded for no other id of the kind, compared **as typed
values**: upper-casing a `UUID` gives the same `UUID`, so it is not acceptable.

| Key | Value |
|---|---|
| `record_index`, and a `presentation_id` of an integer type | the first acceptable of: the key with two adjacent digits exchanged, positions scanned from the unit's seeded start; its last digit struck again once, twice, three times (17 → 71, or 177 when 71 is live; 0 takes 10, 100, 1000). Failing those, the smallest acceptable integer above the column's greatest live value (from 0 when none is live), so an index always exists; a presentation key only if the column's type holds it |
| `presentation_id`, text | the same mutation applied to the target's key when that gives an acceptable value (`PAT_000018` → `pat_000018` under `case: lower`), else the `typo` candidates, which never run out |
| `presentation_id`, any other type | the key's text with one exchange of two adjacent characters, then with two, keeping the first that DuckDB reads as the column's type: a `UUID` with two hex digits exchanged is still a `UUID` |
| `presentation_id`, when no candidate is acceptable or the target's is NULL | none |

The last resort matters for a popular target: an id of 64 characters has about 60
misspellings, each an orphan of its own, while exchanges and struck digits give one index at
most 18 slips. A repeated target gives its least index and its least non-NULL presentation
key. A slip is a legal value of its type and can be an odd one: a `DATE` key can slip to the
year 20240, and exports carry it.

**A history value that stops resolving.** `mutate_cells` on `history.value` reaches reference
properties. The new text is read as the exports read it
([`derivations.md`](derivations.md) § The row-state-events derivation):

| The property | The new text | Result |
|---|---|---|
| a fixed reference | names a live record (a `resample`, or a typo that lands on one) | no orphan |
| a fixed reference | names none | an orphan of the target kind |
| an any-kind reference, `<kind>:<id>` | a kind the column can name, an id that names none | an orphan of that kind |
| an any-kind reference | a kind the column cannot name (`oredr:o03`) | no kind, so no key |
| an any-kind reference whose column declares one kind | no colon (`n/a`, a truncated `ord`) | an id of that kind, the whole text |
| an any-kind reference whose column declares several | no colon | an id with no kind, so no key |

The key rule is total, so no history value can stop a run. An id that already has a key (an
orphan of this run or an earlier one, or a record this run deleted) keeps it and nothing new
is recorded. A new one slips from the key of the id the old text named, when that text named
the same kind; otherwise it takes the index rule's last resort and no presentation key.
`typo`, `case` and `whitespace` slip a text key as the id was slipped, every other mutation
kind by the `typo` candidates; positions are scanned from the unit's own draw, or from the
first position for a kind that draws none, so no operation gains a draw. An id with no key
shows as itself in a text column and as NULL with `reference-unrenderable` in any other.

**Where the keys are recorded.**

- **`base.json`.** The run's `forge_corruption` entry carries `orphan_keys`: one object
  `{kind, record_id, record_index[, presentation_id]}` per distinct `(kind, record_id)`
  the run orphaned, sorted by `(kind, record_id)`, an empty list when it orphans nothing
  (§ The base-emit writer). Earlier runs' orphans are never re-recorded in a later run's
  entry. The reader exposes the union over every entry as `Sidecar.orphan_keys`
  ([`reader.md`](reader.md) § The corruption marks).
- **`defects.json`.** Every defect that orphans an id carries the same key as `orphan_key`
  (§ `defects.json`: what a consumer reads).

**The consistency guarantee.** After a corrupt run, every `ref_index__` cell that names an
orphan equals that orphan's recorded `record_index`, so cell sites and translated sites
render one integer per orphan. Each case holds by construction: `delete_rows` leaves
inbound cells untouched; `dangle_reference` and `mistype_reference` co-write the recorded
index; a phantom copies its donor's reference and `ref_index__` cells verbatim; `null_cells`
nulls the id and the index together; `mispoint_reference` points at a live record; every value
operation refuses reference columns. A recorded index never names a live row: phantoms mint
above the high-water mark and past every orphan's index (§ `insert_rows`), a minted index is
negative, and a slipped one is chosen absent. A deleted record's recorded `presentation_id`
can equal a live phantom's — a phantom may copy its donor's `presentation_id` and the donor
may be the deleted record — which is the duplicate presentation key `insert_rows` already
declares, not a further collision.

**Chained runs.** `corrupt` refuses a source that fails any C1–C13, C15–C26 check, so a
chained run meets an earlier orphan only where nothing that fails a check names it: a deleted
record that nothing references, that has no `history` row and that held its table's highest
`record_index`, or a history value that was not its series' latest. A bundle carrying a
dangle, a mistyped reference, a referenced delete or a duplicate fails a check and is refused
as a source. The chained run keeps every earlier entry
exactly as written (§ The base-emit writer), adds every earlier orphan id to `insert_rows`' id
universe, skips every earlier orphan index when it mints one, and keeps misspellings, slips
and sentinels clear of every earlier orphan's id and keys.

### `duplicate_rows` — the `mutation` mode

`mutation: MutationSpec` is `duplicate_rows`' third mode, alongside exact and `jitter`,
mutually exclusive with it (`DuplicateRows.perturbation_governs_columns`, § Validation
Rules); `target.columns` is required when either perturbation mode is set and forbidden
when neither is. All eleven `MutationSpec` kinds are admitted.

**Eligibility.** A `columns` entry matches against the **conflict-eligible** columns of
each resolved table: the records/membership members of the `mutate_cells` name class (§
mutate_cells vocabulary and eligibility) — records `prop__*` that is not a reference,
`presentation_id`, membership `elem__*`, reference columns excluded — narrowed by the mutation kind's type gate (and,
for `out_of_domain`, its `enum_domains` gate). `history.value` is deliberately not
conflict-eligible: a resolved `history` table contributes zero row units (the zero-match
rule, § Column entries: exact names and patterns), and a history-only target fails at
`ConflictMutableColumns`.

**Effect.** Each selected row is copied once; every matched cell of the copy is
transformed by the mutation kind's shipped transform semantics (§ What mutate_cells
does) — the same donor-pool rule for `resample` (excluding the source cell's value,
operation-start state), the same no-mutation conditions, the same NULL-invariance, the
same apply-time sentinel-representability cast. A copy whose matched cells are all
no-mutation degenerates to an exact copy and is still injected — the jitter
vanishing-delta precedent above — with its impact recomputed from actual divergence.

**Impact.** One `DefectRecord` per copy — class `conflicting_duplicate_row`, a
post-corruption row locator, and one `RowAddedAct` naming the transformed columns. The
oracles resolve it (§ The impact model): the copy is in the read set of every cross-row
subject (C9 on a pinned id, C17 on a referenced row, C19 on a numbered origin group, the
uniqueness and density rules), and its transformed cells count for the row-local ones — C6
when a transformed tracked round-trippable value no longer round-trips, C16 when a
transformed enum-domained value leaves its options, C18 when a transformed lifecycle value
breaks its rule.

### `delete_rows`

The selection unit is one row; the population is the pooled row population of the
resolved tables (§ The pooled population and unit enumeration) — identical to
`duplicate_rows` exact mode. Every resolved table must be records- or
membership-category (`NonHistoryTarget`, § Validation Rules): `history` row removal is
`drop_events`' alone. `target.columns` is forbidden (`DeleteRows.no_columns`) — a row
removal touches no specific column.

Every drawn row is removed from its working table, all removals within one operation
applying as a single simultaneous set (multiset semantics: two byte-identical drawn rows
remove two copies, ties interchangeable). Each removed `records__<K>` row also records
its `record_id` and keys in the working state's kind-K tombstones
(`CorruptState.deleted_records`: per id, the least `record_index` and the least non-NULL
`presentation_id` over the removed copies) — read by `insert_rows`' id universe (§
`insert_rows`), by the dangle mint's absence domain, and, after the run's last operation,
by the run's orphan keys: a tombstoned id that names no surviving row is recorded as an
orphan (§ Orphan keys). A membership removal records
nothing, since no entity id is removed.

**The wake.** Each removal is one `RowRemovedAct`; the oracles evaluate it on the state
*after* the operation's own removals apply, so same-operation removals compose correctly:

| Deleted row | Declares |
|---|---|
| a `records__<K>` row, `record_id` R | C6 when R's last row is gone and a series `(K, R, p)` with a non-empty C6 view survives (an orphaned series is unresolved, which C6 fails); C10 when a surviving membership row's member pair names R; C17 when a surviving reference names R (a records reference or member pair, or, for a deleted `engine__queue`, every capacity owner's `prop__capacity__queue` and every waiter's non-NULL `elem__eligible` it governs); C18 when R owns roles rows or is the subject of an `engine__decision` or `engine__waiter` row; C23 for a gap in `record_index` (unless the row held the highest index); C10 when R owns membership rows; else `none` |
| a membership row | C20 when a later `join_index` of the same owner survives (a gap in the join order); else `none` — removing the owner's highest-index row leaves a legal history: the member simply never joined |

**A deletion never declares C9.** The contract's C9 holds a pinned id to *at most* one row,
created at or before `slice_at`; a listed id may have no row. Only a second row breaks it,
which is `duplicate_rows`' defect. Deleting one of two copies of a pinned row heals that
duplicate: the earlier `C9` stands as a sound over-declaration.

### `insert_rows`

The selection unit is one donor row; the population is the pooled row population of the
resolved tables — every resolved table must be records-category
(`RecordsCategoryTarget`, § Validation Rules). `amount` sizes the phantom volume against
the donor population: `rate: r` → `floor(r · N)` phantoms, `count: k` → `min(k, N)`; the
draw is without replacement, so one operation injects at most N phantoms (repeat the
operation for more). N = 0 (an empty donor population) is the data-dependent no-op: a
phantom cannot be fabricated from nothing, by design — every payload value must trace to
a stored value. `placement` weights the donor draw.

**Phantom assembly.** Each drawn donor yields exactly one phantom row in the donor's own
table — a verbatim clone (`fork_path`, `origin`, `origin_number`, lifecycle, payload,
`presentation_id` included) except:

- **`record_id`** — a fresh id derived from the donor's id: candidate ids are each
  adjacent-character exchange of the donor id, positions scanned in seeded rotation,
  falling back, when every exchange is taken, to the donor id with its final character
  (or `"0"` when the donor id is empty) appended repeatedly; the first candidate absent
  from the kind's id universe wins (termination: the universe is finite). The id is
  deliberately plausible — a transposed real id, not a sentinel — because a phantom's
  teaching value is looking real.
- **`record_index`** — a fresh ordinal: the next integer above the table's high-water
  mark that no orphan of K holds, this run's or an earlier one's, in assignment order
  (ascending selected-unit order, matching the id-assignment discipline). The high-water
  mark is engine state per `records__<K>` working table — initialized to the table's
  maximum `record_index` when the working set loads, advanced to each minted index, never
  lowered — so a fresh ordinal is strictly above every ordinal that has *ever* been a row
  of the working table, not merely above the current maximum, which an earlier
  `delete_rows` may have lowered, and it skips an orphan's index rather than starting past
  the greatest one: one slipped key of 119,999 does not push every later phantom past it. Deletion gaps are never reused, suffix gaps included: `max` over the
  current working table alone would re-mint an ordinal whose row a deletion
  removed, and a stale inbound `ref_index__` cell dangling toward that ordinal
  would silently re-resolve to the phantom — an undeclared mispoint-shaped pair
  state pair atomicity forbids. No tombstoned identity is resurrected. The fresh
  index is part of the phantom's one declared defect, as the fresh id is; the
  donor's `ref_index__` cells are cloned verbatim (§ Reference edges: one edge,
  two or three encodings).
- **Resampled payload (optional).** When `target.columns` is present, each matched
  eligible cell of the phantom (a records `prop__*` that is not a reference, or
  `presentation_id`) is replaced by an intra-column resample — the `mutate_cells`
  `resample` donor-pool contract verbatim (§ mutate_cells vocabulary and eligibility):
  operation-start state, distinct non-NULL values of the column narrowed to the sole
  `fork_path`, excluding the donor cell's current value, DuckDB total order. An empty
  pool leaves the cloned value (the no-mutation stance); a NULL cloned cell stays NULL. A
  resolved table matching zero of its insert-eligible columns still contributes its whole
  donor population, as pure clones with zero resample draws — unlike near mode's
  zero-match exclusion, a phantom needs no payload divergence: the fresh `record_id` is
  the defect on its own.

**The id universe of kind K** — the absence domain a phantom id must avoid — is the
union, over the working state at the operation's start, of: the working `records__<K>`
`record_id` values; `history.record_id` values on rows with `kind = K`; every non-NULL
`member__<f>__id` whose partner kind cell is K, in every working membership table; every
non-NULL cell of every records `prop__` column whose `references` target is K; the
sidecar's pinned ids for K; the working state's kind-K tombstones
(`CorruptState.deleted_records` — every id an earlier `delete_rows` removed from
`records__<K>`; § `delete_rows`); every id an earlier corrupt run recorded as an orphan of
K (the source's `Sidecar.orphan_keys`, § Orphan keys); every orphan of K this run made; and
the ids already assigned to earlier phantoms of the same operation. This buys **phantom isolation** (§ Invariants): no history series, no
inbound reference, no pin — and, because referencing cells and tombstones are in the
universe, no accidental healing of an earlier `dangle_reference` sentinel and no
resurrection of an id an earlier `delete_rows` removed.

**Defect declaration.** One `DefectRecord` per phantom — class `phantom_row`, a `RowRef`
locator carrying the phantom's post-corruption coordinate (`fork_path`, the fresh
`record_id`), one `RowAddedAct` whose transformed columns are the fresh `record_id` and
`record_index` and any resampled cells. The oracles find:

| Phantom | Declares |
|---|---|
| on a kind with a `history_tracked` round-trippable property | C13 — the phantom carries no `history`, so it lacks its genesis row |
| cloned from a `generated`, `arrives` or `made_by` donor on a type table | C19 — it shares its donor's `(origin, origin_number)` group, claiming the same cause as a real row |
| whose fresh `record_index` outranks a later-created record | C23 |
| on a kind with a `presentation_id`, keeping its donor's key | C25; a phantom with a resampled unused key does not declare it |
| of a listed donor, or on an engine kind, on a kind with no tracked property | `none`: a ghost that passes every check |

The phantom keeps its donor's `origin` and `origin_number` because every alternative
invents a value — a fresh cause number would be a second invented value beside the phantom
`record_id`, and `listed` with NULL also fails C19 where the type has no listed entry. The
lesson is real: a ghost row that claims the same cause as a real one is detectable by its
cause key. Every *other* code is excluded by phantom isolation rather than asserted
per-defect: no series to break (C6 skips), no pin (C9), no inbound reference (C10, C17),
and clone-or-resample payload comes from the working state, so a phantom fails no
row-local check its donor's values did not already fail (C16 included — an inherited
out-of-domain value is the originating defect's declaration; § Invariants). The detection
signature is the anti-join — a records row with no history trail — exactly the C13 genesis
gap.

### What freeze_series, drop_events, and shift_sim_time do

**`freeze_series`.** For each selected series, a **cut** `c` — the kept-prefix length
over its timeline of length N — is fixed: `cut: after_first` sets `c = 1` (only the
first timeline row is kept); `cut: random` draws `c` uniformly from `[1, N−1]`. Every
timeline row past the first `c` is removed, including rows past `slice_at`. The kept
prefix ends at the frozen value; the records snapshot is untouched, so when the
suppressed tail contained the anchor, the round-trip breaks (§ The C6 oracle and
the anchor-participant rule). One defect per removed row: `class: frozen_series_event`, row locator,
the removed row's source coordinate.

**`drop_events`.** Each selected event row is removed. One defect per removed row:
`class: dropped_event`, row locator, source coordinate.

**`shift_sim_time`.** Rewrites `sim_time` cells; all rewrites in one operation resolve
against the state the operation began with and apply as a single simultaneous set (the
same atomic set-semantics stance as `schema_drift`'s maps).

- `shift.kind: offset` — each selected event's delta is drawn from `distribution` (ns
  units) and rounded round-half-to-even to `BIGINT`; the event's `sim_time` becomes
  `sim_time + delta`. A sum outside `BIGINT` range fails loudly at apply time in the
  shared Arrow/DuckDB integer domain — the same failure domain as the shipped `BIGINT`
  jitter store, never a silent wrap. A delta may round to zero — the row is then
  unchanged: no defect is emitted and the unit is not counted (the no-mutation rule,
  below); the delta draw is still consumed, so RNG consumption stays a fixed function of
  the selected-unit count. A shifted tick may land anywhere: past `slice_at`
  (future/skew — the event leaves the C6 view), negative, or coinciding with another
  tick of the same series (an incidental collision — C6 stays deterministic through its
  `value DESC` tie-break). One defect per mutated event: `class: shifted_event_time`, row
  locator, **post-corruption** coordinate.
- `shift.kind: collide` — the selected event's `sim_time` becomes its predecessor tick:
  two changes now share one tick. One defect per performed collide: `class: tick_collision`,
  row locator, post-corruption coordinate (which names the colliding group — the
  shipped coarse-localization stance for identity-coincident rows). A collision is
  visible in every event and version output as one event or version per tied state
  ([`defect-visibility.md`](defect-visibility.md) § The four rules). Every collide
  resolves its predecessor against the operation's starting timeline, so a **chained
  collide** — one whose predecessor tick this operation already emptied (every row there
  moved; a tick an earlier operation tied keeps its unmoved rows) — is skipped: it would
  land alone on the vacated tick, and a declared `tick_collision` would name a tick
  holding one row. Selected units resolve in ascending selected-unit order,
  which within a series is ascending `sim_time`, so a chain is always met at its later
  event; of three chained events the middle one is skipped and the last collides onto it.
  Every declared `tick_collision` therefore names a tick holding two or more rows.
- `shift.kind: swap` — the selected event and its **partner** — the first row in
  canonical content order at the predecessor tick — exchange `sim_time` values,
  scrambling the value timeline while preserving the series' tick set. The partner is
  resolved from the series' timeline, never from the narrowed population, so a swap may
  rewrite a partner row `target.where` excluded (the same whole-timeline stance as a
  freeze). Two defects per performed swap, one per moved row: `class: reordered_event`,
  row locators, post-corruption coordinates; because `RowRef` identity carries `sim_time`
  but not `value`, the two post-swap coordinates coincide with the pre-swap coordinate
  set — the manifest names the reordered tick pair, not which value moved where, a
  deliberate coarse localization (the shipped identity-coincident stance). Two swaps
  change nothing and fall to the no-mutation rule: an **equal-value swap** (the two rows
  differ only in `sim_time`, so exchanging their ticks yields the byte-identical table
  multiset) and a **chained swap** (the selected row or its partner was already rewritten
  by this operation — chained pairs are skipped in ascending selected-unit order, since
  whether two selected units chain is decided by data and the draw, not by the config).

`units_affected` counts **selected units** whose stored rows actually changed — the same
unit `amount` pooled over: `freeze_series` counts selected series (every selected series
removes at least one row, since `c ≤ N−1`, so this equals the drawn series count);
`drop_events` counts removed event rows; `shift_sim_time` counts selected events,
excluding zero-delta offsets, equal-value swaps, and skipped chained swaps and collides — a
performed swap counts its one selected unit though it rewrites two rows.

The family-wide **no-mutation rule**: a selected unit that changes nothing — a
zero-rounded offset delta, an equal-value swap, a skipped chained swap or collide — emits no defect
and is not counted, the shipped unchanged-unit stance (nulling an already-NULL cell, §
What each operation breaks, and the impact it declares). The RNG cost is still paid
(draws precede the gate), so emission-gating costs no determinism.

`units_affected` keeps one meaning across every operation — selected units that actually
changed stored state — but its equality with `len(defects)` is not universal: `drop_events`
and `shift_sim_time`'s `offset` mode keep the equality, while a freeze counts one series
unit while emitting one defect per removed row, and a swap counts one unit while emitting
two records. The unit remains what `amount` pooled over, within the same manifest schema
(§ Location and schema ownership of the manifest).

### The C6 oracle and the anchor-participant rule

A family-C defect can declare `C6`, `C11`, `C13`, `C21` (a row past `slice_at`), `C22` (a tie,
two equal neighbours, a NULL moved off its series' first row), `C26` (a state or run row
moved before a hold's or wait's end), `none`, or nothing else: no pin
target changes for C9; no membership row or reference changes for C7, C10 or C17; the
records data are untouched for C16. C11's *forward* clause quantifies over the distinct
`(kind, property)` pairs in `history`, and removing rows or rewriting `sim_time` never adds
a pair, so the forward clause cannot start failing. Its **converse** clause can: a draw
that removes a `(kind, property)` pair's every row — `drop_events` is the operation that
can — leaves zero `history` rows for a flagged column of a kind whose `records__<kind>`
still has rows, and every dropped row of that pair declares `C11` and `C13` (zero rows
means no genesis row).

**Round-trip evaluation** (`c6_failures`) for a series, on the working state after the
calling operation, mirrors `_check_c6` gate-for-gate against the current working schema
(`WorkingTable.spec`, so an earlier `schema_drift` on the records side is honored):

| Condition (evaluated in order) | Series outcome |
|---|---|
| C6 view empty (no timeline row with `sim_time ≤ slice_at`) | not evaluated → cannot fail |
| `records__<kind>` absent from the working set | skipped → cannot fail |
| `prop__<property>` absent from that working table's schema | skipped → cannot fail |
| that column's current type not round-trippable | skipped → cannot fail |
| no records row at `(fork_path, record_id)` | fails |
| anchor's `value` and records cell both NULL (a never-supplied or an emptied property) | passes |
| one of anchor's `value` and records cell NULL | fails |
| anchor's `value` ≠ `to_csv_text(records cell)` (the same codec C6 uses) | fails |
| anchor's `value` == the encoded cell | passes |

**The anchor-participant rule.** A `history` act declares `C6` iff both hold: (1) its
series' round-trip fails on the post-operation state (table above); (2) its row is an
**anchor participant** — it was the series' anchor in the state the operation began with,
or it is the series' anchor after the operation (a removed row can only satisfy the first
disjunct; for a `swap`, each of the two records tests its own row). `C13` joins when the act
leaves the record without its genesis row (`c13_genesis_failures` on the post-operation
state: `history` no longer carries a row at the record's own `created_sim_time`). An
`offset` can move the genesis tick off `created_sim_time` and a drop can remove it; `collide`
and `swap` pre-filter to rows with a strict predecessor and `freeze` always keeps the
earliest tick, so neither ever touches the genesis row. Anchor participation is decided by
content, never by position: a row is the anchor in a given state iff its `(sim_time, value)`
pair equals that state's anchor pair — with byte-identical duplicates every copy carrying
the pair participates. A `mutate_cells` rewrite of `history.value` is a removal plus an
insertion, so both disjuncts apply to it: it can break the round-trip by being, becoming, or
ceasing to be the anchor (only the `value DESC` tie-break can move ranking — `sim_time` is
never touched). A records-side act (a written `prop__` cell, a removed or added records row,
a column act on the column) participates in its series directly.

| Scenario | Declared impact |
|---|---|
| Freeze whose suppressed tail contains the anchor, exposed older value differs | the suppressed ex-anchor row declares `C6`; the rest of the tail declares `none` |
| Freeze cut entirely below the anchor (anchor kept) | `none` only |
| Drop of a mid-series event | `none` (a lost CDC message), or `C22` when it brings two equal values together |
| Drop of the anchor, exposed value differs | `C6` |
| Drop of the anchor, exposed value's codec text equal | `none` (actual divergence decides) |
| Drop or shift-out of a series' entire C6 view | no C6: the series leaves C6's iteration and the records cell is an orphaned snapshot value; a drop that empties the whole `(kind, property)` pair declares `[C11, C13]` |
| Drop of the genesis tick (the row at the record's `created_sim_time`) | `[C13]`, or `[C6, C13]` when that tick was also the anchor |
| Offset shifting the genesis tick off `created_sim_time` | `[C13]`, or `[C6, C13]` when the genesis tick was also the anchor |
| Offset shifting a non-anchor event above the anchor (new anchor, value differs) | `C6` |
| Offset shifting the anchor past `slice_at` (older value exposed, differs) | `C6`, `C21` |
| Offset of a non-anchor event past `slice_at` | `C21` |
| Zero-rounded offset delta (the row is unchanged) | no defect emitted; the unit is not counted (the no-mutation rule) |
| Collide of a non-anchor event onto a lower tick | `C22` (the canonical tick collision) |
| Collide of the anchor onto its predecessor tick | `C22`; the collided pair resolves through C6's `value DESC` tie-break, so `C6` joins iff the resolved value diverges |
| Swap not involving the anchor | `none` per moved row, or `C22` when neighbours become equal |
| Swap involving the anchor, round-trip fails | each moved row that was or becomes the anchor declares `C6`; swapping the anchor's own tick hands it to the partner, which typically becomes the new anchor — then both records declare `C6`, a joint, sound declaration |
| Equal-value swap (byte-identical multiset) | no defects emitted; the unit is not counted (the no-mutation rule) |
| Series already failing C6 from an earlier operation, this operation touches no anchor | no `C6` here — the earlier record already carries it |
| `mutate_cells` on a post-`slice_at` `history.value` row | no C6 — the row is outside the C6 view, so it cannot be the anchor |
| A resample that draws back the value a prior operation corrupted away | no C6 — the prior defect's `C6` becomes a sound over-declaration |

**Soundness.** If one operation flips a series from passing to failing, some touched row
is an anchor participant: an untouched row cannot outrank an untouched anchor, so either
the old anchor was removed or moved (touched, first disjunct) or a touched row became the
new anchor (second disjunct). An inherited failure is already declared by the operation
that caused it. A later operation may heal an earlier `C6` (dropping the very event an
earlier shift promoted to anchor) — the earlier label becomes a sound over-declaration. An
anchor participant in an already-failing series declares `C6` too — a joint, sound
over-declaration.

### What mutate_cells does

All mutations within one operation resolve against the state the operation began with
(stored values, donor pools) and apply as a single simultaneous set — the same atomic
set-semantics stance `schema_drift`'s maps and family-C's rewrites take. Selected units
are distinct cells, so no two mutations read each other's output.

| `mutation.kind` | Transform | No-mutation when |
|---|---|---|
| `sentinel` | replace the stored value with the author's `value`, rendered into the column's current type by the shared DuckDB cast | the cast result equals the stored value |
| `typo` | `VARCHAR`: exchange the two adjacent characters at a seeded position. `BIGINT`: exchange two adjacent decimal digits of the absolute value, sign preserved, stored back as `BIGINT` (a leading zero after the exchange simply parses to a smaller number) | fewer than two characters / digits; the exchange yields the original (equal neighbors); the exchanged digits do not fit the `BIGINT` domain (cannot-apply — never a loud failure; § Rationale) |
| `case` | apply the author's `form` — `upper`, `lower`, `title`, or `swap` — to the whole string | the transform is identity for the stored value |
| `whitespace` | insert exactly one space character at the author's `where` end (`leading` or `trailing`) | never (any present string changes) |
| `truncate` | keep the first `max_length` characters | length ≤ `max_length` |
| `precision_drop` | round to `digits` decimal places (round-half-to-even), stored back as `DOUBLE` | the value is already equal at that precision |
| `scale` | multiply by `factor`; `DOUBLE` stores the product as-is, `BIGINT` stores round-half-to-even of the product (an out-of-range product fails loudly in the shared Arrow/DuckDB integer domain — the jitter-store precedent, never a silent wrap) | the product equals the stored value (e.g. zero × anything) |
| `mojibake` | re-decode the value's UTF-8 bytes as latin-1 (`café` → `cafÃ©`); total, since latin-1 decodes every byte | the value is pure ASCII (identity) |
| `format_dirt` | when the value is an optional-minus all-digit string of at least four digits, insert comma thousands separators (`12345` → `12,345`) | the value does not match that shape |
| `resample` | replace with the value at the seeded index into the donor pool | the donor pool is empty (no distinct other non-NULL value exists) |
| `out_of_domain` | generate candidates — each adjacent-character exchange of the stored value, positions scanned in seeded rotation, then, as a total fallback, the value with its final character appended repeatedly — and take the first candidate that is neither in the declared domain nor equal to the original (the fallback terminates because the domain is finite) | the stored value is empty (nothing to mutate) |

The consumer-realization caveat: `mojibake`, `format_dirt`, and `truncate` inject values at
the base layer; their teaching payoff (encoding awareness, parsing failures, width errors)
materializes when the corrupted emit is exported downstream. The base layer stores them as
ordinary strings.

Each kind names its own `defect_class`, one per kind, an open-vocabulary addition (no
manifest schema or `DEFECT_MANIFEST_VERSION` change): `sentinel_value`, `typo_value`,
`case_drift`, `whitespace_pad`, `truncated_value`, `precision_drop`, `scaled_value`,
`mojibake_value`, `format_dirt`, `resampled_value`, `out_of_domain_value`. Every locator is
a `cell` locator with the shipped `RowRef` composition (§ Locators, `RowRef`, and
`impact`); for `history.value` mutations `RowRef` carries cols 1–5 (`value` excluded), so
the coordinate never embeds the corrupted value itself, and it is unchanged by the
mutation anyway since `sim_time` is not touched. `units_affected == len(defects)` holds
for `mutate_cells` — one mutated cell, one defect, the same strict 1:1 the
pre-family-C operations keep.

### mutate_cells' impact

`mutate_cells` writes cells, so its defects are `CellAct`s the oracles read like any other:
`C6` through the anchor-participant rule on `history.value` and through the round-trip on a
records `prop__<p>` cell; `C16` when the post-mutation value of an enum-domained records
`prop__<p>` is a non-NULL string outside its declared options; `C17` when the cell is an
`ids_of_kind_in` element or the column such an element is governed by; `C18` when the cell
is one C18 reads (a lifecycle state or run, a `state__<L>` `history.value`, a roles
`elem__run`, `elem__lifecycle` or `elem__role_name`); `C22` when a `history.value` rewrite
makes two neighbours equal; `C24` past a declared `min` / `max`; `C25` on a
`presentation_id`; `C21` and `C26` through an instant or a state, run or waiter `status`
series. C7 is unreachable (NULL-invariance, § Invariants), and
no reference column is a target (§ Reference edges). A reference property's `history` rows
are: a rewrite there that leaves the value naming no record records an orphan and its key on
the defect, whose class, locator and impact are those of any `history.value` mutation
(§ Orphan keys).

| Condition | Result |
|---|---|
| Mutating an untracked or non-round-trippable records `prop__` cell outside an enum domain | `none` — C6 skips or never sees the series (or `C24` past a declared `min` / `max`) |
| A mutation on a tracked enum-domained `prop__` cell | can declare `{C6, C16}` |
| `enum_domains` absent, or `(kind, p)` unregistered | no C16 — never an empty-registry over-declaration |
| Mutating a same-tick non-anchor `history.value` row to a value ranking above the anchor | the row becomes the post-state anchor → `C6` iff the round-trip now fails |
| Mutating the operation-start anchor to a value ranking below a same-tick sibling | the sibling becomes the post-state anchor → `C6` iff the round-trip now fails (the demotion break) |
| A `history.value` rewrite that makes two neighbours equal | `C22` |

Most mutations are invisible to `validate` (`none`) — the family's teaching point:
`defects.json` is the only ground truth for them.

### Locators, `RowRef`, and `impact`

A `Locator` pinpoints *where* a defect was injected, at one of three granularities —
`column`, `row`, or `cell` — no more, tracking exactly what the operations emit. Locator
granularities are a repo-owned coordinate scheme with no external anchor; the `impact`
vocabulary, by contrast, mirrors the contract's conformance checks.

A locator is a coordinate in the **base namespace** (table / column / row identity), not a
physical-row pointer. Its `table` is a table name of the source sidecar, verbatim: a kind
or a property may itself contain `__` (`records__engine__decision`,
`membership__bed__capacity__holders`), so a reader takes `record_kind` and `property` from
`base.json`'s entry for that name and never splits it. `build_defect_manifest` receives
the source's table registry and checks every locator against it (`KnownLocatorTable`); it
never parses a name. A locator names the entity's coordinate in the **corrupted** emit
wherever the entity still exists there — a nulled cell, a duplicate row, and a
renamed/retyped column all carry their post-corruption name. The sole exception is an
entity the corruption removed: a dropped column, a deleted row, or a removed `history`
row (`drop_events`, a `freeze_series` tail) has no corrupted-emit coordinate, so it is
named by its source coordinate. A `shift_sim_time`-rewritten row still exists, so it
carries its post-corruption (rewritten `sim_time`) coordinate like any other mutated row.

| Defect nature | `location.kind` | Carries `RowRef`? |
|---|---|---|
| Single cell nulled, mutated, or overwritten | `cell` | yes |
| A reference cell dangled, mistyped or mis-pointed | `cell` | yes |
| One whole row injected (a copy or a phantom) or removed | `row` | yes |
| A column dropped / renamed / retyped | `column` | no |
| A `history` event removed (`drop_events`, a `freeze_series` tail row) | `row` | yes (source coordinate) |
| A `history` event's `sim_time` rewritten (`shift_sim_time`) | `row` | yes (post-corruption coordinate) |

A `RowRef` carries the row's **structural identity** — the contract's row key, non-null
identity columns — as ordered `(column_name, codec_text)` pairs, tagged by the table's
sidecar category (`RowRefCategoryMatchesTable` reads it from the registry, never from a
name prefix), rendered with the same text codec C6 uses (`to_csv_text`). It excludes
mutable payload and element columns, so a locator never embeds the value a defect itself
may have corrupted.

| Category | `RowRef.keys` columns (in order) | Source |
|---|---|---|
| `records` | `fork_path`, `record_id` | the records row key |
| `history` (the `fixed` table) | `fork_path`, `kind`, `record_id`, `property`, `sim_time` | C4 cols 1–5 (`value` excluded) |
| `membership` | `fork_path`, `record_id`, `join_index` | the membership row key |

A membership locator is exact: `join_index` is identity no operation writes, so a locator
names one row, and `distort_intervals`' `left_before_join` keeps its row's operation-start
keys. Exact duplicates are the exception for every category: a `duplicate_rows` copy
repeats its source's `record_id` or `join_index` (that repeat is the defect), and a
byte-identical `history` tick is physically indistinguishable from its copies, so the
manifest labels the row-identity coordinate plus multiplicity, never a physical offset.

Each record names its `impact` (§ The impact vocabulary). `CheckCode` holds exactly the
nineteen checks an operation can break (C3, C6, C7, C9–C13, C16–C26), `Sentinel` the one
sentinel `none`, and `ImpactCode` their union — the type admits no code an operation cannot
declare. `impact` is resolved, never chosen by an operation (§ The impact model). It is a
**set**: `normalize_impact` sorts check codes by their number (`C6` < `C10` < `C17`),
de-duplicates them, and rejects an empty set and `none` mixed with a code, so two declarations naming the same checks render byte-identically,
which is what lets `impact` serve as the final canonical-order discriminator.

A record may also carry `orphan_key` (`DefectRecord.orphan_key`, an `OrphanKeyModel`,
inherited by `ManifestDefect`), the recorded keys of the id it orphans (§ Orphan keys). It is a
value the defect declares, not a coordinate: no locator, order key or `defect_id` reads it.

### `defects.json`: what a consumer reads

`defects.json` is at `defect_manifest_version` 5. Its JSON Schema is
[`defect_manifest.schema.json`](../../src/fabulexa_forge/corrupters/defect_manifest.schema.json);
this section is the contract a consumer (a grader, workshop's answer key, a student given
the key) reads it by.

| Field | Contract |
|---|---|
| `defect_manifest_version` | `5`. A version-4 manifest, or one carrying its second vocabulary, is refused ([`../migrations/defects-json-5.md`](../migrations/defects-json-5.md)) |
| `source` | the input sidecar's SHA-256 and its `base_format_version` |
| `config_fingerprint`, `code_version` | the run's provenance; equal to the values of the `forge_corruption` entry this run appended to the bundle's `base.json` (§ The marked bundle) |
| `defects[].class`, `rule`, `defect_id` | the defect's class (§ What each operation breaks), the config operation that requested it, its content-derived id |
| `defects[].location.table` | a table name of the source `base.json`, verbatim; read `record_kind` and `property` from that `base.json`'s entry, never by splitting the name |
| `defects[].location.row.keys` | records: `fork_path`, `record_id`; `history`: `fork_path`, `kind`, `record_id`, `property`, `sim_time`; membership: `fork_path`, `record_id`, `join_index` — each `[name, codec_text]` |
| `defects[].orphan_key` | the recorded keys of the id this defect orphans: `{kind, record_id, record_index[, presentation_id]}` (§ Orphan keys). Present on every defect that orphans an id whose kind has a records table: every `dangling_reference`, every `mistyped_reference`, `case_drift_reference` and `whitespace_pad_reference`, every records `deleted_row` whose `record_id` names no row of the kind after the run, and every `mutate_cells` defect that leaves a reference's history value naming no record of a kind its column can name. Absent on every other defect, a deleted duplicate copy whose sibling survives and every membership `deleted_row` included. It equals the bundle's `forge_corruption` `orphan_keys` element for the same `(kind, record_id)`, the run's own or, for a history value that lands on an id an earlier run orphaned, that run's; defects that orphan one id share it. `presentation_id` is a JSON integer under an integer `presentation_id` type, a string otherwise (verbatim for `VARCHAR`, DuckDB's `CAST(… AS VARCHAR)` text for another scalar type), and is omitted when the kind carries none or none was kept, minted or slipped |
| `defects[].impact` | a non-empty list of check codes sorted by number, or exactly `none`. Codes: `C3`, `C12` (structural, only from `schema_drift`); `C6`, `C7`, `C9`, `C10`, `C11`, `C13`, `C16` to `C26` (semantic) |
| `none` | `validate` passes this defect: the values are legal and wrong; only domain knowledge or the key catches it |
| `counts.by_class`, `counts.by_impact` | defect counts keyed by class and by each `impact` entry |
| order of `defects` | by table, locator kind (column < row < cell), `RowRef` keys, column, class, rule, then `impact` compared as a sequence — check codes by number, then `none` after every code |

An absent member is omitted, never written as `null`: `orphan_key` and its `presentation_id`
are the manifest's only optional members. `orphan_key` is no part of a defect's identity:
`defect_id`, canonical order and `counts` are computed without it. An orphan key is attached after the run's last operation from the
draft's `(kind, record_id)` pair, so an id deleted in one operation is checked against the
final working state. No field records a replaced value: the clean bundle has it at the
defect's locator. Where each orphan key shows in each export mode is
[`defect-visibility.md`](defect-visibility.md) § What `defects.json` promises a grader.

Two guarantees bind the file to the bundle: every check `validate` fails on the bundle is a
code some defect declares — `corrupt` writes no `defects.json` otherwise (§ The self-check
and the agreement harness) — and, absent cross-operation healing, every declared code fails.
One defect of each locator kind, and a tick collision:

```json
{"class": "dangling_reference", "defect_id": "…", "impact": ["C6", "C17"], "rule": "lose_the_beds_queue",
 "location": {"kind": "cell", "table": "records__bed", "column": "prop__capacity__queue",
              "row": {"category": "records", "keys": [["fork_path", "trunk"], ["record_id", "b001"]]}},
 "orphan_key": {"kind": "engine__queue", "record_id": "__dangling__0", "record_index": -1}}
{"class": "tick_collision", "defect_id": "…", "impact": ["C22"], "rule": "merged_ticks",
 "location": {"…": "…"}}
{"class": "deleted_row", "defect_id": "…", "impact": ["C20"], "rule": "drop_first_hold",
 "location": {"kind": "row", "table": "membership__team__capacity__holders",
              "row": {"category": "membership",
                      "keys": [["fork_path", "trunk"], ["record_id", "t002"], ["join_index", "0"]]}}}
{"class": "column_rename", "defect_id": "…", "impact": ["C11", "C12", "C13"], "rule": "units_renamed",
 "location": {"kind": "column", "table": "records__team", "column": "prop__unit_count"}}
```

A consumer gates on `defect_manifest_version` and reads `impact` for whether, and by which
check, `validate` catches the defect. What each version changed is in
[`../migrations/defects-json-5.md`](../migrations/defects-json-5.md) (5),
[`../migrations/typed-values-and-defects-json-4.md`](../migrations/typed-values-and-defects-json-4.md)
(4) and [`../migrations/corrupted-bundle-exports.md`](../migrations/corrupted-bundle-exports.md)
(3).

### The self-check and the agreement harness

**The runtime guarantee.** After the base-emit writer has written `run.duckdb` and
`base.json`, `corrupt_emit` opens the output through `open_emit`, runs `validate`, and
compares (`check_output_against_manifest`):

| Condition | Result |
|---|---|
| every failing check, structural or semantic, is a code some defect declares | `defects.json` is written; the run succeeds |
| a failing check no defect declares | `CorruptError` naming each undeclared code as a forge defect; `run.duckdb` and `base.json` stay in `out_dir` for inspection, `defects.json` is not written; the CLI exits 1 |

So the answer key never omits a check code `validate` fails. The comparison is by code, not
by subject: `validate` reports failing checks, and names subjects only in free-text
messages, so a failing subject whose code another defect declares is not caught here. The
per-subject guarantee rests on the soundness argument (§ The impact model) and on the
differential tests below. The cost is one `validate` over the output (1.6 s and 0.55 GB on
a corrupted security-logs emit).

**The precondition.** `corrupt_emit` runs `conformance.validate` on the source emit first and
raises `CorruptValidationError` naming the failing check ids when any of C1–C13, C15–C26
fails, before any table is materialized or written: a source must be conformant, which is
what `corrupt` always required, and every check the contract defines holds it to that. A
corrupted bundle that fails a check therefore cannot be corrupted again — one duplicate, one
deleted record or one tied event is enough to refuse it; defects chain as operations in one
config.

**The reverse direction** — every declared code fails in `validate` — holds absent
cross-operation healing (a later null completing an all-NULL C7 pair an earlier defect
half-broke; a mis-point healing a dangle; a delete removing a duplicate's twin). Where a
heal occurs the earlier label is a sound over-declaration, not a containment break.

**The tests** ([`tests/corrupters/test_agreement.py`](../../tests/corrupters/test_agreement.py),
[`tests/corrupters/impact/`](../../tests/corrupters/impact/)):

| Comparison | Requirement |
|---|---|
| a structural check other than C3 and C12 failing | never, on any test config |
| `validate`'s whole failing set ⊆ declared codes | every test config |
| failing set = declared codes | every curated recipe, and every agreement case built without healing |
| each oracle finds a failing subject exactly when `validate` fails its check | each conformance-spanning-fixture variant that fails that check, and the passing fixture; the sixteen variants that fail only through `base.json` or a registry, which no act can reach, are excluded by name |
| each defect's codes among C21–C24 and C26 are exactly the checks it breaks, subject by subject | a test-side checker written independently of the corrupter's oracles ([`tests/corrupters/_contract_checker.py`](../../tests/corrupters/_contract_checker.py)), on every one-operation golden case and on one-operation runs built over the run-interval fixture ([`tests/corrupters/test_declared_codes.py`](../../tests/corrupters/test_declared_codes.py)) |

### Determinism, canonical ordering, and the config fingerprint

The whole run is a pure function of `(source sidecar identity, corrupter config, code
version)`. No wall-clock time appears anywhere in any output artifact. `run.duckdb` is
written in canonical content order (deterministic logical row order; its *binary*
byte-identity inherits the base format's own binary-determinism caveat — `reader.md` §
Determinism). `base.json` and `defects.json` are byte-identical across runs.

`defects.json`'s three provenance fields are the reproducibility key: `source` binds the
input sidecar's SHA-256 (the existing sidecar-fingerprint convention) plus its
`base_format_version`; `config_fingerprint` is the SHA-256 of the canonicalized corrupter
config; `code_version` is the package version string. The input `run.duckdb` is not
hashed — base DuckDB byte-determinism is not contractually guaranteed, so a data hash
would be an unstable binding; data identity is implied by the determinism relation, not
fingerprinted.

`config_fingerprint` binds the **validated `CorruptConfig`**, not the YAML text, via
`fingerprint_config`: `config.model_dump(mode="json")` with all fields included (no
`exclude_*`) → `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=True)` →
SHA-256 hex digest. Binding the parsed model rather than the file means reformatting the
YAML — whitespace, comments, quoting, key order — never changes the fingerprint, because
it never changes the output. `seed`, operation order, and every `target.columns` /
`drop` list order are output-significant and bound; unordered maps (`target.where`,
`rename_to`, `retype_to`) are bound by content with keys sorted, since a `schema_drift`'s
maps resolve simultaneously against the pre-operation schema (§ What each operation
breaks, and the impact it declares) and so carry no order-dependent meaning to lose. An explicit `name` equal to the
runtime `"{kind}#{index}"` fallback fingerprints differently from an absent `name` — a
deliberately conservative binding, finer than output-equivalence, never coarser.

**Canonical order** for `defects`: the total order `(table, locator-kind rank [column <
row < cell], RowRef.keys tuple, column-or-empty, class, rule, impact)`, where `impact`
compares as a sequence — check codes by number, then `none` after every code. Including `impact` makes the key discriminating
for every pair of *distinct* records; the only records that can still tie are
byte-identical before id assignment (the legitimate exact-duplicate-atom case), ordered
among themselves by ascending occurrence ordinal. The serializer writes JSON with sorted
object keys, fixed separators, and a trailing newline.

### The occurrence ordinal, `defect_id`, and the `rule` label

Records sharing `(class, rule, locator)` are distinguished by a 0-based **occurrence
ordinal** — their index within that group in canonical order (impact-inclusive, so the
assignment is deterministic even for a group whose members differ only in `impact`).
`defect_id` is a deterministic, content-derived function of `(class, rule,
canonical-locator-serialization, ordinal)`; it omits `impact`, so the ordinal is what
keeps ids distinct across records sharing `(class, rule, locator)`. It is stable across
re-runs and collision-free within one manifest by construction.

`DefectRecord.rule` is the label of the config operation that requested the injection —
its `name`, or, when absent, the engine's stable fallback `"{kind}#{index}"` (the
operation's 0-based position). `rule` is a grouping key, not an id; it need not be unique
across operations.

### The base-emit writer

`write_base_emit` serializes the final `CorruptState` to `out_dir`. `run.duckdb`: every
working table is written from its Arrow table (untouched tables verbatim, corrupted
tables as the operation output) into a **fresh output DuckDB**, opened through the
reader's `configured_connection` — the read-only source is never touched — in source table order, each table's columns in working-schema order
(source order minus any dropped columns), each table's rows in canonical content order.
`base.json`: the `tables` array is rebuilt **from the written catalog** — each table's
`rows` is the written row count and each column's `{name, type}` is read back from what
was written (this holds whether an operation grows a table, as `duplicate_rows` does, or
shrinks one, as `drop_events` and a `freeze_series` tail do — `rows` is simply the count
actually written), while every other attribute is rendered from the reader's descriptors
— the (drift-updated) `WorkingTable.spec` `TableSpec` / `ColumnSpec`, joined to the
written catalog by post-drift name, never re-looked-up from the source sidecar by name.
The table entry renders `category`, `record_kind`, `property`, `description`,
`engine_owned` and `engine_written`; each column entry renders `references`,
`history_tracked`, `temporal_class`, the documentation and value-declaration attributes
(`description`, `unit`, `time`, `min`, `max`, `immutable`, `required`, `extra_data`),
`engine_written`, `references_kinds` (in its sorted order), `references_kind_column` and
`ids_of_kind_in`. A `None` member renders no key — never a `null`. A column `schema_drift`
renames or retypes carries every one of these attributes on its relabeled spec, exactly as
its others, and a dropped column drops them all. A retyped column keeps its documentation —
the meaning claim outlives the type, which is realistic drift. The sidecar's top level is
copied verbatim from the source `Sidecar.raw` except three members: `base_format_version`,
`branches`, `runtime`, the `types` / `lifecycles` / `engine_kinds` registries,
`enum_domains`, `pinned_ids`, `presentation_keys` and the scenario prose (`scenario_name`,
`scenario_description`) pass through, while `tables` is rebuilt as above, `row_census` is
recomputed, and `forge_corruption` is written.

- **`row_census` describes the written rows.** The contract asks a tool that rewrites rows
  to recompute the census rather than inherit its input's. When the source carries a
  census for its branch, the writer counts it from the `run.duckdb` it just wrote, by the
  contract's derivation: `table_rows` from each written table's row count (equal to
  `tables[].rows`), and `history_series` from the written `history`'s rows and distinct
  `record_id`s per `(kind, property)` — a series the corruption emptied is absent — with
  keys sorted at every level. A source with no census gives an output with none: a census
  is optional, and the writer computes only what its input had.
- **`forge_corruption` names the runs that made the bundle.** One entry per corrupt run,
  oldest first, each `{"code_version", "config_fingerprint", "orphan_keys"}`: the first two
  equal to that run's `defects.json` values, `orphan_keys` the ids the run orphaned with
  their keys, sorted by `(kind, record_id)`, one object per distinct pair, an empty
  list when the run orphans nothing (§ Orphan keys). The
  engine reads the source's marks through the reader (`Sidecar.forge_corruption`) before
  any work, so a malformed source member — an ill-formed or conflicting `orphan_keys`
  included — refuses the run before `out_dir` is created, and passes the writer the
  source's marks followed by this run's; the writer never copies the member itself
  (§ The marked bundle). An earlier entry is written exactly as the source carried it: its
  `orphan_keys` kept, an empty list kept, an absent member left absent.
- **Every column is written in its working declared type**, the source's or what a
  `schema_drift` retyped it to, types Arrow cannot hold included
  ([`declared-types.md`](declared-types.md) § Carriage).

**The writer round-trips every sidecar attribute the reader models** — a declared
attribute is carried verbatim, an absent attribute stays absent. Identity columns
(`fork_path`, `record_id`, `record_index`, `origin`, `origin_number`, `ref_kind__<name>`,
`ref_index__<name>`, `join_index`) therefore regenerate with no `references` annotation, no temporal
pair, and no documentation (structural columns carry no sidecar documentation by
contract), and with exactly the `engine_written` the source declared (a parent link's
`ref_index__<name>` keeps its `parent_link`) — a stated, test-guarded invariant. The documentation carriage is what keeps a corrupted emit's data
dictionary intact for every corrupt→export composition — the documentation channel reads
the regenerated sidecar like any other emit's
([`documentation-channel.md`](documentation-channel.md)). Both halves are
load-bearing. A stripped `temporal_class` would emit a sidecar claiming conformance
while violating C13's structural clauses *by construction and undeclared* — and would produce a
tape forge's own class-consulting surfaces could not read. And absence is the only
representable form of "no class": the vendored schema types the attribute and
enum-constrains its value, so an emitted `temporal_class: null` on a structural column
fails C1 — representable only by omission.

Because the sidecar is regenerated from the catalog the writer just wrote, **C2 holds by
construction**; because fixed/identity/lifecycle columns are never operation targets,
**C4/C5 hold**; because `branches` is copied and no operation writes `fork_path`, **C8
holds**, a bundle with no row included. Because the registries are
fixed for the run and no corrupter adds, removes or renames a kind or a table, **C1 holds**
(it needs `engine_owned` on every records and membership entry, which the table entry
renders from its spec), and **C3 and C12 hold unless a `schema_drift` column act breaks
them**, which the defect declares (§ Structural breaks). Because attributes ride the spec
as a unit, **C13's structural clauses hold** — a corrupter may break C13's *semantic*
clause (a dropped genesis row) or C11's converse (an emptied series), which is a corrupter
doing its declared job, never the pairing or the enum. The writer runs no conformance check
itself — the engine's self-check does, after it (§ The self-check and the agreement
harness). A failure opening or writing the output DuckDB raises `ExportRuntimeError` ("failed
to open DuckDB database at <path>: …", the writer failure domain), except an out-of-memory
failure, which raises the reader's `RunDatabaseError` naming the memory limit.

### The marked bundle

A bundle `corrupt` wrote is **marked**: its `base.json` carries a non-empty top-level
`forge_corruption` list (§ The base-emit writer). The marker names no defect, table or
column — it says only that a corrupt run produced the bundle, and which (its fingerprint
matches the answer key's). The contract makes it legal: the sidecar's top level is open,
and a reader meeting an unknown top-level member may warn but must not fail, so composite's
checker and every contract reader accept the bundle. Its name carries forge's prefix so a
future contract field cannot collide with it. The reader exposes it as
`Sidecar.forge_corruption` ([`reader.md`](reader.md)); `validate` never reads it, so a
marked bundle's verdict is its data's. No exporter writes the member into its output. The
exports read its `orphan_keys` (through `Sidecar.orphan_keys`) to render an orphaned
reference as the key the corrupter kept ([`key-election.md`](key-election.md)); every
declared defect is visible in each export mode, within the scope the mode exports
([`defect-visibility.md`](defect-visibility.md)).

**A corrupted bundle exports as well as it can, warts and all.** On a marked bundle, a
column an export or stream config names that the bundle's table lacks — dropped or renamed
by a `schema_drift`, author or engine-written, or simply misspelt — does not raise. The mode
resolves the name as absent and emits one `column-absent-from-corrupted-bundle` notice per
`(bundle table, column, config site)` ([`notices.md`](notices.md)): an output column list
omits the column, a row predicate matches no row, a change scope contributes no update, a
per-column map entry is dropped, a derived column is omitted, and an output that cannot be
built without the column is omitted together with every foreign key into it. Each mode doc
states its sites, results and strict sites: [`dimensional.md`](dimensional.md),
[`source.md`](source.md), [`streaming.md`](streaming.md), [`base.md`](base.md);
[`incremental.md`](incremental.md) inherits its mode's rule, so a drip of a marked bundle
equals its one-shot export, notices included. The playback seam applies it too: shaped
playback and the stream head through their modes' shared code, and tier 1 at its own
`properties` and `fields` sites ([`playback.md`](playback.md) § Over a marked bundle).
On an unmarked bundle every such name raises
the error it always raises.

The rule's edges, common to every mode:

- A retyped column is present, so the rule does not apply: every mode reads its sidecar
  type, and a site whose type rule refuses the new type raises.
- No operation removes a table, so the rule covers columns only; a config naming an absent
  table raises on a marked bundle too. Identity surfaces (`record_id`, `record_index`,
  `presentation_id`, `item_id`, a join or key column built on them) are never dropped, so
  the sites built on them stay strict.
- A site that reads `history` by property (a dimensional history or history-interval
  fact, a journey fact) is not a column site: it exports the bundle's `history` rows as the
  bundle carries them, with no notice — the bundle's own declared C11 break, delivered as
  it is.
- `init` proposes from the broken sidecar, so its proposal never names an absent column.

Why a marker in `base.json`, read by every mode:

- **Not `defects.json` beside the bundle.** `defects.json` is the answer key, and the
  bundle's main audience — a student given a corrupted bundle to clean — receives it without
  one, so the relaxation would vanish exactly where it is needed; an export's behaviour
  would also depend on a third file outside the contract's two.
- **Not an inference from `validate`.** A rename of an untracked author column declares
  `none`, so the most common drift leaves a bundle that passes every check.
- **Not a CLI flag or config key.** It would put the decision on the author for every
  corrupted bundle, change what an author writes, and relax typos on clean bundles too.

Why every column the bundle lacks, and why omission:

- **Not only the columns the answer key declares dropped or renamed** — that needs the key,
  which the student lacks. The cost of the chosen rule is that a config typo on a marked
  bundle is a notice instead of an error; the notice names the table and the column and the
  output lacks the column, so the typo stays visible, and on a clean bundle it still raises.
- **Not only the columns the sidecar itself requires** (engine-written columns and
  `ids_of_kind_in` targets) — a drifted author column is the most common vendor drift.
- **Not an all-NULL column.** A column full of NULLs claims "unknown" for values the bundle
  does not carry under that name; omission with a notice shows the wart.
- **Not reconstructing a tracked column from its orphaned `history` rows** — the export
  would hide the very defect the corrupter injected.

### Location and schema ownership of the manifest

`defects.json` is written into the corrupt run's output directory alongside the corrupted
emit. It is logically separable — an educator can withhold it and hand students only
`run.duckdb` + `base.json`. Its JSON Schema is generated from the manifest models via
`DefectManifest.model_json_schema(by_alias=True)` — single source of truth, no
hand-vendoring drift — and checked in as package data at
`corrupters/defect_manifest.schema.json`; it lives in the source tree, never in
`contract/`. A drift-guard test regenerates the schema from the models and asserts
byte-equality with the checked-in file.

On-disk key aliases are pinned: the manifest field `defect_class` serializes to the JSON
key `class` (a Python reserved word) via a pydantic field alias (`alias="class"`, not a
serialization-only alias), with `populate_by_name=True` so both spellings round-trip, and
`by_alias=True` on both `model_dump` and JSON-Schema generation — the plain `alias` is
what makes the generated schema, `defects.json`, the round-trip read, and the
`counts.by_class` grouping key all agree on `class`. No other field is aliased. The
serializer omits every `None` member (`exclude_none`); `orphan_key`, its
`presentation_id` are the only members that can be `None`, and the
schema marks `orphan_key` optional and `OrphanKeyModel` as requiring `kind`, `record_id` and
`record_index`. A future nullable manifest field meets the same rule: absent, never
`null`.

## Invariants

1. **Every break is declared.** Every break a corrupted emit carries, structural or
   semantic, is declared by some defect. Only a `schema_drift` column act can break a
   structural check, and only C3 and C12; C1, C2, C4, C5, C8, C13's structural clauses and
   C15 hold by construction, so corrupt output opens under `open_emit` at the supported
   `base_format_version`. The base-emit writer round-trips every sidecar attribute the
   reader models — declared attributes verbatim, absent attributes absent (§ The base-emit
   writer).
2. **Break locality.** An operation changes only cells/rows/columns of its `target`;
   every other table and column has identical *content* (same rows, same values) as the
   source — content-locality, not byte-locality, since the base format pins no binary row
   order.
3. **Determinism.** Same emit + same config + same code → the same corruption set, a
   byte-identical `base.json`, and a byte-identical `defects.json`. `run.duckdb`'s logical
   row order is deterministic; its binary byte-identity inherits the base format's own
   caveat.
4. **Manifest authority.** Operations report their defects and their acts; the engine
   never reverse-engineers a clean-vs-corrupted diff. A diff cannot recover the class, the
   originating rule, or which defect caused which break — only the acts can.
5. **Manifest / validate soundness, checked at run time.** `validate`'s whole failing set on
   the output is contained in the union of declared check codes, for every conformant
   source. The self-check enforces it on every run: `corrupt` writes no `defects.json` and
   exits 1 otherwise (§ The self-check and the agreement harness).
6. `Emit.query_typed` is a faithful, verbatim read — a column of a type Arrow cannot return
   holds its DuckDB text, its field naming the type — the corrupter's one faithful read,
   and the guarantee every later working-set selection rests on.
7. Arrow write-back preserves each untouched column's source DuckDB type — the load-bearing
   step behind C4 and break locality's "same values" for typed columns.
8. A conformant emit has exactly one branch — the single-branch guard's precondition.
9. **Selector canonicity.** Resolved table order is lexicographically ascending by table
   name — a pure function of the resolved name set. Same emit + same selector → the same
   resolved sequence, always.
10. **Placement determinism.** Every placement decision is a pure function of
    `(pooled population content, placement config, operation RNG stream)` — no
    wall-clock, no scan order, no hash salt. RNG consumption is a fixed function of the
    placement kind and the pooled population size; with `placement` absent, the unit draw
    is the uniform `rng.sample` path.
11. **Volume/placement orthogonality.** `amount` computes over the pooled population size
    before weights; placement can cap the drawn count (the positive-weight population is
    the ceiling) but never raise it.
12. **Impact mirror fidelity.** Each check oracle evaluates the same predicate, gates,
    skips, tie-break and codec as `validate`'s check, restricted to the touched subjects; a
    declaration and the check's verdict can disagree only through the declared
    sound-over-declaration cases (healing; joint participants), never by
    under-declaration. Impact resolution issues a fixed number of statements per
    operation, independent of its defect count.
13. **Timeline locality.** A family-C operation changes only `history` rows of the series
    its drawn units belong to — removed rows and rewritten `sim_time` cells; `value` and
    every other cell of every kept row is byte-identical to the state the operation began
    with.
14. **Simultaneous rewrite.** Within one family-C or `mutate_cells` operation, every
    predecessor/partner/anchor/donor-pool resolution reads the state the operation began
    with, and all mutations apply as one set. Operation composition happens only between
    operations, in list order.
15. **NULL-invariance.** `mutate_cells` changes no cell's NULL-ness in either direction:
    NULL cells are no-mutation units, and no mutation kind produces NULL — C7 is
    structurally unreachable by this operation.
16. **Type preservation.** Every `mutate_cells` mutation stores back into the column's
    current declared type; `WorkingTable.spec` is never touched by it — C2/C4/C5 hold by
    construction for every mutated cell.
17. **Mis-pointed resolution by construction.** Every `mispoint_reference` donor resolves,
    at the operation's apply time, to ≥ 1 row of the correct target kind on the sole
    `fork_path` — C10 and C7 cannot fail because of this operation.
18. **Point-in-time label soundness.** Every `point_in_time_dangling_reference` defect
    names a donor created strictly after an upper bound on the reference's write time —
    the label is genuinely unresolvable at event time, in every case, including
    references whose exact write time is unknowable from the emit.
19. **Row-set locality.** `delete_rows` and `insert_rows` change table content only by
    removing or appending whole rows of resolved tables; no cell of any surviving or
    pre-existing row changes, and no `WorkingTable.spec` changes.
20. **Phantom isolation.** At its operation's apply time, every phantom `record_id` is
    absent from its kind's id universe: a phantom has no history series, no inbound
    reference, no pin, and never reuses an id any working-state row, cell, or tombstone
    carries — a `DANGLING_ID_PREFIX` sentinel sitting in a dangled cell included.
    The phantom's `record_index` is likewise strictly above every ordinal that has ever
    appeared in its table — the per-table high-water mark forecloses re-minting a
    deleted row's ordinal (§ `insert_rows`).
    It is no recorded orphan's index either.
    No earlier defect is healed or resurrected by a phantom. Isolation covers the
    id-linked surfaces only: payload inherited from an already-corrupted donor (a
    C7-broken lifecycle pair; an out-of-domain enum value, cloned or drawn from a
    working donor pool) is not re-declared — the originating defect already names the
    code, the same stance `duplicate_rows` exact mode takes.
21. **Delete-wake soundness.** A `delete_rows` defect's impact, evaluated on the
    post-operation state, names every check the operation's removal set trips, and never
    C9 — Invariant 5 holds through row removal.
22. **Interval locality.** `distort_intervals` changes only the `joined_sim_time` /
    `left_sim_time` cells of its counted rows (`overlap` / `gap`: `left_sim_time`
    only) — no element or member cell, no row count, no `WorkingTable.spec` entry
    changes.
23. **Interval C10 split by construction.** On a conformant source, `overlap` and `gap`
    never make C10 or C20 fail: every row they touch still satisfies `left_sim_time >
    joined_sim_time`, and neither writes `joined_sim_time`. After a `left_before_join`
    operation, exactly its counted rows violate C10, and C20 fails where a rewritten join
    instant rises above the owner's next join. Reference resolution is untouched by all
    three modes.
24. **Interval knobless determinism.** Every `distort_intervals` rewrite target is a pure
    function of the operation-start working state; the mode step consumes no RNG.
25. **Edge atomicity.** No operation writes one or two of a reference edge's encodings
    without the others, except `dangle_reference`, which by design keeps a real
    `ref_kind__<name>` beside an absent id — and no value operation reaches a reference
    column at all: jitter's reference exclusion is an explicit clause, not a type
    coincidence. Every edge in a corrupted emit is either faithful, or inconsistent *as
    declared by exactly one `DefectRecord`* (§ Reference edges: one edge, two or three
    encodings).
26. **Identity columns are never corruption-selectable.** The identity columns are
    `fork_path`, `record_id`, `record_index`, `origin`, `origin_number`, every
    `ref_kind__<name>` and `ref_index__<name>`, and a membership table's `join_index`. No
    operation selects one through `target.columns`, eligibility, `schema_drift`, jitter,
    resample or a placement weight's write path; `ref_kind__` and `ref_index__` are
    written only as the co-writes of their edge. A copy carries its source's identity
    columns verbatim, and a phantom takes a fresh `record_id` and `record_index` and its
    donor's `origin` and `origin_number`. `where` keys and placement columns may *read*
    identity columns. Each identity column is negatively tested against every writing
    class. Exporters lean on this: base's origin and record-index relations and source's
    identity lookup collapse a duplicated row by its identity, so a duplicated record never
    fans a join out ([`base.md`](base.md)).
27. **Identity round-trip.** The base-emit writer regenerates identity columns as bare
    `{name, type}` sidecar entries — no `references` annotation, no temporal pair
    (§ The base-emit writer).
28. **No zero-width interval.** No `distort_intervals` mode writes a row whose
    `left_sim_time` equals its `joined_sim_time`; the contract's join-order rule ("a member
    that joins and leaves within one instant has no row", C10's strict clause) survives every
    corruption.
29. **Bounded resources.** Every DuckDB instance a corrupt run opens — the working
    connection and the output database — runs under the reader's thread cap, memory limit
    and spill directory, in a spill subdirectory of its own; no operation materializes a
    Python object per pooled unit or population row.
30. **The written sidecar describes the written bundle.** `row_census`, when present, is
    the contract's derivation over the rows written; `forge_corruption` lists every corrupt
    run that produced the bundle, oldest first, its last entry equal to this run's
    `defects.json` `code_version` and `config_fingerprint` and carrying this run's
    `orphan_keys`.
31. **Every orphan has a key.** On a bundle `corrupt` made, each id in a reference cell, a
    member pair or a reference's `history` value that names no record has a recorded orphan
    key for its kind, with two exceptions: the value names no kind its column can name, or
    it names a kind without a records table, for which the reader admits no key.
32. **One key per orphan, across chained runs too.** Every `ref_index__` cell naming an
    orphaned id equals that id's recorded `record_index`; no orphan's id or index names a
    live row, then or after any later operation; no two orphans of a kind that a referential
    or value operation made share a key; and `Sidecar.orphan_keys` never records one
    `(kind, record_id)` with two keys. A *presentation* key is weaker in two declared cases:
    a phantom that cloned a deleted record's `presentation_id` keeps it live, and a later
    value operation on the live `presentation_id` column can write a recorded key there.
33. **A mistyped id never resolves** at the end of its operation, under any key style.
34. **Answer key and marker agree on orphans.** Every defect that orphans an id carries the
    `orphan_key` the bundle records for its `(kind, record_id)`: its run's
    `forge_corruption` entry, or an earlier run's where a history value lands on an id that
    run orphaned. No other defect carries one.
35. **Every broken check is named.** A defect's `impact` lists every check it breaks when its
    operation ends; `none` only when it breaks none.
36. **`mistype_reference` is bounded.** It issues a number of statements fixed per target
    kind and candidate round, never per unit, and holds Python objects for drawn units only.

## Validation Rules

Two phases, by recoverability, mirroring the rest of the package. **Parse-time** failures
raise `ConfigError`; **business-rule** failures raise `CorruptValidationError` at
`validate_corrupt_config`, before any table is read or written.

Parse-time validation is the Pydantic model validators in
[`config/models.py`](../../src/fabulexa_forge/config/models.py):
`Target.exactly_one_selector` (exactly one of `table` / `tables` / `glob` / `category` /
`record_kind` is set; `tables`, when present, is non-empty and names no table twice);
`Target.columns` non-empty and unique; `Amount` exactly one of `rate` (0, 1] / `count`
(≥ 1) — the same model serving `entity_scoped.entities`;
`Distribution.params_match_shape` (uniform sets `low ≤ high` and no normal params; normal
sets `stddev > 0` and no uniform params); the placement validators
(`clusters_and_width_positive`: `clusters ≥ 1`, `width > 0`; `weight_positive`:
`weight > 0`); each operation's `requires_columns` / `no_columns` /
`perturbation_governs_columns` / `table_only_target_and_one_action` (the last also
confines `schema_drift` to the concrete `table` selector); and `CorruptConfig`'s
`operations` non-empty. `DeleteRows.no_columns` forbids `target.columns` (a row removal
touches no specific column); `DuplicateRows.perturbation_governs_columns` allows at most
one of `jitter` / `mutation`, requiring `target.columns` with either and forbidding it
with neither. `StrictBaseModel`
(`extra='forbid'`) on every model surfaces unknown fields; the discriminated unions on
`kind` reject an unknown operation or placement kind at parse time.

`mistype_reference` requires `target.columns` and a `mutation` of kind `typo`, `case` or
`whitespace`. A `target.where` value is a `PredicateValue`, so a bare `null`, an empty list, a
repeated element and a nested `not_in` are refused at the entry
([`row-predicates.md`](row-predicates.md) § Validation Rules).

`MutationSpec`'s per-kind field constraints: `truncate.max_length ≥ 1`;
`precision_drop.digits ≥ 0`; `scale.factor` finite and not in `{0, 1}`; `case.form` /
`whitespace.where` are closed `Literal`s; `sentinel.value` is a required scalar
(`str | int | float | bool`, never null) and, when float, finite (NaN / ±inf rejected at
parse time — NaN never compares equal, so the no-mutation equality would be ill-defined).

`validate_corrupt_config` does **not** check every operation against the *source*
sidecar — it simulates the catalog evolution the run will perform, folding each
`schema_drift`'s rename/retype/drop into the simulated per-table `TableSpec`s in
operation order (the same evolution `WorkingTable.spec` undergoes at apply time,
computable statically because drift is config-only), and checks each operation against
the schema **as of its position**. A column renamed by an earlier operation is addressable
only by its new name; a retype changes the type later rules see; a dropped column is gone.
Selector resolution runs once against the sidecar table set — the table set is static
across a run — while column-pattern matching, `where`-key existence, placement-column
existence, and eligibility evaluate against each resolved table's simulated schema as of
the operation's position: a column renamed away by an earlier `schema_drift` no longer
matches a pattern; a column renamed *into* pattern range matches. Apply-time resolution
against `WorkingTable.spec` agrees with the simulation by construction. Each rule raises
`CorruptValidationError` naming the operation index.

| Rule | Checks |
|---|---|
| `SelectorResolves` | the target's selector resolves to ≥ 1 sidecar table; every explicit `tables` entry exists |
| `ColumnEntriesMatch` | every `target.columns` entry matches ≥ 1 operation-eligible column in ≥ 1 resolved table, per the simulated schema at this position — a dead entry is a misconfiguration |
| `WhereColumnsExist` | every `target.where` key is a column of ≥ 1 resolved table as of this operation; at apply time, a table lacking a key contributes zero units |
| `WhereValuesHold` | every element of every `target.where` entry, and a `correlated` placement's `value`, casts to its column's current type and lies in its declared domain (below) |
| `PlacementColumnExists` | `correlated.column` / `clustered_temporal.column` is a column of ≥ 1 resolved table at this position, and `clustered_temporal.column` is `BIGINT` in every resolved table that has it; a table lacking the column takes the kind's absent-column weights (§ Placement: weights over units) |
| `EntityScopedRecordId` | with `entity_scoped`, `record_id` is a column of every resolved table |
| `ColumnsExist` | every `schema_drift` `rename_to` / `retype_to` / `drop` key is a column of the operation's one table as of this operation — exact names, no patterns |
| `NullableColumns` | `null_cells` targets only value columns (`prop__*`, `elem__*`, `member__*`, `presentation_id`, `deactivated_at`, `left_sim_time`) — never a structural column. Nulling a reference writes every encoding of its edge (§ Reference edges) |
| `ReferenceColumns` | `dangle_reference` / `mispoint_reference` / `mistype_reference` target only reference columns — a membership `member__<f>__id`, or a records `prop__` column whose `ColumnSpec` carries `references` (a fixed reference, engine-written ones included) or `references_kind_column` (an any-kind reference) (`is_reference_column`) |
| `MutableColumns` | `mutate_cells` targets only the family-wide name class (records `prop__*` that is not a reference, `presentation_id`, membership `elem__*`, the fixed-category `value` column) narrowed by the mutation kind's type gate — and, for `out_of_domain`, an `enum_domains` gate — per the simulated schema at this position (§ mutate_cells vocabulary and eligibility) |
| `DriftColumnsNonStructural` | `schema_drift` renames/retypes/drops only payload columns, positively enumerated: a records `prop__*` that is not a reference (fixed or any-kind), or a membership `elem__*` — engine-written columns, enum-domained columns and a column an `ids_of_kind_in` names included. Every identity column and every reference column is ineligible, so a drift can break only what § Structural breaks lists, and referential breakage stays the referential operations'. Refusal: `'<column>' is not a drift-eligible payload column; schema_drift touches only non-reference prop__ / elem__ columns` |
| `DriftRenamePreservesCategory` | a rename target keeps the source column's structural category (`prop__` → `prop__`, `elem__` → `elem__`), so a rename never lands a foreign-category column in the records or membership block. Complete given `DriftColumnsNonStructural` already restricts sources to those two prefixes |
| `JitterColumnsNumeric` | when `jitter` is set, every `target.columns` entry is a numeric (`BIGINT`/`DOUBLE`) payload column (`prop__*`/`elem__*`) — never a `*_sim_time` or other structural column, even when numeric. Perturbing `joined_sim_time`/`left_sim_time` would break C10 and shift the membership row-identity prefix. Reference columns are excluded by an **explicit clause**, not by the numeric-type gate alone — reference ids happen to be non-numeric, but pair atomicity (§ Reference edges: one edge, two or three encodings) must not rest on a type coincidence; the exclusion is declared and negatively tested |
| `HistoryOnlyTarget` | for the three family-C kinds (`freeze_series`, `drop_events`, `shift_sim_time`), every resolved table is the fixed-category `history` table |
| `NonHistoryTarget` | `delete_rows`: every resolved table is records- or membership-category — never fixed-category (`history` removal is `drop_events`' alone) |
| `RecordsCategoryTarget` | `insert_rows`: every resolved table is records-category |
| `MembershipOnlyTarget` | `distort_intervals`: every resolved table is membership-category — `history` and records-category tables have no membership intervals |
| `PhantomResampleColumns` | `insert_rows` with `target.columns`: every entry matches ≥ 1 insert-eligible column (a records `prop__*` that is not a reference, or `presentation_id`) in ≥ 1 resolved table — a dead entry is a misconfiguration |
| `ConflictMutableColumns` | `duplicate_rows` with `mutation`: every `target.columns` entry matches ≥ 1 conflict-eligible column (the records/membership members of the `mutate_cells` name class, narrowed by the mutation kind's type gate and, for `out_of_domain`, the `enum_domains` gate) in ≥ 1 resolved table |

The eligibility classes behind `NullableColumns` / `ReferenceColumns` /
`JitterColumnsNumeric` / `MutableColumns` are also the match domain for `target.columns`
entries (§ Column entries: exact names and patterns). A value operation — `mutate_cells`,
`duplicate_rows` jitter or conflict mutation, `insert_rows` resample — whose exact column
entry names a reference column (fixed, any-kind, engine-written or a member id) is refused
with one text that names the reference and the operations that do break references:
`operation <i> (<operation>): columns entry '<column>' names reference column
'<table>.<column>'; a value operation never rewrites a reference id (dangle_reference,
mispoint_reference or mistype_reference breaks a reference, null_cells removes one)`. A pattern matching
reference and payload columns alike sees only the payload ones. Zero-row populations, all-zero
weight vectors, and `floor`-to-zero quantities are data-dependent no-ops, never errors.

Two checks are data-dependent and run at apply time, before any output is written:
**`schema_drift` retype validity**, decided by the DuckDB `CAST` that performs the retype
(the reader carries no DuckDB-type registry to check a literal against, and a silent
`TRY_CAST`-to-NULL would fabricate data) — an unrecognized type or impossible cast raises
`CorruptValidationError` there; **`mutate_cells` sentinel representability**, the same
stance applied to an author literal — the `sentinel.value` is rendered into each resolved
column's current type by the shared DuckDB cast, once per (table, column), and an
unrepresentable literal raises `CorruptValidationError` naming the operation index, table,
and column. Cross-operation column existence is decided up front by the evolved-schema
simulation; only the casts themselves need the actual data.

**`WhereValuesHold`.** The value check every export mode runs
([`selection-spine.md`](selection-spine.md) § The value check), over every resolved table
that has the key, before any row is read. `history`'s domains come from the source's sidecar,
whatever an earlier `schema_drift` did to a records column, because drift never touches
`history`:

| Table | Key | Domain |
|---|---|---|
| `history` | `kind` | the bundle's kinds |
| `history` | `property` | the history-tracked properties of the kinds the `kind` entry selects; of every kind when there is none, or when it selects none, so that a misspelt `kind` is refused on itself and never on a good `property` |
| `history` | `value` | the property's declared values or bounds, its elements cast to the property's type, when the entries leave one tracked property; otherwise none, and text |
| records, membership | any | what the export modes check, a lifecycle's states for `prop__state__<L>` included |

| Condition | Result |
|---|---|
| an element does not cast in some resolved table that has the key | refused, naming the table |
| an element is outside the domain in every resolved table that has the key | refused, listing the union of their declared values and the close match |
| an element is inside it in one table and outside in another | accepted: it selects nothing in the other |
| a `not_in` that covers a closed domain and `null` in every such table | refused: it selects nothing |
| a column an earlier operation of the config can write arbitrary values into: one a `mutate_cells`, or a `duplicate_rows` with `jitter` or `mutation`, matches among its eligible columns | cast to the column's current type only, so a value an earlier operation wrote can be selected. A later rename carries this with the column |
| `history.value`, or a column with `min` / `max`, when the source is marked | the same: an earlier run may have written the value, and the source still passed C1–C26. Enum values of records columns still bind, because C16 holds them |
| a column an earlier `schema_drift` renamed or retyped | checked as it stands after the drift: its new type, its own `min` / `max`, and the enum domain declared for its new name, which is how C16 reads it |
| a declared value no row holds | accepted: an empty population is a no-op |

A refusal is `CorruptValidationError` at `operations[<i>].target.where.<key>` (or
`operations[<i>].placement.value`), with the text the export modes print:

```
operations[3].target.where.property:
  'state__inpatient_spel' is not a history-tracked property of patient.
  Declared values: state__patient_intake, run__patient_intake, state__ed_attendance, …
  Did you mean 'state__inpatient_spell'?
```

The manifest carries its own, driver-level rules, checked on the assembled manifest by
`build_defect_manifest` — build invariants that cannot trip given well-formed
`DefectRecord`s, raising `CorruptError` (⊂ `ExporterError`) so the CLI funnel catches them
rather than surfacing a bare `ValueError`:

| Rule | Checks |
|---|---|
| `CanonicalOrder` | `defects` are in the canonical total order — enforced by reordering during build, not by raising |
| `UniqueDefectId` | every `defect_id` is unique within the manifest |
| `KnownLocatorTable` | `location.table` is a table of the source sidecar's registry (name and category per table), which `build_defect_manifest` receives — it never parses a name, and stays a pure function of its arguments |
| `RowRefCategoryMatchesTable` | `RowRef.category` equals the table's sidecar category (`records`, `membership`, or `history` for the fixed table), read from the registry |
| `NoExistenceRequirement` | locators are **not** required to resolve to a live entity — a dropped-column defect intentionally names a removed entity by its source coordinate. Not a check; documented as a non-check |

The parse-time invariants on `DefectRecord` / `RowRef` (non-empty `impact`, well-shaped
`defect_class`, a `RowRef` prefix matching its category) are preconditions here, already
guaranteed by construction, not re-checked (`normalize_impact` rejects an empty set and
`none` mixed with a code).

Two rules run on the run itself, each raising through the CLI's funnel to exit 1:

| Rule | Checks | Error |
|---|---|---|
| the source's marks are well-formed | before any work and before `out_dir` is created, the source sidecar's `forge_corruption`, when present, is a list of objects each carrying a string `code_version` and `config_fingerprint`, and each entry's optional `orphan_keys` is well-formed and agrees with every other entry's (read through `Sidecar.forge_corruption`; the `orphan_keys` rules are [`reader.md`](reader.md) § The corruption marks) | `SidecarStructureError`: `forge_corruption is not a list`; `forge_corruption entry <i> is not an object`; `forge_corruption entry <i> member 'code_version' missing or not a string`; the same for `config_fingerprint`; a `forge_corruption entry <i>` message for a malformed or conflicting `orphan_keys` |
| `ManifestCoversValidate` | on the written output, every failing check, structural or semantic, is declared (§ The self-check and the agreement harness) | `CorruptError: corrupted emit fails <codes> but defects.json would not declare them; this is a forge defect (run.duckdb and base.json were written to <out_dir>, defects.json was not)` — codes joined `, ` in check-number order |

## Rationale

- **One doc, two seams.** An operation and the resolver share one contract — the draft and
  its acts — and the resolver and the engine share another — the `DefectRecord`. Nothing
  else crosses between them, and neither is a cross-document contract; splitting them into
  separate docs would misrepresent internal seams as external ones.
- **Impact is resolved check by check from acts, not chosen per operation.** A rule table
  per operation naming the codes its defects trip is the shape that missed C17–C20 when the
  contract added them, and engine-written targets would have multiplied it across thirteen
  operations, each needing to know every check that reads its columns. With one oracle and
  one read set per check, a new operation or a newly eligible column needs nothing new, and
  the model is a strict generalisation of the per-operation rules. The oracles live in the
  corrupter rather than as failing-subject builders shared with `validate`: sharing would
  reshape the reader's conformance module for one consumer, while the differential tests
  and the self-check give the same guarantee from outside. A second consumer of failing
  subjects (a `validate --subjects` report) would change that call, and would let the
  self-check compare subjects instead of codes.
- **The self-check runs on every corrupt run, not only in tests.** The tests cover the
  synthetic fixtures; a real emit is where an undeclared code would surface, and an answer
  key that omits a code `validate` fails is the one failure a grader cannot detect. One
  `validate` over the output is cheap against the run (1.6 s on a corrupted security-logs
  emit).
- **Structural breaks are declared, not refused.** Refusing a rename or drop of a
  fixed-name engine-written column would keep every output structurally conformant, but it
  removes a realistic defect — a vendor renaming a lifecycle or capacity column. Exporters
  read their column lists from the sidecar, so a structural break reaches a mode only
  through a config naming the vanished column, which the marked-bundle rule handles
  (§ The marked bundle).
- **The working set is Arrow, and every DuckDB instance is capped.** A DuckDB-held working
  set would bound memory by DuckDB's limit at any emit size, but security-logs' Arrow
  working set is 391 MB, a tenth of the bound, and moving thirteen operations'
  rewrites into SQL would put each at risk for no measured gain. An uncapped DuckDB
  instance takes the machine's core count and most of its memory, so a run's peak would be
  a property of the host, not of the run — the defect the reader's settings exist to
  prevent. A published emit whose Arrow working set passes 1.5 GiB, or a real-emit peak the
  working set dominates, would reopen the first call.
- **An any-kind reference is a reference.** Treating it as payload would let a value
  operation write one encoding of a three-column edge — the split-edge state no producer
  makes, so the label would describe an impossible defect.
- **A misspelt reference has an operation of its own.** A mode of `dangle_reference` would mix
  two promises: its sentinel is absent by construction, where a misspelling's absence is
  searched for and its key slipped. Opening `mutate_cells` to references would have it write
  one cell of an edge of two or three, and eight of its eleven kinds are wrong on an id.
- **Three misspellings, one class each.** Typo, case and whitespace are the three dirts whose
  repair differs: nearest match, normalise, trim. The class is what a grader filters on, so
  one class for all would send the grader to the config. `truncate` teaches nothing a typo
  does not.
- **A mistyped key is a slip of the target's key, not a negative sentinel.** In an
  integer-keyed warehouse a mistyped key is a plausible number; `-1` would make it a dangle,
  found by eye. Keeping the old index would leave the integer join finding the right record,
  so the defect would be invisible in every integer-keyed mode. A slip that may land on a live
  key would make one edge name two records; a reference that resolves wrongly is
  `mispoint_reference`'s.
- **Only a resolving reference is misspelt.** Misspelling a sentinel teaches nothing and has no
  key to slip.
- **The manifest does not record the id that was replaced.** No defect records a before-value;
  the clean bundle has it at the defect's locator. A grader that had to work without the clean
  bundle would change this.
- **One vocabulary: check codes, or `none`.** Version 4 named nine rules of forge's own beside
  the codes, for breaks the contract stated and no check read. Format 20's C21–C26 and the new
  clauses of C3, C10, C12 and C18 read every one of them but one case — a roles `elem__run` or
  a decision's or waiter's `prop__run` retyped to `VARCHAR` whose values still cast, which C12
  does not hold and is now `none` (§ The impact vocabulary) — so the names went and nothing
  replaced them: `class` and `rule` already say what was done, and `validate`'s message names
  the clause. Lost: keeping the names beside the codes, which would tell a tie from a repeated
  value, both C22. A grader that needs the clause and has only `defects.json` would change it.
- **No label for `last_mutation_sim_time`.** The contract states it and says no check reads it;
  a defect that breaks only it is `none`. A second sentinel with one obscure member was the
  alternative.
- **C26's oracle reads the run from the claim column.** The record clause alone would miss
  `overlap`, which breaks only the run clause, and any lifecycle's terminal entry would be
  wrong for a holder that runs several. A hold by a holder in no run is not declared: no run is
  outlived.
- **`where` takes lists and `not_in`, no name patterns.** Nine names are explicit and each is
  checked; a pattern would be a second grammar for one key and would hide a misspelling. A
  world whose list outgrows a screen would reopen it.
- **A domain binds until an operation of the same config writes the column.** Always binding
  would stop an author selecting what the previous operation wrote; never binding would leave
  a typo a silent no-op. The rule reads the config and the sidecar, never a row, so one config
  is accepted or refused the same way every time. The surprise it leaves: adding an earlier
  `mutate_cells` stops a later misspelling on that column from being caught, and the run
  reports 0 units for it.
- **Erasing every row is an ordinary run.** It is what a truncated load looks like, and an
  author who asks for `rate: 1.0` everywhere has said what they want.
- **A locator names its table verbatim and nothing beside it.** The sidecar already holds
  `record_kind` and `property` per table name; a second copy in `defects.json` would be a
  second source of truth. A consumer that reads `defects.json` without its `base.json`
  would change that call. Membership rows are located by `join_index`, the contract's row
  key, so a locator names one row rather than a group of co-joining siblings.
- **Canonical content order, not physical position, for selection and writing.** DuckDB
  scan order is not byte-stable, so a selector or writer keyed on physical row position
  would make the whole corruption set non-reproducible across runs. Ordering by content
  (every column ascending, NULLS FIRST) is a pure function of the data, so selection and
  the written row order are deterministic regardless of scan order; the only residual
  ties are byte-identical rows, which are interchangeable by construction.
- **The fingerprint binds the parsed model, not the YAML text.** A config's *meaning* is
  what determines its output; reformatting whitespace, comments, or (for unordered maps)
  key order does not change the output, so it must not change the fingerprint. Binding
  the fully-defaulted `model_dump` (not `exclude_defaults`) keeps an author-omitted
  optional field and an explicit-but-equal value from ever fingerprinting differently.
- **Soundness (containment), not full bidirectional equality, is the load-bearing
  manifest/validate guarantee, and the self-check enforces it.** Cross-operation healing (a later null completing an
  all-NULL C7 pair an earlier null half-broke) is a real, legal sequence the grammar
  allows, and it produces a sound over-declaration, not an error. Demanding exact
  equality universally would either forbid a legal operation sequence or force silent
  under-declaration; asserting equality only on curated recipe fixtures gets graders the
  stronger guarantee where it is achievable without weakening the family's core
  commitment everywhere else.
- **Locators are base coordinates, not physical-row pointers**, because some defects (a
  dropped column, an exact duplicate, a tick collision) remove or multiply the entity being
  labeled. A coordinate scheme that degrades gracefully — resolving to the copies of a
  duplicated row, or to a removed entity's source name for a drop — is honest about that; a scheme that
  promised unique resolution would be lying about the data model it labels.
- **`schema_drift`'s rename/retype/drop maps apply as one atomic, order-independent
  transform**, resolved against the pre-operation schema, not chained left-to-right. This
  is what makes sorting their keys in the config fingerprint sound — an order-dependent
  transform would make key-sort semantically lossy, but an order-independent one loses
  nothing by it.
- **DuckDB's `CAST` is the retype-validity authority**, not a hand-rolled type registry.
  The reader carries no such registry, and a silent `TRY_CAST`-to-NULL on an invalid
  target type would fabricate data (forbidden by Principle #3) rather than fail loudly.
  Deferring to the same cast that performs the retype means the validity check and the
  retype itself can never disagree.
- **`where` is rendered by the exporters' one predicate renderer.** A second,
  pyarrow-native equality path could silently disagree with it on `DOUBLE` / `DECIMAL` /
  `BOOLEAN` / VARCHAR-quoting and shift the matched population without either path
  raising an error, and the same `where` would select other rows in an export.
- **A zero-table selector is a validate-time error; a zero-row population is a no-op.** A
  selector resolving to nothing means the config asks to corrupt something the emit does
  not have — a misconfiguration, caught before any write. A `where` that matches no rows
  is a property of the data, not of the config, and stays a silent no-op. The line
  between the two is config-vs-data.
- **Column entries, `where` keys, and placement columns are lenient across the resolved
  set, with a dead-config backstop.** A class profile stays portable across emits when
  only some kinds carry a given column — a table lacking it contributes no units (or
  takes the placement kind's absent-column weight). An entry or column matching nowhere
  in the whole resolved set is dead config, rejected at validate time. Per-table
  strictness would make class profiles unusable; blanket silence would hide typos.
- **`amount` pools across the resolved set.** Defect volume is a property of the whole
  target — a rate names a fraction of the class, and how it lands across tables follows
  from the draw. A per-table quota would re-couple the config to one emit's table list,
  defeating class targeting.
- **MNAR is a weighted draw with an exact total, not a per-unit Bernoulli.**
  `correlated.weight` biases where defects land while `amount` keeps its exactness
  invariant, so one sampling mechanism (Efraimidis–Spirakis) serves all three placement
  kinds and the missingness is still genuinely conditional on the column. A per-unit
  independent-probability quantity would surrender exactness — and with it the
  determinism story `amount` anchors — for no realism gain.
- **Placement weights are derived at row granularity.** Every placement kind is a
  property of the unit's row — its entity, its timestamp, its condition column — so a
  cell unit inherits its row's weight; a per-cell weight vocabulary would add surface no
  placement kind needs.
- **The weighted draw spends one uniform per pooled unit, zero-weight included**, so RNG
  consumption depends only on the pooled population size — reweighting a placement
  config never shifts which underlying uniforms feed which units, keeping draws
  comparable across config variants over the same population.
- **One `shift_sim_time` with modes, not three operations.** Offset, collide, and swap
  are all `sim_time` rewrites differing only in how the new tick derives; they share
  target, amount, placement, and locator shape. Distinct `defect_class` values keep the
  grader vocabulary sharp — the same pattern as `duplicate_rows`' exact/near split.
- **`freeze_series` is its own kind.** It samples a different unit (series), needs the
  `cut` knob, and tells a different teaching story (staleness) than lost messages
  (`drop_events`); folding it into `drop_events` would overload one operation with two
  unit vocabularies.
- **No `duplicate_event` kind.** `duplicate_rows` exact on `history` already injects the
  duplicate tick; a family-C twin would be a second spelling of the same defect (a
  recipe, not an operation).
- **One `mispoint_reference`, not two, for the mis-point and the point-in-time dangle.**
  Unconstrained mis-pointing and point-in-time dangling differ only in one donor-pool
  predicate — same population, same draw, same rewrite, same impact rule — so a
  `constraint` flag distinguishes them rather than a second operation; the distinct
  `defect_class` per mode keeps `defects.json` teaching-grade without the config in hand
  (the same one-kind-many-modes stance `shift_sim_time` takes).
- **`constraint` is a flat `Literal`, not a one-member discriminated union.** No shipped
  constraint carries parameters; a one-member union would be scaffolding for a
  hypothetical future (Principle #8). A parameterized constraint, if one ever ships,
  follows the `ExportConfig.mode` widening precedent.
- **The impact oracle mirrors `_check_c6`'s implementation predicate** — the same
  pre-slice gate, `(sim_time DESC, value DESC)` tie-break, codec, and skip gates —
  extending the shipped retype rule's stance (the same codec, on the same gate, C6
  itself evaluates) from values to sequence. This is what keeps differing-value tick
  collisions at the anchor decidable: C6's tie-break is deterministic, so the label can
  mirror it instead of forbidding the case.
- **Locators are coordinates, not diffs.** Moved rows carry post-corruption coordinates
  (the renamed-column precedent); removed rows carry source coordinates (the
  dropped-column precedent). The pre-shift tick is not recorded anywhere — no manifest
  field records any before-value, and `sim_time` being part of the row identity does not
  change that stance.
- **Simultaneous within an operation.** Resolving every predecessor/partner against the
  operation's starting state and applying one atomic rewrite set (the `schema_drift` map
  precedent) keeps the outcome a function of the selected set alone; sequential
  application would make interacting units' results depend on draw order. The one
  residual order sensitivity — chained swap pairs — is closed by the fixed
  ascending-order skip rule, so the operation stays a deterministic function of the
  selected set and the fingerprint binds it fully.
- **No mutation, no defect, no unit.** A zero-rounded offset delta, an equal-value swap,
  and a skipped chained swap change nothing; the manifest names injected defects, never
  sampled intents, so none emits a record and none counts — one rule for every
  data/RNG-dependent no-op. Swap conflicts skip rather than fail because whether two
  selected units chain is decided by data and the draw, not by the config — failing the
  run would make a valid config's success depend on the seed.
- **Mutating `sim_time` is structurally legal and confined to family C.** C4 pins
  the history columns' shape, not their values. The shipped rules (`NullableColumns`,
  `JitterColumnsNumeric`, `DriftColumnsNonStructural`, `MutableColumns`) keep every other
  operation away from structural columns; family C is the deliberate, declared exception
  for `sim_time` values only — `value`, `kind`, `record_id`, `property`, and `fork_path`
  cells are never rewritten by any family-C operation.
- **One `mutate_cells`, eleven mutation kinds — not eleven operations.** The same
  parameterizations-not-features stance `shift_sim_time`'s modes take: one `kind:
  mutate_cells` with a `MutationSpec` union keeps the `CorruptOperation` union readable
  and makes every mutation automatically inherit the selector / amount / placement
  grammar and any future grammar growth.
- **Author-specified sentinels.** Principle #7: the corrupter never invents the value an
  author should choose. `-999` is realistic in one domain, `1900-01-01` in another; a
  built-in sentinel table would be the banned domain knowledge in disguise. One YAML line
  keeps it honest, and recipes carry the culture.
- **NULL-invariance instead of a sentinel-over-NULL mode.** Letting `sentinel` overwrite
  NULLs would blur the boundary with `null_cells` (two operations owning missingness) and
  make C7 reachable from `mutate_cells`. Excluding it keeps each operation's conformance
  reach small and provable, and matches the shipped jitter-skips-NULL stance.
- **Reference columns excluded.** Resampling a reference id is `mispoint_reference`'s
  territory (§ What each operation breaks, and the impact it declares) — its own
  resolution preconditions (a donor-pool filter, an optional write-anchor constraint)
  belong with that operation, not duplicated here; and a value rewrite of one encoding
  would split the edge (§ Reference edges).
- **The full C6 oracle, not a simpler heuristic.** `mutate_cells` reads the same exact
  round-trip mirror every other operation does — a mutation that coincidentally restores the
  anchor's codec text correctly declares no C6 instead of a false one.
- **Anchor participation for `history.value` — operation-start or post-operation.** A
  post-state round-trip check alone would let an unrelated defect inherit a `C6` label
  from a *prior* operation's break. A rewrite is a removal plus an insertion, so
  participation is the union of family C's two shapes: the mutated row held the anchor in
  the operation-start state (the removal side) or holds it in the post-operation state
  (the insertion side). Either alone under-declares: post-only misses the demotion break,
  pre-only misses a non-anchor row mutated above the anchor. The union is causally
  complete — mutating a row that holds the anchor in neither state leaves that anchor,
  row and value, untouched.
- **Overflow: loud for `scale`, cannot-apply for `typo`.** Loud overflow is for
  author-parameterized stores: `scale.factor` is the author's knob — overflow means the
  parameterization is wrong for that column, and the author can fix it (the same family
  as the `sentinel` cast oracle and family C's jitter store). `typo` has no knob: a digit
  exchange that leaves the int64 domain (possible only for 19-digit near-max values) is a
  property of one drawn cell, seed-dependent and unfixable in config — a loud failure
  would crash a run on a condition the author cannot configure away. It joins "fewer than
  two digits" and "equal neighbors" as a third cannot-apply case: nothing is written, no
  defect is claimed, and the RNG cost is already paid.
- **Uniform resample; donor pool from the whole table.** Uniform-over-distinct is the
  smallest deterministic contract. The pool ignores `target.where` for the same reason a
  swap partner ignores it: the realistic donor universe is the column's data, not the
  sampling filter.
- **`format_dirt` is one narrow, total transform.** Locale dirt in general requires
  interpreting content; thousands-grouping of an all-digit string is the one form that is
  mechanical, total, and type-safe in a VARCHAR cell. Wider styles (currency glyphs, date
  reformats) are content-interpretive and deliberately not designed.
- **`out_of_domain`'s escalating fallback.** A typo'd category is the realistic defect,
  but adjacent transposition alone is not total (single-char values, domains closed under
  transposition). Appending the final character repeatedly is guaranteed to leave any
  finite domain, keeps the output visibly derived from the real value, and stays
  deterministic.
- **Eleven defect classes, not one `mutated_value`.** The manifest's intent label is the
  teaching narration; a grader filtering for sentinel defects should not need to parse
  operation configs. The class vocabulary is open, so the cost is zero.
- **`delete_rows`' pin rule reads post-operation survivor count, not pre-operation row
  count.** A conformant source carries exactly one row per records `record_id`; only
  `duplicate_rows` can raise that count, and it declares its own `C9` when it does.
  Evaluating the wake against the state after the operation's own removals means
  deleting one of two copies of a pinned row restores the count to one and declares no
  code — the earlier duplicate's `C9` stands as a sound over-declaration, the same
  healing stance every cross-operation interaction in this family takes, rather than a
  rule keyed to a snapshot the working set has already moved past.
- **A phantom id is a plausible transposition, not a sentinel.** `insert_rows` derives
  each fresh `record_id` from its donor by adjacent-character exchange rather than a
  `DANGLING_ID_PREFIX`-style marker, because a phantom's teaching value is looking real —
  a ghost record an author must *notice*, not one flagged by its own id shape. The
  escalating fallback (repeated final-character append) guarantees termination without
  ever reusing a real id.
- **One `distort_intervals` kind with a `mode` union, not three kinds.** The three
  distortions share everything but the unit filter and rewrite rule: membership-only
  confinement, the timing-column write surface, knobless determinism, the locator
  shape. `shift_sim_time` set the precedent; three kinds would triplicate a business
  rule and a registry entry for no expressive gain.
- **Boundary perturbation, not interval splitting.** Splitting an interval into two rows
  drags in the row-count sidecar co-write and duplicate-row semantics, and no target
  scenario needs it: `overlap` needs a pair (exists or doesn't), `gap` needs lost
  coverage (shrinking delivers it), `left_before_join` needs one row. Cardinality
  preservation keeps the operation in the cell-rewrite class, which no structural check
  reads.
- **Knobless, data-derived rewrite targets.** A magnitude knob (a `Distribution`, an
  `extent` fraction) would need clamping rules to keep C10 green for `overlap`/`gap` and
  to keep the overlap actually overlapping — complexity with no pedagogical payoff, since
  detection exercises *existence* of the defect, not its size. Midpoints give
  substantial, always-valid distortions as a pure function of the data, the same
  `collide`/`swap` precedent. A magnitude axis could be added later as an optional field
  without breaking the knobless form.
- **`gap` operates on single closed intervals, not contiguous pairs.** Producer
  timelines need not be contiguous (a member may leave and rejoin later), so a
  contiguous-pair population could be near-empty on real emits. Shrinking any closed
  interval fabricates recorded absence during true presence — the gap defect in its
  general form; when a successor interval exists, the result is exactly the
  hole-between-versions teaching case. This also keeps `gap`'s population rich on every
  emit that has closed intervals.
- **`left_before_join` swaps rather than reflecting or offsetting.** The swap *is* the
  real-world defect (timing columns crossed in an ETL), is knobless, guarantees a strict
  C10 violation from the strict `left > join` filter, and needs no range analysis. Its
  locator keys on `join_index`, which no operation writes, so the defect's coordinate is
  the row's own before and after the swap.
- **`overlap`/`gap` mutate only `left_sim_time`.** Both distortions have a two-sided
  formulation (move the successor's join instead); mutating only the left boundary keeps
  the owner's join order intact, so neither can break C20, and the write surface is
  minimal.
- **Pair units key on the earlier row.** Gives at most one pair per mutated row (no write
  conflicts), a well-defined placement weight (the bitten row), and a stable defect
  locator.
- **The dangling member is not re-delivered by `distort_intervals`.** `dangle_reference`
  on a membership `member__<f>__id` already declares `C10` with a guaranteed-absent
  sentinel; a second mechanism would create two rules for one defect.
- **The corrupter records the key of every id it orphans** (owner ruling). Every unresolved
  id on a marked bundle is forge's own, so the maker of the defect keeps its key and
  declares it, and an export reads that key instead of inventing one. A deleted target's
  old `record_index` and a dangle's `-(n+1)` are the integers the corrupter already leaves
  in `ref_index__` cells, so every site renders one integer per orphan, and an
  integer-keyed column shows a real orphan key the standard orphan check finds. A NULL
  with a notice would hide the defect in every integer-keyed column; widening the column
  to text would change a clean export's types; a lookup assembled from other rows' cells
  would invent an answer for ids no cell carries.
- **Orphan keys live in the run's `forge_corruption` entry, and `defects.json` names each
  defect's key.** A forge-owned table in `run.duckdb` would sit outside the sidecar's
  registry and risk the contract's table-set checks; a third file beside the bundle would
  make an export depend on a file outside the contract's two and would vanish from a
  student's bundle, the reason the marker itself lives in `base.json`; `defects.json`
  alone would make an export render differently with and without the answer key. The
  contract admits the member: the sidecar's top level is open, so composite's checker
  validates a marked sidecar as it is. Someone reading `base.json` directly sees the
  orphaned ids, but they name no referencing row, and an anti-join of `history` or of
  inbound references against records finds the same ids; the marker adds only the old
  index and presentation key, which inbound `ref_index__` cells already carry.
- **An additive manifest field moves the version.** The manifest's schema is published and
  drift-guarded, and a strict reader refuses an unknown field, so a field added under the old
  version would break exactly the readers that gate on it.
- **The presentation mint covers `VARCHAR` and signed integer types.** Those types have an
  absent-by-construction value tied to `n`; an unsigned integer cannot store a negative
  and has no positive value absent by construction, and for any other scalar type a mint
  would be an arbitrary invented value. Such a dangle records no presentation key, and an
  export column of that type renders it NULL with a `reference-unrenderable` notice
  ([`key-election.md`](key-election.md)).
- **A marker entry without `orphan_keys` recorded none.** Refusing it would make every
  bundle an earlier forge marked unexportable; its orphans render by the id-verbatim or
  NULL-with-notice steps, whose notice names the remedy. A chained run carries such an
  entry without the member rather than rewriting it as `[]`, so the entry stays what its
  run wrote.
- **The dangle mint avoids every recorded orphan but the run's own dangles.** A
  `record_id` is opaque, so a conformant source may hold a record named
  `__dangling__0`; deleted while unreferenced and history-less, it leaves a valid chained
  source. A mint that read only the working column would re-mint that id with different
  keys, and the reader would refuse the output's marker (one id, two keys) or, within one
  run, the deleted record's keys would overwrite the mint's and the dangled cells'
  `ref_index__` would disagree with the recorded index. One run's dangles toward a kind
  still share one `n`: a fresh `n` per operation would change corrupted output for configs
  with two dangles toward one kind, with nothing the locators do not already give.

## Forward constraints

- **The working set is Arrow.** The corrupter holds every table in memory as Arrow (391 MB
  on security-logs; § The working set, the working
  connection, and scale). *Retirement trigger:* a published emit whose Arrow working set
  passes 1.5 GiB, or a real-emit check whose peak the working set dominates — either
  reopens a DuckDB-held working set (§ Rationale).

The constraint this subsystem raises in another subsystem's doc is stated there: the export
instances still opening DuckDB outside the reader's settings, the CSV writer's nested-cell
renderer and `compare` ([`writers.md`](writers.md) § Forward constraints).

## Boundaries

What the corrupter family deliberately does not own:

- **Per-unit Bernoulli `probability`.** `Amount` carries `rate` and `count`; a per-unit
  independent-probability draw is not a supported quantity kind. Biased likelihood is
  expressed through `placement`, which preserves `amount`'s exactness (§ Rationale).
- **String edit-distance ("typo") jitter.** `jitter` is numeric-additive only, via
  `Distribution`; a string perturbation on a copy is `duplicate_rows`' `mutation` mode.
- **C16 breakage is cell-rewrite only.** `mutate_cells` and `duplicate_rows`' `mutation`
  mode are the operations that declare C16 — storing a non-NULL string outside an
  enum-domained records `prop__`'s declared options (§ mutate_cells' impact). `null_cells` writes NULL, which C16 ignores; `enum_domains` is
  copied verbatim by the writer.
- **Reference-column mutation.** No value operation reaches a reference column — a
  records `prop__` carrying `references` or `references_kind_column`, and every membership
  `member__*` — the same territory `schema_drift` is kept out of. Resampling a reference id
  is `mispoint_reference`'s territory and misspelling one is `mistype_reference`'s. A
  reference property's `history.value` rows are open to `mutate_cells` (§ Orphan keys).
- **Cross-kind mis-pointing.** `mispoint_reference` never rewrites a membership row's
  `kind` partner — mis-pointing is within-kind only. A cross-kind mis-point would need a
  paired two-cell write with different preconditions and is not a shipped capability.
- **`pinned_ids` untouched by `mispoint_reference`.** A donor draw may land on a pinned
  id — a legal wrong-but-real target, C9 unaffected. Breaking pin resolution itself
  requires removing or re-keying pinned rows — cardinality-changing, family-B territory,
  out of reach for a cell-rewrite operation.
- **`created_after_reference` is `mispoint_reference`'s only constraint.** No "created
  before", no windowed constraints, no cross-column predicates — none has a teaching
  scenario demanding it.
- **Cross-column mutation.** No `mutate_cells` kind reads or writes more than one column;
  a field swap (two same-type columns exchanged) is a different mechanism shape — a
  two-column unit — left to a future family-A extension.
- **Biased resample.** `mutate_cells`'s `resample` draw is uniform over the distinct
  donor pool; a biased "far" resample (the statistical-outlier parameterization) is not a
  supported quantity kind.
- **No restore / clean verb.** The manifest is a terminal, label-grade artifact with a
  published schema, consumed by external tooling and human graders. No verb reads a
  manifest back to reconstruct clean data.
- **Trunk-only.** Corrupters run on the single-branch sanitised subset; multi-branch
  export and provenance lineage are parked, as they are for every other mode (see
  [`README.md`](README.md) § Staged roadmap).
- **No dependency on the bundle's producer.** The only inputs are the emit and the
  vendored `contract/`; fabricating a dangling-reference sentinel (the Principle #3
  exception) needs nothing upstream.
- **Reference-column drift.** `schema_drift` never renames or drops a reference column
  (a records `prop__` carrying `references` or `references_kind_column`, or a membership
  `member__<f>__kind`/`id` pair) — `DriftColumnsNonStructural` excludes them, leaving
  referential breakage entirely to the three referential operations.
- **No conformance check of its own.** Every code a defect declares is a check `validate`
  runs: `validate` implements the contract's procedure and nothing beyond it, so
  "conformant" means the same to forge and to composite. A student-facing contract lint is
  a separate verb, not designed.
- **No restore of a vanished column downstream.** A marked bundle's exports omit what the
  bundle lacks; no mode reconstructs a dropped or renamed column from `history` or from
  `defects.json` (§ The marked bundle).
- **`delete_rows` never targets `history`.** Row removal from the fixed-category table is
  `drop_events`' alone (`NonHistoryTarget`); a differing-value duplicate tick is reachable
  only by composition (`duplicate_rows` exact then `mutate_cells` on `history.value`) or
  `shift_sim_time collide` — `duplicate_rows`' `mutation` mode has no eligible `history`
  column (`history.value` is not conflict-eligible; § `duplicate_rows` — the `mutation`
  mode).
- **No interior gap within one interval.** Opening a gap in the middle of a single
  interval requires splitting a row in two — a cardinality-changing mechanism
  `distort_intervals` deliberately excludes (§ Rationale). A future need is a new mode
  with the row-count co-write, not a change to the three shipped ones.
- **No magnitude / extent knob on `distort_intervals`.** Distortion sizes are
  data-derived (midpoints); an author-tunable magnitude is a possible future optional
  field, designed only when a scenario demands it.
- **No membership-row insertion or deletion via `distort_intervals`.** Phantom intervals
  and interval removal remain `insert_rows`' (records-only today) and `delete_rows`'
  territory; `distort_intervals` never changes row counts.
- **No `history` or records-category targeting for `distort_intervals`.** Temporal
  distortion of `history` is family C's alone; `MembershipOnlyTarget` enforces the split.
- **No cross-timeline distortion.** `overlap` is defined within one member timeline;
  overlapping intervals of *different* members are legal data, not a defect.
- **Nulling `left_sim_time` stays `null_cells`' defect** (`missing_value`, with its
  C7-adjacent rules); every `distort_intervals` mode's population excludes NULL-left
  rows.

## Related

| Document | Why |
|---|---|
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles (#1 domain-agnostic, #3 the corrupter exception, #7 no invented defaults, #8 no scaffolding, #9 the base contract is not ours to extend), the boundary, vocabulary |
| [`../../contract/base-format.md`](../../contract/base-format.md) | The base format the writer regenerates and the operations break; base row identity columns and the duplicate-tick / multiplicity a corrupted bundle can carry, which the locator scheme accounts for |
| [`reader.md`](reader.md) | `Emit.query_typed` (the one faithful materialization), the typed `Sidecar` the selector reads metadata from, the `to_csv_text` codec `RowRef` renders through, and the row-order / binary-determinism caveat |
| [`conformance.md`](conformance.md) | The C1–C13, C15–C26 checks the oracles mirror and the self-check runs, C18's run cast, and the conformance-is-narrower-than-QA boundary the `none` sentinel builds on |
| [`notices.md`](notices.md) | The `column-absent-from-corrupted-bundle`, `elected-key-duplicate` and `window-key-duplicate` notices a mode emits on a marked bundle, and `reference-unrenderable` |
| [`dimensional.md`](dimensional.md), [`source.md`](source.md), [`streaming.md`](streaming.md), [`base.md`](base.md), [`incremental.md`](incremental.md) | Each mode's sites, results and strict sites over a marked bundle |
| [`derivations.md`](derivations.md) | The row-state-events fold: a duplicated record's n rows yield n·(1 + U + D) events in every projection |
| [`defect-visibility.md`](defect-visibility.md) | Where each declared defect is visible in each export mode — the grader's table — and the real-emit check of it |
| [`key-election.md`](key-election.md) | How every mode renders a reference to an orphaned id: the cell, then the translated order ending in the recorded orphan key |
| [`../migrations/corrupted-bundle-exports.md`](../migrations/corrupted-bundle-exports.md) | What a consumer of corrupted-bundle exports reads |
| [`../migrations/defects-json-5.md`](../migrations/defects-json-5.md) | What a reader of `defects.json` version 4 meets in version 5 |
| [`../migrations/typed-values-and-defects-json-4.md`](../migrations/typed-values-and-defects-json-4.md) | What a consumer of `defects.json` version 4 and of typed values reads |
| [`declared-types.md`](declared-types.md) | How a column of any declared type is cast, carried and written back |
| [`row-predicates.md`](row-predicates.md), [`selection-spine.md`](selection-spine.md) | The grammar, rendering and value check `where` shares with the exports |
| [`../recipes/README.md`](../recipes/README.md) § Corrupters | The 29 corrupt recipes on the bed world, each with its lesson |
| [`config-docstrings.md`](config-docstrings.md) | The three-channel docstring convention the corrupter config models adopt |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Stage 4 corrupter inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
