"""Shared steps of the QA-gate tests: load a `tools/` script as a module,
write a bundle, export a config to DuckDB, run a gate script, and mutate an
export output.

The gates are data-only scripts (duckdb + yaml + stdlib). A test runs a
gate's `main(argv)` in-process (`run_gate`), so coverage measures the gate's
own lines, judged on exit code and report as the harness judges it;
`test_gate_scripts_cli.py` runs each one once as the subprocess the harness
starts. Only the export step imports `fabulexa_forge`; a negative case
mutates the exported **dataset**, never the bundle.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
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
    from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
QA_TOOLS = REPO_ROOT / "tools" / "qa"


def load_tool(relative: str, name: str) -> ModuleType:
    """`REPO_ROOT / relative` loaded as the module `name`, registered in
    `sys.modules` (its dataclasses resolve their module through it). The
    tool's directory is appended to `sys.path`, as running it as a script puts
    it first, so it imports its siblings (`tools/qa/qa_sql.py`); appended, so
    a tool named like a stdlib module (`profile.py`) shadows nothing."""
    if name in sys.modules:
        return sys.modules[name]
    path = REPO_ROOT / relative
    if str(path.parent) not in sys.path:
        sys.path.append(str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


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
    """Run `tools/qa/<script>`'s `main` in-process on `args` and return (exit
    code, parsed JSON report). The script is loaded as `qa_gate_<stem>`."""
    module = load_tool(f"tools/qa/{script}", f"qa_gate_{Path(script).stem}")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = module.main([str(arg) for arg in args])
    return code, json.loads(out.getvalue())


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
