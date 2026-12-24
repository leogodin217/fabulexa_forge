# Declared Types

The contract lets a producer give any column any DuckDB type. This doc owns the one rule
every surface follows for such a type, on its way in and on its way out:

> A type the producer declared reaches SQL only through the one cast function. Text from
> `history` becomes that type by a cast that may fail, and a failure is NULL plus a counted
> notice. A value already stored in a type never changes type on its way to an output, and
> prints in one time zone.

A stream is typed too, by the same declared type: a number, a boolean or a string
([`streaming.md`](streaming.md) § Values on the wire). Where the type cannot carry the value,
the stream sends the text.

So a tracked `DATE`, `UUID` or `HUGEINT` property exports, streams, drips, plays and
corrupts like a `BIGINT` one, and a `history` value a corrupt run made unreadable never
stops an export.

**Source:** the name check, the cast and author literals in
[`_sql.py`](../../src/fabulexa_forge/_sql.py); the read of a `history` text in
[`derivations/properties.py`](../../src/fabulexa_forge/derivations/properties.py) and
[`derivations/unreadable_history.py`](../../src/fabulexa_forge/derivations/unreadable_history.py);
the notice in
[`exporters/history_notice.py`](../../src/fabulexa_forge/exporters/history_notice.py);
carriage in [`reader/carriage.py`](../../src/fabulexa_forge/reader/carriage.py) and
[`_arrow_cells.py`](../../src/fabulexa_forge/_arrow_cells.py).
Tests: [`tests/test_sql.py`](../../tests/test_sql.py),
[`tests/test_declared_type_splices.py`](../../tests/test_declared_type_splices.py),
[`tests/reader/test_carriage.py`](../../tests/reader/test_carriage.py),
[`tests/writers/test_typed_columns.py`](../../tests/writers/test_typed_columns.py),
[`tests/corrupters/test_typed_columns.py`](../../tests/corrupters/test_typed_columns.py),
and, under [`tests/exporters/`](../../tests/exporters/), `test_declared_types.py`,
`test_unreadable_history_values.py`, `test_history_value_notice.py` and
`test_zoned_values.py`.

## Boundary

- **In:** a type string from the sidecar or from DuckDB's own `DESCRIBE`; SQL of a
  reconstructed `history` text; a query to run on an emit's or the corrupter's connection.
- **Out:** a cast expression; a typed expression with the predicate that says when the text
  could not be read; a `CarriedTable`; a notice per column.
- **Not here:** types a *config author* writes (`schema_drift.retype_to`, a supplement's
  columns). Those keep an allow-list, `is_recognized_sql_type`.

## Semantics

### The name check

`is_declared_type_name` decides whether a producer's type string may be spliced into a cast,
and `cast_to_declared_type` is the only function that splices one. It admits a string that:

- is made only of words, unsigned integers, double-quoted names, single-quoted strings,
  commas, round and square brackets, and spaces;
- starts with a word, and has balanced brackets;
- has no comma outside brackets;
- has no quote directly after a word character.

That admits `UUID`, `DECIMAL(18,3)`, `TIMESTAMP WITH TIME ZONE`, `INTEGER[]`,
`STRUCT(a INTEGER, "b c" VARCHAR[])` and `ENUM('a', 'it''s')`, and refuses
`BIGINT) FROM x --`. A string that passes splits into the same tokens here and in DuckDB, so
it cannot close the cast it sits in; DuckDB then reads it as a type or refuses it. The last
clause is what makes the tokens agree: DuckDB reads `E'\''` as an escape string, which ends
elsewhere than a plain one. A refusal is `SidecarStructureError` naming the type.

### Reading a `history` value

`history.value` is text. `read_history_value(text, type)` is the one place it becomes a typed
value, a `TRY_CAST`. A text the type cannot hold is **unreadable**: what it renders depends on
what the place holds.

