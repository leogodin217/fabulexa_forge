"""Tests for query_text: what a query's text says, and what it may not say."""

from __future__ import annotations

import duckdb
import pytest

from fabulexa_forge.query_text import QueryText, evaluation_order, read_query

_FINISHED = ("fact_action", "dim_customer", "dim_date")


def _read(text: str) -> QueryText:
    return read_query(text, _FINISHED)


def _refusal(text: str) -> str:
    with pytest.raises(ValueError) as caught:
        _read(text)
    return str(caught.value)


# ---------------------------------------------------------------------------
# Each rule: a text it refuses, and the nearest one that is allowed
# ---------------------------------------------------------------------------

_RULES = [
    # (refused, a piece of the message, allowed)
    ("SELECT random() AS r", "random()", "SELECT round(1.5) AS r"),
    ("SELECT uuid() AS r", "uuid()", "SELECT md5('x') AS r"),
    ("SELECT now() AS r", "now()", "SELECT today FROM fact_action"),
    ("SELECT today() AS r", "today()", "SELECT today AS r FROM fact_action"),
    ("SELECT main.RANDOM() AS r", "random()", "SELECT main.abs(1) AS r"),
    (
        "SELECT list_transform([1], x -> x + random()) AS r",
        "random()",
        "SELECT list_transform([1], x -> x + 1) AS r",
    ),
    (
        "SELECT * REPLACE (now() AS a) FROM fact_action",
        "now()",
        "SELECT * REPLACE (upper(a) AS a) FROM fact_action",
    ),
    (
        "SELECT current_date AS r FROM fact_action",
        "table.current_date",
        "SELECT fact_action.current_date AS r FROM fact_action",
    ),
    (
        'SELECT a FROM fact_action ORDER BY "CURRENT_TIMESTAMP"',
        "table.current_timestamp",
        "SELECT a FROM fact_action f ORDER BY f.current_timestamp",
    ),
    ("SELECT localtime AS r", "clock", "SELECT TIME '10:00' AS r"),
    ("SELECT localtimestamp AS r", "clock", "SELECT TIMESTAMP '2024-01-01' AS r"),
    ("SELECT current_time AS r", "clock", "SELECT 1 AS current_time"),
    ("SELECT current_catalog AS r", "open database", "SELECT current_user AS r"),
    ("SELECT current_schema AS r", "open database", "SELECT 'main' AS r"),
    ("SELECT current_localtime() AS r", "current_localtime()", "SELECT pi() AS r"),
    ("SELECT current_localtimestamp() AS r", "current_localtimestamp()", "SELECT 1"),
    ("SELECT current_setting('threads') AS r", "current_setting()", "SELECT 1"),
    (
        "SELECT age(ts) AS r FROM fact_action",
        "age(later, x)",
        "SELECT age(TIMESTAMP '2024-01-01', ts) AS r FROM fact_action",
    ),
    (
        "SELECT ts.age() AS r FROM fact_action",
        "age(later, x)",
        "SELECT ts.age(started) AS r FROM fact_action",
    ),
    (
        "SELECT fact_action.ts.age() AS r FROM fact_action",
        "age(later, x)",
        "SELECT main.age(ts, started) AS r FROM fact_action",
    ),
    (
        "SELECT main.age(ts) AS r FROM fact_action",
        "age(later, x)",
        "SELECT ts.year() AS r FROM fact_action",
    ),
    (
        "SELECT f.main.age() AS r FROM fact_action f",
        "age(later, x)",
        "SELECT f.main.age(ts) AS r FROM fact_action f",
    ),
    (
        "SELECT system.main.age(ts) AS r FROM fact_action",
        "age(later, x)",
        "SELECT system.main.age(ts, started) AS r FROM fact_action",
    ),
    (
        "SELECT a.first() AS r FROM fact_action",
        "first()",
        "SELECT a.max() AS r FROM fact_action",
    ),
    (
        "SELECT a FROM fact_action ORDER BY NULL LIMIT 5",
        "tells them apart",
        "SELECT a FROM fact_action ORDER BY 1 LIMIT 5",
    ),
    (
        "SELECT a FROM fact_action ORDER BY 1 + 0 LIMIT 5",
        "tells them apart",
        "SELECT a FROM fact_action ORDER BY ALL LIMIT 5",
    ),
    (
        "SELECT DISTINCT ON (a) a, b FROM fact_action ORDER BY 'a'",
        "tells them apart",
        "SELECT DISTINCT ON (a) a, b FROM fact_action ORDER BY 1, 2",
    ),
    (
        "SELECT a FROM fact_action UNION SELECT a FROM dim_date ORDER BY NULL LIMIT 1",
        "tells them apart",
        "SELECT a FROM fact_action UNION SELECT a FROM dim_date ORDER BY 1 LIMIT 1",
    ),
    (
        "SELECT * FROM (SELECT a FROM fact_action LIMIT 1) WHERE EXISTS (FROM dim_date)",
        "LIMIT",
        "SELECT a FROM fact_action WHERE NOT EXISTS (SELECT 1 FROM dim_date LIMIT 1)",
    ),
    (
        "SELECT a FROM fact_action WHERE EXISTS (FROM dim_date LIMIT (FROM history))",
        "'history'",
        "SELECT a FROM fact_action WHERE EXISTS (FROM dim_date LIMIT 1)",
    ),
    (
        "SELECT * FROM fact_action USING SAMPLE 10",
        "sample",
        "SELECT * FROM fact_action",
    ),
    (
        "SELECT * FROM fact_action TABLESAMPLE 10%",
        "sample",
        "SELECT * FROM fact_action",
    ),
    (
        "SELECT * FROM (SELECT 1 AS a) TABLESAMPLE 10%",
        "sample",
        "SELECT * FROM (SELECT 1 AS a)",
    ),
    (
        "SELECT a FROM fact_action LIMIT 3",
        "LIMIT",
        "SELECT a FROM fact_action ORDER BY a LIMIT 3",
    ),
    (
        "SELECT a FROM fact_action LIMIT 10%",
        "LIMIT",
        "SELECT a FROM fact_action ORDER BY a LIMIT 10%",
    ),
    (
        "SELECT a FROM fact_action OFFSET 3",
        "OFFSET",
        "SELECT a FROM fact_action ORDER BY a OFFSET 3",
    ),
    (
        "SELECT * FROM (SELECT a FROM fact_action ORDER BY a) LIMIT 3",
        "LIMIT",
        "SELECT * FROM (SELECT a FROM fact_action ORDER BY a LIMIT 3)",
    ),
    (
        "SELECT a FROM fact_action UNION SELECT a FROM dim_customer LIMIT 3",
        "LIMIT",
        "SELECT a FROM fact_action UNION SELECT a FROM dim_customer ORDER BY a LIMIT 3",
    ),
    (
        "SELECT DISTINCT ON (a) a, b FROM fact_action",
        "DISTINCT ON",
        "SELECT DISTINCT ON (a) a, b FROM fact_action ORDER BY a, b",
    ),
    (
        "SELECT DISTINCT ON (a) a, b FROM fact_action",
        "DISTINCT ON",
        "SELECT DISTINCT a, b FROM fact_action",
    ),
    (
        "SELECT rowid AS r FROM fact_action",
        "rowid",
        "SELECT row_number() OVER (ORDER BY a) AS rowid FROM fact_action",
    ),
    (
        "SELECT f.RowId AS r FROM fact_action f",
        "rowid",
        "SELECT f.row_id AS r FROM fact_action f",
    ),
    (
        "SELECT * FROM fact_action POSITIONAL JOIN dim_customer",
        "POSITIONAL JOIN",
        "SELECT * FROM fact_action JOIN dim_customer USING (a)",
    ),
    (
        "SELECT sum(a) OVER (ROWS 2 PRECEDING) AS r FROM fact_action",
        "ROWS",
        "SELECT sum(a) OVER (ORDER BY b ROWS 2 PRECEDING) AS r FROM fact_action",
    ),
    (
        "SELECT sum(a) OVER (ROWS UNBOUNDED PRECEDING) AS r FROM fact_action",
        "ROWS",
        "SELECT sum(a) OVER (PARTITION BY b) AS r FROM fact_action",
    ),
    (
        "SELECT lag(a) OVER w AS r FROM fact_action WINDOW w AS (PARTITION BY b)",
        "lag()",
        "SELECT lag(a) OVER w AS r FROM fact_action WINDOW w AS (ORDER BY b)",
    ),
    (
        "SELECT list(a) OVER (PARTITION BY b) AS r FROM fact_action",
        "list()",
        "SELECT list(a ORDER BY a) OVER (PARTITION BY b) AS r FROM fact_action",
    ),
    (
        "SELECT ARRAY(SELECT a FROM dim_customer) AS r",
        "ARRAY(SELECT x … ORDER BY y)",
        "SELECT ARRAY(SELECT a FROM dim_customer ORDER BY a) AS r",
    ),
    (
        "SELECT list_sort(list(first(a))) AS r FROM fact_action",
        "first()",
        "SELECT list_sort(list(a)) AS r FROM fact_action",
    ),
    (
        "SELECT list_sort(list(a), any_value(b)) AS r FROM fact_action",
        "any_value()",
        "SELECT list_reverse_sort(array_agg(a)) AS r FROM fact_action",
    ),
    (
        "SELECT json_group_array(a) AS r FROM fact_action",
        "to_json",
        "SELECT to_json(list(a ORDER BY a)) AS r FROM fact_action",
    ),
    (
        "SELECT approx_quantile(a, 0.5) AS r FROM fact_action",
        "quantile_cont",
        "SELECT quantile_cont(a, 0.5) AS r FROM fact_action",
    ),
    (
        "SELECT reservoir_quantile(a, 0.5) AS r FROM fact_action",
        "quantile_cont",
        "SELECT median(a) AS r FROM fact_action",
    ),
    (
        "SELECT approx_top_k(a, 3) AS r FROM fact_action",
        "count per value",
        "SELECT approx_count_distinct(a) AS r FROM fact_action",
    ),
    (
        "WITH RECURSIVE r(a, b) USING KEY (a) AS"
        " (SELECT a, b FROM fact_action UNION SELECT a, b + 1 FROM r WHERE b < 3)"
        " SELECT * FROM r",
        "USING KEY",
        "WITH RECURSIVE r(a, b) AS"
        " (SELECT a, b FROM fact_action UNION SELECT a, b + 1 FROM r WHERE b < 3)"
        " SELECT * FROM r",
    ),
    (
        "SELECT a FROM fact_action WHERE a > $1",
        "parameter",
        "SELECT a FROM fact_action WHERE a > 1",
    ),
    # What may stand in FROM
    ("DESCRIBE fact_action", "SELECT", "FROM fact_action"),
    ("SUMMARIZE fact_action", "SELECT", "TABLE fact_action"),
    ("SHOW TABLES", "SELECT", "VALUES (1, 2), (3, 4)"),
    ("SELECT * FROM (DESCRIBE fact_action)", "SELECT", "SELECT * FROM (VALUES (1))"),
    ("FROM 'file.csv'", "'file.csv'", "FROM dim_customer"),
    ("FROM read_csv('file.csv')", "read_csv()", "FROM range(3)"),
    ("FROM duckdb_tables()", "duckdb_tables()", "FROM generate_series(1, 3)"),
    ("FROM query('SELECT 1')", "query()", "FROM unnest([1, 2])"),
    (
        "FROM query_table('fact_action')",
        "query_table()",
        "SELECT j.* FROM fact_action f, json_each(f.a) j",
    ),
    (
        "FROM histogram(fact_action, a)",
        "histogram()",
        "SELECT histogram(a) FROM dim_date",
    ),
    ("FROM main.history", "'main.history'", "FROM fact_action"),
    ("FROM main.fact_action", "'main.fact_action'", "FROM fact_action"),
    ("FROM history", "'history'", "FROM dim_date"),
    ("FROM information_schema.tables", "'information_schema.tables'", "FROM dim_date"),
    (
        "SELECT (SELECT max(x) FROM history) AS r FROM fact_action",
        "'history'",
        "SELECT (SELECT max(x) FROM dim_date) AS r FROM fact_action",
    ),
    (
        "SELECT a FROM fact_action WHERE a IN (FROM history)",
        "'history'",
        "SELECT a FROM fact_action WHERE a IN (FROM dim_customer)",
    ),
    (
        "PIVOT fact_action ON a USING sum(b)",
        "does not list its values",
        "PIVOT fact_action ON a IN ('x', 'y') USING sum(b)",
    ),
    (
        "SELECT * FROM (PIVOT fact_action ON a USING sum(b))",
        "does not list its values",
        "SELECT * FROM fact_action PIVOT (sum(b) FOR a IN ('x', 'y'))",
    ),
    (
        "PIVOT fact_action ON a IN (SELECT a FROM dim_customer) USING sum(b)",
        "does not list its values",
        "UNPIVOT fact_action ON a, b INTO NAME n VALUE v",
    ),
    (
        "PIVOT fact_action ON a IN some_type USING sum(b)",
        "'some_type'",
        "UNPIVOT fact_action ON COLUMNS(* EXCLUDE (a)) INTO NAME n VALUE v",
    ),
    (
        "PIVOT history ON a IN ('x') USING sum(b)",
        "'history'",
        "PIVOT dim_date ON a IN ('x') USING sum(b)",
    ),
    (
        "PIVOT fact_action ON a IN ('x') USING first(b)",
        "first()",
        "PIVOT fact_action ON a IN ('x') USING first(b ORDER BY b)",
    ),
    # One SELECT
    ("SELECT 1; SELECT 2", "2 statements", "SELECT 1;"),
    ("INSERT INTO dim_customer VALUES (1)", "not a SELECT", "SELECT 1"),
    ("CREATE TABLE a AS SELECT 1", "not a SELECT", "WITH a AS (SELECT 1) FROM a"),
    ("PRAGMA version", "not a SELECT", "SELECT version()"),
    ("", "empty", "SELECT 1"),
    ("-- nothing yet", "empty", "SELECT 1 -- something"),
]


