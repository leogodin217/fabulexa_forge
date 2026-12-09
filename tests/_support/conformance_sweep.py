"""The conformance sweep: every emit a covered test writes is validated.

A pytest plugin. `write_emit` calls `record_written_emit` with each emit it
writes; the emit is attributed to the test whose setup or call is running. After
the body of a test carrying `conformant_emits` passes, every emit recorded for it
is validated with `failing_checks`. A test whose subject is a defective emit says
so with `nonconformant_emit(checks=..., reason=...)`, naming exactly the checks
the emit breaks.
"""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from _support.conformant import assert_conformant, failing_checks

if TYPE_CHECKING:
    from collections.abc import Generator

_CONFORMANT = "conformant_emits"
_NONCONFORMANT = "nonconformant_emit"

_written: defaultdict[str, list[Path]] = defaultdict(list)
"""Node id -> the emits `write_emit` wrote during that test's setup or call."""


def record_written_emit(dest: Path) -> None:
    """Note an emit the fixture builder has just written.

    Called by `write_emit` as its last statement (`sidecar_builder.write_emit`'s only
    change). Records `dest.resolve()` with the node id of the test whose setup or
    call is running (pytest's `PYTEST_CURRENT_TEST`), so an emit a module- or
    session-scoped fixture writes is attributed to the first test whose setup
    builds it. Outside a test (an import-time build, a script) it records nothing.

    Args:
        dest: The emit directory `write_emit` wrote.
    """
    current = os.environ.get("PYTEST_CURRENT_TEST")
    if current is None:
        return
    node_id = current.rsplit(" ", 1)[0]
    _written[node_id].append(dest.resolve())


def pytest_configure(config: pytest.Config) -> None:
    """Register the two markers.

    - `conformant_emits`: every emit `write_emit` writes for a test carrying it is
      validated after the test body passes.
    - `nonconformant_emit(checks=frozenset[str], reason=str)`: the test's subject is
      an emit with a defect; both keyword arguments are required (a missing one is a
      usage error that fails the test).
    """
    config.addinivalue_line(
        "markers",
        f"{_CONFORMANT}: every emit write_emit writes for this test is validated "
        "against C1-C20 after the body passes.",
    )
    config.addinivalue_line(
        "markers",
        f"{_NONCONFORMANT}(checks, reason): the test's subject is an emit whose "
        "defect breaks exactly `checks`; `reason` names the defect.",
    )


def expected_checks(item: pytest.Item) -> frozenset[str] | None:
    """The checks `item`'s `nonconformant_emit` marker names, or None unmarked.

    Args:
        item: The test item.

    Returns:
        The marker's `checks`, or None when the item carries no such marker.

    Raises:
        pytest.UsageError: The marker lacks `checks` or `reason`, takes a
            positional argument, `checks` is not a non-empty set of check ids,
            or `reason` is not a non-empty string.
    """
    marker = item.get_closest_marker(_NONCONFORMANT)
    if marker is None:
        return None
    if marker.args or set(marker.kwargs) != {"checks", "reason"}:
        raise pytest.UsageError(
            f"{item.nodeid}: {_NONCONFORMANT} takes exactly the keyword arguments "
            "checks and reason"
        )
    checks = marker.kwargs["checks"]
    reason = marker.kwargs["reason"]
    if (
        not isinstance(checks, (set, frozenset))
        or not checks
        or not all(isinstance(check, str) for check in checks)
    ):
        raise pytest.UsageError(
            f"{item.nodeid}: {_NONCONFORMANT} checks must be a non-empty set of "
            "check ids"
        )
    if not isinstance(reason, str) or not reason:
        raise pytest.UsageError(
            f"{item.nodeid}: {_NONCONFORMANT} reason must be a non-empty string"
        )
    return frozenset(checks)


def failing_emits(emits: list[Path]) -> dict[Path, frozenset[str]]:
    """The emits among `emits` that fail a check, with the checks each fails.

    Args:
        emits: Recorded emit directories, possibly repeated; one no longer
            holding `run.duckdb` and `base.json` is skipped.

    Returns:
        Each failing emit, in first-recorded order, mapped to its failing check ids.
    """
    failing: dict[Path, frozenset[str]] = {}
    for emit in dict.fromkeys(emits):
        if not ((emit / "run.duckdb").is_file() and (emit / "base.json").is_file()):
            continue
        checks = frozenset(failing_checks(emit))
        if checks:
            failing[emit] = checks
    return failing


def _failure_detail(emit: Path) -> str:
    """`assert_conformant`'s message for a failing `emit`: each check and why."""
    with pytest.raises(AssertionError) as failure:
        assert_conformant(emit)
    return f"{emit}: {failure.value}"


def sweep_verdict(
    failing: dict[Path, frozenset[str]], expected: frozenset[str] | None
) -> str | None:
    """Judge a test's failing emits against its `nonconformant_emit` checks.

    Args:
        failing: Each failing emit and its failing checks, as `failing_emits`
            gives them.
        expected: The marker's checks, or None for an unmarked test.

    Returns:
        The failure message, or None when the sweep passes.
    """
    if expected is None:
        if not failing:
            return None
        return "emits written for this test fail conformance:\n" + "\n".join(
            _failure_detail(emit) for emit in failing
        )
    named = sorted(expected)
    drifted = [emit for emit, checks in failing.items() if checks != expected]
    if drifted:
        return (
            f"{_NONCONFORMANT} names {named}; emits fail other checks:\n"
            + "\n".join(_failure_detail(emit) for emit in drifted)
        )
    if not failing:
        return (
            f"{_NONCONFORMANT} names {named}, but no emit written for this test "
            "fails them (a stale marker)"
        )
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, object, object]:
    """After the body of a `conformant_emits` test passes, validate its emits.

    For each emit recorded for `item` (its setup's and its call's, the module- and
    session-scoped ones it built included) that still holds `run.duckdb` and
    `base.json`, takes `failing_checks` (`_support.conformant`), after the body ran
    (a hand-edit the body made is seen). The test fails with an `AssertionError`
    naming each emit and its failing checks with their messages when:
    - an emit fails a check and the test carries no `nonconformant_emit` marker;
    - with the marker, an emit fails a set other than exactly `checks`;
    - with the marker, no recorded emit fails exactly `checks` (a stale marker).
    An emit with no failing check always passes. A body that failed is reported as
    it failed; no validation runs. Emits not written by `write_emit` (a `corrupt`
    output, a sliced or copied emit) are not recorded and not swept.
    """
    try:
        expected = expected_checks(item)
        result = yield
    finally:
        emits = _written.pop(item.nodeid, [])
    if item.get_closest_marker(_CONFORMANT) is not None:
        verdict = sweep_verdict(failing_emits(emits), expected)
        if verdict is not None:
            raise AssertionError(verdict)
    return result
