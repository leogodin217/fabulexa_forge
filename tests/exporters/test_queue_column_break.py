"""Every mode over a bundle that breaks C3: `engine__queue.prop__serves`
renamed or dropped.

The conformance fixture's waiters declare that `elem__eligible` holds ids of
the kind `prop__serves` names (`ids_of_kind_in`), so a `schema_drift` of
`prop__serves` breaks C3 and declares it. An export, a stream, a drip and a
tier-1 play of the marked bundle all run: an output that takes every column
carries what the bundle holds, and a config naming the column loses that
column only, with one notice per site. On the same bundle with the marker
removed each such config is refused, as for any absent column.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.drip import DRIP_WINDOWS, drip_windows
from _support.duckdb_introspect import canonical_tables
from _support.notices import RecordingNoticeSink, discard_notice_sink
from reader._fixtures_build import build_spanning

from exporters._corrupted_bundles import unmarked_copy, write_drifted_bundle
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig, SchemaDrift, Target
from fabulexa_forge.errors import ExportError
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    CONTRIBUTES_NO_UPDATE,
    ENTRY_DROPPED,
    OMITTED_FROM_OUTPUT,
    Notice,
    column_absent_notice,
)
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.head import open_playback
from fabulexa_forge.playback.types import PlaybackSelection, RecordAtomSelection
from fabulexa_forge.reader import open_emit, validate

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import pyarrow as pa

    from fabulexa_forge.playback.events import PlaybackEvent

_QUEUE_TABLE = "records__engine__queue"
_SERVES = "prop__serves"
_DRIFTED = "prop__serves_drifted"

_RENAMED = "renamed"
_DROPPED = "dropped"

_DRIFTS: Mapping[str, SchemaDrift] = {
    _RENAMED: SchemaDrift(
        kind="schema_drift",
        target=Target(table=_QUEUE_TABLE),
        rename_to={_SERVES: _DRIFTED},
    ),
    _DROPPED: SchemaDrift(
        kind="schema_drift", target=Target(table=_QUEUE_TABLE), drop=[_SERVES]
    ),
}
"""The two drifts of the queue column."""

_WINDOW_NS = 12
"""The drips' window length: the queues are in the first of three windows, their
waiter in the last."""

_AT = 100
"""The fixture's `slice_at`."""

# ---------------------------------------------------------------------------
# Configs
# ---------------------------------------------------------------------------

_NAMING: dict[str, str] = {
    "dimensional": """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_queue
      role: dim
      scd: type1
      source: {grain: records, kind: engine__queue}
      key: [queue_id]
      columns:
        - {name: queue_id, from: record_id}
        - {name: ward, from: prop__ward}
        - {name: serves, from: prop__serves}
    - name: fact_wait
      role: fact
      source: {grain: membership, kind: engine__queue, property: waiters}
      key: [queue_id, join_index]
      columns:
        - {name: queue_id, from: record_id}
        - {name: join_index, from: join_index}
        - {name: eligible, from: elem__eligible}
""",
    "source": """
title: Test export
mode: source
source:
  tables:
    - name: queue
      kind: engine__queue
      columns: [created_sim_time, prop__ward, prop__serves]
    - name: queue_waiters
      membership: {kind: engine__queue, property: waiters}
  events:
    name: log
    sources:
      - {kind: engine__queue, only: [serves, head]}
      - membership: {kind: engine__queue, property: waiters}
""",
    "base": """
title: Test export
mode: base
base:
  rename:
    - table: records__engine__queue
      columns: {prop__serves: serves, prop__ward: ward}
""",
}
"""Per export mode: a config naming the column, its output column `serves`."""

_TAKING_ALL: dict[str, str] = {
    "source": """
title: Test export
mode: source
source:
  tables:
    - {name: queue, kind: engine__queue}
""",
    "base": "title: Test export\nmode: base\n",
}
"""Per export mode that has one: a config taking every column of the queue."""

_STREAM_NAMING = """
content: state-changes
streams:
  - {name: queues, kind: engine__queue, properties: [ward, serves]}
"""
"""A stream naming the column."""

_STREAM_WAITERS = """
content: membership-events
streams:
  - name: waits
    membership: {kind: engine__queue, property: waiters}
    fields: [subject, eligible]
"""
"""A stream of the waiters, whose `eligible` ids are of the kind the column
named."""

