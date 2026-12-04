"""The streaming goldens: every scenario's stdout bytes, unpaced file-sink
topic files and the seek answer equal the files captured from the engine
before the bounded-stream-engine sprint (`golden/`), byte for byte, at the
engine's `_BATCH_ROWS` 1, 2 and its default: output does not depend on the
batch size (Claims 1 and 6). The seek golden splits at its snapshot phase:
the phase alone, read in SQL, and the live phase after it, `events(T + 1,
None)`, each equal their half of it (Claim 11). Every golden is also met under
a 10 MiB DuckDB memory limit and under the measured default (Claim 53).

Regenerating a golden is explicit and never passes: see `_support.golden`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from _support.conformant import assert_conformant
from _support.duckdb_introspect import reported_memory_limit
from _support.golden import assert_matches_golden, assert_matches_golden_dir

from fabulexa_forge.exporters.streaming import engine
from fabulexa_forge.reader.emit import _DEFAULT_DUCKDB_MEMORY_LIMIT, open_emit

from ._golden_scenarios import (
    EMPTY_TOPIC,
    FORMATS,
    SCENARIOS,
    SEEK_AT,
    SEEK_GOLDEN,
    SEEK_SCENARIO,
    build_golden_emit,
    capture_file_sink,
    capture_seek,
    capture_seek_halves,
    capture_stdout,
    file_sink_golden_dir,
    scenario_config,
    stdout_golden,
)

if TYPE_CHECKING:
    from pathlib import Path

    from ._golden_scenarios import Format

_MIN_STREAM_EVENTS = 5
"""Events every non-empty stream carries, so each crosses a batch boundary at
two rows per batch."""

_MEMORY_LIMIT_ENV = "FABULEXA_FORGE_DUCKDB_MEMORY_LIMIT"

_THREADS_ENV = "FABULEXA_FORGE_DUCKDB_THREADS"

_SMALL_MEMORY_LIMIT = "10MiB"
"""A memory limit far below the default, set through the variable."""


@pytest.fixture(
    params=[1, 2, engine._BATCH_ROWS], ids=["batch-1", "batch-2", "batch-default"]
)
def batch_rows(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the engine's `_BATCH_ROWS` to the parameter for the test."""
    monkeypatch.setattr(engine, "_BATCH_ROWS", cast(int, request.param))


@pytest.fixture(scope="module")
def golden_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The plant world emit, built once for the module."""
    return build_golden_emit(tmp_path_factory.mktemp("plant"))


def test_golden_emit_is_conformant(golden_emit: Path) -> None:
    """The plant world passes every conformance check."""
    assert_conformant(golden_emit)


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_every_stream_crosses_a_batch_boundary(
    golden_emit: Path, scenario: str, tmp_path: Path
) -> None:
    """Every declared topic carries at least five events, but the one
    declared empty topic, which carries none."""
    files = capture_file_sink(golden_emit, scenario_config(scenario), "jsonl", tmp_path)
    for name, content in files.items():
        count = len(content.splitlines())
        if (scenario, name.removesuffix(".jsonl")) == EMPTY_TOPIC:
            assert count == 0
        else:
            assert count >= _MIN_STREAM_EVENTS, f"{scenario}/{name}: {count} events"


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.usefixtures("batch_rows")
def test_stdout_matches_golden(golden_emit: Path, scenario: str, fmt: Format) -> None:
    """The scenario's stdout bytes, `seq` and `lsn` included, equal its golden."""
    actual = capture_stdout(golden_emit, scenario_config(scenario), fmt)
    assert_matches_golden(stdout_golden(scenario, fmt), actual)


@pytest.mark.parametrize("fmt", FORMATS)
@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.usefixtures("batch_rows")
def test_file_sink_matches_golden(
    golden_emit: Path, scenario: str, fmt: Format, tmp_path: Path
) -> None:
    """The unpaced file sink's per-topic files equal their goldens."""
    actual = capture_file_sink(golden_emit, scenario_config(scenario), fmt, tmp_path)
    assert_matches_golden_dir(file_sink_golden_dir(scenario, fmt), actual)


@pytest.mark.parametrize("fmt", FORMATS)
def test_empty_topic_golden_is_an_empty_file(fmt: Format) -> None:
    """A declared topic with no events has an empty golden file."""
    scenario, topic = EMPTY_TOPIC
    assert (file_sink_golden_dir(scenario, fmt) / f"{topic}.jsonl").read_bytes() == b""


@pytest.mark.usefixtures("batch_rows")
def test_seek_matches_golden(golden_emit: Path) -> None:
    """A mid-tape seek's answer (snapshot phase, then live phase) equals its
    golden as JSONL."""
    actual = capture_seek(golden_emit, scenario_config(SEEK_SCENARIO), SEEK_AT)
    assert_matches_golden(SEEK_GOLDEN, actual)


@pytest.mark.usefixtures("batch_rows")
def test_seek_halves_match_golden(golden_emit: Path) -> None:
    """The golden seek's snapshot phase (`seek(T, T + 1)`) equals the golden's
    leading `r` lines, and `events(T + 1, None)` equals the rest (Claim 11)."""
    snapshot, live = capture_seek_halves(
        golden_emit, scenario_config(SEEK_SCENARIO), SEEK_AT
    )
    golden = SEEK_GOLDEN.read_bytes()
    assert snapshot
    assert all(b'"op":"r"' in line for line in snapshot.splitlines())
    assert snapshot + live == golden


def _set_env(monkeypatch: pytest.MonkeyPatch, name: str, value: str | None) -> None:
    """Set `name` to `value`, or unset it when `value` is None."""
    if value is None:
        monkeypatch.delenv(name, raising=False)
    else:
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize(
    ("memory_limit", "threads", "in_force"),
    [
        (_SMALL_MEMORY_LIMIT, "1", _SMALL_MEMORY_LIMIT),
        (None, None, _DEFAULT_DUCKDB_MEMORY_LIMIT),
    ],
    ids=["10MiB", "default"],
)
def test_goldens_hold_under_memory_limit(
    memory_limit: str | None,
    threads: str | None,
    in_force: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Under the variable at 10 MiB and unset (the measured default), the
    emit's batched cursor reports that limit, and every scenario's stdout and
    file-sink output and the seek answer equal their goldens (Claim 53).

    The 10 MiB case runs one DuckDB thread, so the working set fits the limit;
    the default case runs the default thread cap. Output depends on neither.
    Each case builds its own emit: DuckDB refuses a second connection to one
    database under a different configuration."""
    _set_env(monkeypatch, _MEMORY_LIMIT_ENV, memory_limit)
    _set_env(monkeypatch, _THREADS_ENV, threads)
    emit_dir = build_golden_emit(tmp_path / "plant")
    with open_emit(emit_dir) as emit:
        (((reported,),),) = emit.query_batches(
            "SELECT current_setting('memory_limit')", (), 1
        )
    assert reported == reported_memory_limit(in_force)
    for scenario in SCENARIOS:
        config = scenario_config(scenario)
        for fmt in FORMATS:
            assert_matches_golden(
                stdout_golden(scenario, fmt), capture_stdout(emit_dir, config, fmt)
            )
            out = tmp_path / f"{scenario}-{fmt}"
            out.mkdir()
            assert_matches_golden_dir(
                file_sink_golden_dir(scenario, fmt),
                capture_file_sink(emit_dir, config, fmt, out),
            )
    actual = capture_seek(emit_dir, scenario_config(SEEK_SCENARIO), SEEK_AT)
    assert_matches_golden(SEEK_GOLDEN, actual)
