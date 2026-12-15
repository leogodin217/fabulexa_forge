"""The dimensional journey grain's surface (doc § 8).

`grain: journey` reads the journey relation (`derivations.journey`): one row
per (record, lifecycle, state, run) interval with run >= 1 over the
`lifecycles` the source lists. This module owns what the grain adds on top of
the relation, each read by the dimensional rule or builder that needs it:

- `journey_lifecycles` — the listed lifecycles resolved against
  `types[kind].lifecycles` (JourneyLifecycleUnknown), in registry order;
- `check_journey_where_values` — the `where` domain checks: `lifecycle` over
  the grain's lifecycles, `state` over the union of their states, `run`
  castability only;
- `journey_relation_sql` — the relation narrowed by `where` after its
  intervals are formed;
- `journey_channel_docs` — the `lifecycle`, `state` and `run` channels'
  structural descriptions and declared values (dictionary, manifest
  `enum_options`; Claim 33).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.config.models import TableDecl
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import render_predicate_condition
from fabulexa_forge.derivations.journey import build_journey_sql
from fabulexa_forge.errors import JourneyLifecycleUnknown
from fabulexa_forge.exporters.query_spec import GrainChannelDoc
from fabulexa_forge.exporters.selection_spine import (
    DeclaredDomain,
    check_predicate_value,
    unknown_lifecycle_message,
)
from fabulexa_forge.reader.documentation import EnumOption
from fabulexa_forge.reader.records_columns import STATE_SQL_TYPE

#: The type each journey `where` key's condition renders and checks against.
_WHERE_SQL_TYPES: dict[str, str] = {
    "lifecycle": "VARCHAR",
    "state": STATE_SQL_TYPE,
    "run": "BIGINT",
}

#: The channels' structural descriptions, in the consumer's voice (doc § 8's
#: Value column).
_CHANNEL_DESCRIPTIONS: dict[str, str] = {
    "lifecycle": "Name of the lifecycle this interval belongs to.",
    "state": "The state the record held in the lifecycle over the interval.",
    "run": (
        "The lifecycle's run over the interval: 1 for its first run, one more"
        " each time the lifecycle starts again."
    ),
}


def journey_lifecycles(sidecar: "Sidecar", table_decl: "TableDecl") -> tuple[str, ...]:
    """A journey source's `lifecycles`, resolved and in registry order.

    Args:
        sidecar: The emit's sidecar.
        table_decl: A `grain: journey` table declaration.

    Returns:
        The listed lifecycles in `types[kind].lifecycles` order, whatever the
        config's list order.

    Raises:
        JourneyLifecycleUnknown: `kind` is not a declared type, or an entry is
            not one of its lifecycles (the message names the location, the
            entry, the kind's lifecycles and the closest match).
    """
    source = table_decl.source
    assert source.lifecycles is not None, "journey grain: parse requires 'lifecycles'"
    location = f"dimensional.tables[{table_decl.name}].source.lifecycles"
    type_entry = sidecar.types().get(source.kind)
    if type_entry is None:
        raise JourneyLifecycleUnknown(
            f"{location}:\n  kind '{source.kind}' is not a declared type; a"
            " journey spans the lifecycles a type runs."
        )
    registry = type_entry.lifecycles
    for entry in source.lifecycles:
        if entry not in registry:
            raise JourneyLifecycleUnknown(
                unknown_lifecycle_message(
                    location, entry, f"type {source.kind}", registry
                )
            )
    return tuple(name for name in registry if name in source.lifecycles)


def journey_lifecycle_options(
    sidecar: "Sidecar", lifecycles: tuple[str, ...]
) -> tuple[EnumOption, ...]:
    """The `lifecycle` channel's declared values: each lifecycle, glossed
    with its registry description.

    Args:
        sidecar: The emit's sidecar.
        lifecycles: The grain's lifecycles, registry order.

    Returns:
        One option per lifecycle, in that order.
    """
    registry = sidecar.lifecycles()
    return tuple(
        EnumOption(value=name, description=registry[name].description)
        for name in lifecycles
    )


def journey_state_options(
    sidecar: "Sidecar", lifecycles: tuple[str, ...]
) -> tuple[EnumOption, ...]:
    """The `state` channel's declared values: the lifecycles' states, each
    name once, in (lifecycle registry order, declared state order)
    first-occurrence order; a name's gloss is its description when every
    listed lifecycle declaring it gives the same one, else none.

    Args:
        sidecar: The emit's sidecar.
        lifecycles: The grain's lifecycles, registry order.

    Returns:
        The options, first-occurrence order.
    """
    registry = sidecar.lifecycles()
    descriptions: dict[str, set[str | None]] = {}
    for lifecycle in lifecycles:
        for state in registry[lifecycle].states:
            descriptions.setdefault(state.name, set()).add(state.description)
    return tuple(
        EnumOption(name, next(iter(given)) if len(given) == 1 else None)
        for name, given in descriptions.items()
    )


def journey_channel_docs(
    sidecar: "Sidecar", lifecycles: tuple[str, ...]
) -> "Mapping[str, GrainChannelDoc]":
    """The journey grain's channels, keyed by surface column: `lifecycle`
    and `state` with their declared values, `run` with none.

    Args:
        sidecar: The emit's sidecar.
        lifecycles: The grain's lifecycles, registry order.

    Returns:
        Surface column -> its channel documentation.
    """
    return {
        "lifecycle": GrainChannelDoc(
            _CHANNEL_DESCRIPTIONS["lifecycle"],
            journey_lifecycle_options(sidecar, lifecycles),
        ),
        "state": GrainChannelDoc(
            _CHANNEL_DESCRIPTIONS["state"], journey_state_options(sidecar, lifecycles)
        ),
        "run": GrainChannelDoc(_CHANNEL_DESCRIPTIONS["run"], ()),
    }


def check_journey_where_values(
    sidecar: "Sidecar", table_decl: "TableDecl", lifecycles: tuple[str, ...]
) -> None:
    """The journey `where`'s value checks (doc § 4): `lifecycle` over the
    grain's lifecycles, `state` over the union of their states, `run`
    castability to BIGINT only.

    Args:
        sidecar: The emit's sidecar.
        table_decl: A `grain: journey` table declaration.
        lifecycles: The grain's lifecycles, registry order.

    Raises:
        PredicateValueUncastable, PredicateValueOutsideDomain,
            PredicateSelectsNothing: A value fails `check_predicate_value`.
    """
    where = table_decl.source.where
    if where is None:
        return
    listed = ", ".join(lifecycles)
    states = tuple(o.value for o in journey_state_options(sidecar, lifecycles))
    domains: dict[str, DeclaredDomain | None] = {
        "lifecycle": DeclaredDomain(
            lifecycles, None, None, f"a lifecycle of journey table '{table_decl.name}'"
        ),
        "state": DeclaredDomain(states, None, None, f"a state of lifecycles {listed}"),
        "run": None,
    }
    where_path = f"dimensional.tables[{table_decl.name}].source.where"
    for key, value in where.items():
        check_predicate_value(
            value, domains[key], _WHERE_SQL_TYPES[key], f"{where_path}.{key}"
        )


def journey_relation_sql(
    sidecar: "Sidecar",
    fork_path: str,
    table_decl: "TableDecl",
    lifecycles: tuple[str, ...],
) -> str:
    """The journey grain's relation: `build_journey_sql` over the grain's
    lifecycles, narrowed by `where` after the intervals are formed, so a kept
    interval ends at the series' next change whatever that change is (doc
    Decision 24). The grain is the `history` series' own intervals, as
    `history_interval`'s: no tape's-end closing version reaches it.

    Args:
        sidecar: The emit's sidecar.
        fork_path: The sole branch.
        table_decl: A `grain: journey` table declaration.
        lifecycles: The grain's lifecycles, registry order.

    Returns:
        A SELECT of the journey columns. No ORDER BY.
    """
    source = table_decl.source
    relation_sql = build_journey_sql(
        sidecar, fork_path, source.kind, lifecycles, reconcile_at=None
    )
    if not source.where:
        return relation_sql
    conditions = " AND ".join(
        render_predicate_condition(key, value, _WHERE_SQL_TYPES[key], None)
        for key, value in source.where.items()
    )
    return f'SELECT * FROM ({relation_sql}) AS "_journey" WHERE {conditions}'
