"""The notices for a `history` value its property's type cannot hold, over the
typed world (`_support.typed_world`) and, for its collections, the bed world:
`history-value-uncastable` in every mode that reconstructs a tracked property
in a typed column, `stream-value-sent-as-text` in a stream.

Every count is checked against the delivered table, never against the
compile: the NULLs of the column, less those of records whose `history` value
is itself NULL or absent.

- Base at a horizon, a source window, type-1 and type-2 tables in a drip, a
  one-shot type-2 table, a history grain's `value` (read as the property's
  declared type, NULL where its text cannot be) and an `elapsed` ending at it
  or matched on it deliver one notice per column rendering an unreadable value, a value
  rendering (`decimal`, `value_map`, `timestamp`, `date_ref`, `elapsed`) as
  much as a plain column. So does a tier-2 ask.
- The count is of the rows the table holds: its selection, its duplicated
  records and its join's fan-out included.
- Places that read the records cells or show the text deliver none.
- The notices follow every `reference-unrenderable` one, in table then column
  order, and one scan of `history` per compile finds the properties.
- A stream delivers one notice per field with a value it sends as text, its
  count the delivered events that carry one, once per run or playback head; a
  conformant bundle takes the one scan and no count.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupted_marker import mark_bundle
from _support.edited_emit import execute_recounted
from _support.notices import RecordingNoticeSink, sent_as_text_counts
from _support.statements import record_statements
from _support.typed_places import (
    HORIZON,
    execute,
    run_export,
    run_stream,
)
from _support.typed_world import (
    CHANGED_AT,
    DAY_NS,
    GADGET_IDS,
    PRESENTATION_IDS,
    TRACKED_PROPERTIES,
    write_typed_emit,
)
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import (
    ExportConfig,
    SchemaDrift,
    StreamConfig,
    Target,
)
from fabulexa_forge.derivations import text_carried_properties, unreadable_properties
from fabulexa_forge.exporters.history_notice import (
    UncastableSite,
    report_uncastable_history_values,
)
from fabulexa_forge.exporters.streaming.engine import iter_stream_events
from fabulexa_forge.notices import HISTORY_VALUE_UNCASTABLE
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.playback.stream import open_stream_playback
from fabulexa_forge.reader.emit import open_emit

from ._corrupted_bundles import write_drifted_bundle

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from _support.typed_places import Config, Texts

    from fabulexa_forge.exporters.streaming.types import StreamEvent
    from fabulexa_forge.notices import Notice

    Row = dict[str, object]
    Delivered = list[tuple[str, str, int]]
    """(table, column, count) per notice, delivery order."""


# ---------------------------------------------------------------------------
# The damaged world
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HistoryDamage:
    """What one property's `history` holds from the change."""

    unreadable: tuple[str, ...]
    """The gadgets whose value is a text its type cannot hold."""
    null: str
    """The gadget whose value is NULL."""
    absent: str
    """The gadget with no value at all, the creation's included."""


DAMAGE: dict[str, HistoryDamage] = {
    "qty": HistoryDamage(("g0", "g3"), null="g1", absent="g2"),
    "price": HistoryDamage(("g2",), null="g0", absent="g1"),
    "due": HistoryDamage(("g1", "g2"), null="g3", absent="g0"),
    "tag": HistoryDamage(("g3",), null="g2", absent="g1"),
    "ok": HistoryDamage(("g0", "g1"), null="g2", absent="g3"),
    "big": HistoryDamage((), null="g1", absent="g0"),
}
"""Property -> its damage; `big` has NULLs and nothing unreadable."""


def write_world(bundle: Path, texts: Texts) -> Path:
    """The typed world with `texts` written over its `history`, in a new
    directory; its owners are keyed by a BIGINT."""
    bundle.mkdir()
    return write_typed_emit(bundle, presentation_id_type="BIGINT", history_texts=texts)


def duplicate_g0(bundle: Path) -> Path:
    """`bundle` with a second, equal records row of g0."""
    execute_recounted(
        bundle,
        "INSERT INTO records__gadget"
        " SELECT * FROM records__gadget WHERE record_id = 'g0'",
    )
    return bundle


_DAMAGED = pytest.mark.nonconformant_emit(
    checks={"C6", "C13"},
    reason="DAMAGE: history texts their types cannot hold are counted, and the NULL "
    "and absent values beside them are not",
)
"""The marker of a test over `damaged`."""

_UNREADABLE = pytest.mark.nonconformant_emit(
    checks={"C6"},
    reason="history texts their property's type cannot hold are what the notice counts",
)
"""The marker of a test whose emit breaks nothing but by unreadable texts."""

_UNREADABLE_COPY = pytest.mark.nonconformant_emit(
    checks={"C6", "C23"},
    reason="history texts their property's type cannot hold, of a record whose row is "
    "doubled, are what the notice counts",
)
"""`_UNREADABLE` where `duplicate_g0` doubled a record."""


@pytest.fixture
def damaged(tmp_path: Path) -> Path:
    """The typed world under `DAMAGE`."""
    bundle = write_world(
        tmp_path / "bundle",
        {
            (gadget, prop, CHANGED_AT): "no such value"
            for prop, damage in DAMAGE.items()
            for gadget in damage.unreadable
        },
    )
    edits = [
        statement
        for prop, damage in DAMAGE.items()
        for statement in (
            f"UPDATE history SET value = NULL WHERE property = '{prop}'"
            f" AND record_id = '{damage.null}' AND sim_time = {CHANGED_AT}",
            f"DELETE FROM history WHERE property = '{prop}'"
            f" AND record_id = '{damage.absent}'",
        )
    ]
    execute_recounted(bundle, *edits)
    return bundle


