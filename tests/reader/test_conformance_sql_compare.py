"""Tests for validate's SQL-side comparisons and the state it keeps.

C6 compares a history value to its records cell in SQL for every type SQL
renders as the codec does, and C17 compares a reference's index in SQL where
the target's `record_index` is BIGINT; only the rows that may fail reach the
codec, so every verdict and message is the codec's. Each is judged against the
same check with every row left to the codec. The catalog snapshot lives for
one run and C1's validator is built once per process: both are held to their
bound over many runs.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import duckdb
import jsonschema
import pytest
from _support.emit_rows import history_row, structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader import _schema, conformance, open_emit
from fabulexa_forge.reader.conformance import (
    _c6_may_fail,
    _sql_csv_text,
    run_check,
    to_csv_text,
    validate,
)
from fabulexa_forge.reader.emit import Emit

from .test_conformance_data import _THINGS, _write_emptied_world

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from fabulexa_forge.reader.conformance import CheckResult

# ---------------------------------------------------------------------------
# A world with one tracked property of each round-trippable type
# ---------------------------------------------------------------------------

_PROPERTIES: dict[str, str] = {
    "count": "BIGINT",
    "ratio": "DOUBLE",
    "flag": "BOOLEAN",
    "label": "VARCHAR",
}
"""Tracked property -> its DuckDB type."""

_CELLS: dict[str, dict[str, object]] = {
    "t00": {"count": 1, "ratio": 1.5, "flag": True, "label": "b"},
    "t01": {"count": -7, "ratio": 0.1, "flag": False, "label": "it's é"},
}
"""Record -> its tracked cells."""

_MISMATCHED: dict[str, str] = {
    "count": "01",
    "ratio": "1.50",
    "flag": "True",
    "label": "B",
}
"""Property -> a history value for t00 each codec reads as other than its cell."""


def _write_typed_world(dest: Path, history: Mapping[str, str]) -> Path:
    """Write a world of two things, each tracking one property of every
    round-trippable type; t00's genesis history reads `history` where it names
    a property, the codec's text of its cell elsewhere."""
    history_rows = [
        history_row(
            "thing",
            record_id,
            prop,
            0,
            history.get(prop, to_csv_text(cells[prop], _PROPERTIES[prop]))
            if record_id == "t00"
            else to_csv_text(cells[prop], _PROPERTIES[prop]),
        )
        for record_id, cells in _CELLS.items()
        for prop in _PROPERTIES
    ]
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="thing",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=tuple(
                    prop_column(
                        f"prop__{prop}",
                        duckdb_type,
                        history_tracked=True,
                        temporal_class="tracked",
                    )
                    for prop, duckdb_type in _PROPERTIES.items()
                ),
            ),
        ),
        rows={
            "history": history_rows,
            "records__thing": [
                {
                    **structural_row(record_id, i, 0, 0, "listed", None),
                    **{f"prop__{prop}": value for prop, value in cells.items()},
                }
                for i, (record_id, cells) in enumerate(_CELLS.items())
            ],
        },
    )
    return dest


def _run(emit_dir: Path, check_id: str) -> CheckResult:
    """`check_id`'s result on the emit at `emit_dir`."""
    with open_emit(emit_dir) as emit:
        return run_check(emit, check_id)


def _run_codec_only(
    emit_dir: Path, check_id: str, monkeypatch: pytest.MonkeyPatch
) -> CheckResult:
    """`check_id`'s result with every row left to the codec, as before the SQL
    comparison."""
    with monkeypatch.context() as patch:
        patch.setattr(conformance, "_c6_may_fail", lambda *_: "TRUE")
        patch.setattr(conformance, "_c17_may_fail", lambda *_: "TRUE")
        return _run(emit_dir, check_id)


# ---------------------------------------------------------------------------
# SQL's text of a cell
# ---------------------------------------------------------------------------

_SQL_RENDERED: list[tuple[str, object]] = [
    ("BIGINT", 0),
    ("BIGINT", -1),
    ("BIGINT", 2**63 - 1),
    ("BIGINT", -(2**63)),
    ("BOOLEAN", True),
    ("BOOLEAN", False),
    ("VARCHAR", ""),
    ("VARCHAR", "a b"),
    ("VARCHAR", "it's é ∑"),
    (" bigint ", 42),
]


@pytest.mark.parametrize(("duckdb_type", "value"), _SQL_RENDERED)
def test_sql_text_is_the_codecs(duckdb_type: str, value: object) -> None:
    """For every type SQL renders, its text of a cell is `to_csv_text`'s."""
    expr = _sql_csv_text("c", duckdb_type)
    assert expr is not None
    with duckdb.connect() as conn:
        row = conn.execute(
            f"SELECT {expr} FROM (SELECT CAST(? AS {duckdb_type.strip()}) AS c)",
            (value,),
        ).fetchone()
    assert row is not None
    assert row[0] == to_csv_text(value, duckdb_type)


