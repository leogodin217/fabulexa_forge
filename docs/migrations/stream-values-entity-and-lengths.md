# Typed stream values, `entity` and lengths of time: what a consumer reads

What a consumer of a stream reads when it pins a forge with typed stream values, and what an
author can newly write in a config. This note needs nothing else. A consumer's re-pin is its own
step; nothing here is a forge task. The contracts behind it are
[`../architecture/streaming.md`](../architecture/streaming.md) § Values on the wire and
[`../architecture/value-rendering-elections.md`](../architecture/value-rendering-elections.md).

| If you | Read |
|---|---|
| read stream messages (JSONL, Debezium, Kafka) | § Values are typed, § Instants |
| read the JSONL envelope's `kind` | § `entity` replaces `kind` |
| read a stream of a corrupted bundle | § A corrupted stream |
| consume with Kafka Connect | § Kafka Connect |
| run loom, or keep DuckDB or Postgres tables between runs | § Loom |
| call `fabulexa_forge.playback` from Python | § The library |
| write export or stream configs | § In a config |

**What does not move:** `seq`, `op`, `ts`, the topics, the set and order of events, the Debezium
`source` block and `ts_ms`, source's event log, base exports, tier-1 playback, `defects.json`. A
table export of a clean or a corrupted bundle is unchanged until its config elects something new.

## Values are typed

A value is a JSON number, `true` / `false`, a string or `null`, by the type its column declares.
Every value was a string before. One event, one config, before and after:

```json
{"seq":1,"op":"c","ts":"2024-01-01T00:00:00+00:00","kind":"gadget","key":{"record_index":"0"},"after":{"record_index":"0","qty":"5","price":"1.50","due":"2024-01-05","ok":"true","big":"100000000000000000000","owner":"1001"}}
```

```json
{"seq":1,"op":"c","ts":"2024-01-01T00:00:00+00:00","entity":"gadget","key":{"record_index":0},"after":{"record_index":0,"qty":5,"price":1.50,"due":"2024-01-05","ok":true,"big":"100000000000000000000","owner":1001}}
```

- **A number has the digits that were in the quotes.** A decimal keeps its fraction digits
  (`1.50`).
- **The key moves too**, in the `key` map and in the Kafka key's bytes: `{"record_index":"0"}` is
  `{"record_index":0}`. `record_id` stays a string. `record_index`, `join_index` and an integer
  `presentation_id` are numbers, and a reference has its target key's type.
- **Still strings:** text, dates and times, `UUID`, `ENUM`, lists and structs, and the integers
  wider than 64 signed bits (`UBIGINT`, `HUGEINT`, `UHUGEINT`). A DOUBLE that is not finite is
  `"NaN"`, `"Infinity"` or `"-Infinity"`.
- **An integer above 2^53 is a number**, and JavaScript's `JSON.parse` rounds it. A raw
  nanosecond column passes 2^53 after about 104 days of simulated time; elect `instant` or
  `duration` for it.

The Debezium value schema types each field to match, `int8` to `int64`, `float32` / `float64`,
`boolean` or `string`; a decimal is a `float64`. The `after` struct of one stream, before and after:

```json
{"field":"after","type":"struct","fields":[{"field":"record_id","type":"string","optional":true},{"field":"currency","type":"string","optional":true},{"field":"terms","type":"string","optional":true},{"field":"amount","type":"string","optional":true}],"optional":true,"name":"billing.invoice.Value"}
```

```json
{"field":"after","type":"struct","fields":[{"field":"record_id","type":"string","optional":true},{"field":"currency","type":"string","optional":true},{"field":"terms","type":"int64","optional":true},{"field":"amount","type":"int64","optional":true}],"optional":true,"name":"billing.invoice.Value"}
```

**What to change:**

- Compare with a number or a boolean, not a text: `after.ok = true`, not `after.ok = 'true'`.
  Casts of the text (`CAST(after.qty AS BIGINT)`) keep working in DuckDB.
- Start a log-compacted topic afresh. A record's old key and its new one are different bytes when
  its key is a number, so compaction would keep both.
- Register the new value schema. A field that goes from `string` to `int64` is not a compatible
  change in a schema registry.

## Instants

An instant in the after-image reads as `ts` does, with a `T` where it had a space. The value is
the same. One event, before and after:

