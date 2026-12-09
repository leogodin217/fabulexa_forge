#!/usr/bin/env python
"""
Demo: the three format-15 dataset packs, built twice byte-identically, holding
exactly what their configs need, with commands that name the security-logs
tiers.

  (a) Builds each shipped manifest entry's pack through the builder's
      `build_pack` (reading the gitignored `docs/examples/<name>/bundle`) into
      two temporary directories, asserts the two archives' bytes are identical
      and prints each one's stamp fragment.
  (b) Asserts each archive's member list equals the expected list: the bundle
      triple, the entry's configs and every file they name. security-logs'
      README-evaluate.md is a member once per config naming it (dimensional
      and base both do); extraction writes it once.
  (c) Every entry's commands name exactly its configs (each `{dir}/<file>`
      token is `{dir}/bundle` or a configs entry, and every configs entry is
      named).
  (d) security-logs' export outputs carry their tier: a config whose overlay
      is the hunt handout writes a `-unlabeled` output; one whose overlay is
      the evaluate warning writes a labeled or answer-key output, never an
      unlabeled one; the stream goes to stdout.

Needs the three bundles in `docs/examples/<name>/bundle`. Exit 0 only when
every claim holds.

With `--exports DIR` (DIR holding the security-logs exports, named as the
manifest's commands name them) it runs the real-output checks instead:
  (e) every table and `table.column` token of the security-logs README is in
      the exports' `duckdb_columns()`, and every SQL block runs on the export
      of the config it names (the config-level twin is phase 2's part (c));
  (f) each export's companion README carries its config's overlay overview.

Sprint: marketplace-and-the-pack
Phase: 3

Run from the worktree root (`--examples` names another examples directory,
which is how a mutated copy is checked):
    timeout 300 uv run python \
        docs/sprints/marketplace-and-the-pack/demos/phase_3_packs.py \
        [--examples DIR] [--exports DIR]
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import shlex
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from fabulexa_forge.config.loader import load_export_config, load_stream_config
from fabulexa_forge.datasets.manifest import load_manifest
from fabulexa_forge.exporters.companion.artifacts import companion_artifact_paths
from fabulexa_forge.exporters.companion.overlay import load_readme_overlay
from fabulexa_forge.exporters.streaming.engine import build_topic_set

if TYPE_CHECKING:
    from types import ModuleType

    from fabulexa_forge.datasets.models import DatasetEntry

_DEMOS = Path(__file__).resolve().parent
_PRIOR_DEMOS = _DEMOS.parents[1] / "retail-and-ride-sharing" / "demos"
sys.path[:0] = [str(_DEMOS), str(_PRIOR_DEMOS)]
ride = importlib.import_module("phase_1_ride_sharing")
names_and_guard = importlib.import_module("phase_2_names_and_guard")

EXAMPLES = ride.REPO / "docs" / "examples"
BUILDER = ride.REPO / "tools" / "build_dataset_pack.py"

BUNDLE_MEMBERS = ("bundle/ATLAS.md", "bundle/base.json", "bundle/run.duckdb")

#: Each pack's members: the bundle triple, its configs and the files they name.
EXPECTED_MEMBERS: dict[str, list[str]] = {
    "saas-billing": [
        *BUNDLE_MEMBERS,
        "dimensional.yaml",
        "README-overlay.md",
        "custom_tier.csv",
    ],
    "nhs": [
        *BUNDLE_MEMBERS,
        "dimensional.yaml",
        "README-overlay.md",
        "source.yaml",
        "base.yaml",
        "stream.yaml",
    ],
    "security-logs": [
        *BUNDLE_MEMBERS,
        "source.yaml",
        "README-hunt.md",
        "stream.yaml",
        "dimensional.yaml",
        "README-evaluate.md",
        "base.yaml",
        "README-evaluate.md",
    ],
}

SECURITY_LOGS = "security-logs"
HUNT_OVERLAY = "README-hunt.md"
UNLABELED = "unlabeled"
#: The words an evaluate-tier output name carries (the warehouse, the key).
LABELED_WORDS = ("labeled", "answer-key")

_DIR_PREFIX = "{dir}/"
_BUNDLE_TOKEN = "{dir}/bundle"


def load_builder() -> ModuleType:
    """tools/build_dataset_pack.py as a module (tools/ is not a package)."""
    spec = importlib.util.spec_from_file_location("build_dataset_pack", BUILDER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def command_parts(command: str) -> tuple[str, str, str | None]:
    """A manifest command's verb, the config it names and its output file.

    `fabulexa-forge export {dir}/bundle {dir}/<cfg> <out> ...` gives
    ("export", cfg, out); a `stream` command has no output file (None).
    """
    argv = shlex.split(command)
    config = argv[3].removeprefix(_DIR_PREFIX)
    return argv[1], config, argv[4] if argv[1] == "export" else None


def check_build(builder: ModuleType, entry: DatasetEntry, examples: Path) -> list[str]:
    """Build twice, compare bytes, print the stamp, compare the member list."""
    example_dir = examples / entry.name
    with tempfile.TemporaryDirectory() as tmp:
        first = Path(tmp) / "1" / f"{entry.name}.tar.gz"
        second = Path(tmp) / "2" / f"{entry.name}.tar.gz"
        stamp = builder.build_pack(entry, example_dir, first)
        builder.build_pack(entry, example_dir, second)
        identical = first.read_bytes() == second.read_bytes()
        with tarfile.open(first, mode="r:gz") as archive:
            members = archive.getnames()
    print(f"  {entry.name}: two builds identical: {identical}")
    for line in builder.render_stamp_fragment(stamp).splitlines():
        print(f"    {line}")
    print(f"    members: {members}")
    failures = [] if identical else [f"{entry.name}: the two builds differ"]
    if sorted(members) != sorted(EXPECTED_MEMBERS[entry.name]):
        failures.append(
            f"{entry.name}: members {sorted(members)}"
            f" != expected {sorted(EXPECTED_MEMBERS[entry.name])}"
        )
    return failures


def check_commands_name_configs(entry: DatasetEntry) -> list[str]:
    """Every `{dir}/` token is the bundle or a config; every config is named."""
    named: set[str] = set()
    failures: list[str] = []
    for command in entry.commands:
        tokens = [t for t in shlex.split(command) if t.startswith(_DIR_PREFIX)]
        for token in tokens:
            if token == _BUNDLE_TOKEN:
                continue
            config = token.removeprefix(_DIR_PREFIX)
            named.add(config)
            if config not in entry.configs:
                failures.append(f"{entry.name}: command names {config}, not a config")
    unnamed = sorted(set(entry.configs) - named)
    print(f"  {entry.name}: commands name {sorted(named)}; unnamed {unnamed or 'none'}")
    return failures + [f"{entry.name}: no command names {c}" for c in unnamed]


def tier_failure(config: str, output: str | None, overlay: str | None) -> str | None:
    """Why an output name does not carry its config's tier, or None."""
    if output is None:
        return None
    if overlay == HUNT_OVERLAY:
        return None if UNLABELED in output else f"{config}: hunt output {output}"
    labeled = any(word in output for word in LABELED_WORDS)
    if UNLABELED in output or not labeled:
        return f"{config}: evaluate output {output} does not name the labeled tier"
    return None


