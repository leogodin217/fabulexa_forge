# Companion Artifacts

**Status:** Implemented. Code is the contract — see
[`exporters/companion/`](../../src/fabulexa_forge/exporters/companion/)
(`overlay.py`, `readme.py`, `reading_guide.py`, `dictionary.py`, `manifest.py`,
`artifacts.py`) and
[`tests/exporters/companion/`](../../tests/exporters/companion/), with whole READMEs
read in [`tests/exporters/test_consumer_readme.py`](../../tests/exporters/test_consumer_readme.py)
and [`tests/incremental/test_companion_artifacts.py`](../../tests/incremental/test_companion_artifacts.py).
Public API:
`load_readme_overlay`, `validate_overlay_tables`, `write_companion_artifacts`,
`is_companion_artifact_name`, `ReadmeOverlay`, `WindowedArtifactState`
(plus `ExportReport` / `TableReport` from
[`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py)).

Every file-writing export invocation (dimensional, source, base — full or
windowed) deposits two **companion artifacts** beside its datasets: a README for the
person who opens the data, and a deterministic manifest (JSON) for tools. Without
them an export directory is mute — the bundle arrives self-describing
(`base.json` for machines, an atlas for humans), and the reshape would sever
that documentation exactly at the hand-off to the audience least equipped to
recover it (educators, engineers, analysts who do not read Python). The README
answers that reader's first questions in their own terms: what the data is about, which
dates it covers, which table to open, what joins to what. What only a tool needs
(checksums, branch, slice, config) is in the manifest. The author writes the title, the
**overlay**'s prose and the description overrides; everything else is generated, so
regeneration is always safe: durable hand-written prose lives only in the author's config
and overlay, never in the generated output.

---

## Boundary

- **Inputs.** The open `Emit` (sidecar identity, `base.json` bytes for
  hashing), the validated `ExportConfig`, the resolved format, the resolved
  `EffectiveAnchor` (or None), the invocation's `ExportReport`, the parsed
  `ReadmeOverlay` (or None), the output target, and windowed-invocation facts
  (`WindowedArtifactState`, or None for a full export).
- **Output.** Exactly two files — `<prefix>-readme.md` and
  `<prefix>-manifest.json` — placed by the target (§ Artifact names and
  placement). Nothing else on disk is touched.
- **Entry-point shape.** Every file-writing export entry point
  (`export_dimensional` / `export_source` / `export_base` and the incremental
  driver's windowed entry) takes an `overlay` parameter and returns an
  `ExportReport` — per-table columns/types, row counts, declared keys, and the
  per-column provenance maps
  ([`documentation-channel.md`](documentation-channel.md) § Provenance
  carriage), in plan iteration order — the same object the companion writer
  renders from. The
  engine is `validate_overlay_tables`' caller (it is the only component
  holding both the compiled plan and the overlay), invoking it immediately
  after plan compile, before any write; it finishes by invoking
  `write_companion_artifacts` after all data is delivered.
- **Config surface.** Two top-level `ExportConfig` fields
  ([`config/models.py`](../../src/fabulexa_forge/config/models.py)): the required
  `title` (§ The title) and the optional `readme_overlay` — a path
  resolved against the config file's directory by whoever loaded the config
  (the CLI's `_resolve_readme_overlay`; library callers do the same or pass no
  overlay). The model never touches the filesystem, keeping the config
  emit-independent; overlay existence, readability, and slot validity are
  load-/plan-time checks outside the model.
- **Supplements.** `export_dimensional` and the incremental driver's windowed
  entries also take the resolved supplement set
  ([`supplements.md`](supplements.md)). A supplement reaches the companion
  writer as an ordinary `TableReport` whose `supplement` field carries its
  provenance — a `SupplementSource` (the declared, unresolved file string and
  the file bytes' SHA-256; both `None` for an inline supplement). The overlay's
  `table:` slots validate against the union of plan and supplement names, so
  a slot may name a supplement; the README lists a supplement as a "Side table".
- **Date dimension.** The generated calendar reaches the companion writer as an
  ordinary `TableReport` whose `calendar` field carries its provenance — a
  `CalendarSource` (the declared inclusive range); every other table's is `None`
  ([`date-dimension.md`](date-dimension.md)). The overlay's
  `table:` slots range over plan, `dim_date`, and supplement names alike.
- **Query tables.** A table made by an author's query reaches the companion writer as an
  ordinary `TableReport` whose `query` field holds a `QuerySource`
  ([`exporters/query_tables.py`](../../src/fabulexa_forge/exporters/query_tables.py)): the
  query as written, and the tables of the export it reads. Every other table's is `None`.
  An overlay slot may name one.
- **One way from plan to report.** `build_table_report`
  ([`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py)) makes
  every `TableReport` from the compiled table and what was written of it, for a full export
  and a windowed one alike. It adds two rules to what it forwards: a CSV report carries no
  keys, and a windowed one no row count.
