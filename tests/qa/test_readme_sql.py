"""Tests for the README SQL check, `tools/qa/readme_sql.py`.

The check is data-only (duckdb + stdlib), so every dataset is written here: a
fact table of two rows and an event table with one TIMESTAMPTZ at midnight
UTC. Each README is a string written beside it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from decimal import Decimal
from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._gate_runs import REPO_ROOT, load_tool

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

readme_sql = load_tool("tools/qa/readme_sql.py", "qa_readme_sql")

TOOL = REPO_ROOT / "tools" / "qa" / "readme_sql.py"

#: The config name the test dataset is given under.
_CONFIG = "dimensional.yaml"

_DATASET_SQL = """
CREATE TABLE fact_x (id VARCHAR, n BIGINT);
INSERT INTO fact_x VALUES ('a', 1), ('b', 2);
CREATE TABLE ev (id VARCHAR, ts TIMESTAMPTZ);
INSERT INTO ev VALUES ('e1', TIMESTAMPTZ '2024-01-01 00:00:00+00');
"""

#: A query, an expectation block that returns nothing, a known prose token, an
#: unchecked token on a table not in the dataset, and an unknown-column token
#: inside a bare fence (fenced text is never token-checked).
CLEAN_README = """\
# A world

Each `fact_x.n` is positive; `records__x.prop__y` is a sidecar column.

```sql
SELECT id, n FROM fact_x ORDER BY id;
```

```sql
-- expect: no rows
SELECT * FROM fact_x WHERE n <= 0;
```

```
`fact_x.missing_col`
```
"""

#: The expectation block opens on line 3 and returns both rows.
EXPECT_TWO_ROWS = """\
# Two rows

