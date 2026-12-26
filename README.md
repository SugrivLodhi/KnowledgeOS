# KnowledgeOS

A multi-tenant platform for building AI assistants and agents on top of your own documents.
Organizations upload knowledge, configure assistants (chat with citations, or tool-using agents with
human approval), connect external tools over MCP, and get metering, quotas, audit logs and
quality evaluation out of the box. Domain behavior (HR, support, research, …) comes entirely from
configuration: instructions, knowledge bases and tools. Nothing domain-specific is coded into the core.

| | |
|---|---|
| **Backend** | FastAPI · Pydantic v2 · SQLAlchemy 2 (async) · Alembic · PostgreSQL 16 + pgvector · Redis · Celery · S3-compatible storage |
| **AI** | OpenAI Responses API, Embeddings API, OpenAI Agents SDK, MCP (streamable HTTP), all behind provider adapters |
| **Frontend** | Next.js 16 (App Router) · React 19 · TypeScript · Tailwind CSS 4 · Radix primitives · TanStack Query · React Hook Form + Zod · Recharts |
| **Ops** | Docker Compose (dev and production profile) · GitHub Actions · Prometheus metrics · structured JSON logs |

## Quick start (local, no API key needed)

Prerequisites: Docker, Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 24.

```bash
cp .env.example .env          # optional: add OPENAI_API_KEY for real models
docker compose up -d --build  # postgres, redis, s3, migrate, api, worker, beat, web, mcp-utilities
open http://127.0.0.1:3000    # register; the first user becomes the organization owner
```

Without `OPENAI_API_KEY` the platform runs on a deterministic **fake provider**. Retrieval,
citations, agent tool calls, approvals and evaluation all work, but answers are templated. Set the
key (and `AI_PROVIDER=openai` or leave `auto`) to use real models.

> Settings in `.env` (models, guardrail, RAG, quotas) reach the containers through `env_file`;
> recreate them after editing it: `docker compose up -d`.

> **Windows / Git Bash:** run `docker compose build` from PowerShell; Git Bash path conversion
> breaks BuildKit's Dockerfile access. Use `127.0.0.1` rather than `localhost` in URLs; IPv6
> fallback adds about 2 s per connection on Windows.

### Day-to-day commands

```bash
make help        # everything below, plus more
make infra       # only postgres / redis / s3 for host development
make api         # FastAPI with reload on :8000      make worker   # Celery worker
make test-api    # migrations + pytest (unit, integration, AI with mocked models)
make lint-api    # ruff, ruff format --check, mypy, import-linter contracts
make test-web    # eslint, tsc, vitest, next build
make e2e         # Playwright journey against the running stack
make eval        # retrieval/answer regression gate (exit 1 on threshold failure)
make smoke       # API end-to-end smoke test against the running stack
```

Web app in dev mode: `cd apps/web && npm install && npm run dev`. It proxies `/api` to
`http://127.0.0.1:8000`.

## Repository layout

```
apps/
  api/                FastAPI app, Celery worker, Alembic migrations, tests, eval datasets
    app/core/         config, db + RLS context, auth/security, errors, jobs, rate limits, SSRF guard
    app/providers/    LLM/embedding provider protocols, OpenAI adapter, fake provider, pricing
    app/modules/      domain modules: auth, orgs, workspaces, knowledge, ingestion, rag, assistants,
                      chat, agents, tools, mcp, memory, observability, evals, admin, audit
    app/evals/        `python -m app.evals` regression CLI
  web/                Next.js frontend (src/app routes, src/features, src/components, e2e/)
  mcp-utilities/      bundled safe example MCP server (time, unit conversion, calculator)
infra/                Postgres init, SeaweedFS config, Caddy (production TLS)
scripts/              smoke.py (end-to-end API check), perf.py (latency + query plans)
docs/                 architecture, design, security, deployment, testing, progress, ADRs
docker-compose.yml        development stack
docker-compose.prod.yml   production profile (required secrets, TLS proxy, no exposed datastores)
```

## Documentation

| Document | What it covers |
|---|---|
| [Product requirements](docs/PRODUCT_REQUIREMENTS.md) | Scope, functional and non-functional requirements, assumptions |
| [System architecture](docs/SYSTEM_ARCHITECTURE.md) | Components, request and job flows, module boundaries |
| [Database design](docs/DATABASE_DESIGN.md) | Schema, ER diagram, indexes, RLS, retention |
| [API design](docs/API_DESIGN.md) | Conventions, auth, errors, pagination, streaming, endpoint catalog |
| [AI architecture](docs/AI_ARCHITECTURE.md) | Providers, RAG pipeline, agents, MCP, memory, evaluation |
| [Security](docs/SECURITY.md) | Threat model, tenant isolation, prompt-injection defenses, controls |
| [Deployment](docs/DEPLOYMENT.md) | Configuration, production profile, operations, backups, scaling |
| [Testing strategy](docs/TESTING_STRATEGY.md) | Test layers, fakes, CI gates, how to run |
| [Manual testing](docs/MANUAL_TESTING.md) | Step-by-step manual end-to-end checklist for every feature |
| [Interview guide](docs/INTERVIEW.md) | How to explain the project: problem, architecture, decisions, results, Q&A |
| [Performance](docs/PERFORMANCE.md) | Measured latency/throughput and query plans |
| [Implementation roadmap](docs/IMPLEMENTATION_ROADMAP.md) | Phases 0–13 and what comes next |
| [Progress](docs/PROGRESS.md) | Status per phase, verification evidence, known gaps |
| [ADRs](docs/adr/) | Architecture decision records |

API reference: `http://127.0.0.1:8000/api/docs` (OpenAPI at `/api/v1/openapi.json`).

## Status

All phases 0–13 are implemented and verified locally. See [PROGRESS.md](docs/PROGRESS.md) for
evidence and for the items that could not be verified in this environment (notably live OpenAI
calls, because no API key was available).
