"""Tests for exporters.populations: check_kind_declared.

The check reads the kind registries (`types` ∪ `engine_kinds`); the emit is
declared through `_support.sidecar_builder.write_emit` and only its sidecar
is consulted.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import EngineKindDecl, OriginDecl, TypeDecl, write_emit

from fabulexa_forge.errors import SourceTableKindUnknown
from fabulexa_forge.exporters.populations import check_kind_declared
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader.sidecar import Sidecar


@pytest.fixture(scope="module")
def trip_sidecar(tmp_path_factory: pytest.TempPathFactory) -> Sidecar:
    """A sidecar declaring the type `trip` and the engine kind `engine__commitment`."""
    dest: Path = tmp_path_factory.mktemp("populations")
    write_emit(
        dest,
        types=[
            TypeDecl(
                name="trip",
                role="fact",
                origins=(OriginDecl(origin_id="listed", form="listed"),),
            )
        ],
        engine_kinds=[
            EngineKindDecl(
                name="engine__commitment",
                role="fact",
                description="An engine-kept ledger.",
                columns=(),
            )
        ],
        rows={},
    )
    with open_emit(dest) as emit:
        return emit.sidecar


def test_declared_kind_passes(trip_sidecar: Sidecar) -> None:
    """A kind in `types` is a population; the check passes."""
    check_kind_declared(trip_sidecar, "table 'trips'", "trip")


def test_declared_engine_kind_passes(trip_sidecar: Sidecar) -> None:
    """A kind in `engine_kinds` is a population; the check passes."""
    check_kind_declared(trip_sidecar, "table 'ledger'", "engine__commitment")


def test_unknown_kind_raises_source_table_kind_unknown(trip_sidecar: Sidecar) -> None:
    """A kind in neither registry -> SourceTableKindUnknown, message prefixed
    with the verbatim owner label."""
    with pytest.raises(SourceTableKindUnknown, match=r"table 'trips': kind 'ghost'"):
        check_kind_declared(trip_sidecar, "table 'trips'", "ghost")


def test_unknown_kind_names_events_source_owner(trip_sidecar: Sidecar) -> None:
    """The 'events source #<n>' owner form appears verbatim."""
    with pytest.raises(SourceTableKindUnknown, match=r"events source #2: kind 'ghost'"):
        check_kind_declared(trip_sidecar, "events source #2", "ghost")