@pytest.mark.parametrize(("refused", "says", "allowed"), _RULES)
def test_each_rule_refuses_its_case_and_allows_the_nearest(
    refused: str, says: str, allowed: str
) -> None:
    """Would catch a rule that lets its case through, and one so wide that an
    ordinary query is refused."""
    assert says in _refusal(refused)
    _read(allowed)


@pytest.mark.parametrize(
    "name",
    ["first", "last", "any_value", "arbitrary", "list", "array_agg"]
    + ["string_agg", "group_concat", "listagg"],
)
def test_an_aggregate_by_position_needs_an_order_inside(name: str) -> None:
    """Each aggregate that takes rows as they come is refused, plain, DISTINCT and
    over an unordered window, and allowed with an ORDER BY inside."""
    for call in (
        f"{name}(a)",
        f"{name}(DISTINCT a)",
        f"{name}(a) FILTER (WHERE b)",
        f"{name}(a) OVER (PARTITION BY b)",
    ):
        assert f"{name}()" in _refusal(f"SELECT {call} AS r FROM fact_action")
    # DuckDB rewrites some of these before anybody sees them.
    for order in ("b", "a", "a DESC", "a NULLS LAST", "a, b"):
        _read(f"SELECT {name}(a ORDER BY {order}) AS r FROM fact_action")
        _read(f"SELECT {name}(DISTINCT a ORDER BY {order}) AS r FROM fact_action")
    _read(f"SELECT {name}(a) OVER (ORDER BY b) AS r FROM fact_action")


