"""Under `json_keys.keep`, an emit and its twin without the left-out keys
export the same files, in every mode (`_support.json_keys_twin`).

Every file is compared whole, README and manifest included, and the printed
lines with them. The same runs without `keep` differ and hold the left-out
text, so the comparison and the search can both fail.

The devices' twin holds writes to the left-out keys alone. Its outputs are also
compared row by row to the ones `DEVICE_WRITES` gives by hand: no such write is
a log row, a stream event or a version, on the clean halves and on their marked
copies. A README and a manifest name the bundle by its `base.json`'s SHA-256,
which counts the rows of `history`: that text alone is left out of the
comparison. Every instant is in hours from the tape's start.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import pytest
from _support.conformant import assert_conformant
from _support.json_keys_twin import (
    DEVICE_CONFIGS,
    DEVICE_TAPE_END,
    HIDDEN_MARKER,
    KEEP,
    MARKED,
    MODE_CONFIGS,
    ROUND_ALONE,
    detail_column,
    device_dimension_config,
    device_stream_config,
    run_forge,
    write_devices,
    write_marked,
    write_twin,
)

from fabulexa_forge.config.models import TableDecl
from fabulexa_forge.exporters.dimensional.scd import scd2_kept_keys

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from _support.json_keys_twin import Config, Written

    Row = tuple[Any, ...]


@pytest.fixture(scope="module")
def twin(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """The bundle with the left-out keys and the one without them."""
    root = tmp_path_factory.mktemp("twin")
    return (
        write_twin(root / "with", hidden=True),
        write_twin(root / "without", hidden=False),
    )


@pytest.fixture(scope="module")
def devices(tmp_path_factory: pytest.TempPathFactory) -> dict[str, tuple[Path, Path]]:
    """The devices' two halves under `clean`, and each marked copy of both."""
    root = tmp_path_factory.mktemp("devices")
    with_keys = write_devices(root / "clean" / "with", hidden=True)
    without_keys = write_devices(root / "clean" / "without", hidden=False)
    pairs = {"clean": (with_keys, without_keys)}
    for name in MARKED:
        (root / name).mkdir()
        pairs[name] = (
            write_marked(with_keys, name, root / name / "with", hidden=True),
            write_marked(without_keys, name, root / name / "without", hidden=False),
        )
    return pairs


def run_both(
    halves: tuple[Path, Path], config: Config, work: Path
) -> tuple[Written, Written]:
    """`config` over each half, both exiting 0."""
    with_keys, without_keys = (
        run_forge(bundle, config, work / bundle.name) for bundle in halves
    )
    assert with_keys.exit_code == 0, with_keys.printed
    assert without_keys.exit_code == 0, without_keys.printed
    return with_keys, without_keys


def test_both_halves_are_conformant(
    twin: tuple[Path, Path], devices: dict[str, tuple[Path, Path]]
) -> None:
    """Each half of each twin passes every conformance check."""
    for bundle in (*twin, *devices["clean"]):
        assert_conformant(bundle)


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_twins_export_alike_under_keep(
    twin: tuple[Path, Path], tmp_path: Path, mode: str
) -> None:
    """Every file and printed line of the two halves is the same, and nothing
    written holds a left-out value."""
    with_keys, without_keys = run_both(twin, MODE_CONFIGS[mode](KEEP), tmp_path)

    assert with_keys.files
    assert with_keys == without_keys
    assert HIDDEN_MARKER not in with_keys.text()


@pytest.mark.parametrize("mode", MODE_CONFIGS)
def test_twins_differ_without_keep(
    twin: tuple[Path, Path], tmp_path: Path, mode: str
) -> None:
    """With `round` alone the first half's files show the left-out values and
    the second's do not."""
    with_keys, without_keys = run_both(twin, MODE_CONFIGS[mode](ROUND_ALONE), tmp_path)

    assert with_keys.files != without_keys.files
    assert HIDDEN_MARKER in with_keys.text()
    assert HIDDEN_MARKER not in without_keys.text()


# ---------------------------------------------------------------------------
# Writes to left-out keys alone
# ---------------------------------------------------------------------------


def hour(text: str) -> int | None:
    """An exported or streamed timestamp in hours; the empty text is NULL."""
    if not text:
        return None
    elapsed = datetime.fromisoformat(text).replace(tzinfo=UTC) - datetime(
        2024, 1, 1, tzinfo=UTC
    )
    hours, rest = divmod(elapsed.total_seconds(), 3600)
    assert rest == 0, text
    return int(hours)


