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
search that must find exactly one path. `resolve_value_path` resolves the chain
of a history value's edge, whose first hop is the history property's own and
whose search starts at the kind that hop lands on.

  - build_reference_path_sql — fan-out-free: one resolved value per anchor
    records row (keyed by the row ordinal) or per anchor record_id; every hop
    target is read one row per record_id, the least of disagreeing copies; a
    record_id terminal also carries its `ref_index__` cell and whether its
    target exists (`build_record_ids_sql`).
  - build_membership_edge_sql — one row per (owner, member), carrying the
    member's first join_index; an owner's several members are the author's
    to narrow via the where predicate.

Layer-direction invariant: imports only the reader, the row-ordinal relation
(derivations.row_state_events), the membership row key
(derivations.membership_events), fabulexa_forge.errors, fabulexa_forge._sql,
and stdlib. Never imports exporters.*, nor config at runtime (its
`PredicateValue` is TYPE_CHECKING only); a hint's object entry is typed by
shape (`HopHint`).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, Mapping, Protocol

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.sidecar import ColumnSpec, Sidecar, TableSpec

from fabulexa_forge._sql import render_predicate_condition, sql_literal
from fabulexa_forge.derivations.membership_events import JOIN_INDEX_COLUMN
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    build_records_row_ordinal_sql,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.errors import TableNotFoundError
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    ref_index_sibling,
)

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


def _value_hop(
    kind: str,
    column_name: str,
    to_kind: str,
    sidecar: "Sidecar",
    context_label: str,
) -> ReferenceHop:
    """The hop of a history property given no path hint: a fixed reference's to
    its `references` kind, an any-kind one's to `to_kind`.

    Raises:
        ExportError: `column_name` is not a reference column on `kind`, or an
            any-kind one whose `references_kinds` lack `to_kind`.
    """
    column = _reference_column(sidecar, kind, column_name, context_label)
    if column.references is not None:
        return ReferenceHop(kind, column, column.references, None)
    declared = column.references_kinds or ()
    if to_kind not in declared:
        raise _unresolvable(
            context_label,
            f"destination kind '{to_kind}' is not in '{column_name}'"
            f" references_kinds {list(declared)}; supply `path`, starting with"
            f" {{column: {column_name}, kind: <kind>}}, to reach it through one"
            " of them",
        )
    return ReferenceHop(kind, column, to_kind, column.references_kind_column)


def resolve_value_path(
    kind: str,
    property_name: str,
    to_kind: str,
    path_hint: "Sequence[str | HopHint] | None",
    sidecar: "Sidecar",
    context_label: str,
) -> tuple[ReferenceHop, ...]:
    """The hop chain of a history value's edge: the property's own hop, then
    the reference hops from the kind it lands on to `to_kind`.

    The first hop is `prop__<property_name>`'s; its reference is read from the
    history value, every later hop from records cells. Without a hint a fixed
    reference lands on its `references` kind and the rest is
    `resolve_reference_path` from there (so a reference to the grain's own
    kind is one hop, never the record itself); an any-kind reference lands on
    `to_kind`, which must be in its `references_kinds`. With a hint,
    `resolve_path_hint` resolves the whole chain from `kind`, and its first
    entry must be the property's column.

    Args:
        kind: The history grain's record kind.
        property_name: The grain's property; a reference of `kind` (the
            caller has checked it).
        to_kind: The destination dim's source kind.
        path_hint: The fk's `path`, or None.
        sidecar: The open emit's sidecar.
        context_label: `table.column`, for error messages.

    Returns:
        The hops, never empty; the first is the property's.

    Raises:
        ExportError: ReferencePathResolvable, in its one message form: no
            path or several from the landing kind; an any-kind property
            without a hint whose `references_kinds` lack `to_kind` (the
            reason says to supply `path`); a hint that is empty or starts at
            another column (the reason names the grain's property); any
            `resolve_path_hint` refusal.
    """
    column_name = f"{PROP_PREFIX}{property_name}"
    if path_hint is None:
        first = _value_hop(kind, column_name, to_kind, sidecar, context_label)
        rest = resolve_reference_path(
            first.target_kind, to_kind, None, sidecar, context_label
        )
        return (first, *rest)
    if not path_hint:
        raise _unresolvable(
            context_label,
            "`path` is empty; under via: value it starts with the grain's"
            f" property, '{column_name}'",
        )
    start = path_hint[0] if isinstance(path_hint[0], str) else path_hint[0].column
    if start != column_name:
        raise _unresolvable(
            context_label,
            f"`path` starts at '{start}'; under via: value it starts with the"
            f" grain's property, '{column_name}'",
        )
    return resolve_path_hint(path_hint, kind, to_kind, sidecar, context_label)


