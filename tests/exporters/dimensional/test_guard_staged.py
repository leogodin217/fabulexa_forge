"""The date-range guard reads a staged result (`stage_guarded_specs`).

Every guarded part is staged once as a single-read relation: the guard probes
it, the write (full export, a window) or the shaped ask reads it, and the fact
query runs once. Covers: a violation still refuses before any output exists;
the written rows equal the unstaged write's, in order, under csv and duckdb; a
window's write; a shaped ask; two tables of identical SQL staged apart; and
the store's bound over many asks, refused and answered.

Uses the `date-dimension` recipe's config and emit, sliced at `_TAPE_END`
(the fixture `tests/incremental/test_date_dimension.py` uses).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
from _support.notices import discard_notice_sink
from _support.slice_emit import slice_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import DateDimensionConfig, IncrementalConfig
from fabulexa_forge.errors import DateRefOutOfRange
from fabulexa_forge.exporters.date_dimension import stage_guarded_specs
from fabulexa_forge.exporters.dimensional import engine
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
    export_dimensional,
)
from fabulexa_forge.exporters.query_spec import query_spec_arrow
from fabulexa_forge.incremental import driver
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window, parse_range
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader import staging
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.staging import StagingStore, staged_reference

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation

_RECIPE_CONFIG_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "examples"
    / "recipes"
    / "date-dimension"
    / "config.yaml"
)

#: The recipe emit's data spans days 1..3; a slice at the end of day 4 bounds
#: every instant.
_TAPE_END = 4 * DAY - 1

_GUARDED_MARK = "/* range-guarded table "


def _sliced_recipe_emit(tmp_path: Path) -> Path:
    """The date-dimension recipe's own emit, sliced at `_TAPE_END`."""
    raw = tmp_path / "raw"
    build_recipe_emit(raw)
    return slice_emit(raw, tmp_path / "emit", _TAPE_END)


def _recipe_config(date_dimension: DateDimensionConfig | None = None) -> "ExportConfig":
    """The recipe's config, day cadence, optionally with a narrowed range."""
    config = load_export_config(_RECIPE_CONFIG_PATH)
    update: dict[str, object] = {"incremental": IncrementalConfig(period="day")}
    if date_dimension is not None:
        update["date_dimension"] = date_dimension
    return config.model_copy(update=update)


def _out_of_range() -> DateDimensionConfig:
    """A range excluding the third day's event date (2024-01-04)."""
    return DateDimensionConfig.model_validate(
        {"from": "1985-01-01", "to": "2024-01-03"}
    )


def _anchor_for(emit: "Emit") -> "EffectiveAnchor":
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _identity(specs: "list[QuerySpec]") -> "list[QuerySpec]":
    """`stage_guarded_specs` switched off: the unstaged path's specs."""
    return list(specs)


class _Recorder:
    """Every statement read under the staging store, and every relation built."""

    def __init__(self) -> None:
        self.reads: list[str] = []
        self.builds: list[str] = []


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> _Recorder:
    """Record `StagingStore.reading`'s statements and `staging._build`'s
    relations for the test's duration."""
    record = _Recorder()
    reading = StagingStore.reading
    build = staging._build

    def recording_reading(
        self: StagingStore,
        conn: "duckdb.DuckDBPyConnection",
        sql: str,
        consumes: bool,
    ) -> "AbstractContextManager[None]":
        record.reads.append(sql)
        return reading(self, conn, sql, consumes)

    def recording_build(
        conn: "duckdb.DuckDBPyConnection", relation: "StagedRelation"
    ) -> None:
        record.builds.append(relation.name)
        build(conn, relation)

    monkeypatch.setattr(StagingStore, "reading", recording_reading)
    monkeypatch.setattr(staging, "_build", recording_build)
    return record


def _guarded_names(specs: "list[QuerySpec]") -> list[str]:
    """The names of the guarded relations the staged specs carry."""
    return [
        relation.name
        for spec in specs
        for relation in spec.staged
        if _GUARDED_MARK in relation.statements[0]
    ]


def _guarded_left(emit: "Emit") -> list[str]:
    """The guarded relations still registered on the emit's store."""
    return [
        name
        for name, relation in emit._staging.registered.items()
        if _GUARDED_MARK in relation.statements[0]
    ]


def _assert_fact_query_ran_once(record: _Recorder, staged: "list[QuerySpec]") -> None:
    """Each guarded relation was built once, and no statement read through the
    store ran a guarded part's own SQL (the guard and the write read the
    staged reference)."""
    guarded = _guarded_names(staged)
    assert guarded
    assert all(record.builds.count(name) == 1 for name in guarded)
    assert not any(_GUARDED_MARK in sql for sql in record.reads)


