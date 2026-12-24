#!/usr/bin/env python3
"""The merge-gate matrix: every named world through every mode and the corrupters.

A world is a directory of the examples root holding a committed export, stream
or corrupt config and a bundle. Its rows follow one rule (the tree is the
matrix, so the two cannot drift): `validate` of the input emit; for
dimensional, source, base and stream the curated config if present, else the
unedited `init` proposal (a bare titled `mode: base` config for base); the curated
`corrupt.yaml` if present; `corrupt-every-op` (`tools/every_operation.py`'s
config); and `corrupted-source` (the world's source config on the every-op
output).

Each run and each check goes through `measure`: the optional `--wrap` command
(the exclusive gate in the real run), then this file's own `--measure`
self-invocation, which runs the command as its child in a process group of its
own and reports its exit, resident peak, wall seconds and the host's THP
setting. A step still running at `--step-timeout` seconds has its whole
process group killed inside the wrap, so the gate slot is released; its exit
cell is `timeout` and its row is not clean. Exports are gated by `tools/qa/run_gates.sh`
and profiled by `tools/qa/profile.py`; streams are profiled; a row its world's
`labels.yaml` names under `unlabeled:` is label-checked: its data cells, and,
on an export row when the world declares `prose_tokens:`, the companion README
and manifest the export wrote beside its dataset (one cell covers both). A
curated dimensional, source or base row runs `tools/qa/readme_sql.py` (its
`readme` cell) on the README the export wrote and on the world's README.md and
README-*.md overlays: every SQL block naming the row's config, or naming none,
runs on the row's dataset, every prose `table.column` token names a real column
(the written README's on the row's dataset, a page's on any of the world's curated
exports, since two may share a table name), and every printed `Result:` table
states its query's result. A world with a query file
(`docs/qa/page-numbers/<world>.sql`) has a last row, `page-numbers`:
`tools/qa/page_numbers.py` runs it over the outputs of the world's dimensional,
source, base, stream and curated corrupt rows, so that every figure in its pages'
sentences is what its query says. In a world with a page holding the line `Result on
the corrupted extract:`, the curated `corrupt` row has a `readme` cell too: its
corrupted emit is exported through each curated dimensional, source and base
config, and the results printed for the corrupted extract are compared on those
exports. The scd2 and refs gates check only what is declared: a dimensional
config's `scd: type2` tables; its `fk:` columns, and every reference the
export's companion manifest states, in any mode. A gate with nothing declared
reads `PASS(none-declared)` (run_gates.sh's own cell): it passed with nothing
to check. On `corrupted-source` the scd2 and refs cells are recorded
`info:<cell>`, not counted: a declared dangling reference or shifted tick is
the defect showing, not the exporter breaking. A `corrupt-every-op` row notes
its coverage as the operations that injected at least one defect (by its
`defects.json`) of all operations, beside the operations the generator
targeted, and names each targeted operation that injected nothing; an operation
injecting nothing leaves the row clean (a data fact the generator, which reads
only the sidecar, cannot see).

Repo-side only, run through this repo's venv (it imports forge's reader, to
read whether an emit has a runtime anchor):

    uv run python tools/merge_gate.py --work DIR --report DIR [--wrap CMD]
        [--examples DIR] [--page-numbers DIR] [--step-timeout SECONDS]
        [--only WORLD[/ROW]]...

The report is `matrix.md` (the table, then the not-clean rows with their
causes) and `matrix.tsv` (the same rows, with the causes as a column). With
`--only`, an existing `matrix.tsv` in the report is merged into: the re-run
rows replace their own (by world and row), every other row is kept as it was,
and both files are re-rendered from the merged rows.

Exit: the number of rows of the written report that are not clean (0 = the
matrix is clean); 2 on a usage error.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import math
import os
import re
import resource
import shlex
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final

import yaml

from fabulexa_forge._thp import THP_ENABLED, selected_thp_mode
from fabulexa_forge.exporters.companion.artifacts import companion_artifact_paths
from fabulexa_forge.reader import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

#: The owner's rule: every published export peaks under 4 GiB.
PEAK_BOUND_GIB: Final[float] = 4.0

#: The default bound, in seconds, on any one measured step: control's
#: 30-minute bound. Each step holds the exclusive gate, whose slots composite's
#: sessions share, so a hung step must release it within half an hour; the
#: longest step of the first real run (recorded in the report's seconds
#: columns) is far under it.
STEP_TIMEOUT_S: Final[float] = 1800.0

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
#: One query file per world whose pages' figures are checked.
PAGE_NUMBERS: Final[Path] = REPO_ROOT / "docs" / "qa" / "page-numbers"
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
BARE_BASE_CONFIG: Final[str] = "title: Every record\nmode: base\n"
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
#: The gates that check only what is declared (the config's `scd: type2` tables;
#: its `fk:` columns and the companion manifest's references); also the gates
#: recorded but not counted on `corrupted-source`.
DECLARED_ONLY_GATES: Final[frozenset[str]] = frozenset({"scd2", "refs"})
#: run_gates.sh's cell for a declared-only gate with nothing declared to
#: check (gate exit 4). No space, so the gates column still splits on
#: whitespace.
NOTHING_DECLARED: Final[str] = "PASS(none-declared)"
#: The rows whose curated config has a README check.
README_ROWS: Final[frozenset[str]] = frozenset({"dimensional", "source", "base"})
#: The line of a world's page that gives its `corrupt` row a README check:
#: `readme_sql.py`'s caption of a result printed for the corrupted extract.
CORRUPTED_RESULT_CAPTION: Final[str] = "Result on the corrupted extract:"
#: The config kinds the runner writes (copied into the report).
WRITTEN_KINDS: Final[frozenset[str]] = frozenset({"init", "bare", "generated"})

#: The exit cell of a step killed at the step bound.
TIMED_OUT: Final[str] = "timeout"
#: The self-invocation's report line, the last line of a measured log.
_MEASURE_LINE: Final[re.Pattern[str]] = re.compile(
    r"^merge-gate-measure: exit=(-?\d+|timeout) peak_kib=(\d+) seconds=(\S+)"
    r" thp=(\S+)$",
    re.MULTILINE,
)
#: The self-invocation's own exit when its step expired (coreutils `timeout`'s).
_TIMED_OUT_EXIT: Final[int] = 124
#: The signals the self-invocation holds blocked while it starts its step and
#: while it kills the step's group (the wrap's cancel and a repeated Ctrl-C).
_HELD_SIGNALS: Final = frozenset({signal.SIGTERM, signal.SIGHUP, signal.SIGINT})
_KIB_PER_GIB: Final[int] = 1024 * 1024
#: The every-operation config's header line: targeted/operations.
_COVERAGE_LINE: Final[re.Pattern[str]] = re.compile(
    r"^# coverage: (\d+)/(\d+)$", re.MULTILINE
)
_SKIPPED: Final[str] = "skipped"
#: The counted gate cells that leave a row clean (`skipped` follows a failed
#: run, already a cause by its exit).
_PASSING_CELLS: Final[frozenset[str]] = frozenset({"PASS", NOTHING_DECLARED, _SKIPPED})
#: The matrix's columns, in `matrix.md` and `matrix.tsv` order.
MATRIX_COLUMNS: Final[tuple[str, ...]] = (
    "world",
    "row",
    "config kind",
    "config",
    "exit",
    "peak GiB",
    "gates peak GiB",
    "seconds",
    "gates seconds",
    "THP",
    "gates",
    "label",
    "profile",
    "args",
    "notes",
    "clean",
)
#: `matrix.tsv`'s columns: the matrix's, then the not-clean causes (kept so a
#: `--only` re-run can re-render the not-clean list of the rows it keeps).
TSV_COLUMNS: Final[tuple[str, ...]] = (*MATRIX_COLUMNS, "causes")
#: A world's rows in matrix order.
ROW_ORDER: Final[tuple[str, ...]] = (
    "validate",
    *MODE_ROWS,
    "corrupt",
    "corrupt-every-op",
    "corrupted-source",
    "page-numbers",
)


@dataclass(frozen=True)
class MatrixRow:
    """One row of the matrix: a world, a row name and the config it runs."""

    world: str
    row: str  # validate | dimensional | source | base | stream | corrupt
    # | corrupt-every-op | corrupted-source | page-numbers
    config_kind: str  # curated | init | bare | generated | queries | none (validate)
    config: Path | None
    extra_args: tuple[str, ...]


@dataclass(frozen=True)
class RowResult:
    """One row's outcome: its run, its checks and their peaks."""

    row: MatrixRow
    exit_code: int | None  # None: the run was killed at the step bound
    peak_gib: float  # the run itself
    gates_peak_gib: float | None  # run_gates.sh, when it ran
    seconds: float  # the run's wall seconds
    gates_seconds: float | None  # run_gates.sh's, when it ran
    step_timeout_s: float  # the bound every measured step of the row ran under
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


