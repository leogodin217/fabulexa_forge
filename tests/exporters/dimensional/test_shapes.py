"""The `TableShape` each dimensional table is stamped with: its form, the
delivered names of a history dimension's validity bounds, and whether its
config selects rows.

Every case but two reads the stamp off a compile or a windowed export of the
ward world (`write_ward_emit`). A history dimension delivering no `valid_from`
column is refused by the compile (`Scd2NeedsHistory` wants one in `key`), so
those two read `dimensional_shape` over the parsed declaration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import pytest
from _support.corrupted_marker import ABSENT_WHERE
from _support.notices import discard_notice_sink
from _support.table_shapes import bare_shape
from _support.ward_world import WARD_KIND

from exporters._corrupted_bundles import build_ward_bundles
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, TableDecl
from fabulexa_forge.exporters.dimensional.engine import build_query_specs
from fabulexa_forge.exporters.dimensional.shapes import dimensional_shape
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import TableShape
from fabulexa_forge.exporters.supplements import load_supplements
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.exporters.query_spec import TableForm, TableReport

_TABLE = "ward_table"

_ID: dict[str, object] = {"name": "id", "from": "record_id"}
_AT: dict[str, object] = {"name": "at", "from": "sim_time"}
_JOIN_INDEX: dict[str, object] = {"name": "join_index", "from": "join_index"}
_LIFECYCLE: dict[str, object] = {"name": "lifecycle", "from": "lifecycle"}
_RUN: dict[str, object] = {"name": "run", "from": "run"}
_VISIT: dict[str, object] = {"name": "visit", "from": "prop__state__visit"}

_GRAINS: dict[str, tuple[dict[str, object], list[dict[str, object]]]] = {
    "records": ({}, [_ID]),
    "history_point": ({"property": "state__visit"}, [_ID, _AT]),
    "history_interval": ({"property": "state__visit"}, [_ID, _AT]),
    "membership": ({"property": "roles__bound"}, [_ID, _JOIN_INDEX]),
    "journey": ({"lifecycles": ["visit"]}, [_ID, _LIFECYCLE, _RUN, _AT]),
}
"""Grain -> the source fields it requires over the ward kind, and the columns
that key one of its rows."""

_CALENDAR: dict[str, object] = {"from": "2024-01-01", "to": "2024-01-31"}
"""A `date_dimension` block, which any `date_ref` requires."""


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def ward_bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The ward world's `clean`, `marked` and `visit_dropped` emits."""
    return build_ward_bundles(tmp_path_factory.mktemp("ward_bundles"))


# ---------------------------------------------------------------------------
# Config builders and readers
# ---------------------------------------------------------------------------


def _grain_table(
    grain: str,
    *,
    name: str = _TABLE,
    role: str = "fact",
    scd: str | None = None,
    columns: Sequence[Mapping[str, object]] = (),
    **selection: object,
) -> dict[str, object]:
    """A table on `grain` over the ward kind, keyed by that grain's row key,
    then `columns`; `selection` adds to its source (`where`, `state`)."""
    fields, key_columns = _GRAINS[grain]
    return {
        "name": name,
        "role": role,
        "scd": scd,
        "source": {"grain": grain, "kind": WARD_KIND, **fields, **selection},
        "key": [column["name"] for column in key_columns],
        "columns": [*key_columns, *columns],
    }


def _history_table(
    bounds: Sequence[Mapping[str, object]], key_start: str, **selection: object
) -> dict[str, object]:
    """A type-2 dimension versioned by the visit state, its validity columns
    `bounds`, keyed by the record and `key_start`."""
    table = _grain_table(
        "records", role="dim", scd="type2", columns=[_VISIT, *bounds], **selection
    )
    return {**table, "key": ["id", key_start]}


def _bound(name: str, scd_window: object) -> dict[str, object]:
    """A column deriving one validity bound, in either `scd_window` spelling."""
    return {"name": name, "derived": {"scd_window": scd_window}}


def _as_date(bound: str) -> dict[str, object]:
    """The object spelling of a validity bound, rendered as a date."""
    return {"bound": bound, "as": "date"}


def _bound_date_ref(name: str, bound: str) -> dict[str, object]:
    """A calendar key on a validity bound."""
    return {"name": name, "date_ref": {"scd_window": bound}}


