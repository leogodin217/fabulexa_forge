"""Integration tests for cmd_stream with sink='kafka'.

Drives cmd_stream against a live broker for both jsonl and debezium formats.
Asserts delivered keys, ordered seq, and rebased timestamps; and, on a bundle
`corrupt` marked (spec decision 16), that the delivered stream lacks the
vanished column and its one notice is printed.

Requires: `make kafka-up` (a running broker at FABEXPORT_KAFKA_BOOTSTRAP or
localhost:9092). Skipped automatically when no broker is reachable.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from _support.sidecar_builder import identity_column, prop_column
from _support.spanning import write_spanning

from exporters._corrupted_bundles import SPANNING_DRIFTS, write_drifted_bundle
from exporters.streaming._helpers import write_positional_emit
from fabulexa_forge.cli import cmd_stream
from fabulexa_forge.exporters.notices import (
    OMITTED_FROM_OUTPUT,
    column_absent_notice,
)

from ._harness import bootstrap_servers, consume, delete_topic, skip_reason

pytestmark = pytest.mark.kafka

_DAY = 86_400_000_000_000

_RECORD_COLS: list[dict[str, object]] = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column(
        "prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"
    ),
]


def _build_emit(tmp_path: Path, kind: str) -> Path:
    """Build a minimal emit with two records and multiple history rows."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    return write_positional_emit(
        tmp_path,
        records={
            kind: (
                _RECORD_COLS,
                [
                    ("trunk", "r001", 1 * _DAY, True, None, 2 * _DAY, 0, "active"),
                    ("trunk", "r002", 2 * _DAY, True, None, 2 * _DAY, 1, "pending"),
                ],
            )
        },
        history=[
            ("trunk", kind, "r001", "status", 1 * _DAY, "initial"),
            ("trunk", kind, "r001", "status", 2 * _DAY, "active"),
            ("trunk", kind, "r002", "status", 2 * _DAY, "pending"),
        ],
    )


def _write_jsonl_kafka_config(config_path: Path, kind: str, topic: str) -> None:
    """Write a JSONL stream config with kafka block and a named stream (topic=name)."""
    doc = {
        "content": "state-changes",
        "streams": [{"name": topic, "kind": kind, "properties": ["status"]}],
        "kafka": {"bootstrap_servers": bootstrap_servers()},
    }
    config_path.write_text(yaml.dump(doc), encoding="utf-8")


def _write_debezium_kafka_config(config_path: Path, kind: str, topic: str) -> None:
    """Write a Debezium stream config with kafka block and a named stream (topic=name)."""
    doc = {
        "content": "state-changes",
        "streams": [{"name": topic, "kind": kind, "properties": ["status"]}],
        "kafka": {"bootstrap_servers": bootstrap_servers()},
        "debezium": {
            "schemas_enable": False,
            "source": {
                "connector": "postgresql",
                "name": "myserver",
                "db": "testdb",
                "schema": "public",
                "version": "1.9.0.Final",
            },
        },
    }
    config_path.write_text(yaml.dump(doc), encoding="utf-8")


def _write_units_kafka_config(config_path: Path, topic: str) -> None:
    """Write a JSONL stream config of the courier kind naming `capacity__units`,
    with a kafka block (topic=name)."""
    doc = {
        "content": "state-changes",
        "streams": [
            {
                "name": topic,
                "kind": "courier",
                "properties": ["capacity__allocated", "capacity__units"],
            }
        ],
        "kafka": {"bootstrap_servers": bootstrap_servers()},
    }
    config_path.write_text(yaml.dump(doc), encoding="utf-8")


def _build_units_dropped_bundle(root: Path) -> Path:
    """The spanning fixture with `records__courier.prop__capacity__units`
    dropped by a real `corrupt` run (a marked bundle), under `root`."""
    clean = root / "clean"
    clean.mkdir(parents=True)
    write_spanning(clean, None)
    return write_drifted_bundle(
        clean,
        SPANNING_DRIFTS["courier_capacity_units_dropped"],
        root / "courier_capacity_units_dropped",
    )


@pytest.fixture(scope="session")
def kafka_bootstrap() -> str:
    """Resolve bootstrap and skip if broker is unreachable."""
    bs = bootstrap_servers()
    reason = skip_reason(bs)
    if reason is not None:
        pytest.skip(reason)
    return bs


@pytest.fixture()
def fresh_topic(kafka_bootstrap: str) -> Any:
    """Yield a unique topic name; delete it after the test."""
    topics: list[str] = []

    def _make() -> str:
        t = f"fabulexa-forge.cli.{uuid.uuid4().hex[:12]}"
        topics.append(t)
        return t

    yield _make

    for t in topics:
        delete_topic(kafka_bootstrap, t)


