"""The grammar and the one value check in every mode (Claims 3, 5, 7, 9).

Claim 3: on the predicate fixture emit (`_support.predicate_emit`: wards
north, south and NULL) and its corrupted copy (p2's ward the out-of-domain
`zzz`), for every positive X the rows X selects and the rows `{not_in: X}`
selects partition the patients — in source, streaming and dimensional — the
NULL row on the complement's side exactly when X lacks `null`, the defective
row always there.

Claims 5 and 7: one typo'd value is refused with `PredicateValueOutsideDomain`
in source, streaming and every dimensional predicate surface (records `where`,
`fk.where`, `other_where`, a history grain's `where: {value}` read against the
property's own domain); an uncastable one with `PredicateValueUncastable` in
every mode, dimensional at load before any SQL can run.

Claim 9: a `not_in` over a closed domain that excludes every value and NULL
is refused with `PredicateSelectsNothing` in every mode.

Role names: a misspelt `elem__role_name` over a roles collection is refused
with its close match in source, streaming, dimensional and a corrupt
operation's `target.where`; a declared role no row holds selects an empty unit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from _support.dimensional_export import export_dimensional_tables, records_dim
from _support.notices import discard_notice_sink
from _support.predicate_emit import (
    BED,
    DEFECT_WARD,
    OCCURRENCE,
    PATIENT,
    ROLES_BOUND_TABLE,
    WARDS,
    write_corrupted_copy,
    write_predicate_emit,
)
from _support.source_export import export_source_tables

from fabulexa_forge.config.models import CorruptConfig, ExportConfig, StreamConfig
from fabulexa_forge.corrupters.validate import validate_corrupt_config
from fabulexa_forge.errors import (
    CorruptValidationError,
    PredicateSelectsNothing,
    PredicateValueOutsideDomain,
    PredicateValueUncastable,
)
from fabulexa_forge.exporters.dimensional.validation import resolve_table
from fabulexa_forge.reader.emit import open_emit

from .streaming._helpers import collect_events

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

_SPLITS: list[str | list[str | None]] = [
    "north",
    ["north"],
    ["north", "south"],
    ["north", None],
    [None],
    "east",
]
"""The positive values X each split pairs with `{not_in: X}`; `east` is
declared and held by no row."""

_TYPO = "nroth"


@pytest.fixture(scope="module")
def clean_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The clean predicate fixture emit."""
    return write_predicate_emit(tmp_path_factory.mktemp("clean"))


