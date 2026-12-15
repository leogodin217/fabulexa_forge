"""Source state tables under `state` (Claims 10, 13, 14 and 34, source): a
state table holds the records its lifecycle selector selects at its horizon
— the records cells at the one-shot export, the as-of state at a drip
window's cutoff and at shaped playback's `state(T)` — a lifecycle's state
column is never a `where` key, and a marked bundle that lost the state
column empties the table with the absent-column notice.

Every case reads the ward world (`derivations.test_state_selected_at`'s
`write_ward_emit`: `patient` runs `visit` and `billing`; p1 arrived 0,
treated 30, discharged and deactivated 60; p2 arrived 0, treated 20,
re-entered arrived 50; p3 never started; p4 created 10, arrived 40; p5
created and arrived 70), or a `schema_drift` bundle of it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.notices import RecordingNoticeSink
from _support.source_export import (
    compile_source_horizon,
    compile_source_window,
    export_source_tables,
)
from _support.ward_world import WARD_IDS, WARD_KIND, write_ward_emit

from exporters._corrupted_bundles import unmarked_copy, write_drifted_bundle
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, SchemaDrift, Target
from fabulexa_forge.errors import SourceWhereColumnUnresolved, StateColumnAsWhereKey
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source.engine import build_source_query_specs
from fabulexa_forge.exporters.source.plan import build_source_plan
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

_ARRIVED = "arrived_patients"
_OTHERS = "other_patients"

_SPLIT: dict[str, object] = {
    "title": "Test export",
    "mode": "source",
    "source": {
        "tables": [
            {"name": _ARRIVED, "kind": WARD_KIND, "state": {"visit": ["arrived"]}},
            {
                "name": _OTHERS,
                "kind": WARD_KIND,
                "state": {"visit": {"not_in": ["arrived"]}},
            },
        ]
    },
}
"""An `ed_patients` / `inpatients`-style split: `[arrived]` and its
complement."""

_CREATED_AT = {"p1": 0, "p2": 0, "p3": 0, "p4": 10, "p5": 70}


@pytest.fixture(scope="module")
def ward_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ward world, written once per module."""
    return write_ward_emit(tmp_path_factory.mktemp("ward"))


def _ids(rows: list[dict[str, object]]) -> list[str]:
    """The `id` of every row, delivery order."""
    return [str(row["id"]) for row in rows]


def _assert_split(rows: dict[str, list[dict[str, object]]], horizon: int) -> None:
    """The split's two tables are disjoint and their union is every record
    created by `horizon`."""
    arrived, others = _ids(rows[_ARRIVED]), _ids(rows[_OTHERS])
    assert set(arrived).isdisjoint(others)
    assert sorted(arrived + others) == [
        record_id for record_id in WARD_IDS if _CREATED_AT[record_id] <= horizon
    ]


# ---------------------------------------------------------------------------
# The horizon: one-shot, drip window, shaped `state(T)` (Claims 13, 14)
# ---------------------------------------------------------------------------


def test_one_shot_split_holds_the_records_cells(
    ward_emit: Path, tmp_path: Path
) -> None:
    """At the one-shot export each table holds the records whose
    `prop__state__visit` cell its selector admits: disjoint, covering the
    kind, the re-entered p2 arrived and the deactivated p1 inactive."""
    rows = export_source_tables(ward_emit, _SPLIT, tmp_path / "o.duckdb").rows

    assert _ids(rows[_ARRIVED]) == ["p2", "p4", "p5"]
    assert _ids(rows[_OTHERS]) == ["p1", "p3"]
    assert [row["state__visit"] for row in rows[_OTHERS]] == ["discharged", None]
    assert [row["active"] for row in rows[_OTHERS]] == [False, True]
    _assert_split(rows, 100)