def log_rows(written: Written) -> list[Row]:
    """The log's (device, event, hour, changes), after checking that `id`
    runs 1..n."""
    rows = written.rows("versions")
    assert [row["id"] for row in rows] == [str(n + 1) for n in range(len(rows))]
    return [
        (
            row["item_id"],
            row["event"],
            hour(row["occurred_at"]),
            json.loads(row["changes"]),
        )
        for row in rows
    ]


def stream_rows(written: Written) -> list[Row]:
    """The stream's (device, op, hour, *after-image values), after checking
    that `seq` runs 1..n."""
    messages = written.messages("devices")
    assert [message["seq"] for message in messages] == [
        n + 1 for n in range(len(messages))
    ]
    return [
        (
            message["key"]["record_id"],
            message["op"],
            hour(message["ts"]),
            *list((message["after"] or {}).values())[1:],
        )
        for message in messages
    ]


def version_rows(written: Written) -> list[Row]:
    """The dimension's (device, valid_from, valid_to, *other columns); a NULL
    cell reads as None."""
    return [
        (
            row.pop("device"),
            hour(row.pop("valid_from")),
            hour(row.pop("valid_to")),
            *(cell or None for cell in row.values()),
        )
        for row in written.rows("dim_device")
    ]


_READERS: dict[str, Callable[[Written], list[Row]]] = {
    "source": log_rows,
    "type2": version_rows,
    "stream": stream_rows,
    "source-online": log_rows,
    "stream-online": stream_rows,
}
"""Each `DEVICE_CONFIGS` output's rows."""

_B1, _B5H1, _B5H2 = '{"bytes":1}', '{"host":"h1","bytes":5}', '{"host":"h2","bytes":5}'
_B10, _B26, _B99 = '{"bytes":10}', '{"bytes":26}', '{"bytes":99}'

_LOG: list[Row] = [
    ("d1", "create", 0, {"detail": [None, _B10], "port": [None, "1"]}),
    ("d2", "create", 0, {"detail": [None, "{}"], "port": [None, "1"]}),
    ("d3", "create", 0, {"port": [None, "1"]}),
    ("d4", "create", 0, {"detail": [None, _B1], "port": [None, "1"]}),
    ("d5", "create", 0, {"detail": [None, _B5H1], "port": [None, "1"]}),
    ("d1", "update", 12, {"detail": [_B10, _B26]}),
    ("d1", "update", 30, {"port": ["1", "9"]}),
    ("d5", "update", 40, {"detail": [_B5H1, _B5H2]}),
    ("d3", "update", 75, {"detail": [None, "{}"]}),
    ("d1", "update", 78, {"detail": [_B26, _B26]}),
]
"""The log of both clean halves under `KEEP`."""

_STREAM: list[Row] = [
    ("d1", "c", 0, _B10, "1"),
    ("d2", "c", 0, "{}", "1"),
    ("d3", "c", 0, None, "1"),
    ("d4", "c", 0, _B1, "1"),
    ("d5", "c", 0, _B5H1, "1"),
    ("d1", "u", 12, _B26, "1"),
    ("d5", "u", 26, _B5H1, "1"),
    ("d1", "u", 30, _B26, "9"),
    ("d5", "u", 40, _B5H2, "1"),
    ("d3", "u", 75, "{}", "1"),
    ("d1", "u", 78, _B26, "9"),
    ("d4", "u", 80, _B1, "1"),
    ("d5", "u", 82, _B5H2, "1"),
]
"""The stream of both: its scope also holds the note (80) and the state (26,
82), which it does not project."""

_VERSIONS: list[Row] = [
    ("d1", 0, 12, _B10, "1"),
    ("d1", 12, 30, _B26, "1"),
    ("d1", 30, 78, _B26, "9"),
    ("d1", 78, None, _B26, "9"),
    ("d2", 0, None, "{}", "1"),
    ("d3", 0, 75, None, "1"),
    ("d3", 75, None, "{}", "1"),
    ("d4", 0, None, _B1, "1"),
    ("d5", 0, 40, _B5H1, "1"),
    ("d5", 40, None, _B5H2, "1"),
]
"""The type-2 dimension of both."""


def _d1_twice(rows: Sequence[Row]) -> list[Row]:
    """Each row of d1 beside its copy's."""
    return [row for row in rows for _ in range(2 if row[0] == "d1" else 1)]


_LOG_ONLINE: list[Row] = [
    *_LOG[:7],
    ("d5", "destroy", 26, {"detail": [_B5H1, None], "port": ["1", None]}),
    *_LOG[8:],
    ("d5", "create", 82, {"detail": [None, _B5H2], "port": [None, "1"]}),
]

