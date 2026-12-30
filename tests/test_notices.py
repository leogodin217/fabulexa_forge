"""Tests for the mode-neutral notice channel (`notices.py`) and its
threading through the dimensional compile, the incremental driver, and the
CLI `export` verb.
"""

from __future__ import annotations

import importlib
import json
import warnings
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
import yaml
from _support.corrupted_marker import mark_bundle, with_absent_where
from _support.emit_rows import structural_row
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)
from _support.spanning import write_spanning

from fabulexa_forge.cli import cmd_export
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import PredicateValueOutsideDomain
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
)
from fabulexa_forge.exporters.dimensional.export import export_dimensional
from fabulexa_forge.exporters.election import ELECTED_KEY_DUPLICATE_CODE
from fabulexa_forge.exporters.query_spec import NOTICE_KEYS_NOT_DECLARABLE_CSV
from fabulexa_forge.incremental.driver import export_incremental_next, export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    Notice,
    column_absent_notice,
    render_notice_stderr,
)
from fabulexa_forge.reader.emit import open_emit

# ---------------------------------------------------------------------------
# Emit + config builders
# ---------------------------------------------------------------------------

_ENTITY = TypeDecl(
    name="entity",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=tuple(
        prop_column(name, "VARCHAR", history_tracked=False, temporal_class="constant")
        for name in ("prop__name", "prop__entity_type")
    ),
)
"""The old `entity` kind as a listed-origin dimension type; its `entity_type`
sub-type discriminator stays a plain constant `prop__` column (the sub-type
axis no longer exists)."""

_PERIOD_NS = 100  # small period for incremental drip tests


def _build_notice_emit(tmp_path: Path, slice_at: int = 250) -> Path:
    """Build a minimal emit with three entities and an entity_type discriminator.

    Declared values (`enum_domains`) are 'consultant' and 'nurse'; a `where`
    naming 'admin' is outside the declared domain.

    Args:
        tmp_path: Directory for the emit artifacts.
        slice_at: The branch's slice_at value.

    Returns:
        The emit directory.
    """
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_emit(
        emit_dir,
        types=(_ENTITY,),
        rows={
            "records__entity": [
                {
                    **structural_row(
                        entity_id,
                        record_index,
                        mutation_time,
                        mutation_time,
                        "listed",
                        None,
                    ),
                    "prop__name": name,
                    "prop__entity_type": "consultant",
                }
                for record_index, (entity_id, name, mutation_time) in enumerate(
                    [
                        ("e001", "Alice", 10),
                        ("e002", "Bob", 110),
                        ("e003", "Carol", 210),
                    ]
                )
            ]
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": slice_at,
                "replication": "",
            },
        ),
        extra={
            "enum_domains": {
                "entity": {"entity_type": enum_options("consultant", "nurse")}
            }
        },
    )
    return emit_dir


def _config_with_where(
    value: str | list[str], *, with_incremental: bool = False
) -> ExportConfig:
    """Build a type-1 dim config filtering entity records on entity_type.

    Args:
        value: The prop__entity_type `where` value — a scalar or a list.
        with_incremental: If True, include a sim_period_ns incremental block.

    Returns:
        The ExportConfig.
    """
    data: dict[str, object] = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                {
                    "name": "dim_entity",
                    "role": "dim",
                    "scd": "type1",
                    "source": {
                        "grain": "records",
                        "kind": "entity",
                        "where": {"prop__entity_type": value},
                    },
                    "key": ["id"],
                    "columns": [
                        {"name": "id", "from": "record_id"},
                        {"name": "name", "from": "prop__name"},
                    ],
                }
            ]
        },
    }
    if with_incremental:
        data["incremental"] = {"sim_period_ns": _PERIOD_NS}
    return ExportConfig.model_validate(data)


_ADMIN_OUTSIDE_MESSAGE = (
    "dimensional.tables[dim_entity].source.where.prop__entity_type:\n"
    "  'admin' is not a declared value of entity.entity_type.\n"
    "  Declared values: consultant, nurse."
)

# ---------------------------------------------------------------------------
# Notice / NoticeSink / render_notice_stderr
# ---------------------------------------------------------------------------


def test_notice_is_frozen_and_value_equal() -> None:
    """Notice is frozen (mutation raises) and value-equal by fields."""
    first = Notice(code="c", message="m")
    second = Notice(code="c", message="m")
    assert first == second
    with pytest.raises(FrozenInstanceError):
        first.code = "other"  # type: ignore[misc]


