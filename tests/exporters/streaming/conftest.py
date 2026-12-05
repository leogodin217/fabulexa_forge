"""Shared fixtures for the streaming exporter tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.spanning import write_spanning

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest
