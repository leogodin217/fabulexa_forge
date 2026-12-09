#!/usr/bin/env python3
"""The merge-gate matrix: every named world through every mode and the corrupters.

A world is a directory of the examples root holding a committed export, stream
or corrupt config and a bundle. Its rows follow one rule (the tree is the
matrix, so the two cannot drift): `validate` of the input emit; for
dimensional, source, base and stream the curated config if present, else the
unedited `init` proposal (a bare `mode: base` config for base); the curated
`corrupt.yaml` if present; `corrupt-every-op` (`tools/every_operation.py`'s
config); and `corrupted-source` (the world's source config on the every-op
output).

Each run and each check goes through `measure`: the optional `--wrap` command
(the exclusive gate in the real run), then this file's own `--measure`
self-invocation, which runs the command as its child and reports its resident
peak and the host's THP setting. Exports are gated by `tools/qa/run_gates.sh`
and profiled by `tools/qa/profile.py`; streams are profiled; a row its world's
`labels.yaml` names under `unlabeled:` is label-checked. On `corrupted-source`
the scd2 and refs cells are recorded `info:<cell>`, not counted: a declared
dangling reference or shifted tick is the defect showing, not the exporter
breaking.

Repo-side only, run through this repo's venv (it imports forge's reader, to
read whether an emit has a runtime anchor):

    uv run python tools/merge_gate.py --work DIR --report DIR [--wrap CMD]
        [--examples DIR] [--only WORLD[/ROW]]...

Exit: the number of rows that are not clean (0 = the matrix is clean); 2 on a
usage error.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import resource
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

import yaml

from fabulexa_forge.reader import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence

#: The owner's rule: every published export peaks under 4 GiB.
PEAK_BOUND_GIB: Final[float] = 4.0

#: The base date given to source and stream runs on an emit with no runtime anchor.
ANCHORLESS_BASE_DATE: Final[str] = "2024-01-01"

#: The zone given beside it: a base date alone resolves no timezone.
ANCHORLESS_TIMEZONE: Final[str] = "UTC"

#: The anchor arguments of an anchorless emit's source and stream rows.
ANCHOR_ARGS: Final[tuple[str, ...]] = (
    "--base-date",
    ANCHORLESS_BASE_DATE,
    "--timezone",
    ANCHORLESS_TIMEZONE,
)

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
EXAMPLES_ROOT: Final[Path] = REPO_ROOT / "docs" / "examples"
QA_TOOLS: Final[Path] = REPO_ROOT / "tools" / "qa"
EVERY_OPERATION: Final[Path] = REPO_ROOT / "tools" / "every_operation.py"
#: The forge CLI of the interpreter running this file (this repo's venv).
FORGE_CLI: Final[Path] = Path(sys.executable).parent / "fabulexa-forge"

#: The export rows, gated by run_gates.sh.
EXPORT_ROWS: Final[tuple[str, ...]] = (
    "dimensional",
    "source",
    "base",
    "corrupted-source",
)
#: The rows a world's committed config file decides, in matrix order.
MODE_ROWS: Final[tuple[str, ...]] = ("dimensional", "source", "base", "stream")
#: The `init --mode` proposing each mode row without a curated config; base
#: has no proposal and takes a bare config.
INIT_MODES: Final[dict[str, str]] = {
    "dimensional": "dimensional",
    "source": "source",
    "stream": "streaming",
}
BARE_BASE_CONFIG: Final[str] = "mode: base\n"
#: The rows an anchorless emit runs with the matrix's anchor.
ANCHORED_ROWS: Final[frozenset[str]] = frozenset(
    {"source", "stream", "corrupted-source"}
)
#: The committed configs that make a directory a world.
WORLD_CONFIGS: Final[tuple[str, ...]] = (
    "dimensional.yaml",
    "source.yaml",
    "base.yaml",
    "stream.yaml",
    "corrupt.yaml",
)
#: run_gates.sh's cells for one dataset, in print order.
GATE_NAMES: Final[tuple[str, ...]] = ("scd2", "refs", "trace", "zero", "determinism")
#: The gates recorded but not counted on `corrupted-source`.
INFO_GATES_ON_CORRUPTED: Final[frozenset[str]] = frozenset({"scd2", "refs"})
#: The config kinds the runner writes (copied into the report).
WRITTEN_KINDS: Final[frozenset[str]] = frozenset({"init", "bare", "generated"})

#: The self-invocation's report line, the last line of a measured log.
_MEASURE_LINE: Final[re.Pattern[str]] = re.compile(
    r"^merge-gate-measure: exit=(-?\d+) peak_kib=(\d+) thp=(\S+)$", re.MULTILINE
)
_THP_FILE: Final[Path] = Path("/sys/kernel/mm/transparent_hugepage/enabled")
_KIB_PER_GIB: Final[int] = 1024 * 1024
_COVERAGE_LINE: Final[re.Pattern[str]] = re.compile(r"^# coverage: (\S+)$", re.M)
_SKIPPED: Final[str] = "skipped"
#: The matrix's columns, in `matrix.md` and `matrix.tsv` order.
MATRIX_COLUMNS: Final[tuple[str, ...]] = (
    "world",
    "row",
    "config kind",
    "config",
    "exit",
    "peak GiB",
    "gates peak GiB",
    "THP",
    "gates",
    "label",
    "profile",
    "args",
    "notes",
    "clean",
)


@dataclass(frozen=True)
class MatrixRow:
    """One row of the matrix: a world, a row name and the config it runs."""

    world: str
    row: str  # validate | dimensional | source | base | stream | corrupt
    # | corrupt-every-op | corrupted-source
    config_kind: str  # curated | init | bare | generated | none (validate)
    config: Path | None
    extra_args: tuple[str, ...]


@dataclass(frozen=True)
class RowResult:
    """One row's outcome: its run, its checks and their peaks."""

    row: MatrixRow
    exit_code: int
    peak_gib: float  # the run itself
    gates_peak_gib: float | None  # run_gates.sh, when it ran
    thp: str  # the bracketed THP setting at the run
    gates: dict[str, str]  # gate -> PASS | FAIL | UNGATED | ... | info:<cell>
    label: str | None  # PASS | FAIL | UNGATED, when the row is declared unlabeled
    profile: Path | None  # the committed profile page
    notes: tuple[str, ...]  # notices counted, defects declared, coverage


