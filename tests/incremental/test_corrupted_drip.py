"""Claim 51: a `--next` drip of a marked drifted bundle equals the one-shot.

For dimensional, source and base, a drip to drained of a bundle `corrupt`
marked (`base.json` carries `forge_corruption`) leaves a DuckDB warehouse
whose author tables equal the one-shot export of the same bundle (columns, and
rows in canonical order), and each drip invocation delivers exactly the
one-shot's `column-absent-from-corrupted-bundle` notices (decision 9: only
that code is compared; a source one-shot's `slice-only-column-omitted` notice
has no drip counterpart).

The dimensional config carries an append fact, so every window compiles both
horizons: the start horizon's plan notices must not reach the sink a second
time. The base cases include the loyalty-rename bundle: the renamed
history-tracked column has no `history` series, so it takes its records cell
at the tape's end (decision 19), which only the drip's final window reaches.

Windowing: the bed bundle resolves a runtime anchor, so its drips use the
calendar regime (`period: day`, four windows over its three-day tape), as the
recipe acceptance drips do. The spanning tape spans 0..100 ns inside one
calendar day, so the loyalty-rename drip passes no anchor and uses the
sim-time regime (`sim_period_ns: 40`, three windows), as the driver's base
drips do.

Bundles come from `_corrupted_bundles` (real `corrupt` runs).

the S5 design's Claim 25 (`docs/architecture/derivations.md`
§ The truncated-tape surface): a dimensional drip of a bundle whose references
are unresolved delivers, in every window, the foreign keys the one-shot export
carries. The bundle is the presentation variant after one corrupt run, seed 2:
order o01's `customer` mispointed to k02 (created at 15, after the first
window [0, 10) that delivers o01) and o02's dangled (`__dangling__0`, index
-1, minted key -1); o03 still names k01. A `filter`ed customer dimension
closes over k02 in that window as the one-shot does.

Claim 19 (§ Drips over a corrupted bundle; § Mechanism 3, Incremental): a
source and a base drip of the bed world with patient p001's tracked
`prop__status` cell nulled (`null_cells`; `slice_at` day 3, p001's series
`pending@day1, active@day2, discharged@day3`) equals the one-shot, and only
the window whose end passes `slice_at` shows the NULL cell: each earlier
window compiles over a truncated tape whose cells are `history`'s as-of. The
bed world drips in the calendar regime because source requires an anchor
(the spanning tape lies inside one calendar day).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

import duckdb
import pytest
import yaml
from _support.corrupt_runs import (
    dangle_order_reference,
    mispoint_order_reference,
    null_cell,
    presentation_dir,
    run_corrupt,
)
from _support.dimensional_export import (
    export_dimensional_tables,
    order_customer_config,
)
from _support.duckdb_introspect import canonical_tables
from _support.notices import RecordingNoticeSink
from _support.spanning import write_spanning
from recipes._recipe_fixture import build_recipe_emit

from exporters._corrupted_bundles import (
    BED_DRIFTS,
    SPANNING_DRIFTS,
    write_drifted_bundle,
)
from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.config.models import ExportConfig, IncrementalConfig
from fabulexa_forge.exporters.base.engine import export_base
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.source.engine import export_source
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.notices import COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.notices import Notice

_NAME_DROPPED = "patient_name_dropped"
_LOYALTY = "customer_loyalty_renamed"
_STATUS_NULLED = "patient_status_nulled"

_SPANNING_PERIOD_NS = 40
"""The loyalty-rename drip's sim-time period: windows [0,40), [40,80),
[80,120) over the spanning tape's `slice_at` 100."""

_MAX_WINDOWS = 30
"""A bound on any drip here; reaching it fails the test."""

_STATUS_NULLED_SEED = 5
"""The status-nulled bundle's corrupt seed (one targeted cell: any seed)."""

_EXPORTERS: dict[str, Callable[..., object]] = {
    "dimensional": partial(export_dimensional, supplements=()),
    "source": export_source,
    "base": export_base,
}


@dataclass(frozen=True)
class _DripCase:
    """One claim-51 case.

    Attributes:
        bundle: The drifted bundle's name.
        config: The export config, YAML, with no `incremental` block.
        anchored: Whether the bundle's runtime anchor is resolved (calendar
            regime, `period: day`); otherwise no anchor (sim-time regime).
    """

    bundle: str
    config: str
    anchored: bool


