"""The corrupter golden cases: the four synthetic fixtures, the (fixture, config)
cases and the capture functions the corrupter goldens are compared against.

The goldens under `golden/<case>/` were captured from the corrupter engine as it
stood before the corrupt-at-scale sprint, except `cspan-shift-collide` (the
regression golden for that sprint's fixed collide `TypeError`, captured after it);
every later change must reproduce them byte for byte. Each case runs at one of
two levels:

  - **run**: every table the case's operations resolve is one today's defect
    locator accepts (a type's `records__<K>` table or `history`).
    `corrupt_emit` runs on the fixture; the capture is `run.jsonl` (every output
    table in sidecar order, read through `open_emit`), `base.json` and
    `defects.json`.
  - **apply**: the case targets a membership table or an engine kind, which
    today's locator refuses, so `corrupt_emit` cannot write the manifest. The
    working state is built as `corrupt_emit` builds it and each operation's
    `apply` runs with the engine's rule label and RNG sub-stream; the capture is
    `tables.jsonl` (every table an apply replaced) and `outcomes.json` (each
    `OperationOutcome`, its defects as their model JSON).

Table content is canonical: one header line per table (name, then each
column's name and Arrow type), then one JSON array per row, rows sorted by
every column ascending with NULL first.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from reader._fixtures_build import build_history_series, build_spanning
from recipes._recipe_fixture import DAY, build_recipe_emit

from fabulexa_forge._sql import quote_identifier
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.engine import (
    _materialize_state,
    _operation_rng,
    _resolve_rule,
    corrupt_emit,
)
from fabulexa_forge.corrupters.operations import CORRUPTER_REGISTRY
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.derivations.guard import require_single_branch
from fabulexa_forge.reader.emit import open_emit

from ._claims import write_dimensional_spanning

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    import pyarrow

    from fabulexa_forge.corrupters.state import (
        CorruptState,
        OperationOutcome,
        WorkingTable,
    )
    from fabulexa_forge.reader.emit import Emit
    from fabulexa_forge.reader.sidecar import TableSpec

Level = Literal["run", "apply"]

GOLDEN_ROOT = Path(__file__).parent / "golden"
"""The committed golden directories, one per case."""

HISTORY_SERIES = "history_series"
BED_WORLD = "bed_world"
CONFORMANCE_SPANNING = "conformance_spanning"
DIMENSIONAL_SPANNING = "dimensional_spanning"


FIXTURE_BUILDERS: dict[str, Callable[[Path], None]] = {
    HISTORY_SERIES: build_history_series,
    BED_WORLD: build_recipe_emit,
    CONFORMANCE_SPANNING: build_spanning,
    DIMENSIONAL_SPANNING: write_dimensional_spanning,
}
"""Each golden fixture's builder, by fixture name; each writes into an existing,
empty directory and is deterministic."""


@dataclass(frozen=True)
class GoldenCase:
    """One (fixture, config) pair and the level its golden is captured at."""

    name: str
    """The case id; also its golden directory's name."""
    fixture: str
    """A `FIXTURE_BUILDERS` key."""
    level: Level
    seed: int
    operations: tuple[Mapping[str, object], ...]
    """The config's operations, as an author writes them in YAML."""

    def config(self) -> CorruptConfig:
        """The parsed corrupter config."""
        return CorruptConfig.model_validate(
            {"seed": self.seed, "operations": list(self.operations)}
        )

    @property
    def golden_dir(self) -> Path:
        """The case's committed golden directory."""
        return GOLDEN_ROOT / self.name


def _case(
    name: str,
    fixture: str,
    level: Level,
    *operations: Mapping[str, object],
    seed: int = 7,
) -> GoldenCase:
    """Build one GoldenCase from its operations."""
    return GoldenCase(
        name=name, fixture=fixture, level=level, seed=seed, operations=operations
    )


def _operation(
    kind: str,
    target: Mapping[str, object],
    amount: Mapping[str, object],
    **rest: object,
) -> dict[str, object]:
    """One operation config: its kind, target, amount and any other keys."""
    return {"kind": kind, "target": target, "amount": amount, **rest}


_ALL: dict[str, object] = {"rate": 1.0}
_HALF: dict[str, object] = {"rate": 0.5}
_ONE: dict[str, object] = {"count": 1}
_TWO: dict[str, object] = {"count": 2}

_ONE_ENTITY: dict[str, object] = {"kind": "entity_scoped", "entities": {"count": 1}}


def _clustered(column: str, width: int, clusters: int = 1) -> dict[str, object]:
    """A clustered_temporal placement on `column`."""
    return {
        "kind": "clustered_temporal",
        "column": column,
        "clusters": clusters,
        "width": width,
    }


def _correlated(column: str, value: str, weight: float = 5.0) -> dict[str, object]:
    """A correlated placement on `column` = `value`."""
    return {"kind": "correlated", "column": column, "value": value, "weight": weight}


_HS = HISTORY_SERIES
_BED = BED_WORLD
_CSPAN = CONFORMANCE_SPANNING
_DSPAN = DIMENSIONAL_SPANNING

_HS_ACTOR = {"table": "records__actor"}
_HS_DOCTOR = {"table": "records__doctor"}
_HISTORY = {"table": "history"}
_BED_PATIENT = {"table": "records__patient"}


