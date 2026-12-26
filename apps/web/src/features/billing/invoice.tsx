"use client";

import { useQuery } from "@tanstack/react-query";
import { Printer } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorState, PageHeader, PageSkeleton } from "@/components/ui/feedback";
import { api } from "@/lib/api";
import { useOrgKey } from "@/lib/queries";
import type { InvoiceDetail } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { formatPaise } from "./money";

export function InvoiceView({ id }: { id: string }) {
  const org = useOrgKey();
  const q = useQuery({
    queryKey: [org, "billing", "invoice", id],
    queryFn: () => api<InvoiceDetail>(`/billing/invoices/${id}`),
    enabled: org !== "none",
  });
  if (q.error) return <ErrorState error={q.error} />;
  if (!q.data) return <PageSkeleton />;
  const inv = q.data;
  const items = inv.line_items as { description: string; amount_paise: number }[];
  return (
    <>
      <div className="print:hidden">
        <PageHeader
          title={`Invoice ${inv.number}`}
          back={{ href: "/billing", label: "Plan & billing" }}
          actions={
            <Button variant="outline" onClick={() => window.print()}>
              <Printer /> Print / save as PDF
            </Button>
          }
        />
      </div>
      <article className="mx-auto max-w-3xl rounded-lg border bg-card p-8 text-sm print:border-0 print:p-0">
        <header className="mb-8 flex flex-wrap justify-between gap-4">
          <div>
            <p className="text-xl font-semibold">Tax invoice</p>
            <p className="text-muted-foreground">{inv.number}</p>
            <p className="mt-2 text-xs font-medium uppercase tracking-wide text-amber-700">
              Test mode: simulated payment, not a valid tax document
            </p>
          </div>
          <div className="text-right">
            <Badge variant={inv.status === "paid" ? "success" : "destructive"}>{inv.status}</Badge>
            <p className="mt-2">Issued {formatDate(inv.issued_at)}</p>
            {inv.period_start && (
              <p className="text-muted-foreground">
                Period {formatDate(inv.period_start)} – {formatDate(inv.period_end)}
              </p>
            )}
          </div>
        </header>
        <div className="mb-8 grid gap-6 sm:grid-cols-2">
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">From</p>
            <p className="font-medium">{inv.seller.name}</p>
            <p>{inv.seller.address}</p>
            <p>GSTIN {inv.seller.gstin}</p>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Billed to</p>
            <p className="font-medium">{String(inv.billed_to.organization ?? "")}</p>
            <p>{String(inv.billed_to.email ?? "")}</p>
          </div>
        </div>
        <table className="mb-6 w-full">
          <thead>
            <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
              <th className="py-2 font-medium">Description</th>
              <th className="py-2 text-right font-medium">Amount</th>
            </tr>
          </thead>
          <tbody>
            {items.map((li, i) => (
              <tr key={i} className="border-b">
                <td className="py-2">{li.description}</td>
                <td className="py-2 text-right tabular-nums">{formatPaise(li.amount_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <dl className="ml-auto grid max-w-xs grid-cols-[1fr_auto] gap-x-6 gap-y-1">
          <dt>Subtotal</dt>
          <dd className="text-right tabular-nums">{formatPaise(inv.subtotal_paise - inv.credit_paise)}</dd>
          <dt>GST</dt>
          <dd className="text-right tabular-nums">{formatPaise(inv.tax_paise)}</dd>
          <dt className="border-t pt-1 font-semibold">Total ({inv.currency})</dt>
          <dd className="border-t pt-1 text-right font-semibold tabular-nums">
            {formatPaise(inv.total_paise)}
          </dd>
        </dl>
        {inv.gateway_payment_id && (
          <p className="mt-8 text-xs text-muted-foreground">
            {inv.status === "paid" ? "Paid" : "Attempted"} via simulated Razorpay · payment{" "}
            {inv.gateway_payment_id}
          </p>
        )}
      </article>
    </>
  );
}
