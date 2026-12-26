"""Base export engine: build_base_query_specs, export_base.

Base's counterpart to the source engine: resolves the election
(`exporters.election.resolve_election`), builds the base plan
(`exporters.base.plan.build_base_plan`), compiles one render per surviving kind
(`exporters.base.renders.build_base_render_sql`) at a single horizon, its copy
order's column tail only where the kind repeats a record_id
(`derivations.record_id_repeats`), guards every
elected self identity relation (`exporters.election.check_elected_key_unique`) and
reports every reference column rendering NULL
(`exporters.edge_render.report_unrenderable_references`), then every column
rendering an unreadable `history` value NULL
(`exporters.history_notice.report_uncastable_history_values`), then every key a
`json_keys` election names and no value has
(`exporters.json_keys.emit_unseen_json_keys`), before any writer runs, and
dispatches to the fmt-selected writer via the shared `write_query_specs`. Base
never uses the compile-indirection (`base_relations`) wrapping and
never requires a resolved anchor — unlike source, `anchor=None` renders
lifecycle timestamps as raw sim-time ns instead of raising.

Layer-direction invariant: imports the reader (TYPE_CHECKING only), the
derivations layer's single-branch guard and record_id repeat check, the
mode-neutral election module
(including its record-index / presentation-key horizon dispatchers
`_record_index_sql` / `_presentation_key_sql`, composing the self identity
relation the guard counts), the mode-neutral edge render module (the
`reference-unrenderable` report) and history notice module (the
`history-value-uncastable` report) and json_keys module (the
`json-key-unseen` report), the sibling base plan/renders modules,
config.models and anchor
(TYPE_CHECKING only where runtime use is not needed), and the mode-neutral
query_spec module. Never imports exporters.dimensional.* or
exporters.source.*.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.base.plan import BaseTableSpec
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.derivations.row_state_events import record_id_repeats
from fabulexa_forge.exporters.base.plan import build_base_plan, resolve_base_table_keys
from fabulexa_forge.exporters.base.references import resolve_base_references
from fabulexa_forge.exporters.base.renders import (
    build_base_render_sql,
    build_base_uncastable_sites,
    build_base_unrenderable_sites,
)
from fabulexa_forge.exporters.companion import (
    validate_overlay_tables,
    write_companion_artifacts,
)
from fabulexa_forge.exporters.edge_render import (
    UnrenderableSite,
    report_unrenderable_references,
)
from fabulexa_forge.exporters.election import (
    _presentation_key_sql,
    _record_index_sql,
    check_elected_key_unique,
    resolve_election,
)
from fabulexa_forge.exporters.history_notice import (
    UncastableSite,
    report_uncastable_history_values,
)
from fabulexa_forge.exporters.instant_formats import counted_instants
from fabulexa_forge.exporters.json_keys import (
    emit_unseen_json_keys,
    render_map_reads,
)
from fabulexa_forge.exporters.output_target import (
    fresh_output_target,
    refuse_existing_outputs,
)
from fabulexa_forge.exporters.query_spec import (
    QuerySpec,
    TableShape,
    declare_keys_active,
    keys_not_declarable_csv_notice,
    write_query_specs,
)
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX


def _resolve_horizon_ns(config: "ExportConfig", window: "Window | None") -> int | None:
    """Resolve the single reconstruction horizon a base compile renders at.

    Args:
        config: The validated export config (mode='base').
        window: The window to snapshot at, or None for a full or sliced
            export.

    Returns:
        `window.end_ns` when windowed; else `config.base.slice_at + 1` when
        `slice_at` is set; else None (the tape's end).
    """
    if window is not None:
        return window.end_ns
    if config.base is not None and config.base.slice_at is not None:
        return config.base.slice_at + 1
    return None


def _guard_context_label(base_label: str, window: "Window | None") -> str:
    """Suffix a guard's context label with the window display label, if any.

    Args:
        base_label: The table/column identity (e.g. `"orders.id"`).
        window: The active window, or None for a full/sliced export.

    Returns:
        `base_label`, suffixed `" (<window.label>)"` under an incremental
        invocation.
    """
    return base_label if window is None else f"{base_label} ({window.label})"


def _guard_self_identity(
    emit: "Emit",
    sidecar: "Sidecar",
    fork_path: str,
    table_spec: "BaseTableSpec",
    horizon_ns: int | None,
    window: "Window | None",
    notice_sink: "NoticeSink",
) -> None:
    """Guard one table's self identity relation, when its election is non-`record_id`.

    The self relation draws from the whole kind; on a marked bundle a broken
    one is an `elected-key-duplicate` notice (`check_elected_key_unique`).

    Args:
        emit: The open emit.
        sidecar: The open emit's sidecar.
        fork_path: The sole branch, from `require_single_branch`.
        table_spec: The resolved per-kind flat-output shape.
        horizon_ns: The render's horizon selection.
        window: The active window, or None for a full/sliced export.
        notice_sink: Receiver for the `elected-key-duplicate` notice.

    Raises:
        ElectedKeyDuplicate: The elected self identity is not a bijection on
            record_id over the kind, and the bundle is unmarked.
    """
    surface = table_spec.identity_surface
    if surface == "record_id":
        return
    relation_sql = (
        _record_index_sql(sidecar, fork_path, table_spec.kind, horizon_ns)
        if surface == "record_index"
        else _presentation_key_sql(sidecar, fork_path, table_spec.kind, horizon_ns)
    )
    id_out = table_spec.column_renames[surface]
    label = _guard_context_label(f"{table_spec.table_name}.{id_out}", window)
    check_elected_key_unique(
        emit, relation_sql, table_spec.kind, surface, label, notice_sink
    )


def build_base_query_specs(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor | None",
    window: "Window | None",
    notice_sink: "NoticeSink",
) -> list[QuerySpec]:
    """Compile the base plan to writer-ready QuerySpecs at one horizon.

    Base's counterpart to `build_source_query_specs`, and the entry point the
    incremental driver's `mode == 'base'` branch and the full-export CLI path both call.
    Resolves the election once (`resolve_election(sidecar, config.keys)`), builds the
    plan once (threading `notice_sink` and the resolved election), then one QuerySpec
    per surviving kind via `build_base_render_sql`. Immediately after composing each
    table's render SQL, guards the self identity relation when the kind's election is
    non-`record_id` (§ `_guard_self_identity`) before any writer runs, so a corrupted
    elected key fails the export with nothing written on an unmarked bundle and
    draws an `elected-key-duplicate` notice on a marked one. After every table
    compiles, counts each reference column whose rendering can reach NULL
    (`build_base_unrenderable_sites`, tables in plan order, columns in output
    order) and delivers one `reference-unrenderable` notice per column with a
    non-zero count (`report_unrenderable_references`), per compile — each
    window of an incremental run counts its own rows. Then, in the same order,
    counts each typed tracked column reconstructed at a horizon
    (`build_base_uncastable_sites`) and delivers one `history-value-uncastable`
    notice per column with a non-zero count
    (`report_uncastable_history_values`), then one `json-key-unseen` notice
    per table, column and key a `json_keys` election names and no value of
    the emit has (`emit_unseen_json_keys`), whatever the horizon. The
    horizon is `window.end_ns` when `window` is set (a per-window snapshot), else
    `config.base.slice_at + 1` when `slice_at` is set, else None (the
    tape's end). Every base spec is view-less; `write_mode` is `'create'`
    for a full or sliced export and `'replace'` for a windowed snapshot — exactly
    source's snapshot delivery.
    `base_relations` is not a parameter: base never uses the
    compile-indirection wrapping. When `config.base.declare_keys` is true,
    every spec's `keys` is resolved via `resolve_base_table_keys`
    (format-agnostic — resolved whatever `fmt`, and identically whether
    `window` is set or None); otherwise every spec's `keys` is None.

    Args:
        emit: The open emit.
        config: The validated export config (`mode='base'`).
        anchor: The resolved effective anchor, or None to emit raw sim-time
            ns. Not required — unlike source, base falls back to raw ns.
        window: The window to snapshot at, or None for a full or sliced
            export.
        notice_sink: Receiver for `slice-only-column-omitted`,
            `elected-key-duplicate`, `reference-unrenderable`,
            `history-value-uncastable` and `json-key-unseen` notices.

    Returns:
        One QuerySpec per surviving kind, in deterministic sidecar order.
        Every spec's `provenance`, `computed_docs`, `author_descriptions`, and
        `author_table_description` are copied verbatim from its
        `BaseTableSpec` (stamped at plan build), its `references` resolved
        over the whole plan (`resolve_base_references`); `kind_values` stays
        empty — base carries no kind-name-as-value column.

    Raises:
        ElectedKeyDuplicate: A corrupted elected key fails the uniqueness
            guard on some composed relation of an unmarked bundle.
        ElectionKindUnknown: A `keys` entry names a kind with no records
            table in the emit.
        ElectionPresentationUndeclared: A kind elects presentation_id
            without a presentation_keys claim.
        ExportError: A base business rule fails (rename resolution or
            collision).
        DateParseSourceColumn: A `date_parse` key does not resolve to a
            declared VARCHAR column.
        PresentationKeysInvalidError: `declare_keys` is true, or some
            kind elects presentation_id, and the sidecar's
            `presentation_keys` block is present and incoherent.
        SidecarStructureError: The marker's orphan keys are malformed.
        RenderKeyIsInstantColumn: A `render` key does not name an
            instant-carrying structural column of the records category.
        TableNotFoundError: A declared `records__<kind>` table is absent.
        TemporalRenderRequiresAnchor: A `render` entry elects a rendering and
            no anchor resolved.
    """
    sidecar = emit.sidecar
    fork_path = require_single_branch(sidecar)
    election = resolve_election(sidecar, config.keys)
    plan = build_base_plan(
        sidecar, config.base, notice_sink, election=election, anchor=anchor
    )

    horizon_ns = _resolve_horizon_ns(config, window)
    write_mode: Literal["create", "replace"] = (
        "replace" if window is not None else "create"
    )
    declare_keys = declare_keys_active(config)
    references = resolve_base_references(plan)

    specs: list[QuerySpec] = []
    sites: list[UnrenderableSite] = []
    uncastable_sites: list[UncastableSite] = []
    for table_spec in plan.tables:
        sql = build_base_render_sql(
            sidecar,
            fork_path,
            table_spec,
            anchor,
            horizon_ns,
            copied=record_id_repeats(emit, fork_path, table_spec.kind),
        )
        _guard_self_identity(
            emit, sidecar, fork_path, table_spec, horizon_ns, window, notice_sink
        )
        sites.extend(
            build_base_unrenderable_sites(sidecar, fork_path, table_spec, horizon_ns)
        )
        uncastable_sites.extend(
            build_base_uncastable_sites(sidecar, fork_path, table_spec, horizon_ns)
        )
        specs.append(
            QuerySpec(
                table_name=table_spec.table_name,
                parts=(sql,),
                write_mode=write_mode,
                shape=TableShape(
                    form="every_record", start=None, end=None, selected=False
                ),
                keys=(
                    resolve_base_table_keys(sidecar, table_spec)
                    if declare_keys
                    else None
                ),
                provenance=table_spec.provenance,
                computed_docs=table_spec.computed_docs,
                author_descriptions=table_spec.author_descriptions,
                author_table_description=table_spec.description,
                references=references[table_spec.table_name],
                counted_instants=counted_instants(
                    (table_spec.column_renames.get(source, source), election)
                    for source, election in table_spec.render
                ),
            )
        )
    report_unrenderable_references(emit, sites, notice_sink)
    report_uncastable_history_values(emit, fork_path, uncastable_sites, notice_sink)
    emit_unseen_json_keys(
        emit,
        [
            read
            for table_spec in plan.tables
            for read in render_map_reads(
                sidecar,
                table_spec.table_name,
                f"{RECORDS_TABLE_PREFIX}{table_spec.kind}",
                table_spec.render,
            )
        ],
        notice_sink,
    )
    return specs


def export_base(
    emit: "Emit",
    config: "ExportConfig",
    out: "Path",
    fmt: Literal["csv", "duckdb"],
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    overlay: "ReadmeOverlay | None",
) -> "ExportReport":
    """
    Run the base exporter and write the flat projection.

    Builds the full-export base query specs (window=None, so the horizon is
    `config.base.slice_at + 1` when set, else the tape's end). Immediately
    after compiling — before any write — validates `overlay`'s `table:`
    slots against the compiled plan's output tables when `overlay` is
    present. Dispatches to the fmt-selected writer via the shared
    `write_query_specs` — mirroring `export_source`, minus the anchor
    requirement. When `config.base.declare_keys` is true and `fmt == 'csv'`,
    emits `keys_not_declarable_csv_notice()` to `notice_sink` once, before
    any data is written — CSV carries no constraint surface, so the
    DuckDB-only declaration is dropped for this invocation. Writes the
    companion README + manifest after data delivery and returns the report.
    The target follows the one rule of `exporters.output_target`: checked
    before the compile and again with every table name, written whole or not
    at all.

    Args:
        emit: The open emit.
        config: The validated export config (mode='base').
        out: Output target — a directory receiving one <table>.csv per output
            table (fmt='csv'), or the .duckdb file path to create
            or add to (fmt='duckdb').
        fmt: Output format; the CLI constrains the raw string before this
            point.
        anchor: The resolved effective anchor, or None. Base does NOT require
            one — None renders lifecycle timestamps as raw sim-time ns.
        notice_sink: Receiver for plan notices (slice-only-column-omitted,
            keys-not-declarable-csv).
        overlay: The parsed README overlay, or None.

    Returns:
        The invocation's `ExportReport`: one `TableReport` per output table
        (0-row tables are still emitted, never dropped).

    Raises:
        OutputTargetExists: Under csv a file, under duckdb a table, that this
            export writes already exists.
        ExportError: The single-branch guard or a base business rule fails.
        ReadmeOverlayUnknownTable: `overlay` names a table the compiled plan
            does not produce.
        ExportRuntimeError: A writer fails, or the companion artifacts fail
            to write.
        PresentationKeysInvalidError: `declare_keys` is true and the
            sidecar's `presentation_keys` block is present and incoherent.
        TableNotFoundError: A declared `records__<kind>` table is absent.
    """
    refuse_existing_outputs(out, (), config.mode, fmt)
    specs = build_base_query_specs(emit, config, anchor, None, notice_sink)
    table_names = [spec.table_name for spec in specs]
    if overlay is not None:
        validate_overlay_tables(overlay, table_names)
    if declare_keys_active(config) and fmt == "csv":
        notice_sink(keys_not_declarable_csv_notice())
    with fresh_output_target(out, table_names, config.mode, fmt):
        report = write_query_specs(emit, specs, out, fmt)
        write_companion_artifacts(emit, config, fmt, anchor, report, overlay, out, None)
    return report
