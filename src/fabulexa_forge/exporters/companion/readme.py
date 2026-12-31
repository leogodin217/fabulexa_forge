"""Companion README renderer: the sections of one export's README, in order.

The config's title, the coverage line, the overview, how to read the tables,
the index, one section per output table, and the last line; a section with
nothing to say is not written. Forge's own sentences come from
`companion/reading_guide.py`. Descriptions, units and listed values come from
`companion/dictionary.py`, which the manifest reads too, so the two files
never disagree. Free text is carried verbatim, unless it leaves a code fence
open: then it is a block quote, which keeps the fence in its own section.
"""

from __future__ import annotations

import io
import operator
import re
from typing import TYPE_CHECKING

from fabulexa_forge.exporters.companion.dictionary import (
    is_epoch_doc,
    is_raw_time,
    resolve_column_doc,
    resolve_column_enum_options,
    resolve_kind_value_glosses,
    resolve_scenario_description,
    resolve_table_description,
)
from fabulexa_forge.exporters.companion.reading_guide import (
    COMPARE_AS_TEXT,
    EPOCH_COUNT,
    FORM_LABELS,
    HOW_TO_READ_HEADING,
    INDEX_COLUMNS,
    INDEX_ROWS_COLUMN,
    JOINS,
    JOINS_WHEN,
    LAST_LINE,
    NOT_EVERY_VALUE,
    ONE_ROW_PER_VERSION,
    OVERVIEW_HEADING,
    POINTS_AT,
    PRIMARY_KEY,
    RAW_COUNT_UNIT,
    TABLES_HEADING,
    UNIQUE,
    VALUES,
    WHEN_JOINS,
    code_span,
    coverage_line,
    how_to_read,
    query_line,
    shape_lines,
    word_list,
)
from fabulexa_forge.exporters.query_tables import links_as_text

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import Literal

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.companion.artifacts import WindowedArtifactState
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import (
        ColumnReference,
        ExportReport,
        ReferenceCondition,
        TableKeys,
        TableReport,
    )
    from fabulexa_forge.reader.documentation import ColumnDoc, Documentation
    from fabulexa_forge.reader.emit import Emit


# ---------------------------------------------------------------------------
# A column's line
# ---------------------------------------------------------------------------


def _target_text(
    reference: ColumnReference,
    type_text: str,
    target: TableReport,
    marks_partial: bool,
    as_text: Callable[[str, str], bool],
) -> str:
    """One place a column's value may point, and what to know before joining.

    Args:
        reference: The place.
        type_text: The referencing column's type.
        target: The report of the table it names.
        marks_partial: A `partial` place says so. Off when every one of
            several is partial: each is expected to hold only some of the
            values.
        as_text: Whether two types have to be compared as text (`_reference_texts`).

    Returns:
        The target's name as a code span, then the remarks that apply.
    """
    if reference.column is None:
        parts = [code_span(reference.table)]
    else:
        parts = [code_span(f"{reference.table}.{reference.column}")]
    if target.shape.form == "dimension_history":
        parts.append(ONE_ROW_PER_VERSION)
    if reference.partial and marks_partial:
        parts.append(NOT_EVERY_VALUE)
    if reference.column is not None and as_text(
        type_text, dict(target.columns)[reference.column]
    ):
        parts.append(COMPARE_AS_TEXT)
    return " ".join(parts)


def _joins_text(
    references: Sequence[ColumnReference],
    type_text: str,
    tables: Mapping[str, TableReport],
    as_text: Callable[[str, str], bool],
) -> str:
    """The places of one condition: "joins …" for those that deliver the
    matching column, "points at …" for those that do not, joined by "or"."""
    marks_partial = len(references) == 1 or not all(
        reference.partial for reference in references
    )
    joined: list[str] = []
    pointed: list[str] = []
    for reference in references:
        text = _target_text(
            reference, type_text, tables[reference.table], marks_partial, as_text
        )
        (pointed if reference.column is None else joined).append(text)
    phrases = [
        phrase.format(targets=word_list(targets, "or"))
        for phrase, targets in ((JOINS, joined), (POINTS_AT, pointed))
        if targets
    ]
    return word_list(phrases, "or")


