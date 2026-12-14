#!/usr/bin/env python
"""
Demo: the predicate grammar and the one shared value check.

On a fixture emit (patients p1..p5, `prop__ward` declared north / south, p3
NULL) and a corrupted copy of it (`mutate_cells` writes the out-of-domain
`zzz` into p2's ward):

1. A source state table split by X and one split by `{not_in: X}` partition
   the patients, for X = `north`, `[north, null]` and `[null]`, on both
   bundles: the NULL row and the defective row each land in exactly one.
2. A typo'd value (`nroth`) is refused at load with the same error name and
   message shape in source, streaming and dimensional: the config location,
   the element, the declared values and the close match `north`.
3. The events-source gate decides by the form rule: `{not_in: [north, null]}`
   beside `[north]` is disjoint and loads; `[north, null]` beside
   `[south, null]` overlaps on NULL and is refused.

Exits non-zero on any step that does not hold.

Sprint: predicates-and-fan-out
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/predicates-and-fan-out/demos/phase_2_grammar_and_checks.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.corrupt_runs import mutate_cell, run_corrupt  # noqa: E402
from _support.dimensional_export import export_dimensional_tables  # noqa: E402
from _support.emit_rows import structural_row  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)
from _support.source_export import export_source_tables  # noqa: E402

from fabulexa_forge.config.models import StreamConfig  # noqa: E402
from fabulexa_forge.errors import (  # noqa: E402
    PredicateValueOutsideDomain,
    SourceEventSourceOverlap,
)
from fabulexa_forge.exporters.streaming.selection import (  # noqa: E402
    resolve_stream_selection,
)
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

PATIENT = TypeDecl(
    name="patient",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(
        prop_column(
            "prop__ward", "VARCHAR", history_tracked=False, temporal_class="constant"
        ),
    ),
)

WARDS = {"p1": "north", "p2": "south", "p3": None, "p4": "north", "p5": "south"}
"""Each patient's ward; p3's is NULL. The corrupted copy rewrites p2's."""

EXTRA: dict[str, object] = {
    "runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00+00:00"},
    "enum_domains": {"patient": {"ward": enum_options("north", "south")}},
}

SPLITS: list[object] = ["north", ["north", None], [None]]
"""The positive values X each split pairs with `{not_in: X}`."""

TYPO_LOCATIONS = {
    "source": "source.tables[typo].where.prop__ward",
    "streaming": "streams[typo].where.prop__ward",
    "dimensional": "dimensional.tables[typo].source.where.prop__ward",
}


def write_fixture(emit_dir: Path) -> None:
    """The fixture emit: five listed patients, p3's ward NULL."""
    write_emit(
        emit_dir,
        types=(PATIENT,),
        rows={
            "records__patient": [
                {**structural_row(rid, i, 0, 0, "listed", None), "prop__ward": ward}
                for i, (rid, ward) in enumerate(WARDS.items())
            ]
        },
        extra=EXTRA,
    )


def split_config(value: object) -> dict[str, object]:
    """Two source state tables: `where` X and `where` `{not_in: X}`."""
    return {
        "mode": "source",
        "source": {
            "tables": [
                {"name": "inside", "kind": "patient", "where": {"prop__ward": value}},
                {
                    "name": "outside",
                    "kind": "patient",
                    "where": {"prop__ward": {"not_in": value}},
                },
            ]
        },
    }


def check_partition(bundle: Path, label: str, work: Path) -> None:
    """Step 1 on one bundle: every split partitions the patients."""
    for index, value in enumerate(SPLITS):
        out = work / f"{label}-{index}.duckdb"
        tables = export_source_tables(bundle, split_config(value), out)
        inside = sorted(str(row["id"]) for row in tables.rows["inside"])
        outside = sorted(str(row["id"]) for row in tables.rows["outside"])
        if set(inside) & set(outside) or sorted(inside + outside) != sorted(WARDS):
            raise SystemExit(
                f"FAIL: {label} X={value!r}: {inside} / {outside} is no partition"
            )
        print(f"OK 1 ({label}): X={value!r} -> {inside} | not_in -> {outside}")


