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
`predicate-value-outside-domain` device itself, shared with the dimensional
mode's `check_predicate_values_declared`.

Layer-direction invariant: imports the reader (`build_records_relation_sql`,
`Sidecar`), `fabulexa_forge._sql` (`render_predicate_condition`), and
`fabulexa_forge.exporters.notices` (`Notice`, `NoticeSink`). Never imports
`exporters.source.*` or `exporters.streaming.*` — both modes import this
module, never each other through it.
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
from fabulexa_forge.reader.relations import build_records_relation_sql

#: Prefix marking a records-table scalar-property column — the spine's own
#: addressing of the records-column taxonomy, mirrored from
#: `exporters.source.columns._PROP_PREFIX` (not imported: this module is
#: mode-neutral and must not depend on `exporters.source`).
_PROP_PREFIX = "prop__"

#: The notice code of a predicate value outside its column's declared domain.
PREDICATE_VALUE_OUTSIDE_DOMAIN = "predicate-value-outside-domain"


@dataclass(frozen=True)
class WhereEntry:
    """One resolved `where` entry: gate-passed and plan-time-typed."""

    key: str
    """The key as written (source-column or bare form)."""
    source_column: str
    """The base-table column identity (`prop__<p>`) on the subject kind's
    records table."""
    sql_type: str
    """The column's sidecar-declared DuckDB type."""
    value: "str | list[str]"
    """The config value, verbatim — what the rendering authority compiles."""
    typed_values: tuple[object, ...]
    """Per-element `cast_predicate_element` results, config element order —
    the disjointness gate's comparison set (doc § Event-source disjointness)."""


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
    column's `enum_domains` entry. A column with no entry is unchecked. Never
    an error.

    Args:
        sidecar: The open emit's sidecar.
        entries: The unit's resolved `where` entries.
        subject_kind: The `enum_domains` key.
        notice_sink: Receiver for the notices.
        message: Renders one notice's text from `(key, element,
            wholly_outside)` — the per-mode wording delta (source's
            unit-shaped wording, streaming's stream-shaped two-case wording).
    """
    kind_domains = sidecar.enum_domains().get(subject_kind, {})
    for entry in entries:
        domain = kind_domains.get(entry.source_column[len(_PROP_PREFIX) :])
        if domain is None:
            continue
        notice_values_outside_domain(
            entry.value, domain, notice_sink, partial(message, entry.key)
        )
