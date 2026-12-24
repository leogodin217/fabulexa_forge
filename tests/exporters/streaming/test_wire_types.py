"""Tests for the type every streamed value carries (`streaming/wire.py`).

A stream's after-image values, message keys and references are JSON numbers
and booleans where the column's declared type is one, in JSONL and Debezium
alike, and the Debezium value schema types each field to match. A value its
field's type cannot carry goes out as the text it is; the notice that counts an
id sent so is checked against the delivered events here, a `history` value's in
`tests/exporters/test_history_value_notice.py`.

`_write_world` is the wire world, a conformant emit on a trunk sliced at 100:

- `maker`, m0 and m1, `presentation_id` BIGINT 1001 / 1002;
- `item`, i0..i3, `presentation_id` VARCHAR IT-01..IT-04: tracked `count`
  BIGINT, `ratio` DOUBLE, `flag` BOOLEAN and `price` DECIMAL(10,2), all
  created at 0, `count` and `flag` changed at 10; constant `note` VARCHAR,
  `small` FLOAT, `wide` DECIMAL(38,0), `huge` HUGEINT, and `maker`, a
  reference (every item names m1);
- `engine__queue`, q0 and q1: any-kind `subject` over item and maker
  (q0 names i3, q1 names m1), and no waiters;
- `engine__pairing`, x0: the collection `pairs`, one interval of i2, `stake`
  BIGINT 7, `token` VARCHAR.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

import pytest
import yaml
from _support.corrupt_runs import dangle_order_reference, presentation_dir, run_corrupt
from _support.corrupted_marker import mark_bundle
from _support.edited_emit import execute_recounted
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.notices import (
    RecordingNoticeSink,
    discard_notice_sink,
    sent_as_text_counts,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    any_kind_reference_columns,
    key_space,
    partition_key,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import write_spanning
from _support.typed_places import stream_object
from _support.typed_world import write_typed_emit

from fabulexa_forge.config.models import (
    BoolParseElection,
    DecimalElection,
    DurationElection,
    InstantElection,
    JsonKeysElection,
    StreamConfig,
)
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.streaming.encoding import ExactNumber, encode_pinned
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.exporters.streaming.init import generate_stream_init_config
from fabulexa_forge.exporters.streaming.wire import (
    STRING_WIRE,
    WireType,
    encode_wire_value,
    wire_type_for_declared,
    wire_type_for_election,
    wire_type_for_surface,
    wire_type_for_targets,
    wire_value_text,
)
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.playback.stream_render import resolve_stream_render
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import SidecarStructureError

from ._golden_scenarios import SCENARIOS, build_golden_emit, scenario_config
from ._helpers import make_anchor

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from fabulexa_forge.config.models import KeySurface
    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import NoticeSink

Format = Literal["jsonl", "debezium"]
Json = dict[str, Any]

_WIDE = "12345678901234567890123456789012345678"
"""A 38-digit number, past every float and int64."""

_HUGE = str(10**30)

_ITEMS = ("i0", "i1", "i2", "i3")
_RATIOS = ("1.25", "1e+20", "5e-324", "-0.0")
"""Each item's `ratio`, as DuckDB prints it."""
_PRICES = ("12.50", "0.05", "100.00", "7.10")
_SMALLS = ("0.1", "1e+16", "123456790.0", "1e-05")
"""Each item's `small`, as DuckDB prints a FLOAT."""

_PAYLOAD = "[count, ratio, flag, price, note, small, wide, huge]"

_DEBEZIUM = """
debezium:
  source: {connector: postgres, name: src, db: d, schema: s, version: "1.0"}
"""


# ---------------------------------------------------------------------------
# The wire world
# ---------------------------------------------------------------------------


def _item_decl() -> TypeDecl:
    """The `item` type."""
    tracked = {
        "count": "BIGINT",
        "ratio": "DOUBLE",
        "flag": "BOOLEAN",
        "price": "DECIMAL(10,2)",
    }
    constant = {
        "note": "VARCHAR",
        "small": "FLOAT",
        "wide": "DECIMAL(38,0)",
        "huge": "HUGEINT",
    }
    return TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            *(
                prop_column(
                    f"prop__{name}",
                    sql_type,
                    history_tracked=True,
                    temporal_class="tracked",
                )
                for name, sql_type in tracked.items()
            ),
            *(
                prop_column(
                    f"prop__{name}",
                    sql_type,
                    history_tracked=False,
                    temporal_class="constant",
                )
                for name, sql_type in constant.items()
            ),
            *reference_columns(
                "maker", "maker", history_tracked=False, temporal_class="constant"
            ),
        ),
        presentation_id_type="VARCHAR",
    )


_MAKER = TypeDecl(
    name="maker",
    role="dimension",
    origins=(OriginDecl("listed", "listed"),),
    properties=(),
    presentation_id_type="BIGINT",
)

_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A queue",
    columns=any_kind_reference_columns(
        "subject", ("item", "maker"), history_tracked=False, temporal_class="constant"
    ),
    element_columns={
        "waiters": (
            *member_columns("subject", ("item",)),
            {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
        )
    },
)

_PAIRING = EngineKindDecl(
    name="engine__pairing",
    role="fact",
    description="A pairing",
    columns=(),
    element_columns={
        "pairs": (
            *member_columns("partner", ("item",)),
            {"name": "elem__stake", "type": "BIGINT"},
            {"name": "elem__token", "type": "VARCHAR"},
        )
    },
)


