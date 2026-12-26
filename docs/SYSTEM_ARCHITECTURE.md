# System architecture

KnowledgeOS is a **modular monolith**: one FastAPI codebase deployed as API processes and Celery
worker processes, plus a Next.js frontend. Domain modules talk to each other only through service
functions, and import-linter enforces the boundaries in CI. See [ADR-0001](adr/0001-modular-monolith.md).

## 1. Components

```mermaid
flowchart LR
  B[Browser] -->|HTTPS| P[Caddy<br/>TLS, HSTS<br/>prod only]
  P --> W[Next.js web<br/>apps/web]
  W -->|/api/* rewrite<br/>same-origin cookies| A[FastAPI API<br/>apps/api]
  A --> PG[(PostgreSQL 16<br/>pgvector · RLS)]
  A --> R[(Redis<br/>broker · rate limits<br/>run event streams)]
  A --> S3[(S3-compatible<br/>object storage)]
  A -->|enqueue after commit| R
  R --> C[Celery workers<br/>ingestion · agents · evals · default]
  BT[Celery beat] --> R
  C --> PG
  C --> S3
  A --> LLM[[OpenAI APIs<br/>Responses · Embeddings]]
  C --> LLM
  C -->|streamable HTTP| MCP[[MCP servers<br/>e.g. apps/mcp-utilities]]
  C -->|allow-listed| HTTP[[HTTP tools]]
```

| Component | Responsibility | Scaling |
|---|---|---|
| **web** (Next.js standalone) | UI; proxies `/api/*` to the API so the refresh cookie is first-party and no CORS is needed | Stateless; N replicas |
| **api** (uvicorn) | REST + SSE, auth, authorization, synchronous RAG chat streaming, enqueueing jobs | Stateless; N replicas × `API_WORKERS` |
| **worker** (Celery) | Ingestion, agent runs (start and resume), evaluation runs, summaries, maintenance | Horizontal; queues `ingestion`, `agents`, `evals`, `default` can be split across pools |
| **beat** | Schedules retention purge (daily), soft-delete purge (hourly), stalled-job recovery (every 5 min) | Exactly one instance |
| **postgres** | System of record: tenants, documents, chunks + vectors, conversations, runs, usage, audit | Vertical; read replicas possible for analytics |
| **redis** | Celery broker/results, sliding-window rate limits, agent run event streams (Redis Streams) | Single instance; AOF persistence in production |
| **object storage** | Original uploaded files under `{org}/{kb}/{doc}/{version}` | Managed S3 in production; SeaweedFS locally |
| **mcp-utilities** | Example MCP server (time, unit conversion, safe calculator) | Optional (`examples` profile in production) |

## 2. Backend structure

```
app/
  core/        config · db (engines, tenant context, system session) · security (JWT, Argon2)
               errors (RFC 7807) · jobs (@job registry, enqueue-after-commit) · ratelimit
               ssrf · crypto (Fernet) · storage (S3) · sse · logging · pagination · permissions
  providers/   base protocols · openai/adapter · fake/provider · registry · pricing
  modules/<domain>/  models · schemas · service · router (· deps, events, runtime, …)
  worker/      celery_app (queues, beat) · tasks (thin wrappers over @job handlers)
```

**Rules** (checked by `lint-imports`):

1. `app.core` never imports domain modules (one documented exception: the model registry used by Alembic).
2. Only `app.providers.openai` and `app.modules.agents` import the OpenAI SDK.
3. Routers call services; services own transactions and authorization checks.

## 3. Key flows

### 3.1 Authenticated request

```mermaid
sequenceDiagram
  participant B as Browser
  participant W as web
  participant A as api
  participant DB as Postgres
  B->>W: fetch /api/v1/... (Bearer access token, X-Org-Id)
  W->>A: proxy
  A->>A: verify JWT · rate limit (Redis) · load membership → TenantCtx
  A->>DB: BEGIN; set_config('app.current_org_id', org) ; set_config('app.current_user_id', user)
  A->>DB: queries (filtered by service code AND by RLS policies)
  A-->>B: JSON or SSE
  Note over B,A: 401 → single-flight POST /auth/refresh (httpOnly cookie + CSRF header) → retry once
```

### 3.2 Upload and ingestion

1. `POST /knowledge-bases/{id}/documents`: validate (extension allowlist, size, magic bytes,
   zip-bomb guard, filename sanitization), check the storage quota, compute SHA-256, and dedupe
   within the KB. A re-upload with the same file name creates a new version.
2. Store the original in S3, insert the `document_versions` and `ingestion_jobs` rows, and enqueue
   `ingestion.process_version` **after commit**.
3. The worker claims the job (row lock), parses into blocks with page and section metadata,
   normalizes, chunks by tokens, embeds in batches (metered), replaces the version's chunks and
   marks the version `ready`. Transient errors retry with exponential backoff (3 attempts).
   Parse errors fail permanently with a readable message.

