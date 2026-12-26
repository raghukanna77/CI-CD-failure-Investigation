#!/usr/bin/env node
/**
 * Playwright E2E orchestrator.
 *
 * Starts a real, fully isolated stack:
 *   - seeds a dedicated `cifi_e2e` PostgreSQL database through the API models
 *   - FastAPI API (uvicorn) on 127.0.0.1:8000 with Celery orchestration enabled
 *   - a real Celery worker (solo pool) consuming a dedicated queue from Redis
 *   - Vite dev server on localhost:5173 (proxying /api and /health to the API)
 *
 * Then runs Playwright against http://localhost:5173 and cleanly stops every
 * child process. No production auth bypass is used: tests receive raw tokens
 * for server-side sessions seeded directly in the isolated E2E database.
 *
 * Prerequisites: PostgreSQL and Redis from docker-compose.yml must be up, and
 * `npx playwright install chromium` must have been run once.
 */

import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import {
  closeSync,
  existsSync,
  mkdirSync,
  openSync,
  readFileSync,
  rmSync,
} from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, "..");
const projectRoot = path.resolve(frontendDir, "..");
const backendDir = path.join(projectRoot, "backend");
const tmpDir = path.join(__dirname, ".tmp");
const fixturesPath = path.join(tmpDir, "fixtures.json");
const queueName = "cifi-e2e-investigations";
// Per-run random key: test-only, never reused and never persisted.
const e2eSecretKey = randomBytes(32).toString("hex");
const apiBase = "http://127.0.0.1:8000";
const frontendBase = "http://localhost:5173";

function parseEnvFile(filePath) {
  if (!existsSync(filePath)) return {};
  const values = {};
  for (const rawLine of readFileSync(filePath, "utf8").split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq <= 0) continue;
    let key = line.slice(0, eq).trim();
    if (key.startsWith("export ")) key = key.slice("export ".length).trim();
    let value = line.slice(eq + 1).trim();
    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }
    values[key] = value;
  }
  return values;
}

function e2eDatabaseUrl(base) {
  if (base.E2E_DATABASE_URL) return base.E2E_DATABASE_URL;
  const databaseUrl = base.DATABASE_URL;
  if (!databaseUrl || !/^postgresql(\+psycopg)?:\/\//.test(databaseUrl)) {
    throw new Error(
      "DATABASE_URL must be a PostgreSQL URL in .env (or set E2E_DATABASE_URL)",
    );
  }
  return databaseUrl.replace(/\/[^/?]+(\?.*)?$/, "/cifi_e2e$1");
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function tail(filePath, lines = 40) {
  if (!existsSync(filePath)) return "(no log output)";
  const content = readFileSync(filePath, "utf8").trimEnd().split(/\r?\n/);
  return content.slice(-lines).join("\n");
}

function checkTcp(host, port, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port });
    const done = (ok) => {
      socket.destroy();
      resolve(ok);
    };
    socket.setTimeout(timeoutMs, () => done(false));
    socket.once("connect", () => done(true));
    socket.once("error", () => done(false));
  });
}

async function isResponding(url) {
  try {
    await fetch(url, { signal: AbortSignal.timeout(600) });
    return true;
  } catch {
    return false;
  }
}

function spawnService(name, command, args, options) {
  const logPath = path.join(tmpDir, `${name}.log`);
  const fd = openSync(logPath, "a");
  const child = spawn(command, args, {
    ...options,
    stdio: ["ignore", fd, fd],
    detached: process.platform !== "win32",
  });
  closeSync(fd);
  child.__logPath = logPath;
  child.__name = name;
  return child;
}

async function stopService(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  const pid = child.pid;
  if (!pid) return;
  try {
    if (process.platform !== "win32") process.kill(-pid, "SIGTERM");
    else child.kill("SIGTERM");
  } catch {
    // Process already gone.
  }
  const exited = await Promise.race([
    new Promise((resolve) => child.once("exit", () => resolve(true))),
    sleep(5000).then(() => false),
  ]);
  if (exited || child.exitCode !== null) return;
  try {
    if (process.platform !== "win32") process.kill(-pid, "SIGKILL");
    else child.kill("SIGKILL");
  } catch {
    // Process already gone.
  }
}

async function waitForHttp(url, timeoutMs, checkContent) {
  const deadline = Date.now() + timeoutMs;
  let lastError = "";
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(1000) });
      if (response.ok) {
        const text = await response.text();
        if (!checkContent || text.includes(checkContent)) return;
        lastError = `unexpected content from ${url}`;
      } else {
        lastError = `HTTP ${response.status} from ${url}`;
      }
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
    }
    await sleep(250);
  }
  throw new Error(`Timed out waiting for ${url}: ${lastError}`);
}

async function waitForLog(logPath, child, pattern, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) {
      throw new Error(
        `${child.__name} exited early (code ${child.exitCode}):\n${tail(logPath)}`,
      );
    }
    if (existsSync(logPath) && pattern.test(readFileSync(logPath, "utf8"))) return;
    await sleep(250);
  }
  throw new Error(`Timed out waiting for ${child.__name} readiness:\n${tail(logPath)}`);
}

