# Architecture Decision Records

Each record captures one significant decision: the context, the choice, the alternatives and the
consequences. Records are immutable once accepted. To change a decision, write a new ADR that
supersedes the old one. Use [template.md](template.md).

| # | Decision | Status |
|---|---|---|
| [0001](0001-modular-monolith.md) | Modular monolith with enforced module boundaries | Accepted |
| [0002](0002-fastapi-async-sqlalchemy.md) | FastAPI + async SQLAlchemy 2 + Alembic | Accepted |
| [0003](0003-pgvector-hnsw.md) | pgvector with HNSW in Postgres (no separate vector DB) | Accepted |
| [0004](0004-background-jobs-celery.md) | Celery + Redis for background jobs | Accepted |
| [0005](0005-tenant-isolation-rls.md) | Tenant isolation: app scoping + Postgres RLS | Accepted |
| [0006](0006-auth-jwt-refresh.md) | Short-lived JWT + rotating refresh cookie | Accepted |
| [0007](0007-provider-abstraction.md) | Provider abstraction with a deterministic fake | Accepted |
| [0008](0008-agents-sdk-scope.md) | Scope of the OpenAI Agents SDK | Accepted |
| [0009](0009-sse-streaming.md) | SSE with resumable Redis streams | Accepted |
| [0010](0010-mcp-tool-exposure.md) | MCP tools disabled by default, assigned per assistant | Accepted |
| [0011](0011-implementation-deviations.md) | Deviations from the original plan | Accepted |
| [0012](0012-billing-mock-razorpay.md) | Subscription billing with a simulated Razorpay gateway | Accepted |
