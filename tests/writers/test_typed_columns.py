"""Tests that both writers keep the type and the values of a column Arrow
cannot carry: every DuckDB write mode, the CSV text, and the reported types."""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING

import pytest
from _support.duckdb_introspect import constraint_types
from _support.table_shapes import bare_shape
from _support.typed_rows import (
    ALL_VERSIONS,
    HUGEINT_COLUMN,
    TYPED_COLUMNS,
    UUID_COLUMN,
    TypedColumn,
    table_schema,
    table_texts,
    typed_schema,
    typed_select,
    typed_texts,
)
from _support.typed_world import write_typed_emit

from exporters._emit_fixtures import build_test_emit
from fabulexa_forge import cli
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.exporters.query_spec import QuerySpec, TableKeys
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.writers.csv import write_csv
from fabulexa_forge.writers.duckdb import write_duckdb, write_duckdb_window

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Literal

    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.writers.relation import WrittenRelation

_SCHEMA = typed_schema(TYPED_COLUMNS)


def _write(
    emit: Emit,
    database: Path,
    parts: tuple[str, ...],
    mode: Literal["create", "append", "replace", "upsert"],
    upsert_key: tuple[str, ...] | None,
) -> WrittenRelation:
    """Apply one window holding the one table `t`."""
    spec = QuerySpec(
        table_name="t",
        parts=parts,
        write_mode=mode,
        shape=bare_shape("dimension"),
        upsert_key=upsert_key,
    )
    window = Window(index=None, start_ns=0, end_ns=1, label="w")
    return write_duckdb_window(emit, [spec], database, window, None)["t"]


# ---------------------------------------------------------------------------
# The DuckDB writer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "keys",
    [{}, {"t": TableKeys(primary_key=("k",), unique=(("a_uuid",),))}],
    ids=["created", "keyed"],
)
def test_created_table_keeps_types_and_values(
    tmp_path: Path, keys: dict[str, TableKeys]
) -> None:
    database = tmp_path / "out.duckdb"
    parts = (typed_select(TYPED_COLUMNS, ALL_VERSIONS),)
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = write_duckdb(emit, {"t": parts}, database, keys)["t"]
    assert table_schema(database, "t") == _SCHEMA
    assert table_texts(database, "t") == typed_texts(TYPED_COLUMNS, ALL_VERSIONS)
    assert (written.row_count, written.columns) == (4, _SCHEMA)
    assert ("PRIMARY KEY" in constraint_types(database, "t")) is bool(keys)


@pytest.mark.parametrize("column", [UUID_COLUMN, HUGEINT_COLUMN], ids=lambda c: c.name)
def test_typed_column_is_a_primary_key(tmp_path: Path, column: TypedColumn) -> None:
    """Neighbours are distinct keys; one value twice is a violation."""
    keys = {"t": TableKeys(primary_key=(column.name,), unique=())}
    with open_emit(build_test_emit(tmp_path)) as emit:
        distinct = (typed_select((column,), {0: 0, 1: 1, 2: 2}),)
        write_duckdb(emit, {"t": distinct}, tmp_path / "distinct.duckdb", keys)
        repeated = (typed_select((column,), {0: 0, 1: 0}),)
        with pytest.raises(ExportRuntimeError, match="(?i)duplicate key"):
            write_duckdb(emit, {"t": repeated}, tmp_path / "repeated.duckdb", keys)
    assert len(table_texts(tmp_path / "distinct.duckdb", "t")) == 3


