# Defect visibility over a corrupted bundle

A corrupted bundle exports "as well as it can, warts and all" (Principle #3), and
`defects.json` names every defect `corrupt` injected. This doc owns forge's promise
to whoever grades a student's work on such an export: **every declared defect is
visible in each export mode that exports the damaged data**, and a grader knows,
from the defect's class and locator alone, where it shows. The promise rests on one
principle, applied by four rules that hold in every mode: **an export renders what
the bundle states, where the bundle states it.** A reference renders the bundle's
own value for its edge, a snapshot at the tape's end renders the records cells, a
same-instant tie renders each tied state, and every output row is one per bundle
row of its grain. Each rule's mechanism is owned by the subsystem that implements
it; this doc states the cross-mode contract, the defect × mode table that is the
grader's answer map, and the real-emit check that holds forge to it.

**Source:** no single module. The rules live in the shared derivations
([`derivations/translated_order.py`](../../src/fabulexa_forge/derivations/translated_order.py),
[`tape_end.py`](../../src/fabulexa_forge/derivations/tape_end.py),
[`row_state_events.py`](../../src/fabulexa_forge/derivations/row_state_events.py),
[`versioned_intervals.py`](../../src/fabulexa_forge/derivations/versioned_intervals.py),
[`reference_resolution.py`](../../src/fabulexa_forge/derivations/reference_resolution.py)),
the shared edge render
([`exporters/edge_render.py`](../../src/fabulexa_forge/exporters/edge_render.py)), the
elected-key guard ([`exporters/election.py`](../../src/fabulexa_forge/exporters/election.py)),
the corrupters' orphan-key recording
([`corrupters/state.py`](../../src/fabulexa_forge/corrupters/state.py)) and the reader's
`Sidecar.orphan_keys`. Tests: each mode's `test_unresolved_references.py`,
`test_same_instant_ties.py`, `test_tape_end_cells.py` / `test_reconciliation.py` /
`test_closing_versions.py` and `test_duplicate_rows.py`, with
[`tests/playback/test_corrupted_tape_consistency.py`](../../tests/playback/test_corrupted_tape_consistency.py)
for the replay algebra and
[`tests/integration/test_clean_identity.py`](../../tests/integration/test_clean_identity.py)
for conformant output.

## Boundary

- **In:** a bundle, marked or unmarked (a **marked** bundle's `base.json` carries the
  top-level `forge_corruption` member `corrupt` writes), and the orphan keys its
  corrupt runs recorded there, read through the reader as `Sidecar.orphan_keys`
  ([`reader.md`](reader.md) § The corruption marks). No export reads
  `defects.json`: a student's bundle has no answer key, and an export renders the
  same with or without one.
- **Out:** each mode's ordinary output, plus seven notices
  ([`notices.md`](notices.md)). Four say what a damaged value became
  (§ What a place shows of a damaged value): `history-value-uncastable`,
  `duration-not-whole`, `bool-text-unmatched` and `stream-value-sent-as-text`. Three are about
  keys: `reference-unrenderable` (a reference whose column
  type cannot hold any knowable value), `elected-key-duplicate` (an elected key that
  is not one-to-one with `record_id`; a notice on a marked bundle in every mode) and
  `window-key-duplicate` (a drip window of a marked bundle whose state repeats an
  `upsert` key). No config key and no `init` proposal belongs to this surface: every
  behavior is decided by the bundle and the existing elections.
- **The contract is not extended.** Orphan keys live inside forge's own top-level
  member, which the contract's schema admits (`additionalProperties: true`; a reader
  meeting an unknown top-level member MAY warn but MUST NOT fail), so composite's
  checker reads a marked sidecar as it reads any other.

## Semantics

### Two statements of one world

The bundle states the world twice. Each `records__<kind>` row states every column's
value **at the tape's end**, the sole branch's `slice_at`. `history` states **how**
each tracked value got there: one row per change, keyed `(fork_path, kind,
record_id, property, sim_time)`. A reference states its target twice more: the id
in `prop__<p>` and the target's `record_index` in `ref_index__<p>`. On a conformant
emit the statements agree: C6 round-trips the latest pre-slice `history` value to
the records cell, `sim_time` strictly increases within a series, every `history` row
is at or before `slice_at`, and C17 resolves every non-NULL reference to one target
row whose `record_index` equals its `ref_index__` cell. A corrupt run breaks these
statements on purpose and declares each break. Where they disagree, each rule below
decides which statement an output renders.