@pytest.mark.parametrize(
    "call",
    ["row_number()", "ntile(3)", "lag(a)", "lead(a)", "first_value(a)"]
    + ["last_value(a)", "nth_value(a, 2)"],
)
def test_a_window_function_by_position_needs_an_order(call: str) -> None:
    """Each window function that counts by position needs the window's order."""
    assert "OVER (ORDER BY y)" in _refusal(f"SELECT {call} OVER () FROM fact_action")
    _read(f"SELECT {call} OVER (PARTITION BY b ORDER BY a) FROM fact_action")


@pytest.mark.parametrize(
    "order",
    ["1", "NULL", "'a'", "1 + 1", "1::BIGINT", "abs(-1)", "'a' || 'b'"]
    + ["CASE WHEN true THEN 1 END", "(SELECT NULL)"],
)
@pytest.mark.parametrize(
    "call",
    [
        "row_number() OVER (ORDER BY {})",
        "lag(a) OVER (PARTITION BY b ORDER BY {})",
        "first(a) OVER (ORDER BY {})",
        "list(a ORDER BY {}) OVER ()",
        "sum(a) OVER (ORDER BY {} ROWS 2 PRECEDING)",
        "first(a ORDER BY {})",
        "list(a ORDER BY {})",
        "string_agg(a, ',' ORDER BY {})",
    ],
)
def test_an_order_by_fixed_values_alone_is_no_order(call: str, order: str) -> None:
    """An author reads `ORDER BY 1` as the first column; inside a call it is the
    number, the same for every row. Would catch a numbering that follows the rows
    as they come."""
    refusal = _refusal(f"SELECT {call.format(order)} AS r FROM fact_action")
    assert "here it is the number 1" in refusal
    _read(f"SELECT {call.format(order + ', b')} AS r FROM fact_action")
    _read(f"SELECT {call.format('b % 7')} AS r FROM fact_action")