def _null_cells_cases() -> list[GoldenCase]:
    """null_cells under every amount and placement, on every fixture."""
    op = "null_cells"
    return [
        _case(
            "hs-null-rate",
            _HS,
            "run",
            _operation(op, {**_HS_ACTOR, "columns": ["prop__name"]}, _ALL),
        ),
        _case(
            "hs-null-count",
            _HS,
            "run",
            _operation(
                op, {**_HS_DOCTOR, "columns": ["prop__name", "prop__specialty"]}, _TWO
            ),
        ),
        _case(
            "hs-null-entity-scoped",
            _HS,
            "run",
            _operation(
                op,
                {"category": "records", "columns": ["prop__name"]},
                _ALL,
                placement=_ONE_ENTITY,
            ),
        ),
        _case(
            "hs-null-correlated",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_DOCTOR, "columns": ["prop__name"]},
                _ONE,
                placement=_correlated("prop__specialty", "cardiology"),
            ),
        ),
        _case(
            "hs-null-clustered",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_DOCTOR, "columns": ["prop__name"]},
                _TWO,
                placement=_clustered("created_sim_time", 10),
            ),
        ),
        _case(
            "bed-null-rate",
            _BED,
            "run",
            _operation(
                op, {**_BED_PATIENT, "columns": ["prop__name", "prop__dob"]}, _HALF
            ),
        ),
        _case(
            "bed-null-tables-count",
            _BED,
            "run",
            _operation(
                op,
                {
                    "tables": ["records__team", "records__patient"],
                    "columns": ["prop__status"],
                },
                _TWO,
            ),
        ),
        _case(
            "bed-null-entity-scoped",
            _BED,
            "run",
            _operation(
                op,
                {"record_kind": "patient", "columns": ["prop__name"]},
                _ALL,
                placement={"kind": "entity_scoped", "entities": _HALF},
            ),
        ),
        _case(
            "bed-null-correlated",
            _BED,
            "run",
            _operation(
                op,
                {**_BED_PATIENT, "columns": ["prop__name"]},
                _ONE,
                placement=_correlated("prop__status", "discharged", 3.0),
            ),
        ),
        _case(
            "bed-null-clustered",
            _BED,
            "run",
            _operation(
                op,
                {**_BED_PATIENT, "columns": ["prop__name"]},
                _HALF,
                placement=_clustered("created_sim_time", DAY // 2, clusters=2),
            ),
        ),
        _case(
            "cspan-null-rate",
            _CSPAN,
            "run",
            _operation(
                op,
                {"table": "records__patient", "columns": ["prop__state__care"]},
                _HALF,
            ),
        ),
        _case(
            "cspan-null-glob",
            _CSPAN,
            "run",
            _operation(op, {"glob": "records__w*", "columns": ["prop__name"]}, _ONE),
        ),
        _case(
            "dspan-null-rate",
            _DSPAN,
            "run",
            _operation(
                op, {"table": "records__customer", "columns": ["prop__segment"]}, _ALL
            ),
        ),
        _case(
            "dspan-null-clustered",
            _DSPAN,
            "run",
            _operation(
                op,
                {"table": "records__order", "columns": ["prop__customer"]},
                _TWO,
                placement=_clustered("created_sim_time", 50),
            ),
        ),
        _case(
            "bed-null-membership-element",
            _BED,
            "apply",
            _operation(
                op,
                {
                    "table": "membership__bed__capacity__holders",
                    "columns": ["elem__claim"],
                },
                _ALL,
            ),
        ),
        _case(
            "bed-null-membership-member",
            _BED,
            "apply",
            _operation(
                op,
                {
                    "table": "membership__engine__queue__waiters",
                    "columns": ["member__subject__id"],
                },
                _ONE,
            ),
        ),
        _case(
            "bed-null-engine-kind",
            _BED,
            "apply",
            _operation(
                op,
                {"table": "records__engine__queue", "columns": ["prop__serves"]},
                _ONE,
            ),
        ),
        _case(
            "cspan-null-engine-any-kind",
            _CSPAN,
            "apply",
            _operation(
                op,
                {"table": "records__engine__decision", "columns": ["prop__subject"]},
                _ALL,
            ),
        ),
        _case(
            "dspan-null-membership-entity-scoped",
            _DSPAN,
            "apply",
            _operation(
                op,
                {
                    "table": "membership__courier__capacity__holders",
                    "columns": ["elem__claim"],
                },
                _ALL,
                placement=_ONE_ENTITY,
            ),
        ),
    ]


def _mutate(
    name: str,
    fixture: str,
    level: Level,
    target: Mapping[str, object],
    mutation: Mapping[str, object],
    amount: Mapping[str, object] = _ALL,
    **rest: object,
) -> GoldenCase:
    """One single-operation mutate_cells case."""
    return _case(
        name,
        fixture,
        level,
        _operation("mutate_cells", target, amount, mutation=mutation, **rest),
    )


