"""Tests for the flat presentation_keys typed view (KeyClaim, PresentationKeys,
Sidecar.presentation_keys()) and its coherence clauses.

Raw-sidecar-dict helpers in the test_sidecar.py style: Sidecar.from_raw is
exercised directly against hand-built dicts, bypassing the vendored JSON
Schema (that is C1's job) so a fixture can express exactly the one
coherence defect a test targets.
"""

from __future__ import annotations

import pytest
from _support.sidecar_builder import key_space, partition_key

from fabulexa_forge import SUPPORTED_BASE_FORMAT_VERSION
from fabulexa_forge.reader.errors import PresentationKeysInvalidError
from fabulexa_forge.reader.sidecar import Gaps, KeyClaim, KeySpace, Sidecar

# ---------------------------------------------------------------------------
# Raw-dict helpers (sidecar JSON shape, for Sidecar.from_raw fixtures)
# ---------------------------------------------------------------------------

_TRUNK_BRANCH: dict[str, object] = {
    "fork_path": "trunk",
    "parent": None,
    "forked_at": None,
    "slice_at": 0,
}


def _records_table(kind: str, *, presentation_id: bool) -> dict[str, object]:
    """A minimal records__<kind> table, with or without a presentation_id column."""
    columns: list[dict[str, object]] = [{"name": "record_id", "type": "VARCHAR"}]
    if presentation_id:
        columns.append({"name": "presentation_id", "type": "VARCHAR"})
    return {
        "name": f"records__{kind}",
        "category": "records",
        "record_kind": kind,
        "columns": columns,
        "rows": 1,
    }


def _sidecar(
    tables: list[dict[str, object]],
    presentation_keys: dict[str, object] | None,
) -> Sidecar:
    """A Sidecar over a minimal base.json carrying the given tables/block."""
    raw: dict[str, object] = {
        "base_format_version": SUPPORTED_BASE_FORMAT_VERSION,
        "branches": [_TRUNK_BRANCH],
        "tables": tables,
        "types": {},
        "lifecycles": {},
        "engine_kinds": {},
    }
    if presentation_keys is not None:
        raw["presentation_keys"] = presentation_keys
    return Sidecar.from_raw(raw)


def _counter_space() -> dict[str, object]:
    """A conformant counter-class key_space."""
    return key_space("counter", prefix="WARD_", width=3, start=1)


def _ward_sidecar(entry: object) -> Sidecar:
    """A `ward` kind carrying presentation_id, whose block entry is `entry`."""
    return _sidecar([_records_table("ward", presentation_id=True)], {"ward": entry})


def _ward_claim_sidecar(claim: dict[str, object]) -> Sidecar:
    """A `ward` kind whose block entry is `{"key": claim}`."""
    return _ward_sidecar({"key": claim})


def _assert_refused(sidecar: Sidecar, kind: str, clause: str) -> None:
    """presentation_keys() refuses, naming `kind` and `clause`."""
    with pytest.raises(PresentationKeysInvalidError) as excinfo:
        sidecar.presentation_keys()
    message = str(excinfo.value)
    assert f"kind '{kind}'" in message
    assert f"(clause: {clause})" in message


# ---------------------------------------------------------------------------
# The flat view (claim 32)
# ---------------------------------------------------------------------------


def test_presentation_keys_absent_is_no_claims() -> None:
    """No presentation_keys key in the sidecar -> presentation_keys() is None."""
    sidecar = _sidecar([_records_table("ward", presentation_id=True)], None)
    assert sidecar.presentation_keys() is None


def test_key_returns_claim_verbatim() -> None:
    """key(kind) carries the entry's claim verbatim as a KeyClaim."""
    space = key_space("counter", prefix="WARD_", width=3, start=7, gaps=(0.25, 4))
    keys = _ward_claim_sidecar(partition_key(space)).presentation_keys()
    assert keys is not None
    assert keys.key("ward") == KeyClaim(
        unique_within="emit",
        branch_stable=False,
        slice_stable=False,
        key_space=KeySpace(
            space_class="counter",
            prefix="WARD_",
            width=3,
            start=7,
            gaps=Gaps(rate=0.25, max=4),
        ),
    )