# ---------------------------------------------------------------------------
# Reference-path SQL builder
# ---------------------------------------------------------------------------


def _least_copy_sql(fork_path: str, kind: str, columns: "Sequence[str]") -> str:
    """`kind`'s records read one row per record_id, projecting `columns`.

    Where a record_id's copies disagree on `columns`, the copy least by them
    is read, each in VARCHAR order, NULLS LAST, so a NULL is read only when
    every copy holds NULL (the as-of tie rule); copies that tie on them
    project identically. With no columns, the distinct record_ids.

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        columns: The columns the reader of this relation consumes, in the
            order the least rule compares them.

    Returns:
        A SELECT of (record_id, *columns). No ORDER BY.
    """
    table = f"{RECORDS_TABLE_PREFIX}{kind}"
    where = f'WHERE "fork_path" = {sql_literal(fork_path)}'
    if not columns:
        return f'SELECT DISTINCT "record_id" FROM "{table}" {where}'
    projected = ", ".join(f'"{col}"' for col in columns)
    least = ", ".join(f'CAST("{col}" AS VARCHAR) ASC NULLS LAST' for col in columns)
    return (
        f'SELECT "record_id", {projected} FROM "{table}" {where}'
        f' QUALIFY row_number() OVER (PARTITION BY "record_id" ORDER BY {least}) = 1'
    )


def build_record_ids_sql(fork_path: str, kind: str) -> str:
    """The distinct record_ids `kind`'s records table holds on the branch.

    Reads `records__<kind>` by its unqualified name, so under a truncation
    shadow it is the kind's records at the shadow's end: the relation a
    caller tests "is the id a record of the kind" against.

    Args:
        fork_path: The sole branch.
        kind: The records kind.

    Returns:
        A SELECT of (record_id). No ORDER BY.
    """
    return _least_copy_sql(fork_path, kind, ())


def _hop_cells(hop: ReferenceHop) -> list[str]:
    """The cells a hop reads off the row that holds its reference column: the
    any-kind kind cell, then the id cell."""
    if hop.kind_column is None:
        return [hop.column.name]
    return [hop.kind_column, hop.column.name]


def _kind_condition(hop: ReferenceHop, alias: str) -> str | None:
    """Whether `alias`'s row names the hop's target kind: None for a fixed
    reference (always); for an any-kind one, its kind cell equals the target
    kind."""
    if hop.kind_column is None:
        return None
    return f'"{alias}"."{hop.kind_column}" = {sql_literal(hop.target_kind)}'