```json
{"seq":1,"op":"c","ts":"2024-01-02T00:00:00+00:00","kind":"invoice","key":{"record_id":"i001"},"after":{"record_id":"i001","raised_at":"2024-01-02 00:00:00","currency":"USD","issued_on":"2024-01-02","terms_ns":"1209600000000000","due_on":"2024-01-16 00:00:00","amount":"12000"}}
```

```json
{"seq":1,"op":"c","ts":"2024-01-02T00:00:00+00:00","entity":"invoice","key":{"record_id":"i001"},"after":{"record_id":"i001","raised_at":"2024-01-02T00:00:00","currency":"USD","issued_on":"2024-01-02","terms_ns":1209600000000000,"due_on":"2024-01-16T00:00:00","amount":12000}}
```

A `timestamptz` carries its offset as `ts` does (`2024-01-02T00:00:00+00:00`). CSV files keep the
space.

**What to change:** a format string that spells the space (`%Y-%m-%d %H:%M:%S`), and a comparison of a
stream's text with a CSV cell's: cast both to a timestamp. A cast to `TIMESTAMP` reads either form.

## `entity` replaces `kind`

The JSONL line is `{seq, op, ts, entity, key, after}`. The value is what `kind` held: the stream's
`kind_label`, else its entry in `kind_labels`, else the kind's name. Debezium has no such field.

**What to change:** read `entity`. To keep the old name, or have none, say so in the stream config:

```yaml
envelope: {entity: kind}      # the old name
envelope: {entity: false}     # no such field
```

A reference's `<p>_kind` field is not this one and keeps its name.

## A corrupted stream

On a bundle `corrupt` wrote, a field is a number, a boolean or an instant only where the value's text is
exactly the text its type writes. Any other goes out as the text it is, a JSON string. One event of
a bundle whose `history` holds `twelve` for a BIGINT, before and after:

```json
{"seq":5,"op":"u","ts":"2024-01-11T00:00:00+00:00","kind":"gadget","key":{"record_id":"g0"},"after":{"record_id":"g0","qty":"twelve","price":"1.75","ok":"false"}}
```

```json
{"seq":5,"op":"u","ts":"2024-01-11T00:00:00+00:00","entity":"gadget","key":{"record_id":"g0"},"after":{"record_id":"g0","qty":"twelve","price":1.75,"ok":false}}
```

- `"twelve"`, `"12,345"`, `" 16"` and `"TRUE"` all go out as strings. So does an id whose key is
  not known, where the reference is a number.
- With `decimal`, `instant` or `duration` on the field, `" 16"` is read as 16 and rendered like any
  other number. The text goes out only when it is no number at all (`twelve`), or when the result
  cannot be published: a value too big for the decimal, `nan`, or a length that is not whole units.
- The Debezium schema keeps the declared type (`int64` here), so such a message contradicts its own
  schema. A consumer that checks types rejects it. One that does not check stores a wrong value,
  and Kafka Connect's own converter is one of those (§ Kafka Connect).
- Forge finishes the run, exits 0 and prints, before the first event, one
  `stream-value-sent-as-text` notice per stream and field with the count of events.
- A clean bundle never sends one.

**What to change:** decide what your consumer does with a string in a number's field, and test it on
a corrupted bundle. In DuckDB, `read_json` takes a column's type from the first rows it samples, so a
bad value far into a long file fails the read. Read the after-image as JSON and cast it yourself:

```sql
SELECT seq, TRY_CAST(after ->> 'qty' AS BIGINT) AS qty
FROM read_json('gadget.jsonl', columns = {seq: 'BIGINT', after: 'JSON'});
```

`TRY_CAST` reads `" 16"` as 16. To find every value that is not a number, look at the JSON type:
`json_type(after, '$.qty') = 'VARCHAR'`.

## Kafka Connect

**Connect's own `JsonConverter` does not reject a string in a typed field.** With
`schemas.enable=true` it reads the string in an `int64`, `float64` or `boolean` field as `0`, `0.0`
or `false`, with no error, and the table holds a value that looks right. (Read in the converter's
source, Kafka 3.9 and 4.1; not run against a broker.) It does the same to `"NaN"` and `"Infinity"`,
which a clean bundle can send.

**What to do:**

- Watch forge's output for `stream-value-sent-as-text`. It names each stream and field that carries
  such a value, with the count of events. It does not count `"NaN"` and `"Infinity"` that a
  DOUBLE holds.
