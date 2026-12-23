"""Same-instant ties as zero-length versions in dimensional output (design doc
`docs/architecture/derivations.md` § Same-instant ties;
the S5 design's Claim 12's dimensional parts; spec sprint decision 5).

Every tied bundle is a real `corrupt` run over the spanning fixture
(`_support.corrupt_runs.SPANNING_TIE_BUNDLES`): `collide_k01` (customer k01
`member@0, gold@0`), `collide_o01` (order o01 `placed@5, dispatched@30,
delivered@30`) and `duplicate_o02` (o02's `dispatched@30` written twice).
Each bundle also has a history-reversed twin: the same bundle with its
`history` rows rewritten in reverse physical order. Every export runs on a
`_THREADS`-thread emit connection, and the order tests run twice: as built,
and with the versioned-intervals derivation handing its rows on in reverse
tie order (`_support.fold_order.ties_reversed_versions`), so only an order
that names `tie_ordinal` passes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.copy_order import write_reversed_twin
from _support.corrupt_runs import spanning_dir, write_spanning_tie_bundles
from _support.dimensional_export import export_dimensional_tables
from _support.fold_order import ties_reversed_versions

from exporters._corrupted_bundles import SPANNING_DRIFTS, write_drifted_bundle
from fabulexa_forge.derivations.row_state_events import TIE_ORDINAL_COLUMN

if TYPE_CHECKING:
    from pathlib import Path

_THREADS = 4
"""The emit connection's DuckDB thread count for every export here (> 1)."""

_SEED = 1
"""The corrupt runs' seed (each operation targets one row)."""

_RUNS = 2
"""How many times each order test exports each bundle."""

_TIE_BUNDLES = ("collide_k01", "collide_o01", "duplicate_o02")

_REVERSED_SUFFIX = "_history_reversed"