_NOTICES: dict[str, list[Notice]] = {
    "dimensional": [
        column_absent_notice(
            _QUEUE_TABLE,
            _SERVES,
            "output table 'dim_queue' column 'serves' (from)",
            OMITTED_FROM_OUTPUT,
        )
    ],
    "source": [
        column_absent_notice(
            _QUEUE_TABLE, _SERVES, "table 'queue' (columns)", OMITTED_FROM_OUTPUT
        ),
        column_absent_notice(
            _QUEUE_TABLE, "serves", "events source #1 (only)", CONTRIBUTES_NO_UPDATE
        ),
    ],
    "base": [
        column_absent_notice(
            _QUEUE_TABLE,
            _SERVES,
            "base rename for table 'records__engine__queue' (columns)",
            ENTRY_DROPPED,
        )
    ],
    "stream": [
        column_absent_notice(
            _QUEUE_TABLE, "serves", "stream 'queues' (properties)", OMITTED_FROM_OUTPUT
        )
    ],
}
"""Per mode: the column-absent notices its naming config draws, in order."""

_REFUSALS: dict[str, str] = {
    "dimensional": "column 'prop__serves' not found on source of table 'dim_queue'",
    "source": "table 'queue': 'prop__serves' not a column of its source",
    "base": (
        "table 'records__engine__queue': column 'prop__serves' is not a state-at"
        " or key column identity this emit produces"
    ),
    "stream": (
        "stream 'queues': property 'serves' has no prop__serves column on kind"
        " 'engine__queue'"
    ),
}
"""Per mode: the naming config's refusal on an unmarked bundle."""

_PLAY_NAMING = PlaybackSelection(
    records=(
        RecordAtomSelection(
            kind="engine__queue", properties=("ward", "serves"), record_ids=None
        ),
    ),
    memberships=(),
)
"""A tier-1 selection naming the column."""