**Conformant means C1–C13 and C15–C26.** C22 holds a series' `sim_time` strictly
increasing and C21 every `history` row at or before `slice_at`, so an emit that passes
every check carries no tie and no post-slice `history`. A corrupted bundle can; the
rules render its ties and disagreements as sub-events, `r` events or closing versions.
Forge's own test fixtures keep the two statements in agreement (tracked cells equal to
`history`'s as-of at `slice_at`; [`README.md`](README.md) § Fixture invariants). An
emptied value is no disagreement: a later NULL `history` row in a column marked
`may_be_emptied` and a NULL cell agree, and every mode renders the NULL.

### Visibility, defined

A declared defect is **visible** in an output when the output, at the place that
renders the defect's location, carries the corrupted bundle's own statement: a
value, a row, a row's absence, a time or a column name. A value forge derived from
a *different* statement of the bundle does not count.

| Defect location (`defects.json`) | The place that renders it |
|---|---|
| records cell `(table, record_id, column)` | the cell of that column on every output row rendered from that records row at the tape's end; for a reference, also every referencing cell elsewhere that names the edge's target |
| records row | the output row(s) rendered from it: its presence, its copy, or its absence |
| `history` row `(kind, record_id, property, sim_time)` (post-corruption coordinate) | every event, version or horizoned snapshot value that reconstructs that series at or after that `sim_time` |
| membership row `(record_id, join_index)` / cell | the junction row, membership event or membership-grain row rendered from it |
| column (`schema_drift`) | the output column: its drifted name, its type, or its absence plus the `column-absent-from-corrupted-bundle` notice |

A mode **shows** a defect when at least one of its outputs that export the damaged
data makes it visible.

### Visibility scope

A mode can show only data it exports. These limits follow from a mode's shape or
from the author's config, not from a rendering choice:

| Limit | Where the defect shows instead |
|---|---|
| Base exports no membership tables | Every membership defect (`distort_intervals`, membership `duplicate_rows`, `delete_rows`, `dangle_reference`, `null_cells`) shows in every other mode's membership outputs; in base only through what it does to records (none) |
| A tape's-end snapshot has no time axis | A `history` defect whose damage lies before `slice_at` shows in base and source state at an earlier horizon (`slice_at: T`, an incremental window, playback `state(T)`) and in every event or version output |
| An audit log records writes, not table state | A records-cell defect on a tracked column (`null_cells` / `mutate_cells`, or `dangle_reference` / `mistype_reference` on a tracked reference) shows in source's state table, not in its event log; the log's replay disagreeing with the state table *is* the lesson |
| A stream carries no state after a record's delete | A records-cell defect on a tracked column of a deactivated record (its `d` delivered, its after-image gone) shows in no streaming output; it shows in tier-1 playback's `r`, source state and base |
| A typed column reads a `history` value as its type does | A padded or re-cased `history` value of a numeric, date or boolean property (`whitespace_pad`, `case_drift`: `' 7'`, `TRUE`) looks clean in a typed column; it shows where the text goes out as it is: the event log, tier-1 playback, and a stream, which sends a number, a boolean or an instant only for its type's own text. Under a `decimal`, `instant` or `duration` election it looks clean in the log and the stream too |
| A value with no colon can name its own cell's record | An any-kind reference's history value cut to a bare id, over a column of one declared kind, agrees with its cell when the id is the cell's own: no `r` and no closing version. `validate` still fails C6 and the defect declares it |
| The author's config does not export the damaged data | A config with no table over the damaged kind or property (a source config with no state table for the kind, a dimensional config with no table over the property, a `columns:` list that leaves the column out) shows nothing for it. A dimensional history fact's `where: {value: …}` is such a choice: a `history` value it drops shows in no row of that fact, and a tie it thins below two kept rows shows as one row ([`dimensional.md`](dimensional.md) § History point vs interval facts) |

### The four rules

On a conformant emit every rule reduces to the clean export: records cells equal the
latest `history`, so nothing reconciles; no series ties, so every instant is one
event; every reference resolves and its cell equals its translation; no update is
empty and no record repeats. The rules change only what a corrupted (or
contract-dishonest) bundle renders.