_CASES: dict[str, _DripCase] = {
    "dimensional_with_append_fact": _DripCase(
        bundle=_NAME_DROPPED,
        config="""
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_patient
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: name, from: prop__name}
        - {name: status, from: prop__status}
    - name: fact_patient
      role: fact
      source: {grain: records, kind: patient}
      key: [patient_id]
      columns:
        - {name: patient_id, from: record_id}
        - {name: patient_name, from: prop__name}
""",
        anchored=True,
    ),
    "source": _DripCase(
        bundle=_NAME_DROPPED,
        config="""
title: Test export
mode: source
source:
  tables:
    - name: patient
      kind: patient
      columns: [created_sim_time, prop__name, prop__status]
  events:
    name: log
    sources:
      - kind: patient
        only: [name, status]
""",
        anchored=True,
    ),
    "base": _DripCase(
        bundle=_NAME_DROPPED,
        config="""
title: Test export
mode: base
base:
  rename:
    - table: records__patient
      columns: {prop__name: patient_name}
""",
        anchored=True,
    ),
    "base_loyalty_rename": _DripCase(
        bundle=_LOYALTY,
        config="""
title: Test export
mode: base
base:
  rename:
    - table: records__customer
      columns: {prop__state__loyalty: loyalty}
      descriptions: {prop__state__loyalty: "The renamed-away column."}
""",
        anchored=False,
    ),
}
"""Per case, a config naming the drifted column at one or more sites."""


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The bed world's name-dropped and status-nulled bundles and the
    spanning fixture's loyalty-rename bundle, by name."""
    bed = tmp_path_factory.mktemp("bed")
    (bed / "clean").mkdir()
    build_recipe_emit(bed / "clean")
    spanning = tmp_path_factory.mktemp("spanning")
    (spanning / "clean").mkdir()
    write_spanning(spanning / "clean", None)
    return {
        _NAME_DROPPED: write_drifted_bundle(
            bed / "clean", BED_DRIFTS[_NAME_DROPPED], bed / _NAME_DROPPED
        ),
        _LOYALTY: write_drifted_bundle(
            spanning / "clean", SPANNING_DRIFTS[_LOYALTY], spanning / _LOYALTY
        ),
        _STATUS_NULLED: run_corrupt(
            bed / "clean",
            [null_cell("records__patient", "p001", "prop__status")],
            bed / _STATUS_NULLED,
            _STATUS_NULLED_SEED,
        ),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _anchor(bundle: Path, case: _DripCase) -> EffectiveAnchor | None:
    """The bundle's resolved runtime anchor for an anchored case, else None."""
    if not case.anchored:
        return None
    with open_emit(bundle) as emit:
        return resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)


def _dripping_config(case: _DripCase) -> ExportConfig:
    """The case's config with the cadence its regime takes."""
    cadence = (
        IncrementalConfig(period="day")
        if case.anchored
        else IncrementalConfig(sim_period_ns=_SPANNING_PERIOD_NS)
    )
    config = ExportConfig.model_validate(yaml.safe_load(case.config))
    return config.model_copy(update={"incremental": cadence})


def _column_absent(sink: RecordingNoticeSink) -> list[Notice]:
    """The sink's `column-absent-from-corrupted-bundle` notices, in order."""
    return [
        notice
        for notice in sink.notices
        if notice.code == COLUMN_ABSENT_FROM_CORRUPTED_BUNDLE
    ]


def _one_shot(
    bundle: Path, config: ExportConfig, out: Path, anchor: EffectiveAnchor | None
) -> list[Notice]:
    """Export `config` over `bundle` into the DuckDB file `out`; its
    column-absent notices."""
    sink = RecordingNoticeSink()
    with open_emit(bundle) as emit:
        _EXPORTERS[config.mode](emit, config, out, "duckdb", anchor, sink, None)
    return _column_absent(sink)


def _drip_invocations(
    bundle: Path,
    config: ExportConfig,
    warehouse: Path,
    anchor: EffectiveAnchor | None,
) -> Iterator[RecordingNoticeSink]:
    """`--next` over `bundle` into `warehouse` until drained, yielding after
    each emitting invocation its notice sink (`warehouse` then holds that
    window's delivery)."""
    with open_emit(bundle) as emit:
        for _ in range(_MAX_WINDOWS):
            sink = RecordingNoticeSink()
            outcome = export_incremental_next(
                emit,
                config,
                warehouse,
                "duckdb",
                anchor,
                sink,
                None,
                supplements=(),
            )
            if outcome.status == "drained":
                return
            yield sink
    pytest.fail(f"the drip did not drain within {_MAX_WINDOWS} windows")


def _drip(
    bundle: Path,
    config: ExportConfig,
    warehouse: Path,
    anchor: EffectiveAnchor | None,
) -> list[list[Notice]]:
    """`--next` over `bundle` into `warehouse` until drained; each emitting
    invocation's column-absent notices, in window order."""
    return [
        _column_absent(sink)
        for sink in _drip_invocations(bundle, config, warehouse, anchor)
    ]


