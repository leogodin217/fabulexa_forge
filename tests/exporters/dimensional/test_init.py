"""Tests for the dimensional `init` engine (`exporters/dimensional/init.py`,
`generate_init_config`): the proposal it reads from the registries.

Claims 52-65 of the sprint. Over the spanning fixture (`_spanning.py`, witness
rows in its module docstring) unless a test names the local emit: a
dimension type `region` with only a constant column, a fact type `ticket`
with two lifecycles (`triage`, then `billing`), a fact type `ticket_journey`
whose `fact_ticket_journey` collides with `ticket`'s journey fact, and a
fact-role engine kind `engine__occurrence` with no tracked column owning a `slots`
collection whose reference field `occupant` lists the dimension-role `region`
and the fact-role `ticket`; the supply emit (`write_supply_emit`), whose
dimensions the engine's own supply columns version; and the roles emit
(`write_roles_emit`). Every emit is built through
`_support.sidecar_builder.write_emit`.
"""

from __future__ import annotations

import dataclasses
import re
import textwrap
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import duckdb
import pytest
import yaml
from _support.emit_rows import (
    history_row,
    member_columns,
    membership_row,
    role_elements,
    structural_row,
)
from _support.notices import RecordingNoticeSink, discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    RoleDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    one_state_lifecycle,
    prop_column,
    reference_columns,
    write_emit,
)
from _support.spanning import constant_property

from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.dimensional.init import generate_init_config
from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.errors import RegistryValueError
from fabulexa_forge.reader.records_columns import RECORDS_TABLE_PREFIX

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from fabulexa_forge.notices import NoticeSink

_SECTION_HEADER = "    # --- "
"""The comment line opening every stub of the `tables:` list."""

_CANDIDATE_TAIL = "  # candidate: "
"""The comment that closes every candidate line."""

_NOTICE_SUBJECT = re.compile(r"kind '([^']+)': column '([^']+)'")
"""The (kind, column) a `slice-only-column-omitted` notice names."""

_LIFECYCLE_ENGINE_WRITTEN = {"lifecycle_state", "lifecycle_run", "lifecycle_entered"}
"""The contract's `engine_written` values of a type's lifecycle columns."""


@dataclass(frozen=True)
class Stub:
    """One proposed table: its parsed body (uncommented when commented out),
    whether it is active, and its raw lines."""

    table: dict[str, object]
    active: bool
    lines: tuple[str, ...]


# ---------------------------------------------------------------------------
# Emits and proposal readers
# ---------------------------------------------------------------------------


def _ticket_lifecycle(name: str) -> LifecycleDecl:
    """A two-state lifecycle of the local emit's `ticket`."""
    return LifecycleDecl(
        name=name,
        initial_state="open",
        states=(
            StateDecl("open"),
            StateDecl("closed", terminal=True, deactivates_record=False),
        ),
        roles=(),
    )


def write_local_emit(
    dest: Path,
    defect: Defect | None = None,
    rows: Mapping[str, Sequence[Mapping[str, object]]] | None = None,
) -> None:
    """The local emit (see the module docstring), holding `rows` (none when
    None)."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="ticket",
                role="fact",
                origins=listed,
                lifecycles=("triage", "billing"),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
            TypeDecl(
                name="region",
                role="dimension",
                origins=listed,
                properties=(constant_property("label", "VARCHAR"),),
            ),
            TypeDecl(name="ticket_journey", role="fact", origins=listed),
        ),
        lifecycles=(_ticket_lifecycle("triage"), _ticket_lifecycle("billing")),
        engine_kinds=(
            EngineKindDecl(
                name="engine__occurrence",
                role="fact",
                description="A slot holding occupants",
                columns=(),
                element_columns={
                    "slots": (
                        *member_columns("occupant", ("region", "ticket")),
                        {"name": "elem__note", "type": "VARCHAR"},
                    ),
                },
            ),
        ),
        rows={} if rows is None else rows,
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 10, "replication": ""},
        ),
        defect=defect,
    )


_S = 1_000_000_000
"""One second of sim time: the supply emit's instants are whole seconds, so
every type-2 window has a real length."""

_FIFO_QUEUE: dict[str, object] = {"discipline": "fifo", "on_full": "queue"}

_SUPPLY_QUEUE = EngineKindDecl(
    name="engine__queue",
    role="dimension",
    description="A capacity row's request queue",
    columns=(),
)


def _units_type(
    name: str,
    role: Literal["dimension", "fact"],
    properties: tuple[dict[str, object], ...],
    holder: str,
) -> TypeDecl:
    """A listed unit-capacity type whose holders are of kind `holder`."""
    return TypeDecl(
        name=name,
        role=role,
        origins=(OriginDecl("listed", "listed"),),
        properties=properties,
        capacity="units",
        queue=_FIFO_QUEUE,
        element_columns={
            "capacity__holders": (
                *member_columns("subject", (holder,)),
                {"name": "elem__claim", "type": "VARCHAR"},
            )
        },
    )


_VISIT1_HOLDS: dict[str, object] = {
    "member__subject__kind": "visit",
    "member__subject__id": "visit1",
    "elem__claim": None,
}
"""A hold of visit1, which runs no lifecycle whose transition could claim it."""


def _units_cells(allocated: int, queue: tuple[str, int]) -> dict[str, object]:
    """A one-unit row's capacity cells; `queue` is (record_id, record_index)."""
    return {
        "prop__capacity__units": 1,
        "prop__capacity__allocated": allocated,
        "prop__capacity__retiring": False,
        "prop__capacity__queue": queue[0],
        "ref_index__capacity__queue": queue[1],
    }


_SUPPLY_HISTORY = [
    history_row("bay", "b1", "capacity__units", 0, "1"),
    history_row("bay", "b1", "capacity__queue", 0, "q01"),
    history_row("bay", "b1", "capacity__allocated", 0, "0"),
    history_row("bay", "b1", "capacity__allocated", 10 * _S, "1"),
    history_row("bay", "b1", "capacity__allocated", 30 * _S, "0"),
    history_row("nurse", "n1", "capacity__units", 0, "1"),
    history_row("nurse", "n1", "capacity__queue", 0, "q02"),
    history_row("nurse", "n1", "capacity__allocated", 0, "0"),
    history_row("nurse", "n1", "grade", 0, "junior"),
    history_row("nurse", "n1", "grade", 20 * _S, "senior"),
    history_row("nurse", "n1", "capacity__allocated", 40 * _S, "1"),
    history_row("room", "m1", "booking__next_opening", 0, "0"),
    history_row("room", "m1", "booking__next_opening", 50 * _S, str(60 * _S)),
    history_row("site", "s1", "code", 0, "A"),
]
"""The supply emit's tracked series."""


def _series_census() -> dict[str, dict[str, dict[str, int]]]:
    """`history_series` over `_SUPPLY_HISTORY`, each series of one record."""
    series: dict[str, dict[str, dict[str, int]]] = {}
    for row in _SUPPLY_HISTORY:
        kind = series.setdefault(str(row["kind"]), {})
        counts = kind.setdefault(str(row["property"]), {"records": 1, "rows": 0})
        counts["rows"] += 1
    return series


