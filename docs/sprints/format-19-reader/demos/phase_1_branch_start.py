#!/usr/bin/env python
"""
Demo: forge reads a branch's start (`forked_at`), checks it in C8, carries it
in export identity and through corrupt, and the dataset catalog says why it is
empty.

Builds two fixture emits with the sidecar builder in a temp dir: a trunk emit
(root branch, `forked_at` null) and a non-root emit (fork_path `trunk@surge`,
parent `trunk`, forked_at 500, slice_at 1000). Both validate. A non-root emit
with a null `forked_at` and one with `forked_at` 1200 each fail C8, and the
demo prints C8's message. A base-mode export of each prints the manifest's
`emit` block and the README identity lines; `corrupt` over the non-root emit
writes a `base.json` whose branches keep `forked_at`; `datasets list` prints
the catalog's empty reason.

Exits 0 when every expectation holds.

Sprint: format-19-reader
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/format-19-reader/demos/phase_1_branch_start.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

from fabulexa_forge.reader.conformance import validate  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

BASE_CONFIG = """
mode: base
"""

CORRUPT_CONFIG = """
seed: 2
operations:
  - kind: null_cells
    name: null_labels
    target:
      category: records
      columns: [prop__label]
    amount: { rate: 1.0 }
"""

_CLI_ENTRY = (
    "import sys; from fabulexa_forge.cli import main; "
    "raise SystemExit(main(sys.argv[1:]))"
)

SURGE_BRANCH: dict[str, object] = {
    "fork_path": "trunk@surge",
    "parent": "trunk",
    "forked_at": 500,
    "slice_at": 1000,
    "replication": "",
}


def build(dest: Path, branch: dict[str, object] | None) -> None:
    """One `item` type, two records on the branch's fork_path: a tracked
    `status` with its history, and an untracked free-text `label`. `branch`
    None writes the builder's default trunk entry."""
    fork_path = "trunk" if branch is None else str(branch["fork_path"])
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
            prop_column(
                "prop__label",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    ids = ("i0", "i1")
    dest.mkdir()
    write_emit(
        dest,
        types=(item,),
        rows={
            "records__item": [
                {
                    **structural_row(record_id, n, 0, 0, "listed", None),
                    "fork_path": fork_path,
                    "prop__status": "open",
                    "prop__label": f"label {n}",
                }
                for n, record_id in enumerate(ids)
            ],
            "history": [
                {
                    **history_row("item", record_id, "status", 0, "open"),
                    "fork_path": fork_path,
                }
                for record_id in ids
            ],
        },
        branches=None if branch is None else [branch],
    )


def failing(emit_dir: Path) -> dict[str, tuple[str, ...]]:
    """Each failing check's id -> its messages."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    return {r.check: r.messages for r in report.results if not r.passed}


def cli(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the fabulexa-forge CLI under this interpreter."""
    return subprocess.run(
        [sys.executable, "-c", _CLI_ENTRY, *args],
        capture_output=True,
        text=True,
        check=False,
    )


def show_export(root: Path, emit_dir: Path, config: Path) -> dict[str, object]:
    """Base-export `emit_dir` to CSV; print and return the manifest's `emit`
    block, and print the README's identity lines."""
    out = root / f"{emit_dir.name}-export"
    out.mkdir()
    result = cli("export", str(emit_dir), str(config), str(out), "--fmt", "csv")
    if result.returncode != 0:
        raise SystemExit(f"export failed: {result.stderr}")
    manifest = json.loads(next(out.glob("*manifest.json")).read_text("utf-8"))
    block: dict[str, object] = manifest["emit"]
    print(f"  manifest emit block: {json.dumps(block)}")
    readme = next(out.glob("*.md")).read_text("utf-8")
    identity = readme.split("## Emit Identity\n\n", 1)[1].split("\n\n", 1)[0]
    for line in identity.splitlines():
        print(f"  README {line}")
    return block


def main() -> int:
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        trunk, surge = root / "trunk", root / "surge"
        build(trunk, None)
        build(surge, SURGE_BRANCH)
        for emit_dir in (trunk, surge):
            fails = failing(emit_dir)
            print(f"validate {emit_dir.name}: failing={sorted(fails)}")
            ok &= not fails

        for name, forked_at in (("surge-null", None), ("surge-late", 1200)):
            emit_dir = root / name
            build(emit_dir, {**SURGE_BRANCH, "forked_at": forked_at})
            fails = failing(emit_dir)
            print(f"validate {name}: failing={sorted(fails)}")
            for message in fails.get("C8", ()):
                print(f"  {message}")
            ok &= "C8" in fails

        base_config = root / "base.yaml"
        base_config.write_text(BASE_CONFIG, encoding="utf-8")
        print("export trunk (mode: base):")
        ok &= show_export(root, trunk, base_config)["forked_at"] is None
        print("export surge (mode: base):")
        surge_block = show_export(root, surge, base_config)
        ok &= surge_block["forked_at"] == 500
        ok &= surge_block["fork_path"] == "trunk@surge"

        corrupt_config = root / "corrupt.yaml"
        corrupt_config.write_text(CORRUPT_CONFIG, encoding="utf-8")
        corrupted = root / "surge-corrupt"
        result = cli(
            "corrupt",
            "--config",
            str(corrupt_config),
            "--out",
            str(corrupted),
            str(surge),
        )
        if result.returncode != 0:
            raise SystemExit(f"corrupt failed: {result.stderr}")
        written = json.loads((corrupted / "base.json").read_text("utf-8"))
        source = json.loads((surge / "base.json").read_text("utf-8"))
        print(f"corrupt surge: branches={json.dumps(written['branches'])}")
        ok &= written["branches"] == source["branches"]

        listing = cli("datasets", "list")
        print(f"datasets list: {listing.stdout.strip()}")
        ok &= listing.returncode == 0 and "datasets-v11" in listing.stdout

    if not ok:
        print("FAIL: an expectation did not hold")
        return 1
    print("SUCCESS: forked_at parsed, checked by C8, carried in identity and corrupt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
