#!/usr/bin/env python
"""
Demo: source and base on a marked bundle.

1. Source: per drifted spanning bundle (decision 18's five, written by a real
   `corrupt` run, so each carries `forge_corruption`), a hand config (decision
   17) naming the vanished column in a state table's `columns`, `rename`,
   `render` and `where`, an event source's `only`, and a second event
   source's `where`, exports with exit 0 and one notice per site in the spec's
   exact text; the state table has zero rows and no column from the vanished
   name, and no event's `changes` carries it. The same config on the unmarked
   copy prints today's error exactly.
2. Base: the loyalty-rename bundle with a `rename` (`columns`,
   `descriptions`) and a `render` entry naming the vanished column exports
   with exit 0 and one notice per entry; the renamed column is carried as the
   bundle spells it, the bundle's `history` rows stay under the old property,
   and no output file contains the string `forge_corruption`. The unmarked
   copy prints today's error exactly.
3. The identity harness compares equal to the committed baseline.

Exits non-zero on any step that does not hold.

Sprint: structural-breaks-downstream
Phase: 4

Run from the worktree root:
    uv run python \
        docs/sprints/structural-breaks-downstream/demos/phase_4_source_base.py
"""

from __future__ import annotations

import contextlib
import csv
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))
sys.path.insert(0, str(_REPO_ROOT / "tests" / "exporters"))

from _corrupted_bundles import build_spanning_bundles, unmarked_copy  # noqa: E402

from fabulexa_forge import cli  # noqa: E402

_SPRINT_DIR = _REPO_ROOT / "docs" / "sprints" / "structural-breaks-downstream"
_TIMEOUT_SECONDS = 600

NOTICE = (
    "notice: table '{table}': column '{column}' is named by {site} but is absent"
    " from this corrupted bundle (base.json carries forge_corruption: a corrupt"
    " run dropped or renamed it, or the config misspells it); {result}"
)
"""The spec's notice text, as the CLI prints it."""

ENTRY_DROPPED = "the entry is dropped; the rest of the map applies"

SPANNING_VANISHED: dict[str, tuple[str, str]] = {
    "customer_loyalty_renamed": ("customer", "prop__state__loyalty"),
    "order_fulfilment_run_dropped": ("order", "prop__run__fulfilment"),
    "courier_capacity_units_dropped": ("courier", "prop__capacity__units"),
    "depot_booking_horizon_renamed": ("depot", "prop__booking__horizon"),
    "courier_name_renamed": ("courier", "prop__name"),
}
"""Per drifted bundle: (kind, the column the drift removed or renamed away)."""

SOURCE_CONFIG = """
mode: source
source:
  tables:
    - name: {kind}_state
      kind: {kind}
      columns: [created_sim_time, {column}]
      rename: {{{column}: vanished}}
      render:
        {column}: {{date_parse: "%Y-%m-%d"}}
      where: {{{column}: "x"}}
  events:
    name: log
    sources:
      - kind: {kind}
        only: [{bare}]
      - kind: {kind}
        where: {{{column}: "x"}}
"""
"""A hand source config naming one vanished column at six sites."""

BASE_CONFIG = """
mode: base
base:
  rename:
    - table: records__customer
      columns: {prop__state__loyalty: loyalty}
      descriptions: {prop__state__loyalty: "The customer's loyalty tier."}
  render:
    - table: records__customer
      render:
        prop__state__loyalty: {date_parse: "%Y-%m-%d"}
"""
"""A base config whose rename and render entries name the renamed-away
loyalty column."""


def _cli(args: list[str]) -> tuple[int, list[str]]:
    """Run the CLI in process; return (exit code, stderr lines)."""
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(args)
    return code, stderr.getvalue().splitlines()


def _export(bundle: Path, config: Path, out: Path) -> tuple[int, list[str]]:
    """`fabulexa-forge export --fmt csv`."""
    out.mkdir(parents=True)
    return _cli(["export", str(bundle), str(config), str(out), "--fmt", "csv"])


def _rows(path: Path) -> list[dict[str, str]]:
    """A CSV's rows."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _header(path: Path) -> list[str]:
    """A CSV's header."""
    with path.open(encoding="utf-8", newline="") as handle:
        return next(csv.reader(handle))


def _check(condition: bool, message: str) -> bool:
    """Print `message` as a pass or a failure; return `condition`."""
    print(f"  {'ok' if condition else 'FAIL'}: {message}")
    return condition


def _absent_lines(stderr: list[str]) -> list[str]:
    """The column-absent notices among `stderr`'s lines."""
    return [line for line in stderr if "corrupted bundle" in line]


def _source_expected(kind: str, column: str) -> list[str]:
    """The source config's notices on a bundle lacking `column`, in order."""
    table = f"records__{kind}"
    state = f"table '{kind}_state'"
    sites = [
        (column, f"{state} (columns)", "omitted from the output"),
        (column, f"{state} (rename)", ENTRY_DROPPED),
        (column, f"{state} (render)", ENTRY_DROPPED),
        (column, f"{state} (where)", "the predicate matches no row"),
        (
            column.removeprefix("prop__"),
            "events source #1 (only)",
            "it contributes no update",
        ),
        (column, "events source #2 (where)", "the predicate matches no row"),
    ]
    return [
        NOTICE.format(table=table, column=name, site=site, result=result)
        for name, site, result in sites
    ]


