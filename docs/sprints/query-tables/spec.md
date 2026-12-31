# Warehouse tables made by a query: the steps

- **What is built:** the owner's page, `~/.claude/handoffs/warehouse-queries/page.md`. It is agreed.
- **How:** [`docs/architecture/pending/query-tables.md`](../../architecture/pending/query-tables.md), called "the design" here.
- **How we work:** [`docs/HOW-WE-WORK.md`](../../HOW-WE-WORK.md).
- Older work on this feature lies in other folders, branches and notes, and perhaps in another running session. Do not use it and do not look for it.

| Step | What | Needs | State | Commit |
|---|---|---|---|---|
| 1 | One place turns a compiled table into its report | – | done | e9998060 |
| 2 | One place puts a warehouse together | 1 | done | 3e347a9f |
| 3 | CSV: empty texts, and lengths with days | – | done | 1725bb62 |
| 4 | The config takes query tables and refuses what their text shows | – | done | 24da0c47 |
| 5 | README and manifest can describe a query table | 1 | done | b155c9e0 |
| 6 | The compile hands out whole tables beside what it delivers | 2 | done | d28c89b1 |
| 7 | Query tables in an export: whole, in portions, as a range | 3, 4, 5, 6, 12 | done | 210bbbcb |
| 8 | Query tables in playback | 7 | done | 9f25bc53 |
| 9 | Query tables on a corrupted bundle | 8 | done | 21b8d0c3 |
| 10 | `CLAUDE.md`, the author documentation, the lists of features | 7, 11 | done | 5ee64329 |
| 11 | A supplement's CSV file is read by the same rule | 3 | done | 882aefe8 |
| 12 | The README says of a link only what is true of every link | 5 | done | 6ef812e2 |
| 13 | The stored results of `test_clean_identity.py`, and what the review of the whole asked for | 9 | done | ff7037f2 |

**Side by side:** first 1, 3 and 4; then 2 and 5; then 6; then 7; then 8 followed by 9, with 10 beside them. No two that run together change the same source or test file. Of the documents, `dimensional.md` is changed by 2 and 3 and `incremental.md` by 2 and 4, in passages far apart. Each gets a worktree `~/projects/worktrees/warehouse-queries-step-<n>` and `uv sync`. Nothing is generated again after a merge.

**Steps 11 and 12** came from the owner during the build; 11 runs beside 2 and 5, 12 beside 6.

**Between 4 and 9** the branch is halfway: the config takes a query table that the export (until 7) or playback (until 8) leaves out, and a corrupted bundle gets the refusals of a clean one (until 9). The branch lands whole, so nobody meets this. No step adds a temporary refusal for it.

## What the design missed

Found while planning. 1 and 2 are mended in the design as well, with the four lines of a test that do change in step 2.

1. **A clock word looks like a column.** `current_date`, `current_time`, `current_timestamp`, `localtime` and `localtimestamp` reach DuckDB's syntax tree as column names, and DuckDB reads the column if there is one, else the clock (tried). On a corrupted bundle that lost such a column a query would silently read today's date. So the bare word is always refused, and the message says to write `table.current_date` if the column is meant. `today` without parentheses is an ordinary column. (Step 4)
2. **The text is read where the config is loaded**, and `config` may not import from `exporters`. So there are two modules, not one: reading the text beside `predicate_values.py`, evaluating beside the calendar and the supplements. (Steps 4, 7)
3. **`RESET threads` gives the machine's number, not forge's** (tried: 32 instead of 4). The number is read before and put back. (Step 6)
4. **A calendar or a supplement has the same SQL at every moment**, and staging names a table by its SQL and leaves a name it knows as it is. Stored for one moment, it would vanish with that moment while the next one needs it. (Step 6)
5. **DuckDB's message quotes the line it stumbled on**, which would be forge's own `WITH` in front of the query. The author must see only their own text. (Step 7)
6. **A link between columns of different types** can fail in DuckDB on a value (`'x'` against a number). The README already tells the reader of such a link to "compare as text"; forge counts it the same way. (Step 7)

Found while building and reviewing.

7. **A length whose time part is over 2,562,047 hours** (about 292 years) comes out wrong, in both formats and on `main` too. A named limit; the way round it is a number of hours. (Step 3; step 10 tells the author)
8. **`compare` translated line ends inside a text**, so a right CSV differed from its DuckDB twin. Mended. (Step 3)

