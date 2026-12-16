"""The copy rank of a repeated record_id's records rows (derivations.md).

`build_copy_rank_sql` run on spanning variants whose `records__customer`
repeats `k01`: the exact copy (`DUPLICATED_K01_ROW`), the record_index-7 copy
(`CONFLICTING_K01_ROW`), a copy whose `prop__segment` (`business`) sorts before
the original's (`retail`) — physically after the original, and physically
before it — and three copies, two identical. The helper's (record_id,
row_ordinal) pairs are the fold spine's; an unrepeated id ranks 1; identical
copies share a rank; a copy's rank follows its stated content, never its
physical position; and a bad identity column or property is an ExportError.

The variants live in `_copy_variants`, shared with `playback.test_copy_order`,
which plays the same variants through tier 1.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.sidecar_builder import Defect
from _support.spanning import CONFLICTING_K01_ROW, DUPLICATED_K01_ROW

from fabulexa_forge.derivations import (
    COPY_RANK_COLUMN,
    build_copy_rank_sql,
    build_row_state_events_sql,
)
from fabulexa_forge.derivations.row_state_events import (
    ROW_ORDINAL_COLUMN,
    fold_row_column_names,
)
from fabulexa_forge.errors import ExportError
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import Sidecar

from ._copy_variants import (
    K01,
    LEADING_SEGMENT,
    ORIGINAL_SEGMENT,
    RECORDS,
    REPEATED,
    SEGMENT_COPY_AFTER,
    SEGMENT_COPY_BEFORE,
    THREE_K01_COPIES,
    write_variants,
)

if TYPE_CHECKING:
    from pathlib import Path

KIND = "customer"
FORK_PATH = "trunk"
UNREPEATED = "k02"

PROPERTIES = frozenset({"state__loyalty", "run__loyalty", "segment"})
"""customer's tracked and constant properties (its full fold property set)."""

EVERY_IDENTITY = ("record_index", "origin", "origin_number")

VARIANTS: dict[str, Defect] = {
    "duplicated": DUPLICATED_K01_ROW,
    "conflicting": CONFLICTING_K01_ROW,
    "segment_after": SEGMENT_COPY_AFTER,
    "segment_before": SEGMENT_COPY_BEFORE,
    "three_copies": THREE_K01_COPIES,
}


