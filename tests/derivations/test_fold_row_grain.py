"""The row-state-events fold at records-row grain (Decision 19; claims 38, 39, 59).

The bed world duplicated by `corrupt_emit` (`duplicate_rows`, `where:
{record_id: ...}`, count 1) three ways: `t001` exact, `t001` with a `typo`
mutation on `prop__name` (the conflicting copy), and `a002` (the deactivated
admission). A record with n rows yields n·(1 + U + D) events under every
projection (claim 38); each copy's events read its own row's current values
(claim 39); the ordinal's `row_number` window reads only the rows of a
repeated record_id, and the carry's tie-rank window only the change scope's
tracked history rows, measured by DuckDB's profiled operator cardinality on
one thread (claim 59, decision 4; the tie rank, the design doc's Decision 12).

`build_bed_worlds` and `typo_name` are shared with the source and streaming
tests of the same duplicated worlds.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING, Any

import duckdb
import pytest
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.derivations.properties import partition_properties
from fabulexa_forge.derivations.row_state_events import (
    build_row_state_events_sql,
    fold_row_column_names,
)
from fabulexa_forge.reader.emit import open_emit

from ._fold_emits import write_wide_fold_emit
from .test_fold_identity import fold_rows

if TYPE_CHECKING:
    from pathlib import Path

DUPLICATED_TEAM = "t001"
"""The team record the `exact` and `typo` worlds duplicate."""

TEAM_NAME = "Alpha"
"""`t001`'s `prop__name` in the clean bed world."""

TEAM_SCOPE = frozenset({"status", "shift"})
"""The `team` change scope every claim-38 count runs under."""

_DEACTIVATED_ADMISSION = "a002"

_TEAM_PROJECTIONS: tuple[tuple[str, ...], ...] = (
    ("name",),
    (),
    ("status", "shift"),
    ("name", "status"),
)
_ADMISSION_PROJECTIONS: tuple[tuple[str, ...], ...] = ((), ("ward",))

_WIDE_KIND = "host"
_WIDE_RECORDS = 2000


def duplicate_config(table: str, record_id: str, *, typo: bool) -> CorruptConfig:
    """One `duplicate_rows` of `record_id` in `table` (count 1), with a
    `typo` on the copy's `prop__name` when `typo`."""
    target: dict[str, Any] = {"table": table, "where": {"record_id": record_id}}
    operation: dict[str, Any] = {
        "kind": "duplicate_rows",
        "target": target,
        "amount": {"count": 1},
    }
    if typo:
        target["columns"] = ["prop__name"]
        operation["mutation"] = {"kind": "typo"}
    return CorruptConfig.model_validate({"seed": 7, "operations": [operation]})


def build_bed_worlds(root: Path) -> dict[str, Path]:
    """The clean bed world under `root/clean` and its three duplicated bundles.

    Args:
        root: An existing, empty directory.

    Returns:
        World name -> emit directory: `clean`, `exact` (`t001` duplicated),
        `typo` (`t001` duplicated with a `prop__name` typo) and `deactivated`
        (`a002` duplicated).
    """
    clean = root / "clean"
    clean.mkdir()
    build_recipe_emit(clean)
    configs = {
        "exact": duplicate_config("records__team", DUPLICATED_TEAM, typo=False),
        "typo": duplicate_config("records__team", DUPLICATED_TEAM, typo=True),
        "deactivated": duplicate_config(
            "records__admission", _DEACTIVATED_ADMISSION, typo=False
        ),
    }
    worlds = {"clean": clean}
    for name, config in configs.items():
        with open_emit(clean) as emit:
            corrupt_emit(emit, config, root / name)
        worlds[name] = root / name
    return worlds


def typo_name(emit_dir: Path) -> str:
    """The typo'd copy's `prop__name`: the `t001` value the clean world lacks."""
    with open_emit(emit_dir) as emit:
        rows = emit.query(
            'SELECT "prop__name" FROM "records__team" WHERE "record_id" = ?',
            (DUPLICATED_TEAM,),
        )
    (typo,) = {str(row[0]) for row in rows} - {TEAM_NAME}
    return typo


def fold_sql(
    emit_dir: Path, kind: str, properties: frozenset[str], scope: frozenset[str]
) -> str:
    """The ordered fold text of `kind` on the emit's sole branch, with its
    row ordinal."""
    with open_emit(emit_dir) as emit:
        (branch,) = emit.sidecar.branches()
        return build_row_state_events_sql(
            emit.sidecar,
            branch.fork_path,
            kind,
            properties,
            scope,
            ordered=True,
            with_row_ordinal=True,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )


def column_index(
    emit_dir: Path, kind: str, properties: frozenset[str]
) -> dict[str, int]:
    """The fold row's column name -> position (`row_ordinal` excluded)."""
    with open_emit(emit_dir) as emit:
        names = fold_row_column_names(emit.sidecar, kind, properties, ())
    return {name: i for i, name in enumerate(names)}


def record_ops(
    emit_dir: Path,
    kind: str,
    record_id: str,
    properties: frozenset[str],
    scope: frozenset[str],
) -> Counter[str]:
    """The fold's `op` count for `record_id`."""
    op = column_index(emit_dir, kind, properties)["op"]
    rows = fold_rows(emit_dir, kind, properties, scope, with_row_ordinal=False)
    return Counter(str(row[op]) for row in rows if row[0] == record_id)


_TIE_RANK_PARTITION = "PARTITION BY record_id, property, sim_time"
"""How the profile prints the carry's tie-rank window's partition."""


def row_number_cardinalities(
    emit_dir: Path, sql: str, profile: Path
) -> dict[str, list[int]]:
    """`sql` profiled on one thread: each `ROW_NUMBER` window operator's
    cardinality in the profile tree's order, keyed `tie_rank` (the carry's
    window over a series' rows at one instant) or `ordinal` (every other)."""
    conn = duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True)
    try:
        conn.execute("SET threads = 1")
        conn.execute("PRAGMA enable_profiling = 'json'")
        conn.execute(f"SET profiling_output = '{profile}'")
        conn.execute(sql).fetchall()
    finally:
        conn.close()
    found: dict[str, list[int]] = {"tie_rank": [], "ordinal": []}
    stack = [json.loads(profile.read_text())]
    while stack:
        node = stack.pop()
        projections = str(node.get("extra_info", {}).get("Projections", ""))
        if node.get("operator_name") == "WINDOW" and "ROW_NUMBER()" in projections:
            window = "tie_rank" if _TIE_RANK_PARTITION in projections else "ordinal"
            found[window].append(int(node["operator_cardinality"]))
        stack.extend(node.get("children", []))
    return found


def tracked_history_rows(emit_dir: Path, kind: str, scope: frozenset[str]) -> int:
    """The number of `kind`'s history rows of `scope`'s tracked properties."""
    with open_emit(emit_dir) as emit:
        tracked, _ = partition_properties(emit.sidecar, kind, scope)
        ((count,),) = emit.query(
            'SELECT count(*) FROM "history" WHERE "kind" = ?'
            ' AND list_contains(?, "property")',
            (kind, tracked),
        )
    assert isinstance(count, int)
    return count


