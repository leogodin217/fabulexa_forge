"""The one builder of a hand-made `TableReport`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.table_shapes import bare_shape
from fabulexa_forge.exporters.query_spec import QuerySpec, build_table_report
from fabulexa_forge.writers.relation import WrittenRelation

if TYPE_CHECKING:
    from fabulexa_forge.exporters.query_spec import TableForm, TableReport


def plain_table_report(
    name: str, columns: tuple[tuple[str, str], ...], form: TableForm
) -> TableReport:
    """One output table's report with nothing to say of its columns: no source,
    key, reference or description. `dataclasses.replace` adds what a test needs.

    Args:
        name: The output table's name.
        columns: (output name, type text) pairs.
        form: The table's form.

    Returns:
        The report a full export gives of the table, of one row.
    """
    return build_table_report(
        QuerySpec(
            table_name=name, parts=(), write_mode="create", shape=bare_shape(form)
        ),
        WrittenRelation(row_count=1, columns=columns),
        "duckdb",
        windowed=False,
    )
