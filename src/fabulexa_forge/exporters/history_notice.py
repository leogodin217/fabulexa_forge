"""The `history-value-uncastable` notice: how many rows of an output column
render NULL because a reconstructed `history` value is no value of the
property's declared type, or, where a corrupt run dropped the property's column,
none its election takes.

Every mode that renders a tracked property in a typed column builds one
`UncastableSite` per such column, beside its `reference-unrenderable` sites,
and reports them through `report_uncastable_history_values`. A column read
from the records cells, and a place that shows the text itself (the event
log, a stream), is no site.

Layer-direction invariant: mode-neutral; imports the reader (TYPE_CHECKING
only), the derivations layer and fabulexa_forge.notices. Never imports
exporters.base.*, exporters.dimensional.*, exporters.source.* or
exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations.unreadable_history import (
    build_unreadable_ids_sql,
    unreadable_properties,
)
from fabulexa_forge.notices import HISTORY_VALUE_UNCASTABLE, Notice, text_place


@dataclass(frozen=True)
class UncastableSite:
    """One output column that renders a reconstructed tracked property its type,
    or its election, may not read.

    Attributes:
        table: The output table name (after `rename`).
        column: The output column name (after `rename`).
        kind: The property's record kind.
        property_name: The tracked property, bare name.
        read_as: What the column reads the text as, after "not a": the
            property's declared type, or under `column_dropped` what the
            column's election takes.
        column_dropped: A corrupt run dropped the property's records column, so
            the property has no declared type and no log or stream shows it.
        count_parts: One SELECT returning one BIGINT per part of the table
            (`QuerySpec.parts`), over the part's own FROM, joins and row
            selection: its output rows whose value cannot be read. The
            site's count is their sum, each run on its own.
    """

    table: str
    column: str
    kind: str
    property_name: str
    read_as: str
    column_dropped: bool
    count_parts: tuple[str, ...]


def unreadable_at_condition(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    property_name: str,
    at_sim_time: int,
    relation_alias: str,
) -> str:
    """The condition that a row's record reconstructs an unreadable value at
    an instant.

    Args:
        sidecar: The compile's sidecar.
        fork_path: The sole branch.
        kind: The records kind the relation's rows are of.
        property_name: The tracked property, bare name.
        at_sim_time: The inclusive instant the table is reconstructed at.
        relation_alias: The SQL alias of the render's own relation.

    Returns:
        A boolean SQL: `record_id` semi-joined to `build_unreadable_ids_sql`.

    Raises:
        SidecarStructureError: The property's type is not a type name.
    """
    ids_sql = build_unreadable_ids_sql(
        sidecar, fork_path, kind, property_name, at_sim_time
    )
    return f'"{relation_alias}"."record_id" IN ({ids_sql})'


def _uncastable_message(site: UncastableSite, count: int) -> str:
    """The notice text for one site.

    Args:
        site: The site.
        count: The rows rendering an unreadable value (positive).

    Returns:
        The rendered message.
    """
    return (
        f"table '{site.table}' column '{site.column}': {count} reconstructed"
        f" value(s) of {site.kind}.{site.property_name} are not a"
        f" {site.read_as}, so they render NULL."
        f" {text_place(site.column_dropped, 'text')}"
    )


def report_uncastable_history_values(
    emit: "Emit",
    fork_path: str,
    sites: "Sequence[UncastableSite]",
    notice_sink: "NoticeSink",
) -> None:
    """Deliver one `history-value-uncastable` notice per site rendering at
    least one unreadable value.

    Runs `unreadable_properties` once when a site's property has its column,
    then only the counts of such sites whose (kind, property) it returned and
    of every site whose column is dropped, in the order given (tables in
    declared order, columns in output order). A zero count delivers nothing.
    Never changes output or exit status; fires on any bundle, marked or not.

    Args:
        emit: The open emit (the handle the compile's SQL binds to).
        fork_path: The sole branch.
        sites: The compile's sites.
        notice_sink: The caller's notice sink.

    Raises:
        SidecarStructureError: A tracked column's type is not a type name.
        RunDatabaseError: The scan or a count fails in DuckDB.
    """
    unreadable: frozenset[tuple[str, str]] = frozenset()
    if any(not site.column_dropped for site in sites):
        unreadable = unreadable_properties(emit, fork_path)
    for site in sites:
        declared = not site.column_dropped
        if declared and (site.kind, site.property_name) not in unreadable:
            continue
        count = sum(cast(int, emit.query(part, ())[0][0]) for part in site.count_parts)
        if count:
            notice_sink(
                Notice(
                    code=HISTORY_VALUE_UNCASTABLE,
                    message=_uncastable_message(site, count),
                )
            )
