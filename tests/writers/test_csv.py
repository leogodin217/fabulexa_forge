"""Tests for write_csv.

Verifies: header + typed values written, zero-row yields header-only file,
return value is row count, ExportRuntimeError on failure.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pytest
from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from exporters._emit_fixtures import build_test_emit
from fabulexa_forge import cli
from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.errors import ExportRuntimeError
from fabulexa_forge.reader.emit import open_emit, pin_session_timezone
from fabulexa_forge.writers.csv import csv_output_paths, write_csv


def test_write_csv_writes_header_and_rows(tmp_path: Path) -> None:
    """write_csv writes a header row plus typed data rows."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = 'SELECT fork_path, record_id FROM "records__entity" ORDER BY record_id'
        written = write_csv(emit, "dim_entity", (sql,), out_dir)

    assert written.row_count == 2
    csv_path = out_dir / "dim_entity.csv"
    assert csv_path.exists()
    rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert rows[0] == ["fork_path", "record_id"]
    assert rows[1] == ["trunk", "e001"]
    assert rows[2] == ["trunk", "e002"]


def test_write_csv_zero_row_yields_header_only(tmp_path: Path) -> None:
    """A zero-row query writes a header-only file (not an empty file)."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = 'SELECT record_id FROM "records__entity" WHERE 1=0'
        written = write_csv(emit, "empty_table", (sql,), out_dir)

    assert written.row_count == 0
    csv_path = out_dir / "empty_table.csv"
    assert csv_path.exists()
    rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 1
    assert rows[0] == ["record_id"]


def test_write_csv_returns_row_count(tmp_path: Path) -> None:
    """write_csv returns the exact number of data rows (not counting header)."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = 'SELECT record_id FROM "history" ORDER BY record_id'
        written = write_csv(emit, "history_table", (sql,), out_dir)

    # 7 = the fixture's five creation seeds for j001 (state, run, capacity units,
    # allocated, queue at 5) plus its two state writes (in_progress 15, completed 25).
    assert written.row_count == 7


def test_write_csv_filename_is_table_name_dot_csv(tmp_path: Path) -> None:
    """The output file is named <table_name>.csv."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = 'SELECT record_id FROM "records__entity" ORDER BY record_id'
        write_csv(emit, "my_custom_table", (sql,), out_dir)

    assert (out_dir / "my_custom_table.csv").exists()


def test_write_csv_failure_raises_export_runtime_error(tmp_path: Path) -> None:
    """A write failure (non-existent output directory) raises ExportRuntimeError."""
    emit_dir = build_test_emit(tmp_path)
    bad_dir = tmp_path / "nonexistent" / "deeply" / "nested"

    with open_emit(emit_dir) as emit:
        sql = 'SELECT record_id FROM "records__entity"'
        with pytest.raises(ExportRuntimeError):
            write_csv(emit, "t", (sql,), bad_dir)


def test_write_csv_null_value_renders_empty_field(tmp_path: Path) -> None:
    """A NULL column value renders as an empty CSV field (the _format_value
    invalid-scalar -> None branch), never the string 'None'."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = (
            "SELECT record_id, CAST(NULL AS VARCHAR) AS null_col"
            ' FROM "records__entity" ORDER BY record_id'
        )
        written = write_csv(emit, "null_table", (sql,), out_dir)

    assert written.row_count == 2
    csv_path = out_dir / "null_table.csv"
    rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert rows[0] == ["record_id", "null_col"]
    assert rows[1] == ["e001", ""]
    assert rows[2] == ["e002", ""]


