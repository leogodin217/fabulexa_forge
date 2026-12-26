"""Tests for the README's fixed text: the coverage line, "How to read these
tables" and the lines under a table's heading, each for the exports it is true
of and no other. Every expected sentence is written out here, so a change of
wording is a change of this file too."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal
from zoneinfo import ZoneInfo

import pytest
from _support.table_shapes import bare_shape

from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
from fabulexa_forge.exporters.companion.reading_guide import (
    coverage_line,
    how_to_read,
    shape_lines,
)
from fabulexa_forge.exporters.date_dimension import CalendarSource
from fabulexa_forge.exporters.query_spec import ColumnReference, TableReport

if TYPE_CHECKING:
    from fabulexa_forge.anchor import TemporalGrain
    from fabulexa_forge.exporters.query_spec import TableForm

    Mode = Literal["dimensional", "source", "base"]
    Format = Literal["csv", "duckdb"]
    WriteMode = Literal["create", "append", "replace", "upsert"]

_HOUR = 3_600_000_000_000
_DAY = 24 * _HOUR
_SLICE = 10 * _DAY

_UTC = EffectiveAnchor(datetime(2024, 1, 1, tzinfo=ZoneInfo("UTC")), ZoneInfo("UTC"))
_WITH_SECONDS = replace(
    _UTC, start_instant=datetime(2024, 1, 1, 8, 0, 30, tzinfo=ZoneInfo("UTC"))
)
_NEW_YORK = EffectiveAnchor(
    datetime(2024, 3, 9, 12, tzinfo=ZoneInfo("America/New_York")),
    ZoneInfo("America/New_York"),
)
"""Noon on the day before the clocks go forward."""


def _next_window(end_ns: int) -> WindowedArtifactState:
    """What a target holds after a `--next` window ending at `end_ns`."""
    return WindowedArtifactState(
        regime="calendar", label="w", next_window_index=1, start_ns=0, end_ns=end_ns
    )


def _range(start_ns: int, end_ns: int) -> WindowedArtifactState:
    """What a `--from` / `--to` range holds."""
    return WindowedArtifactState(
        regime="calendar",
        label="r",
        next_window_index=None,
        start_ns=start_ns,
        end_ns=end_ns,
    )


_NEXT = _next_window(_DAY)
_PERIOD = _range(_DAY, 2 * _DAY)


def _table(
    form: TableForm,
    *,
    name: str = "t",
    start: str | None = None,
    end: str | None = None,
    selected: bool = False,
    author_table_description: str | None = None,
    write_mode: WriteMode = "create",
    upsert_key: tuple[str, ...] | None = None,
    references: dict[str, tuple[ColumnReference, ...]] | None = None,
) -> TableReport:
    """One table's report: its form, and whatever else the text depends on."""
    return TableReport(
        name=name,
        columns=(("id", "VARCHAR"),),
        row_count=None,
        keys=None,
        shape=replace(bare_shape(form), start=start, end=end, selected=selected),
        write_mode=write_mode,
        upsert_key=upsert_key,
        provenance={},
        kind_values={},
        author_descriptions={},
        author_table_description=author_table_description,
        supplement=None,
        calendar=(
            CalendarSource(from_=date(2024, 1, 1), to=date(2024, 12, 31))
            if form == "calendar"
            else None
        ),
        references=references or {},
        window_bounds={},
        computed_docs={},
        counted_instants={},
        counted_changes=(),
    )


