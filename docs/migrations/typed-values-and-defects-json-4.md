# Typed values and `defects.json` version 4: what a consumer reads

What loom, workshop and complex_queries read when they pin a forge with pull requests #111,
#113, #115 and #124. This note is the consumer's working view and needs nothing else. Each
consumer's re-pin is its own step; nothing here is a forge task.

**On a published clean world nothing moves.** No table, manifest, notice, stream or play
changes for this, because their columns are text, integers, floats and booleans only.

| If you | Read |
|---|---|
| read `defects.json` (an answer key, a grader) | § `defects.json` is version 4 |
| show or grade exports of a corrupted bundle | § What a corrupted export shows now |
| use the packaged nhs or security-logs corruption | § The packaged corruptions |
| load forge's DuckDB files, or the Arrow tables playback returns | § A column keeps its type |
| have a column with a time zone | § One zone |
| write corrupt, export or stream configs | § In a config |

## `defects.json` is version 4

A strict version-3 reader refuses it. Gate on `defect_manifest_version`. Every version-3 field
keeps its meaning, and so do `defect_id`, the order and `counts`.

**`contract_rules` is new.** The contract states nine rules that `validate` does not check. A
defect that breaks one or more names them, in this order; a defect that breaks none has no
such member.

| Name | The rule |
|---|---|
| `history-time-increases` | a property's `history` rows have strictly rising times |
| `history-value-changes` | two neighbouring `history` rows differ in value |
| `history-within-slice` | no `history` row is after the end of the data |
| `one-row-per-record` | a record has one row |
| `record-index-dense` | `record_index` runs 0 to n − 1 in creation order |
| `declared-value-holds` | a value meets its column's `required`, `min` and `max` |
| `membership-owner-exists` | a membership row's owner has a row |
| `engine-column-holds-type` | an engine-written column keeps its type, and is never NULL where the contract says so |
| `interval-within-holder` | a hold or a queue wait ends no later than its holder, or the holder's lifecycle run, does |

Read `impact` first, then `contract_rules`:

- `impact: ["contract-only"]` always comes with `contract_rules`.
- A defect with check codes may have `contract_rules` too.
- `impact: ["none"]` never has it.
- `interval-within-holder` was not looked for before. A defect that breaks only that rule was
  `none` and is now `contract-only`. No packaged config holds one.

**Three new classes**, for a foreign key that is almost right:

| `class` | The key was | Repaired by |
|---|---|---|
| `mistyped_reference` | typed with two characters swapped, or one struck twice | the nearest real id |
| `case_drift_reference` | written in another case | ignoring case |
| `whitespace_pad_reference` | padded with a space | trimming |

**`orphan_key` is on more defects.** It is on every defect that makes an id name no record:
as before on `dangling_reference` and `deleted_row`, now also on the three classes above, and
on a `mutate_cells` defect (`typo_value`, `sentinel_value` and so on) over a reference's
`history` value. Two defects that misspell one id the same way share one key. A history value
that names no kind of record at all (`oredr:o03`) has none.

## What a corrupted export shows now

A misspelt key shows in the key style the export uses for that kind. For a patient
`PAT_000018` with index 17:

| Key style | Shows |
|---|---|
| `record_id` | the misspelt id |
| `record_index` | a plausible number that joins nothing, such as 71 or 177. It is not `-1`: that is still a dangling reference |
| `presentation_id` | `PTA_000018`; for another type, a legal value of it that joins nothing |

Match a wrong key to its defect by the referencing row, then check `orphan_key`.

- A reference's `history` value that names no record now shows its recorded key where integer
  and business-key columns showed NULL.
- A `history` value that is no value of its column's type (`n/a` in a number) no longer stops
  an export. It is NULL in a typed column, with one `history-value-uncastable` notice per
  column on stderr, and the text itself in the event log, a stream and a history fact. A
  reader of notices meets a new code.
- A run may erase every row. The bundle passes `validate`, and every export has its tables and
  columns and no rows.

## The packaged corruptions

Counts for the emits built at composite `4a284c048`.

