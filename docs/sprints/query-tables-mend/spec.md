# Query tables, mended before they land: the steps

- **What is mended and why:** three findings, "the evaluation", "names" and "versions" below. `python3 ~/.claude/skills/note/cli.py path <name>`, run from this folder, gives the file:
  - the evaluation: `query-tables-evaluated-sound-architecture-two-hidden-dependencies-to-mend-before-landing`, points 1, 2, 6 and 7 only;
  - names: `two-declared-warehouse-tables-may-differ-only-in-upper-and-lower-case`, all of it;
  - versions: `test-forge-and-its-published-data-with-more-than-one-version-of-duckdb`, only "For the next plan".
- **How:** [`docs/architecture/pending/query-tables.md`](../../architecture/pending/query-tables.md), "the design"; what is new in it is marked *mend*. Names and the two imports have no part there: their findings are enough.
- **The owner's page:** `~/.claude/handoffs/warehouse-queries/page.md`. It holds unchanged.
- **How we work:** [`docs/HOW-WE-WORK.md`](../../HOW-WE-WORK.md). The feature was built by [`docs/sprints/query-tables/spec.md`](../query-tables/spec.md); its "What the design missed" is worth reading before a step.

**Decided by the owner, 31 December:** "Let's go with WITH cannot take the name of a published table"; the query's own table counts too. And earlier: "This is a use at your own risk feature." Protection beyond the points here is not wanted: whoever finds another gap writes a finding.

| Step | What | Needs | State | Commit |
|---|---|---|---|---|
| 1 | Forge opens a bundle with DuckDB 1.3 to 1.5 | – | done | d4f57a5a |
| 2 | Planning gets columns, and what they are read from is registered | – | done | d60a2755 |
| 3 | A `WITH` may not take the name of a finished table | – | done | c6c1e17b |
| 4 | An author's query reaches neither the bundle nor an extension | 2, 3 | done | 82b7edda |
| 5 | Two names that differ only in case are one name, everywhere | 3; its last commit 4 | done | 3b2d5720 |
| 6 | What the review of the whole finds, all in one go | 1–5 | done | 5868f5fd |

**Side by side:** 1, 2 and 3; then 4 and 5. Step 5 leaves `exporters/query_tables.py` alone until 4 is merged; what it changes there is its last commit.

## What the design missed

One line each: what, how it was settled, the stage that found it, the stage that could have.

1. **One `WITH` name at two depths, or one used before it is written,** reads differently from DuckDB 1.4 on, with no published name in it. Not refused (a limit in the design); the author page says how to write it (step 3). Found while planning; the evaluation could have.
2. **The search path does not reach `run.main.history` or `duckdb_tables()`.** There the text check stays alone, and the design says so. Found while planning.
3. **Base tables, base and source columns, and a source table against the event log have the fault of "names" too,** and `_EXPORT_META` gets past the check on reserved names. The finding had not looked. In step 5. Found while planning.
4. **Three slips in the design's change:** "before anything is built" was untrue of a portion (describing a table builds what it reads), path and threads have to be put back separately, and "keep it as text" does not fit a function. Mended. Found by the reader of the change; planning could have.
5. **Two ways to a changing or fixed value get past the text check:** `PIVOT … GROUP BY current_date` reads the clock, and a bare `user`, `current_user`, `session_user` or `current_role` gives the database user's name where the table has no such column. Wording for authors, no refusal (owner); the design names it as a limit (step 3). Found by reviewers in another session; the review of the first build could have.
6. **`duckdb.type(…)` opens DuckDB's default connection beside forge's,** 31 more threads once per process. `conn.type(…)` does not. (Step 1.) Found while building; the trial could have.
7. **In `PIVOT … GROUP BY` no table can stand before a column,** so `fact.current_date` does not help there: the page advises to name the column in a subquery first. `current_catalog` gets through there as well. (Step 3.) Found by the builder and the reviewer; whoever found the gap could have.
8. **`init --mode source` cannot propose a pair:** the contract allows only lower-case names of types and kinds. The case is struck from step 5. Found while building; planning could have.
9. **DuckDB folds only the letters A to Z:** `ü` and `Ü` are two tables to it, so forge allows both in a source export. A limit in the texts: they share an index link, and a file where the file system ignores case. (Step 5.) Found by the reviewer; planning could have.
10. **An interrupt that hits the putting back itself** left the path on `temp`, and every later ask of that emit failed, with an error. Putting back is tried twice, and the path goes back to a fixed value. (Step 4.) Found by the builder and the reviewer; the design named the danger and no answer.
11. **Two helper connections beside forge's own** could still load an extension: the one that asks how a type is carried, and the one that casts a config's text. They have the settings too. A bundle column of type `INET`, which the contract does not know, is refused in CSV now; before it came out as a broken value. (Step 4.) Found by the reviewer and the builder; the design's reader could have.
12. **Ties in `mode`, `arg_max` and their like** were known to the design and not told to the author. (Step 6.) Found by the second reader of the whole; step 10 of the first build could have. The first wording of the advice could put together values of two rows; found by the last reviewer.

