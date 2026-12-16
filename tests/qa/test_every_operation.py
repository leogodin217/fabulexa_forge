"""Tests for the every-operation generator, `tools/every_operation.py`.

On the bed world (records, history and membership tables) every one of the
thirteen operations finds a target, and forge itself is the judge of the
result: the written config loads and validates, and a real `corrupt` on it
passes its own self-check and declares each operation. On `write_item_emit`
(one records type, no membership table) `distort_intervals` has no target and
says why. Where an operation cannot land on its first eligible target (an
all-NULL column, an all-open membership table, a reference whose kind holds no
other record, a history of one-event series), the generator moves on or says
so. `drop_events` and `freeze_series` narrow `history` by property. Doses are
checked against the sidecar's census rows.
"""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import Defect
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.cli import cmd_corrupt
from fabulexa_forge.config.loader import load_corrupt_config
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.reader import open_emit
from fabulexa_forge.reader.emit import compute_sidecar_sha256
from fabulexa_forge.reader.sidecar import TableSpec
from qa._gate_runs import load_tool
from qa._matrix_worlds import write_item_emit, write_world

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import duckdb

every_operation = load_tool("tools/every_operation.py", "every_operation")


@pytest.fixture(scope="module")
def bed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bed world's bundle."""
    return write_world(tmp_path_factory.mktemp("bed"), {}) / "bundle"


