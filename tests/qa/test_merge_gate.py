"""Tests for the matrix runner, `tools/merge_gate.py`.

Each matrix case runs the real runner and CLI as subprocesses over a temp
examples root holding the bed world beside its committed configs, with no
wrap. One clean full-matrix run is shared by the cases that only read it;
each injected fault takes a run of its own and must make exactly its row not
clean. Planning and measuring are exercised in process.
"""

from __future__ import annotations

import csv
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest

from qa._gate_runs import load_tool
from qa._matrix_worlds import (
    CURATED_DIMENSIONAL,
    ITEM_SOURCE_CONFIG,
    write_item_emit,
    write_world,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

merge_gate = load_tool("tools/merge_gate.py", "merge_gate")

WORLD = "bed"

#: The bed world's rows with one curated dimensional config, in matrix order.
BED_ROWS = [
    ("validate", "none"),
    ("dimensional", "curated"),
    ("source", "init"),
    ("base", "bare"),
    ("stream", "init"),
    ("corrupt-every-op", "generated"),
    ("corrupted-source", "init"),
]
#: The rows that write a profile page: every export and the stream.
PROFILED_ROWS = {"dimensional", "source", "base", "stream", "corrupted-source"}


@dataclass(frozen=True)
class MatrixRun:
    """One `merge_gate.py` run: its exit, `matrix.tsv` rows and report dir."""

    exit_code: int
    rows: list[dict[str, str]]
    report: Path


def run_runner(
    root: Path, *only: str, work: str = "work", args: Sequence[str] = ()
) -> MatrixRun:
    """`merge_gate.py` (no wrap) over the worlds under `root / "examples"`,
    into `root / work` and `root / "report"`, selecting `only`, with `args`."""
    report = root / "report"
    proc = subprocess.run(
        [sys.executable, str(merge_gate.__file__), "--work", str(root / work)]
        + ["--report", str(report), "--examples", str(root / "examples")]
        + [arg for name in only for arg in ("--only", name)]
        + list(args),
        capture_output=True,
        text=True,
        check=False,
    )
    with (report / "matrix.tsv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    return MatrixRun(proc.returncode, rows, report)


def run_matrix(root: Path, files: Mapping[str, str]) -> MatrixRun:
    """The bed world with committed `files` under `root / "examples"`, run
    through the whole matrix."""
    write_world(root / "examples" / WORLD, files)
    return run_runner(root)


def not_clean(run: MatrixRun) -> list[str]:
    """The rows of `run` marked not clean."""
    return [r["row"] for r in run.rows if r["clean"] != "yes"]


#: The curated config, its one description naming a column the table has (the
#: token reaches the README the export writes).
DESCRIBED_DIMENSIONAL = (
    CURATED_DIMENSIONAL
    + """\
          description: "On the badge; the same as `dim_doctor.name`."
"""
)

#: The bed world's README: a dimensional block that holds, a prose name on
#: the dimensional table, and a source block that would fail on any dataset
#: (the source row is an `init` proposal, so its README check never runs).
BED_README = """\
# The bed world

`dim_doctor.name` is each doctor's name.

```sql
-- on the dimensional.yaml export
-- expect: no rows
SELECT doctor_id FROM dim_doctor WHERE name IS NULL;
```

```sql
-- on the source.yaml export
SELECT * FROM no_such_table;
```
"""


@pytest.fixture(scope="module")
def clean_run(tmp_path_factory: pytest.TempPathFactory) -> MatrixRun:
    """The full matrix on the bed world with one curated dimensional config
    and a README."""
    root = tmp_path_factory.mktemp("matrix")
    return run_matrix(
        root, {"dimensional.yaml": DESCRIBED_DIMENSIONAL, "README.md": BED_README}
    )


# --- worlds -----------------------------------------------------------------


def test_worlds_needs_a_config_and_a_bundle(tmp_path: Path) -> None:
    """A directory with a config and a bundle is a world; one with only a
    bundle is not; one with a config and no bundle raises."""
    for name, files in {
        "a_world": ("source.yaml", "bundle/base.json"),
        "b_bundle_only": ("bundle/base.json",),
    }.items():
        for file in files:
            (tmp_path / name / file).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name / file).write_text("{}", encoding="utf-8")

    assert merge_gate.worlds(tmp_path) == ["a_world"]

    (tmp_path / "c_no_bundle").mkdir()
    (tmp_path / "c_no_bundle" / "corrupt.yaml").write_text("{}", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="c_no_bundle"):
        merge_gate.worlds(tmp_path)


# --- plan_rows --------------------------------------------------------------


def test_plan_rows_on_the_bed_world(tmp_path: Path) -> None:
    """A curated dimensional config, `init` source and stream, a bare base,
    the generated every-op config and `corrupted-source` on the source
    config; the anchored bed world carries no anchor arguments."""
    examples = tmp_path / "examples"
    write_world(examples / WORLD, {"dimensional.yaml": CURATED_DIMENSIONAL})

    rows = merge_gate.plan_rows(examples, WORLD, tmp_path / "work")

    assert [(r.row, r.config_kind) for r in rows] == BED_ROWS
    assert [r for r in rows if r.extra_args] == []
    by_name = {r.row: r for r in rows}
    assert by_name["corrupted-source"].config == by_name["source"].config
    assert by_name["dimensional"].config == examples / WORLD / "dimensional.yaml"


def test_plan_rows_on_an_anchorless_emit_carry_the_base_date(tmp_path: Path) -> None:
    """On an emit with no runtime anchor the source, stream and
    corrupted-source rows carry `--base-date` and its zone; no other row
    does."""
    examples = tmp_path / "examples"
    write_item_emit(examples / "item" / "bundle")

    rows = merge_gate.plan_rows(examples, "item", tmp_path / "work")

    anchored = {r.row: r.extra_args for r in rows if r.extra_args}
    assert anchored == dict.fromkeys(
        ("source", "stream", "corrupted-source"), merge_gate.ANCHOR_ARGS
    )
    assert merge_gate.ANCHOR_ARGS[:2] == (
        "--base-date",
        merge_gate.ANCHORLESS_BASE_DATE,
    )


# --- measure ----------------------------------------------------------------


def test_measure_reads_a_child_resident_peak(tmp_path: Path) -> None:
    """A child holding 300 MiB resident reads at least 0.29 GiB; the THP cell
    is one of the kernel's three settings."""
    allocate = "block = b'x' * (300 * 1024 * 1024)"

    code, peak, seconds, thp = merge_gate.measure(
        [sys.executable, "-c", allocate],
        [],
        tmp_path / "measure.log",
        merge_gate.STEP_TIMEOUT_S,
    )

    assert code == 0
    assert peak >= 0.29
    assert 0 < seconds < merge_gate.STEP_TIMEOUT_S
    assert thp in {"always", "madvise", "never"}


#: A step that starts a grandchild, writes both PIDs to argv[1], and sleeps.
_SLOW_TREE = """\
import os, subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1], "w") as f:
    f.write(f"{os.getpid()} {grandchild.pid}")
time.sleep(60)
"""


def _running(pid: int) -> bool:
    """Whether `pid` is a live process (a zombie has stopped running)."""
    try:
        stat = (Path("/proc") / str(pid) / "stat").read_text(encoding="utf-8")
    except FileNotFoundError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def test_measure_kills_the_whole_step_at_the_bound(tmp_path: Path) -> None:
    """A step outliving a 2 s bound is killed within a few seconds of it,
    its grandchild with it, and is reported expired (exit None)."""
    pids_file = tmp_path / "pids"
    start = time.monotonic()

    code, _, seconds, _ = merge_gate.measure(
        [sys.executable, "-c", _SLOW_TREE, str(pids_file)],
        [],
        tmp_path / "measure.log",
        2,
    )

    assert time.monotonic() - start < 8
    assert code is None
    assert 2 <= seconds < 8
    pids = [int(pid) for pid in pids_file.read_text(encoding="utf-8").split()]
    deadline = time.monotonic() + 3
    while any(_running(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert [pid for pid in pids if _running(pid)] == []


def _survivors(pids_file: Path) -> list[int]:
    """The PIDs in `pids_file` still running 3 s on; any survivor is killed
    (by PID) so the test leaves nothing behind."""
    if not pids_file.is_file():
        return []
    pids = [int(pid) for pid in pids_file.read_text(encoding="utf-8").split()]
    deadline = time.monotonic() + 3
    while any(_running(pid) for pid in pids) and time.monotonic() < deadline:
        time.sleep(0.1)
    survivors = [pid for pid in pids if _running(pid)]
    for pid in survivors:
        os.kill(pid, signal.SIGKILL)
    return survivors


def test_measure_kills_the_step_when_terminated(tmp_path: Path) -> None:
    """A `--measure` process sent SIGTERM (the wrap's own timeout or cancel)
    kills its step's whole group before it dies."""
    pids_file = tmp_path / "pids"
    proc = subprocess.Popen(
        [sys.executable, str(merge_gate.__file__), "--measure", "60", "--"]
        + [sys.executable, "-c", _SLOW_TREE, str(pids_file)],
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while not (
            pids_file.is_file()
            and len(pids_file.read_text(encoding="utf-8").split()) == 2
        ):
            assert time.monotonic() < deadline
            time.sleep(0.1)
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)
    finally:
        proc.kill()
        proc.wait()
        survivors = _survivors(pids_file)

    assert survivors == []


#: A step that exits 0 only when none of SIGTERM, SIGHUP, SIGINT is blocked.
_UNBLOCKED_STEP = """\
import signal, sys
held = {signal.SIGTERM, signal.SIGHUP, signal.SIGINT}
sys.exit(1 if held & signal.pthread_sigmask(signal.SIG_BLOCK, []) else 0)
"""


def test_measure_starts_the_step_with_signals_unblocked(tmp_path: Path) -> None:
    """The signals `--measure` holds blocked around its step's start are not
    inherited blocked by the step, so the step stays killable by them."""
    code, _, _, _ = merge_gate.measure(
        [sys.executable, "-c", _UNBLOCKED_STEP], [], tmp_path / "measure.log", 30
    )

    assert code == 0


#: A step that starts a grandchild, writes both PIDs to argv[1], and exits.
_EXITING_TREE = """\
import os, subprocess, sys
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1], "w") as f:
    f.write(f"{os.getpid()} {grandchild.pid}")
"""


def test_measure_kills_a_grandchild_left_by_an_exited_step(tmp_path: Path) -> None:
    """A step that exits on its own, leaving a grandchild in its group, reports
    its exit and the grandchild does not outlive it."""
    pids_file = tmp_path / "pids"

    code, _, _, _ = merge_gate.measure(
        [sys.executable, "-c", _EXITING_TREE, str(pids_file)],
        [],
        tmp_path / "measure.log",
        30,
    )

    assert code == 0
    assert _survivors(pids_file) == []


def test_measure_bounds_a_wrapped_step(tmp_path: Path) -> None:
    """Under a wrap that runs its arguments as a child (standing in for the
    gate), a step past a 2 s bound is killed: the wrap exits within a few
    seconds of the bound and no step process survives."""
    wrap = tmp_path / "wrap.sh"
    wrap.write_text('#!/usr/bin/env bash\n"$@"\n', encoding="utf-8")
    wrap.chmod(0o755)
    pids_file = tmp_path / "pids"
    start = time.monotonic()

    code, _, _, _ = merge_gate.measure(
        [sys.executable, "-c", _SLOW_TREE, str(pids_file)],
        [str(wrap)],
        tmp_path / "measure.log",
        2,
    )

    assert time.monotonic() - start < 8
    assert code is None
    assert _survivors(pids_file) == []


def test_only_against_a_foreign_report_header_is_a_usage_error(
    tmp_path: Path,
) -> None:
    """`--only` into a report whose `matrix.tsv` header is not this runner's
    exits 2 and runs nothing."""
    write_world(
        tmp_path / "examples" / WORLD, {"dimensional.yaml": CURATED_DIMENSIONAL}
    )
    report = tmp_path / "report"
    report.mkdir()
    (report / "matrix.tsv").write_text("world\trow\n", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(merge_gate.__file__), "--work", str(tmp_path / "work")]
        + ["--report", str(report), "--examples", str(tmp_path / "examples")]
        + ["--only", f"{WORLD}/validate"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 2
    assert "has not this runner's columns" in proc.stderr
    assert not (tmp_path / "work").exists()


# --- the full matrix --------------------------------------------------------


def test_anchorless_source_row_is_gated_under_its_anchor(tmp_path: Path) -> None:
    """On an emit with no runtime anchor the source row's export and its
    gates both run under the anchor arguments: the row is clean and its
    determinism cell PASS."""
    world = tmp_path / "examples" / "item"
    write_item_emit(world / "bundle")
    (world / "source.yaml").write_text(ITEM_SOURCE_CONFIG, encoding="utf-8")

    run = run_runner(tmp_path, "item/source")

    assert [(r["row"], r["args"]) for r in run.rows] == [
        ("source", " ".join(merge_gate.ANCHOR_ARGS))
    ]
    assert "determinism=PASS" in run.rows[0]["gates"].split()
    assert not_clean(run) == []
    assert run.exit_code == 0


def test_expired_step_is_a_failed_row(tmp_path: Path) -> None:
    """Under a 0.001 s step bound the validate run expires: its exit cell is
    `timeout`, the row is not clean, the not-clean list names the bound, and
    the exit counts it."""
    write_world(
        tmp_path / "examples" / WORLD, {"dimensional.yaml": CURATED_DIMENSIONAL}
    )

    run = run_runner(tmp_path, f"{WORLD}/validate", args=["--step-timeout", "0.001"])

    assert [(r["row"], r["exit"], r["clean"]) for r in run.rows] == [
        ("validate", "timeout", "no")
    ]
    assert run.exit_code == 1
    page = (run.report / "matrix.md").read_text(encoding="utf-8")
    assert f"- {WORLD}/validate: run timed out at the 0.001 s step bound" in page


def preamble(run: MatrixRun) -> str:
    """`matrix.md`'s text before the table."""
    page = (run.report / "matrix.md").read_text(encoding="utf-8")
    return page.split("| world |", 1)[0]


def test_preamble_states_the_run_step_bound(tmp_path: Path) -> None:
    """A run under `--step-timeout 7` says so in `matrix.md`'s preamble, with
    what an expired step reads (`timeout`) and that its row is not clean."""
    write_world(
        tmp_path / "examples" / WORLD, {"dimensional.yaml": CURATED_DIMENSIONAL}
    )

    run = run_runner(tmp_path, f"{WORLD}/validate", args=["--step-timeout", "7"])

    text = " ".join(preamble(run).split())
    assert "`--step-timeout 7`" in text
    assert f"exit cell reads `{merge_gate.TIMED_OUT}`" in text
    assert "row is not clean" in text


def test_preamble_states_the_default_step_bound(clean_run: MatrixRun) -> None:
    """With no `--step-timeout`, the preamble states the default bound."""
    bound = f"`--step-timeout {merge_gate.STEP_TIMEOUT_S:g}`"
    assert bound in " ".join(preamble(clean_run).split())


def test_full_matrix_is_clean(clean_run: MatrixRun) -> None:
    """Exit 0, every row clean, one line per row in `matrix.md` and
    `matrix.tsv`, a profile page per export and stream."""
    assert clean_run.exit_code == 0
    assert [(r["row"], r["config_kind"]) for r in clean_run.rows] == BED_ROWS
    assert not_clean(clean_run) == []

    page = (clean_run.report / "matrix.md").read_text(encoding="utf-8")
    table_lines = [
        line for line in page.splitlines() if line.startswith(f"| {WORLD} |")
    ]
    assert len(table_lines) == len(BED_ROWS)
    tsv_lines = (clean_run.report / "matrix.tsv").read_text(encoding="utf-8")
    assert len(tsv_lines.splitlines()) == 1 + len(BED_ROWS)

    profiled = {r["row"] for r in clean_run.rows if r["profile"] != "-"}
    assert profiled == PROFILED_ROWS
    for r in clean_run.rows:
        if r["row"] in PROFILED_ROWS:
            assert (clean_run.report / r["profile"]).is_file()

    every_op = next(r for r in clean_run.rows if r["row"] == "corrupt-every-op")
    assert "coverage: 13/13 injected (13 targeted)" in every_op["notes"]
    assert "no defects:" not in every_op["notes"]


def test_full_matrix_records_every_run_seconds(clean_run: MatrixRun) -> None:
    """Every row's run seconds is a figure; the gates seconds is a figure on
    every export row and `-` on every other."""
    for r in clean_run.rows:
        assert math.isfinite(float(r["seconds"])), r
        if r["row"] in merge_gate.EXPORT_ROWS:
            assert math.isfinite(float(r["gates_seconds"])), r
        else:
            assert r["gates_seconds"] == "-", r


def test_only_rerun_merges_into_the_existing_report(
    clean_run: MatrixRun, tmp_path: Path
) -> None:
    """`--only bed/base --step-timeout 7` over a copy of the clean run's
    report, with a base config that fails at load: every row is still there in
    matrix order, only bed/base changed, the not-clean list names it, the exit
    counts it, and the preamble states the re-run's bound (the page's writer)."""
    shutil.copytree(clean_run.report.parent / "examples", tmp_path / "examples")
    shutil.copytree(clean_run.report, tmp_path / "report")
    (tmp_path / "examples" / WORLD / "base.yaml").write_text(
        "title: Test export\nmode: base\nnot_a_config_key: true\n", encoding="utf-8"
    )

    run = run_runner(
        tmp_path, f"{WORLD}/base", work="rerun", args=["--step-timeout", "7"]
    )

    assert [r["row"] for r in run.rows] == [row for row, _ in BED_ROWS]
    changed = [r["row"] for r, old in zip(run.rows, clean_run.rows) if r != old]
    assert changed == ["base"]
    assert not_clean(run) == ["base"]
    assert run.exit_code == 1
    page = (run.report / "matrix.md").read_text(encoding="utf-8")
    table = [line for line in page.splitlines() if line.startswith(f"| {WORLD} |")]
    assert len(table) == len(BED_ROWS)
    assert page.split("## Not clean", 1)[1].strip().startswith(f"- {WORLD}/base: exit")
    assert "`--step-timeout 7`" in " ".join(preamble(run).split())


def test_corrupted_source_records_scd2_and_refs_as_info(clean_run: MatrixRun) -> None:
    """On `corrupted-source` the scd2 and refs cells are `info:`; trace,
    zero and determinism are counted cells."""
    row = next(r for r in clean_run.rows if r["row"] == "corrupted-source")
    cells = dict(cell.split("=", 1) for cell in row["gates"].split())

    assert cells["scd2"].startswith("info:")
    assert cells["refs"].startswith("info:")
    assert [g for g in ("trace", "zero", "determinism") if cells[g] != "PASS"] == []


def test_declared_only_gates_say_nothing_was_declared(clean_run: MatrixRun) -> None:
    """The scd2 cell reads run_gates.sh's `PASS(none-declared)` on every
    export row of the bed world (`info:` on corrupted-source), and the refs
    cell on the dimensional row: its one curated dimension is type-1 and
    references nothing. The source and base rows' refs cells read PASS, their
    references being in the manifest; corrupted-source's is `info:FAIL`, not
    counted: the run's mistyped reference joins nothing, the defect showing.
    Every row is clean, and `matrix.md`'s preamble
    says why."""
    nothing = merge_gate.NOTHING_DECLARED
    expected = {
        "dimensional": (nothing, nothing),
        "source": (nothing, "PASS"),
        "base": (nothing, "PASS"),
        "corrupted-source": (f"info:{nothing}", "info:FAIL"),
    }
    found = {}
    for r in clean_run.rows:
        if r["row"] in expected:
            cells = dict(cell.split("=", 1) for cell in r["gates"].split())
            found[r["row"]] = (cells["scd2"], cells["refs"])

    assert found == expected
    assert not_clean(clean_run) == []
    text = preamble(clean_run)
    assert "`scd: type2`" in text
    assert "`fk:`" in text
    assert "companion manifest" in text
    assert nothing in text


def test_export_cells_keep_run_gates_cells_off_corrupted_source() -> None:
    """An export row's cells are run_gates.sh's own, whatever the row: a PASS
    stays PASS (the row never implies nothing was declared), a FAIL or
    UNGATED stays and is still a cause. Only corrupted-source marks its
    declared-only cells `info:`."""
    cells = {**dict.fromkeys(merge_gate.GATE_NAMES, "PASS"), "refs": "FAIL"}
    cells["scd2"] = "UNGATED"
    passing = dict.fromkeys(merge_gate.GATE_NAMES, "PASS")

    for row in ("dimensional", "source", "base"):
        assert merge_gate.export_cells(row, cells) == cells
        assert merge_gate.export_cells(row, passing) == passing
    assert merge_gate.export_cells("corrupted-source", passing) == {
        **passing,
        "scd2": "info:PASS",
        "refs": "info:PASS",
    }
    result = _row_result("source", merge_gate.export_cells("source", cells))
    assert merge_gate.causes(result, merge_gate.PEAK_BOUND_GIB) == [
        "gate scd2 UNGATED",
        "gate refs FAIL",
    ]


#: The header and operations of an every-operation config targeting three
#: operations of thirteen.
_EVERY_OP_CONFIG = """\
# Every-operation corrupt config, generated by tools/every_operation.py
# emit: base.json sha256 0123abcd
# coverage: 3/13
#   null_cells: records__admission.prop__ward
seed: 2
operations:
- kind: null_cells
  name: every_null_cells
- kind: delete_rows
  name: every_delete_rows
- kind: distort_intervals
  name: every_distort_intervals
"""


def test_every_op_coverage_counts_operations_that_injected(tmp_path: Path) -> None:
    """Of three targeted operations, one declares two defects and one none:
    coverage reads 1/13 injected (3 targeted) and names the two that injected
    nothing, in config order."""
    config = tmp_path / "corrupt-every-op.yaml"
    config.write_text(_EVERY_OP_CONFIG, encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    defects = [{"rule": "every_delete_rows", "class": "deleted_row"}] * 2
    (out / "defects.json").write_text(json.dumps({"defects": defects}), "utf-8")

    notes = merge_gate.every_op_coverage(config, out)

    assert notes == (
        "coverage: 1/13 injected (3 targeted)",
        "no defects: null_cells, distort_intervals",
    )


def _row_result(name: str, gates: dict[str, str]) -> object:
    """A clean-run export result of row `name` carrying `gates`."""
    row = merge_gate.MatrixRow(WORLD, name, "init", None, ())
    return merge_gate.RowResult(
        row=row,
        exit_code=0,
        peak_gib=0.1,
        gates_peak_gib=0.1,
        seconds=1.0,
        gates_seconds=1.0,
        step_timeout_s=merge_gate.STEP_TIMEOUT_S,
        thp="madvise",
        gates=gates,
        label=None,
        profile=None,
        notes=(),
    )


def _corrupted_source_result(gates: dict[str, str]) -> object:
    """A clean-run `corrupted-source` result carrying `gates`."""
    return _row_result("corrupted-source", gates)


def test_corrupted_source_info_fail_stays_clean_and_trace_fail_counts() -> None:
    """A refs or scd2 `info:FAIL` leaves the row clean; a trace FAIL does
    not."""
    passing = dict.fromkeys(merge_gate.GATE_NAMES, "PASS")
    info = {**passing, "scd2": "info:FAIL", "refs": "info:FAIL"}
    traced = {**info, "trace": "FAIL"}
    bound = merge_gate.PEAK_BOUND_GIB

    assert merge_gate.clean(_corrupted_source_result(info), bound)
    assert merge_gate.causes(_corrupted_source_result(traced), bound) == [
        "gate trace FAIL"
    ]


# --- injected faults --------------------------------------------------------

#: A curated dimensional config with a key forge's config model refuses.
_FAILS_AT_LOAD = CURATED_DIMENSIONAL + "not_a_config_key: true\n"

#: A curated dimensional config with a table whose where matches no record.
_MATCHES_NOTHING = (
    CURATED_DIMENSIONAL
    + """\
    - name: dim_surgeon
      role: dim
      scd: type1
      source:
        grain: records
        kind: staff
        where:
          prop__staff_type: surgeon
      key: [staff_id]
      columns:
        - name: staff_id
          from: record_id
"""
)

#: The source row declared unlabeled, with a token its export carries
#: (p001's latest `prop__status`).
_LEAKING_LABELS = """\
tokens:
  discharged: a status the source export carries
unlabeled: [source.yaml]
"""

#: A curated corrupt config naming a table the bundle lacks.
_MISSING_TABLE_CORRUPT = """\
seed: 1
operations:
  - kind: null_cells
    name: no_such_table
    target:
      table: records__nowhere
      columns: [prop__name]
    amount:
      count: 1
"""


@pytest.mark.parametrize(
    ("files", "row", "cause"),
    [
        pytest.param(
            {"dimensional.yaml": _FAILS_AT_LOAD},
            "dimensional",
            "exit 1",
            id="load_exit",
        ),
        pytest.param(
            {"dimensional.yaml": _MATCHES_NOTHING},
            "dimensional",
            "gate zero FAIL",
            id="zero_fail",
        ),
        pytest.param(
            {"dimensional.yaml": CURATED_DIMENSIONAL, "labels.yaml": _LEAKING_LABELS},
            "source",
            "label FAIL",
            id="label_fail",
        ),
        pytest.param(
            {
                "dimensional.yaml": CURATED_DIMENSIONAL,
                "corrupt.yaml": _MISSING_TABLE_CORRUPT,
            },
            "corrupt",
            "exit 1",
            id="corrupt_exit",
        ),
    ],
)
def test_injected_fault_makes_exactly_its_row_not_clean(
    files: dict[str, str], row: str, cause: str, tmp_path: Path
) -> None:
    """The fault makes its row, and only its row, not clean; the exit counts
    it and `matrix.md` names its cause."""
    run = run_matrix(tmp_path, files)

    assert not_clean(run) == [row]
    assert run.exit_code == 1
    page = (run.report / "matrix.md").read_text(encoding="utf-8")
    assert f"- {WORLD}/{row}: " in page
    assert cause in page.split("## Not clean", 1)[1]


#: The source row declared unlabeled: a data token no cell carries, and a
#: phrase of the source export's generated README.
_PROSE_LEAKING_LABELS = """\
tokens:
  never-a-cell-value: a token no source cell carries
prose_tokens:
  own database keeps them: a phrase the source export's README carries
unlabeled: [source.yaml]
"""

#: The same declaration without `prose_tokens:`: the data cells alone are read.
_DATA_ONLY_LABELS = """\
tokens:
  never-a-cell-value: a token no source cell carries
unlabeled: [source.yaml]
"""


@pytest.mark.parametrize(
    ("labels", "label", "clean"),
    [
        pytest.param(_PROSE_LEAKING_LABELS, "FAIL", "no", id="prose_tokens"),
        pytest.param(_DATA_ONLY_LABELS, "PASS", "yes", id="data_only"),
    ],
)
def test_label_check_reads_the_companions_when_prose_tokens_are_declared(
    labels: str, label: str, clean: str, tmp_path: Path
) -> None:
    """With `prose_tokens:` declared, the label check reads the export's
    companion README and manifest beside its dataset, so a phrase of the
    README fails the row; without it, the data cells alone are read."""
    write_world(
        tmp_path / "examples" / WORLD,
        {"dimensional.yaml": CURATED_DIMENSIONAL, "labels.yaml": labels},
    )

    run = run_runner(tmp_path, f"{WORLD}/source")

    [row] = run.rows
    assert (row["label"], row["clean"]) == (label, clean)


def test_peak_bound_makes_the_row_not_clean(
    clean_run: MatrixRun, tmp_path: Path
) -> None:
    """A row re-run under a 0.001 GiB bound is not clean, and the peak is its
    one cause."""
    work = tmp_path / "work"
    link = merge_gate.world_link(work, WORLD)
    link.parent.mkdir(parents=True)
    link.symlink_to(clean_run.report.parent / "examples" / WORLD)
    row = merge_gate.MatrixRow(WORLD, "validate", "none", None, ())

    result = merge_gate.run_row(
        row, work, tmp_path / "report", [], 0.001, merge_gate.STEP_TIMEOUT_S
    )

    assert result.exit_code == 0
    assert not merge_gate.clean(result, 0.001)
    assert [c.split(" peak ")[0] for c in merge_gate.causes(result, 0.001)] == ["run"]


# --- fail-closed branches ---------------------------------------------------


def _unlabeled_source_row(tmp_path: Path, labels: str) -> tuple[object, Path]:
    """The bed world's `source` row declared unlabeled by `labels`, over a
    one-cell dataset carrying no token, with no companion written; and the
    work directory."""
    work = tmp_path / "work"
    link = merge_gate.world_link(work, WORLD)
    link.mkdir(parents=True)
    (link / "labels.yaml").write_text(labels, encoding="utf-8")
    config = tmp_path / "source.yaml"
    config.write_text("title: Test export\nmode: source\n", encoding="utf-8")
    row = merge_gate.MatrixRow(WORLD, "source", "init", config, ())
    with duckdb.connect(str(merge_gate.row_output(work, row))) as con:
        con.execute("CREATE TABLE t AS SELECT 'clean' AS v")
    return row, work


@pytest.mark.parametrize(
    ("written", "label"),
    [
        pytest.param((), "UNGATED", id="neither"),
        pytest.param(("readme",), "UNGATED", id="no_manifest"),
        pytest.param(("manifest",), "UNGATED", id="no_readme"),
        pytest.param(("readme", "manifest"), "PASS", id="both"),
    ],
)
def test_label_check_missing_a_companion_is_ungated(
    written: tuple[str, ...], label: str, tmp_path: Path
) -> None:
    """With `prose_tokens:` declared, an export row whose README or manifest
    is missing reads UNGATED, never PASS on its data cells alone, and the
    label is the row's one cause; with both written (no phrase in them) it
    reads PASS."""
    row, work = _unlabeled_source_row(tmp_path, _PROSE_LEAKING_LABELS)
    readme, manifest = merge_gate.companion_artifact_paths(
        merge_gate.row_output(work, row), "source", "duckdb"
    )
    files = {"readme": (readme, "clean\n"), "manifest": (manifest, "{}\n")}
    for name in written:
        path, text = files[name]
        path.write_text(text, encoding="utf-8")

    cell = merge_gate._label_check(row, work, [], merge_gate.STEP_TIMEOUT_S)

    assert cell == label
    result = replace(_row_result("source", {}), label=cell)
    expected = [] if label == "PASS" else ["label UNGATED"]
    assert merge_gate.causes(result, merge_gate.PEAK_BOUND_GIB) == expected


def test_wrap_that_never_measures_is_unmeasured_and_not_clean(tmp_path: Path) -> None:
    """A wrap that exits without running the self-invocation leaves no
    measure line: the step reads `unmeasured` with a NaN peak, which is never
    under the bound."""
    code, peak, seconds, thp = merge_gate.measure(
        [sys.executable, "-c", "pass"], ["true"], tmp_path / "measure.log", 60
    )

    assert (code, thp) == (0, "unmeasured")
    assert math.isnan(peak)
    assert math.isnan(seconds)
    result = replace(_row_result("validate", {}), peak_gib=peak, gates_peak_gib=None)
    assert merge_gate.causes(result, merge_gate.PEAK_BOUND_GIB) == [
        "run peak nan GiB not under 4.0 GiB"
    ]


def _fake_measure(exit_code: int | None, log_text: str) -> object:
    """A `measure` stand-in: writes `log_text` to the step's log and returns
    `exit_code` (None: killed at the bound), a 0.1 GiB peak and 1 s."""

    def fake(
        command: Sequence[str], wrap: Sequence[str], log: Path, step_timeout_s: float
    ) -> tuple[int | None, float, float, str]:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(log_text, encoding="utf-8")
        return exit_code, 0.1, 1.0, "madvise"

    return fake


@pytest.mark.parametrize(
    ("exit_code", "log_text", "cause"),
    [
        pytest.param(
            None,
            "",
            "timed out at the 1800 s step bound",
            id="gates_timed_out",
        ),
        pytest.param(
            0,
            f"{WORLD}/source PASS PASS PASS PASS\n",
            "UNREPORTED",
            id="four_cells",
        ),
        pytest.param(0, "", "UNREPORTED", id="no_cells"),
    ],
)
def test_gates_without_five_cells_are_not_clean(
    exit_code: int | None,
    log_text: str,
    cause: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_gates.sh killed at the step bound, or a log not carrying all five
    cells, makes every gate cell a cause: never a clean row."""
    monkeypatch.setattr(merge_gate, "measure", _fake_measure(exit_code, log_text))
    row, work = _unlabeled_source_row(tmp_path, _DATA_ONLY_LABELS)

    gates, _, _ = merge_gate._gate_export(
        row, work, tmp_path / "bundle", [], merge_gate.STEP_TIMEOUT_S
    )

    result = _row_result("source", gates)
    assert merge_gate.causes(result, merge_gate.PEAK_BOUND_GIB) == [
        f"gate {gate} {cause}" for gate in merge_gate.GATE_NAMES
    ]


def test_label_check_timed_out_is_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A label check killed at the step bound reads `timeout` and names the
    bound as the row's one cause."""
    monkeypatch.setattr(merge_gate, "measure", _fake_measure(None, ""))
    row, work = _unlabeled_source_row(tmp_path, _DATA_ONLY_LABELS)

    cell = merge_gate._label_check(row, work, [], merge_gate.STEP_TIMEOUT_S)

    assert cell == merge_gate.TIMED_OUT
    result = replace(_row_result("source", {}), label=cell)
    assert merge_gate.causes(result, merge_gate.PEAK_BOUND_GIB) == [
        "label timed out at the 1800 s step bound"
    ]


@pytest.mark.parametrize(
    ("make_work", "only", "message"),
    [
        pytest.param(True, [], "must not exist", id="work_exists"),
        pytest.param(False, ["nope"], "--only names no world: ['nope']", id="only"),
    ],
)
def test_usage_errors_exit_2_and_run_nothing(
    make_work: bool,
    only: list[str],
    message: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An existing `--work`, or an `--only` naming no world, exits 2 and
    writes no report."""
    examples = tmp_path / "examples"
    for file in ("source.yaml", "bundle/base.json"):
        (examples / WORLD / file).parent.mkdir(parents=True, exist_ok=True)
        (examples / WORLD / file).write_text("{}", encoding="utf-8")
    work = tmp_path / "work"
    if make_work:
        work.mkdir()
    report = tmp_path / "report"

    with pytest.raises(SystemExit) as exit_info:
        merge_gate.main(
            ["--work", str(work), "--report", str(report)]
            + ["--examples", str(examples)]
            + [arg for name in only for arg in ("--only", name)]
        )

    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err
    assert not report.exists()


# --- README check -------------------------------------------------------------


def _gates(run: MatrixRun, row: str) -> dict[str, str]:
    """One row's gate cells, gate -> cell."""
    (found,) = [r for r in run.rows if r["row"] == row]
    return dict(cell.split("=", 1) for cell in found["gates"].split())


def _readme_log(run: MatrixRun, check: str = "readme") -> str:
    """The dimensional row's README check log: of the README its export wrote, or
    (`pages`) of the world's own."""
    log = run.report.parent / "work" / WORLD / "logs" / f"dimensional-{check}.log"
    return log.read_text(encoding="utf-8")


def test_readme_cell_on_the_curated_rows_only(clean_run: MatrixRun) -> None:
    """The curated dimensional row runs the README's dimensional block and
    checks its prose name and the one in the README its export wrote:
    readme=PASS. The source block it skips would fail anywhere; the `init`
    source and bare base rows carry no readme cell."""
    assert _gates(clean_run, "dimensional")["readme"] == "PASS"
    assert [r["row"] for r in clean_run.rows if "readme=" in r["gates"]] == [
        "dimensional"
    ]
    assert (
        "0 block(s) run, 0 expecting no rows, 0 printed result(s) compared,"
        " 0 block(s) with neither, 1 token(s) checked, 0 skipped"
    ) in _readme_log(clean_run)
    assert (
        "1 block(s) run, 1 expecting no rows, 0 printed result(s) compared,"
        " 0 block(s) with neither, 1 token(s) checked, 1 skipped"
    ) in _readme_log(clean_run, "pages")
    assert "README the export wrote" in preamble(clean_run)


def test_readme_cell_in_a_world_without_a_readme(tmp_path: Path) -> None:
    """With no README in the world, the curated row still checks the one its
    export wrote: the cell is there, and the one token read is that README's."""
    write_world(
        tmp_path / "examples" / WORLD, {"dimensional.yaml": DESCRIBED_DIMENSIONAL}
    )

    run = run_runner(tmp_path, f"{WORLD}/dimensional")

    assert _gates(run, "dimensional")["readme"] == "PASS"
    assert (
        "0 block(s) run, 0 expecting no rows, 0 printed result(s) compared,"
        " 0 block(s) with neither, 1 token(s) checked, 0 skipped"
    ) in _readme_log(run)


def test_a_description_naming_an_unknown_column_makes_its_row_not_clean(
    tmp_path: Path,
) -> None:
    """A config's description naming a column its table lacks reaches the README
    the export writes: readme=FAIL, the row not clean, the token in the log."""
    config = DESCRIBED_DIMENSIONAL.replace("`dim_doctor.name`", "`dim_doctor.surname`")
    write_world(tmp_path / "examples" / WORLD, {"dimensional.yaml": config})

    run = run_runner(tmp_path, f"{WORLD}/dimensional")

    assert _gates(run, "dimensional")["readme"] == "FAIL"
    assert not_clean(run) == ["dimensional"]
    assert "unknown column dim_doctor.surname" in _readme_log(run)


def test_a_broken_readme_block_makes_its_row_not_clean(tmp_path: Path) -> None:
    """A dimensional block naming a column the export lacks: readme=FAIL, the
    row not clean, the cause named."""
    broken = BED_README.replace("WHERE name IS NULL", "WHERE specialty IS NULL")
    run = run_matrix(
        tmp_path, {"dimensional.yaml": CURATED_DIMENSIONAL, "README.md": broken}
    )

    assert _gates(run, "dimensional")["readme"] == "FAIL"
    (row,) = [r for r in run.rows if r["row"] == "dimensional"]
    assert row["clean"] == "no"
    assert "gate readme FAIL" in row["causes"]


#: A curated base config that publishes the doctors under the dimensional
#: table's name, with another column.
_BASE_WITH_THE_SAME_TABLE_NAME = """\
title: "The bed world: every record"
mode: base
base:
  rename:
    - table: records__doctor
      name: dim_doctor
      columns:
        prop__name: full_name
"""


@pytest.mark.parametrize(
    ("column", "cell"),
    [("name", "PASS"), ("full_name", "PASS"), ("surname", "FAIL")],
    ids=["dimensional-only", "base-only", "neither"],
)
def test_a_page_names_the_columns_of_any_export_of_its_world(
    tmp_path: Path, column: str, cell: str
) -> None:
    """Two exports share a table name with other columns: a page's name that one
    of them has is right on both rows, run alone too; one neither has is wrong."""
    page = f"`dim_doctor.{column}` is each doctor's name.\n"
    files = {
        "dimensional.yaml": CURATED_DIMENSIONAL,
        "base.yaml": _BASE_WITH_THE_SAME_TABLE_NAME,
        "README.md": page,
    }
    write_world(tmp_path / "examples" / WORLD, files)

    run = run_runner(tmp_path, f"{WORLD}/dimensional", f"{WORLD}/base")
    alone = run_runner(tmp_path, f"{WORLD}/base", work="alone")

    assert _gates(run, "dimensional")["readme"] == cell
    assert _gates(run, "base")["readme"] == cell
    assert _gates(alone, "base")["readme"] == cell


def test_a_written_readme_names_only_its_own_export_s_columns(tmp_path: Path) -> None:
    """A description naming a column only another export of the world has fails
    the row whose README carries it, and no other."""
    config = DESCRIBED_DIMENSIONAL.replace(
        "`dim_doctor.name`", "`dim_doctor.full_name`"
    )
    files = {
        "dimensional.yaml": config,
        "base.yaml": _BASE_WITH_THE_SAME_TABLE_NAME,
        "README.md": "# The bed world\n",
    }
    write_world(tmp_path / "examples" / WORLD, files)

    run = run_runner(tmp_path, f"{WORLD}/dimensional", f"{WORLD}/base")

    assert _gates(run, "dimensional")["readme"] == "FAIL"
    assert _gates(run, "base")["readme"] == "PASS"


@pytest.mark.parametrize(
    ("exit_code", "cell"), [(1, "FAIL"), (None, "timeout")], ids=["failed", "killed"]
)
def test_an_unfinished_export_is_not_read_for_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, exit_code: int | None, cell: str
) -> None:
    """A curated export that stops part-way leaves a file: the row reports it, and
    the next row does not take the file for a finished export."""
    world = write_world(
        tmp_path / "examples" / WORLD, {"base.yaml": _BASE_WITH_THE_SAME_TABLE_NAME}
    )
    work = tmp_path / "work"
    link = merge_gate.world_link(work, WORLD)
    link.parent.mkdir(parents=True)
    link.symlink_to(world)
    row = merge_gate.MatrixRow(WORLD, "dimensional", "curated", None, ())
    partial = work / WORLD / "names-base.duckdb"

    def stops(*_: object) -> tuple[int | None, float, float, str]:
        partial.write_bytes(b"partial")
        return exit_code, 0.1, 1.0, "madvise"

    monkeypatch.setattr(merge_gate, "measure", stops)
    for _ in range(2):
        found = merge_gate._export_curated(
            row, link / "bundle", ["base"], "names", work, [], 1.0
        )
        assert found == cell


# --- README check of the corrupted extract ------------------------------------

#: A curated corrupt config that blanks the bed world's one doctor name.
_NAMELESS_CORRUPT = """\
seed: 1
operations:
  - kind: null_cells
    name: nameless_doctor
    target:
      table: records__doctor
      columns: [prop__name]
    amount:
      count: 1
"""

#: A page whose one query answers differently on the clean and the corrupted
#: extract, and prints both answers.
_CORRUPTED_RESULT_README = """\
# The bed world

```sql
-- on the dimensional.yaml export
SELECT count(*) AS doctors, count(name) AS named FROM dim_doctor;
```

Result:

| doctors | named |
|---:|---:|
| 1 | 1 |

Result on the corrupted extract:

| doctors | named |
|---:|---:|
| 1 | 0 |
"""

#: The committed files of a world that prints a corrupted result.
_CORRUPTED_WORLD = {
    "dimensional.yaml": CURATED_DIMENSIONAL,
    "corrupt.yaml": _NAMELESS_CORRUPT,
    "README.md": _CORRUPTED_RESULT_README,
}


def _corrupt_row(tmp_path: Path, files: Mapping[str, str]) -> MatrixRun:
    """The bed world with committed `files`, its `corrupt` row run alone."""
    write_world(tmp_path / "examples" / WORLD, files)
    return run_runner(tmp_path, f"{WORLD}/corrupt")


def test_the_corrupted_result_caption_is_the_readme_check_s() -> None:
    """The line that gives a world's `corrupt` row its check is the caption
    `readme_sql.py` reads."""
    readme_sql = load_tool("tools/qa/readme_sql.py", "qa_readme_sql")

    assert merge_gate.CORRUPTED_RESULT_CAPTION == readme_sql.CORRUPTED_RESULT_CAPTION


def test_a_corrupt_row_compares_the_corrupted_results(tmp_path: Path) -> None:
    """The corrupted emit is exported through the curated config and the result
    printed for it is compared there: readme=PASS, one result compared, the
    clean run skipped. The preamble says when the row has the cell."""
    run = _corrupt_row(tmp_path, _CORRUPTED_WORLD)

    assert _gates(run, "corrupt") == {"readme": "PASS"}
    assert not_clean(run) == []
    log = tmp_path / "work" / WORLD / "logs" / "corrupt-readme.log"
    assert (
        "0 finding(s): 1 block(s) run, 0 expecting no rows,"
        " 1 printed result(s) compared, 0 block(s) with neither,"
        " 0 token(s) checked, 1 skipped (dataset not given)"
    ) in log.read_text(encoding="utf-8")
    assert (
        "A curated `corrupt` row has a readme cell only in a world with a page"
        " holding the line `Result on the corrupted extract:`"
    ) in preamble(run)


def test_a_wrong_corrupted_result_makes_the_corrupt_row_not_clean(
    tmp_path: Path,
) -> None:
    """One wrong digit in the corrupted result: readme=FAIL, the row's one
    cause."""
    wrong = _CORRUPTED_RESULT_README.replace("| 1 | 0 |", "| 1 | 1 |")

    run = _corrupt_row(tmp_path, {**_CORRUPTED_WORLD, "README.md": wrong})

    assert _gates(run, "corrupt") == {"readme": "FAIL"}
    assert [(r["row"], r["causes"]) for r in run.rows] == [
        ("corrupt", "gate readme FAIL")
    ]
    log = tmp_path / "work" / WORLD / "logs" / "corrupt-readme.log"
    assert "row 1, named: prints 1, the query returns 0" in log.read_text("utf-8")


def test_a_corrupt_row_without_a_corrupted_result_has_no_readme_cell(
    tmp_path: Path,
) -> None:
    """A world whose page prints no corrupted result exports nothing for its
    `corrupt` row, which keeps `-`."""
    run = _corrupt_row(tmp_path, {**_CORRUPTED_WORLD, "README.md": BED_README})

    assert [(r["row"], r["gates"], r["clean"]) for r in run.rows] == [
        ("corrupt", "-", "yes")
    ]
    assert not (tmp_path / "work" / WORLD / "corrupt-dimensional.duckdb").exists()


@pytest.mark.parametrize("indent", ["", "   "], ids=["top-level", "in-a-list-item"])
def test_a_corrupted_caption_gives_the_row_its_check_at_any_indent(
    tmp_path: Path, indent: str
) -> None:
    """A caption at a list item's indent is one `readme_sql.py` reads, so the
    row has its check; in a sentence it is no caption."""
    world = tmp_path / "examples" / WORLD
    world.mkdir(parents=True)
    link = merge_gate.world_link(tmp_path, WORLD)
    link.parent.mkdir(parents=True)
    link.symlink_to(world)
    row = merge_gate.MatrixRow(WORLD, "corrupt", "curated", world / "corrupt.yaml", ())
    caption = merge_gate.CORRUPTED_RESULT_CAPTION
    page = world / "README-overlay.md"

    page.write_text(f"See {caption}\n", encoding="utf-8")
    assert not merge_gate._checks_corrupted_readmes(row, tmp_path)
    page.write_text(f"1. Beds\n\n{indent}{caption}\n", encoding="utf-8")
    assert merge_gate._checks_corrupted_readmes(row, tmp_path)


def test_a_corrupted_export_that_fails_fails_the_readme_cell(tmp_path: Path) -> None:
    """A curated config the corrupted emit does not export through:
    readme=FAIL."""
    run = _corrupt_row(
        tmp_path, {**_CORRUPTED_WORLD, "dimensional.yaml": _FAILS_AT_LOAD}
    )

    assert _gates(run, "corrupt") == {"readme": "FAIL"}
    assert not_clean(run) == ["corrupt"]


def test_a_failed_corrupt_run_skips_its_readme_cell(tmp_path: Path) -> None:
    """A corrupt run that exits 1 leaves nothing to export: the cell is
    `skipped`, and the exit is the row's one cause."""
    run = _corrupt_row(
        tmp_path, {**_CORRUPTED_WORLD, "corrupt.yaml": _MISSING_TABLE_CORRUPT}
    )

    assert _gates(run, "corrupt") == {"readme": "skipped"}
    assert [r["causes"] for r in run.rows] == ["exit 1 (logs/corrupt.log)"]


def test_a_corrupted_export_past_the_step_bound_times_out_the_readme_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An export of the corrupted emit killed at the step bound: the cell reads
    `timeout`."""
    work = tmp_path / "work"
    world = write_world(tmp_path / "examples" / WORLD, _CORRUPTED_WORLD)
    link = merge_gate.world_link(work, WORLD)
    link.parent.mkdir(parents=True)
    link.symlink_to(world)
    row = merge_gate.MatrixRow(WORLD, "corrupt", "curated", world / "corrupt.yaml", ())
    monkeypatch.setattr(merge_gate, "measure", _fake_measure(None, ""))

    cell = merge_gate._corrupted_readme_check(row, work, [], merge_gate.STEP_TIMEOUT_S)

    assert cell == merge_gate.TIMED_OUT


#: A corrupt config and a page for `write_item_emit`'s world: one label blanked.
_ITEM_CORRUPT = """\
seed: 1
operations:
  - kind: null_cells
    name: nameless_item
    target:
      table: records__item
      columns: [prop__label]
    amount:
      count: 1
"""
_ITEM_README = """\
```sql
-- on the source.yaml export
SELECT count(*) AS items, count(label) AS labelled FROM item;
```

Result on the corrupted extract:

| items | labelled |
|---:|---:|
| 40 | 39 |
"""


def test_an_anchorless_corrupted_emit_is_exported_under_the_anchor(
    tmp_path: Path,
) -> None:
    """On an emit with no runtime anchor, the corrupted emit's source export runs
    under the anchor arguments the world's source row runs under: readme=PASS."""
    world = tmp_path / "examples" / "item"
    write_item_emit(world / "bundle")
    for name, text in {
        "source.yaml": ITEM_SOURCE_CONFIG,
        "corrupt.yaml": _ITEM_CORRUPT,
        "README.md": _ITEM_README,
    }.items():
        (world / name).write_text(text, encoding="utf-8")

    run = run_runner(tmp_path, "item/corrupt")

    assert _gates(run, "corrupt") == {"readme": "PASS"}
    assert run.exit_code == 0


_NUMBERED_README = """\
# The bed world

There are 3 doctors.
"""


def _page_numbers_row(tmp_path: Path, readme: str) -> MatrixRun:
    """The bed world with a curated warehouse, a page and a query file for it, its
    `page-numbers` row run alone."""
    write_world(
        tmp_path / "examples" / WORLD,
        {"dimensional.yaml": CURATED_DIMENSIONAL, "README.md": readme},
    )
    queries = tmp_path / "page-numbers"
    queries.mkdir()
    (queries / f"{WORLD}.sql").write_text(
        "-- @ README.md\n-- > There are {} doctors.\n"
        "SELECT count(*) FROM dimensional.dim_doctor;\n",
        encoding="utf-8",
    )
    return run_runner(
        tmp_path, f"{WORLD}/page-numbers", args=["--page-numbers", str(queries)]
    )


def test_a_page_figure_is_checked_on_the_rows_it_reads(tmp_path: Path) -> None:
    """The row runs after the rows whose outputs it reads, which it selects, and is
    clean when the page says what its query says."""
    run = _page_numbers_row(tmp_path, _NUMBERED_README.replace("3", "1"))

    assert [r["row"] for r in run.rows][-1] == "page-numbers"
    assert not_clean(run) == []
    assert run.rows[-1]["config"] == f"page-numbers/{WORLD}.sql"


def test_a_wrong_page_figure_makes_its_row_not_clean(tmp_path: Path) -> None:
    """The row's cause is its exit; its log names the figure."""
    run = _page_numbers_row(tmp_path, _NUMBERED_README.replace("3", "99"))

    assert not_clean(run) == ["page-numbers"]
    log = tmp_path / "work" / WORLD / "logs" / "page-numbers.log"
    assert "README.md:3: the page says 99" in log.read_text(encoding="utf-8")
