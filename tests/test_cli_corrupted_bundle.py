"""The CLI on a bundle `corrupt` marked: the real-emit check's synthetic evidence.

Spec decision 15: `fabulexa-forge export` (dimensional, source, base) and
`fabulexa-forge stream`, driven through the CLI's real entry point (`main`),
on the spanning fixture's units-drop bundle (`records__courier`'s
`prop__capacity__units` dropped) and author-rename bundle
(`records__courier`'s `prop__name` renamed). On the marked bundle each verb
exits 0 and prints the exact `notice: ...` lines on stderr, each exactly once
(decision 10: `stream` runs its eager pass twice and still prints each of its
two distinct notices once). On the same bundle with the marker removed each
verb exits 1 with today's error line, probed against the sprint's start
commit.

The source config is hand-written (decision 17: the source proposal names no
column); the others are hand-written for the same exact, readable lines.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from _support.spanning import write_spanning

from exporters._corrupted_bundles import (
    SPANNING_DRIFTS,
    unmarked_copy,
    write_drifted_bundle,
)
from fabulexa_forge.cli import main

if TYPE_CHECKING:
    from pathlib import Path

_UNITS = "courier_capacity_units_dropped"
_NAME = "courier_name_renamed"

_VANISHED: dict[str, tuple[str, str]] = {
    _UNITS: ("prop__capacity__units", "capacity__units"),
    _NAME: ("prop__name", "name"),
}
"""Per drifted bundle: (the `records__courier` column it removed, that column
less `prop__`)."""

_NOTICE_LINE = (
    "notice: table 'records__courier': column '{column}' is named by {site} but"
    " is absent from this corrupted bundle (base.json carries forge_corruption:"
    " a corrupt run dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice message, verbatim, with the CLI sink's prefix."""

_ABSENT_CLAUSE = "is absent from this corrupted bundle"

_OMITTED = "omitted from the output"
_NO_UPDATE = "it contributes no update"
_NO_ROW = "the predicate matches no row"
_ENTRY_DROPPED = "the entry is dropped; the rest of the map applies"

# ---------------------------------------------------------------------------
# Configs (`{column}` = the vanished column, `{bare}` = it less `prop__`)
# ---------------------------------------------------------------------------

_CONFIGS: dict[str, str] = {
    "dimensional": """
title: Test export
mode: dimensional
dimensional:
  tables:
    - name: dim_courier
      role: dim
      scd: type1
      source: {{grain: records, kind: courier}}
      key: [courier_id]
      columns:
        - {{name: courier_id, from: record_id}}
        - {{name: vanished, from: {column}}}
""",
    "source": """
title: Test export
mode: source
source:
  tables:
    - name: courier_state
      kind: courier
      columns: [created_sim_time, {column}]
  events:
    name: log
    sources:
      - kind: courier
        only: [{bare}]
""",
    "base": """
title: Test export
mode: base
base:
  rename:
    - table: records__courier
      columns: {{{column}: vanished}}
""",
    "stream": """
content: state-changes
streams:
  - name: couriers
    kind: courier
    properties: [capacity__allocated, {bare}]
  - name: absent_couriers
    kind: courier
    properties: [capacity__allocated]
    where: {{{column}: x}}
""",
}
"""Per verb (`stream`, or the export mode): a config naming the vanished
column; the stream's second stream draws a second, distinct notice from its
`where`."""

_TOPICS = ["couriers", "absent_couriers"]
"""The stream config's topics, in the order their counts print."""

_VERBS = list(_CONFIGS)

_EXPECTED_NOTICES: dict[str, list[tuple[str, str, str]]] = {
    "dimensional": [
        ("{column}", "output table 'dim_courier' column 'vanished' (from)", _OMITTED)
    ],
    "source": [
        ("{column}", "table 'courier_state' (columns)", _OMITTED),
        ("{bare}", "events source #1 (only)", _NO_UPDATE),
    ],
    "base": [
        (
            "{column}",
            "base rename for table 'records__courier' (columns)",
            _ENTRY_DROPPED,
        )
    ],
    "stream": [
        ("{bare}", "stream 'couriers' (properties)", _OMITTED),
        ("{column}", "stream 'absent_couriers' (where)", _NO_ROW),
    ],
}
"""Per verb, in stderr order: (the column as the config spells it, site,
result) of each `column-absent-from-corrupted-bundle` notice."""

_TODAYS_ERRORS: dict[str, str] = {
    "dimensional": "ERROR: column '{column}' not found on source of table 'dim_courier'",
    "source": "ERROR: table 'courier_state': '{column}' not a column of its source",
    "base": (
        "ERROR: table 'records__courier': column '{column}' is not a state-at or"
        " key column identity this emit produces"
    ),
    "stream": (
        "ERROR: stream 'couriers': property '{bare}' has no {column} column on"
        " kind 'courier'"
    ),
}
"""Per verb: today's stderr error line on the unmarked copy (identical on the
sprint's start commit, a59699f)."""

# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundles(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Each marked bundle by name, and its unmarked copy as `<name>-unmarked`."""
    root = tmp_path_factory.mktemp("cli_corrupted_bundles")
    clean = root / "clean"
    clean.mkdir()
    write_spanning(clean, None)
    built: dict[str, Path] = {}
    for name in _VANISHED:
        marked = write_drifted_bundle(clean, SPANNING_DRIFTS[name], root / name)
        built[name] = marked
        built[f"{name}-unmarked"] = unmarked_copy(marked)
    return built


def _run_cli(verb: str, bundle_name: str, bundle: Path, tmp_path: Path) -> int:
    """Run the verb's config for `bundle_name` through `main` against `bundle`.

    Args:
        verb: `stream`, or an export mode.
        bundle_name: The drifted bundle whose vanished column the config names.
        bundle: The bundle directory to read (marked or unmarked).
        tmp_path: A fresh directory for the config and any export output.

    Returns:
        The CLI's exit code.
    """
    column, bare = _VANISHED[bundle_name]
    config = tmp_path / "config.yaml"
    config.write_text(_CONFIGS[verb].format(column=column, bare=bare), encoding="utf-8")
    if verb == "stream":
        return main(
            ["stream", str(bundle), str(config), "--fmt", "jsonl", "--sink", "stdout"]
        )
    out = tmp_path / "out"
    out.mkdir()
    return main(["export", str(bundle), str(config), str(out), "--fmt", "csv"])


def _expected_lines(verb: str, bundle_name: str) -> list[str]:
    """The verb's pinned `column-absent-from-corrupted-bundle` stderr lines.

    Args:
        verb: `stream`, or an export mode.
        bundle_name: The drifted bundle.

    Returns:
        The lines, in stderr order.
    """
    column, bare = _VANISHED[bundle_name]
    return [
        _NOTICE_LINE.format(
            column=spelt.format(column=column, bare=bare), site=site, result=result
        )
        for spelt, site, result in _EXPECTED_NOTICES[verb]
    ]


# ---------------------------------------------------------------------------
# Marked: exit 0, each notice line exactly once
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("verb", _VERBS)
@pytest.mark.parametrize("bundle_name", list(_VANISHED))
def test_marked_bundle_exits_zero_with_each_notice_once(
    verb: str,
    bundle_name: str,
    bundles: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Exit 0; stderr is notices only (and a stdout stream's per-topic counts);
    the column-absent lines are exactly the pinned ones, in order, each printed
    once."""
    rc = _run_cli(verb, bundle_name, bundles[bundle_name], tmp_path)
    lines = capsys.readouterr().err.splitlines()

    assert rc == 0, lines
    if verb == "stream":
        lines, counts = lines[: -len(_TOPICS)], lines[-len(_TOPICS) :]
        assert [line.split(":")[0].strip() for line in counts] == _TOPICS
    assert all(line.startswith("notice: ") for line in lines), lines
    expected = _expected_lines(verb, bundle_name)
    assert [line for line in lines if _ABSENT_CLAUSE in line] == expected
    for line in expected:
        assert lines.count(line) == 1, line


@pytest.mark.parametrize("bundle_name", list(_VANISHED))
def test_stream_prints_each_eager_pass_notice_once(
    bundle_name: str,
    bundles: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Decision 10: `stream` runs its eager pass for the head and again for the
    render, yet stderr carries each of its two distinct notices once, then
    the per-topic counts; no after-image carries the vanished property."""
    rc = _run_cli("stream", bundle_name, bundles[bundle_name], tmp_path)
    captured = capsys.readouterr()

    assert rc == 0, captured.err
    events = [json.loads(line) for line in captured.out.splitlines()]
    assert events
    assert captured.err.splitlines() == [
        *_expected_lines("stream", bundle_name),
        f"  couriers: {len(events)} events",
        "  absent_couriers: 0 events",
    ]
    _, bare = _VANISHED[bundle_name]
    assert all(bare not in event["after"] for event in events)


# ---------------------------------------------------------------------------
# Unmarked: exit 1 with today's error line
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("verb", _VERBS)
@pytest.mark.parametrize("bundle_name", list(_VANISHED))
def test_unmarked_copy_exits_one_with_todays_error(
    verb: str,
    bundle_name: str,
    bundles: dict[str, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The same config on the bundle less its marker exits 1, stderr ending in
    today's error line, with no column-absent notice."""
    rc = _run_cli(verb, bundle_name, bundles[f"{bundle_name}-unmarked"], tmp_path)
    lines = capsys.readouterr().err.splitlines()

    column, bare = _VANISHED[bundle_name]
    assert rc == 1
    assert lines[-1] == _TODAYS_ERRORS[verb].format(column=column, bare=bare)
    assert not [line for line in lines if _ABSENT_CLAUSE in line]
