#!/usr/bin/env python
"""
Identity harness: conformant-emit exports stay byte-identical to the baseline.

`capture` runs every case below and writes this sprint's
`identity_baseline.json` (beside this script; `--baseline` writes another
path); `compare` runs them again and exits 1 on any difference from it (or
from `--baseline`) that the baseline's `expected_differences` does not name.
Phase 1 captures on untouched `src` (to a scratch `--baseline`); phase 2
compares with no expected difference (claim 37: the fold at row grain is
byte-identical on a conformant emit); phase 3 compares with exactly the base
recipes that output `records__team` expected to differ (the bed world's new
tracked property). Spec decision 2. A copy of sprint
structural-breaks-downstream's harness with this docstring, its baseline and
the `--baseline` option changed.

Every case runs through the CLI's own functions (`cmd_init`, `cmd_export`,
`cmd_stream`) into a fixed layout under a fresh work root, `--fmt csv` where the
mode supports it (a stream uses its recipe's format, file sink, `--fast`):

- every non-corrupt recipe in `examples/recipes/` over the bed world (the
  recipe tests' emit);
- each mode's `init` proposal over the clean spanning fixture (dimensional,
  source, streaming), each exported back over it, and a base export of it;
- one `--next` drip to completion per incremental mode (dimensional, source,
  base) on the bed world;
- each mode's spanning proposal on each drifted spanning bundle (decision
  structural-breaks-downstream decision 18's five, built by `corrupt_emit`
  with `schema_drift`), with any `forge_corruption` member stripped;
- one misspelt-column config per mode on the clean bed world.

A case records its exit code, its stdout and its stderr lines (the notice
sequence), and each output file's SHA-256; a case that raises records the
exception class and message instead (the CLI's error funnel is opened so the
exception reaches the harness). The work root's path is replaced by `<work>`
in every recorded line.

`expected_differences` in the baseline maps a case name to the cause of its
planned difference; `compare` reports a named case's difference as expected.
Planned: phase 3's base recipes that output `records__team`, added when phase
3 lands.

Sprint: fold-bed-world-recipes
Phase: 1

Run from the worktree root (`capture` or `compare`):
    uv run python \
        docs/sprints/fold-bed-world-recipes/demos/identity_harness.py compare
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from unittest import mock

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(_REPO_ROOT / "tests"))

from _support.spanning import write_spanning  # noqa: E402
from recipes._recipe_fixture import build_recipe_emit  # noqa: E402

from fabulexa_forge import cli  # noqa: E402
from fabulexa_forge.config.models import (  # noqa: E402
    CorruptConfig,
    SchemaDrift,
    Target,
)
from fabulexa_forge.corrupters.engine import corrupt_emit  # noqa: E402
from fabulexa_forge.reader import open_emit  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

BASELINE_PATH = Path(__file__).resolve().parent / "identity_baseline.json"
_RECIPES_ROOT = _REPO_ROOT / "examples" / "recipes"
_WORK_TOKEN = "<work>"

Record = dict[str, Any]

DRIFTS: dict[str, SchemaDrift] = {
    "customer_loyalty_renamed": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__customer"),
        rename_to={"prop__state__loyalty": "prop__state__loyalty_drifted"},
    ),
    "order_fulfilment_run_dropped": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__order"),
        drop=["prop__run__fulfilment"],
    ),
    "courier_capacity_units_dropped": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__courier"),
        drop=["prop__capacity__units"],
    ),
    "depot_booking_horizon_renamed": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__depot"),
        rename_to={"prop__booking__horizon": "prop__booking__horizon_drifted"},
    ),
    "courier_name_renamed": SchemaDrift(
        kind="schema_drift",
        target=Target(table="records__courier"),
        rename_to={"prop__name": "prop__courier_name"},
    ),
}
"""Decision 18's five drifted spanning bundles: Decision 10's four structural
drifts and the author-column drift."""

MISSPELT_CONFIGS: dict[str, str] = {
    "dimensional": """\