**1. A reference renders the bundle's own value for its edge.** At the tape's end a
reference is a **cell site**: it renders its own records cells, the `prop__<p>` id
under a `record_id` surface and the `ref_index__<p>` index under `record_index`.
Everywhere else (a value rebuilt from `history`, a horizon before `slice_at`, a
member id, a junction owner, an event-log entry) it is a **translated site**: the id
renders the first of the target's key at the horizon, a later record's own key, the
**orphan key** a corrupt run recorded for it, the id verbatim in a column that holds
text, and only then NULL with a `reference-unrenderable` notice. The orphan keys
are the corrupter's: every id that names no record on a marked bundle was orphaned
by forge's own corrupter, which records, for each, the keys that id had
(`delete_rows`: the deleted record's own `record_index` and `presentation_id`), now
stands for (`dangle_reference`: `-(n+1)` beside its `__dangling__<n>` sentinel, and a
minted presentation key) or misspells (`mistype_reference`, and a `mutate_cells` on a
reference's history value: a slip of the target's own keys), writes them into its `forge_corruption` entry and names
them in `defects.json` ([`corrupters.md`](corrupters.md)). An export reads those keys
and invents none, so a cell site and a translated site render one integer for one
orphan. Dimensional renders that key in its foreign-key column: a corrupted bundle's
warehouse carries the corrupted bundle's dangling key, found by the standard orphan
check. The order, the sites in each mode and the notice are
[`key-election.md`](key-election.md)'s (§ Rendering a reference: cell sites and
translated sites); dimensional's foreign-key table is
[`dimensional.md`](dimensional.md)'s.

**2. Tape's-end authority.** Every snapshot at or past `slice_at` reads each records
row's own cells, tracked columns included; every snapshot before it reads `history`
([`derivations.md`](derivations.md) § The tape's end and reconciliation). Outputs whose
consumer materializes state from changes close with a reconciliation at `slice_at`
for every records row whose cells disagree with its `history` there, the
disagreement taken by typed comparison over every history-tracked property of the
kind:

| Output | Reconciliation | Population |
|---|---|---|
| streaming state-changes | an `r` event at `slice_at` carrying the row's cells, an ordinary `seq` | records live at `slice_at` (a stream that delivered a row's `d` sends no `r` for it) |
| playback tier 1 | an `r` event at `slice_at`, an ordinary `seq` | every records row, deactivated included |
| a dimensional SCD-2 dimension | a closing version from `slice_at` carrying the row's cells | every records row whose cells disagree on the dimension's versioned columns |
| source event log, `history_point` / `history_interval` facts, journey facts | none: they record writes, and `history` is their whole statement | — |

Each copy of a duplicated record reconciles on its own cells. `history` rows stamped
after `slice_at` are events past the tape's end: event outputs render them at their
stamped times, and no snapshot absorbs them. What the rule shows, per defect family:

| Defect | Snapshot at the tape's end | Events / versions | Reconciliation |
|---|---|---|---|
| `null_cells` / `mutate_cells` on a tracked records cell | the corrupted cell | the clean trail | `r` / closing version carrying the corrupted cell |
| `dangle_reference` / `mistype_reference` / `mispoint_reference` on a tracked reference | the dangled / mistyped / mis-pointed cell | the clean trail | `r` / closing version with the cell |
| `drop_events` / `freeze_series` of a series' tail; `mutate_cells` on `history.value` of the latest row | the clean cell | the damaged trail | `r` / closing version restoring the cell: the "late correction" |
| `insert_rows` phantom (cells, no `history`) | the phantom's cloned cells | `c` with NULL tracked values | `r` / closing version with the cloned cells |
| a tracked column renamed by `schema_drift` | the cell under its drifted name | NULL (no series) | `r` / closing version with the cell |

**3. A same-instant tie renders each tied state.** All `history` rows of one series
at one instant take a fixed **tie order**: NULLs first, then non-NULL values in
descending `VARCHAR` order, so the as-of winner (the least non-NULL value) is last.
An instant where a change-scope property ties expands into one event (or version)
per tied state, ordered by the tie order, and the last carries every property's
winner, so it agrees with every snapshot at that instant. Snapshots keep the winner.
A collision therefore shows as two `update` rows in the source log, two `u` events
with consecutive `seq` in a stream or a tier-1 play, and a zero-length version in an
SCD-2 dimension and a `history_interval` fact. An exact duplicate tick shows as an
`update` with `changes = {}` in the source log and a second event in a stream; its
second version repeats the first and merges away in an SCD-2 dimension, and shows in
a `history_interval` fact. The fold rule is
[`derivations.md`](derivations.md)'s (§ Same-instant ties); each mode's rendering is its own doc's.

