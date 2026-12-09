"""Tests for the fabulexa-forge CLI (Phase 6).

Covers:
- validate on the spanning fixture: exit 0, every check validate returns printed PASS
- validate on a spanning variant (c4_history_column_type): non-zero exit, C4 FAIL
  printed with its message
- validate on an emit stamped UNSUPPORTED_VERSION_SENTINEL: non-zero exit,
  UnsupportedBaseFormatVersionError
- validate on a missing directory: non-zero exit, EmitNotFoundError
- _print_check_result renders the messages (' — ...') and skips (' [skips: N]')
  branches when a validate run produces such CheckResults
- [project.scripts] fabulexa-forge entry resolves to cli:main
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from _support.sidecar_builder import UNSUPPORTED_VERSION_SENTINEL, Defect, write_emit
from reader._emit_helpers import MINIMAL_TYPES
from reader._fixtures_build import build_spanning, build_spanning_variant
from reader._spanning_variants import SPANNING_VARIANTS

from fabulexa_forge.cli import main
from fabulexa_forge.reader import conformance, open_emit
from fabulexa_forge.reader.errors import (
    UnsupportedBaseFormatVersionError,
)

_NONCONFORMING_VARIANT = "c4_history_column_type"
"""The spanning variant the non-conforming validate test runs on (fails C4 only)."""

# ---------------------------------------------------------------------------
# Session-scoped fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def cli_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Build the spanning fixture, one variant and a wrong-version emit once per
    session."""
    root = tmp_path_factory.mktemp("cli_fixtures")
    spanning = root / "spanning"
    spanning.mkdir()
    build_spanning(spanning)
    variant = next(
        v for v in SPANNING_VARIANTS if v.defect.name == _NONCONFORMING_VARIANT
    )
    nonconforming = root / _NONCONFORMING_VARIANT
    nonconforming.mkdir()
    build_spanning_variant(nonconforming, variant)
    wrong_version = root / "wrong_version"
    wrong_version.mkdir()
    write_emit(
        wrong_version,
        types=MINIMAL_TYPES,
        rows={},
        defect=Defect(name="unsupported_version", schema_valid=False),
        base_format_version=UNSUPPORTED_VERSION_SENTINEL,
    )
    return {
        "spanning": spanning,
        _NONCONFORMING_VARIANT: nonconforming,
        "wrong_version": wrong_version,
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_validate_conforming_exits_zero(
    cli_fixtures: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['validate', spanning]) returns 0 and prints PASS for every check
    validate returns."""
    with open_emit(cli_fixtures["spanning"]) as emit:
        checks = [r.check for r in conformance.validate(emit).results]
    exit_code = main(["validate", str(cli_fixtures["spanning"])])
    captured = capsys.readouterr()
    assert exit_code == 0
    for check in checks:
        assert f"  {check}: PASS\n" in captured.out
    assert f"PASS: all {len(checks)} checks passed" in captured.out


def test_validate_help_names_the_checks_validate_runs(
    cli_fixtures: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """The verb list and `validate --help` name the check range validate runs."""
    with open_emit(cli_fixtures["spanning"]) as emit:
        checks = [r.check for r in conformance.validate(emit).results]
    check_range = f"C1-{checks[-1]}"
    main(["--help"])
    verb_list = capsys.readouterr().out
    main(["validate", "--help"])
    verb_help = capsys.readouterr().out
    assert f"Run {check_range} conformance checks" in verb_list
    assert f"Run {check_range} conformance checks" in verb_help


def test_validate_nonconforming_exits_nonzero(
    cli_fixtures: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['validate', c4_history_column_type]) exits non-zero, printing C4's
    failure with its message."""
    exit_code = main(["validate", str(cli_fixtures[_NONCONFORMING_VARIANT])])
    captured = capsys.readouterr()
    assert exit_code != 0
    assert "  C4: FAIL  — " in captured.out
    assert "FAIL: 1 check(s) failed: C4" in captured.out


def test_validate_wrong_version_exits_nonzero(
    cli_fixtures: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['validate', wrong_version]) exits non-zero with UnsupportedBaseFormatVersionError."""
    exit_code = main(["validate", str(cli_fixtures["wrong_version"])])
    captured = capsys.readouterr()
    assert exit_code != 0
    exc = UnsupportedBaseFormatVersionError(UNSUPPORTED_VERSION_SENTINEL)
    assert str(exc) in captured.err


def test_validate_missing_dir_exits_nonzero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """main(['validate', missing_dir]) exits non-zero with EmitNotFoundError."""
    missing = tmp_path / "does_not_exist"
    exit_code = main(["validate", str(missing)])
    captured = capsys.readouterr()
    assert exit_code != 0
    # EmitNotFoundError message should appear in stderr
    assert "not found" in captured.err.lower() or "emit" in captured.err.lower()


def test_validate_prints_messages_and_skips(
    cli_fixtures: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A validate run whose results carry messages and skips renders both
    formatting branches: ' — {message}' and ' [skips: N]'."""
    import fabulexa_forge.cli as cli_mod
    from fabulexa_forge.reader.conformance import CheckResult, ConformanceReport
    from fabulexa_forge.reader.emit import Emit

    report = ConformanceReport(
        results=(
            CheckResult(
                check="C1",
                passed=True,
                messages=(),
                skips=("part one skipped", "part two skipped"),
            ),
            CheckResult(
                check="C2",
                passed=False,
                messages=("first failure detail",),
                skips=(),
            ),
        )
    )

    def _fake_validate(emit: Emit) -> ConformanceReport:
        return report

    monkeypatch.setattr(cli_mod, "validate", _fake_validate)
    exit_code = main(["validate", str(cli_fixtures["spanning"])])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "  C1: PASS  [skips: 2]" in captured.out
    assert "  C2: FAIL  — first failure detail" in captured.out
    assert "FAIL: 1 check(s) failed: C2" in captured.out


def test_validate_all_pass_with_skips_exits_zero(
    cli_fixtures: dict[str, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Skips are informational: an all-pass report with skips still exits 0."""
    import fabulexa_forge.cli as cli_mod
    from fabulexa_forge.reader.conformance import CheckResult, ConformanceReport
    from fabulexa_forge.reader.emit import Emit

    report = ConformanceReport(
        results=(
            CheckResult(
                check="C9",
                passed=True,
                messages=(),
                skips=("pin resolution skipped",),
            ),
        )
    )

    def _fake_validate(emit: Emit) -> ConformanceReport:
        return report

    monkeypatch.setattr(cli_mod, "validate", _fake_validate)
    exit_code = main(["validate", str(cli_fixtures["spanning"])])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "  C9: PASS  [skips: 1]" in captured.out
    assert "PASS: all 1 checks passed" in captured.out


def test_console_script_entry_resolves() -> None:
    """fabulexa-forge console script entry point resolves to cli:main."""
    pyproject_path = Path(__file__).parent.parent / "pyproject.toml"
    with pyproject_path.open("rb") as f:
        data = tomllib.load(f)
    scripts = data["project"]["scripts"]
    assert scripts["fabulexa-forge"] == "fabulexa_forge.cli:main"
