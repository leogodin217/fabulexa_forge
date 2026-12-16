"""The dimensional `journey` grain (dimensional.md; Claims 24 and 33): its parse
refusals, the `lifecycles` resolution, its `where`, declared values, key
stability, delivery class, foreign-key anchor and the episode join.

The journey world (`write_journey_world`, through
`_support.sidecar_builder.write_emit`): a dimension type `patient` runs `ed`
then `ward` (registry order). Both lifecycles declare `waiting` with one
gloss and `discharged` with two different glosses; `triaged` is `ed`'s only,
`admitted` `ward`'s only.

- p1 starts `ed` at its creation (waiting 0, triaged 10, re-enters triaged at
  15 with no `history` row, discharged 20) and starts it again at 50 (run 2,
  waiting); it never starts `ward`.
- p2 starts `ed` at 5 (waiting, triaged 8) and `ward` at 30 (waiting,
  admitted 35, discharged 60), starting `ward` again at 80 (run 2, waiting).
- `engine__decision` rows name each episode: x1 (p1, ed, run 1), x2 (p1, ed,
  run 2), x3 (p2, ward, run 1).

The trunk is sliced at 100.
"""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
from _support.corrupt_runs import dangle_order_reference, hand_edited, run_corrupt
from _support.dimensional_export import (
    ORDER_CUSTOMER_FK,
    dimensional_config,
    export_dimensional_tables,
    records_dim,
)
from _support.emit_rows import history_row, structural_row
from _support.nhs_pathway_world import (
    NHS_LIFECYCLES,
    widen_nhs_pathway_world,
    write_nhs_pathway_world,
)
from _support.notices import discard_notice_sink
from _support.query_peak import measure_query_peak
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import write_spanning_presentation_typed
from pydantic import ValidationError

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import (
    ExportError,
    FkIntoJourneyTable,
    JourneyLifecycleUnknown,
    PredicateValueOutsideDomain,
)
from fabulexa_forge.exporters.dimensional.engine import (
    build_query_specs,
    export_dimensional,
)
from fabulexa_forge.exporters.dimensional.windowing import window_delivery_class
from fabulexa_forge.exporters.election import resolve_election
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.incremental.windows import Window
from fabulexa_forge.playback.shaped import open_shaped_playback
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path

_Row = tuple[object, ...]

#: (patient_id, lifecycle, run, state, entered_sim_time, left_sim_time) of
#: every journey row over both lifecycles, in the grain's order: the
#: lifecycle's registry position, record, run, sim_time.
EXPECTED_JOURNEY: list[_Row] = [
    ("p1", "ed", 1, "waiting", 0, 10),
    ("p1", "ed", 1, "triaged", 10, 20),
    ("p1", "ed", 1, "discharged", 20, 50),
    ("p1", "ed", 2, "waiting", 50, None),
    ("p2", "ed", 1, "waiting", 5, 8),
    ("p2", "ed", 1, "triaged", 8, None),
    ("p2", "ward", 1, "waiting", 30, 35),
    ("p2", "ward", 1, "admitted", 35, 60),
    ("p2", "ward", 1, "discharged", 60, 80),
    ("p2", "ward", 2, "waiting", 80, None),
]

#: The journey rows' projected columns, in `EXPECTED_JOURNEY`'s order.
_PROJECTED = (
    "patient_id",
    "lifecycle",
    "run",
    "state",
    "entered_sim_time",
    "left_sim_time",
)

#: The natural key over the projected columns (dimensional.md).
_NATURAL_KEY = ["patient_id", "lifecycle", "run", "entered_sim_time"]

#: The `lifecycle` channel's declared values: registry order, each glossed
#: with its lifecycle's description.
_LIFECYCLE_OPTIONS = [
    ("ed", "An emergency-department attendance."),
    ("ward", "An inpatient ward stay."),
]

#: The `state` channel's declared values: first-occurrence order over (ed,
#: ward); `waiting` glossed (both agree), `discharged` not (they differ).
_STATE_OPTIONS = [
    ("waiting", "Waiting to be seen."),
    ("triaged", None),
    ("discharged", None),
    ("admitted", None),
]

#: (record, property, sim_time, value) per `history` row. p1's re-entry of
#: `triaged` at 15 writes none; a run's start writes its state and its run.
_HISTORY: tuple[tuple[str, str, int, str | None], ...] = (
    ("p1", "state__ed", 0, "waiting"),
    ("p1", "run__ed", 0, "1"),
    ("p1", "state__ward", 0, None),
    ("p1", "run__ward", 0, "0"),
    ("p1", "state__ed", 10, "triaged"),
    ("p1", "state__ed", 20, "discharged"),
    ("p1", "state__ed", 50, "waiting"),
    ("p1", "run__ed", 50, "2"),
    ("p2", "state__ed", 5, "waiting"),
    ("p2", "run__ed", 5, "1"),
    ("p2", "state__ward", 5, None),
    ("p2", "run__ward", 5, "0"),
    ("p2", "state__ed", 8, "triaged"),
    ("p2", "state__ward", 30, "waiting"),
    ("p2", "run__ward", 30, "1"),
    ("p2", "state__ward", 35, "admitted"),
    ("p2", "state__ward", 60, "discharged"),
    ("p2", "state__ward", 80, "waiting"),
    ("p2", "run__ward", 80, "2"),
)


# ---------------------------------------------------------------------------
# The journey world
# ---------------------------------------------------------------------------


def _constant(name: str, duckdb_type: str) -> dict[str, object]:
    """An untracked, constant-class property column."""
    return prop_column(
        f"prop__{name}", duckdb_type, history_tracked=False, temporal_class="constant"
    )


def _patient_row(
    structural: dict[str, object],
    ed: tuple[str | None, int, int | None],
    ward: tuple[str | None, int, int | None],
) -> dict[str, object]:
    """A patient's records row; `ed` / `ward` are (state, run, entered)."""
    return {
        **structural,
        "prop__state__ed": ed[0],
        "prop__run__ed": ed[1],
        "prop__entered__ed": ed[2],
        "prop__state__ward": ward[0],
        "prop__run__ward": ward[1],
        "prop__entered__ward": ward[2],
    }


def _decision_row(
    record_id: str, record_index: int, at: int, subject: str, lifecycle: str, run: int
) -> dict[str, object]:
    """One engine__decision on `subject`'s lifecycle run."""
    return {
        **structural_row(record_id, record_index, at, at, "engine", None),
        "prop__lifecycle": lifecycle,
        "prop__run": run,
        "prop__subject": subject,
        "ref_index__subject": 0 if subject == "p1" else 1,
    }


def _lifecycle(name: str, description: str, own_state: str, left: str) -> LifecycleDecl:
    """A patient lifecycle: the shared `waiting`, `own_state`, and a terminal
    `discharged` glossed `left`."""
    return LifecycleDecl(
        name=name,
        initial_state="waiting",
        description=description,
        states=(
            StateDecl("waiting", description="Waiting to be seen."),
            StateDecl(own_state),
            StateDecl(
                "discharged",
                terminal=True,
                deactivates_record=False,
                description=left,
            ),
        ),
    )


