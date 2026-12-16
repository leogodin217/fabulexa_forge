"""The fold-identity goldens: `build_row_state_events_sql`'s ordered output on
the three shared fixture worlds equals the rows captured before the fold moved
to row grain (claim 37; `golden/fold_identity/<world>/`).

The worlds are the recipe tests' bed world, the clean spanning fixture and a
small `write_wide_fold_emit` emit. Every kind of each runs under two
projections, `empty` (no after-image property) and `full` (the kind's property
list), each with the kind's full history-tracked list as its change scope.
Both lists are written out below as they stand at the capture, not read from
the sidecar, so a property a world gains later does not move a golden.

The goldens predate the fold's `tie_ordinal` column (after `op`) and stay as
captured: every fold row's `tie_ordinal` is 1 (Claim 2, S4: no conformant row
is a same-instant sub-event, on all three worlds), and the rows with that
column removed equal the golden. Under `with_row_ordinal=False` they equal
each golden; under `True` they equal the golden plus a last `row_ordinal`
column, 1 on every row (claim 59's second half: no conformant row is
numbered).

A golden file holds one JSON array per fold row, in the fold's order, each
followed by a newline. Regenerating a golden is explicit and never passes: see
`_support.golden`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pytest
from _support.golden import assert_matches_golden
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.derivations.row_state_events import (
    ROW_STATE_EVENT_COLUMNS,
    TIE_ORDINAL_COLUMN,
    build_row_state_events_sql,
)
from fabulexa_forge.reader.emit import open_emit

from ._fold_emits import write_wide_fold_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

FOLD_IDENTITY_GOLDEN_DIR = Path(__file__).parent / "golden" / "fold_identity"
"""Where the fold-output goldens live, one directory per world."""

_WIDE_KIND = "host"


class KindScopes(NamedTuple):
    """One kind's property list and its history-tracked subset (bare names)."""

    properties: tuple[str, ...]
    tracked: tuple[str, ...]


def _write_spanning(dest: Path) -> None:
    """The clean spanning fixture."""
    write_spanning(dest, None)


def _write_wide(dest: Path) -> None:
    """A small wide emit: 8 hosts, 4 tracked properties, 3 changes each."""
    write_wide_fold_emit(
        dest,
        kind=_WIDE_KIND,
        records=8,
        tracked_count=4,
        changes_per_property=3,
        seed=37,
    )


WORLDS: dict[str, Callable[[Path], None]] = {
    "bed": build_recipe_emit,
    "spanning": _write_spanning,
    "wide": _write_wide,
}
"""World name -> its emit writer."""

_BED_CAPACITY = (
    "capacity__units",
    "capacity__allocated",
    "capacity__retiring",
    "capacity__queue",
)
_BED_CAPACITY_TRACKED = ("capacity__units", "capacity__queue")

KIND_SCOPES: dict[str, dict[str, KindScopes]] = {
    "bed": {
        "admission": KindScopes(("ward",), ()),
        "bed": KindScopes((*_BED_CAPACITY, "ward"), _BED_CAPACITY_TRACKED),
        "doctor": KindScopes(("name",), ()),
        "engine__queue": KindScopes(("serves",), ()),
        "patient": KindScopes(
            (
                "status",
                "name",
                "dob",
                "doctor_id",
                "primary_staff_id",
                "backup_staff_id",
            ),
            ("status",),
        ),
        "staff": KindScopes(("name", "staff_type"), ()),
        "team": KindScopes(
            (*_BED_CAPACITY, "name", "team_type", "status", "shift"),
            (*_BED_CAPACITY_TRACKED, "status", "shift"),
        ),
    },
    "spanning": {
        "courier": KindScopes(
            (
                "capacity__units",
                "capacity__allocated",
                "capacity__retiring",
                "capacity__queue",
                "name",
            ),
            ("capacity__units", "capacity__allocated", "capacity__queue"),
        ),
        "customer": KindScopes(
            ("state__loyalty", "run__loyalty", "entered__loyalty", "segment"),
            ("state__loyalty", "run__loyalty"),
        ),
        "depot": KindScopes(
            (
                "booking__slot_interval",
                "booking__horizon",
                "booking__min_lead",
                "booking__discipline",
                "booking__window",
                "booking__next_opening",
                "booking__retiring",
                "name",
            ),
            ("booking__next_opening",),
        ),
        "engine__decision": KindScopes(("lifecycle", "run", "subject"), ()),
        "engine__pairing": KindScopes((), ()),
        "engine__queue": KindScopes(("courier", "head"), ("head",)),
        "order": KindScopes(
            (
                "state__fulfilment",
                "run__fulfilment",
                "entered__fulfilment",
                "customer",
                "courier",
            ),
            ("state__fulfilment", "run__fulfilment"),
        ),
        "parcel": KindScopes(("shipment",), ()),
    },
    "wide": {
        _WIDE_KIND: KindScopes(
            ("p00", "p01", "p02", "p03"), ("p00", "p01", "p02", "p03")
        ),
    },
}
"""World -> kind -> its scopes, as they stand at the capture."""

