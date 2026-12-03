"""Tests for exporters.election: resolution, the presentation-claim gate,
the identity translation relation and the render-time guard.

Gate tests build sidecars directly via `Sidecar.from_raw` (plan-time gates are
sidecar-only, no DuckDB needed); the render-time guard
(`check_elected_key_unique`) needs a real open `Emit`, so its tests build a
minimal on-disk emit and run arbitrary VALUES-based relation SQL through it.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.emit_rows import member_columns
from _support.sidecar_builder import (
    identity_column,
    key_space,
    partition_key,
    write_emit,
)

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.errors import (
    ElectedKeyDuplicate,
    ElectionKindUnknown,
    ElectionPresentationUndeclared,
)
from fabulexa_forge.exporters.election import (
    build_identity_translation_sql,
    check_elected_key_unique,
    check_surface_declared,
    rendered_reference_type,
    resolve_election,
    surface_type,
)
from fabulexa_forge.exporters.keys_init import propose_key_election, render_keys_block
from fabulexa_forge.exporters.source.plan import _resolve_member_field_edge
from fabulexa_forge.reader.emit import Emit, open_emit
from fabulexa_forge.reader.errors import PresentationKeysInvalidError
from fabulexa_forge.reader.sidecar import Sidecar

if TYPE_CHECKING:
    from fabulexa_forge.config.models import KeySurface

# ---------------------------------------------------------------------------
# Sidecar-building helpers
# ---------------------------------------------------------------------------


def _col(name: str, type_: str = "VARCHAR") -> dict[str, object]:
    return {"name": name, "type": type_}


def _records_table(kind: str, presentation_id: bool = True) -> dict[str, object]:
    """Build a raw records__<kind> table entry."""
    cols = [_col("fork_path"), _col("record_id")]
    if presentation_id:
        cols.append(_col("presentation_id"))
    cols += [
        _col("created_sim_time", "BIGINT"),
        _col("active", "BOOLEAN"),
        _col("deactivated_at", "BIGINT"),
        _col("last_mutation_sim_time", "BIGINT"),
    ]
    return {
        "name": f"records__{kind}",
        "category": "records",
        "record_kind": kind,
        "columns": cols,
        "rows": 1,
    }


def _sidecar(
    tables: list[dict[str, object]],
    presentation_keys: dict[str, object] | None = None,
) -> Sidecar:
    raw: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [{"fork_path": "trunk", "parent": None, "slice_at": 1000}],
        "tables": tables,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }
    if presentation_keys is not None:
        raw["presentation_keys"] = presentation_keys
    return Sidecar.from_raw(raw)


# entity claimed with a counter key space; booking unclaimed.
_ENTITY_PRESENTATION_KEYS: dict[str, object] = {
    "entity": {
        "key": partition_key(key_space("counter", prefix="ENT_", width=3, start=1))
    }
}

# Incoherent: a counter-class space claiming branch-scoped stability.
_INCOHERENT_PRESENTATION_KEYS: dict[str, object] = {
    "booking": {
        "key": {
            "unique_within": "branch",
            "branch_stable": True,
            "slice_stable": True,
            "key_space": key_space("counter", prefix="X_", width=3, start=1),
        }
    }
}


def _entity_sidecar(
    presentation_keys: dict[str, object] | None = None,
) -> Sidecar:
    """entity and booking: two kinds.

    `booking` never carries a presentation_id column here — no fixture
    elects presentation_id on it successfully, and the registry's
    kind-membership clause would otherwise demand a `booking` entry in every
    presentation_keys block below, none of which declare one (they cover
    `entity` only).
    """
    return _sidecar(
        [_records_table("entity"), _records_table("booking", presentation_id=False)],
        presentation_keys=presentation_keys,
    )


# ---------------------------------------------------------------------------
# resolve_election
# ---------------------------------------------------------------------------


class TestResolveElectionDefault:
    def test_no_keys_block_is_total_all_record_id(self) -> None:
        election = resolve_election(_entity_sidecar(), None)
        assert election.is_default("entity")
        assert election.is_default("booking")
        assert election.surface_for("entity") == "record_id"
        assert election.surface_for("booking") == "record_id"


class TestResolveElectionPerKind:
    def test_scalar_on_kind(self) -> None:
        election = resolve_election(_entity_sidecar(), {"booking": "record_index"})
        assert election.surface_for("booking") == "record_index"

    def test_one_surface_elected_per_kind(self) -> None:
        """Each kind carries exactly its own elected surface; an unaddressed
        kind stays record_id."""
        sidecar = _sidecar(
            [
                _records_table("entity"),
                _records_table("booking", presentation_id=False),
                _records_table("ledger", presentation_id=False),
            ],
            presentation_keys=_ENTITY_PRESENTATION_KEYS,
        )
        election = resolve_election(
            sidecar, {"entity": "presentation_id", "booking": "record_index"}
        )
        assert election.surface_for("entity") == "presentation_id"
        assert election.surface_for("booking") == "record_index"
        assert election.surface_for("ledger") == "record_id"
        assert not election.is_default("entity")
        assert election.is_default("ledger")


class TestResolutionGates:
    def test_unknown_kind_raises(self) -> None:
        with pytest.raises(ElectionKindUnknown):
            resolve_election(_entity_sidecar(), {"ghost": "record_id"})

    def test_presentation_id_without_block_names_absence(self) -> None:
        with pytest.raises(
            ElectionPresentationUndeclared, match="no presentation_keys claims"
        ):
            resolve_election(_entity_sidecar(), {"booking": "presentation_id"})

    def test_presentation_id_unclaimed_kind_names_kind(self) -> None:
        with pytest.raises(
            ElectionPresentationUndeclared,
            match="kind 'booking' has no presentation_keys claim",
        ):
            resolve_election(
                _entity_sidecar(_ENTITY_PRESENTATION_KEYS),
                {"booking": "presentation_id"},
            )

    def test_incoherent_registry_silent_when_unused(self) -> None:
        """An incoherent block never surfaces when no kind elects
        presentation_id."""
        sidecar = _sidecar(
            [_records_table("booking")],
            presentation_keys=_INCOHERENT_PRESENTATION_KEYS,
        )
        election = resolve_election(sidecar, None)
        assert election.is_default("booking")
        election = resolve_election(sidecar, {"booking": "record_index"})
        assert election.surface_for("booking") == "record_index"

    def test_incoherent_registry_propagates_when_used(self) -> None:
        sidecar = _sidecar(
            [_records_table("booking")],
            presentation_keys=_INCOHERENT_PRESENTATION_KEYS,
        )
        with pytest.raises(PresentationKeysInvalidError):
            resolve_election(sidecar, {"booking": "presentation_id"})


# ---------------------------------------------------------------------------
# check_surface_declared
# ---------------------------------------------------------------------------


class TestCheckSurfaceDeclared:
    def test_flat_fk_target_key_presentation_id_without_claim_raises(self) -> None:
        """A flat FK `target_key: presentation_id` on a kind with no claim is
        refused, the message naming the edge and the kind."""
        with pytest.raises(ElectionPresentationUndeclared) as excinfo:
            check_surface_declared(
                _entity_sidecar(_ENTITY_PRESENTATION_KEYS),
                "booking",
                "presentation_id",
                "fact_visit.booking_id",
            )
        message = str(excinfo.value)
        assert "fact_visit.booking_id" in message
        assert "kind 'booking'" in message

    def test_claimed_kind_passes(self) -> None:
        check_surface_declared(
            _entity_sidecar(_ENTITY_PRESENTATION_KEYS),
            "entity",
            "presentation_id",
            "fact_visit.entity_id",
        )

    @pytest.mark.parametrize("surface", ["record_id", "record_index"])
    def test_built_in_surfaces_always_pass(self, surface: KeySurface) -> None:
        check_surface_declared(
            _entity_sidecar(), "booking", surface, "fact_visit.booking_id"
        )


# ---------------------------------------------------------------------------
# The election menu and the cross-kind junction member column
# ---------------------------------------------------------------------------


def test_election_menu_has_one_active_line_per_kind() -> None:
    """The rendered `keys:` block carries exactly one active line per kind."""
    lines = render_keys_block(
        propose_key_election(_entity_sidecar(_ENTITY_PRESENTATION_KEYS))
    )
    active = [line for line in lines if line.startswith("  ") and "#" not in line]
    assert active == ["  entity: record_index", "  booking: record_index"]


def test_junction_member_column_typed_over_each_member_kinds_surface() -> None:
    """A junction member column spanning two kinds resolves each member
    kind's own elected surface — the kinds are the field's declared targets —
    rendered VARCHAR."""
    membership: dict[str, object] = {
        "name": "membership__booking__parties",
        "category": "membership",
        "record_kind": "booking",
        "property": "parties",
        "columns": [
            _col("fork_path"),
            _col("record_id"),
            _col("joined_sim_time", "BIGINT"),
            _col("left_sim_time", "BIGINT"),
            _col("join_index", "BIGINT"),
            *member_columns("party", ("entity", "booking")),
        ],
        "rows": 1,
    }
    sidecar = _sidecar(
        [
            _records_table("entity"),
            _records_table("booking", presentation_id=False),
            membership,
        ],
        presentation_keys=_ENTITY_PRESENTATION_KEYS,
    )
    election = resolve_election(
        sidecar, {"entity": "presentation_id", "booking": "record_index"}
    )
    edge = _resolve_member_field_edge(
        sidecar, election, "membership__booking__parties", "party"
    )
    assert edge.per_kind_surfaces == (
        ("booking", "record_index"),
        ("entity", "presentation_id"),
    )
    assert edge.rendered_type == "VARCHAR"


# ---------------------------------------------------------------------------
# Election.surface_for raises KeyError
# ---------------------------------------------------------------------------


class TestElectionKeyErrors:
    def test_surface_for_unknown_kind_raises(self) -> None:
        election = resolve_election(_entity_sidecar(), None)
        with pytest.raises(KeyError):
            election.surface_for("ghost")


# ---------------------------------------------------------------------------
# check_elected_key_unique
# ---------------------------------------------------------------------------


def _minimal_emit(tmp_path: Path) -> Path:
    """An emit with no meaningful records data — check_elected_key_unique
    reads no sidecar table, only `emit.query` over caller-supplied SQL."""
    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.close()
    write_emit(
        tmp_path,
        tables=[
            {
                "name": "records__dummy",
                "category": "records",
                "record_kind": "dummy",
                "columns": [
                    identity_column("fork_path", "VARCHAR"),
                    identity_column("record_id", "VARCHAR"),
                    {"name": "created_sim_time", "type": "BIGINT"},
                    {"name": "active", "type": "BOOLEAN"},
                    {"name": "deactivated_at", "type": "BIGINT"},
                    {"name": "last_mutation_sim_time", "type": "BIGINT"},
                    identity_column("record_index", "BIGINT"),
                ],
                "rows": 0,
            }
        ],
    )
    return tmp_path


class TestCheckElectedKeyUnique:
    def test_passes_on_conformant_relation(self, tmp_path: Path) -> None:
        with open_emit(_minimal_emit(tmp_path)) as emit:
            relation_sql = (
                "SELECT * FROM (VALUES ('r1','ALPHA_1'),('r2','ALPHA_2')) "
                "AS t(record_id, presentation_id)"
            )
            check_elected_key_unique(emit, relation_sql, "presentation_id", "orders.id")

    def test_fails_on_null_inside_consumed_set(self, tmp_path: Path) -> None:
        with open_emit(_minimal_emit(tmp_path)) as emit:
            relation_sql = (
                "SELECT * FROM (VALUES ('r1', CAST(NULL AS VARCHAR)),"
                "('r2','ALPHA_2')) AS t(record_id, presentation_id)"
            )
            with pytest.raises(ElectedKeyDuplicate):
                check_elected_key_unique(
                    emit, relation_sql, "presentation_id", "orders.id"
                )

    def test_fails_duplicated_row_mutated_value(self, tmp_path: Path) -> None:
        with open_emit(_minimal_emit(tmp_path)) as emit:
            relation_sql = (
                "SELECT * FROM (VALUES ('r1','ALPHA_1'),('r1','ALPHA_999')) "
                "AS t(record_id, presentation_id)"
            )
            with pytest.raises(ElectedKeyDuplicate) as excinfo:
                check_elected_key_unique(
                    emit, relation_sql, "presentation_id", "orders.id"
                )
            message = str(excinfo.value)
            assert "orders.id" in message
            assert "presentation_id" in message
            assert "rows=2" in message
            assert "distinct record_id=1" in message
            assert "distinct presentation_id=2" in message
            assert "NULL presentation_id=0" in message


# ---------------------------------------------------------------------------
# build_identity_translation_sql
# ---------------------------------------------------------------------------


def _identity_translation_emit(tmp_path: Path) -> Path:
    """A presentation_id-carrying `device` kind plus a `widget` kind, for
    `build_identity_translation_sql`'s per-surface resolution tests."""
    device_columns: list[dict[str, object]] = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "presentation_id", "type": "VARCHAR"},
        {"name": "created_sim_time", "type": "BIGINT"},
        {"name": "active", "type": "BOOLEAN"},
        {"name": "deactivated_at", "type": "BIGINT"},
        {"name": "last_mutation_sim_time", "type": "BIGINT"},
        identity_column("record_index", "BIGINT"),
    ]
    widget_columns: list[dict[str, object]] = [
        identity_column("fork_path", "VARCHAR"),
        identity_column("record_id", "VARCHAR"),
        {"name": "created_sim_time", "type": "BIGINT"},
        {"name": "active", "type": "BOOLEAN"},
        {"name": "deactivated_at", "type": "BIGINT"},
        {"name": "last_mutation_sim_time", "type": "BIGINT"},
        identity_column("record_index", "BIGINT"),
    ]

    db_path = tmp_path / "run.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute(
        'CREATE TABLE "records__device" ('
        '"fork_path" VARCHAR, "record_id" VARCHAR, "presentation_id" VARCHAR,'
        ' "created_sim_time" BIGINT, "active" BOOLEAN, "deactivated_at" BIGINT,'
        ' "last_mutation_sim_time" BIGINT, "record_index" BIGINT)'
    )
    conn.execute(
        'CREATE TABLE "records__widget" ('
        '"fork_path" VARCHAR, "record_id" VARCHAR, "created_sim_time" BIGINT,'
        ' "active" BOOLEAN, "deactivated_at" BIGINT,'
        ' "last_mutation_sim_time" BIGINT, "record_index" BIGINT)'
    )
    conn.execute(
        'INSERT INTO "records__device" VALUES (?, ?, ?, ?, ?, NULL, ?, ?)',
        ["trunk", "dev1", "DAY_1", 10, True, 10, 0],
    )
    conn.execute(
        'INSERT INTO "records__device" VALUES (?, ?, ?, ?, ?, NULL, ?, ?)',
        ["trunk", "dev2", "NIGHT_1", 10, True, 10, 1],
    )
    conn.execute(
        'INSERT INTO "records__device" VALUES (?, ?, ?, ?, ?, NULL, ?, ?)',
        ["trunk", "dev3", "DAY_2", 20, True, 20, 2],
    )
    conn.execute(
        'INSERT INTO "records__widget" VALUES (?, ?, ?, ?, NULL, ?, ?)',
        ["trunk", "w1", 10, True, 10, 0],
    )
    conn.close()

    write_emit(
        tmp_path,
        tables=[
            {
                "name": "records__device",
                "category": "records",
                "record_kind": "device",
                "columns": device_columns,
                "rows": 3,
            },
            {
                "name": "records__widget",
                "category": "records",
                "record_kind": "widget",
                "columns": widget_columns,
                "rows": 1,
            },
        ],
        branches=[{"fork_path": "trunk", "parent": None, "slice_at": 100}],
    )
    return tmp_path


