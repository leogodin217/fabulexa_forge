"""Tests for engine-written `prop__` columns as ordinary stream payload (claim 29).

Lifecycle, capacity, booking and parent-link columns are selectable in
`properties` and publish under their property names; a `slice_only` one
(`entered__<L>`) is refused, and `init` omits it under one
'slice-only-column-omitted' notice. Every emit is the spanning fixture
(`_support.spanning`), written through `write_emit` only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.config.models import KindStream, StreamConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.reader.emit import open_emit

from ._helpers import collect_events

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def spanning(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The positive spanning fixture, written once for the module."""
    dest = tmp_path_factory.mktemp("spanning")
    write_spanning(dest, None)
    return dest


def _config(kind: str, properties: list[str]) -> StreamConfig:
    """One kind stream named `stream` over `kind`."""
    return StreamConfig(
        content="state-changes",
        streams=[KindStream(name="stream", kind=kind, properties=properties)],
    )


@pytest.mark.parametrize(
    ("kind", "properties", "first_after"),
    [
        (
            "customer",
            ["state__loyalty", "run__loyalty"],
            {"record_id": "k01", "state__loyalty": "member", "run__loyalty": "1"},
        ),
        (
            "courier",
            ["capacity__units", "capacity__allocated", "capacity__queue"],
            {
                "record_id": "r01",
                "capacity__units": "2",
                "capacity__allocated": "0",
                "capacity__queue": "q01",
            },
        ),
        (
            "depot",
            ["booking__next_opening"],
            {"record_id": "d01", "booking__next_opening": "0"},
        ),
        ("parcel", ["shipment"], {"record_id": "p01", "shipment": "o01"}),
    ],
)
def test_engine_written_columns_publish_under_property_names(
    spanning: Path, kind: str, properties: list[str], first_after: dict[str, object]
) -> None:
    """Claim 29: lifecycle, capacity, booking and parent-link columns publish
    under their property names, after the identity, in every after-image."""
    events = collect_events(spanning, _config(kind, properties), discard_notice_sink)
    assert {tuple(event.after or ()) for event in events} == {
        ("record_id", *properties)
    }
    assert events[0].after == first_after


def test_slice_only_entered_column_is_refused(spanning: Path) -> None:
    """Claim 29: `properties: [entered__loyalty]` is refused
    (StreamPropertySliceOnly, raised as ExportError naming slice_only)."""
    with pytest.raises(ExportError, match="'entered__loyalty' is temporal_class"):
        collect_events(
            spanning, _config("customer", ["entered__loyalty"]), discard_notice_sink
        )


def test_init_omits_entered_column_with_one_notice(spanning: Path) -> None:
    """Claim 29 (Decision 8): `init` proposes customer's lifecycle state and
    run but omits `entered__loyalty`, with one 'slice-only-column-omitted'
    notice naming it."""
    sink = RecordingNoticeSink()
    with open_emit(spanning) as emit:
        proposal = yaml.safe_load(generate_stream_init_config(emit, sink))
    (customer,) = [s for s in proposal["streams"] if s["kind"] == "customer"]
    assert customer["properties"] == ["state__loyalty", "run__loyalty", "segment"]
    entered = [
        notice
        for notice in sink.notices
        if notice.code == "slice-only-column-omitted"
        and "entered__loyalty" in notice.message
    ]
    assert len(entered) == 1
