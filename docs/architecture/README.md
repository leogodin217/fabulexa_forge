# Architecture

Design index for the Fabulexa composite export package. Read `../../CLAUDE.md` first
for principles, the boundary, and vocabulary. For the feature inventory + status (what
each mode does, what's shipped), see [`../CAPABILITIES.md`](../CAPABILITIES.md); this
doc owns the design and build order.

## Per-subsystem design docs

| Doc | Subsystem |
|---|---|
| [`bundle.md`](bundle.md) | The input, understood — consumer-side orientation to the bundle: where emit data comes from, table-genre semantics, inherited guarantees, mechanism vs presentation columns, single-branch facts. Informational companion to the vendored contract |
| [`reader.md`](reader.md) | The base reader — open + version-gate an emit, expose the typed sidecar, the records-column taxonomy (the one classifier every records-column consumer reads through), the structural-temporal surface (the one answer to which structural columns carry a sim-time instant and which may change after creation), the `types` / `lifecycles` / `engine_kinds` registries and `role_of`, the strict `presentation_keys` registry view, the row-tuple + batched (one cursor per answer, the session zone copied onto it) + columnar query surfaces, the DuckDB resources (thread cap, memory limit, spill directory; each an environment override), the faithful-read SQL builders (the sole faithful namer of base tables) |
| [`conformance.md`](conformance.md) | C1–C13, C15–C20 conformance — `validate` / `fabulexa-forge validate`, the independent codec, the registry-consistency check, comparison sources |
| [`derivations.md`](derivations.md) | The derivations layer — interpretive shared folds between the reader and the modes; the versioned-intervals, reference-resolution (a hop graph over fixed and any-kind references), row-state-events (two-scope: a change-scope set governing `u` event membership × an independently-scoped after-image projection; the tracked after-image one window pass), membership-events, state-at (horizoned + end-of-tape), membership-state-at (with `join_index`), the copy rank (`copy_rank`, one per records row of a repeated `record_id`), the opt-in `record_identity` fold keyword, the membership folds' always-carried `join_index` and join order, record-index (`record_id` → `record_index`, horizoned + end-of-tape), presentation-key, and recorded-trail (`record_id` → last recorded content change) residents — state-at and row-state-events carrying an any-kind reference as id plus `ref_kind__` — plus the truncated-tape surface (`open_truncated_tape` — the emit as a producer slice at T, any-kind references carried, opened by the seam's `state()` and the dimensional windowed compile alike), the layer contract (purity / anti-weld / traceability / temporal honesty), the fold-vs-join-relation reading of the determinism rule, the single-branch guard |
| [`dimensional.md`](dimensional.md) | The dimensional exporter — `mode: dimensional` star-schema reshape over the declared record types (config grammar, grains, the reference graph with any-kind edges, FK closure over the destination population, `lookup` enrichment, the declared-domain predicate notice, the contract-added columns, SCD-2 versioned on projected tracked columns, writers, `export` / `init` from the registries) |
| [`source.md`](source.md) | The source exporter — `mode: source` as the author-declared app database: the declared-table grammar (populations → named tables), the `state` / `junction` renders and the single polymorphic event log, per-table `columns` / `rename`, referencing columns over declared targets (the any-kind `<p>` / `<p>_kind` pair, opt-in `origin` / `origin_number`, `join_index`), `updated_at` as the recorded trail, the `elected-key-duplicate` notice, row selection (the creation-constant `where` on source column names, domain-checked, evaluated on membership units through the owner parent lookup) and the selection-aware event-source disjointness gate, the author-declared domain vocabulary (`kind_labels` / per-source `item_type` / `rename`) resolving kind-name-as-value and `changes`-key surfaces, operational presentation defaults, the mandatory wallclock anchor, corrupt→source composition, the cross-mode incremental driver's horizon compile (`state` / `junction` snapshots and the appended event-log delta over the truncated tape), and the `init --mode source` proposal engine |
| [`base.md`](base.md) | The base exporter — `mode: base` flat projection: one row per record per records kind, no declared-table grammar and no event log, every output table the state-at reconstruction of one kind materialized as a table. The three horizons (tape's end · inclusive `slice_at: T` · per-window under incremental) as three entry points into the shipped state-at resident, the record-index key columns (a `<kind>_key` self key and a re-derived `<p>_key` per reference edge over its declared targets, emitted beside the id-space encoding; an any-kind edge with its `ref_kind__<p>`), `origin` / `origin_number` from the origin relation, the `slice_only` omit-with-notice posture, operational presentation defaults with `exclude` (one list of kinds) / `rename`, cast-back to sidecar types, the optional anchor (raw-ns fallback), and the point-in-time subsumption position |
| [`streaming.md`](streaming.md) | The streaming exporter — the `fabulexa-forge stream` delivery driver: author-declared streams (the `streams` list of named `KindStream` / `MembershipStream` declarations — the stream name is the topic; one kind per stream, per-stream `properties` / `fields` projections, payload-independent event sets) over two content axes — `state-changes` (`history` replayed as an ordered `c`/`u`/`d` CDC stream) and `membership-events` (the `membership__<K>__<p>` interval tables unpivoted into an ordered `join`/`leave` stream) — and the content × format × sink model (`StreamConfig`, cross-stream merge + global `seq`, Python-side `ts` rendering, `jsonl` + `debezium` formats — per-stream value schemas, the `route_table` leaf + `table_identity` masquerade — to stdout, per-topic files, or a Kafka broker with topic pre-creation and CLI/config/env bootstrap resolution), plus the author surfaces the batch modes carry: bare-name after-image keys with per-stream `rename` under one naming authority (published identity surfaces renameable by their contract column names), the per-stream `identity` projection (which gated identity surfaces the after-image publishes beside the elected message key), the kind vocabulary (`kind_labels` value mapping + per-stream `kind_label` feed presentation) wherever a kind name renders as a value, constant-gated row selection (`where` on both shapes, through the shared selection spine), and author-narrowed change scope (`only` / `ignore`). The fourth key-election consumer (the elected surface is the message key, every published surface running the election's gates) and home of the `init --mode streaming` proposal engine. Bounded reading: one query per stream (fold, render, `where` semi-join, the stream's order key), read in batches and merged lazily. Engine-written columns as payload; an any-kind reference as the `<p>` / `<p>_kind` pair; `where` keyed by base column names; membership tables through the reader's locator. Composes the derivations row-state-events (two-scope) and membership-events folds |
| [`streaming-pacing.md`](streaming-pacing.md) | The streaming pacing surface — realtime delivery of the `seq`-stamped event stream so a finished run replays as a live feed: clock resolution (`ClockConfig` × `--speed` / `--idle-cap` / `--fast`, CLI-wins-per-knob), the drift-free release schedule keyed on `event_sim_time`, paced per-line-flush sink delivery, and the timing-only / determinism invariants. A post-merge timing overlay composed by the streaming driver |
| [`streaming-mixer.md`](streaming-mixer.md) | The streaming mixer scheduler — the headless, operator-driven release core that replays a finished emit as a live mixable feed: a mutable `ControlState` (master `Transport` + per-topic `TopicDials`), an evolving `FrontierState`, the pure per-tick `advance` (master frontier × per-topic lag / rate / mute edges), and the async `schedule_releases` driver over per-topic FIFO buffers filled from a primed `MixerFeed` only as far as the frontier. A deliberately non-deterministic *sibling* of `pace_events` that perturbs delivery timing only |
| [`mixer-control-plane.md`](mixer-control-plane.md) | The mixer control plane — the `fabulexa-forge mixer` driver that turns the headless scheduler into a live, operator-driven performance: a single-event-loop asyncio app that opens an emit, seeds the scheduler, serves the FabulMixer control API (play / pause / re-speed the master transport; lag, rate-limit, or mute each topic mid-run), and delivers to Kafka. The mutable `MixerRunState`, the launch lifecycle (sync setup → async serve), the lock-free single-loop consistency rule, the wire models (the backend mirror of the shared control-API contract), the async `KafkaSink`, and the producer-side tier-1 meters derivation. Kafka-only; behind a `[mixer]` extra composing `[kafka]` |
| [`mixer-consumer.md`](mixer-consumer.md) | The mixer consumer-side instrument — the optional, `--consumer`-gated downstream half of the FabulMixer performance: a pure timing simulator on the same `fabulexa-forge mixer` event loop that subscribes a real `KafkaSource` to the producer's topic set, pulls each topic at an operator-set `ingest_rate`, and reads only record timing metadata (`.topic()` / `.timestamp()` / `.offset()`) to derive a global watermark (`min` across data-bearing topics), tumbling-window firings, and enrichment-join null health. A second control + derived-state pair (`ConsumerControlState` / `ConsumerState`) with the pure `ingest` tick and async `run_consumer` driver, mirroring the producer's `advance` / `schedule_releases` split; its meters and gated `/api/consumer/*` routes. Reads the broker only — never the bundle |
| [`slice-only.md`](slice-only.md) | The export-wide `slice_only` policy — no exporter output value, row membership, linkage, or ordering derives from a `slice_only` column's value: the policy population (engine-written columns included) and read taxonomy, per-mode enforcement (dimensional refusal + `lookup` constant-regate, source and base omission, streaming refusal), and the column-projection-only invariance |
| [`row-predicates.md`](row-predicates.md) | The config row-predicate grammar every mode's selections share — a value, a list that may name `null`, or the exact complement `{not_in: …}`; which side of a unit each `where` key reads (the records row, the owner, the membership row, a history or journey row); the one rendering authority |
| [`selection-spine.md`](selection-spine.md) | The shared selection device — the one value check (castability, the declared domain, the close match), the form rule that decides whether two selections are disjoint, and the fan-out-free, horizon-free parent lookup a membership unit reads its owner through |
| [`state-selection.md`](state-selection.md) | Lifecycle state selection — the `state` selector on every unit over records: a table holds the records in the admitted states at its horizon, a stream or event log shows them entering and leaving, and the two agree at every horizon |
| [`declared-keys.md`](declared-keys.md) | The opt-in `declare_keys` capability on the base and source modes — the sidecar's `presentation_keys` claims (plus the contract's record-identity guarantees) resolved at plan time into per-table `PRIMARY KEY` / `UNIQUE` declarations, materialized as real DuckDB constraints (full and windowed), reported undeliverable under CSV via `keys-not-declarable-csv`; claims read through the reader's strict accessor, never validated against data |
| [`key-election.md`](key-election.md) | The cross-mode key-election surface — the `keys` config block electing, per kind, which identity surface (`record_id` / `record_index` / `presentation_id`) presents as a table's exported identity, with every referencing column rendered in its target's elected surface: the election grammar, the static resolution gates (kind existence, the `presentation_id` claim requirement, dim-key agreement), the identity join relations and the render-time elected-key uniqueness guard, per-mode rendering (source's declared tables and event-log `item_id`, base's elective id-space value surface, dimensional FK inheritance + dim-key agreement, streaming's elected message key + after-image render sites), cross-kind junction member columns, the derivation/publication identity layer split (complete folds, author-projected publication), and `init`'s election-menu `keys` proposal — a uniform `record_index` active line plus per-kind commented alternatives, gate-clean by construction |
| [`notices.md`](notices.md) | The notice channel — the package's one informational output surface, a mode-neutral top-level module (`fabulexa_forge.notices`, re-exported by the playback surface): the frozen `Notice` record, the required caller-supplied `NoticeSink`, determinism/severity/timing rules, the notice-code registry, and the CLI's stderr rendering |
| [`anchor.md`](anchor.md) | The effective-anchor resolution surface — origin/zone precedence over sidecar `runtime` + `rebase` config + CLI flags, DST/ambiguity rules, the one `EffectiveAnchor` (and `render_anchor_temporal_expr`) every wallclock mode renders through |
| [`temporal-elections.md`](temporal-elections.md) | The cross-mode temporal-rendering election surface — author-electable `date` / `time` / `timestamptz` instant renderings and an `interval` elapsed-duration rendering over the one shared vocabulary, a declared VARCHAR→`DATE` parse, the anchor-required business rule, DST/precision/determinism posture, and the per-mode attach points on the dimensional, source, and base exporters |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The cross-mode value-rendering election surface — author-elected renderings of payload column values over one property-first `render:` map shared with the temporal family: `decimal` (DOUBLE → exact `DECIMAL(p, s)`, ties away from zero, loud overflow), `instant` (a payload BIGINT declared a sim-instant, rendered through the temporal vocabulary and the anchor), and `json_keys` (owned by the next doc); per-mode attach points (source/base render maps, dimensional's derived pair, streaming's per-stream text-only map), the source event-log election-reach rule (`ElectionKindConflict`, changeset diffs taken before rendering), and the one-authority-per-election determinism statement |
| [`json-keys.md`](json-keys.md) | The `json_keys` election in every mode — a JSON column published by named top-level keys (`keep`), with named numbers rounded (`round`): what a cell shows, why a write to a left-out key is no log update, stream event or type-2 version (the folds' `kept_keys`), what `keep` does not hide, the `json-key-unseen` notice, what an error, the README and the manifest may say, the two batched DuckDB functions |
| [`writers.md`](writers.md) | The output adapters — the generic relation → file/table serializers (non-temporal CSV / DuckDB serialization is documented with their consumer in `dimensional.md`; the pinned temporal text forms for the four elected types are owned here) |
| [`companion-artifacts.md`](companion-artifacts.md) | The companion artifacts — the README + manifest pair every file-writing export invocation deposits beside its datasets: the `<prefix>-readme.md` / `<prefix>-manifest.json` naming and placement, the writing rules (post-data, refused over an earlier CSV run, rewritten beside a `.duckdb` file, undone with a failed full export, whole-state rewrite per emitting incremental window), the required `title`, the author `readme_overlay` H2-slot grammar (`overview` / `scenario` / `table: <name>`, exact-match, plan-time drift alarm), the README written for the person who opens the data (coverage line, one-voice overview, text chosen by the table shapes the export holds, delivery lines of a windowed export, the column line, the words forge's text may not use), the pinned-byte-form manifest transcribed from the materialized Arrow schema, and the determinism / sourced-values / inertness invariants |
| [`references.md`](references.md) | Where references point — the entry every reference column carries in every mode (target table and column, the rows it speaks of, whether a value may have no row there), how the source, base and dimensional plans resolve theirs, what a `--from` / `--to` range marks `partial`, and the gate that proves the entries on the exported rows |
| [`documentation-channel.md`](documentation-channel.md) | The documentation channel — the bundle's five documentation surfaces (per-column `description`/`unit`, `tables[].description`, `enum_domains` glosses, `scenario_description`, the contract's pinned structural-column strings) forwarded end to end: the single-source column-inheritance rule with its author-first per-column `description` override, the author-first table-level `description` override (both attached in each companion-writing mode's addressing idiom), the contract's structural strings reworded for an export's reader, the forge-pinned event-log table + column documentation, the forge-authored descriptions of computed columns (dimensional's four modes and base's numbers, `computed_docs`), plan-compile provenance carriage (`ColumnProvenance` / `KindValueEntry` / the author-description map and table-level facts on `QuerySpec` / `TableReport`, forwarded by both report-assembly sites), the companion README/manifest data dictionary, the YAML-comment `init` annotations all three proposal engines share, and the corrupter base-emit writer's attribute forwarding — all over the reader's `Sidecar.documentation()` view |
| [`supplements.md`](supplements.md) | Supplementary tables — the `supplements` block on `ExportConfig` (dimensional only): author-supplied tables carried verbatim into the export as ordinary tables, the manually-entered-warehouse-data case. The declaration (`SupplementDecl`: name, ordered typed `columns`, exactly one of `file` / `rows`, presentation prose), the loader (`load_supplements` — CSV read once, hashed, header-checked, resolved to text rows beside the config like `readme_overlay`), the pinned type vocabulary and the verbatim DuckDB `VARCHAR` cast, the `VALUES` relation compiled to a `QuerySpec` with its three pre-write gates (reserved name, `TIMESTAMPTZ` anchor, `TRY_CAST` cell probe), the source-is-output gate over the sites' pure naming functions, and the per-consumer contract (dimensional append, incremental `snapshot` + fingerprint, shaped playback, manifest `tables[].supplement`, pack members) |
| [`date-dimension.md`](date-dimension.md) | The date dimension — the opt-in `date_dimension: {from, to}` block on `ExportConfig` (dimensional only) materializing `dim_date`, a forge-generated calendar with a pinned thirteen-column set and an `INTEGER` `yyyymmdd` key, one relation over the declared inclusive range compiled to a `QuerySpec` in the supplements' consumer slot (dimensional append, incremental `snapshot`, shaped playback, manifest `tables[].calendar`); the `date_ref` column mode beside `fk` — a calendar key from a structural instant's local date in the anchor zone, a parsed date string, or an `scd: type2` dim's version-window bound (`{scd_window: valid_from \| valid_to}`, the `date` election over the versioned reconstruction's bounds, `DateRefWindowBoundRequiresScd2`, no provenance and a `window_bounds` report entry for the dictionary), every shape through the one `date_key_expr` authority, joining the mode's business rules under their existing identities; the range guard `DateRefOutOfRange` as the last pre-write gate; the manifest's `columns[].references`; and the forge-pinned calendar dictionary. Principle #3's generated-calendar exception |
| [`incremental.md`](incremental.md) | The incremental export driver — `--next` / `--from` / `--to` window-at-a-time export over the dimensional, source, and base modes: calendar/sim-time regimes, the dimensional horizon compile (the full export over the truncated tape at the window's two horizons, delivered per table as `snapshot` / `upsert` / `append` by a static delivery class, reconciled by the declared key; `KeyColumnsStable` and the reserved table-name rule always-on at load so no static windowed-only refusal exists, `WindowKeyDuplicate` the one data guard; the compile over a table selection and the horizon economy — the start horizon opened only for a delta-bearing compile), the cursor + fingerprint, drained detection |
| [`playback.md`](playback.md) | The playback seam — the caller-driven, pull-only, deterministic library surface driving an emit as a tape: tier 1 (primitive `events` / `snapshot` / `seek` over atom populations, below the modes: bounded per-atom SQL reads merged lazily, an SQL-counted `seq` offset, a total copy order, the records row's identity surfaces under a per-selection projection, the any-kind pair, `join_index` on every membership answer, collections by the engine's names, the marked-bundle notices through a required sink) and tier 2 (shaped `window` / `state` over a declared target shape, above the modes — `window()` the mode's horizon compile per delivery class, `state()` the full export over the truncated tape — for a source shape the source horizon compile at T, elected-key check included; per-ask `tables` selection on both — a projection over the whole-shape compile with projection invariance, atomic asks, guard locality, and static completeness at open — and the horizon economy), one inclusive-T event-time line, the consistency algebra, the canonical order + entry-point-invariant `seq`, the truncated-tape `state` compile, permissive totality, every published call under 4 GiB at real scale. Loom's view of it: [`../migrations/loom-base-format-15.md`](../migrations/loom-base-format-15.md), and what base format 19 adds: [`../migrations/loom-base-format-19.md`](../migrations/loom-base-format-19.md) |
| [`stream-playback.md`](stream-playback.md) | The stream-shaped playback head + render surface — `StreamConfig`-bound replay of the streaming exporter's event feed: a sidecar-only open, bounded `events` (pure row selection, entry-point-invariant `seq`, reading stopped at `end`), `seek` (Debezium snapshot-then-stream — the `r` phase over records live at T, compaction semantics, the seek-state equivalence), `topics()`, and the pure per-event `StreamRender` (body/key bytes, epoch-ms record timestamp, per-event `(topic, table-identity)` value-schema resolution) — the seam's one byte-producing contract, consumed by the `stream` delivery driver (the driver adds no bytes) |
| [`config-docstrings.md`](config-docstrings.md) | Developer convention for documenting the export-config Pydantic models — the three channels (class / attribute / validator docstring), allowed/disallowed field prose, and the structural enforcement test. A cross-cutting authoring convention, not a subsystem |
| [`defect-visibility.md`](defect-visibility.md) | Defect visibility over a corrupted bundle — forge's promise to a grader that every declared defect is visible in each export mode that exports the damaged data: the visibility definition and scope limits, the four cross-mode rules (a reference renders its own cells or the translated order through the corrupter's recorded orphan key; tape's-end authority with the `r` / closing-version reconciliation; same-instant ties as ordered sub-events; one output row per bundle row of its grain), the defect × mode table, what `defects.json` version 3 promises, and the real-emit check (Claim 23; the chained-collide gap closed, re-checked on security-logs) |
| [`corrupters.md`](corrupters.md) | The corrupter family — the `CorruptConfig` grammar shared by twelve operations (family A's `null_cells` and `mutate_cells` — the latter eleven type-preserving wrong-value transforms — family B's row-set operations `duplicate_rows` (exact, near-duplicate `jitter`, or conflicting-duplicate `mutation`), `delete_rows` (row removal and its referential/pin/history wake), and `insert_rows` (phantom-row injection under a fresh, plausible id); `schema_drift`; family D's `dangle_reference` and `mispoint_reference` (a sentinel-pointing and a wrong-but-real donor-pointing referential defect, the latter optionally constrained to a point-in-time dangling reference); family C's `freeze_series` / `drop_events` / `shift_sim_time` over `history`'s temporal dimension; and family E's `distort_intervals` over the membership tables' SCD-2 interval timeline (overlap an adjacent interval pair, shrink an interval into a coverage gap, or invert a closed interval's timing columns)): a five-way table selector (`table` / `tables` / `glob` / `category` / `record_kind`) with exact-or-pattern column entries, the pooled `Amount` distribution, and the optional biased `placement` axis (`entity_scoped` / `clustered_temporal` / `correlated` MNAR weighted draw); the engine (`corrupt_emit`) that threads the operations over a shared Arrow working set and one working connection under the reader's resource settings; the impact model (each operation reports drafts with acts, one oracle per breakable check mirrors `validate`, a contract-rule oracle labels `contract-only` / `none`), structural breaks (C3, C12) declared like semantic ones, engine kinds and engine-written columns as targets, any-kind references as three-encoding edges; the self-check that refuses an undeclared break; the base-emit writer that regenerates `run.duckdb` + `base.json` with `row_census` recomputed and the `forge_corruption` marker; the marked bundle's best-effort export rule; and the defect manifest (`defects.json`, version 2) — the deterministic, label-grade ground-truth artifact naming every injected defect and every check or contract rule it breaks |
| [`datasets.md`](datasets.md) | The dataset-distribution surface — real producer-emitted example datasets (bundle + authored configs) as self-contained packs on GitHub Releases, named by a manifest baked into the wheel: the authored-allowlist manifest models + offline loader, `fabulexa-forge datasets list` / `get` (anonymous HTTPS fetch, sha256 + size + member-safety verification, failure-atomic extraction, printed next-step commands), the deterministic repo-side pack builder (stamp-from-the-pack, print-never-edit, `open_emit` as publishability gate), and the version-agreement-by-construction hygiene rules |
| [`compare.md`](compare.md) | The compare surface — `compare_datasets` + the `fabulexa-forge compare` CLI verb: the dataset-equivalence verdict (exact relational equality of an actual dataset — DuckDB or CSV — against an authoritative expected forge render, DuckDB) under the forge-owned canonical form (ten canonical type families, Python-side canonical value encoding byte-identical to the C6 codec where they overlap, the UTC-pinned compare session, the interval day-fold), multiset row comparison over the compared-column set, the deterministic bounded `ComparisonResult` report, text + byte-stable JSON renderers, and the `0/1/2` exit-code contract; plus the `--manifests` mode, a per-table row-count diff between two companion manifests where only a table going to zero fails. A pure two-input surface: no emit, no bundle, no tolerances, no scoring |

## What this package is

A downstream consumer of the composite **base layer**. Input is one emit
(`run.duckdb` + `base.json`); output is a differently-shaped dataset (exporter) or a
realistically-broken base layer (corrupter). The contract is vendored under
`../../contract/`, the only coupling this package has.

It is the inverse of the producer, which *writes* the base layer. Where the
producer renders a persisted run into base-layer tables, this
package *reads* those tables and reshapes them.

## Planned package layout

Built stage by stage (Principle #8 — modules appear when their stage lands, not
before). The reader (Stage 1), the dimensional exporter (Stage 2), the derivations
layer, the streaming, source, and base exporters (Stage 3), the corrupter family
(Stage 4), and the playback seam have shipped; Stage 5's remaining prong
(queue-state export) and later stages are planned.

| Module | Role | Status |
|---|---|---|
| `reader/` | The foundation. Open an emit, parse + version-gate `base.json`, expose typed tables/branches/runtime/pins/enum_domains, the `types` / `lifecycles` / `engine_kinds` registries and `role_of`, the per-column temporal pair (`history_tracked` + the `temporal_class` accessor), and the records-column taxonomy, and run conformance C1–C13, C15–C20. The one path every exporter/corrupter reads through. See [`reader.md`](reader.md) + [`conformance.md`](conformance.md). | Implemented (Stage 1) |
| `derivations/` | Interpretive shared folds between the reader and the modes. Pure SQL, anti-weld signatures (sidecar + plain values), one canonical raw relation each. Eleven residents — `history` → versioned-intervals, reference-resolution (reference-path · membership-edge), `history` → row-state-events (per-record `c`/`u`/`d`), `membership__<K>__<p>` → membership-events (`join`/`leave`), `history` + `records__<kind>` → state-at (point-in-time row reconstruction, horizoned + end-of-tape entry points), `membership__<K>__<p>` → membership-state-at (interval containment at a horizon), `records__<kind>` → record-index and presentation-key, `history` + `records__<kind>` → recorded-trail, `history` + `records__<kind>` → state-selection (the records a lifecycle state selects), and `history` → journey (a type's (state, run) intervals over its lifecycles) — plus the truncated-tape surface (base-table presenters + sidecar view rendering the emit sliced at T); owns the single-branch guard. See [`derivations.md`](derivations.md). | Implemented (Stage 3, extended for playback) — eleven residents + truncated-tape surface |
| `exporters/` | Base → different shape. One sub-package per mode, plus mode-neutral modules (`query_spec.py` — the shared compiled-table shape and full-export write dispatch; `output_target.py` — where a run writes: the one rule by which every full export and file stream creates its directories and refuses to write over an existing file or table, and by which a failed full export leaves nothing of its own; `reserved_names.py` — the shared bookkeeping-name check among them). `dimensional` (Stage 2), `streaming` (Stage 3), `source` (Stage 3), and `base` (Stage 3) all ship. The `streaming` mode includes the Layer-A leaf derivation (`streaming/routing.py` — the per-event `route_table` the Debezium `source_table` masquerade reports) and the `init --mode streaming` proposal engine (`streaming/init.py`); `base` is the flat one-row-per-record projection composing the derivations layer's state-at fold as its whole engine. See [`dimensional.md`](dimensional.md), [`source.md`](source.md), [`base.md`](base.md), [`streaming.md`](streaming.md). | `dimensional`, `streaming`, `source` + `base` implemented (Stages 2–3) |
| `corrupters/` | Base → broken base. The engine (`corrupt_emit`), the seeded selection surface (five-way table-selector resolution, pattern column matching, uniform + placement-weighted samplers), the `Corrupter` operation registry (`null_cells` / `mutate_cells` / `duplicate_rows` / `delete_rows` / `insert_rows` / `schema_drift` / `dangle_reference` / `mispoint_reference` / `freeze_series` / `drop_events` / `shift_sim_time` / `distort_intervals`), the impact resolver (`corrupters/impact/`: one oracle per breakable check, the contract-rule oracle) and the set-based `history` mirrors, the self-check, the base-emit writer, and the defect manifest (`build_defect_manifest`, `defects.json` version 2) — breaking conformance on purpose, structural checks included (C3 and C12, from `schema_drift`), every break declared. See [`corrupters.md`](corrupters.md). | Implemented (Stage 4) |
| `config/` | Pydantic config envelopes. `ExportConfig` — the two-tier dimensional grammar plus the cross-mode `rebase` and `incremental` blocks (siblings of `mode`); `mode` is `Literal["dimensional", "source", "base"]`, the discriminator-plus-per-mode-section shape (`mode_section_matches`) validating the named mode's section is present (optional for `base`) and the other modes' sections are absent — additive by construction, so a further shape-mode extends the `Literal` and adds its section. `SourceConfig` (`tables`, `events`, `declare_keys` — the declared-table grammar; its section is required, no bare dump) is `mode: source`'s section — see [`source.md`](source.md); `BaseConfig` (`slice_at`, `exclude`, `rename`, plus the `base_slice_at_excludes_incremental` cross-field rule) is `mode: base`'s optional section — see [`base.md`](base.md). `StreamConfig` — a separate top-level envelope (not a mode), because streaming is a delivery driver, not a shape-mode; it declares `content` × a `streams` list of named declarations (the `KindStream` / `MembershipStream` discriminated union — the stream name is the topic), carries the cross-mode `keys` election block, and reuses `rebase`. `CorruptConfig` — a third top-level envelope, sibling of `ExportConfig` / `StreamConfig`; a master `seed` plus an ordered list of `kind`-discriminated operations sharing one selector (`Target` — five-way table selector, pattern column entries) / distribution (`Amount`, `Distribution`) / placement (`Placement`) grammar. See [`streaming.md`](streaming.md), [`corrupters.md`](corrupters.md). | Implemented (Stage 2 + Stage 3 `StreamConfig` + Stage 4 `CorruptConfig`) |
| `anchor.py` | The effective-anchor resolver. Combines sidecar `runtime`, `rebase` config, and CLI overrides into one `EffectiveAnchor` (or `None`); the single authority for origin/zone precedence and DST/ambiguity validation. Every wallclock mode renders through it. See [`anchor.md`](anchor.md). | Implemented (Stage 2) |
| `writers/` | Output adapters. CSV + DuckDB (Stage 2) ship; Parquet is planned. DuckDB has a windowed path (`write_duckdb_window`) for incremental export. See [`writers.md`](writers.md). | CSV + DuckDB implemented |
| `incremental/` | The cross-mode incremental driver: window math, cursor, fingerprint, drip/range orchestration. Wraps a mode's pure range export (dimensional, source, base). See [`incremental.md`](incremental.md). | Implemented |
| `playback/` | The playback seam. Tier 1 (primitive) — `open_playback` / `Playback` / `PlaybackEvent` / `PlaybackSnapshot` / `PlaybackPosition` over atom selections, below the modes; imports the reader, derivations, anchor, `errors`. Tier 2 (shaped) — `open_shaped_playback` / `ShapedPlayback` / `ShapedTable` over a declared `ExportConfig` shape, above the modes; imports `config`, the modes' pure compile surfaces, the notice channel, and the derivations truncated-tape surface. The stream-shaped sibling — `open_stream_playback` / `StreamPlayback` (`stream.py`) and `resolve_stream_render` / `StreamRender` (`stream_render.py`) over a `StreamConfig`; imports the streaming exporter's pure compile/render surfaces, never its driver. Pull-only, deterministic, permissive; one inclusive-T event-time line. See [`playback.md`](playback.md), [`stream-playback.md`](stream-playback.md). | Implemented |
| `cli.py` | `fabulexa-forge validate \| export \| stream \| mixer \| corrupt \| init`. `export` dispatches on `config.mode` to the dimensional, source, or base engine, carries the `--base-date` / `--timezone` rebase overrides, the `--next` / `--from` / `--to` incremental flags (all three modes), and `--fmt csv\|duckdb`. `stream` replays the base layer as a CDC event stream — `--fmt jsonl\|debezium`, `--sink stdout\|file\|kafka` (`--bootstrap-servers` for the kafka sink), plus the shared `--base-date` / `--timezone` anchor overrides. `mixer` replays the base layer as a live, operator-mixable Kafka feed, serving the FabulMixer control API (`--fmt jsonl\|debezium`, `--bootstrap-servers`, `--host` / `--port`, transport / tick flags). `corrupt <emit_dir> --config <corrupt.yaml> --out <out_dir>` applies a `CorruptConfig`, always writing `run.duckdb` + `base.json` + `defects.json`. `init` proposes a commented candidate config per `--mode` (dimensional / source / streaming). | `validate` (Stage 1), `export` + `init` (Stage 2), `stream` + incremental flags + `mixer` + `init --mode streaming` (Stage 3), `corrupt` (Stage 4) implemented |

## Staged roadmap

The sanitised subset is still rich (long-form `history` SCD-2 change-log, membership,
the declared types, lifecycles and engine kinds, `enum_domains`). We climb it in stages, each shippable and testable on
its own.

1. **Reader + conformance, trunk-only.** Open an emit, validate `base.json` against the
   vendored schema, version-gate, expose tables/columns/runtime/pins/enum_domains as
   typed accessors, reimplement the conformance checks independently (the producer's
   reference conformance checker is a *reference to read*, never a dependency). The
   sanitised subset mandates exactly one `branches` entry (C8 asserts it).
   `fabulexa-forge validate`.
2. **Dimensional exporter, trunk-only.** `records__<kind>` → `dim_<kind>`, `history` and
   membership bindings → `fact_` tables. Typed `prop__` columns read directly (no JSON
   expansion); SCD-2 derived from long-form `history` via `LEAD`. Config envelope,
   writers (CSV/DuckDB), `fabulexa-forge export` + `init`.
3. **Source + base + streaming exporters, trunk-only.** The author-declared
   app database (source), flat/point-in-time projection (base),
   `history`-change-event replay (streaming). The streaming exporter has shipped as the `fabulexa-forge stream` verb —
   `history` replayed as an ordered `c`/`u`/`d` CDC event stream, to stdout, per-topic
   files, or a Kafka broker, composing the row-state-events derivation (see
   [`streaming.md`](streaming.md)). The source exporter has shipped as `mode: source`
   — the author-declared app-database shape: thing tables (`state`), association
   tables (`junction`), and one polymorphic event log, declared through the
   declared-table grammar, composing the row-state-events and membership-events
   derivations for the event log and the state-at derivation for the windowed
   state snapshot (see [`source.md`](source.md)). The base exporter has shipped
   as `mode: base` — the flat one-row-per-record projection, one table per
   records kind with no declared-table grammar and no event log, composing that
   same state-at derivation as its
   whole engine: the tape's end by default, an inclusive `slice_at: T`
   point-in-time horizon on request, or a per-window snapshot under incremental,
   with the wallclock anchor optional (raw sim-time ns otherwise, unlike source)
   (see [`base.md`](base.md)). Timestamp rebasing is a
   cross-mode surface (the effective anchor, see [`anchor.md`](anchor.md)) that
   shipped with the dimensional exporter; each new wallclock mode resolves through it
   and adds only its own representation of the resolved instant — source is the first
   mode that requires resolution rather than falling back to raw integers. Incremental
   export is likewise a cross-mode driver — it wraps both the dimensional mode and the
   source mode's own windowed compile and base's per-window snapshot compile (see
   [`incremental.md`](incremental.md)) — and
   each new mode wires into the same window derivation, cursor, fingerprint, and
   writers.
4. **Corrupter family.** Reuse the reader; write base-shaped output that breaks
   conformance on purpose — semantic checks, and the structural C3 and C12 through
   `schema_drift` — declaring every break in `defects.json` and refusing an output that
   fails a check it did not declare; a marked bundle exports best-effort in every mode.
   Shipped as the `fabulexa-forge
   corrupt` verb — a `CorruptConfig` envelope over twelve operations (family A's
   `null_cells` and `mutate_cells` — eleven type-preserving wrong-value transforms,
   including the family's first reach into `history.value` and into C12 —
   family B's row-set operations `duplicate_rows` (exact, near-duplicate `jitter`, or
   conflicting-duplicate `mutation`), `delete_rows` (row removal, declaring the
   referential/pin/history wake the removal trips), and `insert_rows` (phantom-row
   injection cloned from a donor under a fresh, plausible id); `schema_drift`; family D's
   `dangle_reference` and `mispoint_reference`
   (referential breakage and mis-pointing, the latter's `constraint` mode declaring a
   point-in-time dangling reference); family C's `freeze_series` /
   `drop_events` / `shift_sim_time` over `history`'s temporal dimension; and family E's
   `distort_intervals` (overlap an adjacent membership interval pair, shrink an interval
   into a coverage gap, or invert a closed interval's `joined_sim_time`/`left_sim_time`))
   sharing one
   selector/distribution/placement grammar (class-level multi-table selection and biased,
   MNAR-capable placement), threaded over a shared working set by the engine
   (`corrupt_emit`), which also
   assembles the operations' declared defects into `defects.json` — a deterministic,
   label-grade ground-truth manifest beside the corrupted emit (see
   [`corrupters.md`](corrupters.md)).
5. **Queue-state export.** `membership__*` → queue-state facts (wait time,
   FIFO/priority as SQL). Builds on the sanitised subset (one branch, no
   provenance) — it needs no branch-awareness. **The point-in-time prong of this
   stage is retired:** "`history` replay to any `sim_time` → ML feature-store rows"
   shipped as `mode: base` with `slice_at: T` (see [`base.md`](base.md) §
   Point-in-time subsumption), so it is not built separately. Queue-state is **not**
   subsumed — it reads `membership__*`, derives a different grain, and composes the
   membership-state-at resident rather than per-record reconstitution — and remains
   planned, deferred until a world has priority waits. Its join-order part shipped:
   every membership feed carries `join_index` and the engine's join order.

Each stage is an `arch-design` doc under `pending/` then a sprint.

**Parked — needs a future contract extension.** Branch-aware export (branch selection,
paired-counterfactual, per-branch slices) and provenance lineage columns are out of
reach: the sanitised-subset contract mandates exactly one branch and carries no
provenance. They return to the roadmap only if the contract restores multi-branch /
provenance.

## Inputs and fixtures

The reader, `validate` and every mode are tested without the producer, against
fixture emits **synthesized programmatically** into a temporary directory and read
only through the reader. No emit is committed to the repo for the test suite, and
the producer is never invoked.

### The fixture builder

One builder writes both files of every fixture emit —
[`tests/_support/sidecar_builder.py`](../../tests/_support/sidecar_builder.py)'s
`write_emit`. A test declares types (`TypeDecl`, with `OriginDecl`s), lifecycles
(`LifecycleDecl` / `StateDecl`) and engine kinds (`EngineKindDecl`), and supplies
rows by column name; the builder derives the shape and writes `base.json` and
`run.duckdb` together. Signatures and fields are the definitions in that module;
[`tests/_support/test_sidecar_builder.py`](../../tests/_support/test_sidecar_builder.py)
is the worked example.

**It derives shape, never values.**

| Derived by the builder | Written by the test |
|---|---|
| each type's records column list in the contract's schema order: the structural prefix, each lifecycle's `state` / `run` / `entered` block, the capacity or booking block, parent links (with `ref_index__`) by origin `position`, the author properties with their identity siblings | every row value, structural ones included: `record_index`, `origin`, `origin_number`, `ref_index__`, `ref_kind__`, lifecycle and capacity values |
| each engine kind's structural prefix; its value columns are declared directly | every `history` row, creation-seed rows included |
| `engine_written`, `references`, `references_kinds`, `references_kind_column` and the temporal pair on every derived column — the pair from the default table below | any override of an engine-written column's temporal pair the contract lets a scenario change |
| the `types`, `lifecycles` and `engine_kinds` entries — a type's `collections` from its lifecycles, capacity form and occupying states; an engine kind's from its `element_columns` keys in the order written | each membership table's element columns, and its rows |
| each lifecycle's `enum_domains["<type>"]["state__<L>"]` entry | every other `enum_domains` entry (merged per kind with the derived ones), `pinned_ids`, `runtime`, `presentation_keys`, scenario prose |
| table order, sorted keys, DDL from the declared types, every table's `rows` count, `surface: "published"` | branches (defaulting to the single trunk entry) |

Values are never derived, because a test asserts on them: a fixture whose
`record_index` or seed rows the builder computed would hide the values under test
and make the builder a second producer forge must keep correct.

**Lifecycle order.** The `lifecycles` argument is the scenario's `lifecycles:`
block, in its order. A type's lifecycle columns, and its `types[T].lifecycles`,
follow that order restricted to the type; a `TypeDecl.lifecycles` listing the same
names in another relative order is refused.

**Default temporal pair.** The contract fixes the tracking of some engine-written
columns and leaves the rest a default whose class depends on whether anything in
the run writes the column after creation — a fact about the run, not the column.
The builder pins one default per column, choosing `slice_only` wherever the
contract does not state the column is never written after creation: under-claim
`constant`, never over-claim it.

| Engine-written column | `history_tracked` | `temporal_class` | Overridable |
|---|---|---|---|
| `state__<L>`, `run__<L>` | `true` | `tracked` | no — always tracked |
| `entered__<L>` | `false` | `slice_only` | yes |
| a parent link `<link>` | `false` | `constant` | yes, within `constant` — the contract pins it immutable |
| `capacity__units`, `capacity__queue` | `true` | `tracked` | no — always tracked |
| `capacity__allocated` | `true` | `tracked` | yes |
| `capacity__retiring` | `false` | `slice_only` | yes |
| `booking__next_opening` | `true` | `tracked` | yes |
| `booking__slot_interval`, `booking__horizon`, `booking__min_lead`, `booking__discipline`, `booking__window`, `booking__retiring` | `false` | `slice_only` | yes |

An override replaces the pair for one property and must satisfy the contract's
implications (`tracked` ⇒ `true`; `slice_only` ⇒ `false`).

**Construction nets.** At construction the builder refuses, naming the item: a row
that omits a column of its table or names an unknown one; a row for an undeclared
table; a type or lifecycle name outside the author pattern; a lifecycle not listed
by exactly one type; an origin whose parent is not a declared type; a reference
whose target is not a declared kind; a type's `element_columns` whose keys differ
from its derived collections; a `TypeDecl.lifecycles` out of the `lifecycles`
argument's relative order; a `temporal_overrides` key that is not an engine-written
property of the type, names a column the default table marks not overridable, gives
a parent link a class other than `constant`, or whose pair violates the
implications; an `extra` member the builder derives or takes as its own argument
(`base_format_version`, `surface`, `branches`, `tables`, `types`, `lifecycles`,
`engine_kinds`); an `extra` `enum_domains` entry for a `(type, property)` pair the
builder derives. The written sidecar is validated against the vendored schema.
Catalog agreement (C2) and the records layout (C5) hold by construction.

**Independence.** The builder imports from the package under test only
`SUPPORTED_BASE_FORMAT_VERSION`. It reads the vendored schema from `contract/`
directly and derives schema order from its own reading of the contract — never from
the reader's taxonomy or a conformance check. Its column constructors check names
by that same reading, with their own identity names (`fork_path`, `record_id`,
`record_index`, `origin`, `origin_number`, `ref_kind__<name>`, `ref_index__<name>`,
membership `join_index`) and their own `TemporalClass` literal. A positive fixture
passing conformance is then two independent readings of the contract agreeing, not
a check validating itself.

**Negative fixtures.** A negative fixture is a consistent declaration plus one named
`Defect`: a transform of the sidecar before it is written, a transform of the
database after it is written, or both. The defect declares whether the resulting
sidecar still validates; a defect that breaks the schema (`schema_valid=False`)
skips schema validation, and only that. A deliberately inconsistent sidecar is a
`Defect`, never an `extra`. Literal writes remain only for malformed specimens
below the reader's floor (invalid JSON, a missing registry).

### The spanning fixture and its negatives

The **spanning positive** emit
([`tests/reader/_fixtures_build.py`](../../tests/reader/_fixtures_build.py)) gives
every conformance clause live input: a dimension type and a fact type; a lifecycle
with a terminal, a non-terminal and an occupying state, one record never started and
one re-started; a type with a `made_by` origin, its parent link and a `copies` map,
beside `listed`, `generated` and `arrives` entries; a unit-capacity type with its
queue and holders; an engine kind with a fixed reference and an any-kind tracked
reference; an `engine__decision` row naming a type's lifecycle run through an
any-kind `subject`; `roles__bound` and `roles__output` rows; an engine membership
element column carrying `ids_of_kind_in` (the queue's `elem__eligible`, over its
`prop__serves`); a membership table with rows joining at one instant; `pinned_ids`
including a listed id with no row; `presentation_keys` for one kind. It carries no
`firings` table, no provenance column group, and exactly one branch. It passes
every check.

Each **negative variant** breaks one clause and must fail the check it is named for
and no other, except where the contract couples two checks — then its expectation
names both. Defects that *pass* conformance by design (a duplicate tick) exercise
the boundary that conformance is narrower than the producer's QA suite (see
[`conformance.md`](conformance.md) § Boundaries).

The dimensional mode has its own **spanning dimensional fixture**
([`tests/exporters/dimensional/_spanning.py`](../../tests/exporters/dimensional/_spanning.py)),
which gives every dimensional rule live input: a dimension type with a lifecycle and
two origin entries; a fact type with a lifecycle and a fixed reference to the
dimension; a `made_by` child type with a parent link; a unit-capacity type (queue and
holders); a booking-capacity type, which also carries C12's `engine_written` clause on
booking membership tables, with negative variants removing and changing that field; an
engine kind with an any-kind reference to two types; and a membership table with two
rows joining at one instant. The SCD-2 version-boundary rules, which that fixture
cannot witness (none of its tracked columns changes at an instant of its own outside a
table's projected set), are decided on two `write_emit` emits beside it
([`tests/exporters/dimensional/_scd2_emits.py`](../../tests/exporters/dimensional/_scd2_emits.py)):
a dimension type whose lifecycle changes between its tracked author property's
changes, and a tracked any-kind reference that keeps its id across a change of kind.
No dimensional test writes a `run.duckdb` table or a `base.json` other than through
`write_emit`; a column-SQL unit test that evaluates one expression over a scratch
in-memory table builds no emit.

A later stage that needs multiple branches extends the spanning builder; the
single-branch fixture is enough until then.

Fixtures are named by what they exercise, never by format version: the spanning
fixture tracks `SUPPORTED_BASE_FORMAT_VERSION` (so a version bump leaves the name
correct), and each negative variant is named by the defect it injects. A version
appears in a name only when version-gating is the assertion under test, and even
then by intent (`wrong_version`), not by the literal number.

### Fixture invariants

What keeps the next contract re-vendor cheap — semantic churn is the only cost a
version bump should surface, never version-integer or sidecar-shape churn:

- **The supported version appears as a literal exactly once** —
  [`SUPPORTED_BASE_FORMAT_VERSION`](../../src/fabulexa_forge/__init__.py); every
  other site, the test tree included, imports it. A version-gate negative test uses
  `UNSUPPORTED_VERSION_SENTINEL` — a value the contract has never defined and never
  will — never a neighbouring real version, so a bump cannot quietly turn an
  "unsupported version" test into a supported one.
- **Every fixture emit is written through one function** — `write_emit`, which
  stamps the supported version by default, derives the shape from declarations and
  schema-validates the sidecar against the vendored contract before writing, so a
  fixture that has not learned a new required field fails at construction naming
  the field, not as an unrelated C1 failure at read time. No fixture module writes
  its own DDL or inserts rows positionally.
- **Every value-carrying column that declares temporal attributes is constructed
  through one constructor** — `prop_column` (and `reference_columns` /
  `any_kind_reference_columns` for a reference with its identity siblings), which
  requires the pair together and validates the contract's implication clauses, so a
  defective pairing is never expressible through it (negative variants apply a
  `Defect`). A new paired attribute at the next bump is one signature change, and
  the type checker names every call site.
- **Every identity column entry is constructed through one constructor** —
  `identity_column`, which emits a bare `{name, type}` entry and refuses a name
  outside the builder's own identity names, so a temporal attribute or `references`
  annotation on an identity column is inexpressible through it.
- **Opted-in suites play only conformant emits.** A pytest plugin
  ([`tests/_support/conformance_sweep.py`](../../tests/_support/conformance_sweep.py))
  records every emit `write_emit` writes during a test marked `conformant_emits`, and
  after the test body passes it validates them with the reader's own `validate`
  (C1–C20), failing the test on a failing check — unless the test carries
  `nonconformant_emit(checks=..., reason=...)` naming exactly the checks its emit
  breaks (a repeated `record_id`, the truncated-tape oracle, an unmarked corrupted
  copy). Creation seeds are scenario data the fixture writes, never an adapter's
  side effect. The opt-in is `tests/playback` (its conftest marks every test) and the
  four point-in-time reconstruction files; every other suite is outside it
  ([`playback.md`](playback.md) § Forward constraints).
- **A fixture emit keeps the bundle's two statements in agreement** unless the test
  is about their disagreement. Tracked records cells equal `history`'s as-of value at
  `slice_at`, no series ties, and `slice_at` is at or after every `history` row. C1–C20
  enforce none of the last two and C6 samples, so a fixture can pass every check and
  still disagree; the exporters then render it as a corrupted bundle (sub-events,
  `r` events, closing versions; [`defect-visibility.md`](defect-visibility.md) § Two
  statements of one world). The builder's day-scale `history` under a small default
  `slice_at` is the usual way to break it by accident.
- **Prose is version-free.** The supported version integer appears exactly twice
  outside `contract/`: the code literal (`SUPPORTED_BASE_FORMAT_VERSION`) and the
  status-table row in this README. All other prose — docstrings, comments, arch
  docs, diagrams — names the contract or its sections ('the vendored schema', '§
  Dense record index'), never the integer: the version gate admits exactly one
  version, so 'a v6 shape' carries no information 'the contract's shape' doesn't,
  and decays at the next bump. The version-literal hygiene test enforces this
  against an explicit allowlist; a historical-rationale mention (where the version
  *is* the content) is allowlisted with its reason.

## Status

| Area | Status |
|---|---|
| Project skeleton + standalone-venv boundary | Scaffolded |
| Vendored contract (`base_format_version 19`) | Vendored — re-synced on version bump (`contract/README.md`) |
| Reader + conformance; the batched read surface and the DuckDB thread cap, memory limit (3 GiB) and spill directory; each branch's start (`BranchEntry.forked_at`, a floor field nullable like `parent`) and C8's two start clauses; `QueueSpec.shared_by` as a tuple and `CapacitySpec.gated`, with C12 holding `prop__capacity__open` on a gated type by presence and value; `rate_per` origins read and checked like `made_by` (parent link, C19 key) | Implemented (Stage 1) — [`reader.md`](reader.md), [`conformance.md`](conformance.md) |
| Reader structural-temporal surface — `StructuralInstant`, `structural_instant_columns`, `records_structural_column_is_mutable`; the closed table-category gate at the sidecar structural floor; dimensional / source / base resolving their instant sets through it | Implemented — [`reader.md`](reader.md) § The structural-temporal surface |
| `fabulexa-forge validate` CLI verb | Implemented (Stage 1) |
| Dimensional exporter + config + CSV/DuckDB writers — over the declared record types: the `(column, kind)` reference graph with any-kind edges and the `PathHop` hint, FK closure over the destination population, membership tables located by sidecar entry and keyed on `join_index`, `where` on every grain over its own row, `state` on the records grain, the `journey` grain over several lifecycles of one type (lifecycle-major, one ordered part per lifecycle), `via: value` foreign keys on the history grains, one fact row per (owner, member) through a `via: membership` edge, the contract-added columns' presentation, SCD-2 version boundaries over projected tracked columns, `init` from the type / lifecycle / engine-kind registries | Implemented (Stage 2) — [`dimensional.md`](dimensional.md) |
| `fabulexa-forge export` + `init` CLI verbs | Implemented (Stage 2) |
| Effective anchor + timestamp rebasing (`rebase` config, `--base-date` / `--timezone`) | Implemented (Stage 2) — [`anchor.md`](anchor.md) |
| Incremental export (`incremental` config, `--next` / `--from` / `--to`, cursor; horizon windowing over the truncated tape for the dimensional and source modes — per-table `snapshot` / `upsert` / `append` delivery classes, keyed reconciliation, the acceptance suite `tests/incremental/test_horizon_acceptance.py` over the bed-world recipes, the dimensional compile's materialized multi-read presenters, the source event log built once at the end horizon and narrowed to the window; drip ≡ one-shot on the security-logs and nhs real emits, every window under 4 GiB) | Implemented (cross-mode driver over dimensional + source + base) — [`incremental.md`](incremental.md) |
| Derivations layer + versioned-intervals / reference-resolution / row-state-events / membership-events / state-at (horizoned + end-of-tape) / membership-state-at (with `join_index`) / record-index (horizoned + end-of-tape) / presentation-key / recorded-trail / state-selection / journey residents + the fold classified by a `state` selection + the copy rank (`build_copy_rank_sql`, `build_copy_ranked_row_state_events_sql`) + the opt-in `record_identity` fold keyword, `join_index` always carried by the membership folds, and `ordered` on every fold + the truncated-tape surface + single-branch guard; one as-of rule across every records-row reconstruction (`build_history_asof_join` + the shared window carry `build_tracked_carry_sql`); membership tables through `Sidecar.membership_table` | Implemented (Stage 3, extended for playback, for base's key columns and for source's `updated_at`) — [`derivations.md`](derivations.md) |
| Streaming exporter + `StreamConfig` + `fabulexa-forge stream` (author-declared streams — the `streams` list of named `KindStream` / `MembershipStream` declarations, the name as topic, one kind per stream, payload-independent event sets, per-stream `properties` / `fields` projections, the `keys` message-key election, declared-but-empty topics, the `route_table` leaf + Debezium `table_identity` masquerade; `state-changes`: `history` → ordered `c`/`u`/`d` CDC stream; `membership-events`: `membership__<K>__<p>` → ordered `join`/`leave` stream; `jsonl` + `debezium` formats to stdout / per-topic files / a Kafka broker; bounded reading — per-stream batched cursors, a lazy merge, one sort per stream with a repeat tail only where a records row repeats; the any-kind `<p>` / `<p>_kind` pair, base-column `where` keys, membership tables through the reader's locator, engine-written columns as payload) + `init --mode streaming` | Implemented (Stage 3) — [`streaming.md`](streaming.md) |
| Streaming pacing — realtime delivery (`ClockConfig`: `mode` / `speed` / `idle_cap_seconds`, `--speed` / `--idle-cap` / `--fast`), drift-free release schedule, paced per-line-flush sinks | Implemented (Stage 3) — [`streaming-pacing.md`](streaming-pacing.md) |
| Streaming Kafka sink — `--sink kafka` (`KafkaConfig`, `--bootstrap-servers` / `FABEXPORT_KAFKA_BOOTSTRAP`); one message per event, topic pre-creation (1 partition / RF 1), elected-key keying, flush-before-return; `confluent-kafka` optional `[kafka]` extra | Implemented (Stage 3) — [`streaming.md`](streaming.md) § The Kafka sink |
| Streaming mixer scheduler — `ControlState` (`Transport` + per-topic `TopicDials`), `FrontierState`, the pure per-tick `advance` (master frontier × per-topic lag / rate / mute), and the async `schedule_releases` driver over per-topic buffers filled from a primed `MixerFeed` only as far as the frontier (`fill_buffers`; the feed's idempotent close). The headless correctness core of the FabulMixer live-perform POC | Implemented — [`streaming-mixer.md`](streaming-mixer.md) |
| Streaming mixer control plane — the `fabulexa-forge mixer` driver: sync setup → async serve, the lock-free single-loop `MixerRunState`, the FastAPI control API (`/api/state` · `/api/meters` · `PUT /api/transport` · `PUT /api/topics/{topic}`) mirroring the shared control-API contract, the async `KafkaSink`, and the producer-side tier-1 meters derivation; the emit open while serving, the feed closed before it on every exit path, `--consumer`'s gating set from `streams_with_events`. Kafka-only, behind a `[mixer]` extra composing `[kafka]` | Implemented — [`mixer-control-plane.md`](mixer-control-plane.md) |
| Streaming mixer consumer instrument — the optional `--consumer` downstream simulator: `KafkaSource` read-back, the pure `ingest` tick + async `run_consumer` over a second `ConsumerControlState` / `ConsumerState` pair, per-topic + global watermark (`min` across data-bearing topics), tumbling windows, enrichment-join null health, `derive_consumer_meters`, the gated `/api/consumer/*` + `/api/capabilities` routes, and the `--window` / `--join` / `--consumer-group` / `--consumer-offset` flags. Reads the broker only | Implemented — [`mixer-consumer.md`](mixer-consumer.md) |
| Source exporter — `mode: source` declared-table grammar (author-named `state` / `junction` tables + one polymorphic event log keyed by a dense tape-anchored `id` publishing the log's total order), per-table `columns`/`rename`, referencing columns over declared targets (any-kind pair, opt-in `origin` / `origin_number`, `join_index`), `updated_at` as the recorded trail, the `elected-key-duplicate` notice with one-row-per-record identity joins, operational presentation defaults, mandatory wallclock anchor, corrupt→source composition, cross-mode incremental composition (the horizon compile: `state` / `junction` snapshots, the appended event-log delta), `init --mode source` from the registries | Implemented (Stage 3) — [`source.md`](source.md) |
| Row selection by value — `where` on source state tables, junctions and event-log sources, streaming's two stream shapes, and every dimensional grain: creation-constant records columns (any records column on dimensional's records grain), element and member columns on every membership unit, so a collection splits by role; owner keys through the parent lookup; plan-time value checks; event-source disjointness by the form rule | Implemented — [`row-predicates.md`](row-predicates.md), [`source.md`](source.md) § Row selection, [`streaming.md`](streaming.md) § Row selection |
| Lifecycle state selection — `state: {<lifecycle>: <states>}` on source state tables and records event sources, kind streams (and the seek of the stream head) and the dimensional records grain; enter as `c` / `create`, exit as `d` / `destroy`; registry-checked; a state-split stream materialized to T equals the same split's source table at T (checked on the security-logs emit at four horizons, 0.97 GiB peak, THP `madvise`) | Implemented — [`state-selection.md`](state-selection.md); consumers' view: [`../migrations/lifecycle-selection.md`](../migrations/lifecycle-selection.md) |
| Journey facts and history-value keys — `grain: journey` (nhs's `fact_pathway_state`: nine pathways, 187,301 rows, the export 6.9 s at 0.41 GiB peak) and `fk: {via: value}` (ride-sharing-marketplace's `fact_driver_zone`: 5,777 rows, 1.0 s at 0.27 GiB peak), both THP `madvise`; `init` proposing one `fact_<T>_journey` per lifecycle-bearing type | Implemented — [`dimensional.md`](dimensional.md) § The journey grain, § Foreign keys |
| Playback seam — tier 1 (`open_playback(emit, selection, anchor, notice_sink)` / `events` / `snapshot` / `seek` over keyword-only atom selections; bounded per-atom SQL reads in batches of 8,192 merged lazily, the `seq` offset counted in SQL; `PlaybackEvent` with `join_index`, entry-point-invariant `seq`, the consistency algebra keyed on `(record_id, join_index)`; a total copy order (`copy_rank`); `record_index` / `origin` / `origin_number` identity surfaces, the any-kind pair in both halves, engine-written properties in the default set, collections by the engine's names through the locator, the instance axis on `snapshot`; the marked-bundle `column-absent-from-corrupted-bundle` notices at open) and tier 2 (`open_shaped_playback` / `window` / `state` over a declared `ExportConfig` shape; `window()` the mode's horizon compile; `state()` over a dimensional shape `build_query_specs` over the truncated tape via `base_relations`, over a source shape `build_source_horizon_specs` at T with the log from 0 and the elected-key check; per-ask `tables` selection on both with the three `PlaybackError` gates, projection invariance, atomic asks, and the start horizon opened only for a delta-bearing dimensional selection, never for a source one); one inclusive-T event-time line, pull-only, deterministic, permissive; `last_mutation_sim_time` reserved-output-name posture; every published call under 4 GiB on the security-logs and nhs real emits (highest 3.52 GiB, source `state(slice_at)`) | Implemented — [`playback.md`](playback.md); loom's view: [`../migrations/loom-base-format-15.md`](../migrations/loom-base-format-15.md), [`../migrations/loom-base-format-19.md`](../migrations/loom-base-format-19.md) |
| Stream playback — the stream-shaped head (`open_stream_playback` / `StreamPlayback`: a sidecar-only open, `topics` / bounded `events` (reading stopped at `end`) / `seek` with the `r` snapshot phase (filtered, ordered and render-elected in SQL), `StreamEvent.op` admitting `r`) + the pure per-event render surface (`resolve_stream_render` / `StreamRender`: body/key bytes, epoch-ms timestamps, per-event `(topic, table-identity)` value-schema resolution + the run-level `value_schemas` enumeration under the same key), the engine's `resolve_streams` / `iter_resolved_stream_events` / `iter_resolved_snapshot_events` split, and the `stream` verb delivered over head + render (the driver adds no bytes) | Implemented — [`stream-playback.md`](stream-playback.md) |
| `slice_only` export policy — always-on refusal (dimensional `SliceOnlyColumnRefused` + `LookupColumnSafety` constant-regate, streaming `StreamPropertySliceOnly`), source auto-projection omission + `SourceSliceOnlyRead`, base per-kind omission + `BaseRenameSliceOnly`, `init` skip; the declared class alone decides, engine-written columns included | Implemented — [`slice-only.md`](slice-only.md) |
| Notice channel — `Notice` / `NoticeSink` / `render_notice_stderr` in the mode-neutral `fabulexa_forge.notices` (re-exported by `fabulexa_forge.playback`), required `notice_sink` on every emitting entry point and every playback head, `slice-only-column-omitted` + `elected-key-duplicate` + `reference-unrenderable` + `window-key-duplicate` + `column-absent-from-corrupted-bundle` + `keys-not-declarable-csv` codes | Implemented — [`notices.md`](notices.md) |
| Base exporter — `mode: base` flat one-row-per-record projection (one table per records kind, no declared-table grammar, no event log), the three horizons (tape's end · inclusive `slice_at: T` · per-window snapshot under incremental) composing the state-at derivation as its whole engine, `slice_only` omit-with-notice, operational presentation defaults + `exclude`/`rename` + reserved-name check, cast-back to sidecar types, optional anchor (raw-ns fallback), corrupt→base composition | Implemented (Stage 3) — [`base.md`](base.md) |
| Base record-index key columns — a `BIGINT` `<kind>_key` self key first on every table and a `<p>_key` edge key after each reference property's id-space column, both resolved through the record-index resident at the table's own horizon, edge keys always re-derived; `record_index` / `ref_index__<p>` joining the `rename`, collision, and reserved-name domains; any-kind edges keyed per row over their declared targets | Implemented — [`base.md`](base.md) § Record-index key columns |
| Declared keys — the strict `Sidecar.presentation_keys()` view (one `key` claim per kind, `PresentationKeysInvalidError`), opt-in `declare_keys` on base + source (`TableKeys` on `QuerySpec`, DuckDB `PRIMARY KEY` / `UNIQUE` materialization, full + windowed), the source event log's constructed `PRIMARY KEY (id)` as a third declaration ground beside contract guarantee and block claim, the `keys-not-declarable-csv` notice, dimensional `init`'s natural-key advisory | Implemented — [`declared-keys.md`](declared-keys.md) |
| Key election — the cross-mode `keys` block (`ExportConfig.keys` / `StreamConfig.keys`, `fk.target_key` over three surfaces), `resolve_election` + the `Election` view (one elected surface per kind), the `presentation_id` claim gate on every kind target, the presentation-key derivation, per-mode elected rendering (source, base, dimensional FK inheritance + dim-key agreement, streaming's message key), the render-time uniqueness guard, `init`'s self-gated `keys` proposal | Implemented — [`key-election.md`](key-election.md) |
| Config row predicates — one value grammar on every predicate surface of every mode (scalar, list, `null` inside a list, `{not_in: …}` as the exact complement), the `render_predicate_condition` authority in the shared SQL utilities, and the `PredicateValue` well-formedness rule, a bare `null` refused | Implemented — [`row-predicates.md`](row-predicates.md) |
| Selection spine — the one value check every mode runs at load (`check_predicate_value` over `declared_domain`: `PredicateValueUncastable`, `PredicateValueOutsideDomain`, `PredicateSelectsNothing`), the form rule (`predicates_disjoint`), the registry check on `state`, and the mode-neutral `build_selection_spine_sql` parent lookup, composed by source, streaming and the dimensional membership grain | Implemented — [`selection-spine.md`](selection-spine.md) |
| Streaming authoring parity — bare-name after-image output keys + per-stream `rename` under one naming authority (`resolve_stream_output_columns` / `resolve_membership_output_columns`, read by the after-image assembly and the Debezium schema build alike), the kind vocabulary (`StreamConfig.kind_labels` + per-stream `kind_label`, identity fall-through, masquerade refusal), row selection (`streams[].where` on both shapes, `state` on a kind stream) resolved through the shared checks and spine, author-narrowed change scope (`only` / `ignore`) over the fold's audited set, the required `notice_sink` on `iter_stream_events` / `seed_mixer_run` | Implemented — [`streaming.md`](streaming.md) § Output names and `rename`, § Kind vocabulary, § Row selection, § Change scope |
| Temporal rendering elections — `date` / `time` / `timestamptz` instant renderings and `interval` elapsed rendering via `render_anchor_temporal_expr` (the generalized single shared renderer), a declared VARCHAR→temporal parse over the instant-string family via `render_date_parse_expr` (the closed date + time-of-day directive vocabulary validated by `validate_date_parse_format`, the `DATE` / `TIME` / naive `TIMESTAMP` output derived by the sole authority `date_parse_denoted_type`), the reader's session-zone pin, pinned CSV text forms for the elected types, the `TemporalRenderRequiresAnchor` / `DateParseSourceColumn` / `RenderKeyResolves` business rules, and per-mode attach points on the dimensional, source, and base exporters (including the election-aware ordinal amendment and the `KeyColumnsStable` key rule) | Implemented — [`temporal-elections.md`](temporal-elections.md) |
| Value rendering elections — the unified property-first `render:` map on source declared tables and base render entries (temporal shorthand + `date_parse` + `instant` + `decimal` + `json_keys`, one map so a conflicting pair is unrepresentable), dimensional's `derived: decimal` / `derived: json_keys`, streaming's per-stream text-only `render:` map with codec-seam after-image application, the two rendering authorities (`render_decimal_expr`, `render_json_keys_expr` over the reader-registered `forge_json_keys`), the source event-log election reach (`ElectionKindConflict`, changeset diffs taken before rendering, pinned in-JSON temporal text), the source-type gates (`DecimalSourceIsDouble` / `InstantSourceIsBigint` / `JsonKeysSourceIsVarchar`), the pinned `DECIMAL` CSV text form, and compare's decimal canonical family | Implemented — [`value-rendering-elections.md`](value-rendering-elections.md) |
| JSON keys — `json_keys` with `keep` and `round` on source, base, dimensional and streaming columns; hidden writes dropped by the folds' `kept_keys`, the event log's diff and the type-2 merge; the `json-key-unseen` check in every mode; a column under `keep` described by its published keys; security-logs' source and stream, and the recipe `source/source-json-keys` | Implemented — [`json-keys.md`](json-keys.md); consumers' view: [`../migrations/json-keys-and-csv-cells.md`](../migrations/json-keys-and-csv-cells.md) |
| SCD-2 per-version value renderings — the pure per-row value renderings (`derived: timestamp` / `date_parse` / `value_map` / `decimal` / `json_keys`) on an `scd: type2` dim, compiled through the shared per-column builders bound per source class (the records relation for untracked sources, the versioned reconstruction's cast value for tracked ones), gated by `Scd2ColumnModeSupported`; version structure independent of every rendering, source-class-blind rendering | Implemented — [`dimensional.md`](dimensional.md) § SCD-2 wide reconstruction |
| Parquet writer | Planned (Stage 3) |
| Corrupters — `CorruptConfig` envelope, the selector/distribution/placement grammar (five-way multi-table selection, pattern column entries, `entity_scoped` / `clustered_temporal` / `correlated` biased placement), twelve operations (`null_cells` / `mutate_cells` / `duplicate_rows` / `delete_rows` / `insert_rows` / `schema_drift` / `dangle_reference` / `mispoint_reference` / `freeze_series` / `drop_events` / `shift_sim_time` / `distort_intervals`), the engine (`corrupt_emit`) and its working connection, the impact resolver (check oracles mirroring `validate`, the contract-rule oracle, `contract-only` / `none`), engine kinds and engine-written columns as targets, declared structural breaks, the self-check, the base-emit writer (`row_census` recomputed, the `forge_corruption` marker), the marked bundle's best-effort export in every mode and in playback, family C's series/event units, family E's member-timeline/interval units, the orphan keys `delete_rows` and `dangle_reference` record (`forge_corruption.orphan_keys`, `Sidecar.orphan_keys`), and the defect manifest (`defects.json` version 3, `orphan_key`) | Implemented (Stage 4; ported to the vendored contract) — [`corrupters.md`](corrupters.md) |
| Defect visibility in every export mode — a reference renders its own cells at the tape's end and elsewhere the translated order (key at the horizon, a later record's key, the recorded orphan key, the id in a text column, NULL with `reference-unrenderable`); tape's-end authority (snapshots at or past `slice_at` read records cells; a closing `r` in streams and tier-1 plays, a closing SCD-2 version); same-instant ties as ordered sub-events and zero-length versions, empty source-log `update`s; one output row per bundle row of its grain; the elected-key guard and the drip's repeated-key refusal as notices on a marked bundle (`elected-key-duplicate`, `window-key-duplicate`) | Implemented — [`defect-visibility.md`](defect-visibility.md); real-emit check on nhs + security-logs; the chained-collide gap closed and re-checked on security-logs |
| Compare surface — `compare_datasets` / `fabulexa-forge compare` (dataset-equivalence verdict + deterministic bounded discrepancy report: canonical families, Python-side canonical encoding, UTC-pinned session, multiset row comparison, text/JSON renderers, `0/1/2` exit codes; `--manifests` row-count diff) | Implemented — [`compare.md`](compare.md) |
| Dataset distribution — `fabulexa-forge datasets list` / `get` (offline listing, anonymous HTTPS fetch + sha256/size/member-safety verification + failure-atomic extraction), the wheel-shipped manifest (authored allowlist, builder-stamped fields, version-agreement hygiene test), the deterministic repo-side pack builder; no pack is published for the supported base format (the catalog's `empty_reason`: the datasets-v11 release holds the base format 15 packs, for forge commits before the re-vendor) | Implemented — [`datasets.md`](datasets.md) |
| Companion artifacts — the required `title` (its refusals, `init`'s proposal) + `readme_overlay` config + H2-slot overlay grammar (`load_readme_overlay` / `validate_overlay_tables`), the mode-neutral `write_companion_artifacts` writer over `ExportReport` / `TableReport` (all three file-writing engines + the incremental driver's whole-state rewrite), `TableShape` per table and the README text it picks (`reading_guide.py`), the deterministic pinned-byte-form manifest (version 7), the census + fingerprint exclusions | Implemented — [`companion-artifacts.md`](companion-artifacts.md) |
| References — `ColumnReference` / `ReferenceCondition`, one resolver per file-writing mode over the finished plan, `mark_range_partials` for a range, the manifest's `columns[].references` objects and the README's "joins", `tools/qa/refs_resolve.py --manifest` | Implemented — [`references.md`](references.md) |
| Documentation channel — `ColumnSpec` / `TableSpec` documentation attributes + the `Sidecar.documentation()` view (contract-pinned structural strings, enum glosses via the shared parse floor, scenario narrative), plan-compile provenance + author-description + computed-column maps on `QuerySpec` / `TableReport`, the author-first per-column `description` override (dimensional column entry, source / base `descriptions` maps), the author-first table-level `description` override (dimensional / source table entries, base rename entries) + the forge-pinned event-log table/column set (`origin: "forge"`) and structural descriptions (`STRUCTURAL_DESCRIPTIONS`), the companion README/manifest data dictionary (a source table's family and kind from its sidecar entry via `Documentation.table_entry`), `init` YAML-comment annotations (dimensional / source / streaming), corrupter base-emit attribute forwarding | Implemented — [`documentation-channel.md`](documentation-channel.md) |
| Supplementary tables — `ExportConfig.supplements` / `SupplementDecl` (dimensional only), `load_supplements` → `ResolvedSupplement`, `compile_supplement_specs` (the `VALUES` relation, the reserved-name / anchor / cell-probe gates before any write), `check_supplement_sources_not_outputs` over `csv_output_paths` / `csv_removed_dirs` / `companion_artifact_paths` / `csv_cursor_path`, `snapshot` delivery + the fingerprint `supplements` map, shaped-playback table-set membership, the manifest `tables[].supplement` provenance, pack-builder members, the `supplement-tables` recipe | Implemented — [`supplements.md`](supplements.md) |
| Date dimension — `ExportConfig.date_dimension` / `DateDimensionConfig` + `ColumnDecl.date_ref` / `DateRefSpec` (dimensional only), `compile_date_dimension_spec` (the pinned `DATE_DIMENSION_COLUMNS` calendar relation, `CalendarSource` provenance), `render_date_ref_expr` over the bare `anchor_temporal_expr` / `date_parse_expr` authorities and the one `date_key_expr` (instant, parse, and SCD-2 bound shapes — the bound shape through `build_scd2_column_expr_flag`'s version-bound branch, `check_date_ref_window_bound_on_scd2`, the bound branch of `_channel_variance`, and `window_bounds` on `QuerySpec` / `TableReport` for the dictionary's bound-shape description), `check_date_refs_in_range` as the last pre-write gate on the full export / per window / per shaped ask, `snapshot` delivery + the fingerprint through the config dump, the manifest's `tables[].calendar` + `columns[].references`, the forge-pinned calendar dictionary, the `date-dimension` recipe | Implemented — [`date-dimension.md`](date-dimension.md) |
| Queue-state export (`membership__*` → wait time, FIFO/priority) | Planned (Stage 5), deferred until a world has priority waits — the point-in-time prong is retired, shipped as `mode: base` + `slice_at`; the join-order part shipped (sprint small-builds): the membership folds always carry `join_index` and order same-instant ties by it, and streaming, the source event log and playback tier 1 publish or follow it |
| Branch-aware export + provenance lineage | Parked — needs a multi-branch / provenance contract |
| Fixture builder (`write_emit` over type / lifecycle / engine-kind declarations, both files of every fixture emit) + spanning and negative fixtures + the opt-in conformance sweep (`conformant_emits` / `nonconformant_emit`; `tests/playback` and the four reconstruction files) | Implemented — § Inputs and fixtures |
