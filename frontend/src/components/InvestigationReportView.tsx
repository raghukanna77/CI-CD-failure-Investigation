import type { InvestigationReport } from "../api/types";
import {
  COMPARISON_LABELS,
  EVIDENCE_SOURCE_LABELS,
  EVIDENCE_TYPE_LABELS,
  categoryLabel,
  formatDate,
  formatPercent,
  shortId,
} from "../lib/format";
import { Badge } from "./Badge";

function confidenceTone(confidence: number | null): "success" | "warning" | "neutral" {
  if (confidence === null) return "neutral";
  if (confidence >= 0.75) return "success";
  if (confidence >= 0.45) return "warning";
  return "neutral";
}

function renderDetails(details: Record<string, unknown> | null): string | null {
  if (!details || Object.keys(details).length === 0) return null;
  try {
    return JSON.stringify(details, null, 2);
  } catch {
    return null;
  }
}

export function InvestigationReportView({ report }: { report: InvestigationReport }) {
  const evidenceById = new Map(report.evidence.map((item) => [item.id, item]));

  return (
    <div className="stack">
      <section className="card report-summary">
        <div className="report-summary-head">
          <div>
            <p className="eyebrow">Deterministic diagnosis</p>
            <h2>{categoryLabel(report.primary_category)}</h2>
          </div>
          <div className="report-confidence">
            <span className="confidence-value">{formatPercent(report.overall_confidence)}</span>
            <span className="muted small">overall confidence</span>
            <Badge tone={confidenceTone(report.overall_confidence)}>
              {report.overall_confidence !== null && report.overall_confidence >= 0.75
                ? "High"
                : report.overall_confidence !== null && report.overall_confidence >= 0.45
                  ? "Moderate"
                  : "Low"}
            </Badge>
          </div>
        </div>
        {report.summary ? <p className="report-summary-text">{report.summary}</p> : null}
        <dl className="meta-grid">
          <div>
            <dt>Engine version</dt>
            <dd className="mono">{report.engine_version}</dd>
          </div>
          <div>
            <dt>Generated</dt>
            <dd>{formatDate(report.generated_at)}</dd>
          </div>
          <div>
            <dt>Report ID</dt>
            <dd className="mono">{shortId(report.id)}</dd>
          </div>
          <div>
            <dt>Evidence / hypotheses</dt>
            <dd>
              {report.evidence.length} / {report.hypotheses.length}
            </dd>
          </div>
        </dl>
      </section>

      <section className="card">
        <div className="section-head">
          <h3>Ranked hypotheses</h3>
          <span className="muted small">
            Hypotheses are derived only from the evidence below and include uncertainty.
          </span>
        </div>
        {report.hypotheses.length === 0 ? (
          <p className="muted">No hypotheses were produced for this run.</p>
        ) : (
          <ol className="hypothesis-list">
            {report.hypotheses.map((hypothesis) => {
              const supporting = hypothesis.evidence.filter(
                (link) => link.relationship === "supports",
              );
              const contradicting = hypothesis.evidence.filter(
                (link) => link.relationship === "contradicts",
              );
              return (
                <li key={hypothesis.id} className="hypothesis">
                  <div className="hypothesis-head">
                    <div className="hypothesis-title">
                      <span className="rank-badge">#{hypothesis.rank}</span>
                      <h4>{categoryLabel(hypothesis.category)}</h4>
                    </div>
                    <Badge tone={confidenceTone(hypothesis.confidence)}>
                      {formatPercent(hypothesis.confidence)} confidence
                    </Badge>
                  </div>
                  <p>{hypothesis.description}</p>
                  {hypothesis.uncertainty_note ? (
                    <p className="uncertainty-note">
                      <strong>Uncertainty:</strong> {hypothesis.uncertainty_note}
                    </p>
                  ) : null}
                  {hypothesis.recommended_next_step ? (
                    <p className="next-step">
                      <strong>Recommended next step:</strong>{" "}
                      {hypothesis.recommended_next_step}
                    </p>
                  ) : null}
                  {hypothesis.evidence.length > 0 ? (
                    <div className="evidence-links">
                      <div className="muted small">Linked evidence</div>
                      <ul>
                        {supporting.map((link) => {
                          const item = evidenceById.get(link.evidence_id);
                          return (
                            <li key={`${link.evidence_id}-supports`} className="evidence-link supports">
                              <Badge tone="success">Supports</Badge>
                              <span>
                                {item
                                  ? item.message
                                  : `Evidence ${shortId(link.evidence_id)} is not in this report.`}
                              </span>
                            </li>
                          );
                        })}
                        {contradicting.map((link) => {
                          const item = evidenceById.get(link.evidence_id);
                          return (
                            <li
                              key={`${link.evidence_id}-contradicts`}
                              className="evidence-link contradicts"
                            >
                              <Badge tone="danger">Contradicts</Badge>
                              <span>
                                {item
                                  ? item.message
                                  : `Evidence ${shortId(link.evidence_id)} is not in this report.`}
                              </span>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  ) : (
                    <p className="muted small">No evidence links were attached.</p>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </section>

      <section className="card">
        <div className="section-head">
          <h3>Evidence</h3>
          <span className="muted small">{report.evidence.length} items, redacted and bounded</span>
        </div>
        {report.evidence.length === 0 ? (
          <p className="muted">No evidence items were recorded.</p>
        ) : (
          <ul className="evidence-list">
            {report.evidence.map((item) => (
              <li key={item.id} className="evidence-item">
                <div className="evidence-head">
                  <div className="badge-row">
                    <Badge tone="info">{EVIDENCE_SOURCE_LABELS[item.source_type]}</Badge>
                    <Badge>{EVIDENCE_TYPE_LABELS[item.evidence_type]}</Badge>
                    <Badge tone={confidenceTone(item.relevance)}>
                      relevance {formatPercent(item.relevance)}
                    </Badge>
                  </div>
                  {item.line_start !== null ? (
                    <span className="muted small mono">
                      lines {item.line_start}
                      {item.line_end !== null && item.line_end !== item.line_start
                        ? `–${item.line_end}`
                        : ""}
                    </span>
                  ) : null}
                </div>
                <pre className="evidence-message">{item.message}</pre>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="card">
        <div className="section-head">
          <h3>Classifications</h3>
          <span className="muted small">Rule-based signals in confidence order</span>
        </div>
        {report.classifications.length === 0 ? (
          <p className="muted">No classifications were recorded.</p>
        ) : (
          <div className="table-card">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Confidence</th>
                  <th>Rule</th>
                  <th>Explanation</th>
                </tr>
              </thead>
              <tbody>
                {report.classifications.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <div className="badge-row">
                        {item.is_primary ? <Badge tone="accent">Primary</Badge> : null}
                        <strong>{categoryLabel(item.category)}</strong>
                      </div>
                    </td>
                    <td>{formatPercent(item.confidence)}</td>
                    <td className="mono small">{item.rule_id}</td>
                    <td>{item.explanation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <div className="section-head">
          <h3>Historical comparison</h3>
          <span className="muted small">How this run differs from earlier runs</span>
        </div>
        {report.comparisons.length === 0 ? (
          <p className="muted">No historical baselines were available for comparison.</p>
        ) : (
          <div className="stack">
            {report.comparisons.map((comparison) => {
              const details = renderDetails(comparison.details);
              return (
                <article key={comparison.id} className="comparison">
                  <div className="badge-row">
                    <Badge tone="accent">
                      {COMPARISON_LABELS[comparison.comparison_type]}
                    </Badge>
                    {comparison.baseline_workflow_run_id ? (
                      <span className="muted small mono">
                        baseline run {shortId(comparison.baseline_workflow_run_id)}
                      </span>
                    ) : (
                      <span className="muted small">no baseline run</span>
                    )}
                  </div>
                  <p>{comparison.summary}</p>
                  {comparison.limitations ? (
                    <p className="uncertainty-note">
                      <strong>Limitations:</strong> {comparison.limitations}
                    </p>
                  ) : null}
                  {details ? (
                    <details className="details-block">
                      <summary>Comparison details</summary>
                      <pre>{details}</pre>
                    </details>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
