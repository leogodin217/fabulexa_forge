#!/usr/bin/env python3
"""What the examples export from this checkout, as one line per output: did a
step move anything it did not announce?

Runs every committed export config of the chosen worlds with this checkout's own
forge: the full export, the first three daily or monthly portions and one range,
each as CSV and as DuckDB, and for a dimensional config playback's `state` and
`window` at three moments (`tools/qa/asks_cost.py --hash`). Run it once in a
checkout of `main` and once in the step's, then compare the two:

    cd <checkout> && uv run python <this file> --bundles DIR --out DIR [WORLD...]
    diff MAIN/outputs.tsv STEP/outputs.tsv      # what moved
    paste MAIN/cost.tsv STEP/cost.tsv           # seconds and peak MiB of each run

`--bundles` holds `<world>/bundle`; it is read, never written. `--out` is made new
and holds the exports too: about 2 GB for all worlds.

A CSV, a README or a manifest counts by its bytes; a DuckDB file, whose bytes differ
from run to run, by each table's columns, types and rows in order. A drip's stored
fingerprint is left out: it changes with every config key. A failed run is a
line of its own (its exit code and last message), so a new refusal shows as well.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import yaml

_FORGE = str(Path(sys.executable).with_name("fabulexa-forge"))
_CONFIGS = ("dimensional", "source", "base")
_DAY_NS = 86_400 * 10**9
_PORTIONS = 3
_NEW_KEY = b'    "query_tables": null,\n'
"""The one line step 4 adds to every manifest; left out of its digest, so that one
list from `main` serves every step."""
_CURSOR = ".fabulexa-forge-cursor.json"
"""A CSV drip's cursor. Its `fingerprint` covers the whole config, so that key
changed it for every drip; it is left out here, and in DuckDB's `_export_meta`."""


def run(command: list[str], log: Path) -> tuple[int, float, float, str]:
    """Run one command: exit code, seconds, peak MiB, last line it printed."""
    began = time.perf_counter()
    with log.open("wb") as sink:
        child = subprocess.Popen(command, stdout=sink, stderr=subprocess.STDOUT)
        _, status, usage = os.wait4(child.pid, 0)
        child.returncode = os.waitstatus_to_exitcode(status)
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    seconds = time.perf_counter() - began
    return child.returncode, seconds, usage.ru_maxrss / 1024, (lines or [""])[-1]


def digests(target: Path) -> list[tuple[str, str]]:
    """Each output under `target` (a file or a directory) with its digest."""
    found = []
    for path in sorted(p for p in target.rglob("*") if p.is_file()):
        name = str(path.relative_to(target))
        if path.suffix != ".duckdb":
            content = path.read_bytes().replace(_NEW_KEY, b"")
            if path.name == _CURSOR:
                cursor = json.loads(content)
                del cursor["fingerprint"]
                content = json.dumps(cursor).encode()
            found.append((name, hashlib.sha256(content).hexdigest()))
            continue
        with duckdb.connect(str(path), read_only=True) as conn:
            for (table,) in conn.execute(
                "SELECT table_name FROM duckdb_tables() ORDER BY 1"
            ).fetchall():
                digest = hashlib.sha256()
                quoted = '"' + table.replace('"', '""') + '"'
                digest.update(
                    repr(conn.execute(f"DESCRIBE {quoted}").fetchall()).encode()
                )
                wanted = "* EXCLUDE (fingerprint)" if table == "_export_meta" else "*"
                rows = conn.execute(f"SELECT {wanted} FROM {quoted}")
                while batch := rows.fetchmany(50_000):
                    digest.update(repr(batch).encode())
                found.append((f"{name}:{table}", digest.hexdigest()))
    return found


