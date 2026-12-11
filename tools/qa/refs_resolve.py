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

base/source auto modes declare no `fk:` (they are mechanical prop__ ->
column maps, not FK-aware); for those, and for a dimensional config declaring
no `fk:`, this script reports "no declared FKs" and exits 4, NOTHING DECLARED,
rather than inventing FK semantics for them. That is an absence of coverage,
not evidence of integrity, and the distinct exit lets a harness say so.

This script imports ONLY `duckdb`, `yaml` (pyyaml), and Python stdlib. It
must never import `fabulexa_forge` — it verifies exporter *output*, so
trusting the exporter's own code would make the check circular.

Usage:
    refs_resolve.py <config.yaml> <dataset.duckdb>

Exit codes:
    0  every declared FK resolves
    1  at least one declared FK has orphans (a real data defect)
    3  ungated -- the dataset could not be opened read-only, or one or more
       declared FKs could not be checked at all (target table absent from the
       config, no projected grain key, query error). NOT a data defect.
       Failures outrank ungateable: a run with both exits 1.
    4  nothing declared -- the config declares no `fk:` column, so the gate
       checked nothing. NOT a data defect, and NOT evidence of integrity.
"""

from __future__ import annotations

import argparse
import json
import sys

import duckdb
import yaml

#: Exit code for "could not gate". Distinct from 1 so a harness never reports
#: an unreadable dataset as an invariant violation.
UNGATED_EXIT = 3

#: Exit code for "the config declares nothing this gate checks": a pass with
#: no evidence behind it, kept apart from 0 so a harness never shows it as one.
NOTHING_DECLARED_EXIT = 4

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


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Path to the export config YAML")
    parser.add_argument("dataset", help="Path to the dataset .duckdb file")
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

    failures = [r for r in results if r["fail"]]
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
    if not results:
        summary["note"] = (
            f"{mode} mode declares no `fk:` columns; this gate checked nothing."
            " Absence of coverage, not evidence of integrity."
        )
    print(json.dumps(summary, indent=2, default=str))

    if failures:
        return 1
    if ungated:
        return UNGATED_EXIT
    return NOTHING_DECLARED_EXIT if not results else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
