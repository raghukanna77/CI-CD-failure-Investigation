/** Typed API client for the CI Failure Investigator backend.
 *
 * Security properties:
 * - Session cookies are HttpOnly and sent with `credentials: "include"`.
 * - The CSRF header lives only in module memory (never storage) and is
 *   attached to unsafe requests. A stale header is refreshed once on 403.
 * - Errors are mapped to a safe envelope without trusting server text for HTML.
 * - No credentials are ever written to localStorage/sessionStorage.
 */

import type {
  GithubInstallation,
  InstallationStart,
  InvestigationJob,
  InvestigationReport,
  LogFetch,
  MeResponse,
  Member,
  OrganizationDetail,
  OrganizationRole,
  ParsedLog,
  Repository,
  RunSync,
  User,
  WorkflowLogContent,
  WorkflowLogMetadata,
  WorkflowRun,
  WorkflowRunDetail,
} from "./types";

// Empty by default: in development Vite proxies /api to the backend, and in
// production the frontend is served behind the same origin. A deployment on a
// separate origin can set VITE_API_BASE_URL at build time.
export const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Array<Record<string, unknown>>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Array<Record<string, unknown>> = [],
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

export function isNotFound(error: unknown): boolean {
  return isApiError(error) && error.status === 404;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  signal?: AbortSignal;
}

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const url = new URL(`${API_BASE}${path}`, window.location.origin);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null) {
        url.searchParams.set(key, String(value));
      }
    }
  }
  // Keep relative URLs relative when API_BASE is empty so dev proxies work.
  return API_BASE ? url.toString() : `${url.pathname}${url.search}`;
}

async function parseError(response: Response): Promise<ApiError> {
  let code = "http_error";
  let message = `Request failed with status ${response.status}.`;
  let details: Array<Record<string, unknown>> = [];
  try {
    const data: unknown = await response.json();
    if (data && typeof data === "object" && "error" in data) {
      const error = (data as { error?: unknown }).error;
      if (error && typeof error === "object") {
        const record = error as Record<string, unknown>;
        if (typeof record.code === "string") code = record.code;
        if (typeof record.message === "string") message = record.message;
        if (Array.isArray(record.details)) {
          details = record.details.filter(
            (item): item is Record<string, unknown> =>
              typeof item === "object" && item !== null,
          );
        }
      }
    }
  } catch {
    // Non-JSON error bodies (proxy/HTML) keep the generic message.
  }
  return new ApiError(response.status, code, message, details);
}

