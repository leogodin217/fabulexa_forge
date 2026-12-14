"""Tests for the shard guard, `tools/ci_shard_guard.py`.

Each case splits a small pytester suite the way CI's test shards do
(pytest-split's `least_duration` under one pytest-randomly seed shared by every
shard, each shard writing a pytest-reportlog) and runs the guard over the
shard logs and a `--collect-only -q` listing of the same suite. The suite holds
a parametrized test, a skipped one, a failing one, and one name in two modules,
whose tie only the shared seed orders the same way in every shard.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from qa._gate_runs import load_tool

guard = load_tool("tools/ci_shard_guard.py", "ci_shard_guard")

SPLITS = 3
SEED = "4242"
SUITE_SIZE = 9


@pytest.fixture
def listing(pytester: pytest.Pytester) -> Path:
    """The suite written, and its `--collect-only -q` listing saved."""
    pytester.makepyfile(
        test_a="""
            import pytest

            @pytest.mark.parametrize("n", range(5))
            def test_param(n):
                pass

            def test_same():
                pass

            @pytest.mark.skip(reason="a skipped test still has a setup report")
            def test_skipped():
                pass
        """,
        test_b="""
            def test_same():
                pass

            def test_fails():
                assert False
        """,
    )
    path = pytester.path / "collection.txt"
    result = pytester.runpytest("--collect-only", "-q")
    path.write_text("\n".join(result.outlines) + "\n", encoding="utf-8")
    return path


def _shard(pytester: pytest.Pytester, group: int, run: int = 0) -> Path:
    log = pytester.path / f"shard-{group}-{run}.jsonl"
    pytester.runpytest(
        f"--splits={SPLITS}",
        f"--group={group}",
        "--splitting-algorithm=least_duration",
        f"--randomly-seed={SEED}",
        f"--report-log={log}",
    )
    return log


def test_shards_that_cover_the_suite_pass(
    pytester: pytest.Pytester, listing: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = [_shard(pytester, group) for group in range(1, SPLITS + 1)]

    assert guard.main([str(listing), *map(str, logs)]) == 0
    assert f"ran the {SUITE_SIZE} collected tests, each once" in capsys.readouterr().out


def test_a_dropped_shard_fails_naming_its_tests(
    pytester: pytest.Pytester, listing: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = [_shard(pytester, group) for group in range(1, SPLITS)]
    dropped = guard.read_shard(_shard(pytester, SPLITS))
    capsys.readouterr()

    assert dropped
    assert guard.main([str(listing), *map(str, logs)]) == 1
    out = capsys.readouterr().out
    assert f"collected but run by no shard: {len(dropped)}" in out
    assert all(f"    {nodeid}\n" in out for nodeid in dropped)


def test_a_shard_run_twice_fails(
    pytester: pytest.Pytester, listing: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = [_shard(pytester, group) for group in range(1, SPLITS + 1)]
    again = _shard(pytester, 1, run=1)
    capsys.readouterr()

    assert guard.main([str(listing), *map(str, logs), str(again)]) == 1
    out = capsys.readouterr().out
    assert f"run by more than one shard: {len(guard.read_shard(again))}" in out
    assert "collected but run by no shard" not in out


def test_a_test_the_collection_lacks_fails(
    pytester: pytest.Pytester, listing: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    logs = [_shard(pytester, group) for group in range(1, SPLITS + 1)]
    ids = guard.read_collection(listing)
    smaller = pytester.path / "smaller.txt"
    smaller.write_text(
        "\n".join([*ids[1:], "", f"{len(ids) - 1} tests collected in 0.01s"]) + "\n",
        encoding="utf-8",
    )
    capsys.readouterr()

    assert guard.main([str(smaller), *map(str, logs)]) == 1
    out = capsys.readouterr().out
    assert f"run by a shard but not collected: 1\n    {ids[0]}\n" in out


def test_a_listing_whose_count_disagrees_is_refused(listing: Path) -> None:
    lines = listing.read_text(encoding="utf-8").splitlines()
    listing.write_text("\n".join(lines[1:]) + "\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="not a `--collect-only -q` listing"):
        guard.read_collection(listing)
