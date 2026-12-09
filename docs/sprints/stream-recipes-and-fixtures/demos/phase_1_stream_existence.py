#!/usr/bin/env python
"""
Demo: the consumer's gating set from a per-stream existence query.

Builds the recipe world (the bed world), then asks `streams_with_events` of
two configs: a state-changes `patients` stream over `patient`, and Decision
2's `north_ward_beds` / `south_ward_beds` membership streams (b002, the south
ward's only bed, is never held, so `south_ward_beds` is empty). For each, it
prints the answer, every statement run (each a `SELECT EXISTS ...`) and the
batches read (none). Then it asks the same through the mixer's
`_nonempty_mixer_topics`.

Sprint: stream-recipes-and-fixtures
Phase: 1

Run from the worktree root (the demos/ directory of this sprint):
    uv run python <sprint>/demos/phase_1_stream_existence.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import cast

sys.path.insert(0, str(Path.cwd() / "tests"))

import yaml  # noqa: E402
from _support.notices import discard_notice_sink  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from exporters.streaming._engine_spies import CountingEmit  # noqa: E402
from fabulexa_forge.anchor import resolve_effective_anchor  # noqa: E402
from fabulexa_forge.cli import _nonempty_mixer_topics  # noqa: E402
from fabulexa_forge.config.models import StreamConfig  # noqa: E402
from fabulexa_forge.exporters.streaming.engine import (  # noqa: E402
    build_topic_set,
    streams_with_events,
)
from fabulexa_forge.reader.emit import Emit, open_emit  # noqa: E402

PATIENTS_CONFIG = """
content: state-changes
streams:
  - name: patients
    kind: patient
    properties: [status]
"""

WARD_BEDS_CONFIG = """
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

_SQL_PREVIEW = 60


def _ask(emit: Emit, label: str, text: str) -> tuple[str, ...]:
    """Ask both surfaces of one config; return the mixer helper's answer."""
    config = StreamConfig.model_validate(yaml.safe_load(text))
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), config.rebase, None, None)
    assert anchor is not None
    topic_set = build_topic_set(config)

    counting = CountingEmit(emit)
    answer = streams_with_events(
        cast("Emit", counting), config, anchor, discard_notice_sink
    )
    print(f"== {label}: declared topics {list(topic_set)}")
    print(f"   streams_with_events -> {sorted(answer)}")
    for surface, sql in counting.statements:
        print(f"   {surface}: {sql[:_SQL_PREVIEW]}...")
    print(f"   query_batches statements: {len(counting.sql_of('query_batches'))}")
    print(f"   batches read: {sum(len(a) for a in counting.answers)}")

    counting = CountingEmit(emit)
    nonempty = _nonempty_mixer_topics(cast("Emit", counting), config, anchor, topic_set)
    print(f"   _nonempty_mixer_topics -> {list(nonempty)}")
    print(f"   batches read: {sum(len(a) for a in counting.answers)}")
    if counting.sql_of("query_batches") or counting.answers:
        raise SystemExit("FAIL: an event row was read")
    return nonempty


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        emit_dir = Path(tmp)
        build_recipe_emit(emit_dir)
        with open_emit(emit_dir) as emit:
            patients = _ask(emit, "patients", PATIENTS_CONFIG)
            beds = _ask(emit, "ward beds", WARD_BEDS_CONFIG)
    if patients != ("patients",) or beds != ("north_ward_beds",):
        print(f"FAIL: unexpected gating sets {patients} / {beds}")
        return 1
    print("SUCCESS: gating sets from one SELECT EXISTS per stream; no batch read")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