def write_journey_world(dest: Path) -> None:
    """The journey world (see the module docstring)."""
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="patient",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                lifecycles=("ed", "ward"),
                element_columns={
                    name: ({"name": "elem__value", "type": "VARCHAR"},)
                    for name in ("roles__bound", "roles__output")
                },
            ),
        ),
        lifecycles=(
            _lifecycle(
                "ed", "An emergency-department attendance.", "triaged", "Left the ED."
            ),
            _lifecycle("ward", "An inpatient ward stay.", "admitted", "Left the ward."),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__decision",
                role="fact",
                description="A decision made on a record's lifecycle run",
                columns=(
                    _constant("lifecycle", "VARCHAR"),
                    _constant("run", "BIGINT"),
                    *reference_columns(
                        "subject",
                        "patient",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
        ),
        rows={
            "records__patient": [
                _patient_row(
                    structural_row("p1", 0, 0, 50, "listed", None),
                    ("waiting", 2, 50),
                    (None, 0, None),
                ),
                _patient_row(
                    structural_row("p2", 1, 5, 80, "listed", None),
                    ("triaged", 1, 8),
                    ("waiting", 2, 80),
                ),
            ],
            "records__engine__decision": [
                _decision_row("x1", 0, 10, "p1", "ed", 1),
                _decision_row("x2", 1, 55, "p1", "ed", 2),
                _decision_row("x3", 2, 35, "p2", "ward", 1),
            ],
            "history": [history_row("patient", *row) for row in _HISTORY],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
    )


@pytest.fixture(scope="module")
def journey_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The journey world, built once per module."""
    dest = tmp_path_factory.mktemp("journey")
    write_journey_world(dest)
    return dest


# ---------------------------------------------------------------------------
# Config builders and readers
# ---------------------------------------------------------------------------


def _config(
    *tables: dict[str, object], keys: dict[str, str] | None = None
) -> dict[str, object]:
    """A `mode: dimensional` export config of `tables`, electing `keys`."""
    config: dict[str, object] = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": list(tables)},
    }
    if keys is not None:
        config["keys"] = keys
    return config


def _projection() -> list[dict[str, object]]:
    """The `_PROJECTED` columns over the journey surface."""
    sources = ("record_id", "lifecycle", "run", "state", "sim_time", "lead_sim_time")
    return [
        {"name": name, "from": source}
        for name, source in zip(_PROJECTED, sources, strict=True)
    ]


def _journey_table(
    name: str = "fact_journey",
    *,
    lifecycles: tuple[str, ...] = ("ward", "ed"),
    key: list[str] | None = None,
    columns: list[dict[str, object]] | None = None,
    **source: object,
) -> dict[str, object]:
    """A journey fact over `patient`'s `lifecycles` (config order as given),
    keyed on `key` (the natural key when None), projecting `columns` (the
    `_PROJECTED` columns when None); `source` adds to the source (`where`).
    """
    return {
        "name": name,
        "role": "fact",
        "source": {
            "grain": "journey",
            "kind": "patient",
            "lifecycles": list(lifecycles),
            **source,
        },
        "key": _NATURAL_KEY if key is None else key,
        "columns": _projection() if columns is None else columns,
    }


def _source_table(source: dict[str, object]) -> dict[str, object]:
    """A fact over `source` (as written) projecting `record_id`."""
    return {
        "name": "t",
        "role": "fact",
        "source": source,
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}],
    }


def _projected_rows(rows: list[dict[str, object]]) -> list[_Row]:
    """Each row's `_PROJECTED` values, in delivery order."""
    return [tuple(row[name] for name in _PROJECTED) for row in rows]


def _journey_rows(emit_dir: Path, table: dict[str, object]) -> list[_Row]:
    """`table`'s projected rows at the one-shot export, delivery order."""
    rows = export_dimensional_tables(emit_dir, _config(table)).rows
    return _projected_rows(rows[str(table["name"])])


def _decision_fact() -> dict[str, object]:
    """`fact_decision`: every decision with its episode's (patient,
    lifecycle, run)."""
    return {
        "name": "fact_decision",
        "role": "fact",
        "source": {"grain": "records", "kind": "engine__decision"},
        "key": ["decision_id"],
        "columns": [
            {"name": "decision_id", "from": "record_id"},
            {"name": "patient_id", "correlation": "prop__subject"},
            {"name": "lifecycle", "from": "prop__lifecycle"},
            {"name": "run", "from": "prop__run"},
        ],
    }


def _declared_values(manifest: dict[str, object], table: str) -> dict[str, object]:
    """The manifest's `enum_options` of `table`'s `lifecycle` and `state`, as
    (value, description) pairs."""
    tables = manifest["tables"]
    assert isinstance(tables, list)
    (entry,) = (t for t in tables if t["name"] == table)
    return {
        c["name"]: [(o["value"], o["description"]) for o in c["enum_options"]]
        for c in entry["columns"]
        if c["name"] in ("lifecycle", "state")
    }


def _readme_declared_values(readme: str, table: str) -> list[str]:
    """The README's value lines of `table`'s section, each column's under a
    line naming it."""
    section = readme.split(f"### {table}\n", 1)[1].split("\n### ", 1)[0]
    lines: list[str] = []
    column = ""
    for line in section.splitlines():
        if line.startswith("- `"):
            column = line.split("`")[1]
        elif line.startswith("  - `"):
            if f"{column}:" not in lines:
                lines.append(f"{column}:")
            lines.append(line)
    return lines


@pytest.fixture(scope="module")
def journey_export(tmp_path_factory: pytest.TempPathFactory, journey_dir: Path) -> Path:
    """The DuckDB export of the journey fact (lifecycles listed `[ward, ed]`)
    and `fact_decision`; its manifest and README beside it."""
    out = tmp_path_factory.mktemp("journey-export") / "journey.duckdb"
    config = ExportConfig.model_validate(_config(_journey_table(), _decision_fact()))
    with open_emit(journey_dir) as emit:
        export_dimensional(
            emit, config, out, "duckdb", None, discard_notice_sink, None, supplements=()
        )
    return out


# ---------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("source", "field", "message"),
    [
        pytest.param(
            {"grain": "journey", "kind": "patient"},
            (),
            "source with grain='journey' requires a non-empty 'lifecycles'",
            id="missing-lifecycles",
        ),
        pytest.param(
            {"grain": "journey", "kind": "patient", "lifecycles": []},
            (),
            "source with grain='journey' requires a non-empty 'lifecycles'",
            id="empty-lifecycles",
        ),
        pytest.param(
            {"grain": "journey", "kind": "patient", "lifecycles": ["ed", "ward", "ed"]},
            (),
            "source with grain='journey': 'lifecycles' repeats ['ed']",
            id="repeated-lifecycle",
        ),
        pytest.param(
            {
                "grain": "journey",
                "kind": "patient",
                "lifecycles": ["ed"],
                "property": "state__ed",
            },
            (),
            "source with grain='journey' does not take 'property'",
            id="property-on-journey",
        ),
        pytest.param(
            {
                "grain": "history_interval",
                "kind": "patient",
                "property": "state__ed",
                "lifecycles": ["ed"],
            },
            (),
            "source with grain='history_interval' does not take 'lifecycles'",
            id="lifecycles-on-history-interval",
        ),
        pytest.param(
            {"grain": "records", "kind": "patient", "lifecycles": ["ed"]},
            (),
            "source with grain='records' does not take 'lifecycles'",
            id="lifecycles-on-records",
        ),
        pytest.param(
            {
                "grain": "journey",
                "kind": "patient",
                "lifecycles": ["ed"],
                "state": {"ed": ["waiting"]},
            },
            ("state",),
            "`state` selects records; on grain 'journey' select with"
            " `where: {state: …}`",
            id="state-on-journey",
        ),
        pytest.param(
            {
                "grain": "journey",
                "kind": "patient",
                "lifecycles": ["ed"],
                "where": {"state": "waiting", "value": "waiting"},
            },
            (),
            "'where' on grain='journey' takes only the keys"
            " ['lifecycle', 'run', 'state']; got ['state', 'value']",
            id="foreign-where-key",
        ),
    ],
)
def test_journey_source_refused_at_parse(
    source: dict[str, object], field: tuple[str, ...], message: str
) -> None:
    """A journey source missing, emptying or repeating `lifecycles`, carrying
    `property` or `state`, or a `where` key other than `lifecycle` / `state`
    / `run` — and `lifecycles` on another grain — is refused at parse, at the
    source's path (`state` at its own field)."""
    with pytest.raises(ValidationError) as excinfo:
        ExportConfig.model_validate(_config(_source_table(source)))

    assert [(error["loc"], error["msg"]) for error in excinfo.value.errors()] == [
        (("dimensional", "tables", 0, "source", *field), f"Value error, {message}")
    ]


def test_journey_source_parses_as_written() -> None:
    """A journey source with `lifecycles` and a `where` over its own keys
    loads, the list in the config's order."""
    where = {"lifecycle": "ed", "state": {"not_in": ["discharged"]}, "run": "1"}
    config = ExportConfig.model_validate(
        _config(_journey_table(lifecycles=("ward", "ed"), where=where))
    )

    assert config.dimensional is not None
    source = config.dimensional.tables[0].source
    assert source.lifecycles == ["ward", "ed"]
    assert source.where is not None
    assert list(source.where) == ["lifecycle", "state", "run"]


# ---------------------------------------------------------------------------
# `lifecycles` resolution (JourneyLifecycleUnknown)
# ---------------------------------------------------------------------------


def test_unknown_lifecycle_refused_with_the_close_match(journey_dir: Path) -> None:
    """A `lifecycles` entry `patient` does not run is refused with
    JourneyLifecycleUnknown naming the location, the entry, the kind's
    lifecycles in registry order and the closest match."""
    table = _journey_table(lifecycles=("ed", "wrd"))

    with pytest.raises(JourneyLifecycleUnknown) as excinfo:
        export_dimensional_tables(journey_dir, _config(table))

    assert str(excinfo.value) == (
        "dimensional.tables[fact_journey].source.lifecycles:\n"
        "  'wrd' is not a lifecycle of type patient.\n"
        "  Its lifecycles: ed, ward.\n"
        "  Did you mean 'ward'?"
    )


def test_journey_over_an_engine_kind_refused(journey_dir: Path) -> None:
    """A journey whose `kind` is no declared type (`engine__decision`) is
    refused with JourneyLifecycleUnknown naming the kind."""
    table = {
        **_journey_table(lifecycles=("ed",)),
        "source": {
            "grain": "journey",
            "kind": "engine__decision",
            "lifecycles": ["ed"],
        },
    }

    with pytest.raises(JourneyLifecycleUnknown) as excinfo:
        export_dimensional_tables(journey_dir, _config(table))

    assert str(excinfo.value).startswith(
        "dimensional.tables[fact_journey].source.lifecycles:\n"
        "  kind 'engine__decision' is not a declared type"
    )


# ---------------------------------------------------------------------------
# Rows and order
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lifecycles", [("ward", "ed"), ("ed", "ward")])
def test_journey_rows_follow_the_registry_order(
    journey_dir: Path, lifecycles: tuple[str, ...]
) -> None:
    """The grain's rows are ordered by the lifecycle's registry position,
    record, run and sim_time, whatever the config's list order: the
    re-entry makes no row, the restart opens a run-2 row, p1 has no `ward`
    row.

    Mutant (killed under `[ward, ed]`): the parts concatenated in the
    config's list order (`journey_lifecycles` returning `source.lifecycles`
    as listed), delivering p2's `ward` rows first. The record-major order is
    killed by the nhs pathway test (`test_nhs_pathway_state.py`), whose
    patients both run two lifecycles."""
    rows = _journey_rows(journey_dir, _journey_table(lifecycles=lifecycles))

    assert rows == EXPECTED_JOURNEY


def test_journey_rows_order_by_run_before_sim_time(
    journey_dir: Path, tmp_path: Path
) -> None:
    """Within a record and lifecycle, `run` orders before the entered
    `sim_time`. A run only grows along a clean tape, so the two agree on any
    clean bundle; a hand-edited `run__ed` (p1's run 1 at 0 rewritten to 3)
    makes p1's run-2 row, entered at 50, sort before its run-3 rows entered
    at 0, 10 and 20. (The journey world is not C18-conformant, so `corrupt`
    refuses it; the edit is by hand.)

    Mutant: `run` and `sim_time` swapped in `_JOURNEY_ORDER_BY`, delivering
    p1's run-3 rows first."""
    bundle = hand_edited(
        journey_dir,
        tmp_path / "run-rewritten",
        [
            "UPDATE history SET value = '3' WHERE record_id = 'p1'"
            " AND property = 'run__ed' AND sim_time = 0"
        ],
    )

    rows = _journey_rows(bundle, _journey_table(lifecycles=("ed",)))

    assert rows[:4] == [
        ("p1", "ed", 2, "waiting", 50, None),
        ("p1", "ed", 3, "waiting", 0, 10),
        ("p1", "ed", 3, "triaged", 10, 20),
        ("p1", "ed", 3, "discharged", 20, 50),
    ]


def test_journey_tie_follows_the_tie_breakers(
    journey_dir: Path, tmp_path: Path
) -> None:
    """A corrupted same-instant tie repeats (lifecycle, record, run,
    sim_time); `lead_sim_time` ASC NULLS LAST then `state` break it, every
    run. p1's `ed` gets three values at 10 by hand (`discharged` collided
    onto 10, an extra `admitted` row copied from `triaged`): two zero-length
    intervals, ordered by state (`discharged` before `triaged`), then the
    one that runs on to 50 (`admitted`, last by `lead_sim_time` though first
    by state).

    Mutants: the `lead_sim_time` tie-breaker dropped (`admitted` first); the
    `state` tie-breaker dropped, or both (`triaged` before `discharged`, the
    derivation's own order)."""
    bundle = hand_edited(
        journey_dir,
        tmp_path / "tie",
        [
            "UPDATE history SET sim_time = 10 WHERE record_id = 'p1'"
            " AND property = 'state__ed' AND value = 'discharged'",
            "INSERT INTO history SELECT * REPLACE ('admitted' AS value)"
            " FROM history WHERE record_id = 'p1' AND property = 'state__ed'"
            " AND value = 'triaged'",
        ],
    )

    rows = _journey_rows(bundle, _journey_table(lifecycles=("ed",)))

    assert rows[:5] == [
        ("p1", "ed", 1, "waiting", 0, 10),
        ("p1", "ed", 1, "discharged", 10, 10),
        ("p1", "ed", 1, "triaged", 10, 10),
        ("p1", "ed", 1, "admitted", 10, 50),
        ("p1", "ed", 2, "waiting", 50, None),
    ]


# ---------------------------------------------------------------------------
# `where` on the journey grain
# ---------------------------------------------------------------------------


def test_where_state_narrows_after_interval_formation(journey_dir: Path) -> None:
    """`where: {state: {not_in: [discharged]}}` keeps the other intervals,
    each ending where its series next changed (p1's triaged interval still
    ends at 20, where it was discharged)."""
    table = _journey_table(where={"state": {"not_in": ["discharged"]}})

    rows = _journey_rows(journey_dir, table)

    assert rows == [row for row in EXPECTED_JOURNEY if row[3] != "discharged"]


def test_where_state_admits_a_state_of_any_listed_lifecycle(
    journey_dir: Path,
) -> None:
    """`admitted`, a `ward` state only, is in the domain of a journey over
    `[ed, ward]`: the union of the listed lifecycles' states."""
    table = _journey_table(where={"state": {"not_in": ["admitted"]}})

    rows = _journey_rows(journey_dir, table)

    assert rows == [row for row in EXPECTED_JOURNEY if row[3] != "admitted"]


@pytest.mark.parametrize(
    ("lifecycles", "value"),
    [
        pytest.param(("ed",), "admitted", id="other-lifecycles-state"),
        pytest.param(("ed", "ward"), "gone", id="no-lifecycles-state"),
    ],
)
def test_where_state_outside_the_listed_lifecycles_refused(
    journey_dir: Path, lifecycles: tuple[str, ...], value: str
) -> None:
    """A `state` value no listed lifecycle declares is refused with
    PredicateValueOutsideDomain at the `where` key's path, naming the
    listed lifecycles."""
    table = _journey_table(lifecycles=lifecycles, where={"state": {"not_in": [value]}})

    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        export_dimensional_tables(journey_dir, _config(table))

    message = str(excinfo.value)
    assert "dimensional.tables[fact_journey].source.where.state" in message
    assert f"'{value}'" in message
    assert f"a state of lifecycles {', '.join(lifecycles)}" in message


# ---------------------------------------------------------------------------
# Declared values (Claim 33)
# ---------------------------------------------------------------------------


def test_manifest_declares_lifecycle_and_state_values(journey_export: Path) -> None:
    """Claim 33: the manifest's `enum_options` of `lifecycle` list the grain's
    lifecycles in registry order glossed with their descriptions, and of
    `state` each state once in first-occurrence order, glossed only where
    the declaring lifecycles agree."""
    manifest_path = journey_export.with_name("journey-dimensional-manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert _declared_values(manifest, "fact_journey") == {
        "lifecycle": _LIFECYCLE_OPTIONS,
        "state": _STATE_OPTIONS,
    }


def test_dictionary_declares_lifecycle_and_state_values(journey_export: Path) -> None:
    """Claim 33: the dictionary's declared values for the journey fact are
    the manifest's, `discharged` carrying no gloss."""
    readme_path = journey_export.with_name("journey-dimensional-readme.md")
    readme = readme_path.read_text(encoding="utf-8")

    assert _readme_declared_values(readme, "fact_journey") == [
        "lifecycle:",
        *(f"  - `{value}`: {gloss}" for value, gloss in _LIFECYCLE_OPTIONS),
        "state:",
        *(
            f"  - `{value}`" + ("" if gloss is None else f": {gloss}")
            for value, gloss in _STATE_OPTIONS
        ),
    ]


# ---------------------------------------------------------------------------
# Key stability and delivery class
# ---------------------------------------------------------------------------


def test_key_over_every_invariant_column_passes(journey_dir: Path) -> None:
    """Key stability: a `key` over `fork_path`, `record_id`, `lifecycle`, `state`,
    `run` and `sim_time` passes KeyColumnsStable and the export renders."""
    columns = [
        {"name": "branch", "from": "fork_path"},
        *_projection()[:5],
    ]
    key = ["branch", *_PROJECTED[:5]]
    table = _journey_table(key=key, columns=columns)

    rows = export_dimensional_tables(journey_dir, _config(table)).rows

    assert len(rows["fact_journey"]) == len(EXPECTED_JOURNEY)


def test_key_over_lead_sim_time_refused(journey_dir: Path) -> None:
    """Key stability: a `key` naming the `lead_sim_time` projection is refused
    by KeyColumnsStable: the interval end moves with the horizon."""
    table = _journey_table(key=[*_NATURAL_KEY, "left_sim_time"])

    with pytest.raises(ExportError) as excinfo:
        export_dimensional_tables(journey_dir, _config(table))

    assert str(excinfo.value).startswith(
        "table 'fact_journey' key column 'left_sim_time': its value can change"
        " over the run"
    )


def test_delivery_class_equals_history_intervals(journey_dir: Path) -> None:
    """The journey grain's incremental delivery class is the one
    `history_interval` has over the same series."""
    interval = {
        **_journey_table("fact_ed_interval"),
        "source": {
            "grain": "history_interval",
            "kind": "patient",
            "property": "state__ed",
        },
        "key": ["patient_id", "entered_sim_time"],
        "columns": [
            {"name": "patient_id", "from": "record_id"},
            {"name": "entered_sim_time", "from": "sim_time"},
            {"name": "left_sim_time", "from": "lead_sim_time"},
        ],
    }
    config = ExportConfig.model_validate(_config(_journey_table(), interval))
    dimensional = config.dimensional
    assert dimensional is not None

    with open_emit(journey_dir) as emit:
        journey, history = (
            window_delivery_class(table, dimensional, emit.sidecar)
            for table in dimensional.tables
        )

    assert journey == history


# ---------------------------------------------------------------------------
# Foreign key anchored on the record
# ---------------------------------------------------------------------------


def test_fk_via_reference_anchors_on_the_record(journey_dir: Path) -> None:
    """An `fk` `via: reference` with no path resolves from the journey row's
    record to `dim_patient`'s elected `record_index` key."""
    columns = [
        *_projection(),
        {"name": "patient_key", "fk": {"to": "dim_patient", "via": "reference"}},
    ]
    config = _config(
        records_dim("dim_patient", "patient", "record_index"),
        _journey_table(columns=columns),
        keys={"patient": "record_index"},
    )

    rows = export_dimensional_tables(journey_dir, config).rows["fact_journey"]

    assert sorted({(row["patient_id"], row["patient_key"]) for row in rows}) == [
        ("p1", 0),
        ("p2", 1),
    ]


def test_fk_into_a_journey_dim_refused(journey_dir: Path) -> None:
    """An fk into a journey-grain dim is refused with FkIntoJourneyTable,
    naming the fk column, the journey table and the records kind to point at
    instead: its population would plan every lifecycle's intervals inside
    the referring table's one query.

    Mutant: `check_fk_target_is_dim` without the journey refusal, which
    compiles (`fk_destination_population_sql`'s property assertion fails)."""
    ward_stay = {
        "name": "dim_ward_stay",
        "role": "dim",
        "source": {"grain": "journey", "kind": "patient", "lifecycles": ["ward"]},
        "key": ["patient_key", "run", "entered"],
        "columns": [
            {"name": "patient_key", "from": "record_id"},
            {"name": "run", "from": "run"},
            {"name": "entered", "from": "sim_time"},
        ],
    }
    decision = {
        "name": "fact_decision",
        "role": "fact",
        "source": {"grain": "records", "kind": "engine__decision"},
        "key": ["decision_id"],
        "columns": [
            {"name": "decision_id", "from": "record_id"},
            {
                "name": "patient_key",
                "fk": {
                    "to": "dim_ward_stay",
                    "via": "reference",
                    "path": ["prop__subject"],
                },
            },
        ],
    }
    config = _config(ward_stay, decision, keys={"patient": "record_id"})

    with pytest.raises(FkIntoJourneyTable) as excinfo:
        export_dimensional_tables(journey_dir, config)

    assert str(excinfo.value) == (
        "FK target 'dim_ward_stay' on 'fact_decision.patient_key' is a"
        " journey-grain table: its rows are lifecycle intervals, not records,"
        " and an fk names a record; point the fk at a records-grain dimension"
        " of kind 'patient'"
    )


def test_journey_notice_counts_journey_rows(tmp_path: Path) -> None:
    """A journey fact's `reference-unrenderable` notice counts journey rows:
    on the UBIGINT spanning variant with o01's customer dangled (seed 5),
    o01's three `fulfilment` journey rows render no presentation key, and
    the one notice counts three references, not o01's one record.

    Mutant: the journey arm of `build_grain_count_sql` counted over
    `_records_query` (one per record)."""
    source = tmp_path / "source"
    source.mkdir()
    write_spanning_presentation_typed(source, "UBIGINT")
    bundle = run_corrupt(
        source, [dangle_order_reference("prop__customer")], tmp_path / "out", 5
    )
    fulfilment = {
        "name": "fact_fulfilment",
        "role": "fact",
        "source": {"grain": "journey", "kind": "order", "lifecycles": ["fulfilment"]},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "customer_key", "fk": ORDER_CUSTOMER_FK},
        ],
    }
    config = dimensional_config(
        {"customer": "presentation_id"},
        [records_dim("dim_customer", "customer", "presentation_id"), fulfilment],
    )

    tables = export_dimensional_tables(bundle, config)

    o01 = [
        row["customer_key"]
        for row in tables.rows["fact_fulfilment"]
        if row["id"] == "o01"
    ]
    assert o01 == [None, None, None]
    assert [n.message.split(":", 1)[0] for n in tables.unrenderable] == [
        "table 'fact_fulfilment' column 'customer_key'"
    ]
    assert " 3 reference(s) " in tables.unrenderable[0].message


