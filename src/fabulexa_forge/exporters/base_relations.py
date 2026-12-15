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

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from fabulexa_forge.exporters.edge_render import UnrenderableSite
    from fabulexa_forge.exporters.history_notice import UncastableSite

__all__ = ["apply_base_relations", "shadow_base_relations", "wrap_site_counts"]

_SiteT = TypeVar("_SiteT", "UnrenderableSite", "UncastableSite")


def shadow_base_relations(
    sql: str, base_relations: "Mapping[str, str]", *, materialized: bool = False
) -> str:
    """Wrap a compiled query so mapped base-table names resolve to replacements.

    Emits ``WITH "<name>" AS (<replacing SELECT>), ... SELECT * FROM
    (<sql>)`` — a wrap, not a textual prefix, because sql may already open
    with its own WITH. Binding rules are contract (design doc § The compile
    indirection, binding rules): a replacing relation's *every* base-table
    read is schema-qualified (`main.<table>`) and binds physical — the
    self-read because DuckDB's binder treats a bare unqualified self-read
    as a circular CTE reference, a cross-read because unqualified it would
    bind the sibling CTE and a kind-reference cycle in the emit
    (contract-legal) would become a circular CTE graph DuckDB refuses;
    qualification is value-identical because the builders in
    `derivations/truncated_tape.py` inline their truncation predicates
    (both pinned by test); the compiled query's unqualified quoted reads
    shadow totally.

    With `materialized`, every CTE is declared ``AS MATERIALIZED``: DuckDB
    otherwise inlines a CTE at each reference, re-deriving a replacing
    relation (the truncated records presenter's per-record fold over history)
    once per read, while a materialized CTE is derived once per query — the
    same rows either way. DuckDB derives a materialized CTE even when the
    query never reads it, so only a query that reads the tape at many sites
    opts in.

    Args:
        sql: The compiled query (a complete SELECT, possibly opening with WITH).
        base_relations: Physical base-table name -> replacing relation SELECT.
            Must be non-empty; the None case never reaches this function.
        materialized: Declare every replacing relation ``AS MATERIALIZED``.

    Returns:
        The wrapped SELECT.
    """
    binding = "AS MATERIALIZED" if materialized else "AS"
    ctes = ", ".join(
        f'"{name}" {binding} ({replacement})'
        for name, replacement in base_relations.items()
    )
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