@pytest.fixture(scope="module")
def clean(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The conformant typed world."""
    return write_world(tmp_path_factory.mktemp("clean") / "bundle", {})


TWO_QTY: Texts = {
    ("g0", "qty", CHANGED_AT): "twelve",
    ("g1", "qty", CHANGED_AT): "lots",
}
"""`qty` unreadable on the two sold gadgets."""


@pytest.fixture
def two_qty(tmp_path: Path) -> Path:
    """The typed world under `TWO_QTY`."""
    return write_world(tmp_path / "bundle", TWO_QTY)


# ---------------------------------------------------------------------------
# The exports
# ---------------------------------------------------------------------------

ONE_SHOT: tuple[tuple[str, ...], ...] = ((),)
"""One plain export."""

TWO_WEEKS = (("--next",), ("--next",))
"""A drip up to the end of the week the change falls in."""

DRAINED = (*TWO_WEEKS, ("--next",))
"""A drip up to the tape's end."""


def base_config(slice_at: int | None) -> Config:
    """Base with the gadget's table and `qty` renamed and `price` elected."""
    base: Config = {
        "rename": [
            {
                "table": "records__gadget",
                "name": "widgets",
                "columns": {"prop__qty": "quantity"},
            }
        ],
        "render": [
            {
                "table": "records__gadget",
                "render": {"prop__price": {"decimal": [10, 2]}},
            }
        ],
    }
    if slice_at is not None:
        base["slice_at"] = slice_at
    return {"title": "Test export", "mode": "base", "base": base}


BASE_COLUMNS = {
    "quantity": "qty",
    **{f"prop__{prop}": prop for prop in DAMAGE if prop != "qty"},
}
"""`widgets`' typed tracked columns, output order, each with its property."""


def source_config(tables: Sequence[Config]) -> Config:
    """Source state tables over the gadget, and the event log."""
    return {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [{"kind": "gadget", **table} for table in tables],
            "events": {"name": "log", "sources": [{"kind": "gadget"}]},
        },
    }


SOURCE = source_config(
    [
        {
            "name": "gadgets",
            "rename": {"prop__qty": "quantity"},
            "render": {"prop__price": {"decimal": [10, 2]}},
        }
    ]
)

SOURCE_COLUMNS = {"quantity": "qty", **{p: p for p in DAMAGE if p != "qty"}}
"""`gadgets`' typed tracked columns, output order, each with its property."""

_ALL_QTY = (*TRACKED_PROPERTIES["qty"].created, *TRACKED_PROPERTIES["qty"].changed)

RENDERINGS: list[tuple[str, str, Config]] = [
    *((prop, prop, {"from": f"prop__{prop}"}) for prop in DAMAGE),
    (
        "price_2dp",
        "price",
        {"derived": {"decimal": {"from": "prop__price", "as": [10, 2]}}},
    ),
    (
        "size",
        "qty",
        {
            "derived": {
                "value_map": {"from": "prop__qty", "map": dict.fromkeys(_ALL_QTY, "s")}
            }
        },
    ),
    ("instant", "qty", {"derived": {"timestamp": {"source": "prop__qty"}}}),
    ("day_key", "qty", {"date_ref": {"source": "prop__qty"}}),
]
"""(output column, its property, its declaration): a plain column per
property, then every rendering both table types take."""

ELAPSED: tuple[str, str, Config] = (
    "took",
    "qty",
    {
        "derived": {
            "elapsed": {
                "correlate_on": "record_id",
                "other_where": {"record_id": list(GADGET_IDS)},
                "start_source": "created_sim_time",
                "end_source": "prop__qty",
                "unit": "seconds",
            }
        }
    },
)
"""An `elapsed` ending at the tracked `qty`."""


def rendered_columns(
    renderings: Sequence[tuple[str, str, Config]],
) -> list[Config]:
    """The column declarations of `renderings`."""
    return [{"name": name, **decl} for name, _, decl in renderings]


def records_table(
    name: str, scd: str, columns: Sequence[Config], **selection: object
) -> Config:
    """A records dimension over the gadget with `columns` after its key, its
    source narrowed by `selection` (`where`, `state`)."""
    valid_from = {"name": "valid_from", "derived": {"scd_window": "valid_from"}}
    type2 = scd == "type2"
    return {
        "name": name,
        "role": "dim",
        "scd": scd,
        "source": {"grain": "records", "kind": "gadget", **selection},
        "key": ["id", "valid_from"] if type2 else ["id"],
        "columns": [
            {"name": "id", "from": "record_id"},
            *([valid_from] if type2 else []),
            *columns,
        ],
    }


def dimensional_config(tables: Sequence[Config]) -> Config:
    """A dimensional export of `tables` with a generated calendar."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "date_dimension": {"from": "2024-01-01", "to": "2024-12-31"},
        "dimensional": {"tables": list(tables)},
    }


TYPE1_RENDERINGS = [*RENDERINGS, ELAPSED]

TYPE1 = dimensional_config(
    [records_table("dim_gadget", "type1", rendered_columns(TYPE1_RENDERINGS))]
)

TYPE2 = dimensional_config(
    [records_table("dim_gadget", "type2", rendered_columns(RENDERINGS))]
)


def elapsed_fact(
    grain: str,
    start: str,
    end: str,
    correlate_on: str = "record_id",
    **selection: object,
) -> Config:
    """A fact over the `qty` history carrying its `value` and an `elapsed`
    from `start` to `end`, its rows matched on `correlate_on`."""
    elapsed = {
        "correlate_on": correlate_on,
        "other_where": {"property": "qty"},
        "start_source": start,
        "end_source": end,
        "unit": "seconds",
    }
    return {
        "name": "fact",
        "role": "fact",
        "source": {"grain": grain, "kind": "gadget", "property": "qty", **selection},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "value", "from": "value"},
            {"name": "took", "derived": {"elapsed": elapsed}},
        ],
    }


def dripped(config: Config) -> Config:
    """`config` exported one week at a time."""
    return {**config, "incremental": {"period": "week"}}


def export(
    bundle: Path,
    config: Config,
    out: Path,
    runs: Sequence[tuple[str, ...]],
    capsys: pytest.CaptureFixture[str],
) -> list[str]:
    """Export into `out` once per flag tuple of `runs`, each exiting 0.

    Returns:
        The last run's stderr lines.
    """
    for flags in runs:
        capsys.readouterr()
        assert run_export(bundle, json.dumps(config), out, *flags) == 0
    return capsys.readouterr().err.splitlines()


_NOTICE = re.compile(
    r"(?:notice: )?table '(\w+)' column '(\w+)': (\d+) reconstructed value\(s\) of"
    r" \w+\.\w+ are not a \w+, so they render NULL\. .+"
)


def delivered_notices(lines: Sequence[str]) -> Delivered:
    """The `history-value-uncastable` notices among `lines`."""
    matches = [match for line in lines if (match := _NOTICE.fullmatch(line))]
    return [(match[1], match[2], int(match[3])) for match in matches]


def shaped_state(
    bundle: Path, config: Config, at_sim_time: int, table: str
) -> tuple[list[Row], list[Notice]]:
    """A tier-2 `state(T)` ask: one table's rows, and the notices the ask
    (not the open) delivered."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        head = open_shaped_playback(
            emit, ExportConfig.model_validate(config), anchor, sink
        )
        opened = len(sink.notices)
        tables = {t.name: t.table.to_pylist() for t in head.state(at_sim_time)}
    return tables[table], sink.notices[opened:]


