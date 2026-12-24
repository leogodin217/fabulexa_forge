"""Producer-declared column types through the export modes, over the typed
world (`_support.typed_world`: tracked BIGINT, DOUBLE, DATE, UUID, BOOLEAN and
HUGEINT properties, constant DATE and UUID ones).

- A clean bundle streams, exports a source window, drips and exports a type-2
  table at exit 0 with the world's own values: no `r` event and no closing
  version.
- A `where` on the DATE and on the UUID column selects the known gadgets in
  source, dimensional and streaming; an element the type cannot hold is
  refused at its config path before any row is read.
- A history grain's `where: {value: ...}` compares the value as the property's
  declared type, and the population of a dimension over it is the same.
- Two spellings of one value are one value to the events sources' overlap
  gate and to a `value_map` key.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

import duckdb
import pytest
from _support.dimensional_export import export_dimensional_tables, records_dim
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink
from _support.source_export import export_source_tables
from _support.typed_places import (
    run_export,
    text_rows,
)
from _support.typed_world import (
    CHANGED_AT,
    GADGET_IDS,
    GADGET_OWNER_CHANGED,
    GADGET_OWNER_CREATED,
    OWNER_IDS,
    PRESENTATION_IDS,
    SOLD_GADGETS,
    TRACKED_PROPERTIES,
    typed_uuid,
    write_typed_emit,
)

from fabulexa_forge.cli import main
from fabulexa_forge.config.models import StreamConfig, TableDecl
from fabulexa_forge.errors import (
    ExporterError,
    PredicateValueUncastable,
    SourceEventSourceOverlap,
)
from fabulexa_forge.exporters.dimensional.populations import (
    fk_destination_population_sql,
)
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RunDatabaseError

from .streaming._helpers import collect_events

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

_CREATED_TS = "2024-01-01 00:00:00"
"""The instant of every creation."""

_CHANGED_TS = "2024-01-11 00:00:00"
"""The instant of every change (day 10)."""

_TRACKED = tuple(TRACKED_PROPERTIES)


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformant typed world, its owners keyed by UUID."""
    return write_typed_emit(
        tmp_path_factory.mktemp("typed"),
        presentation_id_type="UUID",
        history_texts={},
    )


def created_values(index: int) -> tuple[str, ...]:
    """Gadget `index`'s tracked values from creation, as text."""
    return tuple(tracked.created[index] for tracked in TRACKED_PROPERTIES.values())


def changed_values(index: int) -> tuple[str, ...]:
    """Gadget `index`'s tracked values from the change, as text."""
    return tuple(tracked.changed[index] for tracked in TRACKED_PROPERTIES.values())


_FROM_TEXT: dict[str, Callable[[str], object]] = {
    "qty": int,
    "price": float,
    "ok": json.loads,
}
"""Property -> the number or boolean a stream carries for its text; a stream
carries every other property, the HUGEINT too, as text."""


def streamed(texts: tuple[str, ...]) -> tuple[object, ...]:
    """A gadget's tracked values as a stream carries them."""
    return tuple(
        _FROM_TEXT.get(name, str)(text)
        for name, text in zip(_TRACKED, texts, strict=True)
    )


# ---------------------------------------------------------------------------
# A clean bundle keeps its values in every mode
# ---------------------------------------------------------------------------

_STREAM_CONFIG = f"""
content: state-changes
streams:
  - {{name: gadgets, kind: gadget, properties: [{", ".join(_TRACKED)}, owner]}}
"""

_SOURCE_CONFIG = """
title: Test export
mode: source
keys: {owner: presentation_id}
incremental: {period: week}
source:
  tables:
    - {name: gadgets, kind: gadget}
  events:
    name: log
    sources:
      - {kind: gadget}
"""

_OWNER_LOG_CONFIG = """
title: Test export
mode: source
keys: {owner: presentation_id}
source:
  events:
    name: log
    sources:
      - {kind: owner}
"""

