# Implementation Roadmap

Phases run in order. A phase starts only when the previous phase meets its acceptance criteria.
Status and evidence for each phase are in [PROGRESS.md](PROGRESS.md).

```
P0 ─▶ P1 ─▶ P2 ─▶ P3 ─┬─▶ P4 ─▶ P5 ─▶ P6 ─▶ P7 ─┬─▶ P8 ─▶ P9
                       │                         └─▶ P10
                       └─▶ P12 (audit/quota base lands in P3)
P6, P7, P8 ─▶ P11 ─▶ P12 ─▶ P13
```

| Phase | Scope | Acceptance criteria |
|---|---|---|
| 0 Requirements | Repository, product requirements, assumptions, scope | Requirements reviewed against the spec |
| 1 Architecture | System, data, API, AI and security design; ADRs | All design docs present and consistent |
| 2 Foundation | Settings, logging, errors, async DB + Alembic, health, Celery, Next.js shell, Compose, CI | Stack starts healthy; readiness checks DB, Redis and S3; tests pass |
| 3 Auth & tenancy | Users, refresh rotation, orgs, memberships, invitations, workspaces, RBAC, RLS, audit, rate limiting | Rotation/reuse tests; cross-tenant 404 at the API **and** 0 rows at the RLS level; role matrix tests |
| 4 Knowledge | KBs, S3 storage, upload validation, versions, dedupe, soft delete, document permissions | Valid uploads stored; invalid type/size rejected; restricted docs hidden |
| 5 Ingestion | Parsers (PDF, DOCX, TXT, MD, CSV, HTML, JSON), chunkers, embeddings, job retries, reindex | Fixture corpus reaches `ready` with page/section metadata; idempotent reruns; failure → retry |
| 6 RAG | Semantic, keyword, RRF hybrid, filters, query rewrite, rerank, context building, citations | hit@5 ≥ 0.8 on fixtures; citations validated; tenant/restriction filters tested |
| 7 Assistants & chat | Assistant config, conversations, SSE streaming, citation UI | Upload → ready → assistant → streamed answer with clickable citation |
| 8 Agents | Agents SDK runtime, tools, guardrails, limits, approvals + resume, run UI | Tool path, guardrail trip, max_turns, timeout, approve/reject, cross-tenant denial |
| 9 MCP | Server registry, encrypted auth, SSRF guard, discovery, enable + assign, logging | Discover → disabled by default → enable + assign → call logged; unassigned never exposed |
| 10 Memory | History window + rolling summary, long-term memory, retention purges | Summary over budget; owner-only retrieval; purges delete expired rows |
| 11 Observability & eval | Usage records, retrieval logs, metrics, eval datasets/runs, CI gate | Stored metrics; gate fails on regression; usage totals match calls |
| 12 Admin & analytics | Quotas, usage aggregation, audit viewer, activity, dashboards | Quota exceeded → 429; dashboards show real aggregates; mutations audited |
| 13 Hardening | Authz sweep, upload fuzzing, query plans, perf script, failure recovery, prod profile, docs | All suites green; perf numbers documented; prod profile validated locally |

## After v1 (not started)

Ordered by expected value:

1. **Live model validation.** Run `tests/live` and the eval gate with a real key. Tune the
   chunking and rerank defaults with real embeddings.
2. **Model-based guardrail.** Replace or augment the heuristic injection classifier with a fast-model
   classifier behind the same hook.
3. **Agent handoffs.** Add a specialist compare/extract agent where single-agent tool use is not
   enough.
4. **SSO (OIDC/SAML)** issuing the same access and refresh tokens.
5. **Connectors.** Google Drive, Confluence and SharePoint behind the source abstraction, with
   scheduled sync.
6. **OCR** for scanned PDFs through the parser registry.
7. **Multi-process metrics.** Prometheus multiprocess mode, so `/metrics` aggregates across uvicorn
   workers.
8. **Scale-out.** Read replicas for analytics, partitioned `usage_records` and `audit_logs`, and
   per-queue worker autoscaling.
9. **Kubernetes manifests / Helm chart** to replace the single-host Compose production profile.
