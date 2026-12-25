import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, createSseParser, readCookie, session, type SseEvent } from "./api";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("createSseParser", () => {
  it("parses events split across chunks with CRLF separators and ids", () => {
    const events: SseEvent[] = [];
    const p = createSseParser((e) => events.push(e));
    p.push('event: delta\r\nid: 1-0\r\ndata: {"te');
    p.push('xt":"Hi"}\r\n\r\n: keepalive\r\n\r\nevent: done\r\ndata: plain text\r\n');
    p.push("\r\n");
    expect(events).toEqual([
      { event: "delta", data: { text: "Hi" }, id: "1-0" },
      { event: "done", data: "plain text", id: undefined },
    ]);
  });

  it("joins multi-line data and flushes a trailing event on end()", () => {
    const events: SseEvent[] = [];
    const p = createSseParser((e) => events.push(e));
    p.push("data: line1\ndata: line2");
    p.end();
    expect(events).toEqual([{ event: "message", data: "line1\nline2", id: undefined }]);
  });

  it("resets the event name between events", () => {
    const events: SseEvent[] = [];
    const p = createSseParser((e) => events.push(e));
    p.push("event: retrieval\ndata: {}\n\ndata: {}\n\n");
    expect(events.map((e) => e.event)).toEqual(["retrieval", "message"]);
  });
});

describe("api client", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    document.cookie = "kos_csrf=csrf-123; path=/";
    session.setToken("old-token");
    session.setOrg("org-1");
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
    document.cookie = "kos_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/";
    session.setToken(null);
    session.setOrg(null);
    session.onExpired = null;
  });

  it("sends auth, tenant and CSRF headers and serialises JSON bodies", async () => {
    fetchMock.mockResolvedValueOnce(json(200, { ok: true }));
    await api("/things", { method: "POST", body: { a: 1 }, query: { q: "x", empty: "", none: null } });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/things?q=x");
    const h = init!.headers as Headers;
    expect(h.get("Authorization")).toBe("Bearer old-token");
    expect(h.get("X-Org-Id")).toBe("org-1");
    expect(h.get("X-CSRF-Token")).toBe("csrf-123");
    expect(h.get("Content-Type")).toBe("application/json");
    expect(init!.body).toBe('{"a":1}');
  });

  it("refreshes once on 401 and retries with the new token", async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, { status: 401, detail: "expired" }))
      .mockResolvedValueOnce(json(200, { access_token: "new-token", token_type: "bearer", expires_in: 900 }))
      .mockResolvedValueOnce(json(200, { id: 1 }));
    await expect(api("/me")).resolves.toEqual({ id: 1 });
    expect(fetchMock.mock.calls[1][0]).toBe("/api/v1/auth/refresh");
    expect((fetchMock.mock.calls[1][1]!.headers as Record<string, string>)["X-CSRF-Token"]).toBe("csrf-123");
    expect((fetchMock.mock.calls[2][1]!.headers as Headers).get("Authorization")).toBe("Bearer new-token");
    expect(session.getToken()).toBe("new-token");
  });

  it("clears the session and signals expiry when refresh fails", async () => {
    const expired = vi.fn();
    session.onExpired = expired;
    fetchMock
      .mockResolvedValueOnce(json(401, { status: 401 }))
      .mockResolvedValueOnce(json(401, { status: 401 }));
    await expect(api("/me")).rejects.toBeInstanceOf(ApiError);
    expect(session.getToken()).toBeNull();
    expect(expired).toHaveBeenCalledOnce();
  });

  it("shares a single refresh between concurrent 401s", async () => {
    let refreshCalls = 0;
    fetchMock.mockImplementation(async (input, init) => {
      if (String(input).endsWith("/auth/refresh")) {
        refreshCalls++;
        return json(200, { access_token: "new-token" });
      }
      const auth = (init!.headers as Headers).get("Authorization");
      return auth === "Bearer new-token" ? json(200, { ok: true }) : json(401, { status: 401 });
    });
    await Promise.all([api("/a"), api("/b"), api("/c")]);
    expect(refreshCalls).toBe(1);
  });

  it("maps RFC 7807 problems to ApiError with field errors", async () => {
    fetchMock.mockResolvedValueOnce(
      json(422, {
        title: "Validation failed",
        code: "validation_error",
        errors: [{ loc: ["body", "email"], msg: "invalid email", type: "value_error" }],
      }),
    );
    const err = (await api("/x", { method: "POST", body: {} }).catch((e) => e)) as ApiError;
    expect(err.status).toBe(422);
    expect(err.code).toBe("validation_error");
    expect(err.fieldErrors()).toEqual({ email: "invalid email" });
  });

  it("does not retry auth endpoints marked noRetry", async () => {
    fetchMock.mockResolvedValueOnce(json(401, { status: 401, detail: "bad credentials" }));
    await expect(api("/auth/login", { method: "POST", body: {}, noRetry: true })).rejects.toThrow(
      "bad credentials",
    );
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("reads cookies by exact name", () => {
    document.cookie = "kos_csrf_other=nope; path=/";
    expect(readCookie("kos_csrf")).toBe("csrf-123");
    expect(readCookie("missing")).toBeNull();
  });
});
