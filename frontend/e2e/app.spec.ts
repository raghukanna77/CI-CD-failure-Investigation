import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test, type Page } from "@playwright/test";

interface RunFixture {
  id: string;
  github_run_id: number;
  workflow_name: string;
}

interface Fixtures {
  organization_id: string;
  organization_name: string;
  repository_id: string;
  repository_full_name: string;
  developer_token: string;
  viewer_token: string;
  runs: {
    baseline: RunFixture;
    with_report: RunFixture;
    queued: RunFixture;
  };
  pre_report_category: string;
}

const frontendBase = process.env.E2E_BASE_URL ?? "http://localhost:5173";
const fixturePath =
  process.env.E2E_FIXTURES ?? fileURLToPath(new URL("./.tmp/fixtures.json", import.meta.url));
const fixtures = JSON.parse(readFileSync(fixturePath, "utf8")) as Fixtures;

const orgPath = `/organizations/${fixtures.organization_id}`;
const repoPath = `${orgPath}/repositories/${fixtures.repository_id}`;
const runPath = (run: RunFixture) => `${repoPath}/runs/${run.id}`;

async function loginAs(page: Page, token: string): Promise<void> {
  await page.context().addCookies([
    {
      name: "cifi_session",
      value: token,
      url: frontendBase,
      httpOnly: true,
      sameSite: "Lax",
    },
  ]);
}

test("unauthenticated visitors are sent to the GitHub login entry point", async ({ page }) => {
  await page.goto(`${orgPath}/repositories`);

  await expect(page).toHaveURL(/\/login$/);
  await expect(
    page.getByRole("heading", { name: "Understand why your CI failed." }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toHaveAttribute(
    "href",
    "/api/v1/auth/github/login",
  );
});

test("developer monitors, reads a run report and hostile log text stays text", async ({
  page,
  context,
}) => {
  await loginAs(page, fixtures.developer_token);
  await page.goto("/");

  await expect(page).toHaveURL(new RegExp(`${orgPath}/repositories$`));
  await expect(page.getByRole("heading", { name: "Repositories", level: 1 })).toBeVisible();
  await expect(page.getByText("devuser", { exact: true })).toBeVisible();
  await expect(page.getByText("developer", { exact: true })).toBeVisible();

  // The session cookie is HttpOnly and no auth/CSRF data is in web storage.
  expect(await page.evaluate(() => document.cookie)).not.toContain("cifi_session");
  const cookies = await context.cookies(frontendBase);
  const sessionCookie = cookies.find((cookie) => cookie.name === "cifi_session");
  expect(sessionCookie?.httpOnly).toBe(true);
  expect(sessionCookie?.sameSite).toBe("Lax");
  expect(await page.evaluate(() => [window.localStorage.length, window.sessionStorage.length])).toEqual(
    [0, 0],
  );

  // Monitoring mutation requires and sends the memory-only CSRF header.
  const toggle = page.getByRole("switch", {
    name: `Monitoring for ${fixtures.repository_full_name}`,
  });
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  const patchRequestPromise = page.waitForRequest(
    (request) =>
      request.method() === "PATCH" &&
      request.url().endsWith(`/api/v1/repositories/${fixtures.repository_id}`),
  );
  const patchResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "PATCH" &&
      response.url().endsWith(`/api/v1/repositories/${fixtures.repository_id}`),
  );
  await toggle.click();
  const patchRequest = await patchRequestPromise;
  const patchResponse = await patchResponsePromise;
  expect(patchRequest.headers()["x-csrf-token"]).toMatch(/^[a-f0-9]{64}$/);
  expect(patchResponse.status()).toBe(200);
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText(/monitoring enabled/i)).toBeVisible();

  await page.reload();
  await expect(toggle).toHaveAttribute("aria-checked", "true");

  // Navigate repository -> runs, filter, open the pre-investigated report.
  await page.getByRole("link", { name: fixtures.repository_full_name }).click();
  await expect(
    page.getByRole("heading", { name: fixtures.repository_full_name, level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "CI Queued" })).toBeVisible();
  await expect(page.getByRole("link", { name: "CI Report" })).toBeVisible();
  await expect(page.getByRole("link", { name: "CI Baseline" })).toBeVisible();

  await page.getByLabel("Filter runs by conclusion").selectOption("failure");
  await expect(page.getByText("2 of 3 runs")).toBeVisible();

  await page.getByRole("link", { name: fixtures.runs.with_report.workflow_name }).click();
  await expect(page).toHaveURL(new RegExp(`${runPath(fixtures.runs.with_report)}$`));
  await expect(
    page.getByRole("heading", { name: fixtures.runs.with_report.workflow_name, level: 1 }),
  ).toBeVisible();
  await expect(page.getByText("Deterministic diagnosis")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Dependency installation", level: 2 }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Ranked hypotheses" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Evidence", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Classifications" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Historical comparison" })).toBeVisible();
  await expect(page.locator(".comparison")).toHaveCount(1);

  const jobCard = page.locator("article.job-card", {
    has: page.getByRole("heading", { name: "tests", exact: true }),
  });
  await jobCard.getByRole("button", { name: "View log" }).click();
  await expect(jobCard.getByRole("heading", { name: "Stored redacted log" })).toBeVisible();
  const logText = await jobCard.locator(".log-content").textContent();
  expect(logText).toContain("<script>window.__xss = true</script>");
  expect(logText).toContain('<img src=x onerror="window.__xss = true">');
  expect(
    await page.evaluate(() => (window as unknown as { __xss?: boolean }).__xss),
  ).toBeUndefined();
  await expect(jobCard.locator(".log-content img")).toHaveCount(0);

  await jobCard.getByRole("button", { name: "Analyze signals" }).click();
  await expect(jobCard.getByText("Deterministic log signals")).toBeVisible();
  await expect(jobCard.getByText("dependency_error", { exact: true })).toBeVisible();
  await expect(jobCard.getByText("python_exception", { exact: true }).first()).toBeVisible();
  await expect(
    jobCard.getByText("ModuleNotFoundError: No module named 'requests'").first(),
  ).toBeVisible();
  expect(await page.evaluate(() => [window.localStorage.length, window.sessionStorage.length])).toEqual(
    [0, 0],
  );
});

test("developer queues an investigation completed by a real Celery worker", async ({ page }) => {
  const postUrls: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST") postUrls.push(request.url());
  });

  await loginAs(page, fixtures.developer_token);
  await page.goto(runPath(fixtures.runs.queued));

  await expect(
    page.getByRole("heading", { name: fixtures.runs.queued.workflow_name, level: 1 }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "No investigation report yet" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Investigation job" })).toHaveCount(0);

  const queueResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().includes("/investigation/queue"),
  );
  await page.getByRole("button", { name: "Investigate", exact: true }).click();
  const queueResponse = await queueResponsePromise;
  expect(queueResponse.status()).toBe(202);
  const queuedBody = (await queueResponse.json()) as { status: string };
  expect(["queued", "running", "completed"]).toContain(queuedBody.status);

  // The report is produced asynchronously by the Celery worker; the page polls
  // the durable job status until it completes and then refreshes the report.
  await expect(
    page.getByRole("heading", { name: "Dependency installation", level: 2 }),
  ).toBeVisible({ timeout: 25_000 });
  await expect(page.getByText("No investigation report yet")).toHaveCount(0);
  const statusCard = page.getByRole("region", { name: "Investigation job status" });
  await expect(statusCard).toBeVisible();
  await expect(statusCard.getByText("attempt 1 / 3")).toBeVisible();
  await expect(statusCard.locator(".badge").filter({ hasText: /^Completed$/ })).toBeVisible();

  expect(postUrls.some((url) => /\/investigation\/queue/.test(url))).toBe(true);
  expect(postUrls.some((url) => /\/investigation\?/.test(url))).toBe(false);
});

