"""The `TableShape` each source table is stamped with: a state table's, a
junction's with the delivered names of its interval's bounds, the event log's,
and whether the config selects their rows. Base's one form is here too.

Every case reads the stamp off a compile or a windowed export of the ward
world (`write_ward_emit`): one kind, its two lifecycles and its
`roles__bound` collection.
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
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.base.engine import build_base_query_specs
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.query_spec import TableShape
from fabulexa_forge.exporters.source.engine import build_source_query_specs
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.incremental.driver import export_window
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.emit import Emit

_TABLE = "ward_table"
_LOG = "audit_log"

_WINDOW = Window(index=None, start_ns=0, end_ns=101, label="range")
"""A range over the ward's whole tape."""

_RECORDS: dict[str, object] = {"kind": WARD_KIND}
_MEMBERSHIP: dict[str, object] = {
    "membership": {"kind": WARD_KIND, "property": "roles__bound"}
}

_WALK_IN: dict[str, object] = {"where": {"origin": "arrives:walk_in"}}
_ARRIVED: dict[str, object] = {"state": {"visit": "arrived"}}
_ABSENT: dict[str, object] = {"where": ABSENT_WHERE}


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


def _config(
    tables: Sequence[Mapping[str, object]] = (),
    log_sources: Sequence[Mapping[str, object]] = (),
) -> ExportConfig:
    """A source export config of `tables`, with an event log over
    `log_sources` when any are given."""
    source: dict[str, object] = {"tables": list(tables)}
    if log_sources:
        source["events"] = {"name": _LOG, "sources": list(log_sources)}
    return ExportConfig.model_validate(
        {"title": "Test export", "mode": "source", "source": source}
    )


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The ward's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def _compiled_shape(emit_dir: Path, config: ExportConfig) -> TableShape:
    """The shape the full-export compile stamps on `config`'s one output."""
    with open_emit(emit_dir) as emit:
        plan = build_source_plan(
            emit,
            config,
            _anchor(emit),
            resolve_election(emit.sidecar, None),
            discard_notice_sink,
        )
    (spec,) = build_source_query_specs(plan)
    return spec.shape


# ---------------------------------------------------------------------------
# Form and bounds
# ---------------------------------------------------------------------------


def test_state_table_holds_current_records(ward_bundles: dict[str, Path]) -> None:
    """A state table names no bound, though it delivers a start and an end."""
    table = {
        "name": _TABLE,
        **_RECORDS,
        "columns": ["created_sim_time", "deactivated_at"],
    }

    shape = _compiled_shape(ward_bundles["clean"], _config([table]))

    assert shape == bare_shape("current_records")


@pytest.mark.parametrize(
    ("selection", "form", "start", "end"),
    [
        pytest.param({}, "link_span", "joined_at", "left_at", id="default_names"),
        pytest.param(
            {"rename": {"joined_sim_time": "since", "left_sim_time": "until"}},
            "link_span",
            "since",
            "until",
            id="both_renamed",
        ),
        pytest.param(
            {"ignore": ["left_sim_time"], "rename": {"joined_sim_time": "since"}},
            "link_span",
            "since",
            None,
            id="no_end",
        ),
        pytest.param(
            {"ignore": ["joined_sim_time"], "rename": {"left_sim_time": "until"}},
            "link_span",
            None,
            "until",
            id="no_start",
        ),
        pytest.param({"columns": ["elem__run"]}, "link", None, None, id="neither"),
    ],
)
def test_junction_names_its_delivered_bounds(
    ward_bundles: dict[str, Path],
    selection: dict[str, object],
    form: Literal["link", "link_span"],
    start: str | None,
    end: str | None,
) -> None:
    """A junction spans time when it delivers either bound, under the bound's
    output name; delivering neither makes it a plain link."""
    table = {"name": _TABLE, **_MEMBERSHIP, **selection}

    shape = _compiled_shape(ward_bundles["clean"], _config([table]))

    assert shape == TableShape(form=form, start=start, end=end, selected=False)


