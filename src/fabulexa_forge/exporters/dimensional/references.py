"""Where each `fk` and `date_ref` column of a dimensional export points.

A pure reading of the resolved declarations; no emit, no SQL. The engine
stamps the answer onto every `QuerySpec` once the whole compile is resolved,
since a dimension may be declared after the fact that names it.

Layer-direction invariant: imports the sibling populations module (the
render's own `resolve_fk_surface`), the calendar module and the mode-neutral
query_spec module only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.exporters.date_dimension import (
    DATE_DIMENSION_KEY_COLUMN,
    DATE_DIMENSION_TABLE_NAME,
)
from fabulexa_forge.exporters.dimensional.populations import resolve_fk_surface
from fabulexa_forge.exporters.query_spec import ColumnReference

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import FkClause, KeySurface, TableDecl
    from fabulexa_forge.exporters.election import Election

_CALENDAR_REFERENCE = ColumnReference(
    table=DATE_DIMENSION_TABLE_NAME,
    column=DATE_DIMENSION_KEY_COLUMN,
    when=None,
    partial=False,
)
"""Every `date_ref` column's one reference."""


def _surface_column(dimension: "TableDecl", surface: "KeySurface") -> str | None:
    """The dimension's output column carrying one identity unchanged (`from`
    or `correlation`), one in its `key` preferred, else the first declared;
    None when it projects none."""
    carriers = [
        column.name
        for column in dimension.columns
        if surface in (column.from_, column.correlation)
    ]
    in_key = [name for name in carriers if name in dimension.key]
    return next(iter(in_key or carriers), None)


def _fk_reference(
    fk: "FkClause", dimension: "TableDecl", election: "Election"
) -> ColumnReference:
    """An `fk`'s reference: its dimension, and the column carrying the key
    style the render gives the edge. Never partial: an `fk` to a record the
    dimension leaves out is NULL."""
    surface = resolve_fk_surface(election, dimension.source.kind, fk.target_key)
    return ColumnReference(
        table=dimension.name,
        column=_surface_column(dimension, surface),
        when=None,
        partial=False,
    )


def resolve_dimensional_references(
    table_decl: "TableDecl",
    dimensions: "Mapping[str, TableDecl]",
    election: "Election",
) -> "Mapping[str, tuple[ColumnReference, ...]]":
    """Where one dimensional table's `fk` and `date_ref` columns point.

    An `fk` whose dimension is not in `dimensions` has no entry.

    Args:
        table_decl: The output table's resolved declaration: what a marked
            bundle made the export leave out is already gone from it.
        dimensions: Output name -> resolved declaration, for every dimension
            the export delivers.
        election: The resolved key election, for each `fk`'s key style.

    Returns:
        Output column -> its one reference, declaration order; empty when the
        table references nothing.
    """
    references: dict[str, tuple[ColumnReference, ...]] = {}
    for column in table_decl.columns:
        if column.date_ref is not None:
            references[column.name] = (_CALENDAR_REFERENCE,)
        elif column.fk is not None and column.fk.to in dimensions:
            references[column.name] = (
                _fk_reference(column.fk, dimensions[column.fk.to], election),
            )
    return references
