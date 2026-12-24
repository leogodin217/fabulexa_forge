"""Streaming's rendering of unresolved references (design doc
`docs/architecture/key-election.md` § Rendering a reference;
the S5 design's Claims 5 and 6's streaming parts; spec decision 11).

Streaming renders every reference through its identity index, in the
translated order: each record's least key at the tape's end, then each
orphan key a corrupt run recorded, then the raw id (step 4). A key is a JSON
value of its surface's type (an integer key a number), or text where the
reference may name kinds whose surfaces differ in type; the raw id is a string
whatever the field's type.

The main bundle is the presentation variant (`customer` BIGINT 1001/1002,
`courier` VARCHAR CR-01/CR-02) after one corrupt run, seed 1: customer k02
and courier r02 deleted, `order.customer` and `order.courier` dangled, and
the customer waiter of queue q02 (k02, joined at 60) dangled. The seed lands
both order dangles on o01 (`__dangling__0`, index -1), leaving o02 naming the
deleted k02 and o03 the deleted r02.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import duckdb
import pytest
import yaml
from _support.corrupt_runs import (
    dangle_order_reference,
    delete_record,
    duplicate_record,
    presentation_dir,
    run_corrupt,
)
from _support.notices import discard_notice_sink, sent_as_text_counts

from fabulexa_forge.config.models import StreamConfig
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.jsonl import render_jsonl_object
from fabulexa_forge.notices import STREAM_VALUE_SENT_AS_TEXT
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import Notice

#: The seed whose order dangles land on o01 (see the module docstring).
_SEED = 1

_WAITER_DANGLE = {
    "kind": "dangle_reference",
    "target": {
        "table": "membership__engine__queue__waiters",
        "where": {"member__subject__kind": "customer"},
        "columns": ["member__subject__id"],
    },
    "amount": {"count": 1},
}
"""Dangles q02's customer waiter (k02, joined at 60)."""

_ORDERS = """
content: state-changes
streams:
  - name: orders
    kind: order
    properties: [customer, courier]
"""

_WAITERS = """
content: membership-events
streams:
  - name: waiters
    membership: {kind: engine__queue, property: waiters}
    fields: [subject]
"""

_SURFACES = ("record_index", "presentation_id")


def _config(text: str, surface: str) -> StreamConfig:
    """`text`'s streams with customer and courier electing `surface`."""
    config = yaml.safe_load(text)
    config["keys"] = {"customer": surface, "courier": surface}
    return StreamConfig.model_validate(config)


def _after(event: StreamEvent) -> dict[str, object]:
    """The event's after-image, as its JSONL object carries it."""
    return cast("dict[str, object]", render_jsonl_object(event, "entity")["after"])


def _created(
    emit_dir: Path, config: StreamConfig, notices: list[Notice]
) -> dict[str, dict[str, object]]:
    """Each order's `c` event after-image, as its JSONL object carries it."""
    with open_emit(emit_dir) as emit:
        return {
            event.record_id: _after(event)
            for event in iter_stream_events(emit, config, None, notices.append)
            if event.op == "c"
        }


def _order_customers(emit_dir: Path, surface: str) -> dict[str, object]:
    """Each order's streamed `customer` under `surface`."""
    created = _created(emit_dir, _config(_ORDERS, surface), [])
    return {record_id: after["customer"] for record_id, after in created.items()}


def _reorder_k01(emit_dir: Path) -> None:
    """Move k01's original row (1001) to the end of the records table."""
    with duckdb.connect(str(emit_dir / "run.duckdb")) as con:
        con.execute(
            "CREATE TEMP TABLE _k01 AS SELECT * FROM records__customer"
            " WHERE record_id = 'k01' AND presentation_id = 1001"
        )
        con.execute(
            "DELETE FROM records__customer"
            " WHERE record_id = 'k01' AND presentation_id = 1001"
        )
        con.execute("INSERT INTO records__customer SELECT * FROM _k01")


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The main bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            delete_record("records__customer", "k02"),
            delete_record("records__courier", "r02"),
            dangle_order_reference("prop__customer"),
            dangle_order_reference("prop__courier"),
            _WAITER_DANGLE,
        ],
        work / "out",
        _SEED,
    )


