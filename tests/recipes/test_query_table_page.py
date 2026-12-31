"""Every example of docs/recipes/README.md § Query tables, on the bed world with the
declared tables of the `query-tables` recipe.

The four opening query tables are exported and run again by hand, from the DuckDB
file and from the CSV files read as the page says. Each cell of the page's two
tables of advice is tried: what the page calls refused stops the export, for its own
reason and with nothing written, and what it calls allowed, or advises, passes. The
examples that pass a full export and fail on one day are run in daily portions, as
the page prints them and without the part that saves them.
"""

from __future__ import annotations

import contextlib
import io
import re
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from qa._gate_runs import REPO_ROOT

from fabulexa_forge.cli import main

from .test_page_queries import section

_PAGE = section(REPO_ROOT / "docs" / "recipes" / "README.md", "## Query tables")
_RECIPE = REPO_ROOT / "examples" / "recipes" / "query-tables" / "config.yaml"

_CALENDAR = {"date_dimension": {"from": "2024-01-01", "to": "2024-01-02"}}
"""Too short on purpose: one of the four stays began in it."""

_BLOCKS = re.findall(r"^```(\w+)\n(.*?)^```$", _PAGE, re.M | re.S)
_SPAN = re.compile(r"`([^`]+)`")
_WHOLE_QUERY = re.compile(r"(SELECT|FROM|WITH|PIVOT)\b")


def _block(language: str, holding: str) -> str:
    """The page's one block in `language` that holds the text `holding`."""
    (found,) = [body for lang, body in _BLOCKS if lang == language and holding in body]
    return found


_FOUR = _block("yaml", "bridge_patient_status")
_SHARE = _block("yaml", "discharged_share")
_DIET = _block("yaml", "patient_diet")
_TRY = _block("sql", "TRY(")
_VIEWS = _block("sql", "CREATE VIEW")
_PASTE = _block("sql", "read_json")


def _advice(header: str) -> list[tuple[list[str], list[str]]]:
    """The rows of the page's table whose first column is `header`: the code of its
    first cell and of its last."""
    lines = _PAGE.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(f"| {header} |"))
    rows = []
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        first, _, last = line.strip("| ").split(" | ")
        rows.append((_SPAN.findall(first), _SPAN.findall(last)))
    return rows


_REFUSED = _advice("Refused")
_ALLOWED = _advice("Allowed")

_REASONS = {
    "any_value(status)": "any_value() without an ORDER BY inside",
    "string_agg(status, ', ')": "string_agg() without an ORDER BY inside",
    "json_group_array(status)": "json_group_array() stands for a longer expression",
    "json_group_array(status ORDER BY started_at)": (
        "json_group_array() stands for a longer expression"
    ),
    "row_number() OVER ()": "row_number() OVER a window without ORDER BY",
    "now()": "now() gives another answer another time",
    "current_date": "current_date answers from the clock",
    "age(birth_date)": "age(x) counts from today",
    "sum(ended_at - started_at)": "'sum(INTERVAL)'",
    "SELECT patient_id FROM dim_patient LIMIT 1": "LIMIT or OFFSET takes whichever",
    "SELECT status, count(*) FROM fact_status_stay GROUP BY status": (
        "'count_star()' has no usable name"
    ),
    "SELECT * FROM fact_status_stay AS s JOIN dim_patient AS p"
    " ON s.patient_id = p.patient_id": "two result columns are named 'patient_id'",
    "SELECT patient_id, (SELECT status FROM fact_status_stay AS stay"
    " WHERE stay.patient_id = patient.patient_id) AS status"
    " FROM dim_patient AS patient": "More than one row returned by a subquery",
    "PIVOT fact_status_stay ON status USING count(*) GROUP BY patient_id": (
        "PIVOT does not list its values"
    ),
    "FROM records__patient": "reads 'records__patient'",
    "FROM 'dim_patient.csv'": "reads 'dim_patient.csv'",
    "FROM main.dim_patient": "reads 'main.dim_patient'",
    "full_name::INET": "the type INET belongs to DuckDB's extension 'inet'",
    "stem(full_name, 'english')": (
        "the function stem() belongs to DuckDB's extension 'fts'"
    ),
    "WITH dim_patient AS (FROM dim_patient WHERE full_name = 'Bob') FROM dim_patient": (
        "WITH dim_patient takes the name of the finished table 'dim_patient'"
    ),
}
"""What forge says of each example the page calls refused."""


