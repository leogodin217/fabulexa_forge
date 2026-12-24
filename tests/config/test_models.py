"""Tests for config model parse-time validators.

Each test asserts on model behavior (structural constraints), not that Pydantic
parses successfully — the invariants are tested, not the library.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml
from pydantic import ValidationError

from exporters.companion._fixtures import titled_config
from fabulexa_forge.config.loader import load_export_config, load_yaml_mapping
from fabulexa_forge.config.models import (
    BoolParseElection,
    BoolTexts,
    ColumnDecl,
    DateParseElection,
    DateParseSpec,
    DecimalSpec,
    DerivedSpec,
    DimensionalConfig,
    DurationElection,
    ElapsedSpec,
    ExcludeDecl,
    ExportConfig,
    FkClause,
    IncrementalConfig,
    JsonKeysSpec,
    KindStream,
    LookupClause,
    PathHop,
    RebaseConfig,
    RenameEntry,
    ScdWindowSpec,
    SourceDecl,
    SourceEventSourceDecl,
    SourceTableDecl,
    StrictBaseModel,
    TableDecl,
    TimestampSpec,
    ValueMapSpec,
)
from fabulexa_forge.errors import ConfigError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

MINIMAL_RECORDS_SOURCE = {"grain": "records", "kind": "actor"}
MINIMAL_HISTORY_SOURCE = {
    "grain": "history_point",
    "kind": "actor",
    "property": "status",
}
MEMBERSHIP_SOURCE = {"grain": "membership", "kind": "actor", "property": "roles"}

MINIMAL_COLUMN = {"name": "id", "from": "record_id"}
MINIMAL_TABLE = {
    "name": "dim_x",
    "role": "dim",
    "scd": "type1",
    "source": MINIMAL_RECORDS_SOURCE,
    "key": ["id"],
    "columns": [MINIMAL_COLUMN],
}


def _make_table(**overrides: object) -> dict:
    return {**MINIMAL_TABLE, **overrides}


# ---------------------------------------------------------------------------
# Doc worked config round-trip
# ---------------------------------------------------------------------------

WORKED_CONFIG = {
    "title": "Test export",
    "mode": "dimensional",
    "dimensional": {
        "exclude": {"kinds": ["scheduler", "clock"]},
        "tables": [
            {
                "name": "dim_patient",
                "role": "dim",
                "scd": "type2",
                "source": {"grain": "records", "kind": "actor"},
                "key": ["id", "valid_from"],
                "columns": [
                    {"name": "id", "from": "record_id"},
                    {"name": "person_gender_code", "from": "prop__gender_code"},
                    {"name": "status", "from": "prop__status"},
                    {"name": "admission_count", "from": "prop__admission_count"},
                    {"name": "total_spell_tariff", "null": True},
                    {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
                    {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
                    {"name": "active", "from": "active"},
                ],
            },
            {
                "name": "dim_consultant",
                "role": "dim",
                "scd": "type1",
                "source": {
                    "grain": "records",
                    "kind": "entity",
                    "where": {"prop__entity_type": "consultant"},
                },
                "key": ["id", "valid_from"],
                "columns": [
                    {"name": "id", "from": "record_id"},
                    {"name": "main_specialty", "from": "prop__main_specialty"},
                    {"name": "grade", "from": "prop__grade"},
                    {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
                    {"name": "valid_to", "null": True},
                ],
            },
            {
                "name": "fact_ed_arrival",
                "role": "fact",
                "source": {
                    "grain": "records",
                    "kind": "tick_decision",
                    "where": {"prop__decision_type": "ed_arrival"},
                },
                "key": ["decision_id"],
                "columns": [
                    {"name": "decision_id", "from": "record_id"},
                    {
                        "name": "timestamp",
                        "derived": {"timestamp": {"source": "last_mutation_sim_time"}},
                    },
                    {
                        "name": "event_sequence",
                        "derived": {
                            "ordinal": {
                                "partition_by": "patient_id",
                                "order_by": "timestamp",
                            }
                        },
                    },
                    {
                        "name": "patient_id",
                        "fk": {"to": "dim_patient", "via": "reference"},
                    },
                    {
                        "name": "consultant_id",
                        "fk": {
                            "to": "dim_consultant",
                            "via": "membership",
                            "where": {"elem__role_name": "surgeon"},
                        },
                    },
                    {"name": "attendance_id", "correlation": "prop__journey_instance"},
                    {"name": "state", "from": "prop__decision_type"},
                ],
            },
            {
                "name": "fact_medication_administered",
                "role": "fact",
                "source": {
                    "grain": "membership",
                    "kind": "tick_decision",
                    "property": "bindings",
                    "where": {"elem__role_name": "admitted_meds"},
                },
                "key": ["decision_id", "pick_index"],
                "columns": [
                    {"name": "decision_id", "from": "record_id"},
                    {"name": "pick_index", "from": "elem__pick_index"},
                    {
                        "name": "timestamp",
                        "derived": {"timestamp": {"source": "joined_sim_time"}},
                    },
                    {
                        "name": "patient_id",
                        "fk": {"to": "dim_patient", "via": "reference"},
                    },
                    {
                        "name": "medication_id",
                        "fk": {"to": "dim_medication", "via": "membership"},
                    },
                    {
                        "name": "event_sequence",
                        "derived": {
                            "ordinal": {
                                "partition_by": "patient_id",
                                "order_by": "timestamp",
                            }
                        },
                    },
                ],
            },
            {
                "name": "fact_fft_response",
                "role": "fact",
                "source": {
                    "grain": "history_point",
                    "kind": "actor",
                    "property": "fft_outcome",
                },
                "key": ["decision_id"],
                "columns": [
                    {"name": "decision_id", "from": "record_id"},
                    {
                        "name": "timestamp",
                        "derived": {"timestamp": {"source": "sim_time"}},
                    },
                    {
                        "name": "recommendation_score",
                        "derived": {
                            "value_map": {
                                "from": "value",
                                "map": {
                                    "very_poor": 1,
                                    "poor": 2,
                                    "neither": 3,
                                    "good": 4,
                                    "very_good": 5,
                                },
                            }
                        },
                    },
                    {"name": "patient_id", "from": "record_id"},
                ],
            },
            {
                "name": "fact_journey_states",
                "role": "fact",
                "source": {
                    "grain": "history_interval",
                    "kind": "journey_instance",
                    "property": "state",
                },
                "key": ["journey_instance_id", "entered_at"],
                "columns": [
                    {"name": "journey_instance_id", "from": "record_id"},
                    {"name": "state", "from": "value"},
                    {
                        "name": "entered_at",
                        "derived": {"timestamp": {"source": "sim_time"}},
                    },
                    {
                        "name": "exited_at",
                        "derived": {"timestamp": {"source": "lead_sim_time"}},
                    },
                ],
            },
        ],
    },
}


def test_worked_config_round_trips() -> None:
    """The doc's worked config parses to a fully typed ExportConfig."""
    config = ExportConfig.model_validate(WORKED_CONFIG)
    assert config.mode == "dimensional"
    assert config.dimensional is not None
    dim = config.dimensional
    assert dim.exclude is not None
    assert dim.exclude.kinds == ["scheduler", "clock"]
    assert len(dim.tables) == 6

    # dim_patient: SCD-2, records grain, 8 columns
    dim_patient = dim.tables[0]
    assert dim_patient.name == "dim_patient"
    assert dim_patient.role == "dim"
    assert dim_patient.scd == "type2"
    assert dim_patient.source.grain == "records"
    assert dim_patient.source.kind == "actor"
    assert len(dim_patient.columns) == 8
    assert dim_patient.key == ["id", "valid_from"]

    # null column
    null_col = next(c for c in dim_patient.columns if c.name == "total_spell_tariff")
    assert null_col.null is True

    # scd_window derived column
    valid_from_col = next(c for c in dim_patient.columns if c.name == "valid_from")
    assert valid_from_col.derived is not None
    assert valid_from_col.derived.scd_window == "valid_from"

    # dim_consultant: where on records grain
    dim_consultant = dim.tables[1]
    assert dim_consultant.source.where == {"prop__entity_type": "consultant"}
    assert dim_consultant.scd == "type1"

    # fact_ed_arrival: fk reference and membership, correlation, derived ordinal + timestamp
    fact_ed = dim.tables[2]
    assert fact_ed.role == "fact"
    assert fact_ed.scd is None
    patient_fk = next(c for c in fact_ed.columns if c.name == "patient_id")
    assert patient_fk.fk is not None
    assert patient_fk.fk.via == "reference"
    consultant_fk = next(c for c in fact_ed.columns if c.name == "consultant_id")
    assert consultant_fk.fk is not None
    assert consultant_fk.fk.via == "membership"
    assert consultant_fk.fk.where == {"elem__role_name": "surgeon"}
    corr_col = next(c for c in fact_ed.columns if c.name == "attendance_id")
    assert corr_col.correlation == "prop__journey_instance"

    # fact_medication_administered: membership grain with where
    fact_med = dim.tables[3]
    assert fact_med.source.grain == "membership"
    assert fact_med.source.where == {"elem__role_name": "admitted_meds"}
    assert fact_med.source.property == "bindings"

    # fact_fft_response: history_point grain, value_map derived
    fact_fft = dim.tables[4]
    assert fact_fft.source.grain == "history_point"
    rec_score = next(c for c in fact_fft.columns if c.name == "recommendation_score")
    assert rec_score.derived is not None
    assert rec_score.derived.value_map is not None
    assert rec_score.derived.value_map.from_ == "value"
    assert rec_score.derived.value_map.map["very_poor"] == 1
    assert rec_score.derived.value_map.map["very_good"] == 5

    # fact_journey_states: history_interval grain, lead_sim_time
    fact_js = dim.tables[5]
    assert fact_js.source.grain == "history_interval"
    exited = next(c for c in fact_js.columns if c.name == "exited_at")
    assert exited.derived is not None
    assert exited.derived.timestamp is not None
    assert exited.derived.timestamp.source == "lead_sim_time"


# ---------------------------------------------------------------------------
# exactly_one_column_mode
# ---------------------------------------------------------------------------


