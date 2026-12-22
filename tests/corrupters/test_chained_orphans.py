"""Tests for a chained corrupt run over a source whose `forge_corruption`
marker records orphan keys (`docs/architecture/corrupters.md` § Orphan keys): no
phantom takes an earlier orphan's id, every phantom's `record_index` is the next
one no earlier orphan holds, a chained dangle's mint avoids every earlier
orphan's id and presentation key, and random chained pairs of runs leave no
orphan that resolves."""

from __future__ import annotations

import json
import random
import shutil
from typing import TYPE_CHECKING, Any

import duckdb
import jsonschema
import pytest
from _support.corrupt_runs import add_orphan_keys, run_corrupt, spanning_dir
from _support.host_world import Host, write_hosts_emit
from _support.spanning import write_spanning_presentation
from _support.typed_world import write_typed_emit, write_typed_pairs_emit

from fabulexa_forge.reader.emit import open_emit
from fabulexa_forge.reader.sidecar import OrphanKey

if TYPE_CHECKING:
    from pathlib import Path

_SEEDS = range(8)
"""Enough seeds that the id-derivation rotation tries each of a three-
character id's two transpositions first at least once."""


def _phantoms(source: Path, out: Path, kind: str) -> dict[str, int]:
    """The `kind` rows of `out` whose record_id `source` does not hold: the
    phantoms, record_id -> record_index."""
    sql = f"SELECT record_id, record_index FROM records__{kind}"
    with open_emit(source) as emit:
        before = {
            row["record_id"] for row in emit.query_typed(sql, ()).data.to_pylist()
        }
    with open_emit(out) as emit:
        rows = emit.query_typed(sql, ()).data.to_pylist()
    return {
        row["record_id"]: row["record_index"]
        for row in rows
        if row["record_id"] not in before
    }


def _insert_parcels(where: dict[str, str] | None) -> dict[str, object]:
    """An insert_rows over every parcel `where` selects, as an author writes it."""
    target: dict[str, object] = {"table": "records__parcel"}
    if where is not None:
        target["where"] = where
    return {"kind": "insert_rows", "target": target, "amount": {"rate": 1.0}}


def test_phantoms_skip_a_deleted_records_index(tmp_path: Path) -> None:
    """After a real delete_rows of parcel p03 (index 2, the table's largest)
    whose marker records it, a chained insert_rows over every parcel mints
    the indexes 3 and 4 -- not 2, the next above the surviving parcels'."""
    deleted = run_corrupt(
        spanning_dir(tmp_path / "src"),
        [
            {
                "kind": "delete_rows",
                "target": {"table": "records__parcel", "where": {"record_id": "p03"}},
                "amount": {"count": 1},
            }
        ],
        tmp_path / "deleted",
        1,
    )
    add_orphan_keys(
        deleted, 0, [{"kind": "parcel", "record_id": "p03", "record_index": 2}]
    )

    out = run_corrupt(deleted, [_insert_parcels(None)], tmp_path / "chained", 1)

    phantoms = _phantoms(deleted, out, "parcel")
    assert "p03" not in phantoms
    assert sorted(phantoms.values()) == [3, 4]


def test_phantoms_skip_only_the_indexes_earlier_orphans_hold(tmp_path: Path) -> None:
    """Earlier orphans hold the indexes 4 and 119,999 beside three live parcels
    (0 to 2): three phantoms take 3, 5 and 6, the large index moving none."""
    source = spanning_dir(tmp_path / "src")
    add_orphan_keys(
        source,
        0,
        [
            {"kind": "parcel", "record_id": "p0", "record_index": 4},
            {"kind": "parcel", "record_id": "pp01", "record_index": 119_999},
        ],
    )

    out = run_corrupt(source, [_insert_parcels(None)], tmp_path / "chained", 1)

    assert sorted(_phantoms(source, out, "parcel").values()) == [3, 5, 6]