def check_tiers(entry: DatasetEntry, examples: Path) -> list[str]:
    """Each security-logs export output names its tier; the stream is stdout."""
    failures: list[str] = []
    for command in entry.commands:
        verb, config, output = command_parts(command)
        overlay = None
        if verb == "export":
            overlay = load_export_config(examples / entry.name / config).readme_overlay
        elif "--sink stdout" not in command:
            failures.append(f"{config}: the stream does not go to stdout")
        print(f"    {verb:6} {config:16} overlay {overlay}  ->  {output or 'stdout'}")
        reason = tier_failure(config, output, overlay)
        if reason is not None:
            failures.append(reason)
    return failures


def export_outputs(entry: DatasetEntry) -> dict[str, str]:
    """Each export config of an entry with the output file its command names."""
    outputs: dict[str, str] = {}
    for command in entry.commands:
        _, config, output = command_parts(command)
        if output is not None:
            outputs[config] = output
    return outputs


def check_readme_on_exports(world: Path, exports: dict[str, Path]) -> list[str]:
    """The world README's names in the exports' columns; its SQL runs on them."""
    real = {config: ride.export_columns(path) for config, path in exports.items()}
    topics = set(build_topic_set(load_stream_config(world / ride.STREAM_CONFIG)))
    text = (world / "README.md").read_text(encoding="utf-8")
    unpatterned = names_and_guard._TABLE_PATTERN.sub("", text)
    return (
        names_and_guard.check_table_patterns(text, real)
        + ride.check_readme_names(unpatterned, real, topics)
        + ride.run_readme_sql(text, exports)
    )