@pytest.mark.parametrize(
    ("end_ns", "arrived", "others"),
    [
        pytest.param(26, ["p1"], ["p2", "p3", "p4"], id="cutoff-25"),
        pytest.param(41, ["p4"], ["p1", "p2", "p3"], id="cutoff-40"),
        pytest.param(61, ["p2", "p4"], ["p1", "p3"], id="cutoff-60"),
    ],
)
def test_window_split_holds_the_records_selected_at_its_cutoff(
    end_ns: int, arrived: list[str], others: list[str], ward_emit: Path
) -> None:
    """Under a drip window each table holds the records selected at the
    window's cutoff (the history as-of state), not at the tape's end."""
    window = Window(index=None, start_ns=0, end_ns=end_ns, label="")

    rows = compile_source_window(ward_emit, _SPLIT, window).rows

    assert _ids(rows[_ARRIVED]) == arrived
    assert _ids(rows[_OTHERS]) == others
    _assert_split(rows, end_ns - 1)


def test_record_moving_between_cutoffs_changes_table(ward_emit: Path) -> None:
    """p1, arrived at the first window's cutoff and treated by the second's,
    leaves the `[arrived]` table and appears in its sibling's later snapshot
    (Claim 14)."""
    first = compile_source_window(
        ward_emit, _SPLIT, Window(index=None, start_ns=0, end_ns=26, label="")
    ).rows
    later = compile_source_window(
        ward_emit, _SPLIT, Window(index=None, start_ns=26, end_ns=41, label="")
    ).rows

    assert "p1" in _ids(first[_ARRIVED])
    assert "p1" not in _ids(first[_OTHERS])
    assert "p1" not in _ids(later[_ARRIVED])
    assert "p1" in _ids(later[_OTHERS])


@pytest.mark.parametrize(
    ("at_sim_time", "arrived", "others"),
    [
        pytest.param(25, ["p1"], ["p2", "p3", "p4"], id="T-25"),
        pytest.param(50, ["p2", "p4"], ["p1", "p3"], id="T-50-re-entry"),
    ],
)
def test_shaped_state_split_holds_the_records_selected_at_t(
    at_sim_time: int, arrived: list[str], others: list[str], ward_emit: Path
) -> None:
    """Shaped playback's `state(T)` compile holds the records selected at T,
    inclusive (p2 re-enters `arrived` at 50)."""
    rows = compile_source_horizon(ward_emit, _SPLIT, at_sim_time).rows

    assert _ids(rows[_ARRIVED]) == arrived
    assert _ids(rows[_OTHERS]) == others
    _assert_split(rows, at_sim_time)


@pytest.mark.parametrize(
    ("at_sim_time", "expected"),
    [
        pytest.param(59, [], id="before-discharge"),
        pytest.param(60, [("p1", False)], id="at-discharge"),
    ],
)
def test_selected_record_deactivated_by_t_renders_inactive(
    at_sim_time: int, expected: list[tuple[str, bool]], ward_emit: Path
) -> None:
    """A record selected at T and deactivated at or before T renders
    `active = false`."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "discharged",
                    "kind": WARD_KIND,
                    "state": {"visit": ["discharged"]},
                }
            ]
        },
    }

    rows = compile_source_horizon(ward_emit, config, at_sim_time).rows

    assert [(row["id"], row["active"]) for row in rows["discharged"]] == expected


def test_two_lifecycles_and_join(ward_emit: Path, tmp_path: Path) -> None:
    """Two `state` entries AND-join: arrived on `visit` and open on
    `billing`."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "waiting",
                    "kind": WARD_KIND,
                    "state": {"visit": ["arrived"], "billing": ["open"]},
                }
            ]
        },
    }

    rows = export_source_tables(ward_emit, config, tmp_path / "o.duckdb").rows

    assert _ids(rows["waiting"]) == ["p4", "p5"]


# ---------------------------------------------------------------------------
# A lifecycle's state column as a `where` key (Claim 10, source)
# ---------------------------------------------------------------------------


