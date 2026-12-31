# Query Tables

**Status:** built, and mended on 2026-12-31. Page: "A
warehouse table made by a query over the finished tables" (2026-12-30). What the mend rests on, with
the evidence: the findings "Query tables evaluated: sound architecture, two hidden dependencies to
mend before landing" and "Two declared warehouse tables may differ only in upper and lower case".

A **query table** is a table of a warehouse export whose rows are the answer to an author's
SQL query over the finished tables of the same export.

## The problem

The retail warehouse holds 128,865 customer actions and no table of visits. Whoever wants the
share of visits that bought must first build one. Forge cannot ship it: every declared table
draws its rows from one grain of the bundle and none may count or sum. A teacher who asks for
such a table has no model answer that forge has checked.

## What an author writes

```yaml
query_tables:
  - name: fact_session
    description: "One row per visit to the shop."
    key: [session_key]
    references:
      customer_id: dim_customer.customer_id
    descriptions:
      started_at: "The visit's first action."
    query: |
      SELECT session_key,
             min(customer_id) AS customer_id,
             min(occurred_at) AS started_at,
             count(*) FILTER (WHERE action_type = 'product_view') AS product_views,
             count(*) FILTER (WHERE action_type = 'purchase')     AS lines_bought
      FROM fact_customer_action
      GROUP BY session_key
```

- `query_tables` stands at the top level beside `supplements` and `date_dimension`, in
  `mode: dimensional` only.
- `name`, `key` and `query` are required; `description`, `descriptions` (by column) and
  `references` (column: `table.column`) are optional.
- A query reads by name any finished table: declared tables, `dim_date`, supplements, other
  query tables. The order in the config is free.
- The language is DuckDB's `SELECT`.

## What a learner gets

- One more table, in every file format the warehouse export has, after the supplements and in
  config order. Its rows stand in the order the query asks for; a query that ends without an
  `ORDER BY` is ordered by its key.
- In the README: its own label, the author's description, a line naming the tables it is made
  from and saying that the query is in the manifest, and its columns with types,
  descriptions and links. In a range the line adds that the query read the whole tables, not
  only the period's rows; in a CSV export, how to read `""` as an empty text (below).
- In the manifest: the same, with the query as written and the tables it reads.
- The key stands where a declared table's does, in the config that the manifest embeds. The
  DuckDB file gets no `PRIMARY KEY` from it: a repeated key on a corrupted bundle has to be
  written.
- The query from the config, run on the published tables, gives the published table. Three
  limits, which the author documentation names:
  - The last digits of a sum or average of `DOUBLE` values depend on the order of adding, so
    they can differ in the learner's session (retail: `6.466809939215131` in the table,
    `6.4668099392152065` by hand). `compare` is exact and calls that a difference. An author
    avoids it with `round(…)` or a cast to `DECIMAL` in the query; the recipe says so.
  - A range, or one folder of a CSV drip, holds only the period's rows of some tables. The
    same query over them gives less (retail, one day: 504 visits for 30,045).
  - Months and days of a `TIMESTAMPTZ` follow the reader's time zone. Warehouse times are plain
    `TIMESTAMP` unless the author elects otherwise; no example does.

## Which exports offer it

| | DuckDB | CSV |
|---|---|---|
| Full export | yes | yes |
| Daily portions (`--next`) | yes, the table replaced each time | yes, the whole table in each folder |
| A range (`--from` / `--to`) | yes, as the table stood at the range's end | the same |
| Playback, `state` and `window` | yes (no file format) | |

The page allowed less if views were the better way. They are not (decision 1), so its first
wording, "in every file format of the warehouse export", stands.

## How it works

1. **At load** forge parses each query and learns which tables it reads. From that come the
   order, and every refusal that the text alone can show. What the columns show comes at
   compile, before anything is built; on a corrupted bundle that settles which query tables
   there are.
2. **At compile** the tables that a query reads or links to are built once, as temporary tables on the
   bundle's connection, each as it stands *whole* at the moment exported. What is written of
   such a table, whole or as a day's changes, is taken from the same temporary table.
   In every export, portion, range and ask, a table is held to the calendar whole if a query
   reads both it and `dim_date`, each directly or by way of other query tables, since a join
   would drop a row outside the calendar's range without a word; any other table is held to it
   as it is delivered.
3. **Each query runs once**, in order, on one thread. The published names exist for that query
   alone, as a `WITH` in front of it; on the connection the stored tables keep forge's own
   staged names, so a warehouse table called `history` never hides the bundle's. Its answer is a temporary table too, which later queries and the writer read.
   While DuckDB describes or runs the author's text, the bundle is out of its reach (below).
