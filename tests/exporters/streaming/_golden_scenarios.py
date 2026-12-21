"""The golden scenario set: the plant world emit, the scenario configs and the
capture functions the streaming goldens are compared against.

The goldens under `golden/` were captured from the engine as it stood before
the bounded-stream-engine sprint; every later change must reproduce them byte
for byte. The plant world is a conformant emit written through
`_support.sidecar_builder.write_emit` only; every value is fixed, so building
it twice writes identical files. Sim time is whole seconds (`_SECOND` ns) from
the runtime anchor 2024-01-01T00:00:00Z; the trunk is sliced at 100 s.

  - `sensor` (dimension, listed): constant `site`, BIGINT constant
    `installed_at` (a sim instant), tracked `status` and DOUBLE `level`.
      s01 north, created 0: status idle -> active@20 -> idle@60,
          level 1.25 -> 2.5@40
      s02 south, created 0: level 3.125 -> 4.0625@50
      s03 north, created 50
      s04 south, created 10, deactivated 50
      s05 north, created 20
    At 50: c s03, u s02, d s04 -- one of each op at one instant.
  - `valve` (dimension, listed): constant `site`, tracked `state`.
      v01 created 0: open -> closed@20 -> open@50;  v02 created 20;
      v03 created 40, deactivated 60.
    v01's `c` at 0 shares its instant and op with s01 / s02's, so the merge
    orders the streams by name (`assets.valves` before `sensors`), against
    record_id order.
  - `bay` (dimension, listed, unit capacity, served by q1): constant `zone`
    (b1 north, b2 south). Holders (member field `subject`, kind sensor;
    `claim`): b1 s01 10-30 "a", s05 30-60 "b", s03 60- "a"; b2 s02 20-40
    "c".
  - `engine__queue` q1 serves `bay`. Waiters (member field `subject`, kind
    sensor; `priority`): s04 20-40 "2" and s05 20-30 "2" -- two members with
    identical field values joining one owner at one instant -- and s03
    50-60 "1".

The recipe world (`recipes._recipe_fixture`) is not a stream scenario here:
none of its streams carries the five events a scenario needs to cross a
batch boundary at two rows per batch. It feeds the fold-text goldens.
"""

from __future__ import annotations

import contextlib
import io
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import yaml
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.driver import stream_export
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.reader.emit import Emit

GOLDEN_DIR = Path(__file__).parent / "golden"
"""Where the captured streaming goldens live."""

_SECOND = 1_000_000_000
"""One second of sim time, in nanoseconds — the plant world's time unit."""

Format = Literal["jsonl", "debezium"]

FORMATS: tuple[Format, ...] = ("jsonl", "debezium")

_LISTED = OriginDecl("listed", "listed")

_QUEUE_POLICY = {"discipline": "fifo", "on_full": "queue"}


def _s(seconds: int) -> int:
    """`seconds` of sim time in nanoseconds."""
    return seconds * _SECOND


def _types() -> tuple[TypeDecl, ...]:
    """The declared types: bay, sensor, valve."""
    return (
        TypeDecl(
            name="bay",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                prop_column(
                    "prop__zone",
                    "VARCHAR",
                    history_tracked=False,
                    temporal_class="constant",
                ),
            ),
            capacity="units",
            queue=_QUEUE_POLICY,
            element_columns={
                "capacity__holders": (
                    *member_columns("subject", ("sensor",)),
                    {"name": "elem__claim", "type": "VARCHAR"},
                )
            },
            temporal_overrides={"capacity__allocated": (False, "slice_only")},
        ),
        TypeDecl(
            name="sensor",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                prop_column(
                    "prop__site",
                    "VARCHAR",
                    history_tracked=False,
                    temporal_class="constant",
                ),
                prop_column(
                    "prop__installed_at",
                    "BIGINT",
                    history_tracked=False,
                    temporal_class="constant",
                    unit="ns since scenario start",
                ),
                prop_column(
                    "prop__status",
                    "VARCHAR",
                    history_tracked=True,
                    temporal_class="tracked",
                ),
                prop_column(
                    "prop__level",
                    "DOUBLE",
                    history_tracked=True,
                    temporal_class="tracked",
                ),
            ),
        ),
        TypeDecl(
            name="valve",
            role="dimension",
            origins=(_LISTED,),
            properties=(
                prop_column(
                    "prop__site",
                    "VARCHAR",
                    history_tracked=False,
                    temporal_class="constant",
                ),
                prop_column(
                    "prop__state",
                    "VARCHAR",
                    history_tracked=True,
                    temporal_class="tracked",
                ),
            ),
        ),
    )


