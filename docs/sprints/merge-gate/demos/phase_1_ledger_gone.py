#!/usr/bin/env python
"""
Demo: the port ledger mechanism is gone, and the living docs say so.

  (a) `tests/port_ledger.yaml`, `tests/_support/port_ledger.py` and
      `tests/_support/test_port_ledger.py` do not exist.
  (b) `tests/conftest.py`'s `pytest_plugins` names no ledger module.
  (c) pytest collects `tests/_support` cleanly (`--collect-only -q`, exit 0),
      and `pytest --help` lists no ledger option.
  (d) `docs/architecture/README.md` and `docs/CAPABILITIES.md` mention no port
      ledger at all; `docs/PROCESS.md` keeps the ledger only as a process step
      for the next port: built for the port, deleted before its merge, its last
      implementation named at commit d3cb499, and no live link to a ledger file.

Exit 0 only when every claim holds.

Sprint: merge-gate
Phase: 1

Run from the worktree root:
  uv run python docs/sprints/merge-gate/demos/phase_1_ledger_gone.py
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
DELETED = (
    "tests/port_ledger.yaml",
    "tests/_support/port_ledger.py",
    "tests/_support/test_port_ledger.py",
)
LEDGER_MENTION = re.compile(r"port[ _]ledger", re.IGNORECASE)
LEDGER_LINK = re.compile(r"\]\([^)]*port_ledger[^)]*\)")
LAST_IMPLEMENTATION = "d3cb499"


def check_deleted() -> list[str]:
    """Name every ledger file still present."""
    return [f"{rel} still exists" for rel in DELETED if (ROOT / rel).exists()]


def conftest_plugins() -> list[str]:
    """Read `pytest_plugins` from `tests/conftest.py` without importing it."""
    tree = ast.parse((ROOT / "tests" / "conftest.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytest_plugins" for t in node.targets
        ):
            plugins: list[str] = ast.literal_eval(node.value)
            return plugins
    return []


def check_conftest() -> list[str]:
    """Name every conftest plugin that is a ledger module."""
    plugins = conftest_plugins()
    print(f"  pytest_plugins = {plugins}")
    return [f"conftest loads {p}" for p in plugins if "ledger" in p]


def _pytest(*args: str) -> subprocess.CompletedProcess[str]:
    """Run pytest in this interpreter from the worktree root."""
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def check_pytest() -> list[str]:
    """Collect `tests/_support` and scan `pytest --help` for a ledger option."""
    failures: list[str] = []
    collect = _pytest("tests/_support", "--collect-only", "-q")
    print(f"  collect-only tests/_support: exit {collect.returncode}")
    print(f"    {collect.stdout.strip().splitlines()[-1]}")
    if collect.returncode != 0:
        failures.append(f"collect-only exited {collect.returncode}")
    helped = _pytest("--help")
    if helped.returncode != 0:
        failures.append(f"pytest --help exited {helped.returncode}")
    mentioned = "ledger" in helped.stdout.lower()
    print(f"  pytest --help: exit {helped.returncode}, ledger mentioned: {mentioned}")
    if mentioned:
        failures.append("pytest --help mentions a ledger")
    return failures


def check_docs() -> list[str]:
    """Scan the three living docs for a ledger described as present."""
    failures: list[str] = []
    for rel in ("docs/architecture/README.md", "docs/CAPABILITIES.md"):
        hits = LEDGER_MENTION.findall((ROOT / rel).read_text())
        print(f"  {rel}: {len(hits)} ledger mention(s)")
        if hits:
            failures.append(f"{rel} mentions the port ledger")
    process = (ROOT / "docs" / "PROCESS.md").read_text()
    bullets = [b for b in process.split("\n- ") if LEDGER_MENTION.search(b)]
    print(f"  docs/PROCESS.md: {len(bullets)} bullet(s) name the ledger")
    if len(bullets) != 1:
        failures.append(f"PROCESS.md names the ledger in {len(bullets)} bullets, not 1")
    for bullet in bullets:
        flat = " ".join(bullet.split())
        print(f"    {flat[:110]}...")
        if "deleted before" not in flat:
            failures.append("PROCESS.md's ledger bullet does not say it is deleted")
        if LAST_IMPLEMENTATION not in flat:
            failures.append(
                f"PROCESS.md's ledger bullet does not name {LAST_IMPLEMENTATION}"
            )
    if LEDGER_LINK.search(process):
        failures.append("PROCESS.md links to a ledger file")
    return failures


def main() -> int:
    """Run every check; exit 0 only when all hold."""
    failures: list[str] = []
    for title, check in (
        ("(a) the three files are deleted", check_deleted),
        ("(b) conftest loads no ledger plugin", check_conftest),
        ("(c) pytest collects cleanly, no ledger option", check_pytest),
        ("(d) no living doc says the ledger exists", check_docs),
    ):
        print(title)
        found = check()
        for failure in found:
            print(f"  FAIL: {failure}")
        failures.extend(found)
    if failures:
        print(f"FAILED: {len(failures)} claim(s) do not hold")
        return 1
    print("SUCCESS: the port ledger is gone from the tree and its living docs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
