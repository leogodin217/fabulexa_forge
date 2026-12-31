"""Tests for open_emit: file-location, JSON-parse, version gate, structural floor,
and DuckDB open.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from _support.json_keys_twin import MODE_CONFIGS, ROUND_ALONE, run_forge, write_sessions
from _support.sidecar_builder import UNSUPPORTED_VERSION_SENTINEL, Defect, write_emit

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader import (
    Emit,
    EmitNotFoundError,
    RunDatabaseError,
    RuntimeEnvironmentError,
    SidecarParseError,
    SidecarStructureError,
    UnsupportedBaseFormatVersionError,
    configured_connection,
    open_emit,
)

from ._emit_helpers import MINIMAL_TYPES, write_minimal_emit

if TYPE_CHECKING:
    from pathlib import Path


def _drop_first_table_columns(sidecar: dict[str, object]) -> dict[str, object]:
    """Remove the required 'columns' field from the sidecar's first table."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    del tables[0]["columns"]
    return sidecar


def _bogus_first_table_category(sidecar: dict[str, object]) -> dict[str, object]:
    """Set the sidecar's first table category to the out-of-set value 'bogus'."""
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    tables[0]["category"] = "bogus"
    return sidecar


# ---------------------------------------------------------------------------
# EmitNotFoundError cases
# ---------------------------------------------------------------------------


def test_missing_emit_dir_raises(tmp_path: Path) -> None:
    """A nonexistent emit_dir raises EmitNotFoundError."""
    nonexistent = tmp_path / "no_such_dir"
    with pytest.raises(EmitNotFoundError):
        open_emit(nonexistent)


def test_missing_run_duckdb_raises(tmp_path: Path) -> None:
    """An emit_dir with base.json but no run.duckdb raises EmitNotFoundError."""
    write_minimal_emit(tmp_path)
    (tmp_path / "run.duckdb").unlink()
    with pytest.raises(EmitNotFoundError):
        open_emit(tmp_path)


def test_missing_base_json_raises(tmp_path: Path) -> None:
    """An emit_dir with run.duckdb but no base.json raises EmitNotFoundError."""
    import duckdb

    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.close()
    with pytest.raises(EmitNotFoundError):
        open_emit(tmp_path)


# ---------------------------------------------------------------------------
# SidecarParseError
# ---------------------------------------------------------------------------


def test_invalid_json_raises_parse_error(tmp_path: Path) -> None:
    """A base.json that is not valid JSON raises SidecarParseError."""
    import duckdb

    (tmp_path / "base.json").write_text("{not valid json", encoding="utf-8")
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.close()
    with pytest.raises(SidecarParseError):
        open_emit(tmp_path)


# ---------------------------------------------------------------------------
# Version gate precedes structure and DB open
# ---------------------------------------------------------------------------


def test_unsupported_version_raises_before_db_open(tmp_path: Path) -> None:
    """An emit at the version-gate sentinel's out-of-range base_format_version
    raises UnsupportedBaseFormatVersionError before any DuckDB open (version
    gate precedes structure and DB open).
    """
    write_emit(
        tmp_path,
        types=MINIMAL_TYPES,
        rows={},
        base_format_version=UNSUPPORTED_VERSION_SENTINEL,
        defect=Defect("unsupported_version", schema_valid=False),
    )
    # Write garbage bytes for run.duckdb — if the DB were opened first, this would
    # produce RunDatabaseError. Getting UnsupportedBaseFormatVersionError confirms
    # the gate runs before the DB open.
    (tmp_path / "run.duckdb").write_bytes(b"not a db")
    with pytest.raises(UnsupportedBaseFormatVersionError) as exc_info:
        open_emit(tmp_path)
    assert exc_info.value.found_version == UNSUPPORTED_VERSION_SENTINEL


# ---------------------------------------------------------------------------
# SidecarStructureError
# ---------------------------------------------------------------------------


def test_below_floor_sidecar_raises_structure_error(tmp_path: Path) -> None:
    """A base.json that is valid JSON but below the structural floor raises
    SidecarStructureError.
    """
    # A table missing required 'columns' field
    write_emit(
        tmp_path,
        types=MINIMAL_TYPES,
        rows={},
        defect=Defect(
            "table_missing_columns",
            sidecar=_drop_first_table_columns,
            schema_valid=False,
        ),
    )
    with pytest.raises(SidecarStructureError):
        open_emit(tmp_path)


