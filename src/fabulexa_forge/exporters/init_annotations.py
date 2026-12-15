"""Shared `init`-proposal documentation-annotation primitives.

The three proposal engines (dimensional, source, streaming) each annotate
their emitted YAML with comments drawn from the emit's documentation view
(design doc § `init` annotations): a scenario block at the top, a
source-table description on table/dim/fact/stream stubs, and property
`description` (unit appended) on proposed property/column entries. Comments
never alter grammar — each documentation function returns comment *text*,
never an indented line; callers place and prefix it to match their own site's
YAML shape (a standalone line, a trailing suffix, or nested inside an already
fully commented alternative block). `comment_out` is the one way an engine
writes an entry it withholds. Absence is silence
throughout: an undocumented item yields `None` (or `[]` for the scenario
block), never a placeholder.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.reader.documentation import ColumnDoc
    from fabulexa_forge.reader.sidecar import OriginEntry, Sidecar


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


def scenario_comment_lines(sidecar: "Sidecar") -> list[str]:
    """The scenario comment block for the top of a generated config.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        `#`-prefixed comment lines: a `# Scenario:` heading carrying
        `scenario_name` (when declared), then the `scenario_description`
        lines indented beneath it (when declared); `[]` when the emit
        declares neither.
    """
    doc = sidecar.documentation()
    name = doc.scenario_name()
    description = doc.scenario_description()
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
        of description/unit are present.
    """
    if doc.description is None:
        return f"({doc.unit})"
    if doc.unit is None:
        return doc.description
    return f"{doc.description} ({doc.unit})"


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
