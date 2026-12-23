"""Same-instant ties in the source event log (Claims 12 and 13).

The derivations doc (`docs/architecture/derivations.md` § Same-instant ties) gives the rule: an instant where a change-scope property has k
`history` rows yields k fold sub-events in tie order (NULLs first, then values
descending as VARCHAR, the as-of winner last), and the source log renders
every fold `update`, an empty one as `changes = {}` with its own `id`
(Decision 13).

The bundles are corrupt runs over the spanning fixture
(`SPANNING_TIE_BUNDLES`): `collide_o01` moves o01's `delivered@60` onto 30,
so o01 reads `placed@5, dispatched@30, delivered@30`; `duplicate_o02` writes
o02's `dispatched@30` twice. The drip test runs the windowed compile a
`--next` drip runs at each sim-time window of `_PERIOD_NS` and concatenates
the windows: the whole spanning tape lies inside one calendar day, and a
`--next` drip in the sim-time regime refuses the anchor a source export
requires, so the windows are built directly.

A tie resolved by chance would let a result-only test pass against an order
missing `tie_ordinal`: on a bundle this small every stage hands its rows on
already in tie order. Each tie test therefore also runs with the log's fold
handing its rows on in reverse tie order (`ties_reversed_fold`, against the
pairing window) and each records arm handing its rows on reversed
(`reversed_arm`, against the `id` key): the log must order by `tie_ordinal`
itself.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
import yaml
from _support.corrupt_runs import write_spanning_tie_bundles
from _support.fold_order import ties_reversed_fold
from _support.notices import discard_notice_sink

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.exporters.source import events
from fabulexa_forge.exporters.source.engine import build_windowed_source_query_specs
from fabulexa_forge.exporters.source.events import build_event_log_sql
from fabulexa_forge.exporters.source.plan import build_source_plan
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.reader.emit import open_emit

from ._event_log_helpers import changes_of, event_log_rows, staged_log_rows

if TYPE_CHECKING:
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.reader.emit import Emit

_SEED = 1
_STATE = "state__fulfilment"

_PERIOD_NS = 20
"""The drip's sim-time period: windows [0, 20), [20, 40), … — the tie at 30
falls inside the second."""

_TAPE_END = 100
"""The spanning fixture's `slice_at`; the last window reaches past it."""

_CONFIG = ExportConfig.model_validate(
    yaml.safe_load(
        """
title: Test export
mode: source
source:
  events:
    name: log
    sources:
      - kind: order
"""
    )
)

LogRows = list[dict[str, object]]

_BUILD_RECORDS_ARM_SQL = events._build_records_arm_sql


def reversed_arm(*args: Any, **kwargs: Any) -> str:
    """A records arm of the log, its rows handed on in reverse order."""
    arm = _BUILD_RECORDS_ARM_SQL(*args, **kwargs)
    return (
        'SELECT * EXCLUDE ("_arm_position") FROM (SELECT *,'
        ' row_number() OVER () AS "_arm_position"'
        f' FROM ({arm}) AS "_arm") ORDER BY "_arm_position" DESC'
    )


