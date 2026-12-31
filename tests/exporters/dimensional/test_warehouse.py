"""What the one assembly of a warehouse (`Warehouse`) promises its callers.

Covers: an author with several mistakes is told of a source file the export would
overwrite, then of an unknown table in the overlay, and only then of a date
outside the calendar, in a full export and in a window; a playback checks a
supplement's cells once, at open; an ask for the calendar or a supplement alone
opens no moment and compiles nothing; an ask for some tables compiles those only;
the declared tables compile before the supplements are fetched; an answer after a
refused ask is a fresh playback's.

Uses the `date-dimension` recipe's config and emit, sliced at `_TAPE_END`.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.slice_emit import slice_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import DateDimensionConfig, SupplementDecl
from fabulexa_forge.errors import (
    DateRefOutOfRange,
    ReadmeOverlayUnknownTable,
    SupplementSourceIsOutput,
)
from fabulexa_forge.exporters import supplements as supplements_module
from fabulexa_forge.exporters.companion.overlay import load_readme_overlay
from fabulexa_forge.exporters.dimensional import engine
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.dimensional.warehouse import Warehouse
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.driver import csv_removed_dirs, export_window
from fabulexa_forge.incremental.windows import parse_range
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.companion.overlay import ReadmeOverlay
    from fabulexa_forge.exporters.supplements import ResolvedSupplement
    from fabulexa_forge.playback.shaped import ShapedPlayback, ShapedTable
    from fabulexa_forge.reader.emit import Emit

_RECIPE_CONFIG_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "examples"
    / "recipes"
    / "date-dimension"
    / "config.yaml"
)

_TAPE_END = 4 * DAY - 1


@pytest.fixture
def emit_dir(tmp_path: Path) -> Path:
    """The date-dimension recipe's own emit, sliced at `_TAPE_END`."""
    raw = tmp_path / "raw"
    build_recipe_emit(raw)
    return slice_emit(raw, tmp_path / "emit", _TAPE_END)


def _narrow_calendar(config: "ExportConfig") -> "ExportConfig":
    """`config`, its calendar ending before the third day's events (2024-01-04)."""
    block = DateDimensionConfig.model_validate(
        {"from": "1985-01-01", "to": "2024-01-03"}
    )
    return config.model_copy(update={"date_dimension": block})


def _anchor_for(emit: "Emit") -> "EffectiveAnchor":
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


# ---------------------------------------------------------------------------
# The order of the refusals
# ---------------------------------------------------------------------------


def _export_full(
    emit: "Emit",
    config: "ExportConfig",
    out: Path,
    overlay: "ReadmeOverlay | None",
    supplements: "list[ResolvedSupplement]",
) -> None:
    export_dimensional(
        emit,
        config,
        out,
        "csv",
        _anchor_for(emit),
        discard_notice_sink,
        overlay,
        supplements,
    )


def _export_range(
    emit: "Emit",
    config: "ExportConfig",
    out: Path,
    overlay: "ReadmeOverlay | None",
    supplements: "list[ResolvedSupplement]",
) -> None:
    anchor = _anchor_for(emit)
    export_window(
        emit,
        config,
        out,
        "csv",
        anchor,
        parse_range("2024-01-01", "2024-01-10", anchor),
        None,
        discard_notice_sink,
        overlay,
        supplements,
    )


@pytest.mark.parametrize("export", [_export_full, _export_range])
def test_the_date_outside_the_calendar_is_refused_last(
    tmp_path: Path, emit_dir: Path, export: Any
) -> None:
    """Three mistakes at once, mended one after the other: each run names the next
    one, and the one that needs the facts built comes last."""
    config = _narrow_calendar(load_export_config(_RECIPE_CONFIG_PATH))
    out = tmp_path / "out"
    # A range stages beside `out` and removes that directory; a full export
    # writes into `out`. The source lies where its own invocation would destroy it.
    if export is _export_full:
        out.mkdir()
        source = out / "region_code.csv"
    else:
        with open_emit(emit_dir) as emit:
            window = parse_range("2024-01-01", "2024-01-10", _anchor_for(emit))
        (staging,) = csv_removed_dirs(out, window)
        source = staging / "region_code.csv"
        source.parent.mkdir()
    source.write_text("code\nUS\n", encoding="utf-8")
    decl = SupplementDecl(
        name="region_code", file=str(source), columns={"code": "VARCHAR"}
    )
    overwritten = load_supplements(
        config.model_copy(update={"supplements": [decl]}), tmp_path
    )
    overlay_path = tmp_path / "overlay.md"
    overlay_path.write_text("## table: not_a_table\n\nNote.\n", encoding="utf-8")
    overlay = load_readme_overlay(overlay_path)

    with open_emit(emit_dir) as emit:
        with pytest.raises(SupplementSourceIsOutput):
            export(emit, config, out, overlay, overwritten)
        with pytest.raises(ReadmeOverlayUnknownTable):
            export(emit, config, out, overlay, [])
        with pytest.raises(DateRefOutOfRange):
            export(emit, config, out, None, [])


