"""Tests for Emit.query_batches: the batched read surface on a cursor of its own.

Verifies: nothing executes before the first pull; rows equal `query`'s, in
order, in non-empty batches of at most `batch_rows`; the cursor closes on
exhaustion and on `close()`; closing or collecting an answer after the emit is
closed raises nothing (Claim 2); the cursor carries the connection's pinned
session zone, so an anchored instant render equals `query`'s (Claim 2,
Decision 25) — checked in a child process started under TZ=UTC, since DuckDB
fixes its default zone at its first use in a process; two answers pulled alternately with `query` between pulls each
return their full result (Claim 3); a failing statement and a pull after the
emit is closed raise RunDatabaseError (Claim 4).
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

import duckdb
import pytest

from fabulexa_forge.anchor import EffectiveAnchor, anchor_temporal_expr
from fabulexa_forge.reader import emit as emit_module
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fabulexa_forge.anchor import TemporalGrain

DESCENDING_SQL = "SELECT range FROM range(?) ORDER BY range DESC"
"""Ten rows in a stated order once bound to 10; reads no emit table."""

ROW_COUNT = 10
"""The bind value of DESCENDING_SQL."""

NEW_YORK = "America/New_York"
"""The zone the connection is pinned to in the zone tests."""

NS_SOURCE = '"t"."ns"'
"""The sim-time column the instant renders read."""


def flatten(batches: Iterator[list[tuple[object, ...]]]) -> list[tuple[object, ...]]:
    """Every row of an answer, in batch order."""
    return [row for batch in batches for row in batch]


def is_closed(cursor: duckdb.DuckDBPyConnection) -> bool:
    """Whether a DuckDB cursor has been closed."""
    try:
        cursor.execute("SELECT 1")
    except duckdb.ConnectionException:
        return True
    return False


class CursorRecorder:
    """Stands in for `_open_batch_cursor`, recording every cursor it opens."""

    def __init__(self) -> None:
        self.cursors: list[duckdb.DuckDBPyConnection] = []
        self._open = emit_module._open_batch_cursor

    def __call__(
        self,
        conn: duckdb.DuckDBPyConnection,
        sql: str,
        parameters: tuple[object, ...],
    ) -> duckdb.DuckDBPyConnection:
        cursor = self._open(conn, sql, parameters)
        self.cursors.append(cursor)
        return cursor


def record_cursors(monkeypatch: pytest.MonkeyPatch) -> CursorRecorder:
    """Route query_batches' cursor opening through a recorder."""
    recorder = CursorRecorder()
    monkeypatch.setattr(emit_module, "_open_batch_cursor", recorder)
    return recorder


def new_york_anchor(grain: TemporalGrain | None) -> EffectiveAnchor:
    """An 1880-01-01 New York anchor: local mean time, before standard zones."""
    zone = ZoneInfo(NEW_YORK)
    return EffectiveAnchor(
        start_instant=datetime(1880, 1, 1, tzinfo=zone),
        timezone=zone,
        grain=grain,
    )


def instant_render_sql(anchor: EffectiveAnchor) -> str:
    """Each instant rendering of a few sim-time offsets, as text."""
    renders = ", ".join(
        f"CAST(({anchor_temporal_expr(anchor, NS_SOURCE, render)}) AS VARCHAR)"
        for render in ("timestamp", "timestamptz", "date", "time")
    )
    offsets = "(0), (59999999999), (3600000000000), (86399999999999)"
    return f'SELECT {renders} FROM (VALUES {offsets}) AS "t"("ns") ORDER BY "t"."ns"'


PINNED_READ_SCRIPT = """
import json, sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

from fabulexa_forge.anchor import EffectiveAnchor
from fabulexa_forge.reader.emit import open_emit, pin_session_timezone

emit_dir, zone_key, sql, batch_rows = sys.argv[1:]
zone = ZoneInfo(zone_key)
anchor = EffectiveAnchor(start_instant=datetime(2020, 1, 1, tzinfo=zone), timezone=zone)
default = duckdb.connect(":memory:").execute("SELECT current_setting('TimeZone')")
with open_emit(Path(emit_dir)) as emit:
    pin_session_timezone(emit, anchor)
    batched = [row for batch in emit.query_batches(sql, (), int(batch_rows)) for row in batch]
    whole = emit.query(sql, ())
print(json.dumps({"default_zone": default.fetchone()[0], "batched": batched, "whole": whole}))
"""
"""Pins an emit to a zone, then reads one statement through query_batches and
through `query`; prints DuckDB's unpinned zone and both answers as JSON."""


