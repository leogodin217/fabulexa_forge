#!/usr/bin/env python
"""
Demo: the sub-type axis deleted — four configs that still split a kind by
sub-type are refused at load, then dimensional `init` proposes one table per
declared type and engine kind with its role from the registries.
Sprint: reader-over-registries
Phase: 3

The emit is built through the test tree's one fixture-emit authority
(`tests/_support/sidecar_builder.write_emit`); no literal emit is written.
Run from the repo root:
    uv run python docs/sprints/reader-over-registries/demos/phase_3_sub_type_axis.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Callable

import yaml

_REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO / "tests"))

from _support.sidecar_builder import (  # noqa: E402
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.config.loader import (  # noqa: E402
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.errors import ConfigError  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402

if TYPE_CHECKING:
    from fabulexa_forge.exporters.notices import Notice

SOURCE_TABLE_SUB_TYPES = """
mode: source
source:
  tables:
    - name: staff
      kind: actor
      sub_types: [doctor, nurse]
"""

STREAM_SUB_TYPES = """
content: state-changes
streams:
  - name: staff
    kind: actor
    sub_types: [doctor, nurse]
    properties: [name]
"""

BASE_RENAME_SUB_TYPE = """
mode: base
base:
  rename:
    - table: records__actor
      sub_type: doctor
      name: doctors
"""

KEYS_MAPPING = """
mode: base
keys:
  staff: {doctor: record_index, nurse: presentation_id}
"""

#: (label, loader, YAML text, the name each refusal must carry).
_REFUSALS: tuple[tuple[str, Callable[[Path], object], str, str], ...] = (
    (
        "source table with sub_types",
        load_export_config,
        SOURCE_TABLE_SUB_TYPES,
        "sub_types",
    ),
    ("stream with sub_types", load_stream_config, STREAM_SUB_TYPES, "sub_types"),
    ("base rename with sub_type", load_export_config, BASE_RENAME_SUB_TYPE, "sub_type"),
    ("keys mapping", load_export_config, KEYS_MAPPING, "staff"),
)


def _refuse_configs(tmp: Path) -> bool:
    """Load each sub-typed config and print its refusal; False if one loads."""
    ok = True
    for label, loader, text, named in _REFUSALS:
        path = tmp / "config.yaml"
        path.write_text(text, encoding="utf-8")
        try:
            loader(path)
        except ConfigError as exc:
            # Pydantic's field location and reason follow the header line.
            location, reason = str(exc).splitlines()[1:3]
            print(f"{label}: refused at {location} — {reason.strip()}")
            if named not in str(exc):
                print(f"FAILURE: the refusal does not name '{named}'")
                ok = False
        else:
            print(f"FAILURE: {label} loaded")
            ok = False
    return ok


def _build(dest: Path) -> None:
    """Write a small emit: a dimension type, a fact type and an engine kind."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("arrives", "arrives", name="walk_in"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="A wait line in front of a capacity row.",
                columns=(),
            ),
        ),
        rows={},
    )


def _propose_roles(tmp: Path) -> dict[str, tuple[str, str]]:
    """Run dimensional `init` over a builder emit; source kind -> (table, role)."""
    # Imported here so the config-refusal half stands on its own.
    from fabulexa_forge.exporters.dimensional.init import generate_init_config

    emit_dir = tmp / "emit"
    emit_dir.mkdir()
    _build(emit_dir)
    notices: list[Notice] = []
    text = generate_init_config(open_emit(emit_dir), notices.append)
    proposal = yaml.safe_load(text)
    return {
        table["source"]["kind"]: (table["name"], table["role"])
        for table in proposal["dimensional"]["tables"]
    }


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        if not _refuse_configs(tmp):
            return 1

        roles = _propose_roles(tmp)
        print("dimensional init proposes:")
        for kind, (name, role) in roles.items():
            print(f"  {name} (kind {kind}): role={role}")
        if list(roles) != sorted(roles):
            print("FAILURE: tables are not in kind-name order")
            return 1

    print("SUCCESS: sub-typed configs refused; init proposes one table per kind")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
