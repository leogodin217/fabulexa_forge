"""The truncated-tape surface: relation builders and sidecar view for T.

Three relation builders (history, membership, records — the last re-deriving
each ref_index__ column as part of its recipe) and one sidecar view presenting
the emit as if its slice ended at `at_sim_time` (inclusive). Each builder
returns a complete
SELECT that replaces its base table inside a mode's full-export compile
(docs/architecture/playback.md § Shaped state (tier 2): the truncated tape,
docs/architecture/derivations.md § The truncated-tape surface); totality over
structurally-conformant input holds as for the folds. Unlike the folds' point-
in-time relations (membership_state_at.py, state_at.py), these builders carry
no canonical ORDER BY — a replacing relation's order is imposed by the compile
that reads it — and, except for their declared deviations, they present each
base table's column shape verbatim rather than a reshaped payload.
build_truncated_records_sql shares its tracked-property as-of join with
state_at.py through derivations.properties.build_history_asof_join, so the
windowed-rank pattern never drifts between the two point-in-time
reconstructions, and its ref_index__ re-derivation takes the translated-site
order from derivations.translated_order, the one the shared edge render
takes. At T at or past the sole branch's slice_at the records presentation is
the identity on every bundle (see
docs/architecture/derivations.md § The truncated-tape surface):
tracked cells and ref_index__ cells verbatim, no history join.

Layer-direction invariant: imports only the reader, fabulexa_forge.errors,
sibling derivations residents, and stdlib. Never imports exporters.* or config.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from fabulexa_forge.reader.sidecar import ColumnSpec, TableSpec

from fabulexa_forge._sql import cast_to_declared_type, sql_literal
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.derivations.properties import (
    build_history_asof_join,
    read_history_value,
    sole_declared_kind,
    split_any_kind_history_value,
)
from fabulexa_forge.derivations.recorded_trail import build_recorded_trail_at_sql
from fabulexa_forge.derivations.translated_order import (
    build_translation_relations,
    physical_identity_relation_sql,
)
from fabulexa_forge.reader.records_columns import REF_KIND_PREFIX
from fabulexa_forge.reader.sidecar import Sidecar
from fabulexa_forge.reader.slice_only import is_slice_only
from fabulexa_forge.reader.staging import (
    StagedRelation,
    staged_reference,
    staged_relation,
)

#: records__<kind> identity columns projected verbatim by
#: build_truncated_records_sql — record_index included (slice-stable by
#: contract), and origin / origin_number (set once at creation, so a kept
#: row holds at T its value at the slice); ref_index__<name> is deliberately
#: excluded, since below slice_at it is re-derived rather than read verbatim.
_VERBATIM_IDENTITY_COLUMNS: tuple[str, ...] = (
    "fork_path",
    "record_id",
    "record_index",
    "origin",
    "origin_number",
)


def build_truncated_history_sql(
    fork_path: str,
    at_sim_time: int,
) -> str:
    """The history table truncated at T.

    Rows with sim_time <= at_sim_time, filtered to fork_path; column shape
    verbatim (history is a fixed table). The self-read is schema-qualified
    (`main."history"`) — under the base_relations shadow wrap this SELECT is
    itself a CTE named `"history"`, and DuckDB's binder treats a bare
    unqualified self-read as a circular CTE reference; the schema
    qualification is what makes the self-read bind physical (base_relations.
    shadow_base_relations, tier-2 state's compile indirection).

    Args:
        fork_path: The sole branch, from require_single_branch.
        at_sim_time: The inclusive truncation position T (ns); >= 0.

    Returns:
        A complete SELECT with the history table's column shape.

    Raises:
        Nothing — history is a fixed table; there is no resolvability to
        check.
    """
    fp_lit = sql_literal(fork_path)
    return (
        'SELECT * FROM main."history"'
        f' WHERE "fork_path" = {fp_lit} AND "sim_time" <= {at_sim_time}'
    )


def build_truncated_membership_sql(
    sidecar: Sidecar,
    fork_path: str,
    owner_kind: str,
    property_name: str,
    at_sim_time: int,
) -> str:
    """The membership table for (owner_kind, property_name) truncated at T.

    The table is the entry Sidecar.membership_table(owner_kind,
    property_name) returns; its name and columns are read from the entry,
    never composed. Intervals with joined_sim_time <= at_sim_time, filtered
    to fork_path;
    left_sim_time masked NULL when > at_sim_time (an interval still open at
    T, exactly as a slice-at-T emit renders it); every other column verbatim.
    The self-read is schema-qualified (`main."<table_name>"`) — see
    build_truncated_history_sql for why (binds physical under the
    base_relations shadow wrap; unqualified would be a circular CTE
    reference).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        owner_kind: The membership table's owner kind.
        property_name: The membership table's collection property.
        at_sim_time: The inclusive truncation position T (ns); >= 0.

    Returns:
        A complete SELECT with the membership table's column shape.

    Raises:
        TableNotFoundError: No membership entry for (owner_kind,
            property_name).
    """
    table = sidecar.membership_table(owner_kind, property_name)
    table_name = table.name
    cols = table.columns
    fp_lit = sql_literal(fork_path)

    select_parts = [
        (
            f'CASE WHEN "left_sim_time" > {at_sim_time} THEN NULL'
            f' ELSE "left_sim_time" END AS "left_sim_time"'
            if col.name == "left_sim_time"
            else f'"{col.name}"'
        )
        for col in cols
    ]
    select_sql = ", ".join(select_parts)

    return (
        f'SELECT {select_sql} FROM main."{table_name}"'
        f' WHERE "fork_path" = {fp_lit} AND "joined_sim_time" <= {at_sim_time}'
    )


def _render_active_expr(at_sim_time: int) -> str:
    """The `active` column horizon-rendered at the inclusive truncation T.

    Args:
        at_sim_time: The inclusive truncation position T (ns).

    Returns:
        A `CASE ... AS "active"` SELECT expression: FALSE iff the record's
        physical deactivated_at is set and at-or-before T, TRUE otherwise —
        the physical `active` column itself is never read (mirrors
        state_at.py's horizon rendering, at an inclusive bound).
    """
    return (
        'CASE WHEN "_rec"."deactivated_at" IS NOT NULL'
        f' AND "_rec"."deactivated_at" <= {at_sim_time}'
        ' THEN FALSE ELSE TRUE END AS "active"'
    )


def _render_deactivated_at_expr(at_sim_time: int) -> str:
    """The `deactivated_at` column horizon-rendered at the inclusive T.

    Args:
        at_sim_time: The inclusive truncation position T (ns).

    Returns:
        A `CASE ... AS "deactivated_at"` SELECT expression: the physical
        value when at-or-before T, NULL otherwise (not yet deactivated as
        of T).
    """
    return (
        'CASE WHEN "_rec"."deactivated_at" IS NOT NULL'
        f' AND "_rec"."deactivated_at" <= {at_sim_time}'
        ' THEN "_rec"."deactivated_at" ELSE NULL END AS "deactivated_at"'
    )


def _build_ref_index_joins(
    sidecar: Sidecar,
    fork_path: str,
    target_kind: str,
    alias: str,
    value_expr: str,
    kind_expr: str | None,
    at_sim_time: int,
) -> tuple[list[str], str]:
    """Build the LEFT JOINs translating a reference onto one target kind's index.

    Resolves the reconstructed prop__<prop> value through the translated-site
    order in the `record_index` surface (`build_translation_relations`, step
    1 over the *truncated* target spine at T): the spine at T, then the spine
    at the emit's own tape's end (a record created after T renders its own
    index), then the recorded orphan index; NULL beside a NULL reference and
    beside one no relation holds (an unrecorded orphan). For an any-kind
    reference each join is further conditioned on the row's kind expression
    naming target_kind, so of the column's per-kind joins at most the one the
    row names matches.

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        target_kind: The referenced record kind.
        alias: The joins' SQL alias prefix; unique within the enclosing SELECT.
        value_expr: The reconstructed prop__<prop> SQL expression (the
            reference's as-of record_id, or NULL).
        kind_expr: The row's reconstructed ref_kind__<prop> SQL expression
            for an any-kind reference; None for a fixed one.
        at_sim_time: The inclusive truncation position T (ns).

    Returns:
        A 2-tuple (join_sqls, index_expr): the LEFT JOIN clauses (each with
        a leading space) and the first matched relation's record_index.

    Raises:
        SidecarStructureError: As `build_orphan_key_relation_sql`.
    """
    # The kind match folds into the join key rather than riding the ON as a
    # second conjunct: DuckDB plans a LEFT JOIN whose ON carries a
    # left-side-only predicate as a nested-loop join, while a single equality
    # keeps it a hash join. A row naming another kind (or none) gets a NULL
    # key, which joins nothing — the same rows match.
    join_key = value_expr
    if kind_expr is not None:
        kind_match = f"{kind_expr} = {sql_literal(target_kind)}"
        join_key = f"CASE WHEN {kind_match} THEN {value_expr} END"
    join_sqls: list[str] = []
    indexes: list[str] = []
    relations = build_translation_relations(
        sidecar,
        fork_path,
        target_kind,
        "record_index",
        physical_identity_relation_sql(
            fork_path, target_kind, "record_index", created_at_or_before=at_sim_time
        ),
    )
    for step, relation_sql in enumerate(relations, start=1):
        step_alias = f"{alias}__step{step}"
        join_sqls.append(
            f' LEFT JOIN ({relation_sql}) AS "{step_alias}"'
            f' ON "{step_alias}"."record_id" = {join_key}'
        )
        indexes.append(f'"{step_alias}"."record_index"')
    return join_sqls, f"COALESCE({', '.join(indexes)})"


def _build_ref_index(
    sidecar: Sidecar,
    fork_path: str,
    prop: str,
    prop_col: ColumnSpec,
    index_type: str,
    value_expr: str,
    kind_expr: str | None,
    at_sim_time: int,
) -> tuple[list[str], str]:
    """Build the `ref_index__<prop>` re-derivation JOINs and expression.

    A fixed reference joins its one `references` kind. An any-kind reference
    joins each kind of its `references_kinds`, each conditioned on the row's
    kind, and takes the index from the one that matches; an empty
    `references_kinds` gives a typed NULL and no join. Every kind a
    reference names has a records table in every emit (contract § Required
    tables, § References), so each join binds. Each kind's joins take the
    translated-site order (`_build_ref_index_joins`).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch fork_path.
        prop: The reference property's bare name (builds unique JOIN aliases).
        prop_col: The sibling prop__<prop> column's sidecar entry.
        index_type: The ref_index__<prop> column's sidecar-declared type.
        value_expr: The reconstructed prop__<prop> SQL expression.
        kind_expr: The reconstructed ref_kind__<prop> SQL expression for an
            any-kind reference; None for a fixed one.
        at_sim_time: The inclusive truncation position T (ns).

    Returns:
        A 2-tuple (join_sqls, ref_expr): the LEFT JOIN clauses and the
        `ref_index__<prop>` SELECT expression (the first answer of the
        order, or NULL).

    Raises:
        SidecarStructureError: index_type is not a type name, or as
            `build_orphan_key_relation_sql`.
    """
    if kind_expr is None:
        target_kind = prop_col.references
        assert target_kind is not None  # C1: a fixed ref_index__ sibling implies one
        return _build_ref_index_joins(
            sidecar,
            fork_path,
            target_kind,
            f"_ref_{prop}",
            value_expr,
            None,
            at_sim_time,
        )
    kinds = prop_col.references_kinds
    assert kinds is not None  # C1: an any-kind reference carries references_kinds
    if not kinds:
        return [], cast_to_declared_type("NULL", index_type, try_cast=True)
    join_sqls: list[str] = []
    matched: list[str] = []
    for target_kind in kinds:
        kind_joins, kind_index = _build_ref_index_joins(
            sidecar,
            fork_path,
            target_kind,
            f"_ref_{prop}__{target_kind}",
            value_expr,
            kind_expr,
            at_sim_time,
        )
        join_sqls.extend(kind_joins)
        matched.append(kind_index)
    return join_sqls, f"COALESCE({', '.join(matched)})"


def build_truncated_records_sql(
    sidecar: Sidecar,
    fork_path: str,
    kind: str,
    at_sim_time: int,
) -> str:
    """records__<kind> reconstructed as of T.

    One row per record with created_sim_time <= at_sim_time, filtered to
    fork_path. Columns are the physical table's shape with the declared
    deviations. slice_only columns are absent; the column-list deviation is
    mirrored by build_truncated_sidecar. last_mutation_sim_time is presented
    as the recorded trail — greatest(created_sim_time, the record's latest
    tracked history sim_time <= at_sim_time, deactivated_at when <=
    at_sim_time), read from build_recorded_trail_at_sql joined on record_id:
    the last recorded content change at T, never the physical value;
    membership activity is deliberately not a component. Otherwise:
    identity columns, record_index, origin and origin_number verbatim (the
    last two set once at creation, so a kept row holds at T its value at the
    slice); active / deactivated_at horizon-rendered; presentation_id
    verbatim; each prop__<p> of temporal_class constant verbatim, of class
    tracked reconstructed as of T and read as the column's
    sidecar-declared type (read_history_value: the codec round-trip; NULL
    where a corrupted history value does not parse as the declared type — the
    read never errors, the totality invariant). An any-kind reference's ref_kind__<p> is
    verbatim beside a constant or slice_only sibling; beside a tracked one
    the as-of `<kind>:<id>` history value is split at its first colon
    (split_any_kind_history_value) into ref_kind__<p> (the kind) and
    prop__<p> (the id, read likewise) — all three NULL for a NULL value; one
    with no colon is an id of the column's sole declared kind, and of no kind
    (so with a NULL index) when it declares several. Each ref_index__<name> is
    re-derived from the reconstructed reference by the translated-site order in the
    `record_index` surface (design doc § The truncated presenter) over its
    target kind — the sibling's `references` kind, or for an any-kind
    reference the kind the row's ref_kind__<name> names among its
    `references_kinds` (a typed NULL when that list is empty): the first of
    the truncated spine at T (the one-consistent-truncated-world rule), the
    spine at the emit's own tape's end (a record created after T renders its
    own index), and the index a corrupt run recorded for the orphaned id;
    NULL beside a NULL reference and beside one none of them holds. Each
    spine is read one row per record_id with the record's least
    record_index, so a row-duplicated target never repeats a referencing row
    and a conflicting key resolves to the least.
    At at_sim_time >= the sole branch's slice_at (read from the physical
    `sidecar` this builder receives) each tracked prop__<p>, its
    ref_kind__<p> and every ref_index__<p> are the row's own cells verbatim,
    with no history join and no re-derivation: the identity presentation in
    value, on every bundle.
    Every base-table read is schema-qualified and binds physical — the
    `main."records__<kind>"` self-read (see build_truncated_history_sql for
    why), and every cross-kind spine and history read too (see
    _spine_index_sql: an unqualified cross-read would bind a sibling
    CTE under the base_relations shadow wrap, and a kind-reference cycle
    would become a circular CTE graph).

    Args:
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from require_single_branch.
        kind: The record kind to reconstruct.
        at_sim_time: The inclusive truncation position T (ns); >= 0.

    Returns:
        A complete SELECT with the records table's column shape minus its
        slice_only columns, the last_mutation_sim_time column
        presenting the recorded trail.

    Raises:
        TableNotFoundError: records__<kind> is not in the sidecar.
        SidecarStructureError: A prop__ or ref_index__ column's declared type
            is not a type name, or the marker's orphan keys are malformed
            (`build_orphan_key_relation_sql`).
    """
    table_name = f"records__{kind}"
    cols = sidecar.columns(table_name)  # raises TableNotFoundError if absent
    fp_lit = sql_literal(fork_path)
    identity = at_sim_time >= branch_slice_at(sidecar, fork_path)

    select_parts: list[str] = []
    joins: list[str] = []
    prop_value_exprs: dict[str, str] = {}
    prop_kind_exprs: dict[str, str] = {}
    prop_cols: dict[str, ColumnSpec] = {}

    for col in cols:
        name = col.name
        if (
            name in _VERBATIM_IDENTITY_COLUMNS
            or name == "presentation_id"
            or name == "created_sim_time"
        ):
            select_parts.append(f'"_rec"."{name}"')
        elif name == "active":
            select_parts.append(_render_active_expr(at_sim_time))
        elif name == "deactivated_at":
            select_parts.append(_render_deactivated_at_expr(at_sim_time))
        elif name == "last_mutation_sim_time":
            trail_sql = build_recorded_trail_at_sql(fork_path, kind, at_sim_time)
            joins.append(
                f' LEFT JOIN ({trail_sql}) AS "_trail"'
                ' ON "_trail"."record_id" = "_rec"."record_id"'
            )
            select_parts.append('"_trail"."recorded_trail" AS "last_mutation_sim_time"')
        elif name.startswith(REF_KIND_PREFIX):
            prop = name[len(REF_KIND_PREFIX) :]
            select_parts.append(f'{prop_kind_exprs[prop]} AS "{name}"')
        elif name.startswith("ref_index__") and identity:
            select_parts.append(f'"_rec"."{name}"')
        elif name.startswith("ref_index__"):
            prop = name[len("ref_index__") :]
            ref_joins, ref_expr = _build_ref_index(
                sidecar,
                fork_path,
                prop,
                prop_cols[prop],
                col.type,
                prop_value_exprs[prop],
                prop_kind_exprs.get(prop),
                at_sim_time,
            )
            joins.extend(ref_joins)
            select_parts.append(f'{ref_expr} AS "{name}"')
        elif name.startswith("prop__"):
            prop = name[len("prop__") :]
            prop_cols[prop] = col
            if col.references_kind_column is not None:
                prop_kind_exprs[prop] = f'"_rec"."{col.references_kind_column}"'
            if is_slice_only(sidecar, kind, name):
                # Dropped from the projection, but its value may still be
                # needed to re-derive a ref_index__ sibling.
                prop_value_exprs[prop] = f'"_rec"."{name}"'
                continue
            if not identity and sidecar.temporal_class(table_name, name) == "tracked":
                join_sql, history_expr = build_history_asof_join(
                    fork_path, kind, prop, f"_h_{prop}", at_sim_time, inclusive=True
                )
                joins.append(join_sql)
                if col.references_kind_column is not None:
                    kind_expr, history_expr = split_any_kind_history_value(
                        history_expr, sole_declared_kind(col)
                    )
                    prop_kind_exprs[prop] = kind_expr
                value_expr = read_history_value(history_expr, col.type).expr
                select_parts.append(f'{value_expr} AS "{name}"')
                prop_value_exprs[prop] = value_expr
            else:  # constant, or any column of the identity presentation
                value_expr = f'"_rec"."{name}"'
                select_parts.append(value_expr)
                prop_value_exprs[prop] = value_expr

    select_sql = ", ".join(select_parts)
    joins_sql = "".join(joins)

    return (
        f"SELECT {select_sql}"
        f' FROM main."{table_name}" AS "_rec"'
        f"{joins_sql}"
        f' WHERE "_rec"."fork_path" = {fp_lit}'
        f' AND "_rec"."created_sim_time" <= {at_sim_time}'
    )


def _truncate_table_columns(sidecar: Sidecar, table: "TableSpec") -> "TableSpec":
    """Drop a records__<kind> table's slice_only columns.

    Every other table entry passes through unchanged. Shared by
    build_truncated_sidecar's per-table fold.

    Args:
        sidecar: The open emit's physical sidecar.
        table: One table entry from sidecar.tables().

    Returns:
        table unchanged, unless it is a records-category table with a
        resolvable kind, in which case a copy with its slice_only
        columns dropped.
    """
    if table.category != "records" or table.record_kind is None:
        return table
    kind = table.record_kind
    kept = tuple(
        col for col in table.columns if not is_slice_only(sidecar, kind, col.name)
    )
    if kept == table.columns:
        return table
    return replace(table, columns=kept)


def build_truncated_sidecar(sidecar: Sidecar) -> Sidecar:
    """The truncated tape's sidecar view.

    Identical to the physical sidecar except that each records__<kind>
    table entry's column list drops every temporal_class slice_only
    column — exactly the columns build_truncated_records_sql does not project
    (last_mutation_sim_time stays declared: the truncated relation
    presents it as the recorded trail). Every other table entry and every
    other sidecar field is unchanged — the three registries passed through
    verbatim, the branch's slice bound included,
    which is why no compile path under state may read a slice bound from
    the sidecar (a stated invariant of the compile indirection). Pure and
    T-independent: the dropped column set is a
    function of the declared schema, not of the truncation position.
    Column-list agreement with the relation builders is a stated invariant
    of the surface.

    Args:
        sidecar: The open emit's physical sidecar.

    Returns:
        A Sidecar describing the truncated tape; tier-2 state presents it
        over the already-open connection through the reader's public Emit
        composition (the truncated emit view).
    """
    new_tables = tuple(
        _truncate_table_columns(sidecar, table) for table in sidecar.tables()
    )
    presentation_keys_raw = sidecar.raw.get("presentation_keys")
    return Sidecar(
        raw=sidecar.raw,
        base_format_version=sidecar.base_format_version,
        branches=sidecar.branches(),
        tables=new_tables,
        runtime=sidecar.runtime(),
        pinned_ids=sidecar.pinned_ids(),
        enum_domains=sidecar.enum_domains(),
        types=sidecar.types(),
        lifecycles=sidecar.lifecycles(),
        engine_kinds=sidecar.engine_kinds(),
        presentation_keys_raw=(
            presentation_keys_raw if isinstance(presentation_keys_raw, dict) else None
        ),
        # Truncation projects columns, never rows — the physical row counts still hold.
        row_census=sidecar.row_census,
    )


@dataclass(frozen=True)
class TruncatedTape:
    """The emit as a producer slice at T would have written it.

    sidecar: the truncated sidecar view (`build_truncated_sidecar`), the
        column list every compile against the tape enumerates from.
    base_relations: physical base-table name -> `staged_reference(...)` of
        that table's truncated relation, one entry per base table the
        physical sidecar declares — history, every records__<kind>, every
        membership__<K>__<p> — so any compiled read of any base table
        resolves truncated (an fk hop, lookup, or elapsed correlation outside
        a shape's declared sources included).
    staged: one StagedRelation per base table, in sidecar table order
        (horizon = at_sim_time, single_read False), whose single statement
        creates it from the table's recipe (build_truncated_history_sql,
        build_truncated_records_sql, build_truncated_membership_sql).
        Whoever compiles against the tape registers `staged` on the emit
        that will run the compile (`Emit.register_staged`) before running
        any statement of it; the registration lives only while its horizon
        is held, so a compiled spec carries the relations it reads
        (`QuerySpec.staged`) and is registered again whenever it is run.
    at_sim_time: the inclusive truncation position T (ns).
    tape_end: the sole branch's slice_at when at_sim_time >= it (the
        presentation is the identity: a compile under it reads the bundle's
        own tape's end, so it renders cell sites and reconciles there); None
        below it (the presented cells are history-derived and nothing
        reconciles). Computed by `open_truncated_tape` from the physical
        sidecar; no compile under the tape reads a slice bound from the
        presented sidecar (the stated invariant).

    Pure data: the holder of the physical connection presents `sidecar` over
    it (the reader's `Emit` composition), registers `staged` on it, and wraps
    each compiled query with `base_relations`
    (`exporters.base_relations.shadow_base_relations`).
    """

    sidecar: Sidecar
    base_relations: Mapping[str, str]
    staged: tuple[StagedRelation, ...]
    at_sim_time: int
    tape_end: int | None


def open_truncated_tape(
    sidecar: Sidecar, fork_path: str, at_sim_time: int
) -> TruncatedTape:
    """Present the sole branch's tape truncated at T (inclusive).

    T at or beyond the branch's slice bound is the identity presentation in
    value on every bundle: every replacing relation then equals its physical
    table (tracked and ref_index__ cells verbatim), except
    that `last_mutation_sim_time` is the recorded trail (the physical value
    only when the producer holds the trail on every record). T below every
    data instant (a negative T included) is the empty tape: every replacing
    relation is empty.

    Still pure (no connection): the same (sidecar, fork_path, T) gives the
    same staged names, so two compiles at one horizon share every relation
    they both read.

    Args:
        sidecar: The physical sidecar.
        fork_path: The sole branch (`require_single_branch`).
        at_sim_time: The inclusive truncation position (ns).

    Returns:
        The TruncatedTape.
    """
    mapping: dict[str, str] = {}
    staged: list[StagedRelation] = []
    for table in sidecar.tables():
        relation = staged_relation(
            partial(
                _create_from,
                _truncated_relation_sql(sidecar, fork_path, table, at_sim_time),
            ),
            at_sim_time,
            False,
        )
        staged.append(relation)
        mapping[table.name] = staged_reference(relation)
    slice_at = branch_slice_at(sidecar, fork_path)
    return TruncatedTape(
        sidecar=build_truncated_sidecar(sidecar),
        base_relations=mapping,
        staged=tuple(staged),
        at_sim_time=at_sim_time,
        tape_end=slice_at if at_sim_time >= slice_at else None,
    )


def _truncated_relation_sql(
    sidecar: Sidecar, fork_path: str, table: TableSpec, at_sim_time: int
) -> str:
    """One base table's truncated-at-T recipe, by its category."""
    if table.category == "fixed":
        return build_truncated_history_sql(fork_path, at_sim_time)
    if table.category == "records":
        assert table.record_kind is not None  # C1: schema-required for records
        return build_truncated_records_sql(
            sidecar, fork_path, table.record_kind, at_sim_time
        )
    # "membership"
    assert table.record_kind is not None  # C1: schema-required
    assert table.property is not None  # C1: schema-required
    return build_truncated_membership_sql(
        sidecar, fork_path, table.record_kind, table.property, at_sim_time
    )


def _create_from(recipe: str, quoted_name: str) -> tuple[str, ...]:
    """The one statement staging `recipe` as the temp table `quoted_name`."""
    return (f"CREATE TEMP TABLE {quoted_name} AS {recipe}",)