def _mutate_cells_cases() -> list[GoldenCase]:
    """mutate_cells: every MutationSpec kind (and form), every amount and
    placement, records, history, membership and engine-kind targets."""
    doctor_name = {**_HS_DOCTOR, "columns": ["prop__name"]}
    wait = {**_HS_ACTOR, "columns": ["prop__wait_minutes"]}
    temperature = {**_HS_ACTOR, "columns": ["prop__temperature_c"]}
    return [
        _mutate(
            "hs-mutate-sentinel-varchar",
            _HS,
            "run",
            doctor_name,
            {"kind": "sentinel", "value": "N/A"},
        ),
        _mutate(
            "hs-mutate-sentinel-bigint",
            _HS,
            "run",
            wait,
            {"kind": "sentinel", "value": -1},
        ),
        _mutate(
            "hs-mutate-typo-varchar", _HS, "run", doctor_name, {"kind": "typo"}, _TWO
        ),
        _mutate("hs-mutate-typo-bigint", _HS, "run", wait, {"kind": "typo"}),
        _mutate(
            "hs-mutate-case-upper-history",
            _HS,
            "run",
            {**_HISTORY, "where": {"property": "name"}, "columns": ["value"]},
            {"kind": "case", "form": "upper"},
        ),
        _mutate(
            "bed-mutate-case-lower",
            _BED,
            "run",
            {**_BED_PATIENT, "columns": ["prop__name"]},
            {"kind": "case", "form": "lower"},
        ),
        _mutate(
            "bed-mutate-case-title",
            _BED,
            "run",
            {"table": "records__staff", "columns": ["prop__staff_type"]},
            {"kind": "case", "form": "title"},
        ),
        _mutate(
            "hs-mutate-case-swap",
            _HS,
            "run",
            {**_HS_DOCTOR, "columns": ["prop__specialty"]},
            {"kind": "case", "form": "swap"},
            _ONE,
        ),
        _mutate(
            "hs-mutate-whitespace-leading",
            _HS,
            "run",
            doctor_name,
            {"kind": "whitespace", "where": "leading"},
        ),
        _mutate(
            "bed-mutate-whitespace-trailing",
            _BED,
            "run",
            {**_BED_PATIENT, "columns": ["prop__dob"]},
            {"kind": "whitespace", "where": "trailing"},
        ),
        _mutate(
            "hs-mutate-truncate",
            _HS,
            "run",
            {**_HS_ACTOR, "columns": ["prop__status"]},
            {"kind": "truncate", "max_length": 3},
        ),
        _mutate(
            "hs-mutate-precision-drop",
            _HS,
            "run",
            temperature,
            {"kind": "precision_drop", "digits": 1},
        ),
        _mutate(
            "hs-mutate-precision-drop-zero",
            _HS,
            "run",
            temperature,
            {"kind": "precision_drop", "digits": 0},
        ),
        _mutate(
            "hs-mutate-scale-bigint",
            _HS,
            "run",
            wait,
            {"kind": "scale", "factor": 1000},
        ),
        _mutate(
            "hs-mutate-scale-double",
            _HS,
            "run",
            temperature,
            {"kind": "scale", "factor": 0.5},
        ),
        _mutate(
            "hs-mutate-mojibake",
            _HS,
            "run",
            {**_HS_DOCTOR, "columns": ["prop__notes"]},
            {"kind": "mojibake"},
        ),
        _mutate(
            "hs-mutate-format-dirt",
            _HS,
            "run",
            {**_HS_DOCTOR, "columns": ["prop__license_number"]},
            {"kind": "format_dirt"},
        ),
        _mutate(
            "hs-mutate-resample", _HS, "run", doctor_name, {"kind": "resample"}, _TWO
        ),
        _mutate(
            "hs-mutate-resample-history",
            _HS,
            "run",
            {
                **_HISTORY,
                "where": {"property": "name", "sim_time": "90"},
                "columns": ["value"],
            },
            {"kind": "resample"},
        ),
        _mutate(
            "hs-mutate-out-of-domain",
            _HS,
            "run",
            {**_HS_ACTOR, "columns": ["prop__actor_type"]},
            {"kind": "out_of_domain"},
        ),
        _mutate(
            "bed-mutate-out-of-domain",
            _BED,
            "run",
            {**_BED_PATIENT, "columns": ["prop__status"]},
            {"kind": "out_of_domain"},
        ),
        _mutate(
            "hs-mutate-entity-scoped",
            _HS,
            "run",
            {"category": "records", "columns": ["prop__name"]},
            {"kind": "case", "form": "upper"},
            placement=_ONE_ENTITY,
        ),
        _mutate(
            "bed-mutate-correlated",
            _BED,
            "run",
            {**_BED_PATIENT, "columns": ["prop__name"]},
            {"kind": "typo"},
            _ONE,
            placement=_correlated("prop__status", "discharged"),
        ),
        _mutate(
            "hs-mutate-clustered",
            _HS,
            "run",
            {**_HISTORY, "columns": ["value"]},
            {"kind": "case", "form": "upper"},
            _TWO,
            placement=_clustered("sim_time", 30),
        ),
        _mutate(
            "bed-mutate-count",
            _BED,
            "run",
            {"table": "records__team", "columns": ["prop__name"]},
            {"kind": "sentinel", "value": "UNKNOWN"},
            _ONE,
        ),
        _mutate(
            "dspan-mutate-out-of-domain",
            _DSPAN,
            "run",
            {"table": "records__customer", "columns": ["prop__segment"]},
            {"kind": "out_of_domain"},
        ),
        _mutate(
            "cspan-mutate-whitespace",
            _CSPAN,
            "run",
            {"table": "records__ward", "columns": ["prop__name"]},
            {"kind": "whitespace", "where": "trailing"},
            _HALF,
        ),
        _mutate(
            "bed-mutate-membership-case",
            _BED,
            "apply",
            {
                "table": "membership__team__capacity__holders",
                "columns": ["elem__claim"],
            },
            {"kind": "case", "form": "upper"},
        ),
        _mutate(
            "bed-mutate-engine-kind-out-of-domain",
            _BED,
            "apply",
            {"table": "records__engine__queue", "columns": ["prop__serves"]},
            {"kind": "out_of_domain"},
        ),
        _mutate(
            "dspan-mutate-membership-resample",
            _DSPAN,
            "apply",
            {
                "table": "membership__courier__capacity__holders",
                "columns": ["elem__claim"],
            },
            {"kind": "resample"},
        ),
        _mutate(
            "hs-mutate-membership-sentinel",
            _HS,
            "apply",
            {
                "table": "membership__actor__capacity__holders",
                "columns": ["elem__slot"],
            },
            {"kind": "sentinel", "value": "TBD"},
        ),
    ]


