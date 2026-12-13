"""The tape's-end disagreement relation: the one reconciliation predicate.

A bundle states each tracked value twice: the `history` series and the records
cell. At the tape's end (the sole branch's slice_at) the cell is authoritative
(design doc `docs/architecture/pending/defects-visible-in-every-mode.md`
§ Mechanism 3, Reconciliation; Decision 10). `build_tape_end_disagreement_sql`
names the records rows whose cells disagree with their `history` as-of values
at slice_at; every fold that closes with a reconciliation reads it, so the
predicate never drifts between them.

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
sibling derivations residents, and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar

from fabulexa_forge._sql import _sql_literal
from fabulexa_forge.derivations.properties import (
    split_any_kind_history_value,
    try_cast_to_declared_type,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    build_records_row_ordinal_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.records_columns import PROP_PREFIX


def _tracked_property_columns(
    sidecar: "Sidecar", kind: str, tracked_properties: Sequence[str]
) -> list["ColumnSpec"]:
    """The `prop__<p>` column of each name in `tracked_properties`, in order.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        tracked_properties: Bare property names.

    Returns:
        One column spec per name, in `tracked_properties` order.

    Raises:
        TableNotFoundError: records__<kind> is absent.
        ExportError: A name is not a history-tracked property of `kind`.
    """
    tracked = {
        col.name[len(PROP_PREFIX) :]: col
        for col in sidecar.columns(f"records__{kind}")
        if col.name.startswith(PROP_PREFIX) and col.history_tracked is True
    }
    missing = [prop for prop in tracked_properties if prop not in tracked]
    if missing:
        raise ExportError(
            f"kind '{kind}': {missing} are not history-tracked properties;"
            " the tape's-end reconciliation compares tracked properties only"
        )
    return [tracked[prop] for prop in tracked_properties]


def _asof_values_sql(
    fork_path: str, kind: str, tracked_properties: Sequence[str], slice_at: int
) -> str:
    """Each record's as-of value of every tracked property at slice_at, pivoted.

    One grouped aggregate over the kind's `history` rows of
    `tracked_properties` at or before slice_at (inclusive): per record_id, for
    each property, the MIN of the struct (negated sim_time, value IS NULL,
    value as VARCHAR), whose `v` field is the as-of rule's winner (the latest
    instant's least non-NULL value in VARCHAR order, NULL when every row there
    is NULL). Reads `history` unqualified (the presented relation).

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        tracked_properties: Non-empty bare property names.
        slice_at: The inclusive bound.

    Returns:
        A SELECT of record_id, then one VARCHAR column `_v<i>` per
        tracked_properties[i]. No ORDER BY.
    """
    winners = ", ".join(
        "struct_extract(min(CASE WHEN"
        f' "property" = {_sql_literal(prop)} THEN struct_pack('
        't := -"sim_time", n := "value" IS NULL,'
        " v := CAST(\"value\" AS VARCHAR)) END), 'v')"
        f' AS "_v{index}"'
        for index, prop in enumerate(tracked_properties)
    )
    prop_list = ", ".join(_sql_literal(prop) for prop in tracked_properties)
    return (
        f'SELECT "record_id", {winners} FROM "history"'
        f' WHERE "fork_path" = {_sql_literal(fork_path)}'
        f' AND "kind" = {_sql_literal(kind)}'
        f' AND "property" IN ({prop_list})'
        f' AND "sim_time" <= {slice_at}'
        ' GROUP BY "record_id"'
    )


def _disagreement_predicate(col: "ColumnSpec", asof_expr: str) -> str:
    """The SQL condition true when one property's cell disagrees with its as-of.

    The as-of value cast to the declared type is distinct from the cell, or
    the as-of value is non-NULL and the cast fails (an uncastable value
    counts as distinct). An any-kind pair compares (kind column, id cell)
    with the `<kind>:<id>` value split at its first colon; a non-NULL value
    with no colon splits to NULLs and is uncastable.

    Args:
        col: The tracked property's `prop__<p>` column spec.
        asof_expr: The as-of value (VARCHAR SQL expression).

    Returns:
        A parenthesized boolean SQL condition over `"_rec"` and `asof_expr`.

    Raises:
        ExportError: The column's declared type is not a recognized SQL type.
    """
    cell = f'"_rec"."{col.name}"'
    if col.references_kind_column is None:
        id_expr = asof_expr
        kind_clause = ""
    else:
        kind_expr, id_expr = split_any_kind_history_value(asof_expr)
        kind_cell = f'CAST("_rec"."{col.references_kind_column}" AS VARCHAR)'
        kind_clause = f"{kind_expr} IS DISTINCT FROM {kind_cell} OR "
    typed = try_cast_to_declared_type(id_expr, col.type)
    return (
        f"({kind_clause}{typed} IS DISTINCT FROM {cell}"
        f" OR ({asof_expr} IS NOT NULL AND {typed} IS NULL))"
    )


def build_tape_end_disagreement_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    tracked_properties: Sequence[str],
    slice_at: int,
) -> str:
    """The records rows of `kind` whose cells disagree with `history` at slice_at.

    The one reconciliation predicate (doc § Mechanism 3, Reconciliation;
    Decision 10), shared by both folds. One row per records row of `kind` on
    `fork_path`, keyed `(record_id, row_ordinal)` by the fold spine's numbering
    (`build_records_row_ordinal_sql`: 1 on every row whose record_id is
    unique), whose cell disagrees on any of `tracked_properties` with that
    property's as-of value at `slice_at` inclusive (the as-of rule's winner:
    the latest instant's least non-NULL value in VARCHAR order, NULL when every
    row there is NULL; NULL when the record has no row at or before
    `slice_at`): `TRY_CAST(asof AS <declared type>) IS DISTINCT FROM cell`, or
    `asof` non-NULL and the cast fails; an any-kind pair compares
    `(ref_kind__<p>, prop__<p>)` with the split history value. `history` rows
    stamped after `slice_at` are not read. An empty `tracked_properties` yields
    no row. No ORDER BY.

    The as-of values are one grouped aggregate over the kind's `history` rows
    of `tracked_properties` at or before `slice_at` (per `(record_id,
    property)`: the latest instant, then its least value), pivoted to one row
    per record_id: the form the design probe measured (Decision 12). Not one
    as-of join per property (sprint decision 15: the per-property joins ran
    the streaming memory guard out of memory). It reads `history` unqualified
    (the presented relation), so under a truncation at or past `slice_at` (the
    only one a caller reconciles) it reads the identity presentation.

    Args:
        sidecar: The open emit's sidecar (declared types, history_tracked).
        fork_path: The sole branch.
        kind: The records kind.
        tracked_properties: The history-tracked properties compared, bare
            names (row-state-events: every tracked property of the kind;
            versioned-intervals: the versioned ones).
        slice_at: The tape's end, passed by a caller holding the physical
            sidecar.

    Returns:
        A SELECT of `record_id`, `row_ordinal`.

    Raises:
        ExportError: A name in `tracked_properties` is not a history-tracked
            property of `kind`, or its declared type is not a recognized SQL
            type.
    """
    cols = _tracked_property_columns(sidecar, kind, tracked_properties)
    rows_sql = build_records_row_ordinal_sql(sidecar, fork_path, kind, {})
    projection = f'"_rec"."record_id", "_rec"."{ROW_ORDINAL_COLUMN}"'
    if not cols:
        return f'SELECT {projection} FROM ({rows_sql}) AS "_rec" WHERE FALSE'
    asof_sql = _asof_values_sql(fork_path, kind, tracked_properties, slice_at)
    disagrees = " OR ".join(
        _disagreement_predicate(col, f'"_asof"."_v{index}"')
        for index, col in enumerate(cols)
    )
    return (
        f'SELECT {projection} FROM ({rows_sql}) AS "_rec"'
        f' LEFT JOIN ({asof_sql}) AS "_asof"'
        ' ON "_asof"."record_id" = "_rec"."record_id"'
        f" WHERE {disagrees}"
    )
