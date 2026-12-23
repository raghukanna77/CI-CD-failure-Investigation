import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, isApiError } from "../api/client";
import type { GithubInstallation } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Alert } from "../components/Alert";
import { Badge } from "../components/Badge";
import { EmptyState, LoadingState } from "../components/States";
import { formatDate, hasRole } from "../lib/format";
import { safeGitHubInstallUrl } from "../lib/security";

export function GitHubIntegrationPage() {
  const { organizationId = "" } = useParams();
  const { me } = useAuth();
  const membership = me?.memberships.find((item) => item.organization_id === organizationId);
  const isAdmin = membership ? hasRole(membership.role, "admin") : false;
  const isOwner = membership ? hasRole(membership.role, "owner") : false;
  const [installations, setInstallations] = useState<GithubInstallation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [confirmUnlink, setConfirmUnlink] = useState<number | null>(null);

  const load = useCallback(async () => {
    if (!membership) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setInstallations(await api.listInstallations(organizationId));
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not load GitHub installations.");
    } finally {
      setLoading(false);
    }
  }, [organizationId, membership]);

  useEffect(() => {
    void load();
  }, [load]);

  const startInstall = async () => {
    setBusyKey("start");
    setError(null);
    setNotice(null);
    try {
      const response = await api.startInstallation(organizationId);
      const safeUrl = safeGitHubInstallUrl(response.install_url);
      if (!safeUrl) {
        setError("The server returned an unexpected installation URL.");
        return;
      }
      window.location.assign(safeUrl);
    } catch (err) {
      setError(
        isApiError(err)
          ? err.message
          : "Could not start the GitHub App installation flow.",
      );
    } finally {
      setBusyKey(null);
    }
  };

  const sync = async (installationId: number) => {
    setBusyKey(`sync-${installationId}`);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.syncInstallation(organizationId, installationId);
      setInstallations((current) =>
        current.map((item) => (item.installation_id === installationId ? updated : item)),
      );
      setNotice(
        `Synced ${updated.repositories.length} repositories for ${updated.account_login}.`,
      );
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not sync the installation.");
    } finally {
      setBusyKey(null);
    }
  };

  const unlink = async (installationId: number) => {
    setBusyKey(`unlink-${installationId}`);
    setError(null);
    setNotice(null);
    try {
      await api.unlinkInstallation(organizationId, installationId);
      setInstallations((current) =>
        current.filter((item) => item.installation_id !== installationId),
      );
      setConfirmUnlink(null);
      setNotice("Installation unlinked. Its local repositories and runs were removed.");
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not unlink the installation.");
    } finally {
      setBusyKey(null);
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
          <h1>GitHub integration</h1>
          <p className="page-subtitle">
            Link the GitHub App so repositories, workflow runs and job logs can be ingested.
            Linking and syncing require the admin role; unlinking requires the owner role.
          </p>
        </div>
        <div className="button-row">
          <button type="button" className="btn btn-secondary" onClick={() => void load()}>
            Refresh
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!isAdmin || busyKey === "start"}
            title={isAdmin ? undefined : "Admin role required"}
            onClick={() => void startInstall()}
          >
            {busyKey === "start" ? "Redirecting..." : "Install GitHub App"}
          </button>
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}
      {notice ? <Alert tone="success">{notice}</Alert> : null}
      {!isAdmin ? (
        <Alert tone="info">
          You have read-only access to GitHub integration settings. An admin can install or
          sync the GitHub App.
        </Alert>
      ) : null}

      {loading ? (
        <LoadingState label="Loading installations..." />
      ) : installations.length === 0 ? (
        <EmptyState title="No GitHub App installations linked">
          {isAdmin
            ? "Use Install GitHub App to choose the account or organization and repositories to connect."
            : "Ask an organization admin to install the GitHub App."}
        </EmptyState>
      ) : (
        <div className="stack">
          {installations.map((installation) => (
            <article className="card installation-card" key={installation.id}>
              <div className="installation-head">
                <div>
                  <h2>
                    {installation.account_login}{" "}
                    <span className="muted small">({installation.account_type})</span>
                  </h2>
                  <div className="badge-row">
                    <Badge tone="info">Installation #{installation.installation_id}</Badge>
                    {installation.suspended_at ? (
                      <Badge tone="warning">Suspended</Badge>
                    ) : (
                      <Badge tone="success">Active</Badge>
                    )}
                    <Badge>
                      {installation.repositories.length}{" "}
                      {installation.repositories.length === 1 ? "repository" : "repositories"}
                    </Badge>
                    <span className="muted small">Linked {formatDate(installation.created_at)}</span>
                  </div>
                </div>
                <div className="button-row">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={!isAdmin || busyKey === `sync-${installation.installation_id}`}
                    title={isAdmin ? undefined : "Admin role required"}
                    onClick={() => void sync(installation.installation_id)}
                  >
                    {busyKey === `sync-${installation.installation_id}`
                      ? "Syncing..."
                      : "Sync repositories"}
                  </button>
                  {confirmUnlink === installation.installation_id ? (
                    <>
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={busyKey === `unlink-${installation.installation_id}`}
                        onClick={() => void unlink(installation.installation_id)}
                      >
                        {busyKey === `unlink-${installation.installation_id}`
                          ? "Unlinking..."
                          : "Confirm unlink"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => setConfirmUnlink(null)}
                      >
                        Cancel
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-danger-outline btn-sm"
                      disabled={!isOwner}
                      title={isOwner ? undefined : "Owner role required"}
                      onClick={() => setConfirmUnlink(installation.installation_id)}
                    >
                      Unlink
                    </button>
                  )}
                </div>
              </div>

              {installation.repositories.length === 0 ? (
                <p className="muted">No repositories are selected for this installation.</p>
              ) : (
                <ul className="repo-chip-list">
                  {installation.repositories.map((repo) => (
                    <li key={repo.id}>
                      <Link
                        className="repo-chip"
                        to={`/organizations/${organizationId}/repositories/${repo.id}`}
                      >
                        {repo.full_name}
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
