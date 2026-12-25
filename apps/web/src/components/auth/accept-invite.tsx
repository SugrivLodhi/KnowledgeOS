"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, use } from "react";
import { browser } from "react-dom";
import { Button, buttonVariants } from "@/components/ui/button";
import { api, session } from "@/lib/api";
import { bootstrapSession } from "@/lib/auth";

function Accept() {
  use(browser());
  const authenticated = use(bootstrapSession());
  const params = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const token = params.get("token") ?? "";
  const next = `/invite?token=${encodeURIComponent(token)}`;
  const accept = useMutation({
    mutationFn: () => api<{ org_id: string }>("/invitations/accept", { method: "POST", body: { token } }),
    onSuccess: async (r) => {
      session.setOrg(r.org_id);
      await qc.invalidateQueries({ queryKey: ["me"] });
      router.replace("/dashboard");
    },
  });

  if (!token) return <p className="text-sm text-destructive">This invitation link is missing its token.</p>;
  if (!authenticated)
    return (
      <div className="grid gap-3 text-sm">
        <p>Sign in or create an account with the invited email address to join.</p>
        <Link className={buttonVariants()} href={`/login?next=${encodeURIComponent(next)}`}>
          Sign in
        </Link>
        <Link
          className={buttonVariants({ variant: "outline" })}
          href={`/register?next=${encodeURIComponent(next)}`}
        >
          Create account
        </Link>
      </div>
    );
  return (
    <div className="grid gap-3">
      <Button onClick={() => accept.mutate()} loading={accept.isPending}>
        Accept invitation
      </Button>
      {accept.isError && (
        <p role="alert" className="text-sm text-destructive">
          {accept.error.message}
        </p>
      )}
    </div>
  );
}

export function AcceptInvite() {
  return (
    <Suspense fallback={<p className="text-sm text-muted-foreground">Loading…</p>}>
      <Accept />
    </Suspense>
  );
}
