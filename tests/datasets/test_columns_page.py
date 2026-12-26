"""Tests for tools/columns_page.py: the page of a dataset pack that explains the
columns every raw table has, to a reader who knows neither forge nor the
format's contract."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import duckdb
import pytest
from _support.clock_change_world import INVOICES, START, write_clock_change_world
from _support.emit_rows import member_columns, role_elements
from _support.marked_times_world import write_marked_times_emit
from _support.sidecar_builder import (
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import write_spanning_presentation
from _support.word_guard import guarded_words
from qa._gate_runs import load_tool
from reader._emit_helpers import write_minimal_emit

from fabulexa_forge.exporters.companion.dictionary import STRUCTURAL_DESCRIPTIONS
from fabulexa_forge.reader import open_emit

if TYPE_CHECKING:
    from pathlib import Path

columns_page = load_tool("tools/columns_page.py", "columns_page")

_IN_NANOSECONDS = "In nanoseconds, see [Times](#times)."


def _page(emit_dir: Path) -> str:
    """The page of the bundle in `emit_dir`."""
    with open_emit(emit_dir) as emit:
        text = columns_page.render_columns_page(emit.sidecar)
    assert isinstance(text, str)
    return text


def _rows(page: str) -> dict[tuple[str, str], tuple[str, str]]:
    """(family, column) -> (what it says, its definition), off the page's
    tables; `(some tables)` stays on the column's name."""
    rows: dict[tuple[str, str], tuple[str, str]] = {}
    for section in page.split("\n### In ")[1:]:
        heading, body = section.split("\n", 1)
        family = next(
            f for f in ("history", "records", "membership") if f"`{f}" in heading
        )
        for line in body.split("\n## ", 1)[0].splitlines():
            if line.startswith("| `"):
                name, says, definition = line.strip("| ").split(" | ")
                rows[family, name.replace("`", "")] = (says, definition)
    return rows


def _sql(page: str, holding: str) -> str:
    """The one query on the page that holds `holding`."""
    (query,) = [q for q in re.findall(r"```sql\n(.*?)```", page, re.S) if holding in q]
    return str(query)


@pytest.fixture(scope="module")
def full_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A bundle that has every structural column."""
    path = tmp_path_factory.mktemp("columns_page") / "emit"
    path.mkdir()
    write_spanning_presentation(path, 1001, "CR-", 2, 1)
    return path


@pytest.fixture(scope="module")
def full_page(full_dir: Path) -> str:
    """The page of that bundle."""
    return _page(full_dir)


# ---------------------------------------------------------------------------
# What stands on the page
# ---------------------------------------------------------------------------


def test_every_column_has_forge_s_sentence_and_the_contract_s_definition(
    full_dir: Path, full_page: str
) -> None:
    """Each structural column of the bundle has a row under its family: the
    sentence an export's README gives, the page's own note, the unit, and the
    contract's text."""
    with open_emit(full_dir) as emit:
        columns = emit.sidecar.documentation().structural_columns()
    rows = _rows(full_page)

    assert {(c.family, c.name) for c in columns} == set(STRUCTURAL_DESCRIPTIONS)
    assert len(rows) == len(columns)
    for column in columns:
        name = column.name if column.in_every_table else f"{column.name} (some tables)"
        says, definition = rows[column.family, name]
        key = (column.family, column.name)
        assert says == " ".join(
            [
                STRUCTURAL_DESCRIPTIONS[key],
                *([columns_page._NOTES[key]] if key in columns_page._NOTES else []),
                *([_IN_NANOSECONDS] if column.doc.unit == "ns" else []),
            ]
        )
        assert definition.replace("`", "") == column.doc.description


def test_a_column_or_table_the_bundle_lacks_is_not_on_the_page(tmp_path: Path) -> None:
    """A bundle with one type, no reference, no code and no list."""
    page = _page(write_minimal_emit(tmp_path))
    rows = _rows(page)

    assert {family for family, _ in rows} == {"history", "records"}
    assert ("records", "record_index") in rows
    assert not [name for _, name in rows if "(some tables)" in name]
    assert "membership__" not in page
    assert "presentation" not in page
    assert "does not say on which date it starts. It ends at 0 nanoseconds" in page