@pytest.mark.parametrize("chained", [False, True], ids=["one-run", "chained"])
def test_phantoms_take_no_misspellings_id_or_index(
    tmp_path: Path, chained: bool
) -> None:
    """Four misspellings of host `ab` (index 0 of two) hold the indexes 10, 100,
    1000 and 2, the last the next above the live ones; every cell naming one is
    nulled, so only their recorded keys remember them. A phantom of each host,
    in the same run or a later one, takes 3 and 4, and `ab`'s is not `ba`, its
    one exchange, which a misspelling took."""
    source = write_hosts_emit(
        tmp_path / "src", "BIGINT", [Host("ab", "1001"), Host("cd", "1002")], [0] * 4
    )
    misspell_then_null: list[dict[str, object]] = [
        {
            "kind": "mistype_reference",
            "target": {
                "table": "records__log",
                "columns": ["prop__host"],
                "where": {"record_id": f"log{log:05d}"},
            },
            "amount": {"count": 1},
            "mutation": mutation,
        }
        for log, mutation in enumerate(
            (
                {"kind": "typo"},
                {"kind": "case", "form": "upper"},
                {"kind": "whitespace", "where": "leading"},
                {"kind": "whitespace", "where": "trailing"},
            )
        )
    ]
    misspell_then_null.append(
        {
            "kind": "null_cells",
            "target": {"table": "records__log", "columns": ["prop__host"]},
            "amount": {"rate": 1.0},
        }
    )
    insert = {
        "kind": "insert_rows",
        "target": {"table": "records__host"},
        "amount": {"rate": 1.0},
    }

    if chained:
        first = run_corrupt(source, misspell_then_null, tmp_path / "first", 1)
        out = run_corrupt(first, [insert], tmp_path / "out", 1)
    else:
        out = run_corrupt(source, [*misspell_then_null, insert], tmp_path / "out", 1)

    with open_emit(out) as emit:
        held = {
            record_id: key.record_index
            for (_kind, record_id), key in emit.sidecar.orphan_keys.items()
        }
    assert held == {"ba": 10, "AB": 100, " ab": 1000, "ab ": 2}
    assert _phantoms(source, out, "host") == {"abb": 3, "dc": 4}


def test_no_phantom_takes_an_earlier_orphans_id(tmp_path: Path) -> None:
    """A marker recording orphan `p10` (a transposition of surviving donor
    p01) keeps every seed's phantom off `p10`, over seeds where the unmarked
    source's phantom is `p10`."""
    unmarked = spanning_dir(tmp_path / "unmarked")
    marked = spanning_dir(tmp_path / "marked")
    add_orphan_keys(
        marked, 0, [{"kind": "parcel", "record_id": "p10", "record_index": 7}]
    )
    operation = _insert_parcels({"record_id": "p01"})

    unmarked_ids = set()
    marked_ids = set()
    for seed in _SEEDS:
        unmarked_ids |= set(
            _phantoms(
                unmarked,
                run_corrupt(unmarked, [operation], tmp_path / f"u{seed}", seed),
                "parcel",
            )
        )
        marked_ids |= set(
            _phantoms(
                marked,
                run_corrupt(marked, [operation], tmp_path / f"m{seed}", seed),
                "parcel",
            )
        )

    assert "p10" in unmarked_ids
    assert "p10" not in marked_ids


def test_chained_dangle_mints_past_an_earlier_orphans_id_and_key(
    tmp_path: Path,
) -> None:
    """The presentation variant (1001, "CR-", 2, 1) hand-marked with an
    earlier courier orphan holding id `__dangling__0` and presentation key
    `__dangling__1`: a chained dangle toward courier skips n 0 (the earlier
    id) and n 1 (the earlier key) and records `__dangling__2` for id, index and
    key alike; the output opens and its `orphan_keys` holds both orphans."""
    source = tmp_path / "src"
    source.mkdir()
    write_spanning_presentation(source, 1001, "CR-", 2, 1)
    earlier = {
        "kind": "courier",
        "record_id": "__dangling__0",
        "record_index": 9,
        "presentation_id": "__dangling__1",
    }
    add_orphan_keys(source, 0, [earlier])

    out = run_corrupt(
        source,
        [
            {
                "kind": "dangle_reference",
                "target": {"table": "records__order", "columns": ["prop__courier"]},
                "amount": {"count": 1},
            }
        ],
        tmp_path / "chained",
        7,
    )

    with open_emit(out) as emit:
        minted = emit.sidecar.forge_corruption[-1].orphan_keys
        held = dict(emit.sidecar.orphan_keys)
    assert minted == (OrphanKey("courier", "__dangling__2", -3, "__dangling__2"),)
    assert held == {
        ("courier", "__dangling__0"): OrphanKey(
            "courier", "__dangling__0", 9, "__dangling__1"
        ),
        ("courier", "__dangling__2"): OrphanKey(
            "courier", "__dangling__2", -3, "__dangling__2"
        ),
    }


