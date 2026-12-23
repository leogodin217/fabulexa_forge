"""Tests for the ask-cost tool, `tools/qa/asks_cost.py`.

The tool's `main` runs in-process over the spanning fixture (`_support.spanning`,
`slice_at` 100) and its dimensional export config
(`exporters.dimensional._spanning`, eight tables), judged on its exit code and
its JSON lines. A refused ask is planted in a copy of the bundle whose
`records__order` is dropped (heads open from the sidecar, so only the asks that
read orders fail); the bundle itself is never mutated.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import duckdb
import pytest

from exporters.dimensional._spanning import spanning_dimensional_config_text
from qa._gate_runs import QA_TOOLS, load_tool, write_spanning_bundle

if TYPE_CHECKING:
    from pathlib import Path

asks_cost = load_tool("tools/qa/asks_cost.py", "qa_asks_cost")

#: The spanning config's tables, in declaration order.
_TABLES = [
    "dim_customer",
    "dim_gold_customer",
    "dim_staff_courier",
    "dim_agency_courier",
    "dim_order",
    "fact_order",
    "fact_parcel",
    "fact_decision",
]

#: One state-changes stream over the spanning fixture's orders.
_STREAM_CONFIG = """\
content: state-changes
streams:
  - name: orders
    kind: order
    properties: []
"""

_SUMMARY_KEYS = {
    "summary",
    "asks",
    "refused",
    "open_seconds",
    "wall_seconds",
    "cpu_seconds",
    "peak_rss_gib",
    "thp",
}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning fixture emit."""
    return write_spanning_bundle(tmp_path_factory.mktemp("spanning") / "bundle")


