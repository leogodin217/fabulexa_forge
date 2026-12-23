#!/usr/bin/env python3
"""Page numbers check — DATA-ONLY (duckdb, PyYAML and stdlib only).

Every figure in the prose of a published world's pages has a query, and the
query says what the page says. The pages are the world's README.md and
README-*.md and the published text of its configs (`title`, `description` and
`descriptions` values); the queries are `docs/qa/page-numbers/<world>.sql`, one
file per world. `readme_sql.py` checks what a page prints in a `Result:` table;
this checks what its sentences say.

A query file is a list of entries, each naming its place on the page by the
page's own words:

    -- @ README.md, README-overview.md
    -- > There are {} groups and {} people: {the most} live in Leeds.
    -- a note for the next reader
    SELECT (SELECT count(*) FROM base.groups), (SELECT count(*) ...), ...;

`-- @` names the pages, by file name or pattern (`*.yaml`): a named file must
hold the quote, a pattern must hold it on one page at least. `-- > ` opens the
quote, `--   ` (three spaces) carries it on; line breaks and indents of the page
do not count. The query returns one row with one column per pair of braces:

    {}          one figure, date, time or word: the column's value is what the
                page must say there. A number is right when the value rounds to
                it at the precision printed; `four` states 4.
    {some text} the page's words as they stand: the column is true when they
                hold ("about 600", "a third", "the longest").

A quote with no braces has a query of one column, true when the sentence holds.
An entry whose comments hold a line `-- no query: <reason>` has quotes (one per
`-- > `) and no SQL: what they say is no claim about the data, or no export
shows it, and the reason says which. A quote no longer on its page is a finding,
so an entry cannot outlive its sentence. SQL before the first entry (views,
macros) runs once and is shared.

The queries read the world's exports under their configs' names
(`dimensional.dim_patient`, `source.versions`, `base.patients`), the stream
files as `stream."<topic>"` (every field JSON), the bundle's own tables as
`bundle.<table>`, and a corrupted copy's defects as `corrupt.defects`.

What fails: a figure that differs from its query's, a statement that does not
hold, a quote not on its page, a query that errs, and a figure on a page that no
entry covers. A figure is a number, date or time in digits, or a number word
(`two` to `twelve`, `twenty`, `half`, `twice`, `one in five`), outside fences,
printed results, link targets and code spans (a code span that is only a figure
counts). In a quote with braces only the braces are covered.

What it cannot see: a sentence with no figure (`--words` lists those holding a
word such as "never", "every" or "longest" that no entry covers; they fail
nothing); a figure in a config's comments; `one` and ordinals; a digit inside a
name (`CMP-00077`); whether a query asks what its sentence means; whether a `no
query` reason is true.

This script never imports `fabulexa_forge`: it checks exporter *output*.

Usage:
    page_numbers.py --world DIR --queries FILE.sql --pages-only [--words]
    page_numbers.py --world DIR --queries FILE.sql [--export NAME=X.duckdb ...]
        [--stream DIR] [--bundle DIR] [--corrupt DIR] [--words]

`--pages-only` reads no data: it checks that every quote is on its page and
every figure covered.

Exit codes:
    0  the pages say what the queries say
    1  any finding exists
    2  a usage error
    3  a page, a query file or a dataset cannot be read -- NOT a data defect
"""

from __future__ import annotations

import argparse
import bisect
import fnmatch
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

import duckdb
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))

from readme_sql import same_value, unprinted_prose  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

#: Exit code for "could not read the input" (the QA gates' ungated code).
UNREADABLE_EXIT: Final[int] = 3

_UNITS: Final[dict[str, int]] = {
    word: value
    for value, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen"
        " fourteen fifteen sixteen seventeen eighteen nineteen".split()
    )
}
_TENS: Final[dict[str, int]] = {
    word: 10 * value
    for value, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
    )
}

