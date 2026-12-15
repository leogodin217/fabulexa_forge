#!/usr/bin/env python
"""
Demo: the reference gate checks a source export on its manifest.

1. A clean source export: the config declares no `fk:`, so the gate alone has
   nothing to check (exit 4); given the manifest, it checks every reference on
   the rows and passes (exit 0).
2. A copy whose manifest says the orders' customers are couriers: the gate
   fails (exit 1), naming the column and the values with no row there.
3. A manifest that is not there: could not gate (exit 3), never a pass.

Sprint: title-and-references
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/title-and-references/demos/phase_3_reference_gate.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

SOURCE_CONFIG = """
title: "Parcel shop: application database"
mode: source
source:
  tables:
    - {name: customers, kind: customer}
    - {name: agency_couriers, kind: courier, where: {origin: "arrives:agency"}}
    - {name: orders, kind: order}
    - {name: decisions, kind: engine__decision}
  events:
    name: change_log
    sources:
      - {kind: customer}
      - {kind: order}
"""


def gate(config: Path, dataset: Path, *option: str) -> tuple[int, dict[str, Any]]:
    """`refs_resolve.py` as the harness starts it: (exit code, report)."""
    proc = subprocess.run(
        [sys.executable, "tools/qa/refs_resolve.py", str(config), str(dataset)]
        + list(option),
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout)


def show(report: dict[str, Any]) -> None:
    """Print each manifest entry with what the gate made of it."""
    for edge in report["manifest"]["results"]:
        when = edge["when"]
        condition = "" if when is None else f" when {when['column']}={when['value']}"
        verdict = "FAIL" if edge["fail"] else edge["status"]
        counts = (
            f" ({edge['orphan_value_count']} of {edge['value_count']} values orphaned)"
            if edge["status"] == "checked"
            else ""
        )
        print(
            f"  {edge['table']}.{edge['column']} ->"
            f" {edge['target']}.{edge['target_key']}{condition}: {verdict}{counts}"
        )


def write_wrong_manifest(manifest: Path, wrong: Path) -> None:
    """Copy `manifest` to `wrong`, its `orders.customer` pointed at the couriers."""
    document = json.loads(manifest.read_text(encoding="utf-8"))
    (entry,) = [
        entry
        for table in document["tables"]
        for column in table["columns"]
        if (table["name"], column["name"]) == ("orders", "customer")
        for entry in column["references"]
    ]
    entry["table"] = "agency_couriers"
    wrong.write_text(json.dumps(document), encoding="utf-8")


def main() -> int:
    """Export once, then gate the clean, the wrong and the missing manifest."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_spanning(emit, None)
        config = work / "source.yaml"
        config.write_text(SOURCE_CONFIG, encoding="utf-8")
        dataset = work / "shop.duckdb"
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = forge(
                ["export", str(emit), str(config), str(dataset), "--fmt", "duckdb"]
            )
        assert code == 0, output.getvalue()
        manifest = work / "shop-source-manifest.json"

        print("1. the clean export")
        code, _ = gate(config, dataset)
        print(f"  config alone: exit {code}, nothing declared")
        assert code == 4
        code, report = gate(config, dataset, "--manifest", str(manifest))
        show(report)
        print(f"  with the manifest: exit {code}")
        assert code == 0

        print("2. the manifest names a wrong target")
        wrong = work / "wrong-manifest.json"
        write_wrong_manifest(manifest, wrong)
        code, report = gate(config, dataset, "--manifest", str(wrong))
        show(report)
        print(f"  exit {code}")
        assert code == 1

        print("3. no manifest")
        code, report = gate(config, dataset, "--manifest", str(work / "absent.json"))
        print(f"  exit {code}, ungated")
        assert code == 3
    print("SUCCESS: the gate checks a source export's references on its rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
