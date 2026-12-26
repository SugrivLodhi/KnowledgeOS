"use client";

import { AlertTriangle, Clock } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { formatDate } from "@/lib/utils";
import { useSubscription } from "./queries";

/** Trial countdown and failed-payment warning across the app (owners and admins only). */
export function BillingBanner() {
  const { data } = useSubscription();
  const pathname = usePathname();
  if (!data?.billing_enabled || pathname.startsWith("/billing")) return null;
  if (data.status === "past_due") {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center gap-2 border-b border-destructive/30 bg-destructive/10 px-4 py-2 text-sm"
      >
        <AlertTriangle className="size-4 text-destructive" aria-hidden />
        <span>
          The renewal payment for your {data.plan.name} plan failed. Features stay on until{" "}
          <strong>{formatDate(data.grace_ends_at)}</strong>, then the organization moves to Free.
        </span>
        <Link href="/billing" className="font-medium underline">
          Update payment
        </Link>
      </div>
    );
  }
  if (data.status === "trialing" && data.trial_days_left !== null && data.trial_days_left !== undefined) {
    return (
      <div className="flex flex-wrap items-center gap-2 border-b bg-primary/5 px-4 py-2 text-sm">
        <Clock className="size-4 text-primary" aria-hidden />
        <span>
          {data.plan.name} trial: {data.trial_days_left} day{data.trial_days_left === 1 ? "" : "s"} left.
        </span>
        <Link href="/billing" className="font-medium underline">
          Choose a plan
        </Link>
      </div>
    );
  }
  return null;
}
