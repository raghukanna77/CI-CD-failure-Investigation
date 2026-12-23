import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, isApiError } from "../api/client";
import type { Repository, WorkflowRun } from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Alert } from "../components/Alert";
import { Badge } from "../components/Badge";
import { EmptyState, LoadingState } from "../components/States";
import {
  conclusionTone,
  formatDate,
  formatDuration,
  hasRole,
} from "../lib/format";

const CONCLUSION_FILTERS = ["all", "failure", "success", "cancelled", "timed_out"] as const;

export function RepositoryPage() {
  const { organizationId = "", repositoryId = "" } = useParams();
  const { me } = useAuth();
  const membership = me?.memberships.find((item) => item.organization_id === organizationId);
  const canDevelop = membership ? hasRole(membership.role, "developer") : false;
  const [repository, setRepository] = useState<Repository | null>(null);
  const [runs, setRuns] = useState<WorkflowRun[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [conclusionFilter, setConclusionFilter] = useState<string>("all");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [repo, runList] = await Promise.all([
        api.getRepository(repositoryId),
        api.listRuns(repositoryId, { limit: 50 }),
      ]);
      setRepository(repo);
      setRuns(runList);
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not load repository runs.");
    } finally {
      setLoading(false);
    }
  }, [repositoryId]);

  useEffect(() => {
    void load();
  }, [load]);

  const sync = async () => {
    setSyncing(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.syncRuns(repositoryId);
      setNotice(`Synced ${result.runs_synced} runs and ${result.jobs_synced} jobs from GitHub.`);
      await load();
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not sync runs from GitHub.");
    } finally {
      setSyncing(false);
    }
  };

  const toggleMonitoring = async () => {
    if (!repository) return;
    setToggling(true);
    setError(null);
    try {
      const updated = await api.updateRepository(
        repository.id,
        !repository.monitoring_enabled,
      );
      setRepository(updated);
      setNotice(`Monitoring ${updated.monitoring_enabled ? "enabled" : "disabled"}.`);
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not update monitoring.");
    } finally {
      setToggling(false);
    }
  };

  const filteredRuns = useMemo(() => {
    if (conclusionFilter === "all") return runs;
    return runs.filter((run) => run.conclusion === conclusionFilter);
  }, [runs, conclusionFilter]);

  if (!membership) {
    return (
      <Alert title="Organization unavailable">
        You are not a member of this organization, or it does not exist.
      </Alert>
    );
  }

  return (
    <section className="page">
      <div className="breadcrumbs">
        <Link to={`/organizations/${organizationId}/repositories`}>Repositories</Link>
        <span aria-hidden="true">/</span>
        <span>{repository?.full_name ?? "Repository"}</span>
      </div>

      <div className="page-header">
        <div>
          <h1>{repository?.full_name ?? "Workflow runs"}</h1>
          {repository ? (
            <div className="badge-row">
              {repository.private ? <Badge>Private</Badge> : <Badge>Public</Badge>}
              {repository.language ? <Badge tone="info">{repository.language}</Badge> : null}
              {repository.archived ? <Badge tone="warning">Archived</Badge> : null}
              <Badge tone={repository.monitoring_enabled ? "success" : "neutral"}>
                Monitoring {repository.monitoring_enabled ? "on" : "off"}
              </Badge>
            </div>
          ) : null}
        </div>
        <div className="button-row">
          {repository ? (
            <button
              type="button"
              className="btn btn-secondary"
              disabled={!canDevelop || toggling}
              title={canDevelop ? undefined : "Developer role required"}
              onClick={() => void toggleMonitoring()}
            >
              {repository.monitoring_enabled ? "Disable monitoring" : "Enable monitoring"}
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-primary"
            disabled={!canDevelop || syncing}
            title={canDevelop ? undefined : "Developer role required"}
            onClick={() => void sync()}
          >
            {syncing ? "Syncing..." : "Sync from GitHub"}
          </button>
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}
      {notice ? <Alert tone="success">{notice}</Alert> : null}
      {!canDevelop ? (
        <Alert tone="info">
          You have read-only access in this organization. A developer or admin can sync runs
          and change monitoring.
        </Alert>
      ) : null}

      {loading ? (
        <LoadingState label="Loading workflow runs..." />
      ) : (
        <>
          <div className="toolbar">
            <label className="field-inline">
              <span>Conclusion</span>
              <select
                aria-label="Filter runs by conclusion"
                value={conclusionFilter}
                onChange={(event) => setConclusionFilter(event.target.value)}
              >
                {CONCLUSION_FILTERS.map((value) => (
                  <option key={value} value={value}>
                    {value === "all" ? "All conclusions" : value}
                  </option>
                ))}
              </select>
            </label>
            <span className="muted small">
              {filteredRuns.length} of {runs.length} runs
            </span>
          </div>

          {filteredRuns.length === 0 ? (
            <EmptyState title="No workflow runs found">
              {runs.length === 0
                ? "Use Sync from GitHub or wait for a workflow_run webhook event."
                : "No runs match this conclusion filter."}
            </EmptyState>
          ) : (
            <div className="card table-card">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Workflow / branch</th>
                    <th>Conclusion</th>
                    <th>Actor / duration</th>
                    <th>Started</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredRuns.map((run) => (
                    <tr key={run.id}>
                      <td>
                        <Link
                          className="strong-link"
                          to={`/organizations/${organizationId}/repositories/${repositoryId}/runs/${run.id}`}
                        >
                          {run.workflow_name || `Run ${run.github_run_id}`}
                        </Link>
                        <div className="muted small">
                          #{run.github_run_id} · attempt {run.run_attempt}
                        </div>
                      </td>
                      <td>
                        <div className="mono">{run.head_branch ?? "—"}</div>
                        <div className="muted small">
                          {run.event ?? "event"} ·{" "}
                          <span className="mono">{run.head_sha?.slice(0, 7) ?? "—"}</span>
                        </div>
                      </td>
                      <td>
                        <div className="badge-row">
                          <Badge tone={conclusionTone(run.conclusion) as never}>
                            {run.conclusion ?? run.status ?? "unknown"}
                          </Badge>
                        </div>
                      </td>
                      <td>
                        <div>{run.actor_login ?? "—"}</div>
                        <div className="muted small">{formatDuration(run.duration_seconds)}</div>
                      </td>
                      <td>{formatDate(run.run_started_at ?? run.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  );
}
