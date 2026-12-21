"""Tests for the spanning positive fixture and the version gate.

Dogfoods the reader (open_emit, Sidecar) against emits built through the
fixture builder. The registry read-back compares the written base.json to the
reader's descriptors member by member (claim 14).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Literal

import pytest
from _support.conformant import assert_conformant
from _support.sidecar_builder import UNSUPPORTED_VERSION_SENTINEL, Defect, write_emit
from _support.spanning import (
    write_spanning_presentation,
    write_spanning_presentation_typed,
)

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader import UnsupportedBaseFormatVersionError, open_emit

from ._emit_helpers import MINIMAL_TYPES
from ._fixtures_build import build_spanning

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.reader import (
        EngineKindEntry,
        LifecycleEntry,
        OriginEntry,
        TypeEntry,
    )


def _written_sidecar(emit_dir: Path) -> dict[str, Any]:
    """The base.json the builder wrote, parsed."""
    written: dict[str, Any] = json.loads(
        (emit_dir / "base.json").read_text(encoding="utf-8")
    )
    return written


def _assert_origin_read_back(
    origin_id: str, raw: dict[str, Any], entry: OriginEntry
) -> None:
    """One written origin entry equals its OriginEntry, member by member."""
    assert entry.origin_id == origin_id
    assert entry.form == raw["form"]
    assert entry.position == raw["position"]
    assert entry.name == raw.get("name")
    assert entry.parent == raw.get("parent")
    assert entry.link == raw.get("link")
    assert entry.step == raw.get("step")
    assert dict(entry.copies) == raw.get("copies", {})


def _assert_type_read_back(name: str, raw: dict[str, Any], entry: TypeEntry) -> None:
    """One written `types` entry equals its TypeEntry, member by member."""
    assert entry.name == name
    assert entry.role == raw["role"]
    assert entry.description == raw.get("description")
    assert entry.lifecycles == tuple(raw["lifecycles"])
    assert entry.collections == tuple(raw["collections"])
    assert list(entry.origins) == list(raw["origins"])
    for origin_id, origin in raw["origins"].items():
        _assert_origin_read_back(origin_id, origin, entry.origins[origin_id])
    if raw["capacity"] is None:
        assert entry.capacity is None
        return
    assert entry.capacity is not None
    assert entry.capacity.form == raw["capacity"]["form"]
    queue = raw["capacity"].get("queue")
    if queue is None:
        assert entry.capacity.queue is None
        return
    assert entry.capacity.queue is not None
    assert entry.capacity.queue.discipline == queue["discipline"]
    assert entry.capacity.queue.on_full == queue["on_full"]
    assert entry.capacity.queue.shared_by == queue.get("shared_by")


def _assert_lifecycle_read_back(
    name: str, raw: dict[str, Any], entry: LifecycleEntry
) -> None:
    """One written `lifecycles` entry equals its LifecycleEntry, member by member."""
    assert entry.name == name
    assert entry.subject == raw["subject"]
    assert entry.initial_state == raw["initial_state"]
    assert entry.description == raw.get("description")
    assert len(entry.states) == len(raw["states"])
    for state, raw_state in zip(entry.states, raw["states"], strict=True):
        assert state.name == raw_state["name"]
        assert state.terminal == raw_state["terminal"]
        assert state.occupies == raw_state["occupies"]
        assert state.deactivates_record == raw_state.get("deactivates_record")
        assert state.description == raw_state.get("description")
    assert {
        name: {"kind": role.kind, "collection": role.collection}
        for name, role in entry.roles.items()
    } == raw["roles"]


def _assert_engine_kind_read_back(
    name: str, raw: dict[str, Any], entry: EngineKindEntry
) -> None:
    """One written `engine_kinds` entry equals its EngineKindEntry, member by member."""
    assert entry.name == name
    assert entry.role == raw["role"]
    assert entry.machinery == raw["machinery"]
    assert entry.collections == tuple(raw["collections"])
    assert entry.description == raw["description"]


class TestSpanning:
    """The spanning fixture exercises every reader surface."""

    def test_opens_without_error(self, spanning_emit: Path) -> None:
        """open_emit succeeds on the spanning fixture."""
        with open_emit(spanning_emit) as emit:
            assert emit.sidecar is not None

    def test_types_read_back_verbatim(self, spanning_emit: Path) -> None:
        """Every written `types` entry reads back member by member (claim 14)."""
        written = _written_sidecar(spanning_emit)["types"]
        with open_emit(spanning_emit) as emit:
            types = emit.sidecar.types()
        assert list(types) == sorted(written)
        for name, raw in written.items():
            _assert_type_read_back(name, raw, types[name])

    def test_lifecycles_read_back_verbatim(self, spanning_emit: Path) -> None:
        """Every written `lifecycles` entry reads back member by member (claim 14)."""
        written = _written_sidecar(spanning_emit)["lifecycles"]
        with open_emit(spanning_emit) as emit:
            lifecycles = emit.sidecar.lifecycles()
        assert list(lifecycles) == sorted(written)
        for name, raw in written.items():
            _assert_lifecycle_read_back(name, raw, lifecycles[name])

    def test_engine_kinds_read_back_verbatim(self, spanning_emit: Path) -> None:
        """Every written `engine_kinds` entry reads back member by member (claim 14)."""
        written = _written_sidecar(spanning_emit)["engine_kinds"]
        with open_emit(spanning_emit) as emit:
            engine_kinds = emit.sidecar.engine_kinds()
        assert list(engine_kinds) == sorted(written)
        for name, raw in written.items():
            _assert_engine_kind_read_back(name, raw, engine_kinds[name])

    def test_registries_are_non_trivial(self, spanning_emit: Path) -> None:
        """The read-back covers a dimension and a fact type, a made_by origin with
        copies, a unit-capacity queue, and a lifecycle with terminal, non-terminal
        and occupying states."""
        with open_emit(spanning_emit) as emit:
            types = emit.sidecar.types()
            lifecycles = emit.sidecar.lifecycles()
        assert {entry.role for entry in types.values()} == {"dimension", "fact"}
        forms = {o.form for entry in types.values() for o in entry.origins.values()}
        assert forms == {"listed", "generated", "arrives", "made_by"}
        made_by = next(
            o
            for entry in types.values()
            for o in entry.origins.values()
            if o.form == "made_by"
        )
        assert made_by.copies
        capacities = [e.capacity for e in types.values() if e.capacity is not None]
        assert [(c.form, c.queue is not None) for c in capacities] == [("units", True)]
        states = [s for entry in lifecycles.values() for s in entry.states]
        assert any(s.terminal for s in states)
        assert any(not s.terminal for s in states)
        assert any(s.occupies for s in states)

    def test_has_history_fixed_category(self, spanning_emit: Path) -> None:
        """Sidecar declares history as a fixed-category table (no firings)."""
        with open_emit(spanning_emit) as emit:
            categories = {t.name: t.category for t in emit.sidecar.tables()}
        assert categories["history"] == "fixed"
        assert "firings" not in categories

    def test_one_records_table_per_type_and_engine_kind(
        self, spanning_emit: Path
    ) -> None:
        """The records tables are exactly one per type and engine kind."""
        with open_emit(spanning_emit) as emit:
            sidecar = emit.sidecar
            record_kinds = [
                t.record_kind for t in sidecar.tables() if t.category == "records"
            ]
            declared = {*sidecar.types(), *sidecar.engine_kinds()}
        assert sorted(record_kinds) == sorted(declared)

    def test_membership_rows_join_at_one_instant(self, spanning_emit: Path) -> None:
        """The holders table carries two rows of one record joining at one
        instant, numbered 0 and 1 in join order."""
        with open_emit(spanning_emit) as emit:
            rows = emit.query(
                "SELECT record_id, joined_sim_time, join_index "
                "FROM membership__ward__capacity__holders ORDER BY join_index",
                (),
            )
        assert rows == [("b01", 15, 0), ("b01", 15, 1)]

    def test_pinned_ids_hold_a_listed_id_with_no_row(self, spanning_emit: Path) -> None:
        """Exactly one pinned id names no records row."""
        with open_emit(spanning_emit) as emit:
            pinned = emit.sidecar.pinned_ids()
            rowless = [
                (kind, record_id)
                for kind, labels in pinned.items()
                for record_id in labels.values()
                if not emit.query(
                    f'SELECT 1 FROM "records__{kind}" WHERE record_id = ?',
                    (record_id,),
                )
            ]
        assert rowless == [("patient", "a0f")]

    def test_presentation_keys_claim_exactly_one_kind(
        self, spanning_emit: Path
    ) -> None:
        """presentation_keys carries a claim for exactly one kind."""
        with open_emit(spanning_emit) as emit:
            presentation_keys = emit.sidecar.presentation_keys()
        assert presentation_keys is not None
        assert presentation_keys.kinds() == ("ward",)


class TestSpanningPresentation:
    """The spanning fixture's presentation variant conforms and declares its
    two minted kinds."""

    @pytest.mark.parametrize(
        "keys",
        [(1001, "CR-", 2, 1), (1001, "__dangling__", 1, 0)],
        ids=["sprint-3-keys", "held-mint-keys"],
    )
    def test_passes_every_check_and_declares_both_kinds(
        self, tmp_path: Path, keys: tuple[int, str, int, int]
    ) -> None:
        """The variant passes C1-C20 under the key-space parameters the
        corrupter tests use; its presentation_keys block declares `courier`
        and `customer`, whose presentation_id columns are VARCHAR and
        BIGINT."""
        write_spanning_presentation(tmp_path, *keys)

        assert_conformant(tmp_path)
        with open_emit(tmp_path) as emit:
            presentation_keys = emit.sidecar.presentation_keys()
            types = {
                spec.record_kind: col.type
                for spec in emit.sidecar.tables()
                for col in spec.columns
                if col.name == "presentation_id"
            }
        assert presentation_keys is not None
        assert presentation_keys.kinds() == ("courier", "customer")
        assert types == {"courier": "VARCHAR", "customer": "BIGINT"}


class TestSpanningPresentationTyped:
    """The typed presentation variant conforms and declares `customer` alone,
    with the requested type."""

    @pytest.mark.parametrize("customer_type", ["UBIGINT", "UUID"])
    def test_passes_every_check_and_declares_customer_alone(
        self, tmp_path: Path, customer_type: Literal["UBIGINT", "UUID"]
    ) -> None:
        """The variant passes C1-C20; its presentation_keys block declares
        `customer` only, whose presentation_id column carries `customer_type`
        and is the only one."""
        write_spanning_presentation_typed(tmp_path, customer_type)

        assert_conformant(tmp_path)
        with open_emit(tmp_path) as emit:
            presentation_keys = emit.sidecar.presentation_keys()
            types = {
                spec.record_kind: col.type
                for spec in emit.sidecar.tables()
                for col in spec.columns
                if col.name == "presentation_id"
            }
        assert presentation_keys is not None
        assert presentation_keys.kinds() == ("customer",)
        assert types == {"customer": customer_type}


class TestVersionGate:
    """The version gate accepts SUPPORTED_BASE_FORMAT_VERSION."""

    def test_opens_spanning_fixture_without_raising(self, spanning_emit: Path) -> None:
        """open_emit accepts the spanning fixture, stamped with the supported
        version by the builder's default."""
        with open_emit(spanning_emit) as emit:
            assert emit.sidecar.base_format_version == SUPPORTED_BASE_FORMAT_VERSION


