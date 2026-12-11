#!/usr/bin/env python
"""
Demo: the re-pinned example worlds load, carry the links the rebuilt emits
made, name nothing the emits dropped, and their READMEs name only declared
columns.

  (a) Every config of each world loads through its loader.
  (b) No file of the five worlds (ride-sharing, ride-sharing-marketplace,
      retail, security-logs, parent-child) names `rider_assigned` or the old
      `5f64ab82` emit; no marketplace file names the `lapsed` state.
  (c) ride-sharing: `fact_trip` has an fk over the trip's `rider` link and
      `rider_trip_number` from `origin_number`; source's `trips` ships the
      link and the number; the live feed's trip topic carries the rider.
  (d) ride-sharing-marketplace: `dim_rider` and `dim_driver` have zone fks
      over the rider's and driver's zone links (source's `riders` and
      `drivers` ship them too); `dim_zone` carries the two shares and the two
      pulls have their facts.
  (e) The README token rule at config level: every backticked `table.column`
      in a world README (each `README*.md`) whose table is a declared output
      of the world's configs names a column those configs declare. Run
      through `tools/qa/readme_sql.py`'s own token check with the configs'
      columns in place of a dataset's; a mutant README token naming an
      undeclared column draws exactly one finding. parent-child ships no
      README, so it has no token to check.
  (f) parent-child's files no longer tell the reader to pass `--base-date`
      (nor a `base_date`), and base.yaml's header says its instants render
      from the sidecar's runtime anchor, 2026-01-05.
  (g) `CALENDAR_SPANS` in tests/recipes/test_example_configs.py, and its R5
      docstring line, name the 4a284c048 emits and not the old one.

Needs no emit. Exit 0 only when every claim holds.

Sprint: format-19-examples
Phase: 3

Run from the worktree root:
  uv run python docs/sprints/format-19-examples/demos/phase_3_repins.py
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
)
from fabulexa_forge.exporters.date_dimension import (
    DATE_DIMENSION_COLUMNS,
    DATE_DIMENSION_TABLE_NAME,
)

if TYPE_CHECKING:
    from types import ModuleType

    from fabulexa_forge.config.models import (
        ColumnDecl,
        ExportConfig,
        PathHop,
        StreamConfig,
        TableDecl,
    )

ROOT = Path(__file__).resolve().parents[4]
EXAMPLES = ROOT / "docs" / "examples"
RIDE_SHARING = EXAMPLES / "ride-sharing"
MARKETPLACE = EXAMPLES / "ride-sharing-marketplace"
RETAIL = EXAMPLES / "retail"
SECURITY_LOGS = EXAMPLES / "security-logs"
PARENT_CHILD = EXAMPLES / "parent-child"
CALENDAR_GUARD = ROOT / "tests" / "recipes" / "test_example_configs.py"

#: The emit every re-pinned file names.
REBUILT_EMIT = "4a284c048"

#: Names no file of the five worlds may carry: the dropped decision and the
#: old emit.
FORBIDDEN = ("rider_assigned", "5f64ab82")

#: The rider state the marketplace's rebuilt emit no longer has.
MARKETPLACE_FORBIDDEN_STATE = re.compile(r"\blapsed\b")

#: Source mode's fixed renames of the two lifecycle instants
#: (docs/architecture/source.md § The `state` render).
SOURCE_LIFECYCLE_NAMES = {
    "created_sim_time": "created_at",
    "last_mutation_sim_time": "updated_at",
}

#: The lifecycle columns a source state table projects when it names no
#: `columns` (docs/architecture/source.md § The `state` render, default set).
SOURCE_DEFAULT_LIFECYCLE = (
    "created_sim_time",
    "last_mutation_sim_time",
    "active",
    "deactivated_at",
)

#: The identity columns a source state table or base table renders under its
#: identity name.
IDENTITY_COLUMNS = ("record_id", "record_index", "presentation_id")

#: The source event log's columns: its dense id and the fixed column set
#: (docs/architecture/source.md § The event log).
SOURCE_EVENT_LOG_COLUMNS = frozenset(
    {"id", "item_type", "item_id", "event", "occurred_at", "changes"}
)

#: The undeclared column the token mutant names.
MUTANT_COLUMN = "no_such_column"

#: What parent-child no longer asks of its reader: an origin of their own.
BASE_DATE_NEEDS = ("--base-date", "base_date")

#: The runtime anchor parent-child's rebuilt sidecar carries.
PARENT_CHILD_ANCHOR = "2026-01-05"


def load_tool(name: str) -> ModuleType:
    """`tools/qa/<name>.py` loaded as a module; its directory on `sys.path` so
    it imports its siblings."""
    path = ROOT / "tools" / "qa" / f"{name}.py"
    sys.path.append(str(path.parent))
    spec = importlib.util.spec_from_file_location(f"qa_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def world_files(world: Path) -> list[Path]:
    """The world's committed text files (its bundle and exports excluded)."""
    return sorted(
        p
        for p in world.iterdir()
        if p.is_file() and p.suffix in {".yaml", ".md", ".csv"}
    )


