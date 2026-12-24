"""The `history` values a property's declared type cannot read or carry.

A reconstructed tracked value renders NULL where its `history` text is no
value of the property's declared type (`properties.read_history_value`). The
two questions an exporter asks about those NULLs live here: which properties
hold such a text at all (`unreadable_properties`, one scan of `history`), and
which records reconstruct one at an instant (`build_unreadable_ids_sql`, the
as-of rule's winner there). A stream asks a third, about the values it sends as
text: which properties hold a text their typed field cannot carry
(`text_carried_properties`, one scan too). All read the physical tables by
qualified name (`main.`), so no answer moves under the base_relations shadow
wrap.

Layer-direction invariant: imports only the reader, fabulexa_forge._sql,
sibling derivations residents, and stdlib. Never imports exporters.* or
config.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge._sql import is_varchar_type, sql_literal
from fabulexa_forge.derivations.properties import (
    build_history_asof_join,
    fold_property_exprs,
    read_history_value,
    text_not_carried_sql,
)
from fabulexa_forge.reader.records_columns import PROP_PREFIX


def typed_tracked_columns(sidecar: "Sidecar", kind: str) -> "dict[str, ColumnSpec]":
    """A kind's tracked property columns whose declared type is not VARCHAR:
    the columns a reconstruction can render NULL because it cannot read them.

    Args:
        sidecar: The open emit's sidecar.
        kind: The record kind.

    Returns:
        `prop__<p>` -> its column spec, sidecar column-declaration order.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
    """
    return {
        col.name: col
        for col in sidecar.columns(f"records__{kind}")
        if col.name.startswith(PROP_PREFIX)
        and col.history_tracked is True
        and not is_varchar_type(col.type)
    }


def _unreadable_predicate(col: "ColumnSpec", value_expr: str) -> str:
    """The predicate that a tracked column's `history` value cannot be read.

    Args:
        col: The tracked `prop__<p>` column spec.
        value_expr: SQL of the `history` value (VARCHAR); an any-kind
            reference is read by its id part.

    Returns:
        A boolean SQL expression, never NULL.

    Raises:
        SidecarStructureError: The column's type is not a type name.
    """
    text_expr, _ = fold_property_exprs(col, value_expr)[0]
    return read_history_value(text_expr, col.type).unreadable


def _text_carried_predicate(marked: bool, col: "ColumnSpec", value_expr: str) -> str:
    """The predicate that a typed stream field sends a tracked column's
    `history` value as text (`text_not_carried_sql`).

    Args:
        marked: The bundle carries `forge_corruption`.
        col: The tracked `prop__<p>` column spec.
        value_expr: SQL of the `history` value (VARCHAR).

    Returns:
        A boolean SQL expression, never NULL.

    Raises:
        SidecarStructureError: The column's type is not a type name.
    """
    text_expr, _ = fold_property_exprs(col, value_expr)[0]
    return f"({text_not_carried_sql(text_expr, col.type, marked)}) IS NOT NULL"


def _properties_holding(
    emit: "Emit", fork_path: str, predicate: "Callable[[ColumnSpec, str], str]"
) -> frozenset[tuple[str, str]]:
    """The (kind, property) pairs with a `history` value meeting a predicate.

    Args:
        emit: The open emit; physical `history` is read whole.
        fork_path: The sole branch.
        predicate: (a typed tracked column, SQL of its `history` value) -> a
            boolean SQL expression.

    Returns:
        The pairs, property names bare. One scan of `history`, none when no
        tracked property has a non-VARCHAR type.

    Raises:
        SidecarStructureError: A tracked column's type is not a type name.
        RunDatabaseError: The scan fails.
    """
    conditions: list[str] = []
    for table in emit.sidecar.tables():
        if table.category != "records":
            continue
        kind = table.record_kind
        assert kind is not None  # C1: schema-required for records
        for name, col in typed_tracked_columns(emit.sidecar, kind).items():
            condition = predicate(col, 'CAST("value" AS VARCHAR)')
            conditions.append(
                f'("kind" = {sql_literal(kind)}'
                f' AND "property" = {sql_literal(name[len(PROP_PREFIX) :])}'
                f" AND {condition})"
            )
    if not conditions:
        return frozenset()
    rows = emit.query(
        'SELECT DISTINCT "kind", "property" FROM main."history"'
        f' WHERE "fork_path" = {sql_literal(fork_path)}'
        f" AND ({' OR '.join(conditions)})",
        (),
    )
    return frozenset((str(kind), str(prop)) for kind, prop in rows)


def unreadable_properties(emit: "Emit", fork_path: str) -> frozenset[tuple[str, str]]:
    """The (kind, property) pairs whose `history` holds a value their declared
    type cannot read.

    Args:
        emit: The open emit; physical `history` is read whole, whatever the
            horizon.
        fork_path: The sole branch.

    Returns:
        The pairs, property names bare; empty on a conformant emit. One scan
        of `history`, none when no tracked property has a non-VARCHAR type.

    Raises:
        SidecarStructureError: A tracked column's type is not a type name.
        RunDatabaseError: The scan fails.
    """
    return _properties_holding(emit, fork_path, _unreadable_predicate)


def text_carried_properties(emit: "Emit", fork_path: str) -> frozenset[tuple[str, str]]:
    """The (kind, property) pairs whose `history` holds a value a stream field
    of their declared type sends as text.

    A text the type cannot read; on a bundle `corrupt` marked, also one that is
    neither the type's own text of the value nor its stream form.

    Args:
        emit: The open emit; physical `history` is read whole.
        fork_path: The sole branch.

    Returns:
        The pairs, property names bare; empty on a conformant emit. One scan
        of `history`, none when no tracked property has a non-VARCHAR type.

    Raises:
        SidecarStructureError: A tracked column's type is not a type name.
        RunDatabaseError: The scan fails.
    """
    marked = bool(emit.sidecar.forge_corruption)
    return _properties_holding(
        emit, fork_path, partial(_text_carried_predicate, marked)
    )


def build_unreadable_ids_sql(
    sidecar: "Sidecar", fork_path: str, kind: str, property_name: str, at_sim_time: int
) -> str:
    """The records of `kind` whose as-of value of one property at an instant
    cannot be read.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        kind: The records kind.
        property_name: A tracked property, bare name.
        at_sim_time: The inclusive instant (the as-of rule's winner there).

    Returns:
        A SELECT of distinct `record_id`. No ORDER BY.

    Raises:
        SidecarStructureError: The property's type is not a type name.
    """
    table_name = f"records__{kind}"
    join_sql, value_expr = build_history_asof_join(
        fork_path, kind, property_name, "_h", at_sim_time, inclusive=True
    )
    unreadable = _unreadable_predicate(
        sidecar.column(table_name, f"{PROP_PREFIX}{property_name}"), value_expr
    )
    return (
        f'SELECT DISTINCT "_rec"."record_id" FROM main."{table_name}" AS "_rec"'
        f'{join_sql} WHERE "_rec"."fork_path" = {sql_literal(fork_path)}'
        f" AND {unreadable}"
    )
