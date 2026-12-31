# Base Exporter

**Status:** Implemented. Code is the contract — see
[`exporters/base/`](../../src/fabulexa_forge/exporters/base/)
(`plan.py`, `renders.py`, `engine.py`),
[`derivations/state_at.py`](../../src/fabulexa_forge/derivations/state_at.py),
[`exporters/edge_render.py`](../../src/fabulexa_forge/exporters/edge_render.py),
[`config/models.py`](../../src/fabulexa_forge/config/models.py) (`BaseConfig`), and
[`tests/exporters/base/`](../../tests/exporters/base/),
[`tests/config/test_base_config.py`](../../tests/config/test_base_config.py),
[`tests/recipes/test_base_recipes.py`](../../tests/recipes/test_base_recipes.py),
[`tests/integration/test_corrupt_base.py`](../../tests/integration/test_corrupt_base.py).
Public API: [`exporters/base/engine.py`](../../src/fabulexa_forge/exporters/base/engine.py)
(`export_base`, `build_base_query_specs`) and
[`exporters/base/plan.py`](../../src/fabulexa_forge/exporters/base/plan.py)
(`build_base_plan`).

The `mode: base` exporter renders the emit as a flat single-branch projection: one
row per record, reconstituted to current state — or to an as-of-T state — with no
declared-table grammar and no audit log. Every output table is the state-at
reconstruction of one records kind, materialized as a table. Where source hands the
consumer an app-database schema (thing tables plus an audit log) and dimensional
hands over a reconstructed star, base hands over the already-merged answer: the flat
current-truth table an incremental-ETL author is building. It reads the same emit as the other
modes and composes three things as its whole engine — the state-at resident for every
reconstructed value and the row's own key cells, the shared edge render for every
reference column, and, under `include_origin`, the origin relation for the
creation-constant labels `origin` / `origin_number` — and introduces no point-in-time
reconstruction of its own.

Each table presents both encodings of every identity the base layer carries: the
id-space `record_id` and reference id it has always emitted, and the index-space
integer key beside it. The integer key is the merge key incremental-ETL and SCD-2
lessons are written against; the opaque id alone is the wrong shape to teach them.

```
records__<kind>  ─┐
history          ─┼─▶  state-at resident  ─▶  values + own key cells ─┐
                 │      end-of-tape   (tape's end: the records cells)  │
                 │      horizon T+1   (slice_at: T → as-of-T)          ├─▶ flat <kind> table
                 │      window end_ns (incremental → per-window)       │   (one row/records row)
                 └─────────────────────────────────────────────        │
records__<kind>  ───▶  origin relation ─▶ origin, origin_number ──────┤
                       (include_origin only; LEFT JOIN on record_id,  │
                        horizon-free)                                 │
records__<target>───▶  shared edge render ─▶ prop__<p>, <p>_key ──────┘
 + orphan_keys          (cell site at the tape's end; translated
                         order at an earlier horizon)
```

---

## Surface

