"""A history fact whose property a corrupt run dropped: its `value` has no
declared type, and an election over it reads the `history` text instead.

- On the marked bundle every election renders, on both history grains and in a
  drip, NULL where it cannot read the text. The `history-value-uncastable`
  notice's count and, for what `duration` and `bool_parse` read but cannot
  publish, their own notice's add up to the column's NULLs, in each week of a
  drip; both say that the bundle's history holds the value.
- `bool_parse`, `value_map`, a plain `value` and an `elapsed` matched on it take any
  text.
- The same bundle without its mark, and the bundle before the drop, refuse.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

import duckdb
import pytest
from _support.typed_places import execute, run_export
from _support.typed_world import CHANGED_AT, DAY_NS, GADGET_IDS, write_typed_emit

from fabulexa_forge.config.models import SchemaDrift, Target

from .._corrupted_bundles import unmarked_copy, write_drifted_bundle

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

GRAINS = ("history_point", "history_interval")
ONE_SHOT: tuple[tuple[str, ...], ...] = ((),)
TWO_WEEKS = (("--next",), ("--next",))


@dataclass(frozen=True)
class Reading:
    """One column over `value`, the texts it meets and what it shows."""

    prop: str
    column: dict[str, object]
    texts: tuple[str, str, str, str]
    """Each gadget's value from `CHANGED_AT`, `GADGET_IDS` order."""
    created: list[object]
    """What the column shows of the world's values from creation, all week 1 has."""
    changed: list[object]
    """What it shows of `texts`."""
    clean_refusal: str
    """What the refusal says before the drop. Several values are refused and any
    may be the one named, so it names none."""
    unmarked_refusal: str
    """What it says without the mark; it names no value either."""
    uncastable: tuple[int, int] = (0, 0)
    """The NULLs `history-value-uncastable` counts: of `created`, of `changed`."""
    unpublishable: tuple[int, int] = (0, 0)
    """The NULLs the election's own notice counts, likewise."""
    config: dict[str, object] = field(default_factory=dict)
    """Top-level config the column needs."""


def derived(**spec: object) -> dict[str, object]:
    """A `derived` column's mode."""
    return {"derived": spec}


