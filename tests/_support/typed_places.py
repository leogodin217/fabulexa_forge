"""The places a tracked property's values are delivered to, over the typed world
(`_support.typed_world`): what the tests of unreadable `history` values share.

- `write_world` and `write_bundle` write the world with chosen `history` texts;
  `execute` changes a written bundle, `retype` one column of it.
- `run_export`, `run_exports` and `run_stream` run the CLI over a config.
- `DAMAGE` names one text per property that its declared type cannot hold.
- A `Place` is a config, its run and the read of what it delivered: base, a
  source window, a type-2 table, a drip, the event log and a stream.
- `stream_value` and `streamed` give the JSON value a stream carries for a
  text; `stream_object` parses a stream's line, its numbers digit for digit.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, cast

import duckdb

from _support.typed_world import DAY_NS, GADGET_IDS, write_typed_emit
from fabulexa_forge.cli import main
from fabulexa_forge.exporters.streaming.encoding import ExactNumber

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    Config = dict[str, object]
    Texts = dict[tuple[str, str, int], str]
    """(record, property, instant) -> the `history` text written there."""
    Values = dict[str, list[object]]
    """Each gadget's delivered values of one property, tape order: text or NULL,
    and in a stream the JSON value of the property's type (`stream_value`)."""


def write_world(dest: Path, texts: Texts) -> Path:
    """The typed world with `texts` written over its `history`."""
    return write_typed_emit(dest, presentation_id_type=None, history_texts=texts)


def write_bundle(root: Path, texts: Texts) -> Path:
    """The typed world with `texts` written over it, in a new directory."""
    bundle = root / "bundle"
    bundle.mkdir()
    return write_world(bundle, texts)


def execute(bundle: Path, *statements: str) -> None:
    """Run statements on a bundle's database."""
    with duckdb.connect(str(bundle / "run.duckdb")) as conn:
        for statement in statements:
            conn.execute(statement)


def retype(bundle: Path, table: str, column: str, sql_type: str) -> None:
    """Give one column another type, in the database and the sidecar; a cell the
    type cannot read is NULL."""
    execute(
        bundle,
        f'ALTER TABLE "{table}" ALTER "{column}" TYPE {sql_type}'
        f' USING TRY_CAST("{column}" AS {sql_type})',
    )
    sidecar_path = bundle / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    (entry,) = (
        entry
        for declared in sidecar["tables"]
        for entry in declared["columns"]
        if (declared["name"], entry["name"]) == (table, column)
    )
    entry["type"] = sql_type
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")


def run_export(bundle: Path, config: str, out: Path, *flags: str) -> int:
    """`fabulexa-forge export --fmt duckdb` of a config text into `out`;
    returns the exit code."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(config, encoding="utf-8")
    return main(
        ["export", str(bundle), str(config_path), str(out), "--fmt", "duckdb", *flags]
    )


def run_exports(
    runs: Sequence[tuple[str, ...]], bundle: Path, config: Config, out: Path
) -> int:
    """One `export` into `out` per flag tuple; the first failing exit code, or
    0."""
    codes = (run_export(bundle, json.dumps(config), out, *flags) for flags in runs)
    return next((code for code in codes if code != 0), 0)


run_one_shot = partial(run_exports, ((),))
"""One plain export."""


def run_stream(bundle: Path, config: Config, out: Path) -> int:
    """`stream --sink file` of a config into the directory `out`; the exit
    code."""
    config_path = out.with_suffix(".yaml")
    config_path.write_text(json.dumps(config), encoding="utf-8")
    out.mkdir()
    sink = ["--fmt", "jsonl", "--sink", "file", "--out", str(out), "--fast"]
    return main(["stream", str(bundle), str(config_path), *sink])


def text_rows(
    database: Path, table: str, columns: tuple[str, ...]
) -> list[tuple[str | None, ...]]:
    """`columns` of an exported table as DuckDB text, in the columns' order."""
    cells = ", ".join(f'CAST("{column}" AS VARCHAR)' for column in columns)
    with duckdb.connect(str(database), read_only=True) as conn:
        return conn.execute(f'SELECT {cells} FROM "{table}" ORDER BY ALL').fetchall()


# ---------------------------------------------------------------------------
# Unreadable texts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UnreadableText:
    """One gadget's unreadable text and another one the type cannot hold."""

    gadget: str
    text: str
    other_text: str