def worlds(examples_root: Path) -> list[str]:
    """Every directory under `examples_root` with a committed export, stream or
    corrupt config (`dimensional|source|base|stream|corrupt.yaml`) and a bundle, in
    name order. A directory with a config and no bundle is an error, not a skip.

    Raises:
        FileNotFoundError: A world has a config but no `bundle/base.json`.
    """
    found: list[str] = []
    for directory in sorted(p for p in examples_root.iterdir() if p.is_dir()):
        if not any((directory / name).is_file() for name in WORLD_CONFIGS):
            continue
        if not (directory / "bundle" / "base.json").is_file():
            raise FileNotFoundError(
                f"{directory} has a committed config but no bundle/base.json"
            )
        found.append(directory.name)
    return found


def world_dir(work: Path, world: str) -> Path:
    """The world's run directory under `work`."""
    return work / world


def world_link(work: Path, world: str) -> Path:
    """The link in the world's run directory to its examples directory (the
    bundle, `expected-empty.yaml`, `labels.yaml`)."""
    return world_dir(work, world) / "world"


def configs_dir(work: Path, world: str) -> Path:
    """Where the runner writes a world's `init`, bare and generated configs."""
    return world_dir(work, world) / "configs"


def logs_dir(work: Path, world: str) -> Path:
    """Where a world's logs go."""
    return world_dir(work, world) / "logs"


def row_output(work: Path, row: MatrixRow) -> Path:
    """The row's output: a dataset for an export row, a directory for a stream
    or corrupt row."""
    suffix = ".duckdb" if row.row in EXPORT_ROWS else ""
    return world_dir(work, row.world) / f"{row.row}{suffix}"


def _run_logged(command: Sequence[str | Path], log: Path) -> int:
    """Run `command` unmeasured, its output to `log`; its exit code."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8") as out:
        return subprocess.run(
            [str(part) for part in command],
            stdout=out,
            stderr=subprocess.STDOUT,
            check=False,
        ).returncode


def has_runtime_anchor(bundle: Path) -> bool:
    """Whether the emit's sidecar declares a `runtime` block."""
    with open_emit(bundle) as emit:
        return emit.sidecar.runtime() is not None