def _item_row(index: int, ratio: str) -> dict[str, object]:
    """One item's records row at the tape's end."""
    return {
        **structural_row(_ITEMS[index], index, 0, 10, "listed", None),
        "presentation_id": f"IT-0{index + 1}",
        "prop__count": 7,
        "prop__ratio": ratio,
        "prop__flag": True,
        "prop__price": _PRICES[index],
        "prop__note": "x",
        "prop__small": _SMALLS[index],
        "prop__wide": _WIDE,
        "prop__huge": _HUGE,
        "prop__maker": "m1",
        "ref_index__maker": 1,
    }


def _queue_row(index: int, subject: tuple[str, str, int]) -> dict[str, object]:
    """One queue about `subject` (kind, record id, record index)."""
    kind, record_id, record_index = subject
    return {
        **structural_row(f"q{index}", index, 0, 0, "engine", None),
        "prop__subject": record_id,
        "ref_kind__subject": kind,
        "ref_index__subject": record_index,
    }


def _write_world(
    dest: Path,
    *,
    ratios: tuple[str, ...] = _RATIOS,
    history_texts: Mapping[tuple[str, str, int], str] = {},
) -> Path:
    """Write the wire world (module docstring) into `dest`, created here.

    Args:
        dest: The emit directory.
        ratios: Each item's `ratio`, in `history` and in the records cell.
        history_texts: (item, property, sim_time) -> the text that `history`
            value has instead of the world's; the records cells keep theirs.

    Returns:
        `dest`.
    """
    dest.mkdir()
    history: dict[tuple[str, str, int], str] = {}
    for index, item in enumerate(_ITEMS):
        history[item, "count", 0] = "1"
        history[item, "count", 10] = "7"
        history[item, "ratio", 0] = ratios[index]
        history[item, "flag", 0] = "false"
        history[item, "flag", 10] = "true"
        history[item, "price", 0] = _PRICES[index]
    assert set(history_texts) <= set(history)
    history.update(history_texts)
    write_emit(
        dest,
        types=(_item_decl(), _MAKER),
        engine_kinds=(_QUEUE, _PAIRING),
        rows={
            "records__item": [_item_row(i, ratio) for i, ratio in enumerate(ratios)],
            "records__maker": [
                {
                    **structural_row(f"m{i}", i, 0, 0, "listed", None),
                    "presentation_id": 1001 + i,
                }
                for i in range(2)
            ],
            "records__engine__queue": [
                _queue_row(0, ("item", "i3", 3)),
                _queue_row(1, ("maker", "m1", 1)),
            ],
            "records__engine__pairing": [structural_row("x0", 0, 0, 0, "engine", None)],
            "membership__engine__pairing__pairs": [
                membership_row(
                    "x0",
                    5,
                    20,
                    0,
                    {
                        "member__partner__kind": "item",
                        "member__partner__id": "i2",
                        "elem__stake": 7,
                        "elem__token": "9",
                    },
                )
            ],
            "history": [
                history_row("item", item, prop, at, text)
                for (item, prop, at), text in history.items()
            ],
        },
        branches=[
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""}
        ],
        extra={
            "presentation_keys": {
                kind: {
                    "key": partition_key(
                        key_space("counter", prefix=prefix, width=width, start=start)
                    )
                }
                for kind, prefix, width, start in (
                    ("item", "IT-", 2, 1),
                    ("maker", "", 0, 1001),
                )
            }
        },
    )
    return dest


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformant wire world."""
    return _write_world(tmp_path_factory.mktemp("wire") / "emit")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _config(text: str, keys: Mapping[str, KeySurface] | None = None) -> StreamConfig:
    """`text`'s config with a Debezium block and the given key election."""
    raw = yaml.safe_load(text + _DEBEZIUM)
    if keys is not None:
        raw["keys"] = dict(keys)
    return StreamConfig.model_validate(raw)


def _items(
    properties: str = _PAYLOAD,
    render: str | None = None,
    keys: Mapping[str, KeySurface] | None = None,
) -> StreamConfig:
    """One stream `items` over the item kind."""
    stream = f"name: items, kind: item, properties: {properties}"
    if render is not None:
        stream += f", render: {render}"
    return _config(f"content: state-changes\nstreams: [{{{stream}}}]\n", keys)


def _queues(keys: Mapping[str, KeySurface]) -> StreamConfig:
    """One stream over the queues, publishing the any-kind subject."""
    return _config(
        """
content: state-changes
streams:
  - {name: queues, kind: engine__queue, properties: [subject]}
""",
        keys,
    )


def _pairs(keys: Mapping[str, KeySurface] | None = None) -> StreamConfig:
    """One membership stream over the pairings' collection."""
    return _config(
        """
content: membership-events
streams:
  - name: pairs
    membership: {kind: engine__pairing, property: pairs}
    fields: [partner, stake, token]
""",
        keys,
    )


def _n(text: str) -> ExactNumber:
    """A parsed number token (`stream_object`)."""
    return ExactNumber(text)


def _rendered(
    emit_dir: Path,
    config: StreamConfig,
    fmt: Format,
    notice_sink: NoticeSink = discard_notice_sink,
) -> list[Json]:
    """Every event of `config` over `emit_dir`, rendered in `fmt` and parsed."""
    with open_emit(emit_dir) as emit:
        anchor = make_anchor()
        render = resolve_stream_render(emit, config, fmt, anchor, discard_notice_sink)
        return [
            stream_object(render.render_bytes(event))
            for event in iter_stream_events(emit, config, anchor, notice_sink)
        ]


