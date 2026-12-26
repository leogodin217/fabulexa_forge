"""Tests for `corrupters.base_writer.write_base_emit`."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa
import pytest
from _support.branches import SURGE_BRANCH
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)
from reader._fixtures_build import build_spanning

from fabulexa_forge.config.models import Amount, CorruptConfig, NullCells, Target
from fabulexa_forge.corrupters.base_writer import write_base_emit
from fabulexa_forge.corrupters.engine import _materialize_state, corrupt_emit
from fabulexa_forge.corrupters.state import CorruptState, WorkingTable
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.reader import CorruptionMark, OrphanKey, conformance
from fabulexa_forge.reader.emit import open_emit

from ._helpers import column_spec, table_spec, working_table

if TYPE_CHECKING:
    import duckdb

    from fabulexa_forge.reader.sidecar import ColumnSpec

_MARKS = (
    CorruptionMark(code_version="0.1.0", config_fingerprint="a" * 64, orphan_keys=None),
    CorruptionMark(code_version="0.2.0", config_fingerprint="b" * 64, orphan_keys=None),
)
"""Two marks, oldest first, for every write in this file."""


def _source_sidecar(tmp_path: Path) -> dict[str, object]:
    """Build `write_base_emit`'s source-sidecar template through `write_emit`.

    The one sidecar authority, even though this dict is used purely as an
    in-memory verbatim-fields template (`write_base_emit`'s
    `source_sidecar_raw` argument) -- this file never opens it via
    `open_emit`. Written to a scratch directory and read back, rather than
    typed by hand.
    """
    src_dir = tmp_path / "_source"
    src_dir.mkdir()
    write_emit(
        src_dir,
        types=(
            TypeDecl(
                name="actor",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
        ),
        rows={},
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""}
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "pinned_ids": {"actor": {"alice": "a001"}},
            "enum_domains": {"actor": {"status": enum_options("active", "discharged")}},
        },
    )
    return json.loads((src_dir / "base.json").read_text(encoding="utf-8"))


def _one_table_state() -> CorruptState:
    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec(
                "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
            column_spec("prop__doctor_id", "VARCHAR", references="doctor"),
            column_spec("ref_index__doctor_id", "BIGINT"),
        ),
        record_kind="actor",
    )
    wt = working_table(
        spec,
        [
            {
                "fork_path": "trunk",
                "record_id": "a002",
                "record_index": 0,
                "prop__name": "Bob",
                "prop__doctor_id": "d001",
                "ref_index__doctor_id": 0,
            },
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 1,
                "prop__name": "Alice",
                "prop__doctor_id": "d002",
                "ref_index__doctor_id": 1,
            },
        ],
    )
    return CorruptState(tables={"records__actor": wt})


def test_writes_run_duckdb_and_base_json(tmp_path: Path) -> None:
    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    assert (out_dir / "run.duckdb").exists()
    assert (out_dir / "base.json").exists()

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert len(sidecar["tables"]) == 1
    table = sidecar["tables"][0]
    assert table["name"] == "records__actor"
    assert table["category"] == "records"
    assert table["record_kind"] == "actor"
    assert table["rows"] == 2
    columns_by_name = {c["name"]: c for c in table["columns"]}
    assert columns_by_name["prop__name"]["type"] == "VARCHAR"
    assert columns_by_name["prop__name"]["history_tracked"] is True
    assert columns_by_name["prop__name"]["temporal_class"] == "tracked"
    assert columns_by_name["prop__doctor_id"]["references"] == "doctor"
    assert "references" not in columns_by_name["record_id"]
    assert "history_tracked" not in columns_by_name["record_id"]
    assert "temporal_class" not in columns_by_name["record_id"]


def test_identity_columns_round_trip_as_bare_name_and_type_entries(
    tmp_path: Path,
) -> None:
    """`record_index` and `ref_index__<name>` are identity columns: the
    regenerated sidecar carries them as exactly `{"name", "type"}` -- no
    `references`, `history_tracked`, or `temporal_class` key, even though
    `ref_index__doctor_id` sits beside a `prop__doctor_id` that does carry
    `references`."""
    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    assert columns_by_name["record_index"] == {
        "name": "record_index",
        "type": "BIGINT",
    }
    assert columns_by_name["ref_index__doctor_id"] == {
        "name": "ref_index__doctor_id",
        "type": "BIGINT",
    }


def _without(sidecar: dict[str, object], *members: str) -> dict[str, object]:
    """`sidecar` with the named top-level members removed."""
    return {key: value for key, value in sidecar.items() if key not in members}


def test_verbatim_top_level_fields(tmp_path: Path) -> None:
    """Every top-level member other than `tables` equals the source's, except
    `forge_corruption`, which renders `marks` in tuple order."""
    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    assert "forge_corruption" not in source_sidecar
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert _without(sidecar, "tables", "forge_corruption") == _without(
        source_sidecar, "tables"
    )
    assert sidecar["forge_corruption"] == [
        {"code_version": "0.1.0", "config_fingerprint": "a" * 64},
        {"code_version": "0.2.0", "config_fingerprint": "b" * 64},
    ]


def test_source_forge_corruption_is_replaced_not_copied(tmp_path: Path) -> None:
    """A source `forge_corruption` member is never copied: the output carries
    exactly `marks` (the caller passes the source's marks first)."""
    source_sidecar = _source_sidecar(tmp_path)
    source_sidecar["forge_corruption"] = [
        {"code_version": "stale", "config_fingerprint": "stale"}
    ]
    out_dir = tmp_path / "out"
    write_base_emit(
        _one_table_state(),
        source_sidecar,
        out_dir,
        marks=_MARKS[:1],
        census_branch=None,
    )

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert sidecar["forge_corruption"] == [
        {"code_version": "0.1.0", "config_fingerprint": "a" * 64}
    ]


def test_marks_render_orphan_keys(tmp_path: Path) -> None:
    """Each mark renders its orphan_keys in tuple order, a key's
    presentation_id omitted when None; `()` renders `[]`; None renders no
    member."""
    marks = (
        CorruptionMark("0.1.0", "a" * 64, None),
        CorruptionMark("0.2.0", "b" * 64, ()),
        CorruptionMark(
            "0.3.0",
            "c" * 64,
            (
                OrphanKey("doctor", "d9", 3, None),
                OrphanKey("actor", "__dangling__0", -1, "__dangling__0"),
                OrphanKey("bed", "b2", 1, 17),
            ),
        ),
    )
    out_dir = tmp_path / "out"
    write_base_emit(
        _one_table_state(),
        _source_sidecar(tmp_path),
        out_dir,
        marks=marks,
        census_branch=None,
    )

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert sidecar["forge_corruption"] == [
        {"code_version": "0.1.0", "config_fingerprint": "a" * 64},
        {"code_version": "0.2.0", "config_fingerprint": "b" * 64, "orphan_keys": []},
        {
            "code_version": "0.3.0",
            "config_fingerprint": "c" * 64,
            "orphan_keys": [
                {"kind": "doctor", "record_id": "d9", "record_index": 3},
                {
                    "kind": "actor",
                    "record_id": "__dangling__0",
                    "record_index": -1,
                    "presentation_id": "__dangling__0",
                },
                {
                    "kind": "bed",
                    "record_id": "b2",
                    "record_index": 1,
                    "presentation_id": 17,
                },
            ],
        },
    ]


def test_census_branch_none_writes_no_row_census(tmp_path: Path) -> None:
    """With `census_branch` None the output carries no `row_census`, even when
    the source mapping holds one the reader does not read for its branch."""
    source_sidecar = _source_sidecar(tmp_path)
    source_sidecar["row_census"] = {"other": {"history_series": {}, "table_rows": {}}}
    out_dir = tmp_path / "out"
    write_base_emit(
        _one_table_state(), source_sidecar, out_dir, marks=_MARKS, census_branch=None
    )

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert "row_census" not in sidecar


def test_canonical_row_order(tmp_path: Path) -> None:
    """Rows land in canonical content order (ascending, by every column)."""
    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    import duckdb

    conn = duckdb.connect(str(out_dir / "run.duckdb"), read_only=True)
    try:
        rows = conn.execute('SELECT record_id FROM "records__actor"').fetchall()
    finally:
        conn.close()
    # a001 < a002 lexicographically -- canonical order sorts ascending.
    assert [r[0] for r in rows] == ["a001", "a002"]


def test_duplicate_row_lands_adjacent_to_original(tmp_path: Path) -> None:
    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
        ),
        record_kind="actor",
    )
    wt = working_table(
        spec,
        [
            {"fork_path": "trunk", "record_id": "a002", "record_index": 0},
            {"fork_path": "trunk", "record_id": "a001", "record_index": 1},
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 1,
            },  # exact duplicate
        ],
    )
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    import duckdb

    conn = duckdb.connect(str(out_dir / "run.duckdb"), read_only=True)
    try:
        rows = conn.execute('SELECT record_id FROM "records__actor"').fetchall()
    finally:
        conn.close()
    assert [r[0] for r in rows] == ["a001", "a001", "a002"]


