"""Tests for tools/build_dataset_pack.py.

Loaded through `load_tool` — tools/ is not a package.
Fixture emits are built through the existing tests/_support and
tests/reader emit helpers; no fixture writes a base.json by hand.
"""

from __future__ import annotations

import hashlib
import sys
import tarfile
from pathlib import Path

import duckdb
import pytest
from _support.sidecar_builder import UNSUPPORTED_VERSION_SENTINEL, Defect
from _support.sidecar_builder import write_emit as write_sidecar

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.config.loader import load_corrupt_config
from fabulexa_forge.config.models import CorruptConfig
from fabulexa_forge.datasets.models import DatasetEntry, DatasetManifest
from fabulexa_forge.reader import open_emit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa._gate_runs import load_tool  # noqa: E402
from reader._emit_helpers import MINIMAL_TYPES  # noqa: E402
from reader._emit_helpers import write_minimal_emit as write_reader_emit  # noqa: E402

_REPO_ROOT = Path(__file__).resolve().parents[2]

_DIMENSIONAL_TABLE_YAML = """\
dimensional:
  tables:
    - name: customer
      role: dim
      scd: type1
      source: {grain: records, kind: patient}
      key: [customer_id]
      columns:
        - {name: customer_id, from: record_id}
"""

_DIMENSIONAL_WITH_FILE_SUPPLEMENT_YAML = (
    "title: Test export\nmode: dimensional\n"
    + _DIMENSIONAL_TABLE_YAML
    + """\
supplements:
  - name: region_code
    file: data/region_code.csv
    columns: {code: VARCHAR, label: VARCHAR}
"""
)

_DIMENSIONAL_WITH_INLINE_SUPPLEMENT_YAML = (
    "title: Test export\nmode: dimensional\n"
    + _DIMENSIONAL_TABLE_YAML
    + """\
supplements:
  - name: priority_level
    columns: {level: VARCHAR}
    rows:
      - {level: standard}
"""
)

_STREAM_CONFIG_YAML = """\
content: state-changes
streams:
  - name: patient
    kind: patient
    properties: [status]
"""

_CORRUPT_CONFIG_YAML = """\
seed: 7
operations:
  - kind: null_cells
    name: null_thing_label
    target: {table: records__thing, columns: [prop__label]}
    amount: {rate: 0.5}
"""


pack_builder = load_tool("tools/build_dataset_pack.py", "build_dataset_pack")


def _entry(
    configs: list[str] | None = None,
    commands: list[str] | None = None,
    sha256: str = "0" * 64,
) -> DatasetEntry:
    """Build a well-formed manifest entry driving a test build."""
    return DatasetEntry.model_validate(
        {
            "name": "demo-pack",
            "description": "A demo dataset pack.",
            "url": "https://example.com/demo-pack.tar.gz",
            "sha256": sha256,
            "size_bytes": 1,
            "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
            "configs": configs or ["dimensional.yaml"],
            "commands": commands
            or ["fabulexa-forge export {dir}/dimensional.yaml --out out/"],
        }
    )


def _write_full_example(example_dir: Path, configs: list[str] | None = None) -> None:
    """Write a complete, valid example directory: bundle triple + configs."""
    bundle_dir = example_dir / "bundle"
    bundle_dir.mkdir(parents=True)
    write_reader_emit(bundle_dir)
    (bundle_dir / "ATLAS.md").write_text("# Atlas\n", encoding="utf-8")
    for name in configs or ["dimensional.yaml"]:
        (example_dir / name).write_text(
            "title: Test export\nmode: base\n", encoding="utf-8"
        )


def _write_unsupported_version_example(
    example_dir: Path, configs: list[str] | None = None
) -> None:
    """Write an example directory whose bundle carries an unsupported version."""
    bundle_dir = example_dir / "bundle"
    bundle_dir.mkdir(parents=True)
    write_sidecar(
        bundle_dir,
        types=MINIMAL_TYPES,
        rows={},
        defect=Defect(name="unsupported_version", schema_valid=False),
        base_format_version=UNSUPPORTED_VERSION_SENTINEL,
    )
    duckdb.connect(str(bundle_dir / "run.duckdb")).close()
    (bundle_dir / "ATLAS.md").write_text("# Atlas\n", encoding="utf-8")
    for name in configs or ["dimensional.yaml"]:
        (example_dir / name).write_text(
            "title: Test export\nmode: base\n", encoding="utf-8"
        )


