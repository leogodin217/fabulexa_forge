"""Source's event log of a duplicated record: one changeset trail per copy
(Decision 27; claims 38, 55).

The `team` log audits `[name, status, shift]`, so its change scope is the
tracked `[status, shift]`. Over the bed world with `t001` duplicated (exact,
and with a `typo` on the copy's `prop__name`) the log gives 2 `create` and 4
`update` for `t001`: each copy's updates diff against that copy's previous
event, so no update carries a `name` change between the copies, and the
copies number in ordinal order. Two runs write byte-identical logs.
"""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING

import pytest
from _support.notices import discard_notice_sink
from derivations.test_fold_row_grain import (
    DUPLICATED_TEAM,
    TEAM_NAME,
    build_bed_worlds,
    typo_name,
)

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_LOG = "team_log"

_CONFIG = ExportConfig.model_validate(
    {
        "title": "Test export",
        "mode": "source",
        "source": {
            "events": {
                "name": _LOG,
                "sources": [{"kind": "team", "only": ["name", "status", "shift"]}],
            }
        },
    }
)


def export_log(emit_dir: Path, out: Path) -> Path:
    """Export the `team` log of `emit_dir` as CSV into `out` (created).

    Returns:
        The log's CSV file.
    """
    out.mkdir()
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_source(emit, _CONFIG, out, "csv", anchor, discard_notice_sink, None)
    return out / f"{_LOG}.csv"


def log_rows(path: Path) -> list[dict[str, str]]:
    """The log's rows, in file order."""
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def changes(row: dict[str, str]) -> dict[str, list[str | None]]:
    """One row's parsed `changes` object."""
    parsed: dict[str, list[str | None]] = json.loads(row["changes"])
    return parsed


def record_rows(rows: list[dict[str, str]], event: str) -> list[dict[str, str]]:
    """`t001`'s rows of `event`, in file order."""
    return [r for r in rows if r["item_id"] == DUPLICATED_TEAM and r["event"] == event]


def other_records(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """The rows of every record but `t001`, in file order, without `id`."""
    return [
        {k: v for k, v in r.items() if k != "id"}
        for r in rows
        if r["item_id"] != DUPLICATED_TEAM
    ]


@pytest.fixture(scope="module")
def worlds(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The clean bed world and its duplicated bundles."""
    return build_bed_worlds(tmp_path_factory.mktemp("event_log_copies"))


@pytest.fixture(scope="module")
def logs(
    worlds: dict[str, Path], tmp_path_factory: pytest.TempPathFactory
) -> dict[str, Path]:
    """Each world's exported log: `clean`, `exact`, `typo`, and a second run
    of each duplicated world (`<world>-again`)."""
    out = tmp_path_factory.mktemp("event_logs")
    runs = ["clean", "exact", "typo", "exact-again", "typo-again"]
    return {run: export_log(worlds[run.split("-")[0]], out / run) for run in runs}


def test_clean_log_gives_one_create_and_two_updates(logs: dict[str, Path]) -> None:
    """The clean world's `t001` trail: 1 `create`, 2 `update`."""
    rows = log_rows(logs["clean"])
    assert len(record_rows(rows, "create")) == 1
    assert len(record_rows(rows, "update")) == 2


@pytest.mark.parametrize("world", ["exact", "typo"])
def test_each_copy_diffs_against_itself(world: str, logs: dict[str, Path]) -> None:
    """Claims 38 and 55: 2 `create` and 4 `update`; the updates are the clean
    trail's `status` / `shift` changesets, each twice — no update carries
    `name`."""
    rows = log_rows(logs[world])
    clean_updates = [changes(r) for r in record_rows(log_rows(logs["clean"]), "update")]
    updates = [changes(r) for r in record_rows(rows, "update")]
    assert len(record_rows(rows, "create")) == 2
    assert len(updates) == 4
    assert sorted(map(json.dumps, updates)) == sorted(
        map(json.dumps, clean_updates * 2)
    )
    assert all(set(update) <= {"status", "shift"} for update in updates)


def test_copies_number_in_ordinal_order(
    logs: dict[str, Path], worlds: dict[str, Path]
) -> None:
    """The typo'd copies' `create` rows, in `id` order, carry their own
    `name`: the copy whose content sorts first (the lower ordinal) first."""
    creates = record_rows(log_rows(logs["typo"]), "create")
    names = [changes(r)["name"][1] for r in creates]
    assert names == sorted([TEAM_NAME, typo_name(worlds["typo"])])


def test_other_records_are_untouched(logs: dict[str, Path]) -> None:
    """Every row of another record is the clean log's, in the clean order."""
    clean = log_rows(logs["clean"])
    for world in ("exact", "typo"):
        assert other_records(log_rows(logs[world])) == other_records(clean)


@pytest.mark.parametrize("world", ["exact", "typo"])
def test_two_runs_are_byte_identical(world: str, logs: dict[str, Path]) -> None:
    """Claim 55: the duplicated world's log is deterministic, byte for byte."""
    assert logs[world].read_bytes() == logs[f"{world}-again"].read_bytes()