| Module | Owns |
|---|---|
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | `ExportConfig.mode: Literal["dimensional", "source", "base"]`, `ExportConfig.base: BaseConfig \| None`; `BaseConfig` (`exclude` — one list of kind names — `rename`, `render`, `slice_at`, `declare_keys`) and its parse-time validators; the `mode_section_matches` `base` arm and the `base_slice_at_excludes_incremental` cross-field rule |
| [`exporters/base/plan.py`](../../src/fabulexa_forge/exporters/base/plan.py) | `BaseTableSpec`, `BasePlan`, `ReferenceKey`; `build_base_plan` — kind enumeration from the registries (no classification), `exclude`, operational presentation defaults, `rename` resolution, the `slice_only` omission with its notices, each reference edge resolved over its declared targets, and the collision and reserved-name checks over the key identities as well as the state-at ones |
| [`exporters/base/renders.py`](../../src/fabulexa_forge/exporters/base/renders.py) | `build_base_render_sql` — composes the state-at derivation at a horizon (carrying the row's own `record_index` and, at the tape's end, its `ref_index__<p>` cells), the origin relation, and one shared edge render per reference column at the same horizon, wraps them with base's presentation (lifecycle wallclock-or-raw-ns, cast-back to sidecar types, rename projection, key-column emission order) under the records render's total `ORDER BY`; `build_base_unrenderable_sites` — the reference columns whose rendering can reach NULL, for the `reference-unrenderable` count |
| [`exporters/base/engine.py`](../../src/fabulexa_forge/exporters/base/engine.py) | `export_base`, `build_base_query_specs` — plan → per-kind render at one resolved horizon → dispatch to the shared writer. `build_base_query_specs` is the pure compile surface the full-export leaf and the incremental driver's `base` branch both call |
| [`derivations/state_at.py`](../../src/fabulexa_forge/derivations/state_at.py) | `build_state_at_sql`, `build_state_at_end_sql`, `STATE_AT_COLUMNS` — the point-in-time reconstruction supplying every base value; owned by [`derivations.md`](derivations.md) § The state-at derivation |
| [`exporters/edge_render.py`](../../src/fabulexa_forge/exporters/edge_render.py) | `build_edge_render`, `report_unrenderable_references` — the shared reference rendering every `prop__<p>` value column and `<p>_key` edge key goes through, and the `reference-unrenderable` notice; owned by [`key-election.md`](key-election.md) |
| [`exporters/slice_only.py`](../../src/fabulexa_forge/exporters/slice_only.py) | `is_slice_only` — the cross-mode omission predicate base's plan scans per column; owned by [`slice-only.md`](slice-only.md) |
| [`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py) · [`exporters/reserved_names.py`](../../src/fabulexa_forge/exporters/reserved_names.py) | The mode-neutral compiled-table shape + full-export write dispatch, and the cross-mode bookkeeping-name check base's reserved-name enforcement calls |
| [`errors.py`](../../src/fabulexa_forge/errors.py) | The `Base*` error hierarchy (`ExportError` subclasses) |
| [`cli.py`](../../src/fabulexa_forge/cli.py) · [`incremental/driver.py`](../../src/fabulexa_forge/incremental/driver.py) | `cmd_export` dispatches `mode: base` to `export_base`; the driver dispatches a windowed `mode: base` compile to `build_base_query_specs` |

## Boundary

- **Input.** An open `Emit` (trunk-only — sole branch), a validated `ExportConfig`
  with `mode: base`, the resolved `EffectiveAnchor` **or `None`** (base does not
  require one), the `fmt`, and an optional `Window` for an incremental invocation.
- **Output.** Per `fmt`: one `<table>.csv` per surviving records kind into the output
  directory, or one typed table per kind in a single `.duckdb` file — both through the
  shared writer dispatch (`exporters/query_spec.py`). A zero-row table is still emitted.
- **Reader-first; no base-table SQL authored directly.** Every base read is the
  derivations-layer state-at fold composed over reader relations — the mode wraps that
  relation, never hand-writes `FROM records__…` or `FROM history`.
- **Forbidden imports.** `exporters.base` never imports `exporters.dimensional`,
  `exporters.source`, or `exporters.streaming`, and none imports it back — the mode
  packages are independent leaves composing only the reader, the derivations layer,
  and the mode-neutral `exporters.query_spec` / `exporters.reserved_names` modules. No
  dependency on the bundle's producer; the vendored `contract/` is the only coupling.

## Semantics

### The flat projection

Base declares nothing and reshapes nothing: every records-category kind in the
sidecar maps to exactly one flat output table, in sidecar table-declaration order.
There is no declared-table grammar and no membership, junction, event-log, or fact
table; a kind is a key of the sidecar's `types` or `engine_kinds` registry. A kind's
table opens with its self key, then carries the `STATE_AT_COLUMNS` prefix
(`record_id`, `created_sim_time`, `active`, `deactivated_at`), then `presentation_id`
when the kind carries it, then `origin` and `origin_number` under `include_origin`,
then one `prop__<p>` per
surviving property in sidecar column-declaration order — a fixed reference followed by
its edge key `<p>_key`, an any-kind reference by `ref_kind__<p>` then `<p>_key`
(§ Record-index key columns). Each value column other than `origin` /
`origin_number` is a state-at reconstruction at the chosen horizon. At the tape's end
every value column reads the row's own records cell, tracked columns included: the
records table is the bundle's statement of every value at the tape's end. Before the
tape's end a tracked property carries its most-recent `history.value` at-or-before the
horizon (`NULL` when no history precedes it), and an untracked property carries its
current records value (the declared temporal-honesty exception every state-at consumer
shares). An any-kind reference's pair is state-at's: at the tape's end, or for an
untracked one, the records pair verbatim; before it, a tracked one's `<kind>:<id>`
history value split at its first colon ([`derivations.md`](derivations.md) § The
state-at derivation). Engine-written columns (`state__<L>`, `run__<L>`,
`entered__<L>`, capacity, booking, parent links) are properties like any other.

**`origin` and `origin_number`** ship only under `base: {include_origin: true}`:
by default no table has either, and a `rename`, `descriptions` or `render` key naming
one is refused (`BaseOriginNotIncluded`); the rule and its reason are [`origin-columns.md`](origin-columns.md)'s. When on,
they come from the **origin relation** — the distinct
`(record_id, origin, origin_number)` of the kind's records rows on the branch,
`LEFT JOIN`ed on `record_id`, one row per record — not from state-at. They are
creation-constant, so they need no horizon: identical at every horizon at which the
row exists. They ship verbatim and renameable (rename keys `origin`, `origin_number`),
and like every carried column — `ref_kind__<p>` included — each carries the provenance
`(records__<kind>, <column>)` under its output name; the computed key columns carry
none.

**Edge cases.** A lifecycle never started on a record reconstructs `prop__state__<L>`
`NULL` and `prop__run__<L>` `0` at every horizon before its start — the contract's
value, never filtered. A kind with zero rows still ships its flat table, empty: the
table set is fixed by the scenario in every emit and slice, so an output's shape never
depends on rows.

### Three horizons (tape's end · `slice_at: T` · window end)

The plan is time-agnostic; the horizon is supplied at render. `build_base_query_specs`
resolves exactly one horizon per invocation:

| Selector | Horizon | State-at entry point | Output |
|---|---|---|---|
| No `slice_at`, no `incremental` | Tape's end (structural, no horizon computed) | `build_state_at_end_sql` | One current-state full table per kind |
| `slice_at: T` (full export) | `T + 1` (exclusive; inclusive of events at T) | `build_state_at_sql(horizon_ns=T+1)`; the tape's end when `T + 1` passes the emit's `slice_at` | One as-of-T full table per kind |
| `incremental` (`--next` / `--from` / `--to`) | Each window's `end_ns` | `build_state_at_sql(horizon_ns=end_ns)`; the tape's end when `end_ns` passes the emit's `slice_at` | One full-table snapshot per kind per window |

`slice_at: T` is **inclusive of T** — an event at exactly `sim_time == T` is reflected,
so the exclusive state-at horizon is `T + 1`. `slice_at` and `incremental` are mutually
exclusive (§ Validation Rules). A windowed spec's `write_mode` is `'replace'` (every
table snapshot-delivered at the window horizon, exactly as source's windowed
`state` render); a full or sliced spec's is `'create'`.

**A horizon past the emit's `slice_at` is the tape's end.** The sole branch's
`slice_at` is where the bundle's two statements meet: the records cells state every
value there, `history` states how each tracked value got there. A horizon past it
(`_render_horizon`) renders exactly the tape's end: every value column its own records
cell, every reference a cell site (§ Record-index key columns). A horizon at or below
it renders the `history` as-of value, which on a conformant emit equals the cell at the
tape's end (the contract's C6). The two agree on every conformant emit; on a corrupted
bundle they show different defects: a nulled or mutated tracked records cell shows at
the tape's end, a damaged `history` row at the horizons after it. A tracked column with
no series — renamed by `schema_drift` — reads its cell at the tape's end on any bundle
and is `NULL` before it. A drip window whose end passes `slice_at` reads the cells; an
earlier window reads `history`. A base window composes state-at at the window's horizon
directly, never the truncated presenter, so its cells at the tape's end come from
state-at's rule and `_render_horizon`
([`derivations.md`](derivations.md) § The state-at derivation;
[`defect-visibility.md`](defect-visibility.md) § The four rules).

### Lifecycle and mutation columns at a horizon

`active` and `deactivated_at` are horizon-rendered from the spine: a record deactivated
*after* the horizon shows `active = true`, `deactivated_at = NULL`. Deactivation is a
spine fact, not a `history` row — the end-of-tape entry point is used for current state
precisely so it is never mis-cleared against `history` alone. `created_sim_time` is
carried; a record created at-or-after the horizon is **absent** (state-at filters
`created_sim_time < horizon`), never present-with-nulls. `last_mutation_sim_time` (and
any `updated_at`) is **not emitted**: a past-horizon mutation time is not faithfully
reconstructible (an untracked write advances it leaving no history), so base omits the
column rather than fabricate or understate it — the same deviation source's snapshot
delivery makes, and `STATE_AT_COLUMNS` already excludes it.

### Record-index key columns

Every emitted table carries exactly one **self key** — the record's own
`record_index` — and one **edge key** per surviving reference property — the
referenced record's `record_index`. A *surviving reference property* is a
`prop__<p>` column of the kind that carries a sidecar `references` target (a **fixed**
reference) or a `references_kinds` list (an **any-kind** reference), and is not
omitted by the `slice_only` policy.

**The self key reads the row's own cell.** The self key is the records row's own
`record_index`, carried through the state-at resident's `record_identity` projection
at every horizon — never joined — so a table's rows are the emit's rows, each with the
key it carries. A duplicated record whose copies carry different `record_index`
values exports one row per copy, each with its own key.

**An edge key is a cell at the tape's end and a translation before it.** Every edge key
and every `prop__<p>` value column renders through the shared edge render
([`key-election.md`](key-election.md) § Rendering a reference: cell sites and translated sites), over
the kind the reference names among its **declared targets** — the `references` kind
of a fixed reference, or, for an any-kind reference, the kind the row's
`ref_kind__<p>` names over the property's `references_kinds`.

- **At the tape's end** (no horizon, or one past the emit's `slice_at`) the edge's own
  records row is the bundle's statement of the edge: `<p>_key` reads the row's
  `ref_index__<p>` cell and `prop__<p>` its `prop__<p>` cell (a cell site), on every
  bundle. Under a target's `presentation_id` election the value column translates,
  because the bundle carries no presentation cell for an edge.
- **At an earlier horizon** (`slice_at: T` before the tape's end, and every window
  ending at or before `slice_at`) the physical `ref_index__<p>` holds the target's
  index at the emit's own slice, not at the horizon, so the key translates the
  horizon-reconstructed id (a translated site): the target's least key at the horizon,
  else a later record's own key at the emit's tape's end, else the key a corrupt run
  recorded for the orphaned id, else `NULL`. `<p>_key` is `record_index` for every
  target, typed `BIGINT`; the value column takes each target's elected surface in its
  rendered type, and under a `record_id` surface it is the reconstructed id itself.

On a conformant emit the cell equals the translation (the contract's C17), so the two
sites give one value and the choice is visible only on a corrupted bundle.

**Both encodings ship, and the pair is not redundant.** The id-space column and the
key column are the bundle's two encodings of one edge, and a corrupted bundle can make
them disagree; emitting only the index would discard the id the base layer carries,
which faithful reshaping forbids (Principle #3).

| Condition | id column (`<p>`) | key column (`<p>_key`) |
|---|---|---|
| Property absent on the record | NULL | NULL |
| Reference names a record created before the horizon | the id | that record's `record_index` |
| Reference names a record created after the horizon (a horizon before the tape's end) | the id | that record's own `record_index`: a real key that joins no row at that horizon |
| Reference names no record — a deleted target or a dangle | the id | at the tape's end the row's `ref_index__<p>` cell; before it the orphan key the corrupt run recorded — the deleted record's old index, or `-(n+1)` for a dangle (`-1` for the run's first sentinel). The two are equal by the corrupter's construction ([`corrupters.md`](corrupters.md)) |
| Reference names no record and no corrupt run recorded a key (a hand-edited or unmarked bundle) | the id | the row's `ref_index__<p>` cell at the tape's end; `NULL` before it, counted by `reference-unrenderable` |
| Any-kind reference whose kind column names a kind outside the declared targets (a corrupted cell) | the id verbatim under a `VARCHAR` value column; `NULL` when the value column's plan-fixed type cannot hold it | `NULL`, counted by `reference-unrenderable` |
| Any-kind reference with an empty `references_kinds` | the id verbatim (`NULL` on a conformant emit) | a typed `NULL` `BIGINT` |

An any-kind edge resolves exactly like a fixed one — one value per spine row — and
carries three columns, `prop__<p>`, `ref_kind__<p>`, `<p>_key`, in that order. The kind column is what makes the key readable, so it
always ships with the key; its value is state-at's and renames under the key
`ref_kind__<p>`. The id-space value column's type follows the rendered-type rule over
the declared targets' elected surfaces ([`key-election.md`](key-election.md)
§ Referencing columns over declared targets).

A target record **deactivated** before the horizon still resolves: the identity
relations a translated key joins filter on creation time only, so a deactivated record
remains a legal reference target and filtering it out would manufacture a dangling
edge the base layer does not contain.

**Density survives every horizon.** At any horizon a kind's emitted self keys are
exactly the integers `0 .. n-1` for that table's row count, because the surviving
set is always a creation-order prefix. Values are projected verbatim; nothing is
renumbered. This is what makes the self key a merge key rather than a row number — a
record carries the same integer at every horizon, in every window of an incremental
run, and in every emit of its branch, so two exports of the same branch are
comparable on it. Renumbering to close a gap would destroy exactly that
comparability. Density is inherited from the emit, never enforced: base asserts no
`0 .. n-1` check, and a corrupted emit whose index set is perforated or repeated
surfaces those values verbatim — the gap or repeat *is* the defect.

**Horizon binding.** The edge renders and the value relation composing one output
table are composed at one horizon, matching the horizon the values were
reconstructed at (§ Three horizons). A mismatch would silently resolve edges against
the wrong population.

| Selector | Edge site |
|---|---|
| No `slice_at`, no `incremental` | Cell site — the row's own cells |
| `slice_at: T` (full export) | Translated at `T + 1`; a cell site when `T + 1` passes the emit's `slice_at` |
| `incremental` window | Translated at the window's `end_ns`; a cell site when `end_ns` passes the emit's `slice_at` |

**Naming.** The self key defaults to `<kind>_key` and an edge key to `<p>_key`, both
overridable through `rename` keyed on the contract identity — `record_index` and
`ref_index__<p>` respectively (§ Presentation, typing, and ordering). Two derivation
choices are load-bearing. The self key is named from the records **kind**, not the
post-`rename` output table name: deriving it from the table name would make the
default depend on whether a `rename` entry applied first, a resolution-order
dependency with no upside. An edge key is named from the **property**, not the
target kind: two properties on one kind may reference the same target —
`referring_doctor` and `attending_doctor` both landing on `doctor` — and naming from
the target would collide them into one name.

**Emission order and typing.** The self key is the table's **first** column, ahead of
`id` — surrogate-first is the convention the merge lesson teaches. Each edge key
immediately follows **its own** id-space column, mirroring the way the base format
interleaves each `ref_index__<name>` after its `prop__<name>`. Every other column
keeps its position. Both families are `BIGINT`, projected verbatim from
`record_index`, which the format pins `BIGINT NOT NULL`; a self key is never NULL,
while an edge key is nullable — its nullability comes from the outer join, not from
the source column.

**An omitted property omits its key.** A `slice_only` reference property
is dropped from base output (§ The `slice_only` omission) and its edge key goes with
it. This is required, not incidental: the export-wide policy forbids any output value
from deriving from a `slice_only` column's value, and an edge key derived from an
omitted property's reconstructed value would be exactly that. The disappearance is
covered by that property's existing per-column omission notice, not separately
announced.

**An excluded target kind keeps its key.** If a reference property's target kind is
`exclude`d from the export, the edge key is still emitted, matching the id-space
column's behavior exactly: base emits `prop__<p>` pointing at a kind the author
excluded. An any-kind key renders over every declared target whether or not
`exclude` drops that target's table. Suppressing one encoding but not the other would make the pair disagree
about what the export contains, and the author who excluded the kind is the one who
chose the dangling edge.

### Elected identity surfaces

The index keys above always ship; which id-space *value* surface ships beside
them is the cross-mode key-election surface's contract
([`key-election.md`](key-election.md) § Rendering: base). In brief: under a
config `keys` election, a table's own `presentation_id` election renders the
elected value in the id-space slot (rename key `presentation_id`, the
standalone payload column absorbed), a `record_index` election drops the
id-space self column (`<kind>_key` *is* the election), and each edge's
`prop__<p>` value column follows its *target* kind's election beside the
always-on `<p>_key` — the two axes independent. An any-kind value column renders each
row in the surface of the kind that row names, and is dropped only when its
`references_kinds` is non-empty and every declared target elects `record_index`: the
value would repeat `<p>_key`, and `ref_kind__<p>` with `<p>_key` still ship. The election's gates
(`ElectionKindUnknown`, `ElectionPresentationUndeclared`) run once when the
invocation resolves its `keys` block; before any write, each table electing a
non-`record_id` surface has its self identity guarded as a bijection on
`record_id` over the whole kind — one table, one identity surface. On an unmarked
bundle a breach refuses (`ElectedKeyDuplicate`). On a marked bundle — a
`presentation_id` nulled, mutated or duplicated-then-mutated by a corrupt run — it
draws one `elected-key-duplicate` [notice](notices.md) in source's text, labelled
by the table and its identity column (`customer.id`), and the export proceeds: the
table's identity column renders each row's own key (`NULL` stays `NULL`; a
duplicated record's copies keep their own), and every translated site renders the
record's least key ([`key-election.md`](key-election.md) § The elected-key
uniqueness guard).
Absent the `keys` block, every table carries the `<kind>_key` / `id` /
`prop__<p>` / `<p>_key` shape this doc states.

### The `slice_only` omission

Base auto-projects a kind's full property set — a flat projection has no author-named
column reads — so it enforces the export-wide `slice_only` invariant by **omission with
a notice**, the source-style shape. A `temporal_class: slice_only`
`prop__<p>` column is dropped from the flat table, emitting one `slice-only-column-omitted`
notice per surviving kind × column, in kind order then sidecar column order, before any
data is written. Omission is column-projection-only — a kind whose every property
is `slice_only` still renders its identity and lifecycle columns; omission never
suppresses a table. A `rename` naming an omitted
column is a config error (`BaseRenameSliceOnly`), the rename being unsatisfiable rather
than silently ignored. Base decides *how* it enforces the policy, never *whether*
([`slice-only.md`](slice-only.md)).

### Presentation, typing, and ordering

Output table names default to the prefix-stripped kind (`records__customer` →
`customer`) and `record_id → id`, the operational presentation posture base shares with
source; the key columns' `<kind>_key` / `<p>_key` defaults are the same posture applied
to the same kind of column, and it is the name the merge lesson is written against.
All are overridable via `rename` (`name` for the table, a `columns` entry keyed
on the pre-default column identity — `record_id`, `presentation_id`,
`created_sim_time`, `active`, `deactivated_at`, `prop__<p>`, `record_index`,
`ref_index__<p>` — for a column). The key identities join the domain a `rename.columns`
key is validated against, so a typo fails at load rather than silently doing nothing.
Data columns
(`prop__<p>`, `presentation_id`) are read from the state-at resident's codec VARCHAR
after-image in their declared sidecar types, so base delivers a typed table, not an
all-string one; `record_id` and `active` pass through verbatim. Lifecycle timestamps
render wallclock through the shared `render_anchor_temporal_expr` when an anchor
resolves and stay raw sim-time `BIGINT` when it is `None` — base carries **no anchor
conditional of its own**, since the renderer already handles `anchor=None`. Which
columns are lifecycle timestamps is the reader's answer: base reads the
instant-carrying structural columns of the `records` category off the
structural-temporal surface ([`reader.md`](reader.md) § The structural-temporal
surface). The render iterates the state-at relation's columns, and that projection
carries no `last_mutation_sim_time`, so that member of the set has nothing to match
here (§ Lifecycle and mutation columns at a horizon). Ordering is
`(created_sim_time, record_id)` over raw ns keys, never rendered timestamps, then every
output column by select-list position, ascending, `NULLS FIRST`
(`_sql.records_render_order_by_sql`, shared with source's `state` render). On a
conformant emit the key is total and the tail is never reached; a corrupted bundle's
copies of one `record_id` order by their output values, so copies equal on every
column are byte-identical and any physical row order gives the same bytes.

**Determinism and memory.** CSV output is byte-identical across runs; DuckDB output is
content-identical — the same tables, column names, types, and rows in the same order —
not file-byte-identical. Peak resident memory scales with the DuckDB threads the emit
connection runs, capped at 4 by default, and DuckDB's own share is bounded by the
reader's memory limit, 3 GiB by default, past which it spills —
`FABULEXA_FORGE_DUCKDB_THREADS` and `FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT` are the
levers on a memory-constrained host ([`reader.md`](reader.md) § DuckDB resources).
Measured at the defaults (THP `madvise`, forge `ed6a2f8f`, emit `65e40fad5`), a base
export at the tape's end peaks at 0.60 GiB on the security-logs emit and 0.37 GiB on nhs,
and at most 0.80 GiB and 0.44 GiB on their bundles corrupted by the shipped and
every-operation configs. The column tail of the copy order runs only on a records table
that repeats a `record_id`, so a clean emit's base export carries none of it. Earlier
measurements (2026-12-13 and before) put each window of a drip near its one-shot (at most
1.13 GiB and 0.86 GiB), and reading the tape's end from the cells, with no `history`
join, put nhs's peak at 0.42 GiB against 0.54 GiB through the join.

**Render elections.** A per-table entry in `base.render` — `{table, render}`,
keyed on `table`, disjoint across entries, the same posture the mode's
`rename` list uses — carries the unified property-first `render` map: a bare
scalar elects a lifecycle timestamp's rendering (`created_sim_time` → `date`,
say); the typed forms address `prop__<p>` payload columns —
`{date_parse: "<format>"}` (a VARCHAR temporal string, rendered as its
format's denoted type), `{instant: <election>}` (a BIGINT sim-instant in any of the formats of
[`date-formats.md`](date-formats.md)),
`{decimal: [p, s]}` (DOUBLE → exact `DECIMAL`), `{json_keys: {…}}`
(a JSON column published by named keys, or with named numbers rounded;
[`json-keys.md`](json-keys.md)). The map is keyed on the same pre-default
column identities `rename.columns` uses, and each entry re-renders the
projected column in place. A bare-shorthand key must name an
instant-carrying structural column of the `records` category the render
actually emits — `last_mutation_sim_time` is outside the domain, the same
exclusion `rename` already makes for it (`RenderKeyResolves`,
[`temporal-elections.md`](temporal-elections.md) § Validation Rules); the
typed forms' key domains and source-type gates are the value elections'
([`value-rendering-elections.md`](value-rendering-elections.md) § The
unified render map). `duration` and `bool_parse` are not among them: a base config that names
either is refused at load. A `date_parse` source reads its declared type directly
from the sidecar and must not be `slice_only` (`DateParseSourceColumn`,
[`temporal-elections.md`](temporal-elections.md)).

### Corrupter composition

A base export over a corrupted emit surfaces the corrupter's declared defects unchanged
and manufactures none (Principle #3), by construction — no corrupter-aware branch
exists beyond the marked-bundle rules below, which read the marker only where a map
entry fails to resolve, where an elected key is not one-to-one, and where a translated
reference looks up a recorded orphan key. Base reads each data column in its sidecar type. A
corrupted `history.value` that is still a value of that type surfaces *in* the reconstructed
value; one that is not renders `NULL`, counted by `history-value-uncastable`, and never fails
the export ([`declared-types.md`](declared-types.md) § Reading a `history` value).

The key columns rest on the composition holding in two further ways, both by
construction. **Reference-rewriting operations co-write coherent pairs, and orphaning
operations keep the key** — a dangled edge writes a sentinel id beside the index
`-(n+1)`, a mispointed edge writes the donor's id beside the donor's real index, a
deleted target leaves every inbound `ref_index__<p>` cell holding its old index, and
`corrupt` records each orphaned id's keys in the bundle's `forge_corruption` member
([`corrupters.md`](corrupters.md)). So the cell at the tape's end and the recorded
orphan key at an earlier horizon are the same integer, and a dangling edge key renders
the key the defect's `orphan_key` names in `defects.json` at every horizon.
**Row-set operations leave every join one-to-one** — the self key and the tape's-end
cells are each copy's own, read from its row; every identity relation a translated
key joins is one row per `record_id` (the record's least key); deletion and insertion
never reuse an id or an index, and the gaps they leave surface verbatim (§ Record-index
key columns). The origin relation is `DISTINCT` over `(record_id, origin,
origin_number)`, identity columns no corrupter operation writes and a copy carries
verbatim ([`corrupters.md`](corrupters.md) § Invariants), so a duplicated row's copies
collapse there and the join is one row per `record_id`.

### Over a corrupted bundle

A bundle `corrupt` wrote is **marked**: its `base.json` carries a top-level
`forge_corruption` member ([`corrupters.md`](corrupters.md) § The marked bundle). Base
reads its output columns from the sidecar, so a column a corrupt run dropped is simply
absent and a renamed one exports under the bundle's spelling. Only base's per-column
maps name columns. On a marked bundle a map entry naming a column the kind's records
table lacks is dropped, the rest of the map applies, and one
`column-absent-from-corrupted-bundle` [notice](notices.md) names it; on an unmarked
bundle the same entry raises `BaseRenameUnresolved` or the render rule.

| Config site | Site label | Result |
|---|---|---|
| `rename[].columns` key | `base rename for table '<t>' (columns)` | `the entry is dropped; the rest of the map applies` |
| `rename[].descriptions` key | `base rename for table '<t>' (descriptions)` | `the entry is dropped; the rest of the map applies` |
| `render[].render` key | `base render for table '<t>' (render)` | `the entry is dropped; the rest of the map applies` |

`<t>` and the notice's bundle table are both the entry's `records__<kind>`; the column
is the config's spelling (`prop__…`). `rename[].table`, `render[].table` and `exclude`
name kinds, which no corrupter operation removes, and are strict on every bundle.

**What a corrupted bundle shows.** The rules of this doc are bundle-agnostic; on a
corrupted bundle they put each declared defect where base exports it
([`defect-visibility.md`](defect-visibility.md) § The defect × mode table):

- A nulled or mutated records cell and a tracked column renamed away from its series
  show at the tape's end, the row's own cell — an untracked column's at every horizon
  (§ Three horizons).
- A damaged `history` row — a nulled, mutated, dropped, frozen, shifted or collided
  change — shows at the horizons after it, until the series' next row; the tape's end
  reads the cells, so a damaged tail shows at a horizon after the damage and not at
  the tape's end.
- A duplicated records row exports one output row per copy at every horizon, each with
  its own cells and its own keys; a phantom row exports at the tape's end.
- An orphaned reference renders, in `<p>_key` and in a `record_index` or
  `presentation_id` value column, exactly the key the defect's `orphan_key` names in
  `defects.json`; `prop__<p>` under a `record_id` surface carries the id (§ Record-index
  key columns).
- An elected key the corrupt run nulled, mutated or duplicated draws
  `elected-key-duplicate` and exports (§ Elected identity surfaces).
- Base exports no membership table, so a membership defect shows in base nowhere
  ([`defect-visibility.md`](defect-visibility.md) § Visibility scope).

**The `reference-unrenderable` notice.** A reference column whose type cannot hold an id
no step of the translated order resolves renders `NULL` there and draws one
`reference-unrenderable` [notice](notices.md) per (table, column), with the row count,
the column's surface and its target kinds. It is counted per compile — every window its
own — after the compile and before any data is written, in table order then output
column order, and it changes neither the output nor the exit status. Its cases are an
orphan no corrupt run recorded (an unmarked or hand-edited bundle, or a marker written
before `corrupt` recorded orphan keys), a kind cell outside the declared targets, a
member kind nulled over several targets, and a dangle under a `presentation_id` type
`corrupt` cannot mint a key in ([`key-election.md`](key-election.md) § Rendering a reference: cell sites and translated sites). Its text ends
with the remedy `Elect record_id for <kind> to render them verbatim`; on a `<p>_key`
column, which is `record_index` whatever the election, that remedy shows the ids in the
`prop__<p>` value column beside it.

No output file carries `forge_corruption`. One example line, a `rename` for
`records__patient` whose `columns` names `prop__name` over a bundle that dropped it:

`notice: table 'records__patient': column 'prop__name' is named by base rename for table 'records__patient' (columns) but is absent from this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it); the entry is dropped; the rest of the map applies`

## Invariants

1. **Records-only flat grain.** Base emits exactly one flat table per surviving records
   kind and nothing else — no membership, junction, fact, or CDC table.
2. **Three compositions are the whole engine.** Every reconstructed base value is a
   state-at reconstruction at some horizon (tape's end, `T + 1`, or a window end),
   every reference column is a shared edge render at that same horizon, and the
   creation-constant labels `origin` / `origin_number`, under `include_origin`, come
   from the origin relation;
   base writes no independent point-in-time path.
3. **One inclusive horizon per full export.** `slice_at: T` reflects every event with
   `sim_time ≤ T` and nothing after; the exclusive state-at horizon is `T + 1`.
   Current-state uses the structural end-of-tape entry point, never a horizon cleared
   against `history` alone, and a horizon past the emit's `slice_at` is the tape's end.
4. **`slice_only` enforcement is omit-with-notice.** Base inherits the export-wide
   invariant and chooses omission; omission is column-projection-only and never
   suppresses a table. No output column — key columns included — derives from a
   `slice_only` column's value.
5. **Faithful reshaping.** Every value traces to a base-layer value or a deterministic
   recoding (a cast, a horizon mask, a wallclock render); base fabricates nothing, and a
   corrupted emit surfaces its declared defects unchanged. An orphaned reference renders
   the key the corrupt run recorded, a value the bundle carries.
6. **The tape's end reads the records cells.** At the tape's end every value column is
   the row's own records cell and every edge key its own `ref_index__<p>` cell; before
   it, tracked values are `history`'s as-of values and edge keys translate.
7. **Anchor optional, single, shared.** Base renders wallclock through the one resolved
   effective anchor or emits raw ns; it never resolves a second anchor and never requires
   one.
8. **Determinism.** Same emit + export config + code version → identical output, including
   the notice sequence, and a duplicated record's copies take one order whatever the
   emit's physical row order.
9. **`slice_at` ⊕ `incremental`.** A base config carries at most one temporal selector;
   the two together are a load-time error.
10. **Reserved names are enforced always-on.** No resolved output table name is a
   bookkeeping name (`_export_meta` / `_export_windows`), and no output column name
   is `last_mutation_sim_time` — checked
   at plan build over every export (full included), so a full export and a later
   `--next` on the same target agree.
11. **Every surviving reference ships its key.** A surviving reference property emits
    its index-space key beside its id-space column, and an any-kind one its kind column
    between them. The id-space value column is dropped only when it would repeat the
    key — every declared target electing `record_index`.
12. **An edge key reads its cell only at the tape's end.** A physical `ref_index__<p>`
    cell is read only where it states the edge at the render's horizon — the tape's
    end; at every earlier horizon the key translates the reconstructed id.
13. **One horizon per table.** The value relation and every key relation composed into
    one output table are composed at the same horizon.
14. **Density under every horizon, inherited — never enforced.** Over a conformant emit a
    table's self keys are exactly `0 .. n-1` for its row count, at every horizon, and
    nothing is renumbered. The property follows from the emit's dense `record_index` and
    the creation-order-prefix filter; it is not a check base performs, so a corrupted
    emit's perforated or repeated indexes surface verbatim.
15. **Creation-time filtering only.** Key resolution filters targets on creation time and
    never on `active`.
16. **Joins preserve row count.** Composing the edge renders and the origin relation
    neither adds nor drops output rows — base's row set is the state-at spine's, exactly,
    one output row per records row. Every relation a translated key joins is one row per
    `record_id`, and the origin relation is distinct over identity columns a duplicated
    `record_id` carries identically, so every join is at most one-to-one per spine row.
17. **Referencing columns resolve over declared targets.** The kinds an edge can name
    come from the sidecar's `references` / `references_kinds`, never from which tables
    exist or from data.
18. **A corrupted bundle exports best-effort.** On a marked bundle a `rename` `columns`
    or `descriptions` entry, or a `render` entry, naming a column the kind's records
    table lacks is dropped with one `column-absent-from-corrupted-bundle` notice, and
    the rest of the map applies; on an unmarked bundle it raises. `rename[].table`,
    `render[].table` and `exclude` are strict on every bundle (§ Over a corrupted
    bundle). An elected-key breach on a marked bundle is a notice, and
    `reference-unrenderable` never changes output or exit status.

## Validation Rules

Field shapes are defined by the Pydantic grammar in
[`config/models.py`](../../src/fabulexa_forge/config/models.py) (`BaseConfig`,
`ExportConfig`); business-rule message text is owned by
[`exporters/base/plan.py`](../../src/fabulexa_forge/exporters/base/plan.py). The rules
below state *what* is rejected and *when*.

**Parse-time (Pydantic).**

| Validator | Rejects |
|---|---|
| `at_least_one_field` (`BaseConfig`) | A present `base:` block setting no field (`model_fields_set` empty) — a bare `base: {}` is rejected; omit the section for a bare current-state dump |
| `slice_at_non_negative` (`BaseConfig`) | A negative `slice_at` |
| `exclude_shape` (`BaseConfig`) | A present `exclude` that is empty, holds an empty string, or repeats a name |
| `entries_disjoint` (`BaseConfig`) | Two `rename` **or** `render` entries targeting the same `table` — base has one output table per kind, so `table` alone is the key, checked across both lists |
| `mode_section_matches` (`ExportConfig`, `base` arm) | A `dimensional` or `source` section present under `mode: base`; the `base` section itself is optional (a bare `mode: base` is a valid full dump) |
| `base_slice_at_excludes_incremental` (`ExportConfig`) | A config setting both `base.slice_at` and an `incremental` block — a pinned instant and a window sequence are contradictory temporal selectors |
| `entry_well_formed` (`BaseRenderDecl`) | An empty `table`; a present `render` map that is empty or carries an empty key. Each entry's own shape — decimal bounds, the `json_keys` shape, the date-parse format rules — is carried by its `RenderElection` model ([`value-rendering-elections.md`](value-rendering-elections.md)); one map per column makes a conflicting pair unrepresentable |

**Business rules.** Run at plan build against the open emit's sidecar, before any write;
each raises an `ExportError` subclass surfaced through the CLI's existing error funnel.

| Rule / Error | Checks |
|---|---|
| `BaseExcludeUnresolved` | Every `exclude` entry is a kind of the emit — kinds and output tables are one-to-one, so the one list of kind names is the whole exclusion grammar (`"exclude names {name!r}, which base does not emit"`) |
| `BaseRenameUnresolved` | Every `rename` entry's `table` resolves to a surviving kind's table, and every `columns` key names an identity the kind actually emits in this emit — a state-at column identity, `origin`, `origin_number`, an any-kind reference's `ref_kind__<p>`, `record_index`, or the `ref_index__<p>` of a surviving reference. A `ref_index__<p>` for a non-reference property is not in that set, so the rule falls out of the same check |
| `column-absent-from-corrupted-bundle` (notice, marked bundle only) | A `rename[].columns`, `rename[].descriptions` or `render[].render` key naming a column the kind's records table lacks: on a marked bundle the entry is dropped and the rest of the map applies (§ Over a corrupted bundle), in place of `BaseRenameUnresolved` or the render rule an unmarked bundle raises. Through the [notice channel](notices.md) |
| `ElectedKeyDuplicate` / `elected-key-duplicate` (notice) | Before any write, each table electing a non-`record_id` surface has a self identity relation that is a bijection on `record_id` with no `NULL` value. On an unmarked bundle a breach raises `ElectedKeyDuplicate`; on a marked bundle it is one notice per table and the export proceeds (§ Elected identity surfaces) |
| `reference-unrenderable` (notice) | A reference column renders `NULL` for an id no step of the translated order resolves and the column's type cannot hold; one notice per (table, column) with the count, per compile, after the compile and before any write; never changes output or exit status (§ Over a corrupted bundle) |
| `BaseOriginNotIncluded` | No `rename` `columns` or `descriptions` key, and no `render` key, names `origin` or `origin_number` unless `include_origin` is on: the export leaves them out, so the key is unsatisfiable. The message names the setting. Strict on a marked bundle too: the bundle holds the column; the config left it out ({R}) |
| `BaseRenameSliceOnly` | No `rename` `columns` key names a `slice_only` column or its `ref_kind__` / `ref_index__` shadow — the column is policy-omitted, so the rename is unsatisfiable |
| `BaseNameCollision` | All output table names are unique, and within each table all output column names are unique, upper and lower case being the same ([`dimensional.md`](dimensional.md) § Output naming), after presentation defaults and `rename` — the key identities participating in the same domain as the state-at ones |
| Reserved-name check (`ExportError`) | No resolved output table name is `_export_meta` / `_export_windows`, and no output column name — key columns included — is `last_mutation_sim_time` — enforced always-on via `exporters/reserved_names.py` |
| `RenderKeyResolves` | Every `render`-map key resolves in its value form's domain: a bare-shorthand key names an instant-carrying structural column of the `records` category the render emits (reader-sourced, never a private list; `last_mutation_sim_time` outside the domain, the mode's existing `rename` exclusion); a typed-form key names a `prop__<p>` payload column ([`temporal-elections.md`](temporal-elections.md); [`value-rendering-elections.md`](value-rendering-elections.md)) |
| `DateParseSourceColumn` | Every `{date_parse: …}` key names a declared VARCHAR `prop__<p>` column, read from the sidecar type directly, and not `slice_only` ([`temporal-elections.md`](temporal-elections.md)) |
| `DecimalSourceIsDouble` / `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar` | Each typed value election's source column carries its admitted declared type ([`value-rendering-elections.md`](value-rendering-elections.md) § Validation Rules) |
| `json-key-unseen` (notice) | Each key a `json_keys` entry names is in some value of its column in the whole emit; one notice per (table, column, key) that is not, after the compile and before any write, whatever the horizon ([`json-keys.md`](json-keys.md) § A named key no value has) |
| `TemporalRenderRequiresAnchor` | Every elected instant rendering — bare shorthand and payload `instant` alike — has a resolved effective anchor ([`temporal-elections.md`](temporal-elections.md)) |
| Single-branch guard (`derivations/guard.py`, cross-mode) | Exactly one branch |

Every business rule is evaluated over every export — full, sliced, and windowed alike —
so that a full export and a later incremental run on the same target agree on the output
shape.

`slice_only` omission itself is not a business-rule error — it is the
`slice-only-column-omitted` notice, emitted per surviving kind × omitted column before
any data is written. The key columns add no config fields: they are the capability, and a
toggle for a demand nobody has expressed is scaffolding (Principle #8).

`include_origin` (`BaseConfig`, optional boolean, no cross-field rule; absent or
false is off) puts `origin` and `origin_number` on every table, where they stand
before `prop__<p>`, under their own names and rename keys ([`origin-columns.md`](origin-columns.md)).

`declare_keys` (`BaseConfig`, optional boolean, no cross-field rule) is the one
key-*declaration* config field: opt-in declared key metadata on every flat table —
the `<kind>_key` primary key, `id` uniqueness, and `presentation_id` uniqueness
where the sidecar's `presentation_keys` block claims it — materialized as DuckDB
constraints. The resolution rules, writer semantics, CSV posture, and incremental
gating are owned by [`declared-keys.md`](declared-keys.md).

## Rationale

- **Direct-horizon over compile-indirection.** Base's shape *is* state-at, so the
  truncated-tape wrapping the playback seam needs for multi-table shapes (SCD-2 `LEAD`,
  fk hops, membership grains) buys base nothing. The bridging theorem states state-at at
  horizon `T + 1` equals the base-shape compile over the tape truncated at T, so base
  realizes point-in-time by the simpler of the two equal paths — passing a horizon to
  the state-at resident — and never touches the `base_relations` compile-indirection.
- **Omit, not refuse, for `slice_only`.** Base auto-projects — the author names no column
  reads — so an omission-with-notice matches the authoring model exactly as it does for
  source; refusing would demand an author-named read a flat projection never has.
- **Subsume point-in-time, not queue-state.** A `mode: base` export with `slice_at: T`
  *is* the "replay `history` to sim-time T → one flat row per record" feature-store row
  shape, so that Stage-5 prong is delivered directly rather than built separately.
  Queue-state is a genuinely different grain and derivation and is correctly left
  separate — collapsing it into base would fabricate a coupling that is not there.
- **No anchor requirement.** Base's teaching target is incremental ETL / SCD merge, where
  raw sim-time keys are a legitimate and common landing shape; requiring wallclock (as
  source does) would foreclose that lesson.
- **The row's own cells, read through state-at's keyword projections.** The self key and
  the tape's-end `ref_index__<p>` cells ride the state-at relation as opt-in projections
  (`record_identity`, `index_cells`) rather than a join back to the records table: a join
  on `record_id` multiplies a table whose copies carry different keys, while a row's own
  cell is exactly one value per row. A translated key is a join, resolved from the very
  `prop__<p>` value the value relation produced, so nothing is reconstructed twice and
  the two cannot drift.
- **The edge key is the cell at the tape's end, a translation before it.** At the tape's
  end the `ref_index__<p>` cell is the bundle's own statement of the edge and equals the
  translation on a conformant emit (C17); on a corrupted bundle it is the encoding a
  defect wrote. Translating there too would hide an edge whose two encodings disagree,
  and two rules for one site would decide by whether a translation happens to miss.
  Before the tape's end the cell states the edge at the emit's slice, the wrong instant,
  so the key translates; an orphan then renders the key the corrupt run recorded, the
  same integer the cell carries, so the key of a dangling edge is horizon-invariant.
- **The tape's end reads the cells, at the cost of a dropped tail.** Reading `history`
  everywhere would hide every records-cell defect on a tracked column, and reading the
  cells at every horizon would be wrong before the tape's end. The cost: a `drop_events`
  or `freeze_series` of a series' last change, which a `history` read showed at the
  tape's end, shows at every horizon after the damage and in every event and version
  output instead ([`defect-visibility.md`](defect-visibility.md) § The four rules).
- **Both encodings, never the index alone.** The id-space column carries the id the
  bundle names, which no index reproduces, and on a corrupted bundle the two encodings of
  one edge can disagree. Dropping the id would discard information the base layer
  carries (Principle #3). The pair is the deliverable, not a transition state.
- **`origin` and `origin_number` are left out unless asked for.** They name the step of
  the simulation that made each row, a planted cause included, so a learner's file must
  not carry them ([`origin-columns.md`](origin-columns.md)); a teacher's answer key may, through `include_origin`. One
  setting for both columns and every table: the answer key wants the whole provenance,
  and `origin_number` means nothing without `origin`. When shipped, they are read by a
  join, never by state-at.
- **The origin columns ship by a join.** They are read by a join onto the origin relation rather than by
  widening state-at, whose tuple other consumers read; a creation-constant column needs
  no horizon.
- **Every joined relation is one row per `record_id`.** The identity relations a
  translated key joins take the record's least key, and the origin relation is
  `DISTINCT` over identity columns, so that a row-duplicated corrupted emit (the
  `duplicate_rows` corrupter) cannot fan a join out; without it a record duplicated once
  would land four times, contradicting the row-count invariant. The least key is a value
  the emit carries, and on a conformant emit it is the record's one key.
- **The any-kind value column drops only when every target elects `record_index`.** A
  fixed reference drops `prop__<p>` when its target elects `record_index` because the
  value would repeat `<p>_key`; an any-kind reference applies the same test across its
  declared targets, and the kind column always ships because it is what makes the key
  readable.
- **Declared targets, not present tables.** Every kind a reference can name has a
  records table by contract, so edges resolve over the sidecar's declaration and no
  absent-target outcome exists. `exclude` is one list of kind names because kinds and
  output tables are one-to-one; dimensional's `exclude` keeps two lists because there
  they name different things (a kind, and a sidecar table a declared table sources).

## Boundaries

- **Membership / queue-state is neither emitted nor subsumed.** Base reads `records__*`
  + `history` only and emits no `membership__*` / junction / queue table. The Stage-5
  queue-state export reads `membership__*`, derives a different grain (wait time,
  FIFO / priority order), and composes the membership-state-at resident — orthogonal to
  base's records-only flat projection, and a separate future item.
- **No CDC / change-log shape.** Base never emits an `op` / `changed_at` column or a
  version-per-change row; that shape is source's and streaming's. Base delivers the
  merged result, not the change log.
- **The standalone surrogate is auto-projected — renameable, not droppable, and
  ungated when unelected.** Base is the one publishing layer that auto-projects an
  identity surface ([`key-election.md`](key-election.md) § Identity publication):
  under a `record_id` or `record_index` election the standalone `presentation_id`
  column ships whenever the kind carries one, and the grammar renames it but
  cannot drop it. The distinction that carries this is base's alone: every table
  always ships a complete, election-independent join surface — the `<kind>_key`
  self key and per-edge `<p>_key`, both in `record_index`, one shared
  dense space per kind (§ Record-index key columns) —
  so the surrogate sits beside a correct key as payload, where a stream's would
  sit beside the message key looking equally key-like. Base's identity *slot* is
  election-gated already; the known limit is that an author who finds the
  standalone column misleading can rename it and nothing more.
- **Not a playback consumer.** Base is a CLI file exporter; it does not call `state(T)`
  and does not use the compile-indirection (`base_relations`) wrapping. It reaches
  state-at directly by horizon.
- **Single-branch, like every mode.** Base uses the derivations layer's single-branch
  guard; branch-aware export is parked pending a contract extension
  ([`README.md`](README.md) § Staged roadmap).
- **A date the config does not name ships as the layer holds it.** A bare base export names no
  column, and its README says that such a column is a moment, in nanoseconds from the start of
  the data. A date the sidecar marks (`time: instant`) that `base.rename` renames or describes
  needs a format in `base.render`, or the export is refused
  ([`date-formats.md`](date-formats.md) § The rule).
- **CSV + DuckDB only.** No Parquet — the cross-mode writer boundary
  ([`writers.md`](writers.md)).

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | The rule for a column of any declared type: the cast, an unreadable `history` value, and the zone a zoned value prints in |
| [`derivations.md`](derivations.md) | The state-at resident base composes as its whole engine, and the tape's-end rule it follows |
| [`defect-visibility.md`](defect-visibility.md) | Where each declared defect shows in base, and the scope limits (no membership tables; a snapshot has no time axis) |
| [`source.md`](source.md) | The presentation-name posture and the `slice_only` omission shape base shares |
| [`slice-only.md`](slice-only.md) · [`notices.md`](notices.md) | The reused omission policy and the channel its notices, and the `column-absent-from-corrupted-bundle` notice, flow through |
| [`declared-keys.md`](declared-keys.md) | The opt-in `declare_keys` capability — declared primary-key / uniqueness constraints on base's flat tables |
| [`key-election.md`](key-election.md) | The cross-mode key-election surface — the elective id-space value surface beside the always-on index keys, the gates base's plan runs, the elected-key guard, and the shared edge render (cell sites and the translated order) every reference column goes through |
| [`references.md`](references.md) | Where each reference's id and number columns point, as the README and the manifest state it |
| [`temporal-elections.md`](temporal-elections.md) | The cross-mode temporal election vocabulary the `base.render` declaration list's temporal spellings render through |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The unified `render` map's grammar and the typed value elections (`instant` / `decimal` / `json_keys`) the `base.render` entries carry |
| [`json-keys.md`](json-keys.md) | What a `json_keys` entry publishes, and what it does not hide |
| [`playback.md`](playback.md) | Shaped state and the bridging theorem that make direct-horizon equivalent |
| [`anchor.md`](anchor.md) · [`incremental.md`](incremental.md) | The shared wallclock renderer and the window/cursor/fingerprint driver base wires into |
| [`corrupters.md`](corrupters.md) | The corrupt → base composition — a base export over a corrupted emit surfaces declared defects unchanged; the identity-column invariant the key joins rest on; the marked bundle (§ The marked bundle) |
| [`writers.md`](writers.md) | The CSV / DuckDB adapters base shares with every mode |
| [`../../contract/base-format.md`](../../contract/base-format.md) | `temporal_class`, the MUST-NOT-present-as-of-T clause, and the records / `history` shapes |
| [`../CAPABILITIES.md`](../CAPABILITIES.md) | Base-mode feature inventory and status |
| [`README.md`](README.md) | Design index, package layout, staged roadmap |
