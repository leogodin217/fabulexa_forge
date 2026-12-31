# Incremental Export

**Status:** Implemented. Code is the contract — see
[`incremental/`](../../src/fabulexa_forge/incremental/),
[`exporters/dimensional/engine.py`](../../src/fabulexa_forge/exporters/dimensional/engine.py),
[`writers/duckdb.py`](../../src/fabulexa_forge/writers/duckdb.py), and
[`tests/incremental/`](../../tests/incremental/). Public API:
[`incremental/driver.py`](../../src/fabulexa_forge/incremental/driver.py).

A cross-mode driver that exports a run **a window at a time** — one calendar period or
one sim-time interval per invocation — instead of the whole run in one shot. It wraps
a mode's pure range export: `--from`/`--to` is a stateless one-shot range; `--next`
reads a cursor, derives the next window, runs the same range export, and advances the
cursor. Every window is a pure function of `(emit, config, code version, range)`; the
cursor is bookkeeping, never semantics. It serves the package's incremental-ETL,
recurring-report, and landing-zone teaching targets — data that arrives period by
period. The compile step is mode-dispatched: `mode: dimensional` compiles through
`exporters/dimensional/engine.py`, `mode: source` through
`exporters/source/engine.py` (see [`source.md`](source.md) § Incremental
composition), and `mode: base` through `exporters/base/engine.py` — every base
table snapshot-delivered at the window's `end_ns` with `write_mode='replace'`,
reusing this driver's window math, cursor, and fingerprint with no new window
derivation ([`base.md`](base.md) § Three horizons). All three compile to the
shared, mode-neutral `QuerySpec` (`exporters/query_spec.py`), so this driver's
window math, cursor, fingerprint, drained detection, labels, and staging apply
identically across the modes.

```
emit (run.duckdb + base.json @ the supported `base_format_version`)
   │  (reader: Emit + Sidecar; trunk-only — sole branch)
   │  anchor: the one EffectiveAnchor cmd_export resolves (see anchor.md)
   ▼
 fabulexa-forge export … --next         fabulexa-forge export … --from V --to V
   │  read cursor → derive next       │  parse range (no cursor)
   ▼  window → range export           ▼  window → range export
       build_query_specs(…, window) → one QuerySpec per table (dimensional):
         the full-export compile over the truncated tape at end − 1 and start − 1
           snapshot (type-1 dim, mutable selection) → state(end − 1) whole   → replace
           upsert   (a value channel can change)  → state(end−1) ∖ state(start−1) → delete-by-key, insert
           append   (every channel invariant)     → the same delta         → insert
                     │
   ┌─────────────────┴───────────────────┐
   ▼ fmt=duckdb                           ▼ fmt=csv
 warehouse.duckdb (grows in place,      out/ one drop dir per window
   one txn/window)                        w00000_2020-03-01/  dim_*.csv fact_*.csv
   dim_* fact_*                          w00001_2020-03-02/  …
   _export_meta _export_windows          .fabulexa-forge-cursor.json
   (cursor atomic with data)            (cursor sidecar; re-run overwrites a drop)
```

---

## Surface

