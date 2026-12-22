"""The emits the Kafka rig's tests build, held to `validate` without a broker.

The rig's tests carry the `kafka` marker and skip when no broker answers, so
`make check` never builds their emits; an emit a new conformance check refuses
would surface only in CI's Kafka job. These tests build each one here, unmarked.
`test_kafka_rig.py` builds no emit (canned envelopes and hand-made events).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from _support.conformant import assert_conformant, failing_checks

from fabulexa_forge.corrupters.manifest import DefectManifest

from ._emits import build_emit, build_units_dropped_bundle

if TYPE_CHECKING:
    from pathlib import Path


def test_cli_emit_conforms(tmp_path: Path) -> None:
    """The emit `test_kafka_cli.py` streams in jsonl and debezium conforms."""
    assert_conformant(build_emit(tmp_path / "emit", "item"))


def test_units_dropped_bundle_fails_only_its_declared_checks(tmp_path: Path) -> None:
    """The marked bundle fails exactly the checks its `defects.json` declares,
    and the spanning fixture it was corrupted from conforms."""
    bundle = build_units_dropped_bundle(tmp_path)
    manifest = DefectManifest.model_validate_json(
        (bundle / "defects.json").read_text(encoding="utf-8")
    )
    declared = set(manifest.counts.by_impact) - {"none"}

    assert declared
    assert failing_checks(bundle) == declared
    assert_conformant(tmp_path / "clean")