def config_shape(path: Path) -> str | None:
    """The config shape key a YAML file's top level carries, or None (a preset
    or an allowlist)."""
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    return next((k for k in ("mode", "streams", "operations") if k in document), None)


def load_world(world: Path) -> tuple[dict[str, ExportConfig], list[StreamConfig]]:
    """(a) every config of the world through its loader: the export configs
    by mode, and the stream configs."""
    exports: dict[str, ExportConfig] = {}
    streams: list[StreamConfig] = []
    for path in world_files(world):
        shape = config_shape(path) if path.suffix == ".yaml" else None
        if shape == "mode":
            config = load_export_config(path)
            exports[config.mode] = config
        elif shape == "streams":
            streams.append(load_stream_config(path))
        elif shape == "operations":
            load_corrupt_config(path)
        if shape is not None:
            print(f"(a) {world.name}/{path.name} loads ({shape})")
    return exports, streams


def check_forbidden(world: Path, state: re.Pattern[str] | None) -> None:
    """(b) no file of the world names a FORBIDDEN needle, nor `state` when given."""
    for path in world_files(world):
        text = path.read_text(encoding="utf-8")
        for needle in FORBIDDEN:
            assert needle not in text, f"{world.name}/{path.name} names {needle!r}"
        if state is not None:
            assert state.search(text) is None, (
                f"{world.name}/{path.name} names {state.pattern!r}"
            )
    extra = f" or {state.pattern!r}" if state is not None else ""
    print(f"(b) no {world.name} file names {list(FORBIDDEN)}{extra}")


def tables_by_name(config: ExportConfig) -> dict[str, TableDecl]:
    """A dimensional config's tables, by name."""
    assert config.dimensional is not None
    return {table.name: table for table in config.dimensional.tables}


def column(table: TableDecl, name: str) -> ColumnDecl:
    """The table's column `name`."""
    return next(c for c in table.columns if c.name == name)


def reference_path(col: ColumnDecl) -> list[str | PathHop]:
    """The hop path of a column's `via: reference` fk."""
    assert col.fk is not None and col.fk.via == "reference", col
    assert col.fk.path is not None, col
    return col.fk.path


def source_table_columns(
    exports: dict[str, ExportConfig], name: str
) -> tuple[str, ...]:
    """The `columns` a source config's table `name` projects."""
    source = exports["source"].source
    assert source is not None
    table = next(t for t in source.tables if t.name == name)
    assert table.columns is not None, name
    return table.columns


def stream_properties(streams: list[StreamConfig], topic: str) -> list[str]:
    """The `properties` the stream topic `topic` projects."""
    stream = next(s for config in streams for s in config.streams if s.name == topic)
    return list(getattr(stream, "properties", None) or [])


def demo_ride_sharing_rider_link(
    exports: dict[str, ExportConfig], streams: list[StreamConfig]
) -> None:
    """(c) the trip carries its rider and its number in the rider's chain."""
    trip = tables_by_name(exports["dimensional"])["fact_trip"]
    rider = column(trip, "rider_id")
    assert rider.fk is not None and rider.fk.to == "dim_rider", rider
    assert reference_path(rider) == ["prop__rider"], rider.fk
    assert column(trip, "rider_trip_number").from_ == "origin_number"
    print(
        "(c) fact_trip.rider_id: fk to dim_rider over the rider link;"
        " rider_trip_number from origin_number"
    )

    trips = source_table_columns(exports, "trips")
    assert {"prop__rider", "origin_number"} <= set(trips), trips
    print("(c) source trips ships prop__rider and origin_number")

    assert "rider" in stream_properties(streams, "rides.trip")
    print("(c) rides.trip carries the rider")