_EXPECTED: dict[tuple[str, str], list[Row]] = {
    ("clean", "source"): _LOG,
    ("clean", "stream"): _STREAM,
    ("clean", "type2"): _VERSIONS,
    ("clean", "source-online"): sorted(_LOG_ONLINE, key=lambda row: row[2]),
    ("clean", "stream-online"): [
        *_STREAM[:6],
        ("d5", "d", 26),
        _STREAM[7],
        *_STREAM[9:12],
        ("d5", "c", 82, _B5H2, "1"),
    ],
    ("cells", "source"): _LOG,
    ("cells", "stream"): [*_STREAM, ("d4", "r", DEVICE_TAPE_END, _B99, "1")],
    ("cells", "type2"): [
        *_VERSIONS[:7],
        ("d4", 0, DEVICE_TAPE_END, _B1, "1"),
        ("d4", DEVICE_TAPE_END, None, _B99, "1"),
        *_VERSIONS[8:],
    ],
    ("ties", "source"): [
        *_LOG[:5],
        ("d2", "update", 0, {}),
        *_LOG[5:],
        ("d1", "update", 78, {}),
    ],
    ("ties", "stream"): [
        *_STREAM[:5],
        ("d2", "u", 0, "{}", "1"),
        *_STREAM[5:11],
        _STREAM[10],
        *_STREAM[11:],
    ],
    ("ties", "type2"): _VERSIONS,
    ("copies", "source"): _d1_twice(_LOG),
    ("copies", "stream"): _d1_twice(_STREAM),
    ("copies", "type2"): _d1_twice(_VERSIONS),
}
"""(bundle, output) -> its rows under `KEEP`. A tie at a creation or at a
visible write shows as one update more, with no difference; it is no version.
A tie at a hidden write shows as nothing."""


def files_but_the_emits_digest(written: Written, bundle: Path) -> dict[str, bytes]:
    """Every file of a run over `bundle`, the SHA-256 of its `base.json` read
    as `<emit>`."""
    digest = hashlib.sha256((bundle / "base.json").read_bytes()).hexdigest()
    return {
        path: content.replace(digest.encode(), b"<emit>")
        for path, content in written.files.items()
    }


@pytest.mark.parametrize(("bundle", "output"), _EXPECTED)
def test_no_hidden_write_shows_under_keep(
    devices: dict[str, tuple[Path, Path]], tmp_path: Path, bundle: str, output: str
) -> None:
    """The rows are the declared writes' but the hidden ones, the two halves
    write the same files, and none holds a left-out value."""
    config = DEVICE_CONFIGS[output](KEEP)

    with_keys, without_keys = run_both(devices[bundle], config, tmp_path)

    assert _READERS[output](with_keys) == _EXPECTED[bundle, output]
    assert with_keys.printed == without_keys.printed
    first, second = (
        files_but_the_emits_digest(written, half)
        for written, half in zip(
            (with_keys, without_keys), devices[bundle], strict=True
        )
    )
    assert first == second
    assert HIDDEN_MARKER not in with_keys.text()


_HIDDEN = [("d1", 6), ("d1", 54), ("d1", 88), ("d2", 20), ("d2", 50)]
_HIDDEN_D5 = [("d5", 10), ("d5", 34), ("d5", 82), ("d5", 84)]


@pytest.mark.parametrize(
    ("bundle", "output", "extra"),
    [
        ("clean", "source", [*_HIDDEN, *_HIDDEN_D5]),
        ("clean", "type2", [*_HIDDEN, *_HIDDEN_D5]),
        # The state's change at 82 is an event of the stream either way.
        ("clean", "stream", [*_HIDDEN, *_HIDDEN_D5[:2], _HIDDEN_D5[3]]),
        # Offline from 26 to 82, d5 has no update at 34 and enters at 82.
        ("clean", "source-online", [*_HIDDEN, _HIDDEN_D5[0], _HIDDEN_D5[3]]),
        ("clean", "stream-online", [*_HIDDEN, _HIDDEN_D5[0], _HIDDEN_D5[3]]),
        (
            "cells",
            "stream",
            [
                *_HIDDEN,
                *_HIDDEN_D5[:2],
                _HIDDEN_D5[3],
                ("d1", DEVICE_TAPE_END),
            ],
        ),
        ("cells", "type2", [*_HIDDEN, *_HIDDEN_D5, ("d1", DEVICE_TAPE_END)]),
    ],
)
def test_each_hidden_write_shows_without_keep(
    devices: dict[str, tuple[Path, Path]],
    tmp_path: Path,
    bundle: str,
    output: str,
    extra: list[tuple[str, int]],
) -> None:
    """With `round` alone the first half has one row more per hidden write,
    and the second half has none."""
    config = DEVICE_CONFIGS[output](ROUND_ALONE)
    at = 1 if output == "type2" else 2
    expected = [(row[0], row[at]) for row in _EXPECTED[bundle, output]]

    with_keys, without_keys = (
        Counter((row[0], row[at]) for row in _READERS[output](written))
        for written in run_both(devices[bundle], config, tmp_path)
    )

    assert with_keys == Counter([*expected, *extra])
    assert without_keys == Counter(expected)


