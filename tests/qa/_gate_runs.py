"""Shared steps of the QA-gate tests: write a bundle, export a config to
DuckDB, run a gate script as a subprocess, and mutate an export output.

The gates are data-only scripts (duckdb + yaml + stdlib), so they are run the
way the harness runs them: as subprocesses, judged on exit code and report.
Only the export step imports `fabulexa_forge`; a negative case mutates the
exported **dataset**, never the bundle.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import yaml
from _support.spanning import write_spanning

from fabulexa_forge.cli import cmd_export

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

REPO_ROOT = Path(__file__).resolve().parents[2]
QA_TOOLS = REPO_ROOT / "tools" / "qa"


def write_spanning_bundle(dest: Path) -> Path:
    """Create `dest` and write the spanning dimensional fixture into it."""
    dest.mkdir()
    write_spanning(dest, None)
    return dest


def export_to_duckdb(
    bundle: Path,
    config_text: str,
    root: Path,
    base_date: datetime | None = None,
    timezone: str | None = None,
) -> tuple[Path, Path]:
    """Write `config_text` under `root`, then export it from `bundle` to DuckDB,
    under the CLI's `--base-date` / `--timezone` when given.

    The config and dataset files are named from the config's `mode`
    (`<mode>.yaml`, `<mode>.duckdb`). The config is written before the export,
    so no input is newer than the dataset (`run_gates.sh` reports a stale
    dataset rather than gating it).

    Returns:
        (config path, dataset path).

    Raises:
        AssertionError: The export exited non-zero.
    """
    mode = yaml.safe_load(config_text)["mode"]
    config = root / f"{mode}.yaml"
    config.write_text(config_text, encoding="utf-8")
    dataset = root / f"{mode}.duckdb"
    code = cmd_export(bundle, config, dataset, "duckdb", base_date, timezone)
    assert code == 0, f"export of {config} exited {code}"
    return config, dataset


def run_gate(script: str, *args: str | Path) -> tuple[int, dict[str, object]]:
    """Run `tools/qa/<script>` and return (exit code, parsed JSON report)."""
    proc = subprocess.run(
        [sys.executable, str(QA_TOOLS / script), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode, json.loads(proc.stdout)


def set_one_cell(dataset: Path, table: str, column: str, value: object) -> None:
    """Overwrite `column` on one row of `table` in the dataset (the first by
    rowid whose `column` is not NULL) — the negative case's injected defect."""
    with duckdb.connect(str(dataset)) as con:
        con.execute(
            f'UPDATE "{table}" SET "{column}" = ?'
            f' WHERE rowid = (SELECT min(rowid) FROM "{table}"'
            f' WHERE "{column}" IS NOT NULL)',
            [value],
        )


def run_gates_command(
    bundle: Path,
    config: Path,
    dataset: Path,
    label: str,
    expected_empty: Path | None,
    anchor: Sequence[str] = (),
) -> list[str]:
    """The `run_gates.sh` argv gating one dataset under the matrix row `label`,
    passing `expected_empty` as `--expected-empty` when not None, and `anchor`
    (`--base-date DATE --timezone TZ`) verbatim."""
    allowlist = (
        [] if expected_empty is None else ["--expected-empty", str(expected_empty)]
    )
    return [
        "bash",
        str(QA_TOOLS / "run_gates.sh"),
        "--dataset",
        str(dataset),
        "--config",
        str(config),
        "--bundle",
        str(bundle),
        "--label",
        label,
        *allowlist,
        *anchor,
    ]


def matrix_cells(stdout: str, label: str) -> list[str]:
    """`run_gates.sh`'s cells for `label`: scd2, refs, trace, zero, then
    determinism, in print order."""
    return [
        cell
        for line in stdout.splitlines()
        if line.split()[:1] == [label]
        for cell in line.split()[1:]
    ]
