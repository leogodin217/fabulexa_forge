#!/usr/bin/env python
"""
Demo: the fixture builder writes a format-15 emit — base.json and run.duckdb —
from type, lifecycle and engine-kind declarations, and refuses an inconsistent
row at construction.
Sprint: ledger-and-fixture-builder
Phase: 2

Run from the repo root:
    uv run python \
        docs/sprints/ledger-and-fixture-builder/demos/phase_2_fixture_builder.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import duckdb

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from _support.sidecar_builder import (  # noqa: E402
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    prop_column,
    reference_columns,
    write_emit,
)

FULFILMENT = LifecycleDecl(
    name="fulfilment",
    initial_state="placed",
    states=(
        StateDecl("placed", description="Taken, not yet packed."),
        StateDecl("packing", occupies=True),
        StateDecl("delivered", terminal=True, deactivates_record=True),
    ),
    description="How an order moves from placement to delivery.",
)


def _elem(name: str, duckdb_type: str) -> dict[str, object]:
    """One plain membership element column."""
    return {"name": name, "type": duckdb_type}


def _member(field: str, kinds: list[str]) -> tuple[dict[str, object], ...]:
    """The kind/id pair of a membership reference field."""
    return (
        {
            "name": f"member__{field}__kind",
            "type": "VARCHAR",
            "references_kinds": sorted(kinds),
        },
        _elem(f"member__{field}__id", "VARCHAR"),
    )


CUSTOMER = TypeDecl(
    name="customer",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__name", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

ORDER = TypeDecl(
    name="order",
    role="fact",
    origins=(OriginDecl("generated", "generated"),),
    lifecycles=("fulfilment",),
    properties=reference_columns(
        "customer", "customer", history_tracked=False, temporal_class="constant"
    ),
    element_columns={
        "roles__bound": (_elem("elem__role", "VARCHAR"),),
        "roles__output": (_elem("elem__role", "VARCHAR"),),
        "presence__claims": (_elem("elem__claim", "VARCHAR"),),
    },
)

SUPPORT_CASE = TypeDecl(
    name="support_case",
    role="fact",
    origins=(
        OriginDecl(
            "made_by:order.open_case",
            "made_by",
            parent="order",
            link="about_order",
            step="fulfilment.placed.open_case",
            copies={"customer": "parent.customer"},
        ),
    ),
    properties=reference_columns(
        "customer", "customer", history_tracked=False, temporal_class="constant"
    ),
)

COURIER = TypeDecl(
    name="courier",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    capacity="units",
    queue={"discipline": "fifo", "on_full": "queue"},
    element_columns={
        "capacity__holders": (
            *_member("holder", ["order"]),
            _elem("elem__claim", "VARCHAR"),
        ),
    },
)

ENGINE_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A wait line in front of a capacity row.",
    columns=any_kind_reference_columns(
        "head",
        ["support_case", "order"],
        history_tracked=True,
        temporal_class="tracked",
    ),
    element_columns={
        "waiters": (*_member("waiter", ["order"]), _elem("elem__priority", "BIGINT"))
    },
)


def _prefix(
    record_id: str, index: int, origin: str, origin_number: int | None
) -> dict[str, object]:
    """The structural prefix values of one live trunk row created at 0."""
    return {
        "fork_path": "trunk",
        "record_id": record_id,
        "created_sim_time": 0,
        "active": True,
        "deactivated_at": None,
        "last_mutation_sim_time": 0,
        "record_index": index,
        "origin": origin,
        "origin_number": origin_number,
    }


ROWS: dict[str, list[dict[str, object]]] = {
    "records__customer": [{**_prefix("c0", 0, "listed", None), "prop__name": "Ada"}],
    "records__order": [
        {
            **_prefix("o0", 0, "generated", 0),
            "prop__state__fulfilment": "placed",
            "prop__run__fulfilment": 1,
            "prop__entered__fulfilment": 0,
            "prop__customer": "c0",
            "ref_index__customer": 0,
        }
    ],
    "records__support_case": [
        {
            **_prefix("s0", 0, "made_by:order.open_case", 0),
            "prop__about_order": "o0",
            "ref_index__about_order": 0,
            "prop__customer": "c0",
            "ref_index__customer": 0,
        }
    ],
    "records__courier": [
        {
            **_prefix("k0", 0, "listed", None),
            "prop__capacity__units": 1,
            "prop__capacity__allocated": 0,
            "prop__capacity__retiring": False,
            "prop__capacity__queue": "q0",
            "ref_index__capacity__queue": 0,
        }
    ],
    "records__engine__queue": [
        {
            **_prefix("q0", 0, "engine", None),
            "prop__head": "o0",
            "ref_kind__head": "order",
            "ref_index__head": 0,
        }
    ],
    "history": [
        {
            "fork_path": "trunk",
            "kind": "order",
            "record_id": "o0",
            "property": "state__fulfilment",
            "sim_time": 0,
            "value": "placed",
        }
    ],
}


def _show_registries(sidecar: dict[str, object]) -> None:
    for block in ("types", "lifecycles", "engine_kinds", "enum_domains"):
        print(f"--- {block}")
        print(json.dumps(sidecar[block], indent=2, sort_keys=True))


def _show_tables(sidecar: dict[str, object], db_path: Path) -> None:
    tables = sidecar["tables"]
    assert isinstance(tables, list)
    conn = duckdb.connect(str(db_path), read_only=True)
    try:
        for table in tables:
            name = table["name"]
            described = conn.execute(f'DESCRIBE "{name}"').fetchall()
            counted = conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()
            assert counted is not None
            print(f"--- {name}  sidecar rows={table['rows']}  duckdb rows={counted[0]}")
            if table["category"] != "records":
                continue
            for column, (db_name, db_type, *_rest) in zip(
                table["columns"], described, strict=True
            ):
                sidecar_side = f"{column['name']:<30} {column['type']:<8}"
                print(f"    {sidecar_side} | {db_name:<30} {db_type}")
                assert (column["name"], column["type"]) == (db_name, db_type)
            assert table["rows"] == counted[0]
    finally:
        conn.close()


def _show_net(dest: Path) -> None:
    broken = {**ROWS, "records__customer": [_prefix("c0", 0, "listed", None)]}
    try:
        write_emit(
            dest,
            types=[CUSTOMER, ORDER, SUPPORT_CASE, COURIER],
            lifecycles=[FULFILMENT],
            engine_kinds=[ENGINE_QUEUE],
            rows=broken,
        )
    except ValueError as exc:
        print(f"--- construction net refused the row: {exc}")
        assert "records__customer" in str(exc) and "prop__name" in str(exc)
        return
    raise AssertionError("the missing-column row was accepted")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        emit = Path(scratch) / "emit"
        emit.mkdir()
        write_emit(
            emit,
            types=[CUSTOMER, ORDER, SUPPORT_CASE, COURIER],
            lifecycles=[FULFILMENT],
            engine_kinds=[ENGINE_QUEUE],
            rows=ROWS,
        )
        sidecar = json.loads((emit / "base.json").read_text(encoding="utf-8"))
        _show_registries(sidecar)
        _show_tables(sidecar, emit / "run.duckdb")
        refused = Path(scratch) / "refused"
        refused.mkdir()
        _show_net(refused)
    print("SUCCESS: both files agree on every table; the net names table and column")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
