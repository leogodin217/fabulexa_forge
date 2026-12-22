"""Tests for the orphan keys `mistype_reference` records: each is a slip of the
key of the record the reference named before (`docs/architecture/corrupters.md`
§ Orphan keys).

Runs on the presentation variant of the spanning fixture and on the host world
(`write_hosts_emit`): `log` records each naming one `host`, whose ids and
presentation keys the test picks. Expected values are stated or computed here,
never with the source's own slip functions; bundles are read straight from
their files.
"""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.corrupt_runs import (
    delete_record,
    null_cell,
    presentation_dir,
    run_corrupt,
)
from _support.emit_rows import structural_row
from _support.host_world import (
    Host,
    host_decls,
    host_presentation_keys,
    write_hosts_emit,
)

from fabulexa_forge.config.models import Amount, DangleReference, Target
from fabulexa_forge.corrupters.operations.dangle_reference import (
    DangleReferenceCorrupter,
)
from fabulexa_forge.corrupters.state import CorruptState
from fabulexa_forge.reader.sidecar import OrphanKey

from ._helpers import declared_sidecar, working_table

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

_TYPO: dict[str, object] = {"kind": "typo"}


def mistype(
    table: str, columns: list[str], mutation: Mapping[str, object]
) -> dict[str, object]:
    """A mistype_reference over every cell of `columns` that resolves."""
    return {
        "kind": "mistype_reference",
        "target": {"table": table, "columns": columns},
        "amount": {"rate": 1.0},
        "mutation": dict(mutation),
    }


def _rows(emit_dir: Path, sql: str) -> list[tuple[object, ...]]:
    """One query's rows over `emit_dir`'s run.duckdb."""
    with duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True) as connection:
        return connection.execute(sql).fetchall()


def _recorded(emit_dir: Path) -> dict[tuple[str, str], dict[str, object]]:
    """The last run's orphan keys as base.json writes them, by (kind, id)."""
    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    keys = sidecar["forge_corruption"][-1]["orphan_keys"]
    by_id = {(key["kind"], key["record_id"]): key for key in keys}
    assert len(by_id) == len(keys)
    return by_id


def _defects(emit_dir: Path) -> list[dict[str, object]]:
    """The defects of `emit_dir`'s defects.json."""
    manifest = json.loads((emit_dir / "defects.json").read_text(encoding="utf-8"))
    defects: list[dict[str, object]] = manifest["defects"]
    return defects


def _one_orphan(
    tmp_path: Path, key_type: str, keys: Sequence[str | None], mutation: object
) -> dict[str, object]:
    """The orphan key recorded when the one log of a host world is misspelt.

    Args:
        tmp_path: The test's directory.
        key_type: The hosts' `presentation_id` type.
        keys: Each host's key; the log names the first.
        mutation: The operation's mutation, as an author writes it.

    Returns:
        The key, as base.json writes it.
    """
    assert isinstance(mutation, dict)
    hosts = [Host(f"Host-{index:03d}", key) for index, key in enumerate(keys)]
    source = write_hosts_emit(tmp_path / "src", key_type, hosts, [0])
    out = run_corrupt(
        source,
        [mistype("records__log", ["prop__host"], mutation)],
        tmp_path / "out",
        3,
    )
    (key,) = _recorded(out).values()
    (defect,) = _defects(out)
    assert defect["orphan_key"] == key
    return key


def _exchanged(text: str) -> set[str]:
    """Every text one exchange of two adjacent characters makes of `text`."""
    return {
        text[:at] + text[at + 1] + text[at] + text[at + 2 :]
        for at in range(len(text) - 1)
        if text[at] != text[at + 1]
    }


# ---------------------------------------------------------------------------
# The edge a misspelling writes
# ---------------------------------------------------------------------------

