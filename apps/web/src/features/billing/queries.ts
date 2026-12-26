"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useOrgKey } from "@/lib/queries";
import type { Plan, Subscription } from "@/lib/types";

export function usePlans() {
  return useQuery({
    queryKey: ["billing-plans"],
    queryFn: () => api<Plan[]>("/billing/plans"),
    staleTime: 5 * 60_000,
  });
}

export function useSubscription() {
  const org = useOrgKey();
  const { can } = useAuth();
  return useQuery({
    queryKey: [org, "billing", "subscription"],
    queryFn: () => api<Subscription>("/billing/subscription"),
    enabled: org !== "none" && can("billing:read"),
  });
}
