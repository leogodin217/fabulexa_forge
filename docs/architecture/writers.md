# Writers

**Status:** Implemented. Code is the contract — see
[`writers/`](../../src/fabulexa_forge/writers/)
(`csv.py`, `duckdb.py`) and
[`tests/writers/`](../../tests/writers/). Public API: `write_csv`,
`write_duckdb`.

The output adapters. A writer takes a table's ordered parts — one `SELECT` for almost
every table — materializes each through `Emit.query_typed`, never a raw connection, and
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
- **Materialization.** Every writer runs its query through `Emit.query_typed`; none
  opens `run.duckdb` directly.
- **Planned paths, callable.** `csv_output_paths(out, table_names, window_label)`
  names every data file a CSV write lands — `<out>/<table>.csv`, or
  `<out>/<window_label>/<table>.csv` under `--next` — the writer's placement
  convention made callable, so the write step and the supplement
  source-is-output gate ([`supplements.md`](supplements.md)) read one authority.
  The DuckDB writer exposes none: its one output is `out` itself.

## Semantics

A writer materializes each part through `Emit.query_typed`, serializes the typed
Arrow result to one target, and returns the row count written, summed over the parts; a
zero-row relation still emits the file or table. Writers hold no schema or mode knowledge. The
non-temporal CSV and DuckDB serialization contracts — column typing, newline
handling, and the windowed DuckDB append path used by incremental export — are
documented with their first consumer in [`dimensional.md`](dimensional.md).

### Ordered parts

A table's rows are the concatenation of its parts' rows, in part order, and each part
carries its own total `ORDER BY`. A writer runs the parts one at a time and holds one
part's result at a time. The first part supplies the header or the table's columns;
every later one is appended. On the windowed DuckDB path `replace` writes the first part
as the whole table and appends the rest, `append` appends each, and `upsert` reconciles
each by key in turn, which is sound because the compile admits an upsert only where the
key is unique across every part. Every table is one part except the dimensional `journey`
grain's, one per lifecycle ([`dimensional.md`](dimensional.md) § Determinism and
ordering); the split exists so that DuckDB never plans two lifecycles' interval operators
in one query.

### Pinned text forms

DuckDB output stores every elected type as a native value — no text
form arises there. CSV values are serialized Python-side from the
materialized Arrow values; the reader's session-zone pin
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
| `INTERVAL` | native | the signed µs delta as `[-]H:MM:SS.ffffff` — unbounded hours, fixed six-digit µs field, no calendar components |
| `DECIMAL(p, s)` | native | the plain scale-digit decimal string — sign included, exactly `s` fraction digits (`s = 0` renders the bare integer text with no decimal point), no exponent |
| `BLOB` | native | lowercase hex, two digits per byte, no prefix: the form [`compare`](compare.md) reads |
| a list, struct, map or fixed-size array | native | DuckDB's own text of the whole cell (`[1, 2]`, `{'a': 1}`), an instant inside it in the export's zone. It casts back to the declared type, which the manifest states. The pinned forms above do not apply inside it |

A column of a type Arrow cannot hold (`UUID`, `HUGEINT`, `BIT`, `TIME WITH TIME ZONE`, …) is
its DuckDB text. A value no Python value equals (a `TIMESTAMP_NS` between two microseconds,
`infinity`, the time 24:00:00) is its DuckDB text too. The text comes from
[`_arrow_cells.duckdb_texts`](../../src/fabulexa_forge/_arrow_cells.py), which asks DuckDB
for it: a Python `repr` of a list or of bytes is a notation no reader of a CSV can cast back.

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

- **The export writers open DuckDB outside the reader's settings.** The DuckDB writer's
  output file ([`writers/duckdb.py`](../../src/fabulexa_forge/writers/duckdb.py)), the
  relation writer's in-memory instance
  ([`writers/relation.py`](../../src/fabulexa_forge/writers/relation.py)), the
  incremental cursor's output file
  ([`incremental/cursor.py`](../../src/fabulexa_forge/incremental/cursor.py)),
  the in-memory instance `duckdb_texts` opens per column batch for a CSV's nested cells
  ([`_arrow_cells.py`](../../src/fabulexa_forge/_arrow_cells.py)) and
  `compare`'s instances ([`compare/`](../../src/fabulexa_forge/compare/)) connect
  without the reader's thread cap, memory limit and spill directory, where the
  corrupter opens its databases through `connect_configured`
  ([`reader.md`](reader.md) § DuckDB resources). It is unmeasured as a cost: the
  export real-emit measurements put the peak in the compile, not the write.
  Retirement trigger: these instances open through `connect_configured`.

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
| [`reader.md`](reader.md) | `Emit.query_typed` — the one materialization path every writer uses — and the session-zone pin that makes temporal serialization machine-independent. |
| [`README.md`](README.md) | Design index, package layout, staged roadmap. |
| [`../../CLAUDE.md`](../../CLAUDE.md) | Principles, the isolation boundary, vocabulary. |
