"""The notice for a key a `json_keys` election names and no value has.

A run reports it once per output table, column and key, in every mode, before
it writes a row. The check reads the whole emit, so a window or a `where` does
not change it, and it passes over cells that are not JSON objects.

Every emit is `_support.json_keys_twin`'s, whose payloads the test gives.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from _support.corrupt_runs import hand_edited
from _support.drip import DRIP_WINDOWS, drip_windows
from _support.json_keys_twin import (
    HIDDEN_MARKER,
    KEEP,
    MODE_CONFIGS,
    ROUND_ALONE,
    SESSION,
    SESSION_ID,
    derived_table,
    detail_column,
    device_dimension_config,
    dimensional_envelope,
    run_forge,
    write_devices,
    write_sessions,
)
from _support.notices import RecordingNoticeSink

from exporters._corrupted_bundles import write_drifted_bundle
from fabulexa_forge.config.models import (
    ExportConfig,
    SchemaDrift,
    StreamConfig,
    Target,
)
from fabulexa_forge.notices import JSON_KEY_UNSEEN
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import Emit, open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from _support.json_keys_twin import Config, Election, Written

MISSPELT: Election = {
    "keep": ["bytes", "hsot", "byts"],
    "round": {"byts": 0, "bytes": 0},
}
"""Two keys no payload has, one of them kept and rounded."""

MISSPELT_ROUND: Election = {"round": {"byts": 0, "bytes": 0}}
"""One key no payload has, rounded without `keep`."""

ELECTED: dict[str, list[tuple[str, str]]] = {
    "source": [
        ("sessions", "prop__context"),
        ("sessions", "prop__detail"),
        ("waits", "elem__payload"),
    ],
    "base": [("session", "prop__context"), ("session", "prop__detail")],
    "dimensional": [
        ("dim_session", "prop__context"),
        ("dim_session_version", "prop__detail"),
        ("fact_wait", "elem__payload"),
    ],
    "kind-stream": [("sessions", "prop__context"), ("sessions", "prop__detail")],
    "membership-stream": [("waits", "elem__payload")],
}
"""Each mode's electing (output table or stream, source column), in the order
its config lists them. The source log elects nothing of its own."""

STREAMS = ("kind-stream", "membership-stream")

PAYLOADS = {
    "s1": '{"stage":"moving","host":"web-1","bytes":856146.9}',
    "s2": '{"bytes":12}',
    "s3": "{}",
    "s4": None,
}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The emit holding `PAYLOADS`."""
    return write_sessions(tmp_path_factory.mktemp("sessions") / "emit", PAYLOADS)


def unseen(columns: Sequence[tuple[str, str]], *keys: str) -> list[str]:
    """The notices for `keys` on each of `columns`, in order."""
    return [
        f"table '{table}': json_keys names '{key}' in '{column}', but no value of"
        " it in this emit has that key"
        for table, column in columns
        for key in keys
    ]


def printed_unseen(written: Written) -> list[str]:
    """The unseen-key notices a run printed, in order."""
    return [
        line.removeprefix("notice: ")
        for line in written.printed.splitlines()
        if line.startswith("notice: ") and "json_keys names" in line
    ]


def recorded_unseen(sink: RecordingNoticeSink) -> list[str]:
    """The unseen-key notices a sink received, in order."""
    return [n.message for n in sink.notices if n.code == JSON_KEY_UNSEEN]


