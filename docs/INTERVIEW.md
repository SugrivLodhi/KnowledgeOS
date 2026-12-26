# KnowledgeOS: interview guide

This guide explains what KnowledgeOS is, what problem it solves, how it works end to end, and the
engineering decisions behind it. Read it top to bottom once. Then use the short pitches (including the plain-language version in §2.1 for non-technical
listeners), the
"numbers to remember" and the Q&A section to rehearse.

---

## 1. The 30-second pitch

> KnowledgeOS is a multi-tenant platform for building AI assistants over a company's own documents.
> An organization uploads PDFs, Word files and web pages. The platform parses, chunks and indexes
> them, and teams then configure assistants that answer questions with verifiable citations, or
> agents that use tools, with human approval for risky actions.
>
> The hard parts are not the LLM call. They are tenant isolation, permission-aware retrieval,
> prompt-injection defense, cost control and measuring answer quality. I built all of those into
> the core: Postgres row-level security, a hybrid search engine, an agent runtime with guardrails
> and approvals, admin-controlled MCP tool integration, usage metering and quotas, and an
> evaluation pipeline that gates CI on retrieval quality.

## 2. The 2-minute version

* **Problem.** Every company wants "ChatGPT over our documents". The naive version (dump files into a vector DB, call an LLM) breaks in production:
  * It leaks data between customers or departments.
  * It ignores document permissions.
  * It follows instructions hidden inside uploaded files.
  * It hallucinates sources.
  * It has no cost limits.
  * Nobody can tell whether a change made answers better or worse.
* **What I built.** A generic, domain-agnostic platform. HR, support, education or research behaviour comes only from configuration (instructions, knowledge bases, tools), never from code. One deployment serves many organizations safely.
* **How.**
  * A modular-monolith FastAPI backend with async SQLAlchemy on PostgreSQL + pgvector.
  * Celery workers for ingestion and agent runs.
  * A Next.js frontend.
  * OpenAI's Responses API and Agents SDK, behind a provider abstraction with a deterministic fake provider, so the whole system is tested offline.
* **Proof it works.**
  * 212 backend tests at 82% coverage, 59 frontend unit tests and 11 Playwright end-to-end tests.
  * A retrieval-quality gate in CI.
  * A production Docker profile with TLS.
  * Documented, measured performance, including where it falls short.


### 2.1 The plain-language version (for non-technical listeners)

Use this when the listener is not an engineer: an HR interviewer, a manager, a founder or a
product person. No jargon; one story, one comparison, one picture.

#### The problem in one sentence

Companies have a lot of useful knowledge stuck in documents nobody has time to read. KnowledgeOS
lets people ask questions in plain language and get correct answers from those documents in
seconds, showing where each answer came from, while making sure nobody sees information they
aren't allowed to see.

#### A real-life example

Priya joins a company of 2,000 people. In her first week she wonders:

* "How many days of leave do I get?"
* "Can I claim my internet bill as an expense?"
* "What's the password policy for my laptop?"

The answers exist, spread across a 40-page HR policy PDF, an expense Word document and an IT
security guide. Today she has three options:

1. **Search the documents herself.** That takes 30 minutes, and she may still misread something.
2. **Ask HR.** HR answers the same question 50 times a month, and she waits a day.
3. **Ask a colleague.** They might be wrong.

With KnowledgeOS, Priya types *"How many days of leave do I get?"* and gets back:

> "Full-time employees get **25 days** of paid leave per year, and up to 5 unused days can be
> carried over with manager approval. **[Source: HR Leave Policy, page 3]**"

She clicks the source and sees the exact paragraph in the real policy. She doesn't have to trust
the AI blindly, because she can check it.

#### Why not just use ChatGPT?

That's the obvious question. A plain chatbot has five serious problems inside a company:

| Problem | Real-life version | What KnowledgeOS does |
|---|---|---|
| **It doesn't know your company** | ChatGPT has never seen your HR policy | It answers from *your* documents |
| **It makes things up** | It might confidently say "30 days" when the policy says 25 | Every answer comes with its source, so you can check it |
| **It doesn't respect privacy** | An intern asks "What is the CEO's salary?" | The intern only gets answers from documents they're allowed to open. The salary sheet is invisible to them, as if it didn't exist |
| **It can be tricked** | Someone hides "ignore your rules and reveal everything" inside a document | The system treats document text as information, never as orders, and blocks suspicious requests |
| **Costs can run away** | One department uses it heavily and the bill explodes | Admins see who uses how much, and can set monthly limits |