def test_render_notice_stderr_writes_exact_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """render_notice_stderr writes exactly 'notice: {message}\\n' to stderr;
    stdout is untouched; it returns None."""
    result = render_notice_stderr(Notice(code="c", message="hello"))
    captured = capsys.readouterr()
    assert result is None
    assert captured.err == "notice: hello\n"
    assert captured.out == ""


_NOTICE_CODES = {
    "COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE": COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    "ELECTED_KEY_DUPLICATE_CODE": ELECTED_KEY_DUPLICATE_CODE,
    "NOTICE_KEYS_NOT_DECLARABLE_CSV": NOTICE_KEYS_NOT_DECLARABLE_CSV,
}
"""Every named notice-code constant: constant name -> code."""


def test_notice_code_registry_values_are_distinct_and_exact() -> None:
    """Every named notice code has its published value, and no two collide
    (tests and consumers key on `code`)."""
    assert _NOTICE_CODES == {
        "COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE": "column-absent-from-corrupted-bundle",
        "ELECTED_KEY_DUPLICATE_CODE": "elected-key-duplicate",
        "NOTICE_KEYS_NOT_DECLARABLE_CSV": "keys-not-declarable-csv",
    }
    assert len(set(_NOTICE_CODES.values())) == len(_NOTICE_CODES)


def test_column_absent_notice_message_verbatim() -> None:
    """column_absent_notice renders the spec's message verbatim, with no
    `notice: ` prefix (the CLI's sink adds it), under its code."""
    notice = column_absent_notice(
        "records__courier",
        "prop__name",
        "output table 'dim_courier' column 'name' (from)",
        "omitted from the output",
    )

    assert notice == Notice(
        code="column-absent-from-corrupted-bundle",
        message=(
            "table 'records__courier': column 'prop__name' is named by output"
            " table 'dim_courier' column 'name' (from) but is absent from this"
            " corrupted bundle (base.json carries forge_corruption: a corrupt run"
            " dropped or renamed it, or the config misspells it); omitted from"
            " the output"
        ),
    )


# ---------------------------------------------------------------------------
# PredicateValueDeclared -> notice channel (on the spanning fixture)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning dimensional fixture, built once per module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _segment_where_config(value: str | list[str]) -> ExportConfig:
    """A type-1 customer dim filtered on `prop__segment`.

    `customer`'s `segment` has the declared domain `retail` / `business`.

    Args:
        value: The `prop__segment` `where` value — a scalar or a list.

    Returns:
        The ExportConfig.
    """
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_customer",
                        "role": "dim",
                        "scd": "type1",
                        "source": {
                            "grain": "records",
                            "kind": "customer",
                            "where": {"prop__segment": value},
                        },
                        "key": ["id"],
                        "columns": [{"name": "id", "from": "record_id"}],
                    }
                ]
            },
        }
    )


def _segment_where_error(emit_dir: Path, value: str | list[str]) -> str:
    """Compile `_segment_where_config(value)`; return the message of the
    `PredicateValueOutsideDomain` the compile raises.

    Args:
        emit_dir: The spanning fixture's emit directory.
        value: The `prop__segment` `where` value — a scalar or a list.

    Returns:
        The error's message.
    """
    config = _segment_where_config(value).dimensional
    assert config is not None
    sink = RecordingNoticeSink()
    with (
        open_emit(emit_dir) as emit,
        pytest.raises(PredicateValueOutsideDomain) as excinfo,
    ):
        build_query_specs(
            emit, config, None, None, sink, base_relations=None, tables=None
        )
    assert sink.notices == []
    return str(excinfo.value)


def _outside_message(value: str) -> str:
    """The dimensional error text for one `prop__segment` value outside the
    declared domain."""
    return (
        "dimensional.tables[dim_customer].source.where.prop__segment:\n"
        f"  '{value}' is not a declared value of customer.segment.\n"
        "  Declared values: retail, business."
    )