@pytest.fixture(scope="module")
def corrupted_dir(clean_dir: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The corrupted copy: p2's ward is `DEFECT_WARD`."""
    return write_corrupted_copy(clean_dir, tmp_path_factory.mktemp("bad") / "emit")


# ---------------------------------------------------------------------------
# Claim 3: X and {not_in: X} partition the rows, in every mode
# ---------------------------------------------------------------------------


def selected_by(
    value: str | list[str | None], wards: Mapping[str, str | None]
) -> set[str]:
    """The patients whose ward X selects, by the grammar's meaning (NULL only
    when X lists null).

    Args:
        value: The positive value X.
        wards: Each patient's ward on the bundle.

    Returns:
        The selected record ids.
    """
    elements = [value] if isinstance(value, str) else value
    return {record_id for record_id, ward in wards.items() if ward in elements}


def source_split(
    emit_dir: Path, value: object, work: Path
) -> tuple[set[str], set[str]]:
    """The ids of source state tables `where` X and `where` `{not_in: X}`."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {"name": "inside", "kind": PATIENT, "where": {"prop__ward": value}},
                {
                    "name": "outside",
                    "kind": PATIENT,
                    "where": {"prop__ward": {"not_in": value}},
                },
            ]
        },
    }
    tables = export_source_tables(emit_dir, config, work / "split.duckdb")
    return (
        {str(row["id"]) for row in tables.rows["inside"]},
        {str(row["id"]) for row in tables.rows["outside"]},
    )


def streaming_split(
    emit_dir: Path, value: object, work: Path
) -> tuple[set[str], set[str]]:
    """The record ids of state-change streams `where` X and `{not_in: X}`."""
    del work
    config = StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [
                {
                    "name": name,
                    "kind": PATIENT,
                    "properties": ["ward"],
                    "where": {"prop__ward": where},
                }
                for name, where in (("inside", value), ("outside", {"not_in": value}))
            ],
        }
    )
    events = collect_events(emit_dir, config, discard_notice_sink)
    return (
        {event.record_id for event in events if event.topic == "inside"},
        {event.record_id for event in events if event.topic == "outside"},
    )


def dimensional_split(
    emit_dir: Path, value: object, work: Path
) -> tuple[set[str], set[str]]:
    """The keys of records dimensions `where` X and `{not_in: X}`."""
    del work
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [
                records_dim("inside", PATIENT, "record_id", {"prop__ward": value}),
                records_dim(
                    "outside", PATIENT, "record_id", {"prop__ward": {"not_in": value}}
                ),
            ]
        },
    }
    tables = export_dimensional_tables(emit_dir, config)
    return (
        {str(row["key"]) for row in tables.rows["inside"]},
        {str(row["key"]) for row in tables.rows["outside"]},
    )


@pytest.mark.parametrize("split", [source_split, streaming_split, dimensional_split])
@pytest.mark.parametrize("value", _SPLITS)
@pytest.mark.parametrize("bundle", ["clean", "corrupted"])
def test_value_and_its_complement_partition_the_rows(
    request: pytest.FixtureRequest,
    tmp_path: Path,
    bundle: str,
    value: str | list[str | None],
    split: Callable[[Path, object, Path], tuple[set[str], set[str]]],
) -> None:
    """X selects exactly its rows; `{not_in: X}` selects every other row —
    the NULL row unless X lists null, the out-of-domain row always."""
    emit_dir: Path = request.getfixturevalue(f"{bundle}_dir")
    wards = {**WARDS, "p2": DEFECT_WARD} if bundle == "corrupted" else WARDS
    expected = selected_by(value, wards)

    inside, outside = split(emit_dir, value, tmp_path)

    assert inside == expected
    assert outside == set(WARDS) - expected


# ---------------------------------------------------------------------------
# Claims 5, 7: one error per refusal, every mode
# ---------------------------------------------------------------------------


def source_config(where: Mapping[str, object]) -> dict[str, object]:
    """A source state table `typo` over patients, narrowed by `where`."""
    return {
        "title": "Test export",
        "mode": "source",
        "source": {"tables": [{"name": "typo", "kind": PATIENT, "where": dict(where)}]},
    }


def run_source(emit_dir: Path, where: Mapping[str, object], work: Path) -> None:
    """Export `source_config(where)`."""
    export_source_tables(emit_dir, source_config(where), work / "typo.duckdb")


def run_streaming(emit_dir: Path, where: Mapping[str, object], work: Path) -> None:
    """Stream a patient state-change stream `typo` narrowed by `where`."""
    del work
    config = StreamConfig.model_validate(
        {
            "content": "state-changes",
            "streams": [
                {
                    "name": "typo",
                    "kind": PATIENT,
                    "properties": ["ward"],
                    "where": dict(where),
                }
            ],
        }
    )
    collect_events(emit_dir, config, discard_notice_sink)


def run_dimensional(emit_dir: Path, where: Mapping[str, object], work: Path) -> None:
    """Compile a records dimension `typo` over patients narrowed by `where`."""
    del work
    export_dimensional_tables(
        emit_dir,
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [records_dim("typo", PATIENT, "record_id", where)]
            },
        },
    )


_MODE_RUNS = [
    pytest.param(run_source, "source.tables[typo].where", id="source"),
    pytest.param(run_streaming, "streams[typo].where", id="streaming"),
    pytest.param(
        run_dimensional, "dimensional.tables[typo].source.where", id="dimensional"
    ),
]


@pytest.mark.parametrize(("run", "where_path"), _MODE_RUNS)
def test_typo_refused_alike_in_every_mode(
    clean_dir: Path,
    tmp_path: Path,
    run: Callable[[Path, Mapping[str, object], Path], None],
    where_path: str,
) -> None:
    """One typo'd value raises `PredicateValueOutsideDomain` with one message
    shape in every mode, only the location differing."""
    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        run(clean_dir, {"prop__ward": {"not_in": ["south", _TYPO]}}, tmp_path)

    assert str(excinfo.value) == (
        f"{where_path}.prop__ward:\n"
        f"  '{_TYPO}' is not a declared value of patient.ward.\n"
        "  Declared values: north, south, east.\n"
        "  Did you mean 'north'?"
    )


@pytest.mark.parametrize(("run", "where_path"), _MODE_RUNS)
def test_uncastable_refused_alike_in_every_mode(
    clean_dir: Path,
    tmp_path: Path,
    run: Callable[[Path, Mapping[str, object], Path], None],
    where_path: str,
) -> None:
    """An element that does not cast raises `PredicateValueUncastable` in
    every mode, located at the config path."""
    with pytest.raises(PredicateValueUncastable) as excinfo:
        run(clean_dir, {"prop__score": ["1", "abc"]}, tmp_path)

    assert str(excinfo.value) == (
        f"{where_path}.prop__score: 'abc' does not cast to BIGINT"
    )


@pytest.mark.parametrize(("run", "where_path"), _MODE_RUNS)
def test_not_in_covering_closed_domain_selects_nothing_in_every_mode(
    clean_dir: Path,
    tmp_path: Path,
    run: Callable[[Path, Mapping[str, object], Path], None],
    where_path: str,
) -> None:
    """Claim 9: a `not_in` excluding every declared ward and NULL raises
    `PredicateSelectsNothing` in every mode, located at the config path."""
    with pytest.raises(PredicateSelectsNothing) as excinfo:
        run(
            clean_dir,
            {"prop__ward": {"not_in": ["south", None, "east", "north"]}},
            tmp_path,
        )

    assert str(excinfo.value).startswith(f"{where_path}.prop__ward: ")


def fk_where_table(where: Mapping[str, object]) -> dict[str, object]:
    """A visit fact whose membership foreign key into `dim_patient` reads its
    `attendees` narrowed by `where`."""
    return {
        "name": "fact_visit",
        "role": "fact",
        "source": {"grain": "records", "kind": OCCURRENCE},
        "key": ["visit_id"],
        "columns": [
            {"name": "visit_id", "from": "record_id"},
            {
                "name": "patient_key",
                "fk": {
                    "to": "dim_patient",
                    "via": "membership",
                    "property": "attendees",
                    "where": dict(where),
                },
            },
        ],
    }


def other_where_table(where: Mapping[str, object]) -> dict[str, object]:
    """A patient fact with an elapsed column whose `other_where` is `where`."""
    return {
        "name": "fact_wait",
        "role": "fact",
        "source": {"grain": "records", "kind": PATIENT},
        "key": ["patient_id"],
        "columns": [
            {"name": "patient_id", "from": "record_id"},
            {
                "name": "wait",
                "derived": {
                    "elapsed": {
                        "correlate_on": "prop__code",
                        "other_where": dict(where),
                        "start_source": "created_sim_time",
                        "end_source": "created_sim_time",
                        "unit": "minutes",
                    }
                },
            },
        ],
    }


def history_where_table(where: Mapping[str, object]) -> dict[str, object]:
    """A `history_point` fact over patients' `band`, narrowed by `where`."""
    return {
        "name": "fact_band",
        "role": "fact",
        "source": {
            "grain": "history_point",
            "kind": PATIENT,
            "property": "band",
            "where": dict(where),
        },
        "key": ["patient_id", "at"],
        "columns": [
            {"name": "patient_id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
        ],
    }


@pytest.mark.parametrize(
    ("table", "where", "location", "element", "domain"),
    [
        pytest.param(
            fk_where_table,
            {"member__who__kind": "patint"},
            "dimensional.tables[fact_visit].columns[patient_key].fk.where"
            ".member__who__kind",
            "patint",
            "a kind engine__occurrence.attendees.who can reference",
            id="fk.where",
        ),
        pytest.param(
            other_where_table,
            {"prop__ward": _TYPO},
            "dimensional.tables[fact_wait].columns[wait].derived.elapsed"
            ".other_where.prop__ward",
            _TYPO,
            "a declared value of patient.ward",
            id="other_where",
        ),
        pytest.param(
            history_where_table,
            {"value": "hgih"},
            "dimensional.tables[fact_band].source.where.value",
            "hgih",
            "a declared value of patient.band",
            id="history-value",
        ),
    ],
)
def test_dimensional_predicate_surfaces_refuse_outside_values(
    clean_dir: Path,
    table: Callable[[Mapping[str, object]], dict[str, object]],
    where: Mapping[str, object],
    location: str,
    element: str,
    domain: str,
) -> None:
    """`fk.where`, `other_where` and a history grain's `where: {value}` (read
    against the property's own declaration) refuse an outside value, located
    at the surface's config path."""
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {
            "tables": [records_dim("dim_patient", PATIENT, "record_id"), table(where)]
        },
    }
    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        export_dimensional_tables(clean_dir, config)

    assert str(excinfo.value).startswith(f"{location}:\n  '{element}' is not {domain}.")


def test_dimensional_uncastable_refused_at_load_before_any_sql(
    clean_dir: Path,
) -> None:
    """`resolve_table` — handed the sidecar alone, no connection to run SQL
    on — refuses an uncastable dimensional `where` element."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    records_dim("dim_score", PATIENT, "record_id", {"prop__score": "x"})
                ]
            },
        }
    )
    dimensional = config.dimensional
    assert dimensional is not None
    with (
        open_emit(clean_dir) as emit,
        pytest.raises(PredicateValueUncastable) as excinfo,
    ):
        resolve_table(
            dimensional.tables[0],
            dimensional,
            emit.sidecar,
            discard_notice_sink,
            anchor=None,
            election=None,
        )

    assert str(excinfo.value) == (
        "dimensional.tables[dim_score].source.where.prop__score:"
        " 'x' does not cast to BIGINT"
    )


# ---------------------------------------------------------------------------
# Role names: a misspelt role refused in every mode
# ---------------------------------------------------------------------------

_ROLES_REF = {"kind": BED, "property": "roles__bound"}
"""The `membership:` reference to bed's roles collection."""

_ROLE_TYPO = "carrer"
_ROLE_REFUSAL = (
    f"  '{_ROLE_TYPO}' is not a role of bed.roles__bound.\n"
    "  Declared values: carer.\n"
    "  Did you mean 'carer'?"
)


def role_junction(emit_dir: Path, role: str, work: Path) -> list[object]:
    """The rows of a source junction over bed's roles narrowed to `role`."""
    config = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "roles",
                    "membership": _ROLES_REF,
                    "where": {"elem__role_name": role},
                }
            ]
        },
    }
    return list(
        export_source_tables(emit_dir, config, work / "roles.duckdb").rows["roles"]
    )