_NUMBER: Final[str] = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_DATE: Final[str] = r"\d{4}-\d{2}(?:-\d{2})?(?:[ T]\d{2}:\d{2}(?::\d{2})?)?"
_TIME: Final[str] = r"\d{1,2}:\d{2}(?::\d{2})?"
_WORD: Final[str] = r"[A-Za-z][\w-]*"
#: What a pair of empty braces matches on a page.
_BLANK: Final[str] = rf"({_DATE}|{_TIME}|{_NUMBER}|{_WORD})"

_FIGURE: Final[re.Pattern[str]] = re.compile(
    rf"(?<![\w#])(?<![A-Za-z_]-)(?<!\d[.,:])(?:{_DATE}|{_TIME}|{_NUMBER})"
)
_NUMBER_WORD: Final[re.Pattern[str]] = re.compile(
    r"\b(?:one in \w+|(?:"
    + "|".join(_TENS)
    + r")(?:-\w+)?|"
    + "|".join(word for word, value in _UNITS.items() if value > 1)
    + r"|hundreds?|thousands?|millions?|dozens?|half|halves|twice|doubled?|doubles"
    r"|thirds|quarters?|an? (?:third|fifth|sixth|seventh|eighth|ninth|tenth))\b",
    re.IGNORECASE,
)
_CLAIM_WORD: Final[re.Pattern[str]] = re.compile(
    r"\b(?:always|never|every|all|none|no|only|most|mostly|least|fewest|each|both"
    r"|nobody|nothing|exactly|\w+(?:est)|same|more|fewer|less|rarely|usually)\b",
    re.IGNORECASE,
)
_CODE_SPAN: Final[re.Pattern[str]] = re.compile(r"`([^`]*)`")
_LINK_TARGET: Final[re.Pattern[str]] = re.compile(r"\]\([^)]*\)|https?://\S+")
_LIST_ITEM: Final[re.Pattern[str]] = re.compile(r"^(?:[-*+]|\d+\.)\s+")
_BRACES: Final[re.Pattern[str]] = re.compile(r"\{([^{}]*)\}")

_PAGES_LINE: Final[str] = "-- @ "
_QUOTE_LINE: Final[str] = "-- > "
_QUOTE_MORE: Final[str] = "--   "
_NO_QUERY: Final[str] = "-- no query: "


class UnreadableError(Exception):
    """A page, a query file or a dataset that cannot be read."""


@dataclass(frozen=True)
class Passage:
    """One run of a page's prose: a paragraph, a list item, a heading, a table row
    or a config's text, its whitespace collapsed. `starts` holds, per source line,
    the offset in `text` it begins at and its 1-based number."""

    page: str
    text: str
    starts: tuple[tuple[int, int], ...]

    def line_at(self, offset: int) -> int:
        """The source line the character at `offset` stands on."""
        index = bisect.bisect_right(self.starts, (offset, sys.maxsize))
        return self.starts[index - 1][1]


@dataclass(frozen=True)
class Entry:
    """One entry of a query file: its line, the pages it names, its quotes (one,
    unless it has no query), its SQL, and the reason it has none."""

    line: int
    pages: tuple[str, ...]
    quotes: tuple[str, ...]
    sql: str
    no_query: str | None


@dataclass(frozen=True)
class Finding:
    """One failure: the file and line to open, and a one-line cause."""

    file: str
    line: int
    cause: str


@dataclass(frozen=True)
class _Hit:
    """One place a quote stands: its passage, the span of the quote and of each
    pair of braces, in the passage's text."""

    passage: Passage
    whole: tuple[int, int]
    braces: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Report:
    """One world's check: its findings and what was counted. `words` are the
    places of claim words no entry covers."""

    findings: tuple[Finding, ...]
    figures: int
    queried: int
    declared: int
    entries: int
    words: tuple[Finding, ...]


def _passage(page: str, lines: Sequence[tuple[int, str]]) -> Passage:
    """One passage of the given source lines (1-based number, text)."""
    text = ""
    starts = []
    for number, line in lines:
        words = " ".join(line.split())
        if not words:
            continue
        if text:
            text += " "
        starts.append((len(text), number))
        text += words
    return Passage(page, text, tuple(starts))