export async function fetchCsrfToken(): Promise<string | null> {
  const response = await fetch(buildUrl("/api/v1/auth/csrf"), {
    method: "GET",
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    setCsrfToken(null);
    return null;
  }
  const token = response.headers.get("X-CSRF-Token");
  setCsrfToken(token);
  return token;
}

async function requestOnce<T>(path: string, options: RequestOptions): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  const init: RequestInit = {
    method,
    credentials: "include",
    headers,
    signal: options.signal,
  };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  if (UNSAFE_METHODS.has(method) && csrfToken) {
    headers["X-CSRF-Token"] = csrfToken;
  }

  const response = await fetch(buildUrl(path, options.query), init);
  if (!response.ok) {
    const error = await parseError(response);
    if (response.status === 401 && path !== "/api/v1/auth/me") {
      window.dispatchEvent(new CustomEvent("cifi:unauthorized"));
    }
    throw error;
  }
  if (response.status === 204 || response.headers.get("content-length") === "0") {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  try {
    return await requestOnce<T>(path, options);
  } catch (error) {
    if (
      UNSAFE_METHODS.has(method) &&
      isApiError(error) &&
      error.status === 403 &&
      error.code === "csrf_failed"
    ) {
      const refreshed = await fetchCsrfToken();
      if (refreshed) {
        return requestOnce<T>(path, options);
      }
    }
    throw error;
  }
}

function enc(value: string): string {
  return encodeURIComponent(value);
}

function repoPath(repositoryId: string): string {
  return `/api/v1/repositories/${enc(repositoryId)}`;
}

function runPath(repositoryId: string, runId: string): string {
  return `${repoPath(repositoryId)}/runs/${enc(runId)}`;
}

export const api = {
  getMe(): Promise<MeResponse> {
    return request<MeResponse>("/api/v1/auth/me");
  },
  async logout(): Promise<void> {
    await request<void>("/api/v1/auth/logout", { method: "POST" });
    setCsrfToken(null);
  },

  getOrganization(organizationId: string): Promise<OrganizationDetail> {
    return request<OrganizationDetail>(`/api/v1/organizations/${enc(organizationId)}`);
  },
  listMembers(organizationId: string): Promise<Member[]> {
    return request<Member[]>(`/api/v1/organizations/${enc(organizationId)}/members`);
  },
  updateMemberRole(
    organizationId: string,
    userId: string,
    role: OrganizationRole,
  ): Promise<Member> {
    return request<Member>(
      `/api/v1/organizations/${enc(organizationId)}/members/${enc(userId)}`,
      { method: "PATCH", body: { role } },
    );
  },
  removeMember(organizationId: string, userId: string): Promise<void> {
    return request<void>(
      `/api/v1/organizations/${enc(organizationId)}/members/${enc(userId)}`,
      { method: "DELETE" },
    );
  },
  listRepositories(organizationId: string): Promise<Repository[]> {
    return request<Repository[]>(
      `/api/v1/organizations/${enc(organizationId)}/repositories`,
    );
  },

  getRepository(repositoryId: string): Promise<Repository> {
    return request<Repository>(repoPath(repositoryId));
  },
  updateRepository(repositoryId: string, monitoringEnabled: boolean): Promise<Repository> {
    return request<Repository>(repoPath(repositoryId), {
      method: "PATCH",
      body: { monitoring_enabled: monitoringEnabled },
    });
  },

  listInstallations(organizationId: string): Promise<GithubInstallation[]> {
    return request<GithubInstallation[]>(
      `/api/v1/organizations/${enc(organizationId)}/github/installations`,
    );
  },
  startInstallation(organizationId: string): Promise<InstallationStart> {
    return request<InstallationStart>(
      `/api/v1/organizations/${enc(organizationId)}/github/installations/start`,
      { method: "POST" },
    );
  },
  syncInstallation(organizationId: string, installationId: number): Promise<GithubInstallation> {
    return request<GithubInstallation>(
      `/api/v1/organizations/${enc(organizationId)}/github/installations/${installationId}/sync`,
      { method: "POST" },
    );
  },
  unlinkInstallation(organizationId: string, installationId: number): Promise<void> {
    return request<void>(
      `/api/v1/organizations/${enc(organizationId)}/github/installations/${installationId}`,
      { method: "DELETE" },
    );
  },

  listRuns(repositoryId: string, options?: { limit?: number; conclusion?: string }): Promise<WorkflowRun[]> {
    return request<WorkflowRun[]>(`${repoPath(repositoryId)}/runs`, {
      query: { limit: options?.limit, conclusion: options?.conclusion },
    });
  },
  getRun(repositoryId: string, runId: string): Promise<WorkflowRunDetail> {
    return request<WorkflowRunDetail>(runPath(repositoryId, runId));
  },
  syncRuns(repositoryId: string): Promise<RunSync> {
    return request<RunSync>(`${repoPath(repositoryId)}/runs/sync`, { method: "POST" });
  },
  fetchRunLogs(repositoryId: string, runId: string, force = false): Promise<LogFetch> {
    return request<LogFetch>(`${runPath(repositoryId, runId)}/logs`, {
      method: "POST",
      query: { force },
    });
  },
  fetchJobLog(repositoryId: string, jobId: string, force = false): Promise<WorkflowLogMetadata> {
    return request<WorkflowLogMetadata>(`${repoPath(repositoryId)}/jobs/${enc(jobId)}/log`, {
      method: "POST",
      query: { force },
    });
  },
  readJobLog(repositoryId: string, jobId: string): Promise<WorkflowLogContent> {
    return request<WorkflowLogContent>(`${repoPath(repositoryId)}/jobs/${enc(jobId)}/log`);
  },
  analyzeJobLog(repositoryId: string, jobId: string): Promise<ParsedLog> {
    return request<ParsedLog>(`${repoPath(repositoryId)}/jobs/${enc(jobId)}/log/analysis`);
  },

  async getInvestigation(
    repositoryId: string,
    runId: string,
  ): Promise<InvestigationReport | null> {
    try {
      return await request<InvestigationReport>(`${runPath(repositoryId, runId)}/investigation`);
    } catch (error) {
      if (isNotFound(error)) return null;
      throw error;
    }
  },
  runInvestigation(
    repositoryId: string,
    runId: string,
    force = false,
  ): Promise<InvestigationReport> {
    return request<InvestigationReport>(`${runPath(repositoryId, runId)}/investigation`, {
      method: "POST",
      query: { force },
    });
  },
  queueInvestigation(
    repositoryId: string,
    runId: string,
    force = false,
  ): Promise<InvestigationJob> {
    return request<InvestigationJob>(`${runPath(repositoryId, runId)}/investigation/queue`, {
      method: "POST",
      query: { force },
    });
  },
  async getInvestigationStatus(
    repositoryId: string,
    runId: string,
  ): Promise<InvestigationJob | null> {
    try {
      return await request<InvestigationJob>(
        `${runPath(repositoryId, runId)}/investigation/status`,
      );
    } catch (error) {
      if (isNotFound(error)) return null;
      throw error;
    }
  },

  loginUrl(): string {
    return `${API_BASE}/api/v1/auth/github/login`;
  },
};

export type ApiUser = User;
