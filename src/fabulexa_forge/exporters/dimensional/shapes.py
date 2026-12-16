"""What a reader is looking at in each dimensional table: its shape.

A pure reading of one resolved declaration; no emit, no SQL. The engine stamps
the answer onto the table's `QuerySpec`.

Layer-direction invariant: imports config.models and the mode-neutral
query_spec module only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fabulexa_forge.config.models import scd_window_bound
from fabulexa_forge.exporters.query_spec import TableShape

if TYPE_CHECKING:
    from fabulexa_forge.config.models import TableDecl
    from fabulexa_forge.exporters.query_spec import TableForm


def _form(table_decl: "TableDecl") -> "TableForm":
    """The table's form, from its role, grain and `scd`."""
    grain = table_decl.source.grain
    if table_decl.role == "fact":
        return "fact" if grain in ("records", "history_point") else "fact_span"
    if table_decl.scd == "type2":
        return "dimension_history"
    return "dimension" if grain == "records" else "dimension_other"


def _bound_column(
    table_decl: "TableDecl", bound: "Literal['valid_from', 'valid_to']"
) -> str | None:
    """The first output column deriving one validity bound, or None."""
    for column in table_decl.columns:
        if (
            column.derived is not None
            and scd_window_bound(column.derived.scd_window) == bound
        ):
            return column.name
    return None


def dimensional_shape(table_decl: "TableDecl", matches_no_row: bool) -> TableShape:
    """One dimensional table's shape, from its role, grain and `scd`.

    Args:
        table_decl: The output table's resolved declaration.
        matches_no_row: The resolution dropped a predicate key the bundle
            lacks; the table selects rows all the same.

    Returns:
        The shape. On a `dimension_history`, `start` and `end` are the output
        names of the columns deriving the `valid_from` and `valid_to` bounds
        (`scd_window_bound`, so both spellings), the first of each in
        declaration order. A `date_ref` to a bound is a calendar key, not a
        bound. `selected` is True under `where`, `state` or `matches_no_row`.
    """
    form = _form(table_decl)
    versioned = form == "dimension_history"
    source = table_decl.source
    return TableShape(
        form=form,
        start=_bound_column(table_decl, "valid_from") if versioned else None,
        end=_bound_column(table_decl, "valid_to") if versioned else None,
        selected=bool(source.where or source.state or matches_no_row),
    )
