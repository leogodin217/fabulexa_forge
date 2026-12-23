"""The dimensional windowed compile: the pre-change rows, at a lower peak.

Identity: a day drip of the recipe emit (bounded with `slice_emit` at the end
of day 4: four day-windows) under a config holding type-1 dims (`snapshot`), a
type-2 dim and records facts (`upsert`) and a history fact (`append`);
`fact_patient_care` reads the `patient` presenter at several sites (its
row-ordinal grain and each fk's per-row reference path), each read resolving
to the horizon's staged relation. Every window's specs from
`build_query_specs(..., window=w)` are checked against the composition the
windowed compile used before this change, rebuilt here from public pieces: the
full-export compile over the truncated tape at each horizon with the tape's
`base_relations` (its staged relations registered on the emit), and
`compose_window_delta_sql` over the declared columns for every delta-bearing
table.

Memory: a wide builder emit whose history fact reads one presenter at three
sites; its windowed spec's DuckDB peak buffer memory against its one-shot's.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from _support.query_peak import measure_query_peak
from _support.slice_emit import slice_emit
from derivations._fold_emits import write_wide_fold_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, IncrementalConfig
from fabulexa_forge.derivations import open_truncated_tape, require_single_branch
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.windowing import window_delivery_class
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.horizon import compose_window_delta_sql
from fabulexa_forge.incremental.windows import Window, derive_window
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.staging import STAGED_SCHEMA_PREFIX

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import DimensionalConfig
    from fabulexa_forge.exporters.election import Election
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.reader.emit import Emit

#: The recipe emit's data spans instants 0..3 days; sliced at the end of day 4
#: a day drip drains after four windows.
_TAPE_END = 4 * DAY - 1
_WINDOWS = 4

_CONFIG = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "dim_doctor",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "doctor"},
                    "key": ["doctor_id"],
                    "columns": [
                        {"name": "doctor_id", "from": "record_id"},
                        {"name": "name", "from": "prop__name"},
                    ],
                },
                {
                    "name": "dim_patient",
                    "role": "dim",
                    "scd": "type2",
                    "source": {"grain": "records", "kind": "patient"},
                    "key": ["patient_id", "valid_from"],
                    "columns": [
                        {"name": "patient_id", "from": "record_id"},
                        {"name": "status", "from": "prop__status"},
                        {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
                        {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
                    ],
                },
                {
                    "name": "dim_staff",
                    "role": "dim",
                    "scd": "type1",
                    "source": {"grain": "records", "kind": "staff"},
                    "key": ["staff_id"],
                    "columns": [{"name": "staff_id", "from": "record_id"}],
                },
                {
                    "name": "fact_patient_care",
                    "role": "fact",
                    "source": {"grain": "records", "kind": "patient"},
                    "key": ["patient_id"],
                    "columns": [
                        {"name": "patient_id", "from": "record_id"},
                        {"name": "status", "from": "prop__status"},
                        {
                            "name": "primary_staff_fk",
                            "fk": {
                                "to": "dim_staff",
                                "via": "reference",
                                "path": ["prop__primary_staff_id"],
                            },
                        },
                        {
                            "name": "backup_staff_fk",
                            "fk": {
                                "to": "dim_staff",
                                "via": "reference",
                                "path": ["prop__backup_staff_id"],
                            },
                        },
                    ],
                },
                {
                    "name": "fact_admission",
                    "role": "fact",
                    "source": {"grain": "records", "kind": "admission"},
                    "key": ["admission_id"],
                    "columns": [
                        {"name": "admission_id", "from": "record_id"},
                        {"name": "ward", "from": "prop__ward"},
                        {"name": "admitted_at", "from": "created_sim_time"},
                        {"name": "discharged_at", "from": "deactivated_at"},
                    ],
                },
                {
                    "name": "fact_status_event",
                    "role": "fact",
                    "source": {
                        "grain": "history_point",
                        "kind": "patient",
                        "property": "status",
                    },
                    "key": ["patient_id", "event_time"],
                    "columns": [
                        {"name": "patient_id", "from": "record_id"},
                        {"name": "event_time", "from": "sim_time"},
                        {"name": "status_value", "from": "value"},
                        {
                            "name": "doctor_fk",
                            "fk": {"to": "dim_doctor", "via": "reference"},
                        },
                    ],
                },
            ]
        },
        "incremental": {"period": "day"},
    }
)


def _dimensional(config: ExportConfig) -> DimensionalConfig:
    assert config.dimensional is not None
    return config.dimensional


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe emit with `slice_at` bounding its data (the drip's drain point)."""
    recipe_emit = tmp_path_factory.mktemp("recipe_emit")
    build_recipe_emit(recipe_emit)
    return slice_emit(
        recipe_emit, tmp_path_factory.mktemp("bounded") / "emit", _TAPE_END
    )


