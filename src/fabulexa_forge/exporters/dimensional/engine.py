"""Dimensional export engine: QuerySpec, build_query_specs, export_dimensional.

Compiles each table declaration into a deterministic QuerySpec by:
1. Enforcing the SingleBranch guard.
2. Validating each table against business rules.
3. Building the grain SQL for each table.

Supports: records (type1 + type2), history_point, history_interval, membership,
journey grains; from, correlation, derived (ordinal/value_map/timestamp/scd_window),
null, fk column modes.

Resolves the election once (`exporters.election.resolve_election`) and
threads it to `resolve_table` and `build_grain_sql`. Immediately after
composing each table's SQL, guards every FK column whose resolved surface is
non-`record_id` (§ `_guard_fk_columns`), recomputing the same resolved
surface `resolve_table` already gated (`resolve_fk_surface` is pure, so the
two computations cannot disagree), before any writer runs. After each compile
it counts every fk column's `reference-unrenderable` rows (§
`_unrenderable_fk_sites`, the same recompute posture) and reports them, then
does the same for every column rendering an unreadable `history` value NULL
(`history-value-uncastable`, § `_uncastable_sites`), and on a marked bundle for
every column rendering NULL a value its election cannot publish
(`duration-not-whole`, `bool-text-unmatched`, § `_unpublishable_sites`).

Each table compiles from its resolution (`validation.resolve_table`): on a
bundle `corrupt` marked, the resolved declaration without the columns the
bundle lacks, narrowed to no row when its predicate names one, and no spec at
all for a table whose key it lacks — every downstream consumer (fk compile,
the fk guard, references, the companion artifacts, the windowed delta) sees
the resolution, never the configured declaration.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor, TemporalRender
    from fabulexa_forge.config.models import (
        ColumnDecl,
        ExportConfig,
        SourceDecl,
        TableDecl,
    )
    from fabulexa_forge.derivations import TruncatedTape
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import Notice, NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.config.models import (
    DimensionalConfig,
    scd_window_bound,
    scd_window_render,
)
from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.derivations.guard import branch_slice_at
from fabulexa_forge.derivations.properties import read_history_value
from fabulexa_forge.derivations.unreadable_history import typed_tracked_columns
from fabulexa_forge.exporters.base_relations import (
    apply_base_relations,
    wrap_site_counts,
)
from fabulexa_forge.exporters.companion import (
    validate_overlay_tables,
    write_companion_artifacts,
)
from fabulexa_forge.exporters.date_dimension import (
    check_date_refs_in_range,
    compile_date_dimension_spec,
    stage_guarded_specs,
)
from fabulexa_forge.exporters.dimensional.columns import (
    HISTORY_TEXT_COLUMN,
    election_source,
    is_untyped_history_value,
    json_keys_reads,
    partial_derivation,
    resolve_carried_source_column,
    untyped_value_read,
)
from fabulexa_forge.exporters.dimensional.fk import (
    build_fk_expr,
    check_fk_target_is_dim,
)
from fabulexa_forge.exporters.dimensional.grains import (
    build_grain_count_sql,
    build_grain_sql,
)
from fabulexa_forge.exporters.dimensional.populations import (
    dim_identity_relation_at_end_sql,
    resolve_fk_surface,
)
from fabulexa_forge.exporters.dimensional.references import (
    resolve_dimensional_references,
)
from fabulexa_forge.exporters.dimensional.scd import (
    build_scd2_unpublishable_count_sql,
    build_scd2_unreadable_count_sql,
)
from fabulexa_forge.exporters.dimensional.shapes import dimensional_shape
from fabulexa_forge.exporters.dimensional.validation import (
    TableResolution,
    check_instant_formats,
    resolve_table,
)
from fabulexa_forge.exporters.dimensional.windowing import (
    resolve_upsert_delivery,
    window_delivery_class,
)
from fabulexa_forge.exporters.edge_render import (
    UnrenderableSite,
    report_unrenderable_references,
)
from fabulexa_forge.exporters.election import (
    check_elected_key_unique,
    resolve_election,
)
from fabulexa_forge.exporters.history_notice import (
    UncastableSite,
    report_uncastable_history_values,
    unreadable_at_condition,
)
from fabulexa_forge.exporters.horizon import compose_window_delta_sql
from fabulexa_forge.exporters.instant_formats import counted_instants
from fabulexa_forge.exporters.json_keys import emit_unseen_json_keys
from fabulexa_forge.exporters.output_target import (
    fresh_output_target,
    full_export_files,
    refuse_existing_outputs,
)
from fabulexa_forge.exporters.partial_elections import (
    UnpublishableSite,
    on_unpublishable,
    partial_source_type,
    report_unpublishable_values,
    unpublishable_sql,
)
from fabulexa_forge.exporters.query_spec import (
    QuerySpec,
    with_staged_reads,
    write_query_specs,
)
from fabulexa_forge.exporters.selection_spine import matching_no_row_sql
from fabulexa_forge.exporters.supplements import (
    check_supplement_sources_not_outputs,
    compile_supplement_specs,
)
from fabulexa_forge.notices import record_notice
from fabulexa_forge.reader.documentation import ColumnDoc

__all__ = ["QuerySpec", "build_query_specs", "export_dimensional"]


def _guard_fk_columns(
    emit: "Emit",
    sidecar: "Sidecar",
    fork_path: str,
    table_decl: "TableDecl",
    config: DimensionalConfig,
    election: "Election",
    notice_sink: "NoticeSink",
) -> None:
    """Guard every non-`record_id` fk column's composed relation on one table.

    Recomputes the same resolved surface `resolve_table` already gated for
    this table (`resolve_fk_surface` is pure, so the two computations agree
    by construction — sprint contracts § 5's recompute-not-thread posture)
    and guards the destination kind's identity relation — the relation the
    FK render joins (through `least_key_relation_sql`), which is also the
    destination dim's own key relation. On a marked bundle a broken relation
    is an `elected-key-duplicate` notice.

    Args:
        emit: The open emit.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        table_decl: The output table declaration whose fk columns to guard.
        config: The dimensional config.
        election: The resolved election.
        notice_sink: Receiver for the `elected-key-duplicate` notices.

    Raises:
        ElectedKeyDuplicate: A guarded fk relation is not a bijection on
            record_id, and the bundle is unmarked.
    """
    for col_decl in table_decl.columns:
        if col_decl.fk is None:
            continue
        target_table_decl = check_fk_target_is_dim(col_decl, table_decl, config)
        target_kind = target_table_decl.source.kind
        resolved_surface = resolve_fk_surface(
            election, target_kind, col_decl.fk.target_key
        )
        if resolved_surface == "record_id":
            continue
        relation_sql = dim_identity_relation_at_end_sql(
            sidecar, fork_path, target_kind, resolved_surface
        )
        check_elected_key_unique(
            emit,
            relation_sql,
            target_kind,
            resolved_surface,
            f"{table_decl.name}.{col_decl.name}",
            notice_sink,
        )


def _unrenderable_fk_sites(
    resolution: TableResolution,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: DimensionalConfig,
    election: "Election",
) -> tuple[UnrenderableSite, ...]:
    """One `reference-unrenderable` site per fk column that can render step 5.

    Recomputes each fk column's render (`build_fk_expr` is pure, so its
    predicate binds the compiled table's joins by alias) and counts the
    table's output rows on which its `unrenderable` predicate holds
    (`build_grain_count_sql`). A predicate that is the literal `FALSE` (a
    `record_id` surface, a records-row hop's `record_index` cell) gives no
    site; a table narrowed to no row, and a type-2 table (no fk column),
    give none.

    Args:
        resolution: The table's resolution (its resolved declaration).
        sidecar: The compile's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch.
        config: The dimensional config.
        election: The resolved election.

    Returns:
        The sites, column order, each `count_parts` unwrapped.
    """
    table_decl = resolution.table_decl
    if resolution.matches_no_row or table_decl.scd == "type2":
        return ()
    sites: list[UnrenderableSite] = []
    for col_decl in table_decl.columns:
        if col_decl.fk is None:
            continue
        destination = check_fk_target_is_dim(col_decl, table_decl, config)
        target_kind = destination.source.kind
        surface = resolve_fk_surface(election, target_kind, col_decl.fk.target_key)
        render = build_fk_expr(
            col_decl=col_decl,
            table_decl=table_decl,
            source_grain=table_decl.source.grain,
            anchor_kind=table_decl.source.kind,
            destination=destination,
            sidecar=sidecar,
            resolved_surface=surface,
        )
        if render.unrenderable == "FALSE":
            continue
        sites.append(
            UnrenderableSite(
                table=table_decl.name,
                column=col_decl.name,
                surfaces={target_kind: surface},
                target_kinds=(target_kind,),
                column_type=render.column_type,
                count_parts=build_grain_count_sql(
                    table_decl,
                    resolution.source_table_name,
                    sidecar,
                    anchor,
                    fork_path,
                    config,
                    election,
                    render.unrenderable,
                ),
            )
        )
    return tuple(sites)


def _history_backed_column(
    table_decl: "TableDecl", col_decl: "ColumnDecl"
) -> str | None:
    """The records column whose `history` value an output column may render.

    Args:
        table_decl: The output table declaration.
        col_decl: One of its columns.

    Returns:
        On the records grain, the column's own source: the one it carries
        (`resolve_carried_source_column`) or an `elapsed` end bound. On a
        history grain, its property's column for a column that carries
        `value` or an `elapsed` whose end bound or correlation is `value`.
        None otherwise.
    """
    source = table_decl.source
    elapsed = None if col_decl.derived is None else col_decl.derived.elapsed
    read = (
        resolve_carried_source_column(col_decl)
        if elapsed is None
        else elapsed.end_source
    )
    if source.grain == "records":
        return read
    if source.grain not in ("history_point", "history_interval"):
        return None
    correlated = elapsed is not None and elapsed.correlate_on == "value"
    return f"prop__{source.property}" if read == "value" or correlated else None


def _uncastable_sites(
    resolution: TableResolution,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: DimensionalConfig,
    election: "Election",
    reconcile_at: int | None,
    reconstructed_at: int | None,
) -> tuple[UncastableSite, ...]:
    """One `history-value-uncastable` site per column that renders a typed
    tracked property read from `history`.

    Each counts the table's output rows whose own value cannot be read: a
    type-2 table's version rows (`build_scd2_unreadable_count_sql`); a
    history grain's rows, by the `history` text behind `value`
    (`HISTORY_TEXT_COLUMN`), for a column carrying `value` or an `elapsed`
    whose end bound or correlation is `value`, by what the column's election
    reads where a corrupt run dropped the property (`untyped_value_read`); and,
    when the records cells are themselves reconstructed
    (`reconstructed_at`), a records table's rows by the record's value at
    that instant. A table narrowed to no row gives none.

    Args:
        resolution: The table's resolution (its resolved declaration).
        sidecar: The compile's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch.
        config: The dimensional config.
        election: The resolved election.
        reconcile_at: As `_compile_tables`.
        reconstructed_at: As `_compile_tables`.

    Returns:
        The sites, column order, each `count_parts` unwrapped.
    """
    if resolution.matches_no_row:
        return ()
    table_decl = resolution.table_decl
    source = table_decl.source
    typed = typed_tracked_columns(sidecar, source.kind)
    untyped = is_untyped_history_value(source, sidecar, "value")
    history_text = f'"_grain"."{HISTORY_TEXT_COLUMN}"'
    sites: list[UncastableSite] = []
    for col_decl in table_decl.columns:
        src = _history_backed_column(table_decl, col_decl)
        if src is None:
            continue
        untyped_read = untyped_value_read(col_decl, history_text) if untyped else None
        if untyped_read is None and src not in typed:
            continue
        prop = src[len("prop__") :]
        read_as = typed[src].type if untyped_read is None else untyped_read.read_as
        if table_decl.scd == "type2":
            count_parts: tuple[str, ...] = (
                build_scd2_unreadable_count_sql(
                    table_decl,
                    resolution.source_table_name,
                    sidecar,
                    fork_path,
                    src,
                    read_as,
                    reconcile_at=reconcile_at,
                ),
            )
        else:
            if untyped_read is not None:
                unreadable = untyped_read.unreadable
            elif source.grain != "records":
                unreadable = read_history_value(history_text, read_as).unreadable
            elif reconstructed_at is not None:
                unreadable = unreadable_at_condition(
                    sidecar, fork_path, source.kind, prop, reconstructed_at, "_grain"
                )
            else:
                continue
            count_parts = build_grain_count_sql(
                table_decl,
                resolution.source_table_name,
                sidecar,
                anchor,
                fork_path,
                config,
                election,
                unreadable,
            )
        sites.append(
            UncastableSite(
                table=table_decl.name,
                column=col_decl.name,
                kind=source.kind,
                property_name=prop,
                read_as=read_as,
                column_dropped=untyped_read is not None,
                count_parts=count_parts,
            )
        )
    return tuple(sites)


def _payload_label(source: "SourceDecl", column: str) -> str:
    """A grain's payload column, as a notice names it.

    Args:
        source: The table's grain source.
        column: The grain-surface column (`prop__<p>`, `elem__<f>`, or a history
            grain's `value`).

    Returns:
        `<kind>.<property>`; `<kind>.<property>.<field>` for an element field.
    """
    if column.startswith("prop__"):
        return f"{source.kind}.{column.removeprefix('prop__')}"
    owner = f"{source.kind}.{source.property}"
    if column.startswith("elem__"):
        return f"{owner}.{column.removeprefix('elem__')}"
    return owner


def _unpublishable_sites(
    resolution: TableResolution,
    sidecar: "Sidecar",
    anchor: "EffectiveAnchor | None",
    fork_path: str,
    config: DimensionalConfig,
    election: "Election",
    reconcile_at: int | None,
) -> tuple[UnpublishableSite, ...]:
    """One site per `derived: duration` (`duration-not-whole`) or `bool_parse`
    (`bool-text-unmatched`) column, on a marked bundle.

    Each counts the table's output rows whose own value the election cannot
    publish: a type-2 table's version rows
    (`build_scd2_unpublishable_count_sql`), any other table's grain rows. An
    unreadable text is NULL on both, so it is no such row.

    Args:
        resolution: The table's resolution (its resolved declaration).
        sidecar: The compile's sidecar.
        anchor: The resolved EffectiveAnchor, or None.
        fork_path: The sole branch.
        config: The dimensional config.
        election: The resolved election.
        reconcile_at: As `_compile_tables`.

    Returns:
        The sites, column order, each `count_parts` unwrapped; none on an
        unmarked bundle, which refuses such a value, nor for a table narrowed
        to no row.
    """
    table_decl = resolution.table_decl
    partials = [
        (col_decl.name, *read)
        for col_decl in table_decl.columns
        if (read := partial_derivation(col_decl)) is not None
    ]
    if (
        not partials
        or resolution.matches_no_row
        or on_unpublishable(sidecar) == "error"
    ):
        return ()
    sites: list[UnpublishableSite] = []
    for name, source_column, partial_election in partials:
        if table_decl.scd == "type2":
            count_parts: tuple[str, ...] = (
                build_scd2_unpublishable_count_sql(
                    table_decl,
                    resolution.source_table_name,
                    sidecar,
                    fork_path,
                    source_column,
                    partial_election,
                    reconcile_at=reconcile_at,
                ),
            )
        else:
            source_expr, _ = election_source(
                table_decl,
                sidecar,
                "_grain",
                source_column,
                partial_source_type(partial_election),
            )
            count_parts = build_grain_count_sql(
                table_decl,
                resolution.source_table_name,
                sidecar,
                anchor,
                fork_path,
                config,
                election,
                unpublishable_sql(source_expr, partial_election),
            )
        sites.append(
            UnpublishableSite(
                table=table_decl.name,
                column=name,
                source=_payload_label(table_decl.source, source_column),
                election=partial_election,
                column_dropped=is_untyped_history_value(
                    table_decl.source, sidecar, source_column
                ),
                count_parts=count_parts,
            )
        )
    return tuple(sites)


@dataclass(frozen=True)
class _CompiledTable:
    """One table's full-export compile.

    Attributes:
        resolution: The table's resolution.
        spec: Its QuerySpec.
        sites: Its fk columns' `reference-unrenderable` sites, each
            `count_parts` wrapped as `spec.parts` are.
        uncastable_sites: Its `history-value-uncastable` sites, wrapped
            likewise.
        unpublishable_sites: Its `duration-not-whole` and `bool-text-unmatched`
            sites, wrapped likewise.
    """

    resolution: TableResolution
    spec: QuerySpec
    sites: tuple[UnrenderableSite, ...]
    uncastable_sites: tuple[UncastableSite, ...]
    unpublishable_sites: tuple[UnpublishableSite, ...]


def _table_author_descriptions(table_decl: "TableDecl") -> "Mapping[str, str]":
    """One table's `author_descriptions`, keyed by the entry's own output name.

    Every column entry mode (`from`, `derived`, `null`, `fk`, `correlation`,
    `lookup`) may carry a `description` — the entry's own `name` is already
    the output name, so no rename translation applies (dimensional has no
    `descriptions`-key gate).

    Args:
        table_decl: The table declaration.

    Returns:
        Output column name -> author-supplied prose, `columns` declaration
        order; empty when no entry carries a `description`.
    """
    return {
        col_decl.name: col_decl.description
        for col_decl in table_decl.columns
        if col_decl.description is not None
    }


def _selected_table_decls(
    config: DimensionalConfig, tables: "Collection[str] | None"
) -> "list[TableDecl]":
    """The declared tables `tables` selects, in declaration order.

    Shared by `build_query_specs`' full-export loop and
    `_build_windowed_query_specs`' delivery-class classification, so the two
    can never disagree on which declarations a selection compiles.

    Args:
        config: The dimensional config.
        tables: The caller's selection, or None for every declared table.

    Returns:
        `config.tables` filtered to the selection, declaration order
        preserved; every declared table when `tables` is None.
    """
    if tables is None:
        return list(config.tables)
    return [table_decl for table_decl in config.tables if table_decl.name in tables]


def _table_window_bounds(
    table_decl: "TableDecl",
) -> "Mapping[str, Literal['valid_from', 'valid_to']]":
    """The table's bound-shape `date_ref` column -> bound map, declaration order.

    One entry per column whose `date_ref.scd_window` is set, valued with
    that bound; no entry otherwise. Pure. Every key here is also a
    `references` key pointing at `dim_date`
    (`resolve_dimensional_references`).

    Args:
        table_decl: The output table declaration.

    Returns:
        Output column name -> "valid_from" | "valid_to"; empty when the
        table declares no bound-shape `date_ref`.
    """
    bounds: dict[str, Literal["valid_from", "valid_to"]] = {}
    for col_decl in table_decl.columns:
        if col_decl.date_ref is not None and col_decl.date_ref.scd_window is not None:
            bounds[col_decl.name] = col_decl.date_ref.scd_window
    return bounds


_ELAPSED_DESCRIPTION = "Time from the matching event to this one."
"""A `derived: elapsed` column's description."""

_SCD_WINDOW_DESCRIPTIONS: "Mapping[Literal['valid_from', 'valid_to'], str]" = {
    "valid_from": "When this version took effect.",
    "valid_to": "When this version stopped being current; NULL while it is.",
}
"""A `derived: scd_window` column's description, by the bound it carries."""


def _computed_column_doc(
    col_decl: "ColumnDecl", table_decl: "TableDecl", config: DimensionalConfig
) -> ColumnDoc | None:
    """Forge's description of one computed column, or None for any other mode.

    A window bound's unit is the raw instant's `ns`; the companion dictionary
    drops it where the column is rendered as anything but an integer.

    Args:
        col_decl: The output column declaration.
        table_decl: The table declaring it.
        config: The dimensional config (fk resolution).

    Returns:
        The description and unit, origin "forge", of an `fk`,
        `derived: ordinal`, `derived: elapsed` or `derived: scd_window`
        column; None for every other mode.
    """
    if col_decl.fk is not None:
        dim = check_fk_target_is_dim(col_decl, table_decl, config).name
        return ColumnDoc(
            description=(
                f"Which `{dim}` this row belongs to; NULL when there is none in"
                " that table."
            ),
            unit=None,
            origin="forge",
        )
    derived = col_decl.derived
    if derived is None:
        return None
    if derived.ordinal is not None:
        return ColumnDoc(
            description=(
                f"Position of the row within its `{derived.ordinal.partition_by}`,"
                f" from 1, in `{derived.ordinal.order_by}` order."
            ),
            unit=None,
            origin="forge",
        )
    if derived.elapsed is not None:
        return ColumnDoc(
            description=_ELAPSED_DESCRIPTION,
            unit=derived.elapsed.unit,
            origin="forge",
        )
    bound = scd_window_bound(derived.scd_window)
    if bound is None:
        return None
    return ColumnDoc(
        description=_SCD_WINDOW_DESCRIPTIONS[bound], unit="ns", origin="forge"
    )


def _table_computed_docs(
    table_decl: "TableDecl", config: DimensionalConfig
) -> "Mapping[str, ColumnDoc]":
    """The table's computed column -> forge-authored doc map, declaration order.

    One entry per `fk`, `derived: ordinal`, `derived: elapsed` and
    `derived: scd_window` column, origin "forge"; no entry for any other mode.

    Args:
        table_decl: The output table declaration.
        config: The dimensional config (fk resolution).

    Returns:
        Output column name -> ColumnDoc; empty when the table computes none.
    """
    docs: dict[str, ColumnDoc] = {}
    for col_decl in table_decl.columns:
        column_doc = _computed_column_doc(col_decl, table_decl, config)
        if column_doc is not None:
            docs[col_decl.name] = column_doc
    return docs


def _table_counted_instants(table_decl: "TableDecl") -> "dict[str, TemporalRender]":
    """The table's columns that carry an instant as a whole number by election:
    a `derived: timestamp`, a `scd_window` or a `lookup` with `as`.

    Args:
        table_decl: The output table declaration.

    Returns:
        Output column -> its epoch format or the raw count.
    """
    formats: list[tuple[str, TemporalRender | None]] = []
    for col_decl in table_decl.columns:
        if col_decl.lookup is not None:
            formats.append((col_decl.name, col_decl.lookup.as_))
        elif col_decl.derived is not None:
            derived = col_decl.derived
            if derived.timestamp is not None:
                formats.append((col_decl.name, derived.timestamp.as_))
            elif derived.scd_window is not None:
                formats.append((col_decl.name, scd_window_render(derived.scd_window)))
    return counted_instants(formats)


def build_query_specs(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None",
    window: "Window | None",
    notice_sink: "NoticeSink",
    base_relations: "Mapping[str, str] | None",
    *,
    election: "Election | None" = None,
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """Compile table declarations; optionally windowed; optionally a selection.

    window=None is the full-export contract (no parameter default —
    full-export call sites pass None explicitly). With a window: the horizon
    compile. Opens the truncated tape at `window.end_ns - 1` and at
    `window.start_ns - 1` (the empty tape below the first data instant),
    runs this same full-export compile over each — the tape's sidecar view
    for column enumeration, its `base_relations` for every base read — and
    returns, per compiled table in declaration order, one QuerySpec by the
    table's static delivery class (`windowing.window_delivery_class`): a
    'snapshot' table's end-horizon query with write_mode 'replace';
    otherwise the multiset difference `end EXCEPT ALL start`, ordered by
    every projected column, with write_mode 'append' or 'upsert' and, for
    'upsert', the table's key as `upsert_key`. `KeyColumnsStable` and
    `ReservedTableName` are always-on rules run by `resolve_table` inside
    every full-export compile — every horizon and the one-shot path alike —
    not windowed-only gates; before returning, the WindowKeyDuplicate guard
    (`windowing.resolve_upsert_delivery`) runs over every compiled 'upsert'
    table's end-horizon relation — on a marked bundle a repeated key
    delivers that table's window as 'snapshot' with a `window-key-duplicate`
    notice instead of refusing. Each
    horizon compile is the full-export compile over the same config and the
    same sidecar, so its plan notices are the end horizon's: they reach the
    sink once, from the end horizon; the start horizon's are asserted a
    subset of them and dropped. `base_relations` must be None under a
    window — the tape supplies the mapping.

    `tables` narrows the compile to the named declarations: per-table
    compile, WindowKeyDuplicate and the fk-edge guard run for selected
    tables only; every declaration remains visible to resolution. None
    compiles every declared table — the full-export and incremental-driver
    contract. No parameter default: every caller states its selection (the
    two whole-shape callers pass None).

    New behavior: SliceOnlyColumnRefused runs always-on over every
    config-referenced source-column resolution; LookupColumnSafety keys on
    temporal_class: constant;
    PredicateValueDeclared refuses a predicate value that does not cast to
    its column's type or lies outside its declared domain
    (`check_predicate_value`, every `where`, `fk.where` and `other_where`).
    Resolves the
    election once (`resolve_election(sidecar, config.keys)` by
    `ExportConfig.keys`-holding callers, or the all-default election when
    `election=None`), threads it to `resolve_table` and `build_grain_sql`
    for every table, then guards every non-`record_id` fk relation
    (§ `_guard_fk_columns`) before returning. After the compile (the
    one-shot or a tier-2 ask's, or a window's end horizon) it delivers one
    `reference-unrenderable` notice per fk column whose rows render NULL by
    step 5 of the translated-site order (`report_unrenderable_references`
    over `_unrenderable_fk_sites`; sprint decision 16: each compile counts
    its own rows), then one `history-value-uncastable` notice per column
    rendering an unreadable `history` value NULL
    (`report_uncastable_history_values` over `_uncastable_sites`), then, on a
    marked bundle, one `duration-not-whole` or `bool-text-unmatched` notice per
    column rendering NULL a value its election cannot publish
    (`report_unpublishable_values` over
    `_unpublishable_sites`), then one `json-key-unseen` notice per table, column and
    key a `json_keys` column names and no value of the whole emit has
    (`emit_unseen_json_keys`).

    Args:
        emit: The open emit (trunk-only; sole branch).
        config: The validated dimensional config.
        anchor: The resolved EffectiveAnchor, or None for raw sim_time.
        window: The half-open window to compile, or None for the full export.
        notice_sink: Receiver for plan notices.
        base_relations: Physical base-table name -> replacing relation (a complete
            SELECT). When given, every base-table read in the compiled plan
            resolves through the mapping via one name-shadowing CTE per mapped
            name wrapped around each compiled query (never a textual prefix — a
            compiled query may already open with its own WITH); unmapped names
            fall back to the physical table. None compiles byte-identically to
            the pre-parameter surface. Must be None under a window. Either
            way the full-export compile reconciles its SCD-2 closing versions
            at the sidecar's branch `slice_at` (the one-shot's tape's end); a
            tier-2 `state(T)` compiles through `build_tape_query_specs`,
            which reconciles at its tape's `tape_end`.
        election: The resolved election, or None to resolve the all-default
            election internally (every kind elects record_id — the
            caller has no `keys` block to thread, or is an election-free
            internal/test caller). Callers that hold `ExportConfig.keys`
            (`export_dimensional`, the incremental driver, tier-2 shaped
            playback) resolve and pass it.
        tables: The declared names to compile, or None for every table.
            Every name must be declared — an undeclared name is a
            programming error, not an author-config refusal.

    Returns:
        One QuerySpec per compiled table, in declaration order. Each spec's
        `provenance` is `build_grain_sql`'s fifth element, stamped
        verbatim; `kind_values` stays empty — dimensional has no
        kind-name-as-value output column. `author_descriptions` is stamped
        from the table's column entries (§ `_table_author_descriptions`),
        keyed by each entry's own output name. `shape` is stamped from
        `dimensional_shape`. `references` is stamped from
        `resolve_dimensional_references` once every table is resolved;
        `window_bounds` from
        `_table_window_bounds(table_decl)`; `computed_docs` from
        `_table_computed_docs(table_decl, config)`. The windowed compile
        derives its specs from the full compile through
        `dataclasses.replace` and so carries all four unchanged.

    Raises:
        ExportError: An always-on business rule fails (including
            `KeyColumnsStable` and `ReservedTableName`, run by
            `resolve_table` for every horizon and the one-shot path
            alike); or, under a window on an unmarked bundle,
            WindowKeyDuplicate (`windowing.py`). No other windowed-only
            refusal exists.
        ValueError: window is set and base_relations is not None.
        ElectedKeyDuplicate: A corrupted elected key fails the uniqueness
            guard on some fk relation of an unmarked bundle.
        SidecarStructureError: The marker's orphan keys are malformed.
        ElectionPresentationUndeclared: An fk column resolves
            presentation_id on a destination kind with no presentation_keys
            claim.
        ElectionDimKeyDisagrees: An fk column inherits a non-default
            surface the destination dim's declared key does not project.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            absent or out of enum (non-conformant emit).
    """
    sidecar = emit.sidecar
    fork_path = require_single_branch(sidecar)
    resolved_election = (
        election if election is not None else resolve_election(sidecar, None)
    )
    _assert_tables_declared(config, tables)
    if window is not None:
        if base_relations is not None:
            raise ValueError("base_relations must be None under a window")
        return _build_windowed_query_specs(
            emit, config, anchor, window, notice_sink, resolved_election, tables
        )
    return _build_full_query_specs(
        emit,
        config,
        anchor,
        notice_sink,
        base_relations,
        fork_path,
        branch_slice_at(sidecar, fork_path),
        None,
        resolved_election,
        tables,
    )


def build_tape_query_specs(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None",
    tape: "TruncatedTape",
    notice_sink: "NoticeSink",
    *,
    election: "Election",
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The full-export compile over an opened truncated tape (tier-2 `state(T)`).

    `build_query_specs`' full-export compile (window None) against the tape's
    sidecar view (`emit.with_sidecar(tape.sidecar)`), every base read
    resolved through `tape.base_relations`, its SCD-2 closing versions
    reconciled at `tape.tape_end` — the tape's end at or past `slice_at`,
    None below it (sprint decision 5: no closing version in an earlier
    state), never a bound read from the presented sidecar.

    Args:
        emit: The open physical emit.
        config: The validated dimensional config.
        anchor: The resolved EffectiveAnchor, or None.
        tape: The truncated tape at T (`open_truncated_tape`).
        notice_sink: Receiver for plan notices.
        election: The resolved election.
        tables: The declared names to compile, or None for every table.

    Returns:
        One QuerySpec per compiled table, declaration order, write_mode
        'create', its `staged` led by the tape's relations it reads
        (`with_staged_reads`).

    Raises:
        ExportError: As `build_query_specs`' full-export compile.
    """
    _assert_tables_declared(config, tables)
    return [
        with_staged_reads(spec, tape.staged)
        for spec in _build_full_query_specs(
            emit.with_sidecar(tape.sidecar),
            config,
            anchor,
            notice_sink,
            tape.base_relations,
            require_single_branch(tape.sidecar),
            tape.tape_end,
            _reconstructed_at(tape),
            election,
            tables,
        )
    ]


def _reconstructed_at(tape: "TruncatedTape") -> int | None:
    """The instant the tape's records cells are reconstructed from `history`
    at, or None where they are the emit's own (at or past `slice_at`)."""
    return tape.at_sim_time if tape.tape_end is None else None


def _assert_tables_declared(
    config: DimensionalConfig, tables: "Collection[str] | None"
) -> None:
    """Assert every selected name is a declared table (a programming error)."""
    if tables is not None:
        declared = {table_decl.name for table_decl in config.tables}
        assert declared.issuperset(tables), (
            f"tables selects undeclared name(s): {sorted(set(tables) - declared)}"
        )


def _build_full_query_specs(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    base_relations: "Mapping[str, str] | None",
    fork_path: str,
    reconcile_at: int | None,
    reconstructed_at: int | None,
    election: "Election",
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The full-export compile's specs, its notices reported (`_compile_tables`,
    then `_report_sites`).

    Args:
        emit: The open emit (or its truncated view).
        config: The validated dimensional config.
        anchor: The resolved EffectiveAnchor, or None.
        notice_sink: Receiver for plan notices.
        base_relations: Physical base-table name -> replacing relation, or None.
        fork_path: The sole branch.
        reconcile_at: The tape's end SCD-2 closing versions reconcile at, or
            None for none.
        reconstructed_at: As `_compile_tables`.
        election: The resolved election.
        tables: The declared names to compile, or None for every table.

    Returns:
        One QuerySpec per compiled table, declaration order.
    """
    compiled = _compile_tables(
        emit,
        config,
        anchor,
        notice_sink,
        base_relations,
        fork_path,
        reconcile_at,
        reconstructed_at,
        election,
        tables,
    )
    _report_sites(emit, fork_path, compiled, notice_sink)
    return [table.spec for table in compiled]


def _report_sites(
    emit: "Emit",
    fork_path: str,
    compiled: "Sequence[_CompiledTable]",
    notice_sink: "NoticeSink",
) -> None:
    """Report one compile's sites: every `reference-unrenderable` notice, then
    every `history-value-uncastable` one, then every `duration-not-whole`
    and `bool-text-unmatched` one, then every `json-key-unseen` one, each in table then
    column order.

    Args:
        emit: The open emit.
        fork_path: The sole branch.
        compiled: The compile's tables, declaration order.
        notice_sink: Receiver for the notices.
    """
    report_unrenderable_references(
        emit, [site for table in compiled for site in table.sites], notice_sink
    )
    report_uncastable_history_values(
        emit,
        fork_path,
        [site for table in compiled for site in table.uncastable_sites],
        notice_sink,
    )
    report_unpublishable_values(
        emit,
        [site for table in compiled for site in table.unpublishable_sites],
        notice_sink,
    )
    emit_unseen_json_keys(
        emit,
        [
            read
            for table in compiled
            for read in json_keys_reads(
                table.resolution.table_decl,
                table.resolution.source_table_name,
                emit.sidecar,
            )
        ],
        notice_sink,
    )


def _compile_tables(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    base_relations: "Mapping[str, str] | None",
    fork_path: str,
    reconcile_at: int | None,
    reconstructed_at: int | None,
    election: "Election",
    tables: "Collection[str] | None",
) -> "list[_CompiledTable]":
    """The full-export compile: each selected table's resolution, spec and sites.

    First every column that ships a marked instant without a format is refused
    at once (`check_instant_formats`). Then per selected declaration, in
    declaration order: `resolve_table` (every
    business rule; on a marked bundle the absent-column notices); an omitted
    table compiles to nothing; any other compiles its resolved declaration
    (`build_grain_sql`), narrowed by `matching_no_row_sql` when its predicate
    names an absent column, wrapped by `base_relations`, its fk relations
    guarded, its spec stamped from the resolved declaration, and its fk
    columns' `reference-unrenderable` sites (`_unrenderable_fk_sites`) and
    its `history-value-uncastable` (`_uncastable_sites`) and
    `duration-not-whole` / `bool-text-unmatched` (`_unpublishable_sites`) sites
    wrapped by
    `base_relations` too. Every spec's references are stamped last, over the
    whole compile (`_with_references`). The caller reports the sites.

    Args:
        emit: The open emit.
        config: The validated dimensional config.
        anchor: The resolved EffectiveAnchor, or None.
        notice_sink: Receiver for plan notices.
        base_relations: Physical base-table name -> replacing relation, or None.
        fork_path: The sole branch.
        reconcile_at: The tape's end SCD-2 closing versions reconcile at
            (`build_grain_sql`), or None for none.
        reconstructed_at: The inclusive instant the records cells the compile
            reads are reconstructed from `history` at, or None when they are
            the emit's own.
        election: The resolved election.
        tables: The declared names to compile, or None for every table.

    Returns:
        One _CompiledTable per compiled table, declaration order.
    """
    sidecar = emit.sidecar
    selected = _selected_table_decls(config, tables)
    check_instant_formats(selected, sidecar, anchor)
    wrap = partial(apply_base_relations, base_relations=base_relations)
    compiled: list[_CompiledTable] = []
    for configured in selected:
        resolution = resolve_table(
            configured,
            config,
            sidecar,
            notice_sink,
            anchor=anchor,
            election=election,
        )
        if resolution.omitted:
            continue
        table_decl = resolution.table_decl
        parts, provenance = build_grain_sql(
            table_decl,
            resolution.source_table_name,
            sidecar,
            anchor,
            fork_path,
            config,
            election=election,
            reconcile_at=reconcile_at,
        )
        if resolution.matches_no_row:
            parts = tuple(matching_no_row_sql(part) for part in parts)
        parts = tuple(map(wrap, parts))
        _guard_fk_columns(
            emit, sidecar, fork_path, table_decl, config, election, notice_sink
        )
        spec = QuerySpec(
            table_name=table_decl.name,
            parts=parts,
            write_mode="create",
            shape=dimensional_shape(table_decl, resolution.matches_no_row),
            provenance=provenance,
            author_descriptions=_table_author_descriptions(table_decl),
            author_table_description=table_decl.description,
            window_bounds=_table_window_bounds(table_decl),
            computed_docs=_table_computed_docs(table_decl, config),
            counted_instants=_table_counted_instants(table_decl),
        )
        sites = _unrenderable_fk_sites(
            resolution, sidecar, anchor, fork_path, config, election
        )
        uncastable_sites = _uncastable_sites(
            resolution,
            sidecar,
            anchor,
            fork_path,
            config,
            election,
            reconcile_at,
            reconstructed_at,
        )
        unpublishable_sites = _unpublishable_sites(
            resolution, sidecar, anchor, fork_path, config, election, reconcile_at
        )
        compiled.append(
            _CompiledTable(
                resolution,
                spec,
                wrap_site_counts(sites, wrap),
                wrap_site_counts(uncastable_sites, wrap),
                wrap_site_counts(unpublishable_sites, wrap),
            )
        )
    return _with_references(compiled, election)


def _with_references(
    compiled: "Sequence[_CompiledTable]", election: "Election"
) -> "list[_CompiledTable]":
    """One compile's tables, each spec's `references` stamped.

    Runs over the whole compile: a dimension may be declared after a fact
    that names it, and an fk's key column is the resolved dimension's. An fk
    to a dimension the compile does not hold has no reference.

    Args:
        compiled: The compile's tables, declaration order.
        election: The resolved election.

    Returns:
        The same tables, same order.
    """
    declarations = [table.resolution.table_decl for table in compiled]
    dimensions = {decl.name: decl for decl in declarations if decl.role == "dim"}
    return [
        replace(
            table,
            spec=replace(
                table.spec,
                references=resolve_dimensional_references(
                    table.resolution.table_decl, dimensions, election
                ),
            ),
        )
        for table in compiled
    ]


def _compile_horizon(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None",
    at_sim_time: int,
    notice_sink: "NoticeSink",
    election: "Election",
    tables: "Collection[str] | None",
) -> "list[_CompiledTable]":
    """The full-export compile over the truncated tape at one horizon.

    Opens the tape at `at_sim_time`, registers its staged relations on `emit`
    (`Emit.register_staged`), and runs the full-export compile
    (`_compile_tables`, every base read through `tape.base_relations`, SCD-2
    closing versions at `tape.tape_end`: None below `slice_at`, so a window
    ending at or before it carries none) over its sidecar view — the query
    `build_query_specs(..., tape.base_relations, ...)` compiles.

    Args:
        emit: The open physical emit.
        config: The validated dimensional config.
        anchor: The resolved EffectiveAnchor, or None.
        at_sim_time: The inclusive truncation position (ns).
        notice_sink: Receiver for plan notices.
        election: The resolved election.
        tables: The declared names to compile, or None for every table.

    Returns:
        One _CompiledTable per compiled table, declaration order, its spec
        and sites wrapped, the spec's `staged` the tape's relations it reads
        (`with_staged_reads`).
    """
    sidecar = emit.sidecar
    tape = open_truncated_tape(sidecar, require_single_branch(sidecar), at_sim_time)
    emit.register_staged(tape.staged)
    return [
        replace(table, spec=with_staged_reads(table.spec, tape.staged))
        for table in _compile_tables(
            emit.with_sidecar(tape.sidecar),
            config,
            anchor,
            notice_sink,
            tape.base_relations,
            require_single_branch(tape.sidecar),
            tape.tape_end,
            _reconstructed_at(tape),
            election,
            tables,
        )
    ]


def _build_windowed_query_specs(
    emit: "Emit",
    config: DimensionalConfig,
    anchor: "EffectiveAnchor | None",
    window: "Window",
    notice_sink: "NoticeSink",
    election: "Election",
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The horizon compile (§ `build_query_specs`, window set), over a selection.

    Classifies each configured declaration first (`window_delivery_class`
    refuses an invalid one under its own rule before any compile runs). Opens
    the end horizon (`window.end_ns - 1`) always, through
    `_compile_horizon` (the full-export compile over the truncated tape,
    each query read through its staged relations), and classifies the tables it
    compiled (`window_delivery_class` over each resolved declaration, so a
    marked bundle's omitted columns and tables are absent from the delta too)
    after reporting its sites to `notice_sink` (`_report_sites`; the start
    horizon's are never counted);
    opens the start horizon (`window.start_ns - 1`) only when some compiled
    table's class is 'upsert' or 'append'. Pairs start specs with the end's by
    table name. No static rule runs here: `check_key_columns_stable` and
    `check_reserved_table_name` are `resolve_table`'s, run by every
    horizon's full-export compile.

    Args:
        emit: The open physical emit.
        config: The validated dimensional config.
        anchor: The resolved EffectiveAnchor, or None.
        window: The half-open window to compile.
        notice_sink: Receiver for the end horizon's plan notices (the start
            horizon's, the same set, are dropped).
        election: The resolved election.
        tables: The declared names to compile, or None for every table
            (already validated by the caller — `build_query_specs` asserts).

    Returns:
        One QuerySpec per compiled table, declaration order; 'snapshot'
        tables — and an 'upsert' table whose end-horizon key repeats on a
        marked bundle (`resolve_upsert_delivery`, one `window-key-duplicate`
        notice) — carry the end-horizon parts with write_mode 'replace', every
        other the `end EXCEPT ALL start` delta part by part (a journey's
        parts are its lifecycles at both horizons, so no row of one part
        meets another's) with write_mode 'append' / 'upsert' (+
        `upsert_key`), its `staged` both horizons' relations it reads.

    Raises:
        ExportError: WindowKeyDuplicate on a compiled 'upsert' table of an
            unmarked bundle; any refusal the horizon compiles raise.
    """
    sidecar = emit.sidecar
    # Classification's own refusals of an invalid configured declaration come
    # before any compile's, on every bundle; the classes that drive delivery
    # are the resolved declarations', below.
    for configured in _selected_table_decls(config, tables):
        window_delivery_class(configured, config, sidecar)
    end_notices: list[Notice] = []
    end_compiled = _compile_horizon(
        emit,
        config,
        anchor,
        window.end_ns - 1,
        partial(record_notice, end_notices, notice_sink),
        election,
        tables,
    )
    _report_sites(emit, require_single_branch(sidecar), end_compiled, notice_sink)
    classes = [
        window_delivery_class(table.resolution.table_decl, config, sidecar)
        for table in end_compiled
    ]
    delta_bearing = any(delivery in ("upsert", "append") for delivery in classes)

    start_specs: dict[str, QuerySpec] | None = None
    if delta_bearing:
        start_notices: list[Notice] = []
        start_specs = {
            table.spec.table_name: table.spec
            for table in _compile_horizon(
                emit,
                config,
                anchor,
                window.start_ns - 1,
                start_notices.append,
                election,
                tables,
            )
        }
        if not set(start_notices) <= set(end_notices):
            # An explicit raise, not `assert`: the guard must survive `python -O`.
            raise AssertionError("the start horizon's notices are the end horizon's")

    specs: list[QuerySpec] = []
    for end_table, delivery in zip(end_compiled, classes, strict=True):
        table_decl = end_table.resolution.table_decl
        end_spec = end_table.spec
        if delivery == "upsert":
            delivery = resolve_upsert_delivery(
                emit, table_decl, end_spec, window, notice_sink
            )
        if delivery == "snapshot":
            specs.append(replace(end_spec, write_mode="replace"))
            continue
        assert start_specs is not None
        start_spec = start_specs[end_spec.table_name]
        specs.append(
            replace(
                end_spec,
                parts=tuple(
                    compose_window_delta_sql(
                        end_part, start_part, [col.name for col in table_decl.columns]
                    )
                    for end_part, start_part in zip(
                        end_spec.parts, start_spec.parts, strict=True
                    )
                ),
                write_mode=delivery,
                upsert_key=tuple(table_decl.key) if delivery == "upsert" else None,
                staged=tuple(dict.fromkeys(end_spec.staged + start_spec.staged)),
            )
        )
    return specs


def export_dimensional(
    emit: "Emit",
    config: "ExportConfig",
    out: "Path",
    fmt: Literal["csv", "duckdb"],
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    overlay: "ReadmeOverlay | None",
    supplements: "Sequence[ResolvedSupplement]",
) -> "ExportReport":
    """Run the dimensional exporter and write the star schema.

    Resolves the election from `config.keys` and builds the QuerySpecs
    (threading notice_sink and the resolved election to the compile). After
    the plan compile and before any write, in order:
    1. Compiles the generated calendar (`compile_date_dimension_spec(config
       .date_dimension, write_mode='create')`) when `config.date_dimension`
       is present, else no calendar spec.
    2. Compiles the supplement specs (`compile_supplement_specs(...,
       write_mode='create')`).
    3. Runs `check_supplement_sources_not_outputs` over every file this
       invocation writes — plan names + the calendar's name + supplement
       names, so `dim_date.csv` joins the source-is-output list — (an empty
       removed-directory set — a full export removes nothing).
    4. Validates `overlay`'s `table:` slots against the same union when
       `overlay` is present — so `table: dim_date` is a valid slot.
    5. Stages every guarded part (`stage_guarded_specs`) and runs
       `check_date_refs_in_range(emit, specs, config.date_dimension)` over
       them as the last pre-write gate, when `config.date_dimension` is
       present: the writers read the staged rows, so each fact query runs
       once.
    The calendar spec is appended after the declared tables and before the
    supplement specs, so `write_query_specs` writes declared tables, then
    `dim_date`, then supplements — all three flow through the same write
    dispatch and companion write. Dispatches by `fmt` to the matching writer,
    handing it the open `emit` (the writer materializes each spec through
    `Emit.query_typed`), then writes the companion README + manifest and
    returns the report. The target follows the one rule of
    `exporters.output_target`: checked before the compile and again with every
    table name, written whole or not at all.

    Args:
        emit: The open emit.
        config: The validated export config (mode='dimensional').
        out: The output target — interpreted by `fmt`: a **directory** that
            receives one `<table>.csv` per declared table (`fmt='csv'`), or the
            **`.duckdb` file path** to create or add to (`fmt='duckdb'`). The
            two writers' output shapes (one file per table vs. one file holding
            every table) are the reason `out` is a directory for CSV and a file
            for DuckDB.
        fmt: Output format. The CLI constrains the raw `--fmt` string to
            `{'csv','duckdb'}` before this is reached (see `cmd_export`).
        anchor: The resolved EffectiveAnchor, or None for raw sim_time integers.
        notice_sink: Receiver for plan notices.
        overlay: The parsed README overlay, or None.
        supplements: The resolved supplements, empty when the config
            declares none.

    Returns:
        The invocation's `ExportReport`: one `TableReport` per declared table
        (but a table a marked bundle omits, `resolve_table`), then `dim_date`
        when `config.date_dimension` is present, then one per supplement, in
        declaration order (`0` row count for a table whose grain resolved to
        no rows; such a table is still emitted — empty
        typed DuckDB table or header-only CSV — never dropped). Both writers
        obey this rule identically.

    Raises:
        OutputTargetExists: Under csv a file, under duckdb a table, that this
            export writes already exists.
        ExportError: Branch guard or a business rule fails; a supplement
            name collides with a reserved bookkeeping table name.
        TemporalRenderRequiresAnchor: A supplement TIMESTAMPTZ column with
            no resolved anchor.
        SupplementValueInvalid: A supplement cell does not cast to its
            declared type.
        SupplementSourceIsOutput: A file supplement's resolved source is a
            file this invocation writes; the target rule refuses first a source
            at the `.duckdb` path (ExportRuntimeError) or at a CSV companion
            path (OutputTargetExists).
        ReadmeOverlayUnknownTable: `overlay` names a table the compiled plan
            does not produce.
        DateRefOutOfRange: A `date_ref` value lies outside the declared
            `date_dimension` range.
        ExportRuntimeError: `out` exists and is not a DuckDB file
            (fmt='duckdb'), a writer fails, or the companion artifacts fail
            to write.
        TemporalClassUnavailableError: Non-conformant temporal pair.
    """
    assert config.dimensional is not None
    refuse_existing_outputs(out, (), config.mode, fmt)
    election = resolve_election(emit.sidecar, config.keys)
    specs = build_query_specs(
        emit,
        config.dimensional,
        anchor,
        None,
        notice_sink,
        base_relations=None,
        election=election,
        tables=None,
    )
    calendar_specs = (
        [compile_date_dimension_spec(config.date_dimension, write_mode="create")]
        if config.date_dimension is not None
        else []
    )
    supplement_specs = compile_supplement_specs(
        emit, supplements, anchor, write_mode="create"
    )
    all_names = (
        [spec.table_name for spec in specs]
        + [spec.table_name for spec in calendar_specs]
        + [spec.table_name for spec in supplement_specs]
    )
    check_supplement_sources_not_outputs(
        supplements, full_export_files(out, all_names, config.mode, fmt), ()
    )
    if overlay is not None:
        validate_overlay_tables(overlay, all_names)
    if config.date_dimension is not None:
        specs = stage_guarded_specs(specs)
        check_date_refs_in_range(emit, specs, config.date_dimension)
    with fresh_output_target(out, all_names, config.mode, fmt):
        report = write_query_specs(
            emit, [*specs, *calendar_specs, *supplement_specs], out, fmt
        )
        write_companion_artifacts(emit, config, fmt, anchor, report, overlay, out, None)
    return report