@pytest.mark.parametrize(
    ("surface", "customer", "courier"),
    [("record_index", 1, 1), ("presentation_id", 1002, "CR-02")],
)
def test_deleted_target_streams_its_old_keys(
    marked: Path, surface: str, customer: int, courier: int | str
) -> None:
    """Claim 5, streaming: o02's reference to the deleted k02 streams k02's
    recorded key, o03's to the deleted r02 r02's (step 3)."""
    created = _created(marked, _config(_ORDERS, surface), [])

    assert created["o02"]["customer"] == customer
    assert created["o03"]["courier"] == courier


@pytest.mark.parametrize(
    ("surface", "courier"),
    [("record_index", -1), ("presentation_id", "__dangling__0")],
)
def test_dangle_streams_its_recorded_mint(
    marked: Path, surface: str, courier: int | str
) -> None:
    """Claim 6, streaming: o01's dangles stream the run's mints — -1 in
    `customer` (BIGINT), and in `courier` -1 or the VARCHAR mint
    `__dangling__0`."""
    created = _created(marked, _config(_ORDERS, surface), [])

    assert created["o01"]["customer"] == -1
    assert created["o01"]["courier"] == courier


@pytest.mark.parametrize("surface", _SURFACES)
def test_member_field_dangle_streams_its_recorded_mint(
    marked: Path, surface: str
) -> None:
    """Claim 6, the membership stream: q02's dangled customer waiter streams
    the customer mint -1 under either election, as text: the field may name an
    order too, which elects its VARCHAR record_id, so the field is a string."""
    config = _config(_WAITERS, surface)
    with open_emit(marked) as emit:
        joins = [
            _after(event)
            for event in iter_stream_events(emit, config, None, discard_notice_sink)
            if event.op == "join"
        ]

    customers = [after for after in joins if after["subject_kind"] == "customer"]
    assert [after["subject_id"] for after in customers] == ["-1"]


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="o03 names customer k99, which is no record: the orphan is the subject",
)
@pytest.mark.parametrize("surface", _SURFACES)
def test_unrecorded_orphan_streams_its_raw_id(tmp_path: Path, surface: str) -> None:
    """Step 4: on an unmarked bundle with a hand-dangled reference (o03 ->
    k99) the id is no record and has no recorded key, so it streams raw, a
    string in a field typed as a number. Its one notice is
    `stream-value-sent-as-text`, never `reference-unrenderable` (a stream can
    carry the id)."""
    bundle = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(bundle / "run.duckdb")) as con:
        con.execute(
            "UPDATE records__order SET prop__customer = 'k99' WHERE record_id = 'o03'"
        )
    notices: list[Notice] = []

    created = _created(bundle, _config(_ORDERS, surface), notices)

    assert created["o03"]["customer"] == "k99"
    assert {notice.code for notice in notices} == {STREAM_VALUE_SENT_AS_TEXT}
    assert [site[:2] for site in sent_as_text_counts(notices)] == [
        ("orders", "customer")
    ]


@pytest.mark.parametrize(
    ("sentinel", "least"), [(999, 999), (5000, 1001)], ids=["below", "above"]
)
@pytest.mark.parametrize("reordered", [False, True], ids=["as_run", "k01_moved"])
def test_conflicting_duplicate_streams_the_least_key(
    tmp_path: Path, sentinel: int, least: int, reordered: bool
) -> None:
    """Translated least key (cut decision 3): a marked copy of k01 carrying
    `presentation_id` 999 (below k01's 1001) or 5000 (above it) makes every
    order naming k01 stream k01's least key, whichever of k01's rows comes
    first in the records table."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [duplicate_record("records__customer", "k01", "presentation_id", sentinel)],
        tmp_path / "out",
        _SEED,
    )
    if reordered:
        _reorder_k01(bundle)

    customers = _order_customers(bundle, "presentation_id")

    assert customers == {"o01": least, "o02": 1002, "o03": least}


def test_null_least_key_streams_null(tmp_path: Path) -> None:
    """A record present at the tape's end whose every `presentation_id` is
    NULL streams JSON null for a reference to it, as base's edge render
    answers (a translated step answers when its relation holds the id, even
    with a NULL key) — never the raw id, which would leak the record_id."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [
            {
                "kind": "null_cells",
                "target": {
                    "table": "records__customer",
                    "where": {"record_id": "k01"},
                    "columns": ["presentation_id"],
                },
                "amount": {"count": 1},
            }
        ],
        tmp_path / "out",
        _SEED,
    )

    customers = _order_customers(bundle, "presentation_id")

    assert customers == {"o01": None, "o02": 1002, "o03": None}