@pytest.mark.parametrize(
    "order",
    ["count(*) DESC", "count(*) + 1", "sum(1)", "max(b)", "a.round(2)", "a.epoch()"]
    + ["f.a.round(2)", "f.main.abs()", "nullif(a, 0)", "coalesce(a, 1)", "a::DATE"]
    + ["CASE WHEN b THEN 1 END", "rank() OVER (ORDER BY b)", "NULL, count(*)"]
    + ["(SELECT max(b) FROM dim_customer d WHERE d.a = f.a)"],
)
def test_an_order_by_anything_that_may_differ_is_an_order(order: str) -> None:
    """Would catch a top 10 by `count(*)` that is refused or, without its LIMIT,
    handed on as unordered, so that the author's order is lost."""
    query = f"SELECT a FROM fact_action f GROUP BY a ORDER BY {order}"
    assert _read(query).ordered
    _read(f"{query} LIMIT 10")
    if "OVER" in order:
        return  # neither a window nor an aggregate takes one inside
    _read(f"SELECT row_number() OVER (ORDER BY {order}) FROM fact_action f GROUP BY a")
    rows = f"SELECT sum(a) OVER (ORDER BY {order} ROWS UNBOUNDED PRECEDING)"
    _read(f"{rows} FROM fact_action f GROUP BY a")
    _read(f"SELECT first(a ORDER BY {order}) FROM fact_action f")