| Module | Owns |
|---|---|
| [`incremental/windows.py`](../../src/fabulexa_forge/incremental/windows.py) | `Window`, `derive_window`, `parse_range` — pure window math (calendar boundaries through the anchor, or sim-time arithmetic) and range parsing |
| [`incremental/driver.py`](../../src/fabulexa_forge/incremental/driver.py) | `export_incremental_next`, `export_window`, `IncrementalOutcome` — cursor read/advance, drained detection, drop staging, range orchestration |
| [`incremental/cursor.py`](../../src/fabulexa_forge/incremental/cursor.py) | `Cursor`, `read_cursor`, `write_csv_cursor` — the cursor of record per `fmt` and the fresh/lost classification |
| [`incremental/fingerprint.py`](../../src/fabulexa_forge/incremental/fingerprint.py) | `compute_fingerprint` — the SHA-256 drip-identity digest |
| [`config/models.py`](../../src/fabulexa_forge/config/models.py) | `IncrementalConfig` — the cross-mode `incremental` cadence block (sibling of `mode` and `rebase`) and its parse-time validator |
| [`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py) | `QuerySpec` (`write_mode` / `upsert_key`) and `write_query_specs` — the mode-neutral compiled-table shape and full-export write dispatch every mode's windowed compile produces and this driver consumes |
| [`exporters/dimensional/engine.py`](../../src/fabulexa_forge/exporters/dimensional/engine.py) | `build_query_specs(…, window)` — the dimensional horizon compile: the full-export compile over the truncated tape at each of the window's two horizons, composed per delivery class |
| [`exporters/dimensional/warehouse.py`](../../src/fabulexa_forge/exporters/dimensional/warehouse.py) | `Warehouse.window` — the dimensional tables of a window, the calendar and the supplements after them, behind the range guard, then the query tables |
| [`exporters/dimensional/windowing.py`](../../src/fabulexa_forge/exporters/dimensional/windowing.py) | `window_delivery_class` (the static per-table delivery class) and `check_key_columns_stable` (`KeyColumnsStable`, the always-on key rule `resolve_table` runs — [`dimensional.md`](dimensional.md) § Validation Rules), both over the one horizon-invariance reading `_channel_variance`; `resolve_upsert_delivery` (one window's delivery of an `upsert` table: `upsert`, the marked-bundle `snapshot` fallback with its `window-key-duplicate` notice, or `WindowKeyDuplicate`); `compose_window_delta_sql` |
| [`derivations/truncated_tape.py`](../../src/fabulexa_forge/derivations/truncated_tape.py) | `open_truncated_tape` / `TruncatedTape` — the emit presented as a producer slice at a horizon ([`derivations.md`](derivations.md) § The truncated-tape surface) |
| [`exporters/source/engine.py`](../../src/fabulexa_forge/exporters/source/engine.py) | `build_windowed_source_query_specs` — the source horizon compile (the plan and full-export renders over the truncated tape at the window's end horizon; `state` / `junction` snapshot, the event log narrowed to the window's events and appended), `source_window_delivery` |
| [`writers/duckdb.py`](../../src/fabulexa_forge/writers/duckdb.py) | `write_duckdb_window` — one-transaction-per-window append / replace / keyed upsert, bookkeeping tables |
| [`errors.py`](../../src/fabulexa_forge/errors.py) | `IncrementalError` and its subclasses (config, regime, fingerprint, cursor, range) |

## Boundary

- **Input.** An open `Emit` (trunk-only — sole branch), a validated `ExportConfig`
  with `mode: dimensional` or `mode: source`, the resolved `EffectiveAnchor` (or
  `None` — dimensional tolerates it, source does not, see [`source.md`](source.md)
  § Wallclock timestamps), the `fmt`, and the invocation mode (`--next` or an
  explicit range). The `incremental` cadence block is required for `--next`; an
  explicit range does not need it.
- **Output.** Per `fmt`: a single `.duckdb` warehouse file that **grows in place** (one
  transaction per window, data plus the `_export_meta` / `_export_windows` cursor
  committed together), or a directory holding **one drop sub-directory per window**
  plus an `out/.fabulexa-forge-cursor.json` sidecar. An explicit range writes a standalone
  artifact with no bookkeeping tables.
- **Wraps the pure range export.** The driver computes a window and calls the
  active mode's windowed compile (`Warehouse.window`, over `build_query_specs`, or
  `build_windowed_source_query_specs`) + the windowed write path; it adds no new
  read surface. The dimensional windowed compile is the mode's own full-export
  compile run over the truncated tape (§ Horizon windowing) — the mode never sees a
  window.
- **Anchor, consumed.** Calendar windows resolve through the single `EffectiveAnchor`
  the invocation already resolves (see [`anchor.md`](anchor.md)); the driver adds no
  second origin/zone precedence chain.
- **Reader-first.** Every table and column fact flows from the `Sidecar`; the driver
  opens `run.duckdb` only through `Emit`, like every other subsystem.
- **Forbidden imports.** No dependency on the bundle's producer; the vendored
  `contract/` is the only coupling.

## Semantics

### Notice threading

`export_window` and `export_incremental_next` take the same required
`notice_sink` as the full-export entry points and thread it to the mode's
compile ([`notices.md`](notices.md)). Every driver invocation derives exactly
one window — an explicit `--from`/`--to` range is a single range-window — and
the sink threads through with no forwarding or dedup logic. A dimensional
window compiles the end horizon, and the start horizon too when a compiled
table is delta-bearing, each a full-export compile over the same config and
sidecar; the end horizon's plan notices reach the sink, and the start
horizon's (the same set, asserted a subset) are dropped, so a plan notice
reaches the sink once per window — on a
marked bundle, `column-absent-from-corrupted-bundle` and `elected-key-duplicate`.
The end horizon's compile also counts its `reference-unrenderable` sites
([`key-election.md`](key-election.md)), and a window that falls back to a
snapshot emits one `window-key-duplicate` per such table (§ Horizon windowing),
so each window delivers its own. Source compiles the end horizon only; base
compiles once. A `--next` drip re-emits its compile's notices each
invocation; the sequence is deterministic and the repetition is the
contract.

### Two regimes, one window sequence

A run drips in exactly one of two regimes, selected by the cadence block against
anchor presence. Window `k` is half-open in sim-time ns.

| Condition | Regime | Window `k` |
|---|---|---|
| `incremental.period` set and an `EffectiveAnchor` resolves | Calendar | `[B_k − start_instant, B_{k+1} − start_instant)` as physical ns, where `B_0 = anchor.start_instant` and `B_1, B_2, …` are successive calendar-period boundaries in `anchor.timezone` |
| `incremental.sim_period_ns` set and no anchor resolves | Sim-time | `[k·P, (k+1)·P)` ns |
| `period` set, no anchor resolves | Error `IncrementalAnchorRequired` |
| `sim_period_ns` set, an anchor resolves | Error `IncrementalPeriodRegimeMismatch` |

Calendar boundaries are civil times in `anchor.timezone`: day → midnight; week →
midnight Monday (ISO-8601); month → midnight on the 1st. `B_1` is the first boundary
**strictly after** `start_instant`, so window 0 is partial when the anchor starts
mid-period (an 08:00 anchor gives an `[08:00, midnight)` day-0 window) and full when
the anchor sits on a boundary. Window widths are physical durations between boundary
instants — a DST-crossing day is 23 or 25 hours of physical ns, faithfully. The
offset of a boundary (or a range bound) is the elapsed time between two UTC instants:
the start and the bound share the anchor's tzinfo, and Python subtracts two such
datetimes on their wall clocks, which would put every bound between a zone's two
clock changes an hour off.

A civil boundary that is nonexistent (DST gap) or ambiguous (fold) resolves to the
**earliest valid instant at or after the civil time** (`fold=0`; a gap shifts the
boundary to the gap's end). Period boundaries are derived calendar structure that must
always resolve, so they resolve narrowly rather than fail — distinct from author input
(`base_date`, range bounds), which fails fast on a gap/fold (§ Rationale).

All window-membership tests run on **raw sim-time ns**, never on rendered timestamps,
so DST cannot perturb membership.

### Horizon windowing (dimensional)

A window horizon is a slice end. Window k's content for every dimensional
table is the mode's **unchanged full-export compile over the truncated tape**
(`open_truncated_tape`, [`derivations.md`](derivations.md) § The truncated-tape
surface) at the window's two horizons — the end horizon `h = end_ns − 1` and
the start horizon `h' = start_ns − 1`, both inclusive positions on the one
event-time line the playback seam's `state()` uses. A value emitted at `h` is
honest at `h` by construction, so no window-gated column rule exists. Each
table is delivered by a **class** derived statically from its declaration
(`window_delivery_class`):

| Class | Window k delivers | DuckDB write | CSV drop `<name>.csv` | Which tables |
|---|---|---|---|---|
| `snapshot` | `state(h)` whole | replace the table | the whole relation, every window | every query table; type-1 dims; any table whose records selection reads a value that can change — a tracked `where` key, or a `state` selector — since its row set can shrink |
| `upsert` | `state(h) EXCEPT ALL state(h')` — the multiset of rows present at `h` and not at `h'`, reconciled by the declared `key`; a changed row and a new row are both in it, undistinguished | delete every target row whose key equals a delta row's key, then insert the delta | the delta | every other table |
| `append` | the same delta, which for this class contains only new keys | insert the delta | the delta | an `upsert` table every one of whose value channels is horizon-invariant |

A supplement table ([`supplements.md`](supplements.md)) is `snapshot` in every
emitting window — DuckDB replace, CSV the whole file in each drop — by
construction: no horizon is taken to build it, so it is horizon-invariant and
present whole from window 0, regardless of which rows it may name have arrived.
`Warehouse.window` puts the supplement specs after the declared tables with
`write_mode='replace'`; an empty window and an explicit range deliver it whole like
any snapshot table.

A query table ([`pending/query-tables.md`](pending/query-tables.md)) is `snapshot`
whatever its query says. A row of an answer can go (a `HAVING`, a top 10, "the last seven
days"), and a difference holds only new and changed rows, so nothing would delete it. The
query reads each table as it stands whole at `h`, whatever part of it the window delivers,
so the table is its query over `state(h)` by construction; in an explicit range too, where
the file holds only the period's rows of an `upsert` or `append` table. A query that fails
on a value, a key that repeats or a link without a row at `h` refuses that window: it is
not written, the earlier ones stand and the cursor stays.

The generated calendar `dim_date` ([`date-dimension.md`](date-dimension.md)) is
likewise `snapshot` in every emitting window: `Warehouse.window` puts its spec,
`write_mode='replace'`, after the declared tables and before the supplements.
Horizon-invariant by construction — it reads no emit table — so an empty window and an explicit range deliver it whole. A
`date_ref` column's value channel is its input's under the one variance
reading below — its source column's for the instant and parse shapes, its
bound's for the bound shape — so a `date_ref` over a source that can change,
or over the `valid_to` bound, makes its table `upsert`, never `append`. The range guard (`check_date_refs_in_range`)
runs per window over that window's compiled relations — the delta or the
snapshot the window delivers, or, of a table that a query reads beside `dim_date`, the whole state
at the window's end — before the window's write, after the
upsert-delivery check (`resolve_upsert_delivery`) and the overlay check.

| Condition | Result |
|---|---|
| `start_ns = 0` (window 0, or a range from the tape's start) | The start horizon is the empty tape; the delta is `state(h)` whole |
| `end_ns − 1 ≥ slice_at` (the tail window, or a range past the tape) | Truncation at or beyond the slice bound is the identity presentation, so `state(h)` is the full export (under the recorded-trail condition, below) |
| Both horizons past `slice_at` (a trailing empty window) | Every delta is empty; every snapshot equals the full export |
| Explicit `--from` / `--to` range | The same two horizons; a pure rendering with no cursor |

All positions are raw sim-time ns; the calendar regime converts civil
boundaries to physical ns before any horizon is taken.

**Horizon-invariant value channels.** A value channel is horizon-invariant
when its value on a row cannot differ between two horizons at both of which
the row exists. The reading per column form (`windowing._channel_variance`,
read by the classifier and the key gate alike so the two cannot drift):

| Column form | Horizon-invariant iff |
|---|---|
| `from:` / `correlation:` / `value_map.from` / `decimal.from` / `duration.from` / `bool_parse.from` / `date_parse.from` / `json_keys.from` / `derived: timestamp` `source` / `date_ref` `source` / `from` | The source column is constant: an identity column, `created_sim_time`, `sim_time`, `joined_sim_time`, `value` / `property` on a history grain, an element field, every column of a `journey` row but `lead_sim_time`, a `temporal_class: constant` property whatever its `history_tracked` flag (the contract's never-changes-after-creation guarantee — a genesis-tracked presentation mint qualifies; `history_tracked` is the SCD class, not the constancy answer, and the sidecar `immutable` flag is never consulted), a `history_tracked: false` property — or, on an `scd: type2` dim, any property (a version row carries its version's value). An identity sibling (`ref_kind__<name>`, `ref_index__<name>`) changes only with its `prop__<name>` and is invariant iff that sibling is `temporal_class: constant` — a type-2 read does not excuse it, since history carries no per-version identity (a `slice_only` sibling is refused before this reading). `origin`, `origin_number`, `record_index` and a membership grain's `join_index` are set once and invariant. Not: `active`, `deactivated_at`, `last_mutation_sim_time` (the recorded trail advances), a tracked non-constant property on a non-versioned table, a property declaring neither temporal attribute (unknown constancy — refused, not admitted), `lead_sim_time`, `left_sim_time` |
| `derived: scd_window: valid_from` / `date_ref: {scd_window: valid_from}` | Always (a version's start is its identity) |
| `derived: scd_window: valid_to` / `date_ref: {scd_window: valid_to}` | Never (the successor closes it). The bound-shape `date_ref` answers from its own branch of the reading, evaluated before any source-column lookup — the reading's fall-through for a column with no source is "invariant", so the branch is load-bearing |
| `derived: elapsed` | Never (the counterpart row may land later) |
| `derived: ordinal` | `order_by` resolves to the grain's raw time key under a window-monotone rendering (`created_sim_time` on a records grain, `sim_time` on a history or journey grain, `joined_sim_time` on a membership grain; not a `time` election — the election-aware ordinal amendment, [`dimensional.md`](dimensional.md) § Derived columns) **and** `partition_by` is horizon-invariant. Later rows then never renumber earlier ones |
| `fk via: reference` | Every hop column on the resolved path is `temporal_class: constant` or `history_tracked: false` (the terminal `record_id` is identity; an any-kind hop's `ref_kind__` column is read through its `prop__` column's class) — and the destination population admits it (last row) |
| `fk via: value` | The first hop reads the history row's own value, which never changes on a row, so an edge with no further hop needs only the destination population to admit it (last row); every further hop is read as a `via: reference` hop is |
| `fk via: membership` | On a membership grain without `as_of` — the FK is the row's own `member__<f>__id` — and the destination population admits it (last row). Never on a records grain (the binding may join later) and never for the point-in-time `as_of` form (its instant may be an interval end) |
| any `fk`: its destination population ([`dimensional.md`](dimensional.md) § Foreign keys) | Invariant when the destination is a `records` grain with neither `where` nor `state` (the population is the whole kind), or a `records` grain with no `state` whose every `where` key is horizon-invariant by this same column reading (membership in the population is fixed at creation: `origin` qualifies, `active` or a tracked property does not). Any other narrowed destination varies: the target may enter the destination's population later |
| `lookup` | Always (`LookupColumnSafety` admits only `temporal_class: constant` reads) |
| `null` | Always |

The classifier is conservative by construction: `upsert` is correct for every
table, and `append` is admitted only where the invariance argument is total. A
`role: dim` with no `scd` is classified by its channels like any other table.

**The key.** Two facts about a table's `key` are all the mechanism needs, and
both are checked:

| Condition | Result |
|---|---|
| Any table; a `key` column is not a horizon-invariant channel | Refused when the config loads, by the dimensional mode's always-on `KeyColumnsStable` rule ([`dimensional.md`](dimensional.md) § Validation Rules) — one-shot export, this driver, and the shaped playback head alike, naming the table, the column, and the varying source — so no config with an unstable key reaches a windowed compile. Without it the drip silently diverges: a row keyed `(A, NULL)` at `h'` re-keys to `(A, 588)` at `h`; delete-by-key removes nothing and no later delta carries `(A, NULL)`, so the open row persists in the warehouse while the full export closes it |
| `upsert` table; `key` unique in `state(h)` | Reconciles: after every window is applied the target equals `state(h)` as a multiset |
| `upsert` table; `key` **not** unique in `state(h)`; unmarked bundle | Refused at that window's compile before any write — `WindowKeyDuplicate`, naming the table and the number of duplicated key values (delete-by-key would remove a sibling row the delta does not restore). A rendered key (a µs-truncated `derived: timestamp`) collides when two ticks share a microsecond; key on the raw `from: sim_time` instead |
| `upsert` table; `key` **not** unique in `state(h)`; marked bundle (`base.json` carries `forge_corruption`) | That window delivers the table as a `snapshot` — `write_mode: replace` with `state(h)` whole, which reconciles whatever the keys — and the sink receives one `window-key-duplicate` notice naming the window, the table and the number of repeated key values; tier 2's `window()` reports the table's delivery as `snapshot` |
| `append` / `snapshot` table | The uniqueness guard does not run — an insert-only write reconciles regardless of the key; a replace ignores it. The stability rule holds regardless of class: the key is the table's declared row identity |

Uniqueness is evaluated over `state(h)` only: uniqueness at every end horizon
implies uniqueness at every start horizon the drip has used. Key identity —
in the guard's count, the writer's delete (`IS NOT DISTINCT FROM`), and the
`EXCEPT ALL` difference — is DuckDB's distinct semantics: `NULL` equals
`NULL`.

**The marked-bundle fallback.** `windowing.resolve_upsert_delivery` decides each
`upsert` table's delivery per window, statelessly: no repeated key value in the
end-horizon relation → `upsert`; some, on an unmarked bundle → `WindowKeyDuplicate`;
some, on a marked bundle → the notice and `snapshot`. The next window classifies
afresh. The static class (`window_delivery_class`, tier 2's `tables()`) is the
table's declared class whatever a window falls back to: the fallback changes one
window's delivery, not the class. The notice text:

`window [<start_ns>, <end_ns>): table '<t>': <n> key value(s) repeat in the window's state; the window delivers the table as a snapshot (replace) instead of an upsert`

(the CLI prefixes `notice: `). A corrupted bundle repeats an `upsert` table's key in
three ways, each a declared defect the export renders as the bundle states it
([`dimensional.md`](dimensional.md) § SCD-2 wide reconstruction, § Over a corrupted
bundle):

| Cause | Repeated key | Windows that snapshot |
|---|---|---|
| a duplicated record (`duplicate_rows` on a records table) | the records-grain key of its two copies | every window from the record's creation on |
| a same-instant tie (`tick_collision`, a duplicated `history` row) | an SCD-2 dimension's `[id, valid_from]`, which `init` proposes for every type-2 dimension: a tie's zero-length versions share their `valid_from` | every window from the tie's instant on, since every later state still holds the zero-length version; windows before it upsert |
| a closing version at an instant where a version already starts | `[id, valid_from]` of the two versions at `slice_at` | the window whose end horizon passes `slice_at` |

The drip's final state equals the one-shot export on every corrupted bundle. An
unmarked bundle with the same repetition refuses, a tied bundle included: a tie
fails C22, and an unmarked emit carrying one refuses to drip an SCD-2 dimension
keyed `[id, valid_from]` (§ Rationale).

**Corrupted bundles and the tape's end.** A drip never carries an `r` event: the drip
drives the source, base and dimensional modes, never streaming. Each window compiles
over the truncated tape at its horizons, and truncation at or past `slice_at` is the
identity presentation, so only a window whose end horizon passes `slice_at` reads
tracked records cells and carries an SCD-2 closing version — the dimensional compile
reconciles at the truncated tape's `tape_end` (`TruncatedTape.tape_end`, `None` below
`slice_at`), never at the physical `slice_at`, so an earlier window reconciles nothing
([`derivations.md`](derivations.md) § The truncated-tape surface). Every earlier window
reads `history`, where the presented cells are derived from `history` and the two
statements agree. The closing version is later than every earlier version, so the
versions at a horizon stay a prefix of those at every later horizon, and the prior
version's `valid_to`, already a horizon-varying channel, carries the closing boundary;
the delivery classes need nothing more. A reference renders the same key in every
window: the truncated presenter re-derives a reconstructed reference's `ref_index__`
by the translated order — the key at the horizon, else a later record's own key, else
the corrupter's recorded orphan key — so an orphan renders its recorded key and a
reference to a record created after the horizon its own key in every window, and an
append-delivered fact row carries the key the one-shot export carries. A target that
is a record at the emit's end but not at the window's horizon takes the destination's
population closure as the one-shot evaluates it, so a target the dimension's selection
excludes there renders `NULL` in that window too ([`dimensional.md`](dimensional.md) § Foreign keys). A drip of a
corrupted bundle drains to its one-shot export in source, base and dimensional.

**The two-horizon compile.** Each horizon compile is the shipped full-export
compile run against the truncated emit view (`Emit.with_sidecar` over the
tape's sidecar) with the tape's `base_relations` mapping — one entry per
sidecar base table, so an fk hop, lookup, or elapsed correlation outside the
shape's declared sources truncates too; the mode never sees a horizon. Each
compiled query is wrapped by the name-shadowing realization
([`playback.md`](playback.md) § The compile indirection) and the two are
composed as `end EXCEPT ALL start` over the two wrapped subqueries, projected
under the full export's column list in declared order and **ordered by every
projected column** — a total order over distinct rows that needs no internal
column (byte-identical duplicates, which the contract allows and the multiset
difference preserves, are the only ties and are indistinguishable). A
`snapshot` table's spec is the end-horizon query alone. A `journey` table's difference is
taken part by part, one lifecycle at a time: its parts are the same lifecycles at both
horizons, so no row of one part meets another's, and its key's uniqueness is counted
across all of them. The delta relation is
schema-identical to the one-shot table. Each horizon's wrap reads the tape's replacing
relations as temporary tables staged once per horizon ([`playback.md`](playback.md)
§ The compile indirection), so a truncated records presenter (one as-of rank over
`history` per tracked property) is derived once however many tables and sites read it;
a relation no query reads is never built and gets no CTE. The source mode's event log is
not a two-horizon difference: it is built once at the end horizon and narrowed to the
window ([`source.md`](source.md) § Incremental composition).

**The compile over a selection.** `build_query_specs` (and the source mode's
`build_windowed_source_query_specs`) takes a required `tables` argument — a
collection of declared table names, or `None` for every declared table; every
caller states its selection, and this driver passes `None`. A selection is a
projection over the whole-shape compile: every declaration remains visible to
resolution (fk targets, the election), while the per-table
loop — `resolve_table`, the SQL compile, `WindowKeyDuplicate`, the fk-edge
elected-key guard, and plan notices — runs for the selected tables only, and
the dim-side leg guard runs for exactly the dims a selected table's guarded
edge reaches. An undeclared name is a programming error (an `assert`), never
an `ExportError`: the caller validates names first (the shaped head's
selection gates, [`playback.md`](playback.md) § Shaped window), and a
selection presumes the caller has run the always-on rules over the whole
shape — unselected declarations are resolved against, never validated. The
source engine opens the end horizon only, and its plan is whole-config there —
the plan is that mode's unit of validation, its data-dependent guards
plan-scoped, not per output table — so `tables` decides only which units' specs
are returned ([`source.md`](source.md) § Incremental composition).

**Horizon economy.** The end horizon is always opened. A dimensional compile
opens the start horizon only when the compiled selection is **delta-bearing** —
some compiled table's class is `upsert` or `append`; a delta-free compile — a
whole shape of `snapshot` tables, or a shaped-head ask selecting only `snapshot`
tables — opens one horizon: no start-horizon compile, guard, or notice. A source
compile always opens one horizon: its event log narrows the end horizon's log to
the window rather than subtracting a start-horizon log. The delivered content is
the same either way (a `snapshot` spec is the end-horizon query in both cases),
and no verdict is lost: dimensional elected-key uniqueness is monotone under
row-subsetting (a creation-constant surface unique over the rows at `h` is unique
over the subset at `h'`) and the upsert-delivery check is defined over `state(h)`
alone; the source plan reads no rows, and source's one data check — the
elected-key check — runs once per invocation at the end horizon after the
compile, reporting a corrupted elected key by the `elected-key-duplicate` notice
rather than refusing ([`source.md`](source.md) § Identity and key election).

**The recorded-trail condition.** The truncated tape presents
`last_mutation_sim_time` as the recorded trail, honest at every horizon and
advancing across windows (an `upsert` channel). Source's `updated_at` renders the
trail in its full export too, so a drained source warehouse equals the full export
by construction. A dimensional lmst-sourced column's full export reads the
physical value, so there the two agree — and the drained warehouse equals the full
export on that column — exactly when the producer holds the trail on the record
([`playback.md`](playback.md) § The recorded trail). The physical value exceeds
the trail only through writes `history` does not record — at the supported format,
writes to `slice_only` columns (`entered__<L>` by default), which every mode
omits or refuses ([`slice-only.md`](slice-only.md)).

| Edge | Result |
|---|---|
| Empty window | Header-only delta drops; snapshot tables re-emitted whole; a zero-row DuckDB transaction logging the window row |
| Author table named `_export_meta` / `_export_windows` | Refused when the config loads — the dimensional mode's always-on `ReservedTableName` rule ([`dimensional.md`](dimensional.md) § Validation Rules), the source mode's plan-build rule — so a full export and a later drip on the same target agree by construction |
| Semantically defective data (a corrupted emit) | Total: the horizon compile is the full-export compile, which already tolerates it; the only data-level refusal is `WindowKeyDuplicate`, on an unmarked bundle — a marked bundle's repeated key snapshots that window (§ Horizon windowing, the marked-bundle fallback) |
| A marked (corrupted) bundle whose config names a column the bundle lacks | The horizon compile is the mode's full-export compile, so it inherits the mode's best-effort rule ([`dimensional.md`](dimensional.md), [`source.md`](source.md), [`base.md`](base.md) § Over a corrupted bundle): the column is dropped with its `column-absent-from-corrupted-bundle` notice, each invocation prints the same notices as the one-shot, and a drip to drained equals the one-shot export. A dimensional table the rule omits is omitted from every window |
| An emit whose sidecar declares no `history` table | The trail is `greatest(created_sim_time, deactivated_at when ≤ T)`; a tracked property implies a `history` table by contract |

Under `declare_keys` (base and source), the windowed compile resolves declared
keys exactly as the full export does and sets them on each window's `QuerySpec`;
the windowed DuckDB writer applies them at first-window table creation only,
where the write regime preserves the constraint across windows — replace-class
tables trivially, append-class tables only where a row lands in exactly one
window and is final. A false claim surfaces as a rolled-back window under
the writer's transaction rule, and `keys-not-declarable-csv` re-emits per driver
invocation like any compile notice. The per-regime table and rationale are
[`declared-keys.md`](declared-keys.md) § Incremental interplay; `declare_keys`
participates in the config fingerprint exactly as any other config field does.

The delivery classes and the two-horizon compile are also the playback seam's
tier-2 `window()` contract for a dimensional shape ([`playback.md`](playback.md)
§ Shaped window): `ShapedTableDecl.window_delivery` is the same
`window_delivery_class`, and `window(T1, T2, tables=S)` runs the same
`build_query_specs` call this driver runs, over the caller's selection (this
driver passes `None`). The driver keeps its own mechanics
(the window-boundary sequence, cursor, fingerprint, drained detection, labels,
staging, writers) above the seam. The source mode runs the same horizon
compile with its own static classes — `state` and `junction` tables
`snapshot`, the event log `append` ([`source.md`](source.md) § Incremental
composition); the base mode keeps its per-window snapshot at the window's
`end_ns` through the state-at fold ([`base.md`](base.md) § Three horizons),
which is honest at the cutoff by the same argument (a state-at reconstruction
is a truncation).

### Drained detection and the cursor

Run end is the sole branch's `slice_at`, which bounds every data `sim_time`.

| Condition | Result |
|---|---|
| Next window's `start_ns <= slice_at` | Window is emittable (it may still be empty) |
| Next window's `start_ns > slice_at` | **Drained** — nothing written, cursor untouched, exit code 3 with a `drained` message |
| Window contains `slice_at` | Emitted normally; the tail window is sparse, never clipped |

A slice pinned past the data simply yields trailing empty-but-emittable windows before
draining (§ Empty windows). The cursor is
`{cursor_format_version, fingerprint, next_window_index}`; `cursor_format_version`
starts at 1, and the package version lives inside the fingerprint, never as a cursor
field.

| `fmt` | Cursor of record | Atomicity |
|---|---|---|
| `duckdb` | `_export_meta` (`cursor_format_version`, `fingerprint`) + `_export_windows` (one row per emitted window: `window_index`, `label`, `start_ns`, `end_ns`); next index = `max(window_index) + 1` | Committed in the **same transaction** as the window's data — cursor/data drift is impossible |
| `csv` | `out/.fabulexa-forge-cursor.json` — keys are exactly the `Cursor` field names | Window staged in `out/.tmp_<label>`, atomically renamed to `out/<label>`, then the cursor is written. A crash between rename and cursor write re-derives the same window and overwrites the identical drop — idempotent |

The **fingerprint** is a SHA-256 over a canonical JSON document (UTF-8, sorted keys,
compact separators, no NaN/Infinity) of: the parsed `ExportConfig` (model dump, the
documentation-presentation surfaces excluded — `title`, `readme_overlay` and the
description-override surfaces
([`documentation-channel.md`](documentation-channel.md) § The author description
override) — the fingerprint guards data-seam consistency, and those fields provably
never affect data, so improving documentation mid-drip must not halt a drip; the
manifest's embedded config keeps the fields —
[`companion-artifacts.md`](companion-artifacts.md) § The manifest), the
resolved anchor (`start_instant` ISO + IANA key, plus `grain` when elected, or
null), the SHA-256 of `base.json`'s
bytes, the sole branch's `fork_path`, the `fmt`, the package version, and, when an
anchor resolves, the bound rule (`bounds: utc-elapsed`, the elapsed-time offset
above). `--next` recomputes it and refuses on mismatch
(`IncrementalFingerprintMismatch`): changed config, changed rebase flags, a different
emit, or a code upgrade mid-drip all halt rather than splice an inconsistent seam. An
anchored drip begun when forge counted wall clocks (its bounds an hour early or late
between two clock changes) carries no bound rule, so its next window refuses rather
than leave out or repeat that hour; the author starts it again into a fresh target. A
sim-time drip converts no wall clock and carries none.

The document also carries, under the key `supplements`, a map from supplement
name to `{"columns": [[name, canonical type], …], "sha256": <hex or null>}`
([`supplements.md`](supplements.md)): the column list as an ordered list of
pairs because the canonical form's sorted keys would erase a reordering of the
declared map; the SHA-256 the file's identity, `null` for an inline supplement.
The config dump excludes each supplement's `description` / `descriptions`
(presentation, like `readme_overlay`) and its `file` string (where the data was
found, not what it is) and keeps `columns` as declared, so a re-spelled type
trips the fingerprint through the dump. A changed CSV byte, inline row, column
name, column order, or type mid-drip is a mismatch; an edited description, or a
moved or renamed file whose bytes are identical, is not.

`date_dimension` enters the fingerprint through the config dump like any
data-affecting field: a changed calendar range mid-drip is a mismatch.

So does `query_tables`: a changed name, query, key or link is a mismatch. Each query
table's `description` / `descriptions` are excluded, as a supplement's are.

A cursor that is unreadable, structurally invalid, or **lost** is
`IncrementalCursorInvalid`. The fresh/lost boundary is exact:

- **DuckDB** — fresh when the file is absent or its catalog is empty (zero tables and
  views — the only legitimate empty state, a rolled-back window 0). Any non-empty
  catalog missing `_export_meta` is lost.
- **CSV** — fresh when `out` is absent or holds no non-hidden entries (dot-entries —
  the cursor file, `.tmp_*` staging — never count, and neither do companion artifact
  filenames, `is_companion_artifact_name`: otherwise the window-0 artifacts would make
  every later `--next` read as a lost cursor, and a directory holding only stale
  artifacts could not classify as fresh; the DuckDB boundary is catalog-based and
  unaffected by sibling files). Non-hidden entries with no cursor
  file are lost, with one exception: exactly one non-hidden entry, a directory named
  the **derived window-0 label** (drop renamed, first-ever cursor write lost),
  restarts at window 0 and overwrites that drop. Because the allowed drop must match
  the label derived from the *current* config, even that crash state refuses a
  mid-crash config change.

`--next` creates what is missing: the CSV output directory, or a `.duckdb` file's
parent directory, parents included. What an existing target may hold is the cursor's
question alone (the fresh/lost boundary above).

There is no reset verb: all state lives in the output target, so deleting the warehouse
file or output directory is the reset. A leftover `.tmp_*` staging directory is
discarded at the next staging.

Each emitting invocation — `--next` window, range, or empty window — rewrites the
companion README + manifest whole-state after the window's data and cursor are
committed; a drained invocation writes nothing, artifacts included. The driver hands the
companion writer the period the target holds (`WindowedArtifactState`): from the start of the
data to the window's end for `--next`, whose target accumulates, and the range's own bounds for a
range. A range's references into a table it delivers by `append` or `upsert` are marked
`partial` (`mark_range_partials`; [`references.md`](references.md) § Windowed exports). Placement,
writing rules, and the accepted last-window staleness wart are owned by
[`companion-artifacts.md`](companion-artifacts.md).

### Window labels and output layout

| Regime | Label |
|---|---|
| Calendar | `w{index:05d}_{civil start date}` — e.g. `w00000_2020-03-01` (the partial first window is labeled by its civil date) |
| Sim-time | `w{index:05d}_ns{start_ns}` |
| Explicit range, calendar | `r_{from}_{to}` — each bound rendered as written: a day as it is, a time as `YYYY-MM-DDTHHMMSS` (colon-free, filesystem-safe), then its fraction and its offset (`-0500`) where it has them |
| Explicit range, sim-time | `r_ns{start_ns}_ns{end_ns}` |

Zero-padded indices keep drops sortable; the suffix keeps them human-readable. DuckDB
records the same label in `_export_windows`. Author table names must not collide
with the bookkeeping tables (the modes' always-on reserved table-name rules,
§ Horizon windowing).

The directories a CSV windowed invocation removes wholesale are exposed by one
pure naming function, `csv_removed_dirs` — under `--next` the window drop
`<out>/<label>` (deleted and re-created from staging on every emitting window)
and the staging directory `<out>/.tmp_<label>`; under a range the sibling
staging directory `<out parent>/.tmp_<label>` alone (the range's drop is `out`,
refused when pre-existing, never removed) — and the `--next` CSV cursor file by
`csv_cursor_path`. The write step and the supplement source-is-output gate
([`supplements.md`](supplements.md)) read the same functions, so the two can
never disagree about what a window removes.

### Empty windows

An empty window is **emitted, never skipped**: a CSV drop with header-only change-feed
files (schema survives a no-data day) plus the full snapshot dims; a DuckDB transaction
appending zero rows, replacing snapshot dims, and logging the window row. "Ran, empty"
is distinguishable from "never ran", the drain loop is uniform, and empty-input
handling is itself a downstream exercise worth exercising.

### Explicit ranges (`--from` / `--to`)

A range is a **standalone, stateless** one-shot export of a half-open window — the same
per-class semantics as a drip window (an `upsert` / `append` table's delta between the
range's two horizons, a `snapshot` table whole at its end), but with no cursor read or
written and no bookkeeping tables. An `incremental` block is
not required (cadence is only for `--next`).

| Condition | Result |
|---|---|
| A bound in no approved form ([`written-times.md`](written-times.md)) | Usage error, exit 2, before the emit opens |
| Anchor resolves | `--from`/`--to` are days (a day is its midnight) or times, localized in `anchor.timezone` unless they carry an offset, each converted to a physical-ns offset from `anchor.start_instant`; without an offset a DST-gap or fold value is an error (author input → fail-fast, matching `base_date`), and a fold's names the two texts with an offset |
| No anchor resolves | `--from`/`--to` are integer sim-time ns |
| Form does not match the regime, or `from >= to` | `IncrementalRangeInvalid` |
| `out` already exists | `IncrementalRangeTargetExists` — a range never appends into or overwrites an existing target; deleting it is the re-run |
| `--next` together with `--from`/`--to` | Usage error |

A bound before the anchor localizes to a negative offset and is **legal**: sim time
starts at 0, so a fully pre-anchor range selects nothing and yields an empty artifact
(§ Empty windows); a straddling range is meaningful. Fail-fast is reserved for
ill-formed input (gap, fold, `from >= to`), never for well-defined-but-empty ranges. A
range never appends into an incremental warehouse; re-driving one past window of a drip
is `--from`/`--to` to a fresh target. A range artifact carries no `_export_meta` /
`_export_windows`, so pointing `--next` at a range-produced target fails as
`IncrementalCursorInvalid` rather than silently extending it. A CSV range is staged at
a sibling `<out parent>/.tmp_<label>` and atomically renamed to `out`. Either format
creates a missing parent directory. A range that fails leaves no `.duckdb` file or CSV
directory and no companion artifact of its own, so the corrected re-run is not refused.

## Invariants

1. **Window purity.** Each window's content is a pure function of `(emit, config, code
   version, range)`. The cursor only chooses *which* range runs next.
2. **Horizon honesty.** Every value delivered in window k equals its value in
   `state(end_k − 1)` — the shape's full export over the emit sliced at the
   window's cutoff. No carve-out: a snapshot's row membership is the population
   born by the horizon; an open interval is open; a dim reads as of the cutoff.
   (Dimensional and source; base's per-window snapshot states the same.)
3. **Reconciliation (DuckDB).** After each window is applied, every author-named
   dimensional table equals `state(end_k − 1)` as a multiset; after the tape drains,
   every table equals the full export under the table's deterministic `ORDER BY`
   (physical insertion order may differ; the recorded-trail condition on a
   dimensional lmst-sourced column).
4. **Concatenation (CSV).** Per class: `append` — the ordered concatenation of a
   table's drops equals the full export as a multiset; `upsert` — the concatenation
   reduced by latest-drop-wins per key equals the full export as a multiset;
   `snapshot` — the last drop equals the full export row-for-row.
5. **Class soundness.** An `append`-classified table's delta never contains a key
   present in the start-horizon state. A violation is a classifier defect, never an
   author error; the acceptance suite (`tests/incremental/test_horizon_acceptance.py`)
   detects it as a reconciliation failure.
6. **Totality.** Every dimensional config that compiles as a full export compiles as a
   window: the static facts a window relies on — every `key` a stable row identity
   (`KeyColumnsStable`), no table named for a bookkeeping table — are always-on
   load-time rules of the mode, so no static windowed-only refusal exists; the only
   data-level refusal is `WindowKeyDuplicate`, on an unmarked bundle.
7. **Determinism.** Same emit + config + code version → byte-identical CSV drops,
   identical labels and cursor contents, identical warehouse query results (DuckDB file
   bytes excluded, per the repo-wide stance).
8. **A marked bundle drips as it exports.** A drip of a marked bundle to drained equals
   its one-shot export — repeated keys, tie versions, closing versions and orphaned
   references included — and each invocation emits the one-shot's
   `column-absent-from-corrupted-bundle` notices, once each. No window refuses a
   repeated `upsert` key on a marked bundle, and no drip carries an `r` event.

**Relied on (upstream guarantees).** The sole branch's `slice_at` bounds all data
`sim_time`s; the run-level `runtime` anchor is never altered by resume/fork; the
truncated tape's honesty and the bridging theorem
([`playback.md`](playback.md) § Shaped state); **start-horizon guard verdicts
implied by end-horizon verdicts** (§ Horizon windowing — horizon economy), which is
what lets a delta-free compile open one horizon; and **row-set monotonicity under
truncation** — for every table whose selection reads no mutable value, the keys present
at an earlier horizon are present at every later one: `history` is append-only, the
records spine (`created_sim_time ≤ T`), the membership intervals (`joined_sim_time
≤ T`), and the SCD-2 version set (change instants ≤ T) are prefix-monotone in T, every
other row-selecting predicate (a history, journey or membership grain's `where`, `fk.where`,
`elapsed.other_where`) reads columns verbatim under truncation, and a membership-FK
fan-out only adds rows. Only a records grain's `where` or `state` can read a value that
changes, which is
exactly the `snapshot` condition — this is what makes delete-by-key-then-insert
reproduce `state(h)`. The dependency is on the vendored contract
([`base-format.md`](../../contract/base-format.md)), which this driver reads but does
not redefine.

## Validation Rules

Field shapes are defined by the Pydantic grammar in
[`config/models.py`](../../src/fabulexa_forge/config/models.py); error message text is
owned by [`exporters/dimensional/validation.py`](../../src/fabulexa_forge/exporters/dimensional/validation.py)
and [`tests/incremental/`](../../tests/incremental/). The rules below state *what* is
rejected and *when*.

**Parse-time (Pydantic).** `IncrementalConfig` sets **exactly one** of `period` /
`sim_period_ns`; `sim_period_ns`, when set, is ≥ 1 (`exactly_one_cadence`) and a plain
whole number ([`written-times.md`](written-times.md)).

**Windowed business rule (dimensional).** One rule runs **only when
`build_query_specs` receives a window** — a full export is untouched — and lives in
[`windowing.py`](../../src/fabulexa_forge/exporters/dimensional/windowing.py).
Every always-on rule of the full export applies to each horizon compile at the
same point it applies to the one-shot path; `KeyColumnsStable` (every `key` column
of every table a horizon-invariant channel, whatever its delivery class) and
`ReservedTableName` are among them ([`dimensional.md`](dimensional.md) § Validation
Rules), so no static windowed-only refusal exists.

| Rule | Rejects | Error message |
|---|---|---|
| `WindowKeyDuplicate` | Against the data, `upsert` tables only, on an unmarked bundle: the declared `key` is not unique in the end-horizon relation. On a marked bundle the window delivers the table as a snapshot with a `window-key-duplicate` notice instead (§ Horizon windowing, the marked-bundle fallback) | `"table '{table}': key {key} is not unique at the window horizon ({n} duplicated key values); an upsert-delivered table reconciles by key, so declare a key that identifies one row"` |

**Invocation rules (driver).** Regime match (`period` ⇒ anchor resolved;
`sim_period_ns` ⇒ no anchor); fingerprint stored == computed before any window is
derived; cursor parses with a known `cursor_format_version`; cursor not lost (per the
fresh/lost boundary above); range bounds both present, parseable in the active regime,
`from < to`; range target does not already exist; `--next` xor `--from`/`--to` (a
usage error on stderr, exit 1, before the emit opens).

## Rationale

- **The cursor is bookkeeping, not semantics.** A window is a pure function of its
  range, so the cursor only selects which range runs next. This is what lets DuckDB
  commit the cursor inside the data transaction and lets CSV re-derive an identical
  window after a crash — cursor/data drift cannot produce a wrong window, only a
  repeated one.
- **A window horizon is a slice end.** The alternative — selecting rows out of the
  un-truncated full export by a per-grain window key — has to refuse every column form
  through which a value could depend on data past the window, an open-ended rule set
  (ten at its peak, each rejecting a config that exports fine one-shot), plus a type-1
  snapshot whose population was the end of the run and an SCD-2 regime that needed a
  physical `__rows` table, a bookkeeping column, and a view to stay append-only.
  Compiling the unchanged full export over the truncated tape makes every value honest
  at its horizon by construction, so drip ≡ one-shot rests on the bridging theorem plus
  reconciliation by key, and the only rule left is that an `upsert` table's key be a
  stable row identity. A horizon compile costs a fraction of a second on a
  half-million-row bundle; the design was established empirically over every
  dimensional recipe before it was built, and the acceptance suite that drove it
  (drip-then-`compare` against the one-shot export; window k against a test-side
  producer slice at the cutoff) is the regression gate. The suite generates a case
  for every dimensional, source and base recipe that takes a cadence (a recipe whose
  config pins `base.slice_at` cannot, so it generates none); the recipe world puts a
  membership transition on each side of every day cutoff — an interval joined in a
  window with its leave masked open, an open interval closing in a later window, a
  join and a leave at one instant, a leave at a window's first instant, a wait still
  open at the tape's end ([`../recipes/README.md`](../recipes/README.md) § The recipe
  world).
- **Drip ≡ one-shot holds on real emits.** On the security-logs and nhs emits of
  composite `5f64ab82` — security-logs weekly (13 windows), nhs monthly (36) — the
  dimensional, source and base drips each reach drained with every window emitted,
  equal their one-shot DuckDB export under `compare --tables <author tables>`, and
  equal the one-shot export of a producer slice at the mid-tape cutoff; the five QA
  gates pass on every one-shot export, `validate` passes every check (C1–C13,
  C15–C20) on both emits, and a second nhs source drip is content-identical to the
  first. Each case's membership collection crosses the cutoffs: the security-logs
  `engine__decision.bindings` junction, the nhs `consultant.capacity__holders` fact
  and junction.
- **Every window peaks under the working bound.** The working bound is 4 GiB peak
  resident memory. Measured per invocation (`/usr/bin/time -v`), each run alone on the
  host at the default thread cap and THP `madvise`, every window of the six drips is
  under it: with no DuckDB memory limit the highest is 3.41 GiB, and under the default
  3 GiB limit ([`reader.md`](reader.md) § DuckDB resources) 3.465 GiB — both
  security-logs' source drip, window 13. Under the limit the largest one-shot is
  security-logs' source export at 2.56 GiB. A source window's peak tracks the tape
  behind it, its last window 1.35 times its one-shot ([`source.md`](source.md)
  § Incremental composition); a base window peaks near its one-shot (1.05–1.28 times).
  A dimensional window still peaks well above its one-shot — 2.52 times on
  security-logs (2.18 GiB against 0.87) and 3.80 times on nhs (1.61 GiB against a
  0.42 GiB one-shot) at its last windows, growing with the tape behind each window; the
  presenter materialization reduced it from 3.68 and 7.25 times. It is under
  the bound with room, and is revisited if a larger emit pushes a dimensional window
  toward 4 GiB. Peak figures taken before 2026-12-04 were measured with THP `always`,
  under which the same compiles peaked between 5 % and 65 % higher.
- **`upsert` by default, `append` only where total.** Delete-by-key-then-insert is
  correct for every table with a stable unique key; insert-only is an optimization
  admitted only where every channel is provably invariant, because a wrong `append`
  leaves a stale row the reconciliation test catches but a consumer would not.
- **A marked bundle's repeated key snapshots the window; an unmarked one refuses.** A
  corrupted bundle exports as well as it can, and a duplicated record, a tie's
  zero-length versions and a closing version all repeat a key a drip delivers by key;
  refusing would leave a corrupted bundle undrippable that exports one-shot. A
  replace reconciles by construction through a write path the writer already has.
  Key-closing the delta (delivering every row that shares a delta key) is also correct,
  but adds delta machinery used only by corrupted bundles. On an unmarked bundle a
  repeated key is a config error — a rendered key colliding — and the refusal names its
  remedy, so the fallback is marked-only. A drip of a corrupted published world
  whose per-window replace is too slow to use would reopen this, with key-closing as
  the named alternative.
- **The ordinal amendment is regime-uniform.** An `ordinal.order_by` naming a
  rendered-time column orders by its raw-ns source in **both** full and windowed export
  (see [`dimensional.md`](dimensional.md) § Derived columns); it is what lets an
  ordinal over the grain's raw time key count as horizon-invariant.
- **Period boundaries resolve narrowly; author input fails fast.** A `base_date` or a
  range bound is author input interpreted narrowly — a DST gap/fold is rejected unless an
  offset settles it, which a range bound may carry. Period
  boundaries are derived calendar structure that must always exist, so they resolve to
  the earliest valid instant at or after the civil time. "The period starts at the
  earliest instant of its first civil moment" is a canonical reading, not an invented
  value.
- **A range never appends.** All drip state lives in the output target; a range is
  stateless by definition, so it writes its own fresh target rather than splicing into
  drip state. Re-driving one past window is a range to a fresh path.

## Boundaries

- **A fanning membership FK on a records grain has no stable row identity.** A
  records-grain fact whose `fk via: membership` `where` selects more than one binding
  fans one record into several rows; keyed on the record it fails `WindowKeyDuplicate` (an unmarked bundle),
  keyed on the FK it fails `KeyColumnsStable` at load (the binding is not invariant on
  a records grain). Declare it as a membership-grain fact — the binding *is* the row
  there, keyed `(record_id, joined_sim_time, …)`.
- **Base keeps its state-at snapshot.** Every base table is already a per-window
  snapshot at the window's `end_ns`; it is honest and reconciles by construction,
  so it does not route through the two-horizon compile.
- **Trunk-only.** The `SingleBranch` guard stands; the fingerprint includes the sole
  branch's `fork_path`, so a branch-aware cursor (Stage 5) extends the key rather than
  reworking it.
- **CSV + DuckDB only.** Parquet is a later writer.
- **No reset verb.** The output target *is* the state; deleting it is the reset.
- **`init` proposes no cadence.** It proposes the dimensional config; the `incremental`
  block is authored by hand (Principle #7 — cadence is never defaulted).

## Related

| Document | Why |
|---|---|
| [`dimensional.md`](dimensional.md) | One mode the driver wraps — grain semantics, SCD-2 `LEAD`, derived columns (incl. the ordinal amendment), the timestamp anchor |
| [`source.md`](source.md) | The other mode the driver wraps through the horizon compile — `state` / `junction` snapshots, the appended event-log delta |
| [`playback.md`](playback.md) | The seam whose tier-2 `window()` runs this driver's horizon compile and whose `state()` defines the horizons it reconciles to |
| [`anchor.md`](anchor.md) | The single `EffectiveAnchor` calendar windows resolve through |
| [`temporal-elections.md`](temporal-elections.md) | The election vocabulary the ordinal invariance reading is election-aware over |
| [`declared-keys.md`](declared-keys.md) | The `declare_keys` capability and its per-write-regime window gating |
| [`companion-artifacts.md`](companion-artifacts.md) | The README + manifest pair each emitting invocation rewrites whole-state; the census and fingerprint exclusions it motivates |
| [`references.md`](references.md) | What a windowed export's references state, and which a range marks `partial` |
| [`supplements.md`](supplements.md) | Supplement tables — `snapshot` every window, the fingerprint's `supplements` map, the removed-directory naming the source-is-output gate reads |
| [`date-dimension.md`](date-dimension.md) | The generated calendar — `snapshot` every window, the per-window range guard, the `date_ref` value-channel reading |
| [`reader.md`](reader.md) | The `Emit` / `Sidecar` surface the driver reads through |
| [`derivations.md`](derivations.md) | The truncated tape every horizon compile runs over, its `tape_end`, and the presenter's translated `ref_index__` order |
| [`defect-visibility.md`](defect-visibility.md) | Where each declared defect shows in each mode, drips included |
| [`../../contract/base-format.md`](../../contract/base-format.md) | The vendored contract carrying the relied-on `slice_at` and row-order guarantees |