def _duplicate_rows_cases() -> list[GoldenCase]:
    """duplicate_rows: exact, jitter (both shapes) and every mutation mode the
    operation tests use; entity_scoped; membership and engine-kind targets."""
    op = "duplicate_rows"
    return [
        _case("hs-duplicate-exact", _HS, "run", _operation(op, _HS_DOCTOR, _ONE)),
        _case("hs-duplicate-exact-history", _HS, "run", _operation(op, _HISTORY, _TWO)),
        _case(
            "hs-duplicate-exact-pinned",
            _HS,
            "run",
            _operation(op, {**_HS_ACTOR, "where": {"record_id": "a001"}}, _ONE),
        ),
        _case(
            "hs-duplicate-jitter-uniform",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_ACTOR, "columns": ["prop__wait_minutes"]},
                _ONE,
                jitter={"shape": "uniform", "low": 50, "high": 80},
            ),
        ),
        _case(
            "hs-duplicate-jitter-normal",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_ACTOR, "columns": ["prop__temperature_c"]},
                _ONE,
                jitter={"shape": "normal", "mean": 0, "stddev": 1},
            ),
        ),
        _case(
            "hs-duplicate-mutation-sentinel",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_DOCTOR, "columns": ["prop__name"]},
                _TWO,
                mutation={"kind": "sentinel", "value": "N/A"},
            ),
        ),
        _case(
            "hs-duplicate-mutation-typo",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_ACTOR, "columns": ["prop__name"]},
                _ONE,
                mutation={"kind": "typo"},
            ),
        ),
        _case(
            "bed-duplicate-mutation-case",
            _BED,
            "run",
            _operation(
                op,
                {**_BED_PATIENT, "columns": ["prop__name"]},
                _ONE,
                mutation={"kind": "case", "form": "upper"},
            ),
        ),
        _case(
            "hs-duplicate-mutation-resample",
            _HS,
            "run",
            _operation(
                op,
                {**_HS_DOCTOR, "columns": ["prop__specialty"]},
                _ONE,
                mutation={"kind": "resample"},
            ),
        ),
        _case(
            "hs-duplicate-entity-scoped",
            _HS,
            "run",
            _operation(op, {"category": "records"}, _TWO, placement=_ONE_ENTITY),
        ),
        _case("bed-duplicate-rate", _BED, "run", _operation(op, _BED_PATIENT, _HALF)),
        _case(
            "dspan-duplicate-exact",
            _DSPAN,
            "run",
            _operation(op, {"table": "records__order"}, _ONE),
        ),
        _case(
            "bed-duplicate-membership",
            _BED,
            "apply",
            _operation(op, {"table": "membership__team__capacity__holders"}, _ONE),
        ),
        _case(
            "bed-duplicate-engine-kind",
            _BED,
            "apply",
            _operation(op, {"table": "records__engine__queue"}, _ONE),
        ),
        _case(
            "cspan-duplicate-membership",
            _CSPAN,
            "apply",
            _operation(op, {"table": "membership__patient__presence__claims"}, _ALL),
        ),
    ]


def _delete_rows_cases() -> list[GoldenCase]:
    """delete_rows: referenced, pinned and history rows; entity_scoped;
    membership and engine-kind targets."""
    op = "delete_rows"
    return [
        _case(
            "hs-delete-referenced",
            _HS,
            "run",
            _operation(op, {**_HS_DOCTOR, "where": {"record_id": "d001"}}, _ONE),
        ),
        _case("hs-delete-count", _HS, "run", _operation(op, _HS_DOCTOR, _TWO)),
        _case("hs-delete-pinned", _HS, "run", _operation(op, _HS_ACTOR, _ONE)),
        _case(
            "hs-delete-entity-scoped",
            _HS,
            "run",
            _operation(op, {"category": "records"}, _ONE, placement=_ONE_ENTITY),
        ),
        _case("bed-delete-patient", _BED, "run", _operation(op, _BED_PATIENT, _ONE)),
        _case(
            "dspan-delete-customer",
            _DSPAN,
            "run",
            _operation(op, {"table": "records__customer"}, _ONE),
        ),
        _case(
            "cspan-delete-ward",
            _CSPAN,
            "run",
            _operation(op, {"table": "records__ward"}, _ONE),
        ),
        _case(
            "bed-delete-membership",
            _BED,
            "apply",
            _operation(op, {"table": "membership__engine__queue__waiters"}, _ONE),
        ),
        _case(
            "bed-delete-engine-kind",
            _BED,
            "apply",
            _operation(op, {"table": "records__engine__queue"}, _ONE),
        ),
        _case(
            "hs-delete-membership",
            _HS,
            "apply",
            _operation(op, {"table": "membership__actor__capacity__holders"}, _ALL),
        ),
    ]


def _insert_rows_cases() -> list[GoldenCase]:
    """insert_rows: count and rate, with and without resampled columns, on
    tracked and untracked types; an engine-kind target."""
    op = "insert_rows"
    return [
        _case(
            "hs-insert-resample",
            _HS,
            "run",
            _operation(op, {**_HS_DOCTOR, "columns": ["prop__name"]}, _TWO),
        ),
        _case("hs-insert-rate", _HS, "run", _operation(op, _HS_DOCTOR, _HALF)),
        _case("hs-insert-tracked", _HS, "run", _operation(op, _HS_ACTOR, _ONE)),
        _case("bed-insert-patient", _BED, "run", _operation(op, _BED_PATIENT, _ONE)),
        _case(
            "dspan-insert-customer",
            _DSPAN,
            "run",
            _operation(op, {"table": "records__customer"}, _TWO),
        ),
        _case(
            "bed-insert-engine-kind",
            _BED,
            "apply",
            _operation(op, {"table": "records__engine__queue"}, _ONE),
        ),
    ]


def _drift(
    name: str, fixture: str, level: Level, table: str, **actions: object
) -> GoldenCase:
    """One single-operation schema_drift case on `table`."""
    return _case(
        name,
        fixture,
        level,
        {"kind": "schema_drift", "target": {"table": table}, **actions},
    )


