#!/usr/bin/env python
"""
Demo: the row-state-events fold at row grain, and source's per-copy event log.

1. Event counts. The bed world duplicated by `corrupt_emit` (`duplicate_rows`,
   `where: {record_id: ...}`, count 1) three ways: `t001` exact, `t001` with a
   `typo` on `prop__name` (the conflicting copy), and `a002` (the deactivated
   admission). Under each projection (`team`: `[name]`, `[]`, `[status, shift]`,
   `[name, status]`, change scope `[status, shift]`; `admission`: `[]` and
   `[ward]`, its only property, change scope `[]`) the duplicated record gives
   n·(1 + U + D) events: `t001` 2 `c` and 4 `u`, `a002` 2 `c` and 2 `d`
   (claim 38). Every row that differs from the clean world's fold is sorted
   into its cause: "copy" (the duplicated record's events once more, equal to
   its clean events) or "typo'd copy" (the same with `prop__name` its own
   row's typo). Anything else fails. Claim 39: each copy's events read its own
   row's `name`. Repeat runs give identical rows (as a multiset: the fold's
   declared order ties a record's copies, Decision 19).
2. Source's event log of `team` (audited `[name, status, shift]`) for `t001`:
   exact and typo'd copies give 2 `create` and 4 `update`, each copy's updates
   its own `status` / `shift` changes, no `update` holding `name`; the copies
   number in ordinal order (create rows carry their own `name`); two runs are
   byte-identical (claims 38, 55). The clean world's log gives 1 / 2.
3. The ordinal window: the fold profiled on one thread; every `ROW_NUMBER`
   window operator reports cardinality 0 on the clean bed world and on a
   2,000-record wide fold emit, and 2 on the `t001` copy (claim 59).
4. Fold-text goldens: every file under `tests/derivations/golden/` that phase
   2 moved since phase 1 is a `fold_sql/*/row_state_events__<kind>.sql`
   (decision 5, the builder's text); every file moved since phase 2 is decision
   5's named second move (phase 3: the recipe world's `row_state_events__team`
   and `state_at__team`) and its change is that move's cause: token by token
   against its phase-2 text, nothing removed or replaced, every insertion
   naming the new tracked property `headcount` (the fold's positional `_vN`
   aliases renumber around it); nothing else moved (the fold-identity goldens
   included).
5. The identity harness `compare` (all equal) and the fold-identity test.

Exits non-zero on any step that does not hold.

Sprint: fold-bed-world-recipes
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/fold-bed-world-recipes/demos/phase_2_fold_row_grain.py
"""

from __future__ import annotations

import csv
import difflib
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from derivations._fold_emits import write_wide_fold_emit  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.derivations.row_state_events import (  # noqa: E402
    build_row_state_events_sql,
    fold_row_column_names,
)
from fabulexa_forge.reader import open_emit  # noqa: E402

_HARNESS = Path(__file__).resolve().parent / "identity_harness.py"
_FOLD_IDENTITY_TEST = Path("tests") / "derivations" / "test_fold_identity.py"
_GOLDEN_ROOT = Path("tests") / "derivations" / "golden"
_PHASE_1_COMMIT = "3db09b4"
"""The phase-1 commit (the identity baseline)."""
_PHASE_2_COMMIT = "1f41378"
"""The phase-2 commit: goldens it moved since phase 1 are this phase's."""
_LATER_MOVES = frozenset(
    {
        f"{_GOLDEN_ROOT}/fold_sql/recipe/row_state_events__team.sql",
        f"{_GOLDEN_ROOT}/fold_sql/recipe/state_at__team.sql",
    }
)
"""Decision 5's second move: phase 3 regenerates the recipe world's two team
fold texts (the new tracked property). Any other golden moved since phase 2
is unexplained."""
_LATER_CAUSE = "headcount"
"""The second move's cause: `team`'s new tracked property. Each edit phase 3
made to a later-moved golden's text is an insertion naming it."""
_SQL_TOKEN = re.compile(r'"[^"]*"|\'[^\']*\'|\w+|[^\s\w]')
_FOLD_ALIAS = re.compile(r'"_v\d+"')
_TIMEOUT_SECONDS = 600
_FORK = "trunk"

