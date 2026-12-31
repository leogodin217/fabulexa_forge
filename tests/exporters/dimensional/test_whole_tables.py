"""Tables of a warehouse handed out whole beside what is delivered (`WholeTables`).

Two worlds. The `date-dimension` recipe holds one table of each way to grow: a
replaced one (`dim_patient`), one with new and changed rows
(`dim_patient_status`) and one with new rows only (`fact_status_event`), each with
a date the calendar guards; a supplement is added. The journey world's fact has
two parts, whose day's changes are ordered part by part.

Covers, at windows from the empty first one to past the tape's end: a wanted table
is the playback's `state` at that moment, rows in order, and what is delivered is
what is delivered without the ask; each table's own query runs once however many
read its rows (key count, range guard, delivery, the whole); a table only wanted
is not returned and its key may repeat, but its dates lie in the calendar like a
delivered one's; the stored rows go with their moment; a supplement's follow the session's zone; both writers write from
stored rows what they write without the ask; on a corrupted bundle a table that
lost its key is handed out no more than it is delivered, and one whose key repeats
is whole all the same.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
import yaml
from _support.corrupt_runs import copy_record, run_corrupt, spanning_dir
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.slice_emit import slice_emit
from recipes._recipe_fixture import DAY, build_recipe_emit

from exporters._corrupted_bundles import KEYED_ON_PAYLOAD, build_bed_bundles
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.config.models import (
    DateDimensionConfig,
    ExportConfig,
    RebaseConfig,
    SupplementDecl,
)
from fabulexa_forge.errors import DateRefOutOfRange, ExportError
from fabulexa_forge.exporters.dimensional.warehouse import Warehouse
from fabulexa_forge.exporters.dimensional.whole_tables import WholeTables
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import query_spec_arrow, write_query_specs
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    WINDOW_KEY_DUPLICATE,
)
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader import staging
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.staging import StagingStore

from .test_journey_grain import _config, _journey_table, write_journey_world
from .test_window_key_fallback import _CONFIG as _ORDER_CONFIG

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager

    import pyarrow as pa

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.exporters.query_spec import QuerySpec
    from fabulexa_forge.notices import Notice, NoticeSink
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.staging import StagedRelation

_RECIPE_CONFIG_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "examples"
    / "recipes"
    / "date-dimension"
    / "config.yaml"
)

_RECIPE_TABLES = (
    "fact_status_event",
    "dim_patient",
    "dim_patient_status",
    "dim_date",
    "region_code",
)

_RECIPE_WINDOWS = [
    (0, 0),
    (0, DAY),
    (DAY, DAY + 1),
    (DAY + 1, 2 * DAY + 1),
    (0, 3 * DAY + 1),
    (3 * DAY + 1, 6 * DAY),
]

_JOURNEY_WINDOWS = [(0, 0), (0, 6), (6, 21), (21, 51), (0, 81), (51, 120)]


@pytest.fixture(scope="module")
def recipe_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The date-dimension recipe's emit, sliced at the end of day 4."""
    base = tmp_path_factory.mktemp("recipe")
    build_recipe_emit(base / "raw")
    return slice_emit(base / "raw", base / "emit", 4 * DAY - 1)


@pytest.fixture(scope="module")
def journey_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("journey")
    write_journey_world(dest)
    return dest


def _recipe_config(**update: object) -> ExportConfig:
    """The recipe's config with a supplement, and `update`."""
    region = SupplementDecl(
        name="region_code",
        columns={"code": "VARCHAR", "opened": "TIMESTAMPTZ"},
        rows=[
            {"code": "US", "opened": "2024-06-01T09:05"},
            {"code": "", "opened": None},
        ],
    )
    return load_export_config(_RECIPE_CONFIG_PATH).model_copy(
        update={"supplements": [region], **update}
    )


def _journey_config() -> ExportConfig:
    """A journey fact that leaves out which lifecycle a row belongs to."""
    table = _journey_table(
        key=["patient_id", "entered_sim_time", "run", "state"],
        columns=[
            {"name": "patient_id", "from": "record_id"},
            {"name": "state", "from": "state"},
            {"name": "run", "from": "run"},
            {"name": "entered_sim_time", "from": "sim_time"},
            {"name": "left_sim_time", "from": "lead_sim_time"},
        ],
    )
    return ExportConfig.model_validate(_config(table))


def _anchor_for(emit: Emit) -> EffectiveAnchor | None:
    return resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)


def _warehouse(
    emit: Emit, config: ExportConfig, sink: NoticeSink = discard_notice_sink
) -> _Asked:
    return _Asked(
        emit,
        config,
        _anchor_for(emit),
        resolve_election(emit.sidecar, config.keys),
        sink,
        lambda: load_supplements(config, Path()),
    )


