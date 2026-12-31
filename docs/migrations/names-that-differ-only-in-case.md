# Names that differ only in upper and lower case

For whoever writes export configs. A config in which two tables of an export, or two columns
of a table, have names such as `dim_customer` and `DIM_customer` is refused now, before
anything is written; so is one of forge's own names in another case
([below](#where-it-holds)). Give the table or column another name. Every other config exports
what it did, and no published example or recipe is refused.

## Why

DuckDB takes the two for one name; two CSV files or columns can stand side by side. So the
same config worked in one format and not in the other:

| The pair | The CSV export gave | The DuckDB export gave |
|---|---|---|
| two tables | two files, or one on Windows and macOS, where a table was lost | an error in the middle: `Table with name "DIM_customer" already exists!` |
| two columns, `valid_to` and `VALID_TO` | both, as written | `valid_to` and `VALID_TO_1` |

## Where it holds

| Export | Names that may not be alike |
|---|---|
| warehouse (`dimensional`) | declared tables, supplements, query tables and, with `date_dimension`, `dim_date`; the columns of a declared table; the columns of a supplement |
| `source` | tables and the event log; the columns of a table, after `rename` |
| `base` | tables and the columns of a table, after `rename` |

The names forge keeps for itself, `_export_meta`, `_export_windows` and the column
`last_mutation_sim_time`, are refused in any case too, `_EXPORT_META` as well.

Only the letters A to Z count, as in DuckDB: `ü` and `Ü` are two names, and a source export
with two such tables goes through. No other export can have such table names. Where the file
system does not tell the two apart, as on Windows and macOS, `ü.csv` and `Ü.csv` are one file
and a table is lost: give one of them another name there.

Streams are as they were: topics may differ only in case, since Kafka tells them apart, and so
may the keys inside a stream's or the event log's JSON.

## What to change

The message names both, for example:

```
source.tables contains duplicate table names: 'customers', 'CUSTOMERS'; to DuckDB, upper and lower case are the same
```

Rename one: in a warehouse or a source table by its `name`, a source column under `rename`, a
base table or column under `base.rename`. Whoever read the CSV files changes the file or column
name there too; whoever read `VALID_TO_1` from a DuckDB file reads the new name.
