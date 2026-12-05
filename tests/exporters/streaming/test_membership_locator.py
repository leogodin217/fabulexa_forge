"""Tests for streaming's membership locator (the doc, Decision 16; claims 27-28).

A membership stream's table is the reader's located entry
(`Sidecar.membership_table(kind, property)`), never a name streaming composes,
and its reference fields are the reader's `membership_reference_fields` of
that entry. Every emit is the spanning fixture (`_support.spanning`), written
through `write_emit` only; the renamed variant moves
`courier.capacity__holders`' table to a name outside the naming rule in both
the sidecar and the database.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from _support.notices import discard_notice_sink
from _support.sidecar_builder import Defect
from _support.spanning import write_spanning

from fabulexa_forge.config.models import MembershipStream, StreamConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.streaming import engine as engine_module
from fabulexa_forge.reader import sidecar as sidecar_module
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import TableNotFoundError

from ._helpers import collect_events

if TYPE_CHECKING:
    from pathlib import Path

    import duckdb

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.reader.sidecar import TableSpec

_HOLDERS_TABLE = "membership__courier__capacity__holders"
"""The holders table's name under the contract's naming rule."""

_RELOCATED_TABLE = "courier_holders_relocated"
"""A name no `membership__<K>__<p>` composition can produce."""


def _relocate_in_sidecar(sidecar: dict[str, object]) -> dict[str, object]:
    """Rename the holders table's sidecar entry to `_RELOCATED_TABLE`."""
    for table in cast("list[dict[str, object]]", sidecar["tables"]):
        if table["name"] == _HOLDERS_TABLE:
            table["name"] = _RELOCATED_TABLE
    return sidecar


def _relocate_in_database(conn: duckdb.DuckDBPyConnection) -> None:
    """Rename the holders table in the database to `_RELOCATED_TABLE`."""
    conn.execute(f'ALTER TABLE "{_HOLDERS_TABLE}" RENAME TO "{_RELOCATED_TABLE}"')


RELOCATED_HOLDERS = Defect(
    name="relocated_holders",
    sidecar=_relocate_in_sidecar,
    database=_relocate_in_database,
)
"""The holders table renamed outside the naming rule, sidecar and database
agreeing."""


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


@pytest.fixture(scope="module")
def relocated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture with the holders table relocated."""
    dest = tmp_path_factory.mktemp("relocated")
    write_spanning(dest, RELOCATED_HOLDERS)
    return dest


def _membership_config(
    kind: str,
    property_name: str,
    fields: list[str],
    kind_labels: dict[str, str] | None = None,
) -> StreamConfig:
    """One membership-events stream named `members` over `kind.property_name`."""
    return StreamConfig(
        content="membership-events",
        kind_labels=kind_labels,
        streams=[
            MembershipStream(
                name="members",
                membership={"kind": kind, "property": property_name},
                fields=fields,
            )
        ],
    )


def _holders_config(kind_labels: dict[str, str] | None = None) -> StreamConfig:
    """The `courier.capacity__holders` stream, both element fields selected."""
    return _membership_config(
        "courier", "capacity__holders", ["holder", "claim"], kind_labels
    )


def _waiters_config() -> StreamConfig:
    """The `engine__queue.waiters` stream, its reference field selected."""
    return _membership_config("engine__queue", "waiters", ["waiter"])


def _interval_events(
    events: list[StreamEvent], field: str
) -> list[tuple[str, str, object, object]]:
    """Each event as (op, owner, member kind, member id), sorted: the
    membership intervals the stream carries, independent of tie order."""
    rows: list[tuple[str, str, object, object]] = []
    for event in events:
        assert event.after is not None
        rows.append(
            (
                event.op,
                event.record_id,
                event.after[f"{field}_kind"],
                event.after[f"{field}_id"],
            )
        )
    return sorted(rows, key=repr)


class TestMembershipResolvable:
    """Claim 27: membership streams resolve through the reader's locator."""

    def test_property_containing_double_underscore_streams(
        self, spanning: Path
    ) -> None:
        """Claim 27: a stream over `courier.capacity__holders` (a property
        containing `__`) validates and streams its intervals, its reference
        field published as the kind/id pair."""
        events = collect_events(spanning, _holders_config(), discard_notice_sink)
        assert _interval_events(events, "holder") == sorted(
            [
                ("join", "r01", "order", "o01"),
                ("join", "r01", "order", "o02"),
                ("leave", "r01", "order", "o01"),
            ],
            key=repr,
        )
        assert {e.route_table for e in events} == {"courier__capacity__holders"}

    def test_engine_kind_owner_streams(self, spanning: Path) -> None:
        """Claim 27: a stream over the engine kind `engine__queue`'s
        `waiters` validates and streams its intervals."""
        events = collect_events(spanning, _waiters_config(), discard_notice_sink)
        assert _interval_events(events, "waiter") == sorted(
            [
                ("join", "q02", "order", "o03"),
                ("join", "q02", "customer", "k02"),
                ("leave", "q02", "order", "o03"),
            ],
            key=repr,
        )

    def test_absent_collection_raises_membership_resolvable(
        self, spanning: Path
    ) -> None:
        """Claim 27: an absent collection raises ExportError with the doc's
        `MembershipResolvable` message naming `'{K}.{p}'`."""
        config = _membership_config("engine__queue", "nosuch", [])
        with pytest.raises(
            ExportError,
            match=re.escape(
                "stream 'members': membership 'engine__queue.nosuch'"
                " has no membership table in this emit"
            ),
        ):
            collect_events(spanning, config, discard_notice_sink)


