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

Only `tokens:` is read; another top-level key (the `unlabeled:` list of configs
the merge-gate matrix label-checks) is ignored.

Matching is exact or JSON-quoted, never a bare substring, so a token inside a
longer name (`state__session_developer`, a hostname) is not a hit. One rule
covers both targets: a string hits a token when it equals the token or contains
it as a JSON string (`"<token>"`, a key or a value of JSON text it carries).

- dataset: the strings are the VARCHAR and JSON cells;
- stream: the strings are each JSONL event's string leaves; an object key of
  the event itself hits only when it equals a token.

This script imports ONLY `duckdb`, `yaml` (pyyaml), and Python stdlib. It
must never import `fabulexa_forge` — it verifies exporter *output*, so
trusting the exporter's own code would make the check circular.

Usage:
    label_free.py --labels <labels.yaml> (--dataset <x.duckdb> | --stream-dir <dir>)

Exit codes:
    0  no cell or event carries a token
    1  at least one hit (a label leaked)
    3  ungated -- the labels file is malformed, the dataset could not be
       opened read-only, or the stream directory holds no `*.jsonl` file.
       NOT a data defect.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import yaml

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

#: Exit code for "could not gate". Distinct from 1 so a harness never reports
#: an unreadable target as a leaked label.
UNGATED_EXIT = 3

#: The cell types a label can be written in.
_TEXT_TYPES = ("VARCHAR", "JSON")


def json_quoted(token: str) -> str:
    """`token` as a JSON string, `"<token>"` — the form a string containing
    JSON text carries it in. The one spelling of the quoted half of the
    match rule, shared by the dataset scan's SQL and `string_hits`."""
    return json.dumps(token)


def string_hits(value: str, tokens: Mapping[str, str]) -> Iterator[str]:
    """Every token `value` equals or contains JSON-quoted."""
    for token in tokens:
        if value == token or json_quoted(token) in value:
            yield token


def load_labels(path: str) -> dict[str, str]:
    """The forbidden label vocabulary: token -> the reason it labels the answer.

    The file is `{tokens: {<token>: <reason>, ...}}`; every reason non-empty.

    Raises:
        ValueError: Missing `tokens`, an empty map, or an empty reason (main: exit 3).
    """
    with open(path) as f:
        doc = yaml.safe_load(f)
    if not isinstance(doc, dict) or "tokens" not in doc:
        raise ValueError(f"{path}: top level must be a mapping with a 'tokens' key")
    tokens = doc["tokens"]
    if not isinstance(tokens, dict) or not tokens:
        raise ValueError(f"{path}: 'tokens' must be a non-empty map of token -> reason")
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


def _quote(identifier: str) -> str:
    """A DuckDB-quoted identifier."""
    return '"' + identifier.replace('"', '""') + '"'


def column_hits(
    con: duckdb.DuckDBPyConnection, table: str, column: str, tokens: Mapping[str, str]
) -> dict[str, int]:
    """token -> the count of `table`.`column` cells equal to the token or
    containing it JSON-quoted; only tokens with a nonzero count."""
    names = sorted(tokens)
    rows = con.execute(
        "WITH vocab AS ("
        " SELECT unnest(?::VARCHAR[]) AS token, unnest(?::VARCHAR[]) AS quoted),"
        f" cells AS (SELECT CAST({_quote(column)} AS VARCHAR) AS cell"
        f" FROM {_quote(table)} WHERE {_quote(column)} IS NOT NULL)"
        " SELECT token, count(*) FROM cells, vocab"
        " WHERE cell = token OR contains(cell, quoted)"
        " GROUP BY token ORDER BY token",
        [names, [json_quoted(name) for name in names]],
    ).fetchall()
    return {str(token): int(count) for token, count in rows}


def scan_dataset(
    con: duckdb.DuckDBPyConnection, tokens: Mapping[str, str]
) -> list[dict[str, object]]:
    """Every (table, column, token, count) where a VARCHAR or JSON cell equals a
    token, or contains it as a JSON string (`"<token>"`, a key or a value).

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
    it or contain it JSON-quoted, across the JSONL file's events.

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
    (`"<token>"`, JSON text carried in a string property), over every `*.jsonl`
    file under stream_dir.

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


def main() -> int:
    """`label_free.py --labels <labels.yaml> (--dataset <x.duckdb> | --stream-dir <dir>)`.

    Prints JSON: target, tokens checked, hits, pass.

    Returns:
        0 no hit; 1 at least one hit (a label leaked); 3 ungated (labels file
        malformed, dataset unreadable, no stream files).
    """  # noqa: E501
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", required=True, help="The label vocabulary YAML")
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--dataset", help="An exported .duckdb dataset")
    target_group.add_argument("--stream-dir", help="A directory of JSONL streams")
    args = parser.parse_args()
    target = args.dataset if args.dataset is not None else args.stream_dir

    try:
        tokens = load_labels(args.labels)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        return ungated(target, f"labels file is malformed: {exc}")

    try:
        hits = scan_target(args, tokens)
    except (duckdb.Error, OSError, ValueError) as exc:
        return ungated(target, f"target could not be read: {exc}")

    summary = {
        "target": target,
        "labels": args.labels,
        "tokens_checked": sorted(tokens),
        "hits": hits,
        "pass": not hits,
    }
    print(json.dumps(summary, indent=2))
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
