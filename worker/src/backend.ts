import { env } from "cloudflare:workers";

// The Python apps behind the gateway. Each one is reached at its own base URL:
// localhost ports in dev (.dev.vars), path prefixes on the Fly backend in prod.
export const APPS = ["serp-score", "keyword-research", "emd-finder"] as const;
export type App = (typeof APPS)[number];

// Apps that expose the shared /api/jobs/{id} job routes.
export const JOB_APPS = ["keyword-research", "emd-finder"] as const;
export type JobApp = (typeof JOB_APPS)[number];

function baseUrl(app: App): string {
  const urls: Record<App, string> = {
    "serp-score": env.SERP_SCORE_URL,
    "keyword-research": env.KEYWORD_RESEARCH_URL,
    "emd-finder": env.EMD_FINDER_URL,
  };
  return urls[app].replace(/\/$/, "");
}

export class BackendError extends Error {}

/** Call one app and return the raw response. Throws only if it is unreachable. */
export async function request(app: App, path: string, body?: unknown): Promise<Response> {
  try {
    return await fetch(baseUrl(app) + path, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        "content-type": "application/json",
        authorization: `Bearer ${env.BACKEND_TOKEN}`,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (e) {
    throw new BackendError(`${app} is unreachable: ${e instanceof Error ? e.message : e}`);
  }
}

/** Call one app and return its JSON body. Throws on any non-2xx status. */
export async function json<T = unknown>(app: App, path: string, body?: unknown): Promise<T> {
  const res = await request(app, path, body);
  const text = await res.text();
  if (!res.ok) {
    throw new BackendError(`${app} ${path} returned ${res.status}: ${detail(text)}`);
  }
  return JSON.parse(text) as T;
}

// FastAPI errors look like {"detail": "..."}; fall back to the raw text.
function detail(text: string): string {
  try {
    const parsed = JSON.parse(text);
    return typeof parsed.detail === "string" ? parsed.detail : text.slice(0, 300);
  } catch {
    return text.slice(0, 300);
  }
}

export type JobState =
  | { status: "running" }
  | { status: "done"; rows: unknown[] }
  | { status: "failed"; error: string }
  | { status: "not_found" };

/** Read a job's state from the shared /api/jobs/{id}/result route. */
export async function jobState(app: JobApp, jobId: string): Promise<JobState> {
  const res = await request(app, `/api/jobs/${encodeURIComponent(jobId)}/result`);
  const text = await res.text();
  if (res.status === 202) return { status: "running" };
  if (res.status === 404) return { status: "not_found" };
  if (!res.ok) return { status: "failed", error: detail(text) };
  return { status: "done", rows: JSON.parse(text).result ?? [] };
}

/** Call a tool on serp-score's own /mcp endpoint and return its parsed output. */
export async function serpScoreTool(name: string, args: Record<string, unknown>): Promise<unknown> {
  const rpc = await json<{
    result?: { content: { text: string }[]; isError?: boolean };
    error?: { message: string };
  }>("serp-score", "/mcp", {
    jsonrpc: "2.0",
    id: 1,
    method: "tools/call",
    params: { name, arguments: args },
  });
  if (rpc.error) throw new BackendError(`serp-score: ${rpc.error.message}`);
  const output = JSON.parse(rpc.result?.content[0]?.text ?? "{}");
  if (rpc.result?.isError) throw new BackendError(`serp-score: ${output.error ?? "tool failed"}`);
  return output;
}
