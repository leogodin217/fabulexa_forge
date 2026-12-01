"""Reusable emit-construction helpers for reader tests.

Plain functions (not fixtures) so test modules can call them directly. The
`emit_dir` fixture in conftest.py wraps `write_minimal_emit`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.sidecar_builder import OriginDecl, TypeDecl, write_emit

if TYPE_CHECKING:
    from pathlib import Path

MINIMAL_TYPES: tuple[TypeDecl, ...] = (
    TypeDecl(name="thing", role="dimension", origins=(OriginDecl("listed", "listed"),)),
)
"""The one declared type of the minimal emit."""


def write_minimal_emit(dest: Path) -> Path:
    """Write the smallest valid format-15 emit (one type, no rows, the default
    trunk branch) into dest through `_support.sidecar_builder.write_emit`.

    Args:
        dest: An existing, empty directory.

    Returns:
        dest.
    """
    write_emit(dest, types=MINIMAL_TYPES, rows={})
    return dest
