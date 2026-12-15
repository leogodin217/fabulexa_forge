"""A corrupt run that erases every row writes a bundle of empty tables, and
every mode delivers it: each output table present with its columns and no row.

Each world is erased by three operations (every record, every membership row,
every event). A mode's expected tables and columns are those the same config
delivers from the clean world. The configs are the mode's `init` proposal over
the clean world, extended with a table or stream over the waiters and, in
dimensional, one over a tracked property's history; base takes its default.
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.corrupt_runs import run_corrupt
from _support.drip import drip_windows
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink
from recipes._recipe_fixture import DAY

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.exporters.source.init import generate_source_init_config
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.playback.head import open_playback
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.playback.types import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
)
from fabulexa_forge.reader import open_emit, validate

from ._golden_cases import BED_WORLD, CONFORMANCE_SPANNING, FIXTURE_BUILDERS

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    import pyarrow as pa

    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.reader.emit import Emit

_ALL = {"rate": 1.0}

_ERASE_EVERYTHING: list[dict[str, object]] = [
    {"kind": "delete_rows", "target": {"category": "records"}, "amount": _ALL},
    {"kind": "delete_rows", "target": {"category": "membership"}, "amount": _ALL},
    {"kind": "drop_events", "target": {"table": "history"}, "amount": _ALL},
]
"""Every record, every membership row and every event removed."""

_WAITERS_TABLE = "membership__engine__queue__waiters"
_WAITERS = {"kind": "engine__queue", "property": "waiters"}
"""The collection both worlds carry."""

_RECORDS = {"category": "records"}
_MEMBERSHIP = {"category": "membership"}
_HISTORY = {"table": "history"}

_SAMPLING_OPERATIONS: list[dict[str, object]] = [
    {
        "kind": "null_cells",
        "target": {**_RECORDS, "columns": ["prop__*"]},
        "amount": _ALL,
    },
    {
        "kind": "mutate_cells",
        "target": {**_HISTORY, "columns": ["value"]},
        "amount": _ALL,
        "mutation": {"kind": "case", "form": "upper"},
    },
    {
        "kind": "duplicate_rows",
        "target": _RECORDS,
        "amount": _ALL,
    },
    {
        "kind": "insert_rows",
        "target": {"table": "records__engine__queue"},
        "amount": _ALL,
    },
    {
        "kind": "dangle_reference",
        "target": {"table": _WAITERS_TABLE, "columns": ["member__*__id"]},
        "amount": _ALL,
    },
    {
        "kind": "mispoint_reference",
        "target": {"table": _WAITERS_TABLE, "columns": ["member__*__id"]},
        "amount": _ALL,
    },
    {
        "kind": "mistype_reference",
        "target": {"table": _WAITERS_TABLE, "columns": ["member__*__id"]},
        "amount": _ALL,
        "mutation": {"kind": "typo"},
    },
    {
        "kind": "distort_intervals",
        "target": _MEMBERSHIP,
        "amount": _ALL,
        "mode": "left_before_join",
    },
    {
        "kind": "shift_sim_time",
        "target": _HISTORY,
        "amount": _ALL,
        "shift": {"kind": "swap"},
    },
    {"kind": "freeze_series", "target": _HISTORY, "amount": _ALL, "cut": "random"},
    {"kind": "drop_events", "target": _HISTORY, "amount": _ALL},
    {"kind": "delete_rows", "target": _MEMBERSHIP, "amount": _ALL},
]
"""Every operation kind that draws units from rows, each over tables both
worlds carry."""


@dataclass(frozen=True)
class _World:
    """One erased world."""

    name: str
    """A `FIXTURE_BUILDERS` key."""
    clean: Path
    empty: Path
    """The bundle `_ERASE_EVERYTHING` writes from `clean`."""
    unit_kind: str
    """A kind with a tracked `capacity__units`."""
    waiter_fields: tuple[str, str]
    """The waiters' element fields, as a stream names them."""
    window_ns: int
    """The drips' window length: each of three windows has rows of the clean emit."""


_WORLD_FACTS: dict[str, tuple[str, tuple[str, str], int]] = {
    BED_WORLD: ("bed", ("subject", "priority"), DAY),
    CONFORMANCE_SPANNING: ("ward", ("waiter", "eligible"), 10),
}
"""Per world: its unit kind, its waiters' fields, its drip window length."""