def world_runs(
    world: Path, bundle: Path, out: Path
) -> list[tuple[str, list[list[str]], Path]]:
    """Every run of one world: its name, its commands in order, its target."""
    sidecar = json.loads((bundle / "base.json").read_text(encoding="utf-8"))
    span = sidecar["branches"][0]["slice_at"]
    runtime = sidecar.get("runtime")
    period = "day" if span < 60 * _DAY_NS else "month"
    runs: list[tuple[str, list[list[str]], Path]] = []
    for mode in _CONFIGS:
        config = world / f"{mode}.yaml"
        if not config.exists():
            continue
        # A supplement or an overlay is found beside the config, so the config
        # with the portions' period is written beside links to the world's files.
        beside = out / "configs" / world.name
        beside.mkdir(parents=True, exist_ok=True)
        for file in world.iterdir():
            if file.is_file() and not (beside / file.name).exists():
                (beside / file.name).symlink_to(file)
        text = config.read_text(encoding="utf-8")
        if "incremental" not in yaml.safe_load(text):
            text += f"\nincremental:\n  period: {period}\n"
        drip = beside / f"{mode}-portions.yaml"
        drip.write_text(text, encoding="utf-8")
        for fmt in ("csv", "duckdb"):

            def command(
                path: Path, target: Path, *more: str, fmt: str = fmt
            ) -> list[str]:
                out_path = target if fmt == "csv" else target / "warehouse.duckdb"
                return [_FORGE, "export", str(bundle), str(path), str(out_path)] + [
                    "--fmt",
                    fmt,
                    *more,
                ]

            full = out / "exports" / world.name / mode / fmt / "full"
            runs.append((f"{mode} {fmt} full", [command(config, full)], full))
            if runtime is None:
                continue
            portions = full.with_name("portions")
            again = [command(drip, portions, "--next")] * _PORTIONS
            runs.append((f"{mode} {fmt} portions", again, portions))
            start = datetime.fromisoformat(runtime["start_datetime"]).date()
            first = start + timedelta(days=span // _DAY_NS // 2)
            ends = ("--from", str(first), "--to", str(first + timedelta(days=1)))
            target = full.with_name("range")
            runs.append(
                (f"{mode} {fmt} range", [command(config, target, *ends)], target)
            )
        if mode == "dimensional":
            for ask in ("state", "window"):
                tool = [
                    sys.executable,
                    "tools/qa/asks_cost.py",
                    str(bundle),
                    str(config),
                ]
                asks = [*tool, "--ask", ask, "--at", "0.1,0.5,1", "--cadence", "1d"]
                target = out / "exports" / world.name / mode / ask
                runs.append((f"{mode} playback {ask}", [[*asks, "--hash"]], target))
    return runs


def main() -> None:
    """Export every chosen world and write `outputs.tsv` and `cost.tsv`."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--bundles", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("worlds", nargs="*")
    args = parser.parse_args()
    examples = Path("docs/examples").resolve()
    out: Path = args.out.resolve()
    out.mkdir(parents=True)
    names = args.worlds or sorted(
        world.name
        for world in examples.iterdir()
        if (args.bundles / world.name / "bundle" / "base.json").exists()
    )
    with (
        (out / "outputs.tsv").open("w", encoding="utf-8") as outputs,
        (out / "cost.tsv").open("w", encoding="utf-8") as cost,
    ):
        for name in names:
            bundle = (args.bundles / name / "bundle").resolve()
            for label, commands, target in world_runs(examples / name, bundle, out):
                target.mkdir(parents=True)
                if label.endswith(("csv full", "csv range")):
                    target.rmdir()  # forge makes it, and refuses one that is there
                log = out / "log.txt"
                spent, peak = 0.0, 0.0
                for index, command in enumerate(commands):
                    code, seconds, mib, last = run(command, log)
                    spent, peak = spent + seconds, max(peak, mib)
                    if code != 0:
                        print(
                            name,
                            label,
                            index,
                            f"exit {code}",
                            last,
                            sep="\t",
                            file=outputs,
                        )
                    if "playback" in label:
                        for line in log.read_text(encoding="utf-8").splitlines():
                            ask = json.loads(line) if line.startswith("{") else {}
                            if "table" in ask:
                                what = f"{ask['at']}:{ask['table']}"
                                answer = ask.get("sha", ask.get("refused"))
                                print(name, label, what, answer, sep="\t", file=outputs)
                if target.exists():
                    for what, digest in digests(target):
                        print(name, label, what, digest, sep="\t", file=outputs)
                print(name, label, f"{spent:.1f}", f"{peak:.0f}", sep="\t", file=cost)
                outputs.flush()
                cost.flush()


if __name__ == "__main__":
    main()
