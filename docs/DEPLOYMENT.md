# Deployment and operations

## 1. Artifacts

| Image | Built from | Runs as |
|---|---|---|
| `knowledgeos-api:<tag>` | `apps/api/Dockerfile`: multi-stage uv build on Python 3.12-slim, `uv sync --frozen --no-dev`, tiktoken cache pre-fetched, uid 10001 | `migrate` (`alembic upgrade head`), `api` (uvicorn), `worker` (Celery), `beat` (Celery beat): one image, four commands |
| `knowledgeos-web` | `apps/web/Dockerfile`: Next.js standalone on Node 24-alpine, uid 10001, health check | `web` |
| `mcp-utilities` | `apps/mcp-utilities/Dockerfile` | optional example MCP server |

`API_INTERNAL_URL` is a **build argument** of the web image, because Next.js resolves rewrites at
build time in standalone output. The default is `http://api:8000`.

## 2. Configuration

All settings are environment variables. `.env.example` lists each one with its default; the most
important are:

| Group | Variables |
|---|---|
| Runtime | `ENVIRONMENT` (`development`/`test`/`production`), `LOG_LEVEL`, `LOG_JSON` |
| Database | `DATABASE_URL` (runtime role `knowledgeos_app`, **must not own tables**), `ADMIN_DATABASE_URL` (owner role for migrations and maintenance), `DB_POOL_SIZE`, `DB_STATEMENT_TIMEOUT_MS` |
| Redis | `REDIS_URL` |
| Object storage | `S3_ENDPOINT_URL` (empty for AWS), `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET`, `S3_REGION` |
| Security | `JWT_SECRET` (≥ 32 chars), `ENCRYPTION_KEY` (Fernet), `COOKIE_SECURE`, `COOKIE_DOMAIN`, `CORS_ORIGINS` |
| AI | `AI_PROVIDER` (`auto`/`openai`/`fake`), `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `MODEL_CHAT_DEFAULT`, `MODEL_FAST`, `MODEL_EVAL_JUDGE`, `MODEL_EMBEDDING`, `EMBEDDING_DIMENSIONS`, `ALLOWED_CHAT_MODELS`, `MODEL_PRICING_JSON`, `OPENAI_TRACING_ENABLED` |
| Guardrail | `GUARDRAIL_MODE` (`auto`/`heuristic`/`model`), `MODEL_GUARDRAIL`, `GUARDRAIL_BLOCK_THRESHOLD` (0.7), `GUARDRAIL_FAIL_CLOSED` (false), `GUARDRAIL_MAX_INPUT_CHARS` (8000), `GUARDRAIL_SCREEN_CHAT` (true: also screen chat-mode turns) |
| Limits | `MAX_UPLOAD_MB`, `RATE_LIMIT_PER_MINUTE_USER`, `RATE_LIMIT_PER_MINUTE_AUTH`, `DEFAULT_MONTHLY_TOKEN_QUOTA`, `DEFAULT_REQUESTS_PER_MINUTE` |
| RAG | `RAG_TOP_K`, `RAG_CANDIDATE_K`, `RAG_CONTEXT_TOKEN_BUDGET`, `RAG_MAX_CHUNKS_PER_DOCUMENT`, `RAG_RRF_K`, `RAG_KEYWORD_RANK` (`ts_rank`/`ts_rank_cd`), `RAG_SEMANTIC_STRATEGY` (`exact` default / `hnsw`; measure recall first with `scripts/hnsw_recall.py`), `RAG_HNSW_MIN_CHUNKS` (20000), `RAG_HNSW_EF_SEARCH` (400), `RAG_HNSW_OVERFETCH` (2) |
| Retention | `DEFAULT_CONVERSATION_RETENTION_DAYS`, `SOFT_DELETE_PURGE_DAYS` |
| Recovery | `STALE_JOB_SECONDS` (900), `STALE_EVAL_SECONDS` (7200), `WORKER_VISIBILITY_TIMEOUT_SECONDS` (1800) |
| Integrations | `MCP_ALLOWED_HOSTS`, `OUTBOUND_HTTP_TIMEOUT_SECONDS` |
| Billing (test mode only) | `BILLING_ENABLED` (true in dev; **production refuses true**, and the prod compose file sets false), `PAYMENT_PROVIDER` (`mock` is the only value), `BILLING_TRIAL_DAYS` (14), `BILLING_GRACE_DAYS` (7), `BILLING_GST_PERCENT` (18), `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` / `RAZORPAY_WEBHOOK_SECRET` (mock values that sign simulated payments; never real keys). Platform owner: `docker compose exec api python -m app.cli grant-platform-admin you@example.com` |

Generate secrets:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"                               # JWT_SECRET, passwords
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"  # ENCRYPTION_KEY
```

