import { describe, expect, it } from "vitest";

import { safeAvatarUrl, safeGitHubInstallUrl, safeGitHubUrl } from "./security";

describe("URL safety helpers", () => {
  it("allows only https github.com URLs", () => {
    expect(safeGitHubUrl("https://github.com/acme/api/actions/runs/1")).toBe(
      "https://github.com/acme/api/actions/runs/1",
    );
    expect(safeGitHubUrl("http://github.com/acme/api")).toBeNull();
    expect(safeGitHubUrl("javascript:alert(1)")).toBeNull();
    expect(safeGitHubUrl("https://github.com.evil.example/acme")).toBeNull();
    expect(safeGitHubUrl("https://evil.example/github.com")).toBeNull();
    expect(safeGitHubUrl(null)).toBeNull();
  });

  it("allows only https github avatar hosts", () => {
    expect(safeAvatarUrl("https://avatars.githubusercontent.com/u/1")).toBe(
      "https://avatars.githubusercontent.com/u/1",
    );
    expect(safeAvatarUrl("https://github.com/u/1")).toBeNull();
    expect(safeAvatarUrl("data:image/svg+xml,<svg/>")).toBeNull();
  });

  it("rejects non-GitHub installation URLs", () => {
    expect(safeGitHubInstallUrl("https://github.com/apps/cifi/installations/new")).toBe(
      "https://github.com/apps/cifi/installations/new",
    );
    expect(safeGitHubInstallUrl("https://evil.example/install")).toBeNull();
    expect(safeGitHubInstallUrl("not a url")).toBeNull();
  });
});
