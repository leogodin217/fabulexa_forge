"""The corrupt-run helpers the corrupter and reader tests share: write the
spanning fixture into a fresh directory, run author-shaped operations over a
source into an output bundle, and hand-mark a bundle with an earlier run's
orphan keys."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from _support.spanning import write_spanning
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.corrupters.engine import corrupt_emit
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


def spanning_dir(dest: Path) -> Path:
    """Create `dest` and write the plain spanning fixture into it.

    Returns:
        `dest`.
    """
    dest.mkdir()
    write_spanning(dest, None)
    return dest


def run_corrupt(
    source: Path,
    operations: Sequence[Mapping[str, object]],
    out: Path,
    seed: int,
) -> Path:
    """Validate `operations` (each as an author writes it in YAML) into a
    CorruptConfig with `seed`, run `corrupt_emit` over `source` into `out`.

    Returns:
        `out`.
    """
    config = CorruptConfig.model_validate(
        {"seed": seed, "operations": list(operations)}
    )
    with open_emit(source) as emit:
        corrupt_emit(emit, config, out)
    return out


def add_orphan_keys(emit_dir: Path, entry: int, keys: Sequence[object]) -> None:
    """Hand-add `keys` as `orphan_keys` to one `forge_corruption` entry of
    `emit_dir`'s base.json, adding an entry when the bundle is unmarked.

    Args:
        emit_dir: The bundle to mark.
        entry: The `forge_corruption` entry's position.
        keys: The orphan keys, each as the sidecar writes it.
    """
    path = emit_dir / "base.json"
    sidecar = json.loads(path.read_text(encoding="utf-8"))
    marks = sidecar.setdefault(
        "forge_corruption",
        [{"code_version": "0.0.0", "config_fingerprint": "f" * 64}],
    )
    marks[entry]["orphan_keys"] = list(keys)
    path.write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