- **Shape, references and delivery.** Every `TableReport` also carries what the plan knows
  and the companions print: the table's `shape` (§ Table shapes), its `references`
  ([`references.md`](references.md)), and its `write_mode` and `upsert_key`, from which a
  windowed export says how to take the table.
- **Mode-neutral.** The companion writer holds no mode-specific branching: the mode
  contributes its report, and picks one opening sentence of § How to read these tables.

## Semantics

### The title

`title` is required in every mode: one non-blank line naming the dataset for the person who
opens it — the world as they would name it, then what this export of it is ("Riverside
Hospital: data warehouse"). It is the README's first line and the manifest's top-level
`title`, and it shapes no table.

| Condition | Result |
|---|---|
| `title` absent, blank, or holding a line break (any `str.splitlines` boundary) | The config does not load (§ Validation Rules); the same holds for an `ExportConfig` built in Python |
| `title` changed between two `--next` windows | Not a mismatch: the next window's README and manifest carry the new one |
| The emit declares a `scenario_name` | It is not used as the title; the manifest mirrors it as `scenario_name` |

`init` writes an active `title` as the first key under its header comments, in the
dimensional and source proposals: `"<scenario_name>: data warehouse"` or `"<scenario_name>:
application database"`, and the noun alone (`"Data warehouse"`) when the emit declares no
name. The contract lets a `scenario_name` hold any text, so each run of whitespace in it
collapses to one space and a blank one counts as absent: the proposal always loads
(`propose_title` in
[`init_annotations.py`](../../src/fabulexa_forge/exporters/init_annotations.py)).

### Artifact names and placement

The artifact pair is named by a **prefix** derived from the target:

| Target | Placement | Prefix |
|---|---|---|
| `csv` (output directory) | Inside the output directory | `<mode>` |
| `duckdb` (`.duckdb` file path) | Sibling files of the database file | `<db-stem>-<mode>` |

The prefix comes from the mode literal, so co-located exports of different
modes never collide; the db-stem component keeps two same-mode warehouses in
one directory from clobbering each other's docs. Windowed CSV exports place
the artifacts at the output-directory root, never inside window drop
directories.

The pair's paths are exposed by `companion_artifact_paths(target, mode, fmt)` —
the placement rule made callable, which is why the mode literal is an input —
read by the writer and by the supplement source-is-output gate
([`supplements.md`](supplements.md)) alike.

### Writing rules

| Condition | Result |
|---|---|
| Full export completes | Both artifacts written after all data files/tables, from that invocation's report |
| Incremental `--next` emits a window | Window data + cursor committed first, then both artifacts rewritten whole-state |
| Incremental `--next` finds the run drained | Nothing written — data, cursor, and artifacts all untouched |
| Explicit `--from`/`--to` range | A windowed invocation: artifacts written after the range's data; its `next_window_index` is null (a range is stateless — no cursor exists) |
| Empty window | Artifacts rewritten like any emitting window — "ran, empty" stays distinguishable |
| `--next` target already holds this prefix's artifacts | Rewritten, with no notice and no prompt |
| Full export to a CSV directory already holding this prefix's artifacts, or one of its `<table>.csv` files | Refused before anything is written (`OutputTargetExists`, naming the files): the pair counts as files of the run |
| Full export to a `.duckdb` file already holding a table it would write | Refused before anything is written (`OutputTargetExists`, naming the tables). The artifacts beside the file never refuse a run |
| Full export to a `.duckdb` file whose tables all have other names | Its tables are added and the prefix's artifacts rewritten |
| Artifact write fails in a full export or a range | The invocation errors (`ExportRuntimeError`) and is undone whole: its data files or tables (a CSV range's whole directory) are removed, and artifacts that were there before are put back as they were |
| Artifact write fails under `--next` | The invocation errors (`ExportRuntimeError`); the data and the cursor are already sound. The next *emitting* `--next` rewrites both artifacts |
| Export errors before writing data | No artifacts written — companion artifacts document delivered output only |

There is no regenerate verb; deleting the two artifact files is always safe.

**Two configs of one mode in one `.duckdb` file share one artifact pair.** The
prefix is the file's stem and the mode, so the later run's README and manifest
replace the earlier run's and describe only the later run's own tables. Give each
config its own file when each needs its pair. Configs of different modes keep
separate pairs in one file.

The target rule is
[`output_target.py`](../../src/fabulexa_forge/exporters/output_target.py)'s, one for
every full export: missing directories are created, parents included; what is already
there is never written over; a run that fails leaves no file or table of its own and
everything else as it was (created directories stay, and an interrupt undoes nothing).
Where that undo itself fails, `export` prints, after the error, one line for each thing
it could not undo: the file, or the tables and their `.duckdb` file, that may be left.
A CSV export is refused before the compile where the artifacts are still there, or where
the output directory's path is a file; otherwise the check runs once the table names are
known.

### The overlay grammar

The overlay is a UTF-8 markdown file. H2 headings (`## `) delimit **slots**;
everything between one H2 and the next is that slot's body, passed through
verbatim (leading/trailing blank lines trimmed). H3+ headings are legal inside
a body; an H2 always starts a new slot.

| Slot heading | Meaning |
|---|---|
| `## overview` | The README's overview, alone: the emit's narrative does not follow it (§ The README) |
| `## scenario` | The author's scenario text, standing in place of the emit's `scenario_description`: in the manifest, and in the README when the overlay has no overview; an **empty** body withholds the emit's text. For a handout that must not repeat the emit's narrative (an unlabeled tier whose scenario names the answer) |
| `## table: <name>` | Prose for one output table, rendered in that table's section. `<name>` is the author-facing output-table name (post-rename; an SCD-2 dim's view name where a view exists) |

Heading matching is **exact and case-sensitive**: after stripping trailing
whitespace, the text following `## ` must be exactly `overview`, exactly
`scenario`, or `table: `
(one space after the colon) followed by a non-empty `<name>` taken verbatim.
`## Overview`, `## table:x`, and `## table:  x` (two spaces) all match no
slot form and are `ReadmeOverlayInvalid` — never silently normalized. A slot
with an empty body is legal and renders as if absent — except `scenario`,
whose empty body withholds the emit's narrative; an output table with no
overlay slot is legal and carries derived facts only — no placeholder, no TODO
stub. A `table:` slot naming a table the compiled plan does not produce is
`ReadmeOverlayUnknownTable` — the drift alarm that keeps author prose honest —
raised after plan compile and before data delivery, so an overlay error never
leaves a half-documented, half-written target. The full refusal set is in
§ Validation Rules; the grammar's one implementation is
[`overlay.py`](../../src/fabulexa_forge/exporters/companion/overlay.py), its
examples [`tests/exporters/companion/`](../../tests/exporters/companion/).

### The README

The README is rendered output, never hand-edited. Its sections come in this order, and one
with nothing to say is not written:

| Section | Holds | Comes from |
|---|---|---|
| `# <title>` | | config |
| Coverage line | the dates, the time zone, the number of tables | anchor, emit, window, report |
| `## Overview` | one voice (below) | overlay, else emit |
| `## How to read these tables` | the mode's opening sentences, a paragraph per shape present, closing notes | forge text |
| `## Tables` | an index: name, type, and on a full export the row count | report |
| `### <table>`, one per output table in plan iteration order | the overlay's note, the resolved description, the shape and delivery lines, the columns | overlay, dictionary, report |
| Last line | the data is synthetic, what wrote it, and the manifest that holds the same facts | forge text |

Forge's own sentences live in one module,
[`reading_guide.py`](../../src/fabulexa_forge/exporters/companion/reading_guide.py), which
is their only statement; this doc gives the rules they are chosen by. A description, unit or
listed value resolves through the shared dictionary
([`documentation-channel.md`](documentation-channel.md)); an undocumented item renders
nothing — no placeholder, no TODO.

**The overview has one voice.**

| Overlay | README overview |
|---|---|
| a non-empty `## overview` | that text, alone |
| no overview (or an empty one), `## scenario` with text | the `scenario` text |
| no overview, an empty `## scenario` | no section |
| neither slot, or no overlay | the emit's `scenario_description`; no section when it declares none |

The manifest's `scenario_description` does not depend on `## overview`: it is the emit's,
or what the `scenario` slot makes of it.

**The coverage line.** Instants are the anchor's wall clock in its zone, to the minute, and
both show seconds when either has any.

| Export | The line says |
|---|---|
| Full | the data covers its start to its end; the end is the slice, or a base export's earlier `slice_at` |
| `--next` window | the data covers its start to the window's end "so far"; "so far" goes once the window reaches the slice |
| `--from` / `--to` range | the export holds one period, the range's bounds |

A window's or range's end is the earlier of its own end and the slice, but a range that
starts at or past the slice shows its own end, since the earlier one would print its dates
backwards. A `second` or `minute` grain on the anchor adds that times are cut to it. Without
an anchor the line says that times are whole numbers, nanoseconds from the start of the data,
and gives the bounds as such. Every form ends with the number of tables.

**An open code fence stays in its section.** Four free texts reach the README as raw
markdown: the overview, the emit's narrative, a table note and a table description. Each goes
through `contained` ([`readme.py`](../../src/fabulexa_forge/exporters/companion/readme.py)).
A text whose code fences are all closed is written byte for byte. Any other is written whole
as a block quote, which ends with its section and closes the fence.

- A fence is open when the text ends inside it, or when a non-blank line is indented less than
  the fence's opener, even if the fence is closed later at top level: in a list item such a
  line may have ended it. Some harmless texts are therefore quoted too, and nothing is lost.
- Backtick and tilde fences count, with up to three spaces of indent.
- The manifest keeps the text as written.

### Table shapes

Every output table has one shape (`TableShape` in
[`query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py)): what a reader is
looking at. Every compiler states it, with no default; source and dimensional resolve it
from the plan in a module of their own
([`source/shapes.py`](../../src/fabulexa_forge/exporters/source/shapes.py),
[`dimensional/shapes.py`](../../src/fabulexa_forge/exporters/dimensional/shapes.py)). It
picks the index label, the paragraph under "How to read these tables" and the line under
the table's heading.

| Form | Which tables |
|---|---|
| `fact` | `role: fact` on the `records` or `history_point` grain |
| `fact_span` | `role: fact` on the `membership`, `history_interval` or `journey` grain |
| `dimension` | dimensions on the `records` grain without `scd: type2` |
| `dimension_other` | dimensions on any other grain |
| `dimension_history` | `scd: type2` dimensions |
| `current_records` | source state tables |
| `link_span` | source junctions that deliver a bound of their interval |
| `link` | source junctions that deliver neither |
| `change_log` | the source event log |
| `every_record` | base tables |
| `calendar` | `dim_date` |
| `side_table` | supplements |
| `query_table` | tables made by an author's query |

- **Bounds.** A `dimension_history` and a `link_span` table name their start and end columns
  as delivered, after renames, and the line under the heading reads "one row per version" or
  "one row per link, from … until …" with those names. With either bound not delivered, the
  line leaves the clause out.
- **Query tables.** The line under the heading names the tables the query reads and says that
  the query is in the manifest, by the file's name; for a query that reads none it names none.
  In a `--from` / `--to` range it adds that the query read every row there was by the period's
  end, since the export may hold only some of them. The README never prints the query: the
  table may be an exercise's check.
- **Selected rows.** A table whose `where` or `state` selects rows says that it leaves some
  records out. The change log says, when any one of its sources is filtered, that at least one
  `item_type` covers only the records that meet a condition: it does not say that records are
  missing, since two filtered sources may cover a kind between them (security-logs' named
  and fleet hosts are every host). Every other table leaves the line
  out where the author describes it: the line names no condition, and a condition put into
  words from the plan would name the emit's columns and ids (`prop__service` is not
  `c5dfd3…`), where the author's description says which records the table holds in the
  domain's words. The change log keeps the line, described or not: its description rarely
  says which of its sources is short.
- **The paragraphs.** The mode's opening sentences may speak of fact tables or of a "joins"
  mark that this export has none of. After them, no form, column or delivery the export lacks
  is mentioned. The paragraph on dimensions with history names the bounds of the first such
  table that delivers both. The change log's compares it with current records only when the
  export holds some, and says how to look an item up at an earlier time except in a range,
  which holds only its own rows. Base's paragraph on record numbers appears only when some
  table has a reference.
- **What a "joins" mark leads to.** A declared table's link leads to its target's key, and the
  opening says so, as does the calendar's paragraph. A query table's link may lead to any
  column, unique or not, and nothing counts which. So where any query table declares a link, the
  opening says instead that the column matches the one it names and that a join finds every row
  with the value, and the calendar's paragraph says only that it holds one row per day.
- **The closing notes** say how a `--next` CSV target's folders go together, which tables of a
  `--next` `.duckdb` file only record the deliveries, that a list of values or joins is what is
  possible and not what occurs, that a whole-number time counts nanoseconds, and, in a CSV
  export with a query table, how to read `""` as an empty text: the reader may run the query on
  the files. Each is written only where it applies. A whole-number time is recognised by what
  the column carries (a structural instant, a table's bound, a property the sidecar marks `time: instant`,
  a history grain's `value` of one), never by its unit: a duration may count nanoseconds too.
  Epoch time is none: beside it the sentence adds "unless this file says that it counts from
  1970". The change log's paragraph says what each date in `changes` counts that the config
  elects as a whole number: no column carries it.

**Delivery lines.** A windowed export is not one finished table per name, so each table says
how to take it:

| Invocation | Table delivered by | The line under the heading says |
|---|---|---|
| `--from` / `--to` range | `append` or `upsert` | it holds only the period's new or changed rows |
| the same | `replace`, but for the calendar and side tables | it holds every row, as it stood at the period's end |
| `--next`, CSV | `replace` | each folder holds it whole: use the newest |
| the same | `append` | read all the folders together |
| the same | `upsert` | for each `upsert_key`, keep the rows of the newest folder that has it |
| `--next`, DuckDB; a full export | any | nothing: the file holds the tables put together |

### A column's line

A column's bullet gives its name and type, where it joins, its declared-key mark, its
description and unit, and its listed values.

| The column | Its line |
|---|---|
| Points at one target column | ``joins `customers.id` `` |
| Points at a table that delivers no matching column | ``points at `dim_x` ``; beside targets that do, the joins come first |
| A target with history | adds that it holds one row per version |
| A `partial` target | adds that not every value has a row there. Several targets of one condition that are **all** partial carry no mark: a kind split over tables is expected to have each value in one of them. One partial target beside a complete one is marked, since an unmarked "or" would send the reader to a table that drops rows |
| A target column of another type | adds "compare as text"; for a query table's link, not between two numbers or two of a day and a time without a zone, which DuckDB's `=` compares (`links_as_text`, the rule by which forge counts the link) |
| Targets under one condition | the condition is on the line: "when `patient_kind` is `patient`" |
| Targets under several conditions | one sub-bullet per condition |
| Listed values, none explained | on the line |
| Listed values, any explained | one sub-bullet per value |

A text placed on a bullet is folded to one line, so a column's description or a value's
explanation cannot break the list it sits in.

### What forge's own text may hold

- **No words of the engine.** The README's reader knows neither forge nor the bundle, so
  forge's text blocks, labels and dictionary strings hold none of the words in
  [`tests/_support/word_guard.py`](../../tests/_support/word_guard.py) ("emit", "slice",
  "kind", "anchor" and the like). The match is whole-word and ignores case; text in backticks
  is exempt, since it is the author's or the emit's name for something. The product's name
  appears once, in the last line.
- **No SQL block.** A SQL block in a generated README is always the author's, carried byte
  for byte, so `tools/qa/readme_sql.py` runs on a generated README as on a hand-written one.
  It also compares each printed result with what its query returns
  ([`../PROCESS.md`](../PROCESS.md)).
- **Real column names.** Every "joins" mark and every column the guide names is a
  `table.column` token, which the same check proves against the dataset. The merge-gate
  matrix runs it on each curated export's own README ([`../PROCESS.md`](../PROCESS.md)).

Prose that is not forge's own is carried as written, engine words included: a description
that comes with the data may speak of how the data was made. The place to change it is where
it was written, or a `description` override in the config. Two limits follow from carrying
text and names as they are:

- A table's description, the overlay's prose and the emit's narrative are raw markdown, and
  only their code fences are contained (§ The README). An unclosed HTML comment hides what
  follows it.
- An index entry links to `#` and the table's name in lower case. Two names that differ only
  in the case of the letters A to Z are refused ([`dimensional.md`](dimensional.md) § Output
  naming), but a source export may have the tables `ü` and `Ü`, two names to DuckDB: they
  share one link, and the second row opens the first table.

### The manifest

`<prefix>-manifest.json` is a single JSON document; its field set is defined
by [`manifest.py`](../../src/fabulexa_forge/exporters/companion/manifest.py)
(`build_manifest_document`) — title, mode, format, package version, emit identity
(including the SHA-256 of `base.json`'s bytes and the sole branch's `fork_path`,
`forked_at` and `slice_at`), the resolved anchor, the
embedded config, windowed facts, and per-table entries. Its own
`manifest_format_version` is mode-definitional, like the event log's first id.
Normative rules the code conforms to:

- **Byte form is pinned.** UTF-8, `ensure_ascii` off, two-space indent, sorted
  object keys, list order semantic (tables, columns), trailing newline.
- **The manifest states what was written, not what was planned.** Column names
  and types are transcribed from the materialized Arrow schema — the single
  transcription authority shared with the DuckDB keyed creation path
  ([`writers.md`](writers.md) § The DuckDB writer's keyed creation path). The
  shared query-spec write dispatch and the windowed write paths surface
  per-table schema alongside the row count, so a report is assembled from what
  the invocation materialized, never from a second run of the specs.
- **Table entries carry the author-facing output-table name** — the same name
  the overlay's `table:` slots use. An SCD-2 dim windowed with a `valid_to`
  column is one entry under its view name, its columns the materialized
  physical projection: the view is not a written relation, so it gets no entry
  of its own. Bookkeeping objects (`_export_meta`, `_export_windows`, the CSV
  cursor file) are driver state, not output tables, and never appear.
- **Documentation fields mirror the resolved dictionary.** Top-level
  `scenario_description` and `scenario_name`; per-table `description`; per-column `description`,
  `unit`, and `enum_options` (the ordered `[{value, description}]` list where
  the column's source property carries a declared domain) — all resolved
  through the reader's documentation view under the channel's inheritance
  rule, or from the description forge gives a computed column ([`documentation-channel.md`](documentation-channel.md)), never
  re-derived from SQL, config, or the materialized schema. Absent → JSON
  `null`, the manifest's stable-field-set posture, matching `primary_key`:
  `null` encodes absence faithfully, never a default.
- **The overlay's `scenario` slot is mirrored and named.** With the slot,
  `scenario_description` carries the author's text, or `null`
  when withheld, and a top-level `scenario_description_origin:
  "readme_overlay"` says so: the text is the overlay's (the embedded config
  names the file), never the emit's, and a `null` beside it means withheld,
  not undeclared. A consumer that needs the emit's own text reads the bundle's `base.json`,
  whose SHA-256 `emit` records. The origin key is the one top-level field
  present only when used, so without the slot the manifest's top-level
  document is unchanged. The embedded config copy can still grow: a source
  export's copy carries the source event declarations' new optional
  `description` key as `null`, which is not a format-version event (the format-version rule below).
- **Format version.** `manifest_format_version` bumps when a key every
  manifest carries is added, removed, or changes meaning. An optional key
  written only when its feature is used (`scenario_description_origin`;
  `columns[].time`, on a column that holds the nanoseconds of a time the emit marks or a moment
  elected as a whole number; `columns[].since`, on one in epoch time; `tables[].query`)
  does not bump it. The embedded config copy follows the config models, so a
  new optional config key appears there (as `null`) without a bump. It is 7: every
  manifest carries `title`, and `columns[].references` is a list of objects or `null`.
- **`title` stands at the top level** as well as in the embedded config. The config copy
  moves with the config models and without a version bump, so a consumer does not have to
  read it for the dataset's name.
- **`emit.forked_at`** is JSON `null` on a trunk emit (a root branch has no start) and the
  integer on a non-root emit.
- **Keys are transcribed declarations, never inferences.** `primary_key` /
  `unique` carry only what `declare_keys` declared — a surface the base and
  source modes have and the dimensional mode does not, so a dimensional
  export's entries are always null there and the README marks no keys for it.
  The key *election* (which identity surface presents as each table's id) is
  on record in every mode via the embedded config's `keys` block.
- **The embedded config includes `readme_overlay`** — the manifest documents
  everything that shaped the export. The exclusion of `title` and `readme_overlay` from
  the incremental fingerprint is the fingerprint's alone
  ([`incremental.md`](incremental.md) § Drained detection and the cursor).
- **`row_count` is per-invocation truth.** Full exports carry counts; windowed
  invocations carry null — a window's counts describe the window, not the
  accumulated target. `incremental` is null on a full export; on a windowed
  invocation it carries the regime, the window or range label, and the next
  window index (null on a range). The period's instants are in the label and the README,
  not in fields of their own.
- **`tables[].supplement` names the non-emit source.** `null` for every mode
  table; `{"file": <as declared>, "sha256": <hex>}` for a file supplement;
  `{"file": null, "sha256": null}` for an inline one — the key always
  present, the stable-field-set posture. A supplement entry's `description`
  and `columns[].description` are the author's prose alone; `unit` and
  `enum_options` are `null` (no source property), as are `primary_key` /
  `unique`. The embedded config carries `supplements` with `file` as declared
  (the author's string, unresolved) and `rows` verbatim; because the byte form
  sorts object keys, the embedded `supplements[].columns` map does not
  preserve declared order — the table entry's `columns` list is the order
  authority, as it is for every table.
- **`tables[].calendar` names the generated calendar.** `{"from": "<ISO
  date>", "to": "<ISO date>"}` for `dim_date`, `null` for every other table —
  the key always present. A calendar entry's `description` and
  `columns[].description` come from the forge-pinned calendar dictionary;
  `unit`, `enum_options`, `primary_key`, `unique`, and `supplement` are `null`.
  The embedded config carries `date_dimension` as declared.
- **`tables[].query` holds the query of a query table.** `{"sql": <as written>, "tables":
  [<name>, ...]}`, the tables of the export it reads, an empty list for a query that reads
  none. The key is on query tables only. Such an entry's descriptions are the author's alone;
  `unit`, `enum_options`, `primary_key`, `unique`, `supplement` and `calendar` are `null`. The
  key columns the author names are in the embedded config.
- **`columns[].references` says where a column's value points.** A list of `{table, column,
  when, partial}` objects in every mode, or `null` for a column that has none to state:
  transcribed from the report, never re-derived from config or SQL. The meaning of an entry is
  [`references.md`](references.md)'s.

## Invariants

1. **Deterministic artifacts.** Same emit + config + overlay bytes + format +
   code version (+ cursor position for `--next`, range bounds for
   `--from`/`--to`) → byte-identical README and manifest. Neither artifact
   carries a wallclock generation timestamp or any machine-local value.
2. **Sourced values only.** Every manifest value and every README sentence
   traces to forge's own text (`reading_guide.py` and the pinned dictionary), the author's
   title, overlay and overrides, or a value derived from the emit, the config, the
   resolved anchor, the compiled plan, or the package version. Nothing is
   fabricated.
3. **Artifacts are inert.** Dataset bytes, table sets, notices, and exit codes
   are identical with and without companion artifacts, and whatever the title, overlay and
   descriptions say; artifacts are written
   only after data delivery, and the one outcome they add is the
   artifact-write-failure error (§ Writing rules: what it leaves behind).
4. **Generated output is never an input.** No invocation reads an earlier README
   or manifest to render its own; each is rendered whole, and an edit made by hand
   is lost when `--next` or a second config into one `.duckdb` file rewrites the
   pair. Durable hand-written prose lives only in the config and the overlay.
5. **The README and the manifest agree.** Both print one resolved dictionary and one set of
   references.
6. **The README describes this export.** After the mode's opening sentences it mentions no
   shape the export does not hold, names every column by its delivered name, and says of each
   windowed table which rows it holds.

Invariants relied on: plan iteration order is deterministic (the notice
channel already depends on it); the writers' Arrow materialization is the
single truth of output schema; the incremental fingerprint refuses a changed
config or emit mid-drip, so whole-state manifest rewrites can never describe a
target written under a different plan; documentation is run-level
(contract-fixed at run initialization), so every window of an incremental
export renders identical documentation.

## Validation Rules

**Parse-time (Pydantic).** A config mapping holds a `title` (`title_is_present`, whose
message says what to write rather than only naming the key), and it is one non-blank line
(`title_is_one_line`). A present `readme_overlay` is a non-empty, non-whitespace path string
(`readme_overlay_nonempty`).

**Load-time (overlay grammar).** `ReadmeOverlayInvalid` — a `ConfigError`,
raised by `load_readme_overlay` before any emit or plan exists: the file is
unreadable or not UTF-8; content precedes the first H2 slot heading; a heading
matches neither slot form; a slot key occurs twice. Names the offending
heading or key.

**Plan-time (overlay↔plan agreement).** `ReadmeOverlayUnknownTable` — an
`ExportError`, raised by `validate_overlay_tables` post-compile, pre-write: a
`table:` slot names a table absent from the compiled plan. Names the slot and
lists the plan's tables. Both errors live in the `ExporterError` hierarchy, so
the CLI's existing `(ReaderError, ExporterError)` funnel renders them as
exit 1.

**Fingerprint exclusion (behavioral, test-guarded).** The incremental
fingerprint's canonical config dump excludes `title` and `readme_overlay`; changing only
the title, or the overlay's pointer or content, never raises `IncrementalFingerprintMismatch`
([`tests/incremental/test_fingerprint.py`](../../tests/incremental/test_fingerprint.py)).

## Rationale

- **`title` is required, with no fallback.** The emit's `scenario_name` is optional, and it
  would name a warehouse and an application database of one world alike. A `## title` overlay
  slot would make every export need an overlay file. An optional title filled with the mode's
  name is a placeholder, and a dataset nobody named teaches that names do not matter. Only a
  contract that required `scenario_name` would reopen this.
- **Title, coverage, overview, tables, in that order.** A student's first questions are what,
  when and which table. An overview can run to hundreds of lines, so the dates and a link to
  the table list come before it.
- **One voice in the overview, and the author's wins.** The emit's narrative explains how the
  data was made, which can be the answer to the exercise. An overlay that has both an overview
  and a `scenario` text prints only the first; text an author wants from the narrative goes in
  the overview.
- **An open fence is quoted, not refused and not closed.** The text is often the emit's, so
  refusing would stop an author for a fault in someone else's prose. An added closing fence
  makes some texts worse: a fence in a list item ends with the item, so the added one opens a
  new block and hides the rest. A block quote ends with its section whatever is open in it. A
  published description with an open fence, whose author should hear of it, would add a notice.
- **The text is chosen by what the export holds and names its own columns.** One fixed page
  per mode would explain a change log that is not there, and `left_at` to a reader whose
  column is called something else. It is a module, not a packaged template: text picked
  paragraph by paragraph, with column names in it, would need a template language.
- **Facts and links that span time are told apart from those that do not.** "One row per
  stretch of time" is false of a click, and "one row per thing that happened" is false of a
  stay. The grain and the delivered bounds already say which is which.
- **A supplement is labelled "Side table".** "Dimension" would claim a place in the star that
  nobody checked.
- **The README prints no grain line from the config's `key`.** It is what a reader wants most,
  but forge does not check a dimensional `key` for uniqueness, and a wrong sentence about
  grain is worse than none: authors' table descriptions say it. A uniqueness check on `key`
  would reopen this.
- **The last line says the data is synthetic.** A reader of a hospital dataset is owed that
  fact, and it gives nothing away about an exercise. The line does not say what a later export
  does to the file, which depends on the target (§ Writing rules).
- **An export of a corrupted bundle reads like a clean one.** The README states the design and
  the rows break it, as a real extract's documentation does. Whether students are told is the
  teacher's choice, and the overlay is where to say it.
- **The overlay is a separate file, not inline config prose.** Domain prose is
  markdown-shaped and table-scoped; keeping it beside the author's config in
  its own file preserves the config's emit-independence and lets the README be
  regenerated from scratch on every invocation without ever holding
  hand-written content.
- **Exact, case-sensitive slot matching.** A normalized match (`## Overview`,
  variant spacing) would silently accept prose the renderer then drops or
  misfiles; the loud refusal keeps author intent and rendered output in
  agreement.
- **Artifact writing emits no notices.** An "overwrote previous artifacts"
  notice would depend on filesystem state, breaking notice determinism — and
  notices are not embedded in either artifact for the same reason (a notice
  stream is per-invocation stderr, not durable documentation).
- **The last-window staleness wart is accepted.** If the artifact write fails
  on the run's last emittable window, every later `--next` is drained and
  writes nothing, so the stale or missing artifacts are never repaired — a
  drained invocation materializes no tables and has no report to rewrite from.
  This is deliberate: drained stays "nothing written", the data and cursor are
  sound, and the staleness is detectable (the manifest's
  `incremental.next_window_index` lags the cursor). The alternative — a
  drained invocation that writes files — would blur the drained contract for
  an edge case whose repair is "delete two files".
- **Whole-state rewrite, not per-window artifact drops.** One README and one
  manifest describing the accumulated target is what a consumer needs; a trail
  of per-window artifacts would document the drip's history, not the dataset
  in hand, and would land inside window drop directories a consumer may never
  open.

## Boundaries

- **Streams have no README and no manifest, and `StreamConfig` takes no title.** A stream
  goes to stdout, Kafka or files, and only files have a "beside". A useful one would need
  overlay slots for topics, a dictionary for payload fields the stream plan does not carry,
  and text for two event formats. The owner deferred it; each world's hand-written README
  describes its topics.
- **A corrupted bundle has no README, and `CorruptConfig` takes no title.** `corrupt` writes
  an input for forge, not a dataset to hand out, and its ground truth is `defects.json`. The
  owner deferred a README for it; one must not leak the answer key.
- **`validate`, `compare`, and `init` write none.** `init` writes no datasets;
  companion artifacts document delivered output only.
- **No new reserved output names.** Artifact filenames cannot collide with
  `<table>.csv` files or with tables inside a `.duckdb`; the existing
  reservations stand unextended.
- **No notice codes.** The notice registry is untouched by this surface
  (§ Rationale).

## Related

| Document | Why |
|---|---|
| [`../migrations/titles-references-and-readme.md`](../migrations/titles-references-and-readme.md) | What a consumer of the config, the manifest or the README meets: the required title, manifest version 7 with an example of each key, what is in the manifest and not in the README |
| [`references.md`](references.md) | What a `references` entry means, how each mode resolves it, and the gate that tests it |
| [`documentation-channel.md`](documentation-channel.md) | The inheritance and provenance rules the README's per-column documentation and the manifest's documentation fields render under, and forge's own wording |
| [`reader.md`](reader.md) | The documentation view (§ The documentation view) the builders resolve every provenance entry through |
| [`incremental.md`](incremental.md) | The windowed caller — whole-state artifact rewrite after data + cursor commit, the CSV census exclusion, the fingerprint's `title` and `readme_overlay` exclusions |
| [`writers.md`](writers.md) | The Arrow transcription authority the report's columns/types come from |
| [`supplements.md`](supplements.md) | The supplement tables whose provenance the manifest's `tables[].supplement` records and whose source files `companion_artifact_paths` guards |
| [`date-dimension.md`](date-dimension.md) | The generated calendar whose range the manifest's `tables[].calendar` records |
| [`declared-keys.md`](declared-keys.md) | The `declare_keys` declarations the manifest transcribes |
| [`key-election.md`](key-election.md) | The `keys` election on record via the embedded config |
| [`anchor.md`](anchor.md) | The resolved `EffectiveAnchor` the manifest records and the README's coverage line reads |
| [`dimensional.md`](dimensional.md) / [`source.md`](source.md) / [`base.md`](base.md) | The three file-writing engines whose entry points return the `ExportReport` and invoke the companion writer |
| [`notices.md`](notices.md) | The notice channel this surface deliberately does not touch |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles — faithful reshaping (Invariant 2 is Principle #3 for documentation), no invented mapping values |