def write_supply_emit(dest: Path) -> None:
    """Four dimension types of one record each, and a fact type `visit`:

    - `bay`: tracked only through its unit capacity; visit visit1 holds it from 10
      to 30, so `capacity__allocated` carries three versions.
    - `room`: booking capacity, tracked only through `booking__next_opening`.
    - `nurse`: unit capacity and the author-tracked `grade`, `junior` then
      `senior` at 20; visit1 holds n1 from 40.
    - `site`: `code`, history-tracked and of class `constant`.

    The sidecar carries a `row_census` and a `runtime` anchor."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            _units_type(
                "bay", "dimension", (constant_property("name", "VARCHAR"),), "visit"
            ),
            _units_type(
                "nurse",
                "dimension",
                (
                    prop_column(
                        "prop__grade",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                ),
                "visit",
            ),
            TypeDecl(
                name="room",
                role="dimension",
                origins=listed,
                capacity="booking",
                element_columns={
                    "booking__free_list": ({"name": "elem__at", "type": "BIGINT"},),
                    "booking__supply_modulations": (
                        {"name": "elem__at", "type": "BIGINT"},
                    ),
                },
            ),
            TypeDecl(
                name="site",
                role="dimension",
                origins=listed,
                properties=(
                    prop_column(
                        "prop__code",
                        "VARCHAR",
                        history_tracked=True,
                        temporal_class="constant",
                    ),
                ),
            ),
            TypeDecl(name="visit", role="fact", origins=listed),
        ),
        engine_kinds=(_SUPPLY_QUEUE,),
        rows={
            "history": _SUPPLY_HISTORY,
            "records__bay": [
                {
                    **structural_row("b1", 0, 0, 30 * _S, "listed", None),
                    **_units_cells(0, ("q01", 0)),
                    "prop__name": "North",
                }
            ],
            "records__nurse": [
                {
                    **structural_row("n1", 0, 0, 40 * _S, "listed", None),
                    **_units_cells(1, ("q02", 1)),
                    "prop__grade": "senior",
                }
            ],
            "records__room": [
                {
                    **structural_row("m1", 0, 0, 50 * _S, "listed", None),
                    "prop__booking__slot_interval": 30 * _S,
                    "prop__booking__horizon": 240 * _S,
                    "prop__booking__min_lead": None,
                    "prop__booking__discipline": "fifo",
                    "prop__booking__window": None,
                    "prop__booking__next_opening": 60 * _S,
                    "prop__booking__retiring": False,
                }
            ],
            "records__site": [
                {
                    **structural_row("s1", 0, 0, 0, "listed", None),
                    "prop__code": "A",
                }
            ],
            "records__visit": [structural_row("visit1", 0, 0, 0, "listed", None)],
            "records__engine__queue": [
                structural_row("q01", 0, 0, 0, "engine", None),
                structural_row("q02", 1, 0, 0, "engine", None),
            ],
            "membership__bay__capacity__holders": [
                membership_row(
                    "b1",
                    10 * _S,
                    30 * _S,
                    0,
                    _VISIT1_HOLDS,
                )
            ],
            "membership__nurse__capacity__holders": [
                membership_row(
                    "n1",
                    40 * _S,
                    None,
                    0,
                    _VISIT1_HOLDS,
                )
            ],
        },
        branches=(
            {
                "fork_path": "trunk",
                "parent": None,
                "slice_at": 100 * _S,
                "replication": "",
            },
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            },
            "row_census": {
                "trunk": {"table_rows": {}, "history_series": _series_census()}
            },
        },
    )


def write_roles_emit(dest: Path) -> None:
    """A rowless emit whose fact type `ticket` (lifecycle `triage`, unit
    capacity, one role `desk`) owns a role collection `roles__bound` and a
    capacity collection `capacity__holders`, each naming the dimension type
    `region`."""
    ticket = dataclasses.replace(
        _units_type("ticket", "fact", (), "region"),
        lifecycles=("triage",),
        element_columns={
            "roles__bound": (
                *member_columns("bound", ("region",)),
                {"name": "elem__role_name", "type": "VARCHAR"},
                *role_elements(),
            ),
            "roles__output": role_elements(),
            "capacity__holders": member_columns("subject", ("region",)),
        },
    )
    region = TypeDecl(
        name="region", role="dimension", origins=(OriginDecl("listed", "listed"),)
    )
    triage = dataclasses.replace(
        _ticket_lifecycle("triage"),
        roles=(RoleDecl("desk", "region", "roles__bound"),),
    )
    write_emit(
        dest,
        types=(ticket, region),
        lifecycles=(triage,),
        engine_kinds=(_SUPPLY_QUEUE,),
        rows={},
    )


def propose(emit_dir: Path, notice_sink: NoticeSink = discard_notice_sink) -> str:
    """`init`'s proposal text over the emit."""
    with open_emit(emit_dir) as emit:
        return generate_init_config(emit, notice_sink)


def active_tables(text: str) -> list[dict[str, object]]:
    """The tables the proposal's YAML yields, in order."""
    tables = yaml.safe_load(text)["dimensional"]["tables"]
    assert isinstance(tables, list)
    return tables


def is_commented(line: str) -> bool:
    """Whether a non-blank line is a comment."""
    return line.lstrip().startswith("#")


def uncomment(line: str) -> str:
    """The line with its first `# ` (after the indent) removed."""
    indent = len(line) - len(line.lstrip())
    return line[:indent] + line[indent:].removeprefix("#").removeprefix(" ")


def parse_stub(lines: list[str]) -> Stub:
    """One section's stub: from its `- name:` line on, uncommented when the
    whole stub is commented out."""
    start = next(i for i, line in enumerate(lines) if "- name:" in line)
    body = [line for line in lines[start:] if line.strip()]
    active = not all(is_commented(line) for line in body)
    yaml_lines = body if active else [uncomment(line) for line in body]
    (table,) = yaml.safe_load(textwrap.dedent("\n".join(yaml_lines)))
    return Stub(table=table, active=active, lines=tuple(lines))


def stubs(text: str) -> list[Stub]:
    """Every stub under `dimensional: tables:`, in output order."""
    lines = text.splitlines()
    tail = lines[lines.index("dimensional:") :]
    starts = [i for i, line in enumerate(tail) if line.startswith(_SECTION_HEADER)]
    bounds = zip(starts, [*starts[1:], len(tail)], strict=True)
    return [parse_stub(tail[start:end]) for start, end in bounds]


def stub_named(text: str, name: str) -> Stub:
    """The first stub proposing `name`."""
    return next(stub for stub in stubs(text) if stub.table["name"] == name)


def stub_of_kind(text: str, kind: str) -> Stub:
    """The records stub of `kind` (the first stub sourcing it)."""
    return next(stub for stub in stubs(text) if source_of(stub.table)["kind"] == kind)


def source_of(table: dict[str, object]) -> dict[str, object]:
    """A table's `source` block."""
    source = table["source"]
    assert isinstance(source, dict)
    return source


def columns_of(table: dict[str, object]) -> list[dict[str, object]]:
    """A table's column entries."""
    columns = table["columns"]
    assert isinstance(columns, list)
    return columns


def column_names(table: dict[str, object]) -> list[str]:
    """A table's column names, in order."""
    return [column["name"] for column in columns_of(table)]


def parse_candidate(line: str) -> dict[str, object]:
    """One candidate line, uncommented (however deeply) and parsed as YAML."""
    entry = line.split(_CANDIDATE_TAIL)[0].lstrip(" #")
    assert entry.startswith("- {"), line
    (candidate,) = yaml.safe_load(entry)
    assert isinstance(candidate, dict)
    return candidate


def candidates(lines: tuple[str, ...] | list[str]) -> list[dict[str, object]]:
    """Every candidate the lines carry, in order."""
    return [parse_candidate(line) for line in lines if _CANDIDATE_TAIL in line]


def notice_subjects(sink: RecordingNoticeSink) -> list[tuple[str, str]]:
    """(kind, column) of every `slice-only-column-omitted` notice, in order."""
    subjects = []
    for notice in sink.notices:
        assert notice.code == "slice-only-column-omitted"
        match = _NOTICE_SUBJECT.search(notice.message)
        assert match is not None, notice.message
        subjects.append((match[1], match[2]))
    return subjects


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def spanning_text(spanning_dir: Path) -> str:
    """`init`'s proposal over the spanning fixture."""
    return propose(spanning_dir)


@pytest.fixture(scope="module")
def local_text(tmp_path_factory: pytest.TempPathFactory) -> str:
    """`init`'s proposal over the local emit."""
    dest = tmp_path_factory.mktemp("local")
    write_local_emit(dest)
    return propose(dest)


@pytest.fixture(scope="module")
def supply_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The supply emit, built once per module."""
    dest = tmp_path_factory.mktemp("supply")
    write_supply_emit(dest)
    return dest


@pytest.fixture(scope="module")
def supply_text(supply_dir: Path) -> str:
    """`init`'s proposal over the supply emit."""
    return propose(supply_dir)


# ---------------------------------------------------------------------------
# Claim 52: order
# ---------------------------------------------------------------------------


