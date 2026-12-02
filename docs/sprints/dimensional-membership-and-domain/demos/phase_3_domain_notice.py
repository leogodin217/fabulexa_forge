#!/usr/bin/env python
"""
Demo: the domain notice, on the spanning fixture.
A dimensional config filters on `prop__segment`, `origin`,
`prop__state__loyalty` and `ref_kind__subject`, and a `history_point` table
filters on a `value`, each with values outside the column's declared domain
(scalars, a wholly-outside list, partly-outside lists). The export prints one
`predicate-value-outside-domain` notice per outside value, in config order, and
exits 0; every table's row count equals that of the same config with the
partly-outside lists' outside elements dropped (which drops exactly their two
notices), and the scalar / wholly-outside tables are empty.
Sprint: dimensional-membership-and-domain
Phase: 3

Run from the worktree root with `uv run python <this file>`.
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

import duckdb

_TESTS = Path(__file__).resolve().parents[4] / "tests"
sys.path.insert(0, str(_TESTS))

from exporters.dimensional._spanning import write_dimensional_spanning  # noqa: E402
from fabulexa_forge.cli import main as cli_main  # noqa: E402
from fabulexa_forge.config import load_export_config  # noqa: E402
from fabulexa_forge.exporters.dimensional.validation import (  # noqa: E402
    validate_table,
)
from fabulexa_forge.exporters.notices import Notice  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402

_TABLES = """
    - name: dim_customer_segment
      role: dim
      scd: type1
      source:
        grain: records
        kind: customer
        filter:
          prop__segment: {segment}
      key: [customer_id]
      columns:
        - name: customer_id
          from: record_id
    - name: dim_customer_origin
      role: dim
      scd: type1
      source:
        grain: records
        kind: customer
        filter:
          origin: arrives:walkin
      key: [customer_id]
      columns:
        - name: customer_id
          from: record_id
    - name: dim_customer_loyalty
      role: dim
      scd: type1
      source:
        grain: records
        kind: customer
        filter:
          prop__state__loyalty: [platinum, diamond]
      key: [customer_id]
      columns:
        - name: customer_id
          from: record_id
    - name: fact_decision
      role: fact
      source:
        grain: records
        kind: engine__decision
        filter:
          ref_kind__subject: {subject}
      key: [decision_id]
      columns:
        - name: decision_id
          from: record_id
    - name: fact_loyalty_change
      role: fact
      source:
        grain: history_point
        kind: customer
        property: state__loyalty
        value: silver
      key: [customer_id, changed_at]
      columns:
        - name: customer_id
          from: record_id
        - name: changed_at
          from: sim_time
"""

_HEADER = """
mode: dimensional

dimensional:
  tables:
"""

NOTICE_CONFIG = _HEADER + _TABLES.format(
    segment="[retail, wholesale]", subject="[order, courier]"
)
CLEAN_CONFIG = _HEADER + _TABLES.format(segment="[retail]", subject="[order]")

_EXPECTED_NOTICES = [
    "table 'dim_customer_segment': prop__segment value 'wholesale' is outside"
    " the declared domain of 'customer'; it contributes no rows",
    "table 'dim_customer_origin': origin value 'arrives:walkin' is outside"
    " the declared domain of 'customer'; the table will be empty",
    "table 'dim_customer_loyalty': prop__state__loyalty value 'platinum' is"
    " outside the declared domain of 'customer'; the table will be empty",
    "table 'dim_customer_loyalty': prop__state__loyalty value 'diamond' is"
    " outside the declared domain of 'customer'; the table will be empty",
    "table 'fact_decision': ref_kind__subject value 'courier' is outside the"
    " declared domain of 'engine__decision'; it contributes no rows",
    "table 'fact_loyalty_change': prop__state__loyalty value 'silver' is"
    " outside the declared domain of 'customer'; the table will be empty",
]

_EMPTY_TABLES = ("dim_customer_origin", "dim_customer_loyalty", "fact_loyalty_change")


def _export(
    emit_dir: Path, root: Path, name: str, text: str
) -> tuple[int, str, dict[str, int]]:
    """Export one config to DuckDB; return (exit code, stderr, row counts)."""
    config = root / f"{name}.yaml"
    config.write_text(text, encoding="utf-8")
    out = root / f"{name}.duckdb"
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        code = cli_main(
            ["export", str(emit_dir), str(config), str(out), "--fmt", "duckdb"]
        )
    if code != 0:
        return code, stderr.getvalue(), {}
    with duckdb.connect(str(out), read_only=True) as conn:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
                " WHERE NOT starts_with(table_name, '_') ORDER BY table_name"
            ).fetchall()
        ]
        counts = {
            n: conn.execute(f'SELECT count(*) FROM "{n}"').fetchall()[0][0]
            for n in names
        }
    return code, stderr.getvalue(), counts


def _notice_lines(stderr: str) -> list[str]:
    """The notice messages an export printed to stderr, in order."""
    return [
        line.removeprefix("notice: ")
        for line in stderr.splitlines()
        if line.startswith("notice: ")
    ]


def _compiled_codes(emit_dir: Path, root: Path) -> list[str]:
    """Compile every table of the notice config; return its notices' codes."""
    config_path = root / "codes.yaml"
    config_path.write_text(NOTICE_CONFIG, encoding="utf-8")
    dimensional = load_export_config(config_path).dimensional
    assert dimensional is not None
    notices: list[Notice] = []
    with open_emit(emit_dir) as emit:
        for table_decl in dimensional.tables:
            validate_table(table_decl, dimensional, emit.sidecar, notices.append)
    return [n.code for n in notices]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        emit_dir = root / "spanning"
        emit_dir.mkdir()
        write_dimensional_spanning(emit_dir, None)

        code, stderr, counts = _export(emit_dir, root, "notice", NOTICE_CONFIG)
        print(f"Export with outside values: exit {code}")
        print(stderr.rstrip())
        clean_code, clean_stderr, clean_counts = _export(
            emit_dir, root, "clean", CLEAN_CONFIG
        )
        print(f"\nExport with the partly-outside elements dropped: exit {clean_code}")

        notices = _notice_lines(stderr)
        codes = _compiled_codes(emit_dir, root)
        print(f"\nNotice codes at compile: {sorted(set(codes))}")
        if code != 0 or clean_code != 0:
            print("FAIL: an export exited non-zero")
            return 1
        if notices != _EXPECTED_NOTICES:
            print("FAIL: the notices are not the expected six, in config order")
            return 1
        if codes != ["predicate-value-outside-domain"] * len(_EXPECTED_NOTICES):
            print("FAIL: a notice does not carry code predicate-value-outside-domain")
            return 1
        wholly = [n for n in _EXPECTED_NOTICES if n.endswith("will be empty")]
        if _notice_lines(clean_stderr) != wholly:
            print("FAIL: dropping the partly-outside elements left other notices")
            return 1

        print("\nRow counts (with notices | without):")
        for name in sorted(counts):
            print(f"  {name}: {counts[name]} | {clean_counts.get(name)}")
        if counts != clean_counts or any(counts[t] != 0 for t in _EMPTY_TABLES):
            print("FAIL: the notices changed a row count")
            return 1

    print(
        "\nSUCCESS: six predicate-value-outside-domain notices in config order;"
        " exit status and row counts unchanged by them"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
