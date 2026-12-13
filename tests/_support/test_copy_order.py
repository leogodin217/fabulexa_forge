"""The copy-order bundles' reversed twins hold the same rows in reverse
physical order (so the byte-identity tests over them are not vacuous)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from _support.copy_order import (
    COPY_BUNDLES,
    DUPLICATED_TEAM,
    physical_rows,
    records_tables,
    reversed_name,
    write_copy_order_bundles,
)

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`write_copy_order_bundles`' bundles."""
    return write_copy_order_bundles(tmp_path_factory.mktemp("copy_order"))


@pytest.mark.parametrize("name", list(COPY_BUNDLES))
def test_twin_reverses_every_records_table(name: str, bundles: dict[str, Path]) -> None:
    """Every `records__*` table of the twin holds the bundle's rows in
    reverse physical order, and `records__team` holds two `t001` rows."""
    bundle, twin = bundles[name], bundles[reversed_name(name)]
    tables = records_tables(bundle)

    assert "records__team" in tables
    assert records_tables(twin) == tables
    for table in tables:
        assert physical_rows(twin, table) == physical_rows(bundle, table)[::-1]
    team = physical_rows(bundle, "records__team")
    assert sum(DUPLICATED_TEAM in row for row in team) == 2