def _by_condition(
    references: Sequence[ColumnReference],
) -> dict[ReferenceCondition | None, list[ColumnReference]]:
    """A column's references by the rows they speak of, first-seen order."""
    grouped: dict[ReferenceCondition | None, list[ColumnReference]] = {}
    for reference in references:
        grouped.setdefault(reference.when, []).append(reference)
    return grouped


def _reference_texts(
    table: TableReport,
    name: str,
    type_text: str,
    tables: Mapping[str, TableReport],
) -> tuple[str | None, list[str]]:
    """Where a column points: (the text on its line, the texts under it).

    One condition, or none, goes on the line; several go under it, one each.
    """
    # A query table's link follows the rule by which forge counted it.
    as_text = operator.ne if table.query is None else links_as_text
    grouped = _by_condition(table.references.get(name, ()))
    several = len(grouped) > 1
    texts: list[str] = []
    for when, references in grouped.items():
        text = _joins_text(references, type_text, tables, as_text)
        if when is not None:
            template = WHEN_JOINS if several else JOINS_WHEN
            text = template.format(
                joins=text,
                column=code_span(when.column),
                value=code_span(when.value),
            )
        texts.append(text)
    if several:
        return None, texts
    return (texts[0] if texts else None), []


def _key_mark(name: str, keys: TableKeys | None) -> str | None:
    """The declared-key mark of one column, or None."""
    if keys is None:
        return None
    if name in keys.primary_key:
        return PRIMARY_KEY
    if any(name in unique_columns for unique_columns in keys.unique):
        return UNIQUE
    return None


def _listed_values(
    doc: Documentation, table: TableReport, name: str
) -> list[tuple[str, str | None]]:
    """A column's declared (value, gloss) pairs; empty when it declares none."""
    kind_values = resolve_kind_value_glosses(doc, table, name)
    if kind_values:
        return list(kind_values)
    return [
        (option.value, option.description)
        for option in resolve_column_enum_options(doc, table, name)
    ]


def _one_line(text: str) -> str:
    """A text that stays inside its bullet: its non-empty lines, stripped and
    joined by one space. Text of one line comes back as it is."""
    lines = text.splitlines()
    if lines == [text]:
        return text
    return " ".join(line.strip() for line in lines if line.strip())


def _value_texts(
    options: Sequence[tuple[str, str | None]],
) -> tuple[str | None, list[str]]:
    """A column's values: (the text on its line, the texts under it).

    Values without a gloss go on the line; a list with any gloss goes under
    it, one value each.
    """
    if not options:
        return None, []
    glossed = [(code_span(value), _one_line(gloss or "")) for value, gloss in options]
    if any(gloss for _value, gloss in glossed):
        return None, [
            f"{value}: {gloss}" if gloss else value for value, gloss in glossed
        ]
    values = ", ".join(value for value, _gloss in glossed)
    return VALUES.format(values=values), []


_TIME_UNITS: Mapping[str, str] = {
    "instant": f"a moment, in {RAW_COUNT_UNIT}",
    "duration": "a length of time, in nanoseconds",
}
"""What stands in place of the unit on a column the emit marks `time`."""


def _doc_texts(column_doc: ColumnDoc | None) -> list[str]:
    """A column's description and its `[unit]`, each when it has one. A marked
    time says what its nanoseconds measure; an unmarked `ns` stays `[ns]`,
    since nothing says which it is. An epoch time says where it counts from."""
    if column_doc is None:
        return []
    description = _one_line(column_doc.description or "")
    texts = [description] if description else []
    if column_doc.unit:
        unit = _TIME_UNITS.get(column_doc.time or "", column_doc.unit)
        if is_epoch_doc(column_doc):
            unit = f"a moment, in {EPOCH_COUNT.format(unit=column_doc.unit)}"
        texts.append(f"[{unit}]")
    return texts


