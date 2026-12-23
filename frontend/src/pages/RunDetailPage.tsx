import { useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, isApiError } from "../api/client";
import type {
  InvestigationJob,
  InvestigationReport,
  WorkflowLogMetadata,
  WorkflowRunDetail,
} from "../api/types";
import { useAuth } from "../auth/useAuth";
import { Alert } from "../components/Alert";
import { Badge } from "../components/Badge";
import { GitHubLink } from "../components/ExternalLink";
import { InvestigationReportView } from "../components/InvestigationReportView";
import { JobLogPanel } from "../components/JobLogPanel";
import { EmptyState, LoadingState } from "../components/States";
import {
  STATUS_LABELS,
  conclusionTone,
  formatDate,
  formatDuration,
  formatRelative,
  hasRole,
  statusTone,
} from "../lib/format";

const ACTIVE_STATUSES = new Set(["pending", "queued", "running"]);

export function RunDetailPage() {
  const { organizationId = "", repositoryId = "", runId = "" } = useParams();
  const { me } = useAuth();
  const membership = me?.memberships.find((item) => item.organization_id === organizationId);
  const canDevelop = membership ? hasRole(membership.role, "developer") : false;

  const [run, setRun] = useState<WorkflowRunDetail | null>(null);
  const [report, setReport] = useState<InvestigationReport | null>(null);
  const [jobStatus, setJobStatus] = useState<InvestigationJob | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<"logs" | "investigate" | "refresh" | null>(null);

  const refreshReport = useCallback(async () => {
    const latest = await api.getInvestigation(repositoryId, runId);
    setReport(latest);
  }, [repositoryId, runId]);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [detail, latestReport, latestStatus] = await Promise.all([
        api.getRun(repositoryId, runId),
        api.getInvestigation(repositoryId, runId),
        api.getInvestigationStatus(repositoryId, runId),
      ]);
      setRun(detail);
      setReport(latestReport);
      setJobStatus(latestStatus);
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not load the workflow run.");
    } finally {
      setLoading(false);
    }
  }, [repositoryId, runId]);

  useEffect(() => {
    void load();
  }, [load]);

  const updateJobLog = useCallback((jobId: string, metadata: WorkflowLogMetadata) => {
    setRun((current) =>
      current
        ? {
            ...current,
            jobs: current.jobs.map((job) =>
              job.id === jobId ? { ...job, log: metadata } : job,
            ),
          }
        : current,
    );
  }, []);

  const activeStatus = jobStatus?.status;
  useEffect(() => {
    if (!activeStatus || !ACTIVE_STATUSES.has(activeStatus)) return;
    let cancelled = false;
    const timer = window.setInterval(() => {
      void (async () => {
        try {
          const next = await api.getInvestigationStatus(repositoryId, runId);
          if (cancelled) return;
          setJobStatus(next);
          if (!next) return;
          if (next.status === "completed") {
            await refreshReport();
            if (!cancelled) setNotice("Investigation completed. The report below is up to date.");
          } else if (next.status === "failed" || next.status === "cancelled") {
            if (!cancelled) {
              setError(
                next.error_message ??
                  "The investigation did not complete. Retry it or inspect the job logs.",
              );
            }
          }
        } catch (err) {
          if (!cancelled && !(isApiError(err) && err.status === 404)) {
            setError(
              isApiError(err)
                ? err.message
                : "Could not refresh investigation status.",
            );
          }
        }
      })();
    }, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeStatus, repositoryId, runId, refreshReport]);

  const fetchLogs = async () => {
    setBusy("logs");
    setError(null);
    setNotice(null);
    try {
      const result = await api.fetchRunLogs(repositoryId, runId);
      setNotice(
        `Stored ${result.stored} logs, skipped ${result.skipped}, failed ${result.failed}.`,
      );
      setRun(await api.getRun(repositoryId, runId));
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not fetch failed-job logs.");
    } finally {
      setBusy(null);
    }
  };

  const runInvestigation = async () => {
    setBusy("investigate");
    setError(null);
    setNotice(null);
    const force = report !== null;
    try {
      const queued = await api.queueInvestigation(repositoryId, runId, force);
      setJobStatus(queued);
      if (queued.status === "completed") {
        await refreshReport();
        setNotice("An investigation report already exists for this run.");
      } else if (queued.status === "failed" || queued.status === "cancelled") {
        // A failed/cancelled job is re-queued by the API; reaching here means
        // no new task was created (e.g. no dispatcher), so run inline.
        const fresh = await api.runInvestigation(repositoryId, runId, true);
        setReport(fresh);
        setNotice("Investigation completed synchronously.");
      } else {
        setNotice("Investigation queued. This page refreshes while the job runs.");
      }
    } catch (err) {
      if (isApiError(err) && err.code === "orchestration_not_configured") {
        try {
          const fresh = await api.runInvestigation(repositoryId, runId, force);
          setReport(fresh);
          const latestStatus = await api.getInvestigationStatus(repositoryId, runId);
          setJobStatus(latestStatus);
          setNotice("Investigation completed synchronously (no task queue configured).");
        } catch (inner) {
          setError(
            isApiError(inner)
              ? inner.message
              : "Could not run the investigation synchronously.",
          );
        }
      } else {
        setError(
          isApiError(err) ? err.message : "Could not start the investigation.",
        );
        if (isApiError(err) && err.status === 409) {
          const latestStatus = await api.getInvestigationStatus(repositoryId, runId).catch(
            () => null,
          );
          setJobStatus(latestStatus);
        }
      }
    } finally {
      setBusy(null);
    }
  };

  const refresh = async () => {
    setBusy("refresh");
    setError(null);
    try {
      await load();
    } finally {
      setBusy(null);
    }
  };

  if (!membership) {
    return (
      <Alert title="Organization unavailable">
        You are not a member of this organization, or it does not exist.
      </Alert>
    );
  }

  if (loading && !run) {
    return <LoadingState label="Loading workflow run..." />;
  }

  if (error && !run) {
    return (
      <section className="page">
        <Alert title="Run unavailable">{error}</Alert>
        <Link
          className="btn btn-secondary"
          to={`/organizations/${organizationId}/repositories/${repositoryId}`}
        >
          Back to repository
        </Link>
      </section>
    );
  }

  if (!run) return null;

  const investigating = busy === "investigate";
  const jobActive = jobStatus !== null && ACTIVE_STATUSES.has(jobStatus.status);

  return (
    <section className="page">
      <div className="breadcrumbs">
        <Link to={`/organizations/${organizationId}/repositories`}>Repositories</Link>
        <span aria-hidden="true">/</span>
        <Link to={`/organizations/${organizationId}/repositories/${repositoryId}`}>
          Repository
        </Link>
        <span aria-hidden="true">/</span>
        <span>Run #{run.github_run_id}</span>
      </div>

      <div className="page-header">
        <div>
          <p className="eyebrow">Workflow run</p>
          <h1>{run.workflow_name || `Run ${run.github_run_id}`}</h1>
          <div className="badge-row">
            <Badge tone={conclusionTone(run.conclusion) as never}>
              {run.conclusion ?? run.status ?? "unknown"}
            </Badge>
            <Badge>attempt {run.run_attempt}</Badge>
            {run.head_branch ? <Badge tone="info">{run.head_branch}</Badge> : null}
            {run.event ? <Badge>{run.event}</Badge> : null}
            {run.head_sha ? <Badge>{run.head_sha.slice(0, 7)}</Badge> : null}
          </div>
          <p className="page-subtitle">
            {run.actor_login ? `Triggered by ${run.actor_login} · ` : ""}
            Started {formatDate(run.run_started_at ?? run.started_at ?? run.created_at)} ·
            Duration {formatDuration(run.duration_seconds)}
            {run.html_url ? (
              <>
                {" · "}
                <GitHubLink href={run.html_url}>Open on GitHub</GitHubLink>
              </>
            ) : null}
          </p>
        </div>
        <div className="button-row">
          <button
            type="button"
            className="btn btn-secondary"
            disabled={busy !== null}
            onClick={() => void refresh()}
          >
            {busy === "refresh" ? "Refreshing..." : "Refresh"}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            disabled={!canDevelop || busy !== null}
            title={canDevelop ? undefined : "Developer role required"}
            onClick={() => void fetchLogs()}
          >
            {busy === "logs" ? "Fetching logs..." : "Fetch failed-job logs"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={!canDevelop || busy !== null || jobActive}
            title={
              !canDevelop
                ? "Developer role required"
                : jobActive
                  ? "An investigation is already in progress"
                  : undefined
            }
            onClick={() => void runInvestigation()}
          >
            {investigating
              ? "Starting..."
              : jobActive
                ? "Investigation in progress"
                : report
                  ? "Re-run investigation"
                  : jobStatus?.status === "failed"
                    ? "Retry investigation"
                    : "Investigate"}
          </button>
        </div>
      </div>

      {!canDevelop ? (
        <Alert tone="info">
          You have read-only access. A developer or admin can fetch logs and run
          investigations.
        </Alert>
      ) : null}
      {error ? <Alert>{error}</Alert> : null}
      {notice ? <Alert tone="success">{notice}</Alert> : null}

      {jobStatus ? (
        <section className="card job-status-card" aria-label="Investigation job status">
          <div className="job-status-head">
            <div>
              <h3>Investigation job</h3>
              <div className="badge-row">
                <Badge tone={statusTone(jobStatus.status) as never}>
                  {STATUS_LABELS[jobStatus.status]}
                </Badge>
                <Badge>
                  attempt {jobStatus.attempt} / {jobStatus.max_attempts}
                </Badge>
                {jobStatus.failure_count > 0 ? (
                  <Badge tone="warning">failures {jobStatus.failure_count}</Badge>
                ) : null}
              </div>
            </div>
            {jobActive ? (
              <div className="inline-progress" role="status" aria-live="polite">
                <span className="spinner small" aria-hidden="true" />
                <span>Auto-refreshing every 3 seconds</span>
              </div>
            ) : null}
          </div>
          <dl className="meta-grid">
            <div>
              <dt>Queued</dt>
              <dd>{formatRelative(jobStatus.queued_at)}</dd>
            </div>
            <div>
              <dt>Started</dt>
              <dd>{formatRelative(jobStatus.started_at)}</dd>
            </div>
            <div>
              <dt>Completed</dt>
              <dd>{formatRelative(jobStatus.completed_at)}</dd>
            </div>
            <div>
              <dt>Job ID</dt>
              <dd className="mono">{jobStatus.id.slice(0, 8)}</dd>
            </div>
          </dl>
          {jobStatus.error_code ? (
            <Alert tone={jobStatus.status === "failed" ? "error" : "warning"}>
              <span className="mono small">{jobStatus.error_code}</span>
              {jobStatus.error_message ? ` — ${jobStatus.error_message}` : ""}
            </Alert>
          ) : null}
        </section>
      ) : null}

      <section className="section-block">
        <div className="section-head">
          <h2>Investigation report</h2>
          {report ? (
            <span className="muted small">
              Deterministic evidence gathered from stored logs, run metadata and history.
            </span>
          ) : null}
        </div>
        {report ? (
          <InvestigationReportView report={report} />
        ) : (
          <EmptyState title="No investigation report yet">
            {canDevelop
              ? "Fetch the failed-job logs, then run an investigation to produce a deterministic, evidence-backed report."
              : "Ask a developer or admin to fetch logs and run an investigation for this run."}
          </EmptyState>
        )}
      </section>

      <section className="section-block">
        <div className="section-head">
          <h2>Jobs and logs</h2>
          <span className="muted small">{run.jobs.length} jobs</span>
        </div>
        {run.jobs.length === 0 ? (
          <EmptyState title="No jobs recorded">
            Sync workflow runs for this repository to ingest run jobs.
          </EmptyState>
        ) : (
          <div className="stack">
            {run.jobs.map((job) => (
              <JobLogPanel
                key={job.id}
                repositoryId={repositoryId}
                job={job}
                canDevelop={canDevelop}
                onMetadataChange={(metadata) => updateJobLog(job.id, metadata)}
              />
            ))}
          </div>
        )}
      </section>
    </section>
  );
}
