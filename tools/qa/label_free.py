#!/usr/bin/env python3
"""Label check — DATA-ONLY (duckdb + yaml + stdlib only).

Fails when an exported dataset or a JSONL stream carries a value that names
the answer: a token of the author's label vocabulary. An unlabeled tier (a
source database and live feed students hunt in) promises that no row names
the attack; this check is the evidence behind that promise. It proves what
was *written*, not what was configured — a label can leak through a kept
column (a JSON context carrying a lifecycle state) that no config line names.

The vocabulary is a YAML file beside the example's configs
(`docs/examples/<example>/labels.yaml` by convention), every token mapped to
the reason it labels the answer:

    tokens:
      approach_scan: "the intrusion walk's lifecycle name"
      probing: "a state only the intrusion walks declare"

The export's companion README and manifest are prose, and prose leaks
differently: a handout says "four external hosts walk an approach FSM" with no
identifier in it. `--readme` / `--manifest` check them against a second map,
`prose_tokens:` (phrase -> reason), required when either flag is given:

    prose_tokens:
      approach: "the intrusion walk's name, and its generated hosts' gloss"

Prose matching is a case-insensitive substring: a phrase is what leaks in
prose, so choose phrases the tier's own handout never uses (`intrusion` is
the hunt's legitimate subject; `approach` is the answer). Data tokens are not
matched in prose (`inside`, `moving` are English words), nor prose tokens in
data. The README is one text; the manifest's strings are every JSON key and
string value. Only `tokens:` and `prose_tokens:` are read; another top-level
key (the `unlabeled:` list of configs the merge-gate matrix label-checks) is
ignored.

Matching is exact or JSON-quoted, never a bare substring, so a token inside a
longer name (`state__session_developer`, a hostname) is not a hit. One rule
covers both targets: a string hits a token when it equals the token or contains
it as a JSON string (`"<token>"`, a key or a value of JSON text it carries), at
any quoting depth: JSON text that is itself a string of JSON text carries the
token as `\\"<token>\\"`, and so on inward.

- dataset: the strings are the VARCHAR and JSON cells;
- stream: the strings are each JSONL event's string leaves; an object key of
  the event itself hits only when it equals a token.

This script imports ONLY `duckdb`, `yaml` (pyyaml), Python stdlib and its
stdlib-only sibling `qa_sql`. It must never import `fabulexa_forge` — it
verifies exporter *output*, so trusting the exporter's own code would make the
check circular.

Usage:
    label_free.py --labels <labels.yaml> (--dataset <x.duckdb> | --stream-dir <dir>)
                  [--readme <readme.md>] [--manifest <manifest.json>]

Exit codes:
    0  no cell, event, README or manifest string carries a token
    1  at least one hit (a label leaked)
    3  ungated -- the labels file is malformed (or declares no `prose_tokens`
       for a `--readme` / `--manifest` check), the dataset could not be opened
       read-only, the stream directory holds no `*.jsonl` file, or a README or
       manifest could not be read (a manifest that is not JSON).
       NOT a data defect.
"""

from __future__ import annotations

import argparse
import functools
import itertools
import json
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import yaml
from qa_sql import quote_identifier

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

#: Exit code for "could not gate". Distinct from 1 so a harness never reports
#: an unreadable target as a leaked label.
UNGATED_EXIT = 3

#: The cell types a label can be written in.
_TEXT_TYPES = ("VARCHAR", "JSON")


@functools.cache
def json_quoted(token: str, depth: int) -> str:
    """`token` as a JSON string inside `depth` levels of JSON text: `"<token>"`
    at 1, `\\"<token>\\"` at 2, where that text is itself a JSON string."""
    if depth == 1:
        return json.dumps(token)
    return json.dumps(json_quoted(token, depth - 1))[1:-1]


def quoted_forms(token: str, longest: int) -> Iterator[str]:
    """Every form of `json_quoted` that fits a text of `longest` characters,
    by depth. The one spelling of the quoted half of the match rule, shared by
    the dataset scan's SQL and `string_hits`. A form more than doubles its
    backslashes per depth, so there are few."""
    for depth in itertools.count(1):
        form = json_quoted(token, depth)
        if len(form) > longest:
            return
        yield form


def string_hits(value: str, tokens: Mapping[str, str]) -> Iterator[str]:
    """Every token `value` equals or contains JSON-quoted, at any depth."""
    for token in tokens:
        if value == token or any(
            form in value for form in quoted_forms(token, len(value))
        ):
            yield token


