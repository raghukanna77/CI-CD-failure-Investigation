import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";

import { api, isApiError } from "../api/client";
import type { Member, OrganizationRole } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Alert } from "../components/Alert";
import { Badge } from "../components/Badge";
import { LoadingState } from "../components/States";
import { hasRole } from "../lib/format";

const ROLES: OrganizationRole[] = ["viewer", "developer", "admin", "owner"];

function assignableRoles(actor: OrganizationRole): OrganizationRole[] {
  if (actor === "owner") return ROLES;
  if (actor === "admin") return ["viewer", "developer"];
  return [];
}

function manageable(actor: OrganizationRole, target: OrganizationRole): boolean {
  if (actor === "owner") return true;
  if (actor === "admin") return target === "viewer" || target === "developer";
  return false;
}

export function MembersPage() {
  const { organizationId = "" } = useParams();
  const { me } = useAuth();
  const membership = me?.memberships.find((item) => item.organization_id === organizationId);
  const actorRole = membership?.role ?? "viewer";
  const [members, setMembers] = useState<Member[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyUserId, setBusyUserId] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!membership) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setMembers(await api.listMembers(organizationId));
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not load organization members.");
    } finally {
      setLoading(false);
    }
  }, [organizationId, membership]);

  useEffect(() => {
    void load();
  }, [load]);

  const changeRole = async (member: Member, role: OrganizationRole) => {
    setBusyUserId(member.user_id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateMemberRole(organizationId, member.user_id, role);
      setMembers((current) =>
        current.map((item) => (item.user_id === updated.user_id ? updated : item)),
      );
      setNotice(`${updated.login} is now ${updated.role}.`);
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not change the member role.");
    } finally {
      setBusyUserId(null);
    }
  };

  const remove = async (member: Member) => {
    setBusyUserId(member.user_id);
    setError(null);
    setNotice(null);
    try {
      await api.removeMember(organizationId, member.user_id);
      setMembers((current) => current.filter((item) => item.user_id !== member.user_id));
      setNotice(`${member.login} was removed from the organization.`);
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not remove the member.");
    } finally {
      setBusyUserId(null);
    }
  };

  if (!membership) {
    return (
      <Alert title="Organization unavailable">
        You are not a member of this organization, or it does not exist.
      </Alert>
    );
  }

  const options = assignableRoles(actorRole);
  const canAdminister = hasRole(actorRole, "admin");

  return (
    <section className="page">
      <div className="page-header">
        <div>
          <p className="eyebrow">Organization / {membership.organization_name}</p>
          <h1>Members</h1>
          <p className="page-subtitle">
            Roles are enforced by the backend: viewer, developer, admin and owner.
          </p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={() => void load()}>
          Refresh
        </button>
      </div>

      {error ? <Alert>{error}</Alert> : null}
      {notice ? <Alert tone="success">{notice}</Alert> : null}
      {!canAdminister ? (
        <Alert tone="info">Only admins and owners can change or remove members.</Alert>
      ) : null}

      {loading ? (
        <LoadingState label="Loading members..." />
      ) : (
        <div className="card table-card">
          <table className="data-table">
            <thead>
              <tr>
                <th>Member</th>
                <th>Role</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {members.map((member) => {
                const isSelf = member.user_id === me?.user.id;
                const canManage = canAdminister && manageable(actorRole, member.role);
                return (
                  <tr key={member.user_id}>
                    <td>
                      <div className="strong-link">
                        {member.login}
                        {isSelf ? <span className="muted small"> (you)</span> : null}
                      </div>
                      <div className="muted small">{member.name ?? "—"}</div>
                    </td>
                    <td>
                      {canManage && options.length > 0 ? (
                        <select
                          aria-label={`Role for ${member.login}`}
                          value={member.role}
                          disabled={busyUserId === member.user_id}
                          onChange={(event) =>
                            void changeRole(member, event.target.value as OrganizationRole)
                          }
                        >
                          {[member.role, ...options.filter((role) => role !== member.role)]
                            .sort((a, b) => ROLES.indexOf(a) - ROLES.indexOf(b))
                            .map((role) => (
                              <option key={role} value={role}>
                                {role}
                              </option>
                            ))}
                        </select>
                      ) : (
                        <Badge tone={member.role === "owner" ? "accent" : "neutral"}>
                          {member.role}
                        </Badge>
                      )}
                    </td>
                    <td className="cell-actions">
                      {canManage ? (
                        <button
                          type="button"
                          className="btn btn-danger-outline btn-sm"
                          disabled={busyUserId === member.user_id}
                          onClick={() => void remove(member)}
                        >
                          Remove
                        </button>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