_ENGINE_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A unit-capacity type's request queue",
    columns=(
        prop_column(
            "prop__serves", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
    element_columns={
        "waiters": (
            *member_columns("subject", ("sensor",)),
            {"name": "elem__priority", "type": "VARCHAR"},
            {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
        )
    },
)


def _record(
    record_id: str,
    record_index: int,
    created: int,
    last_mutation: int,
    deactivated_at: int | None,
    **values: object,
) -> dict[str, object]:
    """One listed-origin records row on the trunk (times in seconds)."""
    row = {
        **structural_row(
            record_id, record_index, _s(created), _s(last_mutation), "listed", None
        ),
        **values,
    }
    if deactivated_at is not None:
        row.update(active=False, deactivated_at=_s(deactivated_at))
    return row


def _sensor(
    record_id: str,
    record_index: int,
    times: tuple[int, int, int | None],
    site: str,
    status: str,
    level: float,
) -> dict[str, object]:
    """One sensor row; `times` is (created, last mutation, deactivated)."""
    created, last_mutation, deactivated = times
    return _record(
        record_id,
        record_index,
        created,
        last_mutation,
        deactivated,
        prop__site=site,
        prop__installed_at=_s(created),
        prop__status=status,
        prop__level=level,
    )


def _bay(
    record_id: str, record_index: int, zone: str, allocated: int
) -> dict[str, object]:
    """One unit-capacity bay row served by q1, created at 0."""
    return _record(
        record_id,
        record_index,
        0,
        0,
        None,
        prop__zone=zone,
        prop__capacity__units=1,
        prop__capacity__allocated=allocated,
        prop__capacity__retiring=False,
        prop__capacity__queue="q1",
        ref_index__capacity__queue=0,
    )


def _records() -> dict[str, list[dict[str, object]]]:
    """Every records table's rows (see the module docstring)."""
    return {
        "records__bay": [_bay("b1", 0, "north", 1), _bay("b2", 1, "south", 0)],
        "records__sensor": [
            _sensor("s01", 0, (0, 60, None), "north", "idle", 2.5),
            _sensor("s02", 1, (0, 50, None), "south", "idle", 4.0625),
            _sensor("s03", 2, (50, 50, None), "north", "idle", 0.5),
            _sensor("s04", 3, (10, 50, 50), "south", "idle", 7.75),
            _sensor("s05", 4, (20, 20, None), "north", "active", 9.375),
        ],
        "records__valve": [
            _record("v01", 0, 0, 50, None, prop__site="north", prop__state="open"),
            _record("v02", 1, 20, 20, None, prop__site="south", prop__state="open"),
            _record("v03", 2, 40, 60, 60, prop__site="north", prop__state="closed"),
        ],
        "records__engine__queue": [
            {**structural_row("q1", 0, 0, 0, "engine", None), "prop__serves": "bay"}
        ],
    }


def _subject(record_id: str, **elements: object) -> dict[str, object]:
    """A membership row's sensor `subject` pair plus its element values."""
    return {
        "member__subject__kind": "sensor",
        "member__subject__id": record_id,
        **{f"elem__{name}": value for name, value in elements.items()},
    }


def _interval(
    owner: str,
    joined: int,
    left: int | None,
    join_index: int,
    elements: dict[str, object],
) -> dict[str, object]:
    """One membership interval on the trunk (times in seconds)."""
    return membership_row(
        owner, _s(joined), None if left is None else _s(left), join_index, elements
    )


def _memberships() -> dict[str, list[dict[str, object]]]:
    """Every membership table's rows (see the module docstring)."""
    return {
        "membership__bay__capacity__holders": [
            _interval("b1", 10, 30, 0, _subject("s01", claim="a")),
            _interval("b1", 30, 60, 1, _subject("s05", claim="b")),
            _interval("b1", 60, None, 2, _subject("s03", claim="a")),
            _interval("b2", 20, 40, 0, _subject("s02", claim="c")),
        ],
        "membership__engine__queue__waiters": [
            _interval(
                "q1", 20, 40, 0, _subject("s04", priority="2", on_acquired_rule="c")
            ),
            _interval(
                "q1", 20, 30, 1, _subject("s05", priority="2", on_acquired_rule="b")
            ),
            _interval(
                "q1", 50, 60, 2, _subject("s03", priority="1", on_acquired_rule="a")
            ),
        ],
    }


def _history() -> list[dict[str, object]]:
    """Every tracked series, creation seeds included (times in seconds)."""
    series = [
        ("sensor", "s01", "status", 0, "idle"),
        ("sensor", "s01", "level", 0, "1.25"),
        ("sensor", "s01", "status", 20, "active"),
        ("sensor", "s01", "level", 40, "2.5"),
        ("sensor", "s01", "status", 60, "idle"),
        ("sensor", "s02", "status", 0, "idle"),
        ("sensor", "s02", "level", 0, "3.125"),
        ("sensor", "s02", "level", 50, "4.0625"),
        ("sensor", "s03", "status", 50, "idle"),
        ("sensor", "s03", "level", 50, "0.5"),
        ("sensor", "s04", "status", 10, "idle"),
        ("sensor", "s04", "level", 10, "7.75"),
        ("sensor", "s05", "status", 20, "active"),
        ("sensor", "s05", "level", 20, "9.375"),
        ("valve", "v01", "state", 0, "open"),
        ("valve", "v01", "state", 20, "closed"),
        ("valve", "v01", "state", 50, "open"),
        ("valve", "v02", "state", 20, "open"),
        ("valve", "v03", "state", 40, "closed"),
        *(
            ("bay", bay, prop, 0, value)
            for bay in ("b1", "b2")
            for prop, value in (("capacity__units", "1"), ("capacity__queue", "q1"))
        ),
    ]
    return [
        history_row(kind, record_id, prop, _s(at), value)
        for kind, record_id, prop, at, value in series
    ]


def build_golden_emit(dest: Path) -> Path:
    """Write the plant world emit into `dest` (created if absent).

    Args:
        dest: The emit directory.

    Returns:
        `dest`.
    """
    dest.mkdir(parents=True, exist_ok=True)
    write_emit(
        dest,
        types=_types(),
        engine_kinds=(_ENGINE_QUEUE,),
        rows={"history": _history(), **_records(), **_memberships()},
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": _s(100),
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "enum_domains": {
                "sensor": {"status": enum_options("active", "idle")},
                "engine__queue": {"serves": enum_options("bay")},
            },
        },
    )
    return dest


_DEBEZIUM = """
debezium:
  schemas_enable: true
  source:
    connector: postgres
    name: plant
    db: plant
    schema: public
    version: 2.5.0.Final
"""

SCENARIOS: dict[str, str] = {
    "state_changes": """
content: state-changes
streams:
  - name: sensors
    kind: sensor
    properties: [status, level, site]
  - name: assets.valves
    kind: valve
    properties: [state]
""",
    "kind_where": """
content: state-changes
streams:
  - name: sensors.north
    kind: sensor
    properties: [status]
    where: {prop__site: north}
  - name: sensors.west
    kind: sensor
    properties: [status]
    where: {prop__site: west}
""",
    "render": """
content: state-changes
streams:
  - name: sensors
    kind: sensor
    properties: [level, installed_at]
    render:
      level: {decimal: [6, 2]}
      installed_at: {instant: timestamp}
""",
    "keys": """
content: state-changes
keys: {sensor: record_index}
streams:
  - name: sensors
    kind: sensor
    properties: [status]
  - name: valves
    kind: valve
    properties: [state]
""",
    "membership": """
content: membership-events
streams:
  - name: bay.holders
    membership: {kind: bay, property: capacity__holders}
    fields: [subject, claim]
  - name: queue.waiters
    membership: {kind: engine__queue, property: waiters}
    fields: [priority]
""",
    "membership_where": """
content: membership-events
streams:
  - name: bay.holders.north
    membership: {kind: bay, property: capacity__holders}
    fields: [subject, claim]
    where: {prop__zone: north}
""",
}
"""Scenario name -> its StreamConfig YAML (the Debezium block is appended).

`kind_where`'s `sensors.west` selects no sensor: its declared topic is the
one with no events, whose file-sink golden is empty."""

EMPTY_TOPIC = ("kind_where", "sensors.west")
"""(scenario, topic) of the one declared topic with no events."""

SEEK_SCENARIO = "state_changes"
"""The seek golden's scenario: state-changes, no `render` map."""

SEEK_AT = _s(30)
"""The seek golden's mid-tape position T."""


SEEK_GOLDEN = GOLDEN_DIR / SEEK_SCENARIO / "seek.jsonl"
"""The seek answer's golden."""


def stdout_golden(scenario: str, fmt: Format) -> Path:
    """The golden of a scenario's stdout bytes in `fmt`."""
    return GOLDEN_DIR / scenario / f"stdout.{fmt}"


def file_sink_golden_dir(scenario: str, fmt: Format) -> Path:
    """The golden directory of a scenario's file-sink topic files in `fmt`."""
    return GOLDEN_DIR / scenario / f"file-{fmt}"


def scenario_config(name: str) -> StreamConfig:
    """The scenario's StreamConfig, Debezium block included.

    Args:
        name: A key of SCENARIOS.

    Returns:
        The validated config.
    """
    return StreamConfig.model_validate(yaml.safe_load(SCENARIOS[name] + _DEBEZIUM))


def _anchor(emit: Emit, config: StreamConfig) -> EffectiveAnchor | None:
    """The effective anchor a CLI run resolves: the config's rebase over the
    sidecar's runtime anchor."""
    return resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)