class _Asked(Warehouse):
    """A warehouse asked for tables whole, as its query tables ask for theirs."""

    def full_with(self, whole: WholeTables | None) -> list[QuerySpec]:
        return self._assembled(partial(self._compile_tape, None), None, "create", whole)

    def window_with(
        self, window: Window, tables: frozenset[str] | None, whole: WholeTables | None
    ) -> list[QuerySpec]:
        return self._assembled(
            partial(self._compile_tape, window), tables, "replace", whole
        )

    def state_with(
        self, at: int, tables: frozenset[str] | None, whole: WholeTables | None
    ) -> list[QuerySpec]:
        return self._assembled(
            partial(self._compile_state, at), tables, "create", whole
        )

    def _assembled(
        self,
        compile_declared: Callable[
            [frozenset[str] | None, WholeTables], list[QuerySpec]
        ],
        tables: frozenset[str] | None,
        write_mode: Literal["create", "replace"],
        whole: WholeTables | None,
    ) -> list[QuerySpec]:
        """The tables but for query tables, each wanted whole read by one called `q`."""
        asked = WholeTables(frozenset()) if whole is None else whole
        declared, static = self._compiled(compile_declared, tables, write_mode, asked)
        read_by = dict.fromkeys(asked.names, "q")
        return [*self._in_calendar(declared, asked, read_by), *static]


def _window(start_ns: int, end_ns: int) -> Window:
    return Window(index=None, start_ns=start_ns, end_ns=end_ns, label="")


def _rows(emit: Emit, specs: list[QuerySpec]) -> dict[str, tuple[str, pa.Table]]:
    """Table name -> how it is delivered and its rows, in order."""
    return {s.table_name: (s.write_mode, query_spec_arrow(emit, s)) for s in specs}


# ---------------------------------------------------------------------------
# Whole and delivered
# ---------------------------------------------------------------------------


def _assert_window_with_whole(
    emit_dir: Path,
    config: ExportConfig,
    bounds: tuple[int, int],
    tables: frozenset[str] | None,
    wanted: frozenset[str],
) -> tuple[dict[str, tuple[str, pa.Table]], dict[str, pa.Table], list[Notice]]:
    """One window with `wanted` whole: the whole tables are `state` at its end, the
    delivered ones and the notices those of the same window without the ask.

    Returns:
        What was delivered, what was handed out whole, and the notices.
    """
    window = _window(*bounds)
    sink, plain_sink = RecordingNoticeSink(), RecordingNoticeSink()
    whole = WholeTables(wanted)
    with open_emit(emit_dir) as emit:
        specs = _warehouse(emit, config, sink).window_with(window, tables, whole)
        delivered = _rows(emit, specs)
        handed_out = {
            name: query_spec_arrow(emit, spec) for name, spec in whole.specs.items()
        }
    with open_emit(emit_dir) as emit:
        plain = _rows(
            emit, _warehouse(emit, config, plain_sink).window(window, tables, None)
        )
        # `Warehouse.state` at the last instant before the first is the empty tape,
        # which playback's own `state` has no position for.
        state = _rows(emit, _warehouse(emit, config).state(window.end_ns - 1, wanted))
    assert delivered == plain
    if tables is None:
        assert sink.notices == plain_sink.notices
    assert handed_out == {name: rows for name, (_, rows) in state.items()}
    return delivered, handed_out, sink.notices


@pytest.mark.parametrize("bounds", _RECIPE_WINDOWS)
@pytest.mark.parametrize(
    "tables", [None, frozenset({"dim_patient_status", "dim_date"}), frozenset()]
)
def test_a_window_hands_out_whole_tables(
    recipe_dir: Path, bounds: tuple[int, int], tables: frozenset[str] | None
) -> None:
    """Every way to grow, the calendar and a supplement, delivered or not: whole at
    the window's end, while the changes stay the changes."""
    _, handed_out, _ = _assert_window_with_whole(
        recipe_dir, _recipe_config(), bounds, tables, frozenset(_RECIPE_TABLES)
    )
    assert tuple(handed_out) == _RECIPE_TABLES


@pytest.mark.parametrize("bounds", _JOURNEY_WINDOWS)
def test_a_table_in_several_parts_is_handed_out_in_their_order(
    journey_dir: Path, bounds: tuple[int, int]
) -> None:
    """The whole journey is one SELECT, its parts in order; its changes are still
    ordered within each part, though no delivered column names the part."""
    _assert_window_with_whole(
        journey_dir, _journey_config(), bounds, None, frozenset({"fact_journey"})
    )


