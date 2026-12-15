"""Source events sources under `state` (Claims 18 and 34, events sources):
a records events source logs a record's events while its lifecycle selector
selects it — `create` with `[null, value]` on entering, `destroy` with
`[value, null]` on leaving, the soft-delete `update` on a deactivation while
selected (state-selection.md's event table) — its `id`s are the same in every drip
window (prefix stability), and a marked bundle that lost the state column empties
the source with the absent-column notice. `state` on a membership events
source is refused at parse.

Every case reads the ward world (`derivations.test_state_selected_at`'s
`write_ward_emit`: `patient` runs `visit` and `billing`; p1 arrived 0,
treated 30, discharged and deactivated 60; p2 arrived 0, treated 20,
re-entered arrived 50; p3 never started; p4 created 10, arrived 40; p5
created and arrived 70), or a `schema_drift` bundle of it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.source_export import compile_source_window, export_source_tables
from _support.ward_world import WARD_IDS, WARD_KIND, write_ward_emit
from pydantic import ValidationError

from exporters._corrupted_bundles import write_drifted_bundle
from fabulexa_forge.config.models import ExportConfig, SchemaDrift, Target
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import (
    COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE,
    MATCHES_NO_ROW,
    column_absent_notice,
)

if TYPE_CHECKING:
    from pathlib import Path

_LOG = "audit_log"

_ED = "EdPatient"
_INPATIENT = "Inpatient"

_SPLIT_SOURCES: list[dict[str, object]] = [
    {"kind": WARD_KIND, "item_type": _ED, "state": {"visit": ["arrived"]}},
    {
        "kind": WARD_KIND,
        "item_type": _INPATIENT,
        "state": {"visit": {"not_in": ["arrived"]}},
    },
]
"""The ward kind split by `visit` into `[arrived]` and its complement."""

_OPEN = '"state__billing":[null,"open"],"run__billing":[null,"1"]'
"""The billing half of an entering `create` while billing is open, run 1."""

_LEFT_OPEN = '"state__billing":["open",null],"run__billing":["1",null]'
"""The billing half of a leaving `destroy` while billing is open, run 1."""

_DEACTIVATION = (
    '{"active":["true","false"],"deactivated_at":[null,"2024-01-01 00:00:00"]}'
)
"""p1's deactivation changeset at 60 ns (the log's default `timestamp`)."""

LogRow = tuple[int, str, str, str, str]
"""One log row: (id, item_type, item_id, event, changes)."""


@pytest.fixture(scope="module")
def ward_emit(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ward world, written once per module."""
    return write_ward_emit(tmp_path_factory.mktemp("ward"))


def _log_config(sources: list[dict[str, object]]) -> dict[str, object]:
    """A source config of one event log over `sources`."""
    return {
        "title": "Test export",
        "mode": "source",
        "source": {"events": {"name": _LOG, "sources": sources}},
    }


def _log_rows(rows: list[dict[str, object]]) -> list[LogRow]:
    """The log's rows as (id, item_type, item_id, event, changes)."""
    return [
        (
            int(str(row["id"])),
            str(row["item_type"]),
            str(row["item_id"]),
            str(row["event"]),
            str(row["changes"]),
        )
        for row in rows
    ]


def _export_log(
    emit_dir: Path, sources: list[dict[str, object]], out: Path
) -> list[LogRow]:
    """The one-shot export's log over `sources`, `id` order."""
    return _log_rows(
        export_source_tables(emit_dir, _log_config(sources), out).rows[_LOG]
    )


# ---------------------------------------------------------------------------
# Doc § 6's table in the log's `event` column (Claim 18)
# ---------------------------------------------------------------------------