# ---------------------------------------------------------------------------
# Episodes join (Claim 24)
# ---------------------------------------------------------------------------


def test_decisions_join_the_journey_rows_of_their_episode(
    journey_export: Path,
) -> None:
    """Claim 24: each decision's (patient, lifecycle, run) joins every journey
    row of that episode: x1 p1's three `ed` run-1 rows, x2 its run-2 row, x3
    p2's three `ward` run-1 rows."""
    with duckdb.connect(str(journey_export), read_only=True) as conn:
        joined = conn.execute(
            'SELECT d."decision_id", j."state", j."entered_sim_time"'
            ' FROM "fact_decision" AS d JOIN "fact_journey" AS j'
            ' USING ("patient_id", "lifecycle", "run") ORDER BY 1, 3'
        ).fetchall()

    assert joined == [
        ("x1", "waiting", 0),
        ("x1", "triaged", 10),
        ("x1", "discharged", 20),
        ("x2", "waiting", 50),
        ("x3", "waiting", 30),
        ("x3", "admitted", 35),
        ("x3", "discharged", 60),
    ]


# ---------------------------------------------------------------------------
# Peak memory: one part per lifecycle
# ---------------------------------------------------------------------------

#: The bound on a nine-lifecycle journey's DuckDB peak over a one-lifecycle
#: journey's, on the widened nhs pathway world (equal load per lifecycle).
_LIFECYCLES_PEAK_RATIO_LIMIT = 2.0