def role_stream(emit_dir: Path, role: str, work: Path) -> list[object]:
    """The events of a membership stream over bed's roles narrowed to `role`."""
    del work
    config = StreamConfig.model_validate(
        {
            "content": "membership-events",
            "streams": [
                {
                    "name": "roles",
                    "membership": _ROLES_REF,
                    "fields": ["role_name"],
                    "where": {"elem__role_name": role},
                }
            ],
        }
    )
    return list(collect_events(emit_dir, config, discard_notice_sink))


def role_fact(emit_dir: Path, role: str, work: Path) -> list[object]:
    """The rows of a membership-grain fact over bed's roles narrowed to `role`."""
    del work
    table = {
        "name": "roles",
        "role": "fact",
        "source": {
            "grain": "membership",
            **_ROLES_REF,
            "where": {"elem__role_name": role},
        },
        "key": ["bed_id", "join_index"],
        "columns": [
            {"name": "bed_id", "from": "record_id"},
            {"name": "join_index", "from": "join_index"},
        ],
    }
    config = {
        "title": "Test export",
        "mode": "dimensional",
        "dimensional": {"tables": [table]},
    }
    return list(export_dimensional_tables(emit_dir, config).rows["roles"])


_ROLE_RUNS = [
    pytest.param(role_junction, "source.tables[roles].where", id="source"),
    pytest.param(role_stream, "streams[roles].where", id="streaming"),
    pytest.param(role_fact, "dimensional.tables[roles].source.where", id="dimensional"),
]