| The place holds | An unreadable value renders | Counted |
|---|---|---|
| a typed column: base at a horizon, a source state table in a window, a type-2 version, a type-1 dimensional column at a drip's horizon, the truncated tape behind drips and shaped playback, a history-grain fact's `value`, the end bound of an `elapsed` over it, an `elapsed` correlated on it | NULL | `history-value-uncastable` |
| text: the event log's `changes`, tier-1 playback | the text itself, under a `decimal`, `instant` or `duration` election too | no |
| a streamed field, typed or elected | the text itself, a JSON string; on a marked bundle also the text of a value the type reads but a `decimal`, `duration` or `bool_parse` cannot publish | `stream-value-sent-as-text`, where the field is typed as a number, a boolean or an instant |
| an elected rendering of a typed column (`decimal`, `value_map`, `timestamp`, `duration`) | as the election treats NULL | once, for the column |
| the run number of a `journey` grain | no row: the grain is runs of 1 or more, and this is not one | no |
| the start bound of an `elapsed` | NULL, which the earliest-start rule skips | no |

Readable means DuckDB reads it. `' 7'` is a readable `BIGINT` and renders 7, so a padded or
re-cased value of a numeric, date or boolean property looks clean in a typed column. It shows in
the event log and tier-1 playback, which hold text, and in a stream of a marked bundle, which
sends a number, a boolean or an instant only for the type's own text: `" 7"` and `"TRUE"` go out as
strings and are counted ([`streaming.md`](streaming.md) § Values on the wire;
[`defect-visibility.md`](defect-visibility.md) § Visibility
scope).

- **An election works on the typed value.** `decimal` rounds the `DOUBLE` in every mode, so
  base, source, dimensional and a stream (`1.50`, a JSON number) show one number, the one
  `CAST(price AS DECIMAL(10, 2))` gives over the unrounded export.
- **Type-2 version boundaries come from the text**, so two different unreadable values are two
  versions, each NULL. So do a `history_interval` fact's intervals.
- **A history-grain fact's `value` has its property's type** on any bundle: its grain names one
  property, so the type is known. On a clean bundle a `BIGINT`'s and a `DOUBLE`'s CSV cell is
  the producer's text byte for byte; any other type's prints as its records cell does
  ([`writers.md`](writers.md) § Pinned text forms), a `BOOLEAN` as `True` / `False`.
