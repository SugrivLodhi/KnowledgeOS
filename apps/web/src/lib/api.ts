/**
 * API client.
 *
 * - The access token lives only in memory (never localStorage). On a 401 the client
 *   performs one single-flight refresh using the httpOnly refresh cookie plus the
 *   double-submit CSRF header, then retries the request once.
 * - The selected organization is sent as X-Org-Id on every request.
 * - Errors are RFC 7807 problem documents surfaced as ApiError.
 * - streamSSE() consumes text/event-stream responses from POST endpoints.
 */
import type { Problem, TokenResponse } from "./types";

export const API_BASE = "/api/v1";
const CSRF_COOKIE = "kos_csrf";

type Listener = () => void;

class SessionStore {
  private token: string | null = null;
  private org: string | null = null;
  private listeners = new Set<Listener>();
  onExpired: (() => void) | null = null;

  getToken() {
    return this.token;
  }
  setToken(token: string | null) {
    this.token = token;
    this.emit();
  }
  getOrg() {
    return this.org;
  }
  setOrg(org: string | null) {
    this.org = org;
    if (typeof window !== "undefined") {
      if (org) window.localStorage.setItem("kos.org", org);
      else window.localStorage.removeItem("kos.org");
    }
    this.emit();
  }
  restoreOrg(): string | null {
    if (typeof window === "undefined") return null;
    this.org = window.localStorage.getItem("kos.org");
    return this.org;
  }
  subscribe(l: Listener) {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  }
  private emit() {
    this.listeners.forEach((l) => l());
  }
}

export const session = new SessionStore();

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail || problem.title || `Request failed (${problem.status})`);
    this.name = "ApiError";
    this.status = problem.status;
    this.code = problem.code ?? "error";
    this.problem = problem;
  }

  /** Field-level validation messages keyed by the last location segment. */
  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const e of this.problem.errors ?? []) {
      const key = String(e.loc[e.loc.length - 1] ?? "");
      if (key && !out[key]) out[key] = e.msg;
    }
    return out;
  }
}

export function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

async function toProblem(res: Response): Promise<Problem> {
  try {
    const body = await res.json();
    if (body && typeof body === "object") return { status: res.status, ...body };
  } catch {
    /* non-JSON error body */
  }
  return { status: res.status, title: res.statusText || "Request failed" };
}

let refreshing: Promise<boolean> | null = null;

/** Exchange the refresh cookie for a new access token (single flight). */
export function refreshAccessToken(): Promise<boolean> {
  if (!refreshing) {
    refreshing = (async () => {
      const csrf = readCookie(CSRF_COOKIE);
      if (!csrf) return false;
      try {
        const res = await fetch(`${API_BASE}/auth/refresh`, {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-CSRF-Token": csrf },
        });
        if (!res.ok) return false;
        const body = (await res.json()) as TokenResponse;
        session.setToken(body.access_token);
        return true;
      } catch {
        return false;
      }
    })().finally(() => {
      refreshing = null;
    });
  }
  return refreshing;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  form?: FormData;
  query?: Record<string, string | number | boolean | null | undefined>;
  signal?: AbortSignal;
  headers?: Record<string, string>;
  /** Skip the automatic refresh-and-retry on 401 (used by auth endpoints). */
  noRetry?: boolean;
}

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const url = `${API_BASE}${path}`;
  if (!query) return url;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const qs = params.toString();
  return qs ? `${url}?${qs}` : url;
}

function buildHeaders(opts: RequestOptions): Headers {
  const h = new Headers(opts.headers);
  const token = session.getToken();
  const org = session.getOrg();
  if (token) h.set("Authorization", `Bearer ${token}`);
  if (org) h.set("X-Org-Id", org);
  if (opts.body !== undefined && !opts.form) h.set("Content-Type", "application/json");
  if (opts.method === "POST" || opts.method === "DELETE") {
    const csrf = readCookie(CSRF_COOKIE);
    if (csrf) h.set("X-CSRF-Token", csrf);
  }
  return h;
}

export async function rawRequest(path: string, opts: RequestOptions = {}): Promise<Response> {
  const exec = () =>
    fetch(buildUrl(path, opts.query), {
      method: opts.method ?? "GET",
      headers: buildHeaders(opts),
      body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      credentials: "same-origin",
      signal: opts.signal,
    });
  let res = await exec();
  if (res.status === 401 && !opts.noRetry) {
    if (await refreshAccessToken()) {
      res = await exec();
    } else {
      session.setToken(null);
      session.onExpired?.();
    }
  }
  if (!res.ok) throw new ApiError(await toProblem(res));
  return res;
}

export async function api<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await rawRequest(path, opts);
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? await res.json() : await res.text()) as T;
}

export interface SseEvent {
  event: string;
  data: unknown;
  id?: string;
}

/** Parse a text/event-stream body incrementally. Exported for tests. */
export function createSseParser(onEvent: (e: SseEvent) => void) {
  let buffer = "";
  let event = "message";
  let id: string | undefined;
  let data: string[] = [];
  const dispatch = () => {
    if (data.length) {
      const raw = data.join("\n");
      let parsed: unknown = raw;
      try {
        parsed = JSON.parse(raw);
      } catch {
        /* keep as text */
      }
      onEvent({ event, data: parsed, id });
    }
    event = "message";
    id = undefined;
    data = [];
  };
  return {
    push(chunk: string) {
      buffer += chunk;
      let idx: number;
      while ((idx = buffer.search(/\r?\n/)) >= 0) {
        const line = buffer.slice(0, idx);
        buffer = buffer.slice(buffer[idx] === "\r" ? idx + 2 : idx + 1);
        if (line === "") dispatch();
        else if (line.startsWith(":")) continue;
        else if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("id:")) id = line.slice(3).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
      }
    },
    end() {
      if (buffer) this.push("\n");
      dispatch();
    },
  };
}

/** POST (or GET) an endpoint that answers with Server-Sent Events. */
export async function streamSSE(
  path: string,
  opts: RequestOptions & { onEvent: (e: SseEvent) => void },
): Promise<void> {
  const res = await rawRequest(path, { ...opts, headers: { Accept: "text/event-stream", ...opts.headers } });
  if (!res.body) return;
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = createSseParser(opts.onEvent);
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    parser.push(value);
  }
  parser.end();
}
