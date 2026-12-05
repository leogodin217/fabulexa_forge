"""The source elected-key check: notice, never refuse.

Source checks every elected key its selected units render and reports a
broken one as an `elected-key-duplicate` notice — the export proceeds with
the emit's rows as they are (doc § Source: the elected-key uniqueness notice;
Decisions 13, 26, 28, 29, 31, 32). The counts come from the shared
`elected_key_counts`, the one aggregate base, dimensional and streaming's
refusing guard (`check_elected_key_unique`) also reads, so the two outcomes
never drift.

Called by the two source entry points that hold the emit — `export_source`
and the windowed compile (`engine.build_windowed_source_query_specs`); the
connection-free compile (`build_source_query_specs`) runs no check.

Layer-direction invariant: imports the mode-neutral election module, the
base-relation shadow wrap, the notice channel, and the sibling source plan /
events modules (TYPE_CHECKING only). Never imports exporters.dimensional.* or
exporters.streaming.*.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.exporters.source.events import SourceEventLogPlan
    from fabulexa_forge.exporters.source.plan import (
        SourceEdgeSurface,
        SourceJunctionTablePlan,
        SourcePlan,
        SourceStateTablePlan,
    )
    from fabulexa_forge.reader.emit import Emit

from fabulexa_forge.exporters.base_relations import shadow_base_relations
from fabulexa_forge.exporters.election import (
    ElectedKeyCounts,
    _identity_relation_end_sql,
    elected_key_counts,
)
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.exporters.source.plan import SourceStateTablePlan

ELECTED_KEY_DUPLICATE_CODE = "elected-key-duplicate"
"""The notice code (doc § Source: the elected-key uniqueness notice)."""

#: The event log's two identity-rendering columns, in the order a notice
#: names them (source.md § Identity and key election) — the log's published
#: column names.
_LOG_ITEM_COLUMN = "item_id"
_LOG_CHANGES_COLUMN = "changes"

_CheckedSurface = Literal["record_index", "presentation_id"]
_KindSurface = tuple[str, _CheckedSurface]


def _add_rendering(
    renderings: "dict[_KindSurface, list[str]]",
    kind: str,
    surface: "KeySurface",
    rendering: str,
) -> None:
    """Record one output column as rendering `(kind, surface)`.

    A `record_id` surface is never checked and is skipped; a column already
    recorded for the pair is not repeated.

    Args:
        renderings: `(kind, surface)` -> `<table>.<column>` list, built in
            output order.
        kind: The rendered kind.
        surface: The kind's elected surface.
        rendering: The `<table>.<column>` naming the rendering column.
    """
    if surface == "record_id":
        return
    names = renderings.setdefault((kind, surface), [])
    if rendering not in names:
        names.append(rendering)


def _collect_table_renderings(
    renderings: "dict[_KindSurface, list[str]]",
    table: "SourceStateTablePlan | SourceJunctionTablePlan",
) -> None:
    """Record every elected key one `tables[]` unit renders, columns order.

    A state table's identity column renders its own kind's surface; every
    `edge_surfaces` entry (a referencing column; a junction's owner and
    member id columns) renders each declared target's surface.

    Args:
        renderings: The accumulating `(kind, surface)` -> renderings map.
        table: The selected state or junction unit.
    """
    edges: "dict[str, SourceEdgeSurface]" = {
        edge.source_column: edge for edge in table.edge_surfaces
    }
    for src, out in table.columns:
        rendering = f"{table.name}.{out}"
        if isinstance(table, SourceStateTablePlan) and src == table.identity_surface:
            _add_rendering(renderings, table.kind, table.identity_surface, rendering)
        if src in edges:
            for kind, surface in edges[src].per_kind_surfaces:
                _add_rendering(renderings, kind, surface, rendering)


def _collect_log_renderings(
    renderings: "dict[_KindSurface, list[str]]", log: "SourceEventLogPlan"
) -> None:
    """Record the event log's `item_id` renderings, then its `changes` ones.

    Args:
        renderings: The accumulating `(kind, surface)` -> renderings map.
        log: The selected event-log unit.
    """
    item_rendering = f"{log.name}.{_LOG_ITEM_COLUMN}"
    for source in log.sources:
        _add_rendering(renderings, source.kind, source.item_surface, item_rendering)
    changes_rendering = f"{log.name}.{_LOG_CHANGES_COLUMN}"
    for source in log.sources:
        for edge in source.change_edges:
            for kind, surface in edge.per_kind_surfaces:
                _add_rendering(renderings, kind, surface, changes_rendering)


def collect_elected_key_renderings(
    plan: "SourcePlan", tables: "Collection[str] | None"
) -> "dict[_KindSurface, list[str]]":
    """Every checked `(kind, surface)` the selected units render, with the
    output columns that render it.

    Args:
        plan: The compiled plan.
        tables: The selected output table names, or None for every unit.

    Returns:
        `(kind, surface)` -> `<table>.<column>` renderings in output order:
        tables in declared order, the event log last (`item_id` then
        `changes`); only non-`record_id` surfaces.
    """
    renderings: "dict[_KindSurface, list[str]]" = {}
    for table in plan.tables:
        if tables is None or table.name in tables:
            _collect_table_renderings(renderings, table)
    if plan.events is not None and (tables is None or plan.events.name in tables):
        _collect_log_renderings(renderings, plan.events)
    return renderings


def elected_key_duplicate_notice(
    kind: str,
    surface: _CheckedSurface,
    counts: ElectedKeyCounts,
    renderings: "list[str]",
) -> Notice:
    """The notice for one failing identity relation (doc § Notice text).

    Args:
        kind: The checked kind.
        surface: Its elected surface.
        counts: The relation's four counts.
        renderings: The `<table>.<column>` list rendering the pair.

    Returns:
        The `elected-key-duplicate` notice; the least-key sentence is
        appended when rows exceed distinct record_id.
    """
    message = (
        f"elected key '{surface}' of kind '{kind}' is not one-to-one with"
        f" record_id (rows={counts.rows}, distinct"
        f" record_id={counts.distinct_record_ids}, distinct"
        f" {surface}={counts.distinct_values}, NULL {surface}={counts.null_values});"
        f" rendered by {', '.join(renderings)}; the export proceeds with the"
        " emit's rows as they are"
    )
    if counts.rows > counts.distinct_record_ids:
        message += (
            f"; a reference to a record with more than one {surface} renders"
            f" its least {surface}"
        )
    return Notice(code=ELECTED_KEY_DUPLICATE_CODE, message=message)


def check_source_elected_keys(
    emit: "Emit",
    plan: "SourcePlan",
    tables: "Collection[str] | None",
    base_relations: "Mapping[str, str] | None",
    notice_sink: "NoticeSink",
) -> None:
    """Check every elected key the selected units render; notice, never refuse.

    Collects, from the selected units of `plan` (declared order, the event
    log last), every `(kind, surface)` with a non-record_id surface that a
    rendered column carries, with the output columns that render it:
    a state table's identity column (`identity_surface` in `columns`), each
    `edge_surfaces` entry's per-kind surfaces (referencing columns; a
    junction's owner and member id columns) under the column's output name;
    the event log's `item_id` (each source's `item_surface`) and `changes`
    (each source's `change_edges`), named at most once each, `item_id` first
    (source.md § Identity and key election). Each `(kind, surface)` is counted once
    (`elected_key_counts`) over the kind's end-of-tape record-index /
    presentation-key relation built from `plan.sidecar` and `plan.fork_path`
    (`_identity_relation_end_sql`: `_record_index_sql` /
    `_presentation_key_sql` with horizon None),
    shadow-wrapped by `base_relations` when given (source.md § Rationale: one count,
    two outcomes). A relation
    that is not a bijection emits one notice with the text source.md § Identity and key
    election states, in
    `(kind, surface)` order; the least-key sentence is appended when rows >
    distinct record_id.

    Args:
        emit: The open physical emit (the windowed compile's own handle).
        plan: The compiled plan — the full-export plan, or the end horizon's
            plan under a windowed compile.
        tables: The selected output table names, or None for every unit
            (source.md § Identity and key election): a kind only unselected
            units render is not checked, and a notice names only selected
            tables.
        base_relations: The end horizon's truncated-tape base relations under a
            windowed compile; None at a full export (the physical tables).
        notice_sink: Receiver for the notices.

    Raises:
        RunDatabaseError: An aggregate fails to execute (propagated).
    """
    renderings = collect_elected_key_renderings(plan, tables)
    for kind, surface in sorted(renderings):
        relation_sql = _identity_relation_end_sql(
            plan.sidecar, plan.fork_path, kind, surface
        )
        if base_relations is not None:
            relation_sql = shadow_base_relations(relation_sql, base_relations)
        counts = elected_key_counts(emit, relation_sql, surface)
        if not counts.is_bijection:
            notice_sink(
                elected_key_duplicate_notice(
                    kind, surface, counts, renderings[(kind, surface)]
                )
            )
