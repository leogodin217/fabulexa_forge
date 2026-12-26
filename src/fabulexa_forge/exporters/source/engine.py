"""Source export engine: build_source_query_specs, export_source.

Plan and compile are split (§ 1): `export_source` resolves the election
(`exporters.election.resolve_election`) and builds the source plan
(`exporters.source.plan.build_source_plan`), then
`build_source_query_specs(plan, window)` is a pure, connection-free compile:
one `QuerySpec` per plan unit
(`exporters.source.renders.build_state_render_sql` /
`build_junction_render_sql`, `exporters.source.events.build_event_log_sql`),
tables in plan order, the event log last. Full export (`window is None`)
tags every spec `write_mode='create'`. The horizon compile
(`build_source_horizon_specs`) runs that same compile at one truncated-tape
position, every base read shadowed by the tape's relations — shaped
`state(T)` calls it directly, the windowed compile
(`build_windowed_source_query_specs`) at a window's end, tagging `state` /
`junction` `replace` and the event log `append` (§ Incremental composition).

Layer-direction invariant: imports the reader (TYPE_CHECKING only), the
mode-neutral election module (`resolve_election`), the mode-neutral edge
render module (`report_unrenderable_references`), the mode-neutral history
notice module (`report_uncastable_history_values`), the mode-neutral json_keys
module (`emit_unseen_json_keys`), the sibling source
plan/renders/events/elected_keys modules, config.models, anchor, and notices
(TYPE_CHECKING only where runtime use is not needed), errors, and the
mode-neutral query_spec module. Never imports exporters.dimensional.* or
exporters.streaming.*.
"""

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ColumnReference, ExportReport
    from fabulexa_forge.exporters.source.events import SourceEventLogPlan
    from fabulexa_forge.incremental.windows import Window
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import Sidecar

from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.errors import SourceAnchorRequired
from fabulexa_forge.exporters.base_relations import (
    shadow_base_relations,
    wrap_site_counts,
)
from fabulexa_forge.exporters.companion import (
    validate_overlay_tables,
    write_companion_artifacts,
)
from fabulexa_forge.exporters.edge_render import (
    UnrenderableSite,
    report_unrenderable_references,
)
from fabulexa_forge.exporters.election import Election, resolve_election
from fabulexa_forge.exporters.history_notice import (
    UncastableSite,
    report_uncastable_history_values,
)
from fabulexa_forge.exporters.horizon import WindowDelivery
from fabulexa_forge.exporters.instant_formats import counted_instants
from fabulexa_forge.exporters.json_keys import (
    JsonKeysRead,
    emit_unseen_json_keys,
    render_map_reads,
)
from fabulexa_forge.exporters.output_target import (
    fresh_output_target,
    refuse_existing_outputs,
)
from fabulexa_forge.exporters.partial_elections import (
    UnpublishableSite,
    report_unpublishable_values,
)
from fabulexa_forge.exporters.query_spec import (
    CountedChange,
    QuerySpec,
    TableShape,
    declare_keys_active,
    keys_not_declarable_csv_notice,
    register_spec_staging,
    with_staged_reads,
    write_query_specs,
)
from fabulexa_forge.exporters.source.elected_keys import check_source_elected_keys
from fabulexa_forge.exporters.source.events import (
    SourceEventLogPlan,
    build_event_log_sql,
    build_event_log_unrenderable_sites,
    build_event_log_window_sql,
)
from fabulexa_forge.exporters.source.plan import (
    _ELEM_PREFIX,
    SourceJunctionTablePlan,
    SourcePlan,
    SourceStateTablePlan,
    build_source_plan,
)
from fabulexa_forge.exporters.source.references import (
    resolve_source_references,
    selects_rows,
)
from fabulexa_forge.exporters.source.renders import (
    build_junction_render_sql,
    build_junction_unrenderable_sites,
    build_state_render_sql,
    build_state_uncastable_sites,
    build_state_unrenderable_sites,
    build_table_unpublishable_sites,
)
from fabulexa_forge.exporters.source.shapes import source_shape
from fabulexa_forge.reader.records_columns import PROP_PREFIX, RECORDS_TABLE_PREFIX

_ANCHOR_REQUIRED_MESSAGE = (
    "source export renders wallclock timestamps and requires a resolved anchor:"
    " the emit declares no runtime block; supply rebase.base_date/timezone or"
    " --base-date/--timezone"
)


def require_source_anchor(anchor: "EffectiveAnchor | None") -> "EffectiveAnchor":
    """Refuse a None anchor resolution for a source invocation.

    `build_source_plan` requires a resolved `EffectiveAnchor` (source has no
    base-mode raw-ns fallback); every caller of it — `export_source`, the
    incremental driver's source branch — checks here first, so the refusal
    is worded identically everywhere it can occur.

    Args:
        anchor: The caller's resolved effective anchor, or None.

    Returns:
        `anchor`, narrowed to non-None.

    Raises:
        SourceAnchorRequired: `anchor` is None.
    """
    if anchor is None:
        raise SourceAnchorRequired(_ANCHOR_REQUIRED_MESSAGE)
    return anchor


def _compile_table_spec(
    sidecar: "Sidecar",
    fork_path: str,
    unit: "SourceStateTablePlan | SourceJunctionTablePlan",
    anchor: "EffectiveAnchor",
    cell_sites: bool,
    references: "Mapping[str, tuple[ColumnReference, ...]]",
) -> QuerySpec:
    """Compile one `tables[]` plan unit to its full-export QuerySpec.

    Args:
        sidecar: The plan's sidecar.
        fork_path: The sole branch.
        unit: The resolved state or junction table unit.
        anchor: The resolved wallclock anchor.
        cell_sites: As `build_source_query_specs`.
        references: The unit's references (`resolve_source_references`).

    Returns:
        The compiled spec, `write_mode='create'`. `keys` is the unit's
        declared keys for a `state` table (`None` when `declare_keys` is
        off); always `None` for a `junction` table (it declares no keys).
        `provenance`, `author_descriptions`, and `author_table_description`
        are copied verbatim from the plan unit (stamped at plan build);
        `kind_values` stays empty — neither table shape carries a
        kind-name-as-value column. `shape` is the unit's (`source_shape`).
    """
    columns = dict(unit.columns)
    if isinstance(unit, SourceStateTablePlan):
        sql = build_state_render_sql(
            sidecar, fork_path, unit, anchor, cell_sites=cell_sites
        )
        keys = unit.keys
    else:
        sql = build_junction_render_sql(sidecar, fork_path, unit, anchor)
        keys = None
    return QuerySpec(
        table_name=unit.name,
        parts=(sql,),
        write_mode="create",
        shape=source_shape(unit),
        keys=keys,
        provenance=unit.provenance,
        author_descriptions=unit.author_descriptions,
        author_table_description=unit.description,
        references=references,
        counted_instants=counted_instants(
            (columns[source], election) for source, election in unit.render
        ),
    )


def _counted_changes(log: "SourceEventLogPlan") -> tuple[CountedChange, ...]:
    """The dates a log's `changes` carry as whole numbers, each once.

    Args:
        log: The resolved log, its sources' agreed `render` set.

    Returns:
        One entry per (item type, `changes` key), source then audited order.
    """
    found = (
        CountedChange(source.item_type, name, render)
        for source in log.sources
        for name, render in counted_instants(
            (dict(source.audited_properties)[bare], election)
            for bare, election in source.render
        ).items()
    )
    return tuple(dict.fromkeys(found))