With `ENVIRONMENT=production` the API **refuses to start** on development secrets, a missing
encryption key, insecure cookies, default DB or S3 credentials, or http CORS origins.

## 3. Development stack

```bash
docker compose up -d --build     # http://127.0.0.1:3000 (web), :8000 (API), :5433 / :6380 / :8333 (data stores)
docker compose logs -f api worker
docker compose down              # add -v to delete data
```

Host ports are non-standard (5433, 6380, 8333) to avoid clashing with local services. The
Postgres init script (`infra/docker/postgres/init.sh`) creates the runtime role and the
`knowledgeos_test` database on first start.

## 4. Production profile

`docker-compose.prod.yml` layers over the base file:

* Every secret is required (`${VAR:?}`): `DOMAIN`, `POSTGRES_PASSWORD`, `APP_DB_PASSWORD`,
  `REDIS_PASSWORD`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `JWT_SECRET`, `ENCRYPTION_KEY`, and
  `MCP_UTILITIES_TOKEN` if the examples profile is used.
* `ENVIRONMENT=production`, `COOKIE_SECURE=true`, `CORS_ORIGINS=https://$DOMAIN`, `AI_PROVIDER=openai`.
* **No data store publishes a host port.** Only **Caddy** listens on 80/443. It obtains certificates
  automatically for `DOMAIN` (internal CA for `localhost`), adds HSTS, redirects HTTP, and disables
  response buffering for SSE.
* Redis with password and AOF persistence (queued jobs survive restarts). SeaweedFS credentials come
  from the environment. Postgres creates no test database.
* `restart: unless-stopped`. API runs `--workers ${API_WORKERS:-2}`; worker concurrency is
  `${WORKER_CONCURRENCY:-4}`.
* The example MCP server only starts with `--profile examples`.

```bash
cp .env.example .env.prod   # fill in the variables above
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod up -d --build
docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.prod ps
```

**Validated locally** (2026-12-25) with generated secrets and `DOMAIN=localhost`:

* All services healthy.
* `https://localhost` serves the app with HSTS, and HTTP returns 308 to HTTPS.
* `/api/v1/health/ready` is OK.
* Only Caddy publishes ports.
* `scripts/smoke.py --base https://localhost --insecure` passed end to end through the TLS proxy:
  registration, upload, Celery ingestion, streamed cited chat, agent approval with resume on the
  worker, MCP discovery, usage and audit.

### Using managed services

Point `DATABASE_URL`/`ADMIN_DATABASE_URL`, `REDIS_URL` and `S3_*` at managed instances and remove
the corresponding services. Requirements:

* PostgreSQL ≥ 16 with `vector` ≥ 0.8 (iterative HNSW scans) and `pgcrypto`.
* Run the role setup from `infra/docker/postgres/init.sh` once: a `NOBYPASSRLS` runtime role
  distinct from the table owner.
* Redis 7 with persistence. Celery uses lists plus visibility timeouts; set
  `WORKER_VISIBILITY_TIMEOUT_SECONDS` above the longest job.
* Any S3-compatible bucket. The bucket is created on first use if credentials allow; otherwise
  create it beforehand.

## 5. Release procedure

1. CI green: lint, types, tests with ≥ 80 % coverage, eval gate, web build, e2e, secret scan.
2. Build and tag images (`IMAGE_TAG=<git sha>`), push to your registry. The release workflow
   below does this automatically.