@pytest.fixture(scope="module")
def emit(emit_dir: Path) -> Iterator[Emit]:
    with open_emit(emit_dir) as opened:
        yield opened


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The emit's own `runtime` anchor, resolved the way the CLI does."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None, "the recipe emit declares a runtime block"
    return anchor


def _windows(emit: Emit) -> list[Window]:
    """The day drip's windows, in cursor order."""
    assert _CONFIG.incremental is not None
    incremental: IncrementalConfig = _CONFIG.incremental
    return [derive_window(k, incremental, _anchor(emit)) for k in range(_WINDOWS)]


def _horizon_specs(emit: Emit, election: Election, at_sim_time: int) -> list[QuerySpec]:
    """The full-export compile over the truncated tape at one horizon, its
    staged relations registered on `emit` (the emit that runs the specs)."""
    tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), at_sim_time
    )
    emit.register_staged(tape.staged)
    return build_query_specs(
        emit.with_sidecar(tape.sidecar),
        _dimensional(_CONFIG),
        _anchor(emit),
        None,
        discard_notice_sink,
        tape.base_relations,
        election=election,
        tables=None,
    )


def _pre_change_specs(emit: Emit, window: Window) -> list[QuerySpec]:
    """The windowed specs as the horizon compile composed them before the change."""
    config = _dimensional(_CONFIG)
    election = resolve_election(emit.sidecar, _CONFIG.keys)
    end_specs = _horizon_specs(emit, election, window.end_ns - 1)
    start_specs = _horizon_specs(emit, election, window.start_ns - 1)
    specs: list[QuerySpec] = []
    for table_decl, end_spec, start_spec in zip(
        config.tables, end_specs, start_specs, strict=True
    ):
        delivery = window_delivery_class(table_decl, config, emit.sidecar)
        if delivery == "snapshot":
            specs.append(replace(end_spec, write_mode="replace"))
            continue
        specs.append(
            replace(
                end_spec,
                parts=(
                    compose_window_delta_sql(
                        end_spec.sql,
                        start_spec.sql,
                        [col.name for col in table_decl.columns],
                    ),
                ),
                write_mode=delivery,
                upsert_key=tuple(table_decl.key) if delivery == "upsert" else None,
            )
        )
    return specs


def _windowed_specs(emit: Emit, window: Window) -> list[QuerySpec]:
    """The windowed compile under test."""
    return build_query_specs(
        emit,
        _dimensional(_CONFIG),
        _anchor(emit),
        window,
        discard_notice_sink,
        None,
        election=resolve_election(emit.sidecar, _CONFIG.keys),
        tables=None,
    )


def test_fixture_covers_every_delivery_class(emit: Emit) -> None:
    """The config holds a snapshot, an upsert and an append table."""
    config = _dimensional(_CONFIG)
    classes = {
        window_delivery_class(table_decl, config, emit.sidecar)
        for table_decl in config.tables
    }
    assert classes == {"snapshot", "upsert", "append"}


def test_every_window_delivers_the_pre_change_rows(emit: Emit) -> None:
    """Each spec's rows, in order, equal the pre-change composition's."""
    delivered_any = False
    for window in _windows(emit):
        expected = _pre_change_specs(emit, window)
        actual = _windowed_specs(emit, window)
        assert [s.table_name for s in actual] == [s.table_name for s in expected]
        for got, want in zip(actual, expected, strict=True):
            got_rows = emit.query(got.sql, ())
            assert got_rows == emit.query(want.sql, ()), (window.label, got.table_name)
            delivered_any = delivered_any or bool(got_rows)
    assert delivered_any


def test_fixture_reaches_the_staged_binding(emit: Emit) -> None:
    """`fact_patient_care` reads the patient presenter at several sites, so
    the identity test covers a multi-read query over the staged relation, not
    only a single-read one (the history fact `fact_status_event`, one read of
    each presenter). Every read resolves to the end horizon's staged relation
    (`staged_reference`), not a recipe re-derived per statement, and no CTE
    is declared ``MATERIALIZED``: staging replaced that binding.

    The type-2 `dim_patient` reads it at several sites too: its static
    columns join the records rows numbered by the fold spine
    (`build_records_row_ordinal_sql`, four reads of `records__patient`)
    where they joined the one-read reader relation before closing versions
    (Decision 23)."""
    window = _windows(emit)[1]
    end_tape = open_truncated_tape(
        emit.sidecar, require_single_branch(emit.sidecar), window.end_ns - 1
    )
    staged_patient = (
        f'"records__patient" AS ({end_tape.base_relations["records__patient"]})'
    )
    assert end_tape.base_relations["records__patient"].startswith(
        f"SELECT * FROM {STAGED_SCHEMA_PREFIX}"
    )
    by_name = {spec.table_name: spec.sql for spec in _windowed_specs(emit, window)}
    for name in ("fact_patient_care", "dim_patient", "fact_status_event"):
        assert staged_patient in by_name[name], name
        assert "AS MATERIALIZED" not in by_name[name], name