async function runOneShot(name, command, args, options) {
  const logPath = path.join(tmpDir, `${name}.log`);
  const fd = openSync(logPath, "a");
  try {
    await new Promise((resolve, reject) => {
      const child = spawn(command, args, {
        ...options,
        stdio: ["ignore", fd, fd],
      });
      child.once("error", reject);
      child.once("exit", (code) => {
        if (code === 0) resolve();
        else reject(new Error(`${name} failed (exit ${code}):\n${tail(logPath)}`));
      });
    });
  } finally {
    closeSync(fd);
  }
}

async function main() {
  rmSync(tmpDir, { recursive: true, force: true });
  mkdirSync(tmpDir, { recursive: true });

  const fileEnv = parseEnvFile(path.join(projectRoot, ".env"));
  const merged = { ...fileEnv, ...process.env };
  const databaseUrl = e2eDatabaseUrl(merged);
  const redisUrl = merged.REDIS_URL;
  if (!redisUrl || !/^rediss?:\/\//.test(redisUrl)) {
    throw new Error("REDIS_URL must be set (redis://...) for the E2E Celery worker");
  }
  const redis = new URL(redisUrl.replace(/^rediss:/, "redis:"));
  const redisHost = redis.hostname;
  const redisPort = Number(redis.port || 6379);
  if (!(await checkTcp(redisHost, redisPort))) {
    throw new Error(
      `Redis is not reachable at ${redisHost}:${redisPort}. ` +
        "Start docker compose PostgreSQL/Redis first (docker compose up -d).",
    );
  }
  if (await isResponding(`${apiBase}/health`)) {
    throw new Error(`Port 8000 is already serving on ${apiBase}; stop it before E2E.`);
  }
  if (await isResponding(`${frontendBase}/`)) {
    throw new Error(`Port 5173 is already serving on ${frontendBase}; stop it before E2E.`);
  }

  const e2eEnv = {
    ...merged,
    DATABASE_URL: databaseUrl,
    E2E_DATABASE_URL: databaseUrl,
    ENVIRONMENT: "development",
    DEBUG: "false",
    LOG_LEVEL: "WARNING",
    ORCHESTRATION_BACKEND: "celery",
    REDIS_URL: redisUrl,
    CELERY_TASK_QUEUE: queueName,
    CELERY_TASK_ALWAYS_EAGER: "false",
    SECRET_KEY: e2eSecretKey,
    SESSION_COOKIE_SECURE: "false",
    FRONTEND_URL: frontendBase,
    LOG_STORAGE_LOCAL_ROOT: path.join(tmpDir, "logs"),
    PYTHONUNBUFFERED: "1",
  };

  const children = [];
  let exitCode = 1;
  try {
    await runOneShot(
      "seed",
      "uv",
      ["run", "python", "scripts/seed_e2e.py", fixturesPath],
      { cwd: backendDir, env: e2eEnv },
    );

    const backend = spawnService(
      "backend",
      "uv",
      [
        "run",
        "uvicorn",
        "app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--log-level",
        "warning",
      ],
      { cwd: backendDir, env: e2eEnv },
    );
    children.push(backend);
    await waitForHttp(`${apiBase}/health/ready`, 30_000, '"status":"ok"');

    const worker = spawnService(
      "worker",
      "uv",
      [
        "run",
        "celery",
        "-A",
        "app.orchestration.celery_app:celery_app",
        "worker",
        "--loglevel=INFO",
        "--pool=solo",
        "-Q",
        queueName,
      ],
      { cwd: backendDir, env: e2eEnv },
    );
    children.push(worker);
    await waitForLog(path.join(tmpDir, "worker.log"), worker, /ready\./i, 30_000);

    const frontend = spawnService(
      "frontend",
      "npm",
      ["run", "dev", "--", "--strictPort", "--port", "5173"],
      { cwd: frontendDir, env: e2eEnv },
    );
    children.push(frontend);
    await waitForHttp(`${frontendBase}/`, 30_000, "<title>CI Failure Investigator</title>");

    const playwrightBin = path.join(frontendDir, "node_modules", ".bin", "playwright");
    exitCode = await new Promise((resolve, reject) => {
      const runner = spawn(playwrightBin, ["test", ...process.argv.slice(2)], {
        cwd: frontendDir,
        env: {
          ...process.env,
          E2E_FIXTURES: fixturesPath,
          E2E_BASE_URL: frontendBase,
        },
        stdio: "inherit",
      });
      runner.once("error", reject);
      runner.once("exit", (code, signal) => {
        if (signal) resolve(1);
        else resolve(code ?? 1);
      });
    });
  } catch (error) {
    console.error(`\nE2E orchestration failed: ${error instanceof Error ? error.message : error}`);
    for (const child of children) {
      console.error(`\n--- ${child.__name} log ---\n${tail(child.__logPath)}`);
    }
  } finally {
    await Promise.all(children.reverse().map((child) => stopService(child)));
    if (exitCode === 0) {
      // Remove test-only session tokens and logs after a clean run.
      rmSync(tmpDir, { recursive: true, force: true });
    } else {
      console.error(`\nE2E diagnostic logs kept in ${tmpDir}`);
    }
  }
  process.exit(exitCode);
}

main().catch((error) => {
  console.error(error instanceof Error ? error.stack ?? error.message : error);
  process.exit(1);
});