| World | Defects | What changed |
|---|---|---|
| nhs | 1,349 → **2,499** | the feed outage now covers all nine patient journeys in one operation: `dropped_event` 86 → 1,236, in two windows (16–18 March 2023 and 9–11 December 2024), over 178 patients. The other three operations inject what they did. By `impact`: C13 603, C6 45, `contract-only` 1,272, `none` 579. By rule: `declared-value-holds` 1,237, `one-row-per-record` 26, `record-index-dense` 26, `history-value-changes` 9 |
| security-logs | 53,025 → **57,409** | 4,384 new `case_drift_reference`: events from a collector that upper-cases host ids. They add to C17 (4,908 → 9,292) and C18 (10,578 → 14,962); every other count is as before |
| retail, ride-sharing-marketplace | 977 and 585, unchanged | `contract_rules` added |

In security-logs' exports, which key hosts by number, each upper-cased host is a number that
joins nothing, the same number every time. A lesson that told students "every bad host is
`-1`" is no longer true.

## A column keeps its type

This matters for an emit that declares types other than text, integer, float and boolean. No
published world does.

- A DuckDB export column declared `UUID`, `HUGEINT`, `BIT`, `TIME WITH TIME ZONE`, `JSON` or
  `ENUM` has that type, and the manifest names it. They were `VARCHAR`, `DECIMAL(38,0)`,
  `BLOB` or `TIME`. A CSV holds DuckDB's text.
- Streams, drips and type-2 tables accept such columns, where they were refused.
- Shaped playback (`state`, `window`) returns Arrow. A column whose type Arrow cannot hold is
  a string field with the metadata entry `duckdb_type`. Cast it to that type when you load it;
  otherwise it is text and will not equal forge's own export.
- A `corrupt` bundle keeps every declared type.
- `fabulexa-forge compare` accepts these types and compares them as text.
- A base export's `decimal` election rounds as every other mode does: `32.535` to two digits
  is 32.53, where base gave 32.54.

## One zone

A value with a time zone prints in the export's zone (the anchor's) in every mode. Streams and
tier-1 playback printed UTC; the source event log's `changes` and a history fact's `value`
printed the producer's own offset for a property that changes. The instant is the same.

| Output, for noon UTC in July and a New York anchor | Was | Is |
|---|---|---|
| a stream's `after`, tier-1 events and snapshots | `2024-07-05 12:00:00+00` | `2024-07-05 08:00:00-04` |
| the event log's `changes`, a history fact's `value` | the producer's offset | `2024-07-05 08:00:00-04` |
| tables | anchor's zone | unchanged |

With no anchor everything prints in UTC, where some outputs used the machine's own zone.
Tier-1 playback uses the anchor you pass to `open_playback`. One open emit has one zone: the
last anchor given to it.

## In a config

**Corrupt configs.**

- A thirteenth operation, `mistype_reference`: `target.columns` names reference columns,
  `mutation` is `{kind: typo}`, `{kind: case, form: …}` or `{kind: whitespace, where: …}`.
- `target.where` takes what an export's `where` takes: a value, a list, `[null]`, or
  `{not_in: [...]}`. A list is one population with one draw.
- A `where` value or a `correlated` placement's `value` that is misspelt, or that its column
  cannot hold, is refused at load with the closest declared value. It used to select nothing,
  silently. A key written with no value is refused: write `[null]`.
- `where: {value: …}` over `history` compares typed values when the entries leave one
  property. A date with time but no offset is UTC.
- A config that uses only single, correctly spelled values corrupts the same rows as before.

**Export and stream configs.**

- `where` and `value_map` work on a column of any type. An element its type cannot hold is
  refused at load.
- A history fact's `where: {value: …}` compares typed values: `05` selects 5. So does an
  `elapsed`'s `other_where` over `value`, when its entries leave one property; a value outside
  the property's declared ones is refused.
- An `elapsed` bound that is neither a time of the data nor a number, a `DATE` included, is
  refused at load, where it failed during the export.
- A stream's `where` on a column with a time zone reads an element without an offset in the
  anchor's zone. It read UTC.

**Two recipes are new:** `corrupt/mistyped-reference` and `corrupt/outage-across-series`.