@pytest.fixture(scope="module")
def worlds(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean bed world and its three duplicated bundles."""
    return build_bed_worlds(tmp_path_factory.mktemp("fold_row_grain"))


@pytest.mark.parametrize("world", ["exact", "typo"])
@pytest.mark.parametrize("projection", _TEAM_PROJECTIONS, ids=str)
def test_duplicated_team_gives_two_creates_and_four_updates(
    world: str, projection: tuple[str, ...], worlds: dict[str, Path]
) -> None:
    """Claim 38: `t001` twice gives 2 `c` and 4 `u` under every projection,
    against 1 and 2 in the clean world."""
    properties = frozenset(projection)
    clean = record_ops(worlds["clean"], "team", DUPLICATED_TEAM, properties, TEAM_SCOPE)
    duplicated = record_ops(
        worlds[world], "team", DUPLICATED_TEAM, properties, TEAM_SCOPE
    )
    assert clean == Counter({"c": 1, "u": 2})
    assert duplicated == Counter({"c": 2, "u": 4})


@pytest.mark.parametrize("projection", _ADMISSION_PROJECTIONS, ids=str)
def test_duplicated_deactivated_admission_gives_two_deletes(
    projection: tuple[str, ...], worlds: dict[str, Path]
) -> None:
    """Claim 38: `a002` twice gives 2 `c` and 2 `d`."""
    ops = record_ops(
        worlds["deactivated"],
        "admission",
        _DEACTIVATED_ADMISSION,
        frozenset(projection),
        frozenset(),
    )
    assert ops == Counter({"c": 2, "d": 2})


def test_each_copy_reads_its_own_name(worlds: dict[str, Path]) -> None:
    """Claim 39: on the typo'd copy every `t001` event's `name` after-image is
    its own row's value — one copy's events read `Alpha`, the other's the
    typo."""
    properties = frozenset({"name"})
    name = column_index(worlds["typo"], "team", properties)["prop__name"]
    rows = fold_rows(
        worlds["typo"], "team", properties, TEAM_SCOPE, with_row_ordinal=True
    )
    by_copy: dict[int, set[str]] = {}
    for row in rows:
        if row[0] == DUPLICATED_TEAM:
            by_copy.setdefault(row[-1], set()).add(row[name])
    assert sorted(by_copy) == [1, 2]
    assert sorted(by_copy.values(), key=sorted) == sorted(
        [{TEAM_NAME}, {typo_name(worlds["typo"])}], key=sorted
    )


@pytest.mark.parametrize("world", ["exact", "typo", "deactivated"])
def test_repeat_runs_give_identical_rows(world: str, worlds: dict[str, Path]) -> None:
    """The fold of a duplicated world is deterministic. Compared as a
    multiset: the declared order ties a record's copies (Decision 19)."""
    kind = "admission" if world == "deactivated" else "team"
    properties = frozenset({"ward"} if world == "deactivated" else {"name", "status"})
    scope = frozenset() if world == "deactivated" else TEAM_SCOPE
    first = fold_rows(worlds[world], kind, properties, scope, with_row_ordinal=True)
    second = fold_rows(worlds[world], kind, properties, scope, with_row_ordinal=True)
    assert sorted(first, key=repr) == sorted(second, key=repr)


def test_ordinal_window_reads_only_repeated_rows(
    worlds: dict[str, Path], tmp_path: Path
) -> None:
    """Claim 59: profiled on one thread, every spine
    ordinal `row_number` window reports cardinality 0 on the clean bed world
    and on a 2,000-record wide emit, and 2 on the `t001` copy; the carry's
    tie-rank window reads exactly the change scope's tracked history rows (the
    design doc's Decision 12: a window over the same `history` rows the carry
    reads); there is no other `ROW_NUMBER` window."""
    wide = tmp_path / "wide"
    wide.mkdir()
    wide_names = write_wide_fold_emit(
        wide,
        kind=_WIDE_KIND,
        records=_WIDE_RECORDS,
        tracked_count=4,
        changes_per_property=3,
        seed=59,
    )
    cases = [
        (worlds["clean"], "team", TEAM_SCOPE, 0),
        (wide, _WIDE_KIND, wide_names, 0),
        (worlds["exact"], "team", TEAM_SCOPE, 2),
    ]
    for emit_dir, kind, scope, want in cases:
        found = row_number_cardinalities(
            emit_dir,
            fold_sql(emit_dir, kind, scope, scope),
            tmp_path / f"{emit_dir.name}.profile.json",
        )
        assert found["ordinal"], f"no ordinal window in the profile of {emit_dir}"
        assert found["ordinal"] == [want] * len(found["ordinal"]), emit_dir
        assert found["tie_rank"] == [tracked_history_rows(emit_dir, kind, scope)], (
            emit_dir
        )