def test_write_csv_query_failure_raises_export_runtime_error(tmp_path: Path) -> None:
    """A query-execution failure (bad column) raises ExportRuntimeError, per
    the documented contract — not the reader's RunDatabaseError."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = 'SELECT nonexistent_column FROM "records__entity"'
        with pytest.raises(ExportRuntimeError):
            write_csv(emit, "t", (sql,), out_dir)


# ---------------------------------------------------------------------------
# Pinned temporal text forms — DATE / TIME / TIMESTAMPTZ / INTERVAL
# ---------------------------------------------------------------------------


_NEW_YORK = EffectiveAnchor(
    start_instant=datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc),
    timezone=ZoneInfo("America/New_York"),
)


def _rows(csv_path: Path) -> list[list[str]]:
    return list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))


def test_write_csv_date_form(tmp_path: Path) -> None:
    """A DATE column serializes as YYYY-MM-DD."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        write_csv(emit, "t", ("SELECT DATE '2024-01-15' AS d",), out_dir)

    assert _rows(out_dir / "t.csv") == [["d"], ["2024-01-15"]]


def test_write_csv_time_form(tmp_path: Path) -> None:
    """A TIME column serializes as HH:MM:SS.ffffff, fixed six-digit µs."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        write_csv(emit, "t", ("SELECT TIME '13:45:30.123456' AS t",), out_dir)

    assert _rows(out_dir / "t.csv") == [["t"], ["13:45:30.123456"]]


def test_write_csv_timestamptz_form(tmp_path: Path) -> None:
    """A TIMESTAMPTZ column serializes as local wall clock + offset in the
    pinned (anchor) zone, regardless of what zone the value was authored in."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        pin_session_timezone(emit, _NEW_YORK)
        write_csv(
            emit,
            "t",
            ("SELECT TIMESTAMPTZ '2024-01-15 13:45:30.123456-05:00' AS tz",),
            out_dir,
        )

    assert _rows(out_dir / "t.csv") == [["tz"], ["2024-01-15 13:45:30.123456-05:00"]]


def test_write_csv_interval_form_positive_over_24h(tmp_path: Path) -> None:
    """A positive INTERVAL serializes as H:MM:SS.ffffff with an unbounded
    (>24) hours field and no day component."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT INTERVAL '90000123456 microseconds' AS iv"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["iv"], ["25:00:00.123456"]]


def test_write_csv_interval_form_negative(tmp_path: Path) -> None:
    """A negative INTERVAL keeps its sign in the rendered text form."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT -INTERVAL '90000123456 microseconds' AS iv"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["iv"], ["-25:00:00.123456"]]


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("109 days 09:52:07.299783", "109 days 09:52:07.299783"),
        ("-109 days -09:52:07.299783", "-109 days -09:52:07.299783"),
        ("1 day -00:00:01", "1 day -00:00:01"),
        ("14 months 3 days", "1 year 2 months 3 days"),
        ("-1 month 2 hours", "-1 month 02:00:00"),
        ("33 hours", "33:00:00.000000"),
        ("0 days", "0:00:00.000000"),
    ],
)
def test_write_csv_interval_keeps_days_and_months(
    tmp_path: Path, value: str, text: str
) -> None:
    """A length with days or months is DuckDB's text, one without keeps the
    hours form, in one column beside a NULL; each casts back to the value, its
    months, days and time apart (`=` alone takes 24 hours for a day)."""
    sql = (
        f"SELECT * FROM (VALUES (0, INTERVAL '{value}'), (1, NULL),"
        " (2, INTERVAL '5 hours'), (3, INTERVAL '2 days')) AS t(k, v) ORDER BY k"
    )
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", (sql,), tmp_path)

    assert _rows(tmp_path / "t.csv") == [
        ["k", "v"],
        ["0", text],
        ["1", ""],
        ["2", "5:00:00.000000"],
        ["3", "2 days"],
    ]
    with duckdb.connect(":memory:") as conn:
        answer = conn.execute(
            f"SELECT CAST(CAST(? AS INTERVAL) AS VARCHAR),"
            f" CAST(INTERVAL '{value}' AS VARCHAR)",
            [text],
        ).fetchone()
    assert answer is not None
    assert answer[0] == answer[1]


