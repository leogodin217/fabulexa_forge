#!/usr/bin/env python
"""
Demo: forge carries any type a producer declares, through one cast.

1. The clean typed world (tracked BIGINT, DOUBLE, DATE, UUID, BOOLEAN and
   HUGEINT properties) streams, exports a type-2 table and drips a source
   state table at exit 0 with the world's own values: no `r` event, no closing
   version, and each drip week holds that week's values.
2. A `where` on the DATE and on the UUID column selects the known gadgets in
   source, dimensional and streaming (scalar, list, `[null]`, `not_in`).
3. `2024-13-01` on the DATE column is refused at load in each mode, naming the
   config path; nothing is written.
4. The type-name check admits the types DuckDB prints and refuses each
   injection string; a bundle that declares one is refused by name.

Exits non-zero on any step that does not hold.

Sprint: declared-types
Phase: 1

Run from the worktree root:
    uv run python docs/sprints/declared-types/demos/phase_1_type_names.py
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.typed_world import (  # noqa: E402
    GADGET_IDS,
    TRACKED_PROPERTIES,
    typed_uuid,
    write_typed_emit,
)

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge._sql import is_declared_type_name  # noqa: E402

TYPE2_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_gadget
      role: dim
      scd: type2
      source: {grain: records, kind: gadget}
      key: [gadget_id, valid_from]
      columns:
        - {name: gadget_id, from: record_id}
        - {name: due, from: prop__due}
        - {name: tag, from: prop__tag}
        - {name: big, from: prop__big}
        - {name: valid_from, derived: {scd_window: valid_from}}
"""

DRIP_CONFIG = """
mode: source
incremental: {period: week}
source:
  tables:
    - {name: gadgets, kind: gadget}
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - {name: gadgets, kind: gadget, properties: [due, tag]}
"""

WHERE_CONFIGS = {
    "source": """
mode: source
source:
  tables:
    - {name: gadgets, kind: gadget, where: WHERE}
""",
    "dimensional": """
mode: dimensional
dimensional:
  tables:
    - name: gadgets
      role: dim
      scd: type1
      source: {grain: records, kind: gadget, where: WHERE}
      key: [gadget_id]
      columns:
        - {name: gadget_id, from: record_id}
""",
    "streaming": """
content: state-changes
streams:
  - {name: gadgets, kind: gadget, properties: [due], where: WHERE}
""",
}
"""One config per mode that takes a `where`; WHERE is replaced."""

SELECTIONS: list[tuple[dict[str, object], set[str]]] = [
    ({"prop__made": "2024-1-5"}, {"g0", "g1"}),
    ({"prop__made": ["2024-01-05", "2024-03-01"]}, {"g0", "g1", "g2"}),
    ({"prop__made": [None]}, {"g3"}),
    ({"prop__made": {"not_in": "2024-01-05"}}, {"g2", "g3"}),
    ({"prop__batch": typed_uuid(1).upper()}, {"g0", "g2"}),
    ({"prop__batch": [typed_uuid(2), None]}, {"g1", "g3"}),
    ({"prop__batch": [None]}, {"g3"}),
    ({"prop__batch": {"not_in": [typed_uuid(1)]}}, {"g1", "g3"}),
]
"""Each `where` and the gadgets it selects."""

TYPE_NAMES = [
    "UUID",
    "DECIMAL(18,3)",
    "TIMESTAMP WITH TIME ZONE",
    "INTEGER[3]",
    'STRUCT(a INTEGER, "b c" VARCHAR[])',
    "MAP(VARCHAR, HUGEINT)",
    "ENUM('a', 'it''s')",
]

INJECTIONS = [
    "BIGINT) FROM x --",
    "BIGINT; SELECT 1",
    "BIGINT /* */",
    "BIGINT -- c",
    "BIGINT, 1",
    "DECIMAL(18",
    "",
    r"ENUM(E'\' , ')) AS x , 42 AS leaked --')",
]


def _check(held: bool, label: str) -> bool:
    """Print one step's outcome; return whether it held."""
    print(f"  [{'ok' if held else 'FAIL'}] {label}")
    return held


def _cli(args: list[str]) -> tuple[int, str]:
    """Run the CLI in process; return (exit code, stderr)."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    return code, stderr.getvalue()


def _export(bundle: Path, config: str, out: Path, *flags: str) -> tuple[int, str]:
    """`fabulexa-forge export --fmt duckdb` of a config text."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    return _cli(
        ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb", *flags]
    )


def _stream(bundle: Path, config: str, out: Path) -> tuple[int, str]:
    """`fabulexa-forge stream` of a config text into JSONL files under `out`."""
    out.mkdir()
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    args = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
    return _cli(["stream", str(bundle), str(config_path), *args])