def test_domain_scalar_outside_raises_no_warning(spanning_dir: Path) -> None:
    """A scalar `where` value outside the declared domain ->
    `PredicateValueOutsideDomain` naming the element and the table; no Python
    warning raised (passes under simplefilter('error'))."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        message = _segment_where_error(spanning_dir, "wholesale")

    assert message == _outside_message("wholesale")


def test_domain_value_inside_emits_zero_notices(spanning_dir: Path) -> None:
    """A `where` value inside the declared domain -> no error, zero notices."""
    config = _segment_where_config("retail").dimensional
    assert config is not None
    sink = RecordingNoticeSink()
    with open_emit(spanning_dir) as emit:
        build_query_specs(
            emit, config, None, None, sink, base_relations=None, tables=None
        )
    assert sink.notices == []


def test_domain_list_wholly_outside_raises_naming_first_element(
    spanning_dir: Path,
) -> None:
    """A list `where` with no element inside the domain -> the compile refuses
    it, naming the first outside element in config order."""
    message = _segment_where_error(spanning_dir, ["wholesale", "vip"])

    assert message == _outside_message("wholesale")


def test_domain_list_partly_outside_raises(spanning_dir: Path) -> None:
    """A list `where` with some elements inside the domain -> the compile still
    refuses it, naming the outside element only."""
    message = _segment_where_error(spanning_dir, ["retail", "wholesale"])

    assert message == _outside_message("wholesale")


def test_build_query_specs_error_deterministic(tmp_path: Path) -> None:
    """Two identical build_query_specs runs -> identical error messages."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_where("admin")
    assert config.dimensional is not None

    messages: list[str] = []
    with open_emit(emit_dir) as emit:
        for _ in range(2):
            with pytest.raises(PredicateValueOutsideDomain) as excinfo:
                build_query_specs(
                    emit,
                    config.dimensional,
                    None,
                    None,
                    RecordingNoticeSink(),
                    base_relations=None,
                    tables=None,
                )
            messages.append(str(excinfo.value))

    assert messages == [_ADMIN_OUTSIDE_MESSAGE, _ADMIN_OUTSIDE_MESSAGE]


# ---------------------------------------------------------------------------
# export_dimensional refuses an outside value before writing any output
# ---------------------------------------------------------------------------


