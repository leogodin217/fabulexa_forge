#!/usr/bin/env python3
"""SCD-2 window sanity checker — DATA-ONLY (duckdb + yaml + stdlib only).

Config-aware: checks exactly the tables the export config declares
`scd: type2` (`dimensional.tables`), whatever their key and window columns are
named. A table's window columns are the ones it declares `derived:
{scd_window: valid_from}` / `{scd_window: valid_to}` (bare or object form);
its entity key is its declared `key` less the valid_from column. Per entity
key, ordered by (valid_from, valid_to NULLS LAST):

  (a) inverted windows: valid_from >= valid_to            -> FAIL
      (valid_from > valid_to under an `as: date` election, which collapses
      same-day versions to valid_from = valid_to; dimensional.md § SCD-2)
  (b) a closed version's valid_to after the next valid_from -> FAIL
  (c) exactly one open/current version per entity key      -> FAIL
  (d) gaps between consecutive versions                    -> WARNING

The "open version" convention (NULL valid_to vs. a max-sentinel value) is
detected from the data itself, not assumed.

A config declaring no Type-2 table (base, source, a star with none) exits 4,
NOTHING DECLARED: the gate checked nothing, an absence of coverage, not
evidence of sanity, so a harness can say so instead of printing PASS. A declared
Type-2 table the gate cannot check (absent from the dataset, a declared key or
window column absent, no valid_to column declared) is UNGATED, never PASS.

This script imports ONLY `duckdb`, `yaml` (pyyaml), Python stdlib and its
stdlib-only sibling `qa_sql`. It must never import `fabulexa_forge` — it
verifies exporter *output*, so trusting the exporter's own code would make the
check circular.

Usage:
    scd2_windows.py <config.yaml> <dataset.duckdb>

Exit codes:
    0  every declared Type-2 table was checked and is sane
    1  at least one window violation in a checked table (a real data defect);
       outranks 3
    3  ungated -- the config could not be read, the dataset could not be
       opened read-only, or a declared Type-2 table could not be checked.
       NOT a data defect.
    4  nothing declared -- the config declares no Type-2 table, so the gate
       checked nothing. NOT a data defect, and NOT evidence of sanity.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from typing import TypeVar

import duckdb
import yaml
from qa_sql import quote_identifier

_T = TypeVar("_T")

#: Exit code for "could not gate". Distinct from 1 so a harness never reports
#: an unreadable dataset as an invariant violation.
UNGATED_EXIT = 3

#: Exit code for "the config declares nothing this gate checks": a pass with
#: no evidence behind it, kept apart from 0 so a harness never shows it as one.
NOTHING_DECLARED_EXIT = 4

#: Rows kept per violation sample.
_SAMPLE_LIMIT = 5


@dataclass(frozen=True)
class Type2Table:
    """One `scd: type2` table the export config declares, as the gate checks it.

    Attributes:
        name: The output table name (`dimensional.tables[].name`).
        entity_key: The declared `key` columns less the valid_from window column,
            in declared order: the columns a version history is partitioned by.
        valid_from: The output column declared `derived: {scd_window: valid_from}`
            (bare or object form `{bound: valid_from, as: ...}`).
        valid_to: The output column declared `scd_window: valid_to`, or None when
            the table declares none.
        date_grain: True when either window column elects `as: date` (same-day
            versions collapse to valid_from = valid_to, dimensional.md § SCD-2).
    """

    name: str
    entity_key: tuple[str, ...]
    valid_from: str
    valid_to: str | None
    date_grain: bool


def _field(mapping: object, key: str, kind: type[_T], where: str) -> _T:
    """`mapping[key]`, checked to be a `kind`.

    Raises:
        ValueError: `mapping` is not a mapping, lacks `key`, or its value is not
            a `kind` (main: exit 3), naming `where` and `key`.
    """
    if not isinstance(mapping, dict) or key not in mapping:
        raise ValueError(f"{where}: missing `{key}`")
    value = mapping[key]
    if not isinstance(value, kind):
        raise ValueError(f"{where}: `{key}` must be a {kind.__name__}")
    return value


def _window_bound(column: dict, where: str) -> tuple[str, bool] | None:
    """(bound, elects `as: date`) of a `derived: {scd_window: ...}` column, or
    None for any other column (a `date_ref: {scd_window: ...}` calendar key
    included).

    Raises:
        ValueError: The object form lacks a string `bound`, or the bare form is
            not a string.
    """
    derived = column.get("derived")
    if not isinstance(derived, dict) or "scd_window" not in derived:
        return None
    window = derived["scd_window"]
    if isinstance(window, dict):
        bound = _field(window, "bound", str, f"{where} `scd_window`")
        return bound, window.get("as") == "date"
    if not isinstance(window, str):
        raise ValueError(f"{where}: `scd_window` must be a str or a mapping")
    return window, False


def _type2_table(decl: dict) -> Type2Table:
    """The gate's view of one `scd: type2` table declaration.

    Raises:
        ValueError: The declaration lacks a string `name`, a list of mapping
            `columns` each with a string `name`, or a list of string `key`, or
            declares no valid_from window column.
    """
    name = _field(decl, "name", str, "scd: type2 table")
    where = f"scd: type2 table '{name}'"
    windows: dict[str, str] = {}
    date_grain = False
    for column in _field(decl, "columns", list, where):
        column_name = _field(column, "name", str, f"{where} column")
        bound = _window_bound(column, f"{where} column '{column_name}'")
        if bound is None:
            continue
        windows[bound[0]] = column_name
        date_grain = date_grain or bound[1]
    if "valid_from" not in windows:
        raise ValueError(
            f"{where} declares no `derived: {{scd_window: valid_from}}` column"
        )
    valid_from = windows["valid_from"]
    key = _field(decl, "key", list, where)
    if not all(isinstance(k, str) for k in key):
        raise ValueError(f"{where}: every `key` entry must be a str")
    return Type2Table(
        name=name,
        entity_key=tuple(k for k in key if k != valid_from),
        valid_from=valid_from,
        valid_to=windows.get("valid_to"),
        date_grain=date_grain,
    )


def load_type2_tables(config_path: str) -> list[Type2Table]:
    """Every `scd: type2` table the export config declares, in declaration order.

    Reads `dimensional.tables` from the YAML; a config without that block (base,
    source) declares none. A `date_ref: {scd_window: ...}` column is a calendar key,
    not a window column, and is ignored.

    Args:
        config_path: The export config the dataset was exported from.

    Returns:
        The declared Type-2 tables; empty when the config declares none.

    Raises:
        OSError / yaml.YAMLError: The config cannot be read or parsed (main turns
            either into exit 3).
        ValueError: `dimensional.tables` is not a list of mappings, or a declared
            Type-2 table is malformed (a missing or wrong-typed `name`, `columns`,
            column `name`, `key` or window `bound`) or has no valid_from window
            column (main: exit 3).
    """
    with open(config_path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    dimensional = cfg.get("dimensional") if isinstance(cfg, dict) else None
    if dimensional is None:
        return []
    declared: list[Type2Table] = []
    for decl in _field(dimensional, "tables", list, "dimensional"):
        if not isinstance(decl, dict):
            raise ValueError("dimensional.tables: every entry must be a mapping")
        if decl.get("scd") == "type2":
            declared.append(_type2_table(decl))
    return declared


def unchecked_reason(con: duckdb.DuckDBPyConnection, table: Type2Table) -> str | None:
    """Why a declared Type-2 table cannot be checked, or None when it can.

    Args:
        con: A read-only connection to the dataset.
        table: The declared table.

    Returns:
        The reason (no valid_to declared, no entity key column besides
        valid_from, table absent, declared columns absent), or None.
    """
    if table.valid_to is None:
        return "no `derived: {scd_window: valid_to}` column is declared"
    if not table.entity_key:
        return "the declared key has no column besides valid_from"
    present = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
    if table.name not in present:
        return "the table is absent from the dataset"
    columns = {
        row[0]
        for row in con.execute(f"DESCRIBE {quote_identifier(table.name)}").fetchall()
    }
    wanted = [*table.entity_key, table.valid_from, table.valid_to]
    missing = [c for c in wanted if c not in columns]
    if missing:
        return f"declared column(s) absent from the dataset: {missing}"
    return None


def _count_and_sample(
    con: duckdb.DuckDBPyConnection,
    query: str,
    entity_key: tuple[str, ...],
    labels: list[str],
) -> dict[str, object]:
    """Run `query` (the entity key columns, then one column per label) and
    return its row count and the first rows, each naming its entity key
    values."""
    width = len(entity_key)
    count_row = con.execute(f"SELECT count(*) FROM ({query})").fetchone()
    rows = con.execute(f"{query} LIMIT {_SAMPLE_LIMIT}").fetchall()
    return {
        "count": count_row[0] if count_row is not None else 0,
        "sample": [
            {
                "key": dict(zip(entity_key, row[:width])),
                **{label: str(v) for label, v in zip(labels, row[width:])},
            }
            for row in rows
        ],
    }


def check_table(con: duckdb.DuckDBPyConnection, table: Type2Table) -> dict[str, object]:
    """Window sanity of one declared Type-2 table, per entity key, ordered by
    (valid_from, valid_to NULLS LAST).

    (a) inverted windows: valid_from >= valid_to, or > under date_grain  -> fail
    (b) overlaps: a closed version's valid_to after the next valid_from   -> fail
    (c) exactly one open version per entity key (NULL valid_to, or the
        sentinel detected from the data as today)                          -> fail
    (d) gaps                                                               -> warning

    Args:
        con: A read-only connection to the dataset.
        table: The declared table (`unchecked_reason` is None for it).

    Returns:
        The per-table result: inverted_intervals, overlaps, gaps,
        open_row_violations and fail, plus `entity_key`, `valid_from`,
        `valid_to`, `date_grain`; every sample's `key` maps each entity key
        column to its value.
    """
    assert table.valid_to is not None
    name = quote_identifier(table.name)
    vf, vt = quote_identifier(table.valid_from), quote_identifier(table.valid_to)
    key_cols = ", ".join(quote_identifier(c) for c in table.entity_key)
    width = len(table.entity_key)

    null_row = con.execute(f"SELECT count(*) FROM {name} WHERE {vt} IS NULL").fetchone()
    null_convention = null_row is not None and null_row[0] > 0
    if null_convention:
        is_open, sentinel = f"{vt} IS NULL", None
    else:
        is_open = f"{vt} = (SELECT max({vt}) FROM {name})"
        sentinel_row = con.execute(f"SELECT max({vt}) FROM {name}").fetchone()
        sentinel = None if sentinel_row is None else sentinel_row[0]

    inverted_op = ">" if table.date_grain else ">="
    inverted = _count_and_sample(
        con,
        f"SELECT {key_cols}, {vf}, {vt} FROM {name}"
        f" WHERE {vt} IS NOT NULL AND {vf} {inverted_op} {vt}",
        table.entity_key,
        ["valid_from", "valid_to"],
    )

    ordered = (
        f"(SELECT {key_cols}, {vf} AS vf, {vt} AS vt,"
        f" lead({vf}) OVER (PARTITION BY {key_cols}"
        f" ORDER BY {vf}, {vt} NULLS LAST) AS next_vf,"
        f" {is_open} AS is_open FROM {name})"
    )
    successor = f"FROM {ordered} WHERE next_vf IS NOT NULL AND NOT is_open"
    window_labels = ["valid_from", "valid_to", "next_valid_from"]
    overlaps = _count_and_sample(
        con,
        f"SELECT {key_cols}, vf, vt, next_vf {successor} AND next_vf < vt",
        table.entity_key,
        window_labels,
    )
    gaps = _count_and_sample(
        con,
        f"SELECT {key_cols}, vf, vt, next_vf {successor} AND next_vf != vt",
        table.entity_key,
        window_labels,
    )

    open_per_key = (
        f"SELECT {key_cols}, sum(CASE WHEN {is_open} THEN 1 ELSE 0 END) AS n_open"
        f" FROM {name} GROUP BY {key_cols}"
    )
    open_counts = con.execute(
        f"SELECT count(*) FILTER (WHERE n_open = 0),"
        f" count(*) FILTER (WHERE n_open > 1) FROM ({open_per_key})"
    ).fetchone()
    zero_open, multi_open = open_counts if open_counts is not None else (0, 0)
    open_sample = con.execute(
        f"SELECT * FROM ({open_per_key}) WHERE n_open != 1 LIMIT {_SAMPLE_LIMIT}"
    ).fetchall()

    return {
        "table": table.name,
        "entity_key": list(table.entity_key),
        "valid_from": table.valid_from,
        "valid_to": table.valid_to,
        "date_grain": table.date_grain,
        "open_convention": "null" if null_convention else "sentinel",
        "open_sentinel": None if sentinel is None else str(sentinel),
        "inverted_intervals": inverted,
        "overlaps": overlaps,
        "gaps": gaps,
        "open_row_violations": {
            "zero_open_keys": zero_open,
            "multi_open_keys": multi_open,
            "sample": [
                {"key": dict(zip(table.entity_key, row[:width])), "n_open": row[width]}
                for row in open_sample
            ],
        },
        "fail": bool(inverted["count"] or overlaps["count"] or zero_open or multi_open),
    }


def _ungated(args: argparse.Namespace, reason: str) -> int:
    """Print the ungated report and return UNGATED_EXIT."""
    print(
        json.dumps(
            {
                "dataset": args.dataset,
                "config": args.config,
                "gated": False,
                "reason": reason,
            },
            indent=2,
        )
    )
    return UNGATED_EXIT


def main(argv: list[str]) -> int:
    """`scd2_windows.py <config.yaml> <dataset.duckdb>`.

    Prints JSON: dataset, config, `scd2_tables_declared`, `scd2_tables_checked`,
    `unchecked` (table -> reason), results, pass.

    Returns:
        0: every declared Type-2 table was checked and is sane.
        1: a window violation in a checked table (outranks 3).
        3: ungated: the dataset cannot be opened read-only, the config cannot be
           read, or a declared table cannot be checked: absent from the dataset, a
           declared key or window column absent, or no valid_to column declared.
        4: nothing declared: the config declares no Type-2 table
           (`scd2_tables_declared: []`), so nothing was checked.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Path to the export config YAML")
    parser.add_argument("dataset", help="Path to the dataset .duckdb file")
    args = parser.parse_args(argv)  # exits 2 on a usage error

    try:
        declared = load_type2_tables(args.config)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        return _ungated(args, f"config could not be read: {exc}")

    try:
        con = duckdb.connect(args.dataset, read_only=True)
    except duckdb.Error as exc:
        return _ungated(args, f"dataset could not be opened read-only: {exc}")

    unchecked: dict[str, str] = {}
    results: list[dict[str, object]] = []
    with con:
        for table in declared:
            reason = unchecked_reason(con, table)
            if reason is None:
                results.append(check_table(con, table))
            else:
                unchecked[table.name] = reason

    failed = any(r["fail"] for r in results)
    summary = {
        "dataset": args.dataset,
        "config": args.config,
        "scd2_tables_declared": [t.name for t in declared],
        "scd2_tables_checked": [r["table"] for r in results],
        "unchecked": unchecked,
        "results": results,
        "pass": not failed and not unchecked,
    }
    print(json.dumps(summary, indent=2, default=str))
    if failed:
        return 1
    if unchecked:
        return UNGATED_EXIT
    return NOTHING_DECLARED_EXIT if not declared else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