def check_overlays_present(world: Path, exports: dict[str, Path]) -> list[str]:
    """Each export's companion README carries its config's overlay overview."""
    failures: list[str] = []
    for config, path in exports.items():
        export_config = load_export_config(world / config)
        overlay = export_config.readme_overlay
        assert overlay is not None
        overview = load_readme_overlay(world / overlay).overview
        assert overview is not None
        readme, _ = companion_artifact_paths(path, export_config.mode, "duckdb")
        present = overview.strip() in readme.read_text(encoding="utf-8")
        print(f"    {readme.name}: {overlay} overview present: {present}")
        if not present:
            failures.append(f"{readme.name} lacks the {overlay} overview")
    return failures


def check_packs(examples: Path) -> list[str]:
    """Parts (a) to (d) over every shipped manifest entry."""
    builder = load_builder()
    entries = load_manifest().datasets
    failures: list[str] = []
    print("(a, b) the packs, built twice")
    for entry in entries:
        failures += check_build(builder, entry, examples)
    print("(c) the commands name the configs")
    for entry in entries:
        failures += check_commands_name_configs(entry)
    print("(d) the security-logs tiers in the output names")
    (security_logs,) = (e for e in entries if e.name == SECURITY_LOGS)
    return failures + check_tiers(security_logs, examples)


def check_exports(examples: Path, exports_dir: Path) -> list[str]:
    """Parts (e) and (f) on the security-logs exports in `exports_dir`."""
    (entry,) = (e for e in load_manifest().datasets if e.name == SECURITY_LOGS)
    world = examples / SECURITY_LOGS
    exports = {c: exports_dir / out for c, out in export_outputs(entry).items()}
    print(f"(e) the security-logs README against the exports in {exports_dir}")
    failures = check_readme_on_exports(world, exports)
    print("(f) the overlays in the companion READMEs")
    return failures + check_overlays_present(world, exports)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 2)[1])
    parser.add_argument("--examples", type=Path, default=EXAMPLES)
    parser.add_argument("--exports", type=Path, default=None)
    args = parser.parse_args(argv[1:])
    if args.exports is None:
        failures = check_packs(args.examples)
        success = (
            "SUCCESS: every pack builds twice byte-identically and holds exactly"
            " the bundle triple, its configs and the files they name; every"
            " entry's commands name exactly its configs; security-logs' outputs"
            " name their tier and its stream goes to stdout"
        )
    else:
        failures = check_exports(args.examples, args.exports)
        success = (
            "SUCCESS: every security-logs README name is in the real exports,"
            " every SQL block runs, and each companion README carries its"
            " config's overlay"
        )
    for failure in failures:
        print(f"FAIL: {failure}")
    if failures:
        return 1
    print(success)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