def test_untouched_column_types_survive_round_trip(tmp_path: Path) -> None:
    """DATE / DECIMAL / TIMESTAMP columns keep their DuckDB type through the
    Arrow write-back."""
    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec("prop__birthday", "DATE"),
            column_spec("prop__balance", "DECIMAL(10,2)"),
        ),
        record_kind="actor",
    )
    data = pa.table(
        {
            "fork_path": pa.array(["trunk"], type=pa.string()),
            "record_id": pa.array(["a001"], type=pa.string()),
            "record_index": pa.array([0], type=pa.int64()),
            "prop__birthday": pa.array([pa.scalar("2000-01-01").cast(pa.date32())]),
            "prop__balance": pa.array([pa.scalar(12.34).cast(pa.decimal128(10, 2))]),
        }
    )
    wt = WorkingTable(spec=spec, data=data)
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    assert columns_by_name["prop__birthday"]["type"] == "DATE"
    assert columns_by_name["prop__balance"]["type"] == "DECIMAL(10,2)"


def test_renamed_column_carries_history_tracked_dropped_column_absent(
    tmp_path: Path,
) -> None:
    """references/history_tracked follow a rename with the relabeled column;
    a dropped column has no entry in the written catalog."""
    evolved_spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec(
                "prop__full_name",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
        record_kind="actor",
    )
    wt = working_table(
        evolved_spec,
        [
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 0,
                "prop__full_name": "Alice",
            }
        ],
    )
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    assert "prop__name" not in columns_by_name  # dropped/renamed-away, absent
    assert columns_by_name["prop__full_name"]["history_tracked"] is True
    assert columns_by_name["prop__full_name"]["temporal_class"] == "tracked"


