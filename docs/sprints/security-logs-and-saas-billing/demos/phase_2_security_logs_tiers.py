#!/usr/bin/env python
"""
Demo: security-logs in two tiers — the label check, and the pack's configs.

  (a) On a synthetic builder emit shaped like security-logs (`host` running the
      intrusion lifecycle `approach_scan`; an `engine__decision` carrying the
      lifecycle and a JSON context holding a lifecycle state), the label
      checker exits 1 on a source export keeping the lifecycle, 1 on one
      keeping only the context, 0 on one dropping both; and 1 / 0 on a
      labeled / clean JSONL stream of the decisions.
  (b) Loads the five security-logs configs through their loaders
      (`load_export_config` for source, dimensional and base,
      `load_stream_config`, `load_corrupt_config`) and prints each config's
      tables / streams / operations.
  (c) Asserts the source and stream configs project none of `prop__lifecycle`,
      `prop__run`, `prop__context` of `engine__decision` nor `host_role`, and
      that today's source config (`git show c814e2e:...`) does.

Every subprocess runs under `timeout 300`. Exit 0 only when every claim holds.

Sprint: security-logs-and-saas-billing
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/security-logs-and-saas-billing/demos/phase_2_security_logs_tiers.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from qa.test_label_free import (  # noqa: E402
    CLEAN,
    CONTEXT_KEPT,
    LABELS,
    LIFECYCLE_KEPT,
    build_label_emit,
)

from fabulexa_forge.config.loader import (  # noqa: E402
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.config.models import KindStream  # noqa: E402
from fabulexa_forge.errors import ConfigError  # noqa: E402

FORGE = Path(sys.executable).parent / "fabulexa-forge"
LABEL_FREE = REPO / "tools" / "qa" / "label_free.py"
PACK = REPO / "docs" / "examples" / "security-logs"
BASELINE_REV = "c814e2e"
SUBPROCESS_LIMIT_S = "300"

#: Source columns of each kind that name the answer.
FORBIDDEN_COLUMNS = {
    "engine__decision": frozenset({"prop__lifecycle", "prop__run", "prop__context"}),
    "host": frozenset({"prop__host_role"}),
}

#: The decision stream of (a): labeled keeps the lifecycle, clean drops it.
STREAM_CONFIG = """
content: state-changes
streams:
  - name: security_events
    kind: engine__decision
    properties: [{properties}]
"""


def run(*argv: str | Path) -> subprocess.CompletedProcess[str]:
    """Run one command under `timeout 300`."""
    return subprocess.run(
        ["timeout", SUBPROCESS_LIMIT_S, *map(str, argv)],
        capture_output=True,
        text=True,
        check=False,
    )


def forge(*args: str | Path) -> None:
    """Run one fabulexa-forge CLI command; raise on failure."""
    done = run(FORGE, *args)
    if done.returncode != 0:
        print(done.stdout, done.stderr, sep="\n")
        raise SystemExit(f"fabulexa-forge {args[0]} failed (rc {done.returncode})")


def label_check(labels: Path, flag: str, target: Path) -> tuple[int, dict[str, Any]]:
    """Run `label_free.py` on one dataset or stream dir; (exit code, report)."""
    done = run(sys.executable, LABEL_FREE, "--labels", labels, flag, target)
    return done.returncode, json.loads(done.stdout)


def check(claim: str, holds: bool) -> bool:
    """Print one claim's verdict; return whether it holds."""
    print(f"  [{'ok' if holds else 'FAIL'}] {claim}")
    return holds


def write(path: Path, text: str) -> Path:
    """Write `text` to `path`; return it."""
    path.write_text(text, encoding="utf-8")
    return path


def synthetic_part(work: Path) -> list[bool]:
    """Claims (a) on the synthetic label emit."""
    bundle = build_label_emit(work / "emit")
    labels = write(work / "labels.yaml", LABELS)
    print(f"(a) synthetic emit, tokens {sorted(yaml.safe_load(LABELS)['tokens'])}")
    verdicts = []
    for name, config, expected in (
        ("lifecycle kept", LIFECYCLE_KEPT, 1),
        ("context only", CONTEXT_KEPT, 1),
        ("both dropped", CLEAN, 0),
    ):
        config_path = write(work / f"{name.replace(' ', '_')}.yaml", config)
        dataset = work / f"{name.replace(' ', '_')}.duckdb"
        forge("export", bundle, config_path, dataset, "--fmt", "duckdb")
        code, report = label_check(labels, "--dataset", dataset)
        hits = [(h["column"], h["token"], h["count"]) for h in report["hits"]]
        print(f"    source, {name}: exit {code}, hits {hits}")
        verdicts.append(check(f"source {name} exits {expected}", code == expected))
    for name, properties, expected in (
        ("labeled", "lifecycle, run", 1),
        ("clean", "run", 0),
    ):
        config_path = write(
            work / f"stream_{name}.yaml", STREAM_CONFIG.format(properties=properties)
        )
        out = work / f"stream_{name}"
        out.mkdir()
        forge(
            "stream", bundle, config_path, "--fmt", "jsonl", "--sink", "file",
            "--out", out, "--fast",
        )  # fmt: skip
        code, report = label_check(labels, "--stream-dir", out)
        hits = [(h["file"], h["token"], h["count"]) for h in report["hits"]]
        print(f"    stream, {name}: exit {code}, hits {hits}")
        verdicts.append(check(f"stream {name} exits {expected}", code == expected))
    return verdicts