4. **The key and the links are checked** on that answer.
5. Only then is the first file or table of the export written. To the writers, the README, the manifest
   and playback, a query table is a compiled table like any other, delivered as `snapshot`.

### Where it lives

Two modules own the idea. One reads a query's text and orders the queries; the config calls it
at load and may not import from `exporters`, so it stands beside `predicate_values.py`. The
other, beside the calendar and the supplements, evaluates and checks. It knows compiled tables
by name and nothing of grains, windows or tapes. The dimensional compile learns one new thing: to hand out, for the tables asked for,
the whole state at the horizon beside what it delivers. Staging learns that a relation may
be an author's query, built under a setting of its own. Writers learn nothing of queries.

### What the author's text can reach

Forge's reading of the text decides which tables a query may read, and it copies DuckDB's rules
for what a name means. DuckDB changed those rules in 1.4. So a second barrier stands behind it that
knows none of them.

- **The search path.** While an author's text is described or run, and only then, the
  connection's search path is `temp`. A bundle's table named in it, plainly or as `main.history`, is then
  one that does not exist, where else it would answer with raw rows. The path is put back however the
  statement ends, as the number of threads is, each of the two by itself: an interrupt while one is put
  back must not leave the other. One that hits the putting back itself is why that is tried twice.
- **It belongs to the same mark as the one thread.** Only the answer to an author's query is built on
  one thread, so the staged relation has one mark, `author_query`, and it means both. The reader
  describes an author's text under the same setting (`Emit.probe_author_query`).
- **What a query reads is built before the path is set.** Those tables come from the bundle. The
  staging store builds what a relation reads first, each relation by itself, so nothing has to be put
  in order for it. Tried inside forge, playback, portions and a corrupted bundle included.
- **No extensions.** The connections that read the bundle, run an author's query or cast to a type
  that a config or a sidecar names neither install nor load a DuckDB extension by themselves. `compare`
  and a few helpers keep DuckDB's defaults, since none of them runs an author's query: those that parse
  a query's text, list DuckDB's functions, write cells as text, try the memory limit, or look into an
  output file.
  By DuckDB's default `'10.0.0.1'::INET` downloads program code into the author's home folder, and
  the export then depends on the computer. With both settings off a query that needs an extension is refused before
  any query runs, whatever the home folder holds. What DuckDB's Python package has built in (JSON,
  time zones) goes on working.

The text check stays: it gives the good messages, the order of the queries, and the refusals of clock
and chance. It alone keeps out a name with the database in front (`run.main.history`) and
DuckDB's own lists (`duckdb_tables()`), which the path does not reach (tried).

### What planning reads

Planning gets **each table's columns**, not its SQL. Each table that a query reads or links to is
described before it is stored, and in a portion or an ask its SQL reads temporary tables of the
moment. So whoever has the compiled table describes it, and registers what the table reads
(`QuerySpec.staged`) immediately before, as every other place that runs a compiled table's SQL does:
the check depends on no number of moments that staging still holds. `WholeTables` keeps the
compiled table as it was before it was stored for this. When a playback is opened, the tables' SQL
reads the bundle itself and there is nothing to register.

`WholeTables` stays an object that the compile fills on the way; that is a finding of its own, for
the next feature on this path.

### How long what is stored lives

What is stored lives as long as the horizon it was built for: until the end of a full export or
a window, and in playback until that horizon is evicted, as the truncated tape's relations do
today. Nothing accumulates over asks, supplements and the calendar included.

## Daily portions and playback

Today a day's changes are the state after minus the state before, reconciled by key. **For a
query this does not hold.** The difference holds new and changed rows; a row that is gone is
in neither, so nothing deletes it. Tried on retail over 35 monthly portions, applying the
difference by key to four query tables:

| Query | Rows that left on the way | Right at the end | By difference and key |
|---|---|---|---|
| visits | 0 | 32,184 | 32,184 |
| visits per month, with the change | 0 | 34 | 34 |
| views per category | 0 | 6 | 6 |
| carts left open in the last 7 days | 5,105 | 272 | 5,377, of them 5,105 stale |