# ---------------------------------------------------------------------------
# The coverage line
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("anchor", "slice_ns", "windowed", "expected"),
    [
        pytest.param(
            _UTC,
            _SLICE,
            None,
            "Covers 2024-01-01 00:00 to 2024-01-11 00:00 (UTC).",
            id="full",
        ),
        pytest.param(
            _UTC,
            3 * _DAY,
            None,
            "Covers 2024-01-01 00:00 to 2024-01-04 00:00 (UTC).",
            id="base-slice-at",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _next_window(_SLICE - _DAY),
            "Covers 2024-01-01 00:00 to 2024-01-10 00:00 so far (UTC).",
            id="next-before-the-end",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _next_window(_SLICE),
            "Covers 2024-01-01 00:00 to 2024-01-11 00:00 (UTC).",
            id="next-at-the-end",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _next_window(_SLICE + _DAY),
            "Covers 2024-01-01 00:00 to 2024-01-11 00:00 (UTC).",
            id="next-past-the-end",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _range(_DAY, 2 * _DAY),
            "Holds one period, 2024-01-02 00:00 to 2024-01-03 00:00 (UTC).",
            id="range",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _range(9 * _DAY, 12 * _DAY),
            "Holds one period, 2024-01-10 00:00 to 2024-01-11 00:00 (UTC).",
            id="range-clipped-by-the-end",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _range(_SLICE, 12 * _DAY),
            "Holds one period, 2024-01-11 00:00 to 2024-01-13 00:00 (UTC).",
            id="range-from-the-end",
        ),
        pytest.param(
            _UTC,
            _SLICE,
            _range(11 * _DAY, 12 * _DAY),
            "Holds one period, 2024-01-12 00:00 to 2024-01-13 00:00 (UTC).",
            id="range-past-the-end",
        ),
        pytest.param(
            None,
            100,
            None,
            "Times are whole numbers: nanoseconds from the start of the data, which"
            " runs to 100.",
            id="full-no-anchor",
        ),
        pytest.param(
            None,
            100,
            _next_window(40),
            "Times are whole numbers: nanoseconds from the start of the data, which"
            " runs to 40 so far.",
            id="next-no-anchor",
        ),
        pytest.param(
            None,
            100,
            _next_window(120),
            "Times are whole numbers: nanoseconds from the start of the data, which"
            " runs to 100.",
            id="next-no-anchor-past-the-end",
        ),
        pytest.param(
            None,
            100,
            _range(40, 80),
            "Holds one period, 40 to 80. Times are whole numbers: nanoseconds from the"
            " start of the data.",
            id="range-no-anchor",
        ),
        pytest.param(
            None,
            100,
            _range(120, 160),
            "Holds one period, 120 to 160. Times are whole numbers: nanoseconds from"
            " the start of the data.",
            id="range-no-anchor-past-the-end",
        ),
        pytest.param(
            _NEW_YORK,
            _DAY,
            None,
            "Covers 2024-03-09 12:00 to 2024-03-10 13:00 (America/New_York).",
            id="across-a-clock-change",
        ),
        pytest.param(
            _WITH_SECONDS,
            _HOUR + 30_000_000_000,
            None,
            "Covers 2024-01-01 08:00:30 to 2024-01-01 09:01:00 (UTC).",
            id="start-with-seconds",
        ),
    ],
)
def test_coverage_line_gives_the_dates_the_export_holds(
    anchor: EffectiveAnchor | None,
    slice_ns: int,
    windowed: WindowedArtifactState | None,
    expected: str,
) -> None:
    """Each export states its own period, on its own clock, then its tables."""
    line = coverage_line(anchor, slice_ns, windowed, 3)

    assert line == f"{expected} 3 tables, listed under [Tables](#tables)."


@pytest.mark.parametrize(
    ("grain", "expected"),
    [
        (
            "second",
            "Covers 2024-01-01 08:00:30 to 2024-01-01 09:00:30 (UTC). Times are cut to"
            " the second.",
        ),
        (
            "minute",
            "Covers 2024-01-01 08:00 to 2024-01-01 09:00 (UTC). Times are cut to the"
            " minute.",
        ),
    ],
)
def test_coverage_line_says_what_times_are_cut_to(
    grain: TemporalGrain, expected: str
) -> None:
    """A clock cut to a unit says so, and shows its own instants cut."""
    line = coverage_line(replace(_WITH_SECONDS, grain=grain), _HOUR, None, 3)

    assert line == f"{expected} 3 tables, listed under [Tables](#tables)."


def test_coverage_line_counts_one_table() -> None:
    """One table is not "1 tables"."""
    assert coverage_line(_UTC, _SLICE, None, 1) == (
        "Covers 2024-01-01 00:00 to 2024-01-11 00:00 (UTC). 1 table, listed under"
        " [Tables](#tables)."
    )


# ---------------------------------------------------------------------------
# How to read these tables
# ---------------------------------------------------------------------------

