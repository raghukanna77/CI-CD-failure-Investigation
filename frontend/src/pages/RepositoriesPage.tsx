import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, isApiError } from "../api/client";
import type { Repository } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Alert } from "../components/Alert";
import { Badge } from "../components/Badge";
import { EmptyState, LoadingState } from "../components/States";
import { formatDate, hasRole } from "../lib/format";

export function RepositoriesPage() {
  const { organizationId = "" } = useParams();
  const { me } = useAuth();
  const navigate = useNavigate();
  const membership = me?.memberships.find((item) => item.organization_id === organizationId);
  const canDevelop = membership ? hasRole(membership.role, "developer") : false;
  const [repositories, setRepositories] = useState<Repository[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!membership) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setRepositories(await api.listRepositories(organizationId));
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not load repositories.");
    } finally {
      setLoading(false);
    }
  }, [organizationId, membership]);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleMonitoring = async (repo: Repository) => {
    setBusyId(repo.id);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateRepository(repo.id, !repo.monitoring_enabled);
      setRepositories((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      );
      setNotice(
        `${updated.full_name}: monitoring ${updated.monitoring_enabled ? "enabled" : "disabled"}.`,
      );
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not update repository.");
    } finally {
      setBusyId(null);
    }
  };

  if (!membership) {
    return (
      <Alert title="Organization unavailable">
        You are not a member of this organization, or it does not exist.
      </Alert>
    );
  }

  return (
    <section className="page">
      <div className="page-header">
        <div>
          <p className="eyebrow">Organization / {membership.organization_name}</p>
          <h1>Repositories</h1>
          <p className="page-subtitle">
            Enable monitoring to auto-enqueue investigations for failed workflow runs.
          </p>
        </div>
        <div className="button-row">
          {hasRole(membership.role, "admin") ? (
            <Link className="btn btn-secondary" to={`/organizations/${organizationId}/github`}>
              Manage GitHub App
            </Link>
          ) : null}
          <button type="button" className="btn btn-secondary" onClick={() => void load()}>
            Refresh
          </button>
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}
      {notice ? <Alert tone="success">{notice}</Alert> : null}

      {loading ? (
        <LoadingState label="Loading repositories..." />
      ) : repositories.length === 0 ? (
        <EmptyState
          title="No repositories connected"
          action={
            hasRole(membership.role, "admin") ? (
              <Link className="btn btn-primary" to={`/organizations/${organizationId}/github`}>
                Connect GitHub App
              </Link>
            ) : undefined
          }
        >
          Install the GitHub App on an account or organization, then sync its repositories.
        </EmptyState>
      ) : (
        <div className="card table-card">
          <table className="data-table">
            <thead>
              <tr>
                <th>Repository</th>
                <th>Details</th>
                <th>Monitoring</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {repositories.map((repo) => (
                <tr key={repo.id}>
                  <td>
                    <Link
                      className="strong-link"
                      to={`/organizations/${organizationId}/repositories/${repo.id}`}
                    >
                      {repo.full_name}
                    </Link>
                    <div className="muted small">Synced {formatDate(repo.updated_at)}</div>
                  </td>
                  <td>
                    <div className="badge-row">
                      {repo.private ? <Badge>Private</Badge> : <Badge>Public</Badge>}
                      {repo.archived ? <Badge tone="warning">Archived</Badge> : null}
                      {repo.language ? <Badge tone="info">{repo.language}</Badge> : null}
                    </div>
                    {repo.default_branch ? (
                      <div className="muted small">Default branch: {repo.default_branch}</div>
                    ) : null}
                  </td>
                  <td>
                    <button
                      type="button"
                      className={`toggle ${repo.monitoring_enabled ? "toggle-on" : ""}`}
                      role="switch"
                      aria-checked={repo.monitoring_enabled}
                      aria-label={`Monitoring for ${repo.full_name}`}
                      disabled={!canDevelop || busyId === repo.id}
                      title={
                        canDevelop ? "Toggle investigation auto-enqueue" : "Developer role required"
                      }
                      onClick={() => void toggleMonitoring(repo)}
                    >
                      <span className="toggle-knob" aria-hidden="true" />
                      <span>{repo.monitoring_enabled ? "On" : "Off"}</span>
                    </button>
                  </td>
                  <td className="cell-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() =>
                        navigate(
                          `/organizations/${organizationId}/repositories/${repo.id}`,
                        )
                      }
                    >
                      View runs
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
