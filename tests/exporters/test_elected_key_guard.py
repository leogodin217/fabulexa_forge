"""The elected-key guard as a notice, per mode (design doc
`docs/architecture/key-election.md` § The elected-key uniqueness
guard; the S5 design's Claim 11's base, dimensional and streaming parts).

The marked bundle is the presentation variant (`customer` BIGINT 1001/1002)
after one corrupt run that mutates k01's `presentation_id` (scale x10, so
10010) and nulls k02's; the unmarked copy carries the same two cells
hand-edited. Under a `presentation_id` election on customer, each mode
exports the marked bundle with one `elected-key-duplicate` notice and every
row keeping its own key, and refuses the unmarked copy with today's message.
The duplicated bundle is a marked copy of k01 whose `presentation_id` is 999,
so k01's own keys (1001, 999) differ from its least key (999).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import duckdb
import pytest
import yaml
from _support.corrupt_runs import duplicate_record, presentation_dir, run_corrupt

from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.errors import ElectedKeyDuplicate
from fabulexa_forge.exporters.base.engine import build_base_query_specs
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.election import (
    ELECTED_KEY_DUPLICATE_CODE,
    resolve_election,
)
from fabulexa_forge.exporters.streaming.engine import (
    build_stream_identity,
    iter_resolved_stream_events,
    iter_stream_events,
    resolve_streams,
)
from fabulexa_forge.exporters.streaming.jsonl import render_jsonl_object
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import Notice

_MUTATE_K01 = {
    "kind": "mutate_cells",
    "target": {
        "table": "records__customer",
        "where": {"record_id": "k01"},
        "columns": ["presentation_id"],
    },
    "amount": {"count": 1},
    "mutation": {"kind": "scale", "factor": 10},
}
"""k01's `presentation_id` 1001 scaled to 10010."""

_NULL_K02 = {
    "kind": "null_cells",
    "target": {
        "table": "records__customer",
        "where": {"record_id": "k02"},
        "columns": ["presentation_id"],
    },
    "amount": {"count": 1},
}
"""k02's `presentation_id` nulled."""

_BASE = {
    "title": "Test export",
    "mode": "base",
    "keys": {"customer": "presentation_id"},
}

_DIMENSIONAL = """
title: Test export
mode: dimensional
keys: {customer: presentation_id}
dimensional:
  tables:
    - name: dim_customer
      role: dim
      scd: type1
      source: {grain: records, kind: customer}
      key: [customer_key]
      columns:
        - {name: customer_key, from: presentation_id}
        - {name: customer_id, from: record_id}
    - name: fact_order
      role: fact
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - name: customer_key
          fk: {to: dim_customer, via: reference, path: [prop__customer]}
"""

_STREAMS = """
content: state-changes
keys: {customer: presentation_id}
streams:
  - name: customers
    kind: customer
    properties: [segment]
  - name: orders
    kind: order
    properties: [customer]
"""

_COUNTS = (
    "rows=2, distinct record_id=2, distinct presentation_id=1, NULL presentation_id=1"
)
"""The marked (and unmarked) relation's four counts."""

#: Each mode's guarded relation label.
_LABELS = {
    "base": "customer.id",
    "dimensional": "fact_order.customer_key",
    "streaming": "kind 'customer'",
}

#: A seek position after every customer's creation (k02 at 15).
_SEEK_AT = 30


def _notice_text(label: str) -> str:
    """Source's `elected-key-duplicate` text for the marked relation."""
    return (
        "elected key 'presentation_id' of kind 'customer' is not one-to-one with"
        f" record_id ({_COUNTS}); rendered by {label}; the export proceeds with"
        " the emit's rows as they are"
    )


def _duplicates(notices: list[Notice]) -> list[str]:
    """The `elected-key-duplicate` notices' messages, in delivery order."""
    return [n.message for n in notices if n.code == ELECTED_KEY_DUPLICATE_CODE]


def _stream_config() -> StreamConfig:
    """The customers + orders streams under customer's `presentation_id`."""
    return StreamConfig.model_validate(yaml.safe_load(_STREAMS))