def _schema_drift_cases() -> list[GoldenCase]:
    """schema_drift: rename, retype and drop, alone and together."""
    actor = "records__actor"
    return [
        _drift(
            "hs-drift-rename",
            _HS,
            "run",
            actor,
            rename_to={"prop__status": "prop__account_status"},
        ),
        _drift(
            "hs-drift-retype",
            _HS,
            "run",
            actor,
            retype_to={"prop__wait_minutes": "DOUBLE"},
        ),
        _drift("hs-drift-drop", _HS, "run", actor, drop=["prop__status"]),
        _drift(
            "hs-drift-retype-to-bigint",
            _HS,
            "run",
            "records__doctor",
            retype_to={"prop__license_number": "BIGINT"},
        ),
        _drift(
            "hs-drift-all-three",
            _HS,
            "run",
            actor,
            rename_to={"prop__name": "prop__full_name"},
            retype_to={"prop__wait_minutes": "VARCHAR"},
            drop=["prop__temperature_c"],
        ),
        _drift(
            "bed-drift-rename",
            _BED,
            "run",
            "records__patient",
            rename_to={"prop__dob": "prop__birth_date"},
        ),
        _drift(
            "dspan-drift-drop",
            _DSPAN,
            "run",
            "records__customer",
            drop=["prop__segment"],
        ),
        _drift(
            "bed-drift-membership-rename",
            _BED,
            "apply",
            "membership__bed__capacity__holders",
            rename_to={"elem__claim": "elem__claim_type"},
        ),
        _drift(
            "bed-drift-engine-kind-rename",
            _BED,
            "apply",
            "records__engine__queue",
            rename_to={"prop__serves": "prop__serving"},
        ),
    ]


def _dangle_reference_cases() -> list[GoldenCase]:
    """dangle_reference: fixed references on types, membership member ids and
    engine-kind fixed and any-kind references; count, rate, clustered."""
    op = "dangle_reference"
    return [
        _case(
            "hs-dangle-rate",
            _HS,
            "run",
            _operation(op, {**_HS_ACTOR, "columns": ["prop__doctor_id"]}, _ALL),
        ),
        _case(
            "bed-dangle-count",
            _BED,
            "run",
            _operation(
                op,
                {
                    **_BED_PATIENT,
                    "columns": ["prop__doctor_id", "prop__primary_staff_id"],
                },
                _TWO,
            ),
        ),
        _case(
            "bed-dangle-clustered",
            _BED,
            "run",
            _operation(
                op,
                {**_BED_PATIENT, "columns": ["prop__backup_staff_id"]},
                _ONE,
                placement=_clustered("created_sim_time", DAY),
            ),
        ),
        _case(
            "bed-dangle-queue-reference",
            _BED,
            "run",
            _operation(
                op,
                {"table": "records__bed", "columns": ["prop__capacity__queue"]},
                _ONE,
            ),
        ),
        _case(
            "dspan-dangle-order",
            _DSPAN,
            "run",
            _operation(
                op,
                {
                    "table": "records__order",
                    "columns": ["prop__customer", "prop__courier"],
                },
                _HALF,
            ),
        ),
        _case(
            "dspan-dangle-parcel",
            _DSPAN,
            "run",
            _operation(
                op, {"table": "records__parcel", "columns": ["prop__shipment"]}, _ONE
            ),
        ),
        _case(
            "cspan-dangle-patient",
            _CSPAN,
            "run",
            _operation(
                op,
                {
                    "table": "records__patient",
                    "columns": ["prop__mother", "prop__ward"],
                },
                _ALL,
            ),
        ),
        _case(
            "bed-dangle-membership",
            _BED,
            "apply",
            _operation(
                op,
                {
                    "table": "membership__bed__capacity__holders",
                    "columns": ["member__subject__id"],
                },
                _ALL,
            ),
        ),
        _case(
            "hs-dangle-membership",
            _HS,
            "apply",
            _operation(
                op,
                {
                    "table": "membership__actor__capacity__holders",
                    "columns": ["member__doctor__id"],
                },
                _ALL,
            ),
        ),
        _case(
            "cspan-dangle-engine-kind",
            _CSPAN,
            "apply",
            _operation(
                op, {"table": "records__engine__queue", "columns": ["prop__ward"]}, _ALL
            ),
        ),
        _case(
            "dspan-dangle-engine-fixed",
            _DSPAN,
            "apply",
            _operation(
                op,
                {"table": "records__engine__queue", "columns": ["prop__courier"]},
                _ONE,
            ),
        ),
    ]


def _mispoint(
    name: str,
    fixture: str,
    level: Level,
    target: Mapping[str, object],
    amount: Mapping[str, object] = _ALL,
    **rest: object,
) -> GoldenCase:
    """One single-operation mispoint_reference case."""
    return _case(
        name, fixture, level, _operation("mispoint_reference", target, amount, **rest)
    )


_AFTER_REFERENCE = "created_after_reference"


