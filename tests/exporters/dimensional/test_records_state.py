"""The dimensional records grain under `state` (Claims 10, 11, 13, 14, 15 and
34, dimensional): a records table holds the records its lifecycle selector
selects at its horizon — the records cells at the one-shot export, the as-of
state at a window's cutoff — every version of a selected record renders on a
type-2 dim, a `state` selector is horizon-variant for the windowing reading,
an FK into a state-selected dim closes over the records selected at the
horizon, a lifecycle's state column is never a `where` key, and a marked
bundle that lost the state column empties the table with the absent-column
notice.

Every case reads the spanning fixture (`_support.spanning`, its module
docstring names every row): customer k01 `member` from 0 and `gold` from 40,
k02 `member` from 15; order o01 placed 5, dispatched 30, delivered 60; o02
placed 25, dispatched 30; o03 created at 20 with no state, placed 50; parcels
p01 and p03 name o01, p02 names o02.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.dimensional_export import export_dimensional_tables
from _support.notices import RecordingNoticeSink, discard_notice_sink
from pydantic import ValidationError

from exporters._corrupted_bundles import unmarked_copy, write_drifted_bundle
from fabulexa_forge.config.models import ExportConfig, SchemaDrift, Target
from fabulexa_forge.errors import ExportError, StateColumnAsWhereKey
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.windowing import window_delivery_class
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    MATCHES_NO_ROW,
    column_absent_notice,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.notices import Notice

_OPEN = {"fulfilment": {"not_in": ["delivered"]}}
"""Every order not delivered, the never-started included."""

_DISPATCHED = {"fulfilment": ["dispatched"]}

_GOLD = {"loyalty": ["gold"]}

_CUTOFF_40 = Window(index=None, start_ns=0, end_ns=41, label="")
"""The window whose cutoff is 40: o01 and o02 dispatched, k01 gold."""

_CUTOFF_25 = Window(index=None, start_ns=0, end_ns=26, label="")
"""The window whose cutoff is 25: o01 and o02 placed, k01 member."""

_TAPE_REST = Window(index=None, start_ns=41, end_ns=101, label="")
"""The window after `_CUTOFF_40`, to the tape's end."""


def _config(tables: list[dict[str, object]]) -> dict[str, object]:
    """A `mode: dimensional` export config of `tables`, electing no key."""
    return {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": tables},
    }


def _records_table(
    name: str,
    kind: str,
    *,
    role: str = "dim",
    scd: str | None = "type1",
    columns: tuple[dict[str, object], ...] = (),
    **source: object,
) -> dict[str, object]:
    """A records table over `kind` keyed on `id` (`from: record_id`, plus
    `valid_from` under `scd: type2`), then `columns`; `source` adds to the
    records grain (`state`, `where`).

    Args:
        name: The output table name.
        kind: The records kind.
        role: `dim` or `fact`.
        scd: The dim's `scd`, or None on a fact.
        columns: The columns after `id`.
        **source: Extra source keys.

    Returns:
        The table as an author writes it.
    """
    table: dict[str, object] = {
        "name": name,
        "role": role,
        "source": {"grain": "records", "kind": kind, **source},
        "key": ["id", "valid_from"] if scd == "type2" else ["id"],
        "columns": [{"name": "id", "from": "record_id"}, *columns],
    }
    if scd is not None:
        table["scd"] = scd
    return table