class TestWrongVersion:
    """An emit stamped UNSUPPORTED_VERSION_SENTINEL is refused at open."""

    def test_raises_unsupported_version(self, tmp_path: Path) -> None:
        """open_emit raises UnsupportedBaseFormatVersionError for the sentinel."""
        write_emit(
            tmp_path,
            types=MINIMAL_TYPES,
            rows={},
            defect=Defect(name="unsupported_version", schema_valid=False),
            base_format_version=UNSUPPORTED_VERSION_SENTINEL,
        )
        with pytest.raises(UnsupportedBaseFormatVersionError):
            open_emit(tmp_path)


class TestBuilderDeterminism:
    """Re-building the spanning fixture yields identical content."""

    def test_spanning_sidecar_is_byte_identical(self, tmp_path: Path) -> None:
        """Building spanning twice writes byte-identical base.json."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        build_spanning(dir_a)
        build_spanning(dir_b)
        assert (dir_a / "base.json").read_bytes() == (dir_b / "base.json").read_bytes()

    def test_spanning_row_sets_are_stable(self, tmp_path: Path) -> None:
        """Building spanning twice yields identical row sets in every table."""
        dir_a = tmp_path / "a"
        dir_b = tmp_path / "b"
        dir_a.mkdir()
        dir_b.mkdir()
        build_spanning(dir_a)
        build_spanning(dir_b)
        with open_emit(dir_a) as ea, open_emit(dir_b) as eb:
            for table in ea.sidecar.tables():
                sql = f'SELECT * FROM "{table.name}" ORDER BY ALL'
                assert ea.query(sql, ()) == eb.query(sql, ()), table.name
