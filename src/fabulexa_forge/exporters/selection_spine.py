"""Mode-neutral row-selection spine: the fan-out-free, horizon-free
owner/record parent lookup source's row selection composes, promoted here (the
`exporters/election.py` precedent) so streaming resolves its `where` record
sets and membership owner scoping through the same device rather than growing
a sibling (design doc § The selection-spine device). Also the home of the one
predicate value check every mode shares (`check_predicate_value` over a
column's `declared_domain`, selection-spine.md) and the events-source gate's form rule
(`predicates_disjoint`, selection-spine.md), and of the one `state` check
(`check_state_selection` over `lifecycle_state_domain`, state-selection.md) and the
refusal of a lifecycle's state column as a `where` key
(`refuse_state_column_where_key`, row-predicates.md). `matching_no_row_sql` is the
compiled form of a predicate a marked bundle's absent column empties, in every mode.
On a membership unit a `where` entry reads one of two sides (row-predicates.md): the
owner's records row, through the spine's parent lookup, or the membership row
itself (`elem__<f>`, `member__<f>__kind`, `member__<f>__id`), rendered by
`membership_row_conditions` — the one place source junctions, membership
events sources, membership streams and the membership events folds' row
selection build those conditions.

Layer-direction invariant: imports the reader (`build_records_relation_sql`,
the records-column prefixes, `Sidecar`), `fabulexa_forge._sql`
(`render_predicate_condition`, `cast_predicate_element`) and
`fabulexa_forge.errors`. Never imports `exporters.source.*` or
`exporters.streaming.*` — both modes import this module, never each other
through it.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import PredicateValue, StateSelection
    from fabulexa_forge.reader.sidecar import Sidecar, TableSpec

from fabulexa_forge._sql import cast_predicate_element, render_predicate_condition
from fabulexa_forge.errors import (
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
    StateColumnAsWhereKey,
    StateLifecycleUnknown,
)
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    REF_KIND_PREFIX,
    STATE_SQL_TYPE,
    lifecycle_state_column,
    records_column_role,
    ref_sibling_property,
)
from fabulexa_forge.reader.relations import (
    build_membership_relation_sql,
    build_records_relation_sql,
)

#: The contract's records column naming the origin entry that made the row.
_ORIGIN_COLUMN = "origin"
#: The contract's records columns set once at creation from the origin entry:
#: `where`-addressable and ungated by a temporal class.
CREATION_SET_COLUMNS = frozenset({_ORIGIN_COLUMN, "origin_number"})
#: The `origin` value of every engine-kind row (the contract's fixed origin id).
_ENGINE_ORIGIN = "engine"
#: A membership reference field's per-row kind column is
#: `member__<f>__kind` (the contract's membership column naming).
_MEMBER_PREFIX = "member__"
_MEMBER_KIND_SUFFIX = "__kind"
_MEMBER_ID_SUFFIX = "__id"
#: A membership element column is `elem__<f>`; the membership row key is
#: `(record_id, join_index)` (the contract's membership column naming).
_ELEM_PREFIX = "elem__"
_JOIN_INDEX_COLUMN = "join_index"
#: The element column a roles collection binds to its owner type's
#: lifecycles (C18), and the `engine_written` value marking a roles
#: collection's membership table.
_ELEM_LIFECYCLE_COLUMN = "elem__lifecycle"
_ROLES_ENGINE_WRITTEN = "roles"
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


@dataclass(frozen=True)
class TypedPredicate:
    """A checked predicate value as the disjointness gate reads it: its form
    only."""

    elements: frozenset[object]
    """Typed non-null elements of the positive value (of a not_in's inner
    value), plus None when it lists null."""
    complement: bool
    """True for a `not_in`: the entry admits every value not in `elements`,
    a value outside any declared domain included."""


@dataclass(frozen=True)
class WhereEntry:
    """One resolved `where` entry: gate-passed and plan-time-checked."""

    key: str
    """The key as written (a records column name in source and streaming;
    dimensional's forms are its own)."""
    side: Literal["owner", "membership"]
    """`owner`: a records column of the subject (owner) kind, read through
    the spine's parent lookup; `membership`: a column of the membership row
    itself (`elem__<f>`, `member__<f>__kind`, `member__<f>__id`)."""
    source_column: str
    """On the owner side, any records column of the subject kind the gate
    admits (`prop__<p>`, `origin`, `origin_number`, `ref_kind__<p>`); on the
    membership side, the membership column the key names."""
    sql_type: str
    """The column's sidecar-declared DuckDB type."""
    value: PredicateValue
    """The config value, verbatim — what the rendering authority compiles."""


def is_where_key(key: str) -> bool:
    """Whether a records column may key a `where` entry, by name alone.

    `origin`, `origin_number`, a `ref_kind__<p>` column, or a payload
    `prop__<p>` column (engine-written lifecycle, capacity, booking and
    parent-link `prop__` columns included). Identity (`record_id`,
    `record_index`, `ref_index__<p>`), presentation, lifecycle-mechanism and
    structural columns are not keys. The one rule source and streaming share:
    source's `_gate_where_key` and streaming's `where` resolution both call it
    (streaming.md § Row selection). Moved from `exporters/source/plan.py`
    (`_is_where_key`), unchanged in behaviour.

    Args:
        key: A column name of the subject kind's records table.

    Returns:
        True iff the column may key a `where` entry, before its class gate.
    """
    return (
        key in CREATION_SET_COLUMNS
        or key.startswith(REF_KIND_PREFIX)
        or records_column_role(key) == "payload"
    )


def is_membership_row_key(key: str) -> bool:
    """Whether a membership unit's `where` key reads the membership row
    itself, by name alone (row-predicates.md): `elem__<f>`, `member__<f>__kind` or
    `member__<f>__id`. Every other key reads the owner side; a structural
    membership column (`fork_path`, `record_id`, `join_index`,
    `joined_sim_time`, `left_sim_time`) is not one, so each mode's owner gate
    refuses it with its unresolved-key error.

    Args:
        key: A `where` key as written.

    Returns:
        True iff the key names an element or member column.
    """
    return key.startswith(_ELEM_PREFIX) or (
        key.startswith(_MEMBER_PREFIX)
        and key.endswith((_MEMBER_KIND_SUFFIX, _MEMBER_ID_SUFFIX))
    )


def split_membership_where(
    where: Mapping[str, PredicateValue],
) -> tuple[dict[str, PredicateValue], dict[str, PredicateValue]]:
    """A membership unit's `where` by the side each key reads (row-predicates.md).

    Args:
        where: The unit's `where` mapping.

    Returns:
        (the element / member entries `is_membership_row_key` admits, every
        other entry — the owner side), each in declaration order.
    """
    membership = {k: v for k, v in where.items() if is_membership_row_key(k)}
    owner = {k: v for k, v in where.items() if k not in membership}
    return membership, owner


def resolve_where_entry(
    sidecar: Sidecar,
    table: TableSpec,
    key: str,
    value: PredicateValue,
    side: Literal["owner", "membership"],
    location: str,
) -> WhereEntry:
    """One gate-passed `where` key's entry: its sidecar type, its value
    checked (`check_predicate_value` over `declared_domain` of the located
    table).

    Args:
        sidecar: The open emit's sidecar.
        table: The table the key names a column of: the subject (owner)
            kind's records table on the owner side, the membership table on
            the membership side. The caller's gate has found the key there.
        key: The `where` key as written.
        value: The config value.
        side: Which row the key reads.
        location: The config path a value refusal names.

    Returns:
        The resolved entry.

    Raises:
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: The value fails `check_predicate_value`.
        SidecarStructureError: The column's declared type is not a type name.
    """
    sql_type = next(col.type for col in table.columns if col.name == key)
    check_predicate_value(
        value, declared_domain(sidecar, table, key), sql_type, location
    )
    return WhereEntry(
        key=key,
        side=side,
        source_column=key,
        sql_type=sql_type,
        value=value,
    )


def where_gate_column(key: str) -> str | None:
    """The column whose temporal class gates a `where` key.

    `prop__<p>` gates itself; `ref_kind__<p>` is gated by its sibling
    `prop__<p>` (`reader.records_columns.ref_sibling_property`); `origin` and
    `origin_number` are set once at creation and are ungated.

    Args:
        key: A key `is_where_key` admits.

    Returns:
        The gating column's name, or None for `origin` / `origin_number`.
    """
    if key in CREATION_SET_COLUMNS:
        return None
    return ref_sibling_property(key) or key


def _kind_lifecycles(sidecar: Sidecar, kind: str) -> tuple[str, ...]:
    """The lifecycles a kind runs, registry order: a type's
    `types[kind].lifecycles`; none for an engine kind.

    Args:
        sidecar: The emit's sidecar.
        kind: A declared type or engine kind.

    Returns:
        The lifecycle names, possibly empty.
    """
    type_entry = sidecar.types().get(kind)
    return () if type_entry is None else type_entry.lifecycles


def refuse_state_column_where_key(
    sidecar: Sidecar, kind: str, key: str, location: str
) -> None:
    """Refuse a `where` key naming a lifecycle's state column
    (row-predicates.md): `prop__state__<L>` for a lifecycle L the subject kind runs is
    read only through `state`. Every mode's key gate calls it before its
    creation-constant gate.

    Args:
        sidecar: The emit's sidecar.
        kind: The unit's subject kind (the owner kind on a membership unit).
        key: A `where` key as written.
        location: The key's config path.

    Raises:
        StateColumnAsWhereKey: `key` is a state column of the kind.
    """
    for lifecycle in _kind_lifecycles(sidecar, kind):
        if key == lifecycle_state_column(lifecycle):
            raise StateColumnAsWhereKey(
                f"{location}: select the state of lifecycle '{lifecycle}' with"
                f" `state: {{{lifecycle}: …}}`"
            )


def unknown_lifecycle_message(
    location: str, lifecycle: str, subject: str, lifecycles: "Sequence[str]"
) -> str:
    """The refusal of a lifecycle name its subject does not run: the
    location, the name, the subject's lifecycles in registry order (or "runs
    no lifecycle") and the closest match when one is close (difflib, default
    cutoff). Shared by `StateLifecycleUnknown` and the dimensional
    `JourneyLifecycleUnknown`.

    Args:
        location: The config path the refusal names.
        lifecycle: The name as written.
        subject: How the message names the kind ("type T", "engine kind K").
        lifecycles: The kind's lifecycles, registry order.

    Returns:
        The message.
    """
    message = f"{location}:\n  '{lifecycle}' is not a lifecycle of {subject}"
    if not lifecycles:
        return message + ", which runs no lifecycle."
    message += f".\n  Its lifecycles: {', '.join(lifecycles)}."
    matches = difflib.get_close_matches(lifecycle, lifecycles, n=1)
    if matches:
        message += f"\n  Did you mean '{matches[0]}'?"
    return message


def lifecycle_state_domain(
    sidecar: "Sidecar", kind: str, lifecycle: str, location: str
) -> DeclaredDomain:
    """The states a `state` entry may name, from the lifecycle registry.

    Args:
        sidecar: The emit's sidecar.
        kind: The unit's subject kind.
        lifecycle: The `state` key.
        location: The config path the refusal names.

    Returns:
        The lifecycle's states in declared order, described as "a state of
        lifecycle 'L' (type T)".

    Raises:
        StateLifecycleUnknown: `kind` is an engine kind, or `lifecycle` is not
            in `types[kind].lifecycles`.
    """
    lifecycles = _kind_lifecycles(sidecar, kind)
    if lifecycle not in lifecycles:
        subject = (
            f"engine kind {kind}" if kind in sidecar.engine_kinds() else f"type {kind}"
        )
        raise StateLifecycleUnknown(
            unknown_lifecycle_message(location, lifecycle, subject, lifecycles)
        )
    states = sidecar.lifecycles()[lifecycle].states
    return DeclaredDomain(
        tuple(state.name for state in states),
        None,
        None,
        f"a state of lifecycle '{lifecycle}' (type {kind})",
    )


def check_state_selection(
    sidecar: "Sidecar", kind: str, selection: "StateSelection", location: str
) -> Mapping[str, TypedPredicate]:
    """The one `state` check of every mode.

    Each entry's lifecycle is resolved through lifecycle_state_domain and its
    value checked by check_predicate_value over the states as VARCHAR, so
    elements inside not_in are checked, null is never refused, and a not_in
    covering every state and null is PredicateSelectsNothing.

    Args:
        sidecar: The emit's sidecar.
        kind: The unit's subject kind.
        selection: The unit's `state` mapping.
        location: The unit's config path; an entry's refusal names
            `<location>.state.<lifecycle>`.

    Returns:
        Lifecycle -> the entry's typed form (the events gate's input).

    Raises:
        StateLifecycleUnknown, PredicateValueOutsideDomain,
        PredicateSelectsNothing: as named above.
    """
    typed: dict[str, TypedPredicate] = {}
    for lifecycle, value in selection.items():
        entry_location = f"{location}.state.{lifecycle}"
        domain = lifecycle_state_domain(sidecar, kind, lifecycle, entry_location)
        typed[lifecycle] = check_predicate_value(
            value, domain, STATE_SQL_TYPE, entry_location
        )
    return typed


def build_selection_spine_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    where: "tuple[WhereEntry, ...]",
) -> str | None:
    """The per-row selection spine: a `record_id`-producing SELECT over the
    kind's records spine of the records satisfying the conjunction of the
    owner-side entries (each via `render_predicate_condition` on its
    `source_column` / `sql_type`), or None when `where` has none — a
    membership-side entry is `membership_row_conditions`'. Fan-out-free (`record_id` is
    unique on the spine); evaluates current spine values (doc § Invariants
    #1). One seam for both directions: records-source narrowing, and the
    parent lookup when callers pass the owner kind of a membership unit.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The subject kind (the owner kind for a membership caller).
        where: The unit's resolved predicate entries; empty = none.

    Returns:
        The spine SELECT for an `IN`-semi-join, or None when no restriction
        applies.
    """
    owner = [entry for entry in where if entry.side == "owner"]
    if not owner:
        return None

    relation_sql = build_records_relation_sql(sidecar, fork_path, kind, {})
    conditions = " AND ".join(
        render_predicate_condition(
            entry.source_column, entry.value, entry.sql_type, "_spine"
        )
        for entry in owner
    )
    return f'SELECT "record_id" FROM ({relation_sql}) AS "_spine" WHERE {conditions}'


