"""An emit whose JSON payloads stand in every place `json_keys` reaches, its
twin without the left-out keys, and one config per mode that publishes them.

`write_sessions` writes one `session` per payload, from the payloads given:

- `prop__context` (constant VARCHAR) holds the session's payload.
- `prop__detail` (tracked VARCHAR) holds it too; its one history row is the
  creation's.
- `prop__bytes` (constant BIGINT) holds no JSON.
- `engine__queue` q1's `waiters` has one interval per session, never closed:
  `elem__session` and the member field `subject` name it, `elem__payload`
  (VARCHAR) holds the payload, `elem__wait` is a BIGINT and
  `elem__on_acquired_rule` is NULL (a session runs no lifecycle).

`write_twin` writes one declaration of payloads twice, with and without the
keys `KEEP` leaves out. The two bundles differ in nothing else.

`write_devices` does the same for `DEVICE_WRITES`, whose payloads change over
time: a write that changes only left-out keys is absent from the second half.
`write_marked` corrupts a half as `MARKED` names.

`MODE_CONFIGS` holds each mode's config under a given election, and
`DEVICE_CONFIGS` each output a device's write could show in. `run_forge` runs a
config through the CLI and returns everything it wrote.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from _support.corrupt_runs import (
    collide_history,
    copy_record,
    duplicate_history_row,
    duplicate_record,
    mutate_cell,
    run_corrupt,
)
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    write_emit,
)
from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    Config = dict[str, object]
    Election = Mapping[str, object]
    Members = tuple[tuple[str, str], ...]
    """A payload's (key, value text) members, in order."""

SESSION = "session"
QUEUE = "engine__queue"
WAITERS = {"kind": QUEUE, "property": "waiters"}

_LOGIN = OriginDecl("arrives:login", "arrives", name="login")

_TAPE_END = 100

_RUNTIME: dict[str, object] = {
    "runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"}
}


def _trunk(slice_at: int) -> list[dict[str, object]]:
    """The sole branch of a tape ending at `slice_at`."""
    return [
        {"fork_path": "trunk", "parent": None, "slice_at": slice_at, "replication": ""}
    ]