test("viewer sees read-only controls, can read a report and can sign out", async ({
  page,
  context,
}) => {
  await loginAs(page, fixtures.viewer_token);
  await page.goto(`${orgPath}/repositories`);

  const toggle = page.getByRole("switch", {
    name: `Monitoring for ${fixtures.repository_full_name}`,
  });
  await expect(toggle).toBeDisabled();
  await expect(toggle).toHaveAttribute("title", "Developer role required");
  await expect(page.getByRole("link", { name: "Manage GitHub App" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Connect GitHub App" })).toHaveCount(0);

  await page.getByRole("link", { name: fixtures.repository_full_name }).click();
  await expect(page.getByText(/You have read-only access in this organization/i)).toBeVisible();
  await expect(page.getByRole("button", { name: "Sync from GitHub" })).toBeDisabled();
  await expect(page.getByRole("button", { name: /monitoring/i })).toBeDisabled();

  await page.goto(runPath(fixtures.runs.with_report));
  await expect(
    page.getByRole("heading", { name: "Dependency installation", level: 2 }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Fetch failed-job logs" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Re-run investigation" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Fetch log" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Re-fetch log" })).toHaveCount(0);
  await expect(page.getByText(/You have read-only access\./)).toBeVisible();

  // Viewers may read stored logs but not mutate.
  await page.getByRole("button", { name: "View log" }).click();
  await expect(page.getByRole("heading", { name: "Stored redacted log" })).toBeVisible();
  await expect(page.locator(".log-content")).toContainText("ModuleNotFoundError");

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("link", { name: "Sign in with GitHub" })).toBeVisible();

  await page.goto(`${orgPath}/repositories`);
  await expect(page).toHaveURL(/\/login$/);
  const cookies = await context.cookies(frontendBase);
  expect(cookies.some((cookie) => cookie.name === "cifi_session")).toBe(false);
});