def build_reference_path_sql(
    sidecar: "Sidecar",
    fork_path: str,
    anchor_kind: str,
    hops: "Sequence[ReferenceHop]",
    terminal_projection: str,
    *,
    per_anchor_row: bool,
) -> str:
    """The reference-path relation: one row per anchor records row, or per record_id.

    Every hop's target kind is read one row per record_id: the copy whose
    next-hop reference cell (for an any-kind next hop, its kind cell then its
    id cell) or, on the last hop, whose terminal value is least in VARCHAR
    order, NULLS LAST, so a NULL is read only when every copy is NULL. With
    `per_anchor_row` the anchor is `build_records_row_ordinal_sql(sidecar,
    fork_path, anchor_kind, {})`, one row per records row, and each row's
    first hop reads that row's own cells; without it the anchor is read one
    row per record_id by the same least rule. A `record_id` terminal is the
    id the last reference column names on the row that holds it, whether or
    not a target row exists (NULL when an any-kind cell names another kind,
    or a hop before the last finds no row); the last hop's target is then not
    read. Beside it, `resolved_index` is the `ref_index__` cell beside the
    last reference column on the same row (the anchor row for a one-hop
    path, each copy its own under `per_anchor_row`; the least over a hop
    target's disagreeing copies otherwise), NULL with `resolved`; and
    `resolved_exists` whether the last hop's target kind holds a row for
    `resolved` (FALSE when `resolved` is NULL), read from the kind's records
    by unqualified name, so under a truncation shadow at the shadow's end. A
    zero-hop path projects the anchor row's own terminal (per row, or least
    per record_id). On a bundle with no repeated record_id the relation
    equals one row per anchor record, each hop a LEFT JOIN on record_id.

    Args:
        sidecar: The open emit's sidecar (the anchor's content columns).
        fork_path: The sole branch.
        anchor_kind: The kind the chain starts from.
        hops: The resolved hops; empty for the zero-hop case.
        terminal_projection: 'record_id' (fk) or 'prop__<property>' (lookup).
        per_anchor_row: True on a records grain over `anchor_kind` (the caller
            joins on `(record_id, row_ordinal)`); False elsewhere (on
            `record_id`).

    Returns:
        A SELECT of (record_id[, row_ordinal], resolved[, resolved_index,
        resolved_exists]); `row_ordinal` only under `per_anchor_row`, the
        last two only for a 'record_id' terminal with at least one hop. No
        ORDER BY: a join relation, consumed through a LEFT JOIN, never read
        ordered.

    Raises:
        ExportError: `terminal_projection` is neither 'record_id' nor
            'prop__<p>'.
    """
    by_record_id = terminal_projection == "record_id"
    if not by_record_id and not terminal_projection.startswith(PROP_PREFIX):
        raise ExportError(
            f"terminal_projection must be 'record_id' or 'prop__<property>';"
            f" got '{terminal_projection}'"
        )

    # The hops whose target row is read: a record_id terminal is the last
    # reference cell itself, so the last hop's target is not joined.
    joined = hops[:-1] if by_record_id else hops
    # The cells each read row supplies: the next hop's, or the terminal; the
    # row holding a record_id terminal's reference also supplies its index.
    reads = [_hop_cells(hop) for hop in hops]
    reads.append([] if by_record_id else [terminal_projection])
    last_index = ref_index_sibling(hops[-1].column.name) if hops else None
    if by_record_id and last_index is not None:
        reads[-2].append(last_index)

    anchor = "_rp_anchor"
    if per_anchor_row:
        anchor_sql = build_records_row_ordinal_sql(sidecar, fork_path, anchor_kind, {})
        keys = f'"{anchor}"."record_id", "{anchor}"."{ROW_ORDINAL_COLUMN}"'
    else:
        anchor_sql = _least_copy_sql(fork_path, anchor_kind, reads[0])
        keys = f'"{anchor}"."record_id"'

    join_parts: list[str] = []
    prev_alias = anchor
    for i, hop in enumerate(joined):
        hop_alias = f"_rp_hop_{i}"
        # The kind match folds into the join key (a NULL key joins nothing):
        # a second ON conjunct on the left side alone makes DuckDB plan a
        # nested-loop join instead of a hash join.
        key = f'"{prev_alias}"."{hop.column.name}"'
        kind_condition = _kind_condition(hop, prev_alias)
        if kind_condition is not None:
            key = f"CASE WHEN {kind_condition} THEN {key} END"
        target_sql = _least_copy_sql(fork_path, hop.target_kind, reads[i + 1])
        join_parts.append(
            f'LEFT JOIN ({target_sql}) AS "{hop_alias}"'
            f' ON "{hop_alias}"."record_id" = {key}'
        )
        prev_alias = hop_alias

    if not hops:
        columns = f'"{anchor}"."{terminal_projection}" AS "resolved"'
    elif by_record_id:
        assert last_index is not None
        columns = _record_id_terminal_columns(
            fork_path, hops[-1], prev_alias, last_index, join_parts
        )
    else:
        columns = f'"{prev_alias}"."{terminal_projection}" AS "resolved"'

    joins = "".join(f" {part}" for part in join_parts)
    return f'SELECT {keys}, {columns} FROM ({anchor_sql}) AS "{anchor}"{joins}'


#: The alias of the last hop's target-kind record_ids, `resolved_exists`'s join.
_EXISTS_ALIAS = "_rp_exists"