def test_key_non_digit_class_carries_no_texture() -> None:
    """A uuid claim's key space carries no prefix/width/start/gaps."""
    keys = _ward_claim_sidecar(partition_key(key_space("uuid"))).presentation_keys()
    assert keys is not None
    assert keys.key("ward") == KeyClaim(
        unique_within="branch",
        branch_stable=True,
        slice_stable=True,
        key_space=KeySpace(
            space_class="uuid", prefix=None, width=None, start=None, gaps=None
        ),
    )


def test_kinds_in_block_order() -> None:
    """kinds() reflects the block's own order, never re-sorted."""
    keys = _sidecar(
        [
            _records_table("zebra", presentation_id=True),
            _records_table("apple", presentation_id=True),
        ],
        {
            "zebra": {"key": partition_key(_counter_space())},
            "apple": {"key": partition_key(key_space("record_id"))},
        },
    ).presentation_keys()
    assert keys is not None
    assert keys.kinds() == ("zebra", "apple")


def test_key_unclaimed_kind_raises_key_error() -> None:
    """key() of a kind the block does not claim raises KeyError."""
    keys = _ward_claim_sidecar(partition_key(_counter_space())).presentation_keys()
    assert keys is not None
    with pytest.raises(KeyError):
        keys.key("bed")


# ---------------------------------------------------------------------------
# Coherence clauses (claim 33) — kind membership
# ---------------------------------------------------------------------------


def test_presentation_id_kind_missing_from_block_refused() -> None:
    """A kind carrying presentation_id with no block entry is refused."""
    sidecar = _sidecar(
        [
            _records_table("ward", presentation_id=True),
            _records_table("bed", presentation_id=True),
        ],
        {"ward": {"key": partition_key(_counter_space())}},
    )
    _assert_refused(sidecar, "bed", "kind membership")


def test_block_kind_without_presentation_id_refused() -> None:
    """A block entry for a kind whose table has no presentation_id is refused."""
    sidecar = _sidecar(
        [_records_table("ward", presentation_id=False)],
        {"ward": {"key": partition_key(_counter_space())}},
    )
    _assert_refused(sidecar, "ward", "kind membership")


# ---------------------------------------------------------------------------
# Coherence clauses (claim 33) — entry shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "entry",
    [
        pytest.param({}, id="no-key"),
        pytest.param(
            {"key": partition_key(key_space("uuid")), "extra": 1}, id="extra-member"
        ),
        pytest.param("not-an-object", id="not-an-object"),
    ],
)
def test_entry_not_exactly_key_refused(entry: object) -> None:
    """An entry that is not exactly {"key": ...} is refused."""
    _assert_refused(_ward_sidecar(entry), "ward", "entry shape")


@pytest.mark.parametrize(
    "member", ["unique_within", "branch_stable", "slice_stable", "key_space"]
)
def test_claim_missing_member_refused(member: str) -> None:
    """A claim missing a scalar or key_space is refused."""
    claim = partition_key(_counter_space())
    del claim[member]
    _assert_refused(_ward_claim_sidecar(claim), "ward", "entry shape")


# ---------------------------------------------------------------------------
# Coherence clauses (claim 33) — scalar–key-space coupling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("space", "member", "value"),
    [
        pytest.param(_counter_space(), "unique_within", "branch", id="counter"),
        pytest.param(
            key_space("record_index", prefix="B_", width=2, start=1),
            "branch_stable",
            True,
            id="record_index-branch-stable",
        ),
        pytest.param(key_space("uuid"), "slice_stable", False, id="uuid"),
        pytest.param(key_space("record_id"), "unique_within", "emit", id="record_id"),
    ],
)
def test_scalar_coupling_broken_refused(
    space: dict[str, object], member: str, value: object
) -> None:
    """Each class's scalar coupling, broken, is refused."""
    claim = {**partition_key(space), member: value}
    _assert_refused(_ward_claim_sidecar(claim), "ward", "scalar-key-space coupling")


