"""Layer-A routing surface for the streaming exporter.

Derives per-event route attributes (kind, route_table) — the per-event
leaf logical table, consumed solely by the Debezium `source_table`
masquerade. Layer B (topic
template rendering, groups regrouping) is retired: topic naming is now the
author-declared stream name (`StreamDeclaration.name`), carried straight
through by the engine.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar


def route_attributes(kind: str) -> dict[str, str]:
    """Build one event's Layer-A route attributes for state-changes content.

    The sole owner of the ``route_table`` (leaf) rule: the leaf is the kind.
    Total over its inputs — raises nothing.

    Args:
        kind: The base-layer record kind.

    Returns:
        A mapping with keys 'kind' and 'route_table'.
    """
    return {"kind": kind, "route_table": kind}


def membership_route_attributes(
    owner_kind: str,
    property_name: str,
) -> dict[str, str]:
    """Build one membership event's Layer-A route attributes.

    The membership analog of route_attributes: {owner_kind, property, route_table}
    with route_table = f"{owner_kind}__{property_name}". The sole place
    that interprets the membership relation identity. Total over its inputs — raises
    nothing.

    Returns:
        A mapping with keys 'owner_kind', 'property', and 'route_table'.
    """
    return {
        "owner_kind": owner_kind,
        "property": property_name,
        "route_table": f"{owner_kind}__{property_name}",
    }


def kind_reference_targets(
    sidecar: "Sidecar",
    kind: str,
    properties: Sequence[str],
    known_kinds: frozenset[str],
) -> dict[str, str]:
    """Selected reference-valued properties of a kind, mapped to their target kind.

    A target absent from the emit (not in `known_kinds`) is excluded — it
    carries no election and renders its default record_id verbatim.

    Args:
        sidecar: The open emit's sidecar.
        kind: The kind owning the properties.
        properties: The stream's selected bare property names.
        known_kinds: Every kind with a declared records table in the emit.

    Returns:
        Bare property name -> target kind, for every selected property whose
        `prop__<p>` column declares a `references` target present in the emit.
    """
    cols = sidecar.columns(f"records__{kind}")
    by_name = {c.name: c.references for c in cols if c.name.startswith("prop__")}
    targets: dict[str, str] = {}
    for prop in properties:
        target = by_name.get(f"prop__{prop}")
        if target is not None and target in known_kinds:
            targets[prop] = target
    return targets


def membership_reference_fields(
    sidecar: "Sidecar", owner_kind: str, property_name: str, fields: Sequence[str]
) -> frozenset[str]:
    """Selected membership fields backed by a `member__<f>__kind`/`__id` pair.

    Args:
        sidecar: The open emit's sidecar.
        owner_kind: The membership table's owner kind.
        property_name: The membership property name.
        fields: The stream's selected bare field names.

    Returns:
        The subset of `fields` that are reference-valued.
    """
    table_name = f"membership__{owner_kind}__{property_name}"
    col_names = {c.name for c in sidecar.columns(table_name)}
    return frozenset(
        field
        for field in fields
        if f"member__{field}__kind" in col_names and f"member__{field}__id" in col_names
    )