@pytest.fixture(scope="module")
def config(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The spanning dimensional export config, on disk."""
    path = tmp_path_factory.mktemp("config") / "dimensional.yaml"
    path.write_text(spanning_dimensional_config_text(), encoding="utf-8")
    return path


def _run(
    capsys: pytest.CaptureFixture[str], *argv: str | Path
) -> tuple[int, list[dict[str, object]]]:
    """`main(argv)`'s exit code and its stdout's JSON lines."""
    capsys.readouterr()
    code = asks_cost.main([str(arg) for arg in argv])
    out = capsys.readouterr().out
    return code, [json.loads(line) for line in out.splitlines()]


def test_ask_edge_is_the_next_cadence_boundary() -> None:
    """The edge is the first cadence boundary after share * end, capped at end + 1,
    and 0 at share 0."""
    assert asks_cost.ask_edge(100, 0.0, 25) == 0
    assert asks_cost.ask_edge(100, 0.25, 25) == 50
    assert asks_cost.ask_edge(100, 0.5, 25) == 75
    assert asks_cost.ask_edge(100, 0.97, 25) == 100
    assert asks_cost.ask_edge(100, 1.0, 25) == 101


def test_cadence_and_shares_parse() -> None:
    """A cadence is a positive count of one unit; a share lies in [0, 1]."""
    assert asks_cost.parse_cadence("25ns") == 25
    assert asks_cost.parse_cadence("4h") == 4 * 3600 * 10**9
    assert asks_cost.parse_cadence("1d") == 86400 * 10**9
    assert asks_cost.parse_shares("0,0.25,1") == (0.0, 0.25, 1.0)
    for bad in ("4", "0h", "h", "4w"):
        with pytest.raises(argparse.ArgumentTypeError, match="cadence"):
            asks_cost.parse_cadence(bad)
    for bad in ("1.5", "half"):
        with pytest.raises(argparse.ArgumentTypeError, match="--at"):
            asks_cost.parse_shares(bad)


def test_a_window_round_answers_every_declared_table(
    bundle: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without `--tables` a round asks every declared table once per share, in
    declaration order, each line its window's row count, then prints the summary;
    every ask answers (exit 0)."""
    code, lines = _run(
        capsys, bundle, config, "--ask", "window", "--at", "0.5,1", "--cadence", "25ns"
    )

    assert code == 0
    *asks, summary = lines
    assert [(line["at"], line["table"]) for line in asks] == [
        (share, table) for share in (0.5, 1.0) for table in _TABLES
    ]
    assert all(line["ask"] == "window" and "refused" not in line for line in asks)
    assert [line["rows"] for line in asks] == [
        *(2, 1, 1, 1, 3, 1, 0, 1),
        *(2, 1, 1, 1, 3, 0, 0, 0),
    ]
    assert set(summary) == _SUMMARY_KEYS
    assert (summary["asks"], summary["refused"]) == (16, 0)
    assert isinstance(summary["peak_rss_gib"], float)
    assert isinstance(summary["cpu_seconds"], float)


def test_digests_are_stable_across_two_runs(
    bundle: Path, config: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--hash` gives every answered ask a 16-hex digest, the same on a second run;
    two answers that differ (state at 0 and at the tape's end) differ in digest."""
    argv = (bundle, config, "--ask", "state", "--at", "0,1", "--cadence", "25ns")
    first = _run(capsys, *argv, "--hash")
    second = _run(capsys, *argv, "--hash")

    assert first[0] == second[0] == 0
    digests = {(line["at"], line["table"]): line["sha"] for line in first[1][:-1]}
    assert digests == {
        (line["at"], line["table"]): line["sha"] for line in second[1][:-1]
    }
    assert all(len(str(sha)) == 16 for sha in digests.values())
    assert digests[(0.0, "dim_customer")] != digests[(1.0, "dim_customer")]


def test_a_refused_ask_is_a_line_not_a_crash(
    bundle: Path,
    config: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With `records__order` dropped, the order table's ask is a `refused` line and a
    table the shape does not declare is one too; the other asks answer, the summary
    counts both refusals and the exit is 1."""
    broken = shutil.copytree(bundle, tmp_path / "broken")
    with duckdb.connect(str(broken / "run.duckdb")) as conn:
        conn.execute('DROP TABLE "records__order"')

    code, lines = _run(
        capsys,
        broken,
        config,
        "--ask",
        "state",
        "--at",
        "1",
        "--cadence",
        "25ns",
        "--tables",
        "dim_customer,dim_order,no_such_table",
        "--hash",
    )

    assert code == 1
    customer, order, unknown, summary = lines
    assert "sha" in customer and "refused" not in customer
    for line in (order, unknown):
        assert line["rows"] == 0 and "sha" not in line
        assert isinstance(line["refused"], str) and line["refused"]
        assert "\n" not in str(line["refused"])
    assert (summary["asks"], summary["refused"]) == (3, 2)


def test_a_stream_pull_counts_the_whole_tape(
    bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--ask pull` pulls a stream config's whole tape once: one line counting its
    seven events, then the summary."""
    stream = tmp_path / "stream.yaml"
    stream.write_text(_STREAM_CONFIG, encoding="utf-8")

    code, lines = _run(capsys, bundle, stream, "--ask", "pull")

    assert code == 0
    pull, summary = lines
    assert pull["ask"] == "pull" and "refused" not in pull
    assert pull["rows"] == 7
    assert (summary["asks"], summary["refused"]) == (1, 0)


def test_a_refused_pull_is_a_line_not_a_crash(
    bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With `records__order` dropped, the pull is one `refused` line (its first
    message line, the events counted before it), the summary counts it and the
    exit is 1."""
    broken = shutil.copytree(bundle, tmp_path / "broken")
    with duckdb.connect(str(broken / "run.duckdb")) as conn:
        conn.execute('DROP TABLE "records__order"')
    stream = tmp_path / "stream.yaml"
    stream.write_text(_STREAM_CONFIG, encoding="utf-8")

    code, lines = _run(capsys, broken, stream, "--ask", "pull")

    assert code == 1
    pull, summary = lines
    assert (pull["ask"], pull["rows"]) == ("pull", 0)
    assert "records__order" in str(pull["refused"])
    assert "\n" not in str(pull["refused"])
    assert (summary["asks"], summary["refused"]) == (1, 1)


@pytest.mark.parametrize(
    "argv",
    [
        ("--ask", "pull", "--at", "0.5"),
        ("--ask", "pull", "--hash"),
        ("--ask", "window", "--at", "0.5"),
        ("--ask", "state", "--cadence", "1h"),
    ],
)
def test_usage_errors_exit_2(bundle: Path, config: Path, argv: tuple[str, ...]) -> None:
    """A pull takes no window/state option; a window/state round needs both `--at`
    and `--cadence`."""
    with pytest.raises(SystemExit) as raised:
        asks_cost.main([str(bundle), str(config), *argv])
    assert raised.value.code == 2


def test_an_unopenable_config_exits_3(
    bundle: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing config is no round: exit 3, the reason on stderr, nothing on
    stdout."""
    code = asks_cost.main(
        [str(bundle), str(tmp_path / "missing.yaml"), "--ask", "pull"]
    )

    captured = capsys.readouterr()
    assert code == 3
    assert captured.out == ""
    assert captured.err.startswith("cannot open:")


def test_starts_as_a_script() -> None:
    """`python tools/qa/asks_cost.py --help` exits 0 with a usage line."""
    proc = subprocess.run(
        [sys.executable, str(QA_TOOLS / "asks_cost.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("usage:"), proc.stdout