PROJECTIONS = ("empty", "full")
"""`empty` projects no property; `full` projects the kind's property list."""


def projected(scopes: KindScopes, projection: str) -> frozenset[str]:
    """The after-image properties `projection` selects from `scopes`."""
    return frozenset(scopes.properties if projection == "full" else ())


def fold_cases() -> list[tuple[str, str, str]]:
    """Every (world, kind, projection) the goldens cover."""
    return [
        (world, kind, projection)
        for world, kinds in KIND_SCOPES.items()
        for kind in kinds
        for projection in PROJECTIONS
    ]


def canonical_rows(rows: Sequence[Sequence[Any]]) -> bytes:
    """`rows` as one JSON array per line, each line newline-terminated."""
    return "".join(f"{json.dumps(list(row))}\n" for row in rows).encode()


_TIE = ROW_STATE_EVENT_COLUMNS.index(TIE_ORDINAL_COLUMN)


def untied_rows(rows: Sequence[Sequence[Any]]) -> list[tuple[Any, ...]]:
    """`rows` without their `tie_ordinal` column, asserting it is 1 on every
    row (Claim 2, S4): the shape the goldens were captured in."""
    assert {row[_TIE] for row in rows} <= {1}
    return [(*row[:_TIE], *row[_TIE + 1 :]) for row in rows]


def fold_rows(
    emit_dir: Path,
    kind: str,
    properties: frozenset[str],
    change_scope: frozenset[str],
    *,
    with_row_ordinal: bool,
) -> list[tuple[Any, ...]]:
    """The ordered fold of `kind` on the emit's sole branch."""
    with open_emit(emit_dir) as emit:
        (branch,) = emit.sidecar.branches()
        sql = build_row_state_events_sql(
            emit.sidecar,
            branch.fork_path,
            kind,
            properties,
            change_scope,
            ordered=True,
            with_row_ordinal=with_row_ordinal,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        return emit.query(sql, ())


@pytest.fixture(scope="module")
def world_dirs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Every world's emit, written once for the module."""
    dirs: dict[str, Path] = {}
    for world, write in WORLDS.items():
        dest = tmp_path_factory.mktemp(f"fold_identity_{world}")
        write(dest)
        dirs[world] = dest
    return dirs


def test_world_kinds_are_all_covered(world_dirs: dict[str, Path]) -> None:
    """Each world's written-out kinds are exactly its sidecar's record kinds."""
    for world, emit_dir in world_dirs.items():
        with open_emit(emit_dir) as emit:
            assert set(emit.sidecar.record_kinds()) == set(KIND_SCOPES[world]), world


@pytest.mark.parametrize(("world", "kind", "projection"), fold_cases())
def test_fold_output_matches_golden(
    world: str, kind: str, projection: str, world_dirs: dict[str, Path]
) -> None:
    """The fold's ordered rows under the projection, with the kind's tracked
    list as change scope, are tie_ordinal 1 and otherwise equal its golden."""
    scopes = KIND_SCOPES[world][kind]
    rows = fold_rows(
        world_dirs[world],
        kind,
        projected(scopes, projection),
        frozenset(scopes.tracked),
        with_row_ordinal=False,
    )
    assert_matches_golden(
        FOLD_IDENTITY_GOLDEN_DIR / world / f"{kind}__{projection}.jsonl",
        canonical_rows(untied_rows(rows)),
    )


@pytest.mark.parametrize(("world", "kind", "projection"), fold_cases())
def test_fold_with_row_ordinal_is_golden_plus_ordinal_one(
    world: str, kind: str, projection: str, world_dirs: dict[str, Path]
) -> None:
    """Under `with_row_ordinal=True` the fold's rows are its golden's rows,
    each with `tie_ordinal` 1 after `op` and a last `row_ordinal` of 1."""
    scopes = KIND_SCOPES[world][kind]
    rows = fold_rows(
        world_dirs[world],
        kind,
        projected(scopes, projection),
        frozenset(scopes.tracked),
        with_row_ordinal=True,
    )
    golden = FOLD_IDENTITY_GOLDEN_DIR / world / f"{kind}__{projection}.jsonl"
    assert canonical_rows(untied_rows([row[:-1] for row in rows])) == (
        golden.read_bytes()
    )
    assert {row[-1] for row in rows} <= {1}
