"""README.md's dataset catalog is the packaged manifest's, rendered.

README.md carries the published-dataset statement between the markers
`<!-- datasets:begin -->` and `<!-- datasets:end -->`. The block is a pure
function of `src/fabulexa_forge/datasets/manifest.yaml` (`render_catalog`):
one table row per published dataset, or, while the catalog is empty, the
manifest's own `empty_reason`. CI runs this test, so a manifest change that
the README does not follow fails the build; the failure prints the block to
paste.
"""

from __future__ import annotations

from pathlib import Path

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.datasets.manifest import load_manifest
from fabulexa_forge.datasets.models import DatasetManifest

_README = Path(__file__).resolve().parents[2] / "README.md"
_BEGIN = "<!-- datasets:begin -->"
_END = "<!-- datasets:end -->"


def render_catalog(manifest: DatasetManifest) -> str:
    """The README's dataset block for `manifest`, without its markers."""
    if not manifest.datasets:
        return (
            f"`datasets list` shows no entries: {manifest.empty_reason}. Until a"
            " pack is published, `datasets get <name>` fails (exit `1`) naming"
            " the same reason."
        )
    rows = [f"| `{entry.name}` | {entry.description} |" for entry in manifest.datasets]
    return "\n".join(
        [
            "| Dataset | What it is |",
            "|---|---|",
            *rows,
            "",
            "Fetch one with `fabulexa-forge datasets get <name>`; it prints the"
            " commands to run on it.",
        ]
    )


def readme_catalog(readme: str) -> str:
    """The text between README's catalog markers, stripped."""
    start = readme.index(_BEGIN) + len(_BEGIN)
    return readme[start : readme.index(_END, start)].strip()


def test_readme_catalog_is_the_packaged_manifest() -> None:
    """README.md's block equals the shipped manifest's rendering."""
    expected = render_catalog(load_manifest())
    found = readme_catalog(_README.read_text(encoding="utf-8"))

    assert found == expected, (
        f"README.md's dataset block drifted from the manifest; paste between"
        f" {_BEGIN} and {_END}:\n\n{expected}\n"
    )


def test_a_published_entry_renders_as_a_row() -> None:
    """A manifest with an entry renders a table row naming it, so a release
    that adds a dataset fails the test until README lists it."""
    manifest = DatasetManifest.model_validate(
        {
            "datasets": [
                {
                    "name": "retail",
                    "description": "TechMart's clickstream, three years.",
                    "url": "https://example.com/retail.tar.gz",
                    "sha256": "a" * 64,
                    "size_bytes": 2048,
                    "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
                    "configs": ["dimensional.yaml"],
                    "commands": ["fabulexa-forge export {dir}/dimensional.yaml"],
                }
            ]
        }
    )

    rendered = render_catalog(manifest)

    assert "| `retail` | TechMart's clickstream, three years. |" in rendered
    assert "no entries" not in rendered
