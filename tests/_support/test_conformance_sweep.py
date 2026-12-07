"""The conformance sweep plugin: opt-in validation, the negative marker, attribution."""

from __future__ import annotations

# Loaded before pytester's in-process runs: each run's sys.modules snapshot drops
# what the run imported, and duckdb's C extension cannot be imported a second time.
import duckdb  # noqa: F401
import pytest

_HEADER = """
import duckdb
import pytest
from _support.sidecar_builder import identity_column, prop_column
from _support.spanning import CONFLICTING_K01_ROW, write_spanning
from exporters.streaming._helpers import write_positional_emit

_COLS = [
    identity_column("fork_path", "VARCHAR"),
    identity_column("record_id", "VARCHAR"),
    {"name": "created_sim_time", "type": "BIGINT"},
    {"name": "active", "type": "BOOLEAN"},
    {"name": "deactivated_at", "type": "BIGINT"},
    {"name": "last_mutation_sim_time", "type": "BIGINT"},
    identity_column("record_index", "BIGINT"),
    prop_column("prop__status", "VARCHAR", history_tracked=True, temporal_class="tracked"),
]


def write_seedless(dest):
    # A tracked property with no creation seed: fails C11 and C13.
    write_positional_emit(
        dest, records={"room": (_COLS, [("trunk", "p1", 0, True, None, 0, 0, "new")])}
    )
"""


def _run(pytester: pytest.Pytester, body: str) -> pytest.RunResult:
    """Write `body` under the shared header as one test module and run it."""
    pytester.makepyfile(test_emits=_HEADER + body)
    return pytester.runpytest("-p", "_support.conformance_sweep", "-p", "no:randomly")


def test_conformant_emit_passes(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
@pytest.mark.conformant_emits
def test_spanning(tmp_path):
    write_spanning(tmp_path, None)
""",
    )

    result.assert_outcomes(passed=1)


def test_seedless_emit_fails_naming_checks_and_emit(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
@pytest.mark.conformant_emits
def test_seedless(tmp_path):
    write_seedless(tmp_path)
    print("EMIT", tmp_path.resolve())
""",
    )

    result.assert_outcomes(failed=1)
    emit = next(
        line.split(" ", 1)[1] for line in result.outlines if line.startswith("EMIT ")
    )
    result.stdout.fnmatch_lines(
        [f"*{emit}: emit fails conformance:*", "*C11: *", "*C13: *"]
    )


@pytest.mark.parametrize(
    ("builder", "checks", "outcome"),
    [
        ("write_spanning(tmp_path, CONFLICTING_K01_ROW)", '{"C2", "C17"}', "passed"),
        ("write_spanning(tmp_path, CONFLICTING_K01_ROW)", '{"C2"}', "failed"),
        ("write_spanning(tmp_path, None)", '{"C2", "C17"}', "failed"),
    ],
    ids=["exact-checks", "other-checks", "stale-marker"],
)
def test_nonconformant_marker_names_exactly_the_failing_checks(
    pytester: pytest.Pytester, builder: str, checks: str, outcome: str
) -> None:
    result = _run(
        pytester,
        f"""
@pytest.mark.conformant_emits
@pytest.mark.nonconformant_emit(checks={checks}, reason="a conflicting k01 copy")
def test_negative(tmp_path):
    {builder}
""",
    )

    result.assert_outcomes(**{outcome: 1})


def test_marker_missing_reason_fails(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
@pytest.mark.conformant_emits
@pytest.mark.nonconformant_emit(checks={"C2", "C17"})
def test_negative(tmp_path):
    write_spanning(tmp_path, CONFLICTING_K01_ROW)
""",
    )

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*nonconformant_emit takes exactly*reason*"])


def test_module_fixture_emit_is_validated_with_its_first_test(
    pytester: pytest.Pytester,
) -> None:
    result = _run(
        pytester,
        """
@pytest.fixture(scope="module")
def seedless(tmp_path_factory):
    dest = tmp_path_factory.mktemp("seedless")
    write_seedless(dest)
    return dest


@pytest.mark.conformant_emits
def test_first(seedless):
    pass


@pytest.mark.conformant_emits
def test_second(seedless):
    pass
""",
    )

    result.assert_outcomes(failed=1, passed=1)
    result.stdout.fnmatch_lines(["FAILED test_emits.py::test_first*"])


def test_failing_body_is_reported_without_sweep(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
@pytest.mark.conformant_emits
def test_body_fails(tmp_path):
    write_seedless(tmp_path)
    assert 1 == 2, "the body's own failure"
""",
    )

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*the body's own failure*"])
    result.stdout.no_fnmatch_line("*fail conformance*")


def test_unmarked_test_is_not_swept(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
def test_seedless(tmp_path):
    write_seedless(tmp_path)
""",
    )

    result.assert_outcomes(passed=1)


def test_emit_edited_by_body_is_judged_as_edited(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
@pytest.mark.conformant_emits
def test_edited(tmp_path):
    write_spanning(tmp_path, None)
    with duckdb.connect(str(tmp_path / "run.duckdb")) as conn:
        conn.execute("DELETE FROM history")
""",
    )

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*emit fails conformance:*"])