def test_column_zero_modes_raises() -> None:
    """A column with no source mode raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        ColumnDecl.model_validate({"name": "x"})


def test_column_two_modes_raises() -> None:
    """A column with two source modes raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        ColumnDecl.model_validate({"name": "x", "from": "record_id", "null": True})


# ---------------------------------------------------------------------------
# exactly_one_derived
# ---------------------------------------------------------------------------


def test_derived_zero_fields_raises() -> None:
    """A DerivedSpec with no field set raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate({})


def test_derived_two_fields_raises() -> None:
    """A DerivedSpec with two fields set raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {
                "ordinal": {"partition_by": "a", "order_by": "b"},
                "timestamp": {"source": "sim_time"},
            }
        )


def test_derived_scd_window_and_timestamp_raises() -> None:
    """scd_window + timestamp combination raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {"scd_window": "valid_from", "timestamp": {"source": "sim_time"}}
        )


_ELAPSED_BASE_PAYLOAD = {
    "correlate_on": "attendance_id",
    "other_where": {"state": "ed_arrival"},
    "start_source": "last_mutation_sim_time",
    "end_source": "last_mutation_sim_time",
}
_ELAPSED_PAYLOAD = {**_ELAPSED_BASE_PAYLOAD, "unit": "minutes"}


def test_derived_elapsed_alone_parses() -> None:
    """A DerivedSpec with only `elapsed` set parses into a typed ElapsedSpec."""
    spec = DerivedSpec.model_validate({"elapsed": _ELAPSED_PAYLOAD})
    assert spec.elapsed is not None
    assert spec.elapsed.correlate_on == "attendance_id"
    assert spec.elapsed.other_where == {"state": "ed_arrival"}
    assert spec.elapsed.start_source == "last_mutation_sim_time"
    assert spec.elapsed.end_source == "last_mutation_sim_time"
    assert spec.elapsed.unit == "minutes"
    assert spec.ordinal is None
    assert spec.value_map is None
    assert spec.timestamp is None
    assert spec.scd_window is None


def test_derived_elapsed_and_timestamp_raises() -> None:
    """elapsed + timestamp combination raises (exactly_one_derived covers
    the 'elapsed' arm)."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {"elapsed": _ELAPSED_PAYLOAD, "timestamp": {"source": "sim_time"}}
        )


def test_derived_elapsed_and_scd_window_raises() -> None:
    """elapsed + scd_window combination raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {"elapsed": _ELAPSED_PAYLOAD, "scd_window": "valid_from"}
        )


def test_derived_date_parse_alone_parses() -> None:
    """A DerivedSpec with only `date_parse` set parses into a typed DateParseSpec."""
    spec = DerivedSpec.model_validate(
        {"date_parse": {"from": "prop__dob", "format": "%Y-%m-%d"}}
    )
    assert spec.date_parse is not None
    assert spec.date_parse.from_ == "prop__dob"
    assert spec.date_parse.format == "%Y-%m-%d"
    assert spec.elapsed is None
    assert spec.timestamp is None


def test_derived_date_parse_and_timestamp_raises() -> None:
    """date_parse + timestamp combination raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {
                "date_parse": {"from": "prop__dob", "format": "%Y-%m-%d"},
                "timestamp": {"source": "sim_time"},
            }
        )


# ---------------------------------------------------------------------------
# derived: decimal / derived: json_keys (value-rendering-elections
# Phase 5 — the dimensional derived spellings)
# ---------------------------------------------------------------------------


def test_derived_decimal_alone_parses() -> None:
    """A DerivedSpec with only `decimal` set parses into a typed DecimalSpec."""
    spec = DerivedSpec.model_validate(
        {"decimal": {"from": "prop__amount", "as": [4, 3]}}
    )
    assert spec.decimal is not None
    assert spec.decimal.from_ == "prop__amount"
    assert spec.decimal.as_ == (4, 3)
    assert spec.date_parse is None
    assert spec.json_keys is None