@pytest.fixture(scope="module", params=list(_WORLD_FACTS))
def world(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> _World:
    """Each world, clean and erased."""
    name = str(request.param)
    root = tmp_path_factory.mktemp(name)
    clean = root / "clean"
    clean.mkdir()
    FIXTURE_BUILDERS[name](clean)
    empty = run_corrupt(clean, _ERASE_EVERYTHING, root / "empty", 1)
    unit_kind, waiter_fields, window_ns = _WORLD_FACTS[name]
    return _World(name, clean, empty, unit_kind, waiter_fields, window_ns)


# ---------------------------------------------------------------------------
# Configs
# ---------------------------------------------------------------------------


def _proposal(
    world: _World, generate: Callable[[Emit, NoticeSink], str]
) -> dict[str, dict[str, list[object]]]:
    """`generate`'s `init` proposal over the clean world, as parsed YAML."""
    with open_emit(world.clean) as emit:
        proposal: dict[str, dict[str, list[object]]] = yaml.safe_load(
            generate(emit, discard_notice_sink)
        )
    return proposal


def _dimensional(world: _World) -> dict[str, object]:
    """The dimensional proposal, a waiters fact and a unit-history fact."""
    config = _proposal(world, generate_init_config)
    config["dimensional"]["tables"] += [
        {
            "name": "fact_wait",
            "role": "fact",
            "source": {"grain": "membership", **_WAITERS},
            "key": ["queue_id", "join_index"],
            "columns": [
                {"name": "queue_id", "from": "record_id"},
                {"name": "join_index", "from": "join_index"},
            ],
        },
        {
            "name": "fact_units",
            "role": "fact",
            "source": {
                "grain": "history_point",
                "kind": world.unit_kind,
                "property": "capacity__units",
            },
            "key": ["unit_id", "sim_time"],
            "columns": [
                {"name": "unit_id", "from": "record_id"},
                {"name": "sim_time", "from": "sim_time"},
                {"name": "units", "from": "value"},
            ],
        },
    ]
    return dict(config)


def _source(world: _World) -> dict[str, object]:
    """The source proposal and a waiters junction."""
    config = _proposal(world, generate_source_init_config)
    config["source"]["tables"].append({"name": "queue_waiters", "membership": _WAITERS})
    return dict(config)


def _base(world: _World) -> dict[str, object]:
    """The default base export."""
    return {"title": "Test export", "mode": "base"}


_EXPORTS: dict[str, Callable[[_World], dict[str, object]]] = {
    "dimensional": _dimensional,
    "source": _source,
    "base": _base,
}
"""Each export mode's config builder."""


def _state_changes(world: _World) -> dict[str, object]:
    """The streaming proposal: a stream per kind."""
    return dict(_proposal(world, generate_stream_init_config))


def _membership_events(world: _World) -> dict[str, object]:
    """One stream over the waiters."""
    return {
        "content": "membership-events",
        "streams": [
            {
                "name": "waits",
                "membership": _WAITERS,
                "fields": list(world.waiter_fields),
            }
        ],
    }


_STREAMS: dict[str, Callable[[_World], dict[str, object]]] = {
    "state-changes": _state_changes,
    "membership-events": _membership_events,
}
"""Each stream content's config builder."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_config(config: dict[str, object], path: Path) -> Path:
    """Write `config` as YAML to `path`; `path`."""
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _emptied(
    tables: dict[str, tuple[list[str], list[tuple[object, ...]]]],
) -> dict[str, tuple[list[str], list[tuple[object, ...]]]]:
    """`tables` with their columns and no row."""
    return {name: (columns, []) for name, (columns, _) in tables.items()}


def _defects(bundle: Path) -> list[dict[str, object]]:
    """The bundle's `defects.json` records."""
    manifest = json.loads((bundle / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, object]] = manifest["defects"]
    return defects


def _defect_rows(bundle: Path) -> dict[str, Counter[tuple[tuple[str, str], ...]]]:
    """Per table, the row keys (name, text) its defects locate, counted."""
    rows: dict[str, Counter[tuple[tuple[str, str], ...]]] = {}
    for defect in _defects(bundle):
        location = defect["location"]
        assert isinstance(location, dict)
        assert location["kind"] == "row"
        keys = tuple((name, text) for name, text in location["row"]["keys"])
        rows.setdefault(location["table"], Counter())[keys] += 1
    return rows


def _all_atoms(emit: Emit) -> PlaybackSelection:
    """Every kind's records and every collection, with their full sets."""
    tables = emit.sidecar.tables()
    return PlaybackSelection(
        records=tuple(
            RecordAtomSelection(
                kind=str(spec.record_kind), properties=None, record_ids=None
            )
            for spec in tables
            if spec.category == "records"
        ),
        memberships=tuple(
            MembershipAtomSelection(
                owner_kind=str(spec.record_kind),
                property_name=str(spec.property),
                fields=None,
                owner_record_ids=None,
            )
            for spec in tables
            if spec.category == "membership"
        ),
    )


def _play(bundle: Path) -> tuple[int, list[pa.Table]]:
    """The bundle's whole-tape tier-1 play: its event count, and every
    selected atom's snapshot at `slice_at`."""
    with open_emit(bundle) as emit:
        selection = _all_atoms(emit)
        playback = open_playback(emit, selection, None, discard_notice_sink)
        events = sum(1 for _ in playback.events(None, None))
        snapshot = playback.snapshot(emit.sidecar.branches()[0].slice_at)
        tables = [snapshot.record_state(atom.kind) for atom in selection.records]
        tables += [
            snapshot.membership_state(atom.owner_kind, atom.property_name)
            for atom in selection.memberships
        ]
    return events, tables


def _shaped_state(bundle: Path, config: ExportConfig) -> dict[str, pa.Table]:
    """The shape's `state` at the bundle's `slice_at`, by table name."""
    with open_emit(bundle) as emit:
        head = open_shaped_playback(
            emit,
            config,
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            discard_notice_sink,
            supplements=(),
        )
        state = head.state(emit.sidecar.branches()[0].slice_at)
    return {shaped.name: shaped.table for shaped in state}


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def test_erasing_every_row_exits_zero(world: _World, tmp_path: Path) -> None:
    """The three operations through the CLI exit 0 and write the bundle."""
    config = _write_config(
        {"seed": 1, "operations": _ERASE_EVERYTHING}, tmp_path / "corrupt.yaml"
    )
    out = tmp_path / "out"

    rc = main(["corrupt", str(world.clean), "--config", str(config), "--out", str(out)])

    assert rc == 0
    assert (out / "defects.json").read_bytes() == (
        world.empty / "defects.json"
    ).read_bytes()


def test_bundle_keeps_every_table_and_column_with_no_row(world: _World) -> None:
    """The sidecar and the database list the source's tables and columns, and
    no table has a row."""
    with open_emit(world.clean) as emit:
        source = {spec.name: spec.columns for spec in emit.sidecar.tables()}
    with open_emit(world.empty) as emit:
        specs = emit.sidecar.tables()
        counts = {
            spec.name: emit.query(
                f"SELECT count(*) FROM {quote_identifier(spec.name)}", ()
            )
            for spec in specs
        }

    assert {spec.name: spec.columns for spec in specs} == source
    assert {spec.name: spec.rows for spec in specs} == dict.fromkeys(source, 0)
    assert counts == dict.fromkeys(source, [(0,)])


def test_defects_equal_the_removed_rows_one_for_one(world: _World) -> None:
    """Each source row is located by exactly one defect, and no defect
    locates anything else."""
    located = _defect_rows(world.empty)
    removed: dict[str, Counter[tuple[tuple[str, str], ...]]] = {}
    with open_emit(world.clean) as emit:
        for spec in emit.sidecar.tables():
            if spec.rows == 0:
                continue
            key_names = [name for name, _ in next(iter(located[spec.name]))]
            keys = ", ".join(
                f"CAST({quote_identifier(name)} AS VARCHAR)" for name in key_names
            )
            rows = emit.query(f"SELECT {keys} FROM {quote_identifier(spec.name)}", ())
            removed[spec.name] = Counter(
                tuple(zip(key_names, map(str, row), strict=True)) for row in rows
            )

    assert located == removed
    assert all(count == 1 for rows in removed.values() for count in rows.values())


def test_manifest_covers_validates_failures(world: _World) -> None:
    """Every check `validate` fails on the bundle is some defect's impact;
    C8 holds."""
    with open_emit(world.empty) as emit:
        report = validate(emit)
    failing = {result.check for result in report.results if not result.passed}
    declared: set[str] = set()
    for defect in _defects(world.empty):
        impact = defect["impact"]
        assert isinstance(impact, list)
        declared.update(impact)

    assert failing <= declared
    assert "C8" not in failing


# ---------------------------------------------------------------------------
# Every mode
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", list(_EXPORTS))
def test_export_delivers_every_table_empty(
    mode: str, world: _World, tmp_path: Path
) -> None:
    """`export` exits 0 with the clean world's tables and columns, no row."""
    config = _write_config(_EXPORTS[mode](world), tmp_path / "config.yaml")
    for name, bundle in (("clean", world.clean), ("empty", world.empty)):
        out = tmp_path / f"{name}.duckdb"
        assert (
            main(["export", str(bundle), str(config), str(out), "--fmt", "duckdb"]) == 0
        )

    clean = canonical_tables(tmp_path / "clean.duckdb")
    assert all(rows for _, rows in clean.values())
    assert canonical_tables(tmp_path / "empty.duckdb") == _emptied(clean)


@pytest.mark.parametrize("content", list(_STREAMS))
def test_stream_declares_every_topic_with_no_event(
    content: str, world: _World, tmp_path: Path
) -> None:
    """`stream` exits 0 and writes the clean world's topic files, each empty."""
    config = _write_config(_STREAMS[content](world), tmp_path / "config.yaml")
    topics: dict[str, dict[str, str]] = {}
    for name, bundle in (("clean", world.clean), ("empty", world.empty)):
        out = tmp_path / name
        out.mkdir()
        args = ["--fmt", "jsonl", "--sink", "file", "--out", str(out)]
        assert main(["stream", str(bundle), str(config), *args]) == 0
        topics[name] = {
            path.name: path.read_text(encoding="utf-8") for path in out.iterdir()
        }

    assert all(topics["clean"].values())
    assert topics["empty"] == dict.fromkeys(topics["clean"], "")


@pytest.mark.parametrize("mode", list(_EXPORTS))
def test_three_drip_windows_deliver_every_table_empty(
    mode: str, world: _World, tmp_path: Path
) -> None:
    """After each of three windows the warehouse holds the clean drip's tables
    and columns, no row."""
    config = ExportConfig.model_validate(_EXPORTS[mode](world))

    clean, empty = (
        drip_windows(
            bundle,
            config,
            tmp_path / f"{name}.duckdb",
            world.window_ns,
            discard_notice_sink,
        )
        for name, bundle in (("clean", world.clean), ("empty", world.empty))
    )

    assert any(rows for _, rows in clean[0].values())
    assert clean[0] != clean[1] != clean[2]
    assert empty == [_emptied(tables) for tables in clean]


def test_whole_tape_play_has_no_event_and_empty_snapshots(world: _World) -> None:
    """Tier-1 playback of every atom plays nothing; each snapshot table has
    the clean world's schema and no row."""
    clean_events, clean_tables = _play(world.clean)
    events, tables = _play(world.empty)

    assert clean_events > 0
    assert events == 0
    assert [table.schema for table in tables] == [
        table.schema for table in clean_tables
    ]
    assert [table.num_rows for table in tables] == [0] * len(clean_tables)


@pytest.mark.parametrize("mode", ["dimensional", "source"])
def test_shaped_state_delivers_every_table_empty(mode: str, world: _World) -> None:
    """Shaped `state` at the tape's end has the clean world's tables and
    schemas, no row."""
    config = ExportConfig.model_validate(_EXPORTS[mode](world))

    clean = _shaped_state(world.clean, config)
    empty = _shaped_state(world.empty, config)

    assert any(table.num_rows for table in clean.values())
    assert {name: table.schema for name, table in empty.items()} == {
        name: table.schema for name, table in clean.items()
    }
    assert all(table.num_rows == 0 for table in empty.values())


# ---------------------------------------------------------------------------
# Corrupting the empty bundle
# ---------------------------------------------------------------------------


def test_sampling_operations_cover_every_kind_but_schema_drift() -> None:
    """Every registered operation kind samples rows but `schema_drift`, which
    edits a table's columns."""
    kinds = {operation["kind"] for operation in _SAMPLING_OPERATIONS}
    assert kinds == CORRUPTER_REGISTRY.keys() - {"schema_drift"}


@pytest.mark.parametrize(
    "operation", _SAMPLING_OPERATIONS, ids=lambda operation: operation["kind"]
)
def test_sampling_operation_on_the_empty_bundle_declares_nothing(
    operation: dict[str, object], world: _World, tmp_path: Path
) -> None:
    """The operation declares defects on the clean world and none on the empty
    bundle, whose tables stay empty."""
    assert _defects(run_corrupt(world.clean, [operation], tmp_path / "clean", 1))

    again = run_corrupt(world.empty, [operation], tmp_path / "again", 1)

    assert _defects(again) == []
    with open_emit(again) as emit:
        assert all(spec.rows == 0 for spec in emit.sidecar.tables())
