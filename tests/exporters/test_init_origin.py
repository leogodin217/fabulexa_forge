"""`init` never proposes `origin` or `origin_number` active, in any mode
(docs/architecture/origin-columns.md).

- dimensional and source: every commented origin line of the spanning
  proposal, uncommented, loads and exports, and each multi-origin type's table
  then carries both columns with its records values;
- source: on a kind whose state stub carries `ignore:`, the commented
  `columns:` line leaves out what `ignore` drops and says to use it in its
  place; uncommented with `ignore` deleted, it exports;
- streaming: the proposal names neither column.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    decision_columns,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import write_spanning

from fabulexa_forge.cli import main
from fabulexa_forge.exporters.init_annotations import ORIGIN_LEFT_OUT

if TYPE_CHECKING:
    from pathlib import Path

#: A commented origin line of either proposal: dimensional's two column
#: entries, source's `columns:` line.
_ORIGIN_LINE = re.compile(
    r"^(\s*)# ((?:- \{name: origin(?:_number)?, from: origin)|(?:columns: \[origin, ))"
)

#: The one branch of the row-less emit.
_TRUNK = {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""}

#: The spanning types with more than one origin entry, by output table.
_MULTI_ORIGIN = {
    "source": {"customer": "customer", "courier": "courier", "order": "order"},
    "dimensional": {
        "dim_customer": "customer",
        "dim_courier": "courier",
        "fact_order": "order",
    },
}


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _propose(emit_dir: Path, mode: str, dest: Path) -> str:
    """`init --mode <mode>` of `emit_dir` into `dest`; the proposal's text."""
    assert main(["init", "--mode", mode, str(emit_dir), str(dest)]) == 0
    return dest.read_text(encoding="utf-8")


def _uncomment_origin_lines(text: str) -> tuple[str, int]:
    """`text` with every commented origin line uncommented; and how many."""
    lines = text.splitlines()
    count = 0
    for at, line in enumerate(lines):
        match = _ORIGIN_LINE.match(line)
        if match is not None:
            lines[at] = match.group(1) + line[match.end(1) + 2 :]
            count += 1
    return "".join(f"{line}\n" for line in lines), count


def _export(emit_dir: Path, config: Path, out: Path, *anchor: str) -> None:
    """Export `emit_dir` under `config` into the DuckDB file `out`, with the
    `anchor` flags when the emit declares none."""
    argv = ["export", str(emit_dir), str(config), str(out), "--fmt", "duckdb"]
    assert main([*argv, *anchor]) == 0


def _query(db: Path, sql: str) -> list[tuple[object, ...]]:
    """Every row of one query over a DuckDB file."""
    with duckdb.connect(str(db), read_only=True) as conn:
        return conn.execute(sql).fetchall()


@pytest.mark.parametrize("mode", ["source", "dimensional"])
def test_uncommented_origin_lines_load_and_export(
    spanning: Path, tmp_path: Path, mode: str
) -> None:
    """Uncommented, each multi-origin type's lines ship both columns with the
    records values; commented, no table has either."""
    text = _propose(spanning, mode, tmp_path / "proposal.yaml")
    assert all(
        f"# {ORIGIN_LEFT_OUT}" in text.splitlines()[at - 1]
        for at, line in enumerate(text.splitlines())
        if _ORIGIN_LINE.match(line) and "origin_number, from" not in line
    )
    switched, count = _uncomment_origin_lines(text)
    assert count == (6 if mode == "dimensional" else 3)
    config = tmp_path / "on.yaml"
    config.write_text(switched, encoding="utf-8")
    _export(spanning, tmp_path / "proposal.yaml", tmp_path / "off.duckdb")
    _export(spanning, config, tmp_path / "on.duckdb")

    assert (
        _query(
            tmp_path / "off.duckdb",
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE column_name IN ('origin', 'origin_number')",
        )
        == []
    )
    for table, kind in _MULTI_ORIGIN[mode].items():
        exported = _query(
            tmp_path / "on.duckdb",
            f'SELECT DISTINCT origin, origin_number FROM "{table}" ORDER BY ALL',
        )
        records = _query(
            spanning / "run.duckdb",
            "SELECT DISTINCT origin, origin_number"
            f' FROM "records__{kind}" ORDER BY ALL',
        )
        assert exported == records


def test_columns_line_takes_the_place_of_ignore(tmp_path: Path) -> None:
    """A two-origin `widget` whose `pick` references the collision-commented
    `engine__decision`: its `columns:` line leaves `prop__pick` out and says
    to use it in place of `ignore`; so swapped, the proposal exports."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    widget = TypeDecl(
        name="widget",
        role="dimension",
        origins=(
            OriginDecl("listed", "listed"),
            OriginDecl("arrives:shop", "arrives", name="shop"),
        ),
        properties=(
            *reference_columns(
                "pick",
                "engine__decision",
                history_tracked=True,
                temporal_class="tracked",
            ),
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )
    decision = TypeDecl(name="decision", role="dimension", origins=(widget.origins[0],))
    write_emit(
        emit_dir,
        types=(decision, widget),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision",
                columns=(
                    *decision_columns(("widget",)),
                    prop_column(
                        "prop__note",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ),
            ),
        ),
        rows={},
        branches=(_TRUNK,),
    )
    text = _propose(emit_dir, "source", tmp_path / "proposal.yaml")
    lines = text.splitlines()
    at = lines.index("      kind: widget")
    assert lines[at + 1 : at + 3] == [
        f"      # {ORIGIN_LEFT_OUT}; uncomment in place of `ignore`",
        "      # columns: [origin, origin_number, created_sim_time, active,"
        " deactivated_at, last_mutation_sim_time, prop__status]",
    ]
    assert lines[at + 4] == "      ignore: [prop__pick]"

    swapped, count = _uncomment_origin_lines(
        "".join(f"{line}\n" for line in lines if line != "      ignore: [prop__pick]")
    )
    assert count == 1
    config = tmp_path / "swapped.yaml"
    config.write_text(swapped, encoding="utf-8")
    _export(
        emit_dir,
        config,
        tmp_path / "out.duckdb",
        "--base-date",
        "2024-01-01T00:00:00",
        "--timezone",
        "UTC",
    )
    assert [row[0] for row in _query(tmp_path / "out.duckdb", 'DESCRIBE "widget"')] == [
        "id",
        "created_at",
        "active",
        "deactivated_at",
        "updated_at",
        "origin",
        "origin_number",
        "status",
    ]


def test_streaming_proposal_names_no_origin(spanning: Path, tmp_path: Path) -> None:
    """A stream's grammar has no place for either column, so no line names one."""
    text = _propose(spanning, "streaming", tmp_path / "proposal.yaml")
    assert "origin" not in text
