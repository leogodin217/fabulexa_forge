"""Tests for the label check, `tools/qa/label_free.py`.

The check is a data-only script (duckdb + yaml + stdlib; never imports
`fabulexa_forge`); its `main` runs in-process (`qa._gate_runs.run_gate`),
judged on its exit code and JSON report.

Datasets are source exports of a synthetic builder emit shaped like
security-logs (`build_label_emit`): a `host` type running the intrusion
lifecycle `approach_scan` (`probing` -> `inside`), whose hostname
`probing-gw01` and audit-key value `state__approach_scan` hold tokens only
inside longer names, and an `engine__decision` row naming that host, carrying
the lifecycle in `prop__lifecycle` and a lifecycle state in its JSON
`prop__context`. Streams are JSONL files written by the test, or the stream of
that emit.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import duckdb
import pytest
import yaml
from _support.emit_rows import history_row, role_elements, structural_row
from _support.json_keys_twin import run_forge
from _support.sidecar_builder import (
    EngineKindDecl,
    LifecycleDecl,
    OriginDecl,
    StateDecl,
    TypeDecl,
    any_kind_reference_columns,
    write_emit,
)
from _support.spanning import constant_property

from qa._gate_runs import REPO_ROOT, export_to_duckdb, run_gate

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_GATE = "label_free.py"

LABELS = """\
tokens:
  approach_scan: the intrusion walk's lifecycle name
  probing: a state only the intrusion walk declares
  inside: a state only the intrusion walk declares
  external: the host role that flags the attackers
"""
"""The test vocabulary: the lifecycle, both its states, and a host role."""

_APPROACH_SCAN = LifecycleDecl(
    name="approach_scan",
    initial_state="probing",
    states=(
        StateDecl("probing"),
        StateDecl("inside", terminal=True, deactivates_record=False),
    ),
    roles=(),
)


def _host_type() -> TypeDecl:
    """`host`: a dimension type running `approach_scan`, with a hostname and
    the audit key its tracker last wrote."""
    return TypeDecl(
        name="host",
        role="dimension",
        origins=(OriginDecl("listed", "listed"),),
        properties=(
            constant_property("name", "VARCHAR"),
            constant_property("tracker", "VARCHAR"),
        ),
        lifecycles=("approach_scan",),
        element_columns={
            "roles__bound": role_elements(),
            "roles__output": role_elements(),
        },
    )


def _decision_kind() -> EngineKindDecl:
    """`engine__decision`: constant lifecycle, run, JSON context and the
    any-kind `subject` over `host`."""
    return EngineKindDecl(
        name="engine__decision",
        role="fact",
        description="A decision made on a record's lifecycle run",
        columns=(
            constant_property("lifecycle", "VARCHAR"),
            constant_property("run", "BIGINT"),
            constant_property("context", "VARCHAR"),
            *any_kind_reference_columns(
                "subject", ("host",), history_tracked=False, temporal_class="constant"
            ),
        ),
    )


def build_label_emit(dest: Path) -> Path:
    """Write the label emit into the new directory `dest`; return `dest`.

    h01 (`probing-gw01`) enters `probing` at 0 and `inside` at 20; decision
    x01 at 20 names h01's `approach_scan` run 1, its context
    `{"stage": "probing", "bytes": 512}`. A UTC `runtime` anchor from
    2024-01-01; the trunk is sliced at 100.
    """
    dest.mkdir()
    write_emit(
        dest,
        types=(_host_type(),),
        lifecycles=(_APPROACH_SCAN,),
        engine_kinds=(_decision_kind(),),
        rows={
            "records__host": [
                {
                    **structural_row("h01", 0, 0, 20, "listed", None),
                    "prop__state__approach_scan": "inside",
                    "prop__run__approach_scan": 1,
                    "prop__entered__approach_scan": 20,
                    "prop__name": "probing-gw01",
                    "prop__tracker": "state__approach_scan",
                },
            ],
            "records__engine__decision": [
                {
                    **structural_row("x01", 0, 20, 20, "engine", None),
                    "prop__lifecycle": "approach_scan",
                    "prop__run": 1,
                    "prop__context": '{"stage": "probing", "bytes": 512}',
                    "prop__subject": "h01",
                    "ref_kind__subject": "host",
                    "ref_index__subject": 0,
                },
            ],
            "history": [
                history_row("host", "h01", "state__approach_scan", 0, "probing"),
                history_row("host", "h01", "run__approach_scan", 0, "1"),
                history_row("host", "h01", "state__approach_scan", 20, "inside"),
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def source_config(decision_columns: str, host_columns: str | None = None) -> str:
    """A source config: `security_events` over the decision kind with
    `decision_columns`, plus `hosts` with `host_columns` when given."""
    hosts = (
        ""
        if host_columns is None
        else f"    - {{name: hosts, kind: host, columns: [{host_columns}]}}\n"
    )
    return (
        "title: Test export\nmode: source\n"
        "source:\n"
        "  tables:\n"
        "    - name: security_events\n"
        "      kind: engine__decision\n"
        f"      columns: [{decision_columns}]\n"
        f"{hosts}"
    )


#: Keeps the lifecycle, drops the context.
LIFECYCLE_KEPT = source_config("created_sim_time, prop__lifecycle, prop__run")

#: Keeps the JSON context, drops the lifecycle.
CONTEXT_KEPT = source_config("created_sim_time, prop__run, prop__context")

#: Drops both; keeps the hosts, whose values hold tokens only inside names.
CLEAN = source_config("created_sim_time, prop__run", "prop__name, prop__tracker")


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The label emit."""
    return build_label_emit(tmp_path_factory.mktemp("label") / "emit")


