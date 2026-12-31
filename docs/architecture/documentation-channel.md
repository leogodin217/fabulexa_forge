# The Documentation Channel

**Status:** Implemented. Code is the contract — see
[`exporters/query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py)
(`ColumnProvenance`, `KindValueEntry`, the `QuerySpec` / `TableReport`
provenance, kind-value, and author-description maps),
[`exporters/init_annotations.py`](../../src/fabulexa_forge/exporters/init_annotations.py),
the companion builders in
[`exporters/companion/`](../../src/fabulexa_forge/exporters/companion/),
the override surfaces in
[`config/models.py`](../../src/fabulexa_forge/config/models.py)
(`ColumnDecl.description`, `TableDecl.description`,
`SourceTableDecl.descriptions` / `.description`,
`RenameEntry.descriptions` / `.description`), and
[`reader/documentation.py`](../../src/fabulexa_forge/reader/documentation.py).
Tests: per-mode
[`test_provenance.py`](../../tests/exporters/dimensional/test_provenance.py)
suites, [`tests/exporters/companion/`](../../tests/exporters/companion/) (the words themselves in
[`test_wording.py`](../../tests/exporters/companion/test_wording.py)),
[`tests/reader/test_documentation.py`](../../tests/reader/test_documentation.py).

The bundle carries five documentation surfaces: per-column `description` /
`unit`, per-table `description`, `enum_domains` per-value glosses, the run's
scenario (`scenario_description`, the narrative, and `scenario_name`, the
display label — each optional, neither substituting for the other), and the
vendored contract's pinned structural-column strings. The documentation channel forwards them end to end. The reader
resolves all five behind one typed view
([`reader.md`](reader.md) § The documentation view); the file-writing exports
embed the resolved dictionary in their companion README and manifest
([`companion-artifacts.md`](companion-artifacts.md)); the three `init`
proposal engines annotate generated configs with it as YAML comments; and the
corrupter's base-emit writer forwards the attributes so a corrupted emit keeps
its dictionary ([`corrupters.md`](corrupters.md) § The base-emit writer).
The channel has two author inputs, both consumed only by the companion
dictionary: an optional per-column `description` override and an optional
per-table `description` override in the three companion-writing modes'
export configs — where present, the author's prose is the column's or
table's rendered description (§ The author description override, § The
table-description resolution). Every rendered string is sourced from the
emit, the vendored contract, a forge-pinned dictionary constant, or the
author's export config (Principle #3); an undocumented item renders nothing
— no placeholder, no fallback, no inference.

---

## Boundary

- **Inputs.** The reader's `Documentation` view (via the `Sidecar` each
  consumer already holds) and, for exports, each mode's compiled plan — the
  one place the source of every output column is known.
- **Outputs.** Documentation fields in the companion README and manifest;
  YAML comments in `init` proposals; forwarded documentation attributes in
  the corrupter's regenerated sidecar. Streams carry none (§ Boundaries).
- **Config surface.** Two author inputs: per-column description prose
  (§ The author description override) and per-table description prose
  (§ The table-description resolution). Everything else the dictionary and
  the annotations carry is unconditional derived output, like the column
  inventory; `readme_overlay` remains the author's table- and export-level
  prose channel and composes with forwarded documentation (author prose
  renders first).

## Semantics

### The column-inheritance rule

An output column inherits documentation **iff its value is the faithful carry
of exactly one source column** — projection, rename, cast-back, a
temporal/value rendering election, dimensional `lookup`. The inherited
documentation is the *source* column's resolved answer, so a carried
structural column gets the contract string and a carried payload column its
sidecar prose. A column fed by computation or by more than one source
inherits nothing:

| Output column | Documentation |
|---|---|
| Pass-through / renamed payload column | source property's `description` / `unit` |
| Structural column projected as stored (`record_id`, `presentation_id`, an elected key surface carried without re-derivation) | forge's reader-facing description of that column (§ Structural columns, in a reader's words), with the contract's unit |
| Dimensional `lookup` column | looked-up property's `description` / `unit` |
| Dimensional `derived: value_map` column | source property's `description`; its declared value list is the **post-map domain** — the source options translated through the stamped map (glosses kept, unmapped options dropped — they render NULL), never the source's raw values, which the column does not contain |
| the dimensional `journey` grain's `lifecycle`, `state` and `run` | a forge-authored structural description (the grain builds each column from several series, which no one sidecar column documents), and for `lifecycle` and `state` their declared values: the grain's lifecycles with their registry descriptions, and the lifecycles' states, each glossed only where every listed lifecycle declaring the name gives the same description |
| an interval grain's interval-end column (the virtual `lead_sim_time` of `history_interval` and `journey`) | `sim_time`'s unit/origin with a **forge-authored end-of-validity description** — the contract documents only the one `sim_time` axis, and the start column's prose is false of the end bound |
| Dimensional `fk`, `derived: ordinal`, `derived: elapsed`, `derived: scd_window` | a **forge-authored description** naming what the column is (the dimension an `fk` points at, an ordinal's partition and order, the time between two events, the version bound), with a unit on two of them: `elapsed`'s declared `unit` (`as: interval` has none), and `ns` on a window bound delivered as raw sim time |
| base's number columns (`<kind>_key`, and one `<p>_key` per reference) | a **forge-authored description**, the same text as the stored `record_index` / `ref_index__<name>` column's, no unit |
| the event log's columns | none inherited — the pinned set (§ The pinned event-log documentation) |
| any other re-derived identity key (a horizon-re-derived `record_index` / `ref_index` surface) | none |
| Kind-name-as-value column (the source event log's `item_type` — README only) | per-value gloss list: each rendered label (post-`kind_labels`) glossed author-first by its events source's `description`, else by the source kind's `tables[].description`, when present |
| A JSON column under `json_keys.keep` | a **forge-authored description** naming its published keys; no unit, no declared values (§ Columns published by key, below) |
| Closed-domain property column | its declared value list rendered with per-value glosses where present (the list itself is `enum_domains` intent — sourced) |

**Structural columns, in a reader's words.** The contract pins one string per structural
column, written for a reader of the bundle: "dense 0-based creation-order ordinal of the
record within its (fork_path, kind)". An export is read by someone who has neither, so the
companion dictionary describes **every** structural column in that reader's words, in the
README and the manifest alike. The contract makes embedding its strings a MAY, not an
obligation (contract § Structural column descriptions). The set is
`STRUCTURAL_DESCRIPTIONS` in
[`dictionary.py`](../../src/fabulexa_forge/exporters/companion/dictionary.py), and its key set
equals the contract's pinned block's, `ref_kind__<name>` and `ref_index__<name>` as template
keys, so a column the contract adds cannot go undescribed. Only descriptions are replaced:
units stay the contract's. The reader's `Documentation` view is contract-verbatim; the
wording is a companion concern, not a reader one. Every one of these strings, like all of
forge's README text, is under the word rule
([`companion-artifacts.md`](companion-artifacts.md) § What forge's own text may hold).

**The emit's own prose is carried as written.** A property's or table's description that
comes with the data is never edited, engine words included. Some of it speaks of how the
data was made; the fix belongs where it was written, or in an author override.

**A source table's family and kind come from its entry.** The dictionary asks two
things of a provenance source table: its family, which keys the structural description, and,
for a records table, its kind, which keys the enum-options lookup. Both answer from
the table's sidecar entry through `Documentation.table_entry`
([`reader.md`](reader.md) § The documentation view), never from the table's name:

| Entry `category` | Family |
|---|---|
| `records` | `records` (kind: the entry's `record_kind`) |
| `membership` | `membership` |
| `fixed`, table `history` | `history` |
| any other `fixed` table | none — the contract's string stands |

Any entry other than a records one has no enum options. Every provenance source table
is a declared table (provenance is stamped from the plan's sidecar sources), and the
lookup runs only after the column's doc has resolved, so the entry always exists.

**Re-derived keys are computed, not carried.** A key surface produced by
re-derivation rather than projection — base's `<kind>_key` self key and
`<p>_key` reference keys, a `record_index` or `ref_index` surface
reconstructed for a point-in-time horizon — carries no provenance: it is not the stored
column's value but a value worked out for the horizon. A mode stamps
provenance only where the output is the source column's stored values,
faithfully projected. Base states its number columns' descriptions as computed ones instead.

**Unit inheritance stops where the rendering changes the unit.** A rendering
election that changes the value's unit-bearing form — a temporal rendering of
a sim-time structural column, an `instant` rendering of a payload column —
inherits the description but never the unit: `ns` is not true of a `DATE` /
`TIMESTAMPTZ` value, and the rendered type describes itself. `decimal`,
`json_keys`' `round`, and cast-back leave the value's unit-bearing form intact,
so the unit inherits with the description. A `duration` rendering changes the unit to one the
author named, so the column's unit is that word: `days`, `hours` or `minutes`. The sidecar's
`time` mark goes with the unit `ns` and stops where it stops: on a column still in
nanoseconds the README writes `[a moment, in nanoseconds from the start of the data]` or `[a
length of time, in nanoseconds]` in the unit's place, and the manifest's column has `time`
beside `unit`. A column with `ns` and no mark stays `[ns]`, since nothing says which it is, and
its manifest entry has no `time` key. A moment elected as a whole number says what it counts,
marked or not: epoch time reads `[a moment, in whole seconds since 1970-01-01 00:00 UTC, rounded
down]`, its manifest entry `"unit": "seconds"`, `"time": "instant"` and `"since":
"1970-01-01T00:00:00Z"` ([`date-formats.md`](date-formats.md)). A column under
`duration` or `bool_parse` has no declared values: the source's are nanoseconds, or the texts
it publishes as TRUE and FALSE.

**Columns published by key.** A JSON column under `json_keys.keep`
([`json-keys.md`](json-keys.md)) is a carry of one source column that inherits nothing. The
source's description, unit and declared values each speak of the whole payload, so each may
name a key the export leaves out, and printing them and trusting the author to notice is
the mistake `keep` exists to prevent. The plan stamps the published keys on the column's
provenance (`ColumnProvenance.kept_keys`, in `keep` order). Where it is set, the
description is the author's, else forge's own sentence naming those keys; the column has no
unit and no declared values on either tier. `round` alone leaves it unset, and the column
inherits like any carry.

### The author description override

Each companion-writing mode's config carries an optional per-column
description override, attached in that mode's existing column-addressing
idiom: the dimensional column entry's `description` field, the source
declared table's `descriptions` map (keyed by source identity — the `rename`
key vocabulary), and the base rename entry's `descriptions` map (keyed by the
entry's `columns` key vocabulary; a descriptions-only entry satisfies the
entry's at-least-one-field rule). Field shapes and parse-time validation are
the models ([`config/models.py`](../../src/fabulexa_forge/config/models.py)).

For one output column, the rendered description resolves author-first — the
first present answer wins, and each later tier is the inheritance rule above:

| Tier | Source | Applies to |
|---|---|---|
| 1 | The author override | Any output column of the table |
| 2 | Forge-pinned dictionary constants (the event-log column set; the calendar set and the `date_ref` texts; the interval-end description; the structural descriptions), the kept-keys sentence, and the computed-column descriptions | The change log's and `dim_date`'s columns; calendar keys; carried columns the other constants address; JSON columns published by key; dimensional `fk`, `ordinal`, `elapsed` and `scd_window` columns and base's number columns |
| 3 | The inherited source-column answer (sidecar prose) | Columns with single-source provenance |
| 4 | Nothing | Everything else |

The override replaces the **description only**. On a carried column, unit
inheritance (including the unit-stops-where-the-rendering-changes rule),
declared enum-value lists, and kind-value gloss lists resolve identically
with or without the override (a column published by key has no unit and no list either way). A described computed column keeps its unit the
same way: an `elapsed` column with an author description is still in its
declared unit. On any other column with no provenance, the resolution yields a description-only doc where nothing renders
otherwise. The override does not depend on anything inheriting: it
renders even when the emit's sidecar is undocumented.

A bad `descriptions` key is the same addressing mistake as a bad `rename` /
`columns` key: each mode's existing key gates range over the entry's
`descriptions` keys and raise the same plan-time error identities at the
same gate point, before any write (source — `SourceColumnUnresolved` /
`SourceColumnNotAddressable` / the slice-only refusal; base —
`BaseRenameUnresolved` / `BaseRenameSliceOnly`). The dimensional surface
needs no key gate: the description rides the column entry itself and cannot
address a column that does not exist.

### The table-description resolution

Each companion-writing mode's table-addressing idiom carries an optional
table-level `description`, parallel to the per-column override: a field on
the dimensional table entry, on the source declared table, and on the base
rename entry — where it counts toward the entry's at-least-one-field rule,
so a description-only rename entry is legal and touches no name. The events
declaration carries no such field; strict models make a `description` key on
it a parse error. Field shapes and parse-time validation (non-empty,
non-whitespace — the column-override string rule) are the models
([`config/models.py`](../../src/fabulexa_forge/config/models.py)). No
plan-time key gate exists or is needed: each field rides a declaration whose
table addressing is already gated — dimensional and source by the
declaration itself, base by the rename entry's existing `table` resolution
errors.

For one output table, the rendered description resolves first-present-wins:

| Tier | Source | Applies to |
|---|---|---|
| 1 | The author table override | Any table of the three batch modes |
| 2 | The forge-pinned event-log or calendar table description | The event log (the `change_log` shape); the generated `dim_date` (keyed off `TableReport.calendar`) |
| 3 | The single-source sidecar forward (`tables[].description`, when every carried column agrees on one source table) | Tables with single-source provenance |
| 4 | Nothing | Everything else |

Tiers 1 and 2 never compete: the events declaration has no `description`
field, so the event log can never carry an author entry, and `dim_date` is
not a declared table, so it carries none either. The resolved
answer renders in the README's per-table description slot and in the
manifest's per-table `description` field; absence renders nothing / JSON
`null`. An overlay `table:` note composes — the note renders first, then the
resolved description, both, never either-or. Resolution is
`resolve_table_description` in
[`dictionary.py`](../../src/fabulexa_forge/exporters/companion/dictionary.py).

### The pinned event-log documentation

The source event log's table and six columns are forge-constructed, so under
the inheritance rule they inherit nothing, and no config surface addresses
them: their documentation is mode-definitional, owned and versioned with the
mode's contract like the log's fixed column set and first id. The companion
dictionary carries a pinned table description and six pinned column
descriptions (`_EVENT_LOG_TABLE_DESCRIPTION` /
`_EVENT_LOG_COLUMN_DESCRIPTIONS` in
[`dictionary.py`](../../src/fabulexa_forge/exporters/companion/dictionary.py)),
applied only to the table whose shape is `change_log`. A pinned
column doc resolves with `origin: "forge"`, no unit, and no enum options;
`item_type`'s kind-value gloss list renders beneath its pinned description
under the ordinary gloss rule, author-first per label: an events source's
`description` glosses that source's label (`KindValueEntry.author_description`,
stamped at plan compile).

The pinned prose is contract-bound to stay true under every author knob and
both source shapes the log carries; an edit to the strings must honor the
same constraints:

- It speaks of *items*, never tables or rows — a kind may be audited with no
  declared table, and a membership source's item is the owner's collection;
  `(item_type, item_id)` is the log's dereference key, not a table-row
  address.
- It names no id surface — `item_id` renders the elected surface per target;
  every elected surface is creation-constant, so the prose claims only that
  one item keeps one identifier.
- It claims no time unit or rendering — `occurred_at` may render raw
  nanoseconds or any elected temporal form.
- It claims no `item_type` vocabulary — values are kind labels or verbatim
  kinds.
- The `changes` pair encoding it states holds across every event shape:
  creations and membership joins carry `[null, value]`, deletions and leaves
  `[value, null]`, updates only the fields whose values differ — and a
  lifecycle event over an empty audited set renders `{}`, which the prose
  does not contradict.

How to read `changes` is also the README's paragraph on the change log
([`companion-artifacts.md`](companion-artifacts.md) § Table shapes). The pinned prose
depends on nothing inherited, so it renders even against an undocumented
emit.

### The pinned calendar documentation

The generated calendar `dim_date` ([`date-dimension.md`](date-dimension.md))
is forge-constructed like the event log, so its table and thirteen column
descriptions are a forge-pinned set in the companion dictionary, applied to
the table whose report carries a `calendar` provenance; each column doc
resolves with `origin: "forge"`, no unit, no enum options. `dim_date` is not
a declared table, so `author_descriptions` cannot exist there.

A `date_ref` column is an ordinary declared column — with provenance to its
source column in the instant and parse shapes, with none in the bound shape
(a version bound is computed, not carried) — but it is a key, not a carried
value, so it does not inherit:

| Tier | Source |
|---|---|
| 1 | The author's `description` on the column entry |
| 2 | The pinned `date_ref` prose, for a column one of whose references is `dim_date.date_key` (`is_calendar_key`; [`references.md`](references.md)). With a `window_bounds` entry on the report (the bound shape), the text for that bound: the day the version began, or ended. Otherwise it says the key is the day of a column, naming the first column of the same table, output order, that carries the same source and is not itself a calendar key; a table that delivers the source in no other column gets a text that names none, since a source column the reader cannot see tells them nothing. The branch reads whichever of `window_bounds` / `provenance` is present, never both ([`date-dimension.md`](date-dimension.md) § Invariants) |

Never inheritance: the pinned entry always answers when no override exists, so
the source column's own description is not carried onto a key column even
though the column may carry provenance to it. The prose names neither the
instant/parse shape nor the parse format — the report carries only the source
column (or the bound) and the reference, and the dictionary resolves from the
report alone; shape and format are on record in the embedded config. `unit` is `None` on **both** tiers — a
key carries no unit — a rule the dictionary applies to any calendar key, distinct from the unit-stop: that stop
drops a carried `ns` unit only when the output type has left the integer
family, and a `yyyymmdd` key is `INTEGER`, so without this rule an
author-described `date_ref` over `created_sim_time` would inherit `ns`.

### Query tables

A table made by an author's query has the author's descriptions and nothing else, of the table
and of its columns. Nothing is taken over from the tables it reads, since a count of a column is
not that column; nor does a link to `dim_date.date_key` get the pinned `date_ref` prose, which
names the source of a declared key.

### Provenance carriage

The inheritance rule is answered once, **at plan compile** — the one point
where each mode knows every output column's source, and equally the one
point it knows both the author's config addressing and the final output
names. Each mode stamps its compiled `QuerySpec` with four per-output-column
maps: one `ColumnProvenance` (source table, source column, and the published keys of a
JSON column under `json_keys.keep`) per faithfully
carried column, one ordered `KindValueEntry` list per kind-name-as-value
column, the author-description map — the mode's override surface
translated to output-column keys while compiling — and `computed_docs`, one
forge-authored description and unit per dimensional `fk`, `ordinal`, `elapsed`
and `scd_window` column and per base number column (empty in source; a column is never in
both it and the provenance map). The kind-value list's
order is the plan's own event-source compile order — the deterministic order
the event log unions its sources — so the README's gloss list renders in the
order the column's values are sourced, never an order chosen at render time.

Beside the four maps, each spec carries two table-level facts stamped the
same way: the author table description (`author_table_description` — the
mode's table-level override translated while compiling; dimensional and
source stamp it from the table declaration, base from the matched rename
entry; `None` is "no override") and the table's `shape`
([`companion-artifacts.md`](companion-artifacts.md) § Table shapes), whose `change_log` form
is the one mark of the event log: only the source compiler states it, on exactly one spec
when the plan carries an events declaration.

`build_table_report`, which the full-export write dispatch and the incremental driver
both call, forwards all four maps and both table-level facts verbatim from the spec onto
`TableReport`, which is how they reach the companion builders on the report those builders
already receive; no builder entry-point signature carries a separate documentation
parameter. The
builders resolve each entry through the documentation view and never
re-derive provenance or overrides from SQL, config, or the materialized
schema. Map keys are output column names (post-rename — the names the
materialized schema carries), so a report entry joins its provenance by
name. Absence of an entry *is* the answer — "inherits nothing" for the
provenance map, "no override" for the author map — with no fallback and no
empty-string sentinel. Field shapes are the dataclass definitions in
[`query_spec.py`](../../src/fabulexa_forge/exporters/query_spec.py).

### The rendered dictionary

The companion README and manifest are the channel's rendered surfaces; their
placement and byte-form rules are
[`companion-artifacts.md`](companion-artifacts.md)'s contract (§ The README,
§ The manifest). The README renders per-table
resolved descriptions, per-column description and unit, and declared values with their
glosses, and the scenario narrative where the author wrote no overview; the manifest mirrors the same resolution machine-readably, with
JSON `null` encoding absence. The two surfaces render the same author-first
resolution and can never disagree, because resolution lives in the one shared
dictionary. An author-answered description carries `origin: "author"` and a
pinned event-log or computed-column answer `origin: "forge"`, none of them the
reader's: the reader's documentation view
remains two-authority (contract / sidecar) and never sees export config. The
manifest's embedded config carries the override fields like any other config
content, so the provenance of authored prose is on record. Documentation is
run-level — the contract fixes it at run initialization — so every window of
an incremental export renders identical documentation, covered by the
whole-state artifact rewrite rule; a description edited mid-drip simply
renders from the next emitting window's whole-state rewrite (§ Boundaries —
the fingerprint excludes the description surfaces).

### `init` annotations

Every annotation is a YAML **comment**; comments are not grammar, so the
self-gating guarantee (the emitted config parses and plans/streams clean) is
preserved by construction, and proposals are pure functions of
`(emit, code version)`. All three engines (dimensional, source, streaming)
annotate through the shared helpers in
[`init_annotations.py`](../../src/fabulexa_forge/exporters/init_annotations.py):

| Site | Annotation | When absent |
|---|---|---|
| Top of the generated config (all three engines) | `# Scenario:` comment block — `scenario_name` on the heading line, its line breaks and other whitespace runs collapsed to one space so the comment stays a comment, `scenario_description` indented beneath; either alone still renders | nothing |
| State / junction / dim / fact / stream stub for kind `K` or membership `(K, p)` | comment carrying the source table's `tables[].description` (a dim or fact stub: its source kind's) | nothing |
| A proposed property / column entry | comment carrying the property's `description` (and `unit`, appended; `(ns, instant)` or `(ns, duration)` on a marked time) | nothing |
| The `keys` block | none (§ Boundaries) | — |