**4. One output row per bundle row of its grain.** No join multiplies a row: every
edge, lookup and identity relation an output joins is one row per `record_id`, and a
membership edge one row per `(owner, member)`. A duplicated
anchor adds exactly its copy, a duplicated target adds nothing to the rows that
reference it (and is a duplicate member of its own dimension), and a duplicated
membership row adds nothing. Copies agree only on `record_id` and `record_index`: a
later operation in the same run can rewrite one copy's cells. So a records-grain
row renders its own cells (its first hop included), a table's identity column
renders each copy's own key, and where a hop, lookup, member id or key reads one of
several disagreeing copies it reads the least value in `VARCHAR` order, the as-of
tie rule. A drip of a marked bundle whose window state repeats an `upsert` key
delivers that table as a snapshot for that window, with a `window-key-duplicate`
notice ([`incremental.md`](incremental.md)), so the drip still drains to the
one-shot export.

### The defect × mode table

Each cell names where the defect is visible under § Visibility, defined. "(scope)"
marks a § Visibility scope limit. Cells assume the export declares the damaged table
or column. Under a `state` selector a defect in the selected lifecycle's state shows as
rows moving: a record enters or leaves the unit where the bundle says it did, and a state
outside the lifecycle's own lands only in a `not_in` split
([`state-selection.md`](state-selection.md) § Over a corrupted bundle).

