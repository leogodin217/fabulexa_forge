#!/usr/bin/env python
"""
Demo: the windowed source event log is built at one horizon — the end horizon's
log narrowed to the window — and every window still delivers the same rows.

1. On the recipe emit (bounded at the end of day 4), drips the embedded source
   config (an event log over a records source and a membership source, beside
   a state table) by day with `export --next`'s driver.
2. Per window, prints the delivered log rows beside two independent answers and
   asserts all three equal: the sliced one-shot difference (the one-shot log of
   the emit sliced at the end cutoff minus at the start cutoff) and the
   two-horizon composition the compile used before (`end EXCEPT ALL start`,
   rebuilt here from `open_truncated_tape`, `build_source_plan`,
   `build_source_query_specs`, `shadow_base_relations` and
   `compose_window_delta_sql`).
3. Per window, prints the windowed log spec's DuckDB peak buffer memory (one
   thread) beside the one-shot log spec's, and the plan notices the window
   emitted, asserting exactly one (the marked bundle
   lacks the queue column the config names).
4. Prints the real-emit re-measure table from `remeasure/REPORT.md` in the
   sprint handoff dir (its markdown table lines, verbatim), or one line saying
   the re-measure has not run.

Sprint: windowed-peaks-under-bound
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/windowed-peaks-under-bound/demos/phase_2_source_one_horizon.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.corrupted_marker import mark_bundle  # noqa: E402
from _support.notices import RecordingNoticeSink, discard_notice_sink  # noqa: E402
from _support.query_peak import measure_query_peak  # noqa: E402
from _support.slice_emit import slice_emit  # noqa: E402
from recipes._recipe_fixture import DAY, build_recipe_emit  # noqa: E402

from fabulexa_forge.anchor import (  # noqa: E402
    EffectiveAnchor,
    resolve_effective_anchor,
)
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.derivations import (  # noqa: E402
    open_truncated_tape,
    require_single_branch,
)
from fabulexa_forge.exporters.base_relations import (  # noqa: E402
    shadow_base_relations,
)
from fabulexa_forge.exporters.election import resolve_election  # noqa: E402
from fabulexa_forge.exporters.horizon import compose_window_delta_sql  # noqa: E402
from fabulexa_forge.exporters.source.engine import (  # noqa: E402
    build_source_query_specs,
    build_windowed_source_query_specs,
    export_source,
)
from fabulexa_forge.exporters.source.events import EVENT_LOG_COLUMNS  # noqa: E402
from fabulexa_forge.exporters.source.plan import build_source_plan  # noqa: E402
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.incremental.windows import Window, derive_window  # noqa: E402
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

REMEASURE = (
    Path.home() / ".claude/handoffs/windowed-peaks-under-bound/remeasure/REPORT.md"
)
TAPE_END = 4 * DAY - 1
WINDOWS = 4
LOG = "audit_log"
MIB = 1024 * 1024

SAMPLE_CONFIG = """
mode: source
source:
  tables:
    - name: queues
      kind: engine__queue
      columns: [prop__serves, prop__shift]
  events:
    name: audit_log
    sources:
      - {kind: patient}
      - {membership: {kind: team, property: capacity__holders}}
incremental: {period: day}
"""

LogRow = tuple[object, ...]


def emit_anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor, resolved the way the CLI does."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the recipe emit declares a runtime block"
    return anchor


def log_rows(db: Path) -> list[LogRow]:
    """The event log's rows in stored order."""
    cols = ", ".join(f'"{c}"' for c in EVENT_LOG_COLUMNS)
    with duckdb.connect(str(db), read_only=True) as conn:
        return conn.execute(f'SELECT {cols} FROM "{LOG}" ORDER BY rowid').fetchall()


def one_shot_log_at(
    emit_dir: Path, config: ExportConfig, cutoff: int, work: Path
) -> list[LogRow]:
    """The one-shot log of the emit sliced at `cutoff`; empty below the tape."""
    if cutoff < 0:
        return []
    sliced = slice_emit(emit_dir, work / f"sliced_{cutoff}", cutoff)
    out = work / f"one_shot_{cutoff}.duckdb"
    with open_emit(sliced) as emit:
        export_source(
            emit, config, out, "duckdb", emit_anchor(emit), discard_notice_sink, None
        )
    return log_rows(out)


def horizon_log_sql(emit: Emit, config: ExportConfig, at_sim_time: int) -> str:
    """The full-export log over the truncated tape at one horizon, materialized."""
    tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), at_sim_time
    )
    plan = build_source_plan(
        emit.with_sidecar(tape.sidecar),
        config,
        emit_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        discard_notice_sink,
    )
    (spec,) = [spec for spec in build_source_query_specs(plan) if spec.event_log]
    return shadow_base_relations(spec.sql, tape.base_relations, materialized=True)


