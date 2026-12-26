# API design

REST + Server-Sent Events under **`/api/v1`**. The live OpenAPI document is served at
`/api/v1/openapi.json` and rendered at `/api/docs`. The frontend generates its TypeScript types
from it (`npm run gen:api`).

## 1. Conventions

| Topic | Convention |
|---|---|
| Authentication | `Authorization: Bearer <access JWT>` (HS256, 15 min, issuer `knowledgeos`) |
| Tenant selection | `X-Org-Id: <organization uuid>` is required on every tenant-scoped route (403 `org_required` without it); membership is verified on every request, a non-member org id returns 404 |
| Refresh | `POST /auth/refresh` with the httpOnly `kos_refresh` cookie (path `/api/v1/auth`, SameSite=Lax, Secure in production) **and** the `X-CSRF-Token` header matching the JS-readable `kos_csrf` cookie. Rotates the refresh token; reuse of a rotated token revokes the whole family |
| Content type | JSON (`application/json`), except uploads (`multipart/form-data`) and streams (`text/event-stream`) |
| IDs | UUIDs |
| Timestamps | ISO-8601 UTC |
| Pagination | Cursor (keyset over `created_at, id`): `?limit=&cursor=` → `{"items": [...], "next_cursor": "…" \| null}`. Paginated: documents, conversations, agent runs, audit logs, memory, evaluation runs (chunks use `offset`). Configuration lists bounded by org setup (workspaces, members, knowledge bases, assistants, tools, MCP servers, datasets, cases) return complete arrays |
| Status codes | `201` create, `202` accepted for async work (evaluation runs), `204` delete, `401` unauthenticated, `403` authenticated but lacking a permission in this tenant, `404` not found **or not visible** (cross-tenant ids are indistinguishable from missing ones), `409` conflict, `413` too large, `422` validation, `429` rate limit or quota, `502` upstream (MCP/HTTP tool) failure |
| Rate limits | Sliding window in Redis: per user (`RATE_LIMIT_PER_MINUTE_USER`, default 120), per IP on auth endpoints (`RATE_LIMIT_PER_MINUTE_AUTH`, 20), and per-organization RPM and monthly tokens from `org_quotas` before every model call |
| Idempotency | Re-uploading identical content to a KB is a no-op that returns the existing document; ingestion retries are safe |
| Request ids | `X-Request-ID` echoed or generated; present in every log line and error body |

### Errors (RFC 7807)

```json
{
  "type": "https://knowledgeos.dev/errors/quota_exceeded",
  "title": "Quota exceeded",
  "status": 429,
  "detail": "Monthly token quota of 5000000 tokens reached",
  "code": "quota_exceeded",
  "request_id": "4e202280677d4585b437f91772c3b146",
  "errors": [{"loc": ["body", "email"], "msg": "…", "type": "…"}]
}
```

`code` is stable and machine-readable (`validation_error`, `unsupported_file_type`, `invalid_content`,
`empty_file`, `payload_too_large`, `not_found`, `forbidden`, `rate_limited`, `quota_exceeded`,
`tool_disabled`, `upstream_error`, …). `errors` is present for validation failures. Unhandled
exceptions return a generic 500 without internals.

## 2. Streaming

`POST /conversations/{id}/messages` and `GET /agent-runs/{id}/events` return `text/event-stream`.
Each event has a name and a JSON `data` payload. Agent events also carry an `id` (the Redis Stream
entry id).

| Event | Payload (abridged) | When |
|---|---|---|
| `retrieval` | `{sources: [{source_id, document_id, title, page, section, score}]}` | Chat: after retrieval |
| `delta` | `{text}` | Incremental answer text |
| `citations` | `{citations: [{source_id, document_id, document_title, chunk_id, page_number, section_path, snippet}], invalid_citations}` | After generation; unknown `[n]` markers are removed and listed |
| `usage` | `{input_tokens, output_tokens, model}` | Chat: after generation |
| `run` | `{run_id}` | Agent: run created |
| `status` | `{status, resumed?}` | Agent status transitions |
| `model` | `{turn, …}` | Agent: a model call finished |
| `tool_call` / `tool_result` | `{call_id, tool, arguments}` / `{call_id, ok, preview}` | Agent tool activity |
| `guardrail` | `{name, triggered}` | A guardrail tripped |
| `handoff` | `{from, to}` | Agent handoff (traced if configured) |
| `approval_required` | `{run_id, approvals: [{approval_id, tool, arguments}]}` | **Terminal for this segment.** Decide via the approvals endpoint, then resume with `?after=<this event's id>` |
| `done` | `{content, citations, message_id, run_id?}` | Terminal: success |
| `error` | `{detail}` | Terminal: failure (quota, provider, guardrail, worker loss) |
| `cancelled` | `{}` | Terminal: run cancelled |

## 3. Endpoint catalog

