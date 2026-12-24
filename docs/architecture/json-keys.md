# JSON Keys

`json_keys` is the one election on a JSON column: a VARCHAR column whose cells are JSON
object text. It has two optional parts. `keep` lists the top-level keys to publish and
leaves every other key out: its value, its name, and the moments it changed. `round` shows
named numeric keys at a declared number of fraction digits. It exists because one payload
can hold both a fact and the answer to the exercise: without it an author publishes the
whole column or none of it.

It attaches where the other value elections do ([`value-rendering-elections.md`](value-rendering-elections.md)
owns the `render` map, the attach sites and the event-log agreement rule). `round` is a
rendering like them. `keep` is more than a rendering: it decides what the column contains,
so it also decides what counts as a change of it. This doc owns both parts in every mode.

**The guarantee.** Take an emit, and a twin of it in which the left-out keys never
existed. The table, event log, type-2 dimension and stream exported from each are
byte-identical, apart from what § What `keep` does not hide lists.

**Source:** the grammar in [`config/models.py`](../../src/fabulexa_forge/config/models.py)
(`JsonKeys`; `JsonKeysElection` for a `render` map, `JsonKeysSpec` for a dimensional
`derived` column); the rendering and the comparison in
[`_sql.py`](../../src/fabulexa_forge/_sql.py) (`render_json_keys_expr`,
`kept_json_text_expr`, `register_render_functions`); the kept-keys mapping and the
unseen-key check in [`exporters/json_keys.py`](../../src/fabulexa_forge/exporters/json_keys.py).
Examples: the recipe [`source-json-keys`](../../examples/recipes/source/source-json-keys/config.yaml);
[`test_sql.py`](../../tests/test_sql.py) (cell by cell),
[`test_json_keys_modes.py`](../../tests/exporters/test_json_keys_modes.py) (every attach
site) and [`test_json_keys_twin.py`](../../tests/exporters/test_json_keys_twin.py) (the
guarantee).

---

## Boundary

- **Inputs.** A payload column's text as the faithful read serves it; the author's
  `json_keys` entry.
- **Outputs.** The published text of the cell; for the folds, a mapping from property to
  its kept keys; the provenance the companion dictionary describes the column by; the
  `json-key-unseen` notice.
- **Who sees whole payloads.** The reader, conformance, the corrupters, `compare` and
  tier-1 playback. `where` reads the emit's own value, as it does beside every election.

## Semantics

### What a cell shows

| Condition | With `keep` | `round` alone |
|---|---|---|
| Cell is `NULL` | `NULL` | `NULL` |
| Cell is a JSON object | `{`, the kept members in the cell's own order joined by `,`, then `}`. Each member is the key's source text, `:`, the value's source text | Every byte as it is, whitespace and key order included, outside the rounded numbers |
| No named key in the cell | `{}` | The cell unchanged |
| A named key is absent from this row | That member is absent; no `null` is invented | Nothing to round |
| A kept key occurs twice at top level | Both members, in order (refused if `round` names it too) | - |
| A left-out key occurs twice, or holds any value | Nothing: no error, no trace | - |
| A kept key's value is an object or array | Its whole source text | - |
| A rounded key's value is a number | Its rounded text | Its rounded text |
| A rounded key's value is JSON `null` | `null`, unrounded | `null`, unrounded |

Keys match by decoded name (an escaped spelling of `stage` is `stage`), exactly and
case-sensitively, at top level only.

Under `keep` the punctuation between members is always `,` and `:` with no spaces, in
every row, whether or not the row lost a key. Whitespace carried over from the source would
show which rows had one.

**Rounding** works on the decimal number the token denotes: exact decimal arithmetic over
its text, never a float64 re-parse, which would move ties (`0.005` at two digits is `0.01`
as a decimal and `0.00` through the nearest float64). Ties round away from zero. The result
has exactly the declared fraction digits (zero digits is the bare integer, no decimal
point), is always plain notation (`6.5e1` at zero digits is `65`), and is unsigned when it rounds to
zero. It may have at most 28 digits. A number that is not rounded, of any length, prints as
written.

### A change to a left-out key is not a change

Wherever forge compares two values of a property published under `keep`, it compares their
**kept text**: the kept members, before rounding.

