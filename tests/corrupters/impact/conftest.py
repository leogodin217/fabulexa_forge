"""Fixtures for the impact-oracle tests: the spanning fixture, built once,
opened per test as a fresh working set."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from reader._fixtures_build import build_spanning

from fabulexa_forge.reader.emit import open_emit

from ._working import Working

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture(scope="session")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformance spanning fixture (passes every check)."""
    dest = tmp_path_factory.mktemp("impact_spanning")
    build_spanning(dest)
    return dest


@pytest.fixture
def working(spanning_dir: Path) -> Iterator[Working]:
    """The spanning fixture as a fresh working set, operation start marked."""
    with open_emit(spanning_dir) as emit:
        opened = Working(emit)
        try:
            yield opened
        finally:
            opened.close()
