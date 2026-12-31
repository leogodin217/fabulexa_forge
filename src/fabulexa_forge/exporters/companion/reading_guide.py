"""The README's fixed text: every sentence, label and phrase forge writes in
it, and the rules that pick them.

Pure functions over the table reports, the anchor and the window's facts; no
emit, no SQL. `companion/readme.py` places the results and renders what comes
from the author, the emit and the dictionary. Text is chosen by what this
export holds. The mode's opening sentences may speak of what an export lacks;
after them, no form, column or delivery it lacks is mentioned.

A `{placeholder}` in a constant is filled with a code span, an instant, a
number or another constant of this module.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal

from fabulexa_forge.anchor import EPOCH_UNITS, is_epoch, render_ts
from fabulexa_forge.exporters.date_dimension import DATE_DIMENSION_TABLE_NAME
from fabulexa_forge.exporters.reserved_names import RESERVED_TABLE_NAMES

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
    from fabulexa_forge.exporters.query_spec import TableForm, TableReport

# ---------------------------------------------------------------------------
# Headings, the index and the last line
# ---------------------------------------------------------------------------

OVERVIEW_HEADING: Final = "## Overview"
HOW_TO_READ_HEADING: Final = "## How to read these tables"
TABLES_HEADING: Final = "## Tables"

INDEX_COLUMNS: Final = ("Table", "Type")
INDEX_ROWS_COLUMN: Final = "Rows"

FORM_LABELS: Final[Mapping[TableForm, str]] = {
    "fact": "Fact",
    "fact_span": "Fact over time",
    "dimension": "Dimension",
    "dimension_other": "Dimension",
    "dimension_history": "Dimension with history",
    "current_records": "Current records",
    "link_span": "Link over time",
    "link": "Link",
    "change_log": "Change log",
    "every_record": "Every record",
    "calendar": "Calendar",
    "side_table": "Side table",
    "query_table": "Query table",
}
"""Each form's name in the index."""

LAST_LINE: Final = (
    "This is synthetic data, made with fabulexa-forge, which wrote this file with"
    " it. {manifest} holds the same facts for tools, with the settings that made"
    " this dataset."
)

# ---------------------------------------------------------------------------
# A column's line
# ---------------------------------------------------------------------------

JOINS: Final = "joins {targets}"
POINTS_AT: Final = "points at {targets}"
JOINS_WHEN: Final = "{joins} when {column} is {value}"
WHEN_JOINS: Final = "when {column} is {value}: {joins}"
ONE_ROW_PER_VERSION: Final = "(one row per version)"
NOT_EVERY_VALUE: Final = "(not every value has a row there)"
COMPARE_AS_TEXT: Final = "(compare as text)"
PRIMARY_KEY: Final = "primary key"
UNIQUE: Final = "unique"
EPOCH_COUNT: Final = "whole {unit} since 1970-01-01 00:00 UTC, rounded down"
RAW_COUNT_UNIT: Final = "nanoseconds from the start of the data"
VALUES: Final = "Values: {values}."

# ---------------------------------------------------------------------------
# The coverage line
# ---------------------------------------------------------------------------

_COVERS = "Covers {start} to {end} ({zone})."
_COVERS_SO_FAR = "Covers {start} to {end} so far ({zone})."
_HOLDS_ONE_PERIOD = "Holds one period, {start} to {end} ({zone})."
_TIMES_ARE_CUT = "Times are cut to the {unit}."
_RAW_TIMES_TO = (
    "Times are whole numbers: nanoseconds from the start of the data, which runs"
    " to {end}."
)
_RAW_TIMES_TO_SO_FAR = (
    "Times are whole numbers: nanoseconds from the start of the data, which runs"
    " to {end} so far."
)
_RAW_TIMES_ONE_PERIOD = (
    "Holds one period, {start} to {end}. Times are whole numbers: nanoseconds from"
    " the start of the data."
)
_ONE_TABLE = "1 table, listed under [Tables](#tables)."
_TABLE_COUNT = "{count} tables, listed under [Tables](#tables)."