@pytest.mark.parametrize(("run", "where_path"), _ROLE_RUNS)
def test_misspelt_role_refused_in_every_mode(
    clean_dir: Path,
    tmp_path: Path,
    run: Callable[[Path, str, Path], list[object]],
    where_path: str,
) -> None:
    """A role the lifecycle does not declare is refused at load with the
    close match, where it once selected nothing."""
    with pytest.raises(PredicateValueOutsideDomain) as excinfo:
        run(clean_dir, _ROLE_TYPO, tmp_path)

    assert str(excinfo.value) == (f"{where_path}.elem__role_name:\n{_ROLE_REFUSAL}")


@pytest.mark.parametrize(("run", "where_path"), _ROLE_RUNS)
def test_declared_role_no_row_holds_selects_an_empty_unit(
    clean_dir: Path,
    tmp_path: Path,
    run: Callable[[Path, str, Path], list[object]],
    where_path: str,
) -> None:
    """`carer` is declared and no binding holds it: accepted, and empty."""
    del where_path
    assert run(clean_dir, "carer", tmp_path) == []


def test_misspelt_role_refused_in_a_corrupt_where(clean_dir: Path) -> None:
    """A corrupt operation's `target.where` refuses the misspelt role alike."""
    config = CorruptConfig.model_validate(
        {
            "seed": 1,
            "operations": [
                {
                    "kind": "duplicate_rows",
                    "target": {
                        "table": ROLES_BOUND_TABLE,
                        "where": {"elem__role_name": _ROLE_TYPO},
                    },
                    "amount": {"rate": 1.0},
                }
            ],
        }
    )
    with open_emit(clean_dir) as emit, pytest.raises(CorruptValidationError) as excinfo:
        validate_corrupt_config(config, emit.sidecar)

    assert str(excinfo.value) == (
        f"operations[0].target.where.elem__role_name:\n{_ROLE_REFUSAL}"
    )
