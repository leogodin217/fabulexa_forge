"""The `bool_parse` election over the typed world (`_support.typed_world`), its
`tag` a VARCHAR of two texts: a truth value in a source table, the event log,
every dimensional table and a stream.

- Every place gives one text one truth value: BOOLEAN in a table, `"true"` in
  the log's `changes`, `true` (`boolean` in Debezium) in a stream. NULL is NULL.
- A text is matched exactly. One that is neither refuses an unmarked bundle in
  every mode, naming the place, the column and the text, and leaves no output.
- On a bundle `corrupt` marked it is NULL in a table and itself in the log and a
  stream, counted once.
- A drip window and a shaped `state` hold the full export's values.
- A source that is no VARCHAR payload column is refused before any output, and
  so is a reference, but in a dimensional table, which reads its raw id.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.computed_columns import exported_column_docs
from _support.corrupted_marker import mark_bundle
from _support.notices import discard_notice_sink
from _support.partial_places import (
    CHANGE_TIME,
    DRIPPED,
    PLACES,
    SOURCE,
    TYPE1_TABLE,
    Elected,
    compile_config,
    debezium_field,
    electing,
    fact_table,
    files_in,
    null_notices,
    sent_as_text,
    source_config,
    stream_config,
    table_config,
)
from _support.sidecar_builder import Defect, enum_options
from _support.spanning import declare_customer_heads, write_spanning
from _support.typed_places import (
    HORIZON,
    execute,
    grouped,
    run_export,
    run_stream,
    write_bundle,
)
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    PAIRS_TABLE,
    write_typed_pairs_emit,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, StreamConfig
from fabulexa_forge.errors import (
    BoolParseSourceIsVarchar,
    BoolTextUnmatched,
    RenderKeyResolves,
    SourceColumnUnresolved,
)
from fabulexa_forge.playback.refusal import PlaybackRefused
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from _support.partial_places import Place
    from _support.typed_places import Config, Values

# ---------------------------------------------------------------------------
# The bundles and the election
# ---------------------------------------------------------------------------

CREATED = ("yes", "no", "yes", "no")
"""Each gadget's text from creation, `GADGET_IDS` order."""

CHANGED = ("no", "yes", None, "yes")
"""Each gadget's text from the change."""

TRUTH = {"yes": True, "no": False, None: None}
"""What each text of `CREATED` and `CHANGED` is published as."""

SHOWN_CREATED = tuple(TRUTH[text] for text in CREATED)
SHOWN_CHANGED = tuple(TRUTH[text] for text in CHANGED)

NEITHER = "neither 'yes' nor 'no'"
"""What a refusal and a notice say of any other text."""


def as_varchar(bundle: Path, table: str, column: str) -> Path:
    """The bundle with one column retyped VARCHAR, in the database and the
    sidecar."""
    execute(bundle, f'ALTER TABLE "{table}" ALTER "{column}" TYPE VARCHAR')
    sidecar_path = bundle / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    (entry,) = (
        entry
        for declared in sidecar["tables"]
        for entry in declared["columns"]
        if (declared["name"], entry["name"]) == (table, column)
    )
    entry["type"] = "VARCHAR"
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")
    return bundle


def write_flags(
    root: Path, created: Sequence[str | None], changed: Sequence[str | None]
) -> Path:
    """The typed world, its `tag` a VARCHAR of these texts, `GADGET_IDS` order,
    in a new directory of `root`; its records cells hold `changed`."""
    texts = {
        (gadget, "tag", instant): text
        for instant, given in ((0, created), (CHANGED_AT, changed))
        for gadget, text in zip(GADGET_IDS, given, strict=True)
    }
    bundle = write_bundle(
        root, {key: "<null>" if text is None else text for key, text in texts.items()}
    )
    as_varchar(bundle, "records__gadget", "prop__tag")
    execute(
        bundle,
        "UPDATE history SET value = NULL WHERE property = 'tag' AND value = '<null>'",
        "UPDATE records__gadget SET prop__tag = (SELECT value FROM history"
        " WHERE property = 'tag' AND kind = 'gadget'"
        " AND history.record_id = records__gadget.record_id"
        f" AND sim_time = {CHANGED_AT})",
    )
    return bundle


