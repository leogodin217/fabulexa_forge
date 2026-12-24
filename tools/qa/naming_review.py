#!/usr/bin/env python3
"""Naming review — DATA-ONLY (duckdb + stdlib only).

The names a reader of an export meets are read twice before it is published:
`scan` lists every table, column and message field named with a word of the
engine's own vocabulary, and every description that uses one; `pages` writes the
two pages a fresh reviewer reads, the names alone (types, what joins what, a few
values) and the same names with their descriptions. The reviewer's brief is
`.claude/skills/export-config/names-reviewer.md`, the step that runs both is
§ The names review of that skill.

It reads what was written, for the source, dimensional and stream exports of one
world: each DuckDB file with the manifest beside it (`<stem>-<mode>-manifest.json`)
and the stream's JSONL files. A base export is not read: it is shaped by kind.

A name that was raised and kept stands in `docs/qa/naming/approved.txt`, one a
line: `<world> <mode> <name> # <reason>`. The name is `table`, `table.column` or
`topic.field`; each of the three parts may be a pattern (`* stream *.entity`).
`scan` passes over it and the reviewer's page lists it, so it is not raised
again. A name of this world that no export has is stale. A description has no
approval: an engine word in one is rewritten.

What it cannot see: whether a name without such a word is a good one. That is
the reviewer's half.

This script never imports `fabulexa_forge`.

Usage:
    naming_review.py scan  --world NAME --export MODE=X.duckdb ... [--stream DIR]
    naming_review.py pages --world NAME --export MODE=X.duckdb ... [--stream DIR]
        --out DIR [--note TEXT]

`--note` tells the reviewer what is so on purpose ("the warehouse is the labelled
tier: it names the attackers").

Exit codes:
    0  `scan`: no engine word outside the approved list; `pages`: written
    1  `scan`: an engine word, or a stale approval of a mode given
    2  a usage error
    3  an export, its manifest or the approved list cannot be read
"""

from __future__ import annotations

import argparse
import fnmatch
import itertools
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import duckdb

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

#: Exit code for "could not read the input" (the QA gates' ungated code).
UNREADABLE_EXIT: Final[int] = 3

APPROVED: Final[Path] = (
    Path(__file__).resolve().parents[2] / "docs" / "qa" / "naming" / "approved.txt"
)

#: The words a name is split on `_` and checked for.
NAME_WORDS: Final[frozenset[str]] = frozenset(
    "role roles bound binding bindings journey instance lifecycle lifecycles run runs"
    " kind kinds record records engine firing emit tick subject origin seize seized"
    " holder holders waiter waiters claim claims state states transition elem member"
    " members membership prop ref sim entity actor actors pool pools queue queues"
    " stage presence occurrence grain scd surrogate fork trunk payload join"
    " serves discipline retiring decision pairing".split()
)

#: The words a description is checked for: the engine's, never a domain's.
TEXT_WORDS: Final[re.Pattern[str]] = re.compile(
    r"\b(?:lifecycles?|seizes?|seized|enqueued?|simulation|sim[- ]?time|engine"
    r"|discriminator|the subject|subject's|emits?|sidecar|wait-pool|on_\w+ handler"
    r"|wind-down|decision this record|run count|author-declared)\b",
    re.IGNORECASE,
)

_MODES: Final[dict[str, str]] = {
    "source": "Application database (what the company's own app would store)",
    "dimensional": "Data warehouse (facts and dimensions for analysts)",
    "stream": "Event stream (change messages, one topic per file)",
}
_SAMPLES: Final[int] = 3
_VALUE_WIDTH: Final[int] = 40
_STREAM_LINES: Final[int] = 3000


class UnreadableError(Exception):
    """An export, its manifest or the approved list that cannot be read."""


@dataclass(frozen=True)
class Column:
    """One column or message field: its type (empty for a field), the column it
    joins, its description and a few of its values."""

    name: str
    type: str
    joins: str
    description: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    """One table or topic of one mode."""

    mode: str
    name: str
    description: str
    columns: tuple[Column, ...]


def _cut(value: str) -> str:
    """A value short enough for a table cell."""
    text = " ".join(value.split()).replace("|", "/")
    return text if len(text) <= _VALUE_WIDTH else text[: _VALUE_WIDTH - 1] + "…"


def _joins(references: object) -> str:
    """What a manifest column's `references` joins, as `table.column`, ...."""
    if not isinstance(references, list):
        return ""
    return ", ".join(f"{r['table']}.{r['column']}" for r in references)