def _afters(lines: Iterable[Json], op: str) -> list[Json]:
    """The JSONL after-images of the events with `op`."""
    return [line["after"] for line in lines if line["op"] == op]


def _field_types(line: Json) -> dict[str, str]:
    """A Debezium line's `after` schema: field name -> Connect type."""
    (after,) = [f for f in line["schema"]["fields"] if f["field"] == "after"]
    return {field["field"]: field["type"] for field in after["fields"]}


# ---------------------------------------------------------------------------
# The wire type of a column
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql_type", "json_kind", "connect"),
    [
        ("TINYINT", "integer", "int8"),
        ("SMALLINT", "integer", "int16"),
        ("INTEGER", "integer", "int32"),
        ("BIGINT", "integer", "int64"),
        ("UTINYINT", "integer", "int16"),
        ("USMALLINT", "integer", "int32"),
        ("UINTEGER", "integer", "int64"),
        ("FLOAT", "number", "float32"),
        ("DOUBLE", "number", "float64"),
        ("DECIMAL(18,3)", "exact", "float64"),
        ("BOOLEAN", "boolean", "boolean"),
    ],
)
def test_numeric_and_boolean_types_are_read_back(
    sql_type: str, json_kind: str, connect: str
) -> None:
    """Every number and boolean type names its JSON token and Connect type and
    is read back as itself, in any case."""
    for spelled in (sql_type, sql_type.lower()):
        wire = wire_type_for_declared(spelled)
        assert (wire.json, wire.connect, wire.read_as) == (json_kind, connect, spelled)


@pytest.mark.parametrize(
    "sql_type",
    [
        "UBIGINT",
        "HUGEINT",
        "UHUGEINT",
        "VARCHAR",
        "VARCHAR(10)",
        "UUID",
        "ENUM('a', 'b')",
        "JSON",
        "TIME WITH TIME ZONE",
        "TIMESTAMP WITH TIME ZONE[]",
        "BIGINT[]",
        "STRUCT(a DECIMAL(10,2))",
    ],
)
def test_every_other_type_is_a_string(sql_type: str) -> None:
    """The three wide integers and every type that is no number, boolean or
    instant pass as text."""
    assert wire_type_for_declared(sql_type) == STRING_WIRE


@pytest.mark.parametrize("sql_type", ["DATE", "timestamp", "TIMESTAMP WITH TIME ZONE"])
def test_a_temporal_type_is_a_string_read_back(sql_type: str) -> None:
    """An instant's text is a string field's, printed from the typed value."""
    assert wire_type_for_declared(sql_type) == WireType(
        json="string", connect="string", read_as=sql_type
    )


def test_a_string_that_is_no_type_name_is_refused() -> None:
    """A declared type that could not be spliced into a cast is refused."""
    with pytest.raises(SidecarStructureError, match="not a DuckDB type name"):
        wire_type_for_declared("BIGINT) FROM x --")


def test_elections_name_their_rendering_type() -> None:
    """`decimal` is an exact number read from a DOUBLE; `duration` an integer read
    as the column's own type; `bool_parse` a boolean read from text; `instant`, the creation instant's bare rendering and
    `json_keys` are strings."""
    decimal = wire_type_for_election(DecimalElection(decimal=(10, 2)), "DOUBLE")
    instant = wire_type_for_election(InstantElection(instant="timestamp"), "BIGINT")
    duration = wire_type_for_election(DurationElection(duration="days"), "HUGEINT")
    json_keys = JsonKeysElection.model_validate({"json_keys": {"keep": ["a"]}})

    flag = BoolParseElection.model_validate({"bool_parse": {"true": "y", "false": "n"}})
    boolean = WireType(json="boolean", connect="boolean", read_as="VARCHAR")

    assert wire_type_for_election(flag, "VARCHAR") == boolean
    assert duration == WireType(json="integer", connect="int64", read_as="HUGEINT")
    assert decimal == WireType(json="exact", connect="float64", read_as="DOUBLE")
    assert instant == WireType(json="string", connect="string", read_as="BIGINT")
    assert wire_type_for_election(json_keys, "VARCHAR") == STRING_WIRE
    assert wire_type_for_election("timestamptz", "BIGINT") == STRING_WIRE


def test_surface_and_target_types_follow_the_election(world: Path) -> None:
    """A surface has its column's type; a reference its targets' one type, or a
    string when they differ, when a target has no records table, or when no
    election is given."""
    with open_emit(world) as emit:
        sidecar = emit.sidecar
        both = resolve_election(
            sidecar, {"item": "record_index", "maker": "record_index"}
        )
        one = resolve_election(sidecar, {"item": "record_index"})
        bigint = wire_type_for_declared("BIGINT")

        assert wire_type_for_surface(sidecar, "item", "record_id") == STRING_WIRE
        assert wire_type_for_surface(sidecar, "item", "record_index") == bigint
        assert wire_type_for_surface(sidecar, "item", "presentation_id") == STRING_WIRE
        assert wire_type_for_surface(sidecar, "maker", "presentation_id") == bigint
        assert wire_type_for_targets(sidecar, ("item", "maker"), both) == bigint
        assert wire_type_for_targets(sidecar, ("item", "maker"), one) == STRING_WIRE
        assert wire_type_for_targets(sidecar, ("item", "ghost"), both) == STRING_WIRE
        assert wire_type_for_targets(sidecar, ("item",), None) == STRING_WIRE


