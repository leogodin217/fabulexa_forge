#!/usr/bin/env python
"""
Demo: a type-2 version whose any-kind reference repeats the previous version's
id (in another kind) is merged, and the type-2 table is honest at a horizon.
On the any-kind same-id emit, exports a type-2 table over `engine__queue`
projecting `head` and `depth` and prints each queue's versions: q01 holds 3 (0,
10 s, 30 s; valid_to 10 s, 30 s, NULL), q02 4. Then, on the security-logs
emit, compiles the type-2 table over the truncated tape at two horizons and
prints that each holds the full export's versions starting at or before it
(valid_to NULL on each host's last). Succeeds when both match.
Sprint: dimensional-scd2-output-boundaries
Phase: 2

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._scd2_emits import (  # noqa: E402
    SECOND_NS,
    write_any_kind_same_id_emit,
    write_lifecycle_dimension_emit,
)
from fabulexa_forge.config.models import (  # noqa: E402
    DimensionalConfig,
    ExportConfig,
    TableDecl,
)
from fabulexa_forge.derivations.guard import require_single_branch  # noqa: E402
from fabulexa_forge.derivations.truncated_tape import (  # noqa: E402
    open_truncated_tape,
)
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    build_query_specs,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

QUEUE_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_queue
      role: dim
      scd: type2
      source: {grain: records, kind: engine__queue}
      key: [queue_id, valid_from]
      columns:
        - {name: queue_id, from: record_id}
        - {name: head, from: prop__head}
        - {name: depth, from: prop__depth}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

HOST_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_host
      role: dim
      scd: type2
      source: {grain: records, kind: host}
      key: [host_id, valid_from]
      columns:
        - {name: host_id, from: record_id}
        - {name: os_version, from: prop__os_version}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""

RECORDS, FLIPS, CHANGES = 4, 6, 2
HORIZONS = (20 * SECOND_NS, 40 * SECOND_NS)
EXPECTED_QUEUE_STARTS = {
    "q01": [0, 10 * SECOND_NS, 30 * SECOND_NS],
    "q02": [0, 10 * SECOND_NS, 20 * SECOND_NS, 30 * SECOND_NS],
}
EXPECTED_Q01_ENDS = [10 * SECOND_NS, 30 * SECOND_NS, None]


def _table(config_yaml: str) -> TableDecl:
    """The one table of a dimensional config."""
    config = ExportConfig.model_validate(yaml.safe_load(config_yaml))
    assert config.dimensional is not None
    return config.dimensional.tables[0]


def _versions(
    emit_dir: Path, table_decl: TableDecl, at: int | None
) -> dict[str, list[dict]]:
    """Compile `table_decl` over the full emit, or the truncated tape at `at`;
    each record's versions by valid_from."""
    record_key = table_decl.key[0]
    with open_emit(emit_dir) as emit:
        compiled, base_relations = emit, None
        if at is not None:
            tape = open_truncated_tape(
                emit.sidecar, require_single_branch(emit.sidecar), at
            )
            compiled, base_relations = (
                emit.with_sidecar(tape.sidecar),
                tape.base_relations,
            )
        (spec,) = build_query_specs(
            compiled,
            DimensionalConfig(tables=[table_decl]),
            None,
            None,
            lambda _notice: None,
            base_relations,
            tables=None,
        )
        rows = compiled.query_arrow(spec.sql, ()).to_pylist()
    by_record: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda row: (row[record_key], row["valid_from"])):
        by_record.setdefault(row[record_key], []).append(row)
    return by_record


def _seconds(value: int | None) -> str:
    """A sim time in seconds, or NULL."""
    return "NULL" if value is None else f"{value // SECOND_NS} s"


def _queue_merge(emit_dir: Path) -> bool:
    """Print each queue's versions; whether they match the merge."""
    by_queue = _versions(emit_dir, _table(QUEUE_CONFIG), None)
    for queue, versions in by_queue.items():
        print(f"{queue}: {len(versions)} versions")
        for row in versions:
            print(
                f"  valid_from {_seconds(row['valid_from'])}"
                f"  valid_to {_seconds(row['valid_to'])}"
                f"  head {row['head']}  depth {row['depth']}"
            )
    starts = {q: [row["valid_from"] for row in v] for q, v in by_queue.items()}
    q01_ends = [row["valid_to"] for row in by_queue["q01"]]
    return starts == EXPECTED_QUEUE_STARTS and q01_ends == EXPECTED_Q01_ENDS


def _expected_at(full: dict[str, list[dict]], at: int) -> dict[str, list[dict]]:
    """The full export's versions starting at or before `at`, last left open."""
    expected: dict[str, list[dict]] = {}
    for record, versions in full.items():
        kept = [dict(row) for row in versions if row["valid_from"] <= at]
        if kept:
            kept[-1]["valid_to"] = None
            expected[record] = kept
    return expected


def _horizons(emit_dir: Path) -> bool:
    """Print each horizon's comparison; whether every horizon matches."""
    table_decl = _table(HOST_CONFIG)
    full = _versions(emit_dir, table_decl, None)
    full_count = sum(len(v) for v in full.values())
    matched = True
    for at in HORIZONS:
        truncated = _versions(emit_dir, table_decl, at)
        same = truncated == _expected_at(full, at)
        count = sum(len(v) for v in truncated.values())
        print(
            f"horizon {_seconds(at)}: {count} of {full_count} versions,"
            f" equal to the full export's up to it: {same}"
        )
        matched = matched and same
    return matched


def main() -> int:
    """Build both emits, show the merge and the horizon reading."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        any_kind = root / "any_kind"
        any_kind.mkdir()
        write_any_kind_same_id_emit(any_kind)
        merged = _queue_merge(any_kind)
        lifecycle = root / "lifecycle"
        lifecycle.mkdir()
        write_lifecycle_dimension_emit(lifecycle, RECORDS, FLIPS, CHANGES)
        honest = _horizons(lifecycle)

    if not merged:
        print("FAIL: the queue versions do not match the any-kind merge")
        return 1
    if not honest:
        print("FAIL: a horizon's type-2 table differs from the full export's")
        return 1
    print(
        "SUCCESS: q01 merges its repeated-id version (3 versions), q02 keeps it"
        " (4); each horizon holds the full export's versions up to it."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