def _mispoint_reference_cases() -> list[GoldenCase]:
    """mispoint_reference: unconstrained and created_after_reference, a
    correlated placement, membership and engine-kind targets."""
    actor_doctor = {**_HS_ACTOR, "columns": ["prop__doctor_id"]}
    holders_doctor = {
        "table": "membership__actor__capacity__holders",
        "columns": ["member__doctor__id"],
    }
    return [
        _mispoint("hs-mispoint-unconstrained", _HS, "run", actor_doctor),
        _mispoint(
            "hs-mispoint-constrained",
            _HS,
            "run",
            actor_doctor,
            constraint=_AFTER_REFERENCE,
        ),
        _mispoint(
            "bed-mispoint-correlated",
            _BED,
            "run",
            {**_BED_PATIENT, "columns": ["prop__primary_staff_id"]},
            _ONE,
            placement=_correlated("prop__status", "discharged"),
        ),
        _mispoint(
            "dspan-mispoint-unconstrained",
            _DSPAN,
            "run",
            {"table": "records__order", "columns": ["prop__courier"]},
        ),
        _mispoint(
            "dspan-mispoint-constrained",
            _DSPAN,
            "run",
            {"table": "records__order", "columns": ["prop__customer"]},
            constraint=_AFTER_REFERENCE,
        ),
        _mispoint(
            "cspan-mispoint-count",
            _CSPAN,
            "run",
            {"table": "records__patient", "columns": ["prop__ward"]},
            _TWO,
        ),
        _mispoint("hs-mispoint-membership", _HS, "apply", holders_doctor),
        _mispoint(
            "hs-mispoint-membership-constrained",
            _HS,
            "apply",
            holders_doctor,
            constraint=_AFTER_REFERENCE,
        ),
        _mispoint(
            "bed-mispoint-membership",
            _BED,
            "apply",
            {
                "table": "membership__team__capacity__holders",
                "columns": ["member__subject__id"],
            },
        ),
        _mispoint(
            "cspan-mispoint-engine-kind",
            _CSPAN,
            "apply",
            {"table": "records__engine__queue", "columns": ["prop__ward"]},
        ),
    ]


def _drop_events_cases() -> list[GoldenCase]:
    """drop_events: count, rate, a where filter, entity_scoped and clustered,
    on every fixture's history."""
    op = "drop_events"
    return [
        _case("hs-drop-count", _HS, "run", _operation(op, _HISTORY, _ONE)),
        _case("hs-drop-rate", _HS, "run", _operation(op, _HISTORY, {"rate": 0.3})),
        _case(
            "hs-drop-where",
            _HS,
            "run",
            _operation(op, {**_HISTORY, "where": {"property": "status"}}, _ALL),
        ),
        _case(
            "hs-drop-clustered",
            _HS,
            "run",
            _operation(op, _HISTORY, _TWO, placement=_clustered("sim_time", 20)),
        ),
        _case(
            "hs-drop-entity-scoped",
            _HS,
            "run",
            _operation(op, _HISTORY, _TWO, placement=_ONE_ENTITY),
        ),
        _case("bed-drop-rate", _BED, "run", _operation(op, _HISTORY, _HALF)),
        _case(
            "cspan-drop-count", _CSPAN, "run", _operation(op, _HISTORY, {"count": 3})
        ),
        _case(
            "dspan-drop-count", _DSPAN, "run", _operation(op, _HISTORY, {"count": 3})
        ),
    ]


def _freeze_series_cases() -> list[GoldenCase]:
    """freeze_series: both cuts, entity_scoped and clustered placements."""
    op = "freeze_series"
    return [
        _case(
            "hs-freeze-after-first",
            _HS,
            "run",
            _operation(op, _HISTORY, _ALL, cut="after_first"),
        ),
        _case(
            "hs-freeze-random", _HS, "run", _operation(op, _HISTORY, _ALL, cut="random")
        ),
        _case(
            "hs-freeze-entity-scoped",
            _HS,
            "run",
            _operation(op, _HISTORY, _ONE, cut="random", placement=_ONE_ENTITY),
        ),
        _case(
            "hs-freeze-clustered",
            _HS,
            "run",
            _operation(
                op,
                _HISTORY,
                _ONE,
                cut="after_first",
                placement=_clustered("sim_time", 30),
            ),
        ),
        _case(
            "bed-freeze-where",
            _BED,
            "run",
            _operation(
                op,
                {**_HISTORY, "where": {"property": "status"}},
                _ALL,
                cut="after_first",
            ),
        ),
        _case(
            "dspan-freeze-random",
            _DSPAN,
            "run",
            _operation(op, _HISTORY, _TWO, cut="random"),
        ),
    ]


def _shift_sim_time_cases() -> list[GoldenCase]:
    """shift_sim_time: offset (both distribution shapes), swap and collide;
    a clustered placement."""
    op = "shift_sim_time"
    swap = {"kind": "swap"}
    collide = {"kind": "collide"}
    return [
        _case(
            "hs-shift-offset-uniform",
            _HS,
            "run",
            _operation(
                op,
                _HISTORY,
                _TWO,
                shift={
                    "kind": "offset",
                    "distribution": {"shape": "uniform", "low": 5, "high": 15},
                },
            ),
        ),
        _case(
            "hs-shift-offset-normal",
            _HS,
            "run",
            _operation(
                op,
                _HISTORY,
                _HALF,
                shift={
                    "kind": "offset",
                    "distribution": {"shape": "normal", "mean": 0, "stddev": 10},
                },
            ),
        ),
        _case(
            "hs-shift-swap",
            _HS,
            "run",
            _operation(
                op,
                {**_HISTORY, "where": {"property": "name", "sim_time": "90"}},
                _ONE,
                shift=swap,
            ),
        ),
        _case(
            "hs-shift-swap-chained",
            _HS,
            "run",
            _operation(op, _HISTORY, _ALL, shift=swap),
        ),
        _case(
            "hs-shift-collide",
            _HS,
            "run",
            _operation(op, _HISTORY, _TWO, shift=collide),
        ),
        _case(
            "hs-shift-clustered",
            _HS,
            "run",
            _operation(
                op, _HISTORY, _TWO, shift=swap, placement=_clustered("sim_time", 40)
            ),
        ),
        _case(
            "bed-shift-offset",
            _BED,
            "run",
            _operation(
                op,
                _HISTORY,
                {"rate": 0.3},
                shift={
                    "kind": "offset",
                    "distribution": {
                        "shape": "uniform",
                        "low": -DAY // 2,
                        "high": DAY // 2,
                    },
                },
            ),
        ),
        _case(
            "cspan-shift-swap",
            _CSPAN,
            "run",
            _operation(op, _HISTORY, _TWO, shift=swap),
        ),
        _case(
            "cspan-shift-collide",
            _CSPAN,
            "run",
            _operation(op, _HISTORY, {"count": 5}, shift=collide),
            seed=2,
        ),
    ]