def capture_stdout(emit_dir: Path, config: StreamConfig, fmt: Format) -> bytes:
    """The bytes an unpaced stdout run writes.

    Args:
        emit_dir: The emit directory.
        config: The scenario config.
        fmt: The output format.

    Returns:
        Everything the run wrote to stdout.
    """
    buffer = io.BytesIO()
    stdout = io.TextIOWrapper(buffer, encoding="utf-8")
    with open_emit(emit_dir) as emit, contextlib.redirect_stdout(stdout):
        stream_export(
            emit,
            config,
            fmt,
            "stdout",
            None,
            _anchor(emit, config),
            notice_sink=discard_notice_sink,
        )
    stdout.detach()
    return buffer.getvalue()


def capture_file_sink(
    emit_dir: Path, config: StreamConfig, fmt: Format, out: Path
) -> dict[str, bytes]:
    """The per-topic files an unpaced file-sink run writes into `out`.

    Args:
        emit_dir: The emit directory.
        config: The scenario config.
        fmt: The output format.
        out: An existing, empty directory.

    Returns:
        File name -> bytes, for every file the run wrote.
    """
    with open_emit(emit_dir) as emit:
        stream_export(
            emit,
            config,
            fmt,
            "file",
            out,
            _anchor(emit, config),
            notice_sink=discard_notice_sink,
        )
    return {path.name: path.read_bytes() for path in sorted(out.iterdir())}


