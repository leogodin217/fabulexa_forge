"""Guard test: demo.yaml joins resolve against each preset's routed topic set.

Covers every committed preset under docs/examples/ that has both a stream.yaml
and a demo.yaml.  No test here needs the preset's bundle/ (gitignored, absent
from most checkouts): build_topic_set is a pure function of the stream config
(the declared stream names), so every check runs everywhere.

Validated constraints per preset:
- Every joins[].fact and joins[].dim is in build_topic_set(config).
- Every windows[] entry is a positive int.
- consumer_offset (when present) is "earliest" or "latest".
- No topic's last dotted segment is kind vocabulary (_support.kind_vocabulary):
  an engine kind (`engine__*`), a format-13 kind (actor, entity, resource,
  journey_instance, tick_decision), queue, id, decision or pairing.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import yaml
from _support.kind_vocabulary import kind_vocabulary_violation

from fabulexa_forge.config.loader import load_stream_config
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from fabulexa_forge.config.models import StreamConfig

_EXAMPLES_ROOT = Path(__file__).parent.parent.parent / "docs" / "examples"

# Presets that have both stream.yaml and demo.yaml.
_PRESET_NAMES = ("nhs", "retail", "ride-sharing", "ride-sharing-marketplace")

# Declared join structure per preset.  Pure read-back presets have no fact→dim
# edges; a future edit that silently adds or removes joins must fail here.
_EXPECTED_JOINS: dict[str, list[dict[str, str]]] = {
    "nhs": [
        {"fact": "nhs.appointment", "dim": "nhs.patient"},
        {"fact": "nhs.clinical_event", "dim": "nhs.patient"},
    ],
    "retail": [
        {"fact": "retail.customer_action", "dim": "retail.customer"},
    ],
    "ride-sharing": [],
    "ride-sharing-marketplace": [
        {"fact": "marketplace.rider", "dim": "marketplace.zone"},
        {"fact": "marketplace.driver", "dim": "marketplace.zone"},
        {"fact": "marketplace.match", "dim": "marketplace.rider"},
        {"fact": "marketplace.match", "dim": "marketplace.driver"},
    ],
}


def _preset_config(name: str) -> Path:
    return _EXAMPLES_ROOT / name / "stream.yaml"


def _preset_demo(name: str) -> Path:
    return _EXAMPLES_ROOT / name / "demo.yaml"


def _load_demo(name: str) -> dict[str, Any]:
    with _preset_demo(name).open() as fh:
        return yaml.safe_load(fh) or {}


@pytest.mark.parametrize("name", _PRESET_NAMES)
def test_demo_joins_resolve_against_topic_set(name: str) -> None:
    """Every join fact/dim in demo.yaml is in the preset's routed topic set.

    Needs no bundle: the topic set is the stream config's declared names.
    """
    demo = _load_demo(name)
    config = load_stream_config(_preset_config(name))
    topic_set = set(build_topic_set(config))

    for entry in demo.get("joins", []):
        fact = entry["fact"]
        dim = entry["dim"]
        assert fact in topic_set, (
            f"preset '{name}': join fact '{fact}' not in topic set {sorted(topic_set)}"
        )
        assert dim in topic_set, (
            f"preset '{name}': join dim '{dim}' not in topic set {sorted(topic_set)}"
        )


@pytest.mark.parametrize("name", _PRESET_NAMES)
def test_demo_join_structure_pinned(name: str) -> None:
    """Pin the exact join list per preset.

    The pure read-back preset (ride-sharing) must have no joins; the nhs
    preset must carry exactly its two declared fact->dim pairs, retail its
    one and the marketplace preset its four. A future edit that silently empties
    a joined preset's joins, or that adds an unresolved join to a read-back
    preset, must fail this test.
    """
    demo = _load_demo(name)
    actual = demo.get("joins") or []
    expected = _EXPECTED_JOINS[name]
    assert actual == expected, (
        f"preset '{name}': join list {actual!r} != expected {expected!r}"
    )


@pytest.mark.parametrize("name", _PRESET_NAMES)
def test_demo_windows_are_positive_ints(name: str) -> None:
    """Every windows[] entry in demo.yaml is a positive int."""
    demo = _load_demo(name)
    for i, entry in enumerate(demo.get("windows", [])):
        assert isinstance(entry, int) and entry > 0, (
            f"preset '{name}': windows[{i}] = {entry!r} is not a positive int"
        )


@pytest.mark.parametrize("name", _PRESET_NAMES)
def test_demo_consumer_offset_valid(name: str) -> None:
    """consumer_offset (when present) is 'earliest' or 'latest'."""
    demo = _load_demo(name)
    offset = demo.get("consumer_offset")
    if offset is not None:
        assert offset in ("earliest", "latest"), (
            f"preset '{name}': consumer_offset={offset!r} is not 'earliest' or 'latest'"
        )


def topic_vocabulary_violations(config: StreamConfig) -> list[str]:
    """Each topic whose last dotted segment is kind vocabulary, with the reason.

    The segment is the whole name when the topic has no namespace.
    """
    violations: list[str] = []
    for topic in build_topic_set(config):
        reason = kind_vocabulary_violation(topic.rsplit(".", 1)[-1])
        if reason is not None:
            violations.append(f"topic '{topic}' {reason}")
    return violations


@pytest.mark.parametrize("name", _PRESET_NAMES)
def test_no_topic_is_an_engine_kind_name(name: str) -> None:
    """No topic's last dotted segment is kind vocabulary.

    Refuses an `engine__` prefix, a format-13 kind, and queue, id, decision
    and pairing (`kind_vocabulary_violation`). Guards the `name: engine__...`
    an unedited `init --mode streaming` proposal writes. Needs no bundle: the
    topic set is the stream config's declared names.
    """
    config = load_stream_config(_preset_config(name))
    assert topic_vocabulary_violations(config) == [], f"preset '{name}'"


@pytest.mark.parametrize("word", ["queue", "id", "decision", "pairing"])
def test_topic_named_for_kind_vocabulary_is_reported(tmp_path: Path, word: str) -> None:
    """A marketplace stream renamed `marketplace.<word>` is reported by the check."""
    document = yaml.safe_load(
        _preset_config("ride-sharing-marketplace").read_text(encoding="utf-8")
    )
    document["streams"][0]["name"] = f"marketplace.{word}"
    copy = tmp_path / "stream.yaml"
    copy.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")

    violations = topic_vocabulary_violations(load_stream_config(copy))

    assert violations == [
        f"topic 'marketplace.{word}' is the kind vocabulary word '{word}'"
    ]


def test_the_built_in_demo_has_the_topics_its_join_names() -> None:
    """`make mixer-demo` without an example: `--join admission:patient`."""
    config = load_stream_config(_EXAMPLES_ROOT.parents[1] / "dev/demo/config.yaml")
    assert set(build_topic_set(config)) == {"patient", "admission"}
