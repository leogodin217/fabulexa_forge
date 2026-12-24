# Typed stream values, `entity` and lengths of time: what a consumer reads

<!-- Draft. Promoted to docs/migrations/stream-values-entity-and-lengths.md in the docs commit after
the typed-values sprint archives; the pull request numbers are filled in then. -->

What loom, workshop and complex_queries read when they pin a forge with the typed-values sprint.
This note is the consumer's working view and needs nothing else. Each consumer's re-pin is its own
step; nothing here is a forge task.

**Loom's code needs no change.** Loom reads `StreamEvent.topic`, `event_sim_time` and `seq`, and
sends forge's `render_bytes` / `render_key_bytes` to Kafka unread (`forge/heads.py`,
`connectors/kafka.py:157`; "loom adds no bytes", `02-boundary.md:31`). It never reads
`StreamEvent.after`, `key_value` or `kind`, never calls `value_schema_for`, and reads no `_ns` or
history-fact `value` column itself (consult of 2026-12-23).

| If you | Read |
|---|---|
| read stream messages (JSONL, Debezium, Kafka) | § Stream values are typed |
| read the JSONL envelope | § `entity` replaces `kind` |
| keep DuckDB or Postgres targets between runs | § Re-create typed targets |
| keep recordings | § Recordings |
| write export or stream configs | § In a config |

## Stream values are typed

- A BIGINT, DOUBLE, DECIMAL or BOOLEAN after-image value is a JSON number or `true`/`false`:
  `"retiring":false`, `"price_cents":90600`, `"level":1.25`, `"cost":12.50` (a decimal keeps its
  fraction digits). A number's text is DuckDB's text of the value, the text that was in quotes.
- `record_index`, `join_index` and an integer `presentation_id` are numbers in the after-image, the
  `key` map and the Kafka key (`{"record_index":3}`); `record_id` stays a string. A reference has its
  target key's type.
- A DOUBLE `NaN` / `Infinity` / `-Infinity` is that string. `UBIGINT`, `HUGEINT`, `UHUGEINT`, and every
  non-numeric type, stay strings.
- An integer above 2^53 is a number: a JavaScript `JSON.parse` rounds it. Raw nanosecond columns pass
  2^53 after about 104 days of simulated time; elect `instant` or `duration` for them.
- Instants read `2026-01-05T08:00:00` (`T`, not a space); a `timestamptz` reads as `ts` does.
- Debezium's value schema types each after-image field (`int64`, `float64`, `boolean`, `string`; a
  decimal `float64`), where every field was an optional string.
- **On a corrupted bundle a value goes out as a number or boolean only when its text is exactly its
  type's own.** Any other text is sent as the JSON string it is: `"abc"`, `"12,345"`, `" 7"`, `"TRUE"`,
  and so is an id no key is known for under an integer key. The Debezium schema keeps the declared type,
  so such a message contradicts its own schema: a consumer that checks types rejects it. Kafka
  Connect's own `JsonConverter` does not check: it reads the string in a numeric or boolean field as
  `0`, `0.0` or `false` and rejects nothing. Watch for the notice below, or check the types in the raw
  JSON; a sink that does reject needs a dead-letter queue (`errors.tolerance: all`,
  `errors.deadletterqueue.topic.name`), or its task stops at the first one. Loom passes bytes and is
  not affected.
  Forge finishes the run and prints one `stream-value-sent-as-text` notice per stream and field with
  the count. A clean bundle never sends one. The closing `r` carries the restored cell.
- A library consumer of `fabulexa_forge.playback`: `StreamEvent.after` and `key_value` hold `int`,
  `float`, `bool`, `str`, `ExactNumber` (a decimal's digits) or `None`.

Loom's Kafka tests compare bytes with the live render (`test_kafka_rig.py:123`,
`test_answer_key_kafka.py:138`) and follow forge with no edit. Its fakes (`tests/fakes.py`) are its own.

## `entity` replaces `kind`

The JSONL line is `{seq, op, ts, entity, key, after}`; the value is unchanged (the stream's
`kind_label`, else `kind_labels`, else the kind's name). A config may rename it
(`envelope: {entity: object_type}`) or drop it (`envelope: {entity: false}`). Debezium has no such
field. Loom reads neither.

## Re-create typed targets

Loom checks an existing DuckDB or Postgres target table by column names only
(`connectors/duckdb.py:72-76`, `connectors/postgres.py:226-229`). A table created from a previous pin
keeps its old types, and a typed value is stored into it as text with no error. **Drop and re-create
every persisted target after the re-pin**, or a board reads the old types. A renamed column (an
author's `_ns` → `_days`, say) is refused at open with "exists with columns", as today.

## Recordings

A republished pack has a new sha256, so earlier recordings no longer verify against it
(`recording.py:156`). Re-record after the re-pin; the recordings hold topic, seq and time only
(`recording.py:256`), so nothing else in them changes.

Typed values in dimensional history facts (`value` in its property's type) come from a separate
pin (session typed-history) with its own note.

## In a config

- `{duration: days | hours | minutes}` publishes a nanosecond length as a whole number, in a source
  `render:` map, a stream `render:` map, or dimensional `derived: {duration: {from, unit}}`. A value
  that is not whole refuses the export (`DurationNotWhole`); on a corrupted bundle it is NULL with a
  `duration-not-whole` notice in a table, and the nanoseconds' text in a stream. Base mode does not take it. A world whose config elects it renames
  the column too (`terms_ns` → `terms_days`); a board that reads the old name is refused at open, as
  any renamed column is.
- `{bool_parse: {true: "yes", false: "no"}}` publishes a text of two values as BOOLEAN, in the same
  places (dimensional: `derived: {bool_parse: {from, texts: {true: …, false: …}}}`). Quote the texts:
  YAML reads a bare `yes` as a boolean. Any other text refuses the export (`BoolTextUnmatched`).
- A stream may name a reference pair's two fields: `rename: {supply: {id: book_id, kind: book_type}}`,
  or drop the kind field with `kind: false` where the reference can name one kind only.