def test_derived_decimal_and_timestamp_raises() -> None:
    """decimal + timestamp combination raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {
                "decimal": {"from": "prop__amount", "as": [4, 3]},
                "timestamp": {"source": "sim_time"},
            }
        )


@pytest.mark.parametrize(
    "precision,scale",
    [(0, 0), (39, 0), (4, 5), (4, -1)],
)
def test_decimal_spec_bounds_rejects(precision: int, scale: int) -> None:
    """DecimalSpec rejects precision outside 1..38 or scale outside 0..precision —
    the same bounds `DecimalElection.decimal_bounds` enforces (shared validator)."""
    with pytest.raises(ValidationError):
        DecimalSpec.model_validate({"from": "prop__amount", "as": [precision, scale]})


def test_derived_json_keys_alone_parses() -> None:
    """A DerivedSpec with only `json_keys` set parses into a typed
    JsonKeysSpec."""
    spec = DerivedSpec.model_validate(
        {"json_keys": {"from": "prop__payload", "round": {"discount": 2}}}
    )
    assert spec.json_keys is not None
    assert spec.json_keys.from_ == "prop__payload"
    assert spec.json_keys.round == {"discount": 2}
    assert spec.decimal is None
    assert spec.date_parse is None


def test_derived_json_keys_and_decimal_raises() -> None:
    """json_keys + decimal combination raises."""
    with pytest.raises(ValidationError, match="exactly one"):
        DerivedSpec.model_validate(
            {
                "json_keys": {"from": "prop__payload", "round": {"x": 2}},
                "decimal": {"from": "prop__amount", "as": [4, 3]},
            }
        )


def test_json_keys_spec_empty_round_rejects() -> None:
    """JsonKeysSpec rejects an empty `round` map — the same shape
    `JsonKeys.json_keys_shape` enforces (shared validator)."""
    with pytest.raises(ValidationError, match="json_keys.round names no key"):
        JsonKeysSpec.model_validate({"from": "prop__payload", "round": {}})


def test_json_keys_spec_digits_out_of_range_rejects() -> None:
    """JsonKeysSpec rejects a digits value outside 0..12."""
    with pytest.raises(ValidationError, match="0..12"):
        JsonKeysSpec.model_validate(
            {"from": "prop__payload", "round": {"discount": 13}}
        )


# ---------------------------------------------------------------------------
# duration: the `render` form and derived: duration
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("unit", ["days", "hours", "minutes"])
def test_duration_loads_on_every_source_surface(unit: str) -> None:
    """A source table's and an events source's `render` take `{duration: <unit>}`,
    and `derived: duration` takes a source column and the unit."""
    entry = {"duration": unit}
    table = SourceTableDecl.model_validate(
        {"name": "orders", "kind": "order", "render": {"prop__terms": entry}}
    )
    events = SourceEventSourceDecl.model_validate(
        {"kind": "order", "render": {"terms": entry}}
    )
    derived = DerivedSpec.model_validate(
        {"duration": {"from": "prop__terms", "unit": unit}}
    )

    assert table.render == {"prop__terms": DurationElection.model_validate(entry)}
    assert events.render == {"terms": DurationElection.model_validate(entry)}
    assert derived.duration is not None
    assert (derived.duration.from_, derived.duration.unit) == ("prop__terms", unit)


@pytest.mark.parametrize(
    ("spec", "field"),
    [
        pytest.param({"from": "prop__terms"}, "unit", id="no-unit"),
        pytest.param({"unit": "days"}, "from", id="no-source"),
        pytest.param({"from": "prop__terms", "unit": "seconds"}, "unit", id="seconds"),
        pytest.param({"from": "prop__terms", "unit": "days", "as": 1}, "as", id="more"),
    ],
)
def test_derived_duration_refuses_a_malformed_spec(
    spec: dict[str, object], field: str
) -> None:
    """A missing source or unit, a unit outside the three, and an unknown field
    are refused at load, the error naming the field."""
    with pytest.raises(ValidationError, match=rf"(?m)^duration\.{field}$"):
        DerivedSpec.model_validate({"duration": spec})


@pytest.mark.parametrize("entry", [{"duration": "seconds"}, {"duration": None}, {}])
def test_render_duration_refuses_a_malformed_entry(entry: dict[str, object]) -> None:
    """A unit outside the three, an empty one and an empty entry are refused at
    load, the error naming the column."""
    with pytest.raises(ValidationError, match=r"(?m)^render\.prop__terms"):
        SourceTableDecl.model_validate(
            {"name": "orders", "kind": "order", "render": {"prop__terms": entry}}
        )


def test_absent_duration_is_left_out_of_the_dump() -> None:
    """A column that elects no duration dumps without the key, so the manifest
    and the drip fingerprint of its config do not name it."""
    spec = DerivedSpec.model_validate(
        {"decimal": {"from": "prop__amount", "as": [4, 3]}}
    )
    assert "duration" not in spec.model_dump(mode="json")


def test_derived_duration_excludes_another_kind() -> None:
    """duration + decimal combination raises."""
    with pytest.raises(ValidationError, match="must set exactly one of"):
        DerivedSpec.model_validate(
            {
                "duration": {"from": "prop__terms", "unit": "days"},
                "decimal": {"from": "prop__amount", "as": [4, 3]},
            }
        )


# ---------------------------------------------------------------------------
# bool_parse: the `render` form and derived: bool_parse
# ---------------------------------------------------------------------------


def _bool_parse_from_yaml(texts: str) -> tuple[BoolTexts, ...]:
    """The two texts as a source table, an events source, a kind stream and a
    `derived` column load them from YAML."""
    entry = f"{{bool_parse: {texts}}}"
    table = _from_yaml(f"{{name: t, kind: k, render: {{prop__f: {entry}}}}}")
    events = _from_yaml(f"{{kind: k, render: {{f: {entry}}}}}")
    stream = _from_yaml(
        f"{{name: s, kind: k, properties: [f], render: {{f: {entry}}}}}"
    )
    derived = _from_yaml(f"{{bool_parse: {{from: prop__f, texts: {texts}}}}}")
    elections = [
        *(SourceTableDecl.model_validate(table).render or {}).values(),
        *(SourceEventSourceDecl.model_validate(events).render or {}).values(),
        *(KindStream.model_validate(stream).render or {}).values(),
    ]
    spec = DerivedSpec.model_validate(derived).bool_parse
    assert spec is not None
    assert spec.from_ == "prop__f"
    assert all(isinstance(election, BoolParseElection) for election in elections)
    return (
        *(e.bool_parse for e in elections if isinstance(e, BoolParseElection)),
        spec.texts,
    )


def _from_yaml(text: str) -> object:
    """A YAML text as the config loaders read it."""
    return load_yaml_mapping(text, "test config", Path("test.yaml"))


@pytest.mark.parametrize(
    ("texts", "true", "false"),
    [
        pytest.param('{true: "yes", false: "no"}', "yes", "no", id="bare-keys"),
        pytest.param('{"true": "yes", "false": "no"}', "yes", "no", id="quoted-keys"),
        pytest.param("{true: Y, false: N}", "Y", "N", id="bare-texts"),
        pytest.param('{true: "true", false: "0"}', "true", "0", id="quoted-non-texts"),
        pytest.param('{true: " yes", false: ""}', " yes", "", id="space-and-empty"),
    ],
)
def test_bool_parse_loads_on_every_surface(texts: str, true: str, false: str) -> None:
    """YAML's bare `true` and `false` keys and quoted ones name the same two
    fields, and each text is kept as written, an empty one too."""
    for loaded in _bool_parse_from_yaml(texts):
        assert (loaded.true, loaded.false) == (true, false)


@pytest.mark.parametrize(
    ("texts", "message"),
    [
        pytest.param("{true: yes, false: no}", "quote it", id="bare-yes-no"),
        pytest.param('{true: "yes", false: no}', "quote it", id="bare-no"),
        pytest.param("{true: 1, false: 0}", "quote it", id="numbers"),
        pytest.param('{true: "yes", false: }', "quote it", id="no-text"),
        pytest.param('{true: "yes"}', "Field required", id="no-false"),
        pytest.param('{false: "no"}', "Field required", id="no-true"),
        pytest.param("{}", "Field required", id="empty"),
        pytest.param('{true: "yes", false: "no", null: "?"}', "null|None", id="extra"),
        pytest.param(
            '{true: a, false: b, maybe: "c"}', "not permitted", id="extra-text"
        ),
        pytest.param('{true: "x", false: "x"}', "the same text 'x'", id="equal"),
        pytest.param('{true: a, "true": b, false: c}', "twice", id="true-twice"),
        pytest.param('["yes", "no"]', "valid dictionary", id="list"),
    ],
)
def test_bool_parse_refuses_malformed_texts(texts: str, message: str) -> None:
    """A text YAML does not read as one, a missing side, a third key and equal
    texts are refused at load, in a `render` map and in `derived`."""
    entry = _from_yaml(f"{{bool_parse: {texts}}}")
    with pytest.raises(ValidationError, match=message):
        SourceTableDecl.model_validate(
            {"name": "t", "kind": "k", "render": {"prop__f": entry}}
        )
    derived = _from_yaml(f"{{bool_parse: {{from: prop__f, texts: {texts}}}}}")
    with pytest.raises(ValidationError, match=message):
        DerivedSpec.model_validate(derived)


def test_absent_bool_parse_is_left_out_of_the_dump() -> None:
    """As an absent `duration`; a present one dumps its two texts by name."""
    spec = {"from": "prop__f", "texts": {True: "yes", False: "no"}}
    other = {"decimal": {"from": "prop__amount", "as": [4, 3]}}
    absent = DerivedSpec.model_validate(other)
    present = DerivedSpec.model_validate({"bool_parse": spec})

    assert "bool_parse" not in absent.model_dump(mode="json")
    dumped = present.model_dump(mode="json", by_alias=True)["bool_parse"]
    assert dumped == {"from": "prop__f", "texts": {"true": "yes", "false": "no"}}
    with pytest.raises(ValidationError, match="must set exactly one of"):
        DerivedSpec.model_validate({"bool_parse": spec, **other})


# ---------------------------------------------------------------------------
# ElapsedSpec required fields
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "missing_field",
    ["correlate_on", "other_where", "start_source", "end_source"],
)
def test_elapsed_spec_missing_required_field_raises(missing_field: str) -> None:
    """Each unconditionally-required ElapsedSpec field raises when omitted.

    `unit` is not in this list — it is conditionally required by
    `exactly_one_rendering`, covered separately below."""
    payload = {k: v for k, v in _ELAPSED_PAYLOAD.items() if k != missing_field}
    with pytest.raises(ValidationError, match=missing_field):
        ElapsedSpec.model_validate(payload)


# ---------------------------------------------------------------------------
# exactly_one_rendering (ElapsedSpec)
# ---------------------------------------------------------------------------


def test_elapsed_spec_unit_alone_parses() -> None:
    """`unit` alone (no `as`) parses — the numeric rendering election."""
    spec = ElapsedSpec.model_validate({**_ELAPSED_BASE_PAYLOAD, "unit": "minutes"})
    assert spec.unit == "minutes"
    assert spec.as_ is None


def test_elapsed_spec_as_interval_alone_parses() -> None:
    """`as: interval` alone (no `unit`) parses — the typed rendering election."""
    spec = ElapsedSpec.model_validate({**_ELAPSED_BASE_PAYLOAD, "as": "interval"})
    assert spec.as_ == "interval"
    assert spec.unit is None


def test_elapsed_spec_both_unit_and_as_raises() -> None:
    """Setting both `unit` and `as` contradicts (exactly_one_rendering)."""
    with pytest.raises(ValidationError, match="exactly one"):
        ElapsedSpec.model_validate(
            {**_ELAPSED_BASE_PAYLOAD, "unit": "minutes", "as": "interval"}
        )


def test_elapsed_spec_neither_unit_nor_as_raises() -> None:
    """Omitting both `unit` and `as` is an error — no default rendering is
    invented."""
    with pytest.raises(ValidationError, match="exactly one"):
        ElapsedSpec.model_validate(_ELAPSED_BASE_PAYLOAD)


def test_elapsed_spec_unknown_unit_raises() -> None:
    """A unit outside the Literal['minutes', 'seconds', 'hours'] raises."""
    with pytest.raises(ValidationError, match="unit"):
        ElapsedSpec.model_validate({**_ELAPSED_PAYLOAD, "unit": "days"})


def test_elapsed_spec_unknown_field_raises() -> None:
    """An unknown extra field on ElapsedSpec raises (extra='forbid')."""
    with pytest.raises(ValidationError):
        ElapsedSpec.model_validate({**_ELAPSED_PAYLOAD, "bogus": "x"})


def test_elapsed_other_where_empty_mapping_rejected() -> None:
    """`other_where: {}` is rejected at parse time.

    The grammar's sole *required* predicate mapping: an empty mapping renders
    no condition at all, a degenerate correlation the elapsed subquery cannot
    express (Breaking Changes).
    """
    with pytest.raises(ValidationError, match="other_where must name at least one"):
        ElapsedSpec.model_validate({**_ELAPSED_PAYLOAD, "other_where": {}})


def test_elapsed_other_where_one_entry_accepted() -> None:
    """`other_where` with exactly one predicate entry is accepted."""
    spec = ElapsedSpec.model_validate(
        {**_ELAPSED_PAYLOAD, "other_where": {"state": "ed_arrival"}}
    )
    assert spec.other_where == {"state": "ed_arrival"}


# ---------------------------------------------------------------------------
# TimestampSpec — `as` absence detection
# ---------------------------------------------------------------------------


def test_timestamp_spec_as_absent_is_none() -> None:
    """`as` absent parses as_ = None (mode-definitional default rendering)."""
    spec = TimestampSpec.model_validate({"source": "sim_time"})
    assert spec.as_ is None


@pytest.mark.parametrize("render", ["timestamp", "date", "time", "timestamptz"])
def test_timestamp_spec_as_value_parses(render: str) -> None:
    """Each of the four TemporalRender values parses as an explicit election."""
    spec = TimestampSpec.model_validate({"source": "sim_time", "as": render})
    assert spec.as_ == render


def test_timestamp_spec_unknown_as_value_raises() -> None:
    """An `as` value outside the TemporalRender literal is refused."""
    with pytest.raises(ValidationError):
        TimestampSpec.model_validate({"source": "sim_time", "as": "epoch"})


# ---------------------------------------------------------------------------
# ScdWindowSpec — object form requires both bound and as
# ---------------------------------------------------------------------------


def test_scd_window_spec_object_form_requires_bound_and_as() -> None:
    """The object form with both `bound` and `as` set parses."""
    spec = ScdWindowSpec.model_validate({"bound": "valid_from", "as": "date"})
    assert spec.bound == "valid_from"
    assert spec.as_ == "date"


def test_scd_window_spec_missing_as_raises() -> None:
    """A bound-only object (missing `as`) is refused."""
    with pytest.raises(ValidationError, match="as"):
        ScdWindowSpec.model_validate({"bound": "valid_from"})


def test_scd_window_spec_missing_bound_raises() -> None:
    """An `as`-only object (missing `bound`) is refused."""
    with pytest.raises(ValidationError, match="bound"):
        ScdWindowSpec.model_validate({"as": "date"})


def test_derived_scd_window_bare_literal_parses() -> None:
    """The bare-literal shorthand `scd_window: valid_from` still parses,
    with no election (the no-election form)."""
    spec = DerivedSpec.model_validate({"scd_window": "valid_from"})
    assert spec.scd_window == "valid_from"


def test_derived_scd_window_object_form_parses() -> None:
    """The object form carries a typed ScdWindowSpec with its election."""
    spec = DerivedSpec.model_validate(
        {"scd_window": {"bound": "valid_to", "as": "timestamptz"}}
    )
    assert isinstance(spec.scd_window, ScdWindowSpec)
    assert spec.scd_window.bound == "valid_to"
    assert spec.scd_window.as_ == "timestamptz"


# ---------------------------------------------------------------------------
# DateParseSpec — format_denotes_a_temporal
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fmt", ["%Y-%m-%d", "%d %B %Y", "%Y%%-%m-%d"])
def test_date_parse_spec_valid_formats_parse(fmt: str) -> None:
    """A format carrying year, month, and day directives parses.

    Includes a `%%` literal directive, which the closed directive set
    (spec Contracts) explicitly allows."""
    spec = DateParseSpec.model_validate({"from": "prop__dob", "format": fmt})
    assert spec.format == fmt


@pytest.mark.parametrize(
    "fmt",
    [
        "%Y-%m-%d %H:%M:%S",
        "%H:%M",
        "%I:%M %p",
        "%H:%M:%S.%f",
        "%H:%M:%S.%g",
    ],
)
def test_date_parse_spec_family_formats_parse(fmt: str) -> None:
    """The instant-string family widening: a date+time format, a 24-hour
    time-only format, a 12-hour time-only format with its AM/PM marker, and
    sub-second fraction formats (`%f` microseconds, `%g` milliseconds) all
    parse."""
    spec = DateParseSpec.model_validate({"from": "prop__dob", "format": fmt})
    assert spec.format == fmt


def test_date_parse_spec_missing_year_directive_raises() -> None:
    """A format with no year directive is refused."""
    with pytest.raises(ValidationError, match="year"):
        DateParseSpec.model_validate({"from": "prop__dob", "format": "%m-%d"})


def test_date_parse_spec_missing_month_directive_raises() -> None:
    """A format with no month directive is refused."""
    with pytest.raises(ValidationError, match="month"):
        DateParseSpec.model_validate({"from": "prop__dob", "format": "%Y-%d"})


def test_date_parse_spec_missing_day_directive_raises() -> None:
    """A format with no day directive is refused."""
    with pytest.raises(ValidationError, match="day"):
        DateParseSpec.model_validate({"from": "prop__dob", "format": "%Y-%m"})


def test_date_parse_spec_malformed_percent_directive_raises() -> None:
    """A trailing `%` with no following character is refused as malformed."""
    with pytest.raises(ValidationError, match="malformed"):
        DateParseSpec.model_validate({"from": "prop__dob", "format": "%Y-%m-%d %"})


@pytest.mark.parametrize("directive", ["%x", "%A", "%z", "%Z"])
def test_date_parse_spec_locale_zone_directive_still_refused(directive: str) -> None:
    """A locale (`%x`, `%A`) or zone (`%z`, `%Z`) directive stays outside the
    closed set and is refused — the family widening adds time-of-day
    directives only (zone directives and non-VARCHAR sources are doc-pinned
    non-goals)."""
    with pytest.raises(ValidationError, match="unsupported"):
        DateParseSpec.model_validate(
            {"from": "prop__dob", "format": f"%Y-%m-%d {directive}"}
        )


@pytest.mark.parametrize(
    "fmt,match",
    [
        ("%I:%M", "%I and %p"),
        ("%Y-%m-%d %p", "%I and %p"),
        ("%Y-%m-%d %M", "hour"),
        ("%H:%S", r"%S requires %M"),
        ("%H:%M.%f", r"require %S"),
    ],
)
def test_date_parse_spec_pairing_refusals(fmt: str, match: str) -> None:
    """Each pairing rule is refused, naming the rule: an orphaned `%I` or
    `%p`, `%M` with no hour directive, `%S` with no `%M`, `%f`/`%g` with no
    `%S`. `%H`/`%M`/`%S` are now in the closed directive set — these
    formerly "unsupported directive" cases are refused by pairing instead."""
    with pytest.raises(ValidationError, match=match):
        DateParseSpec.model_validate({"from": "prop__dob", "format": fmt})


@pytest.mark.parametrize(
    "fmt,match",
    [
        ("%Y-%m-%d %Y", "year"),
        ("%Y %y %m %d", "year"),
        ("%H %I %p", "hour"),
        ("%H:%M:%S.%f%g", "sub-second fraction"),
    ],
)
def test_date_parse_spec_uniqueness_refusals(fmt: str, match: str) -> None:
    """Each uniqueness rule is refused: a repeated directive, or two
    alternative forms of one temporal field (year, hour, or sub-second
    fraction)."""
    with pytest.raises(ValidationError, match=match):
        DateParseSpec.model_validate({"from": "prop__dob", "format": fmt})


@pytest.mark.parametrize(
    "fmt,match",
    [
        ("%m-%d %H:%M", "year"),
        ("%M:%S", "hour"),
    ],
)
def test_date_parse_spec_completeness_refusals(fmt: str, match: str) -> None:
    """A partial calendar date combined with a complete time is still
    refused (`%Y-%m` alone stays covered by the missing-directive tests
    above); a minute/second pair with no hour directive is caught by the
    `%M` pairing rule."""
    with pytest.raises(ValidationError, match=match):
        DateParseSpec.model_validate({"from": "prop__dob", "format": fmt})


def test_date_parse_spec_no_temporal_directive_raises() -> None:
    """A format carrying directives but no date or time field (a bare `%%`
    literal) is refused — neither date-complete nor time-complete."""
    with pytest.raises(ValidationError, match="must denote a complete date"):
        DateParseSpec.model_validate({"from": "prop__dob", "format": "%%"})


def test_date_parse_spec_empty_from_raises() -> None:
    """An empty `from` is refused."""
    with pytest.raises(ValidationError, match="from"):
        DateParseSpec.model_validate({"from": "", "format": "%Y-%m-%d"})


def test_date_parse_spec_empty_format_raises() -> None:
    """An empty `format` is refused."""
    with pytest.raises(ValidationError, match="non-empty"):
        DateParseSpec.model_validate({"from": "prop__dob", "format": ""})


# ---------------------------------------------------------------------------
# date_parse — property-first render-map attach point (SourceTableDecl)
# ---------------------------------------------------------------------------


def test_source_table_decl_date_parse_map_timestamp_format_accepted() -> None:
    """A `render` map entry electing `date_parse` with a TIMESTAMP-denoting
    format is accepted."""
    decl = SourceTableDecl.model_validate(
        {
            "name": "visits",
            "kind": "actor",
            "render": {"prop__dob": {"date_parse": "%Y-%m-%d %H:%M:%S"}},
        }
    )
    assert decl.render == {
        "prop__dob": DateParseElection(date_parse="%Y-%m-%d %H:%M:%S")
    }


def test_source_table_decl_date_parse_map_family_violation_refused() -> None:
    """A `render` map entry electing `date_parse` that violates a family rule
    is refused, naming the entry-keyed field name and the violated rule."""
    with pytest.raises(ValidationError) as excinfo:
        SourceTableDecl.model_validate(
            {
                "name": "visits",
                "kind": "actor",
                "render": {"prop__dob": {"date_parse": "%H:%S"}},
            }
        )
    message = str(excinfo.value)
    assert "render.prop__dob" in message
    assert "%S requires %M" in message


# ---------------------------------------------------------------------------
# PredicateValue — scalar-or-list well-formedness across the five surfaces
#
# records / membership / history `where` (SourceDecl), `where` (FkClause), and
# `other_where` (ElapsedSpec) all carry PredicateValue and therefore the one
# shared rule (§ Config Models). Each parametrized case supplies a builder
# that embeds a predicate value into a grain-appropriate payload for its
# model, an accessor reading the parsed value back out, and the dotted field
# path the malformed-value error must name.
# ---------------------------------------------------------------------------


def _source_records_where_payload(value: object) -> dict[str, object]:
    return {"grain": "records", "kind": "actor", "where": {"prop__x": value}}


def _source_where_payload(value: object) -> dict[str, object]:
    return {
        "grain": "membership",
        "kind": "actor",
        "property": "roles",
        "where": {"elem__x": value},
    }


def _source_history_where_payload(value: object) -> dict[str, object]:
    return {
        "grain": "history_point",
        "kind": "actor",
        "property": "status",
        "where": {"value": value},
    }


def _fk_where_payload(value: object) -> dict[str, object]:
    return {"to": "dim_x", "via": "membership", "where": {"elem__x": value}}


def _elapsed_other_where_payload(value: object) -> dict[str, object]:
    return {**_ELAPSED_PAYLOAD, "other_where": {"state": value}}


_PREDICATE_SURFACES = [
    pytest.param(
        SourceDecl,
        _source_records_where_payload,
        lambda m: m.where["prop__x"],
        "where.prop__x",
        id="source_records_where",
    ),
    pytest.param(
        SourceDecl,
        _source_where_payload,
        lambda m: m.where["elem__x"],
        "where.elem__x",
        id="source_where",
    ),
    pytest.param(
        SourceDecl,
        _source_history_where_payload,
        lambda m: m.where["value"],
        "where.value",
        id="source_history_where",
    ),
    pytest.param(
        FkClause,
        _fk_where_payload,
        lambda m: m.where["elem__x"],
        "where.elem__x",
        id="fk_where",
    ),
    pytest.param(
        ElapsedSpec,
        _elapsed_other_where_payload,
        lambda m: m.other_where["state"],
        "other_where.state",
        id="elapsed_other_where",
    ),
]


@pytest.mark.parametrize(
    "model_cls,payload_fn,accessor,field_path", _PREDICATE_SURFACES
)
def test_predicate_value_scalar_accepted_on_all_five_surfaces(
    model_cls: type[StrictBaseModel],
    payload_fn: "Callable[[object], dict[str, object]]",
    accessor: "Callable[[object], object]",
    field_path: str,
) -> None:
    """A scalar predicate value is accepted on every PredicateValue surface."""
    model = model_cls.model_validate(payload_fn("a"))
    assert accessor(model) == "a"


@pytest.mark.parametrize(
    "model_cls,payload_fn,accessor,field_path", _PREDICATE_SURFACES
)
def test_predicate_value_list_accepted_on_all_five_surfaces(
    model_cls: type[StrictBaseModel],
    payload_fn: "Callable[[object], dict[str, object]]",
    accessor: "Callable[[object], object]",
    field_path: str,
) -> None:
    """A non-empty, duplicate-free list predicate value is accepted on every
    PredicateValue surface, preserving config element order."""
    model = model_cls.model_validate(payload_fn(["a", "b", "c"]))
    assert accessor(model) == ["a", "b", "c"]


@pytest.mark.parametrize(
    "model_cls,payload_fn,accessor,field_path", _PREDICATE_SURFACES
)
def test_predicate_value_empty_list_rejected_names_field_path(
    model_cls: type[StrictBaseModel],
    payload_fn: "Callable[[object], dict[str, object]]",
    accessor: "Callable[[object], object]",
    field_path: str,
) -> None:
    """An empty list is rejected at parse time, naming the offending field's
    path (an empty predicate selects nothing; omit the entry or the table)."""
    with pytest.raises(ValidationError, match=field_path):
        model_cls.model_validate(payload_fn([]))


@pytest.mark.parametrize(
    "model_cls,payload_fn,accessor,field_path", _PREDICATE_SURFACES
)
def test_predicate_value_duplicate_element_rejected_names_element(
    model_cls: type[StrictBaseModel],
    payload_fn: "Callable[[object], dict[str, object]]",
    accessor: "Callable[[object], object]",
    field_path: str,
) -> None:
    """A list carrying a repeated element is rejected at parse time, naming
    both the field's path and the repeated element rather than silently
    deduplicating."""
    with pytest.raises(ValidationError, match=rf"{field_path}[\s\S]*'a'"):
        model_cls.model_validate(payload_fn(["a", "b", "a"]))


def test_predicate_value_per_entry_rule_reports_offending_entry_empty() -> None:
    """An empty-list entry among sibling valid entries in a records `where`
    mapping reports only that entry's field path; the well-formed sibling is
    unaffected — the rule rides the type and applies per dict entry."""
    with pytest.raises(ValidationError, match=r"where\.prop__bad") as exc_info:
        SourceDecl.model_validate(
            {
                "grain": "records",
                "kind": "actor",
                "where": {"prop__good": "x", "prop__bad": []},
            }
        )
    assert "prop__good" not in str(exc_info.value)


def test_predicate_value_per_entry_rule_reports_offending_entry_duplicate() -> None:
    """A duplicate-bearing entry among sibling valid entries in a `where`
    mapping reports only that entry's field path."""
    with pytest.raises(ValidationError, match=r"where\.elem__bad") as exc_info:
        SourceDecl.model_validate(
            {
                "grain": "membership",
                "kind": "actor",
                "property": "roles",
                "where": {"elem__good": ["x", "y"], "elem__bad": ["p", "p"]},
            }
        )
    assert "elem__good" not in str(exc_info.value)


