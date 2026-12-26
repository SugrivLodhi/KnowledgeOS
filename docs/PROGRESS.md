# Progress

Last updated: 2026-12-26. A phase is marked **Done** only when its acceptance criteria from
[IMPLEMENTATION_ROADMAP.md](IMPLEMENTATION_ROADMAP.md) are met and verified. Anything not verified
in this environment is listed under *Known gaps*, not claimed.

## Billing addition (2026-12-26)

Subscription billing with a **simulated** Razorpay gateway ([ADR-0012](adr/0012-billing-mock-razorpay.md)).
Verified on 2026-12-26:

| Check | Result |
|---|---|
| Backend | ruff and format clean (183 files), mypy clean (139 files), 2 import contracts kept, **212 passed** (14 new billing tests plus updated sweep and settings tests), coverage **82 %** (billing module 78 %) |
| Frontend | tsc, eslint and prettier clean, Vitest **59 passed** (6 new) |
| End-to-end (Playwright, Compose stack) | **11 passed**, including the new billing journey: trial → declined payment → paid → invoice → cancel → resume. The first run of the new spec found a real crash on a direct load of `/billing` (a disabled query read as loaded), which is now fixed |
| Smoke script vs. rebuilt stack | passed |
| Live stack | migration 0005 applied (existing orgs backfilled onto a Business trial); the Celery worker runs `billing.deliver_webhook` (`failure_recorded`, `already_paid` seen in logs); `python -m app.cli run-renewals` runs inside the API container |

## Verification snapshot (final run, 2026-12-25)

| Check | Result |
|---|---|
| Backend lint / format / types / import contracts | ruff clean, format clean (172 files), mypy clean (130 files), 2 contracts kept |
| Backend tests | **198 passed**, 4 deselected (live OpenAI, opt-in), coverage **83 %**. On 2026-12-26 one of three full runs had a single failure that did not reproduce, and its test name was not captured; the next two runs were green |
| Flakiness check | 7 consecutive full-suite runs green after the teardown fix. An 8th run was invalidated by an overlapping manual run, and the final gate run above was green |
| Eval regression gate (fake provider) | passed: hit@5 1.00, MRR 0.975, citation validity 1.00, faithfulness 1.00 (thresholds 0.8 / 0.6 / 0.95) |
| Frontend | eslint clean, tsc clean, Vitest **53 passed**, `next build` OK (inside the web image build) |
| End-to-end (Playwright, Compose stack, fake provider) | **8 passed** |
| Smoke script vs. dev stack | passed |
| Production profile (Caddy TLS, no exposed datastores) | validated locally: all services healthy, HTTPS 200 with HSTS, HTTP→HTTPS 308, smoke passed over HTTPS |
| Secret scan (gitleaks, full history) | no leaks |
| GitHub Actions | CI green (run 51949892616); Release published all three images (run 51950576472); actionlint clean |
| Performance | documented in [PERFORMANCE.md](PERFORMANCE.md) (300 docs / 6,216 chunks) |

## Phases

| Phase | Status | Evidence |
|---|---|---|
| 0 Requirements | Done | [PRODUCT_REQUIREMENTS.md](PRODUCT_REQUIREMENTS.md) |
| 1 Architecture | Done | System / database / API / AI / security docs, [ADRs 0001–0011](adr/README.md) |
| 2 Foundation | Done | Compose stack healthy; `/health/ready` checks DB, Redis, S3; CI workflow |
| 3 Auth & tenancy | Done | `test_auth.py` (rotation, reuse detection, CSRF), `test_tenancy.py` (raw-SQL RLS proof), `test_permissions.py`, `test_authz_sweep.py` |
| 4 Knowledge & documents | Done | `test_knowledge_ingestion.py`, `test_upload_hardening.py` |
| 5 Ingestion | Done | Parser and chunker unit tests for every format; idempotency + failure/retry tests; worker-outage recovery verified live |
| 6 RAG | Done | `tests/ai/test_rag.py`; eval gate above |
| 7 Assistants & chat | Done | `test_assistants_chat.py`; e2e cited chat + source drawer |
| 8 Agents | Done | `tests/ai/test_agents.py` (tools, guardrails, max_turns, timeout, approve/reject, cross-tenant); e2e approval flow |
| 9 MCP | Done | `test_mcp.py` against the bundled server; e2e discover/enable |
| 10 Memory | Done | Summary, memory and retention tests in the chat/maintenance suites |
| 11 Observability & eval | Done | Usage records per call, `/metrics`, `test_evals.py`, CLI gate |
| 12 Admin & analytics | Done | `test_admin.py` (quota 429, aggregates, audit coverage); e2e dashboard + audit filter |
| 13 Hardening | Done | Authz sweep, upload fuzzing, SSRF unit tests, query plans + load numbers, stalled-job recovery (`test_recovery.py`, beat job), prod profile, CI, docs |
| 14 Billing (test mode) | Done, mock gateway only | `test_billing.py` (checkout, signature and webhook verification, idempotency, amount tampering, failure, proration, scheduled downgrade, renewal failure, grace, cancel, 402 entitlements, token cap, roles, platform console), `billing.spec.ts` e2e. Not a live payment integration: see gap 8 |