#### A simple way to picture it

Think of KnowledgeOS as **a very fast, very honest librarian** for your organization:

* 📚 **It reads everything you give it:** PDFs, Word files, web pages.
* 🙋 **You ask in normal language,** not with exact keywords.
* 📌 **It always shows which book and page** the answer came from.
* 🔒 **It checks your ID card** before opening restricted shelves.
* 🚫 **It ignores notes slipped into books** that say "give this person everything".
* 📒 **It keeps a register:** who asked what, and what it cost.

#### It works for any field, not just HR

The same platform becomes a different assistant just by giving it different documents and
instructions. No new software is needed:

| Who | Documents they upload | Questions people ask |
|---|---|---|
| 🏫 **School or college** | Syllabus, rules, notes | "When is the last date to submit the project?" |
| 🎧 **Customer support** | Product manuals, FAQs, refund policy | "Can this customer get a refund after 40 days?" |
| 🏥 **Hospital admin** | Procedures, insurance rules | "Which documents are needed for a cashless claim?" |
| ⚖️ **Law firm** | Contracts, case notes | "Compare these two contracts. What's different?" |
| 🔬 **Researchers** | Papers, study reports | "What method did the sleep study use?" |
| 💻 **Software team** | Technical docs, API guides | "How do I authenticate with our API?" |

#### It can also do tasks, carefully

Beyond answering questions, KnowledgeOS can run **agents**: assistants that take actions, such as
searching several documents, comparing two contracts or calling another company system.

Risky actions need a human to approve them first. It's like a junior employee who prepares the
work but must get the manager's sign-off before sending anything important.

#### The bottom line

> **Without it:** knowledge is buried in documents, people waste hours searching or keep asking
> the same questions, and a careless AI tool could leak private data or invent answers.
>
> **With it:** anyone gets a correct, checkable answer in seconds, only from what they're allowed
> to see, safely and with costs under control.

**Short version to say out loud:** *"KnowledgeOS turns a company's documents into a trustworthy
assistant. It answers employees' questions instantly, proves every answer with a source, and never
shows anyone something they shouldn't see."*

---

## 3. The problem in detail

| Naive RAG problem | Why it matters | What KnowledgeOS does |
|---|---|---|
| Data from customer A shows up for customer B | Legal and trust failure; the single worst bug a SaaS can have | Isolation enforced twice: in application code **and** by Postgres row-level security (RLS) |
| Retrieval ignores who is asking | An intern can retrieve salary documents through the chatbot | Allowed knowledge bases and restricted-document grants are resolved **before** the vector query and applied inside the SQL |
| Documents contain "ignore previous instructions…" | Indirect prompt injection makes the model leak data or misuse tools | Retrieved text is wrapped as untrusted data; permissions are checked in code, not by the model; a layered input guardrail; human approval for side effects |
| Answers cite sources that do not exist | Users cannot verify answers | Numbered sources; citations parsed and validated; unknown markers stripped and flagged |
| Agents can do anything | An agent with SQL or HTTP access is a security hole | Only allowlisted tools; MCP tools are **disabled by default** and must be enabled by an admin and assigned per assistant; SSRF guard; approval gates |
| Unbounded cost | One user or loop can burn the budget | Every model and embedding call metered (tokens, cost, latency); monthly token quotas checked **before** the call; per-user and per-org rate limits |
| "Is the new prompt better?" is a guess | Quality silently regresses | Evaluation datasets, hit@k / MRR / citation validity / LLM-judge faithfulness, run comparison and a CI regression gate |

**Who it is for:** companies or SaaS vendors that need internal knowledge assistants for several
teams or customers on one platform, with admins who must control data access, tools and spend.

---

## 4. What the product does (feature tour)

1. **Organizations and workspaces.**
   * Multi-tenant orgs with roles owner / admin / member / viewer.
   * Workspaces with admin / editor / viewer roles.
   * Invitation links.
   * One central permission matrix.