Whether rows can leave cannot be read off a query in general (`HAVING`, a top 10, "the last 7
days", an outer join that finds its partner). Forge already has the answer for tables whose
rows can leave: the delivery class `snapshot`, state after, whole. Every query table has it, so
no property of the query has to be proved. It is right by construction: the inputs are right at
the horizon (`incremental.md`, horizon honesty), and the table is the query over them.

Shown with a prototype on retail:

- After 35 portions, seven tables, all four query tables among them, equal the full export
  under `compare`, `DOUBLE` averages included.
- At four moments on the way, each of the four query tables equals its query run by hand over
  the tables that playback gives for that moment: 16 of 16, no difference (`DOUBLE` to nine
  decimals).
- Daily portions of the ride-sharing marketplace (31), clean and corrupted: after portions 7,
  14, 21 and 28 each of the 13 finished tables equals playback's `state` at that moment, and at
  the end the full export. So what a query reads is right in both.
- On Cascade, the largest example, the page's second case works: what each customer ordered per
  month less what came back (5,764 rows), and the average per city from that (120 rows).
- A range of one day gives 30,045 visits, all visits up to then. A query over the rows the
  range delivers would give 504.

**Cost.** 35 portions took 57.2 s instead of 47.9 s, with the same peak memory. A CSV drip
repeats the table in each folder: 56 MB of `fact_session.csv` over 35 months, where
`dim_customer.csv`, delivered the same way today, takes 27 MB. In daily folders over the whole
run that would be about 1.7 GB (reckoned, not run). Over a long daily drip an author picks
DuckDB or a smaller summary.

## What forge refuses

Every refusal names the query table and comes before anything is written.

**From the text, at load:**

- It does not parse, or is not one `SELECT`.
- It reads something that is no finished table of this export: the raw bundle, a file, a
  schema-qualified name, a system table. The rule is a list of what may stand in `FROM`:
  finished tables, the query's own `WITH` names, subqueries, joins, `VALUES`, `UNPIVOT`,
  `PIVOT` with its values listed, and functions that make rows from their arguments alone.
- Queries read each other in a circle; the message names the circle.
- **A `WITH` takes the name of a finished table** (owner), in any upper or lower case, at any
  depth, whether or not it reads the table. Finished tables are the declared ones, the calendar, the
  supplements and all query tables, the query's own included, for the learner's file holds it. DuckDB
  versions differ over which of the two such a name means: with a table `b`, `WITH a AS (FROM b), b AS
  (SELECT 'own' AS v) FROM a` answers from the `WITH` in 1.3 and from the table in 1.4 and 1.5,
  without an error. The author picks another name.
- **It would give another answer another time:** a function that DuckDB marks as changing
  (`random()`, `now()`), the clock words (when bare, since DuckDB reads `current_date` as
  a column if there is one, else as the clock; `table.current_date` is the column; one after
  `GROUP BY` in a `PIVOT` gets through, see Limits), the clock functions that it marks wrongly
  (`current_localtime()`, `current_localtimestamp()`, `age(x)`), and sampling. DuckDB marks its
  117 macros not at all, `nullif` and `split_part` among them: a macro is allowed unless what it
  stands for is refused (`json_group_array` without an order).
- **It takes rows by position with no order:** `LIMIT`, `OFFSET` or `DISTINCT ON` without
  `ORDER BY`; `first`, `last`, `any_value`, lists and joined texts without `ORDER BY` inside;
  `row_number`, `ntile`, `lag`, `lead`, `first_value`, `last_value`, `nth_value` or a frame
  counted in rows over a window without `ORDER BY`; `rowid`; a positional join; the estimates that
  depend on which rows come first (`approx_quantile`, `approx_top_k`, `reservoir_quantile`).
  An `ORDER BY` made of fixed values alone (`NULL`, `1 + 1`) is no order, wherever one is
  asked for; at the end of a query `ORDER BY 1` is the first column, inside `OVER` or a call
  it is the number 1.

Two tests hold the lists: each function named above is refused, and the ordinary ones that carry
no mark are allowed. What changes for a tie (`arg_max`, `mode`, …) or in the last digits of a
`DOUBLE` is not refused. The aggregates and window functions come from a trial over 100 rows in
four or five orders and a million rows on several threads. The clock functions come from
DuckDB 1.3.2's own list: of the functions marked consistent that take no argument, or take one
and return a time or a length of time, these three read the clock.

**From the columns, before a query runs:** a column that does not exist (DuckDB's own message,
with its suggestions); a type or function that lives in a DuckDB extension (forge's own
message, since DuckDB's advises to install it: a query can use only what DuckDB has built in; for a
type, keep the value as text); a result column without a usable name, held to the rule declared columns
have; a `key`, `descriptions` or `references` entry naming a column or a target that does not exist.

**From the rows:**

- The query fails on a value, such as a text cast to a number.
- The key repeats; the message gives the number of repeated values. `NULL` equals `NULL`.
- A link has values with no row in its target, `NULL` aside. The count decides, whatever the
  target is: a link that holds only for some values is not declared. In a range a link is marked
  `partial` as every reference is today.

Two numbers, or a day and a time without a zone, are compared as DuckDB's `=` does; columns
of other types that differ, as text. The README's "compare as text" follows the same rule
(`links_as_text`). A time with a zone against a day or a time without one is therefore refused:
as `=` it would hold in one reader's zone and not in another's. The message names both types
and the cast.

A link may lead to a column that is not unique (owner): a join may well be meant to find several
rows. Forge neither refuses nor counts it, and README and manifest say nothing that would be
untrue of such a target: they do not call it a key. A link into a table with history is marked
"(one row per version)", as for a declared table.

A full export that passes does not prove every portion. A share cast to `DECIMAL` fails on the
first day that divides by zero (retail: "checkouts that bought, per month", from 5 March on, at
portion 31). That portion is not written, the earlier ones stand, and the mended query starts a
new drip, as every changed config does. The recipe divides by `nullif(…, 0)`.

The same holds for a link from a supplement's rows, which are there from the first day, into a
dimension that still grows (saas-billing: four companies, the last arriving on day 1,093). The
query joins the dimension, or the link is not declared.

**Ties are not looked for** (owner). One thread and a fixed input order make forge write the
same table each time; the documentation tells authors to end an `ORDER BY` with a unique column.

## On a corrupted bundle

The queries read the damaged tables. On retail's corrupted bundle `fact_session` shows 48,782
product views where the clean one has 48,689.

- A repeated key or a broken link is a notice, not a refusal, as a drip's repeated key is
  today. Nothing is reconciled by key, so the table is still right. A link's entry in the
  README and manifest does not change: finding the break is the exercise. A link whose two
  columns DuckDB cannot compare, since a damaged number is too large for the other's type, is a
  broken one. Rows that share a key stand by the key and then by all other columns, unless the
  query ends in an order.
- **What the columns show leaves the table out, with a notice** that carries DuckDB's message: a
  table or column that the corruption removed, or one it turned into a type the query cannot
  take (`sum` of a text). So does every query that reads it. It depends on no row, so it is the
  same in all portions and in playback's list of tables. A `descriptions` or `references` entry
  that points nowhere is dropped with a notice, as such entries are today; a link to a table that
  the config itself does not have is refused on every bundle, as such a foreign key is. A `key`
  that names a lost column leaves the table out, as it does a declared one. DuckDB is not asked
  about a lost table: it would find a table of the bundle under that name (`history`). A query
  table that is left out holds nothing to the calendar, and a README note for it is refused, as
  one for an omitted declared table is.
- **What a row shows is refused**, as on a clean bundle and as a damaged date or decimal
  in a declared column is today. Leaving the table out would leave yesterday's standing in a drip. The message
  points to `TRY(…)` directly around the cast or function, which also catches a damaged JSON
  text; `TRY_CAST` does not (tried).
- **A damaged value in a declared column is that table's failure**, on every bundle. What a query
  reads or links to is built before any query runs, so the message names the declared table and
  no query table, and gives no advice on the query. A playback ask that needs such a table, to
  read or to link to, is refused with it.
- **A subquery that must find one row and finds a doubled one is refused**, as on a clean bundle.
  DuckDB takes no `TRY` around a subquery, so the message advises a `JOIN`.

## What must always hold

1. At each moment exported, a query table equals its query over the finished tables as they
   stand whole at that moment, whatever part of them the export delivers.
2. The same export twice gives the same bytes in CSV.
3. The end of the portions equals the full export.
4. A query sees only finished tables.
5. Without `query_tables` no query code runs and no data file changes.
6. The answer to a playback ask does not depend on which other tables were asked for.

## Empty text in CSV

Owner's decision: every CSV that forge writes shows an empty text as `""` and a missing value
as nothing. Today both are nothing. This holds in all modes, and for an empty `BLOB`, which has
the same fault. Two consequences:

- In a CSV of one column a missing value is now an empty line; today it is `""`.
  DuckDB reads it (tried); a reader that skips empty lines loses the row.
- DuckDB's `read_csv` reads `""` as `NULL` unless told `allow_quoted_nulls = false` (tried).
  The author documentation says so, and the README of a CSV export that has a query table, since
  its reader is told to run the query. Other READMEs do not: of the eleven example bundles one
  has empty texts, in 8 cells (nhs).

`compare` already reads the two apart; its documented limit goes away.

**A length of days loses its days in CSV.** The CSV form of an `INTERVAL` knows only hours. Forge's
own columns never hold days, but `max(ts) - min(ts)` does: "109 days 09:52:07" was written as
`9:52:07`. An interval with a day or month part is written as DuckDB's text of it, which casts
back; every other keeps its form.

## Before the feature

Three steps of their own. The first two keep every output to the byte.

1. **One place that turns a compiled table into its report.** The report repeats 14 facts of the
   compiled table, field by field, in 3 places of the product; tests build one by hand in 16
   places in 6 files. Eight earlier commits each added facts and had to touch all of them. A
   query table adds one more. Afterwards a new fact has one place in the product and one in
   the tests.
2. **One place that puts a warehouse together.** "Declared tables, then calendar, then
   supplements, then the range guard" is spelled out in 4 places: full export, window, and
   playback's `state` and `window`; opening a playback lists the same parts a fifth time. Query tables would be a fourth part in all four, with
   order and staging to get right each time. Afterwards the four ask one place, which
   gets a moment or a window and a selection. The four entry points keep their signatures, so
   their tests stay but for four lines of `test_guard_staged.py`, which replace the guard where
   it is called today.
3. **The CSV forms above.** Moves the bytes of CSV exports that hold an empty text, a
   length with days, or a missing value in a table of one column, and nothing else.

These are small: 3 and 4 product sites, no change to what an author writes.

## What moves

- Data files: only CSV, with the three forms of step 3. Of the examples, nhs is known to; the
  build compares every example before and after.
- Manifests: the embedded config gains `query_tables: null`, as every new config key does.
  The query stands under an optional key on query tables only, so the format version stays 7.
- READMEs: none without a query table.
- A drip in progress halts on the new version, as after every upgrade. In the fingerprint the
  query counts and the descriptions do not.
- `CLAUDE.md`: Principle 1 and the fourth exception in Principle 3 as the page words them;
  "three" in the invariant "Faithful reshaping" and the other places that count or list the
  exceptions; "query table" in the vocabulary. Under "DO NOT" stands that a supplement's cells
  are never "derived from": a query table may.

A recipe lands with the feature, and shows that a query table need not be a summary (owner): a query table, a second one on top of it, a link, and an
`ORDER BY` that ends in a unique column.

## Decisions

1. **Tables, not views.** Tried side by side on retail. A view:
   - gives other digits than the table for `DOUBLE` averages (above);
   - reads the time zone of whoever opens it: the same instant fell on 1 January 2024 in UTC
     and on 31 December 2023 in New York;
   - is wrong in a range, 504 visits for 30,045, since the file holds only the period's rows;
   - does not exist in CSV or in playback.

   It also saves little. Its text must be checked and ordered, and its key counted, all the
   same; what falls away is the replacing write, which exists already. For it speak 2.4 MB of
   13.1 MB for four tables, and no write per portion. The prototype for tables took about 150
   lines with full export, portions and ranges, in both formats; playback was not part of it.
   *Would change my mind:* a warehouse whose query tables are too large to rewrite every day.
2. **`snapshot` always, not worked out per query.** Lost: difference and key where a query
   provably only grows. It needs a proof per query and a second path, to save writing.
   *Would change my mind:* the same as in 1.
3. **On the bundle's own connection, one thread.** Lost: temporary tables under the published
   names, which can hide a table of the bundle from the next playback ask without a word (tried:
   `history` had 1 row instead of 805,007). Lost too: a separate
   database holding only the finished tables. It would shut the raw bundle out physically, but
   needs a second way for rows to reach the writers and playback. The text check and the search path
   shut it out together; the text check alone does so only while it knows DuckDB's rules (the
   first version of this line said "as surely"). One thread, because with 32 a `DOUBLE` sum over a million rows gave 18 answers in
   20 runs, and with one thread 1; the visits query took 0.03 s either way.
   *Would change my mind:* a query that takes minutes on one thread.