def demo_marketplace_zone_links(exports: dict[str, ExportConfig]) -> None:
    """(d) the rider and driver dims reach dim_zone over the zone links; the
    zone carries its shares and the pulls their facts."""
    tables = tables_by_name(exports["dimensional"])
    links = {
        ("dim_rider", "pickup_zone_id"): ["prop__zone"],
        ("dim_rider", "dropoff_zone_id"): ["prop__dest_zone"],
        ("dim_driver", "base_zone_id"): ["prop__base_zone"],
    }
    for (dim, name), path in links.items():
        col = column(tables[dim], name)
        assert col.fk is not None and col.fk.to == "dim_zone", col
        assert reference_path(col) == path, col.fk
        print(f"(d) {dim}.{name}: fk to dim_zone over {path[0]}")

    zone_columns = {c.name for c in tables["dim_zone"].columns}
    assert {"rider_share", "driver_share"} <= zone_columns, zone_columns
    for prop in ("rider_pull", "driver_pull"):
        source = tables[f"fact_zone_{prop}"].source
        assert (source.grain, source.kind, source.property) == (
            "history_interval",
            "zone_market",
            prop,
        ), source
    print("(d) dim_zone carries rider_share and driver_share; both pulls have facts")

    assert {"prop__zone"} <= set(source_table_columns(exports, "riders"))
    assert {"prop__base_zone"} <= set(source_table_columns(exports, "drivers"))
    print("(d) source riders and drivers ship their zone links")


def source_output_name(name: str, rename: dict[str, str], identity: str) -> str:
    """A source column's output name: its rename, else the mode's default."""
    if name in rename:
        return rename[name]
    if name in IDENTITY_COLUMNS:
        return identity
    return SOURCE_LIFECYCLE_NAMES.get(name, name.removeprefix("prop__"))


def declared_columns(exports: dict[str, ExportConfig]) -> dict[str, set[str]]:
    """table -> every column the world's export configs declare for it: each
    dimensional column and the generated calendar's; each source column the
    config names (projected, renamed or described) under its output name, and
    the event log's (a state table naming no `columns` adds the default
    lifecycle columns); each base rename target. A table several configs declare
    takes the union."""
    columns: dict[str, set[str]] = {}
    for config in exports.values():
        if config.dimensional is not None:
            for table in config.dimensional.tables:
                columns.setdefault(table.name, set()).update(
                    c.name for c in table.columns
                )
        if config.date_dimension is not None:
            columns.setdefault(DATE_DIMENSION_TABLE_NAME, set()).update(
                name for name, _ in DATE_DIMENSION_COLUMNS
            )
        if config.source is not None:
            for decl in config.source.tables:
                rename = decl.rename or {}
                identity = next(
                    (rename[c] for c in IDENTITY_COLUMNS if c in rename), "id"
                )
                named = {
                    *(decl.columns or ()),
                    *rename,
                    *(decl.descriptions or {}),
                }
                if decl.kind is not None and decl.columns is None:
                    named.update(SOURCE_DEFAULT_LIFECYCLE)
                found = columns.setdefault(decl.name, set())
                if decl.kind is not None:
                    found.add(identity)
                found.update(source_output_name(n, rename, identity) for n in named)
            if config.source.events is not None:
                columns.setdefault(config.source.events.name, set()).update(
                    SOURCE_EVENT_LOG_COLUMNS
                )
        if config.base is not None:
            for entry in config.base.rename or []:
                name = entry.name or entry.table.removeprefix("records__")
                columns.setdefault(name, set()).update((entry.columns or {}).values())
    return columns


def token_findings(
    readme_sql: ModuleType, markdown: str, columns: dict[str, set[str]]
) -> tuple[list[tuple[int, str]], int]:
    """readme_sql's prose-token findings on `markdown`, with the configs'
    declared columns in place of a dataset's, and the tokens it checked."""
    prose = readme_sql._split_fences(markdown)[1]  # the tool's own prose split
    frozen = {table: frozenset(names) for table, names in columns.items()}
    findings, checked = readme_sql.check_prose_tokens(prose, frozen)
    return list(findings), checked