def _journey_parts(emit_dir: Path, lifecycles: tuple[str, ...]) -> tuple[str, ...]:
    """The compiled parts of a journey fact over `patient`'s `lifecycles`."""
    config = ExportConfig.model_validate(_config(_journey_table(lifecycles=lifecycles)))
    assert config.dimensional is not None
    with open_emit(emit_dir) as emit:
        (spec,) = build_query_specs(
            emit,
            config.dimensional,
            None,
            None,
            discard_notice_sink,
            None,
            election=resolve_election(emit.sidecar, None),
            tables=None,
        )
    return spec.parts


def test_journey_peak_stays_near_one_lifecycles(tmp_path: Path) -> None:
    """A journey over nhs's nine lifecycles peaks, on one thread, at most
    `_LIFECYCLES_PEAK_RATIO_LIMIT` times a journey over one of them, on the
    nhs pathway world widened by 2,000 patients per lifecycle: the table
    compiles one part per lifecycle and every executor runs them one at a
    time.

    Measured with one query unioning the nine arms, ordered record-major
    (the shape before the parts): DuckDB plans every arm's interval
    operators at once, and this test failed with `AssertionError:
    (157810688, 23330816)` — 6.76. One part per lifecycle: 23,330,816 /
    23,330,816 = 1.00, identical across three runs. The limit sits 3.4x
    below the first and 2x above the second.
    """
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_nhs_pathway_world(emit_dir)
    widen_nhs_pathway_world(emit_dir, 2000)

    nine, nine_rows = measure_query_peak(
        emit_dir, _journey_parts(emit_dir, NHS_LIFECYCLES), tmp_path / "nine.json"
    )
    one, one_rows = measure_query_peak(
        emit_dir, _journey_parts(emit_dir, NHS_LIFECYCLES[:1]), tmp_path / "one.json"
    )

    assert nine_rows > 8 * one_rows
    assert nine / one <= _LIFECYCLES_PEAK_RATIO_LIMIT, (nine, one)