_OPENINGS: dict[Mode, str] = {
    "dimensional": (
        "This is a star schema. Fact tables record what happened; dimension tables"
        ' describe who, what and where. A column marked "joins" holds the key of the'
        " table it names: join on the two being equal."
    ),
    "source": (
        "These tables are laid out the way an application's own database keeps them:"
        " each thing in its own table, pointing at others by id. A column marked"
        ' "joins" holds the id of a row in the table it names.'
    ),
    "base": (
        "Each type of record has its own table, holding the values recorded for it,"
        " with nothing summed up. Use them to look one record up, or to check an"
        " answer worked out from another version of this data."
    ),
}

_LOG = (
    "**The change log** (`t`) holds one row per change, in the order they happened."
    " `t.changes` lists each changed field as `[old, new]`: the old value is null on a"
    " `create`, the new one on a `destroy`."
)
_LOG_AND_RECORDS = "Current records show only the latest values."
_LOG_EARLIER = (
    "To see what an item the log covers looked like earlier, read its rows up to the"
    " time you want, in `id` order."
)

_PARAGRAPHS: dict[TableForm, str] = {
    "fact": (
        "**Fact tables** hold one row per thing that happened, with the keys, times"
        " and amounts that belong to it."
    ),
    "fact_span": (
        "**Facts over time** hold one row per stretch of time: a stay, a wait, a"
        " status held. Where the table gives an end, it is NULL while the stretch is"
        ' still open. Where a description says "currently", read it as during that'
        " row's own stretch."
    ),
    "dimension": (
        "**Dimension tables** hold one row per person, place or thing, with its latest"
        " values."
    ),
    "dimension_other": "**Dimension tables** describe a person, place or thing.",
    "dimension_history": (
        "**Dimensions with history** hold one row per *version*. When a tracked value"
        " changed, the old version ended and a new one began, so one key appears on"
        " several rows. Joining on the key alone matches every version and counts each"
        " fact more than once."
    ),
    "calendar": (
        "**The calendar** (`dim_date`) holds one row per day. A column that joins it"
        " holds the key of one day."
    ),
    "current_records": (
        "**Current records** hold one row per record, with its latest values. A record"
        " that has ended is kept; its end time is filled in where the table has one."
    ),
    "link_span": (
        "**Links over time** hold one row per stretch of time that two things were"
        " connected. Where the table gives an end, it is NULL while the link still"
        " holds."
    ),
    "link": (
        "**Links** hold one row per connection between two things, such as an order"
        " and a product on it."
    ),
    "change_log": f"{_LOG} {_LOG_EARLIER}",
    "every_record": (
        "Every row shows the values as they stood at the end of the period above. A"
        " record that had ended by then is still here; one that had not begun yet is"
        " not."
    ),
    "side_table": (
        "**Side tables** hold extra rows supplied with the data, such as a price list."
        ' Their columns carry no "joins" mark, even where they match another table.'
    ),
}
"""Each form's paragraph when it is the export's only one and delivers no
bound."""

_RECORD_NUMBERS = (
    "Every record has a number. A link to another record carries that record's number"
    " and, where the other table also has an id, the id as well: each is marked"
    ' "joins", and either one works. Both are NULL when there is no link.'
)
_FOLDERS = (
    "The data comes in one folder per period, in the order of the folders' names. Each"
    " table says below how to put its folders together."
)
_DELIVERIES = (
    "The tables `_export_meta` and `_export_windows` only record the deliveries."
)
_LISTS = (
    "A list of values under a column is everything the column can hold, and a list of"
    " joins is everything it can point at. Some may not occur."
)
_WHOLE_NUMBERS = (
    "A time given as a whole number counts nanoseconds from the start of the data."
)


def _guide(
    mode: Mode,
    tables: list[TableReport],
    windowed: WindowedArtifactState | None = None,
) -> str:
    """The section's body, for a CSV export with no closing note of its own."""
    return how_to_read(mode, "csv", tables, windowed, lists=False, raw_times=False)


@pytest.mark.parametrize(
    ("mode", "form"),
    [
        ("dimensional", "fact"),
        ("dimensional", "fact_span"),
        ("dimensional", "dimension"),
        ("dimensional", "dimension_other"),
        ("dimensional", "dimension_history"),
        ("dimensional", "calendar"),
        ("dimensional", "side_table"),
        ("source", "current_records"),
        ("source", "link_span"),
        ("source", "link"),
        ("source", "change_log"),
        ("base", "every_record"),
    ],
)
def test_how_to_read_explains_the_one_form_present(mode: Mode, form: TableForm) -> None:
    """Two tables of one form give the mode's sentence and that form's
    paragraph, once, and nothing about any other form."""
    tables = [_table(form), _table(form, name="u")]

    assert _guide(mode, tables) == f"{_OPENINGS[mode]}\n\n{_PARAGRAPHS[form]}"


