# Writers

**Status:** Implemented. Code is the contract — see
[`writers/`](../../src/fabulexa_forge/writers/)
(`csv.py`, `duckdb.py`) and
[`tests/writers/`](../../tests/writers/). Public API: `write_csv`,
`write_duckdb`.

The output adapters. A writer takes a table's ordered parts — one `SELECT` for almost
every table — reads each through the emit (`Emit.query_typed`, or its batched form
`Emit.query_typed_batches` for CSV), never a raw connection, and
serializes the results in order to one output target, each column in the type its query gives
it ([`declared-types.md`](declared-types.md) § Carriage). Writers are generic: they carry no mode or schema knowledge
and own only their output. CSV and DuckDB serve every mode that materializes a
`SELECT` (dimensional, source, base); most of their serialization contract —
column typing, newline handling, the windowed DuckDB append path — is documented
with their first consumer in [`dimensional.md`](dimensional.md). The pinned
per-type text forms (§ Pinned text forms) are a cross-mode writer contract
owned here, since they serve every mode with an elected rendering
([`temporal-elections.md`](temporal-elections.md),
[`value-rendering-elections.md`](value-rendering-elections.md)).

---

## Boundary

- **Inputs.** The open (read-only) `Emit`, the output table / file-stem name, the
  table's ordered `SELECT`s (`QuerySpec.parts`), and the output location (a directory, or a `.duckdb` file path for
  the DuckDB writer).
- **Output.** One `<name>.csv` file or one typed table in a `.duckdb` file. Each
  writer returns the row count written; a zero-row result still emits the file /
  table.
- **Materialization.** The DuckDB writer runs each part through `Emit.query_typed`, the
  CSV writer through `Emit.query_typed_batches`; none opens `run.duckdb` directly. Both
  run the part on the emit's own connection, so a part that reads staged relations
  ([`reader.md`](reader.md) § Three read surfaces) reads them under the staging rules.
- **Planned paths, callable.** `csv_output_paths(out, table_names, window_label)`
  names every data file a CSV write lands — `<out>/<table>.csv`, or
  `<out>/<window_label>/<table>.csv` under `--next` — the writer's placement
  convention made callable, so the write step and the supplement
  source-is-output gate ([`supplements.md`](supplements.md)) read one authority.
  The DuckDB writer exposes none: its one output is `out` itself.

## Semantics

A writer reads each part as typed Arrow, serializes it to one target, and returns the
row count written, summed over the parts; a zero-row relation still emits the file or
table. Writers hold no schema or mode knowledge. The
non-temporal CSV and DuckDB serialization contracts — column typing, newline
handling, and the windowed DuckDB append path used by incremental export — are
documented with their first consumer in [`dimensional.md`](dimensional.md).

### Ordered parts

A table's rows are the concatenation of its parts' rows, in part order, and each part
carries its own total `ORDER BY`. A writer runs the parts one at a time: the DuckDB
writer holds one part's result at a time, the CSV writer one batch of one part (§ The
CSV writer streams). The first part supplies the header or the table's columns;
every later one is appended. On the windowed DuckDB path `replace` writes the first part
as the whole table and appends the rest, `append` appends each, and `upsert` reconciles
each by key in turn, which is sound because the compile admits an upsert only where the
key is unique across every part. Every table is one part except the dimensional `journey`
grain's, one per lifecycle ([`dimensional.md`](dimensional.md) § Determinism and
ordering); the split exists so that DuckDB never plans two lifecycles' interval operators
in one query.

### The CSV writer streams