def flags(true: str, false: str) -> Elected:
    """The `bool_parse` election of `tag` by two texts, published as `flag`."""
    texts: Config = {"true": true, "false": false}
    return Elected("tag", "flag", {"bool_parse": texts}, "bool_parse", {"texts": texts})


YES_NO = flags("yes", "no")

_PLACES = [pytest.param(place, id=name) for name, place in PLACES.items()]


@pytest.fixture
def clean(tmp_path: Path) -> Path:
    """`CREATED` then `CHANGED`."""
    return write_flags(tmp_path, CREATED, CHANGED)


# ---------------------------------------------------------------------------
# The two texts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("place", _PLACES)
def test_two_texts_are_true_and_false(
    clean: Path, tmp_path: Path, place: Place
) -> None:
    """`yes`, `no` and NULL are TRUE, FALSE and NULL everywhere."""
    values = place.delivered(clean, YES_NO, tmp_path / "out")

    assert values == place.expected(SHOWN_CREATED, SHOWN_CHANGED)


@pytest.mark.parametrize("place", _PLACES)
def test_texts_may_hold_quotes_or_be_empty(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], place: Place
) -> None:
    """A quoted, a double-quoted and an empty text are matched as they are, and
    named so in a refusal."""
    quoted = flags("it's", 'say "no"')
    held = ("it's", 'say "no"', "it's", 'say "no"')
    bundle = write_flags(tmp_path, held, held[::-1])
    shown = (True, False, True, False)
    expected = place.expected(shown, shown[::-1])
    assert place.delivered(bundle, quoted, tmp_path / "quoted") == expected

    execute(
        bundle,
        "UPDATE history SET value = '' WHERE property = 'tag' AND value LIKE 'say%'",
        "UPDATE records__gadget SET prop__tag = '' WHERE prop__tag LIKE 'say%'",
    )
    empty = place.delivered(bundle, flags("it's", ""), tmp_path / "empty")
    assert empty == expected
    capsys.readouterr()
    assert place.run(bundle, quoted, tmp_path / "refused") == 1
    refusal = "value '' is neither 'it's' nor 'say \"no\"'"
    assert refusal in capsys.readouterr().err


def test_every_surface_says_boolean(clean: Path, tmp_path: Path) -> None:
    """The DuckDB column and the manifest say BOOLEAN, the log's `changes` hold
    `"true"`, JSONL holds `true` and Debezium types the field `boolean`."""
    events = {"name": "log", "sources": [{"kind": "gadget"}]}
    exports = {
        "source": (source_config(YES_NO, events=events), "gadgets"),
        "dimensional": (table_config(TYPE1_TABLE, YES_NO), "gadget_now"),
    }
    for name, (config, table) in exports.items():
        out = tmp_path / name
        assert run_export(clean, json.dumps(config), out) == 0
        with duckdb.connect(str(out), read_only=True) as conn:
            typed = f'SELECT DISTINCT "flag", typeof("flag") FROM {table}'
            rows = conn.execute(typed).fetchall()
        assert Counter(rows) == Counter((v, "BOOLEAN") for v in (True, False, None))
    with duckdb.connect(str(tmp_path / "source"), read_only=True) as conn:
        log = conn.execute("SELECT changes FROM log ORDER BY id LIMIT 4").fetchall()
    created = [json.loads(changes)["tag"][1] for (changes,) in log]
    assert created == ["true", "false", "true", "false"]
    stream = stream_config(YES_NO)
    assert run_stream(clean, stream, tmp_path / "stream") == 0
    (jsonl,) = files_in(tmp_path / "stream")
    assert '"flag":true' in jsonl.read_text(encoding="utf-8").splitlines()[0]
    entry, value = debezium_field(clean, stream, tmp_path / "debezium", "flag")
    assert entry == {"field": "flag", "type": "boolean", "optional": True}
    assert value is True