def test_the_whole_table_is_not_the_days_changes(recipe_dir: Path) -> None:
    """On a later day the two differ, so the comparisons above tell them apart; the
    first window's are typed and without rows."""
    name = "fact_status_event"
    with open_emit(recipe_dir) as emit:
        warehouse = _warehouse(emit, _recipe_config())
        counts = []
        for bounds in ((0, 0), (2 * DAY + 1, 3 * DAY + 1)):
            whole = WholeTables(frozenset({name}))
            (spec,) = warehouse.window_with(_window(*bounds), frozenset({name}), whole)
            tables = [query_spec_arrow(emit, s) for s in (spec, whole.specs[name])]
            assert tables[0].schema == tables[1].schema
            counts.append(tuple(table.num_rows for table in tables))
    assert counts[0] == (0, 0)
    assert 0 < counts[1][0] < counts[1][1]


def test_a_full_export_and_a_state_hand_out_what_they_deliver(
    recipe_dir: Path,
) -> None:
    """At the tape's end and at a moment, a wanted table is what is delivered, and
    that is what is delivered without the ask."""
    config, names = _recipe_config(), frozenset(_RECIPE_TABLES)
    asks: list[Callable[[_Asked, WholeTables | None], list[QuerySpec]]] = [
        lambda warehouse, whole: warehouse.full_with(whole),
        lambda warehouse, whole: warehouse.state_with(2 * DAY, None, whole),
    ]
    for ask in asks:
        whole = WholeTables(names)
        with open_emit(recipe_dir) as emit:
            delivered = _rows(emit, ask(_warehouse(emit, config), whole))
            handed_out = _rows(emit, list(whole.specs.values()))
        with open_emit(recipe_dir) as emit:
            assert delivered == _rows(emit, ask(_warehouse(emit, config), None))
        assert handed_out == delivered
        assert tuple(handed_out) == _RECIPE_TABLES


# ---------------------------------------------------------------------------
# Each query once
# ---------------------------------------------------------------------------


