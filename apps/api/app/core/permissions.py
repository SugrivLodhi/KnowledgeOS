"""Single source of truth for role → permission mapping (RBAC)."""

from __future__ import annotations

from enum import StrEnum

from app.core.types import OrgRole, WorkspaceRole


class OrgPerm(StrEnum):
    ORG_READ = "org:read"
    ORG_UPDATE = "org:update"
    ORG_DELETE = "org:delete"
    MEMBERS_READ = "members:read"
    MEMBERS_MANAGE = "members:manage"
    WORKSPACE_CREATE = "workspace:create"
    AUDIT_READ = "audit:read"
    USAGE_READ = "usage:read"
    QUOTAS_MANAGE = "quotas:manage"
    INTEGRATIONS_MANAGE = "integrations:manage"  # MCP servers + external tools
    EVALS_READ = "evals:read"
    EVALS_MANAGE = "evals:manage"
    BILLING_READ = "billing:read"  # plan, usage meters, invoices
    BILLING_MANAGE = "billing:manage"  # checkout, plan changes, cancel: the owner pays


class WsPerm(StrEnum):
    READ = "ws:read"
    MANAGE = "ws:manage"  # settings, members, delete
    KB_WRITE = "kb:write"  # knowledge bases + documents
    ASSISTANT_WRITE = "assistant:write"
    ASSISTANT_USE = "assistant:use"
    AGENT_APPROVE = "agent:approve"


_ALL_ORG = set(OrgPerm)
ORG_ROLE_PERMS: dict[OrgRole, set[OrgPerm]] = {
    OrgRole.owner: _ALL_ORG,
    OrgRole.admin: _ALL_ORG - {OrgPerm.ORG_DELETE, OrgPerm.QUOTAS_MANAGE, OrgPerm.BILLING_MANAGE},
    OrgRole.member: {
        OrgPerm.ORG_READ,
        OrgPerm.MEMBERS_READ,
        OrgPerm.WORKSPACE_CREATE,
        OrgPerm.EVALS_READ,
        OrgPerm.EVALS_MANAGE,
    },
    OrgRole.viewer: {OrgPerm.ORG_READ, OrgPerm.MEMBERS_READ, OrgPerm.EVALS_READ},
}

WS_ROLE_PERMS: dict[WorkspaceRole, set[WsPerm]] = {
    WorkspaceRole.admin: set(WsPerm),
    WorkspaceRole.editor: {
        WsPerm.READ,
        WsPerm.KB_WRITE,
        WsPerm.ASSISTANT_WRITE,
        WsPerm.ASSISTANT_USE,
        WsPerm.AGENT_APPROVE,
    },
    WorkspaceRole.viewer: {WsPerm.READ, WsPerm.ASSISTANT_USE},
}

ROLE_RANK = {WorkspaceRole.viewer: 1, WorkspaceRole.editor: 2, WorkspaceRole.admin: 3}


def org_has(role: OrgRole, perm: OrgPerm) -> bool:
    return perm in ORG_ROLE_PERMS[role]


def effective_workspace_role(org_role: OrgRole, ws_role: WorkspaceRole | None) -> WorkspaceRole | None:
    """Org owners/admins administer every workspace; others need explicit membership."""
    if org_role in (OrgRole.owner, OrgRole.admin):
        return WorkspaceRole.admin
    if ws_role is None:
        return None
    if org_role == OrgRole.viewer:
        return WorkspaceRole.viewer  # org viewers can never write, whatever their workspace role
    return ws_role


def ws_has(role: WorkspaceRole | None, perm: WsPerm) -> bool:
    return role is not None and perm in WS_ROLE_PERMS[role]
