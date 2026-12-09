#!/usr/bin/env python
"""
Demo: the shipped manifest restamped to the uploaded release, the port ledger
empty, and the datasets workflow running on every PR. Offline.

  (a) Every shipped manifest entry is stamped at
      `SUPPORTED_BASE_FORMAT_VERSION` and its url names
      `<RELEASE>/<name>.tar.gz`.
  (b) Its sha256 and size_bytes equal a fresh build's: each pack is rebuilt
      through the builder's `build_pack` (reading the gitignored
      `docs/examples/<name>/bundle`) into a temporary directory, and the
      builder's stamp is compared with the manifest's.
  (c) Prints `fabulexa-forge datasets list`.
  (d) `tests/port_ledger.yaml` loads, through the ledger plugin's own loader,
      as a ledger with no entry.
  (e) `.github/workflows/datasets.yml` carries no `head_ref` condition.

Needs the three bundles in `docs/examples/<name>/bundle`. Exit 0 only when
every claim holds.

Sprint: marketplace-and-the-pack
Phase: 4

Run from the worktree root:
    timeout 300 uv run python \
        docs/sprints/marketplace-and-the-pack/demos/phase_4_release.py
"""

from __future__ import annotations

import importlib
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.cli import main as forge_main
from fabulexa_forge.datasets.manifest import load_manifest

if TYPE_CHECKING:
    from types import ModuleType

    from fabulexa_forge.datasets.models import DatasetEntry

_DEMOS = Path(__file__).resolve().parent
REPO = _DEMOS.parents[3]
sys.path[:0] = [str(_DEMOS), str(REPO / "tests" / "_support")]
packs = importlib.import_module("phase_3_packs")
port_ledger = importlib.import_module("port_ledger")

EXAMPLES = REPO / "docs" / "examples"
LEDGER = REPO / "tests" / "port_ledger.yaml"
WORKFLOW = REPO / ".github" / "workflows" / "datasets.yml"

#: The release the packs were uploaded to.
RELEASE = "datasets-v11"


def check_stamps(entry: DatasetEntry) -> list[str]:
    """The entry's version and url are the release's."""
    failures: list[str] = []
    if entry.base_format_version != SUPPORTED_BASE_FORMAT_VERSION:
        failures.append(
            f"{entry.name}: base_format_version {entry.base_format_version}"
            " is not the supported one"
        )
    suffix = f"/{RELEASE}/{entry.name}.tar.gz"
    if not entry.url.endswith(suffix):
        failures.append(f"{entry.name}: url {entry.url} does not end {suffix}")
    print(f"  {entry.name}: {entry.url}")
    return failures


def check_rebuild(builder: ModuleType, entry: DatasetEntry) -> list[str]:
    """A fresh build's sha256, size and version equal the manifest's."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / f"{entry.name}.tar.gz"
        stamp = builder.build_pack(entry, EXAMPLES / entry.name, out)
    print(
        f"  {entry.name}: rebuilt sha256 {stamp.sha256}, {stamp.size_bytes} bytes;"
        f" manifest sha256 {entry.sha256}, {entry.size_bytes} bytes"
    )
    built = (stamp.sha256, stamp.size_bytes, stamp.base_format_version)
    stamped = (entry.sha256, entry.size_bytes, entry.base_format_version)
    return [] if built == stamped else [f"{entry.name}: rebuild {built} != {stamped}"]


def check_ledger_empty() -> list[str]:
    """The ledger loads, through the plugin's loader, with no entry."""
    ledger = port_ledger.load_ledger(LEDGER)
    print(f"  port ledger entries: {len(ledger)}")
    return [] if not ledger else [f"port ledger lists {sorted(ledger)}"]


def check_workflow_unskipped() -> list[str]:
    """The datasets workflow has no `head_ref` condition."""
    skipped = "head_ref" in WORKFLOW.read_text()
    print(f"  datasets workflow names head_ref: {skipped}")
    return [f"{WORKFLOW.name} still names head_ref"] if skipped else []


def main() -> int:
    """Run every check; exit 0 only when all hold."""
    entries = load_manifest().datasets
    builder = packs.load_builder()
    failures: list[str] = []

    print(f"(a) stamps at the supported version, urls in {RELEASE}")
    for entry in entries:
        failures += check_stamps(entry)

    print("(b) sha256 and size equal a fresh build's")
    for entry in entries:
        failures += check_rebuild(builder, entry)

    print("(c) fabulexa-forge datasets list")
    list_exit = forge_main(["datasets", "list"])
    if list_exit != 0:
        failures.append(f"datasets list exited {list_exit}")

    print("(d) the port ledger")
    failures += check_ledger_empty()

    print("(e) the datasets workflow")
    failures += check_workflow_unskipped()

    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(f"SUCCESS: {len(entries)} entries stamped to {RELEASE} and rebuilt equal;")
    print("  the port ledger is empty; the datasets workflow runs on every PR")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