mode: dimensional
dimensional:
  tables:
    - name: fact_admission_event
      role: fact
      source:
        grain: records
        kind: admission
      key: [admission_id]
      columns:
        - name: admission_id
          from: record_id
        - name: ward
          from: prop__wardd
""",
    "source": """\
mode: source
source:
  tables:
    - name: doctor
      kind: doctor
      columns: [prop__nme]
""",
    "base": """\
mode: base
base:
  rename:
    - table: records__engine__queue
      descriptions:
        prop__servs: "The resource this queue hands out."
""",
    "streaming": """\
content: state-changes
streams:
  - name: patient
    kind: patient
    properties: [status, nme]
""",
}
"""One config per mode naming a misspelt column on the clean bed world."""

DRIP_RECIPES: dict[str, str] = {
    "dimensional": "fact-from-history",
    "source": "source/source-state-tables",
    "base": "base/base-current-state",
}
"""The bed-world recipe each incremental mode drips, with a day cadence."""

ProposalMode = Literal["dimensional", "source", "streaming"]
_PROPOSAL_MODES: tuple[ProposalMode, ...] = ("dimensional", "source", "streaming")


class _Unraised(Exception):
    """Stands in for the CLI's funnelled error classes: nothing raises it, so
    a reader or exporter error reaches the harness with its class."""


@contextlib.contextmanager
def _open_cli_funnel() -> Iterator[None]:
    """Let the CLI's handled errors propagate instead of printing them."""
    with (
        mock.patch.object(cli, "ReaderError", _Unraised),
        mock.patch.object(cli, "ExporterError", _Unraised),
    ):
        yield


def _normalise(text: str, work: Path) -> list[str]:
    """`text`'s lines with the work root's path replaced by `<work>`."""
    return text.replace(str(work), _WORK_TOKEN).splitlines()


