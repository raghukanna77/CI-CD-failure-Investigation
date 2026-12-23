import type {
  InvestigationReport,
  MeResponse,
  ParsedLog,
  Repository,
  WorkflowLogContent,
  WorkflowLogMetadata,
  WorkflowRunDetail,
} from "../api/types";

export const me: MeResponse = {
  user: {
    id: "user-1",
    login: "alice",
    name: "Alice Example",
    email: null,
    avatar_url: null,
  },
  memberships: [
    {
      organization_id: "org-1",
      organization_name: "Acme",
      organization_slug: "acme",
      role: "developer",
    },
  ],
};

export const repository: Repository = {
  id: "repo-1",
  github_repository_id: 101,
  owner_login: "acme",
  name: "api",
  full_name: "acme/api",
  default_branch: "main",
  language: "Python",
  private: true,
  archived: false,
  monitoring_enabled: false,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-02T00:00:00Z",
};

export const logMetadata: WorkflowLogMetadata = {
  size_bytes: 2048,
  sha256: "a".repeat(64),
  redaction_version: "v1",
  content_type: "text/plain",
  is_truncated: false,
  fetched_at: "2026-01-03T00:00:00Z",
  expires_at: "2026-02-03T00:00:00Z",
};

export const logContent: WorkflowLogContent = {
  ...logMetadata,
  content: "shell output: ModuleNotFoundError: No module named 'requests'",
  content_truncated: false,
};

export const runDetail: WorkflowRunDetail = {
  id: "run-1",
  github_run_id: 9001,
  workflow_id: 77,
  workflow_name: "CI",
  head_branch: "main",
  head_sha: "abcdef1234567890",
  event: "push",
  status: "completed",
  conclusion: "failure",
  run_attempt: 1,
  run_started_at: "2026-01-03T10:00:00Z",
  started_at: "2026-01-03T10:00:00Z",
  completed_at: "2026-01-03T10:05:00Z",
  duration_seconds: 300,
  html_url: "https://github.com/acme/api/actions/runs/9001",
  actor_login: "alice",
  created_at: "2026-01-03T10:00:00Z",
  updated_at: "2026-01-03T10:05:00Z",
  jobs: [
    {
      id: "job-1",
      github_job_id: 555,
      name: "tests",
      status: "completed",
      conclusion: "failure",
      started_at: "2026-01-03T10:00:10Z",
      completed_at: "2026-01-03T10:04:50Z",
      runner_name: "GitHub Actions 2",
      runner_group_name: "Default",
      labels: ["ubuntu-latest"],
      steps: [
        {
          id: "step-1",
          number: 1,
          name: "Run pytest",
          status: "completed",
          conclusion: "failure",
          started_at: "2026-01-03T10:00:20Z",
          completed_at: "2026-01-03T10:04:40Z",
        },
      ],
      log: logMetadata,
    },
  ],
};

export const parsedLog: ParsedLog = {
  line_count: 12,
  truncated: false,
  signals_truncated: false,
  sections: ["Run pytest"],
  signals: [
    {
      kind: "python_module_error",
      line_number: 7,
      excerpt: "ModuleNotFoundError: No module named 'requests'",
      section: "Run pytest",
      exit_code: 1,
      timestamp: null,
    },
  ],
  error_count: 1,
  warning_count: 0,
  exit_codes: [1],
  first_signal_line: 7,
};

export const report: InvestigationReport = {
  id: "report-1",
  investigation_job_id: "invjob-1",
  workflow_run_id: "run-1",
  summary: "Dependency installation failure caused by a missing Python module.",
  primary_category: "dependency_installation",
  overall_confidence: 0.82,
  engine_version: "deterministic-v1",
  generated_at: "2026-01-03T10:06:00Z",
  classifications: [
    {
      id: "class-1",
      category: "dependency_installation",
      confidence: 0.82,
      rule_id: "python-module-not-found",
      explanation: "The log shows a missing Python module during dependency installation.",
      is_primary: true,
    },
  ],
  comparisons: [
    {
      id: "cmp-1",
      baseline_workflow_run_id: "run-0",
      comparison_type: "previous_success",
      summary: "Previous successful run did not fail in the install step.",
      details: { baseline_conclusion: "success" },
      limitations: "Only one previous baseline was available.",
      created_at: "2026-01-03T10:06:00Z",
    },
  ],
  evidence: [
    {
      id: "ev-1",
      source_type: "log",
      evidence_type: "error_message",
      workflow_job_id: "job-1",
      workflow_step_id: "step-1",
      line_start: 7,
      line_end: 7,
      message: "ModuleNotFoundError: No module named 'requests' <script>alert(1)</script>",
      relevance: 0.95,
      created_at: "2026-01-03T10:06:00Z",
    },
  ],
  hypotheses: [
    {
      id: "hyp-1",
      rank: 1,
      category: "dependency_installation",
      description: "The requests dependency is missing from the test environment.",
      confidence: 0.82,
      uncertainty_note: "The lockfile was not available in the stored evidence.",
      recommended_next_step: "Verify the dependency is declared and installed in CI.",
      created_at: "2026-01-03T10:06:00Z",
      evidence: [{ evidence_id: "ev-1", relationship: "supports" }],
    },
  ],
};
