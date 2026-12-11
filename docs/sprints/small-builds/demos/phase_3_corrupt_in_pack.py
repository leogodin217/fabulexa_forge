#!/usr/bin/env python
"""
Demo: a dataset pack carries its corrupt config.

In a scratch tree the demo writes a dataset directory (the spanning fixture
emit as its bundle, a base-mode export config and a `corrupt.yaml`) and a
manifest entry listing both configs, then:

1. builds the pack through the builder's own entry point (`main`), with the
   builder pointed at the scratch tree and the scratch entry — the shipped
   manifest is empty by design, so the demo supplies its own entry;
2. prints the archive's member list (`corrupt.yaml` at the root);
3. extracts the pack and runs `fabulexa-forge corrupt` on the extracted
   `bundle/` with the extracted `corrupt.yaml`: exit 0, `defects.json`
   written, naming the declared operation.

Sprint: small-builds
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/small-builds/demos/phase_3_corrupt_in_pack.py
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tarfile
import tempfile
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION  # noqa: E402
from fabulexa_forge.datasets.models import DatasetManifest  # noqa: E402

CLI = Path(sys.executable).parent / "fabulexa-forge"
DATASET = "demo-pack"

SAMPLE_EXPORT_CONFIG = """
mode: base
"""

SAMPLE_CORRUPT_CONFIG = """
seed: 1
operations:
  - kind: null_cells
    name: null_decision_run
    target:
      table: records__engine__decision
      where: {record_id: x02}
      columns: [prop__run]
    amount: { rate: 1.0 }
"""


def _load_builder() -> types.ModuleType:
    """Load tools/build_dataset_pack.py as a module (tools/ is not a package)."""
    path = REPO / "tools" / "build_dataset_pack.py"
    spec = importlib.util.spec_from_file_location("build_dataset_pack", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _write_dataset(example_dir: Path) -> None:
    """Write the scratch dataset directory: bundle triple plus both configs."""
    bundle = example_dir / "bundle"
    bundle.mkdir(parents=True)
    write_spanning(bundle, None)
    (bundle / "ATLAS.md").write_text("# Atlas\n", encoding="utf-8")
    (example_dir / "base.yaml").write_text(SAMPLE_EXPORT_CONFIG, encoding="utf-8")
    (example_dir / "corrupt.yaml").write_text(SAMPLE_CORRUPT_CONFIG, encoding="utf-8")


def _manifest() -> DatasetManifest:
    """A one-entry manifest listing the export and the corrupt config."""
    return DatasetManifest.model_validate(
        {
            "datasets": [
                {
                    "name": DATASET,
                    "description": "Spanning fixture with a corrupt config.",
                    "url": f"https://example.com/{DATASET}.tar.gz",
                    "sha256": "0" * 64,
                    "size_bytes": 1,
                    "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
                    "configs": ["base.yaml", "corrupt.yaml"],
                    "commands": [
                        "fabulexa-forge corrupt {dir}/bundle"
                        " --config {dir}/corrupt.yaml --out corrupted/"
                    ],
                }
            ]
        }
    )


def main() -> int:
    builder = _load_builder()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_dataset(root / "docs" / "examples" / DATASET)
        manifest = _manifest()
        builder._REPO_ROOT = root
        builder.load_manifest = lambda: manifest

        print("== 1. build through the builder's entry point ==")
        out_dir = root / "out"
        exit_code = builder.main([DATASET, "--out", str(out_dir)])
        assert exit_code == 0, exit_code
        archive_path = out_dir / f"{DATASET}.tar.gz"

        print("\n== 2. archive members ==")
        extracted = root / "extracted"
        with tarfile.open(archive_path, mode="r:gz") as archive:
            names = [member.name for member in archive.getmembers()]
            archive.extractall(extracted, filter="data")
        for name in names:
            print(f"  {name}")
        assert "corrupt.yaml" in names, names

        print("\n== 3. corrupt the extracted bundle with the extracted corrupt.yaml ==")
        corrupted = root / "corrupted"
        result = subprocess.run(
            [
                str(CLI),
                "corrupt",
                str(extracted / "bundle"),
                "--config",
                str(extracted / "corrupt.yaml"),
                "--out",
                str(corrupted),
            ],
            capture_output=True,
            text=True,
        )
        print(f"  exit code: {result.returncode}")
        if result.returncode != 0:
            print(f"FAIL: fabulexa-forge corrupt: {result.stderr}")
            return 1
        defects_path = corrupted / "defects.json"
        assert defects_path.is_file(), defects_path
        defects_text = defects_path.read_text(encoding="utf-8")
        json.loads(defects_text)
        assert "null_decision_run" in defects_text
        print(f"  defects.json written ({len(defects_text)} bytes)")
        print("  it names the declared operation null_decision_run")

    print("\nSUCCESS: the pack carries corrupt.yaml and it corrupts the packed bundle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
