"use client";

import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast, Toaster } from "sonner";
import { ApiError } from "@/lib/api";

function shouldRetry(failureCount: number, error: unknown) {
  if (error instanceof ApiError && error.status < 500 && error.status !== 429) return false;
  return failureCount < 2;
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 15_000, retry: shouldRetry, refetchOnWindowFocus: false },
          mutations: { retry: false },
        },
        queryCache: new QueryCache(),
        mutationCache: new MutationCache({
          // Mutations show their error unless the caller handles it (meta.silent).
          onError: (error, _v, _c, mutation) => {
            if (mutation.meta?.silent) return;
            if (error instanceof ApiError && error.code === "plan_upgrade_required") {
              toast.error(error.message, {
                action: (
                  <Link href="/billing" className="ml-auto shrink-0 text-xs font-medium underline">
                    View plans
                  </Link>
                ),
              });
              return;
            }
            toast.error(error instanceof Error ? error.message : "Request failed");
          },
        }),
      }),
  );
  return (
    <QueryClientProvider client={client}>
      {children}
      <Toaster richColors closeButton position="top-right" />
    </QueryClientProvider>
  );
}
