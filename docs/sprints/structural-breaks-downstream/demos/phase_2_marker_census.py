#!/usr/bin/env python
"""
Demo: the marker and the census.

1. Corrupting the bed world twice (`fabulexa-forge corrupt`) gives two
   `forge_corruption` marks, oldest first, each equal to its run's
   `defects.json` `code_version` and `config_fingerprint`.
2. A census-carrying emit (the bed world with its own recounted `row_census`)
   after `duplicate_rows`, `delete_rows` and `drop_events` gets a census equal
   to a recount of the written rows; the emptied series is absent.
3. A source whose `forge_corruption` member is malformed refuses `corrupt`
   (exit 1, the reader's message), and `--out` is never created.
4. The golden classifier: against the phase's start commit, every corrupter
   golden's `base.json` differs only by the added `forge_corruption` member
   (equal to its `defects.json`'s provenance), no golden carries a
   `row_census`, every `run.jsonl` and `defects.json` is byte-identical, and
   no other golden file moved.
5. The identity harness compares equal to the committed baseline.

Exits non-zero on any step that does not hold.

Sprint: structural-breaks-downstream
Phase: 2

Run from the worktree root:
    uv run python \
        docs/sprints/structural-breaks-downstream/demos/phase_2_marker_census.py
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge import cli  # noqa: E402

_SPRINT_DIR = _REPO_ROOT / "docs" / "sprints" / "structural-breaks-downstream"
_START_COMMIT = "d838b37"
_GOLDEN_ROOT = Path("tests") / "corrupters" / "golden"
_TIMEOUT_SECONDS = 300

TYPO_CONFIG = """
seed: 1
operations:
  - kind: mutate_cells
    name: typo_patient_name
    target:
      table: records__patient
      columns: [prop__name]
    amount: { rate: 1.0 }
    mutation: { kind: typo }
"""
"""A typo on an author column: impact none, so its output can be corrupted again."""

CENSUS_CONFIG = """
seed: 1
operations:
  - kind: duplicate_rows
    target: { table: records__doctor }
    amount: { count: 1 }
  - kind: delete_rows
    target: { table: records__staff }
    amount: { count: 1 }
  - kind: drop_events
    target:
      table: history
      where: { kind: team, property: shift }
    amount: { rate: 1.0 }
"""
"""Row-count-changing operations; the drop empties the team/shift series."""


def _corrupt(source: Path, config_yaml: str, out_dir: Path) -> tuple[int, str]:
    """Run `fabulexa-forge corrupt` in process; return (exit code, stderr)."""
    config_path = out_dir.parent / f"{out_dir.name}.yaml"
    config_path.write_text(config_yaml, encoding="utf-8")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(io.StringIO()):
        code = cli.main(
            [
                "corrupt",
                str(source),
                "--config",
                str(config_path),
                "--out",
                str(out_dir),
            ]
        )
    return code, stderr.getvalue()


def _load(path: Path) -> dict[str, object]:
    """A JSON file's object."""
    loaded: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def _dump(sidecar: dict[str, object]) -> str:
    """A sidecar in the writer's formatting."""
    return json.dumps(sidecar, sort_keys=True, indent=2) + "\n"


def _provenance(defects_json: Path) -> dict[str, object]:
    """A run's mark as its defects.json names it."""
    defects = _load(defects_json)
    return {
        "code_version": defects["code_version"],
        "config_fingerprint": defects["config_fingerprint"],
    }


def _bed_world(root: Path) -> Path:
    """Build the bed world under `root/src`."""
    source = root / "src"
    source.mkdir()
    build_recipe_emit(source)
    return source


def two_runs_two_marks() -> bool:
    """Two corrupt runs give two marks, oldest first, each its run's."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        source = _bed_world(root)
        once, twice = root / "once", root / "twice"
        codes = (
            _corrupt(source, TYPO_CONFIG, once)[0],
            _corrupt(once, TYPO_CONFIG.replace("seed: 1", "seed: 2"), twice)[0],
        )
        marks = _load(twice / "base.json")["forge_corruption"]
        expected = [
            _provenance(once / "defects.json"),
            _provenance(twice / "defects.json"),
        ]
        first_kept = _load(once / "base.json")["forge_corruption"] == expected[:1]
    print(f"  exit codes: {codes}")
    print(f"  marks: {json.dumps(marks)}")
    print(f"  equal to the two defects.json, oldest first: {marks == expected}")
    print(f"  first run's single mark unchanged: {first_kept}")
    return codes == (0, 0) and marks == expected and first_kept


def _recount(emit_dir: Path) -> dict[str, object]:
    """The contract's row_census derivation over an emit's run.duckdb."""
    conn = duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True)
    try:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT table_name FROM information_schema.tables ORDER BY table_name"
            ).fetchall()
        ]
        table_rows: dict[str, int] = {}
        for name in names:
            counted = conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()
            assert counted is not None
            table_rows[name] = counted[0]
        series: dict[str, dict[str, dict[str, int]]] = {}
        for kind, prop, rows, records in conn.execute(
            "SELECT kind, property, count(*), count(DISTINCT record_id)"
            " FROM history GROUP BY kind, property ORDER BY kind, property"
        ).fetchall():
            series.setdefault(kind, {})[prop] = {"records": records, "rows": rows}
    finally:
        conn.close()
    return {"trunk": {"history_series": series, "table_rows": table_rows}}


def census_recounted() -> bool:
    """A census-carrying emit's corrupted census equals a recount of its rows."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        source = _bed_world(root)
        sidecar = _load(source / "base.json")
        sidecar["row_census"] = _recount(source)
        (source / "base.json").write_text(_dump(sidecar), encoding="utf-8")
        out_dir = root / "out"
        code, stderr = _corrupt(source, CENSUS_CONFIG, out_dir)
        if code != 0:
            print(f"  corrupt exit {code}: {stderr.strip()}")
            return False
        written = _load(out_dir / "base.json")["row_census"]
        recount = _recount(out_dir)
    assert isinstance(written, dict)
    before = sidecar["row_census"]
    assert isinstance(before, dict)
    team_before = sorted(before["trunk"]["history_series"]["team"])
    team_after = sorted(written["trunk"]["history_series"]["team"])
    print(f"  source table_rows:  {json.dumps(before['trunk']['table_rows'])}")
    print(f"  written table_rows: {json.dumps(written['trunk']['table_rows'])}")
    print(f"  team series before/after: {team_before} -> {team_after}")
    print(f"  written census equals the recount: {written == recount}")
    print(f"  differs from the source's: {written != before}")
    return written == recount and written != before and "shift" not in team_after