# ---------------------------------------------------------------------------
# Random chained pairs
# ---------------------------------------------------------------------------

_FIRST_RUNS = 25
_SECOND_RUNS = 8
"""Second runs chained onto each first one: 200 pairs."""

_PAIRS = "membership__engine__pairing__pairs"

_REFERENCES = {
    "records__gadget": "prop__owner",
    _PAIRS: "member__partner__id",
}
"""The typed world's reference columns, by table."""

_MISSPELT = {
    "mistyped_reference",
    "case_drift_reference",
    "whitespace_pad_reference",
}


def _random_operation(rng: random.Random, *, pairs: bool) -> dict[str, object]:
    """One random reference, delete or insert operation over the typed world,
    as an author writes it; `pairs` when the world has the pairings."""
    kind = rng.choice(
        [
            "mistype_reference",
            "mistype_reference",
            "dangle_reference",
            "delete_rows",
            "insert_rows",
        ]
    )
    if kind in ("delete_rows", "insert_rows"):
        kinds = ["owner", "gadget", *(["engine__pairing"] if pairs else [])]
        return {
            "kind": kind,
            "target": {"table": f"records__{rng.choice(kinds)}"},
            "amount": {"count": 1 if kind == "delete_rows" else rng.randint(1, 3)},
        }
    table = rng.choice(sorted(_REFERENCES)) if pairs else "records__gadget"
    operation: dict[str, object] = {
        "kind": kind,
        "target": {"table": table, "columns": [_REFERENCES[table]]},
        "amount": {"count": rng.randint(1, 3)},
    }
    if kind == "mistype_reference":
        operation["mutation"] = rng.choice(
            [
                {"kind": "typo"},
                {"kind": "typo"},
                {"kind": "case", "form": rng.choice(["upper", "title", "swap"])},
                {"kind": "whitespace", "where": rng.choice(["leading", "trailing"])},
            ]
        )
    return operation


def _random_operations(rng: random.Random, *, pairs: bool) -> list[dict[str, object]]:
    """Two to four random operations."""
    return [_random_operation(rng, pairs=pairs) for _ in range(rng.randint(2, 4))]


def _renumber(
    connection: duckdb.DuckDBPyConnection,
    sidecar: dict[str, Any],
    *,
    pairs: bool,
) -> None:
    """Number the live rows of each kind 0..n-1 in their present order, the
    gadgets' owner index with them, and move every recorded orphan whose index
    a live row now holds past every index held."""
    orphans = [
        key for mark in sidecar["forge_corruption"] for key in mark["orphan_keys"]
    ]
    for kind in ("owner", "gadget", *(["engine__pairing"] if pairs else [])):
        connection.execute(
            f"UPDATE records__{kind} AS r SET record_index = n.place FROM"
            " (SELECT record_id, row_number() OVER (ORDER BY record_index) - 1"
            f" AS place FROM records__{kind}) AS n WHERE n.record_id = r.record_id"
        )
        live = connection.execute(f"SELECT count(*) FROM records__{kind}").fetchall()
        held = [key for key in orphans if key["kind"] == kind]
        free = max([live[0][0] - 1, *(key["record_index"] for key in held)]) + 1
        for key in held:
            if 0 <= key["record_index"] < live[0][0]:
                key["record_index"] = free
                free += 1
    connection.execute(
        "UPDATE records__gadget SET ref_index__owner = o.record_index"
        " FROM records__owner AS o WHERE o.record_id = prop__owner"
    )