def _render_column(
    doc: Documentation,
    table: TableReport,
    name: str,
    type_text: str,
    tables: Mapping[str, TableReport],
) -> str:
    """One column: its line, then a sub-bullet per condition it joins under
    and per glossed value."""
    inline_joins, joins_below = _reference_texts(table, name, type_text, tables)
    inline_values, values_below = _value_texts(_listed_values(doc, table, name))
    facts = [type_text, inline_joins, _key_mark(name, table.keys)]
    texts = _doc_texts(resolve_column_doc(doc, table, name, type_text))
    if inline_values is not None:
        texts.append(inline_values)
    line = f"- {code_span(name)} ({', '.join(fact for fact in facts if fact)})"
    if texts:
        line = f"{line}: {' '.join(texts)}"
    return "\n".join([line, *(f"  - {text}" for text in joins_below + values_below)])


# ---------------------------------------------------------------------------
# Free text
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(r"^( {0,3})(`{3,}(?=[^`]*$)|~{3,})(.*)$")
"""A line that may open a code fence: its indent, its marks, what follows them.
Text after backticks holds no backtick, else the line is inline code."""

_BLANK = " \t"
"""What a blank line may hold."""


def _markdown_lines(text: str) -> list[str]:
    """The lines Markdown reads. `str.splitlines` also splits at characters
    Markdown keeps inside a line."""
    return [line.removesuffix("\n") for line in io.StringIO(text, newline=None)]


def _indent(line: str) -> int:
    """A line's leading columns, a tab reaching the next multiple of four."""
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip(" "))


def _leaves_fence_open(lines: Sequence[str]) -> bool:
    """Whether a code fence may still be open after the last line.

    A non-blank line indented less than its fence's opener counts too: the
    fence may stand in a list item, which such a line ends, and the next fence
    would open a new one.
    """
    opener: tuple[int, str] | None = None
    for line in lines:
        match = _FENCE_RE.match(line)
        if opener is None:
            if match is not None:
                opener = (len(match[1]), match[2])
            continue
        indent, marks = opener
        if line.strip(_BLANK) and _indent(line) < indent:
            return True
        if (
            match is not None
            and match[2].startswith(marks)
            and not match[3].strip(_BLANK)
        ):
            opener = None
    return opener is not None


def contained(text: str) -> str:
    """A free text as one README section may hold it.

    Args:
        text: Markdown the README did not write: the overview, the narrative,
            a table note, a table description.

    Returns:
        `text` unchanged when every code fence in it is closed. Else every
        line prefixed as a block quote, which ends with the section and closes
        the fence in it.
    """
    lines = _markdown_lines(text)
    if not _leaves_fence_open(lines):
        return text
    return "\n".join(f"> {line}" if line.strip(_BLANK) else ">" for line in lines)


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------


def _render_overview(doc: Documentation, overlay: ReadmeOverlay | None) -> str | None:
    """The overview, in one voice: the overlay's, else the scenario narrative
    the manifest states; None when there is neither."""
    authored = None if overlay is None else overlay.overview
    narrative, _authored = resolve_scenario_description(doc, overlay)
    text = authored or narrative
    return f"{OVERVIEW_HEADING}\n\n{contained(text)}" if text else None


def _lists_choices(doc: Documentation, table: TableReport) -> bool:
    """Whether some column of the table lists values or several joins."""
    return any(
        len(table.references.get(name, ())) > 1 or _listed_values(doc, table, name)
        for name, _type_text in table.columns
    )


def _holds_raw_time(doc: Documentation, table: TableReport) -> bool:
    """Whether some time the table delivers is a whole number."""
    return any(
        is_raw_time(doc, table, name, type_text) for name, type_text in table.columns
    )