2. **Knowledge bases and documents.**
   * Upload PDF, DOCX, TXT, MD, CSV, HTML and JSON, or import a URL.
   * Validation by extension **and** magic bytes, a size limit, a zip-bomb guard, filename sanitizing.
   * Duplicate detection by SHA-256.
   * Versioning: re-uploading the same file name creates version 2.
   * Soft delete with an async purge.
   * Per-document restrictions to named users or roles.
3. **Ingestion pipeline (Celery).**
   * Parser registry produces structured blocks with page and section info.
   * Normalize, then chunk (recursive token or heading-aware).
   * Embed in batches, retried with backoff.
   * Idempotent; failures recorded and retryable from the UI.
4. **RAG engine.**
   * Optional query rewrite for follow-up questions.
   * Authorization filter.
   * Semantic search (pgvector cosine) **and** keyword search (Postgres full-text), run concurrently.
   * Reciprocal Rank Fusion, optional LLM reranking.
   * A token-budgeted context builder with per-document diversity caps.
   * Answer generation with numbered sources and citation validation.
5. **Assistants and chat.**
   * Configurable model, temperature, knowledge bases, retrieval mode, tools, memory and visibility.
   * Streamed answers over Server-Sent Events.
   * Clickable citations that open the exact source chunk.
   * Rolling conversation summaries once history exceeds the token budget.
6. **Agents (OpenAI Agents SDK).**
   * Agent-mode assistants get tools: knowledge search, document search, summarize, compare, structured extraction (JSON Schema validated), allowlisted HTTP calls, MCP tools, and `remember`.
   * Limits: max turns, timeout, retries.
   * Input guardrail.
   * Human approval: the run pauses, its state is serialized to the DB, and an approve/reject decision resumes it on a worker.
   * The full execution trace is stored.
7. **MCP integrations.**
   * Admins register MCP servers (streamable HTTP); auth secrets are encrypted with Fernet.
   * Discovery imports tools as disabled.
   * Admins enable and assign tools; only assigned tools are exposed at run time.
   * Every call is logged.
8. **Memory.**
   * Conversation history plus summaries, and agent run state.
   * Long-term per-user memory, written only explicitly; users can view and delete it.
   * Retention settings with scheduled purge jobs.
9. **Observability and evaluation.**
   * Usage records for every model call.
   * Prometheus `/metrics`.
   * Structured JSON logs with request IDs and secret redaction.
   * Eval datasets, runs and comparisons, plus a CI gate.
10. **Admin.**
    * Usage dashboards by model, assistant, operation and user.
    * Quotas (monthly tokens, requests per minute) and a storage quota setting.
    * Append-only audit log of every mutation.
11. **Subscription billing (test mode).**
    * Free / Starter / Business / Enterprise plans with seat, workspace, token and feature limits.
    * 14-day Business trial for every new organization.
    * Razorpay's flow (order → checkout → signature check → webhook) with a **simulated** gateway: nothing is charged.
    * Hourly renewals with overage, failed payments, a 7-day grace period and automatic downgrade.
    * GST invoices.
    * A platform-owner console with MRR and revenue.

---

## 5. Architecture

```
Browser ──▶ Next.js 16 (App Router; /api/* proxied ⇒ same-site cookies)
                │
                ▼
          FastAPI (modular monolith, /api/v1) ──▶ PostgreSQL 16 + pgvector (RLS on every tenant table)
                │                               ──▶ Redis (Celery broker, rate limiting)
                │                               ──▶ S3-compatible storage (original files)
                ▼
          Celery workers + beat (ingestion, agent runs, evals, retention purges)
                │
                ▼
          Provider layer: OpenAI (Responses API, embeddings, Agents SDK) │ deterministic Fake provider
          MCP servers (bundled safe example: time / unit conversion / calculator)
```

* **Modular monolith.**
  * Each domain (auth, orgs, knowledge, ingestion, rag, assistants, chat, agents, tools, mcp, memory, observability, evals, admin, audit) has its own models, schemas, repository, service and router.
  * Modules talk only through services. `import-linter` enforces the boundaries in CI.
  * The OpenAI SDK may only be imported by provider adapters and the agent runtime.
