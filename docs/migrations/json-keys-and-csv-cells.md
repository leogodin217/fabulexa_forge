# JSON keys and CSV cells: what a consumer reads

What complex_queries, loom and workshop read when they pin a forge with the `json_keys`
election (forge main from pull request #119). This note is the consumer's working view and
needs nothing else. Each consumer's re-pin is its own step; nothing here is a forge task.

| If you | Read |
|---|---|
| use the security-logs source database or live feed | § security-logs has `details` again |
| read CSV exports that hold a list, struct, map or BLOB column | § CSV cells |
| resume a dimensional drip | § A dimensional drip may have to start again |
| write export or stream configs | § In a config |
| compare manifests byte for byte | § The manifest |

## security-logs has `details` again

`security_events` in the source database (`source.yaml`) and in the live feed
(`stream.yaml`) has one more column, `details`: JSON text that holds one key,
`bytes_transferred`, a whole number.

| Rows | `details` |
|---|---|
| the 98,290 `session_opened` events | `{"bytes_transferred":1743854}` |
| the other 340,209 | `{}` |

```sql
SELECT CAST(details ->> 'bytes_transferred' AS BIGINT) AS bytes
FROM security_events
WHERE event_type = 'session_opened';
```

- No row count, event count or `seq` changed, and no other table did. A check that pins the
  column list of `security_events`, or the key set of its stream payload, sees one more.
- The data's payload holds another key. It names the attack, so it is left out, and the
  README does not say so. Do not mention it to students. The warehouse
  (`dimensional.yaml`) is the labelled tier and keeps `details` whole, as before.
- The handout has one new question, on transfer volume.

## CSV cells

A cell of two kinds of column used to be in Python's notation and is now in one a reader
can cast back. DuckDB exports do not change. No published world has such a column today, so
this matters only to an export of your own.

| Column type | The cell holds | Was |
|---|---|---|
| a list, struct, map or array | DuckDB's text, any instant inside it in the export's time zone: `[1, 2]`, `{'a': 1}`. Cast it to the type the manifest states | Python's text |
| `BLOB` | lowercase hex, no prefix: `00ff`. Read it with `from_hex` | `b'\x00\xff'` |

In a CSV an empty BLOB, an empty text and a NULL are all an empty field. `fabulexa-forge
compare` therefore reports a difference between a CSV and a DuckDB export of a table that
holds an empty one. Compare the DuckDB export where that matters.

## A dimensional drip may have to start again

A `--next` sequence of a dimensional config that has any `derived` column, started before
this change, stops at its next window with `IncrementalFingerprintMismatch`. The config did
not change: the form forge stores it in did. Start the sequence again in an empty target. Source
and base sequences go on.

## In a config

- `json_keys: {keep: [...], round: {...}}` goes in a source or base table's `render`, in a
  stream's `render`, or under `derived` with a `from` in a dimensional column. `keep` lists
  the keys to publish; `round` gives a number of fraction digits per key; either may stand
  alone.
- `json_precision` is gone and is refused as an unknown key. `json_precision: {x: 2}` is
  `json_keys: {round: {x: 2}}`.
- Under `keep`, a change to a left-out key makes no row in the change log, no update in a
  stream and no version in a type-2 dimension. `updated_at` still moves.
- A key no value has prints one notice on stderr, `json-key-unseen`. The run goes on.

## The manifest

- The embedded `config` of a dimensional export shows `"json_keys": null` in each `derived`
  block where it showed `"json_precision": null`. `manifest_format_version` is unchanged.
- A column published by key is described by its keys, has no `unit` and no `enum_options`.