@pytest.fixture(scope="module")
def emits(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Every VARIANTS emit, written once for the module."""
    return write_variants(tmp_path_factory.mktemp("copy_rank"), dict(VARIANTS))


def copy_ranks(
    emit_dir: Path, record_identity: tuple[str, ...]
) -> dict[tuple[str, int], int]:
    """The helper's (record_id, row_ordinal) -> copy_rank over customer."""
    with open_emit(emit_dir) as emit:
        sql = build_copy_rank_sql(
            emit.sidecar, FORK_PATH, KIND, PROPERTIES, record_identity
        )
        rows = emit.query(
            f'SELECT "record_id", "{ROW_ORDINAL_COLUMN}", "{COPY_RANK_COLUMN}"'
            f" FROM ({sql})",
            (),
        )
    ranks = {(str(row[0]), int(str(row[1]))): int(str(row[2])) for row in rows}
    assert len(ranks) == len(rows), "a (record_id, row_ordinal) pair repeats"
    return ranks


def spine_segments(emit_dir: Path) -> dict[tuple[str, int], str]:
    """The fold spine's (record_id, row_ordinal) -> that row's prop__segment."""
    with open_emit(emit_dir) as emit:
        sql = build_row_state_events_sql(
            emit.sidecar,
            FORK_PATH,
            KIND,
            PROPERTIES,
            PROPERTIES,
            ordered=False,
            with_row_ordinal=True,
            record_identity=(),
            reconcile=None,
            selection=None,
            kept_keys={},
        )
        segment = fold_row_column_names(emit.sidecar, KIND, PROPERTIES, ()).index(
            "prop__segment"
        )
        rows = emit.query(sql, ())
    return {(str(row[0]), int(str(row[-1]))): str(row[segment]) for row in rows}


def ranks_by_segment(emit_dir: Path) -> list[tuple[str, int]]:
    """k01's (segment, copy_rank) per records row, sorted."""
    segments = spine_segments(emit_dir)
    return sorted(
        (segments[pair], rank)
        for pair, rank in copy_ranks(emit_dir, EVERY_IDENTITY).items()
        if pair[0] == REPEATED
    )


def k01_rank_rows(emit_dir: Path) -> list[tuple[int, int]]:
    """k01's (record_index, copy_rank) with record_index ranking, sorted.

    Each rank row meets its records row on (record_id, ordinal): the spine
    numbers a repeated id's rows over their full content in sidecar order, and
    the conflicting copies agree on every column before record_index, so that
    numbering is the record_index order.
    """
    with open_emit(emit_dir) as emit:
        sql = build_copy_rank_sql(
            emit.sidecar, FORK_PATH, KIND, PROPERTIES, ("record_index",)
        )
        indexed = (
            "SELECT record_id, record_index, row_number() OVER (PARTITION BY"
            " record_id ORDER BY record_index) AS ordinal FROM records__customer"
        )
        rows = emit.query(
            f'SELECT "_rank"."{COPY_RANK_COLUMN}", "_rec"."record_index"'
            f' FROM ({sql}) AS "_rank" JOIN ({indexed}) AS "_rec"'
            f' ON "_rec"."record_id" = "_rank"."record_id"'
            f' AND "_rec"."ordinal" = "_rank"."{ROW_ORDINAL_COLUMN}"'
            ' WHERE "_rank"."record_id" = \'k01\'',
            (),
        )
    return sorted((int(str(row[1])), int(str(row[0]))) for row in rows)


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_pairs_equal_the_fold_spines(variant: str, emits: dict[str, Path]) -> None:
    """The helper's (record_id, row_ordinal) pairs are exactly the spine's."""
    assert set(copy_ranks(emits[variant], EVERY_IDENTITY)) == set(
        spine_segments(emits[variant])
    )


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_unrepeated_id_ranks_one(variant: str, emits: dict[str, Path]) -> None:
    """k02, never repeated, ranks 1 on its one row."""
    ranks = copy_ranks(emits[variant], EVERY_IDENTITY)
    assert {pair: rank for pair, rank in ranks.items() if pair[0] == UNREPEATED} == {
        (UNREPEATED, 1): 1
    }


def test_identical_copies_share_a_rank(emits: dict[str, Path]) -> None:
    """The exact copy ranks with the original; of three copies, the two
    identical share rank 2 behind the leading segment's 1."""
    assert ranks_by_segment(emits["duplicated"]) == [
        (ORIGINAL_SEGMENT, 1),
        (ORIGINAL_SEGMENT, 1),
    ]
    assert ranks_by_segment(emits["three_copies"]) == [
        (LEADING_SEGMENT, 1),
        (ORIGINAL_SEGMENT, 2),
        (ORIGINAL_SEGMENT, 2),
    ]


@pytest.mark.parametrize("variant", ["segment_after", "segment_before"])
def test_leading_segment_ranks_first_whatever_its_position(
    variant: str, emits: dict[str, Path]
) -> None:
    """The copy whose segment sorts first ranks 1, inserted after the
    original or before it (the physical order is checked by rowid)."""
    with open_emit(emits[variant]) as emit:
        physical = [
            str(row[0])
            for row in emit.query(
                f'SELECT "prop__segment" FROM {RECORDS} WHERE {K01} ORDER BY rowid',
                (),
            )
        ]
    leading_first = variant == "segment_before"
    assert (physical[0] == LEADING_SEGMENT) is leading_first
    assert ranks_by_segment(emits[variant]) == [
        (LEADING_SEGMENT, 1),
        (ORIGINAL_SEGMENT, 2),
    ]


def test_record_index_ranks_only_when_named(emits: dict[str, Path]) -> None:
    """On the conflicting copy, record_index 7 ranks after 0 when
    record_identity names it, and the two tie when it does not."""
    assert k01_rank_rows(emits["conflicting"]) == [(0, 1), (7, 2)]
    unnamed = copy_ranks(emits["conflicting"], ())
    assert [rank for pair, rank in unnamed.items() if pair[0] == REPEATED] == [1, 1]


def _without_column(emit_dir: Path, table: str, column: str) -> Sidecar:
    """The emit's sidecar with `column` dropped from `table`'s column list."""
    raw = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    for entry in raw["tables"]:
        if entry["name"] == table:
            entry["columns"] = [c for c in entry["columns"] if c["name"] != column]
    return Sidecar.from_raw(raw)


@pytest.mark.parametrize("name", ["presentation_id", "record_id", "prop__segment"])
def test_out_of_subset_identity_column_raises(
    name: str, emits: dict[str, Path]
) -> None:
    """An identity column outside (record_index, origin, origin_number)."""
    with open_emit(emits["duplicated"]) as emit, pytest.raises(ExportError) as excinfo:
        build_copy_rank_sql(emit.sidecar, FORK_PATH, KIND, PROPERTIES, (name,))
    assert f"'{name}'" in str(excinfo.value)


def test_undeclared_identity_column_raises(emits: dict[str, Path]) -> None:
    """origin_number named for a records__customer that does not declare it."""
    sidecar = _without_column(emits["duplicated"], "records__customer", "origin_number")
    with pytest.raises(ExportError) as excinfo:
        build_copy_rank_sql(sidecar, FORK_PATH, KIND, PROPERTIES, EVERY_IDENTITY)
    assert "'origin_number' is not declared" in str(excinfo.value)


def test_unknown_property_raises(emits: dict[str, Path]) -> None:
    """A property that is not a prop__ column of customer."""
    with open_emit(emits["duplicated"]) as emit, pytest.raises(ExportError):
        build_copy_rank_sql(
            emit.sidecar, FORK_PATH, KIND, frozenset({"name"}), EVERY_IDENTITY
        )
