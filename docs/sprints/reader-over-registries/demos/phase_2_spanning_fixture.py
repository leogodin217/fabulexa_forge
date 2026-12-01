#!/usr/bin/env python
"""
Demo: the spanning positive fixture, built through the fixture builder, read
back through the reader — every registry entry's name and the row count per
table — and the port ledger checked for a `reader` area.
Sprint: reader-over-registries
Phase: 2

The emit is built by `tests/reader/_fixtures_build.build_spanning`, which
writes only through the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`).
Run from the repo root:
    uv run python docs/sprints/reader-over-registries/demos/phase_2_spanning_fixture.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from reader._fixtures_build import build_spanning  # noqa: E402

from fabulexa_forge.reader import open_emit  # noqa: E402

_LEDGER = _REPO / "tests" / "port_ledger.yaml"


def _print_emit(dest: Path) -> None:
    """Print each registry entry's name and the row count per table."""
    with open_emit(dest) as emit:
        sidecar = emit.sidecar
        registries = {
            "types": sidecar.types(),
            "lifecycles": sidecar.lifecycles(),
            "engine_kinds": sidecar.engine_kinds(),
        }
        for registry, entries in registries.items():
            print(f"{registry}: {', '.join(entries)}")
        print("tables:")
        for table in sidecar.tables():
            count = emit.query(f'SELECT COUNT(*) FROM "{table.name}"', ())[0][0]
            print(f"  {table.name}: {count} rows (sidecar says {table.rows})")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp)
        build_spanning(dest)
        print(f"built the spanning fixture into {dest}")
        _print_emit(dest)

    areas = yaml.safe_load(_LEDGER.read_text(encoding="utf-8"))
    print(f"ledger areas: {', '.join(areas)}")
    if "reader" in areas:
        print(f"FAIL: the ledger still has a reader area ({len(areas['reader'])} ids)")
        return 1
    print("SUCCESS: spanning fixture read back; the ledger has no reader area")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