def write_sessions(dest: Path, payloads: Mapping[str, str | None]) -> Path:
    """Write the emit into `dest`, which it creates.

    Args:
        dest: The bundle's directory; must not exist.
        payloads: Session id -> the text each of its JSON columns holds.

    Returns:
        `dest`.
    """
    dest.mkdir(parents=True)
    sessions, waits, history = [], [], []
    for index, (session, payload) in enumerate(payloads.items()):
        structural = structural_row(
            session, index, index, index, _LOGIN.origin_id, index
        )
        sessions.append(
            structural
            | {"prop__context": payload, "prop__detail": payload, "prop__bytes": index}
        )
        history.append(history_row(SESSION, session, "detail", index, payload))
        elements: dict[str, object] = {
            "elem__session": session,
            "elem__payload": payload,
            "elem__wait": index,
            "elem__on_acquired_rule": None,
            "member__subject__kind": SESSION,
            "member__subject__id": session,
        }
        waits.append(membership_row("q1", index, None, index, elements))
    queue = structural_row("q1", 0, 0, 0, "engine", None)
    write_emit(
        dest,
        types=(
            TypeDecl(
                name=SESSION,
                role="fact",
                origins=(_LOGIN,),
                properties=(
                    _constant("prop__context", "VARCHAR"),
                    _tracked("prop__detail", "VARCHAR"),
                    _constant("prop__bytes", "BIGINT"),
                ),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name=QUEUE,
                role="dimension",
                description="A line of waiting sessions",
                columns=(),
                element_columns={
                    "waiters": (
                        {"name": "elem__session", "type": "VARCHAR"},
                        {"name": "elem__payload", "type": "VARCHAR"},
                        {"name": "elem__wait", "type": "BIGINT"},
                        {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
                        *member_columns("subject", (SESSION,)),
                    )
                },
            ),
        ),
        rows={
            "records__session": sessions,
            "records__engine__queue": [queue],
            "membership__engine__queue__waiters": waits,
            "history": history,
        },
        branches=_trunk(_TAPE_END),
        extra=_RUNTIME,
    )
    return dest


def _constant(name: str, sql_type: str) -> dict[str, object]:
    """One constant, untracked `prop__` column."""
    return prop_column(name, sql_type, history_tracked=False, temporal_class="constant")


def _tracked(name: str, sql_type: str) -> dict[str, object]:
    """One history-tracked `prop__` column."""
    return prop_column(name, sql_type, history_tracked=True, temporal_class="tracked")


# ---------------------------------------------------------------------------
# The twin
# ---------------------------------------------------------------------------

KEEP: Election = {"keep": ["bytes", "host"], "round": {"bytes": 0}}
"""The election the twin's bundles export alike under."""

ROUND_ALONE: Election = {"round": {"bytes": 0}}
"""The same without `keep`: it publishes every key."""

HIDDEN_MARKER = "exfiltration"
"""A text that only values of left-out keys hold."""

_HIDDEN_KEYS = frozenset({"stage", "notes"})

_MEMBERS: dict[str, Members | None] = {
    "s1": (("stage", f'"{HIDDEN_MARKER}"'), ("bytes", "856146.9777669674")),
    "s2": (("bytes", "60210.5"), ("stage", '"idle"'), ("host", '{"name":"web-1"}')),
    "s3": (("stage", '"auth_failed"'), ("notes", f'["{HIDDEN_MARKER}"]')),
    "s4": (("host", "null"), ("bytes", "12")),
    "s5": (),
    "s6": None,
}
"""Session -> its payload's members, or None for NULL."""


def _payload(members: Members | None, *, hidden: bool) -> str | None:
    """A payload's compact JSON text, its left-out keys written iff `hidden`."""
    if members is None:
        return None
    written = [
        f'"{key}":{value}'
        for key, value in members
        if hidden or key not in _HIDDEN_KEYS
    ]
    return "{" + ",".join(written) + "}"


def write_twin(dest: Path, *, hidden: bool) -> Path:
    """Write one half of the twin into `dest`, which it creates.

    Args:
        dest: The bundle's directory; must not exist.
        hidden: Whether the payloads hold the left-out keys.

    Returns:
        `dest`.
    """
    payloads = {
        session: _payload(members, hidden=hidden)
        for session, members in _MEMBERS.items()
    }
    return write_sessions(dest, payloads)


# ---------------------------------------------------------------------------
# The twin whose payloads change
# ---------------------------------------------------------------------------

DEVICE = "device"

HOUR = 3_600_000_000_000
"""One hour of sim time: the unit of every instant of a device."""

DEVICE_TAPE_END = 90
"""The devices' tape's end, in hours."""

_STATE = "state__power"


def _detail(
    stage: str, *, host: str | None = None, count: str | None = None
) -> Members:
    """A device's payload: the left-out `stage`, then the kept keys given."""
    kept = (("host", host), ("bytes", count))
    return (
        ("stage", f'"{stage}"'),
        *((key, value) for key, value in kept if value is not None),
    )


def _created(detail: Members | None) -> tuple[int, dict[str, object]]:
    """A device's creation at 0: its payload and what every device starts with."""
    return (
        0,
        {
            "detail": detail,
            "port": "1",
            "note": "new",
            _STATE: "online",
            "run__power": "1",
        },
    )


DEVICE_WRITES: dict[str, tuple[tuple[int, dict[str, object]], ...]] = {
    "d1": (
        _created(_detail("idle", count="10.2")),
        (6, {"detail": _detail("moving", count="10.2")}),
        (12, {"detail": _detail("moving", count="25.7")}),
        (30, {"detail": _detail("staging", count="25.7"), "port": "9"}),
        (54, {"detail": _detail(HIDDEN_MARKER, count="25.7")}),
        (78, {"detail": _detail(HIDDEN_MARKER, count="25.9")}),
        (88, {"detail": _detail("done", count="25.9")}),
    ),
    "d2": (
        _created(_detail("idle")),
        (20, {"detail": _detail("moving")}),
        (50, {"detail": _detail(HIDDEN_MARKER)}),
    ),
    "d3": (_created(None), (75, {"detail": _detail("idle")})),
    "d4": (_created(_detail("idle", count="1")), (80, {"note": "moved"})),
    "d5": (
        _created(_detail("idle", host='"h1"', count="5")),
        (10, {"detail": _detail("moving", host='"h1"', count="5")}),
        (26, {_STATE: "offline"}),
        (34, {"detail": _detail("staging", host='"h1"', count="5")}),
        (40, {"detail": _detail("staging", host='"h2"', count="5")}),
        (82, {"detail": _detail("parked", host='"h2"', count="5"), _STATE: "online"}),
        (84, {"detail": _detail("done", host='"h2"', count="5")}),
    ),
}
"""Device -> its writes: hour, then property -> value (`detail`'s as members).

d1 has a hidden write at 6, 54 and 88 (its last) and one beside its port's
change at 30; its count changes at 12, and at 78 by less than a whole number.
Every later write of d2 is hidden. d3's payload goes from NULL to one with no
kept key. d4 changes only its note. d5 is offline from 26 to 82: its hidden
writes lie before, within, at the end of and after that span, and its host
changes within it. From 48 to 72, the third day, every write is hidden."""


def _device_rows(
    *, hidden: bool
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """One half's records rows and history: a history row where a value
    changes in that half."""
    records, history = [], []
    for index, (device, writes) in enumerate(DEVICE_WRITES.items()):
        current: dict[str, object] = {}
        last_write = entered = 0
        for hour, values in writes:
            for prop, value in values.items():
                text = (
                    _detail_at(device, hour, hidden=hidden)
                    if prop == "detail"
                    else cast("str", value)
                )
                if prop in current and current[prop] == text:
                    continue
                current[prop] = text
                last_write = hour * HOUR
                if prop == _STATE:
                    entered = last_write
                history.append(history_row(DEVICE, device, prop, last_write, text))
        cells = {f"prop__{prop}": value for prop, value in current.items()}
        records.append(
            structural_row(device, index, 0, last_write, _LOGIN.origin_id, index)
            | cells
            | {
                "prop__port": int(cast("str", current["port"])),
                "prop__run__power": 1,
                "prop__entered__power": entered,
            }
        )
    return records, history


def _detail_at(device: str, hour: int, *, hidden: bool) -> str | None:
    """The text a half writes for the payload `device` gets at `hour`."""
    values = dict(DEVICE_WRITES[device])[hour]
    return _payload(cast("Members | None", values["detail"]), hidden=hidden)


def write_devices(dest: Path, *, hidden: bool) -> Path:
    """Write one half of the devices' twin into `dest`, which it creates.

    Args:
        dest: The bundle's directory; must not exist.
        hidden: Whether the payloads hold the left-out keys.

    Returns:
        `dest`.
    """
    dest.mkdir(parents=True)
    records, history = _device_rows(hidden=hidden)
    write_emit(
        dest,
        types=(
            TypeDecl(
                name=DEVICE,
                role="dimension",
                origins=(_LOGIN,),
                properties=(
                    _tracked("prop__detail", "VARCHAR"),
                    _tracked("prop__port", "BIGINT"),
                    _tracked("prop__note", "VARCHAR"),
                ),
                lifecycles=("power",),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
        ),
        lifecycles=(
            LifecycleDecl(
                name="power",
                initial_state="online",
                states=(StateDecl("online"), StateDecl("offline")),
                roles=(),
            ),
        ),
        rows={f"records__{DEVICE}": records, "history": history},
        branches=_trunk(DEVICE_TAPE_END * HOUR),
        extra=_RUNTIME,
    )
    return dest


# ---------------------------------------------------------------------------
# Marked copies
# ---------------------------------------------------------------------------

_DEVICES = f"records__{DEVICE}"

_SEED = 1


def _cell(device: str, members: Members, *, hidden: bool) -> dict[str, object]:
    """The operation setting `device`'s payload cell to `members`."""
    sentinel = {"kind": "sentinel", "value": _payload(members, hidden=hidden)}
    return mutate_cell(_DEVICES, device, "prop__detail", sentinel)


def _tie(
    operation: Callable[[str, str, str, str], dict[str, object]],
    device: str,
    hour: int,
    *,
    hidden: bool,
) -> dict[str, object]:
    """`operation` on the history row of the payload `device` got at `hour`."""
    text = _detail_at(device, hour, hidden=hidden)
    assert text is not None
    return operation(DEVICE, device, "detail", text)


def _cells_operations(*, hidden: bool) -> list[dict[str, object]]:
    """d4's cell differs from its history in a kept key; d1's, in the half
    that has one, in a left-out key alone."""
    kept = _cell("d4", _detail("idle", count="99"), hidden=hidden)
    if not hidden:
        return [kept]
    return [kept, _cell("d1", _detail("lost", count="25.9"), hidden=hidden)]


def _ties_operations(*, hidden: bool) -> list[dict[str, object]]:
    """Two rows at d2's creation and two at d1's visible write at 78. The half
    with left-out keys also has two rows at d1's hidden write at 30."""
    visible = _tie(duplicate_history_row, "d1", 78, hidden=hidden)
    if not hidden:
        return [visible, _tie(duplicate_history_row, "d2", 0, hidden=hidden)]
    return [
        visible,
        _tie(collide_history, "d2", 20, hidden=hidden),
        _tie(collide_history, "d1", 54, hidden=hidden),
    ]


def _copies_operations(*, hidden: bool) -> list[dict[str, object]]:
    """d1's records row twice; the copy's cell differs in a left-out key, in
    the half that has one."""
    if not hidden:
        return [copy_record(_DEVICES, "d1")]
    lost = _payload(_detail("lost", count="25.9"), hidden=hidden)
    return [duplicate_record(_DEVICES, "d1", "prop__detail", lost)]


MARKED = {
    "cells": _cells_operations,
    "ties": _ties_operations,
    "copies": _copies_operations,
}
"""A marked copy's name -> the corrupt operations that make it of a half."""


def write_marked(half: Path, name: str, out: Path, *, hidden: bool) -> Path:
    """Corrupt one half of the devices' twin as `MARKED[name]` says.

    Args:
        half: The half's bundle directory.
        name: A `MARKED` name.
        out: The output bundle's directory.
        hidden: Whether `half` holds the left-out keys.

    Returns:
        `out`.
    """
    return run_corrupt(half, MARKED[name](hidden=hidden), out, _SEED)


# ---------------------------------------------------------------------------
# One config per mode
# ---------------------------------------------------------------------------


def source_config(election: Election) -> Config:
    """The state table, the junction and the log over both, all electing."""
    keys = {"json_keys": election}
    return {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "sessions",
                    "kind": SESSION,
                    "render": {"prop__context": keys, "prop__detail": keys},
                },
                {
                    "name": "waits",
                    "membership": WAITERS,
                    "render": {"elem__payload": keys},
                },
            ],
            "events": {
                "name": "versions",
                "sources": [{"kind": SESSION}, {"membership": WAITERS}],
            },
        },
    }