def _healed(source: Path, corrupted: Path, out: Path, *, pairs: bool) -> Path:
    """A conformant copy of `corrupted`, a run over the typed world `source`,
    keeping its mark, its deletions and its phantom owners and pairings.

    A reference naming no record takes a live one, in its cell and its trail;
    the rows of a deleted record go with it; a phantom gadget, which has no
    trail, goes too; a phantom owner takes a presentation key of its own. The
    live rows of a kind are renumbered without a gap, and a deleted record whose
    recorded index one of them takes moves past every index held.

    Returns:
        `out`.
    """
    shutil.copytree(corrupted, out)
    (out / "defects.json").unlink()
    with duckdb.connect(str(out / "run.duckdb")) as connection:
        connection.execute(f"ATTACH '{source / 'run.duckdb'}' AS was (READ_ONLY)")
        for kind in ("gadget", "owner"):
            connection.execute(
                f"CREATE TEMP TABLE new_{kind} AS SELECT record_id, record_index"
                f" FROM records__{kind} WHERE record_id NOT IN"
                f" (SELECT record_id FROM was.records__{kind})"
            )
        connection.execute(
            "DELETE FROM records__gadget"
            " WHERE record_id IN (SELECT record_id FROM new_gadget)"
        )
        connection.execute(
            "DELETE FROM history"
            " WHERE record_id NOT IN (SELECT record_id FROM records__gadget)"
        )
        key_type = connection.execute(
            "SELECT data_type FROM information_schema.columns"
            " WHERE table_catalog = current_database()"
            " AND table_name = 'records__owner' AND column_name = 'presentation_id'"
        ).fetchall()[0][0]
        for record_id, index in connection.execute("FROM new_owner").fetchall():
            fresh = {
                "BIGINT": str(900_000 + index),
                "UUID": f"99999999-0000-4000-8000-{index:012d}",
                "VARCHAR": f"NEW-{index}",
            }[key_type]
            connection.execute(
                "UPDATE records__owner SET presentation_id = ? WHERE record_id = ?",
                [fresh, record_id],
            )
        connection.execute(
            "UPDATE records__gadget SET"
            " prop__owner = (SELECT min(record_id) FROM records__owner),"
            " ref_index__owner = (SELECT arg_min(record_index, record_id)"
            " FROM records__owner)"
            " WHERE prop__owner NOT IN (SELECT record_id FROM records__owner)"
        )
        connection.execute(
            "UPDATE history SET value = CASE sim_time"
            " WHEN 0 THEN (SELECT min(record_id) FROM records__owner)"
            " ELSE (SELECT prop__owner FROM records__gadget AS g"
            " WHERE g.record_id = history.record_id) END"
            " WHERE property = 'owner'"
        )
        connection.execute(
            "DELETE FROM history WHERE property = 'owner' AND sim_time > 0"
            " AND value = (SELECT min(record_id) FROM records__owner)"
        )
        if pairs:
            connection.execute(
                f"DELETE FROM {_PAIRS} WHERE record_id NOT IN"
                " (SELECT record_id FROM records__engine__pairing)"
            )
            connection.execute(
                f"UPDATE {_PAIRS} SET member__partner__id ="
                " (SELECT min(record_id) FROM records__gadget)"
                " WHERE member__partner__id NOT IN"
                " (SELECT record_id FROM records__gadget)"
            )
        path = out / "base.json"
        sidecar = json.loads(path.read_text(encoding="utf-8"))
        _renumber(connection, sidecar, pairs=pairs)
        for table in sidecar["tables"]:
            table["rows"] = connection.execute(
                f'SELECT count(*) FROM "{table["name"]}"'
            ).fetchall()[0][0]
    path.write_text(json.dumps(sidecar), encoding="utf-8")
    return out


def _live_owner_keys(connection: duckdb.DuckDBPyConnection) -> set[str]:
    """Every live owner's `presentation_id` as DuckDB text."""
    return {
        row[0]
        for row in connection.execute(
            "SELECT CAST(presentation_id AS VARCHAR) FROM records__owner"
        ).fetchall()
    }


