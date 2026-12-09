"""Tests for the every-operation generator, `tools/every_operation.py`.

On the bed world (records, history and membership tables) every one of the
twelve operations finds a target, and forge itself is the judge of the
result: the written config loads and validates, and a real `corrupt` on it
passes its own self-check and declares each operation. On `write_item_emit`
(one records type, no membership table) `distort_intervals` has no target and
says why. Doses are checked against the sidecar's census rows.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from fabulexa_forge.cli import cmd_corrupt
from fabulexa_forge.config.loader import load_corrupt_config
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.reader import open_emit
from qa._matrix_worlds import load_tool, write_item_emit, write_world

if TYPE_CHECKING:
    from pathlib import Path

every_operation = load_tool("tools/every_operation.py", "every_operation")


@pytest.fixture(scope="module")
def bed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bed world's bundle."""
    return write_world(tmp_path_factory.mktemp("bed"), {}) / "bundle"


@pytest.fixture(scope="module")
def item(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`write_item_emit`'s bundle."""
    return write_item_emit(tmp_path_factory.mktemp("item") / "bundle")


def _write_config(emit: Path, out: Path) -> Path:
    """`every_operation.py EMIT OUT` run in process; asserts exit 0."""
    assert every_operation.main([str(emit), str(out)]) == 0
    return out


def test_bed_world_covers_every_operation(bed: Path) -> None:
    """Each of the twelve operations, in OPERATIONS order, has a target."""
    mapping, coverage = every_operation.propose_every_operation(bed)

    assert len(every_operation.OPERATIONS) == 12
    assert [c.operation for c in coverage] == list(every_operation.OPERATIONS)
    assert [c for c in coverage if c.target is None or c.reason is not None] == []
    assert [op["name"] for op in mapping["operations"]] == [
        f"every_{op}" for op in every_operation.OPERATIONS
    ]
    assert mapping["seed"] == every_operation.SEED


def test_written_config_loads_validates_and_corrupts(bed: Path, tmp_path: Path) -> None:
    """The written config passes `load_corrupt_config` and
    `validate_corrupt_config`; a real `corrupt` exits 0 and `defects.json`
    names at least one defect per operation."""
    config = _write_config(bed, tmp_path / "every.yaml")
    with open_emit(bed) as emit:
        validate_corrupt_config(load_corrupt_config(config), emit.sidecar)

    out = tmp_path / "corrupted"
    assert cmd_corrupt(bed, config, out) == 0

    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    rules = {defect["rule"] for defect in manifest["defects"]}
    missing = {f"every_{op}" for op in every_operation.OPERATIONS} - rules
    assert missing == set()


def test_two_calls_write_identical_yaml(bed: Path, tmp_path: Path) -> None:
    """The config is a pure function of the sidecar: two runs, same bytes."""
    first = _write_config(bed, tmp_path / "first.yaml").read_bytes()
    second = _write_config(bed, tmp_path / "second.yaml").read_bytes()

    assert first == second


def test_no_membership_table_reports_distort_intervals_ineligible(item: Path) -> None:
    """Without a membership table `distort_intervals` has no target and a
    reason; the config over the rest still validates."""
    mapping, coverage = every_operation.propose_every_operation(item)

    distort = next(c for c in coverage if c.operation == "distort_intervals")
    assert distort.target is None
    assert distort.reason
    assert "every_distort_intervals" not in {op["name"] for op in mapping["operations"]}
    with open_emit(item) as emit:
        validate_corrupt_config(CorruptConfig.model_validate(mapping), emit.sidecar)


@pytest.mark.parametrize("world", ["bed", "item"])
def test_no_count_exceeds_five_percent_of_census_rows(
    world: str, request: pytest.FixtureRequest
) -> None:
    """Every count is at most 3 and at most 5 % of its table's census rows
    (at least 1); no table here takes a rate."""
    emit: Path = request.getfixturevalue(world)
    mapping, _ = every_operation.propose_every_operation(emit)
    with open_emit(emit) as opened:
        rows = {table.name: table.rows for table in opened.sidecar.tables()}

    doses = [
        (op["target"]["table"], op["amount"])
        for op in mapping["operations"]
        if "amount" in op
    ]
    assert doses
    over = [
        (table, amount)
        for table, amount in doses
        if not 1 <= amount["count"] <= min(3, max(1, rows[table] * 5 // 100))
    ]
    assert over == []
