"""Tests for dimensional key election at FK-render and engine-guard time:
an FK edge rendering its target kind's elected surface (inherited or an
explicit `target_key` override), `correlation:` columns staying verbatim
under any election, the dim-key agreement gate, the engine's render-time
uniqueness guard (the dim-side leg), and `ExportConfig.keys` threading
through the incremental driver and tier-2 shaped playback
(`exporters/dimensional/fk.py`, `validation.py`, `engine.py`,
`incremental/driver.py`, `playback/shaped.py`).

`build_query_specs` is the single compile entry point every rendering /
gating test goes through (mirroring `test_fk.py`); the engine-guard and
threading sections go through `build_query_specs`, the incremental driver's
`export_window` / `export_incremental_next`, and
`playback.shaped.open_shaped_playback` respectively, since the guard and the
threading are engine/driver-level concerns.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest
from _support.emit_rows import structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    key_space,
    partition_key,
    reference_columns,
    write_emit,
)

from fabulexa_forge.config.models import (
    ColumnDecl,
    DimensionalConfig,
    ExportConfig,
    FkClause,
    SourceDecl,
    TableDecl,
)
from fabulexa_forge.errors import (
    ElectedKeyDuplicate,
    ElectionDimKeyDisagrees,
    IncrementalFingerprintMismatch,
)
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

# ---------------------------------------------------------------------------
# Config-building helpers (mirrors test_fk.py's `_dim` / `_fact` / `_fk_col`)
# ---------------------------------------------------------------------------


def _from_col(name: str, src: str) -> ColumnDecl:
    return ColumnDecl(name=name, **{"from": src})


def _fk_col(name: str, to: str, via: str, **kwargs: object) -> ColumnDecl:
    return ColumnDecl(name=name, fk=FkClause(to=to, via=via, **kwargs))


def _dim_entity(key_from: str) -> TableDecl:
    """The `dim_entity` dim over the whole `entity` kind, keyed `from: key_from`."""
    return TableDecl(
        name="dim_entity",
        role="dim",
        scd="type1",
        key=["entity_key"],
        source=SourceDecl(grain="records", kind="entity"),
        columns=[ColumnDecl(name="entity_key", **{"from": key_from})],
    )


def _fact_booking(*cols: ColumnDecl) -> TableDecl:
    return TableDecl(
        name="fact_booking",
        role="fact",
        key=["booking_key"],
        source=SourceDecl(grain="records", kind="booking"),
        columns=[
            _from_col("booking_key", "record_id"),
            # Projects the records grain's window key — required for the
            # windowed (Threading section) invocations; harmless elsewhere.
            _from_col("mutated_at", "last_mutation_sim_time"),
            *cols,
        ],
    )


def star_config() -> DimensionalConfig:
    """`dim_entity` keyed on presentation_id, plus a fact whose fk edge to it
    inherits the elected surface."""
    return DimensionalConfig(
        tables=[
            _dim_entity("presentation_id"),
            _fact_booking(_fk_col("entity_id", "dim_entity", "reference")),
        ]
    )


# ---------------------------------------------------------------------------
# Primary fixture: entity (presentation_keys-claimed) + booking (reference FK)
# ---------------------------------------------------------------------------

_ENTITY = TypeDecl(
    name="entity",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    presentation_id_type="VARCHAR",
)

_BOOKING = TypeDecl(
    name="booking",
    role="fact",
    origins=(OriginDecl("listed", "listed"),),
    properties=reference_columns(
        "entity_id", "entity", history_tracked=False, temporal_class="constant"
    ),
)


_ENTITY_PRESENTATION_KEYS: dict[str, object] = {
    "entity": {
        "key": partition_key(key_space("counter", prefix="ENT_", width=3, start=1))
    }
}

#: The election used across the rendering / dim-key-agreement / threading
#: tests: `entity` elects presentation_id (claimed in the registry).
_ENTITY_ELECTION_KEYS: dict[str, object] = {"entity": "presentation_id"}


def _booking_row(
    record_id: str,
    record_index: int,
    sim_time: int,
    entity_id: str | None,
    ref_index: int | None,
) -> dict[str, object]:
    return {
        **structural_row(record_id, record_index, sim_time, sim_time, "listed", None),
        "prop__entity_id": entity_id,
        "ref_index__entity_id": ref_index,
    }


def build_star_emit(
    tmp_path: Path,
    *,
    duplicate_presentation_id: bool = False,
    dangled_booking: bool = False,
) -> Path:
    """entity + booking (reference to entity).

    entity: e1 (presentation_id 'ENT_001'), e2 ('ENT_002', or 'ENT_001' when
    `duplicate_presentation_id` — a genuine elected-key duplicate the
    render-time guard must catch).

    booking: b1 -> e1, b2 -> e2, b3 -> no entity (absent property), and with
    `dangled_booking` b4 -> 'e999' (no such entity record).
    """
    e2_pid = "ENT_001" if duplicate_presentation_id else "ENT_002"
    bookings = [
        _booking_row("b1", 0, 20, "e1", 0),
        _booking_row("b2", 1, 21, "e2", 1),
        _booking_row("b3", 2, 22, None, None),
    ]
    if dangled_booking:
        bookings.append(_booking_row("b4", 3, 23, "e999", 999))
    write_emit(
        tmp_path,
        types=[_ENTITY, _BOOKING],
        rows={
            "records__entity": [
                {
                    **structural_row("e1", 0, 10, 10, "listed", None),
                    "presentation_id": "ENT_001",
                },
                {
                    **structural_row("e2", 1, 10, 10, "listed", None),
                    "presentation_id": e2_pid,
                },
            ],
            "records__booking": bookings,
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 1000, "replication": ""}
        ],
        extra={"presentation_keys": _ENTITY_PRESENTATION_KEYS},
    )
    return tmp_path


# ---------------------------------------------------------------------------
# FK rendering: correlation stays verbatim; explicit presentation_id override
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="b4 names e999, which no entity row holds: a correlation column "
    "projecting a dangled reference verbatim is the subject",
)
def test_correlation_column_stays_verbatim_record_id_space(tmp_path: Path) -> None:
    """A `correlation:` column projects the raw base-layer value untouched —
    never joined, never resolved through the election — even for a dangled
    reference."""
    emit_dir = build_star_emit(tmp_path, dangled_booking=True)
    config = DimensionalConfig(
        tables=[
            _dim_entity("presentation_id"),
            _fact_booking(
                ColumnDecl(name="raw_entity_ref", correlation="prop__entity_id"),
                _fk_col("entity_id", "dim_entity", "reference"),
            ),
        ]
    )
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, _ENTITY_ELECTION_KEYS)
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            election=election,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_booking")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    by_id = dict(zip(rows["booking_key"], rows["raw_entity_ref"]))
    assert by_id["b1"] == "e1"
    assert by_id["b2"] == "e2"
    assert by_id["b3"] is None
    assert by_id["b4"] == "e999"  # dangled — correlation never resolves it


def test_explicit_presentation_id_subsumption_no_keys_block(tmp_path: Path) -> None:
    """target_key: presentation_id renders presentation codes with no `keys` block
    at all — the pre-election subsumption."""
    emit_dir = build_star_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="dimensional",
        dimensional=DimensionalConfig(
            tables=[
                _dim_entity("presentation_id"),
                _fact_booking(
                    _fk_col(
                        "entity_id",
                        "dim_entity",
                        "reference",
                        target_key="presentation_id",
                    )
                ),
            ]
        ),
    )
    assert config.keys is None
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, config.keys)
        assert config.dimensional is not None
        specs = build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            election=election,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_booking")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    by_id = dict(zip(rows["booking_key"], rows["entity_id"]))
    assert by_id["b1"] == "ENT_001"


# ---------------------------------------------------------------------------
# Dim-key agreement
# ---------------------------------------------------------------------------


def test_dim_key_agreement_violation_raises(tmp_path: Path) -> None:
    """A dim keyed `from: record_id` disagrees with an inherited (non-
    default) edge surface."""
    emit_dir = build_star_emit(tmp_path)
    config = DimensionalConfig(
        tables=[
            _dim_entity("record_id"),
            _fact_booking(_fk_col("entity_id", "dim_entity", "reference")),
        ]
    )
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, _ENTITY_ELECTION_KEYS)
        with pytest.raises(ElectionDimKeyDisagrees, match="dim_entity"):
            build_query_specs(
                emit,
                config,
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                election=election,
                tables=None,
            )


def test_dim_key_agreement_explicit_target_key_escapes(tmp_path: Path) -> None:
    """An explicit target_key on the edge escapes the dim-key agreement gate
    even though the dim is keyed `from: record_id` — it still renders the
    resolved surface."""
    emit_dir = build_star_emit(tmp_path)
    config = DimensionalConfig(
        tables=[
            _dim_entity("record_id"),
            _fact_booking(
                _fk_col(
                    "entity_id",
                    "dim_entity",
                    "reference",
                    target_key="presentation_id",
                )
            ),
        ]
    )
    with open_emit(emit_dir) as emit:
        election = resolve_election(emit.sidecar, _ENTITY_ELECTION_KEYS)
        specs = build_query_specs(
            emit,
            config,
            None,
            None,
            notice_sink=discard_notice_sink,
            base_relations=None,
            election=election,
            tables=None,
        )
        fact_spec = next(s for s in specs if s.table_name == "fact_booking")
        rows = emit.query_typed(fact_spec.sql, ()).data.to_pydict()

    by_id = dict(zip(rows["booking_key"], rows["entity_id"]))
    assert by_id["b1"] == "ENT_001"


# ---------------------------------------------------------------------------
# Engine: the render-time uniqueness guard (the dim-side leg)
# ---------------------------------------------------------------------------


@pytest.mark.nonconformant_emit(
    checks={"C25"},
    reason="the duplicated presentation_id is the guard's subject",
)
def test_guard_catches_genuine_duplicate_within_population(tmp_path: Path) -> None:
    """A genuine elected-key duplicate within the kind fails — the guard
    covers the FK relation and the dim-side leg (dim_entity
    is keyed `from: presentation_id`, the surface the inbound edge
    resolved)."""
    emit_dir = build_star_emit(tmp_path, duplicate_presentation_id=True)
    with open_emit(emit_dir) as emit:
        with pytest.raises(ElectedKeyDuplicate):
            build_query_specs(
                emit,
                star_config(),
                None,
                None,
                notice_sink=discard_notice_sink,
                base_relations=None,
                election=resolve_election(emit.sidecar, _ENTITY_ELECTION_KEYS),
                tables=None,
            )


# ---------------------------------------------------------------------------
# Threading: the incremental driver and tier-2 shaped playback
# ---------------------------------------------------------------------------


def test_incremental_driver_export_window_threads_election(tmp_path: Path) -> None:
    """`incremental.driver.export_window` resolves `ExportConfig.keys` into
    an election and threads it to the dimensional compile — a keyed
    windowed export renders the elected surface."""
    emit_dir = build_star_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="dimensional",
        keys=_ENTITY_ELECTION_KEYS,
        dimensional=star_config(),
    )
    out = tmp_path / "out.duckdb"
    window = Window(index=None, start_ns=0, end_ns=1_000, label="w")
    with open_emit(emit_dir) as emit:
        export_window(
            emit,
            config,
            out,
            "duckdb",
            None,
            window,
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )

    conn = duckdb.connect(str(out), read_only=True)
    try:
        row = conn.execute(
            'SELECT "entity_id" FROM "fact_booking" WHERE "booking_key" = ?', ["b1"]
        ).fetchone()
    finally:
        conn.close()
    assert row is not None and row[0] == "ENT_001"


def test_shaped_playback_threads_election_into_window_and_state(tmp_path: Path) -> None:
    """`playback.shaped.open_shaped_playback` resolves `config.keys` once
    and threads it to both the windowed compile and the state() compile —
    both render the elected surface."""
    emit_dir = build_star_emit(tmp_path)
    config = ExportConfig(
        title="Test export",
        mode="dimensional",
        keys=_ENTITY_ELECTION_KEYS,
        dimensional=star_config(),
    )
    with open_emit(emit_dir) as emit:
        playback = open_shaped_playback(emit, config, None, discard_notice_sink)
        windowed = playback.window(0, 1_000)
        stated = playback.state(1_000)

    fact_windowed = next(t for t in windowed if t.name == "fact_booking")
    fact_stated = next(t for t in stated if t.name == "fact_booking")
    windowed_rows = dict(
        zip(
            fact_windowed.table.column("booking_key").to_pylist(),
            fact_windowed.table.column("entity_id").to_pylist(),
        )
    )
    stated_rows = dict(
        zip(
            fact_stated.table.column("booking_key").to_pylist(),
            fact_stated.table.column("entity_id").to_pylist(),
        )
    )
    assert windowed_rows["b1"] == "ENT_001"
    assert stated_rows["b1"] == "ENT_001"


def test_keys_field_changes_incremental_fingerprint(tmp_path: Path) -> None:
    """`keys` participates in the config fingerprint as an ordinary field —
    flipping it mid-drip trips the existing mismatch rule."""
    emit_dir = build_star_emit(tmp_path)
    dimensional = star_config()
    keyed = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "keys": _ENTITY_ELECTION_KEYS,
            "dimensional": dimensional.model_dump(by_alias=True),
            "incremental": {"sim_period_ns": 500},
        }
    )
    unkeyed = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": dimensional.model_dump(by_alias=True),
            "incremental": {"sim_period_ns": 500},
        }
    )
    out = tmp_path / "wh.duckdb"

    with open_emit(emit_dir) as emit:
        export_incremental_next(
            emit,
            keyed,
            out,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )

    with open_emit(emit_dir) as emit:
        with pytest.raises(IncrementalFingerprintMismatch):
            export_incremental_next(
                emit,
                unkeyed,
                out,
                "duckdb",
                None,
                discard_notice_sink,
                None,
                supplements=(),
            )