_SCD_WINDOW = [
    {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
    {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
]

_DIM_CUSTOMER = {
    "name": "dim_customer",
    "role": "dim",
    "scd": "type2",
    "source": {"grain": "records", "kind": "customer"},
    "key": ["customer_id", "valid_from"],
    "columns": [
        {"name": "customer_id", "from": "record_id"},
        {"name": "loyalty", "from": "prop__state__loyalty"},
        *_SCD_WINDOW,
    ],
}
"""An SCD-2 customer dimension versioned by `state__loyalty` alone."""

_DIM_ORDER = {
    "name": "dim_order",
    "role": "dim",
    "scd": "type2",
    "source": {"grain": "records", "kind": "order"},
    "key": ["order_id", "valid_from"],
    "columns": [
        {"name": "order_id", "from": "record_id"},
        {"name": "fulfilment", "from": "prop__state__fulfilment"},
        *_SCD_WINDOW,
    ],
}
"""An SCD-2 order dimension versioned by `state__fulfilment` alone."""

_FACT_FULFILMENT = {
    "name": "fact_fulfilment",
    "role": "fact",
    "source": {
        "grain": "history_interval",
        "kind": "order",
        "property": "state__fulfilment",
    },
    "key": ["order_id", "valid_from"],
    "columns": [
        {"name": "order_id", "from": "record_id"},
        {"name": "fulfilment", "from": "value"},
        {"name": "valid_from", "from": "sim_time"},
        {"name": "valid_to", "from": "lead_sim_time"},
    ],
}
"""A `history_interval` fact over order `state__fulfilment`."""

_CONFIG = {
    "title": "Test export",
    "mode": "dimensional",
    "dimensional": {"tables": [_DIM_CUSTOMER, _DIM_ORDER, _FACT_FULFILMENT]},
}

Version = tuple[object, object, object]

_VALUE_COLUMNS = frozenset({"loyalty", "fulfilment"})
"""The value column of every table here."""

_ID_COLUMNS = {
    "dim_customer": "customer_id",
    "dim_order": "order_id",
    "fact_fulfilment": "order_id",
}
"""Each table's record id column."""


@pytest.fixture(autouse=True)
def _multi_threaded_emit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open every emit with `_THREADS` DuckDB threads via the reader's cap."""
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", str(_THREADS))


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """`clean`, each `_TIE_BUNDLES` bundle and its history-reversed twin
    (`<name>_history_reversed`)."""
    root = tmp_path_factory.mktemp("same_instant_ties")
    written = write_spanning_tie_bundles(root, _TIE_BUNDLES, _SEED)
    for name in _TIE_BUNDLES:
        twin = root / f"{name}{_REVERSED_SUFFIX}"
        written[twin.name] = write_reversed_twin(written[name], twin, ["history"])
    return written


@pytest.fixture(params=["as_built", "ties_reversed"])
def derivation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """As built, or every dimensional consumer's versioned-intervals
    derivation handing its rows on in reverse tie order."""
    if request.param == "ties_reversed":
        for module in ("scd", "grains"):
            monkeypatch.setattr(
                f"fabulexa_forge.exporters.dimensional.{module}"
                ".build_versioned_intervals_sql",
                ties_reversed_versions,
            )
    return str(request.param)


def _versions(bundle: Path, table: str, record_id: str) -> list[Version]:
    """`table`'s rows of `record_id` as (value, valid_from, valid_to), in the
    export's row order."""
    tables = export_dimensional_tables(bundle, _CONFIG)
    (value,) = (name for name in tables.rows[table][0] if name in _VALUE_COLUMNS)
    return [
        (row[value], row["valid_from"], row["valid_to"])
        for row in tables.rows[table]
        if row[_ID_COLUMNS[table]] == record_id
    ]


def _versions_every_run(
    bundles: dict[str, Path], name: str, table: str, record_id: str
) -> list[list[Version]]:
    """`_versions` of bundle `name`, `_RUNS` times, then `_RUNS` times over
    its history-reversed twin."""
    return [
        _versions(bundles[bundle], table, record_id)
        for bundle in (name, f"{name}{_REVERSED_SUFFIX}")
        for _ in range(_RUNS)
    ]


# ---------------------------------------------------------------------------
# Claim 12: a collision shows as a zero-length version, in tie order
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("derivation")
def test_scd2_collide_shows_a_zero_length_version(bundles: dict[str, Path]) -> None:
    """Claim 12 (SCD-2): the k01 collide gives k01 `member` valid 0-0, then
    `gold` from 0, in that order, in every run and over the history-reversed
    twin; the dimension has no `tie_ordinal` column.

    Guards against: the merge window ordered by `version_start` alone; the
    final ORDER BY without `tie_ordinal`."""
    runs = _versions_every_run(bundles, "collide_k01", "dim_customer", "k01")

    assert runs == [[("member", 0, 0), ("gold", 0, None)]] * len(runs)
    tables = export_dimensional_tables(bundles["collide_k01"], _CONFIG)
    assert TIE_ORDINAL_COLUMN not in tables.rows["dim_customer"][0]


@pytest.mark.usefixtures("derivation")
def test_history_interval_collide_shows_a_zero_length_version(
    bundles: dict[str, Path],
) -> None:
    """Claim 12 (`history_interval`): the o01 collide gives `dispatched`
    30-30, then `delivered` from 30, in every run and over the
    history-reversed twin; the fact has no `tie_ordinal` column.

    Guards against: the grain ORDER BY without `tie_ordinal`."""
    runs = _versions_every_run(bundles, "collide_o01", "fact_fulfilment", "o01")

    expected = [("placed", 5, 30), ("dispatched", 30, 30), ("delivered", 30, None)]
    assert runs == [expected] * len(runs)
    tables = export_dimensional_tables(bundles["collide_o01"], _CONFIG)
    assert TIE_ORDINAL_COLUMN not in tables.rows["fact_fulfilment"][0]


# ---------------------------------------------------------------------------
# Sprint decision 5: an exact duplicate tick merges away in SCD-2 only
# ---------------------------------------------------------------------------


def test_duplicate_tick_merges_in_scd2_and_shows_in_history_interval(
    bundles: dict[str, Path],
) -> None:
    """Sprint decision 5: the o02 duplicate adds no SCD-2 version (its second
    version repeats the first and merges away) and one zero-length
    `history_interval` row.

    Guards against: the merge skipping zero-length versions; the merge composed
    only with an any-kind reference (each fails the SCD-2 assertion)."""
    bundle = bundles["duplicate_o02"]

    assert _versions(bundle, "dim_order", "o02") == [
        ("placed", 25, 30),
        ("dispatched", 30, None),
    ]
    assert _versions(bundle, "fact_fulfilment", "o02") == [
        ("placed", 25, 30),
        ("dispatched", 30, 30),
        ("dispatched", 30, None),
    ]


# ---------------------------------------------------------------------------
# build_one_version_sql binds tie_ordinal
# ---------------------------------------------------------------------------


def test_type2_dim_without_versioning_column_binds_tie_ordinal(
    tmp_path: Path,
) -> None:
    """A marked bundle whose `schema_drift` renamed `prop__state__loyalty`
    (`dim_customer`'s only versioning column) still exports `dim_customer`:
    one open-ended version per customer, with no `tie_ordinal` column.

    Guards against: `tie_ordinal` omitted from build_one_version_sql (a binder
    error on the SCD-2 relation's ORDER BY)."""
    marked = write_drifted_bundle(
        spanning_dir(tmp_path / "clean"),
        SPANNING_DRIFTS["customer_loyalty_renamed"],
        tmp_path / "marked",
    )

    rows = export_dimensional_tables(
        marked,
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [_DIM_CUSTOMER]},
        },
    ).rows["dim_customer"]

    assert [row["customer_id"] for row in rows] == sorted(
        {row["customer_id"] for row in rows}
    )
    assert all(row["valid_to"] is None for row in rows)
    assert set(rows[0]) == {"customer_id", "valid_from", "valid_to"}
