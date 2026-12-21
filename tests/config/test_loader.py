"""Tests for load_export_config."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
import yaml

from exporters.companion._fixtures import titled_config, write_minimal_emit
from fabulexa_forge.cli import main
from fabulexa_forge.config.loader import (
    load_corrupt_config,
    load_export_config,
    load_stream_config,
    load_yaml_mapping,
)
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ConfigError

MINIMAL_VALID_YAML = textwrap.dedent("""\
    title: Test export
    mode: dimensional
    dimensional:
      tables:
        - name: dim_actor
          role: dim
          scd: type1
          source:
            grain: records
            kind: actor
          key: [id]
          columns:
            - name: id
              from: record_id
""")


def test_missing_file_raises_config_error(tmp_path: Path) -> None:
    """Missing file raises ConfigError."""
    with pytest.raises(ConfigError, match="not found"):
        load_export_config(tmp_path / "does_not_exist.yaml")


def test_invalid_yaml_raises_config_error(tmp_path: Path) -> None:
    """Invalid YAML raises ConfigError."""
    bad = tmp_path / "bad.yaml"
    bad.write_text("mode: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_export_config(bad)


def test_unknown_top_level_field_raises_config_error(tmp_path: Path) -> None:
    """Unknown top-level field raises ConfigError."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(MINIMAL_VALID_YAML + "unknown_field: bad\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="validation failed"):
        load_export_config(cfg)


def test_valid_config_loads(tmp_path: Path) -> None:
    """A valid YAML config loads to an ExportConfig."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(MINIMAL_VALID_YAML, encoding="utf-8")
    result = load_export_config(cfg)
    assert result.mode == "dimensional"
    assert result.dimensional is not None
    assert len(result.dimensional.tables) == 1
    assert result.dimensional.tables[0].name == "dim_actor"


def test_missing_required_field_raises_config_error(tmp_path: Path) -> None:
    """A config missing a required field raises ConfigError."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text("title: Test export\nmode: dimensional\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="validation failed"):
        load_export_config(cfg)


# ---------------------------------------------------------------------------
# `config_dir` — the directory the config file was loaded from
# ---------------------------------------------------------------------------


def test_config_dir_is_absolute_for_a_relative_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative path gives the absolute directory, whatever the working
    directory is later."""
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "cfg.yaml").write_text(MINIMAL_VALID_YAML, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    config = load_export_config(Path("configs/cfg.yaml"))
    monkeypatch.chdir(tmp_path.parent)
    assert config.config_dir == tmp_path / "configs"


def test_config_dir_of_a_linked_config_is_the_links_directory(tmp_path: Path) -> None:
    """A symlinked config resolves beside the link, not beside its target."""
    for name in ("target", "link"):
        (tmp_path / name).mkdir()
    target = tmp_path / "target" / "cfg.yaml"
    target.write_text(MINIMAL_VALID_YAML, encoding="utf-8")
    link = tmp_path / "link" / "cfg.yaml"
    link.symlink_to(target)
    assert load_export_config(link).config_dir == tmp_path / "link"


def test_config_dir_is_kept_by_a_copy_and_never_dumped(tmp_path: Path) -> None:
    """`model_copy` keeps the directory; the dump equals that of the same
    config built in memory, which has none."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(MINIMAL_VALID_YAML, encoding="utf-8")
    loaded = load_export_config(cfg)
    in_memory = ExportConfig.model_validate(yaml.safe_load(MINIMAL_VALID_YAML))
    assert loaded.model_copy(update={"title": "Other"}).config_dir == tmp_path
    assert in_memory.config_dir is None
    assert loaded.model_dump() == in_memory.model_dump()


@pytest.mark.parametrize("key", ["config_dir", "_config_dir"])
def test_config_dir_cannot_be_set_in_yaml(tmp_path: Path, key: str) -> None:
    """`config_dir` is not a config key."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(MINIMAL_VALID_YAML + f"{key}: /data\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="validation failed"):
        load_export_config(cfg)


# ---------------------------------------------------------------------------
# `title` — refused at load, through the CLI
# ---------------------------------------------------------------------------


def _export_refusal(
    tmp_path: Path, config: object, capsys: pytest.CaptureFixture[str]
) -> str:
    """The stderr of an `export` refused (exit 1, nothing written) for
    `config`, over an emit that exports."""
    emit_dir, out = tmp_path / "emit", tmp_path / "out"
    emit_dir.mkdir()
    out.mkdir()
    write_minimal_emit(emit_dir)
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(yaml.safe_dump(config), encoding="utf-8")
    assert main(["export", str(emit_dir), str(cfg), str(out), "--fmt", "csv"]) == 1
    assert list(out.iterdir()) == []
    return capsys.readouterr().err


@pytest.mark.parametrize("mode", ["dimensional", "source", "base"])
def test_config_without_title_is_refused_saying_what_to_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], mode: str
) -> None:
    """Every mode's otherwise loadable config needs a title."""
    untitled = titled_config(mode).model_dump(
        mode="json", by_alias=True, exclude_none=True, exclude={"title"}
    )
    assert (
        "title is required: the dataset's name, shown as the first line of the"
        ' export\'s README, e.g. title: "Riverside Hospital: data warehouse"'
    ) in _export_refusal(tmp_path, untitled, capsys)


