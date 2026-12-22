"""The predicate value check and the declared domains it reads.

`check_predicate_value` is the one value check of every export mode: each
element of a predicate value is cast to its column's type and held against the
column's declared domain (`declared_domain`, `history_value_domain`), read from
the sidecar alone. `check_predicate_over_tables` is its form for a predicate
that reads the same column of several tables, the corrupters' `target.where`.
`single_tracked_property` is the one lookup of the property whose type and
domain a predicate over `history.value` is read in.
See selection-spine.md.

Layer-direction invariant: imports `fabulexa_forge._sql`,
`fabulexa_forge.errors` and the reader's column naming. Never imports
`exporters.*` or `corrupters.*`; both import this module.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import PredicateValue
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

from fabulexa_forge._sql import cast_predicate_element
from fabulexa_forge.errors import (
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
)
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    REF_KIND_PREFIX,
)

#: The contract's records column naming the origin entry that made the row.
ORIGIN_COLUMN = "origin"
#: The `origin` value of every engine-kind row (the contract's fixed origin id).
_ENGINE_ORIGIN = "engine"
#: A membership reference field's per-row kind column is
#: `member__<f>__kind` (the contract's membership column naming).
MEMBER_PREFIX = "member__"
MEMBER_KIND_SUFFIX = "__kind"
#: The element column a roles collection binds to its owner type's
#: lifecycles (C18), and the `engine_written` value marking a roles
#: collection's membership table.
ELEM_LIFECYCLE_COLUMN = "elem__lifecycle"
ROLES_ENGINE_WRITTEN = "roles"
#: The element column naming a binding's role, on a roles collection and on a
#: decision's bindings, and the (record kind, collection) of those bindings
#: (C18).
ELEM_ROLE_NAME_COLUMN = "elem__role_name"
_DECISION_BINDINGS = ("engine__decision", "bindings")
#: How many declared values an outside-domain refusal lists (selection-spine.md).
_LISTED_DOMAIN_VALUES = 40


@dataclass(frozen=True)
class DeclaredDomain:
    """What a column's declaration admits, read from the sidecar alone."""

    values: tuple[str, ...] | None
    """The closed value list in declared order, or None when the column has
    none."""
    minimum: float | None
    """The declared `min`, or None."""
    maximum: float | None
    """The declared `max`, or None."""
    described_as: str
    """How a refusal names it: after "is not" when `values` is set ("a
    declared value of T.p", "an origin id of type T", ...); after "of" in a
    bounds refusal otherwise ("T.p")."""


def predicate_elements(value: PredicateValue) -> tuple[list[str | None], bool]:
    """The elements a predicate value lists (inside its `not_in` when it is
    one), and whether it is a `not_in`."""
    if isinstance(value, str | list):
        complement, positive = False, value
    else:
        complement, positive = True, value.not_in
    return ([positive] if isinstance(positive, str) else positive), complement


def check_predicate_value(
    value: PredicateValue, domain: DeclaredDomain | None, sql_type: str, location: str
) -> None:
    """The one value check of every mode: cast every non-null element (inside
    not_in too), check it against the domain's values and bounds; null is
    never checked.

    Args:
        value: The config value.
        domain: The column's declared domain, or None.
        sql_type: The column's sidecar-declared type.
        location: The config path the refusal names, as the author wrote it.

    Raises:
        PredicateValueUncastable: an element does not cast to `sql_type`.
        PredicateValueOutsideDomain: an element is outside the values or
            bounds; message per selection-spine.md (location, element, what the domain
            is, its first 40 values with the remainder counted, the difflib
            close match at its default cutoff).
        PredicateSelectsNothing: a not_in whose inner value covers every value
            of a closed domain and null.
        SidecarStructureError: `sql_type` is not a type name.
    """
    # One column: no refusal names its table.
    check_predicate_over_tables(value, [("", sql_type, domain)], location)


