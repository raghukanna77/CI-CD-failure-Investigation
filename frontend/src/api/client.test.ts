import { describe, expect, it } from "vitest";

import { installFetch } from "../test/http";
import { ApiError, api, fetchCsrfToken, setCsrfToken } from "./client";

describe("api client", () => {
  it("attaches the in-memory CSRF header only to unsafe requests", async () => {
    const calls = installFetch((call) => {
      if (call.method === "GET" && call.url === "/api/v1/repositories/repo-1") {
        return { body: { id: "repo-1", monitoring_enabled: true } };
      }
      if (call.method === "PATCH") {
        return { body: { id: "repo-1", monitoring_enabled: false } };
      }
      return undefined;
    });

    setCsrfToken("csrf-abc");
    await api.getRepository("repo-1");
    await api.updateRepository("repo-1", false);

    expect(calls).toHaveLength(2);
    expect(calls[0].headers["x-csrf-token"]).toBeUndefined();
    expect(calls[0].headers["accept"]).toBe("application/json");
    expect(calls[1].method).toBe("PATCH");
    expect(calls[1].headers["x-csrf-token"]).toBe("csrf-abc");
    expect(calls[1].headers["content-type"]).toBe("application/json");
    expect(calls[1].body).toEqual({ monitoring_enabled: false });
  });

  it("refreshes the CSRF token once and retries after a csrf_failed 403", async () => {
    let firstPatch = true;
    const calls = installFetch((call) => {
      if (call.url === "/api/v1/auth/csrf") {
        return { status: 204, headers: { "X-CSRF-Token": "fresh-token" } };
      }
      if (call.method === "PATCH") {
        if (firstPatch) {
          firstPatch = false;
          return {
            status: 403,
            body: { error: { code: "csrf_failed", message: "CSRF validation failed." } },
          };
        }
        return { body: { id: "repo-1", monitoring_enabled: true } };
      }
      return undefined;
    });

    setCsrfToken("stale-token");
    const updated = await api.updateRepository("repo-1", true);

    expect(updated.monitoring_enabled).toBe(true);
    const patches = calls.filter((call) => call.method === "PATCH");
    expect(patches).toHaveLength(2);
    expect(patches[0].headers["x-csrf-token"]).toBe("stale-token");
    expect(patches[1].headers["x-csrf-token"]).toBe("fresh-token");
    expect(calls.some((call) => call.url === "/api/v1/auth/csrf")).toBe(true);
  });

  it("parses the standard error envelope without exposing HTML", async () => {
    installFetch(() => ({
      status: 409,
      body: {
        error: {
          code: "conflict",
          message: "An organization must keep at least one owner.",
          details: [{ field: "role" }],
        },
      },
    }));

    await expect(api.updateMemberRole("org", "user", "viewer")).rejects.toMatchObject({
      status: 409,
      code: "conflict",
      message: "An organization must keep at least one owner.",
    });

    installFetch(() => undefined);
    try {
      await api.getRepository("missing");
      throw new Error("expected failure");
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).status).toBe(404);
    }
  });

  it("fetches the CSRF token into module memory and clears it on logout", async () => {
    installFetch((call) => {
      if (call.url === "/api/v1/auth/csrf") {
        return { status: 204, headers: { "X-CSRF-Token": "token-1" } };
      }
      if (call.url === "/api/v1/auth/logout") {
        return { status: 204 };
      }
      return undefined;
    });

    expect(await fetchCsrfToken()).toBe("token-1");
    await api.logout();
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });
});
