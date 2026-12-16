#!/usr/bin/env python
"""
Demo: a failure that names no local path, and a label check that reads nested JSON.

1. An export and a stream meet a cell that is not a JSON object. Everything each
   prints is shown: the column, the table and the value, and no source path.
2. A rounding whose result has 28 digits is published; one of 29 is refused,
   naming table, column, key and value.
3. A source log's `changes` holds a token inside JSON text that is itself a JSON
   string. `label_free.py` finds it: exit 1. With `keep` leaving it out: exit 0.

Sprint: json-key-selection
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/json-key-selection/demos/phase_5_cleanup.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.json_keys_twin import write_sessions  # noqa: E402

from fabulexa_forge.cli import main as forge  # noqa: E402

SOURCE_CONFIG = """
title: "Network sessions: application database"
mode: source
source:
  tables:
    - name: sessions
      kind: session
      columns: [prop__context]
      render: {prop__context: {json_keys: {@ELECTION@}}}
  events:
    name: versions
    sources:
      - {kind: session, only: [context]}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - name: sessions
    kind: session
    properties: [context]
    render: {context: {json_keys: {@ELECTION@}}}
"""

LABELS = """
tokens:
  moving: "the state that gives the intruder away"
"""

ROUND = "round: {bytes: 0}"
KEEP = "keep: [bytes], round: {bytes: 0}"
LABEL_CHECK = Path("tools/qa/label_free.py")


def run(
    work: Path, name: str, payload: str, template: str, election: str
) -> tuple[int, str, Path]:
    """Export or stream a one-session emit; exit code, all it printed, its output."""
    emit = write_sessions(work / f"{name}-emit", {"s1": payload})
    config = work / f"{name}.yaml"
    config.write_text(template.replace("@ELECTION@", election), encoding="utf-8")
    if template is STREAM_CONFIG:
        out = work / name
        argv = ["stream", str(emit), str(config), "--fmt", "jsonl", "--sink", "file"]
        argv += ["--out", str(out), "--fast"]
    else:
        out = work / f"{name}.duckdb"
        argv = ["export", str(emit), str(config), str(out), "--fmt", "duckdb"]
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
        code = forge(argv)
    return code, printed.getvalue(), out


def show_failures(work: Path) -> None:
    """The whole text of a failed export and a failed stream."""
    for name, template in (("export", SOURCE_CONFIG), ("stream", STREAM_CONFIG)):
        code, printed, _ = run(work, f"bad-{name}", "stage=moving", template, ROUND)
        print(f"  {name}: exit {code}, everything it printed:")
        print("    | " + printed.rstrip().replace("\n", "\n    | "))
        assert code != 0
        assert "(value: stage=moving)" in printed
        assert ".py" not in printed and "At:" not in printed


def show_rounding_limit(work: Path) -> None:
    """28 digits are published, 29 refused."""
    for name, number, refused in (("d28", "1e27", False), ("d29", "1e28", True)):
        code, printed, out = run(
            work, name, f'{{"bytes":{number}}}', SOURCE_CONFIG, ROUND
        )
        print(f"  {number}: exit {code}")
        assert (code != 0) == refused, printed
        if refused:
            print("    | " + printed.rstrip())
            assert "on 'sessions': json_keys key 'bytes'" in printed
            assert f"(value: {number})" in printed
        else:
            print(f"    | {one_cell(out, 'SELECT context FROM sessions')}")


def one_cell(dataset: Path, query: str) -> str:
    """The text of a query's first cell."""
    with duckdb.connect(str(dataset), read_only=True) as conn:
        [(cell,)] = conn.execute(query).fetchall()
    return str(cell)


def label_check(dataset: Path, labels: Path) -> tuple[int, Mapping[str, object]]:
    """Run `label_free.py` on a dataset; its exit code and report."""
    command = [sys.executable, str(LABEL_CHECK), "--labels", str(labels)]
    done = subprocess.run(
        [*command, "--dataset", str(dataset)], capture_output=True, text=True
    )
    return done.returncode, json.loads(done.stdout)


def show_label_check(work: Path) -> None:
    """The label check on a log, with and without the token hidden."""
    labels = work / "labels.yaml"
    labels.write_text(LABELS, encoding="utf-8")
    payload = '{"stage":"moving","bytes":512.4}'
    for name, election, expected in (("leaky", ROUND, 1), ("kept", KEEP, 0)):
        code, printed, out = run(work, name, payload, SOURCE_CONFIG, election)
        assert code == 0, printed
        changes = one_cell(out, "SELECT changes FROM versions")
        code, report = label_check(out, labels)
        print(f"  json_keys: {{{election}}}")
        print(f"    changes        {changes}")
        print(f"    label_free.py  exit {code}, hits {json.dumps(report['hits'])}")
        assert code == expected
        assert ('\\"moving\\"' in changes) == bool(expected)
        assert ("versions" in json.dumps(report["hits"])) == bool(expected)


def main() -> int:
    """Show the three fixes on small emits."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        print("1. a run that fails in the rendering function")
        show_failures(work)
        print("2. the most digits a rounding shows")
        show_rounding_limit(work)
        print("3. a token inside JSON text inside a log's changes")
        show_label_check(work)
    print("SUCCESS: no local path, a named rounding limit, no token missed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
