"""Mode-neutral row-selection spine: the fan-out-free, horizon-free
owner/record parent lookup source's row selection composes, promoted here (the
`exporters/election.py` precedent) so streaming resolves its `where` record
sets and membership owner scoping through the same device rather than growing
a sibling (design doc § The selection-spine device). Moved verbatim from
`exporters/source/renders.py` and `exporters/source/plan.py`, with renames:
`SourceWhereEntry` -> `WhereEntry`, `_where_predicate_elements` ->
`where_predicate_elements`, `_check_where_values_observed` ->
`check_where_values_declared` (its per-notice wording is now the caller's
`message` callable — source and streaming render different nouns over the
same two-case structure). `notice_values_outside_domain` is the two-case
`predicate-value-outside-domain` device itself, and `declared_domain` the one
closed-domain resolver, both shared with the dimensional mode's
`check_predicate_values_declared`. `matching_no_row_sql` is the compiled form
of a predicate a marked bundle's absent column empties, in every mode.

Layer-direction invariant: imports the reader (`build_records_relation_sql`,
the records-column prefixes, `Sidecar`), `fabulexa_forge._sql`
(`render_predicate_condition`), and `fabulexa_forge.exporters.notices`
(`Notice`, `NoticeSink`). Never imports `exporters.source.*` or
`exporters.streaming.*` — both modes import this module, never each other
through it.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import NoticeSink
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import render_predicate_condition
from fabulexa_forge.exporters.notices import Notice
from fabulexa_forge.reader.records_columns import (
    PROP_PREFIX,
    RECORDS_TABLE_PREFIX,
    REF_KIND_PREFIX,
    records_column_role,
    ref_sibling_property,
)
from fabulexa_forge.reader.relations import build_records_relation_sql

#: The contract's records column naming the origin entry that made the row.
_ORIGIN_COLUMN = "origin"
#: The contract's records columns set once at creation from the origin entry:
#: `where`-addressable and ungated by a temporal class.
CREATION_SET_COLUMNS = frozenset({_ORIGIN_COLUMN, "origin_number"})
#: The `origin` value of every engine-kind row (the contract's fixed origin id).
_ENGINE_ORIGIN = "engine"

#: The notice code of a predicate value outside its column's declared domain.
PREDICATE_VALUE_OUTSIDE_DOMAIN = "predicate-value-outside-domain"


@dataclass(frozen=True)
class WhereEntry:
    """One resolved `where` entry: gate-passed and plan-time-typed."""

    key: str
    """The key as written (a records column name in source and streaming;
    dimensional's forms are its own)."""
    source_column: str
    """Any records column of the subject kind the gate admits (`prop__<p>`,
    `origin`, `origin_number`, `ref_kind__<p>`)."""
    sql_type: str
    """The column's sidecar-declared DuckDB type."""
    value: "str | list[str]"
    """The config value, verbatim — what the rendering authority compiles."""
    typed_values: tuple[object, ...]
    """Per-element `cast_predicate_element` results, config element order —
    the disjointness gate's comparison set (doc § Event-source disjointness)."""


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


def build_selection_spine_sql(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    where: "tuple[WhereEntry, ...]",
) -> str | None:
    """The per-row selection spine: a `record_id`-producing SELECT over the
    kind's records spine of the records satisfying the predicate conjunction
    (each entry via `render_predicate_condition` on its `source_column` /
    `sql_type`), or None when `where` is empty. Fan-out-free (`record_id` is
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
    if not where:
        return None

    relation_sql = build_records_relation_sql(sidecar, fork_path, kind, {})
    conditions = " AND ".join(
        render_predicate_condition(
            entry.source_column, entry.value, entry.sql_type, "_spine"
        )
        for entry in where
    )
    return f'SELECT "record_id" FROM ({relation_sql}) AS "_spine" WHERE {conditions}'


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


def where_predicate_elements(value: "str | list[str]") -> list[str]:
    """Normalize a `where` value to its element list, in config order.

    Args:
        value: A scalar (treated as a one-element list) or a list.

    Returns:
        The value's elements, in order.
    """
    return [value] if isinstance(value, str) else list(value)


def notice_values_outside_domain(
    value: "str | list[str]",
    domain: tuple[str, ...],
    notice_sink: "NoticeSink",
    message: Callable[[str, bool], str],
) -> None:
    """Emit one `predicate-value-outside-domain` notice per element of `value`
    outside `domain`, in config element order. The outside set is computed
    before any notice is emitted, so each message knows whether the value is
    wholly outside (a scalar or a list with no element inside) or only partly.
    The one two-case notice device every mode's domain check shares.

    Args:
        value: The predicate value as configured (scalar or list).
        domain: The column's declared domain; may be empty (every element is
            then outside).
        notice_sink: Receiver for the notices.
        message: Renders one notice's text from `(element, wholly_outside)`.
    """
    elements = where_predicate_elements(value)
    outside = [e for e in elements if e not in domain]
    wholly_outside = len(outside) == len(elements)
    for element in outside:
        notice_sink(
            Notice(
                code=PREDICATE_VALUE_OUTSIDE_DOMAIN,
                message=message(element, wholly_outside),
            )
        )


def check_where_values_declared(
    sidecar: "Sidecar",
    entries: "tuple[WhereEntry, ...]",
    subject_kind: str,
    notice_sink: "NoticeSink",
    message: Callable[[str, str, bool], str],
) -> None:
    """Emit `predicate-value-outside-domain` per `where` element outside its
    column's declared domain (`declared_domain` over `entry.source_column`);
    a column with none is unchecked. Never an error.

    Args:
        sidecar: The open emit's sidecar.
        entries: The unit's resolved `where` entries.
        subject_kind: The subject kind.
        notice_sink: Receiver for the notices.
        message: Renders one notice's text from `(key, element,
            wholly_outside)` — the per-mode wording delta (source's
            unit-shaped wording, streaming's stream-shaped two-case wording).
    """
    for entry in entries:
        domain = declared_domain(sidecar, subject_kind, entry.source_column)
        if domain is None:
            continue
        notice_values_outside_domain(
            entry.value, domain, notice_sink, partial(message, entry.key)
        )


def declared_domain(
    sidecar: "Sidecar", kind: str, column: str
) -> tuple[str, ...] | None:
    """The declared closed domain of one column of `records__<kind>`.

    `origin`: the type's origin ids in position order (`("engine",)` for an
    engine kind). `ref_kind__<name>`: the sibling `prop__<name>`'s
    `references_kinds` (an empty tuple when the list is empty). A property
    column `prop__<p>`: `enum_domains[kind][p]`. Any other column, matched
    verbatim: None. Reads the registries and sidecar only, never rows.
    Dimensional, source and streaming share it.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        column: The column as the config names it.

    Returns:
        The domain's values in declared order, or None when the column declares
        none.

    Raises:
        Nothing.
    """
    if column == _ORIGIN_COLUMN:
        return _origin_domain(sidecar, kind)
    if column.startswith(REF_KIND_PREFIX):
        return _ref_kind_domain(
            sidecar, kind, PROP_PREFIX + column.removeprefix(REF_KIND_PREFIX)
        )
    if column.startswith(PROP_PREFIX):
        return (
            sidecar.enum_domains().get(kind, {}).get(column.removeprefix(PROP_PREFIX))
        )
    return None


def _origin_domain(sidecar: "Sidecar", kind: str) -> tuple[str, ...] | None:
    """The `origin` column's domain: a type's origin ids in position order,
    `("engine",)` for an engine kind, None for a kind in neither registry.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.

    Returns:
        The origin ids, or None.
    """
    type_entry = sidecar.types().get(kind)
    if type_entry is not None:
        entries = sorted(type_entry.origins.values(), key=lambda o: o.position)
        return tuple(o.origin_id for o in entries)
    if kind in sidecar.engine_kinds():
        return (_ENGINE_ORIGIN,)
    return None


def _ref_kind_domain(
    sidecar: "Sidecar", kind: str, sibling: str
) -> tuple[str, ...] | None:
    """A `ref_kind__<name>` column's domain: its sibling id column's
    `references_kinds`, or None when the sibling is absent or declares none.

    Args:
        sidecar: The open emit's sidecar.
        kind: The records kind.
        sibling: The sibling `prop__<name>` column.

    Returns:
        The sibling's `references_kinds`, or None.
    """
    table_name = f"{RECORDS_TABLE_PREFIX}{kind}"
    for table in sidecar.tables():
        if table.name != table_name:
            continue
        for col in table.columns:
            if col.name == sibling:
                return col.references_kinds
    return None
