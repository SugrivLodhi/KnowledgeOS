from app.core.permissions import OrgPerm, WsPerm, effective_workspace_role, org_has, ws_has
from app.core.types import OrgRole, WorkspaceRole


def test_org_roles():
    assert org_has(OrgRole.owner, OrgPerm.ORG_DELETE)
    assert not org_has(OrgRole.admin, OrgPerm.ORG_DELETE)
    assert not org_has(OrgRole.member, OrgPerm.MEMBERS_MANAGE)
    assert not org_has(OrgRole.viewer, OrgPerm.WORKSPACE_CREATE)


def test_effective_workspace_role():
    assert effective_workspace_role(OrgRole.admin, None) == WorkspaceRole.admin
    assert effective_workspace_role(OrgRole.member, None) is None
    assert effective_workspace_role(OrgRole.viewer, WorkspaceRole.admin) == WorkspaceRole.viewer
    assert ws_has(WorkspaceRole.editor, WsPerm.KB_WRITE)
    assert not ws_has(WorkspaceRole.viewer, WsPerm.KB_WRITE)
    assert not ws_has(None, WsPerm.READ)


def test_production_settings_refuse_dev_defaults():
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    with pytest.raises(ValidationError, match="JWT_SECRET"):
        Settings(environment="production", _env_file=None)
    prod: dict[str, object] = {
        "environment": "production",
        "jwt_secret": "x" * 48,
        "encryption_key": "k" * 44,
        "cookie_secure": True,
        "s3_secret_key": "prod-secret",
        "database_url": "postgresql+asyncpg://app:strong@db:5432/kos",
        "cors_origins": ["https://kos.example.com"],
    }
    ok = Settings(_env_file=None, **prod, billing_enabled=False)  # type: ignore[arg-type]
    assert ok.is_production
    # Only the simulated payment gateway exists, so production must not enable billing.
    with pytest.raises(ValidationError, match="BILLING_ENABLED"):
        Settings(_env_file=None, **prod, billing_enabled=True)  # type: ignore[arg-type]
