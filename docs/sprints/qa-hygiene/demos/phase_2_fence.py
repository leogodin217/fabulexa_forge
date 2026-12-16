#!/usr/bin/env python
"""
Demo: a table description that leaves a code fence open hides nothing.

One source export of two tables. The first one's description opens a fence and
never closes it. The README shows that text as a block quote, with the columns
and the next table's heading intact after it; the manifest holds the text as
written.

Sprint: qa-hygiene
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/qa-hygiene/demos/phase_2_fence.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

CONFIG = """
title: "Parcel shop"
mode: source
source:
  tables:
    - name: customers
      kind: customer
      description: |-
        One row per customer. To count them:

        ```sql
        select count(*) from customers;
    - {name: couriers, kind: courier}
"""

DESCRIPTION = """\
One row per customer. To count them:

```sql
select count(*) from customers;"""

QUOTED = """\
> One row per customer. To count them:
>
> ```sql
> select count(*) from customers;"""


def export(work: Path) -> Path:
    """Export the config over the spanning emit as CSV; the output folder."""
    emit = work / "emit"
    emit.mkdir()
    write_spanning(emit, None)
    config = work / "source.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    out = work / "shop"
    stderr = io.StringIO()
    argv = ["export", str(emit), str(config), str(out), "--fmt", "csv"]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        code = forge(argv)
    assert code == 0, stderr.getvalue()
    return out


def main() -> int:
    """Export once, then check the README and the manifest."""
    with tempfile.TemporaryDirectory() as scratch:
        out = export(Path(scratch))
        readme = (out / "source-readme.md").read_text(encoding="utf-8")
        manifest = json.loads(
            (out / "source-manifest.json").read_text(encoding="utf-8")
        )

    tables = "### customers" + readme.split("\n### customers", 1)[1]
    assert f"### customers\n\n{QUOTED}\n\n" in tables
    assert "\n\n### couriers\n\n" in tables
    described = [
        table["description"]
        for table in manifest["tables"]
        if table["name"] == "customers"
    ]
    assert described == [DESCRIPTION], described

    print(f"===== README, from the first table on =====\n\n{tables}")
    print(f"===== Manifest, the description =====\n\n{json.dumps(described[0])}\n")
    print("SUCCESS: the open fence stays in its section")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