def malformed_member_refuses() -> bool:
    """A malformed forge_corruption member refuses corrupt before any work."""
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        source = _bed_world(root)
        sidecar = _load(source / "base.json")
        sidecar["forge_corruption"] = [{"code_version": "0.1.0"}]
        (source / "base.json").write_text(_dump(sidecar), encoding="utf-8")
        out_dir = root / "out"
        code, stderr = _corrupt(source, TYPO_CONFIG, out_dir)
        created = out_dir.exists()
    print(f"  exit {code}; stderr: {stderr.strip()}")
    print(f"  --out created: {created}")
    return code == 1 and "forge_corruption entry 0" in stderr and not created


def _git(*args: str) -> subprocess.CompletedProcess[bytes]:
    """Run git in the repo root, capturing bytes."""
    return subprocess.run(
        ["git", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )


def _at_start(path: Path) -> bytes:
    """A file's bytes at the phase's start commit."""
    result = _git("show", f"{_START_COMMIT}:{path.as_posix()}")
    assert result.returncode == 0, result.stderr.decode()
    return result.stdout


def _base_json_only_marked(case: Path) -> bool:
    """The case's base.json equals its start-commit bytes plus exactly one
    forge_corruption member equal to its defects.json's provenance."""
    before = _at_start(case / "base.json")
    after = _load(_REPO_ROOT / case / "base.json")
    if "row_census" in after or b'"row_census"' in before:
        return False
    mark = after.pop("forge_corruption", None)
    expected = [_provenance(_REPO_ROOT / case / "defects.json")]
    return mark == expected and _dump(after).encode() == before


def goldens_classified() -> bool:
    """Every golden diff since the start commit is a base.json gaining only the mark."""
    changed = (
        _git("diff", "--name-only", _START_COMMIT, "--", _GOLDEN_ROOT.as_posix())
        .stdout.decode()
        .split()
    )
    untracked = (
        _git(
            "ls-files", "--others", "--exclude-standard", "--", _GOLDEN_ROOT.as_posix()
        )
        .stdout.decode()
        .split()
    )
    cases = sorted(
        path for path in (_REPO_ROOT / _GOLDEN_ROOT).iterdir() if path.is_dir()
    )
    leftover = [name for name in changed if not name.endswith("/base.json")]
    unmarked: list[str] = []
    moved: list[str] = []
    for case_dir in cases:
        case = case_dir.relative_to(_REPO_ROOT)
        if not _base_json_only_marked(case):
            unmarked.append(case.name)
        for name in ("run.jsonl", "defects.json"):
            if (case_dir / name).read_bytes() != _at_start(case / name):
                moved.append(f"{case.name}/{name}")
    print(f"  golden cases: {len(cases)}; changed files: {len(changed)}")
    print(f"  base.json differing by more than the mark: {unmarked or 'none'}")
    print(f"  run.jsonl / defects.json moved: {moved or 'none'}")
    print(
        f"  other changed or untracked golden files: {leftover + untracked or 'none'}"
    )
    return (
        len(changed) == len(cases)
        and not leftover
        and not untracked
        and not unmarked
        and not moved
    )


def identity_compares_equal() -> bool:
    """The identity harness compares equal to the committed baseline."""
    harness = _SPRINT_DIR / "demos" / "identity_harness.py"
    result = subprocess.run(
        [sys.executable, str(harness), "compare"],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )
    print(f"  compare: exit {result.returncode}")
    for line in result.stdout.splitlines():
        print(f"    {line}")
    return result.returncode == 0


def main() -> int:
    steps = (
        ("1. two corrupt runs, two marks", two_runs_two_marks),
        ("2. census recounted after row changes", census_recounted),
        ("3. a malformed member refuses corrupt", malformed_member_refuses),
        ("4. golden diff classified", goldens_classified),
        ("5. identity harness compares equal", identity_compares_equal),
    )
    failed = []
    for title, step in steps:
        print(title)
        if not step():
            failed.append(title)
    if failed:
        print(f"FAIL: {', '.join(failed)}")
        return 1
    print(
        "SUCCESS: marks appended, census recounted, malformed refused, goldens marked"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