DAMAGE: dict[str, UnreadableText] = {
    "qty": UnreadableText("g0", "twelve", "dozen"),
    "price": UnreadableText("g1", "n/a", "free"),
    "due": UnreadableText("g2", "2024-13-45", "soon"),
    "tag": UnreadableText("g3", "not-a-uuid", "lost"),
    "ok": UnreadableText("g0", "maybe", "perhaps"),
    "big": UnreadableText("g1", "lots", "many"),
}
"""Property -> what its type cannot hold, and whose value it overwrites."""


# ---------------------------------------------------------------------------
# The configs
# ---------------------------------------------------------------------------


HORIZON = 12 * DAY_NS
"""A horizon between the change and the tape's end."""


WEEK_TWO = ("--from", "2024-01-08", "--to", "2024-01-15")
"""The window the change falls in, ending before the tape does."""


ELECTIONS: dict[str, dict[str, object]] = {
    "price": {"decimal": [10, 2]},
    "qty": {"instant": "timestamp"},
}
"""The election each property's type takes."""


DERIVED_ELECTIONS: dict[str, dict[str, object]] = {
    "price": {"decimal": {"from": "prop__price", "as": [10, 2]}},
    "qty": {"timestamp": {"source": "prop__qty", "as": "timestamp"}},
}
"""`ELECTIONS` in dimensional's spelling."""


def renders(props: Sequence[str]) -> dict[str, object]:
    """The `render` map electing every one of `props`, by column name."""
    return {f"prop__{prop}": ELECTIONS[prop] for prop in props}


def base_config(props: Sequence[str], *, elected: bool) -> Config:
    """Base at `HORIZON`."""
    base: dict[str, object] = {"slice_at": HORIZON}
    if elected:
        base["render"] = [{"table": "records__gadget", "render": renders(props)}]
    return {"title": "Test export", "mode": "base", "base": base}


def source_config(props: Sequence[str], *, elected: bool) -> Config:
    """A source state table `gadgets` and the event log `log`."""
    table: dict[str, object] = {"name": "gadgets", "kind": "gadget"}
    if elected:
        table["render"] = renders(props)
    return {
        "title": "Test export",
        "mode": "source",
        "incremental": {"period": "week"},
        "source": {
            "tables": [table],
            "events": {"name": "log", "sources": [{"kind": "gadget"}]},
        },
    }


def type2_config(props: Sequence[str], *, elected: bool) -> Config:
    """A type-2 dimension `dim_gadget` over `props`."""
    values = [
        {"name": prop, "derived": DERIVED_ELECTIONS[prop]}
        if elected
        else {"name": prop, "from": f"prop__{prop}"}
        for prop in props
    ]
    table = {
        "name": "dim_gadget",
        "role": "dim",
        "scd": "type2",
        "source": {"grain": "records", "kind": "gadget"},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "derived": {"scd_window": "valid_from"}},
            *values,
        ],
    }
    return {
        "title": "Test export",
        "mode": "dimensional",
        "incremental": {"period": "week"},
        "dimensional": {"tables": [table]},
    }


def stream_config(props: Sequence[str], *, elected: bool) -> Config:
    """A state-change stream `gadgets` carrying `props`."""
    stream: dict[str, object] = {
        "name": "gadgets",
        "kind": "gadget",
        "properties": list(props),
    }
    if elected:
        stream["render"] = {prop: ELECTIONS[prop] for prop in props}
    return {"content": "state-changes", "streams": [stream]}


# ---------------------------------------------------------------------------
# The delivered values
# ---------------------------------------------------------------------------


def grouped(pairs: Iterable[tuple[str, object]]) -> Values:
    """(gadget, value) pairs as each gadget's values, in order."""
    values: Values = defaultdict(list)
    for gadget, value in pairs:
        values[gadget].append(value)
    return dict(values)


def read_table(table: str, column: str, order: str, out: Path, prop: str) -> Values:
    """An exported table's `column` (`{}` standing for the property) as text,
    each gadget's rows by `order`."""
    with duckdb.connect(str(out), read_only=True) as conn:
        return grouped(
            conn.execute(
                f'SELECT "id", CAST("{column.format(prop)}" AS VARCHAR)'
                f' FROM "{table}" ORDER BY "id", "{order}"'
            ).fetchall()
        )