@pytest.mark.parametrize(
    "title",
    ["", " \t ", "a\nb", "a\n", "a\rb", "a\x0bb", "a\u2028b"],
    ids=["empty", "whitespace", "lf", "trailing_lf", "cr", "vt", "line_separator"],
)
def test_title_blank_or_holding_a_line_break_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], title: str
) -> None:
    """`title` is one non-blank line; any `str.splitlines` boundary breaks it."""
    refusal = _export_refusal(tmp_path, {"title": title, "mode": "base"}, capsys)
    assert "title must be one non-blank line" in refusal


def test_config_that_is_not_a_mapping_is_refused_for_its_type(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A YAML list is no config at all: the message is not about the title."""
    refusal = _export_refusal(tmp_path, ["mode"], capsys)
    assert "export config validation failed" in refusal
    assert "title is required" not in refusal


# ---------------------------------------------------------------------------
# load_yaml_mapping — duplicate-key refusal
# ---------------------------------------------------------------------------

MINIMAL_VALID_STREAM_YAML = textwrap.dedent("""\
    content: state-changes
    streams:
      - name: patients
        kind: patient
        properties:
          - name
          - status
""")

MINIMAL_VALID_CORRUPT_YAML = textwrap.dedent("""\
    seed: 1
    operations:
      - kind: null_cells
        target:
          table: records__patient
          columns: [prop__email]
        amount: { rate: 0.05 }
""")


def test_duplicate_top_level_key_raises_config_error(tmp_path: Path) -> None:
    """A duplicate top-level key names file, key, and line."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(
        "title: Test export\nmode: dimensional\nmode: streaming\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="duplicate key 'mode'") as exc_info:
        load_export_config(cfg)
    message = str(exc_info.value)
    assert str(cfg) in message
    assert "line 3" in message


def test_duplicate_nested_key_raises_config_error(tmp_path: Path) -> None:
    """A duplicate key nested inside a mapping (not a list item) is refused."""
    yaml_text = textwrap.dedent("""\
        title: Test export
        mode: dimensional
        dimensional:
          tables:
            - name: dim_actor
              role: dim
              scd: type1
              source:
                grain: records
                grain: records
                kind: actor
              key: [id]
              columns:
                - name: id
                  from: record_id
    """)
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(yaml_text, encoding="utf-8")
    with pytest.raises(ConfigError, match="duplicate key 'grain'"):
        load_export_config(cfg)


def test_duplicate_key_inside_list_item_mapping_raises_config_error(
    tmp_path: Path,
) -> None:
    """A duplicate key inside a list item's own mapping is refused."""
    yaml_text = textwrap.dedent("""\
        title: Test export
        mode: dimensional
        dimensional:
          tables:
            - name: dim_actor
              role: dim
              scd: type1
              source:
                grain: records
                kind: actor
              key: [id]
              columns:
                - name: id
                  name: id_alt
                  from: record_id
    """)
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(yaml_text, encoding="utf-8")
    with pytest.raises(ConfigError, match="duplicate key 'name'"):
        load_export_config(cfg)


def test_stream_loader_refuses_duplicate_key_with_stream_label(
    tmp_path: Path,
) -> None:
    """load_stream_config labels the duplicate-key message 'stream config'."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(
        "content: state-changes\ncontent: membership-events\nstreams: []\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="duplicate key 'content' in stream config"):
        load_stream_config(cfg)


def test_corrupt_loader_refuses_duplicate_key_with_corrupt_label(
    tmp_path: Path,
) -> None:
    """load_corrupt_config labels the duplicate-key message 'corrupt config'."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text("seed: 1\nseed: 2\noperations: []\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="duplicate key 'seed' in corrupt config"):
        load_corrupt_config(cfg)


def test_valid_config_with_repeated_values_still_loads(tmp_path: Path) -> None:
    """Repeated *values* (not keys) are not a duplicate-key error."""
    yaml_text = textwrap.dedent("""\
        title: Test export
        mode: dimensional
        dimensional:
          tables:
            - name: dim_actor
              role: dim
              scd: type1
              source:
                grain: records
                kind: actor
              key: [id]
              columns:
                - name: id
                  from: record_id
                - name: id_copy
                  from: record_id
    """)
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(yaml_text, encoding="utf-8")
    result = load_export_config(cfg)
    assert result.dimensional is not None
    assert len(result.dimensional.tables[0].columns) == 2


def test_load_yaml_mapping_parses_clean_document(tmp_path: Path) -> None:
    """load_yaml_mapping returns the parsed document for clean YAML."""
    result = load_yaml_mapping("a: 1\nb: 2\n", "export config", tmp_path / "x.yaml")
    assert result == {"a": 1, "b": 2}


def test_load_yaml_mapping_still_raises_on_malformed_yaml(tmp_path: Path) -> None:
    """load_yaml_mapping still raises ConfigError for genuine YAML syntax errors."""
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_yaml_mapping("a: [unclosed", "export config", tmp_path / "x.yaml")


def test_stream_loader_valid_config_still_loads(tmp_path: Path) -> None:
    """A clean stream config still loads once duplicate-key refusal is in place."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(MINIMAL_VALID_STREAM_YAML, encoding="utf-8")
    result = load_stream_config(cfg)
    assert result.content == "state-changes"


def test_corrupt_loader_valid_config_still_loads(tmp_path: Path) -> None:
    """A clean corrupt config still loads once duplicate-key refusal is in place."""
    cfg = tmp_path / "cfg.yaml"
    cfg.write_text(MINIMAL_VALID_CORRUPT_YAML, encoding="utf-8")
    result = load_corrupt_config(cfg)
    assert result.seed == 1
