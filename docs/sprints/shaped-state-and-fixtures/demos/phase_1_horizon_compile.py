#!/usr/bin/env python
"""
Demo: the source horizon compile — the windowed compile unchanged, shaped
`state(T)` over a source shape on it.

`--capture PATH` writes the windowed digest: every windowed source spec's
fields (`build_windowed_source_query_specs`) and its notices, for the spanning
source shape over windows [0, 0), [0, 20), [20, 50), [50, 100), [100, 10_000)
and the whole tape (every table, then a two-table selection), the bed world's
`source-event-log` recipe over its daily windows, and the state-test emit's
two source shapes over [0, 12) and [12, 101). Run once on the unmodified tree
to write `phase_1_windowed_baseline.json`.

With no flag: recomputes the digest and prints `windowed specs identical: N of
N` against the baseline (exit 1 on any difference); then, on the spanning
fixtures (conformant, and the conflicting copy under `keys: {customer:
record_index}`), prints per T whether each `state(T)` table equals the
previous path's (tape at T, plan over its sidecar view, the full-export
compile, the plain base-relations rewrite) and the `elected-key-duplicate`
counts of `state(T)` and of `window(max(0, T - 20), T + 1)`; then the wide
emit's state-log peak ratio against the one-shot log's (limit 7.5).

Sprint: shaped-state-and-fixtures
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/shaped-state-and-fixtures/demos/
        phase_1_horizon_compile.py [--capture PATH]
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import tempfile
from collections.abc import Mapping
from datetime import datetime
from functools import partialmethod
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.notices import RecordingNoticeSink, discard_notice_sink  # noqa: E402
from _support.query_peak import measure_query_peak  # noqa: E402
from _support.spanning import CONFLICTING_K01_ROW, write_spanning  # noqa: E402
from derivations._fold_emits import write_wide_fold_emit  # noqa: E402
from playback._shaped_fixtures import (  # noqa: E402
    build_state_test_emit,
    state_source_events_shape_config,
    state_source_shape_config,
)
from recipes._recipe_fixture import DAY, build_recipe_emit  # noqa: E402

from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.derivations import (  # noqa: E402
    open_truncated_tape,
    require_single_branch,
)
from fabulexa_forge.exporters.base_relations import apply_base_relations  # noqa: E402
from fabulexa_forge.exporters.election import resolve_election  # noqa: E402
from fabulexa_forge.exporters.source.engine import (  # noqa: E402
    build_source_query_specs,
    build_windowed_source_query_specs,
)
from fabulexa_forge.exporters.source.plan import build_source_plan  # noqa: E402
from fabulexa_forge.incremental.windows import Window  # noqa: E402
from fabulexa_forge.playback.shaped import open_shaped_playback  # noqa: E402
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence

    import pyarrow as pa

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.playback.shaped import ShapedPlayback

BASELINE = Path(__file__).resolve().parent / "phase_1_windowed_baseline.json"
ELECTED_KEY_DUPLICATE = "elected-key-duplicate"

SPANNING_CONFIG = """\
mode: source
source:
  tables:
    - name: customers
      kind: customer
    - name: couriers
      kind: courier
    - name: depots
      kind: depot
    - name: orders
      kind: order
    - name: parcels
      kind: parcel
    - name: holders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: log
    sources:
      - kind: customer
      - kind: courier
      - kind: depot
      - kind: order
      - kind: parcel
      - membership: {kind: courier, property: capacity__holders}
"""
SPANNING_WINDOWS = ((0, 0), (0, 20), (20, 50), (50, 100), (100, 10_000))
SPANNING_SELECTION = frozenset({"orders", "log"})
BED_WORLD_RECIPE = (
    _REPO_ROOT / "examples" / "recipes" / "source" / "source-event-log" / "config.yaml"
)
STATE_TEST_WINDOWS = ((0, 12), (12, 101))
CONFORMANT_TS = (0, 5, 20, 30, 50, 60, 99, 100, 150)
CONFLICTING_TS = (0, 5, 30, 50, 99, 100, 150)
WIDE_KIND = "host"
WIDE_CONFIG = ExportConfig.model_validate(
    {
        "mode": "source",
        "source": {"events": {"name": "host_log", "sources": [{"kind": WIDE_KIND}]}},
    }
)
WIDE_STATE_AT = 199
PEAK_RATIO_LIMIT = 7.5


def spanning_config(keys: dict[str, str] | None) -> ExportConfig:
    """The spanning source shape: every table and an event log, `keys` elected."""
    raw = yaml.safe_load(SPANNING_CONFIG)
    if keys is not None:
        raw["keys"] = keys
    return ExportConfig.model_validate(raw)


def emit_anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "every digest fixture declares a runtime block"
    return anchor


def jsonable(value: object) -> object:
    """A JSON-ready rendering of a spec field value (dataclasses, maps, tuples)."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: jsonable(getattr(value, field.name))
            for field in dataclasses.fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, frozenset | set):
        return sorted(jsonable(item) for item in value)  # type: ignore[type-var]
    if isinstance(value, tuple | list):
        return [jsonable(item) for item in value]
    return value