_SPLIT_LOG: list[LogRow] = [
    (1, _ED, "p1", "create", '{"state__visit":[null,"arrived"],"run__visit":[null,"1"],'
     f"{_OPEN}}}"),
    (2, _ED, "p2", "create", '{"state__visit":[null,"arrived"],"run__visit":[null,"1"],'
     f"{_OPEN}}}"),
    (3, _INPATIENT, "p3", "create", '{"run__visit":[null,"0"],"run__billing":[null,"0"]}'),
    (4, _INPATIENT, "p4", "create", '{"run__visit":[null,"0"],"run__billing":[null,"0"]}'),
    (5, _ED, "p2", "destroy", '{"state__visit":["arrived",null],"run__visit":["1",null],'
     f"{_LEFT_OPEN}}}"),
    (6, _INPATIENT, "p2", "create", '{"state__visit":[null,"treated"],'
     f'"run__visit":[null,"1"],{_OPEN}}}'),
    (7, _ED, "p1", "destroy", '{"state__visit":["arrived",null],"run__visit":["1",null],'
     f"{_LEFT_OPEN}}}"),
    (8, _INPATIENT, "p1", "create", '{"state__visit":[null,"treated"],'
     f'"run__visit":[null,"1"],{_OPEN}}}'),
    (9, _ED, "p4", "create", '{"state__visit":[null,"arrived"],"run__visit":[null,"1"],'
     f"{_OPEN}}}"),
    (10, _INPATIENT, "p4", "destroy", '{"run__visit":["0",null],"run__billing":["0",null]}'),
    (11, _ED, "p2", "create", '{"state__visit":[null,"arrived"],"run__visit":[null,"2"],'
     '"state__billing":[null,"paid"],"run__billing":[null,"1"]}'),
    (12, _INPATIENT, "p2", "destroy", '{"state__visit":["treated",null],'
     f'"run__visit":["1",null],{_LEFT_OPEN}}}'),
    (13, _INPATIENT, "p1", "update", '{"state__visit":["treated","discharged"]}'),
    (14, _INPATIENT, "p1", "update", _DEACTIVATION),
    (15, _ED, "p5", "create", '{"state__visit":[null,"arrived"],"run__visit":[null,"1"],'
     f"{_OPEN}}}"),
]  # fmt: skip
"""The split's log over the whole tape. Created selected: `create` (p1, p2,
p5 in `EdPatient`; p3, p4 never started, in `Inpatient`); created unselected:
nothing (p3 in `EdPatient`). A move is a `destroy` in one source and a
`create` in the other at one instant (p2 at 20 and 50, p1 at 30, p4 at 40).
A change inside the selection is an `update` (p1 treated -> discharged); a
deactivation while selected the soft-delete `update` (p1 at 60); a
deactivation never selected nothing (`EdPatient` p1 at 60)."""


def test_split_log_renders_enter_exit_and_in_between(
    ward_emit: Path, tmp_path: Path
) -> None:
    """Doc § 6's table row by row in the log's `event` and `changes`:
    entering `create` with `[null, value]` for every audited non-NULL value,
    leaving `destroy` with `[value, null]` for every audited value non-NULL
    before it (Claim 18)."""
    assert _export_log(ward_emit, _SPLIT_SOURCES, tmp_path / "o.duckdb") == _SPLIT_LOG


def test_leaving_at_deactivation_is_one_destroy(
    ward_emit: Path, tmp_path: Path
) -> None:
    """A deactivation whose state change at t leaves the admitted states is
    one `destroy`, and no deactivation `update` follows it."""
    sources = [{"kind": WARD_KIND, "state": {"visit": ["arrived", "treated"]}}]

    rows = [
        row[3:]
        for row in _export_log(ward_emit, sources, tmp_path / "o.duckdb")
        if row[2] == "p1"
    ]

    assert rows == [
        (
            "create",
            f'{{"state__visit":[null,"arrived"],"run__visit":[null,"1"],{_OPEN}}}',
        ),
        ("update", '{"state__visit":["arrived","treated"]}'),
        (
            "destroy",
            f'{{"state__visit":["treated",null],"run__visit":["1",null],{_LEFT_OPEN}}}',
        ),
    ]


def test_entering_at_deactivation_is_create_then_update(
    ward_emit: Path, tmp_path: Path
) -> None:
    """A deactivation whose state change at t enters the admitted states is a
    `create` then the deactivation `update`, at consecutive `id`s."""
    sources = [{"kind": WARD_KIND, "state": {"visit": ["discharged"]}}]

    rows = _export_log(ward_emit, sources, tmp_path / "o.duckdb")

    assert rows == [
        (
            1,
            WARD_KIND,
            "p1",
            "create",
            f'{{"state__visit":[null,"discharged"],"run__visit":[null,"1"],{_OPEN}}}',
        ),
        (2, WARD_KIND, "p1", "update", _DEACTIVATION),
    ]


