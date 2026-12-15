"""Tests for the SCD-2 window gate, `tools/qa/scd2_windows.py`.

The gate is a data-only script (duckdb + yaml + stdlib; never imports
`fabulexa_forge`); its `main` runs in-process (`qa._gate_runs.run_gate`) over
`<config.yaml> <dataset.duckdb>`, judged on its exit code and JSON report.

Datasets are DuckDB exports of the recipe configs `dim-scd2-from-records`
(`dim_patient` keyed `[patient_id, valid_from]`, TIMESTAMP windows) and
`dim-scd2-date-window` (the same table under the `as: date` election) over the
recipe fixture (`recipes._recipe_fixture`). p001 has three status versions
(at 1, 2 and 3 days), p002 one open version. A negative case plants its defect
in a copy of an exported dataset, never in the bundle.
"""

from __future__ import annotations

import shutil
from datetime import date
from typing import TYPE_CHECKING

import duckdb
import pytest
from recipes._recipe_fixture import build_recipe_emit

from qa._gate_runs import REPO_ROOT, export_to_duckdb, run_gate

if TYPE_CHECKING:
    from pathlib import Path

_GATE = "scd2_windows.py"

_RECIPES = REPO_ROOT / "examples" / "recipes"


def recipe_config_text(recipe: str) -> str:
    """The `examples/recipes/<recipe>/config.yaml` text."""
    return (_RECIPES / recipe / "config.yaml").read_text(encoding="utf-8")


def export_recipe_config(
    bundle: Path, config_text: str, root: Path
) -> tuple[Path, Path]:
    """Export `config_text` from `bundle` into the new directory `root`;
    return (config path, dataset path)."""
    root.mkdir()
    return export_to_duckdb(bundle, config_text, root)


def plant(dataset: Path, copy: Path, *statements: str) -> Path:
    """Copy `dataset` to `copy` and run `statements` on the copy."""
    shutil.copyfile(dataset, copy)
    with duckdb.connect(str(copy)) as con:
        for statement in statements:
            con.execute(statement)
    return copy


#: p001's first (closed) version ends 12 hours after its second begins.
PLANT_OVERLAP = (
    "UPDATE dim_patient SET valid_to = valid_to + INTERVAL 12 HOUR"
    " WHERE patient_id = 'p001'"
    " AND valid_from = (SELECT min(valid_from) FROM dim_patient"
    " WHERE patient_id = 'p001')"
)


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe fixture emit."""
    dest = tmp_path_factory.mktemp("recipe_emit")
    build_recipe_emit(dest)
    return dest


@pytest.fixture(scope="module")
def records_export(
    bundle: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, Path]:
    """(config, dataset) of the `dim-scd2-from-records` export."""
    root = tmp_path_factory.mktemp("records") / "export"
    return export_recipe_config(
        bundle, recipe_config_text("dim-scd2-from-records"), root
    )


@pytest.fixture(scope="module")
def date_export(
    bundle: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, Path]:
    """(config, dataset) of the `dim-scd2-date-window` export."""
    root = tmp_path_factory.mktemp("date") / "export"
    return export_recipe_config(
        bundle, recipe_config_text("dim-scd2-date-window"), root
    )


def _result(report: dict[str, object]) -> dict[str, object]:
    """The report's one per-table result."""
    results = report["results"]
    assert isinstance(results, list)
    (result,) = results
    assert isinstance(result, dict)
    return result


def test_domain_named_type2_dim_is_checked(records_export: tuple[Path, Path]) -> None:
    """A Type-2 dim keyed `patient_id` (no `id` column) is checked and sane."""
    config, dataset = records_export
    code, report = run_gate(_GATE, config, dataset)
    assert code == 0, report
    assert report["scd2_tables_declared"] == ["dim_patient"]
    assert report["scd2_tables_checked"] == ["dim_patient"]
    result = _result(report)
    assert (result["entity_key"], result["valid_from"], result["valid_to"]) == (
        ["patient_id"],
        "valid_from",
        "valid_to",
    )
    assert result["date_grain"] is False


#: The open version written as a far-future sentinel instead of NULL.
PLANT_SENTINEL = (
    "UPDATE dim_patient SET valid_to = TIMESTAMP '9999-12-31 00:00:00'"
    " WHERE valid_to IS NULL"
)

#: p001's first (closed) version given the sentinel too: two open versions.
PLANT_SECOND_SENTINEL = (
    "UPDATE dim_patient SET valid_to = TIMESTAMP '9999-12-31 00:00:00'"
    " WHERE patient_id = 'p001'"
    " AND valid_from = (SELECT min(valid_from) FROM dim_patient"
    " WHERE patient_id = 'p001')"
)