def test_types_then_engine_kinds_each_type_followed_by_its_journey_fact(
    spanning_text: str,
) -> None:
    """Claim 52: one stub per type in name order, each type that runs a
    lifecycle followed by its one journey fact, then the commented engine-kind
    stubs in name order; `keys:` precedes `dimensional:`."""
    proposed = [
        (stub.table["name"], source_of(stub.table)["kind"], stub.active)
        for stub in stubs(spanning_text)
    ]
    assert proposed == [
        ("dim_courier", "courier", True),
        ("dim_customer", "customer", True),
        ("fact_customer_journey", "customer", True),
        ("dim_depot", "depot", True),
        ("fact_order", "order", True),
        ("fact_order_journey", "order", True),
        ("fact_parcel", "parcel", True),
        ("<name this engine__decision table>", "engine__decision", False),
        ("<name this engine__pairing table>", "engine__pairing", False),
        ("<name this engine__queue table>", "engine__queue", False),
    ]
    assert spanning_text.index("\nkeys:\n") < spanning_text.index("\ndimensional:\n")


def test_journey_fact_spans_the_types_lifecycles_in_registry_order(
    local_text: str,
) -> None:
    """Claim 25: `ticket` runs `triage` then `billing`: one journey fact,
    `fact_ticket_journey`, follows its records stub and lists both lifecycles
    in that registry order, not name order."""
    ticket = [
        stub for stub in stubs(local_text) if source_of(stub.table)["kind"] == "ticket"
    ]
    assert [stub.table["name"] for stub in ticket] == [
        "fact_ticket",
        "fact_ticket_journey",
    ]
    assert source_of(ticket[1].table) == {
        "grain": "journey",
        "kind": "ticket",
        "lifecycles": ["triage", "billing"],
    }


# ---------------------------------------------------------------------------
# Claim 53: role and scd
# ---------------------------------------------------------------------------


def test_dimension_with_a_tracked_column_is_type2(supply_text: str) -> None:
    """Claim 53 as amended: a dimension one of whose proposed columns is
    tracked (`nurse`'s author property `grade`) is a type-2 dim keyed on
    `[id, valid_from]`, with its window columns; its supply columns are not
    proposed."""
    table = stub_named(supply_text, "dim_nurse").table
    assert (table["role"], table["scd"], table["key"]) == (
        "dim",
        "type2",
        ["id", "valid_from"],
    )
    assert columns_of(table) == [
        {"name": "id", "from": "record_index"},
        {"name": "grade", "from": "prop__grade"},
        {"name": "valid_from", "derived": {"scd_window": "valid_from"}},
        {"name": "valid_to", "derived": {"scd_window": "valid_to"}},
    ]


def _supply_line(name: str, versions: str) -> str:
    """The commented candidate line of one supply timeline."""
    return (
        f"        # - {{name: {name}, from: prop__{name}}}  # candidate: the engine's"
        f" supply timeline, {versions}; keep its changes as a fact at grain"
        " history_interval"
    )


@pytest.mark.parametrize(
    ("name", "columns", "supply"),
    [
        (
            "dim_bay",
            ["id", "name"],
            [
                _supply_line("capacity__units", "1.0 versions/record"),
                _supply_line("capacity__allocated", "3.0 versions/record"),
            ],
        ),
        (
            "dim_room",
            ["id"],
            [_supply_line("booking__next_opening", "2.0 versions/record")],
        ),
    ],
)
def test_dimension_tracked_only_through_supply_is_type1_with_candidates(
    supply_text: str, name: str, columns: list[str], supply: list[str]
) -> None:
    """C7: a dimension tracked only through its capacity columns, or only
    through `booking__next_opening`, is a type-1 dim that offers each supply
    column as a commented candidate with its versions per record."""
    stub = stub_named(supply_text, name)
    assert (stub.table["scd"], stub.table["key"]) == ("type1", ["id"])
    assert column_names(stub.table) == columns
    assert [line for line in stub.lines if "supply timeline" in line] == supply


def test_supply_candidate_says_unknown_without_a_census(spanning_text: str) -> None:
    """C7: on an emit with no `row_census` a supply candidate says the ratio is
    unknown."""
    stub = stub_named(spanning_text, "dim_depot")
    assert stub.table["scd"] == "type1"
    unknown = "versions/record unknown (no row_census in this emit)"
    assert _supply_line("booking__next_opening", unknown) in stub.lines


def test_constant_history_tracked_column_alone_is_type1(supply_text: str) -> None:
    """C7: `site`'s `code` is history-tracked but of class `constant`, so it
    versions nothing: the dim is type-1 and still proposes it, with no
    per-version comment."""
    stub = stub_named(supply_text, "dim_site")
    assert (stub.table["scd"], stub.table["key"]) == ("type1", ["id"])
    assert column_names(stub.table) == ["id", "code"]
    assert "        - {name: code, from: prop__code}" in stub.lines


def test_fact_stub_still_proposes_its_supply_columns(tmp_path: Path) -> None:
    """A fact-role type's supply columns stay active columns, not candidates."""
    write_roles_emit(tmp_path)
    stub = stub_named(propose(tmp_path), "fact_ticket")
    assert {"capacity__units", "capacity__allocated"} <= set(column_names(stub.table))
    assert not any("supply timeline" in line for line in stub.lines)


def test_dimension_tracked_only_through_a_lifecycle_is_type1(
    spanning_text: str,
) -> None:
    """Claim 53 as amended: `customer`, tracked only through its lifecycle
    `loyalty`, is a type-1 dim keyed on `[id]`, with no window columns."""
    table = stub_named(spanning_text, "dim_customer").table
    assert (table["role"], table["scd"], table["key"]) == ("dim", "type1", ["id"])
    assert column_names(table) == ["id", "segment"]


def test_dimension_tracked_only_through_a_reference_is_type1_with_candidates(
    spanning_text: str,
) -> None:
    """Claim 53 as amended: the commented `engine__queue` stub, tracked only
    through its any-kind reference `head`, is type-1 and carries its
    candidates: the `courier` fk, `head`'s fk, correlation and kind, and the
    `waiters` membership fk."""
    stub = stub_of_kind(spanning_text, "engine__queue")
    assert (stub.table["scd"], stub.table["key"]) == ("type1", ["id"])
    assert candidates(stub.lines) == [
        {
            "name": "courier_id",
            "fk": {"to": "dim_courier", "via": "reference", "path": ["prop__courier"]},
        },
        {
            "name": "head_customer_id",
            "fk": {
                "to": "dim_customer",
                "via": "reference",
                "path": [{"column": "prop__head", "kind": "customer"}],
            },
        },
        {"name": "head_id", "correlation": "prop__head"},
        {"name": "head_kind", "from": "ref_kind__head"},
        {
            "name": "subject_customer_id",
            "fk": {
                "to": "dim_customer",
                "via": "membership",
                "property": "waiters",
                "member_field": "subject",
            },
        },
    ]


def test_dimension_with_only_constant_columns_is_type1(local_text: str) -> None:
    """Claim 53: `region`, with only a constant column, is a type-1 dim keyed
    on `[id]`."""
    table = stub_named(local_text, "dim_region").table
    assert (table["role"], table["scd"], table["key"]) == ("dim", "type1", ["id"])
    assert column_names(table) == ["id", "label"]


@pytest.mark.parametrize("kind", ["order", "parcel"])
def test_fact_type_proposes_a_fact_stub(spanning_text: str, kind: str) -> None:
    """Claim 53: a fact-role type is `fact_<T>`, `role: fact`, keyed on `[id]`
    from `record_id`, with no `scd`."""
    table = stub_of_kind(spanning_text, kind).table
    assert table["name"] == f"fact_{kind}"
    assert (table["role"], table["key"], "scd" in table) == ("fact", ["id"], False)
    assert columns_of(table)[0] == {"name": "id", "from": "record_id"}


# ---------------------------------------------------------------------------
# Claims 54 and 25: journey facts
# ---------------------------------------------------------------------------


def _journey_tail() -> list[dict[str, object]]:
    """The columns every journey fact carries after its record column."""
    return [
        {"name": "lifecycle", "from": "lifecycle"},
        {"name": "run", "from": "run"},
        {"name": "state", "from": "state"},
        {"name": "entered_sim_time", "from": "sim_time"},
        {"name": "entered_at", "derived": {"timestamp": {"source": "sim_time"}}},
        {"name": "left_at", "derived": {"timestamp": {"source": "lead_sim_time"}}},
    ]


