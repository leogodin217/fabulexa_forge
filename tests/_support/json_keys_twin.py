"""An emit whose JSON payloads stand in every place `json_keys` reaches, its
twin without the left-out keys, and one config per mode that publishes them.

`write_sessions` writes one `session` per payload, from the payloads given:

- `prop__context` (constant VARCHAR) holds the session's payload.
- `prop__detail` (tracked VARCHAR) holds it too; its one history row is the
  creation's.
- `prop__bytes` (constant BIGINT) holds no JSON.
- `engine__queue` q1's `waiters` has one interval per session, never closed:
  `elem__session` names it, `elem__payload` (VARCHAR) holds the payload and
  `elem__wait` is a BIGINT.

`write_twin` writes one declaration of payloads twice, with and without the
keys `KEEP` leaves out. The two bundles differ in nothing else.

`MODE_CONFIGS` holds each mode's config under a given election. `run_forge` runs
a config through the CLI and returns everything it wrote.
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from _support.emit_rows import history_row, membership_row, structural_row
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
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

SESSION = "session"
QUEUE = "engine__queue"
WAITERS = {"kind": QUEUE, "property": "waiters"}

_LOGIN = OriginDecl("arrives:login", "arrives", name="login")

_TAPE_END = 100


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
                    prop_column(
                        "prop__detail",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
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
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": _TAPE_END,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def _constant(name: str, sql_type: str) -> dict[str, object]:
    """One constant, untracked `prop__` column."""
    return prop_column(name, sql_type, history_tracked=False, temporal_class="constant")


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

_MEMBERS: dict[str, tuple[tuple[str, str], ...] | None] = {
    "s1": (("stage", f'"{HIDDEN_MARKER}"'), ("bytes", "856146.9777669674")),
    "s2": (("bytes", "60210.5"), ("stage", '"idle"'), ("host", '{"name":"web-1"}')),
    "s3": (("stage", '"auth_failed"'), ("notes", f'["{HIDDEN_MARKER}"]')),
    "s4": (("host", "null"), ("bytes", "12")),
    "s5": (),
    "s6": None,
}
"""Session -> its payload's (key, value text) members, or None for NULL."""


def write_twin(dest: Path, *, hidden: bool) -> Path:
    """Write one half of the twin into `dest`, which it creates.

    Args:
        dest: The bundle's directory; must not exist.
        hidden: Whether the payloads hold the left-out keys.

    Returns:
        `dest`.
    """
    payloads: dict[str, str | None] = {}
    for session, members in _MEMBERS.items():
        if members is None:
            payloads[session] = None
            continue
        written = [
            f'"{key}":{value}'
            for key, value in members
            if hidden or key not in _HIDDEN_KEYS
        ]
        payloads[session] = "{" + ",".join(written) + "}"
    return write_sessions(dest, payloads)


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
        lines = self.files[f"{stream}.jsonl"].decode("utf-8").splitlines()
        return [json.loads(line)["after"] for line in lines]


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
