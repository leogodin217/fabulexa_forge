#!/usr/bin/env python
"""
Demo: every export config names its dataset, and the export carries the name.

1. A config without a `title` is refused by the CLI, exit 1, and the message
   says what to write.
2. The same config with one exports: the README's first line and the manifest's
   top-level `title` both hold it, and the manifest is format version 7.
3. `init` proposes a title, dimensional and source, from the emit's
   `scenario_name`; each unedited proposal exports under it.

Sprint: title-and-references
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/title-and-references/demos/phase_1_title.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from exporters.companion._fixtures import (  # noqa: E402
    SCENARIO_NAME,
    write_documented_emit,
)
from fabulexa_forge.cli import main as forge  # noqa: E402

TITLE = "Riverside Hospital: every record"
UNTITLED_CONFIG = "mode: base\n"
TITLED_CONFIG = f'title: "{TITLE}"\nmode: base\n'
PROPOSED_TITLES = {
    "dimensional": f"{SCENARIO_NAME}: data warehouse",
    "source": f"{SCENARIO_NAME}: application database",
}


def run_forge(argv: list[str]) -> tuple[int, str]:
    """Run the CLI; its exit code and stderr."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        code = forge(argv)
    return code, stderr.getvalue()


def export_csv(emit: Path, config: Path, out: Path) -> tuple[int, str]:
    """Export `config` over `emit` as CSV into the new directory `out`."""
    out.mkdir()
    argv = ["export", str(emit), str(config), str(out), "--fmt", "csv"]
    return run_forge([*argv, "--base-date", "2026-01-01", "--timezone", "UTC"])


def check_companions(out: Path, mode: str, title: str) -> None:
    """Print and assert the title the README and manifest in `out` carry."""
    readme = (out / f"{mode}-readme.md").read_text(encoding="utf-8")
    manifest = json.loads((out / f"{mode}-manifest.json").read_text(encoding="utf-8"))
    first_line = readme.splitlines()[0]
    version = manifest["manifest_format_version"]
    print(f"  README line 1:  {first_line}")
    print(f"  manifest title: {manifest['title']} (format version {version})")
    assert first_line == f"# {title}"
    assert manifest["title"] == title
    assert version == 7


def show_refusal(emit: Path, work: Path) -> None:
    """An untitled config is refused, saying what to write."""
    print("1. A config without a title")
    config = work / "untitled.yaml"
    config.write_text(UNTITLED_CONFIG, encoding="utf-8")
    out = work / "untitled"
    code, stderr = export_csv(emit, config, out)
    print(f"  exit {code}: {stderr.strip()}")
    assert code == 1
    assert "title is required: the dataset's name" in stderr
    assert not list(out.iterdir())


def show_titled_export(emit: Path, work: Path) -> None:
    """The titled config's README and manifest carry its title."""
    print("2. The same config, titled")
    config = work / "titled.yaml"
    config.write_text(TITLED_CONFIG, encoding="utf-8")
    code, stderr = export_csv(emit, config, work / "titled")
    assert code == 0, stderr
    check_companions(work / "titled", "base", TITLE)


def show_proposal(emit: Path, work: Path, mode: str, title: str) -> None:
    """`init --mode <mode>`'s unedited proposal exports under its own title."""
    print(f"3. init --mode {mode}, unedited")
    config = work / f"{mode}.yaml"
    code, stderr = run_forge(["init", str(emit), str(config), "--mode", mode])
    assert code == 0, stderr
    proposal = config.read_text(encoding="utf-8")
    lines = proposal.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("title:"))
    print(f"  {lines[at - 1]}\n  {lines[at]}")
    assert next(iter(yaml.safe_load(proposal))) == "title"
    code, stderr = export_csv(emit, config, work / mode)
    assert code == 0, stderr
    check_companions(work / mode, mode, title)


def main() -> int:
    """Run the three parts on one documented emit."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        emit = work / "emit"
        emit.mkdir()
        write_documented_emit(emit)
        show_refusal(emit, work)
        show_titled_export(emit, work)
        for mode, title in PROPOSED_TITLES.items():
            show_proposal(emit, work, mode, title)
    print("SUCCESS: every export carries the name its config gives it")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