def file_hashes(out: Path, work: Path) -> dict[str, str]:
    """The SHA-256 of every file under `out` (or of `out` itself), keyed by
    its work-relative path."""
    files = sorted(p for p in out.rglob("*") if p.is_file()) if out.is_dir() else [out]
    return {
        str(path.relative_to(work)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in files
    }


def run_cli(call: Callable[[], int], work: Path) -> Record:
    """One CLI call's exit code, stdout and stderr lines, or the class and
    message of the exception it raised."""
    stdout, stderr = io.StringIO(), io.StringIO()
    try:
        with (
            _open_cli_funnel(),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            exit_code = call()
    except Exception as exc:  # noqa: BLE001 -- the class is what is recorded
        message = str(exc).replace(str(work), _WORK_TOKEN)
        return {"raised": [type(exc).__name__, message]}
    return {
        "exit": exit_code,
        "stdout": _normalise(stdout.getvalue(), work),
        "stderr": _normalise(stderr.getvalue(), work),
    }


def export_case(emit: Path, config: Path, out: Path, work: Path) -> Record:
    """`fabulexa-forge export --fmt csv` of `config` over `emit` into `out`."""
    out.mkdir(parents=True)
    record = run_cli(lambda: cli.cmd_export(emit, config, out, "csv"), work)
    if "raised" not in record:
        record["files"] = file_hashes(out, work)
    return record


def stream_case(emit: Path, config: Path, fmt: str, out: Path, work: Path) -> Record:
    """`fabulexa-forge stream --sink file --fast` of `config` over `emit`."""
    out.mkdir(parents=True)
    record = run_cli(
        lambda: cli.cmd_stream(
            emit, config, fmt, "file", out, None, None, cli_fast=True
        ),
        work,
    )
    if "raised" not in record:
        record["files"] = file_hashes(out, work)
    return record


def mode_case(
    mode: str, emit: Path, config: Path, out: Path, work: Path, stream_fmt: str
) -> Record:
    """Export (or, for streaming, stream) `config` over `emit`."""
    if mode == "streaming":
        return stream_case(emit, config, stream_fmt, out, work)
    return export_case(emit, config, out, work)


def drip_case(emit: Path, config: Path, out: Path, work: Path) -> Record:
    """`fabulexa-forge export --next --fmt csv` repeated until it drains."""
    invocations: list[Record] = []
    while True:
        record = run_cli(
            lambda: cli.cmd_export(emit, config, out, "csv", next_window=True), work
        )
        invocations.append(record)
        if record.get("exit") != 0:
            break
    return {"invocations": invocations, "files": file_hashes(out, work)}


def init_case(emit: Path, mode: ProposalMode, out_path: Path, work: Path) -> Record:
    """`fabulexa-forge init --mode <mode>` over `emit`, written to `out_path`."""
    record = run_cli(lambda: cli.cmd_init(emit, out_path, mode), work)
    if "raised" not in record:
        record["files"] = file_hashes(out_path, work)
    return record


def _recipe_folders() -> list[Path]:
    """Every non-corrupt recipe folder, in path order."""
    return sorted(
        path.parent
        for path in _RECIPES_ROOT.rglob("config.yaml")
        if path.relative_to(_RECIPES_ROOT).parts[0] != "corrupt"
    )


def _recipe_mode(folder: Path) -> str:
    """`streaming` for a stream recipe, `export` for any other."""
    is_stream = folder.relative_to(_RECIPES_ROOT).parts[0] == "streaming"
    return "streaming" if is_stream else "export"


def _stream_format(folder: Path) -> str:
    """The stream recipe's `expect.yaml` `format`, `jsonl` when unset."""
    raw = yaml.safe_load((folder / "expect.yaml").read_text(encoding="utf-8"))
    fmt: str = raw.get("format", "jsonl")
    return fmt


def strip_forge_corruption(bundle: Path) -> None:
    """Remove any `forge_corruption` member from `bundle`'s base.json,
    re-dumped with the base-emit writer's formatting."""
    sidecar_path = bundle / "base.json"
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
    sidecar.pop("forge_corruption", None)
    sidecar_path.write_text(
        json.dumps(sidecar, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )


def build_drifted_bundle(clean: Path, drift: SchemaDrift, bundle: Path) -> None:
    """Corrupt `clean` with one `schema_drift` into `bundle`, then strip its
    marker."""
    with open_emit(clean) as emit:
        corrupt_emit(emit, CorruptConfig(seed=1, operations=[drift]), bundle)
    strip_forge_corruption(bundle)


def _fresh_dir(path: Path) -> Path:
    """`path`, created empty."""
    path.mkdir(parents=True)
    return path


def recipe_cases(bed: Path, work: Path) -> Iterator[tuple[str, Record]]:
    """Every non-corrupt recipe over the bed world."""
    for folder in _recipe_folders():
        name = str(folder.relative_to(_RECIPES_ROOT))
        mode = _recipe_mode(folder)
        out = work / "recipes" / name
        fmt = _stream_format(folder) if mode == "streaming" else "csv"
        yield (
            f"recipe/{name}",
            mode_case(mode, bed, folder / "config.yaml", out, work, fmt),
        )


def proposal_cases(spanning: Path, work: Path) -> Iterator[tuple[str, Record]]:
    """Each mode's proposal over the clean spanning fixture, exported back over
    it, and a base export of it."""
    for mode in _PROPOSAL_MODES:
        proposal = work / "proposals" / f"{mode}.yaml"
        yield f"init/{mode}", init_case(spanning, mode, proposal, work)
        out = work / "spanning" / mode
        yield (
            f"spanning/{mode}",
            mode_case(mode, spanning, proposal, out, work, "jsonl"),
        )
    base_config = work / "configs" / "base.yaml"
    base_config.write_text("mode: base\n", encoding="utf-8")
    yield (
        "spanning/base",
        export_case(spanning, base_config, work / "spanning" / "base", work),
    )


def drip_cases(bed: Path, work: Path) -> Iterator[tuple[str, Record]]:
    """One `--next` drip to completion per incremental mode on the bed world."""
    for mode, recipe in DRIP_RECIPES.items():
        raw = yaml.safe_load(
            (_RECIPES_ROOT / recipe / "config.yaml").read_text(encoding="utf-8")
        )
        raw["incremental"] = {"period": "day"}
        config = work / "configs" / f"drip_{mode}.yaml"
        config.write_text(yaml.safe_dump(raw, sort_keys=True), encoding="utf-8")
        yield f"drip/{mode}", drip_case(bed, config, work / "drips" / mode, work)


def drifted_cases(spanning: Path, work: Path) -> Iterator[tuple[str, Record]]:
    """Each mode's spanning proposal on each unmarked drifted spanning bundle."""
    for drift_name, drift in DRIFTS.items():
        bundle = work / "bundles" / drift_name
        build_drifted_bundle(spanning, drift, bundle)
        for mode in _PROPOSAL_MODES:
            proposal = work / "proposals" / f"{mode}.yaml"
            out = work / "drifted" / drift_name / mode
            yield (
                f"drifted/{drift_name}/{mode}",
                mode_case(mode, bundle, proposal, out, work, "jsonl"),
            )


def misspelt_cases(bed: Path, work: Path) -> Iterator[tuple[str, Record]]:
    """One misspelt-column config per mode on the clean bed world."""
    for mode, text in MISSPELT_CONFIGS.items():
        config = work / "configs" / f"misspelt_{mode}.yaml"
        config.write_text(text, encoding="utf-8")
        out = work / "misspelt" / mode
        yield f"misspelt/{mode}", mode_case(mode, bed, config, out, work, "jsonl")


def run_cases(work: Path) -> dict[str, Record]:
    """Build the fixtures under `work` (absent: created here) and run every
    case."""
    bed = _fresh_dir(work / "emits" / "bed")
    build_recipe_emit(bed)
    spanning = _fresh_dir(work / "emits" / "spanning")
    write_spanning(spanning, None)
    _fresh_dir(work / "configs")
    _fresh_dir(work / "proposals")
    cases: dict[str, Record] = {}
    for family in (
        recipe_cases(bed, work),
        proposal_cases(spanning, work),
        drip_cases(bed, work),
        drifted_cases(spanning, work),
        misspelt_cases(bed, work),
    ):
        cases.update(family)
    return cases


def differing_cases(
    baseline: dict[str, Record], current: dict[str, Record]
) -> list[str]:
    """Every case name whose record differs, or that only one side has."""
    return sorted(
        name
        for name in baseline.keys() | current.keys()
        if baseline.get(name) != current.get(name)
    )


def capture(work: Path, baseline_path: Path) -> int:
    """Run every case and write the baseline to `baseline_path`."""
    cases = run_cases(work)
    baseline_path.write_text(
        json.dumps(
            {"expected_differences": {}, "cases": cases}, indent=2, sort_keys=True
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"captured {len(cases)} cases to {baseline_path.name}")
    return 0


def compare(work: Path, baseline_path: Path) -> int:
    """Run every case and compare it with the baseline at `baseline_path`; 1
    on an unexpected difference."""
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    expected: dict[str, str] = baseline["expected_differences"]
    current = run_cases(work)
    differing = differing_cases(baseline["cases"], current)
    unexpected = [name for name in differing if name not in expected]
    for name in differing:
        cause = expected.get(name, "UNEXPECTED")
        print(f"  differs: {name} ({cause})")
    for name in sorted(expected.keys() - set(differing)):
        print(f"  note: expected difference absent: {name}")
    if unexpected:
        print(f"FAIL: {len(unexpected)} of {len(current)} cases differ unexpectedly")
        return 1
    print(f"identical: {len(current)} cases equal the baseline")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("command", choices=("capture", "compare"))
    parser.add_argument(
        "--work", type=Path, help="an absent directory to work in (default: a temp dir)"
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=BASELINE_PATH,
        help=f"the baseline to write or read (default: {BASELINE_PATH.name})",
    )
    args = parser.parse_args()
    started = time.monotonic()
    command = capture if args.command == "capture" else compare
    if args.work is not None:
        exit_code = command(args.work, args.baseline)
    else:
        with tempfile.TemporaryDirectory() as scratch:
            exit_code = command(Path(scratch) / "work", args.baseline)
    print(f"{args.command} took {time.monotonic() - started:.1f}s")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
