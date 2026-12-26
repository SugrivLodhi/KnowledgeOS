# 0011. Deviations from the original plan

* Status: Accepted
* Date: 2026-12-25

## Context
The approved plan named specific components. Some were changed during implementation for
environment or correctness reasons. They are recorded here so the docs and code agree.

## Decision
| Planned | Implemented | Reason |
|---|---|---|
| MinIO for S3 | **SeaweedFS** (S3 gateway on port 8333) | Apache-2.0, a small single container, and S3-compatible for everything the app uses. Any S3 endpoint works through `S3_ENDPOINT_URL` |
| Next.js 15 | **Next.js 16** (React 19, Cache Components) | The current stable release at build time. With Cache Components, visited routes stay mounted but hidden, so e2e tests use role-based locators |
| Agents SDK `TracingProcessor` for steps | **`RunHooks`** | Per-run and tenant-attributable (ADR-0008) |
| Specialist handoffs for compare/extract | **Single agent** with `compare_documents` / `extract_structured_data` tools | The tools cover the workflow. Handoffs are deferred (ADR-0008) |
| Default ports 5432/6379/9000 | **5433 / 6380 / 8333**, bound to `127.0.0.1` | Avoids clashes with local services and keeps datastores off external interfaces in development |
| `infra/docker/*` Dockerfiles | **Dockerfiles inside each app** (`apps/api`, `apps/web`) | Keeps the build context per app small. `infra/` holds the Postgres init and Caddy config |
| Postgres `init.sql` | **`init.sh`** | The app-role password comes from `APP_DB_PASSWORD`, and the test DB is optional (`CREATE_TEST_DB`) |
| UUIDv7-style keys | `uuid4` | Standard-library only. Ordering uses `created_at` with an id tiebreak for cursors |

## Consequences
Docs refer to the implemented components. Each deviation can be undone by configuration (S3
endpoint, ports) or confined to one module (agent builder).

## References

* [SeaweedFS (S3 gateway)](https://github.com/seaweedfs/seaweedfs)
* [Next.js documentation](https://nextjs.org/docs)
* [Agents SDK: lifecycle hooks (RunHooks)](https://openai.github.io/openai-agents-python/ref/lifecycle/)
* [Agents SDK: handoffs](https://openai.github.io/openai-agents-python/handoffs/)
