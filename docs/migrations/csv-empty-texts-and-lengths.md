# CSV tells an empty text from a missing value: what a consumer reads

For whoever reads forge's CSV exports. All modes write the new forms. DuckDB exports, READMEs
and manifests do not change, and no config has to, but for one that reads a supplement from a
CSV file with `""` in a column of numbers, dates or booleans: that file is refused now
([below](#a-supplements-own-csv-file)).

| The value | The CSV now holds | Was |
|---|---|---|
| an empty text, an empty `BLOB` | `""` | nothing |
| a missing value (NULL) | nothing, as before | nothing |
| a missing value in a table of one column | an empty line | `""` |
| a length of time (`INTERVAL`) with days or months | `109 days 09:52:07.299783`, DuckDB's text | `9:52:07.299783`: the days were lost |
| a length without them | `33:00:00.000000`, as before | the same |

An empty text inside a list or a struct stays as DuckDB writes it: `['']`.

## Reading the difference

Many readers take `""` and nothing for the same unless told otherwise:

```sql
SELECT * FROM read_csv('diagnostic_tests.csv', allow_quoted_nulls = false);
```

- DuckDB's `read_csv` gives NULL for both without `allow_quoted_nulls = false`. A query that
  read the old files that way gives the same answer over the new ones.
- Python's `csv.reader` gives `''` for both by default; in a table of one column a missing
  value is `[]`, a row without a field, so `row[0]` fails.
- In a table of one column an empty line is a row. DuckDB reads it as one; Python's
  `csv.DictReader` skips it, and so does any reader that drops blank lines.
- Cast a length with `CAST(x AS INTERVAL)`: DuckDB reads both forms.
- A length whose time part, what stands beside its days and months, is more than 2,562,047
  hours (292 years) is a wrong number, in a DuckDB export too, as it was before. A length made
  from a number, such as `to_hours(3000000)`, can reach that: publish the number. DuckDB has no
  sum of lengths; add up seconds, and divide for hours:
  `sum(date_diff('second', started_at, ended_at)) / 3600`.

## What moved

Of the example datasets only nhs: `main_specialty_code` is an empty text in 8 of the 12 rows of
`diagnostic_tests.csv` (source, base) and `dim_diagnostic_test.csv` (warehouse). A check that pins
those files' bytes sees the change. No example has a length with days or a table of one column.

`fabulexa-forge compare` now finds a CSV and a DuckDB export of the same tables equal where they
hold empty texts or `BLOB`s. It also reads a line end inside a quoted text as it is; it took
`\r\n` and `\r` for `\n`. A file from an older forge still reads as NULL there.

## A supplement's own CSV file

A config's `supplements` file is now read by the same rule:

| In the file | Is now | Was |
|---|---|---|
| nothing between the commas | a missing value | the same |
| `""` | an empty text | a missing value |
| spaces, quoted or not | those spaces | the same |
| an empty line in a file of one column | a row with a missing value | refused |

- In a column of numbers, dates or booleans `""` is refused, with the row and the column: write
  nothing for a missing value. Some programs quote every field when they save a CSV; there each
  empty cell is now an empty text.
- In a file of one column an empty line at the very end counts as a row too, since forge writes a
  last missing value that way. The line end after the last row does not. Python's `csv.writer`
  writes a lone missing value as `""`, which is an empty text now: write an empty line for it.
- In a file of several columns an empty line is refused, as before.
