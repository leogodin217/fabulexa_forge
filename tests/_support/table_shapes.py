"""The `TableShape` of a hand-built `QuerySpec` or `TableReport`."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.exporters.query_spec import TableShape

if TYPE_CHECKING:
    from fabulexa_forge.exporters.query_spec import TableForm


def bare_shape(form: "TableForm") -> TableShape:
    """A shape of one form with no delivered bound, over every row.

    Args:
        form: The table's form.

    Returns:
        The shape.
    """
    return TableShape(form=form, start=None, end=None, selected=False)