| Surface | Condition | Result |
|---|---|---|
| Event log | A write changes only left-out keys | No `update` row; `id` stays dense without it |
| Event log | The same instant changes another audited property | One `update`, with no entry for the JSON property |
| Stream | A write changes only left-out keys, and nothing else in the change scope changes then | No `u`; it takes no `seq` |
| Stream | The property is in the change scope but not projected, so it has no `render` entry | Compared raw; `ignore` silences it |
| Type-2 dimension | A write changes only left-out keys | No new version; the current one runs on |
| Type-2 dimension | Several columns read the property, all with `keep` | Compared on the union of their keys |
| Type-2 dimension | Some column reads it without `keep` | Compared raw: that column shows the change |
| Any | A kept key changes but rounds to the same number | Still an event or a version, showing equal values |
| Any | The cell goes from `NULL` to an object with no kept key | A change, `NULL` to `{}`: whether a payload exists is not a key |
| A stream's closing `r`, a type-2 closing version | A marked bundle's record disagrees with `history` only in a left-out key | None |

**Which instants change a property.** The test is per property. An instant at which the
property has `history` rows is no change of it when every row tied there has the kept text
of the value standing before that instant: the one the as-of rule gives, the latest earlier
instant's winner ([`derivations.md`](derivations.md) § The as-of rule). Otherwise every row
tied there counts, so an injected duplicate of a visible change still shows. The property's
first `history` row always counts, and a record's creation is never dropped.

Text that is not a JSON object, or is nested too deeply to read, compares as itself. The
comparison never raises: the error comes from the rendering, so only for a row the export
selects. The folds' output values stay raw; only what they compare is kept text.

Membership collections have no updates, so on a junction, a membership stream and a
membership's log entries `keep` only selects.

### What `keep` does not hide

The first is a fact about the record. The rest are places this column's `keep` does not
reach.

- `last_mutation_sim_time` (`updated_at` in source) moves on any write, as it does for a
  write to any property the table leaves out. An author who hides a key of a *tracked*
  property leaves that column out too.
- A column that publishes the same property without `keep`: in another table, or through a
  dimensional `lookup`, which copies the other record's whole value. To publish some keys
  beside a fact, select them on the table that owns the property and join to it.
- A property the event log audits, no table emits and the events source does not elect. The
  log takes its elections from the tables and the source's own `render`
  ([`value-rendering-elections.md`](value-rendering-elections.md) § Event-log and after-image
  reach), so it shows the whole value. Elect `keep` in the source's `render`, or `ignore` the
  property in the log.
- A stream whose change scope holds the property and whose `properties` does not (above).
- A key inside a kept key's object or array.
- The value of a `where` entry, which the manifest's copy of the config carries.
- The emit's prose about the table or the scenario, which the README forwards. The author
  replaces it with a table `description` and the overlay's `## scenario`.
- On a tie only, which in practice only a marked bundle holds: which tied row wins, and the
  order of a duplicated record's copies, follow raw values. Rows tied at creation, or
  beside a visible change of the same property, can show as an update with no difference
  (`{}` in the log).

An incremental window is not on this list. Source and base deliver their record tables
whole, the log delivers its new rows, of which a hidden write makes none, and dimensional
delivers the rows whose published values differ between the window's two ends. A window that
holds only writes to left-out keys therefore delivers what an empty window does, unless
`updated_at` is published.

### Where it attaches

| Place | Behaviour |
|---|---|
| Source state table, base table | The column, under its source name in `render` |
| Source junction, membership stream | An element field, under its existing key |
| Source event log | Inherits the tables' election, or a source's own `render`, by the agreement rule ([`value-rendering-elections.md`](value-rendering-elections.md) § Event-log and after-image reach). Two `keep` lists with the same keys in another order are the same election |
| Kind stream | The projected property, under its bare name |
| Dimensional column on a records or membership grain, either SCD type | `derived: {json_keys: {from: …}}` |
| Dimensional `history_point` and `history_interval` grains | `round` works on `value`; `keep` is refused |
| `slice_only` property | Refused, as for any election |
| Incremental windows, shaped playback | The same compile, the same result |

### A named key no value has

`keep` fails towards hiding: a misspelt key publishes nothing it should not. The author
still loses the key they wanted, so every export and stream checks each key named in `keep`
or `round` and reports one that no value has, as a `json-key-unseen` [notice](notices.md):

