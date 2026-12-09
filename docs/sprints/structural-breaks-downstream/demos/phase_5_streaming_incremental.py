#!/usr/bin/env python
"""
Demo: streaming and incremental on a marked bundle, through the CLI.

1. Streaming, spanning: the streaming `init` proposal over the clean spanning
   fixture streams each drifted spanning bundle (decision 18's five, written
   by a real `corrupt` run, so each carries `forge_corruption`) with exit 0;
   one notice per stream naming the vanished property, in the spec's exact
   text, every stderr line printed once; no after-image carries the vanished
   key. The unmarked copy prints today's error exactly.
2. Streaming, bed world (`patient.prop__name` dropped): a stream whose
   `properties`, `render` and `rename` name `name`, a stream whose `where`
   names `prop__name`, a stream whose `only` names `name`, and a stream whose
   `where` value is outside its column's domain stream with exit 0. One
   notice per site, each printed once (decision 10: the outside-domain notice
   was printed twice before this phase); no after-image carries `name`; the
   `where` stream's topic is declared and empty; the `only` stream has no `u`
   event. The unmarked copy prints today's error exactly.
3. Incremental: per mode (dimensional, source, base), a `--next` drip to
   completion of the bed bundle into a DuckDB warehouse equals the one-shot
   export (`compare_datasets`), and each invocation's
   `column-absent-from-corrupted-bundle` notices equal the one-shot's
   (decision 9: the dimensional start horizon's notices are dropped).
4. The identity harness compares equal to the committed baseline (any
   difference not named in its `expected_differences` fails).

Exits non-zero on any step that does not hold.

Sprint: structural-breaks-downstream
Phase: 5

Run from the worktree root:
    uv run python \
        docs/sprints/structural-breaks-downstream/demos/phase_5_streaming_incremental.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))
sys.path.insert(0, str(_REPO_ROOT / "tests" / "exporters"))

from _corrupted_bundles import (  # noqa: E402
    build_bed_bundles,
    build_spanning_bundles,
    unmarked_copy,
)

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.compare.engine import compare_datasets  # noqa: E402
from fabulexa_forge.compare.render import render_comparison_text  # noqa: E402

_SPRINT_DIR = _REPO_ROOT / "docs" / "sprints" / "structural-breaks-downstream"
_TIMEOUT_SECONDS = 600
_EXIT_DRAINED = 3
"""The CLI's exit code when `--next` finds the run drained."""
_MAX_WINDOWS = 30

