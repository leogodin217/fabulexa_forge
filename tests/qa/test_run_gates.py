"""The five QA gates (`tools/qa/run_gates.sh`: scd2, refs, trace, zero,
determinism) on DuckDB exports, decided by exit code and matrix.

Five runs, one test:
- `spanning`: the spanning fixture exported with
  `spanning_dimensional_config_text()` (filtered dimensions, FKs into them,
  the any-kind edge, `record_index` elections; no type-2 table).
- `init_proposal`: `generate_init_config`'s output, written unedited, over a
  test-local `write_emit` emit whose sim times are whole seconds in
  nanoseconds under a `runtime` anchor, so every type-2 window has a real
  length: a dimension type `member` (lifecycle `tier`, origins `listed` and
  `arrives:join`, a tracked author property `plan`) whose stub is type-2 over
  `plan` (its lifecycle columns are not proposed) and versions m01 twice, m01
  going `basic` -> `plus` at 20 s; a fact type
  `ticket` (lifecycle `service`, a constant fixed reference `member`); and an
  engine kind `engine__commitment` with a constant any-kind reference `about` (a
  commented stub).
- `base`: the spanning fixture exported with `mode: base`, gated with an
  expected-empty allowlist naming `engine__pairing` under `base:` (the
  spanning fixture holds no pairing record, so its table is empty).
- `source_init`: `generate_source_init_config`'s output over the spanning
  fixture, written unedited (one table per type and per engine kind plus the
  `versions` log), gated with an expected-empty allowlist naming `pairing`
  under `source:` (`engine__pairing`'s table, empty as in `base`).
- `source_split`: the spanning fixture under `keys: {customer:
  record_index}`, `customer` split by `origin` into `listed` /
  `arrives:signup` tables; `orders`; `decisions` over `engine__decision`
  with its `subject` / `subject_kind` pair; the `capacity__holders`
  junction; and a log of two disjoint `customer` sources split by `origin`
  plus `order`.

The scd2 cell reads `PASS(none-declared)` (gate exit 4) where the config
declares no type-2 table (every run but `init_proposal`). The refs cell reads
PASS on all five: the source and base runs' edges are in the companion
manifest `run_gates.sh` passes.

A sixth test plants an overlap in a Type-2 recipe dataset and expects the
scd2 cell to FAIL. A seventh exports an emit with no `runtime` anchor under
`--base-date` / `--timezone` and gates it with the same two flags: every
cell passes, scd2 and refs with nothing declared. An eighth gates a dataset
whose manifest is gone and expects the refs cell UNGATED.

Order: the bundle, then the config, then the DuckDB export, so no input is
newer than the dataset. The dimensional runs and `source_split` populate
every table, so they pass no `--expected-empty` allowlist.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.emit_rows import history_row, role_elements, structural_row
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import constant_property
from recipes._recipe_fixture import build_recipe_emit

from exporters.dimensional._spanning import spanning_dimensional_config_text
from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.reader import open_emit
from qa._gate_runs import (
    QA_TOOLS,
    export_to_duckdb,
    matrix_cells,
    run_gates_command,
    write_spanning_bundle,
)
from qa._matrix_worlds import ITEM_SOURCE_CONFIG, write_item_emit
from qa.test_scd2_windows import PLANT_OVERLAP, recipe_config_text

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

#: One second of sim time, in nanoseconds.
_S = 1_000_000_000

_GATES = ("scd2", "refs", "trace", "zero", "determinism")

_TIER = LifecycleDecl(
    name="tier",
    initial_state="bronze",
    states=(
        StateDecl("bronze"),
        StateDecl("silver"),
        StateDecl("closed", terminal=True, deactivates_record=False),
    ),
    roles=(),
)

_SERVICE = LifecycleDecl(
    name="service",
    initial_state="open",
    states=(
        StateDecl("open"),
        StateDecl("closed", terminal=True, deactivates_record=False),
    ),
    roles=(),
)


def _seconds_types() -> tuple[TypeDecl, ...]:
    """`member` (dimension, two origins, lifecycle, tracked `plan`) and
    `ticket` (fact)."""
    roles = {"roles__bound": role_elements(), "roles__output": role_elements()}
    member = TypeDecl(
        name="member",
        role="dimension",
        origins=(
            OriginDecl("listed", "listed"),
            OriginDecl("arrives:join", "arrives", name="join"),
        ),
        properties=(
            prop_column(
                "prop__plan", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
        ),
        lifecycles=("tier",),
        element_columns=roles,
    )
    ticket = TypeDecl(
        name="ticket",
        role="fact",
        origins=(OriginDecl("arrives:desk", "arrives", name="desk"),),
        properties=reference_columns(
            "member", "member", history_tracked=False, temporal_class="constant"
        ),
        lifecycles=("service",),
        element_columns=roles,
    )
    return (member, ticket)


def _seconds_engine_kinds() -> tuple[EngineKindDecl, ...]:
    """`engine__commitment`: a fact engine kind with an any-kind `about` reference."""
    return (
        EngineKindDecl(
            name="engine__commitment",
            role="fact",
            description="A note made about a member or a ticket",
            columns=(
                constant_property("text", "VARCHAR"),
                *any_kind_reference_columns(
                    "about",
                    ("member", "ticket"),
                    history_tracked=False,
                    temporal_class="constant",
                ),
            ),
        ),
    )


def _lifecycle_row(
    structural: dict[str, object], lifecycle: str, state: str, entered: int
) -> dict[str, object]:
    """A records row on its first run of `lifecycle`."""
    return {
        **structural,
        f"prop__state__{lifecycle}": state,
        f"prop__run__{lifecycle}": 1,
        f"prop__entered__{lifecycle}": entered,
    }


def _note_row(
    record_id: str, record_index: int, created: int, about: tuple[str, str, int]
) -> dict[str, object]:
    """One engine__commitment row; `about` is (kind, record_id, record_index)."""
    return {
        **structural_row(record_id, record_index, created, created, "engine", None),
        "prop__text": f"note {record_id}",
        "prop__about": about[1],
        "ref_kind__about": about[0],
        "ref_index__about": about[2],
    }


def _seconds_rows() -> dict[str, list[dict[str, object]]]:
    """Every records table and the history: m01 goes bronze -> silver and
    basic -> plus at 20 s; m02 is on `basic` from 10 s."""
    return {
        "records__member": [
            {
                **_lifecycle_row(
                    structural_row("m01", 0, 0, 20 * _S, "listed", None),
                    "tier",
                    "silver",
                    20 * _S,
                ),
                "prop__plan": "plus",
            },
            {
                **_lifecycle_row(
                    structural_row("m02", 1, 10 * _S, 10 * _S, "arrives:join", 0),
                    "tier",
                    "bronze",
                    10 * _S,
                ),
                "prop__plan": "basic",
            },
        ],
        "records__ticket": [
            {
                **_lifecycle_row(
                    structural_row("t01", 0, 5 * _S, 30 * _S, "arrives:desk", 0),
                    "service",
                    "closed",
                    30 * _S,
                ),
                "prop__member": "m01",
                "ref_index__member": 0,
            },
            {
                **_lifecycle_row(
                    structural_row("t02", 1, 15 * _S, 15 * _S, "arrives:desk", 1),
                    "service",
                    "open",
                    15 * _S,
                ),
                "prop__member": "m02",
                "ref_index__member": 1,
            },
        ],
        "records__engine__commitment": [
            _note_row("n01", 0, 25 * _S, ("member", "m01", 0)),
            _note_row("n02", 1, 30 * _S, ("ticket", "t01", 0)),
        ],
        "history": [
            history_row("member", "m01", "state__tier", 0, "bronze"),
            history_row("member", "m01", "run__tier", 0, "1"),
            history_row("member", "m01", "plan", 0, "basic"),
            history_row("member", "m01", "state__tier", 20 * _S, "silver"),
            history_row("member", "m01", "plan", 20 * _S, "plus"),
            history_row("member", "m02", "state__tier", 10 * _S, "bronze"),
            history_row("member", "m02", "run__tier", 10 * _S, "1"),
            history_row("member", "m02", "plan", 10 * _S, "basic"),
            history_row("ticket", "t01", "state__service", 5 * _S, "open"),
            history_row("ticket", "t01", "run__service", 5 * _S, "1"),
            history_row("ticket", "t01", "state__service", 30 * _S, "closed"),
            history_row("ticket", "t02", "state__service", 15 * _S, "open"),
            history_row("ticket", "t02", "run__service", 15 * _S, "1"),
        ],
    }


def write_seconds_bundle(dest: Path) -> Path:
    """Create `dest` and write the second-scale emit (module docstring) into it."""
    dest.mkdir()
    write_emit(
        dest,
        types=_seconds_types(),
        lifecycles=(_TIER, _SERVICE),
        engine_kinds=_seconds_engine_kinds(),
        rows=_seconds_rows(),
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100 * _S,
                "replication": "",
            },
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
        },
        defect=None,
    )
    return dest


def _init_proposal(bundle: Path) -> str:
    """`generate_init_config`'s output over `bundle`, unedited."""
    with open_emit(bundle) as emit:
        return generate_init_config(emit, lambda _notice: None)


