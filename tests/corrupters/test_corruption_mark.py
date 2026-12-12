"""Tests for what a corrupt run writes about itself into `base.json`: the
`forge_corruption` marks (claim 47) and the recomputed `row_census` (claim 36)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.spanning import write_spanning
from reader._fixtures_build import build_history_series, build_spanning
from recipes._recipe_fixture import build_recipe_emit

from corrupters._intervals import build_interval_timelines
from fabulexa_forge.config.models import (
    Amount,
    CorruptConfig,
    DeleteRows,
    DropEvents,
    DuplicateRows,
    MutateCells,
    MutationTypo,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader import CorruptionMark, SidecarStructureError
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.config.models import CorruptOperation

_TYPO_CONFIG = CorruptConfig(
    seed=1,
    operations=[
        MutateCells(
            kind="mutate_cells",
            target=Target(table="records__patient", columns=["prop__name"]),
            amount=Amount(rate=1.0),
            mutation=MutationTypo(kind="typo"),
        )
    ],
)
"""A typo on an author column of the bed world: impact `none`, so its output
passes `corrupt`'s source gate and can be corrupted again."""


def _bed_world(tmp_path: Path) -> Path:
    """Build the bed world into `tmp_path/src`."""
    dest = tmp_path / "src"
    dest.mkdir()
    build_recipe_emit(dest)
    return dest


def _corrupt(source: Path, config: CorruptConfig, out_dir: Path) -> None:
    """Run `corrupt_emit` over `source` into `out_dir`."""
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out_dir)


def _load(path: Path) -> dict[str, object]:
    """A JSON file's object."""
    loaded: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def _rewrite_sidecar(emit_dir: Path, member: str, value: object) -> None:
    """Set one top-level `base.json` member, in the writer's formatting."""
    sidecar = _load(emit_dir / "base.json")
    sidecar[member] = value
    (emit_dir / "base.json").write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def _mark_of(defects_json: Path) -> CorruptionMark:
    """The mark a run's `defects.json` provenance names, for a run that
    orphans nothing (its entry records `orphan_keys: []`)."""
    defects = _load(defects_json)
    code_version = defects["code_version"]
    fingerprint = defects["config_fingerprint"]
    assert isinstance(code_version, str)
    assert isinstance(fingerprint, str)
    return CorruptionMark(code_version, fingerprint, ())


def _marks_of(emit_dir: Path) -> tuple[CorruptionMark, ...]:
    """The marks the reader reads from an emit."""
    with open_emit(emit_dir) as emit:
        return emit.sidecar.forge_corruption


def test_corrupt_run_writes_one_mark_equal_to_its_manifest(tmp_path: Path) -> None:
    """Claim 47: a corrupt run of an unmarked bundle writes one mark whose
    code_version and config_fingerprint equal its defects.json's."""
    out_dir = tmp_path / "once"
    _corrupt(_bed_world(tmp_path), _TYPO_CONFIG, out_dir)

    assert _marks_of(out_dir) == (_mark_of(out_dir / "defects.json"),)


def test_corrupting_a_marked_bundle_appends(tmp_path: Path) -> None:
    """Claim 47: corrupting that output again writes two marks, oldest first;
    the first is unchanged and the second equals the second run's manifest."""
    once = tmp_path / "once"
    twice = tmp_path / "twice"
    _corrupt(_bed_world(tmp_path), _TYPO_CONFIG, once)
    second_config = CorruptConfig(seed=2, operations=_TYPO_CONFIG.operations)
    _corrupt(once, second_config, twice)

    assert _marks_of(twice) == (
        _mark_of(once / "defects.json"),
        _mark_of(twice / "defects.json"),
    )
    assert _marks_of(twice)[0] != _marks_of(twice)[1]


_CARRIED_ENTRY: dict[str, object] = {
    "code_version": "0.0.9",
    "config_fingerprint": "c" * 64,
    "orphan_keys": [
        {"kind": "doctor", "record_id": "d_gone", "record_index": 41},
        {"kind": "patient", "record_id": "p_gone", "record_index": 7},
    ],
}
"""A hand-made earlier run's entry recording two orphans of the bed world."""


@pytest.mark.parametrize(
    "entry",
    [
        _CARRIED_ENTRY,
        {**_CARRIED_ENTRY, "orphan_keys": []},
        {"code_version": "0.0.9", "config_fingerprint": "c" * 64},
    ],
    ids=["with-keys", "empty", "without-member"],
)
def test_chained_run_carries_the_earlier_entry_unchanged(
    tmp_path: Path, entry: dict[str, object]
) -> None:
    """A corrupt run over a marked source writes the source's entry first,
    exactly as it was written: its orphan_keys carried, `[]` kept, and an
    absent member kept absent."""
    source = _bed_world(tmp_path)
    _rewrite_sidecar(source, "forge_corruption", [entry])
    out_dir = tmp_path / "out"
    _corrupt(source, _TYPO_CONFIG, out_dir)

    written = _load(out_dir / "base.json")["forge_corruption"]
    assert isinstance(written, list)
    assert len(written) == 2
    assert written[0] == entry