def _type2_customer(**source: object) -> dict[str, object]:
    """`dim_customer_hist`: a type-2 customer dim versioned on its loyalty
    state, its window bounds projected."""
    return _records_table(
        "dim_customer_hist",
        "customer",
        scd="type2",
        columns=(
            {"name": "loyalty", "from": "prop__state__loyalty"},
            {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
            {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
        ),
        **source,
    )


def _dispatched_fact() -> dict[str, object]:
    """`fact_dispatched`: the orders dispatched at the horizon."""
    return _records_table(
        "fact_dispatched", "order", role="fact", scd=None, state=_DISPATCHED
    )


def _open_order_config() -> dict[str, object]:
    """`dim_open_order` (every order not delivered) and `fact_parcel`, whose
    `order_key` fk reaches it through the parcel's `shipment`."""
    return _config(
        [
            _records_table("dim_open_order", "order", state=_OPEN),
            _records_table(
                "fact_parcel",
                "parcel",
                role="fact",
                scd=None,
                columns=(
                    {
                        "name": "order_key",
                        "fk": {
                            "to": "dim_open_order",
                            "via": "reference",
                            "path": ["prop__shipment"],
                        },
                    },
                ),
            ),
        ],
    )


def _ids(rows: list[dict[str, object]]) -> list[object]:
    """The `id` of every row, sorted."""
    return sorted(str(row["id"]) for row in rows)


# ---------------------------------------------------------------------------
# Parse: `state` on a records grain only (Claim 11, dimensional parse)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("grain", "message"),
    [
        pytest.param(
            {"grain": "history_point", "property": "state__loyalty"},
            "`state` selects records; on grain 'history_point' select with"
            " `where: {value: …}`",
            id="history-point",
        ),
        pytest.param(
            {"grain": "history_interval", "property": "state__loyalty"},
            "`state` selects records; on grain 'history_interval' select with"
            " `where: {value: …}`",
            id="history-interval",
        ),
        pytest.param(
            {"grain": "membership", "property": "waiters"},
            "`state` selects records; on a membership unit select with `where`"
            " over element fields",
            id="membership",
        ),
    ],
)
def test_state_on_a_non_records_grain_refused_at_parse(
    grain: dict[str, object], message: str
) -> None:
    """`state` on a history or membership grain is refused at parse at the
    field's path, naming the grain's own predicate surface."""
    table = {
        "name": "t",
        "role": "dim",
        "scd": "type1",
        "source": {"kind": "customer", **grain, "state": _GOLD},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}],
    }

    with pytest.raises(ValidationError) as excinfo:
        ExportConfig.model_validate(_config([table]))

    assert [(error["loc"], error["msg"]) for error in excinfo.value.errors()] == [
        (
            ("dimensional", "tables", 0, "source", "state"),
            f"Value error, {message}",
        )
    ]


def test_state_on_a_records_grain_parses() -> None:
    """`state` on the records grain loads as written."""
    config = ExportConfig.model_validate(
        _config([_records_table("dim_gold", "customer", state=_GOLD)])
    )

    assert config.dimensional is not None
    assert config.dimensional.tables[0].source.state == _GOLD


# ---------------------------------------------------------------------------
# A lifecycle's state column as a `where` key (Claim 10, dimensional)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("table", "location"),
    [
        pytest.param(
            _records_table(
                "t", "order", where={"prop__state__fulfilment": "delivered"}
            ),
            "dimensional.tables[t].source.where.prop__state__fulfilment",
            id="source-where",
        ),
        pytest.param(
            _records_table(
                "t",
                "order",
                role="fact",
                scd=None,
                columns=(
                    {
                        "name": "wait",
                        "derived": {
                            "elapsed": {
                                "correlate_on": "prop__customer",
                                "other_where": {"prop__state__fulfilment": "placed"},
                                "start_source": "last_mutation_sim_time",
                                "end_source": "last_mutation_sim_time",
                                "unit": "minutes",
                            }
                        },
                    },
                ),
            ),
            "dimensional.tables[t].columns[wait].derived.elapsed.other_where"
            ".prop__state__fulfilment",
            id="other-where",
        ),
    ],
)
def test_state_column_as_where_key_refused_at_load(
    table: dict[str, object], location: str, spanning_dir: Path
) -> None:
    """`prop__state__fulfilment` as a `where` key — the grain's own or an
    elapsed column's `other_where` — is refused at load with
    StateColumnAsWhereKey naming the `state` form, though its value is a
    declared state."""
    with pytest.raises(StateColumnAsWhereKey) as excinfo:
        export_dimensional_tables(spanning_dir, _config([table]))

    assert str(excinfo.value) == (
        f"{location}: select the state of lifecycle 'fulfilment' with"
        " `state: {fulfilment: …}`"
    )


# ---------------------------------------------------------------------------
# The records selected at the horizon (Claim 13)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("window", "expected"),
    [
        pytest.param(None, ["o02", "o03"], id="tape-end"),
        pytest.param(_CUTOFF_40, ["o01", "o02", "o03"], id="cutoff-40"),
    ],
)
def test_type1_dim_holds_the_records_selected_at_the_horizon(
    window: Window | None, expected: list[str], spanning_dir: Path
) -> None:
    """A type-1 dim with `state: {fulfilment: {not_in: [delivered]}}` holds
    the orders not delivered at its horizon: o01 (delivered at 60) leaves
    between the cutoff and the tape's end; o03, never started at 40, is
    selected (the `not_in` admits null)."""
    tables = export_dimensional_tables(spanning_dir, _open_order_config(), window)

    assert _ids(tables.rows["dim_open_order"]) == expected