4. **A block of its own, not entries in `dimensional.tables`.** The page's example fits both. A
   declared table has a grain, a role and column rules, and about 145 places in 12 modules
   rely on that; each would have to ask which kind it holds. The two proposed features find the
   key, links, descriptions and query in one block.
   *Would change my mind:* a declared table that must reference a query table.
5. **Links are declared and counted.** Lost: calling a link `partial` because its target
   selects rows. No reference of a warehouse is marked so today, and the README would say
   "not every value has a row there" of links where every value has. Lost too: only a notice
   for a broken link on a clean bundle. The manifest would promise a loader a join that does
   not hold, which no reference of a clean export does today. Lost too: guessing them from
   column names (invents), and marking a broken link `partial` from the data (on a corrupted
   bundle the README would give the defect away, and an entry would change from day to day).
6. **The text is checked when the config loads**, by DuckDB's own parser. Lost: checking at
   compile, which would find a typo only after the bundle is read, and patterns over the
   text, which mistake a word in a comment or a string for SQL.
   *Would change my mind:* a DuckDB release that drops its syntax tree as JSON.
7. **The README names the source tables, the manifest holds the query.** Lost: the query in the
   README too. The page asks for the manifest, and an exercise that ships the table as its
   check should not print the answer on its first page.

8. **A `WITH` may not take a published name at all** (owner). Lost: refusing only a `WITH` that reads
   the table whose name it takes, the rule as first built. It let through queries that answer otherwise
   in a newer DuckDB. Lost too: refusing exactly where versions differ, which means copying the rules of
   both. What it costs: `WITH b AS (SELECT 'own' AS v) FROM b`, the same in every version, is refused as
   well.