READINGS = {
    "decimal": Reading(
        "price",
        derived(decimal={"from": "value", "as": [10, 2]}),
        ("n/a", "12.345", "1e40", "NaN"),
        [Decimal("1.50"), Decimal("2.50"), Decimal("3.50"), Decimal("4.50")],
        [None, Decimal("12.35"), None, None],
        clean_refusal="",
        unmarked_refusal="source must be an existing DOUBLE column (got VARCHAR)",
        uncastable=(0, 3),
    ),
    "duration": Reading(
        "qty",
        derived(duration={"from": "value", "unit": "days"}),
        ("twelve", str(3 * DAY_NS), str(3 * DAY_NS + 1), str(-DAY_NS)),
        [None, None, None, None],
        [None, 3, None, -1],
        clean_refusal="ns is not a whole number of days",
        unmarked_refusal="requires an integer payload column of nanoseconds"
        " (got VARCHAR)",
        uncastable=(0, 1),
        unpublishable=(4, 1),
    ),
    "bool_parse": Reading(
        "ok",
        derived(
            bool_parse={"from": "value", "texts": {"true": "true", "false": "false"}}
        ),
        ("maybe", "true", "TRUE", "false"),
        [True, False, True, False],
        [None, True, None, False],
        clean_refusal="requires a VARCHAR payload column of two texts (got BOOLEAN)",
        unmarked_refusal="is neither 'true' nor 'false'",
        unpublishable=(0, 2),
    ),
    "date_parse": Reading(
        "due",
        derived(date_parse={"from": "value", "format": "%Y-%m-%d"}),
        ("soon", "2024-02-06", "2024-13-45", "2024-02-08"),
        [date(2024, 1, 5), date(2024, 1, 6), date(2024, 1, 7), date(2024, 1, 8)],
        [None, date(2024, 2, 6), None, date(2024, 2, 8)],
        clean_refusal="source must be an existing VARCHAR column (got DATE)",
        unmarked_refusal="does not match format '%Y-%m-%d'",
        uncastable=(0, 2),
    ),
    "date_ref": Reading(
        "due",
        {"date_ref": {"from": "value", "format": "%Y-%m-%d"}},
        ("soon", "2024-02-06", "2024-13-45", "2024-02-08"),
        [20240105, 20240106, 20240107, 20240108],
        [None, 20240206, None, 20240208],
        clean_refusal="source must be an existing VARCHAR column (got DATE)",
        unmarked_refusal="does not match format '%Y-%m-%d'",
        uncastable=(0, 2),
        config={"date_dimension": {"from": "2024-01-01", "to": "2024-12-31"}},
    ),
    "json_keys": Reading(
        "due",
        derived(json_keys={"from": "value", "round": {"a": 1}}),
        ('{"a": 1.26, "b": 2}', "[1]", '{"a": "x"}', '{"b": 2}'),
        [None, None, None, None],
        ['{"a": 1.3, "b": 2}', None, None, '{"b": 2}'],
        clean_refusal="json_keys requires a VARCHAR JSON column (got DATE)",
        unmarked_refusal="column 'shown' on 'fact': json_keys",
        uncastable=(4, 2),
    ),
    "elapsed": Reading(
        "qty",
        derived(
            elapsed={
                "correlate_on": "record_id",
                "start_source": "sim_time",
                "end_source": "value",
                "other_where": {"property": "qty"},
                "unit": "minutes",
            }
        ),
        ("twelve", str(60 * 10**9), str(120 * 10**9), str(DAY_NS)),
        [5 / 6e10, 6 / 6e10, 7 / 6e10, 8 / 6e10],
        [None, 1.0, 2.0, 1440.0],
        clean_refusal="",
        unmarked_refusal="",
        uncastable=(0, 1),
    ),
    "elapsed_matched_on_value": Reading(
        "qty",
        derived(
            elapsed={
                "correlate_on": "value",
                "start_source": "sim_time",
                "end_source": "sim_time",
                "other_where": {"property": "qty"},
                "unit": "minutes",
            }
        ),
        ("twelve", "5", "17", "18"),
        [0.0, 0.0, 0.0, 0.0],
        [0.0, 14_400.0, 0.0, 0.0],
        clean_refusal="",
        unmarked_refusal="",
    ),
    "value_map": Reading(
        "qty",
        derived(value_map={"from": "value", "map": {"5": "five", "16": "sixteen"}}),
        ("twelve", "16", "17", "18"),
        ["five", None, None, None],
        [None, "sixteen", None, None],
        clean_refusal="",
        unmarked_refusal="",
    ),
    "plain": Reading(
        "qty",
        {"from": "value"},
        ("twelve", "16", "17", "18"),
        ["5", "6", "7", "8"],
        ["twelve", "16", "17", "18"],
        clean_refusal="",
        unmarked_refusal="",
    ),
}
"""An empty refusal: that bundle exports."""


def fact_config(reading: Reading, grain: str) -> str:
    """One history fact with the reading's column `shown`."""
    table = {
        "name": "fact",
        "role": "fact",
        "source": {"grain": grain, "kind": "gadget", "property": reading.prop},
        "key": ["id", "at"],
        "columns": [
            {"name": "id", "from": "record_id"},
            {"name": "at", "from": "sim_time"},
            {"name": "shown", **reading.column},
        ],
    }
    return json.dumps(
        {
            "title": "Test export",
            "mode": "dimensional",
            "incremental": {"period": "week"},
            "dimensional": {"tables": [table]},
            **reading.config,
        }
    )


def write_dropped(root: Path, reading: Reading) -> Path:
    """The typed world after `corrupt` dropped the reading's property column, the
    reading's texts in its `history`; the world itself stays at `root / "clean"`."""
    clean = root / "clean"
    clean.mkdir()
    write_typed_emit(clean, presentation_id_type=None, history_texts={})
    drop = SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__gadget"),
        drop=[f"prop__{reading.prop}"],
    )
    bundle = write_drifted_bundle(clean, drop, root / "dropped")
    execute(
        bundle,
        *(
            f"UPDATE history SET value = '{text}' WHERE record_id = '{gadget}'"
            f" AND property = '{reading.prop}' AND sim_time = {CHANGED_AT}"
            for gadget, text in zip(GADGET_IDS, reading.texts, strict=True)
        ),
    )
    return bundle


def shown(out: Path) -> list[object]:
    """The delivered `shown` column, by instant then gadget."""
    with duckdb.connect(str(out), read_only=True) as conn:
        rows = conn.execute('SELECT shown FROM fact ORDER BY "at", id').fetchall()
    return [value for (value,) in rows]


def counted(err: str, words: str, holds: str) -> list[int]:
    """The counts of the `shown` notices whose text matches `words`, each naming
    the bundle's history as what `holds` the value: no log or stream shows it."""
    pattern = rf"notice: table 'fact' column 'shown': (\d+) {words}.*NULL\. (.+)"
    found = re.findall(pattern, err)
    assert {place for _, place in found} <= {f"The bundle's history holds the {holds}"}
    return [int(count) for count, _ in found]


@pytest.mark.parametrize("grain", GRAINS)
@pytest.mark.parametrize("runs", [ONE_SHOT, TWO_WEEKS], ids=["one-shot", "drip"])
@pytest.mark.parametrize("reading", READINGS.values(), ids=READINGS.keys())
def test_marked_bundle_renders_and_counts_its_nulls(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    reading: Reading,
    runs: Sequence[tuple[str, ...]],
    grain: str,
) -> None:
    """The column shows what each text reads as; every run counts the NULLs of
    its horizon once, the drip's first week those from creation alone."""
    bundle = write_dropped(tmp_path, reading)
    out = tmp_path / "out"

    length = "nanoseconds" if "duration" in str(reading.column) else "text"
    counts: list[tuple[list[int], list[int]]] = []
    for flags in runs:
        capsys.readouterr()
        assert run_export(bundle, fact_config(reading, grain), out, *flags) == 0
        err = capsys.readouterr().err
        uncastable = r"reconstructed value\(s\) of gadget\.\w+ are not a"
        unpublishable = r"value\(s\) of gadget\.\w+ are (?:not a|neither)"
        counts.append(
            (counted(err, uncastable, "text"), counted(err, unpublishable, length))
        )

    assert shown(out) == [*reading.created, *reading.changed]
    both = (reading.uncastable, reading.unpublishable)
    whole = tuple([sum(nulls)] if any(nulls) else [] for nulls in both)
    first_week = tuple([created] if created else [] for created, _ in both)
    assert counts == ([whole] if runs == ONE_SHOT else [first_week, whole])


@pytest.mark.parametrize("grain", GRAINS)
@pytest.mark.parametrize("reading", READINGS.values(), ids=READINGS.keys())
def test_other_bundles_refuse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], reading: Reading, grain: str
) -> None:
    """Without the mark, and before the drop, the election's own refusal stands."""
    dropped = write_dropped(tmp_path, reading)
    config = fact_config(reading, grain)
    refusals = {
        unmarked_copy(dropped): reading.unmarked_refusal,
        tmp_path / "clean": reading.clean_refusal,
    }

    for bundle, refusal in refusals.items():
        capsys.readouterr()
        code = run_export(bundle, config, tmp_path / f"{bundle.name}_out")

        assert code == (1 if refusal else 0)
        assert refusal in capsys.readouterr().err