def check_predicate_over_tables(
    value: PredicateValue,
    columns: Sequence[tuple[str, str, DeclaredDomain | None]],
    location: str,
) -> None:
    """The value check of one predicate that reads the same column of several
    tables.

    An element must cast in every table and be inside the domain of at least
    one: outside a table's domain it selects nothing there.

    Args:
        value: The config value.
        columns: (table name, the column's type there, its domain there or
            None), in resolved-table order; non-empty.
        location: The config path the refusal names.

    Raises:
        PredicateValueUncastable: An element does not cast to the column's
            type in some table; names that table when there is more than one.
        PredicateValueOutsideDomain: An element is outside the domain in every
            table. Where every table's domain is a closed list the message
            lists their union in table order; otherwise it is the first
            table's own refusal.
        PredicateSelectsNothing: A `not_in` covers a closed domain and null in
            every table.
        SidecarStructureError: A type is not a type name.
    """
    elements, complement = predicate_elements(value)
    domains = [domain for _table, _type, domain in columns]
    for element in elements:
        if element is None:
            continue
        refusals: list[str | None] = []
        for table, sql_type, domain in columns:
            try:
                # Whether a type holds an element does not depend on the zone.
                typed_element = cast_predicate_element(element, sql_type, "UTC")
            except ValueError as exc:
                holder = f" in table '{table}'" if len(columns) > 1 else ""
                raise PredicateValueUncastable(
                    f"{location}: '{element}' does not cast to {sql_type}{holder}"
                ) from exc
            refusals.append(
                None
                if domain is None
                else _outside_domain_text(element, typed_element, domain)
            )
        if None in refusals:
            continue
        union = _union_of_closed_domains(domains)
        refusal = refusals[0] if union is None else _unlisted_value_text(element, union)
        raise PredicateValueOutsideDomain(f"{location}:\n  {refusal}")

    if complement and all(_covers_domain(elements, domain) for domain in domains):
        raise PredicateSelectsNothing(
            f"{location}: {{not_in: …}} excludes every declared value and NULL,"
            " so it selects no row"
        )


def _covers_domain(
    elements: Sequence[str | None], domain: DeclaredDomain | None
) -> bool:
    """Whether `elements` list null and every value of a closed domain."""
    return (
        domain is not None
        and domain.values is not None
        and None in elements
        and set(domain.values) <= set(elements)
    )


def _union_of_closed_domains(
    domains: Sequence[DeclaredDomain | None],
) -> DeclaredDomain | None:
    """The one closed list a refusal over several tables names.

    Args:
        domains: The column's domain in each table, table order; non-empty.

    Returns:
        The tables' values in table order, each once, described by the first
        table's domain and the count of the others; None unless every domain
        is a closed list.
    """
    closed = [d for d in domains if d is not None and d.values is not None]
    if len(closed) != len(domains):
        return None
    values = dict.fromkeys(v for domain in closed for v in domain.values or ())
    described_as = closed[0].described_as
    others = len(closed) - 1
    if others:
        tables = "table" if others == 1 else "tables"
        described_as += (
            f", nor a declared value of the column in {others} other {tables}"
        )
    return DeclaredDomain(tuple(values), None, None, described_as)


def _unlisted_value_text(element: str, domain: DeclaredDomain) -> str:
    """The refusal of an element a closed domain does not list, after its
    location.

    Args:
        element: The element as written.
        domain: The closed domain.

    Returns:
        What the element is not, the first 40 declared values with the
        remainder counted, and the close match at difflib's default cutoff.
    """
    values = domain.values or ()
    listed = ", ".join(values[:_LISTED_DOMAIN_VALUES]) if values else "none"
    if len(values) > _LISTED_DOMAIN_VALUES:
        listed += f", and {len(values) - _LISTED_DOMAIN_VALUES} more"
    text = f"'{element}' is not {domain.described_as}.\n  Declared values: {listed}."
    matches = difflib.get_close_matches(element, values, n=1)
    if matches:
        text += f"\n  Did you mean '{matches[0]}'?"
    return text


def _outside_domain_text(
    element: str, typed_element: object, domain: DeclaredDomain
) -> str | None:
    """The refusal of an element outside the domain's values or numeric
    bounds, after its location.

    Args:
        element: The element as written.
        typed_element: Its cast value.
        domain: The column's declared domain.

    Returns:
        The text, or None when the element is inside.
    """
    if domain.values is not None and element not in domain.values:
        return _unlisted_value_text(element, domain)
    if not isinstance(typed_element, int | float | Decimal) or isinstance(
        typed_element, bool
    ):
        return None
    if domain.minimum is not None and typed_element < domain.minimum:
        return (
            f"'{element}' is below the declared minimum"
            f" {_bound_text(domain.minimum)} of {domain.described_as}."
        )
    if domain.maximum is not None and typed_element > domain.maximum:
        return (
            f"'{element}' is above the declared maximum"
            f" {_bound_text(domain.maximum)} of {domain.described_as}."
        )
    return None


def _bound_text(bound: float) -> str:
    """A declared bound as written: `0`, not `0.0`, for an integral bound.

    Args:
        bound: The declared `min` / `max`.

    Returns:
        Its text.
    """
    return str(int(bound)) if float(bound).is_integer() else str(bound)


