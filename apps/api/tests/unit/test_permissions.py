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
