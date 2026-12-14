"""Faithful-read SQL builders for the reader layer.

These functions return canonical SELECT strings over base tables, filtered to the
sole branch's fork_path and a caller-supplied predicate. They carry no ORDER BY —
the caller's representation step orders. No reshaping: the rows are the base-table
rows that match.

Layer-direction invariant: imports only reader submodules, `_sql`, stdlib, and
typing (config's `PredicateValue` TYPE_CHECKING only). Never imports
exporters.* or derivations.*, and config never at runtime.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, Mapping

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.sidecar import ColumnSpec, OrphanKey, Sidecar

from fabulexa_forge._sql import (
    _sql_literal,
    quote_identifier,
    render_predicate_condition,
)
from fabulexa_forge.reader.errors import ColumnNotFoundError
from fabulexa_forge.reader.records_columns import (
    RECORDS_TABLE_PREFIX,
    cast_to_declared_type,
    presentation_id_type,
)

# The six fixed history columns, in the order the history table always carries.
_HISTORY_FIXED_COLS: tuple[str, ...] = (
    "fork_path",
    "kind",
    "record_id",
    "property",
    "sim_time",
    "value",
)


def build_records_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    records_filter: Mapping[str, PredicateValue],
) -> str:
    """Build a faithful SELECT over records__<kind>.

    The relation is filtered to fork_path and to the predicate — each entry
    rendered by `render_predicate_condition` against the column's sidecar
    type, all entries AND-joined. Columns are the kind's full sidecar column
    list, unprojected; no ORDER BY.

    Args:
        sidecar: The open emit's sidecar (schema and column-type source).
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind; resolves to the records__<kind> table.
        records_filter: Column -> predicate value; an empty mapping selects
            all rows.

    Returns:
        A complete SELECT producing the kind's matching records, in no
        declared order.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        ColumnNotFoundError: a predicate column is not a column of
            records__<kind>.
        ExportError: a predicate column's sidecar type is not one the shared
            typed-literal renderer recognizes (§ Consolidating the literal
            renderers).
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent

    col_list = ", ".join(f'"{c.name}"' for c in cols)
    conditions = [
        f'"fork_path" = {_sql_literal(fork_path)}',
        *predicate_conditions(table_name, cols, records_filter),
    ]
    where = " AND ".join(conditions)
    return f'SELECT {col_list} FROM "{table_name}" WHERE {where}'


def predicate_conditions(
    table_name: str,
    columns: "Sequence[ColumnSpec]",
    predicate: Mapping[str, PredicateValue],
) -> list[str]:
    """The unqualified SQL conditions of a column-predicate restriction.

    One condition per entry, in mapping order, each rendered by
    `render_predicate_condition` against the column's sidecar type. The
    narrowing every records and membership relation applies:
    `build_records_relation_sql`'s, the row-ordinal relation's, and
    `build_membership_relation_sql`'s alike. A column `columns` does not list
    has no sidecar type to render against: plan-time validation rejects it on
    a clean bundle and drops it with a notice on a marked one, so it never
    reaches here, and is refused rather than typed.

    Args:
        table_name: The table `columns` belongs to, for the error message.
        columns: The table's sidecar columns.
        predicate: Column -> predicate value.

    Returns:
        The conditions, to AND-join; empty for an empty mapping.

    Raises:
        ColumnNotFoundError: a predicate column is not in `columns`.
        ExportError: a predicate column's sidecar type is not one the shared
            typed-literal renderer recognizes.
    """
    col_types = {c.name: c.type for c in columns}
    conditions: list[str] = []
    for col_name, value in predicate.items():
        if col_name not in col_types:
            raise ColumnNotFoundError(
                f"no column named '{col_name}' on table '{table_name}'"
            )
        conditions.append(
            render_predicate_condition(col_name, value, col_types[col_name], None)
        )
    return conditions


def build_history_relation_sql(
    fork_path: str,
    kind: str,
    property_name: str,
    value_filter: PredicateValue | None,
) -> str:
    """Build a faithful SELECT over history for one (kind, property[, value]).

    Filtered to fork_path, kind, property_name, and — when value_filter is not
    None — value. The value comparison goes through `render_predicate_condition`
    with `sql_type: VARCHAR` (`history.value` is VARCHAR by contract), yielding
    the raw literals it renders today rather than a coercion against a source
    property's type; a list renders `IN` over those same raw literals. Columns
    are the six fixed history columns in contract order (C4 fixes history at
    exactly those six, in that order), so the sidecar is not read; no ORDER BY.

    Args:
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind to filter history to.
        property_name: The property to filter history to.
        value_filter: A predicate value matched against history.value, or
            None for no value filter.
            Callers pass None explicitly.

    Returns:
        A complete SELECT producing the matching history rows in no declared order.
    """
    col_list = ", ".join(quote_identifier(c) for c in _HISTORY_FIXED_COLS)

    conditions: list[str] = [
        f'"fork_path" = {_sql_literal(fork_path)}',
        f'"kind" = {_sql_literal(kind)}',
        f'"property" = {_sql_literal(property_name)}',
    ]
    if value_filter is not None:
        conditions.append(
            render_predicate_condition("value", value_filter, "VARCHAR", None)
        )

    where = " AND ".join(conditions)
    return f'SELECT {col_list} FROM "history" WHERE {where}'