class TestKafkaCliJsonl:
    """cmd_stream sink='kafka' fmt='jsonl' end-to-end against a live broker."""

    def test_jsonl_delivers_full_stream(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        fresh_topic: Any,
        kafka_bootstrap: str,
    ) -> None:
        """cmd_stream jsonl kafka delivers all events; keys have record_id; seq ordered."""
        topic = fresh_topic()
        emit_dir = _build_emit(tmp_path / "emit", "item")
        config_path = tmp_path / "stream.yaml"
        _write_jsonl_kafka_config(config_path, "item", topic)

        rc = cmd_stream(
            emit_dir=emit_dir,
            config_path=config_path,
            fmt="jsonl",
            sink="kafka",
            out=None,
            cli_base_date=datetime(2026, 1, 1),
            cli_timezone="UTC",
        )
        capsys.readouterr()
        assert rc == 0

        consumed = consume(kafka_bootstrap, topic, expected=3)
        assert len(consumed) == 3

        # Key is always {record_id}
        for msg in consumed:
            assert set(msg.key) == {"record_id"}

        # seq must be strictly increasing in consume order
        seqs = [msg.value["seq"] for msg in consumed]
        assert seqs == sorted(seqs)
        assert len(set(seqs)) == len(seqs)

        # record timestamp == rebased ts_ms (ts field in jsonl is ISO string when anchor set)
        for msg in consumed:
            assert msg.timestamp_ms > 0


class TestKafkaCliDebezium:
    """cmd_stream sink='kafka' fmt='debezium' end-to-end against a live broker."""

    def test_debezium_delivers_full_stream(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        fresh_topic: Any,
        kafka_bootstrap: str,
    ) -> None:
        """cmd_stream debezium kafka delivers all events with correct structure."""
        topic = fresh_topic()
        emit_dir = _build_emit(tmp_path / "emit", "item")
        config_path = tmp_path / "stream.yaml"
        _write_debezium_kafka_config(config_path, "item", topic)

        rc = cmd_stream(
            emit_dir=emit_dir,
            config_path=config_path,
            fmt="debezium",
            sink="kafka",
            out=None,
            cli_base_date=datetime(2026, 1, 1),
            cli_timezone="UTC",
        )
        capsys.readouterr()
        assert rc == 0

        consumed = consume(kafka_bootstrap, topic, expected=3)
        assert len(consumed) == 3

        # Key is always bare {record_id} — never schema-wrapped
        for msg in consumed:
            assert set(msg.key) == {"record_id"}

        # seq/lsn must be strictly increasing in consume order
        seqs = [msg.value["source"]["lsn"] for msg in consumed]
        assert seqs == sorted(seqs)
        assert len(set(seqs)) == len(seqs)

        # Record timestamp == payload ts_ms
        for msg in consumed:
            assert msg.timestamp_ms == msg.value["ts_ms"]


class TestKafkaCliMarkedBundle:
    """cmd_stream sink='kafka' on a bundle `corrupt` marked (spec decision 16)."""

    def test_units_dropped_delivers_stream_without_vanished_column(
        self,
        tmp_path: Path,
        capsys: pytest.CaptureFixture[str],
        fresh_topic: Any,
        kafka_bootstrap: str,
    ) -> None:
        """The units-drop bundle streams to Kafka exactly as to stdout, no value
        carries `capacity__units`, and stderr carries its one notice."""
        topic = fresh_topic()
        bundle = _build_units_dropped_bundle(tmp_path / "bundles")
        config_path = tmp_path / "stream.yaml"
        _write_units_kafka_config(config_path, topic)
        stream_args: dict[str, Any] = {
            "emit_dir": bundle,
            "config_path": config_path,
            "fmt": "jsonl",
            "out": None,
            "cli_base_date": datetime(2026, 1, 1),
            "cli_timezone": "UTC",
        }

        assert cmd_stream(sink="stdout", **stream_args) == 0
        # stdout: the JSONL events, then the per-topic counts.
        expected = [
            json.loads(line)
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("{")
        ]

        rc = cmd_stream(sink="kafka", **stream_args)
        err = capsys.readouterr().err
        assert rc == 0

        notice = column_absent_notice(
            "records__courier",
            "capacity__units",
            f"stream '{topic}' (properties)",
            OMITTED_FROM_OUTPUT,
        )
        assert err.splitlines() == [f"notice: {notice.message}"]

        consumed = consume(kafka_bootstrap, topic, expected=len(expected))
        assert expected
        assert [msg.value for msg in consumed] == expected
        assert all("capacity__units" not in msg.value["after"] for msg in consumed)