def typo_errors(emit_dir: Path) -> dict[str, str]:
    """Step 2: the refusal text of `nroth` in each mode."""
    errors: dict[str, str] = {}
    source = {
        "mode": "source",
        "source": {
            "tables": [
                {"name": "typo", "kind": "patient", "where": {"prop__ward": "nroth"}}
            ]
        },
    }
    dimensional = {
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "typo",
                    "role": "dim",
                    "source": {
                        "grain": "records",
                        "kind": "patient",
                        "where": {"prop__ward": "nroth"},
                    },
                    "key": ["patient_id"],
                    "columns": [{"name": "patient_id", "from": "record_id"}],
                }
            ]
        },
    }
    stream = StreamConfig.model_validate(
        yaml.safe_load(
            "content: state-changes\nstreams:\n  - name: typo\n    kind: patient\n"
            "    properties: [ward]\n    where: {prop__ward: nroth}\n"
        )
    ).streams[0]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            export_source_tables(emit_dir, source, Path(tmp) / "typo.duckdb")
        except PredicateValueOutsideDomain as exc:
            errors["source"] = str(exc)
    try:
        export_dimensional_tables(emit_dir, dimensional)
    except PredicateValueOutsideDomain as exc:
        errors["dimensional"] = str(exc)
    with open_emit(emit_dir) as emit:
        try:
            resolve_stream_selection(emit.sidecar, "trunk", stream, discard_notice_sink)
        except PredicateValueOutsideDomain as exc:
            errors["streaming"] = str(exc)
    return errors


def check_typo(emit_dir: Path) -> None:
    """Step 2: one error name, one message shape, in every mode."""
    errors = typo_errors(emit_dir)
    for mode, location in TYPO_LOCATIONS.items():
        expected = (
            f"{location}:\n  'nroth' is not a declared value of patient.ward."
            "\n  Declared values: north, south.\n  Did you mean 'north'?"
        )
        if errors.get(mode) != expected:
            raise SystemExit(f"FAIL: {mode} refusal {errors.get(mode)!r}")
        print(f"OK 2 ({mode}): PredicateValueOutsideDomain: {errors[mode]}")


def gate_config(a: object, b: object) -> dict[str, object]:
    """One event log over two patient sources, `where` a and `where` b."""
    return {
        "mode": "source",
        "source": {
            "events": {
                "name": "log",
                "sources": [
                    {"kind": "patient", "item_type": "a", "where": {"prop__ward": a}},
                    {"kind": "patient", "item_type": "b", "where": {"prop__ward": b}},
                ],
            }
        },
    }


def check_gate(emit_dir: Path, work: Path) -> None:
    """Step 3: the form rule's verdicts."""
    export_source_tables(
        emit_dir,
        gate_config({"not_in": ["north", None]}, ["north"]),
        work / "gate-ok.duckdb",
    )
    print("OK 3: {not_in: [north, null]} beside [north] loads (disjoint)")
    try:
        export_source_tables(
            emit_dir,
            gate_config(["north", None], ["south", None]),
            work / "gate-refused.duckdb",
        )
    except SourceEventSourceOverlap as exc:
        print(f"OK 3: [north, null] beside [south, null] refused: {exc}")
    else:
        raise SystemExit("FAIL: [north, null] beside [south, null] loaded")


def main() -> int:
    """Run the three steps."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        clean = work / "clean"
        clean.mkdir()
        write_fixture(clean)
        corrupted = run_corrupt(
            clean,
            [
                mutate_cell(
                    "records__patient",
                    "p2",
                    "prop__ward",
                    {"kind": "sentinel", "value": "zzz"},
                )
            ],
            work / "corrupted",
            1,
        )
        check_partition(clean, "clean", work)
        check_partition(corrupted, "corrupted", work)
        check_typo(clean)
        check_gate(clean, work)
    print("SUCCESS: predicate grammar and shared value checks hold in every mode")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