@pytest.fixture(scope="module")
def item(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`write_item_emit`'s bundle."""
    return write_item_emit(tmp_path_factory.mktemp("item") / "bundle")


def _unlandable_first_targets(conn: duckdb.DuckDBPyConnection) -> None:
    """Empty the bed world's first eligible `null_cells` column
    (`records__admission.deactivated_at`, kept conformant by marking every
    admission active) and open every interval of its first membership table
    (`membership__team__capacity__holders`)."""
    conn.execute("UPDATE records__admission SET deactivated_at = NULL, active = TRUE")
    conn.execute("UPDATE membership__team__capacity__holders SET left_sim_time = NULL")


@pytest.fixture(scope="module")
def unlandable(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bed world with its first eligible `null_cells` column all NULL and
    its first membership table all open; later eligible targets keep values
    and closed intervals."""
    bundle = tmp_path_factory.mktemp("unlandable") / "bundle"
    build_recipe_emit(
        bundle, Defect("unlandable-first-targets", database=_unlandable_first_targets)
    )
    return bundle


def _write_config(emit: Path, out: Path) -> Path:
    """`every_operation.py EMIT OUT` run in process; asserts exit 0."""
    assert every_operation.main([str(emit), str(out)]) == 0
    return out


def test_bed_world_covers_every_operation(bed: Path) -> None:
    """Each of the thirteen operations, in OPERATIONS order, has a target."""
    mapping, coverage = every_operation.propose_every_operation(bed)

    assert len(every_operation.OPERATIONS) == 13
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


#: The item emit's `distort_intervals` reason: no eligible target, and the
#: validator's refusal of its first candidate.
_DISTORT_REASON = (
    "no eligible target; first refusal records__item: operation 0"
    " (distort_intervals): target must resolve to membership-category tables"
    " only; got 'records__item'"
)


def test_no_membership_table_reports_distort_intervals_ineligible(item: Path) -> None:
    """Without a membership table `distort_intervals` has no target and a
    reason; the config over the rest still validates."""
    mapping, coverage = every_operation.propose_every_operation(item)

    distort = next(c for c in coverage if c.operation == "distort_intervals")
    assert distort.target is None
    assert distort.reason == _DISTORT_REASON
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


@pytest.fixture(scope="module")
def unlandable_run(
    unlandable: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[dict[str, object], dict[str, int]]:
    """The `unlandable` world's generated config and, per rule, the defects
    a real `corrupt` on it declares."""
    work = tmp_path_factory.mktemp("unlandable-run")
    config = _write_config(unlandable, work / "every.yaml")
    out = work / "corrupted"
    assert cmd_corrupt(unlandable, config, out) == 0
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    declared: dict[str, int] = {}
    for defect in manifest["defects"]:
        declared[defect["rule"]] = declared.get(defect["rule"], 0) + 1
    mapping, _ = every_operation.propose_every_operation(unlandable)
    return mapping, declared


def _target(mapping: dict[str, object], operation: str) -> dict[str, object]:
    """The `target` block of `mapping`'s `every_<operation>` entry."""
    operations = mapping["operations"]
    assert isinstance(operations, list)
    entry = next(op for op in operations if op["kind"] == operation)
    target: dict[str, object] = entry["target"]
    return target


def test_null_cells_skips_an_all_null_first_column(
    unlandable_run: tuple[dict[str, object], dict[str, int]],
) -> None:
    """The first eligible `null_cells` column is all NULL: the config targets
    a populated column instead and `corrupt` declares a missing value."""
    mapping, declared = unlandable_run

    target = _target(mapping, "null_cells")
    assert (target["table"], target["columns"]) != (
        "records__admission",
        ["deactivated_at"],
    )
    assert declared.get("every_null_cells", 0) >= 1


def test_distort_intervals_skips_an_all_open_first_table(
    unlandable_run: tuple[dict[str, object], dict[str, int]],
) -> None:
    """The first eligible membership table holds only open intervals: the
    config targets one with closed intervals and `corrupt` declares a
    distorted interval."""
    mapping, declared = unlandable_run

    assert _target(mapping, "distort_intervals")["table"] != (
        "membership__team__capacity__holders"
    )
    assert declared.get("every_distort_intervals", 0) >= 1


def _open_every_interval(conn: duckdb.DuckDBPyConnection) -> None:
    """Open every interval of the bed world's three membership tables."""
    for table in (
        "membership__bed__capacity__holders",
        "membership__engine__queue__waiters",
        "membership__team__capacity__holders",
    ):
        conn.execute(f'UPDATE "{table}" SET left_sim_time = NULL')


def test_no_landing_target_keeps_the_first_and_says_so(
    tmp_path: Path,
) -> None:
    """Every membership interval is open: `distort_intervals` keeps its first
    eligible table and the header says no target can land there."""
    bundle = tmp_path / "bundle"
    build_recipe_emit(
        bundle, Defect("every-interval-open", database=_open_every_interval)
    )

    header = _write_config(bundle, tmp_path / "every.yaml").read_text(encoding="utf-8")

    assert (
        "#   distort_intervals: membership__team__capacity__holders"
        " -- no target where it can land; first eligible kept\n"
    ) in header


def test_config_names_the_emit_by_content_not_location(
    bed: Path, tmp_path: Path
) -> None:
    """The same bundle in two directories gives byte-identical configs whose
    header names the emit by its sidecar's digest, never by a path."""
    first = tmp_path / "first" / "bundle"
    second = tmp_path / "elsewhere" / "deeper" / "bundle"
    shutil.copytree(bed, first)
    shutil.copytree(bed, second)
    with open_emit(bed) as emit:
        digest = compute_sidecar_sha256(emit)

    one = _write_config(first, tmp_path / "one.yaml").read_bytes()
    two = _write_config(second, tmp_path / "two.yaml").read_bytes()

    assert one == two
    assert f"# emit: base.json sha256 {digest}\n".encode() in one
    assert str(tmp_path).encode() not in one


def test_written_header_names_an_ineligible_operation_and_its_reason(
    item: Path, tmp_path: Path
) -> None:
    """The written config's header lists an operation with no target as
    `ineligible -- <reason>`."""
    text = _write_config(item, tmp_path / "every.yaml").read_text(encoding="utf-8")

    assert f"#   distort_intervals: ineligible -- {_DISTORT_REASON}\n" in text


@pytest.mark.parametrize(
    ("category", "rows", "amount"),
    [
        pytest.param("fixed", 10_001, {"rate": 0.01}, id="history_over"),
        pytest.param("membership", 10_001, {"rate": 0.01}, id="membership_over"),
        pytest.param("membership", 10_000, {"count": 3}, id="membership_at"),
        pytest.param("records", 10_001, {"count": 3}, id="records_over"),
    ],
)
def test_dose_takes_a_rate_on_a_large_history_or_membership_table(
    category: str, rows: int, amount: dict[str, float | int]
) -> None:
    """A history or membership table over 10,000 rows takes a rate of 0.01;
    one at 10,000 rows, or a records table of any size, takes a count."""
    table = TableSpec("t", category, None, None, (), rows)

    assert every_operation.dose(table) == amount


def test_unreadable_emit_exits_1_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An emit directory that cannot be opened is a ReaderError: exit 1, an
    `ERROR:` line, no config written."""
    out = tmp_path / "every.yaml"

    code = every_operation.main([str(tmp_path / "no-emit"), str(out)])

    assert code == 1
    assert capsys.readouterr().err.startswith("ERROR: ")
    assert not out.exists()


def _column_units(
    emit_dir: Path, table: str, column: str, count: Callable[..., int]
) -> int:
    """`count` (`mispoint_units` or `mistype_units`) of `table`.`column` on the
    emit at `emit_dir`."""
    with open_emit(emit_dir) as emit:
        spec = next(t for t in emit.sidecar.tables() if t.name == table)
        col = next(c for c in spec.columns if c.name == column)
        return count(emit, spec, col)


@pytest.mark.parametrize(
    ("table", "column", "units"),
    [
        pytest.param("records__patient", "prop__doctor_id", 0, id="one_doctor"),
        pytest.param("records__patient", "prop__primary_staff_id", 2, id="two_staff"),
        pytest.param("records__bed", "prop__capacity__queue", 2, id="two_queues"),
        pytest.param(
            "membership__engine__queue__waiters",
            "member__subject__id",
            2,
            id="member_pair",
        ),
    ],
)
def test_mispoint_lands_only_where_a_donor_exists(
    bed: Path, table: str, column: str, units: int
) -> None:
    """A mis-point needs another real row of the cell's target kind: the bed
    world's two patients both name its one doctor, so `prop__doctor_id` holds
    two non-NULL cells and lands none; a kind of two records lands every cell,
    for a fixed reference and a membership `member__<f>__id` (its kind read
    from `member__<f>__kind`) alike."""
    count = every_operation.mispoint_units
    assert _column_units(bed, table, column, count) == units


def _dangle_one_reference_of_each_shape(conn: duckdb.DuckDBPyConnection) -> None:
    """Give one patient a doctor and one waiter a subject that do not exist."""
    conn.execute(
        "UPDATE records__patient SET prop__doctor_id = 'gone' WHERE record_id = 'p001'"
    )
    conn.execute(
        "UPDATE membership__engine__queue__waiters SET member__subject__id = 'gone'"
        " WHERE join_index = 0"
    )


@pytest.fixture(scope="module")
def dangled(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bed world with one unresolved cell in `prop__doctor_id` and one in
    the waiters' `member__subject__id`."""
    bundle = tmp_path_factory.mktemp("dangled") / "bundle"
    build_recipe_emit(
        bundle,
        Defect("one-dangle-each", database=_dangle_one_reference_of_each_shape),
    )
    return bundle


@pytest.mark.parametrize(
    ("world", "table", "column", "units"),
    [
        pytest.param("bed", "records__patient", "prop__doctor_id", 2, id="one_doctor"),
        pytest.param("dangled", "records__patient", "prop__doctor_id", 1, id="fixed"),
        pytest.param(
            "dangled",
            "membership__engine__queue__waiters",
            "member__subject__id",
            1,
            id="member_pair",
        ),
    ],
)
def test_mistype_lands_only_on_a_reference_that_resolves(
    world: str, table: str, column: str, units: int, request: pytest.FixtureRequest
) -> None:
    """A misspelling needs a reference that names a record, not a second one to
    name: both patients' one doctor lands two cells, and a cell whose id names
    no record lands none, for a fixed reference and a membership member alike."""
    emit: Path = request.getfixturevalue(world)
    assert _column_units(emit, table, column, every_operation.mistype_units) == units


def _one_event_per_series(conn: duckdb.DuckDBPyConnection) -> None:
    """Keep only the first event of every history series."""
    conn.execute(
        "DELETE FROM history WHERE rowid NOT IN (SELECT min(rowid) FROM history"
        " GROUP BY fork_path, kind, record_id, property)"
    )


def test_history_of_one_event_series_says_freeze_and_collide_cannot_land(
    tmp_path: Path,
) -> None:
    """Every history series holds one event: `freeze_series` has no series of
    two to freeze and `shift_sim_time` `collide` no earlier tick to collide
    onto, so both keep `history` and the header says they cannot land, while
    `drop_events` (any event lands) is listed plainly."""
    bundle = tmp_path / "bundle"
    build_recipe_emit(
        bundle, Defect("one-event-series", database=_one_event_per_series)
    )

    header = _write_config(bundle, tmp_path / "every.yaml").read_text(encoding="utf-8")

    cannot = " -- no target where it can land; first eligible kept\n"
    assert f"#   freeze_series: history{cannot}" in header
    assert f"#   shift_sim_time: history{cannot}" in header
    assert "#   drop_events: history\n" in header


def test_history_operations_narrow_by_the_most_logged_properties(
    bed: Path, tmp_path: Path
) -> None:
    """The bed world's `status` has the most history rows (7) and
    `capacity__queue` ties `capacity__units` for second (4), first by name:
    `drop_events` lists the two, `freeze_series` takes every property but
    `status`, and the run's defects stay inside each `where`."""
    mapping, _ = every_operation.propose_every_operation(bed)

    assert _target(mapping, "drop_events") == {
        "table": "history",
        "where": {"property": ["status", "capacity__queue"]},
    }
    assert _target(mapping, "freeze_series") == {
        "table": "history",
        "where": {"property": {"not_in": ["status"]}},
    }

    out = tmp_path / "corrupted"
    assert cmd_corrupt(bed, _write_config(bed, tmp_path / "every.yaml"), out) == 0
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    hit: dict[str, set[str]] = {
        "every_drop_events": set(),
        "every_freeze_series": set(),
    }
    for defect in manifest["defects"]:
        if defect["rule"] in hit:
            keys = dict(defect["location"]["row"]["keys"])
            hit[defect["rule"]].add(keys["property"])
    assert hit["every_drop_events"]
    assert hit["every_drop_events"] <= {"status", "capacity__queue"}
    assert hit["every_freeze_series"]
    assert "status" not in hit["every_freeze_series"]


def _only_status_changes(conn: duckdb.DuckDBPyConnection) -> None:
    """Keep only the first event of every history series but `status`'s."""
    conn.execute(
        "DELETE FROM history WHERE property <> 'status' AND rowid NOT IN"
        " (SELECT min(rowid) FROM history"
        " GROUP BY fork_path, kind, record_id, property)"
    )


def test_freeze_series_takes_no_where_when_one_property_holds_every_series(
    tmp_path: Path,
) -> None:
    """Only `status`, the most-logged property, has a series of two events:
    leaving it out would freeze nothing, so `freeze_series` takes the whole of
    `history` and can land."""
    bundle = tmp_path / "bundle"
    build_recipe_emit(
        bundle, Defect("only-status-changes", database=_only_status_changes)
    )

    mapping, coverage = every_operation.propose_every_operation(bundle)

    assert _target(mapping, "freeze_series") == {"table": "history"}
    assert next(c for c in coverage if c.operation == "freeze_series").reason is None


def _rate_dose(monkeypatch: pytest.MonkeyPatch, rate: float) -> None:
    """Dose every history and membership table, of any size, by `rate`."""
    monkeypatch.setattr(every_operation, "_RATE_ABOVE_ROWS", 0)
    monkeypatch.setattr(every_operation, "_RATE", rate)


_STATUS_AND_QUEUE = {"property": ["status", "capacity__queue"]}
_ALL_BUT_STATUS = {"property": {"not_in": ["status"]}}


@pytest.mark.parametrize(
    ("operation", "rate", "where"),
    [
        pytest.param("drop_events", 0.1, _STATUS_AND_QUEUE, id="drop_narrowed"),
        pytest.param("drop_events", 0.08, None, id="drop_whole"),
        pytest.param("freeze_series", 0.5, _ALL_BUT_STATUS, id="freeze_narrowed"),
        pytest.param("freeze_series", 0.4, None, id="freeze_whole"),
    ],
)
def test_rate_dose_narrows_only_where_it_draws_a_unit(
    bed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    rate: float,
    where: dict[str, object] | None,
) -> None:
    """A rate draws floor(rate * units). The bed world's two most-logged
    properties hold 11 of 21 history rows, and 2 of its 4 series of two events
    are not `status`'s: at the lower rate the narrowed population draws none
    and the whole of `history` one, so no `where` is taken. Either way `corrupt`
    declares a defect."""
    _rate_dose(monkeypatch, rate)
    with open_emit(bed) as emit:
        entry, coverage = every_operation.choose_target(emit, operation)

    assert entry["amount"] == {"rate": rate}
    assert entry["target"].get("where") == where
    assert coverage.reason is None
    config = tmp_path / "one.yaml"
    config.write_text(json.dumps(every_operation.config_mapping([entry])), "utf-8")
    out = tmp_path / "corrupted"
    assert cmd_corrupt(bed, config, out) == 0
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    assert manifest["defects"]


def test_freeze_series_says_a_rate_drawing_no_series_cannot_land(
    bed: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rate of 0.2 over all 4 series of two events draws none."""
    _rate_dose(monkeypatch, 0.2)
    with open_emit(bed) as emit:
        entry, coverage = every_operation.choose_target(emit, "freeze_series")

    assert entry["target"] == {"table": "history"}
    assert coverage.reason == "no target where it can land; first eligible kept"


def _dangle_every_records_reference(conn: duckdb.DuckDBPyConnection) -> None:
    """Leave no records reference that resolves; the membership members do."""
    for table, column in (
        ("records__patient", "prop__doctor_id"),
        ("records__patient", "prop__primary_staff_id"),
        ("records__patient", "prop__backup_staff_id"),
        ("records__bed", "prop__capacity__queue"),
        ("records__team", "prop__capacity__queue"),
    ):
        conn.execute(f"UPDATE {table} SET {column} = 'gone'")


@pytest.mark.parametrize(
    ("rate", "lands"),
    [pytest.param(0.4, True, id="draws_one"), pytest.param(0.3, False, id="none")],
)
def test_mistype_takes_a_rate_dosed_table_only_where_it_draws_a_cell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rate: float, lands: bool
) -> None:
    """Only membership members resolve, 3 in the largest table: a rate of 0.4
    draws one there, and one of 0.3 none in any, so the header says so."""
    bundle = tmp_path / "bundle"
    build_recipe_emit(
        bundle, Defect("records-dangle", database=_dangle_every_records_reference)
    )
    _rate_dose(monkeypatch, rate)
    with open_emit(bundle) as emit:
        _, coverage = every_operation.choose_target(emit, "mistype_reference")

    member = "membership__team__capacity__holders.member__subject__id"
    assert (coverage.target == member) is lands
    assert (coverage.reason is None) is lands


@pytest.mark.parametrize(
    ("operation", "enough", "short"),
    [
        pytest.param("null_cells", 0.4, 0.3, id="null_cells"),
        pytest.param("mutate_cells", 0.05, 0.04, id="mutate_cells"),
        pytest.param("dangle_reference", 0.4, 0.3, id="dangle_reference"),
        pytest.param("mispoint_reference", 0.4, 0.3, id="mispoint_reference"),
        pytest.param("shift_sim_time", 0.25, 0.15, id="shift_sim_time"),
        pytest.param("distort_intervals", 0.5, 0.4, id="distort_intervals"),
    ],
)
def test_rate_dose_lands_only_where_it_draws_a_unit(
    bed: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    operation: str,
    enough: float,
    short: float,
) -> None:
    """Every table dosed by rate. The most units a target holds: 3 non-NULL or
    mis-pointable cells of a column, `history`'s 21 values, 5 events with an
    earlier tick, 2 closed intervals. At the higher rate that target draws one,
    and `corrupt` declares a defect; at the lower one no target draws any,
    though each holds a unit, and the coverage says so."""
    dosed: dict[str, float] = {}
    monkeypatch.setattr(every_operation, "dose", lambda table: dict(dosed))
    with open_emit(bed) as emit:
        dosed["rate"] = short
        _, cannot = every_operation.choose_target(emit, operation)
        dosed["rate"] = enough
        entry, can = every_operation.choose_target(emit, operation)

    assert cannot.reason == "no target where it can land; first eligible kept"
    assert can.reason is None
    config = tmp_path / "one.yaml"
    config.write_text(json.dumps(every_operation.config_mapping([entry])), "utf-8")
    out = tmp_path / "corrupted"
    assert cmd_corrupt(bed, config, out) == 0
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    assert manifest["defects"]