3. `migrate` runs `alembic upgrade head` before `api`, `worker` and `beat` start (compose
   `service_completed_successfully`). Migrations are forward-compatible with the previous release
   (expand, deploy, contract) so rolling restarts are safe.
4. Restart `worker` gracefully (`SIGTERM` lets running tasks finish; unfinished ones are redelivered
   thanks to `acks_late`). Exactly one `beat` must run.
5. Verify `/api/v1/health/ready`, run `scripts/smoke.py` against the environment, watch error rates.

**Migration 0004 (HNSW rebuild).** This release rebuilds the vector index with
`ef_construction = 200`.

* The rebuild uses `CREATE INDEX CONCURRENTLY`, then swaps the new index in. Reads and writes continue, and the old index serves queries until the swap.
* It takes minutes on large tables: about 4 minutes for 71k chunks with 1 GB of build memory, and 11.5 minutes with 64 MB.
* Build memory comes from `HNSW_BUILD_MAINTENANCE_WORK_MEM` (default `1GB`), set on the `migrate` container.
* The Postgres host needs that much free RAM.
* For parallel builds, `/dev/shm` must be larger than that setting. The compose file sets `shm_size: 2g`. On managed Postgres, check the provider's limit or lower the value.
* If a concurrent build is interrupted, it leaves an invalid `ix_document_chunks_embedding_hnsw_new`. Re-running the migration drops and rebuilds it.

### Continuous delivery (`.github/workflows/release.yml`)

| Trigger | What happens |
|---|---|
| CI passes on `main` | Images built from exactly the tested commit and pushed to `ghcr.io/<owner>/knowledgeos-{api,web,mcp-utilities}`, tagged `sha-<12 chars>` and `main` |
| Tag `vX.Y.Z` pushed | Images also tagged `X.Y.Z` and `X.Y`, then **deployed to production**. The deploy refuses a commit without a green CI run |
| Manual "Run workflow" | Publish any ref; tick *deploy* to deploy it |

How it works:

* Every image gets a build-provenance attestation and an SBOM.
* Deployment runs in the GitHub `production` environment. Add required reviewers there to make each deploy a manual approval.
* Over SSH, the deploy job:
  1. copies the compose files and `infra/` to `DEPLOY_PATH`;
  2. logs the host in to GHCR (token sent over stdin);
  3. pulls the tagged images and runs `up -d --no-build`, so `migrate` runs before the app restarts;
  4. checks `DEPLOY_URL/api/v1/health/ready`.
* `.env.prod` with all production secrets stays on the host; CI never sees it.

Configure it in GitHub:

* **Secrets** on the `production` environment:
  * `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_PATH`;
  * `GHCR_READ_TOKEN`, only needed if the packages are private.
* **Variable:** `DEPLOY_URL`.
* Without the secrets, the deploy job is skipped with a notice, and images are only published.

Image names come from `IMAGE_REGISTRY` (for example `ghcr.io/acme/`; empty locally) and `IMAGE_TAG`
(`local` by default). In the production profile the app services use `pull_policy: missing`, so a
deployed host runs the published images instead of building.

Rollback: redeploy the previous image tag (run the workflow on the previous tag, or set
`IMAGE_TAG` on the host and `up -d --no-build`). Downgrade migrations only if the release added a
non-backward-compatible change (`alembic downgrade -1`; every revision implements `downgrade`, and
CI runs a down/up round trip).

## 6. Observability

| Signal | Where |
|---|---|
| Liveness / readiness | `GET /api/v1/health/live`, `GET /api/v1/health/ready` (DB, Redis, S3, active AI provider) |
| Metrics | `api:8000/metrics` (Prometheus): `kos_http_requests_total`, `kos_http_request_seconds`, `kos_llm_calls_total`, `kos_llm_call_seconds`, `kos_llm_tokens_total`, `kos_retrieval_seconds`, `kos_ingestion_jobs_total`, `kos_agent_runs_total`, `kos_tool_calls_total`. Keep it on the internal network. With multiple uvicorn workers, scrape each replica or set up `prometheus_client` multiprocess mode |
| Logs | JSON to stdout with `request_id`, `org_id`, `user_id`, event name; ship with your log agent |
| Product analytics | In-app **Usage & activity** (usage by operation/model/assistant/user/day, quotas, latency percentiles, failures) and **Audit log** |
| Agent traces | Agent run detail page (`agent_run_steps`); optional OpenAI tracing export |

