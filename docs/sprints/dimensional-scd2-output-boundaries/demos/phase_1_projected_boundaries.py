#!/usr/bin/env python
"""
Demo: an `scd: type2` table versions only over the tracked columns it projects.
On the security-logs-shaped emit (120 hosts, 60 posture flips, 2 `os_version`
changes), exports `init`'s proposal unedited to DuckDB and prints `dim_host`'s
rows, records and versions per record, beside the version count the
versioned-intervals derivation composes over the kind's whole tracked set (read
from the sidecar) on the same emit. Then validates a type-2 table over `host`
projecting only static columns and prints the refusal. Succeeds on 3.00 / 63.00
and a refusal naming the table.
Sprint: dimensional-scd2-output-boundaries
Phase: 1

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._scd2_emits import (  # noqa: E402
    write_lifecycle_dimension_emit,
)
from fabulexa_forge.config.loader import load_export_config  # noqa: E402
from fabulexa_forge.config.models import ExportConfig  # noqa: E402
from fabulexa_forge.derivations.versioned_intervals import (  # noqa: E402
    build_versioned_intervals_sql,
)
from fabulexa_forge.errors import ExportError  # noqa: E402
from fabulexa_forge.exporters.dimensional.engine import (  # noqa: E402
    export_dimensional,
)
from fabulexa_forge.exporters.dimensional.init import (  # noqa: E402
    generate_init_config,
)
from fabulexa_forge.exporters.dimensional.validation import (  # noqa: E402
    check_scd2_needs_history,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

RECORDS, FLIPS, CHANGES = 120, 60, 2
SOURCE_TABLE = "records__host"
EXPECTED_PROJECTED = 3.00
EXPECTED_WHOLE_SET = 63.00

STATIC_ONLY_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_host_static
      role: dim
      scd: type2
      source: {grain: records, kind: host}
      key: [host_id, valid_from]
      columns:
        - {name: host_id, from: record_id}
        - {name: origin, from: origin}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
"""


def _export_dim_host(emit_dir: Path, root: Path) -> float:
    """Export `init`'s proposal unedited; print and return dim_host's ratio."""
    with open_emit(emit_dir) as emit:
        proposal = generate_init_config(emit, lambda _notice: None)
    tables = yaml.safe_load(proposal)["dimensional"]["tables"]
    dim_host = next(t for t in tables if t["name"] == "dim_host")
    print(f"init's dim_host: scd {dim_host['scd']}, columns:")
    for column in dim_host["columns"]:
        print(f"  {column}")
    config_path = root / "dimensional.yaml"
    config_path.write_text(proposal, encoding="utf-8")
    db_path = root / "out.duckdb"
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            load_export_config(config_path),
            db_path,
            "duckdb",
            None,
            lambda _notice: None,
            None,
            supplements=(),
        )
    key = dim_host["key"][0]
    with duckdb.connect(str(db_path), read_only=True) as con:
        row = con.execute(
            f'SELECT count(*), count(DISTINCT "{key}") FROM "dim_host"'
        ).fetchone()
    assert row is not None
    rows, records = row
    ratio = rows / records
    print(
        f"dim_host (projected tracked set): {rows} rows / {records} records"
        f" = {ratio:.2f} versions per record"
    )
    return float(ratio)


def _whole_set_ratio(emit_dir: Path) -> float:
    """Compose the derivation over the kind's whole tracked set; print the ratio."""
    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        whole = frozenset(
            spec.name[len("prop__") :]
            for spec in sidecar.columns(SOURCE_TABLE)
            if spec.history_tracked is True and spec.name.startswith("prop__")
        )
        sql = build_versioned_intervals_sql(sidecar, "trunk", "host", whole, {})
        rows = emit.query(
            f"SELECT count(*), count(DISTINCT record_id) FROM ({sql})", ()
        )
    versions, records = rows[0]
    ratio = versions / records
    print(
        f"whole tracked set {sorted(whole)}: {versions} versions / {records}"
        f" records = {ratio:.2f} versions per record"
    )
    return float(ratio)


def _static_only_refusal(emit_dir: Path) -> str | None:
    """Validate a type-2 table projecting only static columns; the refusal."""
    config = ExportConfig.model_validate(yaml.safe_load(STATIC_ONLY_CONFIG))
    assert config.dimensional is not None
    table_decl = config.dimensional.tables[0]
    with open_emit(emit_dir) as emit:
        try:
            check_scd2_needs_history(table_decl, SOURCE_TABLE, emit.sidecar)
        except ExportError as exc:
            print(f"refused: {exc}")
            return str(exc)
    return None


def main() -> int:
    """Build the emit, measure both version counts, and show the refusal."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "emit"
        emit_dir.mkdir()
        write_lifecycle_dimension_emit(emit_dir, RECORDS, FLIPS, CHANGES)
        projected = _export_dim_host(emit_dir, root)
        whole = _whole_set_ratio(emit_dir)
        refusal = _static_only_refusal(emit_dir)

    if round(projected, 2) != EXPECTED_PROJECTED:
        print(f"FAIL: dim_host holds {projected:.2f} versions per record")
        return 1
    if round(whole, 2) != EXPECTED_WHOLE_SET:
        print(f"FAIL: the whole tracked set composes {whole:.2f}")
        return 1
    if refusal is None or "'dim_host_static'" not in refusal:
        print(f"FAIL: expected a refusal naming dim_host_static, got {refusal!r}")
        return 1
    print(
        f"SUCCESS: dim_host {projected:.2f} versions per record (whole tracked set"
        f" {whole:.2f}); a type-2 table projecting no tracked column is refused."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