# ---------------------------------------------------------------------------
# The lists of functions, held against the DuckDB that runs
# ---------------------------------------------------------------------------


def _function_names(where: str) -> set[str]:
    with duckdb.connect(":memory:") as conn:
        rows = conn.execute(
            f"SELECT DISTINCT function_name FROM duckdb_functions() WHERE {where}"
        ).fetchall()
    return {name for (name,) in rows}


_ORDINARY_CALLS = [
    "nullif(a, 0)",
    "split_part(a, '-', 1)",
    "date_trunc('month', a)",
    "round(a, 2)",
    "coalesce(a, b)",
    "date_diff('day', a, b)",
    "strftime(a, '%Y-%m')",
    "extract(year FROM a)",
    "count(*)",
    "count(DISTINCT a)",
    "count(*) FILTER (WHERE a = 'x')",
    "sum(a)::BIGINT",
    "avg(a)",
    "min(a)",
    "arg_max(a, b)",
    "mode(a)",
    "stddev(a)",
    "wavg(a, b)",
    "rank() OVER ()",
    "sum(a) OVER (ORDER BY b)",
    "array_to_string(['a'], ',')",
    "regexp_replace(a, 'x', 'y')",
    "TRY(a::JSON)",
    "CASE WHEN a THEN 1 END",
]


@pytest.mark.parametrize("call", _ORDINARY_CALLS)
def test_an_ordinary_call_is_allowed(call: str) -> None:
    """Would catch a list that refuses what every author writes: macros carry no
    mark in DuckDB, `nullif` and `split_part` among them."""
    _read(f"SELECT {call} AS r FROM fact_action")


def test_every_function_duckdb_marks_as_changing_is_refused() -> None:
    """Would catch a mark that DuckDB renames."""
    marked = _function_names("stability IN ('VOLATILE', 'CONSISTENT_WITHIN_QUERY')")
    assert {"random", "now", "current_date", "nextval"} <= marked
    for name in marked:
        assert f"{name}() gives another answer" in _refusal(f'SELECT "{name}"()')


def test_functions_without_a_mark_that_could_read_the_clock_are_known() -> None:
    """The functions DuckDB marks as always the same, but which take nothing, or
    take one value and give a time or a length: a new one in a DuckDB release fails
    here, and somebody looks whether it reads the clock."""
    consistent = "function_type = 'scalar' AND stability = 'CONSISTENT'"
    nothing = _function_names(f"{consistent} AND len(parameters) = 0")
    # Functions of any number of arguments show up here too, with none.
    of_values = {name for name in nothing if name.startswith(("list_", "array_"))}
    of_values |= {name for name in nothing if name.startswith(("map", "struct_"))}
    of_values |= {"+", "add", "json_array", "json_merge_patch", "json_object"}
    of_values |= {"json_quote", "row", "row_to_json", "to_json", "union_value"}
    of_values |= {"unpivot_list"}
    assert nothing - of_values == {
        "current_localtime",
        "current_localtimestamp",
        "pi",
        "version",
    }
    one = _function_names(
        f"{consistent} AND len(parameters) = 1 AND (return_type LIKE 'TIME%'"
        " OR return_type IN ('DATE', 'INTERVAL'))"
    )
    lengths = {name for name in one if name.startswith("to_")}
    assert one - lengths == {
        "-",
        "age",
        "epoch_ms",
        "last_day",
        "make_date",
        "make_timestamp",
        "make_timestamp_ns",
        "make_timestamptz",
        "normalized_interval",
        "subtract",
        "uuid_extract_timestamp",
    }


def test_a_macro_is_refused_for_what_it_stands_for() -> None:
    """DuckDB marks none of its macros, so each is read: those that call the clock,
    read the catalog or join texts with no order are refused, the others allowed."""
    refused = set()
    for name in _function_names("function_type = 'macro'"):
        try:
            _read(f'SELECT "{name}"(a) FROM fact_action')
        except ValueError:
            refused.add(name)
    assert refused == {
        "current_catalog",
        "current_database",
        "current_query",
        "current_schema",
        "current_schemas",
        "format_type",
        "get_block_size",
        "json_group_array",
        "json_group_object",
        "json_group_structure",
        "pg_conf_load_time",
        "pg_get_constraintdef",
        "pg_get_viewdef",
        "pg_postmaster_start_time",
    }


