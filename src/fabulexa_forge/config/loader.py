"""YAML loader for the export and streaming configurations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from fabulexa_forge.config.models import CorruptConfig, ExportConfig, StreamConfig
from fabulexa_forge.errors import ConfigError
from fabulexa_forge.written_time import UnquotedTime


class _ConfigLoader(yaml.SafeLoader):
    """SafeLoader variant that refuses duplicate mapping keys at any depth and
    leaves a date or a time as the author wrote it.

    Overrides construct_mapping — invoked for every mapping node, including
    ones nested inside sequences — so the refusal applies uniformly regardless
    of depth. What YAML would turn into a date, a datetime or, for `12:30:00`,
    a number of seconds becomes an `UnquotedTime` (written_time).
    """

    def __init__(self, stream: str, label: str, path: Path) -> None:
        super().__init__(stream)
        self._label = label
        self._path = path

    def construct_mapping(
        self, node: yaml.MappingNode, deep: bool = False
    ) -> dict[Any, Any]:
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in mapping:
                line = key_node.start_mark.line + 1
                raise ConfigError(
                    f"duplicate key '{key}' in {self._label} {self._path} "
                    f"at line {line}"
                )
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping

    def construct_unquoted_time(self, node: yaml.ScalarNode) -> UnquotedTime:
        """The text of a scalar YAML resolves to a date or a datetime."""
        return UnquotedTime(str(self.construct_scalar(node)))

    def construct_unquoted_int(self, node: yaml.ScalarNode) -> int | UnquotedTime:
        """An integer, or the text of a clock reading (`12:30:00`)."""
        if ":" in str(self.construct_scalar(node)):
            return self.construct_unquoted_time(node)
        return self.construct_yaml_int(node)

    def construct_unquoted_float(self, node: yaml.ScalarNode) -> float | UnquotedTime:
        """A float, or the text of a clock reading (`12:30:00.5`)."""
        if ":" in str(self.construct_scalar(node)):
            return self.construct_unquoted_time(node)
        return self.construct_yaml_float(node)


_ConfigLoader.add_constructor(
    "tag:yaml.org,2002:timestamp", _ConfigLoader.construct_unquoted_time
)
_ConfigLoader.add_constructor(
    "tag:yaml.org,2002:int", _ConfigLoader.construct_unquoted_int
)
_ConfigLoader.add_constructor(
    "tag:yaml.org,2002:float", _ConfigLoader.construct_unquoted_float
)


def _refusal_text(exc: ValidationError) -> str:
    """A validation failure's text, and for a date or a time that stands
    unquoted where a text or a number belongs, how to write it.

    Args:
        exc: The failure.

    Returns:
        Pydantic's text, then one line per such date or time.
    """
    unquoted = dict.fromkeys(
        error["input"].text
        for error in exc.errors()
        if isinstance(error["input"], UnquotedTime) and error["type"] != "value_error"
    )
    return "\n".join(
        [
            str(exc),
            *(
                f"{text} stands without quotes, so YAML reads a date or a time;"
                f" this place takes none. If a text is meant, write '{text}'"
                for text in unquoted
            ),
        ]
    )


def load_yaml_mapping(raw: str, label: str, path: Path) -> object:
    """Parse config YAML, refusing duplicate mapping keys.

    The shared parse step for the export, streaming, and corrupt loaders.
    Duplicate keys are refused rather than resolved last-wins, and a date or a
    time without quotes comes back as an `UnquotedTime`.

    Args:
        raw: The file's text.
        label: The config kind, for the message ('export config',
            'stream config', 'corrupt config').
        path: The file's path, named in the message.

    Returns:
        The parsed YAML document.

    Raises:
        ConfigError: The text is not valid YAML, or a mapping carries the same
            key twice at any depth. The duplicate-key message is
            "duplicate key '{key}' in {label} {path} at line {line}".
    """
    loader = _ConfigLoader(raw, label, path)
    try:
        return loader.get_single_data()
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {label} {path}: {exc}") from exc
    finally:
        loader.dispose()  # type: ignore[no-untyped-call]


def load_export_config(path: Path) -> ExportConfig:
    """Load and parse a YAML export config.

    Args:
        path: Path to the export-config YAML file.

    Returns:
        A validated ExportConfig whose `config_dir` is the absolute directory
        `path` names (symlinks not followed).

    Raises:
        ConfigError: The file is missing, not valid YAML, has a duplicate
            mapping key, or fails Pydantic validation (unknown field, missing
            required field, or a model validator — e.g. a column with zero or
            multiple source modes).
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"export config file not found: {path}") from None

    data = load_yaml_mapping(raw, "export config", path)

    try:
        config = ExportConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(
            f"export config validation failed: {_refusal_text(exc)}"
        ) from exc
    config._config_dir = path.absolute().parent
    return config


def load_stream_config(path: Path) -> StreamConfig:
    """Load and parse a streaming-config YAML file.

    The streaming sibling of load_export_config: read the file, parse YAML,
    validate as a StreamConfig. Hard-bound to StreamConfig — no mode dispatch
    (streaming is a sibling envelope, not a mode of ExportConfig). The
    read-YAML → StreamConfig.model_validate → ConfigError path mirrors the
    shipped loader exactly.

    Args:
        path: Path to the streaming-config YAML file.

    Returns:
        A validated StreamConfig.

    Raises:
        ConfigError: The file is missing, is not valid YAML, has a duplicate
            mapping key, or fails Pydantic validation (unknown / missing
            field, or a model validator — e.g. an empty or duplicate `kinds`,
            or a prop__-prefixed property name).
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"stream config file not found: {path}") from None

    data = load_yaml_mapping(raw, "stream config", path)

    try:
        return StreamConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(
            f"stream config validation failed: {_refusal_text(exc)}"
        ) from exc


def load_corrupt_config(path: Path) -> CorruptConfig:
    """Load and parse a YAML corrupter config.

    The corrupter sibling of load_export_config / load_stream_config: read the
    file, parse YAML, validate as a CorruptConfig — the same read →
    model_validate → ConfigError shape, hard-bound to CorruptConfig (corrupting
    is not a mode).

    Args:
        path: Path to the corrupter-config YAML file.

    Returns:
        A validated CorruptConfig.

    Raises:
        ConfigError: The file is missing, is not valid YAML, has a duplicate
            mapping key, or fails Pydantic validation (unknown / missing
            field, or a model validator — e.g. an empty operations list, an
            amount with neither or both of rate / count, or a schema_drift
            with a row filter).
    """
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"corrupt config file not found: {path}") from None

    data = load_yaml_mapping(raw, "corrupt config", path)

    try:
        return CorruptConfig.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(
            f"corrupt config validation failed: {_refusal_text(exc)}"
        ) from exc