# ---------------------------------------------------------------------------
# One notice per table, column and key
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("election", "keys"),
    [(MISSPELT, ("hsot", "byts")), (MISSPELT_ROUND, ("byts",)), (KEEP, ())],
    ids=["keep", "round-alone", "spelt-right"],
)
@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_each_unseen_key_is_noticed_once_per_column(
    bundle: Path, tmp_path: Path, mode: str, election: Election, keys: tuple[str, ...]
) -> None:
    """Every mode names each electing column and each key no value has, in the
    config's order; a key both kept and rounded is named once, and a key some
    value has is not named. The run succeeds."""
    written = run_forge(bundle, MODE_CONFIGS[mode](election), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == unseen(ELECTED[mode], *keys)


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_history_grain_names_the_property_column(
    bundle: Path, tmp_path: Path, grain: str
) -> None:
    """A history fact's `round` reads `value`; its notice names the records
    column of the property whose values those are."""
    source = {"grain": grain, "kind": SESSION, "property": "detail"}
    at = {"name": "at", "from": "sim_time"}
    table = derived_table(
        "fact_detail", "fact", source, [SESSION_ID, at], "value", MISSPELT_ROUND
    )

    written = run_forge(bundle, dimensional_envelope([table]), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == unseen([("fact_detail", "prop__detail")], "byts")


def test_misspelling_in_one_table_of_two_names_that_table(
    bundle: Path, tmp_path: Path
) -> None:
    """Two tables over one column: only the one that misspells its key is
    named."""
    tables = [
        {
            "name": name,
            "kind": SESSION,
            "render": {"prop__context": {"json_keys": {"keep": [key]}}},
        }
        for name, key in (("logins", "bytes"), ("traffic", "byts"))
    ]
    config: Config = {
        "title": "Test export",
        "mode": "source",
        "source": {"tables": tables},
    }

    written = run_forge(bundle, config, tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == unseen([("traffic", "prop__context")], "byts")


def test_two_columns_over_one_payload_give_one_notice(tmp_path: Path) -> None:
    """Two columns of one dimension misspell the same key of the same source
    column: the table is told once."""
    devices = write_devices(tmp_path / "emit", hidden=True)
    columns = [
        detail_column("volume", {"keep": ["bytes", "hsot"]}),
        detail_column("address", {"keep": ["hsot", "host"]}),
    ]

    written = run_forge(devices, device_dimension_config(columns), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == unseen([("dim_device", "prop__detail")], "hsot")


# ---------------------------------------------------------------------------
# What the check reads
# ---------------------------------------------------------------------------

_EMPTY_CELLS = (
    "UPDATE records__session SET prop__context = '{}', prop__detail = '{}'",
    "UPDATE membership__engine__queue__waiters SET elem__payload = '{}'",
)
_EMPTY_HISTORY = ("UPDATE history SET value = '{}' WHERE property = 'detail'",)


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_key_only_history_holds_is_seen(
    bundle: Path, tmp_path: Path, mode: str
) -> None:
    """With every cell emptied, the tracked property's keys are still in its
    `history` and are not reported; the other columns have none."""
    emptied = hand_edited(bundle, tmp_path / "emit", _EMPTY_CELLS)

    written = run_forge(emptied, MODE_CONFIGS[mode](KEEP), tmp_path / "out")

    untracked = [site for site in ELECTED[mode] if site[1] != "prop__detail"]
    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == unseen(untracked, "bytes", "host")


def test_key_only_the_cells_hold_is_seen(bundle: Path, tmp_path: Path) -> None:
    """With the property's `history` emptied, its cells alone have the keys."""
    emptied = hand_edited(bundle, tmp_path / "emit", _EMPTY_HISTORY)

    written = run_forge(emptied, MODE_CONFIGS["base"](KEEP), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == []


@pytest.mark.parametrize("mode", ["source", "base", "dimensional"])
def test_every_window_repeats_the_same_notices(
    bundle: Path, tmp_path: Path, mode: str
) -> None:
    """Each window of a drip gives the notices the full export gives."""
    sink = RecordingNoticeSink()
    config = ExportConfig.model_validate(MODE_CONFIGS[mode](MISSPELT))

    drip_windows(bundle, config, tmp_path / "drip.duckdb", 2, sink)

    assert recorded_unseen(sink) == unseen(ELECTED[mode], "hsot", "byts") * DRIP_WINDOWS


def _selecting_nothing(mode: str) -> Config:
    """`mode`'s config under `MISSPELT`, every table and stream narrowed to a
    value no row has."""
    config: Any = MODE_CONFIGS[mode](MISSPELT)
    if mode == "dimensional":
        units = [table["source"] for table in config["dimensional"]["tables"]]
    else:
        units = config["streams"] if mode in STREAMS else config["source"]["tables"]
    for unit in units:
        unit["where"] = {"origin_number": "999"}
    return config


@pytest.mark.parametrize("mode", ["source", "dimensional", *STREAMS])
def test_where_that_selects_nothing_changes_no_notice(
    bundle: Path, tmp_path: Path, mode: str
) -> None:
    """The output has no row and the notices are the unnarrowed run's."""
    written = run_forge(bundle, _selecting_nothing(mode), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    assert printed_unseen(written) == unseen(ELECTED[mode], "hsot", "byts")
    for name, _column in ELECTED[mode]:
        assert (written.images(name) if mode in STREAMS else written.rows(name)) == []


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_column_a_marked_bundle_lacks_is_not_checked(
    bundle: Path, tmp_path: Path, mode: str
) -> None:
    """A corrupt run dropped one electing column: the run reports the column as
    absent and no key of it, and still checks its neighbours."""
    lost = ELECTED[mode][0][1]
    table = (
        "records__session"
        if lost.startswith("prop__")
        else "membership__engine__queue__waiters"
    )
    drift = SchemaDrift(kind="schema_drift", target=Target(table=table), drop=[lost])
    marked = write_drifted_bundle(bundle, drift, tmp_path / "marked")

    written = run_forge(marked, MODE_CONFIGS[mode](MISSPELT), tmp_path / "out")

    left = [site for site in ELECTED[mode] if site[1] != lost]
    assert written.exit_code == 0, written.printed
    spelt = lost.partition("__")[2] if mode in STREAMS else lost
    assert f"column '{spelt}' is named by" in written.printed
    assert printed_unseen(written) == unseen(left, "hsot", "byts")


# ---------------------------------------------------------------------------
# Cells that are not JSON objects, and the notice's place in a run
# ---------------------------------------------------------------------------

NOT_OBJECTS = {
    "s1": f"stage={HIDDEN_MARKER}",
    "s2": f'[{{"bytes":"{HIDDEN_MARKER}"}}]',
    "s3": "null",
    "s4": f'"{HIDDEN_MARKER}"',
    "s5": f'{{"bytes":"{HIDDEN_MARKER}"',
    "s6": '{"host":"web-1"}',
    "s7": "42",
}
"""Invalid text, an array, a JSON null, a string, a cut-off object and a number,
beside one object."""


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_check_passes_over_cells_that_are_not_objects(
    tmp_path: Path, mode: str
) -> None:
    """The check reads past every such cell, takes no key from one and prints
    none. The run then refuses the first while rendering, after the notices.
    With `round` alone the refusal shows the cell."""
    broken = write_sessions(tmp_path / "emit", NOT_OBJECTS)
    config = MODE_CONFIGS[mode]

    withheld = run_forge(broken, config(KEEP), tmp_path / "keep")
    shown = run_forge(broken, config(ROUND_ALONE), tmp_path / "round")

    expected = unseen(ELECTED[mode], "bytes")
    assert printed_unseen(withheld) == printed_unseen(shown) == expected
    assert withheld.exit_code != 0
    _, _, after_notices = withheld.printed.rpartition(expected[-1])
    assert "json_keys requires a JSON object" in after_notices
    assert HIDDEN_MARKER in shown.printed
    assert HIDDEN_MARKER not in withheld.text()


@pytest.mark.parametrize("mode", STREAMS)
def test_stream_head_notices_at_its_first_pull(
    bundle: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """Opening a head runs no statement and gives no notice; its first pull
    gives them all before the first event, and no later answer repeats them."""
    sink = RecordingNoticeSink()
    config = StreamConfig.model_validate(MODE_CONFIGS[mode](MISSPELT))

    def refuse(*_args: object, **_kwargs: object) -> None:
        pytest.fail("opening a stream head ran a statement")

    with open_emit(bundle) as emit:
        with monkeypatch.context() as patch:
            patch.setattr(Emit, "query", refuse)
            patch.setattr(Emit, "query_batches", refuse)
            head = open_stream_playback(emit, config, None, sink)
            events = head.events(None, None)
        assert recorded_unseen(sink) == []

        next(events)
        assert recorded_unseen(sink) == unseen(ELECTED[mode], "hsot", "byts")

        assert list(events)
        list(head.seek(1))
        assert list(head.events(None, None))
        assert recorded_unseen(sink) == unseen(ELECTED[mode], "hsot", "byts")
