#!/usr/bin/env python
"""
Demo: identity one row per record and the elected-key notice — the spanning
fixture exported with `keys: {customer: record_index}` three ways (clean, a
duplicated k01 row, a k01 copy with a conflicting record_index), printing the
notices and the row counts.
Sprint: source-identity-and-init
Phase: 2

Run from the repo root:
    uv run python \
        docs/sprints/source-identity-and-init/demos/phase_2_identity_and_notice.py
"""

from __future__ import annotations

import contextlib
import csv
import io
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.sidecar_builder import Defect  # noqa: E402
from _support.spanning import (  # noqa: E402
    CONFLICTING_K01_ROW,
    DUPLICATED_K01_ROW,
    write_spanning,
)

from fabulexa_forge.cli import main  # noqa: E402

SAMPLE_CONFIG = """
mode: source
keys:
  customer: record_index
source:
  tables:
    - name: customers
      kind: customer
    - name: orders
      kind: order
"""

_NOTICE_CODE_TEXT = "is not one-to-one with record_id"

#: Customer k01's record_index on the clean fixture — its least key.
_K01_KEY = "0"


def _read_csv(path: Path) -> list[dict[str, str]]:
    """Every row of one exported CSV table."""
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _export(root: Path, defect: Defect | None) -> tuple[int, list[str], Path]:
    """Write the spanning variant and export SAMPLE_CONFIG to CSV through the CLI.

    Returns:
        (exit code, the notice lines written to stderr, the output directory).
    """
    emit_dir = root / "emit"
    emit_dir.mkdir()
    write_spanning(emit_dir, defect)
    config_path = root / "source.yaml"
    config_path.write_text(SAMPLE_CONFIG)
    out = root / "out"
    out.mkdir()
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = main(
            ["export", str(emit_dir), str(config_path), str(out), "--fmt", "csv"]
        )
    notices = [
        line for line in stderr.getvalue().splitlines() if _NOTICE_CODE_TEXT in line
    ]
    return code, notices, out


def _run(
    label: str, defect: Defect | None
) -> tuple[list[str], dict[str, list[dict[str, str]]]]:
    """Export one variant and print its notices, row counts and k01 renderings."""
    with tempfile.TemporaryDirectory() as tmp:
        code, notices, out = _export(Path(tmp), defect)
        if code != 0:
            raise SystemExit(f"FAIL: {label} export exited {code}")
        tables = {
            name: _read_csv(out / f"{name}.csv") for name in ("customers", "orders")
        }
    print(f"\n== {label}")
    print(f"  elected-key notices: {len(notices)}")
    for notice in notices:
        print(f"    {notice}")
    for name, rows in tables.items():
        print(f"  {name}: {len(rows)} rows")
    print(f"  customers id: {[row['id'] for row in tables['customers']]}")
    print(f"  orders customer: {[row['customer'] for row in tables['orders']]}")
    return notices, tables


def main_demo() -> int:
    """Run the three variants and check the phase's observable outcomes."""
    clean_notices, clean = _run("clean spanning", None)
    dup_notices, dup = _run("DUPLICATED_K01_ROW", DUPLICATED_K01_ROW)
    conf_notices, conf = _run("CONFLICTING_K01_ROW", CONFLICTING_K01_ROW)

    failures: list[str] = []
    if clean_notices:
        failures.append("clean emit drew a notice")
    if dup_notices:
        failures.append("DUPLICATED_K01_ROW drew a notice")
    if len(dup["orders"]) != len(clean["orders"]):
        failures.append("DUPLICATED_K01_ROW multiplied orders")
    if len(dup["customers"]) != len(clean["customers"]) + 1:
        failures.append("DUPLICATED_K01_ROW customers is not the emit's rows")
    if len(conf_notices) != 1 or "rows=3, distinct record_id=2" not in conf_notices[0]:
        failures.append("CONFLICTING_K01_ROW did not draw the one expected notice")
    if len(conf["customers"]) != len(clean["customers"]) + 1:
        failures.append("CONFLICTING_K01_ROW customers is not the emit's rows")
    if len(conf["orders"]) != len(clean["orders"]):
        failures.append("CONFLICTING_K01_ROW multiplied orders")
    k01_orders = [
        row["customer"]
        for clean_row, row in zip(clean["orders"], conf["orders"], strict=True)
        if clean_row["customer"] == _K01_KEY
    ]
    if not k01_orders or any(value != _K01_KEY for value in k01_orders):
        failures.append("an order of k01 does not render its least key 0")

    if failures:
        for failure in failures:
            print(f"FAIL: {failure}")
        return 1
    print(
        "\nSUCCESS: identity is one row per record; a conflicting key draws one"
        " elected-key-duplicate notice and renders its least key"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main_demo())