def _record_id_terminal_columns(
    fork_path: str,
    last_hop: ReferenceHop,
    holder_alias: str,
    index_column: str,
    join_parts: list[str],
) -> str:
    """The `resolved`, `resolved_index`, `resolved_exists` select list of a
    record_id terminal with at least one hop.

    `resolved` and `resolved_index` are the last reference column's id and
    `ref_index__` cells on the row that holds it (`holder_alias`), both NULL
    when an any-kind kind cell names another kind. `resolved_exists` LEFT
    JOINs the last hop's target kind's record_ids (`build_record_ids_sql`,
    appended to `join_parts`) on `resolved`: FALSE for a NULL `resolved`.

    Args:
        fork_path: The sole branch.
        last_hop: The path's last hop.
        holder_alias: The alias of the row holding the last reference column.
        index_column: The last reference column's `ref_index__` sibling.
        join_parts: The path's LEFT JOIN clauses; the existence join is
            appended.

    Returns:
        The three aliased select-list expressions, comma-joined.
    """
    resolved = f'"{holder_alias}"."{last_hop.column.name}"'
    resolved_index = f'"{holder_alias}"."{index_column}"'
    kind_condition = _kind_condition(last_hop, holder_alias)
    if kind_condition is not None:
        resolved = f"CASE WHEN {kind_condition} THEN {resolved} END"
        resolved_index = f"CASE WHEN {kind_condition} THEN {resolved_index} END"
    join_parts.append(
        f"LEFT JOIN ({build_record_ids_sql(fork_path, last_hop.target_kind)})"
        f' AS "{_EXISTS_ALIAS}" ON "{_EXISTS_ALIAS}"."record_id" = {resolved}'
    )
    return (
        f'{resolved} AS "resolved", {resolved_index} AS "resolved_index",'
        f' "{_EXISTS_ALIAS}"."record_id" IS NOT NULL AS "resolved_exists"'
    )


# ---------------------------------------------------------------------------
# Membership-edge SQL builder
# ---------------------------------------------------------------------------


def build_membership_edge_sql(
    fork_path: str,
    membership: "TableSpec",
    member_field: str,
    member_kind: str,
    where_predicate: Mapping[str, PredicateValue],
) -> str:
    """The membership-edge relation: one row per (owner, resolved member).

    The table is the entry `find_membership_table` returned; its name and
    column types are read from it. Narrows by member__<field>__kind =
    member_kind (the interpretive act that keeps this out of the faithful
    membership relation) and `where_predicate`, and projects the owner
    record_id, a join_index, and member__<field>__id as resolved. A repeated
    `join_index` exists only on a corrupted bundle; it first reduces to one
    row, the least member id in VARCHAR order among the copies that pass (a
    later operation can rewrite one copy's member id), so a row copied by
    `duplicate_rows` adds none. Rows naming one member then collapse to one,
    carrying the member's least join_index (its first join) as the edge's
    order: an owner holding one member in several rows (a rejoin) yields one
    row, not one per row. Distinct members still yield one row each, so a
    records grain fanned out by an owner's several members reads them in
    first-join order, and a list-valued predicate can admit more of them
    than a scalar — narrowing is the author's responsibility via
    where_predicate.

    Args:
        fork_path: The sole branch.
        membership: The located membership table entry.
        member_field: The reference field `<f>`.
        member_kind: The member kind to narrow on.
        where_predicate: Element column -> value or list of alternatives; an
            empty mapping applies no narrowing.

    Returns:
        A complete SELECT producing (record_id, join_index, resolved),
        unique on (record_id, resolved). No ORDER BY.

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

    passing = f'FROM "{mem_table}" WHERE {" AND ".join(conditions)}'
    row_key = f'"record_id", "{JOIN_INDEX_COLUMN}"'
    repeated = f"GROUP BY {row_key} HAVING count(*) > 1"
    # Two arms, as the fold spine's: a key that is not repeated passes as
    # scanned; a repeated key's copies collapse to the least member id
    # (arg_min skips a NULL key: NULL only when every passing copy's is). On
    # a conformant emit the second arm reads no row.
    unique_keys = (
        f'SELECT {row_key}, "{id_col}" AS "resolved" {passing}'
        f" AND ({row_key}) NOT IN (SELECT {row_key} {passing} {repeated})"
    )
    repeated_keys = (
        f'SELECT {row_key}, arg_min("{id_col}", CAST("{id_col}" AS VARCHAR))'
        f' AS "resolved" {passing} {repeated}'
    )
    return (
        f'SELECT "record_id", min("{JOIN_INDEX_COLUMN}") AS "{JOIN_INDEX_COLUMN}",'
        f' "resolved" FROM ({unique_keys} UNION ALL {repeated_keys})'
        ' GROUP BY "record_id", "resolved"'
    )