# ---------------------------------------------------------------------------
# Executors: every one runs the journey's parts (one per lifecycle) in order
# ---------------------------------------------------------------------------


def _incremental_config(*tables: dict[str, object]) -> ExportConfig:
    """`_config(tables)` dripped in windows of 25 ns."""
    return ExportConfig.model_validate(
        {**_config(*tables), "incremental": {"sim_period_ns": 25}}
    )


def _drip(emit_dir: Path, out: Path, fmt: Literal["csv", "duckdb"]) -> list[str]:
    """`--next` of the journey fact over `emit_dir` into `out` until drained;
    each emitting window's label."""
    config = _incremental_config(_journey_table())
    labels: list[str] = []
    with open_emit(emit_dir) as emit:
        for _ in range(10):
            outcome = export_incremental_next(
                emit, config, out, fmt, None, discard_notice_sink, None, supplements=()
            )
            if outcome.status == "drained":
                return labels
            assert outcome.window is not None
            labels.append(outcome.window.label)
    pytest.fail("the drip did not drain within 10 windows")


def _csv_rows(path: Path) -> list[_Row]:
    """A journey CSV's `_PROJECTED` rows, cells parsed back to Python."""
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return [
        (
            row["patient_id"],
            row["lifecycle"],
            int(row["run"]),
            row["state"],
            int(row["entered_sim_time"]),
            int(row["left_sim_time"]) if row["left_sim_time"] else None,
        )
        for row in rows
    ]


