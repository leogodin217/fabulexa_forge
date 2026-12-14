"""Claim 1's clean-identity golden test: on a conformant emit, every mode's
output, notice lines and exit status stay byte-identical to the goldens
captured on the defects-visible-1 Phase 1 tree.

Two inputs: the spanning fixture (`write_spanning(dest, None)`) and its rejoin
variant (`write_spanning_rejoin`). Each input runs every case below and its
record — per case the exit code, the notice lines (the work root replaced by
`<work>`) and each output's SHA-256 — is compared against
`golden/clean_identity/<input>.json` through `_support.golden`. The goldens
are digests plus notice lines, not full outputs (sprint decision 5); a
mismatch names the differing cases.

Cases (the CLI's own entry point for one-shots, the incremental driver for
drips, the playback library for tiers 1 and 2):

- `init-<mode>`: each mode's `init` proposal (the proposal file's digest);
- `export-source`, `export-dimensional`: each proposal exported back as CSV;
  `export-dimensional-grains`: a hand-written shape over the history-point,
  membership and `via: membership` edges the proposal does not reach;
- `stream-jsonl`, `stream-debezium`: the streaming proposal through the file
  sink in both formats;
- `export-base`, `export-base-slice-50`: base at the tape's end and at
  `slice_at: 50`;
- `drip-source`, `drip-base`, `drip-dimensional`: a CSV drip to drained.
  Base and dimensional run the sim-time regime (40 ns, three windows); the
  dimensional drip runs `export-dimensional-grains` without its fan-out fact,
  whose repeated key an upsert delivery refuses. Source needs a resolved anchor, so it runs the calendar
  regime (`period: day`): one window over the 100 ns tape;
- `playback-events`, `playback-snapshot-50`, `playback-snapshot-end`: tier 1
  over every kind and collection;
- `shaped-source`, `shaped-dimensional`: tier 2 at the window [0, 50) over
  the source proposal and the dimensional drip's shape. (The dimensional
  proposal's SCD-2 keys carry `valid_from` timestamps, which collapse the
  fixture's nanosecond instants to one value, so its windowed upsert refuses.)

Regenerate (fails by design; review the diff):

    FORGE_REGENERATE_GOLDENS=1 uv run pytest tests/integration/test_clean_identity.py
"""

from __future__ import annotations

import contextlib
import csv
import dataclasses
import hashlib
import io
import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import yaml
from _support.golden import assert_matches_golden
from _support.spanning import write_spanning, write_spanning_rejoin

from fabulexa_forge.anchor import resolve_effective_anchor
from fabulexa_forge.cli import main
from fabulexa_forge.config.loader import load_export_config
from fabulexa_forge.incremental.driver import export_incremental_next
from fabulexa_forge.notices import render_notice_stderr
from fabulexa_forge.playback import (
    MembershipAtomSelection,
    PlaybackSelection,
    RecordAtomSelection,
    open_playback,
    open_shaped_playback,
)
from fabulexa_forge.reader.emit import open_emit

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    import pyarrow as pa

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.reader.emit import Emit

GOLDEN_DIR = Path(__file__).parent / "golden" / "clean_identity"

INPUTS: dict[str, Callable[[Path], None]] = {
    "spanning": lambda dest: write_spanning(dest, None),
    "spanning-rejoin": write_spanning_rejoin,
}
"""Each input's name (its golden's stem) and its emit writer."""

_INIT_MODES = ("source", "dimensional", "streaming")

_DEBEZIUM_BLOCK = {
    "debezium": {
        "schemas_enable": True,
        "source": {
            "connector": "postgresql",
            "name": "spanning",
            "db": "spanning",
            "schema": "public",
            "version": "1.9.0.Final",
        },
    }
}
"""The source identity `--fmt debezium` requires; `init` never proposes it."""