def _assert_orphans_hold(emit_dir: Path, *, pairs: bool) -> int:
    """Assert over `emit_dir`, whatever runs made it, that

    - no two orphans of a kind share an id or an index, and neither names a live
      record;
    - a misspelt or dangled orphan's presentation key is no live owner's and no
      other orphan's (a deleted record's is its own: a phantom cloned from it
      holds it too);
    - every reference cell carries the index of the live record it names, else
      the one recorded for the orphan it names;
    - every misspelling of the last run carries the key base.json records.

    Returns:
        The misspellings the last run made.
    """
    sidecar = json.loads((emit_dir / "base.json").read_text(encoding="utf-8"))
    marks = [mark["orphan_keys"] for mark in sidecar["forge_corruption"]]
    defects = json.loads((emit_dir / "defects.json").read_text(encoding="utf-8"))[
        "defects"
    ]
    keys = [key for mark in marks for key in mark]
    recorded = {(key["kind"], key["record_id"]): key for key in keys}
    assert len(recorded) == len(keys)
    indexes = {(key["kind"], key["record_index"]) for key in keys}
    assert len(indexes) == len(keys)

    with duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True) as connection:
        live = {
            kind: dict(
                connection.execute(
                    f"SELECT record_id, record_index FROM records__{kind}"
                ).fetchall()
            )
            for kind in ("owner", "gadget", *(["engine__pairing"] if pairs else []))
        }
        live_keys = _live_owner_keys(connection)
        edges = connection.execute(
            "SELECT 'owner', prop__owner, ref_index__owner FROM records__gadget"
        ).fetchall()
        if pairs:
            edges += connection.execute(
                f"SELECT member__partner__kind, member__partner__id, NULL FROM {_PAIRS}"
                f" UNION ALL SELECT 'engine__pairing', record_id, NULL FROM {_PAIRS}"
            ).fetchall()

    for kind, record_id in recorded:
        assert record_id not in live[kind]
        assert recorded[kind, record_id]["record_index"] not in live[kind].values()

    made = {
        (defect["orphan_key"]["kind"], defect["orphan_key"]["record_id"])
        for defect in defects
        if defect["class"] in _MISSPELT | {"dangling_reference"}
    }
    texts = {
        pair: str(key["presentation_id"])
        for pair, key in recorded.items()
        if key.get("presentation_id") is not None
    }
    for pair in made & texts.keys():
        assert texts[pair] not in live_keys
        assert list(texts.values()).count(texts[pair]) == 1

    for kind, record_id, index in edges:
        if record_id is None:
            continue
        held = live[kind].get(record_id)
        if held is None:
            held = recorded[kind, record_id]["record_index"]
        assert index in (None, held)
        assert index is not None or kind != "owner"

    misspelt = [defect for defect in defects if defect["class"] in _MISSPELT]
    last = {(key["kind"], key["record_id"]): key for key in marks[-1]}
    for defect in misspelt:
        key = defect["orphan_key"]
        assert key == last[key["kind"], key["record_id"]]
    return len(misspelt)


@pytest.mark.parametrize("first", range(_FIRST_RUNS))
def test_no_orphan_of_a_chained_pair_resolves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, first: int
) -> None:
    """Random misspellings, dangles, deletes and inserts over the typed world,
    then, over its healed output, eight more such runs: `_assert_orphans_hold`
    after each, earlier runs' orphans included."""
    # Every run validates against the one vendored schema, itself valid: the
    # schema's own check is half a run's time.
    monkeypatch.setattr(
        jsonschema.Draft202012Validator, "check_schema", lambda *_args, **_kwargs: None
    )
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", "1")
    pairs = first % 4 == 3
    source = tmp_path / "src"
    source.mkdir()
    if pairs:
        write_typed_pairs_emit(source)
    else:
        write_typed_emit(
            source,
            presentation_id_type=("UUID", "BIGINT", "VARCHAR")[first % 4],
            history_texts={},
        )
    rng = random.Random(first)

    corrupted = run_corrupt(
        source, _random_operations(rng, pairs=pairs), tmp_path / "first", first
    )
    misspelt = _assert_orphans_hold(corrupted, pairs=pairs)
    healed = _healed(source, corrupted, tmp_path / "healed", pairs=pairs)
    for second in range(_SECOND_RUNS):
        out = run_corrupt(
            healed,
            _random_operations(rng, pairs=pairs),
            tmp_path / f"second{second}",
            second,
        )
        misspelt += _assert_orphans_hold(out, pairs=pairs)

    assert misspelt > 0
