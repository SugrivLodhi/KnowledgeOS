# 0002. FastAPI + async SQLAlchemy 2 + Alembic

* Status: Accepted
* Date: 2026-12-25

## Context
The API is I/O-bound: it spends its time on Postgres, Redis, S3, LLM streaming and MCP calls. We
need typed request and response contracts, an OpenAPI schema for frontend types, streaming
responses and mature migrations.

## Decision
* FastAPI with Pydantic v2 schemas.
* SQLAlchemy 2 async ORM on asyncpg, with Alembic migrations.
* Two database roles: migrations run as the owner `knowledgeos`, the API runs as
  `knowledgeos_app` (see ADR-0005).
* Workers reuse the same async services inside `asyncio.run`, with a per-process engine.

## Alternatives considered
* **Django + DRF**: a batteries-included admin, but sync-first, weaker streaming and a heavier ORM
  coupling.
* **Sync SQLAlchemy on threads**: simpler, but thread pools limit concurrent SSE streams.

## Consequences
* Strong typing end to end: mypy (`check_untyped_defs`) over `app/`, and OpenAPI drives the TS client.
* Async code must avoid blocking calls. Parsing PDF and DOCX is CPU-bound and runs in workers,
  never on the request path.
* FastAPI 0.168 includes routers lazily, so tooling enumerates routes through `app.openapi()`.

## References

* [FastAPI documentation](https://fastapi.tiangolo.com/)
* [SQLAlchemy 2.0: asyncio extension](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
* [Alembic documentation](https://alembic.sqlalchemy.org/)
* [Pydantic documentation](https://docs.pydantic.dev/latest/)
* [asyncpg documentation](https://magicstack.github.io/asyncpg/current/)