| Operation (class) | Source | Dimensional | Base | Streaming | Playback |
|---|---|---|---|---|---|
| `null_cells` / `mutate_cells`, records, untracked column | state row | records-grain row, type-1 dim | every horizon | every `c`/`u` after-image | events, snapshot |
| `null_cells` / `mutate_cells`, records, tracked column | state row at the tape's end (log: scope) | records-grain row; SCD-2 closing version | tape's end | closing `r` (a deactivated record: scope) | closing `r`; `snapshot(T ≥ slice_at)` |
| `mutate_cells`, `history.value` | log entry at that event; state at a horizon after it, until the series' next row | SCD-2 version; history and journey facts | horizons after it, until the series' next row (never the tape's end, which reads cells) | `u` after-image; closing `r` restoring the cell when it was the latest | events; `snapshot` before `slice_at` |
| `mutate_cells`, `history.value`, a value the property's type cannot read | log: the text; state at a horizon: NULL | SCD-2 version and history fact: NULL | NULL at horizons after it | the text, a JSON string where the field's type is a number or boolean, counted by `stream-value-sent-as-text` | the text |
| `mutate_cells`, `history.value` of a reference, naming no record | log: the recorded key, or the id under `record_id`; state at a horizon likewise | SCD-2 version and `via: value` key: the recorded key | `<p>_key` the recorded index at horizons after it | the recorded key | raw text |
| `null_cells` / `mutate_cells`, membership `elem__` | junction row; log join/leave entry | membership-grain row | (scope) | membership event | membership event and snapshot |
| `duplicate_rows`, records (`duplicate_row`, `near_duplicate_row`, `conflicting_duplicate_row`) | two state rows; each copy's log rows | two grain rows; duplicate dimension member | two rows | each copy's events | each copy's events and snapshot rows |
| `duplicate_rows`, `history` | empty `update` (`changes = {}`) at that instant | `history_interval`: zero-length row (SCD-2: merges away) | (scope: snapshot) | second `u` at that instant | second `u` |
| `duplicate_rows`, membership | two junction rows; two join/leave | two grain rows | (scope) | two membership events | two events and rows |
| `delete_rows`, records | row absent; every inbound reference (state, junction member and owner, log `changes`) renders the deleted record's id (`record_id`) or its old key (`record_index`, `presentation_id`) | row absent; inbound FKs carry the old key (dangling) | row absent; inbound `prop__<p>` the id, `<p>_key` the old index, at every horizon | `c`/`u` absent; inbound references the id or old key | absent; raw ids |
| `delete_rows`, membership | junction row absent; join/leave absent | grain row absent | (scope) | events absent | absent |
| `insert_rows` (`phantom_row`) | phantom state row; `create` without tracked entries | phantom grain row; SCD-2 closing version | phantom row (tape's end) | phantom `c`; closing `r` | phantom `c`, `r` |
| `schema_drift` | drifted column name / type; `column-absent-from-corrupted-bundle` notice | same | same | same | same |
| `dangle_reference`, records | `-1` (`record_index`) / `__dangling__<n>` (`record_id`) / minted presentation key, in state and log | dangling FK (`-1` or sentinel) | `<p>_key` `-1`, `prop__<p>` sentinel | `-1` or sentinel; closing `r` if tracked | raw id |
| `dangle_reference`, member id | junction `<f>_id` `-1` (`record_index`) or sentinel; log entry likewise | membership FK `-1` or sentinel | (scope) | member field `-1` or sentinel | raw id |
| `mistype_reference`, records (`mistyped_reference`, `case_drift_reference`, `whitespace_pad_reference`) | the misspelt id (`record_id`) or the slipped key, in state, and in the log's `create` entry when untracked (a tracked one's log: scope) | dangling FK: the misspelt id or the slipped key; SCD-2 closing version if tracked | `prop__<p>` the id or slipped key, `<p>_key` the slipped index: every horizon if untracked, the tape's end if tracked | every after-image if untracked; closing `r` if tracked | raw id |
| `mistype_reference`, member id | junction `<f>_id` the misspelt id or the slipped key; log entry likewise | membership FK likewise | (scope) | member field likewise | raw id |
| `mispoint_reference` (`mispointed_reference`, `point_in_time_dangling_reference`) | the donor's key (resolves); at a horizon before the donor's creation, the donor's own key: a forward reference | FK to the donor; a point-in-time FK before the donor's creation carries the donor's key | donor's key at every horizon (before its creation, a key that joins no row there) | donor's id or key | donor's id |
| `drop_events` / `freeze_series` | log entries missing; state at horizons | SCD-2 versions missing + closing version; history facts missing | horizons after the gap | `u` missing; closing `r` | events missing; closing `r` |
| `shift_sim_time` `offset` (`shifted_event_time`) | log entry at the shifted time (after `slice_at` if pushed past it) | versions / history facts at the shifted time | horizons | `u` at the shifted time | event at the shifted time |
| `shift_sim_time` `collide` (`tick_collision`) | two `update` rows at one instant | zero-length version, unless it repeats the version before it (SCD-2: merges away) | horizons: the early state | two `u` at one instant | two `u`; snapshot = winner |
| `shift_sim_time` `swap` (`reordered_event`) | values in swapped order | versions in swapped order | horizons | `u` values swapped | events swapped |
| `distort_intervals` `overlap` / `gap` / `left_before_join` | junction interval columns; join/leave times | membership-grain interval | (scope) | join/leave at distorted times | membership events; the replay algebra breaks only for `left_before_join` (declared) |

A chained `collide` (one whose predecessor tick the same operation emptied) is skipped,
so every declared `tick_collision` names a tick holding two or more rows ([`corrupters.md`](corrupters.md)
§ What freeze_series, drop_events, and shift_sim_time do).

### What a place shows of a damaged value

A damaged value is one its column's type cannot read, one the type reads though it is not the
type's own text, or one an election cannot publish. What shows depends on what the place can
hold:

| The value | A typed table column | The event log's `changes` | A stream | Tier-1 playback |
|---|---|---|---|---|
| a `history` text the type cannot read (`twelve` for a BIGINT) | NULL, `history-value-uncastable` | the text | the text, `stream-value-sent-as-text` | the text |
| a text the type reads that is not its own (`" 16"`, `TRUE`) | the value: it looks clean | the text | the text, `stream-value-sent-as-text` | the text |
| the same, under `decimal`, `instant` or `duration` | the elected value | the elected value | the elected value: it looks clean | the text |
| a value the `DECIMAL` cannot hold (`nan`, `inf`, too many digits), under `decimal` | the export fails | the export fails | the text, `stream-value-sent-as-text` | the text |
| a length that is not whole units, under `duration` | NULL, `duration-not-whole` | the nanoseconds | the nanoseconds, a string, `stream-value-sent-as-text` | the nanoseconds |
| a third text, under `bool_parse` (`YES` where the text is `yes`) | NULL, `bool-text-unmatched` | the text | the text, `stream-value-sent-as-text` | the text |
| an id no step of the translated order resolves, in a column that is not text | NULL, `reference-unrenderable` | the id | the id, a string, `stream-value-sent-as-text` | the id |

- **In a stream the damage reaches the consumer.** The Debezium schema says `int64` and the
  payload holds `"twelve"`. A consumer that checks types rejects the message. One that does not
  check stores a wrong value: Kafka Connect's own `JsonConverter` reads `0` ([`streaming.md`](streaming.md) § Values on
  the wire).
- **The counts differ by design.** A table's notice counts output rows, a stream's counts
  events: one bad `history` value rides every event of its record until the next change.
- **Marked and unmarked.** A text the type cannot read is treated alike on both. The rows about
  a text that is not the type's own, a `DECIMAL`, a length and a third text are a marked bundle's:
  an unmarked one sends a readable text as its value, and refuses the last three.

### What `defects.json` promises a grader

`defects.json` is version 5 ([`corrupters.md`](corrupters.md) § `defects.json`: what a
consumer reads). Its `orphan_key` field names, on every defect that orphans an id, the key
every integer- or presentation-surface reference to that orphan renders. Forge's
promise to a grader is the table above plus five rules:

1. Every declared defect is visible, by § Visibility, defined, in each mode cell of
   the table not marked (scope), provided the export declares the damaged table or
   column.
2. A location maps to output by the bundle's keys:
   - a records locator maps to the output rows rendered from that `record_id`
     (under a `record_index` or `presentation_id` election, through the bundle's
     own `records__<kind>` row);
   - a `history` locator maps to the event or version at its post-corruption
     `sim_time`;
   - a membership locator maps to the `(owner, join_index)` row.
3. An orphaned reference renders, in every integer- or presentation-surface column,
   exactly the key the defect's `orphan_key` names. Every dangle of one run toward
   one kind shares it, and so do all defects that misspell one id the same way; the defect's locator names the referencing row, so a grader
   matches a dangling foreign key to its defect by the referencing row and checks
   the key.
4. A conformant bundle's exports carry nothing in the table:
   - no reconciliation `r` and no SCD-2 closing version;
   - no two record events of one records row with one op at one instant;
   - no zero-length version;
   - no empty `update`;
   - no unresolved reference and no orphan key;
   - no `reference-unrenderable`, `history-value-uncastable`, `stream-value-sent-as-text`,
     `duration-not-whole`, `bool-text-unmatched` or `window-key-duplicate` notice.
5. A NULL cell in an export may be planted or real. `null_cells` touches the records
   cell only: on a tracked column of a type C6 round-trips (BIGINT, DOUBLE, BOOLEAN,
   VARCHAR) the series still ends on a value, so the bundle fails C6 and `defects.json` lists the cell, while a real emptying — a later NULL `history`
   row in a column marked `may_be_emptied` — has NULL in both and passes. In an export
   without its bundle, only the answer key tells the two apart, as for an untracked
   column.

**What a misspelt key teaches depends on the key style elected for its kind.** For a patient
`PAT_000018` with index 17:

| Key style | Renders | What finds and repairs it |
|---|---|---|
| `record_id` | the misspelt id | the anti-join finds it; the nearest real id, or `TRIM` / `UPPER`, repairs it |
| `record_index` | 71, or 177 | an integer key has no spelling: only the orphan check finds it, and only the key or the source system repairs it |
| `presentation_id`, text | `PTA_000018` | as `record_id`, in the business key |
| `presentation_id`, another type | a legal value of that type that joins nothing | a valid format is not a valid key |
| `presentation_id`, none recorded | `NULL`, counted by `reference-unrenderable` | the column cannot hold it |

A student replaying a tier-1 play against `snapshot(slice_at)` finds exactly the
reconciliation events: the records rows on which C6 fails, minus rows the manifest
says had no tracked series to compare. Replay and snapshot differ only where the
manifest declares one of the replay algebra's four conditions
([`playback.md`](playback.md) § One event-time line, inclusive T).

## Invariants

1. **Clean output is the rules' reduction.** On a conformant emit every mode's
   output, notice sequence and exit status carry no artifact of § What
   `defects.json` promises a grader, rule 4. On all nine published worlds the
   reconciliation predicate holds for zero records rows.
2. **Export invents no key.** Every rendered reference value is a records cell, a
   record's key, a recorded orphan key or the id itself; the only NULL a non-NULL
   reference renders is counted by `reference-unrenderable`.
3. **One key per orphan.** After every corrupt run each `ref_index__` cell that names
   an orphan equals the orphan's recorded `record_index`, so cell sites and
   translated sites render the same integer for it, in every mode, horizon and drip
   window.
4. **One output row per bundle row of its grain**, in every mode, on any bundle.
5. **The event set is independent of the projection.** A tie's sub-event count is
   taken over the change scope and the reconciliation over every tracked property,
   so projecting one more property adds no event, and playback's `seq` counts the
   same events as its play. A property published under `json_keys.keep` is the author's
   exception: a defect that shows only in a left-out key shows in no event, closing `r` or
   version of it ([`json-keys.md`](json-keys.md)).
6. **A drip drains to its one-shot export** in source, base and dimensional on every
   corrupted bundle; only a window whose end passes `slice_at` reads tracked records
   cells or carries a closing version.
7. **Deterministic.** Two runs over one corrupted bundle are byte-identical, notices
   included: tie order, copy order and the least-of-disagreeing-copies reads are
   functions of the bundle's rows, never of its physical row order.

## Evidence: the real-emit check

