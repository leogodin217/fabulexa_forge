"""The marked-times world: one small conformant emit whose `prop__` and `elem__`
times say in the sidecar what they hold (`time`), and its unmarked twin.

- `plan`, a dimension: `opened_on` (constant instant), `renews_on` (tracked
  instant), `notice` (tracked length) and `grace` (constant, `unit: ns`, never
  marked: the author did not say).
- `invoice`, a fact: `issued_on` (constant instant), `due_on` (tracked instant),
  `terms` (constant length) and `amount` (cents).
- `engine__queue` with its `waiters`: `enqueued_at` (instant) and
  `acquired_delay` (length, 90 seconds: whole in no unit `duration` has).

Day 0 is 2024-01-01 UTC and the trunk is sliced at day 40. The twins differ in
the `time` attributes of `base.json` alone.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    structural_row,
)
from _support.sidecar_builder import (
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    prop_column,
    write_emit,
)

if TYPE_CHECKING:
    from pathlib import Path

    from _support.sidecar_builder import TemporalClass

    Time = Literal["instant", "duration"]

DAY = 86_400_000_000_000
"""One day in nanoseconds."""

_ACQUIRED_DELAY = 90_000_000_000
_LISTED = (OriginDecl("listed", "listed"),)

MARKS: dict[tuple[str, str], str] = {
    ("records__plan", "prop__opened_on"): "instant",
    ("records__plan", "prop__renews_on"): "instant",
    ("records__plan", "prop__notice"): "duration",
    ("records__invoice", "prop__issued_on"): "instant",
    ("records__invoice", "prop__due_on"): "instant",
    ("records__invoice", "prop__terms"): "duration",
    ("membership__engine__queue__waiters", "elem__enqueued_at"): "instant",
    ("membership__engine__queue__waiters", "elem__acquired_delay"): "duration",
}
"""(table, column) -> its mark, in the marked twin."""


def _time(
    name: str,
    description: str,
    time: Time | None,
    marked: bool,
    temporal_class: TemporalClass = "constant",
) -> dict[str, object]:
    """One nanosecond property, with its mark in the marked twin."""
    return prop_column(
        f"prop__{name}",
        "BIGINT",
        history_tracked=temporal_class == "tracked",
        temporal_class=temporal_class,
        unit="ns",
        time=time if marked else None,
        description=description,
    )


def _element(name: str, time: Time, marked: bool) -> dict[str, object]:
    """One nanosecond element field, with its mark in the marked twin."""
    column: dict[str, object] = {"name": name, "type": "BIGINT", "unit": "ns"}
    return {**column, "time": time} if marked else column


def write_marked_times_emit(dest: Path, *, marked: bool = True) -> Path:
    """Write the world (module docstring) into `dest`, created if absent.

    Args:
        dest: The emit directory.
        marked: False for the twin whose sidecar says nothing of its times.

    Returns:
        `dest`.
    """
    dest.mkdir(parents=True, exist_ok=True)
    plan = TypeDecl(
        name="plan",
        role="dimension",
        origins=_LISTED,
        properties=(
            _time("opened_on", "When the plan began.", "instant", marked),
            _time("renews_on", "When it renews.", "instant", marked, "tracked"),
            _time("notice", "How early to cancel.", "duration", marked, "tracked"),
            _time("grace", "The grace of the plan.", None, marked),
        ),
    )
    invoice = TypeDecl(
        name="invoice",
        role="fact",
        origins=_LISTED,
        properties=(
            _time("issued_on", "When it was raised.", "instant", marked),
            _time("due_on", "When it is due.", "instant", marked, "tracked"),
            _time("terms", "How long there is to pay.", "duration", marked),
            prop_column(
                "prop__amount",
                "BIGINT",
                history_tracked=False,
                temporal_class="constant",
                unit="cents",
            ),
        ),
    )
    queue = EngineKindDecl(
        name="engine__queue",
        role="fact",
        description="Who waited, and for how long.",
        columns=(),
        element_columns={
            "waiters": (
                _element("elem__enqueued_at", "instant", marked),
                _element("elem__acquired_delay", "duration", marked),
                {"name": "elem__on_acquired_rule", "type": "VARCHAR"},
                *member_columns("subject", ("invoice",)),
            )
        },
    )
    write_emit(
        dest,
        types=(invoice, plan),
        engine_kinds=(queue,),
        rows={
            "records__plan": [
                {
                    **structural_row("p1", 0, 0, 10 * DAY, "listed", None),
                    "prop__opened_on": 0,
                    "prop__renews_on": 60 * DAY,
                    "prop__notice": 14 * DAY,
                    "prop__grace": 3 * DAY,
                }
            ],
            "records__invoice": [
                {
                    **structural_row("i1", 0, DAY, 2 * DAY, "listed", None),
                    "prop__issued_on": DAY,
                    "prop__due_on": 22 * DAY,
                    "prop__terms": 14 * DAY,
                    "prop__amount": 12000,
                }
            ],
            "records__engine__queue": [
                structural_row("q1", 0, 0, 3 * DAY, "engine", None)
            ],
            "membership__engine__queue__waiters": [
                membership_row(
                    "q1",
                    2 * DAY,
                    3 * DAY,
                    0,
                    {
                        "elem__enqueued_at": 2 * DAY,
                        "elem__acquired_delay": _ACQUIRED_DELAY,
                        "elem__on_acquired_rule": None,
                        "member__subject__kind": "invoice",
                        "member__subject__id": "i1",
                    },
                )
            ],
            "history": [
                history_row("invoice", "i1", "due_on", DAY, str(15 * DAY)),
                history_row("invoice", "i1", "due_on", 2 * DAY, str(22 * DAY)),
                history_row("plan", "p1", "renews_on", 0, str(30 * DAY)),
                history_row("plan", "p1", "renews_on", 10 * DAY, str(60 * DAY)),
                history_row("plan", "p1", "notice", 0, str(14 * DAY)),
            ],
        },
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 40 * DAY,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest
