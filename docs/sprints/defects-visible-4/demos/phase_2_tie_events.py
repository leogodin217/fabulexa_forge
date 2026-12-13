#!/usr/bin/env python
"""
Demo: same-instant ties in the event outputs (source log, streaming, tier 1)
and a total copy order in the source and base records tables.

Over the spanning fixture with `collide_history("order", "o01",
"state__fulfilment", "delivered")` (o01 becomes `placed@5, dispatched@30,
delivered@30`) and `duplicate_history_row("order", "o02", "state__fulfilment",
"dispatched")` (o02's `dispatched@30` row written twice), checks:

- the source log has two `update` rows for o01 at 30, `placed -> dispatched`
  then `dispatched -> delivered`, with consecutive ids;
- the source log has an `update` for o02 at 30 with `changes = {}` and its own
  id, right after o02's `placed -> dispatched` update;
- a JSONL stream of `order` has two `u` for o01 at 30 with consecutive `seq`,
  after-images `dispatched` then `delivered`, and no line carries a
  `tie_ordinal` or `row_ordinal` key;
- a tier-1 play gives the same two events with consecutive `seq`, and
  `snapshot(30)` reads o01 `delivered`;
- the recipe bed world with `t001` duplicated under a `typo` on `prop__name`,
  and its twin with every `records__*` table physically reversed, export
  byte-identical source and base CSV.

Exits 1 when any of that does not hold.

Sprint: defects-visible-4
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/defects-visible-4/demos/phase_2_tie_events.py
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.corrupt_runs import (  # noqa: E402
    collide_history,
    duplicate_history_row,
    run_corrupt,
    spanning_dir,
)
from _support.notices import discard_notice_sink  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import main as cli_main  # noqa: E402
from fabulexa_forge.config.models import StreamConfig  # noqa: E402
from fabulexa_forge.exporters.streaming.driver import stream_export  # noqa: E402
from fabulexa_forge.playback import (  # noqa: E402
    PlaybackSelection,
    RecordAtomSelection,
    open_emit,
    open_playback,
    resolve_effective_anchor,
)

_KIND = "order"
_PROPERTY = "state__fulfilment"
_TIE_INSTANT = 30
_SEED = 1
_ORDINAL_KEYS = ("tie_ordinal", "row_ordinal")

SOURCE_LOG_CONFIG = """
mode: source
source:
  events:
    name: log
    sources:
      - kind: order
"""

STREAM_CONFIG = """
content: state-changes
streams:
  - name: order
    kind: order
    properties: [state__fulfilment]
"""

BED_SOURCE_CONFIG = """
mode: source
source:
  tables:
    - name: team
      kind: team
"""

BED_BASE_CONFIG = """
mode: base
"""

_TYPO_TEAM = {
    "kind": "duplicate_rows",
    "target": {
        "table": "records__team",
        "where": {"record_id": "t001"},
        "columns": ["prop__name"],
    },
    "amount": {"count": 1},
    "mutation": {"kind": "typo"},
}
"""The bed world's `t001` duplicated with a `typo` on the copy's `prop__name`."""


def _export_csv(emit_dir: Path, config_text: str, out: Path) -> Path:
    """Run `fabulexa-forge export --fmt csv` with `config_text`; returns `out`."""
    config = out.parent / f"{out.name}.yaml"
    config.write_text(config_text)
    out.mkdir()
    code = cli_main(["export", str(emit_dir), str(config), str(out), "--fmt", "csv"])
    if code != 0:
        raise RuntimeError(f"export of {emit_dir} exited {code}")
    return out


def _check_source_log(emit_dir: Path, out: Path) -> list[str]:
    """The o01 collide's two updates and the o02 duplicate's empty update."""
    failures: list[str] = []
    export = _export_csv(emit_dir, SOURCE_LOG_CONFIG, out)
    with (export / "log.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    print("source log, o01 and o02:")
    for row in rows:
        if row["item_id"] in ("o01", "o02"):
            print(f"  id={row['id']} {row['item_id']} {row['event']} {row['changes']}")

    o01 = [r for r in rows if r["item_id"] == "o01" and r["event"] == "update"]
    o01_changes = [json.loads(r["changes"]) for r in o01[:2]]
    expected = [
        {_PROPERTY: ["placed", "dispatched"]},
        {_PROPERTY: ["dispatched", "delivered"]},
    ]
    if o01_changes != expected:
        failures.append(f"o01 updates {o01_changes} != {expected}")
    elif int(o01[1]["id"]) != int(o01[0]["id"]) + 1:
        failures.append(
            f"o01 update ids not consecutive: {o01[0]['id']}, {o01[1]['id']}"
        )

    o02 = [r for r in rows if r["item_id"] == "o02" and r["event"] == "update"]
    o02_changes = [json.loads(r["changes"]) for r in o02]
    expected_o02 = [{_PROPERTY: ["placed", "dispatched"]}, {}]
    if o02_changes != expected_o02:
        failures.append(f"o02 updates {o02_changes} != {expected_o02}")
    elif int(o02[1]["id"]) != int(o02[0]["id"]) + 1:
        failures.append("o02's empty update does not follow its dispatched update")
    ids = [int(r["id"]) for r in rows]
    if ids != list(range(1, len(rows) + 1)):
        failures.append("source log ids are not dense from 1")
    return failures


def _check_stream(emit_dir: Path, out: Path) -> list[str]:
    """The JSONL stream's two `u` for o01 at 30, no ordinal key anywhere."""
    failures: list[str] = []
    config = StreamConfig.model_validate(yaml.safe_load(STREAM_CONFIG))
    out.mkdir()
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        stream_export(emit, config, "jsonl", "file", out, anchor, discard_notice_sink)
    lines = [
        json.loads(line) for line in (out / "order.jsonl").read_text().splitlines()
    ]
    o01 = [line for line in lines if line["key"] == {"record_id": "o01"}]
    print("JSONL stream, o01:")
    for line in o01:
        print(f"  {json.dumps(line, sort_keys=True)}")
    updates = [line for line in o01 if line["op"] == "u"]
    afters = [line["after"][_PROPERTY] for line in updates]
    if afters != ["dispatched", "delivered"]:
        failures.append(f"stream o01 updates {afters} != ['dispatched', 'delivered']")
    elif updates[1]["seq"] != updates[0]["seq"] + 1:
        failures.append("stream o01 updates' seq not consecutive")
    for line in lines:
        keys = set(line) | set(line.get("after") or {})
        if keys & set(_ORDINAL_KEYS):
            failures.append(f"stream line carries an ordinal: {sorted(keys)}")
            break
    return failures


