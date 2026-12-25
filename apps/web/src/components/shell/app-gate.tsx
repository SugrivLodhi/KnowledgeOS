"use client";

import { usePathname, useRouter } from "next/navigation";
import { Suspense, use, useEffect, useSyncExternalStore } from "react";
import { browser } from "react-dom";
import { session } from "@/lib/api";
import { AuthProvider, bootstrapSession } from "@/lib/auth";
import { AppShell } from "./app-shell";

function FullScreenLoader() {
  return (
    <div className="flex min-h-screen items-center justify-center" aria-busy="true">
      <div className="size-6 animate-spin rounded-full border-2 border-primary border-t-transparent" />
      <span className="sr-only">Loading</span>
    </div>
  );
}

function Gate({ children }: { children: React.ReactNode }) {
  // The session (in-memory token + refresh cookie) only exists in the browser.
  use(browser("Authenticated pages render in the browser"));
  const restored = use(bootstrapSession());
  const token = useSyncExternalStore(
    (l) => session.subscribe(l),
    () => session.getToken(),
    () => null,
  );
  const router = useRouter();
  const pathname = usePathname();
  const authenticated = restored && !!token;

  useEffect(() => {
    session.onExpired = () => router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    if (!authenticated) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [authenticated, pathname, router]);

  if (!authenticated) return <FullScreenLoader />;
  return (
    <AuthProvider>
      <AppShell>{children}</AppShell>
    </AuthProvider>
  );
}

export function AppGate({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<FullScreenLoader />}>
      <Gate>{children}</Gate>
    </Suspense>
  );
}