def test_write_csv_new_types_null_renders_empty_field(tmp_path: Path) -> None:
    """NULL DATE / TIME / TIMESTAMPTZ / INTERVAL render as today's empty
    NULL field, exactly like every other type's NULL."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = (
            "SELECT CAST(NULL AS DATE) AS d, CAST(NULL AS TIME) AS t,"
            " CAST(NULL AS TIMESTAMPTZ) AS tz, CAST(NULL AS INTERVAL) AS iv"
        )
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["d", "t", "tz", "iv"], ["", "", "", ""]]


def test_write_csv_timestamp_form_unchanged(tmp_path: Path) -> None:
    """The existing (non-tz) TIMESTAMP form stays byte-identical."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT TIMESTAMP '2024-01-15 13:45:30.123456' AS ts"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["ts"], ["2024-01-15 13:45:30.123456"]]


def test_write_csv_double_form_unchanged(tmp_path: Path) -> None:
    """The existing DOUBLE form stays byte-identical."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT CAST(3.14 AS DOUBLE) AS d"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["d"], ["3.14"]]


# ---------------------------------------------------------------------------
# Pinned decimal text form — DECIMAL(p, s)
# ---------------------------------------------------------------------------


def test_write_csv_decimal_form(tmp_path: Path) -> None:
    """A DECIMAL(7,2) column renders sign + exactly 2 fraction digits."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT CAST(1234.5 AS DECIMAL(7,2)) AS amount"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["amount"], ["1234.50"]]


def test_write_csv_decimal_scale_zero_renders_bare_integer(tmp_path: Path) -> None:
    """A DECIMAL(4,0) column renders a bare (negative) integer, no decimal
    point."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT CAST(-17 AS DECIMAL(4,0)) AS amount"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["amount"], ["-17"]]


def test_write_csv_decimal_large_value_no_exponent(tmp_path: Path) -> None:
    """A large-magnitude DECIMAL value renders plain fixed-point text —
    never exponent notation."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT CAST(123456789012.3400 AS DECIMAL(18,4)) AS amount"
        write_csv(emit, "t", (sql,), out_dir)

    rows = _rows(out_dir / "t.csv")
    assert rows == [["amount"], ["123456789012.3400"]]
    assert "e" not in rows[1][0].lower()


def test_write_csv_decimal_null_renders_empty_field(tmp_path: Path) -> None:
    """A NULL DECIMAL value renders as today's empty NULL field, like every
    other type's NULL."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = "SELECT 1 AS k, CAST(NULL AS DECIMAL(7,2)) AS amount"
        write_csv(emit, "t", (sql,), out_dir)

    assert _rows(out_dir / "t.csv") == [["k", "amount"], ["1", ""]]


# ---------------------------------------------------------------------------
# Plain types, BLOB, and nested types
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "text"),
    [
        ("true", "True"),
        ("CAST(-7 AS BIGINT)", "-7"),
        ("CAST(0.5 AS FLOAT)", "0.5"),
        ("CAST(1e300 AS DOUBLE)", "1e+300"),
        ("'a, \"b\"'", 'a, "b"'),
        ("'[1, 2]'", "[1, 2]"),
    ],
)
def test_write_csv_plain_type_forms(tmp_path: Path, value: str, text: str) -> None:
    """A type with no pinned form is written as Python's text of the value."""
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", (f"SELECT {value} AS v",), tmp_path)

    assert _rows(tmp_path / "t.csv") == [["v"], [text]]


def test_write_csv_blob_form(tmp_path: Path) -> None:
    """A BLOB is lowercase hex, two digits a byte."""
    sql = (
        "SELECT i, v FROM (VALUES (0, '\\xAB\\x00\\x0F'::BLOB), (1, 'az'::BLOB),"
        " (2, NULL)) AS t(i, v) ORDER BY i"
    )
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = write_csv(emit, "t", (sql,), tmp_path)

    assert _rows(tmp_path / "t.csv")[1:] == [
        ["0", "ab000f"],
        ["1", "617a"],
        ["2", ""],
    ]
    assert dict(written.columns)["v"] == "BLOB"


