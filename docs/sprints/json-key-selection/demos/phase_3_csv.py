#!/usr/bin/env python
"""
Demo: a CSV cell of a list, struct or map is DuckDB's own text, and a BLOB is hex.

One query with a list of instants, a struct, a map and a BLOB is written to CSV
in a New York session. DuckDB then reads the file back into the declared types,
and every value equals the one the query returned.

Sprint: json-key-selection
Phase: 3

Run from the worktree root:
    uv run python docs/sprints/json-key-selection/demos/phase_3_csv.py
"""

from __future__ import annotations

import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb

sys.path.insert(0, str(Path.cwd() / "tests"))

from exporters._emit_fixtures import build_test_emit  # noqa: E402
from fabulexa_forge.anchor import EffectiveAnchor  # noqa: E402
from fabulexa_forge.reader.emit import open_emit, pin_session_timezone  # noqa: E402
from fabulexa_forge.writers.csv import write_csv  # noqa: E402

ZONE = "America/New_York"

QUERY = r"""
SELECT * FROM (VALUES
  (1,
   [TIMESTAMPTZ '2024-07-05 12:00:00+00', TIMESTAMPTZ '2024-01-05 12:00:00+00'],
   {'city': 'Troy, NY', 'floor': NULL},
   MAP {'red': 2, 'blue': 5},
   '\xAB\x00z'::BLOB),
  (2, [], NULL, MAP {}, NULL)
) AS t(id, seen_at, address, stock, badge)
"""

READ_BACK = """
SELECT CAST(id AS INTEGER) AS id,
       CAST(seen_at AS TIMESTAMPTZ[]) AS seen_at,
       CAST(address AS STRUCT(city VARCHAR, floor INTEGER)) AS address,
       CAST(stock AS MAP(VARCHAR, INTEGER)) AS stock,
       unhex(badge) AS badge
FROM read_csv(?, header = true, all_varchar = true)
"""


def main() -> int:
    """Write the query to CSV, show the file, and read it back."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        anchor = EffectiveAnchor(
            start_instant=datetime(2024, 1, 1, tzinfo=timezone.utc),
            timezone=ZoneInfo(ZONE),
        )
        with open_emit(build_test_emit(work)) as emit:
            pin_session_timezone(emit, anchor)
            written = write_csv(emit, "visits", (QUERY,), work)
        path = work / "visits.csv"

        print("1. The types the manifest names")
        for name, sql_type in written.columns:
            print(f"  {name}: {sql_type}")
        print("2. The file")
        for line in path.read_text(encoding="utf-8").splitlines():
            print(f"  {line}")

        print("3. Read back by DuckDB into the declared types")
        with duckdb.connect(":memory:") as conn:
            conn.execute(f"SET TimeZone = '{ZONE}'")
            wanted = conn.execute(QUERY).fetchall()
            read = conn.execute(READ_BACK, [str(path)]).fetchall()
        for row in read:
            print(f"  {row}")
        assert read == wanted, wanted
    print("SUCCESS: every cell casts back to the value the query returned")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