@pytest.fixture(scope="module")
def labels(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The test vocabulary file."""
    path = tmp_path_factory.mktemp("labels") / "labels.yaml"
    path.write_text(LABELS, encoding="utf-8")
    return path


def export(bundle: Path, config_text: str, root: Path) -> Path:
    """Export `config_text` from `bundle` into the new directory `root`;
    return the dataset path."""
    root.mkdir()
    return export_to_duckdb(bundle, config_text, root)[1]


def write_stream(stream_dir: Path, *events: dict[str, object]) -> Path:
    """Write `events` as one JSONL file under the new `stream_dir`; return it."""
    stream_dir.mkdir()
    lines = "".join(json.dumps(event) + "\n" for event in events)
    (stream_dir / "security_events.jsonl").write_text(lines, encoding="utf-8")
    return stream_dir


def test_lifecycle_column_is_a_hit(bundle: Path, labels: Path, tmp_path: Path) -> None:
    """A source export keeping the decision's lifecycle: exit 1, the hit
    names table, column, token and count."""
    dataset = export(bundle, LIFECYCLE_KEPT, tmp_path / "export")
    code, report = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
    assert code == 1, report
    assert report["pass"] is False
    assert report["hits"] == [
        {
            "table": "security_events",
            "column": "lifecycle",
            "token": "approach_scan",
            "count": 1,
        }
    ]


def test_json_context_state_is_a_hit(
    bundle: Path, labels: Path, tmp_path: Path
) -> None:
    """Keeping only the JSON context: its `"probing"` value is a hit, exit 1."""
    dataset = export(bundle, CONTEXT_KEPT, tmp_path / "export")
    code, report = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
    assert code == 1, report
    assert report["hits"] == [
        {
            "table": "security_events",
            "column": "context",
            "token": "probing",
            "count": 1,
        }
    ]


@pytest.mark.parametrize(
    ("election", "expected"),
    [({"keep": ["bytes"]}, 0), ({"round": {"bytes": 0}}, 1)],
    ids=["keep", "without-keep"],
)
def test_context_passes_only_when_published_by_key(
    bundle: Path,
    labels: Path,
    tmp_path: Path,
    election: dict[str, object],
    expected: int,
) -> None:
    """The decision's context published as `details`, in a source export and in
    a stream: with its `bytes` key alone both exit 0; whole, both exit 1 on the
    state its `stage` key holds."""
    keys = {"json_keys": election}
    source = {
        "title": "Test export",
        "mode": "source",
        "source": {
            "tables": [
                {
                    "name": "security_events",
                    "kind": "engine__decision",
                    "columns": ["created_sim_time", "prop__run", "prop__context"],
                    "rename": {"prop__context": "details"},
                    "render": {"prop__context": keys},
                }
            ]
        },
    }
    stream = {
        "content": "state-changes",
        "streams": [
            {
                "name": "security_events",
                "kind": "engine__decision",
                "properties": ["run", "context"],
                "rename": {"context": "details"},
                "render": {"context": keys},
            }
        ],
    }
    dataset = export(bundle, yaml.safe_dump(source), tmp_path / "export")
    streamed = run_forge(bundle, stream, tmp_path / "stream")
    assert streamed.exit_code == 0, streamed.printed
    with duckdb.connect(str(dataset), read_only=True) as con:
        [(details,)] = con.execute("SELECT details FROM security_events").fetchall()
    assert '"bytes"' in details
    assert [image["details"] for image in streamed.images("security_events")] == [
        details
    ]

    in_dataset = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
    in_stream = run_gate(_GATE, "--labels", labels, "--stream-dir", tmp_path / "stream")

    assert (in_dataset[0], in_stream[0]) == (expected, expected)
    hit = {"token": "probing", "count": 1}
    assert in_dataset[1]["hits"] == (
        [{"table": "security_events", "column": "details", **hit}] * expected
    )
    assert in_stream[1]["hits"] == (
        [{"file": "security_events.jsonl", **hit}] * expected
    )


def test_token_inside_a_longer_name_is_not_a_hit(
    bundle: Path, labels: Path, tmp_path: Path
) -> None:
    """A value `state__approach_scan` and a hostname `probing-gw01`: exit 0."""
    config = source_config("prop__run", "prop__name, prop__tracker")
    dataset = export(bundle, config, tmp_path / "export")
    code, report = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
    assert code == 0, report
    assert report["hits"] == []


def test_clean_export_passes(bundle: Path, labels: Path, tmp_path: Path) -> None:
    """Lifecycle and context both dropped: exit 0, every token checked."""
    dataset = export(bundle, CLEAN, tmp_path / "export")
    code, report = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
    assert code == 0, report
    assert report["pass"] is True
    assert report["tokens_checked"] == [
        "approach_scan",
        "external",
        "inside",
        "probing",
    ]


def test_stream_key_and_value_hits(labels: Path, tmp_path: Path) -> None:
    """JSONL with a token as a value and as a key: exit 1; a clean file: exit 0."""
    labeled = write_stream(
        tmp_path / "labeled",
        {"op": "c", "after": {"lifecycle": "approach_scan", "bytes": 512}},
        {"op": "c", "after": {"context": {"probing": True}, "host": "probing-gw01"}},
    )
    code, report = run_gate(_GATE, "--labels", labels, "--stream-dir", labeled)
    assert code == 1, report
    assert report["hits"] == [
        {"file": "security_events.jsonl", "token": "approach_scan", "count": 1},
        {"file": "security_events.jsonl", "token": "probing", "count": 1},
    ]

    clean = write_stream(
        tmp_path / "clean",
        {"op": "c", "after": {"tracker": "state__approach_scan", "bytes": 512}},
    )
    code, report = run_gate(_GATE, "--labels", labels, "--stream-dir", clean)
    assert code == 0, report


def test_stream_json_text_leaf_is_a_hit(labels: Path, tmp_path: Path) -> None:
    """A string leaf holding JSON text with a lifecycle state is a hit, exit 1;
    `state__approach_scan` and a hostname `probing-gw01` stay non-hits."""
    stream = write_stream(
        tmp_path / "stream",
        {
            "op": "c",
            "after": {
                "context": '{"stage": "probing", "bytes": 512}',
                "tracker": "state__approach_scan",
                "host": "probing-gw01",
            },
        },
    )
    code, report = run_gate(_GATE, "--labels", labels, "--stream-dir", stream)
    assert code == 1, report
    assert report["hits"] == [
        {"file": "security_events.jsonl", "token": "probing", "count": 1},
    ]


def nested_json(text: str, depth: int) -> str:
    """JSON text holding `text` as a string inside `depth` levels of JSON text."""
    for _ in range(depth):
        text = json.dumps({"context": text})
    return text


def write_cells(path: Path, *cells: str | None) -> Path:
    """Write a one-column `versions.changes` dataset of `cells`; return its path."""
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE TABLE versions (changes VARCHAR)")
        con.executemany("INSERT INTO versions VALUES (?)", [[cell] for cell in cells])
    return path


@pytest.mark.parametrize("depth", [1, 2, 3, 4, 5])
def test_token_is_a_hit_at_every_quoting_depth(
    labels: Path, tmp_path: Path, depth: int
) -> None:
    """A token inside JSON text nested `depth` times is one hit in the dataset
    and in the stream, also where the quoted token is the whole cell; a longer
    name nested as deep is none."""
    leaky, clean = (
        nested_json(value, depth) for value in ("probing", "probing-gw01 probing")
    )
    quote = "\\" * (2 ** (depth - 1) - 1) + '"'
    exact = f"{quote}probing{quote}"
    assert exact in leaky
    for name, cell, count in (
        ("leaky", leaky, 1),
        ("exact", exact, 1),
        ("clean", clean, 0),
    ):
        dataset = write_cells(tmp_path / f"{name}.duckdb", cell, None)
        stream = write_stream(tmp_path / name, {"after": {"changes": cell}})
        in_dataset = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
        in_stream = run_gate(_GATE, "--labels", labels, "--stream-dir", stream)
        hit = {"token": "probing", "count": 1}
        assert in_dataset[0] == in_stream[0] == count, (in_dataset, in_stream)
        assert in_dataset[1]["hits"] == (
            [{"table": "versions", "column": "changes", **hit}] * count
        )
        assert (
            in_stream[1]["hits"] == [{"file": "security_events.jsonl", **hit}] * count
        )


def test_cell_holding_a_token_at_two_depths_counts_once(
    labels: Path, tmp_path: Path
) -> None:
    """The count is of cells: one holding the token at depths 1 and 2 is one,
    in the dataset as in the stream, and a column of NULLs is clean."""
    cell = json.dumps({"stage": "probing", "context": nested_json("probing", 1)})
    dataset = write_cells(tmp_path / "x.duckdb", cell)
    stream = write_stream(tmp_path / "stream", {"after": {"changes": cell}})
    for target in (("--dataset", dataset), ("--stream-dir", stream)):
        code, report = run_gate(_GATE, "--labels", labels, *target)
        assert code == 1, report
        [hit] = cast("list[dict[str, object]]", report["hits"])
        assert (hit["token"], hit["count"]) == ("probing", 1)

    empty = write_cells(tmp_path / "null.duckdb", None)
    code, report = run_gate(_GATE, "--labels", labels, "--dataset", empty)
    assert code == 0, report


SECURITY_LOGS_LABELS = REPO_ROOT / "docs/examples/security-logs/labels.yaml"
"""The shipped security-logs vocabulary, checked against a synthetic audit."""

_SESSION_DEVELOPER = LifecycleDecl(
    name="session_developer",
    initial_state="picking_destination",
    states=(
        StateDecl("picking_destination"),
        StateDecl("stale_destination", terminal=True, deactivates_record=False),
    ),
    roles=(),
)


def build_session_emit(dest: Path) -> Path:
    """Write a session emit into the new directory `dest`; return `dest`.

    Host h01 (`ws01`) runs `session_developer` run 1: `picking_destination`
    at 0, then the generator's intent `stale_destination` at 10. A UTC
    `runtime` anchor from 2024-01-01; the trunk is sliced at 100.
    """
    dest.mkdir()
    write_emit(
        dest,
        types=(
            TypeDecl(
                name="host",
                role="dimension",
                origins=(OriginDecl("listed", "listed"),),
                properties=(constant_property("name", "VARCHAR"),),
                lifecycles=("session_developer",),
                element_columns={
                    "roles__bound": role_elements(),
                    "roles__output": role_elements(),
                },
            ),
        ),
        lifecycles=(_SESSION_DEVELOPER,),
        rows={
            "records__host": [
                {
                    **structural_row("h01", 0, 0, 10, "listed", None),
                    "prop__state__session_developer": "stale_destination",
                    "prop__run__session_developer": 1,
                    "prop__entered__session_developer": 10,
                    "prop__name": "ws01",
                },
            ],
            "history": [
                history_row(
                    "host", "h01", "state__session_developer", 0, "picking_destination"
                ),
                history_row("host", "h01", "run__session_developer", 0, "1"),
                history_row(
                    "host", "h01", "state__session_developer", 10, "stale_destination"
                ),
            ],
        },
        branches=(
            {"fork_path": "trunk", "parent": None, "slice_at": 100, "replication": ""},
        ),
        extra={
            "runtime": {
                "timezone": "UTC",
                "start_datetime": "2024-01-01T00:00:00+00:00",
            }
        },
    )
    return dest


def audit_config(selection: str) -> str:
    """A source config: `hosts`, and a `versions` audit of host narrowed by
    `selection` (an events-source line, or empty for every property)."""
    return (
        "title: Test export\nmode: source\n"
        "source:\n"
        "  tables:\n"
        "    - {name: hosts, kind: host, columns: [prop__name]}\n"
        "  events:\n"
        "    name: versions\n"
        "    sources:\n"
        "      - kind: host\n"
        f"{selection}"
    )


def test_security_logs_vocabulary_catches_session_audit(tmp_path: Path) -> None:
    """The shipped security-logs vocabulary against a source audit: auditing the
    session lifecycle leaks its keys and the intent state (exit 1); an audit
    narrowed to the hostname is clean (exit 0)."""
    bundle = build_session_emit(tmp_path / "emit")

    leaky = export(bundle, audit_config(""), tmp_path / "leaky")
    code, report = run_gate(_GATE, "--labels", SECURITY_LOGS_LABELS, "--dataset", leaky)
    assert code == 1, report
    assert report["hits"] == [
        {"table": "versions", "column": "changes", "token": token, "count": count}
        for token, count in (
            ("picking_destination", 2),
            ("run__session_developer", 1),
            ("stale_destination", 1),
            ("state__session_developer", 2),
        )
    ]

    clean = export(bundle, audit_config("        only: [name]\n"), tmp_path / "clean")
    code, report = run_gate(_GATE, "--labels", SECURITY_LOGS_LABELS, "--dataset", clean)
    assert code == 0, report


def test_malformed_labels_is_ungated(bundle: Path, tmp_path: Path) -> None:
    """A token without a reason: exit 3, named malformed."""
    dataset = export(bundle, CLEAN, tmp_path / "export")
    bad = tmp_path / "labels.yaml"
    bad.write_text("tokens:\n  probing:\n", encoding="utf-8")
    code, report = run_gate(_GATE, "--labels", bad, "--dataset", dataset)
    assert code == 3, report
    assert report["gated"] is False
    assert "malformed" in str(report["reason"])


def test_empty_stream_dir_is_ungated(labels: Path, tmp_path: Path) -> None:
    """A stream directory with no `*.jsonl` file: exit 3."""
    empty = tmp_path / "stream"
    empty.mkdir()
    code, report = run_gate(_GATE, "--labels", labels, "--stream-dir", empty)
    assert code == 3, report
    assert report["gated"] is False
    assert "no *.jsonl" in str(report["reason"])


def test_unreadable_dataset_is_ungated(labels: Path, tmp_path: Path) -> None:
    """A dataset file DuckDB cannot open read-only: exit 3, named unreadable,
    never a hit or a pass."""
    garbage = tmp_path / "garbage.duckdb"
    garbage.write_bytes(b"not a duckdb database")
    code, report = run_gate(_GATE, "--labels", labels, "--dataset", garbage)
    assert code == 3, report
    assert report["gated"] is False
    assert "could not be read" in str(report["reason"])


def test_column_name_with_a_quote_is_scanned(labels: Path, tmp_path: Path) -> None:
    """A column named with a `"` is still scanned: holding a token, exit 1 with
    the hit; holding none, exit 0."""
    quoted = 'say "hi"'
    for name, value, expected in (("leaky", "probing", 1), ("clean", "gw01", 0)):
        dataset = tmp_path / f"{name}.duckdb"
        with duckdb.connect(str(dataset)) as con:
            con.execute('CREATE TABLE "a""b" ("say ""hi""" VARCHAR)')
            con.execute('INSERT INTO "a""b" VALUES (?)', [value])
        code, report = run_gate(_GATE, "--labels", labels, "--dataset", dataset)
        assert code == expected, report
        hits = [{"table": 'a"b', "column": quoted, "token": "probing", "count": 1}]
        assert report["hits"] == (hits if expected else [])


