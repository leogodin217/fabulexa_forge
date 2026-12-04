"""Byte comparison against committed golden files, with an explicit,
never-passing regeneration path.

A golden is captured once and committed; a normal run only compares. Setting
`FORGE_REGENERATE_GOLDENS=1` rewrites the goldens a test compares against and
then FAILS that test, so a regenerating run can never pass by rewriting its
own expectation: the rewritten files are reviewed in the diff and the suite
is re-run without the variable.

    FORGE_REGENERATE_GOLDENS=1 uv run pytest <the golden test module>
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

REGENERATE_ENV = "FORGE_REGENERATE_GOLDENS"
"""The environment variable that switches a golden test to regeneration."""


def _regenerating() -> bool:
    """Whether this run rewrites goldens instead of comparing."""
    return os.environ.get(REGENERATE_ENV) == "1"


def _fail_regenerated(target: Path) -> None:
    """Fail the regenerating test, naming what it rewrote."""
    pytest.fail(
        f"regenerated {target}; review the diff and re-run without {REGENERATE_ENV}"
    )


def assert_matches_golden(path: Path, actual: bytes) -> None:
    """Assert `actual` equals the golden file at `path`, byte for byte.

    Args:
        path: The golden file.
        actual: The bytes the code under test produced.

    Raises:
        AssertionError: The bytes differ.
        pytest.fail.Exception: Regeneration is on (after rewriting `path`).
    """
    if _regenerating():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(actual)
        _fail_regenerated(path)
    assert actual == path.read_bytes(), f"output differs from golden {path}"


def assert_matches_golden_dir(directory: Path, actual: Mapping[str, bytes]) -> None:
    """Assert `actual` (file name -> bytes) equals the golden directory: the
    same file names, each file byte for byte.

    Args:
        directory: The golden directory.
        actual: Every file the code under test produced, by name.

    Raises:
        AssertionError: The name sets or any file's bytes differ.
        pytest.fail.Exception: Regeneration is on (after rewriting the files).
    """
    if _regenerating():
        directory.mkdir(parents=True, exist_ok=True)
        for name, content in actual.items():
            (directory / name).write_bytes(content)
        _fail_regenerated(directory)
    golden_names = sorted(path.name for path in directory.iterdir())
    assert sorted(actual) == golden_names, f"file set differs from golden {directory}"
    for name, content in actual.items():
        assert content == (directory / name).read_bytes(), (
            f"{name} differs from golden {directory / name}"
        )
