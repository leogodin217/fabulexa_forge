#!/usr/bin/env python3
"""The shard guard: CI's test shards together ran the whole suite, each test once.

CI splits the suite into shards (pytest-split, `.github/workflows/ci.yml`). A
split that loses a test leaves CI green over code no test ran; one that runs a
test twice hides nothing but wastes a runner. This check compares two records
of the same commit:

- COLLECTION: `pytest --collect-only -q` of the whole suite, its node ids one per
  line, then the `N tests collected` line the count is checked against.
- REPORT_LOG...: each shard's `--report-log` (pytest-reportlog). Every test a
  shard ran, passed, failed or skipped, has exactly one setup report there; under
  xdist only the controller writes the log, so no worker's report is counted twice.

It passes when the shards' node ids, counted with repeats, equal the collection.
Otherwise it names the tests no shard ran, the tests more than one ran, and the
tests a shard ran that the collection does not hold, and exits 1. Stdlib only:
the summary job runs it with the runner's own python3.

Usage: ci_shard_guard.py COLLECTION REPORT_LOG...
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

_COLLECTED = re.compile(r"^(\d+) tests? collected")
_SHOWN = 20
"""Node ids printed per kind of mismatch; the count is always printed whole."""


def read_collection(path: Path) -> list[str]:
    """The node ids of a `--collect-only -q` listing: the lines before its first
    blank line, refused unless their count is the one pytest reports."""
    lines = path.read_text(encoding="utf-8").splitlines()
    end = lines.index("") if "" in lines else len(lines)
    ids = lines[:end]
    reported = [int(m.group(1)) for line in lines if (m := _COLLECTED.match(line))]
    if reported != [len(ids)]:
        raise SystemExit(
            f"{path}: {len(ids)} node ids before the first blank line, but "
            f"pytest reported {reported or 'no'} collected count; "
            "not a `--collect-only -q` listing"
        )
    return ids


def read_shard(path: Path) -> list[str]:
    """The node id of every setup report in one shard's report log."""
    ran = []
    for line in path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("$report_type") == "TestReport" and event.get("when") == "setup":
            ran.append(event["nodeid"])
    return ran


def _show(title: str, ids: Sequence[str]) -> None:
    print(f"  {title}: {len(ids)}")
    for nodeid in sorted(ids)[:_SHOWN]:
        print(f"    {nodeid}")
    if len(ids) > _SHOWN:
        print(f"    ... and {len(ids) - _SHOWN} more")


def main(argv: Sequence[str]) -> int:
    if len(argv) < 2:
        print("usage: ci_shard_guard.py COLLECTION REPORT_LOG...", file=sys.stderr)
        return 2
    collection = read_collection(Path(argv[0]))
    ran: Counter[str] = Counter()
    for log in argv[1:]:
        shard = read_shard(Path(log))
        print(f"{log}: {len(shard)} tests")
        ran.update(shard)

    expected = Counter(collection)
    missing = [nodeid for nodeid in expected if nodeid not in ran]
    repeated = [nodeid for nodeid, n in ran.items() if n > expected[nodeid] > 0]
    unknown = [nodeid for nodeid in ran if nodeid not in expected]
    if not (missing or repeated or unknown):
        print(
            f"shard guard: pass: {len(argv) - 1} shards ran the {len(collection)} "
            "collected tests, each once"
        )
        return 0
    print(f"shard guard: FAIL against {len(collection)} collected tests")
    if missing:
        _show("collected but run by no shard", missing)
    if repeated:
        _show("run by more than one shard", repeated)
    if unknown:
        _show("run by a shard but not collected", unknown)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