@pytest.mark.parametrize(
    ("mode", "forms"),
    [
        (
            "dimensional",
            (
                "fact",
                "fact_span",
                "dimension",
                "dimension_history",
                "calendar",
                "side_table",
            ),
        ),
        ("source", ("current_records", "link_span", "link")),
        ("base", ("every_record", "side_table")),
    ],
)
def test_how_to_read_orders_the_paragraphs_whatever_the_tables_order(
    mode: Mode, forms: tuple[TableForm, ...]
) -> None:
    """The paragraphs keep the README's order when the tables come in another."""
    tables = [_table(form) for form in reversed(forms)]

    assert _guide(mode, tables).split("\n\n") == [
        _OPENINGS[mode],
        *(_PARAGRAPHS[form] for form in forms),
    ]


def test_how_to_read_has_one_dimension_paragraph_true_of_both_forms() -> None:
    """Beside a dimension on another grain, no dimension is said to hold one
    row per thing."""
    tables = [_table("dimension"), _table("dimension_other", name="u")]

    assert _guide("dimensional", tables).split("\n\n") == [
        _OPENINGS["dimensional"],
        _PARAGRAPHS["dimension_other"],
    ]


@pytest.mark.parametrize(
    ("with_records", "windowed", "sentences"),
    [
        pytest.param(False, None, [_LOG, _LOG_EARLIER], id="log-alone"),
        pytest.param(
            True, None, [_LOG, _LOG_AND_RECORDS, _LOG_EARLIER], id="with-records"
        ),
        pytest.param(False, _PERIOD, [_LOG], id="range"),
        pytest.param(True, _PERIOD, [_LOG, _LOG_AND_RECORDS], id="range-with-records"),
    ],
)
def test_change_log_paragraph_fits_what_stands_beside_it(
    with_records: bool, windowed: WindowedArtifactState | None, sentences: list[str]
) -> None:
    """Current records are named only when the export has some, and looking
    back through the log is offered only when the log is whole."""
    tables = [_table("change_log")]
    if with_records:
        tables.append(_table("current_records", name="u"))

    assert _guide("source", tables, windowed).split("\n\n")[-1] == " ".join(sentences)


def test_change_log_of_a_drip_can_be_read_back() -> None:
    """A `--next` target accumulates, so its log is whole up to its end."""
    body = _guide("source", [_table("change_log")], _NEXT)

    assert body.split("\n\n")[1] == f"{_LOG} {_LOG_EARLIER}"


def test_history_paragraph_names_the_first_dimension_with_both_bounds() -> None:
    """A dimension without its end column is passed over: the two ways to pick
    a version name columns that are there, by their delivered names."""
    tables = [
        _table("dimension_history", name="dim_a", start="valid_from"),
        _table("dimension_history", name="dim_b", start="since", end="until"),
        _table("dimension_history", name="dim_c", start="valid_from", end="valid_to"),
    ]

    assert _guide("dimensional", tables) == (
        f"{_OPENINGS['dimensional']}\n\n{_PARAGRAPHS['dimension_history']}"
        " Pick one version:\n\n"
        "- the latest values: keep the rows whose end column is NULL (`dim_b.until`)."
        " That is the last version in the data, not today's;\n"
        "- the values at the time of the fact: keep the version that began at or"
        " before the fact's time (`dim_b.since`) and had not ended by then."
    )


@pytest.mark.parametrize(
    ("start", "end"), [("valid_from", None), (None, "valid_to"), (None, None)]
)
def test_history_paragraph_stops_short_without_both_bounds(
    start: str | None, end: str | None
) -> None:
    """With no dimension delivering both bounds, no way to pick is offered."""
    tables = [_table("dimension_history", start=start, end=end)]

    assert _guide("dimensional", tables).split("\n\n") == [
        _OPENINGS["dimensional"],
        _PARAGRAPHS["dimension_history"],
    ]