# ---------------------------------------------------------------------------
# Encoding one value
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "sql_type", "encoded", "text"),
    [
        (3, "BIGINT", 3, "3"),
        (True, "BOOLEAN", True, "true"),
        (1e20, "DOUBLE", 1e20, "1e+20"),
        (float("nan"), "DOUBLE", "NaN", "NaN"),
        (float("inf"), "DOUBLE", "Infinity", "Infinity"),
        (float("-inf"), "DOUBLE", "-Infinity", "-Infinity"),
        (Decimal("12.50"), "DECIMAL(10,2)", ExactNumber("12.50"), "12.50"),
        (Decimal("1E-7"), "DECIMAL(18,7)", ExactNumber("0.0000001"), "0.0000001"),
        ("p003", "VARCHAR", "p003", "p003"),
        (None, "DECIMAL(10,2)", None, None),
    ],
)
def test_encode_wire_value(
    value: object, sql_type: str, encoded: object, text: str | None
) -> None:
    """Each fetched cell becomes its JSON value, whose text is its token."""
    result = encode_wire_value(value, None, wire_type_for_declared(sql_type))

    assert (type(result), result) == (type(encoded), encoded)
    assert wire_value_text(result) == text


def test_the_companion_text_wins() -> None:
    """A text the type cannot carry is the value, whatever the typed cell is."""
    wire = wire_type_for_declared("BIGINT")
    assert encode_wire_value(None, "abc", wire) == "abc"
    assert encode_wire_value(7, " 7", wire) == " 7"


def test_encode_pinned_writes_an_exact_number_as_its_digits() -> None:
    """An ExactNumber leaf keeps its fraction digits at any depth; its
    neighbours are written as `json` writes them."""
    after = {"price": ExactNumber("12.50"), "ratio": 1e20, "note": "é", "gone": None}
    assert encode_pinned({"seq": 1, "payload": {"after": after}}) == (
        '{"seq":1,"payload":{"after":'
        '{"price":12.50,"ratio":1e+20,"note":"é","gone":null}}}'
    )


@pytest.mark.parametrize("exact", [{}, {"price": ExactNumber("12.50")}])
def test_encode_pinned_refuses_a_non_finite_float(exact: dict[str, object]) -> None:
    """A bare NaN is not JSON, beside an ExactNumber or not."""
    with pytest.raises(ValueError, match="not JSON compliant"):
        encode_pinned({"after": {**exact, "ratio": float("nan")}})


# ---------------------------------------------------------------------------
# Payload values
# ---------------------------------------------------------------------------


def test_payload_values_carry_their_declared_type(world: Path) -> None:
    """Each number is DuckDB's own text of the value unquoted, a boolean is
    `true` / `false`, a VARCHAR and a HUGEINT are strings."""
    created = _afters(_rendered(world, _items(), "jsonl"), "c")

    assert created == [
        {
            "record_id": item,
            "count": _n("1"),
            "ratio": _n(_RATIOS[index]),
            "flag": False,
            "price": _n(_PRICES[index]),
            "note": "x",
            "small": _n(_SMALLS[index]),
            "wide": _n(_WIDE),
            "huge": _HUGE,
        }
        for index, item in enumerate(_ITEMS)
    ]


def test_debezium_schema_types_each_field(world: Path) -> None:
    """The value schema's fields carry the wire types, and the payload's
    after-images equal the JSONL ones."""
    lines = _rendered(world, _items(), "debezium")

    assert _field_types(lines[0]) == {
        "record_id": "string",
        "count": "int64",
        "ratio": "float64",
        "flag": "boolean",
        "price": "float64",
        "note": "string",
        "small": "float32",
        "wide": "float64",
        "huge": "string",
    }
    jsonl = _rendered(world, _items(), "jsonl")
    assert [line["payload"]["after"] for line in lines] == [
        line["after"] for line in jsonl
    ]


def test_decimal_election_streams_a_number_with_its_digits(world: Path) -> None:
    """`decimal: [10, 2]` on a DOUBLE keeps two fraction digits."""
    config = _items("[ratio]", "{ratio: {decimal: [30, 2]}}")
    created = _afters(_rendered(world, config, "jsonl"), "c")

    assert [after["ratio"] for after in created] == [
        _n("1.25"),
        _n("100000000000000000000.00"),
        _n("0.00"),
        _n("0.00"),
    ]


def test_non_finite_doubles_stream_as_strings(tmp_path: Path) -> None:
    """NaN and the infinities are the strings Jackson writes, on an unmarked
    and on a marked bundle."""
    emit_dir = _write_world(tmp_path / "emit", ratios=("nan", "inf", "-inf", "0.0"))
    for bundle in (emit_dir, mark_bundle(emit_dir)):
        created = _afters(_rendered(bundle, _items("[ratio]"), "jsonl"), "c")
        assert [after["ratio"] for after in created] == [
            "NaN",
            "Infinity",
            "-Infinity",
            _n("0.0"),
        ]


