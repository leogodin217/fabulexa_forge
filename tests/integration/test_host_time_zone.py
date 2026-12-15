"""Output does not depend on the host's time zone.

DuckDB starts a session in the host's zone, which decides the text of a
TIMESTAMPTZ and the instant a text without an offset names. Each case runs in a
process of its own per zone (`TZ`), since DuckDB reads the host's zone once, over
an emit without a runtime anchor: an anchor would pin the session by itself.
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit

from fabulexa_forge import cli
from fabulexa_forge.reader import open_emit

_TESTS_DIR = Path(__file__).resolve().parents[1]

HOST_ZONES = ("UTC", "America/New_York", "Asia/Tokyo")

_NOON = "2024-01-05 12:00:00"
"""The first visit's `seen` in UTC; no offset, as an author may write it."""

_SENTINEL = "2030-01-01 00:00:00"

_OPERATIONS = {
    "sentinel": "kind: mutate_cells, target: {table: records__visit,"
    " columns: [prop__seen]}, amount: {rate: 1.0},"
    f" mutation: {{kind: sentinel, value: '{_SENTINEL}'}}",
    "retype": "kind: schema_drift, target: {table: records__visit},"
    " retype_to: {prop__seen: VARCHAR}",
    "where": "kind: null_cells, target: {table: records__visit,"
    f" where: {{prop__seen: '{_NOON}'}}, columns: [prop__note]}}, amount: {{rate: 1.0}}",
}
"""One operation per way a zone enters `corrupt`: a literal, a text, a condition."""


def _write_zoned_emit(dest: Path) -> None:
    """Two visits with a TIMESTAMPTZ property and a list of them, one past what
    Python holds, in an emit with no runtime."""
    rows = []
    for index, seen in enumerate((f"{_NOON}+00", "2024-07-05 00:30:00+00")):
        row = structural_row(f"v{index}", index, 0, 0, "listed", None)
        values = {"prop__seen": seen, "prop__calls": f"[{seen}, infinity]"}
        rows.append({**row, **values, "prop__note": "kept"})
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="visit",
                role="fact",
                origins=(OriginDecl("listed", "listed"),),
                properties=tuple(
                    prop_column(
                        name, sql_type, history_tracked=False, temporal_class="constant"
                    )
                    for name, sql_type in (
                        ("prop__seen", "TIMESTAMP WITH TIME ZONE"),
                        ("prop__calls", "TIMESTAMP WITH TIME ZONE[]"),
                        ("prop__note", "VARCHAR"),
                    )
                ),
            ),
        ),
        rows={"records__visit": rows},
    )


def _run(argv: list[str]) -> None:
    """Run the CLI; a non-zero exit fails the child."""
    code = cli.main(argv)
    if code != 0:
        raise SystemExit(f"{argv[0]} exited {code}")


def print_outputs(emit_dir: Path, work: Path) -> None:
    """Export and corrupt `emit_dir` under `work` and print what came out, as one
    JSON line; a child process's whole run."""
    outputs: dict[str, object] = {}
    config = work / "base.yaml"
    config.write_text("title: Test export\nmode: base\n", encoding="utf-8")
    (work / "csv").mkdir()
    _run(["export", str(emit_dir), str(config), str(work / "csv"), "--fmt", "csv"])
    (path,) = (work / "csv").glob("*visit*.csv")
    with path.open(encoding="utf-8", newline="") as handle:
        outputs["csv"] = [
            [row["prop__seen"], row["prop__calls"]] for row in csv.DictReader(handle)
        ]
    for name, operation in _OPERATIONS.items():
        config = work / f"{name}.yaml"
        config.write_text(
            f"seed: 1\noperations:\n  - {{{operation}}}\n", encoding="utf-8"
        )
        out = work / name
        _run(["corrupt", str(emit_dir), "--config", str(config), "--out", str(out)])
        with open_emit(out) as emit:
            outputs[name] = emit.query(
                "SELECT CASE WHEN typeof(prop__seen) = 'VARCHAR'"
                " THEN CAST(prop__seen AS VARCHAR)"
                " ELSE CAST(epoch_ms(CAST(prop__seen AS TIMESTAMPTZ)) AS VARCHAR) END,"
                " prop__note FROM records__visit ORDER BY record_id",
                (),
            )
    print(json.dumps(outputs))


@pytest.mark.parametrize("zone", HOST_ZONES)
def test_output_is_the_same_under_every_host_zone(tmp_path: Path, zone: str) -> None:
    """A CSV's text, a sentinel's instant, a retyped column's text and the rows a
    condition selects are all read in UTC."""
    emit_dir = tmp_path / "emit"
    emit_dir.mkdir()
    _write_zoned_emit(emit_dir)
    work = tmp_path / "work"
    work.mkdir()

    script = (
        "import sys\nfrom pathlib import Path\n"
        "from integration.test_host_time_zone import print_outputs\n"
        "print_outputs(Path(sys.argv[1]), Path(sys.argv[2]))\n"
    )
    python_path = os.pathsep.join(
        [str(_TESTS_DIR), *filter(None, [os.environ.get("PYTHONPATH")])]
    )
    child = subprocess.run(
        [sys.executable, "-c", script, str(emit_dir), str(work)],
        env={**os.environ, "TZ": zone, "PYTHONPATH": python_path},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert child.returncode == 0, child.stderr

    assert json.loads(child.stdout.splitlines()[-1]) == {
        "csv": [
            [
                "2024-01-05 12:00:00.000000+00:00",
                "['2024-01-05 12:00:00+00', infinity]",
            ],
            [
                "2024-07-05 00:30:00.000000+00:00",
                "['2024-07-05 00:30:00+00', infinity]",
            ],
        ],
        "sentinel": [["1893456000000", "kept"], ["1893456000000", "kept"]],
        "retype": [
            ["2024-01-05 12:00:00+00", "kept"],
            ["2024-07-05 00:30:00+00", "kept"],
        ],
        "where": [["1704456000000", None], ["1720139400000", "kept"]],
    }