def membership_row_conditions(
    entries: tuple[WhereEntry, ...], alias: str | None
) -> list[str]:
    """The `side == "membership"` entries rendered through
    `render_predicate_condition` over the membership row, AND-joinable
    beside the owner spine semi-join. Empty when there are none.

    Args:
        entries: A membership unit's resolved entries, both sides.
        alias: The membership row relation's alias (as
            `render_predicate_condition` qualifies with it), or None.

    Returns:
        One condition per membership-side entry, declaration order.
    """
    return [
        render_predicate_condition(
            entry.source_column, entry.value, entry.sql_type, alias
        )
        for entry in entries
        if entry.side == "membership"
    ]


def build_membership_row_selection_sql(
    sidecar: Sidecar,
    fork_path: str,
    owner_kind: str,
    property_name: str,
    entries: tuple[WhereEntry, ...],
) -> str | None:
    """The membership rows a membership events fold keeps: a SELECT of the
    row key `(record_id, join_index)` of every membership row satisfying the
    membership-side entries (`membership_row_conditions`), `record_id` cast to
    VARCHAR as the membership events fold carries it; None when no entry is
    membership-side. A join and its leave share the row key, so the pair is
    kept or dropped together.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        owner_kind: The membership table's owner kind.
        property_name: The owner's membership property.
        entries: The unit's resolved entries, both sides.

    Returns:
        The row-key SELECT for `membership_event_semi_join`, or None.
    """
    conditions = membership_row_conditions(entries, '"_mrow"')
    if not conditions:
        return None
    relation_sql = build_membership_relation_sql(
        sidecar, fork_path, owner_kind, property_name, {}
    )
    return (
        f'SELECT CAST("_mrow"."record_id" AS VARCHAR),'
        f' "_mrow"."{_JOIN_INDEX_COLUMN}" FROM ({relation_sql}) AS "_mrow"'
        f" WHERE {' AND '.join(conditions)}"
    )