A membership reference field's bare `fields` entry has two sidecar columns
(`member__<f>__kind` / `member__<f>__id`); the contract forwards the one
field declaration's attributes onto both, so they agree by construction — the
annotation reads the `member__<f>__kind` column's entry, a tie-break of
convention, not a semantic choice.

A proposed list may render block-style rather than flow-style to carry
per-entry comments — a formatting change with identical parsed value, not a
grammar change. Commented-out alternatives (membership blocks, collision
losers) carry the same annotations inside their commented bodies, so
uncommenting keeps the documentation.

The dimensional and source proposals also open with an active `title` built from
`scenario_name`. It is config, not an annotation
([`companion-artifacts.md`](companion-artifacts.md) § The title).

## Invariants

1. **Author-first, then one authority.** With an override present, the
   author's prose is the column's or table's description; with none,
   documentation resolves from exactly one source — the forge-pinned
   event-log set for the change log, the forge-pinned calendar set for
   `dim_date` and for an undescribed `date_ref` column (source-column or
   bound variant, by the report's `provenance` / `window_bounds`), the
   plan-stamped computed-column description (`computed_docs`), the forge-pinned
   structural descriptions, the sidecar for per-run columns and single-source
   tables. Never a blend, no
   fallback across authorities, no inference from names, types, or rows.
2. **Absence is absence, end to end.** No rendered surface ever emits
   placeholder prose ("no description"), a TODO, or derived text for an
   undocumented item.
3. **Sourced, never invented.** Every rendered documentation string traces
   to the sidecar, the vendored contract (units), a forge-pinned dictionary
   constant (the event-log table + column set; the calendar table + column
   set and the `date_ref` key descriptions; the interval-end
   description; the structural descriptions; the computed-column descriptions, which also
   name the tables and columns the config declares), or the author's export config — the
   same standing `readme_overlay` has on its surface. The only transformations are
   instance-placeholder substitution and those enumerated constant sets
   — nothing is ever derived from data, column names, or types, and a
   declared value list renders sourced values only: the sidecar's options,
   or their author-declared `value_map` images.
4. **Inheritance only under single-source provenance.** An output column
   inherits documentation iff exactly one source column faithfully fed it —
   answered once at plan compile, carried on the report, never re-derived
   downstream.
5. **Documentation is presentation.** No export's row membership, linkage,
   ordering, or values depend on documentation; datasets, notices, and exit
   codes are byte-identical with documentation absent, and with or without
   overrides. The channel's one data-plane effect is the corrupter's sidecar
   carrying the attributes forward.
6. **Run-level determinism.** Same emit + same config + same code version →
   byte-identical rendered documentation, identical across every window of an
   incremental export.
7. **The event log has no author tier.** No config surface addresses the
   event log's documentation — the events declaration rejects a
   `description` key (strict models) — so the author tier and the
   forge-pinned event-log tier never compete. `dim_date` is not a declared
   table, so no table-level override reaches the calendar set; a `date_ref`
   column's own `description` is the author's one reach into it.
8. **At most one change log per source plan, zero elsewhere.** Only the
   source compiler states the `change_log` shape, only on the event-log spec:
   exactly one when the plan carries an events declaration,
   none otherwise, and never in any other mode.
9. **At most one calendar table per dimensional plan, zero elsewhere.** Only
   the dimensional entry points compile `dim_date`, only when `date_dimension`
   is declared; the source and base modes state `calendar=None` on every
   report.

## Rationale

- **Provenance is stamped at plan compile, not recovered at render time.**
  Only the mode's compiler knows whether an output column is a faithful carry
  and of what; re-deriving the answer downstream from SQL text, config, or
  the materialized schema would be inference, and a wrong inheritance is a
  wrong meaning claim on real data. Stamping once also keeps the
  report's assembly mechanical — it forwards, never decides.
- **Computed columns inherit nothing because their meaning is
  mode-definitional.** A foreign key, an SCD-2 validity column, or the event
  log's `changes` has no single source whose prose describes it. What forge
  computed, forge can say: the four dimensional computed modes and base's number columns are
  described at plan compile, where the target dimension, the partition and the unit are
  known, and the event log by its pinned set. Giving base's number columns provenance
  instead would say they are carried from one source column, which is untrue of a link's
  number before the end of the data. A README whose key and measure columns sat
  blank beside described attributes would leave a reader to guess at exactly the
  columns no source explains.
- **The author tier outranks every forge answer because re-voicing is the
  author's call.** Producer-authored sidecar prose is not forge's to rewrite
  — forge replaces only the contract's structural strings. When a rename moves a column into domain vocabulary,
  only the author knows the prose that describes it there; a computed column
  is the same gap from the other side — its forge description is generic, and
  only the author can say what the derived value means in the table's own
  vocabulary.
- **Every structural string is reworded, not only those that point at the bundle.** A
  README whose own sentences were plain would still open most tables with "(fork_path, kind)",
  since the first column of most tables is structural.
- **The override re-voices; it cannot silence.** There is no "render
  nothing" spelling, and an empty or whitespace-only description is a
  load-time error: a suppression surface would make absence ambiguous
  (undocumented vs. silenced), and an author who wants no inherited prose
  beside a column writes better prose.
- **The event log's kind-value gloss is kind-level unless the author
  re-voices it per source.** A label's gloss is the source kind's
  `tables[].description` — absent for an author-declared kind unless the
  author supplied a `kind_descriptions` entry — or, when the label's events
  source declares one, that source's `description`. The override exists
  because the emit's description of a kind can state what the export's
  reader is meant to find (an unlabeled hunt tier whose host kind's
  description counts the attacking hosts), and the author must be able to
  re-voice every rendered string that is the emit's prose. Three options
  were weighed. *Reusing the author `description` of the table that exports
  the label's kind* adds no key but has no unambiguous mapping: a kind
  split across two tables (`where:` on `origin`) has two descriptions, a
  kind exported by no table has none, and a label's events source is not a
  table — the gloss would then silently fall back to the very prose being
  replaced. *A kind-keyed map* (`kind → gloss`) cannot tell apart two
  labels over one kind, which is exactly the split case. *A per-source
  `description`* maps one-to-one to the label it glosses (the source
  resolves the label) and won. What would change it: a gloss surface on
  other kind-name-as-value columns (junction `member__<f>__kind`), which
  would want a kind- or label-keyed map instead. A
  closed-domain column's value glosses render where the column itself renders
  (the state table's closed-domain gloss list) and are not duplicated onto
  the event log. An author table-level override on a *declared* table does not
  feed glosses: glosses are sidecar-sourced by design — they describe the
  bundle's kinds, not the export's tables.
- **The event log's documentation is forge-pinned because its columns are
  forge-constructed.** The log's columns mean exactly the same thing in
  every export and every domain — their semantics are the mode's published
  contract (the fixed column set, the first id, the changeset encoding) —
  which makes author prose the wrong tool and a config knob a surface with
  no legitimate use. Forge constructed these columns; forge describes them.
- **Annotations are comments because grammar must not move.** The `init`
  engines' self-gating posture — the emitted config parses and plans clean —
  is a contract; documentation that altered emitted grammar would put that
  guarantee at the mercy of per-emit prose.
- **`min` / `max` / `immutable` / `required` / `extra_data` are modeled and
  forwarded but not rendered** in the README, manifest, or `init` comments.
  They ride `ColumnSpec` because the corrupter's round-trip fidelity requires
  them; rendering them in the dictionary is a separable decision with its own
  presentation questions.
- **A table's family is its entry's, not its name's.** The contract composes table
  names and identifies a table by its sidecar entry; a property name may itself
  contain `__`, so a prefix match is a second authority for a fact the entry already
  states. One reader method serves both the family and the kind lookup, the shape
  `table_description` already has.

## Boundaries

- **Author input is description prose only.** The overrides re-voice a
  column's or table's description and nothing else: there is no unit
  override, no enum-gloss override, and no suppression — units and declared
  value lists are facts about the value, not voice. One gloss is re-voiceable:
  an events source's `description` replaces its `item_type` label's gloss
  (§ Rationale, the kind-value gloss bullet) — the emit's kind description
  is prose, and an author must be able to keep it out of a handout.
  `readme_overlay` is the author's table- and export-level prose channel:
  its `table:` note renders beside the resolved description and replaces
  nothing, and its `scenario` slot replaces or withholds the emit's
  `scenario_description` ([`companion-artifacts.md`](companion-artifacts.md)
  § The overlay grammar). The source event log's table and column
  documentation carries no author surface — it is forge-pinned (§ The
  pinned event-log documentation).
- **Corrupt configs carry no description surface.** The corrupter's
  base-emit writer forwards producer documentation attributes verbatim;
  re-voicing has no place in a corrupted base emit.
- **No `init` engine proposes description stubs.** Annotations are YAML
  comments; proposals are pure functions of `(emit, code version)`.
- **Streaming output carries no in-band documentation.** Streams have no
  companion artifacts, no documentation rides the messages, and the stream
  grammar carries no description override; streaming's place in the channel
  is its `init` engine only. A streaming-side documentation surface is a
  separate design.
- **The `keys` proposal block carries no annotations.** Identity election is
  not domain meaning; its guidance is the election menu's own commented
  alternatives ([`key-election.md`](key-election.md)).
- **Conformance is untouched.** No conformance check ranges over documentation;
  the channel adds no checks and changes none.
- **The incremental fingerprint excludes documentation.** The canonical
  config dump excludes the description-override surfaces at both
  granularities — the per-column surfaces and the three table-description
  fields — and `title` and
  `readme_overlay` alike; documentation is run-level presentation and can
  never make a resumed drip refuse. Editing a description mid-drip renders
  from the next emitting window's whole-state artifact rewrite
  ([`incremental.md`](incremental.md) § Drained detection and the cursor).
- **The typed `enum_domains` routing surface is values-only.** Every consumer
  that routes on the declared value set reads the values-only ordered
  mapping; glosses live in the documentation view alone
  ([`reader.md`](reader.md) § The documentation view).

## Related

| Document | Why |
|---|---|
| [`reader.md`](reader.md) | The documentation view — the one resolution point (contract vs sidecar authority, placeholder substitution, enum glosses, scenario narrative) every consumer of this channel reads through |
| [`companion-artifacts.md`](companion-artifacts.md) | The rendered dictionary's home — README ordering and manifest fields |
| [`references.md`](references.md) | Where a column's value points, the fact the calendar-key rule reads |
| [`date-dimension.md`](date-dimension.md) | The generated calendar and `date_ref` column mode the pinned calendar set documents |
| [`corrupters.md`](corrupters.md) | The base-emit writer whose round-trip invariant forwards the documentation attributes onto a corrupted emit |
| [`dimensional.md`](dimensional.md) / [`source.md`](source.md) / [`streaming.md`](streaming.md) | The three `init` proposal engines that annotate their output through the shared helpers |
| [`incremental.md`](incremental.md) | The windowed exports whose reports carry the same documentation, and the fingerprint that excludes documentation |
| [`key-election.md`](key-election.md) | The `keys` proposal block this channel deliberately leaves unannotated |
| [`../../contract/base-format.md`](../../contract/base-format.md) | The vendored contract — the documentation attributes' schema and the pinned structural-column strings |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principle #3 — sourced, never invented — the channel's governing rule |