9. **An order made of fixed values is no order**: `row_number() OVER (ORDER BY 1)`, `ORDER BY NULL LIMIT 5`. Refused; whatever may differ from row to row is an order, a count included. The rule is in the design. (Step 4)
10. **What stands before a dot is an argument**: `ts.age()` is `age(ts)` and read the clock. (Step 4)
11. **A `WITH` that reads the finished table whose name it takes** cannot be run by the learner: DuckDB calls it a circular reference on the published file. Refused, the first part of `WITH RECURSIVE t` included; one that only takes the name is allowed. `USING KEY`, bare `current_schema`, `current_setting()`, `$1` and `PIVOT … IN` a type are refused as well. (Steps 4, 7)
12. **Two finished tables whose names differ only in case**: a query that reads one is refused as ambiguous. (Step 4)
13. **A link to `dim_date.date_key` stopped README and manifest**, because forge's text for such a key looks up a source column that a query table has not. (Step 5)
14. **A link may lead to a column that is no key, but the README calls every such column one.** The link is allowed and nothing is counted (the owner, 30 December; a rule of the coordinator that refused it is withdrawn). The text is put right. (Step 12)
15. **A table in several parts is stored part by part**, and the whole reads them in order: its changes are ordered within each part. (Step 6)
16. **A supplement's `TIMESTAMPTZ` without an offset depends on the session's zone**, so pinning a zone drops what is built. (Step 6)
17. **A subquery silently renames a repeated result column** (`a`, `a_1`). Refused, as a column that is there twice. (Step 7)
18. **A link between a date and a date with a time, or between two kinds of number, was compared as text** and refused though it holds. Compared as DuckDB's `=` does; other differing types as text, and the README says which. (Step 7) A time with a zone against a date or a time without one stays text: whether that link holds depends on the reader's zone. (Step 8, first)
19. **`date_diff('hour', …)` counts hour marks crossed, not hours**, so the recipe and the advice added up untrue hours. Seconds first, then divided. (Step 10)
20. **A query that joins the calendar lost the rows outside its range without a word**, where the guard saw only what is delivered. A table that a query meets together with the calendar, directly or by way of another query table, is held to the calendar whole, in every kind of export and in playback; every other one as it is delivered. (Step 8)
21. **A corrupted bundle that lost a warehouse table called `history`**: DuckDB would have read the bundle's own. Forge refuses to ask it. (Step 9)
22. **What fails while a declared table is built was told as the query's failure**, with the advice `TRY(…)`. It is told as that table's own, whoever asks first. (Step 9)
23. **A subquery that finds a doubled row fails, and `TRY` does not help.** The message advises a join. (Step 9)
24. **No step's tests led to `tests/integration`**, whose stored results hold every manifest and cursor. Two failures in the first run of the whole suite, both the new config key alone. (Step 13)

## For every step

**Has anything moved?** [`outputs.py`](outputs.py) runs every example config with the checkout it is started in: full export, three portions and a range, as CSV and as DuckDB, and playback at three moments. Every step after 1, 3 and 4 compares with what `warehouse-queries` gave when those were in (`24da0c47`), and expects an empty `diff`: `~/.claude/handoffs/warehouse-queries/base-outputs/outputs.tsv`. It was made on 2026-12-30: 134 runs, 3,978 outputs, 10 minutes, 2.1 GB of exports. It differs from `main`'s own list, `main-outputs-2/outputs.tsv` beside it, in the 15 lines of nhs that step 3 announced, and in nothing else. Two runs give the same list (tried on two examples). A drip's stored fingerprint is left out of it: it covers the whole config, so step 4's new key changes every one. Four lines read `drained`: the bundle of parent-child has only one portion.

```bash
~/.claude/handoffs/warehouse-queries/outputs-there <a new file>
diff ~/.claude/handoffs/warehouse-queries/base-outputs/outputs.tsv <the new file>
```

With `retail ride-sharing-marketplace` behind the file, it runs those two alone. "Nothing moves" below means that this `diff` is empty for all examples; in steps 2, 3, 6 and 7 the builder runs all of them, elsewhere the two are enough. The bundles are read, never written.

The recipes, the other shipped configs, are run by `tests/recipes`. No dataset pack changes.

**Where things run** (the owner, 30 December: this PC stays quiet). Two commands in `~/.claude/handoffs/warehouse-queries/`; their first lines say how they work.
- **On the second PC:** every test command that a step names, every run over examples, `make check`, and anything else that takes about a minute or more or uses parallel workers. `there uv run pytest -n 6 -q …` runs at the *commit* of the folder it is called in, so commit first; a work-in-progress commit will do, tidied before the hand-in. Three runs go side by side there, further ones wait by themselves; only `make check` is one at a time. The gate is not needed.
- **Here:** only what takes less than about a minute, without `-n`: single tests, a small trial.
- **A reviewer commits nothing.** Its own cases run here if they are small, else as text: `there uv run python -c "$(cat case.py)"`. The bundles are in `~/forge-examples` there.
- **Exit codes:** 75, it did not start; 74, it still runs (`~/.claude/skills/control/factory remote wait <id>`); 76, it was lost, run it again. None is a test result. After a 75 no heavy run is made here instead: hold it back and tell the coordinator.

The whole suite runs once, at the very end. "Heavy" beside a step's tests means that they take long.

**Measuring** (7 and 8): against `main` (d92e1f0c), both sides in one call of `there --exclusive <command>`, one after the other, so that nothing else runs beside them: files written there do not come back, and times of two machines are never compared, `cost.tsv` included. More than half again in time or memory is mended before the step ends.

---

## Step 1. One place turns a compiled table into its report

**Afterwards** a new fact about a table has one place in the product and one in the tests. The design's "Before the feature", 1.

**New**
- A function in `exporters/query_spec.py`: compiled table and what was written → its report. Used by the full export (`write_query_specs`, twice today) and the driver (`_build_windowed_report`).
- A builder of reports in `tests/_support`, used by the 16 hand-built ones in 6 files under `tests/exporters/companion`.

**Cases**
- Keys are in the report of a DuckDB export and never of a CSV. Would catch: a CSV manifest that claims a primary key.
- The row count is empty in a windowed report and set in a full one. Would catch: a portion's count sold as the table's.
- `partial` is set in a range only.