def demo_readme_tokens(
    readme_sql: ModuleType, world: Path, exports: dict[str, ExportConfig]
) -> None:
    """(e) each world README's tokens name declared columns; a mutant token
    naming an undeclared one draws exactly one finding."""
    readmes = sorted(world.glob("README*.md"))
    if not readmes:
        print(f"(e) {world.name} ships no README: no token to check")
        return
    columns = declared_columns(exports)
    total = 0
    for readme in readmes:
        markdown = readme.read_text(encoding="utf-8")
        findings, checked = token_findings(readme_sql, markdown, columns)
        assert findings == [], f"{world.name}/{readme.name}: {findings}"
        total += checked
        print(
            f"(e) {world.name}/{readme.name}: {checked} declared-table token(s),"
            " each names a column"
        )
    assert total, f"no {world.name} README token names a declared table"

    markdown, table = next(
        (text, t)
        for text in (r.read_text(encoding="utf-8") for r in readmes)
        for t in sorted(columns)
        if f"`{t}." in text
    )
    mutant = f"{markdown}\nSee `{table}.{MUTANT_COLUMN}`.\n"
    killed, _ = token_findings(readme_sql, mutant, columns)
    assert len(killed) == 1 and MUTANT_COLUMN in killed[0][1], killed
    print(f"(e) {world.name} mutant `{table}.{MUTANT_COLUMN}`: one finding")


def demo_parent_child_anchor() -> None:
    """(f) no parent-child file asks for an origin of the reader's own; the
    base header names the sidecar anchor its instants render from."""
    for path in world_files(PARENT_CHILD):
        text = path.read_text(encoding="utf-8")
        for needle in BASE_DATE_NEEDS:
            assert needle not in text, f"parent-child/{path.name} names {needle!r}"
    print(f"(f) no parent-child file names {list(BASE_DATE_NEEDS)}")

    header = (PARENT_CHILD / "base.yaml").read_text(encoding="utf-8")
    header = header.split("\nmode:", 1)[0]
    assert "no `rebase:` block" in header and "sidecar runtime" in header, header
    assert f"({PARENT_CHILD_ANCHOR}T00:00 UTC)" in header, header
    assert "TIMESTAMP" in header and "RAW SIM-TIME" not in header, header
    print(
        "(f) parent-child/base.yaml: instants render as TIMESTAMP from the"
        f" sidecar runtime anchor ({PARENT_CHILD_ANCHOR})"
    )


def demo_calendar_spans_pin() -> None:
    """(g) the guard's span pins and its R5 line name the rebuilt emits."""
    text = CALENDAR_GUARD.read_text(encoding="utf-8")
    comment = text.split("CALENDAR_SPANS:", 1)[0].rsplit("\n\n", 1)[1]
    assert f"({REBUILT_EMIT})" in comment, comment
    r5 = next(line for line in text.splitlines() if line.startswith("- R5 "))
    assert REBUILT_EMIT in r5, r5
    for needle in FORBIDDEN:
        assert needle not in text, f"{CALENDAR_GUARD.name} names {needle!r}"
    print(f"(g) CALENDAR_SPANS and the R5 line name {REBUILT_EMIT}")


def main() -> int:
    """Run each world's claims; exit 0 only when all hold."""
    readme_sql = load_tool("readme_sql")

    exports, streams = load_world(RIDE_SHARING)
    check_forbidden(RIDE_SHARING, None)
    demo_ride_sharing_rider_link(exports, streams)
    demo_readme_tokens(readme_sql, RIDE_SHARING, exports)

    exports, _ = load_world(MARKETPLACE)
    check_forbidden(MARKETPLACE, MARKETPLACE_FORBIDDEN_STATE)
    demo_marketplace_zone_links(exports)
    demo_readme_tokens(readme_sql, MARKETPLACE, exports)

    for world in (RETAIL, SECURITY_LOGS, PARENT_CHILD):
        exports, _ = load_world(world)
        check_forbidden(world, None)
        demo_readme_tokens(readme_sql, world, exports)

    demo_parent_child_anchor()
    demo_calendar_spans_pin()

    print(
        "SUCCESS: ride-sharing's trips carry their rider; the marketplace's "
        "dims reach their zones over the links; no dropped name survives in "
        "the five worlds; parent-child renders from its own anchor; the "
        "calendar pins name the rebuilt emits; every README token names a "
        "declared column"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