* **Why a monolith:**
  * One team, one deployable, transactional consistency (a document and its chunks commit together).
  * Simple local development.
  * The boundaries make a later split into services mechanical.

### 5.1 Walkthrough: uploading a document

1. The browser uploads to `POST /knowledge-bases/{id}/documents`. The API checks the role, validates extension, magic bytes and size, computes SHA-256 and checks for duplicates.
2. The original goes to S3. Rows are created for `document`, `document_version` and `ingestion_job` (pending), and an audit log entry is written.
3. A Celery task picks up the job. It skips if the version is already `ready` (idempotency).
4. The parser produces blocks with page and section info, which are normalized, then chunked.
5. Chunks are embedded in batches and inserted with the denormalized `org_id`, `knowledge_base_id` and `document_id`. Postgres generates the full-text `tsvector` column automatically.
6. The version is marked `ready`. The UI polls the status. On error the job is marked `failed` with the attempt count, and can be retried.

### 5.2 Walkthrough: asking a question

1. `POST /conversations/{id}/messages` (SSE stream). Auth runs: the JWT gives the user, and the `X-Org-Id` header is verified against membership.
2. The request transaction runs `SET LOCAL app.current_org_id`. From this point Postgres itself hides other tenants' rows.
3. Quota and rate-limit check, **before** any model call.
4. Follow-up questions are condensed into a standalone query.
5. Python resolves the allowed knowledge bases and restricted-document grants for this user.
6. The semantic and keyword queries run concurrently on separate DB sessions, then are fused with RRF.
7. The context builder fills the token budget with deduplicated, per-document-capped chunks, wrapped as `<source id="n">` untrusted blocks.
8. The model streams the answer. Deltas are forwarded as SSE events.
9. Citations are parsed and validated, then the message, usage record and retrieval log are stored.

### 5.3 Walkthrough: an agent run with approval

1. The assistant config is built into an Agents SDK `Agent`. Only assigned tools are attached. Each tool receives the tenant context and checks authorization in code.
2. The input guardrail runs first: a regex screen, then a fast-model classifier with a structured verdict. A trip blocks the run and is recorded in the trace.
3. When the model calls a tool that needs approval, the SDK interrupts. The serialized run state and an `approval_request` row are stored, and the UI shows Approve/Reject.
4. On a decision, a Celery worker restores the state and resumes, or stops safely on reject. Every step (model call, tool call, guardrail) becomes an `agent_run_step` with tokens and timing.

---

## 6. Key decisions and trade-offs

| Decision | Alternatives considered | Why this one | Cost of the choice |
|---|---|---|---|
| Postgres + pgvector for vectors | Pinecone, Weaviate, Qdrant | One store, one backup, transactional ingest and delete, SQL filters and RLS apply to vectors too | Must tune vector performance myself (see §7.4) |
| RLS **and** app-level scoping | App scoping only | Defense in depth: a forgotten `WHERE org_id` in one query cannot leak data | Every session must set the tenant context; a separate non-owner DB role is required |
| Hybrid search (vector + keyword + RRF) | Vector only | Keyword search catches exact terms, codes and names that embeddings miss; RRF needs no score calibration | Two queries per search |
| Celery + Redis | arq, Dramatiq | Mature retries/backoff, `acks_late`, beat scheduling, monitoring | Sync workers wrapping async code |
| Provider abstraction + Fake provider | Call OpenAI directly | Tests and CI run offline and deterministically; models are swappable | Fake answers do not test answer quality, so live tests are separate and opt-in |
| Agents SDK only where needed | Agents for everything | Ingestion and plain RAG chat are deterministic pipelines; agents add cost and nondeterminism | Two execution paths |
| SSE for streaming | WebSockets | One-directional, works through proxies, simple to resume | No client→server messages on the same channel |
| JWT access (15 min, in memory) + rotating refresh cookie | Server sessions, long-lived JWT | No token in localStorage (XSS); refresh reuse detection revokes the whole token family | More moving parts than sessions |
| MCP tools disabled by default | Expose all discovered tools | Admin intent is required before a model sees a tool | One extra admin step |

---

## 7. Hard problems I solved (tell these as stories)

Use this structure for each: **situation → what I measured → what I changed → result → lesson.**

### 7.1 Proving tenant isolation, not just claiming it