def read_export(mode: str, dataset: Path) -> list[Table]:
    """The tables of one DuckDB export, by its manifest.

    Raises:
        UnreadableError: The dataset or its manifest cannot be read.
    """
    manifest = dataset.with_name(f"{dataset.stem}-{mode}-manifest.json")
    tables = []
    try:
        document: dict[str, Any] = json.loads(manifest.read_text(encoding="utf-8"))
        with duckdb.connect(str(dataset), read_only=True) as con:
            for table in document["tables"]:
                columns = []
                for column in table["columns"]:
                    name = column["name"]
                    rows = con.execute(
                        f'SELECT DISTINCT "{name}"::VARCHAR AS v FROM (FROM'
                        f" \"{table['name']}\" LIMIT 4000) WHERE v <> ''"
                        f" ORDER BY v LIMIT {_SAMPLES}"
                    ).fetchall()
                    columns.append(
                        Column(
                            name,
                            column["type"],
                            _joins(column.get("references")),
                            column.get("description") or "",
                            tuple(row[0] for row in rows),
                        )
                    )
                text = table.get("description") or ""
                tables.append(Table(mode, table["name"], text, tuple(columns)))
    except (OSError, ValueError, KeyError, duckdb.Error) as error:
        raise UnreadableError(f"{dataset}: {error}") from error
    return tables


def _fields(message: dict[str, Any]) -> Iterator[tuple[str, object]]:
    """A message's fields, those of a nested object as `object.field`."""
    for key, value in message.items():
        if isinstance(value, dict):
            yield from ((f"{key}.{inner}", v) for inner, v in value.items())
        else:
            yield key, value


def read_stream(directory: Path) -> list[Table]:
    """The topics of a stream written as JSONL files. A field's value is shown as
    the message carries it, in JSON, so that text shows its quotes and a number has
    none.

    Raises:
        UnreadableError: There is no JSONL file, or one cannot be read.
    """
    paths = sorted(directory.glob("*.jsonl"))
    if not paths:
        raise UnreadableError(f"{directory}: no *.jsonl file")
    topics = []
    for path in paths:
        seen: dict[str, tuple[str, ...]] = {}
        try:
            with path.open(encoding="utf-8") as lines:
                for line in itertools.islice(lines, _STREAM_LINES):
                    for field, value in _fields(json.loads(line)):
                        kept = seen.setdefault(field, ())
                        if not kept and value is not None:
                            seen[field] = (json.dumps(value, ensure_ascii=False),)
        except (OSError, ValueError) as error:
            raise UnreadableError(f"{path}: {error}") from error
        columns = tuple(Column(f, "", "", "", values) for f, values in seen.items())
        topics.append(Table("stream", path.stem, "", columns))
    return topics


@dataclass(frozen=True)
class Approval:
    """One approved name: its world, mode and name (each may be a pattern) and
    why it stays."""

    world: str
    mode: str
    name: str
    reason: str

    def covers(self, mode: str, name: str) -> bool:
        """Whether it approves a name of a mode."""
        return fnmatch.fnmatchcase(mode, self.mode) and fnmatch.fnmatchcase(
            name, self.name
        )


def read_approved(text: str, world: str) -> list[Approval]:
    """The approvals that hold for a world.

    Raises:
        UnreadableError: A line is not `<world> <mode> <name> # <reason>`.
    """
    approved = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        name, mark, reason = line.partition(" # ")
        words = name.split()
        if len(words) != 3 or not mark or not reason.strip():
            raise UnreadableError(
                f"approved list, line {number}: not `world mode name # reason`"
            )
        named, mode, pattern = words
        if fnmatch.fnmatchcase(world, named):
            approved.append(Approval(named, mode, pattern, reason.strip()))
    return approved


def _names(table: Table) -> Iterator[tuple[str, str, str]]:
    """Every name of a table: as it is reported, its own last part, and its
    description."""
    yield table.name, table.name, table.description
    for column in table.columns:
        own = column.name.rpartition(".")[2]
        yield f"{table.name}.{own}", own, column.description


