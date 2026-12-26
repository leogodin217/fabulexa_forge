"""Shared `init`-proposal documentation-annotation primitives.

The three proposal engines (dimensional, source, streaming) each annotate
their emitted YAML with comments drawn from the emit's documentation view
(design doc § `init` annotations): a scenario block at the top, a
source-table description on table/dim/fact/stream stubs, and property
`description` (unit appended) on proposed property/column entries. Comments
never alter grammar — each documentation function returns comment *text*,
never an indented line; callers place and prefix it to match their own site's
YAML shape (a standalone line, a trailing suffix, or nested inside an already
fully commented alternative block). `propose_title` writes the one active key
the file-writing engines share. `comment_out` is the one way an engine
writes an entry it withholds. `render_lines` proposes a table's or a stream's
`render` from the sidecar's `time` marks. Absence is silence
throughout: an undocumented item yields `None` (or `[]` for the scenario
block), never a placeholder.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final, get_args

import yaml

from fabulexa_forge._sql import is_integer_type
from fabulexa_forge.anchor import RAW_COUNT, TemporalRender
from fabulexa_forge.exporters.instant_formats import is_marked_instant

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.reader.documentation import ColumnDoc
    from fabulexa_forge.reader.sidecar import ColumnSpec, OriginEntry, Sidecar

#: What `init` says above the commented lines that would ship the origin columns
#: (docs/architecture/origin-columns.md).
ORIGIN_LEFT_OUT: Final[str] = (
    "origin and origin_number say which step of the simulation made the row;"
    " they are left out because they can give away planted causes"
)

#: What `init` says beside a length of time's rendering. The line stays commented:
#: the sidecar does not say which unit the values are whole numbers of, and an
#: active unit that does not fit would stop the unedited proposal's export.
LENGTH_NOTE: Final[str] = (
    "a length of time: choose days, hours or minutes, the largest that every value"
    " is a whole number of; if none is, leave it in nanoseconds"
)


def formats_note(proposed: TemporalRender) -> str:
    """What `init` says of the date formats beside its proposal.

    Args:
        proposed: The format the proposal names.

    Returns:
        The comment's text: the other formats, and, beside the raw count, what
        it counts and what the others need.
    """
    others = ", ".join(form for form in get_args(TemporalRender) if form != proposed)
    if proposed == RAW_COUNT:
        return (
            f"dates: {RAW_COUNT} counts from the start of the data, which names no"
            f" start date; with `rebase:` a date can also be {others}"
        )
    return f"dates: the format can also be {others}"


def is_marked_length(column: "ColumnSpec") -> bool:
    """Whether the sidecar marks a column a length a `duration` rendering takes."""
    return column.time == "duration" and is_integer_type(column.type)


def render_lines(
    entries: "Sequence[tuple[str, ColumnSpec]]", indent: str, form: TemporalRender
) -> list[str]:
    """The proposed `render:` of a source table or a stream.

    A marked instant is elected in `form`, under one comment that names the other
    formats (`formats_note`); a marked length is offered commented
    (`LENGTH_NOTE`). A column without a mark gets no line: nothing says what it
    holds.

    Args:
        entries: (render key, column) pairs, in proposal order.
        indent: The `render:` key's indent, spaces only.
        form: The mode's format for a marked instant; the raw count where the
            emit names no start date to render another from.

    Returns:
        `render:` and one line per marked column, every line commented when no
        entry is active; `[]` when no column is marked.
    """
    lines: list[str] = []
    active = False
    for key, column in entries:
        if is_marked_instant(column):
            active = True
            lines.append(f"{indent}  {key}: {{instant: {form}}}")
        elif is_marked_length(column):
            line = f"{indent}  {key}: {{duration: minutes}}  # {LENGTH_NOTE}"
            lines += comment_out([line], f"{indent}  ")
    if active:
        return [f"{indent}render:", f"{indent}  # {formats_note(form)}", *lines]
    return [f"{indent}# render:", *lines] if lines else []


def comment_out(lines: "Sequence[str]", indent: str) -> list[str]:
    """Comment out every line of a proposed entry, uncommentable in place.

    Each line, starting with `indent`, becomes `<indent># <rest>`; removing
    the `# ` restores it.

    Args:
        lines: The entry's lines.
        indent: The prefix every line shares: spaces, or a commented block's
            own `#` and spaces.

    Returns:
        The commented lines.
    """
    return [f"{indent}# {line.removeprefix(indent)}" for line in lines]


def _scenario_name(sidecar: "Sidecar") -> str | None:
    """The emit's `scenario_name` as one line, whitespace runs collapsed.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The collapsed name, or None when it is undeclared or blank.
    """
    name = sidecar.documentation().scenario_name()
    return None if name is None else " ".join(name.split()) or None


def propose_title(sidecar: "Sidecar", noun: str) -> list[str]:
    """`init`'s title lines: the comment, then the active key.

    Args:
        sidecar: The emit's sidecar, for its `scenario_name`.
        noun: What the mode writes ("data warehouse", "application
            database").

    Returns:
        Two YAML lines. The value is quoted and its whitespace runs are
        collapsed, so any declared name gives a title that loads; a blank
        name counts as absent.
    """
    name = _scenario_name(sidecar)
    title = noun.capitalize() if name is None else f"{name}: {noun}"
    quoted = yaml.safe_dump(
        title, default_style='"', allow_unicode=True, width=float("inf")
    ).rstrip("\n")
    return [
        "# The README's first line: name the dataset for the people who will open it.",
        f"title: {quoted}",
    ]


def scenario_comment_lines(sidecar: "Sidecar") -> list[str]:
    """The scenario comment block for the top of a generated config.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        `#`-prefixed comment lines: a `# Scenario:` heading carrying
        `scenario_name` on one line (when declared and not blank), then the
        `scenario_description` lines indented beneath it (when declared);
        `[]` when the emit declares neither.
    """
    name = _scenario_name(sidecar)
    description = sidecar.documentation().scenario_description()
    if name is None and description is None:
        return []
    lines = [f"# Scenario: {name}" if name is not None else "# Scenario:"]
    if description is not None:
        lines.extend(f"#   {line}" for line in description.splitlines())
    return lines


def table_description(sidecar: "Sidecar", table_name: str) -> str | None:
    """One table's source-table description text, or None when undeclared.

    Args:
        sidecar: The open emit's sidecar.
        table_name: A table the sidecar declares.

    Returns:
        The description text (no `#` prefix), or None.

    Raises:
        TableNotFoundError: table_name is not declared by the sidecar.
    """
    return sidecar.documentation().table_description(table_name)


def origin_comment(origins: "Mapping[str, OriginEntry]") -> str:
    """The comment listing a type's origin entries, in declared position order.

    Args:
        origins: The type's origin registry (`TypeEntry.origins`).

    Returns:
        `origin ids: <id> (form <form>[, name <name>]); ...`.
    """
    rendered = [
        f"{entry.origin_id} (form {entry.form})"
        if entry.name is None
        else f"{entry.origin_id} (form {entry.form}, name {entry.name})"
        for entry in sorted(origins.values(), key=lambda e: e.position)
    ]
    return "origin ids: " + "; ".join(rendered)


def _render_column_doc(doc: "ColumnDoc") -> str:
    """Render a resolved ColumnDoc as comment text: description, unit appended.

    Args:
        doc: The resolved documentation (at least one of description/unit set).

    Returns:
        `"description (unit)"`, `"description"`, or `"(unit)"` — whichever
        of description/unit are present; a marked time's unit is followed by
        its mark, `(ns, instant)`.
    """
    if doc.unit is None:
        return str(doc.description)
    unit = doc.unit if doc.time is None else f"{doc.unit}, {doc.time}"
    return f"({unit})" if doc.description is None else f"{doc.description} ({unit})"


def column_doc_text(
    sidecar: "Sidecar", table_name: str, column_name: str
) -> str | None:
    """One declared column's documentation, rendered as comment text.

    Args:
        sidecar: The open emit's sidecar.
        table_name: The column's declared table.
        column_name: The declared column name.

    Returns:
        The rendered text (no `#` prefix), or None when the column carries
        no documentation.

    Raises:
        TableNotFoundError: table_name is not declared by the sidecar.
        ColumnNotFoundError: column_name is not declared by that table.
    """
    doc = sidecar.documentation().column_doc(table_name, column_name)
    if doc is None:
        return None
    return _render_column_doc(doc)


def membership_field_doc_text(
    sidecar: "Sidecar", table_name: str, field: str
) -> str | None:
    """One membership element-schema field's documentation, as comment text.

    A reference field's schema carries `member__<f>__kind` /
    `member__<f>__id`; the contract forwards the field declaration's
    attributes onto both, so either answers identically — this reads the
    `__kind` half by convention. A non-reference field reads its own
    `elem__<f>` column.

    Args:
        sidecar: The open emit's sidecar.
        table_name: The membership table.
        field: The bare element-schema field name.

    Returns:
        The rendered text (no `#` prefix), or None when undocumented.

    Raises:
        TableNotFoundError: table_name is not declared by the sidecar.
        ColumnNotFoundError: neither candidate column is declared by that table.
    """
    column_names = {col.name for col in sidecar.table(table_name).columns}
    kind_column = f"member__{field}__kind"
    column_name = kind_column if kind_column in column_names else f"elem__{field}"
    return column_doc_text(sidecar, table_name, column_name)