# ---------------------------------------------------------------------------
# scd_only_on_dims
# ---------------------------------------------------------------------------


def test_scd_on_fact_raises() -> None:
    """scd on role=fact raises."""
    with pytest.raises(ValidationError, match="scd"):
        TableDecl.model_validate(
            _make_table(role="fact", scd="type1", source=MINIMAL_RECORDS_SOURCE)
        )


def test_dim_without_scd_is_allowed() -> None:
    """A dim without scd is grammar-valid (engine rule covers type2 needs)."""
    t = TableDecl.model_validate(_make_table(scd=None))
    assert t.scd is None
    assert t.role == "dim"


# ---------------------------------------------------------------------------
# membership_grain_fk_where_refused
# ---------------------------------------------------------------------------


def test_membership_grain_fk_where_raises() -> None:
    """fk.where on a membership-grain table's plain membership fk raises,
    naming source.where as the live surface."""
    with pytest.raises(ValidationError, match=r"fk\.where.*source\.where") as exc_info:
        TableDecl.model_validate(
            _make_table(
                source=MEMBERSHIP_SOURCE,
                columns=[
                    MINIMAL_COLUMN,
                    {
                        "name": "actor_id",
                        "fk": {
                            "to": "dim_actor",
                            "via": "membership",
                            "where": {"elem__role": "consultant"},
                        },
                    },
                ],
            )
        )
    assert "actor_id" in str(exc_info.value)