def documented(mode: str, elected: bool) -> Config:
    """One table `gadgets` publishing `tag` as `flag`, elected or as it is."""
    if mode == "dimensional":
        table: Config = {**TYPE1_TABLE, "name": "gadgets"}
        if elected:
            return table_config(table, YES_NO)
        identity = {"name": "id", "from": "record_id"}
        columns = [identity, {"name": "flag", "from": "prop__tag"}]
        dimensional = {"tables": [{**table, "columns": columns}]}
        return {"title": "T", "mode": "dimensional", "dimensional": dimensional}
    if elected:
        return source_config(YES_NO)
    plain = {"name": "gadgets", "kind": "gadget", "rename": {"prop__tag": "flag"}}
    return {"title": "T", "mode": "source", "source": {"tables": [plain]}}


@pytest.mark.parametrize("mode", ["source", "dimensional"])
@pytest.mark.parametrize(
    ("elected", "sql_type"), [(True, "BOOLEAN"), (False, "VARCHAR")]
)
def test_companions_list_the_texts_of_the_raw_column_alone(
    clean: Path, tmp_path: Path, mode: str, elected: bool, sql_type: str
) -> None:
    """The emit declares `yes` and `no` as the property's values. The elected
    column holds neither: the manifest gives it no declared values and the
    README names none, both saying BOOLEAN."""
    sidecar_path = clean / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    sidecar["enum_domains"]["gadget"]["tag"] = enum_options("yes", "no")
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")
    out = tmp_path / "out"

    exported_column_docs(clean, documented(mode, elected), out)

    manifest = json.loads((out / f"{mode}-manifest.json").read_text(encoding="utf-8"))
    (entry,) = (c for c in manifest["tables"][0]["columns"] if c["name"] == "flag")
    assert entry["type"] == sql_type
    assert (entry["enum_options"] is None) is elected
    readme = (out / f"{mode}-readme.md").read_text(encoding="utf-8")
    assert f"- `flag` ({sql_type}" in readme
    assert ("`yes`" in readme, "`no`" in readme) == (not elected, not elected)


# ---------------------------------------------------------------------------
# Any other text
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["maybe", "YES", " yes", "yes ", ""])
@pytest.mark.parametrize("place", _PLACES)
def test_any_other_text_refuses_an_unmarked_bundle(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], place: Place, text: str
) -> None:
    """Exit 1 naming the place, the column and the text, and no file: a stream's
    events before the change are not written either."""
    bundle = write_flags(tmp_path, CREATED, (text, *CHANGED[1:]))
    out = tmp_path / "out"

    assert place.run(bundle, YES_NO, out) == 1

    column = place.column(YES_NO)
    refusal = f"column '{column}' on '{place.name}': value '{text}' is {NEITHER}"
    assert refusal in capsys.readouterr().err
    assert files_in(out) == []


@pytest.mark.parametrize("place", _PLACES)
def test_marked_bundle_counts_every_text_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], place: Place
) -> None:
    """On a marked bundle such a text is NULL in a table, whose one notice
    counts its rows, and itself in the log and a stream, whose one notice counts
    its events; NULL is counted by neither."""
    created, changed = ("maybe", "no", " yes", "yes"), ("YES", "yes", None, "no")
    bundle = mark_bundle(write_flags(tmp_path, created, changed))

    values = place.delivered(bundle, YES_NO, tmp_path / "out")
    err = capsys.readouterr().err

    in_table = place.kind == "table"
    maybe, spaced, upper = (None,) * 3 if in_table else ("maybe", " yes", "YES")
    assert values == place.expected(
        (maybe, False, spaced, True), (upper, True, None, False)
    )
    unmatched = 3 if place.from_creation else 1
    assert null_notices(err) == [
        (place.name, "flag", "gadget.tag", NEITHER, unmatched) for _ in range(in_table)
    ]
    sent = sent_as_text(err, "gadgets", "flag")
    assert sent == ([unmatched] if place.kind == "stream" else [])