def _source_init_proposal(bundle: Path) -> str:
    """`generate_source_init_config`'s output over `bundle`, unedited."""
    with open_emit(bundle) as emit:
        return generate_source_init_config(emit, lambda _notice: None)


def _assert_type2_versions(dataset: Path) -> None:
    """Some `scd: type2` table holds more than one version of some record."""
    with duckdb.connect(str(dataset), read_only=True) as con:
        tables = [row[0] for row in con.execute("SHOW TABLES").fetchall()]
        most = [
            con.execute(
                f'SELECT max(n) FROM (SELECT count(*) AS n FROM "{name}" GROUP BY id)'
            ).fetchone()
            for name in tables
            if {"id", "valid_from", "valid_to"}
            <= {row[0] for row in con.execute(f'DESCRIBE "{name}"').fetchall()}
        ]
    assert any(row is not None and row[0] > 1 for row in most), most


_BASE_CONFIG = "title: Test export\nmode: base\n"

_SOURCE_SPLIT_CONFIG = """
title: Test export
mode: source
keys:
  customer: record_index
source:
  tables:
    - name: listed_customers
      kind: customer
      where: {origin: listed}
    - name: signup_customers
      kind: customer
      where: {origin: "arrives:signup"}
    - name: orders
      kind: order
    - name: decisions
      kind: engine__decision
      columns: [prop__subject, ref_kind__subject]
    - name: holders
      membership: {kind: courier, property: capacity__holders}
  events:
    name: log
    sources:
      - kind: customer
        where: {origin: listed}
      - kind: customer
        where: {origin: "arrives:signup"}
      - kind: order
"""