def test_membership_grain_fk_without_where_is_allowed() -> None:
    """The plain membership fk itself stays legal on a membership grain."""
    t = TableDecl.model_validate(
        _make_table(
            source=MEMBERSHIP_SOURCE,
            columns=[
                MINIMAL_COLUMN,
                {"name": "actor_id", "fk": {"to": "dim_actor", "via": "membership"}},
            ],
        )
    )
    assert t.columns[1].fk is not None


def test_records_grain_fk_where_is_allowed() -> None:
    """fk.where stays legal on a records grain — the joined-edge path renders it."""
    t = TableDecl.model_validate(
        _make_table(
            columns=[
                MINIMAL_COLUMN,
                {
                    "name": "actor_id",
                    "fk": {
                        "to": "dim_actor",
                        "via": "membership",
                        "where": {"elem__role": "consultant"},
                    },
                },
            ],
        )
    )
    assert t.columns[1].fk is not None


def test_membership_grain_point_in_time_fk_where_is_allowed() -> None:
    """fk.where stays legal on a membership grain's point-in-time (as_of) fk —
    that form correlates its own membership subquery and renders it."""
    t = TableDecl.model_validate(
        _make_table(
            source=MEMBERSHIP_SOURCE,
            columns=[
                MINIMAL_COLUMN,
                {
                    "name": "owner_id",
                    "fk": {
                        "to": "dim_owner",
                        "via": "membership",
                        "as_of": "joined_sim_time",
                        "member_path": ["prop__owner"],
                        "where": {"elem__role": "consultant"},
                    },
                },
            ],
        )
    )
    assert t.columns[1].fk is not None


# ---------------------------------------------------------------------------
# source_fields_match_grain
# ---------------------------------------------------------------------------


def test_history_without_property_raises() -> None:
    """history_point without property raises."""
    with pytest.raises(ValidationError, match="property"):
        SourceDecl.model_validate({"grain": "history_point", "kind": "actor"})


def test_history_interval_without_property_raises() -> None:
    """history_interval without property raises."""
    with pytest.raises(ValidationError, match="property"):
        SourceDecl.model_validate({"grain": "history_interval", "kind": "actor"})


def test_membership_without_property_raises() -> None:
    """membership without property raises."""
    with pytest.raises(ValidationError, match="property"):
        SourceDecl.model_validate({"grain": "membership", "kind": "actor"})


def test_records_with_property_raises() -> None:
    """records with a property raises, naming the grain and the field."""
    with pytest.raises(
        ValidationError,
        match=r"source with grain='records' does not take 'property'",
    ):
        SourceDecl.model_validate(
            {"grain": "records", "kind": "actor", "property": "p"}
        )


def test_retired_filter_raises() -> None:
    """The retired `filter` raises, naming the `where` spelling."""
    with pytest.raises(ValidationError, match=r"`filter` is renamed: write `where"):
        SourceDecl.model_validate(
            {
                "grain": "history_point",
                "kind": "actor",
                "property": "p",
                "filter": {"x": "y"},
            }
        )


def test_where_on_history_grain_non_value_key_raises() -> None:
    """where on a history grain with a key other than `value` raises."""
    with pytest.raises(ValidationError, match="where"):
        SourceDecl.model_validate(
            {
                "grain": "history_point",
                "kind": "actor",
                "property": "p",
                "where": {"x": "y"},
            }
        )


def test_retired_value_raises() -> None:
    """The retired `value` raises, naming the `where: {value: …}` spelling."""
    with pytest.raises(
        ValidationError, match=r"`value` is renamed: write `where: \{value"
    ):
        SourceDecl.model_validate(
            {
                "grain": "history_interval",
                "kind": "actor",
                "property": "p",
                "value": "x",
            }
        )


# ---------------------------------------------------------------------------
# membership_fk_shape
# ---------------------------------------------------------------------------


def test_fk_reference_with_where_raises() -> None:
    """via=reference fk with where raises."""
    with pytest.raises(ValidationError, match="membership"):
        FkClause.model_validate(
            {"to": "dim_x", "via": "reference", "where": {"x": "y"}}
        )


def test_fk_reference_with_member_field_raises() -> None:
    """via=reference fk with member_field raises."""
    with pytest.raises(ValidationError, match="membership"):
        FkClause.model_validate(
            {"to": "dim_x", "via": "reference", "member_field": "m"}
        )


def test_fk_reference_with_property_raises() -> None:
    """via=reference fk with property raises."""
    with pytest.raises(ValidationError, match="membership"):
        FkClause.model_validate({"to": "dim_x", "via": "reference", "property": "p"})


def test_fk_membership_with_path_raises() -> None:
    """via=membership fk with path raises, naming the two edges that take one."""
    with pytest.raises(
        ValidationError,
        match=r"path is only for via='reference' and via='value'",
    ):
        FkClause.model_validate(
            {"to": "dim_x", "via": "membership", "path": ["a", "b"]}
        )


def test_fk_reference_with_path_parses() -> None:
    """via=reference fk legitimately carries a multi-hop `path` (the
    reference-edge hop chain documented on FkClause.path)."""
    fk = FkClause.model_validate(
        {
            "to": "dim_patient",
            "via": "reference",
            "path": ["prop__encounter", "prop__patient"],
        }
    )
    assert fk.via == "reference"
    assert fk.path == ["prop__encounter", "prop__patient"]
    assert fk.target_key is None


def test_fk_value_with_path_and_target_key_parses() -> None:
    """via=value fk carries a `path` starting at the grain's property and a
    `target_key`."""
    fk = FkClause.model_validate(
        {
            "to": "dim_customer",
            "via": "value",
            "path": [{"column": "prop__head", "kind": "order"}, "prop__customer"],
            "target_key": "record_index",
        }
    )
    assert (fk.via, fk.path, fk.target_key) == (
        "value",
        [PathHop(column="prop__head", kind="order"), "prop__customer"],
        "record_index",
    )


@pytest.mark.parametrize(
    "field,value",
    [
        pytest.param("where", {"elem__role": "lead"}, id="where"),
        pytest.param("member_field", "holder", id="member_field"),
        pytest.param("property", "holders", id="property"),
        pytest.param("as_of", "created_sim_time", id="as_of"),
        pytest.param("member_path", ["prop__order"], id="member_path"),
    ],
)
def test_fk_value_with_membership_field_raises(field: str, value: object) -> None:
    """via=value fk refuses each membership-only field, naming it."""
    with pytest.raises(ValidationError) as excinfo:
        FkClause.model_validate({"to": "dim_x", "via": "value", field: value})
    assert f"fk with via='value' may not set membership fields: ['{field}']" in str(
        excinfo.value
    )


