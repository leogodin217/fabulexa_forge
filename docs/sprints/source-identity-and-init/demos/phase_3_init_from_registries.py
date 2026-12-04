#!/usr/bin/env python
"""
Demo: `init --mode source` from the registries — the spanning fixture's
proposal printed, its active part exported unedited to DuckDB and CSV, with
the table row counts and the notice list (no `elected-key-duplicate`).
Sprint: source-identity-and-init
Phase: 3

Run from the repo root:
    uv run python \
        docs/sprints/source-identity-and-init/demos/phase_3_init_from_registries.py
"""

from __future__ import annotations

import contextlib
import csv
import io
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.cli import main  # noqa: E402

#: The spanning fixture's types — every active `tables` entry is named for one.
_TYPES = ("courier", "customer", "depot", "order", "parcel")

#: The source mode's default event log, the one active name that is not a type.
_EVENTS_NAME = "versions"

_ELECTED_KEY_NOTICE_TEXT = "is not one-to-one with record_id"


def _run_cli(argv: list[str]) -> tuple[int, list[str]]:
    """Run the CLI with stdout silenced; return (exit code, stderr lines)."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = main(argv)
    return code, stderr.getvalue().splitlines()


def _duckdb_counts(path: Path) -> dict[str, int]:
    """Row count of every table of a DuckDB export, by name."""
    with duckdb.connect(str(path), read_only=True) as conn:
        names = [
            str(row[0])
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables ORDER BY table_name"
            ).fetchall()
        ]
        counts: dict[str, int] = {}
        for name in names:
            result = conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()
            assert result is not None
            counts[name] = int(result[0])
        return counts


def _csv_counts(out: Path) -> dict[str, int]:
    """Row count of every table of a CSV export, by name."""
    counts: dict[str, int] = {}
    for path in sorted(out.glob("*.csv")):
        with path.open(newline="") as handle:
            counts[path.stem] = sum(1 for _ in csv.DictReader(handle))
    return counts


def _export(root: Path, config: Path, fmt: str) -> tuple[dict[str, int], list[str]]:
    """Export the proposal unedited in `fmt`; return row counts and notices."""
    emit_dir = root / "emit"
    if fmt == "csv":
        out = root / "out_csv"
        out.mkdir()
    else:
        out = root / "out.duckdb"
    code, notices = _run_cli(
        ["export", str(emit_dir), str(config), str(out), "--fmt", fmt]
    )
    if code != 0:
        raise SystemExit(f"FAIL: {fmt} export exited {code}: {notices}")
    counts = _csv_counts(out) if fmt == "csv" else _duckdb_counts(out)
    return counts, notices


def main_demo() -> int:
    """Propose, export twice, and check the phase's observable outcomes."""
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "emit").mkdir()
        write_spanning(root / "emit", None)
        config = root / "source.yaml"
        code, init_notices = _run_cli(
            ["init", str(root / "emit"), str(config), "--mode", "source"]
        )
        if code != 0:
            raise SystemExit(f"FAIL: init exited {code}")
        print("== init --mode source proposal (spanning fixture)")
        print(config.read_text(encoding="utf-8"))
        print("== init notices")
        for line in init_notices:
            print(f"  {line}")

        results = {fmt: _export(root, config, fmt) for fmt in ("duckdb", "csv")}

    for fmt, (counts, notices) in results.items():
        print(f"\n== {fmt} export of the active part, unedited")
        for name, rows in counts.items():
            print(f"  {name}: {rows} rows")
        print("  notices:")
        for line in notices:
            print(f"    {line}")
        if set(counts) != {*_TYPES, _EVENTS_NAME}:
            failures.append(f"{fmt}: tables {sorted(counts)} are not the types + log")
        if any(rows == 0 for rows in counts.values()):
            failures.append(f"{fmt}: a table has no rows")
        if any(_ELECTED_KEY_NOTICE_TEXT in line for line in notices):
            failures.append(f"{fmt}: an elected-key-duplicate notice was emitted")
    if results["duckdb"][0] != results["csv"][0]:
        failures.append("DuckDB and CSV row counts differ")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "\nSUCCESS: the registry proposal's active part — one table per type plus"
        " the versions log — exports unedited to DuckDB and CSV, no"
        " elected-key-duplicate notice"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())