@pytest.mark.parametrize("duckdb_type", ["DOUBLE", "double", "INTEGER", "BLOB"])
def test_double_and_other_types_are_left_to_the_codec(duckdb_type: str) -> None:
    """DOUBLE's text is the codec's `repr` alone: SQL renders none, and C6 keeps
    every row of such a cell for the codec."""
    assert _sql_csv_text("c", duckdb_type) is None
    assert _c6_may_fail("c", duckdb_type, "VARCHAR") == "TRUE"


def test_history_value_of_another_type_is_left_to_the_codec() -> None:
    """A history.value that is not VARCHAR (a C4 failure) is compared by the
    codec, never cast by SQL."""
    assert _c6_may_fail("c", "BIGINT", "BIGINT") == "TRUE"
    assert _c6_may_fail("c", "BIGINT", "VARCHAR") != "TRUE"


# ---------------------------------------------------------------------------
# C6 on every type
# ---------------------------------------------------------------------------


def test_c6_passes_on_every_type(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Agreeing history on every type passes C6, as it does with every row
    left to the codec."""
    emit_dir = _write_typed_world(tmp_path, {})
    result = _run(emit_dir, "C6")
    assert result.passed is True, result.messages
    assert result.skips == ()
    assert result == _run_codec_only(emit_dir, "C6", monkeypatch)


@pytest.mark.nonconformant_emit(
    checks={"C6"}, reason="t00's history disagrees with each of its cells"
)
def test_c6_failing_rows_keep_the_codecs_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mismatch on each type, the DOUBLE's included, fails C6 with the
    codec's message, the same messages in the same order as with every row
    left to the codec."""
    emit_dir = _write_typed_world(tmp_path, _MISMATCHED)
    result = _run(emit_dir, "C6")
    expected = {
        "count": "'01' != encoded='1'",
        "ratio": "'1.50' != encoded='1.5'",
        "flag": "'True' != encoded='true'",
        "label": "'B' != encoded='b'",
    }
    assert sorted(result.messages) == sorted(
        f"C6: round-trip mismatch for (fork_path='trunk', kind='thing', "
        f"record_id='t00', property={prop!r}): history.value={text}"
        for prop, text in expected.items()
    )
    assert result == _run_codec_only(emit_dir, "C6", monkeypatch)


@pytest.mark.nonconformant_emit(checks={"C6"}, reason="t00's label disagrees in case")
def test_c6_compares_bytes_under_a_collation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cell whose column collates NOCASE, which the catalog still reports as
    VARCHAR, fails C6 on a history value differing only in case, as it does
    with every row left to the codec."""
    emit_dir = _write_typed_world(tmp_path, {"label": "B"})
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute(
            "ALTER TABLE records__thing ALTER prop__label TYPE VARCHAR COLLATE nocase"
        )
    result = _run(emit_dir, "C6")
    assert result.messages == (
        "C6: round-trip mismatch for (fork_path='trunk', kind='thing', "
        "record_id='t00', property='label'): history.value='B' != encoded='b'",
    )
    assert result == _run_codec_only(emit_dir, "C6", monkeypatch)


@pytest.mark.nonconformant_emit(
    checks={"C6"}, reason="the cells are emptied and their history is not"
)
def test_c6_null_tests_escape_the_pushdown_bug(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C6 keeps DuckDB's filter pushdown; on a column emptied by UPDATE, where
    a pushed-down NULL test answers wrongly, its SQL filter still keeps every
    emptied cell for the codec, which names each of them."""
    emit_dir = _write_emptied_world(tmp_path, history_emptied=False)
    count = "SELECT count(*) FROM records__thing WHERE prop__level IS NULL"
    with open_emit(emit_dir) as emit:
        assert emit.query(count, ())[0][0] != _THINGS
    result = _run(emit_dir, "C6")
    assert len(result.messages) == _THINGS
    assert result == _run_codec_only(emit_dir, "C6", monkeypatch)


# ---------------------------------------------------------------------------
# C6 and C17 on the spanning fixture and its variants
# ---------------------------------------------------------------------------

_SPANNING_JUDGED: list[tuple[str, str]] = [
    ("spanning", "C6"),
    ("spanning", "C17"),
    ("c6_any_kind_history_mismatch", "C6"),
    ("c6_fixed_history_mismatch", "C6"),
    ("c17_fixed_reference_unresolved", "C17"),
    ("c17_ref_index_mismatch", "C17"),
]


@pytest.mark.parametrize(("name", "check_id"), _SPANNING_JUDGED)
def test_spanning_verdicts_are_the_codecs(
    name: str,
    check_id: str,
    base_fixtures: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On the spanning fixture and its C6 and C17 variants, each check's result
    is the one it gives with every row left to the codec."""
    emit_dir = base_fixtures[name]
    result = _run(emit_dir, check_id)
    assert result.passed is (name == "spanning"), result.messages
    assert result == _run_codec_only(emit_dir, check_id, monkeypatch)


@pytest.mark.parametrize("index_type", ["INTEGER", "VARCHAR"])
def test_c17_index_of_another_type_is_left_to_the_codec(
    index_type: str,
    tmp_path: Path,
    base_fixtures: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Where the target's record_index is not BIGINT, C17 keeps every row of a
    reference with a ref_index sibling for the codec, whose message it gives."""
    emit_dir = tmp_path / "emit"
    shutil.copytree(base_fixtures["c17_ref_index_mismatch"], emit_dir)
    with duckdb.connect(str(emit_dir / "run.duckdb")) as conn:
        conn.execute(f"ALTER TABLE records__ward ALTER record_index TYPE {index_type}")
    filters: list[str] = []
    may_fail = conformance._c17_may_fail

    def recording(emit: Emit, target_name: str, ref_index: str | None) -> str:
        predicate = may_fail(emit, target_name, ref_index)
        if target_name == "records__ward" and ref_index is not None:
            filters.append(predicate)
        return predicate

    with monkeypatch.context() as patch:
        patch.setattr(conformance, "_c17_may_fail", recording)
        result = _run(emit_dir, "C17")
    assert filters
    assert set(filters) == {"TRUE"}
    assert any(
        "table 'records__patient' column 'prop__ward' record_id 'a02': "
        "ref_index__ward is 1" in message
        for message in result.messages
    )
    assert result == _run_codec_only(emit_dir, "C17", monkeypatch)


# ---------------------------------------------------------------------------
# What a run keeps
# ---------------------------------------------------------------------------


def test_validate_reads_the_catalog_once(
    base_fixtures: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A validate reads the catalog in two queries, however many checks probe
    it, and holds no snapshot once it returns."""
    statements: list[str] = []
    query = Emit.query

    def counting(
        self: Emit, sql: str, parameters: tuple[object, ...]
    ) -> list[tuple[object, ...]]:
        statements.append(sql)
        return query(self, sql, parameters)

    monkeypatch.setattr(Emit, "query", counting)
    with open_emit(base_fixtures["spanning"]) as emit:
        validate(emit)
    assert sum("information_schema" in sql for sql in statements) == 2
    assert conformance._CATALOG.get() is None


def test_catalog_snapshot_is_bounded_over_many_runs(
    base_fixtures: dict[str, Path],
) -> None:
    """Over many validates and checks of several emits, each run reads its own
    emit's catalog and none is held after it: the snapshot never grows with the
    number of emits or checks."""
    names = ("spanning", "c17_fixed_reference_unresolved", "c6_fixed_history_mismatch")
    verdicts: dict[str, list[frozenset[str]]] = {name: [] for name in names}
    for _ in range(5):
        for name in names:
            with open_emit(base_fixtures[name]) as emit:
                report = validate(emit)
                for check_id in ("C2", "C6", "C17"):
                    run_check(emit, check_id)
                    assert conformance._CATALOG.get() is None
            verdicts[name].append(
                frozenset(r.check for r in report.results if not r.passed)
            )
            assert conformance._CATALOG.get() is None
    assert all(len(set(seen)) == 1 for seen in verdicts.values())


# ---------------------------------------------------------------------------
# C1's validator
# ---------------------------------------------------------------------------


def test_c1_validator_is_built_once_over_many_runs(
    base_fixtures: dict[str, Path],
) -> None:
    """Every C1 run, on every emit, uses the one validator the process built."""
    validator = _schema._vendored_validator()
    for _ in range(20):
        for name in ("spanning", "c6_fixed_history_mismatch"):
            _run(base_fixtures[name], "C1")
            assert _schema._vendored_validator() is validator


@pytest.mark.parametrize(
    "instance",
    [
        {},
        {"base_format_version": "twenty"},
        {"base_format_version": SUPPORTED_BASE_FORMAT_VERSION, "x": []},
    ],
)
def test_cached_validator_reports_jsonschema_validates_error(
    instance: dict[str, object],
) -> None:
    """The cached validator's best match is the error `jsonschema.validate`
    raises."""
    with pytest.raises(jsonschema.ValidationError) as raised:
        jsonschema.validate(instance=instance, schema=_schema._load_vendored_schema())
    error = jsonschema.exceptions.best_match(
        _schema._vendored_validator().iter_errors(instance)
    )
    assert error is not None
    assert error.message == raised.value.message


def test_c1_reports_an_invalid_schema_on_every_run(
    emit_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An invalid vendored schema is C1's failure, not a raise, on every run:
    no validator of it is cached."""
    with monkeypatch.context() as patch:
        patch.setattr(_schema, "_cached_validator", None)
        patch.setattr(_schema, "_load_vendored_schema", lambda: {"type": 12})
        for _ in range(2):
            result = _run(emit_dir, "C1")
            assert result.passed is False
            assert len(result.messages) == 1
            assert result.messages[0].startswith("schema error: ")
            assert _schema._cached_validator is None