def load_labels(path: str, key: str = "tokens") -> dict[str, str]:
    """One forbidden vocabulary of the labels file: token -> the reason it
    labels the answer.

    The file is `{tokens: {<token>: <reason>, ...}}`, plus
    `prose_tokens: {<phrase>: <reason>, ...}` for a README / manifest check;
    every reason non-empty.

    Args:
        path: The labels file.
        key: The vocabulary to read, `tokens` or `prose_tokens`.

    Raises:
        ValueError: Missing `key`, an empty map, or an empty reason (main: exit 3).
    """
    with open(path) as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or key not in doc:
        raise ValueError(f"{path}: top level must be a mapping with a '{key}' key")
    tokens = doc[key]
    if not isinstance(tokens, dict) or not tokens:
        raise ValueError(f"{path}: '{key}' must be a non-empty map of token -> reason")
    out: dict[str, str] = {}
    for token, reason in tokens.items():
        if not isinstance(token, str) or not token:
            raise ValueError(f"{path}: token {token!r} must be a non-empty string")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"{path}: token {token!r} needs a non-empty reason")
        out[token] = reason
    return out


def text_columns(con: duckdb.DuckDBPyConnection) -> list[tuple[str, str]]:
    """Every (table, column) of the dataset whose type is VARCHAR or JSON, in
    table then column order."""
    rows = con.execute(
        "SELECT table_name, column_name FROM duckdb_columns()"
        " WHERE schema_name = 'main' AND NOT internal"
        " AND data_type IN (SELECT unnest(?::VARCHAR[]))"
        " ORDER BY table_name, column_index",
        [list(_TEXT_TYPES)],
    ).fetchall()
    return [(str(table), str(column)) for table, column in rows]


def column_hits(
    con: duckdb.DuckDBPyConnection, table: str, column: str, tokens: Mapping[str, str]
) -> dict[str, int]:
    """token -> the count of `table`.`column` cells equal to the token or
    containing it JSON-quoted at any depth; only tokens with a nonzero count."""
    cells = (
        f"(SELECT CAST({quote_identifier(column)} AS VARCHAR) AS cell"
        f" FROM {quote_identifier(table)} WHERE {quote_identifier(column)} IS NOT NULL)"
    )
    [(longest,)] = con.execute(f"SELECT max(length(cell)) FROM {cells}").fetchall()
    if longest is None:
        return {}
    names = sorted(tokens)
    forms = [list(quoted_forms(name, longest)) for name in names]
    counts = ", ".join(
        "count(*) FILTER (WHERE cell = ?"
        + " OR contains(cell, ?)" * len(token_forms)
        + ")"
        for token_forms in forms
    )
    parameters = [
        text
        for name, token_forms in zip(names, forms, strict=True)
        for text in (name, *token_forms)
    ]
    [row] = con.execute(f"SELECT {counts} FROM {cells}", parameters).fetchall()
    return {name: int(n) for name, n in zip(names, row, strict=True) if n}


def scan_dataset(
    con: duckdb.DuckDBPyConnection, tokens: Mapping[str, str]
) -> list[dict[str, object]]:
    """Every (table, column, token, count) where a VARCHAR or JSON cell equals a
    token, or contains it as a JSON string (`"<token>"`, a key or a value) at any
    quoting depth.

    Exact and JSON-quoted matching only, never bare substrings, so a token inside a
    longer name (`state__session_developer`, a hostname) is not a hit.

    Returns:
        One entry per (table, column, token) with a nonzero count; empty when clean.
    """
    return [
        {"table": table, "column": column, "token": token, "count": count}
        for table, column in text_columns(con)
        for token, count in column_hits(con, table, column, tokens).items()
    ]


def json_hits(value: object, tokens: Mapping[str, str]) -> Iterator[str]:
    """Every token hit in a parsed JSON value: an object key equal to a token,
    or a string leaf that `string_hits` matches."""
    if isinstance(value, str):
        yield from string_hits(value, tokens)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in tokens:
                yield key
            yield from json_hits(item, tokens)
    elif isinstance(value, list):
        for item in value:
            yield from json_hits(item, tokens)


def file_hits(path: Path, tokens: Mapping[str, str]) -> Counter[str]:
    """token -> how many object keys equal it plus how many string leaves equal
    it or contain it JSON-quoted at any depth, across the JSONL file's events.

    Raises:
        ValueError: A non-blank line is not JSON.
    """
    counts: Counter[str] = Counter()
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                counts.update(json_hits(json.loads(line), tokens))
    return counts


