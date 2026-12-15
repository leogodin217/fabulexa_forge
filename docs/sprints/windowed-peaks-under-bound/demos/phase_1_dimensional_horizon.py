#!/usr/bin/env python
"""
Demo: the dimensional windowed compile's diagnosed construct is gone, and every
window still delivers the pre-change rows.

1. Prints the diagnosis's stage table (the stage sampler's JSON in the sprint
   handoff dir) and asserts one stage is named with a share in (0, 1].
2. On the recipe emit (bounded at the end of day 4), drips the embedded
   dimensional config by day and prints, per window and table, the windowed
   spec's DuckDB peak buffer memory (one thread) beside its one-shot spec's.
3. Asserts every window's rows, in order, equal the pre-change composition,
   rebuilt here from public pieces: `open_truncated_tape`, the full-export
   `build_query_specs(..., base_relations=tape.base_relations)` at each
   horizon (the inlined wrap), and `compose_window_delta_sql`.

Sprint: windowed-peaks-under-bound
Phase: 1

Run from the worktree root:
    uv run python \
        docs/sprints/windowed-peaks-under-bound/demos/phase_1_dimensional_horizon.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import discard_notice_sink  # noqa: E402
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
from fabulexa_forge.exporters.dimensional.engine import build_query_specs  # noqa: E402
from fabulexa_forge.exporters.dimensional.windowing import (  # noqa: E402
    window_delivery_class,
)
from fabulexa_forge.exporters.election import Election, resolve_election  # noqa: E402
from fabulexa_forge.exporters.horizon import compose_window_delta_sql  # noqa: E402
from fabulexa_forge.exporters.query_spec import QuerySpec  # noqa: E402
from fabulexa_forge.incremental.windows import Window, derive_window  # noqa: E402
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

DIAGNOSIS = (
    Path.home() / ".claude/handoffs/windowed-peaks-under-bound/diagnosis/peaks.json"
)
TAPE_END = 4 * DAY - 1
WINDOWS = 4
MIB = 1024 * 1024

SAMPLE_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_staff
      role: dim
      scd: type1
      source: {grain: records, kind: staff}
      key: [staff_id]
      columns:
        - {name: staff_id, from: record_id}
    - name: dim_patient
      role: dim
      scd: type2
      source: {grain: records, kind: patient}
      key: [patient_id, valid_from]
      columns:
        - {name: patient_id, from: record_id}
        - {name: status, from: prop__status}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
    - name: fact_patient_care
      role: fact
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: status, from: prop__status}
        - name: primary_staff_fk
          fk: {to: dim_staff, via: reference, path: [prop__primary_staff_id]}
        - name: backup_staff_fk
          fk: {to: dim_staff, via: reference, path: [prop__backup_staff_id]}
    - name: fact_status_event
      role: fact
      source: {grain: history_point, kind: patient, property: status}
      key: [patient_id, event_time]
      columns:
        - {name: patient_id, from: record_id}
        - {name: event_time, from: sim_time}
        - {name: status_value, from: value}
incremental: {period: day}
"""


def print_diagnosis() -> None:
    """Print the sampler's stage table and assert one stage is named."""
    doc = json.loads(DIAGNOSIS.read_text())
    print(f"Diagnosis: {doc['invocation']}")
    print(f"  threads {doc['threads']}, peak {doc['peak_gib']} GiB")
    print(f"  {'stage':<48} {'peak GiB':>9} {'share':>7}")
    for row in doc["stages"][:10]:
        print(f"  {row['stage']:<48} {row['peak_gib']:>9} {row['share']:>7}")
    named = doc["named_stage"]
    assert 0 < named["share"] <= 1, named
    print(f"  named stage: {named['stage']} (share {named['share']})")
    print(f"  construct: {named['construct']}")