## What a trial of all five showed

31 December, a rough version of steps 1 to 5 in a throwaway copy, without texts or tests; whole suite on the second PC (16,276 tests):

| DuckDB | Failed | What |
|---|---|---|
| 1.3.2 | 16 | 15 cases hold the rules that steps 3 and 5 replace; one, `test_a_warehouse_table_called_history_hides_nothing`, hands planning a SQL text (step 2) |
| 1.5.6 | 34 | the same 16; 9 cases of `test_a_with_that_reads_the_table_whose_name_it_takes`, whose second half (DuckDB refuses them too) goes in step 3; the nine that step 6 names |

So the reach is small: four test files hold what changes. The type checker passes. All examples: 3,978 outputs, no difference. No example has a query table, so that shows that nothing else moves; what query tables give is held by their tests and the recipe alone.

## For every step

**Has anything moved?** Nothing should, in any step: no shipped config has a pair of names, a `WITH` with a table's name, or an extension. [`outputs.py`](../query-tables/outputs.py) shows it:

```bash
~/.claude/handoffs/warehouse-queries/outputs-there <a new file>          # all examples, about 10 minutes, second PC
diff ~/.claude/handoffs/warehouse-queries/base-outputs/outputs.tsv <the new file>
```

Steps 2 and 4 run all examples; 1 and 5 run `retail ride-sharing-marketplace`; 3 runs none.

**Where things run.** Heavy runs go to the second PC: `~/.claude/handoffs/warehouse-queries/there <command>`, with everything committed; its first lines say how. Here only what takes under a minute, without `-n`. The gate is not needed there. Exit codes 74, 75 and 76 are no test results.
**Another version of DuckDB** needs `UV_NO_SYNC=1`, since tests that call `uv run` put 1.3.2 back; `~/.claude/handoffs/process-3/duckdb-versions-4.sh` shows it. Print the version again at the end of the run. Do not do it in a folder's own `.venv` here.

**`tests/integration`** belongs to every step's tests: seconds, and its stored results show what no part shows. They do not move.
**Texts:** a text that a step makes untrue changes in that step. `docs/architecture/pending/query-tables.md` loses each *mend* mark in the step that builds it.

---

## Step 1. Forge opens a bundle with DuckDB 1.3 to 1.5

**Afterwards** nothing in forge imports `duckdb.functional` or `duckdb.typing` while it runs, and a bundle opens with 1.3.2, 1.4.5 and 1.5.6. The pin `<1.4` stays. "Versions", "For the next plan", first point.

**New:** nothing with a name.

**Known from a trial.** The names as plain text, as the finding proposes, work and do not pass the type checker (3 errors). This does both, and opens a bundle with 1.5.6: `duckdb.type("VARCHAR")` for the types, `cast("PythonUDFType", "arrow")` for the kind, with the import under `TYPE_CHECKING`.

**Cases**
- `register_render_functions` runs where neither module can be imported. Would catch: an import that comes back. By hand: a bundle opens and exports with 1.5.6.
- The functions still take whole columns: `tests/test_sql.py` holds what they return, missing values included. Would catch: the kind lost, so that a function is called row by row.

**Moves** nothing. **Files:** `_sql.py`, `tests/test_sql.py`.
**Tests:** `tests/test_sql.py tests/reader tests/exporters/dimensional/test_columns.py tests/integration`

## Step 2. Planning gets columns, and what they are read from is registered

**Afterwards** the check of the query tables by their columns depends on no number of moments that staging holds. The design's "What planning reads"; the evaluation, 1. An improvement of the structure: every output stays the same.

**New**
- One function that gives a compiled table's columns and registers what the table reads immediately before. Used by the warehouse before it plans; the opening of a playback uses the same one for SQL that reads the bundle.
- `plan_query_tables` takes each table's columns in place of its SQL. `WholeTables` keeps the compiled table as it was before it was stored, in place of its text (`selects` goes).