def _mode_row(
    world: str, row: str, curated: Path, bundle: Path, work: Path
) -> MatrixRow:
    """A mode row: the curated config when present, else the `init` proposal
    (written into `work`; its log under the world's logs), else a bare base
    config."""
    if curated.is_file():
        return MatrixRow(world, row, "curated", curated, ())
    config = configs_dir(work, world) / f"{row}.yaml"
    config.parent.mkdir(parents=True, exist_ok=True)
    if row not in INIT_MODES:
        config.write_text(BARE_BASE_CONFIG, encoding="utf-8")
        return MatrixRow(world, row, "bare", config, ())
    _run_logged(
        [FORGE_CLI, "init", "--mode", INIT_MODES[row], bundle, config],
        logs_dir(work, world) / f"plan-{row}.log",
    )
    return MatrixRow(world, row, "init", config, ())


def plan_rows(examples_root: Path, world: str, work: Path) -> list[MatrixRow]:
    """The world's rows: `validate`; for dimensional, source, base and
    stream the curated config if present, else the unedited `init` proposal
    (dimensional, source, streaming, written into `work`) or a bare base config; the
    curated `corrupt.yaml` if present; `corrupt-every-op` (`every_operation.py`'s
    config); `corrupted-source` (the world's source row's config on the every-op
    output). Source and stream rows on an anchorless emit carry
    `--base-date ANCHORLESS_BASE_DATE`."""
    source_dir = examples_root / world
    link = world_link(work, world)
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(source_dir.resolve(), target_is_directory=True)
    bundle = link / "bundle"

    modes = {
        row: _mode_row(world, row, source_dir / f"{row}.yaml", bundle, work)
        for row in MODE_ROWS
    }
    every_op = configs_dir(work, world) / "corrupt-every-op.yaml"
    _run_logged(
        [sys.executable, EVERY_OPERATION, bundle, every_op],
        logs_dir(work, world) / "plan-corrupt-every-op.log",
    )
    source = modes["source"]
    rows = [
        MatrixRow(world, "validate", "none", None, ()),
        *modes.values(),
        *(
            [MatrixRow(world, "corrupt", "curated", source_dir / "corrupt.yaml", ())]
            if (source_dir / "corrupt.yaml").is_file()
            else []
        ),
        MatrixRow(world, "corrupt-every-op", "generated", every_op, ()),
        MatrixRow(world, "corrupted-source", source.config_kind, source.config, ()),
    ]
    if has_runtime_anchor(bundle):
        return rows
    return [
        replace(r, extra_args=ANCHOR_ARGS) if r.row in ANCHORED_ROWS else r
        for r in rows
    ]


def read_thp() -> str:
    """The bracketed transparent-hugepage setting, `unavailable` off Linux."""
    try:
        text = _THP_FILE.read_text(encoding="utf-8")
    except OSError:
        return "unavailable"
    match = re.search(r"\[(\w+)\]", text)
    return match.group(1) if match else "unavailable"


def measure_child(command: Sequence[str]) -> int:
    """The `--measure` self-invocation: run `command` as this process's child,
    wait, and print the report line (its exit, the largest waited descendant's
    resident peak, the THP setting) to stderr. Returns the command's exit."""
    exit_code = subprocess.run(list(command), check=False).returncode
    peak_kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    sys.stdout.flush()
    print(
        f"merge-gate-measure: exit={exit_code} peak_kib={peak_kib} thp={read_thp()}",
        file=sys.stderr,
    )
    return exit_code


def measure(
    command: Sequence[str], wrap: Sequence[str], log: Path
) -> tuple[int, float, str]:
    """Run `wrap + [python, this file, --measure, --, *command]`: the self-invocation
    runs the command as its child, waits, and reports the largest waited
    descendant's resident peak (`getrusage(RUSAGE_CHILDREN).ru_maxrss`), the figure
    `/usr/bin/time -v` reports. THP is read from
    `/sys/kernel/mm/transparent_hugepage/enabled` at the run. Output goes to `log`.

    Returns:
        (the command's exit code, peak GiB, THP setting).
    """
    exit_code = _run_logged(
        [*wrap, sys.executable, str(Path(__file__).resolve()), "--measure", "--"]
        + list(command),
        log,
    )
    reports = _MEASURE_LINE.findall(log.read_text(encoding="utf-8"))
    if not reports:
        # The wrap never ran the self-invocation: no peak was measured.
        return exit_code, math.nan, "unmeasured"
    measured_exit, peak_kib, thp = reports[-1]
    return int(measured_exit), int(peak_kib) / _KIB_PER_GIB, thp