These hold today; look for the test of each and add the one that is missing.

**Moves** nothing. **Files:** `exporters/query_spec.py`, `incremental/driver.py`, `tests/exporters/companion/*`, `tests/_support/`; what speaks of two or more report-assembly sites: the docstrings of `query_spec.py` and `driver.py`, `docs/architecture/companion-artifacts.md` (68, 74), `documentation-channel.md` (337, 465).
**Tests:** `tests/exporters/companion tests/exporters/test_query_spec.py tests/exporters/test_companion_integration.py tests/incremental/test_companion_artifacts.py tests/incremental/test_driver.py`

## Step 2. One place puts a warehouse together

**Afterwards** "declared tables, calendar, supplements, range guard" is spelled out once and asked by all four: full export, window, and playback's `state` and `window`; opening a playback takes its list from there too. The design's "Before the feature", 2.

**New**
- One module in `exporters/dimensional`: a moment or a window, and a selection → the warehouse's compiled tables in order, guarded. Used by `export_dimensional`, `export_window` (dimensional only) and `ShapedPlayback`. Source and base keep their own path.

**Cases**
- The four entry points keep their signatures, and their tests stay as they are but for `tests/exporters/dimensional/test_guard_staged.py`, which replaces `stage_guarded_specs` where it is called today (4 lines): they follow the call.
- Refusals keep their order: a source file that would be overwritten, an unknown table in the overlay, and only then a date outside the calendar. Would catch: an author who is told of the second mistake first, after a long run.
- Playback reads a supplement's file and checks its cells once, at open, never per ask. Would catch: a file changed or deleted after opening that alters an answer.
- An ask for the calendar or a supplement alone opens no moment and gives no notice.
- An ask for some tables compiles only those.

**Moves** nothing. **Files:** the new module, `exporters/dimensional/engine.py`, `incremental/driver.py`, `playback/shaped.py`, `test_guard_staged.py`; what `docs/architecture/dimensional.md`, `incremental.md` and `playback.md` say about who calls whom. Not `query_spec.py`: step 5 changes it at the same time.
**Tests (heavy):** `tests/exporters/dimensional tests/exporters/test_date_dimension.py tests/exporters/test_supplements_compile.py tests/exporters/test_companion_integration.py tests/incremental tests/playback/test_shaped_*.py tests/test_notices.py`

## Step 3. CSV: empty texts, and lengths with days

**Afterwards** every CSV that forge writes shows an empty text or an empty `BLOB` as `""` and a missing value as nothing, and a length keeps its days and months. The design's "Empty text in CSV".

**New:** nothing with a name of its own; the change is in `writers/csv.py`.

**Cases**
- Empty text, empty `BLOB` and missing value beside each other, by the fast path and by the Python path, in a table of several columns and of one. In a table of one column a missing value is an empty line. Would catch: a fast path that differs from the slow one.
- An empty text inside a list or a struct keeps DuckDB's text.
- `109 days 09:52:07.299783`, a negative one and one with months are written as DuckDB's text and cast back to the same value; a length without days or months keeps its form. Would catch: `9:52:07` for 109 days.
- *From the design's list:* `compare` on the new forms: an empty line, an interval with days, `HUGEINT`. A CSV and a DuckDB export of the same tables are equal. For an interval, `compare` counts a day as 24 hours, as it does today.
- `csv.writer` cannot write these forms, so `test_csv_rendering_parity.py` gets a reference of its own that states them in full.
- What `main` states as a limit, that the two exports of a table with empty texts differ, is now a test that they are equal.

**Moves** one table of one example: `main_specialty_code`, 8 empty texts in 12 rows, in nhs's `diagnostic_tests.csv` (source and base) and `dim_diagnostic_test.csv` (dimensional). In `outputs.tsv` that is 15 lines: per mode the full export, three portions and the range. No example has a length with days or a table of one column (counted in all exports). Nothing in DuckDB files, READMEs or manifests.
**Files:** `writers/csv.py`, `tests/writers/test_csv.py`, `test_csv_rendering_parity.py`, `tests/compare/`; and these texts, untrue afterwards: `docs/architecture/writers.md` (lines 80-107), `compare.md` (232-241), `supplements.md` (394, the reason why `INTERVAL` is not declarable: the refusal stays, the reason changes), `dimensional.md` (1269), `source.md` (1126), `.claude/skills/export-config/SKILL.md` (846), `docs/migrations/json-keys-and-csv-cells.md` (50); a page in `docs/migrations/` that tells a consumer what changed and that `read_csv` needs `allow_quoted_nulls = false`. A supplement's own file follows in step 11.
**Tests:** `tests/writers tests/compare tests/test_cli_compare.py tests/exporters/test_bool_parse.py tests/recipes/test_page_queries.py`; then all examples.

## Step 4. The config takes query tables and refuses what their text shows

**Afterwards** an author can write `query_tables`, and every mistake that the text alone shows is refused when the config loads, with the table's name. The design's "What an author writes", "From the text, at load", decisions 4 and 6.

**New**
- A module at the package's root, beside `predicate_values.py`: a query's text → the finished tables it reads, whether it ends in an order of its own, or the refusal; several queries → their order, or the circle. Used by the config, and by step 7.
- `QueryTableDecl` in `config/models.py` (`name`, `key`, `query`; optional `description`, `descriptions`, `references`) and `ExportConfig.query_tables`. Used by authors.
- The fingerprint leaves `description` and `descriptions` out; key, links and query count.