# ---------------------------------------------------------------------------
# Keys and references
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("keys", "item_key", "maker_key"),
    [
        (None, {"record_id": "i3"}, "m1"),
        (
            {"item": "record_index", "maker": "record_index"},
            {"record_index": _n("3")},
            _n("1"),
        ),
        (
            {"item": "presentation_id", "maker": "presentation_id"},
            {"presentation_id": "IT-04"},
            _n("1002"),
        ),
    ],
)
def test_key_identity_and_reference_take_their_surface_type(
    world: Path, keys: dict[str, KeySurface] | None, item_key: Json, maker_key: object
) -> None:
    """The message key and the identity entry are one value, a number under an
    integer surface; a fixed reference takes its target's surface's type."""
    lines = _rendered(world, _items("[maker]", keys=keys), "jsonl")
    (i3,) = [line for line in lines if line["op"] == "c"][3:]

    assert i3["key"] == item_key
    assert i3["after"] == {**item_key, "maker": maker_key}


def test_any_kind_reference_over_one_surface_type_is_a_number(world: Path) -> None:
    """Both declared kinds elect `record_index`: the id is a number, typed
    `int64`."""
    config = _queues({"item": "record_index", "maker": "record_index"})
    created = _afters(_rendered(world, config, "jsonl"), "c")

    assert [after["subject"] for after in created] == [_n("3"), _n("1")]
    schema = _field_types(_rendered(world, config, "debezium")[0])
    assert schema["subject"] == "int64"


def test_any_kind_reference_over_two_surface_types_is_a_string(world: Path) -> None:
    """One declared kind elects `record_index`, one `record_id`: every id is a
    string, the index included."""
    config = _queues({"item": "record_index"})
    created = _afters(_rendered(world, config, "jsonl"), "c")

    assert [after["subject"] for after in created] == ["3", "m1"]
    schema = _field_types(_rendered(world, config, "debezium")[0])
    assert schema["subject"] == "string"


def test_membership_stream_is_typed(world: Path) -> None:
    """`join_index`, an integer element and the member and owner keys under
    `record_index` are numbers; a digit-only VARCHAR element is a string."""
    config = _pairs({"item": "record_index", "engine__pairing": "record_index"})
    lines = _rendered(world, config, "jsonl")

    after = {
        "record_index": _n("0"),
        "join_index": _n("0"),
        "partner_kind": "item",
        "partner_id": _n("2"),
        "stake": _n("7"),
        "token": "9",
    }
    assert [(line["op"], line["after"]) for line in lines] == [
        ("join", after),
        ("leave", after),
    ]
    assert lines[0]["key"] == {"record_index": _n("0")}


def test_membership_debezium_after_is_event_then_the_jsonl_after(world: Path) -> None:
    """The Debezium `after` less `event`, a string, is the JSONL `after` byte
    for byte."""
    config = _pairs({"item": "record_index"})
    with open_emit(world) as emit:
        anchor = make_anchor()
        renders = [
            resolve_stream_render(emit, config, fmt, anchor, discard_notice_sink)
            for fmt in ("jsonl", "debezium")
        ]
        events = list(iter_stream_events(emit, config, anchor, discard_notice_sink))
        pairs = [[render.render_bytes(event) for render in renders] for event in events]

    assert len(pairs) == 2
    for event, (jsonl, debezium) in zip(events, pairs, strict=True):
        after = jsonl.split(b'"after":{', 1)[1].removesuffix(b"}")
        assert b'"after":{"event":"%s",%s' % (event.op.encode(), after) in debezium
    assert _field_types(stream_object(pairs[0][1])) == {
        "event": "string",
        "record_id": "string",
        "join_index": "int64",
        "partner_kind": "string",
        "partner_id": "int64",
        "stake": "int64",
        "token": "string",
    }


_ORDERS = """
content: state-changes
streams:
  - {name: orders, kind: order, properties: [customer]}
"""


_IN_TYPED_FIELD = (
    "sent as the text it is. The field is a number or a boolean, so a consumer may"
    " refuse the text, or read it as 0 or false as Kafka Connect's JSON converter does"
)
"""How a notice ends for a field whose schema is no string."""


def _order_customers(lines: Iterable[Json]) -> dict[str, object]:
    """Each created order's `customer`, by record id."""
    return {after["record_id"]: after["customer"] for after in _afters(lines, "c")}


def test_recorded_dangle_streams_its_integer_key(tmp_path: Path) -> None:
    """A corrupt run's dangled reference has a recorded key, -1, which is a
    number like every other key of the surface, and is counted by no notice."""
    bundle = run_corrupt(
        presentation_dir(tmp_path / "source"),
        [dangle_order_reference("prop__customer")],
        tmp_path / "out",
        1,
    )
    config = _config(_ORDERS, {"customer": "record_index"})
    sink = RecordingNoticeSink()

    customers = _order_customers(_rendered(bundle, config, "jsonl", sink))
    assert _n("-1") in customers.values()
    assert all(isinstance(value, ExactNumber) for value in customers.values())
    assert sent_as_text_counts(sink.notices) == []


def _texts(lines: Iterable[Json], field: str) -> int:
    """The JSONL events whose after-image carries `field` as a string."""
    return sum(
        line["after"] is not None and isinstance(line["after"][field], str)
        for line in lines
    )


