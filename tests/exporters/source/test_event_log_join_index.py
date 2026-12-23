"""The source event log audits a membership source's `join_index`.

Over the membership scaffold's `engine__queue.waiters` with q1's same-instant
pair (`derivations.test_membership_join_order.SAME_INSTANT_WAITERS`:
`join_index` 0 holds element values that sort after `join_index` 1's),
planned through `build_source_plan`: `changes` begin with `join_index`
(`[null, "<n>"]` on a create, `["<n>", null]` on a destroy), `only` /
`ignore` / `rename` address it like an element field, an element field named
`join_index` collides, and the pair's `id`s follow join order.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from derivations._fixtures import build_membership_emit
from derivations.test_membership_join_order import SAME_INSTANT_WAITERS

from exporters.streaming._helpers import QUEUE_KIND, WAITERS, make_anchor
from exporters.streaming.test_membership_join_index import (
    build_element_join_index_emit,
)
from fabulexa_forge.config.models import (
    ExportConfig,
    MembershipRef,
    SourceConfig,
    SourceEventsDecl,
    SourceEventSourceDecl,
)
from fabulexa_forge.errors import SourceNameCollision
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.events import build_event_log_sql
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.reader.emit import open_emit

from ._event_log_helpers import changes_of, staged_log_rows

if TYPE_CHECKING:
    from pathlib import Path

_WAITERS = MembershipRef(kind=QUEUE_KIND, property=WAITERS)


@pytest.fixture
def pair_dir(tmp_path: Path) -> Path:
    """The scaffold with q1's waiters the same-instant pair."""
    return build_membership_emit(tmp_path, waiters=SAME_INSTANT_WAITERS)


def _log_rows(emit_dir: Path, source: SourceEventSourceDecl) -> list[dict[str, object]]:
    """Plan a log-only config auditing `source` and render its rows, `id`
    order."""
    config = ExportConfig(
        title="Test export",
        mode="source",
        source=SourceConfig(events=SourceEventsDecl(name="log", sources=(source,))),
    )
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, config.keys)
        plan = build_source_plan(
            emit, config, make_anchor(), election, discard_notice_sink
        )
        assert plan.events is not None
        sql = build_event_log_sql(
            emit.sidecar, plan.fork_path, plan.events, plan.anchor
        )
        return staged_log_rows(emit, sql)


def _q1_changes(
    rows: list[dict[str, object]],
) -> list[tuple[object, dict[str, object]]]:
    """(event, parsed changes) of each q1 row, `id` order."""
    return [(row["event"], changes_of(row)) for row in rows if row["item_id"] == "q1"]


def test_changes_begin_with_join_index(pair_dir: Path) -> None:
    """A create's changes open with join_index [null, "<n>"], a destroy's
    with ["<n>", null], before the fields."""
    changes = _q1_changes(
        _log_rows(pair_dir, SourceEventSourceDecl(membership=_WAITERS))
    )
    assert [(event, next(iter(c.items()))) for event, c in changes] == [
        ("create", ("join_index", [None, "0"])),
        ("create", ("join_index", [None, "1"])),
        ("destroy", ("join_index", ["0", None])),
    ]
    assert list(changes[0][1]) == [
        "join_index",
        "subject_kind",
        "subject_id",
        "priority",
    ]


def test_ignore_drops_join_index(pair_dir: Path) -> None:
    """`ignore: [join_index]` drops it from every changes object."""
    changes = _q1_changes(
        _log_rows(
            pair_dir, SourceEventSourceDecl(membership=_WAITERS, ignore=("join_index",))
        )
    )
    assert [list(c) for _, c in changes] == [
        ["subject_kind", "subject_id", "priority"]
    ] * 3


def test_only_keeps_only_join_index(pair_dir: Path) -> None:
    """`only: [join_index]` audits it alone."""
    changes = _q1_changes(
        _log_rows(
            pair_dir, SourceEventSourceDecl(membership=_WAITERS, only=("join_index",))
        )
    )
    assert [c for _, c in changes] == [
        {"join_index": [None, "0"]},
        {"join_index": [None, "1"]},
        {"join_index": ["0", None]},
    ]


def test_rename_renames_join_index(pair_dir: Path) -> None:
    """`rename: {join_index: position}` renames its changes key in place."""
    changes = _q1_changes(
        _log_rows(
            pair_dir,
            SourceEventSourceDecl(
                membership=_WAITERS, rename={"join_index": "position"}
            ),
        )
    )
    assert [next(iter(c)) for _, c in changes] == ["position"] * 3
    assert "join_index" not in changes[0][1]


def test_element_field_named_join_index_collides(tmp_path: Path) -> None:
    """An element field whose output key is join_index collides with the
    contract column's changes key."""
    emit_dir = build_element_join_index_emit(tmp_path)
    with pytest.raises(SourceNameCollision, match="join_index"):
        _log_rows(emit_dir, SourceEventSourceDecl(membership=_WAITERS))


@pytest.mark.parametrize(
    "source",
    [
        SourceEventSourceDecl(membership=_WAITERS),
        SourceEventSourceDecl(membership=_WAITERS, ignore=("join_index",)),
    ],
    ids=["audited", "ignored"],
)
def test_same_instant_ids_follow_join_order(
    pair_dir: Path, source: SourceEventSourceDecl
) -> None:
    """The pair's creates take consecutive ids, join_index 0 (p2) first,
    though every field sorts p1 first — whether or not join_index is
    audited."""
    rows = [row for row in _log_rows(pair_dir, source) if row["item_id"] == "q1"]
    creates = [row for row in rows if row["event"] == "create"]
    assert [changes_of(row)["subject_id"] for row in creates] == [
        [None, "p2"],
        [None, "p1"],
    ]
    ids = [row["id"] for row in creates]
    assert isinstance(ids[0], int)
    assert ids == [ids[0], ids[0] + 1]