def declared_domain(
    sidecar: Sidecar, table: TableSpec, column: str
) -> DeclaredDomain | None:
    """The declared domain of one column of a records or membership table:
    `prop__<p>` (enum_domains, numeric min/max), `origin`, `ref_kind__<p>`,
    `member__<f>__kind`, a roles collection's `elem__lifecycle`, a role
    binding's `elem__role_name`. None for a column with no declaration.
    Reads the sidecar only, never rows.

    Args:
        sidecar: The open emit's sidecar.
        table: The located table entry the column belongs to.
        column: The column name.

    Returns:
        The domain, or None.
    """
    kind = table.record_kind
    if kind is None:
        return None
    if table.category == "membership":
        return _membership_column_domain(sidecar, table, kind, column)
    if column == ORIGIN_COLUMN:
        return _origin_domain(sidecar, kind)
    if column.startswith(REF_KIND_PREFIX):
        prop = column.removeprefix(REF_KIND_PREFIX)
        kinds = _column_references_kinds(table, PROP_PREFIX + prop)
        if kinds is None:
            return None
        return DeclaredDomain(kinds, None, None, f"a kind {kind}.{prop} can reference")
    if column.startswith(PROP_PREFIX):
        return _property_domain(sidecar, table, kind, column)
    return None


def history_value_domain(
    sidecar: Sidecar, kind: str, prop: str
) -> DeclaredDomain | None:
    """The domain a history grain's `where: {value}` checks against: the
    property's own records-column declaration (enum_domains, min/max).

    Args:
        sidecar: The open emit's sidecar.
        kind: The history grain's kind.
        prop: The history grain's property.

    Returns:
        The property column's domain, or None.
    """
    table = sidecar.table(f"{RECORDS_TABLE_PREFIX}{kind}")
    return _property_domain(sidecar, table, kind, PROP_PREFIX + prop)


@dataclass(frozen=True)
class TrackedProperty:
    """One property the source's `history` records the changes of."""

    kind: str
    name: str
    """The bare property name, as `history.property` holds it."""
    sql_type: str
    """The declared type of its records column in the source."""


def _admits(value: PredicateValue | None, text: str) -> bool:
    """Whether a `where` entry over a non-NULL text column selects `text`;
    an absent entry (None) selects every text."""
    if value is None:
        return True
    elements, complement = predicate_elements(value)
    return (text in elements) != complement


def selected_kinds(
    where: Mapping[str, PredicateValue], sidecar: Sidecar
) -> tuple[str, ...]:
    """The kinds a `where` over `history` selects by its `kind` entry.

    Args:
        where: The entries over `history`.
        sidecar: The source's sidecar.

    Returns:
        The kinds with a records table the entry selects, sidecar order;
        every one when there is no `kind` entry.
    """
    return tuple(k for k in sidecar.record_kinds() if _admits(where.get("kind"), k))


def tracked_properties(
    sidecar: Sidecar, kinds: Sequence[str]
) -> tuple[TrackedProperty, ...]:
    """The history-tracked properties of some kinds, kinds in the order given,
    each kind's in column order.

    Args:
        sidecar: The source's sidecar.
        kinds: Kinds with a records table.

    Returns:
        One entry per tracked `prop__` column.
    """
    return tuple(
        TrackedProperty(kind, col.name.removeprefix(PROP_PREFIX), col.type)
        for kind in kinds
        for col in sidecar.columns(f"{RECORDS_TABLE_PREFIX}{kind}")
        if col.name.startswith(PROP_PREFIX) and col.history_tracked is True
    )


def named_properties(where: Mapping[str, PredicateValue]) -> frozenset[str]:
    """The properties a `where` over `history` names as the ones to select.

    Args:
        where: The entries over `history`.

    Returns:
        The distinct names its `property` entry lists; empty when there is no
        such entry, or it is a `not_in`.
    """
    if "property" not in where:
        return frozenset()
    elements, complement = predicate_elements(where["property"])
    if complement:
        return frozenset()
    return frozenset(element for element in elements if element is not None)


def single_tracked_property(
    where: Mapping[str, PredicateValue], sidecar: Sidecar
) -> TrackedProperty | None:
    """The one tracked property the `history` rows a `where` selects are of.

    The one lookup a corrupter's `where` and an `elapsed`'s `other_where`
    type `value` by, in the condition and in its load check. For a corrupt
    run the source's declaration holds throughout: a `schema_drift` changes a
    records column, never the `history` text.

    A bundle an earlier corrupt run marked may hold `history` rows of a
    property whose column that run dropped or renamed, so there the columns
    left do not tell that a property no entry names is the only one.

    Args:
        where: The entries over `history`.
        sidecar: The source's sidecar.

    Returns:
        The property, when the `kind` and `property` entries leave exactly one
        tracked (kind, property) pair; None when they leave several or none,
        when `property` names several, and on a marked bundle when it names
        none.
    """
    named = named_properties(where)
    if len(named) > 1 or (not named and sidecar.forge_corruption):
        return None
    selected = [
        tracked
        for tracked in tracked_properties(sidecar, selected_kinds(where, sidecar))
        if _admits(where.get("property"), tracked.name)
    ]
    return selected[0] if len(selected) == 1 else None


