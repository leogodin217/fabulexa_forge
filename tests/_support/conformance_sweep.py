"""The conformance sweep: every emit a test writes is validated.

A pytest plugin. `write_emit` calls `record_written_emit` with each emit it
writes; the emit is attributed to the test whose setup or call is running. After
the body of a test passes, the emits recorded for it are validated with
`failing_checks`. An emit written with `defect=` has said it is broken and is left
out. A test whose subject is a defective emit says so with
`nonconformant_emit(checks=..., reason=...)`, naming exactly the checks the emit
breaks; under it an emit written with `defect=` is judged too.
"""

from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final
from unittest.mock import patch

import pytest

from _support.conformant import assert_conformant, failing_checks
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import ReaderError, RuntimeEnvironmentError

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from _support.sidecar_builder import Defect

UNREADABLE: Final[str] = "unreadable"
"""The id a `nonconformant_emit` marker names for an emit the reader refuses to open."""

_NONCONFORMANT = "nonconformant_emit"

_OUTSIDE: frozenset[str] = frozenset(
    {
        "tests/derivations/test_kept_change_instants.py",
        "tests/derivations/test_membership_events.py",
        "tests/derivations/test_membership_join_order.py",
        "tests/derivations/test_membership_state_at.py",
        "tests/derivations/test_presentation_key.py",
        "tests/derivations/test_record_index.py",
        "tests/derivations/test_reference_resolution.py",
        "tests/derivations/test_row_state_events.py",
        "tests/derivations/test_tie_expansion.py",
        "tests/derivations/test_truncated_tape.py",
        "tests/derivations/test_unreadable_history.py",
        "tests/derivations/test_versioned_intervals.py",
        "tests/exporters/dimensional/test_date_ref.py",
        "tests/exporters/dimensional/test_elapsed.py",
        "tests/exporters/dimensional/test_election_fk.py",
        "tests/exporters/dimensional/test_export_dimensional.py",
        "tests/exporters/dimensional/test_fk.py",
        "tests/exporters/dimensional/test_fk_closure.py",
        "tests/exporters/dimensional/test_grain_order.py",
        "tests/exporters/dimensional/test_init.py",
        "tests/exporters/dimensional/test_journey_grain.py",
        "tests/exporters/dimensional/test_lookup.py",
        "tests/exporters/dimensional/test_predicate_value_paths.py",
        "tests/exporters/dimensional/test_provenance.py",
        "tests/exporters/dimensional/test_reference_edges.py",
        "tests/exporters/dimensional/test_selection.py",
        "tests/exporters/dimensional/test_unresolved_references.py",
        "tests/exporters/dimensional/test_where_per_grain.py",
        "tests/exporters/streaming/test_change_scope.py",
        "tests/exporters/streaming/test_election_stream.py",
        "tests/exporters/streaming/test_engine.py",
        "tests/exporters/streaming/test_init.py",
        "tests/exporters/streaming/test_mixer.py",
        "tests/exporters/streaming/test_presentation.py",
        "tests/exporters/streaming/test_routing_engine.py",
        "tests/exporters/streaming/test_selection.py",
        "tests/exporters/streaming/test_unresolved_references.py",
        "tests/exporters/streaming/test_value_election_stream.py",
        "tests/exporters/test_base_relations.py",
        "tests/exporters/test_decimal_agreement.py",
        "tests/exporters/test_history_value_notice.py",
        "tests/exporters/test_unreadable_history_values.py",
        "tests/incremental/test_driver.py",
        "tests/incremental/test_supplements.py",
    }
)
"""The test files the sweep does not judge, relative to the repo root: each still
writes emits that fail a check no marker names."""

_SESSION_ENVIRONMENT: dict[str, str] = dict(os.environ)
"""The environment variables the session started with."""


@dataclass(frozen=True)
class WrittenEmit:
    """One emit the fixture builder wrote during a test."""

    path: Path
    """The resolved emit directory."""
    defective: bool
    """Whether it was written with a defect."""
    content: str
    """A digest of its sidecar's bytes and the rows given."""
    stamps: tuple[tuple[int, int], ...]
    """The size and time of change of each of its files, as written."""


_written: defaultdict[str, list[WrittenEmit]] = defaultdict(list)
"""Node id -> the emits `write_emit` wrote during that test's setup or call."""

_verdicts: dict[str, frozenset[str]] = {}
"""Content digest -> the checks an emit of that content fails."""


def _files(dest: Path) -> tuple[Path, Path]:
    """The two files of the emit at `dest`."""
    return dest / "base.json", dest / "run.duckdb"


def _stamps(dest: Path) -> tuple[tuple[int, int], ...]:
    """The size and time of change of each file of the emit at `dest`."""
    stats = [path.stat() for path in _files(dest)]
    return tuple((stat.st_size, stat.st_ctime_ns) for stat in stats)


def _content_digest(
    sidecar: bytes, rows: Mapping[str, Sequence[Mapping[str, object]]]
) -> str:
    """A digest of an emit's sidecar bytes and the rows it was built from."""
    digest = hashlib.sha256(sidecar)
    for table, table_rows in rows.items():
        digest.update(f"\n{table!r}".encode())
        for row in table_rows:
            digest.update(f"\n{dict(row)!r}".encode())
    return digest.hexdigest()