def markdown_passages(page: str, markdown: str) -> list[Passage]:
    """A page's prose as passages: blank lines, list items, headings and table
    rows part them; quote marks and list marks are dropped."""
    groups: list[list[tuple[int, str]]] = [[]]
    previous = 0
    for number, line in unprinted_prose(markdown):
        text = line.strip().lstrip(">").strip()
        item = _LIST_ITEM.match(text)
        alone = text.startswith(("#", "|"))
        if not text or item or alone or number != previous + 1:
            groups.append([])
        previous = number
        if text:
            groups[-1].append((number, text[item.end() :] if item else text))
        if alone:
            groups.append([])
    return [_passage(page, group) for group in groups if group]


def _published_nodes(node: yaml.Node) -> Iterator[yaml.ScalarNode]:
    """The scalar nodes of a config's published text, in document order."""
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _published_nodes(item)
    if not isinstance(node, yaml.MappingNode):
        return
    for key, value in node.value:
        if key.value in ("title", "description") and isinstance(value, yaml.ScalarNode):
            yield value
        elif key.value == "descriptions" and isinstance(value, yaml.MappingNode):
            yield from (v for _, v in value.value if isinstance(v, yaml.ScalarNode))
        else:
            yield from _published_nodes(value)


def config_passages(page: str, text: str) -> list[Passage]:
    """A config's published text as passages, one per value. A passage spanning
    source lines is placed line by line where the YAML folds it."""
    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is None:
        return []
    source = text.splitlines()
    passages = []
    for node in _published_nodes(root):
        first, last = node.start_mark.line, node.end_mark.line
        words = " ".join(node.value.split())
        starts = [(0, first + 1)]
        for number in range(first + 1, min(last + 1, len(source))):
            line = " ".join(source[number].split())
            at = words.find(line, starts[-1][0]) if line else -1
            if at > 0:
                starts.append((at, number + 1))
        passages.append(Passage(page, words, tuple(starts)))
    return passages


