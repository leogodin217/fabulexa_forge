"""The corrupter goldens: every golden case's `corrupt_emit` capture
(`run.jsonl`, `base.json`, `defects.json`) equals its committed files
(`golden/<case>/`), byte for byte, and capturing a case twice in one process
gives identical output, so a later flake is never read as a change. On every
case but a heal, `validate`'s failing checks on the output equal its declared
codes.

Regenerating a golden is explicit and never passes: see `_support.golden`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.golden import assert_matches_golden_dir
from recipes._harness import IMPACT_SENTINELS, failing_and_declared

from ._golden_cases import (
    GOLDEN_CASES,
    GOLDEN_ROOT,
    GoldenCase,
    build_fixture_emits,
    capture_case,
)

if TYPE_CHECKING:
    from pathlib import Path

_HEALS = frozenset({"hs-composed-heal"})
"""The cases where a later operation repairs what an earlier one declared: only
containment holds there."""


class _FirstCaptures:
    """Each case's first capture in this module, so the golden comparison and
    the determinism check share it instead of re-running the case."""

    def __init__(self, emits: dict[str, Path], root: Path) -> None:
        self._emits = emits
        self._root = root
        self._captures: dict[str, dict[str, bytes]] = {}

    def capture(self, case: GoldenCase, work_dir: Path) -> dict[str, bytes]:
        """A fresh capture of `case` into `work_dir`."""
        return capture_case(case, self._emits, work_dir)

    def first(self, case: GoldenCase) -> dict[str, bytes]:
        """The case's first capture, run once per module."""
        if case.name not in self._captures:
            work_dir = self._root / case.name
            work_dir.mkdir()
            self._captures[case.name] = self.capture(case, work_dir)
        return self._captures[case.name]

    def out_dir(self, case: GoldenCase) -> Path:
        """The output emit of the case's first capture."""
        self.first(case)
        return self._root / case.name / "out"


@pytest.fixture(scope="module")
def first_captures(tmp_path_factory: pytest.TempPathFactory) -> _FirstCaptures:
    """The five golden fixtures, built once for the module, and the shared
    first-capture cache over them."""
    emits = build_fixture_emits(tmp_path_factory.mktemp("golden_fixtures"))
    return _FirstCaptures(emits, tmp_path_factory.mktemp("golden_first"))


def _case_id(case: GoldenCase) -> str:
    return case.name


def test_case_names_are_unique() -> None:
    """No two cases share a golden directory."""
    names = [case.name for case in GOLDEN_CASES]
    assert len(names) == len(set(names))


def test_every_golden_directory_belongs_to_a_case() -> None:
    """No golden directory outlives its case."""
    directories = {path.name for path in GOLDEN_ROOT.iterdir() if path.is_dir()}
    assert directories == {case.name for case in GOLDEN_CASES}


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=_case_id)
def test_output_matches_golden(
    case: GoldenCase, first_captures: _FirstCaptures
) -> None:
    """The case's captured output equals its golden directory, byte for byte."""
    assert_matches_golden_dir(case.golden_dir, first_captures.first(case))


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=_case_id)
def test_output_is_deterministic(
    case: GoldenCase, first_captures: _FirstCaptures, tmp_path: Path
) -> None:
    """Capturing the case again in the same process gives identical output."""
    assert first_captures.capture(case, tmp_path) == first_captures.first(case)


@pytest.mark.parametrize("case", GOLDEN_CASES, ids=_case_id)
def test_failing_checks_equal_declared_codes(
    case: GoldenCase, first_captures: _FirstCaptures
) -> None:
    """`validate`'s failing checks on the case's output equal the codes its
    defects declare; on a heal they are contained in them."""
    failing, declared = failing_and_declared(first_captures.out_dir(case))
    codes = declared - IMPACT_SENTINELS
    if case.name in _HEALS:
        assert failing < codes
    else:
        assert failing == codes