def build_source_query_specs(
    plan: SourcePlan, *, cell_sites: bool = True
) -> tuple[QuerySpec, ...]:
    """
    Compile the plan to one full-export QuerySpec per output table.

    Connection-free and pure: every resolution already ran at
    `build_source_plan`, so this composes SQL only. The horizon compile
    (`build_source_horizon_specs`) runs this same compile over a truncated
    tape with `cell_sites` False, the event log's SQL then kept from a start
    instant.

    Args:
        plan: The resolved source plan.
        cell_sites: True (the one-shot export) renders a state table's
            reference columns from the records row's own cells at the tape's
            end; False (the horizon compile) renders them as translated
            sites under the truncation's shadow.

    Returns:
        One spec per output table, declared order; the event log last, its
        `staged` the log's arms (`EventLogSql.staged`), which whoever runs it
        registers on its emit first (`register_spec_staging`). The log's
        `keys` is its plan unit's — `PRIMARY KEY (id)` under
        `declare_keys`, else None. Every spec's `provenance` and
        `kind_values` are copied verbatim from their plan unit, and its
        `references` resolved over the whole plan
        (`resolve_source_references`); the log's
        `author_descriptions` stays the QuerySpec default (empty) — the
        events surface declares no `descriptions` field. The log's
        `shape` has the `change_log` form — the only construction site
        anywhere that states it — and is `selected` when any of its sources
        selects records; its `author_table_description` stays the QuerySpec
        default (None) — no config surface exists for it.
    """
    references = resolve_source_references(plan)
    specs = [
        _compile_table_spec(
            plan.sidecar,
            plan.fork_path,
            unit,
            plan.anchor,
            cell_sites,
            references[unit.name],
        )
        for unit in plan.tables
    ]
    if plan.events is not None:
        log = build_event_log_sql(
            plan.sidecar, plan.fork_path, plan.events, plan.anchor
        )
        specs.append(
            QuerySpec(
                table_name=plan.events.name,
                parts=(log.sql,),
                staged=(log.staged,),
                write_mode="create",
                shape=TableShape(
                    form="change_log",
                    start=None,
                    end=None,
                    selected=any(
                        selects_rows(source) for source in plan.events.sources
                    ),
                ),
                keys=plan.events.keys,
                provenance=plan.events.provenance,
                kind_values=plan.events.kind_values,
                references=references[plan.events.name],
                counted_instants=counted_instants(
                    [("occurred_at", plan.events.render)]
                ),
                counted_changes=_counted_changes(plan.events),
            )
        )
    return tuple(specs)


def _is_log(spec: QuerySpec) -> bool:
    """Whether a compiled spec is the plan's event log."""
    return spec.shape.form == "change_log"


def _source_unrenderable_sites(
    plan: SourcePlan,
    tables: "Collection[str] | None",
    log_from_sim_time: int,
    *,
    cell_sites: bool,
) -> list[UnrenderableSite]:
    """Every typed reference column of the selected units that can render NULL.

    The `reference-unrenderable` sites of the compile
    `build_source_query_specs(plan, cell_sites=cell_sites)` composes: each
    state table's (`build_state_unrenderable_sites`), each junction's
    (`build_junction_unrenderable_sites`), then the log's `item_id`
    (`build_event_log_unrenderable_sites`, the rows kept from
    `log_from_sim_time`). Tables in plan order, columns in output order.

    Args:
        plan: The resolved source plan.
        tables: The selected output table names, or None for every unit.
        log_from_sim_time: The log's first kept event instant (0 keeps
            every row).
        cell_sites: As `build_source_query_specs`.

    Returns:
        The sites, unshadowed.
    """
    sites: list[UnrenderableSite] = []
    for unit in plan.tables:
        if tables is not None and unit.name not in tables:
            continue
        if isinstance(unit, SourceStateTablePlan):
            sites.extend(
                build_state_unrenderable_sites(
                    plan.sidecar, plan.fork_path, unit, cell_sites=cell_sites
                )
            )
        else:
            sites.extend(
                build_junction_unrenderable_sites(plan.sidecar, plan.fork_path, unit)
            )
    if plan.events is not None and (tables is None or plan.events.name in tables):
        sites.extend(
            build_event_log_unrenderable_sites(
                plan.sidecar, plan.fork_path, plan.events, log_from_sim_time
            )
        )
    return sites


def _source_uncastable_sites(
    plan: SourcePlan, tables: "Collection[str] | None", at_sim_time: int
) -> list[UncastableSite]:
    """Every typed tracked column of the selected state tables, reconstructed
    at a horizon below the tape's end (`build_state_uncastable_sites`).

    A junction table renders no tracked property, and the event log shows the
    `history` text itself, so neither has a site.

    Args:
        plan: The resolved source plan.
        tables: The selected output table names, or None for every unit.
        at_sim_time: The inclusive position the tape is truncated at (ns).

    Returns:
        The sites, unshadowed, tables in plan order, columns in output order.
    """
    return [
        site
        for unit in plan.tables
        if isinstance(unit, SourceStateTablePlan)
        and (tables is None or unit.name in tables)
        for site in build_state_uncastable_sites(
            plan.sidecar, plan.fork_path, unit, at_sim_time
        )
    ]