def read_rows(out: Path, table: str) -> list[Row]:
    """Every row of a delivered table."""
    with duckdb.connect(str(out), read_only=True) as conn:
        cursor = conn.execute(f'SELECT * FROM "{table}"')
        names = [column[0] for column in cursor.description or ()]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def unexplained_nulls(rows: Sequence[Row], column: str, prop: str) -> int:
    """A column's NULLs, less those of the records whose `history` value of
    the property is NULL or absent under `DAMAGE`."""
    nulls = [row["id"] for row in rows if row[column] is None]
    damage = DAMAGE[prop]
    explained = [gadget for gadget in nulls if gadget in (damage.null, damage.absent)]
    assert explained, f"{column}: the world's NULL and absent values show nowhere"
    return len(nulls) - len(explained)


def expected_notices(table: str, columns: Mapping[str, str]) -> Delivered:
    """One notice per column whose property has unreadable values under
    `DAMAGE`, counting one row per such gadget."""
    return [
        (table, column, len(DAMAGE[prop].unreadable))
        for column, prop in columns.items()
        if DAMAGE[prop].unreadable
    ]


# ---------------------------------------------------------------------------
# The count is the delivered table's NULLs
# ---------------------------------------------------------------------------

_RECORDS_CASES = [
    pytest.param(
        base_config(HORIZON), ONE_SHOT, "widgets", BASE_COLUMNS, id="base-horizon"
    ),
    pytest.param(
        dripped(base_config(None)), TWO_WEEKS, "widgets", BASE_COLUMNS, id="base-drip"
    ),
    pytest.param(
        dripped(SOURCE), TWO_WEEKS, "gadgets", SOURCE_COLUMNS, id="source-drip"
    ),
    pytest.param(
        dripped(TYPE1),
        TWO_WEEKS,
        "dim_gadget",
        {name: prop for name, prop, _ in TYPE1_RENDERINGS},
        id="type1-drip",
    ),
    pytest.param(
        TYPE2,
        ONE_SHOT,
        "dim_gadget",
        {name: prop for name, prop, _ in RENDERINGS},
        id="type2",
    ),
    pytest.param(
        dripped(TYPE2),
        TWO_WEEKS,
        "dim_gadget",
        {name: prop for name, prop, _ in RENDERINGS},
        id="type2-drip",
    ),
    pytest.param(
        dripped(TYPE2),
        DRAINED,
        "dim_gadget",
        {name: prop for name, prop, _ in RENDERINGS},
        id="type2-drained",
    ),
]
"""(config, runs, table, its columns in output order -> their property)."""


@_DAMAGED
@pytest.mark.parametrize(("config", "runs", "table", "columns"), _RECORDS_CASES)
def test_count_is_the_nulls_of_the_delivered_column(
    damaged: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: Config,
    runs: Sequence[tuple[str, ...]],
    table: str,
    columns: dict[str, str],
) -> None:
    """One notice per column, output order, its count the NULLs no NULL or
    absent `history` value explains; none for `big`, whose NULLs all are."""
    out = tmp_path / "out"

    notices = delivered_notices(export(damaged, config, out, runs, capsys))

    rows = read_rows(out, table)
    found = [
        (table, column, unexplained_nulls(rows, column, prop))
        for column, prop in columns.items()
    ]
    assert notices == [notice for notice in found if notice[2]]
    assert notices == expected_notices(table, columns)


@_DAMAGED
@pytest.mark.parametrize(
    ("config", "table", "columns"),
    [
        pytest.param(SOURCE, "gadgets", SOURCE_COLUMNS, id="source"),
        pytest.param(
            TYPE1,
            "dim_gadget",
            {name: prop for name, prop, _ in TYPE1_RENDERINGS},
            id="type1",
        ),
        pytest.param(
            TYPE2,
            "dim_gadget",
            {name: prop for name, prop, _ in RENDERINGS},
            id="type2",
        ),
    ],
)
def test_tier2_state_counts_the_nulls_of_its_answer(
    damaged: Path, config: Config, table: str, columns: dict[str, str]
) -> None:
    """A `state(T)` ask below the tape's end delivers each column's notice
    once, counting the rows it answers."""
    rows, notices = shaped_state(damaged, config, HORIZON, table)

    delivered = delivered_notices([notice.message for notice in notices])
    found = [
        (table, column, unexplained_nulls(rows, column, prop))
        for column, prop in columns.items()
    ]
    assert delivered == [notice for notice in found if notice[2]]
    assert delivered == expected_notices(table, columns)


