"""Fingerprint computation for incremental drip identity.

A SHA-256 digest over a canonical JSON document that uniquely identifies a
drip session: config, anchor, emit, branch, output format, code version, and,
for an anchored drip, the rule that turns its wall-clock bounds into offsets.
Any change to any input yields a different fingerprint.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any, Literal

from fabulexa_forge.anchor import anchor_to_json
from fabulexa_forge.config.models import canonical_supplement_type

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fabulexa_forge.anchor import EffectiveAnchor
    from fabulexa_forge.config.models import ExportConfig
    from fabulexa_forge.exporters.supplements import ResolvedSupplement

#: Config surfaces excluded from the canonical dump — presentation-only or
#: (the column- and table-level description overrides and the event
#: sources' item-type glosses) authored prose that
#: re-voices but never reshapes an export. Changing any of these mid-drip
#: must not raise a fingerprint mismatch. Nested dict form per Pydantic's
#: `model_dump(exclude=)`.
_FINGERPRINT_EXCLUDE: "dict[str, Any]" = {
    "title": True,
    "readme_overlay": True,
    "dimensional": {
        "tables": {
            "__all__": {
                "description": True,
                "columns": {"__all__": {"description"}},
            }
        }
    },
    "source": {
        "tables": {"__all__": {"descriptions", "description"}},
        "events": {"sources": {"__all__": {"description"}}},
    },
    "base": {"rename": {"__all__": {"descriptions", "description"}}},
    "supplements": {
        "__all__": {"description", "descriptions", "file"},
    },
    "query_tables": {"__all__": {"description", "descriptions"}},
}

#: How an anchored drip's wall-clock bounds become offsets from the anchor:
#: the elapsed time between two UTC instants. Forge once counted the two wall
#: clocks instead, an hour off across a clock change; a drip begun under that
#: rule has no such entry, so its next window refuses (fingerprint mismatch)
#: rather than leave out or repeat the hour. A sim-time drip converts no wall
#: clock and carries no entry.
_ANCHORED_BOUNDS = "utc-elapsed"


def _supplement_fingerprint_entry(supplement: "ResolvedSupplement") -> "dict[str, Any]":
    """One supplement's fingerprint-map entry.

    Args:
        supplement: The resolved supplement.

    Returns:
        `{"columns": [[name, canonical_type], ...], "sha256": hex-or-null}`
        — the column list as an ordered list of pairs (the canonical
        document's sorted keys would otherwise erase a reordering of the
        declared map).
    """
    columns = [
        [name, canonical_supplement_type(type_text)]
        for name, type_text in supplement.decl.columns.items()
    ]
    return {"columns": columns, "sha256": supplement.sha256}


def compute_fingerprint(
    config: "ExportConfig",
    anchor: "EffectiveAnchor | None",
    sidecar_sha256: str,
    fork_path: str,
    fmt: Literal["csv", "duckdb"],
    package_version: str,
    supplements: "Sequence[ResolvedSupplement]",
) -> str:
    """SHA-256 hex over the canonical JSON of every drip-identity input.

    Canonical JSON: UTF-8 bytes, keys sorted, compact (',', ':') separators,
    no NaN/Infinity — over the parsed config (model dump, `title`,
    `readme_overlay` and every column- and table-level description-override
    surface excluded — presentation-only fields an author may add, change, or
    remove mid-drip without it counting as a drip-identity change), the resolved anchor
    (start_instant ISO + IANA key, or null), under an anchor the bound rule
    (`bounds`, `_ANCHORED_BOUNDS`), the base.json digest, the sole
    branch's fork_path, the fmt, the package version, and `supplements`: a
    map from supplement name to `{"columns": [[name, canonical_type], ...],
    "sha256": hex-or-null}`. Any change to any other input yields a new
    fingerprint, halting --next rather than splicing inconsistent windows.

    Args:
        config: The parsed export config.
        anchor: Resolved anchor, or None (serialized as null).
        sidecar_sha256: Hex digest of base.json's bytes.
        fork_path: The sole branch's fork path.
        fmt: Output format.
        package_version: The installed fabulexa_forge version string.
        supplements: The resolved supplement set, declaration order; empty
            when none are declared.

    Returns:
        64-char lowercase hex digest.
    """
    document: dict[str, Any] = {
        "anchor": anchor_to_json(anchor),
        "config": config.model_dump(mode="json", exclude=_FINGERPRINT_EXCLUDE),
        "fmt": fmt,
        "fork_path": fork_path,
        "package_version": package_version,
        "sidecar_sha256": sidecar_sha256,
        "supplements": {
            supplement.decl.name: _supplement_fingerprint_entry(supplement)
            for supplement in supplements
        },
    }
    if anchor is not None:
        document["bounds"] = _ANCHORED_BOUNDS
    canonical = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