def test_shared_instant_lists_the_payload_only_without_keep(
    devices: dict[str, tuple[Path, Path]], tmp_path: Path
) -> None:
    """At 30 d1's left-out key changes beside its port: without `keep` the
    update lists both, and under it the port alone (`_LOG`)."""
    config = DEVICE_CONFIGS["source"](ROUND_ALONE)

    with_keys, _ = run_both(devices["clean"], config, tmp_path)

    (changes,) = (row[3] for row in log_rows(with_keys) if row[:3:2] == ("d1", 30))
    assert changes.keys() == {"detail", "port"}


@pytest.mark.parametrize(
    ("bundle", "cells"),
    [
        ("clean", [(_B26, "9"), ("{}", "1"), ("{}", "1"), (_B1, "1"), (_B5H2, "1")]),
        ("cells", [(_B26, "9"), ("{}", "1"), ("{}", "1"), (_B99, "1"), (_B5H2, "1")]),
    ],
)
def test_state_table_holds_the_kept_cells(
    devices: dict[str, tuple[Path, Path]],
    tmp_path: Path,
    bundle: str,
    cells: list[tuple[str, str]],
) -> None:
    """The state table shows each device's last payload, its kept keys alone."""
    written, _ = run_both(devices[bundle], DEVICE_CONFIGS["source"](KEEP), tmp_path)

    rows = written.rows("devices")
    assert [(row["detail"], row["port"]) for row in rows] == cells


# ---------------------------------------------------------------------------
# What decides a stream's and a dimension's comparison
# ---------------------------------------------------------------------------

_RAW_WRITES = {
    "d1": [6, 12, 30, 54, 78, 88],
    "d2": [20, 50],
    "d3": [75],
    "d5": [10, 34, 40, 82, 84],
}
"""Device -> the hours of its payload's writes after its creation."""

_KEPT_RENDER = {"render": {"detail": {"json_keys": KEEP}}}


