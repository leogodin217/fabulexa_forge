# Notice Channel

The package's one informational output channel. A **notice** is a frozen,
deterministic record of a plan-time fact the author did not ask about — a policy
omission, an empty-table warning — delivered synchronously to a caller-supplied
sink. Notices are data: same emit + config + code version → the identical notice
sequence, assertable in tests. They never touch stdout, never alter output data,
and never change the exit code. Every informational emission in the package flows
through this channel; there is no `warnings.warn` surface.

**Source:** [`src/fabulexa_forge/notices.py`](../../src/fabulexa_forge/notices.py),
tests in [`tests/test_notices.py`](../../tests/test_notices.py). The module is
mode-neutral — it sits at the package's top level beside `errors` and `anchor`, and
imports nothing from any mode — so every mode and both playback tiers import it
without crossing a layer. `fabulexa_forge.playback` re-exports `Notice` and
`NoticeSink`, so a library caller types its sink from the one import surface it
already uses.

## Boundary

- **In:** a `Notice` from any plan/compile path (dimensional validation, source
  plan, base plan, every mode's pre-write elected-key check and reference
  rendering count, every exporter's check of the keys a `json_keys` election names, the
  streaming eager pass and identity pre-pass, the incremental
  driver's per-window delivery decision, `init` proposal, and the playback seam:
  tier 1's selection resolution at `open_playback`, tier 2's compiles per ask).
- **Out:** each notice passed, synchronously and in discovery order, to the
  `NoticeSink` the caller supplied.
