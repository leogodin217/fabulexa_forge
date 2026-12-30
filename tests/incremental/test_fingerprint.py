"""Tests for incremental/fingerprint.py — compute_fingerprint.

All tests are pure: no IO, no DuckDB, no emit.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from fabulexa_forge.anchor import EffectiveAnchor, anchor_to_json
from fabulexa_forge.config.models import ExportConfig
from fabulexa_forge.incremental.fingerprint import (
    _FINGERPRINT_EXCLUDE,
    compute_fingerprint,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MINIMAL_CONFIG_YAML = {
    "title": "Test export",
    "mode": "dimensional",
    "dimensional": {
        "tables": [
            {
                "name": "dim_x",
                "role": "dim",
                "scd": "type1",
                "source": {"grain": "records", "kind": "actor"},
                "key": ["id"],
                "columns": [{"name": "id", "from": "record_id"}],
            }
        ]
    },
}


def _config(**overrides: object) -> ExportConfig:
    data = dict(_MINIMAL_CONFIG_YAML)
    data.update(overrides)
    return ExportConfig.model_validate(data)


def _anchor(tz_key: str = "UTC") -> EffectiveAnchor:
    return EffectiveAnchor(
        start_instant=datetime.fromisoformat("2020-03-01T00:00:00+00:00"),
        timezone=ZoneInfo(tz_key),
    )


def _fp(
    *,
    config: ExportConfig | None = None,
    anchor: EffectiveAnchor | None = _anchor(),
    sidecar_sha256: str = "a" * 64,
    fork_path: str = "root",
    fmt: str = "duckdb",
    package_version: str = "1.0.0",
) -> str:
    c = config if config is not None else _config()
    return compute_fingerprint(
        config=c,
        anchor=anchor,
        sidecar_sha256=sidecar_sha256,
        fork_path=fork_path,
        fmt=fmt,  # type: ignore[arg-type]
        package_version=package_version,
        supplements=(),
    )


# ---------------------------------------------------------------------------
# Basic properties
# ---------------------------------------------------------------------------


def test_fingerprint_is_64_char_hex() -> None:
    """Fingerprint is a 64-character lowercase hex string (SHA-256)."""
    result = _fp()
    assert len(result) == 64
    assert result == result.lower()
    assert all(c in "0123456789abcdef" for c in result)


def test_fingerprint_stable_across_calls() -> None:
    """Same inputs → same fingerprint every call."""
    assert _fp() == _fp()


# ---------------------------------------------------------------------------
# Sensitivity: every input change produces a different digest
# ---------------------------------------------------------------------------


def test_fingerprint_changes_on_sidecar_sha256() -> None:
    """Different sidecar digest → different fingerprint."""
    a = _fp(sidecar_sha256="a" * 64)
    b = _fp(sidecar_sha256="b" * 64)
    assert a != b


def test_fingerprint_changes_on_fork_path() -> None:
    """Different fork_path → different fingerprint."""
    a = _fp(fork_path="root")
    b = _fp(fork_path="root/branch1")
    assert a != b


def test_fingerprint_changes_on_fmt() -> None:
    """Different fmt → different fingerprint."""
    a = _fp(fmt="duckdb")
    b = _fp(fmt="csv")
    assert a != b


def test_fingerprint_changes_on_package_version() -> None:
    """Different package_version → different fingerprint."""
    a = _fp(package_version="1.0.0")
    b = _fp(package_version="1.0.1")
    assert a != b


def test_fingerprint_changes_on_anchor_instant() -> None:
    """Different anchor.start_instant → different fingerprint."""
    anchor_a = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2020-03-01T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    anchor_b = EffectiveAnchor(
        start_instant=datetime.fromisoformat("2020-03-02T00:00:00+00:00"),
        timezone=ZoneInfo("UTC"),
    )
    a = _fp(anchor=anchor_a)
    b = _fp(anchor=anchor_b)
    assert a != b


def test_fingerprint_changes_on_anchor_zone() -> None:
    """Different anchor.timezone → different fingerprint."""
    a = _fp(anchor=_anchor("UTC"))
    b = _fp(anchor=_anchor("Europe/London"))
    assert a != b


def test_fingerprint_changes_on_anchor_none() -> None:
    """anchor=None vs anchor present → different fingerprint."""
    a = _fp(anchor=None)
    b = _fp(anchor=_anchor())
    assert a != b


# ---------------------------------------------------------------------------
# title and readme_overlay exclusion: presentation-only, never a
# drip-identity input
# ---------------------------------------------------------------------------


def test_fingerprint_unaffected_by_title_changed() -> None:
    """Different titles → same fingerprint."""
    assert _fp(config=_config(title="Ward A")) == _fp(config=_config(title="Ward B"))


def test_fingerprint_unaffected_by_readme_overlay_added() -> None:
    """readme_overlay absent vs. present (same otherwise) → same fingerprint."""
    without_overlay = _config()
    with_overlay = _config(readme_overlay="notes.md")
    assert _fp(config=without_overlay) == _fp(config=with_overlay)


def test_fingerprint_unaffected_by_readme_overlay_changed() -> None:
    """Different readme_overlay values → same fingerprint."""
    overlay_a = _config(readme_overlay="a.md")
    overlay_b = _config(readme_overlay="b.md")
    assert _fp(config=overlay_a) == _fp(config=overlay_b)


def test_fingerprint_unaffected_by_readme_overlay_removed() -> None:
    """readme_overlay present vs. removed (same otherwise) → same fingerprint."""
    with_overlay = _config(readme_overlay="notes.md")
    without_overlay = _config()
    assert _fp(config=with_overlay) == _fp(config=without_overlay)


# ---------------------------------------------------------------------------
# Description-surface exclusion: authored prose, never a drip-identity input
# ---------------------------------------------------------------------------


def _dimensional_config_with_description(description: str) -> ExportConfig:
    """A single-table dimensional config whose sole column carries `description`."""
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_x",
                        "role": "dim",
                        "scd": "type1",
                        "source": {"grain": "records", "kind": "actor"},
                        "key": ["id"],
                        "columns": [
                            {
                                "name": "id",
                                "from": "record_id",
                                "description": description,
                            }
                        ],
                    }
                ]
            },
        }
    )


def test_fingerprint_unaffected_by_dimensional_description_added() -> None:
    """A dimensional column description added, otherwise unchanged config,
    → same fingerprint."""
    without_description = _config()
    with_description = _dimensional_config_with_description("The dim's surrogate key.")
    assert _fp(config=without_description) == _fp(config=with_description)


def test_fingerprint_unaffected_by_dimensional_description_changed() -> None:
    """Different dimensional column description prose → same fingerprint."""
    first = _dimensional_config_with_description("First prose.")
    second = _dimensional_config_with_description("Second prose.")
    assert _fp(config=first) == _fp(config=second)


def test_fingerprint_unaffected_by_source_descriptions_map() -> None:
    """A source `descriptions` map added, changed, or removed → same
    fingerprint as an otherwise-identical config with no `descriptions`."""
    without_descriptions = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "source",
            "source": {"tables": [{"name": "actor_state", "kind": "actor"}]},
        }
    )
    with_descriptions = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "source",
            "source": {
                "tables": [
                    {
                        "name": "actor_state",
                        "kind": "actor",
                        "descriptions": {"record_id": "Opaque record identity."},
                    }
                ]
            },
        }
    )
    changed_descriptions = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "source",
            "source": {
                "tables": [
                    {
                        "name": "actor_state",
                        "kind": "actor",
                        "descriptions": {"record_id": "A different description."},
                    }
                ]
            },
        }
    )
    assert _fp(config=without_descriptions) == _fp(config=with_descriptions)
    assert _fp(config=with_descriptions) == _fp(config=changed_descriptions)


def test_fingerprint_unaffected_by_event_source_description() -> None:
    """An events source's `description` added or changed -> same fingerprint
    as an otherwise-identical config without it."""

    def config(description: str | None) -> ExportConfig:
        source: dict[str, object] = {"kind": "patient"}
        if description is not None:
            source["description"] = description
        return ExportConfig.model_validate(
            {
                "title": "Test export",
                "mode": "source",
                "source": {"events": {"name": "audit", "sources": [source]}},
            }
        )

    assert _fp(config=config(None)) == _fp(config=config("One patient's audit."))
    assert _fp(config=config("One patient's audit.")) == _fp(
        config=config("A different gloss.")
    )


def test_fingerprint_unaffected_by_base_rename_descriptions_map() -> None:
    """A base `rename[].descriptions` map added, changed, or removed → same
    fingerprint as an otherwise-identical config with no `descriptions`."""
    without_descriptions = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "base": {"rename": [{"table": "records__actor", "name": "actors"}]},
        }
    )
    with_descriptions = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "base": {
                "rename": [
                    {
                        "table": "records__actor",
                        "name": "actors",
                        "descriptions": {"record_id": "Opaque record identity."},
                    }
                ]
            },
        }
    )
    changed_descriptions = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "base",
            "base": {
                "rename": [
                    {
                        "table": "records__actor",
                        "name": "actors",
                        "descriptions": {"record_id": "A different description."},
                    }
                ]
            },
        }
    )
    assert _fp(config=without_descriptions) == _fp(config=with_descriptions)
    assert _fp(config=with_descriptions) == _fp(config=changed_descriptions)


# ---------------------------------------------------------------------------
# Table-description-surface exclusion: authored prose, never a drip-identity
# input
# ---------------------------------------------------------------------------


def _dimensional_config_with_table_description(description: str | None) -> ExportConfig:
    """A single-table dimensional config whose table carries `description`
    (or not, when None)."""
    table: dict[str, object] = {
        "name": "dim_x",
        "role": "dim",
        "scd": "type1",
        "source": {"grain": "records", "kind": "actor"},
        "key": ["id"],
        "columns": [{"name": "id", "from": "record_id"}],
    }
    if description is not None:
        table["description"] = description
    return ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {"tables": [table]},
        }
    )


def test_fingerprint_unaffected_by_dimensional_table_description_added() -> None:
    """A dimensional `tables[].description` added, otherwise unchanged
    config, -> same fingerprint."""
    without_description = _dimensional_config_with_table_description(None)
    with_description = _dimensional_config_with_table_description(
        "The dim's own table."
    )
    assert _fp(config=without_description) == _fp(config=with_description)


def test_fingerprint_unaffected_by_dimensional_table_description_changed() -> None:
    """Different dimensional `tables[].description` prose -> same
    fingerprint."""
    first = _dimensional_config_with_table_description("First prose.")
    second = _dimensional_config_with_table_description("Second prose.")
    assert _fp(config=first) == _fp(config=second)


def test_fingerprint_unaffected_by_dimensional_table_description_removed() -> None:
    """`tables[].description` present vs. removed (same otherwise) -> same
    fingerprint."""
    with_description = _dimensional_config_with_table_description("Some prose.")
    without_description = _dimensional_config_with_table_description(None)
    assert _fp(config=with_description) == _fp(config=without_description)


def _source_config_with_table_description(description: str | None) -> ExportConfig:
    """A single-table source config whose `tables[]` declaration carries
    `description` (or not, when None)."""
    table: dict[str, object] = {"name": "actor_state", "kind": "actor"}
    if description is not None:
        table["description"] = description
    return ExportConfig.model_validate(
        {"title": "Test export", "mode": "source", "source": {"tables": [table]}}
    )


def test_fingerprint_unaffected_by_source_table_description() -> None:
    """A source `tables[].description` added, changed, or removed -> same
    fingerprint as an otherwise-identical config with no `description`."""
    without_description = _source_config_with_table_description(None)
    with_description = _source_config_with_table_description(
        "Visit records, operationally."
    )
    changed_description = _source_config_with_table_description("Different prose.")
    assert _fp(config=without_description) == _fp(config=with_description)
    assert _fp(config=with_description) == _fp(config=changed_description)


def _base_config_with_rename_description(description: str | None) -> ExportConfig:
    """A single-rename-entry base config whose entry carries `description`
    (or not, when None)."""
    entry: dict[str, object] = {"table": "records__actor", "name": "actors"}
    if description is not None:
        entry["description"] = description
    return ExportConfig.model_validate(
        {"title": "Test export", "mode": "base", "base": {"rename": [entry]}}
    )


def test_fingerprint_unaffected_by_base_rename_description() -> None:
    """A base `rename[].description` added, changed, or removed -> same
    fingerprint as an otherwise-identical config with no `description`."""
    without_description = _base_config_with_rename_description(None)
    with_description = _base_config_with_rename_description("The actor records table.")
    changed_description = _base_config_with_rename_description("Different prose.")
    assert _fp(config=without_description) == _fp(config=with_description)
    assert _fp(config=with_description) == _fp(config=changed_description)


def _config_with_query_table(**overrides: object) -> ExportConfig:
    """The minimal config with one query table over its `dim_x`."""
    decl: dict[str, object] = {
        "name": "per_id",
        "key": ["id"],
        "query": "SELECT id FROM dim_x",
        **overrides,
    }
    return _config(query_tables=[decl])


def test_fingerprint_unaffected_by_query_table_descriptions() -> None:
    """A query table's `description` and `descriptions` added or changed -> same
    fingerprint: prose may be improved while a drip runs."""
    plain = _fp(config=_config_with_query_table())
    for prose in ("First prose.", "Second prose."):
        described = _config_with_query_table(
            description=prose, descriptions={"id": prose}
        )
        assert _fp(config=described) == plain


def test_fingerprint_changes_on_what_a_query_table_gives() -> None:
    """The query, the key, a link and the table itself count. Would catch a drip
    that goes on under another query than it began with."""
    configs = [
        _config(),
        _config_with_query_table(),
        _config_with_query_table(query="SELECT id FROM dim_x WHERE id > 1"),
        _config_with_query_table(key=["id", "day"]),
        _config_with_query_table(references={"id": "dim_x.id"}),
    ]
    assert len({_fp(config=config) for config in configs}) == len(configs)


def test_fingerprint_changes_on_config() -> None:
    """Different config (extra table) → different fingerprint."""
    cfg_a = _config()
    cfg_b = ExportConfig.model_validate(
        {
            "title": "Test export",
            "mode": "dimensional",
            "dimensional": {
                "tables": [
                    {
                        "name": "dim_x",
                        "role": "dim",
                        "scd": "type1",
                        "source": {"grain": "records", "kind": "actor"},
                        "key": ["id"],
                        "columns": [{"name": "id", "from": "record_id"}],
                    },
                    {
                        "name": "fact_y",
                        "role": "fact",
                        "source": {"grain": "records", "kind": "event"},
                        "key": ["id"],
                        "columns": [{"name": "id", "from": "record_id"}],
                    },
                ]
            },
        }
    )
    assert _fp(config=cfg_a) != _fp(config=cfg_b)


def _fingerprint_before_the_bound_rule(anchor: EffectiveAnchor | None) -> str:
    """`_fp()`'s inputs digested as forge did before an anchored drip's
    fingerprint named its bound rule: the same document without `bounds`."""
    document = {
        "anchor": anchor_to_json(anchor),
        "config": _config().model_dump(mode="json", exclude=_FINGERPRINT_EXCLUDE),
        "fmt": "duckdb",
        "fork_path": "root",
        "package_version": "1.0.0",
        "sidecar_sha256": "a" * 64,
        "supplements": {},
    }
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_an_anchored_drip_begun_before_the_bound_rule_no_longer_matches() -> None:
    """An anchored drip's fingerprint names how its wall-clock bounds become
    offsets, so one stored before that rule differs and its drip halts."""
    anchor = _anchor("America/Los_Angeles")
    assert _fp(anchor=anchor) != _fingerprint_before_the_bound_rule(anchor)


def test_a_sim_time_drips_fingerprint_is_unchanged_by_the_bound_rule() -> None:
    """A sim-time drip converts no wall clock: its fingerprint is as before."""
    assert _fp(anchor=None) == _fingerprint_before_the_bound_rule(None)
