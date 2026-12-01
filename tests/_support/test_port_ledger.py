"""The port ledger plugin: marking, strictness and the stale-id refusal."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Mapping

_MODULE_A = """
import pytest

@pytest.fixture
def broken():
    raise RuntimeError("setup fails")

def test_fails():
    assert False

def test_setup_fails(broken):
    pass

@pytest.mark.slow
def test_passes():
    pass
"""

_MODULE_B = """
def test_other():
    pass
"""


def _project(pytester: pytest.Pytester, ledger: object) -> None:
    """Write an ini, two test modules under `tests/`, and the ledger."""
    pytester.makeini("[pytest]\nmarkers =\n    slow: a marker\n")
    tests = pytester.mkdir("tests")
    (tests / "test_a.py").write_text(_MODULE_A)
    (tests / "test_b.py").write_text(_MODULE_B)
    _write_ledger(pytester, ledger)


def _write_ledger(pytester: pytest.Pytester, ledger: object) -> None:
    """Write `ledger` as the project's `tests/port_ledger.yaml`."""
    (pytester.path / "tests" / "port_ledger.yaml").write_text(yaml.safe_dump(ledger))


def _run(pytester: pytest.Pytester, *args: str) -> pytest.RunResult:
    return pytester.runpytest("-p", "_support.port_ledger", "-p", "no:randomly", *args)


def _assert_usage_error(result: pytest.RunResult, node_id: str) -> None:
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f"*{node_id}*"])


def _ledgered(*node_ids: str) -> Mapping[str, list[str]]:
    return {"reader": list(node_ids)}


def test_listed_failing_test_reports_xfailed_with_area_reason(
    pytester: pytest.Pytester,
) -> None:
    _project(pytester, _ledgered("tests/test_a.py::test_fails"))

    result = _run(pytester, "-rx", "tests/test_a.py::test_fails")

    result.assert_outcomes(xfailed=1)
    result.stdout.fnmatch_lines(
        ["XFAIL tests/test_a.py::test_fails - awaits the reader port"]
    )
    assert result.ret == pytest.ExitCode.OK


def test_listed_test_failing_in_setup_reports_xfailed(
    pytester: pytest.Pytester,
) -> None:
    _project(pytester, _ledgered("tests/test_a.py::test_setup_fails"))

    result = _run(pytester, "tests/test_a.py::test_setup_fails")

    result.assert_outcomes(xfailed=1)
    assert result.ret == pytest.ExitCode.OK


def test_listed_passing_test_fails_the_run_strictly(pytester: pytest.Pytester) -> None:
    _project(pytester, _ledgered("tests/test_a.py::test_passes"))

    result = _run(pytester, "tests/test_a.py::test_passes")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*XPASS(strict)*awaits the reader port*"])
    assert result.ret == pytest.ExitCode.TESTS_FAILED


def test_listed_id_in_missing_file_is_a_usage_error(pytester: pytest.Pytester) -> None:
    _project(pytester, _ledgered("tests/test_gone.py::test_x"))

    result = _run(pytester, "tests/test_a.py")

    _assert_usage_error(result, "tests/test_gone.py::test_x")


@pytest.mark.parametrize("arg", ["tests", "tests/test_a.py"])
def test_listed_id_missing_from_whole_file_is_a_usage_error(
    pytester: pytest.Pytester, arg: str
) -> None:
    _project(pytester, _ledgered("tests/test_a.py::test_gone"))

    result = _run(pytester, arg)

    _assert_usage_error(result, "tests/test_a.py::test_gone")


def test_listed_id_in_file_narrowed_by_node_id_has_no_effect(
    pytester: pytest.Pytester,
) -> None:
    _project(pytester, _ledgered("tests/test_a.py::test_gone"))

    result = _run(pytester, "tests/test_a.py::test_passes")

    result.assert_outcomes(passed=1)


def test_listed_id_in_uncollected_file_has_no_effect(pytester: pytest.Pytester) -> None:
    _project(pytester, _ledgered("tests/test_b.py::test_gone"))

    result = _run(pytester, "tests/test_a.py::test_passes")

    result.assert_outcomes(passed=1)