## Known gaps (honest list)

1. **Real OpenAI calls not exercised here.** No API key was available. The adapter is tested
   against a mocked HTTP transport, and `tests/live` (4 tests) is ready but has **not been run**.
   Model names in settings (`gpt-5.6-luna`, `gpt-5.4-mini`) must be checked against your account
   before production.
2. **Production deploy never exercised.** CI and Release run on GitHub. On 2026-12-26, commit
   `8de881a`:
   * CI run 51949892616 passed all four jobs.
   * Release run 51950576472 published `ghcr.io/sugrivlodhi/knowledgeos-{api,web,mcp-utilities}` (`main`, `sha-8de881a797d2`).
   * The deploy job was skipped because no `production` environment secrets are configured, so the SSH deploy has never targeted a real host.
3. **Model guardrail tested only with simulated verdicts.** The layered input guardrail (patterns
   plus a fast-model classifier) is covered by 8 tests with a patched offline verdict. The real
   classifier prompt has not been run against OpenAI, and its false-positive rate is unknown.
   The screen covers agent runs and chat-mode turns (4 chat tests).
4. **Single agent.** Specialist handoffs (planned for compare/extract) are not built; tools cover
   the workflow ([ADR-0008](adr/0008-agents-sdk-scope.md)).
5. **Partial pricing table.** Built-in prices cover the embedding models and the GPT-4.1 family
   only. The default chat models (`gpt-5.6-luna`, `gpt-5.4-mini`) are **not priced**: their calls
   record a cost of 0 with `priced=false` until you supply current prices through
   `MODEL_PRICING_JSON`. Token counts are always recorded.
6. **`/metrics` with multiple uvicorn workers.** The Prometheus client runs in single-process mode,
   so with `API_WORKERS>1` each scrape sees one worker. Multiprocess mode is on the roadmap.
7. **Hybrid / semantic p95 under load** is about 350–400 ms at 8 concurrent clients on a shared
   laptop, above the 300 ms target. It is met at 1 client (hybrid p50 74 ms) and by keyword search
   under load (p95 107 ms). The remaining cost is the exact vector scan.
   * Opt-in HNSW search cuts a 62k-chunk KB from 450–695 ms to about 33 ms.
   * Its recall is 0.86–0.96 on synthetic data, and some individual queries lose most of their neighbours.
   * It is therefore off by default, and its recall on real embeddings is **untested**.
   * Details in [PERFORMANCE.md](PERFORMANCE.md).
8. **Billing runs in test mode only.** The Razorpay flow (orders, Checkout response, payment and
   webhook signatures, renewals with saved tokens) is **simulated** by `MockRazorpayGateway`. No
   Razorpay API has been called. Production settings refuse to start with billing enabled.
   **Not built:**
   * a real Razorpay adapter (Checkout.js, recurring payments or tokenisation, webhook registration);
   * refunds and disputes;
   * dunning emails;
   * legally valid GST invoices (seller GSTIN, place of supply, HSN/SAC codes);
   * editable plans (prices live in code).

   Coverage measurement reports 53 % for `billing/platform.py` even though `test_billing.py` calls
   every function in it through the API. This was not investigated further.
9. **Out of scope for v1**, per the requirements: SSO/SAML, OCR, external connectors, Kubernetes
   manifests.