def _property_domain(
    sidecar: Sidecar, table: TableSpec, kind: str, column: str
) -> DeclaredDomain | None:
    """A `prop__<p>` column's domain: its `enum_domains` entry, else its
    numeric `min` / `max`, else None.

    Args:
        sidecar: The open emit's sidecar.
        table: The records table.
        kind: Its record kind.
        column: The `prop__<p>` column.

    Returns:
        The domain, or None.
    """
    prop = column.removeprefix(PROP_PREFIX)
    subject = f"{kind}.{prop}"
    values = sidecar.enum_domains().get(kind, {}).get(prop)
    if values is not None:
        return DeclaredDomain(values, None, None, f"a declared value of {subject}")
    spec = next((col for col in table.columns if col.name == column), None)
    if spec is None or (spec.min is None and spec.max is None):
        return None
    return DeclaredDomain(None, spec.min, spec.max, subject)


def _membership_column_domain(
    sidecar: Sidecar, table: TableSpec, kind: str, column: str
) -> DeclaredDomain | None:
    """A membership column's domain: `member__<f>__kind`'s `references_kinds`,
    a roles collection's `elem__lifecycle` (its owner type's lifecycles), a
    role binding's `elem__role_name` (`_role_name_domain`), or None.

    Args:
        sidecar: The open emit's sidecar.
        table: The membership table.
        kind: Its owner kind.
        column: The column name.

    Returns:
        The domain, or None.
    """
    if column.startswith(MEMBER_PREFIX) and column.endswith(MEMBER_KIND_SUFFIX):
        kinds = _column_references_kinds(table, column)
        if kinds is None:
            return None
        field = column.removeprefix(MEMBER_PREFIX).removesuffix(MEMBER_KIND_SUFFIX)
        return DeclaredDomain(
            kinds, None, None, f"a kind {kind}.{table.property}.{field} can reference"
        )
    if column == ELEM_LIFECYCLE_COLUMN and table.engine_written == ROLES_ENGINE_WRITTEN:
        type_entry = sidecar.types().get(kind)
        if type_entry is None:
            return None
        return DeclaredDomain(
            type_entry.lifecycles, None, None, f"a lifecycle of type {kind}"
        )
    if column == ELEM_ROLE_NAME_COLUMN:
        return _role_name_domain(sidecar, table, kind)
    return None


def _role_name_domain(
    sidecar: Sidecar, table: TableSpec, kind: str
) -> DeclaredDomain | None:
    """The role names `elem__role_name` can hold on one membership table.

    On a roles collection: the roles of the owner type's lifecycles in that
    collection. On `engine__decision`'s bindings: the roles of every
    lifecycle. Sorted, each once. None on any other table.

    Args:
        sidecar: The open emit's sidecar.
        table: The membership table.
        kind: Its owner kind.

    Returns:
        The domain, its subject "a role of <type>.<collection>" or "a role of a
        lifecycle"; None when the column has no declared domain.
    """
    lifecycles = sidecar.lifecycles()
    if table.engine_written == ROLES_ENGINE_WRITTEN:
        type_entry = sidecar.types().get(kind)
        if type_entry is None:
            return None
        names = {
            role.name
            for lifecycle in type_entry.lifecycles
            for role in lifecycles[lifecycle].roles.values()
            if role.collection == table.property
        }
        described_as = f"a role of {kind}.{table.property}"
    elif (kind, table.property) == _DECISION_BINDINGS:
        names = {name for lifecycle in lifecycles.values() for name in lifecycle.roles}
        described_as = "a role of a lifecycle"
    else:
        return None
    return DeclaredDomain(tuple(sorted(names)), None, None, described_as)


def _origin_domain(sidecar: Sidecar, kind: str) -> DeclaredDomain | None:
    """The `origin` column's domain: a type's origin ids in position order,
    `("engine",)` for an engine kind, None for a kind in neither registry.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.

    Returns:
        The domain, or None.
    """
    type_entry = sidecar.types().get(kind)
    if type_entry is not None:
        entries = sorted(type_entry.origins.values(), key=lambda o: o.position)
        return DeclaredDomain(
            tuple(o.origin_id for o in entries),
            None,
            None,
            f"an origin id of type {kind}",
        )
    if kind in sidecar.engine_kinds():
        return DeclaredDomain(
            (_ENGINE_ORIGIN,), None, None, f"an origin id of engine kind {kind}"
        )
    return None


def _column_references_kinds(table: TableSpec, column: str) -> tuple[str, ...] | None:
    """A column's declared `references_kinds`, or None when the column is
    absent or declares none.

    Args:
        table: The table entry.
        column: The column carrying the declaration.

    Returns:
        Its `references_kinds`, or None.
    """
    for col in table.columns:
        if col.name == column:
            return col.references_kinds
    return None