def source_step(
    work: Path, bundles: dict[str, Path], unmarked: dict[str, Path]
) -> bool:
    """Step 1: the hand source config on each drifted bundle, marked and not."""
    print("1. a source config naming each vanished column")
    ok = True
    for name, bundle in bundles.items():
        kind, column = SPANNING_VANISHED[name]
        bare = column.removeprefix("prop__")
        print(f" {name} ({kind}.{column})")
        config = work / f"source_{name}.yaml"
        config.write_text(
            SOURCE_CONFIG.format(kind=kind, column=column, bare=bare), encoding="utf-8"
        )
        out = work / "out" / f"source_{name}"
        code, stderr = _export(bundle, config, out)
        for line in _absent_lines(stderr):
            print(f"    {line}")
        ok &= _check(code == 0, "marked: exit 0")
        ok &= _check(
            _absent_lines(stderr) == _source_expected(kind, column),
            "one notice per site, exact, in order",
        )
        state_csv = out / f"{kind}_state.csv"
        header = _header(state_csv)
        ok &= _check(
            "vanished" not in header and bare not in header and column not in header,
            f"{kind}_state.csv has no column from '{column}' ({header})",
        )
        ok &= _check(_rows(state_csv) == [], f"{kind}_state.csv has zero rows")
        log_rows = [row for row in _rows(out / "log.csv") if row["item_type"] == kind]
        carried = [
            row for row in log_rows if bare in json.loads(row["changes"] or "{}")
        ]
        ok &= _check(
            carried == [],
            f"no event's changes carries '{bare}' ({len(log_rows)} events)",
        )
        code, stderr = _export(
            unmarked[name], config, out.with_name(f"source_{name}-u")
        )
        want = f"ERROR: table '{kind}_state': '{column}' not a column of its source"
        print(f"    unmarked: {stderr[-1:]}")
        ok &= _check(code == 1 and stderr[-1:] == [want], "unmarked: today's error")
    return ok


def base_step(work: Path, bundles: dict[str, Path], unmarked: dict[str, Path]) -> bool:
    """Step 2: base on the loyalty-rename bundle, marked and not."""
    print("2. base on the loyalty-rename bundle")
    bundle = bundles["customer_loyalty_renamed"]
    config = work / "base.yaml"
    config.write_text(BASE_CONFIG, encoding="utf-8")
    out = work / "out" / "base"
    code, stderr = _export(bundle, config, out)
    for line in _absent_lines(stderr):
        print(f"    {line}")
    expected = [
        NOTICE.format(
            table="records__customer",
            column="prop__state__loyalty",
            site=f"base {verb} for table 'records__customer' ({field})",
            result=ENTRY_DROPPED,
        )
        for verb, field in (
            ("rename", "columns"),
            ("rename", "descriptions"),
            ("render", "render"),
        )
    ]
    ok = _check(code == 0, "marked: exit 0")
    ok &= _check(_absent_lines(stderr) == expected, "one notice per entry, exact")
    header = _header(out / "customer.csv")
    print(f"    customer.csv: {header}")
    ok &= _check(
        "prop__state__loyalty_drifted" in header
        and "loyalty" not in header
        and "prop__state__loyalty" not in header,
        "the renamed column is carried as the bundle spells it",
    )
    with duckdb.connect(str(bundle / "run.duckdb"), read_only=True) as conn:
        properties = {
            row[0]
            for row in conn.execute(
                "SELECT DISTINCT property FROM history WHERE kind = 'customer'"
            ).fetchall()
        }
    ok &= _check(
        "state__loyalty" in properties and "state__loyalty_drifted" not in properties,
        f"the bundle's history rows stay under 'state__loyalty' ({sorted(properties)})",
    )
    leaked = [
        path.name
        for path in out.rglob("*")
        if path.is_file() and b"forge_corruption" in path.read_bytes()
    ]
    ok &= _check(leaked == [], "no output file contains 'forge_corruption'")
    code, stderr = _export(
        unmarked["customer_loyalty_renamed"], config, out.with_name("base-u")
    )
    want = (
        "ERROR: table 'records__customer': column 'prop__state__loyalty' is not a"
        " state-at or key column identity this emit produces"
    )
    print(f"    unmarked: {stderr[-1:]}")
    ok &= _check(code == 1 and stderr[-1:] == [want], "unmarked: today's error")
    return ok


def identity_step() -> bool:
    """Step 3: the identity harness compares equal to the baseline."""
    print("3. the identity harness")
    result = subprocess.run(
        [
            sys.executable,
            str(_SPRINT_DIR / "demos" / "identity_harness.py"),
            "compare",
        ],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_SECONDS,
        check=False,
    )
    for line in result.stdout.splitlines():
        print(f"    {line}")
    return _check(result.returncode == 0, "identity compare: no difference")


def main() -> int:
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        (work / "spanning").mkdir()
        bundles = build_spanning_bundles(work / "spanning")
        unmarked = {name: unmarked_copy(bundle) for name, bundle in bundles.items()}
        ok = source_step(work, bundles, unmarked)
        ok &= base_step(work, bundles, unmarked)
    ok &= identity_step()
    if not ok:
        print("FAIL: a step did not hold")
        return 1
    print("SUCCESS: source and base export every marked bundle as well as they can")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