def test_out_of_set_category_raises_structure_error_not_conformance(
    tmp_path: Path,
) -> None:
    """An emit whose sidecar carries an out-of-set table category refuses at
    open with SidecarStructureError — the reclassified path; `validate` never
    reaches C1 for this case.
    """
    write_emit(
        tmp_path,
        types=MINIMAL_TYPES,
        rows={},
        defect=Defect(
            "out_of_set_category",
            sidecar=_bogus_first_table_category,
            schema_valid=False,
        ),
    )
    with pytest.raises(SidecarStructureError, match="bogus"):
        open_emit(tmp_path)


# ---------------------------------------------------------------------------
# RunDatabaseError for garbage DB bytes
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks={"unreadable"},
    reason="run.duckdb is garbage bytes, the file whose refusal the test asserts",
)
def test_garbage_db_raises_run_database_error(tmp_path: Path) -> None:
    """A run.duckdb with non-DuckDB garbage bytes raises RunDatabaseError."""
    write_minimal_emit(tmp_path)
    (tmp_path / "run.duckdb").write_bytes(b"this is not a duckdb file\x00\xff")
    with pytest.raises(RunDatabaseError):
        open_emit(tmp_path)


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


def test_well_formed_emit_opens(tmp_path: Path) -> None:
    """A well-formed emit returns an open Emit with correct emit_dir and sidecar."""
    write_minimal_emit(tmp_path)
    emit = open_emit(tmp_path)
    try:
        assert emit.emit_dir == tmp_path
        assert emit.sidecar is not None
        assert emit.sidecar.base_format_version == SUPPORTED_BASE_FORMAT_VERSION
    finally:
        emit.close()


def test_extra_sibling_files_ignored(tmp_path: Path) -> None:
    """Extra files alongside base.json and run.duckdb do not cause errors."""
    write_minimal_emit(tmp_path)
    (tmp_path / "README.txt").write_text("extra file", encoding="utf-8")
    (tmp_path / "bundle.json").write_text("{}", encoding="utf-8")
    with open_emit(tmp_path) as emit:
        assert emit.emit_dir == tmp_path


def test_emit_exposes_emit_dir_and_sidecar(tmp_path: Path) -> None:
    """Emit.emit_dir and Emit.sidecar are exposed after open_emit."""
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        assert isinstance(emit, Emit)
        assert emit.emit_dir == tmp_path
        tables = emit.sidecar.tables()
        assert len(tables) >= 1


# ---------------------------------------------------------------------------
# register_render_functions is called at open — the connection can evaluate
# a forge_json_keys call
# ---------------------------------------------------------------------------


def test_open_emit_connection_evaluates_forge_json_keys(tmp_path: Path) -> None:
    """open_emit registers the shared rendering scalar on the connection it
    creates: a `forge_json_keys` call evaluates directly on it."""
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query(
            "SELECT forge_json_keys(?, ?, ?, ?)",
            (
                '{"amount": 1.005}',
                '{"keep": null, "round": {"amount": 2}}',
                "amount",
                "orders",
            ),
        )
    assert rows == [('{"amount": 1.01}',)]


def test_open_emit_normal_reads_unaffected_by_registration(tmp_path: Path) -> None:
    """Registration is additive session setup: an ordinary query against the
    sidecar's own tables (unrelated to json_keys) still works
    unaffected — conformance and corrupter reads never call the scalar."""
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query('SELECT * FROM "history"', ())
    assert rows == []


# ---------------------------------------------------------------------------
# An error raised in a registered Python function carries no local path
# ---------------------------------------------------------------------------

_LOCAL_PATH_RE = re.compile(r"At:|\.py\b|\(\d+\): ")
"""A part of the trace DuckDB appends: its heading, a source file, a line."""

_REFUSED_CALL = """SELECT forge_json_keys(?, '{"keep": null, "round": {}}', 'c', 't')"""


def _read_all(emit: Emit, surface: str, payload: str) -> None:
    """Run the refused rendering of `payload` through one read surface."""
    if surface == "query_batches":
        list(emit.query_batches(_REFUSED_CALL, (payload,), 10))
    else:
        getattr(emit, surface)(_REFUSED_CALL, (payload,))