def test_the_page_says_what_history_leaves_out(full_page: str) -> None:
    """The contract's end-of-instant rule, which no column's text holds."""
    section = full_page.split("## What `history` leaves out\n", 1)[1].split("\n## ")[0]

    assert re.findall(r"^- \*\*(.+?)[.,]\*\*", section, re.M) == [
        "A state passed through in no time",
        "A change taken back at the same moment",
        "The same value written again",
        "A property that is not followed",
    ]
    assert "counting rows does not count events" in section
    assert "a link whose details changed has one row for each version" in section


def test_a_placeholder_name_is_in_backticks(full_page: str) -> None:
    """Markdown drops a bare `<kind>` as a tag it does not know."""
    prose = re.sub(r"```.*?```|`[^`\n]*`", "", full_page, flags=re.S)

    assert "<" not in prose
    assert "`records__<kind>.record_id`" in full_page
    assert "`types[<kind>].origins`" in full_page


def _times(page: str) -> str:
    """The first paragraph of the page's section on times, on one line."""
    section = page.split("## Times\n\n", 1)[1]
    return section.split("\n\n", 1)[0].replace("\n", " ")


_SAYS_WHICH_KIND = (
    "Every time in the columns below is a whole number of nanoseconds since the start"
    " of the data. A `prop__` or `elem__` column that holds a time is in nanoseconds"
    ' too, and `base.json` says which kind with `"time"`: `"instant"` is a moment,'
    ' counted from the same start; `"duration"` is a length of time.'
)


def test_the_page_says_how_a_date_is_told_from_a_length(tmp_path: Path) -> None:
    """By `"time"`; and, only where a column has the unit without it, that the
    data does not say."""
    emit_dir = write_marked_times_emit(tmp_path / "emit")
    assert _times(_page(emit_dir)) == (
        f'{_SAYS_WHICH_KIND} Where a column with `"unit": "ns"` has no `"time"`, the'
        " data does not say, and only its description can tell."
    )

    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    for table in sidecar["tables"]:
        for column in table["columns"]:
            if column.get("unit") == "ns":
                column["time"] = "duration"
    (emit_dir / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
    assert _times(_page(emit_dir)) == _SAYS_WHICH_KIND


def test_a_bundle_without_marks_keeps_the_text_without_them(tmp_path: Path) -> None:
    """An emit made before the attribute, or whose author said nothing."""
    page = _page(write_marked_times_emit(tmp_path / "emit", marked=False))

    assert _times(page) == (
        "Every time in the columns below is a whole number of nanoseconds since the"
        ' start of the data. A `prop__` column with `"unit": "ns"` in `base.json` is in'
        " nanoseconds too, but may hold a length of time instead of a moment."
    )


# ---------------------------------------------------------------------------
# The reader's words
# ---------------------------------------------------------------------------


def test_only_the_definitions_use_the_makers_words(full_page: str) -> None:
    """Outside the definition column and the list that explains its words, no
    guarded word stands on the page."""
    before, _ = full_page.split("## Words in the definitions\n", 1)
    lines = [
        line.rsplit(" | ", 1)[0] if line.count(" | ") == 2 else line
        for line in before.splitlines()
    ]

    assert guarded_words("\n".join(lines)) == []


def test_each_makers_word_in_a_definition_is_explained(full_page: str) -> None:
    """Every guarded word a definition uses is the head of an entry, and no
    entry is without a definition that uses it."""
    _, words = full_page.split("## Words in the definitions\n", 1)
    heads = re.findall(r"^- \*\*(.+?)\*\*: ", words, re.M)
    definitions = " ".join(definition for _, definition in _rows(full_page).values())

    assert set(guarded_words(definitions)) <= {
        word for head in heads for word in re.findall(r"[a-z]+", head)
    }
    assert heads == [head for head, _, _ in columns_page._WORDS]


def test_a_note_belongs_to_a_structural_column() -> None:
    """A note under a key the contract no longer has would be lost unsaid."""
    assert set(columns_page._NOTES) <= set(STRUCTURAL_DESCRIPTIONS)


# ---------------------------------------------------------------------------
# The queries
# ---------------------------------------------------------------------------


def test_the_time_query_gives_the_wall_clock_of_the_dataset(tmp_path: Path) -> None:
    """The page's query runs as it stands and gives Portland's clock on both
    sides of its clock changes; the start and the end are on that clock too."""
    emit_dir = write_clock_change_world(tmp_path / "emit")
    page = _page(emit_dir)

    with duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True) as con:
        result = con.execute(_sql(page, "TIMESTAMPTZ")).fetchall()

    moments = sorted(
        (moment, invoice)
        for invoice, (raised, changes) in INVOICES.items()
        for moment in (raised, *(changed for changed, _ in changes))
    )
    zone = ZoneInfo("America/Los_Angeles")
    assert [(row[1], row[4]) for row in result] == [
        (
            invoice,
            datetime.fromtimestamp(START.timestamp() + moment / 10**9, zone).replace(
                tzinfo=None, fold=0
            ),
        )
        for moment, invoice in moments
    ]
    assert (
        "Here 0 is 2025-10-30 00:00:00, and the data ends at 2026-03-12 00:00:00"
        " (America/Los_Angeles)."
    ) in page