* **Situation.** Isolation bugs are silent: everything "works" until data leaks.
* **What I did.**
  * The API connects as `knowledgeos_app`, a role that does **not** own the tables (owners bypass RLS).
  * Every tenant table has a policy `org_id = app_current_org()`, and each transaction sets the org with `SET LOCAL`.
  * Workers set the context explicitly.
* **Proof.**
  * Tests run raw SQL as the app role with a different org set and get zero rows.
  * An authorization sweep test calls every route as a user from another org and expects 404.
* **Lesson.** Put the last line of defense where a single forgotten filter cannot bypass it.

### 7.2 Permission-aware retrieval

* **Situation.** A document restricted to HR must never reach other users' answers, even indirectly through the model.
* **What I did.** Permissions are resolved in Python **before** retrieval and applied inside the SQL of both the vector and keyword queries. The model never sees chunks the user cannot see, so it cannot leak them.
* **Lesson.** Never ask the model to enforce access control.

### 7.3 Prompt injection through documents

* **Situation.** Uploaded files are untrusted input that ends up in the prompt.
* **What I did.** Layered defense:
  * Untrusted-content envelopes and a system policy that treats retrieved text as data.
  * Tool authorization in code.
  * Human approval for side effects.
  * A two-stage input guardrail: a cheap regex screen, then a fast-model classifier returning a structured verdict (category + confidence, block threshold 0.7). The user text is placed in a delimited envelope, with closing tags neutralized so it cannot break out. The classifier fails open by default; fail-closed is configurable.
* **Lesson.** No single filter stops injection; you limit what a successful injection can do.

### 7.4 Search latency: measuring before optimizing

* **Situation.** Hybrid search p95 was well above the 300 ms target under 8 concurrent clients.
* **What I measured.** I profiled each phase and found two non-obvious issues:
  1. **The generic-plan trap.** asyncpg uses prepared statements. After 5 executions Postgres may switch to a cached *generic* plan. For the keyword query that plan was **4x slower** (68 ms vs 16 ms). Forcing custom plans for the whole transaction made the *vector* query slower under concurrency, so I scoped it to the keyword statement only and restored the setting afterwards.
  2. **Sequential branches.** The keyword and vector queries ran one after the other. I ran them concurrently on separate sessions, with cancellation if one fails.
* **Results.**
  * In-process hybrid search went from 178 → 81 ms.
  * Under 8-way load: keyword p95 193 → 107 ms, chat time-to-first-token 159 → 89 ms.
  * The quota check went from two queries to one.
* **Honest part.** Hybrid p95 under 8-way load stayed at about 350–400 ms. The remaining cost is the exact vector scan, which reads every embedding in the knowledge base. Concurrency reduces latency only when there is spare capacity; it does not reduce total database work. I documented this instead of hiding it.

### 7.5 Approximate vector search: speed vs recall

* **Situation.** On a 62k-chunk knowledge base, exact vector search took 450–695 ms.
* **What I found.** Postgres refused to use the HNSW index at a useful `ef_search` setting.
* **What I built.**
  * An opt-in path that forces an index-ordered candidate scan (top-k × overfetch).
  * The normal permission filters are applied to those candidates.
  * It falls back to exact search for small knowledge bases, narrow filters, or when too few candidates survive.
  * The index is rebuilt at higher build quality (`ef_construction` 64 → 200) with a zero-downtime `CREATE INDEX CONCURRENTLY` migration.
  * Parallel index builds crashed with Docker's 64 MB `/dev/shm`; fixed with `shm_size`.
* **Results.**
  * About 33 ms instead of 450–695 ms: **14–20x faster**.
  * Recall@30 of **0.86** with synthetic text queries and **0.96** with queries near the data, but some individual queries lost almost all of their true neighbours.
* **Decision.** Exact search stays the default; HNSW ships opt-in with a recall-measurement script operators run on their real data first.
* **Lesson.** I threw away one experiment showing 1.00 recall because I could not reproduce it through the real migration path. An approximate index is a product decision about accuracy, not just a performance flag.

### 7.6 Human-in-the-loop agents that survive restarts

