#!/usr/bin/env python3
"""The cost of a round of playback asks, read through forge's own playback API.

Runs one round of asks against one emit and one config, and prints one JSON line
per ask on stdout, then one summary line. A `window` or `state` round asks one
table per ask through `open_shaped_playback`; a `pull` round pulls a stream
config's whole tape once through `open_stream_playback`. It names no world's
tables: they come from `--tables`, or are every table the shape declares.

Each window/state round runs at the shares of `--at` of the trunk's `slice_at`
(end). A share's edge is the first cadence boundary after `share * end`, capped
at `end + 1`, and 0 for share 0. A window ask reads `[edge - cadence, edge)`
(floored at 0); a state ask reads the state at `edge - 1` (floored at 0).

An ask line: `ask`, `at` (the share), `table`, `rows`, `seconds`, and either
`refused` (the first line of the refusal's message) or, under `--hash`, `sha`.
A refusal (`PlaybackRefused`, or the head's `PlaybackError` for an ask it does not
take, a table it does not declare included) is a line, never the end of the round.
A pull line: `ask` `pull`, `rows` (events), `seconds`, and `refused` when refused.
`sha` is the first 16 hex digits of the SHA-256 of each answered table's name,
delivery class, Arrow schema and every row in order.

The summary line (`summary` true): `asks`, `refused` (how many), `open_seconds`
(emit, config and head), `wall_seconds` (from opening to the last ask),
`cpu_seconds` (user + system, the whole process), `peak_rss_gib` (the process's
peak resident set) and `thp` (the selected transparent-huge-page mode, or null
where the kernel publishes none).

Repo-side only, run through this repo's venv (it imports forge's playback API).

Usage:
    asks_cost.py EMIT CONFIG --ask {window,state} --at S[,S...] --cadence N{ns,s,m,h,d}
        [--tables T[,T...]] [--hash]
    asks_cost.py EMIT CONFIG --ask pull

Exit codes:
    0  every ask answered
    1  at least one ask refused (every line and the summary still printed)
    2  a usage error
    3  the emit, the config or the head cannot be opened (the message on stderr)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import resource
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

from fabulexa_forge.derivations.guard import branch_slice_at, require_single_branch
from fabulexa_forge.errors import ExporterError
from fabulexa_forge.playback import (
    PlaybackError,
    PlaybackRefused,
    load_export_config,
    load_stream_config,
    open_emit,
    open_shaped_playback,
    open_stream_playback,
    resolve_effective_anchor,
)
from fabulexa_forge.reader.errors import ReaderError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.playback import (
        Emit,
        Notice,
        ShapedPlayback,
        ShapedTable,
        StreamPlayback,
    )

#: Exit code for "an ask was refused".
REFUSED_EXIT = 1

#: Exit code for "the emit, config or head cannot be opened" (the QA tools' code).
UNREADABLE_EXIT = 3

#: The kernel's transparent-huge-page setting, its selected mode bracketed.
THP_ENABLED = Path("/sys/kernel/mm/transparent_hugepage/enabled")

#: Nanoseconds per cadence unit.
_UNIT_NS = {"ns": 1, "s": 10**9, "m": 60 * 10**9, "h": 3600 * 10**9, "d": 86400 * 10**9}

_CADENCE = re.compile(r"([1-9][0-9]*)(ns|s|m|h|d)")

#: How many hex digits of an answer's SHA-256 a line carries.
_SHA_DIGITS = 16


def parse_cadence(text: str) -> int:
    """`<positive integer><unit>` (unit ns, s, m, h or d) in nanoseconds.

    Raises:
        argparse.ArgumentTypeError: The text is not of that form.
    """
    match = _CADENCE.fullmatch(text)
    if match is None:
        raise argparse.ArgumentTypeError(
            f"cadence {text!r} is not <positive integer><ns|s|m|h|d>"
        )
    return int(match[1]) * _UNIT_NS[match[2]]


def parse_shares(text: str) -> tuple[float, ...]:
    """A comma-separated list of shares of the tape, each in [0, 1].

    Raises:
        argparse.ArgumentTypeError: A share is not a number in [0, 1].
    """
    try:
        shares = tuple(float(part) for part in text.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"--at {text!r}: {exc}") from exc
    if any(not 0.0 <= share <= 1.0 for share in shares):
        raise argparse.ArgumentTypeError(f"--at {text!r}: a share outside [0, 1]")
    return shares


def parse_names(text: str) -> list[str]:
    """A comma-separated list of table names."""
    return text.split(",")


def ask_edge(end: int, share: float, cadence: int) -> int:
    """The edge of an ask at `share` of a tape ending at `end`: the first cadence
    boundary after `share * end`, capped at `end + 1`; 0 for share 0."""
    if share == 0.0:
        return 0
    edge = int(end * share)
    return min(end + 1, edge - edge % cadence + cadence)


def answer_digest(answer: Sequence[ShapedTable]) -> str:
    """The first 16 hex digits of the SHA-256 over each table's name, delivery
    class, Arrow schema and every row in order."""
    digest = hashlib.sha256()
    for table in answer:
        digest.update(f"{table.name}|{table.delivery}|{table.table.schema}|".encode())
        digest.update(repr(table.table.to_pylist()).encode())
    return digest.hexdigest()[:_SHA_DIGITS]


def refusal_text(exc: BaseException) -> str:
    """The first line of a refusal's message."""
    return str(exc).split("\n", 1)[0]