def test_all_temporal_class_values_round_trip(tmp_path: Path) -> None:
    """Each of the three declared temporal_class values -- 'constant',
    'tracked', 'slice_only' -- survives the write verbatim on its own
    column."""
    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec(
                "prop__ssn", "VARCHAR", history_tracked=True, temporal_class="constant"
            ),
            column_spec(
                "prop__name", "VARCHAR", history_tracked=True, temporal_class="tracked"
            ),
            column_spec(
                "prop__status",
                "VARCHAR",
                history_tracked=False,
                temporal_class="slice_only",
            ),
        ),
        record_kind="actor",
    )
    wt = working_table(
        spec,
        [
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 0,
                "prop__ssn": "111-22-3333",
                "prop__name": "Alice",
                "prop__status": "active",
            }
        ],
    )
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    assert columns_by_name["prop__ssn"]["temporal_class"] == "constant"
    assert columns_by_name["prop__name"]["temporal_class"] == "tracked"
    assert columns_by_name["prop__status"]["temporal_class"] == "slice_only"


def test_documented_attributes_round_trip_verbatim(tmp_path: Path) -> None:
    """Each of the eight optional column attributes -- description, unit,
    time, min, max, immutable, required, extra_data -- forwards verbatim on an
    untouched column; a column carrying none of them stays absent, never
    emitted as `null`. `tables[].description` forwards the same way."""
    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec(
                "prop__age",
                "BIGINT",
                history_tracked=False,
                temporal_class="slice_only",
                description="The actor's age in years.",
                unit="years",
                time="duration",
                min=0,
                max=130,
                immutable=True,
                required=True,
                extra_data=True,
            ),
            column_spec("prop__note", "VARCHAR"),
        ),
        record_kind="actor",
        description="Actors participating in the scenario.",
    )
    wt = working_table(
        spec,
        [
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 0,
                "prop__age": 42,
                "prop__note": "n/a",
            }
        ],
    )
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    table = sidecar["tables"][0]
    assert table["description"] == "Actors participating in the scenario."
    columns_by_name = {c["name"]: c for c in table["columns"]}
    age = columns_by_name["prop__age"]
    assert age["description"] == "The actor's age in years."
    assert age["unit"] == "years"
    assert age["time"] == "duration"
    assert age["min"] == 0
    assert age["max"] == 130
    assert age["immutable"] is True
    assert age["required"] is True
    assert age["extra_data"] is True
    note = columns_by_name["prop__note"]
    for attribute in (
        "description",
        "unit",
        "time",
        "min",
        "max",
        "immutable",
        "required",
        "extra_data",
    ):
        assert attribute not in note


def test_table_description_absent_stays_absent(tmp_path: Path) -> None:
    """A table whose spec carries no description writes no `description`
    key -- never `null`."""
    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert "description" not in sidecar["tables"][0]