def _query(example: str) -> str:
    """A cell's code as a query: itself, or an expression over the wide table."""
    if _WHOLE_QUERY.match(example):
        return example
    grouped = "" if " OVER (" in example else " GROUP BY ALL"
    return f"SELECT patient_id, {example} AS value FROM status_stay_wide{grouped}"


def _export(
    emit_dir: Path, out: Path, blocks: dict[str, Any], *flags: str
) -> tuple[int, str]:
    """Export the recipe's declared tables, which have no date key, with the short
    calendar and the page's `blocks` beside them.

    Returns:
        The CLI's exit code and all it printed.
    """
    config = yaml.safe_load(_RECIPE.read_text(encoding="utf-8")) | _CALENDAR | blocks
    config_path = out.parent / "config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    fmt = "duckdb" if out.suffix == ".duckdb" else "csv"
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        code = main(
            ["export", str(emit_dir), str(config_path), str(out), "--fmt", fmt, *flags]
        )
    return code, printed.getvalue()


def _with_query(query: str, key: list[str]) -> dict[str, Any]:
    """The page's four query tables and a fifth, `example`."""
    tables = yaml.safe_load(_FOUR)["query_tables"]
    return {"query_tables": [*tables, {"name": "example", "key": key, "query": query}]}


def _rows(out: Path, query: str) -> list[tuple[Any, ...]]:
    with duckdb.connect(str(out), read_only=True) as conn:
        return conn.execute(query).fetchall()