def _distort(
    name: str,
    fixture: str,
    target: Mapping[str, object],
    mode: str,
    amount: Mapping[str, object] = _ALL,
    **rest: object,
) -> GoldenCase:
    """One single-operation distort_intervals case (always apply level: its
    targets are membership tables)."""
    return _case(
        name,
        fixture,
        "apply",
        _operation("distort_intervals", target, amount, mode=mode, **rest),
    )


def _distort_intervals_cases() -> list[GoldenCase]:
    """distort_intervals in each mode, with entity_scoped, correlated and
    clustered placements."""
    team_holders = {"table": "membership__team__capacity__holders"}
    memberships = {"category": "membership"}
    return [
        _distort("bed-distort-gap", _BED, team_holders, "gap"),
        _distort(
            "bed-distort-left-before-join",
            _BED,
            {"table": "membership__engine__queue__waiters"},
            "left_before_join",
        ),
        _distort("bed-distort-overlap", _BED, memberships, "overlap"),
        _distort(
            "cspan-distort-gap-entity-scoped",
            _CSPAN,
            memberships,
            "gap",
            placement=_ONE_ENTITY,
        ),
        _distort(
            "bed-distort-left-before-join-correlated",
            _BED,
            team_holders,
            "left_before_join",
            _ONE,
            placement=_correlated("elem__claim", "float"),
        ),
        _distort(
            "bed-distort-gap-clustered",
            _BED,
            memberships,
            "gap",
            _ONE,
            placement=_clustered("joined_sim_time", DAY),
        ),
    ]


def _composed_cases() -> list[GoldenCase]:
    """The composed configs: the canonical-order case (one operation of each
    of the first four families, as the engine's end-to-end test composes
    them), a healing case (a dangle the next operation repairs), a
    cross-operation case (tombstones, copies and donors threaded through the
    working set) and the tied series (`collide` then `drop_events`)."""
    actor_doctor = {**_HS_ACTOR, "columns": ["prop__doctor_id"]}
    return [
        _case(
            "hs-composed-canonical-order",
            _HS,
            "run",
            _operation(
                "null_cells",
                {**_HS_ACTOR, "columns": ["prop__name"]},
                _ALL,
                name="null_actor_name",
            ),
            _operation("duplicate_rows", _HS_DOCTOR, _ONE),
            {
                "kind": "schema_drift",
                "target": _HS_ACTOR,
                "rename_to": {"prop__status": "prop__account_status"},
            },
            _operation("dangle_reference", actor_doctor, _ALL),
            seed=42,
        ),
        _case(
            "hs-composed-heal",
            _HS,
            "run",
            _operation(
                "dangle_reference", actor_doctor, _ALL, name="dangle_actor_doctor"
            ),
            _operation(
                "mispoint_reference", actor_doctor, _ALL, name="heal_actor_doctor"
            ),
            seed=1,
        ),
        _case(
            "hs-composed-cross-operation",
            _HS,
            "run",
            _operation(
                "delete_rows", {**_HS_DOCTOR, "where": {"record_id": "d002"}}, _ONE
            ),
            _operation("insert_rows", _HS_DOCTOR, _TWO),
            _operation(
                "duplicate_rows", {**_HS_ACTOR, "where": {"record_id": "a001"}}, _ONE
            ),
            _operation("mispoint_reference", actor_doctor, _ALL),
            _operation(
                "mutate_cells",
                {**_HS_ACTOR, "columns": ["prop__name"]},
                _ALL,
                mutation={"kind": "typo"},
            ),
            seed=1,
        ),
        _case(
            "hs-composed-tied-series",
            _HS,
            "run",
            _operation("shift_sim_time", _HISTORY, _TWO, shift={"kind": "collide"}),
            _operation("drop_events", _HISTORY, _TWO),
            seed=5,
        ),
    ]


GOLDEN_CASES: tuple[GoldenCase, ...] = (
    *_null_cells_cases(),
    *_mutate_cells_cases(),
    *_duplicate_rows_cases(),
    *_delete_rows_cases(),
    *_insert_rows_cases(),
    *_schema_drift_cases(),
    *_dangle_reference_cases(),
    *_mispoint_reference_cases(),
    *_drop_events_cases(),
    *_freeze_series_cases(),
    *_shift_sim_time_cases(),
    *_distort_intervals_cases(),
    *_composed_cases(),
)
"""Every golden case, by operation family, then the composed configs."""


def build_fixture_emits(root: Path) -> dict[str, Path]:
    """Build every golden fixture into its own subdirectory of `root`.

    Args:
        root: An existing directory.

    Returns:
        The fixture name -> emit directory mapping.
    """
    emits: dict[str, Path] = {}
    for name, builder in FIXTURE_BUILDERS.items():
        dest = root / name
        dest.mkdir()
        builder(dest)
        emits[name] = dest
    return emits


def _encode_value(value: object) -> str:
    """A non-JSON value (a date, a decimal, bytes) as its type name and str."""
    return f"{type(value).__name__}:{value}"


def _json_line(value: object) -> str:
    """One JSON line with a stable value encoding."""
    return json.dumps(value, ensure_ascii=False, default=_encode_value) + "\n"