@pytest.mark.nonconformant_emit(
    checks={"C17"},
    reason="an order names customer 99, which is no record: the orphan is the subject",
)
def test_unrecorded_id_streams_as_the_id(tmp_path: Path) -> None:
    """An id no step resolves is the id itself, a string in an `int64` field
    even when it is all digits, and one notice counts its events."""
    bundle = presentation_dir(tmp_path / "bundle")
    execute_recounted(
        bundle,
        "UPDATE records__order SET prop__customer = '99' WHERE record_id = 'o03'",
    )
    config = _config(_ORDERS, {"customer": "record_index"})
    sink = RecordingNoticeSink()

    lines = _rendered(bundle, config, "jsonl", sink)

    assert _order_customers(lines)["o03"] == "99"
    (notice,) = sink.notices
    assert notice.message == (
        f"stream 'orders' field 'customer': {_texts(lines, 'customer')} event(s)"
        " carry an id of order.customer that resolves to no BIGINT key through its"
        f" row, {_IN_TYPED_FIELD}"
    )
    schema = _field_types(_rendered(bundle, config, "debezium")[0])
    assert schema["customer"] == "int64"


_ALL_INDEXED: dict[str, KeySurface] = {
    "item": "record_index",
    "maker": "record_index",
    "engine__pairing": "record_index",
}
_PAIRS_TABLE = "membership__engine__pairing__pairs"


def _raw_id_breaks(check: str) -> pytest.MarkDecorator:
    """The marker of a case whose edit leaves an id no step resolves."""
    return pytest.mark.nonconformant_emit(
        checks={check}, reason="an id that goes out raw is the subject"
    )


@pytest.mark.parametrize(
    ("edit", "config", "field", "source", "raw_id", "count"),
    [
        pytest.param(
            f"UPDATE {_PAIRS_TABLE} SET member__partner__kind = NULL",
            _pairs(_ALL_INDEXED),
            "partner_id",
            "engine__pairing.pairs.partner",
            "i2",
            2,
            id="member-without-a-kind",
            marks=_raw_id_breaks("C7"),
        ),
        pytest.param(
            f"UPDATE {_PAIRS_TABLE} SET member__partner__id = 'i9'",
            _pairs(_ALL_INDEXED),
            "partner_id",
            "engine__pairing.pairs.partner",
            "i9",
            2,
            id="member-that-is-no-record",
            marks=_raw_id_breaks("C10"),
        ),
        pytest.param(
            f"UPDATE {_PAIRS_TABLE} SET record_id = 'x9'",
            _pairs(_ALL_INDEXED),
            "record_index",
            "engine__pairing.record_id",
            "x9",
            2,
            id="membership-owner",
            marks=_raw_id_breaks("C10"),
        ),
        pytest.param(
            "UPDATE records__engine__queue SET ref_kind__subject = 'imte'"
            " WHERE record_id = 'q0'",
            _queues(_ALL_INDEXED),
            "subject",
            "engine__queue.subject",
            "i3",
            1,
            id="any-kind-of-a-broken-kind",
            marks=_raw_id_breaks("C17"),
        ),
    ],
)
def test_every_raw_id_in_a_number_field_counts(
    tmp_path: Path,
    edit: str,
    config: StreamConfig,
    field: str,
    source: str,
    raw_id: str,
    count: int,
) -> None:
    """A member or any-kind id whose own row names no usable kind, one that is
    no record, and a membership owner that is none go out raw and are counted,
    event by event."""
    bundle = _write_world(tmp_path / "emit")
    execute_recounted(bundle, edit)
    sink = RecordingNoticeSink()

    lines = _rendered(bundle, config, "jsonl", sink)

    assert raw_id in [line["after"][field] for line in lines]
    assert _texts(lines, field) == count
    (notice,) = sink.notices
    assert notice.message == (
        f"stream '{config.streams[0].name}' field '{field}': {count} event(s) carry"
        f" an id of {source} that resolves to no BIGINT key through its row,"
        f" {_IN_TYPED_FIELD}"
    )


@pytest.mark.nonconformant_emit(
    checks={"C7", "C17"},
    reason="an any-kind id beside no kind, which streams raw, is the subject",
)
def test_string_id_fields_draw_no_notice(tmp_path: Path) -> None:
    """Under `record_id`, and where declared kinds elect surfaces of two types,
    the field is a string, so a raw id is what it holds."""
    bundle = mark_bundle(_write_world(tmp_path / "emit"))
    execute_recounted(
        bundle, "UPDATE records__engine__queue SET ref_kind__subject = NULL"
    )
    elections: tuple[dict[str, KeySurface], ...] = (
        {"item": "record_id"},
        {"item": "record_index"},
    )
    for keys in elections:
        sink = RecordingNoticeSink()
        assert _texts(_rendered(bundle, _queues(keys), "jsonl", sink), "subject") == 2
        assert sink.notices == []


# ---------------------------------------------------------------------------
# A value its field's type cannot carry
# ---------------------------------------------------------------------------

_DAMAGED = {
    ("i0", "count", 10): "abc",
    ("i1", "count", 10): "12,345",
    ("i2", "count", 10): " 7",
    ("i0", "flag", 10): "TRUE",
    ("i0", "price", 0): "12.5",
    ("i1", "ratio", 0): "abc",
    ("i3", "ratio", 0): " 7",
}
"""`history` texts that are not their type's own text; i3's `count` and `flag`
keep theirs."""

_damaged = pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="history texts their property's type does not write are the subject",
)


