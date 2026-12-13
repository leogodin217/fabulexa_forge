"""The bed world's duplicated-team bundles, their physically reversed twins,
and the repeated multi-threaded exports that compare them byte for byte.

The recipe bed world (`build_recipe_emit`) corrupted two ways (`run_corrupt`):
`exact` copies `records__team` `t001` exactly; `typo` copies it with a `typo`
on the copy's `prop__name`. Each bundle's `<name>_reversed` twin is the same
bundle with every `records__*` table's rows rewritten in reverse physical
order -- the same data, so any total render order exports it to the same
bytes.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import duckdb
from recipes._recipe_fixture import build_recipe_emit

from _support.corrupt_runs import copy_record, run_corrupt

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    import pytest

DUPLICATED_TEAM = "t001"
"""The team record every copy-order bundle duplicates."""

EXPORT_THREADS = 4
"""The emit connection's DuckDB thread count for every compared export."""

EXPORT_RUNS = 2
"""How many times each bundle is exported."""

_SEED = 7

_THREADS_ENV = "FABULEXA_FORGE_DUCKDB_THREADS"


def typo_record(table: str, record_id: str, column: str) -> dict[str, object]:
    """A duplicate_rows operation copying `record_id`'s one row of `table`,
    the copy's `column` mutated by a `typo`."""
    return {
        "kind": "duplicate_rows",
        "target": {
            "table": table,
            "where": {"record_id": record_id},
            "columns": [column],
        },
        "amount": {"count": 1},
        "mutation": {"kind": "typo"},
    }


COPY_BUNDLES: Mapping[str, tuple[dict[str, object], ...]] = {
    "exact": (copy_record("records__team", DUPLICATED_TEAM),),
    "typo": (typo_record("records__team", DUPLICATED_TEAM, "prop__name"),),
}
"""Bundle name -> the corrupt operations run over the clean bed world."""


def reversed_name(name: str) -> str:
    """The name of bundle `name`'s physically reversed twin."""
    return f"{name}_reversed"


def records_tables(bundle: Path) -> list[str]:
    """Every `records__*` table of `bundle`'s run.duckdb, by name."""
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        rows = conn.execute(
            "SELECT table_name FROM duckdb_tables()"
            " WHERE starts_with(table_name, 'records__') ORDER BY table_name"
        ).fetchall()
    return [str(name) for (name,) in rows]


def physical_rows(bundle: Path, table: str) -> list[tuple[object, ...]]:
    """`table`'s rows of `bundle` in physical (rowid) order."""
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        return conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()


def write_reversed_twin(bundle: Path, twin: Path, tables: Sequence[str]) -> Path:
    """Copy `bundle` to `twin` (must not exist) and rewrite each of its
    `tables` with its rows in reverse physical order.

    Returns:
        `twin`.
    """
    shutil.copytree(bundle, twin)
    with duckdb.connect(str(twin / "run.duckdb")) as conn:
        conn.execute("SET threads = 1")
        for table in tables:
            conn.execute(
                'CREATE TEMP TABLE "_reversed" AS'
                f' SELECT * FROM "{table}" ORDER BY rowid DESC'
            )
            conn.execute(f'DELETE FROM "{table}"')
            conn.execute(f'INSERT INTO "{table}" SELECT * FROM "_reversed"')
            conn.execute('DROP TABLE "_reversed"')
        conn.execute("CHECKPOINT")
    return twin


def write_copy_order_bundles(root: Path) -> dict[str, Path]:
    """The clean bed world under `root / "clean"`, each `COPY_BUNDLES` bundle
    under `root / <name>` and its reversed twin under
    `root / reversed_name(<name>)`.

    Args:
        root: An existing, empty directory.

    Returns:
        Bundle name -> directory: `clean`, each `COPY_BUNDLES` name and each
        twin.
    """
    clean = root / "clean"
    build_recipe_emit(clean)
    bundles = {"clean": clean}
    for name, operations in COPY_BUNDLES.items():
        bundles[name] = run_corrupt(clean, operations, root / name, _SEED)
        twin = root / reversed_name(name)
        bundles[reversed_name(name)] = write_reversed_twin(
            bundles[name], twin, records_tables(bundles[name])
        )
    return bundles


def output_bytes(out: Path) -> dict[str, bytes]:
    """Every file under `out`, by its POSIX path relative to `out` -> its
    bytes."""
    return {
        path.relative_to(out).as_posix(): path.read_bytes()
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }


def export_runs(
    bundle: Path,
    export: Callable[[Path, Path], None],
    out_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, bytes]]:
    """Export `bundle` `EXPORT_RUNS` times on `EXPORT_THREADS`-thread emit
    connections, each into a fresh directory under `out_root`.

    Args:
        bundle: The bundle to export.
        export: Writes one export of its first argument (the bundle) into its
            second (a fresh output directory).
        out_root: An existing directory, distinct per bundle.
        monkeypatch: Sets the reader's thread cap for the exports.

    Returns:
        Each run's `output_bytes`, run order.
    """
    monkeypatch.setenv(_THREADS_ENV, str(EXPORT_THREADS))
    runs = []
    for run in range(EXPORT_RUNS):
        out = out_root / f"run{run}"
        out.mkdir(parents=True)
        export(bundle, out)
        runs.append(output_bytes(out))
    return runs


def copy_order_differences(
    bundles: Mapping[str, Path],
    name: str,
    export: Callable[[Path, Path], None],
    out_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> set[str]:
    """Export bundle `name` and its reversed twin `EXPORT_RUNS` times each
    (`export_runs`); the output files any run writes differently from the
    bundle's first run.

    Args:
        bundles: `write_copy_order_bundles`' answer.
        name: A `COPY_BUNDLES` name.
        export: As `export_runs`.
        out_root: An existing directory; each bundle's runs go under
            `out_root / <bundle name>`.
        monkeypatch: As `export_runs`.

    Returns:
        Relative output paths differing (or present in only some runs);
        empty when every run of both bundles is byte-identical.
    """
    runs = [
        run
        for bundle in (name, reversed_name(name))
        for run in export_runs(bundles[bundle], export, out_root / bundle, monkeypatch)
    ]
    first = runs[0]
    return {
        path
        for run in runs
        for path in first.keys() | run.keys()
        if first.get(path) != run.get(path)
    }