PROSE_LABELS = (
    LABELS
    + """\
prose_tokens:
  approach: the intrusion walk's name, in prose
  four attackers: the count of the attacking hosts
"""
)
"""The test vocabulary plus prose phrases for the companion README/manifest."""


def _clean_dataset(path: Path) -> Path:
    """A one-cell dataset holding no token; return its path."""
    with duckdb.connect(str(path)) as con:
        con.execute("CREATE TABLE hosts (name VARCHAR)")
        con.execute("INSERT INTO hosts VALUES ('gw01')")
    return path


def _write_companions(
    root: Path, readme: str, manifest: dict[str, object]
) -> tuple[Path, Path]:
    """Write a README and a manifest into the new directory `root`."""
    root.mkdir()
    readme_path = root / "source-readme.md"
    readme_path.write_text(readme, encoding="utf-8")
    manifest_path = root / "source-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return readme_path, manifest_path


def test_readme_and_manifest_prose_hits(tmp_path: Path) -> None:
    """Prose phrases in the README and in any manifest string (a nested value
    or a key) are hits, case-insensitive, counted per file: exit 1."""
    labels = tmp_path / "labels.yaml"
    labels.write_text(PROSE_LABELS, encoding="utf-8")
    readme, manifest = _write_companions(
        tmp_path / "leaky",
        "# Source Export\n\nFour attackers walk an Approach FSM; the approach"
        " ends inside.\n",
        {
            "scenario_description": "Hosts walk an approach toward intrusion.",
            "tables": [{"name": "hosts", "four attackers": None}],
        },
    )
    code, report = run_gate(
        _GATE,
        "--labels",
        labels,
        "--dataset",
        _clean_dataset(tmp_path / "x.duckdb"),
        "--readme",
        readme,
        "--manifest",
        manifest,
    )
    assert code == 1, report
    assert report["hits"] == [
        {"file": str(readme), "token": "approach", "count": 2},
        {"file": str(readme), "token": "four attackers", "count": 1},
        {"file": str(manifest), "token": "approach", "count": 1},
        {"file": str(manifest), "token": "four attackers", "count": 1},
    ]
    assert report["prose_tokens_checked"] == ["approach", "four attackers"]


