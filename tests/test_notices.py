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
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
    export_dimensional,
)
from fabulexa_forge.exporters.query_spec import NOTICE_KEYS_NOT_DECLARABLE_CSV
from fabulexa_forge.exporters.selection_spine import PREDICATE_VALUE_OUTSIDE_DOMAIN
from fabulexa_forge.exporters.source.elected_keys import ELECTED_KEY_DUPLICATE_CODE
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

    Declared observed values (`enum_domains`) are 'consultant' and 'nurse';
    a filter naming 'admin' is unobserved.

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


def _config_with_filter(
    value: str | list[str], *, with_incremental: bool = False
) -> ExportConfig:
    """Build a type-1 dim config filtering entity records on entity_type.

    Args:
        value: The prop__entity_type filter value — a scalar or a list.
        with_incremental: If True, include a sim_period_ns incremental block.

    Returns:
        The ExportConfig.
    """
    data: dict[str, object] = {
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
                        "filter": {"prop__entity_type": value},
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
    "table 'dim_entity': prop__entity_type value 'admin' is outside the"
    " declared domain of 'entity'; the table will be empty"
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
    "PREDICATE_VALUE_OUTSIDE_DOMAIN": PREDICATE_VALUE_OUTSIDE_DOMAIN,
}
"""Every named notice-code constant: constant name -> code."""


def test_notice_code_registry_values_are_distinct_and_exact() -> None:
    """Every named notice code has its published value, and no two collide
    (tests and consumers key on `code`)."""
    assert _NOTICE_CODES == {
        "COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE": "column-absent-from-corrupted-bundle",
        "ELECTED_KEY_DUPLICATE_CODE": "elected-key-duplicate",
        "NOTICE_KEYS_NOT_DECLARABLE_CSV": "keys-not-declarable-csv",
        "PREDICATE_VALUE_OUTSIDE_DOMAIN": "predicate-value-outside-domain",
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


def _segment_filter_config(value: str | list[str]) -> ExportConfig:
    """A type-1 customer dim filtered on `prop__segment`.

    `customer`'s `segment` has the declared domain `retail` / `business`.

    Args:
        value: The `prop__segment` filter value — a scalar or a list.

    Returns:
        The ExportConfig.
    """
    return ExportConfig.model_validate(
        {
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
                            "filter": {"prop__segment": value},
                        },
                        "key": ["id"],
                        "columns": [{"name": "id", "from": "record_id"}],
                    }
                ]
            },
        }
    )


def _segment_filter_notices(emit_dir: Path, value: str | list[str]) -> list[Notice]:
    """Compile `_segment_filter_config(value)`; return the notices the compile
    emits.

    Args:
        emit_dir: The spanning fixture's emit directory.
        value: The `prop__segment` filter value — a scalar or a list.

    Returns:
        The notices, in emission order.
    """
    config = _segment_filter_config(value).dimensional
    assert config is not None
    sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        build_query_specs(
            emit, config, None, None, sink, base_relations=None, tables=None
        )
    return sink.notices


def _outside_message(value: str, consequence: str) -> str:
    """The dimensional notice text for one `prop__segment` value outside the
    declared domain."""
    return (
        f"table 'dim_customer': prop__segment value '{value}' is outside the"
        f" declared domain of 'customer'; {consequence}"
    )


def test_domain_scalar_outside_emits_one_notice_no_warning(
    spanning_dir: Path,
) -> None:
    """A scalar filter value outside the declared domain -> exactly one
    `predicate-value-outside-domain` notice saying the table will be empty; no
    Python warning raised (passes under simplefilter('error'))."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        notices = _segment_filter_notices(spanning_dir, "wholesale")

    assert notices == [
        Notice(
            code=PREDICATE_VALUE_OUTSIDE_DOMAIN,
            message=_outside_message("wholesale", "the table will be empty"),
        )
    ]


def test_domain_value_inside_emits_zero_notices(spanning_dir: Path) -> None:
    """A filter value inside the declared domain -> zero notices."""
    assert _segment_filter_notices(spanning_dir, "retail") == []


def test_domain_list_wholly_outside_emits_one_notice_per_element(
    spanning_dir: Path,
) -> None:
    """A list filter with no element inside the domain -> one notice per
    element, in config order, end-to-end through the compile, each saying the
    table will be empty."""
    notices = _segment_filter_notices(spanning_dir, ["wholesale", "vip"])

    assert notices == [
        Notice(
            code=PREDICATE_VALUE_OUTSIDE_DOMAIN,
            message=_outside_message(value, "the table will be empty"),
        )
        for value in ("wholesale", "vip")
    ]


def test_domain_list_partly_outside_emits_weaker_wording(spanning_dir: Path) -> None:
    """A list filter with some elements inside the domain -> one notice per
    outside element only, end-to-end through the compile, with the weaker 'it
    contributes no rows' wording — the table is not, in fact, empty."""
    notices = _segment_filter_notices(spanning_dir, ["retail", "wholesale"])

    assert notices == [
        Notice(
            code=PREDICATE_VALUE_OUTSIDE_DOMAIN,
            message=_outside_message("wholesale", "it contributes no rows"),
        )
    ]


