"""Two names that differ only in upper and lower case are one name, in every mode and
both formats.

Each case is an author's config, exported through the command line. DuckDB holds one
table of such a pair, or calls the second column `ID_1`, while two CSV files or columns
would stand side by side: the same config must not work in one format and fail in the
other.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml
from _support.notices import discard_notice_sink
from _support.spanning import write_spanning

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.cli import main
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

_Config = dict[str, Any]
_CASE = "to DuckDB, upper and lower case are the same"
_CALENDAR = {"from": "2024-01-01", "to": "2024-01-31"}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    dest = tmp_path_factory.mktemp("alike") / "emit"
    dest.mkdir()
    write_spanning(dest, None)
    return dest


def _table(name: str, *columns: str) -> _Config:
    names = columns or ("id",)
    return {
        "name": name,
        "role": "dim",
        "scd": "type1",
        "source": {"grain": "records", "kind": "customer"},
        "key": [names[0]],
        "columns": [{"name": column, "from": "record_id"} for column in names],
    }


def _supplement(name: str, *columns: str) -> _Config:
    names = columns or ("code",)
    return {
        "name": name,
        "columns": dict.fromkeys(names, "VARCHAR"),
        "rows": [dict.fromkeys(names, "a")],
    }


def _warehouse(*tables: _Config, **more: object) -> _Config:
    return {"mode": "dimensional", "dimensional": {"tables": list(tables)}, **more}


def _source(*tables: _Config, log: str | None = None) -> _Config:
    source: _Config = {"tables": list(tables)}
    if log is not None:
        source["events"] = {"name": log, "sources": [{"kind": "customer"}]}
    return {"mode": "source", "source": source}


def _customers(name: str, rename: Mapping[str, str] | None = None) -> _Config:
    table = {"name": name, "kind": "customer"}
    return table if rename is None else {**table, "rename": dict(rename)}


def _base(*rename: _Config) -> _Config:
    return {"mode": "base", "base": {"rename": list(rename)}}


def _renamed(kind: str, **entry: object) -> _Config:
    return {"table": f"records__{kind}", **entry}


def _query(name: str) -> _Config:
    return {"name": name, "key": ["id"], "query": "SELECT 1 AS id"}


def _export(
    bundle: Path, config: _Config, folder: Path, fmt: str, *flags: str
) -> tuple[int, Path]:
    path = folder / "config.yaml"
    path.write_text(yaml.safe_dump({"title": "Alike", **config}), encoding="utf-8")
    out = folder / ("out.duckdb" if fmt == "duckdb" else "out")
    return main(["export", str(bundle), str(path), str(out), "--fmt", fmt, *flags]), out


_PAIRS: dict[str, tuple[_Config, str, str]] = {
    "declared tables": (
        _warehouse(_table("dim_customer"), _table("DIM_customer")),
        "dim_customer",
        "DIM_customer",
    ),
    "columns of a declared table": (
        _warehouse(_table("dim_customer", "valid_to", "VALID_TO")),
        "valid_to",
        "VALID_TO",
    ),
    "supplements": (
        _warehouse(
            _table("dim_customer"),
            supplements=[_supplement("region"), _supplement("Region")],
        ),
        "region",
        "Region",
    ),
    "a supplement and a table": (
        _warehouse(_table("dim_customer"), supplements=[_supplement("DIM_customer")]),
        "dim_customer",
        "DIM_customer",
    ),
    "a supplement and the calendar": (
        _warehouse(
            _table("dim_customer"),
            supplements=[_supplement("DIM_DATE")],
            date_dimension=_CALENDAR,
        ),
        "dim_date",
        "DIM_DATE",
    ),
    "a table and the calendar": (
        _warehouse(_table("Dim_Date"), date_dimension=_CALENDAR),
        "dim_date",
        "Dim_Date",
    ),
    "columns of a supplement": (
        _warehouse(
            _table("dim_customer"), supplements=[_supplement("region", "code", "Code")]
        ),
        "code",
        "Code",
    ),
    "a query table and a table": (
        _warehouse(_table("dim_customer"), query_tables=[_query("DIM_customer")]),
        "dim_customer",
        "DIM_customer",
    ),
    "query tables": (
        _warehouse(_table("dim_customer"), query_tables=[_query("q"), _query("Q")]),
        "q",
        "Q",
    ),
    "source tables": (
        _source(_customers("customers"), {"name": "CUSTOMERS", "kind": "order"}),
        "customers",
        "CUSTOMERS",
    ),
    "a source table and the event log": (
        _source(_customers("Versions"), log="versions"),
        "Versions",
        "versions",
    ),
    "source columns, both renamed": (
        _source(
            _customers("customers", {"prop__segment": "xid", "created_sim_time": "XID"})
        ),
        "xid",
        "XID",
    ),
    "a renamed source column and a default": (
        _source(_customers("customers", {"prop__segment": "ID"})),
        "id",
        "ID",
    ),
    "base tables, both renamed": (
        _base(_renamed("customer", name="x"), _renamed("order", name="X")),
        "x",
        "X",
    ),
    "a renamed base table and a default": (
        _base(_renamed("customer", name="Order")),
        "order",
        "Order",
    ),
    "base columns": (
        _base(
            _renamed(
                "customer", columns={"prop__segment": "xid", "created_sim_time": "XID"}
            )
        ),
        "xid",
        "XID",
    ),
}


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
@pytest.mark.parametrize("case", _PAIRS)
def test_a_pair_is_refused_for_both_formats(
    bundle: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    case: str,
    fmt: str,
) -> None:
    """Before anything is written, with both names. Would catch a rule that one mode
    has and another has not, or that holds in one format only."""
    config, first, second = _PAIRS[case]
    code, out = _export(bundle, config, tmp_path, fmt)
    message = capsys.readouterr().err
    assert code == 1
    assert f"'{first}'" in message
    assert f"'{second}'" in message
    assert _CASE in message
    assert not out.exists()


#: Pairs that load, and that only the plan over the bundle can find.
_AFTER_LOAD = [
    "a source table and the event log",
    "source columns, both renamed",
    "a renamed base table and a default",
    "base columns",
]


@pytest.mark.parametrize("case", ["declared tables", *_AFTER_LOAD])
def test_a_pair_is_refused_in_a_first_portion(
    bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str
) -> None:
    """Would catch a portion that writes, and leaves a target that no later one can
    go on with."""
    config, first, second = _PAIRS[case]
    portions = {**config, "incremental": {"period": "day"}}
    code, out = _export(bundle, portions, tmp_path, "duckdb", "--next")
    message = capsys.readouterr().err
    assert code == 1
    assert f"'{first}'" in message
    assert f"'{second}'" in message
    assert _CASE in message
    assert not out.exists()


@pytest.mark.parametrize("case", [case for case in _AFTER_LOAD if "source" in case])
def test_a_pair_is_refused_when_a_playback_opens(bundle: Path, case: str) -> None:
    """Would catch a playback that opens and fails at the first question. A
    warehouse's pairs do not load, and base has no playback."""
    config = ExportConfig.model_validate({"title": "Alike", **_PAIRS[case][0]})
    with open_emit(bundle) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        with pytest.raises(ExportError, match=_CASE):
            open_shaped_playback(emit, config, anchor, discard_notice_sink)