NOTICE = (
    "notice: table '{table}': column '{column}' is named by {site} but is absent"
    " from this corrupted bundle (base.json carries forge_corruption: a corrupt"
    " run dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice text, as the CLI prints it."""

OMITTED = "omitted from the output"
ENTRY_DROPPED = "the entry is dropped; the rest of the map applies"
MATCHES_NO_ROW = "the predicate matches no row"
NO_UPDATE = "it contributes no update"

SPANNING_VANISHED: dict[str, tuple[str, str]] = {
    "customer_loyalty_renamed": ("customer", "state__loyalty"),
    "order_fulfilment_run_dropped": ("order", "run__fulfilment"),
    "courier_capacity_units_dropped": ("courier", "capacity__units"),
    "depot_booking_horizon_renamed": ("depot", "booking__horizon"),
    "courier_name_renamed": ("courier", "name"),
}
"""Per drifted bundle: (kind, the bare property the drift removed or renamed
away)."""

BED_STREAMS = """
content: state-changes
streams:
  - name: patient
    kind: patient
    properties: [status, name]
    render: {name: {decimal: [10, 2]}}
    rename: {name: patient_name}
  - name: patient_named
    kind: patient
    properties: [status]
    where: {prop__name: Alice}
  - name: patient_name_changes
    kind: patient
    properties: [status]
    only: [name]
  - name: patient_nowhere
    kind: patient
    properties: [status]
    where: {origin: nowhere}
"""
"""Bed-world streams naming the dropped `prop__name` at every streaming site,
and one whose `where` value is outside its column's declared domain."""

BED_EXPECTED = [
    *(
        NOTICE.format(
            table="records__patient",
            column=column,
            site=f"stream '{stream}' ({field})",
            result=result,
        )
        for stream, column, field, result in (
            ("patient", "name", "properties", OMITTED),
            ("patient", "name", "render", ENTRY_DROPPED),
            ("patient", "name", "rename", ENTRY_DROPPED),
            ("patient_named", "prop__name", "where", MATCHES_NO_ROW),
            ("patient_name_changes", "name", "only", NO_UPDATE),
        )
    ),
    "notice: stream 'patient_nowhere': where value 'nowhere' for 'origin' is"
    " outside the declared domain; the topic will be empty",
]
"""`BED_STREAMS`' notices on the bed bundle, in order."""

DRIP_CONFIGS: dict[str, str] = {
    "dimensional": """
mode: dimensional
dimensional:
  tables:
    - name: dim_patient
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: name, from: prop__name}
        - {name: status, from: prop__status}
    - name: fact_patient
      role: fact
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: patient_name, from: prop__name}
""",
    "source": """
mode: source
source:
  tables:
    - name: patient
      kind: patient
      columns: [created_sim_time, prop__name, prop__status]
  events:
    name: log
    sources:
      - kind: patient
        only: [name, status]
""",
    "base": """
mode: base
base:
  rename:
    - table: records__patient
      columns: {prop__name: patient_name}
""",
}
"""Per incremental mode, a config naming the dropped `prop__name`; the
dimensional one carries an append fact, so its windows open both horizons."""


def _cli(args: list[str]) -> tuple[int, list[str]]:
    """Run the CLI in process; return (exit code, stderr lines)."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    return code, stderr.getvalue().splitlines()


def _stream(bundle: Path, config: Path, out: Path) -> tuple[int, list[str]]:
    """`fabulexa-forge stream --fmt jsonl --sink file --fast` into `out`."""
    out.mkdir(parents=True)
    return _cli(
        [
            "stream",
            str(bundle),
            str(config),
            "--fmt",
            "jsonl",
            "--sink",
            "file",
            "--out",
            str(out),
            "--fast",
        ]
    )


def _events(topic_file: Path) -> list[dict[str, object]]:
    """A topic file's events."""
    return [
        json.loads(line)
        for line in topic_file.read_text(encoding="utf-8").splitlines()
        if line
    ]


def _after_keys(out: Path, topics: list[str]) -> set[str]:
    """Every after-image key any event of `topics` under `out` carries."""
    keys: set[str] = set()
    for topic_file in (out / f"{topic}.jsonl" for topic in topics):
        for event in _events(topic_file):
            after = event["after"]
            if isinstance(after, dict):
                keys |= set(after)
    return keys


def _check(condition: bool, message: str) -> bool:
    """Print `message` as a pass or a failure; return `condition`."""
    print(f"  {'ok' if condition else 'FAIL'}: {message}")
    return condition


def _absent_lines(stderr: list[str]) -> list[str]:
    """The column-absent notices among `stderr`'s lines."""
    return [line for line in stderr if "corrupted bundle" in line]


def _printed_once(stderr: list[str]) -> bool:
    """Whether every stderr line is printed exactly once."""
    return all(count == 1 for count in Counter(stderr).values())


def _proposal_streams(proposal: Path) -> list[dict[str, Any]]:
    """The proposal's stream declarations."""
    streams: list[dict[str, Any]] = yaml.safe_load(
        proposal.read_text(encoding="utf-8")
    )["streams"]
    return streams


def spanning_step(work: Path) -> bool:
    """Step 1: the spanning proposal streams each drifted bundle."""
    print("1. the streaming proposal on each drifted spanning bundle")
    (work / "spanning").mkdir()
    bundles = build_spanning_bundles(work / "spanning")
    proposal = work / "stream_proposal.yaml"
    code, _ = _cli(
        ["init", str(work / "spanning" / "clean"), str(proposal), "--mode", "streaming"]
    )
    ok = _check(code == 0, "init --mode streaming over the clean fixture: exit 0")
    streams = _proposal_streams(proposal)
    for name, bundle in bundles.items():
        kind, bare = SPANNING_VANISHED[name]
        print(f" {name} ({kind}.{bare})")
        naming = [
            str(stream["name"])
            for stream in streams
            if stream.get("kind") == kind and bare in stream["properties"]
        ]
        expected = [
            NOTICE.format(
                table=f"records__{kind}",
                column=bare,
                site=f"stream '{stream}' (properties)",
                result=OMITTED,
            )
            for stream in naming
        ]
        out = work / "out" / f"stream_{name}"
        code, stderr = _stream(bundle, proposal, out)
        for line in _absent_lines(stderr):
            print(f"    {line}")
        ok &= _check(code == 0, "marked: exit 0")
        ok &= _check(
            _absent_lines(stderr) == expected,
            f"one notice per stream naming '{bare}' ({len(expected)}), exact",
        )
        ok &= _check(_printed_once(stderr), "every notice printed once")
        kind_topics = [str(s["name"]) for s in streams if s.get("kind") == kind]
        ok &= _check(
            bare not in _after_keys(out, kind_topics),
            f"no {kind} stream's after-image carries '{bare}'",
        )
        code, stderr = _stream(
            unmarked_copy(bundle), proposal, out.with_name(f"{out.name}-u")
        )
        if naming:
            want = [
                f"ERROR: stream '{naming[0]}': property '{bare}' has no"
                f" prop__{bare} column on kind '{kind}'"
            ]
            print(f"    unmarked: {stderr[-1:]}")
            ok &= _check(code == 1 and stderr[-1:] == want, "unmarked: today's error")
        else:
            ok &= _check(
                code == 0 and _absent_lines(stderr) == [],
                "unmarked: the proposal names no vanished column (slice_only), exit 0",
            )
    return ok


def bed_step(work: Path, bundles: dict[str, Path]) -> bool:
    """Step 2: every streaming site on the bed bundle, each notice once."""
    print("2. every streaming site naming patient.prop__name (dropped)")
    bundle = bundles["patient_name_dropped"]
    config = work / "bed_streams.yaml"
    config.write_text(BED_STREAMS, encoding="utf-8")
    out = work / "out" / "bed_streams"
    code, stderr = _stream(bundle, config, out)
    for line in stderr:
        print(f"    {line}")
    ok = _check(code == 0, "marked: exit 0")
    ok &= _check(stderr == BED_EXPECTED, "one notice per site, exact, in order")
    ok &= _check(_printed_once(stderr), "each eager-pass notice printed once")
    keys = _after_keys(out, ["patient", "patient_name_changes"])
    ok &= _check(
        "name" not in keys and "patient_name" not in keys,
        f"no after-image carries name or patient_name ({sorted(keys)})",
    )
    named = out / "patient_named.jsonl"
    ok &= _check(
        named.exists() and _events(named) == [],
        "the where stream's topic is declared, with no events",
    )
    ops = Counter(str(e["op"]) for e in _events(out / "patient_name_changes.jsonl"))
    ok &= _check(
        ops["u"] == 0 and ops["c"] > 0, f"the only stream has no u event ({dict(ops)})"
    )
    code, stderr = _stream(
        unmarked_copy(bundle), config, out.with_name("bed_streams-u")
    )
    want = [
        "ERROR: stream 'patient': property 'name' has no prop__name column on"
        " kind 'patient'"
    ]
    print(f"    unmarked: {stderr[-1:]}")
    ok &= _check(code == 1 and stderr[-1:] == want, "unmarked: today's error")
    return ok


def _drip(
    bundle: Path, config: Path, warehouse: Path
) -> tuple[list[int], list[list[str]]]:
    """`export --fmt duckdb --next` until it stops; each invocation's exit code
    and column-absent notices."""
    codes: list[int] = []
    notices: list[list[str]] = []
    while len(codes) < _MAX_WINDOWS:
        code, stderr = _cli(
            [
                "export",
                str(bundle),
                str(config),
                str(warehouse),
                "--fmt",
                "duckdb",
                "--next",
            ]
        )
        codes.append(code)
        if code != 0:
            break
        notices.append(_absent_lines(stderr))
    return codes, notices


def _author_tables(db: Path) -> list[str]:
    """The one-shot export's tables, the export's bookkeeping excluded."""
    with duckdb.connect(str(db), read_only=True) as conn:
        rows = conn.execute(
            "SELECT table_name FROM information_schema.tables"
            " WHERE table_type = 'BASE TABLE'"
        ).fetchall()
    return sorted(str(r[0]) for r in rows if not str(r[0]).startswith("_export"))


def drip_step(work: Path, bundles: dict[str, Path]) -> bool:
    """Step 3: a drip to completion equals the one-shot, per incremental mode."""
    print("3. a --next drip of patient_name_dropped equals the one-shot, per mode")
    bundle = bundles["patient_name_dropped"]
    ok = True
    for mode, text in DRIP_CONFIGS.items():
        print(f" {mode}")
        one_config = work / f"one_{mode}.yaml"
        one_config.write_text(text, encoding="utf-8")
        raw = yaml.safe_load(text)
        raw["incremental"] = {"period": "day"}
        drip_config = work / f"drip_{mode}.yaml"
        drip_config.write_text(yaml.safe_dump(raw, sort_keys=True), encoding="utf-8")
        one_shot = work / "out" / f"one_{mode}.duckdb"
        code, stderr = _cli(
            ["export", str(bundle), str(one_config), str(one_shot), "--fmt", "duckdb"]
        )
        expected = _absent_lines(stderr)
        for line in expected:
            print(f"    {line}")
        ok &= _check(code == 0 and expected != [], "one-shot: exit 0, with notices")
        warehouse = work / "out" / f"drip_{mode}.duckdb"
        codes, notices = _drip(bundle, drip_config, warehouse)
        ok &= _check(
            codes[-1] == _EXIT_DRAINED and all(c == 0 for c in codes[:-1]),
            f"drip: {len(codes) - 1} windows, then drained",
        )
        ok &= _check(
            all(n == expected for n in notices),
            "each invocation's column-absent notices equal the one-shot's",
        )
        result = compare_datasets(one_shot, warehouse, tables=_author_tables(one_shot))
        if not result.equal:
            print(render_comparison_text(result))
        ok &= _check(result.equal, "the drained warehouse equals the one-shot export")
    return ok


def identity_step() -> bool:
    """Step 4: the identity harness compares equal to the baseline."""
    print("4. the identity harness")
    result = subprocess.run(
        [
            sys.executable,
            str(_SPRINT_DIR / "demos" / "identity_harness.py"),
            "compare",
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_SECONDS,
        check=False,
    )
    for line in result.stdout.splitlines():
        print(f"    {line}")
    return _check(result.returncode == 0, "identity compare: no unexpected difference")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        ok = spanning_step(work)
        (work / "bed").mkdir()
        bed = build_bed_bundles(work / "bed")
        ok &= bed_step(work, bed)
        ok &= drip_step(work, bed)
    ok &= identity_step()
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print(
        "SUCCESS: streaming and every incremental mode export a marked bundle"
        " as well as they can, each notice printed once"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