GRAINS_CONFIG = """
mode: dimensional
dimensional:
  tables:
    - name: dim_order
      role: dim
      scd: type1
      source: {grain: records, kind: order}
      key: [order_id]
      columns:
        - {name: order_id, from: record_id}
        - {name: state, from: prop__state__fulfilment}
    - name: fact_courier_holder
      role: fact
      source: {grain: records, kind: courier}
      key: [courier_id]
      columns:
        - {name: courier_id, from: record_id}
        - name: order_id
          fk: {to: dim_order, via: membership, property: capacity__holders}
    - name: fact_holding
      role: fact
      source: {grain: membership, kind: courier, property: capacity__holders}
      key: [courier_id, join_index]
      columns:
        - {name: courier_id, from: record_id}
        - {name: join_index, from: join_index}
        - {name: joined, from: joined_sim_time}
        - {name: left, from: left_sim_time}
        - {name: order_id, fk: {to: dim_order, via: membership}}
    - name: fact_allocation
      role: fact
      source: {grain: history_point, kind: courier, property: capacity__allocated}
      key: [courier_id, sim_time]
      columns:
        - {name: courier_id, from: record_id}
        - {name: sim_time, from: sim_time}
        - {name: allocated, from: value}
    - name: fact_order_state
      role: fact
      source: {grain: history_point, kind: order, property: state__fulfilment}
      key: [order_id, sim_time]
      columns:
        - {name: order_id, from: record_id}
        - {name: sim_time, from: sim_time}
        - {name: state, from: value}
    - name: fact_queue_head
      role: fact
      source: {grain: history_point, kind: engine__queue, property: head}
      key: [queue_id, sim_time]
      columns:
        - {name: queue_id, from: record_id}
        - {name: sim_time, from: sim_time}
        - {name: head, from: value}
"""
"""A dimensional shape over the grains and edge the `init` proposal leaves
out: three history-point facts, a membership-grain fact, and a records-grain
`via: membership` FK over courier holders (one row per member). It renders
no timestamp, so it also drips under the sim-time regime."""

_FAN_OUT_TABLE = "fact_courier_holder"
"""`GRAINS_CONFIG`'s records-grain fact whose `via: membership` FK fans out."""

_SIM_PERIOD_NS = 40
"""The sim-time drips' period: windows [0,40), [40,80), [80,120) over the
spanning tape's `slice_at` 100."""

_MAX_WINDOWS = 10
"""A bound on any drip here; reaching it fails the test."""

_SNAPSHOT_AT = 50
_TAPE_END = 100
_SHAPED_WINDOW = (0, 50)

Record = dict[str, object]
"""One case's record: exit code, notice lines, output digests."""


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def sha256_hex(content: bytes) -> str:
    """The SHA-256 hex digest of `content`."""
    return hashlib.sha256(content).hexdigest()