_EMPTY_VALUES_SQL = (
    "SELECT k, a_text, a_blob, a_list FROM (VALUES"
    " (0, '', ''::BLOB, ['']), (1, NULL, NULL, NULL),"
    " (2, 'x', 'z'::BLOB, ['', NULL])) AS t(k, a_text, a_blob, a_list) ORDER BY k"
)
"""An empty value, a missing one and an ordinary one of each type."""


def test_write_csv_tells_an_empty_value_from_a_missing_one(tmp_path: Path) -> None:
    """An empty text or BLOB is `""`, a NULL nothing; inside a list DuckDB's
    text stands. DuckDB reads the file back to the same values."""
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", (_EMPTY_VALUES_SQL,), tmp_path)

    path = tmp_path / "t.csv"
    assert path.read_bytes().decode() == (
        'k,a_text,a_blob,a_list\r\n0,"","",[\'\']\r\n1,,,\r\n2,x,7a,"[\'\', NULL]"\r\n'
    )
    with duckdb.connect(":memory:") as conn:
        read_back = conn.execute(
            "SELECT CAST(k AS INTEGER), a_text, from_hex(a_blob),"
            " CAST(a_list AS VARCHAR[])"
            " FROM read_csv(?, all_varchar = true, allow_quoted_nulls = false)",
            [str(path)],
        ).fetchall()
        assert read_back == conn.execute(_EMPTY_VALUES_SQL).fetchall()


@pytest.mark.parametrize("column", ["a_text", "a_blob"])
def test_write_csv_one_column_missing_value_is_an_empty_line(
    tmp_path: Path, column: str
) -> None:
    """In a table of one column too: `""` for the empty value, an empty line for
    the missing one, which DuckDB reads as a row."""
    with open_emit(build_test_emit(tmp_path)) as emit:
        sql = f"SELECT {column} FROM ({_EMPTY_VALUES_SQL}) ORDER BY k"
        written = write_csv(emit, "t", (sql,), tmp_path)

    path = tmp_path / "t.csv"
    last = {"a_text": "x", "a_blob": "7a"}[column]
    assert path.read_bytes().decode() == f'{column}\r\n""\r\n\r\n{last}\r\n'
    with duckdb.connect(":memory:") as conn:
        read_back = conn.execute(
            f"SELECT {column} FROM read_csv(?, header = true, all_varchar = true,"
            " allow_quoted_nulls = false)",
            [str(path)],
        ).fetchall()
    assert read_back == [("",), (None,), (last,)]
    assert written.row_count == 3