def gate_cells(log_text: str, label: str) -> dict[str, str]:
    """run_gates.sh's cells for `label` (scd2, refs, trace, zero, determinism);
    every gate `UNREPORTED` when the log does not carry all five."""
    cells = [
        cell
        for line in log_text.splitlines()
        if line.split()[:1] == [label]
        for cell in line.split()[1:]
    ]
    if len(cells) != len(GATE_NAMES):
        return dict.fromkeys(GATE_NAMES, "UNREPORTED")
    return dict(zip(GATE_NAMES, cells, strict=True))


def exit_cell(exit_code: int) -> str:
    """A check's exit as a cell: 0 PASS, 3 UNGATED (the QA tools' could-not-read
    code), anything else FAIL."""
    return {0: "PASS", 3: "UNGATED"}.get(exit_code, "FAIL")


def unlabeled_rows(labels: Path) -> list[str]:
    """The config file names a world's `labels.yaml` declares under `unlabeled:`;
    empty when the world has no labels file or the key is absent."""
    if not labels.is_file():
        return []
    doc = yaml.safe_load(labels.read_text(encoding="utf-8"))
    return [str(name) for name in doc.get("unlabeled", [])]


def count_notices(log: Path) -> int:
    """The `notice:` lines a run printed."""
    return sum(
        1
        for line in log.read_text(encoding="utf-8").splitlines()
        if line.startswith("notice:")
    )


def declared_defects(out_dir: Path) -> int:
    """How many defects a corrupt run's `defects.json` names."""
    manifest = json.loads((out_dir / "defects.json").read_text(encoding="utf-8"))
    return len(manifest["defects"])


def config_coverage(config: Path) -> str:
    """The coverage an every-operation config's header states."""
    match = _COVERAGE_LINE.search(config.read_text(encoding="utf-8"))
    return match.group(1) if match else "unstated"


@dataclass(frozen=True)
class _Checks:
    """The checks of one row after its run."""

    gates: dict[str, str]
    gates_peak_gib: float | None
    label: str | None
    profile: Path | None
    notes: tuple[str, ...]


def _gate_export(
    row: MatrixRow, work: Path, bundle: Path, wrap: Sequence[str]
) -> tuple[dict[str, str], float]:
    """run_gates.sh on an export row's dataset, under the row's anchor
    arguments (its determinism gate re-exports with them): its cells (the
    corrupted bundle's scd2 and refs as `info:`) and peak."""
    assert row.config is not None
    label = f"{row.world}/{row.row}"
    allowlist = world_link(work, row.world) / "expected-empty.yaml"
    log = logs_dir(work, row.world) / f"{row.row}-gates.log"
    _, peak, _ = measure(
        [
            "bash",
            str(QA_TOOLS / "run_gates.sh"),
            "--dataset",
            str(row_output(work, row)),
            "--config",
            str(row.config),
            "--bundle",
            str(bundle),
            "--label",
            label,
            *(["--expected-empty", str(allowlist)] if allowlist.is_file() else []),
            *row.extra_args,
        ],
        wrap,
        log,
    )
    cells = gate_cells(log.read_text(encoding="utf-8"), label)
    if row.row == "corrupted-source":
        cells = {
            gate: f"info:{cell}" if gate in INFO_GATES_ON_CORRUPTED else cell
            for gate, cell in cells.items()
        }
    return cells, peak


def _profile(
    row: MatrixRow, work: Path, report: Path, wrap: Sequence[str]
) -> tuple[str, Path | None]:
    """profile.py on an export or stream row's output: its cell and page."""
    page = report / "profiles" / row.world / f"{row.row}.md"
    target = "--dataset" if row.row in EXPORT_ROWS else "--stream-dir"
    exit_code, _, _ = measure(
        [
            sys.executable,
            str(QA_TOOLS / "profile.py"),
            target,
            str(row_output(work, row)),
            "--title",
            f"{row.world} / {row.row}",
            "--out",
            str(page),
        ],
        wrap,
        logs_dir(work, row.world) / f"{row.row}-profile.log",
    )
    return exit_cell(exit_code), page if exit_code == 0 else None