def read_log(out: Path, prop: str) -> Values:
    """Every new value the event log's `changes` gives the property."""
    with duckdb.connect(str(out), read_only=True) as conn:
        entries = conn.execute(
            'SELECT "item_id", "changes" FROM "log" ORDER BY "id"'
        ).fetchall()
    changes = [(gadget, json.loads(text)) for gadget, text in entries]
    return grouped((gadget, new[prop][1]) for gadget, new in changes if prop in new)


def stream_object(line: str | bytes) -> dict[str, Any]:
    """One stream line, every number an ExactNumber of its own token."""
    parsed = json.loads(line, parse_float=ExactNumber, parse_int=ExactNumber)
    return cast("dict[str, Any]", parsed)


_FROM_TEXT: dict[str, Callable[[str], object]] = {
    "qty": ExactNumber,
    "price": ExactNumber,
    "ok": json.loads,
}
"""Property -> the number or boolean a stream carries for its text; a stream
carries every other property, the HUGEINT too, as text."""


def stream_value(prop: str, text: str | None) -> object:
    """A property's readable value as a stream carries it (`stream_object`)."""
    return None if text is None else _FROM_TEXT.get(prop, str)(text)


def streamed(prop: str, values: Values) -> Values:
    """Text `values` as a stream carries them: JSON numbers and booleans by the
    property's type, the unreadable text of `DAMAGE` as itself."""
    unreadable = DAMAGE[prop].text
    return {
        gadget: [
            value
            if value == unreadable
            else stream_value(prop, cast("str | None", value))
            for value in shown
        ]
        for gadget, shown in values.items()
    }


def read_stream(out: Path, prop: str) -> Values:
    """The property in every after-image of the stream, as `stream_object`
    parses it."""
    (path,) = out.rglob("*.jsonl")
    images = [
        stream_object(line)["after"]
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    return grouped((image["record_id"], image[prop]) for image in images)


# ---------------------------------------------------------------------------
# The places
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """One way a property's values are delivered."""

    config: Callable[..., Config]
    """(properties, elected=) -> the config an author writes."""
    run: Callable[[Path, Config, Path], int]
    """(bundle, config, output) -> the exit code."""
    read: Callable[[Path, str], Values]
    """(output, property) -> the delivered values."""
    typed: bool
    """A column of the property's type: an unreadable text is NULL."""
    from_creation: bool
    """Shows the value from creation before the changed one."""
    closes: bool
    """Ends with the records cell where it disagrees with the last value."""

    def delivered(self, bundle: Path, prop: str, out: Path, *, elected: bool) -> Values:
        """The property's values from `bundle`, the run exiting 0."""
        assert self.run(bundle, self.config([prop], elected=elected), out) == 0
        return self.read(out, prop)

    def expected(
        self, prop: str, text: str, created: Sequence[str], changed: Sequence[str]
    ) -> Values:
        """What the place shows when the damaged gadget's value at the change
        is `text`, the others' values being `created` then `changed`: as text,
        which `streamed` turns into a stream's JSON values."""
        values: Values = {}
        for index, gadget in enumerate(GADGET_IDS):
            shown: list[object] = [created[index]] if self.from_creation else []
            if gadget == DAMAGE[prop].gadget:
                shown.append(None if self.typed else text)
                if self.closes:
                    shown.append(changed[index])
            else:
                shown.append(changed[index])
            values[gadget] = shown
        return values


BASE = Place(
    base_config,
    run_one_shot,
    partial(read_table, "gadget", "prop__{}", "id"),
    typed=True,
    from_creation=False,
    closes=False,
)


SOURCE_WINDOW = Place(
    source_config,
    partial(run_exports, (WEEK_TWO,)),
    partial(read_table, "gadgets", "{}", "id"),
    typed=True,
    from_creation=False,
    closes=False,
)


TYPE2 = Place(
    type2_config,
    run_one_shot,
    partial(read_table, "dim_gadget", "{}", "at"),
    typed=True,
    from_creation=True,
    closes=True,
)


DRIP_WINDOW = Place(
    type2_config,
    partial(run_exports, (("--next",), ("--next",))),
    partial(read_table, "dim_gadget", "{}", "at"),
    typed=True,
    from_creation=True,
    closes=False,
)


EVENT_LOG = Place(
    source_config,
    run_one_shot,
    read_log,
    typed=False,
    from_creation=True,
    closes=False,
)


STREAM = Place(
    stream_config,
    run_stream,
    read_stream,
    typed=False,
    from_creation=True,
    closes=True,
)
