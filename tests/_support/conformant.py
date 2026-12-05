"""The conformance assertion a test runs over the emit it builds.

A test whose emit is meant to conform says so through `assert_conformant`, so
a later edit cannot silently drop a creation seed (or any other row the
contract requires) without the test failing on the check it breaks. A
deliberately non-conformant emit's test reads `failing_checks` to show it
breaks exactly the check its docstring names.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader.conformance import CheckResult


def _failed_results(emit_dir: Path) -> list[CheckResult]:
    """The conformance checks the emit at `emit_dir` fails, in check order."""
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    return [result for result in report.results if not result.passed]


def assert_conformant(emit_dir: Path) -> None:
    """Assert the emit at `emit_dir` passes every conformance check.

    Args:
        emit_dir: A directory holding `run.duckdb` + `base.json`.

    Raises:
        AssertionError: A check failed; the message names each failing check
            with its failure detail.
    """
    failures = [
        f"{result.check}: {'; '.join(result.messages)}"
        for result in _failed_results(emit_dir)
    ]
    assert not failures, "emit fails conformance:\n" + "\n".join(failures)


def failing_checks(emit_dir: Path) -> set[str]:
    """The ids of the conformance checks the emit at `emit_dir` fails.

    A deliberately non-conformant emit's test compares this to the one check
    its docstring names (the empty set when no check flags the defect).

    Args:
        emit_dir: A directory holding `run.duckdb` + `base.json`.

    Returns:
        Each failing check's id ("C1".."C20").
    """
    return {result.check for result in _failed_results(emit_dir)}