@pytest.fixture(scope="module")
def published(
    recipe_emit_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> dict[str, Path]:
    """The page's four query tables, exported in each format."""
    work = tmp_path_factory.mktemp("query_table_page")
    outs = {"duckdb": work / "out.duckdb", "csv": work / "out"}
    for out in outs.values():
        code, printed = _export(recipe_emit_dir, out, yaml.safe_load(_FOUR))
        assert code == 0, printed
    return outs


def test_every_block_of_the_section_is_run_here() -> None:
    """A block added to the page has to be added to a test."""
    assert sorted(body for _, body in _BLOCKS) == sorted(
        [_FOUR, _SHARE, _DIET, _TRY, _VIEWS, _PASTE]
    )
    assert all(first and last for first, last in _REFUSED + _ALLOWED)
    assert sorted(_REASONS) == sorted(code for cells, _ in _REFUSED for code in cells)


def test_the_four_opening_tables_hold_what_their_comments_say(
    published: dict[str, Path],
) -> None:
    out = published["duckdb"]
    assert _rows(out, "SELECT patient_id, status, full_name FROM status_stay_wide") == [
        ("p001", "pending", "Alice"),
        ("p001", "active", "Alice"),
        ("p001", "discharged", "Alice"),
        ("p002", "pending", "Bob"),
    ]
    assert _rows(out, "FROM bridge_patient_status") == [
        ("p001", "active"),
        ("p001", "discharged"),
        ("p001", "pending"),
        ("p002", "pending"),
    ]
    assert _rows(out, "SELECT patient_id, status FROM patient_now") == [
        ("p001", "discharged"),
        ("p002", "pending"),
    ]
    assert _rows(out, "FROM status_summary") == [
        ("pending", 2, 24),
        ("active", 1, 24),
        ("discharged", 1, None),
    ]


@pytest.mark.parametrize("fmt", ["duckdb", "csv"])
def test_the_manifests_query_run_again_gives_the_published_table(
    published: dict[str, Path], fmt: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As § Running the query again tells its reader: the query from the manifest, on
    the file or on views over the CSV files. Would catch: advice that does not lead
    to the published table."""
    out = published[fmt]
    paste = _PASTE
    if fmt == "csv":
        monkeypatch.chdir(out)
        conn = duckdb.connect()
        conn.execute(_VIEWS)
    else:
        monkeypatch.chdir(out.parent)
        paste = paste.replace("'dimensional-", "'out-dimensional-")
        conn = duckdb.connect(str(out), read_only=True)
    queries = {
        table["name"]: conn.execute(
            paste.replace("'patient_now'", f"'{table['name']}'")
        ).fetchall()[0][0]
        for table in yaml.safe_load(_FOUR)["query_tables"]
    }
    with conn:
        if fmt == "csv":
            for name in queries:
                conn.execute(f"CREATE VIEW {name} AS FROM read_csv('{name}.csv')")
        for name, query in queries.items():
            again = conn.execute(query).fetchall()
            assert sorted(map(repr, again)) == sorted(
                map(repr, conn.execute(f"FROM {name}").fetchall())
            )


@pytest.mark.parametrize(("example", "reason"), _REASONS.items())
def test_what_the_page_calls_refused_is_refused(
    recipe_emit_dir: Path, tmp_path: Path, example: str, reason: str
) -> None:
    """Would catch: a page that warns of what forge takes, or an example that is
    refused for something else than the page says."""
    out = tmp_path / "out.duckdb"
    code, printed = _export(
        recipe_emit_dir, out, _with_query(_query(example), ["patient_id"])
    )

    assert code == 1
    _, _, said = printed.partition("query table 'example': ")
    assert reason in said
    assert {path.name for path in tmp_path.iterdir()} == {"config.yaml"}


@pytest.mark.parametrize(
    "example",
    [code for _, cells in _REFUSED for code in cells]
    + [code for row in _ALLOWED for cells in row for code in cells],
)
def test_what_the_page_advises_or_allows_passes(
    recipe_emit_dir: Path, published: dict[str, Path], tmp_path: Path, example: str
) -> None:
    """Would catch: advice that forge refuses. The result's columns, all of them its
    key, are read off the published tables, where a reader runs the same query."""
    query = _query(example)
    with duckdb.connect(str(published["duckdb"]), read_only=True) as conn:
        by_hand = conn.execute(query)
        columns = [column[0] for column in by_hand.description or ()]
        rows = by_hand.fetchall()

    out = tmp_path / "out.duckdb"
    code, printed = _export(recipe_emit_dir, out, _with_query(query, columns))

    assert code == 0, printed
    exported = _rows(out, "FROM example")
    assert exported
    assert len(exported) == len(rows)


def test_a_join_to_a_short_calendar_loses_rows_and_the_advice_does_not(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    """Would catch: a page that warns of a loss forge refuses by now, or advice that
    loses the rows as well."""
    ((joined,), (left_joined,)) = next(
        row for row in _ALLOWED if "JOIN dim_date" in row[0][0]
    )
    wide = {"date_dimension": {"from": "2024-01-01", "to": "2024-12-31"}}
    kept = {}
    for name, query, calendar in (
        ("joined", joined, _CALENDAR),
        ("left_joined", left_joined, _CALENDAR),
        ("joined_to_all", joined, wide),
    ):
        blocks = _with_query(query, ["patient_id", "started_at"]) | calendar
        out = tmp_path / f"{name}.duckdb"
        code, printed = _export(recipe_emit_dir, out, blocks)
        assert code == 0, printed
        assert "notice" not in printed
        ((kept[name],),) = _rows(out, "SELECT count(*) FROM example")
    assert kept == {"joined": 1, "left_joined": 4, "joined_to_all": 4}


def test_compare_stops_at_a_list_and_both_ways_round_it_work(
    recipe_emit_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Would catch: a page that warns of what `compare` takes by now, or advice that
    does not get the other tables compared."""
    ((listed,), (as_json,)) = next(row for row in _ALLOWED if "list(" in row[0][0])
    (others,) = re.findall(r"`fabulexa-forge (compare <[^`]*)`", _PAGE)
    outs = {}
    for name, example in (("listed", listed), ("as_json", as_json)):
        outs[name] = tmp_path / f"{name}.duckdb"
        blocks = _with_query(_query(example), ["patient_id"])
        code, printed = _export(recipe_emit_dir, outs[name], blocks)
        assert code == 0, printed

    def compared(name: str, command: str) -> tuple[int, str]:
        capsys.readouterr()
        export = {"<expected>": str(outs[name]), "<actual>": str(outs[name])}
        code = main([export.get(word, word) for word in command.split()])
        printed = capsys.readouterr()
        return code, printed.out + printed.err

    code, said = compared("listed", "compare <expected> <actual>")
    assert (code, "example.value has unsupported type VARCHAR[]" in said) == (2, True)
    assert "dim_patient" not in said
    code, said = compared("listed", others)
    assert (code, "dim_patient: equal" in said) == (0, True)
    code, said = compared("as_json", "compare <expected> <actual>")
    assert (code, "example: equal" in said) == (0, True)


def _portions(emit_dir: Path, out: Path, blocks: dict[str, Any]) -> tuple[int, str]:
    """Daily portions until there is no more, or one is refused.

    Returns:
        How many were written, and what the last call printed.
    """
    daily = blocks | {"incremental": {"period": "day"}}
    for written in range(10):
        code, printed = _export(emit_dir, out, daily, "--next")
        if code != 0:
            return written, printed
    raise AssertionError(f"never drained: {printed}")


def _one_day_examples() -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    """Each example as the page prints it, and without the part that saves it."""
    bare_share = re.sub(r"nullif\((.*), 0\)", r"\1", _SHARE)
    bare_diet = _DIET.replace("JOIN dim_patient USING (patient_id)", "")
    assert bare_share != _SHARE
    assert bare_diet != _DIET
    return {
        "nullif": (yaml.safe_load(_SHARE), yaml.safe_load(bare_share)),
        "join": (yaml.safe_load(_DIET), yaml.safe_load(bare_diet)),
    }


@pytest.mark.parametrize(
    ("example", "reason"),
    [
        ("nullif", "query table 'discharges': Conversion Error"),
        ("join", "but 2 value(s) have no row there"),
    ],
)
def test_what_passes_whole_and_fails_on_one_day(
    recipe_emit_dir: Path, tmp_path: Path, example: str, reason: str
) -> None:
    """Would catch: a page that promises a refusal that does not come, or a remedy
    that does not help."""
    printed_form, bare = _one_day_examples()[example]

    for blocks in (printed_form, bare):
        name = "saved" if blocks is printed_form else "bare"
        code, printed = _export(recipe_emit_dir, tmp_path / f"{name}.duckdb", blocks)
        assert code == 0, printed

    written, printed = _portions(recipe_emit_dir, tmp_path / "a.duckdb", printed_form)
    assert "drained" in printed
    assert written == 4
    written, printed = _portions(recipe_emit_dir, tmp_path / "b.duckdb", bare)
    assert reason in printed
    assert written == 0


def _hours_as_written() -> dict[str, str]:
    """Each query of hours that an author may copy, over `stay`: the page's advice
    for a sum, its opening example, and the recipe."""
    (advised,) = next(
        last for first, last in _REFUSED if first == ["sum(ended_at - started_at)"]
    )
    return {"advice": f"SELECT {advised} AS hours FROM fact_status_stay"} | {
        place: next(
            table["query"]
            for table in yaml.safe_load(text)["query_tables"]
            if table["name"] == "status_summary"
        )
        for place, text in (("page", _FOUR), ("recipe", _RECIPE.read_text("utf-8")))
    }


@pytest.mark.parametrize("place", ["advice", "page", "recipe"])
def test_hours_are_the_time_that_passed_not_the_hour_marks(place: str) -> None:
    """Six stays of ten minutes, each across an hour mark, are one hour, and one of 58
    minutes within an hour none yet. Would catch: `date_diff('hour', ...)`, which
    says six and nothing."""
    query = _hours_as_written()[place]
    with duckdb.connect() as conn:
        conn.execute(
            "CREATE TABLE fact_status_stay AS"
            " SELECT 'active' AS status, TIMESTAMP '2024-01-02 00:55' + to_hours(n)"
            " AS started_at, started_at + INTERVAL 10 MINUTE AS ended_at"
            " FROM range(6) AS r (n)"
        )
        assert conn.sql(query).project("hours").fetchall() == [(1,)]
        conn.execute(
            "CREATE OR REPLACE TABLE fact_status_stay AS SELECT 'active' AS status,"
            " TIMESTAMP '2024-01-02 10:01' AS started_at,"
            " TIMESTAMP '2024-01-02 10:59' AS ended_at"
        )
        ((hours,),) = conn.sql(query).project("hours").fetchall()
    assert hours == (pytest.approx(58 / 60) if place == "advice" else 0)


def test_a_yes_or_no_text_in_a_csv_needs_its_type_named(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    """The page's `types = {…}`: without it the text comes back as true and false."""
    (types,) = re.findall(r"`(types = \{'has_sso_addon'[^`]*)`", _PAGE)
    query = (
        "SELECT patient_id, CASE full_name WHEN 'Bob' THEN 'yes' ELSE 'no' END"
        " AS has_sso_addon FROM dim_patient"
    )
    out = tmp_path / "out"
    code, printed = _export(recipe_emit_dir, out, _with_query(query, ["patient_id"]))
    assert code == 0, printed
    with duckdb.connect() as conn:
        read = f"SELECT has_sso_addon FROM read_csv('{out}/example.csv'"
        guessed = conn.execute(f"{read})").fetchall()
        named = conn.execute(f"{read}, {types})").fetchall()
    assert guessed == [(False,), (True,)]
    assert named == [("no",), ("yes",)]


def test_a_length_of_time_in_a_csv_casts_back(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    """The page's `CAST(x AS INTERVAL)`: read_csv gives a length as text."""
    query = "SELECT patient_id, max(ended_at) - min(started_at) + INTERVAL 40 DAY AS x"
    out = tmp_path / "out"
    code, printed = _export(
        recipe_emit_dir,
        out,
        _with_query(f"{query} FROM fact_status_stay GROUP BY ALL", ["patient_id"]),
    )
    assert code == 0, printed
    with duckdb.connect() as conn:
        found = conn.execute(
            "SELECT typeof(x), CAST(x AS INTERVAL) = INTERVAL 42 DAY"
            f" FROM read_csv('{out}/example.csv') WHERE x IS NOT NULL"
        ).fetchall()
    assert found == [("VARCHAR", True)]


def test_a_column_called_current_date_is_read_with_its_table_in_front(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    visit = "WITH visit AS (SELECT DATE '2024-01-04' AS current_date)"
    out = tmp_path / "out.duckdb"
    for column, expected in (("current_date", 1), ("visit.current_date", 0)):
        query = f"{visit} SELECT {column} AS day FROM visit"
        code, printed = _export(recipe_emit_dir, out, _with_query(query, ["day"]))
        assert code == expected, printed


def test_a_word_of_sqls_own_stands_in_for_a_missing_column(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    """Would catch: a page that warns of what forge or DuckDB refuses by now, or a way
    of writing it that still hides the missing column."""
    pivot = "ON status IN ('pending', 'active') USING count(*) GROUP BY"
    stays = "SELECT status, {} AS day FROM fact_status_stay AS stay"
    out = tmp_path / "out.duckdb"
    for query, key, found in (
        ("SELECT user AS x, patient_id FROM dim_patient", "patient_id", "duckdb"),
        (f"PIVOT fact_status_stay {pivot} current_date", "current_date", None),
        (f"PIVOT fact_status_stay {pivot} current_catalog", "current_catalog", "temp"),
        (f"PIVOT ({stays.format('stay.started_at::DATE')}) {pivot} day", "day", None),
    ):
        code, printed = _export(recipe_emit_dir, out, _with_query(query, [key]))
        assert code == 0, printed
        if found is not None:
            assert {row[0] for row in _rows(out, "FROM example")} == {found}
        out.unlink()

    for query, key in (
        ("SELECT patient_id, patient.user AS x FROM dim_patient AS patient", "x"),
        (f"PIVOT ({stays.format('stay.current_date')}) {pivot} day", "day"),
    ):
        code, printed = _export(recipe_emit_dir, out, _with_query(query, [key]))
        assert code == 1
        assert "does not have a column named" in printed


def test_try_turns_a_value_that_fails_into_a_missing_one(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out.duckdb"
    code, printed = _export(recipe_emit_dir, out, _with_query(_TRY, ["code"]))
    assert code == 0, printed
    assert _rows(out, "FROM example") == [("12", 12), ("1x", None)]

    # Inside a sum it helps, and around the sum it does not.
    inside, around = re.findall(r"`((?:sum\(TRY|TRY\(sum)\([^`]*)`", _PAGE)
    for number, (value, expected) in enumerate(((inside, 0), (around, 1))):
        query = (
            f"SELECT {value} AS total FROM (VALUES ('12'), ('1x')) AS scanned (code)"
        )
        there = tmp_path / f"{number}.duckdb"
        code, printed = _export(recipe_emit_dir, there, _with_query(query, ["total"]))
        assert code == expected, printed
    assert _rows(tmp_path / "0.duckdb", "FROM example") == [(12,)]

    bare = _TRY.replace("TRY(CAST(code AS BIGINT))", "CAST(code AS BIGINT)")
    code, printed = _export(recipe_emit_dir, out, _with_query(bare, ["code"]))
    assert code == 1
    assert "query table 'example': " in printed
