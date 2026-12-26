"""Lookup column SQL builder for the dimensional exporter.

Builds JOIN SQL fragments and SELECT expressions for `lookup:` columns.
Composes the reference-path derivation from derivations/reference_resolution.py.

A lookup column enriches an output row with a type-1 scalar property
(prop__<property>) of a related or own record, reached via:
  - Zero-hop self-join: to is None (or equal to anchor_kind).
  - Reference-edge pathfind: to is set, hops resolved by
    `resolve_reference_path` (search, or the author's `path` hint).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ColumnDecl, TableDecl
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.anchor import render_anchor_temporal_expr
from fabulexa_forge.derivations.reference_resolution import (
    get_fork_path_from_sidecar,
    resolve_reference_path,
)
from fabulexa_forge.errors import ExportError, InstantSourceIsBigint
from fabulexa_forge.exporters.dimensional.fk import reference_path_join


def lookup_terminal(col_decl: "ColumnDecl", anchor_kind: str) -> tuple[str, str]:
    """The kind a `lookup:` column reads and the column it projects there.

    The one reading of the clause's terminal: `to`, or the anchor kind for a
    zero-hop self lookup; the projected column is `prop__<property>`. The SQL
    builder, LookupColumnSafety and validation's absent-column resolution
    share it.

    Args:
        col_decl: The column declaration (lookup mode set).
        anchor_kind: The grain's record kind.

    Returns:
        (terminal kind, `prop__<property>`).
    """
    assert col_decl.lookup is not None
    lookup = col_decl.lookup
    terminal_kind = lookup.to if lookup.to is not None else anchor_kind
    return terminal_kind, f"prop__{lookup.property}"


def build_lookup_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    anchor_alias: str,
    source_grain: str,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
) -> tuple[str, list[str]]:
    """Build the SELECT expression + JOIN clauses for a `lookup:` column.

    Composes the reference-path derivation: resolves the hop chain and LEFT
    JOINs the relation with terminal_projection='prop__<property>'
    (`reference_path_join`). The SELECT projects the derivation's `resolved`
    column aliased to col_decl.name, in the clause's `as` format when it names
    one. Fan-out-free: the relation is one row per
    grain anchor row, and where a target's copies disagree the least value
    in VARCHAR order is read.

    On a records grain the relation is one row per anchor records row, joined
    on `(record_id, row_ordinal)`; on any other grain one row per record_id,
    joined on record_id. Each reference hop adds one LEFT JOIN inside the
    subquery. All JOIN aliases are namespaced by col_decl.name
    (`_lookup_<col>`).

    Args:
        col_decl: The column declaration (lookup mode set).
        table_decl: The output table declaration (for error messages).
        anchor_kind: The grain's record kind (table_decl.source.kind).
        anchor_alias: SQL alias for the grain's base table (e.g. "_grain").
        source_grain: The grain type ('records', 'history_point',
            'history_interval', 'membership').
        sidecar: The open emit's sidecar.
        anchor: The resolved EffectiveAnchor, or None.

    Returns:
        (select_expr, join_clauses) — insert join_clauses before the ORDER BY, use
        select_expr in the SELECT list. join_clauses contains the one derivation
        subquery LEFT JOIN.

    Raises:
        ExportError: ReferencePathResolvable (`resolve_reference_path`).
    """
    assert col_decl.lookup is not None
    lookup = col_decl.lookup

    terminal_kind, terminal_projection = lookup_terminal(col_decl, anchor_kind)
    alias_ns = f"_lookup_{col_decl.name}"
    context_label = f"{table_decl.name}.{col_decl.name}"

    hops = resolve_reference_path(
        anchor_kind, terminal_kind, lookup.path, sidecar, context_label
    )

    fork_path = get_fork_path_from_sidecar(sidecar)

    deriv_alias = f"{alias_ns}_rp"
    join_clauses = [
        reference_path_join(
            sidecar,
            fork_path,
            anchor_kind,
            hops,
            terminal_projection,
            source_grain,
            anchor_alias,
            deriv_alias,
        )
    ]
    resolved = f'"{deriv_alias}"."resolved"'
    select_expr = (
        f'{resolved} AS "{col_decl.name}"'
        if lookup.as_ is None
        else render_anchor_temporal_expr(anchor, resolved, col_decl.name, lookup.as_)
    )
    return select_expr, join_clauses


def _check_lookup_column_constant(
    sidecar: "Sidecar",
    kind: str,
    column_name: str,
    role_label: str,
    table_decl: "TableDecl",
    col_decl: "ColumnDecl",
) -> None:
    """Refuse LookupColumnSafety's class clause for one consulted column.

    Every consulted column must be temporal_class: constant.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records-category kind owning the column.
        column_name: The column name (prop__ prefix included).
        role_label: "terminal property" or "traversed hop column" (the error
            message's role phrase).
        table_decl: The output table declaration (for error messages).
        col_decl: The lookup column declaration (for error messages).

    Raises:
        ExportError: The column's temporal_class is not constant.
        TemporalClassUnavailableError: Propagated.
    """
    cls = sidecar.temporal_class(f"records__{kind}", column_name)
    if cls != "constant":
        raise ExportError(
            f"lookup column '{table_decl.name}.{col_decl.name}':"
            f" {role_label} '{column_name}' on kind '{kind}'"
            f" is temporal_class: {cls}; only constant columns are allowed"
        )


def check_lookup_temporal_safety(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    source_grain: str,
    sidecar: "Sidecar",
) -> None:
    """Business rule: a lookup reads only temporally constant columns and resolves
    cleanly.

    Resolves the terminal kind and the reference path, then verifies: (0) the table is
    not `scd: type2` (the SCD-2 wide builder does not project lookup columns); (1) the
    grain is not `records` for a zero-hop self lookup; (2) the terminal records table
    and its prop__<property> column exist; (3) the terminal property and every
    traversed hop column resolve through Sidecar.temporal_class and are
    temporal_class: constant, per consulted column, no terminal-vs-hop special
    case.

    Args:
        col_decl: The column declaration (lookup mode set).
        table_decl: The output table declaration (carries `scd`; for error messages).
        anchor_kind: The grain's record kind.
        source_grain: The grain type.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: the table is `scd: type2`; a zero-hop self lookup on a `records`
            grain (redundant with `from`); the terminal records table or
            prop__<property> is absent; the reference path is unresolvable or
            ambiguous; or the terminal property or any traversed hop column is
            not temporal_class: constant.
        InstantSourceIsBigint: The clause names a format and the property is no
            BIGINT.
        TemporalClassUnavailableError: Propagated — a consulted column's temporal
            pair is unavailable (non-conformant emit).
    """
    assert col_decl.lookup is not None
    lookup = col_decl.lookup

    # (0) SCD-2 rejection
    if table_decl.scd == "type2":
        raise ExportError(
            f"lookup column '{table_decl.name}.{col_decl.name}'"
            " is not supported on scd: type2 tables"
        )

    terminal_kind, property_col = lookup_terminal(col_decl, anchor_kind)

    # (1) Zero-hop self lookup on records grain is redundant with `from`
    if terminal_kind == anchor_kind and source_grain == "records":
        raise ExportError(
            f"lookup column '{table_decl.name}.{col_decl.name}':"
            " zero-hop self lookup on a records grain is redundant with `from`;"
            " use `from` to project a records column directly"
        )

    # (2) Terminal records table and prop__<property> must exist
    terminal_table = f"records__{terminal_kind}"
    try:
        terminal_cols = sidecar.columns(terminal_table)
    except Exception:
        raise ExportError(
            f"lookup column '{table_decl.name}.{col_decl.name}':"
            f" terminal kind '{terminal_kind}' has no records table '{terminal_table}'"
        )

    terminal_col_map = {c.name: c for c in terminal_cols}
    if property_col not in terminal_col_map:
        raise ExportError(
            f"lookup column '{table_decl.name}.{col_decl.name}':"
            f" property '{property_col}' not found on '{terminal_table}'"
        )

    if lookup.as_ is not None and terminal_col_map[property_col].type != "BIGINT":
        raise InstantSourceIsBigint(
            f"lookup column '{table_decl.name}.{col_decl.name}': instant rendering"
            f" requires a BIGINT sim-time source"
            f" (got {terminal_col_map[property_col].type})"
        )

    # (3) Resolve path and check each hop + terminal for temporal_class: constant
    context_label = f"{table_decl.name}.{col_decl.name}"
    hops = resolve_reference_path(
        anchor_kind, terminal_kind, lookup.path, sidecar, context_label
    )

    for hop in hops:
        _check_lookup_column_constant(
            sidecar,
            hop.source_kind,
            hop.column.name,
            "traversed hop column",
            table_decl,
            col_decl,
        )

    _check_lookup_column_constant(
        sidecar,
        terminal_kind,
        property_col,
        "terminal property",
        table_decl,
        col_decl,
    )
