#!/usr/bin/env python
"""
Demo: the batched read surface, the DuckDB memory settings and the `ordered`
option of the fold builders.

Builds the recipe world emit, streams one fold through `query_batches` at
`batch_rows` 3 beside `query` (equal rows), shows the batched cursor's
`TimeZone` equals the zone the connection is pinned to, shows the connection's
`memory_limit` and `temp_directory` without and with the two environment
overrides, and prints a fold builder's text under `ordered=True` and
`ordered=False`.

Sprint: bounded-stream-engine
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/bounded-stream-engine/demos/phase_2_batched_reads.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path.cwd() / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.anchor import EffectiveAnchor  # noqa: E402
from fabulexa_forge.derivations.row_state_events import (  # noqa: E402
    build_row_state_events_sql,
)
from fabulexa_forge.reader.emit import (  # noqa: E402
    Emit,
    open_emit,
    pin_session_timezone,
)

PINNED_ZONE = "America/New_York"
BATCH_ROWS = 3
MEMORY_LIMIT_OVERRIDE = "64MiB"
SETTINGS_SQL = (
    "SELECT current_setting('memory_limit'), current_setting('temp_directory')"
)


def kind_fold(emit: Emit, kind: str, *, ordered: bool) -> str:
    """The row-state fold of `kind` over every property."""
    (branch,) = emit.sidecar.branches()
    properties = frozenset(
        column.name.removeprefix("prop__")
        for column in emit.sidecar.columns(f"records__{kind}")
        if column.name.startswith("prop__")
    )
    return build_row_state_events_sql(
        emit.sidecar,
        branch.fork_path,
        kind,
        properties,
        change_scope=properties,
        ordered=ordered,
        with_row_ordinal=False,
        record_identity=(),
        reconcile=None,
        selection=None,
    )


def largest_kind(emit: Emit) -> str:
    """The kind whose fold has the most rows, so the batches are several."""
    return max(
        emit.sidecar.record_kinds(),
        key=lambda kind: len(emit.query(kind_fold(emit, kind, ordered=True), ())),
    )


def show_batches(emit: Emit) -> bool:
    """Stream one fold in batches beside `query`; True when the rows are equal."""
    kind = largest_kind(emit)
    sql = kind_fold(emit, kind, ordered=True)
    print(f"the {kind} fold")
    batches = list(emit.query_batches(sql, (), BATCH_ROWS))
    batched_rows = [row for batch in batches for row in batch]
    whole = emit.query(sql, ())
    equal = batched_rows == whole
    print(f"query_batches at batch_rows {BATCH_ROWS}: {len(batches)} batches")
    print(f"    batch sizes {[len(batch) for batch in batches]}")
    print(f"    {len(batched_rows)} rows batched, {len(whole)} via query")
    print(f"    rows equal: {equal}")
    return equal and all(0 < len(batch) <= BATCH_ROWS for batch in batches)


def show_zone(emit: Emit) -> bool:
    """Pin the connection's zone; True when a batched cursor reports it."""
    zone = ZoneInfo(PINNED_ZONE)
    anchor = EffectiveAnchor(
        start_instant=datetime(2020, 1, 1, tzinfo=UTC), timezone=zone
    )
    pin_session_timezone(emit, anchor)
    ((connection_zone,),) = emit.query("SELECT current_setting('TimeZone')", ())
    (batch,) = emit.query_batches("SELECT current_setting('TimeZone')", (), 1)
    ((cursor_zone,),) = batch
    print(f"connection TimeZone: {connection_zone}")
    print(f"cursor TimeZone:     {cursor_zone}")
    return connection_zone == cursor_zone == PINNED_ZONE


def show_settings(
    label: str, emit: Emit, path_label: tuple[str, str]
) -> tuple[object, ...]:
    """Print the connection's and a batched cursor's memory settings.

    The temp directory prints with the process-specific path `path_label[0]`
    shown as `path_label[1]`, so two runs print the same bytes.
    """
    (connection,) = emit.query(SETTINGS_SQL, ())
    (batch,) = emit.query_batches(SETTINGS_SQL, (), 1)
    (cursor,) = batch
    print(label)
    for name, (limit, temp_directory) in (
        ("connection", connection),
        ("cursor", cursor),
    ):
        print(
            f"    {name:<10} memory_limit {limit!s:<12} temp_directory "
            f"{str(temp_directory).replace(*path_label)}"
        )
    return connection


def main() -> int:
    """Run the four demonstrations."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        plain_dir, override_dir = root / "plain", root / "override"
        build_recipe_emit(plain_dir)
        build_recipe_emit(override_dir)

        os.environ.pop("FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT", None)
        os.environ.pop("FABULEXA_FORGE_DUCKDB_TEMP_DIR", None)
        with open_emit(plain_dir) as emit:
            print("== batched reads")
            ok &= show_batches(emit)
            print("\n== session zone on the cursor")
            ok &= show_zone(emit)
            print("\n== memory settings")
            default_temp = (
                Path(tempfile.gettempdir()) / f"fabulexa-forge-duckdb-{os.getpid()}"
            )
            plain = show_settings(
                "without overrides",
                emit,
                (str(default_temp), "<tmp>/fabulexa-forge-duckdb-<pid>"),
            )
            ok &= plain[1] == str(default_temp) and default_temp.is_dir()

        spill_dir = root / "spill"
        os.environ["FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"] = MEMORY_LIMIT_OVERRIDE
        os.environ["FABULEXA_FORGE_DUCKDB_TEMP_DIR"] = str(spill_dir)
        try:
            with open_emit(override_dir) as emit:
                overridden = show_settings(
                    f"with FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT={MEMORY_LIMIT_OVERRIDE}"
                    " and FABULEXA_FORGE_DUCKDB_TEMP_DIR",
                    emit,
                    (str(spill_dir), "<root>/spill"),
                )
                ok &= overridden == ("64.0 MiB", str(spill_dir))

                print("\n== fold text, ordered=True")
                kind = largest_kind(emit)
                ordered_sql = kind_fold(emit, kind, ordered=True)
                print(ordered_sql)
                print("\n== fold text, ordered=False")
                unordered_sql = kind_fold(emit, kind, ordered=False)
                print(unordered_sql)
                ok &= ordered_sql.startswith(unordered_sql + " ORDER BY ")
        finally:
            os.environ.pop("FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT")
            os.environ.pop("FABULEXA_FORGE_DUCKDB_TEMP_DIR")

    if not ok:
        print("\nFAILURE: a demonstration did not hold")
        return 1
    print("\nSUCCESS: batched reads equal query, the cursor carries the pinned zone,")
    print("the memory settings follow the environment, and ordered=False drops")
    print("only the trailing ORDER BY")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
