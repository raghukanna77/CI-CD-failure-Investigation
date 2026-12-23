import type {
  ComparisonType,
  EvidenceSource,
  EvidenceType,
  FailureCategory,
  InvestigationStatus,
  OrganizationRole,
} from "../api/types";

const ROLE_RANK: Record<OrganizationRole, number> = {
  viewer: 0,
  developer: 1,
  admin: 2,
  owner: 3,
};

export function hasRole(role: OrganizationRole, minimum: OrganizationRole): boolean {
  return ROLE_RANK[role] >= ROLE_RANK[minimum];
}

export const CATEGORY_LABELS: Record<FailureCategory, string> = {
  dependency_installation: "Dependency installation",
  compilation: "Compilation",
  unit_test: "Unit tests",
  integration_test: "Integration tests",
  linting: "Linting",
  build_configuration: "Build configuration",
  environment_configuration: "Environment configuration",
  network: "Network",
  authentication: "Authentication",
  resource_exhaustion: "Resource exhaustion",
  timeout: "Timeout",
  unknown: "Unknown",
};

export function categoryLabel(value: FailureCategory): string {
  return CATEGORY_LABELS[value] ?? value.replaceAll("_", " ");
}

export const EVIDENCE_SOURCE_LABELS: Record<EvidenceSource, string> = {
  log: "Log",
  metadata: "Metadata",
  comparison: "Comparison",
  workflow_definition: "Workflow definition",
};

export const EVIDENCE_TYPE_LABELS: Record<EvidenceType, string> = {
  error_message: "Error message",
  stack_trace: "Stack trace",
  failed_step: "Failed step",
  changed_file: "Changed file",
  dependency_change: "Dependency change",
  configuration_change: "Configuration change",
  duration_anomaly: "Duration anomaly",
  other: "Other",
};

export const COMPARISON_LABELS: Record<ComparisonType, string> = {
  previous_success: "Previous success",
  previous_failure: "Previous failure",
  same_branch_success: "Same-branch success",
};

export const STATUS_LABELS: Record<InvestigationStatus, string> = {
  pending: "Pending",
  queued: "Queued",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatRelative(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  return `${days}d ago`;
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  if (minutes < 60) return rest ? `${minutes}m ${rest}s` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const remMinutes = minutes % 60;
  return remMinutes ? `${hours}h ${remMinutes}m` : `${hours}h`;
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function shortId(value: string | null | undefined): string {
  if (!value) return "—";
  return value.slice(0, 8);
}

export function conclusionTone(conclusion: string | null | undefined): string {
  if (!conclusion) return "neutral";
  if (conclusion === "success") return "success";
  if (["failure", "timed_out", "startup_failure", "cancelled"].includes(conclusion)) {
    return "danger";
  }
  if (["skipped", "neutral", "stale"].includes(conclusion)) return "warning";
  return "neutral";
}

export function statusTone(status: InvestigationStatus): string {
  if (status === "completed") return "success";
  if (status === "failed" || status === "cancelled") return "danger";
  if (status === "running") return "info";
  return "warning";
}
