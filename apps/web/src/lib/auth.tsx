"use client";

/**
 * Authentication & tenant context.
 *
 * bootstrapSession() runs once in the browser: it restores the selected org from
 * localStorage and tries to obtain an access token from the refresh cookie.
 * The (app) layout suspends on it (inside a browser-only boundary).
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useSyncExternalStore } from "react";
import { api, readCookie, refreshAccessToken, session } from "./api";
import type { Me, Membership, OrgRole, TokenResponse, Workspace } from "./types";

let bootstrap: Promise<boolean> | null = null;

export function bootstrapSession(): Promise<boolean> {
  if (!bootstrap) {
    session.restoreOrg();
    bootstrap = session.getToken() ? Promise.resolve(true) : refreshAccessToken();
  }
  return bootstrap;
}

export function resetBootstrap(authenticated: boolean) {
  bootstrap = Promise.resolve(authenticated);
}

function useSessionSnapshot() {
  const token = useSyncExternalStore(
    (l) => session.subscribe(l),
    () => session.getToken(),
    () => null,
  );
  const org = useSyncExternalStore(
    (l) => session.subscribe(l),
    () => session.getOrg(),
    () => null,
  );
  return { token, org };
}

export async function signIn(body: { email: string; password: string }): Promise<TokenResponse> {
  const res = await api<TokenResponse>("/auth/login", { method: "POST", body, noRetry: true });
  session.setToken(res.access_token);
  resetBootstrap(true);
  return res;
}

export async function signUp(body: {
  email: string;
  password: string;
  full_name: string;
  organization_name?: string;
}): Promise<TokenResponse> {
  const res = await api<TokenResponse>("/auth/register", { method: "POST", body, noRetry: true });
  session.setToken(res.access_token);
  session.setOrg(null);
  resetBootstrap(true);
  return res;
}

interface AuthValue {
  me: Me | undefined;
  membership: Membership | undefined;
  orgId: string | null;
  role: OrgRole | undefined;
  switchOrg: (orgId: string) => void;
  signOut: () => Promise<void>;
  can: (perm: OrgCapability) => boolean;
}

/** Mirrors ORG_ROLE_PERMS in apps/api/app/core/permissions.py (the API enforces; this only hides UI). */
export type OrgCapability =
  | "members:manage"
  | "workspace:create"
  | "audit:read"
  | "usage:read"
  | "quotas:manage"
  | "integrations:manage"
  | "evals:manage"
  | "org:update"
  | "billing:read"
  | "billing:manage";

const ROLE_CAPS: Record<OrgRole, OrgCapability[]> = {
  owner: [
    "members:manage",
    "workspace:create",
    "audit:read",
    "usage:read",
    "quotas:manage",
    "integrations:manage",
    "evals:manage",
    "org:update",
    "billing:read",
    "billing:manage",
  ],
  admin: [
    "members:manage",
    "workspace:create",
    "audit:read",
    "usage:read",
    "integrations:manage",
    "evals:manage",
    "org:update",
    "billing:read",
  ],
  member: ["workspace:create", "evals:manage"],
  viewer: [],
};

export function roleCan(role: OrgRole | undefined, perm: OrgCapability): boolean {
  return !!role && ROLE_CAPS[role].includes(perm);
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const { token, org } = useSessionSnapshot();
  const qc = useQueryClient();
  const router = useRouter();
  const meQuery = useQuery({
    queryKey: ["me", token ? "auth" : "anon"],
    queryFn: () => api<Me>("/auth/me"),
    enabled: !!token,
    staleTime: 60_000,
  });
  const me = meQuery.data;
  const membership = me?.memberships.find((m) => m.org_id === org) ?? me?.memberships[0];
  // Keep the session's org (sent as X-Org-Id) in sync with what the user can access.
  const orgMismatch = !!membership && membership.org_id !== org;
  useEffect(() => {
    if (membership && membership.org_id !== session.getOrg()) session.setOrg(membership.org_id);
  }, [membership]);

  const switchOrg = useCallback(
    (orgId: string) => {
      session.setOrg(orgId);
      qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
      router.push("/dashboard");
    },
    [qc, router],
  );

  const signOut = useCallback(async () => {
    try {
      if (readCookie("kos_csrf")) await api("/auth/logout", { method: "POST", noRetry: true });
    } finally {
      session.setToken(null);
      resetBootstrap(false);
      qc.clear();
      router.replace("/login");
    }
  }, [qc, router]);

  const value = useMemo<AuthValue>(
    () => ({
      me,
      membership,
      orgId: membership?.org_id ?? null,
      role: membership?.role,
      switchOrg,
      signOut,
      can: (perm) => roleCan(membership?.role, perm),
    }),
    [me, membership, switchOrg, signOut],
  );
  // Hold rendering until the org header is correct so no query runs against a stale org.
  return <AuthContext.Provider value={value}>{orgMismatch ? null : children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

// ---------------------------------------------------------------------------- workspace selection
const wsKey = (org: string) => `kos.ws.${org}`;

export function useWorkspaces() {
  const { orgId } = useAuth();
  return useQuery({
    queryKey: ["workspaces", orgId],
    queryFn: () => api<Workspace[]>("/workspaces"),
    enabled: !!orgId,
  });
}

const wsListeners = new Set<() => void>();

export function setCurrentWorkspace(orgId: string, workspaceId: string) {
  window.localStorage.setItem(wsKey(orgId), workspaceId);
  wsListeners.forEach((l) => l());
}

/** The workspace the user is working in (persisted per org; defaults to the first). */
export function useCurrentWorkspace(): { workspace: Workspace | undefined; isLoading: boolean } {
  const { orgId } = useAuth();
  const { data, isLoading } = useWorkspaces();
  const stored = useSyncExternalStore(
    (l) => {
      wsListeners.add(l);
      return () => wsListeners.delete(l);
    },
    () => (orgId ? window.localStorage.getItem(wsKey(orgId)) : null),
    () => null,
  );
  const workspace = data?.find((w) => w.id === stored) ?? data?.[0];
  return { workspace, isLoading };
}