@pytest.mark.parametrize("linked", [True, False])
def test_base_explains_record_numbers_only_beside_a_link(linked: bool) -> None:
    """The paragraph on numbers needs some table to point at another, and
    stands with the records' own, before the side tables'."""
    reference = ColumnReference(table="u", column="u_key", when=None, partial=False)
    tables = [
        _table("every_record", name="u"),
        _table("every_record", references={"u_key": (reference,)} if linked else None),
        _table("side_table", name="s"),
    ]

    assert _guide("base", tables).split("\n\n") == [
        _OPENINGS["base"],
        _PARAGRAPHS["every_record"],
        *([_RECORD_NUMBERS] if linked else []),
        _PARAGRAPHS["side_table"],
    ]


def test_record_numbers_are_explained_in_base_alone() -> None:
    """A link in another mode carries no such number."""
    reference = ColumnReference(table="u", column="id", when=None, partial=False)
    tables = [_table("current_records", references={"u_id": (reference,)})]

    assert _RECORD_NUMBERS not in _guide("source", tables)


@pytest.mark.parametrize(
    ("fmt", "windowed", "lists", "raw_times", "notes"),
    [
        pytest.param("csv", None, False, False, [], id="full-csv"),
        pytest.param("duckdb", None, False, False, [], id="full-duckdb"),
        pytest.param("csv", _PERIOD, False, False, [], id="range-csv"),
        pytest.param("duckdb", _PERIOD, False, False, [], id="range-duckdb"),
        pytest.param("csv", _NEXT, False, False, [_FOLDERS], id="next-csv"),
        pytest.param("duckdb", _NEXT, False, False, [_DELIVERIES], id="next-duckdb"),
        pytest.param("csv", None, True, False, [_LISTS], id="lists"),
        pytest.param("csv", None, False, True, [_WHOLE_NUMBERS], id="raw-times"),
        pytest.param(
            "csv", _NEXT, True, True, [_FOLDERS, _LISTS, _WHOLE_NUMBERS], id="all"
        ),
    ],
)
def test_closing_notes_are_the_ones_that_apply(
    fmt: Format,
    windowed: WindowedArtifactState | None,
    lists: bool,
    raw_times: bool,
    notes: list[str],
) -> None:
    """Folders and delivery records belong to a `--next` export; the notes on
    lists and whole-number times to any export that has them."""
    body = how_to_read("dimensional", fmt, [_table("fact")], windowed, lists, raw_times)

    assert body.split("\n\n")[2:] == notes


# ---------------------------------------------------------------------------
# Under a table's heading
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("form", "start", "end", "expected"),
    [
        (
            "dimension_history",
            "since",
            "until",
            "One row per version, from `since` until `until` (NULL on the latest).",
        ),
        ("dimension_history", "since", None, "One row per version."),
        ("dimension_history", None, "until", "One row per version."),
        ("dimension_history", None, None, "One row per version."),
        (
            "link_span",
            "since",
            "until",
            "One row per link, from `since` until `until` (NULL while it holds).",
        ),
        ("link_span", "since", None, "One row per link."),
        ("link_span", None, "until", "One row per link."),
        ("link_span", None, None, "One row per link."),
    ],
)
def test_bounded_form_line_names_only_delivered_columns(
    form: TableForm, start: str | None, end: str | None, expected: str
) -> None:
    """The line names both bounds by their delivered names, or neither."""
    assert shape_lines(_table(form, start=start, end=end), "csv", None) == (expected,)


def test_calendar_line_gives_its_dates() -> None:
    """The calendar states the first and last day it holds."""
    assert shape_lines(_table("calendar"), "csv", None) == (
        "One row per day, 2024-01-01 to 2024-12-31.",
    )


@pytest.mark.parametrize("form", ["fact", "dimension", "current_records", "link"])
def test_a_table_that_selects_rows_says_so(form: TableForm) -> None:
    """The line is there exactly when an undescribed table selects rows."""
    assert shape_lines(_table(form, selected=True), "csv", None) == (
        "This table leaves some records out: it keeps only those that meet a"
        " condition.",
    )
    assert shape_lines(_table(form), "csv", None) == ()


def test_a_selecting_table_the_author_describes_leaves_the_line_out() -> None:
    """The author's description says which records the table keeps; the line,
    which names no condition, is not printed beside it."""
    table = _table("fact", selected=True, author_table_description="Held orders.")

    assert shape_lines(table, "csv", None) == ()