@_DAMAGED
@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_elapsed_to_a_history_value_counts_its_unreadable_ends(
    damaged: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], grain: str
) -> None:
    """An `elapsed` ending at `value` counts the rows whose own value cannot
    be read, by the text behind the typed `value`; the carried `value` is
    NULL on those rows and counts them too."""
    config = dimensional_config([elapsed_fact(grain, "sim_time", "value")])
    out = tmp_path / "out"

    notices = delivered_notices(export(damaged, config, out, ONE_SHOT, capsys))

    rows = read_rows(out, "fact")
    damage = DAMAGE["qty"]
    nulls = sorted((row["id"], row["at"]) for row in rows if row["value"] is None)
    assert nulls == sorted(
        (gadget, CHANGED_AT) for gadget in (*damage.unreadable, damage.null)
    )
    assert [(row["id"], row["at"]) for row in rows if row["took"] is None] == [
        (row["id"], row["at"]) for row in rows if row["value"] is None
    ]
    assert notices == [("fact", "value", 2), ("fact", "took", 2)]


@_DAMAGED
@pytest.mark.parametrize("end", ["sim_time", "value"])
@pytest.mark.parametrize("grain", ["history_point", "history_interval"])
def test_elapsed_matched_on_a_history_value_counts_its_unreadable_values(
    damaged: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    grain: str,
    end: str,
) -> None:
    """An `elapsed` correlated on `value` is NULL where the row's own value
    cannot be read, and counts that row once, whatever it ends at."""
    fact = elapsed_fact(grain, "sim_time", end, correlate_on="value")
    out = tmp_path / "out"

    lines = export(damaged, dimensional_config([fact]), out, ONE_SHOT, capsys)

    rows = read_rows(out, "fact")
    damage = DAMAGE["qty"]
    assert sorted((row["id"], row["at"]) for row in rows if row["took"] is None) == (
        sorted((gadget, CHANGED_AT) for gadget in (*damage.unreadable, damage.null))
    )
    assert delivered_notices(lines) == [("fact", "value", 2), ("fact", "took", 2)]