def _base_rows(emit_dir: Path, notices: list[Notice]) -> list[tuple[object, ...]]:
    """Base's customer table: (record id via `customer_key`, `id`) per row."""
    with open_emit(emit_dir) as emit:
        specs = build_base_query_specs(
            emit, ExportConfig.model_validate(_BASE), None, None, notices.append
        )
        sql = next(s.sql for s in specs if s.table_name == "customer")
        return emit.query(f'SELECT "customer_key", "id" FROM ({sql}) AS "_c"', ())


def _dimensional_rows(
    emit_dir: Path, table: str, columns: str, notices: list[Notice]
) -> list[tuple[object, ...]]:
    """One dimensional output table's `columns`, ordered by them."""
    config = ExportConfig.model_validate(yaml.safe_load(_DIMENSIONAL))
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        specs = build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            notices.append,
            None,
            election=resolve_election(emit.sidecar, config.keys),
            tables=None,
        )
        sql = next(s.sql for s in specs if s.table_name == table)
        return emit.query(
            f'SELECT {columns} FROM ({sql}) AS "_d" ORDER BY {columns}', ()
        )


def _dim_customers(emit_dir: Path, notices: list[Notice]) -> list[tuple[object, ...]]:
    """The customer dimension: (record id, its own key) per row."""
    return _dimensional_rows(
        emit_dir, "dim_customer", '"customer_id", "customer_key"', notices
    )


def _message_key(event: StreamEvent) -> object:
    """The event's message key `presentation_id`, as its JSONL object carries it."""
    key = cast("dict[str, object]", render_jsonl_object(event, "entity")["key"])
    return key["presentation_id"]


def _customer_message_keys(
    emit_dir: Path, notices: list[Notice]
) -> list[tuple[str, object]]:
    """The customers stream's (record id, message key) per event."""
    with open_emit(emit_dir) as emit:
        return [
            (event.record_id, _message_key(event))
            for event in iter_stream_events(
                emit, _stream_config(), None, notices.append
            )
            if event.topic == "customers"
        ]


#: Each mode's export of a bundle, delivering its notices to the list.
_EXPORTS: dict[str, Callable[[Path, list[Notice]], object]] = {
    "base": _base_rows,
    "dimensional": _dim_customers,
    "streaming": _customer_message_keys,
}