# ---------------------------------------------------------------------------
# What an ask reads and compiles
# ---------------------------------------------------------------------------


def test_playback_asks_do_only_what_was_asked(
    emit_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A supplement's cells are checked at open and by no ask after it; an ask for
    the calendar or the supplement alone compiles no declared table and gives no
    notice; an ask for one declared table compiles that one, at each horizon."""
    config = load_export_config(_RECIPE_CONFIG_PATH).model_copy(
        update={
            "supplements": [
                SupplementDecl(
                    name="region_code",
                    columns={"code": "VARCHAR"},
                    rows=[{"code": "US"}],
                )
            ]
        }
    )
    probed: list[str] = []
    compiled: list[object] = []
    probe = supplements_module._probe_supplement_cells
    compile_tables = engine._compile_tables

    def recording_probe(emit: "Emit", supplement: "ResolvedSupplement") -> None:
        probed.append(supplement.decl.name)
        probe(emit, supplement)

    def recording_compile(*args: Any) -> Any:
        compiled.append(args[-1])
        return compile_tables(*args)

    monkeypatch.setattr(supplements_module, "_probe_supplement_cells", recording_probe)
    monkeypatch.setattr(engine, "_compile_tables", recording_compile)
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(emit, config, _anchor_for(emit), sink)
        assert (probed, compiled) == (["region_code"], [])
        noticed = len(sink.notices)

        for alone in ("dim_date", "region_code"):
            assert [t.name for t in head.window(0, DAY, {alone})] == [alone]
            assert [t.name for t in head.state(DAY, {alone})] == [alone]
        assert compiled == []
        assert len(sink.notices) == noticed

        asked = {"dim_patient", "region_code"}
        assert [t.name for t in head.state(DAY, asked)] == [
            "dim_patient",
            "region_code",
        ]
        assert compiled == [{"dim_patient"}]
        head.window(0, DAY, asked)
        assert all(names == {"dim_patient"} for names in compiled)
    assert probed == ["region_code"]


def test_a_first_ask_refuses_a_declared_table_before_a_supplement(
    emit_dir: Path,
) -> None:
    """A warehouse nobody listed first, asked for one declared table and a
    supplement: the declared table compiles before the supplement is fetched, so
    of two mistakes the declared table's is the one named."""
    config = load_export_config(_RECIPE_CONFIG_PATH)
    assert config.dimensional is not None
    order: list[str] = []

    def fetch() -> "list[ResolvedSupplement]":
        order.append("supplements")
        return []

    with open_emit(emit_dir) as emit, pytest.MonkeyPatch.context() as patch:
        compile_tables = engine._compile_tables

        def recording(*args: Any) -> Any:
            order.append("declared")
            return compile_tables(*args)

        patch.setattr(engine, "_compile_tables", recording)
        Warehouse(
            emit,
            config,
            _anchor_for(emit),
            resolve_election(emit.sidecar, config.keys),
            discard_notice_sink,
            fetch,
        ).state(DAY, frozenset({"dim_patient", "region_code"}))
    assert order == ["declared", "supplements"]


@pytest.mark.parametrize("tables", [None, {"dim_patient"}, {"dim_date"}])
def test_an_answer_after_a_refused_ask_is_a_fresh_playbacks(
    emit_dir: Path, tables: "set[str] | None"
) -> None:
    """A refused ask leaves its facts built and unread. What the head answers
    next, at the refused moment (what the calendar still covers) and at an earlier
    one, is what a playback opened for that ask alone answers."""
    config = _narrow_calendar(load_export_config(_RECIPE_CONFIG_PATH))
    refused_at, before = 3 * DAY, DAY
    # The whole warehouse is refused at the late moment, so it is asked earlier only.
    moments = [before] if tables is None else [refused_at, before]

    def fresh(ask: "Callable[[ShapedPlayback], tuple[ShapedTable, ...]]") -> Any:
        with open_emit(emit_dir) as emit:
            anchor = _anchor_for(emit)
            return ask(open_shaped_playback(emit, config, anchor, discard_notice_sink))

    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(
            emit, config, _anchor_for(emit), discard_notice_sink
        )
        for at in moments:
            for ask in (
                lambda playback, at=at: playback.state(at, tables),
                lambda playback, at=at: playback.window(0, at + 1, tables),
            ):
                with pytest.raises(PlaybackRefused):
                    head.state(refused_at)
                with pytest.raises(PlaybackRefused):
                    head.window(0, refused_at + 1)
                assert ask(head) == fresh(ask)