def world_passages(world: Path) -> list[Passage]:
    """Every passage of a world's pages: its README files, then its configs.

    Raises:
        UnreadableError: A page cannot be read or parsed.
    """
    passages: list[Passage] = []
    try:
        for path in sorted(world.glob("README*.md")):
            passages += markdown_passages(path.name, path.read_text(encoding="utf-8"))
        for path in sorted(world.glob("*.yaml")):
            passages += config_passages(path.name, path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise UnreadableError(f"{world}: {error}") from error
    if not passages:
        raise UnreadableError(f"{world}: no README or config text")
    return passages


def _entry(line: int, block: Sequence[str]) -> Entry:
    """One entry of the lines from its `-- @` line on.

    Raises:
        UnreadableError: It has no quote, a query beside `no query`, neither, or
            several quotes for one query, or several statements.
    """
    pages = tuple(name.strip() for name in block[0][len(_PAGES_LINE) :].split(","))
    quotes: list[str] = []
    no_query = None
    body = 1
    while body < len(block) and block[body].startswith("--"):
        text = block[body]
        if text.startswith(_QUOTE_LINE):
            quotes.append(text[len(_QUOTE_LINE) :])
        elif text.startswith(_QUOTE_MORE) and quotes:
            quotes[-1] += " " + text[len(_QUOTE_MORE) :]
        elif text.startswith(_NO_QUERY):
            no_query = text[len(_NO_QUERY) :].strip()
        body += 1
    sql = "\n".join(block[body:]).strip().rstrip(";")
    if not quotes:
        raise UnreadableError(f"line {line}: an entry with no quote")
    if (no_query is None) == (not sql):
        raise UnreadableError(f"line {line}: an entry has a query or `no query`")
    if sql and len(quotes) > 1:
        raise UnreadableError(f"line {line}: one query, {len(quotes)} quotes")
    try:
        statements = len(duckdb.extract_statements(sql))
    except duckdb.Error:
        statements = 1  # not SQL at all: running it says so
    if sql and statements != 1:
        raise UnreadableError(
            f"line {line}: {statements} statements in one entry (a mistyped header?)"
        )
    return Entry(line, pages, tuple(" ".join(q.split()) for q in quotes), sql, no_query)


def parse_queries(text: str) -> tuple[str, list[Entry]]:
    """A query file's shared SQL and its entries.

    Raises:
        UnreadableError: An entry is malformed; the message names its line.
    """
    lines = text.splitlines()
    opens = [i for i, line in enumerate(lines) if line.startswith(_PAGES_LINE)]
    ends = [*opens, len(lines)][1:]
    shared = "\n".join(lines[: opens[0]] if opens else lines)
    return shared, [
        _entry(start + 1, [line.rstrip() for line in lines[start:end]])
        for start, end in zip(opens, ends, strict=True)
    ]


def _quote_pattern(quote: str) -> re.Pattern[str]:
    """The pattern a quote matches: its text as it stands, one group per pair of
    braces. An empty pair ends where its figure or word ends, unless the quote
    goes on with a letter or digit (`{}M`)."""
    pattern = ""
    end = 0
    for braces in _BRACES.finditer(quote):
        pattern += re.escape(quote[end : braces.start()])
        end = braces.end()
        if braces.group(1):
            pattern += f"({re.escape(braces.group(1))})"
        else:
            pattern += _BLANK
            if not quote[end : end + 1].isalnum():
                pattern += r"(?![\w]|[.,:]\d)"
    return re.compile(pattern + re.escape(quote[end:]))


def _hits(quote: str, passages: Iterable[Passage]) -> list[_Hit]:
    """Every place the quote stands."""
    pattern = _quote_pattern(quote)
    return [
        _Hit(p, m.span(), tuple(m.span(g) for g in range(1, pattern.groups + 1)))
        for p in passages
        for m in pattern.finditer(p.text)
    ]


def _masked(text: str) -> str:
    """The text with link targets and code spans blanked out, offsets kept; a code
    span that is only a figure stays."""

    def blank(match: re.Match[str]) -> str:
        return " " * len(match.group())

    def code(match: re.Match[str]) -> str:
        inner = match.group(1)
        return f" {inner} " if _FIGURE.fullmatch(inner) else blank(match)

    return _CODE_SPAN.sub(code, _LINK_TARGET.sub(blank, text))


def _spans(pattern: re.Pattern[str], text: str) -> list[tuple[int, int]]:
    """The spans of a pattern's matches."""
    return [match.span() for match in pattern.finditer(text)]


def figures(passage: Passage) -> list[tuple[int, int]]:
    """The spans of a passage's figures, in digits or words."""
    text = _masked(passage.text)
    digits = _spans(_FIGURE, text)
    words = [
        (start, end)
        for start, end in _spans(_NUMBER_WORD, text)
        if not any(start < e and s < end for s, e in digits)
    ]
    return sorted(digits + words)


def _states(said: str, value: object) -> bool:
    """Whether the page's words at a pair of empty braces state a query's value."""
    word = said.lower()
    tens, _, unit = word.partition("-")
    if word in _UNITS:
        said = str(_UNITS[word])
    elif tens in _TENS and (not unit or unit in _UNITS):
        said = str(_TENS[tens] + _UNITS.get(unit, 0))
    return same_value(said, value)


def _compare(
    entry: Entry, hits: Sequence[_Hit], row: Sequence[object]
) -> list[Finding]:
    """What a query's one row says against the places its quote stands."""
    quote = entry.quotes[0]
    braces = _BRACES.findall(quote)
    found = []
    for hit in hits:
        text = hit.passage.text
        page = hit.passage.page
        spans = hit.braces or (hit.whole,)
        for words, (start, end), value in zip(
            braces or [quote], spans, row, strict=True
        ):
            said = text[start:end]
            line = hit.passage.line_at(start)
            if words and value is not True:
                found.append(Finding(page, line, f'does not hold: "{said}"'))
            elif not words and not _states(said, value):
                cause = f'the page says {said}, the query says {value}: "{quote}"'
                found.append(Finding(page, line, cause))
    return found


def _run(
    entry: Entry, con: duckdb.DuckDBPyConnection, file: str, hits: Sequence[_Hit]
) -> list[Finding]:
    """One entry's query run and compared."""
    try:
        rows = con.execute(entry.sql).fetchall()
    except duckdb.Error as error:
        cause = " ".join(str(error).split())
        return [Finding(file, entry.line, f"error: {cause}")]
    wanted = len(_BRACES.findall(entry.quotes[0])) or 1
    if len(rows) != 1 or len(rows[0]) != wanted:
        width = len(rows[0]) if rows else 0
        cause = f"wants 1 row of {wanted} columns, got {len(rows)} of {width}"
        return [Finding(file, entry.line, cause)]
    return _compare(entry, hits, rows[0])


def _place(
    entry: Entry, quote: str, passages: Sequence[Passage]
) -> tuple[list[_Hit], list[str]]:
    """Where a quote stands on the entry's pages, and the pages that lack it."""
    hits: list[_Hit] = []
    lacking = []
    for name in entry.pages:
        here = _hits(quote, (p for p in passages if fnmatch.fnmatch(p.page, name)))
        hits += here
        if not here:
            lacking.append(name)
    return hits, lacking


def _covered(span: tuple[int, int], spans: Iterable[tuple[int, int]]) -> bool:
    """Whether a span lies inside one of the others."""
    return any(start <= span[0] and span[1] <= end for start, end in spans)


def check_world(
    passages: Sequence[Passage],
    queries: str,
    file: str,
    con: duckdb.DuckDBPyConnection | None,
) -> Report:
    """
    Check one world's pages against its query file.

    Args:
        passages: The world's pages.
        queries: The query file's text.
        file: Its name, for the findings.
        con: The connection its datasets are attached to; None checks the quotes
            and the coverage and runs nothing.

    Returns:
        The findings, in file and line order, and the counts.

    Raises:
        UnreadableError: The query file is malformed or its shared SQL errs.
    """
    try:
        shared, entries = parse_queries(queries)
        if con is not None and shared.strip():
            con.execute(shared)
    except UnreadableError as error:
        raise UnreadableError(f"{file}: {error}") from error
    except duckdb.Error as error:
        raise UnreadableError(f"{file}: shared SQL: {error}") from error
    findings: list[Finding] = []
    queried: dict[int, list[tuple[int, int]]] = {}
    declared: dict[int, list[tuple[int, int]]] = {}
    for entry in entries:
        for quote in entry.quotes:
            hits, lacking = _place(entry, quote, passages)
            findings += [
                Finding(file, entry.line, f'not on {page}: "{quote}"')
                for page in lacking
            ]
            for hit in hits:
                spans = queried if entry.no_query is None else declared
                braced = hit.braces if entry.no_query is None else ()
                spans.setdefault(id(hit.passage), []).extend(braced or [hit.whole])
            if con is not None and entry.no_query is None and hits:
                findings += _run(entry, con, file, hits)
    counts = [0, 0, 0]
    words = []
    for passage in passages:
        by_query = queried.get(id(passage), [])
        by_reason = declared.get(id(passage), [])
        for span in figures(passage):
            counts[0] += 1
            if _covered(span, by_query):
                counts[1] += 1
            elif _covered(span, by_reason):
                counts[2] += 1
            else:
                said = passage.text[max(0, span[0] - 40) : span[1] + 40]
                figure = passage.text[slice(*span)]
                cause = f'no query for {figure}: "...{said}..."'
                line = passage.line_at(span[0])
                findings.append(Finding(passage.page, line, cause))
        for span in _spans(_CLAIM_WORD, _masked(passage.text)):
            if not _covered(span, [*by_query, *by_reason]):
                said = passage.text[max(0, span[0] - 60) : span[1] + 60]
                words.append(Finding(passage.page, passage.line_at(span[0]), said))
    findings.sort(key=lambda f: (f.file, f.line))
    total, with_query, without = counts
    return Report(
        tuple(findings), total, with_query, without, len(entries), tuple(words)
    )


def _quoted(path: Path) -> str:
    """A path as a SQL string literal."""
    return "'" + str(path).replace("'", "''") + "'"


def open_datasets(
    exports: Sequence[tuple[str, Path]],
    stream: Path | None,
    bundle: Path | None,
    corrupt: Path | None,
) -> duckdb.DuckDBPyConnection:
    """
    An in-memory connection in UTC with the world's datasets attached read-only.

    Args:
        exports: (name, DuckDB file) of each export.
        stream: A directory of one JSONL file per topic.
        bundle: The bundle's directory.
        corrupt: A corrupted copy's directory.

    Returns:
        The connection; the caller closes it.

    Raises:
        UnreadableError: A dataset is missing or cannot be opened.
    """
    con = duckdb.connect()
    attached = [*exports, *([("bundle", bundle / "run.duckdb")] if bundle else [])]
    try:
        con.execute("SET TimeZone = 'UTC'")
        for name, path in attached:
            con.execute(f'ATTACH {_quoted(path)} AS "{name}" (READ_ONLY)')
        if stream is not None:
            topics = sorted(stream.glob("*.jsonl"))
            if not topics:
                raise UnreadableError(f"{stream}: no *.jsonl file")
            con.execute("ATTACH ':memory:' AS stream")
            for topic in topics:
                con.execute(
                    f'CREATE VIEW stream."{topic.stem}" AS SELECT * FROM'
                    f" read_json({_quoted(topic)}, format = 'newline_delimited',"
                    " maximum_depth = 1)"
                )
        if corrupt is not None:
            con.execute("ATTACH ':memory:' AS corrupt")
            con.execute(
                "CREATE VIEW corrupt.defects AS SELECT unnest(defects, recursive :="
                f" false) AS defect FROM read_json({_quoted(corrupt / 'defects.json')},"
                " maximum_object_size = 1000000000, columns = {defects: 'JSON[]'})"
            )
    except (duckdb.Error, UnreadableError) as error:
        con.close()
        raise UnreadableError(str(error)) from error
    return con


def _named_path(text: str) -> tuple[str, Path]:
    """`NAME=PATH` of an `--export`."""
    name, _, path = text.partition("=")
    if not name or not path:
        raise argparse.ArgumentTypeError(f"{text!r} is not NAME=PATH")
    return name, Path(path)


def _parser() -> argparse.ArgumentParser:
    """The script's argument parser."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--world", required=True, type=Path, metavar="DIR")
    parser.add_argument("--queries", required=True, type=Path, metavar="FILE.sql")
    parser.add_argument("--pages-only", action="store_true")
    parser.add_argument("--export", action="append", default=[], type=_named_path)
    parser.add_argument("--stream", type=Path, metavar="DIR")
    parser.add_argument("--bundle", type=Path, metavar="DIR")
    parser.add_argument("--corrupt", type=Path, metavar="DIR")
    parser.add_argument("--words", action="store_true")
    return parser


def main(argv: Sequence[str]) -> int:
    """Check one world's pages; see the module docstring for the exit codes."""
    parser = _parser()
    args = parser.parse_args(argv)
    given = [args.export, args.stream, args.bundle, args.corrupt]
    if args.pages_only == any(given):
        parser.error("give either --pages-only or the datasets")
    try:
        passages = world_passages(args.world)
        queries = args.queries.read_text(encoding="utf-8")
        con = (
            None
            if args.pages_only
            else open_datasets(args.export, args.stream, args.bundle, args.corrupt)
        )
        report = check_world(passages, queries, args.queries.name, con)
    except (OSError, UnicodeDecodeError, UnreadableError) as error:
        print(f"UNREADABLE {error}", file=sys.stderr)
        return UNREADABLE_EXIT
    for finding in report.findings:
        print(f"{finding.file}:{finding.line}: {finding.cause}")
    if args.words:
        for place in report.words:
            print(f'word, no query: {place.file}:{place.line}: "...{place.cause}..."')
    print(
        f"{args.world.name}: {report.figures} figures ({report.queried} with a query,"
        f" {report.declared} declared to have none), {report.entries} entries"
        f"{', not run' if args.pages_only else ''}, {len(report.words)} claim words"
        f" with no query, {len(report.findings)} findings"
    )
    return 1 if report.findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