@pytest.mark.parametrize(
    ("sql_type", "value", "text"),
    [
        ("INTEGER[]", "[1, NULL, 3]", "[1, NULL, 3]"),
        ("INTEGER[]", "[]", "[]"),
        ("INTEGER[]", "NULL", ""),
        ("VARCHAR[]", "['a, b', 'NULL', NULL]", "['a, b', 'NULL', NULL]"),
        ("INTEGER[2]", "[1, NULL]", "[1, NULL]"),
        ("INTEGER[2]", "NULL", ""),
        (
            "STRUCT(a INTEGER, b VARCHAR)",
            "{'a': 1, 'b': NULL}",
            "{'a': 1, 'b': NULL}",
        ),
        ("STRUCT(a INTEGER, b VARCHAR)", "NULL", ""),
        ("STRUCT(a INTEGER)[]", "[{'a': 1}, NULL]", "[{'a': 1}, NULL]"),
        ("MAP(VARCHAR, INTEGER)", "MAP {'x': 1, 'y': NULL}", "{x=1, y=NULL}"),
        ("MAP(VARCHAR, INTEGER)", "NULL", ""),
        (
            "TIMESTAMP WITH TIME ZONE[]",
            "['2024-07-05 12:00:00+00', '2024-01-05 12:00:00+00', NULL]",
            "['2024-07-05 08:00:00-04', '2024-01-05 07:00:00-05', NULL]",
        ),
        ("BLOB[]", "['\\xABz'::BLOB]", "[\\xABz]"),
        ("BIT[]", "['0101', NULL]", "[0101, NULL]"),
        ("TIME WITH TIME ZONE[]", "['12:00:00+05:30']", "['12:00:00+05:30']"),
        (
            "UUID[]",
            "['abcdef00-0000-4000-8000-000000000001']",
            "[abcdef00-0000-4000-8000-000000000001]",
        ),
    ],
)
def test_write_csv_nested_form(
    tmp_path: Path, sql_type: str, value: str, text: str
) -> None:
    """A nested cell is DuckDB's text of it in the session's zone, which casts
    back to the value; the reported type stays the nested one."""
    typed = f"CAST({value} AS {sql_type})"
    with open_emit(build_test_emit(tmp_path)) as emit:
        pin_session_timezone(emit, _NEW_YORK)
        written = write_csv(emit, "t", (f"SELECT 0 AS k, {typed} AS v",), tmp_path)

    ((_, cell),) = _rows(tmp_path / "t.csv")[1:]
    assert cell == text
    assert dict(written.columns)["v"] == sql_type
    with duckdb.connect(":memory:") as conn:
        conn.execute("SET TimeZone = 'America/New_York'")
        read_back = f"CAST(NULLIF(?, '') AS {sql_type})"
        answer = conn.execute(
            f"SELECT COALESCE(CAST({typed} AS VARCHAR), ''),"
            f" {read_back} IS NOT DISTINCT FROM {typed}",
            [cell],
        ).fetchone()
    assert answer == (cell, True)


def test_write_csv_nested_rows_keep_their_order(tmp_path: Path) -> None:
    """Over more rows than are converted at a time, NULL cells between them."""
    count = 70_000
    sql = (
        "SELECT i, CASE WHEN i % 7 = 0 THEN NULL ELSE [i, i + 1] END AS v"
        f" FROM range({count}) AS r(i) ORDER BY i"
    )
    with open_emit(build_test_emit(tmp_path)) as emit:
        write_csv(emit, "t", (sql,), tmp_path)

    assert _rows(tmp_path / "t.csv")[1:] == [
        [str(i), "" if i % 7 == 0 else f"[{i}, {i + 1}]"] for i in range(count)
    ]


