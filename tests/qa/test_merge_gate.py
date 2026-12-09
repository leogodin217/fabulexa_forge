"""Tests for the matrix runner, `tools/merge_gate.py`.

Each matrix case runs the real runner and CLI as subprocesses over a temp
examples root holding the bed world beside its committed configs, with no
wrap. One clean full-matrix run is shared by the cases that only read it;
each injected fault takes a run of its own and must make exactly its row not
clean. Planning and measuring are exercised in process.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from qa._matrix_worlds import (
    CURATED_DIMENSIONAL,
    ITEM_SOURCE_CONFIG,
    load_tool,
    write_item_emit,
    write_world,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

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


def run_runner(root: Path, *only: str) -> MatrixRun:
    """`merge_gate.py` (no wrap) over the worlds under `root / "examples"`,
    into `root / "work"` and `root / "report"`, selecting `only`."""
    report = root / "report"
    proc = subprocess.run(
        [sys.executable, str(merge_gate.__file__), "--work", str(root / "work")]
        + ["--report", str(report), "--examples", str(root / "examples")]
        + [arg for name in only for arg in ("--only", name)],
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


@pytest.fixture(scope="module")
def clean_run(tmp_path_factory: pytest.TempPathFactory) -> MatrixRun:
    """The full matrix on the bed world with one curated dimensional config."""
    root = tmp_path_factory.mktemp("matrix")
    return run_matrix(root, {"dimensional.yaml": CURATED_DIMENSIONAL})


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

    code, peak, thp = merge_gate.measure(
        [sys.executable, "-c", allocate], [], tmp_path / "measure.log"
    )

    assert code == 0
    assert peak >= 0.29
    assert thp in {"always", "madvise", "never"}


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
    assert "coverage: 12/12" in every_op["notes"]


def test_corrupted_source_records_scd2_and_refs_as_info(clean_run: MatrixRun) -> None:
    """On `corrupted-source` the scd2 and refs cells are `info:`; trace,
    zero and determinism are counted cells."""
    row = next(r for r in clean_run.rows if r["row"] == "corrupted-source")
    cells = dict(cell.split("=", 1) for cell in row["gates"].split())

    assert cells["scd2"].startswith("info:")
    assert cells["refs"].startswith("info:")
    assert [g for g in ("trace", "zero", "determinism") if cells[g] != "PASS"] == []


def _corrupted_source_result(gates: dict[str, str]) -> object:
    """A clean-run `corrupted-source` result carrying `gates`."""
    row = merge_gate.MatrixRow(WORLD, "corrupted-source", "init", None, ())
    return merge_gate.RowResult(
        row=row,
        exit_code=0,
        peak_gib=0.1,
        gates_peak_gib=0.1,
        thp="madvise",
        gates=gates,
        label=None,
        profile=None,
        notes=(),
    )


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

#: A curated dimensional config with a table whose filter matches no record.
_MATCHES_NOTHING = (
    CURATED_DIMENSIONAL
    + """\
    - name: dim_surgeon
      role: dim
      scd: type1
      source:
        grain: records
        kind: staff
        filter:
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

    result = merge_gate.run_row(row, work, tmp_path / "report", [], 0.001)

    assert result.exit_code == 0
    assert not merge_gate.clean(result, 0.001)
    assert [c.split(" peak ")[0] for c in merge_gate.causes(result, 0.001)] == ["run"]
