# Product requirements

## 1. Product

KnowledgeOS is a generic, domain-agnostic platform on which an organization builds AI assistants
and agents grounded in its own documents. One deployment serves many organizations (tenants).
Inside a tenant, **workspaces** group **knowledge bases** (collections of **documents**) and
**assistants** that answer from them.

Assistants have two modes:

* **Chat (RAG).** Every answer is generated from retrieved passages and cites them. The user can
  open each cited passage.
* **Agent.** The assistant plans and calls tools: platform tools, admin-approved HTTP endpoints
  and admin-approved MCP tools. Guardrails, turn and time limits, and human approval apply to
  sensitive actions.

Everything is metered (tokens, cost, latency), quota-limited, audited and measurable through
evaluation datasets. Domain behavior comes only from configuration (instructions, knowledge, tools).

### Personas

| Persona | Needs |
|---|---|
| Organization owner | Create the tenant, invite people, set roles, quotas and retention, see usage and cost |
| Org admin | Manage members, workspaces, integrations (MCP/HTTP tools), audit and usage, without changing quotas |
| Workspace editor | Curate knowledge bases and documents, configure assistants, approve agent actions |
| Member / viewer | Chat with assistants they can access; viewers never write |
| Platform operator | Deploy, configure models and secrets, monitor health, back up data |

## 2. Functional requirements

| Module | Requirements (v1) |
|---|---|
| **A. Auth & organizations** | Email/password registration and login; short-lived access tokens with rotating refresh tokens and reuse detection; organizations with owner/admin/member/viewer roles; invitations by link (email-bound); multiple organizations per user with a switcher; workspaces with admin/editor/viewer membership |
| **B. Knowledge** | Knowledge bases with chunking configuration; upload PDF, DOCX, TXT, MD, CSV, HTML, JSON (≤ 50 MB); URL import; versioning on re-upload, duplicate detection by SHA-256; tags and metadata; restricted documents visible only to granted users/roles; soft delete with restore window and automatic purge |
| **C. Ingestion** | Asynchronous parse → normalize → chunk (heading-aware or recursive, token sized with overlap) → embed; page numbers and section paths preserved; idempotent, retried with backoff; status and per-job history in the UI; manual retry and re-index |
| **D. Retrieval (RAG)** | Semantic, keyword and hybrid (RRF) search; metadata filters; authorization filters applied before ranking; optional query rewrite and LLM reranking; token-budgeted context with per-document diversity; answers with validated `[n]` citations; a debug search endpoint and UI playground |
| **E. Assistants & chat** | Assistant CRUD (instructions, model from an allowlist, temperature, knowledge bases, tools, memory, visibility); conversations with streamed answers; citation chips with a source drawer; conversation history, rename, delete |
| **F. Agents** | OpenAI Agents SDK runtime; built-in tools (knowledge search, document search, summarize, compare, structured extraction, remember); admin-defined HTTP tools; guardrails (prompt-injection screen, system-prompt-leak check); max turns and timeout; human approval with pause/resume; full step trace; cancel |
| **G. MCP** | Register streamable-HTTP MCP servers with encrypted credentials; discover tools; discovered tools are **disabled by default**; enable per tool, assign per assistant, optional approval; SSRF protection; every call logged |
| **H. Memory** | Token-budgeted conversation history plus rolling summary; long-term user memory (explicit UI or the `remember` tool, only when enabled on the assistant), recalled by similarity for that user only; view and delete; retention settings |
| **I. Observability & evaluation** | Usage record per model/embedding call (tokens, estimated cost, latency, success); retrieval logs; Prometheus metrics; evaluation datasets, runs and per-case results (hit@k, MRR, citation validity/correctness, faithfulness via LLM judge, answer F1, agent success); run comparison; CLI regression gate for CI |
| **J. Admin & analytics** | Monthly token quota, requests-per-minute and storage quotas with 429 on breach; usage dashboards by operation/model/assistant/user/day; user activity; org overview (documents, latency percentiles, failures, pending approvals); filterable audit log |

## 3. Non-functional requirements

| Area | Requirement | How it is met |
|---|---|---|
| Tenant isolation | No tenant can read or change another tenant's data, even through a bug in one layer | Application scoping **and** Postgres row-level security under a non-owner role; authorization sweep test over every route |
| Security | OWASP-aligned; secrets never in code or logs; uploads and retrieved text are untrusted | See [SECURITY.md](SECURITY.md) |
| Latency | p95 < 300 ms for API calls excluding model time; first streamed token ≈ model latency + retrieval | Measured in [PERFORMANCE.md](PERFORMANCE.md) |
| Reliability | Ingestion idempotent and retried; worker loss recovered automatically | `acks_late`, bounded broker visibility timeout, `recover_stalled` sweep |
| Scalability | Stateless API and workers scale horizontally; Postgres is the single source of truth | Redis Streams for run events, Celery queues per workload |
| Operability | 12-factor configuration, structured JSON logs with request ids, health and readiness probes, metrics | `app/core/config.py`, `/api/v1/health/*`, `/metrics` |
| Quality | ≥ 80 % backend coverage; regression gate on retrieval quality | CI `--cov-fail-under=80`, `python -m app.evals` |
| Accessibility | Keyboard-navigable UI, labelled controls, charts with table views, light/dark themes | Radix primitives, WCAG-minded components |
| Portability | Any S3-compatible store, any OpenAI-compatible endpoint, models configurable | Settings + adapters; no hard-coded model names in logic |

## 4. Out of scope for v1

SSO/SAML/OIDC login, live payment processing (billing was added later in **test mode only**, with a simulated Razorpay gateway: [ADR-0012](adr/0012-billing-mock-razorpay.md)), OCR for scanned PDFs (a parser can be added through the
registry), source connectors beyond upload and URL import (Google Drive, Confluence, …), real-time
co-editing, Kubernetes manifests, and per-tenant encryption keys.

## 5. Assumptions

* One region, one Postgres primary; Redis and object storage are reachable from API and workers.
* Model names change frequently, so they are configuration (`MODEL_CHAT_DEFAULT`, `MODEL_FAST`,
  `MODEL_EMBEDDING`, `ALLOWED_CHAT_MODELS`), not code.
* Embedding dimension is fixed per deployment (default 1536). Changing the model requires a re-index.
* Cost figures are **estimates** from a configurable pricing table (`MODEL_PRICING_JSON`); unknown
  models are recorded with cost 0 and flagged as unpriced.
* The first registered user of an organization is its owner; the platform has no global super-admin UI.