# ---------------------------------------------------------------------------
# Claim 51
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("case_name", list(_CASES))
def test_drip_to_drained_equals_the_one_shot(
    case_name: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The drained warehouse's author tables equal the one-shot's: the same
    tables, columns, and rows in canonical order."""
    case = _CASES[case_name]
    bundle = bundles[case.bundle]
    anchor = _anchor(bundle, case)
    config = _dripping_config(case)

    _one_shot(bundle, config, tmp_path / "one_shot.duckdb", anchor)
    windows = _drip(bundle, config, tmp_path / "drip.duckdb", anchor)

    assert len(windows) > 1
    assert canonical_tables(tmp_path / "drip.duckdb") == canonical_tables(
        tmp_path / "one_shot.duckdb"
    )


@pytest.mark.parametrize("case_name", list(_CASES))
def test_each_drip_invocation_delivers_the_one_shots_notices(
    case_name: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """Every emitting `--next` invocation delivers exactly the one-shot's
    column-absent notices, each once and in the same order (decision 9)."""
    case = _CASES[case_name]
    bundle = bundles[case.bundle]
    anchor = _anchor(bundle, case)
    config = _dripping_config(case)

    expected = _one_shot(bundle, config, tmp_path / "one_shot.duckdb", anchor)
    windows = _drip(bundle, config, tmp_path / "drip.duckdb", anchor)

    assert expected
    assert windows == [expected] * len(windows)


def test_loyalty_rename_drip_reaches_the_records_cell(
    bundles: dict[str, Path], tmp_path: Path
) -> None:
    """The loyalty-rename drip's warehouse carries the renamed column's
    records cells (decision 19): the final window reaches the tape's end."""
    case = _CASES["base_loyalty_rename"]
    warehouse = tmp_path / "drip.duckdb"
    _drip(bundles[_LOYALTY], _dripping_config(case), warehouse, None)

    with duckdb.connect(str(warehouse), read_only=True) as conn:
        cells = conn.execute(
            "SELECT count(prop__state__loyalty_drifted) FROM customer"
        ).fetchone()

    assert cells is not None
    assert cells[0] > 0


# ---------------------------------------------------------------------------
# Claim 25: a drip's foreign keys equal the one-shot's in every window
# ---------------------------------------------------------------------------

#: The seed whose corrupt run lands as the module docstring says.
_UNRESOLVED_SEED = 2

#: Three windows over the spanning tape: o01 in the first, before k02's
#: creation at 15; o02 and o03 in the second; the tail past `slice_at` 100.
_UNRESOLVED_WINDOWS = (
    Window(index=0, start_ns=0, end_ns=10, label="w0"),
    Window(index=1, start_ns=10, end_ns=60, label="w1"),
    Window(index=2, start_ns=60, end_ns=120, label="w2"),
)

#: The one-shot's `fact_order.customer_key` per surface.
_ONE_SHOT_FKS = {
    "record_index": {"o01": 1, "o02": -1, "o03": 0},
    "presentation_id": {"o01": 1002, "o02": -1, "o03": 1001},
}


@pytest.fixture(scope="module")
def unresolved(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The Claim 25 bundle (see the module docstring)."""
    work = tmp_path_factory.mktemp("unresolved")
    return run_corrupt(
        presentation_dir(work / "source"),
        [
            mispoint_order_reference("o01", "prop__customer"),
            dangle_order_reference("prop__customer"),
        ],
        work / "out",
        _UNRESOLVED_SEED,
    )


def _window_fks(bundle: Path, config: dict[str, object]) -> list[dict[object, object]]:
    """Each of `_UNRESOLVED_WINDOWS`' `fact_order.customer_key` by order id,
    asserting no window draws a `reference-unrenderable` notice."""
    delivered = []
    for window in _UNRESOLVED_WINDOWS:
        tables = export_dimensional_tables(bundle, config, window)
        assert tables.unrenderable == []
        delivered.append(tables.column("fact_order", "id", "customer_key"))
    return delivered


@pytest.mark.parametrize("surface", list(_ONE_SHOT_FKS))
def test_each_window_carries_the_one_shots_fk(unresolved: Path, surface: str) -> None:
    """Claim 25: the one-shot renders o01's k02 by its own key, o02's dangle
    by its recorded key and o03's k01; each window delivers its orders with
    exactly those values (k02's own key before k02's creation, the orphan's
    key before the tape's end), and the windows together deliver every order.

    Guards against: the truncated presenter's step 3 skipped (o02 NULL in w1
    under `record_index`)."""
    config = order_customer_config(surface)
    one_shot = export_dimensional_tables(unresolved, config)

    windows = _window_fks(unresolved, config)

    assert one_shot.column("fact_order", "id", "customer_key") == _ONE_SHOT_FKS[surface]
    assert one_shot.unrenderable == []
    assert windows == [
        {"o01": _ONE_SHOT_FKS[surface]["o01"]},
        {order: _ONE_SHOT_FKS[surface][order] for order in ("o02", "o03")},
        {},
    ]


@pytest.mark.parametrize("surface", list(_ONE_SHOT_FKS))
def test_drained_unresolved_drip_equals_the_one_shot(
    unresolved: Path, surface: str, tmp_path: Path
) -> None:
    """Claim 25: a drip to drained (`sim_period_ns: 10`) leaves the
    one-shot's tables."""
    config = ExportConfig.model_validate(order_customer_config(surface)).model_copy(
        update={"incremental": IncrementalConfig(sim_period_ns=10)}
    )

    _one_shot(unresolved, config, tmp_path / "one_shot.duckdb", None)
    windows = _drip(unresolved, config, tmp_path / "drip.duckdb", None)

    assert len(windows) > 1
    assert canonical_tables(tmp_path / "drip.duckdb") == canonical_tables(
        tmp_path / "one_shot.duckdb"
    )


@pytest.mark.parametrize(
    ("segment", "expected"),
    [
        pytest.param("retail", None, id="excluded"),
        pytest.param("business", 1, id="kept"),
    ],
)
def test_filter_closes_over_a_target_created_after_the_window(
    unresolved: Path, segment: str, expected: int | None
) -> None:
    """Claim 25 with Claim 10: o01, delivered in w0, names k02 (a `business`
    customer created at 15, after w0). A `dim_customer` keeping only
    `retail` excludes k02, so o01's fk is NULL in the one-shot and in w0
    alike; one keeping `business` keeps it, so both carry k02's own index.

    Guards against: the population closure skipped for a target found only at
    the emit's own tape's end (w0 carries k02's 1 under `retail`)."""
    config = order_customer_config("record_index", {"prop__segment": segment})

    one_shot = export_dimensional_tables(unresolved, config)
    windows = _window_fks(unresolved, config)

    assert one_shot.column("fact_order", "id", "customer_key")["o01"] == expected
    assert windows[0] == {"o01": expected}


# ---------------------------------------------------------------------------
# Claim 19: a drip of a records-cell defect equals the one-shot
# ---------------------------------------------------------------------------

#: Per mode, where its `_CASES` config writes p001's tracked status:
#: (output table, column).
_STATUS_SITES = {"base": ("patient", "prop__status"), "source": ("patient", "status")}

#: p001's status after each drip window (day windows over the bed tape):
#: absent before its creation at day 1, `history`'s as-of at day 2 and day 3,
#: then the nulled records cell once the window passes `slice_at` (day 3).
_STATUS_BY_WINDOW: list[list[object]] = [[], ["pending"], ["active"], [None]]


def _p001_status(warehouse: Path, table: str, column: str) -> list[object]:
    """p001's `column` cells in `warehouse`'s `table` (none when absent)."""
    with duckdb.connect(str(warehouse), read_only=True) as conn:
        rows = conn.execute(
            f'SELECT "{column}" FROM "{table}" WHERE id = \'p001\''
        ).fetchall()
    return [cell for (cell,) in rows]


@pytest.mark.parametrize("mode", list(_STATUS_SITES))
def test_null_cell_drip_equals_the_one_shot(
    mode: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """A drip to drained of the status-nulled bundle leaves the one-shot's
    tables, p001's NULL cell included."""
    case = _CASES[mode]
    bundle = bundles[_STATUS_NULLED]
    anchor = _anchor(bundle, case)
    config = _dripping_config(case)

    _one_shot(bundle, config, tmp_path / "one_shot.duckdb", anchor)
    windows = _drip(bundle, config, tmp_path / "drip.duckdb", anchor)

    assert len(windows) == len(_STATUS_BY_WINDOW)
    assert _p001_status(tmp_path / "one_shot.duckdb", *_STATUS_SITES[mode]) == [None]
    assert canonical_tables(tmp_path / "drip.duckdb") == canonical_tables(
        tmp_path / "one_shot.duckdb"
    )


@pytest.mark.parametrize("mode", list(_STATUS_SITES))
def test_only_the_window_past_slice_at_shows_the_cell(
    mode: str, bundles: dict[str, Path], tmp_path: Path
) -> None:
    """After each window the warehouse holds p001's `history` as-of until
    the window passing `slice_at`, which delivers the NULL records cell."""
    case = _CASES[mode]
    bundle = bundles[_STATUS_NULLED]
    warehouse = tmp_path / "drip.duckdb"

    delivered = [
        _p001_status(warehouse, *_STATUS_SITES[mode])
        for _sink in _drip_invocations(
            bundle, _dripping_config(case), warehouse, _anchor(bundle, case)
        )
    ]

    assert delivered == _STATUS_BY_WINDOW