@pytest.mark.parametrize(
    ("mode", "upsert_key", "left"),
    [
        ("append", None, {0: 0, 1: 1, 2: 2, 3: 3}),
        ("replace", None, {2: 2, 3: 3}),
        ("upsert", ("k",), {0: 0, 1: 1, 2: 2, 3: 3}),
    ],
)
def test_second_window_keeps_types_and_values(
    tmp_path: Path,
    mode: Literal["append", "replace", "upsert"],
    upsert_key: tuple[str, ...] | None,
    left: dict[int, int],
) -> None:
    """A window written into the table an earlier one created."""
    database = tmp_path / "warehouse.duckdb"
    first = (typed_select(TYPED_COLUMNS, {0: 0, 1: 1}),)
    second = (typed_select(TYPED_COLUMNS, {2: 2, 3: 3}),)
    with open_emit(build_test_emit(tmp_path)) as emit:
        _write(emit, database, first, mode, upsert_key)
        written = _write(emit, database, second, mode, upsert_key)
    assert table_schema(database, "t") == _SCHEMA
    assert table_texts(database, "t") == typed_texts(TYPED_COLUMNS, left)
    assert (written.row_count, written.columns) == (2, _SCHEMA)


@pytest.mark.parametrize("column", [UUID_COLUMN, HUGEINT_COLUMN], ids=lambda c: c.name)
@pytest.mark.parametrize("version", [0, 3], ids=["value", "null"])
def test_upsert_replaces_the_matching_row_and_no_other(
    tmp_path: Path, column: TypedColumn, version: int
) -> None:
    """Keyed on the typed column: the row with the same value goes, its
    neighbour (the same DOUBLE, for HUGEINT) and the others stay."""
    database = tmp_path / "warehouse.duckdb"
    first = (typed_select((column,), ALL_VERSIONS),)
    second = (typed_select((column,), {10: version}),)
    with open_emit(build_test_emit(tmp_path)) as emit:
        _write(emit, database, first, "upsert", (column.name,))
        _write(emit, database, second, "upsert", (column.name,))
    kept = {k: v for k, v in ALL_VERSIONS.items() if v != version}
    assert table_texts(database, "t") == typed_texts((column,), {**kept, 10: version})


@pytest.mark.parametrize("keyed", [False, True])
def test_multi_part_table_keeps_types_and_values(tmp_path: Path, keyed: bool) -> None:
    database = tmp_path / "out.duckdb"
    parts = tuple(typed_select(TYPED_COLUMNS, {k: k}) for k in ALL_VERSIONS)
    keys = {"t": TableKeys(primary_key=("k",), unique=())} if keyed else {}
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = write_duckdb(emit, {"t": parts}, database, keys)["t"]
    assert table_schema(database, "t") == _SCHEMA
    assert table_texts(database, "t") == typed_texts(TYPED_COLUMNS, ALL_VERSIONS)
    assert (written.row_count, written.columns) == (4, _SCHEMA)


@pytest.mark.parametrize("mode", ["create", "append", "replace", "upsert"])
def test_empty_result_keeps_its_types(
    tmp_path: Path, mode: Literal["create", "append", "replace", "upsert"]
) -> None:
    database = tmp_path / "warehouse.duckdb"
    empty = (typed_select(TYPED_COLUMNS, {}),)
    key = ("a_uuid",) if mode == "upsert" else None
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = _write(emit, database, empty, mode, key)
        if mode != "create":
            _write(emit, database, empty, mode, key)
    assert table_schema(database, "t") == _SCHEMA
    assert table_texts(database, "t") == []
    assert (written.row_count, written.columns) == (0, _SCHEMA)


@pytest.mark.parametrize("keyed", [False, True])
def test_names_differing_only_in_case_keep_both_columns(
    tmp_path: Path, keyed: bool
) -> None:
    """DuckDB renames the second column; the report names it as the table
    does, and each column keeps its own values."""
    first, second, *_ = UUID_COLUMN.texts
    sql = f"SELECT 1 AS k, '{first}'::UUID AS ref, '{second}'::UUID AS \"REF\""
    database = tmp_path / "out.duckdb"
    keys = {"t": TableKeys(primary_key=("k",), unique=())} if keyed else {}
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = write_duckdb(emit, {"t": (sql,)}, database, keys)["t"]
    assert [sql_type for _, sql_type in written.columns] == ["INTEGER", "UUID", "UUID"]
    assert written.columns == table_schema(database, "t")
    assert table_texts(database, "t") == [("1", first, second)]


