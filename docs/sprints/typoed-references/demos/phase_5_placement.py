#!/usr/bin/env python
"""
Demo: a correlated placement's `value` is checked and weighed as a `where` is.

Writes the typed world. A misspelt `placement.value` is refused at load, with
the text a `where` on the same column gets and the closest declared value. The
right one draws the one defect onto a sold gadget under every seed. Over
`history`, `016` weighs the BIGINT property's stored `16`.

Sprint: typoed-references
Phase: 5

Run from the worktree root:
    uv run python docs/sprints/typoed-references/demos/phase_5_placement.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.typed_world import write_typed_emit  # noqa: E402

from fabulexa_forge.config.models import CorruptConfig  # noqa: E402
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.errors import CorruptValidationError  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

PLACED = """
seed: {seed}
operations:
  - kind: null_cells
    target: {{table: records__gadget, columns: [prop__price]}}
    amount: {{count: 1}}
    placement:
      {{kind: correlated, column: prop__state__sale, value: {value}, weight: 1.0e+9}}
"""

FILTERED = """
seed: 1
operations:
  - kind: null_cells
    target:
      table: records__gadget
      columns: [prop__price]
      where: {prop__state__sale: slod}
    amount: {count: 1}
"""

OVER_HISTORY = """
seed: {seed}
operations:
  - kind: drop_events
    target: {{table: history, where: {{kind: gadget, property: qty}}}}
    amount: {{count: 1}}
    placement: {{kind: correlated, column: value, value: "016", weight: 1.0e+9}}
"""

SEEDS = range(5)


def run(source: Path, out: Path, config: str) -> list[str]:
    """Corrupt `source` with `config`; the record each defect names."""
    parsed = CorruptConfig.model_validate(yaml.safe_load(config))
    with open_emit(source) as emit:
        corrupt_emit(emit, parsed, out)
    manifest = json.loads((out / "defects.json").read_text(encoding="utf-8"))
    return [
        dict(defect["location"]["row"]["keys"])["record_id"]
        for defect in manifest["defects"]
    ]


def refusal(source: Path, out: Path, config: str) -> str:
    """The message `config` is refused with, nothing written."""
    try:
        run(source, out, config)
    except CorruptValidationError as exc:
        assert not out.exists()
        return str(exc)
    raise AssertionError("the config was accepted")


def main() -> int:
    """Run the demonstration."""
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        source = scratch / "emit"
        source.mkdir()
        write_typed_emit(source, presentation_id_type=None, history_texts={})

        placed = refusal(source, scratch / "no", PLACED.format(seed=1, value="slod"))
        filtered = refusal(source, scratch / "no", FILTERED)
        print(f"a misspelt placement value:\n{placed}\n")
        assert placed.startswith("operations[0].placement.value:")
        assert placed.endswith("Did you mean 'sold'?")
        assert placed.splitlines()[1:] == filtered.splitlines()[1:]

        for seed in SEEDS:
            config = PLACED.format(seed=seed, value="sold")
            (gadget,) = run(source, scratch / f"records-{seed}", config)
            print(f"seed {seed}: value sold, the price of {gadget} is nulled")
            assert gadget in ("g0", "g1")
        for seed in SEEDS:
            config = OVER_HISTORY.format(seed=seed)
            (gadget,) = run(source, scratch / f"history-{seed}", config)
            print(f"seed {seed}: value '016', a qty event of {gadget} is dropped")
            assert gadget == "g1"
    print("\nSUCCESS: the placement value is checked and weighed as a where")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