**Cases**
- The page's example loads. Every rule of the design's "From the text, at load" has a config that is refused and, beside it, the nearest one that is allowed (`row_number() OVER (ORDER BY x)`, `string_agg(x ORDER BY x)`, `LIMIT` after `ORDER BY`).
- The two tests that hold the lists of functions, as the design describes them; `nullif`, `split_part`, `date_trunc`, `round`, `coalesce` are among the allowed. Would catch: an ordinary query refused, or a DuckDB release that adds a clock function.
- The list of what may stand in `FROM` holds for what the tree calls a `SELECT` and is none: `DESCRIBE t`, `SUMMARIZE t`, `FROM 'file.csv'`, `read_csv(…)`, `main.history`, `history`.
- Two statements in one text are refused. A `PIVOT` without listed values gives the message of the design, not DuckDB's "Only SELECT statements can be serialized to json".
- A circle of one, of two and of three; the message names it in order.
- The list may not be empty, a key may not be empty, a column stands once in a key, `references` has the form `table.column`; only in `mode: dimensional`. As `supplements` does each of these.

*From the design's list*

| Case | Answer |
|---|---|
| A `WITH` name equal to a finished table that it reads | Refused, also in the first part of `WITH RECURSIVE`: DuckDB cannot run it on the published tables. Without reading that table the name may be taken |
| Other upper or lower case than the config's | The same table, as in DuckDB. Hence two names that differ only in case are the same name, and a query table may not have one that is taken |
| A comment or a semicolon at the end | Allowed, `; -- done` as well. What is handed on can stand inside brackets |
| An input column called `today` or `current_date` | See "What the design missed", 1 |
| DuckDB's macros that call the clock | Refused, like what they stand for |
| A query that reads no table | Allowed: fixed rows, for which the author answers |
| `ORDER BY` at the end of a `WITH`, a `UNION` or a subquery | Only the outermost counts, for the order of the rows and for `LIMIT` beside it. A `UNION`'s own is the outermost |
| Its name against tables, supplements, `dim_date` | Refused, each named, as for supplements. (Bookkeeping names and overlay: step 7) |

**Moves:** every manifest gains the line `"query_tables": null` in the config it embeds (`outputs.py` leaves that line out, a test holds it), and every drip in progress halts with the usual message. Nothing else.
**Files:** the new module and its tests, `config/models.py`, `incremental/fingerprint.py`, `tests/config/`, `tests/incremental/test_fingerprint.py`; `docs/architecture/incremental.md`, the list of what the fingerprint leaves out.
**Tests:** `tests/config tests/incremental/test_fingerprint.py tests/test_errors.py tests/exporters/companion/test_manifest.py` and the new ones

## Step 5. README and manifest can describe a query table

**Afterwards** a report that says "made by this query from these tables" is described in full. The design's "What a learner gets", decision 7.

**New**
- A form `query_table` in `TableForm`, with its label and its paragraph under "How to read these tables". Used by the README.
- What a compiled table and its report carry for it: the query as written and the tables it reads. Used by the README, the manifest and step 7.
- `tables[].query` in the manifest (the query, and the tables it reads), on query tables only, so the format version stays 7.

**Cases** (on hand-built reports, as the tests of the calendar and the supplements do)
- The README has the label, the author's description, one line that names the source tables and says that the query is in the manifest, and the columns with types, descriptions and links. The query itself is not in it. Would catch: an exercise that prints its answer.
- In a range the line adds that the query read the whole tables. In a full export and a portion it does not.
- In a CSV export with a query table the README says how to read `""`; not in DuckDB, not without a query table.
- A query that reads no table: the line says nothing of sources.
- A column without a description stays without one: nothing is taken over from the table it came from.
- The manifest of an export without a query table has no key `query`.
- The wording passes `test_wording.py`.