def test_fk_membership_member_path_without_as_of_raises() -> None:
    """point-in-time fk with member_path but no as_of raises."""
    with pytest.raises(ValidationError, match="member_path.*requires 'as_of'"):
        FkClause.model_validate(
            {"to": "dim_x", "via": "membership", "member_path": ["prop__a"]}
        )


def test_fk_membership_as_of_without_member_path_raises() -> None:
    """point-in-time fk with as_of but no member_path raises (clean error, not assert)."""
    with pytest.raises(ValidationError, match="as_of.*requires 'member_path'"):
        FkClause.model_validate(
            {"to": "dim_x", "via": "membership", "as_of": "last_mutation_sim_time"}
        )


# ---------------------------------------------------------------------------
# non_empty_collections
# ---------------------------------------------------------------------------


def test_empty_tables_raises() -> None:
    """Empty tables list raises."""
    with pytest.raises(ValidationError, match="tables"):
        DimensionalConfig.model_validate({"tables": []})


def test_empty_columns_raises() -> None:
    """Empty columns list raises."""
    with pytest.raises(ValidationError, match="columns"):
        TableDecl.model_validate(_make_table(columns=[]))


def test_empty_key_raises() -> None:
    """Empty key list raises."""
    with pytest.raises(ValidationError, match="key"):
        TableDecl.model_validate(_make_table(key=[]))


def test_empty_exclude_kinds_raises() -> None:
    """Empty exclude.kinds list raises."""
    with pytest.raises(ValidationError, match="kinds"):
        ExcludeDecl.model_validate({"kinds": []})


def test_empty_exclude_tables_raises() -> None:
    """Empty exclude.tables list raises."""
    with pytest.raises(ValidationError, match="tables"):
        ExcludeDecl.model_validate({"tables": []})


def test_empty_value_map_raises() -> None:
    """Empty value_map.map raises."""
    with pytest.raises(ValidationError, match="empty"):
        ValueMapSpec.model_validate({"from": "x", "map": {}})


# ---------------------------------------------------------------------------
# table_names_unique
# ---------------------------------------------------------------------------


def test_duplicate_table_names_raise() -> None:
    """Two TableDecl entries sharing a name raise, naming the duplicate."""
    with pytest.raises(ValidationError, match=r"duplicate table names.*dim_x"):
        DimensionalConfig.model_validate(
            {
                "tables": [
                    _make_table(),
                    _make_table(source=MINIMAL_HISTORY_SOURCE),
                ]
            }
        )


def test_duplicate_table_names_across_roles_raise() -> None:
    """A dim and a fact sharing a name still raise (uniqueness is name-wide)."""
    with pytest.raises(ValidationError, match=r"duplicate table names.*customer"):
        DimensionalConfig.model_validate(
            {
                "tables": [
                    _make_table(name="customer"),
                    _make_table(name="customer", role="fact", scd=None),
                ]
            }
        )


def test_distinct_table_names_are_allowed() -> None:
    """Tables with distinct names pass the uniqueness validator."""
    dim = DimensionalConfig.model_validate(
        {"tables": [_make_table(name="dim_a"), _make_table(name="dim_b")]}
    )
    assert [t.name for t in dim.tables] == ["dim_a", "dim_b"]


# ---------------------------------------------------------------------------
# column_names_unique
# ---------------------------------------------------------------------------


def test_duplicate_column_names_raise() -> None:
    """Two ColumnDecl entries sharing a name within one table raise."""
    with pytest.raises(ValidationError, match=r"duplicate column names.*id"):
        TableDecl.model_validate(
            _make_table(
                columns=[
                    {"name": "id", "from": "record_id"},
                    {"name": "id", "from": "prop__status"},
                ]
            )
        )


def test_duplicate_column_names_error_names_the_table() -> None:
    """The duplicate-column error names the enclosing table."""
    with pytest.raises(ValidationError, match=r"table 'dim_x'"):
        TableDecl.model_validate(
            _make_table(
                columns=[
                    {"name": "status", "from": "prop__status"},
                    {"name": "status", "null": True},
                ]
            )
        )


def test_distinct_column_names_are_allowed() -> None:
    """Columns with distinct names pass the uniqueness validator."""
    t = TableDecl.model_validate(
        _make_table(
            columns=[
                {"name": "id", "from": "record_id"},
                {"name": "status", "from": "prop__status"},
            ]
        )
    )
    assert [c.name for c in t.columns] == ["id", "status"]


# ---------------------------------------------------------------------------
# Aliases
# ---------------------------------------------------------------------------


def test_from_alias_on_column_decl() -> None:
    """from: alias loads into from_ field."""
    col = ColumnDecl.model_validate({"name": "id", "from": "record_id"})
    assert col.from_ == "record_id"


def test_from_alias_on_value_map_spec() -> None:
    """value_map.from: alias loads into from_ field."""
    vm = ValueMapSpec.model_validate({"from": "value", "map": {"a": 1}})
    assert vm.from_ == "value"


# ---------------------------------------------------------------------------
# description_nonempty (ColumnDecl.description)
# ---------------------------------------------------------------------------


def test_column_description_beside_from_parses() -> None:
    """A `description` beside a `from` column mode parses."""
    col = ColumnDecl.model_validate(
        {"name": "id", "from": "record_id", "description": "The record's id."}
    )
    assert col.description == "The record's id."


def test_column_description_beside_derived_parses() -> None:
    """A `description` beside a `derived` column mode parses."""
    col = ColumnDecl.model_validate(
        {
            "name": "seq",
            "derived": {"ordinal": {"partition_by": "a", "order_by": "b"}},
            "description": "Sequence within the partition.",
        }
    )
    assert col.description == "Sequence within the partition."


def test_column_description_beside_null_parses() -> None:
    """A `description` beside a `null: true` column mode parses."""
    col = ColumnDecl.model_validate(
        {"name": "placeholder", "null": True, "description": "Filled in later."}
    )
    assert col.description == "Filled in later."


def test_column_description_empty_string_raises() -> None:
    """An empty-string `description` raises."""
    with pytest.raises(ValidationError, match="non-empty"):
        ColumnDecl.model_validate(
            {"name": "id", "from": "record_id", "description": ""}
        )


def test_column_description_whitespace_only_raises() -> None:
    """A whitespace-only `description` raises."""
    with pytest.raises(ValidationError, match="non-empty"):
        ColumnDecl.model_validate(
            {"name": "id", "from": "record_id", "description": "   "}
        )


def test_column_description_absent_defaults_to_none() -> None:
    """Absent `description` parses to None (inheritance as before)."""
    col = ColumnDecl.model_validate({"name": "id", "from": "record_id"})
    assert col.description is None


# ---------------------------------------------------------------------------
# table_shape — SourceTableDecl.descriptions
# ---------------------------------------------------------------------------


def test_source_table_descriptions_valid_map_parses() -> None:
    """A well-formed `descriptions` map parses."""
    decl = SourceTableDecl.model_validate(
        {
            "name": "visits",
            "kind": "actor",
            "descriptions": {"prop__tier": "The customer's loyalty tier."},
        }
    )
    assert decl.descriptions == {"prop__tier": "The customer's loyalty tier."}


def test_source_table_descriptions_empty_map_raises() -> None:
    """A present-but-empty `descriptions` map raises."""
    with pytest.raises(ValidationError, match="non-empty"):
        SourceTableDecl.model_validate(
            {"name": "visits", "kind": "actor", "descriptions": {}}
        )


def test_source_table_descriptions_empty_key_raises() -> None:
    """A `descriptions` entry with an empty key raises."""
    with pytest.raises(ValidationError, match="keys must be non-empty"):
        SourceTableDecl.model_validate(
            {"name": "visits", "kind": "actor", "descriptions": {"": "prose"}}
        )


def test_source_table_descriptions_whitespace_value_raises() -> None:
    """A `descriptions` entry with a whitespace-only value raises."""
    with pytest.raises(ValidationError, match="non-empty and non-whitespace"):
        SourceTableDecl.model_validate(
            {"name": "visits", "kind": "actor", "descriptions": {"prop__tier": "   "}}
        )


def test_source_table_descriptions_absent_defaults_to_none() -> None:
    """Absent `descriptions` parses to None (inheritance as before)."""
    decl = SourceTableDecl.model_validate({"name": "visits", "kind": "actor"})
    assert decl.descriptions is None


# ---------------------------------------------------------------------------
# table_shape — SourceTableDecl.description
# ---------------------------------------------------------------------------


def test_source_table_decl_description_parses() -> None:
    """A `description` on a SourceTableDecl parses and is retained verbatim."""
    decl = SourceTableDecl.model_validate(
        {"name": "visits", "kind": "actor", "description": "Patient visits."}
    )
    assert decl.description == "Patient visits."


def test_source_table_decl_description_absent_defaults_to_none() -> None:
    """Absent `description` parses to None (forwarding as before)."""
    decl = SourceTableDecl.model_validate({"name": "visits", "kind": "actor"})
    assert decl.description is None


def test_source_table_decl_description_empty_raises() -> None:
    """An empty-string `description` raises."""
    with pytest.raises(ValidationError, match="description"):
        SourceTableDecl.model_validate(
            {"name": "visits", "kind": "actor", "description": ""}
        )


def test_source_table_decl_description_whitespace_only_raises() -> None:
    """A whitespace-only `description` raises."""
    with pytest.raises(ValidationError, match="description"):
        SourceTableDecl.model_validate(
            {"name": "visits", "kind": "actor", "description": "   "}
        )


# ---------------------------------------------------------------------------
# entry_well_formed — RenameEntry.descriptions / RenameEntry.description
# ---------------------------------------------------------------------------