_REFERENCE_COLUMNS = {
    "records__order": ["prop__customer", "prop__courier"],
    "records__engine__decision": ["prop__subject"],
    "records__engine__queue": ["prop__courier", "prop__head"],
}
"""The spanning fixture's misspelt records references, by table."""


def test_a_misspelt_edge_carries_its_recorded_index_and_keeps_the_rest(
    tmp_path: Path,
) -> None:
    """After courier r02 (index 1) is deleted, every resolving reference of three
    tables is misspelt: each `ref_index__` holds the index base.json and
    defects.json record for the id, which no live or deleted record has; every
    `ref_kind__` cell and the whole `history` are the source's."""
    source = presentation_dir(tmp_path / "src")
    out = run_corrupt(
        source,
        [
            delete_record("records__courier", "r02"),
            *(
                mistype(table, columns, _TYPO)
                for table, columns in _REFERENCE_COLUMNS.items()
            ),
        ],
        tmp_path / "out",
        5,
    )

    recorded = _recorded(out)
    indexes = {
        kind: {
            row[0] for row in _rows(source, f"SELECT record_index FROM records__{kind}")
        }
        for kind in ("customer", "courier", "order")
    }
    misspelt: list[tuple[object, object, object]] = []
    for table, columns in _REFERENCE_COLUMNS.items():
        for column in columns:
            name = column.removeprefix("prop__")
            kind = (
                f"ref_kind__{name}"
                if table != "records__order" and name in ("subject", "head")
                else f"'{name}'"
            )
            select = f'SELECT record_id, {kind}, "{column}" FROM "{table}"'
            was = {row[0]: row[2] for row in _rows(source, select)}
            cells = _rows(
                out, select.replace(" FROM", f', "ref_index__{name}" FROM', 1)
            )
            for record_id, named_kind, new_id, index in cells:
                if was[record_id] in (None, "r02"):
                    assert new_id == was[record_id]
                    continue
                assert new_id != was[record_id]
                key = recorded[str(named_kind), str(new_id)]
                assert index == key["record_index"]
                assert index not in indexes[str(named_kind)]
                misspelt.append((named_kind, new_id, index))
    # Three orders' customers, two orders' couriers, two subjects, one queue's
    # courier and the other's head, a tracked reference.
    assert len(misspelt) == 9

    carried = [
        defect["orphan_key"]
        for defect in _defects(out)
        if defect["class"] == "mistyped_reference"
    ]
    assert len(carried) == 9
    for key in carried:
        assert isinstance(key, dict)
        assert key == recorded[key["kind"], key["record_id"]]

    for sql in (
        "SELECT record_id, ref_kind__subject FROM records__engine__decision ORDER BY 1",
        "SELECT record_id, ref_kind__head FROM records__engine__queue ORDER BY 1",
        "SELECT * FROM history ORDER BY ALL",
    ):
        assert _rows(out, sql) == _rows(source, sql)


_LONG_ID = "0123456789abcdef" * 3 + "0123456789a" + "ccccc"
"""A 64-character id of 59 pairs of unequal neighbours: 59 typos."""


def test_every_misspelling_of_one_long_id_has_its_own_index(tmp_path: Path) -> None:
    """1,500 logs name the 64-character id of index 17, the greatest of 18
    hosts'. Its 59 misspellings take 71, 177, 1777 and 17777, then the next 55
    integers above 17, all distinct."""
    assert len(_LONG_ID) == 64
    assert len(_exchanged(_LONG_ID)) == 59
    hosts = [Host(f"host-{index:02d}", f"H-{index:02d}") for index in range(17)]
    source = write_hosts_emit(
        tmp_path / "src", "VARCHAR", [*hosts, Host(_LONG_ID, "H-17")], [17] * 1_500
    )

    out = run_corrupt(
        source, [mistype("records__log", ["prop__host"], _TYPO)], tmp_path / "out", 1
    )

    recorded = {
        record_id: key["record_index"]
        for (_kind, record_id), key in _recorded(out).items()
    }
    assert set(recorded) == _exchanged(_LONG_ID)
    above = [index for index in range(18, 74) if index != 71]
    assert len(above) == 55
    assert sorted(recorded.values()) == sorted([71, 177, 1_777, 17_777, *above])
    cells = _rows(out, "SELECT prop__host, ref_index__host FROM records__log")
    assert len(cells) == 1_500
    assert set(cells) == set(recorded.items())


