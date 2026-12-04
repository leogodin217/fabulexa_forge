#!/usr/bin/env python
"""
Demo: every membership read finds its table through the sidecar entry, and the
companion dictionary reads a table's family and kind from that entry.

1. The absent-pair error each membership builder and the reader's membership
   relation raise: the locator's `TableNotFoundError`, naming the
   `(owner, property)` pair, never a composed table name.
2. The family (`category`) and kind (`record_kind`) the dictionary reads from
   `Documentation.table_entry` for a records, a membership and the `history`
   table.
3. A sha256 digest of each README and manifest rendered over the recipe
   fixture by a dimensional and a source export, each with a junction over
   `membership__engine__queue__waiters` (Claim 15).

The demo resolves `tests/` from the current directory, so running it from the
worktree and from the main checkout (baseline code) renders the same fixture
through each checkout's own code; the section-3 digests must be equal.
`--digests-only` runs section 3 alone, for the baseline checkout, whose code
predates sections 1 and 2.

Sprint: as-of-rule-and-membership-locator
Phase: 4

Run from a checkout's root:
    uv run python \
        docs/sprints/as-of-rule-and-membership-locator/demos/phase_4_entry_locator.py
    uv run python <worktree>/docs/sprints/as-of-rule-and-membership-locator/demos/\
phase_4_entry_locator.py --digests-only
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge.cli import cmd_export  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

_FORK_PATH = "trunk"
_QUEUE_KIND = "engine__queue"
_ABSENT_PROPERTY = "absent_collection"

DIMENSIONAL_CONFIG = """\
mode: dimensional

dimensional:
  tables:
    - name: fact_queue_wait
      role: fact
      source:
        grain: membership
        kind: engine__queue
        property: waiters
      key: [queue_id, waiter_id]
      columns:
        - name: queue_id
          from: record_id
        - name: waiter_id
          from: member__waiter__id
        - name: priority
          from: elem__priority
"""

SOURCE_CONFIG = """\
mode: source

source:
  tables:
    - name: queue
      kind: engine__queue
    - name: queue_waiters
      membership:
        kind: engine__queue
        property: waiters
"""

#: Companion artifacts digested per export: every file whose name marks it a
#: README or a manifest.
_COMPANION_MARKERS = ("readme", "manifest")

#: The dictionary's membership `record_id` rewrite: the junction's owner
#: column carries it only when the source table's family reads "membership".
_MEMBERSHIP_RECORD_ID_REWRITE = "Id of the record that owns the collection."


def show_absent_pair_errors(emit_dir: Path) -> None:
    """Print the locator's error from each membership builder and the relation."""
    from fabulexa_forge.derivations.membership_events import (
        build_membership_events_sql,
        resolve_membership_columns,
    )
    from fabulexa_forge.derivations.membership_state_at import (
        build_membership_state_at_sql,
    )
    from fabulexa_forge.derivations.truncated_tape import (
        build_truncated_membership_sql,
    )
    from fabulexa_forge.reader import build_membership_relation_sql
    from fabulexa_forge.reader.sidecar import TableNotFoundError

    with open_emit(emit_dir) as emit:
        sidecar = emit.sidecar
        calls = {
            "resolve_membership_columns": lambda: resolve_membership_columns(
                sidecar, _QUEUE_KIND, _ABSENT_PROPERTY, ()
            ),
            "build_membership_events_sql": lambda: build_membership_events_sql(
                sidecar, _FORK_PATH, _QUEUE_KIND, _ABSENT_PROPERTY, ()
            ),
            "build_membership_state_at_sql": lambda: build_membership_state_at_sql(
                sidecar, _FORK_PATH, _QUEUE_KIND, _ABSENT_PROPERTY, (), 0
            ),
            "build_truncated_membership_sql": lambda: build_truncated_membership_sql(
                sidecar, _FORK_PATH, _QUEUE_KIND, _ABSENT_PROPERTY, 0
            ),
            "build_membership_relation_sql": lambda: build_membership_relation_sql(
                sidecar, _FORK_PATH, _QUEUE_KIND, _ABSENT_PROPERTY, {}
            ),
        }
        print("== 1. absent (owner, property) pair ==")
        expected = f"({_QUEUE_KIND}, {_ABSENT_PROPERTY})"
        for name, call in calls.items():
            try:
                call()
            except TableNotFoundError as exc:
                assert expected in str(exc), (name, str(exc))
                assert "membership__" not in str(exc), (name, str(exc))
                print(f"  {name}: TableNotFoundError: {exc}")
            else:
                raise AssertionError(f"{name} did not raise for the absent pair")


def show_table_entries(emit_dir: Path) -> None:
    """Print the family and kind the dictionary reads for three tables."""
    expected = {
        "records__patient": ("records", "patient"),
        "membership__engine__queue__waiters": ("membership", _QUEUE_KIND),
        "history": ("fixed", None),
    }
    print("== 2. family and kind from the sidecar entry ==")
    with open_emit(emit_dir) as emit:
        doc = emit.sidecar.documentation()
        for table_name, (category, kind) in expected.items():
            entry = doc.table_entry(table_name)
            assert (entry.category, entry.record_kind) == (category, kind), entry
            print(
                f"  {table_name}: category={entry.category}"
                f" record_kind={entry.record_kind}"
            )


def export_digests(emit_dir: Path, work: Path) -> dict[str, str]:
    """Run each export and digest its README and manifest artifacts.

    Returns:
        `<mode>/<artifact>` -> sha256 hex digest, in sorted order.
    """
    digests: dict[str, str] = {}
    for mode, body in (("dimensional", DIMENSIONAL_CONFIG), ("source", SOURCE_CONFIG)):
        config_path = work / f"{mode}.yaml"
        config_path.write_text(body, encoding="utf-8")
        out_dir = work / f"out_{mode}"
        out_dir.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            exit_code = cmd_export(emit_dir, config_path, out_dir, "csv")
        assert exit_code == 0, f"{mode} export exited {exit_code}"
        for path in sorted(out_dir.rglob("*")):
            name = path.name.lower()
            if path.is_file() and any(m in name for m in _COMPANION_MARKERS):
                rel = path.relative_to(out_dir).as_posix()
                digests[f"{mode}/{rel}"] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert any(k.startswith("dimensional/") for k in digests), digests
    assert any(k.startswith("source/") for k in digests), digests
    readme = (work / "out_source" / "source-readme.md").read_text(encoding="utf-8")
    assert _MEMBERSHIP_RECORD_ID_REWRITE in readme, "membership rewrite missing"
    return digests


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument(
        "--digests-only",
        action="store_true",
        help="Run section 3 alone (for the baseline checkout).",
    )
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        emit_dir = work / "emit"
        emit_dir.mkdir()
        build_recipe_emit(emit_dir)

        if not args.digests_only:
            show_absent_pair_errors(emit_dir)
            show_table_entries(emit_dir)

        print("== 3. README / manifest digests over the recipe fixture ==")
        print(f"  tests/ resolved from: {Path.cwd() / 'tests'}")
        for artifact, digest in export_digests(emit_dir, work).items():
            print(f"  {digest}  {artifact}")

    print("SUCCESS: membership tables and dictionary families read from the entry")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