def test_table_description_forwards_per_surviving_table(tmp_path: Path) -> None:
    """`tables[].description` forwards independently per table -- one
    surviving table's description present, the other's absent."""
    state = _two_table_state()
    described_wt = state.tables["records__actor"]
    described_spec = replace(
        described_wt.spec, description="Actors participating in the scenario."
    )
    state.tables["records__actor"] = WorkingTable(
        spec=described_spec, data=described_wt.data
    )
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    tables_by_name = {t["name"]: t for t in sidecar["tables"]}
    assert (
        tables_by_name["records__actor"]["description"]
        == "Actors participating in the scenario."
    )
    assert "description" not in tables_by_name["records__doctor"]


def test_renamed_column_carries_documentation_attributes_under_new_name(
    tmp_path: Path,
) -> None:
    """A `schema_drift`-renamed column carries its description/unit under its
    new name -- joined by post-drift name, never re-looked-up by the old
    one."""
    evolved_spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec(
                "prop__full_name",
                "VARCHAR",
                description="The actor's full legal name.",
            ),
        ),
        record_kind="actor",
    )
    wt = working_table(
        evolved_spec,
        [
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 0,
                "prop__full_name": "Alice",
            }
        ],
    )
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    assert "prop__name" not in columns_by_name  # renamed-away, absent
    assert (
        columns_by_name["prop__full_name"]["description"]
        == "The actor's full legal name."
    )


def test_retyped_column_keeps_description_and_unit(tmp_path: Path) -> None:
    """A retyped column keeps its description/unit -- meaning outlives the
    type, and the type reported is the written catalog's post-retype type."""
    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec(
                "prop__balance",
                "VARCHAR",  # post-retype type -- schema_drift already folded
                # the retype into the working spec before write_base_emit runs
                description="The actor's running balance.",
                unit="USD",
            ),
        ),
        record_kind="actor",
    )
    wt = working_table(
        spec,
        [
            {
                "fork_path": "trunk",
                "record_id": "a001",
                "record_index": 0,
                "prop__balance": "12.50",
            }
        ],
    )
    state = CorruptState(tables={"records__actor": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    balance = next(
        c for c in sidecar["tables"][0]["columns"] if c["name"] == "prop__balance"
    )
    assert balance["type"] == "VARCHAR"
    assert balance["description"] == "The actor's running balance."
    assert balance["unit"] == "USD"


def test_structural_columns_carry_no_documentation_attributes(tmp_path: Path) -> None:
    """Structural columns (record_id, record_index, ...) gain none of the
    seven documentation attributes -- their sidecar entries carry no
    documentation by contract."""
    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    for column_name in ("fork_path", "record_id", "record_index"):
        for attribute in (
            "description",
            "unit",
            "min",
            "max",
            "immutable",
            "required",
            "extra_data",
        ):
            assert attribute not in columns_by_name[column_name]


def test_attributes_never_re_looked_up_from_source_sidecar(tmp_path: Path) -> None:
    """A description carried by the *source* sidecar's raw table entry never
    leaks onto the output -- `_build_table_entry` reads only
    `WorkingTable.spec`, joined by post-drift name."""
    src_dir = tmp_path / "_source"
    src_dir.mkdir()
    write_emit(
        src_dir,
        types=(
            TypeDecl(
                name="actor",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__full_name",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="slice_only",
                        description="SOURCE-ONLY -- must never appear in output",
                    ),
                ),
            ),
        ),
        rows={},
    )
    source_sidecar = json.loads((src_dir / "base.json").read_text(encoding="utf-8"))

    spec = table_spec(
        "records__actor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
            column_spec("prop__full_name", "VARCHAR"),  # no description on the
            # *working* spec -- the source sidecar's description must not
            # leak through
        ),
        record_kind="actor",
    )
    wt = working_table(
        spec,
        [{"fork_path": "trunk", "record_id": "a001", "record_index": 0}],
    )
    state = CorruptState(tables={"records__actor": wt})
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    columns_by_name = {c["name"]: c for c in sidecar["tables"][0]["columns"]}
    assert "description" not in columns_by_name["prop__full_name"]