def test_clean_prose_passes(tmp_path: Path) -> None:
    """Prose holding no phrase passes, though it carries data tokens as words
    (`inside`, `external`): data tokens are not prose tokens. Exit 0."""
    labels = tmp_path / "labels.yaml"
    labels.write_text(PROSE_LABELS, encoding="utf-8")
    readme, manifest = _write_companions(
        tmp_path / "clean",
        "# Source Export\n\nA firewall log; one external host sits inside the"
        " perimeter's view. The attack signal is behavioural.\n",
        {"scenario_description": None, "tables": [{"name": "hosts"}]},
    )
    code, report = run_gate(
        _GATE,
        "--labels",
        labels,
        "--dataset",
        _clean_dataset(tmp_path / "x.duckdb"),
        "--readme",
        readme,
        "--manifest",
        manifest,
    )
    assert code == 0, report
    assert report["hits"] == []


_SECURITY_LOGS = REPO_ROOT / "docs" / "examples" / "security-logs"
"""The shipped example whose unlabeled-tier prose the shipped phrases guard."""


def _readme_gate(labels: Path, prose: str, root: Path) -> tuple[int, dict[str, object]]:
    """Run the check on `prose` as a README in the new directory `root`."""
    readme, _manifest = _write_companions(root, prose, {})
    return run_gate(
        _GATE,
        "--labels",
        labels,
        "--dataset",
        _clean_dataset(root / "x.duckdb"),
        "--readme",
        readme,
    )