def file_digests(root: Path) -> dict[str, str]:
    """Every file under `root` (relative POSIX path -> SHA-256), sorted."""
    return {
        path.relative_to(root).as_posix(): sha256_hex(path.read_bytes())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def json_lines(rows: Iterable[object]) -> bytes:
    """`rows` rendered one JSON line each (sorted keys; non-JSON values as
    their `str`)."""
    return "".join(
        json.dumps(row, sort_keys=True, default=str) + "\n" for row in rows
    ).encode()


def table_digest(table: pa.Table) -> str:
    """The SHA-256 of an Arrow table: its schema line, then its rows as JSON
    lines in table order."""
    schema = [f"{field.name}:{field.type}" for field in table.schema]
    return sha256_hex(json_lines([schema, *table.to_pylist()]))


def notice_lines(stderr: str, work: Path) -> list[str]:
    """The stderr lines, the work root replaced by `<work>`."""
    return stderr.replace(str(work), "<work>").splitlines()


def case_record(
    exit_code: int, stderr: str, work: Path, files: dict[str, str]
) -> Record:
    """One case's record."""
    return {"exit": exit_code, "notices": notice_lines(stderr, work), "files": files}


def run_captured(action: Callable[[], int]) -> tuple[int, str]:
    """Run `action` with stdout discarded and stderr captured; its exit code
    and stderr."""
    stderr = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
        exit_code = action()
    return exit_code, stderr.getvalue()


def render_golden(records: dict[str, Record]) -> bytes:
    """The golden file's bytes: every case's record, keys sorted."""
    return (json.dumps(records, indent=2, sort_keys=True) + "\n").encode()


# ---------------------------------------------------------------------------
# Cases
# ---------------------------------------------------------------------------


def run_cli_case(argv: list[str], work: Path, out: Path) -> Record:
    """Run the CLI on `argv`; its record over every file under `out`."""
    exit_code, stderr = run_captured(lambda: main(argv))
    return case_record(exit_code, stderr, work, file_digests(out))


def init_case(emit: Path, work: Path, mode: str) -> tuple[Record, Path]:
    """`init --mode <mode>`: its record over the proposal file, and the file."""
    proposal = work / "proposals" / f"{mode}.yaml"
    proposal.parent.mkdir(parents=True, exist_ok=True)
    exit_code, stderr = run_captured(
        lambda: main(["init", "--mode", mode, str(emit), str(proposal)])
    )
    files = {proposal.name: sha256_hex(proposal.read_bytes())}
    return case_record(exit_code, stderr, work, files), proposal


def export_case(emit: Path, work: Path, name: str, config: Path) -> Record:
    """`export <config> --fmt csv` into a fresh directory."""
    out = work / name
    out.mkdir()
    return run_cli_case(
        ["export", str(emit), str(config), str(out), "--fmt", "csv"], work, out
    )


def stream_case(emit: Path, work: Path, name: str, config: Path, fmt: str) -> Record:
    """`stream <config> --fmt <fmt> --sink file --fast` into a fresh directory."""
    out = work / name
    out.mkdir()
    argv = ["stream", str(emit), str(config), "--fmt", fmt, "--sink", "file"]
    return run_cli_case([*argv, "--out", str(out), "--fast"], work, out)


def write_config(path: Path, text: str) -> Path:
    """Write a config's YAML text to `path`; the path."""
    path.write_text(text, encoding="utf-8")
    return path


def with_block(proposal: Path, block: Mapping[str, object], dest: Path) -> Path:
    """`proposal`'s YAML with `block`'s top-level keys added, written to `dest`."""
    data = yaml.safe_load(proposal.read_text(encoding="utf-8"))
    return write_config(dest, yaml.safe_dump({**data, **block}, sort_keys=False))


def upsertable_grains() -> dict[str, object]:
    """`GRAINS_CONFIG` without `fact_courier_holder`: its `via: membership`
    fan-out repeats its key, so a windowed upsert delivery refuses it."""
    data = yaml.safe_load(GRAINS_CONFIG)
    data["dimensional"]["tables"] = [
        table
        for table in data["dimensional"]["tables"]
        if table["name"] != _FAN_OUT_TABLE
    ]
    return dict(data)


def resolved_anchor(emit: Emit) -> EffectiveAnchor | None:
    """The emit's runtime anchor, resolved with no CLI override."""
    return resolve_effective_anchor(emit.sidecar.runtime(), None, None, None)


def drip(
    emit: Emit, config: ExportConfig, out: Path, anchor: EffectiveAnchor | None
) -> int:
    """`--next` over `emit` into the CSV drop parent `out` until drained;
    notices rendered as the CLI renders them. The number of windows emitted."""
    for windows in range(_MAX_WINDOWS):
        outcome = export_incremental_next(
            emit, config, out, "csv", anchor, render_notice_stderr, None, supplements=()
        )
        if outcome.status == "drained":
            return windows
    pytest.fail(f"the drip did not drain within {_MAX_WINDOWS} windows")


def drip_case(
    emit_dir: Path, work: Path, name: str, config: Path, anchored: bool
) -> Record:
    """A CSV drip to drained of `config`; the record carries the window count."""
    out = work / name
    out.mkdir()
    with open_emit(emit_dir) as emit:
        anchor = resolved_anchor(emit) if anchored else None
        windows, stderr = run_captured(
            lambda: drip(emit, load_export_config(config), out, anchor)
        )
    return {**case_record(0, stderr, work, file_digests(out)), "windows": windows}


def full_selection(emit: Emit) -> PlaybackSelection:
    """Every record kind (every selectable property and identity surface) and
    every collection (every field) of the emit."""
    kinds = emit.sidecar.record_kinds()
    return PlaybackSelection(
        records=tuple(
            RecordAtomSelection(kind=kind, properties=None, record_ids=None)
            for kind in kinds
        ),
        memberships=tuple(
            MembershipAtomSelection(
                owner_kind=kind,
                property_name=table.property,
                fields=None,
                owner_record_ids=None,
            )
            for kind in kinds
            for table in emit.sidecar.membership_tables(kind)
            if table.property is not None
        ),
    )


def playback_cases(emit_dir: Path, work: Path) -> dict[str, Record]:
    """Tier 1 over the full selection: whole-tape events, and the snapshot at
    `_SNAPSHOT_AT` and at the tape's end."""
    records: dict[str, Record] = {}
    with open_emit(emit_dir) as emit:
        selection = full_selection(emit)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            head = open_playback(
                emit, selection, resolved_anchor(emit), render_notice_stderr
            )
        events = json_lines(
            dataclasses.asdict(event) for event in head.events(None, None)
        )
        records["playback-events"] = case_record(
            0, stderr.getvalue(), work, {"events": sha256_hex(events)}
        )
        for label, at in (("50", _SNAPSHOT_AT), ("end", _TAPE_END)):
            snapshot = head.snapshot(at)
            files = {
                f"record_state/{atom.kind}": table_digest(
                    snapshot.record_state(atom.kind)
                )
                for atom in selection.records
            } | {
                f"membership_state/{atom.owner_kind}/{atom.property_name}": table_digest(
                    snapshot.membership_state(atom.owner_kind, atom.property_name)
                )
                for atom in selection.memberships
            }
            records[f"playback-snapshot-{label}"] = case_record(0, "", work, files)
    return records


def shaped_case(emit_dir: Path, work: Path, proposal: Path) -> Record:
    """Tier 2 over a proposal at `_SHAPED_WINDOW`: each table's digest, keyed
    by name and delivery."""
    stderr = io.StringIO()
    with open_emit(emit_dir) as emit, contextlib.redirect_stderr(stderr):
        head = open_shaped_playback(
            emit,
            load_export_config(proposal),
            resolved_anchor(emit),
            render_notice_stderr,
            supplements=(),
        )
        tables = head.window(*_SHAPED_WINDOW)
    files = {f"{t.name}:{t.delivery}": table_digest(t.table) for t in tables}
    return case_record(0, stderr.getvalue(), work, files)


def clean_identity_record(emit: Path, work: Path) -> dict[str, Record]:
    """Every case's record over the emit at `emit`, working under `work`."""
    records: dict[str, Record] = {}
    proposals: dict[str, Path] = {}
    for mode in _INIT_MODES:
        records[f"init-{mode}"], proposals[mode] = init_case(emit, work, mode)
    configs = work / "configs"
    configs.mkdir()
    grains = write_config(configs / "grains.yaml", GRAINS_CONFIG)
    upsertable = write_config(
        configs / "grains-upsertable.yaml",
        yaml.safe_dump(upsertable_grains(), sort_keys=False),
    )
    base_end = write_config(configs / "base.yaml", "mode: base\n")
    base_50 = write_config(
        configs / "base-50.yaml", f"mode: base\nbase:\n  slice_at: {_SNAPSHOT_AT}\n"
    )
    sim_drip = {"incremental": {"sim_period_ns": _SIM_PERIOD_NS}}
    exports = {
        "export-source": proposals["source"],
        "export-dimensional": proposals["dimensional"],
        "export-dimensional-grains": grains,
        "export-base": base_end,
        "export-base-slice-50": base_50,
    }
    for name, config in exports.items():
        records[name] = export_case(emit, work, name, config)
    records["stream-jsonl"] = stream_case(
        emit, work, "stream-jsonl", proposals["streaming"], "jsonl"
    )
    debezium = with_block(
        proposals["streaming"], _DEBEZIUM_BLOCK, configs / "debezium.yaml"
    )
    records["stream-debezium"] = stream_case(
        emit, work, "stream-debezium", debezium, "debezium"
    )
    drips = {
        "drip-source": (
            with_block(
                proposals["source"],
                {"incremental": {"period": "day"}},
                configs / "drip-source.yaml",
            ),
            True,
        ),
        "drip-base": (
            with_block(base_end, sim_drip, configs / "drip-base.yaml"),
            False,
        ),
        "drip-dimensional": (
            with_block(upsertable, sim_drip, configs / "drip-dimensional.yaml"),
            False,
        ),
    }
    for name, (config, anchored) in drips.items():
        records[name] = drip_case(emit, work, name, config, anchored)
    records.update(playback_cases(emit, work))
    records["shaped-source"] = shaped_case(emit, work, proposals["source"])
    records["shaped-dimensional"] = shaped_case(emit, work, upsertable)
    return records


def assert_matches_clean_golden(golden: Path, records: dict[str, Record]) -> None:
    """`records` equals the golden at `golden`, byte for byte; on a mismatch
    the failure names every differing case."""
    try:
        assert_matches_golden(golden, render_golden(records))
    except AssertionError:
        expected = json.loads(golden.read_bytes())
        differing = sorted(
            name
            for name in expected.keys() | records.keys()
            if expected.get(name) != records.get(name)
        )
        raise AssertionError(f"{golden.name}: cases differ: {differing}") from None


def write_input(name: str, work: Path) -> Path:
    """Write the input `name`'s emit under `work`; its directory."""
    emit = work / "emit"
    emit.mkdir(parents=True)
    INPUTS[name](emit)
    return emit


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("input_name", list(INPUTS))
def test_every_case_matches_its_golden(input_name: str, tmp_path: Path) -> None:
    """Every case of the input matches its golden: exit codes, notice lines
    and output digests."""
    emit = write_input(input_name, tmp_path)

    records = clean_identity_record(emit, tmp_path)

    assert_matches_clean_golden(GOLDEN_DIR / f"{input_name}.json", records)


def test_rejoin_variant_passes_conformance(tmp_path: Path) -> None:
    """The rejoin variant passes C1-C20 (`validate` exits 0)."""
    emit = write_input("spanning-rejoin", tmp_path)

    exit_code, _ = run_captured(lambda: main(["validate", str(emit)]))

    assert exit_code == 0


def courier_holder_rows(emit: Path, work: Path) -> list[dict[str, str]]:
    """`fact_courier_holder`'s rows for courier r01 from the grains shape."""
    config = write_config(work / "grains.yaml", GRAINS_CONFIG)
    record = export_case(emit, work, "grains", config)
    assert record["exit"] == 0, record["notices"]
    with (work / "grains" / f"{_FAN_OUT_TABLE}.csv").open(
        encoding="utf-8", newline=""
    ) as f:
        return [row for row in csv.DictReader(f) if row["courier_id"] == "r01"]


def test_rejoin_keeps_one_membership_fk_row_per_member(tmp_path: Path) -> None:
    """The rejoin's `via: membership` FK yields one fact row per (owner,
    member): r01 holding o01 twice still names o01 once, so the rejoin adds
    no row over the spanning fixture."""
    spanning = courier_holder_rows(
        write_input("spanning", tmp_path / "a"), tmp_path / "a"
    )
    rejoin = courier_holder_rows(
        write_input("spanning-rejoin", tmp_path / "b"), tmp_path / "b"
    )

    assert len(rejoin) == len(spanning)
    assert [row["order_id"] for row in rejoin].count("o01") == 1
