"""Tests for the naming review's tool, `tools/qa/naming_review.py`: one warehouse
of one table with its manifest, one stream topic, and an approved list."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._gate_runs import load_tool

if TYPE_CHECKING:
    from pathlib import Path

naming_review = load_tool("tools/qa/naming_review.py", "qa_naming_review")

_COLUMNS = [
    {"name": "stay_id", "type": "BIGINT", "description": "The stay."},
    {"name": "run", "type": "BIGINT", "description": "Which stay it is."},
    {
        "name": "ward_id",
        "type": "VARCHAR",
        "description": "The ward the seize took.",
        "references": [{"table": "dim_ward", "column": "ward_id"}],
    },
]


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """A directory of `wh.duckdb`, its manifest, `feed/` and `approved.txt`."""
    with duckdb.connect(str(tmp_path / "wh.duckdb")) as con:
        con.execute("CREATE TABLE fact_stay (stay_id INT, run INT, ward_id VARCHAR)")
        con.execute("INSERT INTO fact_stay VALUES (0, 1, 'W1'), (1, 1, 'W2')")
    table = {"name": "fact_stay", "description": "One stay.", "columns": _COLUMNS}
    manifest = tmp_path / "wh-dimensional-manifest.json"
    manifest.write_text(json.dumps({"tables": [table]}), encoding="utf-8")
    feed = tmp_path / "feed"
    feed.mkdir()
    message = {"seq": 1, "entity": "stay", "after": {"beds": "4"}}
    (feed / "stay.jsonl").write_text(json.dumps(message) + "\n", encoding="utf-8")
    return tmp_path


def _run(data: Path, action: str, approved: str, *options: str) -> int:
    """The tool on the fixture's exports with an approved list."""
    (data / "approved.txt").write_text(approved, encoding="utf-8")
    return naming_review.main(
        [action, "--world", "ward", "--export", f"dimensional={data / 'wh.duckdb'}"]
        + ["--stream", str(data / "feed"), "--approved", str(data / "approved.txt")]
        + list(options)
    )


def test_scan_finds_engine_words_in_names_and_descriptions(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A table's column, a message's field and a description, each with its word."""
    assert _run(data, "scan", "") == 1
    out = capsys.readouterr().out
    assert "dimensional fact_stay.run: name: run" in out
    assert "dimensional fact_stay.ward_id: description: seize" in out
    assert "stream stay.entity: name: entity" in out
    assert "3 engine words" in out


def test_an_approved_name_is_not_raised_again(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An approval covers a name, by pattern or in full, never a description; one
    of this world that nothing has is stale, one for every world is not."""
    approved = (
        "# why names stay\n"
        "* stream *.entity # the envelope's\n"
        "* source *.gone # any world's\n"
        "ward dimensional fact_stay.run # a ward's own word\n"
        "ward dimensional fact_stay.ward_id # does not cover its text\n"
        "ward dimensional fact_bed # gone\n"
    )

    assert _run(data, "scan", approved) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == [
        "dimensional fact_stay.ward_id: description: seize",
        "stale approval: dimensional fact_bed",
    ]
    assert "1 engine words, 1 stale approvals" in lines[2]


def test_pages_keep_the_descriptions_apart(data: Path) -> None:
    """The first page has names, types, joins, values, the note and the settled
    names; a stream's text value has its quotes and a number has none; only the
    second page has descriptions."""
    approved = "ward dimensional fact_stay.run # a ward's own word\n"
    note = ("--note", "the feed is unlabelled")

    assert _run(data, "pages", approved, "--out", str(data / "out"), *note) == 0
    names = (data / "out" / "ward-names.md").read_text(encoding="utf-8")
    described = (data / "out" / "ward-described.md").read_text(encoding="utf-8")
    assert "| ward_id | VARCHAR | dim_ward.ward_id | W1 ; W2 |" in names
    assert '| after.beds | "4" |' in names
    assert "| seq | 1 |" in names
    assert "the feed is unlabelled" in names
    assert "- dimensional `fact_stay.run`: a ward's own word" in names
    assert "The stay." not in names
    assert "- `stay_id`: The stay." in described


def test_a_malformed_approval_is_unreadable(data: Path) -> None:
    """An approval says why the name stays."""
    assert _run(data, "scan", "ward dimensional fact_stay.run\n") == 3