def membership_event_semi_join(alias: str, rows_sql: str) -> str:
    """A membership events fold's row-key semi-join against
    `build_membership_row_selection_sql`'s rows: removes events, never
    multiplies them.

    Args:
        alias: The fold relation's quoted alias.
        rows_sql: The row-key SELECT.

    Returns:
        The condition.
    """
    return f'({alias}."record_id", {alias}."{_JOIN_INDEX_COLUMN}") IN ({rows_sql})'


def matching_no_row_sql(relation_sql: str) -> str:
    """`relation_sql` narrowed by a false predicate: its columns, no row.

    The compiled form of a predicate a marked bundle's absent column makes
    match no row; DuckDB folds the false filter, so no table is scanned.

    Args:
        relation_sql: A complete SELECT.

    Returns:
        A SELECT of every column of `relation_sql` that yields no row.
    """
    return f'SELECT * FROM ({relation_sql}) AS "_matches_no_row" WHERE FALSE'


def predicates_disjoint(a: TypedPredicate, b: TypedPredicate) -> bool:
    """No row satisfies both (selection-spine.md form rule): two positives share no
    element; a positive and a not_in: every element of the positive is in the
    not_in's; two not_ins: never.

    Reads the forms alone, so it is exact for open and closed domains alike.

    Args:
        a: One entry, from `check_predicate_value`.
        b: The other entry, on the same column.

    Returns:
        True iff the entries select disjoint rows.
    """
    if a.complement and b.complement:
        return False
    if a.complement:
        return b.elements <= a.elements
    if b.complement:
        return a.elements <= b.elements
    return a.elements.isdisjoint(b.elements)


