# Written Times

**Status:** Implemented. Every date, time and length of time an author writes, in an
export, stream or corrupt config or as a command-line option, stands in one of the forms
on this page. Anything else is refused when the config or the command line is read,
before any data is opened, with its place, the text as written and the form to write.

**Source:** [`written_time.py`](../../src/fabulexa_forge/written_time.py) (the one
reader), [`config/loader.py`](../../src/fabulexa_forge/config/loader.py) (what keeps the
text as written). Tests: [`tests/test_written_time.py`](../../tests/test_written_time.py).

## The forms

| Form | Example | Meaning |
|---|---|---|
| a day | `2026-01-05` | that day; where a moment is needed, its midnight |
| a time without an offset | `2026-01-05T09:00`, `2026-01-05 09:00:30.5` | that reading of the clock in the time zone given beside it |
| a time with an offset | `2026-01-05T09:00-05:00`, `2026-01-05T09:00Z` | that instant |
| a time of day | `09:00`, `09:00:30` | the clock reading |
| a length of time | `3600000000000` | a plain number of the unit the setting names |

A month, a day, an hour, a minute and a second have two digits each. `T` or a space stands
before the time; seconds are optional, with up to six decimals. In a config quotes make no
difference to a date or a time. A length has none, and its digits are plain: no `30d`, no
`1:00:00`.

These are the forms Fabulexa's own scenarios take, so a date reads alike on both sides of the
bundle. Scenarios take lengths as `30d`; forge's settings have always named their unit
(`sim_period_ns`, `idle_cap_seconds`) and take its number.

## Which place takes which

| Place | Forms |
|---|---|
| `rebase.base_date`, `--base-date` | a day, a time without an offset |
| `rebase.timezone`, `--timezone` | the name of an IANA zone (`America/New_York`) |
| `--from`, `--to` | a day, a time without or with an offset; for data without a start date a whole number of nanoseconds |
| `date_dimension.from`, `.to` | a day |
| An inline supplement cell, by its column's type | `DATE`: a day. `TIME`: a time of day. `TIMESTAMP`: a day, a time without an offset. `TIMESTAMPTZ`: these and a time with an offset |
| `incremental.sim_period_ns`, `base.slice_at`, a corrupter's placement `width` | a whole number of nanoseconds |
| `low`, `high`, `mean`, `stddev` of `shift_sim_time`'s offset | a number of nanoseconds |
| `clock.idle_cap_seconds`, `--idle-cap`, `--tick` | a number of seconds |
| `--window` | a whole number of milliseconds |

`incremental.period` and `rebase.grain` are words from a closed list, and `speed` is a ratio.
No other setting takes a date.

**Not read here: the data's own texts.** A `date_parse` or `date_ref` `format` is the
author's statement of how a column of the data writes its dates; it stays the author's, held
to its directives alone. A supplement's CSV file is data too: its cells are read by DuckDB's
cast ([`supplements.md`](supplements.md) § The type vocabulary and the cast). A `where` value
is compared with what the column holds, so against an instant it is that column's number.

## What YAML does first

YAML turns some unquoted texts into something else before a program sees them:

| Written | YAML's value | What forge judges |
|---|---|---|
| `2026-01-05` | a date | the text: a day |
| `2021-8-10 9:05:00` | a datetime | the text, which is in no approved form |
| `2026-02-30` | an error in Python | the text: a day that does not exist |
| `12:30:00` | the number 45000 | the text: a time of day |
| `20260105` | a number | a number, which is no date |

The config loader hands on the text of the first four as an `UnquotedTime`. A setting that
takes a text or a number refuses one, and the message says to quote it if a text is meant.
A number stays YAML's: `010` is 8, and `1_000` is 1000.

## Invariants

1. **One reader.** No other code interprets a date, a time or a length an author wrote.
   Pydantic's and Python's own readings are never asked: they take a number as seconds since
   1970, a week date, or a compact spelling.
2. **The spelling is judged, not its result.** Two spellings of one moment are accepted or
   refused for how they are written.
3. **Before the data.** What the text alone decides is refused at load, or by the command
   line's parser (exit 2). What needs the data is refused once it is open: whether a zone can
   be found for a `base_date`, whether a range is in dates or in nanoseconds, and whether a
   local time comes twice or is skipped by the clocks.

## Rationale

- **Why `base_date` takes no offset.** Its zone is `rebase.timezone`'s, `--timezone`'s or the
  data's; an offset would be a second way to say it ([`anchor.md`](anchor.md) § Rationale).
  A range bound has no such setting beside it, and in the hour that comes twice an offset is
  the only way to say which one is meant.
- **Why the loader does not turn every date into text.** An unquoted date in a column of text,
  a title or a `where` would pass in silence, and nobody could tell whether the author meant
  the date or the text.
- **Why an inline cell is held to the forms and a file's is not.** The rows of a config are
  something an author writes for forge. A CSV is data that exists without it, often saved by
  another program.
- **Why a length in quotes is refused.** `"3600"` is a text; one spelling is easier to state
  than the list of texts that happen to convert.
