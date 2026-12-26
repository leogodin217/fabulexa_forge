# Date Formats

Every date in an export has a named format. The base layer holds a moment as whole
nanoseconds from the start of the data (sim time 0); an export says what a reader gets in
its place: a timestamp, a date, epoch time, or that count itself. Where the emit marks a
column as a moment, an export that ships it without a format is refused before anything is
written.

**Source:** the formats and their one renderer in
[`anchor.py`](../../src/fabulexa_forge/anchor.py) (`TemporalRender`,
`anchor_temporal_expr`); the refusal in
[`exporters/instant_formats.py`](../../src/fabulexa_forge/exporters/instant_formats.py).
What the older four formats mean, and where each mode takes one, is
[`temporal-elections.md`](temporal-elections.md)'s.

## The formats

| Format | What a reader gets | Type | Needs a start date |
|---|---|---|---|
| `timestamp` | the wall clock in the export's time zone | `TIMESTAMP` | yes |
| `date` | its day | `DATE` | yes |
| `time` | its time of day | `TIME` | yes |
| `timestamptz` | the moment, with its zone | `TIMESTAMP WITH TIME ZONE` | yes |
| `epoch_seconds` | whole seconds since 1970-01-01 00:00 UTC | `BIGINT` | yes |
| `epoch_milliseconds` | whole milliseconds since then | `BIGINT` | yes |
| `epoch_microseconds` | whole microseconds since then | `BIGINT` | yes |
| `nanoseconds_from_start` | nanoseconds from the start of the data, as the base layer holds them | `BIGINT` | no |

One set of names holds wherever an instant is rendered: a payload's `{instant: …}`, the
bare form on a structural time, `as:` on a warehouse's `derived: timestamp` and
`scd_window`, `as:` on a `lookup`, and a stream's `created_sim_time`. A `date_ref` is a day
by definition and takes none.

An invoice due on 2024-01-23 00:00:00 UTC, in data that starts on 2024-01-01:

| `timestamp` | `epoch_seconds` | `epoch_milliseconds` | `nanoseconds_from_start` |
|---|---|---|---|
| `2024-01-23 00:00:00` | `1705968000` | `1705968000000` | `1900800000000000` |

### Epoch time

- **It has no time zone.** `rebase.timezone` alone moves no epoch value; `rebase.base_date`
  moves all of them.
- **It is rounded down to its unit, and the README says so.** 07:59:59.9 is the second
  07:59:59. Before 1970 the number is negative and still rounded down: half a second before
  1970 is `-1`. The nanoseconds are rounded, not the wall clock, so a table, the event log
  and a stream give one number.
- **`rebase.grain` cuts it as it cuts every other format.**
- **On a stream it is a JSON integer** (Debezium value schema: `int64`); in the event log's
  `changes` it is the number's text, as every value there is.

### The raw count

`nanoseconds_from_start` is no epoch time: it counts from the day the data begins, not from
1970. It is the base layer's own number, untouched by `rebase` and `grain`, and the one
format that data without a start date can take.

## The rule

A column the sidecar marks `time: instant`, of type BIGINT, that an export ships with
nothing electing how, is refused (`InstantFormatMissing`):

| Where | Refused | The line it names |
|---|---|---|
| a source table | a marked `prop__<p>` or `elem__<f>` with no `render` entry | `add prop__due_on: {instant: epoch_seconds} to the render of table 'invoices'` |
| the event log | a marked property a source audits, rendered neither by the source nor by a table | the same, on the tables that publish it, else `add due_on: … to the render of events source #1 (kind 'invoice')` |
| a warehouse column | `from`, `correlation` or `lookup` of a marked property; a history grain's `value` of one; a membership's marked field | `write derived: {timestamp: {source: prop__due_on}} in place of from: prop__due_on`; for a lookup, `add as: timestamp to its lookup` |
| a stream | a marked property or field with no `render` entry | `add due_on: {instant: timestamp} to the render of stream 'invoices'` |
| base | a marked column the config itself renames or describes, with no `render` entry | `add prop__due_on: {instant: timestamp} to the render of records__invoice under base.render` |

- **When:** as the config is checked against the data, before a row is read or written, and
  at the opening of a playback head.
- **All at once:** one refusal lists every such column of the config, each with its line, and
  comes before the config's other business rules. Where a property has a format in another
  table or in the log's source, the line names that one: a log takes one rendering per property. An election that is no
  date format (`duration`) is to be repeated as it stands.
- **`derived: {timestamp: {source: …}}` names its format:** `timestamp` is in the key, and
  `as` replaces it.
- **A missing start date** is refused only where a named format needs one. The refusal names
  `rebase:`; where a marked column's `derived: timestamp` would fall back to the raw integer,
  it names `nanoseconds_from_start` too.
- **Data without marks:** nothing is refused that was not. A column with `unit: ns` and no
  `time` may hold a length, so nothing asks its format. The notice
  `instant-written-as-nanoseconds` stays for the one date such data declares, an audited
  `prop__entered__<L>` (`engine_written: lifecycle_entered`).
- **A marked column a corrupt run retyped** has no format to take, so none is asked for.

**Base ships the raw layer**, so a bare base export names no column and stays as it is; its
README says what the numbers are. A base config that renames or describes a marked date has
chosen that column, and says how it reads.

