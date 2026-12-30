"""Tests for a shaped-playback head's supplements: `tables()`'s union tail,
`state()` / `window()` snapshot identity across T, the per-ask selection over
the union, horizon economy, the open-time gates, and the resolution of a
loaded config's files (`playback/shaped.py`, `exporters/supplements.py`).

Every supplement is declared in the config the head opens. Most cases declare
inline `rows` in a config built in memory; the file cases load a config file.
`dim_gadget` / `fact_shipment` / `mem_widget_parts` (`_shaped_fixtures.dimensional_shape_config`)
drive the `tables()` and `state()` cases; the membership-grain `mem_widget_parts`
table is windowed-grain-rejected under `window()` (§ `_shaped_fixtures`), so the
`window()` cases use `windowable_dimensional_shape_config` instead (no
membership table, every declared class windowable). Horizon-economy cases
reuse the dimensional engine's own selection fixture declarations
(`exporters.dimensional.test_selection`'s types and rows) with
`test_shaped_selection._absent_where_selection_config` on a marked bundle (one
'column-absent-from-corrupted-bundle' notice per plan build), writing them
with the creation seeds of the tracked `status` property
(`_shaped_fixtures.build_seeded_selection_emit`) so the emit is conformant.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.corrupted_marker import mark_bundle
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.typed_rows import table_schema, table_texts
from pydantic import ValidationError

from exporters.dimensional.test_selection import _selection_config
from fabulexa_forge import cli, playback
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, SupplementDecl
from fabulexa_forge.errors import (
    ExportError,
    SupplementFileMissing,
    SupplementValueInvalid,
    TemporalRenderRequiresAnchor,
)
from fabulexa_forge.exporters.dimensional import warehouse as warehouse_module
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.playback.errors import PlaybackError
from fabulexa_forge.playback.shaped import ShapedTableDecl, open_shaped_playback
from fabulexa_forge.reader.emit import Emit, open_emit

from ._shaped_fixtures import (
    build_seeded_selection_emit,
    build_shaped_test_emit,
    dimensional_shape_config,
    source_shape_config,
    windowable_dimensional_shape_config,
)
from .test_shaped_selection import _absent_where_selection_config

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.notices import NoticeSink
    from fabulexa_forge.playback.shaped import ShapedPlayback
    from fabulexa_forge.reader import CarriedTable


# ---------------------------------------------------------------------------
# Supplement fixtures — inline declarations on a config built in memory.
# ---------------------------------------------------------------------------


def _region_code_decl(*codes: str) -> SupplementDecl:
    """An inline `region_code` declaration, one row per code."""
    return SupplementDecl(
        name="region_code",
        columns={"code": "VARCHAR"},
        rows=[{"code": code} for code in codes],
    )


def _two_supplements() -> tuple[SupplementDecl, ...]:
    """`region_code` (2 rows) then `rate_tier` (2 rows), declaration order."""
    return (
        _region_code_decl("US", "CA"),
        SupplementDecl(
            name="rate_tier",
            columns={"tier": "VARCHAR"},
            rows=[{"tier": "standard"}, {"tier": "premium"}],
        ),
    )


def _with_supplements(
    config: ExportConfig, supplements: "Sequence[SupplementDecl]"
) -> ExportConfig:
    """`config`'s dimensional shape, declaring `supplements`."""
    return ExportConfig(
        title=config.title,
        mode="dimensional",
        dimensional=config.dimensional,
        supplements=list(supplements),
    )


def _open_head(
    emit: "Emit",
    config: "ExportConfig",
    supplements: "Sequence[SupplementDecl]",
    sink: "NoticeSink" = discard_notice_sink,
) -> "ShapedPlayback":
    """Open a shaped head with an anchor of None over `config` declaring
    `supplements`."""
    return open_shaped_playback(
        emit, _with_supplements(config, supplements), None, sink
    )