def test_stream_refuses_only_a_text_it_can_show(tmp_path: Path) -> None:
    """A text held while the selector passes the gadget over refuses nothing: g2
    is never `sold`. On g0, sold from the change, the first pull is refused,
    wherever the head starts, though it streams whole events before it."""
    config = StreamConfig.model_validate(stream_config(YES_NO, state={"sale": "sold"}))

    unseen = write_flags(tmp_path, CREATED, ("no", "yes", "maybe", "yes"))
    with open_emit(unseen) as emit:
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        images = [event.after for event in head.events(None, None)]
    assert [image["flag"] for image in images if image is not None] == [False, True]

    execute(
        unseen,
        "UPDATE history SET value = 'maybe' WHERE property = 'tag'"
        f" AND record_id = 'g0' AND sim_time = {CHANGED_AT}",
        "UPDATE records__gadget SET prop__tag = 'maybe' WHERE record_id = 'g0'",
    )
    with open_emit(unseen) as emit:
        head = open_stream_playback(emit, config, None, discard_notice_sink)
        for pulled in (head.events(None, None), head.events(0, 1), head.seek(DAY_NS)):
            with pytest.raises(PlaybackRefused) as refused:
                next(pulled)
            cause = refused.value.__cause__
            assert isinstance(cause, BoolTextUnmatched)
            assert (
                str(cause) == f"column 'flag' on 'gadgets': value 'maybe' is {NEITHER}"
            )


# ---------------------------------------------------------------------------
# A membership's element field
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("marked", [False, True])
def test_element_field_renders_in_every_place(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], marked: bool
) -> None:
    """A VARCHAR `token` is a truth value in a junction table, a membership fact,
    the log and a stream; on a marked bundle the text that is neither is NULL or
    itself, counted per delivered row or event."""
    bundle = write_typed_pairs_emit(tmp_path)
    as_varchar(bundle, PAIRS_TABLE, "elem__token")
    odd = "maybe" if marked else "no"
    execute(
        bundle,
        f"UPDATE {PAIRS_TABLE} SET elem__token = CASE"
        " WHEN record_id = 'x02' AND join_index = 1 THEN NULL"
        f" WHEN record_id = 'x02' THEN '{odd}'"
        " WHEN join_index = 2 THEN 'no' ELSE 'yes' END",
    )
    if marked:
        mark_bundle(bundle)
    collection = {"kind": "engine__pairing", "property": "pairs"}
    junction = {
        "name": "pairs",
        "membership": collection,
        "rename": {"elem__token": "flag"},
        "render": {"elem__token": YES_NO.render},
    }
    source: Config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [junction],
            "events": {"name": "log", "sources": [{"membership": collection}]},
        },
    }
    fact: Config = {
        "name": "fact",
        "role": "fact",
        "source": {"grain": "membership", **collection},
        "key": ["id", "at"],
    }
    joined_at: Config = {"name": "at", "from": "joined_sim_time"}
    dimensional = table_config(fact, YES_NO, joined_at, read="elem__token")
    stream = {
        "name": "pairs",
        "membership": collection,
        "fields": ["token"],
        "render": {"token": YES_NO.render},
    }
    streams: Config = {"content": "membership-events", "streams": [stream]}

    capsys.readouterr()
    assert run_export(bundle, json.dumps(source), tmp_path / "source") == 0
    assert run_export(bundle, json.dumps(dimensional), tmp_path / "fact") == 0
    assert run_stream(bundle, streams, tmp_path / "stream") == 0
    err = capsys.readouterr().err

    rows = 'SELECT "flag", typeof("flag") FROM'
    with duckdb.connect(str(tmp_path / "source"), read_only=True) as conn:
        tables = [conn.execute(f"{rows} pairs").fetchall()]
        log = conn.execute("SELECT changes FROM log").fetchall()
    with duckdb.connect(str(tmp_path / "fact"), read_only=True) as conn:
        tables.append(conn.execute(f"{rows} fact").fetchall())
    in_table = None if marked else False
    expected = Counter((v, "BOOLEAN") for v in (True, True, False, in_table, None))
    assert [Counter(table) for table in tables] == [expected, expected]
    tokens = [json.loads(text).get("token", [None, None]) for (text,) in log]
    joined = Counter(new for _, new in tokens if new is not None)
    assert joined == Counter(["true", "true", "false", "maybe" if marked else "false"])
    (path,) = files_in(tmp_path / "stream")
    lines = path.read_text(encoding="utf-8").splitlines()
    sent = [json.loads(line)["after"]["token"] for line in lines]
    assert set(sent) == {True, False, None} | ({"maybe"} if marked else set())
    assert null_notices(err) == [
        (table, "flag", "engine__pairing.pairs.token", NEITHER, 1)
        for table in ("pairs", "fact")
        if marked
    ]
    counted = sent_as_text(err, "pairs", "token")
    assert counted == ([sent.count("maybe")] if marked else [])


