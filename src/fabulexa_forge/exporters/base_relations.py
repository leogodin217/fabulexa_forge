"""The mode-neutral `base_relations` compile indirection (name-shadowing wrap).

`shadow_base_relations` is the one realization every mode's pure compile
surface (`dimensional.engine.build_query_specs`,
`source.engine.build_source_query_specs`) applies when its caller supplies a
non-None `base_relations` mapping — see the design doc (§ The compile
indirection) for the binding rules this wrap exists to satisfy. Relocated
here, mode-neutral, the `query_spec.py` precedent: a second mode composes the
identical wrap with no cross-mode import.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, TypeVar

from fabulexa_forge._sql import quote_identifier

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fabulexa_forge.exporters.edge_render import UnrenderableSite
    from fabulexa_forge.exporters.history_notice import UncastableSite
    from fabulexa_forge.exporters.partial_elections import UnpublishableSite

__all__ = ["apply_base_relations", "shadow_base_relations", "wrap_site_counts"]

_SiteT = TypeVar("_SiteT", "UnrenderableSite", "UncastableSite", "UnpublishableSite")


def shadow_base_relations(sql: str, base_relations: "Mapping[str, str]") -> str:
    """Wrap a compiled query so the mapped base-table names it reads resolve to
    their replacements.

    Emits ``WITH "<name>" AS (<replacing SELECT>), ... SELECT * FROM
    (<sql>)`` — a wrap, not a textual prefix, because sql may already open
    with its own WITH — with one CTE per mapped name whose quoted identifier
    occurs in `sql`, in mapping order, and none for the others: a replacing
    relation reads no sibling, so the CTEs have no edges among them. Binding
    rules are contract (design doc § The compile indirection, binding rules):
    a replacing relation's *every* base-table read is schema-qualified
    (`main.<table>`) or a staged relation (`reader.staging.staged_reference`)
    and binds physical; the compiled query's unqualified quoted reads shadow
    totally. A replacing relation is derived once per horizon by staging, not
    per statement, so no CTE is declared ``MATERIALIZED``.

    Args:
        sql: The compiled query (a complete SELECT, possibly opening with WITH),
            reading at least one mapped name.
        base_relations: Physical base-table name -> replacing relation SELECT.

    Returns:
        The wrapped SELECT; `sql` unchanged when it reads no mapped name (a
        query over no base table is not wrapped).
    """
    ctes = ", ".join(
        f"{quote_identifier(name)} AS ({replacement})"
        for name, replacement in base_relations.items()
        if quote_identifier(name) in sql
    )
    if not ctes:
        return sql
    return f"WITH {ctes} SELECT * FROM (\n{sql}\n)"


def apply_base_relations(sql: str, base_relations: "Mapping[str, str] | None") -> str:
    """Apply the base_relations compile indirection when given, unchanged otherwise.

    The shared None-handling every pure compile surface threads: with
    `base_relations=None`, `sql` returns unwrapped — byte-identical to the
    pre-parameter surface. Otherwise wraps via `shadow_base_relations`.

    Args:
        sql: One compiled query (a complete SELECT).
        base_relations: Physical base-table name -> replacing relation SELECT,
            or None for no indirection.

    Returns:
        `sql` unchanged when `base_relations` is None; the shadow-wrapped
        query otherwise.
    """
    if base_relations is None:
        return sql
    return shadow_base_relations(sql, base_relations)


def wrap_site_counts(
    sites: "Iterable[_SiteT]", wrap: "Callable[[str], str]"
) -> "tuple[_SiteT, ...]":
    """Notice sites with every count bound as the compiled queries are.

    Args:
        sites: The compile's notice sites of one code.
        wrap: The compile indirection its queries run under.

    Returns:
        The sites in order, each `count_parts` entry passed through `wrap`.
    """
    return tuple(
        replace(site, count_parts=tuple(map(wrap, site.count_parts))) for site in sites
    )