def _config(*tables: Mapping[str, object], **envelope: object) -> ExportConfig:
    """A dimensional export config of `tables`; `envelope` adds top-level
    blocks."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": list(tables)},
            **envelope,
        }
    )


def _compiled_shape(emit_dir: Path, table: Mapping[str, object]) -> TableShape:
    """The shape the full-export compile stamps on `table`."""
    config = _config(table, date_dimension=_CALENDAR)
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        (spec,) = build_query_specs(
            emit,
            config.dimensional,
            resolve_effective_anchor(emit.sidecar.runtime(), None, None, None),
            None,
            discard_notice_sink,
            None,
            election=resolve_election(emit.sidecar, None),
            tables=None,
        )
    return spec.shape


def _range_tables(
    emit_dir: Path,
    config: ExportConfig,
    out_dir: Path,
    fmt: Literal["csv", "duckdb"],
) -> dict[str, TableReport]:
    """Each table's report from one range export over the ward's whole tape,
    unanchored: the ward's instants lie nanoseconds apart, so a timestamp
    would give two versions of a record one `valid_from`."""
    with open_emit(emit_dir) as emit:
        exported = export_window(
            emit,
            config,
            out_dir / f"range.{fmt}",
            fmt,
            None,
            Window(index=None, start_ns=0, end_ns=101, label="range"),
            None,
            discard_notice_sink,
            overlay=None,
            supplements=load_supplements(config, out_dir),
        )
    return {table.name: table for table in exported.report.tables}


# ---------------------------------------------------------------------------
# Form
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "scd", "grain", "form"),
    [
        ("fact", None, "records", "fact"),
        ("fact", None, "history_point", "fact"),
        ("fact", None, "history_interval", "fact_span"),
        ("fact", None, "membership", "fact_span"),
        ("fact", None, "journey", "fact_span"),
        ("dim", None, "records", "dimension"),
        ("dim", None, "history_point", "dimension_other"),
        ("dim", None, "history_interval", "dimension_other"),
        ("dim", None, "membership", "dimension_other"),
        ("dim", None, "journey", "dimension_other"),
        ("dim", "type1", "records", "dimension"),
        ("dim", "type1", "history_point", "dimension_other"),
        ("dim", "type1", "history_interval", "dimension_other"),
        ("dim", "type1", "membership", "dimension_other"),
        ("dim", "type1", "journey", "dimension_other"),
    ],
)
def test_form_of_each_role_grain_and_scd(
    ward_bundles: dict[str, Path],
    role: str,
    scd: str | None,
    grain: str,
    form: TableForm,
) -> None:
    """Role, grain and `scd` decide the form; none of these names a bound.
    `type2` compiles on the records grain alone: the history dimension below."""
    table = _grain_table(grain, role=role, scd=scd)

    assert _compiled_shape(ward_bundles["clean"], table) == bare_shape(form)


# ---------------------------------------------------------------------------
# A history dimension's bounds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bounds", "key_start", "start", "end"),
    [
        pytest.param(
            [_bound("since", "valid_from"), _bound("until", "valid_to")],
            "since",
            "since",
            "until",
            id="bare_spelling_renamed",
        ),
        pytest.param(
            [
                _bound("since", _as_date("valid_from")),
                _bound("until", _as_date("valid_to")),
            ],
            "since",
            "since",
            "until",
            id="object_spelling_renamed",
        ),
        pytest.param(
            [_bound("since", "valid_from")], "since", "since", None, id="no_end"
        ),
        pytest.param(
            [
                _bound("until_day", _as_date("valid_to")),
                _bound("until", "valid_to"),
                _bound("since_day", _as_date("valid_from")),
                _bound("since", "valid_from"),
            ],
            "since",
            "since_day",
            "until_day",
            id="first_declared_of_each_bound",
        ),
        pytest.param(
            [
                _bound_date_ref("since_key", "valid_from"),
                _bound_date_ref("until_key", "valid_to"),
                _bound("since", "valid_from"),
            ],
            "since",
            "since",
            None,
            id="date_ref_is_no_bound",
        ),
    ],
)
def test_history_dimension_names_its_delivered_bounds(
    ward_bundles: dict[str, Path],
    bounds: list[dict[str, object]],
    key_start: str,
    start: str,
    end: str | None,
) -> None:
    """`start` and `end` are the output names of the validity columns."""
    shape = _compiled_shape(ward_bundles["clean"], _history_table(bounds, key_start))

    assert shape == TableShape(
        form="dimension_history", start=start, end=end, selected=False
    )


@pytest.mark.parametrize(
    ("bounds", "end"),
    [
        pytest.param([_bound("until", "valid_to")], "until", id="no_start"),
        pytest.param([_bound_date_ref("until_key", "valid_to")], None, id="neither"),
    ],
)
def test_history_dimension_without_a_start_column(
    bounds: list[dict[str, object]], end: str | None
) -> None:
    """A bound no column derives is None, and the form stays."""
    declared = TableDecl.model_validate(_history_table(bounds, "visit"))

    assert dimensional_shape(declared, False) == TableShape(
        form="dimension_history", start=None, end=end, selected=False
    )


# ---------------------------------------------------------------------------
# Selected rows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bundle", "table", "selected"),
    [
        pytest.param(
            "clean",
            _grain_table("records", where={"origin": "arrives:walk_in"}),
            True,
            id="records_where",
        ),
        pytest.param(
            "clean",
            _grain_table("history_interval", where={"value": "arrived"}),
            True,
            id="history_where",
        ),
        pytest.param(
            "clean",
            _grain_table("membership", where={"elem__lifecycle": "visit"}),
            True,
            id="membership_where",
        ),
        pytest.param(
            "clean",
            _grain_table("journey", where={"state": "arrived"}),
            True,
            id="journey_where",
        ),
        pytest.param(
            "clean",
            _grain_table("records", state={"visit": "arrived"}),
            True,
            id="state",
        ),
        pytest.param(
            "clean",
            _history_table(
                [_bound("since", "valid_from")],
                "since",
                where={"origin": "arrives:walk_in"},
            ),
            True,
            id="history_dimension_where",
        ),
        pytest.param(
            "marked",
            _grain_table("records", where=ABSENT_WHERE),
            True,
            id="where_key_the_bundle_lacks",
        ),
        pytest.param(
            "visit_dropped",
            _grain_table("records", state={"visit": "arrived"}),
            True,
            id="state_column_the_bundle_lacks",
        ),
        pytest.param("marked", _grain_table("records"), False, id="marked_unselected"),
        pytest.param(
            "visit_dropped",
            _grain_table("records", columns=[_VISIT]),
            False,
            id="only_an_output_column_the_bundle_lacks",
        ),
    ],
)
def test_selected_says_whether_the_config_selects_rows(
    ward_bundles: dict[str, Path],
    bundle: str,
    table: dict[str, object],
    selected: bool,
) -> None:
    """True under `where`, `state` and a predicate a marked bundle emptied; a
    lost output column leaves every row."""
    assert _compiled_shape(ward_bundles[bundle], table).selected is selected


# ---------------------------------------------------------------------------
# Windowed reports
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_windowed_report_carries_the_upsert_key_of_an_upsert_alone(
    ward_bundles: dict[str, Path], tmp_path: Path, fmt: Literal["csv", "duckdb"]
) -> None:
    """Each write mode side by side: the upserted history dimension reports
    its key and its shape, an appended and a replaced table no key."""
    config = _config(
        _history_table(
            [_bound("since", "valid_from"), _bound("until", "valid_to")], "since"
        ),
        _grain_table("history_point", name="fact_change"),
        _grain_table("records", name="dim_patient", role="dim", scd="type1"),
    )

    tables = _range_tables(ward_bundles["clean"], config, tmp_path, fmt)

    assert {
        name: (table.write_mode, table.upsert_key) for name, table in tables.items()
    } == {
        _TABLE: ("upsert", ("id", "since")),
        "fact_change": ("append", None),
        "dim_patient": ("replace", None),
    }
    assert tables[_TABLE].shape == TableShape(
        form="dimension_history", start="since", end="until", selected=False
    )


def test_calendar_and_side_table_forms(
    ward_bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The generated calendar and a supplement have forms of their own."""
    config = _config(
        _grain_table("records"),
        date_dimension=_CALENDAR,
        supplements=[
            {
                "name": "ward_code",
                "columns": {"code": "VARCHAR"},
                "rows": [{"code": "north"}],
            }
        ],
    )

    tables = _range_tables(ward_bundles["clean"], config, tmp_path, "duckdb")

    assert {name: table.shape for name, table in tables.items()} == {
        _TABLE: bare_shape("fact"),
        "dim_date": bare_shape("calendar"),
        "ward_code": bare_shape("side_table"),
    }