`write_csv` reads each part through `Emit.query_typed_batches` in record batches of
65,536 rows and writes each batch to the file as it is rendered: neither a part's whole
result nor the table's whole text is held. A single-read staged relation a part reads
(the date-range guard's staged part, [`date-dimension.md`](date-dimension.md)) is
dropped once the part's read ends, on a failed fetch too. A failing query, or a fetch
failing mid-part, is an `ExportRuntimeError` naming the table, from the reader's
`RunDatabaseError`.

A batch renders column by column. Five common types render in Arrow compute: a string,
an integer, a boolean (`True` / `False`), a `DATE` and a µs `TIMESTAMPTZ` in a
fixed-offset zone, the last two only where every value of the column in the batch has a
four-digit year (1000 to 9999). Every other column — any other type, a zone with
transitions, a year outside that range — renders through the Python path, value by value
in the pinned forms below. Either way the bytes are the same: the Arrow rendering is a
speed path, never a second text form. Fields stand between `,`, `\r\n` ends each row, and a
field holding `,`, `"`, `\r` or `\n` is quoted with its `"` doubled. An empty text or `BLOB`
is `""` and a NULL is nothing, so a reader can tell them apart; in a table of one column a
NULL is an empty line. `csv.writer` can write neither, so the parity test states the format
itself ([`tests/writers/test_csv_rendering_parity.py`](../../tests/writers/test_csv_rendering_parity.py)).

### Pinned text forms

DuckDB output stores every elected type as a native value — no text
form arises there. CSV values are serialized from the materialized Arrow values, in
the forms the Python path renders (§ The CSV writer streams); the reader's session-zone pin
([`reader.md`](reader.md) § The session-zone pin) arrives as value-attached
zone metadata, so the writer stays generic (type-driven — no mode, schema,
or anchor knowledge) while its serialization carries explicit, pinned
per-type text forms for the elected types
([`temporal-elections.md`](temporal-elections.md),
[`value-rendering-elections.md`](value-rendering-elections.md)), and for
the two types Python would print in a notation of its own, `BLOB` and the
nested types:

| Type | DuckDB output | CSV text form |
|---|---|---|
| `DATE` | native | `YYYY-MM-DD` |
| `TIME` | native | `HH:MM:SS.ffffff` — fixed six-digit µs field |
| `TIMESTAMPTZ` | native — the exact instant; a consumer's own session displays it in its own zone, the type's real-world behavior | `YYYY-MM-DD HH:MM:SS.ffffff±HH:MM` — the local wall clock in the anchor zone, carrying that instant's UTC offset, fixed six-digit µs field |
| `INTERVAL` | native | without days or months, as every `elapsed` column is: the signed µs delta as `[-]H:MM:SS.ffffff` — unbounded hours, fixed six-digit µs field. With days or months: DuckDB's own text (`109 days 09:52:07.299783`), since a month has no fixed number of hours. Both cast back to the value the DuckDB file holds; a very long one is wrong in both files (below) |
| `DECIMAL(p, s)` | native | the plain scale-digit decimal string — sign included, exactly `s` fraction digits (`s = 0` renders the bare integer text with no decimal point), no exponent |
| `BLOB` | native | lowercase hex, two digits per byte, no prefix: the form [`compare`](compare.md) reads. An empty one is `""` |
| a list, struct, map or fixed-size array | native | DuckDB's own text of the whole cell (`[1, 2]`, `{'a': 1}`), an instant inside it in the export's zone. It casts back to the declared type, which the manifest states. The pinned forms above do not apply inside it |

A column of a type Arrow cannot hold (`UUID`, `HUGEINT`, `BIT`, `TIME WITH TIME ZONE`, …) is
its DuckDB text. A value no Python value equals (a `TIMESTAMP_NS` between two microseconds,
`infinity`, the time 24:00:00) is its DuckDB text too. The text comes from
[`_arrow_cells.duckdb_texts`](../../src/fabulexa_forge/_arrow_cells.py), which asks DuckDB
for it: a Python `repr` of a list or of bytes is a notation no reader of a CSV can cast back.

**Limit: a length whose time part is more than 2,562,047 hours (292 years).** Arrow, which
carries every value to both writers, holds the time part of an `INTERVAL`, what stands beside
its months and days, in 64-bit nanoseconds. A larger one becomes another number, in the DuckDB file as in the CSV, without a
word: 96,000,000 hours are written as `-1357815:56:40.481480`. Days and months are kept apart
and do not count towards it, so the difference of two timestamps never meets it; a length
made from a number, such as `to_hours(3000000)`, may. Publish the number instead.

The default `TIMESTAMP` and `DOUBLE` forms are the writers' default
serialization — an unelected column carries no pinned form. The elected
types format by this pinned rule, never by an incidental `str()` of the
in-memory value — CSV parity is a commitment of the election surfaces:
every elected type serializes deterministically under both output formats.
The source event log's `changes` entries pin their in-JSON temporal text
to these same forms, plus a naive-`TIMESTAMP` form owned at that site
([`value-rendering-elections.md`](value-rendering-elections.md)
§ Event-log and after-image reach).

### The DuckDB writer's keyed creation path

The DuckDB writer has a keyed creation path: a table whose caller declares keys
(`write_duckdb`'s `keys` mapping of [`TableKeys`](../../src/fabulexa_forge/exporters/query_spec.py);
`QuerySpec.keys` through the shared dispatch) is created with explicit column DDL —
names and types transcribed from the carried result, so the writer stays
schema-ignorant — plus the declared `PRIMARY KEY` / `UNIQUE` constraints, then
loaded by insert. A table without declarations keeps the `CREATE TABLE AS` path
byte-for-byte. A constraint violation during load is a loud `ExportRuntimeError`
naming the table; a `keys` entry naming a table absent from `queries` is a
`ValueError` (a caller bug). The windowed path reads `spec.keys` on its
create-if-missing branch only — constraints created at the first window persist,
and DuckDB enforces them on every later insert. Which tables declare which keys is
the caller's decision, never the writer's ([`declared-keys.md`](declared-keys.md)).

## Invariants

1. **Determinism.** Same relation → byte-identical CSV file; identical DuckDB query
   results.
2. **Generic.** A writer holds no mode or schema knowledge; it serializes whatever
   relation it is handed. The keyed creation path preserves this: the writer
   transcribes column DDL from the relation's own carried types and consumes
   declared keys — it never decides them.

## Forward constraints

- **Some export instances open DuckDB outside the reader's settings.** The
  in-memory instance `duckdb_texts` opens per column batch for a CSV's nested cells
  ([`_arrow_cells.py`](../../src/fabulexa_forge/_arrow_cells.py)) and
  `compare`'s instances ([`compare/`](../../src/fabulexa_forge/compare/)) connect
  without the reader's thread cap, memory limit and spill directory, where the DuckDB
  writer's output file, the incremental cursor's read of it and the corrupter's
  databases open through `configured_connection` ([`reader.md`](reader.md) § DuckDB
  resources). It is unmeasured as a cost: the export real-emit measurements put the
  peak in the compile, not the write.
  Retirement trigger: these instances open through `configured_connection`.

## Boundaries

- **Parquet is not shipped.** Planned; not present.
- **CSV / DuckDB serialization.** The non-elected contract is documented with
  its first consumer in [`dimensional.md`](dimensional.md); the pinned
  text forms, those of `BLOB` and nested cells included, are owned here (§ Pinned text forms); the shared materialization
  boundary lives here regardless of consumer.

## Related

| Document | Why |
|---|---|
| [`dimensional.md`](dimensional.md) | The CSV / DuckDB writers' non-temporal serialization contract and their first consumer. |
| [`temporal-elections.md`](temporal-elections.md) | The elected temporal types whose pinned CSV text forms this doc owns. |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The `decimal` election whose `DECIMAL(p, s)` CSV text form this doc owns, and the event-log site that pins its in-JSON temporal text to these forms. |
| [`declared-keys.md`](declared-keys.md) | The `declare_keys` capability that feeds the DuckDB keyed creation path. |
| [`supplements.md`](supplements.md) | The supplement type vocabulary bounded by the pinned text forms; the source-is-output gate that reads `csv_output_paths`. |
| [`declared-types.md`](declared-types.md) | How a column's type survives the trip through Arrow. |
| [`reader.md`](reader.md) | `Emit.query_typed` and `Emit.query_typed_batches` — the writers' read paths — `configured_connection`, which the DuckDB writer opens its output through, and the session-zone pin that makes temporal serialization machine-independent. |
| [`README.md`](README.md) | Design index, package layout, staged roadmap. |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary. |
