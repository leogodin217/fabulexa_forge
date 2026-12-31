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
import json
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

_BLOCKS = re.findall(r"^```(\w+)\n(.*?)^```$", _PAGE, re.M | re.S)
_SPAN = re.compile(r"`([^`]+)`")
_WHOLE_QUERY = re.compile(r"(SELECT|FROM|WITH|PIVOT)\b")


def _block(language: str, holding: str) -> str:
    """The page's one block in `language` that holds the text `holding`."""
    (found,) = [body for lang, body in _BLOCKS if lang == language and holding in body]
    return found


_FOUR = _block("yaml", "bridge_patient_status")
_SHARE = _block("sql", "discharged_share")
_DIET = _block("yaml", "patient_diet")
_TRY = _block("sql", "TRY(")
_VIEWS = _block("sql", "CREATE VIEW")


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


def _query(example: str) -> str:
    """A cell's code as a query: itself, or an expression over the wide table."""
    if _WHOLE_QUERY.match(example):
        return example
    grouped = "" if " OVER (" in example else " GROUP BY ALL"
    return f"SELECT patient_id, {example} AS value FROM status_stay_wide{grouped}"


def _export(
    emit_dir: Path, out: Path, blocks: dict[str, Any], *flags: str
) -> tuple[int, str]:
    """Export the recipe's declared tables with the page's `blocks` beside them.

    Returns:
        The CLI's exit code and all it printed.
    """
    config = yaml.safe_load(_RECIPE.read_text(encoding="utf-8")) | blocks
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
        [_FOUR, _SHARE, _DIET, _TRY, _VIEWS]
    )
    assert all(first and last for first, last in _REFUSED + _ALLOWED)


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
    if fmt == "csv":
        monkeypatch.chdir(out)
        manifest = out / "dimensional-manifest.json"
        conn = duckdb.connect()
        conn.execute(_VIEWS)
    else:
        manifest = out.parent / "out-dimensional-manifest.json"
        conn = duckdb.connect(str(out), read_only=True)
    queries = {
        table["name"]: table["query"]["sql"]
        for table in json.loads(manifest.read_text(encoding="utf-8"))["tables"]
        if "query" in table
    }
    assert len(queries) == 4
    with conn:
        if fmt == "csv":
            for name in queries:
                conn.execute(f"CREATE VIEW {name} AS FROM read_csv('{name}.csv')")
        for name, query in queries.items():
            again = conn.execute(query).fetchall()
            assert sorted(map(repr, again)) == sorted(
                map(repr, conn.execute(f"FROM {name}").fetchall())
            )


@pytest.mark.parametrize("example", [code for cells, _ in _REFUSED for code in cells])
def test_what_the_page_calls_refused_is_refused(
    recipe_emit_dir: Path, tmp_path: Path, example: str
) -> None:
    """Would catch: a page that warns of what forge takes. The key is no part of the
    reason."""
    out = tmp_path / "out.duckdb"
    code, printed = _export(
        recipe_emit_dir, out, _with_query(_query(example), ["patient_id"])
    )

    assert code == 1
    assert "query table 'example': " in printed
    assert "'example': key" not in printed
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
        "nullif": (
            _with_query(_SHARE, ["admitted"]),
            _with_query(bare_share, ["admitted"]),
        ),
        "join": (yaml.safe_load(_DIET), yaml.safe_load(bare_diet)),
    }


@pytest.mark.parametrize("example", ["nullif", "join"])
def test_what_passes_whole_and_fails_on_one_day(
    recipe_emit_dir: Path, tmp_path: Path, example: str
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
    assert "query table '" in printed
    assert written == 0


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


def test_try_turns_a_value_that_fails_into_a_missing_one(
    recipe_emit_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "out.duckdb"
    code, printed = _export(recipe_emit_dir, out, _with_query(_TRY, ["code"]))
    assert code == 0, printed
    assert _rows(out, "FROM example") == [("12", 12), ("1x", None)]

    bare = _TRY.replace("TRY(CAST(code AS BIGINT))", "CAST(code AS BIGINT)")
    code, printed = _export(recipe_emit_dir, out, _with_query(bare, ["code"]))
    assert code == 1
    assert "query table 'example': " in printed
