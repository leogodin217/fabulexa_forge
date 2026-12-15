"""Tests for the types at the playback seam: an answer's Arrow fields name
exactly the types Arrow lost, and applying each gives the DuckDB export."""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.notices import discard_notice_sink
from _support.typed_rows import (
    ALL_VERSIONS,
    TYPED_COLUMNS,
    table_schema,
    table_texts,
    typed_select,
)
from _support.typed_world import (
    PRESENTATION_IDS,
    TRACKED_PROPERTIES,
    TYPED_SLICE_AT,
    write_typed_emit,
)

from fabulexa_forge import cli
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import ExportConfig, SourceConfig, SourceTableDecl
from fabulexa_forge.exporters.query_spec import query_parts_arrow
from fabulexa_forge.playback import (
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
)
from fabulexa_forge.playback.shaped import ShapedPlayback, open_shaped_playback
from fabulexa_forge.reader import open_emit
from fabulexa_forge.reader.carriage import DUCKDB_TYPE_KEY

from ._golden_cases import FIXTURES, GoldenFixture, every_atom_selection

if TYPE_CHECKING:
    from pathlib import Path

    import pyarrow as pa

    from fabulexa_forge.reader import Emit

_SOURCE_YAML = """
title: Test export
mode: source
source:
  tables:
    - {name: gadgets, kind: gadget}
    - {name: owners, kind: owner}
"""

_DIMENSIONAL_YAML = """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: gadgets
      role: fact
      source: {grain: records, kind: gadget}
      key: [id]
      columns:
        - {name: id, from: record_id}
        - {name: tag, from: prop__tag}
        - {name: big, from: prop__big}
        - {name: batch, from: prop__batch}
        - {name: qty, from: prop__qty}
"""

_GADGET_TYPES = {"tag": "UUID", "big": "HUGEINT", "batch": "UUID"}
"""The gadget's columns Arrow cannot carry, in either shape."""


def _entries(table: pa.Table) -> dict[str, str]:
    """Each field's `duckdb_type` entry, for the fields that have one."""
    key = DUCKDB_TYPE_KEY.encode()
    return {
        field.name: field.metadata[key].decode()
        for field in table.schema
        if field.metadata is not None and key in field.metadata
    }


def _load(database: Path, name: str, table: pa.Table) -> None:
    """Create `name` from an answer as a consumer does: cast each column whose
    field names a type."""
    entries = _entries(table)
    columns = ", ".join(
        f'CAST("{column}" AS {entries[column]}) AS "{column}"'
        if column in entries
        else f'"{column}"'
        for column in table.schema.names
    )
    with duckdb.connect(str(database)) as conn:
        conn.register("answer", table)
        conn.execute(f'CREATE TABLE "{name}" AS SELECT {columns} FROM answer')


def _open_shaped(emit: Emit, config: ExportConfig) -> ShapedPlayback:
    """A shaped head on the emit's own anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    return open_shaped_playback(
        emit, config, anchor, discard_notice_sink, supplements=()
    )


@pytest.fixture
def typed_emit(tmp_path: Path) -> Path:
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    return write_typed_emit(emit_dir, presentation_id_type="UUID", history_texts={})


@pytest.mark.parametrize("ask", ["state", "window"])
@pytest.mark.parametrize(
    "shape", [_SOURCE_YAML, _DIMENSIONAL_YAML], ids=["source", "dimensional"]
)
def test_answer_names_the_lost_types_and_loads_as_the_export(
    tmp_path: Path, typed_emit: Path, shape: str, ask: str
) -> None:
    config = tmp_path / "shape.yaml"
    config.write_text(shape, encoding="utf-8")
    exported = tmp_path / "export.duckdb"
    assert (
        cli.main(
            ["export", str(typed_emit), str(config), str(exported), "--fmt", "duckdb"]
        )
        == 0
    )

    with open_emit(typed_emit) as emit:
        head = _open_shaped(emit, load_export_config(config))
        if ask == "state":
            answers = head.state(TYPED_SLICE_AT)
        else:
            answers = head.window(0, TYPED_SLICE_AT + 1)

    loaded = tmp_path / "loaded.duckdb"
    for answer in answers:
        types = dict(table_schema(exported, answer.name))
        lost = {name: t for name, t in types.items() if t in ("UUID", "HUGEINT")}
        assert _entries(answer.table) == lost
        _load(loaded, answer.name, answer.table)
        assert table_schema(loaded, answer.name) == table_schema(exported, answer.name)
        assert sorted(table_texts(loaded, answer.name), key=repr) == sorted(
            table_texts(exported, answer.name), key=repr
        )
    gadgets = next(answer for answer in answers if answer.name == "gadgets")
    assert _entries(gadgets.table) == _GADGET_TYPES


def test_snapshot_state_has_no_entry(typed_emit: Path) -> None:
    """A snapshot renders every property and presentation id as text, whatever
    its type, so Arrow loses none of its columns' types."""
    selection = PlaybackSelection(
        records=tuple(
            RecordAtomSelection(kind=kind, properties=None, record_ids=None)
            for kind in ("gadget", "owner")
        ),
        memberships=(),
    )
    with open_emit(typed_emit) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        playback = open_playback(emit, selection, anchor, discard_notice_sink)
        snapshot = playback.seek(TYPED_SLICE_AT).snapshot()
        gadgets = snapshot.record_state("gadget")
        owners = snapshot.record_state("owner")
    assert _entries(gadgets) == {}
    assert _entries(owners) == {}
    tags = TRACKED_PROPERTIES["tag"].changed
    assert gadgets.column("prop__tag").to_pylist() == list(tags)
    assert owners.column("presentation_id").to_pylist() == list(
        PRESENTATION_IDS["UUID"]
    )


def test_multi_part_answer_names_the_lost_types(typed_emit: Path) -> None:
    parts = tuple(typed_select(TYPED_COLUMNS, {k: k}) for k in ALL_VERSIONS)
    with open_emit(typed_emit) as emit:
        table = query_parts_arrow(emit, parts)
    assert _entries(table) == {c.name: c.sql_type for c in TYPED_COLUMNS}
    for column in TYPED_COLUMNS:
        assert table.column(column.name).to_pylist() == list(column.texts)


@pytest.mark.parametrize(
    "fixture",
    [f for f in FIXTURES if f.name in ("spanning", "bed_world")],
    ids=lambda f: f.name,
)
def test_world_of_plain_types_has_no_entry(
    tmp_path: Path, fixture: GoldenFixture
) -> None:
    """Every snapshot table, and every kind's source table as `state` and
    `window` answer it."""
    with open_emit(fixture.build(tmp_path / "emit")) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        slice_at = emit.sidecar.branches()[0].slice_at
        selection = every_atom_selection(emit.sidecar)
        snapshot = (
            open_playback(emit, selection, anchor, discard_notice_sink)
            .seek(slice_at)
            .snapshot()
        )
        tables = [snapshot.record_state(record.kind) for record in selection.records]
        tables += [
            snapshot.membership_state(m.owner_kind, m.property_name)
            for m in selection.memberships
        ]
        shape = ExportConfig(
            title="Test export",
            mode="source",
            source=SourceConfig(
                tables=tuple(
                    SourceTableDecl(name=f"t_{record.kind}", kind=record.kind)
                    for record in selection.records
                )
            ),
        )
        head = _open_shaped(emit, shape)
        tables += [answer.table for answer in head.state(slice_at)]
        tables += [answer.table for answer in head.window(0, slice_at + 1)]
    assert len(tables) == len(selection.memberships) + 3 * len(selection.records)
    assert [
        field.metadata for table in tables for field in table.schema if field.metadata
    ] == []
