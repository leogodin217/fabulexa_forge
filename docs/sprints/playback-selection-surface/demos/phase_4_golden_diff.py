#!/usr/bin/env python
"""
Demo: the tier-1 golden re-capture is exactly the named additions.

For every file under `tests/playback/golden/`, reads the baseline's text
(`git show <BASELINE_SHA>:<path>`) and the tree's, removes exactly the phase-4
named additions from the tree's text, and requires the rest to equal the
baseline byte for byte, line for line and row for row (Sprint decision 5):

- event lines: the typed `join_index` (between `presentation_id` and
  `event_sim_time`; null exactly on record events); a record `after`'s
  `record_index`, `origin`, `origin_number` (right after `record_id` /
  `presentation_id`, in that order) and each `ref_kind__<p>` (right after
  `prop__<p>`); a membership `after`'s `join_index` (right after `record_id`,
  equal to the typed field's decimal string);
- record tables: the three identity columns (right after `deactivated_at`);
  membership tables: `join_index` (right after `joined_sim_time`);
- `instance_restricted` snapshot tables equal the baseline's rows filtered to
  the case's restricted ids, in baseline order;
- no file is added or removed.

Prints, per named addition, the count of lines it touched. Then runs the
comparison once more against in-memory copies, each with one change that is
not a named addition (a changed value, a moved addition, a swapped row order),
and requires every one to fail (the mutants). Exit 0 only if every file passes
and every mutant is killed.

`--golden-root PATH` compares a copy of the golden tree instead of the
committed one (a mutant check on a real file copy must exit non-zero).

Sprint: playback-selection-surface
Phase: 4

Run from the worktree root:
    uv run python docs/sprints/playback-selection-surface/demos/
        phase_4_golden_diff.py
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests"))

from playback._golden_cases import (  # noqa: E402
    EVENTS_FILE,
    FIXTURES,
    INSTANCE_RESTRICTED,
)

BASELINE_SHA = "b1d2c77"
"""The sprint's base commit: the goldens before the phase-4 re-capture."""

GOLDEN_REL = "tests/playback/golden"
"""The golden tree, relative to the repository root."""

EVENT_KEYS = (
    "seq",
    "op",
    "atom",
    "record_id",
    "presentation_id",
    "join_index",
    "event_sim_time",
    "ts",
    "after",
)
"""The re-captured event line's key order: PlaybackEvent's fields."""

IDENTITY_SURFACES = ("record_index", "origin", "origin_number")
"""The identity surfaces phase 4 publishes by default, in contract order."""

REF_KIND = "ref_kind__"
PROP = "prop__"
JOIN_INDEX = "join_index"

ADDITIONS = (
    "event: typed join_index",
    "record after: record_index, origin, origin_number",
    "record after: ref_kind__<p>",
    "membership after: join_index",
    "record table: record_index, origin, origin_number",
    "membership table: join_index",
    "instance_restricted table: baseline filtered",
)
"""Each named addition, as the per-addition count reports it (lines touched;
the instance_restricted entry counts the baseline rows filtered out)."""


class Mismatch(Exception):
    """One file departs from its baseline by more than the named additions."""


@dataclass
class Report:
    """The comparison's outcome: per-addition touched-line counts, failures."""

    touched: Counter[str] = field(default_factory=Counter)
    failures: list[str] = field(default_factory=list)


def _dumps(value: object) -> str:
    """The goldens' canonical JSON rendering (compact separators)."""
    return json.dumps(value, separators=(",", ":"))


def _parse_line(line: str) -> object:
    """Parse one golden line, requiring it to be in the canonical rendering,
    so removing keys and re-rendering cannot hide any other difference."""
    value: object = json.loads(line)
    if _dumps(value) != line:
        raise Mismatch(f"line is not canonically rendered: {line}")
    return value


def _expect(condition: bool, message: str) -> None:
    """Raise Mismatch with message unless condition holds."""
    if not condition:
        raise Mismatch(message)


def _strip_record_after(after: dict[str, object], report: Report) -> None:
    """Remove a record after-image's named additions in place, asserting their
    places: the identity triple right after record_id / presentation_id, each
    ref_kind__<p> right after prop__<p>."""
    keys = list(after)
    lead = 2 if keys[1:2] == ["presentation_id"] else 1
    _expect(
        tuple(keys[lead : lead + 3]) == IDENTITY_SURFACES,
        f"record after: identity surfaces not after the identity lead: {keys}",
    )
    for name in IDENTITY_SURFACES:
        del after[name]
    report.touched[ADDITIONS[1]] += 1
    ref_kinds = [key for key in keys if key.startswith(REF_KIND)]
    for name in ref_kinds:
        position = keys.index(name)
        _expect(
            keys[position - 1] == PROP + name[len(REF_KIND) :],
            f"record after: {name} does not follow its prop__: {keys}",
        )
        del after[name]
    if ref_kinds:
        report.touched[ADDITIONS[2]] += 1