_BASE_EXPECTED_EMPTY = """
base:
  engine__pairing: "the spanning fixture fires no pairing, so the kind has no record"
"""

_SOURCE_INIT_EXPECTED_EMPTY = """
source:
  pairing: "the spanning fixture fires no pairing, so the kind has no record"
"""

#: A run's (bundle, config, dataset, expected-empty allowlist or None).
_Run = tuple["Path", "Path", "Path", "Path | None"]


def _spanning_run(root: Path) -> _Run:
    """Run (a)."""
    bundle = write_spanning_bundle(root / "bundle")
    config, dataset = export_to_duckdb(bundle, spanning_dimensional_config_text(), root)
    return bundle, config, dataset, None


def _init_proposal_run(root: Path) -> _Run:
    """Run (b); its scd2 cell is not vacuous."""
    bundle = write_seconds_bundle(root / "bundle")
    config, dataset = export_to_duckdb(bundle, _init_proposal(bundle), root)
    _assert_type2_versions(dataset)
    return bundle, config, dataset, None


def _base_run(root: Path) -> _Run:
    """Run (c); `engine__pairing` is allowlisted as expected-empty."""
    bundle = write_spanning_bundle(root / "bundle")
    allowlist = root / "expected-empty.yaml"
    allowlist.write_text(_BASE_EXPECTED_EMPTY, encoding="utf-8")
    config, dataset = export_to_duckdb(bundle, _BASE_CONFIG, root)
    return bundle, config, dataset, allowlist


def _source_init_run(root: Path) -> _Run:
    """Run (d); `pairing` is allowlisted as expected-empty."""
    bundle = write_spanning_bundle(root / "bundle")
    allowlist = root / "expected-empty.yaml"
    allowlist.write_text(_SOURCE_INIT_EXPECTED_EMPTY, encoding="utf-8")
    config, dataset = export_to_duckdb(bundle, _source_init_proposal(bundle), root)
    return bundle, config, dataset, allowlist


def _source_split_run(root: Path) -> _Run:
    """Run (e)."""
    bundle = write_spanning_bundle(root / "bundle")
    config, dataset = export_to_duckdb(bundle, _SOURCE_SPLIT_CONFIG, root)
    return bundle, config, dataset, None


#: run_gates.sh's cell for a gate whose config declares nothing it checks.
_NONE_DECLARED = "PASS(none-declared)"