def test_duckdb_drip_reconciles_to_the_one_shot(
    journey_dir: Path, tmp_path: Path
) -> None:
    """The DuckDB `--next` drip upserts each window's delta part by part
    (`write_duckdb_window`) and reconciles to the one-shot rows; the delta's
    key check runs over both parts (`resolve_upsert_delivery`)."""
    warehouse = tmp_path / "warehouse.duckdb"

    assert _drip(journey_dir, warehouse, "duckdb")

    with duckdb.connect(str(warehouse), read_only=True) as conn:
        rows = conn.execute(
            f'SELECT {", ".join(_PROJECTED)} FROM "fact_journey"'
        ).fetchall()
    assert sorted(rows, key=repr) == sorted(EXPECTED_JOURNEY, key=repr)


def test_csv_drip_reconciles_to_the_one_shot(journey_dir: Path, tmp_path: Path) -> None:
    """The CSV `--next` drip writes each window's delta parts into one file
    (`_write_csv_specs`), each part's rows after the last's; reconciled by
    the natural key in window order, the deltas are the one-shot rows."""
    out = tmp_path / "drip"
    reconciled: dict[_Row, _Row] = {}

    for label in _drip(journey_dir, out, "csv"):
        delta = _csv_rows(out / label / "fact_journey.csv")
        lifecycles = [row[1] for row in delta]
        assert lifecycles == sorted(lifecycles, key=["ed", "ward"].index), label
        for row in delta:
            reconciled[(row[0], row[1], row[2], row[4])] = row

    assert sorted(reconciled.values(), key=repr) == sorted(EXPECTED_JOURNEY, key=repr)