def test_shipped_prose_tokens_hit_the_pre_fix_prose(tmp_path: Path) -> None:
    """The shipped security-logs `prose_tokens` catch the prose that leaked
    before the fix: the world description ("four external hosts walk an
    approach FSM toward intrusion") and the host audit gloss ("the four
    external approach hosts"). Deleting or weakening a phrase fails here."""
    code, report = _readme_gate(
        _SECURITY_LOGS / "labels.yaml",
        "After a 30-day clean baseline, four external hosts walk an approach"
        " FSM toward intrusion.\n\nThe 117 internal workstations plus the four"
        " external approach hosts.\n",
        tmp_path / "pre-fix",
    )
    assert code == 1, report
    readme = str(tmp_path / "pre-fix" / "source-readme.md")
    assert report["hits"] == [
        {"file": readme, "token": "approach", "count": 2},
        {"file": readme, "token": "four external", "count": 2},
    ]


def _hunt_scenario() -> str:
    """The `## scenario` body of the shipped hunt handout overlay."""
    text = (_SECURITY_LOGS / "README-hunt.md").read_text(encoding="utf-8")
    return text.split("\n## scenario\n", 1)[1].split("\n## ", 1)[0]


def _events_source_descriptions() -> str:
    """Every `description:` the shipped source config's event sources declare
    (the host sources re-voice their audit gloss; the others declare none)."""
    config = yaml.safe_load(
        (_SECURITY_LOGS / "source.yaml").read_text(encoding="utf-8")
    )
    sources = config["source"]["events"]["sources"]
    return "\n\n".join(s["description"] for s in sources if "description" in s)