Suggested alerts: readiness failing, 5xx rate > 1 %, p95 `kos_http_request_seconds` > 1 s
(excluding stream routes), `kos_ingestion_jobs_total{status="failed"}` rate, a growing number of
documents in `processing`, and `recovered_stalled_jobs` log events.

## 7. Scheduled jobs

| Job | Schedule (UTC) | Purpose |
|---|---|---|
| `maintenance.retention_purge` | daily 03:00 | Conversations, memory, retrieval logs, expired tokens and invitations by tenant retention |
| `maintenance.purge_soft_deleted` | hourly :15 | Hard-delete soft-deleted KBs, documents, assistants (+ S3 objects) after the grace period |
| `maintenance.recover_stalled` | every 5 min | Re-dispatch lost ingestion jobs and queued runs; fail orphaned agent and eval runs |

## 8. Backups

* **Postgres:** continuous WAL archiving / managed point-in-time recovery, plus a nightly
  `pg_dump -Fc` kept off-site. Restore test monthly:
  `pg_restore -d knowledgeos_restore dump.pgc && alembic current`.
* **Object storage:** bucket versioning or cross-region replication. Originals are the source of
  truth for re-indexing.
* **Redis:** not a system of record. Queued jobs lost with Redis are re-dispatched by
  `recover_stalled`, and rate-limit windows simply reset.
* **Secrets:** keep `ENCRYPTION_KEY` in your secret manager. Without it, stored MCP and HTTP tool
  credentials cannot be decrypted, and admins must re-enter them.

## 9. Scaling notes

* API and workers are stateless. Scale `api` replicas behind the proxy, and split worker pools by
  queue (`-Q ingestion`, `-Q agents`, `-Q evals`) to isolate heavy ingestion from interactive agent runs.
* Chat streaming runs in the API process; agent runs and ingestion run in workers.
* Postgres is the bottleneck to watch: connection count (`DB_POOL_SIZE` × processes), HNSW memory
  (`maintenance_work_mem` for index builds), and analytics queries (consider a read replica).
* Per-KB corpora up to tens of thousands of chunks are served by exact scans through the
  `(org_id, knowledge_base_id)` index; larger KBs engage HNSW. Re-check plans with `scripts/perf.py`
  at your data size.

## 10. Troubleshooting

| Symptom | Check |
|---|---|
| Documents stuck in `processing` | Worker running and consuming `ingestion` queue? `recover_stalled` re-dispatches after `STALE_JOB_SECONDS`; job history shows attempts and errors |
| `429 quota_exceeded` | Usage & activity → Quotas; owners can raise limits |
| `502` on MCP discover | `mcp_servers.last_error`; host must resolve to a public address or be in `MCP_ALLOWED_HOSTS` |
| API refuses to start in production | Log line `Unsafe production configuration: …` lists the offending settings |
| Slow first request on Windows dev | Use `127.0.0.1` not `localhost` (IPv6 fallback) |
| `docker compose build` permission error in Git Bash | Run it from PowerShell (path conversion breaks BuildKit file access) |

## References

* [Docker Compose](https://docs.docker.com/compose/)
* [GitHub: publishing Docker images (GHCR)](https://docs.github.com/en/actions/publishing-packages/publishing-docker-images)
* [Celery: workers guide](https://docs.celeryq.dev/en/stable/)
* [Prometheus Python client (multiprocess mode)](https://prometheus.github.io/client_python/)
* [structlog](https://www.structlog.org/)
* [pgvector: HNSW index build options](https://github.com/pgvector/pgvector#hnsw)