def _plan_rows(
    emit_dir: Path, config: dict[str, object], notice_sink: RecordingNoticeSink
) -> dict[str, list[tuple[object, ...]]]:
    """Plan and compile `config` over `emit_dir` the way the one-shot export
    does, delivering plan notices to `notice_sink`; each table's rows.

    Args:
        emit_dir: The emit or bundle directory.
        config: The export config as an author writes it.
        notice_sink: Receiver for the plan notices.

    Returns:
        Output table -> its rows, render order.
    """
    parsed = ExportConfig.model_validate(config)
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        assert anchor is not None, "the ward world declares a runtime block"
        plan = build_source_plan(
            emit,
            parsed,
            anchor,
            resolve_election(emit.sidecar, parsed.keys),
            notice_sink,
        )
        return {
            spec.table_name: list(emit.query(spec.sql, ()))
            for spec in build_source_query_specs(plan)
        }


@pytest.mark.parametrize(
    "population",
    [
        pytest.param({"kind": WARD_KIND}, id="state-table"),
        pytest.param(
            {"membership": {"kind": WARD_KIND, "property": "roles__bound"}},
            id="junction-owner-side",
        ),
    ],
)
def test_state_column_as_where_key_refused(
    population: dict[str, object], ward_emit: Path
) -> None:
    """`prop__state__visit` in `where` is refused with StateColumnAsWhereKey,
    naming the `state` form — before the not-constant gate, on a state table
    and a junction's owner side alike."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {"name": "t", **population, "where": {"prop__state__visit": "arrived"}}
            ]
        },
    }

    with pytest.raises(StateColumnAsWhereKey) as excinfo:
        _plan_rows(ward_emit, config, RecordingNoticeSink())

    assert str(excinfo.value) == (
        "source.tables[t].where.prop__state__visit: select the state of lifecycle"
        " 'visit' with `state: {visit: …}`"
    )


# ---------------------------------------------------------------------------
# A dropped state column on a corrupted bundle (Claim 34, source table)
# ---------------------------------------------------------------------------

_VISIT_DROPPED = SchemaDrift(
    kind="schema_drift",
    target=Target(table=f"records__{WARD_KIND}"),
    drop=["prop__state__visit"],
)


@pytest.fixture(scope="module")
def visit_dropped(ward_emit: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ward world with `prop__state__visit` dropped by a `corrupt` run: a
    marked bundle."""
    return write_drifted_bundle(
        ward_emit, _VISIT_DROPPED, tmp_path_factory.mktemp("drifted") / "bundle"
    )


def test_dropped_state_column_empties_table_with_notice(visit_dropped: Path) -> None:
    """On the marked bundle a table whose `state` names the dropped column's
    lifecycle has no row, and one notice names the unit and the column; a
    sibling table without `state` keeps every row."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {"name": "arrived", "kind": WARD_KIND, "state": {"visit": ["arrived"]}},
                {"name": "everyone", "kind": WARD_KIND},
            ]
        },
    }
    sink = RecordingNoticeSink()

    rows = _plan_rows(visit_dropped, config, sink)

    assert rows["arrived"] == []
    assert len(rows["everyone"]) == len(WARD_IDS)
    expected: list[Notice] = [
        column_absent_notice(
            f"records__{WARD_KIND}",
            "prop__state__visit",
            "table 'arrived' (state)",
            MATCHES_NO_ROW,
        )
    ]
    assert [
        notice
        for notice in sink.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ] == expected


def test_dropped_state_column_on_unmarked_bundle_refused(visit_dropped: Path) -> None:
    """The same bundle with its marker removed refuses the `state` entry as
    an absent `where` key is refused (SourceWhereColumnUnresolved)."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {"name": "arrived", "kind": WARD_KIND, "state": {"visit": ["arrived"]}}
            ]
        },
    }

    with pytest.raises(SourceWhereColumnUnresolved) as excinfo:
        _plan_rows(unmarked_copy(visit_dropped), config, RecordingNoticeSink())

    assert str(excinfo.value) == (
        "table 'arrived': state key 'visit' reads column 'prop__state__visit',"
        f" which is not a records column of kind '{WARD_KIND}'"
    )
