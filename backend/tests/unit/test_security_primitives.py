"""Unit tests for security primitives."""

from __future__ import annotations

import pytest

from app.models.enums import OrganizationRole
from app.security.permissions import (
    can_assign_role,
    can_manage_member,
    role_at_least,
)
from app.security.tokens import generate_token, hash_token, tokens_match


def test_tokens_are_random_and_url_safe() -> None:
    first, second = generate_token(), generate_token()
    assert first != second
    assert len(first) >= 40
    assert all(c.isalnum() or c in "-_" for c in first)


def test_hash_is_deterministic_and_not_reversible_looking() -> None:
    token = generate_token()
    assert hash_token(token) == hash_token(token)
    assert len(hash_token(token)) == 64
    assert token not in hash_token(token)


def test_tokens_match_is_constant_time_equality() -> None:
    assert tokens_match("abc", "abc")
    assert not tokens_match("abc", "abd")
    assert not tokens_match("abc", "abcd")


@pytest.mark.parametrize(
    ("role", "minimum", "expected"),
    [
        (OrganizationRole.VIEWER, OrganizationRole.VIEWER, True),
        (OrganizationRole.VIEWER, OrganizationRole.DEVELOPER, False),
        (OrganizationRole.DEVELOPER, OrganizationRole.VIEWER, True),
        (OrganizationRole.DEVELOPER, OrganizationRole.DEVELOPER, True),
        (OrganizationRole.DEVELOPER, OrganizationRole.ADMIN, False),
        (OrganizationRole.ADMIN, OrganizationRole.DEVELOPER, True),
        (OrganizationRole.ADMIN, OrganizationRole.ADMIN, True),
        (OrganizationRole.ADMIN, OrganizationRole.OWNER, False),
        (OrganizationRole.OWNER, OrganizationRole.OWNER, True),
    ],
)
def test_role_hierarchy(role: OrganizationRole, minimum: OrganizationRole, expected: bool) -> None:
    assert role_at_least(role, minimum) is expected


@pytest.mark.parametrize(
    ("actor", "target", "expected"),
    [
        (OrganizationRole.OWNER, OrganizationRole.OWNER, True),
        (OrganizationRole.OWNER, OrganizationRole.ADMIN, True),
        (OrganizationRole.OWNER, OrganizationRole.VIEWER, True),
        (OrganizationRole.ADMIN, OrganizationRole.ADMIN, False),
        (OrganizationRole.ADMIN, OrganizationRole.OWNER, False),
        (OrganizationRole.ADMIN, OrganizationRole.DEVELOPER, True),
        (OrganizationRole.ADMIN, OrganizationRole.VIEWER, True),
        (OrganizationRole.DEVELOPER, OrganizationRole.VIEWER, False),
        (OrganizationRole.VIEWER, OrganizationRole.VIEWER, False),
    ],
)
def test_can_manage_member(
    actor: OrganizationRole, target: OrganizationRole, expected: bool
) -> None:
    assert can_manage_member(actor, target) is expected


@pytest.mark.parametrize(
    ("actor", "new_role", "expected"),
    [
        (OrganizationRole.OWNER, OrganizationRole.OWNER, True),
        (OrganizationRole.OWNER, OrganizationRole.VIEWER, True),
        (OrganizationRole.ADMIN, OrganizationRole.ADMIN, False),
        (OrganizationRole.ADMIN, OrganizationRole.OWNER, False),
        (OrganizationRole.ADMIN, OrganizationRole.DEVELOPER, True),
        (OrganizationRole.DEVELOPER, OrganizationRole.VIEWER, False),
        (OrganizationRole.VIEWER, OrganizationRole.VIEWER, False),
    ],
)
def test_can_assign_role(
    actor: OrganizationRole, new_role: OrganizationRole, expected: bool
) -> None:
    assert can_assign_role(actor, new_role) is expected