def test_every_bare_word_duckdb_answers_itself_is_refused_or_constant() -> None:
    """A word that DuckDB answers where no table has such a column reads the clock
    or the session, but for the user's names, which are the same everywhere."""
    words = _function_names("true") | {"localtime", "localtimestamp"}
    words |= {"current_time", "current_timestamp"}
    answered = set()
    with duckdb.connect(":memory:") as conn:
        for word in words:
            try:
                conn.execute(f'SELECT "{word}"')
            except duckdb.Error:
                continue
            answered.add(word)
    same = {"current_role", "current_user", "session_user", "user"}
    assert {"current_date", "current_timestamp"} <= answered
    for word in answered - same:
        assert f"table.{word}" in _refusal(f'SELECT "{word}"')


# ---------------------------------------------------------------------------
# What is read
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "reads"),
    [
        ("SELECT a FROM FACT_Action", ("fact_action",)),
        ("SELECT 1 AS a", ()),
        ("VALUES (1)", ()),
        (
            "SELECT * FROM dim_customer c JOIN fact_action f USING (a), dim_date"
            " WHERE a IN (SELECT a FROM fact_action)",
            ("dim_customer", "fact_action", "dim_date"),
        ),
        ("WITH a AS (FROM fact_action) SELECT * FROM a", ("fact_action",)),
        ("WITH A AS (FROM fact_action) SELECT * FROM a", ("fact_action",)),
        # DuckDB 1.4 reads these two otherwise. No finished table's name is taken, so
        # they are allowed, and the author page advises against them.
        ("WITH a AS (FROM z), z AS (FROM fact_action) FROM a", ("fact_action",)),
        (
            "WITH z AS (FROM fact_action), a AS (FROM z)"
            " FROM (WITH z AS (FROM dim_customer) FROM a)",
            ("fact_action", "dim_customer"),
        ),
    ],
)
def test_reads_names_each_finished_table_once_as_the_config_spells_it(
    text: str, reads: tuple[str, ...]
) -> None:
    assert _read(text).reads == reads


_WITH_QUERIES = [
    # (text, what it gives where `t` and `b` are finished tables and `raw` is a table
    # of the bundle alone)
    ("WITH raw AS (SELECT 'own' AS v) FROM raw", {"own"}),
    ("WITH RAW AS (SELECT 'own' AS v), a AS (FROM raw) FROM a", {"own"}),
    ("WITH raw AS (FROM t) SELECT (SELECT max(v) FROM raw) AS v", {"finished t"}),
    ("FROM t UNION ALL (WITH raw AS (FROM b) FROM raw)", {"finished t", "finished b"}),
    ("WITH a AS (WITH raw AS (FROM b) FROM raw) FROM a", {"finished b"}),
    # Inside itself a name is the outer WITH's, if there is one.
    (
        "WITH raw AS (SELECT 'outer' AS v) FROM"
        " (WITH raw AS (SELECT v || '?' AS v FROM raw) FROM raw)",
        {"outer?"},
    ),
    (
        "WITH RECURSIVE raw AS (FROM t UNION"
        " SELECT v || 'x' FROM raw WHERE length(v) < 11) FROM raw",
        {"finished t", "finished tx"},
    ),
    (
        "WITH a AS MATERIALIZED (FROM t), raw AS MATERIALIZED (FROM b)"
        " FROM a UNION FROM raw",
        {"finished t", "finished b"},
    ),
    # An alias is no WITH: a finished table's name is free for one.
    ("SELECT t.v FROM b AS t", {"finished b"}),
    ("SELECT t.v FROM (FROM b) AS t", {"finished b"}),
    ("SELECT t.v || ', ' || x.v AS v FROM b AS t, t AS x", {"finished b, finished t"}),
]


@pytest.mark.parametrize(("text", "gives"), _WITH_QUERIES)
def test_a_with_name_that_is_no_finished_tables_is_the_querys_own(
    text: str, gives: set[str]
) -> None:
    """Run with only the tables that `reads` names put in front of it, beside raw
    tables of the same names. Would catch a missed read, where the query silently
    reads the bundle's own table, and a rule that refuses the names of the bundle."""
    query = read_query(text, ["t", "b"])
    with duckdb.connect(":memory:") as conn:
        for name in ("t", "b", "raw"):
            conn.execute(f"CREATE TABLE {name} AS SELECT 'raw' AS v")
        for name in ("t", "b"):
            conn.execute(f"CREATE TABLE s_{name} AS SELECT 'finished {name}' AS v")
        front = ", ".join(f"{name} AS (FROM s_{name})" for name in query.reads)
        start = f"WITH {front} " if front else ""
        rows = conn.execute(f"{start}SELECT * FROM (\n{query.select})").fetchall()
        # And whoever has the published tables can run the text as it stands.
        for name in ("t", "b"):
            conn.execute(f"CREATE OR REPLACE TABLE {name} AS FROM s_{name}")
        by_hand = conn.execute(text).fetchall()
    assert {value for (value,) in rows} == gives
    assert {value for (value,) in by_hand} == gives


@pytest.mark.parametrize(
    "text",
    [
        "WITH raw AS (FROM raw) FROM raw",
        "WITH RECURSIVE raw AS (FROM raw UNION SELECT v FROM raw) FROM raw",
        "FROM raw UNION ALL (WITH raw AS (FROM t) FROM raw)",
        "WITH a AS (WITH raw AS (FROM t) FROM raw) FROM raw",
        "SELECT * FROM (WITH raw AS (FROM t) FROM raw) AS a, raw",
    ],
)
def test_a_with_name_counts_only_where_it_can_be_read(text: str) -> None:
    """Inside itself and outside of its query the name is the bundle's table. Would
    catch one set of names for the whole text."""
    with pytest.raises(ValueError, match="^reads 'raw'; a query reads the finished"):
        read_query(text, ["t", "b"])


@pytest.mark.parametrize(
    "text",
    [
        # DuckDB 1.3 answers these from the WITH, 1.4 and 1.5 from the table.
        "WITH a AS (FROM b), b AS (SELECT 'own' AS v) FROM a",
        "WITH RECURSIVE a AS (FROM b), b AS (SELECT 'own' AS v) FROM a",
        "WITH a AS MATERIALIZED (FROM b), b AS MATERIALIZED (SELECT 'own' AS v) FROM a",
        "WITH a AS (FROM B), b AS (SELECT 'own' AS v) FROM a",
        "WITH a AS (SELECT (SELECT max(v) FROM b) AS v), b AS (SELECT 'own' AS v)"
        " FROM a",
        "WITH a AS (WITH c AS (FROM b) FROM c), b AS (SELECT 'own' AS v) FROM a",
        "WITH a AS (FROM b) FROM (WITH b AS (SELECT 'own' AS v) FROM a)",
        # DuckDB 1.3 calls these a circle.
        "WITH a AS (FROM b), b AS (FROM a) FROM b",
        "WITH b AS (FROM b) FROM b",
        # All of them agree on these.
        "WITH b AS (SELECT 'own' AS v) FROM b",
        "WITH b AS (SELECT 'own' AS v), a AS (FROM b) FROM a",
        "WITH RECURSIVE b AS (SELECT 'r' AS v UNION"
        " SELECT v || 'x' FROM b WHERE length(v) < 3) FROM b",
        # Nothing reads it.
        "WITH b AS (SELECT 1) FROM t",
        # Deeper in.
        "FROM t UNION ALL (WITH b AS (SELECT 'own' AS v) FROM b)",
        "WITH a AS (WITH b AS (FROM t) FROM b) FROM a",
        "SELECT v FROM t WHERE EXISTS (WITH b AS (SELECT 1) FROM b)",
        "SELECT (WITH b AS (SELECT 1 AS v) FROM b) AS v FROM t",
        "SELECT v FROM t ORDER BY (WITH b AS (SELECT 1 AS v) FROM b)",
        "SELECT list_sort(list((WITH b AS (SELECT 1 AS v) FROM b))) AS v FROM t",
        "WITH b AS (FROM t) PIVOT b ON v IN ('x') USING count(*)",
    ],
)
def test_a_with_may_not_take_a_finished_tables_name(text: str) -> None:
    """Would catch a query that answers otherwise in another version of DuckDB, and a
    place in a query that the rule does not reach."""
    with pytest.raises(ValueError) as caught:
        read_query(text, ["t", "b"])
    assert str(caught.value) == (
        "WITH b takes the name of the finished table 'b', and DuckDB versions differ"
        " over which of the two is meant; give the WITH another name"
    )


def test_a_with_name_in_another_case_is_told_beside_the_tables() -> None:
    refusal = _refusal("WITH FACT_Action AS (FROM dim_customer) FROM fact_action")
    assert "WITH FACT_Action takes the name of the finished table 'fact_action'" in (
        refusal
    )


# ---------------------------------------------------------------------------
# The order at the end, and the text handed on
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "ordered"),
    [
        ("SELECT a FROM fact_action", False),
        ("SELECT a FROM fact_action ORDER BY a", True),
        ("SELECT a FROM fact_action ORDER BY ALL", True),
        ("SELECT a FROM fact_action ORDER BY 1", True),
        ("SELECT a FROM fact_action ORDER BY NULL", False),
        ("(SELECT a FROM fact_action ORDER BY a)", True),
        ("WITH x AS (FROM fact_action ORDER BY a) FROM x", False),
        ("WITH x AS (FROM fact_action) FROM x ORDER BY a", True),
        ("WITH x AS MATERIALIZED (FROM fact_action) FROM x ORDER BY a", True),
        ("WITH x AS MATERIALIZED (FROM fact_action ORDER BY a) FROM x", False),
        ("SELECT * FROM (FROM fact_action ORDER BY a)", False),
        ("FROM fact_action UNION FROM dim_customer ORDER BY a", True),
        ("(FROM fact_action ORDER BY a) UNION ALL FROM dim_customer", False),
        ("SELECT list(a ORDER BY a) AS r FROM fact_action", False),
        ("SELECT rank() OVER (ORDER BY a) AS r FROM fact_action", False),
    ],
)
def test_only_the_outermost_order_counts(text: str, ordered: bool) -> None:
    """Would catch a table left unordered because a subquery had an ORDER BY."""
    assert _read(text).ordered is ordered