@pytest.mark.parametrize("description", [None, "Every change to an order."])
def test_a_filtered_change_log_says_so_described_or_not(
    description: str | None,
) -> None:
    """A change log one of whose sources is filtered keeps the line beside the
    author's description, which rarely says which source is short; unfiltered,
    it has none."""
    line = "At least one `item_type` covers only the items that meet a condition."
    filtered = _table("change_log", selected=True, author_table_description=description)
    unfiltered = _table("change_log", author_table_description=description)

    assert line in shape_lines(filtered, "csv", None)
    assert line not in shape_lines(unfiltered, "csv", None)


@pytest.mark.parametrize(
    ("fmt", "windowed", "write_mode", "upsert_key", "expected"),
    [
        pytest.param(
            "csv",
            _PERIOD,
            "append",
            None,
            ("Holds only the rows new or changed in this period.",),
            id="range-append",
        ),
        pytest.param(
            "duckdb",
            _PERIOD,
            "upsert",
            ("id",),
            ("Holds only the rows new or changed in this period.",),
            id="range-upsert",
        ),
        pytest.param(
            "csv",
            _PERIOD,
            "replace",
            None,
            ("Holds every row, as it stood at the end of this period.",),
            id="range-replace",
        ),
        pytest.param(
            "csv",
            _NEXT,
            "replace",
            None,
            ("Each folder holds this table whole: use the newest one.",),
            id="next-csv-replace",
        ),
        pytest.param(
            "csv",
            _NEXT,
            "append",
            None,
            (
                "Each folder holds one period's new rows: read all the folders together.",
            ),
            id="next-csv-append",
        ),
        pytest.param(
            "csv",
            _NEXT,
            "upsert",
            ("id",),
            (
                "Each folder holds the rows new or changed in its period: for each"
                " `id`, keep the rows from the newest folder that has it.",
            ),
            id="next-csv-upsert",
        ),
        pytest.param(
            "csv",
            _NEXT,
            "upsert",
            ("id", "day", "since"),
            (
                "Each folder holds the rows new or changed in its period: for each"
                " `id`, `day` and `since`, keep the rows from the newest folder that"
                " has it.",
            ),
            id="next-csv-upsert-composite",
        ),
        pytest.param("duckdb", _NEXT, "replace", None, (), id="next-duckdb-replace"),
        pytest.param("duckdb", _NEXT, "append", None, (), id="next-duckdb-append"),
        pytest.param("duckdb", _NEXT, "upsert", ("id",), (), id="next-duckdb-upsert"),
        pytest.param("csv", None, "create", None, (), id="full-csv"),
        pytest.param("duckdb", None, "create", None, (), id="full-duckdb"),
    ],
)
def test_delivery_line_says_how_to_take_the_table(
    fmt: Format,
    windowed: WindowedArtifactState | None,
    write_mode: WriteMode,
    upsert_key: tuple[str, ...] | None,
    expected: tuple[str, ...],
) -> None:
    """Each invocation, format and write mode has its line, or none."""
    table = _table("fact", write_mode=write_mode, upsert_key=upsert_key)

    assert shape_lines(table, fmt, windowed) == expected


@pytest.mark.parametrize(
    ("form", "own_lines"),
    [
        ("calendar", ("One row per day, 2024-01-01 to 2024-12-31.",)),
        ("side_table", ()),
    ],
)
def test_calendar_and_side_table_belong_to_no_period(
    form: TableForm, own_lines: tuple[str, ...]
) -> None:
    """Neither stands "at the end of this period" in a range; in a drip's
    folders each is whole, like any replaced table."""
    table = _table(form, write_mode="replace")

    assert shape_lines(table, "csv", _PERIOD) == own_lines
    assert shape_lines(table, "csv", _NEXT) == (
        *own_lines,
        "Each folder holds this table whole: use the newest one.",
    )


def test_lines_come_in_order_form_selection_delivery() -> None:
    """A table with all three lines gives them in the README's order."""
    table = _table(
        "link_span", start="since", end="until", selected=True, write_mode="replace"
    )

    assert shape_lines(table, "csv", _PERIOD) == (
        "One row per link, from `since` until `until` (NULL while it holds).",
        "This table leaves some records out: it keeps only those that meet a"
        " condition.",
        "Holds every row, as it stood at the end of this period.",
    )