def test_sentinel_open_rows_are_detected_from_the_data(
    records_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """With no NULL valid_to in the table, the open version is the one at the
    column's maximum (the sentinel convention, read from the data): one per
    key passes; a second sentinel row on p001 fails as two open versions."""
    config, dataset = records_export
    sentinel = plant(dataset, tmp_path / "sentinel.duckdb", PLANT_SENTINEL)
    code, report = run_gate(_GATE, config, sentinel)
    assert code == 0, report
    result = _result(report)
    assert (result["open_convention"], result["open_sentinel"]) == (
        "sentinel",
        "9999-12-31 00:00:00",
    )

    twice = plant(sentinel, tmp_path / "twice.duckdb", PLANT_SECOND_SENTINEL)
    code, report = run_gate(_GATE, config, twice)
    assert code == 1, report
    violations = _result(report)["open_row_violations"]
    assert isinstance(violations, dict)
    assert violations["multi_open_keys"] == 1
    assert violations["sample"] == [{"key": {"patient_id": "p001"}, "n_open": 2}]


def test_planted_overlap_fails(
    records_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """A closed version's valid_to moved past the next valid_from: exit 1,
    the overlap sample names the entity key."""
    config, dataset = records_export
    copy = plant(dataset, tmp_path / "overlap.duckdb", PLANT_OVERLAP)
    code, report = run_gate(_GATE, config, copy)
    assert code == 1, report
    overlaps = _result(report)["overlaps"]
    assert isinstance(overlaps, dict)
    assert overlaps["count"] >= 1
    assert overlaps["sample"][0]["key"] == {"patient_id": "p001"}


def test_inverted_window_fails(
    records_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """valid_from > valid_to planted on p001's first version: exit 1."""
    config, dataset = records_export
    copy = plant(
        dataset,
        tmp_path / "inverted.duckdb",
        "UPDATE dim_patient SET valid_to = valid_from - INTERVAL 1 HOUR"
        " WHERE patient_id = 'p001'"
        " AND valid_from = (SELECT min(valid_from) FROM dim_patient"
        " WHERE patient_id = 'p001')",
    )
    code, report = run_gate(_GATE, config, copy)
    assert code == 1, report
    inverted = _result(report)["inverted_intervals"]
    assert isinstance(inverted, dict)
    assert inverted["count"] == 1


def test_two_open_versions_fail(
    records_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """A closed version's valid_to set NULL: p001 has two open versions."""
    config, dataset = records_export
    copy = plant(
        dataset,
        tmp_path / "two_open.duckdb",
        "UPDATE dim_patient SET valid_to = NULL"
        " WHERE patient_id = 'p001'"
        " AND valid_from = (SELECT min(valid_from) FROM dim_patient"
        " WHERE patient_id = 'p001')",
    )
    code, report = run_gate(_GATE, config, copy)
    assert code == 1, report
    violations = _result(report)["open_row_violations"]
    assert isinstance(violations, dict)
    assert violations["multi_open_keys"] == 1


#: The date-window export's p001 versions start on these days.
_P001_DAYS = (date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4))


def test_date_election_collapsed_versions_pass(
    date_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """Under `as: date`, a same-day version (valid_from = valid_to) is sane.

    The recipe fixture versions p001 on whole days, so no version collapses;
    a copy plants one: p001's second version closes the day it opens, and the
    third opens that day too.
    """
    config, dataset = date_export
    _, second, third = _P001_DAYS
    copy = plant(
        dataset,
        tmp_path / "collapsed.duckdb",
        f"UPDATE dim_patient SET valid_to = DATE '{second}'"
        f" WHERE patient_id = 'p001' AND valid_from = DATE '{second}'",
        f"UPDATE dim_patient SET valid_from = DATE '{second}'"
        f" WHERE patient_id = 'p001' AND valid_from = DATE '{third}'",
    )
    with duckdb.connect(str(copy), read_only=True) as con:
        collapsed = con.execute(
            "SELECT count(*) FROM dim_patient WHERE valid_from = valid_to"
        ).fetchone()
    assert collapsed == (1,)
    code, report = run_gate(_GATE, config, copy)
    assert code == 0, report
    assert _result(report)["date_grain"] is True


def test_date_election_still_catches_inversion(
    date_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """Under `as: date`, valid_from > valid_to still fails."""
    config, dataset = date_export
    first, second, _ = _P001_DAYS
    copy = plant(
        dataset,
        tmp_path / "date_inverted.duckdb",
        f"UPDATE dim_patient SET valid_to = DATE '{first}'"
        f" WHERE patient_id = 'p001' AND valid_from = DATE '{second}'",
    )
    code, report = run_gate(_GATE, config, copy)
    assert code == 1, report
    inverted = _result(report)["inverted_intervals"]
    assert isinstance(inverted, dict)
    assert inverted["count"] == 1


def test_declared_type2_table_absent_is_ungated(
    records_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """A config declaring a Type-2 table the dataset lacks: exit 3, and
    `unchecked` names it."""
    _, dataset = records_export
    config = tmp_path / "ghost.yaml"
    config.write_text(
        recipe_config_text("dim-scd2-from-records").replace(
            "name: dim_patient", "name: dim_ghost"
        ),
        encoding="utf-8",
    )
    code, report = run_gate(_GATE, config, dataset)
    assert code == 3, report
    assert report["scd2_tables_declared"] == ["dim_ghost"]
    assert report["scd2_tables_checked"] == []
    unchecked = report["unchecked"]
    assert isinstance(unchecked, dict)
    assert "absent" in unchecked["dim_ghost"]


def test_renamed_window_columns_are_checked(bundle: Path, tmp_path: Path) -> None:
    """Window columns named `effective_from` / `effective_to` are found from
    the config and checked."""
    text = (
        recipe_config_text("dim-scd2-from-records")
        .replace("[patient_id, valid_from]", "[patient_id, effective_from]")
        .replace("- name: valid_from", "- name: effective_from")
        .replace("- name: valid_to", "- name: effective_to")
    )
    config, dataset = export_recipe_config(bundle, text, tmp_path / "renamed")
    code, report = run_gate(_GATE, config, dataset)
    assert code == 0, report
    assert report["scd2_tables_checked"] == ["dim_patient"]
    result = _result(report)
    assert (result["valid_from"], result["valid_to"]) == (
        "effective_from",
        "effective_to",
    )


def test_type2_without_valid_to_is_ungated(bundle: Path, tmp_path: Path) -> None:
    """The model lets a Type-2 table omit its valid_to column (Scd2NeedsHistory
    requires only valid_from in `key`); such a table exports but cannot be
    window-checked: exit 3, never PASS."""
    text = recipe_config_text("dim-scd2-from-records").replace(
        """        - name: valid_to
          derived:
            scd_window: valid_to
""",
        "",
    )
    assert "scd_window: valid_to" not in text
    config, dataset = export_recipe_config(bundle, text, tmp_path / "no_valid_to")
    code, report = run_gate(_GATE, config, dataset)
    assert code == 3, report
    unchecked = report["unchecked"]
    assert isinstance(unchecked, dict)
    assert "valid_to" in unchecked["dim_patient"]


def test_config_without_type2_tables_exits_nothing_declared(
    bundle: Path, tmp_path: Path
) -> None:
    """A base config and its export declare no Type-2 table: exit 4, nothing
    declared, never 0 (a pass with nothing behind it)."""
    config, dataset = export_recipe_config(
        bundle, "title: Test export\nmode: base\n", tmp_path / "base"
    )
    code, report = run_gate(_GATE, config, dataset)
    assert code == 4, report
    assert report["scd2_tables_declared"] == []
    assert report["scd2_tables_checked"] == []


@pytest.mark.parametrize("content", [None, "mode: [unclosed\n"])
def test_unreadable_config_is_ungated(
    records_export: tuple[Path, Path], tmp_path: Path, content: str | None
) -> None:
    """A config that is absent or not YAML: exit 3."""
    _, dataset = records_export
    config = tmp_path / "config.yaml"
    if content is not None:
        config.write_text(content, encoding="utf-8")
    code, report = run_gate(_GATE, config, dataset)
    assert code == 3, report
    assert report["gated"] is False
    assert "config" in str(report["reason"])


def test_malformed_type2_declaration_is_ungated(
    records_export: tuple[Path, Path], tmp_path: Path
) -> None:
    """Valid YAML whose Type-2 table lacks `key`: exit 3 with a reason naming
    the missing key, never a traceback."""
    _, dataset = records_export
    text = recipe_config_text("dim-scd2-from-records").replace(
        "      key: [patient_id, valid_from]\n", ""
    )
    assert "key:" not in text
    config = tmp_path / "no_key.yaml"
    config.write_text(text, encoding="utf-8")
    code, report = run_gate(_GATE, config, dataset)
    assert code == 3, report
    assert report["gated"] is False
    assert "missing `key`" in str(report["reason"])