def _documented_actor_emit(dest: Path) -> None:
    """Write, through the builder, one documented `actor` type -- prop__
    columns carrying description/unit -- with one listed row."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="actor",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__status",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="slice_only",
                        description="The actor's lifecycle status.",
                    ),
                    prop_column(
                        "prop__note",
                        "VARCHAR",
                        history_tracked=False,
                        temporal_class="slice_only",
                        description="A free-text annotation.",
                    ),
                    prop_column(
                        "prop__balance",
                        "DOUBLE",
                        history_tracked=False,
                        temporal_class="slice_only",
                        description="The actor's running balance.",
                        unit="USD",
                    ),
                ),
            ),
        ),
        rows={
            "records__actor": [
                {
                    "fork_path": "trunk",
                    "record_id": "a001",
                    "created_sim_time": 0,
                    "active": True,
                    "deactivated_at": None,
                    "last_mutation_sim_time": 0,
                    "record_index": 0,
                    "origin": "listed",
                    "origin_number": None,
                    "prop__status": "active",
                    "prop__note": "n/a",
                    "prop__balance": 12.5,
                }
            ]
        },
    )


def _drift_actor(working: WorkingTable) -> WorkingTable:
    """Rename prop__status, drop prop__note and retype prop__balance to
    VARCHAR -- spec and data together, the way `schema_drift` folds them."""
    columns = tuple(
        replace(col, name="prop__account_status")
        if col.name == "prop__status"
        else replace(col, type="VARCHAR")
        if col.name == "prop__balance"
        else col
        for col in working.spec.columns
        if col.name != "prop__note"
    )
    data = working.data.drop_columns(["prop__note"])
    data = data.rename_columns(
        [
            "prop__account_status" if n == "prop__status" else n
            for n in data.column_names
        ]
    )
    balance = data.column_names.index("prop__balance")
    data = data.set_column(
        balance, "prop__balance", data.column("prop__balance").cast(pa.string())
    )
    return WorkingTable(spec=replace(working.spec, columns=columns), data=data)


def test_documented_fixture_output_passes_structural_conformance(
    tmp_path: Path,
) -> None:
    """A builder-written documented records table, materialized and rebuilt
    after a rename + drop + retype, still passes structural conformance
    (C1-C5, C8) once reopened, its documentation following the drift."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    _documented_actor_emit(src_dir)
    out_dir = tmp_path / "out"
    with open_emit(src_dir) as source:
        state = _materialize_state(source)
        state.tables["records__actor"] = _drift_actor(state.tables["records__actor"])
        write_base_emit(
            state, source.sidecar.raw, out_dir, marks=_MARKS, census_branch=None
        )

    with open_emit(out_dir) as emit:
        result = conformance.validate(emit)
    structural = {"C1", "C2", "C3", "C4", "C5", "C8"}
    for check in result.results:
        if check.check in structural:
            assert check.passed, f"{check.check} failed: {check.messages}"

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    tables_by_name = {t["name"]: t for t in sidecar["tables"]}
    columns_by_name = {
        c["name"]: c for c in tables_by_name["records__actor"]["columns"]
    }
    assert "prop__note" not in columns_by_name
    assert (
        columns_by_name["prop__account_status"]["description"]
        == "The actor's lifecycle status."
    )
    assert (
        columns_by_name["prop__balance"]["description"]
        == "The actor's running balance."
    )
    assert columns_by_name["prop__balance"]["unit"] == "USD"
    assert columns_by_name["prop__balance"]["type"] == "VARCHAR"