def _label_check(row: MatrixRow, work: Path, wrap: Sequence[str]) -> str:
    """label_free.py on a declared-unlabeled row's output: its cell."""
    target = "--dataset" if row.row in EXPORT_ROWS else "--stream-dir"
    exit_code, _, _ = measure(
        [
            sys.executable,
            str(QA_TOOLS / "label_free.py"),
            "--labels",
            str(world_link(work, row.world) / "labels.yaml"),
            target,
            str(row_output(work, row)),
        ],
        wrap,
        logs_dir(work, row.world) / f"{row.row}-label.log",
    )
    return exit_cell(exit_code)


def _is_unlabeled(row: MatrixRow, work: Path) -> bool:
    """Whether the world's `labels.yaml` names the row's config under
    `unlabeled:` (as `<row>.yaml`)."""
    labels = world_link(work, row.world) / "labels.yaml"
    return f"{row.row}.yaml" in unlabeled_rows(labels)


def _row_checks(
    row: MatrixRow, work: Path, report: Path, wrap: Sequence[str], bundle: Path
) -> _Checks:
    """The checks of a row whose run exited 0."""
    gates: dict[str, str] = {}
    gates_peak: float | None = None
    profile: Path | None = None
    notes: list[str] = []
    if row.row in EXPORT_ROWS:
        gates, gates_peak = _gate_export(row, work, bundle, wrap)
    if row.row in EXPORT_ROWS or row.row == "stream":
        gates["profile"], profile = _profile(row, work, report, wrap)
    if row.row in ("corrupt", "corrupt-every-op"):
        notes.append(f"defects declared: {declared_defects(row_output(work, row))}")
    if row.row == "corrupt-every-op":
        assert row.config is not None
        notes.append(f"coverage: {config_coverage(row.config)}")
    label = _label_check(row, work, wrap) if _is_unlabeled(row, work) else None
    return _Checks(gates, gates_peak, label, profile, tuple(notes))


def _skipped_checks(row: MatrixRow, work: Path) -> _Checks:
    """The checks of a row whose run failed: every cell `skipped`."""
    gates: dict[str, str] = {}
    if row.row in EXPORT_ROWS:
        gates = dict.fromkeys(GATE_NAMES, _SKIPPED)
    if row.row in EXPORT_ROWS or row.row == "stream":
        gates["profile"] = _SKIPPED
    label = _SKIPPED if _is_unlabeled(row, work) else None
    return _Checks(gates, None, label, None, ())


def run_command(row: MatrixRow, work: Path) -> tuple[list[str], Path]:
    """The forge CLI argv of the row's run, and the emit it reads."""
    bundle = world_link(work, row.world) / "bundle"
    out = row_output(work, row)
    if row.row == "corrupted-source":
        bundle = world_dir(work, row.world) / "corrupt-every-op"
    cli = str(FORGE_CLI)
    if row.row == "validate":
        return [cli, "validate", str(bundle)], bundle
    assert row.config is not None
    if row.row == "stream":
        out.mkdir(parents=True, exist_ok=True)
        command = [cli, "stream", str(bundle), str(row.config), "--fmt", "jsonl"]
        command += ["--sink", "file", "--fast", "--out", str(out)]
    elif row.row in EXPORT_ROWS:
        command = [cli, "export", str(bundle), str(row.config), str(out)]
        command += ["--fmt", "duckdb"]
    else:
        command = [cli, "corrupt", str(bundle), "--config", str(row.config)]
        command += ["--out", str(out)]
    return [*command, *row.extra_args], bundle