@pytest.mark.parametrize(
    "text",
    [
        "SELECT ';' AS a, 'é' AS b; -- done",
        "SELECT ';' AS a, 'é' AS b -- done",
        "SELECT ';' AS a, 'é' AS b /* ; */ ; ;",
        "-- first; then\nSELECT ';' AS a, $$é$$ AS b;\n\n",
        "; SELECT ';' AS a, 'é' AS b",
    ],
)
def test_the_text_handed_on_stands_inside_brackets(text: str) -> None:
    """A semicolon or a comment at the end is allowed, and what stands in a string
    is left alone."""
    select = _read(text).select
    assert duckdb.sql(f"SELECT * FROM ({select})").fetchall() == [(";", "é")]
    assert select.split("\n")[0].rstrip() == text.split("\n")[0].replace(
        "; -- done", "  -- done"
    ).replace("*/ ; ;", "*/").replace("; SELECT", "  SELECT")


def test_a_text_that_does_not_parse_names_the_authors_line() -> None:
    """The line counts from the author's first, characters beyond ASCII before it."""
    text = "SELECT 'éééééééééé' AS a,\n       count(*) AS n\nFORM fact_action"
    assert _refusal(text) == 'line 3: syntax error at or near "FORM"'


def test_a_name_that_is_no_table_is_answered_with_those_that_are() -> None:
    assert _refusal("FROM fact_actions") == (
        "reads 'fact_actions'; a query reads the finished tables of this export by"
        " name: fact_action, dim_customer, dim_date"
    )


@pytest.mark.parametrize("read", ["fact", "Fact", "FACT"])
def test_a_name_that_several_tables_share_but_for_case_is_refused(read: str) -> None:
    """Would catch a query that silently reads the later of two tables. A query
    that names neither is not concerned."""
    finished = ["fact", "Fact", "dim"]
    with pytest.raises(ValueError, match="could be any of 'fact', 'Fact'"):
        read_query(f"SELECT * FROM {read}", finished)
    assert read_query("SELECT * FROM Dim", finished).reads == ("dim",)


@pytest.mark.parametrize("times", [450, 1_500])
@pytest.mark.parametrize(
    ("piece", "between"), [("SELECT 1 AS a", " UNION ALL "), ("'a'", " || ")]
)
def test_a_text_nested_too_deeply_is_refused_in_words(
    times: int, piece: str, between: str
) -> None:
    """Python's limit and, further on, DuckDB's own end in the same refusal, not in
    a traceback or in a DuckDB setting that the author cannot change."""
    text = between.join([piece] * times)
    refusal = _refusal(text if piece.startswith("SELECT") else f"SELECT {text}")
    assert refusal.startswith("the query is nested too deeply to be read")
    rows = ", ".join(["(1)"] * times)
    _read(f"SELECT * FROM (VALUES {rows}) v(a)")


# ---------------------------------------------------------------------------
# evaluation_order
# ---------------------------------------------------------------------------


def test_each_query_comes_after_those_it_reads() -> None:
    """The config's order is free; it decides only where nothing else does."""
    reads = {"c": ["b", "fact"], "a": ["fact"], "b": ["a"], "d": []}
    assert evaluation_order(reads) == ("a", "b", "c", "d")


@pytest.mark.parametrize(
    ("reads", "circle"),
    [
        ({"a": ["a"]}, "'a' reads 'a'"),
        ({"a": ["b"], "b": ["a"]}, "'a' reads 'b', 'b' reads 'a'"),
        (
            {"top": ["a"], "a": ["fact", "b"], "b": ["c"], "c": ["a"]},
            "'a' reads 'b', 'b' reads 'c', 'c' reads 'a'",
        ),
    ],
)
def test_a_circle_is_named_in_order(reads: dict[str, list[str]], circle: str) -> None:
    """`top` reads into the circle and is no part of it."""
    with pytest.raises(ValueError) as caught:
        evaluation_order(reads)
    assert str(caught.value) == f"query_tables read each other in a circle: {circle}"