def thp_setting(path: Path) -> str | None:
    """The bracketed (selected) mode of a transparent-huge-page setting file, or
    None when the file does not exist."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    match = re.search(r"\[([a-z]+)\]", text)
    return None if match is None else match[1]


def shaped_ask(
    head: ShapedPlayback,
    ask: str,
    edge: int,
    cadence: int,
    table: str,
    with_hash: bool,
) -> dict[str, object]:
    """One table's ask at `edge` (window `[edge - cadence, edge)` or state at
    `edge - 1`, both floored at 0), as its line without `at`."""
    began = time.perf_counter()
    line: dict[str, object] = {"ask": ask, "table": table}
    try:
        if ask == "window":
            answer = head.window(max(0, edge - cadence), edge, tables=(table,))
        else:
            answer = head.state(max(0, edge - 1), tables=(table,))
    except (PlaybackRefused, PlaybackError) as exc:
        line.update(rows=0, seconds=_since(began), refused=refusal_text(exc))
        return line
    line.update(rows=sum(t.table.num_rows for t in answer), seconds=_since(began))
    if with_hash:
        line["sha"] = answer_digest(answer)
    return line


def stream_pull(head: StreamPlayback) -> dict[str, object]:
    """The stream head's whole-tape pull, as its line."""
    began = time.perf_counter()
    rows = 0
    try:
        for _event in head.events(None, None):
            rows += 1
    except (PlaybackRefused, PlaybackError) as exc:
        return {
            "ask": "pull",
            "rows": rows,
            "seconds": _since(began),
            "refused": refusal_text(exc),
        }
    return {"ask": "pull", "rows": rows, "seconds": _since(began)}


def shaped_round(
    emit: Emit,
    head: ShapedPlayback,
    ask: str,
    shares: Sequence[float],
    cadence: int,
    tables: Sequence[str] | None,
    with_hash: bool,
) -> list[dict[str, object]]:
    """Every ask of a window/state round, one table per ask (`tables`, or every
    table the head declares), share by share, each line printed as it answers."""
    end = branch_slice_at(emit.sidecar, require_single_branch(emit.sidecar))
    names = tables or [decl.name for decl in head.tables()]
    lines = []
    for share in shares:
        edge = ask_edge(end, share, cadence)
        for name in names:
            line = {"at": share} | shaped_ask(head, ask, edge, cadence, name, with_hash)
            _print(line)
            lines.append(line)
    return lines


def resource_summary(
    lines: Sequence[dict[str, object]], open_seconds: float, wall_seconds: float
) -> dict[str, object]:
    """The round's summary line."""
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return {
        "summary": True,
        "asks": len(lines),
        "refused": sum("refused" in line for line in lines),
        "open_seconds": round(open_seconds, 3),
        "wall_seconds": round(wall_seconds, 3),
        "cpu_seconds": round(usage.ru_utime + usage.ru_stime, 3),
        "peak_rss_gib": round(usage.ru_maxrss / 1024**2, 3),
        "thp": thp_setting(THP_ENABLED),
    }


def _since(began: float) -> float:
    """Seconds since `began` (a perf_counter reading), to the millisecond."""
    return round(time.perf_counter() - began, 3)


def _print(line: dict[str, object]) -> None:
    """One JSON line on stdout, flushed (a long round reports as it goes)."""
    print(json.dumps(line), flush=True)


def _discard(_notice: Notice) -> None:
    """The notice sink: a cost round reads no notices."""


def _parser() -> argparse.ArgumentParser:
    """The command line (module docstring)."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("emit", type=Path, help="The emit directory")
    parser.add_argument("config", type=Path, help="An export or stream config")
    parser.add_argument("--ask", required=True, choices=("window", "state", "pull"))
    parser.add_argument("--at", type=parse_shares, help="Shares of the tape, e.g. 0.5")
    parser.add_argument("--cadence", type=parse_cadence, help="e.g. 4h, 24h, 25ns")
    parser.add_argument(
        "--tables",
        type=parse_names,
        help="Comma-separated table names (default: every declared table)",
    )
    parser.add_argument("--hash", action="store_true", help="A digest per answer")
    return parser


def _parse(argv: Sequence[str]) -> argparse.Namespace:
    """The parsed command line; a `pull` takes no window/state option, and a
    window/state round needs `--at` and `--cadence` (exit 2 otherwise)."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.ask == "pull":
        given = [
            flag
            for flag, present in (
                ("--at", args.at is not None),
                ("--cadence", args.cadence is not None),
                ("--tables", args.tables is not None),
                ("--hash", args.hash),
            )
            if present
        ]
        if given:
            parser.error(f"--ask pull takes none of {', '.join(given)}")
    elif args.at is None or args.cadence is None:
        parser.error(f"--ask {args.ask} needs --at and --cadence")
    return args


def main(argv: Sequence[str]) -> int:
    """`asks_cost.py EMIT CONFIG --ask ...` (module docstring). Exit 0 every ask
    answered, 1 one refused, 2 usage, 3 the emit, config or head unopenable."""
    args = _parse(argv)
    began = time.perf_counter()
    try:
        with open_emit(args.emit) as emit:
            anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
            if args.ask == "pull":
                stream = open_stream_playback(
                    emit, load_stream_config(args.config), anchor, _discard
                )
                opened = time.perf_counter()
                lines = [stream_pull(stream)]
                _print(lines[0])
            else:
                shaped = open_shaped_playback(
                    emit, load_export_config(args.config), anchor, _discard
                )
                opened = time.perf_counter()
                lines = shaped_round(
                    emit,
                    shaped,
                    args.ask,
                    args.at,
                    args.cadence,
                    args.tables,
                    args.hash,
                )
    except (ReaderError, ExporterError, PlaybackError) as exc:
        print(f"cannot open: {exc}", file=sys.stderr)
        return UNREADABLE_EXIT
    _print(resource_summary(lines, opened - began, time.perf_counter() - began))
    return REFUSED_EXIT if any("refused" in line for line in lines) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