@pytest.mark.parametrize(
    "build",
    [
        build_spanning,
        lambda dest: write_spanning(dest, None),
        build_recipe_emit,
        build_history_series,
        build_interval_timelines,
    ],
    ids=["spanning", "conformance-spanning", "bed", "history_series", "intervals"],
)
def test_uncorrupted_fixtures_are_unmarked(
    tmp_path: Path, build: Callable[[Path], None]
) -> None:
    """No fixture builder's emit carries a mark."""
    dest = tmp_path / "emit"
    dest.mkdir()
    build(dest)
    assert _marks_of(dest) == ()


def test_malformed_source_member_refuses_before_any_work(tmp_path: Path) -> None:
    """A source whose forge_corruption member is malformed refuses with
    SidecarStructureError, and out_dir is never created."""
    source = _bed_world(tmp_path)
    _rewrite_sidecar(source, "forge_corruption", [{"code_version": "0.1.0"}])
    out_dir = tmp_path / "out"

    with pytest.raises(SidecarStructureError, match="forge_corruption entry 0"):
        _corrupt(source, _TYPO_CONFIG, out_dir)
    assert not out_dir.exists()


# ---------------------------------------------------------------------------
# Claim 36: the census describes the file it sits in
# ---------------------------------------------------------------------------


def _recount(emit_dir: Path, fork_path: str) -> dict[str, object]:
    """The contract's `row_census` derivation over an emit's `run.duckdb`,
    computed independently of the writer: each table's rows; per
    `(kind, property)` the history rows and distinct record_ids, observed
    series only."""
    conn = duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True)
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables"
            ).fetchall()
        ]
        table_rows: dict[str, int] = {}
        for table in tables:
            counted = conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()
            assert counted is not None
            table_rows[table] = counted[0]
        series: dict[str, dict[str, dict[str, int]]] = {}
        for kind, prop, rows, records in conn.execute(
            "SELECT kind, property, count(*), count(DISTINCT record_id)"
            " FROM history GROUP BY kind, property"
        ).fetchall():
            series.setdefault(kind, {})[prop] = {"records": records, "rows": rows}
    finally:
        conn.close()
    return {fork_path: {"history_series": series, "table_rows": table_rows}}


def _assert_keys_sorted(value: object) -> None:
    """Every object in `value` has its keys in sorted order."""
    if isinstance(value, dict):
        assert list(value) == sorted(value)
        for inner in value.values():
            _assert_keys_sorted(inner)


def _census_bed_world(tmp_path: Path) -> Path:
    """The bed world (a `write_emit` emit) carrying its own correct
    `row_census`, recounted from its rows and written into its base.json."""
    source = _bed_world(tmp_path)
    _rewrite_sidecar(source, "row_census", _recount(source, "trunk"))
    with open_emit(source) as emit:
        assert emit.sidecar.row_census is not None
    return source


_CENSUS_OPERATIONS: dict[str, CorruptOperation] = {
    "duplicate_rows": DuplicateRows(
        kind="duplicate_rows",
        target=Target(table="records__doctor"),
        amount=Amount(count=1),
    ),
    "delete_rows": DeleteRows(
        kind="delete_rows",
        target=Target(table="records__doctor"),
        amount=Amount(count=1),
    ),
    "drop_events": DropEvents(
        kind="drop_events",
        target=Target(table="history", where={"kind": "team", "property": "shift"}),
        amount=Amount(rate=1.0),
    ),
}


@pytest.mark.parametrize("operation", sorted(_CENSUS_OPERATIONS))
def test_written_census_equals_a_recount_of_the_written_rows(
    tmp_path: Path, operation: str
) -> None:
    """Claim 36: after each row-count-changing operation the output's
    row_census equals a recount of the output run.duckdb, keys sorted at every
    level, and differs from the source's (the rows moved)."""
    source = _census_bed_world(tmp_path)
    out_dir = tmp_path / "out"
    config = CorruptConfig(seed=1, operations=[_CENSUS_OPERATIONS[operation]])
    _corrupt(source, config, out_dir)

    written = _load(out_dir / "base.json")
    assert written["row_census"] == _recount(out_dir, "trunk")
    assert written["row_census"] != _load(source / "base.json")["row_census"]
    _assert_keys_sorted(written["row_census"])


def test_series_emptied_by_drop_events_is_absent(tmp_path: Path) -> None:
    """Claim 36: a history series every row of which is dropped has no entry
    in the written census (absence means zero rows)."""
    source = _census_bed_world(tmp_path)
    source_census = _load(source / "base.json")["row_census"]
    assert isinstance(source_census, dict)
    assert "shift" in source_census["trunk"]["history_series"]["team"]
    out_dir = tmp_path / "out"
    config = CorruptConfig(seed=1, operations=[_CENSUS_OPERATIONS["drop_events"]])
    _corrupt(source, config, out_dir)

    written = _load(out_dir / "base.json")["row_census"]
    assert isinstance(written, dict)
    assert "shift" not in written["trunk"]["history_series"]["team"]
    assert "status" in written["trunk"]["history_series"]["team"]


def test_source_without_census_writes_none(tmp_path: Path) -> None:
    """Claim 36: a source carrying no row_census yields an output carrying none."""
    out_dir = tmp_path / "out"
    _corrupt(_bed_world(tmp_path), _TYPO_CONFIG, out_dir)

    assert "row_census" not in _load(out_dir / "base.json")
