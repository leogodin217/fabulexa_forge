"""A drip over a mistyped tracked reference turns at the tape's end.

The bundles are the mistyped world (`_support.mistyped_world`, `slice_at` day
2): desk d01's references and its visitor all misspell owner `own02`. Three
day windows read it. The second ends at `slice_at` and the third passes it, so
only the third reads the tape's end: until then a tracked reference follows
its clean trail (`own01`, then `own02` from day 1), and the third window turns
it to the misspelling's recorded key. An untracked reference and a member id
carry that key from the first window on. The drained warehouse equals the
one-shot export.
"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pytest
from _support.drip import DRIP_WINDOWS, drip_windows
from _support.duckdb_introspect import canonical_tables
from _support.mistyped_world import (
    CHANGED_AT,
    COMMITMENT_KIND,
    CONSTANT_REFERENCES,
    DAY_NS,
    ORPHAN_ID,
    ORPHAN_INDEX,
    SLICE_AT,
    STYLES,
    TRACKED_REFERENCES,
    base_config,
    emit_anchor,
    source_config,
    warehouse_config,
    write_style_bundles,
)
from _support.notices import discard_notice_sink

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from _support.mistyped_world import KeyStyle

    Tables = dict[str, tuple[list[str], list[tuple[object, ...]]]]

_EXPORTERS: dict[str, Callable[..., object]] = {
    "source": export_source,
    "base": export_base,
    "dimensional": partial(export_dimensional, supplements=()),
}

_every_style = pytest.mark.parametrize("style_name", list(STYLES))


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The mistyped world per key style, by style name."""
    return write_style_bundles(tmp_path_factory.mktemp("mistyped"))


def _drained(
    bundle: Path, config: dict[str, object], tmp_path: Path
) -> list[dict[str, list[dict[str, object]]]]:
    """The warehouse's tables after each day window, rows by column, the last
    asserted equal to the one-shot export's."""
    parsed = ExportConfig.model_validate(config)
    windows = drip_windows(
        bundle, parsed, tmp_path / "drip.duckdb", DAY_NS, discard_notice_sink
    )
    one_shot = tmp_path / "one_shot.duckdb"
    anchor = emit_anchor(bundle) if parsed.mode == "source" else None
    with open_emit(bundle) as emit:
        _EXPORTERS[parsed.mode](
            emit, parsed, one_shot, "duckdb", anchor, discard_notice_sink, None
        )
    assert (DRIP_WINDOWS - 1) * DAY_NS == SLICE_AT
    assert windows[-1] == canonical_tables(one_shot)
    return [_by_column(tables) for tables in windows]


def _by_column(tables: Tables) -> dict[str, list[dict[str, object]]]:
    """Each table's rows as {column -> value}."""
    return {
        name: [dict(zip(columns, row, strict=True)) for row in rows]
        for name, (columns, rows) in tables.items()
    }


def _cells(
    windows: list[dict[str, list[dict[str, object]]]],
    table: str,
    columns: list[str],
    desk: str,
) -> list[dict[str, object]]:
    """`desk`'s one row of `table` after each window, `columns` only."""
    delivered = []
    for tables in windows:
        (row,) = [row for row in tables[table] if row["id"] == desk]
        delivered.append({column: row[column] for column in columns})
    return delivered


def _turning(
    constant: object, tracked: list[object], template: str
) -> list[dict[str, object]]:
    """Each window's references, `template` naming a reference's column: the
    constant ones' value and the tracked ones' per window."""
    return [
        {
            **{template.format(name): constant for name in CONSTANT_REFERENCES},
            **{template.format(name): value for name in TRACKED_REFERENCES},
        }
        for value in tracked
    ]


def _keys(style: KeyStyle, template: str) -> list[dict[str, object]]:
    """d01's references per window, in the elected surface."""
    return _turning(style.orphan, [style.first, style.clean, style.orphan], template)


@_every_style
def test_source_drip_turns_past_slice_at(
    bundles: dict[str, Path], tmp_path: Path, style_name: str
) -> None:
    """The state table's tracked references turn in the third window; the
    junction's member carries the key from the window it joins in."""
    style = STYLES[style_name]

    windows = _drained(bundles[style_name], source_config(style), tmp_path)

    expected = _keys(style, "{}")
    assert _cells(windows, "desks", list(expected[0]), "d01") == expected
    visitors = [
        [
            row["visitor_id"]
            for row in tables["visits"]
            if row[f"{COMMITMENT_KIND}_id"] == "d01"
        ]
        for tables in windows
    ]
    assert visitors == [[style.orphan]] * DRIP_WINDOWS


@_every_style
def test_base_drip_turns_past_slice_at(
    bundles: dict[str, Path], tmp_path: Path, style_name: str
) -> None:
    """The index of each tracked reference turns in the third window, and so
    does its value where the election ships one."""
    style = STYLES[style_name]

    windows = _drained(bundles[style_name], base_config(style, None), tmp_path)

    indexes = _turning(ORPHAN_INDEX, [0, 1, ORPHAN_INDEX], "{}_key")
    assert _cells(windows, COMMITMENT_KIND, list(indexes[0]), "d01") == indexes
    if style.surface != "record_index":
        values = _keys(style, "prop__{}")
        assert _cells(windows, COMMITMENT_KIND, list(values[0]), "d01") == values


@_every_style
def test_dimensional_drip_turns_past_slice_at(
    bundles: dict[str, Path], tmp_path: Path, style_name: str
) -> None:
    """The fact's tracked foreign keys turn in the third window, which also
    adds the type-2 table's one closing version, from `slice_at`."""
    style = STYLES[style_name]

    windows = _drained(bundles[style_name], warehouse_config(style), tmp_path)

    expected = _keys(style, "{}_key")
    assert _cells(windows, "fact_desk", list(expected[0]), "d01") == expected
    versions = [
        [
            (row["valid_from"], row["valid_to"], row["holder"], row["head"])
            for row in tables["dim_desk"]
            if row["id"] == "d01"
        ]
        for tables in windows
    ]
    assert versions == [
        [(0, None, "own01", "own01")],
        [(0, CHANGED_AT, "own01", "own01"), (CHANGED_AT, None, "own02", "own02")],
        [
            (0, CHANGED_AT, "own01", "own01"),
            (CHANGED_AT, SLICE_AT, "own02", "own02"),
            (SLICE_AT, None, ORPHAN_ID, ORPHAN_ID),
        ],
    ]