def _source_unpublishable_sites(
    plan: SourcePlan, tables: "Collection[str] | None"
) -> list[UnpublishableSite]:
    """Every column of the selected tables under a `duration` or `bool_parse`
    election, on a marked bundle (`build_table_unpublishable_sites`).

    The event log shows the value's own text, so it has no site.

    Args:
        plan: The resolved source plan.
        tables: The selected output table names, or None for every unit.

    Returns:
        The sites, unshadowed, tables in plan order, columns in output order.
    """
    return [
        site
        for unit in plan.tables
        if tables is None or unit.name in tables
        for site in build_table_unpublishable_sites(plan.sidecar, plan.fork_path, unit)
    ]


def _source_json_keys_reads(
    sidecar: "Sidecar", plan: SourcePlan, tables: "Collection[str] | None"
) -> list[JsonKeysRead]:
    """Every column of the selected units published under `json_keys`.

    The event log reads only the elections no declared table makes, which come
    from a source's own `render`: a column a table elects is that table's read,
    so the log adds no second notice for it. One read per emit column, the
    first source's.

    Args:
        sidecar: The open emit's sidecar.
        plan: The resolved source plan.
        tables: The selected output table names, or None for every unit.

    Returns:
        The reads, tables in plan order, then the log's in source order.
    """
    table_reads = {
        unit.name: render_map_reads(
            sidecar,
            unit.name,
            f"{RECORDS_TABLE_PREFIX}{unit.kind}"
            if isinstance(unit, SourceStateTablePlan)
            else unit.source_table,
            unit.render,
        )
        for unit in plan.tables
    }
    reads = [
        read
        for name, unit_reads in table_reads.items()
        if tables is None or name in tables
        for read in unit_reads
    ]
    log = plan.events
    if log is None or (tables is not None and log.name not in tables):
        return reads
    read_columns = {
        (read.source_table, read.source_column)
        for unit_reads in table_reads.values()
        for read in unit_reads
    }
    for source in log.sources:
        if source.property is None:
            source_table, prefix = f"{RECORDS_TABLE_PREFIX}{source.kind}", PROP_PREFIX
        else:
            source_table = sidecar.membership_table(source.kind, source.property).name
            prefix = _ELEM_PREFIX
        for read in render_map_reads(
            sidecar,
            log.name,
            source_table,
            ((f"{prefix}{bare}", election) for bare, election in source.render),
        ):
            if (read.source_table, read.source_column) not in read_columns:
                read_columns.add((read.source_table, read.source_column))
                reads.append(read)
    return reads


def source_window_delivery(
    unit: "SourceStateTablePlan | SourceJunctionTablePlan | SourceEventLogPlan",
) -> WindowDelivery:
    """The static delivery class of one source plan unit under a window.

    A `state` table and a `junction` table are `snapshot`: each is the
    end-horizon state whole (a current row per record; one row per
    interval, an interval open at the horizon with a NULL `left_at`),
    replaced every window. The event log is `append`: its rows never
    change and its numbering is tape-anchored, so a window delivers exactly
    the events in its range (`build_event_log_window_sql`).

    Args:
        unit: The resolved plan unit.

    Returns:
        'snapshot' for a state or junction table, 'append' for the event log.
    """
    if isinstance(unit, SourceEventLogPlan):
        return "append"
    return "snapshot"