def read_pinned_under_utc(
    emit_dir: Path, sql: str, batch_rows: int
) -> dict[str, object]:
    """Run PINNED_READ_SCRIPT in a child process under TZ=UTC, the emit
    pinned to New York; its text values come back as JSON lists."""
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            PINNED_READ_SCRIPT,
            str(emit_dir),
            NEW_YORK,
            sql,
            str(batch_rows),
        ],
        env={**os.environ, "TZ": "UTC"},
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    result: dict[str, object] = json.loads(child.stdout)
    assert result["default_zone"] == "UTC", "the child's unpinned zone is not UTC"
    return result


def test_nothing_executes_before_the_first_pull(emit_dir: Path) -> None:
    """A failing statement raises RunDatabaseError only at the first pull."""
    with open_emit(emit_dir) as emit:
        answer = emit.query_batches("SELECT * FROM no_such_table", (), 2)
        with pytest.raises(RunDatabaseError, match="no_such_table"):
            next(answer)


@pytest.mark.parametrize("batch_rows", [1, 3, ROW_COUNT - 1, ROW_COUNT, 25])
def test_rows_equal_query_in_bounded_non_empty_batches(
    emit_dir: Path, batch_rows: int
) -> None:
    """Rows equal `query`'s in order; every batch is full but the last, which
    is non-empty."""
    with open_emit(emit_dir) as emit:
        batches = list(emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), batch_rows))
        whole = emit.query(DESCENDING_SQL, (ROW_COUNT,))
    assert [row for batch in batches for row in batch] == whole
    assert all(len(batch) == batch_rows for batch in batches[:-1])
    assert 0 < len(batches[-1]) <= batch_rows


def test_cursor_closes_on_exhaustion(
    emit_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Draining an answer closes its cursor."""
    recorder = record_cursors(monkeypatch)
    with open_emit(emit_dir) as emit:
        flatten(emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3))
        (cursor,) = recorder.cursors
        assert is_closed(cursor)


def test_cursor_closes_on_close(
    emit_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Closing a part-read answer closes its cursor."""
    recorder = record_cursors(monkeypatch)
    with open_emit(emit_dir) as emit:
        answer = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3)
        next(answer)
        (cursor,) = recorder.cursors
        assert not is_closed(cursor)
        answer.close()
        assert is_closed(cursor)


def test_closing_or_collecting_after_the_emit_closed_raises_nothing(
    emit_dir: Path,
) -> None:
    """A part-read answer and an unpulled one are closed, and a part-read one
    collected, after the emit was closed, without raising."""
    emit = open_emit(emit_dir)
    part_read = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3)
    next(part_read)
    collected = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3)
    next(collected)
    unpulled = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3)
    emit.close()
    part_read.close()
    unpulled.close()
    del collected
    gc.collect()


def test_cursor_carries_the_pinned_zone(emit_dir: Path) -> None:
    """Under TZ=UTC, a batched cursor reports the connection's pinned zone."""
    result = read_pinned_under_utc(emit_dir, "SELECT current_setting('TimeZone')", 1)
    assert result["batched"] == [[NEW_YORK]]


def test_minute_grain_instant_render_equals_query(emit_dir: Path) -> None:
    """Under TZ=UTC, an instant render at minute grain from an 1880 New York
    anchor reads the same through query_batches as through `query`."""
    result = read_pinned_under_utc(
        emit_dir, instant_render_sql(new_york_anchor("minute")), 2
    )
    assert result["batched"] == result["whole"]


def test_two_answers_pulled_alternately_with_queries_between(emit_dir: Path) -> None:
    """Two answers on one emit, pulled in turn with `query` calls between the
    pulls, each return their full result."""
    with open_emit(emit_dir) as emit:
        first = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 2)
        second = emit.query_batches("SELECT range FROM range(?)", (ROW_COUNT,), 3)
        first_rows: list[tuple[object, ...]] = []
        second_rows: list[tuple[object, ...]] = []
        for answer, rows in [(first, first_rows), (second, second_rows)] * ROW_COUNT:
            rows.extend(next(answer, []))
            assert emit.query("SELECT 42", ()) == [(42,)]
        expected_first = emit.query(DESCENDING_SQL, (ROW_COUNT,))
    assert first_rows == expected_first
    assert second_rows == [(n,) for n in range(ROW_COUNT)]


def test_pull_after_the_emit_closed_raises(emit_dir: Path) -> None:
    """Pulling an answer after the emit was closed raises RunDatabaseError,
    both before the first pull and part-way through."""
    emit = open_emit(emit_dir)
    unpulled = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3)
    part_read = emit.query_batches(DESCENDING_SQL, (ROW_COUNT,), 3)
    next(part_read)
    emit.close()
    with pytest.raises(RunDatabaseError):
        next(unpulled)
    with pytest.raises(RunDatabaseError):
        next(part_read)