def test_rename_entry_descriptions_only_is_valid() -> None:
    """A `RenameEntry` with only `descriptions` set (no `name`, no `columns`)
    is now valid."""
    entry = RenameEntry.model_validate(
        {
            "table": "records__patient",
            "descriptions": {"prop__tier": "The patient's loyalty tier."},
        }
    )
    assert entry.name is None
    assert entry.columns is None
    assert entry.descriptions == {"prop__tier": "The patient's loyalty tier."}


def test_rename_entry_description_only_is_valid() -> None:
    """A `RenameEntry` with only `description` set (no name/columns/descriptions)
    is a legal entry."""
    entry = RenameEntry.model_validate(
        {"table": "records__patient", "description": "Patient records, renamed."}
    )
    assert entry.name is None
    assert entry.columns is None
    assert entry.descriptions is None
    assert entry.description == "Patient records, renamed."


def test_rename_entry_description_empty_raises() -> None:
    """An empty-string `description` raises."""
    with pytest.raises(ValidationError, match="description"):
        RenameEntry.model_validate({"table": "records__patient", "description": ""})


def test_rename_entry_description_whitespace_only_raises() -> None:
    """A whitespace-only `description` raises."""
    with pytest.raises(ValidationError, match="description"):
        RenameEntry.model_validate({"table": "records__patient", "description": "   "})


def test_rename_entry_no_fields_set_raises() -> None:
    """An entry with none of name/columns/descriptions/description still raises."""
    with pytest.raises(ValidationError, match="at least one"):
        RenameEntry.model_validate({"table": "records__patient"})


def test_rename_entry_descriptions_empty_map_raises() -> None:
    """A present-but-empty `descriptions` map raises."""
    with pytest.raises(ValidationError, match="non-empty"):
        RenameEntry.model_validate({"table": "records__patient", "descriptions": {}})


def test_rename_entry_descriptions_empty_key_raises() -> None:
    """A `descriptions` entry with an empty key raises."""
    with pytest.raises(ValidationError, match="keys must be non-empty"):
        RenameEntry.model_validate(
            {"table": "records__patient", "descriptions": {"": "prose"}}
        )


def test_rename_entry_descriptions_whitespace_value_raises() -> None:
    """A `descriptions` entry with a whitespace-only value raises."""
    with pytest.raises(ValidationError, match="non-empty and non-whitespace"):
        RenameEntry.model_validate(
            {
                "table": "records__patient",
                "descriptions": {"prop__tier": "   "},
            }
        )


# ---------------------------------------------------------------------------
# RebaseConfig
# ---------------------------------------------------------------------------


def test_rebase_config_with_base_date_only() -> None:
    """RebaseConfig with base_date only (no timezone) is valid."""
    rc = RebaseConfig.model_validate({"base_date": "2026-01-01T00:00:00"})
    assert rc.base_date is not None
    assert rc.timezone is None


def test_rebase_config_with_timezone_only() -> None:
    """RebaseConfig with timezone only (no base_date) is valid."""
    rc = RebaseConfig.model_validate({"timezone": "America/New_York"})
    assert rc.timezone == "America/New_York"
    assert rc.base_date is None


def test_rebase_config_with_both_knobs() -> None:
    """RebaseConfig with both knobs is valid."""
    rc = RebaseConfig.model_validate(
        {"base_date": "2026-01-01T00:00:00", "timezone": "UTC"}
    )
    assert rc.base_date is not None
    assert rc.timezone == "UTC"


def test_rebase_config_empty_block_rejected() -> None:
    """rebase: {} (all knobs absent) is rejected by at_least_one_knob."""
    with pytest.raises(ValidationError, match="at least one"):
        RebaseConfig.model_validate({})


def test_rebase_config_with_grain_only() -> None:
    """RebaseConfig with grain only (origin/zone from the sidecar) is valid."""
    rc = RebaseConfig.model_validate({"grain": "minute"})
    assert rc.grain == "minute"
    assert rc.base_date is None
    assert rc.timezone is None


def test_rebase_config_unknown_grain_rejected() -> None:
    """A grain outside second / minute is rejected at parse."""
    with pytest.raises(ValidationError):
        RebaseConfig.model_validate({"grain": "hour"})


def test_export_config_without_rebase_loads_cleanly() -> None:
    """ExportConfig without rebase block loads cleanly (identity default)."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_x",
                        "role": "dim",
                        "scd": "type1",
                        "source": {"grain": "records", "kind": "actor"},
                        "key": ["id"],
                        "columns": [{"name": "id", "from": "record_id"}],
                    }
                ]
            },
        }
    )
    assert config.rebase is None


def test_export_config_with_rebase_loads_cleanly() -> None:
    """ExportConfig with a valid rebase block loads cleanly."""
    config = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "rebase": {"timezone": "UTC"},
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_x",
                        "role": "dim",
                        "scd": "type1",
                        "source": {"grain": "records", "kind": "actor"},
                        "key": ["id"],
                        "columns": [{"name": "id", "from": "record_id"}],
                    }
                ]
            },
        }
    )
    assert config.rebase is not None
    assert config.rebase.timezone == "UTC"


# ---------------------------------------------------------------------------
# IncrementalConfig validation
# ---------------------------------------------------------------------------

_MINIMAL_DIMENSIONAL = {
    "tables": [
        {
            "name": "dim_x",
            "role": "dim",
            "scd": "type1",
            "source": {"grain": "records", "kind": "actor"},
            "key": ["id"],
            "columns": [{"name": "id", "from": "record_id"}],
        }
    ]
}


def test_incremental_config_period_only_valid() -> None:
    """period alone (no sim_period_ns) is valid."""
    cfg = IncrementalConfig.model_validate({"period": "day"})
    assert cfg.period == "day"
    assert cfg.sim_period_ns is None


def test_incremental_config_sim_period_ns_only_valid() -> None:
    """sim_period_ns alone (no period) is valid."""
    cfg = IncrementalConfig.model_validate({"sim_period_ns": 86_400_000_000_000})
    assert cfg.period is None
    assert cfg.sim_period_ns == 86_400_000_000_000


def test_incremental_config_both_fields_raises() -> None:
    """Both period and sim_period_ns → validation error."""
    with pytest.raises(ValidationError):
        IncrementalConfig.model_validate({"period": "day", "sim_period_ns": 1_000_000})


def test_incremental_config_neither_field_raises() -> None:
    """Neither period nor sim_period_ns → validation error."""
    with pytest.raises(ValidationError):
        IncrementalConfig.model_validate({})


def test_incremental_config_sim_period_ns_zero_raises() -> None:
    """sim_period_ns == 0 → validation error."""
    with pytest.raises(ValidationError):
        IncrementalConfig.model_validate({"sim_period_ns": 0})


def test_incremental_config_sim_period_ns_negative_raises() -> None:
    """sim_period_ns < 0 → validation error."""
    with pytest.raises(ValidationError):
        IncrementalConfig.model_validate({"sim_period_ns": -1})


def test_incremental_config_unknown_field_raises() -> None:
    """Unknown field on StrictBaseModel → validation error."""
    with pytest.raises(ValidationError):
        IncrementalConfig.model_validate({"period": "day", "unknown_field": "x"})


def test_incremental_config_week_month_valid() -> None:
    """'week' and 'month' are valid period values."""
    for period in ("week", "month"):
        cfg = IncrementalConfig.model_validate({"period": period})
        assert cfg.period == period


def test_export_config_accepts_incremental_block() -> None:
    """ExportConfig accepts an incremental block."""
    cfg = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "incremental": {"period": "day"},
            "dimensional": _MINIMAL_DIMENSIONAL,
        }
    )
    assert cfg.incremental is not None
    assert cfg.incremental.period == "day"


def test_export_config_accepts_no_incremental_block() -> None:
    """ExportConfig without incremental is valid (incremental is optional)."""
    cfg = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": _MINIMAL_DIMENSIONAL,
        }
    )
    assert cfg.incremental is None


# ---------------------------------------------------------------------------
# ExportConfig.title — required, one non-blank line (the refusals an author
# meets are tested through the CLI in test_loader.py)
# ---------------------------------------------------------------------------


def test_title_absent_is_one_error_saying_what_to_write() -> None:
    """A mapping without `title` gets the one message, with no second error
    beside it."""
    untitled = titled_config("base").model_dump(exclude={"title"}, exclude_none=True)
    with pytest.raises(ValidationError) as exc_info:
        ExportConfig.model_validate(untitled)
    assert [error["msg"] for error in exc_info.value.errors()] == [
        "Value error, title is required: the dataset's name, shown as the first"
        " line of the export's README, e.g."
        ' title: "Riverside Hospital: data warehouse"'
    ]


@pytest.mark.parametrize(
    "data", [["title"], "title", None], ids=["list", "str", "none"]
)
def test_config_that_is_not_a_mapping_gets_the_type_refusal(data: object) -> None:
    """A non-mapping is refused for its type, never for a missing title."""
    with pytest.raises(ValidationError) as exc_info:
        ExportConfig.model_validate(data)
    assert [error["type"] for error in exc_info.value.errors()] == ["model_type"]


def test_title_null_raises() -> None:
    """A `title:` key with no value is refused: present is not enough."""
    with pytest.raises(ValidationError, match=r"(?m)^title$"):
        ExportConfig.model_validate({"title": None, "mode": "base"})


def test_title_of_one_line_is_kept_verbatim() -> None:
    """Punctuation, quotes and non-ASCII text are the author's own."""
    title = '#1 “Cité”: the "north" ward\'s data '
    assert ExportConfig(title=title, mode="base").title == title


# ---------------------------------------------------------------------------
# ExportConfig — mode_section_matches
# ---------------------------------------------------------------------------


def test_export_config_mode_dimensional_missing_section_raises() -> None:
    """mode='dimensional' without dimensional section raises."""
    with pytest.raises(ValidationError, match="requires a 'dimensional' section"):
        ExportConfig.model_validate({"title": "Test export", "mode": "dimensional"})


def test_export_config_mode_source_with_dimensional_section_raises() -> None:
    """mode='source' with a dimensional section present raises (two-sided)."""
    with pytest.raises(ValidationError, match="forbids a 'dimensional' section"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "source",
                "source": {"tables": [{"name": "actors", "kind": "actor"}]},
                "dimensional": _MINIMAL_DIMENSIONAL,
            }
        )