# ---------------------------------------------------------------------------
# tables(): declared tables then supplements, declaration order.
# ---------------------------------------------------------------------------


def test_tables_lists_declared_then_supplements_in_declaration_order(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
    assert head.tables() == (
        ShapedTableDecl(name="dim_gadget", window_delivery="snapshot"),
        ShapedTableDecl(name="fact_shipment", window_delivery="upsert"),
        ShapedTableDecl(name="mem_widget_parts", window_delivery="append"),
        ShapedTableDecl(name="region_code", window_delivery="snapshot"),
        ShapedTableDecl(name="rate_tier", window_delivery="snapshot"),
    )


def test_source_shape_with_no_supplements_is_unchanged(tmp_path: "Path") -> None:
    """A source shape can declare no supplements: `tables()` is its declared
    tables alone."""
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(
            emit, source_shape_config(), anchor, discard_notice_sink
        )
    assert head.tables() == (
        ShapedTableDecl(name="gadget", window_delivery="snapshot"),
        ShapedTableDecl(name="shipment", window_delivery="snapshot"),
        ShapedTableDecl(name="widget", window_delivery="snapshot"),
        ShapedTableDecl(name="widget_parts", window_delivery="snapshot"),
        ShapedTableDecl(name="widget_versions", window_delivery="append"),
    )


# ---------------------------------------------------------------------------
# state(T): every supplement 'snapshot', identical relation at every T.
# ---------------------------------------------------------------------------


def test_state_supplements_are_snapshot_and_identical_across_instants(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
        state_zero = {t.name: t for t in head.state(0)}
        state_mid = {t.name: t for t in head.state(50)}
        state_late = {t.name: t for t in head.state(100)}

    for name in ("region_code", "rate_tier"):
        assert state_zero[name].delivery == "snapshot"
        assert state_zero[name].table.equals(state_mid[name].table)
        assert state_mid[name].table.equals(state_late[name].table)
    assert state_zero["region_code"].table.column("code").to_pylist() == ["US", "CA"]
    assert state_zero["rate_tier"].table.column("tier").to_pylist() == [
        "standard",
        "premium",
    ]


# ---------------------------------------------------------------------------
# window(T1, T2): every supplement delivered whole; an empty window too.
# ---------------------------------------------------------------------------


def test_window_includes_supplements_whole_even_for_an_empty_window(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(
            emit, windowable_dimensional_shape_config(), _two_supplements()
        )
        tables = {t.name: t for t in head.window(50, 50)}

    assert tables["region_code"].delivery == "snapshot"
    assert tables["region_code"].table.column("code").to_pylist() == ["US", "CA"]
    assert tables["rate_tier"].table.column("tier").to_pylist() == [
        "standard",
        "premium",
    ]


# ---------------------------------------------------------------------------
# Selection over the union; projection invariance.
# ---------------------------------------------------------------------------


def test_window_selection_supplement_only_returns_just_the_supplement(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(
            emit, windowable_dimensional_shape_config(), _two_supplements()
        )
        tables = head.window(0, 100, tables={"region_code"})
    assert [t.name for t in tables] == ["region_code"]


def test_state_selection_dim_and_supplement_return_in_shape_order(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
        tables = head.state(50, tables={"rate_tier", "dim_gadget"})
    assert [t.name for t in tables] == ["dim_gadget", "rate_tier"]


def test_projection_invariance_window_supplement_singleton_equals_whole(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(
            emit, windowable_dimensional_shape_config(), _two_supplements()
        )
        whole = {t.name: t for t in head.window(0, 100)}
        for name in ("region_code", "rate_tier"):
            (selected,) = head.window(0, 100, tables={name})
            assert selected.delivery == whole[name].delivery
            assert selected.table.equals(whole[name].table)


def test_projection_invariance_state_supplement_singleton_equals_whole(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
        whole = {t.name: t for t in head.state(50)}
        for name in ("region_code", "rate_tier"):
            (selected,) = head.state(50, tables={name})
            assert selected.delivery == whole[name].delivery
            assert selected.table.equals(whole[name].table)


# ---------------------------------------------------------------------------
# Horizon economy: a supplement-only ask opens no horizon and emits no
# notice; a mixed ask emits exactly the dimensional part's notices.
# ---------------------------------------------------------------------------


def _one_supplement() -> tuple[SupplementDecl, ...]:
    return (_region_code_decl("US"),)


def test_supplement_only_window_emits_no_notices(tmp_path: "Path") -> None:
    emit_dir = build_seeded_selection_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="dimensional", dimensional=_selection_config()
    )
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, config, _one_supplement(), sink)
        before = len(sink.notices)
        head.window(0, 100, tables={"region_code"})
    assert len(sink.notices) - before == 0


def test_supplement_only_state_emits_no_notices(tmp_path: "Path") -> None:
    emit_dir = build_seeded_selection_emit(tmp_path)
    config = ExportConfig(
        title="Test export", mode="dimensional", dimensional=_selection_config()
    )
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, config, _one_supplement(), sink)
        before = len(sink.notices)
        head.state(50, tables={"region_code"})
    assert len(sink.notices) - before == 0


def test_mixed_selection_emits_dimensional_part_notices_only(tmp_path: "Path") -> None:
    """`dim_gadget`'s `where` names a column absent from the marked bundle
    (one 'column-absent-from-corrupted-bundle' notice per compile);
    mixing it with a supplement still delivers exactly that one notice, not
    two and not zero."""
    emit_dir = mark_bundle(build_seeded_selection_emit(tmp_path))
    config = _absent_where_selection_config()
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, config, _one_supplement(), sink)
        before = len(sink.notices)
        head.window(0, 100, tables={"region_code", "dim_gadget"})
    assert [n.code for n in sink.notices[before:]] == [
        COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ]


# ---------------------------------------------------------------------------
# Selection gates: unknown name, bare str, empty — declared-names list
# includes the supplements.
# ---------------------------------------------------------------------------


def test_unknown_name_selection_lists_declared_names_including_supplements(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
        with pytest.raises(PlaybackError) as exc_info:
            head.window(0, 100, tables={"nope", "region_code"})
    message = str(exc_info.value)
    assert "nope" in message
    assert (
        "dim_gadget, fact_shipment, mem_widget_parts, region_code, rate_tier" in message
    )


def test_bare_str_selection_refused(tmp_path: "Path") -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
        with pytest.raises(PlaybackError, match="not a str"):
            head.window(0, 100, tables="region_code")


def test_empty_selection_refused(tmp_path: "Path") -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        head = _open_head(emit, dimensional_shape_config(), _two_supplements())
        with pytest.raises(PlaybackError, match="at least one declared table"):
            head.state(0, tables=set())


# ---------------------------------------------------------------------------
# Open refusals: a bad cell, a reserved name, a TIMESTAMPTZ column with no
# anchor, and a name colliding with a declared table (never reaches open).
# ---------------------------------------------------------------------------


def test_bad_cell_supplement_refused_at_open(tmp_path: "Path") -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    decl = SupplementDecl(
        name="rate_tier",
        columns={"weight": "DOUBLE"},
        rows=[{"weight": "not-a-number"}],
    )
    with open_emit(emit_dir) as emit:
        with pytest.raises(SupplementValueInvalid):
            _open_head(emit, dimensional_shape_config(), (decl,))


def test_reserved_name_supplement_refused_at_open(tmp_path: "Path") -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    decl = SupplementDecl(
        name="_export_meta", columns={"a": "VARCHAR"}, rows=[{"a": "x"}]
    )
    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportError, match="reserved"):
            _open_head(emit, dimensional_shape_config(), (decl,))


def test_timestamptz_supplement_without_anchor_refused_at_open(
    tmp_path: "Path",
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    decl = SupplementDecl(
        name="events",
        columns={"occurred_at": "TIMESTAMPTZ"},
        rows=[{"occurred_at": "2024-01-15 12:00:00+00:00"}],
    )
    with open_emit(emit_dir) as emit:
        with pytest.raises(TemporalRenderRequiresAnchor):
            _open_head(emit, dimensional_shape_config(), (decl,))


def test_supplement_colliding_with_declared_table_never_reaches_open(
    tmp_path: "Path",
) -> None:
    """The collision is a parse-time `ExportConfig` refusal (`config/models.py`
    `supplements_names_unique`) — constructing the config raises before any
    emit is opened or `open_shaped_playback` is called."""
    plain = dimensional_shape_config()
    assert plain.dimensional is not None
    colliding = SupplementDecl(name="dim_gadget", columns={"a": "VARCHAR"}, rows=[])
    with pytest.raises(ValidationError, match="collides with declared table"):
        ExportConfig(
            title="Test export",
            mode="dimensional",
            dimensional=plain.dimensional,
            supplements=[colliding],
        )


# ---------------------------------------------------------------------------
# Open reads no emit data: a supplement's cell probe queries only its VALUES
# relation — open makes no base-table read and opens no truncated tape.
# ---------------------------------------------------------------------------


def test_open_with_supplement_reads_no_base_table_data(
    tmp_path: "Path", monkeypatch: pytest.MonkeyPatch
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    query_typed_calls: list[int] = []
    tape_opens: list[int] = []
    original_query_typed = Emit.query_typed
    original_open_truncated_tape = warehouse_module.open_truncated_tape

    def _counting_query_typed(
        self: "Emit", sql: str, parameters: tuple[object, ...]
    ) -> "CarriedTable":
        query_typed_calls.append(1)
        return original_query_typed(self, sql, parameters)

    def _counting_open_truncated_tape(*args: object, **kwargs: object) -> object:
        tape_opens.append(1)
        return original_open_truncated_tape(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Emit, "query_typed", _counting_query_typed)
    monkeypatch.setattr(
        warehouse_module, "open_truncated_tape", _counting_open_truncated_tape
    )

    with open_emit(emit_dir) as emit:
        _open_head(emit, dimensional_shape_config(), _one_supplement())

    assert query_typed_calls == []
    assert tape_opens == []


# ---------------------------------------------------------------------------
# A loaded config: the head resolves its files beside the config file, at open.
# ---------------------------------------------------------------------------

_REGION_FILE = "region_code.csv"
_REGION_CSV = "code,opened_on,fee\nUS,2024-01-02,1.50\nCA,,12.25\n"


def _file_supplement() -> SupplementDecl:
    """`region_code` declared from a CSV beside the config."""
    return SupplementDecl(
        name="region_code",
        columns={"code": "VARCHAR", "opened_on": "DATE", "fee": "DECIMAL(5, 2)"},
        file=_REGION_FILE,
    )


def _write_shape(directory: Path) -> Path:
    """Write a config declaring a file supplement, then an inline one, and the
    CSV beside it.

    Args:
        directory: The config's directory; created.

    Returns:
        The config file's path.
    """
    directory.mkdir()
    (directory / _REGION_FILE).write_text(_REGION_CSV, encoding="utf-8")
    config = _with_supplements(
        dimensional_shape_config(),
        (
            _file_supplement(),
            SupplementDecl(
                name="rate_tier",
                columns={"tier": "VARCHAR", "weight": "BIGINT"},
                rows=[{"tier": "standard", "weight": 7}, {"tier": "", "weight": None}],
            ),
        ),
    )
    path = directory / "shape.yaml"
    path.write_text(
        yaml.safe_dump(
            config.model_dump(mode="json", by_alias=True, exclude_none=True),
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def test_loaded_config_serves_the_tables_of_its_export(tmp_path: Path) -> None:
    """Opened with playback names alone, a config's head serves the tables the
    CLI's full export of that config writes."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_shaped_test_emit(emit_dir)
    config_path = _write_shape(tmp_path / "config")
    exported = tmp_path / "export.duckdb"
    argv = ["export", str(emit_dir), str(config_path), str(exported)]
    assert cli.main([*argv, "--fmt", "duckdb"]) == 0
    manifest_path = tmp_path / "export-dimensional-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    exported_names = [table["name"] for table in manifest["tables"]]

    with playback.open_emit(emit_dir) as emit:
        config = playback.load_export_config(config_path)
        anchor = playback.resolve_effective_anchor(
            emit.sidecar.runtime(), config.rebase, None, None
        )
        head = playback.open_shaped_playback(emit, config, anchor, discard_notice_sink)
        slice_at = emit.sidecar.branches()[0].slice_at
        state = head.state(slice_at)
        window = {t.name: t for t in head.window(0, slice_at + 1)}

    assert exported_names[-2:] == ["region_code", "rate_tier"]
    assert [t.name for t in head.tables()] == exported_names
    assert [t.name for t in state] == exported_names
    served = tmp_path / "served.duckdb"
    for answer in state:
        with duckdb.connect(str(served)) as conn:
            conn.register("answer", answer.table)
            conn.execute(f'CREATE TABLE "{answer.name}" AS SELECT * FROM answer')
        assert table_schema(served, answer.name) == table_schema(exported, answer.name)
        assert table_texts(served, answer.name) == table_texts(exported, answer.name)
    for answer in state[-2:]:
        assert window[answer.name].delivery == "snapshot"
        assert window[answer.name].table.equals(answer.table)


def test_file_supplement_without_a_config_directory_refused_at_open(
    tmp_path: Path,
) -> None:
    emit_dir = build_shaped_test_emit(tmp_path)
    with open_emit(emit_dir) as emit:
        with pytest.raises(
            SupplementFileMissing, match=r"'region_code'.*'region_code\.csv'"
        ):
            _open_head(emit, dimensional_shape_config(), (_file_supplement(),))


def test_config_loaded_by_a_relative_path_resolves_after_a_directory_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_shaped_test_emit(emit_dir)
    config_path = _write_shape(tmp_path / "config")
    monkeypatch.chdir(config_path.parent)
    config = playback.load_export_config(Path(config_path.name))
    monkeypatch.chdir(emit_dir)

    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(emit, config, None, discard_notice_sink)
        (region,) = head.state(0, tables={"region_code"})
    assert region.table.column("code").to_pylist() == ["US", "CA"]


def test_absent_file_refused_at_open(tmp_path: Path) -> None:
    """The config loads; opening the head is what reads the file."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_shaped_test_emit(emit_dir)
    config_path = _write_shape(tmp_path / "config")
    csv_path = config_path.parent / _REGION_FILE
    csv_path.unlink()
    config = playback.load_export_config(config_path)

    with open_emit(emit_dir) as emit:
        with pytest.raises(SupplementFileMissing) as exc_info:
            open_shaped_playback(emit, config, None, discard_notice_sink)
    assert "'region_code'" in str(exc_info.value)
    assert str(csv_path.resolve()) in str(exc_info.value)


def test_open_head_does_not_read_its_file_again(tmp_path: Path) -> None:
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    build_shaped_test_emit(emit_dir)
    config_path = _write_shape(tmp_path / "config")
    config = playback.load_export_config(config_path)

    with open_emit(emit_dir) as emit:
        head = open_shaped_playback(emit, config, None, discard_notice_sink)
        (config_path.parent / _REGION_FILE).unlink()
        (region,) = head.window(0, 1, tables={"region_code"})
    assert region.table.column("code").to_pylist() == ["US", "CA"]


def test_playback_exports_no_supplement_name() -> None:
    assert [name for name in playback.__all__ if "supplement" in name.lower()] == []