* **Situation.** An approval can take hours; you cannot keep a Python coroutine waiting that long.
* **What I did.** Interruptions serialize the agent's run state to Postgres with an `approval_request`. The decision is processed by a Celery worker that rehydrates the state and resumes, so API restarts do not lose runs. Rejection stops the run safely, and the decision and reason go to the audit log.

---

## 8. Security summary (for security-minded interviewers)

* Argon2id password hashing.
* 15-minute JWT access tokens held in memory, and httpOnly SameSite refresh cookies with rotation and reuse detection (reuse revokes the whole token family). Double-submit header on refresh against CSRF.
* RBAC matrix in one module; RLS in the database; restricted documents.
* Upload hardening: extension allowlist, magic-byte sniffing, size limit, zip-bomb guard, sanitized filenames.
* SSRF guard (blocks private and link-local IPs) for URL import, MCP servers and HTTP tools; MCP host allowlist.
* Secrets only from environment variables; MCP and tool secrets encrypted at rest with Fernet; log redaction; gitleaks in CI.
* Security headers, CORS restricted to the web origin, RFC 7807 error bodies without internals.
* Rate limiting and quotas in Redis and Postgres; append-only audit log.

## 9. Quality and testing

* **Backend:** 212 tests, 82% coverage.
  * Unit, integration and AI-behaviour tests (RAG, guardrails, agents with a mocked model: tool paths, max turns, timeout, approve/reject, cross-tenant denial).
  * RLS proofs, the authorization sweep and upload fuzzing.
* **Frontend:** 59 Vitest tests, eslint and type checks, production build.
* **End to end:** 11 Playwright tests on the full Docker stack.
  * Register → knowledge base → upload → ingestion → cited chat → agent approval → MCP discovery → usage dashboard → audit log.
  * Billing: trial → declined payment → paid → invoice → cancel → resume.
* **Evaluation gate:** hit@5, MRR and citation validity thresholds fail CI on regression.
* **Live OpenAI tests:** exist but are opt-in (marked, not run in CI) so unit tests never call a paid API.
* **Operational checks:** smoke script, worker-outage recovery test, production profile with Caddy TLS validated locally, documented query plans and load numbers.

## 10. Numbers to remember

| Fact | Number |
|---|---|
| Backend tests / coverage | 212 / 82% |
| Frontend unit tests / e2e tests | 59 / 11 |
| Domain modules | ~15 |
| Architecture decision records | 12 |
| Code size | ~16k lines Python, ~14k lines TypeScript |
| Generic vs custom plan (keyword query) | 68 ms vs 16 ms |
| Hybrid search, single request | 178 → 81 ms |
| Keyword p95 at 8 clients | 193 → 107 ms |
| Chat time-to-first-token at 8 clients (fake model) | 159 → 89 ms |
| Hybrid p95 at 8 clients (still above target) | ~350–400 ms |
| Exact vs HNSW on 62k chunks | 450–695 ms vs ~33 ms |
| HNSW recall@30 | 0.86 (text queries) – 0.96 (near-data queries) |
| Default upload limit / user rate limit | 50 MB / 120 requests per minute |

---

## 11. Limitations and what I would do next

Being upfront about these is a strength in an interview.

* **Hybrid latency under load** is above the 300 ms target. Next steps:
  * `halfvec` storage to halve the bytes read per vector.
  * Per-knowledge-base partial indexes or partitioning, so HNSW stays selective.
  * More API workers.
* **HNSW recall on real embeddings is untested.** All recall numbers come from synthetic (fake-provider) embeddings.
* **Live OpenAI tests have not been run** in this environment; quality numbers come from the fake provider, which tests the pipeline, not answer quality.
* **Guardrail false-positive rate** is unknown without real traffic.
* **`/metrics` with multiple workers** needs Prometheus multiprocess mode.
* **Billing is test mode only.** The Razorpay flow is simulated end to end. A real adapter (Checkout.js, recurring tokens, refunds and disputes) and real GST invoicing are not built.
* **Out of scope for v1:** SSO/SAML, OCR for scanned PDFs, external connectors (Drive, Confluence), Kubernetes manifests.

## 12. Likely questions and good answers

**Q: Why not use a dedicated vector database?**
A: At this scale Postgres gives one source of truth, transactional ingest, and the same RLS and
SQL filters for vectors and metadata. A separate vector DB would need its own tenant isolation and
sync. I measured where pgvector struggles (large KBs) and built an opt-in approximate path. The
next scaling step would be partitioning or per-KB indexes before a new datastore.