def describe(name: str, path: Path) -> tuple[bool, object]:
    """Load one pack config through its loader and print its shape;
    (loaded, the config or the load error)."""
    try:
        if name == "stream":
            stream = load_stream_config(path)
            print(f"    {name}: streams {[s.name for s in stream.streams]}")
            return True, stream
        if name == "corrupt":
            corrupt = load_corrupt_config(path)
            ops = [f"{op.kind}:{op.name}" for op in corrupt.operations]
            print(f"    {name}: operations {ops}")
            return True, corrupt
        export = load_export_config(path)
    except ConfigError as exc:
        print(f"    {name}: did not load: {str(exc).splitlines()[0]}")
        return False, exc
    if export.source is not None:
        events = export.source.events
        tables = [t.name for t in export.source.tables]
        print(f"    {name}: tables {tables}, events {events and events.name}")
    elif export.dimensional is not None:
        print(f"    {name}: tables {[t.name for t in export.dimensional.tables]}")
    elif export.base is not None:
        print(f"    {name}: base, exclude {export.base.exclude}")
    return True, export


def source_leaks(path: Path) -> list[str]:
    """`<table>.<column>` for every forbidden column a source config's state
    tables project (a table without `columns` projects all but `ignore`)."""
    source = load_export_config(path).source
    assert source is not None, f"{path} is not a source config"
    leaks = []
    for table in source.tables:
        forbidden = FORBIDDEN_COLUMNS.get(str(table.kind), frozenset())
        kept = (
            forbidden.intersection(table.columns)
            if table.columns is not None
            else forbidden.difference(table.ignore or ())
        )
        leaks.extend(f"{table.name}.{column}" for column in sorted(kept))
    return leaks


def stream_leaks(path: Path) -> list[str]:
    """`<stream>.<property>` for every forbidden property a stream config's
    kind streams publish."""
    leaks = []
    for stream in load_stream_config(path).streams:
        if isinstance(stream, KindStream):
            forbidden = {
                column.removeprefix("prop__")
                for column in FORBIDDEN_COLUMNS.get(stream.kind, frozenset())
            }
            kept = forbidden.intersection(stream.properties)
            leaks.extend(f"{stream.name}.{prop}" for prop in sorted(kept))
    return leaks


def pack_part(work: Path) -> list[bool]:
    """Claims (b) and (c) on the security-logs pack configs."""
    print("(b) security-logs configs")
    loaded = {
        name: describe(name, PACK / f"{name}.yaml")
        for name in ("source", "dimensional", "base", "stream", "corrupt")
    }
    verdicts = [check(f"{name}.yaml loads", ok) for name, (ok, _) in loaded.items()]

    print("(c) unlabeled tier projects no label")
    baseline = work / "source_today.yaml"
    show = run(
        "git",
        "-C",
        REPO,
        "show",
        f"{BASELINE_REV}:{PACK.relative_to(REPO)}/source.yaml",
    )
    write(baseline, show.stdout)
    today = source_leaks(baseline)
    print(f"    today's source ({BASELINE_REV}) projects {today}")
    verdicts.append(check("today's source config projects a label", bool(today)))
    if loaded["source"][0]:
        leaks = source_leaks(PACK / "source.yaml")
        print(f"    source.yaml projects {leaks}")
        verdicts.append(check("source.yaml projects no label", not leaks))
    if loaded["stream"][0]:
        leaks = stream_leaks(PACK / "stream.yaml")
        print(f"    stream.yaml publishes {leaks}")
        verdicts.append(check("stream.yaml publishes no label", not leaks))
    return verdicts


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        verdicts = synthetic_part(work) + pack_part(work)
    if all(verdicts):
        print("SUCCESS: every claim holds")
        return 0
    print("FAILURE: a claim does not hold")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