# ---------------------------------------------------------------------------
# How to read these tables
# ---------------------------------------------------------------------------

_MODE_SENTENCES: Final[Mapping[Literal["dimensional", "source", "base"], str]] = {
    "dimensional": (
        "This is a star schema. Fact tables record what happened; dimension tables"
        " describe who, what and where. {joins}"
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

_JOINS_A_KEY = (
    'A column marked "joins" holds the key of the table it names: join on the two'
    " being equal."
)
_JOINS_ANY_COLUMN = (
    'A column marked "joins" matches the column it names: join on the two being'
    " equal. Where several rows there hold the same value, the join finds all of"
    " them."
)
"""The same beside a query table's link, which may lead to any column, a key or
not."""

_FORM_PARAGRAPHS: Final[Mapping[TableForm, str]] = {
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
        "**Dimension tables** hold one row per person, place or thing, with its"
        " latest values."
    ),
    "dimension_other": "**Dimension tables** describe a person, place or thing.",
    "dimension_history": (
        "**Dimensions with history** hold one row per *version*. When a tracked"
        " value changed, the old version ended and a new one began, so one key"
        " appears on several rows. Joining on the key alone matches every version"
        " and counts each fact more than once."
    ),
    "current_records": (
        "**Current records** hold one row per record, with its latest values. A"
        " record that has ended is kept; its end time is filled in where the table"
        " has one."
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
    "change_log": (
        "**The change log** ({log}) holds one row per change, in the order they"
        " happened. {changes} lists each changed field as `[old, new]`: the old"
        " value is null on a `create`, the new one on a `destroy`."
    ),
    "every_record": (
        "Every row shows the values as they stood at the end of the period above. A"
        " record that had ended by then is still here; one that had not begun yet is"
        " not."
    ),
    "calendar": "**The calendar** ({calendar}) holds one row per day.",
    "side_table": (
        "**Side tables** hold extra rows supplied with the data, such as a price"
        ' list. Their columns carry no "joins" mark, even where they match another'
        " table."
    ),
    "query_table": (
        "**Query tables** hold the answer to a query, such as several tables joined"
        " into one, the latest row for each thing, or the number of orders per"
        " customer. Where the query read other tables of this dataset, the table's"
        " section names them."
    ),
}
"""Each form's paragraph, in the order the README gives them."""

_PICK_ONE_VERSION = (
    "Pick one version:\n\n"
    "- the latest values: keep the rows whose end column is NULL ({end}). That is"
    " the last version in the data, not today's;\n"
    "- the values at the time of the fact: keep the version that began at or before"
    " the fact's time ({start}) and had not ended by then."
)
_JOINS_A_DAY = "A column that joins it holds the key of one day."
_LOG_COUNTED = "Some dates in {changes} are whole numbers: {dates}."
_LOG_COUNTED_DATE = "{name} of {item_type} counts {unit}"
_LOG_BESIDE_CURRENT_RECORDS = "Current records show only the latest values."
_LOG_REPLAY = (
    "To see what an item the log covers looked like earlier, read its rows up to the"
    " time you want, in `id` order."
)
_RECORD_NUMBERS = (
    "Every record has a number. A link to another record carries that record's number"
    " and, where the other table also has an id, the id as well: each is marked"
    ' "joins", and either one works. Both are NULL when there is no link.'
)

_FOLDER_PER_PERIOD = (
    "The data comes in one folder per period, in the order of the folders' names."
    " Each table says below how to put its folders together."
)
_DELIVERY_RECORDS = "The tables {tables} only record the deliveries."
_LISTS = (
    "A list of values under a column is everything the column can hold, and a list of"
    " joins is everything it can point at. Some may not occur."
)
_RAW_TIMES = (
    "A time given as a whole number counts nanoseconds from the start of the data."
)

_RAW_TIMES_BESIDE_EPOCH = (
    "A time given as a whole number counts nanoseconds from the start of the data,"
    " unless this file says that it counts from 1970."
)
_EMPTY_TEXTS = (
    'In the CSV files `""` is an empty text, and an empty field is NULL. DuckDB reads'
    " both as NULL unless `read_csv` is given `allow_quoted_nulls = false`."
)

# ---------------------------------------------------------------------------
# Under a table's heading
# ---------------------------------------------------------------------------

_SPAN_LINES: Final[Mapping[TableForm, tuple[str, str]]] = {
    "dimension_history": (
        "One row per version, from {start} until {end} (NULL on the latest).",
        "One row per version.",
    ),
    "link_span": (
        "One row per link, from {start} until {end} (NULL while it holds).",
        "One row per link.",
    ),
}
"""A bounded form's line: with both bounds delivered, and without."""

_CALENDAR_LINE = "One row per day, {start} to {end}."
_MADE_FROM_LINE = "Made from {tables} by a query, which is in {manifest}."
_MADE_BY_QUERY_LINE = "Made by a query, which is in {manifest}."
_QUERY_READ_ALL = (
    "The query read every row there was by the end of this period, not only the rows"
    " new or changed in it."
)
_SELECTED_LINE = (
    "This table leaves some records out: it keeps only those that meet a condition."
)
_SELECTED_LOG_LINE = (
    "At least one `item_type` covers only the items that meet a condition."
)

_PERIOD_ROWS = "Holds only the rows new or changed in this period."
_WHOLE_AT_PERIOD_END = "Holds every row, as it stood at the end of this period."
_FOLDER_HOLDS_ALL = "Each folder holds this table whole: use the newest one."
_FOLDER_HOLDS_NEW = (
    "Each folder holds one period's new rows: read all the folders together."
)
_FOLDER_HOLDS_CHANGED = (
    "Each folder holds the rows new or changed in its period: for each {key}, keep"
    " the rows from the newest folder that has it."
)


# ---------------------------------------------------------------------------
# Shared rendering
# ---------------------------------------------------------------------------


def code_span(text: str) -> str:
    """`text` as a Markdown code span, whatever backticks it holds."""
    if "`" not in text:
        return f"`{text}`"
    longest = max(len(run) for run in re.findall(r"`+", text))
    fence = "`" * (longest + 1)
    return f"{fence} {text} {fence}"


def word_list(items: Sequence[str], conjunction: Literal["and", "or"]) -> str:
    """`items` as a phrase: "a", "a or b", "a, b or c"."""
    if len(items) == 1:
        return items[0]
    return f"{', '.join(items[:-1])} {conjunction} {items[-1]}"


def counted_unit(render: TemporalRender) -> str:
    """What a date elected as a whole number counts, and from when."""
    if is_epoch(render):
        return EPOCH_COUNT.format(unit=EPOCH_UNITS[render])
    return RAW_COUNT_UNIT


def _is_range(windowed: WindowedArtifactState) -> bool:
    """Whether the window is a `--from` / `--to` range, not a `--next` one."""
    return windowed.next_window_index is None


# ---------------------------------------------------------------------------
# The coverage line
# ---------------------------------------------------------------------------


def _wall_clocks(
    start_ns: int, end_ns: int, anchor: EffectiveAnchor
) -> tuple[str, str]:
    """Two instants as the anchor's wall clock shows them, to the minute; both
    to the second when either has any."""
    start, end = (
        datetime.fromisoformat(str(render_ts(ns, anchor))).replace(tzinfo=None)
        for ns in (start_ns, end_ns)
    )
    timespec = "seconds" if start.second or end.second else "minutes"
    return start.isoformat(" ", timespec), end.isoformat(" ", timespec)


def _anchored_period(
    start_ns: int, end_ns: int, sentence: str, anchor: EffectiveAnchor
) -> str:
    """The period in wall-clock instants, and the clock's grain when elected."""
    start, end = _wall_clocks(start_ns, end_ns, anchor)
    period = sentence.format(start=start, end=end, zone=anchor.timezone)
    if anchor.grain is None:
        return period
    return f"{period} {_TIMES_ARE_CUT.format(unit=anchor.grain)}"


def coverage_line(
    anchor: EffectiveAnchor | None,
    slice_ns: int,
    windowed: WindowedArtifactState | None,
    table_count: int,
) -> str:
    """The README's second line: dates, zone, number of tables
    (`docs/architecture/companion-artifacts.md` § The README).

    Args:
        anchor: The resolved anchor, or None.
        slice_ns: Where the data ends: the branch's slice, or a base
            export's `slice_at`.
        windowed: The window's facts, or None for a full export.
        table_count: The report's tables, calendar and side tables included.

    Returns:
        One line. A window's end is the earlier of its own end and
        `slice_ns`; a range that starts at or past `slice_ns` shows its own
        end. Instants are the anchor's wall clock in its zone; both show
        seconds when either has any.
    """
    start_ns, end_ns = 0, slice_ns
    anchored, raw = _COVERS, _RAW_TIMES_TO
    if windowed is not None:
        start_ns, end_ns = windowed.start_ns, windowed.end_ns
        if start_ns < slice_ns:
            end_ns = min(end_ns, slice_ns)
        if _is_range(windowed):
            anchored, raw = _HOLDS_ONE_PERIOD, _RAW_TIMES_ONE_PERIOD
        elif windowed.end_ns < slice_ns:
            anchored, raw = _COVERS_SO_FAR, _RAW_TIMES_TO_SO_FAR
    period = (
        raw.format(start=start_ns, end=end_ns)
        if anchor is None
        else _anchored_period(start_ns, end_ns, anchored, anchor)
    )
    count = _ONE_TABLE if table_count == 1 else _TABLE_COUNT.format(count=table_count)
    return f"{period} {count}"


# ---------------------------------------------------------------------------
# How to read these tables
# ---------------------------------------------------------------------------


def _history_paragraph(tables: Sequence[TableReport]) -> str:
    """The "Dimensions with history" paragraph, ending before "Pick one
    version" when no such table delivers both bounds."""
    opening = _FORM_PARAGRAPHS["dimension_history"]
    for table in tables:
        shape = table.shape
        if (
            shape.form == "dimension_history"
            and shape.start is not None
            and shape.end is not None
        ):
            pick = _PICK_ONE_VERSION.format(
                start=code_span(f"{table.name}.{shape.start}"),
                end=code_span(f"{table.name}.{shape.end}"),
            )
            return f"{opening} {pick}"
    return opening


def _change_log_paragraph(
    tables: Sequence[TableReport], windowed: WindowedArtifactState | None
) -> str:
    """The change log's paragraph, saying what its whole-number dates count, comparing
    it with current records only when the export holds some, and telling how to look
    back only when the log is whole: a range holds its own period's rows alone."""
    log = next(table.name for table in tables if table.shape.form == "change_log")
    sentences = [
        _FORM_PARAGRAPHS["change_log"].format(
            log=code_span(log), changes=code_span(f"{log}.changes")
        )
    ]
    dates = [
        _LOG_COUNTED_DATE.format(
            name=code_span(change.name),
            item_type=code_span(change.item_type),
            unit=counted_unit(change.render),
        )
        for table in tables
        for change in table.counted_changes
    ]
    if dates:
        changes = code_span(f"{log}.changes")
        sentences.append(_LOG_COUNTED.format(changes=changes, dates="; ".join(dates)))
    if any(table.shape.form == "current_records" for table in tables):
        sentences.append(_LOG_BESIDE_CURRENT_RECORDS)
    if windowed is None or not _is_range(windowed):
        sentences.append(_LOG_REPLAY)
    return " ".join(sentences)


def _calendar_paragraph(joins_keys_only: bool) -> str:
    """The calendar's paragraph, saying what a column that joins it holds only
    where each such column holds its key."""
    paragraph = _FORM_PARAGRAPHS["calendar"].format(
        calendar=code_span(DATE_DIMENSION_TABLE_NAME)
    )
    return f"{paragraph} {_JOINS_A_DAY}" if joins_keys_only else paragraph


def _every_record_paragraphs(tables: Sequence[TableReport]) -> str:
    """The base tables' paragraph, and the one on record numbers when some
    table points at another."""
    paragraph = _FORM_PARAGRAPHS["every_record"]
    if any(table.references for table in tables):
        return f"{paragraph}\n\n{_RECORD_NUMBERS}"
    return paragraph


def _form_paragraph(
    form: TableForm,
    tables: Sequence[TableReport],
    windowed: WindowedArtifactState | None,
    joins_keys_only: bool,
) -> str:
    """What the section says of one present form."""
    if form == "dimension_history":
        return _history_paragraph(tables)
    if form == "change_log":
        return _change_log_paragraph(tables, windowed)
    if form == "every_record":
        return _every_record_paragraphs(tables)
    if form == "calendar":
        return _calendar_paragraph(joins_keys_only)
    return _FORM_PARAGRAPHS[form]


def _present_forms(tables: Sequence[TableReport]) -> list[TableForm]:
    """The forms to explain, in the README's order. `dimension_other` stands
    for `dimension` too when the export holds both: one sentence, true of each."""
    present = {table.shape.form for table in tables}
    if "dimension_other" in present:
        present.discard("dimension")
    return [form for form in _FORM_PARAGRAPHS if form in present]


def _delivery_records_note() -> str:
    """The note on the tables a `--next` DuckDB file keeps its deliveries in."""
    names = [code_span(name) for name in sorted(RESERVED_TABLE_NAMES)]
    return _DELIVERY_RECORDS.format(tables=word_list(names, "and"))


def _closing_notes(
    fmt: Literal["csv", "duckdb"],
    windowed: WindowedArtifactState | None,
    lists: bool,
    raw_times: bool,
    epoch_times: bool,
    empty_texts: bool,
) -> list[str]:
    """The notes that close the section, in the README's order."""
    notes: list[str] = []
    if windowed is not None and not _is_range(windowed):
        notes.append(_FOLDER_PER_PERIOD if fmt == "csv" else _delivery_records_note())
    if lists:
        notes.append(_LISTS)
    if raw_times:
        notes.append(_RAW_TIMES_BESIDE_EPOCH if epoch_times else _RAW_TIMES)
    if empty_texts:
        notes.append(_EMPTY_TEXTS)
    return notes


def how_to_read(
    mode: Literal["dimensional", "source", "base"],
    fmt: Literal["csv", "duckdb"],
    tables: Sequence[TableReport],
    windowed: WindowedArtifactState | None,
    lists: bool,
    raw_times: bool,
) -> str:
    """The body of "How to read these tables"
    (`docs/architecture/companion-artifacts.md` § Table shapes).

    Args:
        mode: The export mode: its opening sentence.
        fmt: The output format, for a `--next` export's paragraph and, beside a
            query table, how to read an empty text in a CSV file: the reader may
            run its query on the files.
        tables: The report's tables, output order.
        windowed: The window's facts, or None for a full export.
        lists: Some column lists values or several joins.
        raw_times: Some delivered time is a whole number.

    Returns:
        The mode's sentence, one paragraph per form present, in the order of
        `_FORM_PARAGRAPHS`, then the closing notes that apply. The mode's
        sentence may speak of fact tables or of a "joins" mark this export has
        none of. It and the calendar's paragraph call what a column joins a key
        only where no query table declares a link: such a link may lead to any
        column. What follows the mode's sentence names no form and no column the
        export does not hold, and on a range it does not say that the change log
        shows how an item looked earlier.
    """
    joins_keys_only = not any(
        table.query is not None and table.references for table in tables
    )
    joins = _JOINS_A_KEY if joins_keys_only else _JOINS_ANY_COLUMN
    paragraphs = [_MODE_SENTENCES[mode].format(joins=joins)]
    paragraphs.extend(
        _form_paragraph(form, tables, windowed, joins_keys_only)
        for form in _present_forms(tables)
    )
    epoch_times = any(
        is_epoch(render)
        for table in tables
        for render in (
            *table.counted_instants.values(),
            *(change.render for change in table.counted_changes),
        )
    )
    empty_texts = fmt == "csv" and any(table.query is not None for table in tables)
    paragraphs.extend(
        _closing_notes(fmt, windowed, lists, raw_times, epoch_times, empty_texts)
    )
    return "\n\n".join(paragraphs)


# ---------------------------------------------------------------------------
# Under a table's heading
# ---------------------------------------------------------------------------


def _form_line(table: TableReport) -> str | None:
    """What one row of a bounded form or of the calendar is."""
    if table.calendar is not None:
        return _CALENDAR_LINE.format(start=table.calendar.from_, end=table.calendar.to)
    shape = table.shape
    if shape.form not in _SPAN_LINES:
        return None
    bounded, unbounded = _SPAN_LINES[shape.form]
    if shape.start is None or shape.end is None:
        return unbounded
    return bounded.format(start=code_span(shape.start), end=code_span(shape.end))


def query_line(
    table: TableReport, windowed: WindowedArtifactState | None, manifest_filename: str
) -> str | None:
    """What a query table is made from, and where its query stands.

    Args:
        table: The table's report.
        windowed: The window's facts, or None for a full export.
        manifest_filename: The manifest's basename.

    Returns:
        One line naming the tables the query reads, if any; in a `--from` /
        `--to` range it adds that the query read them whole, since the export
        may hold only some of their rows. None for every other table.
    """
    if table.query is None:
        return None
    manifest = code_span(manifest_filename)
    if not table.query.tables:
        return _MADE_BY_QUERY_LINE.format(manifest=manifest)
    names = word_list([code_span(name) for name in table.query.tables], "and")
    line = _MADE_FROM_LINE.format(tables=names, manifest=manifest)
    if windowed is not None and _is_range(windowed):
        return f"{line} {_QUERY_READ_ALL}"
    return line


def _range_delivery_line(table: TableReport) -> str | None:
    """Which rows a `--from` / `--to` range's table holds."""
    if table.write_mode in ("append", "upsert"):
        return _PERIOD_ROWS
    if table.shape.form in ("calendar", "side_table"):
        return None
    return _WHOLE_AT_PERIOD_END


def _folder_delivery_line(table: TableReport) -> str:
    """How to put a `--next` CSV table's folders together."""
    if table.upsert_key is not None:
        key = word_list([code_span(name) for name in table.upsert_key], "and")
        return _FOLDER_HOLDS_CHANGED.format(key=key)
    return _FOLDER_HOLDS_NEW if table.write_mode == "append" else _FOLDER_HOLDS_ALL


def _delivery_line(
    table: TableReport,
    fmt: Literal["csv", "duckdb"],
    windowed: WindowedArtifactState | None,
) -> str | None:
    """How to take a windowed table; None on a full export, and in a `--next`
    DuckDB file, which holds the tables put together."""
    if windowed is None:
        return None
    if _is_range(windowed):
        return _range_delivery_line(table)
    return _folder_delivery_line(table) if fmt == "csv" else None


def _selected_line(table: TableReport) -> str | None:
    """What a table that selects rows says of it. The change log says that one of
    its sources is filtered, described or not, since its description rarely does;
    it does not say that records are missing, since two filtered sources may cover
    a kind between them. Any other table says that it leaves records out, unless
    the author described it: that description says which records it holds, in the
    domain's words."""
    if not table.shape.selected:
        return None
    if table.shape.form == "change_log":
        return _SELECTED_LOG_LINE
    return _SELECTED_LINE if table.author_table_description is None else None


def shape_lines(
    table: TableReport,
    fmt: Literal["csv", "duckdb"],
    windowed: WindowedArtifactState | None,
) -> tuple[str, ...]:
    """The lines under one table's heading
    (`docs/architecture/companion-artifacts.md` § Table shapes): its form's line,
    its line on selected rows (`_selected_line`), its delivery line.

    Args:
        table: The table's report.
        fmt: The output format.
        windowed: The window's facts, or None for a full export.

    Returns:
        The lines that apply, in that order; empty when none does.
    """
    lines = (
        _form_line(table),
        _selected_line(table),
        _delivery_line(table, fmt, windowed),
    )
    return tuple(line for line in lines if line is not None)