@pytest.mark.parametrize(
    "prose",
    [_hunt_scenario, _events_source_descriptions],
    ids=["hunt-scenario", "events-source-descriptions"],
)
def test_shipped_unlabeled_prose_passes_shipped_prose_tokens(
    prose: Callable[[], str], tmp_path: Path
) -> None:
    """Each shipped unlabeled-tier text a student reads -- the hunt handout's
    scenario, the audit's event-source glosses -- carries no shipped prose
    phrase: exit 0."""
    text = prose()
    assert text.strip()
    code, report = _readme_gate(
        _SECURITY_LOGS / "labels.yaml", text, tmp_path / "shipped"
    )
    assert code == 0, report
    assert report["hits"] == []


def test_prose_check_without_prose_tokens_is_ungated(
    labels: Path, tmp_path: Path
) -> None:
    """`--readme` against a vocabulary declaring no `prose_tokens`: exit 3,
    named malformed -- prose is never checked against an absent list."""
    readme, _manifest = _write_companions(
        tmp_path / "companions", "# Source Export\n", {}
    )
    code, report = run_gate(
        _GATE,
        "--labels",
        labels,
        "--dataset",
        _clean_dataset(tmp_path / "x.duckdb"),
        "--readme",
        readme,
    )
    assert code == 3, report
    assert "prose_tokens" in str(report["reason"])


def test_unparseable_manifest_is_ungated(tmp_path: Path) -> None:
    """A manifest that is not JSON: exit 3, never a pass."""
    labels = tmp_path / "labels.yaml"
    labels.write_text(PROSE_LABELS, encoding="utf-8")
    manifest = tmp_path / "source-manifest.json"
    manifest.write_text("{not json", encoding="utf-8")
    code, report = run_gate(
        _GATE,
        "--labels",
        labels,
        "--dataset",
        _clean_dataset(tmp_path / "x.duckdb"),
        "--manifest",
        manifest,
    )
    assert code == 3, report
    assert report["gated"] is False