_TYPE2_CONFIG = """
title: Test export
mode: dimensional
incremental: {period: week}
dimensional:
  tables:
    - name: dim_gadget
      role: dim
      scd: type2
      source: {grain: records, kind: gadget}
      key: [id, valid_from]
      columns:
        - {name: id, from: record_id}
        - {name: valid_from, derived: {scd_window: valid_from}}
        - {name: valid_to, derived: {scd_window: valid_to}}
""" + "".join(f"        - {{name: {name}, from: prop__{name}}}\n" for name in _TRACKED)


def state_rows(*, changed: bool) -> list[tuple[str | None, ...]]:
    """The source `gadgets` rows (id, sale state, owner key, tracked values)
    before or after the change."""
    owner = GADGET_OWNER_CHANGED if changed else GADGET_OWNER_CREATED
    owner_key = PRESENTATION_IDS["UUID"][OWNER_IDS.index(owner)]
    return [
        (
            gadget,
            "sold" if changed and gadget in SOLD_GADGETS else "listed",
            owner_key,
            *(changed_values(index) if changed else created_values(index)),
        )
        for index, gadget in enumerate(GADGET_IDS)
    ]


def log_entry(index: int, *, changed: bool) -> tuple[object, ...]:
    """Gadget `index`'s log entry (id, event, each tracked property's old and
    new text) at its change or at its creation."""
    after = changed_values(index) if changed else created_values(index)
    before = created_values(index) if changed else (None,) * len(after)
    pairs = [list(pair) for pair in zip(before, after, strict=True)]
    return (GADGET_IDS[index], "update" if changed else "create", *pairs)


_STATE_COLUMNS = ("id", "state__sale", "owner", *_TRACKED)

_VERSION_COLUMNS = ("id", "valid_from", "valid_to", *_TRACKED)


