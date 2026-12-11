"""Tests for the README SQL check, `tools/qa/readme_sql.py`.

The check is data-only (duckdb + stdlib), so every dataset is written here: a
fact table of two rows and an event table with one TIMESTAMPTZ at midnight
UTC. Each README is a string written beside it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._gate_runs import REPO_ROOT
from qa._matrix_worlds import load_tool

if TYPE_CHECKING:
    from pathlib import Path

readme_sql = load_tool("tools/qa/readme_sql.py", "qa_readme_sql")

TOOL = REPO_ROOT / "tools" / "qa" / "readme_sql.py"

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
    ```yaml and a bare fence are ignored; the expectation flag needs the exact
    first non-blank line."""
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

    assert readme_sql.check_readme(dataset, readme) == []
    assert readme_sql.main(["--dataset", str(dataset), "--readme", str(readme)]) == 0


def test_syntax_error_is_one_finding(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A block that raises is one finding naming its line; exit 1."""
    dataset = _dataset(tmp_path)
    readme = _readme(tmp_path, "# Broken\n\n```sql\nSELEC id FROM fact_x;\n```\n")

    findings = readme_sql.check_readme(dataset, readme)

    assert [(f.readme, f.line) for f in findings] == [(readme, 3)]
    assert findings[0].cause.startswith("error: ")
    assert "\n" not in findings[0].cause
    assert readme_sql.main(["--dataset", str(dataset), "--readme", str(readme)]) == 1
    assert f"{readme}:3: error: " in capsys.readouterr().out


def test_expectation_returning_rows_is_one_finding(tmp_path: Path) -> None:
    """An expectation block returning two rows is one finding with the count
    and the first row."""
    dataset = _dataset(tmp_path)
    readme = _readme(tmp_path, EXPECT_TWO_ROWS)

    findings = readme_sql.check_readme(dataset, readme)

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

    findings = readme_sql.check_readme(dataset, readme)

    assert [(f.line, f.cause) for f in findings] == [
        (4, "unknown column fact_x.missing_col")
    ]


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
        [sys.executable, str(TOOL), "--dataset", str(dataset), "--readme", str(readme)],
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
        ["--dataset", str(dataset), "--readme", str(clean), "--readme", str(two)]
    )

    assert code == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "1 finding(s): 3 block(s) run, 2 with an expectation, 1 token(s) checked"
    )


def test_unreadable_dataset_exits_3(tmp_path: Path) -> None:
    """A dataset that is not a DuckDB file exits 3."""
    dataset = tmp_path / "x.duckdb"
    dataset.write_text("not a database", encoding="utf-8")
    readme = _readme(tmp_path, CLEAN_README)

    assert readme_sql.main(["--dataset", str(dataset), "--readme", str(readme)]) == 3


def test_missing_readme_exits_3(tmp_path: Path) -> None:
    """A README that cannot be read exits 3."""
    dataset = _dataset(tmp_path)

    code = readme_sql.main(
        ["--dataset", str(dataset), "--readme", str(tmp_path / "absent.md")]
    )

    assert code == 3


def test_no_readme_exits_2(tmp_path: Path) -> None:
    """No `--readme` is a usage error: exit 2."""
    with pytest.raises(SystemExit) as exited:
        readme_sql.main(["--dataset", str(_dataset(tmp_path))])

    assert exited.value.code == 2
