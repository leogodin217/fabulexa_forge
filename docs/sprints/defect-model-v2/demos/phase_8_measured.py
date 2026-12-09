#!/usr/bin/env python
"""
Demo: the defect-model-v2 corrupter measured on security-logs, beside sprint 1.

Reads the two measurement runs' `results.tsv` lines -- this sprint's
(`~/.cache/forge-control/doc6-s2/`) and sprint 1's (`~/.cache/forge-control/
doc6-s1/`) -- for `drop_1pct.yaml` and `every_op_1pct.yaml`, prints them side by
side (wall seconds, peak GiB, status, THP setting) with the S2/S1 ratios for wall
and peak, then each sprint-2 run's `defects.json` `defect_manifest_version` and
`counts.by_impact`.

`results.tsv` lines are tab-separated, no header:
    config  rc  wall_s  peak_kB  peak_GiB  status  thp=<setting>

Exits non-zero, naming the reason, when an input file is missing, a sprint-2
line is absent, its rc is not 0 or its status is not `ok` (bounds: 120 s,
4 GiB), or a sprint-2 manifest's `defect_manifest_version` is not
`DEFECT_MANIFEST_VERSION`.

Sprint: defect-model-v2
Phase: 8

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_8_measured.py
"""

from __future__ import annotations

import json
from pathlib import Path

from fabulexa_forge.corrupters.manifest import DEFECT_MANIFEST_VERSION

CONTROL = Path.home() / ".cache" / "forge-control"
S1_DIR = CONTROL / "doc6-s1"
S2_DIR = CONTROL / "doc6-s2"
CONFIGS = ("drop_1pct.yaml", "every_op_1pct.yaml")
WALL_BOUND_S = 120.0
PEAK_BOUND_GIB = 4.0


class DemoFailure(Exception):
    """A measured input is missing or out of bounds."""


def _results(path: Path) -> dict[str, list[str]]:
    """Map config name -> its tab-separated `results.tsv` fields."""
    if not path.is_file():
        raise DemoFailure(f"missing results file: {path}")
    rows: dict[str, list[str]] = {}
    for line in path.read_text().splitlines():
        if line.strip():
            fields = line.split("\t")
            rows[fields[0]] = fields
    return rows


def _describe(fields: list[str]) -> str:
    _, rc, wall, _, peak_gib, status, thp = fields
    return f"rc={rc} wall={wall:>7}s peak={peak_gib:>6}GiB {status:<4} {thp}"


def _check_s2(config: str, fields: list[str]) -> None:
    _, rc, wall, _, peak_gib, status, _ = fields
    if rc != "0":
        raise DemoFailure(f"{config}: sprint-2 rc={rc}, expected 0")
    if status != "ok":
        raise DemoFailure(f"{config}: sprint-2 status={status}, expected ok")
    if float(wall) > WALL_BOUND_S:
        raise DemoFailure(f"{config}: wall {wall}s exceeds {WALL_BOUND_S}s")
    if float(peak_gib) > PEAK_BOUND_GIB:
        raise DemoFailure(f"{config}: peak {peak_gib} GiB exceeds {PEAK_BOUND_GIB} GiB")


def _manifest(config: str) -> dict[str, object]:
    path = S2_DIR / config.removesuffix(".yaml") / "defects.json"
    if not path.is_file():
        raise DemoFailure(f"missing defect manifest: {path}")
    manifest: dict[str, object] = json.loads(path.read_text())
    version = manifest["defect_manifest_version"]
    if version != DEFECT_MANIFEST_VERSION:
        raise DemoFailure(
            f"{path}: defect_manifest_version={version},"
            f" expected {DEFECT_MANIFEST_VERSION}"
        )
    return manifest


def _run() -> None:
    s2 = _results(S2_DIR / "results.tsv")
    s1 = _results(S1_DIR / "results.tsv")
    for config in CONFIGS:
        if config not in s2:
            raise DemoFailure(f"{config}: no line in {S2_DIR / 'results.tsv'}")
        if config not in s1:
            raise DemoFailure(f"{config}: no line in {S1_DIR / 'results.tsv'}")
        now, before = s2[config], s1[config]
        _check_s2(config, now)
        manifest = _manifest(config)
        counts = manifest["counts"]
        assert isinstance(counts, dict)
        print(f"== {config}")
        print(f"  S2  {_describe(now)}")
        print(f"  S1  {_describe(before)}")
        print(
            f"  S2/S1  wall x{float(now[2]) / float(before[2]):.2f}"
            f"  peak x{float(now[4]) / float(before[4]):.2f}"
        )
        print(f"  defect_manifest_version: {manifest['defect_manifest_version']}")
        print(f"  counts.by_impact: {json.dumps(counts['by_impact'], sort_keys=True)}")


def main() -> int:
    try:
        _run()
    except DemoFailure as failure:
        print(f"FAIL: {failure}")
        return 1
    print(
        f"SUCCESS: both sprint-2 runs within {WALL_BOUND_S:g} s"
        f" / {PEAK_BOUND_GIB:g} GiB,"
        f" manifests at version {DEFECT_MANIFEST_VERSION}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