def _render_how_to_read(
    doc: Documentation,
    config: ExportConfig,
    fmt: Literal["csv", "duckdb"],
    report: ExportReport,
    windowed: WindowedArtifactState | None,
) -> str:
    """The "How to read these tables" section."""
    body = how_to_read(
        config.mode,
        fmt,
        report.tables,
        windowed,
        lists=any(_lists_choices(doc, table) for table in report.tables),
        raw_times=any(_holds_raw_time(doc, table) for table in report.tables),
    )
    return f"{HOW_TO_READ_HEADING}\n\n{body}"


def _index_row(cells: Sequence[str]) -> str:
    """One row of the index."""
    return f"| {' | '.join(cells)} |"


def _render_index(tables: Sequence[TableReport], windowed: bool) -> str:
    """The index: each table's link, form and, on a full export, row count."""
    header = [*INDEX_COLUMNS] if windowed else [*INDEX_COLUMNS, INDEX_ROWS_COLUMN]
    rows = [_index_row(header), _index_row(["---"] * len(header))]
    for table in tables:
        link = f"[{code_span(table.name)}](#{table.name.lower()})"
        cells = [link, FORM_LABELS[table.shape.form]]
        if not windowed:
            cells.append(str(table.row_count))
        rows.append(_index_row(cells))
    return f"{TABLES_HEADING}\n\n" + "\n".join(rows)


def _render_table(
    doc: Documentation,
    table: TableReport,
    overlay: ReadmeOverlay | None,
    fmt: Literal["csv", "duckdb"],
    windowed: WindowedArtifactState | None,
    tables: Mapping[str, TableReport],
    manifest_filename: str,
) -> str:
    """One table's section: the overlay's note, the description, what a query
    table is made from, the shape and delivery lines, the columns."""
    note = "" if overlay is None else overlay.table_notes.get(table.name, "")
    description = resolve_table_description(doc, table) or ""
    columns = "\n".join(
        _render_column(doc, table, name, type_text, tables)
        for name, type_text in table.columns
    )
    blocks = [
        f"### {table.name}",
        contained(note),
        contained(description.strip()),
        query_line(table, windowed, manifest_filename) or "",
        *shape_lines(table, fmt, windowed),
        columns,
    ]
    return "\n\n".join(block for block in blocks if block)


def _data_end(config: ExportConfig, emit: Emit) -> int:
    """Where the exported data ends: the sole branch's slice, or a base
    export's earlier `slice_at`."""
    slice_ns = emit.sidecar.branches()[0].slice_at
    if config.base is None or config.base.slice_at is None:
        return slice_ns
    return min(config.base.slice_at, slice_ns)


def render_readme(
    config: ExportConfig,
    emit: Emit,
    fmt: Literal["csv", "duckdb"],
    report: ExportReport,
    overlay: ReadmeOverlay | None,
    anchor: EffectiveAnchor | None,
    windowed: WindowedArtifactState | None,
    manifest_filename: str,
) -> str:
    """Render the README of one export invocation in the order of
    `docs/architecture/companion-artifacts.md` § The README.

    Args:
        config: The export config: its title, mode and base `slice_at`.
        emit: The open emit: its documentation and slice.
        fmt: The output format, which decides a `--next` export's delivery
            lines.
        report: The invocation's per-table report.
        overlay: The parsed overlay, or None.
        anchor: The resolved anchor, or None.
        windowed: The window's facts, or None for a full export.
        manifest_filename: The manifest's basename, named in the last line and
            under each query table.

    Returns:
        The README text, ending in one newline.
    """
    doc = emit.sidecar.documentation()
    by_name = {table.name: table for table in report.tables}
    sections = [
        f"# {config.title}",
        coverage_line(anchor, _data_end(config, emit), windowed, len(report.tables)),
        _render_overview(doc, overlay),
        _render_how_to_read(doc, config, fmt, report, windowed),
        _render_index(report.tables, windowed is not None),
        *(
            _render_table(
                doc, table, overlay, fmt, windowed, by_name, manifest_filename
            )
            for table in report.tables
        ),
        LAST_LINE.format(manifest=code_span(manifest_filename)),
    ]
    return "\n\n".join(section for section in sections if section) + "\n"