def test_journey_fact_of_a_dimension_type_keys_an_fk_to_its_dim(
    spanning_text: str,
) -> None:
    """Claims 54 and 25: `fact_customer_journey` is active, a `journey` over
    `customer`'s lifecycles keyed on `[customer_id, lifecycle, run,
    entered_sim_time]`, with `customer_id` an `fk` to `dim_customer` via
    `reference`."""
    stub = stub_named(spanning_text, "fact_customer_journey")
    assert stub.active
    assert stub.table == {
        "name": "fact_customer_journey",
        "role": "fact",
        "source": {"grain": "journey", "kind": "customer", "lifecycles": ["loyalty"]},
        "key": ["customer_id", "lifecycle", "run", "entered_sim_time"],
        "columns": [
            {
                "name": "customer_id",
                "fk": {"to": "dim_customer", "via": "reference"},
            },
            *_journey_tail(),
        ],
    }


def test_journey_fact_of_a_fact_type_carries_its_record_id(
    spanning_text: str,
) -> None:
    """Claims 54 and 25: `fact_order_journey`'s `order_id` is `from:
    record_id` (`order` is fact-role), followed by the journey columns."""
    stub = stub_named(spanning_text, "fact_order_journey")
    assert stub.active
    assert source_of(stub.table) == {
        "grain": "journey",
        "kind": "order",
        "lifecycles": ["fulfilment"],
    }
    assert stub.table["key"] == ["order_id", "lifecycle", "run", "entered_sim_time"]
    assert columns_of(stub.table) == [
        {"name": "order_id", "from": "record_id"},
        *_journey_tail(),
    ]


# ---------------------------------------------------------------------------
# Claims 55-56: engine kinds stay commented, active names stay clean
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "description"),
    [
        ("engine__decision", "A decision made on a record's lifecycle run"),
        ("engine__queue", "A courier's request queue"),
    ],
)
def test_engine_kind_stub_is_wholly_commented_with_its_description(
    spanning_text: str, kind: str, description: str
) -> None:
    """Claim 55: an engine kind's stub yields no table when the YAML is
    parsed, carries no active `name`, and its description is a comment within
    the stub."""
    assert kind not in [source_of(t)["kind"] for t in active_tables(spanning_text)]
    stub = stub_of_kind(spanning_text, kind)
    assert not stub.active
    assert all(is_commented(line) for line in stub.lines if line.strip())
    assert any(is_commented(line) and description in line for line in stub.lines)


def test_no_active_table_name_carries_a_double_underscore(
    spanning_text: str,
) -> None:
    """Claim 56: no active table name contains `engine__` or `__`."""
    names = [table["name"] for table in active_tables(spanning_text)]
    assert names
    assert [name for name in names if "__" in str(name)] == []


# ---------------------------------------------------------------------------
# Claim 57: proposed columns and notices
# ---------------------------------------------------------------------------


def test_customer_dim_proposes_payload_columns_less_slice_only(
    spanning_text: str,
) -> None:
    """Claim 57 as amended: `dim_customer` proposes `segment` from its `prop__`
    column and none of its lifecycle columns `state__loyalty`, `run__loyalty`,
    `entered__loyalty`, by name or by `from`."""
    table = stub_named(spanning_text, "dim_customer").table
    proposed = {c["name"]: c.get("from") for c in columns_of(table)}
    assert proposed["segment"] == "prop__segment"
    for name in ("state__loyalty", "run__loyalty", "entered__loyalty"):
        assert name not in proposed
        assert f"prop__{name}" not in proposed.values()


def test_no_dim_stub_reads_a_lifecycle_column(
    spanning_dir: Path, spanning_text: str
) -> None:
    """Claim 57 as amended: no active `dim_` stub's column reads a column the
    sidecar marks `engine_written` `lifecycle_state`, `lifecycle_run` or
    `lifecycle_entered`."""
    dims = [t for t in active_tables(spanning_text) if t["role"] == "dim"]
    assert [t["name"] for t in dims] == ["dim_courier", "dim_customer", "dim_depot"]
    with open_emit(spanning_dir) as emit:
        sidecar = emit.sidecar
        read = [
            sidecar.column(
                f"{RECORDS_TABLE_PREFIX}{source_of(t)['kind']}", str(c["from"])
            )
            for t in dims
            for c in columns_of(t)
            if str(c.get("from", "")).startswith("prop__")
        ]
    assert read
    assert [c.name for c in read if c.engine_written in _LIFECYCLE_ENGINE_WRITTEN] == []


@pytest.mark.parametrize(
    ("text_fixture", "name", "lifecycles"),
    [
        ("spanning_text", "fact_order", ["fulfilment"]),
        ("local_text", "fact_ticket", ["triage", "billing"]),
    ],
)
def test_fact_stub_keeps_its_lifecycle_columns(
    request: pytest.FixtureRequest,
    text_fixture: str,
    name: str,
    lifecycles: list[str],
) -> None:
    """Claim 57 as amended: a fact type's stub still proposes `state__<L>` and
    `run__<L>` for each lifecycle it runs, each from its `prop__` column."""
    text: str = request.getfixturevalue(text_fixture)
    table = stub_named(text, name).table
    proposed = {c["name"]: c.get("from") for c in columns_of(table)}
    for lifecycle in lifecycles:
        for name_ in (f"state__{lifecycle}", f"run__{lifecycle}"):
            assert proposed[name_] == f"prop__{name_}"


def test_reference_columns_are_not_proposed(spanning_text: str) -> None:
    """Claim 57: `fact_order` proposes no `customer` / `courier` column and
    `dim_courier` no `capacity__queue` (reference columns), nor
    `capacity__retiring` (slice-only)."""
    order = stub_named(spanning_text, "fact_order").table
    courier = stub_named(spanning_text, "dim_courier").table
    order_sources = {c.get("from") for c in columns_of(order)}
    courier_sources = {c.get("from") for c in columns_of(courier)}
    assert {"prop__customer", "prop__courier"}.isdisjoint(order_sources)
    assert {"prop__capacity__queue", "prop__capacity__retiring"}.isdisjoint(
        courier_sources
    )
    assert {"customer", "courier"}.isdisjoint(column_names(order))
    assert {"capacity__queue", "capacity__retiring"}.isdisjoint(column_names(courier))


def test_no_active_column_projects_a_ref_or_origin_number(
    spanning_text: str,
) -> None:
    """Claim 57: no active column projects a `ref_kind__`, `ref_index__` or
    `origin_number` column."""
    sources = [
        str(column.get("from"))
        for table in active_tables(spanning_text)
        for column in columns_of(table)
    ]
    assert sources
    assert [
        s
        for s in sources
        if s.startswith(("ref_kind__", "ref_index__", "origin_number"))
    ] == []


def test_slice_only_columns_each_notice_once_in_sidecar_order(
    spanning_dir: Path,
) -> None:
    """Claim 57: every omitted slice-only column gives one notice naming its
    kind and column, in kind order and then the records table's column order
    (`depot`'s booking block is contract order, not name order)."""
    sink = RecordingNoticeSink()
    propose(spanning_dir, sink)
    assert notice_subjects(sink) == [
        ("courier", "prop__capacity__retiring"),
        ("customer", "prop__entered__loyalty"),
        ("depot", "prop__booking__slot_interval"),
        ("depot", "prop__booking__horizon"),
        ("depot", "prop__booking__min_lead"),
        ("depot", "prop__booking__discipline"),
        ("depot", "prop__booking__window"),
        ("depot", "prop__booking__retiring"),
        ("order", "prop__entered__fulfilment"),
    ]


# ---------------------------------------------------------------------------
# Claim 58: origin
# ---------------------------------------------------------------------------


_ORIGIN_LEFT_OUT = (
    "        # origin and origin_number say which step of the simulation made the"
    " row; they are left out because they can give away planted causes"
)


