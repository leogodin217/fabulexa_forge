#!/usr/bin/env python
"""
Demo: the notice channel moved to the mode-neutral `fabulexa_forge.notices`.

Imports `Notice`, `NoticeSink` and `column_absent_notice` from
`fabulexa_forge.notices` and `Notice` from `fabulexa_forge.playback` (the same
object), renders one notice through a sink, shows the old path
`fabulexa_forge.exporters.notices` raises `ModuleNotFoundError`, and prints the
AST count of modules importing the old path under `src` and `tests` (0).

Sprint: playback-selection-surface
Phase: 1

Run from the worktree root (the sprint's demos directory):
    uv run python docs/sprints/playback-selection-surface/demos/
        phase_1_notice_channel.py
"""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

from fabulexa_forge.notices import (
    OMITTED_FROM_OUTPUT,
    Notice,
    NoticeSink,
    column_absent_notice,
)
from fabulexa_forge.playback import Notice as PlaybackNotice

REPO = Path(__file__).resolve().parents[4]
OLD_PATH = "fabulexa_forge.exporters.notices"


def imports_module(source: str, module: str) -> bool:
    """Whether `source` imports `module` (`import m` or `from m import ...`)."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == module:
            return True
        if isinstance(node, ast.Import) and any(
            alias.name == module for alias in node.names
        ):
            return True
    return False


def old_path_importers(root: Path) -> list[Path]:
    """Every `.py` file under `root` that imports the old notice path."""
    return [
        path
        for path in sorted(root.rglob("*.py"))
        if imports_module(path.read_text(encoding="utf-8"), OLD_PATH)
    ]


def main() -> int:
    """Run the demonstration; 0 when every check holds."""
    rendered: list[Notice] = []
    sink: NoticeSink = rendered.append
    sink(
        column_absent_notice(
            "records__patient", "prop__ward", "columns (ward)", OMITTED_FROM_OUTPUT
        )
    )
    [notice] = rendered
    print(f"rendered notice: notice: {notice.message}")
    print(f"  code: {notice.code}")

    same = PlaybackNotice is Notice
    print(f"fabulexa_forge.playback.Notice is fabulexa_forge.notices.Notice: {same}")

    try:
        importlib.import_module(OLD_PATH)
    except ModuleNotFoundError as exc:
        old_gone = True
        print(f"import {OLD_PATH}: ModuleNotFoundError ({exc})")
    else:
        old_gone = False
        print(f"import {OLD_PATH}: still importable")

    counts = {tree: len(old_path_importers(REPO / tree)) for tree in ("src", "tests")}
    for tree, count in counts.items():
        print(f"modules importing {OLD_PATH} under {tree}/: {count}")

    if not (same and old_gone and not any(counts.values())):
        print("FAIL: the notice channel has not fully moved")
        return 1
    print("SUCCESS: the notice channel lives at fabulexa_forge.notices")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
