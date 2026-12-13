"""The shared edge render: one reference column rendered by the design's rule.

Every mode renders a reference value at one of two sites (design doc
`docs/architecture/pending/defects-visible-in-every-mode.md` § Mechanism 1,
Sites): a **cell site** reads the edge's own records row at the tape's end; a
**translated site** translates an id through the target kind's identity
relations. `build_edge_render` composes either into a mode's SELECT as LEFT
JOIN clauses plus one expression; at a translated site the value is the first
answer of the order (1) the target's least key at the site's horizon, (2) its
least key at the emit's own tape's end (a record created after the horizon),
(3) the key a corrupt run recorded for the orphaned id, (4) the id verbatim in
a VARCHAR column, (5) NULL. `report_unrenderable_references` delivers one
`reference-unrenderable` notice per output column whose rendering reached
step 5.

Layer-direction invariant: imports the reader (`build_orphan_key_relation_sql`,
`cast_to_declared_type`, the records-table prefix; `Emit` / `Sidecar`
TYPE_CHECKING only), the mode-neutral election module (the horizon-dispatched
identity relations and `least_key_relation_sql`), `fabulexa_forge._sql`,
`fabulexa_forge.errors` and `fabulexa_forge.notices`. Never imports a mode
package.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge._sql import _sql_literal, is_varchar_type
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.election import (
    _presentation_key_sql,
    _record_index_sql,
    least_key_relation_sql,
)
from fabulexa_forge.notices import REFERENCE_UNRENDERABLE, Notice
from fabulexa_forge.reader.records_columns import (
    RECORDS_TABLE_PREFIX,
    cast_to_declared_type,
)
from fabulexa_forge.reader.relations import build_orphan_key_relation_sql


@dataclass(frozen=True)
class EdgeRender:
    """One reference column's rendering, composed into a mode's SELECT.

    Attributes:
        joins: LEFT JOIN clauses the expression needs, each aliased under the
            caller's prefix (empty at a cell site under `record_id` /
            `record_index`).
        expr: The SELECT-list expression, typed `column_type`, no alias.
        unrenderable: A boolean SQL predicate over the same joins, true exactly
            on rows that render NULL by step 5 of the translated-site order;
            the literal `FALSE` when `column_type` is VARCHAR (by
            `is_varchar_type`) or every target surface at a cell site is
            `record_id` / `record_index` and the row's kind is fixed.
        column_type: The caller's plan-fixed column type, echoed.
    """

    joins: tuple[str, ...]
    expr: str
    unrenderable: str
    column_type: str


@dataclass(frozen=True)
class _TargetRender:
    """One declared target's share of an edge render.

    Attributes:
        joins: The target's LEFT JOIN clauses (none when it renders without
            translation).
        value: The rendered value for a row naming the target, typed.
        no_key: A predicate true when the target's translation found no key
            (`FALSE` when the target renders without translation).
    """

    joins: tuple[str, ...]
    value: str
    no_key: str


def _check_surfaces(
    target_kinds: tuple[str, ...], surfaces: "Mapping[str, KeySurface]"
) -> None:
    """Refuse a surface map that does not cover exactly the declared targets.

    Args:
        target_kinds: The column's declared targets.
        surfaces: Each target kind's surface for the column.

    Raises:
        ExportError: `surfaces` names a kind outside `target_kinds`, or a kind
            of `target_kinds` has no surface.
    """
    extra = sorted(set(surfaces) - set(target_kinds))
    if extra:
        raise ExportError(
            f"edge render: surfaces name {extra}, outside the declared targets"
            f" {list(target_kinds)}"
        )
    missing = [kind for kind in target_kinds if kind not in surfaces]
    if missing:
        raise ExportError(f"edge render: declared targets {missing} have no surface")


def _row_kind_expr(target_kinds: tuple[str, ...], kind_expr: str | None) -> str | None:
    """The SQL naming the kind a row's reference names.

    Args:
        target_kinds: The column's declared targets.
        kind_expr: The row's target-kind column, or None for a fixed reference.

    Returns:
        `kind_expr`, with a NULL kind read as the sole declared target when
        there is exactly one; the sole target's literal when `kind_expr` is
        None; None when no kind is knowable (no `kind_expr` and not exactly
        one target, or no declared target at all).
    """
    if not target_kinds:
        return None
    sole = _sql_literal(target_kinds[0]) if len(target_kinds) == 1 else None
    if kind_expr is None:
        return sole
    if sole is None:
        return kind_expr
    return f"COALESCE({kind_expr}, {sole})"


def _physical_identity_relation_sql(
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
) -> str:
    """One kind's identity relation read from the emit's own records table.

    Schema-qualified (`main."records__<K>"`), so it reads the emit's tape's
    end beneath any truncation shadow (sprint decision 8).

    Args:
        fork_path: The sole branch.
        kind: The records kind.
        surface: The key column to project.

    Returns:
        A SELECT of the distinct `(record_id, <surface>)` pairs on the branch.
    """
    return (
        f'SELECT DISTINCT "record_id", "{surface}"'
        f' FROM main."{RECORDS_TABLE_PREFIX}{kind}"'
        f' WHERE "fork_path" = {_sql_literal(fork_path)}'
    )


def _translation_relations(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    surface: Literal["record_index", "presentation_id"],
    horizon_ns: int | None,
) -> list[str]:
    """The relations of steps 1-3 for one target, in order.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The target kind.
        surface: The target's surface.
        horizon_ns: The site's exclusive horizon, or None for the tape's end
            of the relations the query binds.

    Returns:
        Step 1's least-key relation at the horizon (unqualified table names),
        step 2's least-key relation over the physical records table, and step
        3's recorded orphan keys when the kind has any in `surface`.

    Raises:
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """
    builder = _record_index_sql if surface == "record_index" else _presentation_key_sql
    relations = [
        least_key_relation_sql(builder(sidecar, fork_path, kind, horizon_ns), surface),
        least_key_relation_sql(
            _physical_identity_relation_sql(fork_path, kind, surface), surface
        ),
    ]
    orphan_sql = build_orphan_key_relation_sql(sidecar, kind, surface)
    if orphan_sql is not None:
        relations.append(orphan_sql)
    return relations


def _target_render(
    sidecar: "Sidecar",
    fork_path: str,
    kind: str,
    surface: "KeySurface",
    id_expr: str,
    kind_match: str | None,
    index_cell_expr: str | None,
    horizon_ns: int | None,
    column_type: str,
    fallback: str,
    alias: str,
) -> _TargetRender:
    """Render one declared target's value for a row naming it.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        kind: The target kind.
        surface: The target's surface for the column.
        id_expr: SQL of the id-space value (VARCHAR).
        kind_match: A condition true on rows naming `kind`, folded into
            each join's key (a NULL key matches nothing); None when every
            row names it.
        index_cell_expr: The edge's own `ref_index__` cell at a cell site;
            None at a translated site.
        horizon_ns: The site's exclusive horizon, or None.
        column_type: The column's plan-fixed type.
        fallback: Step 4-5's value (the id as VARCHAR text, or a typed NULL).
        alias: This target's unique alias prefix.

    Returns:
        The id under `record_id`; the cell under `record_index` at a cell
        site; otherwise the first joined translation (steps 1-3), else
        `fallback`.

    Raises:
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """
    if surface == "record_id":
        return _TargetRender((), _cast(id_expr, column_type), "FALSE")
    if surface == "record_index" and index_cell_expr is not None:
        return _TargetRender((), _cast(index_cell_expr, column_type), "FALSE")
    # The kind match folds into the join key rather than riding the ON as a
    # second conjunct: DuckDB plans a LEFT JOIN whose ON carries a
    # left-side-only predicate as a nested-loop join (spine x relation), while
    # a single equality keeps it a hash join. A row naming another kind (or
    # none) gets a NULL key, which joins nothing — the same rows match.
    join_key = (
        id_expr if kind_match is None else f"CASE WHEN {kind_match} THEN {id_expr} END"
    )
    joins: list[str] = []
    branches: list[str] = []
    missed: list[str] = []
    relations = _translation_relations(sidecar, fork_path, kind, surface, horizon_ns)
    for step, relation_sql in enumerate(relations, start=1):
        step_alias = f"{alias}__step{step}"
        joins.append(
            f'LEFT JOIN ({relation_sql}) AS "{step_alias}"'
            f' ON {join_key} = "{step_alias}"."record_id"'
        )
        key = _cast(f'"{step_alias}"."{surface}"', column_type)
        branches.append(f'WHEN "{step_alias}"."record_id" IS NOT NULL THEN {key}')
        missed.append(f'"{step_alias}"."record_id" IS NULL')
    value = f"CASE {' '.join(branches)} ELSE {fallback} END"
    return _TargetRender(tuple(joins), value, f"({' AND '.join(missed)})")


def _cast(expr: str, column_type: str) -> str:
    """`expr` cast to the column's type through the one cast rule.

    Args:
        expr: A SQL expression.
        column_type: The column's plan-fixed type.

    Returns:
        `CAST(expr AS column_type)`.

    Raises:
        SidecarStructureError: `column_type` is not a DuckDB type name.
    """
    return cast_to_declared_type(expr, column_type, try_cast=False)


def build_edge_render(
    sidecar: "Sidecar",
    fork_path: str,
    target_kinds: tuple[str, ...],
    surfaces: "Mapping[str, KeySurface]",
    id_expr: str,
    kind_expr: str | None,
    index_cell_expr: str | None,
    horizon_ns: int | None,
    column_type: str,
    alias: str,
) -> EdgeRender:
    """Render one reference column by the doc's rule (§ Mechanism 1, The rendering).

    A NULL id renders NULL. The row's kind is `kind_expr`'s value, or the
    sole declared target when `kind_expr` is None or its value is NULL and
    `target_kinds` has exactly one entry; a kind outside `target_kinds`, or
    a NULL kind over several targets, has no key (steps 4-5).

    Cell site (`index_cell_expr` given: the edge's own records row at the
    tape's end, or the truncated presenter's cell): a `record_id` surface
    renders `id_expr`, a `record_index` surface renders `index_cell_expr`, a
    `presentation_id` surface takes the translated order (the bundle has no
    presentation cell for an edge).

    Translated site (`index_cell_expr` None), for a non-NULL id under the
    row's kind's surface S: under `record_id` the id at once; otherwise the
    first of (1) its key in K's identity relation at `horizon_ns` (unqualified
    table names, so it binds a truncation shadow when one wraps the query),
    through `least_key_relation_sql`; (2) its key in K's identity relation
    read from the physical `main."records__<K>"` (the emit's own tape's end,
    beneath any shadow), through `least_key_relation_sql`; (3) its key in
    `build_orphan_key_relation_sql(sidecar, K, S)`; (4) the id verbatim when
    `column_type` is VARCHAR; (5) NULL. A step answers when its relation
    holds the id, so a record whose least key is NULL renders NULL at the
    step that holds it.

    Every value is cast to `column_type` (a VARCHAR column receives each
    kind's key as VARCHAR text). The joins are keyed one-to-one per spine
    row, so no join multiplies a row.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch.
        target_kinds: The column's declared targets, in declaration order
            (one for a fixed reference; may be empty).
        surfaces: Each target kind's surface for this column (the elected
            surface, or `record_index` for base's `<p>_key`).
        id_expr: SQL of the id-space value (VARCHAR).
        kind_expr: SQL of the row's target-kind column (any-kind edge or
            member field); None for a fixed reference.
        index_cell_expr: SQL of the edge's own `ref_index__` cell at a cell
            site; None at a translated site.
        horizon_ns: The site's exclusive horizon; None for the tape's end of
            the relations the query binds.
        column_type: The column's plan-fixed type (the mode's rendered-type
            rule; BIGINT for base's `<p>_key`).
        alias: A unique alias prefix for the joins.

    Returns:
        The EdgeRender.

    Raises:
        ExportError: `surfaces` names a kind outside `target_kinds`, or a
            kind of `target_kinds` has no surface.
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """
    _check_surfaces(target_kinds, surfaces)
    varchar = is_varchar_type(column_type)
    fallback = _cast(id_expr if varchar else "NULL", column_type)
    row_kind = _row_kind_expr(target_kinds, kind_expr)
    if row_kind is None:
        return EdgeRender(
            joins=(),
            expr=f"CASE WHEN {id_expr} IS NULL THEN NULL ELSE {fallback} END",
            unrenderable="FALSE" if varchar else f"({id_expr} IS NOT NULL)",
            column_type=column_type,
        )
    fixed_kind = kind_expr is None
    targets = [
        _target_render(
            sidecar,
            fork_path,
            kind,
            surfaces[kind],
            id_expr,
            None if fixed_kind else f"{row_kind} = {_sql_literal(kind)}",
            index_cell_expr,
            horizon_ns,
            column_type,
            fallback,
            f"{alias}__{position}",
        )
        for position, kind in enumerate(target_kinds)
    ]
    if fixed_kind:
        (only,) = targets
        body, no_key = only.value, only.no_key
    else:
        body = _kind_case(row_kind, target_kinds, [t.value for t in targets], fallback)
        no_key = _kind_case(row_kind, target_kinds, [t.no_key for t in targets], "TRUE")
    unrenderable = (
        "FALSE"
        if varchar or no_key == "FALSE"
        else f"({id_expr} IS NOT NULL AND {no_key})"
    )
    return EdgeRender(
        joins=tuple(join for target in targets for join in target.joins),
        expr=f"CASE WHEN {id_expr} IS NULL THEN NULL ELSE {body} END",
        unrenderable=unrenderable,
        column_type=column_type,
    )


def _kind_case(
    row_kind: str, target_kinds: tuple[str, ...], values: list[str], otherwise: str
) -> str:
    """A simple CASE over the row's kind, one branch per declared target.

    Args:
        row_kind: SQL naming the row's kind.
        target_kinds: The declared targets, in order.
        values: Each target's expression, `target_kinds` order.
        otherwise: The expression for a kind outside the targets (or NULL).

    Returns:
        `CASE <row_kind> WHEN '<K>' THEN <value> ... ELSE <otherwise> END`.
    """
    branches = " ".join(
        f"WHEN {_sql_literal(kind)} THEN {value}"
        for kind, value in zip(target_kinds, values, strict=True)
    )
    return f"CASE {row_kind} {branches} ELSE {otherwise} END"


@dataclass(frozen=True)
class UnrenderableSite:
    """One output column whose rendering can hit step 5.

    Attributes:
        table: The output table name (after `rename`).
        column: The output column name (after `rename`).
        surfaces: The column's target surfaces, as passed to the render.
        target_kinds: The column's declared targets.
        column_type: The column's type.
        count_sql: A SELECT returning one BIGINT: the output rows whose
            `EdgeRender.unrenderable` predicate holds.
    """

    table: str
    column: str
    surfaces: "Mapping[str, KeySurface]"
    target_kinds: tuple[str, ...]
    column_type: str
    count_sql: str


def _unrenderable_message(site: UnrenderableSite, count: int) -> str:
    """The doc's § Notices text for one site.

    Args:
        site: The site.
        count: The rows rendering NULL by step 5 (positive).

    Returns:
        The rendered message.
    """
    kinds = " or ".join(site.target_kinds) or "declared"
    surfaces = (
        " or ".join(dict.fromkeys(site.surfaces[k] for k in site.target_kinds))
        or "declared"
    )
    return (
        f"table '{site.table}' column '{site.column}': {count} reference(s) name"
        f" no {kinds} record and no corrupt run recorded a {surfaces} key"
        " for them (or the row names no declared kind); the column's type"
        f" {site.column_type} cannot hold the id, so they render NULL. Elect"
        f" record_id for {kinds} to render them verbatim"
    )


def report_unrenderable_references(
    emit: "Emit",
    sites: "Sequence[UnrenderableSite]",
    notice_sink: "NoticeSink",
) -> None:
    """Deliver one `reference-unrenderable` notice per site with a NULL rendering.

    Runs each site's count after the compile and before any data is written,
    in the order given (tables in declared order, columns in output order).
    A zero count delivers nothing. The message is the doc's § Notices text,
    with the count, the surface(s), the target kind(s), the column type and
    the remedy. Never changes output or exit status; fires on any bundle,
    marked or not.

    Args:
        emit: The open emit (the handle the compile's SQL binds to).
        sites: The compile's sites whose column type is not VARCHAR.
        notice_sink: The caller's notice sink.

    Raises:
        RunDatabaseError: A count fails in DuckDB.
    """
    for site in sites:
        count = cast(int, emit.query(site.count_sql, ())[0][0])
        if count:
            notice_sink(
                Notice(
                    code=REFERENCE_UNRENDERABLE,
                    message=_unrenderable_message(site, count),
                )
            )