def scan_stream(stream_dir: str, tokens: Mapping[str, str]) -> list[dict[str, object]]:
    """Every (file, token, count) where a JSONL event's object key equals a
    token, or its string leaf equals a token or contains it as a JSON string
    (`"<token>"`, JSON text carried in a string property) at any quoting depth,
    over every `*.jsonl` file under stream_dir.

    Exact and JSON-quoted matching only, never bare substrings, so a token inside a
    longer name (`state__session_developer`, a hostname) is not a hit.

    Raises:
        ValueError: stream_dir holds no `*.jsonl` file (main: exit 3).
    """
    root = Path(stream_dir)
    files = sorted(root.rglob("*.jsonl"))
    if not files:
        raise ValueError(f"{stream_dir}: no *.jsonl file to check")
    return [
        {"file": str(path.relative_to(root)), "token": token, "count": count}
        for path in files
        for token, count in sorted(file_hits(path, tokens).items())
    ]


def prose_count(text: str, phrases: Mapping[str, str]) -> Counter[str]:
    """phrase -> its case-insensitive occurrences in `text`; nonzero only."""
    folded = text.casefold()
    return Counter(
        {phrase: n for phrase in phrases if (n := folded.count(phrase.casefold()))}
    )


def json_strings(value: object) -> Iterator[str]:
    """Every object key and string leaf of a parsed JSON value."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from json_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from json_strings(item)


def scan_companions(
    readme: str | None, manifest: str | None, phrases: Mapping[str, str]
) -> list[dict[str, object]]:
    """Every (file, phrase, count) where the README text or a manifest string
    (key or value) holds a prose phrase, case-insensitive; README first.

    Raises:
        OSError: A file could not be read.
        ValueError: The manifest is not JSON.
    """
    counts: list[tuple[str, Counter[str]]] = []
    if readme is not None:
        counts.append((readme, prose_count(Path(readme).read_text("utf-8"), phrases)))
    if manifest is not None:
        document = json.loads(Path(manifest).read_text("utf-8"))
        total: Counter[str] = Counter()
        for string in json_strings(document):
            total.update(prose_count(string, phrases))
        counts.append((manifest, total))
    return [
        {"file": path, "token": phrase, "count": count}
        for path, file_counts in counts
        for phrase, count in sorted(file_counts.items())
    ]


def ungated(target: str, reason: str) -> int:
    """Print the ungated report for `target` and return the ungated exit code."""
    print(json.dumps({"target": target, "gated": False, "reason": reason}, indent=2))
    return UNGATED_EXIT


def scan_target(
    args: argparse.Namespace, tokens: Mapping[str, str]
) -> list[dict[str, object]]:
    """The hits of the dataset or the stream directory `args` names.

    Raises:
        duckdb.Error: The dataset could not be opened read-only or read.
        ValueError: The stream directory holds no `*.jsonl` file, or a line
            of one is not JSON.
    """
    if args.dataset is None:
        return scan_stream(args.stream_dir, tokens)
    with duckdb.connect(args.dataset, read_only=True) as con:
        return scan_dataset(con, tokens)


def main(argv: list[str]) -> int:
    """`label_free.py --labels <labels.yaml> (--dataset <x.duckdb> | --stream-dir <dir>)
    [--readme <readme.md>] [--manifest <manifest.json>]`.

    Prints JSON: target, tokens checked (and prose tokens checked, with a
    README or manifest), hits, pass.

    Returns:
        0 no hit; 1 at least one hit (a label leaked); 3 ungated (labels file
        malformed or without `prose_tokens` for a prose check, dataset
        unreadable, no stream files, README or manifest unreadable).
    """  # noqa: E501
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", required=True, help="The label vocabulary YAML")
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--dataset", help="An exported .duckdb dataset")
    target_group.add_argument("--stream-dir", help="A directory of JSONL streams")
    parser.add_argument("--readme", help="The export's companion README")
    parser.add_argument("--manifest", help="The export's companion manifest")
    args = parser.parse_args(argv)  # exits 2 on a usage error
    target = args.dataset if args.dataset is not None else args.stream_dir
    prose = args.readme is not None or args.manifest is not None

    try:
        tokens = load_labels(args.labels)
        phrases = load_labels(args.labels, "prose_tokens") if prose else {}
    except (OSError, yaml.YAMLError, ValueError) as exc:
        return ungated(target, f"labels file is malformed: {exc}")

    try:
        hits = scan_target(args, tokens)
        hits += scan_companions(args.readme, args.manifest, phrases)
    except (duckdb.Error, OSError, ValueError) as exc:
        return ungated(target, f"target could not be read: {exc}")

    summary: dict[str, object] = {
        "target": target,
        "labels": args.labels,
        "tokens_checked": sorted(tokens),
        "hits": hits,
        "pass": not hits,
    }
    if prose:
        summary["prose_tokens_checked"] = sorted(phrases)
    print(json.dumps(summary, indent=2))
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