@pytest.fixture(scope="module")
def marked(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The marked bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("marked")
    return run_corrupt(
        presentation_dir(work / "source"), [_MUTATE_K01, _NULL_K02], work / "out", 0
    )


@pytest.fixture
def unmarked(tmp_path: Path) -> Path:
    """The unmarked copy: the marked bundle's two cells, hand-edited. Built per
    test, so each mode's test judges the copy it reads."""
    emit_dir = presentation_dir(tmp_path / "bundle")
    with duckdb.connect(str(emit_dir / "run.duckdb")) as con:
        con.execute(
            "UPDATE records__customer SET presentation_id = 10010"
            " WHERE record_id = 'k01'"
        )
        con.execute(
            "UPDATE records__customer SET presentation_id = NULL"
            " WHERE record_id = 'k02'"
        )
    return emit_dir


@pytest.fixture(scope="module")
def duplicated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The duplicated bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("duplicated")
    return run_corrupt(
        presentation_dir(work / "source"),
        [duplicate_record("records__customer", "k01", "presentation_id", 999)],
        work / "out",
        0,
    )


@pytest.mark.parametrize("mode", list(_EXPORTS))
def test_marked_bundle_exports_with_one_notice(marked: Path, mode: str) -> None:
    """Claim 11: on a marked bundle the guard is one `elected-key-duplicate`
    notice in source's text, naming the guarded relation, and the export
    proceeds (doc § Notices)."""
    notices: list[Notice] = []

    _EXPORTS[mode](marked, notices)

    assert _duplicates(notices) == [_notice_text(_LABELS[mode])]


@pytest.mark.nonconformant_emit(
    checks={"C25"},
    reason="k02's hand-NULLed presentation_id is the guard's subject",
)
@pytest.mark.parametrize("mode", list(_EXPORTS))
def test_unmarked_copy_refuses_with_todays_message(unmarked: Path, mode: str) -> None:
    """Claim 11: the unmarked copy of the same cells still refuses with
    `ElectedKeyDuplicate` and today's message (doc § Notices: only a marked
    bundle's broken key is a notice)."""
    expected = (
        f"{_LABELS[mode]}: elected presentation_id key is not a bijection on"
        f" record_id — {_COUNTS}"
    )
    with pytest.raises(ElectedKeyDuplicate) as raised:
        _EXPORTS[mode](unmarked, [])

    assert str(raised.value) == expected


def test_base_customer_table_renders_each_rows_own_key(
    marked: Path, duplicated: Path
) -> None:
    """Own keys (spec decision 9): base's customer table renders each row's
    own `presentation_id` — 10010 and NULL on the marked bundle, both of
    k01's copies' keys (1001, 999) on the duplicated one, never the least key
    or a join fanning a copy."""
    assert sorted(_base_rows(marked, []), key=str) == [(0, 10010), (1, None)]
    assert sorted(_base_rows(duplicated, [])) == [(0, 999), (0, 1001), (1, 1002)]


def test_dimension_renders_each_rows_own_key(marked: Path, duplicated: Path) -> None:
    """Own keys: the customer dimension renders each row's own key."""
    assert _dim_customers(marked, []) == [("k01", 10010), ("k02", None)]
    assert _dim_customers(duplicated, []) == [
        ("k01", 999),
        ("k01", 1001),
        ("k02", 1002),
    ]


def test_kind_stream_message_key_is_the_rows_own_key(
    marked: Path, duplicated: Path
) -> None:
    """Own keys (spec decision 12): a kind stream's message key is the event
    row's own identity cell, `null` for the nulled row and each copy's own
    key for a duplicated record."""
    assert set(_customer_message_keys(marked, [])) == {
        ("k01", 10010),
        ("k02", None),
    }
    assert set(_customer_message_keys(duplicated, [])) == {
        ("k01", 1001),
        ("k01", 999),
        ("k02", 1002),
    }


def test_fact_fk_carries_the_least_key_and_fans_no_row(duplicated: Path) -> None:
    """Dimensional least key (cut decision 3): a conflicting presentation
    duplicate of k01 fans no `fact_order` row, and each order naming k01
    carries k01's least key 999 (doc § Key election)."""
    rows = _dimensional_rows(duplicated, "fact_order", '"order_id", "customer_key"', [])

    assert rows == [("o01", 999), ("o02", 1002), ("o03", 999)]


def test_stream_notice_precedes_the_first_event(marked: Path) -> None:
    """Streaming pre-pass (spec decision 11): the sink holds the notice once
    `build_stream_identity` returns, before any event is pulled, and pulling
    every event adds none; `iter_stream_events` likewise before its first
    `next`."""
    config = _stream_config()
    notices: list[Notice] = []
    with open_emit(marked) as emit:
        resolution = resolve_streams(emit, config, None, notices.append)
        identity = build_stream_identity(emit, resolution, notices.append)
        assert _duplicates(notices) == [_notice_text(_LABELS["streaming"])]
        events = list(
            iter_resolved_stream_events(
                emit, config, None, resolution, identity, None, None
            )
        )
        assert events
        assert len(_duplicates(notices)) == 1

        streamed: list[Notice] = []
        iter_stream_events(emit, config, None, streamed.append)
        assert _duplicates(streamed) == [_notice_text(_LABELS["streaming"])]


def test_head_delivers_the_notice_once(marked: Path) -> None:
    """Streaming pre-pass: a stream-playback head builds its identity at the
    first pull and memoizes it, so a `seek`'s two phases deliver the notice
    once and a second ask none (spec § Phase 3 contracts)."""
    notices: list[Notice] = []
    with open_emit(marked) as emit:
        head = open_stream_playback(emit, _stream_config(), None, notices.append)
        assert _duplicates(notices) == []
        assert list(head.seek(_SEEK_AT))
        assert len(_duplicates(notices)) == 1
        assert list(head.events(None, None))
        assert len(_duplicates(notices)) == 1
