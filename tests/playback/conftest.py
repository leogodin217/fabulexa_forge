"""Playback's coverage by the conformance sweep: every emit a playback test
writes is conformant, or is the test's subject under `nonconformant_emit`."""

from __future__ import annotations

from pathlib import Path

import pytest

_HERE = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every collected item under this directory `conformant_emits`."""
    for item in items:
        if item.path.is_relative_to(_HERE):
            item.add_marker(pytest.mark.conformant_emits)
