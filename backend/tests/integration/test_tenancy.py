"""Tenant isolation tests for the repository query layer.

Every read helper must filter by the acting user's membership. These tests
create two tenants and assert that a user in tenant A can never observe
tenant B's organization or repository, even when the UUID is known.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy.orm import Session

from app.models import OrganizationRole
from app.repositories.github_repositories import (
    get_repository_for_user,
    list_repositories_for_user,
)
from app.repositories.organizations import (
    get_organization_for_user,
    list_organizations_for_user,
)
from tests.factories import (
    make_installation,
    make_organization,
    make_repository,
    make_user,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not configured"
)


def test_user_only_lists_own_organizations(db_session: Session) -> None:
    alice = make_user(db_session)
    bob = make_user(db_session)
    alice_org = make_organization(db_session, alice)
    bob_org = make_organization(db_session, bob)

    assert list(list_organizations_for_user(db_session, alice.id)) == [alice_org]
    assert get_organization_for_user(db_session, bob_org.id, alice.id) is None


def test_user_cannot_fetch_another_tenants_repository(db_session: Session) -> None:
    alice = make_user(db_session)
    bob = make_user(db_session)
    alice_org = make_organization(db_session, alice)
    bob_org = make_organization(db_session, bob)
    alice_repo = make_repository(db_session, make_installation(db_session, alice_org))
    bob_repo = make_repository(db_session, make_installation(db_session, bob_org))

    assert list(list_repositories_for_user(db_session, alice.id)) == [alice_repo]
    assert get_repository_for_user(db_session, alice_repo.id, alice.id) is alice_repo
    assert get_repository_for_user(db_session, bob_repo.id, alice.id) is None


def test_membership_role_is_persisted(db_session: Session) -> None:
    user = make_user(db_session)
    org = make_organization(db_session, user, role=OrganizationRole.VIEWER)
    membership = org.members[0]
    db_session.refresh(membership)
    assert membership.role == OrganizationRole.VIEWER