def horizon_specs(
    emit: Emit,
    config: ExportConfig,
    anchor: EffectiveAnchor,
    election: Election,
    at_sim_time: int,
) -> list[QuerySpec]:
    """The full-export compile over the truncated tape at one horizon (inlined wrap)."""
    assert config.dimensional is not None
    tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), at_sim_time
    )
    return build_query_specs(
        emit.with_sidecar(tape.sidecar),
        config.dimensional,
        anchor,
        None,
        discard_notice_sink,
        tape.base_relations,
        election=election,
        tables=None,
    )


def pre_change_specs(
    emit: Emit, config: ExportConfig, anchor: EffectiveAnchor, window: Window
) -> list[QuerySpec]:
    """The windowed specs as the horizon compile composed them before the change."""
    assert config.dimensional is not None
    election = resolve_election(emit.sidecar, config.keys)
    specs: list[QuerySpec] = []
    for decl, end, start in zip(
        config.dimensional.tables,
        horizon_specs(emit, config, anchor, election, window.end_ns - 1),
        horizon_specs(emit, config, anchor, election, window.start_ns - 1),
        strict=True,
    ):
        delivery = window_delivery_class(decl, config.dimensional, emit.sidecar)
        if delivery == "snapshot":
            specs.append(replace(end, write_mode="replace"))
            continue
        sql = compose_window_delta_sql(
            end.sql, start.sql, [col.name for col in decl.columns]
        )
        specs.append(replace(end, parts=(sql,), write_mode=delivery))
    return specs


def compile_specs(
    emit: Emit,
    config: ExportConfig,
    anchor: EffectiveAnchor,
    window: Window | None,
) -> list[QuerySpec]:
    """The compile under test: windowed, or the one-shot when `window` is None."""
    assert config.dimensional is not None
    return build_query_specs(
        emit,
        config.dimensional,
        anchor,
        window,
        discard_notice_sink,
        None,
        election=resolve_election(emit.sidecar, config.keys),
        tables=None,
    )


def main() -> int:
    print_diagnosis()
    config = ExportConfig.model_validate(yaml.safe_load(SAMPLE_CONFIG))
    assert config.incremental is not None
    work = Path(tempfile.mkdtemp(prefix="phase1_demo_"))
    recipe = work / "recipe"
    recipe.mkdir()
    build_recipe_emit(recipe)
    emit_dir = slice_emit(recipe, work / "bounded", TAPE_END)
    profile = work / "profile.json"
    rows: list[tuple[str, QuerySpec, bool]] = []
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None
        one_shot_sql = {
            spec.table_name: spec.sql
            for spec in compile_specs(emit, config, anchor, None)
        }
        for index in range(WINDOWS):
            window = derive_window(index, config.incremental, anchor)
            actual = compile_specs(emit, config, anchor, window)
            expected = pre_change_specs(emit, config, anchor, window)
            for got, want in zip(actual, expected, strict=True):
                same = got.write_mode == want.write_mode and emit.query(
                    got.sql, ()
                ) == emit.query(want.sql, ())
                rows.append((window.label, got, same))
    # measure_query_peak opens its own one-thread connection: the emit is closed.
    one_shot = {
        name: measure_query_peak(emit_dir, (sql,), profile)[0]
        for name, sql in one_shot_sql.items()
    }
    print("\nDay drip of the recipe emit: peak buffer memory, one thread (MiB)")
    print(f"  {'window':<18} {'table':<20} {'mode':<8} {'window':>8} {'one-shot':>9}")
    for label, spec, same in rows:
        peak, _ = measure_query_peak(emit_dir, spec.parts, profile)
        print(
            f"  {label:<18} {spec.table_name:<20} {spec.write_mode:<8}"
            f" {peak / MIB:>8.1f} {one_shot[spec.table_name] / MIB:>9.1f}"
            f"{'' if same else '  ROWS DIFFER'}"
        )
    mismatches = sum(not same for _, _, same in rows)
    if mismatches:
        print(f"FAIL: {mismatches} windowed specs differ from the pre-change rows")
        return 1
    print("\nSUCCESS: every window delivers the pre-change composition's rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
