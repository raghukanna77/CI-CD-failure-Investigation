import { useState } from "react";

import { api, isApiError } from "../api/client";
import type {
  ParsedLog,
  WorkflowJob,
  WorkflowLogContent,
  WorkflowLogMetadata,
} from "../api/types";
import {
  conclusionTone,
  formatBytes,
  formatDate,
  formatDuration,
  formatRelative,
} from "../lib/format";
import { Alert } from "./Alert";
import { Badge } from "./Badge";

function stepDuration(start: string | null, end: string | null): string {
  if (!start || !end) return "—";
  const seconds = Math.round((new Date(end).getTime() - new Date(start).getTime()) / 1000);
  if (Number.isNaN(seconds) || seconds < 0) return "—";
  return formatDuration(seconds);
}

export function JobLogPanel({
  repositoryId,
  job,
  canDevelop,
  onMetadataChange,
}: {
  repositoryId: string;
  job: WorkflowJob;
  canDevelop: boolean;
  onMetadataChange?: (metadata: WorkflowLogMetadata) => void;
}) {
  const metadata = job.log;
  const [content, setContent] = useState<WorkflowLogContent | null>(null);
  const [analysis, setAnalysis] = useState<ParsedLog | null>(null);
  const [busy, setBusy] = useState<"fetch" | "read" | "analyze" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchLog = async () => {
    setBusy("fetch");
    setError(null);
    try {
      const updated = await api.fetchJobLog(repositoryId, job.id, Boolean(metadata));
      setContent(null);
      setAnalysis(null);
      onMetadataChange?.(updated);
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not fetch the job log.");
    } finally {
      setBusy(null);
    }
  };

  const readLog = async () => {
    setBusy("read");
    setError(null);
    try {
      setContent(await api.readJobLog(repositoryId, job.id));
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not read the stored log.");
    } finally {
      setBusy(null);
    }
  };

  const analyze = async () => {
    setBusy("analyze");
    setError(null);
    try {
      setAnalysis(await api.analyzeJobLog(repositoryId, job.id));
    } catch (err) {
      setError(isApiError(err) ? err.message : "Could not analyze the stored log.");
    } finally {
      setBusy(null);
    }
  };

  return (
    <article className="card job-card">
      <div className="job-head">
        <div>
          <h3>{job.name}</h3>
          <div className="badge-row">
            {job.conclusion ? (
              <Badge tone={conclusionTone(job.conclusion) as never}>{job.conclusion}</Badge>
            ) : (
              <Badge>{job.status ?? "unknown"}</Badge>
            )}
            {job.started_at ? (
              <span className="muted small">Started {formatDate(job.started_at)}</span>
            ) : null}
            {job.runner_name ? (
              <span className="muted small">Runner: {job.runner_name}</span>
            ) : null}
          </div>
        </div>
        <div className="button-row">
          {canDevelop ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={busy !== null}
              onClick={() => void fetchLog()}
            >
              {busy === "fetch" ? "Fetching..." : metadata ? "Re-fetch log" : "Fetch log"}
            </button>
          ) : null}
          {metadata ? (
            <>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy !== null}
                onClick={() => void readLog()}
              >
                {busy === "read" ? "Loading..." : content ? "Reload log" : "View log"}
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={busy !== null}
                onClick={() => void analyze()}
              >
                {busy === "analyze" ? "Analyzing..." : "Analyze signals"}
              </button>
            </>
          ) : null}
        </div>
      </div>

      {error ? <Alert>{error}</Alert> : null}

      {metadata ? (
        <div className="log-meta">
          <span>
            Stored log: {formatBytes(metadata.size_bytes)} · {metadata.content_type}
          </span>
          {metadata.fetched_at ? (
            <span className="muted">
              fetched {formatRelative(metadata.fetched_at)}
              {metadata.expires_at ? ` · expires ${formatDate(metadata.expires_at)}` : ""}
            </span>
          ) : null}
          {metadata.is_truncated ? <Badge tone="warning">Server-truncated</Badge> : null}
          {metadata.redaction_version ? (
            <Badge>Redaction {metadata.redaction_version}</Badge>
          ) : null}
        </div>
      ) : (
        <p className="muted small">
          {canDevelop
            ? "No stored log for this job yet. Fetch it from GitHub to enable analysis."
            : "No stored log is available for this job."}
        </p>
      )}

      {job.steps.length > 0 ? (
        <details className="details-block" open={job.conclusion === "failure"}>
          <summary>{job.steps.length} steps</summary>
          <div className="table-card">
            <table className="data-table compact">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Step</th>
                  <th>Conclusion</th>
                  <th>Duration</th>
                </tr>
              </thead>
              <tbody>
                {job.steps.map((step) => (
                  <tr key={step.id}>
                    <td className="mono">{step.number}</td>
                    <td>{step.name}</td>
                    <td>
                      <Badge tone={conclusionTone(step.conclusion) as never}>
                        {step.conclusion ?? step.status ?? "unknown"}
                      </Badge>
                    </td>
                    <td>{stepDuration(step.started_at, step.completed_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}

      {analysis ? (
        <section className="analysis-panel" aria-label={`Parsed signals for ${job.name}`}>
          <div className="section-head">
            <h4>Deterministic log signals</h4>
            <div className="badge-row">
              <Badge>{analysis.line_count} lines</Badge>
              <Badge tone={analysis.error_count > 0 ? "danger" : "neutral"}>
                {analysis.error_count} errors
              </Badge>
              <Badge tone={analysis.warning_count > 0 ? "warning" : "neutral"}>
                {analysis.warning_count} warnings
              </Badge>
              {analysis.exit_codes.map((code) => (
                <Badge key={code} tone="warning">
                  exit {code}
                </Badge>
              ))}
              {analysis.truncated ? <Badge tone="warning">Truncated</Badge> : null}
            </div>
          </div>
          {analysis.sections.length > 0 ? (
            <p className="muted small">
              Sections detected: {analysis.sections.slice(0, 12).join(", ")}
              {analysis.sections.length > 12
                ? `, +${analysis.sections.length - 12} more`
                : ""}
            </p>
          ) : null}
          {analysis.signals.length === 0 ? (
            <p className="muted">No failure signals matched the deterministic rules.</p>
          ) : (
            <ul className="signal-list">
              {analysis.signals.map((signal, index) => (
                <li key={`${signal.line_number}-${index}`} className="signal-item">
                  <div className="badge-row">
                    <Badge tone="danger">{signal.kind}</Badge>
                    <span className="mono small">line {signal.line_number}</span>
                    {signal.section ? (
                      <span className="muted small">section: {signal.section}</span>
                    ) : null}
                    {signal.exit_code !== null ? (
                      <Badge tone="warning">exit {signal.exit_code}</Badge>
                    ) : null}
                  </div>
                  <pre className="signal-excerpt">{signal.excerpt}</pre>
                </li>
              ))}
            </ul>
          )}
          {analysis.signals_truncated ? (
            <Alert tone="warning">Signal list was truncated to a safe maximum.</Alert>
          ) : null}
        </section>
      ) : null}

      {content ? (
        <section className="log-content-panel" aria-label={`Stored log for ${job.name}`}>
          <div className="section-head">
            <h4>Stored redacted log</h4>
            {content.content_truncated ? (
              <Badge tone="warning">Content preview truncated</Badge>
            ) : null}
          </div>
          {content.sha256 ? (
            <p className="muted small mono">sha256 {content.sha256.slice(0, 16)}…</p>
          ) : null}
          <pre className="log-content">{content.content}</pre>
        </section>
      ) : null}
    </article>
  );
}
