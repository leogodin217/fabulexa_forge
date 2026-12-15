#!/usr/bin/env python
"""
Demo: `where` on base column names and the membership locator.

On the spanning fixture, streams `where: {prop__segment: retail}` on
`customer`, `{origin: arrives:web}` on `order`, `{ref_kind__subject: order}`
on `engine__decision`, and `{prop__name: Ada}` on a
`courier.capacity__holders` membership stream (its table located through
`Sidecar.membership_table`, never by a composed name), printing each one's
selected events. Then a bare `segment` key, `subject_kind` and `record_id`
each print their refusal, and so does `{ref_kind__subject: patient}`, a kind
the reference does not declare.

Sprint: stream-presentation
Phase: 2

Run from the worktree root:
    uv run python docs/sprints/stream-presentation/demos/phase_2_where_and_locator.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "tests"))

from _support.notices import RecordingNoticeSink  # noqa: E402
from _support.spanning import write_spanning  # noqa: E402

from fabulexa_forge.config.loader import load_stream_config  # noqa: E402
from fabulexa_forge.errors import (  # noqa: E402
    PredicateValueOutsideDomain,
    StreamWhereColumnUnresolved,
)
from fabulexa_forge.exporters.streaming.engine import iter_stream_events  # noqa: E402
from fabulexa_forge.reader.emit import open_emit  # noqa: E402

SELECTING_CONFIG = """
content: state-changes
streams:
  - name: retail_customers
    kind: customer
    properties: [segment]
    where: {prop__segment: retail}
  - name: web_orders
    kind: order
    properties: [customer]
    where: {origin: "arrives:web"}
  - name: order_decisions
    kind: engine__decision
    properties: [run]
    where: {ref_kind__subject: order}
"""

MEMBERSHIP_CONFIG = """
content: membership-events
streams:
  - name: ada_holders
    membership: {kind: courier, property: capacity__holders}
    fields: [holder, claim]
    where: {prop__name: Ada}
"""

REFUSED_CONFIGS = {
    "bare segment": (
        "customer",
        "properties: [segment]",
        "{segment: retail}",
        "where key 'segment' is not a records column of kind 'customer'",
    ),
    "subject_kind": (
        "engine__decision",
        "properties: [run]",
        "{subject_kind: order}",
        "where key 'subject_kind' is not a records column of kind 'engine__decision'",
    ),
    "record_id": (
        "customer",
        "properties: [segment]",
        "{record_id: k01}",
        "where key 'record_id' is not a records column of kind 'customer'",
    ),
}

OUTSIDE_DOMAIN_CONFIG = """
content: state-changes
streams:
  - name: patient_decisions
    kind: engine__decision
    properties: [run]
    where: {ref_kind__subject: patient}
"""

EXPECTED_SELECTED = {
    "retail_customers": {"k01"},
    "web_orders": {"o01", "o03"},
    "order_decisions": {"x02"},
    "ada_holders": {"r01"},
}


def _stream(
    emit_dir: Path, tmp: Path, yaml_text: str, sink: RecordingNoticeSink
) -> dict[str, list[str]]:
    """Run one config; return stream name -> `op key` lines, in seq order."""
    config_path = tmp / "stream.yaml"
    config_path.write_text(yaml_text, encoding="utf-8")
    config = load_stream_config(config_path)
    lines: dict[str, list[str]] = {s.name: [] for s in config.streams}
    with open_emit(emit_dir) as emit:
        for event in iter_stream_events(emit, config, None, notice_sink=sink):
            lines[event.topic].append(
                f"{event.op:<6} {event.key_value:<4} {event.after}"
            )
    return lines


def _selected_keys(lines: list[str]) -> set[str]:
    """The record keys an event list names."""
    return {line.split()[1] for line in lines}


def main() -> int:
    """Stream the selecting configs, then the refusals."""
    ok = True
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        emit_dir = tmp / "emit"
        emit_dir.mkdir()
        write_spanning(emit_dir, None)

        for yaml_text in (SELECTING_CONFIG, MEMBERSHIP_CONFIG):
            for name, lines in _stream(
                emit_dir, tmp, yaml_text, RecordingNoticeSink()
            ).items():
                print(f"--- {name}")
                for line in lines:
                    print(f"  {line}")
                if _selected_keys(lines) != EXPECTED_SELECTED[name]:
                    print(f"  FAIL: expected keys {sorted(EXPECTED_SELECTED[name])}")
                    ok = False

        for label, (kind, props, where, expected) in REFUSED_CONFIGS.items():
            yaml_text = (
                "content: state-changes\nstreams:\n  - name: refused\n"
                f"    kind: {kind}\n    {props}\n    where: {where}\n"
            )
            try:
                _stream(emit_dir, tmp, yaml_text, RecordingNoticeSink())
            except StreamWhereColumnUnresolved as exc:
                print(f"--- refused ({label}): {exc}")
                if expected not in str(exc):
                    print(f"  FAIL: expected '{expected}'")
                    ok = False
            else:
                print(f"--- FAIL: {label} was not refused")
                ok = False

        try:
            _stream(emit_dir, tmp, OUTSIDE_DOMAIN_CONFIG, RecordingNoticeSink())
        except PredicateValueOutsideDomain as exc:
            print(f"--- refused (outside domain): {exc}")
            if "'patient' is not a kind engine__decision.subject can" not in str(exc):
                print("  FAIL: expected the undeclared kind named")
                ok = False
        else:
            print("--- FAIL: an undeclared reference kind was not refused")
            ok = False

    if not ok:
        print("FAILURE: a selection or refusal differed")
        return 1
    print(
        "SUCCESS: base-column where keys select on kind and membership streams;"
        " bare, structural and identity keys and undeclared values refuse; the table is"
        " located through the reader"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
