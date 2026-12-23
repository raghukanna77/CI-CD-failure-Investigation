import { vi } from "vitest";

export interface Call {
  url: string;
  method: string;
  headers: Record<string, string>;
  body: unknown;
}

export type RouteHandler = (
  call: Call,
) => { status?: number; body?: unknown; headers?: Record<string, string> } | undefined;

export function installFetch(handler: RouteHandler): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      const headers: Record<string, string> = {};
      new Headers(init?.headers).forEach((value, key) => {
        headers[key.toLowerCase()] = value;
      });
      let body: unknown = undefined;
      if (typeof init?.body === "string") {
        try {
          body = JSON.parse(init.body);
        } catch {
          body = init.body;
        }
      }
      const call: Call = { url, method, headers, body };
      calls.push(call);
      const result = handler(call);
      if (!result) {
        return new Response(
          JSON.stringify({ error: { code: "not_found", message: "Not found." } }),
          { status: 404, headers: { "Content-Type": "application/json" } },
        );
      }
      const status = result.status ?? 200;
      if (status === 204) {
        return new Response(null, { status, headers: result.headers });
      }
      return new Response(JSON.stringify(result.body ?? {}), {
        status,
        headers: { "Content-Type": "application/json", ...(result.headers ?? {}) },
      });
    }),
  );
  return calls;
}