# ---------------------------------------------------------------------------
# A drip window and a shaped state
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", DRIPPED)
def test_drip_windows_hold_the_full_exports_values(
    clean: Path, tmp_path: Path, name: str
) -> None:
    """The first week holds the values from creation; after the second, the
    change's, the drip and the full export hold the same."""
    place = PLACES[name]
    full = place.delivered(clean, YES_NO, tmp_path / "full")
    drip = tmp_path / "drip"
    config = json.dumps(place.config(YES_NO))
    column = place.column(YES_NO)

    assert run_export(clean, config, drip, "--next") == 0
    assert place.read(drip, column) == SOURCE.expected((), SHOWN_CREATED)
    assert run_export(clean, config, drip, "--next") == 0
    assert place.read(drip, column) == full


@pytest.mark.parametrize("name", [name for name in DRIPPED if name != "event-log"])
def test_shaped_state_holds_the_full_exports_values(
    clean: Path, tmp_path: Path, name: str
) -> None:
    """`state` before the change holds the values from creation, and past it the
    full export's, both BOOLEAN."""
    place = PLACES[name]
    full = place.delivered(clean, YES_NO, tmp_path / "full")

    states: list[Values] = []
    with open_emit(clean) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        config = ExportConfig.model_validate(place.config(YES_NO))
        head = open_shaped_playback(emit, config, anchor, discard_notice_sink)
        for at_sim_time in (5 * DAY_NS, HORIZON):
            (shaped,) = head.state(at_sim_time)
            assert str(shaped.table.schema.field("flag").type) == "bool"
            rows = shaped.table.to_pylist()
            rows.sort(key=lambda row: (row["id"], row.get("at", 0)))
            states.append(grouped((r["id"], place.shown(r["flag"])) for r in rows))

    assert states == [SOURCE.expected((), SHOWN_CREATED), full]


# ---------------------------------------------------------------------------
# Sources that hold no two texts
# ---------------------------------------------------------------------------

_STRUCTURAL_REFUSALS: dict[str, type[Exception]] = {
    "table": RenderKeyResolves,
    "events": SourceColumnUnresolved,
    "dimensional": BoolParseSourceIsVarchar,
    "stream": RenderKeyResolves,
}
"""Surface -> what refuses a structural column under an election: an events
source and a stream name properties, which a structural column is not."""


@pytest.mark.parametrize("surface", _STRUCTURAL_REFUSALS)
@pytest.mark.parametrize(
    ("column", "got"),
    [
        pytest.param("prop__qty", "BIGINT", id="bigint"),
        pytest.param("prop__ok", "BOOLEAN", id="boolean"),
        pytest.param("record_id", None, id="varchar-id"),
        pytest.param("created_sim_time", None, id="instant"),
    ],
)
def test_source_that_is_no_varchar_payload_is_refused(
    clean: Path, tmp_path: Path, surface: str, column: str, got: str | None
) -> None:
    """A BIGINT and a BOOLEAN are refused by their type, a structural column by
    its place though its type is VARCHAR, before any output."""
    config = electing(YES_NO, "gadget", column)[surface]
    refusal = BoolParseSourceIsVarchar if got else _STRUCTURAL_REFUSALS[surface]
    message = f"two texts (got {got})" if got else column

    with pytest.raises(refusal, match=re.escape(message)):
        compile_config(clean, config, tmp_path / "out")

    assert files_in(tmp_path / "out") == []


