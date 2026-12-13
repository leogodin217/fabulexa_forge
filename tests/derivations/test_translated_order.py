"""The translated-site order, written once (`derivations/translated_order.py`;
design doc `docs/architecture/pending/defects-visible-in-every-mode.md`
§ Mechanism 1; sprint decision 8, the scheduled finding).

One bundle, `translated`: the spanning fixture corrupted by deleting customer
k01 (o01 and o03 name it: an orphan, recorded at record_index 0) and dangling
o01's courier (recorded at -1), then hand-edited so customer k02 is created at
40 (o02, created 25, names it: a record created after the horizon) and courier
r02 gains a second row created at 40 with record_index 0 (its least key at the
horizon is 1, at the tape's end 0, so steps 1 and 2 answer differently for
o03's courier). The horizon is T = 30 inclusive for the presenter, the
exclusive 31 for the edge render: the same instants.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.corrupt_runs import (
    dangle_record_reference,
    delete_record,
    hand_edited,
    run_corrupt,
    spanning_dir,
)

from fabulexa_forge.derivations.translated_order import (
    build_translation_relations,
    physical_identity_relation_sql,
)
from fabulexa_forge.derivations.truncated_tape import build_truncated_records_sql
from fabulexa_forge.exporters.edge_render import build_edge_render
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.conformant_emits

_AT_SIM_TIME = 30
"""The presenter's inclusive truncation position."""

_DANGLING = "__dangling__0"
"""The id the dangle writes into o01's courier cell."""

_ORDER_INDEXES: list[tuple[str, int, int]] = [
    ("o01", 0, -1),
    ("o02", 1, 0),
    ("o03", 0, 1),
]
"""Per order at T: (record_id, ref_index__customer, ref_index__courier). o01:
k01 orphaned (step 3, 0), courier dangled (step 3, -1); o02: k02 created
after T (step 2, 1), r01 (step 1, 0); o03: k01 orphaned (step 3, 0), r02 at
the horizon (step 1, 1; step 2 would answer 0)."""


@pytest.fixture(scope="module")
def translated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The `translated` bundle (see the module docstring)."""
    root = tmp_path_factory.mktemp("translated")
    corrupted = run_corrupt(
        spanning_dir(root / "clean"),
        (
            delete_record("records__customer", "k01"),
            dangle_record_reference("records__order", "o01", "prop__courier"),
        ),
        root / "corrupted",
        3,
    )
    return hand_edited(
        corrupted,
        root / "translated",
        (
            'UPDATE "records__customer" SET "created_sim_time" = 40'
            " WHERE \"record_id\" = 'k02'",
            'INSERT INTO "records__courier"'
            ' SELECT * REPLACE (40 AS "created_sim_time", 0 AS "record_index")'
            ' FROM "records__courier" WHERE "record_id" = \'r02\'',
        ),
    )


def translation_steps(emit_dir: Path, kind: str) -> list[list[tuple[object, ...]]]:
    """Each of `build_translation_relations`' relations for `kind` in the
    `record_index` surface, step 1 over the spine at `_AT_SIM_TIME`, as its
    rows sorted."""
    with open_emit(emit_dir) as emit:
        relations = build_translation_relations(
            emit.sidecar,
            "trunk",
            kind,
            "record_index",
            physical_identity_relation_sql(
                "trunk", kind, "record_index", created_at_or_before=_AT_SIM_TIME
            ),
        )
        return [sorted(emit.query(sql, ())) for sql in relations]


def presented_and_rendered(emit_dir: Path) -> list[tuple[object, ...]]:
    """Per order the presenter keeps at `_AT_SIM_TIME`: record_id, then per
    reference (customer, courier) its presented `ref_index__` and the edge
    render's `record_index` rendering of its id at the exclusive horizon
    `_AT_SIM_TIME + 1`, composed over the presenter's own rows."""
    with open_emit(emit_dir) as emit:
        presented = build_truncated_records_sql(
            emit.sidecar, "trunk", "order", _AT_SIM_TIME
        )
        columns = ['"_s"."record_id"']
        joins: list[str] = []
        for ref in ("customer", "courier"):
            edge = build_edge_render(
                emit.sidecar,
                "trunk",
                (ref,),
                {ref: "record_index"},
                f'"_s"."prop__{ref}"',
                None,
                None,
                _AT_SIM_TIME + 1,
                "BIGINT",
                f"_e_{ref}",
            )
            columns.extend((f'"_s"."ref_index__{ref}"', edge.expr))
            joins.extend(edge.joins)
        return emit.query(
            f'SELECT {", ".join(columns)} FROM ({presented}) AS "_s"'
            f' {" ".join(joins)} ORDER BY "_s"."record_id"',
            (),
        )


def test_customer_relations_in_order(translated: Path) -> None:
    """Customer: step 1 holds nothing at T (k01 deleted, k02 created at 40),
    step 2 the tape's-end k02, step 3 the recorded orphan k01."""
    assert translation_steps(translated, "customer") == [
        [],
        [("k02", 1)],
        [("k01", 0)],
    ]


def test_courier_relations_in_order(translated: Path) -> None:
    """Courier: step 1 the least keys at T (r02's later row unseen), step 2
    the least keys at the tape's end (r02's 0), step 3 the dangle's key."""
    assert translation_steps(translated, "courier") == [
        [("r01", 0), ("r02", 1)],
        [("r01", 0), ("r02", 0)],
        [(_DANGLING, -1)],
    ]


def test_presenter_ref_index_follows_the_translated_order(translated: Path) -> None:
    """The presenter's re-derived `ref_index__` cells take steps 1-3 in
    order: a step-1 key over a step-2 one, a record created after T its own
    key, an orphan its recorded key."""
    rows = presented_and_rendered(translated)
    assert [(row[0], row[1], row[3]) for row in rows] == _ORDER_INDEXES


def test_edge_render_agrees_with_presenter_row_for_row(translated: Path) -> None:
    """The edge render's `record_index` rendering of each order's ids at the
    same horizon equals the presenter's `ref_index__` cell, row for row."""
    rows = presented_and_rendered(translated)
    assert [(row[0], row[2], row[4]) for row in rows] == _ORDER_INDEXES
    assert all(row[1] == row[2] and row[3] == row[4] for row in rows)