class TestNoComposedName:
    """Claim 28: streaming composes no membership table name; its reference
    fields are the reader's."""

    def test_relocated_table_is_outside_the_naming_rule(self, relocated: Path) -> None:
        """The defect took: the located entry carries the relocated name and
        no table bears the composed one."""
        with open_emit(relocated) as emit:
            entry = emit.sidecar.membership_table("courier", "capacity__holders")
            assert entry.name == _RELOCATED_TABLE
            with pytest.raises(TableNotFoundError):
                emit.sidecar.columns(_HOLDERS_TABLE)

    def test_relocated_holders_stream_equals_the_unrenamed(
        self, spanning: Path, relocated: Path
    ) -> None:
        """Claim 28: with the holders table renamed outside the naming rule,
        the holders stream still validates and its events equal the
        unrenamed fixture's — no name is composed."""
        baseline = collect_events(spanning, _holders_config(), discard_notice_sink)
        moved = collect_events(relocated, _holders_config(), discard_notice_sink)
        assert moved == baseline
        assert baseline

    def test_reference_fields_come_from_the_reader(
        self, relocated: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Claim 28: the engine's reference-field lookup is the reader's
        `membership_reference_fields`, called with the stream's located
        entry (the relocated one, which no composed name reaches), and its
        answer is what presents the member kind (`kind_labels` relabels
        `holder_kind`, never the plain `claim`)."""
        assert (
            engine_module.membership_reference_fields
            is sidecar_module.membership_reference_fields
        )
        seen: list[TableSpec] = []

        def _spy(table: TableSpec) -> tuple[str, ...]:
            seen.append(table)
            return sidecar_module.membership_reference_fields(table)

        monkeypatch.setattr(engine_module, "membership_reference_fields", _spy)
        events = collect_events(
            relocated, _holders_config({"order": "Order"}), discard_notice_sink
        )

        with open_emit(relocated) as emit:
            located = emit.sidecar.membership_table("courier", "capacity__holders")
        assert seen == [located]
        assert _interval_events(events, "holder") == sorted(
            [
                ("join", "r01", "Order", "o01"),
                ("join", "r01", "Order", "o02"),
                ("leave", "r01", "Order", "o01"),
            ],
            key=repr,
        )
