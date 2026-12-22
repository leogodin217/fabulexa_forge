"""Ranges and drips of the clock-change world (`_support.clock_change_world`)
end where Portland's wall clock says, on both sides of both clock changes.

Before the fix a bound counted from the PDT start was an hour early from
November to March: `--to 2025-12-07T00:00:00` ended at 23:00 PST on the 6th, so
the invoice raised at 23:30 was left out, and a monthly drip delivered the
last half hour of November and of February in the following month.
"""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING

import pytest
from _support.clock_change_world import write_clock_change_world
from _support.duckdb_introspect import canonical_tables
from _support.notices import discard_notice_sink

from fabulexa_forge import cli
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import IncrementalFingerprintMismatch
from fabulexa_forge.incremental.cursor import csv_cursor_path
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

SOURCE: dict[str, object] = {
    "title": "Test export",
    "mode": "source",
    "source": {
        "tables": [
            {
                "name": "invoices",
                "kind": "invoice",
                "rename": {"prop__issued_on": "issued_at"},
                "render": {"prop__issued_on": {"instant": "timestamp"}},
            }
        ],
        "events": {
            "name": "versions",
            "sources": [{"kind": "invoice", "rename": {"issued_on": "issued_at"}}],
        },
    },
}
"""The invoices as they stand, and their audit log."""


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clock-change world."""
    return write_clock_change_world(tmp_path_factory.mktemp("clock") / "emit")


def _versions(out: Path) -> list[tuple[str, str]]:
    """(item_id, occurred_at) of every `versions.csv` row under `out`."""
    (path,) = out.rglob("versions.csv")
    with path.open(encoding="utf-8", newline="") as handle:
        return [(row["item_id"], row["occurred_at"]) for row in csv.DictReader(handle)]


def test_a_range_to_midnight_holds_the_last_hour_of_the_6th(
    world: Path, tmp_path: Path
) -> None:
    """`--to 2025-12-07T00:00:00` ends at Portland's midnight: i3, raised at
    23:30 on the 6th, is in; its change at 00:30 on the 7th is not."""
    config = tmp_path / "source.yaml"
    config.write_text(json.dumps(SOURCE), encoding="utf-8")
    out = tmp_path / "range"
    argv = ["export", str(world), str(config), str(out), "--fmt", "csv"]
    window = ["--from", "2025-12-05T00:00:00", "--to", "2025-12-07T00:00:00"]

    assert cli.main([*argv, *window]) == 0

    assert _versions(out) == [("i3", "2025-12-06 23:30:00")]


def _drip(world: Path, config: ExportConfig, warehouse: Path) -> list[list[tuple]]:
    """`--next` until drained; the `versions` rows each window adds, as
    (item_id, occurred_at) in `id` order."""
    added: list[list[tuple]] = []
    delivered = 0
    with open_emit(world) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        while (
            export_incremental_next(
                emit, config, warehouse, "duckdb", anchor, discard_notice_sink, None, ()
            ).status
            == "emitted"
        ):
            names, rows = canonical_tables(warehouse)["versions"]
            at = [names.index(column) for column in ("id", "item_id", "occurred_at")]
            log = sorted((row[at[0]], row[at[1]], str(row[at[2]])) for row in rows)
            added.append([(item, occurred) for _, item, occurred in log[delivered:]])
            delivered = len(log)
    return added


def test_a_monthly_drip_delivers_each_change_in_its_wall_clock_month(
    world: Path, tmp_path: Path
) -> None:
    """Each month's window holds the changes Portland's calendar puts in it:
    both 01:30s of 2 November and i2 (23:30 on 30 November) in November, i4
    (23:30 on 28 February) in February, either side of March's skipped hour
    in March."""
    config = ExportConfig.model_validate({**SOURCE, "incremental": {"period": "month"}})

    months = _drip(world, config, tmp_path / "drip.duckdb")

    assert months == [
        [("i1", "2025-10-31 10:00:00")],
        [
            ("i1", "2025-11-02 01:30:00"),
            ("i1", "2025-11-02 01:30:00"),
            ("i2", "2025-11-30 23:30:00"),
        ],
        [("i3", "2025-12-06 23:30:00"), ("i3", "2025-12-07 00:30:00")],
        [],
        [("i4", "2026-02-28 23:30:00")],
        [
            ("i5", "2026-03-08 01:59:59"),
            ("i5", "2026-03-08 03:00:00"),
            ("i6", "2026-03-09 00:30:00"),
        ],
    ]


def test_a_drip_begun_under_another_bound_rule_refuses_its_next_window(
    world: Path, tmp_path: Path
) -> None:
    """A drip whose cursor holds another fingerprint (one begun when forge
    counted wall clocks) is not continued: the refusal says why."""
    config = ExportConfig.model_validate({**SOURCE, "incremental": {"period": "month"}})
    out = tmp_path / "drip"
    with open_emit(world) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)

        def step() -> None:
            export_incremental_next(
                emit, config, out, "csv", anchor, discard_notice_sink, None, ()
            )

        step()
        cursor = csv_cursor_path(out)
        stored = json.loads(cursor.read_text(encoding="utf-8"))
        cursor.write_text(
            json.dumps({**stored, "fingerprint": "0" * 64}), encoding="utf-8"
        )
        with pytest.raises(IncrementalFingerprintMismatch, match="clock change"):
            step()