def test_fixed_category_table_entry_omits_record_kind_and_property(
    tmp_path: Path,
) -> None:
    """A fixed-category table (record_kind/property None -- `history`) writes a
    tables[] entry carrying category "fixed" and no record_kind/property keys."""
    history_spec = table_spec(
        "history",
        "fixed",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("kind", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("property", "VARCHAR"),
            column_spec("sim_time", "BIGINT"),
            column_spec("value", "VARCHAR"),
        ),
    )
    wt = working_table(
        history_spec,
        [
            {
                "fork_path": "trunk",
                "kind": "actor",
                "record_id": "a001",
                "property": "status",
                "sim_time": 5,
                "value": "active",
            }
        ],
    )
    state = CorruptState(tables={"history": wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    (table,) = sidecar["tables"]
    assert table["name"] == "history"
    assert table["category"] == "fixed"
    assert table["rows"] == 1
    assert "record_kind" not in table
    assert "property" not in table
    assert [c["name"] for c in table["columns"]] == [
        "fork_path",
        "kind",
        "record_id",
        "property",
        "sim_time",
        "value",
    ]


def test_determinism_byte_identical(tmp_path: Path) -> None:
    state1 = _one_table_state()
    state2 = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir1 = tmp_path / "out1"
    out_dir2 = tmp_path / "out2"
    write_base_emit(state1, source_sidecar, out_dir1, marks=_MARKS, census_branch=None)
    write_base_emit(state2, source_sidecar, out_dir2, marks=_MARKS, census_branch=None)

    assert (out_dir1 / "base.json").read_bytes() == (
        out_dir2 / "base.json"
    ).read_bytes()


def test_write_failure_surfaces_export_runtime_error(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # Make run.duckdb a directory so duckdb.connect() fails to open it as a file.
    (out_dir / "run.duckdb").mkdir()

    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    with pytest.raises(ExportRuntimeError):
        write_base_emit(
            state, source_sidecar, out_dir, marks=_MARKS, census_branch=None
        )


def _two_table_state() -> CorruptState:
    state = _one_table_state()
    doctor_spec = table_spec(
        "records__doctor",
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
        ),
        record_kind="doctor",
    )
    doctors = working_table(
        doctor_spec,
        [{"fork_path": "trunk", "record_id": "d001", "record_index": 0}],
    )
    tables = dict(state.tables)
    tables["records__doctor"] = doctors
    return CorruptState(tables=tables)


def test_mid_write_failure_removes_partial_run_duckdb_and_retry_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure while writing a later table removes the partial run.duckdb,
    so a retry into the same out_dir is not refused as an existing emit."""
    from fabulexa_forge.corrupters import base_writer as base_writer_module

    real_write_table = base_writer_module._write_table
    calls: list[int] = []

    def flaky_write_table(
        conn: duckdb.DuckDBPyConnection, table_name: str, working: WorkingTable
    ) -> None:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk full")
        real_write_table(conn, table_name, working)

    monkeypatch.setattr(base_writer_module, "_write_table", flaky_write_table)

    state = _two_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"
    with pytest.raises(ExportRuntimeError, match="disk full"):
        write_base_emit(
            state, source_sidecar, out_dir, marks=_MARKS, census_branch=None
        )
    assert not (out_dir / "run.duckdb").exists()
    assert not (out_dir / "base.json").exists()

    monkeypatch.undo()
    write_base_emit(
        state, source_sidecar, out_dir, marks=_MARKS, census_branch=None
    )  # retry is not blocked
    assert (out_dir / "run.duckdb").exists()
    assert (out_dir / "base.json").exists()


def test_base_json_write_failure_removes_run_duckdb(tmp_path: Path) -> None:
    """A base.json write failure removes the (complete but sidecar-less, hence
    unusable) run.duckdb rather than leaving half an emit behind."""
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # Make base.json a directory so write_text() fails after run.duckdb landed.
    (out_dir / "base.json").mkdir()

    state = _one_table_state()
    source_sidecar = _source_sidecar(tmp_path)
    with pytest.raises(ExportRuntimeError, match="base.json"):
        write_base_emit(
            state, source_sidecar, out_dir, marks=_MARKS, census_branch=None
        )
    assert not (out_dir / "run.duckdb").exists()


def test_bundle_sourced_table_name_with_embedded_quote_is_written_safely(
    tmp_path: Path,
) -> None:
    """A sidecar-sourced table name containing a double-quote (bundle names
    cannot be pattern-gated) lands as a literal catalog name — the quote never
    breaks out of the CREATE TABLE / DESCRIBE identifier position."""
    evil_name = "records__actor\" ; ATTACH '/tmp/x.db' AS x; --"
    spec = table_spec(
        evil_name,
        "records",
        (
            column_spec("fork_path", "VARCHAR"),
            column_spec("record_id", "VARCHAR"),
            column_spec("record_index", "BIGINT"),
        ),
        record_kind="actor",
    )
    wt = working_table(
        spec, [{"fork_path": "trunk", "record_id": "a001", "record_index": 0}]
    )
    state = CorruptState(tables={evil_name: wt})
    source_sidecar = _source_sidecar(tmp_path)
    out_dir = tmp_path / "out"

    write_base_emit(state, source_sidecar, out_dir, marks=_MARKS, census_branch=None)

    import duckdb

    conn = duckdb.connect(str(out_dir / "run.duckdb"), read_only=True)
    try:
        names = {
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
            ).fetchall()
        }
    finally:
        conn.close()
    assert evil_name in names

    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert sidecar["tables"][0]["name"] == evil_name


def _write_spanning_through_engine(tmp_path: Path) -> tuple[Path, Path]:
    """Build the spanning fixture, materialize it through the engine's own
    `_materialize_state` and write it back unchanged; return (source, output)."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    build_spanning(src_dir)
    out_dir = tmp_path / "out"
    with open_emit(src_dir) as source:
        write_base_emit(
            _materialize_state(source),
            source.sidecar.raw,
            out_dir,
            marks=_MARKS,
            census_branch=None,
        )
    return src_dir, out_dir


def test_spanning_table_entries_round_trip_verbatim(tmp_path: Path) -> None:
    """Every spanning `tables[]` entry -- `engine_owned` true and false, table
    and column `engine_written`, `references_kinds`, `references_kind_column`
    and `ids_of_kind_in` all live -- is rewritten exactly as the source
    declared it."""
    src_dir, out_dir = _write_spanning_through_engine(tmp_path)
    source = json.loads((src_dir / "base.json").read_text(encoding="utf-8"))
    output = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))

    carried = {
        (attribute, json.dumps(column[attribute]))
        for table in source["tables"]
        for column in table["columns"]
        for attribute in (
            "engine_written",
            "references_kinds",
            "references_kind_column",
            "ids_of_kind_in",
        )
        if attribute in column
    }
    assert {attribute for attribute, _ in carried} == {
        "engine_written",
        "references_kinds",
        "references_kind_column",
        "ids_of_kind_in",
    }
    assert {t.get("engine_owned") for t in source["tables"]} >= {True, False}
    assert any("engine_written" in t for t in source["tables"])
    assert output["tables"] == source["tables"]


def test_unchanged_names_and_types_pass_c1_c3_c12(tmp_path: Path) -> None:
    """The spanning fixture through `_materialize_state` + `write_base_emit`,
    no name or type changed, passes C1, C3 and C12."""
    _, out_dir = _write_spanning_through_engine(tmp_path)
    with open_emit(out_dir) as emit:
        report = conformance.validate(emit)
    by_id = {result.check: result for result in report.results}
    for check_id in ("C1", "C3", "C12"):
        assert by_id[check_id].passed, f"{check_id}: {by_id[check_id].messages}"


def _carriage_state(
    columns: tuple[ColumnSpec, ...], *, engine_owned: bool | None = None
) -> CorruptState:
    """A one-table `engine__queue` state over `columns` (one row of NULLs past
    the identity columns), the table carrying `engine_owned` when given."""
    spec = replace(
        table_spec(
            "records__engine__queue",
            "records",
            (
                column_spec("fork_path", "VARCHAR"),
                column_spec("record_id", "VARCHAR"),
                *columns,
            ),
            record_kind="engine__queue",
        ),
        engine_owned=engine_owned,
    )
    row: dict[str, object] = {"fork_path": "trunk", "record_id": "q01"}
    row.update({col.name: None for col in columns})
    return CorruptState(tables={spec.name: working_table(spec, [row])})


def _written_table(tmp_path: Path, state: CorruptState) -> dict[str, Any]:
    """Write `state` and return its one `tables[]` entry."""
    out_dir = tmp_path / "out"
    write_base_emit(
        state, _source_sidecar(tmp_path), out_dir, marks=_MARKS, census_branch=None
    )
    sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    (table,) = sidecar["tables"]
    entry: dict[str, Any] = table
    return entry