def _strip_membership_after(
    after: dict[str, object], join_index: object, report: Report
) -> None:
    """Remove a membership after-image's join_index in place, asserting it
    follows record_id and equals the typed join_index's decimal string."""
    keys = list(after)
    _expect(keys[1:2] == [JOIN_INDEX], f"membership after: join_index place: {keys}")
    _expect(
        isinstance(join_index, int) and after[JOIN_INDEX] == str(join_index),
        f"membership after: join_index {after[JOIN_INDEX]!r} != typed {join_index!r}",
    )
    del after[JOIN_INDEX]
    report.touched[ADDITIONS[3]] += 1


def strip_event_line(line: str, report: Report) -> str:
    """One re-captured event line with every named addition removed."""
    event = _parse_line(line)
    assert isinstance(event, dict)
    _expect(tuple(event) == EVENT_KEYS, f"event keys: {list(event)}")
    join_index = event.pop(JOIN_INDEX)
    report.touched[ADDITIONS[0]] += 1
    after = event["after"]
    if "kind" in event["atom"]:
        _expect(join_index is None, f"record event join_index {join_index!r}")
        if after is not None:
            _strip_record_after(after, report)
    else:
        _expect(after is not None, "membership event after is None")
        _strip_membership_after(after, join_index, report)
    return _dumps(event)


def _strip_columns(
    lines: list[str], names: tuple[str, ...], after_column: str
) -> list[str]:
    """A table's lines with the named columns removed from the header and
    every row, asserting they sit consecutively right after after_column."""
    header = _parse_line(lines[0])
    assert isinstance(header, list)
    column_names = [pair[0] for pair in header]
    start = column_names.index(after_column) + 1
    _expect(
        tuple(column_names[start : start + len(names)]) == names,
        f"table: {names} not right after {after_column}: {column_names}",
    )
    kept = [i for i in range(len(column_names)) if not start <= i < start + len(names)]
    stripped = []
    for line in lines:
        row = _parse_line(line)
        assert isinstance(row, list)
        stripped.append(_dumps([row[i] for i in kept]))
    return stripped


@dataclass(frozen=True)
class Restriction:
    """An instance_restricted case's restricted ids, by table file infix."""

    record_infix: str
    record_ids: frozenset[str]
    membership_infix: str
    owner_ids: frozenset[str]


RESTRICTIONS = {
    fixture.name: Restriction(
        record_infix=f".record.{fixture.restricted_kind}.",
        record_ids=fixture.restricted_record_ids,
        membership_infix=f".membership.{fixture.restricted_owner_kind}.",
        owner_ids=fixture.restricted_owner_record_ids,
    )
    for fixture in FIXTURES
}
"""Each fixture's instance_restricted ids, from the golden cases themselves."""


def _restricted_ids(rel_path: str) -> frozenset[str] | None:
    """The ids an instance_restricted snapshot table keeps, or None when the
    file is not one."""
    fixture_name, selection_name, file_name = rel_path.split("/")[-3:]
    if selection_name != INSTANCE_RESTRICTED or file_name == EVENTS_FILE:
        return None
    restriction = RESTRICTIONS[fixture_name]
    if restriction.record_infix in file_name:
        return restriction.record_ids
    if restriction.membership_infix in file_name:
        return restriction.owner_ids
    raise Mismatch(f"{rel_path}: no restriction names this table")


def expected_lines(rel_path: str, baseline: str, report: Report) -> list[str]:
    """The baseline's lines as the re-capture must reproduce them: verbatim,
    or — for an instance_restricted snapshot table — filtered to its ids."""
    lines = baseline.splitlines()
    ids = _restricted_ids(rel_path)
    if ids is None:
        return lines
    kept = [line for line in lines[1:] if json.loads(line)[0] in ids]
    report.touched[ADDITIONS[6]] += len(lines) - 1 - len(kept)
    return [lines[0], *kept]


def stripped_lines(rel_path: str, current: str, report: Report) -> list[str]:
    """The re-captured file's lines with every named addition removed."""
    lines = current.splitlines()
    file_name = rel_path.rsplit("/", 1)[-1]
    if file_name == EVENTS_FILE:
        return [strip_event_line(line, report) for line in lines]
    if ".record." in file_name:
        report.touched[ADDITIONS[4]] += len(lines)
        return _strip_columns(lines, IDENTITY_SURFACES, "deactivated_at")
    report.touched[ADDITIONS[5]] += len(lines)
    return _strip_columns(lines, (JOIN_INDEX,), "joined_sim_time")