def build_source_horizon_specs(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor",
    election: Election,
    at_sim_time: int,
    log_from_sim_time: int,
    notice_sink: "NoticeSink",
    *,
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The source mode's compile at one inclusive position, optionally a selection.

    The one horizon compile both the windowed export (`window()`, the
    incremental driver) and shaped `state(T)` run. Requires the single branch
    (`require_single_branch`). Opens one truncated tape, at `at_sim_time`
    (`open_truncated_tape`), and no other. Builds the whole-config plan once
    against the tape's sidecar view (`Emit.with_sidecar`), so its plan notices
    reach `notice_sink` once per call; the plan is the mode's unit of
    validation, and `tables` decides only which units' specs are returned.
    Registers the tape's staged relations on `emit` (`Emit.register_staged`)
    before any statement runs, so each relation a statement reads is derived
    once per horizon.
    Compiles the plan (`build_source_query_specs(plan, cell_sites=...)`: a
    state table's references are cell sites when the tape reaches the
    emit's own tape's end (`TruncatedTape.tape_end` set: `at_sim_time` at or
    past `slice_at`, design doc § Mechanism 3), translated sites below it)
    with every base read shadowed by the tape's relations
    (`shadow_base_relations`, which binds only the relations a query reads):
    - a `state` or `junction` unit's spec is its full-export render under the
      wrap;
    - the event log's spec is `build_event_log_window_sql(...,
      log_from_sim_time, tape.base_relations)`: the log numbered over every
      row the tape at `at_sim_time` gives and kept from `log_from_sim_time`,
      each kept row with its whole-tape `id`, each of its staged arms under
      the same wrap; its `staged` (the arms) is registered on `emit` too;
    - every spec's `staged` is led by the tape's relations it reads
      (`with_staged_reads`), so whoever runs it later registers them again.
    Then runs the elected-key check (`check_source_elected_keys`) once over
    the plan's selected units against the tape's `base_relations`, so its
    `elected-key-duplicate` notices follow the plan notices; then counts the
    selected units' typed reference columns under the same shadow
    (`_source_unrenderable_sites`, the log's rows from `log_from_sim_time`)
    and delivers one `reference-unrenderable` notice per column rendering
    NULL (`report_unrenderable_references`, per compile); then, below the
    tape's end, counts the selected state tables' typed tracked columns under
    the shadow too (`_source_uncastable_sites`) and delivers one
    `history-value-uncastable` notice per column rendering an unreadable
    value (`report_uncastable_history_values`); then, on a marked bundle,
    delivers one `duration-not-whole` or `bool-text-unmatched` notice per
    selected table column rendering NULL a value its election cannot publish
    (`report_unpublishable_values`);
    then delivers one `json-key-unseen` notice per selected table, column and
    key a `json_keys` election names and no value of the whole emit has,
    whatever the position
    (`emit_unseen_json_keys`). Every returned spec carries
    `write_mode='create'`; a caller that delivers windows sets its own write
    modes.

    Args:
        emit: The open physical emit.
        config: The export config (mode: source).
        anchor: The resolved wallclock anchor.
        election: The resolved key-election view.
        at_sim_time: The inclusive position the tape is truncated at (ns).
            Any int: at or past the branch's `slice_at` the tape is the whole
            emit in value; below its first event instant (a negative value
            included) the tape is empty, so every state and junction table
            and the log are empty. A window [0, 0) compiles at -1.
        log_from_sim_time: The event log keeps the rows whose
            `event_sim_time` is at or after this instant; 0 keeps every row
            (shaped `state`), a window's `start_ns` keeps the window's events
            (the windowed compile).
        notice_sink: Receiver for the plan notices, then the elected-key
            notices, then the `reference-unrenderable` notices, then the
            `history-value-uncastable` notices, then the `duration-not-whole`
            and `bool-text-unmatched` notices, then the `json-key-unseen` notices, each
            once.
        tables: The output table names to return (set semantics), or None
            for every unit. Each must be an output table of the plan (both
            callers validate first); an unknown name fails an `assert`.

    Returns:
        One QuerySpec per selected unit, plan order, the event log last.

    Raises:
        ExportError: The single-branch guard, or a source business rule for
            the plan at this position.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
        SidecarStructureError: The marker's orphan keys are malformed.
        RunDatabaseError: The elected-key check's, a notice count's or the
            unreadable-value scan's query fails (propagated).
    """
    fork_path = require_single_branch(emit.sidecar)
    tape = open_truncated_tape(emit.sidecar, fork_path, at_sim_time)
    emit.register_staged(tape.staged)
    cell_sites = tape.tape_end is not None
    plan = build_source_plan(
        emit.with_sidecar(tape.sidecar), config, anchor, election, notice_sink
    )
    if tables is not None:
        declared = {unit.name for unit in plan.tables}
        if plan.events is not None:
            declared.add(plan.events.name)
        assert declared.issuperset(tables), (
            f"tables selects undeclared name(s): {sorted(set(tables) - declared)}"
        )

    log = (
        None
        if plan.events is None
        else build_event_log_window_sql(
            plan.sidecar,
            plan.fork_path,
            plan.events,
            plan.anchor,
            log_from_sim_time,
            tape.base_relations,
        )
    )
    specs = [
        with_staged_reads(
            replace(spec, parts=(log.sql,), staged=(log.staged,))
            if _is_log(spec) and log is not None
            else replace(
                spec, parts=(shadow_base_relations(spec.sql, tape.base_relations),)
            ),
            tape.staged,
        )
        for spec in build_source_query_specs(plan, cell_sites=cell_sites)
        if tables is None or spec.table_name in tables
    ]
    register_spec_staging(emit, specs)

    check_source_elected_keys(emit, plan, tables, tape.base_relations, notice_sink)
    shadow = partial(shadow_base_relations, base_relations=tape.base_relations)
    report_unrenderable_references(
        emit,
        wrap_site_counts(
            _source_unrenderable_sites(
                plan, tables, log_from_sim_time, cell_sites=cell_sites
            ),
            shadow,
        ),
        notice_sink,
    )
    if tape.tape_end is None:
        report_uncastable_history_values(
            emit,
            fork_path,
            wrap_site_counts(
                _source_uncastable_sites(plan, tables, at_sim_time), shadow
            ),
            notice_sink,
        )
    report_unpublishable_values(
        emit,
        wrap_site_counts(_source_unpublishable_sites(plan, tables), shadow),
        notice_sink,
    )
    emit_unseen_json_keys(
        emit, _source_json_keys_reads(emit.sidecar, plan, tables), notice_sink
    )
    return specs


def build_windowed_source_query_specs(
    emit: "Emit",
    config: "ExportConfig",
    anchor: "EffectiveAnchor",
    election: Election,
    window: "Window",
    notice_sink: "NoticeSink",
    *,
    tables: "Collection[str] | None",
) -> list[QuerySpec]:
    """The source mode's windowed compile: the horizon compile at the window's end.

    `build_source_horizon_specs` at `window.end_ns - 1`, its event log kept
    from `window.start_ns`, with `write_mode` set per spec: 'append' on the
    `change_log`-shaped spec (the plan's event-log unit), 'replace' on every
    other spec — the delivery classes `source_window_delivery` reports at
    `tables()`.

    Args:
        emit: The open physical emit.
        config: The full export config (mode: source).
        anchor: The resolved wallclock anchor.
        election: The resolved key-election view.
        window: The half-open window to compile.
        notice_sink: Receiver for the plan notices, then the elected-key
            notices, then the `reference-unrenderable` notices, then the
            `history-value-uncastable` notices, then the `duration-not-whole`
            and `bool-text-unmatched` notices, then the `json-key-unseen` notices, each
            once.
        tables: The output table names to return, set semantics, or None
            for every unit. Every name must be an output table of the
            plan — the seam validates this before calling; an unknown name
            fails an `assert`.

    Returns:
        One QuerySpec per selected unit, declared order, the event log last.

    Raises:
        As `build_source_horizon_specs`.
    """
    return [
        replace(spec, write_mode="append" if _is_log(spec) else "replace")
        for spec in build_source_horizon_specs(
            emit,
            config,
            anchor,
            election,
            window.end_ns - 1,
            window.start_ns,
            notice_sink,
            tables=tables,
        )
    ]


def export_source(
    emit: "Emit",
    config: "ExportConfig",
    out: "Path",
    fmt: Literal["csv", "duckdb"],
    anchor: "EffectiveAnchor | None",
    notice_sink: "NoticeSink",
    overlay: "ReadmeOverlay | None",
) -> "ExportReport":
    """
    Run the source exporter and write the operational dump.

    Resolves the election (`resolve_election(sidecar, config.keys)`), builds
    the full-export source plan (`build_source_plan(..., windowed=False,
    ...)`), compiles it (`build_source_query_specs(plan)`) and registers the
    specs' staged relations on `emit` (`register_spec_staging`). Immediately
    after compiling — before any write — validates `overlay`'s `table:`
    slots against the compiled plan's output tables when `overlay` is
    present, then runs the elected-key check (`check_source_elected_keys`
    over every unit, the physical tables), whose `elected-key-duplicate`
    notices precede any data, then counts every typed reference column
    rendering NULL (`_source_unrenderable_sites`) and delivers one
    `reference-unrenderable` notice per such column
    (`report_unrenderable_references`), then, on a marked bundle, one
    `duration-not-whole` or `bool-text-unmatched` notice per column rendering
    NULL a value its election cannot publish (`report_unpublishable_values`), then one
    `json-key-unseen` notice per table, column and key a `json_keys` election names and
    no value has (`emit_unseen_json_keys`). Dispatches to the writer selected by fmt
    (mirroring export_dimensional's full-export path). When `config.source.declare_keys`
    is true and `fmt == 'csv'`, emits `keys_not_declarable_csv_notice()` to notice_sink
    once, before any data is written — CSV carries no constraint surface, so the
    DuckDB-only declaration is dropped for this invocation.
    Writes the companion README + manifest after data delivery and returns
    the report. The target follows the one rule of `exporters.output_target`:
    checked before the compile and again with every table name, written whole
    or not at all.

    Args:
        emit: The open emit.
        config: The validated export config (mode='source').
        out: The output target — a directory receiving one <table>.csv per
            output table (fmt='csv'), or the .duckdb file path to create
            or add to (fmt='duckdb').
        fmt: Output format; the CLI constrains the raw string before this
            point.
        anchor: The resolved effective anchor. Source requires one; None
            raises.
        notice_sink: Receiver for plan notices (slice-only-column-omitted,
            elected-key-duplicate, reference-unrenderable, duration-not-whole,
            bool-text-unmatched, json-key-unseen, keys-not-declarable-csv).
        overlay: The parsed README overlay, or None.

    Returns:
        The invocation's `ExportReport`: one `TableReport` per output table
        (0-row tables are still emitted, never dropped).

    Raises:
        OutputTargetExists: Under csv a file, under duckdb a table, that this
            export writes already exists.
        SourceAnchorRequired: anchor is None.
        ExportError: The single-branch guard or a source business rule fails
            (§ build_source_plan).
        ReadmeOverlayUnknownTable: `overlay` names a table the compiled plan
            does not produce.
        ExportRuntimeError: A writer fails, or the companion artifacts fail
            to write.
        ElectionKindUnknown, ElectionPresentationUndeclared: The election
            resolution or its gates fail.
        PresentationKeysInvalidError: `declare_keys` is true and the
            sidecar's `presentation_keys` block is present and incoherent.
        TemporalClassUnavailableError: A consulted column's temporal pair is
            unavailable (non-conformant emit).
        SidecarStructureError: The marker's orphan keys are malformed.
    """
    refuse_existing_outputs(out, (), config.mode, fmt)
    resolved_anchor = require_source_anchor(anchor)
    sidecar = emit.sidecar
    election = resolve_election(sidecar, config.keys)
    plan = build_source_plan(emit, config, resolved_anchor, election, notice_sink)
    specs = list(build_source_query_specs(plan))
    register_spec_staging(emit, specs)
    table_names = [spec.table_name for spec in specs]
    if overlay is not None:
        validate_overlay_tables(overlay, table_names)
    check_source_elected_keys(emit, plan, None, None, notice_sink)
    report_unrenderable_references(
        emit, _source_unrenderable_sites(plan, None, 0, cell_sites=True), notice_sink
    )
    report_unpublishable_values(
        emit, _source_unpublishable_sites(plan, None), notice_sink
    )
    emit_unseen_json_keys(
        emit, _source_json_keys_reads(sidecar, plan, None), notice_sink
    )
    if declare_keys_active(config) and fmt == "csv":
        notice_sink(keys_not_declarable_csv_notice())
    with fresh_output_target(out, table_names, config.mode, fmt):
        report = write_query_specs(emit, specs, out, fmt)
        write_companion_artifacts(emit, config, fmt, anchor, report, overlay, out, None)
    return report
