#!/usr/bin/env python3
"""Referential-integrity checker — DATA-ONLY (duckdb + yaml + stdlib only).

Config-aware: validates only the columns the export config actually declares
as `fk:` (dimensional mode), each against ITS DECLARED TARGET table
(`fk.to`) — never "any dim in the dataset" and never a name heuristic like
"any `<x>_id` column in a `fact_*` table". Author-declared business
identifier columns (`from: prop__driver_id`, `from: presentation_id`, ...)
are not foreign keys and must not be flagged.

Per `docs/architecture/dimensional.md` ("Foreign keys — the labeled-edge
pathfind") and `key-election.md`, an `fk:` resolves to the target dim's
ELECTED identity surface: `record_id` by default, or whichever of
`record_id` / `record_index` / `presentation_id` the config's `keys:` block
elects for the target's source population — overridable per edge by
`fk.target_key`. What the target *names* that column is the author's choice:
it is whichever of the target's columns declares `from: <that surface>`, and
it is frequently not `id` (`dim_patient` calls it `patient_id`). This script
therefore resolves the surface the way the exporter does (target_key wins;
else the `keys:` entry for the target dim's source kind; else
`record_id`) and reads the key column name out of the config rather than
assuming either.

That discipline exists because this script rotted twice along the same axis:
first it hard-coded the key column NAME `id`, then it hard-coded the key
column SOURCE `from: record_id` — and key election moved both out from under
it, turning checkable edges into BinderExceptions or UNGATED reports. Hence
the second rule below — a checker that cannot run says so, and never says
"defect".

A base or source config declares no `fk:`. What such an export claims about
its references is in its companion manifest, as are a dimensional export's
claims, `dim_date` included. With `--manifest`, every `columns[].references`
entry is checked on the dataset's rows: each distinct non-NULL value, in the
rows the entry's `when` selects, has a row in the target column. Columns of one
type are compared by DuckDB's `=`, columns of two types as text, as the README
tells its reader to join them. On a query table, which the manifest marks with
`query`, two numbers, or two of a day and a time without a zone, are compared by
`=` too: `1000.0` finds `1000`. An instant with a zone has the text of the zone
in the manifest's `anchor`, whatever this computer's is. An entry naming a table
or column the dataset lacks fails: the manifest claims what is not there. An
entry that is `partial`, or whose `column` is null, promises no row for every
value: what it names must still exist, but its values are not judged, only the
entry counted. The two checks stay apart: the config one works the key out
without the exporter, the manifest one tests what the exporter says.

When neither input declares an edge (no `fk:`, and no manifest or one without
references), this script exits 4, NOTHING DECLARED. That is an absence of
coverage, not evidence of integrity, and the distinct exit lets a harness say
so.

This script imports ONLY `duckdb`, `yaml` (pyyaml), Python stdlib and its
sibling `qa_sql`. It must never import `fabulexa_forge` — it verifies exporter
*output*, so trusting the exporter's own code would make the check circular.
Reading the manifest is not that: its claims are what is under test.

Usage:
    refs_resolve.py <config.yaml> <dataset.duckdb> [--manifest <manifest.json>]

Exit codes:
    0  every declared edge that can be checked resolves
    1  at least one declared edge has orphans, or a manifest entry names a
       table or column the dataset lacks (a real data defect)
    3  ungated -- the dataset could not be opened read-only; the manifest is
       missing, not JSON, of a format version this gate does not know,
       without the shape this gate reads, or of a time zone DuckDB does not
       know; or
       one or more declared edges could not be checked at all (target table
       absent from the config, no projected grain key, query error). NOT a
       data defect. Failures outrank ungateable: a run with both exits 1.
    4  nothing declared -- neither the config nor the manifest declares an
       edge, so the gate checked nothing. NOT a data defect, and NOT evidence
       of integrity.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from typing import Any

import duckdb
import yaml
from qa_sql import quote_identifier

#: Exit code for "could not gate". Distinct from 1 so a harness never reports
#: an unreadable dataset as an invariant violation.
UNGATED_EXIT = 3

#: Exit code for "the config declares nothing this gate checks": a pass with
#: no evidence behind it, kept apart from 0 so a harness never shows it as one.
NOTHING_DECLARED_EXIT = 4

#: The companion manifest's format version whose `references` this gate reads.
#: Its own copy, never the exporter's: a manifest of any other version is
#: refused, not guessed at.
KNOWN_MANIFEST_VERSION = 7

#: The types two of which a query table's link compares by `=`, as the dataset names
#: them: the numbers, and a day or a time without a zone. The gate's own copy of the
#: exporter's rule; a test holds the two together.
_COMPARABLE_TYPES = (
    re.compile(
        r"U?(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT)|FLOAT|DOUBLE|DECIMAL(\(.*\))?"
    ),
    re.compile(r"DATE|TIMESTAMP(_S|_MS|_NS)?"),
)

#: Orphan values shown per manifest entry.
_ORPHAN_SAMPLE_SIZE = 5

#: The default identity surface a population presents when the config's
#: `keys:` block elects nothing for it.
_DEFAULT_SURFACE = "record_id"


def load_config(path: str) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def dimensional_fk_maps(cfg: dict) -> list[tuple[str, str, dict]]:
    """Return [(table, column, fk_decl)] for every `fk:`-declared column
    in dimensional mode. `fk_decl` is the raw fk mapping (carries `to` and
    the optional per-edge `target_key` override)."""
    out = []
    for tbl in cfg["dimensional"]["tables"]:
        table = tbl["name"]
        for col in tbl["columns"]:
            if "fk" in col:
                out.append((table, col["name"], col["fk"]))
    return out


def elected_surface(cfg: dict, kind: str) -> str:
    """The identity surface the config's `keys` block elects for `kind`.

    The scalar `keys` entry for the kind, else `record_id` (key-election.md's
    inheritance rule; the grammar admits only scalar entries).
    `resolve_target_key` calls it with the target table's `source.kind` when
    the FK carries no `target_key`.

    Args:
        cfg: The parsed export config.
        kind: The destination table's source kind.

    Returns:
        `record_id`, `record_index` or `presentation_id`.
    """
    return (cfg.get("keys") or {}).get(kind, _DEFAULT_SURFACE)


def resolve_target_key(
    fk_decl: dict, tables_by_name: dict[str, dict], cfg: dict
) -> tuple[tuple[str, str] | None, str | None]:
    """Resolve the target's key surface and key column name for one fk edge.

    Returns:
        ((surface, column_name), None) when the edge's surface resolves and
        exactly one target column projects it, or (None, reason) when the FK
        cannot be checked. A reason is never a data defect — it means this
        gate has nothing to say about that edge.
    """
    target = fk_decl["to"]
    if target not in tables_by_name:
        return None, (
            f"target table {target!r} is not declared in this config, so its key"
            " column is unknown"
        )
    surface = fk_decl.get("target_key") or elected_surface(
        cfg, tables_by_name[target]["source"]["kind"]
    )
    keys = [
        col["name"]
        for col in tables_by_name[target]["columns"]
        if col.get("from") == surface
    ]
    if not keys:
        return None, (
            f"target table {target!r} projects no `from: {surface}`"
            " column, so it exposes no key in the edge's elected surface"
        )
    if len(keys) > 1:
        return None, (
            f"target table {target!r} projects `from: {surface}` under"
            f" {len(keys)} names ({', '.join(sorted(keys))}); which one an fk"
            " means is ambiguous"
        )
    return (surface, keys[0]), None


def check_fk(
    con: duckdb.DuckDBPyConnection,
    table: str,
    column: str,
    target: str,
    target_key: str,
    surface: str,
) -> dict:
    result = {
        "table": table,
        "column": column,
        "target": target,
        "target_key": target_key,
        "surface": surface,
    }
    predicate = (
        f'from "{table}" where "{column}" is not null'
        f' and "{column}" not in (select "{target_key}" from "{target}")'
    )
    try:
        orphan_rows = con.execute(
            f'select distinct "{column}" {predicate} limit 5'
        ).fetchall()
        orphan_count = con.execute(f"select count(*) {predicate}").fetchone()[0]
    except duckdb.Error as exc:
        # A query that will not bind or run is a broken checker, not dirty data.
        # Reporting it as a failure is what trains people to ignore the matrix.
        return result | {
            "gated": False,
            "reason": f"query failed: {exc}",
            "fail": False,
        }
    return result | {
        "gated": True,
        "orphan_row_count": orphan_count,
        "orphan_sample": [r[0] for r in orphan_rows],
        "fail": orphan_count > 0,
    }


def load_manifest(path: str) -> tuple[dict | None, str | None]:
    """The companion manifest at `path`, or why the gate cannot read it.

    Returns:
        (manifest, None), or (None, reason) when the file is missing or
        unreadable, is not JSON, or is not of `KNOWN_MANIFEST_VERSION`.
    """
    try:
        with open(path, encoding="utf-8") as f:
            document = json.load(f)
    except OSError as exc:
        return None, f"manifest could not be opened: {exc}"
    except ValueError as exc:  # malformed JSON, or bytes that are not UTF-8
        return None, f"manifest is not JSON: {exc}"
    version = (
        document.get("manifest_format_version") if isinstance(document, dict) else None
    )
    if version != KNOWN_MANIFEST_VERSION:
        return None, (
            f"manifest_format_version is {version!r}; this gate knows"
            f" {KNOWN_MANIFEST_VERSION} only"
        )
    return document, None


def _member(node: object, key: str, *types: type) -> Any:
    """`node[key]`, a value of one of `types`.

    Raises:
        ValueError: `node` is no JSON object, lacks `key`, or holds a value
            of another type there.
    """
    if not isinstance(node, dict) or key not in node:
        raise ValueError(f"no {key!r} where one is expected")
    if not isinstance(node[key], types):
        raise ValueError(f"{key!r} is a {type(node[key]).__name__}")
    return node[key]


def manifest_references(document: dict) -> list[tuple[str, str, dict]]:
    """Every (table, column, `references` entry) the manifest states.

    Raises:
        ValueError: The manifest lacks the shape this gate reads.
    """
    null = type(None)
    out = []
    for table in _member(document, "tables", list):
        table_name = _member(table, "name", str)
        for column in _member(table, "columns", list):
            column_name = _member(column, "name", str)
            for reference in _member(column, "references", list, null) or ():
                _member(reference, "table", str)
                _member(reference, "column", str, null)
                _member(reference, "partial", bool)
                when = _member(reference, "when", dict, null)
                if when is not None:
                    _member(when, "column", str)
                    _member(when, "value", str)
                out.append((table_name, column_name, reference))
    return out


def manifest_zone(document: dict) -> str:
    """The time zone the export was made in: its anchor's, UTC without one.

    Raises:
        ValueError: The manifest lacks the shape this gate reads.
    """
    anchor = _member(document, "anchor", dict, type(None))
    return "UTC" if anchor is None else _member(anchor, "timezone", str)


def dataset_columns(con: duckdb.DuckDBPyConnection) -> dict[tuple[str, str], str]:
    """The type of every (table, column) of the dataset."""
    return {
        (table, column): data_type
        for table, column, data_type in con.execute(
            "select table_name, column_name, data_type from information_schema.columns"
        ).fetchall()
    }


def compares_as_text(source_type: str, target_type: str, of_query: bool) -> bool:
    """Whether an entry between columns of these types is compared as text, not by
    DuckDB's `=`.

    Args:
        source_type: The referencing column's type.
        target_type: The target column's.
        of_query: Whether the referencing table is a query table.
    """
    if source_type == target_type:
        return False
    return not of_query or not any(
        family.fullmatch(source_type) and family.fullmatch(target_type)
        for family in _COMPARABLE_TYPES
    )


def count_orphans(
    con: duckdb.DuckDBPyConnection,
    table: str,
    column: str,
    reference: dict,
    as_text: bool,
) -> tuple[int, int, list[str]]:
    """Compare one manifest entry's values with its target column.

    Args:
        con: The dataset.
        table: The referencing table.
        column: The referencing column.
        reference: The `references` entry; its `column` is not null.
        as_text: Whether both sides are cast to text first (`compares_as_text`).

    Returns:
        (distinct non-NULL values in the rows `when` selects, how many of
        them have no row in the target, the first few of those).
    """
    source = quote_identifier(column)
    cast = "::varchar" if as_text else ""
    selected, parameters = "", []
    if reference["when"] is not None:
        selected = f" and {quote_identifier(reference['when']['column'])}::varchar = ?"
        parameters = [reference["when"]["value"]]
    values, orphans, sample = con.execute(
        f"with source_values as (select distinct {source}{cast} as v"
        f" from {quote_identifier(table)} where {source} is not null{selected}),"
        f" target_keys as (select {quote_identifier(reference['column'])}{cast} as k"
        f" from {quote_identifier(reference['table'])}),"
        " orphans as (select v from source_values anti join target_keys on v = k)"
        " select (select count(*) from source_values), count(*),"
        f" min(v::varchar, {_ORPHAN_SAMPLE_SIZE}) from orphans",
        parameters,
    ).fetchone()
    return values, orphans, sample or []


def check_reference(
    con: duckdb.DuckDBPyConnection,
    present: dict[tuple[str, str], str],
    table: str,
    column: str,
    reference: dict,
    of_query: bool,
) -> dict:
    """The result of one manifest `references` entry.

    `status` is `absent` (the entry names a table or column the dataset
    lacks, whatever else it says), `partial` or `no_key_column` (both counted,
    their values never judged), `checked`, or `ungated` (the query did not
    run).

    Args:
        con: The dataset.
        present: `dataset_columns(con)`.
        table: The referencing table.
        column: The referencing column.
        reference: The `references` entry.
        of_query: Whether the referencing table is a query table.
    """
    result = {
        "table": table,
        "column": column,
        "target": reference["table"],
        "target_key": reference["column"],
        "when": reference["when"],
        "fail": False,
    }
    target, target_key = reference["table"], reference["column"]
    named = [(table, column)]
    if target_key is not None:
        named.append((target, target_key))
    if reference["when"] is not None:
        named.append((table, reference["when"]["column"]))
    absent = [f"{t}.{c}" for t, c in named if (t, c) not in present]
    if target_key is None and target not in {t for t, _ in present}:
        absent.append(target)
    if absent:
        return result | {
            "status": "absent",
            "reason": f"the dataset has no {', '.join(absent)}",
            "fail": True,
        }
    if reference["partial"]:
        return result | {"status": "partial"}
    if target_key is None:
        return result | {"status": "no_key_column"}
    as_text = compares_as_text(
        present[table, column], present[target, target_key], of_query
    )
    try:
        values, orphans, sample = count_orphans(con, table, column, reference, as_text)
    except duckdb.Error as exc:
        return result | {"status": "ungated", "reason": f"query failed: {exc}"}
    return result | {
        "status": "checked",
        "value_count": values,
        "orphan_value_count": orphans,
        "orphan_sample": sample,
        "fail": orphans > 0,
    }


def check_manifest(con: duckdb.DuckDBPyConnection, path: str) -> dict:
    """The report's `manifest` section: every reference entry of the manifest
    at `path` checked on the dataset's rows, or why it could not be read."""
    document, reason = load_manifest(path)
    if document is not None:
        try:
            references = manifest_references(document)
            zone = manifest_zone(document).replace("'", "''")
            con.execute(f"set TimeZone = '{zone}'")
        except ValueError as exc:
            document, reason = None, f"manifest lacks the shape this gate reads: {exc}"
        except duckdb.Error as exc:
            document, reason = None, f"the manifest's time zone cannot be set: {exc}"
    if document is None:
        return {"path": path, "gated": False, "reason": reason, "results": []}
    present = dataset_columns(con)
    query_tables = {t["name"] for t in document["tables"] if "query" in t}
    results = [
        check_reference(con, present, table, column, reference, table in query_tables)
        for table, column, reference in references
    ]
    statuses = Counter(r["status"] for r in results)
    return {
        "path": path,
        "gated": not statuses["ungated"],
        "declared_edges": len(results),
        "edges_checked": statuses["checked"],
        "edges_partial": statuses["partial"],
        "edges_without_key_column": statuses["no_key_column"],
        "edges_absent": statuses["absent"],
        "edges_ungated": statuses["ungated"],
        "results": results,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Path to the export config YAML")
    parser.add_argument("dataset", help="Path to the dataset .duckdb file")
    parser.add_argument(
        "--manifest",
        help="Path to the export's companion manifest; its references are checked too",
    )
    args = parser.parse_args(argv)  # exits 2 on a usage error

    cfg = load_config(args.config)
    mode = cfg["mode"]

    try:
        con = duckdb.connect(args.dataset, read_only=True)
    except duckdb.Error as exc:
        print(
            json.dumps(
                {
                    "dataset": args.dataset,
                    "gated": False,
                    "reason": f"dataset could not be opened read-only: {exc}",
                },
                indent=2,
            )
        )
        return UNGATED_EXIT

    if mode == "dimensional":
        fk_maps = dimensional_fk_maps(cfg)
        tables_by_name = {tbl["name"]: tbl for tbl in cfg["dimensional"]["tables"]}
    elif mode in ("base", "source"):
        fk_maps = []
        tables_by_name = {}
    else:
        raise SystemExit(f"refs_resolve.py: unsupported export mode {mode!r}")

    results = []
    for table, column, fk_decl in fk_maps:
        resolved, reason = resolve_target_key(fk_decl, tables_by_name, cfg)
        if resolved is None:
            results.append(
                {
                    "table": table,
                    "column": column,
                    "target": fk_decl["to"],
                    "gated": False,
                    "reason": reason,
                    "fail": False,
                }
            )
            continue
        surface, target_key = resolved
        results.append(check_fk(con, table, column, fk_decl["to"], target_key, surface))

    manifest = None if args.manifest is None else check_manifest(con, args.manifest)
    edges = [] if manifest is None else manifest["results"]
    failures = [r for r in (*results, *edges) if r["fail"]]
    ungated = [r for r in results if not r["gated"]]

    summary = {
        "config": args.config,
        "dataset": args.dataset,
        "mode": mode,
        "declared_fks": len(results),
        "fks_checked": len(results) - len(ungated),
        "fks_ungated": len(ungated),
        "results": results,
        "pass": not failures,
    }
    manifest_unread = manifest is not None and not manifest["gated"]
    nothing_declared = not results and not edges and not manifest_unread
    if manifest is not None:
        summary["manifest"] = manifest
    if nothing_declared:
        undeclared = "" if manifest is None else " and the manifest no reference"
        summary["note"] = (
            f"this {mode} config declares no `fk:` column{undeclared}; this gate"
            " checked nothing. Absence of coverage, not evidence of integrity."
        )
    print(json.dumps(summary, indent=2, default=str))

    if failures:
        return 1
    if ungated or manifest_unread:
        return UNGATED_EXIT
    return NOTHING_DECLARED_EXIT if nothing_declared else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