@_DAMAGED
def test_elapsed_from_a_history_value_draws_none(
    damaged: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unreadable start is skipped for an earlier readable one: g0 and g3
    show no NULL `took`, and no notice counts them; only the carried `value`,
    NULL where its text cannot be read, draws its notice."""
    config = dimensional_config([elapsed_fact("history_point", "value", "sim_time")])
    out = tmp_path / "out"

    lines = export(damaged, config, out, ONE_SHOT, capsys)

    rows = read_rows(out, "fact")
    assert all(row["took"] is not None for row in rows)
    damage = DAMAGE["qty"]
    assert sorted((row["id"], row["at"]) for row in rows if row["value"] is None) == (
        sorted((gadget, CHANGED_AT) for gadget in (*damage.unreadable, damage.null))
    )
    assert delivered_notices(lines) == [("fact", "value", 2)]


# ---------------------------------------------------------------------------
# The rows the table holds
# ---------------------------------------------------------------------------

_QTY: list[Config] = [{"name": "qty", "from": "prop__qty"}]


def source_selected(**selection: object) -> tuple[Config, Sequence[tuple[str, ...]]]:
    """A selected source table in the change's week, with its runs."""
    return dripped(source_config([{"name": "t", **selection}])), TWO_WEEKS


def type1_selected(**selection: object) -> tuple[Config, Sequence[tuple[str, ...]]]:
    """A selected type-1 table in the change's week, with its runs."""
    table = records_table("t", "type1", _QTY, **selection)
    return dripped(dimensional_config([table])), TWO_WEEKS


def type2_selected(**selection: object) -> tuple[Config, Sequence[tuple[str, ...]]]:
    """A selected type-2 table, with its runs."""
    table = records_table("t", "type2", _QTY, **selection)
    return dimensional_config([table]), ONE_SHOT


_MADE_G2_G3 = {"prop__made": ["2024-03-01", None]}
_BATCH_G0_G2 = {"prop__batch": "abcdef00-0000-4000-8000-000000000001"}


@_UNREADABLE
@pytest.mark.parametrize(
    "selected",
    [
        pytest.param(source_selected, id="source"),
        pytest.param(type1_selected, id="type1"),
        pytest.param(type2_selected, id="type2"),
    ],
)
@pytest.mark.parametrize(
    ("selection", "gadgets", "count"),
    [
        pytest.param({"where": _MADE_G2_G3}, {"g2", "g3"}, 0, id="where-none"),
        pytest.param({"where": _BATCH_G0_G2}, {"g0", "g2"}, 1, id="where-one"),
        pytest.param({"state": {"sale": ["listed"]}}, {"g2", "g3"}, 0, id="state-none"),
        pytest.param({"state": {"sale": ["sold"]}}, {"g0", "g1"}, 2, id="state-both"),
    ],
)
def test_count_is_of_the_rows_the_selection_keeps(
    two_qty: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    selected: Callable[..., tuple[Config, Sequence[tuple[str, ...]]]],
    selection: Config,
    gadgets: set[str],
    count: int,
) -> None:
    """A selection leaving g0 and g1 out draws no notice; one keeping them
    counts only those it keeps."""
    config, runs = selected(**selection)
    out = tmp_path / "out"

    notices = delivered_notices(export(two_qty, config, out, runs, capsys))

    rows = read_rows(out, "t")
    assert {row["id"] for row in rows} == gadgets
    assert sum(row["qty"] is None for row in rows) == count
    assert notices == ([("t", "qty", count)] if count else [])


@_UNREADABLE
def test_history_fact_whose_selection_leaves_the_rows_out_draws_none(
    two_qty: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A history grain's `where` over `value` keeps the two creations only, read
    as BIGINTs, so neither unreadable row is counted and the typed `value`
    draws no notice."""
    fact = elapsed_fact(
        "history_point", "sim_time", "value", where={"value": ["5", "6"]}
    )
    out = tmp_path / "out"

    lines = export(two_qty, dimensional_config([fact]), out, ONE_SHOT, capsys)

    values = [(row["id"], row["value"]) for row in read_rows(out, "fact")]
    assert values == [("g0", 5), ("g1", 6)]
    assert delivered_notices(lines) == []


@_UNREADABLE_COPY
@pytest.mark.parametrize(
    ("config", "runs", "table", "column"),
    [
        pytest.param(
            base_config(HORIZON), ONE_SHOT, "widgets", "quantity", id="base-horizon"
        ),
        pytest.param(
            dripped(SOURCE),
            (("--from", "2024-01-08", "--to", "2024-01-15"),),
            "gadgets",
            "quantity",
            id="source-window",
        ),
        pytest.param(TYPE2, ONE_SHOT, "dim_gadget", "qty", id="type2"),
        pytest.param(dripped(TYPE2), TWO_WEEKS, "dim_gadget", "qty", id="type2-drip"),
    ],
)
def test_duplicated_record_counts_both_rows(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: Config,
    runs: Sequence[tuple[str, ...]],
    table: str,
    column: str,
) -> None:
    """g0's two records rows each render the NULL: three with g1's."""
    bundle = duplicate_g0(write_world(tmp_path / "bundle", TWO_QTY))
    out = tmp_path / "out"

    notices = delivered_notices(export(bundle, config, out, runs, capsys))

    nulls = sorted(str(r["id"]) for r in read_rows(out, table) if r[column] is None)
    assert nulls == ["g0", "g0", "g1"]
    assert (table, column, len(nulls)) in notices


@_UNREADABLE_COPY
def test_duplicated_record_counts_both_rows_of_a_type1_answer(tmp_path: Path) -> None:
    """The same in a `state(T)` ask's type-1 table."""
    bundle = duplicate_g0(write_world(tmp_path / "bundle", TWO_QTY))
    config = dimensional_config([records_table("t", "type1", _QTY)])

    rows, notices = shaped_state(bundle, config, HORIZON, "t")

    assert sorted(str(r["id"]) for r in rows if r["qty"] is None) == ["g0", "g0", "g1"]
    assert delivered_notices([n.message for n in notices]) == [("t", "qty", 3)]


# ---------------------------------------------------------------------------
# The bed world: a join's fan-out, a selection that matches no row, the text
# ---------------------------------------------------------------------------


def team_table(name: str, scd: str, columns: Sequence[Config]) -> Config:
    """A dimension over the bed world's team showing its `headcount`."""
    version: list[Config] = (
        [{"name": "valid_from", "derived": {"scd_window": "valid_from"}}]
        if scd == "type2"
        else []
    )
    return {
        "name": name,
        "role": "dim",
        "scd": scd,
        "source": {"grain": "records", "kind": "team"},
        "key": ["id", *(["valid_from"] if version else [])],
        "columns": [
            {"name": "id", "from": "record_id"},
            *version,
            {"name": "headcount", "from": "prop__headcount"},
            *columns,
        ],
    }


def unreadable_headcounts(bundle: Path) -> None:
    """Write text over the teams' `headcount` from day 2, two rows."""
    execute(
        bundle,
        "UPDATE history SET value = 'many' WHERE kind = 'team'"
        f" AND property = 'headcount' AND sim_time = {2 * DAY}",
    )


@_UNREADABLE
def test_join_fan_out_counts_every_row(tmp_path: Path) -> None:
    """t002 held two staff, so its row is delivered twice: with t001's, three
    rows render the NULL and the notice counts three."""
    build_recipe_emit(tmp_path)
    unreadable_headcounts(tmp_path)
    execute(
        tmp_path,
        "UPDATE membership__team__capacity__holders SET member__subject__id = 's002'"
        " WHERE record_id = 't002' AND join_index = 0",
    )
    holder = {
        "name": "staff_key",
        "fk": {
            "to": "dim_staff",
            "via": "membership",
            "property": "capacity__holders",
        },
    }
    staff = {
        "name": "dim_staff",
        "role": "dim",
        "scd": "type1",
        "source": {"grain": "records", "kind": "staff"},
        "key": ["staff_key"],
        "columns": [{"name": "staff_key", "from": "record_id"}],
    }
    team = team_table("held", "type1", [holder])
    config: Config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [staff, team]},
    }

    rows, notices = shaped_state(tmp_path, config, 3 * DAY - 1, "held")

    assert [(row["id"], row["headcount"]) for row in rows] == [
        ("t001", None),
        ("t002", None),
        ("t002", None),
    ]
    assert delivered_notices([n.message for n in notices]) == [("held", "headcount", 3)]


@pytest.mark.parametrize("mode", ["source", "type1", "type2"])
def test_selection_over_an_absent_column_draws_none(tmp_path: Path, mode: str) -> None:
    """On a marked bundle a `where` over a dropped column keeps no row, so
    there is no NULL to count."""
    clean = tmp_path / "clean"
    clean.mkdir()
    build_recipe_emit(clean)
    drift = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__team"),
        drop=["prop__team_type"],
    )
    bundle = write_drifted_bundle(clean, drift, tmp_path / "bundle")
    unreadable_headcounts(bundle)
    where = {"prop__team_type": "surgical"}
    if mode == "source":
        config: Config = {
            "title": "Test export",
            "mode": "source",
            "source": {"tables": [{"name": "t", "kind": "team", "where": where}]},
        }
    else:
        table = team_table("t", mode, [])
        table["source"] = {"grain": "records", "kind": "team", "where": where}
        config = {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [table]},
        }

    rows, notices = shaped_state(bundle, config, 3 * DAY - 1, "t")

    assert rows == []
    assert delivered_notices([n.message for n in notices]) == []


@_UNREADABLE
def test_text_reaches_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The whole notice, as the CLI prints it."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    build_recipe_emit(bundle)
    unreadable_headcounts(bundle)
    config: Config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [team_table("dim_team", "type2", [])]},
    }

    lines = export(bundle, config, tmp_path / "out", ONE_SHOT, capsys)

    assert [line for line in lines if "headcount" in line] == [
        "notice: table 'dim_team' column 'headcount': 2 reconstructed value(s) of"
        " team.headcount are not a BIGINT, so they render NULL. The event log and"
        " a stream carry the text"
    ]