def test_many_ordered_rows_keep_their_order(tmp_path: Path) -> None:
    count = 200_000
    sql = (
        "SELECT CAST((i * 7919) % 200000 AS HUGEINT) AS big"
        f" FROM range({count}) AS r(i) ORDER BY big DESC"
    )
    database = tmp_path / "out.duckdb"
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_duckdb(emit, {"t": (sql,)}, database, {})
    assert table_texts(database, "t") == [(str(n),) for n in range(count - 1, -1, -1)]


# ---------------------------------------------------------------------------
# The CSV writer
# ---------------------------------------------------------------------------


def test_csv_holds_each_value_s_duckdb_text(tmp_path: Path) -> None:
    """One part per row, so the header comes from the first part alone."""
    parts = tuple(typed_select(TYPED_COLUMNS, {k: k}) for k in ALL_VERSIONS)
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = write_csv(emit, "t", parts, tmp_path)
    with (tmp_path / "t.csv").open(encoding="utf-8", newline="") as handle:
        header, *rows = csv.reader(handle)
    assert header == [name for name, _ in _SCHEMA]
    assert rows == [
        ["" if text is None else text for text in row]
        for row in typed_texts(TYPED_COLUMNS, ALL_VERSIONS)
    ]
    assert (written.row_count, written.columns) == (4, _SCHEMA)


@pytest.mark.parametrize(
    ("sql_type", "values"),
    [
        (
            "TIMESTAMP_NS",
            {
                "2024-01-01 00:00:00.123456789": "2024-01-01 00:00:00.123456789",
                "2024-01-01 00:00:00.12": "2024-01-01 00:00:00.120000",
                "2024-01-01 00:00:00": "2024-01-01 00:00:00",
                "infinity": "infinity",
            },
        ),
        ("TIMESTAMP", {"-infinity": "-infinity", "2024-01-01": "2024-01-01 00:00:00"}),
        (
            "TIMESTAMPTZ",
            {
                "infinity": "infinity",
                "2024-01-01 00:00:00+00": "2024-01-01 00:00:00.000000+00:00",
            },
        ),
        ("DATE", {"infinity": "infinity", "2024-01-01": "2024-01-01"}),
        ("TIME", {"24:00:00": "24:00:00", "00:00:00": "00:00:00.000000"}),
    ],
)
def test_csv_holds_a_temporal_value_python_cannot(
    tmp_path: Path, sql_type: str, values: dict[str, str]
) -> None:
    """Such a value is its DuckDB text; its neighbours keep the pinned form."""
    parts = tuple(f"SELECT CAST('{text}' AS {sql_type}) AS v" for text in values)
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", (" UNION ALL ".join(parts),), tmp_path)
    with (tmp_path / "t.csv").open(encoding="utf-8", newline="") as handle:
        _, *rows = csv.reader(handle)
    assert rows == [[text] for text in values.values()]


# ---------------------------------------------------------------------------
# The export and its manifest
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("declare_keys", [False, True])
def test_manifest_names_the_types_the_table_has(
    tmp_path: Path, declare_keys: bool
) -> None:
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_typed_emit(emit_dir, presentation_id_type="UUID", history_texts={})
    config = tmp_path / "export.yaml"
    config.write_text(
        "title: Test export\nmode: source\nsource:\n  tables:\n"
        "    - {name: gadgets, kind: gadget}\n    - {name: owners, kind: owner}\n"
        f"  declare_keys: {str(declare_keys).lower()}\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.duckdb"
    assert (
        cli.main(["export", str(emit_dir), str(config), str(out), "--fmt", "duckdb"])
        == 0
    )
    manifest = json.loads(
        (tmp_path / "out-source-manifest.json").read_text(encoding="utf-8")
    )
    named = {
        table["name"]: tuple((c["name"], c["type"]) for c in table["columns"])
        for table in manifest["tables"]
    }
    assert named == {name: table_schema(out, name) for name in ("gadgets", "owners")}
    gadgets = dict(named["gadgets"])
    assert (gadgets["tag"], gadgets["big"], gadgets["batch"]) == (
        "UUID",
        "HUGEINT",
        "UUID",
    )
    assert "UUID" in dict(named["owners"]).values()
