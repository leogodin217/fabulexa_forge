"""Claim 12's role split, in every mode over one fixture: two membership
units over the binding collection split by `elem__role_name` (driver /
rider) hold disjoint rows whose union is the unsplit unit — source
junctions, source membership events sources, membership streams
(materialized at the tape's end) and dimensional membership tables (row-predicates.md:
an element key reads the membership row itself).

The fixture is `_support/role_split.py`'s emit: seven bindings, three
drivers and four riders.
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING

import pytest
from _support.dimensional_export import export_dimensional_tables
from _support.notices import discard_notice_sink
from _support.role_split import (
    BINDINGS,
    ROLES,
    binding_ref,
    dimensional_config,
    membership_stream_events,
    membership_table,
    source_config,
    source_junction,
    write_role_split_emit,
)
from _support.source_export import export_source_tables

if TYPE_CHECKING:
    from collections.abc import Hashable, Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent

#: Bindings per role in the fixture.
_ROLE_COUNTS = Counter(role for *_, role, _person in BINDINGS)


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The role-split emit, built once per module."""
    dest = tmp_path_factory.mktemp("role_split")
    write_role_split_emit(dest)
    return dest


def _row_key(row: Mapping[str, object]) -> Hashable:
    """A table row as a hashable, column-order-free value."""
    return tuple(sorted(row.items(), key=str))


def _event_key(event: StreamEvent) -> Hashable:
    """A stream event without its stream-relative `seq`: what it records."""
    return (event.op, event.record_id, event.event_sim_time, _row_key(event.after))


def _assert_split(
    whole: Sequence[Hashable], parts: Mapping[str, Sequence[Hashable]]
) -> None:
    """The role parts are pairwise disjoint, each non-empty, and their
    multiset union is the whole."""
    driver, rider = (Counter(parts[role]) for role in ROLES)
    assert driver
    assert rider
    assert not driver & rider
    assert driver + rider == Counter(whole)


def test_source_junctions_split_by_role(emit_dir: Path, tmp_path: Path) -> None:
    """Claim 12 (source): a junction per role holds that role's bindings
    only; the two are disjoint and their union is the unsplit junction."""
    config = source_config(
        [
            source_junction("all_bindings", None),
            *(source_junction(role, {"elem__role_name": role}) for role in ROLES),
        ]
    )
    rows = export_source_tables(emit_dir, config, tmp_path / "s.duckdb").rows
    assert {role: len(rows[role]) for role in ROLES} == _ROLE_COUNTS
    _assert_split(
        [_row_key(row) for row in rows["all_bindings"]],
        {role: [_row_key(row) for row in rows[role]] for role in ROLES},
    )


def _log_row_key(row: Mapping[str, object]) -> Hashable:
    """An event-log row without its log-relative `id` and its source's
    `item_type`: what the event records."""
    return _row_key({k: v for k, v in row.items() if k not in ("id", "item_type")})


def test_source_membership_events_sources_split_by_role(
    emit_dir: Path, tmp_path: Path
) -> None:
    """Claim 12 (source events): a membership events source per role logs
    that role's join / leave events only; the two are disjoint and their
    union is the unsplit source's log."""

    def log_rows(
        sources: list[dict[str, object]], name: str
    ) -> list[Mapping[str, object]]:
        config = source_config([], {"name": "log", "sources": sources})
        return export_source_tables(emit_dir, config, tmp_path / name).rows["log"]

    whole = log_rows(
        [{"membership": binding_ref(), "item_type": "binding"}], "whole.duckdb"
    )
    split = log_rows(
        [
            {
                "membership": binding_ref(),
                "item_type": role,
                "where": {"elem__role_name": role},
            }
            for role in ROLES
        ],
        "split.duckdb",
    )
    _assert_split(
        [_log_row_key(row) for row in whole],
        {
            role: [_log_row_key(row) for row in split if row["item_type"] == role]
            for role in ROLES
        },
    )


def test_membership_streams_split_by_role(emit_dir: Path) -> None:
    """Claim 12 (streaming): a membership stream per role, materialized at
    the tape's end, carries that role's join / leave events only; the two
    are disjoint and their union is the unsplit stream's."""
    whole = membership_stream_events(emit_dir, None, discard_notice_sink)
    parts = {
        role: membership_stream_events(
            emit_dir, {"elem__role_name": role}, discard_notice_sink
        )
        for role in ROLES
    }
    for role, events in parts.items():
        assert {event.after["role_name"] for event in events} == {role}
    _assert_split(
        [_event_key(event) for event in whole],
        {
            role: [_event_key(event) for event in events]
            for role, events in parts.items()
        },
    )


def test_dimensional_membership_tables_split_by_role(emit_dir: Path) -> None:
    """Claim 12 (dimensional): a membership-grain table per role holds that
    role's bindings only; the two are disjoint and their union is the
    unsplit table."""
    rows = export_dimensional_tables(
        emit_dir,
        dimensional_config(
            [
                membership_table("fact_binding", None),
                *(membership_table(role, {"elem__role_name": role}) for role in ROLES),
            ]
        ),
    ).rows
    for role in ROLES:
        assert {row["role_name"] for row in rows[role]} == {role}
    _assert_split(
        [_row_key(row) for row in rows["fact_binding"]],
        {role: [_row_key(row) for row in rows[role]] for role in ROLES},
    )
