"""The conformance assertion a test runs over the emit it builds.

A test whose emit is meant to conform says so through `assert_conformant`, so
a later edit cannot silently drop a creation seed (or any other row the
contract requires) without the test failing on the check it breaks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fabulexa_forge.reader.conformance import validate
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path


def assert_conformant(emit_dir: Path) -> None:
    """Assert the emit at `emit_dir` passes every conformance check.

    Args:
        emit_dir: A directory holding `run.duckdb` + `base.json`.

    Raises:
        AssertionError: A check failed; the message names each failing check
            with its failure detail.
    """
    with open_emit(emit_dir) as emit:
        report = validate(emit)
    failures = [
        f"{result.check}: {'; '.join(result.messages)}"
        for result in report.results
        if not result.passed
    ]
    assert not failures, "emit fails conformance:\n" + "\n".join(failures)