def scan(
    tables: Sequence[Table], approved: Sequence[Approval]
) -> tuple[list[str], set[Approval]]:
    """
    Every engine word in a name or a description.

    Args:
        tables: The world's tables and topics.
        approved: The names passed over.

    Returns:
        One line per hit, and the approvals met.
    """
    found: dict[str, None] = {}
    met: set[Approval] = set()
    for table in tables:
        for name, own, description in _names(table):
            words = sorted(NAME_WORDS & set(re.split(r"[_.]+", own.lower())))
            texts = sorted({w.lower() for w in TEXT_WORDS.findall(description)})
            keeping = {a for a in approved if a.covers(table.mode, name)}
            met |= keeping
            if words and not keeping:
                found[f"{table.mode} {name}: name: {', '.join(words)}"] = None
            if texts:
                found[f"{table.mode} {name}: description: {', '.join(texts)}"] = None
    return list(found), met


def names_page(world: str, tables: Sequence[Table], note: str, kept: list[str]) -> str:
    """The page of names: types, joins and values, and no description."""
    lines = [f"# {world}", ""]
    if note:
        lines += [f"So on purpose, not a finding: {note}", ""]
    if kept:
        lines += ["Settled earlier, not to be raised again:", "", *kept, ""]
    mode = ""
    for table in tables:
        if table.mode != mode:
            mode = table.mode
            lines += [f"## {_MODES[mode]}", ""]
        lines += [f"### {table.name}", ""]
        if mode == "stream":
            lines += ["| field | value in the message (JSON: text is in quotes) |"]
            lines += ["|---|---|"]
        else:
            lines += ["| column | type | joins | values |", "|---|---|---|---|"]
        for column in table.columns:
            values = " ; ".join(_cut(v) for v in column.values)
            cells = [column.name, values]
            if mode != "stream":
                cells[1:1] = [column.type, column.joins]
            lines.append(f"| {' | '.join(cells)} |")
        lines.append("")
    return "\n".join(lines)


def described_page(world: str, tables: Sequence[Table]) -> str:
    """The page of the same names with the text a reader of the export gets."""
    lines = [f"# {world}, with descriptions", ""]
    for table in tables:
        if table.mode == "stream":
            continue
        lines += [f"### {table.name} ({table.mode}): {table.description}", ""]
        for column in table.columns:
            lines.append(f"- `{column.name}`: {column.description or '(no text)'}")
        lines.append("")
    return "\n".join(lines)


def _export(text: str) -> tuple[str, Path]:
    """`MODE=PATH` of an `--export`."""
    mode, _, path = text.partition("=")
    if mode not in ("source", "dimensional") or not path:
        raise argparse.ArgumentTypeError(f"{text!r} is not source|dimensional=PATH")
    return mode, Path(path)


def _parser() -> argparse.ArgumentParser:
    """The script's argument parser."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("action", choices=("scan", "pages"))
    parser.add_argument("--world", required=True)
    parser.add_argument("--export", action="append", default=[], type=_export)
    parser.add_argument("--stream", type=Path, metavar="DIR")
    parser.add_argument("--approved", type=Path, default=APPROVED)
    parser.add_argument("--out", type=Path, metavar="DIR")
    parser.add_argument("--note", default="")
    return parser


def main(argv: Sequence[str]) -> int:
    """Scan one world's names, or write its two pages; see the module docstring."""
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.export and args.stream is None:
        parser.error("give an --export or a --stream")
    if (args.action == "pages") != (args.out is not None):
        parser.error("pages takes --out, scan does not")
    try:
        approved = read_approved(args.approved.read_text(encoding="utf-8"), args.world)
        tables = [t for mode, path in args.export for t in read_export(mode, path)]
        tables += read_stream(args.stream) if args.stream else []
    except (OSError, UnreadableError) as error:
        print(f"UNREADABLE {error}", file=sys.stderr)
        return UNREADABLE_EXIT
    if args.action == "pages":
        args.out.mkdir(parents=True, exist_ok=True)
        kept = [f"- {a.mode} `{a.name}`: {a.reason}" for a in approved]
        names = names_page(args.world, tables, args.note, kept)
        (args.out / f"{args.world}-names.md").write_text(names, encoding="utf-8")
        described = described_page(args.world, tables)
        (args.out / f"{args.world}-described.md").write_text(described, "utf-8")
        print(f"{args.world}: {len(tables)} tables and topics, pages in {args.out}")
        return 0
    found, met = scan(tables, approved)
    modes = {t.mode for t in tables}
    stale = [
        f"stale approval: {a.mode} {a.name}"
        for a in approved
        if a not in met and a.world == args.world and a.mode in modes
    ]
    for line in [*found, *stale]:
        print(line)
    print(
        f"{args.world}: {len(tables)} tables and topics, {len(found)} engine words,"
        f" {len(stale)} stale approvals"
    )
    return 1 if found or stale else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
