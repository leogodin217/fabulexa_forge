"""Membership identity and the one locator (claims 29-32).

`find_membership_table` selects a membership table by its sidecar entry
(category, record_kind, property), never by table-name matching;
`check_member_kind_declared` refuses an edge whose member kind the reference
field never declares; a reference field is a `member__<f>__kind` column
carrying `references_kinds`, paired with `member__<f>__id`.

Refusals compile a table through `resolve_table`, which receives the sidecar
alone — no query can execute. Loads export to DuckDB and read the rows back.
Two emits: the spanning dimensional fixture (`conftest.py`'s `spanning_dir`;
`_spanning.py` names its records) and this module's locator emit
(`_write_locator_emit`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.emit_rows import member_columns, membership_row, structural_row
from _support.notices import discard_notice_sink
from _support.sidecar_builder import (
    Defect,
    EngineKindDecl,
    OriginDecl,
    TypeDecl,
    write_emit,
)
from pydantic import ValidationError

from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.errors import ExportError
from fabulexa_forge.exporters.dimensional.engine import export_dimensional
from fabulexa_forge.exporters.dimensional.fk import find_membership_table
from fabulexa_forge.exporters.dimensional.validation import resolve_table
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(scope="module")
def locator_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The locator emit, built once per module."""
    dest = tmp_path_factory.mktemp("locator")
    _write_locator_emit(dest)
    return dest


def _write_locator_emit(dest: Path) -> None:
    """An emit where table-name matching and the locator disagree.

    - `job` (dimension type, `listed`): j01, j02.
    - `engine` (dimension type, unit capacity, queue q01): e01; its sole
      collection `capacity__holders` (field `subject` over `job`) holds j01.
    - `engine__queue` (dimension engine kind): q01; its sole collection
      `members` — table `membership__engine__queue__members`, which a
      `membership__engine__` prefix match would also take for `engine` —
      has two reference fields, `pilot` (holding j02) and `cargo` (holding
      j01), and a `member__spare__id` with no `member__spare__kind`.

    The vendored schema reserves the type name `engine` (`types`
    propertyNames), so the emit is written as a declared schema-invalid
    variant: the one shape of sidecar a table-name prefix match misreads.
    """
    listed = (OriginDecl("listed", "listed"),)
    write_emit(
        dest,
        types=(
            TypeDecl(name="job", role="dimension", origins=listed),
            TypeDecl(
                name="engine",
                role="dimension",
                origins=listed,
                capacity="units",
                queue={"discipline": "fifo", "on_full": "queue"},
                element_columns={
                    "capacity__holders": member_columns("subject", ("job",))
                },
            ),
        ),
        engine_kinds=(
            EngineKindDecl(
                name="engine__queue",
                role="dimension",
                description="The engine's queue",
                columns=(),
                element_columns={
                    "members": (
                        *member_columns("pilot", ("job",)),
                        *member_columns("cargo", ("job",)),
                        {"name": "member__spare__id", "type": "VARCHAR"},
                    )
                },
            ),
        ),
        rows={
            "records__job": [
                structural_row("j01", 0, 0, 0, "listed", None),
                structural_row("j02", 1, 0, 0, "listed", None),
            ],
            "records__engine": [
                {
                    **structural_row("e01", 0, 0, 0, "listed", None),
                    "prop__capacity__units": 1,
                    "prop__capacity__allocated": 1,
                    "prop__capacity__retiring": False,
                    "prop__capacity__queue": "q01",
                    "ref_index__capacity__queue": 0,
                }
            ],
            "records__engine__queue": [structural_row("q01", 0, 0, 0, "engine", None)],
            "membership__engine__capacity__holders": [
                membership_row(
                    "e01",
                    0,
                    None,
                    0,
                    {"member__subject__kind": "job", "member__subject__id": "j01"},
                ),
            ],
            "membership__engine__queue__members": [
                membership_row(
                    "q01",
                    0,
                    None,
                    0,
                    {
                        "member__pilot__kind": "job",
                        "member__pilot__id": "j02",
                        "member__cargo__kind": "job",
                        "member__cargo__id": "j01",
                        "member__spare__id": None,
                    },
                ),
            ],
        },
        defect=Defect(name="type-named-engine", schema_valid=False),
    )


def _dim(name: str, kind: str) -> dict[str, object]:
    """A type-1 records dim keyed on `id`, which projects `record_id`."""
    return {
        "name": name,
        "role": "dim",
        "scd": "type1",
        "source": {"grain": "records", "kind": kind},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}],
    }


def _records_fact(kind: str, fk: dict[str, object]) -> dict[str, object]:
    """`fact_edge` over `kind`'s records: `id`, then the FK column `ref`."""
    return {
        "name": "fact_edge",
        "role": "fact",
        "source": {"grain": "records", "kind": kind},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}, {"name": "ref", "fk": fk}],
    }


def _config(*tables: dict[str, object]) -> ExportConfig:
    """A dimensional export config of `tables`."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": list(tables)},
        }
    )


def _export_rows(
    emit_dir: Path, out_path: Path, *tables: dict[str, object]
) -> list[tuple[object, ...]]:
    """Export `tables` to DuckDB; return the last table's rows ordered by all."""
    with open_emit(emit_dir) as emit:
        export_dimensional(
            emit,
            _config(*tables),
            out_path,
            "duckdb",
            None,
            discard_notice_sink,
            None,
            supplements=(),
        )
    with duckdb.connect(str(out_path), read_only=True) as conn:
        return conn.execute(
            f'SELECT * FROM "{tables[-1]["name"]}" ORDER BY ALL'
        ).fetchall()


def _refusal(emit_dir: Path, *tables: dict[str, object]) -> str:
    """Compile the last of `tables` against the sidecar alone; return its
    refusal message."""
    dimensional = _config(*tables).dimensional
    assert dimensional is not None
    with open_emit(emit_dir) as emit:
        with pytest.raises(ExportError) as caught:
            resolve_table(
                dimensional.tables[-1],
                dimensional,
                emit.sidecar,
                discard_notice_sink,
                anchor=None,
                election=None,
            )
    return str(caught.value)


# ---------------------------------------------------------------------------
# Claim 29: the locator selects by sidecar entry, never by table name
# ---------------------------------------------------------------------------


def test_locator_takes_the_owner_kinds_entry_not_an_engine_kinds(
    locator_dir: Path,
) -> None:
    """Claim 29: a type named `engine` resolves its own sole collection; the
    `engine__queue` kind's table, whose name shares the `membership__engine__`
    prefix, is never taken for it."""
    with open_emit(locator_dir) as emit:
        engine = find_membership_table(emit.sidecar, "engine", None, "t.c")
        queue = find_membership_table(emit.sidecar, "engine__queue", None, "t.c")
    assert engine.name == "membership__engine__capacity__holders"
    assert queue.name == "membership__engine__queue__members"


def test_locator_absent_pair_is_membership_edge_resolvable(locator_dir: Path) -> None:
    """Claim 29: an owner kind owning no collection of the named property is
    refused by the locator (the missing-table case)."""
    with open_emit(locator_dir) as emit:
        with pytest.raises(
            ExportError,
            match="membership 't.c' is unresolvable: kind 'job' owns no"
            " collection 'members' in emit",
        ):
            find_membership_table(emit.sidecar, "job", "members", "t.c")


def test_membership_grain_on_engine_type_reads_its_own_table(
    locator_dir: Path, tmp_path: Path
) -> None:
    """Claim 29: a membership grain over the `engine` type's collection reads
    `membership__engine__capacity__holders`."""
    rows = _export_rows(
        locator_dir,
        tmp_path / "out.duckdb",
        {
            "name": "fact_holder",
            "role": "fact",
            "source": {
                "grain": "membership",
                "kind": "engine",
                "property": "capacity__holders",
            },
            "key": ["engine_id", "join_index"],
            "columns": [
                {"name": "engine_id", "from": "record_id"},
                {"name": "join_index", "from": "join_index"},
                {"name": "job_id", "from": "member__subject__id"},
            ],
        },
    )
    assert rows == [("e01", 0, "j01")]


def test_membership_fk_on_engine_type_without_property_takes_its_sole_collection(
    locator_dir: Path, tmp_path: Path
) -> None:
    """Claim 29: a membership FK with no `property` on the `engine` type
    resolves its one collection, not ambiguity with `engine__queue`'s."""
    rows = _export_rows(
        locator_dir,
        tmp_path / "out.duckdb",
        _dim("dim_job", "job"),
        _records_fact("engine", {"to": "dim_job", "via": "membership"}),
    )
    assert rows == [("e01", "j01")]


def test_membership_fk_without_property_on_several_collections_refused(
    spanning_dir: Path,
) -> None:
    """Claim 29: a membership FK with no `property` on `customer`, which owns
    `roles__bound` and `roles__output`, is refused listing both."""
    message = _refusal(
        spanning_dir,
        _dim("dim_courier", "courier"),
        _records_fact("customer", {"to": "dim_courier", "via": "membership"}),
    )
    assert message == (
        "membership 'fact_edge.ref' is unresolvable: kind 'customer' owns several"
        " collections ['roles__bound', 'roles__output']; supply 'property' to"
        " disambiguate"
    )


def test_membership_fk_without_property_on_no_collection_refused(
    spanning_dir: Path,
) -> None:
    """Claim 29: a membership FK with no `property` on `parcel`, which owns no
    collection, is refused."""
    message = _refusal(
        spanning_dir,
        _dim("dim_courier", "courier"),
        _records_fact("parcel", {"to": "dim_courier", "via": "membership"}),
    )
    assert message == (
        "membership 'fact_edge.ref' is unresolvable: kind 'parcel' owns no"
        " collection in emit"
    )


def test_membership_grain_without_property_refused_at_parse() -> None:
    """Claim 29: a membership grain naming no `property` fails config parse."""
    with pytest.raises(ValidationError, match="property"):
        _config(
            {
                "name": "fact_holder",
                "role": "fact",
                "source": {"grain": "membership", "kind": "courier"},
                "key": ["courier_id"],
                "columns": [{"name": "courier_id", "from": "record_id"}],
            }
        )


# ---------------------------------------------------------------------------
# Claim 30: a member kind the reference field never declares is refused
# ---------------------------------------------------------------------------

_HOLDERS_UNDECLARED_CUSTOMER = (
    "kind 'customer' is not a declared member kind of"
    " 'membership__courier__capacity__holders.member__subject__kind' (order)"
)


def test_records_grain_membership_fk_to_undeclared_member_kind_refused(
    spanning_dir: Path,
) -> None:
    """Claim 30: a records-grain `via: membership` FK to `dim_customer` over
    courier holders (members `order` only) is refused with
    MembershipEdgeResolvable's message."""
    message = _refusal(
        spanning_dir,
        _dim("dim_customer", "customer"),
        _records_fact(
            "courier",
            {
                "to": "dim_customer",
                "via": "membership",
                "property": "capacity__holders",
            },
        ),
    )
    assert message == (
        f"membership FK 'fact_edge.ref' is unresolvable: {_HOLDERS_UNDECLARED_CUSTOMER}"
    )


def test_membership_grain_membership_fk_to_undeclared_member_kind_refused(
    spanning_dir: Path,
) -> None:
    """Claim 30: the same edge on a membership grain over courier holders is
    refused with MembershipEdgeResolvable's message."""
    message = _refusal(
        spanning_dir,
        _dim("dim_customer", "customer"),
        {
            "name": "fact_holder",
            "role": "fact",
            "source": {
                "grain": "membership",
                "kind": "courier",
                "property": "capacity__holders",
            },
            "key": ["courier_id", "join_index"],
            "columns": [
                {"name": "courier_id", "from": "record_id"},
                {"name": "join_index", "from": "join_index"},
                {"name": "ref", "fk": {"to": "dim_customer", "via": "membership"}},
            ],
        },
    )
    assert message == (
        "membership FK 'fact_holder.ref' is unresolvable:"
        f" {_HOLDERS_UNDECLARED_CUSTOMER}"
    )


# ---------------------------------------------------------------------------
# Claim 31: the point-in-time form locates under the destination kind
# ---------------------------------------------------------------------------


def _waiting_on(member_path: list[str]) -> dict[str, object]:
    """A point-in-time membership FK to `dim_queue` (owner `engine__queue`,
    collection `waiters`) at the grain row's creation time."""
    return {
        "to": "dim_queue",
        "via": "membership",
        "as_of": "created_sim_time",
        "member_path": member_path,
    }


