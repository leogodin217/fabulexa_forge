"""The corrupter engine: `corrupt_emit`.

Guards single-branch, enforces the conformant-source precondition, checks the
emit-dependent business rules, materializes the working set, threads the
operations over it with per-operation seeded RNG sub-streams, resolves each
operation's impact from its drafts, hands the result
to the base-emit writer, assembles the defect manifest, self-checks the written
emit against it, and writes the manifest. See
`docs/architecture/corrupters.md` § Operations apply in order over a shared working
set, § Determinism, canonical ordering, and the config fingerprint.
"""

from __future__ import annotations

import dataclasses
import hashlib
import random
from typing import TYPE_CHECKING

from fabulexa_forge import __version__
from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.corrupters._shapes import row_category_for_table
from fabulexa_forge.corrupters.base_writer import write_base_emit
from fabulexa_forge.corrupters.fingerprint import fingerprint_config
from fabulexa_forge.corrupters.impact.drafts import ResolutionScope
from fabulexa_forge.corrupters.impact.resolve import resolve_impacts
from fabulexa_forge.corrupters.manifest import DefectSource, OrphanKeyModel
from fabulexa_forge.corrupters.manifest_build import (
    build_defect_manifest,
    write_defect_manifest,
)
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.corrupters.self_check import check_output_against_manifest
from fabulexa_forge.corrupters.state import (
    CorruptReport,
    CorruptState,
    OperationOutcome,
    WorkingTable,
)
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.errors import CorruptValidationError
from fabulexa_forge.reader import CorruptionMark, run_database_error
from fabulexa_forge.reader.conformance import validate as run_conformance

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptConfig, CorruptOperation
    from fabulexa_forge.corrupters.impact.drafts import DefectDraft
    from fabulexa_forge.corrupters.manifest import DefectRecord
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import OrphanKey, Sidecar


def _sidecar_sha256(emit: "Emit") -> str:
    """The SHA-256 hex digest of the source emit's base.json bytes.

    The corrupter family's own small helper following the sidecar-fingerprint
    convention `incremental/driver.py`'s private `_compute_sidecar_sha256`
    uses (hex digest of the emit's base.json bytes on disk) -- corrupters
    carry their own copy rather than importing that private helper.

    Args:
        emit: The open source emit.

    Returns:
        64-character lowercase hex digest.
    """
    base_json_path = emit.emit_dir / "base.json"
    return hashlib.sha256(base_json_path.read_bytes()).hexdigest()


def _check_source_conformant(emit: "Emit") -> None:
    """Refuse a source emit that fails any C1-C26 check.

    Args:
        emit: The open source emit.

    Raises:
        CorruptValidationError: Naming every failing check id.
    """
    report = run_conformance(emit)
    failing = [result.check for result in report.results if not result.passed]
    if failing:
        raise CorruptValidationError(
            f"source emit is not C1-C26 conformant; failing checks: {failing}"
        )


def _check_out_dir_available(out_dir: "Path") -> None:
    """Refuse an out_dir that already holds a run.duckdb or base.json.

    Args:
        out_dir: The destination directory.

    Raises:
        CorruptValidationError: `out_dir` already holds a `run.duckdb` or
            `base.json`.
    """
    if (out_dir / "run.duckdb").exists() or (out_dir / "base.json").exists():
        raise CorruptValidationError(
            f"out_dir {out_dir} already holds a run.duckdb or base.json;"
            " corrupt_emit refuses to overwrite an existing emit"
        )


def _materialize_state(emit: "Emit") -> CorruptState:
    """Materialize every source table into a `CorruptState`, verbatim.

    The corrupter's one faithful read: `Emit.query_typed` over each sidecar
    table, in the sidecar's own (DuckDB-catalog) order. `CorruptState.tables`
    is a dict, whose insertion order therefore *is* source table order --
    `write_base_emit` reuses that order directly.

    Args:
        emit: The open source emit.

    Returns:
        A `CorruptState` with one `WorkingTable` per sidecar table.

    Raises:
        RunDatabaseError: Reading a source table fails, or a column's type
            cannot be carried (`survives_arrow`).
    """
    tables: dict[str, WorkingTable] = {}
    for table_spec in emit.sidecar.tables():
        carried = emit.query_typed(
            f"SELECT * FROM {quote_identifier(table_spec.name)}", ()
        )
        tables[table_spec.name] = WorkingTable(spec=table_spec, data=carried.data)
    return CorruptState(tables=tables)


def _resolve_rule(operation: "CorruptOperation", index: int) -> str:
    """The `rule` label for one operation: its `name`, or the fallback.

    Args:
        operation: The parsed operation.
        index: The operation's 0-based position in `config.operations`.

    Returns:
        `operation.name` when set, else `"{kind}#{index}"`.
    """
    return operation.name if operation.name is not None else f"{operation.kind}#{index}"