# ---------------------------------------------------------------------------
# Where there is none
# ---------------------------------------------------------------------------


@_DAMAGED
@pytest.mark.parametrize(
    ("config", "runs"),
    [
        pytest.param(base_config(None), ONE_SHOT, id="base"),
        pytest.param(dripped(base_config(None)), DRAINED, id="base-drained"),
        pytest.param(SOURCE, ONE_SHOT, id="source"),
        pytest.param(dripped(SOURCE), DRAINED, id="source-drained"),
        pytest.param(TYPE1, ONE_SHOT, id="type1"),
        pytest.param(dripped(TYPE1), DRAINED, id="type1-drained"),
    ],
)
def test_tables_reading_the_records_cells_draw_none(
    damaged: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: Config,
    runs: Sequence[tuple[str, ...]],
) -> None:
    """At the tape's end base, a source state table and a type-1 table show
    the cells, the unreadable texts' included."""
    lines = export(damaged, config, tmp_path / "out", runs, capsys)

    assert delivered_notices(lines) == []


@pytest.mark.parametrize(("config", "runs", "table", "columns"), _RECORDS_CASES)
def test_clean_world_draws_none(
    clean: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: Config,
    runs: Sequence[tuple[str, ...]],
    table: str,
    columns: dict[str, str],
) -> None:
    """A conformant bundle shows no NULL in any of the columns, and no
    notice."""
    out = tmp_path / "out"

    lines = export(clean, config, out, runs, capsys)

    rows = read_rows(out, table)
    assert all(row[column] is not None for row in rows for column in columns)
    assert delivered_notices(lines) == []


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------


@_UNREADABLE
@pytest.mark.parametrize(
    ("config", "table", "column"),
    [
        pytest.param(base_config(None), "widgets", "quantity", id="base"),
        pytest.param(SOURCE, "gadgets", "quantity", id="source"),
        pytest.param(
            dimensional_config([records_table("t", "type1", _QTY)]),
            "t",
            "qty",
            id="type1",
        ),
        pytest.param(
            dimensional_config([records_table("t", "type2", _QTY)]),
            "t",
            "qty",
            id="type2",
        ),
    ],
)
def test_window_counts_its_end_horizon_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: Config,
    table: str,
    column: str,
) -> None:
    """g0 unreadable since day 3 is in force at both horizons of the second
    week, g1 since the change only at its end: one notice counting both."""
    texts: Texts = {("g0", "qty", 3 * DAY_NS): "twelve", **TWO_QTY}
    bundle = write_world(tmp_path / "bundle", texts)
    execute_recounted(
        bundle,
        "DELETE FROM history WHERE property = 'qty' AND record_id = 'g0'"
        f" AND sim_time = {CHANGED_AT}",
    )
    out, drip = tmp_path / "out", dripped(config)

    first = delivered_notices(export(bundle, drip, out, (("--next",),), capsys))
    second = delivered_notices(export(bundle, drip, out, (("--next",),), capsys))

    assert first == [(table, column, 1)]
    assert second == [(table, column, 2)]
    assert sum(row[column] is None for row in read_rows(out, table)) == 2


# ---------------------------------------------------------------------------
# Order
# ---------------------------------------------------------------------------

_OWNER_KEY: Config = {
    "name": "owner_key",
    "fk": {"to": "dim_owner", "via": "reference", "path": ["prop__owner"]},
}

_DIM_OWNER: Config = {
    "name": "dim_owner",
    "role": "dim",
    "scd": "type1",
    "source": {"grain": "records", "kind": "owner"},
    "key": ["key"],
    "columns": [{"name": "key", "from": "presentation_id"}],
}


@_UNREADABLE
@pytest.mark.parametrize(
    ("config", "runs", "references", "values"),
    [
        pytest.param(
            base_config(HORIZON),
            ONE_SHOT,
            [("widgets", "prop__owner"), ("widgets", "owner_key")],
            [("widgets", c) for c in ("quantity", "prop__price", "prop__due")],
            id="base",
        ),
        pytest.param(
            dripped(source_config([{"name": "zeta"}, {"name": "alpha"}])),
            TWO_WEEKS,
            [("zeta", "owner"), ("alpha", "owner")],
            [(t, c) for t in ("zeta", "alpha") for c in ("qty", "price", "due")],
            id="source",
        ),
        pytest.param(
            dripped(
                dimensional_config(
                    [
                        _DIM_OWNER,
                        records_table(
                            "zeta",
                            "type1",
                            [
                                *_QTY,
                                _OWNER_KEY,
                                {"name": "due", "from": "prop__due"},
                            ],
                        ),
                        records_table(
                            "alpha",
                            "type1",
                            [{"name": "price", "from": "prop__price"}, _OWNER_KEY],
                        ),
                    ]
                )
            ),
            TWO_WEEKS,
            [("zeta", "owner_key"), ("alpha", "owner_key")],
            [("zeta", "qty"), ("zeta", "due"), ("alpha", "price")],
            id="dimensional",
        ),
    ],
)
def test_notices_follow_every_reference_notice_in_table_then_column_order(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: Config,
    runs: Sequence[tuple[str, ...]],
    references: list[tuple[str, str]],
    values: list[tuple[str, str]],
) -> None:
    """With an owner no row holds and three unreadable properties, the
    reference notices come first, then the value ones in declared order."""
    assert "own99" not in PRESENTATION_IDS["BIGINT"]
    bundle = write_world(
        tmp_path / "bundle",
        {
            ("g0", "owner", CHANGED_AT): "own99",
            **{("g0", prop, CHANGED_AT): "none" for prop in ("qty", "price", "due")},
        },
    )
    keyed = {**config, "keys": {"owner": "presentation_id"}}

    lines = export(bundle, keyed, tmp_path / "out", runs, capsys)

    site = re.compile(
        r"notice: table '(\w+)' column '(\w+)': \d+ (reference|reconstructed value)\(s"
    )
    ordered = [(m[3], (m[1], m[2])) for line in lines if (m := site.match(line))]
    assert ordered == [
        *(("reference", reference) for reference in references),
        *(("reconstructed value", value) for value in values),
    ]