@pytest.mark.parametrize("read", ["value", "sim_time", "record_id"])
def test_history_fact_source_that_is_no_text_is_refused(
    clean: Path, tmp_path: Path, read: str
) -> None:
    """A BIGINT property's `value`, the change's instant and the record's id."""
    fact = fact_table("history_point", "qty")
    config = table_config(fact, YES_NO, CHANGE_TIME, read=read)

    with pytest.raises(BoolParseSourceIsVarchar, match="VARCHAR payload column"):
        compile_config(clean, config, tmp_path / "out")


# ---------------------------------------------------------------------------
# References
# ---------------------------------------------------------------------------

OWNERS = flags("own01", "own02")
"""The election by two texts that are owners' ids, so no value is unmatched."""

_REFERENCE = "is a reference, not a truth value"


@pytest.mark.parametrize("marked", [False, True])
@pytest.mark.parametrize(
    ("surface", "refusal", "message"),
    [
        ("table", BoolParseSourceIsVarchar, f"'prop__owner' {_REFERENCE}"),
        ("stream", BoolParseSourceIsVarchar, f"'prop__owner' {_REFERENCE}"),
        ("events", RenderKeyResolves, "'owner' is not a payload property"),
    ],
)
def test_fixed_reference_is_refused(
    clean: Path,
    tmp_path: Path,
    surface: str,
    refusal: type[Exception],
    message: str,
    marked: bool,
) -> None:
    """`owner` is refused though it is VARCHAR and holds the two texts alone, on
    a marked bundle too, before any output."""
    if marked:
        mark_bundle(clean)
    config = electing(OWNERS, "gadget", "prop__owner")[surface]

    with pytest.raises(refusal, match=re.escape(message)):
        compile_config(clean, config, tmp_path / "out")

    assert files_in(tmp_path / "out") == []


_KIND_FIELDS: dict[str, tuple[Config, Config]] = {
    "published": ({}, {}),
    "renamed": (
        {"rename": {"ref_kind__head": "head_type"}},
        {"rename": {"head": {"id": "head", "kind": "head_type"}}},
    ),
    "dropped": (
        {"columns": ["prop__head"]},
        {"rename": {"head": {"id": "head", "kind": False}}},
    ),
}
"""What becomes of an any-kind reference's kind field -> what a source table and
a stream declare for it."""


def queue_configs(table: Config, stream: Config) -> list[Config]:
    """A source export of one table, and a state-change run of one stream."""
    return [
        {"title": "T", "mode": "source", "source": {"tables": [table]}},
        {"content": "state-changes", "streams": [stream]},
    ]


@pytest.mark.parametrize("kind_field", _KIND_FIELDS)
def test_any_kind_reference_is_refused(tmp_path: Path, kind_field: str) -> None:
    """`head` is refused in a source table and a stream, whether its kind field
    is published, renamed or dropped; without the election each config runs."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    write_spanning(bundle, Defect(name="heads", sidecar=declare_customer_heads))
    in_table, in_stream = _KIND_FIELDS[kind_field]
    texts = flags("k01", "k02").render
    table: Config = {"name": "queues", "kind": "engine__queue", **in_table}
    stream: Config = {
        "name": "queues",
        "kind": "engine__queue",
        "properties": ["head"],
        **in_stream,
    }

    elected = queue_configs(
        {**table, "render": {"prop__head": texts}},
        {**stream, "render": {"head": texts}},
    )
    for config in elected:
        with pytest.raises(
            BoolParseSourceIsVarchar, match=re.escape(f"'prop__head' {_REFERENCE}")
        ):
            compile_config(bundle, config, tmp_path / "refused")
    assert files_in(tmp_path / "refused") == []
    for config in queue_configs(table, stream):
        compile_config(bundle, config, tmp_path / "out")


def test_dimensional_table_reads_a_references_raw_id(
    clean: Path, tmp_path: Path
) -> None:
    """`from: prop__owner` is the id itself: every gadget ends at `own02`."""
    config = table_config(TYPE1_TABLE, OWNERS, read="prop__owner")

    assert run_export(clean, json.dumps(config), tmp_path / "out") == 0

    with duckdb.connect(str(tmp_path / "out"), read_only=True) as conn:
        rows = conn.execute('SELECT "flag" FROM gadget_now').fetchall()
    assert rows == [(False,)] * len(GADGET_IDS)
