"""Tests for the profiler, `tools/qa/profile.py`.

The profiler is data-only (duckdb + stdlib), so its inputs are written here
directly: a DuckDB dataset of named tables and a directory of JSONL topics.
Each signature is asserted as the exact line the page lists, so a signature
that goes missing or is named twice fails.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._matrix_worlds import load_tool

if TYPE_CHECKING:
    from pathlib import Path

profile = load_tool("tools/qa/profile.py", "qa_profile")

#: The test dataset: a clean table, an empty one, one with an all-NULL and a
#: 40 %-NULL column, and a dimension whose rows exceed its distinct keys.
_DATASET_SQL = """
CREATE TABLE clean (id VARCHAR, n BIGINT);
INSERT INTO clean VALUES ('a', 1), ('b', 2), ('c', 3);
CREATE TABLE empty (id VARCHAR);
CREATE TABLE sparse (id VARCHAR, gone VARCHAR, part BIGINT);
INSERT INTO sparse VALUES
    ('a', NULL, 1), ('b', NULL, 2), ('c', NULL, 3), ('d', NULL, NULL), ('e', NULL, NULL);
CREATE TABLE dim_member (member_id VARCHAR, plan VARCHAR);
INSERT INTO dim_member VALUES ('m1', 'basic'), ('m1', 'plus'), ('m2', 'basic');
"""


def _write_dataset(path: Path) -> Path:
    """The test dataset at `path`."""
    with duckdb.connect(str(path)) as con:
        con.execute(_DATASET_SQL)
    return path


def _write_topic(path: Path, ops: list[str]) -> None:
    """A JSONL topic of one event per op, with a blank line between two."""
    lines = [json.dumps({"op": op, "after": {"id": n}}) for n, op in enumerate(ops)]
    path.write_text("\n\n".join(lines) + "\n", encoding="utf-8")


def test_dataset_rows_and_signatures(tmp_path: Path) -> None:
    """Row counts are exact; each signature is named once, none for the clean
    table."""
    tables = profile.profile_dataset(_write_dataset(tmp_path / "x.duckdb"))

    assert [(t.name, t.rows) for t in tables] == [
        ("clean", 3),
        ("dim_member", 3),
        ("empty", 0),
        ("sparse", 5),
    ]
    sparse = {c.name: c.null_fraction for c in tables[3].columns}
    assert sparse == {"id": 0.0, "gone": 1.0, "part": 0.4}
    assert tables[2].columns[0].null_fraction == 0.0
    assert profile.signatures(tables) == [
        "dim_member: 3 rows over 2 distinct member_id",
        "empty: 0 rows",
        "sparse.gone: 100 % NULL",
        "sparse.part: 40.0 % NULL",
    ]


def test_page_lists_the_columns_over_the_null_flag(tmp_path: Path) -> None:
    """`main` writes the page: the table of tables, the signatures, and each
    column over 30 % NULL under its table."""
    dataset = _write_dataset(tmp_path / "x.duckdb")
    page = tmp_path / "page.md"

    code = profile.main(["--dataset", str(dataset), "--title", "T", "--out", str(page)])

    text = page.read_text(encoding="utf-8")
    assert code == 0
    assert text.startswith("# T\n")
    assert "| sparse | 5 | 3 | 5 |" in text
    assert "- sparse.gone: 100 % NULL" in text
    assert "### sparse\n\n- gone (VARCHAR): 100.0 %\n- part (BIGINT): 40.0 %" in text
    assert "### clean" not in text


def test_stream_events_and_ops_per_topic(tmp_path: Path) -> None:
    """Two topics: events and ops per topic exact, topics in name order."""
    _write_topic(tmp_path / "b_orders.jsonl", ["c", "u", "u", "d"])
    _write_topic(tmp_path / "a_members.jsonl", ["c", "c"])

    topics = profile.profile_stream(tmp_path)

    assert [(t.topic, t.events, t.ops) for t in topics] == [
        ("a_members", 2, {"c": 2}),
        ("b_orders", 4, {"c": 1, "d": 1, "u": 2}),
    ]


def test_directory_without_topics_exits_3(tmp_path: Path) -> None:
    """A stream directory with no `*.jsonl` file is unreadable input: exit 3,
    no page."""
    (tmp_path / "notes.txt").write_text("not a topic\n", encoding="utf-8")
    page = tmp_path / "page.md"

    code = profile.main(
        ["--stream-dir", str(tmp_path), "--title", "T", "--out", str(page)]
    )

    assert code == profile.UNREADABLE_EXIT == 3
    assert not page.exists()


def test_dataset_that_is_not_a_database_exits_3(tmp_path: Path) -> None:
    """A dataset path holding no DuckDB database is unreadable input: exit 3,
    no page."""
    dataset = tmp_path / "x.duckdb"
    dataset.write_text("not a database\n", encoding="utf-8")
    page = tmp_path / "page.md"

    code = profile.main(["--dataset", str(dataset), "--title", "T", "--out", str(page)])

    assert code == 3
    assert not page.exists()


@pytest.mark.parametrize(
    "event",
    [
        pytest.param("[1, 2]", id="not_an_object"),
        pytest.param('{"after": {"id": 1}}', id="no_op"),
        pytest.param('{"op": 1}', id="op_not_a_string"),
    ],
)
def test_event_without_a_string_op_exits_3(event: str, tmp_path: Path) -> None:
    """A topic line that is not a JSON object carrying a string `op` is
    unreadable input: exit 3 naming the file and line, no page."""
    _write_topic(tmp_path / "a.jsonl", ["c"])
    with (tmp_path / "a.jsonl").open("a", encoding="utf-8") as f:
        f.write(event + "\n")
    page = tmp_path / "out" / "page.md"

    code = profile.main(
        ["--stream-dir", str(tmp_path), "--title", "T", "--out", str(page)]
    )

    assert code == 3
    assert not page.exists()
    with pytest.raises(ValueError, match=r"a\.jsonl:2: not a JSON object carrying"):
        profile.profile_topic(tmp_path / "a.jsonl")