@pytest.mark.parametrize(
    ("name", "origins"),
    [
        (
            "dim_customer",
            ["listed (form listed)", "arrives:signup (form arrives, name signup)"],
        ),
        (
            "dim_courier",
            ["listed (form listed)", "arrives:agency (form arrives, name agency)"],
        ),
    ],
)
def test_type_with_two_origins_offers_origin_commented(
    spanning_text: str, name: str, origins: list[str]
) -> None:
    """Claim 58: a type with two origin entries carries `origin` and
    `origin_number` as commented lines after `id`, under the sentence saying
    why they are left out; `origin`'s comment lists each origin id with its
    form and name, and no active column reads either."""
    stub = stub_named(spanning_text, name)
    at = stub.lines.index(_ORIGIN_LEFT_OUT)
    assert stub.lines[at - 1].startswith("        - {name: id, from: record_index}")
    assert stub.lines[at + 1] == (
        "        # - {name: origin, from: origin}  # origin ids: " + "; ".join(origins)
    )
    assert stub.lines[at + 2] == (
        "        # - {name: origin_number, from: origin_number}"
    )
    assert {"origin", "origin_number"}.isdisjoint(
        str(column.get("from")) for column in columns_of(stub.table)
    )


def test_type_with_one_origin_offers_no_origin_line(spanning_text: str) -> None:
    """Claim 58: `dim_depot` (one origin) has no origin line, active or
    commented."""
    assert not any(
        "origin" in line for line in stub_named(spanning_text, "dim_depot").lines
    )


# ---------------------------------------------------------------------------
# Claims 59-62: active fact edges and edge candidates
# ---------------------------------------------------------------------------


def _edge_line(spec: str, role: str, target: str) -> str:
    """An active fact-edge line exactly as `init` writes it."""
    return f"        - {spec}  # proposal: constant reference to {role}-role '{target}'"


def test_fact_stub_constant_reference_to_a_dimension_type_is_active(
    spanning_text: str,
) -> None:
    """`fact_order`'s constant fixed references to the dimension-role
    `customer` and `courier` are active `fk` lines with their comments, and
    neither is offered again as a commented candidate."""
    stub = stub_named(spanning_text, "fact_order")
    lines = list(stub.lines)
    for prop in ("customer", "courier"):
        expected = _edge_line(
            f"{{name: {prop}_id, fk: {{to: dim_{prop}, via: reference,"
            f" path: [prop__{prop}]}}}}",
            "dimension",
            prop,
        )
        assert expected in lines
    assert column_names(stub.table)[-2:] == ["customer_id", "courier_id"]
    assert candidates(stub.lines) == []


def test_fact_stub_constant_reference_to_a_fact_type_is_an_active_correlation(
    spanning_text: str,
) -> None:
    """`fact_parcel`'s `shipment` names the fact-role `order`, so it is an
    active `correlation` column, not a candidate."""
    stub = stub_named(spanning_text, "fact_parcel")
    assert (
        _edge_line("{name: shipment_id, correlation: prop__shipment}", "fact", "order")
        in stub.lines
    )
    assert {"name": "shipment_id", "correlation": "prop__shipment"} in columns_of(
        stub.table
    )
    assert candidates(stub.lines) == []


def write_edges_emit(dest: Path) -> None:
    """A rowless emit of the edges `init` must leave as candidates: a fact type
    `visit` with a tracked fixed reference `zone` to the dimension type `zone`,
    a tracked fixed reference `follows` to the fact type `visit` itself, an
    any-kind reference `about` (`zone`, `visit`) and a constant fixed reference
    `desk` to the dimension-role engine kind `engine__commitment`; and a type-1
    dimension `zone` with a constant fixed reference `region` to the dimension
    type `region`."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="visit",
                role="fact",
                origins=listed,
                properties=(
                    *reference_columns(
                        "zone", "zone", history_tracked=True, temporal_class="tracked"
                    ),
                    *reference_columns(
                        "follows",
                        "visit",
                        history_tracked=True,
                        temporal_class="tracked",
                    ),
                    *any_kind_reference_columns(
                        "about",
                        ("visit", "zone"),
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                    *reference_columns(
                        "desk",
                        "engine__commitment",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
            TypeDecl(
                name="zone",
                role="dimension",
                origins=listed,
                properties=(
                    constant_property("label", "VARCHAR"),
                    *reference_columns(
                        "region",
                        "region",
                        history_tracked=False,
                        temporal_class="constant",
                    ),
                ),
            ),
            TypeDecl(
                name="region",
                role="dimension",
                origins=listed,
                properties=(constant_property("label", "VARCHAR"),),
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__commitment",
                role="dimension",
                description="A desk",
                columns=(),
            ),
        ),
        rows={},
    )


@pytest.fixture(scope="module")
def edges_text(tmp_path_factory: pytest.TempPathFactory) -> str:
    """`init`'s proposal over the edges emit."""
    dest = tmp_path_factory.mktemp("edges")
    write_edges_emit(dest)
    return propose(dest)


def test_fact_stub_tracked_reference_stays_a_candidate(edges_text: str) -> None:
    """`visit`'s tracked reference to `zone` is a commented `fk` candidate,
    never an active column: the records grain would read its last value."""
    stub = stub_named(edges_text, "fact_visit")
    assert {
        "name": "zone_id",
        "fk": {"to": "dim_zone", "via": "reference", "path": ["prop__zone"]},
    } in candidates(stub.lines)
    assert "zone_id" not in column_names(stub.table)


def test_tracked_reference_to_a_fact_stays_a_correlation_candidate(
    edges_text: str,
) -> None:
    """`visit`'s tracked reference `follows` names the fact type `visit`, so it
    is a commented `correlation` candidate, never an active column."""
    stub = stub_named(edges_text, "fact_visit")
    assert {"name": "follows_id", "correlation": "prop__follows"} in candidates(
        stub.lines
    )
    assert "follows_id" not in column_names(stub.table)


def test_fact_stub_any_kind_and_engine_kind_edges_stay_candidates(
    edges_text: str,
) -> None:
    """`visit`'s any-kind `about` and its constant reference into the engine
    kind `engine__commitment` stay commented candidates; the stub proposes no edge
    column active."""
    stub = stub_named(edges_text, "fact_visit")
    assert candidates(stub.lines) == [
        {
            "name": "zone_id",
            "fk": {"to": "dim_zone", "via": "reference", "path": ["prop__zone"]},
        },
        {"name": "follows_id", "correlation": "prop__follows"},
        {
            "name": "about_zone_id",
            "fk": {
                "to": "dim_zone",
                "via": "reference",
                "path": [{"column": "prop__about", "kind": "zone"}],
            },
        },
        {"name": "about_id", "correlation": "prop__about"},
        {"name": "about_kind", "from": "ref_kind__about"},
        {
            "name": "desk_id",
            "fk": {
                "to": "<name of the engine__commitment table>",
                "via": "reference",
                "path": ["prop__desk"],
            },
        },
    ]
    assert column_names(stub.table) == ["id"]


def test_dimension_stub_reference_candidates_unchanged(edges_text: str) -> None:
    """The type-1 dimension `zone`'s constant fixed reference to the dimension
    `region` stays a commented `fk` candidate; only fact stubs gain active
    edges."""
    stub = stub_named(edges_text, "dim_zone")
    assert stub.table["scd"] == "type1"
    assert candidates(stub.lines) == [
        {
            "name": "region_id",
            "fk": {"to": "dim_region", "via": "reference", "path": ["prop__region"]},
        },
    ]
    assert column_names(stub.table) == ["id", "label"]


def test_any_kind_reference_offers_per_dimension_fk_then_correlation(
    spanning_text: str,
) -> None:
    """Claim 60: `engine__decision`'s any-kind `subject` offers an `fk` to
    `dim_customer` with a `PathHop`, then, `order` being fact-role,
    `subject_id` (correlation) and `subject_kind`; no `subject_order_id`."""
    stub = stub_of_kind(spanning_text, "engine__decision")
    assert candidates(stub.lines) == [
        {
            "name": "subject_customer_id",
            "fk": {
                "to": "dim_customer",
                "via": "reference",
                "path": [{"column": "prop__subject", "kind": "customer"}],
            },
        },
        {"name": "subject_id", "correlation": "prop__subject"},
        {"name": "subject_kind", "from": "ref_kind__subject"},
    ]