```text
table 'security_events': json_keys names 'bytes_transfered' in 'prop__context', but no value of it in this emit has that key
```

- One notice per output table (or stream, named the same way), source column and key, in
  plan order, `keep` before `round`. A key in both is reported once, and so is one that two
  columns of a table name over one source column.
- The check reads the whole emit: the column's cells and, for a tracked property, its
  `history`. It does not depend on `where`, window or horizon, so each `--next` repeats the
  same notice.
- A cell that is not a JSON object has no keys. Invalid text is kept out by a `CASE` on
  `json_valid`, never a `WHERE`: DuckDB orders filters as it likes, and its JSON functions
  fail the query on such text and print it.
- A column the export dropped because a marked bundle lacks it is not checked; its own
  notice says so. A history grain's `value` is checked against its property's records
  column and `history`; when the records table lacks that column there is no check.
- It comes after the compile and before any data. A stream runs it in the identity
  pre-pass, at the first pull and before the first event, because opening a stream head
  reads no row ([`stream-playback.md`](stream-playback.md)).

### What an error may show

| Condition | With `keep` | Without `keep` |
|---|---|---|
| A selected cell is not a JSON object | Refused; the message withholds the text, says why, and gives the query that finds the rows | Refused, showing the value |
| A selected cell is nested past Python's recursion limit | Refused, the text withheld | Refused, showing the value |
| A rounded key is not a number, occurs twice, or rounds to more than 28 digits | Refused, showing that key's value: the key is published | The same |

The query in the message finds every refused row but one that DuckDB reads as JSON and forge
does not: a trailing comma, `NaN` or `Infinity`. The chained exception holds no payload
either, and the reader drops the Python trace DuckDB appends to an error raised in a
registered function ([`reader.md`](reader.md) § DuckDB resources).

### README and manifest

A column under `keep` inherits nothing the emit says about the whole payload, since a
description, a declared value or a unit may each name a left-out key. Its description is the
author's, else forge's own sentence naming the kept keys in `keep` order. It has no declared
values and no unit, whoever described it. With `round` alone all three are inherited. The
rule is [`documentation-channel.md`](documentation-channel.md) § Columns published by key.

Neither file says that keys were left out, as neither says that a column was. The manifest's
copy of the config shows `keep`, so a reader can tell the column is a selection, but not what
else the payload held.

### Batched functions

