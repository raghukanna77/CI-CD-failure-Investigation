import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { AppRoutes } from "./App";
import { AuthProvider } from "./auth/AuthProvider";
import { setCsrfToken } from "./api/client";
import {
  logContent,
  logMetadata,
  me,
  parsedLog,
  report,
  repository,
  runDetail,
} from "./test/fixtures";
import { installFetch, type Call } from "./test/http";

function renderApp(path: string) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function baseHandler(role: "developer" | "viewer" = "developer") {
  const currentMe = {
    ...me,
    memberships: [{ ...me.memberships[0], role }],
  };
  return (call: Call) => {
    if (call.url === "/api/v1/auth/me") return { body: currentMe };
    if (call.url === "/api/v1/auth/csrf") {
      return { status: 204, headers: { "X-CSRF-Token": "csrf-token-1" } };
    }
    if (call.method === "GET" && call.url === "/api/v1/organizations/org-1/repositories") {
      return { body: [repository] };
    }
    return undefined;
  };
}

describe("application shell and authorization", () => {
  it("shows the GitHub login entry point when unauthenticated", async () => {
    setCsrfToken(null);
    installFetch((call) => {
      if (call.url === "/api/v1/auth/me") {
        return { status: 401, body: { error: { code: "not_authenticated", message: "No." } } };
      }
      return undefined;
    });

    renderApp("/");
    const link = await screen.findByRole("link", { name: /sign in with github/i });
    expect(link).toHaveAttribute("href", "/api/v1/auth/github/login");
  });

  it("lists repositories and sends the CSRF header on monitoring changes", async () => {
    setCsrfToken(null);
    const calls = installFetch((call) => {
      const base = baseHandler("developer")(call);
      if (base) return base;
      if (call.method === "PATCH" && call.url === "/api/v1/repositories/repo-1") {
        return { body: { ...repository, monitoring_enabled: true } };
      }
      return undefined;
    });

    renderApp("/organizations/org-1/repositories");
    await screen.findByRole("link", { name: "acme/api" });
    await waitFor(() => {
      expect(calls.some((call) => call.url === "/api/v1/auth/csrf")).toBe(true);
    });

    const toggle = await screen.findByRole("switch", { name: "Monitoring for acme/api" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await userEvent.click(toggle);

    await screen.findByText(/monitoring enabled/i);
    const patch = calls.find((call) => call.method === "PATCH");
    expect(patch?.headers["x-csrf-token"]).toBe("csrf-token-1");
    expect(patch?.body).toEqual({ monitoring_enabled: true });
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  it("disables mutation controls for viewers", async () => {
    setCsrfToken(null);
    installFetch(baseHandler("viewer"));
    renderApp("/organizations/org-1/repositories");
    const toggle = await screen.findByRole("switch", { name: "Monitoring for acme/api" });
    expect(toggle).toBeDisabled();
    expect(toggle).toHaveAttribute("title", "Developer role required");
  });
});

describe("run investigation workflow", () => {
  it("queues, falls back to inline when no queue is configured, and renders the report safely", async () => {
    setCsrfToken(null);
    const calls = installFetch((call) => {
      const base = baseHandler("developer")(call);
      if (base) return base;
      if (call.method === "GET" && call.url === "/api/v1/repositories/repo-1/runs/run-1") {
        return { body: runDetail };
      }
      if (
        call.method === "POST" &&
        call.url === "/api/v1/repositories/repo-1/runs/run-1/investigation/queue?force=false"
      ) {
        return {
          status: 503,
          body: {
            error: {
              code: "orchestration_not_configured",
              message: "Task orchestration is not configured.",
            },
          },
        };
      }
      if (
        call.method === "POST" &&
        call.url === "/api/v1/repositories/repo-1/runs/run-1/investigation?force=false"
      ) {
        return { body: report };
      }
      if (
        call.method === "GET" &&
        call.url === "/api/v1/repositories/repo-1/jobs/job-1/log/analysis"
      ) {
        return { body: parsedLog };
      }
      if (call.method === "GET" && call.url === "/api/v1/repositories/repo-1/jobs/job-1/log") {
        return { body: logContent };
      }
      return undefined;
    });

    const { container } = renderApp(
      "/organizations/org-1/repositories/repo-1/runs/run-1",
    );

    await screen.findByRole("heading", { name: "CI" });
    expect(screen.getByText("No investigation report yet")).toBeInTheDocument();
    expect(screen.getByText("tests")).toBeInTheDocument();

    await userEvent.click(await screen.findByRole("button", { name: "Investigate" }));

    await screen.findByText(/Investigation completed synchronously/i);
    expect(
      await screen.findByRole("heading", { name: "Dependency installation", level: 2 }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("The requests dependency is missing from the test environment."),
    ).toBeInTheDocument();

    // Untrusted log-derived text is rendered as escaped text, never markup.
    const evidence = screen.getAllByText(/ModuleNotFoundError: No module named 'requests'/);
    expect(evidence.some((node) => node.textContent?.includes("<script>alert(1)</script>"))).toBe(
      true,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector('img[src="x"]')).toBeNull();

    expect(
      calls.some(
        (call) =>
          call.method === "POST" &&
          call.url === "/api/v1/repositories/repo-1/runs/run-1/investigation?force=false",
      ),
    ).toBe(true);

    await userEvent.click(screen.getByRole("button", { name: "Analyze signals" }));
    await screen.findByText(/python_module_error/);
    expect(
      screen.getByText("ModuleNotFoundError: No module named 'requests'"),
    ).toBeInTheDocument();
    expect(screen.getByText("1 errors")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "View log" }));
    await screen.findByText(/shell output: ModuleNotFoundError/);
    expect(screen.getByText(/Stored log:/)).toBeInTheDocument();
  });

  it("renders an existing report for viewers without mutation buttons", async () => {
    setCsrfToken(null);
    installFetch((call) => {
      const base = baseHandler("viewer")(call);
      if (base) return base;
      if (
        call.method === "GET" &&
        call.url === "/api/v1/repositories/repo-1/runs/run-1"
      ) {
        return {
          body: { ...runDetail, jobs: [{ ...runDetail.jobs[0], log: null }] },
        };
      }
      if (
        call.method === "GET" &&
        call.url === "/api/v1/repositories/repo-1/runs/run-1/investigation"
      ) {
        return { body: report };
      }
      if (
        call.method === "GET" &&
        call.url === "/api/v1/repositories/repo-1/runs/run-1/investigation/status"
      ) {
        return {
          body: {
            id: "invjob-1",
            workflow_run_id: "run-1",
            status: "completed",
            attempt: 1,
            max_attempts: 3,
            failure_count: 0,
            queued_at: "2026-01-03T10:00:00Z",
            started_at: "2026-01-03T10:00:01Z",
            completed_at: "2026-01-03T10:00:05Z",
            error_code: null,
            error_message: null,
          },
        };
      }
      return undefined;
    });

    renderApp("/organizations/org-1/repositories/repo-1/runs/run-1");
    await screen.findByRole("heading", { name: "Dependency installation", level: 2 });
    expect(screen.getByText("Deterministic diagnosis")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Investigate" })).toBeNull();
    expect(screen.getByRole("button", { name: "Re-run investigation" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Fetch failed-job logs" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Fetch log" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Re-fetch log" })).toBeNull();
    expect(screen.getByText(/You have read-only access/)).toBeInTheDocument();
    // Metadata shape is still accepted from fixtures.
    expect(logMetadata.sha256).toHaveLength(64);
  });
});