# ---------------------------------------------------------------------------
# Presentation keys by type
# ---------------------------------------------------------------------------

_UUID = "abcdef00-0000-4000-8000-000000000101"


@pytest.mark.parametrize(
    ("key_type", "keys", "mutation", "expected"),
    [
        pytest.param(
            "VARCHAR",
            ["PAT_000018", "PAT_000019"],
            {"kind": "case", "form": "lower"},
            {"pat_000018"},
            id="text-case",
        ),
        pytest.param(
            "VARCHAR",
            ["PAT_000018", "PAT_000019"],
            {"kind": "whitespace", "where": "trailing"},
            {"PAT_000018 "},
            id="text-whitespace",
        ),
        pytest.param(
            "VARCHAR",
            ["PAT_000018", "PAT_000081"],
            _TYPO,
            _exchanged("PAT_000018") - {"PAT_000081"},
            id="text-typo",
        ),
        pytest.param(
            "VARCHAR",
            ["1182", "1812"],
            {"kind": "case", "form": "upper"},
            {"1128"},
            id="text-without-case-takes-a-typo",
        ),
        pytest.param(
            "VARCHAR",
            ["77", "777"],
            _TYPO,
            {"7777"},
            id="text-without-an-exchange-is-struck-again",
        ),
        pytest.param(
            "BIGINT",
            ["1018", "118", "1108"],
            {"kind": "case", "form": "upper"},
            {1081},
            id="bigint-exchange",
        ),
        pytest.param("BIGINT", ["0", "10", "100"], _TYPO, {1000}, id="bigint-zero"),
        pytest.param("BIGINT", ["-12", "21"], _TYPO, {-21}, id="bigint-sign"),
        pytest.param(
            "UBIGINT",
            ["18446744073709551615"],
            _TYPO,
            {
                int(text)
                for text in _exchanged("18446744073709551615")
                if int(text) < 2**64
            },
            id="ubigint-within-the-type",
        ),
        pytest.param("TINYINT", ["12", "21"], _TYPO, {122}, id="tinyint-struck"),
        pytest.param(
            "TINYINT", ["12", "21", "122"], _TYPO, {123}, id="tinyint-last-resort"
        ),
    ],
)
def test_a_text_or_integer_key_is_slipped_within_its_type(
    tmp_path: Path,
    key_type: str,
    keys: list[str],
    mutation: dict[str, object],
    expected: set[object],
) -> None:
    """The log names the first host; the recorded key is one of `expected`,
    which holds no host's key."""
    key = _one_orphan(tmp_path, key_type, keys, mutation)

    assert key["presentation_id"] in expected
    assert str(key["presentation_id"]) not in keys


def _read_as(sql_type: str, texts: set[str]) -> set[str]:
    """The distinct values DuckDB reads `texts` as under `sql_type`, as its own
    text; a text it cannot read is left out."""
    with duckdb.connect() as connection:
        rows = connection.execute(
            f"SELECT DISTINCT CAST(TRY_CAST(t AS {sql_type}) AS VARCHAR)"
            " FROM (SELECT UNNEST(?) AS t)",
            [sorted(texts)],
        ).fetchall()
    return {row[0] for row in rows if row[0] is not None}