def test_a_key_repeated_across_parts_is_refused_at_the_window(
    journey_dir: Path,
) -> None:
    """WindowKeyDuplicate counts a key repeated across two parts: (patient,
    state, run) is unique within each lifecycle, but p2 waits in run 1 of
    both `ed` and `ward`, so the window refuses the upsert on the unmarked
    bundle.

    Mutant: the multi-part count summed each part's own repeats (0)."""
    columns = [*_projection()]
    table = _journey_table(key=["patient_id", "state", "run"], columns=columns)
    window = Window(index=0, start_ns=0, end_ns=101, label="all")

    with pytest.raises(ExportError) as excinfo:
        export_dimensional_tables(journey_dir, _config(table), window)

    assert "(1 duplicated key values)" in str(excinfo.value)


def test_shaped_state_delivers_the_parts_in_order(journey_dir: Path) -> None:
    """Shaped playback's `state` at the horizon materializes the parts
    concatenated: the one-shot rows, in the grain's order."""
    config = ExportConfig.model_validate(_config(_journey_table()))
    with open_emit(journey_dir) as emit:
        head = open_shaped_playback(
            emit, config, None, discard_notice_sink, supplements=()
        )
        (table,) = head.state(100)

    assert _projected_rows(table.table.to_pylist()) == EXPECTED_JOURNEY


def test_shaped_window_delivers_each_parts_delta(journey_dir: Path) -> None:
    """Shaped playback's `window` delivers the delta part by part: every
    `ed` row before any `ward` row, the rows the one-shot holds."""
    config = ExportConfig.model_validate(_config(_journey_table()))
    with open_emit(journey_dir) as emit:
        head = open_shaped_playback(
            emit, config, None, discard_notice_sink, supplements=()
        )
        (table,) = head.window(0, 101)

    rows = _projected_rows(table.table.to_pylist())
    assert [row[1] for row in rows] == ["ed"] * 6 + ["ward"] * 4
    assert sorted(rows, key=repr) == sorted(EXPECTED_JOURNEY, key=repr)