def windowed_entry(
    label: str,
    emit_dir: Path,
    config: ExportConfig,
    bounds: tuple[int, int],
    tables: Collection[str] | None,
) -> dict[str, object]:
    """One windowed compile's digest: its specs' fields and its notices."""
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        specs = build_windowed_source_query_specs(
            emit,
            config,
            emit_anchor(emit),
            resolve_election(emit.sidecar, config.keys),
            Window(index=None, start_ns=bounds[0], end_ns=bounds[1], label=""),
            sink,
            tables=tables,
        )
    return {
        "case": label,
        "window": list(bounds),
        "tables": None if tables is None else sorted(tables),
        "notices": [[notice.code, notice.message] for notice in sink.notices],
        "specs": [jsonable(spec) for spec in specs],
    }


def windowed_digest(work: Path) -> list[dict[str, object]]:
    """Every windowed compile of the digest's fixtures and windows."""
    entries: list[dict[str, object]] = []
    spanning = work / "spanning"
    spanning.mkdir()
    write_spanning(spanning, None)
    with open_emit(spanning) as emit:
        slice_at = emit.sidecar.branches()[0].slice_at
    assert slice_at is not None
    config = spanning_config(None)
    for tables in (None, SPANNING_SELECTION):
        for bounds in (*SPANNING_WINDOWS, (0, slice_at + 1)):
            entries.append(windowed_entry("spanning", spanning, config, bounds, tables))

    bed_world = work / "bed_world"
    bed_world.mkdir()
    build_recipe_emit(bed_world)
    recipe = load_export_config(BED_WORLD_RECIPE)
    for day in range(4):
        bounds = (day * DAY, (day + 1) * DAY)
        entries.append(windowed_entry("bed-world", bed_world, recipe, bounds, None))

    state_test = work / "state_test"
    state_test.mkdir()
    build_state_test_emit(state_test)
    for label, shape in (
        ("state-test-tables", state_source_shape_config()),
        ("state-test-events", state_source_events_shape_config()),
    ):
        for bounds in STATE_TEST_WINDOWS:
            entries.append(windowed_entry(label, state_test, shape, bounds, None))
    return entries


def compare_digest(
    baseline: Sequence[dict[str, object]], current: Sequence[dict[str, object]]
) -> tuple[int, int, list[str]]:
    """(identical specs, baseline specs, each difference named)."""
    total = sum(len(entry["specs"]) for entry in baseline)  # type: ignore[arg-type]
    identical = 0
    differences: list[str] = []
    if len(baseline) != len(current):
        differences.append(f"entry count {len(current)} != {len(baseline)}")
    for before, after in zip(baseline, current, strict=False):
        name = f"{before['case']} {before['window']} tables={before['tables']}"
        if before["notices"] != after["notices"]:
            differences.append(f"{name}: notices differ")
        before_specs = before["specs"]
        after_specs = after["specs"]
        assert isinstance(before_specs, list) and isinstance(after_specs, list)
        if len(before_specs) != len(after_specs):
            differences.append(f"{name}: spec count differs")
        for old, new in zip(before_specs, after_specs, strict=False):
            if old == new:
                identical += 1
            else:
                differences.append(f"{name}: spec {old['table_name']} differs")
    return identical, total, differences


def reference_state(
    emit: Emit, config: ExportConfig, at_sim_time: int
) -> dict[str, pa.Table]:
    """The previous `state(T)` path over a source shape, every table."""
    fork_path = require_single_branch(emit.sidecar)
    tape = open_truncated_tape(emit.sidecar, fork_path, at_sim_time)
    plan = build_source_plan(
        emit.with_sidecar(tape.sidecar),
        config,
        emit_anchor(emit),
        resolve_election(emit.sidecar, config.keys),
        discard_notice_sink,
    )
    return {
        spec.table_name: emit.query_arrow(
            apply_base_relations(spec.sql, tape.base_relations), ()
        )
        for spec in build_source_query_specs(plan)
    }


def elected_key_count(sink: RecordingNoticeSink, start: int) -> int:
    """The `elected-key-duplicate` notices the sink received from `start` on."""
    return sum(
        1 for notice in sink.notices[start:] if notice.code == ELECTED_KEY_DUPLICATE
    )


