"""Tests for the page numbers check, `tools/qa/page_numbers.py`.

The check is data-only, so the world is written here: one table of three groups
exported as `base`, a page and a config that describe it. The last tests read the
published worlds' own pages, without data: every quote of
`docs/qa/page-numbers/<world>.sql` stands on its page and every figure has an entry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._gate_runs import REPO_ROOT, load_tool

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

page_numbers = load_tool("tools/qa/page_numbers.py", "qa_page_numbers")

_EXAMPLES = REPO_ROOT / "docs" / "examples"
_QUERIES = REPO_ROOT / "docs" / "qa" / "page-numbers"

_PAGE = """\
# Groups

There are 3 groups and four
people; the largest group has 50.0% of them.

| Group | People |
|---|---|
| a | 2 |

Result:

| n |
|---|
| 99 |

```bash
run --port 8080
```
"""

_CONFIG = """\
# 77 things in a comment
title: Groups
base:
  rename:
    - table: records__group
      description: >-
        One row per group,
        3 of them.
      columns: {name: "88 is no text"}
"""

_ENTRIES = """\
-- @ README.md
-- > There are {} groups and {} people; {the largest group} has {}% of them.
SELECT count(*), sum(people), max(people) > 1, 100.0 * max(people) / sum(people)
FROM base.groups;

-- @ README.md
-- > | a | {} |
SELECT people FROM base.groups WHERE name = 'a';

-- @ *.yaml
-- > One row per group, {} of them.
SELECT count(*) FROM base.groups;
"""


@pytest.fixture
def world(tmp_path: Path) -> Path:
    """A world directory: a page, a config and, beside it, its base export."""
    directory = tmp_path / "groups"
    directory.mkdir()
    (directory / "README.md").write_text(_PAGE, encoding="utf-8")
    (directory / "base.yaml").write_text(_CONFIG, encoding="utf-8")
    with duckdb.connect(str(tmp_path / "base.duckdb")) as con:
        con.execute("CREATE TABLE groups (name VARCHAR, people INTEGER)")
        con.execute("INSERT INTO groups VALUES ('a', 2), ('b', 1), ('c', 1)")
    return directory


def _run(world: Path, entries: str, *options: str) -> int:
    """The check on the world with the given query file, on its export unless the
    options say `--pages-only`."""
    queries = world.parent / "groups.sql"
    queries.write_text(entries, encoding="utf-8")
    data: Sequence[str] = ("--export", f"base={world.parent / 'base.duckdb'}")
    if "--pages-only" in options:
        data = ()
    return page_numbers.main(
        ["--world", str(world), "--queries", str(queries), *data, *options]
    )


def test_a_page_its_queries_state_is_clean(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Digits, a number word, a rounded share, words that hold, a table row and a
    folded config text; a printed result, a fence and a comment are not read."""
    assert _run(world, _ENTRIES) == 0
    assert "5 figures (5 with a query" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("said", "instead", "finding"),
    [
        ("3 groups", "4 groups", "README.md:3: the page says 4, the query says 3"),
        ("four", "five", "README.md:3: the page says five, the query says 4"),
        ("50.0%", "50.1%", "README.md:4: the page says 50.1, the query says 50.0"),
    ],
)
def test_a_figure_that_differs_is_found_at_its_line(
    world: Path,
    capsys: pytest.CaptureFixture[str],
    said: str,
    instead: str,
    finding: str,
) -> None:
    """The finding names the page's line, what it says and what the query says."""
    page = world / "README.md"
    page.write_text(page.read_text("utf-8").replace(said, instead), encoding="utf-8")

    assert _run(world, _ENTRIES) == 1
    assert finding in capsys.readouterr().out