# ---------------------------------------------------------------------------
# Build success + archive contents
# ---------------------------------------------------------------------------


def test_build_success_archive_contents_exact(tmp_path: Path) -> None:
    """The archive contains exactly the bundle triple, the generated COLUMNS.md
    and the configs, no wrapper dir."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "exports").mkdir()
    (example_dir / "exports" / "x.txt").write_text("not packed", encoding="utf-8")
    (example_dir / "demo.yaml").write_text("not packed either", encoding="utf-8")

    out_path = tmp_path / "out" / "demo-pack.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = sorted(m.name for m in archive.getmembers())
    assert names == [
        "bundle/ATLAS.md",
        "bundle/COLUMNS.md",
        "bundle/base.json",
        "bundle/run.duckdb",
        "dimensional.yaml",
    ]


def test_columns_page_is_the_one_rendered_from_the_bundle(tmp_path: Path) -> None:
    """bundle/COLUMNS.md is rendered from the bundle packed beside it; a file of
    that name left in the example's bundle directory is not packed."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "bundle" / "COLUMNS.md").write_text("stale", encoding="utf-8")
    out_path = tmp_path / "out.tar.gz"

    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        member = archive.extractfile("bundle/COLUMNS.md")
        assert member is not None
        page = member.read().decode("utf-8")
    with open_emit(example_dir / "bundle") as emit:
        assert page == pack_builder.render_columns_page(emit.sidecar)
    assert page.startswith("# The columns every table has\n")


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------


def test_determinism_byte_identical(tmp_path: Path) -> None:
    """Building the same tree twice yields byte-identical archives."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)

    first_path = tmp_path / "first.tar.gz"
    second_path = tmp_path / "second.tar.gz"
    stamp_one = pack_builder.build_pack(_entry(), example_dir, first_path)
    stamp_two = pack_builder.build_pack(_entry(), example_dir, second_path)

    assert stamp_one.sha256 == stamp_two.sha256
    assert first_path.read_bytes() == second_path.read_bytes()


def test_determinism_normalization_pinned(tmp_path: Path) -> None:
    """Members are mtime/uid/gid/uname/gname-normalized, mode 0644, sorted order;
    the gzip stream itself carries mtime 0."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    out_path = tmp_path / "out.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        members = archive.getmembers()
    names = [m.name for m in members]
    assert names == sorted(names)
    for member in members:
        assert member.mtime == 0
        assert member.uid == 0
        assert member.gid == 0
        assert member.uname == ""
        assert member.gname == ""
        assert member.mode == 0o644

    # gzip header: bytes 4-7 are the little-endian MTIME field.
    header = out_path.read_bytes()[:10]
    assert header[4:8] == b"\x00\x00\x00\x00"


# ---------------------------------------------------------------------------
# Stamp
# ---------------------------------------------------------------------------


def test_stamp_matches_written_file(tmp_path: Path) -> None:
    """PackStamp.sha256/size_bytes match the written archive file."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    out_path = tmp_path / "out.tar.gz"
    stamp = pack_builder.build_pack(_entry(), example_dir, out_path)

    assert stamp.sha256 == hashlib.sha256(out_path.read_bytes()).hexdigest()
    assert stamp.size_bytes == out_path.stat().st_size
    assert stamp.base_format_version == SUPPORTED_BASE_FORMAT_VERSION


def test_stamp_ignores_authored_sha256(tmp_path: Path) -> None:
    """A garbage-sha entry still builds; the stamp reflects the computed digest."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    out_path = tmp_path / "out.tar.gz"
    entry = _entry(sha256="f" * 64)
    stamp = pack_builder.build_pack(entry, example_dir, out_path)

    assert stamp.sha256 != entry.sha256
    assert stamp.sha256 == hashlib.sha256(out_path.read_bytes()).hexdigest()