def test_export_config_mode_dimensional_with_source_section_raises() -> None:
    """mode='dimensional' with a source section present raises (two-sided)."""
    with pytest.raises(ValidationError, match="forbids a 'source' section"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": _MINIMAL_DIMENSIONAL,
                "source": {"tables": [{"name": "actors", "kind": "actor"}]},
            }
        )


def test_export_config_cdc_block_rejected_as_unknown_field() -> None:
    """A 'cdc:' block on a dimensional config is rejected as an unknown field."""
    with pytest.raises(ValidationError):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": _MINIMAL_DIMENSIONAL,
                "cdc": {"table": "change_events"},
            }
        )


def test_export_config_unknown_mode_raises() -> None:
    """Unknown mode string raises."""
    with pytest.raises(ValidationError, match=r"(?m)^mode$"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "streaming",
                "dimensional": _MINIMAL_DIMENSIONAL,
            }
        )


def test_incremental_with_mode_dimensional_valid() -> None:
    """incremental block with mode='dimensional' is valid."""
    cfg = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "incremental": {"period": "day"},
            "dimensional": _MINIMAL_DIMENSIONAL,
        }
    )
    assert cfg.incremental is not None


# ---------------------------------------------------------------------------
# SQL-identifier validation (names spliced into SQL and output filenames)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_name",
    [
        "../../etc/cron.d/evil",
        "/etc/cron.d/evil",
        "orders\" ; ATTACH '/tmp/x.db' AS x; --",
        "1_starts_with_digit",
        "has space",
        "has-dash",
    ],
)
def test_table_name_not_sql_identifier_raises(bad_name: str) -> None:
    """A TableDecl.name outside ^[A-Za-z_][A-Za-z0-9_]*$ is a load-time error."""
    with pytest.raises(ValidationError, match="SQL identifier"):
        TableDecl.model_validate(_make_table(name=bad_name))


@pytest.mark.parametrize(
    "bad_name",
    ['na"me', "col name", "../col", "9lives"],
)
def test_column_name_not_sql_identifier_raises(bad_name: str) -> None:
    """A ColumnDecl.name outside ^[A-Za-z_][A-Za-z0-9_]*$ is a load-time error."""
    with pytest.raises(ValidationError, match="SQL identifier"):
        ColumnDecl.model_validate({"name": bad_name, "from": "record_id"})


def test_plain_identifier_table_and_column_names_pass() -> None:
    """Ordinary snake_case names (leading underscore included) still parse."""
    t = TableDecl.model_validate(
        _make_table(
            name="_dim_customer_2",
            columns=[{"name": "Id_2", "from": "record_id"}],
            key=["Id_2"],
        )
    )
    assert t.name == "_dim_customer_2"
    assert t.columns[0].name == "Id_2"


# ---------------------------------------------------------------------------
# TableDecl.description — author table-level description override
# ---------------------------------------------------------------------------


def test_table_decl_description_parses() -> None:
    """A `description` on a TableDecl parses and is retained verbatim."""
    t = TableDecl.model_validate(_make_table(description="Customer dimension."))
    assert t.description == "Customer dimension."


def test_table_decl_description_absent_defaults_to_none() -> None:
    """Absent `description` parses to None (forwarding as before)."""
    t = TableDecl.model_validate(_make_table())
    assert t.description is None


def test_table_decl_description_empty_raises() -> None:
    """An empty-string `description` raises."""
    with pytest.raises(ValidationError, match="description"):
        TableDecl.model_validate(_make_table(description=""))


def test_table_decl_description_whitespace_only_raises() -> None:
    """A whitespace-only `description` raises."""
    with pytest.raises(ValidationError, match="description"):
        TableDecl.model_validate(_make_table(description="   "))


# ---------------------------------------------------------------------------
# ExportConfig.keys — key election (parse-time only; emit-independent)
# ---------------------------------------------------------------------------


def test_keys_absent_parses_as_none() -> None:
    """No `keys` block parses cleanly; the field is None."""
    cfg = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": _MINIMAL_DIMENSIONAL,
        }
    )
    assert cfg.keys is None


def test_keys_empty_map_raises() -> None:
    """`keys: {}` (present but empty) is rejected."""
    with pytest.raises(ValidationError, match="must not be empty"):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": _MINIMAL_DIMENSIONAL,
                "keys": {},
            }
        )


@pytest.mark.parametrize("surface", ["record_id", "record_index", "presentation_id"])
def test_keys_scalar_election_parses_for_each_surface(surface: str) -> None:
    """A scalar election parses for each of the three surfaces."""
    cfg = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": _MINIMAL_DIMENSIONAL,
            "keys": {"entity": surface},
        }
    )
    assert cfg.keys == {"entity": surface}


def test_keys_non_surface_value_raises() -> None:
    """An election value outside the KeySurface literal is refused."""
    with pytest.raises(ValidationError):
        ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": _MINIMAL_DIMENSIONAL,
                "keys": {"entity": "uuid"},
            }
        )


def test_keys_mapping_value_refused_at_load(tmp_path: Path) -> None:
    """A mapping `keys` value is refused at load, the error naming the kind."""
    config_path = tmp_path / "config.yaml"
    config_path.write_text(
        yaml.safe_dump(
            {
                "title": "Test export",
                "mode": "dimensional",
                "dimensional": _MINIMAL_DIMENSIONAL,
                "keys": {
                    "staff": {"doctor": "record_index", "nurse": "presentation_id"}
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match=r"keys\.staff\s+Input should be"):
        load_export_config(config_path)


def test_keys_kind_existence_not_checked_at_parse_time() -> None:
    """`keys` accepts a kind name Pydantic can't check against any emit — kind
    existence is an export-time gate, not a parse-time error
    (emit-independence)."""
    cfg = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": _MINIMAL_DIMENSIONAL,
            "keys": {"no_such_kind": "presentation_id"},
        }
    )
    assert cfg.keys == {"no_such_kind": "presentation_id"}


# ---------------------------------------------------------------------------
# FkClause.target_key — widened surface, inheritance default
# ---------------------------------------------------------------------------


def test_fk_target_key_absent_is_none() -> None:
    """`target_key` absent parses as None (inherit), not 'record_id'."""
    fk = FkClause.model_validate({"to": "dim_x", "via": "reference"})
    assert fk.target_key is None


def test_fk_target_key_record_index_parses() -> None:
    """`target_key: record_index` parses."""
    fk = FkClause.model_validate(
        {"to": "dim_x", "via": "reference", "target_key": "record_index"}
    )
    assert fk.target_key == "record_index"


def test_fk_target_key_invalid_literal_raises() -> None:
    """An invalid `target_key` literal is refused."""
    with pytest.raises(ValidationError):
        FkClause.model_validate(
            {"to": "dim_x", "via": "reference", "target_key": "uuid"}
        )


# ---------------------------------------------------------------------------
# PathHop — the object hint entry on the three path surfaces
#
# `fk.path`, `fk.member_path` and `lookup.path` each take a list mixing bare
# reference-column names and `{column, kind}` hops. Each case supplies a
# builder embedding a hint into a payload valid for its model, an accessor
# reading the parsed hint back out, and the field name a refusal names.
# ---------------------------------------------------------------------------


def _fk_path_payload(hint: object) -> dict[str, object]:
    return {"to": "dim_customer", "via": "reference", "path": hint}


def _fk_member_path_payload(hint: object) -> dict[str, object]:
    return {
        "to": "dim_customer",
        "via": "membership",
        "as_of": "created_sim_time",
        "member_path": hint,
    }


def _lookup_path_payload(hint: object) -> dict[str, object]:
    return {"property": "segment", "to": "customer", "path": hint}


_PATH_SURFACES = [
    pytest.param(FkClause, _fk_path_payload, lambda m: m.path, "path", id="fk_path"),
    pytest.param(
        FkClause,
        _fk_member_path_payload,
        lambda m: m.member_path,
        "member_path",
        id="fk_member_path",
    ),
    pytest.param(
        LookupClause,
        _lookup_path_payload,
        lambda m: m.path,
        "path",
        id="lookup_path",
    ),
]


@pytest.mark.parametrize("model_cls,payload_fn,accessor,field", _PATH_SURFACES)
def test_path_hint_mixed_list_parses_on_every_surface(
    model_cls: type[StrictBaseModel],
    payload_fn: "Callable[[object], dict[str, object]]",
    accessor: "Callable[[object], object]",
    field: str,
) -> None:
    """A hint mixing a `{column, kind}` hop and a bare column name parses, in
    order, to a `PathHop` and the string, on every path surface."""
    model = model_cls.model_validate(
        payload_fn([{"column": "prop__subject", "kind": "order"}, "prop__customer"])
    )
    assert accessor(model) == [
        PathHop(column="prop__subject", kind="order"),
        "prop__customer",
    ]


@pytest.mark.parametrize("model_cls,payload_fn,accessor,field", _PATH_SURFACES)
@pytest.mark.parametrize(
    "entry",
    [
        pytest.param({"column": "prop__subject"}, id="missing_kind"),
        pytest.param({"kind": "order"}, id="missing_column"),
        pytest.param(
            {"column": "prop__subject", "kind": "order", "via": "reference"},
            id="extra_field",
        ),
        pytest.param({"column": "", "kind": "order"}, id="empty_column"),
        pytest.param({"column": "prop__subject", "kind": ""}, id="empty_kind"),
        pytest.param(42, id="integer"),
        pytest.param(["prop__subject"], id="list"),
    ],
)
def test_path_hint_malformed_entry_refused_at_load(
    model_cls: type[StrictBaseModel],
    payload_fn: "Callable[[object], dict[str, object]]",
    accessor: "Callable[[object], object]",
    field: str,
    entry: object,
) -> None:
    """A `PathHop` missing a field, carrying an extra one or holding an empty
    string, and an entry that is neither a string nor an object, are refused
    at load, the error naming the path field."""
    with pytest.raises(ValidationError, match=rf"(?m)^{field}\.0"):
        model_cls.model_validate(payload_fn([entry]))