- **At the tape's end a snapshot reads the records cells**, so the NULL is gone there, and a
  type-2 table shows the closing version that restores the cell
  ([`derivations.md`](derivations.md) § The tape's end and reconciliation). An unreadable
  value always disagrees with its cell.
- **A condition over `history.value` compares the typed value** wherever the selection leaves
  one tracked property ([`row-predicates.md`](row-predicates.md) § Literal typing).
- **An `elapsed` correlated on a history-grain fact's `value` matches the typed value** where
  `other_where` leaves one property of the grain's kind, of the same type or both numeric
  (`05` is 5, a `DOUBLE`'s `5.0` is 5 and its `5.4` is not), and the text where it leaves
  another type, several properties or another kind's. An unreadable value matches no row,
  itself included.
- **A property whose column a corrupt run dropped has no declared type left**, only its
  `history`. A history-grain fact over it reads `value` as text, and a `decimal`, a `date_parse`,
  a `json_keys`, a `duration` or a `bool_parse` over `value` reads each text as its own source
  type, a text it cannot read being NULL and counted like any other ([`dimensional.md`](dimensional.md) § Over a corrupted
  bundle).
- **An author's format stays strict.** A `date_parse` format, or a `json_keys` election over a
  string that is not JSON, fails loudly as those elections define. This rule covers types a
  *producer* declares.

### The notice

`history-value-uncastable` is delivered once per output column that renders at least one such
NULL, in table then column order, after every `reference-unrenderable` notice of the compile,
on any bundle ([`notices.md`](notices.md)):

```
table 'dim_team' column 'headcount': 2 reconstructed value(s) of team.headcount are not a BIGINT,
so they render NULL. The event log and a stream carry the text
```

The count is taken over the compiled table's own `FROM`, joins and row selection, so it equals
the NULLs a reader can find for this reason. A value the type reads but a `duration` or
`bool_parse` election cannot publish is NULL for another reason and has a notice of its own
([`value-rendering-elections.md`](value-rendering-elections.md) § Inexact and unmatched values).
A drip window and a tier-2 ask count their end
horizon. One scan of `history` (`unreadable_properties`) finds which properties hold an
unreadable value at all, and a column is counted only for those; a compile that reconstructs
no typed property runs no scan. Over security-logs' 903,617 rows the scan takes 12 ms.

In the typed column alone, an unreadable value, a lost one and one that never existed are all
NULL. They differ wherever `history` is shown as text: the log or the stream has an
entry with the bad text at that instant, or has no entry. The answer key settles it.

### Carriage: no type lost between two databases

A column leaves DuckDB through Arrow and enters another DuckDB in three places: the export
writers, the corrupter, and a playback consumer that loads the tables the seam hands it. Arrow
has no equal for some DuckDB types: a `UUID`, `JSON` or `ENUM` comes back as `VARCHAR`, a
`HUGEINT` as `DECIMAL(38,0)`, and a `BIT` or `TIME WITH TIME ZONE` with other *values*.

| A column's type | Carried as | Written as |
|---|---|---|
| returns from Arrow as itself, in bytes any Arrow reader can read | itself | itself |
| does not, at any depth | its DuckDB text, in a string field whose metadata entry `duckdb_type` names the type | cast back to the type |
| does not, and holds a `UNION` at any depth | refused, `SidecarStructureError`: the text does not say which member a value is | — |

`survives_arrow` asks DuckDB, once per distinct type per process, with a typed NULL. Forge
holds no list of types. A query with no such column runs unchanged.

| Site | Result |
|---|---|
| a DuckDB export column, and its type in the manifest | the type the compiled query gives it: a `UUID` is a `UUID` |
| a CSV export column of such a type | its DuckDB text ([`writers.md`](writers.md) § Pinned text forms) |
| an Arrow table the playback seam returns from a tier-2 `state` or `window` | a text-carried column is a string field with the `duckdb_type` entry; every other field has none. A consumer that loads it into DuckDB casts it to match forge's own export. Tier-1 snapshots render properties as text and carry no entry |
| `corrupt`'s output | every column in its working declared type: the source's, or what a `schema_drift` retyped it to |
| a corrupter operation over a text-carried column | reads it as its declared type: `typed_relation` registers a projection that casts each such column, so selection, canonical order, donor pools, placement, oracles and the writer share one view. Type gates read the declared type, so `typo` is ineligible on a `UUID` |
| `compare` | [`compare.md`](compare.md) § Column matching and canonical families |

**A value Python cannot hold is not changed.** Python's date and time types do not reach a
`TIMESTAMP_NS` between two microseconds, `infinity`, a year outside 1 to 9999, or the time
24:00:00. `_arrow_cells` is the one conversion of Arrow cells to Python values: the corrupter
keeps such a cell as its Arrow scalar and writes it back exactly, and a CSV holds that one
cell's DuckDB text.

### Author literals

A predicate element, a `value_map` key and a `sentinel` over a producer-typed column are cast
to its type through the same function. A predicate element the type cannot hold is refused at
load, in every mode and in `corrupt`, a number outside its type's range included. Forge
evaluates text, integers, floats, decimals and booleans itself; for any other type it runs the
one cast on an in-memory DuckDB, and the cast value's DuckDB text is the element's typed form,
so `2024-1-5` and `2024-01-05`, or two casings of one `UUID`, are one value to the rule that
decides whether two selections overlap
([`selection-spine.md`](selection-spine.md) § The form rule).

### One zone for a zoned value

A `TIMESTAMP WITH TIME ZONE` value prints in the resolved anchor's zone in every mode: a table
cell, a type-2 version, the event log's `changes`, a history fact's `value`, a stream's
after-image (with a `T` before the time, as its `ts` has), tier-1 events and snapshots. With no anchor it prints in UTC. The zone is a
property of the open emit ([`reader.md`](reader.md) § The session-zone pin).

The session zone alone does not reach a `history` text, which carries the producer's own
offset. `history_value_text` therefore prints a zoned text as its records cell prints: the
typed value's text in the session's zone, or the text itself where the type cannot read it. A
container whose form is readable but one of whose elements is not (`[garbage, <instant>]`)
prints NULL for that element. `holds_zoned_instant` says which types are zoned, nested ones
included; a `TIME WITH TIME ZONE` carries its own offset and is not.

A literal without an offset reads in that same zone: the anchor's in an export and in a
stream's `where`. `corrupt` resolves no anchor, so everything it reads or writes without an
offset (a `where` element, a sentinel, a retype) is UTC.

## Invariants

1. **One splice.** No SQL contains a producer-declared type except through
   `cast_to_declared_type`, held by a scan of the source.
2. **No `history` value stops an export through its type.**
3. **Types survive.** A DuckDB export column has its query's type; a column's declared type is
   equal before and after `corrupt`, except where a `schema_drift` retypes it.
4. **The notice counts what is there.** Its count equals the NULLs the delivered column holds
   for this reason. It never fires on a conformant emit.
5. **Output does not depend on the machine.** No surface reads the host's time zone.

## Rationale

- **The name check is structural, not a list of types and not a word pattern.** A word pattern
  refuses `INTEGER[]` and `STRUCT(…)`, which a producer may declare. Asking DuckDB to parse the
  name would itself be the splice. The check admits `DECIMAL(nextval('s'))`, which DuckDB
  refuses because a type's arguments must be constants; a test holds DuckDB to that, and a
  release that evaluates an expression inside a type reopens this.
- **An unreadable value is NULL with a notice in a typed column, and itself in text.** This is
  what an unresolved reference does, so a reader learns one rule. A JSON field can hold either,
  so a stream sends the text and its schema keeps the type. Widening the column to text
  would give a clean and a corrupted export different schemas; refusing would export nothing;
  silence would leave a NULL nobody can explain.
- **An `elapsed` start is not counted.** It renders no NULL of its own.
- **Types Arrow loses travel as text.** DuckDB's lossless Arrow setting turns every `BOOLEAN`
  into an extension type the corrupter's operations cannot write back to, and still loses
  `ENUM`. Moving the working set into DuckDB would change this call.
- **The seam names a lost type in field metadata.** Its consumer loads the Arrow and compares
  the result with forge's DuckDB export, so the two must be able to agree. Extension types
  would move the problem to the consumer.
- **A `UNION` with a lost member is refused.** `UNION(n HUGEINT, s VARCHAR)` comes back from
  its text as the other member, with no error: a silent change of value.
- **Decimals round the number, not its text.** Text gives 32.54 for `32.535` where the
  `DOUBLE` gives 32.53. Either alone is consistent; the number is the one a student gets by
  casting the unrounded export.
- **Every connection starts in UTC**, rather than each caller pinning a zone: the next caller
  would forget, and output would depend on the host.

## Boundaries

- **A nested instant before about 1900 can shift by seconds** when it sits beside a type Arrow
  loses (`STRUCT(u UUID, t TIMESTAMPTZ)`): DuckDB's text of a local-mean-time offset drops the
  seconds.
- **A records-grain `elapsed` whose start is an unreadable value is NULL with no notice.** The
  notice counts end bounds, and on a history grain a correlation on `value`.

## Related

| Document | Why |
|---|---|
| [`reader.md`](reader.md) | `Emit.query_typed`, the session-zone pin |
| [`derivations.md`](derivations.md) | The as-of rule and the truncated tape that read a `history` value |
| [`row-predicates.md`](row-predicates.md), [`selection-spine.md`](selection-spine.md) | The grammar, rendering and load check of a predicate over a typed column |
| [`writers.md`](writers.md), [`compare.md`](compare.md) | The text forms and the canonical families of carried types |
| [`value-rendering-elections.md`](value-rendering-elections.md), [`temporal-elections.md`](temporal-elections.md) | The elections over a typed value |
| [`playback.md`](playback.md) | The seam that returns carried tables |
| [`corrupters.md`](corrupters.md) | The working set that holds them |
| [`notices.md`](notices.md) | `history-value-uncastable`, `stream-value-sent-as-text` |
| [`streaming.md`](streaming.md) | The wire type of every declared type |
| [`../migrations/typed-values-and-defects-json-4.md`](../migrations/typed-values-and-defects-json-4.md) | What a consumer reads |
| [`../migrations/typed-history-facts.md`](../migrations/typed-history-facts.md) | What a consumer reads once a history fact's `value` is typed |