# ---------------------------------------------------------------------------
# What the report runs
# ---------------------------------------------------------------------------


@pytest.fixture
def statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every statement `Emit.query` runs, in order."""
    return record_statements(monkeypatch)


@_DAMAGED
@pytest.mark.parametrize(
    ("config", "flags", "scans"),
    [
        pytest.param(base_config(HORIZON), (), 1, id="base-horizon"),
        pytest.param(dripped(SOURCE), ("--next",), 1, id="source-window"),
        pytest.param(dripped(TYPE1), ("--next",), 1, id="type1-window"),
        pytest.param(TYPE2, (), 1, id="type2"),
        pytest.param(dripped(TYPE2), ("--next",), 1, id="type2-window"),
        pytest.param(base_config(None), (), 0, id="base-tape-end"),
        pytest.param(SOURCE, (), 0, id="source-tape-end"),
        pytest.param(TYPE1, (), 0, id="type1-tape-end"),
        pytest.param(
            dimensional_config([elapsed_fact("history_point", "value", "sim_time")]),
            (),
            1,
            id="history-value",
        ),
    ],
)
def test_one_scan_per_compile_with_a_site(
    damaged: Path,
    tmp_path: Path,
    statements: list[str],
    config: Config,
    flags: tuple[str, ...],
    scans: int,
) -> None:
    """A compile reconstructing a typed property scans `history` once however
    many columns it has; one that reconstructs none never does."""
    with open_emit(damaged) as emit:
        unreadable_properties(emit, "trunk")
    (scan,) = statements
    statements.clear()

    assert run_export(damaged, json.dumps(config), tmp_path / "out", *flags) == 0

    assert statements.count(scan) == scans


def qty_site(column: str, prop: str, count_parts: tuple[str, ...]) -> UncastableSite:
    """A site of table `t` over one gadget property."""
    return UncastableSite(
        table="t",
        column=column,
        kind="gadget",
        property_name=prop,
        read_as="BIGINT",
        column_dropped=False,
        count_parts=count_parts,
    )


@_UNREADABLE
def test_report_counts_only_the_unreadable_properties(
    two_qty: Path, statements: list[str]
) -> None:
    """A site over a readable property is never counted; a table's parts are
    summed, and a zero delivers nothing."""
    sink = RecordingNoticeSink()
    sites = [
        qty_site("readable", "price", ("SELECT 7",)),
        qty_site("parts", "qty", ("SELECT 1", "SELECT 2")),
        qty_site("none", "qty", ("SELECT 0",)),
    ]

    with open_emit(two_qty) as emit:
        report_uncastable_history_values(emit, "trunk", sites, sink)

    assert statements[1:] == ["SELECT 1", "SELECT 2", "SELECT 0"]
    assert [notice.code for notice in sink.notices] == [HISTORY_VALUE_UNCASTABLE]
    assert delivered_notices([n.message for n in sink.notices]) == [("t", "parts", 3)]


# ---------------------------------------------------------------------------
# A stream: the values it sends as text
# ---------------------------------------------------------------------------

_TYPED_FIELDS = ("qty", "price", "due", "ok")
"""The properties a stream holds to their type: a number, a date or a boolean."""

_DUE_DATES = {*TRACKED_PROPERTIES["due"].created, *TRACKED_PROPERTIES["due"].changed}
"""Every `due` of the world, which a stream prints as DuckDB does."""

_DAY_15 = 15 * DAY_NS

UNTIDY: Texts = {
    ("g0", "qty", 0): "abc",
    ("g0", "qty", CHANGED_AT): "12,345",
    ("g1", "qty", CHANGED_AT): " 7",
    ("g2", "price", CHANGED_AT): " 7",
    ("g3", "price", CHANGED_AT): "n/a",
    ("g3", "ok", CHANGED_AT): "TRUE",
    ("g0", "big", CHANGED_AT): "lots",
    ("g1", "due", CHANGED_AT): "soon",
}
"""Texts that are not their type's own; a stream carries `big` as text
whatever it is."""


_TEXT_COUNT = 'COUNT(*) FILTER (WHERE "_site0")'
"""Present in the statement that counts a stream's events carrying a text."""


def gadget_stream(**options: object) -> StreamConfig:
    """One stream `gadgets` of every tracked scalar, with `options`."""
    stream: Config = {
        "name": "gadgets",
        "kind": "gadget",
        "properties": list(TRACKED_PROPERTIES),
        **options,
    }
    return StreamConfig.model_validate(
        {"content": "state-changes", "streams": [stream]}
    )


