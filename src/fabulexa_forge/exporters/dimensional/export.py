"""The dimensional full export: the whole warehouse, written with its companions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from fabulexa_forge.exporters.companion import (
    validate_overlay_tables,
    write_companion_artifacts,
)
from fabulexa_forge.exporters.dimensional.warehouse import Warehouse
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.output_target import (
    fresh_output_target,
    full_export_files,
    refuse_existing_outputs,
)
from fabulexa_forge.exporters.query_spec import write_query_specs
from fabulexa_forge.exporters.supplements import check_supplement_sources_not_outputs

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.query_spec import ExportReport
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit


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

    Asks the warehouse for every table at the tape's end (`Warehouse.full`):
    the declared tables, then `dim_date`, then the supplements, then the query
    tables. Two refusals
    run over all their names before the range guard reads a row:
    `check_supplement_sources_not_outputs` over every file this invocation
    writes (a full export removes no directory), then the `overlay`'s `table:`
    slots, so `table: dim_date` is a valid slot. Dispatches by `fmt` to the
    matching writer, handing it the open `emit` (the writer materializes each
    spec through `Emit.query_typed`), then writes the companion README +
    manifest and returns the report. The target follows the one rule of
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
        when `config.date_dimension` is present, then one per supplement and one
        per query table (but one a marked bundle leaves out, `plan_query_tables`),
        each in declaration order (`0` row count for a table
        whose grain resolved to no rows; such a table is still emitted — empty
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
        QueryTableRefused: What a query table's columns or rows show; on a marked
            bundle only a value its query fails on.
        ExportRuntimeError: `out` exists and is not a DuckDB file
            (fmt='duckdb'), a writer fails, or the companion artifacts fail
            to write.
        TemporalClassUnavailableError: Non-conformant temporal pair.
    """
    refuse_existing_outputs(out, (), config.mode, fmt)
    election = resolve_election(emit.sidecar, config.keys)

    def check_names(names: "Sequence[str]") -> None:
        check_supplement_sources_not_outputs(
            supplements, full_export_files(out, names, config.mode, fmt), ()
        )
        if overlay is not None:
            validate_overlay_tables(overlay, names)

    specs = Warehouse(
        emit, config, anchor, election, notice_sink, lambda: supplements
    ).full(check_names)
    names = [spec.table_name for spec in specs]
    with fresh_output_target(out, names, config.mode, fmt):
        report = write_query_specs(emit, specs, out, fmt)
        write_companion_artifacts(emit, config, fmt, anchor, report, overlay, out, None)
    return report
