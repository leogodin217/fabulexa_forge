"""The conformance sweep plugin: every test judged, the negative marker, attribution,
kept verdicts, unreadable emits, and the session's environment."""

from __future__ import annotations

from typing import TYPE_CHECKING

# Loaded before pytester's in-process runs: each run's sys.modules snapshot drops
# what the run imported, and duckdb's C extension cannot be imported a second time.
import duckdb  # noqa: F401
import pytest

from _support import conformance_sweep
from _support.conformant import failing_checks

if TYPE_CHECKING:
    from pathlib import Path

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


def write_room(dest, status, history):
    write_positional_emit(
        dest,
        records={"room": (_COLS, [("trunk", "p1", 0, True, None, 0, 0, status)])},
        history=history,
    )
    return dest


def write_seeded(dest, status="new"):
    return write_room(dest, status, [("trunk", "room", "p1", "status", 0, status)])


def write_seedless(dest):
    # A tracked property with no creation seed: fails C11 and C13.
    return write_room(dest, "new", [])


@pytest.fixture
def new_dir(tmp_path_factory):
    return lambda: tmp_path_factory.mktemp("emit")
"""


@pytest.fixture(autouse=True)
def _no_kept_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start each test with no verdict kept: an in-process run shares the plugin
    module, and so its verdicts, with the session running this file."""
    monkeypatch.setattr(conformance_sweep, "_verdicts", {})


@pytest.fixture
def validated(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The emits the sweep validates from here on, one entry per validation."""
    emits: list[Path] = []

    def counted(emit_dir: Path) -> set[str]:
        emits.append(emit_dir)
        return failing_checks(emit_dir)

    monkeypatch.setattr(conformance_sweep, "failing_checks", counted)
    return emits


def _run(pytester: pytest.Pytester, body: str) -> pytest.RunResult:
    """Write `body` under the shared header as one test module and run it."""
    pytester.makepyfile(test_emits=_HEADER + body)
    return pytester.runpytest("-p", "_support.conformance_sweep", "-p", "no:randomly")


def test_conformant_emit_passes(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
def test_spanning(tmp_path):
    write_spanning(tmp_path, None)
""",
    )

    result.assert_outcomes(passed=1)


def test_seedless_emit_fails_naming_checks_and_emit(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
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
        (
            "write_spanning(tmp_path, CONFLICTING_K01_ROW)",
            '{"C2", "C17", "C23"}',
            "passed",
        ),
        ("write_spanning(tmp_path, CONFLICTING_K01_ROW)", '{"C2"}', "failed"),
        ("write_spanning(tmp_path, None)", '{"C2", "C17", "C23"}', "failed"),
    ],
    ids=["exact-checks", "other-checks", "stale-marker"],
)
def test_nonconformant_marker_names_exactly_the_failing_checks(
    pytester: pytest.Pytester, builder: str, checks: str, outcome: str
) -> None:
    result = _run(
        pytester,
        f"""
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
@pytest.mark.nonconformant_emit(checks={"C2", "C17", "C23"})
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


def test_first(seedless):
    pass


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
def test_body_fails(tmp_path):
    write_seedless(tmp_path)
    assert 1 == 2, "the body's own failure"
""",
    )

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*the body's own failure*"])
    result.stdout.no_fnmatch_line("*fail conformance*")


def test_emit_written_with_a_defect_passes_unmarked(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
def test_defect(tmp_path):
    write_spanning(tmp_path, CONFLICTING_K01_ROW)
""",
    )

    result.assert_outcomes(passed=1)


def test_later_emit_in_one_directory_counts(
    pytester: pytest.Pytester, validated: list[Path]
) -> None:
    """A body that clears its emit and writes another is judged on the second."""
    result = _run(
        pytester,
        """
def test_repaired(tmp_path):
    write_seedless(tmp_path)
    (tmp_path / "run.duckdb").unlink()
    write_seeded(tmp_path)


def test_broken(tmp_path):
    write_seeded(tmp_path)
    (tmp_path / "run.duckdb").unlink()
    write_seedless(tmp_path)
""",
    )

    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["FAILED test_emits.py::test_broken*"])
    assert len(validated) == 2


def test_emit_written_in_a_teardown_is_refused(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
@pytest.fixture
def late(tmp_path):
    yield
    write_seeded(tmp_path)


def test_body(late):
    pass
""",
    )

    result.assert_outcomes(passed=1, errors=1)
    result.stdout.fnmatch_lines(["*test_body: write_emit in a teardown*"])


_UNREADABLE_EMITS = pytest.mark.parametrize(
    ("file", "refusal"),
    [
        ("base.json", "base.json"),
        ("run.duckdb", "run.duckdb could not be opened"),
    ],
)
"""Each file of an emit a body overwrites, and what the reader's refusal says."""