**Moves** nothing. **Files:** `exporters/query_spec.py`, `exporters/companion/` (`reading_guide.py`, `readme.py`, `manifest.py`), a first small `exporters/query_tables.py` if the new class stands there, as `CalendarSource` and `SupplementSource` stand in theirs; `tests/exporters/companion/`; `docs/architecture/companion-artifacts.md` (the table of forms, line 278, and the manifest's keys).
**Tests:** `tests/exporters/companion tests/exporters/test_consumer_readme.py tests/exporters/test_companion_integration.py`

## Step 6. The compile hands out whole tables beside what it delivers

**Afterwards** the one place of step 2 can be asked for some tables *whole*, as they stand at the moment exported, stored once, while it delivers what it delivers today, whole or as a day's changes, out of the same stored rows. The design's "How it works" 2, "Where it lives". Without such an ask nothing is stored that is not stored today.

**New**
- The dimensional compile takes the names wanted whole. Used by step 7 and, until then, by its tests.
- A stored relation can say that it is built on one thread. Used by step 7.

**Cases**
- For each of the modes of growth (a table replaced, one with new and changed rows, one with new rows only), at several windows: the whole table equals playback's `state` at that moment, and what is delivered equals what `main` delivers. Would catch: a query that sees one day of a fact.
- Each input's own query runs once per export, window or ask. `test_guard_staged.py` shows how to count statements.
- An empty first window: typed, no rows.
- What is stored goes when its moment goes: after 20 asks at 20 moments the connection holds no more than after 2.

*From the design's list*

| Case | Answer |
|---|---|
| An input in several parts (`journey`) | One stored table, the parts in order |
| An input that the range guard has stored already | Read by the guard, the query and the writer, compiled once. In a window the guard looks at the day's changes and the query at the whole, so the changes are taken from the stored whole |
| A calendar or supplement stored for one moment and read at the next | Right at both; see "What the design missed", 4 |
| A failing query gives the connection its threads back | Also on interruption; see "What the design missed", 3 |

**Moves** nothing. **Files:** `exporters/dimensional/engine.py`, step 2's module, `exporters/date_dimension.py`, `reader/staging.py`, `reader/emit.py`; tests beside them; `docs/architecture/reader.md` on staged relations.
**Tests (heavy):** `tests/reader/test_staged_relations.py tests/reader/test_query_typed_batches.py tests/exporters/dimensional tests/exporters/test_date_dimension.py tests/incremental tests/playback/test_shaped_*.py`; then all examples.

## Step 7. Query tables in an export: whole, in portions, as a range

**Afterwards** an author's query tables are in the warehouse, in DuckDB and in CSV, right at every moment exported, and a mistake is refused before the first file is written. The design's "How it works" 3 to 5, "Daily portions", "From the columns", "From the rows", "What must always hold" 1 to 5. On a clean bundle; step 9 does the corrupted one.

**New**
- `exporters/query_tables.py`: compiled inputs and declarations → the compiled query tables, delivered as `snapshot`, after the supplements, in config order. Used by step 2's module.
- One refusal class in `errors.py` for what columns and rows show.
- The recipe `examples/recipes/query-tables/`: a query table that sums, one that does not (several tables joined into a wide one, or the latest row for each thing: aggregation is one use, not the feature, says the page), one on top of another, `descriptions` for its columns, a column copied from another table among them, a link, an `ORDER BY` that ends in a unique column, a cast sum; with its row in `docs/recipes/README.md`. `test_recipes.py` runs it, `test_determinism.py` runs it twice, and `test_horizon_acceptance.py` compares it day by day with an export that ends on that day. It is the first thing to build.

**From the steps before**
- `query_text.read_query(text, names)` gives what a query reads, whether it ends in an order, and a text that fits inside brackets; `evaluation_order` the order. `WholeTables(names)` handed to `Warehouse` gives each table whole; a stored answer to a query needs the moment of its inputs, which stands in their `staged`.
- Names of query tables never reach `compile_declared`; they have to be given to `check_names` before a query runs.
- `shape.form` and `query` are set together. The README looks up the names in `tables` and `references` as the export spells them, so another case in the author's text must not reach it.
- `read_csv` returns a length of time as text; it needs `CAST(x AS INTERVAL)`.

**The page's "It is good when", word for word**, each as a test on a small world and by hand on a real bundle. The numbers are those of the design's own runs; a query written a little differently may give others, and then the check is the rule, not the number:
1. "somebody builds `fact_session` from the example, and it says the same in a full export and at the end of daily portions" – by hand: retail, the page's query, 32,184 visits.
2. "somebody builds revenue per customer and month from orders and returns, and the average per region from that" – by hand: Cascade, 5,764 and 120 rows. The test's world holds a customer with a return and no order in a month.
3. "a learner runs the query from the config on the published tables and gets the published table" – by hand: retail, from the DuckDB file and from the CSV files, with nothing but the config and the README.

**Cases**
- Not only sums: a wide table joined from a fact and its dimensions, `SELECT a.*, b.* EXCLUDE (…)` included, a bridge table, and the latest row for each thing by `QUALIFY` and by `DISTINCT ON`, each in a full export and in portions. Would catch: a check or a message that takes a query table for a summary.
- **The author can describe every column** (the owner): a wide table made with `SELECT a.*, b.* EXCLUDE (…)` and an entry in `descriptions` for each of its columns, copied, renamed, calculated, in the key and in a link; each text stands at its column in README and manifest, in a full export, a portion and a range, as CSV and as DuckDB. A column whose name needs quotes in SQL is described by its plain name. Would catch: a copied column whose text is refused, lost or replaced by one of forge's.
- On the way, after each of several portions, a query table equals its query over the whole tables of that moment; in a range too, where the file holds only the period's rows (retail, one day: 30,045 visits against 504). Would catch: a query over what is delivered.
- Rows that leave: "carts left open in the last 7 days" ended with 272 rows on retail in the design's run, and with 5,377 by difference and key. The small world has such a query as well.
- **Left untried so far: a CSV drip of something other than retail.** The marketplace of ride-sharing, 31 daily portions as CSV with two query tables: the newest folder equals the full export.
- **Left untried so far: the link check.** A link that holds; one value without a row is refused and counted; a missing value is none; a supplement whose rows name customers who arrive later is refused in the first portion and passes in the full export.
- A link to a column that is not unique, `region: dim_customer.region`, passes without a word. Would catch: a refusal of a join that is meant to find several rows.
- The key: repeated values are refused with their number; `keys` stays empty, so the DuckDB file gets no `PRIMARY KEY`.
- The order of the rows: the author's where the query ends in one, else by key. A top 10 stands in its own order. Two exports give the same bytes in CSV.
- An entry in `key`, `descriptions` or `references` that names a column, a table or a target column that does not exist: refused before a query runs. Would catch: a mistyped link that is counted as broken.
- A result column without a name, with a name declared columns may not have, or twice; a column that does not exist, with DuckDB's suggestion. The message shows the author's text and its line numbers, nothing of forge's.
- A value that fails: refused with the table's name; at a portion, that portion is not written, the earlier ones stand and the cursor too.
- A warehouse table called `history`, read by a query: the bundle's own is untouched for whatever reads it afterwards.
- Every refusal leaves no file and no table behind, in both formats.
- Without `query_tables`: `outputs.py` over all examples, nothing moves.

*From the design's list*

| Case | Answer |
|---|---|
| An empty first portion: typed, no rows, and a sum over nothing | The table is there with its types; a sum over nothing is one row, missing |
| A link between columns of different types; to `dim_date.date_key` | Counted as text when the types differ, as the README tells the reader. The link to the calendar is counted like any other; the range guard does not look at query tables |
| A link into a table that a range delivers in part | Counted against the whole table, marked `partial` |
| A key with a missing value in it | Missing equals missing: two such rows repeat the key |
| Bookkeeping table names; overlay slots | Refused as for supplements; a slot `table: fact_session` is filled |

**Left untried so far: time and memory against `main`.** Retail with the four query tables of the design, full export and 35 monthly portions, tables compiled once. Then the same with one wide table as long as retail's largest fact, joined with its dimensions, as DuckDB and as CSV: written whole in each portion, sorted by its key, built on one thread. Its time, memory and size on disk go into the report and, if a person would notice them, into step 10's text. The prototype, which compiled twice, took 2.1 s against 1.2 s, and 57.2 s against 47.9 s.

**Moves** nothing but by a query table. **Files:** those above, step 2's module; `docs/architecture/incremental.md` (the table of delivery classes, 169-180) and `dimensional.md` (77-96), which list the parts of a warehouse.
**Tests (heavy):** the new ones, `tests/exporters/dimensional tests/exporters/companion tests/incremental tests/recipes tests/test_cli_export.py`

## Step 8. Query tables in playback

**Afterwards** `tables()`, `state` and `window` give query tables, as `snapshot`, after the supplements. The design's formats table, "What must always hold" 1 and 6. **Untried so far.**

**New:** nothing with a name of its own.

**First, a commit of its own:** a link between `TIMESTAMPTZ` and `DATE` or `TIMESTAMP` is compared as text again (`links_as_text` in `exporters/query_tables.py`), so it is refused and the author casts. Retail: `date::TIMESTAMP AT TIME ZONE 'UTC'` linked to `dim_date.date` passes today, and a reader's join finds 31 of 31 in UTC and none in New York.

**From the steps before**
- Playback asked for every table returns query tables already, but `tables()` does not list them. Step 7 checks a query's columns over empty typed tables, which is what opening a playback needs.
- An ask for a fact alone with its dimension wanted whole gives the delivered spec a reference to that dimension (`_with_references`). Playback hands out no references and must not begin to read them.

**Cases**
- `state` at several moments equals the query over the other tables of the same answer, and the last one equals the full export. `window` gives the table as it stands at the window's end, whole. On the recipe, and by hand on retail at the design's four moments.
- An ask for one table, for several and for all gives the same answer for each. A query table on top of another, alone. Asks at many moments, back and forth.
- A `HUGEINT` sum arrives as text, a cast one as a number.
- A refusal from the rows is a `PlaybackRefused` and spoils nothing for the next ask.

*From the design's list*

| Case | Answer |
|---|---|
| An ask for a query table alone | Its inputs are built, not delivered. A repeated key of an input delivered by `upsert` does not refuse it, for that check is about delivering. The inputs' own notices are given: they speak of values in the answer |
| Whether playback can check columns at open without reading data | It can (tried for the second half): DuckDB describes each input's compiled query without running it, and then the query over empty tables of those types, with all its messages. The guard on links between declared tables does read data and must not run at open. If describing an input does read data, say so: then the first ask refuses, and step 9 has to be cut anew |

**Measure** with `tools/qa/asks_cost.py`: retail, `state` and `window`, every table, against `main`; and a query table alone.
**Moves** nothing without a query table. **Files:** `playback/shaped.py`, step 2's module, `exporters/query_tables.py`; `docs/architecture/playback.md` (580-602, 667-678, 734).
**Tests (heavy):** `tests/playback/test_shaped_*.py tests/playback/test_refusal.py tests/exporters/dimensional/test_guard_staged.py` and the new ones

## Step 9. Query tables on a corrupted bundle

**Afterwards** the queries read the damaged tables, and an export fails only where it fails today. The design's "On a corrupted bundle".

**From the steps before:** a date outside the calendar in a table that a query meets together with the calendar refuses on a corrupted bundle too, as in a delivered table today, also in a range that does not deliver the row. The author page (`docs/recipes/README.md`, "On a corrupted bundle"), `CLAUDE.md` Principle 4, `docs/CAPABILITIES.md` and `docs/architecture/README.md` say already what this step will do: hold each sentence against what comes out. A table that the bundle lost has no entry in `WholeTables.specs`; a query that reads one ends in a `KeyError` today (read by step 7, not run).

**New:** notices, with codes: a repeated key, a broken link, a table left out. Used by the CLI and by playback's caller.

**Cases**
- Retail, corrupted with its own config: `fact_session` shows 48,782 product views, 48,689 on the clean bundle.
- A repeated key and a broken link: the table is written, one notice each with the number; README and manifest are the same as on the clean bundle but for the row counts. Would catch: a README that gives the defect away.
- A table lost, a column lost, a column turned into text under a `sum`: the query table is left out with DuckDB's message, and so is each that reads it. The same tables are missing in every portion, in a range and in playback's list. Would catch: yesterday's table left standing.
- A `descriptions` or `references` entry that points nowhere is dropped with a notice.
- A damaged value is refused; the message names `TRY(…)`, and with it the export passes, also for a broken JSON text.
- An overlay slot for a table that is left out: as for a declared table that a corrupted bundle loses. The builder looks how that is today.
- Daily portions of the corrupted marketplace end at the full export.
- *From the design's list:* the order among rows with a repeated key: by key, then by all other columns, so that it is the same every time.

**Moves** nothing without a query table. **Files:** `exporters/query_tables.py`, step 2's module, `playback/shaped.py`, tests; `docs/architecture/notices.md`, `docs/migrations/corrupted-bundle-exports.md` if it lists what is left out.
**Tests:** the new ones, `tests/test_notices.py tests/test_cli_corrupted_bundle.py tests/exporters/dimensional/test_corrupted_bundle.py tests/incremental/test_corrupted_drip.py tests/playback/test_shaped_corrupted_bundle.py`

## Step 10. `CLAUDE.md`, the author documentation, the lists of features

**Afterwards** an author can write a query table from forge's own documentation, and no text of forge denies that there are any. The design's "What moves", last two paragraphs, and the limits it leaves to "the author documentation". It waits for 7, since the examples in it have to run; what 8 and 9 do stands in the design.

- **`CLAUDE.md`**, in the page's words: Principle 1 becomes "**Everything about a dataset is in its config.** Its tables, names and formats are described there, and most things can be configured. The code knows no dataset: no `if nhs:`, no `if retail:`." Principle 3 gets the fourth named exception, tables made by a query: the author answers for what the query says, fixed texts such as "left at checkout" included, and the manifest shows the query. Then "three" in Principle 3 and in the invariant "Faithful reshaping"; "Integrity preserved"; "query table" in the vocabulary; "DO NOT", where a supplement's cells are never "derived from": a query table may.
- **`docs/recipes/README.md`**, a section on query tables beside the index. It begins with what they are for, by example: a wide joined table, a bridge table, the latest row for each thing, sums and groups. Then: what may stand in `FROM`; what is refused and what to write instead (`min(name)` for `any_value(name)`, `table.current_date`); end an `ORDER BY` with a unique column, for forge does not look for ties; `round` or `DECIMAL` for averages; divide by `nullif(…, 0)`; cast sums to `BIGINT`; a query can pass the full export and fail on one day (dividing by zero, a link from a supplement into a table that still grows); `TRY(…)` on a corrupted bundle; forge does not see a sum that counts twice; a long daily drip as CSV repeats the table in each folder, which weighs most for a wide table as long as a fact; a column has no description but the one that the author gives in `descriptions`, which takes any column of the result, a copied one as well.
- **For who runs the query again:** the three limits of the design, and `allow_quoted_nulls = false` for CSV.
- **`.claude/skills/export-config/SKILL.md`**: the list of top-level blocks (130), what an output value may trace to (1675), and when to reach for a query table.
- **Lists that would leave it out:** `docs/CAPABILITIES.md`, `docs/architecture/README.md` (status, `ExportConfig`), `docs/architecture/date-dimension.md` (20 and 485: "three named exceptions"), `docs/architecture/references.md` (216).
- The design's own status line: built. Moving it into the permanent documents is not part of this.

- **More for the author, from the steps before:** DuckDB has no sum of lengths of time, sum the seconds and publish the number, for a length made from it over 2,562,047 hours comes out wrong; `json_group_array` takes no `ORDER BY`, write `to_json(list(x ORDER BY y))`; a whole-number time needs a description, or the README reads it as nanoseconds; a `WITH` may not take the name of the finished table that it reads, neither directly nor by way of another `WITH` (`WITH raw AS (FROM dim_customer), dim_customer AS (… FROM raw)`; DuckDB then advises `main.dim_customer`, which forge refuses: rename the `WITH`); what a wide table costs (retail, 128,865 rows, 35 monthly portions: DuckDB 34 MB for 18, CSV 883 MB for 60; a full CSV export 4.3 s for 2.0 s).
- **More for who runs the query again:** `read_csv` returns a length as text, `CAST(x AS INTERVAL)`; it guesses types, so a text column that looks like numbers needs its type named.
- **`docs/architecture/references.md`** as well: 3-4 (a reference's "value names a row of another table") and 179 (`partial` "decides whether a foreign-key constraint may be declared") are untrue of a query table's link to a column that is not unique.

**Cases:** every example in the new section is run by a test, those that are refused included. `grep -rn "three named\|Exactly three" CLAUDE.md docs .claude` finds nothing about these exceptions but in `docs/sprints`.
**Moves** nothing. **Files:** the texts above and one test under `tests/recipes`.
**Tests:** `tests/recipes/test_recipe_index.py tests/recipes/test_page_queries.py` and the new one

## Step 11. A supplement's CSV file is read by the same rule

**Afterwards** what forge writes and what it reads mean the same: nothing between the commas is a missing value, `""` is an empty text, and spaces stay as they are, not trimmed and not made missing. The page's last decision (the owner, 30 December). Inline `rows` do this today already.

**New:** nothing with a name of its own, unless the way to tell `""` from nothing needs one. Everything else about reading the file stays: strict parsing, the header, ragged rows, a byte-order mark, line ends inside a cell.

**Cases**
- `a,,b`, `a,"",b`, `a," ",b` and `a,   ,b`, first, in the middle and last in a row; LF and CR LF. Would catch: a missing value that becomes an empty text, or the other way round.
- What forge wrote comes back: a table with empty texts, spaces, missing values, quotes and line ends, exported as CSV and read as a supplement, gives the same table. The same file read by DuckDB with `allow_quoted_nulls = false` agrees.
- `""` in a column that is no text (a number, a date) is an empty text there too, so it is refused like any text that is no number, naming row and column; the message says that a missing value is written as nothing. An unquoted empty field there is missing, as today.
- A file of one column: forge writes a missing value as an empty line. How an empty line is read today, in one column and in several, the builder looks up; in one column it is a missing value afterwards, and an empty line at the very end of a hand-made file must not become a surprise. Not plain? Then a question.
- A file and inline `rows` with the same cells give the same table. Would catch: the "one asymmetry" that `supplements.md` names today.
- A drip in progress: the fingerprint holds the file's hash, so a file with `""` continues with another meaning. The builder says whether that can happen beside the halt that step 4 brings anyway.

**Moves** nothing: two files ship, `docs/examples/saas-billing/custom_tier.csv` (28 rows with fields left empty, none quoted) and `examples/recipes/supplement-tables/region_code.csv` (no empty field), counted on 30 December. The builder counts again, the member of the published pack included if a copy lies on this machine, and exports both before and after.
**Files:** where a supplement's file is read, its tests, `docs/architecture/supplements.md` (103, 345-347 and what else says that a file cannot carry an empty text), `docs/migrations/csv-empty-texts-and-lengths.md` (45), `docs/recipes/README.md` or the export-config skill where an author reads how to write a supplement. If step 2 or 5 changes one of these files as well, say so before the merge.
**Tests:** the supplement tests under `tests/config` and `tests/exporters`, `tests/recipes`; then `outputs.py` with `saas-billing`.

## Step 12. The README says of a link only what is true of every link

**Afterwards** an author may link to any column of a finished table, unique or not, and no sentence of README or manifest calls the target a key where it may not be one. The page's last decision (the owner, 30 December), the design's "From the rows".

**New:** nothing with a name of its own; something goes. Step 5 built a sentence of the calendar's paragraph that looks at which column a link names (`_calendar_paragraph` in `reading_guide.py`): "names one day" is untrue as well, of `month: dim_date.month`.

**How:** simple. One condition for the whole README, whether a query table declares a link, and then sentences that hold for any target; or none, if a sentence can be found that is as good for today's exports. No look at the data, none at which column is a key.

**Cases** (on hand-built reports)
- `region: dim_customer.region`, `month: dim_date.month`, `day: dim_date.date`, `customer_id` of a table with history, and a link to a real key: every sentence is true of each, read from the top of the README down to the column's own line. Would catch: a learner who is told that `region` is the key of the customers.
- "(one row per version)" stays.
- The paragraph on query tables gives one example, "the number of orders per customer". It says what they can be besides: several tables joined into one, or the latest row for each thing. Would catch: a learner who takes every query table for a summary.
- The manifest: look whether anything there says key of a link's target.
- An export without a query table, and one whose query tables have no link: the README as before.

**Moves** nothing. **Files:** `exporters/companion/reading_guide.py`, `readme.py` if needed, `tests/exporters/companion/`, `docs/architecture/companion-artifacts.md` (310-312).
**Tests:** those of step 5.

## Step 13. The stored results of `test_clean_identity.py`

**Afterwards** the whole suite is green, and it is known what moved in the stored results and why. The suite at d5c75493: 16,257 passed, 2 failed, `test_every_case_matches_its_golden[spanning]` and `[spanning-rejoin]`. In both the cases `drip-*` and `export-*` differ, in all three modes.

**How**
- First the cause, without touching the stored results: write each differing case with `main` and with this branch and compare them file by file. Predicted are the line `"query_tables": null` in the config that a manifest embeds, a drip's fingerprint, and `""` for an empty text in a CSV; no more than that. Say for each case which of them it is.
- Anything else that moves is a defect: stop and report it.
- Only then the stored results are made anew, by the way the test itself provides. If one of the predicted causes hides others behind a digest, show that nothing else moved, by comparing with that cause taken out.

**Tests:** `tests/integration` on the second PC.

---

## Not part of this
- Moving the design into the permanent documents; taking query tables up in a dataset.
- What the page leaves out: protection from counting twice, queries over the raw bundle, source, stream and base exports.

Findings go into `~/.claude/handoffs/warehouse-queries/findings.md`.
