"""Under `json_keys.keep`, an emit and its twin without the left-out keys
export the same files, in every mode (`_support.json_keys_twin`).

Every file is compared whole, README and manifest included, and the printed
lines with them. The same runs without `keep` differ and hold the left-out
text, so the comparison and the search can both fail.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.conformant import assert_conformant
from _support.json_keys_twin import (
    HIDDEN_MARKER,
    KEEP,
    MODE_CONFIGS,
    ROUND_ALONE,
    run_forge,
    write_twin,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.json_keys_twin import Election, Written


@pytest.fixture(scope="module")
def twin(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The bundle with the left-out keys and the one without them."""
    root = tmp_path_factory.mktemp("twin")
    return (
        write_twin(root / "with", hidden=True),
        write_twin(root / "without", hidden=False),
    )


def run_both(
    twin: tuple[Path, Path], mode: str, election: Election, work: Path
) -> tuple[Written, Written]:
    """`mode`'s config under `election` over each half, both exiting 0."""
    config = MODE_CONFIGS[mode](election)
    with_keys, without_keys = (
        run_forge(bundle, config, work / bundle.name) for bundle in twin
    )
    assert with_keys.exit_code == 0, with_keys.printed
    assert without_keys.exit_code == 0, without_keys.printed
    return with_keys, without_keys


def test_both_halves_are_conformant(twin: tuple[Path, Path]) -> None:
    """Each half passes every conformance check."""
    for bundle in twin:
        assert_conformant(bundle)


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_twins_export_alike_under_keep(
    twin: tuple[Path, Path], tmp_path: Path, mode: str
) -> None:
    """Every file and printed line of the two halves is the same, and nothing
    written holds a left-out value."""
    with_keys, without_keys = run_both(twin, mode, KEEP, tmp_path)

    assert with_keys.files
    assert with_keys == without_keys
    assert HIDDEN_MARKER not in with_keys.text()


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_twins_differ_without_keep(
    twin: tuple[Path, Path], tmp_path: Path, mode: str
) -> None:
    """With `round` alone the first half's files show the left-out values and
    the second's do not."""
    with_keys, without_keys = run_both(twin, mode, ROUND_ALONE, tmp_path)

    assert with_keys.files != without_keys.files
    assert HIDDEN_MARKER in with_keys.text()
    assert HIDDEN_MARKER not in without_keys.text()