def test_membership_reference_field_offers_one_fk_per_dimension_kind(
    local_text: str,
) -> None:
    """Claim 61: `engine__occurrence` (not type-2) owns `slots`, whose `occupant`
    lists the dimension-role `region` and the fact-role `ticket`: exactly one
    `via: membership` candidate, into `dim_region`; `elem__note` gets none."""
    stub = stub_of_kind(local_text, "engine__occurrence")
    assert candidates(stub.lines) == [
        {
            "name": "occupant_region_id",
            "fk": {
                "to": "dim_region",
                "via": "membership",
                "property": "slots",
                "member_field": "occupant",
            },
        },
    ]


def test_candidate_into_an_engine_kind_names_its_table_by_placeholder(
    tmp_path: Path,
) -> None:
    """Claim 61: a candidate into a dimension-role engine kind (`engine__service`)
    names its target by the placeholder `<name of the engine__service table>`,
    the engine kind's stub name being the author's."""
    write_emit(
        tmp_path,
        types=(),
        engine_kinds=(
            EngineKindDecl(
                name="engine__occurrence",
                role="fact",
                description="A slot holding occupants",
                columns=(),
                element_columns={
                    "slots": member_columns("occupant", ("engine__service",))
                },
            ),
            EngineKindDecl(
                name="engine__service",
                role="dimension",
                description="A zone",
                columns=(),
            ),
        ),
        rows={},
    )
    stub = stub_of_kind(propose(tmp_path), "engine__occurrence")
    assert candidates(stub.lines) == [
        {
            "name": "occupant_engine__service_id",
            "fk": {
                "to": "<name of the engine__service table>",
                "via": "membership",
                "property": "slots",
                "member_field": "occupant",
            },
        },
    ]


def test_type2_stub_carries_no_edge_candidate(supply_text: str) -> None:
    """Claim 62: a type-2 stub's only candidates are its supply columns, though
    `nurse` has the `capacity__queue` reference, which a type-1 stub (`bay`)
    offers as an edge."""
    stub = stub_of_kind(supply_text, "nurse")
    assert stub.table["scd"] == "type2"
    assert candidates(stub.lines) == [
        {"name": "capacity__units", "from": "prop__capacity__units"},
        {"name": "capacity__allocated", "from": "prop__capacity__allocated"},
    ]
    assert "capacity__queue_id" in [
        c["name"] for c in candidates(stub_of_kind(supply_text, "bay").lines)
    ]


def test_role_collection_candidate_is_bound_by_its_role(tmp_path: Path) -> None:
    """A role collection's candidate is named for its declared role and
    carries the `where` that binds it; the same stub's capacity collection
    candidate carries none."""
    write_roles_emit(tmp_path)
    stub = stub_named(propose(tmp_path), "fact_ticket")
    (role, capacity) = (line for line in stub.lines if "via: membership" in line)
    assert parse_candidate(role) == {
        "name": "desk_id",
        "fk": {
            "to": "dim_region",
            "via": "membership",
            "property": "roles__bound",
            "member_field": "bound",
            "where": {"elem__role_name": "desk"},
        },
    }
    assert role.endswith(
        "  # candidate: role 'desk' of lifecycle 'triage', dimension-role 'region';"
        " bound by role, not by run: a record binding it again (another run)"
        " repeats its row; declared, so proposed whether or not a row holds it"
    )
    assert "add where" not in "\n".join(stub.lines)
    assert capacity.endswith(
        "  # candidate: member of 'capacity__holders' of dimension-role 'region'"
    )


_ROLE_BINDINGS = (
    # (ticket, join_index, lifecycle, role, region)
    ("t1", 0, "triage", "desk", "r1"),
    ("t1", 1, "triage", "backup", "r2"),
    ("t1", 2, "billing", "desk", "r2"),
    ("t2", 0, "triage", "desk", "r2"),
)
"""The role-edges emit's `roles__bound` rows: t1 binds three regions."""


def write_role_edges_emit(dest: Path) -> None:
    """The fact type `ticket` (t1, t2) runs `triage` (roles `desk` and
    `backup`, regions, and `auditor`, a ticket) and `billing` (role `desk`, a
    region, in `roles__bound`; `receipt`, a region, in `roles__output`, which
    no row holds), each on run 1; `_ROLE_BINDINGS` are its bindings. Two
    regions, r1 and r2."""
    listed = (OriginDecl("listed", "listed"),)
    lifecycles = ("triage", "billing")
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="ticket",
                role="fact",
                origins=listed,
                lifecycles=lifecycles,
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
            TypeDecl(name="region", role="dimension", origins=listed),
        ),
        lifecycles=(
            one_state_lifecycle(
                "triage",
                (
                    RoleDecl("desk", "region", "roles__bound"),
                    RoleDecl("backup", "region", "roles__bound"),
                    RoleDecl("auditor", "ticket", "roles__bound"),
                ),
            ),
            one_state_lifecycle(
                "billing",
                (
                    RoleDecl("desk", "region", "roles__bound"),
                    RoleDecl("receipt", "region", "roles__output"),
                ),
            ),
        ),
        rows={
            "records__region": [
                structural_row(region, index, 0, 0, "listed", None)
                for index, region in enumerate(("r1", "r2"))
            ],
            "records__ticket": [
                {
                    **structural_row(ticket, index, 0, 0, "listed", None),
                    **{
                        f"prop__{cell}__{lifecycle}": value
                        for lifecycle in lifecycles
                        for cell, value in (
                            ("state", "open"),
                            ("run", 1),
                            ("entered", 0),
                        )
                    },
                }
                for index, ticket in enumerate(("t1", "t2"))
            ],
            "membership__ticket__roles__bound": [
                membership_row(
                    ticket,
                    0,
                    None,
                    join_index,
                    {
                        "elem__lifecycle": lifecycle,
                        "elem__run": 1,
                        "elem__role_name": role,
                        "member__bound__kind": "region",
                        "member__bound__id": region,
                    },
                )
                for ticket, join_index, lifecycle, role, region in _ROLE_BINDINGS
            ],
            "history": [
                history_row("ticket", ticket, f"{series}__{lifecycle}", 0, value)
                for ticket in ("t1", "t2")
                for lifecycle in lifecycles
                for series, value in (("state", "open"), ("run", "1"))
            ],
        },
    )


@pytest.fixture(scope="module")
def role_edges_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The role-edges emit, built once per module."""
    dest = tmp_path_factory.mktemp("role_edges")
    write_role_edges_emit(dest)
    return dest


def _role_fk(collection: str, where: dict[str, str]) -> dict[str, object]:
    """A role candidate's `fk` into `dim_region`."""
    return {
        "to": "dim_region",
        "via": "membership",
        "property": collection,
        "member_field": "bound",
        "where": where,
    }


def test_one_role_candidate_per_declared_dimension_role(role_edges_dir: Path) -> None:
    """One candidate per declared role of a dimension kind, in lifecycle then
    role (the sidecar's name) order, each collection on its own; `auditor` (a fact kind) gets none;
    `desk`, declared by both lifecycles, names its lifecycle; `receipt`, which
    no row holds, is proposed."""
    stub = stub_named(propose(role_edges_dir), "fact_ticket")
    assert candidates(stub.lines) == [
        {
            "name": "backup_id",
            "fk": _role_fk("roles__bound", {"elem__role_name": "backup"}),
        },
        {
            "name": "desk_id",
            "fk": _role_fk(
                "roles__bound",
                {"elem__lifecycle": "triage", "elem__role_name": "desk"},
            ),
        },
        {
            "name": "desk_id",
            "fk": _role_fk(
                "roles__bound",
                {"elem__lifecycle": "billing", "elem__role_name": "desk"},
            ),
        },
        {
            "name": "receipt_id",
            "fk": _role_fk("roles__output", {"elem__role_name": "receipt"}),
        },
    ]


_RENAME_ONE_DESK = (
    "; 2 candidates are named desk_id: rename one before uncommenting both"
)
"""The tail of a role candidate whose `<role>_id` another candidate shares."""


def test_role_candidates_sharing_a_name_say_to_rename_one(
    role_edges_dir: Path,
) -> None:
    """`desk`, declared by both lifecycles, gives two `desk_id` candidates,
    each saying to rename one; `backup` and `receipt`, once each, do not."""
    stub = stub_named(propose(role_edges_dir), "fact_ticket")
    renames = {
        parse_candidate(line)["name"]: line.endswith(_RENAME_ONE_DESK)
        for line in stub.lines
        if "role '" in line
    }
    assert [
        line.endswith(_RENAME_ONE_DESK) for line in stub.lines if "role 'desk'" in line
    ] == [True, True]
    assert renames == {"backup_id": False, "desk_id": True, "receipt_id": False}