### 3.3 Chat turn (RAG mode), streamed in the API process

`POST /conversations/{id}/messages` →

1. Persist the user message.
2. Build history (token budget plus rolling summary).
3. Recall memory if the assistant has it enabled.
4. Retrieve: optional rewrite → hybrid search with authorization filters → optional rerank.
5. Build the context within a token budget.
6. Stream the generation.
7. Validate citations and persist the assistant message with its citations.
8. Record usage, log the retrieval, and enqueue a summary if needed.

SSE events: `retrieval` → `delta`… → `citations` → `usage` → `done` (or `error`).

### 3.4 Agent run (agent mode), executed on a worker

```mermaid
sequenceDiagram
  participant B as Browser
  participant A as api
  participant R as Redis Stream run:{id}
  participant C as worker
  B->>A: POST /conversations/{id}/messages
  A->>A: create agent_run (queued) · enqueue agents.execute_run
  A-->>B: SSE: run, then relays the run's stream
  C->>R: status · model · tool_call · tool_result …
  alt tool needs approval
    C->>A: persist RunState + approval_requests · status awaiting_approval
    C->>R: approval_required (terminal for this stream segment)
    B->>A: POST /agent-runs/{id}/approvals/{approval}
    A->>A: when all decided → status queued · enqueue resume
    B->>A: GET /agent-runs/{id}/events?after=<pause event id>
    C->>R: … done
  else
    C->>R: citations · done
  end
```

Every event carries its Redis Stream id as the SSE `id`, so clients resume exactly where they left off.

### 3.5 Background jobs

`@job("name")` registers an async handler. `enqueue(session, name, …)` dispatches **after the
transaction commits**, so a worker never sees uncommitted rows. With `JOBS_MODE=inline` (tests,
CLI) handlers run in-process; otherwise they become Celery tasks with `acks_late`,
`reject_on_worker_lost` and `prefetch_multiplier=1`. See [ADR-0004](adr/0004-background-jobs-celery.md).

Failure recovery has three layers:

| Failure | Recovery |
|---|---|
| Worker process killed mid-task | Broker redelivers the unacked task after `WORKER_VISIBILITY_TIMEOUT_SECONDS` (default 1800 s). The ingestion claim reclaims jobs whose `started_at` is older than `STALE_JOB_SECONDS` |
| Message lost (Redis restarted without persistence) | `maintenance.recover_stalled` re-dispatches ingestion jobs and agent runs that have been `queued` longer than `STALE_JOB_SECONDS` |
| Agent/eval run orphaned while `running` | `recover_stalled` marks it failed with a clear error and publishes a terminal `error` event so clients stop waiting |
| Ingestion lost repeatedly | After `MAX_ATTEMPTS` (3) the job and document are marked failed: "Worker lost during processing too many times" |

## 4. Cross-cutting concerns

* **Configuration:** `pydantic-settings` reads environment variables and `.env`. A production guard
  refuses to start with development secrets, insecure cookies, default credentials or http CORS
  origins.
* **Logging:** structlog JSON with `request_id`, `org_id` and `user_id` context. Secrets and tokens
  are never logged, and a redaction processor masks known sensitive keys.
* **Metrics:** Prometheus at `api:8000/metrics` (request latency and status, LLM calls and tokens,
  ingestion job outcomes). It is not routed through the public proxy.
* **Errors:** a central handler maps domain errors to RFC 7807 bodies with a stable `code` and the
  `request_id`.
* **Time:** every timestamp is UTC (`timestamptz`).

## 5. Frontend architecture

* App Router with route groups `(auth)` and `(app)`. `(app)` pages sit behind one client gate that
  bootstraps the session (refresh cookie → access token in memory) and redirects to
  `/login?next=` when that fails.
* `cacheComponents` is on: previously visited routes stay mounted but hidden (React Activity).
  Tests therefore use role-based locators, which ignore hidden elements.
* Data: TanStack Query with keys prefixed by organization id, so switching tenants never shows
  cached data from another tenant. Mutations toast errors centrally.
* Streaming: a small SSE parser over `fetch` (POST bodies and auth headers, which `EventSource`
  cannot send) drives a reducer for chat and agent turns.
* Types: generated from the API's OpenAPI schema (`npm run gen:api`).

## References

* [FastAPI](https://fastapi.tiangolo.com/)
* [SQLAlchemy asyncio](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
* [Celery](https://docs.celeryq.dev/en/stable/)
* [pgvector](https://github.com/pgvector/pgvector)
* [Next.js](https://nextjs.org/docs)
* [TanStack Query](https://tanstack.com/query/latest)
* [shadcn/ui (component pattern used in `src/components/ui`)](https://ui.shadcn.com/)
* [Docker Compose](https://docs.docker.com/compose/)
* [Martin Fowler, *MonolithFirst*](https://martinfowler.com/bliki/MonolithFirst.html)