_CARRIED_HEAD = replace(
    column_spec(
        "prop__head", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
    engine_written="capacity",
    references_kinds=("ward", "patient"),
    references_kind_column="ref_kind__head",
    ids_of_kind_in="prop__serves",
)
"""A column carrying all four carriage attributes, `references_kinds`
deliberately unsorted."""


@pytest.mark.parametrize("engine_owned", [True, False])
def test_table_engine_owned_round_trips_verbatim(
    tmp_path: Path, engine_owned: bool
) -> None:
    """A table's `engine_owned` -- true or false -- is written as carried."""
    table = _written_table(
        tmp_path, _carriage_state((_CARRIED_HEAD,), engine_owned=engine_owned)
    )
    assert table["engine_owned"] is engine_owned


def test_table_engine_written_round_trips_verbatim(tmp_path: Path) -> None:
    """A table's `engine_written` is written as carried."""
    state = _carriage_state((_CARRIED_HEAD,))
    (name, working) = next(iter(state.tables.items()))
    state.tables[name] = WorkingTable(
        spec=replace(working.spec, engine_written="roles"), data=working.data
    )
    assert _written_table(tmp_path, state)["engine_written"] == "roles"


def test_column_carriage_attributes_round_trip_verbatim(tmp_path: Path) -> None:
    """A column's `engine_written`, `references_kind_column` and
    `ids_of_kind_in` are written verbatim; `references_kinds` as its sorted
    list."""
    table = _written_table(tmp_path, _carriage_state((_CARRIED_HEAD,)))
    head = next(c for c in table["columns"] if c["name"] == "prop__head")
    assert head["engine_written"] == "capacity"
    assert head["references_kinds"] == ["patient", "ward"]
    assert head["references_kind_column"] == "ref_kind__head"
    assert head["ids_of_kind_in"] == "prop__serves"


def test_none_carriage_members_render_no_key(tmp_path: Path) -> None:
    """A table and column carrying none of the carriage attributes write none
    of their keys -- never `null`."""
    plain = column_spec("prop__note", "VARCHAR")
    table = _written_table(tmp_path, _carriage_state((plain,)))
    assert "engine_owned" not in table
    assert "engine_written" not in table
    note = next(c for c in table["columns"] if c["name"] == "prop__note")
    for attribute in (
        "engine_written",
        "references_kinds",
        "references_kind_column",
        "ids_of_kind_in",
    ):
        assert attribute not in note


def test_schema_drift_renamed_column_keeps_carriage_attributes(
    tmp_path: Path,
) -> None:
    """A `schema_drift`-renamed column carries its four carriage attributes
    under its new name."""
    renamed = replace(_CARRIED_HEAD, name="prop__front")
    table = _written_table(tmp_path, _carriage_state((renamed,)))
    columns_by_name = {c["name"]: c for c in table["columns"]}
    assert "prop__head" not in columns_by_name
    front = columns_by_name["prop__front"]
    assert front["engine_written"] == "capacity"
    assert front["references_kinds"] == ["patient", "ward"]
    assert front["references_kind_column"] == "ref_kind__head"
    assert front["ids_of_kind_in"] == "prop__serves"


def _write_surge_emit(dest: Path) -> None:
    """A conformant emit on `SURGE_BRANCH`: one listed `item` type, two
    records carrying a tracked `status` that may be emptied (with its history)
    and an untracked `label`."""
    fork_path = SURGE_BRANCH["fork_path"]
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__status",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
                may_be_emptied=True,
            ),
            prop_column(
                "prop__label",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    ids = ("i0", "i1")
    write_emit(
        dest,
        types=(item,),
        rows={
            "records__item": [
                {
                    **structural_row(record_id, n, 0, 0, "listed", None),
                    "fork_path": fork_path,
                    "prop__status": "open",
                    "prop__label": f"label {n}",
                }
                for n, record_id in enumerate(ids)
            ],
            "history": [
                {
                    **history_row("item", record_id, "status", 0, "open"),
                    "fork_path": fork_path,
                }
                for record_id in ids
            ],
        },
        branches=[SURGE_BRANCH],
    )


def _corrupt_surge_emit(tmp_path: Path) -> tuple[Path, Path]:
    """Write the surge emit and `corrupt` it with one `null_cells` act on every
    `label`; return (source, output)."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    _write_surge_emit(src_dir)
    out_dir = tmp_path / "out"
    config = CorruptConfig(
        seed=2,
        operations=[
            NullCells(
                kind="null_cells",
                target=Target(table="records__item", columns=["prop__label"]),
                amount=Amount(rate=1.0),
            )
        ],
    )
    with open_emit(src_dir) as source:
        corrupt_emit(source, config, out_dir)
    return src_dir, out_dir


def test_may_be_emptied_survives_corrupt(tmp_path: Path) -> None:
    """The output of `corrupt` marks `may_be_emptied` on the column its source
    marks, and on no other."""
    for emit_dir in _corrupt_surge_emit(tmp_path):
        with open_emit(emit_dir) as emit:
            marked = {
                column.name: column.may_be_emptied
                for column in emit.sidecar.columns("records__item")
                if column.may_be_emptied is not None
            }
        assert marked == {"prop__status": True}, emit_dir


def test_corrupt_over_non_root_emit_keeps_branches(tmp_path: Path) -> None:
    """`corrupt` over a non-root emit with one `null_cells` act writes a
    base.json whose `branches` equals the source's (forked_at included), and
    the output fails exactly the checks defects.json declares (impact `none`
    declares no check)."""
    src_dir, out_dir = _corrupt_surge_emit(tmp_path)

    source_sidecar = json.loads((src_dir / "base.json").read_text(encoding="utf-8"))
    output_sidecar = json.loads((out_dir / "base.json").read_text(encoding="utf-8"))
    assert source_sidecar["branches"] == [SURGE_BRANCH]
    assert output_sidecar["branches"] == source_sidecar["branches"]

    manifest = json.loads((out_dir / "defects.json").read_text(encoding="utf-8"))
    declared = {
        check for d in manifest["defects"] for check in d["impact"] if check != "none"
    }
    with open_emit(out_dir) as emit:
        report = conformance.validate(emit)
    assert {r.check for r in report.results if not r.passed} == declared