def test_render_stamp_fragment_paste_ready() -> None:
    """render_stamp_fragment names the three fields on their own lines."""
    stamp = pack_builder.PackStamp(
        sha256="a" * 64,
        size_bytes=42,
        base_format_version=SUPPORTED_BASE_FORMAT_VERSION,
    )
    fragment = pack_builder.render_stamp_fragment(stamp)
    assert fragment == (
        f"sha256: {'a' * 64}\n"
        "size_bytes: 42\n"
        f"base_format_version: {SUPPORTED_BASE_FORMAT_VERSION}"
    )


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


def test_missing_run_duckdb_names_it(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "bundle" / "run.duckdb").unlink()

    with pytest.raises(pack_builder.PackBuildError, match="run.duckdb"):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_missing_base_json_names_it(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "bundle" / "base.json").unlink()

    with pytest.raises(pack_builder.PackBuildError, match="base.json"):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_missing_atlas_md_names_it(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "bundle" / "ATLAS.md").unlink()

    with pytest.raises(pack_builder.PackBuildError, match="ATLAS.md"):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_no_atlas_packs_a_bundle_without_one(tmp_path: Path) -> None:
    """A world published without an atlas packs the rest of its bundle, and the
    generated COLUMNS.md."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "bundle" / "ATLAS.md").unlink()
    out_path = tmp_path / "out.tar.gz"

    pack_builder.build_pack(_entry(), example_dir, out_path, atlas=False)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = sorted(m.name for m in archive.getmembers())
    assert names == [
        "bundle/COLUMNS.md",
        "bundle/base.json",
        "bundle/run.duckdb",
        "dimensional.yaml",
    ]


def test_no_atlas_refuses_a_bundle_that_has_one(tmp_path: Path) -> None:
    """The flag says there is none: one that is there would be left out unsaid."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)

    with pytest.raises(pack_builder.PackBuildError, match="--no-atlas"):
        pack_builder.build_pack(
            _entry(), example_dir, tmp_path / "out.tar.gz", atlas=False
        )


