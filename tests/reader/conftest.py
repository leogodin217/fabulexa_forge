"""Shared fixtures for reader tests.

Reusable emit-construction helpers live in `_emit_helpers.py` so test modules
can import them directly; this module exposes the minimal-emit fixture, the
session-scoped spanning fixture and the session-scoped base_fixtures mapping.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from ._emit_helpers import write_minimal_emit
from ._fixtures_build import build_all_fixtures, build_spanning

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture()
def emit_dir(tmp_path: Path) -> Path:
    """A minimal valid emit directory."""
    return write_minimal_emit(tmp_path)


@pytest.fixture(scope="session")
def spanning_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning positive fixture, built once per test session.

    Returns:
        The emit directory.
    """
    dest = tmp_path_factory.mktemp("spanning")
    build_spanning(dest)
    return dest


@pytest.fixture(scope="session")
def base_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build all base-layer fixtures once per test session.

    Returns:
        A mapping of {fixture_name: fixture_path} for every fixture variant.
        All fixtures are built into a shared session-scoped temporary directory.
    """
    root = tmp_path_factory.mktemp("base_fixtures")
    return build_all_fixtures(root)
