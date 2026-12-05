"""The streaming engine's per-stream existence query (`streams_with_events`).

The consumer's gating set is asked of one `SELECT EXISTS` statement per
declared stream, composed from the same per-stream fold and selection the
event path reads (Decision 1, F4): its answer equals the topics of a full run
on every golden scenario, a `where`-emptied topic is absent, no statement
sorts, and an eager-rule failure raises before any statement runs.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml
from _support.notices import discard_notice_sink
from recipes._recipe_fixture import build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.streaming.engine import (
    iter_stream_events,
    streams_with_events,
)
from fabulexa_forge.reader.emit import open_emit

from ._engine_spies import CountingEmit, plan_operators
from ._golden_scenarios import SCENARIOS, build_golden_emit, scenario_config

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.emit import Emit

_WARD_BEDS = """
content: membership-events
streams:
  - name: north_ward_beds
    membership: {kind: bed, property: capacity__holders}
    fields: [subject, claim]
    where: {prop__ward: north}
  - name: south_ward_beds
    membership: {kind: bed, property: capacity__holders}
    fields: [subject, claim]
    where: {prop__ward: south}
"""
"""Decision 2's `membership-owner-where` streams: b002 (south) is never held."""

_BEDS_BY_WARD = """
content: state-changes
streams:
  - name: north_beds
    kind: bed
    properties: [ward]
    where: {prop__ward: north}
  - name: east_beds
    kind: bed
    properties: [ward]
    where: {prop__ward: east}
"""
"""A kind stream whose `where` selects no bed, beside one that selects b001."""

_UNKNOWN_KIND_LABEL = """
content: state-changes
kind_labels: {nope: anything}
streams:
  - name: sensors
    kind: sensor
    properties: [status]
"""
"""A config failing an eager rule: a `kind_labels` key naming no sidecar kind."""


def _config(text: str) -> StreamConfig:
    """A StreamConfig from its YAML."""
    return StreamConfig.model_validate(yaml.safe_load(text))


def _anchor(emit: Emit, config: StreamConfig) -> EffectiveAnchor | None:
    """The anchor a CLI run resolves: the config's rebase over the runtime."""
    return resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)


def _existence_statements(emit_dir: Path, config: StreamConfig) -> list[str]:
    """Every statement `streams_with_events` runs through `Emit.query`."""
    with open_emit(emit_dir) as emit:
        counting = CountingEmit(emit)
        streams_with_events(
            cast("Emit", counting), config, _anchor(emit, config), discard_notice_sink
        )
    return counting.sql_of("query")


@pytest.fixture(scope="module")
def plant_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The golden scenarios' plant world."""
    return build_golden_emit(tmp_path_factory.mktemp("plant"))


@pytest.fixture(scope="module")
def recipe_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The recipe world, as declared."""
    dest = tmp_path_factory.mktemp("recipe")
    build_recipe_emit(dest)
    return dest


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_answer_equals_the_topics_of_a_full_run(
    plant_emit: Path, scenario: str
) -> None:
    """On every golden scenario, the answer is the set of topics a whole-tape
    `iter_stream_events` run routes an event to."""
    config = scenario_config(scenario)
    with open_emit(plant_emit) as emit:
        anchor = _anchor(emit, config)
        routed = {
            e.topic
            for e in iter_stream_events(emit, config, anchor, discard_notice_sink)
        }
        answer = streams_with_events(emit, config, anchor, discard_notice_sink)
    assert answer == routed


def test_where_emptied_membership_topic_is_absent(recipe_emit: Path) -> None:
    """A membership topic whose owner `where` selects no held collection is
    absent; its sibling is present."""
    config = _config(_WARD_BEDS)
    with open_emit(recipe_emit) as emit:
        answer = streams_with_events(
            emit, config, _anchor(emit, config), discard_notice_sink
        )
    assert answer == {"north_ward_beds"}


def test_where_emptied_kind_topic_is_absent(recipe_emit: Path) -> None:
    """A kind stream whose `where` selects no record is absent; its sibling
    is present."""
    config = _config(_BEDS_BY_WARD)
    with open_emit(recipe_emit) as emit:
        answer = streams_with_events(
            emit, config, _anchor(emit, config), discard_notice_sink
        )
    assert answer == {"north_beds"}


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_existence_statements_do_not_sort(plant_emit: Path, scenario: str) -> None:
    """One `SELECT EXISTS` statement per declared stream, none with an
    ORDER_BY operator in its EXPLAIN."""
    config = scenario_config(scenario)
    statements = [
        sql
        for sql in _existence_statements(plant_emit, config)
        if sql.startswith("SELECT EXISTS")
    ]
    assert len(statements) == len(config.streams)
    with open_emit(plant_emit) as emit:
        for sql in statements:
            assert "ORDER_BY" not in plan_operators(emit, sql), sql


def test_eager_rule_failure_raises_before_any_statement(plant_emit: Path) -> None:
    """A config failing an eager rule raises the same ExportError subclass
    `iter_stream_events` raises, and runs no statement first."""
    config = _config(_UNKNOWN_KIND_LABEL)
    with open_emit(plant_emit) as emit:
        anchor = _anchor(emit, config)
        with pytest.raises(ExportError) as engine_error:
            iter_stream_events(emit, config, anchor, discard_notice_sink)
        counting = CountingEmit(emit)
        with pytest.raises(type(engine_error.value)):
            streams_with_events(
                cast("Emit", counting), config, anchor, discard_notice_sink
            )
    assert counting.statements == []