def build_membership_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    owner_kind: str,
    property_name: str,
    where_predicate: Mapping[str, PredicateValue],
) -> str:
    """Build a faithful SELECT over the membership table for (owner_kind, property).

    The table is the entry Sidecar.membership_table(owner_kind,
    property_name) returns; its name and columns are read from the entry,
    never composed. Filtered to fork_path and to the predicate over elem__
    columns, each entry rendered by
    `render_predicate_condition` against the column's sidecar type. Columns are
    the membership table's full sidecar column list; no ORDER BY.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        owner_kind: The membership owner kind.
        property_name: The membership property naming the table.
        where_predicate: Element column -> predicate value; an empty
            mapping selects all rows.

    Returns:
        A complete SELECT producing the matching membership rows, in no
        declared order.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind,
            property_name), with the locator's message.
        ColumnNotFoundError: a predicate column is not a column of the
            membership table.
        ExportError: a predicate column's sidecar type is not one the shared
            typed-literal renderer recognizes (§ Consolidating the literal
            renderers).
    """
    table = sidecar.membership_table(owner_kind, property_name)
    table_name = table.name
    cols = table.columns

    col_list = ", ".join(f'"{c.name}"' for c in cols)
    conditions = [
        f'"fork_path" = {_sql_literal(fork_path)}',
        *predicate_conditions(table_name, cols, where_predicate),
    ]
    where = " AND ".join(conditions)
    return f'SELECT {col_list} FROM "{table_name}" WHERE {where}'


def build_orphan_key_relation_sql(
    sidecar: "Sidecar",
    kind: str,
    surface: "Literal['record_index', 'presentation_id']",
) -> str | None:
    """The orphan keys a bundle's corrupt runs recorded for one kind, as a relation.

    One row per `(kind, record_id)` of `sidecar.orphan_keys` whose key in
    `surface` is known: every orphan key under `record_index`; under
    `presentation_id` only keys that carry one. Columns `(record_id,
    <surface>)`: `record_id` VARCHAR; `record_index` BIGINT; `presentation_id`
    in the kind's declared type, each value rendered as a literal (a JSON
    integer as digits, a string single-quoted) and cast through
    `cast_to_declared_type(..., try_cast=False)`. A VALUES relation: it reads
    no table, so it binds the same inside a truncation shadow.

    Args:
        sidecar: The open emit's sidecar.
        kind: A records kind.
        surface: The key surface to project.

    Returns:
        The SELECT, or None when the kind has no such orphan key (the caller
        composes no join).

    Raises:
        SidecarStructureError: The marker is malformed or conflicting
            (propagated from `Sidecar.orphan_keys`), or the kind's
            `presentation_id` type fails `is_declared_type_name`.
    """
    keys = sorted(
        (key for (key_kind, _), key in sidecar.orphan_keys.items() if key_kind == kind),
        key=lambda key: key.record_id,
    )
    if surface == "record_index":
        rows = [
            f"({_sql_literal(key.record_id)}, CAST({key.record_index} AS BIGINT))"
            for key in keys
        ]
    else:
        rows = [
            f"({_sql_literal(key.record_id)}, {literal})"
            for key, literal in _presentation_key_literals(sidecar, kind, keys)
        ]
    if not rows:
        return None
    columns = f"{quote_identifier('record_id')}, {quote_identifier(surface)}"
    return f"SELECT {columns} FROM (VALUES {', '.join(rows)}) AS orphan_keys({columns})"


def _presentation_key_literals(
    sidecar: "Sidecar", kind: str, keys: "Sequence[OrphanKey]"
) -> list[tuple["OrphanKey", str]]:
    """Each orphan key carrying a presentation key, paired with that key as a
    literal cast to the kind's `presentation_id` type.

    Args:
        sidecar: The open emit's sidecar.
        kind: The keys' records kind; the marker's parse guarantees its records
            table carries a `presentation_id` column when any key has one.
        keys: The kind's orphan keys.

    Returns:
        `(key, CAST(<literal> AS <type>))` per key with a presentation key, in
        `keys` order: an int renders as digits, a str single-quoted.

    Raises:
        SidecarStructureError: The kind's `presentation_id` type fails
            `is_declared_type_name`.
    """
    presented = [key for key in keys if key.presentation_id is not None]
    if not presented:
        return []
    sql_type = presentation_id_type(sidecar.table(RECORDS_TABLE_PREFIX + kind))
    assert sql_type is not None, "the orphan-key parse admits no key without a type"
    return [
        (
            key,
            cast_to_declared_type(
                str(key.presentation_id)
                if isinstance(key.presentation_id, int)
                else _sql_literal(str(key.presentation_id)),
                sql_type,
                try_cast=False,
            ),
        )
        for key in presented
    ]
