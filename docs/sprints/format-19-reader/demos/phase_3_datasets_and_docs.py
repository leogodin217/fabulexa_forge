#!/usr/bin/env python
"""
Demo: the empty dataset catalog says why, on `list` and on `get`, and every doc
an author or consumer reads states the new facts.

Runs `datasets list` (text and json) and `datasets get nhs` against the shipped
manifest through the CLI, printing each exit code and the catalog's reason;
`list` must exit 0 and `get` exit 1 naming the reason. Then, for each doc row,
greps the named file for each fact it must state (`forked_at`,
`prop__capacity__open`, `rate_per`, `acquired_delay`, `datasets-v11`, or the new
loom note's link) and fails when one is absent.

Exits 0 when every expectation holds.

Sprint: format-19-reader
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/format-19-reader/demos/phase_3_datasets_and_docs.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from fabulexa_forge.datasets.manifest import load_manifest

_CLI_ENTRY = (
    "import sys; from fabulexa_forge.cli import main; "
    "raise SystemExit(main(sys.argv[1:]))"
)

_REPO_ROOT = Path(__file__).resolve().parents[4]

DOC_FACTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "docs/architecture/reader.md",
        ("forked_at", "prop__capacity__open", "rate_per"),
    ),
    ("docs/architecture/conformance.md", ("forked_at", "prop__capacity__open")),
    ("docs/architecture/companion-artifacts.md", ("forked_at",)),
    (
        "docs/architecture/bundle.md",
        ("forked_at", "rate_per", "prop__capacity__open", "acquired_delay"),
    ),
    ("docs/architecture/datasets.md", ("datasets-v11",)),
    ("docs/architecture/playback.md", ("loom-base-format-19.md",)),
    (
        "docs/architecture/README.md",
        ("forked_at", "prop__capacity__open", "rate_per", "loom-base-format-19.md"),
    ),
    (
        "docs/CAPABILITIES.md",
        ("forked_at", "prop__capacity__open", "rate_per", "datasets-v11"),
    ),
    ("README.md", ("datasets-v11",)),
    (
        ".claude/skills/export-config/SKILL.md",
        ("base-format-19", "rate_per", "acquired_delay"),
    ),
    (".claude/skills/corrupt-config/SKILL.md", ("prop__capacity__open",)),
    (
        "docs/migrations/loom-base-format-19.md",
        (
            "forked_at",
            "prop__capacity__open",
            "rate_per",
            "acquired_delay",
            "datasets-v11",
        ),
    ),
)


def run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run `fabulexa-forge <args>` in this interpreter, from `cwd`."""
    return subprocess.run(
        [sys.executable, "-c", _CLI_ENTRY, *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def check_datasets(reason: str, cwd: Path) -> list[str]:
    """Run list (text, json) and get nhs; return every failed expectation."""
    failures: list[str] = []

    text = run_cli(["datasets", "list"], cwd)
    print(f"$ fabulexa-forge datasets list  -> exit {text.returncode}")
    print(text.stdout, end="")
    if text.returncode != 0 or reason not in text.stdout:
        failures.append("datasets list: expected exit 0 and the reason on stdout")

    as_json = run_cli(["datasets", "list", "--format", "json"], cwd)
    print(f"$ fabulexa-forge datasets list --format json  -> exit {as_json.returncode}")
    print(as_json.stdout)
    if as_json.returncode != 0 or json.loads(as_json.stdout) != {
        "datasets": [],
        "empty_reason": reason,
    }:
        failures.append("datasets list --format json: expected no entries + reason")

    get = run_cli(["datasets", "get", "nhs"], cwd)
    print(f"$ fabulexa-forge datasets get nhs  -> exit {get.returncode}")
    print(get.stderr, end="")
    if get.returncode != 1 or reason not in get.stderr or get.stdout:
        failures.append("datasets get nhs: expected exit 1 and the reason on stderr")
    if any(cwd.iterdir()):
        failures.append("datasets get nhs: wrote into the working directory")
    return failures


def check_docs() -> list[str]:
    """Grep each doc row for its facts; return every absent one."""
    failures: list[str] = []
    print("\nDoc rows:")
    for rel, facts in DOC_FACTS:
        text = (_REPO_ROOT / rel).read_text(encoding="utf-8")
        for fact in facts:
            present = fact in text
            print(f"  {'ok  ' if present else 'MISS'} {rel}: {fact}")
            if not present:
                failures.append(f"{rel} does not state {fact!r}")
    return failures


def main() -> int:
    reason = load_manifest().empty_reason
    if reason is None:
        print("FAIL: the shipped catalog declares no empty_reason")
        return 1
    print(f"Shipped catalog empty_reason: {reason}\n")
    with tempfile.TemporaryDirectory() as tmp:
        failures = check_datasets(reason, Path(tmp))
    failures += check_docs()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print("\nSUCCESS: list and get name the reason; every doc row states its facts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
