"""The translated-site order, written once.

Steps 1-3 of the design's translated-site order
(`docs/architecture/pending/defects-visible-in-every-mode.md` § Mechanism 1):
a reference id translates to (1) the target's least key at the site's horizon,
(2) its least key at the emit's own tape's end (a record created after the
horizon), (3) the key a corrupt run recorded for the orphaned id. The truncated
presenter's `ref_index__` re-derivation and the shared edge render both build
their joins from `build_translation_relations`, each passing its own step-1
relation, so the order cannot drift between them. Steps 4-5 (the id verbatim,
NULL) are the edge render's: they depend on the column type.

Layer-direction invariant: imports only the reader, fabulexa_forge._sql and
stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import _sql_literal
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX
from fabulexa_forge.reader.relations import build_orphan_key_relation_sql


def least_key_relation_sql(
    relation_sql: str,
    surface: Literal["record_index", "presentation_id"],
) -> str:
    """One row per record_id over an identity relation, carrying its least key.

    `SELECT record_id, MIN(<surface>) AS <surface> ... GROUP BY record_id`
    over a record-index or presentation-key relation (typed MIN, NULLs
    ignored; NULL only when the record carries no non-NULL key). Every
    translated site joins this, never the DISTINCT relation itself; the
    elected-key guard keeps counting the DISTINCT relation, so a record with
    two keys stays visible to it (sprint decision 8).

    Args:
        relation_sql: A SELECT projecting (record_id, <surface>).
        surface: The key column's name.

    Returns:
        The SELECT, same columns, typed as the input.
    """
    return (
        f'SELECT "_least"."record_id" AS "record_id",'
        f' MIN("_least"."{surface}") AS "{surface}"'
        f' FROM ({relation_sql}) AS "_least" GROUP BY "_least"."record_id"'
    )


def physical_identity_relation_sql(
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
    *,
    created_at_or_before: int | None,
) -> str:
    """One kind's identity relation read from the emit's own records table.

    Schema-qualified (`main."records__<K>"`), so it reads the emit's records
    beneath any truncation shadow: a cross-kind read left unqualified would
    bind a sibling CTE under the base_relations shadow wrap, and a
    kind-reference cycle would become a circular CTE graph.

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        surface: The key column to project.
        created_at_or_before: An inclusive `created_sim_time` bound (the
            truncated presenter's spine at T), or None for every row (the
            emit's own tape's end).

    Returns:
        A SELECT of the distinct `(record_id, <surface>)` pairs on the branch.
    """
    bound = (
        ""
        if created_at_or_before is None
        else f' AND "created_sim_time" <= {created_at_or_before}'
    )
    return (
        f'SELECT DISTINCT "record_id", "{surface}"'
        f' FROM main."{RECORDS_TABLE_PREFIX}{kind}"'
        f' WHERE "fork_path" = {_sql_literal(fork_path)}{bound}'
    )


def build_translation_relations(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
    horizon_relation_sql: str,
) -> tuple[str, ...]:
    """The translated-site order's relations for one target kind, in order.

    The one definition of steps 1-3 of the doc's translated-site order
    (§ Mechanism 1), shared by the truncated presenter's `ref_index__`
    re-derivation and the shared edge render: (1) the least key over
    `horizon_relation_sql` (the caller's identity relation at its horizon);
    (2) the least key over the emit's own `main."records__<kind>"` (a record
    created after the horizon: its own key; schema-qualified so it reads the
    tape's end beneath any truncation shadow); (3) the recorded orphan keys of
    `kind` in `surface` (`build_orphan_key_relation_sql`) when it has any.
    Steps 4-5 (the id verbatim, NULL) are the caller's: they depend on the
    column type, which only the edge render knows.

    Args:
        sidecar: The open emit's sidecar (its recorded orphan keys).
        fork_path: The sole branch.
        kind: The target kind.
        surface: The target's surface.
        horizon_relation_sql: A SELECT projecting (record_id, <surface>) at the
            caller's horizon.

    Returns:
        The step relations' SELECTs, each projecting (record_id, <surface>)
        one row per record_id.

    Raises:
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """
    relations = (
        least_key_relation_sql(horizon_relation_sql, surface),
        least_key_relation_sql(
            physical_identity_relation_sql(
                fork_path, kind, surface, created_at_or_before=None
            ),
            surface,
        ),
    )
    orphan_sql = build_orphan_key_relation_sql(sidecar, kind, surface)
    if orphan_sql is None:
        return relations
    return (*relations, orphan_sql)
