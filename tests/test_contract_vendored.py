"""The vendored base-layer contract is present, well-formed, and covers the format
version this package supports."""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest
from _support.sidecar_builder import identity_column

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION

_CONTRACT = Path(__file__).resolve().parent.parent / "contract"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MINIMAL_SIDECAR = {
    "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
    "surface": "published",
    "branches": [
        {
            "fork_path": "trunk",
            "parent": None,
            "forked_at": None,
            "slice_at": 0,
            "replication": "",
        }
    ],
    "tables": [
        {
            "name": "history",
            "category": "fixed",
            "columns": [identity_column("fork_path", "VARCHAR")],
            "rows": 0,
        }
    ],
    "types": {},
    "lifecycles": {},
    "engine_kinds": {},
}


def _get_validator() -> jsonschema.Draft202012Validator:
    schema = json.loads((_CONTRACT / "base-format.schema.json").read_text())
    return jsonschema.Draft202012Validator(schema)


# ---------------------------------------------------------------------------
# File-presence and schema-validity
# ---------------------------------------------------------------------------


def test_vendored_files_present() -> None:
    assert (_CONTRACT / "base-format.schema.json").is_file()
    assert (_CONTRACT / "base-format.md").is_file()


def test_schema_is_a_valid_json_schema() -> None:
    schema = json.loads((_CONTRACT / "base-format.schema.json").read_text())
    # Raises SchemaError if the vendored schema is not itself a valid JSON Schema.
    jsonschema.Draft202012Validator.check_schema(schema)


def test_schema_covers_supported_version() -> None:
    """A minimal sidecar at the supported version validates; an empty object does not.

    Guards that SUPPORTED_BASE_FORMAT_VERSION and the vendored schema agree, without
    duplicating the schema's field list here.
    """
    validator = _get_validator()
    validator.validate(_MINIMAL_SIDECAR)

    with pytest.raises(jsonschema.ValidationError):
        validator.validate({})