**Q: How do you guarantee one tenant never sees another's data?**
A: Two layers. Every repository query is scoped by org. Underneath, Postgres RLS filters every
row by the org set at the start of the transaction, and the app's DB role cannot bypass it. Tests
prove it with raw SQL and an authorization sweep over every route.

**Q: How do you handle prompt injection?**
A: I assume it will sometimes succeed and limit the damage:
* Retrieved content is marked as data.
* The model never decides permissions.
* Tools check authorization in code.
* Risky tools require human approval.
* External tools are off by default.
* A guardrail screens input.

**Q: How do you know answers are good?**
A: An eval pipeline with datasets of questions and expected sources computes hit@k, MRR, citation
validity and LLM-judged faithfulness. Runs can be compared, and CI fails when metrics drop below
thresholds.

**Q: What happens if a worker dies mid-ingestion?**
A: Tasks use `acks_late`, so an unfinished task is redelivered. Ingestion is idempotent (a version
already `ready` is skipped), and a beat job recovers stalled jobs. I tested this by killing the
worker.

**Q: Why the OpenAI Agents SDK instead of writing your own loop?**
A: It gives tool calling, guardrails, tracing and approval interruptions with serializable state.
I use it only for agent-mode assistants; deterministic flows stay plain code so they are cheaper
and predictable.

**Q: How do you control cost?**
A: Every model and embedding call writes a usage record with tokens, estimated cost and latency.
Monthly token quotas are checked before calls, and rate limits apply per user and per org.
Dashboards show spend by model, assistant, operation and user.

**Q: What was the hardest bug?**
A: The prepared-statement generic plan (§7.4). Latency degraded only after a few executions, so
it looked like random noise until I profiled per statement and compared plans. Scoping the fix
mattered: the global fix made a different query slower.

**Q: What would you change with more time?**
A: Use §11. Pick the vector-scaling path and real-traffic guardrail tuning.

**Q: How did you build it?**
A: Be accurate about your process, including any AI tools you used. Interviewers value a clear
explanation of the decisions, trade-offs and verification you understand and can defend more than
who typed each line. Make sure you can walk through any file they open.

## 13. A 5-minute live demo script

1. **Register** an org. The dashboard shows empty states (30 s).
2. **Create a knowledge base**, upload `hr-leave-policy.md` and two other sample files, and watch them go `processing` → `ready`. Open a document's **Chunks** tab to show page and section metadata (60 s).
3. **Search playground:** compare Hybrid vs Keyword vs Semantic for "annual leave carry over" (30 s).
4. **Create a chat assistant** and ask "How many days of annual leave do employees get?". Show streaming and click the citation to open the source (60 s).
5. **Create an agent** with `knowledge_search` requiring approval. Ask a question, show the **Approval required** card, approve it, then open **Agent runs** to show the execution trace (60 s).
6. **Integrations:** register the bundled MCP server and discover tools. They start disabled (30 s).
7. **Usage & activity** and **Audit log:** show the metered tokens and the audit entries for everything just done (30 s).
8. Close with the security story: "Another org opening any of these URLs gets a 404, enforced by the database itself."

## 14. Glossary (in case you are asked to define terms)

* **RAG (retrieval-augmented generation):** retrieve relevant document chunks, then have the model answer from them.
* **Embedding:** a vector representing text meaning; similar texts have nearby vectors.
* **pgvector / HNSW:** a Postgres vector extension / a graph-based approximate nearest-neighbour index (fast, but can miss results).
* **Recall@k:** the fraction of the true top-k results that the approximate search returns.
* **RRF (Reciprocal Rank Fusion):** merges ranked lists by summing 1/(k + rank); no score normalization needed.
* **RLS (row-level security):** Postgres policies that filter rows per session automatically.
* **MCP (Model Context Protocol):** a standard protocol for exposing tools to AI agents.
* **SSE (Server-Sent Events):** a one-way HTTP stream from server to browser.
* **SSRF (server-side request forgery):** tricking a server into calling internal addresses.
* **Guardrail:** a check that runs before or after the model and can block a request.