def _render_jsonl(emit: Emit, config: StreamConfig) -> Callable[[StreamEvent], bytes]:
    """The JSONL line renderer a CLI run resolves over `emit`."""
    anchor = _anchor(emit, config)
    render = resolve_stream_render(emit, config, "jsonl", anchor, discard_notice_sink)
    return lambda event: render.render_bytes(event) + b"\n"


def capture_seek(emit_dir: Path, config: StreamConfig, at_sim_time: int) -> bytes:
    """A seek at `at_sim_time` (snapshot phase, then live phase) as JSONL lines.

    Args:
        emit_dir: The emit directory.
        config: The scenario config (state-changes).
        at_sim_time: The seek position T, in ns.

    Returns:
        One JSONL line per event of the answer.
    """
    with open_emit(emit_dir) as emit:
        head = open_stream_playback(
            emit, config, _anchor(emit, config), discard_notice_sink
        )
        line = _render_jsonl(emit, config)
        return b"".join(line(event) for event in head.seek(at_sim_time))


def capture_seek_halves(
    emit_dir: Path, config: StreamConfig, at_sim_time: int
) -> tuple[bytes, bytes]:
    """A seek's two halves, each asked alone, as JSONL lines: the snapshot
    phase (`seek(T, T + 1)`) and the live phase (`events(T + 1, None)`).

    Args:
        emit_dir: The emit directory.
        config: The scenario config (state-changes).
        at_sim_time: The seek position T, in ns.

    Returns:
        (snapshot lines, live lines).
    """
    with open_emit(emit_dir) as emit:
        head = open_stream_playback(
            emit, config, _anchor(emit, config), discard_notice_sink
        )
        line = _render_jsonl(emit, config)
        snapshot = head.seek(at_sim_time, at_sim_time + 1)
        live = head.events(at_sim_time + 1, None)
        return (
            b"".join(line(event) for event in snapshot),
            b"".join(line(event) for event in live),
        )
