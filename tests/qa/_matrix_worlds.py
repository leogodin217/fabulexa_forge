"""Shared steps of the merge-gate tool tests: load a `tools/` script as a
module, and write the synthetic worlds the tools run on.

`tools/` is not a package, so each script is loaded from its file
(`load_tool`). Two worlds, both through the fixture builders only:

- the bed world (`recipes._recipe_fixture.build_recipe_emit`), anchored, with
  every table class: records, history and membership;
- `write_item_emit`: one records type `item` of 40 records, no runtime anchor,
  no membership table and an empty history.
"""

from __future__ import annotations

import importlib.util
import sys
from typing import TYPE_CHECKING

from _support.emit_rows import structural_row
from _support.sidecar_builder import OriginDecl, TypeDecl, prop_column, write_emit
from recipes._recipe_fixture import build_recipe_emit

from qa._gate_runs import REPO_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path
    from types import ModuleType

#: The bed world's one curated config: a type-1 doctor dimension.
CURATED_DIMENSIONAL = """\
mode: dimensional

dimensional:
  tables:
    - name: dim_doctor
      role: dim
      scd: type1
      source:
        grain: records
        kind: doctor
      key: [doctor_id]
      columns:
        - name: doctor_id
          from: record_id
        - name: name
          from: prop__name
"""

#: A source config over `write_item_emit`'s one type.
ITEM_SOURCE_CONFIG = """\
mode: source
keys:
  item: record_index
source:
  tables:
    - name: item
      kind: item
"""

#: Records of `write_item_emit`'s one type: 5 % of 40 is 2, under the count
#: cap of 3, so the share bound is the binding one.
ITEM_RECORDS = 40


def load_tool(relative: str, name: str) -> ModuleType:
    """`REPO_ROOT / relative` loaded as the module `name`, registered in
    `sys.modules` (its dataclasses resolve their module through it). The
    tool's directory is appended to `sys.path`, as running it as a script puts
    it first, so it imports its siblings (`tools/qa/qa_sql.py`); appended, so
    a tool named like a stdlib module (`profile.py`) shadows nothing."""
    if name in sys.modules:
        return sys.modules[name]
    path = REPO_ROOT / relative
    if str(path.parent) not in sys.path:
        sys.path.append(str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def write_world(world: Path, files: Mapping[str, str]) -> Path:
    """The bed world's bundle under `world / "bundle"`, beside `files`
    (file name -> text: the world's committed configs); returns `world`."""
    build_recipe_emit(world / "bundle")
    for name, text in files.items():
        (world / name).write_text(text, encoding="utf-8")
    return world


def write_item_emit(dest: Path) -> Path:
    """One records type `item` (a constant VARCHAR `prop__label`) of
    ITEM_RECORDS records, with no runtime anchor; returns `dest`."""
    dest.mkdir(parents=True, exist_ok=True)
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__label",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    records = [
        {**structural_row(f"i{n:02d}", n, 0, 0, "listed", None), "prop__label": f"L{n}"}
        for n in range(ITEM_RECORDS)
    ]
    write_emit(dest, types=[item], rows={"records__item": records})
    return dest