@pytest.mark.parametrize(
    "window",
    [pytest.param(None, id="tape-end"), pytest.param(_CUTOFF_40, id="cutoff-40")],
)
def test_type2_dim_renders_every_version_of_a_selected_record(
    window: Window | None, spanning_dir: Path
) -> None:
    """A type-2 dim with `state: {loyalty: [gold]}` holds k01 (gold from 40)
    with both its versions, the `member` one included: the selector picks
    records, never versions."""
    config = _config([_type2_customer(state=_GOLD)])

    rows = export_dimensional_tables(spanning_dir, config, window).rows

    assert sorted(
        (row["id"], row["loyalty"], row["valid_from"])
        for row in rows["dim_customer_hist"]
    ) == [("k01", "gold", 40), ("k01", "member", 0)]


def test_type2_dim_before_any_record_is_selected_is_empty(spanning_dir: Path) -> None:
    """At cutoff 25 no customer is gold yet: the type-2 dim is empty."""
    config = _config([_type2_customer(state=_GOLD)])

    rows = export_dimensional_tables(spanning_dir, config, _CUTOFF_25).rows

    assert rows["dim_customer_hist"] == []


@pytest.mark.parametrize(
    ("window", "expected"),
    [
        pytest.param(None, ["o02"], id="tape-end"),
        pytest.param(_CUTOFF_25, [], id="cutoff-25"),
        pytest.param(_CUTOFF_40, ["o01", "o02"], id="cutoff-40"),
    ],
)
def test_fact_holds_the_records_selected_at_the_horizon(
    window: Window | None, expected: list[str], spanning_dir: Path
) -> None:
    """A records fact with `state: {fulfilment: [dispatched]}` holds the
    orders dispatched at its horizon."""
    config = _config([_dispatched_fact()])

    rows = export_dimensional_tables(spanning_dir, config, window).rows

    assert _ids(rows["fact_dispatched"]) == expected


# ---------------------------------------------------------------------------
# The windowing reading and the incremental delivery (Claim 14)
# ---------------------------------------------------------------------------


def test_state_selected_fact_is_snapshot_class(spanning_dir: Path) -> None:
    """A records fact with `state` is horizon-variant: its static delivery
    class is 'snapshot', where the same fact without it is 'append'."""
    config = ExportConfig.model_validate(
        _config(
            [
                _dispatched_fact(),
                _records_table("fact_order", "order", role="fact", scd=None),
            ],
        )
    )
    dimensional = config.dimensional
    assert dimensional is not None

    with open_emit(spanning_dir) as emit:
        classes = [
            window_delivery_class(table, dimensional, emit.sidecar)
            for table in dimensional.tables
        ]

    assert classes == ["snapshot", "append"]


def test_record_moving_between_cutoffs_leaves_the_snapshot(spanning_dir: Path) -> None:
    """Under the incremental driver each window delivers the fact as a
    snapshot (`replace`) of the records selected at its cutoff: o01,
    dispatched at the first cutoff and delivered by the second, leaves."""
    config = _config([_dispatched_fact()])

    first = export_dimensional_tables(spanning_dir, config, _CUTOFF_40)
    later = export_dimensional_tables(spanning_dir, config, _TAPE_REST)

    assert first.write_modes["fact_dispatched"] == "replace"
    assert later.write_modes["fact_dispatched"] == "replace"
    assert _ids(first.rows["fact_dispatched"]) == ["o01", "o02"]
    assert _ids(later.rows["fact_dispatched"]) == ["o02"]


def test_driver_replaces_the_snapshot_window_by_window(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Under `--next` into one DuckDB warehouse the fact holds, after each
    window, the records selected at that window's cutoff: o01 and o02 at 40,
    then o02 alone at 81 (o01 delivered at 60 left the replaced snapshot)."""
    config = ExportConfig.model_validate(
        {**_config([_dispatched_fact()]), "incremental": {"sim_period_ns": 41}}
    )
    warehouse = tmp_path / "warehouse.duckdb"
    held: list[list[str]] = []

    with open_emit(spanning_dir) as emit:
        for _ in range(2):
            export_incremental_next(
                emit, config, warehouse, "duckdb", None, discard_notice_sink, None, ()
            )
            with duckdb.connect(str(warehouse), read_only=True) as conn:
                rows = conn.execute('SELECT "id" FROM "fact_dispatched"').fetchall()
            held.append(sorted(str(row[0]) for row in rows))

    assert held == [["o01", "o02"], ["o02"]]


# ---------------------------------------------------------------------------
# FK closure over the selection at the horizon (Claim 15)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("window", "expected"),
    [
        pytest.param(None, {"p01": None, "p02": "o02", "p03": None}, id="tape-end"),
        pytest.param(
            _CUTOFF_40, {"p01": "o01", "p02": "o02", "p03": "o01"}, id="cutoff-40"
        ),
    ],
)
def test_fk_into_state_selected_dim_closes_at_the_horizon(
    window: Window | None, expected: dict[str, object], spanning_dir: Path
) -> None:
    """A parcel's FK into `dim_open_order` is NULL when its order is not
    selected at the horizon (o01, delivered at 60) and set when it is."""
    tables = export_dimensional_tables(spanning_dir, _open_order_config(), window)

    assert tables.column("fact_parcel", "id", "order_key") == expected


# ---------------------------------------------------------------------------
# A dropped state column on a corrupted bundle (Claim 34, dimensional)
# ---------------------------------------------------------------------------

_FULFILMENT_DROPPED = SchemaDrift(
    kind="schema_drift",
    target=Target(table="records__order"),
    drop=["prop__state__fulfilment"],
)


@pytest.fixture(scope="module")
def fulfilment_dropped(
    spanning_dir: Path, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """The spanning fixture with `prop__state__fulfilment` dropped by a
    `corrupt` run: a marked bundle."""
    return write_drifted_bundle(
        spanning_dir,
        _FULFILMENT_DROPPED,
        tmp_path_factory.mktemp("drifted") / "bundle",
    )


def _absent_column_notices(bundle: Path, config: dict[str, object]) -> list[Notice]:
    """The `column-absent-from-corrupted-bundle` notices the one-shot compile
    of `config` over `bundle` delivers.

    Args:
        bundle: The bundle directory.
        config: The export config as an author writes it.

    Returns:
        The notices, delivery order.
    """
    dimensional = ExportConfig.model_validate(config).dimensional
    assert dimensional is not None
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        build_query_specs(
            emit, dimensional, None, None, sink, base_relations=None, tables=None
        )
    return [
        notice
        for notice in sink.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ]


def test_dropped_state_column_empties_dim_and_nulls_its_fks(
    fulfilment_dropped: Path,
) -> None:
    """On the marked bundle `dim_open_order` has no row, every parcel's FK
    into it is NULL, and one notice names the table's `state` site."""
    config = _open_order_config()

    tables = export_dimensional_tables(fulfilment_dropped, config)

    assert tables.rows["dim_open_order"] == []
    assert tables.column("fact_parcel", "id", "order_key") == {
        "p01": None,
        "p02": None,
        "p03": None,
    }
    assert _absent_column_notices(fulfilment_dropped, config) == [
        column_absent_notice(
            "records__order",
            "prop__state__fulfilment",
            "output table 'dim_open_order' (state)",
            MATCHES_NO_ROW,
        )
    ]


def test_dropped_state_column_on_unmarked_bundle_refused(
    fulfilment_dropped: Path,
) -> None:
    """The same bundle with its marker removed refuses the `state` entry as
    an absent `where` key is refused."""
    with pytest.raises(ExportError) as excinfo:
        export_dimensional_tables(
            unmarked_copy(fulfilment_dropped), _open_order_config()
        )

    assert str(excinfo.value) == (
        "output table 'dim_open_order' (state): column 'prop__state__fulfilment'"
        " not found on 'records__order'"
    )


_LOYALTY_DROPPED = SchemaDrift(
    kind="schema_drift",
    target=Target(table="records__customer"),
    drop=["prop__state__loyalty"],
)


def test_dropped_state_column_empties_type2_dim(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """A type-2 dim with `state: {loyalty: [gold]}` on a marked bundle that
    lost `prop__state__loyalty` has no version at all — not k01's versions,
    not one version per record — and one notice names the table's `state`
    site beside the dropped versioning column's own."""
    bundle = write_drifted_bundle(spanning_dir, _LOYALTY_DROPPED, tmp_path / "b")
    config = _config([_type2_customer(state=_GOLD)])

    tables = export_dimensional_tables(bundle, config)

    assert tables.rows["dim_customer_hist"] == []
    assert _absent_column_notices(bundle, config) == [
        column_absent_notice(
            "records__customer",
            "prop__state__loyalty",
            "output table 'dim_customer_hist' (state)",
            MATCHES_NO_ROW,
        ),
        column_absent_notice(
            "records__customer",
            "prop__state__loyalty",
            "output table 'dim_customer_hist' column 'loyalty' (from)",
            "omitted from the output; it was the only versioning column of type-2"
            " table 'dim_customer_hist', which keeps one version per record",
        ),
    ]