def test_words_that_do_not_hold_are_found(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pair of braces with words in it fails when its column is not true."""
    entries = _ENTRIES.replace("max(people) > 1", "max(people) > 2")

    assert _run(world, entries) == 1
    assert 'does not hold: "the largest group"' in capsys.readouterr().out


def test_a_figure_with_no_entry_is_found_without_data(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Coverage needs no export; a figure outside a quote's braces is not covered."""
    entries = _ENTRIES.replace("{} groups and", "3 groups and")

    assert _run(world, entries, "--pages-only") == 1
    assert "README.md:3: no query for 3:" in capsys.readouterr().out


def test_a_quote_no_longer_on_the_page_is_found(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An entry cannot outlive its sentence, whichever kind of entry it is."""
    gone = "\n-- @ README.md\n-- no query: a count of lessons\n-- > two lessons\n"

    assert _run(world, _ENTRIES + gone, "--pages-only") == 1
    assert 'groups.sql:14: not on README.md: "two lessons"' in capsys.readouterr().out


def test_a_declared_figure_needs_no_query(world: Path) -> None:
    """`no query` covers its whole quote."""
    page = world / "README.md"
    page.write_text(_PAGE + "\nThe two lessons are below.\n", encoding="utf-8")
    entry = "\n-- @ README.md\n-- no query: a count of lessons\n-- > two lessons\n"

    assert _run(world, _ENTRIES) == 1
    assert _run(world, _ENTRIES + entry) == 0


@pytest.mark.parametrize(
    ("sql", "cause"),
    [
        ("SELECT count(*) FROM base.gone;", "error: Catalog Error"),
        ("SELECT 1, 2;", "wants 1 row of 1 columns, got 1 of 2"),
        ("SELECT people FROM base.groups;", "got 3 of 1"),
    ],
)
def test_a_query_that_answers_nothing_is_a_finding(
    world: Path, capsys: pytest.CaptureFixture[str], sql: str, cause: str
) -> None:
    """A query that errs, or returns another shape than its braces, is reported at
    its own line."""
    entries = _ENTRIES.replace("SELECT count(*) FROM base.groups;\n", sql + "\n")

    assert _run(world, entries) == 1
    out = capsys.readouterr().out
    assert "groups.sql:10:" in out
    assert cause in out


@pytest.mark.parametrize(
    "entries",
    [
        "-- @ README.md\nSELECT 1;\n",
        "-- @ README.md\n-- > 3 groups\n",
        "-- @ README.md\n-- > 3 groups\n-- no query: why\nSELECT 1;\n",
        "-- @ README.md\n-- > 3 groups\n-- > four\nSELECT 1;\n",
        "-- @ README.md\n-- > {} groups\nSELECT 3;\n--@ README.md\n-- > four\nSELECT 4;\n",
    ],
)
def test_a_malformed_entry_is_unreadable(world: Path, entries: str) -> None:
    """No quote; neither query nor reason; both; two quotes for one query; a
    mistyped header, which would hide the entry below it."""
    assert _run(world, entries, "--pages-only") == 3


def test_both_ends_of_a_range_are_figures(
    world: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`40-60` is two figures and `2026-03-06` one."""
    page = world / "README.md"
    page.write_text(_PAGE + "\nFrom 40-60 on 2026-03-06.\n", encoding="utf-8")

    assert _run(world, _ENTRIES) == 1
    out = capsys.readouterr().out
    found = [line.split(": ")[1] for line in out.splitlines() if "no query for" in line]
    assert found == ["no query for 40", "no query for 60", "no query for 2026-03-06"]


def test_stream_files_are_read_by_topic(world: Path, tmp_path: Path) -> None:
    """A topic is `stream."<file>"`, its fields JSON."""
    feed = tmp_path / "feed"
    feed.mkdir()
    line = '{"op": "c", "after": {"n": "1"}}\n'
    (feed / "groups.main.jsonl").write_text(line * 3, encoding="utf-8")
    entries = _ENTRIES.replace(
        "SELECT count(*) FROM base.groups;",
        "SELECT count(*) FROM stream.\"groups.main\" WHERE (after ->> 'n') = '1';",
    )

    assert _run(world, entries, "--stream", str(feed)) == 0


@pytest.mark.parametrize(
    "name", sorted({p.parent.name for p in _EXAMPLES.glob("*/*.yaml")})
)
def test_every_figure_of_a_published_page_has_an_entry(
    name: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without data: whether the queries still say it is the merge gate's to run."""
    code = page_numbers.main(
        ["--world", str(_EXAMPLES / name), "--queries", str(_QUERIES / f"{name}.sql")]
        + ["--pages-only"]
    )

    assert code == 0, capsys.readouterr().out
