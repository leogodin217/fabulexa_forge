"""saas-billing's two status tables, loaded month by month.

`dim_company` and `dim_user_status` as the committed config declares them, over
a small emit in which a company onboards and activates, and a seat is
provisioned and activated, on one day. Their versions are keyed by the instant,
so a monthly drip equals the full export. The same tables with day windows
repeat a key and refuse.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.duckdb_introspect import canonical_tables
from _support.emit_rows import history_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    OriginDecl,
    TypeDecl,
    enum_options,
    key_space,
    partition_key,
    prop_column,
    write_emit,
)
from qa._gate_runs import REPO_ROOT

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_CONFIG = REPO_ROOT / "docs" / "examples" / "saas-billing" / "dimensional.yaml"
_TABLES = ("dim_company", "dim_user_status")

_STATUSES = {
    "company": ("onboarding", "active", "cancelling", "cancelled"),
    "user": ("provisioned", "active", "offboarded"),
}

_CHANGES: dict[str, dict[str, tuple[str, ...]]] = {
    "company": {
        "CMP-00001": (
            "2026-01-04 11:08",
            "2026-01-04 15:18",
            "2026-01-29 19:22",
            "2026-02-01 00:00",
        ),
        "CMP-00002": ("2026-01-31 22:00", "2026-02-03 09:00"),
    },
    "user": {
        "USR-000001": ("2026-01-05 10:00", "2026-01-05 14:00", "2026-02-01 00:00"),
        "USR-000002": ("2026-01-31 23:00", "2026-02-02 08:00"),
    },
}
"""Per record, when it enters each status of its kind, in order. The tape runs
from 2026-01-01 through February."""

_MONTHS = 2


def _at(instant: str) -> int:
    """An instant as sim-time ns from the start of 2026."""
    elapsed = datetime.fromisoformat(instant) - datetime(2026, 1, 1)
    return int(elapsed.total_seconds()) * 1_000_000_000


@pytest.fixture(scope="module")
def emit_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The emit of `_CHANGES`."""
    rows: dict[str, list[dict[str, object]]] = {"history": []}
    for kind, records in _CHANGES.items():
        rows[f"records__{kind}"] = []
        for index, (minted, instants) in enumerate(records.items()):
            changes = list(zip(map(_at, instants), _STATUSES[kind], strict=False))
            record_id = f"{kind}-{index}"
            rows[f"records__{kind}"].append(
                {
                    **structural_row(
                        record_id, index, changes[0][0], changes[-1][0], "listed", None
                    ),
                    "presentation_id": minted,
                    "prop__status": changes[-1][1],
                }
            )
            rows["history"] += [
                history_row(kind, record_id, "status", *change) for change in changes
            ]
    dest = tmp_path_factory.mktemp("saas") / "emit"
    dest.mkdir()
    write_emit(
        dest,
        types=[
            TypeDecl(
                name=kind,
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(
                    prop_column(
                        "prop__status",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ),
                presentation_id_type="VARCHAR",
            )
            for kind in _CHANGES
        ],
        rows=rows,
        branches=[
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": _at("2026-03-01 00:00") - 1,
                "replication": "",
            }
        ],
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2026-01-01T00:00:00+00:00",
            },
            "enum_domains": {
                kind: {"status": enum_options(*statuses)}
                for kind, statuses in _STATUSES.items()
            },
            "presentation_keys": {
                kind: {
                    "key": partition_key(
                        key_space("counter", prefix=prefix, width=width, start=1)
                    )
                }
                for kind, prefix, width in (("company", "CMP-", 5), ("user", "USR-", 6))
            },
        },
    )
    return dest


def _committed(*, by_day: bool) -> ExportConfig:
    """The committed config's two status tables, dripped by month; `by_day`
    renders their windows as dates."""
    config = yaml.safe_load(_CONFIG.read_text(encoding="utf-8"))
    tables = [t for t in config["dimensional"]["tables"] if t["name"] in _TABLES]
    assert [t["name"] for t in tables] == list(_TABLES)
    for table in tables if by_day else ():
        for column in table["columns"]:
            if "scd_window" in column.get("derived", {}):
                bound = column["derived"]["scd_window"]
                column["derived"] = {"scd_window": {"bound": bound, "as": "date"}}
    return ExportConfig.model_validate(
        {
            "title": config["title"],
            "mode": "dimensional",
            "date_dimension": config["date_dimension"],
            "keys": {kind: config["keys"][kind] for kind in _CHANGES},
            "incremental": {"period": "month"},
            "dimensional": {"tables": tables},
        }
    )


def _next(emit_dir: Path, config: ExportConfig, warehouse: Path) -> str:
    """One `--next`; its outcome."""
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        return export_incremental_next(
            emit,
            config,
            warehouse,
            "duckdb",
            anchor,
            discard_notice_sink,
            None,
            supplements=(),
        ).status


def test_the_months_add_up_to_the_full_export(emit_dir: Path, tmp_path: Path) -> None:
    """January leaves three versions open that February closes; after the last
    month both tables equal the full export's."""
    config = _committed(by_day=False)
    full = tmp_path / "full.duckdb"
    with open_emit(emit_dir) as emit:
        anchor = resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)
        export_dimensional(
            emit, config, full, "duckdb", anchor, discard_notice_sink, None, ()
        )

    warehouse = tmp_path / "months.duckdb"
    outcomes = [_next(emit_dir, config, warehouse) for _ in range(_MONTHS + 1)]

    assert outcomes == ["emitted"] * _MONTHS + ["drained"]
    expected, loaded = canonical_tables(full), canonical_tables(warehouse)
    assert {name: len(expected[name][1]) for name in _TABLES} == {
        "dim_company": 6,
        "dim_user_status": 5,
    }
    assert {name: loaded[name] for name in _TABLES} == {
        name: expected[name] for name in _TABLES
    }


def test_day_windows_refuse_the_first_month(emit_dir: Path, tmp_path: Path) -> None:
    """By day, the company's two statuses of 2026-01-04 share one key."""
    with pytest.raises(
        ExportError,
        match=r"table 'dim_company': key \['company_id', 'valid_from'\] is not unique",
    ):
        _next(emit_dir, _committed(by_day=True), tmp_path / "days.duckdb")