def test_a_corrupted_column_that_takes_a_default_name_needs_a_rename(
    bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A drift to `prop__ID` makes the column `ID` beside the table's own `id`. Would
    catch a refusal that no `rename` can answer."""
    corrupt = tmp_path / "corrupt.yaml"
    drift = {
        "kind": "schema_drift",
        "name": "to_id",
        "target": {"table": "records__customer"},
        "rename_to": {"prop__segment": "prop__ID"},
    }
    corrupt.write_text(yaml.safe_dump({"seed": 7, "operations": [drift]}))
    broken = tmp_path / "broken"
    assert (
        main(["corrupt", str(bundle), "--config", str(corrupt), "--out", str(broken)])
        == 0
    )
    capsys.readouterr()

    code, out = _export(broken, _source(_customers("customers")), tmp_path, "duckdb")
    message = capsys.readouterr().err
    assert code == 1
    assert "'id', 'ID'" in message
    assert "resolve via rename" in message
    assert not out.exists()

    renamed = _source(_customers("customers", {"prop__ID": "segment"}))
    code, out = _export(broken, renamed, tmp_path, "duckdb")
    assert code == 0
    with duckdb.connect(str(out), read_only=True) as conn:
        columns = [row[0] for row in conn.execute("DESCRIBE customers").fetchall()]
    assert "id" in columns
    assert "segment" in columns
    assert "ID" not in columns


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_letters_beyond_a_to_z_keep_their_case(
    bundle: Path, tmp_path: Path, fmt: str
) -> None:
    """`ü` and `Ü` are two tables to DuckDB. Would catch a comparison by Python's lower
    case, which refuses a source export that works."""
    config = _source(_customers("ü"), {"name": "Ü", "kind": "order"})
    code, out = _export(bundle, config, tmp_path, fmt)
    assert code == 0
    if fmt == "csv":
        found = {path.stem for path in out.glob("*.csv")}
    else:
        with duckdb.connect(str(out), read_only=True) as conn:
            found = {name for (name,) in conn.execute("SHOW TABLES").fetchall()}
    assert found == {"ü", "Ü"}


_NEIGHBOURS: dict[str, tuple[_Config, set[str]]] = {
    "one letter more": (
        _warehouse(
            _table("dim_customer", "id", "ID_1"),
            _table("DIM_customer2", "id"),
            supplements=[
                _supplement("region", "code", "CODES"),
                _supplement("Regions"),
            ],
            query_tables=[_query("q"), _query("Q1")],
        ),
        {"dim_customer", "DIM_customer2", "region", "Regions", "q", "Q1"},
    ),
    "the calendar's name without a calendar": (
        _warehouse(_table("Dim_Date")),
        {"Dim_Date"},
    ),
    "one column name in two tables": (
        _warehouse(_table("dim_a", "id"), _table("dim_b", "ID")),
        {"dim_a", "dim_b"},
    ),
    "source": (
        _source(
            _customers("customers", {"prop__segment": "ID_1"}),
            {"name": "CUSTOMERS_1", "kind": "order"},
            log="versions",
        ),
        {"customers", "CUSTOMERS_1", "versions"},
    ),
}


@pytest.mark.parametrize("case", _NEIGHBOURS)
def test_the_nearest_names_are_allowed(bundle: Path, tmp_path: Path, case: str) -> None:
    """Would catch a rule that refuses more than two names that are one."""
    config, tables = _NEIGHBOURS[case]
    code, out = _export(bundle, config, tmp_path, "duckdb")
    assert code == 0
    with duckdb.connect(str(out), read_only=True) as conn:
        found = {name for (name,) in conn.execute("SHOW TABLES").fetchall()}
    assert found == tables


@pytest.mark.parametrize(
    "config",
    [
        _warehouse(_table("dim_customer"), _table("dim_customer")),
        _warehouse(_table("dim_customer", "id", "id")),
        _warehouse(_table("dim_customer"), supplements=[_supplement("r")] * 2),
        _warehouse(_table("dim_customer"), supplements=[_supplement("dim_customer")]),
        _warehouse(_table("dim_date"), date_dimension=_CALENDAR),
        _warehouse(_table("dim_customer"), query_tables=[_query("dim_customer")]),
        _source(_customers("customers"), _customers("customers")),
        _source(_customers("versions"), log="versions"),
        _source(_customers("customers", {"prop__segment": "id"})),
        _base(_renamed("customer", name="order")),
        _base(_renamed("customer", columns={"prop__segment": "id"})),
    ],
)
def test_a_name_written_twice_alike_is_not_explained_by_case(
    bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], config: _Config
) -> None:
    code, out = _export(bundle, config, tmp_path, "csv")
    message = capsys.readouterr().err
    assert code == 1
    assert "ERROR" in message
    assert _CASE not in message
    assert not out.exists()


@pytest.mark.parametrize(
    ("config", "name"),
    [
        (_warehouse(_table("_EXPORT_META")), "_EXPORT_META"),
        (
            _warehouse(
                _table("dim_customer"), supplements=[_supplement("_Export_Windows")]
            ),
            "_Export_Windows",
        ),
        (_source(_customers("_EXPORT_META")), "_EXPORT_META"),
        (_source(log="_Export_Meta"), "_Export_Meta"),
        (_base(_renamed("customer", name="_EXPORT_META")), "_EXPORT_META"),
        (
            _warehouse(_table("dim_customer", "id", "Last_Mutation_Sim_Time")),
            "Last_Mutation_Sim_Time",
        ),
        (
            _source(
                _customers("customers", {"prop__segment": "LAST_MUTATION_SIM_TIME"})
            ),
            "LAST_MUTATION_SIM_TIME",
        ),
        (
            _base(
                _renamed(
                    "customer", columns={"prop__segment": "LAST_MUTATION_SIM_TIME"}
                )
            ),
            "LAST_MUTATION_SIM_TIME",
        ),
    ],
)
def test_forges_own_names_are_refused_in_any_case(
    bundle: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    config: _Config,
    name: str,
) -> None:
    """Would catch `_EXPORT_META`, which a full export wrote and which the first
    portion into the same file would have taken for forge's own table."""
    code, out = _export(bundle, config, tmp_path, "csv")
    message = capsys.readouterr().err
    assert code == 1
    assert f"'{name}'" in message
    assert "reserved" in message
    assert not out.exists()
