"""Role hierarchy and permission rules.

Roles are ordered: viewer < developer < admin < owner. Checks are expressed as
"at least this role" so adding a role only requires updating the rank table.
The API layer and services both call these helpers - never inline role strings.
"""

from __future__ import annotations

from app.models.enums import OrganizationRole

ROLE_RANK: dict[OrganizationRole, int] = {
    OrganizationRole.VIEWER: 0,
    OrganizationRole.DEVELOPER: 1,
    OrganizationRole.ADMIN: 2,
    OrganizationRole.OWNER: 3,
}

# Roles an admin may assign or manage; only owners touch admins/owners.
ADMIN_MANAGEABLE_ROLES = frozenset({OrganizationRole.VIEWER, OrganizationRole.DEVELOPER})


def role_at_least(role: OrganizationRole, minimum: OrganizationRole) -> bool:
    return ROLE_RANK[role] >= ROLE_RANK[minimum]


def can_manage_member(actor_role: OrganizationRole, target_role: OrganizationRole) -> bool:
    """Can ``actor_role`` change or remove a member holding ``target_role``?"""
    if actor_role is OrganizationRole.OWNER:
        return True
    if actor_role is OrganizationRole.ADMIN:
        return target_role in ADMIN_MANAGEABLE_ROLES
    return False


def can_assign_role(actor_role: OrganizationRole, new_role: OrganizationRole) -> bool:
    """Can ``actor_role`` grant ``new_role``?"""
    if actor_role is OrganizationRole.OWNER:
        return True
    if actor_role is OrganizationRole.ADMIN:
        return new_role in ADMIN_MANAGEABLE_ROLES
    return False