# ---------------------------------------------------------------------------
# Prefix stability under the incremental driver's windows (Claim 18)
# ---------------------------------------------------------------------------

_WINDOW_ENDS = (26, 41, 51, 61, 101)
"""Drip window ends: after p1's treatment, p4's arrival, p2's re-entry, p1's
discharge, and the tape's end."""


def test_windowed_log_keeps_every_id(ward_emit: Path) -> None:
    """The split log's rows across the drip windows, concatenated, are the
    whole-tape log: every event keeps its `id` in the window that delivers
    it, though each window's horizon selects differently (Claim 18)."""
    delivered: list[LogRow] = []
    start = 0
    for end in _WINDOW_ENDS:
        window = Window(index=None, start_ns=start, end_ns=end, label="")
        tables = compile_source_window(ward_emit, _log_config(_SPLIT_SOURCES), window)
        delivered.extend(_log_rows(tables.rows[_LOG]))
        start = end

    assert delivered == _SPLIT_LOG


# ---------------------------------------------------------------------------
# A dropped state column on a corrupted bundle (Claim 34, events sources)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def visit_dropped(ward_emit: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ward world with `prop__state__visit` dropped by a `corrupt` run: a
    marked bundle."""
    drift = SchemaDrift(
        kind="schema_drift",
        target=Target(table=f"records__{WARD_KIND}"),
        drop=["prop__state__visit"],
    )
    return write_drifted_bundle(
        ward_emit, drift, tmp_path_factory.mktemp("drifted") / "bundle"
    )


def test_dropped_state_column_logs_nothing(visit_dropped: Path, tmp_path: Path) -> None:
    """On the marked bundle a records events source whose `state` names the
    dropped column's lifecycle logs no event."""
    sources = [{"kind": WARD_KIND, "state": {"visit": ["arrived"]}}]

    rows = _export_log(visit_dropped, sources, tmp_path / "o.duckdb")

    assert rows == []


def test_dropped_state_column_empties_source_with_notice(
    visit_dropped: Path, tmp_path: Path
) -> None:
    """On the marked bundle a records events source whose `state` names the
    dropped column's lifecycle logs nothing, one notice names it, and the
    gate counts it disjoint from an unselected sibling of the same kind,
    which logs every record's creation."""
    sources = [
        {"kind": WARD_KIND, "item_type": _ED, "state": {"visit": ["arrived"]}},
        {"kind": WARD_KIND, "item_type": "everyone", "only": ["run__billing"]},
    ]

    tables = export_source_tables(
        visit_dropped, _log_config(sources), tmp_path / "o.duckdb"
    )

    rows = _log_rows(tables.rows[_LOG])
    assert {row[1] for row in rows} == {"everyone"}
    assert [row[2] for row in rows if row[3] == "create"] == list(WARD_IDS)
    assert [
        notice
        for notice in tables.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ] == [
        column_absent_notice(
            f"records__{WARD_KIND}",
            "prop__state__visit",
            "events source #1 (state)",
            MATCHES_NO_ROW,
        )
    ]


# ---------------------------------------------------------------------------
# `state` on a membership events source (parse)
# ---------------------------------------------------------------------------


def test_state_on_membership_events_source_refused_at_parse() -> None:
    """A membership events source takes no `state`: refused at parse at the
    source's `state` path, naming the `where` form."""
    config = _log_config(
        [
            {
                "membership": {"kind": WARD_KIND, "property": "roles__bound"},
                "state": {"visit": ["arrived"]},
            }
        ]
    )

    with pytest.raises(ValidationError) as excinfo:
        ExportConfig.model_validate(config)

    assert "source.events.sources.0.state" in str(excinfo.value)
    assert (
        "`state` selects records; on a membership unit select with `where` over"
        " element fields"
    ) in str(excinfo.value)