def run_row(
    row: MatrixRow,
    work: Path,
    report: Path,
    wrap: Sequence[str],
    peak_bound_gib: float,
) -> RowResult:
    """Run one row and its checks, each through `measure`:
    - an export row: the export, then `run_gates.sh --dataset` with the world's
      `expected-empty.yaml`, then `profile.py`; on `corrupted-source` the scd2 and refs
      cells are recorded as `info:<cell>` and the trace check reads the
      corrupted bundle;
    - a stream row: `stream --fmt jsonl --sink file --fast`, then `profile.py`;
    - a corrupt row: `corrupt`, recording the declared defect count; on
      `corrupt-every-op` also the coverage;
    - `validate`: the exit only.
    A row named in the world's `labels.yaml` `unlabeled:` list also runs
    `label_free.py` on its output. A row whose run fails skips its checks (cells
    `skipped`)."""
    command, bundle = run_command(row, work)
    log = logs_dir(work, row.world) / f"{row.row}.log"
    exit_code, peak, thp = measure(command, wrap, log)
    if exit_code == 0:
        checks = _row_checks(row, work, report, wrap, bundle)
    else:
        checks = _skipped_checks(row, work)
    notes = (f"notices: {count_notices(log)}", *checks.notes)
    if row.config is not None and not row.config.is_file():
        notes += (f"no config written; see logs/plan-{row.row}.log",)
    result = RowResult(
        row=row,
        exit_code=exit_code,
        peak_gib=peak,
        gates_peak_gib=checks.gates_peak_gib,
        thp=thp,
        gates=checks.gates,
        label=checks.label,
        profile=checks.profile,
        notes=notes,
    )
    print(
        f"{row.world}/{row.row}: exit {exit_code}, peak {peak:.3f} GiB,"
        f" {'clean' if clean(result, peak_bound_gib) else 'NOT CLEAN'}",
        flush=True,
    )
    return result


def causes(result: RowResult, peak_bound_gib: float) -> list[str]:
    """Why a row is not clean, one line each; empty when it is clean. An
    unmeasured (NaN) peak is never under the bound."""
    found: list[str] = []
    if result.exit_code != 0:
        found.append(f"exit {result.exit_code} (logs/{result.row.row}.log)")
    peaks = [("run", result.peak_gib), ("gates", result.gates_peak_gib)]
    for name, peak in peaks:
        if peak is not None and not peak < peak_bound_gib:
            found.append(f"{name} peak {peak:.3f} GiB not under {peak_bound_gib} GiB")
    # A `skipped` cell follows a failed run, already named by its exit.
    for gate, cell in result.gates.items():
        if not cell.startswith("info:") and cell not in ("PASS", _SKIPPED):
            found.append(f"gate {gate} {cell}")
    if result.label not in (None, "PASS", _SKIPPED):
        found.append(f"label {result.label}")
    return found


def clean(result: RowResult, peak_bound_gib: float) -> bool:
    """Exit 0, every peak under the bound, every counted gate PASS (an `info:` cell
    is not counted), and the label check PASS where one ran."""
    return not causes(result, peak_bound_gib)


def _peak_cell(peak: float | None) -> str:
    """A peak in GiB to three decimals; `-` when the check did not run."""
    return "-" if peak is None else f"{peak:.3f}"


def _config_cell(result: RowResult) -> str:
    """Where the row's config is committed: the examples config for a curated
    one, `configs/<world>/<file>` for one the runner wrote."""
    config = result.row.config
    if config is None:
        return "-"
    if result.row.config_kind in WRITTEN_KINDS:
        return f"configs/{result.row.world}/{config.name}"
    return f"{result.row.world}/{config.name}"


def _cells(result: RowResult, report: Path) -> dict[str, str]:
    """One result as the matrix's cells, keyed by MATRIX_COLUMNS in order."""
    return {
        "world": result.row.world,
        "row": result.row.row,
        "config kind": result.row.config_kind,
        "config": _config_cell(result),
        "exit": str(result.exit_code),
        "peak GiB": _peak_cell(result.peak_gib),
        "gates peak GiB": _peak_cell(result.gates_peak_gib),
        "THP": result.thp,
        "gates": " ".join(f"{g}={c}" for g, c in result.gates.items()) or "-",
        "label": result.label or "-",
        "profile": "-"
        if result.profile is None
        else str(result.profile.relative_to(report)),
        "args": " ".join(result.row.extra_args) or "-",
        "notes": "; ".join(result.notes) or "-",
        "clean": "yes" if clean(result, PEAK_BOUND_GIB) else "no",
    }