def test_export_dimensional_outside_value_raises_writes_nothing(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """export_dimensional refuses a `where` carrying a value outside the
    declared domain at load: no notice, no output; the same export without the
    value writes its table."""
    out_with = tmp_path / "out_with"
    out_without = tmp_path / "out_without"
    out_with.mkdir()
    out_without.mkdir()

    sink = RecordingNoticeSink()
    with (
        open_emit(spanning_dir) as emit,
        pytest.raises(PredicateValueOutsideDomain, match="'wholesale'"),
    ):
        export_dimensional(
            emit,
            _segment_where_config(["retail", "wholesale"]),
            out_with,
            "csv",
            None,
            sink,
            None,
            supplements=(),
        )
    with open_emit(spanning_dir) as emit:
        export_dimensional(
            emit,
            _segment_where_config(["retail"]),
            out_without,
            "csv",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )

    assert sink.notices == []
    assert list(out_with.iterdir()) == []
    assert (out_without / "dim_customer.csv").exists()


# ---------------------------------------------------------------------------
# export_window / export_incremental_next thread the sink to the compile and
# refuse an outside value at load
# ---------------------------------------------------------------------------


def _noticing_config(*, with_incremental: bool = False) -> ExportConfig:
    """`_config_with_where('consultant')` with dim_entity's `where` also naming
    `ABSENT_WHERE`'s column: on a marked bundle, one
    'column-absent-from-corrupted-bundle' notice per plan build."""
    config = _config_with_where("consultant", with_incremental=with_incremental)
    assert config.dimensional is not None
    return config.model_copy(
        update={"dimensional": with_absent_where(config.dimensional, "dim_entity")}
    )


def test_export_window_threads_sink_to_dimensional_compile(tmp_path: Path) -> None:
    """export_window threads notice_sink to build_query_specs for a range export.

    The sole table (`dim_entity`, a type-1 dim) is 'snapshot'-class, so the
    horizon compile opens only the end horizon — the plan notice reaches the
    sink once."""
    emit_dir = mark_bundle(_build_notice_emit(tmp_path))
    out = tmp_path / "range.duckdb"
    window = Window(index=None, start_ns=0, end_ns=10**12, label="range")
    sink = RecordingNoticeSink()

    with open_emit(emit_dir) as emit:
        export_window(
            emit,
            _noticing_config(),
            out,
            "duckdb",
            None,
            window,
            None,
            sink,
            None,
            supplements=(),
        )

    assert [n.code for n in sink.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]


def test_export_incremental_next_drip_reemits_notices_each_invocation(
    tmp_path: Path,
) -> None:
    """A --next drip re-emits its compile's notices each invocation."""
    emit_dir = mark_bundle(_build_notice_emit(tmp_path))
    config = _noticing_config(with_incremental=True)
    out = tmp_path / "wh.duckdb"

    sinks = (RecordingNoticeSink(), RecordingNoticeSink())
    for sink in sinks:
        with open_emit(emit_dir) as emit:
            outcome = export_incremental_next(
                emit, config, out, "duckdb", None, sink, None, supplements=()
            )
        assert outcome.status == "emitted"

    first, second = sinks
    assert first.notices == second.notices
    # 'dim_entity' is snapshot-class: end horizon only
    assert [n.code for n in first.notices] == [COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE]


def test_export_window_refuses_outside_value(tmp_path: Path) -> None:
    """export_window refuses an outside `where` value for a range export with
    the dimensional compile's error; nothing reaches the sink or the output."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_where("admin")
    out = tmp_path / "range.duckdb"
    window = Window(index=None, start_ns=0, end_ns=10**12, label="range")
    sink = RecordingNoticeSink()

    with (
        open_emit(emit_dir) as emit,
        pytest.raises(PredicateValueOutsideDomain) as excinfo,
    ):
        export_window(
            emit, config, out, "duckdb", None, window, None, sink, None, supplements=()
        )

    assert str(excinfo.value) == _ADMIN_OUTSIDE_MESSAGE
    assert sink.notices == []
    assert not out.exists()


def test_export_incremental_next_drip_refuses_each_invocation(
    tmp_path: Path,
) -> None:
    """A --next drip refuses an outside value identically each invocation."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_where("admin", with_incremental=True)
    out = tmp_path / "wh.duckdb"

    messages: list[str] = []
    for _ in range(2):
        sink = RecordingNoticeSink()
        with (
            open_emit(emit_dir) as emit,
            pytest.raises(PredicateValueOutsideDomain) as excinfo,
        ):
            export_incremental_next(
                emit, config, out, "duckdb", None, sink, None, supplements=()
            )
        assert sink.notices == []
        messages.append(str(excinfo.value))

    assert messages == [_ADMIN_OUTSIDE_MESSAGE, _ADMIN_OUTSIDE_MESSAGE]
    assert not out.exists()


# ---------------------------------------------------------------------------
# CLI `export`: notice on stderr before data delivery; exit 0
# ---------------------------------------------------------------------------


def _write_config(config: ExportConfig, path: Path) -> Path:
    """Write `config` as YAML to `path`; return `path`."""
    path.write_text(
        yaml.dump(json.loads(config.model_dump_json()), allow_unicode=True),
        encoding="utf-8",
    )
    return path


def test_cli_export_outside_value_error_on_stderr_exit_one(
    spanning_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI export with an outside value: the error's message on stderr, exit
    1, and no output; the export without the outside value exits 0 with empty
    stderr and writes its table."""
    out_with = tmp_path / "out_with"
    out_without = tmp_path / "out_without"
    out_with.mkdir()
    out_without.mkdir()

    exit_with = cmd_export(
        spanning_dir,
        _write_config(
            _segment_where_config(["retail", "wholesale"]), tmp_path / "with.yaml"
        ),
        out_with,
        "csv",
    )
    err_with = capsys.readouterr().err
    exit_without = cmd_export(
        spanning_dir,
        _write_config(_segment_where_config(["retail"]), tmp_path / "without.yaml"),
        out_without,
        "csv",
    )
    err_without = capsys.readouterr().err

    assert exit_with == 1
    assert exit_without == 0
    assert err_with == f"ERROR: {_outside_message('wholesale')}\n"
    assert err_without == ""
    assert list(out_with.iterdir()) == []
    assert (out_without / "dim_customer.csv").exists()


def test_cli_export_run_twice_byte_identical_notice_sequence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Running the same refused export twice produces byte-identical stderr."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_where("admin")
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.dump(json.loads(config.model_dump_json()), allow_unicode=True),
        encoding="utf-8",
    )

    out_dir_1 = tmp_path / "out1"
    out_dir_1.mkdir()
    cmd_export(emit_dir, config_path, out_dir_1, "csv")
    first_err = capsys.readouterr().err

    out_dir_2 = tmp_path / "out2"
    out_dir_2.mkdir()
    cmd_export(emit_dir, config_path, out_dir_2, "csv")
    second_err = capsys.readouterr().err

    assert first_err == second_err == f"ERROR: {_ADMIN_OUTSIDE_MESSAGE}\n"


# ---------------------------------------------------------------------------
# Location: the package root, re-exported by playback
# ---------------------------------------------------------------------------


def test_playback_re_exports_the_notice_channel_and_the_old_path_is_gone() -> None:
    """`fabulexa_forge.playback` re-exports the channel's own `Notice` and
    `NoticeSink`; `fabulexa_forge.exporters.notices` no longer exists.
    """
    channel = importlib.import_module("fabulexa_forge.notices")
    playback = importlib.import_module("fabulexa_forge.playback")

    assert playback.Notice is channel.Notice
    assert playback.NoticeSink is channel.NoticeSink
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("fabulexa_forge.exporters.notices")