def base_config(election: Election) -> Config:
    """The records table, both its JSON columns electing."""
    keys = {"json_keys": election}
    return {
        "title": "Test export",
        "mode": "base",
        "base": {
            "render": [
                {
                    "table": "records__session",
                    "render": {"prop__context": keys, "prop__detail": keys},
                }
            ]
        },
    }


def derived_table(
    name: str,
    role: str,
    source: Mapping[str, object],
    columns: Sequence[Mapping[str, object]],
    details_from: str,
    election: Election,
) -> Config:
    """A dimensional table keyed by `columns`, its `details` electing over
    `details_from`."""
    details = {"json_keys": {"from": details_from, **election}}
    return {
        "name": name,
        "role": role,
        "source": source,
        "key": [column["name"] for column in columns],
        "columns": [*columns, {"name": "details", "derived": details}],
    }


def dimensional_envelope(tables: Sequence[Config]) -> Config:
    """A dimensional export of `tables`."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": list(tables)},
    }


SESSION_ID: Config = {"name": "session", "from": "record_id"}
"""The session id column of a records or history grain."""


def dimensional_config(election: Election) -> Config:
    """A type-1 and a type-2 session dimension and the membership fact."""
    sessions = {"grain": "records", "kind": SESSION}
    since = {"name": "since", "derived": {"scd_window": "valid_from"}}
    waits = {"grain": "membership", **WAITERS}
    waiter = {"name": "session", "from": "elem__session"}
    return dimensional_envelope(
        [
            {"scd": "type1"}
            | derived_table(
                "dim_session", "dim", sessions, [SESSION_ID], "prop__context", election
            ),
            {"scd": "type2"}
            | derived_table(
                "dim_session_version",
                "dim",
                sessions,
                [SESSION_ID, since],
                "prop__detail",
                election,
            ),
            derived_table(
                "fact_wait", "fact", waits, [waiter], "elem__payload", election
            ),
        ]
    )


def kind_stream_config(election: Election) -> Config:
    """The session stream, both JSON properties electing."""
    keys = {"json_keys": election}
    return {
        "content": "state-changes",
        "streams": [
            {
                "name": "sessions",
                "kind": SESSION,
                "properties": ["context", "detail"],
                "render": {"context": keys, "detail": keys},
            }
        ],
    }


def membership_stream_config(election: Election) -> Config:
    """The waiters stream, its payload field electing."""
    return {
        "content": "membership-events",
        "streams": [
            {
                "name": "waits",
                "membership": WAITERS,
                "fields": ["session", "payload"],
                "render": {"payload": {"json_keys": election}},
            }
        ],
    }


MODE_CONFIGS: dict[str, Callable[[Election], Config]] = {
    "source": source_config,
    "base": base_config,
    "dimensional": dimensional_config,
    "kind-stream": kind_stream_config,
    "membership-stream": membership_stream_config,
}
"""Each mode's config builder; streams take one config per content."""