def test_record_index_couples_to_branch_false_true() -> None:
    """A record_index claim is branch-unique, branch-unstable, slice-stable."""
    space = key_space("record_index", prefix="B_", width=2, start=1)
    keys = _ward_claim_sidecar(partition_key(space)).presentation_keys()
    assert keys is not None
    claim = keys.key("ward")
    assert (claim.unique_within, claim.branch_stable, claim.slice_stable) == (
        "branch",
        False,
        True,
    )


# ---------------------------------------------------------------------------
# Coherence clauses (claim 33) — key-space shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("member", ["prefix", "width", "start"])
def test_digit_class_missing_texture_refused(member: str) -> None:
    """A digit-rendered class missing prefix/width/start is refused."""
    space = _counter_space()
    del space[member]
    _assert_refused(
        _ward_claim_sidecar(partition_key(space)), "ward", "key-space shape"
    )


@pytest.mark.parametrize(
    ("member", "value"), [("prefix", "W_"), ("width", 3), ("start", 1)]
)
def test_non_digit_class_with_texture_refused(member: str, value: object) -> None:
    """A non-digit-rendered class carrying prefix/width/start is refused."""
    space = {**key_space("uuid"), member: value}
    _assert_refused(
        _ward_claim_sidecar(partition_key(space)), "ward", "key-space shape"
    )


def test_gaps_on_non_digit_class_refused() -> None:
    """gaps on a non-digit-rendered class is refused."""
    space = {**key_space("record_id"), "gaps": {"rate": 0.1, "max": 2}}
    _assert_refused(
        _ward_claim_sidecar(partition_key(space)), "ward", "key-space shape"
    )


# ---------------------------------------------------------------------------
# Mistyped-member refusals — entry shape and key-space shape
# ---------------------------------------------------------------------------


def _counter_claim(**overrides: object) -> dict[str, object]:
    """A conformant counter claim with members of its key_space overridden."""
    return {
        **partition_key(_counter_space()),
        "key_space": {**_counter_space(), **overrides},
    }


@pytest.mark.parametrize(
    ("entry", "clause"),
    [
        pytest.param({"key": "not-an-object"}, "entry shape", id="claim-not-object"),
        pytest.param(
            {"key": {**_counter_claim(), "unique_within": "global"}},
            "entry shape",
            id="unique_within-out-of-domain",
        ),
        pytest.param(
            {"key": {**_counter_claim(), "branch_stable": "no"}},
            "entry shape",
            id="branch_stable-not-bool",
        ),
        pytest.param(
            {"key": {**_counter_claim(), "slice_stable": 0}},
            "entry shape",
            id="slice_stable-not-bool",
        ),
        pytest.param(
            {"key": {**_counter_claim(), "key_space": "counter"}},
            "key-space shape",
            id="key_space-not-object",
        ),
        pytest.param(
            {"key": _counter_claim(**{"class": "serial"})},
            "key-space shape",
            id="class-out-of-enum",
        ),
        pytest.param(
            {"key": _counter_claim(prefix=3)},
            "key-space shape",
            id="prefix-not-string",
        ),
        pytest.param(
            {"key": _counter_claim(width=True)},
            "key-space shape",
            id="width-bool",
        ),
        pytest.param(
            {"key": _counter_claim(start=-1)},
            "key-space shape",
            id="start-negative",
        ),
        pytest.param(
            {"key": _counter_claim(start="1")},
            "key-space shape",
            id="start-not-integer",
        ),
        pytest.param(
            {"key": _counter_claim(gaps="sparse")},
            "key-space shape",
            id="gaps-not-object",
        ),
        pytest.param(
            {"key": _counter_claim(gaps={"rate": 0.1})},
            "key-space shape",
            id="gaps-missing-max",
        ),
        pytest.param(
            {"key": _counter_claim(gaps={"rate": True, "max": 2})},
            "key-space shape",
            id="gaps-rate-bool",
        ),
        pytest.param(
            {"key": _counter_claim(gaps={"rate": 0.1, "max": 2.0})},
            "key-space shape",
            id="gaps-max-not-integer",
        ),
    ],
)
def test_mistyped_member_refused(entry: object, clause: str) -> None:
    """A present but mistyped claim or key-space member is refused."""
    _assert_refused(_ward_sidecar(entry), "ward", clause)
