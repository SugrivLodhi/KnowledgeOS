# 0005. Tenant isolation: application scoping + Postgres RLS

* Status: Accepted
* Date: 2026-12-25

## Context
A query that forgets to filter by organization would leak one tenant's documents, prompts or
conversations to another, which is the most serious failure this platform can have.

## Decision
Defense in depth, with two independent layers:
1. **Application layer.**
   * Every request resolves `X-Org-Id` (required) against the user's memberships.
   * Repositories filter by `org_id`.
   * Workspace, KB and document permissions are enforced in services.
   * Foreign ids answer 404, never 403.
2. **Database layer.**
   * Every tenant table has an RLS policy `org_id = app_current_org()`.
   * The API connects as `knowledgeos_app` (`NOBYPASSRLS`, not the owner).
   * The tenant context is set per transaction with `set_config(..., true)` in an `after_begin`
     hook.
   * Jobs use `tenant_session(org, user)`. Only explicitly cross-tenant maintenance uses
     `system_session()`.

## Alternatives considered
* **Schema per tenant**: strong isolation, but migrations and pooling degrade with many tenants.
* **Database per tenant**: the strongest isolation, at the highest cost. It suits a future
  dedicated-tenant offering.
* **Application filters only**: one missed filter means a leak.

## Consequences
* Tests prove isolation at both layers:
  * a raw SQL query as the app role returns 0 rows for another org;
  * the authz sweep checks every route with foreign ids.
* RLS predicates show up as index conditions in query plans, so isolation adds no measurable cost.
* Every new table must add `org_id` and a policy, and the migration template does this.

## References

* [PostgreSQL 16: row security policies](https://www.postgresql.org/docs/16/ddl-rowsecurity.html)
* [PostgreSQL 16: CREATE POLICY](https://www.postgresql.org/docs/16/sql-createpolicy.html)
* [PostgreSQL 16: set_config / current_setting](https://www.postgresql.org/docs/16/functions-admin.html)
