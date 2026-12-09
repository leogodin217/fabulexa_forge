#!/usr/bin/env python
"""
Demo: `schema_drift` eligibility restated (Decision 17) -- an enum-domained
`prop__<kind>_type` column is drift-eligible like any non-reference `prop__*`.

Builds a synthetic emit with two kinds, each carrying the shape the deleted
discriminator exclusion refused: `item` with a tracked, enum-domained
`prop__item_type`, and `tag` with an untracked, enum-domained `prop__tag_type`.
For each, a `schema_drift` rename of that column is validated (accepted; the
exclusion refused it), run through the engine (which self-checks its output),
and its `defects.json` impact printed beside `validate`'s failing set on the
corrupted emit: C11 and C13 for the tracked column, `none` for the untracked
one.

Exits 0 when both drifts are accepted, both runs succeed, and each declared
impact is the expected one.

Sprint: defect-model-v2
Phase: 7

Run from the worktree root:
    uv run python docs/sprints/defect-model-v2/demos/phase_7_drift_eligibility.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.emit_rows import history_row, structural_row  # noqa: E402
from _support.sidecar_builder import (  # noqa: E402
    OriginDecl,
    TypeDecl,
    enum_options,
    prop_column,
    write_emit,
)

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.corrupters.validate import validate_corrupt_config  # noqa: E402
from fabulexa_forge.reader.conformance import validate  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

_CASES: tuple[tuple[str, str, list[str]], ...] = (
    ("records__item", "prop__item_type", ["C11", "C13"]),
    ("records__tag", "prop__tag_type", ["none"]),
)
"""(table, enum-domained column, expected declared impact) per drift."""


def build_emit(dest: Path) -> None:
    """`item`: a tracked, enum-domained `item_type`, two records with their
    genesis history rows. `tag`: an untracked, enum-domained `tag_type`."""
    item = TypeDecl(
        name="item",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__item_type",
                "VARCHAR",
                history_tracked=True,
                temporal_class="tracked",
            ),
        ),
    )
    tag = TypeDecl(
        name="tag",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            prop_column(
                "prop__tag_type",
                "VARCHAR",
                history_tracked=False,
                temporal_class="constant",
            ),
        ),
    )
    item_values = {"i0": "small", "i1": "large"}
    write_emit(
        dest,
        types=(item, tag),
        rows={
            "records__item": [
                {
                    **structural_row(record_id, n, 0, 0, "listed", None),
                    "prop__item_type": value,
                }
                for n, (record_id, value) in enumerate(item_values.items())
            ],
            "records__tag": [
                {
                    **structural_row("t0", 0, 0, 0, "listed", None),
                    "prop__tag_type": "hot",
                }
            ],
            "history": [
                history_row("item", record_id, "item_type", 0, value)
                for record_id, value in item_values.items()
            ],
        },
        extra={
            "enum_domains": {
                "item": {"item_type": enum_options("small", "large")},
                "tag": {"tag_type": enum_options("hot", "cold")},
            },
        },
    )


def drift(table: str, column: str) -> CorruptConfig:
    """One schema_drift renaming `column` of `table` to `<column>_v2`."""
    return CorruptConfig.model_validate(
        {
            "seed": 7,
            "operations": [
                {
                    "kind": "schema_drift",
                    "target": {"table": table},
                    "rename_to": {column: f"{column}_v2"},
                }
            ],
        }
    )


def run_case(
    source: Path, out_dir: Path, table: str, column: str, expected: list[str]
) -> bool:
    """Validate, run and report one drift; True when its impact is `expected`."""
    config = drift(table, column)
    with open_emit(source) as emit:
        validate_corrupt_config(config, emit.sidecar)
        print(f"== rename {table}.{column}: accepted by validate_corrupt_config")
        corrupt_emit(emit, config, out_dir)
    with open_emit(out_dir) as output:
        report = validate(output)
    failing = [result.check for result in report.results if not result.passed]
    defects = json.loads((out_dir / "defects.json").read_text())["defects"]
    impacts = [defect["impact"] for defect in defects]
    print(f"  defects.json impact: {impacts}")
    print(f"  validate fails on the output: {failing}")
    return impacts == [expected]


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / "source"
        source.mkdir()
        build_emit(source)
        results = [
            run_case(source, root / f"out-{table}", table, column, expected)
            for table, column, expected in _CASES
        ]
    if all(results):
        print(
            "SUCCESS: a drift on an enum-domained prop__<kind>_type column is"
            " accepted; tracked declares C11+C13, untracked declares none"
        )
        return 0
    print("FAILURE: a drift's declared impact is not the expected one")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