def played(bundle: Path, config: StreamConfig) -> tuple[list[StreamEvent], Delivered]:
    """Every event of the stream over `bundle` and its text notices."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        events = list(iter_stream_events(emit, config, anchor, sink))
    return events, sent_as_text_counts(sink.notices)


def is_raw_text(field: str, value: object) -> bool:
    """Whether a typed field's value is a text its type does not write: any
    string, or in `due`, itself a string, one that is no date of the world."""
    return isinstance(value, str) and (field != "due" or value not in _DUE_DATES)


def texts_carried(
    events: Sequence[StreamEvent], fields: Sequence[str] = _TYPED_FIELDS
) -> Delivered:
    """(stream, field, events whose after-image carries such a text there) per
    typed field that has some."""
    counts = [
        (
            "gadgets",
            field,
            sum(
                is_raw_text(field, event.after[field])
                for event in events
                if event.after
            ),
        )
        for field in fields
    ]
    return [count for count in counts if count[2]]


@_UNREADABLE
@pytest.mark.parametrize(
    ("marked", "options", "expected"),
    [
        pytest.param(True, {}, {"qty": 3, "price": 2, "due": 1, "ok": 1}, id="marked"),
        pytest.param(False, {}, {"qty": 2, "price": 1, "due": 1}, id="unmarked"),
        pytest.param(
            True,
            {"render": {"price": {"decimal": [10, 2]}}},
            {"qty": 3, "price": 1, "due": 1, "ok": 1},
            id="decimal",
        ),
        pytest.param(
            True,
            {"where": _BATCH_G0_G2},
            {"qty": 2, "price": 1},
            id="where",
        ),
    ],
)
def test_stream_counts_the_events_that_carry_a_text(
    tmp_path: Path, marked: bool, options: Config, expected: dict[str, int]
) -> None:
    """One notice per field, field order, its count the delivered after-images
    holding a text that is not the field's type's: an untidy text on a marked bundle only and never under an
    election that reads it, and none of an event the selection leaves out."""
    bundle = write_world(tmp_path / "bundle", UNTIDY)
    if marked:
        mark_bundle(bundle)

    events, notices = played(bundle, gadget_stream(**options))

    assert notices == texts_carried(events)
    assert notices == [("gadgets", field, n) for field, n in expected.items()]


@_UNREADABLE
def test_event_outside_the_change_scope_is_not_counted(tmp_path: Path) -> None:
    """An unreadable `qty` of day 15 is carried by the update it makes, and by
    none where the stream ignores `qty`; the closing read shows the cell."""
    bundle = write_world(tmp_path / "bundle", {("g0", "qty", _DAY_15): "abc"})

    events, notices = played(bundle, gadget_stream())
    ignoring, ignoring_notices = played(bundle, gadget_stream(ignore=["qty"]))

    assert notices == texts_carried(events) == [("gadgets", "qty", 1)]
    assert _DAY_15 not in {event.event_sim_time for event in ignoring}
    assert ignoring_notices == texts_carried(ignoring) == []


@_UNREADABLE_COPY
def test_stream_of_a_duplicated_record_counts_both_copies(tmp_path: Path) -> None:
    """Each copy of g0 sends its own event with the text."""
    bundle = duplicate_g0(write_world(tmp_path / "bundle", TWO_QTY))

    events, notices = played(bundle, gadget_stream())

    assert notices == texts_carried(events) == [("gadgets", "qty", 3)]


@_UNREADABLE
def test_head_delivers_the_text_notice_once(two_qty: Path) -> None:
    """A seek, whose own `r` events carry both texts, then a whole play: one
    notice, delivered at the first pull and counting the tape's events alone."""
    sink = RecordingNoticeSink()
    with open_emit(two_qty) as emit:
        head = open_stream_playback(emit, gadget_stream(), None, sink)
        assert sink.notices == []
        snapshot = list(head.seek(HORIZON, HORIZON + 1))
        first = list(sink.notices)
        events = list(head.events(None, None))

    assert texts_carried(snapshot) == [("gadgets", "qty", 2)]
    assert sink.notices == first
    assert sent_as_text_counts(first) == texts_carried(events)
    assert texts_carried(events) == [("gadgets", "qty", 2)]


@_UNREADABLE
def test_stream_text_reaches_stderr(
    two_qty: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run exits 0 and prints the whole notice, the field by its output
    name and the source by the bundle's."""
    config: Config = {
        "content": "state-changes",
        "streams": [
            {
                "name": "gadgets",
                "kind": "gadget",
                "properties": ["qty"],
                "rename": {"qty": "quantity"},
            }
        ],
    }

    assert run_stream(two_qty, config, tmp_path / "out") == 0

    lines = capsys.readouterr().err.splitlines()
    assert [line for line in lines if "quantity" in line] == [
        "notice: stream 'gadgets' field 'quantity': 2 event(s) carry a value of"
        " gadget.qty that is not written as a BIGINT, sent as the text it is. The"
        " field is a number or a boolean, so a consumer may refuse the text, or read"
        " it as 0 or false as Kafka Connect's JSON converter does"
    ]


@pytest.mark.parametrize("marked", [False, True])
def test_conformant_values_take_one_scan_and_no_count(
    tmp_path: Path, statements: list[str], marked: bool
) -> None:
    """Two streams over a conformant world, one with a reference typed as a
    number: one scan of `history`, one look at the reference's ids, no count
    and no notice. A stream of text alone does not scan."""
    bundle = write_world(tmp_path / "bundle", {})
    if marked:
        mark_bundle(bundle)
    with open_emit(bundle) as emit:
        text_carried_properties(emit, "trunk")
    (scan,) = statements
    stream = {"kind": "gadget", "properties": ["qty", "ok", "owner"]}
    config = StreamConfig.model_validate(
        {
            "content": "state-changes",
            "keys": {"owner": "record_index"},
            "streams": [{"name": "a", **stream}, {"name": "b", **stream}],
        }
    )

    statements.clear()
    _, notices = played(bundle, config)
    assert notices == []
    assert statements.count(scan) == 1
    assert sum(sql.startswith("SELECT EXISTS") for sql in statements) == 2
    assert not any(_TEXT_COUNT in sql for sql in statements)

    statements.clear()
    played(bundle, gadget_stream(properties=["tag", "big"]))
    assert scan not in statements


@_UNREADABLE
def test_one_count_per_stream_with_a_text(two_qty: Path, statements: list[str]) -> None:
    """Only the stream that carries `qty` is counted, in one statement."""
    config = StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [
                {"name": name, "kind": "gadget", "properties": [prop]}
                for name, prop in (("prices", "price"), ("counts", "qty"))
            ],
        }
    )

    _, notices = played(two_qty, config)

    assert notices == [("counts", "qty", 2)]
    assert sum(_TEXT_COUNT in sql for sql in statements) == 1