def anchor_args(row: str, anchored: bool) -> tuple[str, ...]:
    """The anchor arguments a row of this name runs with, given whether its emit
    has a runtime anchor: ANCHOR_ARGS for an anchorless emit's anchored rows."""
    return () if anchored or row not in ANCHORED_ROWS else ANCHOR_ARGS


def plan_rows(
    examples_root: Path, world: str, work: Path, page_numbers: Path = PAGE_NUMBERS
) -> list[MatrixRow]:
    """The world's rows: `validate`; for dimensional, source, base and
    stream the curated config if present, else the unedited `init` proposal
    (dimensional, source, streaming, written into `work`) or a bare base config; the
    curated `corrupt.yaml` if present; `corrupt-every-op` (`every_operation.py`'s
    config); `corrupted-source` (the world's source row's config on the every-op
    output); `page-numbers` when `page_numbers` holds the world's query file.
    Source and stream rows on an anchorless emit carry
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
    queries = page_numbers / f"{world}.sql"
    if queries.is_file():
        rows.append(MatrixRow(world, "page-numbers", "queries", queries, ()))
    anchored = has_runtime_anchor(bundle)
    return [replace(r, extra_args=anchor_args(r.row, anchored)) for r in rows]


def measure_child(command: Sequence[str], step_timeout_s: float) -> int:
    """The `--measure` self-invocation: run `command` as this process's child in
    a process group of its own, wait up to `step_timeout_s`, and print the report
    line (its exit or `timeout`, the largest waited descendant's resident peak,
    the wall seconds, the THP setting) to stderr. The child's whole group is
    killed when the step ends: at the bound, when it exits on its own (any
    grandchild left in the group), and when this process is interrupted or sent
    SIGTERM or SIGHUP (the wrap's own timeout or cancel), so no grandchild that
    stays in the group outlives the step. SIGTERM, SIGHUP and SIGINT are held
    blocked while the child is started and while its group is killed, so none
    can strand the child unkilled or abort the kill; one arriving then is taken
    once the child is running under the cleanup, or once the kill is done. The
    child starts with them unblocked. Returns the command's exit, or 124 when it
    expired."""

    def _exit_on_signal(signum: int, _frame: object) -> None:
        raise SystemExit(128 + signum)

    def _unblock() -> None:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, _HELD_SIGNALS)

    signal.signal(signal.SIGTERM, _exit_on_signal)
    signal.signal(signal.SIGHUP, _exit_on_signal)
    signal.pthread_sigmask(signal.SIG_BLOCK, _HELD_SIGNALS)
    start = time.monotonic()
    child = subprocess.Popen(list(command), start_new_session=True, preexec_fn=_unblock)
    try:
        _unblock()
        exit_text = str(child.wait(timeout=step_timeout_s))
    except subprocess.TimeoutExpired:
        exit_text = TIMED_OUT
    finally:
        signal.pthread_sigmask(signal.SIG_BLOCK, _HELD_SIGNALS)
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGKILL)
        child.wait()
    _unblock()
    seconds = time.monotonic() - start
    peak_kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    sys.stdout.flush()
    thp = selected_thp_mode(THP_ENABLED) or "unavailable"
    print(
        f"merge-gate-measure: exit={exit_text} peak_kib={peak_kib}"
        f" seconds={seconds:.3f} thp={thp}",
        file=sys.stderr,
    )
    return _TIMED_OUT_EXIT if exit_text == TIMED_OUT else int(exit_text)


def measure(
    command: Sequence[str], wrap: Sequence[str], log: Path, step_timeout_s: float
) -> tuple[int | None, float, float, str]:
    """Run `wrap + [python, this file, --measure, SECONDS, --, *command]`: the
    self-invocation runs the command as its child, waits up to `step_timeout_s`
    (killing the command's process group at the bound, inside the wrap), and
    reports the largest waited descendant's resident peak
    (`getrusage(RUSAGE_CHILDREN).ru_maxrss`), the figure `/usr/bin/time -v`
    reports, and the command's wall seconds (the wrap's wait for its slot not
    included). THP is read from `/sys/kernel/mm/transparent_hugepage/enabled` at
    the run. Output goes to `log`.

    Returns:
        (the command's exit code, None when it was killed at the bound; peak
        GiB; wall seconds; THP setting).
    """
    exit_code = _run_logged(
        [*wrap, sys.executable, str(Path(__file__).resolve()), "--measure"]
        + [str(step_timeout_s), "--", *command],
        log,
    )
    reports = _MEASURE_LINE.findall(log.read_text(encoding="utf-8"))
    if not reports:
        # The wrap never ran the self-invocation: nothing was measured.
        return exit_code, math.nan, math.nan, "unmeasured"
    measured_exit, peak_kib, seconds, thp = reports[-1]
    code = None if measured_exit == TIMED_OUT else int(measured_exit)
    return code, int(peak_kib) / _KIB_PER_GIB, float(seconds), thp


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


def exit_cell(exit_code: int | None) -> str:
    """A check's exit as a cell: 0 PASS, 3 UNGATED (the QA tools' could-not-read
    code), None (killed at the step bound) `timeout`, anything else FAIL."""
    if exit_code is None:
        return TIMED_OUT
    return {0: "PASS", 3: "UNGATED"}.get(exit_code, "FAIL")


def unlabeled_rows(labels: Path) -> list[str]:
    """The config file names a world's `labels.yaml` declares under `unlabeled:`;
    empty when the world has no labels file or the key is absent."""
    if not labels.is_file():
        return []
    doc = yaml.safe_load(labels.read_text(encoding="utf-8"))
    return [str(name) for name in doc.get("unlabeled", [])]


def declares_prose_tokens(labels: Path) -> bool:
    """Whether a world's `labels.yaml` declares `prose_tokens:`, the phrases
    `label_free.py` reads a README and manifest for."""
    doc = yaml.safe_load(labels.read_text(encoding="utf-8"))
    return "prose_tokens" in doc


def companion_paths(row: MatrixRow, work: Path) -> tuple[Path, Path]:
    """The README and manifest an export row's run writes beside its dataset
    (named by the companion writer), whether or not they exist."""
    assert row.config is not None
    mode = str(yaml.safe_load(row.config.read_text(encoding="utf-8"))["mode"])
    return companion_artifact_paths(row_output(work, row), mode, "duckdb")


def companion_args(row: MatrixRow, work: Path) -> list[str]:
    """`--readme` and `--manifest` for an export row: its companions, passed
    whether or not they exist, so a missing one makes `label_free.py` exit 3
    (the cell UNGATED) and unchecked prose never reads PASS; none for a stream
    row."""
    if row.row not in EXPORT_ROWS:
        return []
    readme, manifest = companion_paths(row, work)
    return ["--readme", str(readme), "--manifest", str(manifest)]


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


def every_op_coverage(config: Path, out_dir: Path) -> tuple[str, ...]:
    """An every-operation corrupt run's coverage notes: `coverage: <injected>/
    <operations> injected (<targeted> targeted)`, where an operation injected
    when a defect of the run's `defects.json` carries its config name as its
    `rule`, and the operations count is the config header's; then, when any
    targeted operation injected nothing, `no defects: <kind>, ...` in config
    order."""
    text = config.read_text(encoding="utf-8")
    header = _COVERAGE_LINE.search(text)
    assert header is not None, f"{config} states no coverage"
    operations = yaml.safe_load(text)["operations"]
    manifest = json.loads((out_dir / "defects.json").read_text(encoding="utf-8"))
    rules = {defect["rule"] for defect in manifest["defects"]}
    silent = [op["kind"] for op in operations if op["name"] not in rules]
    injected = len(operations) - len(silent)
    notes = (
        f"coverage: {injected}/{header.group(2)} injected ({len(operations)} targeted)",
    )
    return notes + ((f"no defects: {', '.join(silent)}",) if silent else ())


def export_cells(row: str, cells: Mapping[str, str]) -> dict[str, str]:
    """An export row's gate cells as recorded: run_gates.sh's cells, except
    that on `corrupted-source` the declared-only cells are `info:<cell>`."""
    recorded = dict(cells)
    if row == "corrupted-source":
        for gate in DECLARED_ONLY_GATES:
            recorded[gate] = f"info:{recorded[gate]}"
    return recorded


@dataclass(frozen=True)
class _Checks:
    """The checks of one row after its run."""

    gates: dict[str, str]
    gates_peak_gib: float | None
    gates_seconds: float | None
    label: str | None
    profile: Path | None
    notes: tuple[str, ...]


def _gate_export(
    row: MatrixRow, work: Path, bundle: Path, wrap: Sequence[str], timeout_s: float
) -> tuple[dict[str, str], float, float]:
    """run_gates.sh on an export row's dataset, under the row's anchor
    arguments (its determinism gate re-exports with them): its cells (the
    recorded by `export_cells`; every cell `timeout` when it was killed at the
    step bound), peak and wall seconds."""
    assert row.config is not None
    label = f"{row.world}/{row.row}"
    allowlist = world_link(work, row.world) / "expected-empty.yaml"
    log = logs_dir(work, row.world) / f"{row.row}-gates.log"
    exit_code, peak, seconds, _ = measure(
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
        timeout_s,
    )
    if exit_code is None:
        return dict.fromkeys(GATE_NAMES, TIMED_OUT), peak, seconds
    cells = gate_cells(log.read_text(encoding="utf-8"), label)
    return export_cells(row.row, cells), peak, seconds


def _profile(
    row: MatrixRow, work: Path, report: Path, wrap: Sequence[str], timeout_s: float
) -> tuple[str, Path | None]:
    """profile.py on an export or stream row's output: its cell and page."""
    page = report / "profiles" / row.world / f"{row.row}.md"
    target = "--dataset" if row.row in EXPORT_ROWS else "--stream-dir"
    exit_code, _, _, _ = measure(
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
        timeout_s,
    )
    return exit_cell(exit_code), page if exit_code == 0 else None


def _label_check(
    row: MatrixRow, work: Path, wrap: Sequence[str], timeout_s: float
) -> str:
    """label_free.py on a declared-unlabeled row's output: its cell. With
    `prose_tokens:` declared, an export row's companion README and manifest
    are read too (label_free.py refuses the companion flags without them)."""
    target = "--dataset" if row.row in EXPORT_ROWS else "--stream-dir"
    labels = world_link(work, row.world) / "labels.yaml"
    prose = companion_args(row, work) if declares_prose_tokens(labels) else []
    exit_code, _, _, _ = measure(
        [
            sys.executable,
            str(QA_TOOLS / "label_free.py"),
            "--labels",
            str(labels),
            target,
            str(row_output(work, row)),
            *prose,
        ],
        wrap,
        logs_dir(work, row.world) / f"{row.row}-label.log",
        timeout_s,
    )
    return exit_cell(exit_code)


def world_readmes(work: Path, world: str) -> list[Path]:
    """The world's README.md and README-*.md overlays, in name order."""
    return sorted(world_link(work, world).glob("README*.md"))


def _checks_readmes(row: MatrixRow) -> bool:
    """Whether the row's README check runs: a curated dimensional, source or
    base row."""
    return row.row in README_ROWS and row.config_kind == "curated"


def _checks_corrupted_readmes(row: MatrixRow, work: Path) -> bool:
    """Whether the row's corrupted emit is exported for a README check: the
    curated `corrupt` row of a world with a page that prints a result for the
    corrupted extract, its caption at any indent."""
    return row.row == "corrupt" and any(
        line.strip() == CORRUPTED_RESULT_CAPTION
        for page in world_readmes(work, row.world)
        for line in page.read_text(encoding="utf-8").splitlines()
    )


def _run_readme_sql(
    row: MatrixRow,
    check: str,
    datasets: Sequence[str],
    readmes: Sequence[Path],
    work: Path,
    wrap: Sequence[str],
    timeout_s: float,
) -> str:
    """readme_sql.py over `readmes` on `datasets` (its dataset arguments), logged
    as the row's `check`: its cell."""
    exit_code, _, _, _ = measure(
        [
            sys.executable,
            str(QA_TOOLS / "readme_sql.py"),
            *datasets,
            *(arg for readme in readmes for arg in ("--readme", str(readme))),
        ],
        wrap,
        logs_dir(work, row.world) / f"{row.row}-{check}.log",
        timeout_s,
    )
    return exit_cell(exit_code)


def _export_curated(
    row: MatrixRow,
    emit: Path,
    modes: Sequence[str],
    prefix: str,
    work: Path,
    wrap: Sequence[str],
    timeout_s: float,
) -> dict[str, Path] | str:
    """`emit` exported through each of the world's curated configs among `modes`,
    to `<prefix>-<mode>.duckdb`; one already finished in this work directory is
    not run again.

    Returns:
        Config file name -> dataset; or the cell of the first export that does not
        finish, FAIL or `timeout`.
    """
    link = world_link(work, row.world)
    anchored = has_runtime_anchor(link / "bundle")
    datasets: dict[str, Path] = {}
    for mode in modes:
        config = link / f"{mode}.yaml"
        if not config.is_file():
            continue
        dataset = world_dir(work, row.world) / f"{prefix}-{mode}.duckdb"
        if not dataset.exists():
            exit_code, _, _, _ = measure(
                [
                    *export_command(emit, config, dataset),
                    *anchor_args(mode, anchored),
                ],
                wrap,
                logs_dir(work, row.world) / f"{prefix}-{mode}.log",
                timeout_s,
            )
            if exit_code != 0:
                # What it left is no finished export: the next row runs it again.
                dataset.unlink(missing_ok=True)
                return TIMED_OUT if exit_code is None else "FAIL"
        datasets[config.name] = dataset
    return datasets


def _readme_check(
    row: MatrixRow, work: Path, wrap: Sequence[str], timeout_s: float
) -> str:
    """
    The README cell of a curated dimensional, source or base row.

    Runs readme_sql.py twice on the row's dataset, given as the export of the
    row's config file name: over the README the row's export wrote (log
    `<row>-readme.log`), then over the world's own pages (`<row>-pages.log`).
    Blocks naming another config are skipped (another row runs them). A page
    describes every export of its world, and two may share a table name with
    other columns, so its prose names are read on the world's other curated
    exports too.

    Returns:
        The first cell that is not PASS, else PASS; UNGATED when the export wrote
        no README, FAIL or `timeout` when another curated export does not finish.
    """
    assert row.config is not None
    generated, _ = companion_paths(row, work)
    own = ["--export", f"{row.config.name}={row_output(work, row)}"]
    cell = _run_readme_sql(row, "readme", own, [generated], work, wrap, timeout_s)
    pages = world_readmes(work, row.world)
    if cell != "PASS" or not pages:
        return cell
    others = [mode for mode in MODE_ROWS if mode in README_ROWS and mode != row.row]
    emit = world_link(work, row.world) / "bundle"
    named = _export_curated(row, emit, others, "names", work, wrap, timeout_s)
    if isinstance(named, str):
        return named
    names = [arg for dataset in named.values() for arg in ("--names", str(dataset))]
    return _run_readme_sql(row, "pages", [*own, *names], pages, work, wrap, timeout_s)


def _corrupted_readme_check(
    row: MatrixRow, work: Path, wrap: Sequence[str], timeout_s: float
) -> str:
    """
    The README cell of a curated `corrupt` row.

    Exports the row's corrupted emit through each curated dimensional, source and
    base config of the world, then runs readme_sql.py on the world's README files
    with one `--corrupted CONFIG=DATASET` per export, each step through `measure`.

    Returns:
        The check's cell; FAIL or `timeout` when an export does not finish.
    """
    modes = [mode for mode in MODE_ROWS if mode in README_ROWS]
    emit = row_output(work, row)
    exported = _export_curated(row, emit, modes, "corrupt", work, wrap, timeout_s)
    if isinstance(exported, str):
        return exported
    datasets = [
        arg
        for config, dataset in exported.items()
        for arg in ("--corrupted", f"{config}={dataset}")
    ]
    readmes = world_readmes(work, row.world)
    return _run_readme_sql(row, "readme", datasets, readmes, work, wrap, timeout_s)


def _is_unlabeled(row: MatrixRow, work: Path) -> bool:
    """Whether the world's `labels.yaml` names the row's config under
    `unlabeled:` (as `<row>.yaml`)."""
    labels = world_link(work, row.world) / "labels.yaml"
    return f"{row.row}.yaml" in unlabeled_rows(labels)


def _row_checks(
    row: MatrixRow,
    work: Path,
    report: Path,
    wrap: Sequence[str],
    bundle: Path,
    timeout_s: float,
) -> _Checks:
    """The checks of a row whose run exited 0, each under the step bound."""
    gates: dict[str, str] = {}
    gates_peak: float | None = None
    gates_seconds: float | None = None
    profile: Path | None = None
    notes: list[str] = []
    if row.row in EXPORT_ROWS:
        gates, gates_peak, gates_seconds = _gate_export(
            row, work, bundle, wrap, timeout_s
        )
    if row.row in EXPORT_ROWS or row.row == "stream":
        gates["profile"], profile = _profile(row, work, report, wrap, timeout_s)
    if _checks_readmes(row):
        gates["readme"] = _readme_check(row, work, wrap, timeout_s)
    if _checks_corrupted_readmes(row, work):
        gates["readme"] = _corrupted_readme_check(row, work, wrap, timeout_s)
    if row.row in ("corrupt", "corrupt-every-op"):
        notes.append(f"defects declared: {declared_defects(row_output(work, row))}")
    if row.row == "corrupt-every-op":
        assert row.config is not None
        notes.extend(every_op_coverage(row.config, row_output(work, row)))
    unlabeled = _is_unlabeled(row, work)
    label = _label_check(row, work, wrap, timeout_s) if unlabeled else None
    return _Checks(gates, gates_peak, gates_seconds, label, profile, tuple(notes))


def _skipped_checks(row: MatrixRow, work: Path) -> _Checks:
    """The checks of a row whose run failed: every cell `skipped`."""
    gates: dict[str, str] = {}
    if row.row in EXPORT_ROWS:
        gates = dict.fromkeys(GATE_NAMES, _SKIPPED)
    if row.row in EXPORT_ROWS or row.row == "stream":
        gates["profile"] = _SKIPPED
    if _checks_readmes(row) or _checks_corrupted_readmes(row, work):
        gates["readme"] = _SKIPPED
    label = _SKIPPED if _is_unlabeled(row, work) else None
    return _Checks(gates, None, None, label, None, ())


def export_command(bundle: Path, config: Path, out: Path) -> list[str]:
    """The forge CLI argv exporting `bundle` through `config` to the DuckDB file
    `out`."""
    command = [str(FORGE_CLI), "export", str(bundle), str(config), str(out)]
    return [*command, "--fmt", "duckdb"]


def page_numbers_command(row: MatrixRow, work: Path) -> list[str]:
    """The page numbers check on what the world's curated rows wrote; an output that
    is not there makes it exit 3, so no row reads clean on data it did not read."""
    link = world_link(work, row.world)
    command = [sys.executable, str(QA_TOOLS / "page_numbers.py")]
    command += ["--world", str(link), "--queries", str(row.config)]
    command += ["--bundle", str(link / "bundle")]
    for mode in MODE_ROWS:
        if not (link / f"{mode}.yaml").is_file():
            continue
        output = row_output(work, replace(row, row=mode))
        option = f"{mode}={output}" if mode in README_ROWS else str(output)
        command += ["--export" if mode in README_ROWS else "--stream", option]
    if (link / "corrupt.yaml").is_file():
        command += ["--corrupt", str(row_output(work, replace(row, row="corrupt")))]
    return command


def run_command(row: MatrixRow, work: Path) -> tuple[list[str], Path]:
    """The argv of the row's run (the forge CLI's, but for `page-numbers`), and the
    emit it reads."""
    bundle = world_link(work, row.world) / "bundle"
    if row.row == "page-numbers":
        return page_numbers_command(row, work), bundle
    out = row_output(work, row)
    if row.row == "corrupted-source":
        bundle = world_dir(work, row.world) / "corrupt-every-op"
    cli = str(FORGE_CLI)
    if row.row == "validate":
        return [cli, "validate", str(bundle)], bundle
    assert row.config is not None
    if row.row == "stream":
        command = [cli, "stream", str(bundle), str(row.config), "--fmt", "jsonl"]
        command += ["--sink", "file", "--fast", "--out", str(out)]
    elif row.row in EXPORT_ROWS:
        command = export_command(bundle, row.config, out)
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
    step_timeout_s: float,
) -> RowResult:
    """Run one row and its checks, each through `measure` under
    `step_timeout_s`:
    - an export row: the export, then `run_gates.sh --dataset` with the world's
      `expected-empty.yaml`, then `profile.py`; on `corrupted-source` the scd2 and refs
      cells are recorded as `info:<cell>` and the trace check reads the
      corrupted bundle;
    - a stream row: `stream --fmt jsonl --sink file --fast`, then `profile.py`;
    - a corrupt row: `corrupt`, recording the declared defect count; on
      `corrupt-every-op` also the injected coverage (`every_op_coverage`), on a
      curated `corrupt` row whose world prints a result for the corrupted extract
      also the README check on the corrupted emit's exports;
    - `validate` and `page-numbers`: the exit only (0 says every figure is right).
    A row named in the world's `labels.yaml` `unlabeled:` list also runs
    `label_free.py` on its output (with `prose_tokens:` declared, an export
    row's companion README and manifest too). A row whose run fails or expires
    skips its checks (cells `skipped`)."""
    command, bundle = run_command(row, work)
    log = logs_dir(work, row.world) / f"{row.row}.log"
    exit_code, peak, seconds, thp = measure(command, wrap, log, step_timeout_s)
    if exit_code == 0:
        checks = _row_checks(row, work, report, wrap, bundle, step_timeout_s)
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
        seconds=seconds,
        gates_seconds=checks.gates_seconds,
        step_timeout_s=step_timeout_s,
        thp=thp,
        gates=checks.gates,
        label=checks.label,
        profile=checks.profile,
        notes=notes,
    )
    print(
        f"{row.world}/{row.row}: exit {_exit_text(exit_code)}, peak {peak:.3f} GiB,"
        f" {'clean' if clean(result, peak_bound_gib) else 'NOT CLEAN'}",
        flush=True,
    )
    return result


def causes(result: RowResult, peak_bound_gib: float) -> list[str]:
    """Why a row is not clean, one line each; empty when it is clean. An
    unmeasured (NaN) peak is never under the bound; a step killed at the step
    bound names the bound."""
    found: list[str] = []
    bound = f"timed out at the {result.step_timeout_s:g} s step bound"
    if result.exit_code is None:
        found.append(f"run {bound} (logs/{result.row.row}.log)")
    elif result.exit_code != 0:
        found.append(f"exit {result.exit_code} (logs/{result.row.row}.log)")
    peaks = [("run", result.peak_gib), ("gates", result.gates_peak_gib)]
    for name, peak in peaks:
        if peak is not None and not peak < peak_bound_gib:
            found.append(f"{name} peak {peak:.3f} GiB not under {peak_bound_gib} GiB")
    # A `skipped` cell follows a failed run, already named by its exit.
    for gate, cell in result.gates.items():
        if cell == TIMED_OUT:
            found.append(f"gate {gate} {bound}")
        elif not cell.startswith("info:") and cell not in _PASSING_CELLS:
            found.append(f"gate {gate} {cell}")
    if result.label == TIMED_OUT:
        found.append(f"label {bound}")
    elif result.label not in (None, "PASS", _SKIPPED):
        found.append(f"label {result.label}")
    return found


def clean(result: RowResult, peak_bound_gib: float) -> bool:
    """Exit 0, every peak under the bound, every counted gate PASS (an `info:` cell
    is not counted), and the label check PASS where one ran."""
    return not causes(result, peak_bound_gib)


def _peak_cell(peak: float | None) -> str:
    """A peak in GiB to three decimals; `-` when the check did not run."""
    return "-" if peak is None else f"{peak:.3f}"


def _seconds_cell(seconds: float | None) -> str:
    """Wall seconds to one decimal; `-` when the check did not run."""
    return "-" if seconds is None else f"{seconds:.1f}"


def _exit_text(exit_code: int | None) -> str:
    """A run's exit as a cell: its code, or `timeout` when it expired."""
    return TIMED_OUT if exit_code is None else str(exit_code)


def _config_cell(result: RowResult) -> str:
    """Where the row's config is committed: the examples config for a curated
    one, `configs/<world>/<file>` for one the runner wrote."""
    config = result.row.config
    if config is None:
        return "-"
    if result.row.config_kind in WRITTEN_KINDS:
        return f"configs/{result.row.world}/{config.name}"
    if result.row.config_kind == "queries":
        return f"page-numbers/{config.name}"
    return f"{result.row.world}/{config.name}"


def _cells(result: RowResult, report: Path) -> dict[str, str]:
    """One result as `matrix.tsv`'s cells, keyed by TSV_COLUMNS in order."""
    found = causes(result, PEAK_BOUND_GIB)
    return {
        "world": result.row.world,
        "row": result.row.row,
        "config kind": result.row.config_kind,
        "config": _config_cell(result),
        "exit": _exit_text(result.exit_code),
        "peak GiB": _peak_cell(result.peak_gib),
        "gates peak GiB": _peak_cell(result.gates_peak_gib),
        "seconds": _seconds_cell(result.seconds),
        "gates seconds": _seconds_cell(result.gates_seconds),
        "THP": result.thp,
        "gates": " ".join(f"{g}={c}" for g, c in result.gates.items()) or "-",
        "label": result.label or "-",
        "profile": "-"
        if result.profile is None
        else str(result.profile.relative_to(report)),
        "args": " ".join(result.row.extra_args) or "-",
        "notes": "; ".join(result.notes) or "-",
        "clean": "no" if found else "yes",
        "causes": "; ".join(found) or "-",
    }


def render_matrix(rows: Sequence[Mapping[str, str]], step_timeout_s: float) -> str:
    """`matrix.md` from `matrix.tsv`'s rows: the preamble, the table, then the
    not-clean rows with their causes.

    The preamble states `step_timeout_s`, the bound of the invocation writing
    the page. On an `--only` merge that is the re-run's bound: `matrix.tsv`
    records no per-row bound, so the page names the one it knows and says
    whose it is."""
    lines = [
        "# Merge-gate matrix",
        "",
        f"Peak bound {PEAK_BOUND_GIB} GiB. Every measured step runs under"
        f" `--step-timeout {step_timeout_s:g}` (seconds; the bound of the"
        f" invocation that wrote this page, default {STEP_TIMEOUT_S:g}): a step"
        f" that exceeds it is killed, its exit cell reads `{TIMED_OUT}`, and its"
        " row is not clean. An anchorless emit's source and stream"
        f" rows run with `{' '.join(ANCHOR_ARGS)}`. On `corrupted-source` the scd2 and"
        " refs cells are `info:` (recorded, not counted). The scd2 and refs"
        " gates check only what is declared: a dimensional config's `scd: type2`"
        " tables; its `fk:` columns and, in every mode, the references the"
        " export's companion manifest states. A gate with nothing declared passes"
        f" with nothing to check: `{NOTHING_DECLARED}`. The readme cell, on a"
        " curated dimensional, source or base row, is `readme_sql.py` on the"
        " README the export wrote and the world's README.md and README-*.md: the"
        " SQL blocks naming the row's config, or naming none, run on its dataset,"
        " each printed `Result:` table is compared with its query's result, and"
        " the prose names are checked: the written README's on that dataset, a"
        " page's on all of the world's curated exports. A curated `corrupt` row has a"
        " readme cell only in a world with a page holding the line"
        f" `{CORRUPTED_RESULT_CAPTION}`: its corrupted emit is exported through each"
        " curated dimensional, source and base config, and the results printed for"
        " the corrupted extract are compared on those exports. The"
        " label cell, on a row"
        " its world's `labels.yaml` declares unlabeled, is `label_free.py` on"
        " the row's data cells (dataset or stream events) and, on an export row"
        " when the world declares `prose_tokens:`, on the companion README and"
        " manifest the export wrote beside its dataset.",
        "",
        "| " + " | ".join(MATRIX_COLUMNS) + " |",
        "|" + "---|" * len(MATRIX_COLUMNS),
        *("| " + " | ".join(row[c] for c in MATRIX_COLUMNS) + " |" for row in rows),
        "",
        "## Not clean",
        "",
    ]
    not_clean = [
        f"- {r['world']}/{r['row']}: {r['causes']}" for r in rows if r["clean"] != "yes"
    ]
    lines.extend(not_clean or ["none"])
    return "\n".join(lines) + "\n"


def _tsv_header() -> list[str]:
    """`matrix.tsv`'s header line: TSV_COLUMNS with `_` for spaces."""
    return [column.replace(" ", "_") for column in TSV_COLUMNS]


def read_matrix_tsv(path: Path) -> list[dict[str, str]]:
    """An existing `matrix.tsv`'s rows, keyed by TSV_COLUMNS.

    Raises:
        ValueError: Its header is not this runner's.
    """
    with path.open(encoding="utf-8", newline="") as f:
        lines = list(csv.reader(f, delimiter="\t"))
    if not lines or lines[0] != _tsv_header():
        raise ValueError(f"{path} has not this runner's columns: {lines[:1]}")
    return [dict(zip(TSV_COLUMNS, line, strict=True)) for line in lines[1:]]


def _matrix_order(row: Mapping[str, str]) -> tuple[str, int]:
    """A `matrix.tsv` row's place in the matrix: its world, then its row."""
    return row["world"], ROW_ORDER.index(row["row"])


def write_report(
    results: Sequence[RowResult],
    report: Path,
    kept: Sequence[Mapping[str, str]],
    step_timeout_s: float,
) -> list[dict[str, str]]:
    """`report/matrix.tsv`: `kept` (an earlier report's rows) with each re-run
    row replaced by its result (keyed by world and row), in matrix order;
    `report/matrix.md` rendered from those rows: a preamble stating the run's
    step bound `step_timeout_s`, the table (world, row, config
    kind, config, exit, peak GiB, gates peak GiB, seconds, gates seconds, THP,
    gates, label, profile, args, notes, clean), then the not-clean rows with
    causes; profiles under `report/profiles/`, generated and `init` configs
    under `report/configs/<world>/`. Returns the rows written."""
    merged = {(r["world"], r["row"]): dict(r) for r in kept}
    for result in results:
        merged[result.row.world, result.row.row] = _cells(result, report)
    rows = sorted(merged.values(), key=_matrix_order)
    report.mkdir(parents=True, exist_ok=True)
    (report / "matrix.md").write_text(render_matrix(rows, step_timeout_s), "utf-8")
    with (report / "matrix.tsv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, delimiter="\t", lineterminator="\n")
        writer.writerow(_tsv_header())
        writer.writerows([row[c] for c in TSV_COLUMNS] for row in rows)
    for result in results:
        config = result.row.config
        if result.row.config_kind in WRITTEN_KINDS and config is not None:
            if config.is_file():
                target = report / "configs" / result.row.world / config.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(config, target)
    return rows


def selected(row: MatrixRow, only: Sequence[str]) -> bool:
    """Whether `--only` selects the row (every row when none is given). Selecting
    `corrupted-source` selects its input, `corrupt-every-op`; selecting
    `page-numbers` selects the rows whose outputs it reads."""
    if not only:
        return True
    names = {row.world, f"{row.world}/{row.row}"}
    if row.row == "corrupt-every-op":
        names.add(f"{row.world}/corrupted-source")
    if row.row in (*MODE_ROWS, "corrupt"):
        names.add(f"{row.world}/page-numbers")
    return bool(names.intersection(only))


def _parser() -> argparse.ArgumentParser:
    """The runner's argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--wrap", default="", help="split with shlex")
    parser.add_argument("--examples", type=Path, default=EXAMPLES_ROOT)
    parser.add_argument(
        "--step-timeout",
        type=float,
        default=STEP_TIMEOUT_S,
        metavar="SECONDS",
        help="the bound on any one measured step (default %(default)g)",
    )
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument(
        "--page-numbers",
        type=Path,
        default=PAGE_NUMBERS,
        metavar="DIR",
        help="the worlds' page-number query files (default %(default)s)",
    )
    return parser


def run_matrix(
    examples_root: Path,
    work: Path,
    report: Path,
    wrap: Sequence[str],
    only: Sequence[str],
    step_timeout_s: float,
    page_numbers: Path,
) -> list[RowResult]:
    """Plan and run every selected row of every world, in order."""
    results: list[RowResult] = []
    for world in worlds(examples_root):
        if only and not any(name.split("/")[0] == world for name in only):
            continue
        for row in plan_rows(examples_root, world, work, page_numbers):
            if selected(row, only):
                results.append(
                    run_row(row, work, report, wrap, PEAK_BOUND_GIB, step_timeout_s)
                )
    return results


def main(argv: Sequence[str]) -> int:
    """`merge_gate.py --work DIR --report DIR [--wrap CMD] [--step-timeout SECONDS]
    [--only WORLD[/ROW]]...` or `merge_gate.py --measure SECONDS -- CMD...` (the
    self-invocation). `--wrap` is split with `shlex`. `--work` must not exist
    (outputs are large and never committed). With `--only`, an existing
    `matrix.tsv` under `--report` is merged into (its header must be this
    runner's). Exit: the number of not-clean rows of the written report, kept
    rows included (0 = the matrix is clean); 2 on a usage error."""
    if argv[:1] == ["--measure"] and argv[2:3] == ["--"] and len(argv) > 3:
        return measure_child(argv[3:], float(argv[1]))
    parser = _parser()
    args = parser.parse_args(argv)  # exits 2 on a usage error
    if args.work.exists():
        parser.error(f"--work {args.work} must not exist")
    known = worlds(args.examples)
    unknown = [name for name in args.only if name.split("/")[0] not in known]
    if unknown:
        parser.error(f"--only names no world: {unknown}")
    report = args.report.resolve()
    kept: list[dict[str, str]] = []
    if args.only and (report / "matrix.tsv").is_file():
        try:
            kept = read_matrix_tsv(report / "matrix.tsv")
        except ValueError as error:
            parser.error(str(error))
    results = run_matrix(
        args.examples,
        args.work.resolve(),
        report,
        shlex.split(args.wrap),
        args.only,
        args.step_timeout,
        args.page_numbers.resolve(),
    )
    rows = write_report(results, report, kept, args.step_timeout)
    print((report / "matrix.md").read_text(encoding="utf-8"))
    return sum(1 for row in rows if row["clean"] != "yes")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