def test_missing_configs_file_names_it(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").unlink()

    with pytest.raises(pack_builder.PackBuildError, match="dimensional.yaml"):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_unsupported_version_refuses_naming_found_version(tmp_path: Path) -> None:
    """A bundle open_emit refuses (unsupported version) surfaces the reader's
    own diagnostic, naming found_version."""
    example_dir = tmp_path / "example"
    _write_unsupported_version_example(example_dir)

    with pytest.raises(
        pack_builder.PackBuildError, match=str(UNSUPPORTED_VERSION_SENTINEL)
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_unreadable_calendar_is_a_build_refusal(tmp_path: Path) -> None:
    """A start the page cannot put on a calendar refuses the build by name."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "bundle" / "run.duckdb").unlink()
    write_sidecar(
        example_dir / "bundle",
        types=MINIMAL_TYPES,
        rows={},
        extra={"runtime": {"timezone": "UTC", "start_datetime": "2024-01-01T00:00:00"}},
    )

    with pytest.raises(pack_builder.PackBuildError, match="start_datetime is naive"):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


# ---------------------------------------------------------------------------
# Loader gate + supplement-file carriage
# ---------------------------------------------------------------------------


def test_file_supplement_becomes_archive_member(tmp_path: Path) -> None:
    """A file supplement's source lands as a member at its config-relative
    path, with the source bytes, in sorted member order."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        _DIMENSIONAL_WITH_FILE_SUPPLEMENT_YAML, encoding="utf-8"
    )
    data_dir = example_dir / "data"
    data_dir.mkdir()
    csv_bytes = b"code,label\nUS,United States\n"
    (data_dir / "region_code.csv").write_bytes(csv_bytes)

    out_path = tmp_path / "out" / "demo-pack.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = [m.name for m in archive.getmembers()]
        member = archive.extractfile("data/region_code.csv")
        assert member is not None
        member_bytes = member.read()

    assert names == sorted(names)
    assert "data/region_code.csv" in names
    assert member_bytes == csv_bytes


def test_file_supplement_archive_byte_identical_across_runs(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        _DIMENSIONAL_WITH_FILE_SUPPLEMENT_YAML, encoding="utf-8"
    )
    data_dir = example_dir / "data"
    data_dir.mkdir()
    (data_dir / "region_code.csv").write_text(
        "code,label\nUS,United States\n", encoding="utf-8"
    )

    first_path = tmp_path / "first.tar.gz"
    second_path = tmp_path / "second.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, first_path)
    pack_builder.build_pack(_entry(), example_dir, second_path)

    assert first_path.read_bytes() == second_path.read_bytes()


def test_inline_only_supplement_adds_no_member(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        _DIMENSIONAL_WITH_INLINE_SUPPLEMENT_YAML, encoding="utf-8"
    )

    out_path = tmp_path / "out.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = sorted(m.name for m in archive.getmembers())
    assert names == [
        "bundle/ATLAS.md",
        "bundle/COLUMNS.md",
        "bundle/base.json",
        "bundle/run.duckdb",
        "dimensional.yaml",
    ]


def test_readme_overlay_becomes_archive_member(tmp_path: Path) -> None:
    """A config's `readme_overlay` file lands as a member at its
    config-relative path with the source bytes, so the packed config runs
    from the extracted pack."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\nreadme_overlay: notes/README-overlay.md\n"
        + _DIMENSIONAL_TABLE_YAML,
        encoding="utf-8",
    )
    (example_dir / "notes").mkdir()
    overlay_bytes = b"## overview\n\nDomain prose.\n"
    (example_dir / "notes" / "README-overlay.md").write_bytes(overlay_bytes)

    out_path = tmp_path / "out" / "demo-pack.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = [m.name for m in archive.getmembers()]
        member = archive.extractfile("notes/README-overlay.md")
        assert member is not None
        member_bytes = member.read()

    assert names == sorted(names)
    assert "notes/README-overlay.md" in names
    assert member_bytes == overlay_bytes


def test_overlay_named_by_two_configs_is_one_member(tmp_path: Path) -> None:
    """Two configs naming the same `readme_overlay` (security-logs'
    `dimensional.yaml` and `base.yaml` share README-evaluate.md): the archive
    holds it once."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir, ["dimensional.yaml", "base.yaml"])
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\nreadme_overlay: README-evaluate.md\n"
        + _DIMENSIONAL_TABLE_YAML,
        encoding="utf-8",
    )
    (example_dir / "base.yaml").write_text(
        "title: Test export\nmode: base\nreadme_overlay: README-evaluate.md\n",
        encoding="utf-8",
    )
    (example_dir / "README-evaluate.md").write_bytes(b"## overview\n\nShared.\n")

    out_path = tmp_path / "out" / "demo-pack.tar.gz"
    pack_builder.build_pack(
        _entry(configs=["dimensional.yaml", "base.yaml"]), example_dir, out_path
    )

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = [m.name for m in archive.getmembers()]

    assert names.count("README-evaluate.md") == 1
    assert len(names) == len(set(names))


def test_page_no_config_names_becomes_archive_member(tmp_path: Path) -> None:
    """A `README-*.md` beside the configs is packed though no config names it
    (cascade-coffee-supply's README-traps.md); the repo's README.md is not."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    page_bytes = b"# Traps\n\nFor teachers.\n"
    (example_dir / "README-traps.md").write_bytes(page_bytes)
    (example_dir / "README.md").write_bytes(b"# How to run this in the repo\n")

    out_path = tmp_path / "out" / "demo-pack.tar.gz"
    pack_builder.build_pack(_entry(), example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = [m.name for m in archive.getmembers()]
        member = archive.extractfile("README-traps.md")
        assert member is not None
        member_bytes = member.read()

    assert names == sorted(names)
    assert "README.md" not in names
    assert member_bytes == page_bytes


def test_missing_readme_overlay_names_dataset_config_path(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\nreadme_overlay: README-overlay.md\n"
        + _DIMENSIONAL_TABLE_YAML,
        encoding="utf-8",
    )
    # README-overlay.md deliberately not written.

    with pytest.raises(pack_builder.PackBuildError) as excinfo:
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")

    message = str(excinfo.value)
    assert "demo-pack" in message
    assert "dimensional.yaml" in message
    assert "README-overlay.md" in message


def test_readme_overlay_escaping_dataset_directory_refused(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\nreadme_overlay: ../outside.md\n"
        + _DIMENSIONAL_TABLE_YAML,
        encoding="utf-8",
    )
    (tmp_path / "outside.md").write_text("## overview\n\nx\n", encoding="utf-8")

    with pytest.raises(
        pack_builder.PackBuildError, match="outside the dataset directory"
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_stream_config_still_packs_and_loads(tmp_path: Path) -> None:
    """A `streams` top-level config packs through load_stream_config."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir, configs=["stream.yaml"])
    (example_dir / "stream.yaml").write_text(_STREAM_CONFIG_YAML, encoding="utf-8")
    entry = _entry(
        configs=["stream.yaml"],
        commands=["fabulexa-forge stream {dir}/stream.yaml --out out/"],
    )

    out_path = tmp_path / "out.tar.gz"
    pack_builder.build_pack(entry, example_dir, out_path)

    with tarfile.open(out_path, mode="r:gz") as archive:
        names = sorted(m.name for m in archive.getmembers())
    assert "stream.yaml" in names