Two functions are registered on the emit's connection at open: `forge_json_keys` renders,
`forge_json_kept` gives the kept text. Each is a pure function of its arguments and takes a
batch of cells per call (DuckDB's Arrow form), computing equal payloads of a batch once.
DuckDB takes `NULL` cells out before the call, so a batch of `NULL`s arrives with no rows.
Neither may be registered one row at a time: DuckDB then attempts `import pandas` twice per
value, which forge does not install and Python never caches as missing. Over security-logs'
438,499 cells that form took 180 s for the export; the batched function renders them in 2 to
7 s, by how many payloads are distinct.

## Invariants

1. **The twin.** An export under `keep` equals the export of an emit that never held the
   left-out keys, but for § What `keep` does not hide.
2. **No trace.** No message, notice, README or manifest text that forge writes names a key
   or a value `keep` left out.
3. **`round` never moves an event set or a version.** The comparison is before rounding, so
   only `keep` decides what is a change.
4. **Byte preservation.** With `round` alone, output bytes differ from source bytes only at
   named, present, numeric top-level values. Under `keep`, a kept member's key and unrounded
   value are the source's bytes.
5. **One rendering.** Every attach site compiles `render_json_keys_expr`, so one election
   gives one text in a table, the log's `changes` and a stream.
6. **Raw values in the folds.** A fold's output values are the emit's; an empty kept-keys
   mapping gives the SQL text of a fold that never heard of `keep`.

## Validation Rules

Parse time, on `JsonKeys`: at least one of `keep` and `round`; neither written with no value
(read as absent, an emptied `keep` would publish every key); neither empty; no empty or
repeated key in `keep`; digits 0 to 12; and no `round` key that `keep` leaves out. Each
message names the field and the key.

| Plan-time rule | Checks | Message |
|---|---|---|
| `JsonKeysSourceIsVarchar` | The source column is declared VARCHAR, at every attach site; in a source state table and a kind stream it is not a reference, whose cells are keys (`got a reference`) | `json_keys requires a VARCHAR JSON column (got {type})`, after the site's own address |
| `JsonKeepOnHistoryGrain` | No `keep` on a `history_point` or `history_interval` grain | `column '{column}' on '{table}': json_keys.keep is not available on a {grain} grain, which has one row per write; use an scd: type2 dimension` |
| `ElectionKindConflict` | Every table emitting a property the log renders declares the same election, `keep` compared as a set ([`value-rendering-elections.md`](value-rendering-elections.md)) | That rule's |

## Rationale

- **One election holding both parts.** One column takes one election, and one payload can
  need both: a key left out and a byte count rounded. A key list outside `render` would be
  purer, since `keep` moves the event set, but it would mean five more config places, each
  with its own address, type and agreement checks, and two places to look for one column.
  `round`, not `precision`: in SQL, precision counts all digits.
- **`keep`, with no `drop`.** They differ in how they fail. With `drop`, a misspelt key, or
  a key a later emit adds, is published; with `keep` both stay hidden. A `drop` list would
  also sit in the manifest and tell the reader what was hidden. The cost is listing the keys
  of a wide payload.
- **A key no value has is a notice.** Refusing would stop a correct config on a short emit
  that has no such row yet. Silence would let an export ship `{}` everywhere and pass every
  label check.
- **A hidden write is no event, version or closing row.** The raw comparison would publish
  the timing of what was hidden: `[X, X]` in the log, an update with nothing new in a stream,
  two equal versions.
- **The folds compare kept text and keep raw values.** Rewriting `history` and the records
  table beneath every query would need no parameter, but `where` would then read the kept
  text, and it would have to be layered over the window truncation.
- **Source order, fixed punctuation.** The author's `keep` order would reorder data for no
  gain; the source's whitespace would mark the rows that lost a key.
- **Errors withhold the payload only under `keep`.** Without it nothing is hidden, and the
  value is the best diagnostic.
- **`keep` is refused on history grains.** Their rows are writes, so a write to a left-out
  key would be a row. Merging rows there would change what the grain means.
- **`keep` covers its column, not the property everywhere.** Leaving a column out of one
  table does not remove it from others either. The check on a finished dataset is
  [`tools/qa/label_free.py`](../../tools/qa/label_free.py), which finds a token at any JSON
  quoting depth.
- **`updated_at` moves on a hidden write.** It says when the record was last written, and
  moves when any property the table leaves out is written. One kind of property with another
  rule would make the column mean two things.
- **Python, not SQL.** A regular expression cannot tell a top-level key from the same name
  nested deeper, and DuckDB's JSON functions re-spell the bytes they pass through. A token
  that is copied or replaced in place keeps every other byte as the producer wrote it.
- **JSON `null` passes through `round`.** SQL `NULL`, an absent member and JSON `null` are
  three spellings of one fact, no value here. A string or a boolean contradicts the author's
  statement that the key is a number, and fails.

## Boundaries

- **Top-level keys only**: no nested paths, no recoding of a value, no splitting a key into
  a column of its own. A path language brings escaping and ambiguity rules, and the payloads
  met so far are flat.
- **No `init` proposal.** Nothing in an emit says which key is an answer or which number is
  over-precise.
- **No reach beyond the named column** (§ What `keep` does not hide).

## Related

| Document | Why |
|---|---|
| [`value-rendering-elections.md`](value-rendering-elections.md) | The `render` map, the attach sites and the event-log agreement rule this election shares |
| [`derivations.md`](derivations.md) | The folds that take the kept-keys mapping: change instants and the tape's-end disagreement |
| [`source.md`](source.md) · [`base.md`](base.md) · [`dimensional.md`](dimensional.md) · [`streaming.md`](streaming.md) | What each mode does with a hidden write |
| [`documentation-channel.md`](documentation-channel.md) | How a column published by key is described |
| [`notices.md`](notices.md) | `json-key-unseen` |
| [`reader.md`](reader.md) | Where the two functions are registered, and the error translation |
| [`../migrations/json-keys-and-csv-cells.md`](../migrations/json-keys-and-csv-cells.md) | What a consumer of security-logs, of CSV exports or of a running drip reads differently |