def test_role_name_in_both_collections_says_to_rename_one(tmp_path: Path) -> None:
    """One role name declared in `roles__bound` by one lifecycle and in
    `roles__output` by another gives two `desk_id` candidates, each saying to
    rename one."""
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        tmp_path,
        types=(
            TypeDecl(
                name="ticket",
                role="fact",
                origins=listed,
                lifecycles=("triage", "billing"),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
            TypeDecl(name="region", role="dimension", origins=listed),
        ),
        lifecycles=(
            one_state_lifecycle(
                "triage", (RoleDecl("desk", "region", "roles__bound"),)
            ),
            one_state_lifecycle(
                "billing", (RoleDecl("desk", "region", "roles__output"),)
            ),
        ),
        rows={},
    )
    stub = stub_named(propose(tmp_path), "fact_ticket")
    desk = [line for line in stub.lines if "role 'desk'" in line]
    assert [parse_candidate(line)["fk"] for line in desk] == [
        _role_fk("roles__bound", {"elem__role_name": "desk"}),
        _role_fk("roles__output", {"elem__role_name": "desk"}),
    ]
    assert all(line.endswith(_RENAME_ONE_DESK) for line in desk)


def _uncomment_role_candidates(text: str, lifecycles: Sequence[str]) -> str:
    """The proposal with the role candidates of `lifecycles` uncommented."""
    return "".join(
        uncomment(line)
        if any(f"of lifecycle '{lifecycle}'" in line for lifecycle in lifecycles)
        else line
        for line in text.splitlines(keepends=True)
    )


@pytest.mark.parametrize(
    ("lifecycle", "desk"),
    [("triage", {"t1": 0, "t2": 1}), ("billing", {"t1": 1, "t2": None})],
)
def test_uncommented_role_candidates_load_and_multiply_no_row(
    role_edges_dir: Path, tmp_path: Path, lifecycle: str, desk: dict[str, int | None]
) -> None:
    """One lifecycle's role candidates, uncommented, load and export: one
    `fact_ticket` row per ticket although t1 binds three regions, each column
    the dim key of the region bound in its role."""
    text = _uncomment_role_candidates(propose(role_edges_dir), [lifecycle])
    out = export_proposal(role_edges_dir, text, tmp_path)
    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute(
            "SELECT id, desk_id FROM fact_ticket ORDER BY id"
        ).fetchall()
    assert rows == list(desk.items())


@pytest.mark.parametrize("text_fixture", ["spanning_text", "local_text", "supply_text"])
def test_every_candidate_parses_and_carries_no_target_key(
    request: pytest.FixtureRequest, text_fixture: str
) -> None:
    """Every candidate line parses as YAML once uncommented and carries no
    `target_key`."""
    text: str = request.getfixturevalue(text_fixture)
    lines = text.splitlines()
    found = candidates(lines)
    tail_count = sum(_CANDIDATE_TAIL in line for line in lines)
    assert len(found) == tail_count
    assert tail_count > 0
    assert all("target_key" not in str(candidate) for candidate in found)


# ---------------------------------------------------------------------------
# Claim 63: collisions
# ---------------------------------------------------------------------------


def test_colliding_stub_is_commented_with_a_note(local_text: str) -> None:
    """Claim 63: `ticket_journey`'s `fact_ticket_journey` equals `ticket`'s
    earlier journey fact: the later stub is commented out with a note naming
    the collision, the journey fact stays active."""
    colliding = [
        stub
        for stub in stubs(local_text)
        if stub.table["name"] == "fact_ticket_journey"
    ]
    assert [(source_of(s.table)["kind"], s.active) for s in colliding] == [
        ("ticket", True),
        ("ticket_journey", False),
    ]
    assert any(
        is_commented(line) and "'fact_ticket_journey' collides" in line
        for line in colliding[1].lines
    )
    (active,) = (
        t for t in active_tables(local_text) if t["name"] == "fact_ticket_journey"
    )
    assert source_of(active)["grain"] == "journey"


# ---------------------------------------------------------------------------
# Claims 64-65: the proposal exports, deterministically
# ---------------------------------------------------------------------------


def _exported_tables(out: Path, fmt: Literal["csv", "duckdb"]) -> list[str]:
    """The table names the export wrote, sorted."""
    if fmt == "csv":
        return sorted(path.stem for path in out.glob("*.csv"))
    with duckdb.connect(str(out), read_only=True) as conn:
        return sorted(row[0] for row in conn.execute("SHOW TABLES").fetchall())


def test_proposal_opens_with_an_active_title(spanning_text: str) -> None:
    """The title and its comment sit under the header comments, above `mode`;
    an emit with no `scenario_name` (spanning) is named for what the mode
    writes. Declared names: `tests/test_cli_init.py`."""
    assert (
        "\n\n# The README's first line: name the dataset for the people who will"
        ' open it.\ntitle: "Data warehouse"\nmode: dimensional\n'
    ) in spanning_text
    assert next(iter(yaml.safe_load(spanning_text))) == "title"


@pytest.mark.parametrize("fmt", ["duckdb", "csv"])
def test_unedited_proposal_loads_and_exports(
    spanning_dir: Path,
    spanning_text: str,
    tmp_path: Path,
    fmt: Literal["csv", "duckdb"],
) -> None:
    """Claim 64: the proposal, loaded unedited, exports the spanning fixture
    without error, every active table present."""
    config_path = tmp_path / "dimensional.yaml"
    config_path.write_text(spanning_text, encoding="utf-8")
    config = load_export_config(config_path)
    out = tmp_path / ("out.duckdb" if fmt == "duckdb" else "csv")
    if fmt == "csv":
        out.mkdir()
    with open_emit(spanning_dir) as emit:
        export_dimensional(
            emit, config, out, fmt, None, discard_notice_sink, None, supplements=()
        )
    assert _exported_tables(out, fmt) == sorted(
        str(table["name"]) for table in active_tables(spanning_text)
    )


def export_proposal(emit_dir: Path, text: str, tmp_path: Path) -> Path:
    """The proposal `text`, written unedited, exported over `emit_dir` to a
    DuckDB file under `tmp_path`; returns the file."""
    config_path = tmp_path / "dimensional.yaml"
    config_path.write_text(text, encoding="utf-8")
    out = tmp_path / "out.duckdb"
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            load_export_config(config_path),
            out,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    return out


def _row_count(conn: duckdb.DuckDBPyConnection, table: str) -> int:
    """`table`'s row count."""
    row = conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()
    assert row is not None
    return int(row[0])