def two_horizon_rows(emit: Emit, config: ExportConfig, window: Window) -> list[LogRow]:
    """`end EXCEPT ALL start`: the composition the compile used before."""
    sql = compose_window_delta_sql(
        horizon_log_sql(emit, config, window.end_ns - 1),
        horizon_log_sql(emit, config, window.start_ns - 1),
        EVENT_LOG_COLUMNS,
    )
    return emit.query(sql, ())


def windowed_log_sql(emit: Emit, config: ExportConfig, window: Window) -> str:
    """The windowed compile's log spec, the log alone selected."""
    (spec,) = build_windowed_source_query_specs(
        emit,
        config,
        emit_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        window,
        discard_notice_sink,
        tables=[LOG],
    )
    return spec.sql


def one_shot_log_sql(emit: Emit, config: ExportConfig) -> str:
    """The one-shot log spec over the whole bounded tape."""
    plan = build_source_plan(
        emit,
        config,
        emit_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        discard_notice_sink,
    )
    (spec,) = [spec for spec in build_source_query_specs(plan) if spec.event_log]
    return spec.sql


def drip_window(
    emit_dir: Path, config: ExportConfig, warehouse: Path, sink: RecordingNoticeSink
) -> str:
    """One `export --next` call; its outcome status."""
    with open_emit(emit_dir) as emit:
        outcome = export_incremental_next(
            emit,
            config,
            warehouse,
            "duckdb",
            emit_anchor(emit),
            sink,
            None,
            supplements=(),
        )
    return outcome.status


def print_remeasure() -> None:
    """The real-emit re-measure's table lines, verbatim, when it has run."""
    if not REMEASURE.exists():
        print(f"\nThe real-emit re-measure has not run ({REMEASURE} absent).")
        return
    print(f"\nReal-emit re-measure ({REMEASURE}):")
    for line in REMEASURE.read_text().splitlines():
        if line.startswith("|"):
            print(line)


def main() -> int:
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    assert config.incremental is not None
    work = Path(tempfile.mkdtemp(prefix="phase2_demo_"))
    recipe = work / "recipe"
    recipe.mkdir()
    build_recipe_emit(recipe)
    emit_dir = slice_emit(recipe, work / "bounded", TAPE_END)
    mark_bundle(emit_dir)
    warehouse = work / "warehouse.duckdb"
    profile = work / "profile.json"

    with open_emit(emit_dir) as emit:
        anchor = emit_anchor(emit)
        windows = [derive_window(k, config.incremental, anchor) for k in range(WINDOWS)]
        two_horizon = [two_horizon_rows(emit, config, w) for w in windows]
        windowed_sql = [windowed_log_sql(emit, config, w) for w in windows]
        one_shot_sql = one_shot_log_sql(emit, config)
    one_shot_peak, _ = measure_query_peak(emit_dir, (one_shot_sql,), profile)
    cutoffs = {w.start_ns - 1 for w in windows} | {w.end_ns - 1 for w in windows}
    log_at = {c: one_shot_log_at(emit_dir, config, c, work) for c in cutoffs}

    failures = 0
    delivered_so_far = 0
    print("Day drip of the recipe emit: event-log rows, peak (one thread), notices")
    print(
        f"  {'window':<18} {'delivered':>9} {'sliced':>7} {'2-horizon':>10}"
        f" {'peak MiB':>9} {'one-shot':>9} {'notices':>8}"
    )
    for window, expected, sql in zip(windows, two_horizon, windowed_sql, strict=True):
        sink = RecordingNoticeSink()
        assert drip_window(emit_dir, config, warehouse, sink) == "emitted"
        rows = log_rows(warehouse)
        delivered = rows[delivered_so_far:]
        delivered_so_far = len(rows)
        at_end, at_start = log_at[window.end_ns - 1], log_at[window.start_ns - 1]
        sliced = at_end[len(at_start) :]
        peak, _ = measure_query_peak(emit_dir, (sql,), profile)
        ok = (
            at_end[: len(at_start)] == at_start
            and delivered == sliced == expected
            and len(sink.notices) == 1
        )
        failures += not ok
        print(
            f"  {window.label:<18} {len(delivered):>9} {len(sliced):>7}"
            f" {len(expected):>10} {peak / MIB:>9.1f} {one_shot_peak / MIB:>9.1f}"
            f" {len(sink.notices):>8}{'' if ok else '  MISMATCH'}"
        )
    assert drip_window(emit_dir, config, warehouse, RecordingNoticeSink()) == "drained"

    print_remeasure()
    if failures:
        print(f"FAIL: {failures} windows differ or did not notice exactly once")
        return 1
    print(
        "\nSUCCESS: every window delivers the sliced one-shot difference and the"
        " two-horizon composition's rows, from one horizon, noticing once"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