_TEAM_PROJECTIONS: tuple[tuple[str, ...], ...] = (
    ("name",),
    (),
    ("status", "shift"),
    ("name", "status"),
)
_TEAM_SCOPE = frozenset({"status", "shift"})
_ADMISSION_PROJECTIONS: tuple[tuple[str, ...], ...] = ((), ("ward",))

_LOG_CONFIG = """
mode: source
source:
  events:
    name: team_log
    sources:
      - kind: team
        only: [name, status, shift]
"""


def duplicate(record_id: str, table: str, *, typo: bool) -> CorruptConfig:
    """One `duplicate_rows` of `record_id` (count 1), with a `prop__name`
    typo on the copy when `typo`."""
    target: dict[str, Any] = {"table": table, "where": {"record_id": record_id}}
    operation: dict[str, Any] = {
        "kind": "duplicate_rows",
        "target": target,
        "amount": {"count": 1},
    }
    if typo:
        target["columns"] = ["prop__name"]
        operation["mutation"] = {"kind": "typo"}
    return CorruptConfig.model_validate({"seed": 7, "operations": [operation]})


def build_worlds(root: Path) -> dict[str, Path]:
    """The clean bed world and its three duplicated bundles, by name."""
    clean = root / "clean"
    clean.mkdir()
    build_recipe_emit(clean)
    configs = {
        "exact": duplicate("t001", "records__team", typo=False),
        "typo": duplicate("t001", "records__team", typo=True),
        "deactivated": duplicate("a002", "records__admission", typo=False),
    }
    worlds = {"clean": clean}
    for name, config in configs.items():
        with open_emit(clean) as emit:
            corrupt_emit(emit, config, root / name)
        worlds[name] = root / name
    return worlds


def fold_sql(
    emit_dir: Path,
    kind: str,
    projection: tuple[str, ...],
    scope: frozenset[str],
    *,
    with_row_ordinal: bool,
) -> str:
    """The ordered fold text of `kind` over `emit_dir`."""
    with open_emit(emit_dir) as emit:
        return build_row_state_events_sql(
            emit.sidecar,
            _FORK,
            kind,
            frozenset(projection),
            scope,
            ordered=True,
            with_row_ordinal=with_row_ordinal,
            reconcile=None,
        )