def _elected_values(emit: Emit, sql: str) -> dict[str, str]:
    """Execute an identity-translation SELECT, keyed by record_id."""
    result: dict[str, str] = {}
    for record_id, elected_value in emit.query(sql, ()):
        assert isinstance(record_id, str)
        assert isinstance(elected_value, str)
        result[record_id] = elected_value
    return result


class TestBuildIdentityTranslationSql:
    def test_uniform_record_id_is_identity_projection(self, tmp_path: Path) -> None:
        with open_emit(_identity_translation_emit(tmp_path)) as emit:
            sql = build_identity_translation_sql(
                emit.sidecar, "trunk", "widget", "record_id"
            )
            rows = _elected_values(emit, sql)
        assert rows == {"w1": "w1"}

    def test_record_index_digit_rendered(self, tmp_path: Path) -> None:
        with open_emit(_identity_translation_emit(tmp_path)) as emit:
            sql = build_identity_translation_sql(
                emit.sidecar,
                "trunk",
                "device",
                "record_index",
            )
            rows = _elected_values(emit, sql)
        assert rows == {"dev1": "0", "dev2": "1", "dev3": "2"}

    def test_presentation_id_via_presentation_key_derivation(
        self, tmp_path: Path
    ) -> None:
        with open_emit(_identity_translation_emit(tmp_path)) as emit:
            sql = build_identity_translation_sql(
                emit.sidecar,
                "trunk",
                "device",
                "presentation_id",
            )
            rows = _elected_values(emit, sql)
        assert rows == {"dev1": "DAY_1", "dev2": "NIGHT_1", "dev3": "DAY_2"}

    def test_every_record_of_kind_appears_exactly_once(self, tmp_path: Path) -> None:
        with open_emit(_identity_translation_emit(tmp_path)) as emit:
            sql = build_identity_translation_sql(
                emit.sidecar,
                "trunk",
                "device",
                "record_id",
            )
            rows = emit.query(sql, ())
        assert len(rows) == 3
        assert {r[0] for r in rows} == {"dev1", "dev2", "dev3"}


