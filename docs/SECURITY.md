# Security

## 1. Threat model

| Asset | Threats | Primary controls |
|---|---|---|
| Tenant data (documents, chunks, conversations, memory) | Cross-tenant reads via bugs, IDOR, crafted ids or queries; prompt-injected exfiltration | App-level scoping + Postgres RLS; 404 for foreign ids; retrieval authorized before ranking; untrusted-content envelopes |
| Accounts | Credential stuffing, token theft, session fixation, CSRF | Argon2id, IP rate limits, 15-min access tokens in memory, rotating httpOnly refresh with reuse detection, CSRF double-submit |
| Integrations (MCP/HTTP credentials) | Secret disclosure, SSRF to internal services, tool abuse | Fernet encryption at rest, never returned; SSRF guard; tools disabled by default; approvals |
| Platform (API, workers, DB) | Malicious uploads (zip/XML bombs, polyglots), resource exhaustion, injection | Upload validation and parser isolation, size limits, quotas and rate limits, parameterized SQL, statement timeout |
| Model behavior | Prompt injection via documents, memory or tool output; system-prompt leakage; unbounded agent loops | Policy-first prompts, data envelopes, guardrails, server-side authorization in tools, max turns and timeouts |
| Audit trail | Tampering | Runtime role lacks UPDATE/DELETE on `audit_logs` |

## 2. Authentication and sessions

* Passwords: Argon2id (`pwdlib`); 10–128 characters with upper case and a digit (enforced in API
  and UI). Login and registration are rate limited per IP. Errors do not reveal whether an email exists.
* **Access token:** JWT HS256, 15 minutes, `sub`, `iss`, `exp`, `iat`, `jti`. Kept in memory by the
  web app, never in `localStorage`.
* **Refresh token:** random 256-bit value, stored only as SHA-256, 14-day life, httpOnly cookie
  `kos_refresh` scoped to `/api/v1/auth`, `SameSite=Lax`, `Secure` in production. Every refresh
  rotates the token. Presenting an already-rotated token **revokes the entire family** (theft
  detection). Logout revokes the family.
* **CSRF:** refresh and logout require `X-CSRF-Token` equal to the `kos_csrf` cookie (double submit).
  Other endpoints use the bearer header, which browsers do not attach cross-site.
* The web app is same-origin with the API (Next.js rewrite), so the refresh cookie is first-party
  and CORS stays closed (`CORS_ORIGINS` only for direct API clients).
* Post-login redirects accept only same-site relative paths (rejecting `//host` and `/\host`).

## 3. Authorization and tenant isolation

* **RBAC matrix** in one module (`app/core/permissions.py`), mirrored read-only in the UI.
  Org roles: owner ⊃ admin (everything but org delete and quotas) ⊃ member (create workspaces,
  evaluations) ⊃ viewer (read). Workspace roles: admin ⊃ editor (knowledge, assistants, approvals)
  ⊃ viewer (read and chat). Org owners and admins administer every workspace. Org viewers are
  read-only everywhere.
* **Document restrictions:** `restricted` documents are visible only to explicit user or role grants
  (and workspace admins), in listings, downloads, chunks, retrieval and agent tools.
* **Defense in depth:** services check permissions and scope every query by `org_id`, **and**
  Postgres RLS enforces `org_id = app_current_org()` (memory additionally `user_id =
  app_current_user()`) for the non-owner runtime role. A missing `WHERE` clause therefore cannot
  leak data.
* **Foreign ids return 404**, never 403, so ids cannot be probed. `test_authz_sweep.py` enumerates
  every route from the OpenAPI schema. It asserts 401 for anonymous and bad-token calls, and 404
  for another tenant's real ids on every id-taking route and method, then verifies nothing changed.

## 4. Prompt injection

Documents, URLs, memory and tool output are **untrusted data**. Controls, in order of strength:

1. **The model never holds authority.** Tenancy, KB access, document visibility and tool
   availability are decided in code before the model runs. Tools re-check authorization with the
   tenant context passed through `RunContextWrapper`. An injected instruction cannot widen access,
   because nothing the model outputs is treated as a permission.
2. **Tool exposure is explicit.** Only enabled and assigned tools exist for a given assistant.
   Side-effecting tools (non-GET HTTP, any tool marked by the admin) pause for **human approval**
   with the exact arguments shown.
3. **Prompt structure.** Platform policy comes first and states that `<sources>`/`<memory>` content
   is data. Passages are wrapped in delimited, attribute-escaped envelopes, and `<source` sequences
   inside content are neutralized.
4. **Output checks.** Citations are validated against the provided sources. The output guardrail
   blocks answers that contain policy markers (system-prompt leak).
5. **Input guardrail.** A pattern screen, followed (when enabled) by a fast-model classifier with
   structured output, completes before the agent's first turn. The classifier catches paraphrases
   and indirect requests the patterns miss. It is still probabilistic: it raises the cost of an
   attack, it is not a boundary. Controls 1–2 are the boundary, and fail-open on classifier errors
   is the default (`GUARDRAIL_FAIL_CLOSED` changes it).
6. **HTML parsing** drops `script`, `style`, `iframe`, `svg`, `form`, `nav` and `footer` content
   before chunking.

Tests: `test_prompt_injection_content_is_enveloped`, `test_html_scripts_and_injection_text_are_inert`,
agent guardrail tests, `test_foreign_ids_in_request_bodies_are_rejected`.

## 5. Uploads and parsing