def state_line(
    head: ShapedPlayback,
    sink: RecordingNoticeSink,
    emit: Emit,
    config: ExportConfig,
    at_sim_time: int,
) -> tuple[str, bool]:
    """One T's line: state == reference per table, both elected-key counts."""
    reference = reference_state(emit, config, at_sim_time)
    mark = len(sink.notices)
    state = head.state(at_sim_time)
    state_count = elected_key_count(sink, mark)
    mark = len(sink.notices)
    head.window(max(0, at_sim_time - 20), at_sim_time + 1)
    window_count = elected_key_count(sink, mark)
    equal = {table.name: table.table.equals(reference[table.name]) for table in state}
    ok = all(equal.values()) and list(equal) == list(reference)
    cells = " ".join(
        f"{name}:{'eq' if same else 'DIFF'}" for name, same in equal.items()
    )
    return (
        f"  T={at_sim_time:<4} {cells}  {ELECTED_KEY_DUPLICATE}:"
        f" state={state_count} window={window_count}",
        ok,
    )


def spanning_state(work: Path, label: str, conflicting: bool) -> bool:
    """Print every listed T's state-versus-reference line for one spanning emit."""
    emit_dir = work / label
    emit_dir.mkdir()
    write_spanning(emit_dir, CONFLICTING_K01_ROW if conflicting else None)
    config = spanning_config({"customer": "record_index"} if conflicting else None)
    sink = RecordingNoticeSink()
    print(f"spanning {label}:")
    ok = True
    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(
            emit, config, emit_anchor(emit), sink, supplements=()
        )
        for at_sim_time in CONFLICTING_TS if conflicting else CONFORMANT_TS:
            line, equal = state_line(head, sink, emit, config, at_sim_time)
            print(line)
            ok = ok and equal
    return ok


def capturing_query_arrow(
    self: Emit,
    captured: list[str],
    original: Callable[[Emit, str, tuple[object, ...]], pa.Table],
    sql: str,
    parameters: tuple[object, ...],
) -> pa.Table:
    """`Emit.query_arrow`, recording each SQL it runs in `captured`."""
    captured.append(sql)
    return original(self, sql, parameters)


def wide_peak_ratio(work: Path) -> float:
    """The wide emit's `state(199)` log peak over its one-shot log's peak."""
    emit_dir = work / "wide"
    emit_dir.mkdir()
    write_wide_fold_emit(
        emit_dir,
        kind=WIDE_KIND,
        records=40,
        tracked_count=12,
        changes_per_property=20,
        seed=7,
    )
    anchor = resolve_effective_anchor(None, None, datetime(2026, 1, 1), "UTC")
    assert anchor is not None
    captured: list[str] = []
    original = Emit.query_arrow
    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(
            emit, WIDE_CONFIG, anchor, discard_notice_sink, supplements=()
        )
        Emit.query_arrow = partialmethod(  # type: ignore[method-assign,assignment]
            capturing_query_arrow, captured, original
        )
        try:
            head.state(WIDE_STATE_AT)
        finally:
            Emit.query_arrow = original  # type: ignore[method-assign]
        plan = build_source_plan(
            emit,
            WIDE_CONFIG,
            anchor,
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
        )
    (state_sql,) = captured
    (one_shot_spec,) = [s for s in build_source_query_specs(plan) if s.event_log]
    state_peak, _ = measure_query_peak(emit_dir, (state_sql,), work / "s.json")
    one_shot_peak, _ = measure_query_peak(
        emit_dir, one_shot_spec.parts, work / "o.json"
    )
    print(f"wide state-log peak: {state_peak:,} / {one_shot_peak:,} bytes", end="")
    return state_peak / one_shot_peak


def main() -> int:
    """Capture the digest, or check it and show shaped state on the compile."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, help="write the windowed digest")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        digest = windowed_digest(work)
        if args.capture is not None:
            args.capture.write_text(json.dumps(digest, indent=1) + "\n")
            specs = sum(len(entry["specs"]) for entry in digest)  # type: ignore[arg-type]
            print(f"captured {len(digest)} windowed compiles, {specs} specs")
            return 0

        baseline = json.loads(BASELINE.read_text())
        identical, total, differences = compare_digest(baseline, digest)
        print(f"windowed specs identical: {identical} of {total}")
        for difference in differences:
            print(f"  DIFFERENCE: {difference}")
        if differences or identical != total:
            return 1

        state_work = work / "state"
        state_work.mkdir()
        ok = spanning_state(state_work, "conformant", conflicting=False)
        ok = spanning_state(state_work, "conflicting", conflicting=True) and ok
        ratio = wide_peak_ratio(work)
        print(f" = {ratio:.2f}x (limit {PEAK_RATIO_LIMIT})")
    if not ok or ratio > PEAK_RATIO_LIMIT:
        print("FAILURE: a state table differs from the reference, or the peak ratio")
        return 1
    print("SUCCESS: windowed compile unchanged; state(T) equals the previous path")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
