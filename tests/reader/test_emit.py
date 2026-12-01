"""Tests for Emit: open_emit, sidecar passthrough, and the types accessor."""

from __future__ import annotations

from pathlib import Path

from fabulexa_forge.reader import TypeEntry, open_emit

from ._emit_helpers import MINIMAL_TYPES, write_minimal_emit

# ---------------------------------------------------------------------------
# Emit: types registry passthrough
# ---------------------------------------------------------------------------


def test_emit_types_lists_declared_types(tmp_path: Path) -> None:
    """emit.sidecar.types() names exactly the emit's declared types."""
    emit_dir = write_minimal_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        assert tuple(emit.sidecar.types()) == tuple(decl.name for decl in MINIMAL_TYPES)


def test_emit_types_returns_type_entry_instances(tmp_path: Path) -> None:
    """emit.sidecar.types() maps each declared type to a TypeEntry carrying its role."""
    emit_dir = write_minimal_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        types = emit.sidecar.types()
        for decl in MINIMAL_TYPES:
            entry = types[decl.name]
            assert isinstance(entry, TypeEntry)
            assert entry.role == decl.role