def record_written_emit(
    dest: Path,
    *,
    rows: Mapping[str, Sequence[Mapping[str, object]]],
    defect: Defect | None,
) -> None:
    """Note an emit the fixture builder has just written.

    Records the resolved directory with the running test (pytest's
    `PYTEST_CURRENT_TEST`, so an emit a module- or session-scoped fixture writes is
    attributed to the first test whose setup builds it), whether it was written
    with a defect, and what identifies its content: the sidecar's bytes and the
    rows given. Also the size and time of change of both files, so a later edit by
    hand is seen. Outside a test (an import-time build, a script) it records
    nothing.

    Args:
        dest: The emit directory.
        rows: The rows the builder wrote, as it was given them.
        defect: The named defect it applied, or None.
    """
    current = os.environ.get("PYTEST_CURRENT_TEST")
    if current is None:
        return
    node_id = current.rsplit(" ", 1)[0]
    _written[node_id].append(
        WrittenEmit(
            path=dest.resolve(),
            defective=defect is not None,
            content=_content_digest((dest / "base.json").read_bytes(), rows),
            stamps=_stamps(dest),
        )
    )


def pytest_configure(config: pytest.Config) -> None:
    """Register `nonconformant_emit(checks=frozenset[str], reason=str)`: the test's
    subject is an emit with a defect. Both keyword arguments are required (a missing
    one is a usage error that fails the test)."""
    config.addinivalue_line(
        "markers",
        f"{_NONCONFORMANT}(checks, reason): the test's subject is an emit whose "
        f"defect breaks exactly `checks` (C1-C20, or {UNREADABLE!r}); `reason` names "
        "the defect.",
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


def _refusal(emit_dir: Path) -> ReaderError | None:
    """The reader's refusal to open the emit at `emit_dir`, or None if it opens.

    Raises:
        RuntimeEnvironmentError: The session's own environment is at fault, not the
            emit.
    """
    try:
        with open_emit(emit_dir):
            return None
    except RuntimeEnvironmentError:
        raise
    except ReaderError as refusal:
        return refusal


def _validate(emit_dir: Path) -> frozenset[str]:
    """The checks the emit at `emit_dir` fails, or `UNREADABLE` alone.

    Raises:
        ReaderError: The emit opens, and a check could not be run on it.
    """
    try:
        return frozenset(failing_checks(emit_dir))
    except ReaderError:
        if _refusal(emit_dir) is None:
            raise
        return frozenset({UNREADABLE})


def _checks_failed(emit: WrittenEmit) -> frozenset[str]:
    """The checks `emit` fails, kept by content unless it has a defect or an edit."""
    if emit.defective or _stamps(emit.path) != emit.stamps:
        return _validate(emit.path)
    if emit.content not in _verdicts:
        _verdicts[emit.content] = _validate(emit.path)
    return _verdicts[emit.content]


def failing_emits(
    emits: Sequence[WrittenEmit], expected: frozenset[str] | None
) -> dict[Path, frozenset[str]]:
    """The emits that fail a check, with the checks each fails.

    An emit written with a defect is left out unless the test carries a marker
    (`expected` is not None). An emit no longer holding both files is left out. Of
    two emits written to one directory the later counts. An emit the reader refuses
    to open fails `UNREADABLE`. The verdict on an emit with no defect and no edit
    since it was written is kept for the process, and every later emit of the same
    content takes it. Validation runs under the environment variables the session
    started with: a test that sets an invalid `FABULEXA_FORGE_DUCKDB_THREADS` is
    about the variable, and must neither fail the sweep nor leave its verdict to a
    later test.

    Args:
        emits: The emits recorded for one test.
        expected: The checks its marker names, or None.

    Returns:
        Each failing emit, in the order written, mapped to its failing check ids.
    """
    failing: dict[Path, frozenset[str]] = {}
    with patch.dict(os.environ, _SESSION_ENVIRONMENT, clear=True):
        for emit in {emit.path: emit for emit in emits}.values():
            if emit.defective and expected is None:
                continue
            if not all(path.is_file() for path in _files(emit.path)):
                continue
            checks = _checks_failed(emit)
            if checks:
                failing[emit.path] = checks
    return failing


def _failure_detail(emit: Path) -> str:
    """What is wrong with a failing `emit`: the reader's refusal, or
    `assert_conformant`'s message (each check and why)."""
    with patch.dict(os.environ, _SESSION_ENVIRONMENT, clear=True):
        refusal = _refusal(emit)
        if refusal is not None:
            return f"{emit}: {UNREADABLE}: {refusal}"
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
    """After the body of a test passes, judge the emits written for it.

    Every test is judged but those in a file of `_OUTSIDE`. Its emits are those its
    setup and its call wrote, the module- and session-scoped ones it built included,
    validated after the body ran (a hand-edit the body made is seen). The test fails
    with an `AssertionError` naming each emit and its failing checks with their
    messages when:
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
    if item.nodeid.partition("::")[0] not in _OUTSIDE:
        verdict = sweep_verdict(failing_emits(emits, expected), expected)
        if verdict is not None:
            raise AssertionError(verdict)
    return result