def _repeated_keys(conn: duckdb.DuckDBPyConnection, table: dict[str, object]) -> int:
    """The key values of an exported `table` occurring more than once."""
    key = table["key"]
    assert isinstance(key, list)
    columns = ", ".join(f'"{column}"' for column in key)
    row = conn.execute(
        f'SELECT count(*) FROM (SELECT {columns} FROM "{table["name"]}"'
        f" GROUP BY ALL HAVING count(*) > 1)"
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_unedited_proposal_exports_gate_clean(
    spanning_dir: Path, spanning_text: str, tmp_path: Path
) -> None:
    """Claim 25: the unedited proposal's journey facts hold the spanning
    fixture's state intervals with run >= 1 (customer k01 member then gold,
    k02 member; orders o01 three, o02 two, o03 one), and every active table
    is populated with no repeated key."""
    out = export_proposal(spanning_dir, spanning_text, tmp_path)
    tables = active_tables(spanning_text)
    with duckdb.connect(str(out), read_only=True) as conn:
        counts = {
            str(t["name"]): _row_count(conn, str(t["name"]))
            for t in tables
            if source_of(t)["grain"] == "journey"
        }
        empty = [t["name"] for t in tables if _row_count(conn, str(t["name"])) == 0]
        repeated = {str(t["name"]): _repeated_keys(conn, t) for t in tables}
    assert counts == {"fact_customer_journey": 3, "fact_order_journey": 6}
    assert empty == []
    assert repeated == dict.fromkeys(repeated, 0)


def _uncomment_supply(text: str) -> str:
    """The proposal with every supply candidate uncommented."""
    return "".join(
        uncomment(line) if "supply timeline" in line else line
        for line in text.splitlines(keepends=True)
    )


def test_supply_proposal_exports_unedited(
    supply_dir: Path, supply_text: str, tmp_path: Path
) -> None:
    """C8: the supply emit's unedited proposal exports; only `nurse`, whose
    `grade` changes once, holds more than one row."""
    out = export_proposal(supply_dir, supply_text, tmp_path)
    with duckdb.connect(str(out), read_only=True) as conn:
        counts = {
            str(t["name"]): _row_count(conn, str(t["name"]))
            for t in active_tables(supply_text)
        }
    assert counts == {
        "dim_bay": 1,
        "dim_nurse": 2,
        "dim_room": 1,
        "dim_site": 1,
        "fact_visit": 1,
    }


def test_uncommented_supply_candidates_export_on_both_scd_types(
    supply_dir: Path, supply_text: str, tmp_path: Path
) -> None:
    """C7: the supply candidates, uncommented, export: the type-1 `bay` and
    `room` carry their last values, and the type-2 `nurse` gains a version where
    `capacity__allocated` changes."""
    out = export_proposal(supply_dir, _uncomment_supply(supply_text), tmp_path)
    with duckdb.connect(str(out), read_only=True) as conn:
        bay = conn.execute(
            "SELECT capacity__units, capacity__allocated FROM dim_bay"
        ).fetchall()
        room = conn.execute("SELECT booking__next_opening FROM dim_room").fetchall()
        nurse = conn.execute(
            "SELECT grade, capacity__allocated FROM dim_nurse ORDER BY valid_from"
        ).fetchall()
    assert bay == [(1, 0)]
    assert room == [(60 * _S,)]
    assert nurse == [("junior", 0), ("senior", 0), ("senior", 1)]


def _ticket_row(
    record_id: str, triage: tuple[str, int], billing: tuple[str, int]
) -> dict[str, object]:
    """A local-emit ticket's records row at the tape's end, created at 0;
    `triage` and `billing` are each lifecycle's (state, entered) on run 1."""
    row = structural_row(record_id, 0, 0, max(triage[1], billing[1]), "listed", None)
    for lifecycle, (state, entered) in (("triage", triage), ("billing", billing)):
        row[f"prop__state__{lifecycle}"] = state
        row[f"prop__run__{lifecycle}"] = 1
        row[f"prop__entered__{lifecycle}"] = entered
    return row


_TICKET_ROWS = {
    "records__ticket": [_ticket_row("t1", ("closed", 10), ("open", 0))],
    "history": [
        history_row("ticket", "t1", prop, sim_time, value)
        for prop, sim_time, value in (
            ("state__triage", 0, "open"),
            ("run__triage", 0, "1"),
            ("state__billing", 0, "open"),
            ("run__billing", 0, "1"),
            ("state__triage", 10, "closed"),
        )
    ],
}
"""Ticket t1: triage open at 0 and closed at 10; billing open from 0."""


def test_unedited_two_lifecycle_proposal_exports(tmp_path: Path) -> None:
    """Claim 25: the local emit's proposal, whose `fact_ticket_journey` spans
    `ticket`'s two lifecycles, exports unedited: one row per (lifecycle,
    state, run) interval of either lifecycle — t1's triage open and closed,
    its billing open."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    write_local_emit(emit_dir, rows=_TICKET_ROWS)

    out = export_proposal(emit_dir, propose(emit_dir), tmp_path)

    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute(
            'SELECT "ticket_id", "lifecycle", "run", "state", "entered_sim_time"'
            ' FROM "fact_ticket_journey"'
        ).fetchall()
    assert sorted(rows) == [
        ("t1", "billing", 1, "open", 0),
        ("t1", "triage", 1, "closed", 10),
        ("t1", "triage", 1, "open", 0),
    ]


def _records_table_of(tables: list[dict[str, object]], kind: str) -> str:
    """The active records-grain table sourcing `kind`."""
    (name,) = (
        str(t["name"])
        for t in tables
        if source_of(t) == {"grain": "records", "kind": kind}
    )
    return name


def _orphans(conn: duckdb.DuckDBPyConnection, edge: tuple[str, str, str]) -> int:
    """Non-NULL values of `table.column` that are no `id` of `target`."""
    table, column, target = edge
    row = conn.execute(
        f'SELECT count(*) FROM "{table}" WHERE "{column}" IS NOT NULL'
        f' AND "{column}" NOT IN (SELECT id FROM "{target}")'
    ).fetchone()
    assert row is not None
    return int(row[0])


def test_unedited_proposal_facts_join_their_dimensions(
    spanning_dir: Path, spanning_text: str, tmp_path: Path
) -> None:
    """The unedited proposal's every active `fk` column's non-NULL values are
    keys of its target dim, every active correlation's values are ids of the
    target fact (0 orphans each), and `fact_order` carries both fk columns."""
    out = export_proposal(spanning_dir, spanning_text, tmp_path)
    with open_emit(spanning_dir) as emit:
        sidecar = emit.sidecar
        tables = active_tables(spanning_text)
        edges: list[tuple[str, str, str]] = []
        for table in tables:
            for column in columns_of(table):
                fk = column.get("fk")
                if isinstance(fk, dict):
                    edges.append((str(table["name"]), str(column["name"]), fk["to"]))
                elif "correlation" in column:
                    target_kind = sidecar.column(
                        f"{RECORDS_TABLE_PREFIX}{source_of(table)['kind']}",
                        str(column["correlation"]),
                    ).references
                    assert target_kind is not None
                    edges.append(
                        (
                            str(table["name"]),
                            str(column["name"]),
                            _records_table_of(tables, target_kind),
                        )
                    )
    assert {("fact_order", "customer_id"), ("fact_order", "courier_id")} <= {
        (table, column) for table, column, _ in edges
    }
    assert ("fact_parcel", "shipment_id", "fact_order") in edges
    with duckdb.connect(str(out), read_only=True) as conn:
        assert {edge: _orphans(conn, edge) for edge in edges} == dict.fromkeys(edges, 0)


def test_proposal_is_deterministic(spanning_dir: Path) -> None:
    """Claim 65: two calls on one emit return equal text."""
    with open_emit(spanning_dir) as emit:
        first = generate_init_config(emit, discard_notice_sink)
        second = generate_init_config(emit, discard_notice_sink)
    assert first == second


# ---------------------------------------------------------------------------
# Registry value errors
# ---------------------------------------------------------------------------


def _out_of_enum_ticket_role(raw: dict[str, object]) -> dict[str, object]:
    """Set the `ticket` type's declared role outside the contract's enum."""
    types = raw["types"]
    assert isinstance(types, dict)
    types["ticket"]["role"] = "warehouse"
    return raw


def test_init_out_of_enum_role_raises_registry_value_error(tmp_path: Path) -> None:
    """An out-of-enum declared role propagates `RegistryValueError` from
    `Sidecar.role_of`, naming the kind and the value."""
    write_local_emit(
        tmp_path,
        Defect(
            name="out_of_enum_role",
            sidecar=_out_of_enum_ticket_role,
            schema_valid=False,
        ),
    )
    with pytest.raises(RegistryValueError) as excinfo:
        propose(tmp_path)
    message = str(excinfo.value)
    assert "'ticket'" in message
    assert "warehouse" in message


# ---------------------------------------------------------------------------
# File ending
# ---------------------------------------------------------------------------


def test_init_proposal_ending_in_an_engine_kind_stub_ends_with_one_newline(
    tmp_path: Path,
) -> None:
    """A proposal whose last section is a commented engine-kind stub (the
    local emit's `engine__occurrence`) ends with exactly one newline: no trailing
    blank line for an end-of-file fixer to strip."""
    write_local_emit(tmp_path)
    text = propose(tmp_path)
    last_section = text.rsplit("\n\n", 1)[1]
    assert last_section.startswith("    # --- engine kind engine__occurrence: ")
    assert text.endswith("\n")
    assert not text.endswith("\n\n")