@pytest.mark.parametrize(
    ("stream", "updates"),
    [
        pytest.param(
            {"properties": ["port"], "only": ["detail", "port"]},
            _RAW_WRITES,
            id="in-scope-not-projected",
        ),
        pytest.param(
            {"properties": ["port"], "ignore": ["detail"]},
            {"d1": [30], "d4": [80], "d5": [26, 82]},
            id="ignored",
        ),
        pytest.param(
            {"properties": ["detail"], "only": ["detail"], **_KEPT_RENDER},
            {"d1": [12, 78], "d3": [75], "d5": [40]},
            id="in-scope-projected",
        ),
        pytest.param(
            {"properties": ["detail"], "only": ["port"], **_KEPT_RENDER},
            {"d1": [30]},
            id="projected-not-in-scope",
        ),
    ],
)
def test_stream_compares_kept_text_of_what_it_projects(
    devices: dict[str, tuple[Path, Path]],
    tmp_path: Path,
    stream: Config,
    updates: dict[str, list[int]],
) -> None:
    """A payload in the change scope that the stream does not project has no
    `keep`, so each of its writes is an update; `ignore` silences it."""
    bundle, _ = devices["clean"]

    written = run_forge(bundle, device_stream_config(stream), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    updated: dict[str, list[int]] = {}
    for device, op, at, *_ in stream_rows(written):
        if op != "c":
            assert op == "u"
            updated.setdefault(device, []).append(at)
    assert updated == updates


_BYTES = detail_column("traffic", {"keep": ["bytes"]})
_HOST = detail_column("host", {"keep": ["host"]})
_ROUNDED = detail_column("rounded", ROUND_ALONE)
_WHOLE: Config = {"name": "whole", "from": "prop__detail"}

_RAW_STARTS = {"d4": [0]} | {
    device: [0, *hours] for device, hours in _RAW_WRITES.items()
}


@pytest.mark.parametrize(
    ("details", "starts"),
    [
        pytest.param(
            [_BYTES],
            {"d1": [0, 12, 30, 78], "d2": [0], "d3": [0, 75], "d4": [0], "d5": [0]},
            id="one-keep",
        ),
        pytest.param(
            [_BYTES, _HOST],
            {"d1": [0, 12, 30, 78], "d2": [0], "d3": [0, 75], "d4": [0], "d5": [0, 40]},
            id="two-keeps",
        ),
        pytest.param([_BYTES, _WHOLE], _RAW_STARTS, id="keep-and-whole"),
        pytest.param([_BYTES, _ROUNDED], _RAW_STARTS, id="keep-and-round"),
    ],
)
def test_versions_compare_what_every_reader_shows(
    devices: dict[str, tuple[Path, Path]],
    tmp_path: Path,
    details: list[Config],
    starts: dict[str, list[int]],
) -> None:
    """Two `keep` lists version on their union; one column that shows every
    key versions on every write."""
    bundle, _ = devices["clean"]

    written = run_forge(bundle, device_dimension_config(details), tmp_path / "out")

    assert written.exit_code == 0, written.printed
    started: dict[str, list[int]] = {}
    for device, valid_from, *_ in version_rows(written):
        started.setdefault(device, []).append(valid_from)
    assert started == starts


def test_version_of_one_keep_repeats_the_other_column(
    devices: dict[str, tuple[Path, Path]], tmp_path: Path
) -> None:
    """d5's host changes at 40: the column that keeps `bytes` alone shows equal
    values in both versions."""
    bundle, _ = devices["clean"]

    written = run_forge(
        bundle, device_dimension_config([_BYTES, _HOST]), tmp_path / "out"
    )

    assert [row for row in version_rows(written) if row[0] == "d5"] == [
        ("d5", 0, 40, '{"bytes":5}', '{"host":"h1"}', "1"),
        ("d5", 40, None, '{"bytes":5}', '{"host":"h2"}', "1"),
    ]


@pytest.mark.parametrize(
    ("details", "kept"),
    [
        pytest.param([_BYTES], {"detail": ("bytes",)}, id="keep"),
        pytest.param(
            [detail_column("both", {"keep": ["host", "bytes"]}), _BYTES],
            {"detail": ("host", "bytes")},
            id="union-first-reader-first",
        ),
        pytest.param([_BYTES, _HOST], {"detail": ("bytes", "host")}, id="two-keeps"),
        pytest.param([_ROUNDED], {}, id="round-alone"),
        pytest.param([_BYTES, _ROUNDED], {}, id="keep-and-round-alone"),
        pytest.param([_WHOLE], {}, id="from"),
        pytest.param([_WHOLE, _BYTES], {}, id="from-and-keep"),
        pytest.param(
            [
                _BYTES,
                {
                    "name": "other",
                    "derived": {
                        "value_map": {"from": "prop__detail", "map": {"{}": "none"}}
                    },
                },
            ],
            {},
            id="keep-and-value-map",
        ),
        pytest.param(
            [
                _BYTES,
                {
                    "name": "other",
                    "derived": {"timestamp": {"source": "prop__detail"}},
                },
            ],
            {},
            id="keep-and-timestamp",
        ),
        pytest.param(
            [
                _BYTES,
                {
                    "name": "other",
                    "derived": {"decimal": {"from": "prop__detail", "as": [9, 2]}},
                },
            ],
            {},
            id="keep-and-decimal",
        ),
        pytest.param(
            [
                _BYTES,
                {
                    "name": "other",
                    "derived": {
                        "date_parse": {"from": "prop__detail", "format": "%Y-%m-%d"}
                    },
                },
            ],
            {},
            id="keep-and-date-parse",
        ),
        pytest.param(
            [
                _BYTES,
                {
                    "name": "other",
                    "date_ref": {"source": "prop__detail"},
                },
            ],
            {},
            id="keep-and-date-ref-instant",
        ),
        pytest.param(
            [
                _BYTES,
                {
                    "name": "other",
                    "date_ref": {"from": "prop__detail", "format": "%Y-%m-%d"},
                },
            ],
            {},
            id="keep-and-date-ref-parse",
        ),
        pytest.param([], {}, id="no-reader"),
    ],
)
def test_scd2_kept_keys_by_reader(
    details: list[Config], kept: dict[str, tuple[str, ...]]
) -> None:
    """A property has an entry iff every column that reads it has a `keep`;
    the port, read by a `from`, never has one."""
    dimensional = cast("Config", device_dimension_config(details)["dimensional"])
    (table,) = cast("list[Config]", dimensional["tables"])

    assert scd2_kept_keys(TableDecl.model_validate(table)) == kept