def test_stream_carries_every_typed_value_and_no_reconciliation_event(
    bundle: Path, tmp_path: Path
) -> None:
    """Each gadget gets its creation and its change, the tracked values in
    their JSON types in both, and no `r` event follows."""
    config_path = tmp_path / "stream.yaml"
    config_path.write_text(_STREAM_CONFIG, encoding="utf-8")
    out = tmp_path / "stream"
    out.mkdir()
    sink = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]

    assert main(["stream", str(bundle), str(config_path), *sink]) == 0

    events = [
        json.loads(line)
        for path in out.rglob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    images = [
        (
            event["op"],
            event["after"]["record_id"],
            event["after"]["owner"],
            *(event["after"][name] for name in _TRACKED),
        )
        for event in events
    ]
    assert images == [
        ("c", gadget, GADGET_OWNER_CREATED, *streamed(created_values(index)))
        for index, gadget in enumerate(GADGET_IDS)
    ] + [
        ("u", gadget, GADGET_OWNER_CHANGED, *streamed(changed_values(index)))
        for index, gadget in enumerate(GADGET_IDS)
    ]


@pytest.mark.parametrize(
    ("start", "end", "changed"),
    [
        pytest.param("2024-01-01", "2024-01-08", False, id="before-the-change"),
        pytest.param("2024-01-08", "2024-01-22", True, id="past-the-tape-end"),
    ],
)
def test_source_window_holds_the_values_at_its_end(
    bundle: Path, tmp_path: Path, start: str, end: str, changed: bool
) -> None:
    """A source window's state table holds each gadget's values at the
    window's end, and its log the changes made inside the window."""
    out = tmp_path / "window.duckdb"

    assert run_export(bundle, _SOURCE_CONFIG, out, "--from", start, "--to", end) == 0

    assert text_rows(out, "gadgets", _STATE_COLUMNS) == state_rows(changed=changed)
    logged = [
        (item, event, *(json.loads(str(changes))[name] for name in _TRACKED))
        for item, event, changes in text_rows(
            out, "log", ("item_id", "event", "changes")
        )
    ]
    assert logged == [
        log_entry(index, changed=changed) for index in range(len(GADGET_IDS))
    ]


def test_event_log_item_id_holds_a_uuid_key(bundle: Path, tmp_path: Path) -> None:
    """An event log over a kind keyed by its UUID `presentation_id` carries
    each key as `item_id`."""
    out = tmp_path / "log.duckdb"

    assert run_export(bundle, _OWNER_LOG_CONFIG, out) == 0

    assert text_rows(out, "log", ("item_id", "event")) == [
        (key, "create") for key in PRESENTATION_IDS["UUID"]
    ]


def version_rows(*, changed: bool) -> list[tuple[str | None, ...]]:
    """The type-2 table's rows (id, window, tracked values) before the change
    reached it or after."""
    rows: list[tuple[str | None, ...]] = []
    for index, gadget in enumerate(GADGET_IDS):
        closed = _CHANGED_TS if changed else None
        rows.append((gadget, _CREATED_TS, closed, *created_values(index)))
        if changed:
            rows.append((gadget, _CHANGED_TS, None, *changed_values(index)))
    return rows


def test_type2_table_has_two_versions_and_no_closing_one(
    bundle: Path, tmp_path: Path
) -> None:
    """Each gadget has its created and its changed version, the second open:
    nothing reconciles at the tape's end."""
    out = tmp_path / "type2.duckdb"

    assert run_export(bundle, _TYPE2_CONFIG, out) == 0

    assert text_rows(out, "dim_gadget", _VERSION_COLUMNS) == version_rows(changed=True)


@pytest.mark.parametrize(
    ("config", "table", "columns", "weeks"),
    [
        pytest.param(
            _SOURCE_CONFIG,
            "gadgets",
            _STATE_COLUMNS,
            [state_rows(changed=week > 0) for week in range(3)],
            id="source",
        ),
        pytest.param(
            _TYPE2_CONFIG,
            "dim_gadget",
            _VERSION_COLUMNS,
            [version_rows(changed=week > 0) for week in range(3)],
            id="type2",
        ),
    ],
)
def test_drip_holds_each_weeks_values_and_drains_to_the_one_shot(
    bundle: Path,
    tmp_path: Path,
    config: str,
    table: str,
    columns: tuple[str, ...],
    weeks: list[list[tuple[str | None, ...]]],
) -> None:
    """Each `--next` exits 0 with the values of its week (the change falls in
    the second of three), and the drained warehouse equals the one-shot."""
    drip = tmp_path / "drip.duckdb"
    for wanted in weeks:
        assert run_export(bundle, config, drip, "--next") == 0
        assert text_rows(drip, table, columns) == wanted

    one_shot = tmp_path / "one_shot.duckdb"
    assert run_export(bundle, config, one_shot) == 0
    assert canonical_tables(drip) == canonical_tables(one_shot)


# ---------------------------------------------------------------------------
# `where` on a DATE and on a UUID column, in every mode
# ---------------------------------------------------------------------------


def select_source(bundle: Path, where: Mapping[str, object]) -> list[str]:
    """The ids a source state table `gadgets` holds under `where`, sorted."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [{"name": "gadgets", "kind": "gadget", "where": dict(where)}]
        },
    }
    with tempfile.TemporaryDirectory() as work:
        tables = export_source_tables(bundle, config, Path(work) / "where.duckdb")
    return sorted(str(row["id"]) for row in tables.rows["gadgets"])


def select_dimensional(bundle: Path, where: Mapping[str, object]) -> list[str]:
    """The keys a records dimension `gadgets` holds under `where`, sorted."""
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [records_dim("gadgets", "gadget", "record_id", where)]
        },
    }
    tables = export_dimensional_tables(bundle, config)
    return sorted(str(row["key"]) for row in tables.rows["gadgets"])


def select_streaming(bundle: Path, where: Mapping[str, object]) -> list[str]:
    """The gadgets a state-change stream `gadgets` creates under `where`,
    sorted."""
    config = StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [
                {
                    "name": "gadgets",
                    "kind": "gadget",
                    "properties": ["due"],
                    "where": dict(where),
                }
            ],
        }
    )
    events = collect_events(bundle, config, discard_notice_sink)
    return sorted(event.record_id for event in events if event.op == "c")


_MODES = [
    pytest.param(select_source, "source.tables[gadgets].where", id="source"),
    pytest.param(
        select_dimensional,
        "dimensional.tables[gadgets].source.where",
        id="dimensional",
    ),
    pytest.param(select_streaming, "streams[gadgets].where", id="streaming"),
]
"""Each mode's selection and the config path of its `where`."""

_SELECTIONS = [
    pytest.param("prop__made", "2024-01-05", ["g0", "g1"], id="date-scalar"),
    pytest.param("prop__made", "2024-1-5", ["g0", "g1"], id="date-other-spelling"),
    pytest.param(
        "prop__made",
        ["2024-01-05", "2024-03-01"],
        ["g0", "g1", "g2"],
        id="date-list",
    ),
    pytest.param("prop__made", [None], ["g3"], id="date-null"),
    pytest.param(
        "prop__made", {"not_in": "2024-01-05"}, ["g2", "g3"], id="date-not_in"
    ),
    pytest.param("prop__batch", typed_uuid(1), ["g0", "g2"], id="uuid-scalar"),
    pytest.param(
        "prop__batch", typed_uuid(2).upper(), ["g1"], id="uuid-other-spelling"
    ),
    pytest.param(
        "prop__batch",
        [typed_uuid(1), typed_uuid(2)],
        ["g0", "g1", "g2"],
        id="uuid-list",
    ),
    pytest.param("prop__batch", [None], ["g3"], id="uuid-null"),
    pytest.param(
        "prop__batch", {"not_in": [typed_uuid(1)]}, ["g1", "g3"], id="uuid-not_in"
    ),
]
"""Each `where` entry and the gadgets it selects."""


@pytest.mark.parametrize(
    "select", [select_source, select_dimensional, select_streaming]
)
@pytest.mark.parametrize(("column", "value", "selected"), _SELECTIONS)
def test_where_on_a_typed_column_selects_the_known_gadgets(
    bundle: Path,
    select: Callable[[Path, Mapping[str, object]], list[str]],
    column: str,
    value: object,
    selected: list[str],
) -> None:
    """A scalar, a list, `[null]` and a `not_in` (which keeps the NULL row)
    select the same gadgets in every mode."""
    assert select(bundle, {column: value}) == selected


# ---------------------------------------------------------------------------
# `where: {value: ...}` on a history grain
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spelled_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The typed world whose `history` writes g1's first `qty`, a 5, as `05`,
    and gives g0 a `due` that is no date at the change."""
    return write_typed_emit(
        tmp_path_factory.mktemp("spelled"),
        presentation_id_type=None,
        history_texts={
            ("g1", "qty", 0): "05",
            ("g0", "due", CHANGED_AT): "soon",
        },
    )


def history_source(grain: str, prop: str, value: object) -> dict[str, object]:
    """A history grain over one gadget property under `where: {value: ...}`."""
    return {
        "grain": grain,
        "kind": "gadget",
        "property": prop,
        "where": {"value": value},
    }


_DUE = TRACKED_PROPERTIES["due"]
_TAG = TRACKED_PROPERTIES["tag"]

_HISTORY_SELECTIONS = [
    pytest.param("due", "2024-1-5", [("g0", date(2024, 1, 5))], id="date-spelling"),
    pytest.param(
        "tag",
        _TAG.created[1].upper(),
        [("g1", UUID(_TAG.created[1]))],
        id="uuid-upper-case",
    ),
    pytest.param("qty", "05", [("g0", 5), ("g1", 5)], id="bigint-zero-padded"),
    pytest.param(
        "due",
        ["2024-1-6", "2024-2-7"],
        [("g1", date(2024, 1, 6)), ("g2", date(2024, 2, 7))],
        id="list",
    ),
    pytest.param("due", [None], [("g0", None)], id="null-is-the-unreadable-value"),
    pytest.param(
        "due",
        {"not_in": [f"2024-1-{day}" for day in range(5, 9)]},
        [
            ("g0", None),
            *zip(
                GADGET_IDS[1:],
                map(date.fromisoformat, _DUE.changed[1:]),
                strict=True,
            ),
        ],
        id="not_in-keeps-the-unreadable-value",
    ),
    pytest.param("state__sale", "sold", [("g0", "sold"), ("g1", "sold")], id="varchar"),
]
"""Each property, its `where` value, and the (gadget, value) rows it selects,
each value as the property's declared type reads it."""


@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
@pytest.mark.parametrize(("prop", "value", "selected"), _HISTORY_SELECTIONS)
def test_history_grain_where_compares_the_typed_value(
    spelled_bundle: Path,
    grain: str,
    prop: str,
    value: object,
    selected: list[tuple[str, object]],
) -> None:
    """`value` reads as the property's declared type, however either side
    spells it, a text that is no such value as NULL: the condition compares
    that typed value and the column carries it."""
    fact = {
        "name": "fact",
        "role": "fact",
        "source": history_source(grain, prop, value),
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "value", "from": "value"},
        ],
    }
    tables = export_dimensional_tables(
        spelled_bundle,
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [fact]},
        },
    )

    rows = sorted(
        ((str(row["id"]), row["value"]) for row in tables.rows["fact"]),
        key=lambda row: row[0],
    )
    assert rows == selected