_PLAY_TAKING_ALL = PlaybackSelection(
    records=(
        RecordAtomSelection(kind="engine__queue", properties=None, record_ids=None),
    ),
    memberships=(),
)
"""A tier-1 selection of every property of the queue."""


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def clean(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformance fixture, uncorrupted."""
    path = tmp_path_factory.mktemp("queue_column") / "clean"
    path.mkdir()
    build_spanning(path)
    return path


@pytest.fixture(scope="module", params=list(_DRIFTS))
def drift(request: pytest.FixtureRequest) -> str:
    """Each drift's name."""
    return str(request.param)


@pytest.fixture(scope="module")
def marked(clean: Path, drift: str) -> Path:
    """The fixture after the drift, as `corrupt` writes it."""
    return write_drifted_bundle(clean, _DRIFTS[drift], clean.with_name(drift))


@pytest.fixture(scope="module")
def unmarked(marked: Path) -> Path:
    """The drifted bundle with its marker removed."""
    return unmarked_copy(marked)


def _config_file(text: str, directory: Path) -> Path:
    """Write a config into `directory`; its path."""
    path = directory / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _export_config(text: str) -> ExportConfig:
    """`text` parsed and validated."""
    return ExportConfig.model_validate(yaml.safe_load(text))


def _export(bundle: Path, config: Path, out: Path) -> int:
    """Export `config` over `bundle` into the DuckDB file `out` through the
    CLI; its exit code."""
    return main(["export", str(bundle), str(config), str(out), "--fmt", "duckdb"])


def _stream(bundle: Path, config: Path) -> int:
    """Stream `config` over `bundle` to stdout through the CLI; its exit code."""
    return main(
        ["stream", str(bundle), str(config), "--fmt", "jsonl", "--sink", "stdout"]
    )


def _absent_lines(stderr: str) -> list[str]:
    """The column-absent notice lines of a CLI run's stderr."""
    return [line for line in stderr.splitlines() if "corrupted bundle" in line]


def _lines(mode: str) -> list[str]:
    """`_NOTICES[mode]` as the CLI prints them."""
    return [f"notice: {notice.message}" for notice in _NOTICES[mode]]


def _events(stdout: str) -> list[dict[str, object]]:
    """The JSONL events of a `stream` run's stdout, which holds nothing else."""
    return [json.loads(line) for line in stdout.splitlines()]


def _records(
    tables: dict[str, tuple[list[str], list[tuple[object, ...]]]],
) -> dict[str, list[dict[str, object]]]:
    """Each table's rows as column -> value, an event log's `changes` parsed."""
    return {
        name: [
            {
                column: json.loads(str(value)) if column == "changes" else value
                for column, value in zip(columns, row, strict=True)
            }
            for row in rows
        ]
        for name, (columns, rows) in tables.items()
    }


def _after_drift(
    tables: dict[str, tuple[list[str], list[tuple[object, ...]]]],
    column: str,
    carried_as: str | None,
) -> dict[str, list[dict[str, object]]]:
    """The clean export's records as the drifted bundle must deliver them:
    `column` gone from every row and every logged change, its value under
    `carried_as` when the output still carries it; all else equal."""
    expected = _records(tables)
    for rows in expected.values():
        for row in rows:
            changes = row.get("changes")
            for holder in (row, changes):
                if isinstance(holder, dict) and column in holder:
                    value = holder.pop(column)
                    if carried_as is not None:
                        holder[carried_as] = value
    return expected


def _play(
    bundle: Path, selection: PlaybackSelection
) -> tuple[list[PlaybackEvent], pa.Table, list[Notice]]:
    """The selection's whole-tape events, its queue snapshot at `_AT` and the
    notices its open delivered."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        playback = open_playback(emit, selection, None, sink)
        events = list(playback.events(None, None))
        state = playback.snapshot(_AT).record_state("engine__queue")
    return events, state, sink.notices


# ---------------------------------------------------------------------------
# The break
# ---------------------------------------------------------------------------


def test_drift_declares_the_check_it_breaks(marked: Path) -> None:
    """`validate` fails C3 alone, and the run's one defect declares it."""
    with open_emit(marked) as emit:
        report = validate(emit)
    manifest = json.loads((marked / "defects.json").read_text(encoding="utf-8"))

    assert [r.check for r in report.results if not r.passed] == ["C3"]
    assert [defect["impact"] for defect in manifest["defects"]] == [["C3"]]


# ---------------------------------------------------------------------------
# A config naming the column, marked bundle
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", list(_NAMING))
def test_export_naming_the_column_loses_it_only(
    mode: str,
    clean: Path,
    drift: str,
    marked: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exit 0 with one notice per site; every other cell is the clean
    export's. Base takes every column, so it still carries the renamed one,
    under the bundle's name."""
    config = _config_file(_NAMING[mode], tmp_path)
    assert _export(clean, config, tmp_path / "clean.duckdb") == 0
    assert _absent_lines(capsys.readouterr().err) == []

    assert _export(marked, config, tmp_path / "marked.duckdb") == 0

    assert _absent_lines(capsys.readouterr().err) == _lines(mode)
    carried_as = _DRIFTED if mode == "base" and drift == _RENAMED else None
    assert _records(canonical_tables(tmp_path / "marked.duckdb")) == _after_drift(
        canonical_tables(tmp_path / "clean.duckdb"), "serves", carried_as
    )


def test_stream_naming_the_column_loses_it_only(
    clean: Path, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 0 with one notice; the events are the clean stream's, each
    after-image less `serves`."""
    config = _config_file(_STREAM_NAMING, tmp_path)
    assert _stream(clean, config) == 0
    expected = _events(capsys.readouterr().out)
    for event in expected:
        after = event["after"]
        assert isinstance(after, dict)
        del after["serves"]

    assert _stream(marked, config) == 0

    captured = capsys.readouterr()
    assert _absent_lines(captured.err) == _lines("stream")
    assert expected
    assert _events(captured.out) == expected


def test_waiters_stream_is_unchanged(
    clean: Path, marked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The waiters stream, `eligible` ids included, is the clean one's, with
    no notice: stderr has the clean run's event counts alone."""
    config = _config_file(_STREAM_WAITERS, tmp_path)
    assert _stream(clean, config) == 0
    unbroken = capsys.readouterr()
    expected = _events(unbroken.out)
    assert "notice:" not in unbroken.err

    assert _stream(marked, config) == 0

    captured = capsys.readouterr()
    assert captured.err == unbroken.err
    assert expected
    assert _events(captured.out) == expected


def test_playback_naming_the_column_loses_it_only(clean: Path, marked: Path) -> None:
    """Tier-1 playback gives one notice and the clean play's events and
    snapshot less `prop__serves`."""
    clean_events, clean_state, _ = _play(clean, _PLAY_NAMING)
    events, state, notices = _play(marked, _PLAY_NAMING)

    assert notices == [
        column_absent_notice(
            _QUEUE_TABLE,
            "serves",
            "record atom 'engine__queue' (properties)",
            OMITTED_FROM_OUTPUT,
        )
    ]
    assert state.equals(clean_state.drop_columns([_SERVES]))
    assert [(event.seq, event.op, event.record_id) for event in events] == [
        (event.seq, event.op, event.record_id) for event in clean_events
    ]
    assert [event.after for event in events] == [
        event.after
        and {name: value for name, value in event.after.items() if name != _SERVES}
        for event in clean_events
    ]


@pytest.mark.parametrize("mode", list(_NAMING))
def test_drip_naming_the_column_loses_it_only(
    mode: str, clean: Path, drift: str, marked: Path, tmp_path: Path
) -> None:
    """Each window delivers the clean drip's tables less the column, with the
    one-shot's notices once per window."""
    config = _export_config(_NAMING[mode])
    sink = RecordingNoticeSink()

    expected = drip_windows(
        clean, config, tmp_path / "clean.duckdb", _WINDOW_NS, discard_notice_sink
    )
    delivered = drip_windows(
        marked, config, tmp_path / "marked.duckdb", _WINDOW_NS, sink
    )

    carried_as = _DRIFTED if mode == "base" and drift == _RENAMED else None
    assert expected[0] != expected[-1]
    assert [_records(tables) for tables in delivered] == [
        _after_drift(tables, "serves", carried_as) for tables in expected
    ]
    assert [
        notice
        for notice in sink.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ] == _NOTICES[mode] * DRIP_WINDOWS


# ---------------------------------------------------------------------------
# An output taking every column
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "column", "drifted"),
    [("source", "serves", "serves_drifted"), ("base", _SERVES, _DRIFTED)],
    ids=["source", "base"],
)
def test_export_taking_every_column_carries_what_the_bundle_holds(
    mode: str,
    column: str,
    drifted: str,
    clean: Path,
    drift: str,
    marked: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exit 0, no column-absent notice: the renamed column is carried under
    its new name with its values, the dropped one is absent."""
    config = _config_file(_TAKING_ALL[mode], tmp_path)
    assert _export(clean, config, tmp_path / "clean.duckdb") == 0

    assert _export(marked, config, tmp_path / "marked.duckdb") == 0

    assert _absent_lines(capsys.readouterr().err) == []
    assert _records(canonical_tables(tmp_path / "marked.duckdb")) == _after_drift(
        canonical_tables(tmp_path / "clean.duckdb"),
        column,
        drifted if drift == _RENAMED else None,
    )


def test_playback_taking_every_property_carries_what_the_bundle_holds(
    clean: Path, drift: str, marked: Path
) -> None:
    """The full property set is the bundle's own: the renamed column under its
    new name, the dropped one absent; no notice."""
    _, clean_state, _ = _play(clean, _PLAY_TAKING_ALL)
    events, state, notices = _play(marked, _PLAY_TAKING_ALL)

    assert notices == []
    assert events
    assert state.to_pydict() == {
        _DRIFTED if name == _SERVES else name: values
        for name, values in clean_state.to_pydict().items()
        if name != _SERVES or drift == _RENAMED
    }


# ---------------------------------------------------------------------------
# The same configs, marker removed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", list(_NAMING))
def test_export_is_refused_on_the_unmarked_copy(
    mode: str, unmarked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 with the mode's absent-column error, and no notice for it."""
    rc = _export(unmarked, _config_file(_NAMING[mode], tmp_path), tmp_path / "out")
    lines = capsys.readouterr().err.splitlines()

    assert rc == 1
    assert lines[-1] == f"ERROR: {_REFUSALS[mode]}"
    assert _absent_lines("\n".join(lines)) == []


def test_stream_is_refused_on_the_unmarked_copy(
    unmarked: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 1 with the stream's absent-property error."""
    rc = _stream(unmarked, _config_file(_STREAM_NAMING, tmp_path))

    assert rc == 1
    assert capsys.readouterr().err.splitlines() == [f"ERROR: {_REFUSALS['stream']}"]


@pytest.mark.parametrize("mode", list(_NAMING))
def test_drip_is_refused_on_the_unmarked_copy(
    mode: str, unmarked: Path, tmp_path: Path
) -> None:
    """The first window raises the one-shot's error and writes nothing."""
    warehouse = tmp_path / "drip.duckdb"
    with pytest.raises(ExportError) as excinfo:
        drip_windows(
            unmarked,
            _export_config(_NAMING[mode]),
            warehouse,
            _WINDOW_NS,
            discard_notice_sink,
        )

    assert str(excinfo.value) == _REFUSALS[mode]
    assert not warehouse.exists()


def test_playback_is_refused_on_the_unmarked_copy(unmarked: Path) -> None:
    """The open raises tier-1's unknown-property error."""
    with pytest.raises(PlaybackError) as excinfo:
        _play(unmarked, _PLAY_NAMING)

    assert str(excinfo.value) == "kind 'engine__queue' has no property 'serves'"
