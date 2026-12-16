#!/usr/bin/env python
"""
Demo: the numbers a page prints under its queries are compared.

One synthetic export of three orders, one export of its corrupted emit (an
order doubled), and two pages:

1. A page whose results are right, one of them rounded: exit 0.
2. The same page with the last digit of a total wrong, a rounded average off in
   its last digit, and a corrupted result that no longer holds: exit 1, each
   named by the line of its caption, its row, its column and both values.

Sprint: qa-hygiene
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/qa-hygiene/demos/phase_1_results.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

TOOL = Path(__file__).resolve().parents[4] / "tools" / "qa" / "readme_sql.py"

ORDERS = """
CREATE TABLE fact_order (order_id VARCHAR, total DECIMAL(10, 2));
INSERT INTO fact_order VALUES ('o1', 1200.00), ('o2', 950.50), ('o3', 455.00);
"""

DOUBLED_ORDER = "INSERT INTO fact_order VALUES ('o3', 455.00);"

RIGHT_PAGE = """\
# Orders

```sql
-- on the dimensional.yaml export
SELECT count(*) AS orders, sum(total) AS revenue FROM fact_order;
```

Result:

| orders | revenue |
|---:|---:|
| 3 | 2,605.50 |

Result on the corrupted extract:

| orders | revenue |
|---:|---:|
| 4 | 3,060.50 |

```sql
-- on the dimensional.yaml export
SELECT avg(total) AS average FROM fact_order;
```

The average is 868.5 exactly; the page rounds it to the unit.

Result:

| average |
|---:|
| 869 |
"""

WRONG_PAGE = (
    RIGHT_PAGE.replace("2,605.50", "2,605.51")
    .replace("3,060.50", "3,515.50")
    .replace("| 869 |", "| 870 |")
)

WRONG_CAUSES = (
    "README.md:8: row 1, revenue: prints 2,605.51, the query returns 2605.50",
    "README.md:14: row 1, revenue: prints 3,515.50, the query returns 3060.50",
    "README.md:27: row 1, average: prints 870, the query returns 868.5",
)


def write_export(path: Path, sql: str) -> Path:
    """A DuckDB file holding what `sql` creates."""
    with duckdb.connect(str(path)) as con:
        con.execute(sql)
    return path


def check(page: Path, clean: Path, corrupted: Path) -> tuple[int, str]:
    """`readme_sql.py` as an author starts it: (exit code, output)."""
    done = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            f"--export=dimensional.yaml={clean}",
            f"--corrupted=dimensional.yaml={corrupted}",
            "--readme=README.md",
        ],
        cwd=page.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def main() -> int:
    """Check the right page, then the wrong one."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        clean = write_export(root / "clean.duckdb", ORDERS)
        corrupted = write_export(root / "corrupted.duckdb", ORDERS + DOUBLED_ORDER)
        page = root / "README.md"

        page.write_text(RIGHT_PAGE, encoding="utf-8")
        right_exit, right_output = check(page, clean, corrupted)
        print(f"1. Every result right, the average rounded: exit {right_exit}")
        print(right_output)

        page.write_text(WRONG_PAGE, encoding="utf-8")
        wrong_exit, wrong_output = check(page, clean, corrupted)
        print(f"2. Three results wrong: exit {wrong_exit}")
        print(wrong_output)

    if right_exit != 0 or wrong_exit != 1:
        print("FAILED: expected exits 0 and 1")
        return 1
    if tuple(wrong_output.splitlines()[:-1]) != WRONG_CAUSES:
        print("FAILED: the findings are not the three planted")
        return 1
    print("SUCCESS: a printed result is compared with its query's, digit by digit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
