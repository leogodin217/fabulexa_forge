#!/usr/bin/env python3
"""No-fabrication ("faithful reshaping") checker — DATA-ONLY.

Imports ONLY `duckdb`, `yaml` (pyyaml), and Python stdlib. It must never
import `fabulexa_forge` — it verifies exporter *output* against the raw
base-layer bundle, so trusting the exporter's own code would make the check
circular.

Parses the export config (YAML) to map each output table -> its grain source
table, and each output column -> its source column:

  - dimensional mode: `{name: X, from: prop__Y}` / `{name: id, from: record_id}`
    (any literal `from:` value is a column name on that table's GRAIN surface).
    The grain decides which bundle table that is -- `records__<kind>` for a
    records grain, `membership__<kind>__<property>` for a membership grain,
    `history` for the history grains (see `grain_source`). Columns with
    `derived:` or `fk:` are skipped -- not direct traces; so is the virtual
    `lead_sim_time`, which exists in no bundle table.
  - dimensional `journey` grain: the relation is derived per lifecycle L
    from the tracked `state__<L>` / `run__<L>` properties (the contract's
    lifecycle columns), so each journey column has its own domain:
    `lifecycle` -> every listed L whose `state__<L>` the kind's `history`
    holds; `state` / `run` -> the listed lifecycles' `prop__state__<L>` /
    `prop__run__<L>` records cells unioned with their `history.value`s;
    `sim_time` -> those properties' `history.sim_time`s; any other `from:`
    (`record_id`, `fork_path`) -> the same-named `records__<kind>` column.
  - base/source auto modes: the mechanical map `id` -> `record_id`,
    and `X` -> `prop__X` (base mode keeps the `prop__` prefix in the output
    column name; source mode strips it). The kind list is every
    `records__<kind>` table in the bundle minus base's `exclude` list of
    kinds (source has no `exclude`).
  - base mode also traces `origin`, `origin_number` and each any-kind
    reference's `ref_kind__<p>` verbatim against the same-named records
    column. A tracked any-kind `ref_kind__<p>`'s domain also takes the kind
    portion (before the first `:`) of property `<p>`'s `history.value`, as
    its `prop__<p>` takes the id portion -- a sliced export carries a past
    kind the records column no longer holds. A value with no `:` (only a
    corrupted bundle holds one) is an id: the whole text is the id portion,
    and its kind is the column's declared target when the sidecar declares
    exactly one, no kind otherwise.
  - a reference column whose target elects another surface under `keys:` is
    traced against that surface on the target's records table, unioned with the
    keys the sidecar records for the target kind's orphans (`forge_corruption`).
  - an any-kind `prop__<p>` (sidecar `references_kinds`) is skipped when any
    declared target elects a surface other than `record_id` under `keys:` (a
    per-row surface has no single source column), and traced against its
    records column when every target keeps `record_id`.
  - render elections (base `<mode>.render`, source `tables[].render`): a
    column elected `{instant: timestamp}` legitimately carries the raw ns
    value projected through the sidecar's `runtime` anchor, so its domain is
    the source domain converted through that same anchor — unless the config
    carries a `rebase:` block (anchor overridden; the column is skipped, not
    judged). Any other elected rendering (date_parse, decimal, ...) is
    skipped, never guessed.

For each mapped, non-derived column, asserts that every DISTINCT output
value exists in the source column's domain. The source domain is the UNION
of:
  (1) the current-state value in `records__<kind>.<col>` (every live record's
      present value), and
  (2) every value that property ever took, per the `history` long-form log
      (`history.value` where `kind` = <kind> and `property` = the property
      name without its `prop__` prefix) -- this is necessary because SCD-2
      dimensional output rows carry PAST states, not just the current one,
      and the base layer's only record of past states is `history`.
Both are legitimate base-layer values; a value present in neither was
fabricated by the exporter.

Usage:
    trace_domain.py <config.yaml> <dataset.duckdb> <bundle_run.duckdb>

Exit codes:
    0  every traced value exists in its source domain
    1  at least one fabricated value (a real data defect)
    3  ungated -- the dataset or bundle could not be attached read-only
       (locked by a concurrent writer, mid-write, or corrupt). NOT a defect.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import duckdb
import yaml

#: Exit code for "could not gate". Distinct from 1 so a harness never reports
#: an unreadable dataset as an invariant violation.
UNGATED_EXIT = 3


def load_config(path: str) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


#: Grain-source columns that are virtual (engine-computed, not in any bundle
#: table), so there is no source column to trace them against.
_VIRTUAL_COLS = frozenset({"lead_sim_time"})


def grain_source(src: dict) -> tuple[str, str | None]:
    """Return (bundle_table, history_property) for a dimensional table's source.

    A dimensional table's grain decides which bundle table its `from:` columns
    are projected off (dimensional.md § "Projectable columns per grain") -- it is
    NOT always `records__<kind>`:

      records                        -> records__<kind>
      membership                     -> membership__<kind>__<property>
      history_point/history_interval -> history (filtered to kind[, property])

    A journey grain's columns each have their own domain (`journey_domain`).
    """
    grain = src.get("grain", "records")
    kind = src["kind"]
    if grain == "membership":
        return f"membership__{kind}__{src['property']}", None
    if grain in ("history_point", "history_interval"):
        return "history", src.get("property")
    return f"records__{kind}", None


#: The journey columns derived from a lifecycle's tracked properties, each
#: mapped to the contract's property-name prefix (`state__<L>`, `run__<L>`).
_JOURNEY_PROPERTY_PREFIXES = {"state": "state__", "run": "run__"}


def _sql_in(values: list[str]) -> str:
    """`values` as comma-separated SQL string literals."""
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def journey_domain(
    kind: str, lifecycles: list[str], source_col: str
) -> tuple[str, str]:
    """(source table, domain SQL) of one journey-grain column.

    The journey relation is the versioned intervals of each listed
    lifecycle's `state__<L>` / `run__<L>` properties: its `lifecycle` labels
    a property's lifecycle, its `state` / `run` carry the properties' values
    (records cells, or `history.value` for a past interval), and its
    `sim_time` is a change point in their `history`. `record_id` and
    `fork_path` are the record's own columns.
    """
    records = f'src."records__{kind}"'
    in_kind = f"from src.history where kind = '{kind}'"
    prefix = _JOURNEY_PROPERTY_PREFIXES.get(source_col)
    if prefix is not None:
        props = [f"{prefix}{lc}" for lc in lifecycles]
        parts = [
            f'select distinct cast("prop__{p}" as varchar) from {records}'
            for p in props
        ]
        parts.append(
            f"select distinct value {in_kind} and property in ({_sql_in(props)})"
        )
        return "history", " union ".join(parts)
    state_prefix = _JOURNEY_PROPERTY_PREFIXES["state"]
    states = [f"{state_prefix}{lc}" for lc in lifecycles]
    if source_col == "lifecycle":
        return "history", (
            f"select distinct substr(property, {len(state_prefix) + 1}) {in_kind}"
            f" and property in ({_sql_in(states)})"
        )
    if source_col == "sim_time":
        props = [
            f"{prefix}{lc}"
            for prefix in _JOURNEY_PROPERTY_PREFIXES.values()
            for lc in lifecycles
        ]
        return "history", (
            f"select distinct cast(sim_time as varchar) {in_kind}"
            f" and property in ({_sql_in(props)})"
        )
    return f"records__{kind}", (
        f'select distinct cast("{source_col}" as varchar) from {records}'
    )


def dimensional_column_maps(cfg: dict) -> list[tuple[str, dict, dict[str, str]]]:
    """Return [(output_table, source_decl, {output_col: source_col})] for
    dimensional mode."""
    out = []
    for tbl in cfg["dimensional"]["tables"]:
        name = tbl["name"]
        src = tbl["source"]
        col_map = {}
        for col in tbl["columns"]:
            if "from" in col and col["from"] not in _VIRTUAL_COLS:
                col_map[col["name"]] = col["from"]
            # `derived:` and `fk:` columns are skipped -- not direct traces.
        out.append((name, src, col_map))
    return out


def resolve_elections(cfg: dict) -> dict[str, str]:
    """{kind: surface} from the config's scalar `keys:` block.

    Returns {kind: 'record_id' | 'record_index' | 'presentation_id'}. Absent
    kinds default to `record_id` at the caller.
    """
    return dict(cfg.get("keys") or {})


def read_sidecar(bundle_run_duckdb: str) -> dict | None:
    """The bundle's sidecar (`base.json` beside `run.duckdb`), or None.

    The sidecar is part of the bundle, so reading it keeps this checker
    data-only. A missing or unreadable sidecar returns None; each caller
    states what that absence means for its own trace.
    """
    sidecar = os.path.join(os.path.dirname(bundle_run_duckdb), "base.json")
    try:
        with open(sidecar) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def records_columns(doc: dict) -> list[tuple[str, dict]]:
    """[(kind, column entry)] for every column of every `records__<kind>`
    table the sidecar declares."""
    return [
        (table["name"].removeprefix("records__"), col)
        for table in doc.get("tables", [])
        if table.get("name", "").startswith("records__")
        for col in table.get("columns", [])
    ]


def load_reference_targets(bundle_run_duckdb: str) -> dict[tuple[str, str], str]:
    """{(kind, prop_column): target_kind} from the bundle's sidecar.

    Needed because a key-elected reference column legitimately carries the
    TARGET kind's elected surface (key-election.md § Rendering: base /
    source), so its trace domain is the target's surface column, not the
    verbatim reference value. Missing or unreadable sidecar -> empty map
    (elected reference columns are then reported as fabricated, exactly as
    before this map existed).
    """
    doc = read_sidecar(bundle_run_duckdb)
    if doc is None:
        return {}
    return {
        (kind, col["name"]): col["references"]
        for kind, col in records_columns(doc)
        if col.get("references")
    }


def load_any_kind_reference_targets(
    bundle_run_duckdb: str,
) -> dict[tuple[str, str], tuple[str, ...]]:
    """{(kind, prop_column): declared target kinds} of every any-kind reference.

    Read from the sidecar: a `records__<kind>` column whose entry carries
    `references_kinds`. A missing or unreadable sidecar gives the empty map
    (every any-kind `prop__` column is then traced against its records
    column).

    Args:
        bundle_run_duckdb: Path to the bundle's `run.duckdb`.

    Returns:
        The declared targets, in sidecar order, per (kind, `prop__<name>`).
    """
    doc = read_sidecar(bundle_run_duckdb)
    if doc is None:
        return {}
    return {
        (kind, col["name"]): tuple(col["references_kinds"])
        for kind, col in records_columns(doc)
        if "references_kinds" in col
    }


def load_tracked_any_kind_references(
    bundle_run_duckdb: str,
) -> dict[tuple[str, str], tuple[str, ...]]:
    """{(kind, prop column): declared target kinds} of every tracked any-kind
    reference in the bundle.

    Read from the sidecar (`base.json` beside `run.duckdb`): a
    `records__<kind>` column whose entry carries `references_kinds` and
    `history_tracked: true`. Such a column's `history.value` is the contract's
    `<kind>:<id>` form, while its records column and an SCD-2 version row carry
    the id, and its `ref_kind__<name>` column the kind. A missing or unreadable
    sidecar gives the empty map.

    Args:
        bundle_run_duckdb: Path to the bundle's `run.duckdb`.

    Returns:
        The declared targets, in sidecar order, per (kind, `prop__<name>`).
    """
    doc = read_sidecar(bundle_run_duckdb)
    if doc is None:
        return {}
    return {
        (kind, col["name"]): tuple(col["references_kinds"])
        for kind, col in records_columns(doc)
        if "references_kinds" in col and col.get("history_tracked") is True
    }


def load_orphan_keys(bundle_run_duckdb: str) -> dict[tuple[str, str], list[str]]:
    """{(kind, surface): keys} of the ids a corrupt run orphaned.

    A corrupted bundle's sidecar records, under `forge_corruption`, the keys of
    each id that names no record (`orphan_keys`); a reference to one renders
    its recorded key under the elected surface, so those keys are base-layer
    values the target's records table does not hold. A clean bundle, or a
    missing or unreadable sidecar, gives the empty map.
    """
    doc = read_sidecar(bundle_run_duckdb)
    if doc is None:
        return {}
    keys: dict[tuple[str, str], list[str]] = {}
    for run in doc.get("forge_corruption") or []:
        for orphan in run.get("orphan_keys") or []:
            for surface in ("record_index", "presentation_id"):
                if orphan.get(surface) is not None:
                    held = keys.setdefault((orphan["kind"], surface), [])
                    held.append(str(orphan[surface]))
    return keys


#: Marker separating a cross-table domain override's table from its column.
_XTABLE = "::"

#: Prefix of an any-kind reference's kind column (the contract's pair column).
_REF_KIND_PREFIX = "ref_kind__"

#: Base's records columns traced verbatim against the same-named column.
_BASE_VERBATIM_COLS = frozenset({"origin", "origin_number"})


def base_verbatim_column(out_col: str, bundle_cols: set[str]) -> bool:
    """Whether a base output column traces verbatim against the same-named
    records column: `origin`, `origin_number`, or an any-kind `ref_kind__<p>`
    the records table carries."""
    return out_col in bundle_cols and (
        out_col in _BASE_VERBATIM_COLS or out_col.startswith(_REF_KIND_PREFIX)
    )


def any_kind_surface_elected(
    targets: tuple[str, ...], elections: dict[str, str]
) -> bool:
    """Whether any declared target elects a surface other than `record_id`."""
    return any(elections.get(t, "record_id") != "record_id" for t in targets)


def render_elections(cfg: dict, mode: str) -> dict[tuple[str, str], object]:
    """{(kind, source_col): election} from the config's render elections.

    base mode:   `base.render` is [{table: records__<kind>, render: {col: e}}]
    source mode: each `source.tables[]` entry carries its own `render:` map,
                 keyed by that entry's `kind`.
    """
    out: dict[tuple[str, str], object] = {}
    block = cfg.get(mode) or {}
    if mode == "base":
        for entry in block.get("render") or []:
            kind = entry["table"].removeprefix("records__")
            for col, election in (entry.get("render") or {}).items():
                out[(kind, col)] = election
    else:
        for tbl in block.get("tables") or []:
            kind = tbl.get("kind")
            if kind is None:
                # A junction entry (membership:) renders interval bounds, not
                # records columns; the auto maps cover state tables only.
                continue
            for col, election in (tbl.get("render") or {}).items():
                out[(kind, col)] = election
    return out


def sidecar_anchor(bundle_run_duckdb: str) -> tuple[str, str] | None:
    """The sidecar's `runtime` anchor as (start_datetime, timezone), or None.

    Like `load_reference_targets`, reading the sidecar beside `run.duckdb`
    keeps this checker data-only. A missing or unreadable sidecar, or one
    with no runtime anchor, returns None (elected-instant columns are then
    skipped rather than misjudged)."""
    doc = read_sidecar(bundle_run_duckdb)
    if doc is None:
        return None
    runtime = doc.get("runtime") or {}
    start = runtime.get("start_datetime")
    zone = runtime.get("timezone")
    if not start or not zone:
        return None
    return start, zone


def auto_column_maps(
    cfg: dict, mode: str, con: duckdb.DuckDBPyConnection, bundle_path: str
) -> list[tuple[str, dict, dict[str, str]]]:
    """Return [(output_table, source_decl, {output_col: source_col})] for base/source
    auto modes. `con` must have the bundle attached as `src` and the dataset as
    `out`. Auto modes are always a records grain.

    Key election (the config's `keys:` block) changes what the output's
    identity and reference columns legitimately carry, so the map follows it:
    `id` maps to the kind's elected surface column, and a reference column
    whose target elects a non-record_id surface maps cross-table to
    `records__<target>::<surface>`."""
    elections = resolve_elections(cfg)
    refs = load_reference_targets(bundle_path) if elections else {}
    orphans = load_orphan_keys(bundle_path) if elections else {}
    any_kind_targets = load_any_kind_reference_targets(bundle_path)
    renders = render_elections(cfg, mode)
    anchor = sidecar_anchor(bundle_path) if renders else None
    rebased = "rebase" in cfg
    exclude = set((cfg.get(mode) or {}).get("exclude") or [])
    bundle_tables = [
        row[0]
        for row in con.execute(
            "select table_name from duckdb_tables() where database_name = 'src'"
        ).fetchall()
    ]
    kinds = [
        t.removeprefix("records__") for t in bundle_tables if t.startswith("records__")
    ]
    kinds = [k for k in kinds if k not in exclude]

    out_tables = {
        row[0]
        for row in con.execute(
            "select table_name from duckdb_tables() where database_name = 'out'"
        ).fetchall()
    }

    result = []
    for kind in kinds:
        output_table = kind
        if output_table not in out_tables:
            # e.g. junction/membership-derived output tables not named after a kind.
            continue
        bundle_cols = {
            row[0] for row in con.execute(f"describe src.records__{kind}").fetchall()
        }
        out_cols = [
            row[0] for row in con.execute(f"describe out.{output_table}").fetchall()
        ]
        surface = elections.get(kind, "record_id")
        col_map = {}
        instant_anchors: dict[str, tuple[str, str]] = {}
        orphan_keys: dict[str, list[str]] = {}
        for oc in out_cols:
            source_col = None
            if oc == "id":
                source_col = surface
            elif mode == "base" and base_verbatim_column(oc, bundle_cols):
                source_col = oc
            elif oc.startswith("prop__") and oc in bundle_cols:
                source_col = oc  # base mode: identity, prop__ prefix kept
            elif f"prop__{oc}" in bundle_cols:
                source_col = f"prop__{oc}"  # source mode: prefix stripped
            if source_col is None:
                continue
            targets = any_kind_targets.get((kind, source_col))
            if targets is not None and any_kind_surface_elected(targets, elections):
                # A row renders its own target's elected surface: no single
                # source column holds the domain -- skipped, never guessed.
                continue
            election = renders.get((kind, source_col))
            if election is not None:
                # An elected `{instant: timestamp}` column carries the raw ns
                # value projected through the sidecar's runtime anchor -- its
                # domain converts through that same anchor. Under a `rebase:`
                # block the anchor is author-overridden, and any other elected
                # rendering has no mechanical trace: skipped, never guessed.
                if (
                    isinstance(election, dict)
                    and election.get("instant") == "timestamp"
                    and not rebased
                    and anchor is not None
                ):
                    instant_anchors[source_col] = anchor
                else:
                    continue
            # A reference column renders its TARGET kind's elected surface, so
            # its domain is the target's surface column, not the verbatim ref.
            target = refs.get((kind, source_col))
            if target is not None:
                target_surface = elections.get(target, "record_id")
                if target_surface != "record_id":
                    source_col = f"records__{target}{_XTABLE}{target_surface}"
                    orphan_keys[source_col] = orphans.get((target, target_surface), [])
            col_map[oc] = source_col
        result.append(
            (
                output_table,
                {
                    "grain": "records",
                    "kind": kind,
                    "instant_anchors": instant_anchors,
                    "orphan_keys": orphan_keys,
                },
                col_map,
            )
        )
    return result


def check_column(
    con: duckdb.DuckDBPyConnection,
    output_table: str,
    source: dict,
    out_col: str,
    source_col: str,
    tracked_any_kind: dict[tuple[str, str], tuple[str, ...]],
) -> dict:
    """Assert every distinct output value lies in its source column's domain.

    For a records-grain `prop__` column with `(kind, source_col)` in
    `tracked_any_kind`, the history half of the domain is the text after the
    first `:` of each `history.value` (the id portion; the whole text of a
    value with no `:`). For its `ref_kind__<p>` column, the history half is
    the text before the first `:` (the kind portion); a value with no `:`
    gives the column's declared target when there is exactly one, else
    nothing. A history grain's `value` stays verbatim.
    """
    kind = source["kind"]
    if source.get("grain") == "journey":
        src_table, domain_sql = journey_domain(kind, source["lifecycles"], source_col)
        return _fabrication_result(
            con, output_table, kind, out_col, src_table, source_col, domain_sql
        )
    src_table, hist_prop = grain_source(source)
    instant = (source.get("instant_anchors") or {}).get(source_col)

    def domain_expr(raw_sql: str) -> str:
        """The domain-side varchar expression for one raw source value: the
        value verbatim, or -- for an elected-instant column -- the value
        projected through the sidecar's runtime anchor, exactly as the
        exporter renders it (ns truncated to whole microseconds)."""
        if instant is None:
            return f"cast({raw_sql} as varchar)"
        start, zone = instant
        return (
            f"cast(timezone('{zone}', TIMESTAMPTZ '{start}'"
            f" + to_microseconds(CAST({raw_sql} AS BIGINT) // 1000)) as varchar)"
        )

    orphan_keys: list[str] = (source.get("orphan_keys") or {}).get(source_col, [])
    if _XTABLE in source_col:
        # Cross-table domain override (a key-elected reference column): the
        # domain is the target kind's elected-surface column and the keys the
        # bundle records for its orphans. Elected surfaces are
        # creation-constant identity columns, so no history union applies.
        src_table, source_col = source_col.split(_XTABLE, 1)
    where = ""
    if src_table == "history":
        where = f" where kind = '{kind}'" + (
            f" and property = '{hist_prop}'" if hist_prop else ""
        )
    quoted_source = f'"{source_col}"'
    domain_parts = [
        f"select distinct {domain_expr(quoted_source)} from src.{src_table}{where}"
    ]
    if orphan_keys:
        domain_parts.append(f"select unnest([{_sql_in(orphan_keys)}])")
    # Only a records-grain prop__ column carries past states in `history`; a
    # membership/history grain row IS the historical fact, already in its table.
    if source_col.startswith("prop__") and src_table.startswith("records__"):
        prop_name = source_col.removeprefix("prop__")
        history_value = "value"
        if (kind, source_col) in tracked_any_kind:
            # A tracked any-kind reference's history value is `<kind>:<id>`;
            # its records column and version rows carry the id alone. strpos is
            # 0 without a colon, so the id is then the whole text.
            history_value = "substr(value, strpos(value, ':') + 1)"
        domain_parts.append(
            f"select distinct {domain_expr(history_value)} from src.history "
            f"where kind = '{kind}' and property = '{prop_name}'"
        )
    elif source_col.startswith(_REF_KIND_PREFIX) and src_table.startswith("records__"):
        prop_name = source_col.removeprefix(_REF_KIND_PREFIX)
        targets = tracked_any_kind.get((kind, f"prop__{prop_name}"))
        if targets is not None:
            # A tracked any-kind reference's past kinds live only in history's
            # `<kind>:<id>` values; a sliced export carries one of them.
            domain_parts.append(
                "select distinct substr(value, 1, strpos(value, ':') - 1)"
                f" from src.history where kind = '{kind}'"
                f" and property = '{prop_name}' and contains(value, ':')"
            )
            if len(targets) == 1:
                domain_parts.append(
                    f"select distinct {_sql_in(list(targets))} from src.history"
                    f" where kind = '{kind}' and property = '{prop_name}'"
                    " and not contains(value, ':')"
                )
    domain_sql = " union ".join(domain_parts)
    return _fabrication_result(
        con, output_table, kind, out_col, src_table, source_col, domain_sql
    )


def _fabrication_result(
    con: duckdb.DuckDBPyConnection,
    output_table: str,
    kind: str,
    out_col: str,
    src_table: str,
    source_col: str,
    domain_sql: str,
) -> dict:
    """One column's result: its distinct output values outside `domain_sql`."""
    fabricated = con.execute(
        f"""
        select distinct cast("{out_col}" as varchar) as v
        from out."{output_table}"
        where "{out_col}" is not null
        except
        ({domain_sql})
        """
    ).fetchall()

    return {
        "table": output_table,
        "column": out_col,
        "source_kind": kind,
        "source_table": src_table,
        "source_column": source_col,
        "fabricated_value_count": len(fabricated),
        "fabricated_sample": [r[0] for r in fabricated[:5]],
        "fail": len(fabricated) > 0,
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="Path to the export config YAML")
    parser.add_argument("dataset", help="Path to the output dataset .duckdb file")
    parser.add_argument("bundle", help="Path to the base bundle run.duckdb file")
    args = parser.parse_args(argv)  # exits 2 on a usage error

    cfg = load_config(args.config)
    mode = cfg["mode"]

    con = duckdb.connect(":memory:")
    for alias, path in (("src", args.bundle), ("out", args.dataset)):
        try:
            con.execute(f"attach '{path}' as {alias} (read_only)")
        except duckdb.Error as exc:
            print(
                json.dumps(
                    {
                        "dataset": args.dataset,
                        "bundle": args.bundle,
                        "gated": False,
                        "reason": f"could not attach {path} read-only: {exc}",
                    },
                    indent=2,
                )
            )
            return UNGATED_EXIT

    if mode == "dimensional":
        table_maps = dimensional_column_maps(cfg)
    elif mode in ("base", "source"):
        table_maps = auto_column_maps(cfg, mode, con, args.bundle)
    else:
        raise SystemExit(f"trace_domain.py: unsupported export mode {mode!r}")

    tracked_any_kind = load_tracked_any_kind_references(args.bundle)
    results = []
    for output_table, source, col_map in table_maps:
        for out_col, source_col in col_map.items():
            results.append(
                check_column(
                    con, output_table, source, out_col, source_col, tracked_any_kind
                )
            )

    summary = {
        "config": args.config,
        "dataset": args.dataset,
        "bundle": args.bundle,
        "mode": mode,
        "columns_checked": len(results),
        "results": results,
        "failures": [r for r in results if r["fail"]],
        "pass": not any(r["fail"] for r in results),
    }
    print(json.dumps(summary, indent=2, default=str))
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