def render_matrix(results: Sequence[RowResult], report: Path) -> str:
    """`matrix.md`: the table, then the not-clean rows with their causes."""
    rows = [_cells(result, report) for result in results]
    lines = [
        "# Merge-gate matrix",
        "",
        f"Peak bound {PEAK_BOUND_GIB} GiB. An anchorless emit's source and stream"
        f" rows run with `{' '.join(ANCHOR_ARGS)}`. On `corrupted-source` the scd2 and"
        " refs cells are `info:` (recorded, not counted).",
        "",
        "| " + " | ".join(MATRIX_COLUMNS) + " |",
        "|" + "---|" * len(MATRIX_COLUMNS),
        *("| " + " | ".join(row.values()) + " |" for row in rows),
        "",
        "## Not clean",
        "",
    ]
    not_clean = [
        f"- {r.row.world}/{r.row.row}: " + "; ".join(causes(r, PEAK_BOUND_GIB))
        for r in results
        if not clean(r, PEAK_BOUND_GIB)
    ]
    lines.extend(not_clean or ["none"])
    return "\n".join(lines) + "\n"


def write_report(results: Sequence[RowResult], report: Path) -> None:
    """`report/matrix.md`: the table (world, row, config kind, exit, peak GiB, gates
    peak GiB, THP, gates, label, notes), then the not-clean rows with causes;
    `report/matrix.tsv` the same rows machine-readable; profiles under
    `report/profiles/`, generated and `init` configs under `report/configs/<world>/`."""
    report.mkdir(parents=True, exist_ok=True)
    (report / "matrix.md").write_text(render_matrix(results, report), "utf-8")
    rows = [_cells(result, report) for result in results]
    with (report / "matrix.tsv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow([column.replace(" ", "_") for column in MATRIX_COLUMNS])
        writer.writerows(row.values() for row in rows)
    for result in results:
        config = result.row.config
        if result.row.config_kind in WRITTEN_KINDS and config is not None:
            if config.is_file():
                target = report / "configs" / result.row.world / config.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(config, target)


def selected(row: MatrixRow, only: Sequence[str]) -> bool:
    """Whether `--only` selects the row (every row when none is given). Selecting
    `corrupted-source` selects its input, `corrupt-every-op`."""
    if not only:
        return True
    names = {row.world, f"{row.world}/{row.row}"}
    if row.row == "corrupt-every-op":
        names.add(f"{row.world}/corrupted-source")
    return bool(names.intersection(only))


def _parser() -> argparse.ArgumentParser:
    """The runner's argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--wrap", default="", help="split with shlex")
    parser.add_argument("--examples", type=Path, default=EXAMPLES_ROOT)
    parser.add_argument("--only", action="append", default=[])
    return parser


def run_matrix(
    examples_root: Path,
    work: Path,
    report: Path,
    wrap: Sequence[str],
    only: Sequence[str],
) -> list[RowResult]:
    """Plan and run every selected row of every world, in order."""
    results: list[RowResult] = []
    for world in worlds(examples_root):
        if only and not any(name.split("/")[0] == world for name in only):
            continue
        for row in plan_rows(examples_root, world, work):
            if selected(row, only):
                results.append(run_row(row, work, report, wrap, PEAK_BOUND_GIB))
    return results


def main(argv: Sequence[str]) -> int:
    """`merge_gate.py --work DIR --report DIR [--wrap CMD] [--only WORLD[/ROW]]...`
    or `merge_gate.py --measure -- CMD...` (the self-invocation). `--wrap` is split
    with `shlex`. `--work` must not exist (outputs are large and never committed).
    Exit: the number of rows that are not clean (0 = the matrix is clean);
    2 on a usage error."""
    if list(argv[:2]) == ["--measure", "--"] and len(argv) > 2:
        return measure_child(argv[2:])
    parser = _parser()
    args = parser.parse_args(argv)  # exits 2 on a usage error
    if args.work.exists():
        parser.error(f"--work {args.work} must not exist")
    known = worlds(args.examples)
    unknown = [name for name in args.only if name.split("/")[0] not in known]
    if unknown:
        parser.error(f"--only names no world: {unknown}")
    results = run_matrix(
        args.examples,
        args.work.resolve(),
        args.report.resolve(),
        shlex.split(args.wrap),
        args.only,
    )
    write_report(results, args.report.resolve())
    print((args.report / "matrix.md").read_text(encoding="utf-8"))
    return sum(1 for result in results if not clean(result, PEAK_BOUND_GIB))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