def fold_rows(
    emit_dir: Path,
    kind: str,
    projection: tuple[str, ...],
    scope: frozenset[str],
    *,
    with_row_ordinal: bool,
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """The fold's column names and its ordered rows."""
    sql = fold_sql(emit_dir, kind, projection, scope, with_row_ordinal=with_row_ordinal)
    with open_emit(emit_dir) as emit:
        names = fold_row_column_names(emit.sidecar, kind, frozenset(projection))
        rows = [tuple(row) for row in emit.query(sql, ())]
    return names, rows


def copy_value(emit_dir: Path, record_id: str) -> str:
    """The typo'd copy's `prop__name`: the value of `record_id`'s rows that
    the clean world does not hold."""
    with open_emit(emit_dir) as emit:
        names = [
            row[0]
            for row in emit.query(
                'SELECT "prop__name" FROM "records__team" WHERE "record_id" = ?',
                (record_id,),
            )
        ]
    (typo,) = set(names) - {"Alpha"}
    return str(typo)


def sort_differences(
    clean: list[tuple[Any, ...]],
    duplicated: list[tuple[Any, ...]],
    record_id: str,
    name_index: int | None,
    typo: str | None,
) -> tuple[Counter[str], list[tuple[Any, ...]]]:
    """Sort every row that differs between the two folds into its cause.

    Returns:
        (count per cause, the rows no cause explains).
    """
    removed = Counter(clean) - Counter(duplicated)
    added = Counter(duplicated) - Counter(clean)
    record_clean = Counter(row for row in clean if row[0] == record_id)
    causes: Counter[str] = Counter()
    unexplained: list[tuple[Any, ...]] = list(removed.elements())
    for row in added.elements():
        if row in record_clean:
            record_clean[row] -= 1
            record_clean += Counter()
            causes["copy"] += 1
            continue
        if typo is not None and name_index is not None and row[name_index] == typo:
            restored = (*row[:name_index], "Alpha", *row[name_index + 1 :])
            if restored in record_clean:
                record_clean[restored] -= 1
                record_clean += Counter()
                causes["typo'd copy"] += 1
                continue
        unexplained.append(row)
    # Every clean event of the record must have its copy (n·(1 + U + D)).
    unexplained.extend(record_clean.elements())
    return causes, unexplained


def check_counts(worlds: dict[str, Path]) -> bool:
    """Step 1: counts, difference causes, claim 39, determinism."""
    print("== 1. event counts of the duplicated record (fold, with_row_ordinal=False)")
    cases = [
        ("exact", "team", "t001", _TEAM_PROJECTIONS, _TEAM_SCOPE, {"c": 2, "u": 4}),
        ("typo", "team", "t001", _TEAM_PROJECTIONS, _TEAM_SCOPE, {"c": 2, "u": 4}),
        (
            "deactivated",
            "admission",
            "a002",
            _ADMISSION_PROJECTIONS,
            frozenset[str](),
            {"c": 2, "d": 2},
        ),
    ]
    ok = True
    typo = copy_value(worlds["typo"], "t001")
    for world, kind, record_id, projections, scope, want in cases:
        for projection in projections:
            names, rows = fold_rows(
                worlds[world], kind, projection, scope, with_row_ordinal=False
            )
            _, clean = fold_rows(
                worlds["clean"], kind, projection, scope, with_row_ordinal=False
            )
            _, again = fold_rows(
                worlds[world], kind, projection, scope, with_row_ordinal=False
            )
            ops = Counter(row[3] for row in rows if row[0] == record_id)
            name_index = names.index("prop__name") if "prop__name" in names else None
            causes, unexplained = sort_differences(
                clean,
                rows,
                record_id,
                name_index,
                typo if world == "typo" else None,
            )
            # The declared order ties a record's copies (Decision 19), so a
            # repeat run is compared as a multiset.
            repeat = sorted(rows, key=repr) == sorted(again, key=repr)
            holds = dict(ops) == want and not unexplained and repeat
            ok &= holds
            print(
                f"[{'ok' if holds else 'FAIL'}] {world:<11} {record_id}"
                f" {list(projection)!s:<18} ops {dict(sorted(ops.items()))}"
                f" differences {dict(causes)} unexplained {len(unexplained)}"
                f" repeat-identical {repeat}"
            )
            for row in unexplained:
                print(f"      unexplained: {row}")
    ok &= check_own_row_names(worlds["typo"], typo)
    return ok


def check_own_row_names(emit_dir: Path, typo: str) -> bool:
    """Claim 39: on the typo'd copy, each copy's events read its own row's
    `name` (grouped by `row_ordinal`)."""
    names, rows = fold_rows(
        emit_dir, "team", ("name",), _TEAM_SCOPE, with_row_ordinal=True
    )
    name_index = names.index("prop__name")
    by_copy: dict[int, set[str]] = {}
    for row in rows:
        if row[0] == "t001" and row[3] != "d":
            by_copy.setdefault(row[-1], set()).add(row[name_index])
    holds = sorted(by_copy.values(), key=sorted) == sorted(
        [{"Alpha"}, {typo}], key=sorted
    )
    print(
        f"[{'ok' if holds else 'FAIL'}] typo'd t001: name per copy"
        f" {dict(sorted(by_copy.items()))} (own row's value, typo {typo!r})"
    )
    return holds


def export_log(emit_dir: Path, out: Path, config: Path) -> list[dict[str, str]]:
    """Export the team log over `emit_dir`; its rows as read from the CSV."""
    forge = Path(sys.executable).parent / "fabulexa-forge"
    out.mkdir()
    result = subprocess.run(
        [str(forge), "export", str(emit_dir), str(config), str(out), "--fmt", "csv"],
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    with (out / "team_log.csv").open(newline="") as handle:
        return list(csv.DictReader(handle))


def check_log(worlds: dict[str, Path], root: Path) -> bool:
    """Step 2: source's event log of t001, clean, exact and typo'd."""
    print("== 2. source's event log of team (audited [name, status, shift]), t001")
    config = root / "log.yaml"
    config.write_text(_LOG_CONFIG)
    want = {"clean": (1, 2), "exact": (2, 4), "typo": (2, 4)}
    ok = True
    for world, (creates, updates) in want.items():
        rows = export_log(worlds[world], root / f"log-{world}", config)
        again = export_log(worlds[world], root / f"log-{world}-again", config)
        mine = [row for row in rows if row["item_id"] == "t001"]
        events = Counter(row["event"] for row in mine)
        update_keys = [
            sorted(json.loads(row["changes"]))
            for row in mine
            if row["event"] == "update"
        ]
        create_names = [
            json.loads(row["changes"])["name"][1]
            for row in mine
            if row["event"] == "create"
        ]
        holds = (
            events == Counter({"create": creates, "update": updates})
            and all(keys and set(keys) <= {"status", "shift"} for keys in update_keys)
            and create_names == sorted(create_names)
            and rows == again
        )
        ok &= holds
        print(
            f"[{'ok' if holds else 'FAIL'}] {world:<6} {dict(events)}"
            f" update keys {update_keys} create names (id order) {create_names}"
            f" byte-identical rerun {rows == again}"
        )
    return ok


def window_cardinalities(emit_dir: Path, sql: str, profile: Path) -> list[int]:
    """The fold profiled on one thread: each ROW_NUMBER window's cardinality."""
    conn = duckdb.connect(str(emit_dir / "run.duckdb"), read_only=True)
    try:
        conn.execute("SET threads = 1")
        conn.execute("PRAGMA enable_profiling = 'json'")
        conn.execute(f"SET profiling_output = '{profile}'")
        conn.execute(sql).fetchall()
    finally:
        conn.close()
    found: list[int] = []
    stack = [json.loads(profile.read_text())]
    while stack:
        node = stack.pop()
        projections = str(node.get("extra_info", {}).get("Projections", ""))
        if node.get("operator_name") == "WINDOW" and "ROW_NUMBER()" in projections:
            found.append(int(node["operator_cardinality"]))
        stack.extend(node.get("children", []))
    return found


def check_window(worlds: dict[str, Path], root: Path) -> bool:
    """Step 3: the ordinal window touches only repeated rows."""
    print("== 3. the ordinal window's cardinality (one thread)")
    wide = root / "wide"
    wide.mkdir()
    names = write_wide_fold_emit(
        wide,
        kind="host",
        records=2000,
        tracked_count=4,
        changes_per_property=3,
        seed=59,
    )
    cases = [
        ("clean bed world, team", worlds["clean"], "team", _TEAM_SCOPE, 0),
        ("2,000-record wide emit, host", wide, "host", frozenset(names), 0),
        ("t001 exact copy, team", worlds["exact"], "team", _TEAM_SCOPE, 2),
    ]
    ok = True
    for label, emit_dir, kind, scope, want in cases:
        sql = fold_sql(
            emit_dir, kind, tuple(sorted(scope)), scope, with_row_ordinal=True
        )
        found = window_cardinalities(emit_dir, sql, root / "profile.json")
        holds = bool(found) and all(count == want for count in found)
        ok &= holds
        print(
            f"[{'ok' if holds else 'FAIL'}] {label}: ROW_NUMBER windows {found}"
            f" (want each {want})"
        )
    return ok


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    """Run `command` from the repo root, capturing its output."""
    return subprocess.run(
        command,
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=_TIMEOUT_SECONDS,
    )


def moved_goldens(*revisions: str) -> list[str]:
    """Every golden that differs between `revisions` (one: it and the tree)."""
    return run(
        ["git", "diff", "--name-only", *revisions, "--", str(_GOLDEN_ROOT)]
    ).stdout.split()


def sql_tokens(text: str) -> list[str]:
    """`text`'s SQL tokens, the fold's positional `"_vN"` aliases as one."""
    return [
        '"_v#"' if _FOLD_ALIAS.fullmatch(token) else token
        for token in _SQL_TOKEN.findall(text)
    ]


def unexplained_edits(old: str, new: str) -> list[str]:
    """Every edit from `old` to `new` that is not an insertion naming the new
    tracked property, rendered as `<op>: <old tokens> => <new tokens>`."""
    before, after = sql_tokens(old), sql_tokens(new)
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    return [
        f"{op}: {' '.join(before[i1:i2])} => {' '.join(after[j1:j2])}"
        for op, i1, i2, j1, j2 in matcher.get_opcodes()
        if op != "equal"
        and not (
            op == "insert" and any(_LATER_CAUSE in token for token in after[j1:j2])
        )
    ]


def later_move_edits(path: str) -> list[str]:
    """`path`'s unexplained edits since phase 2 (its working-tree text against
    its phase-2 text)."""
    old = run(["git", "show", f"{_PHASE_2_COMMIT}:{path}"]).stdout
    new = (_REPO_ROOT / path).read_text(encoding="utf-8")
    return unexplained_edits(old, new)


def check_goldens() -> bool:
    """Step 4: every golden phase 2 moved is a row-state fold text; every
    later move is decision 5's named second move."""
    print("== 4. goldens moved since phase 1 (decision 5)")
    moved = moved_goldens(_PHASE_1_COMMIT, _PHASE_2_COMMIT)
    builder_text = [
        path
        for path in moved
        if path.startswith(f"{_GOLDEN_ROOT}/fold_sql/")
        and Path(path).name.startswith("row_state_events__")
    ]
    leftover = sorted(set(moved) - set(builder_text))
    later = moved_goldens(_PHASE_2_COMMIT)
    leftover += sorted(set(later) - _LATER_MOVES)
    for path in builder_text:
        print(f"      builder text (Decision 19's spine): {path}")
    for path in sorted(set(later) & _LATER_MOVES):
        edits = later_move_edits(path)
        if edits:
            leftover.append(path)
            for edit in edits:
                print(f"      UNEXPLAINED edit in {path}: {edit[:200]}")
            continue
        print(f"      later, phase 3 (only {_LATER_CAUSE} inserted): {path}")
    for path in leftover:
        print(f"      UNEXPLAINED: {path}")
    holds = bool(builder_text) and not leftover
    print(
        f"[{'ok' if holds else 'FAIL'}] {len(builder_text)} fold-text goldens"
        f" moved, {len(leftover)} unexplained"
    )
    return holds


def step(title: str, result: subprocess.CompletedProcess[str]) -> bool:
    """Print `title` with `result`'s outcome; True when it exited 0."""
    print(f"[{'ok' if result.returncode == 0 else 'FAIL'}] {title}")
    for line in result.stdout.splitlines()[-3:]:
        print(f"      {line}")
    if result.returncode != 0:
        print(result.stderr[-2000:])
    return result.returncode == 0


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        worlds = build_worlds(root)
        ok = check_counts(worlds)
        ok &= check_log(worlds, root)
        ok &= check_window(worlds, root)
    ok &= check_goldens()
    print("== 5. identity")
    ok &= step(
        "identity harness: compare",
        run([sys.executable, str(_HARNESS), "compare"]),
    )
    ok &= step(
        "fold-identity goldens: equal",
        run([sys.executable, "-m", "pytest", str(_FOLD_IDENTITY_TEST), "-q"]),
    )
    if not ok:
        print("FAILED: see the lines marked FAIL above")
        return 1
    print(
        "SUCCESS: n·(1 + U + D) under every projection, every difference"
        " explained; per-copy event log; ordinal window 0 / 0 / 2;"
        " identity holds"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
