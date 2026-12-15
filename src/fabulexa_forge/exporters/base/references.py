"""Where each reference column of a base export points.

A pure reading of the finished plan; no emit, no SQL. The engine stamps the
answer onto every `QuerySpec`.

Layer-direction invariant: imports the sibling plan module, the mode-neutral
query_spec module and the reader's records-column names only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.exporters.base.plan import REF_INDEX_PREFIX
from fabulexa_forge.exporters.query_spec import ColumnReference, ReferenceCondition
from fabulexa_forge.reader.records_columns import PROP_PREFIX

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.exporters.base.plan import (
        BasePlan,
        BaseTableSpec,
        ReferenceKey,
    )


def _output_name(spec: "BaseTableSpec", identity: str) -> str:
    """A carried column's or number's output name in one table."""
    return spec.column_renames.get(identity, identity)


def _reference_entries(
    spec: "BaseTableSpec",
    reference: "ReferenceKey",
    surfaces: "Mapping[str, KeySurface]",
    tables: "Mapping[str, BaseTableSpec]",
) -> tuple[ColumnReference, ...]:
    """Where one column of a reference points.

    Args:
        spec: The referencing table.
        reference: The reference, whose id and number columns differ only in
            `surfaces`.
        surfaces: Target kind -> the identity the column renders it in: the
            contract name of the target's column it equals.
        tables: Kind -> its output table, for every kind the export ships.

    Returns:
        One entry per target kind with a table, declared target order,
        conditioned on the kind column of an any-kind reference.
    """
    entries: list[ColumnReference] = []
    for kind, surface in surfaces.items():
        target = tables.get(kind)
        if target is None:
            continue
        when = (
            None
            if reference.kind_column is None
            else ReferenceCondition(
                column=_output_name(spec, reference.kind_column), value=kind
            )
        )
        entries.append(
            ColumnReference(
                table=target.table_name,
                column=_output_name(target, surface),
                when=when,
                partial=False,
            )
        )
    return tuple(entries)


def _table_references(
    spec: "BaseTableSpec", tables: "Mapping[str, BaseTableSpec]"
) -> "Mapping[str, tuple[ColumnReference, ...]]":
    """One table's references: per reference property its id column, when it
    ships, then its number column; a column with no entry to state is absent."""
    references: dict[str, tuple[ColumnReference, ...]] = {}
    for reference in spec.reference_keys:
        columns = {
            f"{REF_INDEX_PREFIX}{reference.property_name}": reference.key_surfaces
        }
        if reference.value_column_shipped:
            columns = {
                f"{PROP_PREFIX}{reference.property_name}": reference.value_surfaces,
                **columns,
            }
        for identity, surfaces in columns.items():
            entries = _reference_entries(spec, reference, surfaces, tables)
            if entries:
                references[_output_name(spec, identity)] = entries
    return references


def resolve_base_references(
    plan: "BasePlan",
) -> "Mapping[str, Mapping[str, tuple[ColumnReference, ...]]]":
    """Where every id and number reference column of a base plan points.

    Args:
        plan: The resolved base plan.

    Returns:
        Output table name -> output column -> its references, for every table
        of the plan; an empty inner map for a table that references nothing.
        A column with no entry to state is absent. A column's entries are
        distinct.
    """
    tables = {spec.kind: spec for spec in plan.tables}
    return {spec.table_name: _table_references(spec, tables) for spec in plan.tables}
