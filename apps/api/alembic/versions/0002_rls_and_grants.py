"""Row-level security policies, app-role grants and helper functions.

Tenant isolation is enforced in Postgres in addition to the application layer.
The runtime role ``knowledgeos_app`` is NOT the table owner and has NOBYPASSRLS,
so every query it issues is filtered by these policies.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "knowledgeos_app"

# Tables with a direct org_id column and plain tenant policy.
TENANT_TABLES = [
    "invitations",
    "org_quotas",
    "workspaces",
    "workspace_memberships",
    "knowledge_bases",
    "documents",
    "document_versions",
    "document_permissions",
    "document_chunks",
    "ingestion_jobs",
    "assistants",
    "assistant_knowledge_bases",
    "assistant_tools",
    "tools",
    "mcp_servers",
    "conversations",
    "messages",
    "agent_runs",
    "agent_run_steps",
    "approval_requests",
    "memory_records",
    "usage_records",
    "retrieval_logs",
    "audit_logs",
    "evaluation_datasets",
    "evaluation_cases",
    "evaluation_runs",
    "evaluation_results",
]


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_org() RETURNS uuid
        LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.current_org_id', true), '')::uuid $$;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_user() RETURNS uuid
        LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.current_user_id', true), '')::uuid $$;
        """
    )

    # --- grants ---------------------------------------------------------------
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT EXECUTE ON FUNCTION app_current_org(), app_current_user() TO {APP_ROLE}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    # Audit log is append-only for the application.
    op.execute(f"REVOKE UPDATE, DELETE ON audit_logs FROM {APP_ROLE}")
    # alembic bookkeeping is not for the app
    op.execute(f"REVOKE ALL ON alembic_version FROM {APP_ROLE}")

    # --- tenant tables --------------------------------------------------------
    for table in TENANT_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY tenant_isolation ON {table}
              USING (org_id = app_current_org())
              WITH CHECK (org_id = app_current_org())
            """
        )

    # Memory is private to its owner even inside the tenant.
    op.execute("DROP POLICY tenant_isolation ON memory_records")
    op.execute(
        """
        CREATE POLICY owner_isolation ON memory_records
          USING (org_id = app_current_org() AND user_id = app_current_user())
          WITH CHECK (org_id = app_current_org() AND user_id = app_current_user())
        """
    )

    # --- organizations & memberships: visible to members across orgs ----------
    op.execute("ALTER TABLE organization_memberships ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY membership_visibility ON organization_memberships
          USING (org_id = app_current_org() OR user_id = app_current_user())
          WITH CHECK (org_id = app_current_org())
        """
    )
    op.execute("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY org_visibility ON organizations
          USING (
            id = app_current_org()
            OR id IN (SELECT m.org_id FROM organization_memberships m WHERE m.user_id = app_current_user())
          )
          WITH CHECK (id = app_current_org())
        """
    )

    # HNSW index for semantic memory recall
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_memory_records_embedding_hnsw ON memory_records "
        "USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_memory_records_embedding_hnsw")
    op.execute("DROP POLICY IF EXISTS org_visibility ON organizations")
    op.execute("ALTER TABLE organizations DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS membership_visibility ON organization_memberships")
    op.execute("ALTER TABLE organization_memberships DISABLE ROW LEVEL SECURITY")
    op.execute("DROP POLICY IF EXISTS owner_isolation ON memory_records")
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
    op.execute("DROP FUNCTION IF EXISTS app_current_user()")
    op.execute("DROP FUNCTION IF EXISTS app_current_org()")