Every rule is proven on synthetic fixture emits built with forge's own builder, each
test failing on code that hides or mangles the rendering the rule promises. The
real-emit check then holds the whole promise on two published worlds: `nhs`
(presentation-id elections, multi-hop dimensional paths, SCD-2, collections, four
example configs) and `security-logs` (`record_index` everywhere, the widest emit and
the peak driver). Each run goes through the machine-wide exclusive gate, one at a
time, after a synthetic run of the same commands. It shows:

1. **Corrupt.** An every-operation config and the world's packed `corrupt.yaml` each
   write a corrupted bundle and its `defects.json`.
2. **Export every mode** with the world's example configs: source, dimensional, base
   (tape's end and one `slice_at` between two declared `history` defects),
   streaming (JSONL) and a whole-tape tier-1 play. A checker, first proven on a
   synthetic emit to fail where a defect's visible form is missing, asserts for
   every declared defect the visible form its class has in § The defect × mode
   table, and lists each (defect, mode) pair as found or against a § Visibility
   scope limit. For every `orphan_key`-carrying defect it asserts that every
   integer- or presentation-surface column referencing the orphan carries exactly
   that key. On the tier-1 play it asserts that replay to the end differs from
   `snapshot(slice_at)` only where the manifest declares one of the replay algebra's
   four conditions: an inverted interval, a duplicated row, a `history` row past
   `slice_at`, or a history-tracked column retyped by `schema_drift` (declared by
   its `column_retype` defect: the snapshot renders the retyped cell, the events the
   `history` text, and the typed reconciliation emits no `r`).
3. **Export the clean world** in the same modes and assert every absence of § What
   `defects.json` promises a grader, rule 4, and an empty `Sidecar.orphan_keys`.
4. **Determinism.** A second run of every export is byte-identical, notices
   included.
5. **Peaks.** Every export peaks under 4 GiB at the default thread cap, with the
   host's transparent-huge-pages setting recorded beside each figure.

**What a page says a student sees is checked too.** The merge-gate matrix exports a world's
corrupted emit through its curated dimensional, source and base configs and runs
`readme_sql.py --corrupted` on the world's pages. A curated `corrupt` row of the matrix has a
README cell when a page of its world has the line `Result on the corrupted extract:`; every
other `corrupt` row shows `-`. The comparison rule is [`../PROCESS.md`](../PROCESS.md)'s.

**The checker reads values as forge renders them**, never as raw bundle values: an
`instant: timestamp` render as the anchored timestamp text, a source event log's
`item_type` by forge's rule (`item_type`, else the `kind_labels` label, else the
kind), an any-kind `history` value in its raw `kind:id` form, a column under its
config rename, and a `history_point` fact through its `where: {value: …}`. Its known
limits are listed with the kit itself, in the real-emit kit's `COMMANDS.md`
§ Known limits (the kit lives outside the repo, beside the design's handoff).

**Status.** On `nhs` and `security-logs` (emits at composite `4a284c048`, forge
`cb3ff87`, THP `always [madvise] never`), every declared defect of the
every-operation and packed runs is found in each mode or listed against a scope
limit: 0 missing over 133,693 declared defects (the check the design recorded as
its Claim 23). Every orphaned reference renders
exactly its `orphan_key`, the clean exports carry no artifact, every export repeats
byte-identically, and every peak is under 4 GiB (exports at most 1.37 GiB, nhs
source; the whole-tape tier-1 play at most 3.26 GiB, clean security-logs). On forge
`ed6a2f8f` (emit `65e40fad5`, THP `madvise`), every export of the nhs and security-logs
bundles corrupted by their shipped and every-operation configs peaks at most 1.22 GiB
(nhs, shipped config, source) and every stream at most 1.25 GiB; the tier-1 play was not
re-measured. **The
check was met then except for 211 `tick_collision` defects (21 nhs every-operation,
96 security-logs every-operation, 94 security-logs packed) that named a tick holding one
row: a chained collide, which forge now skips ([`corrupters.md`](corrupters.md) § What
freeze_series, drop_events, and shift_sim_time do). **Re-check on security-logs**
(forge `8530a13`, the same emit, THP `always [madvise] never`): every-operation 65,744
declared defects and packed 53,025, each × 6 modes, 0 missing and 0 mis-declared; of the
8,363 and 8,815 declared `tick_collision` defects, none names a tick holding fewer than
two rows (the kit's `one_row_collisions.py`). The check is met on security-logs; nhs was
not re-run. **With mistyped references** (forge `5f176bb4`, the same emit, THP `madvise`):
security-logs' packed 57,409 declared defects × 6 modes, 0 missing and 0 mis-declared, and
of 33,804 orphan-key checks none bad; the one the kit could not decide, the streamed
`source_host` field, was compared directly and all 442,883 keys are the expected ones. The
highest peak is the tier-1 play's 3.59 GiB.

## Rationale

- **"Visible" means the output carries the bundle's own statement at the defect's
  location, within the data the mode exports.** "Every mode shows every defect in
  its default output" would need a fabricated membership table in base and a time
  column in a snapshot. A notice per defect is not data, and a count on stderr
  would hand a student the answer key. The definition is mechanical, so the
  real-emit check asserts it per defect.
- **One principle in every mode, not per-mode choices.** Per-mode rules break
  tier-2 bridging (a source or dimensional shape must equal its mode's export over
  the truncated tape), and base at `slice_at: T` would disagree with source state
  at the same horizon.
- **The maker of a defect keeps its key** (owner ruling). Every orphan on a marked
  bundle is forge's own, so the corrupter records its keys as part of the declared
  defect. The alternatives — NULL plus a notice, widening the column to text, or a
  bundle-wide lookup assembled from other rows' cells — either hide the defect or
  make export invent a value. A deleted target's old `record_index` and a dangle's
  `-(n+1)` are the integers the corrupter already leaves in `ref_index__` cells, so
  the recorded key is the bundle's own statement.
- **A marked bundle exports; an unmarked one refuses where a refusal names a config
  error.** A repeated elected key or a repeated drip key on a clean emit is a config
  error the refusal's remedy fixes; on a marked bundle it is a declared defect, and
  refusing would export nothing in that mode, against the corrupted-bundle posture.
- **The real-emit check runs on `nhs` and `security-logs`.** Together they cover
  every election surface, multi-hop paths, SCD-2 and the widest emit; `retail`'s
  coverage overlaps `nhs` and it does not drive the peak.

## Boundaries

- **Base exports no membership tables.** Its membership defects show in every other
  mode (§ Visibility scope).
- **Untracked (type-1) columns read the current records cell at every horizon**, the
  declared temporal-honesty exception; tape's-end authority changes nothing for
  them.
- **Lifecycle and derived time columns** (`created_sim_time`, `active`,
  `deactivated_at`, source's `updated_at`) are computed from the recorded trail.
  Tape's-end authority governs value columns only.
- **Membership tables reconcile nothing.** A membership table is a single statement
  with no `history` twin.
- **Dimensional's destination-population closure** for a resolved target holds on
  every bundle: a target a dimension's `where` or `state` leaves out renders NULL. Only a target
  that is no record of the destination kind renders its raw value.
- **No `FOREIGN KEY` constraint** is declared by any writer, so a warehouse carrying
  a corrupted bundle's dangling keys loads.
- **The `via: membership` fan-out over distinct members** (an owner whose passing rows
  name several members, on a conformant emit) is the author's to narrow with `where`; it
  is not a defect and the check does not count it. One member held in several rows never
  repeats the fact row ([`dimensional.md`](dimensional.md) § Foreign keys).

## Related

| Doc | Why |
|---|---|
| [`corrupters.md`](corrupters.md) | The operations, `defects.json`, and how each orphan's key is kept, minted or slipped |
| [`reader.md`](reader.md) | `Sidecar.orphan_keys` and the marker's refusals |
| [`key-election.md`](key-election.md) | Cell and translated sites, the translated order, `reference-unrenderable`, the elected-key guard |
| [`derivations.md`](derivations.md) | The tie order, sub-events, the tape's-end rule, reconciliation and closing versions, one row per `record_id` |
| [`playback.md`](playback.md) | The replay algebra and its four declared conditions |
| [`incremental.md`](incremental.md) | The marked-bundle snapshot fallback for a repeated `upsert` key |
| [`notices.md`](notices.md) | The notice codes |
| [`migrations/corrupted-bundle-exports.md`](../migrations/corrupted-bundle-exports.md) | What loom, workshop and complex_queries read on corrupted-bundle exports |
| [`migrations/typed-values-and-defects-json-4.md`](../migrations/typed-values-and-defects-json-4.md) | The same, for `defects.json` version 4, mistyped references and typed values |
| [`migrations/defects-json-5.md`](../migrations/defects-json-5.md) | What a reader of `defects.json` meets in version 5 |
| [`declared-types.md`](declared-types.md) | What an unreadable `history` value renders |
| [`value-rendering-elections.md`](value-rendering-elections.md) | What `duration` and `bool_parse` do with a value they cannot publish |
| [`migrations/stream-values-entity-and-lengths.md`](../migrations/stream-values-entity-and-lengths.md) | What a consumer of a corrupted stream changes |
