#!/usr/bin/env python
"""
Demo: the cleanup's findings, each shown once.

1. The versions the CI workflow runs its actions at, read from the file.
2. A result inside a tilde fence is hidden from the README SQL check, and the
   fence closes only on its own mark.
3. The printed-precision tolerance at its boundary, for negative numbers and for
   a DECIMAL, and the difference a wrong cell reports.
4. A text line indented less than its fence's opener makes a README text quoted
   even when the fence is closed at top level.

Sprint: qa-hygiene
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/qa-hygiene/demos/phase_3_cleanup.py
"""

from __future__ import annotations

import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools" / "qa"))

import readme_sql  # noqa: E402

from fabulexa_forge.exporters.companion.readme import contained  # noqa: E402

WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"

VERSIONS = {
    "actions/checkout": {"v7"},
    "actions/download-artifact": {"v8"},
    "actions/upload-artifact": {"v7"},
    "astral-sh/setup-uv": {"v10.4.2"},
}

PAGE = """\
```sql
SELECT count(*) AS n FROM fact_x;
```

~~~
Result:

| n |
|---|
| 1 |
```
~~~

Result:

| n |
|---|
| 2 |
"""

BOUNDARIES: list[tuple[str, object, bool]] = [
    ("-95.5", -95.55, True),
    ("-95.5", -95.56, False),
    ("12.34", Decimal("12.345"), True),
    ("12.34", Decimal("12.34500001"), False),
]

DEDENTED = "a\n  ```\nx\n  ```\nb"


def show_workflow() -> None:
    """Every action of the CI workflow with the version it is pinned at."""
    used: dict[str, set[str]] = {}
    text = WORKFLOW.read_text(encoding="utf-8")
    for action, version in re.findall(r"uses: (\S+)@(\S+)", text):
        used.setdefault(action, set()).add(version)
    print("===== CI actions =====")
    for action, versions in sorted(used.items()):
        print(f"{action}: {', '.join(sorted(versions))}")
    assert used == VERSIONS, used


def show_fence() -> None:
    """Only the result outside the tilde fence is the query's."""
    (block,) = readme_sql.extract_sql_blocks(PAGE)
    print("\n===== Results read from a page with one in a tilde fence =====")
    for result in block.results:
        print(f"line {result.line}: {result.rows}")
    assert [(r.line, r.rows) for r in block.results] == [(14, (("2",),))]


def show_comparison() -> None:
    """Each boundary of the tolerance, then a wrong cell's difference."""
    print("\n===== Printed against returned =====")
    for printed, value, same in BOUNDARIES:
        print(f"{printed} against {value}: {'right' if same else 'wrong'}")
        assert readme_sql.same_value(printed, value) is same
    table = readme_sql.PrintedResult(1, False, ("id", "n"), (("b", "2"),))
    difference = readme_sql.result_difference(table, ("id", "n"), [("b", 3)])
    print(difference)
    assert difference == "row 1, n: prints 2, the query returns 3"


def show_dedent() -> None:
    """The closed fence with an unindented content line, quoted."""
    quoted = contained(DEDENTED)
    print(f"\n===== A dedented line in a closed fence =====\n{quoted}")
    assert quoted == "> a\n>   ```\n> x\n>   ```\n> b"


def main() -> int:
    """Show each finding."""
    show_workflow()
    show_fence()
    show_comparison()
    show_dedent()
    print("\nSUCCESS: each finding holds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
