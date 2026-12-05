"""Tests for exporters/streaming/routing.py — Layer-A-only routing surface.

Covers route_attributes and membership_route_attributes. Layer B
(topic_template, groups) is retired; a declared stream's `name` is the topic,
carried straight through by the engine — there is nothing left in routing.py
to resolve or enumerate.
"""

from __future__ import annotations

from fabulexa_forge.exporters.streaming.routing import (
    membership_route_attributes,
    route_attributes,
)

# ---------------------------------------------------------------------------
# Tests: route_attributes
# ---------------------------------------------------------------------------


class TestRouteAttributes:
    """route_attributes: the route_table leaf is the kind."""

    def test_returns_kind_and_route_table(self) -> None:
        """A kind's attributes are exactly kind and route_table."""
        result = route_attributes("device")
        assert result == {"kind": "device", "route_table": "device"}
        assert "sub_type" not in result

    def test_route_table_leaf_is_the_kind(self) -> None:
        """The route_table leaf is the kind, for every kind."""
        for kind in ("actor", "customer", "staff"):
            assert route_attributes(kind)["route_table"] == kind


# ---------------------------------------------------------------------------
# membership_route_attributes tests
# ---------------------------------------------------------------------------


class TestMembershipRouteAttributes:
    """Tests for membership_route_attributes Layer-A route attributes."""

    def test_returns_expected_attrs(self) -> None:
        """Result contains owner_kind, property, and route_table with correct values."""
        attrs = membership_route_attributes("queue", "waiters")
        assert attrs["owner_kind"] == "queue"
        assert attrs["property"] == "waiters"
        assert attrs["route_table"] == "queue__waiters"

    def test_no_sub_type_key(self) -> None:
        """Result does not contain a 'sub_type' key."""
        attrs = membership_route_attributes("team", "members")
        assert "sub_type" not in attrs

    def test_exact_keys(self) -> None:
        """Result has exactly the three expected keys."""
        attrs = membership_route_attributes("actor", "roles")
        assert set(attrs.keys()) == {"owner_kind", "property", "route_table"}

    def test_route_table_format(self) -> None:
        """route_table uses double underscore separator."""
        attrs = membership_route_attributes("patient", "ward_assignments")
        assert attrs["route_table"] == "patient__ward_assignments"
