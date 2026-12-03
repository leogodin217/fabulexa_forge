"""Reference-resolution derivations: the reference graph, reference-path and
membership-edge.

The reference graph is built from the sidecar's declared column attributes
alone: one `ReferenceHop` per fixed reference column (`references`) and one per
declared target kind of an any-kind reference column (`references_kinds`, its
per-row kind in `ref_kind__<name>`). `column_target_kinds` answers one
referencing column's declared targets from the same attributes.
`resolve_reference_path` is the one
`ReferencePathResolvable` resolver every caller shares (fk, lookup, the
slice-only hop check, windowing): an author hint validated hop by hop, or a
search that must find exactly one path.

  - build_reference_path_sql — fan-out-free: every hop is keyed on record_id;
    at most one resolved value per anchor record_id.
  - build_membership_edge_sql — not fan-out-free; cardinality is the author's
    responsibility via the where predicate.

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
fabulexa_forge._sql, and stdlib. Never imports exporters.* or config; a hint's
object entry is typed by shape (`HopHint`).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Mapping, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

from fabulexa_forge._sql import render_predicate_condition
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import PROP_PREFIX, RECORDS_TABLE_PREFIX

#: The two fixed columns every reference-path derivation SELECT produces.
REFERENCE_RESOLUTION_COLUMNS: tuple[str, ...] = ("record_id", "resolved")

#: A membership reference field `<f>`'s column pair, `member__<f>__kind` and
#: `member__<f>__id` (contract § Membership-category tables).
_MEMBER_PREFIX = "member__"
_MEMBER_ID_SUFFIX = "__id"
_MEMBER_KIND_SUFFIX = "__kind"


# ---------------------------------------------------------------------------
# Sidecar helpers
# ---------------------------------------------------------------------------


def get_fork_path_from_sidecar(sidecar: "Sidecar") -> str:
    """Extract the sole fork_path from the sidecar's branches list.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        The fork_path string of the sole branch.

    Raises:
        ExportError: The sidecar has no branches or multiple branches.
    """
    branches = sidecar.branches()
    if not branches:
        raise ExportError("sidecar has no branches; expected exactly one (trunk-only)")
    if len(branches) > 1:
        raise ExportError(
            f"sidecar has {len(branches)} branches;"
            " only single-branch emits are supported"
        )
    return branches[0].fork_path


# ---------------------------------------------------------------------------
# The reference graph of (column, kind) hops
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ReferenceHop:
    """One edge of the reference graph: a records column leading to one kind.

    Attributes:
        source_kind: The kind whose records table carries `column`.
        column: The `prop__<name>` reference column's sidecar entry.
        target_kind: The kind the hop lands on.
        kind_column: The row's per-row kind column (`ref_kind__<name>`) for an
            any-kind reference, whose value must equal `target_kind` for the hop
            to resolve; None for a fixed reference.
    """

    source_kind: str
    column: ColumnSpec
    target_kind: str
    kind_column: str | None


class HopHint(Protocol):
    """An object hint entry, typed by shape (`PathHop` satisfies it).

    Derivations never import config, so the hint is typed by shape; the
    config's `PathHop` satisfies it without conversion.
    """

    @property
    def column(self) -> str: ...

    @property
    def kind(self) -> str: ...


def _column_hops(source_kind: str, column: "ColumnSpec") -> tuple[ReferenceHop, ...]:
    """The hops one records column contributes to the reference graph.

    A fixed reference (`references`) gives one hop; an any-kind reference
    (`references_kind_column`) gives one hop per kind in `references_kinds`,
    in that order (none for an empty list); any other column gives none.
    """
    if column.references is not None:
        return (ReferenceHop(source_kind, column, column.references, None),)
    if column.references_kind_column is not None:
        return tuple(
            ReferenceHop(source_kind, column, kind, column.references_kind_column)
            for kind in column.references_kinds or ()
        )
    return ()


def build_reference_graph(sidecar: "Sidecar") -> Mapping[str, tuple[ReferenceHop, ...]]:
    """The emit's reference graph, from declared column attributes alone.

    Over records-category `prop__` columns: one hop per column carrying
    `references`; one hop per kind in the `references_kinds` of a column
    carrying `references_kind_column` (none for an empty list). Never reads
    data.

    Args:
        sidecar: The open emit's sidecar.

    Returns:
        Source kind -> its hops, in sidecar column order and, within one
        any-kind column, in `references_kinds` order. A kind with no reference
        column is absent.
    """
    graph: dict[str, tuple[ReferenceHop, ...]] = {}
    for table in sidecar.tables():
        if table.category != "records" or table.record_kind is None:
            continue
        kind = table.record_kind
        hops = tuple(
            hop
            for col in table.columns
            if col.name.startswith(PROP_PREFIX)
            for hop in _column_hops(kind, col)
        )
        if hops:
            graph[kind] = hops
    return graph


def column_target_kinds(
    sidecar: "Sidecar", table_name: str, column_name: str
) -> tuple[str, ...] | None:
    """The declared targets of a referencing column, from sidecar attributes
    alone: `(references,)` for a fixed reference `prop__`; the
    `references_kinds` list for an any-kind `prop__`; for a membership
    `member__<f>__id`, its `member__<f>__kind` sibling's `references_kinds`.

    Args:
        sidecar: The open emit's sidecar.
        table_name: A records or membership table.
        column_name: A column of it.

    Returns:
        The kinds in declared order (possibly empty), or None when the column
        is not a referencing column.

    Raises:
        TableNotFoundError: The table is not in the sidecar.
    """
    table = sidecar.table(table_name)
    columns = {col.name: col for col in table.columns}
    column = columns.get(column_name)
    if column is None:
        return None
    if table.category == "records" and column_name.startswith(PROP_PREFIX):
        if column.references is not None:
            return (column.references,)
        if column.references_kind_column is not None:
            return column.references_kinds or ()
        return None
    if (
        table.category == "membership"
        and column_name.startswith(_MEMBER_PREFIX)
        and column_name.endswith(_MEMBER_ID_SUFFIX)
    ):
        field = column_name[len(_MEMBER_PREFIX) : -len(_MEMBER_ID_SUFFIX)]
        kind_column = columns.get(f"{_MEMBER_PREFIX}{field}{_MEMBER_KIND_SUFFIX}")
        if kind_column is not None:
            return kind_column.references_kinds or ()
    return None


def find_reference_paths(
    from_kind: str,
    to_kind: str,
    graph: Mapping[str, tuple[ReferenceHop, ...]],
) -> list[tuple[ReferenceHop, ...]]:
    """Every non-cyclic hop sequence from `from_kind` to `to_kind`.

    A kind is visited at most once per path; two paths differ when any hop
    differs in column or in target kind.

    Args:
        from_kind: The anchor kind.
        to_kind: The destination kind.
        graph: The reference graph (`build_reference_graph`).

    Returns:
        `[()]` when the kinds are equal; otherwise every path in breadth-first
        order; empty when none exists.
    """
    if from_kind == to_kind:
        return [()]

    queue: deque[tuple[str, tuple[ReferenceHop, ...], frozenset[str]]] = deque(
        [(from_kind, (), frozenset({from_kind}))]
    )
    found: list[tuple[ReferenceHop, ...]] = []
    while queue:
        current_kind, path, visited = queue.popleft()
        for hop in graph.get(current_kind, ()):
            if hop.target_kind in visited:
                continue
            new_path = (*path, hop)
            if hop.target_kind == to_kind:
                found.append(new_path)
            else:
                queue.append((hop.target_kind, new_path, visited | {hop.target_kind}))
    return found


def _unresolvable(context_label: str, reason: str) -> ExportError:
    """The `ReferencePathResolvable` refusal, in its one message form."""
    return ExportError(f"no reference path for '{context_label}': {reason}")


def _reference_column(
    sidecar: "Sidecar", kind: str, column_name: str, context_label: str
) -> "ColumnSpec":
    """The reference column `column_name` on `kind`'s records table.

    Raises:
        ExportError: `kind` has no records table, or `column_name` is not a
            fixed or any-kind reference column on it.
    """
    try:
        columns = sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}")
    except TableNotFoundError:
        raise _unresolvable(context_label, f"kind '{kind}' has no records table")
    for col in columns:
        if col.name == column_name and (
            col.references is not None or col.references_kind_column is not None
        ):
            return col
    raise _unresolvable(
        context_label,
        f"'{column_name}' is not a reference column on kind '{kind}'",
    )


def _any_kind_target(
    column: "ColumnSpec", kind: str, kind_label: str, context_label: str
) -> str:
    """`kind`, checked against an any-kind column's `references_kinds`.

    Raises:
        ExportError: `kind` is not one of the column's declared targets.
    """
    declared = column.references_kinds or ()
    if kind not in declared:
        raise _unresolvable(
            context_label,
            f"{kind_label} '{kind}' is not in '{column.name}' references_kinds"
            f" {list(declared)}",
        )
    return kind


def _resolve_hint_entry(
    entry: "str | HopHint",
    current_kind: str,
    is_last: bool,
    destination_kind: str | None,
    sidecar: "Sidecar",
    context_label: str,
) -> ReferenceHop:
    """Resolve one hint entry on `current_kind` to its hop.

    Raises:
        ExportError: As `resolve_path_hint`, for this one entry.
    """
    column_name = entry if isinstance(entry, str) else entry.column
    column = _reference_column(sidecar, current_kind, column_name, context_label)

    if not isinstance(entry, str):
        if column.references is not None:
            raise _unresolvable(
                context_label,
                f"'{column_name}' is a fixed reference to '{column.references}';"
                " write it as a bare column name, not {column, kind}",
            )
        target = _any_kind_target(column, entry.kind, "hop kind", context_label)
        return ReferenceHop(current_kind, column, target, column.references_kind_column)

    if column.references is not None:
        return ReferenceHop(current_kind, column, column.references, None)

    if destination_kind is None or not is_last:
        raise _unresolvable(
            context_label,
            f"any-kind reference '{column_name}' given as a bare name does not"
            " determine the hop's kind (only the last entry of an fk or lookup"
            " path takes the destination's kind); use"
            f" {{column: {column_name}, kind: <kind>}}",
        )
    target = _any_kind_target(
        column, destination_kind, "destination kind", context_label
    )
    return ReferenceHop(current_kind, column, target, column.references_kind_column)


def resolve_path_hint(
    path_hint: "Sequence[str | HopHint]",
    from_kind: str,
    destination_kind: str | None,
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """Resolve an author path hint to hops, validating each against the sidecar.

    A string entry naming a fixed reference column hops to its `references`. A
    string entry naming an any-kind column is admitted only as the last entry and
    only when `destination_kind` is given; it hops to `destination_kind`, which
    must be in the column's `references_kinds`. An object entry (`HopHint`) names
    an any-kind column and one of its `references_kinds`.

    Args:
        path_hint: The ordered hint entries.
        from_kind: The anchor kind.
        destination_kind: The kind the path must end on (an fk's destination
            dim's source kind, or a lookup's `to`); None for a `member_path`,
            whose terminal kind the hint alone determines.
        sidecar: The open emit's sidecar.
        context_label: `table.column`, for error messages.

    Returns:
        The hops, in hint order.

    Raises:
        ExportError: An entry is not a reference column on its current kind; an
            object entry names a fixed reference; an object kind, or a final
            string hop's destination, is not in the column's `references_kinds`;
            a string any-kind entry is not last or has no destination; the path
            ends on a kind other than `destination_kind`. Messages take the
            `ReferencePathResolvable` form `no reference path for
            '{context_label}': {reason}`.
    """
    hops: list[ReferenceHop] = []
    current_kind = from_kind
    last = len(path_hint) - 1
    for i, entry in enumerate(path_hint):
        hop = _resolve_hint_entry(
            entry, current_kind, i == last, destination_kind, sidecar, context_label
        )
        hops.append(hop)
        current_kind = hop.target_kind
    if destination_kind is not None and current_kind != destination_kind:
        raise _unresolvable(
            context_label,
            f"the path ends on kind '{current_kind}', not the destination kind"
            f" '{destination_kind}'",
        )
    return tuple(hops)


def _render_path(path: tuple[ReferenceHop, ...]) -> str:
    """One candidate path for a message: each hop as `prop__<x>` (fixed) or
    `prop__<x>→<kind>` (any-kind), comma-joined in brackets."""
    rendered = (
        hop.column.name
        if hop.kind_column is None
        else f"{hop.column.name}→{hop.target_kind}"
        for hop in path
    )
    return "[" + ", ".join(rendered) + "]"


def resolve_reference_path(
    from_kind: str,
    to_kind: str,
    path_hint: "Sequence[str | HopHint] | None",
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """ReferencePathResolvable, once for every caller (fk, lookup, windowing).

    With a hint: `resolve_path_hint(path_hint, from_kind, to_kind, ...)`;
    search is not run. Without: `find_reference_paths` over
    `build_reference_graph(sidecar)`; exactly one path is returned.

    Args:
        from_kind: The anchor kind.
        to_kind: The destination kind.
        path_hint: The author's path hint, or None to search.
        sidecar: The open emit's sidecar.
        context_label: `table.column`, for error messages.

    Returns:
        The one resolved path's hops (empty for equal kinds without a hint).

    Raises:
        ExportError: `no reference path for '{context_label}': {reason}` — no
            path; several paths (the reason names every candidate, each hop as
            `prop__<x>` for a fixed hop or `prop__<x>→<kind>` for an any-kind
            one); or any `resolve_path_hint` refusal.
    """
    if path_hint is not None:
        return resolve_path_hint(path_hint, from_kind, to_kind, sidecar, context_label)
    paths = find_reference_paths(from_kind, to_kind, build_reference_graph(sidecar))
    if not paths:
        raise _unresolvable(
            context_label, f"no path from kind '{from_kind}' to kind '{to_kind}'"
        )
    if len(paths) > 1:
        candidates = "; ".join(_render_path(path) for path in paths)
        raise _unresolvable(
            context_label,
            f"ambiguous, {len(paths)} paths from kind '{from_kind}' to kind '{to_kind}'"
            f" ({candidates}); supply `path` to choose one",
        )
    return paths[0]


# ---------------------------------------------------------------------------
# Reference-path SQL builder
# ---------------------------------------------------------------------------


def build_reference_path_sql(
    fork_path: str,
    anchor_kind: str,
    hops: "Sequence[ReferenceHop]",
    terminal_projection: str,
) -> str:
    """The reference-path relation: one resolved value per anchor record.

    One LEFT JOIN per hop on the target's `record_id` and, for an any-kind
    hop, the previous row's `kind_column` equal to the hop's `target_kind`.
    Fan-out-free; a broken chain resolves NULL; zero hops project off the
    anchor's own row.

    Args:
        fork_path: The sole branch.
        anchor_kind: The kind the chain starts from.
        hops: The resolved hops; empty for the zero-hop case.
        terminal_projection: 'record_id' (fk) or 'prop__<property>' (lookup).

    Returns:
        A complete SELECT producing (record_id, resolved), no ORDER BY — a
        join relation is deterministic as a set and is consumed through a
        LEFT JOIN, never read ordered.

    Raises:
        ExportError: `terminal_projection` is neither 'record_id' nor 'prop__<p>'.
    """
    if terminal_projection != "record_id" and not terminal_projection.startswith(
        PROP_PREFIX
    ):
        raise ExportError(
            f"terminal_projection must be 'record_id' or 'prop__<property>';"
            f" got '{terminal_projection}'"
        )

    anchor_table = f"{RECORDS_TABLE_PREFIX}{anchor_kind}"
    escaped_fp = fork_path.replace("'", "''")

    if not hops:
        return (
            f'SELECT "record_id", "{terminal_projection}" AS "resolved"'
            f' FROM "{anchor_table}"'
            f" WHERE \"fork_path\" = '{escaped_fp}'"
        )

    join_parts: list[str] = []
    prev_alias = "_rp_anchor"
    for i, hop in enumerate(hops):
        hop_alias = f"_rp_hop_{i}"
        condition = f'"{hop_alias}"."record_id" = "{prev_alias}"."{hop.column.name}"'
        if hop.kind_column is not None:
            escaped_kind = hop.target_kind.replace("'", "''")
            condition += f' AND "{prev_alias}"."{hop.kind_column}" = \'{escaped_kind}\''
        join_parts.append(
            f'LEFT JOIN "{RECORDS_TABLE_PREFIX}{hop.target_kind}" AS "{hop_alias}"'
            f" ON {condition}"
        )
        prev_alias = hop_alias

    return (
        f'SELECT "_rp_anchor"."record_id",'
        f' "{prev_alias}"."{terminal_projection}" AS "resolved"'
        f' FROM "{anchor_table}" AS "_rp_anchor"'
        f" {' '.join(join_parts)}"
        f' WHERE "_rp_anchor"."fork_path" = \'{escaped_fp}\''
    )


# ---------------------------------------------------------------------------
# Membership-edge SQL builder
# ---------------------------------------------------------------------------


def build_membership_edge_sql(
    fork_path: str,
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    where_predicate: Mapping[str, str | list[str]],
) -> str:
    """The membership-edge relation over a located membership table.

    The table is the entry `find_membership_table` returned; its name and
    column types are read from it. Narrows by member__<field>__kind =
    member_kind (the interpretive act that keeps this out of the faithful
    membership relation). Projects record_id (owner) and member__<field>__id
    as resolved. Not fan-out-free: an owner matching several member rows
    yields several result rows, and a list-valued predicate can admit more of
    them than a scalar — narrowing is the author's responsibility via
    where_predicate.

    Args:
        fork_path: The sole branch.
        membership: The located membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The member kind to narrow on.
        where_predicate: Element column -> value or list of alternatives; an
            empty mapping applies no narrowing.

    Returns:
        A complete SELECT producing (record_id, resolved).

    Raises:
        ExportError: `member__<f>__id` or a predicate column is absent from the
            entry, or a predicate column's type is not one the typed-literal
            renderer recognizes.
    """
    mem_table = membership.name
    id_col = f"{_MEMBER_PREFIX}{member_field}{_MEMBER_ID_SUFFIX}"
    kind_col = f"{_MEMBER_PREFIX}{member_field}{_MEMBER_KIND_SUFFIX}"

    col_types: dict[str, str] = {c.name: c.type for c in membership.columns}
    if id_col not in col_types:
        raise ExportError(
            f"membership-edge derivation: '{id_col}' not found on '{mem_table}'"
        )

    escaped_fp = fork_path.replace("'", "''")

    conditions: list[str] = [
        f"\"fork_path\" = '{escaped_fp}'",
        f"\"{kind_col}\" = '{member_kind}'",
    ]
    for col_name, value in where_predicate.items():
        if col_name not in col_types:
            raise ExportError(
                f"membership-edge derivation: where_predicate column '{col_name}'"
                f" not found on '{mem_table}'"
            )
        sql_type = col_types[col_name]
        conditions.append(render_predicate_condition(col_name, value, sql_type, None))

    where = " AND ".join(conditions)
    return (
        f'SELECT "record_id", "{id_col}" AS "resolved" FROM "{mem_table}" WHERE {where}'
    )