def _orphan_key_models(
    orphans: "Sequence[OrphanKey]",
) -> dict[tuple[str, str], OrphanKeyModel]:
    """Orphan keys as defects.json carries them, by (kind, record_id).

    Args:
        orphans: Orphan keys; of two for one pair, the later is kept.

    Returns:
        One OrphanKeyModel per (kind, record_id).
    """
    return {
        (key.kind, key.record_id): OrphanKeyModel(
            kind=key.kind,
            record_id=key.record_id,
            record_index=key.record_index,
            presentation_id=key.presentation_id,
        )
        for key in orphans
    }


def _attach_orphan_keys(
    drafts: "Sequence[DefectDraft]",
    defects: "Sequence[DefectRecord]",
    orphans: "Mapping[tuple[str, str], OrphanKeyModel]",
) -> tuple["DefectRecord", ...]:
    """Give each defect whose draft's `orphaned` pair has a recorded orphan key
    that key; every other defect is returned unchanged (no key).

    Called after the last operation, so a deleted copy whose sibling survives
    (a pair no run recorded) carries none. A history value that lands on an
    earlier run's orphan carries the key that run recorded.

    Args:
        drafts: One operation's drafts, in draft order.
        defects: Their resolved records, in the same order.
        orphans: The source's earlier orphan keys and the run's, by
            (kind, record_id).

    Returns:
        The records, in draft order.
    """
    return tuple(
        defect
        if draft.orphaned is None or draft.orphaned not in orphans
        else defect.model_copy(update={"orphan_key": orphans[draft.orphaned]})
        for draft, defect in zip(drafts, defects, strict=True)
    )


def _operation_rng(seed: int, index: int) -> "random.Random":
    """The operation's deterministic RNG sub-stream, seeded from `(seed, index)`.

    Uses a stable string combiner fed to `random.Random` -- never Python's
    per-process-salted builtin `hash()`.

    Args:
        seed: The config's master seed.
        index: The operation's 0-based position.

    Returns:
        A `random.Random` seeded deterministically for this operation.
    """
    return random.Random(f"{seed}:{index}")


def _apply_operation(
    state: CorruptState,
    operation: "CorruptOperation",
    index: int,
    seed: int,
    *,
    fork_path: str,
    sidecar: "Sidecar",
    slice_at: int,
) -> tuple[OperationOutcome, tuple["DefectDraft", ...]]:
    """Apply one operation to `state` and resolve its impacts.

    The operation-start tables the operation replaced (`AppliedOperation.before`)
    are read by `resolve_impacts` alone and are released on return: what the
    engine keeps per operation is its outcome and drafts, never a table, so the
    tables held across a run do not grow with the number of operations.

    Args:
        state: The working set, mutated in place.
        operation: The operation to apply.
        index: Its 0-based position in the config (its rule label and RNG
            sub-stream).
        seed: The config's master seed.
        fork_path: The sole branch's fork_path.
        sidecar: The source sidecar.
        slice_at: The sole branch's slice_at.

    Returns:
        The operation's outcome, its defects not yet given orphan keys, and its
        drafts in draft order.
    """
    handler = CORRUPTER_REGISTRY[operation.kind]
    applied = handler.apply(
        state,
        operation,
        _resolve_rule(operation, index),
        _operation_rng(seed, index),
        fork_path,
        sidecar,
    )
    defects = resolve_impacts(
        ResolutionScope(
            before=applied.before,
            state=state,
            drafts=applied.drafts,
            sidecar=sidecar,
            fork_path=fork_path,
            slice_at=slice_at,
        )
    )
    outcome = OperationOutcome(
        kind=applied.kind,
        tables=applied.tables,
        units_selected=applied.units_selected,
        units_affected=applied.units_affected,
        defects=defects,
    )
    return outcome, applied.drafts


