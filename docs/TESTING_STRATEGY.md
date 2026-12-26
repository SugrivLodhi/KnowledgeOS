# Testing Strategy

## Principles

1. **No real model calls in the default suite.** `AI_PROVIDER=fake` provides deterministic
   embeddings (hashed bag-of-words, 1536 dims) and template answers that cite sources. Agent tests
   use a scripted SDK `Model`, so tool calls, guardrails, approvals and limits are tested exactly.
   Real-API tests live in `tests/live/`, are marked `openai`, are deselected by default
   (`addopts = -m 'not openai'`), and skip unless `LIVE_OPENAI_API_KEY` is set.
2. **Real infrastructure for integration tests.** They use Postgres + pgvector (with RLS active
   through the non-owner `knowledgeos_app` role), Redis and S3 from Docker Compose. Nothing is
   mocked at the database level, so tenant isolation is tested in the database itself.
3. **The whole HTTP stack.** Integration tests call the ASGI app through `httpx.AsyncClient` with
   the real auth, CSRF, org header, rate-limit and error-handler middleware.
4. **Jobs run inline.** `JOBS_MODE=inline` runs `@job` handlers after commit in the same process,
   the same dispatch path Celery uses. `drain_inline_jobs()` waits for them. The autouse cleanup
   fixture drains jobs before it `TRUNCATE`s, so a job still writing can never deadlock with the
   cleanup.

## Layers

| Layer | Location | What it covers |
|---|---|---|
| Unit (backend) | `apps/api/tests/unit/` | Parsers and chunkers per format, permission matrix, SSRF classifier (IPv4/IPv6/mapped/CGNAT/DNS), OpenAI adapter against a mocked HTTP transport (request shape, error translation without key leakage, refusals, streaming, embedding order) |
| Integration | `apps/api/tests/integration/` | Auth (rotation, reuse detection, CSRF), tenancy + RLS at the raw-SQL level, KB/document/ingestion lifecycle, assistants + SSE chat, MCP against the bundled server, admin/quotas/audit, maintenance jobs, failure recovery, **authz sweep**, **upload hardening** |
| AI behaviour | `apps/api/tests/ai/` | RAG (hybrid/RRF incl. concurrent-branch equivalence and cancellation, HNSW strategy vs exact on the eval set, index use, size/filter gating and exact fallback, filters, restrictions, citations, injection fixtures), layered input guardrail (pattern + simulated classifier verdicts, fail-open/closed), agents (tool paths, guardrails, `max_turns`, timeout, approval → approve/reject, cross-tenant denial), evaluation metrics |
| Live (opt-in) | `apps/api/tests/live/` | Real Responses API generation, structured output, streaming, embeddings |
| Frontend unit | `apps/web/src/**/*.test.ts(x)` | SSE parser, API client (headers, single-flight refresh, error mapping), auth helpers (`safeNext` open-redirect guard), chat event reducer + citation rendering (RTL), upload validation, eval parsing, chart day-filling |
| End-to-end | `apps/web/e2e/platform.spec.ts` | Playwright against the Compose stack: register → KB upload to ready → client-side file rejection → cited chat with source drawer → agent tool approval → MCP discovery/enable → admin chart + audit filter |
| Smoke | `scripts/smoke.py` | Single-script API journey, usable against dev or prod (`--insecure` for local TLS) |
| Eval gate | `apps/api/evals/` | 20 retrieval/answer cases over a 7-document corpus. Thresholds: hit@5 ≥ 0.8, MRR ≥ 0.6, citation validity ≥ 0.95. Exits non-zero on regression |
| Performance | `scripts/perf.py` | Seeding, EXPLAIN ANALYZE, latency percentiles (see [PERFORMANCE.md](PERFORMANCE.md)) |

### Security-focused suites

* **`test_authz_sweep.py`** enumerates every route from the OpenAPI schema, so new routes are
  covered automatically:
  * Every non-public route must return 401 without a token and with a forged one.
  * A second tenant seeds every resource type. Every id-bearing route and method is then called
    with the foreign ids and must return 404 (never 403, which would leak existence).
  * Foreign ids placed in request bodies, such as KB ids on assistants or tool ids, must be rejected.
* **`test_upload_hardening.py`**:
  * Random-byte fuzzing for each allowed extension.
  * Disguised executables, double extensions and over-deep JSON.
  * Zip bombs, plain ZIPs posing as DOCX, and billion-laughs XML inside DOCX.
  * Corrupt PDFs, which must end as `failed`, never as a 500.
  * Filename sanitization.
  * HTML `<script>` stripping.
* **`test_recovery.py`**: a stalled ingestion job is reclaimed and completes. A job past
  `MAX_ATTEMPTS` is failed. Orphaned agent runs fail with an error event that resumed SSE readers
  see. Queued runs are re-dispatched. Over-long eval runs fail.

## Running

```bash
make infra                     # postgres, redis, s3
make test-api                  # migrates knowledgeos_test, runs pytest with coverage
make lint-api                  # ruff, ruff format --check, mypy, import-linter
make test-web                  # eslint, tsc, vitest, next build
make up && make e2e            # Playwright against the full stack
make eval                      # regression gate
LIVE_OPENAI_API_KEY=sk-... uv run pytest -m openai tests/live   # opt-in, costs money
```

Run only **one** backend pytest process at a time against the test database. The suite shares
`knowledgeos_test` and Redis db 15, and two concurrent runs truncate each other's data.

On Windows, start Vitest from a path with an upper-case drive letter (`C:\...`). Vitest resolves
`vitest` twice when the shell's working directory is `c:\...`, and every suite then fails with
"failed to find the current suite". This is an environment quirk, not a test failure.

## CI

`.github/workflows/ci.yml` has four jobs:

* **api**: lint, type check, import contracts, migrations including a downgrade/upgrade round
  trip, pytest with `--cov-fail-under=80`, eval gate.
* **web**: lint, typecheck, vitest, build.
* **e2e**: Compose stack, smoke, Playwright, with logs uploaded on failure.
* **secrets**: gitleaks over the full history.

## Current status

See [PROGRESS.md](PROGRESS.md) for the latest counts and coverage.

## References

* [pytest](https://docs.pytest.org/)
* [Vitest](https://vitest.dev/)
* [Playwright](https://playwright.dev/)
* [OpenAI Agents SDK (models and testing with a custom model provider)](https://openai.github.io/openai-agents-python/)