def test_build_query_specs_notice_sequence_deterministic(tmp_path: Path) -> None:
    """Two identical build_query_specs runs -> identical notice sequences."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_filter("admin")
    assert config.dimensional is not None

    first_sink = RecordingNoticeSink()
    second_sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            first_sink,
            base_relations=None,
            tables=None,
        )
        build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            second_sink,
            base_relations=None,
            tables=None,
        )

    assert first_sink.notices == second_sink.notices
    assert len(first_sink.notices) == 1


# ---------------------------------------------------------------------------
# export_dimensional threads the sink; output is sink-choice-independent
# ---------------------------------------------------------------------------


def test_export_dimensional_output_identical_with_or_without_outside_value(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """export_dimensional threads notice_sink to the compile; an export whose
    filter carries a value outside the declared domain writes byte-identical
    output to one without it — the notice changes no output."""
    out_with = tmp_path / "out_with"
    out_without = tmp_path / "out_without"
    out_with.mkdir()
    out_without.mkdir()

    sink = RecordingNoticeSink()
    with open_emit(spanning_dir) as emit:
        export_dimensional(
            emit,
            _segment_filter_config(["retail", "wholesale"]),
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
            _segment_filter_config(["retail"]),
            out_without,
            "csv",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )

    assert [n.code for n in sink.notices] == [PREDICATE_VALUE_OUTSIDE_DOMAIN]
    assert (out_with / "dim_customer.csv").read_bytes() == (
        out_without / "dim_customer.csv"
    ).read_bytes()


# ---------------------------------------------------------------------------
# export_window / export_incremental_next thread the sink to the compile
# ---------------------------------------------------------------------------


def test_export_window_threads_sink_to_dimensional_compile(tmp_path: Path) -> None:
    """export_window threads notice_sink to build_query_specs for a range export.

    The sole table (`dim_entity`, a type-1 dim) is 'snapshot'-class, so the
    horizon compile opens only the end horizon — the plan notice reaches the
    sink once."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_filter("admin")
    out = tmp_path / "range.duckdb"
    window = Window(index=None, start_ns=0, end_ns=10**12, label="range")
    sink = RecordingNoticeSink()

    with open_emit(emit_dir) as emit:
        export_window(
            emit, config, out, "duckdb", None, window, None, sink, None, supplements=()
        )

    assert len(sink.notices) == 1
    assert sink.notices[0].code == PREDICATE_VALUE_OUTSIDE_DOMAIN


def test_export_incremental_next_drip_reemits_notices_each_invocation(
    tmp_path: Path,
) -> None:
    """A --next drip re-emits its compile's notices each invocation."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_filter("admin", with_incremental=True)
    out = tmp_path / "wh.duckdb"

    first_sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        first_outcome = export_incremental_next(
            emit, config, out, "duckdb", None, first_sink, None, supplements=()
        )
    assert first_outcome.status == "emitted"

    second_sink = RecordingNoticeSink()
    with open_emit(emit_dir) as emit:
        second_outcome = export_incremental_next(
            emit, config, out, "duckdb", None, second_sink, None, supplements=()
        )
    assert second_outcome.status == "emitted"

    assert first_sink.notices == second_sink.notices
    assert (
        len(first_sink.notices) == 1
    )  # 'dim_entity' is snapshot-class: end horizon only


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


def test_cli_export_notice_on_stderr_exit_zero_output_unchanged(
    spanning_dir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """CLI export with an outside value: the notice's message on stderr, exit
    0, and output byte-identical to the export without the outside value
    (which exits 0 with empty stderr)."""
    out_with = tmp_path / "out_with"
    out_without = tmp_path / "out_without"
    out_with.mkdir()
    out_without.mkdir()

    exit_with = cmd_export(
        spanning_dir,
        _write_config(
            _segment_filter_config(["retail", "wholesale"]), tmp_path / "with.yaml"
        ),
        out_with,
        "csv",
    )
    err_with = capsys.readouterr().err
    exit_without = cmd_export(
        spanning_dir,
        _write_config(_segment_filter_config(["retail"]), tmp_path / "without.yaml"),
        out_without,
        "csv",
    )
    err_without = capsys.readouterr().err

    assert exit_with == exit_without == 0
    assert err_with == (
        f"notice: {_outside_message('wholesale', 'it contributes no rows')}\n"
    )
    assert err_without == ""
    assert (out_with / "dim_customer.csv").read_bytes() == (
        out_without / "dim_customer.csv"
    ).read_bytes()


def test_cli_export_run_twice_byte_identical_notice_sequence(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Running the same export twice produces byte-identical stderr notices."""
    emit_dir = _build_notice_emit(tmp_path)
    config = _config_with_filter("admin")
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

    assert first_err == second_err == f"notice: {_ADMIN_OUTSIDE_MESSAGE}\n"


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
