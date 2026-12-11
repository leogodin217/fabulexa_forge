#!/usr/bin/env python
"""
Demo: the two QA tools on synthetic inputs, then the committed facts pages.

  (a) `tools/qa/emit_facts.py`'s `collect_emit_facts` runs on the three
      `tests/_support/capacity_origin_worlds.py` worlds: the gated `server` is
      gated and `desk` is not; the `trip` origin is `rate_per` with link
      `rider` (its column `prop__rider`); the shared queue's `shared_by` is
      ("zone", "skill").
  (b) `tools/qa/readme_sql.py`'s `check_readme` runs on a tiny dataset built
      here: a clean README has no finding, a README whose `-- expect: no rows`
      block returns a row has one, and a README naming an unknown column has
      one.
  (c) The nine committed facts pages exist under `facts/`, each naming the
      supported version and a null `forked_at`, and `facts/break-list.md`
      exists. One summary line per world.

Needs no emit. Exit 0 only when every claim holds.

Sprint: format-19-examples
Phase: 1

Run from the worktree root:
  uv run python docs/sprints/format-19-examples/demos/phase_1_emits_and_checks.py
"""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests"))

from _support.capacity_origin_worlds import (  # noqa: E402
    write_gated_world,
    write_rate_per_world,
    write_shared_queue_world,
)

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

FACTS_DIR = ROOT / "docs" / "sprints" / "format-19-examples" / "facts"
WORLDS = (
    "nhs",
    "parent-child",
    "retail",
    "ride-sharing",
    "ride-sharing-marketplace",
    "saas-billing",
    "security-logs",
    "saas",
    "shipping",
)

#: The tiny dataset: one fact table of two rows.
DATASET_SQL = """
CREATE TABLE fact_x (id VARCHAR, n BIGINT);
INSERT INTO fact_x VALUES ('a', 1), ('b', 2);
"""

READMES = {
    "clean": (
        "# Clean\n\nEach `fact_x.n` is positive.\n\n"
        "```sql\nSELECT id, n FROM fact_x;\n```\n\n"
        "```sql\n-- expect: no rows\nSELECT * FROM fact_x WHERE n <= 0;\n```\n"
    ),
    "expectation": (
        "# Broken invariant\n\n"
        "```sql\n-- expect: no rows\nSELECT * FROM fact_x WHERE n > 1;\n```\n"
    ),
    "unknown-column": "# Names\n\nEach `fact_x.missing_col` is named.\n",
}


def load_tool(name: str) -> ModuleType:
    """`tools/qa/<name>.py` loaded as a module; its directory on `sys.path` so
    it imports its siblings."""
    path = ROOT / "tools" / "qa" / f"{name}.py"
    sys.path.append(str(path.parent))
    spec = importlib.util.spec_from_file_location(f"qa_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def world_types(
    emit_facts: ModuleType, scratch: Path, write: Callable[[Path], None]
) -> dict[str, Any]:
    """type name -> facts of `write`'s world, built under `scratch`."""
    emit_dir = scratch / write.__name__
    emit_dir.mkdir()
    write(emit_dir)
    return {t.name: t for t in emit_facts.collect_emit_facts(emit_dir).types}


def demo_emit_facts(emit_facts: ModuleType, scratch: Path) -> None:
    """(a) the three capacity/origin worlds' facts."""
    gated = world_types(emit_facts, scratch, write_gated_world)
    assert gated["server"].gated is True
    assert gated["desk"].gated is False
    print("(a) gated world: server gated, desk not gated")

    rate_per = world_types(emit_facts, scratch, write_rate_per_world)
    assert rate_per["trip"].origins == (
        ("rate_per:trip_requests", "rate_per", "prop__rider"),
    )
    print("(a) rate_per world: trip origin rate_per, link rider (prop__rider)")

    shared = world_types(emit_facts, scratch, write_shared_queue_world)
    for name in ("nurse", "doctor"):
        assert shared[name].shared_by == ("zone", "skill")
    print("(a) shared-queue world: nurse and doctor shared_by ('zone', 'skill')")


def demo_readme_sql(readme_sql: ModuleType, scratch: Path) -> None:
    """(b) the three READMEs on the tiny dataset."""
    dataset = scratch / "tiny.duckdb"
    with duckdb.connect(str(dataset)) as con:
        con.execute(DATASET_SQL)
    causes = {}
    for name, text in READMES.items():
        readme = scratch / f"{name}.md"
        readme.write_text(text, encoding="utf-8")
        causes[name] = [f.cause for f in readme_sql.check_readme(dataset, readme)]
    assert causes == {
        "clean": [],
        "expectation": ["expected no rows, got 1: ('b', 2)"],
        "unknown-column": ["unknown column fact_x.missing_col"],
    }, causes
    for name, found in causes.items():
        print(f"(b) {name}: {found or 'no findings'}")


def demo_facts_pages() -> None:
    """(c) the committed facts pages and the break list."""
    version_line = f"- base format {SUPPORTED_BASE_FORMAT_VERSION}\n"
    for world in WORLDS:
        page_path = FACTS_DIR / f"{world}.md"
        assert page_path.is_file(), f"missing facts page {page_path}"
        page = page_path.read_text(encoding="utf-8")
        assert version_line in page, f"{world}: no supported-version line"
        assert "forked_at null" in page, f"{world}: no null forked_at"
        tables = sum(1 for line in page.splitlines() if line.startswith("| `"))
        print(
            f"(c) {world}: base format {SUPPORTED_BASE_FORMAT_VERSION}, "
            f"forked_at null, {tables} census and membership rows"
        )
    assert (FACTS_DIR / "break-list.md").is_file(), "missing facts/break-list.md"
    print("(c) facts/break-list.md exists")


def main() -> int:
    """Run (a), (b) and (c); exit 0 only when every claim holds."""
    emit_facts = load_tool("emit_facts")
    readme_sql = load_tool("readme_sql")
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        demo_emit_facts(emit_facts, scratch)
        demo_readme_sql(readme_sql, scratch)
    demo_facts_pages()
    print(
        "SUCCESS: both tools hold on synthetic inputs; nine facts pages and the "
        "break list are committed"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