def test_every_window_keeps_the_pre_change_write_metadata(emit: Emit) -> None:
    """write_mode, upsert_key, table_name, column names and types equal the
    pre-change specs'."""
    for window in _windows(emit):
        expected = _pre_change_specs(emit, window)
        actual = _windowed_specs(emit, window)
        for got, want in zip(actual, expected, strict=True):
            assert (got.table_name, got.write_mode, got.upsert_key) == (
                want.table_name,
                want.write_mode,
                want.upsert_key,
            )
            got_schema = emit.query_typed(got.sql, ()).data.schema
            assert got_schema.equals(emit.query_typed(want.sql, ()).data.schema)


#: The memory fixture: one wide kind (`write_wide_fold_emit`), every property
#: tracked, so its truncated records presenter derives one as-of rank over
#: history per property; three type-1 dims on it and a history fact whose three
#: fks each read the presenter — three reads per horizon.
_WIDE_KIND = "host"
_WIDE_WINDOW = Window(index=None, start_ns=60, end_ns=80, label="")
_WIDE_FACT = "fact_p00"
#: 4.87x above the shipped ratio (test docstring).
_PEAK_RATIO_LIMIT = 15.0


def _wide_config() -> DimensionalConfig:
    """Three type-1 dims on the wide kind and a history fact with an fk to each."""
    dims = [
        {
            "name": name,
            "role": "dim",
            "scd": "type1",
            "source": {"grain": "records", "kind": _WIDE_KIND},
            "key": ["host_id"],
            "columns": [{"name": "host_id", "from": "record_id"}],
        }
        for name in ("dim_a", "dim_b", "dim_c")
    ]
    fact = {
        "name": _WIDE_FACT,
        "role": "fact",
        "source": {
            "grain": "history_interval",
            "kind": _WIDE_KIND,
            "property": "p00",
        },
        "key": ["a_fk", "changed_at"],
        "columns": [
            *(
                {"name": f"{dim[-1]}_fk", "fk": {"to": dim, "via": "reference"}}
                for dim in ("dim_a", "dim_b", "dim_c")
            ),
            {"name": "changed_at", "from": "sim_time"},
        ],
    }
    return _dimensional(
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": {"tables": [*dims, fact]},
            }
        )
    )


@pytest.fixture(scope="module")
def wide_emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """12 records of one kind, 12 tracked properties, 20 changes each in (0, 200)."""
    dest = tmp_path_factory.mktemp("wide_emit")
    write_wide_fold_emit(
        dest,
        kind=_WIDE_KIND,
        records=12,
        tracked_count=12,
        changes_per_property=20,
        seed=7,
    )
    return dest


def _fact_parts(emit_dir: Path, window: Window | None) -> tuple[str, ...]:
    """The wide fact's compiled parts: windowed, or the one-shot when None."""
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            _wide_config(),
            None,
            window,
            discard_notice_sink,
            None,
            election=resolve_election(emit.sidecar, None),
            tables=[_WIDE_FACT],
        )
    (spec,) = specs
    return spec.parts


def test_windowed_fact_peak_stays_near_its_one_shot(
    wide_emit_dir: Path, tmp_path: Path
) -> None:
    """The windowed fact's DuckDB peak buffer memory, on one thread, is at most
    `_PEAK_RATIO_LIMIT` times its one-shot spec's.

    The fact reads the wide presenter at three sites per horizon; each
    horizon's base relations are read from its truncated tape's staged
    relations, each built once before the parts run, the build statements
    counted in the peak. Shipped: 50,094,080 / 16,252,928 bytes = 3.08; the
    limit sits 4.87x above it.

    Guards against: the windowed fact peaking past the limit of its one-shot.
    """
    with open_emit(wide_emit_dir) as emit:
        sidecar = emit.sidecar
    fork_path = require_single_branch(sidecar)
    staged = [
        relation
        for horizon in (_WIDE_WINDOW.end_ns - 1, _WIDE_WINDOW.start_ns - 1)
        for relation in open_truncated_tape(sidecar, fork_path, horizon).staged
    ]
    windowed, _ = measure_query_peak(
        wide_emit_dir,
        _fact_parts(wide_emit_dir, _WIDE_WINDOW),
        staged,
        tmp_path / "w.json",
    )
    one_shot, _ = measure_query_peak(
        wide_emit_dir, _fact_parts(wide_emit_dir, None), (), tmp_path / "o.json"
    )
    assert windowed / one_shot <= _PEAK_RATIO_LIMIT, (windowed, one_shot)
