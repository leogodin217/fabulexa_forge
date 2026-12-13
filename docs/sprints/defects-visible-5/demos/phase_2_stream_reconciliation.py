#!/usr/bin/env python
"""
Demo: streaming reconciliation at the tape's end.

Writes the spanning fixture (`slice_at` 100) and a corrupt run over it whose
`mutate_cells` sets customer k01's `prop__state__loyalty` records cell to the
sentinel `lost` (its `history` still ends on `gold`). Streams one `customer`
stream projecting `state__loyalty` to JSONL and to Debezium through the file
sink and prints the last line of each: an `op "r"` for k01 at 100 carrying
`lost`, with an ordinary `seq` (one past the stream's last other event);
Debezium's `before` is null, `source.snapshot` is "true" and `lsn` is its
`seq`. A stream head's seek at 100 shows `lost` in k01's seek `r`, and a
bounded head ending at 101 includes the closing `r`. Finally the clean
fixture's `init` streaming proposal streams (JSONL and Debezium, `--fast`)
byte-identically to the clean-identity goldens, with no `r`.

Sprint: defects-visible-5
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/defects-visible-5/demos/phase_2_stream_reconciliation.py
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import sys
import tempfile
from pathlib import Path
from typing import Literal

import yaml

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.corrupt_runs import mutate_cell, write_spanning_bundles  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402

from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.cli import main as cli_main  # noqa: E402
from fabulexa_forge.config.models import StreamConfig  # noqa: E402
from fabulexa_forge.exporters.streaming.driver import stream_export  # noqa: E402
from fabulexa_forge.exporters.streaming.types import StreamEvent  # noqa: E402
from fabulexa_forge.playback.stream import open_stream_playback  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

KIND = "customer"
RECORD_ID = "k01"
PROPERTY = "state__loyalty"
COLUMN = f"prop__{PROPERTY}"
MUTATED = "lost"
SLICE_AT = 100
SEED = 7

DEBEZIUM_BLOCK = {
    "debezium": {
        "schemas_enable": True,
        "source": {
            "connector": "postgresql",
            "name": "spanning",
            "db": "spanning",
            "schema": "public",
            "version": "1.9.0.Final",
        },
    }
}
"""The source identity `--fmt debezium` requires (the clean-identity test's)."""

STREAM_CONFIG = StreamConfig.model_validate(
    {
        "content": "state-changes",
        "streams": [{"name": KIND, "kind": KIND, "properties": [PROPERTY]}],
        **DEBEZIUM_BLOCK,
    }
)
"""One `customer` stream projecting `state__loyalty`, with a Debezium block."""

GOLDEN = REPO / "tests/integration/golden/clean_identity/spanning.json"


def stream_lines(
    bundle: Path, fmt: Literal["jsonl", "debezium"], out: Path
) -> list[dict[str, object]]:
    """The `customer` topic's lines of a file-sink stream export, parsed."""
    out.mkdir()
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        stream_export(
            emit, STREAM_CONFIG, fmt, "file", out, anchor, discard_notice_sink
        )
    text = (out / f"{KIND}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def head_events(bundle: Path, at: int | None, end: int | None) -> list[StreamEvent]:
    """A stream head's seek to `at` (when given), else its bounded [0, end)."""
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_stream_playback(emit, STREAM_CONFIG, anchor, discard_notice_sink)
        if at is not None:
            return list(head.seek(at))
        return list(head.events(0, end))


def cli(argv: list[str]) -> int:
    """Run the CLI's own entry point, its stdout and stderr swallowed."""
    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        return cli_main(argv)


def digests(out: Path) -> dict[str, str]:
    """Each output file's SHA-256, by file name."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(out.iterdir())
    }


def clean_streams(clean: Path, root: Path) -> dict[str, dict[str, str]]:
    """Stream the clean fixture's `init` streaming proposal in both formats;
    each case's output digests."""
    proposal = root / "streaming.yaml"
    assert cli(["init", str(clean), str(proposal), "--mode", "streaming"]) == 0
    debezium = root / "debezium.yaml"
    data = yaml.safe_load(proposal.read_text(encoding="utf-8"))
    debezium.write_text(
        yaml.safe_dump({**data, **DEBEZIUM_BLOCK}, sort_keys=False), encoding="utf-8"
    )
    cases = {
        "stream-jsonl": (proposal, "jsonl"),
        "stream-debezium": (debezium, "debezium"),
    }
    result: dict[str, dict[str, str]] = {}
    for name, (config, fmt) in cases.items():
        out = root / name
        out.mkdir()
        argv = ["stream", str(clean), str(config), "--fmt", fmt, "--sink", "file"]
        assert cli([*argv, "--out", str(out), "--fast"]) == 0
        result[name] = digests(out)
    return result


def main() -> int:
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        operation = mutate_cell(
            f"records__{KIND}",
            RECORD_ID,
            COLUMN,
            {"kind": "sentinel", "value": MUTATED},
        )
        bundles = write_spanning_bundles(root, {"mutated": (operation,)}, SEED)
        mutated = bundles["mutated"]

        jsonl = stream_lines(mutated, "jsonl", root / "jsonl")
        last = jsonl[-1]
        print("== JSONL, the last line:")
        print(f"  {json.dumps(last)}")
        if (last["op"], last["key"], last["after"]) != (
            "r",
            {"record_id": RECORD_ID},
            {"record_id": RECORD_ID, PROPERTY: MUTATED},
        ):
            failures.append(f"JSONL: the last line is not k01's r with {MUTATED!r}")
        if [line["seq"] for line in jsonl] != list(range(1, len(jsonl) + 1)):
            failures.append("JSONL: seq is not ordinary and consecutive")
        if [line["op"] for line in jsonl[:-1]].count("r"):
            failures.append("JSONL: an r before the tape's end")

        debezium = stream_lines(mutated, "debezium", root / "debezium")
        payload = debezium[-1]["payload"]
        assert isinstance(payload, dict)
        source = payload["source"]
        print("== Debezium, the last envelope:")
        print(
            f"  op={payload['op']} before={payload['before']} after={payload['after']}"
        )
        print(f"  source.snapshot={source['snapshot']} source.lsn={source['lsn']}")
        if (payload["op"], payload["before"], source["snapshot"]) != (
            "r",
            None,
            "true",
        ):
            failures.append("Debezium: the last envelope is not a snapshot-read r")
        if source["lsn"] != last["seq"]:
            failures.append("Debezium: lsn is not the r's seq")
        if payload["after"] != last["after"]:
            failures.append("Debezium: the after-image differs from JSONL's")

        seek = head_events(mutated, SLICE_AT, None)
        seek_r = next(e for e in seek if e.op == "r" and e.record_id == RECORD_ID)
        print(f"== seek at {SLICE_AT}: k01's seek r, seq {seek_r.seq}, {seek_r.after}")
        if seek_r.after != last["after"]:
            failures.append("seek: k01's seek r shows another value")
        if seek_r.seq != last["seq"]:
            failures.append("seek: N does not count the closing r")

        bounded = head_events(mutated, None, SLICE_AT + 1)
        tail = bounded[-1]
        print(
            f"== bounded head [0, {SLICE_AT + 1}): last event"
            f" seq {tail.seq} op {tail.op} {tail.record_id}@{tail.event_sim_time}"
        )
        if (tail.seq, tail.op, tail.record_id) != (last["seq"], "r", RECORD_ID):
            failures.append("bounded head: the closing r is missing")

        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        for name, files in clean_streams(bundles["clean"], root).items():
            same = files == golden[name]["files"]
            print(f"== clean {name}: byte-identical to the golden: {same}")
            if not same:
                failures.append(f"clean {name} moved")
        clean_lines = stream_lines(bundles["clean"], "jsonl", root / "clean_jsonl")
        if any(line["op"] == "r" for line in clean_lines):
            failures.append("clean: an r event appeared")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "\nSUCCESS: the corrupted stream closes with k01's r at the tape's end in"
        " both formats, seek and bounded heads agree, and clean streams do not move"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