# ---------------------------------------------------------------------------
# Selected rows
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bundle", "source", "selected"),
    [
        pytest.param("clean", {**_RECORDS, **_WALK_IN}, True, id="state_table_where"),
        pytest.param("clean", {**_RECORDS, **_ARRIVED}, True, id="state_table_state"),
        pytest.param(
            "marked", {**_RECORDS, **_ABSENT}, True, id="state_table_where_key_absent"
        ),
        pytest.param(
            "visit_dropped",
            {**_RECORDS, **_ARRIVED},
            True,
            id="state_table_state_column_absent",
        ),
        pytest.param("marked", _RECORDS, False, id="state_table_marked_unselected"),
        pytest.param(
            "clean", {**_MEMBERSHIP, **_WALK_IN}, True, id="junction_owner_where"
        ),
        pytest.param(
            "clean",
            {**_MEMBERSHIP, "where": {"elem__lifecycle": "visit"}},
            True,
            id="junction_element_where",
        ),
        pytest.param(
            "marked", {**_MEMBERSHIP, **_ABSENT}, True, id="junction_where_key_absent"
        ),
        pytest.param("marked", _MEMBERSHIP, False, id="junction_marked_unselected"),
    ],
)
def test_selected_says_whether_the_config_selects_rows(
    ward_bundles: dict[str, Path],
    bundle: str,
    source: dict[str, object],
    selected: bool,
) -> None:
    """True under `where`, `state` and a predicate a marked bundle emptied."""
    config = _config([{"name": _TABLE, **source}])

    assert _compiled_shape(ward_bundles[bundle], config).selected is selected


@pytest.mark.parametrize(
    ("bundle", "sources", "selected"),
    [
        pytest.param("clean", [_RECORDS, _MEMBERSHIP], False, id="none_filtered"),
        pytest.param(
            "clean", [{**_RECORDS, **_WALK_IN}, _MEMBERSHIP], True, id="first_where"
        ),
        pytest.param(
            "clean", [_RECORDS, {**_MEMBERSHIP, **_WALK_IN}], True, id="last_where"
        ),
        pytest.param(
            "clean", [{**_RECORDS, **_ARRIVED}, _MEMBERSHIP], True, id="one_state"
        ),
        pytest.param(
            "marked",
            [_RECORDS, {**_MEMBERSHIP, **_ABSENT}],
            True,
            id="one_where_key_absent",
        ),
    ],
)
def test_event_log_is_selected_when_any_source_is(
    ward_bundles: dict[str, Path],
    bundle: str,
    sources: list[dict[str, object]],
    selected: bool,
) -> None:
    """The log is a change log; one filtered source among several is enough
    for it to leave records out."""
    shape = _compiled_shape(ward_bundles[bundle], _config(log_sources=sources))

    assert shape == TableShape(
        form="change_log", start=None, end=None, selected=selected
    )


# ---------------------------------------------------------------------------
# Windowed reports
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["csv", "duckdb"])
def test_windowed_report_keeps_the_shapes_and_has_no_upsert_key(
    ward_bundles: dict[str, Path], tmp_path: Path, fmt: Literal["csv", "duckdb"]
) -> None:
    """Source replaces its tables and appends its log, so no report carries an
    upsert key; each carries its compile's shape."""
    config = _config(
        [
            {"name": "patients", **_RECORDS, **_WALK_IN},
            {"name": "roles", **_MEMBERSHIP},
        ],
        [_RECORDS],
    )

    with open_emit(ward_bundles["clean"]) as emit:
        exported = export_window(
            emit,
            config,
            tmp_path / f"range.{fmt}",
            fmt,
            _anchor(emit),
            _WINDOW,
            None,
            discard_notice_sink,
            overlay=None,
            supplements=(),
        )

    assert {
        table.name: (table.write_mode, table.upsert_key, table.shape)
        for table in exported.report.tables
    } == {
        "patients": (
            "replace",
            None,
            TableShape(form="current_records", start=None, end=None, selected=True),
        ),
        "roles": (
            "replace",
            None,
            TableShape(
                form="link_span", start="joined_at", end="left_at", selected=False
            ),
        ),
        _LOG: ("append", None, bare_shape("change_log")),
    }


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("window", [None, _WINDOW], ids=["full", "range"])
def test_base_tables_hold_every_record(
    ward_bundles: dict[str, Path], window: Window | None
) -> None:
    """Base has one form, on a full and on a windowed compile."""
    config = ExportConfig(title="Test export", mode="base")
    with open_emit(ward_bundles["clean"]) as emit:
        specs = build_base_query_specs(
            emit, config, _anchor(emit), window, discard_notice_sink
        )

    assert [spec.shape for spec in specs] == [bare_shape("every_record")]