```sql
-- expect: no rows
SELECT id, n FROM fact_x ORDER BY id;
```
"""


def _dataset(tmp_path: Path) -> Path:
    """The test dataset."""
    path = tmp_path / "x.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute(_DATASET_SQL)
    return path


def _readme(tmp_path: Path, text: str, name: str = "README.md") -> Path:
    """`text` written as a README."""
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_extract_only_sql_fences_in_order() -> None:
    """Only ```sql fences come back, in order, with their opening line; a
    ```yaml and a bare fence are ignored; the expectation flag needs an exact
    leading comment line (a comment after the first statement line is not
    one)."""
    markdown = (
        "# T\n"  # 1
        "```yaml\n"  # 2
        "a: 1\n"
        "```\n"
        "```sql\n"  # 5
        "\n"
        "-- expect: no rows\n"
        "SELECT 1;\n"
        "```\n"
        "```\n"  # 10
        "SELECT 2;\n"
        "```\n"
        "```sql\n"  # 13
        "-- expect: no rows!\n"
        "SELECT 3;\n"
        "```\n"
        "```sql\n"  # 17
        "SELECT 4;\n"
        "-- expect: no rows\n"
        "```\n"
    )

    blocks = readme_sql.extract_sql_blocks(markdown)

    assert [(b.ordinal, b.line, b.expect_no_rows) for b in blocks] == [
        (1, 5, True),
        (2, 13, False),
        (3, 17, False),
    ]
    assert blocks[0].text == "\n-- expect: no rows\nSELECT 1;"


def test_extract_no_sql_blocks() -> None:
    """A README with no ```sql fence gives []."""
    assert readme_sql.extract_sql_blocks("# T\n\n```bash\nls\n```\n") == []


def test_clean_readme_has_no_findings(tmp_path: Path) -> None:
    """A query and an empty expectation block, a known token, a token on a
    table not in the dataset and a fenced unknown token: no findings, exit 0."""
    dataset = _dataset(tmp_path)
    readme = _readme(tmp_path, CLEAN_README)

    assert readme_sql.check_readme({_CONFIG: dataset}, {}, readme) == []
    assert (
        readme_sql.main(["--export", f"{_CONFIG}={dataset}", "--readme", str(readme)])
        == 0
    )


def test_syntax_error_is_one_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A block that raises is one finding naming its line; exit 1."""
    dataset = _dataset(tmp_path)
    readme = _readme(tmp_path, "# Broken\n\n```sql\nSELEC id FROM fact_x;\n```\n")

    findings = readme_sql.check_readme({_CONFIG: dataset}, {}, readme)

    assert [(f.readme, f.line) for f in findings] == [(readme, 3)]
    assert findings[0].cause.startswith("error: ")
    assert "\n" not in findings[0].cause
    assert (
        readme_sql.main(["--export", f"{_CONFIG}={dataset}", "--readme", str(readme)])
        == 1
    )
    assert f"{readme}:3: error: " in capsys.readouterr().out


def test_expectation_returning_rows_is_one_finding(tmp_path: Path) -> None:
    """An expectation block returning two rows is one finding with the count
    and the first row."""
    dataset = _dataset(tmp_path)
    readme = _readme(tmp_path, EXPECT_TWO_ROWS)

    findings = readme_sql.check_readme({_CONFIG: dataset}, {}, readme)

    assert [(f.line, f.cause) for f in findings] == [
        (3, "expected no rows, got 2: ('a', 1)")
    ]


def test_unknown_prose_column_is_one_finding(tmp_path: Path) -> None:
    """`fact_x.missing_col` on an existing table is one finding; a token whose
    table is not in the dataset is none."""
    dataset = _dataset(tmp_path)
    readme = _readme(
        tmp_path,
        "# Names\n\nSee `records__x.prop__y`.\nAnd `fact_x.missing_col`.\n",
    )

    findings = readme_sql.check_readme({_CONFIG: dataset}, {}, readme)

    assert [(f.line, f.cause) for f in findings] == [
        (4, "unknown column fact_x.missing_col")
    ]


def test_a_file_name_is_no_column(tmp_path: Path) -> None:
    """`fact_x.csv` names a file, though the dataset has a table `fact_x`; the
    column named beside it is checked."""
    markdown = "Read `fact_x.csv` for `fact_x.n`.\n"

    assert readme_sql.prose_tokens(markdown) == [(1, "fact_x", "n")]


def test_names_gives_columns_and_runs_no_block(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A `--names` dataset carrying a table of the export adds its columns to the
    prose check; a block that only it could run still fails on the export."""
    dataset = _dataset(tmp_path)
    other = tmp_path / "other.duckdb"
    with duckdb.connect(str(other)) as con:
        con.execute("CREATE TABLE fact_x (other_id INTEGER)")
    readme = _readme(
        tmp_path,
        "`fact_x.n` and `fact_x.other_id`, not `fact_x.neither`.\n\n"
        "```sql\nSELECT other_id FROM fact_x;\n```\n",
    )

    code = readme_sql.main(
        ["--export", f"{_CONFIG}={dataset}", "--names", str(other)]
        + ["--readme", str(readme)]
    )

    assert code == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"{readme}:1: unknown column fact_x.neither"
    assert lines[1].startswith(f"{readme}:3: error: Binder Error")
    assert lines[2].startswith("2 finding(s): 1 block(s) run,")


def test_timestamptz_renders_in_utc_whatever_the_process_zone(tmp_path: Path) -> None:
    """Run in a process whose zone is Asia/Tokyo, a TIMESTAMPTZ at midnight UTC
    still renders as `+00`: the cursor's zone is set."""
    dataset = _dataset(tmp_path)
    readme = _readme(
        tmp_path,
        "```sql\n-- expect: no rows\n"
        "SELECT ts FROM ev WHERE CAST(ts AS VARCHAR) <> '2024-01-01 00:00:00+00';\n"
        "```\n",
    )

    done = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--export",
            f"{_CONFIG}={dataset}",
            "--readme",
            str(readme),
        ],
        env={**os.environ, "TZ": "Asia/Tokyo"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert done.returncode == 0, done.stdout + done.stderr


def test_summary_counts_blocks_expectations_and_tokens(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The summary line counts every README's blocks, expectations and checked
    tokens."""
    dataset = _dataset(tmp_path)
    clean = _readme(tmp_path, CLEAN_README)
    two = _readme(tmp_path, EXPECT_TWO_ROWS, "OVERLAY.md")

    code = readme_sql.main(
        [
            "--export",
            f"{_CONFIG}={dataset}",
            "--readme",
            str(clean),
            "--readme",
            str(two),
        ]
    )

    assert code == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "1 finding(s): 3 block(s) run, 2 expecting no rows,"
        " 0 printed result(s) compared, 1 block(s) with neither,"
        " 1 token(s) checked, 0 skipped (dataset not given)"
    )


def test_unreadable_dataset_exits_3(tmp_path: Path) -> None:
    """A dataset that is not a DuckDB file exits 3."""
    dataset = tmp_path / "x.duckdb"
    dataset.write_text("not a database", encoding="utf-8")
    readme = _readme(tmp_path, CLEAN_README)

    assert (
        readme_sql.main(["--export", f"{_CONFIG}={dataset}", "--readme", str(readme)])
        == 3
    )


def test_missing_readme_exits_3(tmp_path: Path) -> None:
    """A README that cannot be read exits 3."""
    dataset = _dataset(tmp_path)

    code = readme_sql.main(
        ["--export", f"{_CONFIG}={dataset}", "--readme", str(tmp_path / "absent.md")]
    )

    assert code == 3


def test_no_readme_exits_2(tmp_path: Path) -> None:
    """No `--readme` is a usage error: exit 2."""
    with pytest.raises(SystemExit) as exited:
        readme_sql.main(["--export", f"{_CONFIG}={_dataset(tmp_path)}"])

    assert exited.value.code == 2


#: The second export's dataset: a source table the first does not carry.
_SOURCE_SQL = """
CREATE TABLE orders (order_id VARCHAR, total BIGINT);
INSERT INTO orders VALUES ('o1', 10);
"""

#: A world README with a block per export, each naming its own (the header
#: and the expectation in either order), and a prose token per export.
TWO_EXPORT_README = """\
# A world

`fact_x.n` and `orders.total` are both real.

```sql
-- on the dimensional.yaml export
SELECT id, n FROM fact_x;
```

```sql
-- expect: no rows
-- on the source.yaml export: no order is free
SELECT * FROM orders WHERE total <= 0;
```

```sql
-- on the source.yaml export
-- expect: no rows
SELECT * FROM orders WHERE order_id IS NULL;
```
"""


def _source_dataset(tmp_path: Path) -> Path:
    """The second export's dataset."""
    path = tmp_path / "source.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute(_SOURCE_SQL)
    return path


def test_header_names_the_export_in_either_order() -> None:
    """A block's `-- on the <config> export` line, before or after its
    expectation line and with or without a trailing note, names its export; a
    block without one names none."""
    blocks = readme_sql.extract_sql_blocks(TWO_EXPORT_README + CLEAN_README)

    assert [(b.export, b.expect_no_rows) for b in blocks] == [
        ("dimensional.yaml", False),
        ("source.yaml", True),
        ("source.yaml", True),
        (None, False),
        (None, True),
    ]


def test_each_block_runs_on_the_export_it_names(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two exports given: each block runs on its own dataset (none of them
    could run on the other), and each prose token is checked on the dataset
    carrying its table."""
    readme = _readme(tmp_path, TWO_EXPORT_README)
    exports = {_CONFIG: _dataset(tmp_path), "source.yaml": _source_dataset(tmp_path)}

    assert readme_sql.check_readme(exports, {}, readme) == []
    argv = [f"--export={config}={path}" for config, path in exports.items()]
    assert readme_sql.main([*argv, "--readme", str(readme)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "0 finding(s): 3 block(s) run, 2 expecting no rows,"
        " 0 printed result(s) compared, 1 block(s) with neither,"
        " 2 token(s) checked, 0 skipped (dataset not given)"
    )


def test_a_block_naming_an_export_not_given_is_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only the dimensional export given: the two source blocks are skipped
    and counted, never run against the wrong dataset."""
    readme = _readme(tmp_path, TWO_EXPORT_README)

    code = readme_sql.main(
        ["--export", f"{_CONFIG}={_dataset(tmp_path)}", "--readme", str(readme)]
    )

    assert code == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "0 finding(s): 1 block(s) run, 0 expecting no rows,"
        " 0 printed result(s) compared, 1 block(s) with neither,"
        " 1 token(s) checked, 2 skipped (dataset not given)"
    )


def test_a_block_naming_no_export_among_several_is_a_finding(tmp_path: Path) -> None:
    """With two exports given, a block that names none cannot be placed: one
    finding on its line naming the exports given; with one export given the
    same block runs on it."""
    readme = _readme(tmp_path, "# T\n\n```sql\nSELECT 1;\n```\n")
    dataset = _dataset(tmp_path)
    exports = {_CONFIG: dataset, "source.yaml": _source_dataset(tmp_path)}

    findings = readme_sql.check_readme(exports, {}, readme)

    assert [(f.line, f.cause) for f in findings] == [
        (
            3,
            "names no export: add a leading `-- on the <config> export` line"
            " (exports given: dimensional.yaml, source.yaml)",
        )
    ]
    assert readme_sql.check_readme({_CONFIG: dataset}, {}, readme) == []


def test_a_repeated_config_is_a_usage_error(tmp_path: Path) -> None:
    """The same CONFIG twice: exit 2."""
    dataset = _dataset(tmp_path)
    readme = _readme(tmp_path, CLEAN_README)

    with pytest.raises(SystemExit) as exited:
        readme_sql.main(
            [
                f"--export={_CONFIG}={dataset}",
                f"--export={_CONFIG}={dataset}",
                "--readme",
                str(readme),
            ]
        )

    assert exited.value.code == 2


# --- printed results: parsing -------------------------------------------------


def _results(markdown: str) -> list[tuple[int, bool, tuple[str, ...], object]]:
    """Each block's printed results, flattened: line, corrupted, columns, rows."""
    return [
        (result.line, result.corrupted, result.columns, result.rows)
        for block in readme_sql.extract_sql_blocks(markdown)
        for result in block.results
    ]


def test_a_captioned_table_is_the_result_of_the_block_above() -> None:
    """Prose may stand between the query and its caption, and blank lines
    between the caption and its table; the next block's result is its own."""
    markdown = (
        "```sql\n"  # 1
        "SELECT id, n FROM fact_x;\n"
        "```\n"
        "\n"
        "Every row counts once.\n"  # 5
        "\n"
        "Result:\n"  # 7
        "\n"
        "\n"
        "| id | n |\n"
        "|---|---:|\n"
        "| a | 1 |\n"
        "| b | 2 |\n"
        "\n"
        "```sql\n"  # 15
        "SELECT 3 AS three;\n"
        "```\n"
        "Result:\n"  # 18
        "| three |\n"
        "|:-:|\n"
        "| 3 |\n"
        "Prose.\n"
    )

    blocks = readme_sql.extract_sql_blocks(markdown)

    assert [block.results for block in blocks] == [
        (
            readme_sql.PrintedResult(
                line=7,
                corrupted=False,
                columns=("id", "n"),
                rows=(("a", "1"), ("b", "2")),
            ),
        ),
        (
            readme_sql.PrintedResult(
                line=18, corrupted=False, columns=("three",), rows=(("3",),)
            ),
        ),
    ]


def test_two_captions_under_one_query() -> None:
    """A clean and a corrupted result under one query are both its own, each
    with its own table."""
    markdown = (
        "```sql\nSELECT 1 AS n;\n```\n"
        "Result:\n\n| n |\n|---|\n| 1 |\n\n"
        "Result on the corrupted extract:\n\n| n |\n|---|\n| 2 |\n"
    )

    assert _results(markdown) == [
        (4, False, ("n",), (("1",),)),
        (10, True, ("n",), (("2",),)),
    ]


def test_a_result_in_a_list_item_belongs_to_the_item_s_query() -> None:
    """A query in a list item prints its results at the item's indent, where an
    unindented caption would end the item; each belongs to the query above."""
    markdown = (
        "8. **Beds**\n"  # 1
        "\n"
        "   ```sql\n"  # 3
        "   SELECT 1 AS n;\n"
        "   ```\n"
        "\n"
        "   Result:\n"  # 7
        "\n"
        "   | n |\n"
        "   |---:|\n"
        "   | 1 |\n"
        "\n"
        "   Result on the corrupted extract:\n"  # 13
        "\n"
        "   | n |\n"
        "   |---:|\n"
        "   | 2 |\n"
        "\n"
        "9. **Theatres**\n"
    )

    assert _results(markdown) == [
        (7, False, ("n",), (("1",),)),
        (13, True, ("n",), (("2",),)),
    ]


def test_a_caption_inside_a_fence_is_not_one() -> None:
    """A fenced caption and table print no result, and a fence below a caption
    ends the search for its table."""
    fenced = "```\nResult:\n\n| n |\n|---|\n| 1 |\n```\n"

    assert _results(f"```sql\nSELECT 1;\n```\n{fenced}") == []
    assert _results(
        "```sql\nSELECT 1;\n```\nResult:\n```\ntext\n```\n| n |\n|---|\n| 1 |\n"
    ) == [(4, False, (), ())]


@pytest.mark.parametrize(
    ("opener", "inner"),
    [
        pytest.param("~~~", "```", id="other-mark"),
        pytest.param("```", "~~~", id="tildes-in-backticks"),
        pytest.param("~~~~", "~~~", id="shorter"),
        pytest.param("~~~", "~~~ text", id="text-after"),
    ],
)
def test_a_fence_closes_only_on_its_own_mark(opener: str, inner: str) -> None:
    """A fence of either mark hides its captions, tables and prose names until a
    line of at least as many of its mark and nothing else."""
    table = "Result:\n\n| n |\n|---|\n| 1 |\n"
    markdown = (
        "```sql\nSELECT 1;\n```\n"
        f"{opener}\n{inner}\n{table}`fact_x.hidden`\n{opener}{opener[0]}\n"  # 4-12
        f"`fact_x.shown`\n{table}"  # 13, 14
    )

    assert _results(markdown) == [(14, False, ("n",), (("1",),))]
    assert readme_sql.prose_tokens(markdown) == [(13, "fact_x", "shown")]


_QUERY_AND_RESULT = "```sql\nSELECT 1;\n```\nResult:\n\n| n |\n|---|\n| 1 |\n"


def test_a_line_starting_with_inline_code_opens_no_fence() -> None:
    """Text after three backticks that holds a backtick is inline code: the query
    and the result below it are read."""
    assert _results(f"```x``` is code.\n{_QUERY_AND_RESULT}") == [
        (5, False, ("n",), (("1",),))
    ]


def test_a_tilde_fence_may_name_a_backtick() -> None:
    """Text after three tildes may hold a backtick: the line opens a fence, which
    hides the query and the result below it until it closes."""
    markdown = f"~~~ `x`\n{_QUERY_AND_RESULT}~~~\n{_QUERY_AND_RESULT}"

    assert [b.line for b in readme_sql.extract_sql_blocks(markdown)] == [11]
    assert _results(markdown) == [(14, False, ("n",), (("1",),))]


@pytest.mark.parametrize(
    "below",
    [
        pytest.param("", id="end_of_page"),
        pytest.param("Prose first.\n\n| n |\n|---|\n| 1 |\n", id="prose"),
        pytest.param("| n |\n| 1 |\n| 2 |\n", id="no_delimiter_line"),
    ],
)
def test_a_caption_with_no_table_is_a_finding(below: str, tmp_path: Path) -> None:
    """A caption with no table below it has no columns and no rows, and is a
    finding on its line."""
    markdown = f"```sql\nSELECT n FROM fact_x;\n```\n\nResult:\n\n{below}"

    assert _results(markdown) == [(5, False, (), ())]
    findings = readme_sql.check_readme(
        {_CONFIG: _dataset(tmp_path)}, {}, _readme(tmp_path, markdown)
    )
    assert [(f.line, f.cause) for f in findings] == [
        (5, "prints no table, the query returns columns n")
    ]


def test_a_caption_above_every_query_is_a_finding(tmp_path: Path) -> None:
    """A caption with no SQL block above it belongs to none: one finding on its
    line, in a page with a later query and in one with no query."""
    table = "# T\n\nResult:\n\n| n |\n|---|\n| 1 |\n"
    exports = {_CONFIG: _dataset(tmp_path)}

    for text in (table, f"{table}\n```sql\nSELECT 1 AS n;\n```\n"):
        findings = readme_sql.check_readme(exports, {}, _readme(tmp_path, text))
        assert [(f.line, f.cause) for f in findings] == [
            (3, "no SQL block above this result")
        ]


def test_cells_are_trimmed_and_an_escaped_pipe_is_a_pipe() -> None:
    """`\\|` is a pipe of its cell, an empty cell stays a cell, and a row without
    its closing pipe keeps its last cell whole."""
    markdown = (
        "```sql\nSELECT 1;\n```\nResult:\n"
        "| a | b |\n|---|---|\n|  x \\| y |  |\n| z | 12\n"
    )

    assert _results(markdown) == [(4, False, ("a", "b"), (("x | y", ""), ("z", "12")))]


def test_a_table_without_a_caption_is_not_a_result() -> None:
    """A README's other tables, such as an export README's own, are not
    results, nor is a table under a line that only resembles a caption."""
    table = "\n| n |\n|---|\n| 1 |\n"
    markdown = f"```sql\nSELECT 1;\n```\n{table}\nThe Result:\n{table}\nResult\n{table}"

    assert _results(markdown) == []
    assert readme_sql.results_without_a_query(markdown) == []
    assert readme_sql.results_without_a_query(f"# Index\n{table}") == []


# --- printed results: comparison ----------------------------------------------


@pytest.mark.parametrize(
    ("printed", "value", "same"),
    [
        ("123,565", 123565, True),
        ("123565", 123565, True),
        ("12,3565", 123565, False),
        ("2,610", 2606, False),
        ("-1,200", -1200, True),
        ("95.5", 95.5045, True),
        ("95.5", 95.45, True),
        ("95.5", 95.55, True),
        ("95.5", 95.56, False),
        ("-95.5", -95.45, True),
        ("-95.5", -95.55, True),
        ("-95.5", -95.44, False),
        ("-95.5", -95.56, False),
        ("-95.5", 95.5, False),
        ("96", 95.5, True),
        ("33", 33.0, True),
        ("33.0", 33.0, True),
        ("12.35", Decimal("12.3456"), True),
        ("12.34", Decimal("12.3456"), False),
        ("12.34", Decimal("12.345"), True),
        ("12.34", Decimal("12.335"), True),
        ("12.34", Decimal("12.34500001"), False),
        ("12.34", Decimal("12.33499999"), False),
        ("NULL", None, True),
        ("0", None, False),
        ("", None, False),
        ("true", True, True),
        ("false", False, True),
        ("1", True, False),
        ("1.0", "1.0", True),
        ("1", "1.0", False),
        ("95.5%", 95.5, False),
        ("3 h", 3, False),
        ("nan", float("nan"), True),
        ("0", float("nan"), False),
        ("inf", float("inf"), True),
        ("0", float("inf"), False),
    ],
)
def test_same_value(printed: str, value: object, same: bool) -> None:
    """A number is right within half a unit of the last digit printed, both
    ends included; everything else matches its text exactly."""
    assert readme_sql.same_value(printed, value) is same


@pytest.mark.parametrize(
    ("columns", "rows", "difference"),
    [
        pytest.param(("id", "n"), [("a", 1), ("b", 2)], None, id="agree"),
        pytest.param(
            ("n", "id"),
            [(1, "a"), (2, "b")],
            "prints columns id | n, the query returns columns n | id",
            id="columns",
        ),
        pytest.param(
            ("id", "n"), [("a", 1)], "prints 2 row(s), the query returns 1", id="rows"
        ),
        pytest.param(
            ("id", "n"),
            [("a", 1), ("b", None)],
            "row 2, n: prints 2, the query returns NULL",
            id="cell-null",
        ),
        pytest.param(
            ("id", "n"),
            [("a", 1), ("b", 3)],
            "row 2, n: prints 2, the query returns 3",
            id="cell",
        ),
    ],
)
def test_result_difference(
    columns: Sequence[str], rows: Sequence[Sequence[object]], difference: str | None
) -> None:
    """None when the table is the query's result; else its first difference."""
    printed = readme_sql.PrintedResult(1, False, ("id", "n"), (("a", "1"), ("b", "2")))

    assert readme_sql.result_difference(printed, columns, rows) == difference


@pytest.mark.parametrize(
    ("cells", "count"), [(("b",), 1), (("b", "2", "3"), 3)], ids=["missing", "extra"]
)
def test_result_difference_names_a_row_of_another_width(
    cells: tuple[str, ...], count: int
) -> None:
    """A row with a missing or an extra cell is named by its number."""
    printed = readme_sql.PrintedResult(1, False, ("id", "n"), (("a", "1"), cells))

    assert (
        readme_sql.result_difference(printed, ("id", "n"), [("a", 1), ("b", 2)])
        == f"row 2: prints {count} cell(s) for 2 column(s)"
    )


# --- printed results: the check -----------------------------------------------

#: A clean result (its caption on line 8) and a corrupted one (line 14), then a
#: block that expects no rows on the clean export and prints what the corrupted
#: one returns (caption on line 25).
RESULTS_README = """\
# Results

```sql
-- on the dimensional.yaml export
SELECT count(*) AS facts, sum(n)::BIGINT AS total FROM fact_x;
```

Result:

| facts | total |
|---:|---:|
| 2 | 3 |

Result on the corrupted extract:

| facts | total |
|---:|---:|
| 3 | 5 |

```sql
-- on the dimensional.yaml export
-- expect: no rows
SELECT id, count(*) AS copies FROM fact_x GROUP BY id HAVING count(*) > 1;
```

Result on the corrupted extract:

| id | copies |
|---|---:|
| b | 2 |
"""


def _corrupted_dataset(tmp_path: Path) -> Path:
    """The test dataset with row `b` doubled and a drifted column name."""
    path = tmp_path / "corrupted.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute(_DATASET_SQL)
        con.execute("INSERT INTO fact_x VALUES ('b', 2)")
        con.execute("ALTER TABLE ev RENAME COLUMN ts TO ts_drifted")
    return path


def test_right_results_on_both_exports_are_clean(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each result is compared on its own export, and the block expecting no rows
    expects them of the clean one only: no finding, three results compared. The
    prose name is checked on the clean export, not on the drifted one."""
    readme = _readme(tmp_path, f"{RESULTS_README}\nSee `ev.ts`.\n")

    code = readme_sql.main(
        [
            f"--export={_CONFIG}={_dataset(tmp_path)}",
            f"--corrupted={_CONFIG}={_corrupted_dataset(tmp_path)}",
            f"--readme={readme}",
        ]
    )

    assert capsys.readouterr().out.splitlines() == [
        "0 finding(s): 2 block(s) run, 1 expecting no rows,"
        " 3 printed result(s) compared, 0 block(s) with neither,"
        " 1 token(s) checked, 0 skipped (dataset not given)"
    ]
    assert code == 0


@pytest.mark.parametrize(
    ("right", "wrong", "line", "cause"),
    [
        pytest.param(
            "| 2 | 3 |",
            "| 2 | 4 |",
            8,
            "row 1, total: prints 4, the query returns 3",
            id="clean",
        ),
        pytest.param(
            "| 3 | 5 |",
            "| 3 | 6 |",
            14,
            "row 1, total: prints 6, the query returns 5",
            id="corrupted",
        ),
        pytest.param(
            "| b | 2 |",
            "| b | 3 |",
            26,
            "row 1, copies: prints 3, the query returns 2",
            id="corrupted_under_an_expectation",
        ),
    ],
)
def test_a_wrong_result_is_a_finding_on_its_caption(
    right: str, wrong: str, line: int, cause: str, tmp_path: Path
) -> None:
    """One wrong digit is one finding, on the line of the result's caption."""
    readme = _readme(tmp_path, RESULTS_README.replace(right, wrong))

    findings = readme_sql.check_readme(
        {_CONFIG: _dataset(tmp_path)}, {_CONFIG: _corrupted_dataset(tmp_path)}, readme
    )

    assert [(f.line, f.cause) for f in findings] == [(line, cause)]


def test_an_error_on_the_corrupted_export_is_on_the_caption(tmp_path: Path) -> None:
    """A query the clean export answers and the drifted one cannot: one finding,
    on the corrupted result's caption."""
    readme = _readme(
        tmp_path,
        "```sql\nSELECT count(ts) AS n FROM ev;\n```\n"
        "Result on the corrupted extract:\n\n| n |\n|---|\n| 1 |\n",
    )

    findings = readme_sql.check_readme(
        {_CONFIG: _dataset(tmp_path)}, {_CONFIG: _corrupted_dataset(tmp_path)}, readme
    )

    assert [f.line for f in findings] == [4]
    assert findings[0].cause.startswith("error: Binder Error: ")


def test_corrupted_alone_runs_only_the_corrupted_results(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no `--export`, a wrong clean result, an unanswered query and an
    unknown prose name are not looked at: the two corrupted results are compared
    and the three clean runs are skipped."""
    text = RESULTS_README.replace("| 2 | 3 |", "| 2 | 4 |")
    readme = _readme(
        tmp_path, f"{text}\n```sql\nSELECT nope;\n```\n\nSee `fact_x.nope`.\n"
    )

    code = readme_sql.main(
        [
            f"--corrupted={_CONFIG}={_corrupted_dataset(tmp_path)}",
            f"--readme={readme}",
        ]
    )

    assert capsys.readouterr().out.splitlines() == [
        "0 finding(s): 2 block(s) run, 0 expecting no rows,"
        " 2 printed result(s) compared, 0 block(s) with neither,"
        " 0 token(s) checked, 3 skipped (dataset not given)"
    ]
    assert code == 0


def test_a_corrupted_result_without_its_dataset_is_skipped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With only the clean export, each corrupted result's run is skipped and
    counted."""
    readme = _readme(tmp_path, RESULTS_README)

    code = readme_sql.main(
        [f"--export={_CONFIG}={_dataset(tmp_path)}", f"--readme={readme}"]
    )

    assert capsys.readouterr().out.splitlines() == [
        "0 finding(s): 2 block(s) run, 1 expecting no rows,"
        " 1 printed result(s) compared, 0 block(s) with neither,"
        " 0 token(s) checked, 2 skipped (dataset not given)"
    ]
    assert code == 0


def test_a_corrupted_result_naming_no_export_among_several_is_a_finding(
    tmp_path: Path,
) -> None:
    """With two corrupted datasets and no clean one, only the block that prints a
    corrupted result must name its export."""
    readme = _readme(
        tmp_path,
        "```sql\nSELECT 1 AS n;\n```\n\n```sql\nSELECT 2 AS n;\n```\n"
        "Result on the corrupted extract:\n\n| n |\n|---|\n| 2 |\n",
    )
    corrupted = {
        _CONFIG: _corrupted_dataset(tmp_path),
        "source.yaml": _source_dataset(tmp_path),
    }

    findings = readme_sql.check_readme({}, corrupted, readme)

    assert [(f.line, f.cause) for f in findings] == [
        (
            5,
            "names no export: add a leading `-- on the <config> export` line"
            " (exports given: dimensional.yaml, source.yaml)",
        )
    ]


def test_no_dataset_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Neither `--export` nor `--corrupted`: exit 2."""
    with pytest.raises(SystemExit) as exited:
        readme_sql.main([f"--readme={_readme(tmp_path, CLEAN_README)}"])

    assert exited.value.code == 2
    assert "give at least one --export or --corrupted" in capsys.readouterr().err


def test_a_config_may_be_given_once_per_flag(tmp_path: Path) -> None:
    """A CONFIG repeated under `--corrupted` exits 2 (once under each flag is
    the usual call)."""
    corrupted = f"--corrupted={_CONFIG}={_corrupted_dataset(tmp_path)}"

    with pytest.raises(SystemExit) as exited:
        readme_sql.main([corrupted, corrupted, f"--readme={tmp_path / 'README.md'}"])

    assert exited.value.code == 2
