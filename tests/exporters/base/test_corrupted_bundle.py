"""Base export of a bundle `corrupt` marked (Decision 25).

On a marked bundle (`base.json` carries `forge_corruption`) a `rename[].columns`,
`rename[].descriptions` or `render[].render` key the bundle lacks is one
`column-absent-from-corrupted-bundle` notice and its entry is dropped; the rest
of the map applies. Base carries what the bundle holds: a renamed column under
the bundle's spelling, its cells verbatim (claim 52), and `history`'s rows stay
under the old property. On the same bundle with the marker removed, and on a
misspelt key over the clean bed world, base raises exactly today's error
(claim 50); today's text was probed on the sprint's start commit.

Bundles come from `_corrupted_bundles` (real `corrupt` runs).
"""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.notices import RecordingNoticeSink
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from exporters._corrupted_bundles import (
    BED_DRIFTS,
    SPANNING_DRIFTS,
    unmarked_copy,
    write_drifted_bundle,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    Notice,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_NOTICE_TEXT = (
    "table '{table}': column '{column}' is named by {site} but is absent from"
    " this corrupted bundle (base.json carries forge_corruption: a corrupt run"
    " dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice message, verbatim."""

_ENTRY_DROPPED = "the entry is dropped; the rest of the map applies"

_LOYALTY = "customer_loyalty_renamed"
_RENAMED_FROM = "prop__state__loyalty"
_RENAMED_TO = "prop__state__loyalty_drifted"
"""The loyalty-rename bundle's drift: `records__customer.prop__state__loyalty`
renamed to `prop__state__loyalty_drifted`."""

_NAME_DROPPED = "patient_name_dropped"

_DRIP_WINDOWS = ((0, 40), (40, 80), (80, 120))
"""Three consecutive drip windows over the spanning tape (`slice_at` 100):
only the last reaches the tape's end."""

_RENAME_AND_RENDER = """
title: Test export
mode: base
base:
  rename:
    - table: records__{kind}
      columns: {{{column}: renamed}}
      descriptions: {{{column}: "The vanished column."}}
  render:
    - table: records__{kind}
      render:
        {column}: {{date_parse: "%Y-%m-%d"}}
"""
"""A base config whose `rename` (`columns`, `descriptions`) and `render`
entries name `{column}` of `records__{kind}`."""

_RENAME_ONLY = """
title: Test export
mode: base
base:
  rename:
    - table: records__{kind}
      columns: {{{column}: renamed}}
      descriptions: {{{column}: "The vanished column."}}
"""
"""A base config whose `rename` `columns` and `descriptions` name `{column}`."""


_SITES = (("rename", "columns"), ("rename", "descriptions"), ("render", "render"))
"""The base sites of `_RENAME_AND_RENDER`, in notice order."""

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def loyalty_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture's loyalty-rename bundle."""
    root = tmp_path_factory.mktemp("loyalty")
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    return write_drifted_bundle(clean, SPANNING_DRIFTS[_LOYALTY], root / _LOYALTY)


@pytest.fixture(scope="module")
def bed_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean bed world (`clean`) and its name-dropped bundle."""
    root = tmp_path_factory.mktemp("bed")
    clean = root / "clean"
    clean.mkdir()
    build_recipe_emit(clean)
    dropped = write_drifted_bundle(
        clean, BED_DRIFTS[_NAME_DROPPED], root / _NAME_DROPPED
    )
    return {"clean": clean, _NAME_DROPPED: dropped}


@pytest.fixture(scope="module")
def loyalty_default_export(
    loyalty_bundle: Path, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """The default base export (`mode: base`, no entries) of the loyalty-rename
    bundle, CSV."""
    out = tmp_path_factory.mktemp("loyalty_default")
    _export(loyalty_bundle, ExportConfig(title="Test export", mode="base"), out)
    return out


@pytest.fixture(scope="module")
def unmarked(loyalty_bundle: Path, bed_bundles: dict[str, Path]) -> dict[str, Path]:
    """Bundle name -> its unmarked copy, for each drifted bundle."""
    return {
        _LOYALTY: unmarked_copy(loyalty_bundle),
        _NAME_DROPPED: unmarked_copy(bed_bundles[_NAME_DROPPED]),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _todays_error(kind: str, column: str) -> tuple[str, str]:
    """Today's (exception class, message) for a base `rename` / `render` key
    `records__<kind>` lacks."""
    return (
        "BaseRenameUnresolved",
        f"table 'records__{kind}': column '{column}' is not a state-at or key"
        " column identity this emit produces",
    )


def _config(template: str, kind: str, column: str) -> ExportConfig:
    """`template` formatted for (`kind`, `column`), validated."""
    return ExportConfig.model_validate(
        yaml.safe_load(template.format(kind=kind, column=column))
    )


def _absent(kind: str, column: str, verb: str, field: str) -> Notice:
    """The expected entry-dropped notice of base site (`verb`, `field`)."""
    table = f"records__{kind}"
    return Notice(
        code=COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
        message=_NOTICE_TEXT.format(
            table=table,
            column=column,
            site=f"base {verb} for table '{table}' ({field})",
            result=_ENTRY_DROPPED,
        ),
    )


def _export(bundle: Path, config: ExportConfig, out: Path) -> list[Notice]:
    """Export `config` over `bundle` to CSV under `out` (created).

    Args:
        bundle: The emit or bundle directory.
        config: The export config (mode='base').
        out: The output directory (created when absent).

    Returns:
        The column-absent notices the export delivered, in order.
    """
    out.mkdir(parents=True, exist_ok=True)
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        export_base(emit, config, out, "csv", None, sink, None)
    return [
        notice
        for notice in sink.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ]


def _raised(bundle: Path, config: ExportConfig, out: Path) -> tuple[str, str]:
    """The (exception class name, message) the export of `config` over
    `bundle` raises."""
    with pytest.raises(Exception) as excinfo:  # noqa: PT011 - the class is asserted
        _export(bundle, config, out)
    return type(excinfo.value).__name__, str(excinfo.value)


def _rows(path: Path) -> list[dict[str, str]]:
    """A CSV's rows."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _renamed_cells(out: Path) -> dict[str, str]:
    """Customer id -> its renamed-column cell, from `out`'s `customer.csv`."""
    return {row["id"]: row[_RENAMED_TO] for row in _rows(out / "customer.csv")}


def _bundle_query(bundle: Path, sql: str) -> list[tuple[object, ...]]:
    """`sql`'s rows over the bundle's `run.duckdb`, read-only."""
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        return conn.execute(sql).fetchall()


# ---------------------------------------------------------------------------
# Claim 52: the renamed column carried verbatim, history under the old name
# ---------------------------------------------------------------------------


def test_loyalty_rename_carries_the_renamed_column_name(
    loyalty_default_export: Path,
) -> None:
    """The customer table carries the renamed column as the bundle spells it,
    and not the old name."""
    header = list(_rows(loyalty_default_export / "customer.csv")[0])

    assert _RENAMED_TO in header
    assert _RENAMED_FROM not in header


def test_loyalty_rename_carries_the_renamed_column_cells_verbatim(
    loyalty_bundle: Path, loyalty_default_export: Path
) -> None:
    """Each customer's renamed-column cell equals the bundle's
    `records__customer` cell."""
    bundle_cells = dict(
        _bundle_query(
            loyalty_bundle,
            f'SELECT record_id, "{_RENAMED_TO}" FROM records__customer',
        )
    )

    output_cells = {
        row["id"]: row[_RENAMED_TO]
        for row in _rows(loyalty_default_export / "customer.csv")
    }

    assert output_cells == bundle_cells


def test_loyalty_rename_leaves_history_under_the_old_property(
    loyalty_bundle: Path,
) -> None:
    """The bundle's `history` rows stay under `state__loyalty`."""
    properties = {
        row[0]
        for row in _bundle_query(
            loyalty_bundle,
            "SELECT DISTINCT property FROM history WHERE kind = 'customer'",
        )
    }

    assert _RENAMED_FROM.removeprefix("prop__") in properties
    assert _RENAMED_TO.removeprefix("prop__") not in properties


def test_no_output_file_carries_the_marker(
    loyalty_bundle: Path, tmp_path: Path
) -> None:
    """No output file (data, README, manifest) contains `forge_corruption`."""
    _export(
        loyalty_bundle,
        _config(_RENAME_AND_RENDER, "customer", _RENAMED_FROM),
        tmp_path,
    )

    leaked = [
        path.name
        for path in tmp_path.rglob("*")
        if path.is_file() and b"forge_corruption" in path.read_bytes()
    ]
    assert leaked == []


# ---------------------------------------------------------------------------
# Entries naming a vanished column are dropped (claim 60, base half)
# ---------------------------------------------------------------------------


def test_loyalty_rename_and_render_entries_dropped(
    loyalty_bundle: Path, tmp_path: Path
) -> None:
    """`rename` (`columns`, `descriptions`) and `render` entries naming the
    renamed-away column: one notice per entry; the renamed column is carried
    under the bundle's name."""
    notices = _export(
        loyalty_bundle,
        _config(_RENAME_AND_RENDER, "customer", _RENAMED_FROM),
        tmp_path,
    )

    assert notices == [
        _absent("customer", _RENAMED_FROM, verb, field) for verb, field in _SITES
    ]
    header = list(_rows(tmp_path / "customer.csv")[0])
    assert _RENAMED_TO in header
    assert "renamed" not in header


def test_bed_name_dropped_rename_and_descriptions_entries_dropped(
    bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """On the bed world with `patient.prop__name` dropped, `rename`'s
    `columns` and `descriptions` entries naming it export with one notice
    each."""
    notices = _export(
        bed_bundles[_NAME_DROPPED],
        _config(_RENAME_ONLY, "patient", "prop__name"),
        tmp_path,
    )

    assert notices == [
        _absent("patient", "prop__name", "rename", "columns"),
        _absent("patient", "prop__name", "rename", "descriptions"),
    ]
    header = list(_rows(tmp_path / "patient.csv")[0])
    assert "renamed" not in header
    assert "prop__name" not in header


# ---------------------------------------------------------------------------
# Claim 50: unmarked copies and the clean bed world raise as today
# ---------------------------------------------------------------------------


_TODAYS_ERROR_CASES = [
    (_LOYALTY, "customer", _RENAMED_FROM, _RENAME_AND_RENDER),
    (_NAME_DROPPED, "patient", "prop__name", _RENAME_ONLY),
    (_NAME_DROPPED, "patient", "prop__name", _RENAME_AND_RENDER),
]
"""(unmarked bundle, kind, vanished column, config template)."""


@pytest.mark.parametrize(("name", "kind", "column", "template"), _TODAYS_ERROR_CASES)
def test_unmarked_copy_raises_todays_error(
    name: str,
    kind: str,
    column: str,
    template: str,
    unmarked: dict[str, Path],
    tmp_path: Path,
) -> None:
    """Every config above, on the bundle with its marker removed, raises
    today's error class and message exactly."""
    raised = _raised(unmarked[name], _config(template, kind, column), tmp_path)

    assert raised == _todays_error(kind, column)


@pytest.mark.parametrize("template", [_RENAME_AND_RENDER, _RENAME_ONLY])
def test_misspelt_column_on_clean_bed_world_raises_todays_error(
    template: str, bed_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A misspelt column on the clean (unmarked) bed world raises as today."""
    raised = _raised(
        bed_bundles["clean"], _config(template, "patient", "prop__nmae"), tmp_path
    )

    assert raised == _todays_error("patient", "prop__nmae")


def test_loyalty_rename_before_the_tapes_end_leaves_the_renamed_column_null(
    loyalty_bundle: Path, tmp_path: Path
) -> None:
    """A slice before the tape's end leaves the renamed column's cells empty:
    its `history` series is absent, and the records cell is the tape's-end
    value."""
    ((last_created,),) = _bundle_query(
        loyalty_bundle, "SELECT max(created_sim_time) FROM records__customer"
    )
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "base": {"slice_at": last_created}}
    )
    _export(loyalty_bundle, config, tmp_path)

    rows = _rows(tmp_path / "customer.csv")
    assert rows
    assert {row[_RENAMED_TO] for row in rows} == {""}


def test_unmarked_loyalty_rename_carries_the_renamed_column_cells(
    unmarked: dict[str, Path], tmp_path: Path
) -> None:
    """The loyalty-rename bundle with its marker removed carries the renamed
    column's records cells at the tape's end, as the marked bundle does: a
    tracked column with no `history` series reads its cell there on any
    bundle (design doc
    `docs/architecture/derivations.md`
    § The tape's end and reconciliation: the tape's-end rule covers a
    series-less column on every bundle)."""
    bundle_cells = dict(
        _bundle_query(
            unmarked[_LOYALTY],
            f'SELECT record_id, "{_RENAMED_TO}" FROM records__customer',
        )
    )

    _export(
        unmarked[_LOYALTY], ExportConfig(title="Test export", mode="base"), tmp_path
    )

    assert set(bundle_cells.values()) != {None}
    assert _renamed_cells(tmp_path) == bundle_cells


def test_loyalty_rename_slice_at_the_tapes_end_reads_the_records_cell(
    loyalty_bundle: Path, loyalty_default_export: Path, tmp_path: Path
) -> None:
    """A slice at the tape's end (the branch's `slice_at`) carries the renamed
    column's records cells, exactly as the one-shot does."""
    slice_at = json.loads((loyalty_bundle / "base.json").read_text())["branches"][0][
        "slice_at"
    ]
    config = ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "base": {"slice_at": slice_at}}
    )
    _export(loyalty_bundle, config, tmp_path)

    assert _renamed_cells(tmp_path) == _renamed_cells(loyalty_default_export)


def test_loyalty_rename_drip_final_window_matches_the_one_shot(
    loyalty_bundle: Path, loyalty_default_export: Path, tmp_path: Path
) -> None:
    """A base drip over three consecutive windows leaves the renamed column
    empty until the window reaching the tape's end, whose cells equal the
    one-shot's."""
    config = ExportConfig(title="Test export", mode="base")
    cells: list[dict[str, str]] = []
    with open_emit(loyalty_bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        for start_ns, end_ns in _DRIP_WINDOWS:
            out = tmp_path / f"w{start_ns}"
            export_window(
                emit,
                config,
                out,
                "csv",
                anchor,
                Window(index=None, start_ns=start_ns, end_ns=end_ns, label=out.name),
                None,
                notice_sink=RecordingNoticeSink(),
                overlay=None,
                supplements=(),
            )
            cells.append(_renamed_cells(out))

    *earlier, final = cells
    assert [set(window.values()) for window in earlier] == [{""}] * len(earlier)
    assert final == _renamed_cells(loyalty_default_export)
    assert set(final.values()) != {""}
