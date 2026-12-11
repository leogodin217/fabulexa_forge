"""Integration test: a defect on an engine kind reaches the unedited source
`init` proposal's export.

The synthetic twin of saas-billing's `corrupted-source` merge-gate row: one
`null_cells` operation on one `records__engine__decision` cell of the spanning
fixture, then the unedited `init --mode source` proposal exported over the
clean and the corrupted emit. The proposal ships every engine kind's table
active (source.md § `init --mode source` inference contract), so the nulled
cell shows in `decision` and nothing else differs.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from exporters.source._spanning_helpers import duckdb_content
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import Amount, CorruptConfig, NullCells, Target
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.config.models import ExportConfig

#: The nulled cell: `records__engine__decision`'s `prop__run` on `x02`.
_DECISION_ID = "x02"
_DECISION_COLUMN = "prop__run"


def _null_decision_run_config() -> CorruptConfig:
    """A one-operation corrupt config nulling the one decision cell."""
    return CorruptConfig(
        seed=1,
        operations=[
            NullCells(
                kind="null_cells",
                name="null_decision_run",
                target=Target(
                    table="records__engine__decision",
                    where={"record_id": _DECISION_ID},
                    columns=[_DECISION_COLUMN],
                ),
                amount=Amount(rate=1.0),
            ),
        ],
    )


def _export(emit_dir: Path, config: ExportConfig, out: Path) -> Path:
    """Export `config` over `emit_dir` to the DuckDB file `out`."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, config, out, "duckdb", anchor, discard_notice_sink, None)
    return out


def _record_index(emit_dir: Path, record_id: str) -> object:
    """The decision's `record_index` — its elected `id` in the export."""
    with duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True) as conn:
        row = conn.execute(
            "SELECT record_index FROM records__engine__decision WHERE record_id = ?",
            [record_id],
        ).fetchone()
    assert row is not None
    return row[0]


def test_engine_decision_defect_reaches_unedited_source_proposal(
    tmp_path: Path,
) -> None:
    """The unedited proposal's `decision` table shows the nulled cell NULL on
    its row alone; every other table and cell equals the clean export."""
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    write_spanning(clean_dir, None)
    corrupt_dir = tmp_path / "corrupted"
    with open_emit(clean_dir) as emit:
        report = corrupt_emit(emit, _null_decision_run_config(), corrupt_dir)
        proposal = generate_source_init_config(emit, discard_notice_sink)
    assert report.outcomes[0].units_affected == 1
    manifest = json.loads((corrupt_dir / "defects.json").read_text(encoding="utf-8"))
    (defect,) = manifest["defects"]
    assert defect["location"]["table"] == "records__engine__decision"
    assert defect["location"]["column"] == _DECISION_COLUMN

    cfg_path = tmp_path / "candidate.yaml"
    cfg_path.write_text(proposal, encoding="utf-8")
    config = load_export_config(cfg_path)
    clean = {
        name: (columns, rows)
        for name, columns, rows in duckdb_content(
            _export(clean_dir, config, tmp_path / "clean.duckdb")
        )
    }
    corrupted = {
        name: (columns, rows)
        for name, columns, rows in duckdb_content(
            _export(corrupt_dir, config, tmp_path / "corrupted.duckdb")
        )
    }

    assert sorted(corrupted) == sorted(clean)
    assert {name for name in clean if clean[name] != corrupted[name]} == {"decision"}
    columns, clean_rows = clean["decision"]
    corrupted_columns, corrupted_rows = corrupted["decision"]
    assert corrupted_columns == columns
    names = [name for name, _ in columns]
    id_at, run_at = names.index("id"), names.index("run")
    changed = [
        (before, after)
        for before, after in zip(clean_rows, corrupted_rows, strict=True)
        if before != after
    ]
    ((before, after),) = changed
    assert before[id_at] == after[id_at] == _record_index(clean_dir, _DECISION_ID)
    assert before[run_at] is not None
    assert after[run_at] is None
    assert [cell for at, cell in enumerate(after) if at != run_at] == [
        cell for at, cell in enumerate(before) if at != run_at
    ]
