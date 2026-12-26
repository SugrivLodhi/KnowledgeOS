"use client";

import { ChevronsUpDown, LogOut, Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { NativeSelect } from "@/components/ui/input";
import { setCurrentWorkspace, useAuth, useCurrentWorkspace, useWorkspaces } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { BillingBanner } from "@/features/billing/banner";
import { NAV } from "./nav";

function OrgSwitcher() {
  const { me, orgId, switchOrg } = useAuth();
  if (!me) return null;
  return (
    <div className="grid gap-1">
      <label
        htmlFor="org-switcher"
        className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground"
      >
        Organization
      </label>
      <div className="relative">
        <NativeSelect
          id="org-switcher"
          value={orgId ?? ""}
          onChange={(e) => switchOrg(e.target.value)}
          className="appearance-none font-medium"
        >
          {me.memberships.map((m) => (
            <option key={m.org_id} value={m.org_id}>
              {m.org_name}
            </option>
          ))}
        </NativeSelect>
        <ChevronsUpDown className="pointer-events-none absolute right-2 top-2.5 size-4 text-muted-foreground" />
      </div>
    </div>
  );
}

function WorkspaceSwitcher() {
  const { orgId } = useAuth();
  const { data } = useWorkspaces();
  const { workspace } = useCurrentWorkspace();
  if (!orgId || !data?.length) return null;
  return (
    <div className="grid gap-1">
      <label
        htmlFor="ws-switcher"
        className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground"
      >
        Workspace
      </label>
      <div className="relative">
        <NativeSelect
          id="ws-switcher"
          value={workspace?.id ?? ""}
          onChange={(e) => setCurrentWorkspace(orgId, e.target.value)}
          className="appearance-none"
        >
          {data.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </NativeSelect>
        <ChevronsUpDown className="pointer-events-none absolute right-2 top-2.5 size-4 text-muted-foreground" />
      </div>
    </div>
  );
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const { me, role, can, signOut } = useAuth();
  return (
    <div className="flex h-full flex-col gap-4 p-4">
      <Link
        href="/dashboard"
        className="flex items-center gap-2 px-1 text-lg font-semibold"
        onClick={onNavigate}
      >
        <span className="grid size-7 place-items-center rounded-md bg-primary text-sm text-primary-foreground">
          K
        </span>
        KnowledgeOS
      </Link>
      <OrgSwitcher />
      <WorkspaceSwitcher />
      <nav aria-label="Main" className="grid flex-1 content-start gap-4 overflow-y-auto">
        {NAV.map((group) => {
          const items = group.items.filter(
            (i) => (!i.requires || can(i.requires)) && (!i.platformOnly || !!me?.user.is_platform_admin),
          );
          if (!items.length) return null;
          return (
            <div key={group.section} className="grid gap-0.5">
              <p className="px-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                {group.section}
              </p>
              {items.map((item) => {
                const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm transition-colors",
                      active ? "bg-accent font-medium text-accent-foreground" : "hover:bg-accent/60",
                    )}
                  >
                    <item.icon className="size-4" />
                    {item.label}
                  </Link>
                );
              })}
            </div>
          );
        })}
      </nav>
      <div className="flex items-center justify-between gap-2 border-t pt-3">
        <div className="min-w-0 text-sm">
          <p className="truncate font-medium">{me?.user.full_name || me?.user.email}</p>
          <p className="truncate text-xs text-muted-foreground">
            {me?.user.email} · {role}
          </p>
        </div>
        <button
          onClick={() => void signOut()}
          className="rounded-md p-2 hover:bg-accent"
          aria-label="Sign out"
          title="Sign out"
        >
          <LogOut className="size-4" />
        </button>
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r bg-sidebar lg:block">
        <Sidebar />
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden" role="dialog" aria-modal="true" aria-label="Navigation">
          <div className="absolute inset-0 bg-black/40" onClick={() => setOpen(false)} />
          <aside className="absolute inset-y-0 left-0 w-72 border-r bg-sidebar">
            <button
              className="absolute right-3 top-4 rounded-md p-1 hover:bg-accent"
              onClick={() => setOpen(false)}
              aria-label="Close navigation"
            >
              <X className="size-5" />
            </button>
            <Sidebar onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b px-4 py-3 lg:hidden">
          <button
            onClick={() => setOpen(true)}
            className="rounded-md p-1 hover:bg-accent"
            aria-label="Open navigation"
          >
            <Menu className="size-5" />
          </button>
          <span className="font-semibold">KnowledgeOS</span>
        </header>
        <BillingBanner />
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6 lg:p-8">
          {children}
        </main>
      </div>
    </div>
  );
}