@_UNREADABLE_EMITS
def test_unreadable_emit_fails_unmarked(
    pytester: pytest.Pytester, file: str, refusal: str
) -> None:
    result = _run(
        pytester,
        f"""
def test_refused(tmp_path):
    write_seeded(tmp_path)
    (tmp_path / "{file}").write_text("not an emit's file")
""",
    )

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines([f"*: unreadable: *{refusal}*"])


@_UNREADABLE_EMITS
def test_unreadable_emit_passes_under_its_marker(
    pytester: pytest.Pytester, file: str, refusal: str
) -> None:
    result = _run(
        pytester,
        f"""
@pytest.mark.nonconformant_emit(checks={{"unreadable"}}, reason="{refusal}")
def test_refused(tmp_path):
    write_seeded(tmp_path)
    (tmp_path / "{file}").write_text("not an emit's file")
""",
    )

    result.assert_outcomes(passed=1)


def test_equal_emits_are_validated_once(
    pytester: pytest.Pytester, validated: list[Path]
) -> None:
    result = _run(
        pytester,
        """
def test_two(new_dir):
    write_seeded(new_dir())
    write_seeded(new_dir())


def test_third(new_dir):
    write_seeded(new_dir())
""",
    )

    result.assert_outcomes(passed=2)
    assert len(validated) == 1


def test_emit_with_a_different_row_is_validated(
    pytester: pytest.Pytester, validated: list[Path]
) -> None:
    result = _run(
        pytester,
        """
def test_rows(new_dir):
    write_seeded(new_dir(), "new")
    write_seeded(new_dir(), "old")
    write_seeded(new_dir(), "new")
""",
    )

    result.assert_outcomes(passed=1)
    assert len(validated) == 2


def test_kept_failure_fails_every_equal_emit(
    pytester: pytest.Pytester, validated: list[Path]
) -> None:
    result = _run(
        pytester,
        """
def test_first(tmp_path):
    write_seedless(tmp_path)


def test_second(tmp_path):
    write_seedless(tmp_path)
""",
    )

    result.assert_outcomes(failed=2)
    assert len(validated) == 1


def test_defect_verdict_is_neither_kept_nor_taken(
    pytester: pytest.Pytester, validated: list[Path]
) -> None:
    """The defect changes the database alone, so every emit here has one content."""
    result = _run(
        pytester,
        """
_CONFLICT = pytest.mark.nonconformant_emit(
    checks={"C2", "C17", "C23"}, reason="a conflicting k01 copy"
)


@_CONFLICT
def test_defect_before(tmp_path):
    write_spanning(tmp_path, CONFLICTING_K01_ROW)


def test_conformant(tmp_path):
    write_spanning(tmp_path, None)


@_CONFLICT
def test_defect_after(tmp_path):
    write_spanning(tmp_path, CONFLICTING_K01_ROW)
""",
    )

    result.assert_outcomes(passed=3)
    assert len(validated) == 3


@pytest.mark.parametrize("value", ["0", "many"])
def test_invalid_thread_count_is_not_the_emits(
    pytester: pytest.Pytester, validated: list[Path], value: str
) -> None:
    """A test about the variable is judged as if it were unset, whichever of two
    equal emits comes first, and a failing emit still fails on its own checks."""
    result = _run(
        pytester,
        f"""
@pytest.fixture
def bad_threads(monkeypatch):
    monkeypatch.setenv("FABULEXA_FORGE_DUCKDB_THREADS", "{value}")


def test_bad_threads_first(tmp_path, bad_threads):
    write_seeded(tmp_path)


def test_equal_emit(tmp_path):
    write_seeded(tmp_path)


def test_bad_threads_after_an_equal_emit(tmp_path, bad_threads):
    write_seeded(tmp_path)


def test_bad_threads_on_a_failing_emit(tmp_path, bad_threads):
    write_seedless(tmp_path)
""",
    )

    result.assert_outcomes(passed=3, failed=1)
    result.stdout.fnmatch_lines(["*emit fails conformance:*", "*C11: *", "*C13: *"])
    assert len(validated) == 2


def test_emit_edited_by_body_is_judged_as_edited(pytester: pytest.Pytester) -> None:
    result = _run(
        pytester,
        """
def test_unedited(tmp_path):
    write_spanning(tmp_path, None)


def test_edited(tmp_path):
    write_spanning(tmp_path, None)
    with duckdb.connect(str(tmp_path / "run.duckdb")) as conn:
        conn.execute("DELETE FROM history")
""",
    )

    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(
        ["*emit fails conformance:*", "FAILED test_emits.py::test_edited*"]
    )
