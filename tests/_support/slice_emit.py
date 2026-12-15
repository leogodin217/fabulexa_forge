"""A test-side producer slice: the emit as it would have been written at T.

`slice_emit` copies a fixture emit and rewrites it, in plain SQL over the
physical tables, to what the producer would have emitted had the run's slice
ended at `at_sim_time` (inclusive). It is an independent oracle for every
"honest at T" claim in the test tree: it shares no code with the reader's
truncated-tape builders or any exporter, so a windowed export that agrees
with a one-shot export of the sliced emit agrees with the producer's own
notion of a slice, not with itself.

The rewrite, per table category (contract § Base tables):

- fixed (`history`): rows with `sim_time <= T`.
- membership: intervals with `joined_sim_time <= T`; `left_sim_time` beyond T
  becomes NULL (still open at T).
- records: rows with `created_sim_time <= T`; a deactivation beyond T is
  undone (`active = TRUE`, `deactivated_at = NULL`); every `history_tracked`
  property takes its latest history value at or before T, cast to the
  column's sidecar type, and a tracked reference's `ref_index__` (and an
  any-kind one's `ref_kind__`) follows it to the record it named at T;
  `last_mutation_sim_time` becomes the recorded trail
  (`greatest(created_sim_time, latest tracked history <= T, deactivated_at
  when <= T)`); identity, `record_index`, constant and `slice_only` columns
  are verbatim. The contract's no-forward-references guarantee means every
  reference still resolves: a record created by T references, at T, only
  records created by T.

The sidecar is the source emit's, already written by `write_emit` (the one
fixture-emit authority); the slice changes no shape, so it is carried
verbatim with only every table's `rows` recounted and the sole branch's
`slice_at` set to T — there are no declarations to replay. Membership
`join_index` and records `record_index` are slice-stable by contract and
stay verbatim.
"""

from __future__ import annotations

import json
import shutil
from typing import TYPE_CHECKING

import duckdb

if TYPE_CHECKING:
    from pathlib import Path


def slice_emit(src: "Path", dest: "Path", at_sim_time: int) -> "Path":
    """Write `src` sliced at `at_sim_time` into `dest` and return `dest`.

    Args:
        src: An emit directory (run.duckdb + base.json) with exactly one branch.
        dest: The directory to create; must not exist.
        at_sim_time: The inclusive slice position (ns).

    Returns:
        `dest`.
    """
    dest.mkdir(parents=True)
    shutil.copy(src / "run.duckdb", dest / "run.duckdb")
    sidecar = json.loads((src / "base.json").read_text())
    tables: list[dict[str, object]] = sidecar["tables"]
    records_tables = {
        str(table["record_kind"]): str(table["name"])
        for table in tables
        if table["category"] == "records"
    }
    (branch,) = sidecar["branches"]

    conn = duckdb.connect(str(dest / "run.duckdb"))
    try:
        for table in tables:
            _slice_table(conn, table, records_tables, at_sim_time)
        for table in tables:
            name = str(table["name"])
            row = conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()
            assert row is not None  # an aggregate without GROUP BY yields one row
            table["rows"] = int(row[0])
        conn.close()
    except Exception:
        conn.close()
        raise

    sidecar["branches"] = [{**branch, "slice_at": at_sim_time}]
    (dest / "base.json").write_text(
        json.dumps(sidecar, sort_keys=True), encoding="utf-8"
    )
    return dest


def _slice_table(
    conn: duckdb.DuckDBPyConnection,
    table: dict[str, object],
    records_tables: dict[str, str],
    t: int,
) -> None:
    name = str(table["name"])
    category = table["category"]
    if category == "fixed":
        conn.execute(f'DELETE FROM "{name}" WHERE sim_time > {t}')
        return
    if category == "membership":
        conn.execute(f'DELETE FROM "{name}" WHERE joined_sim_time > {t}')
        conn.execute(
            f'UPDATE "{name}" SET left_sim_time = NULL WHERE left_sim_time > {t}'
        )
        return
    assert category == "records"
    kind = str(table["record_kind"])
    conn.execute(f'DELETE FROM "{name}" WHERE created_sim_time > {t}')
    conn.execute(
        f'UPDATE "{name}" SET active = TRUE, deactivated_at = NULL'
        f" WHERE deactivated_at > {t}"
    )
    columns: list[dict[str, object]] = table["columns"]  # type: ignore[assignment]
    tracked = [c for c in columns if c.get("history_tracked") is True]
    for column in tracked:
        col = str(column["name"])
        prop = col.removeprefix("prop__")
        conn.execute(
            f'UPDATE "{name}" AS r SET "{col}" = ('
            f"  SELECT CAST(h.value AS {column['type']}) FROM history AS h"
            f"  WHERE h.kind = '{kind}' AND h.record_id = r.record_id"
            f"    AND h.property = '{prop}' AND h.sim_time <= {t}"
            f"  ORDER BY h.sim_time DESC LIMIT 1)"
        )
        if "references_kind_column" in column:
            _split_any_kind_value(conn, name, column)
        if "references" in column or "references_kind_column" in column:
            _repoint_ref_index(conn, name, column, records_tables)
    conn.execute(
        f'UPDATE "{name}" AS r SET last_mutation_sim_time = greatest('
        f"  r.created_sim_time,"
        f"  coalesce((SELECT max(h.sim_time) FROM history AS h"
        f"            WHERE h.kind = '{kind}' AND h.record_id = r.record_id"
        f"              AND h.sim_time <= {t}), r.created_sim_time),"
        f"  coalesce(r.deactivated_at, r.created_sim_time))"
    )


def _split_any_kind_value(
    conn: duckdb.DuckDBPyConnection, name: str, column: dict[str, object]
) -> None:
    """Split the `<kind>:<id>` text `history` holds for an any-kind reference
    into its `ref_kind__` column and the id its `prop__` column holds."""
    col = column["name"]
    conn.execute(
        f'UPDATE "{name}" SET'
        f' "{column["references_kind_column"]}" = split_part("{col}", \':\', 1),'
        f' "{col}" = substr("{col}", strpos("{col}", \':\') + 1)'
    )


def _repoint_ref_index(
    conn: duckdb.DuckDBPyConnection,
    name: str,
    column: dict[str, object],
    records_tables: dict[str, str],
) -> None:
    """Set a reference's `ref_index__` to the `record_index` of the record its
    `prop__` column names, NULL where that is NULL."""
    col = str(column["name"])
    index_col = f"ref_index__{col.removeprefix('prop__')}"
    conn.execute(f'UPDATE "{name}" SET "{index_col}" = NULL')
    if "references" in column:
        targets = {str(column["references"]): ""}
    else:
        kinds: list[str] = column["references_kinds"]  # type: ignore[assignment]
        kind_col = column["references_kind_column"]
        targets = {kind: f" AND r.\"{kind_col}\" = '{kind}'" for kind in kinds}
    for kind, kind_matches in targets.items():
        conn.execute(
            f'UPDATE "{name}" AS r SET "{index_col}" = target.record_index'
            f' FROM "{records_tables[kind]}" AS target'
            f' WHERE target.record_id = r."{col}"{kind_matches}'
        )