def compare_file(rel_path: str, baseline: str, current: str, report: Report) -> None:
    """Record a failure unless the file is its baseline plus the named
    additions, line for line, byte for byte."""
    try:
        _expect(current.endswith("\n"), f"{rel_path}: no trailing newline")
        expected = expected_lines(rel_path, baseline, report)
        actual = stripped_lines(rel_path, current, report)
        _expect(
            len(actual) == len(expected),
            f"{rel_path}: {len(actual)} lines, baseline {len(expected)}",
        )
        for number, (got, want) in enumerate(zip(actual, expected, strict=True), 1):
            _expect(got == want, f"{rel_path}:{number}: {got} != baseline {want}")
    except Mismatch as exc:
        report.failures.append(str(exc))


def compare_tree(baseline: dict[str, str], current: dict[str, str]) -> Report:
    """Compare every golden file to its baseline; no file added or removed."""
    report = Report()
    for rel_path in sorted(set(baseline) ^ set(current)):
        side = "added" if rel_path in current else "removed"
        report.failures.append(f"{rel_path}: {side}")
    for rel_path in sorted(set(baseline) & set(current)):
        compare_file(rel_path, baseline[rel_path], current[rel_path], report)
    return report


def read_baseline() -> dict[str, str]:
    """Every baseline golden file's text, by path relative to the golden tree."""
    names = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", BASELINE_SHA, GOLDEN_REL],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    return {
        name[len(GOLDEN_REL) + 1 :]: subprocess.run(
            ["git", "show", f"{BASELINE_SHA}:{name}"],
            cwd=REPO,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        for name in names
    }


def read_current(root: Path) -> dict[str, str]:
    """Every file under root's text, by path relative to root."""
    return {
        path.relative_to(root).as_posix(): path.read_text()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _mutate_line(current: dict[str, str], rel_path: str, number: int, new: str) -> str:
    """rel_path's text with line `number` (1-based) replaced by new."""
    lines = current[rel_path].splitlines()
    lines[number - 1] = new
    return "".join(f"{line}\n" for line in lines)


def mutants(current: dict[str, str]) -> dict[str, dict[str, str]]:
    """In-memory copies of the tree, each with one change no named addition
    covers."""
    events = "spanning/every_atom/events.jsonl"
    first = current[events].splitlines()[0]
    changed_value = first.replace('"prop__name":"Ada"', '"prop__name":"Adb"')
    moved = json.loads(first)
    join_index = moved.pop(JOIN_INDEX)
    moved = {
        **{k: v for k, v in moved.items() if k != "ts"},
        JOIN_INDEX: join_index,
        "ts": moved["ts"],
    }
    table = "spanning/every_atom/snapshot.30.record.engine__queue.jsonl"
    table_lines = current[table].splitlines()
    swapped = [table_lines[0], table_lines[2], table_lines[1], *table_lines[3:]]
    restricted = "spanning/instance_restricted/snapshot.30.record.order.jsonl"
    restricted_rows = current[restricted].splitlines()
    return {
        "changed value": {
            **current,
            events: _mutate_line(current, events, 1, changed_value),
        },
        "moved join_index": {
            **current,
            events: _mutate_line(current, events, 1, _dumps(moved)),
        },
        "swapped rows": {
            **current,
            table: "".join(f"{line}\n" for line in swapped),
        },
        "dropped restricted row": {
            **current,
            restricted: "".join(f"{line}\n" for line in restricted_rows[:-1]),
        },
        "extra file": {**current, "spanning/every_atom/extra.jsonl": "[]\n"},
    }


def main() -> int:
    """Run the comparison and its mutants; 0 when every check holds."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--golden-root", type=Path, default=REPO / GOLDEN_REL)
    args = parser.parse_args()

    baseline = read_baseline()
    current = read_current(args.golden_root)
    report = compare_tree(baseline, current)
    print(f"{len(current)} golden files against {BASELINE_SHA} ({len(baseline)})")
    for addition in ADDITIONS:
        print(f"  {addition}: {report.touched[addition]} lines")
    if report.failures:
        for failure in report.failures[:20]:
            print(f"FAIL: {failure}")
        print(f"FAIL: {len(report.failures)} files depart from the named additions")
        return 1

    survivors = []
    for name, tree in mutants(current).items():
        killed = bool(compare_tree(baseline, tree).failures)
        print(f"  mutant {name!r}: {'killed' if killed else 'SURVIVED'}")
        if not killed:
            survivors.append(name)
    if survivors:
        print(f"FAIL: mutants survived: {survivors}")
        return 1
    print("SUCCESS: the re-capture is the baseline plus exactly the named additions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