def test_missing_supplement_file_names_dataset_config_path(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        _DIMENSIONAL_WITH_FILE_SUPPLEMENT_YAML, encoding="utf-8"
    )
    # data/region_code.csv deliberately not written.

    with pytest.raises(pack_builder.PackBuildError) as excinfo:
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")

    message = str(excinfo.value)
    assert "demo-pack" in message
    assert "dimensional.yaml" in message
    assert "region_code.csv" in message


def test_supplement_file_escaping_dataset_directory_refused(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\n"
        + _DIMENSIONAL_TABLE_YAML
        + "supplements:\n"
        "  - name: region_code\n"
        "    file: ../outside.csv\n"
        "    columns: {code: VARCHAR, label: VARCHAR}\n",
        encoding="utf-8",
    )
    (tmp_path / "outside.csv").write_text(
        "code,label\nUS,United States\n", encoding="utf-8"
    )

    with pytest.raises(
        pack_builder.PackBuildError, match="outside the dataset directory"
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_supplement_absolute_path_refused(tmp_path: Path) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    outside_path = tmp_path / "abs_outside.csv"
    outside_path.write_text("code,label\nUS,United States\n", encoding="utf-8")
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\n"
        + _DIMENSIONAL_TABLE_YAML
        + "supplements:\n"
        "  - name: region_code\n"
        f'    file: "{outside_path}"\n'
        "    columns: {code: VARCHAR, label: VARCHAR}\n",
        encoding="utf-8",
    )

    with pytest.raises(
        pack_builder.PackBuildError, match="outside the dataset directory"
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_malformed_config_yaml_carries_dataset_and_config_prefix(
    tmp_path: Path,
) -> None:
    """Malformed YAML syntax refuses through load_yaml_mapping's own ConfigError,
    still carrying the dataset/config prefix."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text("a: [unclosed", encoding="utf-8")

    with pytest.raises(
        pack_builder.PackBuildError,
        match=r"dataset 'demo-pack': config 'dimensional\.yaml': invalid YAML",
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def test_config_neither_export_stream_nor_corrupt_refused(tmp_path: Path) -> None:
    """A document with none of `mode`, `streams`, `operations` is refused."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text("grain: event\n", encoding="utf-8")

    with pytest.raises(
        pack_builder.PackBuildError,
        match=(
            r"dataset 'demo-pack': config 'dimensional\.yaml': "
            r"neither an export, a stream nor a corrupt config$"
        ),
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


def _corrupt_entry() -> DatasetEntry:
    """An entry packing an export config beside a corrupt config."""
    return _entry(
        configs=["dimensional.yaml", "corrupt.yaml"],
        commands=[
            "fabulexa-forge corrupt {dir}/bundle --config {dir}/corrupt.yaml"
            " --out corrupted/"
        ],
    )


def test_corrupt_config_packs_at_root_and_loads(tmp_path: Path) -> None:
    """An entry listing `corrupt.yaml` packs it at the archive root, byte-identical
    across two builds; the extracted file loads through load_corrupt_config."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir, ["dimensional.yaml", "corrupt.yaml"])
    (example_dir / "corrupt.yaml").write_text(_CORRUPT_CONFIG_YAML, encoding="utf-8")

    first_path = tmp_path / "first.tar.gz"
    second_path = tmp_path / "second.tar.gz"
    pack_builder.build_pack(_corrupt_entry(), example_dir, first_path)
    pack_builder.build_pack(_corrupt_entry(), example_dir, second_path)

    extract_dir = tmp_path / "extracted"
    with tarfile.open(first_path, mode="r:gz") as archive:
        names = sorted(m.name for m in archive.getmembers())
        archive.extractall(extract_dir, filter="data")
    assert names == [
        "bundle/ATLAS.md",
        "bundle/COLUMNS.md",
        "bundle/base.json",
        "bundle/run.duckdb",
        "corrupt.yaml",
        "dimensional.yaml",
    ]
    assert first_path.read_bytes() == second_path.read_bytes()
    loaded = load_corrupt_config(extract_dir / "corrupt.yaml")
    assert isinstance(loaded, CorruptConfig)
    assert [op.name for op in loaded.operations] == ["null_thing_label"]


def test_corrupt_config_loader_refusal_is_build_refusal(tmp_path: Path) -> None:
    """A `corrupt.yaml` its loader refuses (an empty `operations` list) refuses the
    build with the loader's diagnostic under the dataset/config prefix."""
    example_dir = tmp_path / "example"
    _write_full_example(example_dir, ["dimensional.yaml", "corrupt.yaml"])
    (example_dir / "corrupt.yaml").write_text(
        "seed: 7\noperations: []\n", encoding="utf-8"
    )

    with pytest.raises(
        pack_builder.PackBuildError,
        match=(
            r"(?s)^dataset 'demo-pack': config 'corrupt\.yaml': "
            r"corrupt config validation failed: .*operations must not be empty"
        ),
    ):
        pack_builder.build_pack(_corrupt_entry(), example_dir, tmp_path / "out.tar.gz")


def test_config_loader_refusal_carries_dataset_and_config_prefix(
    tmp_path: Path,
) -> None:
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    (example_dir / "dimensional.yaml").write_text(
        "title: Test export\nmode: dimensional\nbogus_field: true\n", encoding="utf-8"
    )

    with pytest.raises(
        pack_builder.PackBuildError,
        match=r"dataset 'demo-pack': config 'dimensional\.yaml': ",
    ):
        pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")


# ---------------------------------------------------------------------------
# main()
# ---------------------------------------------------------------------------


def test_main_unknown_name_exits_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = DatasetManifest.model_validate({"datasets": [_entry().model_dump()]})
    monkeypatch.setattr(pack_builder, "load_manifest", lambda: manifest)
    monkeypatch.setattr(pack_builder, "_REPO_ROOT", tmp_path)

    exit_code = pack_builder.main(["nope", "--out", str(tmp_path / "out")])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "nope" in captured.err
    assert "demo-pack" in captured.err
    assert captured.out == ""


def test_main_success_writes_archive_and_prints_stamp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = _entry()
    manifest = DatasetManifest.model_validate({"datasets": [entry.model_dump()]})
    monkeypatch.setattr(pack_builder, "load_manifest", lambda: manifest)
    monkeypatch.setattr(pack_builder, "_REPO_ROOT", tmp_path)
    _write_full_example(tmp_path / "docs" / "examples" / entry.name)

    out_dir = tmp_path / "out"
    exit_code = pack_builder.main([entry.name, "--out", str(out_dir)])

    captured = capsys.readouterr()
    archive_path = out_dir / f"{entry.name}.tar.gz"
    assert exit_code == 0
    assert archive_path.exists()
    assert "sha256:" in captured.out
    assert "size_bytes:" in captured.out
    assert "base_format_version:" in captured.out
    assert captured.err == ""


# ---------------------------------------------------------------------------
# Offline / non-mutating
# ---------------------------------------------------------------------------


def test_never_rewrites_manifest_file(tmp_path: Path) -> None:
    """build_pack never touches the manifest file it was driven from."""
    manifest_path = _REPO_ROOT / "src" / "fabulexa_forge" / "datasets" / "manifest.yaml"
    before = manifest_path.read_bytes()
    example_dir = tmp_path / "example"
    _write_full_example(example_dir)
    pack_builder.build_pack(_entry(), example_dir, tmp_path / "out.tar.gz")
    assert manifest_path.read_bytes() == before
