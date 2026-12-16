"""Where each reference column of a source export points.

A pure reading of the finished plan: each unit's resolved edges, delivered
columns, kind labels and selection, and the event log's sources. No emit, no
SQL. The engine stamps the answer onto every `QuerySpec`.

Layer-direction invariant: imports the sibling plan module and the
mode-neutral query_spec module only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.exporters.query_spec import ColumnReference, ReferenceCondition
from fabulexa_forge.exporters.source.plan import SourceStateTablePlan

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.exporters.source.events import (
        SourceEventLogPlan,
        SourceEventSourcePlan,
    )
    from fabulexa_forge.exporters.source.plan import (
        SourceEdgeSurface,
        SourceJunctionTablePlan,
        SourcePlan,
    )

_ITEM_TYPE_COLUMN = "item_type"
_ITEM_ID_COLUMN = "item_id"
"""The event log's reference column and the column naming its target: the
log's published contract (`events.EVENT_LOG_COLUMNS`)."""


def _state_tables_by_kind(
    plan: "SourcePlan",
) -> "Mapping[str, Sequence[SourceStateTablePlan]]":
    """Each kind's state tables, output table order; no entry for a kind
    without one."""
    by_kind: dict[str, list[SourceStateTablePlan]] = {}
    for unit in plan.tables:
        if isinstance(unit, SourceStateTablePlan):
            by_kind.setdefault(unit.kind, []).append(unit)
    return by_kind


def selects_rows(unit: "SourceStateTablePlan | SourceEventSourcePlan") -> bool:
    """Whether a state table or an events source leaves out some records of
    its kind.

    A key a marked bundle lacks is gone from `where` / `state` and leaves
    `where_matches_no_row` behind: that unit selects rows too.
    """
    return bool(unit.where or unit.state or unit.where_matches_no_row)


def _selects_alike(
    source: "SourceEventSourcePlan", table: SourceStateTablePlan
) -> bool:
    """Whether a records events source and a state table of its kind hold the
    same records: equal `where` and `state` entries, in any order."""
    return (
        {entry.key: entry for entry in source.where}
        == {entry.key: entry for entry in table.where}
        and dict(source.state) == dict(table.state)
        and source.where_matches_no_row == table.where_matches_no_row
    )


def _reference_to(
    table: SourceStateTablePlan, when: ReferenceCondition | None, partial: bool
) -> ColumnReference:
    """The reference to one state table's identity column, under its output
    name. Every state table delivers that column."""
    return ColumnReference(
        table=table.name,
        column=dict(table.columns)[table.identity_surface],
        when=when,
        partial=partial,
    )


def _edge_conditions(
    edge: "SourceEdgeSurface",
    unit: "SourceStateTablePlan | SourceJunctionTablePlan",
) -> "Mapping[str, ReferenceCondition | None]":
    """The rows on which an edge names each of its target kinds.

    Args:
        edge: The unit's resolved edge.
        unit: The referencing table.

    Returns:
        Target kind -> its condition, declared target order: on the delivered
        kind column, the value it prints for that kind; None when the column
        has one declared target and no delivered kind column. Empty for
        several targets without a delivered kind column: ids of two kinds may
        be equal, so no edge can be stated.
    """
    kind_column = (
        None if edge.kind_column is None else dict(unit.columns).get(edge.kind_column)
    )
    if kind_column is not None:
        labels = dict(unit.kind_labels)
        return {
            kind: ReferenceCondition(column=kind_column, value=labels.get(kind, kind))
            for kind in edge.target_kinds
        }
    if len(edge.target_kinds) > 1:
        return {}
    return dict.fromkeys(edge.target_kinds)


def _table_references(
    unit: "SourceStateTablePlan | SourceJunctionTablePlan",
    state_tables: "Mapping[str, Sequence[SourceStateTablePlan]]",
) -> "Mapping[str, tuple[ColumnReference, ...]]":
    """One state or junction table's references, edge order; a column with no
    entry to state is absent."""
    columns = dict(unit.columns)
    references: dict[str, tuple[ColumnReference, ...]] = {}
    for edge in unit.edge_surfaces:
        entries = tuple(
            _reference_to(table, when, selects_rows(table))
            for kind, when in _edge_conditions(edge, unit).items()
            for table in state_tables.get(kind, ())
        )
        if entries:
            references[columns[edge.source_column]] = entries
    return references


def _item_type_references(
    item_type: str,
    sources: "Sequence[SourceEventSourcePlan]",
    tables: "Sequence[SourceStateTablePlan]",
) -> tuple[ColumnReference, ...]:
    """Where `item_id` points on the rows of one item type.

    An item type one records source logs points at the tables that select the
    same records, when there are any: `partial` only under `state`, since an
    item that left the selection stays in the log and leaves the table. Any
    other points at every table of the kind.

    Args:
        item_type: The item type as the log prints it.
        sources: The sources logging it, all of one kind.
        tables: That kind's state tables, output table order.

    Returns:
        The references, output table order.
    """
    when = ReferenceCondition(column=_ITEM_TYPE_COLUMN, value=item_type)
    if len(sources) == 1 and sources[0].property is None:
        alike = [table for table in tables if _selects_alike(sources[0], table)]
        if alike:
            return tuple(
                _reference_to(table, when, bool(table.state)) for table in alike
            )
    return tuple(_reference_to(table, when, selects_rows(table)) for table in tables)


def _event_log_references(
    events: "SourceEventLogPlan",
    state_tables: "Mapping[str, Sequence[SourceStateTablePlan]]",
) -> "Mapping[str, tuple[ColumnReference, ...]]":
    """The change log's `item_id` references: source order, then output table
    order; empty when no logged kind has a table."""
    sources_by_type: dict[str, list[SourceEventSourcePlan]] = {}
    for source in events.sources:
        sources_by_type.setdefault(source.item_type, []).append(source)
    entries = tuple(
        entry
        for item_type, sources in sources_by_type.items()
        for entry in _item_type_references(
            item_type, sources, state_tables.get(sources[0].kind, ())
        )
    )
    return {_ITEM_ID_COLUMN: entries} if entries else {}


def resolve_source_references(
    plan: "SourcePlan",
) -> "Mapping[str, Mapping[str, tuple[ColumnReference, ...]]]":
    """Where every reference column of a source plan points.

    Reads only the plan: each unit's resolved edges, delivered columns, kind
    labels and selection, and the event log's sources.

    Args:
        plan: The resolved source plan.

    Returns:
        Output table name -> output column -> its references, for every unit
        of the plan, the event log included; an empty inner map for a table
        that references nothing. A column with no entry to state is absent.
        A column's entries are distinct.
    """
    state_tables = _state_tables_by_kind(plan)
    references = {
        unit.name: _table_references(unit, state_tables) for unit in plan.tables
    }
    if plan.events is not None:
        references[plan.events.name] = _event_log_references(plan.events, state_tables)
    return references