def test_population_of_a_history_dim_is_its_typed_selection(
    spelled_bundle: Path,
) -> None:
    """A foreign key into a history-grain dimension closes over the records
    the dimension's own `where` selects."""
    dim = TableDecl.model_validate(
        {
            "name": "dim",
            "role": "dim",
            "source": history_source("history_point", "qty", "5"),
            "key": ["id"],
            "columns": [{"name": "id", "from": "record_id"}],
        }
    )
    with open_emit(spelled_bundle) as emit:
        population = fk_destination_population_sql(emit.sidecar, "trunk", dim)
        assert population is not None
        assert sorted(emit.query(population, ())) == [("g0",), ("g1",)]


@pytest.fixture(scope="module")
def tableless_bundle(bundle: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The typed world's sidecar over a database with no table: any read of a
    row fails."""
    dest = tmp_path_factory.mktemp("tableless")
    shutil.copy(bundle / "base.json", dest / "base.json")
    duckdb.connect(str(dest / "run.duckdb")).close()
    return dest


@pytest.mark.parametrize(("select", "where_path"), _MODES)
@pytest.mark.parametrize(
    ("column", "element", "sql_type"),
    [
        pytest.param("prop__made", "2024-13-01", "DATE", id="date"),
        pytest.param("prop__batch", "abcdef00-0000", "UUID", id="uuid"),
    ],
)
def test_uncastable_element_refused_at_its_path_before_any_row_is_read(
    tableless_bundle: Path,
    select: Callable[[Path, Mapping[str, object]], list[str]],
    where_path: str,
    column: str,
    element: str,
    sql_type: str,
) -> None:
    """An element the column's type cannot hold is `PredicateValueUncastable`
    naming the config path, on a bundle whose rows cannot be read; a value the
    type holds loads there and fails at the read."""
    with pytest.raises((ExporterError, RunDatabaseError), match="does not exist"):
        select(tableless_bundle, {column: [None]})

    with pytest.raises((ExporterError, RunDatabaseError)) as excinfo:
        select(tableless_bundle, {column: [None, element]})

    assert str(excinfo.value) == (
        f"{where_path}.{column}: '{element}' does not cast to {sql_type}"
    )
    assert type(excinfo.value) is PredicateValueUncastable


# ---------------------------------------------------------------------------
# Two spellings of one value are one value
# ---------------------------------------------------------------------------


def log_sources_overlap(
    bundle: Path, column: str, a: object, b: object, out: Path
) -> bool:
    """Whether the overlap gate refuses an event log over two gadget sources
    whose `where` on `column` is `a` and `b`."""
    sources = [{"kind": "gadget", "where": {column: value}} for value in (a, b)]
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {"events": {"name": "log", "sources": sources}},
    }
    try:
        export_source_tables(bundle, config, out)
    except SourceEventSourceOverlap:
        return True
    return False


@pytest.mark.parametrize(
    ("column", "a", "b", "overlap"),
    [
        pytest.param("prop__made", "2024-1-5", "2024-01-05", True, id="one-date"),
        pytest.param(
            "prop__made", "2024-1-5", {"not_in": "2024-01-05"}, False, id="its-not_in"
        ),
        pytest.param("prop__made", "2024-1-5", "2024-03-01", False, id="two-dates"),
        pytest.param(
            "prop__batch", typed_uuid(1).upper(), typed_uuid(1), True, id="one-uuid"
        ),
        pytest.param(
            "prop__batch", typed_uuid(1).upper(), typed_uuid(2), False, id="two-uuids"
        ),
    ],
)
def test_events_gate_compares_the_values_not_their_spelling(
    bundle: Path, tmp_path: Path, column: str, a: object, b: object, overlap: bool
) -> None:
    """Two sources overlap exactly when they select one value, however each
    spells it."""
    assert log_sources_overlap(bundle, column, a, b, tmp_path / "log.duckdb") is overlap


def test_value_map_keys_match_a_date_and_a_uuid_column(bundle: Path) -> None:
    """A `value_map` key is read as the source column's type, so any spelling
    matches; a value no key names maps to NULL."""
    table = records_dim("gadgets", "gadget", "record_id")
    maps = {
        "prop__made": {"2024-1-5": "early", "2024-03-01": "late"},
        "prop__batch": {typed_uuid(1).upper(): "first"},
    }
    table["columns"] = [
        {"name": "key", "from": "record_id"},
        *(
            {"name": source, "derived": {"value_map": {"from": source, "map": labels}}}
            for source, labels in maps.items()
        ),
    ]
    tables = export_dimensional_tables(
        bundle,
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [table]},
        },
    )

    assert tables.column("gadgets", "key", "prop__made") == {
        "g0": "early",
        "g1": "early",
        "g2": "late",
        "g3": None,
    }
    assert tables.column("gadgets", "key", "prop__batch") == {
        "g0": "first",
        "g1": None,
        "g2": "first",
        "g3": None,
    }


def test_value_map_key_matches_a_type2_versions_date(bundle: Path) -> None:
    """Over a tracked DATE each version's value maps, its key in another
    spelling."""
    table = records_dim("gadgets", "gadget", "record_id")
    table["scd"] = "type2"
    table["key"] = ["key", "valid_from"]
    table["columns"] = [
        {"name": "key", "from": "record_id"},
        {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
        {
            "name": "label",
            "derived": {
                "value_map": {
                    "from": "prop__due",
                    "map": {"2024-1-5": "created", "2024-2-6": "changed"},
                }
            },
        },
    ]
    tables = export_dimensional_tables(
        bundle,
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [table]},
        },
    )

    labels = sorted(
        (str(row["key"]), str(row["label"]))
        for row in tables.rows["gadgets"]
        if row["label"] is not None
    )
    assert len(tables.rows["gadgets"]) == 2 * len(GADGET_IDS)
    assert labels == [("g0", "created"), ("g1", "changed")]
