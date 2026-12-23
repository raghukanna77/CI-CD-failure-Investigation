/** Wire types mirroring the backend Pydantic response schemas. */

export type OrganizationRole = "viewer" | "developer" | "admin" | "owner";

export type InvestigationStatus =
  | "pending"
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export type FailureCategory =
  | "dependency_installation"
  | "compilation"
  | "unit_test"
  | "integration_test"
  | "linting"
  | "build_configuration"
  | "environment_configuration"
  | "network"
  | "authentication"
  | "resource_exhaustion"
  | "timeout"
  | "unknown";

export type EvidenceSource = "log" | "metadata" | "comparison" | "workflow_definition";

export type EvidenceType =
  | "error_message"
  | "stack_trace"
  | "failed_step"
  | "changed_file"
  | "dependency_change"
  | "configuration_change"
  | "duration_anomaly"
  | "other";

export type HypothesisRelationship = "supports" | "contradicts";

export type ComparisonType = "previous_success" | "previous_failure" | "same_branch_success";

export interface User {
  id: string;
  login: string;
  name: string | null;
  email: string | null;
  avatar_url: string | null;
}

export interface Membership {
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  role: OrganizationRole;
}

export interface MeResponse {
  user: User;
  memberships: Membership[];
}

export interface OrganizationDetail {
  id: string;
  name: string;
  slug: string;
  github_account_id: number | null;
  created_at: string;
}

export interface Member {
  user_id: string;
  login: string;
  name: string | null;
  role: OrganizationRole;
}

export interface Repository {
  id: string;
  github_repository_id: number;
  owner_login: string;
  name: string;
  full_name: string;
  default_branch: string | null;
  language: string | null;
  private: boolean;
  archived: boolean;
  monitoring_enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface GithubInstallation {
  id: string;
  installation_id: number;
  account_login: string;
  account_type: string;
  suspended_at: string | null;
  created_at: string;
  repositories: Repository[];
}

export interface InstallationStart {
  install_url: string;
}

export interface WorkflowStep {
  id: string;
  number: number;
  name: string;
  status: string | null;
  conclusion: string | null;
  started_at: string | null;
  completed_at: string | null;
}

export interface WorkflowLogMetadata {
  size_bytes: number | null;
  sha256: string | null;
  redaction_version: string | null;
  content_type: string;
  is_truncated: boolean;
  fetched_at: string | null;
  expires_at: string | null;
}

export interface WorkflowLogContent extends WorkflowLogMetadata {
  content: string;
  content_truncated: boolean;
}

export interface LogSignal {
  kind: string;
  line_number: number;
  excerpt: string;
  section: string | null;
  exit_code: number | null;
  timestamp: string | null;
}

export interface ParsedLog {
  line_count: number;
  truncated: boolean;
  signals_truncated: boolean;
  sections: string[];
  signals: LogSignal[];
  error_count: number;
  warning_count: number;
  exit_codes: number[];
  first_signal_line: number | null;
}

export interface WorkflowJob {
  id: string;
  github_job_id: number;
  name: string;
  status: string | null;
  conclusion: string | null;
  started_at: string | null;
  completed_at: string | null;
  runner_name: string | null;
  runner_group_name: string | null;
  labels: string[] | null;
  steps: WorkflowStep[];
  log: WorkflowLogMetadata | null;
}

export interface WorkflowRun {
  id: string;
  github_run_id: number;
  workflow_id: number | null;
  workflow_name: string | null;
  head_branch: string | null;
  head_sha: string | null;
  event: string | null;
  status: string | null;
  conclusion: string | null;
  run_attempt: number;
  run_started_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_seconds: number | null;
  html_url: string | null;
  actor_login: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRunDetail extends WorkflowRun {
  jobs: WorkflowJob[];
}

export interface RunSync {
  runs_synced: number;
  jobs_synced: number;
}

export interface LogFetch {
  stored: number;
  skipped: number;
  failed: number;
}

export interface FailureClassification {
  id: string;
  category: FailureCategory;
  confidence: number;
  rule_id: string;
  explanation: string;
  is_primary: boolean;
}

export interface HistoricalComparison {
  id: string;
  baseline_workflow_run_id: string | null;
  comparison_type: ComparisonType;
  summary: string;
  details: Record<string, unknown> | null;
  limitations: string | null;
  created_at: string;
}

export interface EvidenceItem {
  id: string;
  source_type: EvidenceSource;
  evidence_type: EvidenceType;
  workflow_job_id: string | null;
  workflow_step_id: string | null;
  line_start: number | null;
  line_end: number | null;
  message: string;
  relevance: number;
  created_at: string;
}

export interface HypothesisEvidence {
  evidence_id: string;
  relationship: HypothesisRelationship;
}

export interface RootCauseHypothesis {
  id: string;
  rank: number;
  category: FailureCategory;
  description: string;
  confidence: number;
  uncertainty_note: string | null;
  recommended_next_step: string | null;
  created_at: string;
  evidence: HypothesisEvidence[];
}

export interface InvestigationReport {
  id: string;
  investigation_job_id: string;
  workflow_run_id: string;
  summary: string | null;
  primary_category: FailureCategory;
  overall_confidence: number | null;
  engine_version: string;
  generated_at: string;
  classifications: FailureClassification[];
  comparisons: HistoricalComparison[];
  evidence: EvidenceItem[];
  hypotheses: RootCauseHypothesis[];
}

export interface InvestigationJob {
  id: string;
  workflow_run_id: string;
  status: InvestigationStatus;
  attempt: number;
  max_attempts: number;
  failure_count: number;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  error_code: string | null;
  error_message: string | null;
}