**Cases**
- With `staging._HELD_HORIZONS` at 1, a playback `window` with a query table answers, and as with 2. Today it is refused: "reads staged relation … which is not registered". `state`, a daily portion and a range as well.
- A table in several parts (the `journey` grain) is described as one SELECT over its parts.
- A supplement and the calendar, stored for the whole life of the emit; a link's target that no query reads.
- On a corrupted bundle a table that is omitted is not described, and each query that reads it is left out with its notice, as today.
- No table is built twice that is built once today, at the ordinary 2. Would catch: a registration that drops a moment the ask still needs. `test_a_query_runs_once_and_on_one_thread` holds it for a full export; a window needs the same.

**Moves** nothing; time and memory of a portion with a query table stay (compare on the second PC, `--exclusive`, both sides in one call).
**Files:** `exporters/query_tables.py`, `exporters/dimensional/warehouse.py`, `whole_tables.py`; `tests/exporters/test_query_tables.py` and `tests/playback/test_shaped_query_tables.py` (one place each calls or wraps `plan_query_tables`), `tests/exporters/dimensional/test_whole_tables.py`; `docs/architecture/dimensional.md` (102-114).
**Tests (heavy):** `tests/exporters/test_query_tables.py tests/exporters/test_query_tables_corrupted.py tests/exporters/dimensional tests/playback/test_shaped_*.py tests/incremental tests/integration`; then all examples. **After the merge of 1, 2 and 3:** `make check`, once.

**Not here:** `WholeTables` as an object filled on the way, and the queries that run inside a count (the evaluation, 3 and 4).

## Step 3. A `WITH` may not take the name of a finished table

**Afterwards** such a query is refused when the config loads, in any upper or lower case, at any depth, whether or not the `WITH` reads the table. The design's "From the text, at load" and decision 8; the evaluation, 7.

**New:** nothing with a name. What falls away: `_Reading.check_with_names`, `_defining`, `_with_reads`, `_circular`. Look whether the set of names hidden at each place can become simpler too, now that a `WITH` name is never a finished table's.

**The message** names the `WITH`, says that DuckDB versions differ over which of the two is meant, and advises another name.