* Extension allowlist (`ALLOWED_EXTENSIONS`), 50 MB limit (`MAX_UPLOAD_MB`), empty files rejected.
* Content sniffing: PDF magic, DOCX must be a ZIP containing `[Content_Types].xml` and
  `word/document.xml`, text must decode (UTF-8/UTF-16/CP-1252) with no NUL bytes, JSON must parse
  (with deep nesting rejected), and binary signatures in text files are rejected.
* **Zip-bomb guard:** total uncompressed size ≤ 200 MB and ratio ≤ 100:1.
* **XML entities** are not resolved by the DOCX parser (lxml `resolve_entities=False`), as verified
  by a billion-laughs test.
* Filenames are NFKC-normalized, path components stripped, and unsafe characters replaced; storage
  keys are generated from ids, never from filenames.
* Parsing runs in workers; any parser exception becomes a clean `failed` status with a message.
* The storage quota (`max_storage_mb`) is checked before storing.
* Fuzzing: `test_upload_hardening.py` runs random bytes through every extension (with and without
  plausible magic headers) and asserts only validation or parse errors occur.

## 6. Outbound requests (SSRF)

URL import, MCP servers and HTTP tools pass `validate_outbound_url`. Only `http(s)` is allowed.
The host is resolved and every address must be public (private, loopback, link-local, metadata
`169.254.169.254`, CGNAT, multicast and reserved ranges are rejected) unless the host is listed in
`MCP_ALLOWED_HOSTS` (for example a Docker service name). Requests use timeouts
(`OUTBOUND_HTTP_TIMEOUT_SECONDS`) and size limits.

## 7. Secrets and configuration

* Secrets come only from the environment. `.env` is git-ignored, `.env.example` holds placeholders,
  and CI runs **gitleaks** over the full history.
* **Production guard:** with `ENVIRONMENT=production` the API refuses to start if `JWT_SECRET` is
  the dev default, `ENCRYPTION_KEY` is missing, `COOKIE_SECURE` is false, database or object
  storage credentials are the dev defaults, or any CORS origin is plain http.
  `docker-compose.prod.yml` also marks every secret as required.
* MCP and HTTP tool credentials use Fernet (`ENCRYPTION_KEY`). Rotate by re-entering secrets after
  changing the key (no multi-key support in v1).
* Logs: structured JSON. A redaction processor masks keys matching
  password/secret/token/authorization/api_key/cookie. Request bodies and document text are not logged.
* Provider errors are reduced to the exception type before surfacing (upstream messages can echo keys).

## 8. Abuse and resource limits

| Limit | Default | Scope |
|---|---|---|
| Requests per minute | 120 | per user (Redis sliding window) |
| Auth attempts per minute | 20 | per client IP |
| Model requests per minute | 60 | per organization (`org_quotas`) |
| Monthly tokens | 5,000,000 | per organization; checked before every model call (429 `quota_exceeded`) |
| Storage | unlimited (configurable) | per organization |
| Agent | ≤ 25 turns, ≤ 600 s, 60 s per tool | per run |
| SQL statement timeout | 30 s | per connection |
| Plan limits (when billing is on) | per plan | seats, workspaces and features return 402; the per-period token cap returns 429 `plan_token_limit`; the effective request rate is the lower of the owner quota and the plan |

**Billing (test mode).** The payment gateway is simulated ([ADR-0012](adr/0012-billing-mock-razorpay.md)).
The protections a real integration needs are implemented and tested anyway:
* payment signatures and webhook signatures are verified with HMAC-SHA256 and constant-time comparison;
* webhooks are idempotent per event id, and a webhook whose amount differs from the order is refused;
* fulfilment locks the order row;
* only owners can pay or change plans;
* invoices are append-only for the runtime role;
* the platform console returns 404 to anyone without `is_platform_admin`, which only the CLI can set;
* the production settings refuse to start with billing enabled while the gateway is the mock.

## 9. HTTP hardening

`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy:
strict-origin-when-cross-origin`, restrictive `Permissions-Policy`, no `X-Powered-By`. In
production Caddy adds HSTS and redirects HTTP to HTTPS. Containers run as non-root users. In the
production profile only the TLS proxy publishes ports.

## 10. Known limitations and recommendations

* The model classifier has been tested only with a simulated verdict (no API key in this
  environment). Measure its false-positive rate on real traffic before tightening
  `GUARDRAIL_BLOCK_THRESHOLD`. The screen covers agent runs and chat-mode turns
  (`GUARDRAIL_SCREEN_CHAT`); a false positive in chat shows the user a refusal.
* No per-tenant encryption keys and no key rotation tooling for `ENCRYPTION_KEY`.
* No SSO/MFA in v1. Put the deployment behind an identity-aware proxy if MFA is required.
* `/metrics` is unauthenticated by design and must stay on the internal network (it is not routed
  through Caddy).
* Approvals rely on workspace editors judging tool arguments. Keep side-effecting tools narrowly
  scoped.

## 11. Reporting

Report vulnerabilities privately to the maintainers; do not open public issues for security bugs.

## References

* [OWASP: password storage](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)
* [OWASP: JSON Web Token](https://cheatsheetseries.owasp.org/cheatsheets/JSON_Web_Token_for_Java_Cheat_Sheet.html)
* [RFC 9700: OAuth 2.0 Security BCP (refresh token rotation)](https://datatracker.ietf.org/doc/html/rfc9700)
* [OWASP: CSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)
* [OWASP: file upload](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
* [OWASP: SSRF prevention](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
* [OWASP Top 10 for LLM applications: prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
* [PostgreSQL row security policies](https://www.postgresql.org/docs/16/ddl-rowsecurity.html)
* [cryptography: Fernet](https://cryptography.io/en/latest/fernet/)