## What `init` proposes

| Mode | A marked date | A table's own times, and the log's | Without a start date |
|---|---|---|---|
| source | `{instant: epoch_seconds}` | `created_sim_time: epoch_seconds` and its like; `event_sim_time: epoch_seconds` on the log | the same: a source export needs `rebase` in any case |
| dimensional | `derived: {timestamp: {source: …}}` | no format named: `timestamp` | the same with `as: nanoseconds_from_start` |
| streaming | `{instant: timestamp}` | none proposed | `{instant: nanoseconds_from_start}` |

A comment names the other formats: beside each date, or, in source, once above the tables,
where it also says that epoch time is a starting point. A source proposal gives every date
one format, on data without marks too, and in the junctions it offers commented. An unedited
proposal exports.

**What a config leaves out does not change:** a table's own time without a `render` entry is
a `timestamp`, and a config that names none exports as it did.

## What a reader is told

| Column | README | Manifest |
|---|---|---|
| an epoch format | `[a moment, in whole seconds since 1970-01-01 00:00 UTC, rounded down]` | `"unit": "seconds"`, `"time": "instant"`, `"since": "1970-01-01T00:00:00Z"` |
| `nanoseconds_from_start` | `[a moment, in nanoseconds from the start of the data]` | `"unit": "ns"`, `"time": "instant"` |
| any other format | nothing: the value is a date | `"unit": null` |

Inside an event log's `changes` no column carries a date, so the README's paragraph on the log
lists each one elected as a whole number: `due_on` of `invoice` counts whole seconds since
1970-01-01 00:00 UTC, rounded down.

## Decisions

1. **Three epoch units, spelled out.** Seconds is what "epoch time" means where no unit is
   named; milliseconds is JavaScript's and Java's; microseconds is what Debezium sends for a
   Postgres timestamp and what BigQuery and Spark count in. *Lost:* `epoch` with a `unit`
   beside it, two keys for one choice, one of which can be forgotten; `epoch_ms`, since
   forge writes its units out (`duration: minutes`); `epoch_nanoseconds`, which nobody asked
   for, is past what JavaScript reads exactly, and would stand one word from the raw count.
2. **Rounded down, not exact or refused.** `duration` refuses 25 hours under `days` because
   the unit is a claim about the data that a wrong value disproves. An epoch unit claims
   nothing of the data: moments fall anywhere, so refusing would close `epoch_seconds` to
   nearly every real column. A learner turns the number back into a time, and gets the second
   the event fell in, as a `timestamp` under `grain: second` shows. *Lost:* a refusal, and
   rounding to the nearest, which can put an event after the one that followed it.
3. **`nanoseconds_from_start`.** The name says both things a reader must know, and "epoch"
   and "unix" are not in it. *Lost:* `nanoseconds`, which reads as epoch nanoseconds;
   `raw`, which says nothing to whoever reads the config; `sim_time`, our word and not the
   author's.
4. **One vocabulary everywhere**, structural times included. *Lost:* a payload set and a
   structural set, a difference an author would have to learn and that protects nothing.
5. **The rule reads the mark alone.** *Lost:* asking for every `unit: ns` column, which would
   tell an author to read a length as a date and would refuse exports of older data.
6. **Any rendering counts as the author's choice.** A marked date under `duration: days`
   is the number of days from the start, and stays possible. What is refused is silence.
7. **Base: named means chosen.** *Lost:* asking for every marked date, which turns the empty
   base config into a list of 47 columns for the coffee supplier; asking for none, which
   lets a config rename a column `due_on` and fill it with `1900800000000000`.
8. **`epoch_seconds` for source.** `to_timestamp`, `from_unixtime` and `datetime.fromtimestamp`
   read a bare number as seconds; milliseconds in them is a date in the year 55000. *Lost:*
   milliseconds, right for one family of applications and silently wrong elsewhere. It is what
   `init` starts from, not what forge recommends: the dataset's author decides by the domain
   (the `export-config` skill, § Per mode, Source).
9. **The three warehouse columns take a format now** instead of being told to leave: a
   looked-up date (`lookup: {…, as: date}`), a history grain's `value` and a membership's
   field (`derived: {timestamp: {source: value}}`). Under the rule a column without a way to
   name a format could no longer ship at all, not even raw, which an author can do today.
   *Lost:* a refusal that says to leave the column out.
10. **A start date the data lacks is not guessed.** `init` proposes the raw count there, so
    that the proposal exports and its comment says what `rebase` would add.
11. **One format for every date of a source proposal** (owner, 2026-12-26), a starting point the
    author decides on. *Lost:* a format for marked dates alone, which showed `created_at` as a
    timestamp beside `due_on` as epoch time, a mix nobody chose; changing what a missing entry
    means, which would move every published source export.

## Related

| Document | Why |
|---|---|
| [`temporal-elections.md`](temporal-elections.md) | The four older formats, zones, DST, the grain, where each mode takes one |
| [`value-rendering-elections.md`](value-rendering-elections.md) | The `instant` election beside the other elections |
| [`notices.md`](notices.md) | What stays of `instant-written-as-nanoseconds` |
| [`companion-artifacts.md`](companion-artifacts.md) | The README and the manifest |