@pytest.fixture(params=["as_built", "ties_reversed"])
def fold_order(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """The log's fold and arms as built, or handing their rows on reversed."""
    if request.param == "ties_reversed":
        monkeypatch.setattr(events, "build_row_state_events_sql", ties_reversed_fold)
        monkeypatch.setattr(events, "_build_records_arm_sql", reversed_arm)


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean spanning fixture, its o01 collide and its o02 duplicate."""
    return write_spanning_tie_bundles(
        tmp_path_factory.mktemp("source_ties"),
        ("collide_o01", "duplicate_o02"),
        _SEED,
    )


def _anchor(emit: Emit) -> EffectiveAnchor:
    """The spanning fixture's own `runtime` anchor."""
    anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
    assert anchor is not None
    return anchor


def one_shot_log(emit_dir: Path) -> LogRows:
    """The one-shot event log of `_CONFIG` over the bundle, in `id` order."""
    with open_emit(emit_dir) as emit:
        plan = build_source_plan(
            emit,
            _CONFIG,
            _anchor(emit),
            resolve_election(emit.sidecar, _CONFIG.keys),
            discard_notice_sink,
        )
        assert plan.events is not None
        sql = build_event_log_sql(
            plan.sidecar, plan.fork_path, plan.events, plan.anchor
        )
        return staged_log_rows(emit, sql)


def drip_log(emit_dir: Path) -> LogRows:
    """The windowed event log over consecutive `_PERIOD_NS` windows to past
    the tape's end, concatenated in window order."""
    assert _CONFIG.source is not None and _CONFIG.source.events is not None
    rows: LogRows = []
    with open_emit(emit_dir) as emit:
        for start_ns in range(0, _TAPE_END + 1, _PERIOD_NS):
            window = Window(
                index=None, start_ns=start_ns, end_ns=start_ns + _PERIOD_NS, label=""
            )
            (spec,) = build_windowed_source_query_specs(
                emit,
                _CONFIG,
                _anchor(emit),
                resolve_election(emit.sidecar, _CONFIG.keys),
                window,
                discard_notice_sink,
                tables=[_CONFIG.source.events.name],
            )
            rows.extend(event_log_rows(emit, spec.sql))
    return rows


def updates_of(rows: LogRows, item_id: str) -> LogRows:
    """`item_id`'s `update` rows, in log order."""
    return [r for r in rows if r["item_id"] == item_id and r["event"] == "update"]


@pytest.mark.usefixtures("fold_order")
def test_collide_renders_two_updates_in_tie_order(bundles: dict[str, Path]) -> None:
    """Claim 12: o01's collide gives two updates at 30, `placed→dispatched`
    then `dispatched→delivered`, with consecutive ids."""
    rows = one_shot_log(bundles["collide_o01"])
    updates = updates_of(rows, "o01")
    assert [changes_of(row) for row in updates] == [
        {_STATE: ["placed", "dispatched"]},
        {_STATE: ["dispatched", "delivered"]},
    ]
    assert updates[0]["occurred_at"] == updates[1]["occurred_at"]
    assert updates[1]["id"] == updates[0]["id"] + 1
    assert [row["id"] for row in rows] == list(range(1, len(rows) + 1))


@pytest.mark.usefixtures("fold_order")
def test_duplicate_renders_an_empty_update_with_its_own_id(
    bundles: dict[str, Path],
) -> None:
    """Claim 13: o02's duplicate `dispatched@30` renders an update with
    `changes = {}` and its own id, right after the `placed→dispatched`
    update; ids stay dense."""
    rows = one_shot_log(bundles["duplicate_o02"])
    updates = updates_of(rows, "o02")
    assert [changes_of(row) for row in updates] == [
        {_STATE: ["placed", "dispatched"]},
        {},
    ]
    assert updates[1]["id"] == updates[0]["id"] + 1
    assert [row["id"] for row in rows] == list(range(1, len(rows) + 1))


def test_clean_log_has_no_empty_update(bundles: dict[str, Path]) -> None:
    """On the conformant fixture no update is empty: rendering every fold
    update changes nothing there."""
    rows = one_shot_log(bundles["clean"])
    assert all(changes_of(row) for row in rows if row["event"] == "update")


@pytest.mark.usefixtures("fold_order")
def test_drip_log_equals_the_one_shot_log(bundles: dict[str, Path]) -> None:
    """The collide's windowed log concatenated over sim-time windows equals
    the one-shot log, ids included, and keeps o01's sub-events in tie order."""
    one_shot = one_shot_log(bundles["collide_o01"])
    drip = drip_log(bundles["collide_o01"])
    assert drip == one_shot
    assert [changes_of(row) for row in updates_of(drip, "o01")] == [
        {_STATE: ["placed", "dispatched"]},
        {_STATE: ["dispatched", "delivered"]},
    ]