def test_export_manifest_names_the_nested_type(tmp_path: Path) -> None:
    """A CSV export's manifest states the column's type, not its cells' text."""
    emit_dir, out = tmp_path / "emit", tmp_path / "out"
    emit_dir.mkdir()
    row = structural_row("d1", 0, 0, 0, "arrives:listed", 0)
    write_emit(
        emit_dir,
        types=(
            TypeDecl(
                name="device",
                role="dimension",
                origins=(OriginDecl("arrives:listed", "arrives", name="listed"),),
                properties=(
                    prop_column(
                        "prop__ports",
                        "BIGINT[]",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
        ),
        rows={"records__device": [row | {"prop__ports": [80, None]}]},
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    config = tmp_path / "export.yaml"
    config.write_text(
        "title: Test export\nmode: source\nsource:\n  tables:\n"
        "    - {name: devices, kind: device, columns: [prop__ports]}\n",
        encoding="utf-8",
    )

    argv = ["export", str(emit_dir), str(config), str(out), "--fmt", "csv"]
    assert cli.main(argv) == 0

    (manifest_path,) = out.glob("*manifest.json")
    (table,) = json.loads(manifest_path.read_text(encoding="utf-8"))["tables"]
    types = {column["name"]: column["type"] for column in table["columns"]}
    header, cells = _rows(out / "devices.csv")
    assert types["ports"] == "BIGINT[]"
    assert dict(zip(header, cells, strict=True))["ports"] == "[80, NULL]"


# ---------------------------------------------------------------------------
# csv_output_paths
# ---------------------------------------------------------------------------


def test_csv_output_paths_no_window_label(tmp_path: Path) -> None:
    """With window_label=None, every path is <out>/<table>.csv, in
    table_names order."""
    out = tmp_path / "out"

    paths = csv_output_paths(out, ["dim_a", "dim_b"], None)

    assert paths == (out / "dim_a.csv", out / "dim_b.csv")


def test_csv_output_paths_with_window_label(tmp_path: Path) -> None:
    """With a window_label, every path is <out>/<label>/<table>.csv."""
    out = tmp_path / "out"

    paths = csv_output_paths(out, ["dim_a", "dim_b"], "w0")

    assert paths == (out / "w0" / "dim_a.csv", out / "w0" / "dim_b.csv")


def test_csv_output_paths_matches_write_csv_actual_file(tmp_path: Path) -> None:
    """write_csv's actual output file equals csv_output_paths' answer for
    that table."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    with open_emit(emit_dir) as emit:
        sql = 'SELECT record_id FROM "records__entity" ORDER BY record_id'
        write_csv(emit, "dim_entity", (sql,), out_dir)

    (expected_path,) = csv_output_paths(out_dir, ["dim_entity"], None)
    assert expected_path.exists()
    assert expected_path == out_dir / "dim_entity.csv"


def test_write_csv_concatenates_parts_in_order(tmp_path: Path) -> None:
    """A multi-part table (a journey's one part per lifecycle) writes one
    header, then each part's rows after the last's, in part order — not
    re-sorted — and reports the rows summed; an empty part adds none."""
    emit_dir = build_test_emit(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    select = 'SELECT record_id FROM "records__entity" WHERE record_id = '

    with open_emit(emit_dir) as emit:
        written = write_csv(
            emit,
            "t",
            (f"{select}'e002'", f"{select}'none'", f"{select}'e001'"),
            out_dir,
        )

    assert written.row_count == 2
    assert written.columns == (("record_id", "VARCHAR"),)
    rows = list(
        csv.reader((out_dir / "t.csv").read_text(encoding="utf-8").splitlines())
    )
    assert rows == [["record_id"], ["e002"], ["e001"]]


def test_write_csv_one_column_over_parts_and_batches(tmp_path: Path) -> None:
    """One column over an empty part between two others and more rows than are
    rendered at a time: no line of a missing value is lost at an edge, the last
    row's included."""
    part = (
        "SELECT CASE i % 3 WHEN 0 THEN NULL WHEN 1 THEN '' ELSE 'x' END AS v"
        " FROM range({}) AS r(i) ORDER BY i"
    )
    with open_emit(build_test_emit(tmp_path)) as emit:
        written = write_csv(
            emit, "t", (part.format(70_000), part.format(0), part.format(1)), tmp_path
        )

    first = '\r\n""\r\nx\r\n' * 23_333 + "\r\n"
    text = (tmp_path / "t.csv").read_bytes().decode()
    assert text == "v\r\n" + first + "\r\n"
    assert written.row_count == 70_001


def test_write_csv_streams_batches_to_the_same_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A part read in many small batches, written as each is fetched, is the
    file one batch writes: batch edges leave no mark."""
    emit_dir = build_test_emit(tmp_path)
    sql = (
        "SELECT i AS n, CASE WHEN i % 3 = 0 THEN NULL ELSE 'v,' || i END AS label,"
        " CAST(i AS DOUBLE) / 7 AS ratio FROM range(5000) AS r(i) ORDER BY n"
    )
    whole_dir, small_dir = tmp_path / "whole", tmp_path / "small"
    whole_dir.mkdir()
    small_dir.mkdir()

    with open_emit(emit_dir) as emit:
        whole = write_csv(emit, "t", (sql, sql), whole_dir)
        monkeypatch.setattr("fabulexa_forge.writers.csv._ROWS_PER_CHUNK", 3)
        small = write_csv(emit, "t", (sql, sql), small_dir)

    assert whole == small
    assert small.row_count == 10_000
    assert (small_dir / "t.csv").read_bytes() == (whole_dir / "t.csv").read_bytes()
