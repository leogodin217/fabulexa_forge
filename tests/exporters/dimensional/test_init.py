"""Tests for the dimensional `init` engine's role proposal
(`exporters/dimensional/init.py`, `generate_init_config`).

`init` proposes one table per declared type and engine kind, in name order
across both, each with the role `Sidecar.role_of` reads from the registries;
an out-of-enum declared role propagates `RegistryValueError`. Every emit is
built through `_support.sidecar_builder.write_emit`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    write_emit,
)

from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RegistryValueError

if TYPE_CHECKING:
    from pathlib import Path


def _write_role_emit(dest: Path, defect: Defect | None = None) -> None:
    """A dimension type `patient`, a fact type `visit`, and two engine kinds —
    `engine__queue` (dimension) and `engine__waiter` (fact) — with no rows."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("arrives", "arrives", name="walk_in"),),
            ),
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__waiter",
                role="fact",
                description="One wait in a queue.",
                columns=(),
            ),
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="A wait line in front of a capacity row.",
                columns=(),
            ),
        ),
        rows={},
        defect=defect,
    )


def _proposed_tables(emit_dir: Path) -> list[tuple[str, str, str]]:
    """Run `init` over the emit; (table name, source kind, role) per proposed table."""
    with open_emit(emit_dir) as emit:
        text = generate_init_config(emit, discard_notice_sink)
    proposal = yaml.safe_load(text)
    return [
        (table["name"], table["source"]["kind"], table["role"])
        for table in proposal["dimensional"]["tables"]
    ]


def test_init_proposes_each_kinds_declared_role_in_name_order(
    tmp_path: Path,
) -> None:
    """A dimension type proposes `role: dim`, a fact type `role: fact`, and an
    engine kind its declared role; tables follow kind-name order across the
    `types` and `engine_kinds` registries, not declaration order."""
    _write_role_emit(tmp_path)
    assert _proposed_tables(tmp_path) == [
        ("dim_engine__queue", "engine__queue", "dim"),
        ("fact_engine__waiter", "engine__waiter", "fact"),
        ("dim_patient", "patient", "dim"),
        ("fact_visit", "visit", "fact"),
    ]


def _out_of_enum_visit_role(raw: dict[str, object]) -> dict[str, object]:
    """Set the `visit` type's declared role outside the contract's enum."""
    types = raw["types"]
    assert isinstance(types, dict)
    types["visit"]["role"] = "warehouse"
    return raw


def test_init_out_of_enum_role_raises_registry_value_error(tmp_path: Path) -> None:
    """An out-of-enum declared role propagates `RegistryValueError` from
    `Sidecar.role_of`, naming the kind and the value."""
    _write_role_emit(
        tmp_path,
        Defect(
            name="out_of_enum_role",
            sidecar=_out_of_enum_visit_role,
            schema_valid=False,
        ),
    )
    with pytest.raises(RegistryValueError) as excinfo:
        _proposed_tables(tmp_path)
    message = str(excinfo.value)
    assert "'visit'" in message
    assert "warehouse" in message