# ---------------------------------------------------------------------------
# surface_type / rendered_reference_type — the shared rendered-type rule
# ---------------------------------------------------------------------------


def _typed_presentation_sidecar() -> Sidecar:
    """`entity` declares a VARCHAR presentation_id, `booking` a BIGINT one."""
    booking = _records_table("booking", presentation_id=False)
    booking_columns = booking["columns"]
    assert isinstance(booking_columns, list)
    booking_columns.insert(2, _col("presentation_id", "BIGINT"))
    return _sidecar([_records_table("entity"), booking])


class TestSurfaceType:
    @pytest.mark.parametrize(
        ("kind", "surface", "expected"),
        [
            ("entity", "record_id", "VARCHAR"),
            ("entity", "record_index", "BIGINT"),
            ("entity", "presentation_id", "VARCHAR"),
            ("booking", "presentation_id", "BIGINT"),
        ],
    )
    def test_each_surface_renders_its_type(
        self, kind: str, surface: KeySurface, expected: str
    ) -> None:
        """record_id VARCHAR, record_index BIGINT, presentation_id as declared."""
        assert surface_type(_typed_presentation_sidecar(), kind, surface) == expected


class TestRenderedReferenceType:
    def test_one_target_renders_its_surface_type(self) -> None:
        """A single target's surface type is the column's type."""
        sidecar = _typed_presentation_sidecar()
        assert rendered_reference_type(sidecar, (("entity", "record_index"),)) == (
            "BIGINT"
        )

    def test_two_targets_sharing_a_type_render_it(self) -> None:
        """record_index and a BIGINT presentation_id share BIGINT."""
        sidecar = _typed_presentation_sidecar()
        per_kind: tuple[tuple[str, KeySurface], ...] = (
            ("entity", "record_index"),
            ("booking", "presentation_id"),
        )
        assert rendered_reference_type(sidecar, per_kind) == "BIGINT"

    def test_differing_types_render_varchar(self) -> None:
        """record_index beside record_id falls back to VARCHAR."""
        sidecar = _typed_presentation_sidecar()
        per_kind: tuple[tuple[str, KeySurface], ...] = (
            ("entity", "record_index"),
            ("booking", "record_id"),
        )
        assert rendered_reference_type(sidecar, per_kind) == "VARCHAR"

    def test_no_target_renders_varchar(self) -> None:
        """A column with no declared target renders VARCHAR."""
        assert rendered_reference_type(_typed_presentation_sidecar(), ()) == "VARCHAR"