@pytest.mark.parametrize(
    ("build", "scd2"),
    [
        (_spanning_run, _NONE_DECLARED),
        (_init_proposal_run, "PASS"),
        (_base_run, _NONE_DECLARED),
        (_source_init_run, _NONE_DECLARED),
        (_source_split_run, _NONE_DECLARED),
    ],
    ids=["spanning", "init_proposal", "base", "source_init", "source_split"],
)
def test_five_gates_pass(
    tmp_path: Path, build: Callable[[Path], _Run], scd2: str
) -> None:
    """`run_gates.sh` exits 0 with every cell passing; the scd2 cell reads
    `PASS(none-declared)` where the config declares no type-2 table, and the
    refs cell PASS in every mode."""
    bundle, config, dataset, expected_empty = build(tmp_path)
    label = "gated"

    proc = subprocess.run(
        run_gates_command(bundle, config, dataset, label, expected_empty),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert matrix_cells(proc.stdout, label) == [
        scd2,
        *["PASS"] * (len(_GATES) - 1),
    ], proc.stdout


#: The anchor an emit with no `runtime` block is exported and gated under.
_BASE_DATE = "2024-01-01"
_TIMEZONE = "UTC"


def test_anchorless_dataset_gates_under_the_given_anchor(tmp_path: Path) -> None:
    """A source export of an emit with no runtime anchor, exported under
    `--base-date` / `--timezone` and gated with the same two flags: the
    determinism gate re-exports under them, so all five cells PASS."""
    bundle = write_item_emit(tmp_path / "bundle")
    config, dataset = export_to_duckdb(
        bundle,
        ITEM_SOURCE_CONFIG,
        tmp_path,
        datetime.fromisoformat(_BASE_DATE),
        _TIMEZONE,
    )
    label = "anchorless"

    proc = subprocess.run(
        run_gates_command(
            bundle,
            config,
            dataset,
            label,
            None,
            ("--base-date", _BASE_DATE, "--timezone", _TIMEZONE),
        ),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert matrix_cells(proc.stdout, label) == [
        _NONE_DECLARED,
        _NONE_DECLARED,
        *["PASS"] * (len(_GATES) - 2),
    ], proc.stdout


def test_dataset_without_its_manifest_is_ungated(tmp_path: Path) -> None:
    """With the companion manifest gone, the refs cell is UNGATED and the run
    exits 3: never a pass, nor a data defect."""
    bundle, config, dataset, expected_empty = _source_split_run(tmp_path)
    dataset.with_name("source-source-manifest.json").unlink()
    label = "unaccompanied"

    proc = subprocess.run(
        run_gates_command(bundle, config, dataset, label, expected_empty),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert matrix_cells(proc.stdout, label)[1] == "UNGATED", proc.stdout


def test_dataset_mode_scd2_fails_on_planted_overlap(tmp_path: Path) -> None:
    """`run_gates.sh --dataset` over the `dim-scd2-from-records` recipe export
    with an overlap planted in `dim_patient` (keyed `patient_id`): the scd2
    cell is FAIL and the run exits nonzero, so the config reaches the gate."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    build_recipe_emit(bundle)
    config, dataset = export_to_duckdb(
        bundle, recipe_config_text("dim-scd2-from-records"), tmp_path
    )
    with duckdb.connect(str(dataset)) as con:
        con.execute(PLANT_OVERLAP)
    label = "planted"

    proc = subprocess.run(
        run_gates_command(bundle, config, dataset, label, None),
        capture_output=True,
        text=True,
        check=False,
    )

    assert proc.returncode >= 1, proc.stdout + proc.stderr
    assert matrix_cells(proc.stdout, label)[0] == "FAIL", proc.stdout


def _run_gates(*argv: str) -> subprocess.CompletedProcess[str]:
    """`run_gates.sh` under `argv`, output captured."""
    return subprocess.run(
        ["bash", str(QA_TOOLS / "run_gates.sh"), *argv],
        capture_output=True,
        text=True,
        check=False,
    )


def test_anchor_flags_without_dataset_are_a_usage_error() -> None:
    """`--base-date` / `--timezone` with no `--dataset`: exit 2, naming the
    flags, before any example is gated."""
    proc = _run_gates("--base-date", _BASE_DATE, "--timezone", _TIMEZONE)

    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "given with --dataset only" in proc.stderr
    assert proc.stdout == ""


def test_dataset_mode_without_a_config_file_is_a_usage_error(tmp_path: Path) -> None:
    """`--dataset` naming a config file that does not exist: exit 2, naming it."""
    missing = tmp_path / "absent.yaml"

    proc = _run_gates(
        "--dataset",
        str(tmp_path / "absent.duckdb"),
        "--config",
        str(missing),
        "--bundle",
        str(tmp_path),
    )

    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert f"no config at {missing}" in proc.stderr
    assert proc.stdout == ""


def test_dataset_mode_without_a_bundle_sidecar_is_a_usage_error(
    tmp_path: Path,
) -> None:
    """`--dataset` naming a bundle directory with no `base.json`: exit 2,
    naming the missing sidecar."""
    config = tmp_path / "export.yaml"
    config.write_text(ITEM_SOURCE_CONFIG)

    proc = _run_gates(
        "--dataset",
        str(tmp_path / "absent.duckdb"),
        "--config",
        str(config),
        "--bundle",
        str(tmp_path),
    )

    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert f"no bundle at {tmp_path}/base.json" in proc.stderr
    assert proc.stdout == ""
