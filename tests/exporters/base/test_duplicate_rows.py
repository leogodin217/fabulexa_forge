"""Base export of a `duplicate_rows` bundle at the tape's end: one row per records row.

Every bundle is a real `corrupt` run over the spanning fixture
(`_support.spanning`), so it is marked (`forge_corruption`) and, like the
fixture, carries no `row_census`. At the tape's end every column, tracked or
not, reads the row's own records cell (design doc
`docs/architecture/derivations.md` § The tape's end and reconciliation;
the S5 design's Decision 14, Claim 20): no lookup back into the records table
remains, so each copy of a duplicated record renders its own cells:

- `order`: order o02 copied exactly;
- `renamed`: customer k01 copied exactly, then `prop__state__loyalty` renamed
  away from its `history` series by `schema_drift`;
- `conflict`: k01 copied with a `typo`-mutated `prop__state__loyalty`, then
  the same rename.

Copy order (sprint decision 8): the bed world with `records__team` `t001`
duplicated (`_support.copy_order`, exactly and under a `typo`) exports
byte-identically to its twin with every `records__*` table physically
reversed, run after run.
"""

from __future__ import annotations

import csv
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.copy_order import (
    COPY_BUNDLES,
    copy_order_differences,
    write_copy_order_bundles,
)
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.config.models import CorruptConfig, ExportConfig
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_RENAMED = "prop__state__loyalty_drifted"
"""The tracked column `schema_drift` renames `prop__state__loyalty` to."""

_RENAME = f"""
  - kind: schema_drift
    name: rename_loyalty
    target: {{table: records__customer}}
    rename_to: {{prop__state__loyalty: {_RENAMED}}}
"""

_OPERATIONS = {
    "order": """
  - kind: duplicate_rows
    name: dup_order
    target: {table: records__order, where: {record_id: o02}}
    amount: {count: 1}
""",
    "renamed": """
  - kind: duplicate_rows
    name: dup_customer
    target: {table: records__customer, where: {record_id: k01}}
    amount: {count: 1}
"""
    + _RENAME,
    "conflict": """
  - kind: duplicate_rows
    name: dup_customer_conflict
    target:
      table: records__customer
      where: {record_id: k01}
      columns: [prop__state__loyalty]
    amount: {count: 1}
    mutation: {kind: typo}
"""
    + _RENAME,
}
"""Bundle name -> the corrupt config's operations (see the module docstring)."""


def _corrupt(clean: Path, operations: str, bundle: Path) -> Path:
    """Corrupt `clean` with `operations` (a YAML list) into `bundle`."""
    config = CorruptConfig.model_validate(
        yaml.safe_load(f"seed: 5\noperations:{operations}")
    )
    with open_emit(clean) as emit:
        corrupt_emit(emit, config, bundle)
    return bundle


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Bundle name -> each `_OPERATIONS` bundle of the spanning fixture."""
    root = tmp_path_factory.mktemp("base_duplicate_rows")
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    return {
        name: _corrupt(clean, operations, root / name)
        for name, operations in _OPERATIONS.items()
    }


def _export_csv(bundle: Path, out: Path) -> None:
    """Export `mode: base` over the marked `bundle` at the tape's end to CSV
    in `out`."""
    with open_emit(bundle) as emit:
        assert emit.sidecar.forge_corruption
        export_base(
            emit,
            ExportConfig(title="Test export", mode="base"),
            out,
            "csv",
            None,
            discard_notice_sink,
            None,
        )


def _export_rows(bundle: Path, kind: str, out: Path) -> list[dict[str, str]]:
    """Export `mode: base` over `bundle` (census-less) at the tape's end to
    CSV in `out`; `kind`'s rows."""
    with open_emit(bundle) as emit:
        assert emit.sidecar.row_census is None
    _export_csv(bundle, out)
    with (out / f"{kind}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _cells(bundle: Path, column: str) -> list[str]:
    """Customer k01's `column` cells in `bundle`, sorted."""
    with open_emit(bundle) as emit:
        rows = emit.query(
            f"SELECT \"{column}\" FROM records__customer WHERE record_id = 'k01'", ()
        )
    return sorted(str(cell) for (cell,) in rows)


def test_duplicated_record_exports_two_rows(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A marked census-less bundle with order o02 copied exports, without
    error, one `order` row per records row: o02 twice."""
    rows = _export_rows(bundles["order"], "order", tmp_path)

    assert sorted(row["id"] for row in rows) == ["o01", "o02", "o02", "o03"]


def test_duplicated_record_with_a_renamed_tracked_column_exports_two_rows(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """k01 copied and its tracked `prop__state__loyalty` renamed by
    `schema_drift`: `customer` exports k01 twice, the renamed column its
    records cell (the tape's-end rule; it has no `history` series).

    Guards against: the drifted column read through `history`
    (`state_at.build_state_at_end_sql` keeping its `history` join), which
    renders it NULL."""
    rows = _export_rows(bundles["renamed"], "customer", tmp_path)

    assert sorted((row["id"], row[_RENAMED]) for row in rows) == [
        ("k01", "gold"),
        ("k01", "gold"),
        ("k02", "member"),
    ]


def test_conflicting_copies_each_render_their_own_cell(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """k01's copies disagree on the renamed tracked column: each k01 row
    carries its own records cell (Decision 14, Claim 20: with the fill
    removed no copy reads its sibling's value)."""
    bundle = bundles["conflict"]
    cells = _cells(bundle, _RENAMED)
    assert len(set(cells)) == 2

    rows = _export_rows(bundle, "customer", tmp_path)

    assert sorted(row[_RENAMED] for row in rows if row["id"] == "k01") == cells


@pytest.fixture(scope="module")
def copy_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The bed world's copy-order bundles and their reversed twins."""
    return write_copy_order_bundles(tmp_path_factory.mktemp("copy_order"))


@pytest.mark.parametrize("name", list(COPY_BUNDLES))
def test_copies_export_identically_whatever_the_physical_order(
    name: str,
    copy_bundles: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`t001` copied (exactly, or with a typo'd `prop__name`): the bundle and
    its physically reversed twin each export twice on 4-thread connections
    to the same bytes in every file, `team.csv` included.

    Guards against: the records render ordered by `(created_sim_time,
    record_id)` alone (`records_render_order_by_sql`) -- the typo twin's
    `team.csv` then lists `Alpha` before `Alpah`."""
    differing = copy_order_differences(
        copy_bundles, name, _export_csv, tmp_path, monkeypatch
    )

    assert differing == set()
