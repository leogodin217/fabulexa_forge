"""FK labeled-edge pathfind for the dimensional exporter.

Builds JOIN SQL fragments for two edge types:
  - via: reference  — transitive equality joins along prop__<x> columns that
                      carry a `references` annotation in the sidecar. Multi-hop.
  - via: membership — locate the owner kind's membership table by its sidecar
                      entry (`find_membership_table`), refuse a member kind
                      its reference field never declares, join on record_id
                      + the where predicate, project member__<member_field>__id
                      whose kind = dim's source kind.

`check_fk_slice_only` enforces SliceOnlyColumnRefused over the traversed hop
chain (and, for point-in-time membership FKs, the as_of column) — called from
validate_table immediately after build_fk_expr.

All functions are module-level for independent testability.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import (
        ColumnDecl,
        DimensionalConfig,
        KeySurface,
        TableDecl,
    )
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

from fabulexa_forge._sql import render_predicate_condition
from fabulexa_forge.derivations.reference_resolution import (
    _collect_reference_columns,
    _find_all_reference_paths,
    _path_hint_to_cols,
    build_membership_edge_sql,
    build_reference_path_sql,
    get_fork_path_from_sidecar,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.populations import (
    dim_identity_relation_at_end_sql,
)
from fabulexa_forge.exporters.slice_only import (
    is_slice_only,
    slice_only_refusal_message,
)

# ---------------------------------------------------------------------------
# FK surface dispatch (shared by all four builders)
# ---------------------------------------------------------------------------


def _dispatch_fk_surface(
    record_id_expr: str,
    sidecar: "Sidecar",
    fork_path: str,
    resolved_surface: "KeySurface",
    target_kind: str,
    ident_alias: str,
    output_name: str,
) -> "tuple[str, str | None]":
    """Project one FK's resolved surface off a record-id-producing expression.

    The shared private dispatch the doc's four FK builders replace their
    local `target_key == 'presentation_id'` arm with (sprint contracts § 4):
    `record_id` projects `record_id_expr` verbatim, no extra join;
    `record_index` / `presentation_id` LEFT JOINs the target kind's identity
    relation (`dim_identity_relation_at_end_sql`) keyed on `record_id_expr`
    and projects the surface column — an unresolved target is NULL through
    the LEFT JOIN, no CASE logic.

    Args:
        record_id_expr: A qualified SQL expression producing the resolved
            target's record_id (or NULL when unresolved/kind-mismatched).
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `get_fork_path_from_sidecar`.
        resolved_surface: The FK's one resolved surface.
        target_kind: The dim's source kind.
        ident_alias: A unique alias for the identity-relation join.
        output_name: The FK column's output name.

    Returns:
        (select_expr, extra_join_clause_or_None).
    """
    if resolved_surface == "record_id":
        return f'{record_id_expr} AS "{output_name}"', None
    relation_sql = dim_identity_relation_at_end_sql(
        sidecar, fork_path, target_kind, resolved_surface
    )
    join = (
        f'LEFT JOIN ({relation_sql}) AS "{ident_alias}"'
        f' ON "{ident_alias}"."record_id" = {record_id_expr}'
    )
    select_expr = f'"{ident_alias}"."{resolved_surface}" AS "{output_name}"'
    return select_expr, join


# ---------------------------------------------------------------------------
# FK target validation
# ---------------------------------------------------------------------------


def check_fk_target_is_dim(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    config: "DimensionalConfig",
) -> "TableDecl":
    """Enforce FkTargetIsDim: fk.to names a declared role='dim' table.

    Args:
        col_decl: The column declaration with fk set.
        table_decl: The output table declaration (for error messages).
        config: The dimensional config (to search declared tables).

    Returns:
        The target TableDecl.

    Raises:
        ExportError: fk.to does not name a declared dimension.
    """
    assert col_decl.fk is not None
    to_name = col_decl.fk.to
    for t in config.tables:
        if t.name == to_name and t.role == "dim":
            return t
    raise ExportError(
        f"FK target '{to_name}' on '{table_decl.name}.{col_decl.name}'"
        " is not a declared dimension"
    )


# ---------------------------------------------------------------------------
# Reference FK SQL builder
# ---------------------------------------------------------------------------


def build_reference_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    anchor_alias: str,
    target_kind: str,
    sidecar: "Sidecar",
    source_grain: str,
    resolved_surface: "KeySurface",
) -> tuple[str, list[str]]:
    """Build the SELECT expression + JOIN clauses for a via:reference FK column.

    Composes the reference-path derivation: resolves the hop chain, calls
    build_reference_path_sql to produce a subquery resolving to record_id,
    and LEFT JOINs it on record_id. Fan-out-free: the derivation guarantees
    at most one resolved per anchor record_id. The resolved record_id is then
    projected through `_dispatch_fk_surface` — verbatim under `record_id`, or
    LEFT JOINed against the target kind's identity relation under
    `record_index` / `presentation_id`.

    For any non-records grain (history_point, history_interval, membership) the
    reference chain starts from records__<anchor_kind> joined on record_id; only
    a records grain carries the anchor's prop__ columns on the grain row. Rows
    whose record_id has no matching records row emit NULL — the documented
    non-records-grain FK limitation. Every emitted JOIN alias is namespaced by
    the output column name, so multiple FK columns on one table never collide.

    Args:
        col_decl: The FK column declaration (fk.via == 'reference').
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind.
        anchor_alias: SQL alias for the grain's base table (e.g. "_grain").
        target_kind: The dim's source kind (the FK lands here).
        sidecar: The open emit's sidecar.
        source_grain: The grain type ('records', 'history_point',
            'history_interval', 'membership'); only 'records' skips the
            preamble records JOIN.
        resolved_surface: The FK's one resolved surface (inherited or the
            explicit `target_key`).

    Returns:
        (select_expr, join_clauses) — insert join_clauses before the ORDER BY,
        use select_expr in the SELECT list.

    Raises:
        ExportError: ReferencePathResolvable — no path, or ambiguous path.
    """
    assert col_decl.fk is not None

    ref_map = _collect_reference_columns(sidecar)
    path_hint = col_decl.fk.path
    context_label = f"{table_decl.name}.{col_decl.name}"

    if path_hint is not None:
        hops = _path_hint_to_cols(path_hint, anchor_kind, sidecar, context_label)
    else:
        paths = _find_all_reference_paths(anchor_kind, target_kind, ref_map)
        if not paths:
            raise ExportError(
                f"no reference path from '{anchor_kind}' to '{target_kind}'"
                f" for '{context_label}'"
            )
        if len(paths) > 1:
            raise ExportError(
                f"ambiguous reference path from '{anchor_kind}' to '{target_kind}'"
                f" for '{context_label}';"
                " supply `path` (ordered prop__ columns)"
            )
        hops = paths[0]

    alias_ns = f"_fk_{col_decl.name}"
    fork_path = get_fork_path_from_sidecar(sidecar)

    deriv_sql = build_reference_path_sql(
        sidecar=sidecar,
        fork_path=fork_path,
        anchor_kind=anchor_kind,
        hop_columns=hops,
        terminal_projection="record_id",
    )
    deriv_alias = f"{alias_ns}_rp"

    join_clauses = [
        f'LEFT JOIN ({deriv_sql}) AS "{deriv_alias}"'
        f' ON "{deriv_alias}"."record_id" = "{anchor_alias}"."record_id"'
    ]
    select_expr, extra_join = _dispatch_fk_surface(
        f'"{deriv_alias}"."resolved"',
        sidecar,
        fork_path,
        resolved_surface,
        target_kind,
        f"{alias_ns}_ident",
        col_decl.name,
    )
    if extra_join is not None:
        join_clauses.append(extra_join)
    return select_expr, join_clauses


# ---------------------------------------------------------------------------
# Membership FK SQL builder
# ---------------------------------------------------------------------------


def find_membership_table(
    sidecar: "Sidecar",
    owner_kind: str,
    property_name: str | None,
    context_label: str,
) -> "TableSpec":
    """The membership table an edge or grain over `owner_kind` reads.

    Selected by the sidecar entry's `category` ("membership"), `record_kind`
    (== owner_kind) and `property` (== property_name), never by table-name
    matching. The membership grain's source and every membership FK form call
    it; the owner kind is the edge form's (the anchor kind for `via:
    membership` on a records, history or membership grain; the destination
    kind for the point-in-time `as_of` form).

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The owning kind.
        property_name: The collection property, or None to take the kind's sole
            collection.
        context_label: `table.column` (or `table` for a grain), for messages.

    Returns:
        The membership table's entry.

    Raises:
        ExportError: MembershipEdgeResolvable — no entry for the pair; or
            `property_name` is None and the kind owns no collection or several
            (the message lists them).
    """
    owned = [
        t
        for t in sidecar.tables()
        if t.category == "membership" and t.record_kind == owner_kind
    ]
    if property_name is not None:
        for table in owned:
            if table.property == property_name:
                return table
        raise ExportError(
            f"membership '{context_label}' is unresolvable: kind '{owner_kind}'"
            f" owns no collection '{property_name}' in emit"
        )
    if not owned:
        raise ExportError(
            f"membership '{context_label}' is unresolvable: kind '{owner_kind}'"
            " owns no collection in emit"
        )
    if len(owned) > 1:
        raise ExportError(
            f"membership '{context_label}' is unresolvable: kind '{owner_kind}'"
            f" owns several collections {[t.property for t in owned]};"
            " supply 'property' to disambiguate"
        )
    return owned[0]


def check_member_kind_declared(
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    context_label: str,
) -> None:
    """Refuse a membership edge whose member kind can never be a member.

    Called by every membership FK form after the member field resolves,
    before any SQL is built; reads only the sidecar entry.

    Args:
        membership: The edge's membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The kind the edge needs as member: the fk destination
            dim's source kind, or for the point-in-time form the terminal kind
            of `member_path` (the anchor kind when it is empty).
        context_label: `table.column`, for error messages.

    Raises:
        ExportError: MembershipEdgeResolvable — `member_kind` is not in the
            `references_kinds` of `member__<f>__kind`.
    """
    kind_col = f"member__{member_field}__kind"
    declared = next(
        c.references_kinds for c in membership.columns if c.name == kind_col
    )
    assert declared is not None
    if member_kind not in declared:
        raise ExportError(
            f"membership FK '{context_label}' is unresolvable: kind"
            f" '{member_kind}' is not a declared member kind of"
            f" '{membership.name}.{kind_col}' ({', '.join(declared)})"
        )


def _reference_fields(membership: "TableSpec") -> list[str]:
    """The reference fields of a membership table, in column order.

    A field `<f>` is a `member__<f>__kind` column carrying `references_kinds`
    whose `member__<f>__id` sibling is present.

    Args:
        membership: The membership table entry.

    Returns:
        The field names `<f>`.
    """
    names = {c.name for c in membership.columns}
    fields: list[str] = []
    for col in membership.columns:
        if col.references_kinds is None:
            continue
        if not (col.name.startswith("member__") and col.name.endswith("__kind")):
            continue
        field = col.name[len("member__") : -len("__kind")]
        if f"member__{field}__id" in names:
            fields.append(field)
    return fields


def _find_member_field(
    membership: "TableSpec",
    member_field_hint: str | None,
    context_label: str,
) -> str:
    """Resolve the member_field (the reference field) on the membership table.

    When member_field_hint is given, verify it is a reference field; otherwise
    take the table's sole reference field (`_reference_fields`).

    Args:
        membership: The located membership table entry.
        member_field_hint: The FK's member_field, or None when to be inferred.
        context_label: `table.column`, for error messages.

    Returns:
        The member field name (the <f> in member__<f>__id).

    Raises:
        ExportError: MembershipEdgeResolvable — field absent or ambiguous.
    """
    ref_fields = _reference_fields(membership)

    if member_field_hint is not None:
        if member_field_hint not in ref_fields:
            raise ExportError(
                f"membership FK '{context_label}' is unresolvable:"
                f" member_field '{member_field_hint}' not found on"
                f" '{membership.name}'"
            )
        return member_field_hint

    if not ref_fields:
        raise ExportError(
            f"membership FK '{context_label}' is unresolvable:"
            f" no reference field found on '{membership.name}'"
        )
    if len(ref_fields) > 1:
        raise ExportError(
            f"membership FK '{context_label}' is unresolvable:"
            f" multiple reference fields {ref_fields} on '{membership.name}';"
            " supply 'member_field' to disambiguate"
        )
    return ref_fields[0]


def _check_where_columns_exist(
    where: "Mapping[str, str | list[str]]",
    membership: "TableSpec",
    context_label: str,
) -> None:
    """Verify that all where predicate columns are elem__ columns on the table.

    Args:
        where: The FK's where dict (col_name -> value).
        membership: The located membership table entry.
        context_label: `table.column`, for error messages.

    Raises:
        ExportError: MembershipEdgeResolvable — a where column is not an elem__ column.
    """
    col_names = {c.name for c in membership.columns}
    for where_col in where:
        if where_col not in col_names or not where_col.startswith("elem__"):
            raise ExportError(
                f"membership FK '{context_label}' is unresolvable:"
                f" where column '{where_col}' is not an elem__ column"
                f" on '{membership.name}'"
            )


def _resolve_membership_edge(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    owner_kind: str,
    member_kind: str,
    sidecar: "Sidecar",
) -> "tuple[TableSpec, str]":
    """Locate a membership FK's table and field, and check its member kind.

    The shared front half of every membership FK form: `find_membership_table`
    under the form's owner kind, the member field, then
    `check_member_kind_declared` — before any SQL is built.

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        table_decl: The output table declaration (for error messages).
        owner_kind: The form's owner kind.
        member_kind: The kind the edge needs as member.
        sidecar: The open emit's sidecar.

    Returns:
        (membership table entry, member field).

    Raises:
        ExportError: MembershipEdgeResolvable.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    context_label = f"{table_decl.name}.{col_decl.name}"
    membership = find_membership_table(sidecar, owner_kind, fk.property, context_label)
    member_field = _find_member_field(membership, fk.member_field, context_label)
    check_member_kind_declared(membership, member_field, member_kind, context_label)
    return membership, member_field


def build_membership_fk_expr_on_records(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> tuple[str, list[str]]:
    """Build SELECT expr + JOIN clauses for a via:membership FK (records/history grain).

    Composes the membership-edge derivation: resolves membership table and
    member_field, calls build_membership_edge_sql to produce a subquery
    resolving to the member's record_id, and LEFT JOINs it on record_id. The
    resolved record_id is then projected through `_dispatch_fk_surface`.

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind.
        target_kind: The dim's source kind.
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        (select_expr, join_clauses).

    Raises:
        ExportError: MembershipEdgeResolvable.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    where = fk.where or {}

    membership, member_field = _resolve_membership_edge(
        col_decl, table_decl, anchor_kind, target_kind, sidecar
    )
    _check_where_columns_exist(where, membership, f"{table_decl.name}.{col_decl.name}")

    fork_path = get_fork_path_from_sidecar(sidecar)

    deriv_sql = build_membership_edge_sql(
        fork_path=fork_path,
        membership=membership,
        member_field=member_field,
        member_kind=target_kind,
        where_predicate=dict(where),
    )
    mem_alias = f"_fk_{col_decl.name}_mem"

    join_clauses = [
        f'LEFT JOIN ({deriv_sql}) AS "{mem_alias}"'
        f' ON "{mem_alias}"."record_id" = "_grain"."record_id"'
    ]
    select_expr, extra_join = _dispatch_fk_surface(
        f'"{mem_alias}"."resolved"',
        sidecar,
        fork_path,
        resolved_surface,
        target_kind,
        f"_fk_{col_decl.name}_ident",
        col_decl.name,
    )
    if extra_join is not None:
        join_clauses.append(extra_join)
    return select_expr, join_clauses


def build_membership_fk_expr_on_membership(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> tuple[str, list[str]]:
    """Build SELECT expr for a via:membership FK when the grain IS a membership grain.

    The binding is already the grain — member__<member_field>__id, filtered
    by target_kind (a row whose member kind mismatches resolves to NULL), is
    the resolved record_id; projected through `_dispatch_fk_surface`.

    `fk.where` never reaches this builder: there is no separate membership
    relation left to narrow here, so `TableDecl.membership_grain_fk_where_refused`
    rejects the combination at parse time (row narrowing on this grain is
    `source.where`'s job).

    Args:
        col_decl: The FK column declaration (fk.via == 'membership').
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind (the membership owner kind).
        target_kind: The dim's source kind.
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        (select_expr, join_clauses) — [] under a `record_id` resolution (the
        grain already carries the value); the identity-relation join
        otherwise.

    Raises:
        ExportError: MembershipEdgeResolvable.
    """
    _membership, member_field = _resolve_membership_edge(
        col_decl, table_decl, anchor_kind, target_kind, sidecar
    )

    id_col = f"member__{member_field}__id"
    kind_col = f"member__{member_field}__kind"
    fork_path = get_fork_path_from_sidecar(sidecar)

    record_id_expr = (
        f'CASE WHEN "_grain"."{kind_col}" = \'{target_kind}\''
        f' THEN "_grain"."{id_col}" ELSE NULL END'
    )
    select_expr, extra_join = _dispatch_fk_surface(
        record_id_expr,
        sidecar,
        fork_path,
        resolved_surface,
        target_kind,
        f"_fk_{col_decl.name}_ident",
        col_decl.name,
    )
    return select_expr, [extra_join] if extra_join is not None else []


# ---------------------------------------------------------------------------
# Point-in-time membership FK SQL builder
# ---------------------------------------------------------------------------


def build_point_in_time_membership_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> tuple[str, list[str]]:
    """Build SELECT expr + JOIN clauses for a point-in-time via:membership FK.

    The grain is neither the owner nor the member.  `fk.as_of` names the
    grain column carrying firing time T; `fk.member_path` is the ordered
    reference chain from the grain kind to the MEMBER identity.

    The OWNER is the dim's source kind (`target_kind`): the membership table
    is located under it, and the terminal kind of `member_path` (the anchor
    kind when it is empty) must be a declared member kind.

    The correlated scalar subquery is DETERMINISTIC (ORDER BY joined_sim_time
    DESC, record_id ASC LIMIT 1) — guarantees ≤1 result per grain row, no
    fan-out. Under a non-`record_id` resolved surface, the subquery JOINs the
    target kind's identity relation to project the elected surface.

    Args:
        col_decl: The FK column declaration (fk.via=='membership', fk.as_of set).
        table_decl: The output table declaration (for error messages).
        anchor_kind: The anchor grain's record kind.
        target_kind: The dim's source kind (the OWNER kind in the membership).
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface.

    Returns:
        (select_expr, join_clauses) where join_clauses are the member-path
        LEFT JOINs and select_expr is the deterministic correlated subquery.

    Raises:
        ExportError: Any structural assumption fails (missing column, table,
            member_path unresolvable, etc.).
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    assert fk.as_of is not None
    assert fk.member_path is not None

    as_of = fk.as_of
    context_label = f"{table_decl.name}.{col_decl.name}"

    # --- Validate as_of column exists on the grain surface ---
    grain_table = f"records__{anchor_kind}"
    try:
        grain_cols = sidecar.columns(grain_table)
    except Exception:
        raise ExportError(
            f"point-in-time FK '{context_label}':"
            f" kind '{anchor_kind}' has no records table"
        )
    grain_col_names = {c.name for c in grain_cols}
    if as_of not in grain_col_names:
        raise ExportError(
            f"point-in-time FK '{context_label}':"
            f" as_of column '{as_of}' not found on '{grain_table}'"
        )

    # --- Resolve member_path to get member identity expr P ---
    hops = _path_hint_to_cols(fk.member_path, anchor_kind, sidecar, context_label)

    join_clauses: list[str] = []
    prev_alias = "_grain"
    member_kind = anchor_kind
    for i, hop_col in enumerate(hops):
        hop_kind = hop_col.references
        assert hop_kind is not None
        hop_table = f"records__{hop_kind}"
        hop_alias = f"_fk_{col_decl.name}_mp_{i}"
        join_clauses.append(
            f'LEFT JOIN "{hop_table}" AS "{hop_alias}"'
            f' ON "{hop_alias}"."record_id" = "{prev_alias}"."{hop_col.name}"'
        )
        prev_alias = hop_alias
        member_kind = hop_kind

    # The terminal alias's record_id is the member identity expr P
    # member_kind is the kind of the terminal hop (the MEMBER kind)
    member_id_expr = f'"{prev_alias}"."record_id"'

    # --- Resolve membership table (owner = target_kind) and member_field ---
    membership, member_field = _resolve_membership_edge(
        col_decl, table_decl, target_kind, member_kind, sidecar
    )
    mem_table_name = membership.name

    mf_id_col = f"member__{member_field}__id"
    mf_kind_col = f"member__{member_field}__kind"

    # --- Render where predicate against the membership table's elem__ columns ---
    # Consistent with the on_records / membership-grain paths: a `where` narrows
    # the membership interval by elem__ column values. Silently dropping it would
    # let a misconfigured FK resolve unfiltered (Principle #7).
    where = fk.where or {}
    extra_where = ""
    if where:
        _check_where_columns_exist(where, membership, context_label)
        mem_col_types = {c.name: c.type for c in membership.columns}
        for where_col, value in where.items():
            condition = render_predicate_condition(
                where_col, value, mem_col_types[where_col], "h"
            )
            extra_where += f"   AND {condition}\n"

    # INT64 max sentinel for open-interval containment
    _INT64_MAX = 9223372036854775807

    # Determine what to project and whether we need an identity-relation join
    if resolved_surface != "record_id":
        fork_path = get_fork_path_from_sidecar(sidecar)
        relation_sql = dim_identity_relation_at_end_sql(
            sidecar, fork_path, target_kind, resolved_surface
        )
        rec_join = f'JOIN ({relation_sql}) AS r ON r."record_id" = h."record_id"'
        proj = f'r."{resolved_surface}"'
        inner = (
            f'SELECT {proj} FROM "{mem_table_name}" h\n'
            f"   {rec_join}\n"
            f' WHERE h."{mf_id_col}" = {member_id_expr}\n'
            f"   AND h.\"{mf_kind_col}\" = '{member_kind}'\n"
            f"{extra_where}"
            f'   AND h."joined_sim_time" <= "_grain"."{as_of}"\n'
            f'   AND "_grain"."{as_of}" < COALESCE(h."left_sim_time", {_INT64_MAX})\n'
            f' ORDER BY h."joined_sim_time" DESC, h."record_id" ASC LIMIT 1'
        )
    else:
        proj = 'h."record_id"'
        inner = (
            f'SELECT {proj} FROM "{mem_table_name}" h\n'
            f' WHERE h."{mf_id_col}" = {member_id_expr}\n'
            f"   AND h.\"{mf_kind_col}\" = '{member_kind}'\n"
            f"{extra_where}"
            f'   AND h."joined_sim_time" <= "_grain"."{as_of}"\n'
            f'   AND "_grain"."{as_of}" < COALESCE(h."left_sim_time", {_INT64_MAX})\n'
            f' ORDER BY h."joined_sim_time" DESC, h."record_id" ASC LIMIT 1'
        )

    select_expr = f'({inner}) AS "{col_decl.name}"'
    return select_expr, join_clauses


# ---------------------------------------------------------------------------
# Unified FK expression builder (dispatches on grain + via)
# ---------------------------------------------------------------------------


def build_fk_expr(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_grain: str,
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
    resolved_surface: "KeySurface",
) -> tuple[str, list[str]]:
    """Build the SELECT expression + JOIN clauses for an fk column.

    Dispatches on fk.via and grain type. Returns a (select_expr, join_clauses)
    pair; caller integrates them into the grain SQL. `resolved_surface` is
    resolved once by the caller (`resolve_fk_surface`) — this function never
    touches `Election`; the presentation-claim check on the resolved surface
    runs earlier (`check_surface_declared`, in `validate_table`).

    Args:
        col_decl: The FK column declaration (exactly one fk set).
        table_decl: The output table declaration (for error messages).
        source_grain: The table's grain type ('records', 'history_point',
            'history_interval', or 'membership').
        anchor_kind: The record kind of the grain's anchor row.
        target_kind: The dim's source kind (from the target TableDecl).
        sidecar: The open emit's sidecar.
        resolved_surface: The FK's one resolved surface (inherited or the
            explicit `target_key`).

    Returns:
        (select_expr, join_clauses).

    Raises:
        ExportError: Any FK validation or pathfind failure.
    """
    assert col_decl.fk is not None
    via = col_decl.fk.via

    if via == "reference":
        return build_reference_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind=anchor_kind,
            anchor_alias="_grain",
            target_kind=target_kind,
            sidecar=sidecar,
            source_grain=source_grain,
            resolved_surface=resolved_surface,
        )

    # via == "membership"
    if col_decl.fk.as_of is not None:
        return build_point_in_time_membership_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind=anchor_kind,
            target_kind=target_kind,
            sidecar=sidecar,
            resolved_surface=resolved_surface,
        )
    if source_grain == "membership":
        return build_membership_fk_expr_on_membership(
            col_decl=col_decl,
            table_decl=table_decl,
            anchor_kind=anchor_kind,
            target_kind=target_kind,
            sidecar=sidecar,
            resolved_surface=resolved_surface,
        )
    return build_membership_fk_expr_on_records(
        col_decl=col_decl,
        table_decl=table_decl,
        anchor_kind=anchor_kind,
        target_kind=target_kind,
        sidecar=sidecar,
        resolved_surface=resolved_surface,
    )


# ---------------------------------------------------------------------------
# SliceOnlyColumnRefused over fk-traversed hops
# ---------------------------------------------------------------------------


def _resolve_reference_hops_for_slice_check(
    path_hint: "list[str] | None",
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
    context_label: str,
) -> "list[ColumnSpec]":
    """Re-resolve a via:reference hop chain for the slice-only check.

    Mirrors build_reference_fk_expr's resolution (path hint or unique
    pathfind). Called only after build_fk_expr has already resolved and
    built the same fk column's SQL successfully, so resolution here is
    assumed to succeed too — no error branches.

    Args:
        path_hint: The fk's author-hinted path, or None for pathfind.
        anchor_kind: The anchor grain's record kind.
        target_kind: The dim's source kind.
        sidecar: The open emit's sidecar.
        context_label: Human-readable label for _path_hint_to_cols.

    Returns:
        The resolved hop chain.
    """
    if path_hint is not None:
        return _path_hint_to_cols(path_hint, anchor_kind, sidecar, context_label)
    ref_map = _collect_reference_columns(sidecar)
    paths = _find_all_reference_paths(anchor_kind, target_kind, ref_map)
    return paths[0]


def _check_hop_chain_slice_only(
    hops: "list[ColumnSpec]",
    start_kind: str,
    table_decl: "TableDecl",
    col_decl: "ColumnDecl",
    sidecar: "Sidecar",
) -> None:
    """Refuse SliceOnlyColumnRefused over a traversed reference-hop chain.

    Each hop column lives on the current kind's records table; the kind
    advances to the hop's target kind via ColumnSpec.references.

    Args:
        hops: The resolved hop chain (each a ColumnSpec on its owning kind's
            records table).
        start_kind: The kind owning the first hop column.
        table_decl: The output table declaration (for error messages).
        col_decl: The fk column declaration (for error messages).
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A traversed hop is slice_only.
        TemporalClassUnavailableError: Propagated.
    """
    current_kind = start_kind
    for hop_col in hops:
        if is_slice_only(sidecar, current_kind, hop_col.name):
            raise ExportError(
                slice_only_refusal_message(
                    table_decl.name,
                    col_decl.name,
                    "fk hop column",
                    current_kind,
                    hop_col.name,
                )
            )
        hop_kind = hop_col.references
        assert hop_kind is not None
        current_kind = hop_kind


def check_fk_slice_only(
    col_decl: "ColumnDecl",
    table_decl: "TableDecl",
    source_grain: str,
    anchor_kind: str,
    target_kind: str,
    sidecar: "Sidecar",
) -> None:
    """Enforce SliceOnlyColumnRefused over an fk column's traversed hops.

    via: reference — the resolved hop chain (path hint or unique pathfind,
    the same helpers build_reference_fk_expr uses), each hop's kind advanced
    via ColumnSpec.references. via: membership with as_of — the member_path
    hop chain plus the as_of column on records__<anchor_kind>. Plain
    membership fk consults no classed column (member/element columns are
    classless): no-op. Called from validate_table immediately after
    build_fk_expr, so path-resolution failures keep their existing messages.

    Args:
        col_decl: The FK column declaration.
        table_decl: The output table declaration (for error messages).
        source_grain: The table's grain type.
        anchor_kind: The record kind of the grain's anchor row.
        target_kind: The dim's source kind.
        sidecar: The open emit's sidecar.

    Raises:
        ExportError: A traversed hop or the as_of column is slice_only.
        TemporalClassUnavailableError: Propagated.
    """
    assert col_decl.fk is not None
    fk = col_decl.fk
    context_label = f"{table_decl.name}.{col_decl.name}"

    if fk.via == "reference":
        hops = _resolve_reference_hops_for_slice_check(
            fk.path, anchor_kind, target_kind, sidecar, context_label
        )
        _check_hop_chain_slice_only(hops, anchor_kind, table_decl, col_decl, sidecar)
        return

    # via == "membership"
    if fk.as_of is None:
        return

    assert fk.member_path is not None
    hops = _path_hint_to_cols(fk.member_path, anchor_kind, sidecar, context_label)
    _check_hop_chain_slice_only(hops, anchor_kind, table_decl, col_decl, sidecar)

    if is_slice_only(sidecar, anchor_kind, fk.as_of):
        raise ExportError(
            slice_only_refusal_message(
                table_decl.name, col_decl.name, "as_of column", anchor_kind, fk.as_of
            )
        )