def test_the_join_query_finds_the_record_pointed_to(
    full_dir: Path, full_page: str
) -> None:
    """The page's example join, on a bundle that has its two tables."""
    with duckdb.connect(str(full_dir / "run.duckdb"), read_only=True) as con:
        result = con.execute(_sql(full_page, "ref_index__customer")).fetchall()

    assert sorted(result) == [("o01", "k01"), ("o02", "k02"), ("o03", "k01")]
    assert "The tables in this example stand for yours" in full_page


# ---------------------------------------------------------------------------
# Nothing of the world itself
# ---------------------------------------------------------------------------


def _write_named_world(dest: Path, word: str) -> Path:
    """A bundle that names everything a world names with `word`: a type, its
    properties, a reference, a process and its state, an origin, every text."""
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name=f"{word}_firm",
                role="dimension",
                origins=(OriginDecl(f"arrives:{word}", "arrives", name=word),),
                properties=(
                    prop_column(
                        f"prop__{word}_margin",
                        "DOUBLE",
                        history_tracked=True,
                        temporal_class="tracked",
                        description=f"The {word} margin.",
                    ),
                    *reference_columns(
                        f"{word}_buyer",
                        f"{word}_firm",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
                lifecycles=(f"{word}_deal",),
                element_columns={
                    collection: (
                        *role_elements(),
                        {"name": "elem__role_name", "type": "VARCHAR"},
                        *member_columns("bound", (f"{word}_firm",)),
                    )
                    for collection in ("roles__bound", "roles__output")
                },
                description=f"A {word} firm.",
            ),
        ),
        lifecycles=(
            LifecycleDecl(
                name=f"{word}_deal",
                initial_state=f"{word}_open",
                states=(StateDecl(f"{word}_open", description=f"Is {word}."),),
                roles=(),
            ),
        ),
        rows={},
        extra={
            "scenario_name": f"The {word} world",
            "scenario_description": f"Everything here is {word}.",
        },
    )
    return dest


def test_the_page_names_nothing_of_the_world(tmp_path: Path) -> None:
    """Two worlds of one shape with other names have the same page, so the page
    of a world without an atlas cannot name what that world hides."""
    page = _page(_write_named_world(tmp_path / "a", "hushed"))

    assert "hushed" not in page.lower()
    assert page == _page(_write_named_world(tmp_path / "b", "plainly"))
    assert ("records", "ref_index__<name>") in _rows(page)
    assert "membership" in {family for family, _ in _rows(page)}