@pytest.mark.parametrize(
    "selection",
    [
        ["-k", "not test_passes"],
        ["-m", "not slow"],
        ["--deselect", "tests/test_a.py::test_passes"],
    ],
)
def test_filters_excluding_a_listed_test_never_make_it_stale(
    pytester: pytest.Pytester, selection: list[str]
) -> None:
    _project(
        pytester,
        _ledgered(
            "tests/test_a.py::test_fails",
            "tests/test_a.py::test_passes",
            "tests/test_a.py::test_setup_fails",
        ),
    )

    result = _run(pytester, *selection, "tests/test_a.py")

    result.assert_outcomes(xfailed=2, deselected=1)
    assert result.ret == pytest.ExitCode.OK


def test_last_failed_still_marks_and_skips_the_stale_check(
    pytester: pytest.Pytester,
) -> None:
    _project(pytester, {})
    first = _run(pytester, "tests/test_a.py")
    first.assert_outcomes(passed=1, failed=1, errors=1)
    _write_ledger(
        pytester,
        _ledgered("tests/test_a.py::test_fails", "tests/test_a.py::test_gone"),
    )

    result = _run(pytester, "--lf", "tests/test_a.py::test_fails")

    result.assert_outcomes(xfailed=1)
    assert result.ret == pytest.ExitCode.OK


def test_last_failed_skips_the_missing_file_check(pytester: pytest.Pytester) -> None:
    _project(pytester, {})
    first = _run(pytester, "tests/test_a.py")
    first.assert_outcomes(passed=1, failed=1, errors=1)
    _write_ledger(
        pytester,
        _ledgered("tests/test_a.py::test_fails", "tests/test_gone.py::test_x"),
    )

    result = _run(pytester, "--lf", "tests/test_a.py::test_fails")

    result.assert_outcomes(xfailed=1)
    assert result.ret == pytest.ExitCode.OK


def test_without_cacheprovider_still_marks_and_checks_stale(
    pytester: pytest.Pytester,
) -> None:
    _project(pytester, _ledgered("tests/test_a.py::test_fails"))

    marked = _run(pytester, "-p", "no:cacheprovider", "tests/test_a.py::test_fails")

    marked.assert_outcomes(xfailed=1)
    assert marked.ret == pytest.ExitCode.OK

    _write_ledger(pytester, _ledgered("tests/test_a.py::test_gone"))

    stale = _run(pytester, "-p", "no:cacheprovider", "tests/test_a.py")

    _assert_usage_error(stale, "tests/test_a.py::test_gone")


@pytest.mark.parametrize(
    "ledger",
    [
        _ledgered("tests/test_a.py::test_fails", "tests/test_a.py::test_fails"),
        {
            "reader": ["tests/test_a.py::test_fails"],
            "conformance": ["tests/test_a.py::test_fails"],
        },
    ],
)
def test_id_listed_twice_is_a_usage_error(
    pytester: pytest.Pytester, ledger: object
) -> None:
    _project(pytester, ledger)

    result = _run(pytester, "tests/test_a.py")

    _assert_usage_error(result, "tests/test_a.py::test_fails")


@pytest.mark.parametrize(
    "ledger",
    [
        ["tests/test_a.py::test_fails"],
        {"reader": "tests/test_a.py::test_fails"},
        {"reader": [1]},
    ],
)
def test_ledger_not_an_area_to_list_mapping_is_a_usage_error(
    pytester: pytest.Pytester, ledger: object
) -> None:
    _project(pytester, ledger)

    result = _run(pytester, "tests/test_a.py")

    _assert_usage_error(result, "port ledger:")


def test_missing_ledger_file_is_a_usage_error(pytester: pytest.Pytester) -> None:
    _project(pytester, {})
    (pytester.path / "tests" / "port_ledger.yaml").unlink()

    result = _run(pytester, "tests/test_a.py")

    _assert_usage_error(result, "*port_ledger.yaml does not exist")


def test_unlisted_failing_test_still_fails_the_run(pytester: pytest.Pytester) -> None:
    _project(pytester, {})

    result = _run(pytester, "tests/test_a.py::test_fails")

    result.assert_outcomes(failed=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