def _positive_elements(value: PredicateValue) -> tuple[list[str | None], bool]:
    """The elements a predicate value lists (inside its `not_in` when it is
    one), and whether it is a `not_in`."""
    if isinstance(value, str | list):
        complement, positive = False, value
    else:
        complement, positive = True, value.not_in
    return ([positive] if isinstance(positive, str) else positive), complement


def type_predicate(value: PredicateValue, sql_type: str, zone: str) -> TypedPredicate:
    """The typed form of a value `check_predicate_value` has passed, as a
    selection reads it under the session zone `zone`.

    Args:
        value: The config value.
        sql_type: The column's sidecar-declared type.
        zone: The IANA zone the selection runs in: a zoned type reads an
            element without an offset in it.

    Returns:
        The disjointness gate's input.

    Raises:
        SidecarStructureError: `sql_type` is not a type name.
    """
    elements, complement = _positive_elements(value)
    typed = frozenset(
        None if element is None else cast_predicate_element(element, sql_type, zone)
        for element in elements
    )
    return TypedPredicate(elements=typed, complement=complement)


def check_predicate_value(
    value: PredicateValue, domain: DeclaredDomain | None, sql_type: str, location: str
) -> TypedPredicate:
    """The one value check of every mode: cast every non-null element (inside
    not_in too), check it against the domain's values and bounds; null is
    never checked.

    Args:
        value: The config value.
        domain: The column's declared domain, or None.
        sql_type: The column's sidecar-declared type.
        location: The config path the refusal names, as the author wrote it.

    Returns:
        The value's typed form, the disjointness gate's input.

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
    elements, complement = _positive_elements(value)
    typed: set[object] = set()
    for element in elements:
        if element is None:
            typed.add(None)
            continue
        try:
            # Whether a type holds an element does not depend on the zone.
            typed_element = cast_predicate_element(element, sql_type, "UTC")
        except ValueError as exc:
            raise PredicateValueUncastable(
                f"{location}: '{element}' does not cast to {sql_type}"
            ) from exc
        if domain is not None:
            _check_in_domain(element, typed_element, domain, location)
        typed.add(typed_element)

    if (
        complement
        and domain is not None
        and domain.values is not None
        and None in elements
        and set(domain.values) <= set(elements)
    ):
        raise PredicateSelectsNothing(
            f"{location}: {{not_in: …}} excludes every declared value and NULL,"
            " so it selects no row"
        )
    return TypedPredicate(elements=frozenset(typed), complement=complement)


def _check_in_domain(
    element: str, typed_element: object, domain: DeclaredDomain, location: str
) -> None:
    """Refuse an element outside the domain's values or numeric bounds.

    Args:
        element: The element as written.
        typed_element: Its cast value.
        domain: The column's declared domain.
        location: The config path.

    Raises:
        PredicateValueOutsideDomain: the element is outside.
    """
    values = domain.values
    if values is not None and element not in values:
        listed = ", ".join(values[:_LISTED_DOMAIN_VALUES]) if values else "none"
        if len(values) > _LISTED_DOMAIN_VALUES:
            listed += f", and {len(values) - _LISTED_DOMAIN_VALUES} more"
        message = (
            f"{location}:\n  '{element}' is not {domain.described_as}."
            f"\n  Declared values: {listed}."
        )
        matches = difflib.get_close_matches(element, values, n=1)
        if matches:
            message += f"\n  Did you mean '{matches[0]}'?"
        raise PredicateValueOutsideDomain(message)
    if not isinstance(typed_element, int | float | Decimal) or isinstance(
        typed_element, bool
    ):
        return
    if domain.minimum is not None and typed_element < domain.minimum:
        raise PredicateValueOutsideDomain(
            f"{location}:\n  '{element}' is below the declared minimum"
            f" {_bound_text(domain.minimum)} of {domain.described_as}."
        )
    if domain.maximum is not None and typed_element > domain.maximum:
        raise PredicateValueOutsideDomain(
            f"{location}:\n  '{element}' is above the declared maximum"
            f" {_bound_text(domain.maximum)} of {domain.described_as}."
        )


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
    """The declared domain of one column of a records or membership table (doc
    § 4 rows sprint 1 owns): `prop__<p>` (enum_domains, numeric min/max),
    `origin`, `ref_kind__<p>`, `member__<f>__kind`, a roles collection's
    `elem__lifecycle`. None for a column with no declaration. Reads the
    sidecar only, never rows.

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
    if column == _ORIGIN_COLUMN:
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
    a roles collection's `elem__lifecycle` (its owner type's lifecycles), or
    None.

    Args:
        sidecar: The open emit's sidecar.
        table: The membership table.
        kind: Its owner kind.
        column: The column name.

    Returns:
        The domain, or None.
    """
    if column.startswith(_MEMBER_PREFIX) and column.endswith(_MEMBER_KIND_SUFFIX):
        kinds = _column_references_kinds(table, column)
        if kinds is None:
            return None
        field = column.removeprefix(_MEMBER_PREFIX).removesuffix(_MEMBER_KIND_SUFFIX)
        return DeclaredDomain(
            kinds, None, None, f"a kind {kind}.{table.property}.{field} can reference"
        )
    if (
        column == _ELEM_LIFECYCLE_COLUMN
        and table.engine_written == _ROLES_ENGINE_WRITTEN
    ):
        type_entry = sidecar.types().get(kind)
        if type_entry is None:
            return None
        return DeclaredDomain(
            type_entry.lifecycles, None, None, f"a lifecycle of type {kind}"
        )
    return None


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