- Or check the types yourself, in the raw JSON before the converter. For a sink that takes records
  without a schema, set `debezium.schemas_enable: false` in the stream config and
  `schemas.enable=false` in the converter: a string then stays a string.
- If your converter or sink does reject such a record, give the sink a dead-letter queue. Without
  one its task stops at the first bad record:

```properties
errors.tolerance=all
errors.deadletterqueue.topic.name=<a topic of your choice>
```

A record that a converter or a transform fails on then goes to that topic and the task goes on. A
failure inside the sink itself goes there only if that connector reports it.

## Loom

**Loom's code needs no change for the messages.** It hands forge's `render_bytes` and
`render_key_bytes` to Kafka unread, and reads neither the after-image nor the envelope's name.

- **Drop and re-create every persisted DuckDB or Postgres target after the re-pin.** Loom checks an
  existing target table by its column names only. A table an earlier pin made keeps its old column
  types, and a typed value is stored in it as text with no error. A renamed column is refused at
  open, as before.
- **Re-record.** A republished pack has a new sha256, and a recording made on the old one does not
  verify against it. A recording holds topic, `seq` and time only, so nothing else in it changes.
- **Boards that read a stream's fields** follow § Values are typed and § `entity` replaces `kind`.

## The library

`StreamEvent.after` and `StreamEvent.key_value` hold `int`, `float`, `bool`, `str`, `None` or an
`ExactNumber`, a decimal's digits in its `text`. They held `str` or `None`. A value a corrupted
bundle's field cannot carry is a `str`. `value_schema_for` gives the typed schema. `StreamEvent.kind`
keeps its name.

## In a config

Nothing that worked before changes meaning. New:

| Write | Gives | Where |
|---|---|---|
| `{duration: days}`, or `hours`, `minutes` | a length of time in nanoseconds as a whole number | source `render:`, stream `render:`; in dimensional `derived: {duration: {from: <column>, unit: days}}` |
| `{bool_parse: {true: "yes", false: "no"}}` | a text of two values as BOOLEAN | the same; in dimensional `derived: {bool_parse: {from: <column>, texts: {true: "yes", false: "no"}}}` |
| `envelope: {entity: <name>}`, or `false` | the JSONL envelope field renamed, or dropped | a stream config's top level |
| `rename: {supply: {id: book_id, kind: book_type}}` | a reference's two fields named apart | a stream's `rename:` |
| `rename: {supply: {id: book_id, kind: false}}` | the id without its kind field | the same, where the reference can name one kind only |

- **Quote the two texts.** YAML reads a bare `yes` as a boolean, and forge refuses it.
- **Forge refuses a clean bundle it cannot publish exactly**: a length that is not whole units
  (`DurationNotWhole`), a text that is neither of the two (`BoolTextUnmatched`). On a corrupted
  bundle such a value is NULL in a table, with a `duration-not-whole` or `bool-text-unmatched`
  notice, and its own text in a stream or the event log.
- **`decimal` on a corrupted bundle's stream no longer stops the run.** A value the decimal cannot
  hold (`nan`, `inf`, too many digits) goes out as its text and is counted. A table and the event
  log still refuse it.
- **`json_keys` and `date_parse` on a reference property are refused when the config is planned**, in
  a source table, and `json_keys` in a stream too. Such a config failed before as well, but only once
  the export ran. Remove the entry: a reference's cells are keys.
- **Rename the column with the unit.** `duration` keeps the column's name, so `terms_ns` would hold
  days. A board that reads the old name must follow. The same event as in § Instants, under
  `render: {terms: {duration: days}}` and `rename: {terms: terms_days}`:

```json
{"seq":1,"op":"c","ts":"2024-01-02T00:00:00+00:00","entity":"invoice","key":{"record_id":"i001"},"after":{"record_id":"i001","raised_at":"2024-01-02T00:00:00","currency":"USD","issued_on":"2024-01-02","terms_days":14,"due_on":"2024-01-16T00:00:00","amount":12000}}
```

- **Base mode takes neither election.** It refuses both at load.
- **A warehouse over a corrupted bundle** whose run dropped a property's column can now elect
  `decimal`, `date_parse`, `json_keys`, `duration` or `bool_parse` over that property's history fact.
  The values come from `history`. One the election cannot read, or that does not fit the decimal, is
  NULL with a `history-value-uncastable` notice. A length that is not whole units and a text that is
  neither of the two are NULL with the notices above, which end `The bundle's history holds the
  nanoseconds` (or `the text`) there.
