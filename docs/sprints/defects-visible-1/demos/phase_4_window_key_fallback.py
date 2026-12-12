#!/usr/bin/env python
"""
Demo: a drip of a marked bundle with a duplicated record delivers the
repeating windows as snapshots, and drains to the one-shot export.

1. Writes the spanning fixture and corrupts it with `duplicate_rows` on order
   `o02` (created at 25), so `records__order` repeats `o02` from then on.
2. Drips the dimensional config below (`fact_order`, an upsert-keyed records
   fact over `order`, plus a snapshot customer dim) with `--next` in the
   sim-time regime (`sim_period_ns: 20`) to drained, printing each window's
   per-table deliveries and its `window-key-duplicate` notices.
3. Exports the same bundle one-shot and compares the drained warehouse with
   it, table by table.
4. Strips the bundle's `forge_corruption` marker and shows the same drip
   refusing with WindowKeyDuplicate.

Sprint: defects-visible-1
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/defects-visible-1/demos/phase_4_window_key_fallback.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.duckdb_introspect import canonical_tables  # noqa: E402
from _support.notices import RecordingNoticeSink, discard_notice_sink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.errors import ExportError  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    build_query_specs,
    export_dimensional,
)
from fabulexa_forge.incremental.driver import export_incremental_next  # noqa: E402
from fabulexa_forge.notices import WINDOW_KEY_DUPLICATE  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

CORRUPT_CONFIG = """
seed: 5
operations:
  - kind: duplicate_rows
    name: dup_order
    target: {table: records__order, where: {record_id: o02}}
    amount: {count: 1}
"""

EXPORT_CONFIG = """
mode: dimensional
incremental: {sim_period_ns: 20}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_id]
      columns:
        - {name: customer_id, from: record_id}
        - {name: segment, from: prop__segment}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - {name: state, from: prop__state__fulfilment}
        - name: customer_id
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
"""

MAX_WINDOWS = 30


def _corrupt(clean: Path, work: Path) -> Path:
    """Corrupt `clean` with `CORRUPT_CONFIG` through the CLI."""
    config = work / "corrupt.yaml"
    config.write_text(CORRUPT_CONFIG)
    out = work / "marked"
    code = forge(["corrupt", str(clean), "--config", str(config), "--out", str(out)])
    if code != 0:
        raise SystemExit(f"FAILED: corrupt exited {code}")
    return out


def _strip_marker(bundle: Path, dest: Path) -> Path:
    """A copy of `bundle` at `dest` without its `forge_corruption` member."""
    shutil.copytree(bundle, dest)
    sidecar_path = dest / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    del sidecar["forge_corruption"]
    sidecar_path.write_text(json.dumps(sidecar, sort_keys=True, indent=2) + "\n")
    return dest


def _drip(bundle: Path, config: ExportConfig, warehouse: Path) -> int:
    """`--next` to drained, printing each window's deliveries and notices;
    the number of window-key-duplicate notices delivered."""
    dimensional = config.dimensional
    assert dimensional is not None
    delivered = 0
    with open_emit(bundle) as emit:
        for _ in range(MAX_WINDOWS):
            sink = RecordingNoticeSink()
            outcome = export_incremental_next(
                emit, config, warehouse, "duckdb", None, sink, None, supplements=()
            )
            if outcome.status == "drained":
                print("  drained")
                return delivered
            window = outcome.window
            assert window is not None
            specs = build_query_specs(
                emit,
                dimensional,
                None,
                window,
                discard_notice_sink,
                base_relations=None,
                tables=None,
            )
            deliveries = ", ".join(f"{s.table_name}={s.write_mode}" for s in specs)
            print(f"  window [{window.start_ns}, {window.end_ns}): {deliveries}")
            for notice in sink.notices:
                if notice.code == WINDOW_KEY_DUPLICATE:
                    delivered += 1
                    print(f"    notice: {notice.message}")
    raise SystemExit(f"FAILED: the drip did not drain within {MAX_WINDOWS} windows")


def main() -> int:
    config = ExportConfig.model_validate(yaml.safe_load(EXPORT_CONFIG))
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        clean = work / "clean"
        clean.mkdir()
        write_spanning(clean, None)
        marked = _corrupt(clean, work)

        print("drip of the marked bundle (o02 duplicated):")
        notices = _drip(marked, config, work / "drip.duckdb")
        assert notices > 0

        with open_emit(marked) as emit:
            export_dimensional(
                emit,
                config,
                work / "one_shot.duckdb",
                "duckdb",
                None,
                discard_notice_sink,
                None,
                supplements=(),
            )
        drip = canonical_tables(work / "drip.duckdb")
        one_shot = canonical_tables(work / "one_shot.duckdb")
        print("\ndrained warehouse vs one-shot:")
        for name in sorted(one_shot):
            same = drip.get(name) == one_shot[name]
            print(f"  {name:<14} {len(one_shot[name][1])} rows  equal={same}")
        assert drip == one_shot
        o02_rows = [row for row in drip["fact_order"][1] if row[0] == "o02"]
        print(f"  fact_order o02 rows: {o02_rows}")
        assert len(o02_rows) == 2

        unmarked = _strip_marker(marked, work / "unmarked")
        print("\ndrip of the same bundle, marker stripped:")
        try:
            _drip(unmarked, config, work / "unmarked_drip.duckdb")
        except ExportError as error:
            print(f"  refused: {error}")
        else:
            raise SystemExit("FAILED: the unmarked drip did not refuse")

    print(
        "\nSUCCESS: the marked drip snapshots each repeating window, drains to"
        " the one-shot, and the unmarked bundle still refuses"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