def _events(out: Path) -> list[dict[str, Any]]:
    """Every event a stream run wrote."""
    return [
        json.loads(line)
        for path in sorted(out.rglob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _rows(database: Path, sql: str) -> list[tuple[object, ...]]:
    """A query's rows over a written DuckDB export."""
    with duckdb.connect(str(database), read_only=True) as conn:
        return conn.execute(sql).fetchall()


def clean_step(work: Path, bundle: Path) -> bool:
    """Step 1: the stream, the type-2 table and the drip carry the values."""
    print("1. A clean bundle with DATE, UUID and HUGEINT properties")
    due, tag, big = (TRACKED_PROPERTIES[name] for name in ("due", "tag", "big"))
    created = [
        (g, due.created[i], tag.created[i], big.created[i])
        for i, g in enumerate(GADGET_IDS)
    ]
    changed = [
        (g, due.changed[i], tag.changed[i], big.changed[i])
        for i, g in enumerate(GADGET_IDS)
    ]

    code, stderr = _stream(bundle, STREAM_CONFIG, work / "stream")
    events = _events(work / "stream")
    images = [
        (event["op"], after["due"], after["tag"])
        for event in events
        if isinstance(after := event["after"], dict)
    ]
    wanted = [("c", row[1], row[2]) for row in created]
    wanted += [("u", row[1], row[2]) for row in changed]
    ok = _check(code == 0, f"the stream exits 0 {stderr.strip()}")
    ok &= _check(sorted(map(str, images)) == sorted(map(str, wanted)), "its values")
    ok &= _check(all(event["op"] != "r" for event in events), "it has no `r` event")

    code, stderr = _export(bundle, TYPE2_CONFIG, work / "type2.duckdb")
    ok &= _check(code == 0, f"the type-2 table exits 0 {stderr.strip()}")
    versions = _rows(
        work / "type2.duckdb",
        "SELECT gadget_id, due::VARCHAR, tag::VARCHAR, big::HUGEINT::VARCHAR"
        " FROM dim_gadget ORDER BY gadget_id, valid_from",
    )
    two_each = [row for pair in zip(created, changed, strict=True) for row in pair]
    ok &= _check(versions == two_each, "two versions a gadget, no closing version")

    drip = work / "drip.duckdb"
    for week, wanted_rows in enumerate((created, changed, changed), start=1):
        code, stderr = _export(bundle, DRIP_CONFIG, drip, "--next")
        ok &= _check(code == 0, f"drip week {week} exits 0 {stderr.strip()}")
        state = _rows(
            drip,
            "SELECT id, due::VARCHAR, tag::VARCHAR, big::HUGEINT::VARCHAR"
            " FROM gadgets ORDER BY id",
        )
        ok &= _check(state == wanted_rows, f"drip week {week} holds its values")
    return ok


def _run_where(
    work: Path, bundle: Path, mode: str, where: dict[str, object], run: str
) -> tuple[int, str, set[str]]:
    """One mode's run under a `where`: (exit code, stderr, selected gadgets)."""
    flow = yaml.safe_dump(where, default_flow_style=True, width=1000).strip()
    config = WHERE_CONFIGS[mode].replace("WHERE", flow)
    if mode == "streaming":
        out = work / run
        code, stderr = _stream(bundle, config, out)
        return code, stderr, {str(event["key"]["record_id"]) for event in _events(out)}
    out = work / f"{run}.duckdb"
    code, stderr = _export(bundle, config, out)
    if not out.exists():
        return code, stderr, set()
    key = "id" if mode == "source" else "gadget_id"
    return (
        code,
        stderr,
        {str(row[0]) for row in _rows(out, f"SELECT {key} FROM gadgets")},
    )


def where_step(work: Path, bundle: Path) -> bool:
    """Step 2: each `where` selects the known gadgets in each mode."""
    print("2. `where` on a DATE and on a UUID column")
    ok = True
    for mode in WHERE_CONFIGS:
        for index, (where, wanted) in enumerate(SELECTIONS):
            code, stderr, selected = _run_where(
                work, bundle, mode, where, f"where_{mode}_{index}"
            )
            held = code == 0 and selected == wanted
            detail = "" if held else f" got {sorted(selected)} {stderr.strip()}"
            ok &= _check(held, f"{mode}: {where} -> {sorted(wanted)}{detail}")
    return ok


def refusal_step(work: Path, bundle: Path) -> bool:
    """Step 3: an element the type cannot hold is refused at load."""
    print("3. An element a DATE cannot hold")
    ok = True
    for mode in WHERE_CONFIGS:
        code, stderr, selected = _run_where(
            work, bundle, mode, {"prop__made": "2024-13-01"}, f"refused_{mode}"
        )
        held = (
            code == 1
            and not selected
            and "prop__made: '2024-13-01' does not cast to DATE" in stderr
        )
        ok &= _check(held, f"{mode}: {stderr.strip()}")
    return ok


def type_name_step(work: Path, bundle: Path) -> bool:
    """Step 4: the check, and a bundle that declares an injection string."""
    print("4. The type-name check")
    ok = True
    for name in TYPE_NAMES:
        ok &= _check(is_declared_type_name(name), f"admitted: {name}")
    for name in INJECTIONS:
        ok &= _check(not is_declared_type_name(name), f"refused: {name!r}")

    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    columns = next(t for t in sidecar["tables"] if t["name"] == "records__gadget")
    due = next(c for c in columns["columns"] if c["name"] == "prop__due")
    for name in (INJECTIONS[0], INJECTIONS[-1]):
        due["type"] = name
        (bundle / "base.json").write_text(json.dumps(sidecar), encoding="utf-8")
        out = work / f"injected_{INJECTIONS.index(name)}.duckdb"
        code, stderr = _export(bundle, TYPE2_CONFIG, out)
        ok &= _check(
            code == 1 and repr(name) in stderr and not out.exists(),
            f"a bundle declaring it: {stderr.strip()}",
        )
    return ok


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        bundle = work / "bundle"
        bundle.mkdir()
        write_typed_emit(bundle, presentation_id_type="UUID", history_texts={})
        ok = clean_step(work, bundle)
        ok &= where_step(work, bundle)
        ok &= refusal_step(work, bundle)
        ok &= type_name_step(work, bundle)
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: every declared type goes through one cast")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