- Every entry point that can emit a notice takes a **required** `notice_sink`
  parameter — no default (Principle #7 applied to an output channel). A caller
  that wants silence passes a discarding sink; the library never chooses silence
  for it. The rule is total across the package: the streaming engine
  (`iter_stream_events`), the mixer's `seed_mixer_run` and the playback heads
  (`open_playback`, `open_shaped_playback`, `open_stream_playback`) carry the same
  required parameter, and every consumer threads it — the CLI verbs pass the stderr
  renderer.

## Semantics

| Property | Rule |
|---|---|
| Determinism | Same emit + config + code version → identical notice sequence, content and order. Notices follow plan iteration order |
| Severity | Informational only: a notice never changes output data, table sets, or the exit code. A policy may omit a column, table or foreign key from the output — the `slice_only` policy, or the corrupted-bundle rule below, a query table included — and its notice reports that omission; the policy decides the output, the notice only tells the author |
| Channel | Delivered synchronously to the `NoticeSink` as discovered; the CLI's sink ([`render_notice_stderr`](../../src/fabulexa_forge/notices.py)) writes one `notice: {message}` line to stderr. stdout is data delivery's channel (`init` prints its candidate YAML there) and is never touched |
| Timing | Notices are emitted before any data is written or streamed. A stream's notices that need a row (`elected-key-duplicate`, `json-key-unseen`, `stream-value-sent-as-text`) come from its identity pre-pass, at the first pull and before the first event; opening a stream head reads none |
| Incremental | Each driver invocation delivers its compile's plan notices once: a dimensional window that compiles two horizons delivers the end horizon's and drops the start horizon's (the same set); a `--next` drip re-emits its compile's notices each invocation (see [`incremental.md`](incremental.md)) |
| Streaming | `stream` and `mixer` run the eager pass for the head and again for the render; each notice reaches the author once — the head's are delivered, the render's dropped (`stream` first asserts they are a subset of the head's) (see [`stream-playback.md`](stream-playback.md)) |
| Errors vs notices | Anything knowable as wrong at validation time is an error, never a notice: a predicate value outside its column's declared domain is refused in every mode ([`selection-spine.md`](selection-spine.md)). Notices report policy outcomes the author did not ask about. These conditions are a notice on a **marked** bundle (one whose `base.json` carries `forge_corruption`, written by `corrupt`) and an error on an unmarked one, because a corrupted bundle exports best-effort by owner ruling: a column a config names that the bundle lacks (`column-absent-from-corrupted-bundle`; [`corrupters.md`](corrupters.md) § The marked bundle), an elected identity relation that is not one-to-one with `record_id` in base, dimensional and streaming (`elected-key-duplicate`), a drip window whose state repeats an `upsert` table's key (`window-key-duplicate`), and what a query table's columns, key and links show (the four `query-table-…` codes). Two more render a value `NULL` with a notice on a marked bundle and refuse an unmarked one, where it means the config is wrong: a length that is not whole units (`duration-not-whole`) and a text outside an election's two (`bool-text-unmatched`). `reference-unrenderable`, `history-value-uncastable` and `stream-value-sent-as-text` fire on any bundle: each reports a value the column's or field's type cannot hold, a policy outcome, not a config error |
| Shape | `code` + fully rendered `message` only — no structured subject fields. Tests key on `code`, and on the verbatim `message` where the subject (table, column, unit) matters |

### Notice codes

| `code` | Emitted by | Meaning |
|---|---|---|
| `slice-only-column-omitted` | source plan (per unit × column), base plan (per kind × column), `init` (per kind × column) | A `slice_only` column was dropped from an auto-projected surface (see [`slice-only.md`](slice-only.md)) |
| `elected-key-duplicate` | `export_source` and the source horizon compile — the windowed source export, and shaped playback's `window` and `state` over a source shape — on any bundle; base, dimensional and streaming (the stream identity pre-pass, before the first event) on a marked bundle only (per guarded `(kind, surface)` per invocation or ask, after the plan's notices and before any data) | A kind's elected identity relation is not one-to-one with `record_id`. Message: `elected key '<surface>' of kind '<kind>' is not one-to-one with record_id (rows=…, distinct record_id=…, distinct <surface>=…, NULL <surface>=…); rendered by <label>; the export proceeds with the emit's rows as they are`, with `; a reference to a record with more than one <surface> renders its least <surface>` appended when rows exceed distinct `record_id`. Each table's own identity column renders each row's own key, and every referencing column the record's least key. On an unmarked bundle base, dimensional and streaming refuse the condition (`ElectedKeyDuplicate`) ([`key-election.md`](key-election.md) § The elected-key uniqueness guard) |
| `reference-unrenderable` | source (state, junction and membership-source `item_id` columns; never the event log's `changes`, which is text), base, dimensional, the source and dimensional horizon compiles (each drip window and each tier-2 ask its own); any bundle; never streaming (a JSON field can hold the id, which `stream-value-sent-as-text` counts). One per `(output table, column)` that renders at least one NULL this way, in table then output-column order, after the compile and before any data | A reference names no record and no corrupt run recorded a key for it in the column's surface (or the row names no declared kind), and the column's type cannot hold the id, so it renders NULL. Message: `table '<t>' column '<c>': <n> reference(s) name no <kind> record and no corrupt run recorded a <surface> key for them (or the row names no declared kind); the column's type <type> cannot hold the id, so they render NULL. Elect record_id for <kind> to render them verbatim`. A reference rendered by any earlier step of the translated order draws no notice. On base's `BIGINT` `<p>_key` the remedy renders the ids in `prop__<p>`, not in the key column ([`key-election.md`](key-election.md)) |
| `history-value-uncastable` | source (state tables in a window), base, dimensional, their horizon compiles (each drip window and each tier-2 ask its own, at its end horizon); any bundle. One per `(output table, column)` that renders at least one NULL this way, in table then output-column order, after every `reference-unrenderable` notice of the compile | A `history` value is not a value of its property's declared type, so it renders NULL in a typed column. Message: `table '<t>' column '<c>': <n> reconstructed value(s) of <kind>.<property> are not a <type>, so they render NULL. The event log and a stream carry the text`. Over a history fact whose property's column a corrupt run dropped, the message says what the election reads in place of `<type>`, and ends `The bundle's history holds the text` ([`declared-types.md`](declared-types.md) § The notice) |
| `duration-not-whole` | source tables and dimensional, their horizon compiles (each drip window and each tier-2 ask its own); a marked bundle only. One per `(output table, column)` under a `duration` election that renders at least one NULL this way, in table then output-column order, after every `history-value-uncastable` notice of the compile | A length of time is not a whole number of the elected unit, so it renders NULL. Message: `table '<t>' column '<c>': <n> value(s) of <kind>.<property> are not a whole number of <unit>, so they render NULL. The event log and a stream carry the nanoseconds`. Over a history fact whose property's column a corrupt run dropped it ends `The bundle's history holds the nanoseconds`. An unmarked bundle refuses with `DurationNotWhole` ([`value-rendering-elections.md`](value-rendering-elections.md) § Inexact and unmatched values) |
| `bool-text-unmatched` | as `duration-not-whole`, under a `bool_parse` election, in one order with it | A text is neither of the election's two, so it renders NULL. Message: `table '<t>' column '<c>': <n> value(s) of <kind>.<property> are neither '<true>' nor '<false>', so they render NULL. The event log and a stream carry the text`. Over a dropped column it ends `The bundle's history holds the text`. An unmarked bundle refuses with `BoolTextUnmatched` |
| `stream-value-sent-as-text` | streaming's identity pre-pass (a `stream` run, a playback head's first pull, the mixer's seed), after its `json-key-unseen` notices and before the first event; any bundle. One per `(stream, field)`, in stream then after-image order | Events carry a value as the text it is, because the field's type cannot carry it: a damaged `history` value, a number, length or text an election cannot publish, an id with no known key. `<n>` counts events over the whole tape, a closing `r` included. Message: `stream '<s>' field '<f>': <n> event(s) carry a value of <kind>.<property> that is not written as a <type>, sent as the text it is. The field is a number or a boolean, so a consumer may refuse the text, or read it as 0 or false as Kafka Connect's JSON converter does`; under a `decimal`, `duration` or `bool_parse` the clause gives the election's reason (`is not a DOUBLE or does not fit DECIMAL(10,2)`, `is neither 'USD' nor 'EUR'`), and under an `instant` it is `is not a <type>`; for an id, `an id of <kind>.<name> that resolves to no <type> key through its row`; for an instant the last sentence is `The field is a string, so a consumer gets the raw text in place of the instant` ([`streaming.md`](streaming.md) § Values on the wire) |
| `window-key-duplicate` | the incremental driver and tier-2 `window()`, marked bundle only (one per window per repeating `upsert` table) | A window's end-horizon state repeats an `upsert` table's key, so that window delivers the table as a snapshot (replace) instead of refusing. Message: `window [<start_ns>, <end_ns>): table '<t>': <n> key value(s) repeat in the window's state; the window delivers the table as a snapshot (replace) instead of an upsert`. An unmarked bundle refuses with `WindowKeyDuplicate` ([`incremental.md`](incremental.md)) |
| `query-table-left-out` | the warehouse's compile (full export, each drip window, a range, each tier-2 ask about the table) and the open of shaped playback, a marked bundle only; one per query table, in the order in which they can be made, before any query runs | The columns of what the query reads show that it cannot run, so the export has no such table: a table or column is gone, a type is one it cannot take, or its `key` names a column that its result lacks. Every query table that reads it is left out as well, with its own notice. Message: `query table '<t>': <reason>; the table is left out of this corrupted bundle's export`, `<reason>` the first line of DuckDB's message, or forge's own text: `it reads '<u>', which this export does not have`, a type or function of a DuckDB extension, a result column whose name or type cannot be exported, a `key` that names no column of the result. An unmarked bundle refuses with `QueryTableRefused` ([`pending/query-tables.md`](pending/query-tables.md) § On a corrupted bundle) |
| `query-table-entry-dropped` | as `query-table-left-out`, after its notices; one per entry, `descriptions` before `references` of each table | An entry of a query table's `descriptions` or `references` names a column its result lacks, or a table or column the export lacks. Message: `query table '<t>': <reason>; the entry is dropped, since the bundle is corrupted` |
| `query-table-key-duplicate` | the warehouse's compile, a marked bundle only, once the query has run and before any data is written | A query table's key does not name one row. Message: `query table '<t>': key (<columns>) does not name one row: <n> value(s) repeat, such as (<value>); the table is written all the same, since the bundle is corrupted` |
| `query-table-link-broken` | as `query-table-key-duplicate`, after its notices | A link of a query table has values without a row in its target, or DuckDB cannot compare the two columns. README and manifest keep the link. Message: `query table '<t>': references: '<column>' links to '<u>.<column>', but <n> value(s) have no row there, such as '<value>'; the table is written all the same, since the bundle is corrupted` |
| `column-absent-from-corrupted-bundle` | dimensional validation, the source plan, the base plan, the streaming eager pass and the playback seam's tier-1 `open_playback`, on a marked bundle only (one per `(bundle table, column, config site)`, plus one per consequence — a derived column, an omitted table, a foreign key into it — carrying the root column's table, column and site) | A column the config names is absent from the corrupted bundle's table. Message: `table '<table>': column '<column>' is named by <site> but is absent from this corrupted bundle (base.json carries forge_corruption: a corrupt run dropped or renamed it, or the config misspells it); <result>`, where `<site>` is the mode's label for the config site and `<result>` the site's best-effort result (`omitted from the output`, `the predicate matches no row`, `it contributes no update`, `the entry is dropped; the rest of the map applies`, …). Each mode doc lists its sites and results ([`dimensional.md`](dimensional.md), [`source.md`](source.md), [`streaming.md`](streaming.md), [`base.md`](base.md); tier 1's selection sites in [`playback.md`](playback.md) § Over a marked bundle) |
| `json-key-unseen` | source, base, dimensional, their horizon compiles (each drip window and each tier-2 ask its own; a dimensional window the end horizon only) and streaming; any bundle. One per `(output table or stream, source column, key)`, after every other notice of the compile that reads rows and before any data | No value the column has anywhere in the emit, its `history` included, holds a key the config's `json_keys` names: usually a misspelling, or an emit too short to hold one. It is a notice and not an error because `keep` fails towards hiding and a correct config meets short emits. Message: `table '<t>': json_keys names '<key>' in '<column>', but no value of it in this emit has that key`, `table` for a stream too ([`json-keys.md`](json-keys.md) § A named key no value has) |
| `instant-written-as-nanoseconds` | source plan, an emit without the `time` mark only (per audited property of an `events` source, in source then property order); each drip window and tier-2 ask re-plans and re-emits it | An emit older than the `time` mark declares one instant, a lifecycle's `prop__entered__<L>` (`engine_written: lifecycle_entered`), and a log that audits it with no election writes raw nanoseconds since the tape began. Message: `events '<log>', events source #<n> (kind '<kind>'): property '<p>' is an instant and no render elects it, so its changes entries are raw nanoseconds since the tape began; add render: {<p>: {instant: timestamp}} to the source`, or `{prop__<p>: …} to table '<t>'` where a table publishes it. A column the sidecar marks `time: instant` draws no notice: without a format it is refused ([`date-formats.md`](date-formats.md)) |
| `keys-not-declarable-csv` | base / source full-export entry path, each incremental driver invocation (once per invocation, before data) | `declare_keys` met a resolved `csv` format: the data is identical and the key declaration undeliverable — CSV carries no constraint surface (see [`declared-keys.md`](declared-keys.md)) |

## Invariants

1. Notices are deterministic data: sequence content and order are a function of
   emit + config + code version.
2. A notice is non-fatal and side-effect-free on data: output tables, streams,
   and exit codes are identical with any sink.
3. stdout is never the notice channel.
4. The sink is caller-supplied and required; no entry point defaults it.

## Rationale

- **A sink parameter, not `warnings.warn`** — warnings are process-global,
  filterable by ambient configuration, and unordered as data; a synchronous sink
  makes the sequence deterministic, testable, and embeddable (a library caller
  routes notices wherever it likes).
- **stderr for the CLI** — stdout belongs to data delivery; an omission report
  interleaved with candidate YAML or piped data would corrupt both.
- **A top-level module, not an exporters one** — the channel imports no mode code
  and every layer emits through it; under `exporters` it would make tier-1 playback,
  which may import no mode code, an exception to its own layer rule.
- **A marked date without a format is an error, not a notice.** The sidecar says that the
  column is a moment, so an export that names no format for it is knowable as wrong when the
  config is checked, and every such column is refused at once
  ([`date-formats.md`](date-formats.md) § The rule). The notice stays for the emit that has no mark to ask by: refusing there would refuse exports
  of older data that run today.
- **No structured subject fields** — determinism makes the rendered message
  itself assertable; structured fields wait for a consumer that needs them
  (Principle #8).

## Related

| Document | Why |
|---|---|
| [`declared-types.md`](declared-types.md) | The rule `history-value-uncastable` reports |
| [`slice-only.md`](slice-only.md) | The policy whose omissions the channel reports |
| [`dimensional.md`](dimensional.md) | Emits `column-absent-from-corrupted-bundle` per config site; `init` emits skip notices |
| [`source.md`](source.md) | Emits `slice-only-column-omitted` per unit × column, and `elected-key-duplicate` per failing `(kind, surface)` |
| [`key-election.md`](key-election.md) | The rendering behind `reference-unrenderable` and the guard behind `elected-key-duplicate` |
| [`incremental.md`](incremental.md) | The per-window delivery decision behind `window-key-duplicate` |
| [`pending/query-tables.md`](pending/query-tables.md) | What a query table's columns, key and links show on a corrupted bundle, behind the four `query-table-…` codes |
| [`defect-visibility.md`](defect-visibility.md) | Why a rendered unresolved reference draws no notice: the data shows it, and `defects.json` is the answer key |
| [`streaming.md`](streaming.md) | Emits `column-absent-from-corrupted-bundle` from the eager pass; `iter_stream_events` and `seed_mixer_run` take the required sink |
| [`selection-spine.md`](selection-spine.md) | The shared value check, which refuses an out-of-domain predicate value rather than reporting it |
| [`base.md`](base.md) | Emits `slice-only-column-omitted` per kind × column |
| [`json-keys.md`](json-keys.md) | The election `json-key-unseen` checks |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The elections `duration-not-whole` and `bool-text-unmatched` report |
| [`declared-keys.md`](declared-keys.md) | The capability whose CSV posture `keys-not-declarable-csv` reports |
| [`incremental.md`](incremental.md) | Threads the sink through windowed compiles |
| [`corrupters.md`](corrupters.md) | The `forge_corruption` marker that makes a bundle marked, and the best-effort rule `column-absent-from-corrupted-bundle` reports |
| [`playback.md`](playback.md) | Every head takes the required sink; tier 1 notices at open, tier 2 per ask (`elected-key-duplicate` from a source shape's `state` and `window`) |