Permission names refer to the matrix in `app/core/permissions.py`. "WS" means workspace permission
on the resource's workspace.

### Health and metrics
| Method | Path | Notes |
|---|---|---|
| GET | `/health/live` | Process up (public) |
| GET | `/health/ready` | Database, Redis, object storage checks and active AI provider (public) |
| GET | `/metrics` (no prefix) | Prometheus exposition; internal network only |

### Auth
| Method | Path | Notes |
|---|---|---|
| POST | `/auth/register` | Creates user, organization (owner), default workspace and quotas. Returns access token and sets cookies |
| POST | `/auth/login` | Returns access token, sets refresh + CSRF cookies; IP rate limited |
| POST | `/auth/refresh` | Cookie + CSRF header; rotates |
| POST | `/auth/logout` | Revokes the refresh family, clears cookies |
| GET | `/auth/me` | User and memberships |

### Organizations, members, workspaces
| Method | Path | Permission |
|---|---|---|
| GET, POST | `/orgs` | Authenticated (list own / create new) |
| GET, PATCH | `/orgs/current` | `org:read` / `org:update` (name, retention settings) |
| GET | `/orgs/current/members` | `members:read` |
| PATCH, DELETE | `/orgs/current/members/{user_id}` | `members:manage`; owner role changes only by owners; last owner protected |
| GET, POST | `/orgs/current/invitations` | `members:manage` |
| DELETE | `/orgs/current/invitations/{invitation_id}` | `members:manage` |
| POST | `/invitations/accept` | Authenticated user whose email matches |
| GET, POST | `/workspaces` | Visible workspaces / `workspace:create` |
| GET, PATCH, DELETE | `/workspaces/{workspace_id}` | WS `ws:read` / `ws:manage` |
| GET, POST | `/workspaces/{workspace_id}/members` | WS `ws:read` / `ws:manage` |
| PATCH, DELETE | `/workspaces/{workspace_id}/members/{user_id}` | WS `ws:manage` |

### Knowledge and ingestion
| Method | Path | Permission |
|---|---|---|
| GET, POST | `/workspaces/{workspace_id}/knowledge-bases` | WS `ws:read` / `kb:write` |
| GET, PATCH, DELETE | `/knowledge-bases/{kb_id}` | WS `ws:read` / `kb:write` (delete is soft) |
| POST | `/knowledge-bases/{kb_id}/restore` | `kb:write` |
| POST | `/knowledge-bases/{kb_id}/reindex` | `kb:write`; re-chunks and re-embeds every current version |
| GET | `/knowledge-bases/{kb_id}/documents` | `ws:read`; filters `q` (title/tag match), `status`; restricted documents hidden unless granted |
| POST | `/knowledge-bases/{kb_id}/documents` | `kb:write`; multipart `file`, optional `title`, `tags`, `restricted` |
| POST | `/knowledge-bases/{kb_id}/documents/import-url` | `kb:write`; SSRF-guarded fetch of an HTML/text URL |
| GET, PATCH, DELETE | `/documents/{document_id}` | visibility-checked / `kb:write` |
| POST | `/documents/{document_id}/reindex` | `kb:write` |
| GET | `/documents/{document_id}/download` | Original file (`?version_id=`, default current version) |
| GET | `/documents/{document_id}/chunks` | Chunk inspection |
| GET, PUT | `/documents/{document_id}/permissions` | `kb:write`; grants by user or workspace role |
| GET | `/documents/{document_id}/ingestion-jobs` | Job history |
| POST | `/ingestion-jobs/{job_id}/retry` | `kb:write`; failed jobs only |

### Retrieval
| Method | Path | Notes |
|---|---|---|
| POST | `/rag/search` | `{query, knowledge_base_ids, filters, options: {mode, top_k, rerank, query_rewrite, min_score}}`. KBs the caller cannot read are silently dropped |
| POST | `/rag/answer` | Same plus a generated, citation-validated answer (non-streaming) |

### Assistants, chat, agents, tools
| Method | Path | Permission |
|---|---|---|
| GET | `/models` | Allow-listed chat models |
| GET | `/tools/catalog` | Built-in tools plus enabled external tools, for the assistant editor |
| GET | `/assistants` | Visible assistants (`?workspace_id=`) |
| POST | `/workspaces/{workspace_id}/assistants` | WS `assistant:write`; KB ids must belong to the workspace |
| GET, PATCH, DELETE | `/assistants/{assistant_id}` | `assistant:use` / `assistant:write` |
| POST | `/assistants/{assistant_id}/conversations` | `assistant:use` |
| GET | `/conversations` | Own conversations |
| GET, PATCH, DELETE | `/conversations/{conversation_id}` | Owner only |
| POST | `/conversations/{conversation_id}/messages` | Owner; SSE response |
| GET | `/agent-runs` | Filter `status`, `assistant_id` |
| GET | `/agent-runs/{run_id}` | Detail with steps and approvals |
| GET | `/agent-runs/{run_id}/events` | SSE replay and follow; `?after=<event id>` |
| POST | `/agent-runs/{run_id}/approvals/{approval_id}` | WS `agent:approve`; `{approve: bool, reason?}` |
| POST | `/agent-runs/{run_id}/cancel` | Run owner or WS admin |
| GET | `/tools` | `integrations:manage` |
| POST | `/tools/http` | `integrations:manage`; created disabled; non-GET always requires approval |
| PATCH, DELETE | `/tools/{tool_id}` | `integrations:manage`; `enabled`, `requires_approval`, description |
| GET, POST | `/mcp-servers` | `integrations:manage`; secret encrypted at rest, never returned |
| PATCH, DELETE | `/mcp-servers/{server_id}` | `integrations:manage` |
| POST | `/mcp-servers/{server_id}/discover` | `integrations:manage`; upserts tools as **disabled** |

### Memory
| Method | Path | Notes |
|---|---|---|
| GET, POST | `/memory` | Own memories (RLS-enforced per user); GET is cursor-paginated |
| DELETE | `/memory` | Delete all own memories (optionally `?assistant_id=`) |
| DELETE | `/memory/{memory_id}` | Delete one |

### Evaluation
| Method | Path | Permission |
|---|---|---|
| GET, POST | `/evals/datasets` | `evals:read` / `evals:manage` |
| GET, DELETE | `/evals/datasets/{dataset_id}` | `evals:read` / `evals:manage` |
| GET, POST | `/evals/datasets/{dataset_id}/cases` | `evals:read` / `evals:manage` (bulk) |
| DELETE | `/evals/datasets/{dataset_id}/cases/{case_id}` | `evals:manage` |
| POST | `/evals/datasets/{dataset_id}/runs` | `evals:manage`; **202**, runs on a worker |
| GET | `/evals/runs` | `?dataset_id=`; cursor-paginated, newest first |
| GET | `/evals/runs/compare?base=&run=` | Metric deltas and regressions |
| GET | `/evals/runs/{run_id}` | Aggregate and per-case results |

### Usage, admin, audit
| Method | Path | Permission |
|---|---|---|
| GET | `/usage/summary?start=&end=` | `usage:read`; totals and breakdowns by operation, model, assistant, user, day |
| GET, PATCH | `/usage/quota` | `usage:read` / `quotas:manage` (owners) |
| GET | `/admin/overview` | `usage:read` |
| GET | `/admin/activity?days=` | `members:manage` |
| GET | `/audit-logs` | `audit:read`; filters `action` (prefix), `resource_type`, `actor_user_id`, `start`, `end`; cursor pagination |

### Billing (simulated Razorpay gateway, see [ADR-0012](adr/0012-billing-mock-razorpay.md))
| Method | Path | Permission |
|---|---|---|
| GET | `/billing/plans` | public (price list) |
| GET | `/billing/subscription` | `billing:read` (owner, admin); plan, status, period, meters, features |
| POST | `/billing/checkout` | `billing:manage` (owner); creates an order: `kind` new/upgrade/renewal, GST breakdown, proration credit |
| POST | `/billing/mock-razorpay/pay` | `billing:manage`; **test mode only**: stands in for the Checkout popup, returns `razorpay_payment_id/order_id/signature` (or a Razorpay-shaped error) and queues the signed webhook |
| POST | `/billing/checkout/verify` | `billing:manage`; verifies the HMAC signature, then fulfils (idempotent) |
| POST | `/billing/subscription/change` | `billing:manage`; schedules a downgrade for the period end |
| POST | `/billing/subscription/cancel`, `/billing/subscription/resume` | `billing:manage` |
| GET | `/billing/invoices`, `/billing/invoices/{id}` | `billing:read`; cursor pagination |
| POST | `/billing/webhooks/razorpay` | no user auth: `X-Razorpay-Signature` HMAC over the raw body, `X-Razorpay-Event-Id` for idempotency |
| GET | `/billing/platform/overview`, `/billing/platform/orgs` | platform admin only (404 for everyone else) |
| POST | `/billing/platform/orgs/{org_id}/assign-plan`, `/extend-trial`, `/simulate` | platform admin only; `simulate` (renew / fail / end_grace) works with the mock gateway only |

A plan that lacks a feature or capacity answers **402** `plan_upgrade_required` with `plan`,
`required_plan` and `feature`. The plan's per-period token cap answers 429 `plan_token_limit`.

## 4. Versioning and compatibility

The prefix carries the major version. Additive changes (new fields, endpoints, event types) are
non-breaking, and clients must ignore unknown SSE events and fields. Breaking changes would ship
under `/api/v2` alongside v1.

## References

* [FastAPI](https://fastapi.tiangolo.com/)
* [Pydantic](https://docs.pydantic.dev/latest/)
* [WHATWG: server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
* [sse-starlette](https://github.com/sysid/sse-starlette)