@pytest.mark.parametrize("surface", ["query", "query_typed", "query_batches"])
def test_python_function_error_drops_its_trace(tmp_path: Path, surface: str) -> None:
    """Every read surface reports the function's own message to its last
    character and none of the trace DuckDB appends, which the cause holds. A
    value that looks like a trace is part of the message and stays."""
    payload = "x\n\nAt:\n  /a/b.py(3): f\n"
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit, pytest.raises(RunDatabaseError) as excinfo:
        _read_all(emit, surface, payload)

    cause = str(excinfo.value.__cause__)
    message, separator, trace = cause.rpartition("\n\nAt:\n")
    assert separator and "_sql.py(" in trace
    assert str(excinfo.value) == f"{surface} failed: {message}"
    assert message.endswith(f"(value: {payload})")


@pytest.mark.parametrize("mode", sorted(MODE_CONFIGS))
def test_failed_run_prints_no_local_path(tmp_path: Path, mode: str) -> None:
    """An export and a stream that fail in the rendering function: nothing
    printed or written holds a source path, where DuckDB's own error does."""
    minimal = tmp_path / "minimal"
    minimal.mkdir()
    with open_emit(write_minimal_emit(minimal)) as emit:
        with pytest.raises(RunDatabaseError) as excinfo:
            _read_all(emit, "query", "[1]")
    assert _LOCAL_PATH_RE.search(str(excinfo.value.__cause__))

    broken = write_sessions(tmp_path / "emit", {"s1": "[1]"})
    written = run_forge(broken, MODE_CONFIGS[mode](ROUND_ALONE), tmp_path / "out")

    assert written.exit_code != 0
    assert written.printed.rstrip().endswith(
        "json_keys requires a JSON object payload (value: [1])"
    )
    assert not _LOCAL_PATH_RE.search(written.text())


# ---------------------------------------------------------------------------
# DuckDB thread cap on the emit connection: 4 by default, overridable by
# FABULEXA_FORGE_DUCKDB_THREADS, a bad value refused at open
# ---------------------------------------------------------------------------


def test_open_emit_caps_duckdb_threads_at_four_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the variable unset, the emit connection runs DuckDB at 4 threads,
    not DuckDB's core-count default."""
    monkeypatch.delenv("FABULEXA_FORGE_DUCKDB_THREADS", raising=False)
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query("SELECT current_setting('threads')", ())
    assert rows == [(4,)]


@pytest.mark.parametrize("value", ["1", "8"])
def test_open_emit_duckdb_threads_follow_the_variable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """A positive integer in FABULEXA_FORGE_DUCKDB_THREADS sets the emit
    connection's DuckDB thread count."""
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", value)
    write_minimal_emit(tmp_path)
    with open_emit(tmp_path) as emit:
        rows = emit.query("SELECT current_setting('threads')", ())
    assert rows == [(int(value),)]


@pytest.mark.parametrize("value", ["0", "-2", "", "four", "2.5", " 2"])
def test_open_emit_bad_duckdb_threads_value_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """Anything but a positive integer is refused with RuntimeEnvironmentError
    naming the variable and the value, before any connection opens."""
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", value)
    write_minimal_emit(tmp_path)
    with pytest.raises(RuntimeEnvironmentError) as excinfo:
        open_emit(tmp_path)
    message = str(excinfo.value)
    assert "FABULEXA_FORGE_DUCKDB_THREADS" in message
    assert repr(value) in message


# ---------------------------------------------------------------------------
# No extension is installed or loaded, whatever a statement names
# ---------------------------------------------------------------------------


def test_forges_connections_neither_install_nor_load_an_extension(
    tmp_path: Path,
) -> None:
    """On the emit connection and on a configured one; what DuckDB has built in works.
    Would catch: an export that depends on the home folder or the internet."""
    write_minimal_emit(tmp_path)
    settings = (
        "SELECT current_setting('autoinstall_known_extensions'),"
        " current_setting('autoload_known_extensions')"
    )
    built_in = (
        "SELECT json_extract_string('{\"a\": 1}', 'a'),"
        " (TIMESTAMPTZ '2024-01-01 00:00:00+00' AT TIME ZONE 'Asia/Tokyo')::VARCHAR,"
        " 'ä' < 'b' COLLATE de"
    )
    with open_emit(tmp_path) as emit, configured_connection(":memory:") as conn:
        for rows in (
            lambda sql: emit.query(sql, ()),
            lambda sql: conn.execute(sql).fetchall(),
        ):
            assert rows(settings) == [(False, False)]
            assert rows(built_in) == [("1", "2024-01-01 09:00:00", True)]