@pytest.mark.parametrize(("key_type", "own"), [("UUID", _UUID), ("DATE", "2024-01-15")])
@pytest.mark.parametrize(
    "mutation",
    [_TYPO, {"kind": "case", "form": "upper"}],
    ids=["typo", "case-upper"],
)
def test_a_uuid_or_date_key_takes_one_exchange(
    tmp_path: Path, key_type: str, own: str, mutation: dict[str, object]
) -> None:
    """The key is another legal value of the type, one exchange from the
    target's. Upper-casing a UUID gives the same UUID, so it is not taken."""
    key = _one_orphan(tmp_path, key_type, [own], mutation)

    slips = _read_as(key_type, _exchanged(own)) - {own}
    assert slips
    assert key["presentation_id"] in slips


def test_a_key_whose_every_exchange_is_held_takes_two(tmp_path: Path) -> None:
    """Every date one exchange makes of 2024-01-15 is another host's key, so the
    recorded one is two exchanges away."""
    own = "2024-01-15"
    once = _read_as("DATE", _exchanged(own)) - {own}
    twice = {text for first in _exchanged(own) for text in _exchanged(first)}

    key = _one_orphan(tmp_path, "DATE", [own, *sorted(once)], _TYPO)

    assert key["presentation_id"] in _read_as("DATE", twice) - once - {own}


def test_a_key_with_no_slip_is_not_recorded(tmp_path: Path) -> None:
    """Every TINYINT is a host's key: the orphan has an index and no
    `presentation_id`."""
    key = _one_orphan(tmp_path, "TINYINT", [str(v) for v in range(-128, 128)], _TYPO)

    assert set(key) == {"kind", "record_id", "record_index"}


def test_a_null_target_key_is_not_recorded(tmp_path: Path) -> None:
    """The log's host has had its key nulled earlier in the run: the orphan
    has an index and no `presentation_id`."""
    hosts = [Host("Host-000", "H-0"), Host("Host-001", "H-1")]
    source = write_hosts_emit(tmp_path / "src", "VARCHAR", hosts, [0])
    out = run_corrupt(
        source,
        [
            null_cell("records__host", "Host-000", "presentation_id"),
            mistype("records__log", ["prop__host"], _TYPO),
        ],
        tmp_path / "out",
        3,
    )

    (key,) = _recorded(out).values()
    assert set(key) == {"kind", "record_id", "record_index"}


# ---------------------------------------------------------------------------
# One key per orphan
# ---------------------------------------------------------------------------


def test_cells_reaching_one_id_share_its_key(tmp_path: Path) -> None:
    """Two operations upper-case the cells of six logs naming one host: one
    orphan, one key, in every cell, defect and base.json."""
    source = write_hosts_emit(
        tmp_path / "src", "VARCHAR", [Host("host-a", "H-a")], [0] * 6
    )
    upper = mistype(
        "records__log", ["prop__host"], {"kind": "case", "form": "upper"}
    ) | {"amount": {"count": 3}}

    out = run_corrupt(source, [upper, upper], tmp_path / "out", 2)

    key = {
        "kind": "host",
        "record_id": "HOST-A",
        "record_index": 10,
        "presentation_id": "H-A",
    }
    assert _recorded(out) == {("host", "HOST-A"): key}
    assert [defect["orphan_key"] for defect in _defects(out)] == [key] * 6
    cells = _rows(out, "SELECT prop__host, ref_index__host FROM records__log")
    assert cells == [("HOST-A", 10)] * 6


def test_orphans_of_every_route_share_no_key(tmp_path: Path) -> None:
    """A run that misspells, dangles and deletes, then misspells again, records
    orphans that differ pairwise in id, index and presentation key, and none of
    whose keys a live host holds."""
    hosts = [Host(f"gateway-{index}", str(1001 + index)) for index in range(6)]
    rng = random.Random(4)
    named = [rng.randrange(6) for _ in range(60)]
    source = write_hosts_emit(tmp_path / "src", "BIGINT", hosts, named)
    some = {"amount": {"count": 15}}
    typo = mistype("records__log", ["prop__host"], _TYPO) | some
    dangle = {
        "kind": "dangle_reference",
        "target": {"table": "records__log", "columns": ["prop__host"]},
        **some,
    }

    out = run_corrupt(
        source,
        [
            typo,
            dangle,
            delete_record("records__host", "gateway-2"),
            delete_record("records__host", "gateway-5"),
            typo,
        ],
        tmp_path / "out",
        6,
    )

    keys = list(_recorded(out).values())
    assert {"gateway-2", "gateway-5", "__dangling__0"} < {
        key["record_id"] for key in keys
    }
    assert len(keys) > 10
    live = _rows(
        out, "SELECT record_id, record_index, presentation_id FROM records__host"
    )
    assert len(live) == 4
    for position, member in enumerate(("record_id", "record_index", "presentation_id")):
        values = [key[member] for key in keys]
        assert None not in values
        assert len(set(values)) == len(values), member
        assert not set(values) & {row[position] for row in live}, member


def test_a_dangle_moves_past_a_misspellings_negative_key(tmp_path: Path) -> None:
    """The only slip of key -10 is -1 (its digits exchanged), the key a run's
    first dangle takes: the dangle takes the next number for id, index and key."""
    source = write_hosts_emit(tmp_path / "src", "BIGINT", [Host("ha", "-10")], [0, 0])
    upper = mistype(
        "records__log", ["prop__host"], {"kind": "case", "form": "upper"}
    ) | {"amount": {"count": 1}}
    dangle = {
        "kind": "dangle_reference",
        "target": {
            "table": "records__log",
            "columns": ["prop__host"],
            "where": {"prop__host": "ha"},
        },
        "amount": {"count": 1},
    }

    out = run_corrupt(source, [upper, dangle], tmp_path / "out", 1)

    assert _recorded(out) == {
        ("host", "HA"): {
            "kind": "host",
            "record_id": "HA",
            "record_index": 10,
            "presentation_id": -1,
        },
        ("host", "__dangling__1"): {
            "kind": "host",
            "record_id": "__dangling__1",
            "record_index": -2,
            "presentation_id": -2,
        },
    }


def test_a_dangle_moves_past_a_misspellings_index(tmp_path: Path) -> None:
    """A misspelling of this run holds index -1, a run's first dangle's: the
    dangle takes the next number for id, index and key."""
    sidecar = declared_sidecar(
        tmp_path,
        types=host_decls("VARCHAR"),
        lifecycles=(),
        engine_kinds=(),
        extra={"presentation_keys": host_presentation_keys("VARCHAR")},
        slice_at=0,
    )
    rows: dict[str, list[dict[str, object]]] = {
        "records__host": [
            {
                **structural_row("ha", 0, 0, 0, "listed", None),
                "presentation_id": "H-a",
            }
        ],
        "records__log": [
            {
                **structural_row("log", 0, 0, 0, "listed", None),
                "prop__host": "ha",
                "ref_index__host": 0,
            }
        ],
    }
    state = CorruptState(
        tables={
            spec.name: working_table(spec, rows.get(spec.name, []))
            for spec in sidecar.tables()
        },
        minted_orphans={("host", "HA"): OrphanKey("host", "HA", -1, "H-A")},
        orphan_routes={("host", "HA"): "mistyped"},
    )

    DangleReferenceCorrupter().apply(
        state,
        DangleReference(
            kind="dangle_reference",
            target=Target(table="records__log", columns=["prop__host"]),
            amount=Amount(count=1),
        ),
        "dangle",
        random.Random(1),
        "trunk",
        sidecar,
    )

    assert state.minted_orphans["host", "__dangling__1"] == OrphanKey(
        "host", "__dangling__1", -2, "__dangling__1"
    )
    assert len(state.minted_orphans) == 2
    (log,) = state.tables["records__log"].data.to_pylist()
    assert (log["prop__host"], log["ref_index__host"]) == ("__dangling__1", -2)
    state.close()