def _check_playback(emit_dir: Path) -> list[str]:
    """Tier 1's two `u` for o01 at 30 and snapshot(30)."""
    failures: list[str] = []
    selection = PlaybackSelection(
        records=(
            RecordAtomSelection(
                kind=_KIND, properties=(_PROPERTY,), record_ids=frozenset({"o01"})
            ),
        ),
        memberships=(),
    )
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_playback(emit, selection, anchor, discard_notice_sink)
        events = list(head.events(None, None))
        state = head.snapshot(_TIE_INSTANT).record_state(_KIND).to_pylist()
    print("tier-1 play, o01:")
    for event in events:
        print(f"  seq={event.seq} {event.op} t={event.event_sim_time} {event.after}")
    updates = [e for e in events if e.op == "u" and e.event_sim_time == _TIE_INSTANT]
    afters = [(e.after or {}).get(f"prop__{_PROPERTY}") for e in updates]
    if afters != ["dispatched", "delivered"]:
        failures.append(f"tier-1 o01 updates {afters} != ['dispatched', 'delivered']")
    elif updates[1].seq != updates[0].seq + 1:
        failures.append("tier-1 o01 updates' seq not consecutive")
    snapshot_value = [row[f"prop__{_PROPERTY}"] for row in state]
    print(f"tier-1 snapshot(30), o01 {_PROPERTY}: {snapshot_value}")
    if snapshot_value != ["delivered"]:
        failures.append(f"snapshot(30) o01 reads {snapshot_value} != ['delivered']")
    elif afters[-1] != snapshot_value[0]:
        failures.append("the second update's after-image differs from snapshot(30)")
    return failures


def _reverse_records(emit_dir: Path) -> None:
    """Physically reverse every `records__*` table's row order in place."""
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE table_name LIKE 'records\\_\\_%' ESCAPE '\\'"
            ).fetchall()
        ]
        for table in tables:
            conn.execute(
                f'CREATE TABLE "_rev" AS SELECT * FROM "{table}" ORDER BY rowid DESC'
            )
            conn.execute(f'DROP TABLE "{table}"')
            conn.execute(f'ALTER TABLE "_rev" RENAME TO "{table}"')


def _check_copy_order(root: Path) -> list[str]:
    """Source and base CSV of the typo'd bed world equal its reversed twin's."""
    failures: list[str] = []
    clean = root / "bed"
    build_recipe_emit(clean)
    typo = run_corrupt(clean, [_TYPO_TEAM], root / "typo", 7)
    reversed_twin = root / "typo_reversed"
    shutil.copytree(typo, reversed_twin)
    _reverse_records(reversed_twin)
    for mode, config in (("source", BED_SOURCE_CONFIG), ("base", BED_BASE_CONFIG)):
        outs = [
            _export_csv(world, config, root / f"{mode}_{world.name}")
            for world in (typo, reversed_twin)
        ]
        team = [(out / "team.csv").read_bytes() for out in outs]
        print(f"{mode} team.csv, typo'd bed world:")
        for line in team[0].decode().splitlines():
            print(f"  {line}")
        for name in sorted(path.name for path in outs[0].glob("*.csv")):
            if (outs[0] / name).read_bytes() != (outs[1] / name).read_bytes():
                failures.append(f"{mode} {name} differs on the reversed twin")
    return failures


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        clean = spanning_dir(root / "clean")
        tied = run_corrupt(
            clean,
            [
                collide_history(_KIND, "o01", _PROPERTY, "delivered"),
                duplicate_history_row(_KIND, "o02", _PROPERTY, "dispatched"),
            ],
            root / "tied",
            _SEED,
        )
        failures = (
            _check_source_log(tied, root / "source_log")
            + _check_stream(tied, root / "stream")
            + _check_playback(tied)
            + _check_copy_order(root)
        )
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "SUCCESS: the o01 collide shows two consecutive updates at 30 in the source"
        " log, the JSONL stream and tier 1 (snapshot(30) delivered); the o02"
        " duplicate's empty update has its own id; the typo'd bed world's source"
        " and base CSV are byte-identical with its records tables reversed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