**Cases**
- Each query of the evaluation's table under 7 is refused, the harmless last ones too.
- Each kind of finished table: declared, `dim_date`, a supplement, another query table, the query's own. In another case than the config's. In a subquery, a `UNION`, a `WITH` inside a `WITH`, `AS MATERIALIZED`, `WITH RECURSIVE`.
- The name of a table of the *bundle* that the export does not have (`history`) is an ordinary `WITH` name. Would catch: a rule that refuses more than was decided.
- A subquery's or a table's alias may be a finished table's name (`FROM fact_order AS dim_customer`): all three versions agree (tried).
- The shipped recipe loads.
- Changed with the rule: `test_a_with_name_hides_a_finished_table_where_duckdb_says_so` (what remains of it: names that are no table's), `test_a_with_that_reads_the_table_whose_name_it_takes`, `test_a_with_name_may_be_a_finished_tables` (`tests/exporters/test_query_tables.py`, 384), two rows of `tests/recipes/test_query_table_page.py`.

**The author page** (`docs/recipes/README.md`): the last two rows of "What is refused" become one. Where the page speaks of `WITH`, one sentence more: write each before the part that reads it, and give each name once, for newer DuckDB versions read the rest differently.
Two lines more, and **no check for either** (owner, 31 December: "Maybe wording in the doc for best practices would be better"):
- under "What forge does not refuse": a column whose name SQL also uses for something of its own (`user`, `current_date`) is written with its table, `fact.user`; then a missing column is an error and not a fixed value;
- at the top of "What is refused": forge catches the usual ways to get another answer another time, not every one, and the author answers for the rest.

**Moves** nothing. **Files:** `query_text.py`, `tests/test_query_text.py`, `docs/recipes/README.md` and the two test files above. Step 2 also changes `tests/exporters/test_query_tables.py`, elsewhere in it.
**Tests:** `tests/test_query_text.py tests/config/test_query_tables.py tests/exporters/test_query_tables.py tests/recipes tests/integration`

## Step 4. An author's query reaches neither the bundle nor an extension

**Afterwards** a query that got past the text check with a bundle table's name fails instead of answering, and none can make DuckDB install or load an extension. The design's "What the author's text can reach"; the evaluation, 2 and 6. One cause, two commits.

**New**
- The staged relation's `one_thread` becomes the mark of an author's query and means both, one thread and the search path `temp`; its default stays. One place in `reader/staging.py` sets both and puts both back.
- A way of the reader to describe an author's text under the same setting. Used by `_result_columns`.
- Two settings beside the three in `reader/emit.py`: no installing, no loading. Not configurable.
- Forge's own message for a query that needs an extension: it names the table, the type or function and the extension, says that a query can use only what DuckDB has built in. For a type it advises to keep the value as text; for a function there is no such advice.

**Known from a trial inside forge** (a rough version, thrown away): all author's SQL ran under the path and the bundle's reads did not; path and threads came back after a good query, one refused by its columns and one that failed on a value; `INET` was refused with an empty home folder and with one that held the extension. The design's reader built it a second time, with the same result, an interrupt included.

**Cases**
- A text handed on as if it read nothing (`read_query` replaced in the test): `FROM history`, `FROM main.history`, `FROM records__customer` end in "does not exist", in the description and, handed further, in the run. Today `history` answers.
- Path and threads are what they were, each put back by itself: after a good query, one that fails when described, one that fails on a value, and an interrupt. A read of the bundle on the same connection answers afterwards.
- A query on a query, a table in several parts, a supplement, a warehouse table called `history`: what they read is built from the bundle though the path is set for them. In a full export, a portion, a range, `state` and `window`.
- `INET`, `stem(…)`: refused before anything is written, with an empty home folder and with one that holds the extension, and the folder stays as it was. Do not download in a test: a stand-in file or the two settings asked of the connection will do; say which.
- A misspelt type or function keeps DuckDB's own message and suggestion.
- JSON, time zones and a `COLLATE` go on working, in queries and in forge's own SQL.
- A corrupted bundle: a query that needs an extension is left out with a notice, like every mistake that the columns show.
- A notebook holds the warehouse open under DuckDB's defaults while forge writes the next portion: it works as today (`configured_connection`).

**Moves** nothing. **Files:** `reader/staging.py`, `reader/emit.py`, `exporters/query_tables.py`, `tests/reader/test_staged_relations.py`, `tests/reader/test_open_emit.py`, `tests/exporters/test_query_tables.py`; `docs/architecture/reader.md` (575-612 staged relations, 816-845 settings, 936), `dimensional.md`, `playback.md` ("What open refuses"); one row about extensions in the author page's "What is refused", with its test.
**Tests (heavy):** `tests/reader tests/exporters/test_query_tables.py tests/exporters/test_query_tables_corrupted.py tests/exporters/dimensional tests/playback/test_shaped_*.py tests/incremental tests/recipes tests/writers tests/integration`; then all examples.

## Step 5. Two names that differ only in case are one name, everywhere

**Afterwards** forge refuses two tables of an export, or two columns of a table, whose names differ only in upper and lower case, in warehouse, source and base exports, for CSV and DuckDB alike, and the message names both. "Names".

**An author notices this:** such a config exported to CSV until today. That is meant; the finding says why.

**New:** one helper that finds the first two names that are equal but for case. Used by every check below; a home that both the config and the exporters may import.

| What | Checked in | Today |
|---|---|---|
| declared tables | `config/models.py`, `table_names_unique` | DuckDB export stops in the middle |
| columns of a declared table | `column_names_unique` | the second is called `VALID_TO_1` |
| supplements against each other, tables and `dim_date` | `supplements_names_unique`, `dim_date_name_reserved` | stops in the middle |
| columns of a supplement | `supplement_columns_well_formed` | not tried |
| query tables | `query_tables_names_unique` | right already; takes the helper |
| source tables | the check on `source.tables`; with the event log, and after renaming, `_check_output_collisions` in `source/plan.py` | stops in the middle |
| columns of a source table, after renaming | `_check_output_collisions` | `xid`, `XID_1` (tried) |
| base tables and columns, after renaming | `_check_collisions` in `base/plan.py` | as source (tried) |
| forge's own names, such as `_EXPORT_META` | `exporters/reserved_names.py` | accepted (tried) |

**Left as they are:** topics of a stream (Kafka tells case apart), keys in a stream's or the event log's JSON, `kind_labels`, which are values.

**Cases**
- One for each row, refused for both formats with nothing written, and the nearest pair that is allowed. Would catch: a rule in one mode and not in the other.
- The same name twice, as written, keeps a message that is right for it.
- Every shipped config loads: `docs/examples/`, `examples/recipes/`, the dataset packs. The finding counted 253 files without such a pair; count again.
- What nothing can reach any more goes: the refusal of an ambiguous name in `read_query` with its tests (`test_a_name_that_several_tables_share_but_for_case_is_refused`, `test_a_query_cannot_choose_between_a_table_and_a_supplement`). In the last commit, after step 4: the case of several alike in `query_tables._found`, and `.lower()` where the reserved names are asked.

**Texts:** the limit on index links in `docs/architecture/companion-artifacts.md` (387) goes; the author page's row `name`; what `dimensional.md`, `source.md`, `base.md` and `supplements.md` say of unique names; a page in `docs/migrations/` for an author whose config is newly refused.

**Moves** nothing. **Files:** `config/models.py`, `exporters/reserved_names.py`, `exporters/base/plan.py`, `exporters/source/plan.py`, `query_text.py`, their tests, the texts above; last `exporters/query_tables.py`.
**Tests (heavy):** `tests/config tests/test_query_text.py tests/exporters tests/recipes tests/datasets tests/test_cli_init.py tests/test_cli_export.py tests/integration`

## Step 6. What the review of the whole finds

**The six points,** from the review at 915855c1 (two readers, 5 and 9 points; no wrong output, nothing for the owner). Texts, one message and one line of code; no new refusal.
1. **Ties in `arg_max`, `max_by`, `mode`:** with two equal values the answer depends on the order of rows, so a learner who runs the query again can get another one. `docs/recipes/README.md`, "What forge does not refuse", the row on ties, names them; `_POSITIONAL_AGGREGATES` in `query_text.py` says why they are not in the list.
2. **`exporters/query_tables.py:738` takes the first horizon it finds** and does not say that there is only ever one. Say it there, or pass `None` if that is right by the store's own rule: with it the second reader's 253 tests passed.
3. **`key: [Region, region]`** is refused with `must be distinct: ['region']`. Use the helpers of step 5 like the other checks, both names as written, with the reason (`config/models.py:2772`).
4. **`docs/architecture/notices.md:63`:** the reason in `query-table-left-out` can also be forge's own text (an extension, a bad column name, a `key`).
5. **The design, "No extensions":** true of the connections that read the bundle, run an author's query or cast to a named type; not of `compare` and four helpers, which keep DuckDB's defaults.
6. **`exporters/dimensional/warehouse.py:187` and `:344`** find a table's columns in two ways that have to agree, or a playback opens and then fails. One sentence at each, naming the test that holds it.

**Moves** nothing. **Tests:** `tests/config tests/test_query_text.py tests/exporters/test_query_tables.py tests/exporters/test_query_tables_corrupted.py tests/playback/test_shaped_query_tables.py tests/incremental tests/recipes tests/integration`; for point 2 all examples if code changes.

**How:** `/review-sprint` runs on the merged branch, with its two readers. All that it says is to be fixed before landing is this one step, by one fresh builder; a fresh reviewer looks at those fixes and at nothing else. What that one finds beyond something serious becomes a finding. It is the first time this rule is tried: note in the report what it cost and what it left.

**Then, on that commit, and this is the end:**
- `make check` on the second PC, green, with 1.3.2.
- The whole suite with 1.5.6, no source changed for it. It fails only in tests that hold 1.3.2's own behaviour; the report names each. Expected, from the trial below, are nine:
  - `test_base_relations.py`, `test_replacing_relations_cross_read_binds_physical`: its second half holds that a `WITH` that reads its own name is a circle;
  - `test_conformance_data.py`, `test_null_count_is_right_only_without_pushdown`, and `test_conformance_sql_compare.py`, `test_c6_null_tests_escape_the_pushdown_bug`: a DuckDB bug that is gone;
  - `test_duckdb_memory_settings.py`, `test_sort_larger_than_the_limit_spills_and_completes`: runs out of memory at 10 MiB;
  - `test_query_text.py`, `test_functions_without_a_mark_that_could_read_the_clock_are_known` and `test_a_macro_is_refused_for_what_it_stands_for`: new functions;
  - `test_a_text_nested_too_deeply_is_refused_in_words` (two cases) and `tests/config/test_query_tables.py`, `test_a_text_nested_too_deeply_names_its_table`: 1.5 reads longer queries.
- All examples: an empty `diff`.
- The three findings: what is done in them is ticked, with the commit.

---

## Not part of this
- The evaluation's points 3, 4 and 5; what remains in "versions"; DuckDB 2.0; the upgrade itself.
- Landing, moving the design into the permanent documents, using query tables in a dataset.
- The commits that carry the process texts, `d92e1f0c` and `e3220cd0`: they do not land with the feature.