def _write_damaged(dest: Path, *, marked: bool) -> Path:
    """The wire world with `_DAMAGED`'s texts, marked corrupted or not."""
    bundle = _write_world(dest, history_texts=_DAMAGED)
    return mark_bundle(bundle) if marked else bundle


def _last(lines: Iterable[Json], op: str, field: str) -> dict[str, object]:
    """Each item's `field` in its last event with `op`."""
    return {after["record_id"]: after[field] for after in _afters(lines, op)}


@_damaged
def test_marked_bundle_sends_the_text_and_restores_the_cell(tmp_path: Path) -> None:
    """On a marked bundle only a type's own text is a number or a boolean; any
    other is the text, a string, and the closing `r` carries the typed cell."""
    bundle = _write_damaged(tmp_path / "emit", marked=True)
    config = _items("[count, flag, price, ratio]")
    lines = _rendered(bundle, config, "jsonl")

    assert _last(lines, "u", "count") == {
        "i0": "abc",
        "i1": "12,345",
        "i2": " 7",
        "i3": _n("7"),
    }
    assert _last(lines, "u", "flag")["i0"] == "TRUE"
    assert _last(lines, "u", "flag")["i3"] is True
    assert _last(lines, "c", "price")["i0"] == "12.5"
    assert _last(lines, "c", "ratio")["i3"] == " 7"
    restored = {after["record_id"]: after for after in _afters(lines, "r")}
    assert restored["i0"] == {
        "record_id": "i0",
        "count": _n("7"),
        "flag": True,
        "price": _n("12.50"),
        "ratio": _n("1.25"),
    }


@_damaged
def test_the_schema_keeps_the_declared_type_of_a_damaged_field(tmp_path: Path) -> None:
    """The Debezium field stays a number or a boolean while the payload carries
    the string, and the seek's image carries it too."""
    bundle = _write_damaged(tmp_path / "emit", marked=True)
    config = _items("[count, flag]")
    line = next(
        line
        for line in _rendered(bundle, config, "debezium")
        if line["payload"]["op"] == "u"
        and line["payload"]["after"]["record_id"] == "i0"
    )

    assert _field_types(line) == {
        "record_id": "string",
        "count": "int64",
        "flag": "boolean",
    }
    damaged = {"record_id": "i0", "count": "abc", "flag": "TRUE"}
    assert line["payload"]["after"] == damaged
    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, config, make_anchor(), discard_notice_sink)
        assert next(iter(head.seek(10, 11))).after == damaged


@_damaged
def test_unmarked_bundle_types_what_its_type_reads(tmp_path: Path) -> None:
    """Without the mark a producer may spell a value its own way: ` 7` and
    `12.5` are numbers; a text the type cannot read is still the text."""
    bundle = _write_damaged(tmp_path / "emit", marked=False)
    lines = _rendered(bundle, _items("[count, flag, price]"), "jsonl")

    updated = _last(lines, "u", "count")
    assert (updated["i0"], updated["i2"]) == ("abc", _n("7"))
    assert _last(lines, "u", "flag")["i0"] is True
    assert _last(lines, "c", "price")["i0"] == _n("12.50")


@_damaged
def test_an_election_renders_a_readable_text_on_a_marked_bundle(tmp_path: Path) -> None:
    """Under `decimal` an unreadable text is itself; an untidy one renders by
    the election."""
    bundle = _write_damaged(tmp_path / "emit", marked=True)
    config = _items("[ratio]", "{ratio: {decimal: [30, 2]}}")
    ratios = _last(_rendered(bundle, config, "jsonl"), "c", "ratio")

    assert (ratios["i1"], ratios["i3"]) == ("abc", _n("7.00"))


@_damaged
def test_an_instant_election_shows_a_text_it_cannot_read(tmp_path: Path) -> None:
    """An `instant` entry's field is a string whose value is the rendered
    instant, or the text where the BIGINT cannot read it."""
    bundle = _write_damaged(tmp_path / "emit", marked=True)
    config = _items("[count]", "{count: {instant: timestamp}}")
    updated = _last(_rendered(bundle, config, "jsonl"), "u", "count")

    assert updated["i0"] == "abc"
    assert updated["i2"] == updated["i3"] == "2026-01-01T00:00:00"


@_damaged
@pytest.mark.parametrize(
    ("field", "election", "texts", "connect", "wording"),
    [
        pytest.param(
            "count",
            "{instant: timestamp}",
            {"abc", "12,345"},
            "string",
            "a value of item.count that is not a BIGINT, sent as the text it is. The"
            " field is a string, so a consumer gets the raw text in place of the"
            " instant",
            id="instant",
        ),
        pytest.param(
            "ratio",
            "{decimal: [30, 2]}",
            {"abc"},
            "float64",
            "a value of item.ratio that is not a DOUBLE or does not fit DECIMAL(30,2),"
            f" {_IN_TYPED_FIELD}",
            id="decimal",
        ),
    ],
)
def test_an_elected_field_words_the_texts_it_cannot_read(
    tmp_path: Path,
    field: str,
    election: str,
    texts: set[str],
    connect: str,
    wording: str,
) -> None:
    """The notice counts the events carrying a text the election's source type
    cannot read, not an untidy one it renders, and speaks of a refusing
    consumer only where the schema's field is no string."""
    bundle = _write_damaged(tmp_path / "emit", marked=True)
    config = _items(f"[{field}]", f"{{{field}: {election}}}")
    sink = RecordingNoticeSink()

    lines = _rendered(bundle, config, "debezium", sink)

    images = [line["payload"]["after"] for line in lines]
    carrying = [image for image in images if image and image[field] in texts]
    assert {image[field] for image in carrying} == texts
    assert _field_types(lines[0])[field] == connect
    (notice,) = sink.notices
    assert notice.message == (
        f"stream 'items' field '{field}': {len(carrying)} event(s) carry {wording}"
    )