def _row_sort_key(row: tuple[object, ...]) -> tuple[tuple[bool, object], ...]:
    """Every column ascending, NULL first."""
    return tuple((cell is not None, cell) for cell in row)


def canonical_table_lines(name: str, data: pyarrow.Table) -> list[str]:
    """One table's canonical content: a header line naming the table and each
    column's name and Arrow type, then one JSON array per row in canonical
    order.

    Args:
        name: The table's name.
        data: The table's content.

    Returns:
        The table's lines, each newline-terminated.
    """
    header = {
        "table": name,
        "columns": [[field.name, str(field.type)] for field in data.schema],
    }
    columns = [data.column(index).to_pylist() for index in range(data.num_columns)]
    rows = sorted(zip(*columns, strict=True), key=_row_sort_key)
    return [_json_line(header), *(_json_line(list(row)) for row in rows)]


def _tables_bytes(tables: Iterable[tuple[str, pyarrow.Table]]) -> bytes:
    """The canonical content of `tables`, in the given order."""
    lines = [
        line for name, data in tables for line in canonical_table_lines(name, data)
    ]
    return "".join(lines).encode("utf-8")


def _emit_tables(emit: Emit) -> list[tuple[str, pyarrow.Table]]:
    """Every table of an open emit, in sidecar order, read through the reader."""
    return [
        (
            spec.name,
            emit.query_arrow(f"SELECT * FROM {quote_identifier(spec.name)}", ()),
        )
        for spec in emit.sidecar.tables()
    ]


def capture_run(case: GoldenCase, emit_dir: Path, work_dir: Path) -> dict[str, bytes]:
    """Run `corrupt_emit` for a run-level case and capture its output.

    Args:
        case: A run-level case.
        emit_dir: The case fixture's emit directory.
        work_dir: An empty scratch directory for the output emit.

    Returns:
        `run.jsonl`, `base.json` and `defects.json`, by file name.
    """
    out_dir = work_dir / "out"
    with open_emit(emit_dir) as emit:
        corrupt_emit(emit, case.config(), out_dir)
    with open_emit(out_dir) as corrupted:
        run_bytes = _tables_bytes(_emit_tables(corrupted))
    return {
        "run.jsonl": run_bytes,
        "base.json": (out_dir / "base.json").read_bytes(),
        "defects.json": (out_dir / "defects.json").read_bytes(),
    }


def _outcome_json(outcome: OperationOutcome) -> dict[str, object]:
    """An OperationOutcome as JSON: kind, tables, units and every defect as
    its model JSON, in declared order."""
    return {
        "kind": outcome.kind,
        "tables": list(outcome.tables),
        "units_selected": outcome.units_selected,
        "units_affected": outcome.units_affected,
        "defects": [
            record.model_dump(mode="json", by_alias=True) for record in outcome.defects
        ],
    }


_TableIdentity = tuple["WorkingTable", "TableSpec", "pyarrow.Table"]
"""A working table's entry, spec and data objects, compared by identity."""


def _table_identity(table: WorkingTable) -> _TableIdentity:
    """The objects an apply replaces when it rewrites a table."""
    return (table, table.spec, table.data)


def _was_replaced(before: _TableIdentity | None, table: WorkingTable) -> bool:
    """Whether an apply replaced a table's entry, spec or data."""
    if before is None:
        return True
    return any(
        current is not original
        for current, original in zip(_table_identity(table), before, strict=True)
    )


def _apply_operations(
    config: CorruptConfig, emit: Emit, state: CorruptState
) -> list[OperationOutcome]:
    """Thread every operation's `apply` over `state` with the engine's rule
    label and RNG sub-stream, as `corrupt_emit` does."""
    fork_path = require_single_branch(emit.sidecar)
    outcomes: list[OperationOutcome] = []
    for index, operation in enumerate(config.operations):
        handler = CORRUPTER_REGISTRY[operation.kind]
        outcomes.append(
            handler.apply(
                state,
                operation,
                _resolve_rule(operation, index),
                _operation_rng(config.seed, index),
                fork_path,
                emit.sidecar,
            )
        )
    return outcomes


def capture_apply(case: GoldenCase, emit_dir: Path) -> dict[str, bytes]:
    """Run an apply-level case's operations and capture what they replaced.

    The config is validated and the working state built as `corrupt_emit`
    validates and builds it; the operations then apply in order.

    Args:
        case: An apply-level case.
        emit_dir: The case fixture's emit directory.

    Returns:
        `tables.jsonl` (the canonical content of every table an apply
        replaced, in working-set order) and `outcomes.json`, by file name.
    """
    config = case.config()
    with open_emit(emit_dir) as emit:
        validate_corrupt_config(config, emit.sidecar)
        state = _materialize_state(emit)
        before = {name: _table_identity(table) for name, table in state.tables.items()}
        outcomes = _apply_operations(config, emit, state)
    replaced = [
        (name, table.data)
        for name, table in state.tables.items()
        if _was_replaced(before.get(name), table)
    ]
    outcomes_text = json.dumps(
        [_outcome_json(outcome) for outcome in outcomes], ensure_ascii=False, indent=2
    )
    return {
        "tables.jsonl": _tables_bytes(replaced),
        "outcomes.json": (outcomes_text + "\n").encode("utf-8"),
    }


def capture_case(
    case: GoldenCase, emits: Mapping[str, Path], work_dir: Path
) -> dict[str, bytes]:
    """Capture one case's output at its level.

    Args:
        case: The golden case.
        emits: The fixture name -> emit directory mapping.
        work_dir: An empty scratch directory.

    Returns:
        Every captured file's bytes, by file name.
    """
    emit_dir = emits[case.fixture]
    if case.level == "run":
        return capture_run(case, emit_dir, work_dir)
    return capture_apply(case, emit_dir)