## Added, not asked for

| What | Without it |
|---|---|
| Links are counted, and refused when broken | A mistyped link sends learners to a join that finds nothing |
| Result columns need plain names | `count(*)` without `AS` ships a column called `count_star()` |
| Rows ordered by key where the query gives no order | A `GROUP BY` has no order of its own: the file reads as shuffled |
| Notices on a corrupted bundle (key, link, table left out) | A table would be missing, or a key broken, without a word |
| The CSV form of lengths with days | Wrong numbers in the file, silently |

## Limits

- The `PIVOT` statement without listed values is refused: its columns would depend on the data.
- `any_value(name)` is refused even where all values are the same. `min(name)`, or the column in
  `GROUP BY`, says the same.
- Summing whole numbers gives DuckDB's `HUGEINT`. Forge keeps the type the learner would get; an
  author who wants `BIGINT` casts. In playback a `HUGEINT` arrives as text, as it does today, so
  the recipe casts its sums.
- Forge does not see a sum that counts twice (page).
- Two ways to write a `WITH` read differently from DuckDB 1.4 on and are not refused, since no published
  name is in them: one that is used before it is written (`WITH a AS (FROM z), z AS (…)`: an error
  there), and one name given at two depths (another answer; tried with 1.3.2, 1.4.5 and 1.5.6). The
  author documentation says to write each `WITH` before its use and to give each name once.
- Two words that DuckDB answers itself where the table has no such column are not refused (owner: rather
  advice than ever more rules). `PIVOT … GROUP BY current_date`, and the other clock words there, reads
  the clock, and `current_catalog` and `current_schema` there say where DuckDB looks for a table: under
  the search path of an author's query `temp` and `main`, for the learner the name of the opened file
  and `main`. DuckDB's tree holds what follows as plain text. `user`, `current_user`, `session_user` and
  `current_role` give the database user's name, the same in every row. The author documentation says
  how to write such a column so that a missing one is an error.

## Cases for the build

- A `WITH` name equal to a finished table: refused from the text.
- Names in other upper or lower case than the config's.
- A query that ends in a comment or a semicolon.
- A column of an input table called `today` or `current_date`.
- DuckDB's built-in macros that call the clock.
- A query that reads no table.
- A playback ask for a query table alone: its inputs are built, not delivered, and an input's own repeated `upsert` key must not refuse it.
- An `ORDER BY` at the end of a `WITH`, a `UNION` or a subquery: only the outermost one counts.
- Whether playback can check columns at open without reading data.
- An input table in several parts (the `journey` grain).
- An input that the range guard has staged already: read by the guard, the query and the writer, and compiled once. The prototype compiled the tables twice, which is most of its 2.1 s against 1.2 s.
- A calendar or supplement staged for one moment and read at the next.
- A failing query must give the connection its threads back.
- An empty first portion: typed, no rows, and a sum over nothing.
- A link between columns of different types; a link to `dim_date.date_key`.
- A link into a table that a range delivers in part.
- A key with a `NULL` in it; order among rows with a repeated key on a corrupted bundle.
- `compare` on the new CSV forms: empty line, interval with days, `HUGEINT`.
- The name of a query table against tables, supplements, `dim_date` and the bookkeeping tables; overlay slots for it.