# ---------------------------------------------------------------------------
# A clean bundle, and one state read four ways
# ---------------------------------------------------------------------------


def _init_config(emit_dir: Path) -> StreamConfig:
    """The streaming `init` proposal over `emit_dir`, with a Debezium block."""
    with open_emit(emit_dir) as emit:
        text = generate_stream_init_config(emit, discard_notice_sink)
    raw = yaml.safe_load(text)
    raw.update(yaml.safe_load(_DEBEZIUM))
    return StreamConfig.model_validate(raw)


def _spanning(dest: Path) -> Path:
    """The spanning fixture, written into `dest`, created here."""
    dest.mkdir()
    write_spanning(dest, None)
    return dest


def _typed(dest: Path) -> Path:
    """The conformant typed world, written into `dest`, created here."""
    dest.mkdir()
    return write_typed_emit(dest, presentation_id_type="BIGINT", history_texts={})


def _clean_streams(root: Path) -> list[tuple[str, Path, StreamConfig]]:
    """(label, emit, config) of every clean fixture stream the scan reads."""
    wire = _write_world(root / "wire")
    plant = build_golden_emit(root / "plant")
    proposed = {
        "wire": wire,
        "plant": plant,
        "spanning": _spanning(root / "spanning"),
        "typed": _typed(root / "typed"),
    }
    indexed: dict[str, KeySurface] = {"item": "record_index", "maker": "record_index"}
    return [
        ("wire items", wire, _items(keys=indexed)),
        ("wire queues", wire, _queues(indexed)),
        ("wire pairs", wire, _pairs(indexed)),
        *((f"plant {name}", plant, scenario_config(name)) for name in SCENARIOS),
        *(
            (f"{name} init", path, _init_config(path))
            for name, path in proposed.items()
        ),
    ]


_JSON_TYPES: dict[str, type] = {"boolean": bool, "string": str}
"""A Connect type's parsed JSON type (`stream_object`); every other one is a number."""


def test_clean_bundles_send_no_text_in_a_typed_field(tmp_path: Path) -> None:
    """Field by field, every event of every clean fixture stream matches its
    Debezium schema: names, order and JSON type."""
    scanned = 0
    for label, emit_dir, config in _clean_streams(tmp_path):
        for line in _rendered(emit_dir, config, "debezium"):
            after = line["payload"]["after"]
            if after is None:
                continue
            types = _field_types(line)
            assert list(after) == list(types), label
            for field, value in after.items():
                expected = _JSON_TYPES.get(types[field], ExactNumber)
                assert value is None or type(value) is expected, (label, field, value)
                scanned += types[field] != "string" and value is not None
    assert scanned > 100


def _after_of(events: Iterable[StreamEvent], record_id: str) -> object:
    """The last non-null after-image of `record_id` among `events`."""
    images = [e.after for e in events if e.record_id == record_id and e.after]
    return images[-1]


def test_seek_bounded_play_and_export_agree_on_values(tmp_path: Path) -> None:
    """One sensor's state is the same typed value in a seek's `r`, in a bounded
    play and in the whole stream: s01's `level`, 1.25 then 2.5 at 40 s."""
    emit_dir = build_golden_emit(tmp_path / "plant")
    config = scenario_config("state_changes")
    at = 30 * 10**9
    with open_emit(emit_dir) as emit:
        whole = list(iter_stream_events(emit, config, None, discard_notice_sink))
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        snapshot = list(head.seek(at, at + 1))
        live = list(head.events(at + 1, None))
        final = list(head.seek(100 * 10**9, 100 * 10**9 + 1))

    before = [event for event in whole if event.event_sim_time <= at]
    s01 = {"record_id": "s01", "status": "active", "level": 1.25, "site": "north"}
    assert _after_of(snapshot, "s01") == _after_of(before, "s01") == s01
    assert live == [event for event in whole if event.event_sim_time > at]
    last = {**s01, "status": "idle", "level": 2.5}
    assert _after_of(live, "s01") == _after_of(final, "s01") == last
    assert {event.op for event in (*snapshot, *final)} == {"r"}


@_damaged
def test_closing_read_agrees_with_a_seek_at_the_tape_end(tmp_path: Path) -> None:
    """A closing `r` and a seek at `slice_at` give the same typed image. i2's
    untidy ` 7` reads as its cell, so it disagrees with nothing and draws no
    closing `r`."""
    bundle = _write_damaged(tmp_path / "emit", marked=True)
    with open_emit(bundle) as emit:
        head = open_stream_playback(emit, _items(), None, discard_notice_sink)
        closing = {e.record_id: e.after for e in head.events(100, None) if e.op == "r"}
        seek = {e.record_id: e.after for e in head.seek(100, 101)}

    assert set(closing) == {"i0", "i1", "i3"}
    assert closing == {record_id: seek[record_id] for record_id in closing}