def corrupt_emit(
    emit: "Emit", config: "CorruptConfig", out_dir: "Path"
) -> CorruptReport:
    """Apply a corrupter config to an open emit and write the broken emit + defect
    manifest.

    Guards single-branch, reads the source's forge_corruption marks (a
    malformed member refuses before any other work), verifies the source emit
    is C1-C26 conformant
    (conformance.validate; a corrupter refuses to interpret a non-conformant input --
    the agreement invariant's precondition), runs the emit-dependent business rules,
    materializes every source table into a CorruptState, threads the operations in
    list order (each with its own seeded RNG sub-stream and resolved `rule` label),
    resolves each applied operation's drafts into DefectRecords through
    resolve_impacts (over a ResolutionScope of the operation's replaced
    tables, the working state, the source sidecar, fork_path and the branch's
    slice_at) and builds its OperationOutcome, hands the result to
    write_base_emit (with the source's marks, as parsed, followed by this run's mark
    -- `__version__` and the config fingerprint, computed once and shared with the
    manifest, and the run's orphan keys (`CorruptState.run_orphan_keys`,
    computed after the last operation; an empty tuple when it orphans
    nothing) -- and the fork_path as census branch when
    the source carries a row_census), closes the working set's connection (on
    failure too), then gives each resolved DefectRecord whose draft's `orphaned`
    pair is among the source's earlier orphan keys or the run's that key (as
    OrphanKeyModel; the OperationOutcome defects and the manifest carry the same
    records), collects every operation's records, computes
    the manifest provenance (source sidecar SHA-256 + base_format_version, the
    config fingerprint via fingerprint_config, and the code version), calls
    build_defect_manifest with the source sidecar's table registry (each name with
    its RowRef category), runs the self-check (check_output_against_manifest:
    validate over the written emit, every failing check declared), and writes
    defects.json beside run.duckdb + base.json via write_defect_manifest. Every
    corrupt run that passes the self-check writes the manifest. The output is a base
    emit that fails the checks its operations break -- every break, structural or
    semantic, is declared.

    out_dir is created if absent; if it already holds a run.duckdb or base.json the
    run refuses rather than overwrite (a corrupt run never clobbers an existing emit,
    as the incremental range path refuses a populated target). The CLI verb
    `fabulexa-forge corrupt <emit_dir> --config <corrupt.yaml> --out <out_dir>` wraps
    this; its handler catches (ReaderError, ExporterError) and exits 1, exactly as
    cmd_export does.

    Args:
        emit: The open, read-only source emit.
        config: The validated corrupter config.
        out_dir: Destination directory for run.duckdb + base.json + defects.json.

    Returns:
        The per-operation report, in application order.

    Raises:
        ExportError: The emit is not single-branch (trunk-only stage; from
            require_single_branch).
        SidecarStructureError: The source's forge_corruption member is
            malformed or records conflicting orphan keys (before out_dir is
            touched).
        CorruptValidationError: The source emit fails a C1-C26 check, a business
            rule fails (checked against the per-operation evolved schema), a
            retype cast is impossible, or out_dir already holds an emit.
        RunDatabaseError: Reading a source table via Emit.query_typed fails (the
            reader failure domain), or a DuckDB statement of the operations or
            the base-emit write runs out of memory (carrying the reader's
            sentence naming FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT), or reading the
            written emit during the self-check fails.
        CorruptError: The self-check finds a failing check, structural or
            semantic, that no defect declares (a forge defect); run.duckdb and
            base.json stay written in out_dir, defects.json is not written.
        RuntimeEnvironmentError: A FABULEXA_FORGE_DUCKDB_* variable carries a
            value the reader refuses (the working and output connections open
            under the reader's settings).
        ExportRuntimeError: Writing the output run.duckdb / base.json /
            defects.json fails (the writer failure domain -- never the reader's
            RunDatabaseError).
    """
    import duckdb

    fork_path = require_single_branch(emit.sidecar)
    source_marks = emit.sidecar.forge_corruption
    earlier_orphans = emit.sidecar.orphan_keys
    slice_at = emit.sidecar.branches()[0].slice_at
    _check_source_conformant(emit)
    validate_corrupt_config(config, emit.sidecar)
    _check_out_dir_available(out_dir)

    fingerprint = fingerprint_config(config)
    state = _materialize_state(emit)

    resolved: list[tuple[OperationOutcome, tuple[DefectDraft, ...]]] = []
    try:
        for index, operation in enumerate(config.operations):
            resolved.append(
                _apply_operation(
                    state,
                    operation,
                    index,
                    config.seed,
                    fork_path=fork_path,
                    sidecar=emit.sidecar,
                    slice_at=slice_at,
                )
            )

        orphans = state.run_orphan_keys()
        write_base_emit(
            state,
            emit.sidecar.raw,
            out_dir,
            marks=(*source_marks, CorruptionMark(__version__, fingerprint, orphans)),
            census_branch=fork_path if emit.sidecar.row_census is not None else None,
        )
    except duckdb.OutOfMemoryException as exc:
        raise run_database_error("corrupt failed", exc) from exc
    finally:
        state.close()

    orphan_models = _orphan_key_models((*earlier_orphans.values(), *orphans))
    outcomes: list[OperationOutcome] = []
    records: list[DefectRecord] = []
    for outcome, drafts in resolved:
        attached = _attach_orphan_keys(drafts, outcome.defects, orphan_models)
        outcomes.append(dataclasses.replace(outcome, defects=attached))
        records.extend(attached)

    source = DefectSource(
        sidecar_sha256=_sidecar_sha256(emit),
        base_format_version=emit.sidecar.base_format_version,
    )
    manifest = build_defect_manifest(
        source=source,
        config_fingerprint=fingerprint,
        code_version=__version__,
        records=records,
        tables={
            spec.name: row_category_for_table(spec) for spec in emit.sidecar.tables()
        },
    )
    check_output_against_manifest(out_dir, manifest)
    write_defect_manifest(manifest, out_dir)

    return CorruptReport(outcomes=tuple(outcomes))