# ---------------------------------------------------------------------------
# stage_guarded_specs
# ---------------------------------------------------------------------------


def test_only_guarded_specs_are_staged(tmp_path: Path) -> None:
    """A spec with a `dim_date` column has each part replaced by a staged
    reference to a single-read relation it carries; a spec without one is
    returned unchanged."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    config = _recipe_config()
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            config.dimensional,
            _anchor_for(emit),
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
    plain = replace(specs[0], table_name="plain", references={})
    staged = stage_guarded_specs([*specs, plain])
    assert staged[-1] is plain
    for before, after in zip(specs, staged[:-1], strict=True):
        guarded = after.staged[len(before.staged) :]
        assert after.staged[: len(before.staged)] == before.staged
        assert [r.single_read for r in guarded] == [True] * len(before.parts)
        assert all(r.horizon is None for r in guarded)
        assert after.parts == tuple(staged_reference(r) for r in guarded)
        assert all(
            part in r.statements[0]
            for part, r in zip(before.parts, guarded, strict=True)
        )


def test_tables_of_identical_sql_stage_apart(tmp_path: Path) -> None:
    """Two tables compiled to identical SQL get two relations, each read by
    its own write."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    config = _recipe_config()
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        (spec, *_) = build_query_specs(
            emit,
            config.dimensional,
            _anchor_for(emit),
            None,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        twin = replace(spec, table_name=f"{spec.table_name}_twin")
        staged = stage_guarded_specs([spec, twin])
        assert len(set(_guarded_names(staged))) == 2 * len(spec.parts)
        first, second = (query_spec_arrow(emit, s) for s in staged)
    assert first.equals(second)


# ---------------------------------------------------------------------------
# Full export
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_violation_refuses_before_any_output(
    tmp_path: Path, fmt: "Literal['csv', 'duckdb']"
) -> None:
    """An out-of-range key refuses the export with no output written: every
    guarded part is staged and probed before the first write."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    config = _recipe_config(_out_of_range())
    out = tmp_path / ("out_csv" if fmt == "csv" else "out.duckdb")
    with open_emit(emit_dir) as emit, pytest.raises(DateRefOutOfRange):
        export_dimensional(
            emit, config, out, fmt, _anchor_for(emit), discard_notice_sink, None, ()
        )
    assert not out.exists()


def _export(
    emit_dir: Path, out: Path, fmt: "Literal['csv', 'duckdb']"
) -> "list[QuerySpec]":
    """A full export of the recipe; the specs `stage_guarded_specs` staged."""
    staged: list[QuerySpec] = []

    def capture(specs: "list[QuerySpec]") -> "list[QuerySpec]":
        staged.extend(stage_guarded_specs(specs))
        return staged

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine, "stage_guarded_specs", capture)
        with open_emit(emit_dir) as emit:
            export_dimensional(
                emit,
                _recipe_config(),
                out,
                fmt,
                _anchor_for(emit),
                discard_notice_sink,
                None,
                (),
            )
            assert _guarded_left(emit) == []
            assert emit._staging.built.keys().isdisjoint(_guarded_names(staged))
    return staged


def _unstaged_export(
    emit_dir: Path, out: Path, fmt: "Literal['csv', 'duckdb']"
) -> None:
    """The same full export with the guarded parts left unstaged."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine, "stage_guarded_specs", _identity)
        with open_emit(emit_dir) as emit:
            export_dimensional(
                emit,
                _recipe_config(),
                out,
                fmt,
                _anchor_for(emit),
                discard_notice_sink,
                None,
                (),
            )


def _duckdb_tables(path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Every table of a written `.duckdb` file, rows in stored order."""
    with duckdb.connect(str(path), read_only=True) as conn:
        names = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
        return {
            name: conn.execute(f'SELECT * FROM "{name}"').fetchall() for name in names
        }


def test_csv_write_equals_unstaged(tmp_path: Path, recorder: _Recorder) -> None:
    """A csv export over staged parts writes the unstaged export's bytes, the
    fact query run once and every guarded relation dropped after its write."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    (tmp_path / "staged").mkdir()
    (tmp_path / "unstaged").mkdir()
    staged = _export(emit_dir, tmp_path / "staged", "csv")
    _assert_fact_query_ran_once(recorder, staged)
    _unstaged_export(emit_dir, tmp_path / "unstaged", "csv")
    written = sorted(p.name for p in (tmp_path / "staged").iterdir())
    assert written == sorted(p.name for p in (tmp_path / "unstaged").iterdir())
    for name in written:
        assert (tmp_path / "staged" / name).read_bytes() == (
            tmp_path / "unstaged" / name
        ).read_bytes()


def test_duckdb_write_equals_unstaged(tmp_path: Path, recorder: _Recorder) -> None:
    """A duckdb export over staged parts writes the unstaged export's rows in
    the same order, the fact query run once."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    staged = _export(emit_dir, tmp_path / "staged.duckdb", "duckdb")
    _assert_fact_query_ran_once(recorder, staged)
    _unstaged_export(emit_dir, tmp_path / "unstaged.duckdb", "duckdb")
    assert _duckdb_tables(tmp_path / "staged.duckdb") == _duckdb_tables(
        tmp_path / "unstaged.duckdb"
    )


# ---------------------------------------------------------------------------
# A window
# ---------------------------------------------------------------------------


def _range_export(
    emit_dir: Path,
    out: Path,
    stage: "Callable[[list[QuerySpec]], list[QuerySpec]]",
) -> None:
    """An explicit-range csv window of the recipe, staged by `stage`."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(driver, "stage_guarded_specs", stage)
        with open_emit(emit_dir) as emit:
            anchor = _anchor_for(emit)
            export_window(
                emit,
                _recipe_config(),
                out,
                "csv",
                anchor,
                parse_range("2024-01-01", "2024-01-10", anchor),
                None,
                discard_notice_sink,
                None,
                (),
            )
            assert _guarded_left(emit) == []


def test_window_write_reads_staged_rows(tmp_path: Path, recorder: _Recorder) -> None:
    """A window's write reads the staged parts: its files equal the unstaged
    window's, each guarded part built once."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    staged: list[QuerySpec] = []

    def capture(specs: "list[QuerySpec]") -> "list[QuerySpec]":
        staged.extend(stage_guarded_specs(specs))
        return staged

    _range_export(emit_dir, tmp_path / "staged", capture)
    _assert_fact_query_ran_once(recorder, staged)
    _range_export(emit_dir, tmp_path / "unstaged", _identity)
    for path in (tmp_path / "staged").glob("*.csv"):
        assert path.read_bytes() == (tmp_path / "unstaged" / path.name).read_bytes()


# ---------------------------------------------------------------------------
# A shaped ask, and the store's bound over many asks
# ---------------------------------------------------------------------------


def test_shaped_ask_answers_the_staged_rows(tmp_path: Path) -> None:
    """A shaped `window` ask answers each guarded table with the rows of its
    direct compile, in order, and leaves no guarded relation registered."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    config = _recipe_config()
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        anchor = _anchor_for(emit)
        head = open_shaped_playback(emit, config, anchor, discard_notice_sink)
        answer = {t.name: t.table for t in head.window(0, 3 * DAY)}
        assert _guarded_left(emit) == []
        window = Window(index=None, start_ns=0, end_ns=3 * DAY, label="")
        direct = build_query_specs(
            emit,
            config.dimensional,
            anchor,
            window,
            discard_notice_sink,
            base_relations=None,
            tables=None,
        )
        for spec in direct:
            assert answer[spec.table_name].equals(query_spec_arrow(emit, spec))


def test_store_bounded_over_many_asks(tmp_path: Path) -> None:
    """Over many `window` and `state` asks at many horizons, answered and
    refused, what the store holds stays one step's worth: an answered ask's
    guarded relations are dropped by its read, a refused ask's go with the
    horizons their parts read, evicted by the next step's registration."""
    emit_dir = _sliced_recipe_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        anchor = _anchor_for(emit)
        answering = open_shaped_playback(
            emit, _recipe_config(), anchor, discard_notice_sink
        )
        refusing = open_shaped_playback(
            emit, _recipe_config(_out_of_range()), anchor, discard_notice_sink
        )
        sizes: set[tuple[int, int, int]] = set()
        for step in range(1, 25):
            end = 3 * DAY + step
            answering.window(end - DAY, end)
            answering.state(end)
            assert _guarded_left(emit) == []
            with pytest.raises(PlaybackRefused):
                refusing.window(end - DAY, end)
            with pytest.raises(PlaybackRefused):
                refusing.state(end)
            assert _guarded_left(emit)
            assert len(emit._staging.recency) <= 2
            store = emit._staging
            sizes.add(
                (len(store.registered), len(store.built), len(_guarded_left(emit)))
            )
    assert len(sizes) == 1
