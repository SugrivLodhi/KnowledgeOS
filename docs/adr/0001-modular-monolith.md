# 0001. Modular monolith with enforced module boundaries

* Status: Accepted
* Date: 2026-12-25

## Context
KnowledgeOS has about fifteen domains: auth, orgs, knowledge, ingestion, RAG, assistants, chat,
agents, tools, MCP, memory, observability, evals, admin and audit. They share one tenant model and
one transactional database. The team is small, so operating many services would cost more than it
returns, and many domains have to commit in the same transaction (for example, a message, its usage
record and its audit entry).

## Decision
* One deployable API (`apps/api`) plus Celery workers running the same code.
* Each domain lives in `app/modules/<domain>/` with `models`, `schemas`, `repository`, `service`,
  `router` and, where needed, `jobs`.
* Modules use each other through services only. `import-linter` contracts run in CI and enforce:
  * the layering `modules → providers → core`;
  * that `core` imports no modules.

## Alternatives considered
* **Microservices**: independent scaling, but distributed transactions, per-service tenancy
  plumbing, and far more operations work for no current benefit.
* **Unstructured monolith**: fastest to start, but boundaries erode and any later extraction becomes
  a rewrite.

## Consequences
* Everything ships and tests as one unit, and cross-domain writes stay ACID.
* Workers scale independently through Celery queues (`ingestion`, `agents`, `evals`, `default`).
* A hot domain (for example ingestion) can later move into its own service along its service
  interface.

## References

* [Martin Fowler, *MonolithFirst*](https://martinfowler.com/bliki/MonolithFirst.html)
* [import-linter (module boundary contracts)](https://import-linter.readthedocs.io/)