def test_point_in_time_fk_with_declared_member_kind_loads(
    spanning_dir: Path, tmp_path: Path
) -> None:
    """Claim 31: over `order` (empty `member_path`; `order` is a declared
    waiter kind) the edge locates `engine__queue.waiters` and exports: o03,
    created at 20 as it joins q02's waiters, resolves to q02."""
    rows = _export_rows(
        spanning_dir,
        tmp_path / "out.duckdb",
        _dim("dim_queue", "engine__queue"),
        _records_fact("order", _waiting_on([])),
    )
    assert rows == [("o01", None), ("o02", None), ("o03", "q02")]


def test_point_in_time_fk_member_path_terminal_kind_declared_loads(
    spanning_dir: Path,
) -> None:
    """Claim 31: over `parcel`, a `member_path` ending at `order` (declared)
    compiles."""
    dimensional = _config(
        _dim("dim_queue", "engine__queue"),
        _records_fact("parcel", _waiting_on(["prop__shipment"])),
    ).dimensional
    assert dimensional is not None
    with open_emit(spanning_dir) as emit:
        resolve_table(
            dimensional.tables[-1],
            dimensional,
            emit.sidecar,
            discard_notice_sink,
            anchor=None,
            election=None,
        )


def test_point_in_time_fk_member_path_terminal_kind_undeclared_refused(
    spanning_dir: Path,
) -> None:
    """Claim 31: over `parcel`, a `member_path` ending at `courier` (via the
    shipment's order) is refused: `courier` never waits."""
    message = _refusal(
        spanning_dir,
        _dim("dim_queue", "engine__queue"),
        _records_fact("parcel", _waiting_on(["prop__shipment", "prop__courier"])),
    )
    assert message == (
        "membership FK 'fact_edge.ref' is unresolvable: kind 'courier' is not a"
        " declared member kind of 'membership__engine__queue__waiters."
        "member__subject__kind' (customer, order)"
    )


# ---------------------------------------------------------------------------
# Claim 32: a reference field is a `member__<f>__kind` carrying
# `references_kinds`
# ---------------------------------------------------------------------------


def test_two_reference_fields_without_member_field_refused(locator_dir: Path) -> None:
    """Claim 32: `engine__queue.members` has two reference fields; with no
    `member_field` the FK is refused, listing them (not `spare`)."""
    message = _refusal(
        locator_dir,
        _dim("dim_job", "job"),
        _records_fact("engine__queue", {"to": "dim_job", "via": "membership"}),
    )
    assert message == (
        "membership FK 'fact_edge.ref' is unresolvable: multiple reference fields"
        " ['pilot', 'cargo'] on 'membership__engine__queue__members'; supply"
        " 'member_field' to disambiguate"
    )


@pytest.mark.parametrize(("member_field", "job"), [("pilot", "j02"), ("cargo", "j01")])
def test_two_reference_fields_with_member_field_resolve(
    locator_dir: Path, tmp_path: Path, member_field: str, job: str
) -> None:
    """Claim 32: naming the `member_field` resolves that field's member."""
    rows = _export_rows(
        locator_dir,
        tmp_path / "out.duckdb",
        _dim("dim_job", "job"),
        _records_fact(
            "engine__queue",
            {"to": "dim_job", "via": "membership", "member_field": member_field},
        ),
    )
    assert rows == [("q01", job)]


def test_member_id_without_declared_kind_is_not_a_reference_field(
    locator_dir: Path,
) -> None:
    """Claim 32: `member__spare__id` has no `member__spare__kind` carrying
    `references_kinds`, so `spare` is not a reference field."""
    message = _refusal(
        locator_dir,
        _dim("dim_job", "job"),
        _records_fact(
            "engine__queue",
            {"to": "dim_job", "via": "membership", "member_field": "spare"},
        ),
    )
    assert message == (
        "membership FK 'fact_edge.ref' is unresolvable: member_field 'spare' not"
        " found on 'membership__engine__queue__members'"
    )


def test_collection_without_reference_field_refused(spanning_dir: Path) -> None:
    """Claim 32: `depot.booking__free_list` carries only `elem__` columns, so a
    membership FK over it, naming no `member_field`, finds no reference field
    and is refused."""
    message = _refusal(
        spanning_dir,
        _dim("dim_courier", "courier"),
        _records_fact(
            "depot",
            {
                "to": "dim_courier",
                "via": "membership",
                "property": "booking__free_list",
            },
        ),
    )
    assert message == (
        "membership FK 'fact_edge.ref' is unresolvable: no reference field found"
        " on 'membership__depot__booking__free_list'"
    )