@pytest.fixture
def statements(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every statement read under the staging store and every build statement, for
    the test's duration."""
    recorded: list[str] = []
    reading, build = StagingStore.reading, staging._build

    def recording_reading(
        self: StagingStore, conn: duckdb.DuckDBPyConnection, sql: str, consumes: bool
    ) -> AbstractContextManager[None]:
        recorded.append(sql)
        return reading(self, conn, sql, consumes)

    def recording_build(
        conn: duckdb.DuckDBPyConnection, relation: StagedRelation
    ) -> None:
        recorded.extend(relation.statements)
        build(conn, relation)

    monkeypatch.setattr(StagingStore, "reading", recording_reading)
    monkeypatch.setattr(staging, "_build", recording_build)
    return recorded


@pytest.mark.parametrize("moment", ["full", "window", "state"])
def test_each_tables_own_query_runs_once(
    recipe_dir: Path, statements: list[str], moment: str
) -> None:
    """The key count, the range guard, the delivery and two readers of the whole
    all read the stored rows: the table's own query is in one statement, its
    build. (Without the ask, a window runs an upserted table's query twice.)"""
    config, names = _recipe_config(), frozenset(_RECIPE_TABLES)
    end = 3 * DAY
    with open_emit(recipe_dir) as emit:
        plain = _warehouse(emit, config)
        full = moment == "full"
        specs = plain.full(lambda _: None) if full else plain.state(end, None)
    own = {
        # A guarded table's part reads a staged copy: its query is the copy's.
        spec.table_name: next(
            (
                relation.statements[0].partition("*/ ")[2]
                for relation in spec.staged
                if relation.single_read
            ),
            spec.sql,
        )
        for spec in specs
    }
    statements.clear()
    with open_emit(recipe_dir) as emit:
        warehouse, whole = _warehouse(emit, config), WholeTables(names)
        if moment == "full":
            specs = warehouse.full_with(whole)
        elif moment == "window":
            specs = warehouse.window_with(_window(DAY, end + 1), None, whole)
        else:
            specs = warehouse.state_with(end, None, whole)
        for spec in (*specs, *whole.specs.values(), *whole.specs.values()):
            query_spec_arrow(emit, spec)
    assert own.keys() == names
    for name, sql in own.items():
        assert sql and sum(sql in statement for statement in statements) == 1, name


# ---------------------------------------------------------------------------
# Wanted and not delivered
# ---------------------------------------------------------------------------


def test_a_table_only_wanted_has_its_dates_in_the_calendar(recipe_dir: Path) -> None:
    """A repeated key and a date outside the calendar refuse a delivered table, wanted
    whole or not. Of a table only wanted the key may repeat, for that is a rule of
    delivering by key; its dates may not lie outside, for a query that joins the
    calendar would lose those rows without a word."""
    config = _recipe_config(
        date_dimension=DateDimensionConfig.model_validate(
            {"from": "1985-01-01", "to": "2024-01-03"}
        )
    )
    assert config.dimensional is not None
    repeated = config.model_copy(
        update={
            "dimensional": config.dimensional.model_copy(
                update={
                    "tables": [
                        table.model_copy(update={"key": ["valid_from"]})
                        if table.name == "dim_patient_status"
                        else table
                        for table in config.dimensional.tables
                    ]
                }
            )
        }
    )
    window = _window(0, 3 * DAY + 1)
    every_day = _recipe_config().date_dimension
    repeated = repeated.model_copy(update={"date_dimension": every_day})
    cases: list[tuple[ExportConfig, str, type[ExportError]]] = [
        (repeated, "dim_patient_status", ExportError),
        (config, "fact_status_event", DateRefOutOfRange),
    ]
    other = frozenset({"region_code"})
    with open_emit(recipe_dir) as emit:
        for case, name, refusal in cases:
            only = frozenset({name})
            for whole in (None, WholeTables(only)):
                with pytest.raises(refusal):
                    _warehouse(emit, case).window_with(window, only, whole)
        whole = WholeTables(frozenset({"dim_patient_status"}))
        delivered = _warehouse(emit, repeated).window_with(window, other, whole)
        assert [spec.table_name for spec in delivered] == ["region_code"]
        assert query_spec_arrow(emit, whole.specs["dim_patient_status"]).num_rows > 0
        whole = WholeTables(frozenset({"fact_status_event"}))
        with pytest.raises(DateRefOutOfRange, match="'fact_status_event' .* 'q' reads"):
            _warehouse(emit, config).window_with(window, other, whole)


def test_a_name_no_table_has_is_no_entry(recipe_dir: Path) -> None:
    """A wanted name that is not in the warehouse compiles nothing."""
    whole = WholeTables(frozenset({"nobody"}))
    with open_emit(recipe_dir) as emit:
        warehouse = _warehouse(emit, _recipe_config())
        assert warehouse.state_with(DAY, frozenset({"dim_date"}), whole)
        assert whole.specs == {}
        assert emit._staging.registered == {}


# ---------------------------------------------------------------------------
# How long the rows are kept
# ---------------------------------------------------------------------------


def test_stored_rows_go_with_their_moment(recipe_dir: Path) -> None:
    """Twenty asks at twenty moments leave on the connection what two leave, and
    the calendar and the supplement, stored once, are right at every one of them."""
    config, names = _recipe_config(), frozenset(_RECIPE_TABLES)
    held: list[tuple[int, int, int]] = []
    static: list[list[pa.Table]] = []
    with open_emit(recipe_dir) as emit:
        warehouse = _warehouse(emit, config)
        for step in range(20):
            end = 3 * DAY + step
            for ask in ("window", "state"):
                whole = WholeTables(names)
                if ask == "window":
                    specs = warehouse.window_with(_window(DAY, end), None, whole)
                else:
                    specs = warehouse.state_with(end - 1, None, whole)
                _rows(emit, specs)
                rows = _rows(emit, list(whole.specs.values()))
                static.append([rows["dim_date"][1], rows["region_code"][1]])
            store = emit._staging
            (tables,) = emit.query(
                "SELECT count(*) FROM duckdb_tables() WHERE temporary", ()
            )
            held.append((len(store.registered), len(store.built), tables[0]))
    assert set(held[1:]) == {held[1]}
    assert all(answer == static[0] for answer in static)


def test_a_supplement_follows_the_sessions_zone(recipe_dir: Path) -> None:
    """Two heads of two zones on one emit, the second opened after the first one's
    supplement was stored: a wall clock without an offset is read in the zone the
    session has now, not in the one the rows were stored under."""
    config = _recipe_config()

    def stored(emit: Emit) -> pa.Table:
        whole = WholeTables(frozenset({"region_code"}))
        _warehouse(emit, config).state_with(DAY, frozenset({"region_code"}), whole)
        return query_spec_arrow(emit, whole.specs["region_code"])

    def open_in(emit: Emit, zone: str) -> None:
        anchor = resolve_effective_anchor(
            emit.sidecar.runtime(), RebaseConfig(timezone=zone), None, None
        )
        open_shaped_playback(emit, config, anchor, discard_notice_sink)

    alone = {}
    for zone in ("Asia/Tokyo", "America/New_York"):
        with open_emit(recipe_dir) as emit:
            open_in(emit, zone)
            alone[zone] = stored(emit).column("opened").to_pylist()
    assert alone["Asia/Tokyo"] != alone["America/New_York"]
    with open_emit(recipe_dir) as emit:
        for zone, expected in alone.items():
            open_in(emit, zone)
            assert stored(emit).column("opened").to_pylist() == expected


# ---------------------------------------------------------------------------
# Written from stored rows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("world", ["recipe", "journey"])
@pytest.mark.parametrize("moment", ["full", "window"])
def test_both_writers_write_the_same_from_stored_rows(
    recipe_dir: Path, journey_dir: Path, tmp_path: Path, world: str, moment: str
) -> None:
    """The CSV writer streams from the emit's connection, the DuckDB writer loads a
    file of its own: each writes, byte for byte or row for row in stored order, what
    it writes when nothing is stored, a table in two parts included."""
    emit_dir, config, window = (
        (recipe_dir, _recipe_config(), _window(DAY, 3 * DAY + 1))
        if world == "recipe"
        else (journey_dir, _journey_config(), _window(6, 81))
    )
    assert config.dimensional is not None
    names = frozenset(
        [table.name for table in config.dimensional.tables]
        + (["dim_date", "region_code"] if world == "recipe" else [])
    )

    def write(out: Path, whole: WholeTables | None) -> None:
        out.mkdir()
        with open_emit(emit_dir) as emit:
            warehouse = _warehouse(emit, config)
            for fmt in ("csv", "duckdb"):
                # The guarded parts are read once, so each writer has its own compile.
                specs = (
                    warehouse.full_with(whole)
                    if moment == "full"
                    else warehouse.window_with(window, None, whole)
                )
                target = out if fmt == "csv" else out / "warehouse.duckdb"
                write_query_specs(emit, specs, target, fmt)

    def tables(out: Path) -> dict[str, tuple[list[tuple[str, ...]], list[object]]]:
        with duckdb.connect(str(out / "warehouse.duckdb"), read_only=True) as conn:
            return {
                name: (
                    conn.execute(f'DESCRIBE "{name}"').fetchall(),
                    conn.execute(f'SELECT * FROM "{name}"').fetchall(),
                )
                for name in names
            }

    write(tmp_path / "stored", WholeTables(names))
    write(tmp_path / "plain", None)
    for name in names:
        written = [
            (tmp_path / o / f"{name}.csv").read_bytes() for o in ("stored", "plain")
        ]
        assert written[0] == written[1]
        assert len(written[0].splitlines()) > 1
    assert tables(tmp_path / "stored") == tables(tmp_path / "plain")


# ---------------------------------------------------------------------------
# A corrupted bundle
# ---------------------------------------------------------------------------


def test_a_table_that_lost_its_key_has_no_entry(tmp_path: Path) -> None:
    """The bundle lost the column one dimension is keyed on: that dimension is
    neither delivered nor handed out, the others are both, as without the ask."""
    bundle = build_bed_bundles(tmp_path)["patient_name_dropped"]
    config = ExportConfig.model_validate(yaml.safe_load(KEYED_ON_PAYLOAD))
    delivered, handed_out, notices = _assert_window_with_whole(
        bundle,
        config,
        (DAY, 3 * DAY + 1),
        None,
        frozenset({"dim_patient_by_name", "dim_patient", "dim_bed"}),
    )
    assert set(delivered) == set(handed_out) == {"dim_patient", "dim_bed"}
    assert handed_out["dim_patient"].num_rows > 0
    assert COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE in {notice.code for notice in notices}


def test_a_repeated_key_still_hands_out_the_whole_table(tmp_path: Path) -> None:
    """Order o02 is there twice: the window replaces the table, with one notice, and
    the whole table has both rows. Before o02 the changes are reconciled by key."""
    bundle = run_corrupt(
        spanning_dir(tmp_path / "clean"),
        [copy_record("records__order", "o02")],
        tmp_path / "marked",
        1,
    )
    names = frozenset({"dim_customer", "fact_order"})
    for bounds, write_mode, copies in (
        ((0, 20), "upsert", 0),
        ((20, 40), "replace", 2),
    ):
        delivered, handed_out, notices = _assert_window_with_whole(
            bundle, _ORDER_CONFIG, bounds, None, names
        )
        assert delivered["fact_order"][0] == write_mode
        assert handed_out.keys() == names
        orders = handed_out["fact_order"].column("order_id").to_pylist()
        assert orders.count("o02") == copies
        codes = [notice.code for notice in notices]
        assert codes.count(WINDOW_KEY_DUPLICATE) == copies // 2