def device_source_config(election: Election, selection: Mapping[str, object]) -> Config:
    """The devices' state table and their log, which audits the payload and
    the port; `selection` narrows the log's source."""
    columns = ["created_sim_time", "prop__detail", "prop__port"]
    return {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "devices",
                    "kind": DEVICE,
                    "columns": columns,
                    "render": {"prop__detail": {"json_keys": election}},
                }
            ],
            "events": {
                "name": "versions",
                "sources": [{"kind": DEVICE, "only": ["detail", "port"], **selection}],
            },
        },
    }


def device_dimension_config(details: Sequence[Mapping[str, object]]) -> Config:
    """A type-2 device dimension whose columns beside the port are `details`."""
    return dimensional_envelope(
        [
            {
                "name": "dim_device",
                "role": "dim",
                "scd": "type2",
                "source": {"grain": "records", "kind": DEVICE},
                "key": ["device", "valid_from"],
                "columns": [
                    {"name": "device", "from": "record_id"},
                    *details,
                    {"name": "port", "from": "prop__port"},
                    {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
                    {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
                ],
            }
        ]
    )


def detail_column(name: str, election: Election) -> Config:
    """A dimension column electing over the devices' payload."""
    derived = {"json_keys": {"from": "prop__detail", **election}}
    return {"name": name, "derived": derived}


def device_stream_config(stream: Mapping[str, object]) -> Config:
    """A stream over the devices; `stream` says what it projects and selects."""
    return {
        "content": "state-changes",
        "streams": [{"name": "devices", "kind": DEVICE, **stream}],
    }


def _projecting_stream(election: Election, selection: Mapping[str, object]) -> Config:
    """The device stream projecting the payload and the port."""
    return device_stream_config(
        {
            "properties": ["detail", "port"],
            "render": {"detail": {"json_keys": election}},
            **selection,
        }
    )


_ONLINE = {"state": {"power": "online"}}

DEVICE_CONFIGS: dict[str, Callable[[Election], Config]] = {
    "source": lambda election: device_source_config(election, {}),
    "type2": lambda election: device_dimension_config(
        [detail_column("detail", election)]
    ),
    "stream": lambda election: _projecting_stream(election, {}),
    "source-online": lambda election: device_source_config(election, _ONLINE),
    "stream-online": lambda election: _projecting_stream(election, _ONLINE),
}
"""Each output a device's write could show in; the `-online` ones hold a device
only while it is online."""


# ---------------------------------------------------------------------------
# A run and everything it wrote
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Written:
    """What one CLI run wrote."""

    exit_code: int
    printed: str
    """stdout, then stderr; the output directory's path reads `<out>`."""
    files: dict[str, bytes]
    """Every file under the output directory, by relative path."""

    def text(self) -> str:
        """Everything written, as one text: printed lines and every file."""
        files = (content.decode("utf-8") for content in self.files.values())
        return "\n".join([self.printed, *files])

    def rows(self, table: str) -> list[dict[str, str]]:
        """An exported table's rows; a NULL cell reads as the empty text."""
        text = self.files[f"{table}.csv"].decode("utf-8")
        return list(csv.DictReader(io.StringIO(text, newline="")))

    def images(self, stream: str) -> list[dict[str, object]]:
        """Each after-image of a stream, in order."""
        return [event["after"] for event in self.messages(stream)]

    def messages(self, stream: str) -> list[dict[str, Any]]:
        """Each message of a stream, in order."""
        lines = self.files[f"{stream}.jsonl"].decode("utf-8").splitlines()
        return [json.loads(line) for line in lines]


def run_forge(bundle: Path, config: Config, out: Path) -> Written:
    """Export (CSV) or stream (JSONL) `bundle` through the CLI.

    Args:
        bundle: The bundle's directory.
        config: The config an author writes; one with `content` is a stream's.
        out: The output directory; created, its config beside it.

    Returns:
        The run's exit code and everything it wrote.
    """
    out.mkdir(parents=True)
    config_path = out.with_suffix(".yaml")
    config_path.write_text(json.dumps(config), encoding="utf-8")
    inputs = [str(bundle), str(config_path)]
    if "content" in config:
        sink = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
        argv = ["stream", *inputs, *sink]
    else:
        argv = ["export", *inputs, str(out), "--fmt", "csv"]
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        exit_code = main(argv)
    return Written(
        exit_code=exit_code,
        printed=(stdout.getvalue() + stderr.getvalue()).replace(str(out), "<out>"),
        files={
            path.relative_to(out).as_posix(): path.read_bytes()
            for path in sorted(out.rglob("*"))
            if path.is_file()
        },
    )
