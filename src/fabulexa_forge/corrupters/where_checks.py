"""The load-time check of an operation's `target.where` and placement values.

`check_where_values` holds every entry against its column's type and declared
domain in each resolved table, through the value check the export modes share
(`predicate_values`), before any row is read; `check_placement_value` holds a
correlated placement's `value` the same way. `written_columns` follows the
columns a config's earlier operations may have written arbitrary values into,
whose values their domain no longer bounds. See
`docs/architecture/corrupters.md` § Validation Rules.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.config.models import DuplicateRows, MutateCells, SchemaDrift
from fabulexa_forge.corrupters.eligibility import (
    conflict_eligible_columns,
    jitter_eligible_columns,
    mutation_eligible_columns,
)
from fabulexa_forge.corrupters.selection import match_column_entries
from fabulexa_forge.errors import (
    CorruptValidationError,
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
)
from fabulexa_forge.predicate_values import (
    DeclaredDomain,
    check_predicate_over_tables,
    declared_domain,
    history_value_domain,
    selected_kinds,
    single_tracked_property,
    tracked_properties,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import (
        Correlated,
        CorruptOperation,
        PredicateValue,
    )
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec


def check_where_values(
    specs: "Sequence[TableSpec]",
    where: "Mapping[str, PredicateValue]",
    sidecar: "Sidecar",
    written: frozenset[tuple[str, str]],
    location: str,
) -> None:
    """Check every `where` entry of one operation at load. Reads no row.

    Args:
        specs: The resolved tables as the config's earlier operations leave
            them.
        where: The operation's entries; each key is a column of at least one
            of `specs`.
        sidecar: The source's sidecar: registries, domains, marks, and
            `history`'s tracked properties.
        written: The (table, current column) pairs an earlier operation of the
            config may have written arbitrary values into, renames followed.
        location: `operations[<i>].target.where`.

    Raises:
        CorruptValidationError: The first failing entry in config order, with
            the shared value check's text: an element that does not cast in
            some table with the key, one outside the domain in every such
            table, or a `not_in` that selects nothing in every such table.
        SidecarStructureError: A key column's declared type is not a type name.
    """
    history_domains = history_where_domains(where, sidecar)
    for key, value in where.items():
        _check_column_value(
            key, value, specs, history_domains, sidecar, written, f"{location}.{key}"
        )


def check_placement_value(
    placement: "Correlated",
    specs: "Sequence[TableSpec]",
    where: "Mapping[str, PredicateValue] | None",
    sidecar: "Sidecar",
    written: frozenset[tuple[str, str]],
    location: str,
) -> None:
    """Check a correlated placement's `value` at load, as a `target.where`
    entry on its column is checked. Reads no row.

    Args:
        placement: The placement; its column is one of at least one of `specs`.
        specs: The resolved tables as the config's earlier operations leave
            them.
        where: The operation's `target.where`: over `history` its `kind` and
            `property` entries give the value's property.
        sidecar: The source's sidecar.
        written: As `check_where_values` takes it.
        location: `operations[<i>].placement.value`.

    Raises:
        CorruptValidationError: The shared value check refuses it, with its
            text.
        SidecarStructureError: The column's declared type is not a type name.
    """
    entries = {**(where or {}), placement.column: placement.value}
    _check_column_value(
        placement.column,
        placement.value,
        specs,
        history_where_domains(entries, sidecar),
        sidecar,
        written,
        location,
    )


def _check_column_value(
    column: str,
    value: "PredicateValue",
    specs: "Sequence[TableSpec]",
    history_domains: "Mapping[str, tuple[str, DeclaredDomain | None]]",
    sidecar: "Sidecar",
    written: frozenset[tuple[str, str]],
    location: str,
) -> None:
    """Check one value against its column in every table that has it.

    Args:
        column: The column's current name.
        value: The config value.
        specs: The resolved tables; those without `column` are passed over.
        history_domains: `history_where_domains`' types and domains, for
            `history`.
        sidecar: The source's sidecar.
        written: As `check_where_values` takes it.
        location: The value's place in the config.

    Raises:
        CorruptValidationError: The shared value check refuses it.
        SidecarStructureError: The column's declared type is not a type name.
    """
    columns: list[tuple[str, str, DeclaredDomain | None]] = []
    for spec in specs:
        sql_type = next((c.type for c in spec.columns if c.name == column), None)
        if sql_type is None:
            continue
        if spec.name == "history" and column in history_domains:
            sql_type, domain = history_domains[column]
        else:
            domain = declared_domain(sidecar, spec, column)
        if domain is not None and _may_hold_any_value(
            spec.name, column, domain, sidecar, written
        ):
            domain = None
        columns.append((spec.name, sql_type, domain))
    try:
        check_predicate_over_tables(value, columns, location)
    except (
        PredicateValueUncastable,
        PredicateValueOutsideDomain,
        PredicateSelectsNothing,
    ) as exc:
        raise CorruptValidationError(str(exc)) from exc


def _may_hold_any_value(
    table: str,
    column: str,
    domain: DeclaredDomain,
    sidecar: "Sidecar",
    written: frozenset[tuple[str, str]],
) -> bool:
    """Whether a column may hold values its declared domain does not admit.

    Args:
        table: The table's name.
        column: The column's current name.
        domain: Its declared domain.
        sidecar: The source's sidecar.
        written: The pairs earlier operations of the config may have written.

    Returns:
        True for a written pair; on a marked source, whose earlier run may have
        written it, also for `history.value` and a column with `min` / `max`.
        A conformant marked source still holds every other closed list (C16).
    """
    if (table, column) in written:
        return True
    unheld = (table, column) == ("history", "value") or domain.values is None
    return unheld and bool(sidecar.forge_corruption)


def written_columns(
    operation: "CorruptOperation",
    specs: "Sequence[TableSpec]",
    sidecar: "Sidecar",
    written: frozenset[tuple[str, str]],
) -> frozenset[tuple[str, str]]:
    """The (table, column) pairs a config may have written arbitrary values
    into, after one more operation.

    Args:
        operation: The operation, already checked.
        specs: Its resolved tables before it.
        sidecar: The source's sidecar (the out_of_domain gate reads it).
        written: The pairs before it.

    Returns:
        `written` plus the columns a `mutate_cells`, or a `duplicate_rows` with
        `jitter` or `mutation`, matches; a `schema_drift` moves a renamed pair
        to its new name and drops a dropped one. Every other operation changes
        nothing.
    """
    if isinstance(operation, SchemaDrift):
        (spec,) = specs
        rename_to = operation.rename_to or {}
        drop = operation.drop or []
        return frozenset(
            (table, rename_to.get(column, column) if table == spec.name else column)
            for table, column in written
            if table != spec.name or column not in drop
        )
    if not isinstance(operation, MutateCells | DuplicateRows):
        return written
    return written | {
        (spec.name, column)
        for spec in specs
        for column in match_column_entries(
            operation.target.columns or [],
            _writable_columns(operation, spec, sidecar),
        )
    }


def _writable_columns(
    operation: MutateCells | DuplicateRows, spec: "TableSpec", sidecar: "Sidecar"
) -> list[str]:
    """The columns of one table the operation may write a new value into, the
    match domain of its `target.columns` at apply time."""
    if isinstance(operation, MutateCells):
        return mutation_eligible_columns(operation.mutation, spec, sidecar)
    if operation.mutation is not None:
        return conflict_eligible_columns(operation.mutation, spec, sidecar)
    if operation.jitter is not None:
        return jitter_eligible_columns(spec)
    return []


def history_where_domains(
    where: "Mapping[str, PredicateValue]", sidecar: "Sidecar"
) -> "Mapping[str, tuple[str, DeclaredDomain | None]]":
    """The type and domain each `history` key of `where` is checked against.

    Args:
        where: The operation's entries.
        sidecar: The source's sidecar.

    Returns:
        For each of `kind`, `property` and `value` that `where` names: (type,
        domain). `kind`: the kinds with a records table. `property`: the
        history-tracked properties of the kinds the `kind` entry selects, or of
        every kind when there is none or it selects no kind (a misspelt `kind`
        is refused on itself, never on a good `property`). `value`: the
        property's declared type and domain when the two entries leave exactly
        one tracked property (`single_tracked_property`), else VARCHAR and None.
    """
    domains: dict[str, tuple[str, DeclaredDomain | None]] = {}
    every_kind = sidecar.record_kinds()
    if "kind" in where:
        domains["kind"] = (
            "VARCHAR",
            DeclaredDomain(every_kind, None, None, "a kind of this bundle"),
        )
    if "property" in where:
        kinds = selected_kinds(where, sidecar) or every_kind
        names = dict.fromkeys(p.name for p in tracked_properties(sidecar, kinds))
        owner = "any kind" if kinds == every_kind else "the selected kinds"
        if len(kinds) == 1:
            owner = kinds[0]
        domains["property"] = (
            "VARCHAR",
            DeclaredDomain(
                tuple(names), None, None, f"a history-tracked property of {owner}"
            ),
        )
    if "value" in where:
        tracked = single_tracked_property(where, sidecar)
        domains["value"] = (
            ("VARCHAR", None)
            if tracked is None
            else (
                tracked.sql_type,
                history_value_domain(sidecar, tracked.kind, tracked.name),
            )
        )
    return domains
